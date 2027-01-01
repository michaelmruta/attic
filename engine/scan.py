"""Finds what is on this Mac and explains each item: what it is, and whether it matters."""
import hashlib, json, os, plistlib, re, struct, threading, time
from concurrent.futures import ThreadPoolExecutor
import makers, models
from util import (APPS_DIR, DAY, GB, HOME, SUPPORT, Problem, du, h, now, read_json, run, running_paths, settings,
                  tilde, write_json)

MB = 1024 ** 2
MARKERS = {"package.json", ".git", "Cargo.toml", "pyproject.toml", "requirements.txt", "go.mod", "Podfile", "Gemfile",
           "composer.json", "pubspec.yaml", "Package.swift", "index.html", "project.godot", "app.json", "Dockerfile", "README.md"}
DEPS = {"node_modules", ".next", ".venv", "venv", "Pods"}
UNFINISHED = (".download", ".crdownload", ".part", ".partial", ".folx", ".aria2", ".tmp", ".opdownload")
KINDS = {
    "Videos": "mp4 mov mkv avi m4v webm mpg srt", "Audio": "mp3 m4a wav aiff aif flac ogg mid midi",
    "Images": "png jpg jpeg gif heic webp svg tiff psd raw ai", "Documents": "pdf doc docx xls xlsx ppt pptx txt md csv pages numbers key rtf epub",
    "Installers": "dmg pkg iso xip ipa apk exe msi", "Compressed files": "zip rar 7z tar gz tgz bz2 xz aar",
}
EXT = {e: k for k, v in KINDS.items() for e in v.split()}
PERSONAL = {"Documents", "Images"}


def kind_of(name):
    return EXT.get(name.rsplit(".", 1)[-1].lower() if "." in name else "", "Other")


def item(category, path, **kw):
    d = dict(id=hashlib.sha1((category + "\0" + path).encode("utf-8", "surrogateescape")).hexdigest()[:14], category=category,
             name=os.path.basename(path), group="", where=tilde(path), members=[path], shared=[], size=None, frees=None,
             last=None, tags=[], why="", important=False, suggest=False, canTrash=False, shelf=["Files"])
    d.update(kw)
    return d


def ls(path):
    try:
        return sorted((e for e in os.scandir(path) if not e.name.startswith(".")), key=lambda e: e.name.lower())
    except OSError:
        return []


# ---------- apps ----------

CPU = {0x01000007: "Intel", 0x0100000C: "Apple silicon", 7: "Intel 32-bit", 18: "PowerPC"}


def architectures(binary):
    """Read the Mach-O header directly. Empty when the app is a script or web shortcut."""
    try:
        with open(binary, "rb") as f:
            b = f.read(4096)
    except OSError:
        return set()
    if len(b) < 8:
        return set()
    magic = b[:4]
    if magic in (b"\xcf\xfa\xed\xfe", b"\xce\xfa\xed\xfe"):
        return {CPU.get(struct.unpack("<I", b[4:8])[0], "other")}
    if magic in (b"\xca\xfe\xba\xbe", b"\xca\xfe\xba\xbf"):
        n, step = struct.unpack(">I", b[4:8])[0], 20 if magic[3] == 0xBE else 32
        if n < 20:
            return {CPU.get(struct.unpack(">I", b[8 + i * step:12 + i * step])[0], "other") for i in range(n)}
    return set()


def executable(app):
    try:
        with open(os.path.join(app, "Contents/Info.plist"), "rb") as f:
            name = plistlib.load(f).get("CFBundleExecutable")
    except Exception:
        name = None
    return os.path.join(app, "Contents/MacOS", str(name or os.path.basename(app)[:-4]))


def last_used(paths):
    out = {}
    for i in range(0, len(paths), 50):
        part = paths[i:i + 50]
        vals = run(["/usr/bin/mdls", "-raw", "-name", "kMDItemLastUsedDate"] + part)[1].split("\0")
        for p, v in zip(part, vals):
            try:
                out[p] = time.mktime(time.strptime(v[:19], "%Y-%m-%d %H:%M:%S")) - time.timezone
            except ValueError:
                pass
    return out


