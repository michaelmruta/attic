"""The Home folder tab: hidden folders, caches and leftovers in ~.

Keys, sign-ins and shell settings are locked. Only things that are known to be safe are ever suggested;
anything not recognised is listed with no suggestion. Everything goes to the Trash or to the archive, never away for good.
"""
import glob, json, os, re, threading, time
from concurrent.futures import ThreadPoolExecutor
import store
from scan import item, newest
from util import HOME, SUPPORT, Problem, du, h, read_json, run, trash, write_json

DAY, MB = 86400, 1 << 20
CACHES = [  # path, name, what happens next
    (".npm/_cacache", "npm downloads", "Downloaded again when needed."), (".npm/_npx", "npx tools", "Downloaded again the next time you use npx."),
    (".npm/_prebuilds", "npm prebuilt files", "Downloaded again when needed."), (".npm/_logs", "npm logs", "Old logs."),
    (".nvm/.cache", "Node installers kept by nvm", "Your installed Node versions stay."), (".yarn/berry/cache", "Yarn downloads", "Downloaded again when needed."),
    (".gradle/caches", "Gradle downloads", "The next Android build is slower once."), (".gradle/wrapper", "Gradle versions", "Downloaded again by the next build."), (".gradle/daemon", "Gradle logs", "Old logs."),
    (".pub-cache", "Dart and Flutter packages", "Run flutter pub get again in each project."), (".nuget/packages", "NuGet packages", "Downloaded again by the next build."),
    (".dartServer", "Dart editor cache", "Rebuilt when you open a Dart project."), (".expo/android-apk-cache", "Expo Go for Android", "Downloaded again when needed."),
    (".expo/ios-simulator-app-cache", "Expo Go for iOS", "Downloaded again when needed."), (".expo/expo-go", "Expo Go copies", "Downloaded again when needed."),
    (".cocoapods/repos", "CocoaPods index", "Downloaded again by pod install."), (".cargo/registry", "Rust packages", "Downloaded again by the next build."),
    (".node-gyp", "Node build headers", "Downloaded again when needed."), (".electron-gyp", "Electron build headers", "Downloaded again when needed."), (".pkg-cache", "pkg downloads", "Downloaded again when needed."),
    (".bundle/cache", "Bundler downloads", "Downloaded again when needed."), (".android/cache", "Android tools cache", "Downloaded again when needed."), (".pm2/logs", "PM2 logs", "Old logs."),
    (".matplotlib", "Matplotlib font cache", "Rebuilt when needed."), (".thumbnails", "Thumbnails", "Rebuilt when needed."), (".serverless/releases", "Serverless Framework versions", "Downloaded again when needed.")]
# Folders in .cache that hold models or browsers people would miss.
CACHE_ASK = {"puppeteer": "Browsers used by Puppeteer scripts. Those scripts fail until you reinstall them.", "ms-playwright": "Browsers used by Playwright. Tests fail until you reinstall them.",
             "voicefixer": "An audio repair model. Downloaded again when used.", "codex-runtimes": "Downloaded again by Codex."}
MODELS = {"huggingface", "whisper", "torch", "modelscope", "lm-studio"}
KEEP = {
    "Keys and sign-ins": ".ssh .gnupg .aws .azure .kube .docker .git-credentials .netrc .npmrc .pypirc .password-store .cloudflared .ngrok .ngrok2 .mcp-auth .supabase .composio .emulator_console_auth_token "
                         ".ntfs-for-mac-license-backup .serverlessrc .credentials .terraform.d .rnd .code-push.config .appcenter-cli .sf .sfdx .conda .anaconda .config .cisco",
    "Shell and editor settings": ".zshrc .zshenv .zprofile .zlogin .zsh_sessions .zsh_history .bashrc .bash_profile .bash_history .profile .oh-my-zsh .gitconfig .gitignore .gitignore_global .vim .vimrc .viminfo .tmux.conf "
                                 ".yarnrc .yarnrc.yml .tool-versions .hushlogin .inputrc .editorconfig .babel.json",
    "Used by macOS": ".CFUserTextEncoding .Trash .cups .swiftpm .localized",
    "Programs live here": ".local .homebrew .claude .claude.json",
    "See AI models in Move": ".ollama .lmstudio .lmstudio-home-pointer"}
