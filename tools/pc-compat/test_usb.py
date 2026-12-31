"""Exercise the real host protocol and receiver logic via pipes and temporary storage only."""
from contextlib import contextmanager
import hashlib
import os
from pathlib import Path
import select
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zlib

from PIL import Image, ImageDraw

import device
import device_io as io
import probe
import usb_lab as lab
from device_report import assess
from test_device import EVENTS, TOKEN as EVENT_TOKEN

HERE = Path(__file__).resolve().parent
TOKEN = "0123456789abcdef"
FAKE_EXE = b"MZ mines test fixture"
FAKE_NRO = bytes(16) + b"NRO0 [LAB] begin id= sdmc:/switch/autorun-usb.nro" + os.urandom(9000)


class Pipe:
    def __init__(self, process):
        self.proc = process

    def read(self, timeout):
        if not select.select([self.proc.stdout], [], [], min(timeout/1000, 10))[0]:
            raise TimeoutError("test receiver stalled")
        return self.proc.stdout.read(lab.PAGE)

    def write(self, data):
        self.proc.stdin.write(data)
        self.proc.stdin.flush()


class UsbTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        root = Path(temp.name)
        cls.receiver = root / "test-usb"
        game = ("mines.exe", hashlib.sha256(FAKE_EXE).hexdigest(), (0, 124, 162))
        with patch.object(lab, "USB", root), patch.object(lab, "KEY", root/"pair.key"), \
             patch.dict(io.GAMES, mines=game):
            lab.build_header()
            cls.secret = lab.key()
        subprocess.run(["clang", "-Wall", "-Wextra", "-Werror", "-Wno-deprecated-declarations",
                        "-I", root, HERE/"usb_lab.c", "-lcrypto", "-lz", "-o", cls.receiver], check=True)

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.sd = self.root / "sdmc:"
        self.wine = self.sd / "switch/wine"
        (self.wine/"drive_c").mkdir(parents=True)
        (self.wine/"registry").mkdir()
        (self.wine/"registry/components-2.done").touch()
        self.launches = self.root/"test-launches"
        self.package(TOKEN)

    def package(self, token):
        self.app, self.data = io.locations(token)
        self.base = self.root/token
        files = {self.app+"/"+io.NRO: FAKE_NRO, self.app+"/request.txt": f"v1 {token} mines\n".encode(),
                 self.data+"/mines.exe": FAKE_EXE, self.data+"/extra/file.bin": b"extra"}
        for rel, data in files.items():
            path = self.base/"sd"/rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        self.meta = dict(id=token, game="mines", files={k: hashlib.sha256(v).hexdigest() for k,v in files.items()})
        self.packed, self.size = lab.bundle(self.base, self.meta)

    @contextmanager
    def connection(self):
        proc = subprocess.Popen([self.receiver], cwd=self.root, stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        try:
            yield Pipe(proc)
        finally:
            proc.stdin.close()
            proc.stdout.close()
            try:
                self.assertEqual(proc.wait(5), 0)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
                raise

    def link(self, pipe):
        return lab.Link(pipe, self.secret, self.meta["id"])

    def launch(self):
        with self.connection() as pipe:
            self.link(pipe).upload("mines", True, self.packed, self.size)
        app = self.sd/self.app
        self.assertEqual((app/"usb.txt").read_bytes(), b"1\n")
        self.assertEqual((app/"box64.txt").read_bytes(), b"1\n")
        self.assertEqual((app/io.NRO).read_bytes(), FAKE_NRO)
        self.assertEqual((self.sd/self.data/"extra/file.bin").read_bytes(), b"extra")
        (app/"request.txt").rename(app/"claimed.txt")
        (app/"runtime.log").write_bytes(b"fixture\n")
        (app/"before.jpg").write_bytes(b"X"*lab.PAGE)
        (app/"after.jpg").write_bytes(b"Y"*(lab.PAGE+17))

    def test_repeat_reconnect_and_read_only_recovery(self):
        for token in (TOKEN, TOKEN[::-1]):
            if token != TOKEN:
                self.package(token)
            self.launch()
            with self.connection() as pipe:
                for _ in range(2):
                    dest = self.link(pipe).collect(self.base, self.meta)
                    for name, _ in lab.RESULTS:
                        self.assertEqual((dest/name).read_bytes(), (self.sd/self.app/name).read_bytes())
        self.assertEqual(self.launches.read_text().splitlines(),
                         [f"sdmc:/{io.locations(t)[0]}/{io.NRO}" for t in (TOKEN, TOKEN[::-1])])

    def test_unpaired_and_idle(self):
        with self.connection() as pipe:
            with self.assertRaises(ValueError):
                lab.Link(pipe, bytes(32), TOKEN)
        with self.connection() as pipe:
            link = self.link(pipe)
            link.send("IDLE")
            link.expect("IDLE")
        self.assertFalse((self.sd/self.app).exists())

    def test_netloader_install_once(self):
        folder = self.root / "usb"
        folder.mkdir()
        image = FAKE_NRO + b"install-" + self.secret
        digest = hashlib.sha256(image).hexdigest()
        (folder/"autorun-usb.nro").write_bytes(image)
        (folder/"pair.key").write_bytes(self.secret)
        (folder/"SHA256SUMS").write_text(digest + "  autorun-usb.nro\n")
        host = "192.168.1.50"
        with patch.object(probe, "OUT", self.root/"probe"), patch.object(probe.secrets, "token_hex", return_value=TOKEN), \
             patch.object(probe, "send_nro") as send, patch.object(probe.socket, "socket") as socket:
            sock = socket.return_value.__enter__.return_value
            sock.recv.side_effect = [b"wrong-id installed", (TOKEN + " installed").encode()]
            probe.install_usb(host)
            send.assert_called_once_with(host, f"autorun-usb-{TOKEN}.nro", image, ["install-"+TOKEN+digest])
            sock.send.assert_called_with(("ok-"+TOKEN).encode())
            (folder/"pair.key").write_bytes(bytes(32))
            with self.assertRaises(ValueError):
                probe.install_usb(host)
            send.assert_called_once()

    def test_duplicate_run_and_wrong_build(self):
        self.launch()
        with self.connection() as pipe:
            with self.assertRaisesRegex(ValueError, "already used"):
                self.link(pipe).upload("mines", False, self.packed, self.size)
            (self.sd/self.app/io.NRO).write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError, "build mismatch"):
                self.link(pipe).collect(self.base, self.meta)
        self.assertEqual(len(self.launches.read_text().splitlines()), 1)
        self.assertFalse(list(self.base.glob("read-*")))

    def test_disconnect_before_launch(self):
        with self.connection() as pipe:
            link = self.link(pipe)
            link.send("RUN", 0, 0, len(self.packed), self.size, digest=hashlib.sha256(self.packed).digest())
            link.expect("SEND")
            for pos in range(0, len(self.packed), lab.PAGE):
                pipe.write(self.packed[pos:pos+lab.PAGE].ljust(lab.PAGE, b"\0"))
            link.expect("CHECKED")
        self.assertFalse((self.sd/self.app/"request.txt").exists())
        self.assertFalse(self.launches.exists())

    def test_wrong_game_or_path(self):
        raw = zlib.decompress(self.packed)
        for i, bad in enumerate((raw.replace(FAKE_EXE, b"!"*len(FAKE_EXE)),
                                 raw.replace(b"extra/file.bin", b"../xx/file.bin"))):
            self.package(f"{i:016x}")
            with self.connection() as pipe, self.assertRaisesRegex(ValueError, "verification failed"):
                self.link(pipe).upload("mines", False, zlib.compress(bad), len(bad))
            self.assertFalse((self.sd/self.app/"request.txt").exists())
        self.assertFalse(self.launches.exists())

    def test_bad_lengths_or_digest(self):
        with self.connection() as pipe:
            link = self.link(pipe)
            link.send("RUN", 0, 0, lab.MAX_SIZE+1, 1)
            with self.assertRaisesRegex(ValueError, "invalid bundle"):
                link.expect("SEND")
            link = self.link(pipe)
            link.send("RUN", 0, 0, 1, 1)
            link.expect("SEND")
            pipe.write(bytes(lab.PAGE))
            with self.assertRaisesRegex(ValueError, "verification failed"):
                link.expect("CHECKED")
        self.assertFalse((self.sd/self.app).exists())

    def test_interrupted_result_is_not_published(self):
        self.launch()
        with self.connection() as pipe:
            link = self.link(pipe)
            read = pipe.read
            def corrupt(timeout):
                page = read(timeout)
                return bytes(lab.PAGE) if page.startswith(b"Y"*16) else page
            pipe.read = corrupt
            with self.assertRaisesRegex(ValueError, "Corrupt transfer"):
                link.collect(self.base, self.meta)
        self.assertFalse(list(self.base.glob("read-*")))
        with self.connection() as pipe:
            self.assertTrue(self.link(pipe).collect(self.base, self.meta).is_dir())
        self.assertEqual(len(self.launches.read_text().splitlines()), 1)

    def test_pending_task(self):
        (self.wine/"run-next.txt").touch()
        with self.connection() as pipe, self.assertRaisesRegex(ValueError, "queue"):
            self.link(pipe).upload("mines", False, self.packed, self.size)
        self.assertFalse((self.sd/self.app).exists())

    def test_repeat_stops_on_failed_verdict(self):
        with patch.object(sys, "argv", ["device.py", "run", "mines", "--usb", "--box64", "--repeat", "3"]), \
             patch.object(device, "usb_run", side_effect=[0, 1]) as run:
            self.assertEqual(device.main(), 1)
            self.assertEqual(run.call_count, 2)

    def test_mines_board_ignores_timer_and_lost_window(self):
        # Synthetic edges at the observed coordinates. No game or capture is needed.
        def screen(name, hidden):
            image = Image.new("L", (1280, 720), 0)
            draw = ImageDraw.Draw(image)
            for i in range(9):
                for j in range(9):
                    if (i,j) in hidden:
                        continue
                    x, y = 44+20*i, 82+20*j
                    draw.rectangle((x-10,y-10,x+9,y+9), fill=140)
                    draw.rectangle((x-10,y-10,x+7,y+7), fill=250)
                    draw.rectangle((x-8,y-8,x+7,y+7), fill=210)
            if name == "after":
                draw.rectangle((0,280,180,300), fill=200)
            image.save(self.base/(name+".jpg"), quality=90)
        events = (EVENTS.replace(EVENT_TOKEN, TOKEN).replace("game=cave","game=mines")
                  .replace("Doukutsu.exe","mines.exe").replace("key=90 x=0 y=0","key=0 x=124 y=162")
                  .replace("36 bits","39 bits"))
        (self.base/"runtime.log").write_text(events)
        self.meta.update(revision="test", transport="usb", action=[0,124,162])
        screen("before", set())
        for hidden, status in [(set(), "review"), ({(4,4)}, "review"), ({(4,4),(4,3)}, "observed"),
                               ({(i,j) for i in range(9) for j in range(9)}, "review")]:
            screen("after", hidden)
            verdict = assess(self.meta, self.base)
            self.assertEqual(verdict["status"], status, verdict)

    def test_no_replayed_launch_on_disconnect(self):
        with patch.object(lab, "load_run", return_value=(self.base,self.meta)), \
             patch.object(lab, "key", return_value=self.secret), patch.object(lab, "open_pipe"), \
             patch.object(lab, "Link") as link:
            link.return_value.upload.side_effect = ConnectionError("disconnected")
            with self.assertRaises(ConnectionError):
                lab.session("send", TOKEN)
            with self.assertRaises(FileExistsError):
                lab.session("send", TOKEN)
            link.return_value.upload.assert_called_once()


if __name__ == "__main__":
    unittest.main()