def scan_apps():
    found = []
    for root in {APPS_DIR, h("Applications")}:
        for e in ls(root):
            if e.name.endswith(".app"):
                if not e.is_symlink():
                    found.append((e.path, e.path, [e.path]))
            elif e.is_dir(follow_symlinks=False) and e.name != "Utilities":
                inner = [x.path for x in ls(e.path) if x.name.endswith(".app")]
                if inner:
                    found.append((e.path, max(inner, key=lambda p: os.path.basename(p)[:-4] in e.name), inner))
    used, running = last_used([a for _, a, _ in found]), running_paths()
    def plist_of(app):
        try:
            with open(os.path.join(app, "Contents/Info.plist"), "rb") as f:
                return plistlib.load(f)
        except Exception:
            return {}
    infos = [plist_of(a) for _, a, _ in found]
    with ThreadPoolExecutor(6) as pool:
        about = list(pool.map(lambda x: makers.describe(x[0][1], x[1], os.path.basename(x[0][0]).replace(".app", "")), zip(found, infos)))
    for (path, app, every), info, (maker, genre) in zip(found, infos, about):
        bid = info.get("CFBundleIdentifier") or ""
        if bid.startswith("local.attic"):
            continue
        name = os.path.basename(path)
        name = name[:-4] if name.endswith(".app") else name
        arch = architectures(executable(app))
        # A suite counts as Intel only when every app in it is. Helpers and uninstallers are often older.
        if len(every) > 1:
            arch = set().union(*(architectures(executable(a)) for a in every))
        tags, why, last = [], "", used.get(app)
        intel = bool(arch) and "Apple silicon" not in arch
        if intel:
            tags.append("Intel only")
            why = "Built for Intel Macs. It needs Rosetta, which Apple is phasing out."
        store = os.path.exists(os.path.join(app, "Contents/_MASReceipt"))
        if store:
            tags.append("App Store")
        if last and now() - last > 180 * DAY:
            tags.append("Unused 6+ months")
        if any(r.startswith(path + "/") for r in running):
            tags.append("Running")
        extra = []
        for lib in ("Application Support",):
            for n in {name, bid} - {"", "Attic"}:
                p = h("Library/%s/%s" % (lib, n))
                if os.path.isdir(p) and not os.path.islink(p):
                    extra.append(p)
        plist = h("Library/Preferences/%s.plist" % bid)
        if bid and os.path.isfile(plist):
            extra.append(plist)
        yield item("apps", path, name=name, version=str(info.get("CFBundleShortVersionString") or "")[:20], last=last, tags=tags,
                   why=why, shared=extra, maker=maker, genre=genre, canTrash=True, suggest=intel and "Running" not in tags, shelf=["Apps"],
                   group="Intel only" if intel else "Apple silicon" if arch else "Other")


# ---------- projects ----------

def is_container(path, depth):
    """A folder of projects rather than a project."""
    entries = ls(path)
    if depth > 3 or {e.name for e in entries} & MARKERS or os.path.exists(os.path.join(path, ".git")):
        return False
    dirs = [e for e in entries if e.is_dir(follow_symlinks=False)]
    marked = 0
    for d in dirs:
        try:
            marked += bool(set(os.listdir(d.path)) & MARKERS)
        except OSError:
            pass
    return len(dirs) >= 5 and marked >= 3


def project_roots():
    return [p for p in (h(n) for n in ("Desktop", "Sites", "Projects", "Developer", "Code", "dev")) if os.path.isdir(p)] \
        + [p for p in settings.get("roots", []) if os.path.isdir(p)]


def newest(path):
    best = 0
    try:
        level = [path]
        for _ in range(2):
            nxt = []
            for d in level:
                for e in os.scandir(d):
                    if e.name in DEPS or e.name in (".git", ".DS_Store"):
                        continue
                    best = max(best, e.stat(follow_symlinks=False).st_mtime)
                    if e.is_dir(follow_symlinks=False):
                        nxt.append(e.path)
            level = nxt[:200]
    except OSError:
        pass
    return best or None


