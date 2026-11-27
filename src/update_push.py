"""
Push an update from the Overseer John to every other John, safely.

Overseer (build_package + publish):
  tars its own code / data, signs a manifest { version, sha256, size } with the Ed25519 private key, uploads the
  tar where the others can fetch it, and posts the signed manifest on the update channel.

VaultDweller (check + apply):
  reads the manifests, takes the highest version NEWER than its own whose signature verifies against the baked-in
  public key, downloads the tar, checks its size and sha256 and the signature again, then writes the files into its
  John76 folder (never touching config, logs, its edition, or anyone's private key) and asks the Control Panel to
  pause -> apply -> restart and resume.

Signing is the whole safety story: the channel is public (anyone can post), so a package is applied ONLY when it is
signed by the Overseer's key. A tampered tar fails the hash; a forged manifest fails the signature; an old version
is ignored. The tar is extracted with absolute paths and '..' refused, so it can only ever write inside the folder.

The network is a small pluggable transport (NtfyTransport by default) so the packaging / signing / verifying / apply
logic is all tested offline.
"""
import hashlib
import io
import json
import os
import random
import re
import tarfile
import time

import edition

MAGIC = b"john76-update-v1"
PACKAGE_MAX = 14 * 1024 * 1024       # a sanity cap on a downloaded package (ntfy refuses files over 15 MB)
DEFAULT_TOPIC_SUFFIX = "_updates"
# Never packaged, and never written on apply even if a package somehow carries them:
EXCLUDE_NAMES = {"edition.json", "overseer_key.pem", "config.json", "player.json", "highscores_cache.json",
                 "sessions_archive.json", "scrap_status.json", "emote_scan_request.json",
                 "fo76bot_paused.flag", "update_notice.json", "last_seen_version.json", "update_status.json",
                 "update.log", "last_push.json", "push_baseline.json", "baseline_seed.json", "update_attempt.json", "known_names.json", "ntfy_budget.json", "hub_store.json", "hub_pointer.json",
                 "operations_priority.json", "update_seed.json"}
EXCLUDE_DIRS = {"runtime", "tesseract", "__pycache__", "debug", "dist", ".git", "friend_icons", "emote_wheel",
                "picture_cache", ".settings"}
# The player's own copies, kept if they already have them (added only on a fresh folder):
KEEP_IF_PRESENT = {"event_priority.json", "do_not_scrap.json", "do_not_scrap_cache.json", "event_loading_cards.json",
                   "event_stats.json", "emote_wheel.json"}
RESUME_MARKER = "pending_resume.json"
STATUS_FILE, LOG_FILE, PUSH_FILE = "update_status.json", "update.log", "last_push.json"
# ntfy.sh keeps a posted message for ~12 h. While a push is "live" the Overseer re-posts it every REPUBLISH_EVERY_S so a
# John that was off for hours still finds it (the update travels as small messages, like the High Scores cards).
REPUBLISH_EVERY_S = 8 * 3600
PUSH_LIVE_S = 24 * 3600


# ---------------------------------------------------------------- versions
def version_tuple(v):
    return tuple(int(x) for x in re.findall(r"\d+", str(v or "0")))


def is_newer(a, b):
    """True if version a is strictly newer than b."""
    return version_tuple(a) > version_tuple(b)


# ---------------------------------------------------------------- signing
def load_private_key(path=None):
    from cryptography.hazmat.primitives.serialization import load_pem_private_key
    with open(path or edition.private_key_path(), "rb") as f:
        data = f.read()
    try:
        return load_pem_private_key(data, password=None)
    except TypeError:                               # the key file is passphrase-protected (launcher/protect_key.py)
        pw = os.environ.get("JOHN76_KEY_PASSPHRASE")
        if not pw:
            raise OSError("The signing key is passphrase-protected: start John76 with the JOHN76_KEY_PASSPHRASE "
                          "environment variable set to its passphrase.")
        return load_pem_private_key(data, password=pw.encode())


def sign(priv, data):
    return priv.sign(data)


def _signed_blob(version, sha256_hex, size):
    return MAGIC + b"\n" + f"{version}\n{sha256_hex}\n{int(size)}".encode()


def verify(pub_b64, version, sha256_hex, size, sig):
    """True if `sig` is the Overseer's signature over this manifest. Any error = not verified."""
    try:
        import base64
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
        pub = Ed25519PublicKey.from_public_bytes(base64.b64decode(pub_b64))
        pub.verify(base64.b64decode(sig), _signed_blob(version, sha256_hex, size))
        return True
    except Exception:
        return False


# ---------------------------------------------------------------- packaging (Overseer)
def _root(root=None):
    return os.path.abspath(root or os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))


WINDOWS_ONLY = {"launcher/bootstrap.ps1", "requirements.txt"}
LINUX_ONLY = {"John76.sh", "requirements-linux.txt"}


