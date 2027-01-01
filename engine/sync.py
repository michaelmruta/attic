"""Items kept on the Mac and on a drive, with changes going both ways.

The drive holds an ordinary folder, not an archive, so it can be edited there too. Each side is compared with what it
looked like after the last sync. Only one side changed: that change is copied. Both changed: the Mac wins.
Nothing is ever lost to a sync: whatever gets replaced or removed goes to the Trash (Mac) or to Synced/_replaced (drive).
A missing folder, an unreadable folder or a sudden mass removal stops the sync instead of being copied to the other side.
"""
import ctypes, errno, fcntl, hashlib, os, re, shutil, threading, time, unicodedata, uuid
import store
from util import HOME, SUPPORT, WORK, DAY, Problem, clean_name, disk, human, in_cloud_only, read_json, settings, tilde, trash, unique, write_json

DIR = os.path.join(SUPPORT, "sync")
os.makedirs(DIR, exist_ok=True)
LIST = os.path.join(DIR, "pairs.json")
SHELF = {"projects": "Projects", "files": "Files"}
IGNORE = re.compile(r"^(\.DS_Store|\._.*|\.attic-[0-9a-f]{12}|\.Trashes|\.fseventsd|\.Spotlight-V100)$")
_lock = threading.RLock()
_libc = ctypes.CDLL(None, use_errno=True)


# ---------- the list of pairs ----------

def pairs():
    with _lock:
        return read_json(LIST, [])


def get(ident):
    p = next((p for p in pairs() if p["id"] == ident), None)
    if not p:
        raise Problem("This item is no longer kept in sync.")
    return p


def of_item(item):
    return next((p for p in pairs() if p["item"] == item), None)


def update(ident, **change):
    with _lock:
        write_json(LIST, [dict(p, **change) if p["id"] == ident else p for p in pairs()])


def add(item, dest, skip):
    """Start keeping an item in both places. Nothing is copied until run()."""
    with _lock:
        if of_item(item["id"]):
            return of_item(item["id"])
        root, src = store.dest_info(dest), item["members"][0]
        if not root:
            raise Problem("Connect %s first." % store.dest_state(dest)["name"])
        if item["category"] not in SHELF or len(item["members"]) != 1:
            raise Problem("Only projects, folders and files can be kept in sync.")
        for p in pairs():
            if (p["src"] + "/").startswith(src + "/") or (src + "/").startswith(p["src"] + "/"):
                raise Problem("%s already covers part of this, so it cannot be synced twice." % p["name"])
        if (root + "/").startswith(src + "/") or (src + "/").startswith(root + "/"):
            raise Problem("The target is inside this folder, or the other way round. Choose another target.")
        used = {p["rel"] for p in pairs() if p["dest"] == dest}
        base = rel = os.path.join("Synced", SHELF[item["category"]], clean_name(item["name"]))
        n = 2
        while rel in used or os.path.lexists(os.path.join(root, rel)):
            rel, n = "%s %d" % (base, n), n + 1
        p = {"id": uuid.uuid4().hex[:12], "item": item["id"], "name": item["name"], "category": item["category"], "group": item.get("group", ""), "src": src,
             "dest": dest, "rel": rel, "skip": bool(skip), "created": time.time(), "last": None, "state": "new", "note": "", "conflicts": []}
        write_json(LIST, pairs() + [p])
        return p


def drop(ident):
    with _lock:
        write_json(LIST, [p for p in pairs() if p["id"] != ident])
        try:
            os.remove(os.path.join(DIR, ident + ".json"))
        except OSError:
            pass


def remote(p):
    root = store.dest_info(p["dest"])
    return os.path.join(root, p["rel"]) if root else None


def view():
    out, roots = [], {}
    for p in pairs():
        if p["dest"] not in roots:
            roots[p["dest"]] = store.dest_info(p["dest"])
        out.append({k: p.get(k) for k in ("id", "item", "name", "category", "group", "dest", "last", "state", "note", "conflicts", "skip", "checked", "bad")})
        out[-1].update(where=tilde(p["src"]), onMac=os.path.lexists(p["src"]), connected=bool(roots[p["dest"]]), drive=store.name_of(p["dest"]), rel=p["rel"])
    return out


# ---------- looking ----------

