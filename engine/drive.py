"""Looking after a target drive: what is on it, whether the copies are still good, room, and moving between drives.

The same rule as everywhere: a copy is read back and compared before whatever it replaces goes to the Trash.
"""
import functools, hashlib, json, os, shutil, threading, time, uuid
import aar, scan, store, sync
from util import APPS_DIR, DAY, HOME, SUPPORT, TEST, WORK, Problem, clean_name, disk, du, filesystem, h, human, is_attic, read_json, same_volume, settings, tilde, trash, unique, write_json

DIR = os.path.join(SUPPORT, "drives")
DUE = 90 * DAY
SYSTEM = {"System", "Library", "Users", "Applications", "Volumes", "Network", "private", "usr", "bin", "sbin", "opt", "etc", "var", "tmp", "cores", "dev", "home",
          "Backups.backupdb", "System Volume Information", "$RECYCLE.BIN", "Previous Content"}
_busy, _lock = set(), threading.Lock()


def need_root(ident):
    root = store.dest_info(ident)
    if not root:
        raise Problem("Connect %s first." % store.name_of(ident))
    return root


def on(ident):
    return [r for r in store.records() if r["dest"] == ident]


# ---------- where copies are ----------

def spots():
    """{item: the separate disks that hold a good copy}. An unplugged drive gets the benefit of the doubt."""
    out, roots = {}, {}
    for r in store.records():
        d = r["dest"]
        if d not in roots:
            roots[d] = (store.dest_info(d), store.spot(d))
        s = out.setdefault(r["item"], set())
        if any(os.path.lexists(store.remap(p, r)) for p in r["members"][:1]):
            s.add("mac")
        if not r.get("bad") and (not roots[d][0] or store.lies(r, roots[d][0])):
            s.add(roots[d][1])
    for p in sync.pairs():
        s = out.setdefault(p["item"], set())
        if os.path.lexists(p["src"]):
            s.add("mac")
        if p["last"] and not p.get("bad"):
            s.add(store.spot(p["dest"]))
    return out


def care(scanner, where, recs):
    """What needs the person's attention: too few copies, damaged copies, drives not checked for a while."""
    single = []
    for item in settings.get("twice", []):
        if len(where.get(item, ())) < 2:
            r = next((r for r in recs if r["item"] == item), None)
            i = scanner.items.get(item) or scanner.away.get(item) or r
            if i:
                single.append({"item": item, "name": i["name"], "rec": r["id"] if r else None, "dest": r["dest"] if r else None})
    due = [d for d in settings.get("dests", {}) if (t := oldest([r for r in recs if r["dest"] == d])) is not None and t < time.time() - DUE]
    return {"single": single, "bad": [{"id": r["id"], "name": r["name"], "dest": r["dest"], "why": r["bad"]} for r in recs if r.get("bad")], "due": due}


def oldest(recs):
    return min((r.get("checked") or r["created"] for r in recs), default=None)


def set_two(item, want):
    now = [i for i in settings.get("twice", []) if i != item]
    settings.set(twice=now + [item] if want else now)


# ---------- what is on a drive ----------

def base_of(root):
    """The folder Attic's own folder sits in, when looking around in there makes sense."""
    base = os.path.dirname(root)
    if os.path.basename(root) not in store.FOLDERS or (HOME + "/").startswith(base.rstrip("/") + "/") or same_volume(root, HOME) and not TEST:
        return None
    return base


def loose(ident, root):
    """What lies next to Attic's folder and is not on its list yet."""
    base, out = base_of(root), []
    if not base:
        return out
    known = [p for p in (os.path.normpath(os.path.join(root, r["payload"])) for r in on(ident) if r.get("adopted"))]
    try:
        entries = sorted(os.scandir(base), key=lambda e: e.name.lower())
    except OSError:
        return out
    for e in entries:
        if e.name.startswith(".") or e.is_symlink() or e.name in SYSTEM or e.name.endswith((".sparsebundle", ".backupbundle")) or e.path == root or (root + "/").startswith(e.path + "/") \
                or is_attic(e.path) or e.path in known:
            continue
        out.append({"name": e.name, "path": e.path, "category": guess(e.path), "folder": e.is_dir(), "part": any(k.startswith(e.path + "/") for k in known)})
    return out