def my_os():
    """'windows' or 'linux' (anything that isn't Windows runs the Linux files)."""
    import sys
    return "windows" if sys.platform == "win32" else "linux"


def os_of_card(name):
    return "windows" if str(name or "").lower().startswith("win") else "linux"


def collect_files(root=None, os_name=None):
    """[(arcname, bytes)] of the code / data to send: src/ (no edition / key), icons/, the shared data json,
    requirements, README, the launchers. Personal data and binaries are left out."""
    root = _root(root)
    out, seen = [], set()

    def add(arc, path):
        arc = arc.replace("\\", "/")
        base = os.path.basename(arc)
        if os_name == "windows" and arc in LINUX_ONLY or os_name == "linux" and arc in WINDOWS_ONLY:
            return                      # the other OS's launcher / requirements: not for this John
        if base in EXCLUDE_NAMES or arc.lower() in seen:
            return
        if any(part in EXCLUDE_DIRS for part in arc.split("/")[:-1]):
            return
        if base.endswith((".pyc", ".log")) or ".log." in base:
            return
        seen.add(arc.lower())
        try:
            with open(path, "rb") as f:
                out.append((arc, f.read()))
        except OSError:
            pass

    def walk(folder, arc_base):
        for d, dirs, files in os.walk(folder):
            dirs[:] = [x for x in dirs if x not in EXCLUDE_DIRS]
            for fn in files:
                full = os.path.join(d, fn)
                add(os.path.join(arc_base, os.path.relpath(full, folder)), full)

    walk(os.path.join(root, "src"), "src")
    walk(os.path.join(root, "icons"), "icons")
    for fn in ("requirements.txt", "requirements-linux.txt", "README.md", "John76.sh",
               "do_not_scrap.json", "do_not_scrap_cache.json", "event_loading_cards.json", "event_priority.json"):
        p = os.path.join(root, fn)
        if os.path.isfile(p):
            add(fn, p)
    for fn in ("bootstrap.ps1",):
        p = os.path.join(root, "launcher", fn)
        if os.path.isfile(p):
            add(os.path.join("launcher", fn), p)
    return out


def build_package(root=None):
    """(version, tar.gz bytes) of this install, to hand to the other Johns."""
    import importlib
    version = importlib.import_module("version").VERSION
    files = collect_files(root)
    buf = io.BytesIO()
    now = time.time()
    with tarfile.open(fileobj=buf, mode="w:gz", compresslevel=9) as tar:
        for arc, data in sorted(files):
            ti = tarfile.TarInfo(arc)
            ti.size, ti.mtime, ti.mode = len(data), now, 0o644
            tar.addfile(ti, io.BytesIO(data))
    return version, buf.getvalue()


def make_manifest(version, tar_bytes, priv):
    import base64
    sha = hashlib.sha256(tar_bytes).hexdigest()
    sig = base64.b64encode(sign(priv, _signed_blob(version, sha, len(tar_bytes)))).decode()
    return {"v": 1, "kind": "john76-update", "version": str(version), "sha256": sha, "size": len(tar_bytes),
            "sig": sig, "t": int(time.time())}


def clean_manifest(m, pub_b64):
    """A manifest from the channel, only if it is well formed AND the signature verifies. Else None."""
    if not isinstance(m, dict) or m.get("kind") != "john76-update" or m.get("v") != 1:
        return None
    version, sha, size, sig = m.get("version"), m.get("sha256"), m.get("size"), m.get("sig")
    if not (isinstance(version, str) and re.fullmatch(r"[0-9a-f]{64}", str(sha) or "")
            and isinstance(size, int) and 0 < size <= PACKAGE_MAX and isinstance(sig, str)):
        return None
    if not verify(pub_b64, version, sha, size, sig):
        return None
    out = {"version": version, "sha256": sha, "size": size, "sig": sig, "t": int(m.get("t", 0) or 0)}
    if isinstance(m.get("url"), str) and m["url"].startswith(("http://", "https://")):
        out["url"] = m["url"]
    return out


# ---------------------------------------------------------------- applying (VaultDweller)
def _safe_members(tar):
    root_ok = []
    for ti in tar.getmembers():
        name = ti.name.replace("\\", "/")
        if not ti.isfile():
            continue
        if name.startswith("/") or ".." in name.split("/") or (len(name) > 1 and name[1] == ":"):
            continue
        if os.path.basename(name) in EXCLUDE_NAMES:
            continue
        if any(part in EXCLUDE_DIRS for part in name.split("/")[:-1]):
            continue
        root_ok.append((name, ti))
    return root_ok


def verify_package(tar_bytes, manifest, pub_b64):
    """True only when the bytes match the signed manifest exactly."""
    if len(tar_bytes) != manifest.get("size"):
        return False
    if hashlib.sha256(tar_bytes).hexdigest() != manifest.get("sha256"):
        return False
    return verify(pub_b64, manifest["version"], manifest["sha256"], manifest["size"], manifest["sig"])


