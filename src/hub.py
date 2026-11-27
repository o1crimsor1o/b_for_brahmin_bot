"""
The Overseer's hub: updates and the scoreboard without anybody's daily message limit.

Why: a free public message board (ntfy.sh) lets an anonymous sender publish 250 messages a day, shared by everyone
behind one IP. Updates (dozens of messages) and a scoreboard card every few minutes blow through that, and then every
post fails. So the traffic now goes to the Overseer's own John instead:

  Overseer's John  ->  a small web server (this file)  ->  a public tunnel (cloudflared "quick tunnel", no account)
  Vault Dwellers   ->  GET the signed update / the board, POST their card  ->  the Overseer's hub

The only thing that still goes through ntfy.sh is ONE signed pointer message ("the hub is at https://...") when the
tunnel address changes. Everything a Dweller downloads is checked against the Overseer's signature or hashes (see
update_delta.py), so the hub, the tunnel and anything in between are untrusted transport. The hub serves the same small
messages the old channel carried: nothing else about updates changed.

    hub.runtime().start()              # Overseer: server + tunnel (idempotent)
    hub.Channel(ntfy, pub_b64)         # Dweller: finds the hub through the pointer, same interface as a transport
"""
import gzip
import json
import os
import re
import subprocess
import sys
import threading
import time
from collections import defaultdict, deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import event_stats

PORT = 47631
STORE_FILE = "hub_store.json"
POINTER_FILE = "hub_pointer.json"
BLOB_DIR = "hub_blobs"
BLOB_RE = r"[0-9a-f]{64}"
BLOB_KEEP_S = 14 * 86400
POINTER_TAG = "john76-hub"
MESSAGE_MAX_AGE = 7 * 86400
MAX_MESSAGES = 500_000          # not a throttle: just a bound on memory (a push is a few hundred)
CARD_MAX_BYTES = 4096
RATE_PER_MIN = 120                   # requests per minute per client address (scoreboard / messages / pointer)
BLOB_RATE_PER_MIN = 20000            # update files: effectively unlimited (a full update is a few hundred requests)
CARD_MAX_AGE = 24 * 3600
POINTER_EVERY_S = 6 * 3600
URL_RE = re.compile(r"https://[a-z0-9][a-z0-9-]*\.trycloudflare\.com")


def _data_dir():
    return event_stats.data_dir()


