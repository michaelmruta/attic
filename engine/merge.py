"""Merge one folder into another.

Folders with the same name are combined, never replaced. A file the target already has, byte for byte, leaves the source
for the Trash. A different file with the same name moves over under a new name. Nothing in the target is changed.
The preview is the plan that gets carried out; anything that changed since is left where it is.
"""
import ctypes, errno, hashlib, os, re, shutil, time, unicodedata, uuid
import aar, store, sync
from util import HOME, SUPPORT, Problem, clean_name, disk, filesystem, human, is_attic, in_cloud_only, read_json, same_volume, tilde, trash, trail, write_json

LOG = os.path.join(SUPPORT, "merges")
HOLD = re.compile(r"^\.attic-merged-[0-9a-f]{8}$")
WHOLE = (".app", ".photoslibrary", ".musiclibrary", ".tvlibrary", ".bundle", ".framework", ".logicx", ".band", ".fcpbundle", ".imovielibrary", ".pages", ".numbers", ".key", ".rtfd", ".xcodeproj", ".sparsebundle")
KEEP = ("Desktop", "Documents", "Downloads", "Movies", "Music", "Pictures", "Public")
_libc = ctypes.CDLL(None, use_errno=True)
same = lambda n: unicodedata.normalize("NFC", n).casefold()


def check(source, target):
    source, target = store.check_folder(source), store.check_folder(target)
    if source == target or os.path.samefile(source, target):
        raise Problem("Choose two different folders.")
    for a, b in ((source, target), (target, source)):
        if (a + "/").startswith(b + "/"):
            raise Problem("One of these folders is inside the other. Choose two separate folders.")
    for p in (source, target):
        if is_attic(p) or any(n in p.split("/") for n in store.FOLDERS) and any(r and (p + "/").startswith(r + "/") for r in map(store.dest_info, store.settings.get("dests", {}))):
            raise Problem("%s belongs to Attic's own folder on a drive." % tilde(p))
    if whole(source, os.path.basename(source)) or whole(target, os.path.basename(target)):
        raise Problem("One of these is a project with its own git history, or a package. Mixing its files with others would break it.")
    for p in sync.pairs():
        if (p["src"] + "/").startswith(source + "/") or (source + "/").startswith(p["src"] + "/"):
            raise Problem("%s is kept in sync, so emptying this folder would empty the drive's copy too. Switch it to Local first." % p["name"])
    return source, target


def whole(path, name):
    """Folders that only work as one piece: packages and git projects."""
    return name.lower().endswith(WHOLE) or name == ".git" or os.path.lexists(os.path.join(path, ".git"))


