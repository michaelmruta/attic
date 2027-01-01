"""Local-only web server and job queue. Prints one JSON line with its address, then serves the app."""
import argparse, collections, csv, hmac, io, json, mimetypes, os, secrets, subprocess, sys, threading, time, uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import aar, easy, history, home, llm, media, remote, scan, sims, store, sync, tidy
from util import CLOUD, disk, du, filesystem, h, HOME, human, Problem, run, settings, TEST, tilde, trail, trash, WORK

WEB = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "web")
TOKEN = secrets.token_urlsafe(24)
HERE = threading.local()  # HERE.device: the paired device a request came from, if not this Mac
scanner = scan.Scanner()


class Job:
    def __init__(self, kind, label, steps, items=(), goes=None, quiet=False):
        self.goes, self.quiet, self.undo = goes, quiet, []  # where the items end up, whether to stay out of the way, what Undo can put back
        self.items = list(items)  # the item each step is about, so its row can show what is happening
        self.id, self.kind, self.label, self.steps = uuid.uuid4().hex[:8], kind, label, steps
        self.stage, self.part, self.index, self.current = "Waiting", 0, 0, ""
        self.state, self.done, self.errors, self.freed, self.result = "waiting", 0, [], 0, None
        self.log = {}  # details of the current step for the history
        self.stop = threading.Event()

    def check(self):
        if self.stop.is_set():
            raise aar.Cancelled()

    def view(self):
        n = max(len(self.steps), 1)
        return {"id": self.id, "kind": self.kind, "label": self.label, "stage": self.stage, "current": self.current, "index": self.index,
                "total": len(self.steps), "items": self.items, "stopping": self.stop.is_set(), "progress": min(1, (self.index + self.part) / n) if self.state != "done" else 1,
                "state": self.state, "done": self.done, "errors": self.errors, "freed": self.freed, "result": self.result,
                "goes": self.goes, "quiet": self.quiet, "undo": self.state == "done" and bool(self.undo)}


class Queue:
    """One job at a time: two big copies at once are slower than one after the other."""

    def __init__(self):
        self.jobs, self.wake = collections.deque(), threading.Condition()
        threading.Thread(target=self.loop, daemon=True).start()

    def add(self, job):
        with self.wake:
            while len(self.jobs) > 30 and self.jobs[0].state == "done":
                self.jobs.popleft()
            self.jobs.append(job)
            self.wake.notify()
        return job.id

    def active(self):
        return [j for j in list(self.jobs) if j.state in ("waiting", "running")]

    def loop(self):
        while True:
            with self.wake:
                while not any(j.state == "waiting" for j in self.jobs):
                    self.wake.wait()
                job = next(j for j in self.jobs if j.state == "waiting")
                job.state = "running"
            awake = subprocess.Popen(["/usr/bin/caffeinate", "-i", "-w", str(os.getpid())])
            for n, (name, work) in enumerate(job.steps):
                job.index, job.part, job.current, job.log, before = n, 0, name, {}, job.freed
                trail.log = moved = []
                try:
                    job.check()
                    job.result = work(job) or job.result
                    job.done += 1
                    history.step(job, name, job.freed - before, moved)
                except aar.Cancelled:
                    job.errors.append({"name": name, "text": "Stopped. The original was not touched."})
                    break
                except Problem as e:
                    job.errors.append({"name": name, "text": str(e)})
                except Exception as e:
                    print("job error", repr(e), file=sys.stderr)
                    job.errors.append({"name": name, "text": "Something went wrong: %s" % e})
            awake.terminate()
            awake.wait()
            job.state, job.stage = "done", ""
            scanner.version += 1


queue = Queue()


def volumes():
    out = []
    for n in sorted(os.listdir("/Volumes")) if os.path.isdir("/Volumes") else []:
        p = os.path.join("/Volumes", n)
        if n.startswith((".", "com.apple")) or os.path.islink(p) or not os.path.ismount(p):
            continue
        try:
            out.append(dict(disk(p), path=p, name=n, fs=filesystem(p)[0]))
        except OSError:
            pass
    return out


def choose(prompt):
    if getattr(HERE, "device", None):
        raise Problem("Pick the folder on this screen.")
    script = 'on run argv\ntell current application to activate\nPOSIX path of (choose folder with prompt (item 1 of argv))\nend run'
    code, out, err = run(["/usr/bin/osascript", "-e", script, prompt], timeout=600)
    if code:
        if "-128" in err:
            return None
        raise Problem("The folder picker could not open.")
    return out.strip().rstrip("/") or "/"


# ---------- requests ----------

def get_state(q):
    model, names = tidy_model()
    return {"dest": store.dest_state(), "volumes": volumes(), "disk": disk(HOME), "jobs": [j.view() for j in active[:200]] if (active := queue.active()) and len(active) > 8 else [j.view() for j in [j for j in list(queue.jobs) if not j.quiet or j.state != "done"][-16:]],
            "device": {"name": d["name"], "look": d["look"]} if (d := getattr(HERE, "device", None)) else None,
            "dests": store.all_dests(), "routes": {("folder:" + tilde(k[7:]) if k.startswith("folder:") else k): v for k, v in settings.get("routes", {}).items()}, "waiting": waiting(),
            "scan": {"running": scanner.running, "step": scanner.step, "finished": scanner.finished, "errors": scanner.errors},
            "version": scanner.version, "ai": {"model": model, "models": names, "choice": settings.get("tidyModel")},
            "tidy": tidy.history(), "ui": ui(), "places": places(),
            "roots": [tilde(r) for r in settings.get("roots", [])], "rebuildable": list(store.REBUILDABLE)}


