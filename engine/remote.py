"""Use Attic from an iPad or another computer on the same network.

Off until switched on. Encrypted with a certificate made on this Mac. A device gets in only after entering a code that
is shown on the Mac, works once and expires. Only a hash of each device's key is stored here.
"""
import hashlib, hmac, ipaddress, os, re, secrets, ssl, subprocess, threading, time
from http.server import ThreadingHTTPServer
from util import SUPPORT, TEST, Problem, run, settings

DIR = os.path.join(SUPPORT, "remote")
CERT, KEY = os.path.join(DIR, "cert.pem"), os.path.join(DIR, "key.pem")
LETTERS = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"  # none that look alike
_code, _lock, _server, _awake = {}, threading.Lock(), [None], [None]


def conf():
    return dict({"on": False, "port": 8790, "devices": []}, **settings.get("remote", {}))


def save(**change):
    settings.set(remote=dict(conf(), **change))


def host():
    return (run(["/usr/sbin/scutil", "--get", "LocalHostName"])[1].strip() or "localhost") + ".local"


def addresses():
    """This Mac's private addresses, such as 192.168.1.20."""
    found = re.findall(r"^\s+inet (\d+\.\d+\.\d+\.\d+)", run(["/sbin/ifconfig"])[1], re.M)
    return [a for a in found if ipaddress.ip_address(a).is_private and not a.startswith(("127.", "169.254."))]


def nearby(address):
    try:
        a = ipaddress.ip_address(address)
        return a.is_private or a.is_link_local or a.is_loopback
    except ValueError:
        return False


def certificate():
    """Made once, and again when the Mac is renamed or it is about to expire."""
    os.makedirs(DIR, mode=0o700, exist_ok=True)
    os.chmod(DIR, 0o700)
    name = host()
    if os.path.exists(CERT) and os.path.exists(KEY):
        code, out, _ = run(["/usr/bin/openssl", "x509", "-in", CERT, "-noout", "-subject", "-checkend", str(30 * 86400)])
        if code == 0 and name in out:
            return
    conf_file = os.path.join(DIR, "openssl.cnf")
    with open(conf_file, "w") as f:
        f.write("[req]\ndistinguished_name=dn\nx509_extensions=ext\nprompt=no\n[dn]\nCN=%s\n[ext]\nsubjectAltName=DNS:%s\nbasicConstraints=critical,CA:FALSE\n"
                "keyUsage=critical,digitalSignature,keyEncipherment\nextendedKeyUsage=serverAuth\n" % (name, name))
    open(KEY, "w").close()
    os.chmod(KEY, 0o600)
    code, _, err = run(["/usr/bin/openssl", "req", "-x509", "-newkey", "rsa:2048", "-sha256", "-nodes", "-days", "800", "-config", conf_file, "-keyout", KEY, "-out", CERT])
    os.chmod(KEY, 0o600)
    if code:
        raise Problem("The certificate could not be made. %s" % err.strip()[-160:])


def fingerprint():
    out = run(["/usr/bin/openssl", "x509", "-in", CERT, "-noout", "-fingerprint", "-sha256"])[1]
    return out.partition("=")[2].strip()


class Server(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 32

    def verify_request(self, request, client):
        return nearby(client[0])

    def process_request_thread(self, request, client):
        try:
            request.settimeout(30)
            safe = self.context.wrap_socket(request, server_side=True)  # here, so a slow device holds up nobody else
        except (OSError, ValueError):
            request.close()
            return
        try:
            self.finish_request(safe, client)
        except (OSError, ValueError):
            pass
        finally:
            self.shutdown_request(safe)


def start(handler):
    with _lock:
        if _server[0]:
            return
        certificate()
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        context.load_cert_chain(CERT, KEY)
        first = conf()["port"]
        for port in [first] + [p for p in range(8790, 8800) if p != first]:
            try:
                s = Server(("127.0.0.1" if TEST and not os.environ.get("ATTIC_LAN") else "0.0.0.0", port), handler)
                break
            except OSError:
                continue
        else:
            raise Problem("No free port was found for remote access.")
        s.context = context
        _server[0] = s
        save(on=True, port=s.server_port)
        threading.Thread(target=s.serve_forever, daemon=True).start()
        if not TEST:  # on mains power the Mac stays reachable; on battery it may sleep
            _awake[0] = subprocess.Popen(["/usr/bin/caffeinate", "-s", "-w", str(os.getpid())])


def stop():
    with _lock:
        s, _server[0] = _server[0], None
        _code.clear()
        if _awake[0]:
            _awake[0].terminate()
            _awake[0] = None
        save(on=False)
    if s:
        s.shutdown()
        s.server_close()


def running():
    return bool(_server[0])


# ---------- pairing ----------

def new_code(look=False):
    with _lock:
        _code.clear()
        _code.update(code="".join(secrets.choice(LETTERS) for _ in range(8)), until=time.time() + 600, tries=5, look=bool(look))
        return dict(_code)


def current_code():
    with _lock:
        return dict(_code) if _code and _code["until"] > time.time() else None


def pair(code, name):
    """Trade a code for a key. The code is gone after one success or five wrong tries."""
    with _lock:
        if not _code or _code["until"] < time.time():
            _code.clear()
            raise Problem("There is no code waiting. Press Add a device in Attic's settings on your Mac.")
        typed = re.sub(r"[^A-Z0-9]", "", str(code).upper())
        if not hmac.compare_digest(typed.encode(), _code["code"].encode()):
            _code["tries"] -= 1
            if _code["tries"] <= 0:
                _code.clear()
                raise Problem("Too many wrong codes. Make a new one on your Mac.")
            raise Problem("That code is not right. Check it on your Mac.")
        look = _code["look"]
        _code.clear()
        key = secrets.token_urlsafe(32)
        device = {"id": secrets.token_hex(5), "name": re.sub(r"[^\w .,'()-]", "", str(name))[:40].strip() or "Device", "hash": hashlib.sha256(key.encode()).hexdigest(),
                  "added": time.time(), "seen": time.time(), "look": look}
        save(devices=conf()["devices"] + [device])
        return key


def device(key):
    if not key:
        return None
    mine = hashlib.sha256(key.encode()).hexdigest()
    found = next((d for d in conf()["devices"] if hmac.compare_digest(d["hash"], mine)), None)
    if found and time.time() - found["seen"] > 300:
        change(found["id"], seen=time.time())
    return found


def change(ident, **what):
    with _lock:
        save(devices=[dict(d, **what) if d["id"] == ident else d for d in conf()["devices"]])


def remove(ident):
    with _lock:
        save(devices=[d for d in conf()["devices"] if d["id"] != ident])


def view():
    c = conf()
    out = {"on": running(), "port": c["port"], "devices": [{k: d[k] for k in ("id", "name", "added", "seen", "look")} for d in c["devices"]]}
    if running():
        now = current_code()
        out.update(address="https://%s:%d" % (host(), c["port"]), others=["https://%s:%d" % (a, c["port"]) for a in addresses()], fingerprint=fingerprint(),
                   code=now and {"code": now["code"], "until": now["until"], "look": now["look"]})
    return out
