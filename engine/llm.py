"""The language model Attic may use: a local Ollama model, or Claude through the Claude Code command line.

Ollama answers on 127.0.0.1. Claude is online, so it is only ever used after the person picks it.
"""
import json, os, subprocess
import models
from util import GB, HOME, SUPPORT, Problem, run, settings

CLAUDE = {"claude:haiku": "haiku", "claude:sonnet": "sonnet", "claude:opus": "opus"}


def claude_path():
    for p in (os.path.expanduser("~/.local/bin/claude"), "/opt/homebrew/bin/claude", "/usr/local/bin/claude", os.path.expanduser("~/.claude/local/claude")):
        if os.access(p, os.X_OK):
            return p
    return None


def online(model):
    return model in CLAUDE


def pick():
    """(model in use, all choices). The person's choice, else the best local model. Claude is never picked for them."""
    try:
        # Ollama can also list models that run on its own servers; those are not local.
        have = [m for m in models.ollama_api("/api/tags", timeout=2)["models"] if "embed" not in m["name"] and not m.get("remote_host") and "cloud" not in m["name"]
                and "completion" in m.get("capabilities", ["completion"])]
    except Exception:
        have = []
    ram = int(run(["/usr/sbin/sysctl", "-n", "hw.memsize"])[1] or 16 * GB)
    fit = [m for m in have if m["size"] < ram * .45]
    names = [m["name"] for m in fit] + (list(CLAUDE) if claude_path() else [])
    want = settings.get("tidyModel")
    if want == "rules" or (want in CLAUDE and want not in names):
        return None, names
    if want in names:
        return want, names
    good = ("gemma4", "qwen3.6", "gpt-oss")
    best = sorted(fit, key=lambda m: (-next((n for n, g in enumerate(good) if m["name"].startswith(g)), 9), m["size"]), reverse=True)
    return (best[0]["name"] if best else None), names


def ask(model, prompt, schema, images=(), timeout=300):
    """One question, answered as JSON that follows the schema. Images are base64 JPEGs."""
    return ask_claude(model, prompt, schema, images, timeout) if online(model) else ask_ollama(model, prompt, schema, images, timeout)


def ask_ollama(model, prompt, schema, images, timeout):
    message = {"role": "user", "content": prompt}
    if images:
        message["images"] = list(images)
    body = {"model": model, "stream": False, "format": schema, "options": {"temperature": 0, "num_ctx": 8192}, "messages": [message]}
    caps = next((m.get("capabilities", []) for m in models.ollama_api("/api/tags")["models"] if m["name"] == model), [])
    if "thinking" in caps:
        body["think"] = "low" if model.startswith("gpt-oss") else False
    return json.loads(models.ollama_api("/api/chat", body, timeout)["message"]["content"])


def ask_claude(model, prompt, schema, images, timeout):
    exe = claude_path()
    if not exe:
        raise Problem("Claude Code is not installed on this Mac.")
    content = [{"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": i}} for i in images] + [{"type": "text", "text": prompt}]
    # No tools, no settings, no plugins, no saved session: it can only answer.
    cmd = [exe, "-p", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose", "--model", CLAUDE[model], "--safe-mode", "--tools", "", "--strict-mcp-config",
           "--no-session-persistence", "--disable-slash-commands", "--system-prompt", "You sort a person's files and photos. Answer only in the requested structure.", "--json-schema", json.dumps(schema)]
    if not images:
        cmd += ["--effort", "low"]  # sorting names: the same answer as with more thought, five times as fast
    env = {k: v for k, v in os.environ.items() if not k.startswith("CLAUDE")}
    env["HOME"] = os.path.expanduser("~")
    try:
        r = subprocess.run(cmd, input=(json.dumps({"type": "user", "message": {"role": "user", "content": content}}) + "\n").encode(), capture_output=True, timeout=timeout, cwd=SUPPORT, env=env)
    except subprocess.TimeoutExpired:
        raise Problem("Claude took too long to answer.")
    for line in reversed(r.stdout.decode("utf-8", "replace").splitlines()):
        try:
            d = json.loads(line)
        except ValueError:
            continue
        if d.get("type") == "result":
            if d.get("structured_output") is not None and not d.get("is_error"):
                return d["structured_output"]
            raise Problem("Claude said: %s" % (str(d.get("result") or "no answer")[:200]))
    raise Problem("Claude did not answer. Open Terminal, run claude, and check that you are signed in.")
