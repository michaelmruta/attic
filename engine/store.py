"""The archive on the drive: catalog, archiving, restoring.

Order of work when archiving, which must not change:
  read and hash the original -> write a .partial copy -> read the copy back and compare
  -> rename it into place -> record it in the catalog -> check the original did not change
  -> only then move the original to the Trash.
"""
import csv, gzip, io, json, os, re, shutil, time, uuid
import aar
from util import (HOME, SUPPORT, WORK, APPS_DIR, Problem, clean_name, disk, du, filesystem, human, personal, read_json,
                  running_paths, same_volume, settings, tilde, trash, unique, write_json)

LOCAL = os.path.join(SUPPORT, "catalog")
os.makedirs(LOCAL, exist_ok=True)
REBUILDABLE = ("node_modules", ".next", ".nuxt", ".svelte-kit", ".turbo", ".parcel-cache", ".venv", "venv", "__pycache__",
               ".pytest_cache", ".gradle", "Pods", "DerivedData")
FORMATS = ("aar", "zip", "tar.gz")
LINKS_OK = ("apfs", "hfs")

HELP = """This folder is your Attic archive.

Files ending in .aar are Apple Archives. Double-click one in Finder to open it, no app needed.
Everything else is an ordinary copy.

Inventory.csv lists every item and where it came from.
The _catalog folder lets the Attic app put things back. Please leave it here.
"""


# ---------- where the archive lives ----------

def dest_info(ident):
    """Find an archive by id, even if its drive is now mounted under another name."""
    known = settings.get("dests", {}).get(ident)
    roots = [known["root"]] if known else []
    if os.path.isdir("/Volumes"):
        try:
            roots += [os.path.join("/Volumes", v, "Attic") for v in os.listdir("/Volumes")]
        except OSError:
            pass
    for root in roots:
        if read_json(os.path.join(root, "_catalog/attic.json"), {}).get("id") == ident:
            return root
    return None


def current(ident=None):
    """(id, folder) of one target, or of the preferred one. The folder is None while its drive is away."""
    ident = ident or settings.get("dest")
    return (ident, dest_info(ident)) if ident else (None, None)


def label(root):
    """Disk and path, the way a person says it: /Volumes/Meku/Music/Attic is "Meku / Music"."""
    parts = [p for p in root.split("/") if p]
    if parts and parts[-1] == "Attic":
        parts.pop()
    if parts[:1] == ["Volumes"]:
        return " / ".join(parts[1:])
    home = [p for p in HOME.split("/") if p]
    return " / ".join(["This Mac"] + (parts[len(home):] if parts[:len(home)] == home else parts))


def name_of(ident):
    known = settings.get("dests", {}).get(ident)
    return label(known["root"]) if known else "another drive"


def set_dest(folder):
    folder = os.path.realpath(folder)
    if not os.path.isdir(folder):
        raise Problem("That folder does not exist any more.")
    root = folder if os.path.exists(os.path.join(folder, "_catalog/attic.json")) else os.path.join(folder, "Attic")
    try:
        os.makedirs(os.path.join(root, "_catalog"), exist_ok=True)
        probe = os.path.join(root, "_catalog/.write-test")
        with open(probe, "w") as f:
            f.write("ok")
        os.remove(probe)
    except OSError:
        raise Problem("Attic cannot write to %s. The drive may be read-only (NTFS drives are, on a Mac)." % tilde(folder))
    marker = os.path.join(root, "_catalog/attic.json")
    info = read_json(marker, None)
    if not info:
        info = {"id": uuid.uuid4().hex[:12], "created": time.time()}
        write_json(marker, info)
        with open(os.path.join(root, "How to open these files.txt"), "w") as f:
            f.write(HELP)
    dests = dict(settings.get("dests", {}))
    dests[info["id"]] = {"root": root, "name": label(root)}
    settings.set(dests=dests, dest=info["id"])
    sync(info["id"], root)