def waiting():
    return [dict(w, name=store.name_of(w["dest"]), count=len(w["body"]["ids"])) for w in settings.get("waiting", [])]


def get_brief(q):
    """The little the menu bar needs."""
    j = next((j for j in queue.active() if not j.quiet), None)
    ready = [w for w in waiting() if store.dest_info(w["dest"])]
    return {"free": human(disk(HOME)["free"]), "job": j and "%s %d%%" % (j.label, j.view()["progress"] * 100), "ready": sum(w["count"] for w in ready), "drive": ready[0]["name"] if ready else "",
            "stay": settings.get("ui", {}).get("stay", True), "remote": remote.running()}


def places():
    """Folders people usually mean, those that exist here. [name, path]"""
    out = [[n, h(n)] for n in ("Desktop", "Downloads", "Documents", "Pictures", "Movies")] + [["iCloud Drive", CLOUD[1]]]
    try:
        for n in sorted(os.listdir(CLOUD[0])):
            kind, _, account = n.partition("-")
            base = os.path.join(CLOUD[0], n)
            out.append([{"GoogleDrive": "Google Drive"}.get(kind, kind), os.path.join(base, "My Drive") if os.path.isdir(os.path.join(base, "My Drive")) else base])
    except OSError:
        pass
    return [[n, tilde(p)] for n, p in out if os.path.isdir(p)]


UI = {"view": str, "cat": str, "sort": str, "by": str, "groups": dict, "folder": str, "folders": list, "after": str, "compress": str, "skip": bool, "settings": bool,
      "format": str, "newest": bool, "rebuild": list, "packFolder": str, "packFormat": str, "packSkip": bool, "packRemove": bool, "packTo": str, "sortBy": list, "sortNsfw": bool, "sortPrivate": bool, "lookHow": str, "theme": str, "simKeep": list, "histBy": str, "stay": bool, "setup": bool, "goal": int, "place": str}


def ui():
    """Choices the window remembers. Tidy folders that no longer exist are dropped."""
    saved = dict(settings.get("ui", {}))
    real = lambda f: isinstance(f, str) and os.path.isdir(HOME + f[1:] if f.startswith("~/") else f)
    saved["folders"] = [f for f in saved.get("folders", []) if real(f)]
    if not real(saved.get("folder")):
        saved.pop("folder", None)
    return saved


def post_ui(b):
    settings.set(ui=dict(settings.get("ui", {}), **{k: v for k, v in b.items() if k in UI and isinstance(v, UI[k])}))


_ai = [0, (None, [])]


def tidy_model():
    if time.time() - _ai[0] > 20:
        _ai[0], _ai[1] = time.time(), llm.pick()
    return _ai[1]


def get_items(q):
    archived = {}
    for r in store.view():
        archived.setdefault(r["item"], r["created"])
    keep = ("id", "category", "name", "group", "where", "size", "frees", "last", "tags", "why", "important", "suggest", "canTrash",
            "verdict", "detail", "version", "locked", "kind", "maker", "genre")
    return {"version": scanner.version, "archive": store.view(), "pairs": sync.view(),
            "items": [dict({k: i[k] for k in keep if k in i}, to=store.route(i["members"][0], i["category"]), archived=archived.get(i["id"]), extra=len(i["shared"]) if i["category"] == "apps" else 0)
                      for i in list(scanner.items.values())]}


def post_scan(b):
    scanner.start()


def post_dest(b):
    if b.get("use"):
        if b["use"] not in settings.get("dests", {}):
            raise Problem("That target is no longer listed.")
        settings.set(dest=b["use"])
        scanner.version += 1
        return
    if b.get("drop"):
        store.drop_dest(b["drop"])
        scanner.version += 1
        return
    path = b.get("path") or choose("Choose the drive or folder for your archive")
    path = HOME + path[1:] if path and path.startswith("~/") else path
    if path:
        store.set_dest(path)
        scanner.version += 1
    return {"chosen": bool(path)}


def post_wait(b):
    """Start, or forget, archives that were waiting for a drive."""
    w = next((w for w in settings.get("waiting", []) if w["id"] == b["id"]), None)
    if not w:
        raise Problem("Those items are no longer waiting.")
    out = {}
    if b.get("start"):
        known = [i for i in w["body"]["ids"] if i in scanner.items]
        out = post_archive(dict(w["body"], ids=known)) if known else {}
        if out.get("waiting"):
            raise Problem("%s is still not connected." % w["name"])
    settings.set(waiting=[x for x in settings.get("waiting", []) if x["id"] != w["id"]])
    return out


def explain(ident, what):
    """Call from an except block. A pulled cable shows up as all sorts of errors, so name the real cause."""
    if not store.current(ident)[1]:
        raise Problem("%s was disconnected. %s" % (store.dest_state(ident)["name"], what))


def post_route(b):
    """Give a type or a folder its own target."""
    key = b.get("key")
    if b.get("folder"):
        path = b.get("path") or choose("Choose a folder that gets its own target")
        path = HOME + path[1:] if path and path.startswith("~/") else path
        if not path:
            return {}
        key = "folder:" + os.path.realpath(path)
        store.check_folder(path)
    elif key.startswith("folder:~/"):
        key = "folder:" + HOME + key[8:]
    elif not key.startswith("folder:") and key not in ("apps", "models", "projects", "files", "home"):
        raise Problem("Unknown type.")
    store.set_route(key, b.get("dest"))
    scanner.version += 1