def guess(path):
    if path.endswith(".app"):
        return "apps"
    try:
        return "projects" if os.path.isdir(path) and set(os.listdir(path)) & (scan.MARKERS - {"README.md", "index.html"}) else "files"
    except OSError:
        return "files"


def measure(ident):
    """Sizes take a while, so they are found in the background and remembered for when the drive is away."""
    with _lock:
        if ident in _busy:
            return
        _busy.add(ident)

    def work():
        try:
            root = store.dest_info(ident)
            if not root:
                return
            things = loose(ident, root)
            for t in things:
                t["size"] = du(t["path"])
            pairs = {p["id"]: du(os.path.join(root, p["rel"])) or 0 for p in sync.pairs() if p["dest"] == ident}
            aside = [dict(a, size=du(a["path"]) or 0) for a in set_aside(root)]
            if store.dest_info(ident):  # not pulled out meanwhile
                write_json(os.path.join(DIR, ident + ".json"), {"when": time.time(), "disk": disk(root), "loose": things, "pairs": pairs, "aside": aside})
        except OSError:
            pass
        finally:
            _busy.discard(ident)
    threading.Thread(target=work, daemon=True).start()


def set_aside(root):
    top, out = os.path.join(root, "Synced", "_replaced"), []
    for n in sorted(os.listdir(top)) if os.path.isdir(top) else []:
        p = os.path.join(top, n)
        if os.path.isdir(p) and not os.path.islink(p) and not n.startswith("."):
            out.append({"name": n, "path": p})
    return out


def view(ident, again=False):
    d = store.dest_state(ident) if ident in settings.get("dests", {}) else None
    if not d:
        raise Problem("That drive is no longer listed.")
    root, saved = store.dest_info(ident), read_json(os.path.join(DIR, ident + ".json"), {})
    if root and (again or time.time() - saved.get("when", 0) > 600):
        measure(ident)
    recs, where = on(ident), spots()
    mine = [p for p in sync.pairs() if p["dest"] == ident]
    cats = {}
    for r in recs:
        cats[r["category"]] = cats.get(r["category"], 0) + r["stored"]
    synced = sum(saved.get("pairs", {}).get(p["id"], 0) for p in mine)
    aside = sum(a["size"] for a in saved.get("aside", []))
    listed = {r["payload"] for r in recs if r.get("adopted")}
    room = disk(root) if root else saved.get("disk")
    used = room["total"] - room["free"] if room else 0
    return dict(d, room=room, seen=saved.get("when"), looking=ident in _busy, cats=cats, synced=synced, aside=aside,
                other=max(0, used - sum(cats.values()) - synced - aside), count=len(recs) + len(mine),
                loose=[t for t in saved.get("loose", []) if os.path.relpath(t["path"], root or t["path"]) not in listed], around=bool(root and base_of(root)), base=tilde(base_of(root)) if root and base_of(root) else None,
                only=sorted(r["id"] for r in recs if where.get(r["item"]) == {store.spot(ident)}), spots={r["item"]: len(where.get(r["item"], ())) for r in recs},
                check={"oldest": oldest(recs), "due": [r["id"] for r in recs if (r.get("checked") or r["created"]) < time.time() - DUE], "bad": [r["id"] for r in recs if r.get("bad")]})


# ---------- are the copies still good ----------

def expected(rec):
    files = store.files_of(rec["id"])
    return {f[0]: [f[1], f[2], 0, f[3] if f[1] == "L" else None] for f in files}, {f[0]: f[3] for f in files if f[1] == "F"}


def top_of(rec):
    """The name a plain copy had, which is how its file list starts."""
    return os.path.relpath(rec["members"][0], rec["base"])


def kind_of(path):
    return "zip" if path.endswith(".zip") else "tar.gz" if path.endswith(".tar.gz") else "aar"


def read(rec, path, tick):
    return aar.contents(path, tick, kind_of(path)) if rec["mode"] == "packed" else store.read_plain(path, top_of(rec), tick)


