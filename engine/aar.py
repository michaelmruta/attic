"""Pack folders into Apple Archives and prove the result matches the source.

/usr/bin/aa writes .aar files, which Finder opens by double-clicking, so a backup
never depends on this app. Verification does not trust the checksums stored in the
archive: it decodes every byte back off the drive and hashes it again.
"""
import fcntl, hashlib, os, stat, struct, subprocess, tarfile, threading, unicodedata, zipfile, zlib
from concurrent.futures import ThreadPoolExecutor
from util import Problem, tilde

AA, TAR = "/usr/bin/aa", "/usr/bin/tar"
UTF8 = dict(os.environ, LC_ALL="en_US.UTF-8")  # apps start without a language, which breaks accented names in tar
CHUNK = 4 << 20
F_FULLFSYNC, F_NOCACHE = 51, 48
INTS = {"1": 1, "2": 2, "4": 4, "8": 8}
BLOBS = {"A": 2, "B": 4, "C": 8}
FIXED = {"*": 0, "F": 4, "G": 20, "H": 32, "I": 48, "J": 64, "S": 8, "T": 12}


class Cancelled(Exception):
    pass


def walk(base, rels, skip=()):
    """{relative path: [type, size, mtime_ns, link target or None]} for files, folders and links."""
    out = {}

    def visit(rel):
        full = os.path.join(base, rel)
        st = os.lstat(full)
        if stat.S_ISLNK(st.st_mode):
            out[rel] = ["L", 0, 0, os.readlink(full)]
        elif stat.S_ISDIR(st.st_mode):
            out[rel] = ["D", 0, 0, None]
            try:
                names = sorted(os.listdir(full))
            except PermissionError:
                raise Problem("macOS will not let Attic read %s. Give Attic Full Disk Access in System Settings, "
                              "Privacy & Security, then try again." % tilde(full))
            for n in names:
                if n not in skip:
                    visit(rel + "/" + n)
        elif stat.S_ISREG(st.st_mode):
            out[rel] = ["F", st.st_size, st.st_mtime_ns, None]
    for r in rels:
        visit(r)
    return out


def hash_file(path, tick, nocache=False):
    d = hashlib.sha256()
    try:
        with open(path, "rb", buffering=0) as f:
            if nocache:
                fcntl.fcntl(f, F_NOCACHE, 1)
            while True:
                b = f.read(CHUNK)
                if not b:
                    break
                d.update(b)
                tick(len(b))
    except PermissionError:
        raise Problem("macOS will not let Attic read %s." % tilde(path))
    return d.hexdigest()


def hash_tree(base, tree, tick, nocache=False):
    """{relative path: sha256} for the files in a walk()."""
    files = [p for p, e in tree.items() if e[0] == "F"]
    with ThreadPoolExecutor(4) as pool:
        futures = [pool.submit(hash_file, os.path.join(base, p), tick, nocache) for p in files]
        try:
            return {p: f.result() for p, f in zip(files, futures)}
        except BaseException:
            for f in futures:
                f.cancel()
            raise


def spawn(args, poll, **kw):
    """Run a tool, calling poll() regularly. poll may raise to stop it."""
    p = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, **kw)
    err = []
    t = threading.Thread(target=lambda: err.append(p.stderr.read()), daemon=True)
    t.start()
    try:
        while True:
            try:
                p.wait(0.3)
                break
            except subprocess.TimeoutExpired:
                poll()
    except BaseException:
        p.kill()
        p.wait()
        raise
    t.join()
    p.stderr.close()
    if p.returncode:
        text = err[0].decode("utf-8", "replace").strip()
        if "No space left" in text:
            raise Problem("The drive filled up while copying. Nothing was removed from your Mac.")
        raise Problem("Copying stopped: %s" % (text[-300:] or "the copy tool failed"))


def pack(base, rel, out, algorithm, skip, poll):
    """rel=None packs everything inside base. The format follows the algorithm: zip, tar.gz or an Apple Archive."""
    if algorithm in ("zip", "tar.gz"):
        args = [TAR, "-c", "-f", out] + (["--format", "zip", "--no-mac-metadata"] if algorithm == "zip" else ["-z", "--options", "gzip:compression-level=5"])
        for n in skip:
            args += ["--exclude", n]
        spawn(args + ["-C", base, "./" + rel if rel[0] in "-@" else rel], poll, env=UTF8)
    else:
        pack_apple(base, rel, out, algorithm, skip, poll)
    flush(out)


def pack_apple(base, rel, out, algorithm, skip, poll):
    args = [AA, "archive", "-d", base, "-o", out, "-a", algorithm, "-include-field", "sh2"]
    if rel:
        args += ["-subdir", rel]
    for n in skip:
        args += ["-exclude-name", n]
    spawn(args, poll)


def flush(out):
    fd = os.open(out, os.O_RDONLY)
    try:
        try:
            fcntl.fcntl(fd, F_FULLFSYNC)
        except OSError:
            os.fsync(fd)
    finally:
        os.close(fd)


def unpack(archive, into, poll, only=None):
    """only: a path inside the archive, when one file or folder is enough."""
    if archive.endswith((".zip", ".tar.gz")):
        args = [TAR, "-x", "-p", "-f", archive, "-C", into]
        if only:  # tar reads names as patterns
            args += ["--", ("./" if only[0] in "-@" else "") + "".join("\\" + c if c in "*?[]\\" else c for c in only)]
        return spawn(args, poll, env=UTF8)
    spawn([AA, "extract", "-i", archive, "-d", into] + (["-include-path", only] if only else []), poll)


