"""
UniMap (Nexus Fallout 76 mod 1534, "Uni Map - Multi Map Extender") installer.

The Scrap Bot's "walk to a scrap bench" opens UniMap's Quick FT panel, so every install needs the mod. What the mod's page
says an install is (the manual method; UniMapMgr only automates the same two steps):

  1. copy UniMap.ba2, UniMapSampleMap4K.ba2 and UniMapConfig.xml, and the folders UniMap_MapBooks and UniMap_Custom,
     into the game's **Data** folder (the folder next to Fallout76.exe);
  2. list the two .ba2 files in Fallout76Custom.ini (Project76Custom.ini on the Microsoft Store / Game Pass version),
     in the folder next to Fallout76Prefs.ini (Documents\\My Games\\Fallout 76):
         [Archive]
         sResourceArchive2List = UniMap.ba2, UniMapSampleMap4K.ba2

No other mod is needed. The bot knows both folders already (the Fallout76.exe and Fallout76Prefs.ini paths in the
Configuration tab), so this finds them from those two paths.

The download itself needs a Nexus login (free accounts download in the browser), so the bot can't fetch it by itself:
  * find_archive() looks for the downloaded archive in the app's own `mods` folder and in the Downloads folder;
  * install() copies it in; ensure() does the whole check -> find -> install -> INI fix;
  * the Configuration tab has an Install button (and asks for the file if none was found).

    unimap_install.status(exe, prefs)            -> Status (what is installed, what is missing, a one-line text)
    unimap_install.ensure(exe, prefs, log=print) -> (ok, text): installs / repairs what it can
    unimap_install.install(exe, prefs, archive)  -> (ok, text)
"""
import glob
import logging
import os
import shutil
import subprocess
import tempfile
import zipfile

log = logging.getLogger("Fo76Bot")

NEXUS_URL = "https://www.nexusmods.com/fallout76/mods/1534?tab=files"
MOD_ID = "1534"
MAIN_BA2 = "UniMap.ba2"
BA2S = ("UniMap.ba2", "UniMapSampleMap4K.ba2")       # in this order in the INI, as the mod's page shows
CONFIG_XML = "UniMapConfig.xml"
FOLDERS = ("UniMap_MapBooks", "UniMap_Custom")
INI_SECTION = "Archive"
INI_KEY = "sResourceArchive2List"
ARCHIVE_EXTS = (".zip", ".7z", ".rar")
HERE = os.path.dirname(os.path.abspath(__file__))
PROJECT = os.path.dirname(HERE)
BUNDLE_DIR = os.path.join(PROJECT, "mods")           # an archive put here (or shipped in an update) installs by itself


# ---------------------------------------------------------------- where things go
def data_dir(exe):
    """The game's Data folder: next to Fallout76.exe (Steam), Project76_GamePass.exe (Game Pass)."""
    if not exe:
        return None
    d = os.path.join(os.path.dirname(os.path.abspath(exe)), "Data")
    return d if os.path.isdir(d) else None


def custom_ini_path(prefs, exe=None):
    """Fallout76Custom.ini beside Fallout76Prefs.ini; Project76Custom.ini where the Prefs file is Project76Prefs.ini
    (Microsoft Store / Game Pass) or the game is Project76*.exe."""
    if not prefs:
        return None
    folder, name = os.path.split(os.path.abspath(prefs))
    project = name.lower().startswith("project76") or \
        (exe and os.path.basename(exe).lower().startswith("project76"))
    return os.path.join(folder, "Project76Custom.ini" if project else "Fallout76Custom.ini")


# ---------------------------------------------------------------- the INI
def _split_list(value):
    return [p.strip() for p in value.split(",") if p.strip()]


def read_ini_list(ini):
    """The entries of [Archive] sResourceArchive2List in `ini` ([] if the file / key isn't there)."""
    try:
        text = open(ini, "r", encoding="utf-8-sig", errors="replace").read()
    except OSError:
        return []
    in_sec = False
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("["):
            in_sec = s.strip("[] \t").lower() == INI_SECTION.lower()
            continue
        if in_sec and "=" in s and not s.startswith((";", "#")):
            k, v = s.split("=", 1)
            if k.strip().lower() == INI_KEY.lower():
                return _split_list(v)
    return []