def post_archive(b):
    """Archive to one target, or send each item to the one it belongs on."""
    if b.get("dest"):
        return archive_to(b)
    split = collections.OrderedDict()
    for i in [scanner.get(i) for i in b["ids"]]:
        split.setdefault(store.route(i["members"][0], i["category"]), []).append(i["id"])
    out = {"waiting": False}
    for dest, ids in split.items():
        r = archive_to(dict(b, dest=dest, ids=ids))
        out["waiting"] = out["waiting"] or r.get("waiting", False)
        out.setdefault("job", r.get("job"))
    return out


def archive_to(b):
    dest = store.dest_state(b.get("dest"))
    if not dest:
        raise Problem("Choose where archives go first.")
    if not dest["connected"]:
        for i in b["ids"]:
            scanner.get(i)
        keep = [w for w in settings.get("waiting", []) if not (w["dest"] == dest["id"] and w["body"]["ids"] == b["ids"])]
        settings.set(waiting=keep + [{"id": uuid.uuid4().hex[:8], "dest": dest["id"], "name": dest["name"], "when": time.time(), "body": dict(b, dest=dest["id"])}])
        return {"waiting": True}
    items = [scanner.get(i) for i in b["ids"]]
    for i in items:
        free_to_move(i)
    goes = ["external" if b.get("after") == "trash" else "both" if i["category"] in ("apps", "models") else "local" for i in items]
    return {"job": queue.add(Job("archive", "Moving to %s" % dest["name"], [(i["name"], archive_step(i, b, dest)) for i in items], b["ids"], goes))}


def free_to_move(i):
    if i.get("locked"):
        raise Problem("%s is managed by an app and should stay where it is." % i["name"])
    if sync.of_item(i["id"]):
        raise Problem("%s is kept in sync. Use its Local / Both / External switch." % i["name"])


def archive_step(i, b, dest):
    after = "trash" if b.get("after") == "trash" else "keep"
    compress = b.get("compress") if b.get("compress") in ("auto", "always", "never") else "auto"

    def work(job):
        try:
            rec = store.archive(i, job, after, compress, bool(b.get("skipRebuildable")), b.get("includeSettings", True) is not False,
                          b.get("format", "aar"), bool(b.get("newest")), dest["id"])
            job.log = {"did": "archived", "category": i["category"], "bytes": rec["bytes"], "stored": rec["stored"], "drive": dest["name"], "id": rec["id"]}
        except (Problem, OSError, RuntimeError):
            explain(dest["id"], "The original was not touched. Connect the drive and move it again.")
            raise
        finally:
            scanner.reconcile()
    return work


def post_restore(b):
    recs = [store.record(i) for i in b["ids"]]

    def step(r):
        def work(job):
            try:
                store.restore(r["id"], job)
                job.log = {"category": r["category"], "bytes": r["bytes"], "drive": store.dest_state(r["dest"])["name"]}
            except (Problem, OSError, RuntimeError):
                explain(r["dest"], "The copy on it is unchanged. Connect it and try again.")
                raise
            scanner.reconcile()
        return work
    return {"job": queue.add(Job("restore", "Bringing back", [(r["name"], step(r)) for r in recs], [r["item"] for r in recs], ["both" if r["category"] in ("apps", "models") else "local" for r in recs]))}


def post_trash(b):
    items = [scanner.get(i) for i in b["ids"]]
    archived = {r["item"] for r in store.view()}
    for i in items:
        free_to_move(i)
        if not i["canTrash"] and i["id"] not in archived:
            raise Problem("%s has no copy on a drive yet. Move it to a drive instead." % i["name"])
    return {"job": queue.add(Job("trash", "Move to Trash", [(i["name"], trash_step(i)) for i in items]))}


def trash_step(i):
    def work(job):
        job.stage = "Moving to the Trash"
        if store.in_use(i["members"]):
            raise Problem("It is running. Quit it, then try again.")
        try:
            for p in i["members"]:
                trash(p)
            job.freed += i["frees"] or 0
            job.log = {"category": i["category"]}
        finally:
            scanner.reconcile()
    return work


# ---------- cleaning up in one go ----------

def get_easy(q):
    """Everything safe to clear, or what it takes to free a number of bytes."""
    if not cleaner.finished and not cleaner.running and not cleaner.error:
        cleaner.start()
    cleaner.refresh()
    goal = int(q.get("goal", ["0"])[0])
    base = easy.safe(scanner, cleaner)
    out = easy.reach(goal, scanner, cleaner) if goal > 0 else {"items": base, "total": sum(i["size"] for i in base), "short": 0, "away": 0}
    return dict(out, goal=goal, looking=scanner.running or cleaner.running or easy._sims["busy"])


def post_clean(b):
    steps, ids = [], []
    for w in sorted(b["items"], key=lambda w: w.get("do") == "archive"):
        source, ident = easy.check(w, scanner, cleaner)
        if source == "home":
            i = cleaner.get(ident)
            steps.append((i["name"], home_step(i, False, None)))
        elif source == "sim":
            steps.append(("Simulator", lambda job, ident=ident: (sims.remove_device(job, ident), easy.forget_sims()) and None))
        else:
            i = scanner.get(ident)
            free_to_move(i)
            if w.get("do") == "archive":
                dest = store.dest_state(store.route(i["members"][0], i["category"]))
                if not dest or not dest["connected"]:
                    raise Problem("Connect %s first." % dest["name"] if dest else "Choose a drive first.")
                steps.append((i["name"], archive_step(i, dict(ui(), after="trash"), dest)))
            else:
                steps.append((i["name"], trash_step(i)))
        ids.append(ident)
    if not steps:
        raise Problem("Nothing was picked.")
    return {"job": queue.add(Job("clean", "Cleaning up", steps, ids))}