KEEP = {n: why for why, ns in KEEP.items() for n in ns.split()}
SECRET = re.compile(r"(?i)auth|cred|token|secret|licen[cs]e|wallet|password|keychain|\.pem$|\.key$|_rsa|ed25519")
# folder: (name, apps, commands, holds chats, projects or other things you made)
TOOLS = {
    ".cursor": ("Cursor", "Cursor", "cursor", 1), ".windsurf": ("Windsurf", "Windsurf", "windsurf", 1), ".codeium": ("Codeium and Windsurf", "Windsurf", "windsurf", 1), ".trae": ("Trae", "Trae", "trae", 1),
    ".trae-aicc": ("Trae", "Trae", "trae", 1), ".qoder": ("Qoder", "Qoder", "qoder", 1), ".pearai": ("PearAI", "PearAI", "pearai", 1), ".antigravity": ("Antigravity", "Antigravity", "antigravity agy", 1),
    ".vscode": ("Visual Studio Code", "Visual Studio Code", "code", 1), ".vscode-shared": ("Visual Studio Code", "Visual Studio Code", "code", 0), ".supermaven": ("Supermaven", "", "", 0), ".continue": ("Continue", "", "", 1),
    ".cline": ("Cline", "", "cline", 1), ".aider": ("Aider", "", "aider", 1), ".codex": ("Codex", "Codex|ChatGPT", "codex", 1), ".gemini": ("Gemini and Antigravity", "Antigravity", "gemini antigravity agy", 1),
    ".opencode": ("OpenCode", "OpenCode", "opencode", 1), ".qwen": ("Qwen Code", "", "qwen", 1), ".hermes": ("Hermes", "Hermes", "hermes", 1), ".openclaw": ("OpenClaw", "OpenClaw", "openclaw", 1), ".copilot": ("GitHub Copilot", "", "copilot", 1),
    ".langflow": ("Langflow", "Langflow", "langflow", 1), ".n8n": ("n8n", "n8n", "n8n", 1), ".node-red": ("Node-RED", "", "node-red", 1), ".pinokio": ("Pinokio", "Pinokio", "", 1), ".cherrystudio": ("Cherry Studio", "Cherry Studio", "", 1),
    ".nvm": ("nvm", "", "", 1), ".pyenv": ("pyenv", "", "pyenv", 1), ".cargo": ("Rust", "", "cargo rustc", 1), ".rustup": ("Rust", "", "rustup cargo", 1), ".android": ("Android Studio", "Android Studio", "adb", 1), ".gradle": ("Gradle", "Android Studio", "gradle adb", 1),
    ".dart": ("Dart", "", "dart flutter", 0), ".dart-tool": ("Dart", "", "dart flutter", 0), ".flutter": ("Flutter", "", "flutter", 0), ".flutter-devtools": ("Flutter", "", "flutter", 0), ".expo": ("Expo", "", "expo eas npx", 1),
    ".cocoapods": ("CocoaPods", "", "pod", 0), ".serverless": ("Serverless Framework", "", "serverless sls", 0), ".aws-sam": ("AWS SAM", "", "sam", 0), ".dotnet": (".NET", "", "dotnet", 0), ".nuget": ("NuGet", "", "dotnet nuget", 0),
    ".aspnet": ("ASP.NET", "", "dotnet", 1), ".templateengine": (".NET templates", "", "dotnet", 0), ".composer": ("Composer", "", "composer", 1), ".bundle": ("Bundler", "", "bundle", 0), ".pm2": ("PM2", "", "pm2", 1), ".npm": ("npm", "", "npm", 0),
    ".yarn": ("Yarn", "", "yarn", 0), ".jupyter": ("Jupyter", "JupyterLab", "jupyter", 1), ".ipython": ("IPython", "", "ipython", 1), ".keras": ("Keras", "", "", 0), ".insightface": ("InsightFace models", "", "", 0), ".u2net": ("rembg model", "", "rembg", 0),
    ".paddlex": ("PaddleX models", "", "paddlex paddleocr", 0), ".pkuseg": ("pkuseg model", "", "", 0), ".Cocos": ("Cocos Creator", "Cocos|CocosCreator|CocosDashboard", "", 0), ".CocosCreator": ("Cocos Creator", "Cocos|CocosCreator|CocosDashboard", "", 0),
    ".SoulseekQt": ("Soulseek", "SoulseekQt|Soulseek", "", 1), ".quokka": ("Quokka", "", "", 0), ".wallaby": ("Wallaby", "", "", 0), ".qd": ("Downloads by the qd tool", "", "qd", 1), ".spotdl": ("spotDL", "", "spotdl", 0), ".byobu": ("Byobu", "", "byobu", 0),
    ".semgrep": ("Semgrep", "", "semgrep", 0), ".devin": ("Devin", "Devin", "devin", 1), ".devin-shared": ("Devin", "Devin", "devin", 1), ".warp": ("Warp", "Warp", "", 1), ".dbclient": ("Database Client for VS Code", "", "", 1), ".gk": ("GitKraken", "GitKraken", "gk", 1),
    ".plastic4": ("Plastic SCM", "PlasticSCM", "cm", 1), ".swt": ("Eclipse parts", "Eclipse", "", 0), ".subversion": ("Subversion", "", "svn", 1), ".idlerc": ("Python IDLE", "IDLE", "idle3", 0), ".bb": ("bb", "bb", "bb", 1), ".genoffice": ("GenOffice", "GenOffice", "", 1)}