# ---------------------------------------------------------------- what the hub keeps
class Store:
    """Messages (updates, names) and scoreboard cards, in memory, saved to one file so a restart loses nothing."""

    def __init__(self, path=None, persist=True):
        self.path = path or os.path.join(_data_dir(), STORE_FILE)
        self.persist = persist
        self.lock = threading.RLock()
        self.messages = []           # {"t": time, "tags": [...], "m": {...}}
        self.cards = {}              # id -> card
        self._dirty = False
        self._last_save = 0.0
        self.blobs = {}              # sha256 -> bytes, used when the store is not persisted (tests)
        self.blob_dir = os.path.join(os.path.dirname(self.path), BLOB_DIR)
        if persist:
            self._load()

    def _load(self):
        try:
            with open(self.path, encoding="utf-8") as f:
                d = json.load(f)
            if isinstance(d, dict):
                self.messages = [e for e in d.get("messages", []) if isinstance(e, dict) and isinstance(e.get("m"), dict)]
                self.cards = {k: v for k, v in (d.get("cards") or {}).items() if isinstance(v, dict)}
        except (OSError, ValueError):
            pass
        self._trim()

    def _trim(self, now=None):
        now = time.time() if now is None else now
        self.messages = [e for e in self.messages if now - e.get("t", 0) < MESSAGE_MAX_AGE][-MAX_MESSAGES:]
        self.cards = {k: v for k, v in self.cards.items() if now - v.get("t", 0) < CARD_MAX_AGE}

    def save(self, force=False):
        if not self.persist or not (self._dirty or force):
            return
        with self.lock:
            try:
                tmp = self.path + ".tmp"
                with open(tmp, "w", encoding="utf-8") as f:
                    json.dump({"messages": self.messages, "cards": self.cards}, f, separators=(",", ":"))
                os.replace(tmp, self.path)
                self._dirty = False
                self._last_save = time.time()
            except OSError:
                pass

    def _maybe_save(self):
        self._dirty = True
        if time.time() - self._last_save > 5:
            self.save()

    # ----- messages
    def add_message(self, body, tags=("john76",)):
        m = json.loads(body) if isinstance(body, (str, bytes)) else body
        if not isinstance(m, dict):
            raise ValueError("a message is a JSON object")
        if isinstance(tags, str):
            tags = [t.strip() for t in tags.split(",") if t.strip()]
        with self.lock:
            self.messages.append({"t": time.time(), "tags": list(tags), "m": m})
            self._trim()
            self._maybe_save()

    def get_messages(self, tags=None):
        want = [t for t in (tags or []) if t]
        with self.lock:
            return [e["m"] for e in self.messages if all(t in e.get("tags", []) for t in want)]

    # ----- files, by the sha256 of their content (any size: nothing here limits an update)
    def put_blob(self, h, data):
        import hashlib
        if hashlib.sha256(data).hexdigest() != h:
            raise ValueError("blob does not match its hash")
        if not self.persist:
            self.blobs[h] = bytes(data)
            return
        path = os.path.join(self.blob_dir, h)
        if os.path.isfile(path) and os.path.getsize(path) == len(data):
            os.utime(path, None)                       # already here: just mark it as still in use
            return
        os.makedirs(self.blob_dir, exist_ok=True)
        with open(path + ".part", "wb") as f:
            f.write(data)
        os.replace(path + ".part", path)

    def get_blob(self, h):
        if not re.fullmatch(BLOB_RE, str(h)):
            return None
        if not self.persist:
            return self.blobs.get(h)
        try:
            with open(os.path.join(self.blob_dir, h), "rb") as f:
                return f.read()
        except OSError:
            return None

    def prune_blobs(self, keep, max_age=BLOB_KEEP_S):
        """Delete files that no current update lists and that haven't been used for two weeks."""
        if not self.persist:
            for h in [h for h in self.blobs if h not in keep]:
                del self.blobs[h]
            return
        now = time.time()
        try:
            for name in os.listdir(self.blob_dir):
                path = os.path.join(self.blob_dir, name)
                if name not in keep and now - os.path.getmtime(path) > max_age:
                    os.remove(path)
        except OSError:
            pass

    # ----- cards
    def add_card(self, card, now=None):
        import highscores as hs
        c = hs.clean_card(dict(card))
        if not c:
            return False
        with self.lock:
            old = self.cards.get(c["id"])
            if old is None or c["t"] >= old.get("t", 0):
                self.cards[c["id"]] = c
                self._maybe_save()
        return True

    def get_cards(self):
        with self.lock:
            self._trim()
            return list(self.cards.values())


# ---------------------------------------------------------------- the web server
class RateLimit:
    def __init__(self, per_min=RATE_PER_MIN):
        self.per_min, self.hits, self.lock = per_min, defaultdict(deque), threading.Lock()

    def allow(self, who, now=None):
        now = time.time() if now is None else now
        with self.lock:
            q = self.hits[who]
            while q and now - q[0] > 60:
                q.popleft()
            if len(q) >= self.per_min:
                return False
            q.append(now)
            if len(self.hits) > 5000:
                self.hits.clear()
            return True


def _handler(store, limiter, blob_limiter=None):
    blob_limiter = blob_limiter or RateLimit(BLOB_RATE_PER_MIN)
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        server_version = "John76Hub/1"

        def log_message(self, *a):
            pass

        def _who(self):
            return self.headers.get("CF-Connecting-IP") or self.client_address[0]

        def _send(self, code, obj):
            data = json.dumps(obj, separators=(",", ":")).encode()
            headers = {"Content-Type": "application/json"}
            if len(data) > 1024 and "gzip" in (self.headers.get("Accept-Encoding") or ""):
                data = gzip.compress(data, 6)
                headers["Content-Encoding"] = "gzip"
            self.send_response(code)
            for k, v in headers.items():
                self.send_header(k, v)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _send_bytes(self, data):
            headers = {"Content-Type": "application/octet-stream"}
            if len(data) > 1024 and "gzip" in (self.headers.get("Accept-Encoding") or ""):
                z = gzip.compress(data, 3)
                if len(z) < len(data):
                    data, headers["Content-Encoding"] = z, "gzip"
            self.send_response(200)
            for k, v in headers.items():
                self.send_header(k, v)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            path, _, query = self.path.partition("?")
            if path.startswith("/blob/"):                  # updates are never throttled like the small requests are
                if not blob_limiter.allow(self._who()):
                    return self._send(429, {"error": "slow down"})
            elif not limiter.allow(self._who()):
                return self._send(429, {"error": "slow down"})
            if path == "/ping":
                return self._send(200, {"ok": 1, "hub": "john76", "t": int(time.time())})
            if path == "/messages":
                tags = []
                for part in query.split("&"):
                    if part.startswith("tags="):
                        tags = [t for t in part[5:].split(",") if re.fullmatch(r"[A-Za-z0-9_-]{1,40}", t)]
                return self._send(200, {"messages": store.get_messages(tags)})
            if path == "/cards":
                return self._send(200, {"cards": store.get_cards()})
            if path.startswith("/blob/"):
                data = store.get_blob(path[6:])
                if data is None:
                    return self._send(404, {"error": "no such file"})
                return self._send_bytes(data)
            return self._send(404, {"error": "not found"})

        def do_POST(self):
            if not limiter.allow(self._who()):
                return self._send(429, {"error": "slow down"})
            path = self.path.partition("?")[0]
            try:
                n = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                n = 0
            if path != "/card" or n <= 0 or n > CARD_MAX_BYTES:
                self.rfile.read(max(0, min(n, 65536)))
                return self._send(400 if path == "/card" else 404, {"error": "bad request"})
            try:
                card = json.loads(self.rfile.read(n))
            except ValueError:
                return self._send(400, {"error": "not json"})
            return self._send(200 if isinstance(card, dict) and store.add_card(card) else 400, {"ok": 1})

    return Handler