def verify(ident, job):
    """Read a whole copy and compare every file with the fingerprint taken from the original."""
    rec = store.record(ident)
    root = need_root(rec["dest"])
    m = store.Meter(job, rec["bytes"])
    m.stage("Reading the copy", 0, 1)
    bad = ""
    try:
        path = store.payload_of(rec, root)
        if not os.path.lexists(path):
            raise Problem("It is missing from the drive.")
        aar.compare(*expected(rec), read(rec, path, m.tick))
    except (Problem, OSError, RuntimeError) as e:
        if not store.dest_info(rec["dest"]):
            raise Problem("%s was disconnected. Connect it and check again." % store.name_of(rec["dest"]))
        bad = str(e) if isinstance(e, Problem) else "It could not be read (%s)." % e
    store.save(dict(rec, checked=time.time(), bad=bad), root)
    if bad:
        raise Problem(bad + (" If you changed it yourself, choose Accept as it is now." if rec.get("adopted") else " Copy it again from your Mac or another drive if you can."))


# ---------- from drive to drive ----------

@functools.lru_cache(4096)
def fingerprint(ident):
    """The same for two copies with the same contents, whatever they are called."""
    d = hashlib.sha256()
    rows = [f for f in store.files_of(ident) if not f[0].endswith(".DS_Store")]
    tops = {f[0].split("/")[0] for f in rows}
    cut = len(next(iter(tops))) if len(tops) == 1 else 0
    for f in sorted(rows, key=lambda f: f[0][cut:]):
        d.update(json.dumps([f[0][cut:], f[1], f[2], f[3]]).encode("utf-8", "surrogateescape"))
    return d.hexdigest()


def transfer(ident, to, move, job):
    rec = store.record(ident)
    src, dst = need_root(rec["dest"]), need_root(to)
    if to == rec["dest"]:
        raise Problem("It is on %s already." % store.name_of(to))
    store.must_accept(to, rec["category"])
    path = store.payload_of(rec, src)
    if not os.path.lexists(path):
        raise Problem("The copy is missing from %s." % store.name_of(rec["dest"]))
    twin = next((r for r in on(to) if r["item"] == rec["item"] and r["bytes"] == rec["bytes"] and store.lies(r, dst) and fingerprint(r["id"]) == fingerprint(ident)), None)
    if twin:
        if not move:
            raise Problem("%s already has this copy." % store.name_of(to))
        verify(twin["id"], job)
        store.forget(ident)
        return twin
    tree, hashes = expected(rec)
    folder, fs = os.path.isdir(path) and not os.path.islink(path), filesystem(dst)[0]
    pack = folder and rec["mode"] == "plain" and fs not in store.LINKS_OK  # exFAT cannot hold links and permissions, an archive file can
    size, free = store.aar_size(path), disk(dst)["free"]
    if free < size + store.spare(to):
        raise Problem("Not enough room on %s. This needs %s and %s is free (Attic keeps %s spare)." % (store.name_of(to), human(size), human(free), human(store.spare(to))))
    if fs == "msdos" and size > 4 * 1024 ** 3:
        raise Problem("This drive is formatted as FAT32, which cannot hold files over 4 GB. Reformat it as APFS or exFAT.")
    store.sweep(dst)
    tag = uuid.uuid4().hex[:12]
    shelf = [rec["category"].title() if rec["category"] != "models" else "AI Models"] if rec.get("adopted") else os.path.dirname(rec["payload"]).split("/")
    into = os.path.join(dst, *[clean_name(s) for s in shelf if s])
    os.makedirs(into, exist_ok=True)
    partial, stage = os.path.join(into, ".%s.partial" % tag), None
    m = store.Meter(job, rec["bytes"])
    try:
        m.stage("Copying to %s" % store.name_of(to), 0, .5)
        if pack:
            parent, name = os.path.split(path)
            if name != top_of(rec):  # the archive must carry the original name
                if disk(HOME)["free"] < size + 2 * 1024 ** 3:
                    raise Problem("Your Mac needs %s free for a moment to repack this." % human(size))
                stage = os.path.join(WORK, "pack-" + tag)
                os.makedirs(stage)
                aar.spawn(["/usr/bin/ditto", path, os.path.join(stage, top_of(rec))], job.check)
                parent, name = stage, top_of(rec)
            aar.pack(parent, name, partial, "raw" if rec["category"] == "models" else "lzfse", (), m.watch(partial))
        else:
            aar.spawn(["/usr/bin/ditto", path, partial], m.watch(partial))
        m.stage("Checking the copy", .5, .98)
        new = dict(rec, id=tag, dest=to, mode="packed" if pack else rec["mode"])
        try:
            got = aar.contents(partial, m.tick, "aar" if pack else kind_of(path)) if new["mode"] == "packed" else store.read_plain(partial, top_of(rec), m.tick)
            aar.compare(tree, hashes, got)
        except Problem as e:
            if store.dest_info(to) and store.dest_info(rec["dest"]):
                raise Problem("The new copy does not match the original fingerprints, so it was thrown away and the old copy stays. Check the copy on %s. (%s)" % (store.name_of(rec["dest"]), e))
            raise
        job.check()
        name = top_of(rec) if rec["mode"] == "plain" else os.path.basename(path)
        final = unique(os.path.join(into, clean_name(name) + (".aar" if pack else "")))
        os.rename(partial, final)
        new.update(payload=os.path.relpath(final, dst), stored=store.aar_size(final), checked=time.time(), bad="")
        new.pop("adopted", None)
        store.save(new, dst, store.files_of(ident))
        store.write_inventory()
        if move:
            m.stage("Moving the old copy to the Trash", .98, 1)
            store.forget(ident)
        return new
    finally:
        if os.path.lexists(partial):
            shutil.rmtree(partial, ignore_errors=True) if os.path.isdir(partial) and not os.path.islink(partial) else os.remove(partial)
        if stage:
            shutil.rmtree(stage, ignore_errors=True)