def git_state(path):
    if not os.path.isdir(os.path.join(path, ".git")):
        return None
    env = dict(os.environ, GIT_OPTIONAL_LOCKS="0", GIT_TERMINAL_PROMPT="0")
    g = ["/usr/bin/git", "-c", "core.fsmonitor=false", "-C", path]
    if not run(g + ["remote"], 5, env=env)[1].strip():
        return "Only on this Mac: git, but no remote"
    if run(g + ["status", "--porcelain", "-uno"], 12, env=env)[1].strip():
        return "Has uncommitted changes"
    if run(g + ["log", "--branches", "--not", "--remotes", "--oneline", "-1"], 8, env=env)[1].strip():
        return "Has commits that were never pushed"
    return "pushed"


def scan_projects(containers):
    seen, found = set(), []

    def visit(root, depth):
        if root in seen:
            return
        seen.add(root)
        containers.append(root)
        for e in ls(root):
            if e.is_dir(follow_symlinks=False) and not e.name.endswith((".app", ".photoslibrary")):
                if os.path.exists(os.path.join(e.path, "_catalog/attic.json")):
                    continue
                if is_container(e.path, depth + 1):
                    visit(e.path, depth + 1)
                else:
                    found.append((e.path, root))
    for r in project_roots():
        visit(r, 0)
    with ThreadPoolExecutor(6) as pool:
        facts = list(pool.map(lambda f: (git_state(f[0]), newest(f[0])), found))
    for (path, root), (git, last) in zip(found, facts):
        tags, why, important = [], "", False
        if git == "pushed":
            tags.append("On a git remote")
        elif git:
            important, why = True, git
        else:  # anything not known to exist elsewhere counts, whether or not it looks like code
            important, why = True, "Only on this Mac: no git"
        if last and now() - last > 180 * DAY:
            tags.append("Untouched 6+ months")
        yield item("projects", path, group=tilde(root), last=last, tags=tags, why=why, important=important,
                   shelf=["Projects", os.path.basename(root)])


# ---------- files ----------

def scan_files(containers):
    def entry(e, group, shelf=None):
        st = e.stat(follow_symlinks=False)
        folder = e.is_dir(follow_symlinks=False)
        kind = "Folders" if folder else kind_of(e.name)
        imp = kind in PERSONAL or e.name.endswith((".logicx", ".band", ".fcpbundle", ".key", ".pages", ".numbers"))
        tags = []
        if kind == "Installers":
            tags.append("Installer")
        return item("files", e.path, group=group, last=st.st_mtime, tags=tags, important=imp, kind=kind,
                    why="Personal document" if kind == "Documents" else "", shelf=["Files", shelf or kind],
                    size=None if folder else st.st_blocks * 512)

    for name in ("Downloads", "Documents", "Movies", "Music", "Pictures"):
        for e in ls(h(name)):
            if e.is_symlink() or e.name in ("ComfyUI", "_organize-log.tsv") or e.name.lower().endswith(UNFINISHED) \
                    or os.path.exists(os.path.join(e.path, "_catalog/attic.json")):
                continue
            if name in ("Music", "Movies", "Pictures") and not e.is_dir() and e.stat().st_size < 20 * MB:
                continue
            it = entry(e, "~/" + name)
            if e.name.endswith((".photoslibrary", ".tvlibrary", ".musiclibrary")) or e.name in ("Audio Music Apps", "Music", "TV", "Photo Booth Library") \
                    or "Logic Pro Library" in e.name:
                it.update(tags=["Leave in place"], why="An app manages this folder. Moving it can break that app's library.", important=False, locked=True)
            if name == "Music" and e.name in ("Logic", "GarageBand", "Logic & GarageBand demos"):
                it.update(important=True, why="Your own songs")
            # Folders like Downloads/Courses are more useful opened up, so you can pick single courses.
            if name == "Downloads" and e.is_dir():
                size = du(e.path)
                kids = ls(e.path)
                if size and size > 4 * GB and 2 <= len(kids) <= 400:
                    for k in kids:
                        if not k.is_symlink():
                            yield entry(k, "~/Downloads/" + e.name, e.name)
                    continue
                it.update(size=size, frees=size)
            yield it
    for root in containers:
        for e in ls(root):
            if e.is_file(follow_symlinks=False) and (e.stat().st_size > 20 * MB or kind_of(e.name) == "Documents"):
                yield entry(e, tilde(root))
    for e in ls(h("Parallels")):
        yield item("files", e.path, group="Virtual machines", last=newest(e.path), why="A whole virtual computer. Shut it down before archiving.",
                   shelf=["Files", "Virtual machines"])