JUNK = [(re.compile(p), why) for p, why in ((r"^\.DS_Store$", "Finder's view settings. Made again by itself."), (r"^\.zcompdump", "Shell completion cache. Made again by itself."), (r"^\.(.*\.)?sw[opn]$", "Left by an editor that closed unexpectedly."),
        (r"^\.nvimlog$", "An old log."), (r"^\.wget-hsts$", "A small wget cache."), (r"^\.oracle_jre_usage$", "Java usage notes."), (r"^\.hawtjni$", "Temporary Java files."))]
VISIBLE = set("Applications Desktop Documents Downloads Library Movies Music Pictures Public Sites Projects Developer Code Parallels Attic".split()) | {"Applications (Parallels)"}
BIN = ["/opt/homebrew/bin", "/usr/local/bin", "/usr/bin", ".local/bin", ".cargo/bin", ".bun/bin", ".deno/bin", ".opencode/bin", ".dotnet", "go/bin", ".nvm/versions/node/*/bin", ".pyenv/shims", "fvm/default/bin", "flutter/bin", "development/flutter/bin"]
ORDER = ["Safe to clear", "Left behind", "Junk", "Old versions", "Your call", "Not recognised", "Keep"]


def programs():
    """(app names, command names) installed here, in lower case."""
    apps, cmds = set(), set()
    for d in ("/Applications", "/Applications/Utilities", "/Applications/Setapp", h("Applications")):
        apps |= {os.path.basename(p)[:-4].lower() for p in glob.glob(d + "/*.app") + glob.glob(d + "/*/*.app")}
    for d in BIN:
        for p in glob.glob(d if d.startswith("/") else h(d)):
            try:
                cmds |= set(os.listdir(p))
            except OSError:
                pass
    return apps, cmds


def mentions():
    """Names of hidden folders that the shell setup or a background service points to."""
    text = ""
    for p in [h(n) for n in (".zshrc", ".zprofile", ".zshenv", ".zlogin", ".bashrc", ".bash_profile", ".profile")] + glob.glob(h("Library/LaunchAgents/*.plist")):
        try:
            with open(p, errors="replace") as f:
                text += "\n".join(l for l in f.read().splitlines() if not l.lstrip().startswith("#")) + "\n"
        except OSError:
            pass
    home = re.escape(HOME)
    return set(re.findall(r"(?:\$HOME|\$\{HOME\}|~|%s)/(\.[\w.-]+)" % home, text))


def busy_paths():
    return run(["/bin/ps", "-axww", "-o", "command="], 10)[1]


def in_processes(path, running):
    """A running command that starts with this folder, or was given something in it. A PATH list does not count."""
    return re.search(r"(?m)(^|\s)%s/" % re.escape(path), running) is not None


def look_inside(path):
    """(has any file, may hold sign-ins). Stops early; reads names only."""
    seen, files, secret = 0, False, False
    for d, folders, names in os.walk(path):
        if d[len(path):].count("/") >= 2:
            folders[:] = []
        folders[:] = [f for f in folders if f not in ("node_modules", "extensions", "versions")]
        files = files or any(n != ".DS_Store" for n in names)
        secret = secret or any(SECRET.search(n) or n == ".env" for n in names)
        seen += len(names) + len(folders)
        if seen > 4000 or (files and secret):
            break
    return files, secret


def empty(path):
    """True only when every folder inside could be read and held no file."""
    blocked = []
    return not any(n != ".DS_Store" for _, _, ns in os.walk(path, onerror=blocked.append) for n in ns) and not blocked


def node_versions():
    """Node versions under nvm that are neither the default nor the newest."""
    root = h(".nvm/versions/node")
    try:
        have = sorted((n for n in os.listdir(root) if re.match(r"v\d+\.\d+\.\d+$", n)), key=lambda n: tuple(map(int, n[1:].split("."))))
    except OSError:
        return []
    try:
        with open(h(".nvm/alias/default")) as f:
            want = f.read().strip()
    except OSError:
        want = ""
    want = want if want.startswith("v") else "v" + want
    match = [n for n in have if n == want or n.startswith(want + ".")]
    if want != "v" and not match:
        return []  # the default is an alias such as lts/*; do not guess which one it means
    keep = {have[-1]} | ({match[-1]} if match else set()) if have else set()
    return [(os.path.join(root, n), n) for n in have if n not in keep]