def all_dests():
    return [dest_state(i) for i in settings.get("dests", {})]


def holds_archive(path):
    """True when one of the targets is this folder or inside it."""
    roots = [dest_info(i) for i in settings.get("dests", {})]
    return any(r and (r + "/").startswith(path.rstrip("/") + "/") for r in roots)


def route(path, category):
    """The target an item belongs on: its folder's (the closest one wins), else its type's, else the preferred one."""
    rules, dests = settings.get("routes", {}), settings.get("dests", {})
    p = path or ""
    while len(p) > 1:
        if rules.get("folder:" + p) in dests:
            return rules["folder:" + p]
        p = os.path.dirname(p)
    return rules[category] if rules.get(category) in dests else settings.get("dest")


def set_route(key, ident):
    rules = dict(settings.get("routes", {}))
    if ident and ident not in settings.get("dests", {}):
        raise Problem("That target is no longer listed.")
    if ident:
        rules[key] = ident
    else:
        rules.pop(key, None)
    settings.set(routes=rules)


def drop_dest(ident):
    """Stop offering a target. What is stored there, and the record of it, stays."""
    dests = {k: v for k, v in settings.get("dests", {}).items() if k != ident}
    if any(r["dest"] == ident for r in records()):
        raise Problem("There are archives on %s, so Attic needs to remember it." % name_of(ident))
    if any(p["dest"] == ident for p in read_json(os.path.join(SUPPORT, "sync/pairs.json"), [])):
        raise Problem("Some items are kept in sync with %s. Switch them to Local first." % name_of(ident))
    settings.set(routes={k: v for k, v in settings.get("routes", {}).items() if v != ident}, dests=dests, dest=settings.get("dest") if settings.get("dest") in dests else next(iter(dests), None))


def dest_state(ident=None):
    ident, root = current(ident)
    if not ident:
        return None
    d = {"id": ident, "name": label(root) if root else name_of(ident), "connected": bool(root)}
    if root:
        d.update(disk(root), path=tilde(root), fs=filesystem(root)[0], same=same_volume(root, HOME))
    return d


def sync(ident, root):
    """Copy records made on another Mac (or before a reinstall) into the local catalog, and back."""
    there, here = os.path.join(root, "_catalog"), LOCAL
    for src, dst in ((there, here), (here, there)):
        for n in os.listdir(src):
            if n.startswith(".") or not n.endswith((".item.json", ".files.gz")) or os.path.exists(os.path.join(dst, n)):
                continue
            stem = n.split(".")[0]
            rec = read_json(os.path.join(src, stem + ".item.json"), {})
            if src is here and rec.get("dest") != ident:
                continue
            try:
                shutil.copyfile(os.path.join(src, n), os.path.join(dst, n))
            except OSError:
                pass


def records():
    out = []
    for n in os.listdir(LOCAL):
        if n.endswith(".item.json") and not n.startswith("."):
            r = read_json(os.path.join(LOCAL, n), None)
            if r:
                out.append(r)
    return sorted(out, key=lambda r: -r["created"])


def record(ident):
    r = read_json(os.path.join(LOCAL, clean_name(ident) + ".item.json"), None)
    if not r:
        raise Problem("That archive entry no longer exists.")
    return r


def files_of(ident):
    try:
        with gzip.open(os.path.join(LOCAL, clean_name(ident) + ".files.gz"), "rt", encoding="utf-8", errors="surrogateescape") as f:
            return json.load(f)
    except (OSError, ValueError):
        raise Problem("The file list for this item is missing.")


def save(rec, root, files=None):
    for folder in (os.path.join(root, "_catalog"), LOCAL):
        if files is not None:
            path = os.path.join(folder, rec["id"] + ".files.gz")
            with gzip.open(path + ".tmp", "wt", encoding="utf-8", errors="surrogateescape") as f:
                json.dump(files, f, ensure_ascii=False)
            os.replace(path + ".tmp", path)
        write_json(os.path.join(folder, rec["id"] + ".item.json"), rec)