class Plan:
    def __init__(self, source, target, job, everywhere=False):
        self.source, self.target = check(source, target)
        self.job, self.everywhere = job, everywhere
        self.acts, self.left, self.dirs, self.hashes, self.seen = [], [], [], {}, 0
        self.tag = clean_name(os.path.basename(self.source))
        self.sizes = {}  # every file in the target by size, when looking everywhere
        if everywhere:
            for d, folders, files in os.walk(self.target):
                job.check()
                folders[:] = [f for f in folders if not whole(os.path.join(d, f), f)]
                for n in files:
                    self.note(self.sizes, os.path.join(d, n))
        self.visit(self.source, self.target)

    def note(self, index, path, at=None):
        st = os.lstat(path)
        if st.st_mode & 0o170000 == 0o100000 and st.st_size:
            index.setdefault(st.st_size, []).append((path, at or path))

    def digest(self, path):
        if path not in self.hashes:
            self.hashes[path] = aar.hash_file(path, lambda n: self.job.check())
        return self.hashes[path]

    def visit(self, src, dst):
        self.job.check()
        try:
            entries = sorted(os.scandir(src), key=lambda e: (len(e.name), e.name))  # "photo.jpg" is kept over "photo copy.jpg"
            there = {same(n): n for n in os.listdir(dst)} if os.path.isdir(dst) else {}
        except OSError as e:
            return self.left.append([src, "It could not be read (%s)." % e.strerror])
        sizes = self.sizes
        if not self.everywhere:
            sizes = {}
            for n in there.values():
                self.note(sizes, os.path.join(dst, n))
        for e in entries:
            if HOLD.match(e.name):
                continue
            self.seen += 1
            if self.seen % 200 == 0:
                self.job.stage = "Comparing, %s files so far" % format(self.seen, ",")
            st = e.stat(follow_symlinks=False)
            kind, now = st.st_mode & 0o170000, there.get(same(e.name))
            old = os.path.join(dst, now) if now else None
            fact = [st.st_size, st.st_mtime_ns]
            if kind == 0o040000 and not whole(e.path, e.name):
                if old and (os.path.islink(old) or not os.path.isdir(old) or whole(old, now)):
                    new = self.free(e.name, there, True)
                    self.acts.append(["rename", e.path, os.path.join(dst, new), None, fact, True])  # a file or package is in the way of a folder
                    continue
                self.dirs.append([e.path, old or os.path.join(dst, e.name)])
                there.setdefault(same(e.name), e.name)
                self.visit(e.path, old or os.path.join(dst, e.name))
                continue
            if kind not in (0o040000, 0o100000, 0o120000):
                self.left.append([e.path, "Not an ordinary file."])
                continue
            if e.name == ".DS_Store" and old:
                self.acts.append(["same", e.path, old, old, fact, False])
                continue
            try:
                twin = self.twin(e, st, kind, old, sizes)
            except (OSError, Problem) as x:
                self.left.append([e.path, str(x) if isinstance(x, Problem) else "It could not be read (%s)." % x.strerror])
                continue
            if twin:
                self.acts.append(["same", e.path, twin[1], twin[0], fact, kind == 0o040000])
                continue
            new = self.free(e.name, there, kind == 0o040000) if old or same(e.name) in there else e.name
            there[same(new)] = new
            to = os.path.join(dst, new)
            self.acts.append(["rename" if new != e.name else "move", e.path, to, None, fact, kind == 0o040000])
            if kind == 0o100000 and st.st_size:
                sizes.setdefault(st.st_size, []).append((e.path, to))

    def twin(self, e, st, kind, old, sizes):
        """(what to compare with now, where it will be) of a file in the target with the same contents."""
        real = old if old and os.path.lexists(old) else None
        if kind == 0o120000:
            return (old, old) if real and os.path.islink(old) and os.readlink(old) == os.readlink(e.path) else None
        if kind == 0o040000:
            return (old, old) if real and os.path.isdir(old) and store.identical(e.path, old) else None
        if not st.st_size:
            return (old, old) if real and os.path.isfile(old) and not os.path.islink(old) and not os.path.getsize(old) else None
        for path, at in sizes.get(st.st_size, []):
            if path == e.path or os.path.lexists(path) and os.path.samefile(path, e.path) and os.lstat(path).st_nlink < 2:
                continue
            for p in (path, e.path):
                if in_cloud_only(os.lstat(p)):
                    raise Problem("It is only online, so it cannot be compared. Download it first.")
            if self.digest(path) == self.digest(e.path):
                return path, at
        return None

    def free(self, name, there, folder):
        stem, ext = (name, "") if folder and not name.lower().endswith(WHOLE) else os.path.splitext(name)
        n, new = 1, "%s (from %s)%s" % (stem, self.tag[:60], ext)
        while same(new) in there:
            n += 1
            new = "%s (from %s %d)%s" % (stem, self.tag[:60], n, ext)
        return new

    def view(self):
        size = lambda a: store.aar_size(a[1]) if a[5] else a[4][0]
        out = {"source": tilde(self.source), "target": tilde(self.target), "left": [[os.path.relpath(p, self.source), why] for p, why in self.left[:200]], "leftCount": len(self.left), "apart": not same_volume(self.source, self.target)}
        for kind in ("move", "same", "rename"):
            acts = [a for a in self.acts if a[0] == kind and os.path.basename(a[1]) != ".DS_Store"]
            out[kind] = {"count": len(acts), "bytes": sum(size(a) for a in acts), "rows": [[os.path.relpath(a[1], self.source), os.path.relpath(a[2], self.target), size(a)] for a in acts[:300]]}
        return out


# ---------- carrying it out ----------

def rename(a, b):
    """Like os.rename, but fails instead of replacing something."""
    if _libc.renamex_np(os.fsencode(a), os.fsencode(b), 4) == 0:  # RENAME_EXCL
        return
    e = ctypes.get_errno()
    if e not in (errno.ENOTSUP, errno.EINVAL):
        raise OSError(e, os.strerror(e), b)
    if os.path.lexists(b):
        raise FileExistsError(errno.EEXIST, "Something with that name is there already", b)
    os.rename(a, b)