def find():
    """Every item, without sizes."""
    apps, cmds = programs()
    named, running, done = mentions(), busy_paths(), set()

    def make(rel, group, name=None, why="", suggest=False, locked=False, tags=(), extra=()):
        p = h(rel)
        done.add(rel)
        tags, live = list(tags), in_processes(p, running)
        if live:
            tags.append("Running")
        last = None if locked else newest(p) if os.path.isdir(p) else os.lstat(p).st_mtime
        return item("home", p, name=name or rel, group=group, why=why, suggest=suggest and not live, locked=locked, tags=tags, members=[p] + list(extra), last=last or None, canTrash=not locked,
                    shelf=["Files", "Home folder"])

    def real(rel):
        return os.path.lexists(h(rel)) and not os.path.islink(h(rel))
    for rel, name, why in CACHES:
        if real(rel):
            yield make(rel, "Safe to clear", name, why, suggest=True)
    for n in sorted(os.listdir(h(".cache"))) if os.path.isdir(h(".cache")) else []:
        rel = ".cache/" + n
        if real(rel) and n not in MODELS and os.path.isdir(h(rel)):
            yield make(rel, "Your call" if n in CACHE_ASK else "Safe to clear", "%s cache" % n, CACHE_ASK.get(n, "A cache. The program makes it again when needed."), suggest=n not in CACHE_ASK)
    for p, n in node_versions():
        yield make(os.path.relpath(p, HOME), "Old versions", "Node " + n[1:], "Not your default or newest. Its global packages go too, and a project may ask for it.")
    for p in sorted(glob.glob(h(".android/avd/*.avd"))):
        ini = p[:-4] + ".ini"
        yield make(os.path.relpath(p, HOME), "Your call", "Android emulator " + os.path.basename(p)[:-4].replace("_", " "), "Apps and data inside it go too. Android Studio can make a new one.", extra=[ini] if os.path.exists(ini) else [])
    for p in sorted(glob.glob(h(".local/share/*"))):
        n = os.path.basename(p)
        if os.path.isdir(p) and not os.path.islink(p) and n not in ("claude", "applications", "keyrings"):
            yield make(".local/share/" + n, "Your call" if n.lower() in cmds or n.lower() in apps else "Not recognised", "%s data" % n, "Data kept by %s." % n)
    for n in sorted(os.listdir(HOME), key=str.lower):
        p = h(n)
        if os.path.islink(p):
            if not os.path.exists(p):
                yield make(n, "Junk", why="A link to something that no longer exists.", suggest=True)
            continue
        folder, age = os.path.isdir(p), time.time() - os.lstat(p).st_mtime
        if n in store.FOLDERS and store.holds_archive(p):
            yield make(n, "Keep", why="Your archive is in here", locked=True)
            continue
        if not n.startswith("."):
            if n not in VISIBLE and store.holds_archive(p):
                yield make(n, "Keep", why="Your archive is in here", locked=True)
            elif n not in VISIBLE:
                bare = folder and empty(p)
                yield make(n, "Junk" if bare else "Your call", why="An empty folder." if bare else "Not one of the standard folders.", suggest=False)
            continue
        if n == ".cache" or n in done:
            continue
        junk = next((why for r, why in JUNK if r.search(n)), None)
        if n in KEEP or (n.endswith("history") and not folder) or (SECRET.search(n) and not junk):
            yield make(n, "Keep", why=KEEP.get(n) or ("Your command history" if n.endswith("history") else "Keys and sign-ins"), locked=True)
        elif junk:
            yield make(n, "Junk", why=junk, suggest=True)
        elif folder and not os.access(p, os.R_OK | os.X_OK):
            yield make(n, "Not recognised", why="It belongs to another account, so Attic cannot see inside.")
        elif folder and empty(p):
            yield make(n, "Junk", why="Nothing inside but empty folders." if os.listdir(p) else "An empty folder.", suggest=age > 2 * DAY and n not in named)
        elif re.search(r"(?i)[._-](backup|bak|old|orig)$", n):
            yield make(n, "Your call", why="An old copy of %s." % re.sub(r"(?i)[._-](backup|bak|old|orig)$", "", n))
        elif n in TOOLS:
            title, a, c, data = TOOLS[n]
            here = any(x and (x.lower() in apps or any(y.startswith(x.lower() + " ") for y in apps)) for x in a.split("|")) or any(x in cmds for x in c.split()) or (n == ".nvm" and os.path.exists(p + "/nvm.sh"))
            secret = folder and look_inside(p)[1]
            tags = ["May hold sign-ins"] if secret else []
            if here:
                yield make(n, "Your call", title, "%s is installed and uses this.%s" % (title, " It may hold chats, settings or projects." if data else ""), tags=tags)
            elif not a and not c:
                yield make(n, "Your call", title, "Support files. Made or downloaded again if something needs them.", tags=tags)
            else:
                used = n in named
                yield make(n, "Left behind", title, "%s was not found on this Mac.%s%s" % (title, " It may hold chats, settings or projects." if data else "", " Your shell setup still mentions it." if used else ""),
                           suggest=not data and not secret and not used and age > 60 * DAY, tags=tags)
        else:
            secret = folder and look_inside(p)[1]
            base = n.strip(".").split(".")[0].lower()
            here = base in cmds or base in apps
            yield make(n, "Your call" if here else "Not recognised", why="Used by %s, which is installed." % base if here else "Attic does not know what made this.", tags=["May hold sign-ins"] if secret else [])


