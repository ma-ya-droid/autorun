"""Bounded transfers of one test directory pair. Also works with Windows drive letters."""
import argparse
from contextlib import contextmanager
from ftplib import FTP, error_perm
import hashlib
import io
import ipaddress
import json
from pathlib import Path
import re
import shutil
import sys

ROOT = Path(__file__).resolve().parent / "out/device"
NRO = "autorun-lab.nro"
GAMES = {
    "cave": ("Doukutsu.exe", "e02cc98f5914ec80abe2b6190cf158b889db08ae3fa3eb8074283495e8ad770b", (90, 0, 0)),
    "mines": ("mines.exe", "eac20763286674102292ce38fd65c95686072f334e3bc2a91f7dc37212654e0e", (0, 640, 360)),
    "question": ("renpy.exe", "a3955d914f7bc8c831b192fc6b1e3505b7b1f67407ef45ffe8a61d82eef27572", (0, 157, 275)),
}
MIB = 1024 * 1024


def locations(token):
    if not re.fullmatch("[0-9a-f]{16}", token):
        raise ValueError("Expected a 16-digit lowercase hex test ID")
    return f"switch/autorun-lab-{token}", f"switch/wine/drive_c/autorun-lab-{token}"


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def load_run(token):
    app, data = locations(token)
    base = ROOT / token
    meta = json.loads((base / "run.json").read_text(encoding="utf-8"))
    if meta["id"] != token or meta["game"] not in GAMES:
        raise ValueError("Wrong run metadata")
    exe, digest, _ = GAMES[meta["game"]]
    if meta["files"].get(f"{data}/{exe}") != digest or f"{app}/{NRO}" not in meta["files"]:
        raise ValueError("Package does not match the expected game")
    return base, meta


def endpoint(value):
    addr, _, port = value.partition(":")
    ip = ipaddress.IPv4Address(addr)
    if not any(ip in ipaddress.ip_network(cidr) for cidr in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")):
        raise ValueError("Specify the console's private LAN IPv4 address")
    port = int(port or 5000)
    if not 1 <= port <= 65535:
        raise ValueError("Invalid FTP port")
    return str(ip), port


class Card:
    def __init__(self, root):
        self.root = Path(root).resolve(strict=True)

    def path(self, rel):
        p = self.root / rel
        if not p.resolve().is_relative_to(self.root):
            raise ValueError("Unexpected path outside SD root")
        return p

    def exists(self, rel):
        return self.path(rel).exists()

    def mkdir(self, rel):
        self.path(rel).mkdir()

    def put(self, rel, src):
        with src.open("rb") as inp, self.path(rel).open("xb") as out:
            shutil.copyfileobj(inp, out)

    def read(self, rel, write):
        with self.path(rel).open("rb") as inp:
            while chunk := inp.read(128 * 1024):
                write(chunk)


class Remote:
    def __init__(self, ftp):
        self.ftp = ftp

    def exists(self, rel):
        try:
            self.ftp.voidcmd("TYPE I")
            self.ftp.size("/" + rel)
            return True
        except error_perm as exc:
            if not str(exc).startswith("550"):
                raise
            return False

    def mkdir(self, rel):
        # An existing destination must cause MKD to fail.
        self.ftp.mkd("/" + rel)

    def put(self, rel, src):
        with src.open("rb") as inp:
            self.ftp.storbinary("STOR /" + rel, inp, 128 * 1024)

    def read(self, rel, write):
        self.ftp.retrbinary("RETR /" + rel, write, 128 * 1024)


@contextmanager
def connect(sd, ftp):
    if sd:
        if sys.platform == "win32" and re.fullmatch("[A-Za-z]:", sd):
            sd += "/"
        yield Card(sd)
    else:
        with FTP(timeout=12) as conn:
            conn.connect(*endpoint(ftp))
            conn.login()
            yield Remote(conn)


def fetch(store, rel, limit, sink):
    total = 0

    def receive(chunk):
        nonlocal total
        total += len(chunk)
        if total > limit:
            raise ValueError(f"Unexpected size: {rel}")
        sink(chunk)

    store.read(rel, receive)


def verify_identity(store, meta):
    app, data = locations(meta["id"])
    for rel in (f"{app}/{NRO}", f"{data}/{GAMES[meta['game']][0]}"):
        digest = hashlib.sha256()
        fetch(store, rel, 128 * MIB, digest.update)
        if digest.hexdigest() != meta["files"][rel]:
            raise ValueError(f"Unexpected SD contents: {rel}")


def deploy(store, base, meta):
    token = meta["id"]
    app, data = locations(token)
    payload = base / "sd"
    files = {}
    for src in sorted(payload.rglob("*")):
        rel = src.relative_to(payload).as_posix()
        if src.is_symlink() or re.search(r"[\x00-\x1f\\:]", rel):
            raise ValueError("Unsafe payload entry")
        if src.is_file():
            if not rel.startswith((app + "/", data + "/")):
                raise ValueError("Unexpected payload directory")
            files[rel] = sha(src)
    if files != meta["files"]:
        raise ValueError("Local package changed after preparation")
    if not store.exists("switch/wine/registry/components-2.done"):
        raise ValueError("Complete Autorun setup on this SD card first")
    if store.exists("switch/wine/run-next.txt"):
        raise ValueError("A launcher task is pending. Finish it first.")
    ticket = app + "/request.txt"
    store.mkdir(app)
    store.mkdir(data)
    for src in sorted((payload / data).rglob("*")):
        if src.is_dir():
            store.mkdir(src.relative_to(payload).as_posix())
    for rel in files:
        if rel != ticket:
            store.put(rel, payload / rel)
    verify_identity(store, meta)
    store.put(ticket, payload / ticket)  # only arm a complete transfer


def collect(store, dest, meta):
    app, _ = locations(meta["id"])
    verify_identity(store, meta)
    if not store.exists(app + "/runtime.log"):
        raise ValueError("No hardware log for this run yet")
    claim = io.BytesIO()
    fetch(store, app + "/claimed.txt", 64, claim.write)
    expected = f"v1 {meta['id']} {meta['game']}\n".encode()
    if claim.getvalue() != expected:
        raise ValueError("Claim does not match the prepared request")
    dest.mkdir()
    for name, limit in (("runtime.log", 64 * MIB), ("before.jpg", MIB), ("after.jpg", MIB)):
        rel = app + "/" + name
        if name == "runtime.log" or store.exists(rel):
            with (dest / name).open("xb") as out:
                fetch(store, rel, limit, out.write)


def transfer(action, token, sd, ftp, result):
    base, meta = load_run(token)
    app, _ = locations(token)
    with connect(sd, ftp) as store:
        if action == "deploy":
            deploy(store, base, meta)
        elif action == "ready":
            if not store.exists(app + "/runtime.log"):
                return False
            log = io.BytesIO()
            fetch(store, app + "/runtime.log", 64 * MIB, log.write)
            return any(word in log.getvalue() for word in (b"[EXIT] closing this program;", b"[LAB] abort=",
                                                          b"[FAIL]", b"[EXIT] parked after runtime handoff"))
        else:
            if not re.fullmatch(r"read-[0-9a-f]{12}", result):
                raise ValueError("Invalid result directory")
            collect(store, base / result, meta)
    return True


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["deploy", "collect"])
    parser.add_argument("id")
    parser.add_argument("sd")
    parser.add_argument("result")
    args = parser.parse_args()
    try:
        transfer(args.action, args.id, args.sd, None, args.result)
    except (OSError, ValueError, KeyError) as exc:
        sys.exit(f"SD: {exc}")