def write_inventory(ident, root):
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Item", "Category", "Original location", "Archived on", "Original size", "Stored size", "Files", "Stored at"])
    for r in records():
        if r["dest"] == ident:
            w.writerow([r["name"], r["category"], "; ".join(tilde(p) for p in r["members"]),
                        time.strftime("%Y-%m-%d %H:%M", time.localtime(r["created"])), human(r["bytes"]), human(r["stored"]),
                        r["files"], r["payload"]])
    with open(os.path.join(root, "Inventory.csv"), "w", encoding="utf-8-sig", newline="") as f:
        f.write(buf.getvalue())


def view():
    roots, out = {}, []
    for r in records():
        if r["dest"] not in roots:
            roots[r["dest"]] = dest_info(r["dest"])
        root = roots[r["dest"]]
        out.append({k: r[k] for k in ("id", "item", "name", "category", "group", "bytes", "stored", "files", "created", "mode")})
        out[-1].update(where=tilde(r["members"][0]), onMac=any(os.path.lexists(remap(p, r)) for p in r["members"]),
                       connected=bool(root), current=r["dest"] == settings.get("dest"),
                       drive=label(root) if root else name_of(r["dest"]),
                       missing=bool(root) and not os.path.lexists(os.path.join(root, r["payload"])))
    return out


# ---------- rebuildable folders ----------

def looks_rebuildable(path, name):
    """A name alone is not proof. A folder called venv could be anything."""
    if not os.path.isdir(path) or os.path.islink(path):
        return False
    if name in ("venv", ".venv"):
        return os.path.exists(os.path.join(path, "pyvenv.cfg"))
    if name == "Pods":
        return any(os.path.exists(os.path.join(os.path.dirname(path), f)) for f in ("Podfile", "Podfile.lock"))
    return True


def rebuildable_names():
    wanted = settings.get("ui", {}).get("rebuild")
    return [n for n in REBUILDABLE if wanted is None or n in wanted]


def rebuildable_in(paths):
    """(names safe to leave out, folders found). A name is only safe when every match really is rebuildable,
    because the packing tools skip by name and would also drop, say, a git branch called venv."""
    names = rebuildable_names()
    found, unsafe, stack = [], set(), list(paths)
    while stack:
        d = stack.pop()
        try:
            entries = list(os.scandir(d))
        except OSError:
            continue
        for e in entries:
            if e.name in names:
                (found.append(e.path) if looks_rebuildable(e.path, e.name) else unsafe.add(e.name))
            elif e.is_dir(follow_symlinks=False):
                stack.append(e.path)
    return [n for n in names if n not in unsafe], found


def clear_rebuildable(path, job):
    found = rebuildable_in([check_folder(path)])[1]
    if not found:
        raise Problem("There is nothing rebuildable in this folder.")
    for n, p in enumerate(found):
        job.check()
        job.stage, job.part = "Moving %s to the Trash" % tilde(p), n / len(found)
        size = du(p) or 0
        trash(p)
        job.freed += size


# ---------- packing a folder in place ----------

def check_folder(path, removing=False, file_ok=False):
    path = os.path.realpath(HOME + path[1:] if path.startswith("~/") else path)
    if not personal(path) or os.path.dirname(path) == "/Volumes" or not (os.path.isdir(path) or file_ok and os.path.isfile(path)):
        raise Problem("Choose a folder inside your home folder or on an external drive.")
    if removing and os.path.dirname(path) == HOME and os.path.basename(path) in ("Desktop", "Documents", "Downloads", "Movies", "Music", "Pictures", "Public", "Applications"):
        raise Problem("macOS needs %s, so it cannot be removed. Pack it without removing the original, or pick a folder inside it." % tilde(path))
    roots = [dest_info(i) for i in settings.get("dests", {})]
    if any(r and (r + "/").startswith(path + "/") for r in roots):
        raise Problem("Your archive is inside this folder. Choose a different one.")
    return path


