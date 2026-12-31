"""Windows-side client for a fixed, single-run bundle. No FTP or background module."""
import argparse
import hashlib
import json
import secrets
import socket
import struct
import time

from device_io import ROOT, endpoint, load_run
from probe import send_nro


def read_results(stream, base, meta):
    dest = base / ("read-" + secrets.token_hex(6))
    dest.mkdir()
    for name, limit in [("setup.log", 64 << 20), ("runtime.log", 64 << 20),
                        ("before.jpg", 1 << 20), ("after.jpg", 1 << 20), ("claimed.txt", 64)]:
        count, = struct.unpack("<I", stream.read(4))
        if count > limit:
            raise ValueError("Bad result size")
        if count:
            data = stream.read(count)
            if len(data) != count:
                raise IOError("Incomplete result")
            (dest / name).write_bytes(data)
            print("Received", name, len(data), flush=True)
    if stream.readline(80).strip() != b"DONE":
        raise IOError("Unconfirmed transfer")
    print(dest, flush=True)
    if (dest / "setup.log").exists() and not (dest / "runtime.log").exists():
        return dest.name  # a failed setup is diagnostic evidence, never game success
    expected = f"v1 {meta['id']} {meta['game']}\n".encode()
    if not (dest / "claimed.txt").is_file() or (dest / "claimed.txt").read_bytes() != expected:
        raise ValueError("The test did not start. Inspect setup.log.")
    return dest.name


def session(host, token, command):
    if endpoint(host)[0] != host:
        raise ValueError("Specify the console's IPv4 address without a port")
    base, meta = load_run(token)
    folder = base / "transfer"
    info = json.loads((folder / "info.json").read_text())
    nro = (folder / "relay.nro").read_bytes()
    if info["id"] != token or hashlib.sha256(nro).hexdigest() != (folder / "SHA256SUMS").read_text().split()[0]:
        raise ValueError("Check the per-run manifest and NRO")
    blobs = [folder / "session.bin"]
    if info["fresh"]:
        blobs.insert(0, ROOT.parent / "probe/bundle/common.bin")
    if command == "send":
        if sum(p.stat().st_size for p in blobs) != info["total"]:
            raise ValueError("Size mismatch")
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect((host, 28280))
            if sock.getsockname()[0] != info["pc"]:
                raise ValueError("Rebuild the manifest for the current local address")
        with (folder / "started.txt").open("x") as f:
            f.write(str(time.time()))
        send_nro(host, f"autorun-deploy-{token}.nro", nro)
    elif command == "recover":
        send_nro(host, f"autorun-read-{secrets.token_hex(8)}.nro", nro, ["collect"])
    launch = False
    deadline = time.monotonic() + (200 if command == "wait" else 80)
    while time.monotonic() < deadline:
        try:
            tcp = socket.create_connection((host, 28772), timeout=2)
        except OSError:
            time.sleep(.75)
            continue
        with tcp, tcp.makefile("rb") as stream:
            tcp.settimeout(90)
            tcp.sendall(token.encode())
            line = stream.readline(512).strip()
            if line == b"RESULT":
                result = read_results(stream, base, meta)
                try:
                    tcp.sendall(b"OK")
                except OSError:
                    pass  # earlier collectors closed immediately after DONE
                return result
            if line != b"READY" or launch or command != "send":
                raise OSError(f"Unexpected device response: {line!r}")
            print("Device ready. Sending", info["total"], "bytes", flush=True)
            start = time.monotonic()
            sent, next_report = 0, 10 << 20
            try:
                for path in blobs:
                    with path.open("rb") as src:
                        while block := src.read(256 * 1024):
                            tcp.sendall(block)
                            sent += len(block)
                            if sent >= next_report:
                                print(sent >> 20, "MiB sent in", int(time.monotonic()-start), "s", flush=True)
                                next_report += 10 << 20
            except OSError as exc:
                print("Transfer interrupted:", exc, flush=True)
            while True:
                line = stream.readline(512).strip()
                if not line:
                    raise OSError("Console closed before launch")
                print(line.decode("ascii", "replace"), flush=True)
                if line.startswith(b"ERROR"):
                    raise OSError("Console stopped staging")
                if line == b"LAUNCH":
                    launch = True
                    deadline = time.monotonic() + 240
                    time.sleep(4)
                    break
    raise TimeoutError("No result received. Inspect the console and use recover after reopening NetLoader.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=("send", "wait", "recover", "address"))
    parser.add_argument("id")
    parser.add_argument("host")
    args = parser.parse_args()
    if args.command == "address":
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect((endpoint(args.host)[0], 28280))
            print(sock.getsockname()[0])
    else:
        session(args.host, args.id, args.command)