def post_put_back(b):
    """Undo a finished job, or one entry of the history."""
    if b.get("job"):
        j = next((j for j in queue.jobs if j.id == b["job"]), None)
        if not j or not j.undo:
            raise Problem("There is nothing left to undo here.")
        out = history.undo(j.undo)
        j.undo = []
    else:
        out = history.undo([b["entry"]])
    scanner.reconcile()
    cleaner.refresh()
    scanner.version += 1
    return out


# ---------- kept in both places ----------

def sync_log(p, r):
    return {"category": p["category"], "bytes": r["bytes"], "count": r["up"] + r["down"] + r["removed"], "drive": store.name_of(p["dest"])}


def sync_job(p, force=False, back=False, quiet=False):
    def work(job):
        try:
            job.log = sync_log(p, sync.run(p["id"], job, force, back))
        finally:
            scanner.reconcile()
    return queue.add(Job("sync", "Syncing", [(p["name"], work)], [p["item"]], ["both"], quiet))


def post_sync(b):
    return {"job": sync_job(sync.get(b["id"]), bool(b.get("force")), bool(b.get("back")))}


def post_place(b):
    """Flip an item to both, or away from it."""
    ident, to, p = b["id"], b["to"], sync.of_item(b["id"])
    if any(ident in j.items for j in queue.active()):
        raise Problem("It is already being moved.")
    if to == "both" and not p:
        copy = next((r for r in store.records() if r["item"] == ident), None)
        i = scanner.items.get(ident) or scanner.away.get(ident) or copy and scan.item(copy["category"], store.remap(copy["members"][0], copy), group=copy.get("group", ""))
        if not i:
            raise Problem("That item is no longer in the list. Scan again.")
        if i.get("locked"):
            raise Problem("%s is managed by an app and should stay where it is." % i["name"])
        here = os.path.lexists(i["members"][0])
        dest = store.route(i["members"][0], i["category"]) if here else copy["dest"]
        if not dest:
            raise Problem("Choose a drive first.")
        if not store.dest_info(dest):
            raise Problem("Connect %s first." % store.name_of(dest))

        def work(job):
            try:
                if not os.path.lexists(i["members"][0]):
                    store.restore(copy["id"], job)
                new = sync.add(dict(i, id=ident), dest, bool(b.get("skip")))
                job.log = sync_log(new, sync.run(new["id"], job))
            finally:
                scanner.reconcile()
        return {"job": queue.add(Job("sync", "Setting up sync", [(i["name"], work)], [ident], ["both"]))}
    if not p or to not in ("local", "external"):
        raise Problem("Nothing to change here.")
    on, here = bool(store.dest_info(p["dest"])), os.path.lexists(p["src"])
    if to == "external" and not (on and here):
        raise Problem("Connect %s first." % store.name_of(p["dest"]) if not on else "It is missing on your Mac. Copy it back first.")
    if to == "local" and not on:
        if not here:
            raise Problem("Its only copy is on %s. Connect it first." % store.name_of(p["dest"]))
        sync.drop(p["id"])
        scanner.version += 1
        return {"left": True}
    item = scanner.items.get(ident)
    if to == "external" and not item:
        raise Problem("That item is no longer in the list. Scan again.")

    def work(job):
        try:
            sync.run(p["id"], job, back=not here)  # what was edited on the drive comes along
            if to == "external":
                rec = store.archive(item, job, "trash", ui().get("compress", "auto"), p["skip"], True, ui().get("format", "aar"), False, p["dest"])
                job.log = {"did": "archived", "category": item["category"], "bytes": rec["bytes"], "stored": rec["stored"], "drive": store.name_of(p["dest"]), "id": rec["id"]}
            if to == "external" or not b.get("keepCopy"):
                sync.remove_copy(p)
            sync.drop(p["id"])
        finally:
            scanner.reconcile()
    return {"job": queue.add(Job("sync", "Moving", [(p["name"], work)], [ident], [to]))}


def watch_pairs(every=float(os.environ.get("ATTIC_SYNC_EVERY", 60))):
    """Syncs on its own when something changed and the drive is there. Large folders are checked less often."""
    later = {}
    while True:
        time.sleep(min(every, 5))
        for p in sync.pairs():
            on = bool(store.dest_info(p["dest"]))
            if not on:
                later.pop(p["id"], None)  # look right away when it is back
                continue
            if time.time() < later.get(p["id"], 0) or p["state"] in ("ask", "new") or queue.active():
                continue
            began = time.time()
            try:
                if sync.due(p):
                    sync_job(p, quiet=True)
            except Exception as e:
                print("sync check", repr(e), file=sys.stderr)
            later[p["id"]] = time.time() + max(every, 30 * (time.time() - began), 900 if p["state"] == "partly" else 0)


# ---------- other devices ----------

def post_remote(b):
    do = b.get("do")
    if do == "on":
        remote.start(RemoteHandler)
    elif do == "off":
        remote.stop()
    elif do == "code":
        if not remote.running():
            raise Problem("Turn on access first.")
        remote.new_code(bool(b.get("look")))
    elif do == "remove":
        remote.remove(b["id"])
    elif do == "look":
        remote.change(b["id"], look=bool(b.get("look")))
    return remote.view()


def get_qr(q):
    now = remote.current_code()
    if not now or not remote.running():
        raise Problem("There is no code waiting.")
    code, out, _ = run([media.locate("attic-vision"), "qr", "%s/pair#%s" % (remote.view()["address"], now["code"])])
    if code:
        raise Problem("The QR code could not be drawn. Type the address and code instead.")
    return {"rows": out.split()}


