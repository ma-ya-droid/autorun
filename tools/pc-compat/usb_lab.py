"""Wire protocol for the paired Autorun Lab receiver. USB is opened only on Windows."""
import argparse
from contextlib import contextmanager
import hashlib
import hmac
import secrets
import struct
import subprocess
import sys
import time
import zlib

from device_io import GAMES, MIB, NRO, ROOT, load_run, locations
from make_bundle import validate

USB = ROOT.parent / "usb"
KEY = USB / "pair.key"
PAGE = 4096
HEADER = struct.Struct("<8s8s16s4I32s")
MAGIC = b"ARLAB001"
EMPTY = bytes(32)
GAME_IDS = ("mines", "cave", "question")
RESULTS = (("claimed.txt", 64), ("runtime.log", 64*MIB), ("before.jpg", MIB), ("after.jpg", MIB))
MAX_SIZE = 256*MIB


def key():
    data = KEY.read_bytes()
    if len(data) != 32:
        raise ValueError("Invalid pairing key. Use the original out/usb directory.")
    return data


def build_header():
    """Only the local, ignored receiver build and PC know this key."""
    USB.mkdir(parents=True, exist_ok=True)
    if not KEY.exists():
        with KEY.open("xb") as f:
            f.write(secrets.token_bytes(32))

    def array(data):
        return "{" + ",".join(map(str, data)) + "}"

    with (USB / "pair.h").open("w", encoding="ascii") as f:
        print("static const unsigned char pair_key[32] =", array(key()) + ";", file=f)
        print("static const struct game games[] = {", file=f)
        for name in GAME_IDS:
            exe, digest, _ = GAMES[name]
            print('    {"%s", "%s", %s},' % (name, exe, array(bytes.fromhex(digest))), file=f)
        print("};", file=f)


def bundle(base, meta):
    """First entry is the only permitted NRO. Remaining paths are relative to the fresh game directory."""
    app, data = locations(meta["id"])
    paths = meta["files"]
    nro = app + "/" + NRO
    ticket = app + "/request.txt"
    expected = f"v1 {meta['id']} {meta['game']}\n".encode()
    if paths.get(ticket) != hashlib.sha256(expected).hexdigest():
        raise ValueError("Invalid test ticket")
    raw = bytearray()
    seen = set()
    for rel in [nro] + sorted(set(paths) - {nro, ticket}):
        if rel != nro and not rel.startswith(data + "/"):
            raise ValueError("Unexpected file outside the game directory")
        name = NRO if rel == nro else rel[len(data)+1:]
        validate(name)
        if name.casefold() in seen:
            raise ValueError("Case-insensitive name collision")
        seen.add(name.casefold())
        root = base / "sd"
        path = root / rel
        if not path.resolve().is_relative_to(root.resolve()) or path.is_symlink():
            raise ValueError("Unsafe local file")
        size = path.stat().st_size
        if size > 64*MIB or len(raw) + 8 + len(name) + size > MAX_SIZE:
            raise ValueError("USB package too large")
        content = path.read_bytes()
        if hashlib.sha256(content).hexdigest() != paths[rel]:
            raise ValueError("File changed after preparation: " + name)
        if rel == nro and (content[16:20] != b"NRO0" or b"[LAB] begin id=" not in content or
                           b"sdmc:/switch/autorun-usb.nro" not in content):
            raise ValueError("Rebuild the USB-aware test runtime with pc.cmd build lab")
        raw.extend(struct.pack("<II", len(name), len(content)))
        raw.extend(name.encode("ascii"))
        raw.extend(content)
    packed = zlib.compress(raw, 3)
    if len(packed) > MAX_SIZE:
        raise ValueError("Compressed USB package too large")
    return packed, len(raw)