class Hub:
    """The local web server. start() returns once it is listening."""

    def __init__(self, store=None, port=PORT, host="127.0.0.1"):    # local only: the tunnel connects from this PC
        self.store = store or Store()
        self.port, self.host = port, host
        self.server = None
        self.thread = None

    def start(self):
        if self.server is not None:
            return self.port
        last = None
        for port in (self.port, self.port + 1, self.port + 2, 0):      # 0 = any free port
            try:
                self.server = ThreadingHTTPServer((self.host, port), _handler(self.store, RateLimit()))
                break
            except OSError as e:
                last = e
        if self.server is None:
            raise last
        self.server.daemon_threads = True
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, name="john76-hub", daemon=True)
        self.thread.start()
        return self.port

    def stop(self):
        if self.server is not None:
            self.server.shutdown()
            self.server.server_close()
            self.server = None
        self.store.save(force=True)


# ---------------------------------------------------------------- the public tunnel (cloudflared quick tunnel)
def tunnel_binary_name():
    import platform
    arm = platform.machine().lower() in ("arm64", "aarch64")
    if sys.platform == "win32":
        return "cloudflared-windows-amd64.exe"
    return "cloudflared-linux-arm64" if arm else "cloudflared-linux-amd64"


def parse_tunnel_url(line):
    m = URL_RE.search(line or "")
    return m.group(0) if m else None


class Tunnel:
    """
    Keeps `cloudflared tunnel --url http://127.0.0.1:<port>` running (downloading it once, no account needed) and
    reports the public https address. If it dies it is restarted, with a growing pause.
    """

    def __init__(self, port, tools_dir, on_url=None):
        self.port, self.tools_dir, self.on_url = port, tools_dir, on_url
        self.url, self.status, self.proc = None, "tunnel not started", None
        self._stop = threading.Event()
        self.thread = None

    def start(self):
        if self.thread is None:
            self.thread = threading.Thread(target=self._run, name="john76-tunnel", daemon=True)
            self.thread.start()

    def stop(self):
        self._stop.set()
        try:
            if self.proc is not None:
                self.proc.terminate()
        except Exception:
            pass

    def binary(self):
        name = tunnel_binary_name()
        exe = os.path.join(self.tools_dir, "cloudflared.exe" if sys.platform == "win32" else "cloudflared")
        if os.path.isfile(exe) and os.path.getsize(exe) > 5_000_000:
            return exe
        self.status = "downloading the tunnel program (once, about 30 MB) ..."
        try:
            import requests
            os.makedirs(self.tools_dir, exist_ok=True)
            url = f"https://github.com/cloudflare/cloudflared/releases/latest/download/{name}"
            with requests.get(url, stream=True, timeout=60, headers={"User-Agent": "John76-Hub/1"}) as r:
                r.raise_for_status()
                with open(exe + ".part", "wb") as f:
                    for chunk in r.iter_content(1 << 16):
                        f.write(chunk)
            if os.path.getsize(exe + ".part") < 5_000_000:
                raise OSError("the download was too small")
            os.replace(exe + ".part", exe)
            if sys.platform != "win32":
                os.chmod(exe, 0o755)
            return exe
        except Exception as e:
            self.status = f"couldn't get the tunnel program ({type(e).__name__}: {e})"
            return None

    def _run(self):
        pause = 15
        while not self._stop.is_set():
            exe = self.binary()
            if exe is None:
                self._stop.wait(300)
                continue
            self.status = "starting the tunnel ..."
            try:
                flags = 0x08000000 if sys.platform == "win32" else 0        # CREATE_NO_WINDOW
                self.proc = subprocess.Popen([exe, "tunnel", "--no-autoupdate", "--url", f"http://127.0.0.1:{self.port}"],
                                             stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, creationflags=flags,
                                             text=True, errors="replace")
                for line in self.proc.stderr:
                    url = parse_tunnel_url(line)
                    if url and url != self.url:
                        self.url, self.status = url, f"online at {url}"
                        pause = 15
                        if self.on_url:
                            try:
                                self.on_url(url)
                            except Exception:
                                pass
                    if self._stop.is_set():
                        break
            except Exception as e:
                self.status = f"tunnel error ({type(e).__name__}: {e})"
            self.url = None
            if not self._stop.is_set():
                self.status = f"tunnel stopped, restarting in {pause}s"
                self._stop.wait(pause)
                pause = min(300, pause * 2)