def get_browse(q):
    """Folders for the picker shown on other devices, which cannot open the Mac's own."""
    path = q.get("path", [""])[0]
    if not path:
        return {"path": "", "up": None, "folders": [["Home folder", "~"]] + places() + [[v["name"], v["path"]] for v in volumes() if v["path"] != "/Volumes/Macintosh HD"]}
    real = os.path.realpath(HOME + path[1:] if path == "~" or path.startswith("~/") else path)
    if not (real == HOME or real.startswith((HOME + "/", "/Volumes/"))):
        raise Problem("Choose a folder in your home folder or on a drive.")
    try:
        names = sorted((e.name for e in os.scandir(real) if e.is_dir() and not e.name.startswith(".")), key=str.lower)
    except OSError:
        raise Problem("macOS does not let Attic look in there.")
    up = os.path.dirname(real)
    return {"path": tilde(real), "up": "" if real == HOME or up == "/Volumes" else tilde(up), "folders": [[n, tilde(os.path.join(real, n))] for n in names]}


def post_forget(b):
    recs = [store.record(i) for i in b["ids"]]
    return {"job": queue.add(Job("forget", "Remove from archive", [(r["name"], lambda job, r=r: store.forget(r["id"])) for r in recs]))}


def post_look(b):
    """What packing a folder would involve."""
    path = folder_of(b) or choose("Choose a folder to pack")
    if not path:
        return {"path": None}
    path = store.check_folder(path, False, True)
    found = {}
    for p in store.rebuildable_in([path])[1]:
        f = found.setdefault(os.path.basename(p), {"name": os.path.basename(p), "count": 0, "size": 0})
        f["count"] += 1
        f["size"] += du(p) or 0
    return {"path": tilde(path), "size": du(path), "found": sorted(found.values(), key=lambda f: -f["size"])}


def folder_of(b):
    """The folder a request is about, by path or by the item it belongs to."""
    return scanner.get(b["id"])["members"][0] if b.get("id") else b.get("path")


def post_pack(b):
    path, remove, skip = store.check_folder(folder_of(b), bool(b.get("remove")), True), bool(b.get("remove")), bool(b.get("skip"))
    name = os.path.basename(path)
    if b.get("to") == "attic":
        to = store.route(path, "projects")
        i = next((i for i in list(scanner.items.values()) if i["members"][0] == path and i["category"] in ("projects", "files")), None) \
            or scan.item("projects", path, group=tilde(os.path.dirname(path)), shelf=["Projects", os.path.basename(os.path.dirname(path))])

        def work(job):
            try:
                rec = store.archive(i, job, "trash" if remove else "keep", "always", skip, True, b.get("format", "zip"), bool(b.get("newest")), to)
                job.log = {"category": i["category"], "bytes": rec["bytes"], "stored": rec["stored"], "drive": store.dest_state(to)["name"], "id": rec["id"]}
            finally:
                scanner.reconcile()
        return {"job": queue.add(Job("archive", "Archive", [(name, work)]))}

    def work(job):
        try:
            out = store.pack_folder(path, job, b.get("format", "zip"), skip, remove)
            job.log = {"category": "projects", "bytes": out["before"], "stored": out["after"]}
            return out
        finally:
            scanner.reconcile()
    return {"job": queue.add(Job("pack", "Pack", [(name, work)]))}


def post_clear(b):
    path = store.check_folder(b["path"])

    def work(job):
        try:
            store.clear_rebuildable(path, job)
        finally:
            scanner.reconcile()
    return {"job": queue.add(Job("clear", "Remove rebuildable folders", [(os.path.basename(path), work)]))}


def post_roots(b):
    roots = list(settings.get("roots", []))
    if b.get("remove"):
        roots = [r for r in roots if tilde(r) != b["remove"]]
    else:
        path = b.get("path") or choose("Choose a folder that holds projects")
        if not path:
            return
        path = store.check_folder(path)
        if path not in roots:
            roots.append(path)
    settings.set(roots=roots)


def post_cancel(b):
    for j in queue.active():
        if j.id == b.get("id"):
            j.stop.set()


def post_plan(b):
    folder = b.get("folder") or choose("Choose a folder to tidy")
    if not folder:
        return {"job": None}
    if folder.startswith("~/"):
        folder = HOME + folder[1:]
    tidy.allowed(folder)
    return {"job": queue.add(Job("plan", "Sorting", [(tilde(folder), lambda job: tidy.plan(folder, job))]))}


def post_apply(b):
    r = tidy.apply(b["folder"], b["moves"])
    if r["moved"]:
        history.add("organised", b["folder"], count=r["moved"], category="files")
    scanner.version += 1
    return r


def post_undo(b):
    return tidy.undo(b["id"])


def post_model(b):
    settings.set(tidyModel=b.get("model") or None)
    _ai[0] = 0


def post_reveal(b):
    if b.get("archive"):
        r = store.record(b["archive"])
        root = store.dest_info(r["dest"])
        if not root:
            raise Problem("Connect the drive first.")
        path = os.path.join(root, r["payload"])
    elif b.get("dest"):
        path = store.current()[1]
        if not path:
            raise Problem("Connect the drive first.")
    elif b.get("job"):
        path = next((j.result["path"] for j in queue.jobs if j.id == b["job"] and j.result), None)
        if not path:
            raise Problem("That file is no longer listed.")
    elif b.get("trash"):
        run(["/usr/bin/open", os.path.join(HOME, ".Trash")])
        return
    else:
        path = scanner.get(b["id"])["members"][0]
    run(["/usr/bin/open", "-R", path])


# ---------- photos ----------

def photos():
    lib = media.library()
    if not lib:
        raise Problem("Choose a photo folder first.")
    return lib


def photo_state(q):
    lib = media.library()
    model, names = tidy_model()
    return dict(lib.state(llm.online(model)) if lib else {"root": None}, ai=model, jobs=[j.view() for j in queue.jobs if j.kind in ("sort", "unsort", "dupes")][-3:])