class Link:
    def __init__(self, pipe, secret, token, record=None):
        locations(token)
        self.pipe = pipe
        self.key = secret
        self.token = token.encode("ascii")
        self.nonce = EMPTY
        self.record = record
        challenge = secrets.token_bytes(32)
        self.send("PING", digest=challenge)
        _, nonce = self.expect("PONG", salt=challenge)
        if nonce == EMPTY:
            raise ValueError("Empty receiver challenge")
        self.nonce = nonce

    def send(self, command, *args, digest=EMPTY):
        head = HEADER.pack(MAGIC, command.encode(), self.token, *args, *([0]*(4-len(args))), digest)
        tag = hmac.digest(self.key, self.nonce + head, "sha256")
        self.pipe.write((head + tag).ljust(PAGE, b"\0"))

    def expect(self, command, salt=None, timeout=10000):
        frame = self.pipe.read(timeout)
        head = frame[:HEADER.size]
        tag = hmac.digest(self.key, (self.nonce if salt is None else salt) + head, "sha256")
        if len(frame) != PAGE or not hmac.compare_digest(frame[HEADER.size:HEADER.size+32], tag):
            raise ValueError("Unpaired or incomplete response from USB receiver")
        magic, op, token, *fields, digest = HEADER.unpack(head)
        if magic != MAGIC or token != self.token:
            raise ValueError("USB protocol or run ID mismatch")
        op = op.rstrip(b"\0")
        if op == b"ERROR":
            raise ValueError("Receiver refused: " + digest.rstrip(b"\0").decode("ascii", "replace"))
        if op != command.encode():
            raise ValueError(f"Expected {command}, received {op!r}")
        if self.record:
            self.record(command if command != "FILE" else f"FILE {fields[0]} {fields[1]}")
        return fields, digest

    def upload(self, game, box64, packed, size):
        self.send("RUN", GAME_IDS.index(game), int(box64), len(packed), size,
                  digest=hashlib.sha256(packed).digest())
        self.expect("SEND")
        print("Sending", len(packed), "bytes", flush=True)
        for pos in range(0, len(packed), PAGE):
            self.pipe.write(packed[pos:pos+PAGE].ljust(PAGE, b"\0"))
        self.expect("CHECKED", timeout=120000)
        # The remote has verified the files but not yet created the single-use ticket.
        if self.record:
            self.record("Requesting launch")
        self.send("LAUNCH")
        self.expect("STARTED")
        print("Launch accepted. Waiting for USB to reconnect.", flush=True)

    def collect(self, base, meta):
        app, _ = locations(meta["id"])
        self.send("READ", GAME_IDS.index(meta["game"]), digest=bytes.fromhex(meta["files"][app+"/"+NRO]))
        name = "read-" + secrets.token_hex(6)
        temp = base / (".partial-" + name)
        temp.mkdir()
        for number, (filename, limit) in enumerate(RESULTS):
            (index, size, _, _), digest = self.expect("FILE", timeout=45000)
            if index != number or size > limit or (number < 2 and not size):
                raise ValueError("Unexpected result size or file index")
            if not size:
                continue
            actual = hashlib.sha256()
            with (temp / filename).open("xb") as f:
                for pos in range(0, size, PAGE):
                    frame = self.pipe.read(10000)
                    if len(frame) != PAGE:
                        raise OSError("Incomplete result frame")
                    data = frame[:min(PAGE, size-pos)]
                    actual.update(data)
                    f.write(data)
            if actual.digest() != digest:
                raise ValueError("Corrupt transfer: " + filename)
            if number == 0 and (temp / filename).read_bytes() != f"v1 {meta['id']} {meta['game']}\n".encode():
                raise ValueError("Wrong game or claim")
        self.send("ACK")
        self.expect("DONE")
        temp.rename(base / name)
        return base / name


class Bulk:
    def __init__(self, rx, tx):
        self.rx = rx
        self.tx = tx

    def read(self, timeout):
        return bytes(self.rx.read(PAGE, timeout=timeout))

    def write(self, frame):
        if len(frame) != PAGE or self.tx.write(frame, timeout=10000) != PAGE:
            raise OSError("Incomplete USB write")


