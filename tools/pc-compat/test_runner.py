"""Fast checks for classification and failure reporting. No game or Docker required."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from inspect_game import classify, engine, machine
from run import cases, compare, game_info
from report import write_report


class RunnerTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.label = {"title": "Game"}
        self.result = {"frames": [{"windows": ["Game"], "spread": 220}],
                       "exit": None, "log": "", "inputs": ["z"], "changed": True}

    def test_machine(self):
        sample = self.root / "Game.exe"
        for cpu, magic, arch in [(0x14c, 0x10b, "x86"), (0x8664, 0x20b, "x64")]:
            sample.write_bytes(b"MZ" + bytes(58) + (64).to_bytes(4, "little") + b"PE\0\0" +
                               cpu.to_bytes(2, "little") + bytes(18) + magic.to_bytes(2, "little"))
            self.assertEqual(machine(sample), arch)
        sample.write_bytes(b"MZ")
        with self.assertRaises(ValueError):
            machine(sample)

    def test_engine(self):
        for filename, expected in [("DATA.XP3", "吉里吉里"), ("nscript.dat", "NScripter"),
                                   ("game.rgss3a", "RPG Maker VX Ace"), ("Data.wolf", "WOLF RPG Editor"),
                                   ("renpy", "Ren'Py"), ("UnityPlayer.dll", "Unity")]:
            sample = self.root / filename
            sample.touch()
            self.assertEqual(engine(self.root), expected)
            sample.unlink()

    def test_same_name_separate_ids(self):
        cfg = self.root / "sample.json"
        cfg.write_text('[{"id":"a","exe":"Game.exe"},{"id":"b","exe":"Game.exe"}]')
        self.assertEqual(len(cases(cfg, [])), 2)
        cfg.write_text('[{"id":"a"},{"id":"a"}]')
        with self.assertRaises(ValueError):
            cases(cfg, [])
        cfg.write_text('[{"id":"../a"}]')
        with self.assertRaises(ValueError):
            cases(cfg, [])

    def test_library_boundary(self):
        folder = self.root / "game"
        folder.mkdir()
        (self.root / "outer.exe").touch()
        with self.assertRaisesRegex(ValueError, "inside"):
            game_info({"folder": "game", "exe": "../outer.exe"}, self.root)

    def test_evidence(self):
        self.assertEqual(classify(self.result, self.label), "visible")
        self.result.update(log="0123:err:module:import_dll Library missing.dll (needed by test) not found")
        self.assertEqual(classify(self.result, self.label), "dependency")
        self.assertEqual(self.result["missing_dlls"], ["missing.dll"])
        self.result.update(log="wine: Call to unimplemented function demo.dll.Foo, aborting")
        self.assertEqual(classify(self.result, self.label), "dependency")
        self.assertEqual(self.result["missing_apis"], ["demo.dll.Foo"])
        self.result.update(log="warn:module:import_dll No implementation for foo.dll.Bar imported from x")
        self.assertEqual(classify(self.result, self.label), "visible")
        self.assertEqual(self.result["stub_imports"], ["foo.dll.Bar"])

    def test_no_false_success(self):
        for state, want in [({"exit": 0}, "exited"), ({"exit": 7}, "crash"),
                            ({"frames": [{"windows": ["Other"], "spread": 255}]}, "wrong_title"),
                            ({"frames": [{"windows": ["Game"], "spread": 0}]}, "no_display"),
                            ({"frames": [{"windows": ["Runtime Error"], "spread": 255}]}, "dialog"),
                            ({"changed": False}, "unchanged")]:
            self.assertEqual(classify(dict(self.result, **state), dict(self.label, expect_change=True)), want)

    def test_regression(self):
        base = {"games": [dict(id="a", status="visible")], "host": [dict(id="h", status="pass")]}
        new = {"games": [dict(id="a", status="crash")], "host": []}
        self.assertEqual([d["regression"] for d in compare(base, new)], [True, True])
        self.assertEqual(compare(base, base), [])

    def test_report_escapes_output(self):
        out = self.root / "results"
        out.mkdir()
        row = dict(id="a", name="=<script>", status="infra", frames=[])
        write_report(out, dict(date="test", revision="abc", dirty=False, games=[row], host=[], changes=[]))
        self.assertNotIn("<script>", (out / "index.html").read_text())
        self.assertIn("'=<script>", (out / "games.csv").read_text())
        self.assertEqual(json.loads((out / "results.json").read_text())["games"][0], row)


if __name__ == "__main__":
    unittest.main()