def post_photos(b):
    path = b.get("path") or choose("Choose the folder or drive with your photos")
    if path:
        media.choose(HOME + path[1:] if path.startswith("~/") else path)
    return {"chosen": bool(path)}


def post_pass(b):
    lib, what = photos(), b.get("what")
    if not os.path.isdir(lib.root):
        raise Problem("%s is not connected." % tilde(lib.root))
    if what == "read":
        lib.run("read")
    elif what == "look":
        lib.run("look", b.get("ids") or None, {"some": 8, "more": 30, "all": 0}.get(b.get("how"), 8))
    elif what == "ask":
        model = tidy_model()[0]
        if not model:
            raise Problem("Start Ollama, or choose Claude in Settings.")
        lib.run("ask", model, b.get("ids") or None)
    elif what == "duplicates":
        lib.run("find_duplicates")
    else:
        raise Problem("Unknown step.")


def idle():
    lib = photos()
    if lib.busy or any(j.kind in ("sort", "unsort", "dupes") for j in queue.active()):
        raise Problem("Wait for the current step to finish, or pause it first.")
    return lib


def post_sort_plan(b):
    lib = photos()
    plan = lib.plan(b.get("levels", []), bool(b.get("nsfw", True)), bool(b.get("private", True)), set(b["ids"]) if b.get("ids") else None)
    lib.pending = (uuid.uuid4().hex[:8], lib.version, plan)
    return dict(plan, id=lib.pending[0], moves=plan["moves"][:1500], total=len(plan["moves"]))


def post_sort(b):
    lib = idle()
    ident, version, plan = getattr(lib, "pending", (None, 0, None))
    if ident != b["id"] or version != lib.version:
        raise Problem("Something changed since this preview. Preview it again.")
    return {"job": queue.add(Job("sort", "Sorting photos", [(tilde(lib.root), lambda job: lib.apply(job, plan))]))}


def post_unsort(b):
    lib = idle()
    return {"job": queue.add(Job("unsort", "Putting photos back", [(tilde(lib.root), lambda job: lib.undo(job, b["id"]))]))}


def post_drop(b):
    lib = idle()
    return {"job": queue.add(Job("dupes", "Removing duplicates", [(tilde(lib.root), lambda job: lib.drop_duplicates(job, set(b.get("copies", [])), bool(b.get("loose"))))]))}


cleaner = home.Home()


def post_home(b):
    """Move hidden folders and leftovers to the Trash, or archive them."""
    chosen = [cleaner.get(i) for i in b["ids"]]
    inside = {k for i in chosen for k in i.get("holds") or []}
    chosen = [i for i in chosen if i["id"] not in inside]  # already part of a bigger folder that was picked
    dest = store.dest_state(b.get("dest") or store.route(None, "home"))
    if b.get("do") == "archive" and not (dest and dest["connected"]):
        raise Problem("Connect %s first." % dest["name"] if dest else "Choose where archives go first, in Settings.")

    for i in chosen:
        if any((p["src"] + "/").startswith(i["members"][0] + "/") for p in sync.pairs()):
            raise Problem("%s holds something that is kept in sync. Switch that to Local first." % i["name"])
    kind = "archive" if b.get("do") == "archive" else "home"
    return {"job": queue.add(Job(kind, "Moving to %s" % dest["name"] if kind == "archive" else "Move to Trash", [(i["name"], home_step(i, kind == "archive", dest)) for i in chosen], [i["id"] for i in chosen]))}


def home_step(i, archive, dest):
    def work(job):
        if not archive:
            cleaner.trash(i, job)
            job.log = {"category": "home"}
            return
        cleaner.check(i)
        try:
            rec = store.archive(dict(i, category="files"), job, "trash", "always", False, False, "aar", False, dest["id"])
            job.log = {"category": "home", "bytes": rec["bytes"], "stored": rec["stored"], "drive": dest["name"], "id": rec["id"]}
        except (Problem, OSError, RuntimeError):
            explain(dest["id"], "The original was not touched. Connect the drive and try again.")
            raise
        finally:
            cleaner.refresh()
            scanner.version += 1
    return work


def post_sims(b):
    """Remove simulators and systems. Nothing on the keep list, and no system a kept simulator needs, can go."""
    now, keep = sims.listing(), set(b.get("keep", []))
    devices, systems = {d["id"]: d for d in now["devices"]}, {s["id"]: s for s in now["systems"]}
    needed = {devices[k]["runtime"] for k in keep if k in devices}
    steps = []
    for i in b["ids"]:
        if i in keep or i not in devices and i not in systems:
            raise Problem("The list of simulators changed. Look at it again first.")
        if i in devices:
            steps.append(("%s, %s" % (devices[i]["name"], devices[i]["os"]), lambda job, i=i: sims.remove_device(job, i)))
    for i in b["ids"]:
        if i in systems:
            if systems[i]["runtime"] in needed:
                raise Problem("%s is needed by a simulator you are keeping." % systems[i]["os"])
            steps.append((systems[i]["os"], lambda job, i=i: sims.remove_system(job, i)))
    return {"job": queue.add(Job("sims", "Removing simulators", steps))}


def get_checklist(q):
    rows, kept = scanner.checklist(store.view()), {p["item"]: p for p in sync.view()}
    for r in rows:
        p = kept.get(r["id"])
        if p and r["status"] in ("mac", "both", "gone"):
            r.update(status="both" if p["onMac"] else "archived", drive=p["drive"], archived=p["last"])
    return {"rows": rows}


def get_files(q):
    return {"files": [[f[0], f[2]] for f in store.files_of(q["id"][0]) if f[1] == "F"][:3000]}


