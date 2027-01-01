"""AI models on this Mac: which are used, which are duplicates, which are leftovers.

Ollama and Hugging Face both let several models share one file on disk. Every item therefore
separates `members` (used by this model alone, safe to move) from `shared` (copied into the
archive so it is complete, but left in place for the other models).
"""
import json, os, re, time, urllib.request
from util import DAY, GB, HOME, h, now, read_json, run, tilde

WEIGHTS = (".safetensors", ".gguf", ".bin", ".pt", ".pth", ".ckpt", ".onnx", ".npz", ".sft", ".mlmodelc", ".tflite", ".pdiparams", ".msgpack", ".h5", ".model")
NOISE = re.compile(r"(?i)^(it|gguf|ggml|mlx|qat|hf|q\d.*|k|m|s|mxfp\d|[bf]p?16|fp\d+|\d+bit|bf16|int\d|latest|mtp|a\d+b|e\d+b)$")


def ollama_api(path, data=None, timeout=5):
    req = urllib.request.Request("http://127.0.0.1:11434" + path, data=json.dumps(data).encode() if data else None,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


GENERIC = re.compile(r"^(model|unet|vae|diffusion|pytorch|weights|checkpoint|encoder|decoder|clip|config|ae|transformer)([-\d].*)?$")


def identity(name):
    """A rough key that matches the same model across publishers and formats: gemma4-26b."""
    name = name.split("/")[-1].lower()
    parts = [p for p in re.split(r"[-_:\s]+", re.sub(r"-\d{8}$", "", name.replace("q4_k_m", ""))) if p]
    out = []
    for p in parts:
        if NOISE.match(p):
            continue
        if out and re.match(r"^\d+(\.\d+)?$", p) and re.match(r"^[a-z]+$", out[-1]):
            out[-1] += p
        else:
            out.append(p)
    return "-".join(out)


def stat_many(paths):
    size, last, seen = 0, 0, set()
    for p in paths:
        try:
            st = os.stat(p)
        except OSError:
            continue
        if st.st_ino not in seen:
            seen.add(st.st_ino)
            size += st.st_blocks * 512
            if st.st_size > 20 * 1024 ** 2:
                last = max(last, st.st_atime)
    return size, last


def under(path):
    out = []
    for d, dirs, files in os.walk(path):
        out += [os.path.join(d, f) for f in files if f != ".DS_Store"]
    return out


def split_shared(owners):
    """owners: {model: set of files}. Returns {model: (own files, shared files)}."""
    count = {}
    for files in owners.values():
        for f in files:
            count[f] = count.get(f, 0) + 1
    return {m: (sorted(f for f in fs if count[f] == 1), sorted(f for f in fs if count[f] > 1)) for m, fs in owners.items()}


def ollama():
    from scan import item
    root = os.environ.get("OLLAMA_MODELS") or h(".ollama/models")
    base, owners, names = os.path.join(root, "manifests"), {}, {}
    for f in under(base):
        m = read_json(f, None)
        if not m or "layers" not in m:
            continue
        parts = os.path.relpath(f, base).split("/")
        names[f] = ("" if parts[1:2] == ["library"] else "/".join(parts[1:-2]) + "/") + parts[-2] + ":" + parts[-1]
        blobs = [os.path.join(root, "blobs", l["digest"].replace(":", "-")) for l in m["layers"] + [m.get("config") or {}] if l.get("digest")]
        owners[f] = {b for b in blobs if os.path.exists(b)}
    details = {}
    try:
        details = {m["name"]: m.get("details", {}) for m in ollama_api("/api/tags", timeout=3)["models"]}
    except Exception:
        pass
    for f, (own, shared) in split_shared(owners).items():
        name, d = names[f], details.get(names[f], {})
        size, last = stat_many(own + shared)
        frees, _ = stat_many(own)
        key = identity((d.get("parent_model") or name).replace("-source", "")) if name.endswith((":latest", "coding")) else identity(name)
        twins = [names[o] for o in owners if o != f and any(os.path.getsize(b) > 50 * 1024 ** 2 for b in owners[o] & owners[f])]
        yield item("models", f, name=name, group="Ollama", where="Ollama", members=[f] + own, shared=shared, size=size, frees=frees,
                   last=last or None, key=key, canTrash=True, twins=twins, shelf=["AI Models", "Ollama"],
                   detail=" ".join(filter(None, [d.get("parameter_size"), d.get("quantization_level")])))


def lm_studio():
    from scan import item, ls
    root = read_json(h(".lmstudio/settings.json"), {}).get("downloadsFolder") or h(".lmstudio/models")
    for pub in ls(root):
        for m in ls(pub.path) if pub.is_dir() else []:
            if m.is_dir(follow_symlinks=False):
                size, last = stat_many(under(m.path))
                yield item("models", m.path, group="LM Studio", size=size, frees=size, last=last or None, key=identity(m.name), canTrash=True,
                           shelf=["AI Models", "LM Studio", pub.name], detail=pub.name, empty=size < 1024 ** 2)


def hugging_face():
    from scan import item, ls
    hub = os.path.join(os.environ.get("HF_HOME") or h(".cache/huggingface"), "hub")
    owners, repos, shared_store = {}, {}, os.path.realpath(os.path.join(hub, "blobs")) + "/"
    for e in ls(hub):
        if e.is_dir(follow_symlinks=False) and re.match(r"^(models|datasets|spaces)--", e.name):
            files = under(e.path)
            repos[e.path] = files
            targets = {os.path.realpath(f) for f in files if os.path.islink(f)}
            owners[e.path] = {t for t in targets if t.startswith(shared_store) and os.path.exists(t)}
    for path, (own, shared) in split_shared(owners).items():
        files = repos[path]
        kind, _, name = os.path.basename(path).partition("--")
        name = name.replace("--", "/")
        size, last = stat_many(files + own + shared)
        frees, _ = stat_many([f for f in files if not os.path.islink(f)] + own)
        partial = any(f.endswith(".incomplete") for f in files)
        weights = any(f.endswith(WEIGHTS) or os.path.getsize(f) > 20 * 1024 ** 2 for f in files if os.path.exists(f))
        yield item("models", path, name=name, group="Hugging Face", members=[path] + own, shared=shared, size=size, frees=frees, last=last or None,
                   key=identity(name), canTrash=True, shelf=["AI Models", "Hugging Face"], partial=partial and not weights,
                   empty=not weights and size < 1024 ** 2 and kind == "models", detail="" if kind == "models" else kind[:-1])


def loose():
    from scan import item
    for group, root in (("ComfyUI", h("Documents/ComfyUI/models")), ("ComfyUI", h("ComfyUI/models")), ("Whisper", h(".cache/whisper")),
                        ("PyTorch", h(".cache/torch/hub/checkpoints"))):
        for f in under(root):
            if f.endswith(WEIGHTS) and not os.path.islink(f) and os.path.getsize(f) > 20 * 1024 ** 2:
                size, last = stat_many([f])
                sub = os.path.dirname(os.path.relpath(f, root))
                yield item("models", f, group=group, size=size, frees=size, last=last or None, key=identity(os.path.splitext(os.path.basename(f))[0]),
                           canTrash=True, shelf=["AI Models", group] + ([sub.replace("/", "-")] if sub else []), detail=sub)


def month(t):
    return time.strftime("%b %Y", time.localtime(t))


def judge(items, ram):
    """Give each model a verdict and the reason for it: keep, look or go."""
    t, by_key = now(), {}
    for i in items:
        if GENERIC.match(i["key"]):  # "model.safetensors" says nothing about which model it is
            i["key"] = i["id"]
        by_key.setdefault(i["key"], []).append(i)
    for i in items:
        idle = (t - i["last"]) / DAY if i["last"] else None
        others = [o for o in by_key[i["key"]] if o is not i and not o.get("empty") and o["id"] != i["id"]]
        fresher = [o for o in others if (o["last"] or 0) > (i["last"] or 0)]
        verdict, why = "look", ""
        if i.get("empty") or i.get("partial"):
            verdict, why = "go", "Leftover folder. The model itself was never fully downloaded."
        elif i["size"] > ram * .75:
            verdict, why = "go", "Too big to run on this Mac (%d GB of memory)." % (ram / GB)
        elif i.get("twins"):
            why = "Same model file as %s, so removing just one frees almost nothing." % i["twins"][0]
        elif idle is not None and idle <= 60:
            verdict, why = "keep", "Used recently."
            if others:
                why = "Used recently. You also have it in %s." % others[0]["group"]
        elif fresher and idle is not None:
            verdict, why = "go", "You have the same model in %s (%s) and used that one more recently." % (fresher[0]["group"], fresher[0]["name"])
        elif idle is not None and idle > 180:
            verdict, why = "go", "Not opened since %s." % month(i["last"])
        elif idle is not None:
            why = "Last opened %s." % month(i["last"])
        else:
            why = "Small support file."
        i.update(verdict=verdict, why=why, suggest=verdict == "go", tags=[{"keep": "Keep", "look": "Your call", "go": "Can go"}[verdict]])
        if others and not i.get("twins"):
            i["tags"].append("Duplicate")
    return items


def scan_models():
    items = []
    for source in (ollama, lm_studio, hugging_face, loose):
        items += list(source())
    ram = int(run(["/usr/sbin/sysctl", "-n", "hw.memsize"])[1] or 16 * GB)
    return judge(items, ram)
