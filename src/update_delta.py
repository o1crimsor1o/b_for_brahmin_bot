"""
Updates as small messages only: the same thing the (working) High Scores board does.

Why: the old push uploaded a multi-MB file as an attachment and every John downloaded it from a second URL. The
scoreboard never does that; it only POSTs and polls short text messages on the channel, and that works between all
your Johns over the internet. So an update is now sent the same way:

  * every file that changed since the Overseer's baseline is compressed and cut into chunks small enough for one
    message each (< 4000 bytes, ntfy takes 4096);
  * one signed INDEX lists every file of the new version with its sha256. It is signed with the Overseer's key, so the
    chunks need no signature of their own: a file is only used when its bytes hash to what the signed index says;
  * a signed ANNOUNCEMENT (version + index hash) is posted LAST, so a John never sees it before its chunks.

A John reads the announcement, takes the signed index, works out which files differ from its own, collects exactly
those from the chunks on the channel, checks every hash, and only then writes them. If something it needs isn't on the
channel (it is too many versions behind, or the chunks aged out after ~12 h) it says so, plainly: use the update exe.

Pure logic here (no network): build_messages() / plan(). update_push.py does the posting and reading.
"""
import base64
import hashlib
import json
import re
import zlib

try:
    import lzma
except ImportError:          # a Python built without it: zlib still works (just a few more messages)
    lzma = None

KIND_ANN, KIND_CHUNK = "john76-update2", "john76-chunk"
CHUNK_RAW = 2600                # bytes of compressed data per message (base64 makes it ~3470; JSON wrapper ~110)
MSG_MAX = 4000                  # ntfy.sh: 4096 bytes per message, above that it becomes an attachment
MAX_MESSAGES = 700              # a push bigger than this isn't sent (about 12 min of posting)
FILE_MAX = 6 * 1024 * 1024
PACK_MAX = 24 * 1024 * 1024


def sha(data):
    return hashlib.sha256(data).hexdigest()


def signed_blob(version, index_sha, index_size):
    return f"john76-update2|{version}|{index_sha}|{index_size}".encode()


def _pack_codec(raw):
    """(codec, compressed bytes): xz when available (about 25 % fewer messages than zlib on this code), else zlib."""
    if lzma is not None:
        return "xz", lzma.compress(raw, preset=9 | lzma.PRESET_EXTREME)
    return "z", zlib.compress(raw, 9)


def _unpack(codec, data, limit):
    """Decompress with a hard size cap (a hostile chunk can't blow memory). None on any problem."""
    try:
        if codec == "xz":
            if lzma is None:
                return None
            d = lzma.LZMADecompressor()
            raw = d.decompress(data, limit)
            return None if (not d.eof or len(raw) >= limit) else raw
        if codec == "z":
            d = zlib.decompressobj()
            raw = d.decompress(data, limit)
            return None if (d.unconsumed_tail or len(raw) >= limit) else raw
    except (zlib.error, Exception):
        return None
    return None


def _chunks(raw, h):
    """The messages (dicts) carrying one blob: compressed, cut into CHUNK_RAW pieces."""
    codec, z = _pack_codec(raw)
    pieces = [z[i:i + CHUNK_RAW] for i in range(0, len(z), CHUNK_RAW)] or [b""]
    return [{"k": KIND_CHUNK, "h": h, "c": codec, "i": i, "n": len(pieces), "d": base64.b64encode(p).decode()}
            for i, p in enumerate(pieces)]