def walk(top, skip):
    """({key: [kind, a, b]}, {key: real relative path}, [keys left out]). Raises rather than return half a list."""
    out, real, left = {}, {}, []
    names = set(store.rebuildable_names()) if skip else set()

    def note(rel, path, st):
        key, mode = unicodedata.normalize("NFC", rel), st.st_mode & 0o170000
        if mode == 0o120000:
            out[key] = ["L", os.readlink(path), 0]
        elif mode == 0o040000:
            out[key] = ["D", 0, 0]
        elif mode == 0o100000:
            out[key] = ["F", st.st_size, st.st_mtime_ns]
        else:
            return  # sockets and the like cannot be copied
        real[key] = rel
    st = os.lstat(top)
    if st.st_mode & 0o170000 != 0o040000:
        note("", top, st)
        return out, real, left
    stack = [""]
    while stack:
        d = stack.pop()
        with os.scandir(os.path.join(top, d) if d else top) as entries:
            for e in entries:
                if IGNORE.match(e.name):
                    continue
                rel = d + "/" + e.name if d else e.name
                if e.name in names and store.looks_rebuildable(e.path, e.name):
                    left.append(unicodedata.normalize("NFC", rel))
                    continue
                note(rel, e.path, e.stat(follow_symlinks=False))
                if e.is_dir(follow_symlinks=False):
                    stack.append(rel)
    return out, real, left


def digest(path, fresh=False):
    """fresh: read from the disk itself, not from what macOS still has in memory."""
    s = hashlib.sha256()
    with open(path, "rb") as f:
        if fresh:
            fcntl.fcntl(f.fileno(), 48, 1)  # F_NOCACHE
        for block in iter(lambda: f.read(1 << 20), b""):
            s.update(block)
    return s.digest()


class Look:
    """Both sides, the last known state, and what has to happen."""

    def __init__(self, p, back=False):
        self.p, self.here, self.there = p, p["src"], remote(p)
        if not self.there:
            raise Problem("Connect %s to sync." % store.name_of(p["dest"]))
        self.base = {} if back else read_json(os.path.join(DIR, p["id"] + ".json"), {})
        if not os.path.lexists(self.here) and not back:
            raise Problem("It is no longer at %s. The copy on %s was left alone." % (tilde(p["src"]), store.name_of(p["dest"])))
        started = bool(self.base) or p["last"] or back
        if started and not os.path.lexists(self.there):
            raise Problem("Its folder is missing from %s. The original on your Mac was left alone." % store.name_of(p["dest"]))
        try:
            self.L, self.lname, a = walk(self.here, p["skip"]) if os.path.lexists(self.here) else ({}, {}, [])
            self.R, self.rname, b = walk(self.there, p["skip"]) if os.path.lexists(self.there) else ({}, {}, [])
        except OSError as e:
            raise Problem("A folder could not be read, so nothing was synced: %s" % tilde(str(e.filename or e)))
        out = tuple(k + "/" for k in set(a + b))
        if out:  # left out on one side means left out everywhere, never "removed"
            for side in (self.L, self.R, self.base):
                for k in [k for k in side if (k + "/").startswith(out)]:
                    del side[k]
        self.plan()

    def plan(self):
        self.push, self.pull, self.cut_there, self.cut_here, self.same, self.conflicts = [], [], [], [], [], []
        L, R, B = self.L, self.R, self.base
        for k in set(L) | set(R) | set(B):
            l, r = L.get(k), R.get(k)
            bl, br = B.get(k, (None, None))
            mine, theirs = l != bl, r != br
            if not mine and not theirs:
                continue
            if l is None and r is None or l and r and l[0] == r[0] and (l[0] == "D" or l[0] == "L" and l == r):
                self.same.append(k)
            elif mine and theirs and l and r and l[0] == r[0] == "F" and l[1] == r[1] and self.equal(k):
                self.same.append(k)
            elif mine:  # the Mac changed, whether or not the drive did too
                if theirs:
                    self.conflicts.append(k)
                (self.push if l else self.cut_there).append(k)
            else:
                (self.pull if r else self.cut_here).append(k)
        # A folder removed on one side stays if the other side put something new in it.
        for cut, other, stay, side in ((self.cut_there, self.pull, self.R, "there"), (self.cut_here, self.push, self.L, "here")):
            gone = set(cut)
            alive = [k for k in stay if k not in gone] + other
            parents = {k[:i] for k in alive for i in range(len(k)) if k[i] == "/"}
            for k in [k for k in cut if k in parents]:
                cut.remove(k)
                other.append(k)

    def equal(self, k):
        try:
            return digest(self.path(k, "here")) == digest(self.path(k, "there"))
        except OSError:
            return False

    def path(self, k, side):
        top, names, others = (self.here, self.lname, self.rname) if side == "here" else (self.there, self.rname, self.lname)
        rel = names.get(k, others.get(k, k))
        return os.path.join(top, rel) if rel else top

    def work(self):
        return len(self.push) + len(self.pull) + len(self.cut_here) + len(self.cut_there)


def entry(path):
    try:
        st = os.lstat(path)
    except (FileNotFoundError, NotADirectoryError):
        return None
    kind = st.st_mode & 0o170000
    return ["L", os.readlink(path), 0] if kind == 0o120000 else ["D", 0, 0] if kind == 0o040000 else ["F", st.st_size, st.st_mtime_ns]