def _safe_name(name):
    name = str(name).replace("\\", "/")
    if not name or name.startswith("/") or ".." in name.split("/") or (len(name) > 1 and name[1] == ":"):
        return False
    if os.path.basename(name) in EXCLUDE_NAMES or any(part in EXCLUDE_DIRS for part in name.split("/")[:-1]):
        return False
    return True


def wanted_file(arc, root=None):
    """False for a file this John must leave alone (excluded, unsafe, or the player's own copy already there)."""
    if not _safe_name(arc):
        return False
    return not (os.path.basename(arc) in KEEP_IF_PRESENT and os.path.isfile(os.path.join(_root(root), *arc.split("/"))))


def local_sha(arc, root=None):
    import update_delta
    try:
        with open(os.path.join(_root(root), *str(arc).split("/")), "rb") as f:
            return update_delta.sha(f.read())
    except OSError:
        return None


def apply_package(data, root=None):
    """
    Write a VERIFIED update's files into the John76 folder. `data` is {arc: bytes} (a chunked push) or a tar.gz.
    Keeps the player's own data (config, logs, lists, stats, pictures, edition, keys). Returns (written, kept, skipped).
    """
    root = _root(root)
    written = kept = skipped = 0

    def put(name, blob):
        nonlocal written, kept, skipped
        target = os.path.join(root, *name.split("/"))
        if os.path.basename(name) in KEEP_IF_PRESENT and os.path.isfile(target):
            kept += 1
            return
        try:
            os.makedirs(os.path.dirname(target), exist_ok=True)
            tmp = target + ".j76new"
            with open(tmp, "wb") as f:
                f.write(blob)
            os.replace(tmp, target)
            written += 1
        except OSError:
            skipped += 1

    if isinstance(data, dict):
        for name, blob in data.items():
            if _safe_name(name):
                put(str(name).replace("\\", "/"), blob)
            else:
                skipped += 1
        return written, kept, skipped
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
        for name, ti in _safe_members(tar):
            try:
                blob = tar.extractfile(ti).read()
            except Exception:
                skipped += 1
                continue
            put(name, blob)
    return written, kept, skipped


# ---------------------------------------------------------------- resume across a restart
def write_resume_marker(running, mode, root=None):
    """Remember that a bot was running, so the Control Panel can start it again after the update restart."""
    try:
        path = os.path.join(_root(root), RESUME_MARKER)
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"running": bool(running), "mode": mode or "event", "t": time.time()}, f)
    except OSError:
        pass


def take_resume_marker(root=None, max_age=600):
    """The resume request, if one is fresh (removed either way)."""
    path = os.path.join(_root(root), RESUME_MARKER)
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return None
    try:
        os.remove(path)
    except OSError:
        pass
    if isinstance(data, dict) and data.get("running") and time.time() - data.get("t", 0) < max_age:
        return data.get("mode", "event")
    return None



# ---------------------------------------------------------------- what the update check is doing (visible, not silent)
def note(state, text, root=None):
    """Remember and log what the update check / push just did, so a failure says WHY instead of nothing happening."""
    base = _root(root)
    stamp = time.strftime("%Y-%m-%d %H:%M:%S")
    try:
        with open(os.path.join(base, STATUS_FILE), "w", encoding="utf-8") as f:
            json.dump({"state": state, "text": text, "t": time.time()}, f)
    except OSError:
        pass
    try:
        path = os.path.join(base, LOG_FILE)
        lines = []
        if os.path.isfile(path) and os.path.getsize(path) > 64 * 1024:
            with open(path, encoding="utf-8", errors="replace") as f:
                lines = f.read().splitlines()[-200:]
        with open(path, "w" if lines else "a", encoding="utf-8") as f:
            if lines:
                f.write("\n".join(lines) + "\n")
            f.write(f"{stamp}  [{state}] {text}\n")
    except OSError:
        pass