# ---------------------------------------------------------------- the Overseer's side
class LocalTransport:
    """What publish_update() posts to on the Overseer: the hub's own store. No limits, nothing leaves the machine."""
    uses_budget = False

    def __init__(self, store):
        self.store = store

    def post_message(self, body, tags="john76", title=""):
        self.store.add_message(body, tags)
        return True

    def poll_messages(self, tags=None, since=None):
        return self.store.get_messages([t for t in str(tags or "").split(",") if t])

    def put_blob(self, h, data):
        self.store.put_blob(h, data)

    def prune_blobs(self, keep):
        self.store.prune_blobs(keep)


class Runtime:
    """One hub + tunnel per Overseer John."""

    def __init__(self):
        self.hub, self.tunnel, self.pointer_t, self.ntfy = None, None, 0.0, None
        self.lock = threading.Lock()

    def start(self, ntfy_transport=None, tools_dir=None, tunnel=True):
        with self.lock:
            self.ntfy = ntfy_transport or self.ntfy
            if self.hub is None:
                self.hub = Hub()
                self.hub.start()
            if tunnel and self.tunnel is None:
                tools = tools_dir or os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools")
                self.tunnel = Tunnel(self.hub.port, tools, on_url=self._announce)
                self.tunnel.start()
        return self.hub

    @property
    def store(self):
        return self.hub.store if self.hub else None

    def public_url(self):
        return self.tunnel.url if self.tunnel else None

    def status(self):
        if self.hub is None:
            return "hub not running"
        return self.tunnel.status if self.tunnel else f"hub on port {self.hub.port} (no tunnel)"

    def _announce(self, url):
        """The tunnel address changed (or the tunnel just came up): one signed pointer message tells the Johns."""
        import update_push
        if self.ntfy is None:
            return
        try:
            update_push.publish_hub_pointer(self.ntfy, url)
            self.pointer_t = time.time()
        except Exception as e:
            update_push.note("error", f"Couldn't announce the hub address: {e}")

    def keepalive(self):
        """Call now and then: re-announce the address every few hours (the channel only remembers ~12 h)."""
        url = self.public_url()
        if url and time.time() - self.pointer_t >= POINTER_EVERY_S:
            self._announce(url)

    def reachable(self):
        """Is the hub reachable the way a Dweller reaches it (through the tunnel)? (ok, text)"""
        url = self.public_url()
        if not url:
            return False, self.status()
        try:
            import requests
            r = requests.get(url + "/ping", timeout=12)
            return (r.status_code == 200 and r.json().get("hub") == "john76"), f"{url} answered {r.status_code}"
        except Exception as e:
            return False, f"{url} did not answer ({type(e).__name__})"


_runtime = Runtime()


def runtime():
    return _runtime