def pack_folder(path, job, fmt="zip", leave_out=False, remove=False):
    """Zip or tar a folder next to itself, with the same checks as archiving."""
    if fmt not in ("zip", "tar.gz"):
        raise Problem("Choose zip or tar.gz.")
    path = check_folder(path, remove, True)
    if remove and in_use([path]):
        raise Problem("Something in this folder is running. Quit it, then try again.")
    base, name = os.path.split(path)
    skip = rebuildable_in([path])[0] if leave_out else ()
    partial = os.path.join(base, ".%s.partial" % uuid.uuid4().hex[:12])
    try:
        live = aar.walk(base, [name], skip)
        total = sum(e[1] for e in live.values())
        free = disk(base)["free"]
        if free < total * 0.25 + 200 * 1024 * 1024:
            raise Problem("Not enough room next to the folder. %s is free." % human(free))
        m = Meter(job, total)
        m.stage("Reading the original", 0, .2)
        hashes = aar.hash_tree(base, live, m.tick)
        m.stage("Packing", .2, .7)
        aar.pack(base, name, partial, fmt, skip, m.watch(partial))
        m.stage("Checking the copy", .7, .97)
        aar.compare(live, hashes, aar.contents(partial, m.tick, fmt))
        job.check()
        out = os.path.join(base, clean_name(name) + "." + fmt)
        n = 2
        while os.path.lexists(out):
            out = os.path.join(base, "%s (%d).%s" % (clean_name(name), n, fmt))
            n += 1
        os.rename(partial, out)
        if remove:
            m.stage("Moving the original to the Trash", .97, 1)
            if signature(aar.walk(base, [name], skip)) != signature(live):
                raise Problem("Packed, but the folder changed meanwhile, so the original was left in place.")
            size = du(path) or total
            trash(path)
            job.freed += size
        return {"path": out, "label": tilde(out), "before": total, "after": os.path.getsize(out)}
    finally:
        if os.path.lexists(partial):
            os.remove(partial)


# ---------- archiving ----------

def nearest_base(paths):
    return os.path.dirname(paths[0]) if len(paths) == 1 else os.path.commonpath([os.path.dirname(p) for p in paths])


def in_use(paths):
    running = running_paths()
    return any(r.startswith(p.rstrip("/") + "/") for p in paths for r in running)


class Meter:
    """Turns byte counts from several stages into one 0..1 progress figure."""

    def __init__(self, job, total):
        self.job, self.total, self.lo, self.hi, self.n = job, max(total, 1), 0, 0, 0

    def stage(self, text, lo, hi):
        self.job.check()
        self.job.stage, self.lo, self.hi, self.n = text, lo, hi, 0
        self.job.part = lo

    def tick(self, n):
        self.job.check()
        self.n += n
        self.job.part = self.lo + (self.hi - self.lo) * min(1, self.n / self.total)

    def watch(self, path):
        def poll():
            self.job.check()
            try:
                size = os.path.getsize(path) if os.path.isfile(path) else None
            except OSError:
                size = None
            if size:
                self.job.part = self.lo + (self.hi - self.lo) * min(1, size / self.total)
        return poll


def stage_clone(base, rels, tag):
    """Instant copy-on-write snapshot, so scattered files can be packed as one tree."""
    tmp = os.path.join(WORK, "pack-" + tag)
    shutil.rmtree(tmp, ignore_errors=True)
    for r in rels:
        dst = os.path.join(tmp, r)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        aar.spawn(["/bin/cp", "-cRp", os.path.join(base, r), dst], lambda: None)
    return tmp