class Home:
    def __init__(self):
        self.file = os.path.join(SUPPORT, "home.json")
        saved = read_json(self.file, {})
        self.items = {i["id"]: i for i in saved.get("items", [])}
        self.away = {}
        self.finished, self.running, self.step, self.error, self.lock = saved.get("finished"), False, "", "", threading.Lock()

    def start(self):
        with self.lock:
            if self.running:
                return
            self.running, self.error = True, ""
        threading.Thread(target=self.scan, daemon=True).start()

    def scan(self):
        try:
            self.step = "Looking through your home folder"
            fresh = {i["id"]: i for i in find()}
            left = [len(fresh)]

            def measure(i):
                old = self.items.get(i["id"])
                i["size"] = old["size"] if old else None
                i["size"] = sum(du(p) or 0 for p in i["members"])
                left[0] -= 1
                self.step = "Measuring, %d to go" % left[0]
            with ThreadPoolExecutor(5) as pool:
                list(pool.map(measure, fresh.values()))
            # A tool's folder contains caches listed on their own; count that space once.
            for i in fresh.values():
                i["frees"] = i["size"]
                inside = [o for o in fresh.values() if o is not i and o["members"][0].startswith(i["members"][0] + "/")]
                i["holds"] = [o["id"] for o in inside]
            self.items = {k: i for k, i in fresh.items() if i["size"] or i["group"] in ("Junk", "Keep")}
            self.finished = time.time()
            self.save()
        except Exception as e:
            self.error = "Could not finish looking: %s" % e
        finally:
            self.running, self.step = False, ""

    def save(self):
        write_json(self.file, {"finished": self.finished, "items": list(self.items.values())})

    def refresh(self):
        gone = [k for k, i in list(self.items.items()) if not os.path.lexists(i["members"][0])]
        for k in gone:
            self.away[k] = self.items.pop(k)
        back = [k for k, i in list(self.away.items()) if os.path.lexists(i["members"][0])]
        for k in back:  # undone, or made again
            self.items[k] = self.away.pop(k)
        if gone or back:
            self.save()

    def view(self):
        self.refresh()
        to = store.route(None, "home")
        keep = ("id", "name", "group", "where", "size", "last", "tags", "why", "suggest", "locked", "holds")
        out = sorted(self.items.values(), key=lambda i: (ORDER.index(i["group"]), -(i["size"] or 0)))
        return {"items": [dict({k: i.get(k) for k in keep}, to=to) for i in out], "running": self.running, "step": self.step, "finished": self.finished, "error": self.error}

    def get(self, ident):
        i = self.items.get(ident)
        if not i:
            raise Problem("That item is no longer there. Check again.")
        if i.get("locked"):
            raise Problem("%s holds things you need, so Attic leaves it alone." % i["name"])
        return i

    def check(self, i):
        p = i["members"][0]
        if not p.startswith(HOME + "/") or os.path.islink(p) and os.path.exists(p):
            raise Problem("This is not a plain item in your home folder.")
        if store.holds_archive(p):
            raise Problem("Your archive is in here, so it has to stay.")
        if in_processes(p, busy_paths()) or store.in_use([p]):
            raise Problem("Something in it is running. Quit it, then try again.")

    def trash(self, i, job):
        self.check(i)
        job.stage, size = "Moving to the Trash", sum(du(p) or 0 for p in i["members"])
        for p in i["members"]:
            trash(p)
        job.freed += size
        self.refresh()