# ---------- rebuildable ----------

def scan_rebuildable(containers):
    dev = h("Library/Developer/Xcode")
    fixed = [
        (dev + "/DerivedData", "Xcode build data", "Rebuilt the next time you build."),
        (h(".npm/_cacache"), "npm cache", "Downloaded again when needed."),
        (h(".cache/uv"), "uv cache", "Downloaded again when needed."),
        (h("Library/Caches/pip"), "pip cache", "Downloaded again when needed."),
        (h(".gradle/caches"), "Gradle cache", "Downloaded again when needed."),
        (h("Library/pnpm/store"), "pnpm store", "Downloaded again when needed."),
    ]
    for e in ls(dev + "/iOS DeviceSupport"):
        fixed.append((e.path, "Device support: " + e.name, "Copied again when you plug in a device running this version."))
    done = {p for p, _, _ in fixed}
    for e in ls(h("Library/Caches")):
        if e.path not in done and e.is_dir(follow_symlinks=False):
            fixed.append((e.path, e.name, "App cache. Quit the app first; it will refill over time."))
    for path, name, why in fixed:
        if os.path.isdir(path) and not os.path.islink(path):
            group = "Xcode" if path.startswith(dev) else "App caches" if "/Library/Caches/" in path else "Package managers"
            yield item("rebuildable", path, name=name, group=group, why=why, canTrash=True, minimum=100 * MB,
                       suggest=group != "App caches", last=None)
    roots = [r for r in project_roots()]
    if roots:
        expr = []
        for n in sorted(DEPS):
            expr += ["-name", n, "-o"]
        out = run(["/usr/bin/find", "-x"] + roots + ["-type", "d", "("] + expr[:-1] + [")", "-prune", "-print0"], timeout=900)[1]
        for p in filter(None, out.split("\0")):
            parent = os.path.dirname(p)
            if os.path.basename(p) in (".venv", "venv") and not os.path.exists(p + "/pyvenv.cfg"):
                continue
            recent = (newest(parent) or 0) > now() - 60 * DAY
            yield item("rebuildable", p, name="%s in %s" % (os.path.basename(p), os.path.basename(parent)), group="Project dependencies",
                       why="Project changed recently. You would need to reinstall." if recent else "Reinstall with the project's package manager.",
                       last=newest(parent), canTrash=True, suggest=not recent, tags=["Active project"] if recent else [], minimum=50 * MB)


# ---------- the scan itself ----------

def gone(path):
    """True only when the file is really missing, not when macOS refuses to say."""
    try:
        os.lstat(path)
        return False
    except (FileNotFoundError, NotADirectoryError):
        return True
    except OSError:
        return False


