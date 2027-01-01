"""What Attic has done and when. One line per action, added as it happens."""
import json, os, threading, time
import store
from util import SUPPORT

FILE = os.path.join(SUPPORT, "history.jsonl")
DID = {"archive": "archived", "restore": "restored", "trash": "trashed", "home": "trashed", "clear": "trashed", "dupes": "trashed", "sims": "trashed", "forget": "forgotten", "pack": "packed", "sort": "organised", "unsort": "organised"}
SESSION = int(time.time())
_lock = threading.Lock()


def add(did, name, **more):
    line = json.dumps(dict(more, t=time.time(), s=SESSION, did=did, name=name)) + "\n"
    with _lock, open(FILE, "a", encoding="utf-8") as f:
        f.write(line)


def step(job, name, freed):
    """Called by the queue after each finished step."""
    if job.kind not in DID:
        return
    log = dict(job.log)
    did = log.pop("did", DID[job.kind])
    add(did, name, freed=freed, **dict({"bytes": freed}, **log))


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
    # Archives from before this log existed are still in the catalog, with their dates.
    known = {e.get("id") for e in out}
    drives = {d["id"]: d["name"] for d in store.all_dests()}
    for r in store.records():
        if r["id"] not in known:
            out.append({"t": r["created"], "did": "archived", "name": r["name"], "category": r["category"], "bytes": r["bytes"], "stored": r["stored"], "drive": drives.get(r["dest"], ""), "id": r["id"], "freed": None})
    return sorted(out, key=lambda e: -e["t"])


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
        t = totals.setdefault(e["did"], {"count": 0, "bytes": 0})
        t["count"] += 1
        t["bytes"] += e.get("bytes") or 0
    days = steps(every, lambda e, _: time.strftime("%Y-%m-%d", time.localtime(e["t"])))
    return {"entries": every[:1000], "total": len(every), "totals": totals, "days": days, "sessions": steps(every, same_session),
            "cleaned": sum(d["archived"] + d["trashed"] + d["deleted"] for d in days), "since": every[-1]["t"] if every else None}