def carry(src, dst, folder, job):
    """Copy to another disk under a temporary name, read it back, then give it its name."""
    part = os.path.join(os.path.dirname(dst), ".%s.partial" % uuid.uuid4().hex[:12])
    try:
        aar.spawn(["/usr/bin/ditto", src, part], job.check) if folder else copy(src, part)
        if os.path.islink(src):
            ok = os.readlink(src) == os.readlink(part)
        elif folder:
            tree = aar.walk(os.path.dirname(src), [os.path.basename(src)])
            aar.compare(tree, aar.hash_tree(os.path.dirname(src), tree, lambda n: job.check()), store.read_plain(part, os.path.basename(src), lambda n: job.check()))
            ok = True
        else:
            ok = aar.hash_file(src, lambda n: job.check()) == aar.hash_file(part, lambda n: job.check(), True)
        if not ok:
            raise Problem("The copy did not match, so it was thrown away.")
        rename(part, dst)
    finally:
        if os.path.lexists(part):
            shutil.rmtree(part, ignore_errors=True) if os.path.isdir(part) and not os.path.islink(part) else os.remove(part)


def copy(src, dst):
    if _libc.copyfile(os.fsencode(src), os.fsencode(dst), None, 0xF | 1 << 17 | 1 << 18 | 1 << 19):  # everything about the file, never replace, do not follow links
        e = ctypes.get_errno()
        raise OSError(e, os.strerror(e), src)


def unchanged(path, fact, folder):
    st = os.lstat(path)
    return folder or [st.st_size, st.st_mtime_ns] == fact


def run(plan, job):
    source, target = check(plan.source, plan.target)
    apart, acts = not same_volume(source, target), plan.acts
    if apart:
        need, free = sum(store.aar_size(a[1]) for a in acts if a[0] != "same" and os.path.lexists(a[1])), disk(target)["free"]
        if free < need + 200 * 1024 ** 2:
            raise Problem("Not enough room for this. It needs %s and %s is free there." % (human(need), human(free)))
        if filesystem(target)[0] not in store.LINKS_OK and any(os.path.islink(a[1]) for a in acts):
            raise Problem("The target drive cannot hold symbolic links, and the source has some. Use a drive formatted as APFS.")
    sweep(source)
    ident, stamp = uuid.uuid4().hex[:8], time.strftime("%Y-%m-%d %H%M%S")
    top = os.path.join(source, ".attic-merged-" + ident)
    hold = os.path.join(top, "Merged from %s %s" % (clean_name(os.path.basename(source)), stamp))
    os.makedirs(hold)
    done = {"id": ident, "when": time.time(), "source": source, "target": target, "apart": apart, "moved": [], "held": [], "dirs": [], "was": [os.path.relpath(a, source) for a, _ in plan.dirs], "trash": None}
    left, n = [list(x) for x in plan.left], {"move": 0, "same": 0, "rename": 0}
    write = lambda: write_json(os.path.join(LOG, ident + ".json"), done)

    def set_aside(path):
        to = os.path.join(hold, os.path.relpath(path, source))
        os.makedirs(os.path.dirname(to), exist_ok=True)
        rename(path, to)
        done["held"].append(os.path.relpath(path, source))
    try:
        for src, dst in plan.dirs:
            if not os.path.isdir(dst):
                os.makedirs(dst)
                done["dirs"].append(dst)
                shutil.copystat(src, dst)
        for k, (kind, src, dst, twin, fact, folder) in enumerate(acts):
            job.check()
            job.part, job.stage = k / len(acts), "Merging %s" % os.path.relpath(src, source)
            try:
                if not unchanged(src, fact, folder):
                    raise Problem("It changed since the preview.")
                if kind == "same":
                    if os.path.basename(src) != ".DS_Store" and not still_same(src, dst, folder):
                        raise Problem("The one it matches is gone or changed.")
                    set_aside(src)
                elif apart:
                    carry(src, dst, folder, job)
                    done["moved"].append([os.path.relpath(src, source), dst])
                    if not unchanged(src, fact, folder):
                        raise Problem("It changed while being copied, so the original stays too.")
                    set_aside(src)
                else:
                    rename(src, dst)
                    done["moved"].append([os.path.relpath(src, source), dst])
                n[kind] += 1
            except (Problem, OSError) as e:
                if not os.path.isdir(target) or not os.path.isdir(source):
                    raise Problem("A drive was disconnected. Everything not merged yet is still in the source.")
                left.append([src, str(e) if isinstance(e, Problem) else e.strerror or str(e)])
            if k % 500 == 499:
                write()
    finally:
        if os.path.isdir(source):
            if os.listdir(hold):
                write()
                before = len(getattr(trail, "log", None) or [])
                trash(hold)
                log = getattr(trail, "log", None) or []
                done["trash"] = log[before][1:] if len(log) > before else None
                del log[before:]  # its Undo is the one below, which also moves the files back
            shutil.rmtree(top, ignore_errors=True) if not os.path.isdir(hold) or not os.listdir(hold) else None
            clear_empty(source)
        write()
    return {"id": ident, "counts": n, "left": [[os.path.relpath(p, source), why] for p, why in left[:200]], "leftCount": len(left), "gone": not os.path.lexists(source), "source": tilde(source), "target": tilde(target), "bytes": sum(a[4][0] for a in acts)}