# ---------- doing ----------

def run(ident, job, force=False, back=False):
    """One sync. Returns what was done. Safe to stop at any moment; the next one carries on."""
    p = get(ident)
    try:
        return _run(p, job, force, back)
    except Partly:
        raise
    except Problem as e:
        if store.dest_info(p["dest"]):
            update(ident, state="ask" if isinstance(e, Ask) else "paused", note=str(e))
        raise


def _run(p, job, force, back):
    job.stage = "Comparing both sides"
    k_ = Look(p, back)
    files = sum(1 for b in k_.base.values() if (b[0] or b[1] or [""])[0] != "D")
    for cut, where, other in ((k_.cut_there, "your Mac", store.name_of(p["dest"])), (k_.cut_here, store.name_of(p["dest"]), "your Mac")):
        n = sum(1 for k in cut if (k_.R if cut is k_.cut_there else k_.L)[k][0] != "D")
        if n > 10 and n * 2 > files and not force:
            raise Ask("%d of %d files are gone from %s. Press Sync anyway to remove them from %s too." % (n, files, where, other))
    need = sum(k_.L[k][1] for k in k_.push if k_.L[k][0] == "F")
    room = disk(store.dest_info(p["dest"]))["free"]
    if need and need + store.spare(p["dest"]) > room:
        raise Problem("%s has %s free and this needs %s." % (store.name_of(p["dest"]), human(room), human(need)))
    if sum(k_.R[k][1] for k in k_.pull if k_.R[k][0] == "F") + 2 * 1024 ** 3 > disk(HOME)["free"]:
        raise Problem("There is not enough room on your Mac.")
    base, failed = k_.base, []
    stamp = time.strftime("%Y-%m-%d %H%M%S")
    hold = os.path.join(WORK, "replaced-%s" % p["id"], "Replaced in %s %s" % (clean_name(p["name"]), stamp))
    aside_there = os.path.join(store.dest_info(p["dest"]), "Synced", "_replaced", clean_name(p["name"]), stamp)
    total = sum((k_.L if k in k_.L else k_.R).get(k, [0, 0])[1] for k in k_.push + k_.pull if (k_.L.get(k) or k_.R.get(k))[0] == "F") or 1
    done, count = 0, {"up": 0, "down": 0, "removed": 0, "bytes": 0}

    def aside(k, side):
        """Put the version that is about to go somewhere it can be found again."""
        path = k_.path(k, side)
        if not os.path.lexists(path):
            return
        to = os.path.join(hold if side == "here" else aside_there, (k_.lname if side == "here" else k_.rname).get(k, k) or os.path.basename(path))
        if os.path.lexists(to):
            to = unique(to)
        os.makedirs(os.path.dirname(to), exist_ok=True)
        try:
            os.rename(path, to)
        except OSError as e:
            if e.errno != errno.EXDEV:
                raise
            trash(path)

    def copy(k, way):
        nonlocal done
        src, dst = (k_.path(k, "here"), k_.path(k, "there")) if way == "up" else (k_.path(k, "there"), k_.path(k, "here"))
        want, old = (k_.L[k], k_.R.get(k)) if way == "up" else (k_.R[k], k_.L.get(k))
        other = "there" if way == "up" else "here"
        if want[0] == "D":
            if old and old[0] != "D":
                aside(k, other)
            os.makedirs(dst, exist_ok=True)
            base[k] = [["D", 0, 0], ["D", 0, 0]]
            return
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        tmp = os.path.join(os.path.dirname(dst), ".attic-" + uuid.uuid4().hex[:12])
        try:
            if want[0] == "L":
                os.symlink(want[1], tmp)
            else:
                if in_cloud_only(os.lstat(src)):
                    raise Problem("only online, so it was skipped")
                if _libc.copyfile(os.fsencode(src), os.fsencode(tmp), None, 15 | 1 << 18 | 1 << 19):
                    n = ctypes.get_errno()
                    raise OSError(n, os.strerror(n))
                fd = os.open(tmp, os.O_RDONLY)
                os.fsync(fd)
                os.close(fd)
                if digest(src) != digest(tmp, True):
                    raise Problem("the copy did not match, so it was not used")
            if entry(src) != want or entry(dst) != old:
                raise Problem("changed while syncing, so it waits for the next sync")
            if old:
                aside(k, other)
            os.rename(tmp, dst)
        finally:
            if os.path.lexists(tmp):
                os.remove(tmp)
        base[k] = [want, entry(dst)] if way == "up" else [entry(dst), want]
        count[way] += 1
        if want[0] == "F":
            done += want[1]
            count["bytes"] += want[1]
            job.part = min(.99, done / total)

    def each(keys, text, act):
        for k in keys:
            job.check()
            job.stage = text
            try:
                act(k)
            except (OSError, Problem) as e:
                if not store.dest_info(p["dest"]):
                    raise Problem("%s was disconnected. The sync carries on when it is back." % store.name_of(p["dest"]))
                failed.append("%s: %s" % (k or p["name"], e.strerror if isinstance(e, OSError) else e))
    try:
        for k in k_.same:
            if k in k_.L and k in k_.R:
                base[k] = [k_.L[k], k_.R[k]]
            else:
                base.pop(k, None)

        def cut(side):
            def act(k):
                path = k_.path(k, side)
                if entry(path) != (k_.L if side == "here" else k_.R)[k]:
                    raise Problem("changed while syncing, so it waits for the next sync")
                aside(k, side)
                base.pop(k, None)
                count["removed"] += 1
            return act
        each(sorted(k_.cut_there, reverse=True), "Removing what you removed", cut("there"))
        each(sorted(k_.cut_here, reverse=True), "Removing what you removed", cut("here"))
        if not k_.L.get("") and not k_.R.get(""):
            os.makedirs(k_.here, exist_ok=True)
            os.makedirs(k_.there, exist_ok=True)
        each(sorted(k_.push), "Copying to %s" % store.name_of(p["dest"]), lambda k: copy(k, "up"))
        each(sorted(k_.pull), "Copying to your Mac", lambda k: copy(k, "down"))
    finally:
        write_json(os.path.join(DIR, p["id"] + ".json"), base)
        sweep(p)
    lost = [{"path": k, "when": time.time()} for k in sorted(k_.conflicts)]
    update(p["id"], last=time.time(), state="partly" if failed else "ok", note="%d could not be synced. %s" % (len(failed), "; ".join(failed[:3])) if failed else "", conflicts=(lost + p["conflicts"])[:50])
    tidy_up(p)
    if failed:
        raise Partly("%d files could not be synced. %s" % (len(failed), "; ".join(failed[:3])))
    return dict(count, conflicts=len(lost))


