"""Single-host nxlink transport. No discovery, no listening socket on the PC."""
import hashlib
import json
from pathlib import Path
import secrets
import socket
import struct
import sys
import time
import zlib

from device_io import endpoint

OUT = Path(__file__).resolve().parent / "out/probe"


def send_nro(host, path, data, args=()):
    """Equivalent to nxlink -a <host> -p <path> <nro> [--args ...]."""
    if data[16:20] != b"NRO0":
        raise ValueError("Missing NRO header")
    name = path.encode("ascii")
    params = b"".join(a.encode("ascii") + b"\0" for a in args)
    with socket.create_connection((host, 28280), timeout=8) as tcp:
        tcp.settimeout(45)
        with tcp.makefile("rb") as stream:
            def check():
                reply = stream.read(4)
                if reply != bytes(4):
                    raise OSError(f"NetLoader refused transfer: {reply!r}")

            tcp.sendall(struct.pack("<I", len(name)) + name + struct.pack("<I", len(data)))
            check()
            packed = zlib.compress(data, 4)
            for start in range(0, len(packed), 16384):
                chunk = packed[start:start + 16384]
                tcp.sendall(struct.pack("<I", len(chunk)) + chunk)
            check()
            tcp.sendall(struct.pack("<I", len(params)) + params)
            print(f"NetLoader received {name.decode()} ({len(data)} bytes)", flush=True)


def install_usb(host):
    if endpoint(host)[0] != host:
        raise ValueError("Specify an IPv4 address without a port")
    folder = OUT.parent / "usb"
    data = (folder / "autorun-usb.nro").read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    key = (folder / "pair.key").read_bytes()
    if (digest != (folder / "SHA256SUMS").read_text().split()[0] or len(key) != 32
            or key not in data or b"install-" not in data):
        raise ValueError("Rebuild the paired receiver with pc.cmd build usb")
    token = secrets.token_hex(8)
    send_nro(host, f"autorun-usb-{token}.nro", data, ["install-" + token + digest])
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.settimeout(.5)
        sock.connect((host, 28772))
        end = time.monotonic() + 25
        while time.monotonic() < end:
            try:
                sock.send(token.encode())
                msg = sock.recv(128)
            except (TimeoutError, ConnectionResetError, ConnectionRefusedError):
                time.sleep(.2)
                continue
            if not msg.startswith((token+" ").encode()):
                continue
            sock.send(("ok-" + token).encode())
            status = msg[17:].decode("ascii")
            record = dict(id=token, status=status, sha256=digest)
            (folder / f"install-{token}.json").write_text(json.dumps(record))
            if status not in ("installed", "already verified"):
                raise ValueError(status)
            print("SD readback:", status, digest, flush=True)
            return
    raise TimeoutError("SD reply missing. Check usb-status before retrying.")


def probe(host):
    if endpoint(host)[0] != host:
        raise ValueError("Specify an IPv4 address without a port")
    data = (OUT / "probe.nro").read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    if digest != (OUT / "SHA256SUMS").read_text().split()[0]:
        raise ValueError("Rebuild the probe")
    token = secrets.token_hex(8)
    send_nro(host, f"autorun-check-{token}.nro", data, [token])
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.settimeout(.6)
        sock.connect((host, 28772))
        end = time.monotonic() + 46
        while time.monotonic() < end:
            try:
                sock.send(token.encode())
                record = json.loads(sock.recv(1024))
            except (TimeoutError, ConnectionResetError, ConnectionRefusedError, ValueError):
                time.sleep(.2)
                continue
            if not isinstance(record, dict) or record.get("id") != token:
                continue
            if not all(type(record.get(k)) is int for k in ("app", "bits", "runtime", "setup",
                       "manifest", "x86", "x64", "queue", "capture_rc", "capture_bytes")):
                raise ValueError("Unexpected probe data")
            result = json.dumps(dict(report=record, nro_sha256=digest), indent=2)
            with (OUT / f"{token}.json").open("x", encoding="utf-8") as f:
                f.write(result + "\n")
            print(result, flush=True)
            sock.send(("ok-" + token).encode())
            return
    raise TimeoutError("No device reply. Check the screen. Press + to close the probe.")


if __name__ == "__main__":
    try:
        if sys.argv[1] == "usb-install":
            install_usb(sys.argv[2])
        else:
            probe(sys.argv[1])
    except (ValueError, OSError, IndexError) as exc:
        sys.exit(f"Probe: {exc}")