def read_status(root=None):
    """{state, text, t} of the last update check / push, or None."""
    try:
        with open(os.path.join(_root(root), STATUS_FILE), encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else None
    except (OSError, ValueError):
        return None


# ---------------------------------------------------------------- transport (ntfy by default)
class NtfyTransport:
    def __init__(self, server, topic, session=None):
        self.server = (server or "https://ntfy.sh").rstrip("/")
        self.topic = (re.sub(r"[^A-Za-z0-9_-]", "", topic or "") or "john76_updates")[:64]
        self.http = session

    def _session(self):
        if self.http is None:
            import requests
            self.http = requests.Session()
            self.http.headers["User-Agent"] = "John76-Update/1"
        return self.http

    def upload(self, data):
        """Put the package as an attachment; returns the URL to fetch it from."""
        r = self._session().put(f"{self.server}/{self.topic}", data=data, timeout=30,
                                headers={"Filename": "john76_update.tar.gz", "Title": "John76 update package"})
        r.raise_for_status()
        try:
            url = r.json().get("attachment", {}).get("url")
        except ValueError:
            url = None
        return url

    def download(self, url):
        r = self._session().get(url, timeout=60, stream=True)
        r.raise_for_status()
        data, total = b"", 0
        for chunk in r.iter_content(65536):
            data += chunk
            total += len(chunk)
            if total > PACKAGE_MAX:
                raise OSError("update package too big")
        return data

    def post_message(self, body, tags="john76", title="John76 update", tries=14, force=False):
        """POST one short message (<= 4096 bytes), waiting out the channel's rate limit (HTTP 429) like a polite client."""
        import msg_budget
        data = body.encode() if isinstance(body, str) else body
        last = None
        if msg_budget.blocked() and not force:      # force: the one pointer message is always tried, the server decides
            raise OSError(f"ntfy.sh's daily message limit is used up (back at {msg_budget.reset_time_text()})")
        for attempt in range(tries):
            r = self._session().post(f"{self.server}/{self.topic}", data=data, timeout=15,
                                     headers={"Title": title, "Tags": tags})
            if msg_budget.is_daily_limit(r.status_code, r.text):
                msg_budget.mark_blocked()
                raise OSError(f"ntfy.sh's daily message limit is used up (back at {msg_budget.reset_time_text()})")
            if r.status_code == 429:
                try:
                    wait = float(r.headers.get("Retry-After", "") or 0)
                except ValueError:
                    wait = 0
                last = "rate limited"
                time.sleep(min(30.0, max(wait, 2.0 + attempt)) * self.pace)
                continue
            r.raise_for_status()
            msg_budget.count(1)
            return True
        raise OSError(f"the channel kept refusing messages ({last})")

    pace = 1.0
    timeout = 30
    uses_budget = True              # ntfy.sh counts every message against a daily limit (see msg_budget.py)

    def poll_messages(self, tags=None, since="12h"):
        """Every message on the channel (parsed JSON bodies) from the last `since`; tags narrows it server-side."""
        q = f"?poll=1&since={since}" + (f"&tags={tags}" if tags else "")
        r = self._session().get(f"{self.server}/{self.topic}/json{q}", timeout=self.timeout)
        r.raise_for_status()
        out = []
        for line in r.text.splitlines():
            try:
                ev = json.loads(line)
                if ev.get("event") == "message":
                    m = json.loads(ev.get("message") or "{}")
                    if isinstance(m, dict):
                        out.append(m)
            except (ValueError, AttributeError):
                continue
        return out

    def post_manifest(self, manifest):
        body = json.dumps(manifest, separators=(",", ":")).encode()
        r = self._session().post(f"{self.server}/{self.topic}", data=body, timeout=15,
                                headers={"Title": "John76 update", "Tags": "john76,update"})
        r.raise_for_status()
        return True

    def poll_manifests(self):
        r = self._session().get(f"{self.server}/{self.topic}/json?poll=1&since=12h", timeout=15)
        r.raise_for_status()
        out = []
        for line in r.text.splitlines():
            try:
                ev = json.loads(line)
                if ev.get("event") == "message":
                    out.append(json.loads(ev.get("message") or "{}"))
            except (ValueError, AttributeError):
                continue
        return out


# ---------------------------------------------------------------- the two sides
def _read_push(root=None):
    try:
        with open(os.path.join(_root(root), PUSH_FILE), encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_push(data, root=None):
    try:
        with open(os.path.join(_root(root), PUSH_FILE), "w", encoding="utf-8") as f:
            json.dump(data, f)
    except OSError:
        pass


BASELINE_FILE, BASELINE_SEED_FILE = "push_baseline.json", "baseline_seed.json"


def _baseline(root=None):
    """{arc: sha256} of what the other Johns are assumed to have: push_baseline.json, else the shipped seed (v1.15)."""
    for name, where in ((BASELINE_FILE, _root(root)), (BASELINE_SEED_FILE, os.path.dirname(os.path.abspath(__file__)))):
        try:
            with open(os.path.join(where, name), encoding="utf-8") as f:
                d = json.load(f)
            if isinstance(d, dict) and isinstance(d.get("files"), dict):
                return d["files"], d.get("version")
        except (OSError, ValueError):
            continue
    return {}, None


def publish_update(transport, root=None, repush=False, oses=None, public_check=None):
    """
    Overseer: sign this version and post it to the channel as small messages: per OS in `oses` ("windows" / "linux"; the
    OSes of the Johns on the scoreboard, Windows always) the changed files since the baseline, a signed index naming
    that OS, then the signed announcement. Then read the channel back and confirm every message is there.
    Returns (version, note). repush=True is the automatic refresh (same content, posted again).
    """
    import update_delta
    if not edition.can_push():
        return None, "This edition can't push updates."
    import importlib
    version = str(importlib.import_module("version").VERSION)
    prev = _read_push(root)
    if oses is None:
        oses = prev.get("oses") if repush and prev.get("oses") else ["windows", "linux"]
    oses = sorted({o for o in oses if o in ("windows", "linux")} | {"windows"}, key=lambda o: o != "windows")
    base, base_version = _baseline(root)
    priv = load_private_key()

    def sign(blob):
        import base64
        return base64.b64encode(sign_bytes(priv, blob)).decode()

    plans, blobs = [], {}
    for os_name in oses:
        files = collect_files(root, os_name)
        msgs, info = update_delta.build_messages(files, base, version, sign, os_name)
        plans.append((os_name, msgs, info))
        blobs[info["index_sha"]] = info["index"]
        for _, data in files:                 # every file of this version, by the hash of its content
            blobs[update_delta.sha(data)] = data
    total = sum(len(m) for _, m, _ in plans)
    limited = getattr(transport, "uses_budget", True)     # only the public message board has any limits
    if limited and total > update_delta.MAX_MESSAGES:
        msg = (f"This update is {total} messages (files changed since v{base_version or '?'}): more than the public message "
               "board can carry. Push through your hub instead, or send the update exe.")
        note("push-failed", msg, root)
        return None, msg
    if hasattr(transport, "put_blob"):        # the hub serves each file on its own: any size, any version, no packs
        try:
            for h, data in blobs.items():
                transport.put_blob(h, data)
            if hasattr(transport, "prune_blobs"):
                transport.prune_blobs(set(blobs))
        except Exception as e:
            msg = f"Couldn't store the update files in the hub: {e}"
            note("push-failed", msg, root)
            return None, msg
    import msg_budget
    if getattr(transport, "uses_budget", True) and total + msg_budget.PUSH_KEEP > msg_budget.left():
        msg = (f"This push needs {total} messages but only {msg_budget.left()} of ntfy.sh's {msg_budget.DAILY} per day are "
               f"left (they come back at {msg_budget.reset_time_text()}). Push then, or send the update exe.")
        note("push-failed", msg, root)
        return None, msg
    sent = 0
    for os_name, msgs, info in plans:
        for n, body in enumerate(msgs, 1):
            tags = "john76-update" if n == len(msgs) else "john76-chunk"
            try:
                transport.post_message(body, tags=tags)
            except Exception as e:
                msg = (f"Push stopped at message {sent + 1}/{total}: {e}. The {os_name} update wasn't announced; "
                       "try again in a minute.")
                note("push-failed", msg, root)
                return None, msg
            sent += 1
            if sent % 10 == 0 or sent == total:
                note("pushing", f"Sending v{version}: {sent}/{total} messages ({', '.join(oses)}).", root)
            if limited:
                time.sleep(0.05)
    # read it back from the channel the way a John does: every chunk and each OS's announcement must be there
    try:
        seen = transport.poll_messages()
        chunks = update_delta.collect_chunks(seen)
        ok, why = True, ""
        for os_name, msgs, info in plans:
            have_ann = any(isinstance(m, dict) and m.get("kind") == update_delta.KIND_ANN
                           and m.get("index_sha") == info["index_sha"] for m in seen)
            need = [info["index_sha"]] + ([info["pack_sha"]] if info.get("pack_sha") else [])
            if not (have_ann and all(update_delta.assemble(chunks, h) is not None for h in need)):
                ok, why = False, f"the {os_name} update could not be read back in full"
                break
    except Exception as e:
        ok, why = False, f"reading the channel back failed ({e})"
    now = time.time()
    first = prev.get("first_t") if prev.get("version") == version and now - prev.get("first_t", 0) < PUSH_LIVE_S else now
    _write_push({"version": version, "first_t": first, "last_t": now, "verified": bool(ok), "messages": total,
                 "oses": oses}, root)
    n_files = sum(i["files_sent"] for _, _, i in plans[:1])
    if not ok:
        msg = f"Posted v{version} ({total} messages) but {why}. Johns may not see it; push again, or use the update exe."
        note("push-unverified", msg, root)
        return version, msg
    if not getattr(transport, "uses_budget", True):
        reach = ""
        if public_check is not None:
            try:
                good, text = public_check()
            except Exception as e:
                good, text = False, str(e)
            reach = (" Reachable from the internet: yes." if good else
                     f" NOT reachable from the internet yet ({text}): Johns get it as soon as the tunnel is up.")
        msg = (f"Pushed v{version} for {' + '.join(o.capitalize() for o in oses)} to your hub ({n_files} changed file(s) "
               f"since v{base_version or '?'}, no message limit).{reach} Johns fetch it from this PC while John is open, whatever version "
               "they are on (v1.22 or newer; an older John needs the update exe once).")
        note("pushed", msg, root)
        return version, msg
    msg = (f"Pushed v{version} for {' + '.join(o.capitalize() for o in oses)}: {total} small messages "
           f"({n_files} changed file(s) since v{base_version or '?'}), read back and verified. Re-posted every 8 h for "
           "24 h while this John is open. A John too many versions behind needs the update exe.")
    if repush:
        msg = f"Re-posted v{version} ({total} messages)."
    note("pushed", msg, root)
    return version, msg


def sign_bytes(priv, blob):
    return priv.sign(blob)


def republish_due(root=None, now=None, someone_behind=None):
    """
    True while a push is live (< 24 h old, same version as this John), due to be posted again, AND some John on the
    board is still behind (someone_behind() -> bool; None = unknown, treated as yes). Every re-post costs
    50-120 of ntfy.sh's 250 messages a day, so it is only done when somebody needs it.
    """
    try:
        import importlib
        version = str(importlib.import_module("version").VERSION)
    except Exception:
        return False
    p = _read_push(root)
    now = time.time() if now is None else now
    due = (p.get("version") == version and bool(p.get("verified"))
           and now - p.get("first_t", 0) < PUSH_LIVE_S and now - p.get("last_t", 0) >= REPUBLISH_EVERY_S)
    if due and someone_behind is not None:
        try:
            return bool(someone_behind())
        except Exception:
            return True
    return due


def fetch_update(transport, current_version, pub_b64, root=None, quiet=False):
    """
    VaultDweller: the newest VERIFIED update that beats current_version, or None. Returns (announcement, {arc: bytes}).
    Cheap check first (announcements only); the chunks are read only when there's something newer. Every outcome is
    noted (update.log / update_status.json / the scoreboard card) unless quiet.
    """
    import base64
    import update_delta

    def say(state, text):
        if not quiet:
            note(state, text, root)

    if not pub_b64:
        say("error", "No update key is built into this John, so pushed updates are off.")
        return None

    def verify_blob(blob, sig):
        try:
            from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
            Ed25519PublicKey.from_public_bytes(base64.b64decode(pub_b64)).verify(base64.b64decode(sig), blob)
            return True
        except Exception:
            return False

    try:
        anns = transport.poll_messages(tags="john76-update")
        if any(isinstance(m, dict) and m.get("kind") == update_delta.KIND_ANN for m in anns):
            msgs = transport.poll_messages()
        else:
            msgs = anns
    except Exception as e:
        say("offline", f"Couldn't reach the update channel: {e}")
        if quiet:
            raise
        return None
    getter = getattr(transport, "get_blob", None)

    def fetch_blob(h, size):
        """One file by the hash of its content, from the hub (checked here and again by plan()). None if unavailable."""
        if getter is None:
            return None
        try:
            raw = getter(h)
        except Exception:
            return None
        return raw if raw is not None and len(raw) == size and update_delta.sha(raw) == h else None

    res = update_delta.plan(msgs, current_version, verify_blob, lambda a: local_sha(a, root), is_newer, version_tuple,
                            wanted=lambda a: wanted_file(a, root), my_os=my_os(), fetch_blob=fetch_blob)
    st = res["state"]
    if st == "current":
        extra = (f" ({res['forged']} update message(s) failed the signature check and were ignored)"
                 if res.get("forged") else "")
        say("current", f"Up to date (v{current_version}).{extra}")
        return None
    ann = res.get("ann") or {}
    if st == "ready":
        via = "" if getattr(transport, "hub_ok", True) else " (read from the public channel: the Overseer's hub is offline)"
        say("found", f"Update v{ann['version']} found and verified ({res['needed']} file(s)); applying it.{via}")
        save_seed(res, root)
        return ann, res["files"]
    if st == "incomplete":
        names = ", ".join(res["missing"][:3]) + (" …" if len(res["missing"]) > 3 else "")
        say("incomplete", f"v{ann.get('version')} was announced but {len(res['missing'])} file(s) it needs aren't on the "
                          f"channel ({names}). This John is too far behind for a push: use the update exe.")
        return None
    say("error", f"v{ann.get('version')} was announced but its file list is unreadable.")
    return None


# ---------------------------------------------------------------- seeding: every John that has the update can re-post it
# The Overseer's PC is not always on, and a John that only ever asks the Overseer's hub finds nothing then. So a John
# that fetched a VERIFIED update keeps it (update_seed.json: the signed announcement, the signed file list and the file
# pack, all hash-checked) and, while it runs that version and the public channel has no copy, posts it there again.
# Nothing here needs trust: every John checks the Overseer's signature and every hash on what it reads, so a seeder is a
# courier that cannot change a byte. No John opens a port or accepts a connection: everyone only makes outgoing requests.
UPDATE_SEED_FILE = "update_seed.json"
SEED_CHECK_S = 20 * 60               # look at the channel at most this often
SEED_EVERY_S = 6 * 3600              # and post at most this often
SEED_TURN_P = 1 / 3                  # a check that finds the channel empty posts only 1 time in 3: Johns don't all pile in
SEED_MAX_MESSAGES = 200              # a bigger update isn't seeded (it would eat the channel's daily limit): use the exe
SEED_PACK_MAX = 8 * 1024 * 1024


def _seed_path(root=None):
    return os.path.join(_root(root), UPDATE_SEED_FILE)


def _read_seed(root=None):
    try:
        with open(_seed_path(root), encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else None
    except (OSError, ValueError):
        return None


def _write_seed(d, root=None):
    try:
        tmp = _seed_path(root) + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(d, f, separators=(",", ":"))
        os.replace(tmp, _seed_path(root))
        return True
    except OSError:
        return False


def save_seed(res, root=None):
    """Keep a verified update (the plan() result) so this John can seed it. Never raises."""
    import base64
    try:
        ann, ib, pack = res["ann"], res["index"], res.get("pack") or b""
        if len(pack) > SEED_PACK_MAX:
            return False
        return _write_seed({"version": ann["version"], "ann": ann["raw"],
                            "index": base64.b64encode(ib).decode(), "pack": base64.b64encode(pack).decode(),
                            "pack_sha": res.get("pack_sha") or "", "last_check": 0, "last_seed": 0}, root)
    except Exception:
        return False


def seed_messages(seed, pub_b64):
    """
    The messages to re-post for a saved update (chunks first, announcement last), or None when the saved copy does not
    check out: its announcement must carry the Overseer's signature and its index and pack must hash to what that
    signature (through the index) says. A damaged or tampered seed file is never posted.
    """
    import base64
    import update_delta

    def verify_blob(blob, sig):
        try:
            from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
            Ed25519PublicKey.from_public_bytes(base64.b64decode(pub_b64)).verify(base64.b64decode(sig), blob)
            return True
        except Exception:
            return False
    try:
        ann = update_delta.clean_announcement(seed["ann"], verify_blob)
        ib = base64.b64decode(seed["index"], validate=True)
        pack = base64.b64decode(seed.get("pack") or "", validate=True)
        if ann is None or update_delta.sha(ib) != ann["index_sha"] or len(ib) != ann["index_size"]:
            return None
        meta = json.loads(ib.decode())
        if update_delta.sha(pack) != str(meta["pack_sha"]) or len(pack) != int(meta["pack_size"]):
            return None
        msgs = update_delta._chunks(ib, ann["index_sha"]) + (update_delta._chunks(pack, meta["pack_sha"]) if pack else [])
        out = [json.dumps(m, separators=(",", ":")) for m in msgs] + [json.dumps(seed["ann"], separators=(",", ":"))]
        if any(len(m.encode()) > update_delta.MSG_MAX for m in out):
            return None
        return out, ann["version"]
    except Exception:
        return None


def seed_if_due(ntfy, pub_b64, running_version, root=None, now=None, rand=random.random):
    """
    Re-post the saved update to the public channel when this John runs that version, the channel has no verified copy
    of it (or of anything newer), and it is this John's turn. Returns a short state word for the log:
    none | wait | present | turn | toobig | blocked | failed | seeded | bad.  Never raises.
    """
    try:
        seed = _read_seed(root)
        if not seed or str(seed.get("version")) != str(running_version) or not pub_b64:
            return "none"
        now = time.time() if now is None else now
        if now - seed.get("last_check", 0) < SEED_CHECK_S or now - seed.get("last_seed", 0) < SEED_EVERY_S:
            return "wait"
        seed["last_check"] = now
        _write_seed(seed, root)
        built = seed_messages(seed, pub_b64)
        if built is None:
            note("error", "The saved copy of the update didn't check out, so it won't be seeded.", root)
            return "bad"
        msgs, version = built
        import base64
        import update_delta

        def verify_blob(blob, sig):
            try:
                from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
                Ed25519PublicKey.from_public_bytes(base64.b64decode(pub_b64)).verify(base64.b64decode(sig), blob)
                return True
            except Exception:
                return False
        for m in ntfy.poll_messages(tags="john76-update"):
            c = update_delta.clean_announcement(m, verify_blob) if isinstance(m, dict) else None
            if c is not None and not is_newer(version, c["version"]):
                return "present"                      # the channel already carries this version (or a newer one)
        if len(msgs) > SEED_MAX_MESSAGES:
            return "toobig"
        if rand() >= SEED_TURN_P:
            return "turn"                             # let another John go first; asked again in 20 minutes
        import msg_budget
        if msg_budget.blocked() or msg_budget.left() < len(msgs) + msg_budget.PUSH_KEEP:
            return "blocked"
        for n, body in enumerate(msgs, 1):
            ntfy.post_message(body, tags="john76-update" if n == len(msgs) else "john76-chunk",
                              title="John76 update (seeded)")
        seed["last_seed"] = time.time()
        _write_seed(seed, root)
        note("seeded", f"Re-posted v{version} to the public channel ({len(msgs)} messages) so other Johns can get it "
                       "while the Overseer is away.", root)
        return "seeded"
    except Exception as e:
        try:
            note("error", f"Seeding the update failed: {e}", root)
        except Exception:
            pass
        return "failed"


# ---------------------------------------------------------------- the Overseer's names: a dictionary for OCR
NAMES_TAG = "john76-names"
NAMES_EVERY_S = 6 * 3600


def _names_blob(names):
    return ("john76-names|" + "\n".join(sorted(names))).encode()


def publish_names(transport, names, root=None):
    """Overseer: his Friends list's in-game names, signed, so Dwellers can snap a misread name to the right spelling."""
    import base64
    if not edition.can_push():
        return False
    clean, size = [], 120
    for n in sorted({str(n).strip()[:32] for n in names if len(str(n).strip()) >= 3}):
        if size + len(n) + 4 > 3500:
            break
        clean.append(n)
        size += len(n) + 4
    body = json.dumps({"v": 1, "kind": NAMES_TAG, "names": clean, "t": int(time.time()),
                       "sig": base64.b64encode(sign_bytes(load_private_key(), _names_blob(clean))).decode()},
                      separators=(",", ":"))
    transport.post_message(body, tags=NAMES_TAG, title="John76 names")
    _write_push({**_read_push(root), "names_t": time.time()}, root)
    return True


def names_due(root=None):
    return time.time() - _read_push(root).get("names_t", 0) >= NAMES_EVERY_S


def fetch_names(transport, pub_b64):
    """Dweller: the newest Overseer-signed names list, or None."""
    import base64
    best = None
    for m in transport.poll_messages(tags=NAMES_TAG):
        if not isinstance(m, dict) or m.get("kind") != NAMES_TAG or not isinstance(m.get("names"), list):
            continue
        names = [str(n)[:32] for n in m["names"][:300]]
        try:
            from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
            Ed25519PublicKey.from_public_bytes(base64.b64decode(pub_b64)).verify(base64.b64decode(m.get("sig", "")),
                                                                                 _names_blob(names))
        except Exception:
            continue
        if best is None or int(m.get("t", 0) or 0) >= best[0]:
            best = (int(m.get("t", 0) or 0), names)
    return best[1] if best else None


# ---------------------------------------------------------------- never loop on an update that won't stick
ATTEMPT_FILE = "update_attempt.json"


def attempt_allowed(version, root=None, now=None):
    """False when applying this version was already tried twice in the last 15 minutes (a restart loop)."""
    try:
        with open(os.path.join(_root(root), ATTEMPT_FILE), encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError):
        return True
    now = time.time() if now is None else now
    return not (isinstance(d, dict) and d.get("version") == str(version) and d.get("n", 0) >= 2
                and now - d.get("t", 0) < 900)


def attempt_note(version, root=None):
    try:
        path = os.path.join(_root(root), ATTEMPT_FILE)
        try:
            with open(path, encoding="utf-8") as f:
                d = json.load(f)
        except (OSError, ValueError):
            d = {}
        n = d.get("n", 0) + 1 if d.get("version") == str(version) and time.time() - d.get("t", 0) < 900 else 1
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"version": str(version), "n": n, "t": time.time()}, f)
    except OSError:
        pass


def attempt_clear(running_version, root=None):
    """After a start: if we are now at (or past) the version that was being applied, forget the attempts."""
    try:
        path = os.path.join(_root(root), ATTEMPT_FILE)
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
        if not is_newer(d.get("version"), running_version):
            os.remove(path)
    except (OSError, ValueError):
        pass


# ---------------------------------------------------------------- the hub's address: ONE signed message on ntfy
def _pointer_blob(url):
    return ("john76-hub|" + url).encode()


def publish_hub_pointer(ntfy, url):
    """Overseer: tell the Johns where the hub is (signed; the address changes whenever the tunnel restarts)."""
    import base64
    body = json.dumps({"v": 1, "kind": "john76-hub", "url": url, "t": int(time.time()),
                       "sig": base64.b64encode(sign_bytes(load_private_key(), _pointer_blob(url))).decode()},
                      separators=(",", ":"))
    ntfy.post_message(body, tags="john76-hub", title="John76 hub", force=True)
    note("hub", f"Hub announced at {url}")
    return True


def fetch_hub_pointer(ntfy, pub_b64):
    """Dweller: the newest hub address signed by the Overseer, or None."""
    import base64
    best = None
    for m in ntfy.poll_messages(tags="john76-hub"):
        url = m.get("url") if isinstance(m, dict) and m.get("kind") == "john76-hub" else None
        if not isinstance(url, str) or not re.fullmatch(r"https://[A-Za-z0-9.-]{3,100}(:[0-9]{1,5})?", url):
            continue
        try:
            from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
            Ed25519PublicKey.from_public_bytes(base64.b64decode(pub_b64)).verify(base64.b64decode(m.get("sig", "")),
                                                                                 _pointer_blob(url))
        except Exception:
            continue
        t = int(m.get("t", 0) or 0)
        if best is None or t >= best[0]:
            best = (t, url)
    return best[1] if best else None