class Scanner:
    cache = os.path.join(SUPPORT, "scan.json")
    baseline = os.path.join(SUPPORT, "checklist.json")

    def __init__(self):
        saved = read_json(self.cache, {})
        self.items = {i["id"]: i for i in saved.get("items", [])}
        self.away = {i["id"]: i for i in saved.get("away", [])}  # archived or trashed, kept so a restore needs no scan
        self.finished = saved.get("finished")
        self.first = read_json(self.baseline, {})
        self.running, self.step, self.version, self.errors = False, "", 1, []
        self.lock = threading.Lock()

    def start(self):
        with self.lock:
            if self.running:
                return
            self.running = True
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        try:
            self.errors, containers, fresh, sizing = [], [], {}, []
            pool = ThreadPoolExecutor(5)

            def measure(i):
                size = du(i["members"][0])
                i["size"] = size
                i["frees"] = size
                if size is None or size < i.get("minimum", 0):
                    self.items.pop(i["id"], None)
                    fresh.pop(i["id"], None)
                else:
                    self.items[i["id"]] = i
                self.version += 1
            for label, source in (("apps", scan_apps), ("AI models", models.scan_models), ("projects", lambda: scan_projects(containers)),
                                  ("files", lambda: scan_files(containers)), ("rebuildable files", lambda: scan_rebuildable(containers))):
                self.step = "Looking at " + label
                try:
                    for i in source():
                        fresh[i["id"]] = i
                        old = self.items.get(i["id"])
                        if i["size"] is None:
                            if old and old.get("size") is not None:
                                i["size"], i["frees"] = old["size"], old["frees"]
                            sizing.append(pool.submit(measure, i))
                        elif i["frees"] is None:
                            i["frees"] = i["size"]
                        if i["size"] is not None or not i.get("minimum"):
                            self.items[i["id"]] = i
                        self.version += 1
                except Exception as e:
                    self.errors.append("Could not finish looking at %s: %s" % (label, e))
            for n, f in enumerate(sizing):
                self.step = "Measuring %d of %d" % (n + 1, len(sizing))
                f.result()
            pool.shutdown()
            self.items = {k: v for k, v in self.items.items() if k in fresh}
            self.away = {k: v for k, v in self.away.items() if k not in fresh}
            self.finished = now()
            self._remember()
            self.save()
        except Exception as e:
            self.errors.append(str(e))
        finally:
            self.running, self.step = False, ""
            self.version += 1

    def save(self):
        write_json(self.cache, {"finished": self.finished, "items": list(self.items.values()), "away": list(self.away.values())})

    def _remember(self):
        """The master checklist: everything ever seen, so nothing can vanish without a trace."""
        for i in self.items.values():
            if i["category"] != "rebuildable" and i["id"] not in self.first:
                self.first[i["id"]] = {"name": i["name"], "category": i["category"], "path": i["members"][0], "size": i["size"], "seen": now()}
        write_json(self.baseline, self.first)

    def get(self, ident):
        i = self.items.get(ident)
        if not i:
            raise Problem("That item is no longer in the list. Scan again.")
        return i

    def fill_makers(self):
        """Lists saved before company names existed get them now, without a scan."""
        old = [i for i in list(self.items.values()) if i["category"] == "apps" and "maker" not in i]
        if old:
            fresh = {i["id"]: i for i in scan_apps()}
            for i in old:
                f = fresh.get(i["id"], {})
                i.update(maker=f.get("maker", ""), genre=f.get("genre", ""))
            self.save()
            self.version += 1

    def reconcile(self):
        """Bring the saved list up to date without a scan: hide what has left, bring back what has returned."""
        changed = False
        for ident, i in list(self.items.items()):
            if all(gone(p) for p in i["members"]):
                self.away[ident] = self.items.pop(ident)
                changed = True
        for ident, i in list(self.away.items()):
            if not gone(i["members"][0]):
                self.items[ident] = self.away.pop(ident)
                changed = True
        if changed:
            self.save()
        self.version += 1

    def checklist(self, archived):
        done = {}
        for r in archived:
            done.setdefault(r["item"], r)
        out = []
        for ident, b in self.first.items():
            here, r = os.path.lexists(b["path"]), done.get(ident)
            status = "both" if here and r else "archived" if r else "mac" if here else "gone"
            out.append({"id": ident, "name": b["name"], "category": b["category"], "where": tilde(b["path"]), "size": b["size"],
                        "seen": b["seen"], "status": status, "archived": r["created"] if r else None, "drive": r["drive"] if r else ""})
        return out