def verify(p, job):
    """Read both sides in full. Files nobody edited must still be the same, or a disk has gone bad."""
    look, bad = Look(p), []
    busy = set(look.push + look.pull + look.cut_here + look.cut_there)
    same = [k for k in look.L if k not in busy and look.L[k][0] == "F" and k in look.R]
    total, done = sum(look.L[k][1] for k in same) or 1, 0
    job.stage = "Comparing both sides"
    for k in same:
        job.check()
        if digest(look.path(k, "here"), True) != digest(look.path(k, "there"), True) and look.L[k] == entry(look.path(k, "here")) and look.R[k] == entry(look.path(k, "there")):
            bad.append(k or p["name"])
        done += look.L[k][1]
        job.part = done / total
    update(p["id"], checked=time.time(), bad="%d files differ although neither side was edited, starting with %s" % (len(bad), bad[0]) if bad else "")
    if bad:
        raise Problem("%d files differ from the ones on your Mac although nobody edited them, starting with %s. Look at both before syncing again." % (len(bad), bad[0]))


class Ask(Problem):
    """Needs a yes from the person before anything is removed."""


class Partly(Problem):
    """Everything else was synced. Keeps its own state instead of pausing."""


def sweep(p):
    """Replaced versions from the Mac go to the Trash as one folder. Also catches one left by a crash."""
    top = os.path.join(WORK, "replaced-" + p["id"])
    if os.path.isdir(top):
        for n in os.listdir(top):
            trash(os.path.join(top, n))
        shutil.rmtree(top, ignore_errors=True)


def tidy_up(p):
    """Replaced versions on the drive move to its Trash after 30 days."""
    top = os.path.join(store.dest_info(p["dest"]) or "/nowhere", "Synced", "_replaced", clean_name(p["name"]))
    for n in os.listdir(top) if os.path.isdir(top) else []:
        m = re.match(r"(\d{4}-\d\d-\d\d)", n)
        if m and time.time() - time.mktime(time.strptime(m[1], "%Y-%m-%d")) > 30 * DAY:
            try:
                trash(os.path.join(top, n))
            except Problem:
                pass


def due(p):
    """True when something changed on either side. Problems are written down, not raised."""
    try:
        look = Look(p)
        return look.work() > 0 or bool(look.same)
    except Problem as e:
        if store.dest_info(p["dest"]) and p["note"] != str(e):
            update(p["id"], state="paused", note=str(e))
        return False


def remove_copy(p):
    """The drive's copy goes to the drive's Trash."""
    there = remote(p)
    if there and os.path.lexists(there):
        trash(there)
