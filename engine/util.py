"""Shared helpers: paths, processes, disks, settings. Standard library only (Python 3.9+)."""
import json, os, re, subprocess, threading, time, shutil

HOME = os.environ.get("ATTIC_HOME") or os.path.expanduser("~")
TEST = "ATTIC_HOME" in os.environ
APPS_DIR = os.path.join(HOME, "Applications") if TEST else "/Applications"
SUPPORT = os.path.join(HOME, "Library/Application Support/Attic")
WORK = os.path.join(SUPPORT, "work")
os.makedirs(WORK, exist_ok=True)

GB = 1024 ** 3
DAY = 86400


class Problem(Exception):
    """An error whose text is meant to be read by the person using the app."""


def h(path):
    return os.path.join(HOME, path)


def tilde(path):
    return "~" + path[len(HOME):] if path == HOME or path.startswith(HOME + "/") else path


def run(args, timeout=60, **kw):
    try:
        r = subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout, **kw)
        return r.returncode, r.stdout.decode("utf-8", "replace"), r.stderr.decode("utf-8", "replace")
    except subprocess.TimeoutExpired:
        return 124, "", "timed out"
    except OSError as e:
        return 127, "", str(e)


CLOUD = (h("Library/CloudStorage"), h("Library/Mobile Documents/com~apple~CloudDocs"))


def personal(path):
    """Inside the home folder, a cloud drive or an external drive, and not in the system's part of it."""
    lib = h("Library")
    if any(path.startswith(c + "/") or path == c and c.endswith("CloudDocs") for c in CLOUD):
        return True
    return path.startswith(HOME + "/") and path != lib and not path.startswith(lib + "/") or path.startswith("/Volumes/") and len(path) > 9


def in_cloud_only(st):
    """True for a file whose contents are online. Opening it would download it."""
    return bool(getattr(st, "st_flags", 0) & 0x40000000)


def is_attic(folder):
    """True for a folder where Attic keeps copies. Older versions kept the marker, and a whole catalog, in _catalog."""
    return any(os.path.exists(os.path.join(folder, m)) for m in (".attic.json", "_catalog/attic.json"))


def read_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def write_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = "%s.%d.tmp" % (path, threading.get_ident())
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def human(n):
    for unit in ("bytes", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return "%d %s" % (n, unit) if unit == "bytes" or n >= 10 else "%.1f %s" % (n, unit)
        n /= 1024.0


def clean_name(name):
    """A file name that is valid on every drive format, including exFAT."""
    name = re.sub(r'[\x00-\x1f/\\:*?"<>|]', "-", name).strip(" .")
    return name[:180] or "Untitled"


def unique(path):
    if not os.path.lexists(path):
        return path
    stem, ext = os.path.splitext(path)
    if path.endswith(".tar.gz"):
        stem, ext = path[:-7], ".tar.gz"
    if len(ext) > 12 or os.path.isdir(path) and ext not in (".app",):
        stem, ext = path, ""
    n = 2
    while os.path.lexists("%s (%d)%s" % (stem, n, ext)):
        n += 1
    return "%s (%d)%s" % (stem, n, ext)


def du(path):
    """Bytes on disk, or None when macOS will not let us look."""
    code, out, err = run(["/usr/bin/du", "-skx", path], timeout=1800)
    try:
        return int(out.split()[0]) * 1024
    except (IndexError, ValueError):
        return None


trail = threading.local()  # trail.log collects [from, place in the Trash, file number], which is what Undo needs


def trash(path):
    """Move to the Trash. Never deletes."""
    if not os.path.lexists(path):
        return
    number = os.lstat(path).st_ino
    code, out, err = run(["/usr/bin/trash", "-v", path], timeout=600)
    where = out.strip().rpartition('" to "')[2].rstrip('"')
    if not os.path.lexists(path) and isinstance(getattr(trail, "log", None), list) and os.path.lexists(where) and os.lstat(where).st_ino == number:
        trail.log.append([path, where, number])
    if os.path.lexists(path) and not TEST:
        # Apps owned by the system need Finder, which asks for the admin password.
        script = 'on run argv\ntell application "Finder" to delete (POSIX file (item 1 of argv) as alias)\nend run'
        code, _, err = run(["/usr/bin/osascript", "-e", script, path], timeout=600)
    if os.path.lexists(path):
        raise Problem("macOS would not move %s to the Trash. Drag it there in Finder. (%s)"
                      % (tilde(path), err.strip()[:160] or "no reason given"))


def disk(path):
    u = shutil.disk_usage(path)
    return {"total": u.total, "free": u.free}


def filesystem(path):
    """(type, mount point) of the volume holding path."""
    path = os.path.realpath(path)
    best = ("unknown", "/")
    for line in run(["/sbin/mount"])[1].splitlines():
        m = re.match(r"^(.*?) on (.*) \((\w+)", line)
        if m and (path == m[2] or path.startswith(m[2].rstrip("/") + "/")) and len(m[2]) >= len(best[1]):
            best = (m[3], m[2])
    return best


def same_volume(a, b):
    try:
        return os.stat(a).st_dev == os.stat(b).st_dev
    except OSError:
        return False


def running_paths():
    return run(["/bin/ps", "-axo", "comm="])[1].splitlines()


class Settings:
    path = os.path.join(SUPPORT, "settings.json")

    def __init__(self):
        self.data = read_json(self.path, {})
        self.lock = threading.Lock()

    def get(self, key, default=None):
        return self.data.get(key, default)

    def set(self, **kw):
        with self.lock:
            self.data.update(kw)
            write_json(self.path, self.data)


settings = Settings()
now = time.time