def _exact(f, n):
    b = f.read(n)
    if len(b) != n:
        raise Problem("The archive ends too early. It is damaged or incomplete.")
    return b


def read_entries(f, tick):
    """Yield (path, type, size, sha256 or link target) from an uncompressed Apple Archive stream."""
    while True:
        head = f.read(6)
        if not head:
            return
        if len(head) < 6 or head[:4] not in (b"AA01", b"YAA1"):
            raise Problem("The archive is damaged.")
        head = _exact(f, struct.unpack("<H", head[4:])[0] - 6)
        i, fields, blobs = 0, {}, []
        while i < len(head):
            key, sub = head[i:i + 3].decode("latin1"), chr(head[i + 3])
            i += 4
            if sub in INTS:
                n = INTS[sub]
                fields[key] = int.from_bytes(head[i:i + n], "little")
            elif sub in BLOBS:
                n = BLOBS[sub]
                blobs.append((key, int.from_bytes(head[i:i + n], "little")))
            elif sub == "P":
                n = 2 + int.from_bytes(head[i:i + 2], "little")
                fields[key] = head[i + 2:i + n].decode("utf-8", "surrogateescape")
            elif sub in FIXED:
                n = FIXED[sub]
            else:
                raise Problem("The archive uses a field Attic does not recognise.")
            i += n
        size, digest = 0, hashlib.sha256()
        for key, left in blobs:
            if key == "DAT":
                size = left
            while left:
                b = _exact(f, min(left, CHUNK))
                left -= len(b)
                if key == "DAT":
                    digest.update(b)
                    tick(len(b))
        kind = chr(fields.get("TYP", 0))
        yield fields.get("PAT", ""), kind, size, digest.hexdigest() if kind == "F" else fields.get("LNK")


def drain(f, tick):
    d, n = hashlib.sha256(), 0
    while True:
        b = f.read(CHUNK)
        if not b:
            return n, d.hexdigest()
        d.update(b)
        n += len(b)
        tick(len(b))


def contents_common(archive, kind, tick):
    """The same as contents(), for zip and tar.gz, read with Python rather than the tool that wrote them."""
    out = {}
    clean = lambda n: (n[2:] if n.startswith("./") else n).rstrip("/")
    try:
        with open(archive, "rb") as f:
            fcntl.fcntl(f, F_NOCACHE, 1)
            if kind == "zip":
                with zipfile.ZipFile(f) as z:
                    for i in z.infolist():
                        with z.open(i) as e:
                            if i.is_dir():
                                out[clean(i.filename)] = ("D", 0, None)
                            elif stat.S_ISLNK(i.external_attr >> 16):
                                out[clean(i.filename)] = ("L", 0, os.fsdecode(e.read()))
                            else:
                                out[clean(i.filename)] = ("F",) + drain(e, tick)
            else:
                with tarfile.open(fileobj=f, mode="r|gz", encoding="utf-8", errors="surrogateescape") as t:
                    for i in t:
                        if i.isdir():
                            out[clean(i.name)] = ("D", 0, None)
                        elif i.issym():
                            out[clean(i.name)] = ("L", 0, i.linkname)
                        elif i.islnk():
                            out[clean(i.name)] = out.get(clean(i.linkname))
                        elif i.isfile():
                            out[clean(i.name)] = ("F",) + drain(t.extractfile(i), tick)
    except (zipfile.BadZipFile, tarfile.TarError, EOFError, zlib.error, ValueError, NotImplementedError, OSError) as e:
        raise Problem("The packed file could not be read back (%s)." % e)
    return out


def contents(archive, tick, kind="aar"):
    """Decode a whole archive from the drive and return {path: (type, size, sha256 or link)}."""
    if kind in ("zip", "tar.gz"):
        return contents_common(archive, kind, tick)
    p = subprocess.Popen([AA, "convert", "-a", "raw"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                         stderr=subprocess.DEVNULL)

    def feed():
        try:
            with open(archive, "rb", buffering=0) as f:
                fcntl.fcntl(f, F_NOCACHE, 1)
                while True:
                    b = f.read(CHUNK)
                    if not b:
                        break
                    p.stdin.write(b)
        except (OSError, ValueError):
            pass
        finally:
            try:
                p.stdin.close()
            except OSError:
                pass
    t = threading.Thread(target=feed, daemon=True)
    t.start()
    try:
        out = {e[0]: e[1:] for e in read_entries(p.stdout, tick)}
        if p.wait():
            raise Problem("The archive could not be read back.")
        return out
    finally:
        if p.poll() is None:
            p.kill()
            p.wait()
        p.stdout.close()


def compare(tree, hashes, got):
    """Raise unless everything in tree is present and identical in got."""
    # macOS treats the two ways of writing é as one name, and tar switches between them when unpacking.
    same = lambda p: unicodedata.normalize("NFC", p)
    got = {same(p): e for p, e in got.items()}
    bad = []
    for path, (kind, size, _, link) in tree.items():
        if path.endswith(".DS_Store"):
            continue
        g = got.get(same(path))
        want = (kind, size, hashes.get(path) if kind == "F" else link)
        if g is None or g[0] != kind or (kind != "D" and tuple(g) != want):
            bad.append(path)
    if bad:
        raise Problem("%d file%s in the copy did not match the original, starting with %s."
                      % (len(bad), "" if len(bad) == 1 else "s", bad[0]))