def update_ini(ini, names=BA2S):
    """
    Make sure `names` are in [Archive] sResourceArchive2List, keeping every entry already there (other mods) and its
    order, adding only what's missing at the end. Creates the file / section / key if needed, keeps the file's line
    endings and BOM, and saves a one-time backup (<ini>.brahminbak; an older <ini>.john76bak counts). Returns True if it changed the file.
    """
    raw = b""
    try:
        with open(ini, "rb") as f:
            raw = f.read()
    except FileNotFoundError:
        pass                    # an unreadable ini raises: writing over it would lose the player's settings
    bom = raw.startswith(b"\xef\xbb\xbf")
    text = raw.decode("utf-8-sig", errors="replace")
    eol = "\r\n" if "\r\n" in text or not text else "\n"
    lines = text.replace("\r\n", "\n").split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    sec_at = key_at = None
    in_sec = False
    for i, line in enumerate(lines):
        s = line.strip()
        if s.startswith("["):
            in_sec = s.strip("[] \t").lower() == INI_SECTION.lower()
            if in_sec and sec_at is None:
                sec_at = i
            continue
        if in_sec and key_at is None and "=" in s and not s.startswith((";", "#")):
            if s.split("=", 1)[0].strip().lower() == INI_KEY.lower():
                key_at = i
    if key_at is not None:
        k, v = lines[key_at].split("=", 1)
        cur = _split_list(v)
        have = {c.lower() for c in cur}
        add = [n for n in names if n.lower() not in have]
        if not add:
            return False
        lines[key_at] = f"{k.strip()} = {', '.join(cur + add)}"
    elif sec_at is not None:
        lines.insert(sec_at + 1, f"{INI_KEY} = {', '.join(names)}")
    else:
        if lines and lines[-1].strip():
            lines.append("")
        lines += [f"[{INI_SECTION}]", f"{INI_KEY} = {', '.join(names)}"]
    folder = os.path.dirname(ini)
    if folder:
        os.makedirs(folder, exist_ok=True)
    bak = ini + ".brahminbak"
    if raw and not os.path.exists(bak) and not os.path.exists(ini + ".john76bak"):
        try:
            shutil.copyfile(ini, bak)
        except OSError as e:
            log.warning(f"UniMap: couldn't back up {ini}: {e}")
    out = eol.join(lines) + eol
    with open(ini, "wb") as f:
        f.write((b"\xef\xbb\xbf" if bom else b"") + out.encode("utf-8"))
    return True


# ---------------------------------------------------------------- status
class Status:
    def __init__(self, data, ini, files, config, listed, problems):
        self.data, self.ini, self.files, self.config, self.listed = data, ini, files, config, listed
        self.problems = problems

    @property
    def ok(self):
        return self.files and self.config and self.listed

    @property
    def text(self):
        if self.ok:
            return "UniMap is installed."
        return "UniMap: " + "; ".join(self.problems) + "."

    def __repr__(self):
        return f"Status(ok={self.ok}, {self.text!r})"


def status(exe, prefs):
    data = data_dir(exe)
    ini = custom_ini_path(prefs, exe)
    problems = []
    if not data:
        problems.append("the game's Data folder wasn't found (check the Fallout76.exe path)")
        files = config = False
    else:
        files = all(os.path.isfile(os.path.join(data, b)) for b in BA2S)
        config = os.path.isfile(os.path.join(data, CONFIG_XML))
        if not files:
            missing = [b for b in BA2S if not os.path.isfile(os.path.join(data, b))]
            problems.append("missing in Data: " + ", ".join(missing))
        if not config:
            problems.append(f"{CONFIG_XML} is missing from Data")
    listed_names = {n.lower() for n in read_ini_list(ini)} if ini else set()
    listed = all(b.lower() in listed_names for b in BA2S)
    if not ini:
        problems.append("the Fallout76Prefs.ini path isn't set")
    elif not listed:
        problems.append(f"not listed in {os.path.basename(ini)}")
    return Status(data, ini, files, config, listed, problems)


