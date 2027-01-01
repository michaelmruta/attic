"""One list of everything that is safe to clear, and a plan for freeing a given amount of space."""
import os, threading, time
import sims, store, sync
from util import DAY, HOME, Problem, disk

OLD = 180 * DAY
_sims = {"when": 0, "busy": False, "list": None}


def simulators():
    """The simulator list, asked for in the background because Xcode can take a minute."""
    if time.time() - _sims["when"] > 600 and not _sims["busy"]:
        _sims["busy"] = True

        def ask():
            try:
                _sims["list"] = sims.listing()
            except Exception:
                _sims["list"] = _sims["list"] or {"devices": [], "systems": []}
            _sims.update(when=time.time(), busy=False)
        threading.Thread(target=ask, daemon=True).start()
    return _sims["list"]


def forget_sims():
    _sims["when"] = 0


def under(path, tops):
    return any(path == t or path.startswith(t + "/") for t in tops)


def safe(scanner, cleaner):
    """Only things that come back by themselves, are empty, or can no longer be used."""
    out, tops = [], []
    hidden = sorted((i for i in list(cleaner.items.values()) if i.get("suggest") and not i.get("locked") and "Running" not in i["tags"]), key=lambda i: len(i["members"][0]))
    for i in hidden:
        if under(i["members"][0], tops):
            continue
        tops += i["members"]
        out.append(dict(key="home:" + i["id"], name=i["name"], why=i["why"], where=i["where"], size=i["size"] or 0, kind="Caches and leftovers", last=i.get("last")))
    synced = [p["src"] for p in sync.pairs() if not p["skip"]]
    for i in sorted(list(scanner.items.values()), key=lambda i: len(i["members"][0])):
        p = i["members"][0]
        if i["category"] != "rebuildable" or not i.get("suggest") or i.get("locked") or under(p, tops) or under(p, synced):
            continue
        tops.append(p)
        # A cache listed here may contain one already listed from the home folder.
        size = (i["size"] or 0) - sum(o["size"] for o in out if o["key"].startswith("home:") and under(cleaner.items[o["key"][5:]]["members"][0], [p]))
        if size > 0:
            out.append(dict(key="mac:" + i["id"], name=i["name"], why=i["why"], where=i["where"], size=size, kind="Rebuildable folders", last=i.get("last")))
    for d in (simulators() or {}).get("devices", []):
        if not d["usable"] and not d["running"] and not d["renamed"]:
            out.append(dict(key="sim:" + d["id"], name=d["name"], why="Its iOS version is gone, so it cannot start.", where=d["os"], size=d["size"], kind="Simulators that cannot start", last=d["last"]))
    return [dict(i, do="trash", tier="safe") for i in sorted(out, key=lambda i: -i["size"])]


def wider(scanner, chosen):
    """What to turn to when the safe list is not enough: models that can go, then old things that fit on a drive."""
    gone = {i["key"]: i for i in chosen}
    inside = [(scanner.items[k[4:]]["members"][0], i["size"]) for k, i in gone.items() if k.startswith("mac:") and k[4:] in scanner.items]
    synced, archived, room, out, away = {p["item"] for p in sync.pairs()}, {r["item"] for r in store.records()}, {}, [], 0
    for i in list(scanner.items.values()):
        p, size = i["members"][0], i.get("frees") or 0
        if i.get("locked") or i["id"] in synced or "Running" in i["tags"] or size < 50 << 20:
            continue
        row = dict(key="mac:" + i["id"], name=i["name"], where=i["where"], last=i.get("last"))
        if i["category"] == "models" and i.get("verdict") == "go" and i.get("canTrash"):
            out.append(dict(row, do="trash", tier="again", size=size, kind="AI models you can download again", why=i["why"]))
        elif i["category"] in ("apps", "projects", "files") and i.get("last") and i["last"] < time.time() - OLD and i["id"] not in archived:
            size -= sum(s for q, s in inside if under(q, [p]))
            d = store.dest_state(store.route(p, i["category"]))
            if size < 50 << 20:
                continue
            if not d or not d["connected"] or d["same"]:
                away += size
                continue
            left = room.setdefault(d["id"], d["free"] - max(5 << 30, store.spare(d["id"])))
            out.append(dict(row, do="archive", tier="drive", size=size, kind="Unused for 6 months, moves to a drive", why="Moves to %s. You can bring it back any time." % d["name"], dest=d["id"], fits=left))
    return sorted(out, key=lambda i: (i["tier"] != "again", i["last"] or 0)), away


def reach(goal, scanner, cleaner):
    """The least intrusive set that frees `goal` bytes."""
    base = [i for i in safe(scanner, cleaner) if not i["key"].startswith("sim:")]  # removing those has no Undo, so they are only ever picked by hand
    more, away = wider(scanner, base)
    picked, total, used = [], 0, {}
    for i in base + more:
        if total >= goal:
            break
        if i["do"] == "archive":
            if used.get(i["dest"], 0) + i["size"] > i["fits"]:
                continue
            used[i["dest"]] = used.get(i["dest"], 0) + i["size"]
        picked.append(i)
        total += i["size"]
    for i in reversed(list(picked)):  # leave out what turned out not to be needed, starting with the last resort
        if total - i["size"] >= goal:
            picked.remove(i)
            total -= i["size"]
    return {"items": [{k: v for k, v in i.items() if k != "fits"} for i in picked], "total": total, "short": max(0, goal - total), "away": away}


def check(what, scanner, cleaner):
    """Split a key and make sure it may be cleared this way. Returns (source, id)."""
    source, _, ident = what["key"].partition(":")
    if source == "home":
        i = cleaner.get(ident)
        if not i.get("suggest"):
            raise Problem("%s is not on the safe list." % i["name"])
    elif source == "mac":
        i = scanner.get(ident)
        if i.get("locked"):
            raise Problem("%s is managed by an app and should stay where it is." % i["name"])
        if what.get("do") != "archive" and not (i.get("canTrash") and i["category"] in ("rebuildable", "models")):
            raise Problem("%s can only move to a drive." % i["name"])
    elif source == "sim":
        d = next((d for d in (_sims["list"] or {}).get("devices", []) if d["id"] == ident), None)
        if not d or d["usable"]:
            raise Problem("The list of simulators changed. Look at it again first.")
    else:
        raise Problem("Unknown item.")
    return source, ident
