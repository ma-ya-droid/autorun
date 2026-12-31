"""All console evidence here is synthetic and lives in temporary directories."""
from pathlib import Path
from io import BytesIO
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image, ImageDraw

import device
import device_io as io
import direct
import make_bundle
from device_report import assess, report

TOKEN = "abcdef0123456789"
APP, DATA = io.locations(TOKEN)
HERE = Path(__file__).resolve().parent
EVENTS = f"""[BUILD] nx-test from sdmc:/{APP}/{io.NRO} (address space 36 bits)
[LAB] begin id={TOKEN} game=cave
[TARGET] starting Doukutsu.exe
[TARGET] sdmc:/{DATA}/Doukutsu.exe
[CPU] FEX-2612.1
[LAB] before frames=12 ms=15100
[LAB] capture=before rc=00000000 saved=1
[LAB] sampled key=90 x=0 y=0
[LAB] after frames=32 ms=19700
[LAB] capture=after rc=00000000 saved=1
[LAB] end id={TOKEN} completed=1
[QUIT] device lab; ending 5 threads to return to the launcher
[LAB] closed id={TOKEN} lent=0
[EXIT] closing this program; the console goes back to the menu
"""


class HardwareTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.tmp = Path(temp.name)
        self.base = self.tmp / "package"
        self.sd = self.tmp / "card"
        self.dest = self.tmp / "observation"
        (self.sd / "switch/wine/drive_c").mkdir(parents=True)
        (self.sd / "switch/wine/registry").mkdir()
        (self.sd / "switch/wine/registry/components-2.done").touch()
        self.store = io.Card(self.sd)
        self.app = self.sd / APP
        payload = self.base / "sd"
        (payload / APP).mkdir(parents=True)
        (payload / DATA).mkdir(parents=True)
        (payload / APP / io.NRO).write_bytes(b"NRO mock")
        (payload / DATA / "Doukutsu.exe").write_bytes(b"MZ mock")
        (payload / APP / "request.txt").write_bytes(f"v1 {TOKEN} cave\n".encode())
        self.meta = dict(id=TOKEN, revision="test", name="mock <test>", game="cave", files={
            p.relative_to(payload).as_posix(): io.sha(p) for p in payload.rglob("*") if p.is_file()
        })

    def simulate(self):
        io.deploy(self.store, self.base, self.meta)
        (self.app / "request.txt").rename(self.app / "claimed.txt")
        (self.app / "runtime.log").write_text(EVENTS)
        for offset, name in [(0, "before"), (100, "after")]:
            frame = Image.new("RGB", (320, 180), "black")
            ImageDraw.Draw(frame).rectangle([offset, 0, offset + 50, 100], fill="white")
            frame.save(self.app / (name + ".jpg"))
        io.collect(self.store, self.dest, self.meta)

    def test_runtime_c(self):
        subprocess.run(["clang", "-Wall", "-Wextra", "-Werror", HERE / "test_lab.c", "-o", "test"],
                       check=True, cwd=self.tmp)
        subprocess.run(["./test"], check=True, cwd=self.tmp)

    def test_full_card_round_trip(self):
        self.simulate()
        with patch("builtins.print"):
            self.assertEqual(report(self.meta, self.dest)["status"], "observed")
        self.assertIn("&lt;test&gt;", (self.dest / "index.html").read_text())
        self.assertFalse((self.sd / "switch/wine/wine-nx-runtime.nro").exists())
        with self.assertRaises(FileExistsError):
            io.deploy(self.store, self.base, self.meta)
        self.assertEqual((self.app / "runtime.log").read_text(), EVENTS)

    def test_bad_id_or_ip(self):
        for bad in ("../backup", "0000", TOKEN + "0", TOKEN.upper()):
            with self.assertRaises(ValueError):
                io.locations(bad)
        for bad in ("127.0.0.1", "8.8.8.8", "localhost", "10.2.3.4:65536"):
            with self.assertRaises(ValueError):
                io.endpoint(bad)
        self.assertEqual(io.endpoint("192.168.1.2"), ("192.168.1.2", 5000))

    def test_direct_bundle_validation(self):
        for name in ("../escape", "app/../x", "/outside", "app\\file", "sdmc:/x", 'a"b', "a\nb", "a//b"):
            with self.assertRaises(ValueError):
                make_bundle.validate(name)
        with self.assertRaises(ValueError):
            make_bundle.encode(("app/file", b"changed", "a" * 64))

    def test_direct_collection(self):
        self.simulate()
        def block(data):
            return struct.pack("<I", len(data)) + data
        claim = (self.app / "claimed.txt").read_bytes()
        payload = b"".join(block(data) for data in (
            b"", EVENTS.encode(), (self.dest / "before.jpg").read_bytes(),
            (self.dest / "after.jpg").read_bytes(), claim)) + b"DONE\n"
        with patch("builtins.print"):
            name = direct.read_results(BytesIO(payload), self.base, self.meta)
            self.assertEqual(assess(self.meta, self.base / name)["status"], "observed")
            with self.assertRaises(ValueError):
                direct.read_results(BytesIO(payload.replace(claim, b"x" * len(claim))), self.base, self.meta)
            with self.assertRaises(ValueError):
                direct.read_results(BytesIO(struct.pack("<I", 1 << 30)), self.base, self.meta)

    def test_progress_and_setup(self):
        self.simulate()
        data = EVENTS + "[PROGRESS] 10s reads=1 frames=11 heap_used_mb=65 heap_free_mb=2334\n"
        (self.dest / "runtime.log").write_text(data)
        (self.dest / "setup.log").write_text("[FAIL] no setup\n")
        observed = assess(self.meta, self.dest)
        self.assertEqual(observed["progress"][0]["heap_used_mb"], 65)
        self.assertEqual(observed["status"], "review")
        self.assertFalse(observed["setup_ok"])

    def test_setup_failure_never_counts_as_gameplay(self):
        self.dest.mkdir()
        data = EVENTS.split("[LAB] before")[0].replace(
            f"{DATA}/Doukutsu.exe", "switch/wine/drive_c/windows/autorun-setup.exe")
        data += "[EXC] fault 1 code=0xc000001d\n[STALL] no frame drawn for 20 s\n"
        (self.dest / "setup.log").write_text(data)
        observed = assess(self.meta, self.dest)
        self.assertEqual(observed["phase"], "setup")
        self.assertEqual(observed["exceptions"], ["0xc000001d"])
        self.assertEqual(observed["status"], "setup_stalled")

    def test_wrong_card(self):
        (self.sd / "switch/wine/run-next.txt").touch()
        with self.assertRaises(ValueError):
            io.deploy(self.store, self.base, self.meta)
        self.assertFalse(self.app.exists())

    def test_transfer_fault_never_arms(self):
        with patch.object(io, "verify_identity", side_effect=ValueError("bad upload")):
            with self.assertRaises(ValueError):
                io.deploy(self.store, self.base, self.meta)
        self.assertFalse((self.app / "request.txt").exists())

    def test_replaced_binary_and_stale_claim(self):
        self.simulate()
        claim = self.app / "claimed.txt"
        claim.write_bytes(b"stale")
        with self.assertRaises(ValueError):
            io.collect(self.store, self.tmp / "copy", self.meta)
        (self.app / io.NRO).write_bytes(b"different")
        with self.assertRaisesRegex(ValueError, "contents"):
            io.collect(self.store, self.tmp / "copy", self.meta)

    def test_log_contract(self):
        self.simulate()
        for status, old, new in [
            ("mismatch", TOKEN, "0" * 16),
            ("mismatch", "Doukutsu.exe", "stray.exe"),
            ("failed", "[CPU]", "[FAIL]"),
            ("aborted", "before frames", "abort=timeout frames"),
            ("incomplete", "key=90", "key=91"),
            ("incomplete", "lent=0", "lent=1"),
            ("incomplete", "[LAB] closed", "[other] closed"),
            ("incomplete", "[QUIT]", "[other]"),
            ("review", "frames=32", "frames=12"),
            ("review", "saved=1", "saved=0"),
            ("review", "[CPU]", "[STALL]"),
        ]:
            with self.subTest(status=status, field=old):
                (self.dest / "runtime.log").write_text(EVENTS.replace(old, new))
                self.assertEqual(assess(self.meta, self.dest)["status"], status)

    def test_ntstatus_and_setup_errors(self):
        self.simulate()
        (self.dest / "runtime.log").write_text(EVENTS + "[EXIT] NtTerminateProcess(self) exit_code=0xc0000018\n")
        self.assertEqual(assess(self.meta, self.dest)["status"], "address_conflict")
        (self.dest / "runtime.log").unlink()
        data = EVENTS.split("[LAB] before")[0].replace(
            f"{DATA}/Doukutsu.exe", "switch/wine/drive_c/windows/autorun-setup.exe")
        data += "[AUTORUN SETUP] register msdmo.dll: has no DllRegisterServer, error 0x0000007f\n"
        (self.dest / "setup.log").write_text(data)
        self.assertEqual(assess(self.meta, self.dest)["status"], "setup_failed")

    def test_unusable_images(self):
        self.simulate()
        after = self.dest / "after.jpg"
        shutil.copyfile(self.dest / "before.jpg", after)
        self.assertEqual(assess(self.meta, self.dest)["status"], "review")
        Image.new("RGB", (320, 180), "black").save(after)
        self.assertEqual(assess(self.meta, self.dest)["status"], "review")
        after.write_bytes(b"corrupt")
        self.assertEqual(assess(self.meta, self.dest)["status"], "review")
        after.unlink()
        self.assertEqual(assess(self.meta, self.dest)["status"], "review")

    def test_cycle_and_opt_in_review(self):
        self.simulate()
        evidence = self.tmp / "read-abcdef001122"
        self.dest.rename(evidence)
        argv = ["device.py", "cycle", "cave", "--ftp", "192.168.1.50:5000"]
        with (patch.object(sys, "argv", argv), patch("builtins.print"),
              patch.object(device, "prepare", return_value=TOKEN),
              patch.object(io, "load_run", return_value=(self.tmp, self.meta)),
              patch.object(io, "transfer", return_value=True), patch.object(device, "launch"),
              patch.object(device.time, "sleep"), patch.object(shutil, "which", return_value="codex.exe"),
              patch.object(device.secrets, "token_hex", return_value="abcdef001122"),
              patch.object(subprocess, "run") as run):
            self.assertEqual(device.main(), 0)
            self.assertEqual([call.args[0][2:] for call in run.call_args_list],
                             [["doctor"], ["compare"], ["build", "lab"]])
            argv.append("--codex")
            self.assertEqual(device.main(), 0)
            cmd = run.call_args.args[0]
            self.assertEqual(cmd.count("-i"), 2)
            self.assertIn("read-only", cmd)
            self.assertIn("--no-subagents", cmd)
            (evidence / "after.jpg").unlink()
            run.reset_mock()
            self.assertEqual(device.main(), 1)
            self.assertEqual(run.call_count, 3)  # no Codex call without both images