@contextmanager
def open_pipe():
    import libusb_package
    import usb.core
    import usb.util
    backend = libusb_package.get_libusb1_backend()
    if backend is None:
        raise ValueError("Missing libusb backend. Run pc.cmd build usb")
    devices = list(usb.core.find(find_all=True, idVendor=0x057e, idProduct=0x3000, backend=backend))
    if not devices:
        raise ConnectionError("Receiver not visible. Check USB data cable, receiver and Windows driver.")
    if len(devices) != 1:
        raise ValueError("Multiple Switch USB devices. Connect only the lab device.")
    dev = devices[0]
    claimed = False
    try:
        interfaces = list(dev.get_active_configuration())
        if len(interfaces) != 1 or (interfaces[0].bInterfaceClass, interfaces[0].bInterfaceSubClass,
                                    interfaces[0].bInterfaceProtocol) != (0xff, 0x41, 0x55):
            raise ValueError("Different USB application. No data sent.")
        interface = interfaces[0]
        endpoints = {usb.util.endpoint_direction(e.bEndpointAddress): e for e in interface
                     if usb.util.endpoint_type(e.bmAttributes) == usb.util.ENDPOINT_TYPE_BULK}
        if len(endpoints) != 2 or interface.bNumEndpoints != 2:
            raise ValueError("Wrong endpoint layout")
        usb.util.claim_interface(dev, interface.bInterfaceNumber)
        claimed = True
        yield Bulk(endpoints[usb.util.ENDPOINT_IN], endpoints[usb.util.ENDPOINT_OUT])
    finally:
        try:
            if claimed:
                usb.util.release_interface(dev, interface.bInterfaceNumber)
        except usb.core.USBError:
            pass  # Windows may already have removed the receiver on launch.
        usb.util.dispose_resources(dev)


def probe():
    with open_pipe() as pipe:
        link = Link(pipe, key(), secrets.token_hex(8))
        link.send("IDLE")
        link.expect("IDLE")
    print("Paired Autorun USB receiver ready")


def session(mode, token, box64=False):
    base, meta = load_run(token)
    secret = key()
    def record(event):
        with (base / "usb.log").open("a", encoding="utf-8") as f:
            print(time.strftime("%Y-%m-%dT%H:%M:%S%z"), event, file=f)
    record(mode)
    try:
        return exchange(mode, token, base, meta, secret, box64, record)
    except (OSError, ValueError) as exc:
        record(f"Stopped: {exc}")
        raise


def exchange(mode, token, base, meta, secret, box64, record):
    if mode == "send":
        packed, size = bundle(base, meta)
        with open_pipe() as pipe:
            link = Link(pipe, secret, token, record)
            with (base / "usb-started.txt").open("x") as f:
                f.write(f"{time.time()} box64={int(box64)}\n")
            link.upload(meta["game"], box64, packed, size)
        time.sleep(2)
    deadline = time.monotonic() + (240 if mode == "send" else 8)
    while True:
        connected = False
        try:
            with open_pipe() as pipe:
                link = Link(pipe, secret, token, record)
                connected = True
                return link.collect(base, meta)
        except OSError as exc:
            # Never retransmit RUN or LAUNCH. Only retry discovery before a read.
            if connected or time.monotonic() >= deadline:
                raise TimeoutError(f"No complete USB result: {exc}") from exc
            time.sleep(1)


def windows_status():
    """Show only matching PnP driver state, even if libusb cannot open the device."""
    if sys.platform != "win32":
        return
    try:
        subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
                        """$dev = Get-CimInstance Win32_PnPEntity -Filter "PNPDeviceID LIKE 'USB%VID_057E&PID_3000%'"
if ($dev) { $dev | Select-Object Service, Status, ConfigManagerErrorCode | Format-Table }
else { Write-Output 'No matching connected Windows USB device.' }"""], timeout=12)
    except (OSError, subprocess.TimeoutExpired):
        print("USB driver status unavailable", file=sys.stderr)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("header", "probe", "send", "recover"))
    parser.add_argument("id", nargs="?")
    parser.add_argument("--box64", action="store_true")
    args = parser.parse_args()
    if args.action in ("send", "recover") and not args.id:
        parser.error("run ID required")
    try:
        if args.action == "header":
            build_header()
        elif args.action == "probe":
            probe()
        else:
            print(session(args.action, args.id, args.box64))
    except (OSError, ValueError, ImportError, KeyError) as exc:
        print("USB:", exc, file=sys.stderr)
        if args.action == "probe":
            windows_status()
        if args.id:
            print("Check the console. To collect without relaunching: pc.cmd device recover",
                  args.id, "--usb", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