def still_same(src, kept, folder):
    """Look again right before the source's file goes."""
    if os.path.islink(src):
        return os.path.islink(kept) and os.readlink(src) == os.readlink(kept)
    if not os.path.lexists(kept) or os.path.islink(kept):
        return False
    if folder:
        return store.identical(src, kept)
    return os.path.getsize(src) == os.path.getsize(kept) and aar.hash_file(src, lambda n: None) == aar.hash_file(kept, lambda n: None)


def sweep(source):
    """A merge that was cut off leaves its set-aside files in the source."""
    for n in os.listdir(source):
        if HOLD.match(n):
            for k in os.listdir(os.path.join(source, n)):
                trash(os.path.join(source, n, k))
            shutil.rmtree(os.path.join(source, n), ignore_errors=True)


def clear_empty(source):
    """Take away folders with nothing left in them. Ones macOS needs stay."""
    for d, _, _ in os.walk(source, topdown=False):
        if d == source and (os.path.dirname(d) in (HOME, "/Volumes") and os.path.basename(d) in KEEP or os.path.ismount(d)):
            continue
        try:
            os.rmdir(d)
        except OSError:
            pass


# ---------- undo ----------

def recent():
    out = []
    for n in os.listdir(LOG) if os.path.isdir(LOG) else []:
        r = read_json(os.path.join(LOG, n), None) if n.endswith(".json") else None
        if r and not r.get("undone") and (r["moved"] or r["held"]):
            out.append({"id": r["id"], "when": r["when"], "label": "%s into %s" % (tilde(r["source"]), tilde(r["target"])), "count": len(r["moved"]) + (0 if r["apart"] else len(r["held"]))})
    return sorted(out, key=lambda r: -r["when"])[:5]


def undo(ident):
    path = os.path.join(LOG, clean_name(ident) + ".json")
    r = read_json(path, None)
    if not r or r.get("undone"):
        raise Problem("There is nothing left to undo here.")
    source, hold, back, left = r["source"], r["trash"], 0, 0
    if r["held"] and not (hold and os.path.isdir(hold[0]) and os.lstat(hold[0]).st_ino == hold[1]):
        if r["apart"]:
            raise Problem("The originals are no longer in the Trash, so this cannot be undone. Everything is in %s." % tilde(r["target"]))
        hold, left = None, len(r["held"])
    os.makedirs(source, exist_ok=True)
    home = lambda rel: os.path.join(source, rel)
    returned = set()
    for rel in r["held"] if hold else []:
        try:
            os.makedirs(os.path.dirname(home(rel)), exist_ok=True)
            rename(os.path.join(hold[0], rel), home(rel))
            returned.add(rel)
            back += 1
        except OSError:
            left += 1
    for rel, to in reversed(r["moved"]):
        try:
            if r["apart"]:
                if rel in returned and still_same(home(rel), to, os.path.isdir(to) and not os.path.islink(to)):
                    trash(to)
            else:
                os.makedirs(os.path.dirname(home(rel)), exist_ok=True)
                rename(to, home(rel))
                back += 1
        except (OSError, Problem):
            left += 1
    for d in reversed(r["dirs"]):
        try:
            os.rmdir(d)
        except OSError:
            pass
    for rel in r["was"]:
        os.makedirs(home(rel), exist_ok=True)
    if hold:
        clear_empty(hold[0])
    write_json(path, dict(r, undone=True))
    return {"back": back, "left": left}