def transfer_pair(ident, to, job):
    """Keep an item in sync with another drive instead. The old copy goes only once the new one is complete."""
    p = sync.get(ident)
    need_root(p["dest"]), need_root(to)
    store.must_accept(to, p["category"])
    sync.run(ident, job)  # edits made on the old drive come along
    p, state = sync.get(ident), read_json(os.path.join(sync.DIR, ident + ".json"), {})
    sync.drop(ident)
    new = None
    try:
        new = sync.add({"id": p["item"], "name": p["name"], "category": p["category"], "members": [p["src"]], "group": p["group"]}, to, p["skip"])
        r = sync.run(new["id"], job)
    except BaseException:
        if new:
            sync.drop(new["id"])
        with sync._lock:
            write_json(os.path.join(sync.DIR, ident + ".json"), state)
            write_json(sync.LIST, sync.pairs() + [p])
        raise
    sync.remove_copy(p)
    return r


def retire_steps(ident, to):
    """Everything Attic keeps on one drive goes to another, then the drive leaves the list."""
    root = need_root(ident)
    need_root(to)
    if ident == to:
        raise Problem("Pick another drive.")
    if store.spot(ident) == store.spot(to):
        raise Problem("Both are on the same disk. Pick a folder on another drive.")
    recs, pairs = on(ident), [p for p in sync.pairs() if p["dest"] == ident]
    for c in {x["category"] for x in recs + pairs}:
        store.must_accept(to, c)
    need, free = sum(store.aar_size(store.payload_of(r, root)) for r in recs if store.lies(r, root)) + sum(du(os.path.join(root, p["rel"])) or 0 for p in pairs), disk(need_root(to))["free"]
    if free < need + store.spare(to):
        raise Problem("Not enough room on %s. This needs %s and %s is free." % (store.name_of(to), human(need), human(free)))

    def one(r):
        def work(job):
            new = transfer(r["id"], to, True, job)
            job.log = log(r, new, True)
        return work

    def pair(p):
        def work(job):
            r = transfer_pair(p["id"], to, job)
            job.log = {"category": p["category"], "bytes": r["bytes"], "drive": store.name_of(to)}
        return work

    def finish(job):
        left = len(on(ident)) + sum(1 for p in sync.pairs() if p["dest"] == ident)
        if left:
            raise Problem("%d could not move, so %s stays on the list. Nothing was lost; try those again." % (left, store.name_of(ident)))
        settings.set(routes={k: to if v == ident else v for k, v in settings.get("routes", {}).items()},
                     waiting=[dict(w, dest=to, body=dict(w["body"], dest=to)) if w["dest"] == ident else w for w in settings.get("waiting", [])],
                     dest=to if settings.get("dest") == ident else settings.get("dest"))
        job.log = {"bytes": 0, "drive": store.name_of(to)}
        store.drop_dest(ident)
    return [(r["name"], one(r)) for r in recs] + [(p["name"], pair(p)) for p in pairs] + [("Retired " + store.name_of(ident), finish)]


