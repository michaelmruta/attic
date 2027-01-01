"""iOS simulators: what is installed, and removing the ones that are not wanted.

A simulator's data goes to the Trash like everything else. An iOS system image cannot, so that one step is final;
Xcode can download it again.
"""
import concurrent.futures, json, os, re, shutil, time, uuid
from util import SUPPORT, TEST, Problem, clean_name, h, run, trash

XCRUN = "/usr/bin/xcrun"
DEVICES = h("Library/Developer/CoreSimulator/Devices")


def simctl(*args, timeout=180):
    if TEST:
        raise Problem("Simulators belong to the real Mac, so a test home never touches them.")
    code, out, err = run([XCRUN, "simctl"] + list(args), timeout)
    if code:
        raise Problem((err or "Xcode did not answer.").strip().splitlines()[-1][:200])
    return out


def number(version):
    return tuple(int(n) for n in re.findall(r"\d+", version))


def family(kind):
    return next((f for f in ("iPhone", "iPad", "iPod", "Apple-Watch", "Apple-TV", "Apple-Vision") if f in kind), "Other").replace("-", " ")


def moment(text):
    try:
        return time.mktime(time.strptime(text, "%Y-%m-%dT%H:%M:%SZ")) - time.timezone if text else None
    except ValueError:
        return None


def listing():
    if TEST or run(["/usr/bin/xcode-select", "-p"])[0]:
        return {"devices": [], "systems": [], "newest": None, "keep": []}
    with concurrent.futures.ThreadPoolExecutor(3) as pool:
        a, b, c = pool.submit(simctl, "list", "devices", "-j"), pool.submit(simctl, "runtime", "list", "-j"), pool.submit(simctl, "list", "devicetypes", "-j")
        found, images, types = json.loads(a.result())["devices"], json.loads(b.result()), {t["identifier"]: t["name"] for t in json.loads(c.result())["devicetypes"]}
    systems = [{"id": i, "runtime": r.get("runtimeIdentifier"), "version": r.get("version", ""), "size": r.get("sizeBytes") or 0, "deletable": bool(r.get("deletable"))} for i, r in images.items()]
    for s in systems:
        s["os"] = label(s["runtime"] or "")
    devices = []
    for runtime, ds in found.items():
        for d in ds:
            kind = d.get("deviceTypeIdentifier", "")
            model = types.get(kind) or kind.split(".")[-1].replace("-", " ")
            devices.append({"id": d["udid"], "name": d["name"], "model": model, "family": family(kind), "os": label(runtime), "runtime": runtime, "size": d.get("dataPathSize") or 0,
                            "usable": bool(d.get("isAvailable")), "running": d.get("state") != "Shutdown", "last": moment(d.get("lastBootedAt")),
                            # A name someone typed usually means they set it up for something.
                            "renamed": plain(d["name"]) != plain(model)})
    ios = [d["runtime"] for d in devices if d["usable"] and "iOS" in d["runtime"]]
    newest = max(ios, key=number, default=None)
    out = {"devices": devices, "systems": systems, "newest": label(newest or ""), "keep": []}
    out["keep"] = suggested(devices, newest) + [s["id"] for s in systems if s["runtime"] == newest]
    return out


def simple(name):
    return re.sub(r"\s+", " ", re.sub(r"\(?\b(at )?\d+(mm|p)\b\)?", "", name.lower())).strip()


def plain(name):
    return simple(name).split(" (")[0].rstrip(" -")


def label(runtime):
    m = re.search(r"SimRuntime\.([A-Za-z]+)-([\d-]+)", runtime)
    return "%s %s" % ("visionOS" if m[1] == "xrOS" else m[1], m[2].replace("-", ".")) if m else ""


def suggested(devices, newest):
    """One iPhone and one iPad on the newest iOS: the plain iPhone 17 or later, and the newest iPad mini."""
    here = [d for d in devices if d["runtime"] == newest]

    def best(rule):
        # A device that still has its model's own name, and was used most recently.
        return max((d for d in here if rule(d)), key=lambda d: (rule(d), not d["renamed"], d["last"] or 0), default=None)
    number17 = lambda d: int(m[1]) if (m := re.match(r"iPhone (\d+)$", d["model"])) and int(m[1]) >= 17 else 0

    def mini(d):
        m = re.match(r"iPad mini \((?:A(\d+)|(\d+)(?:th|st|nd|rd))", d["model"])
        return (100 + int(m[1]) if m[1] else int(m[2])) if m and (m[1] or int(m[2]) >= 6) else 0
    phone = best(number17) or max((d for d in here if d["family"] == "iPhone"), key=lambda d: d["last"] or 0, default=None)
    pad = best(mini) or max((d for d in here if d["family"] == "iPad"), key=lambda d: d["last"] or 0, default=None)
    return [d["id"] for d in (phone, pad) if d]


def remove_device(job, ident):
    found = [(r, d) for r, ds in json.loads(simctl("list", "devices", "-j"))["devices"].items() for d in ds if d["udid"] == ident]
    d = found and {"name": found[0][1]["name"], "os": label(found[0][0]), "size": found[0][1].get("dataPathSize") or 0, "running": found[0][1].get("state") != "Shutdown"}
    if not d:
        raise Problem("This simulator is already gone.")
    if d["running"]:
        raise Problem("It is running. Shut it down in Simulator, then try again.")
    path = os.path.join(DEVICES, ident)
    if not os.path.isdir(path):
        raise Problem("Its data was not found where Xcode keeps it, so nothing was removed.")
    job.stage = "Moving its apps and data to the Trash"
    if d["size"] > 1 << 20:
        # simctl deletes for good, so an instant APFS copy goes to the Trash first.
        hold = os.path.join(SUPPORT, "work", "%s, %s %s" % (clean_name(d["name"]), d["os"], uuid.uuid4().hex[:4]))
        os.makedirs(os.path.dirname(hold), exist_ok=True)
        code, _, err = run(["/bin/cp", "-cpR", path, hold], 1800)
        if code:
            shutil.rmtree(hold, ignore_errors=True)
            raise Problem("Its data could not be copied to the Trash, so nothing was removed. %s" % err.strip()[-160:])
        trash(hold)
        job.freed += d["size"]
    simctl("delete", ident)
    job.log = {"category": "sims", "label": "%s, %s" % (d["name"], d["os"])}


def remove_system(job, ident):
    now = listing()
    s = next((s for s in now["systems"] if s["id"] == ident), None)
    if not s or not s["deletable"]:
        raise Problem("This system is already gone or cannot be removed.")
    if any(d["runtime"] == s["runtime"] and d["running"] for d in now["devices"]):
        raise Problem("A simulator is using it. Shut it down, then try again.")
    job.stage = "Removing the system"
    simctl("runtime", "delete", ident, timeout=600)
    job.log = {"did": "deleted", "bytes": s["size"], "category": "sims"}