def index_bytes(files, baseline, os_name=None):
    """
    The signed file list: {"files": [[arc, sha256, size, packed 0/1], ...], "pack_sha", "pack_size"}.
    packed=1 files are inside the one pack blob (all files that differ from the baseline), in this order.
    Returns (bytes, pack_blob).
    """
    rows, pack = [], []
    for a, d in sorted(files):
        h = sha(d)
        sent = (baseline or {}).get(a) != h and len(d) <= FILE_MAX
        rows.append([a, h, len(d), 1 if sent else 0])
        if sent:
            pack.append(d)
    blob = b"".join(pack)
    meta = {"files": rows, "pack_sha": sha(blob), "pack_size": len(blob)}
    if os_name:
        meta["os"] = os_name                 # inside the signed index: a replayed announcement can't re-aim it
    return json.dumps(meta, separators=(",", ":")).encode(), blob


def build_messages(files, baseline, version, sign, os_name=None):
    """
    files: [(arc, bytes)] of the new version.  baseline: {arc: sha256} of what the Johns are assumed to have
    (files equal to it are not sent).  sign(blob) -> base64 signature.
    Returns (messages, info): messages = JSON strings in posting order (index + pack chunks, announcement last).
    """
    ib, blob = index_bytes(files, baseline, os_name)
    isha = sha(ib)
    msgs = _chunks(ib, isha)
    if blob:
        msgs += _chunks(blob, sha(blob))
    n_sent = sum(1 for r in json.loads(ib)["files"] if r[3])
    ann = {"v": 2, "kind": KIND_ANN, "version": str(version), "index_sha": isha, "index_size": len(ib),
           "files": len(files), "sent": n_sent, "msgs": len(msgs) + 1,
           "sig": sign(signed_blob(version, isha, len(ib)))}
    if os_name:
        ann["os"] = os_name                  # a hint only (the signed index says it for real)
    out = [json.dumps(m, separators=(",", ":")) for m in msgs] + [json.dumps(ann, separators=(",", ":"))]
    for m in out:
        assert len(m.encode()) <= MSG_MAX, "message too large for the channel"
    return out, {"messages": len(out), "files_sent": n_sent, "files": len(files), "index_sha": isha,
                 "pack_sha": sha(blob) if blob else None, "index": ib}


def clean_announcement(m, verify):
    """The announcement if well formed and its signature verifies (verify(blob, sig) -> bool), else None."""
    if not isinstance(m, dict) or m.get("kind") != KIND_ANN or m.get("v") != 2:
        return None
    version, isha, isize, sig = m.get("version"), m.get("index_sha"), m.get("index_size"), m.get("sig")
    if not (isinstance(version, str) and re.fullmatch(r"[0-9][0-9.]{0,15}", version)
            and re.fullmatch(r"[0-9a-f]{64}", str(isha)) and isinstance(isize, int) and 0 < isize <= 2_000_000
            and isinstance(sig, str)):
        return None
    if not verify(signed_blob(version, isha, isize), sig):
        return None
    return {"version": version, "index_sha": isha, "index_size": isize, "sig": sig,
            "t": int(m.get("t", 0) or 0), "msgs": int(m.get("msgs", 0) or 0), "raw": dict(m)}


def collect_chunks(messages):
    """{blob sha: {i: bytes, 'n': total}} from every chunk message on the channel."""
    got = {}
    for m in messages:
        if not isinstance(m, dict) or m.get("k") != KIND_CHUNK:
            continue
        h, i, n, d, codec = m.get("h"), m.get("i"), m.get("n"), m.get("d"), m.get("c", "z")
        if not (isinstance(h, str) and re.fullmatch(r"[0-9a-f]{64}", h) and isinstance(i, int) and isinstance(n, int)
                and 0 <= i < n <= 4000 and isinstance(d, str)):
            continue
        try:
            piece = base64.b64decode(d, validate=True)
        except Exception:
            continue
        slot = got.setdefault(h, {"n": n, "c": codec})
        if slot["n"] == n and slot["c"] == codec:
            slot[i] = piece
    return got


def assemble(chunks, h, size_hint=None):
    """The original bytes of blob h if every chunk is there and the hash matches, else None."""
    slot = chunks.get(h)
    if not slot:
        return None
    n = slot["n"]
    if any(i not in slot for i in range(n)):
        return None
    raw = _unpack(slot["c"], b"".join(slot[i] for i in range(n)), (size_hint or PACK_MAX) + 1)
    return raw if raw is not None and sha(raw) == h else None