def log(old, new, move):
    return {"did": "transferred" if move else "copied", "category": new["category"], "bytes": new["bytes"], "stored": new["stored"], "drive": store.name_of(new["dest"]), "from": store.name_of(old["dest"]), "id": new["id"]}


# ---------- room on a drive ----------

def spare_copies(ident):
    """What a drive could lose, in groups. Nothing here is the last good copy on that drive of anything not on the Mac."""
    root, recs, out, gone = need_root(ident), [r for r in on(ident)], [], set()
    good = lambda r: not r.get("bad") and store.lies(r, root)
    row = lambda r, group, why, tick: out.append({"key": "rec:" + r["id"], "name": r["name"], "why": why, "size": r["stored"], "group": group, "tick": tick and not r.get("adopted"), "when": r["created"], "two": r["item"] in settings.get("twice", [])}) or gone.add(r["id"])
    newest = {}
    for r in recs:  # newest first
        if good(r) and r["item"] not in newest:
            newest[r["item"]] = r
        elif r["item"] in newest and not r.get("bad"):
            row(r, "older", "A newer copy from %s is kept" % time.strftime("%d %b %Y", time.localtime(newest[r["item"]]["created"])), True)
    same = {}
    for r in recs:
        if r["id"] not in gone and good(r) and r["bytes"]:
            same.setdefault((r["bytes"], r["files"]), []).append(r)
    for rs in same.values():
        seen = {}
        for r in rs if len(rs) > 1 else []:
            keep = seen.setdefault(fingerprint(r["id"]), r)
            if keep is not r:
                row(r, "same", "Identical to %s, which is kept" % (keep["name"] if keep["name"] != r["name"] else "%s from %s" % (keep["name"], tilde(keep["members"][0]))), False)
    for a in set_aside(root):
        out.append({"key": "aside:" + a["name"], "name": a["name"], "why": "Older versions set aside while syncing. They go by themselves after 30 days", "size": du(a["path"]) or 0, "group": "aside", "tick": True, "when": None, "two": False})
    for r in recs:
        if r["id"] not in gone and all(os.path.lexists(store.remap(p, r)) for p in r["members"]):
            row(r, "mac", "Still on your Mac too. Removing this leaves only that one", False)
    return out


def clear(ident, key, job):
    """Remove one thing from the list above, after looking again that it may go."""
    i = next((i for i in spare_copies(ident) if i["key"] == key), None)
    if not i:
        raise Problem("It is no longer safe to remove, so it was left alone.")
    job.stage = "Moving to the drive's Trash"
    kind, _, name = key.partition(":")
    if kind == "rec":
        store.forget(name)
    else:
        trash(next(a["path"] for a in set_aside(need_root(ident)) if a["name"] == name))
    job.log = {"label": i["name"], "bytes": i["size"], "drive": store.name_of(ident), "category": "files"}


# ---------- what was there already ----------