# ---------------------------------------------------------------- the Dweller's side
class Channel:
    """
    What a Vault Dweller talks to. It finds the Overseer's hub through the signed pointer on the ntfy channel (cached
    in hub_pointer.json), then speaks plain HTTP to it. Same interface as the old transport (poll_messages), plus the
    scoreboard (post_card / cards). Raises OSError when the hub can't be reached.
    """
    uses_budget = False

    def __init__(self, ntfy_transport, pub_b64, timeout=12):
        self.ntfy, self.pub, self.timeout = ntfy_transport, pub_b64, timeout
        self._url, self._last_refresh = None, 0.0
        self._session = None
        self.hub_ok = True            # did the last read of the hub work? (False = it was read from the public channel)

    # ----- finding the hub
    def _pointer_path(self):
        return os.path.join(_data_dir(), POINTER_FILE)

    def cached_url(self):
        if self._url:
            return self._url
        try:
            with open(self._pointer_path(), encoding="utf-8") as f:
                self._url = (json.load(f) or {}).get("url")
        except (OSError, ValueError):
            pass
        return self._url

    def refresh_pointer(self, force=False):
        if not force and time.time() - self._last_refresh < 300:
            return self._url
        self._last_refresh = time.time()
        import update_push
        url = update_push.fetch_hub_pointer(self.ntfy, self.pub)
        if url:
            self._url = url
            try:
                with open(self._pointer_path(), "w", encoding="utf-8") as f:
                    json.dump({"url": url, "t": time.time()}, f)
            except OSError:
                pass
        return self._url

    # ----- talking to it
    def _http(self):
        if self._session is None:
            import requests
            self._session = requests.Session()
            self._session.headers["User-Agent"] = "John76-Hub/1"
        return self._session

    def _request(self, method, path, **kw):
        last = None
        for attempt in (0, 1):
            url = self.cached_url() if attempt == 0 else self.refresh_pointer(force=True)
            if not url:
                url = self.refresh_pointer()
            if not url:
                last = "the Overseer's hub address isn't known yet"
                continue
            try:
                r = self._http().request(method, url + path, timeout=self.timeout, **kw)
                if r.status_code == 200:
                    return r.json()
                last = f"hub answered HTTP {r.status_code}"
            except Exception as e:
                last = f"hub unreachable ({type(e).__name__})"
        raise OSError(last or "hub unreachable")

    def poll_messages(self, tags=None, since=None):
        """
        The hub's messages. Updates are also read from the public channel when the hub is off (the Overseer's PC is
        not always on) or has none: that is where seeding Johns re-post them. Safe because every message is verified
        (signature + hashes) by whoever uses it; the channel is untrusted transport, like the hub.
        """
        q = f"?tags={tags}" if tags else ""
        hub_msgs, err = None, None
        try:
            hub_msgs = [m for m in self._request("GET", "/messages" + q).get("messages", []) if isinstance(m, dict)]
            self.hub_ok = True
        except OSError as e:
            self.hub_ok, err = False, e
        updates = not tags or "update" in str(tags)
        if hub_msgs is not None and (not updates or any(m.get("kind") == "john76-update2" for m in hub_msgs)):
            return hub_msgs
        if not updates:
            raise err
        try:
            seeded = [m for m in self.ntfy.poll_messages(tags=tags or None) if isinstance(m, dict)]
        except Exception:
            if hub_msgs is not None:
                return hub_msgs
            raise err
        return (hub_msgs or []) + seeded

    def get_blob(self, h):
        """
        One file of an update, by the sha256 of its content (the caller checks the hash). Any size, no limits: a
        'slow down' (HTTP 429) is waited out and retried, a dead address is looked up again through the pointer.
        Returns None if the hub doesn't have it; raises OSError if the hub can't be reached.
        """
        last = None
        for attempt in (0, 1):
            url = self.cached_url() if attempt == 0 else self.refresh_pointer(force=True)
            if not url:
                url = self.refresh_pointer()
            if not url:
                last = "the Overseer's hub address isn't known yet"
                continue
            for wait in (0, 1, 2, 4, 8, 8):
                if wait:
                    time.sleep(wait)
                try:
                    r = self._http().get(f"{url}/blob/{h}", timeout=max(self.timeout, 60))
                except Exception as e:
                    last = f"hub unreachable ({type(e).__name__})"
                    break
                if r.status_code == 200:
                    return r.content
                if r.status_code == 404:
                    return None
                last = f"hub answered HTTP {r.status_code}"
                if r.status_code != 429:
                    break
        raise OSError(last or "hub unreachable")

    def post_card(self, card):
        body = json.dumps(card, separators=(",", ":"))
        if len(body.encode()) > CARD_MAX_BYTES:
            return False
        return bool(self._request("POST", "/card", data=body.encode(), headers={"Content-Type": "application/json"}).get("ok"))

    def cards(self):
        return [c for c in self._request("GET", "/cards").get("cards", []) if isinstance(c, dict)]

    def post_message(self, *a, **k):
        raise OSError("only the Overseer publishes updates")


class LocalBoardHub:
    """The Overseer's own John posts its card straight into the hub store and reads the merged board from it."""

    def __init__(self, store):
        self.store = store

    def post_card(self, card):
        return self.store.add_card(card)

    def cards(self):
        return self.store.get_cards()
