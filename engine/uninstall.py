"""Uninstalling an app: the app itself, and the settings, caches and data it leaves in the Library. All of it goes to the Trash."""
import os, plistlib
from concurrent.futures import ThreadPoolExecutor
import scan, store
from util import APPS_DIR, TEST, Problem, du, h, tilde, trash

# What each place holds, in words. "{}" stands for the app's id, such as com.maker.app.
BY_ID = (("Application Support/{}", "Data"), ("Containers/{}", "Data"), ("Preferences/{}.plist", "Settings"), ("Caches/{}", "Cache"), ("HTTPStorages/{}", "Cache"),
         ("HTTPStorages/{}.binarycookies", "Cache"), ("Cookies/{}.binarycookies", "Cache"), ("WebKit/{}", "Cache"), ("Saved Application State/{}.savedState", "Cache"),
         ("Application Scripts/{}", "Settings"), ("Logs/{}", "Logs"), ("LaunchAgents/{}.plist", "Starts at login"))
BY_NAME = (("Application Support/{}", "Data"), ("Caches/{}", "Cache"), ("Logs/{}", "Logs"))
# Places where a helper of the app has a longer id, such as com.maker.app.helper.
HELPERS = (("Containers", "Data"), ("Preferences", "Settings"), ("Preferences/ByHost", "Settings"), ("Caches", "Cache"), ("HTTPStorages", "Cache"), ("Application Scripts", "Settings"), ("LaunchAgents", "Starts at login"))
SYSTEM = ("/Library/LaunchDaemons", "/Library/LaunchAgents", "/Library/PrivilegedHelperTools")


def bid_of(app):
    try:
        with open(os.path.join(app, "Contents/Info.plist"), "rb") as f:
            b = plistlib.load(f).get("CFBundleIdentifier")
        # An id is a name with dots. Anything else could point at a folder that is not the app's own.
        return b if isinstance(b, str) and b.count(".") > 0 and "/" not in b and not b.startswith(".") and ".." not in b else ""
    except Exception:
        return ""


def apps_in(path):
    return [path] if path.endswith(".app") else [e.path for e in scan.ls(path) if e.name.endswith(".app")]


def others(paths):
    """Names and ids of every installed app that stays."""
    names, ids = set(), set()
    for root in {APPS_DIR, h("Applications"), os.path.join(APPS_DIR, "Utilities")}:
        for e in scan.ls(root):
            if e.path not in paths:
                for a in apps_in(e.path) if e.name.endswith(".app") or e.is_dir() else []:
                    names.add(os.path.basename(a)[:-4].lower())
                    ids.add(bid_of(a).lower())
    return names, ids - {""}


def listed(folder):
    try:
        return os.listdir(folder)
    except OSError:
        return []


def leftovers(i, going=()):
    """What an app left in the Library, except what another installed app uses too."""
    apps = [a for m in i["members"] for a in apps_in(m)]
    names, ids = others(set(going) | set(i["members"]))
    found = {}

    def add(rel, kind):
        p = h("Library/" + rel)
        if os.path.lexists(p) and not os.path.islink(p) and not store.holds_archive(p):
            found.setdefault(p, kind)
    for a in apps:
        name, bid = os.path.basename(a)[:-4], bid_of(a)
        if name.lower() not in names | {"attic"}:
            for rel, kind in BY_NAME:
                add(rel.format(name), kind)
        if not bid or bid.lower() in ids:
            continue  # another copy of the same app stays, and needs these
        low = bid.lower()
        for rel, kind in BY_ID:
            add(rel.format(bid), kind)
        longer = [x for x in ids if x.startswith(low + ".")]
        for folder, kind in HELPERS:
            for n in listed(h("Library/" + folder)):
                if n.lower().startswith(low + ".") and not any(n.lower() == x or n.lower().startswith(x + ".") for x in longer):
                    add(folder + "/" + n, kind)
        for n in listed(h("Library/Group Containers")):
            if n.lower().partition(".")[2] == low:  # group.com.maker.app, or TEAMID.com.maker.app
                add("Group Containers/" + n, "Data")
    return found


def has_documents(path):
    """Sandboxed apps may keep the person's own documents inside their container."""
    return any(not n.startswith(".") for n in listed(os.path.join(path, "Data/Documents")) if not os.path.islink(os.path.join(path, "Data/Documents")))


def look(items):
    going = [m for i in items for m in i["members"]]
    out = []
    for i in items:
        found = leftovers(i, going)
        with ThreadPoolExecutor(6) as pool:
            sizes = list(pool.map(du, found))
        files = [{"path": p, "where": tilde(p), "kind": k, "size": s or 0, "documents": has_documents(p)} for (p, k), s in zip(found.items(), sizes)]
        ids = [b.lower() for b in map(bid_of, (a for m in i["members"] for a in apps_in(m))) if b]
        system = [] if TEST else [os.path.join(d, n) for d in SYSTEM for n in listed(d) if any(n.lower() == b or n.lower().startswith(b + ".") for b in ids)]
        own = next((e.name for m in i["members"] if not m.endswith(".app") for e in scan.ls(m) if "uninstall" in e.name.lower()), None)
        out.append({"id": i["id"], "name": i["name"], "size": i["size"] or 0, "files": sorted(files, key=lambda f: -f["size"]), "system": system, "own": own, "running": store.in_use(i["members"])})
    return out


def remove(i, wanted, job, going):
    """The app first. When macOS refuses that, nothing else has been touched."""
    if store.in_use(i["members"]):
        raise Problem("It is running. Quit it, then try again.")
    found = leftovers(i, going)  # looked up again, so only an app's own files can ever be named here
    todo = [p for p in found if p in set(wanted)]
    sizes = {p: du(p) or 0 for p in todo}
    for p in i["members"]:
        trash(p)
    job.freed += i["frees"] or i["size"] or 0
    left = []
    for p in todo:
        try:
            trash(p)
            job.freed += sizes[p]
        except Problem:
            left.append(tilde(p))
    job.log = {"category": "apps", "label": "%s, uninstalled" % i["name"], "count": len(todo) - len(left)}
    if left:
        job.errors.append({"name": i["name"], "text": "The app is in the Trash, but macOS kept %s." % ", ".join(left[:4])})
