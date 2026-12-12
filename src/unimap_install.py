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
import stat
import subprocess
import tempfile
import zipfile

import game_ini

# Used by both the Control Panel and the doctor.
log = logging.getLogger("Fo76Bot")

# The mod's files page, opened by the Configuration tab's button.
NEXUS_URL = "https://www.nexusmods.com/fallout76/mods/1534?tab=files"
# The mod's number on Nexus: it is in the names of downloaded files.
MOD_ID = "1534"
# The file that tells a UniMap download from any other archive.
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
    """"a, b" -> ["a", "b"]."""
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
    doc = game_ini.IniText(ini)
    lines = doc.lines
    sec_at = key_at = None
    in_sec = False
    for i, line in enumerate(lines):
        name = game_ini.section_name(line)
        if name is not None:
            in_sec = name.lower() == INI_SECTION.lower()
            if in_sec and sec_at is None:
                sec_at = i
            continue
        key = game_ini.key_of(line)
        if in_sec and key_at is None and key is not None and key.lower() == INI_KEY.lower():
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
    doc.save()
    return True


# ---------------------------------------------------------------- status
class Status:
    """What is installed: `data` and `ini` are the paths found (None if not), `files` / `config` / `listed` whether the .ba2
    files, the XML and the INI entries are there, `problems` what is missing, in words.
    """
    def __init__(self, data, ini, files, config, listed, problems):
        """Built by status()."""
        self.data, self.ini, self.files, self.config, self.listed = data, ini, files, config, listed
        self.problems = problems

    @property
    def ok(self):
        """True if nothing is missing."""
        return self.files and self.config and self.listed

    @property
    def text(self):
        """One line for the Configuration tab."""
        if self.ok:
            return "UniMap is installed."
        return "UniMap: " + "; ".join(self.problems) + "."

    def __repr__(self):
        """Short form for logs and test failures."""
        return f"Status(ok={self.ok}, {self.text!r})"


def status(exe, prefs):
    """Look at the install without changing anything. Returns a Status."""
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
    """Folders the browser may have saved the download in."""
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
    """True if a file name could be the UniMap download (not only the map books, which are a separate file)."""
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
    """True if the archive has UniMap.ba2 in it."""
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


def _check_extracted_tree(dest):
    """Raise ValueError if the folder holds anything but real folders and files with a single link.

    A link in a downloaded archive could otherwise make the copy read or write outside these folders.
    """
    for root, dirs, files in os.walk(dest, followlinks=False):
        for name in dirs:
            if not stat.S_ISDIR(os.lstat(os.path.join(root, name)).st_mode):
                raise ValueError(f"archive contains a linked folder: {name}")
        for name in files:
            entry = os.lstat(os.path.join(root, name))
            if not stat.S_ISREG(entry.st_mode) or entry.st_nlink != 1:
                raise ValueError(f"archive contains a linked or special file: {name}")


def _extract(archive, dest):
    """Unpack the archive into `dest`.

    Raises ValueError for unsafe paths, links, or an archive bigger than the free space; RuntimeError when no tool can open it.
    """
    if archive.lower().endswith(".zip") and zipfile.is_zipfile(archive):
        with zipfile.ZipFile(archive) as z:
            available = shutil.disk_usage(dest).free
            total = 0
            for entry in z.infolist():
                name = entry.filename.replace(chr(92), "/")
                parts = name.split("/")
                if name.startswith("/") or ".." in parts or ":" in parts[0]:
                    raise ValueError(f"unsafe path in the archive: {entry.filename}")
                mode = stat.S_IFMT(entry.external_attr >> 16)
                if mode not in (0, stat.S_IFREG, stat.S_IFDIR):
                    raise ValueError(f"archive contains a linked or special file: {entry.filename}")
                total += entry.file_size
            if total > available:
                raise ValueError("Not enough space to unpack UniMap.")
            z.extractall(dest)
    else:
        tar = _tar()
        if not tar:
            raise RuntimeError("This is a .7z / .rar file and this PC has no tool to open it. Download the .zip "
                               "version of the file, or extract it yourself and drop the folder into the app's mods folder.")
        r = subprocess.run([tar, "-xf", archive, "-C", dest], capture_output=True, text=True, timeout=300)
        if r.returncode != 0:
            raise RuntimeError("Couldn't open the archive: " + (r.stderr or r.stdout).strip()[:200])
    _check_extracted_tree(dest)


def _mod_root(folder):
    """The folder inside an extracted archive that holds UniMap.ba2 (the files may sit in a sub folder)."""
    for root, _dirs, files in os.walk(folder):
        if any(f.lower() == MAIN_BA2.lower() for f in files):
            return root
    return None


def _real_directory(path):
    """Raise ValueError if `path` is a link or not a folder."""
    if not stat.S_ISDIR(os.lstat(path).st_mode):
        raise ValueError(f"expected a real folder: {path}")


def _copy_file(source, target, replace):
    """Copy one file into place atomically. True if it was written, False if it was already there and `replace` is off.

    Raises ValueError if the source or what is in the way is a link or a special file.
    """
    try:
        entry = os.lstat(target)
    except FileNotFoundError:
        pass
    else:
        if not stat.S_ISREG(entry.st_mode):
            raise ValueError(f"a link or special file is in the way: {target}")
        if not replace:
            return False

    with os.fdopen(os.open(source, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as reader:
        entry = os.fstat(reader.fileno())
        if not stat.S_ISREG(entry.st_mode) or entry.st_nlink != 1:
            raise ValueError(f"expected a regular archive file: {source}")
        with tempfile.NamedTemporaryFile(dir=os.path.dirname(target), delete=False) as staged:
            temporary = staged.name
            try:
                shutil.copyfileobj(reader, staged)
                os.fchmod(staged.fileno(), stat.S_IMODE(entry.st_mode) & 0o666)
                staged.close()
                if replace:
                    os.replace(temporary, target)
                else:
                    try:
                        os.link(temporary, target)
                    except FileExistsError:
                        return False
                return True
            finally:
                if os.path.lexists(temporary):
                    os.unlink(temporary)


def _copy_tree_missing(src, dst):
    """Copy missing files without following links in the game's Data folder."""
    os.makedirs(dst, exist_ok=True)
    _real_directory(dst)
    copied = 0
    for root, dirs, files in os.walk(src, followlinks=False):
        rel = os.path.relpath(root, src)
        out = dst if rel == "." else os.path.join(dst, rel)
        _real_directory(out)
        for name in dirs:
            folder = os.path.join(out, name)
            os.makedirs(folder, exist_ok=True)
            _real_directory(folder)
        for name in files:
            copied += _copy_file(os.path.join(root, name), os.path.join(out, name), replace=False)
    return copied


def copy_mod(root, data):
    """Replace UniMap's own archives and add missing player settings. Any other archive in the download is left out,
    so a repacked download can never overwrite the game's archives."""
    _real_directory(data)
    _check_extracted_tree(root)
    done = []
    for name in os.listdir(root):
        src = os.path.join(root, name)
        target = os.path.join(data, name)
        low = name.lower()
        if os.path.isfile(src) and low in {b.lower() for b in BA2S}:
            _copy_file(src, target, replace=True)
            done.append(name)
        elif os.path.isfile(src) and low == CONFIG_XML.lower():
            if _copy_file(src, target, replace=False):
                done.append(name)
        elif os.path.isdir(src) and name in FOLDERS:
            if _copy_tree_missing(src, target):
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
            return False, "B for Brahmin Bot isn't allowed to write to the game's Data folder (is the game running, or is the " \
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
