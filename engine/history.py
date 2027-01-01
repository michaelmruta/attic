"""What Attic has done and when. One line per action, added as it happens."""
import csv, io, json, os, threading, time, uuid
import store
from util import SUPPORT, WORK, Problem, human, run, tilde

FILE = os.path.join(SUPPORT, "history.jsonl")
DID = {"archive": "archived", "restore": "restored", "trash": "trashed", "uninstall": "trashed", "home": "trashed", "clean": "trashed", "sync": "synced", "clear": "trashed", "dupes": "trashed", "sims": "trashed", "forget": "forgotten", "pack": "packed", "free": "forgotten", "transfer": "transferred", "retire": "transferred", "adopt": "adopted", "merge": "merged", "auto": "organised", "sort": "organised", "unsort": "organised"}
SESSION = int(time.time())
_lock = threading.Lock()


def add(did, name, **more):
    ident = uuid.uuid4().hex[:10]
    line = json.dumps(dict(more, t=time.time(), s=SESSION, u=ident, did=did, name=name)) + "\n"
    with _lock, open(FILE, "a", encoding="utf-8") as f:
        f.write(line)
    return ident


def step(job, name, freed, moves=()):
    """Called by the queue after each finished step. moves: what went to the Trash and where it is there."""
    if job.kind not in DID:
        return
    log = dict(job.log)
    name = log.pop("label", name)
    did = log.pop("did", DID[job.kind])
    if did == "synced" and not log.get("count"):
        return  # nothing had changed
    went = [m for m in moves if not m[0].startswith(WORK + "/")]
    moves = went if did in ("trashed", "archived", "packed") else []
    if went and not moves:
        log["went"] = went  # cannot be undone from here, but belongs on the list of deleted files
    ident = add(did, name, freed=freed, **dict({"bytes": freed}, **log, **({"moves": moves} if moves else {})))
    if moves:
        job.undo.append(ident)


def entries():
    out = []
    try:
        with open(FILE, encoding="utf-8") as f:
            for line in f:
                try:
                    out.append(json.loads(line))
                except ValueError:
                    pass  # a line cut short by a crash
    except OSError:
        pass
    back = {e["of"] for e in out if e["did"] == "undone"}
    out = [e for e in out if e["did"] != "undone"]
    for e in out:
        if e.get("u") in back:
            e.update(undone=True, freed=0)
    # Archives from before this log existed are still in the catalog, with their dates.
    known = {e.get("id") for e in out}
    drives = {d["id"]: d["name"] for d in store.all_dests()}
    for r in store.records():
        if r["id"] not in known:
            out.append({"t": r["created"], "did": "archived", "name": r["name"], "category": r["category"], "bytes": r["bytes"], "stored": r["stored"], "drive": drives.get(r["dest"], ""), "id": r["id"], "freed": None})
    return sorted(out, key=lambda e: -e["t"])


def in_trash(m):
    try:
        return os.lstat(m[1]).st_ino == m[2]
    except OSError:
        return False


def can_undo(e):
    return bool(e.get("moves")) and not e.get("undone") and all(in_trash(m) for m in e["moves"])


def place_now(e):
    """Where something that left the Mac is today: back, drive, trash, gone, or unknown when macOS does not let Attic look."""
    if e.get("undone"):
        return "back"
    moves = e.get("moves") or e.get("went") or []
    for m in moves:
        try:
            if os.lstat(m[1]).st_ino == m[2]:
                return "trash"
        except PermissionError:
            return "unknown"
        except OSError:
            pass
    return "gone"


def deleted():
    """Everything Attic took off this Mac or off a drive, newest first."""
    copies = {r["id"]: r for r in store.view()}
    out = []
    for e in entries():
        moves = e.get("moves") or e.get("went") or []
        if not (moves or e["did"] in ("trashed", "deleted", "forgotten")):
            continue
        now, copy = place_now(e), copies.get(e.get("id"))
        row = {"t": e["t"], "u": e.get("u"), "name": e["name"], "category": e.get("category") or "files", "did": e["did"], "size": e.get("bytes") or e.get("freed") or 0, "now": now,
               "paths": [tilde(m[0]) for m in moves[:200]], "more": max(0, len(moves) - 200), "canUndo": now == "trash" and can_undo(e),
               "again": now != "back" and bool(moves) and all(os.path.lexists(m[0]) for m in moves)}
        if copy and not copy["missing"] and not copy["bad"] and now != "back":
            row.update(copy=copy["drive"], now="drive" if now == "gone" else now)
        elif e["did"] == "forgotten":
            row["copy_of"] = e.get("drive") or ""
        out.append(row)
    return out