PHOTO_GET = {"/api/photos": photo_state, "/api/photos/sets": lambda q: {"version": photos().version, "sets": [photos().sets[i] for i in photos().order], "people": photos().people()},
             "/api/photos/files": lambda q: {"files": photos().files(q["id"][0], int(q.get("from", ["0"])[0]))}, "/api/photos/dupes": lambda q: {"dupes": photos().view_duplicates()}}
PHOTO_GET["/api/sims"] = lambda q: sims.listing()
PHOTO_GET["/api/home"] = lambda q: cleaner.view()
PHOTO_GET["/api/history"] = lambda q: history.view()
PHOTO_POST = {"/api/home/scan": lambda b: cleaner.start(), "/api/home/clean": post_home, "/api/home/reveal": lambda b: run(["/usr/bin/open", "-R", cleaner.items[b["id"]]["members"][0]]) and None, "/api/sims/remove": post_sims, "/api/photos/choose": post_photos, "/api/photos/run": post_pass, "/api/photos/stop": lambda b: photos().stop.set(),
              "/api/photos/edit": lambda b: photos().edit(b["ids"], b["change"]), "/api/photos/person": lambda b: photos().name_person(int(b["id"]), b.get("name") or "", bool(b.get("hide"))),
              "/api/photos/plan": post_sort_plan, "/api/photos/sort": post_sort, "/api/photos/undo": post_unsort, "/api/photos/drop": post_drop, "/api/wait": post_wait, "/api/route": post_route,
              "/api/photos/reveal": lambda b: run(["/usr/bin/open", "-R", photos().path(photos().sets[b["id"]]["dir"], "")]) and None}
GET = {"/api/state": get_state, "/api/items": get_items, "/api/checklist": get_checklist, "/api/files": get_files,
       "/api/search": lambda q: {"hits": store.search(q["q"][0]) if len(q.get("q", [""])[0]) > 1 else []}}
POST = {"/api/scan": post_scan, "/api/dest": post_dest, "/api/archive": post_archive, "/api/restore": post_restore, "/api/trash": post_trash,
        "/api/forget": post_forget, "/api/cancel": post_cancel, "/api/tidy/plan": post_plan, "/api/tidy/apply": post_apply,
        "/api/tidy/undo": post_undo, "/api/model": post_model, "/api/ui": post_ui, "/api/look": post_look, "/api/pack": post_pack, "/api/clear": post_clear, "/api/roots": post_roots, "/api/reveal": post_reveal}


GET.update({"/api/brief": get_brief, "/api/easy": get_easy, "/api/browse": get_browse, "/api/remote": lambda q: remote.view(), "/api/qr": get_qr})
POST.update({"/api/clean": post_clean, "/api/putback": post_put_back, "/api/place": post_place, "/api/sync": post_sync, "/api/remote": post_remote})
MAC_ONLY = {"/api/remote", "/api/qr", "/api/reveal", "/api/home/reveal", "/api/photos/reveal", "/api/access"}
POST["/api/access"] = lambda b: run(["/usr/bin/open", "x-apple.systempreferences:com.apple.preference.security?Privacy_AllFiles"]) and None
GET.update(PHOTO_GET)
POST.update(PHOTO_POST)


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    device = None

    def log_message(self, *a):
        pass

    def send(self, code, body, kind="application/json", extra=(), cache="no-store"):
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'")
        for k, v in extra:
            self.send_header(k, v)
        try:
            self.end_headers()
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True  # the window closed or moved on

    def reply(self, fn, arg):
        HERE.device = self.device
        try:
            code, data = 200, fn(arg) or {}
        except Problem as e:
            code, data = 400, {"error": str(e)}
        except (KeyError, TypeError, ValueError) as e:
            code, data = 400, {"error": "Attic did not understand that request (%s)." % e}
        except Exception as e:
            print("request error", repr(e), file=sys.stderr)
            code, data = 500, {"error": "Something went wrong: %s" % e}
        self.send(code, json.dumps(data, ensure_ascii=False).encode("utf-8", "surrogateescape"))

    def trusted(self):
        """Only this app's own window may talk to the engine: right host, right secret, same origin."""
        host = "127.0.0.1:%d" % self.server.server_port
        cookie = dict(p.strip().split("=", 1) for p in self.headers.get("Cookie", "").split(";") if "=" in p)
        origin = self.headers.get("Origin")
        return (self.headers.get("Host") == host and hmac.compare_digest(cookie.get("attic", "").encode(), TOKEN.encode())
                and origin in (None, "http://" + host))

    def do_GET(self):
        u = urlparse(self.path)
        q = parse_qs(u.query)
        if u.path == "/" and hmac.compare_digest(q.get("t", [""])[0].encode(), TOKEN.encode()) \
                and self.headers.get("Host") == "127.0.0.1:%d" % self.server.server_port:
            return self.send(302, b"", extra=[("Location", "/"), ("Set-Cookie", "attic=%s; HttpOnly; SameSite=Strict; Path=/" % TOKEN)])
        if not self.trusted():
            return self.send(403, b"Open Attic from the app.", "text/plain")
        if u.path in GET:
            return self.reply(GET[u.path], q)
        if u.path in ("/photo", "/face"):
            try:
                lib, f = photos(), int(q["f"][0])
                pic = lib.face(f) if u.path == "/face" else lib.thumb(f, min(1600, int(q.get("s", ["240"])[0])))
            except (Problem, KeyError, ValueError):
                pic = None
            return self.send(200, pic, "image/jpeg", cache="private, max-age=86400") if pic else self.send(404, b"", "text/plain")
        if u.path == "/checklist.csv":
            buf = io.StringIO()
            w = csv.writer(buf)
            w.writerow(["Item", "Category", "Original location", "Size", "Status", "Archived on", "Drive"])
            words = {"both": "On Mac and archived", "archived": "Archived", "mac": "On Mac", "gone": "Gone, never archived"}
            for r in scanner.checklist(store.view()):
                w.writerow([r["name"], r["category"], r["where"], human(r["size"] or 0), words[r["status"]],
                            time.strftime("%Y-%m-%d", time.localtime(r["archived"])) if r["archived"] else "", r["drive"]])
            return self.send(200, buf.getvalue().encode("utf-8-sig", "replace"), "text/csv", [("Content-Disposition", "attachment; filename=attic-checklist.csv")])
        name = "index.html" if u.path == "/" else os.path.basename(u.path)
        try:
            with open(os.path.join(WEB, name), "rb") as f:
                page = f.read()
                if name == "index.html":  # the right colours from the first frame
                    page = page.replace(b"<html ", b'<html %sdata-theme="%s" ' % (b"data-remote " if self.device else b"", settings.get("ui", {}).get("theme", "system").encode()), 1)
                self.send(200, page, mimetypes.guess_type(name)[0] or "application/octet-stream")
        except OSError:
            self.send(404, b"Not found", "text/plain")

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(n) if n < 20_000_000 else b""
        if not self.trusted() or self.headers.get("Content-Type") != "application/json":
            return self.send(403, b"{}")
        fn = POST.get(urlparse(self.path).path)
        if not fn:
            return self.send(404, b"{}")
        try:
            data = json.loads(body or b"{}")
        except ValueError:
            return self.send(400, b'{"error":"Bad request"}')
        self.reply(fn, data)