def sweep(root):
    """Remove half-written copies left when a drive was unplugged. Only Attic's own temporary names, and only old ones,
    because another Mac could be writing to the same network drive."""
    for d, folders, files in os.walk(root):
        folders[:] = [f for f in folders if d != root or f != "_catalog"] if d.count("/") - root.count("/") < 4 else []
        for n in list(folders) + files:
            p = os.path.join(d, n)
            if re.match(r"^\.[0-9a-f]{12}\.partial$", n) and time.time() - os.lstat(p).st_mtime > 3600:
                shutil.rmtree(p, ignore_errors=True) if os.path.isdir(p) and not os.path.islink(p) else os.remove(p)
                if n in folders:
                    folders.remove(n)


def archive(item, job, after="trash", compress="auto", skip_rebuildable=False, include_extra=True, fmt="aar", newest=False, dest=None):
    ident, root = current(dest)
    if not root:
        raise Problem("Connect your backup drive or choose a backup folder first.")
    members = [p for p in item["members"] if os.path.lexists(p)]
    shared = [p for p in item.get("shared", []) if os.path.lexists(p)]
    if item["category"] == "apps" and not include_extra:
        shared = []
    if not members:
        raise Problem("It is no longer on this Mac.")
    for p in members:
        if (root + "/").startswith(p.rstrip("/") + "/"):
            raise Problem("Your archive folder is inside this item, so it cannot be archived there.")
    if after == "trash" and in_use(members):
        raise Problem("It is running. Quit it, then try again.")

    sweep(root)
    skip = rebuildable_in(members)[0] if skip_rebuildable and item["category"] == "projects" else ()
    everything = members + shared
    base = nearest_base(everything)
    rels = [os.path.relpath(p, base) for p in everything]
    single = len(rels) == 1
    tag = uuid.uuid4().hex[:12]
    tmp = partial = None
    opened = []
    try:
        live = aar.walk(base, rels, skip)
        # Copying counts as opening a file. Remember when models were really last used.
        opened = [(os.path.join(base, p), os.lstat(os.path.join(base, p))) for p, e in live.items()
                  if e[0] == "F" and item["category"] == "models"]
        total = sum(e[1] for e in live.values())
        is_file = single and live[rels[0]][0] == "F"
        fs = filesystem(root)[0]
        # Drives without symbolic links (exFAT) can only hold folders safely inside an archive file.
        packed = not is_file and (compress == "always" or bool(skip) or fs not in LINKS_OK or not single
                                  or (compress == "auto" and item["category"] in ("apps", "projects")))
        packed = packed or (is_file and compress == "always")
        algorithm = "raw" if compress == "never" or (compress == "auto" and item["category"] == "models") else "lzfse"
        # Apps and models rely on details only Apple Archives keep (signatures, links between files).
        kind = fmt if packed and single and algorithm == "lzfse" and fmt in FORMATS and item["category"] in ("projects", "files") else "aar"
        algorithm = algorithm if kind == "aar" else kind
        free = disk(root)["free"]
        need = total if not packed or algorithm == "raw" else total * 0.25
        if free < need + 200 * 1024 * 1024:
            raise Problem("Not enough room on the drive. This needs about %s and %s is free (Attic keeps 200 MB spare)." % (human(need), human(free)))
        if fs == "msdos" and total > 4 * 1024 ** 3:
            raise Problem("This drive is formatted as FAT32, which cannot hold files over 4 GB. Reformat it as APFS or exFAT.")

        m = Meter(job, total)
        source = base
        if not single:
            m.stage("Taking a snapshot", 0, .02)
            source = tmp = stage_clone(base, rels, tag)
        m.stage("Reading the original", .02, .25)
        tree = aar.walk(source, rels, skip)
        hashes = aar.hash_tree(source, tree, m.tick)

        folder = os.path.join(root, *[clean_name(p) for p in item["shelf"]])
        os.makedirs(folder, exist_ok=True)
        name = clean_name(item["name"] + (" " + item["version"] if item.get("version") else ""))
        if packed:
            payload = unique(os.path.join(folder, name + "." + kind))
        else:
            payload = unique(os.path.join(folder, clean_name(os.path.basename(rels[0]))))
        partial = os.path.join(folder, ".%s.partial" % tag)
        m.stage("Compressing" if packed and algorithm != "raw" else "Copying", .25, .65)
        if packed:
            aar.pack(source, rels[0] if single else None, partial, algorithm, skip, m.watch(partial))
        else:
            aar.spawn(["/usr/bin/ditto", os.path.join(source, rels[0]), partial], m.watch(partial))
        m.stage("Checking the copy", .65, .97)
        if packed:
            got = aar.contents(partial, m.tick, kind)
        else:
            got = read_plain(partial, rels[0], m.tick)
        aar.compare(tree, hashes, got)

        job.check()
        os.rename(partial, payload)
        rec = {"id": tag, "dest": ident, "item": item["id"], "name": item["name"], "category": item["category"],
               "group": item.get("group", ""), "created": time.time(), "home": HOME, "base": base, "members": members,
               "shared": shared, "mode": "packed" if packed else "plain", "skipped": list(skip),
               "payload": os.path.relpath(payload, root), "bytes": total, "files": len(hashes),
               "stored": aar_size(payload)}
        save(rec, root, [[p, e[0], e[1], hashes.get(p) if e[0] == "F" else e[3]] for p, e in tree.items()])
        write_inventory(ident, root)

        if after == "trash":
            m.stage("Moving the original to the Trash", .97, 1)
            fresh = aar.walk(base, rels, skip)
            if signature(fresh) != signature(live):
                raise Problem("Archived, but it changed while copying, so the original was left on your Mac. Archive it again to catch up.")
            if in_use(members):
                raise Problem("Archived, but it was opened while copying, so the original was left on your Mac.")
            for p in members:
                trash(p)
        if newest:
            for old in records():
                if old["item"] == item["id"] and old["dest"] == ident and old["id"] != tag:
                    try:
                        forget(old["id"])
                    except Problem as e:
                        raise Problem("Archived, but the older copy could not be removed. %s" % e)
        job.freed += (total if item.get("frees") is None else item["frees"]) if after == "trash" else 0
        return rec
    finally:
        if partial and os.path.lexists(partial):
            shutil.rmtree(partial, ignore_errors=True) if os.path.isdir(partial) else os.remove(partial)
        if tmp:
            shutil.rmtree(tmp, ignore_errors=True)
        for path, st in opened:
            try:
                if os.lstat(path).st_mtime_ns == st.st_mtime_ns:
                    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))
            except OSError:
                pass