def check_loose(ident, path):
    root = need_root(ident)
    base, path = base_of(root), os.path.realpath(path)
    if not base:
        raise Problem("This target is on your Mac's own disk, so there is nothing to add. This is for external drives.")
    if not path.startswith(base.rstrip("/") + "/") or not os.path.exists(path):
        raise Problem("Choose something on %s." % store.label(root))
    if (root + "/").startswith(path + "/") or (path + "/").startswith(root + "/"):
        raise Problem("That is Attic's own folder.")
    if path[len(base.rstrip("/")) + 1:].split("/")[0] in SYSTEM:
        raise Problem("That belongs to the system.")
    for r in on(ident):
        q = os.path.normpath(os.path.join(root, r["payload"]))
        if r.get("adopted") and ((q + "/").startswith(path + "/") or (path + "/").startswith(q + "/")):
            raise Problem("%s already covers part of this." % r["name"])
    return root, path


def adopt(ident, path, scanner, job, category=None):
    """Put something that is already on the drive on Attic's list. It stays where it is."""
    root, path = check_loose(ident, path)
    category = category or guess(path)
    parent, name = os.path.split(path)
    job.stage = "Reading %s" % name
    tree = aar.walk(parent, [name])
    total = sum(e[1] for e in tree.values())
    m = store.Meter(job, total)
    m.stage("Taking fingerprints", 0, 1)
    hashes = aar.hash_tree(parent, tree, m.tick)
    strip = lambda d, n, hs: {k[len(n):]: (e[0], e[1], hs.get(k) if e[0] == "F" else e[3]) for k, e in d.items() if not k.endswith(".DS_Store")}
    mine, twin = strip(tree, name, hashes), None
    for i in list(scanner.items.values()):  # the same thing on the Mac makes this a copy of it, but only if every file matches
        p = i["members"][0]
        if i["category"] != category or len(i["members"]) != 1 or os.path.basename(p) != name or not os.path.lexists(p):
            continue
        try:
            there = aar.walk(os.path.dirname(p), [name])
            if {k: v[:2] for k, v in strip(there, name, {}).items()} == {k: v[:2] for k, v in mine.items()} and strip(there, name, aar.hash_tree(os.path.dirname(p), there, lambda n: job.check())) == mine:
                twin = i
                break
        except (Problem, OSError):
            continue
    if twin:
        item, member = twin, twin["members"][0]
    else:
        folder = {"apps": APPS_DIR, "projects": next((p for p in scan.project_roots() if os.path.basename(p) != "Desktop"), h("Projects"))}.get(category, h("Documents"))
        stem, ext = os.path.splitext(name) if os.path.isfile(path) or name.endswith(".app") else (name, "")
        taken, member, n = {p for r in store.records() for p in r["members"]} | {q for i in list(scanner.items.values()) for q in i["members"]}, os.path.join(folder, name), 1
        while os.path.lexists(member) or member in taken:
            member, n = os.path.join(folder, "%s (from %s%s)%s" % (stem, clean_name(store.name_of(ident).replace(" / ", " ")), " %d" % n if n > 1 else "", ext)), n + 1
        item = scan.item(category, member)
    top = os.path.basename(member)
    if disk_changed(tree, aar.walk(parent, [name])):
        raise Problem("It changed while being read. Try again.")
    rec = {"id": uuid.uuid4().hex[:12], "dest": ident, "item": item["id"], "name": item["name"], "category": category, "group": item.get("group", ""), "created": time.time(), "home": HOME,
           "base": os.path.dirname(member), "members": [member], "shared": [], "mode": "plain", "skipped": [], "payload": os.path.relpath(path, root), "bytes": total, "files": len(hashes),
           "stored": total, "adopted": True, "checked": time.time(), "bad": ""}
    store.save(rec, root, [[top + k[len(name):], e[0], e[1], hashes.get(k) if e[0] == "F" else e[3]] for k, e in tree.items()])
    store.write_inventory()
    return rec


def disk_changed(a, b):
    return store.signature(a) != store.signature(b)