class RemoteHandler(Handler):
    """The same app for paired devices, over HTTPS. Everything except the pairing page needs a known device."""
    timeout = 30
    OPEN = {"/pair": "pair.html", "/pair.js": "pair.js", "/style.css": "style.css"}

    def hosts(self):
        port = self.server.server_port
        return {"%s:%d" % (remote.host().lower(), port), "%s:%d" % (self.connection.getsockname()[0], port)}

    def same_origin(self):
        host = (self.headers.get("Host") or "").lower()
        return host in self.hosts() and (self.headers.get("Origin") or "https://" + host).lower() == "https://" + host

    def trusted(self):
        cookie = dict(p.strip().split("=", 1) for p in self.headers.get("Cookie", "").split(";") if "=" in p)
        self.device = remote.device(cookie.get("attic_device")) if self.same_origin() else None
        return bool(self.device)

    def do_GET(self):
        path = urlparse(self.path).path
        if path in self.OPEN and self.same_origin():
            with open(os.path.join(WEB, self.OPEN[path]), "rb") as f:
                return self.send(200, f.read(), mimetypes.guess_type(self.OPEN[path])[0])
        if not self.trusted():
            return self.send(302, b"", extra=[("Location", "/pair")]) if path == "/" and self.same_origin() else self.send(403, b"This device is not paired.", "text/plain")
        if path in MAC_ONLY:
            return self.send(403, b'{"error":"This only works on the Mac itself."}')
        super().do_GET()

    def do_POST(self):
        path = urlparse(self.path).path
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            n = 1 << 40
        if path == "/api/pair" and self.same_origin() and self.headers.get("Content-Type") == "application/json" and n < 2000:
            try:
                b = json.loads(self.rfile.read(n))
                key = remote.pair(b.get("code", ""), b.get("name", ""))
            except Problem as e:
                return self.send(400, json.dumps({"error": str(e)}).encode())
            except (ValueError, AttributeError):
                return self.send(400, b'{"error":"Bad request"}')
            return self.send(200, b"{}", extra=[("Set-Cookie", "attic_device=%s; Secure; HttpOnly; SameSite=Strict; Path=/; Max-Age=31536000" % key)])
        if not self.trusted() or path in MAC_ONLY or self.device["look"]:
            self.close_connection = True  # the body was not read
            text = "This only works on the Mac itself." if path in MAC_ONLY else "This device may look but not change anything. You can allow it in Attic's settings on your Mac."
            return self.send(403, json.dumps({"error": text}).encode())
        super().do_POST()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=0)
    ap.add_argument("--with-parent", action="store_true", help="quit when the app that started the engine quits")
    a = ap.parse_args()
    # Snapshots left by a crash are only clones; the originals are elsewhere.
    for n in os.listdir(WORK):
        if n.startswith(("pack-", "restore-")):
            run(["/bin/rm", "-rf", os.path.join(WORK, n)], 600)
    srv = ThreadingHTTPServer(("127.0.0.1", a.port), Handler)
    srv.daemon_threads = True
    print(json.dumps({"url": "http://127.0.0.1:%d/?t=%s" % (srv.server_port, TOKEN)}), flush=True)
    if a.with_parent:
        def watch():
            sys.stdin.read()
            for j in queue.active():
                j.stop.set()
            end = time.time() + 10
            while queue.active() and time.time() < end:
                time.sleep(.1)
            os._exit(0)
        threading.Thread(target=watch, daemon=True).start()
    if scanner.finished:
        threading.Thread(target=scanner.fill_makers, daemon=True).start()
        scanner.reconcile()  # quick check of the saved list; a full scan only runs when asked for
    else:
        scanner.start()
    threading.Thread(target=watch_pairs, daemon=True).start()
    if remote.conf()["on"]:
        try:
            remote.start(RemoteHandler)
        except Problem as e:
            print("remote", e, file=sys.stderr)
    srv.serve_forever()


if __name__ == "__main__":
    main()