NOW = {"back": "Put back", "drive": "On a drive", "trash": "In the Trash", "gone": "Deleted for good", "unknown": "Not known"}


def deleted_csv():
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Deleted on", "Item", "Category", "Was at", "Size", "Bytes", "Now", "Copy on"])
    for r in deleted():
        for p in r["paths"] or [""]:
            w.writerow([time.strftime("%Y-%m-%d %H:%M", time.localtime(r["t"])), r["name"], r["category"], p, human(r["size"]), r["size"], NOW[r["now"]], r.get("copy", "")])
    return buf.getvalue()


def undo(idents):
    """Put things back from the Trash to where they were. An archived copy on a drive stays there."""
    found = [e for e in entries() if e.get("u") in set(idents) and e.get("moves") and not e.get("undone")]
    if not found:
        raise Problem("There is nothing left to undo here.")
    back, left = 0, []
    for e in found:  # newest first
        if not all(in_trash(m) for m in e["moves"]):
            left.append("%s is no longer in the Trash" % e["name"])
            continue
        if any(os.path.lexists(m[0]) for m in e["moves"]):
            left.append("something else is now at %s" % tilde(next(m[0] for m in e["moves"] if os.path.lexists(m[0]))))
            continue
        try:
            for old, where, _ in reversed(e["moves"]):
                put_back(where, old)
        except OSError as x:
            left.append("%s could not be moved (%s)" % (e["name"], x.strerror))
            continue
        add("undone", e["name"], of=e["u"])
        back += 1
    if not back:
        raise Problem("Nothing was put back: %s." % "; ".join(left[:3]))
    return {"back": back, "left": left[:5]}


def put_back(where, old):
    os.makedirs(os.path.dirname(old), exist_ok=True)
    try:
        os.rename(where, old)
    except PermissionError:
        # macOS guards the Trash from apps without Full Disk Access; Finder may still do it. Only when the name needs no change.
        if os.path.basename(where) != os.path.basename(old):
            raise
        script = 'on run argv\ntell application "Finder" to move (POSIX file (item 1 of argv) as alias) to (POSIX file (item 2 of argv) as alias)\nend run'
        if run(["/usr/bin/osascript", "-e", script, where, os.path.dirname(old)], 600)[0] or not os.path.lexists(old):
            raise


def steps(every, key):
    """Oldest first: what each day or session added and took away."""
    out = []
    for e in reversed(every):
        k = key(e, out[-1] if out else None)
        if not out or out[-1]["key"] != k:
            out.append({"key": k, "start": e["t"], "archived": 0, "trashed": 0, "deleted": 0, "restored": 0, "count": 0})
        s = out[-1]
        s["end"], s["count"] = e["t"], s["count"] + 1
        if e["did"] in ("restored", "deleted"):
            s[e["did"]] += e.get("bytes") or 0
        elif e.get("freed"):
            s["archived" if e["did"] == "archived" else "trashed"] += e["freed"]
    return out


def same_session(e, last):
    """One run of the app, split after three quiet hours because it may stay open for days."""
    run = e.get("s")
    return last["key"] if last and last["key"][0] == run and e["t"] - last["end"] < 3 * 3600 else (run, e["t"])


def view():
    every, totals = entries(), {}
    for e in every:
        if e.get("undone") and e["did"] == "trashed":
            continue
        t = totals.setdefault(e["did"], {"count": 0, "bytes": 0})
        t["count"] += 1
        t["bytes"] += e.get("bytes") or 0
    days = steps(every, lambda e, _: time.strftime("%Y-%m-%d", time.localtime(e["t"])))
    shown = [dict({k: v for k, v in e.items() if k != "moves"}, canUndo=can_undo(e)) for e in every[:1000]]
    return {"entries": shown, "total": len(every), "totals": totals, "days": days, "sessions": steps(every, same_session),
            "cleaned": sum(d["archived"] + d["trashed"] + d["deleted"] for d in days), "since": every[-1]["t"] if every else None}