def accept(ident, job):
    """Take new fingerprints of something the person changed on the drive themselves."""
    rec = store.record(ident)
    if not rec.get("adopted"):
        raise Problem("Only things you added from the drive can be accepted as changed.")
    root = need_root(rec["dest"])
    path = store.payload_of(rec, root)
    if not os.path.lexists(path):
        raise Problem("It is missing from the drive.")
    parent, name = os.path.split(path)
    tree = aar.walk(parent, [name])
    m = store.Meter(job, sum(e[1] for e in tree.values()))
    m.stage("Taking fingerprints", 0, 1)
    hashes, top = aar.hash_tree(parent, tree, m.tick), top_of(rec)
    store.save(dict(rec, bytes=m.total, stored=m.total, files=len(hashes), checked=time.time(), bad=""), root, [[top + k[len(name):], e[0], e[1], hashes.get(k) if e[0] == "F" else e[3]] for k, e in tree.items()])
    fingerprint.cache_clear()
    _files.cache_clear()


# ---------- opening a copy ----------

@functools.lru_cache(3)
def _files(ident):
    return store.files_of(ident)


def inside(ident, path):
    """One folder of a stored copy, from the catalog, so it works with the drive unplugged."""
    rec, rows = store.record(ident), {}
    top = path.rstrip("/") + "/" if path else ""
    for f in _files(ident):
        if not f[0].startswith(top) or f[0] == path:
            continue
        name, deeper, _ = f[0][len(top):].partition("/")
        r = rows.setdefault(name, {"name": name, "path": top + name, "folder": bool(deeper) or f[1] == "D", "size": 0, "count": 0})
        if f[1] == "F":
            r["size"] += f[2]
            r["count"] += 1
    return {"id": ident, "name": rec["name"], "path": path, "up": os.path.dirname(path) if path else None, "total": len(rows), "connected": bool(store.dest_info(rec["dest"])), "drive": store.name_of(rec["dest"]),
            "rows": sorted(rows.values(), key=lambda r: (not r["folder"], r["name"].lower()))[:1000]}


def take_out(ident, path, job):
    """Copy one file or folder out of a stored item into Downloads, checked like everything else."""
    rec = store.record(ident)
    root = need_root(rec["dest"])
    payload = store.payload_of(rec, root)
    tree, hashes = expected(rec)
    tree = {k: e for k, e in tree.items() if k == path or k.startswith(path + "/")}
    if not tree:
        raise Problem("That file is not in this copy.")
    size = sum(e[1] for e in tree.values())
    if disk(HOME)["free"] < size + 1024 ** 3:
        raise Problem("Not enough room on your Mac. This needs %s plus a little spare." % human(size))
    tmp = os.path.join(WORK, "restore-" + uuid.uuid4().hex[:12])
    os.makedirs(tmp)
    try:
        job.stage = "Taking it out"
        out = os.path.join(tmp, path)
        if rec["mode"] == "packed":
            aar.unpack(payload, tmp, job.check, path)
        else:
            os.makedirs(os.path.dirname(out), exist_ok=True)
            aar.spawn(["/usr/bin/ditto", payload + path[len(top_of(rec)):], out], job.check)
        if not os.path.lexists(out):
            raise Problem("It could not be taken out. Bring back the whole item instead.")
        m = store.Meter(job, size)
        m.stage("Checking", .5, 1)
        got = aar.walk(tmp, [path])
        hs = aar.hash_tree(tmp, got, m.tick)
        aar.compare(tree, hashes, {k: (e[0], e[1], hs.get(k) if e[0] == "F" else e[3]) for k, e in got.items()})
        os.makedirs(h("Downloads"), exist_ok=True)
        to = unique(h("Downloads/" + os.path.basename(path)))
        shutil.move(out, to)
        return {"path": to, "label": tilde(to)}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ---------- its settings ----------

def configure(ident, b):
    dests = dict(settings.get("dests", {}))
    if ident not in dests:
        raise Problem("That drive is no longer listed.")
    new = dict(dests[ident])
    if "nick" in b:
        new["nick"] = " ".join(str(b["nick"] or "").split())[:40]
    if "spare" in b:
        new["spare"] = max(0, min(100000, int(b["spare"] or 0)))
    if "only" in b:
        kinds = [k for k in ("apps", "models", "projects", "files", "home") if k in (b["only"] or [])]
        if b["only"] is not None and not kinds:
            raise Problem("A drive has to take at least one type.")
        new["only"] = kinds if b["only"] is not None and len(kinds) < 5 else None
    dests[ident] = new
    settings.set(dests=dests)