def signature(tree):
    return {p: tuple(e) for p, e in tree.items() if not p.endswith(".DS_Store")}


def aar_size(path):
    if os.path.isfile(path):
        return os.path.getsize(path)
    return sum(e[1] for e in aar.walk(os.path.dirname(path), [os.path.basename(path)]).values())


def read_plain(path, rel, tick):
    """Read an ordinary copy back off the drive, keyed the way the original was."""
    parent, name = os.path.split(path)
    tree = aar.walk(parent, [name])
    hashes = aar.hash_tree(parent, tree, tick, nocache=True)
    return {rel + p[len(name):]: (e[0], e[1], hashes.get(p) if e[0] == "F" else e[3]) for p, e in tree.items()}


# ---------- restoring ----------

def remap(path, rec):
    """The same place under this Mac's home folder, if the archive came from another account."""
    old = rec.get("home", HOME)
    return HOME + path[len(old):] if path == old or path.startswith(old + "/") else path


def safe_target(path):
    path = os.path.normpath(path)
    if os.path.isabs(path) and (path.startswith(HOME + "/") or path.startswith(APPS_DIR + "/")):
        return path
    return os.path.join(HOME, "Attic Restored", os.path.basename(path))


def restore(ident, job):
    rec = record(ident)
    root = dest_info(rec["dest"])
    if not root:
        raise Problem("It is stored on %s. Connect that drive first."
                      % name_of(rec["dest"]))
    payload = os.path.normpath(os.path.join(root, rec["payload"]))
    if not payload.startswith(root + "/") or not os.path.lexists(payload):
        raise Problem("The archived file is missing from the drive: %s" % rec["payload"])
    if disk(HOME)["free"] < rec["bytes"] + 2 * 1024 ** 3:
        raise Problem("Not enough room on your Mac. This needs %s plus a little spare." % human(rec["bytes"]))
    files = files_of(ident)
    tree = {f[0]: [f[1], f[2], 0, f[3] if f[1] == "L" else None] for f in files}
    hashes = {f[0]: f[3] for f in files if f[1] == "F"}
    tmp = os.path.join(WORK, "restore-" + uuid.uuid4().hex[:12])
    os.makedirs(tmp)
    m = Meter(job, rec["bytes"])
    placed = []
    try:
        m.stage("Copying back", 0, .6)
        everything = rec["members"] + rec["shared"]
        rels = [os.path.relpath(p, rec["base"]) for p in everything]
        if any(r.startswith("..") for r in rels):
            raise Problem("This entry's catalog record is damaged.")
        if rec["mode"] == "packed":
            aar.unpack(payload, tmp, job.check)
        else:
            os.makedirs(os.path.dirname(os.path.join(tmp, rels[0])), exist_ok=True)
            aar.spawn(["/usr/bin/ditto", payload, os.path.join(tmp, rels[0])], job.check)
        m.stage("Checking every file", .6, .97)
        got_tree = aar.walk(tmp, rels)
        got_hash = aar.hash_tree(tmp, got_tree, m.tick)
        aar.compare(tree, hashes, {p: (e[0], e[1], got_hash.get(p) if e[0] == "F" else e[3]) for p, e in got_tree.items()})
        m.stage("Putting it back", .97, 1)
        shared = set(rec["shared"])
        # Reverse order: an Ollama manifest is listed first but must land after the files it points to.
        for p, rel in reversed(list(zip(everything, rels))):
            src, target = os.path.join(tmp, rel), safe_target(remap(p, rec))
            if os.path.lexists(target):
                if p in shared or identical(src, target):
                    continue
                target = unique(os.path.join(os.path.dirname(target), "Restored " + os.path.basename(target)))
            os.makedirs(os.path.dirname(target), exist_ok=True)
            shutil.move(src, target)
            placed.append(target)
        return placed
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def identical(a, b):
    def facts(p):
        parent, name = os.path.split(p)
        t = aar.walk(parent, [name])
        hashes = aar.hash_tree(parent, t, lambda n: None)
        return {k[len(name):]: (e[0], e[1], e[3], hashes.get(k)) for k, e in t.items() if not k.endswith(".DS_Store")}
    return facts(a) == facts(b)


def forget(ident):
    """Move an archived copy to the drive's Trash and drop its record."""
    rec = record(ident)
    root = dest_info(rec["dest"])
    if not root:
        raise Problem("Connect the drive that holds this copy first.")
    payload = os.path.normpath(os.path.join(root, rec["payload"]))
    if payload.startswith(root + "/"):
        trash(payload)
    for folder in (os.path.join(root, "_catalog"), LOCAL):
        for suffix in (".item.json", ".files.gz"):
            try:
                os.remove(os.path.join(folder, ident + suffix))
            except OSError:
                pass
    write_inventory(rec["dest"], root)


def search(q):
    """Find a file by name inside every archive, drive connected or not."""
    q, hits = q.lower(), []
    for r in records():
        try:
            for f in files_of(r["id"]):
                if f[1] == "F" and q in f[0].rsplit("/", 1)[-1].lower():
                    hits.append({"id": r["id"], "in": r["name"], "path": f[0], "bytes": f[2]})
                    if len(hits) >= 200:
                        return hits
        except Problem:
            continue
    return hits