def plan(messages, current_version, verify, local_sha, is_newer, version_tuple, wanted=lambda arc: True, my_os=None,
         fetch_blob=None):
    """
    What a John must do: returns a dict
      {"state": "current"} | {"state": "forged", "n": k} | {"state": "badindex"}
      | {"state": "incomplete", "ann": ann, "missing": [arc...], "have": n}
      | {"state": "ready", "ann": ann, "files": {arc: bytes}}
    local_sha(arc) -> sha256 of this John's file (None if absent). wanted(arc) False = leave that file alone.
    """
    anns, forged = [], 0
    for m in messages:
        if isinstance(m, dict) and m.get("kind") == KIND_ANN:
            c = clean_announcement(m, verify)
            if c is None:
                forged += 1
            elif is_newer(c["version"], current_version):
                anns.append(c)
    if not anns:
        return {"state": "current", "forged": forged}
    hint = {}
    for m in messages:                       # which OS an announcement says it is for (unsigned hint, checked below)
        if isinstance(m, dict) and m.get("kind") == KIND_ANN and isinstance(m.get("index_sha"), str):
            hint[m["index_sha"]] = m.get("os")
    anns.sort(key=lambda c: (version_tuple(c["version"]), hint.get(c["index_sha"]) in (None, my_os), c["t"]), reverse=True)
    chunks = collect_chunks(messages)
    last = None
    for ann in anns:
        ib = assemble(chunks, ann["index_sha"], ann["index_size"])
        if ib is None and fetch_blob is not None:        # not in the messages: the hub serves every file by its hash
            ib = fetch_blob(ann["index_sha"], ann["index_size"])
        if ib is None or len(ib) != ann["index_size"]:
            last = {"state": "incomplete", "ann": ann, "missing": ["(the file list)"], "have": 0}
            continue
        try:
            meta = json.loads(ib.decode())
            entries = [(str(a), str(h), int(n), int(k)) for a, h, n, k in meta["files"]]
            pack_sha, pack_size = str(meta["pack_sha"]), int(meta["pack_size"])
        except (ValueError, TypeError, KeyError):
            last = {"state": "badindex", "ann": ann}
            continue
        if my_os and meta.get("os") not in (None, my_os):
            continue                         # this update is the other OS's variant
        # where each packed file sits in the pack blob
        offsets, pos = {}, 0
        for arc, h, size, packed in entries:
            if packed:
                offsets[arc] = (pos, size)
                pos += size
        if pos != pack_size:
            last = {"state": "badindex", "ann": ann}
            continue
        need = [(arc, h, size, packed) for arc, h, size, packed in entries if wanted(arc) and local_sha(arc) != h]
        files, missing = {}, []
        pack = assemble(chunks, pack_sha, pack_size) if any(e[3] for e in need) else b""
        for arc, h, size, packed in need:
            raw = None
            if packed and pack is not None:
                off, n = offsets[arc]
                raw = pack[off:off + n]
                if not (len(raw) == n and sha(raw) == h):
                    raw = None
            if raw is None and fetch_blob is not None:   # a John of ANY age: the file itself, by hash, from the hub
                raw = fetch_blob(h, size)
            if raw is not None and len(raw) == size and sha(raw) == h:
                files[arc] = raw
            else:
                missing.append(arc)
        if missing:
            last = {"state": "incomplete", "ann": ann, "missing": missing, "have": len(files)}
            continue
        # index / pack ride along (both hash-checked above) so this John can seed the update to the others later
        return {"state": "ready", "ann": ann, "files": files, "needed": len(need), "index": ib,
                "pack": pack if pack else None, "pack_sha": pack_sha}
    return last or {"state": "current", "forged": forged}