# ---------------------------------------------------------------- the archive
def downloads_dirs():
    out = []
    home = os.path.expanduser("~")
    out.append(os.path.join(home, "Downloads"))
    seen, res = set(), []
    for d in out:
        d = os.path.normpath(d)
        if d not in seen and os.path.isdir(d):
            seen.add(d)
            res.append(d)
    return res


def _looks_like_unimap(name):
    n = name.lower()
    if not n.endswith(ARCHIVE_EXTS):
        return False
    if "mapbook" in n and "unimap" not in n.replace("_", ""):
        return False
    # Nexus names downloads "<Mod name>-<mod id>-<version>-<timestamp>.zip"
    return f"-{MOD_ID}-" in n or "unimap" in n.replace(" ", "").replace("_", "").replace("-", "")


def _tar():
    """bsdtar reads zip, 7z and rar; GNU tar only tar archives (zip is read with zipfile first), so bsdtar first."""
    return shutil.which("bsdtar") or shutil.which("tar")


def list_archive(path):
    """File names inside the archive ([] when it can't be read)."""
    try:
        if path.lower().endswith(".zip") and zipfile.is_zipfile(path):
            with zipfile.ZipFile(path) as z:
                return z.namelist()
    except (OSError, zipfile.BadZipFile) as e:
        log.debug(f"UniMap: couldn't list {path}: {e}")
        return []
    tar = _tar()
    if tar:
        try:
            r = subprocess.run([tar, "-tf", path], capture_output=True, text=True, timeout=60)
            if r.returncode == 0:
                return [l.strip() for l in r.stdout.splitlines() if l.strip()]
            log.debug(f"UniMap: {tar} couldn't list {path}: {r.stderr.strip()[:200]}")
        except (OSError, subprocess.SubprocessError) as e:
            log.debug(f"UniMap: {tar} couldn't list {path}: {e}")
    return []


def is_unimap_archive(path):
    return any(os.path.basename(n.rstrip("/")).lower() == MAIN_BA2.lower() for n in list_archive(path))


def find_archive(extra_dirs=()):
    """The newest downloaded UniMap archive (one that really contains UniMap.ba2), or None."""
    cands = []
    for d in [BUNDLE_DIR, *extra_dirs, *downloads_dirs()]:
        if not os.path.isdir(d):
            continue
        for p in glob.glob(os.path.join(d, "*")):
            if os.path.isfile(p) and _looks_like_unimap(os.path.basename(p)):
                try:
                    cands.append((os.path.getmtime(p), p))
                except OSError:
                    pass
    for _, p in sorted(cands, reverse=True):
        if is_unimap_archive(p):
            return p
    return None


def _extract(archive, dest):
    if archive.lower().endswith(".zip") and zipfile.is_zipfile(archive):
        with zipfile.ZipFile(archive) as z:
            for m in z.namelist():           # no path escapes
                target = os.path.normpath(os.path.join(dest, m))
                if not target.startswith(os.path.normpath(dest) + os.sep) and target != os.path.normpath(dest):
                    raise ValueError(f"unsafe path in the archive: {m}")
            z.extractall(dest)
        return
    tar = _tar()
    if not tar:
        raise RuntimeError("This is a .7z / .rar file and this PC has no tool to open it. Download the .zip "
                           "version of the file, or extract it yourself and drop the folder into the app's mods folder.")
    r = subprocess.run([tar, "-xf", archive, "-C", dest], capture_output=True, text=True, timeout=300)
    if r.returncode != 0:
        raise RuntimeError("Couldn't open the archive: " + (r.stderr or r.stdout).strip()[:200])


def _mod_root(folder):
    """The folder inside an extracted archive that holds UniMap.ba2 (the files may sit in a sub folder)."""
    for root, _dirs, files in os.walk(folder):
        if any(f.lower() == MAIN_BA2.lower() for f in files):
            return root
    return None


