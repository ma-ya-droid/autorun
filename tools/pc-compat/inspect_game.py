"""Static game detection and classification of runtime evidence. No game execution."""
import re
import struct


def machine(exe):
    with exe.open("rb") as stream:
        if stream.read(2) != b"MZ":
            raise ValueError("Missing MZ header")
        stream.seek(60)
        start = int.from_bytes(stream.read(4), "little")
        stream.seek(start)
        data = stream.read(26)
    if len(data) != 26 or data[:4] != b"PE\0\0":
        raise ValueError("Invalid PE header")
    cpu, magic = struct.unpack_from("<H18xH", data, 4)
    kinds = {(0x14c, 0x10b): "x86", (0x8664, 0x20b): "x64", (0xaa64, 0x20b): "ARM64"}
    return kinds.get((cpu, magic), f"unknown-{cpu:x}")


def engine(folder):
    names = {f.name.casefold() for f in folder.iterdir()}
    for label, markers in [
        ("Ren'Py", {"renpy", "renpy.exe"}),
        ("Unity", {"unityplayer.dll"}),
        ("RPG Maker XP", {"game.rxproj", "game.rgssad"}),
        ("RPG Maker VX", {"game.rvproj", "game.rgss2a"}),
        ("RPG Maker VX Ace", {"game.rvproj2", "game.rgss3a"}),
        ("WOLF RPG Editor", {"game.wolf", "data.wolf", "wolf rpg editor.exe"}),
        ("NScripter", {"nscript.dat", "nscr_sec.dat", "onscripter.exe", "arc.nsa"}),
        ("吉里吉里", {"krkr.exe", "krkrz.exe", "data.xp3"}),
        ("ティラノスクリプト", {"tyrano", "tyranoscript.exe"}),
    ]:
        if names & markers:
            return label
    for js in (folder / "js", folder / "www/js"):
        if (js / "rmmz_core.js").is_file():
            return "RPG Maker MZ"
        if (js / "rpg_core.js").is_file():
            return "RPG Maker MV"
    if "game.ini" in names:
        ini = next(p for p in folder.iterdir() if p.name.casefold() == "game.ini")
        with ini.open("rb") as stream:
            match = re.search(rb"RGSS([123])\d\d\w*\.dll", stream.read(65536), re.I)
        if match:
            return "RPG Maker " + ("XP", "VX", "VX Ace")[int(match[1]) - 1]
    if any(n.endswith(".xp3") for n in names):
        return "吉里吉里 (推定)"
    if "game" in names and any((folder / "game").glob("*.rpa")):
        return "Ren'Py (推定)"
    if "game.exe" in names and ("config.exe" in names or "game.ini" in names) and (
            (folder / "Data/BasicData").is_dir() or (folder / "Data/BasicData.wolf").is_file()):
        return "WOLF RPG Editor (推定)"
    return "不明"


def classify(result, game):
    log = result["log"]
    missing = re.findall(r"err:module:import_dll\s+Library\s+(.+?\.dll)\s+.*?not found", log, re.I)
    apis = re.findall(r"unimplemented function\s+([^\s,]+)", log, re.I)
    result["missing_dlls"] = sorted(set(missing))
    result["missing_apis"] = sorted(set(apis))
    result["stub_imports"] = sorted(set(re.findall(r"No implementation for (\S+) imported from", log, re.I)))
    result["warnings"] = sorted(set(re.findall(r"err:([^:\s]+):", log, re.I)))[:16]
    last = result["frames"][-1]
    titles = " | ".join(last["windows"])
    if result["missing_dlls"] or result["missing_apis"]:
        return "dependency"
    if re.search(r"unhandled (?:exception|page fault)|err:module:loader_init|stack overflow", log, re.I):
        return "crash"
    if re.search(r"error|exception|traceback|system message|エラー|問題が発生|プログラムの停止", titles, re.I):
        return "dialog"
    if result["exit"] is not None:
        return "exited" if result["exit"] == 0 else "crash"
    if not titles.strip() or last["spread"] < 15:
        return "no_display"
    if game.get("title") and not any(game["title"] in title for title in last["windows"]):
        return "wrong_title"
    if game.get("expect_change") and not (result["inputs"] and result["changed"]):
        return "unchanged"
    return "visible"