def _copy_tree_missing(src, dst):
    """Copy files that aren't in dst yet (never overwrite a map book the player edited)."""
    n = 0
    for root, _dirs, files in os.walk(src):
        rel = os.path.relpath(root, src)
        out = dst if rel == "." else os.path.join(dst, rel)
        os.makedirs(out, exist_ok=True)
        for f in files:
            t = os.path.join(out, f)
            if not os.path.exists(t):
                shutil.copy2(os.path.join(root, f), t)
                n += 1
    return n


def copy_mod(root, data):
    """Copy the mod's files from `root` into the game's Data folder. The .ba2 files are always replaced (this is how
    UniMap is updated); UniMapConfig.xml and the two folders only get what is missing (they hold the player's own
    map book list / custom maps)."""
    done = []
    for name in os.listdir(root):
        src = os.path.join(root, name)
        low = name.lower()
        if os.path.isfile(src) and low.endswith(".ba2"):
            shutil.copy2(src, os.path.join(data, name))
            done.append(name)
        elif os.path.isfile(src) and low == CONFIG_XML.lower():
            if not os.path.exists(os.path.join(data, name)):
                shutil.copy2(src, os.path.join(data, name))
                done.append(name)
        elif os.path.isdir(src) and name in FOLDERS:
            if _copy_tree_missing(src, os.path.join(data, name)):
                done.append(name + "/")
    return done


# ---------------------------------------------------------------- the whole thing
def install(exe, prefs, archive):
    """Install UniMap from the downloaded `archive`. Returns (ok, text)."""
    data = data_dir(exe)
    if not data:
        return False, "The game's Data folder wasn't found: check the Fallout76.exe path in Configuration."
    ini = custom_ini_path(prefs, exe)
    if not ini:
        return False, "The Fallout76Prefs.ini path isn't set: check it in Configuration."
    if not archive or not os.path.isfile(archive):
        return False, "No UniMap archive to install."
    tmp = tempfile.mkdtemp(prefix="brahmin_unimap_")
    try:
        _extract(archive, tmp)
        root = _mod_root(tmp)
        if not root:
            return False, "That archive has no UniMap.ba2 in it: it isn't the Uni Map main file."
        try:
            done = copy_mod(root, data)
        except PermissionError:
            return False, "B for Brahmin isn't allowed to write to the game's Data folder (is the game running, or is the " \
                          "folder read-only?). Close the game and try again."
        missing = [b for b in BA2S if not os.path.isfile(os.path.join(data, b))]
        if missing:
            return False, "The archive didn't contain " + ", ".join(missing) + ": download the Uni Map MAIN file."
        try:
            changed = update_ini(ini)
        except PermissionError:
            return False, f"Couldn't write {ini} (is it read-only?)."
        st = status(exe, prefs)
        bits = ["copied " + ", ".join(done) if done else "files already in Data",
                f"{os.path.basename(ini)} updated" if changed else f"{os.path.basename(ini)} already listed them"]
        if not st.ok:
            return False, "Installed, but: " + st.text
        return True, "UniMap installed (" + "; ".join(bits) + "). Restart the game if it is running."
    except Exception as e:
        return False, f"UniMap install failed: {e}"
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def ensure(exe, prefs, log=print, extra_dirs=()):
    """
    Check, and fix what can be fixed without the player:
      * all there                          -> nothing to do
      * files in Data but not in the INI   -> add them to the INI
      * files missing                      -> look for the downloaded archive (the app's mods folder, Downloads) and
                                              install it; none found -> say where to get it
    Returns (ok, text).
    """
    st = status(exe, prefs)
    if st.ok:
        return True, st.text
    if st.data and st.files and st.config and st.ini and not st.listed:
        try:
            update_ini(st.ini)
            st = status(exe, prefs)
            if st.ok:
                log(f"UniMap: added it to {os.path.basename(st.ini)}.")
                return True, "UniMap was in Data but not in " + os.path.basename(st.ini) + ": fixed. " \
                                                                                     "Restart the game if it is running."
        except OSError as e:
            return False, f"Couldn't write {st.ini}: {e}"
    archive = find_archive(extra_dirs)
    if archive:
        log(f"UniMap: installing from {archive}")
        return install(exe, prefs, archive)
    return False, st.text + " Download the Uni Map main file from Nexus (button below), then press Install."
