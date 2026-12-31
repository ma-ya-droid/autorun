#!/usr/bin/env python3
"""Offline PC compatibility probes. No repository or baseline updates during a run."""
import argparse
import base64
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess as sp
import sys
import uuid

from inspect_game import machine, engine, classify
from report import write_report

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
RESULTS = HERE / "out"
IMAGE = "autorun-pc:local"
HOST = [
    "tests/check_console_language.py", "tests/check_directory_names.py",
    "check-wow64-box64-bridge.sh", "check-wow64-box64-unix.sh",
    "tests/check-game-fixes.sh", "tests/check-horizon-dlls.sh",
]
EXTENDED = ["check-runtime-console.sh", "check-audio.sh", "tests/check-launcher-host.sh"]


def process(*cmd, **kwargs):
    return sp.check_output(cmd, text=True, stderr=sp.STDOUT, **kwargs).strip()


def cases(config, selected):
    items = json.loads(config.read_text(encoding="utf-8-sig"))
    ids = set()
    for item in items:
        key = item["id"]
        if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,47}", key) or key in ids:
            raise ValueError(f"Invalid/duplicate ID: {key!r}")
        ids.add(key)
        if not 4 <= item.get("seconds", 12) <= 180:
            raise ValueError(f"{key}: seconds outside 4..180")
        if item.get("windows") not in (None, "win10", "win7", "winxp"):
            raise ValueError(f"{key}: unsupported Windows version")
        if "click" in item:
            x, y = item["click"]
            if not (isinstance(x, int) and isinstance(y, int) and 0 <= x < 1280 and 0 <= y < 720):
                raise ValueError(f"{key}: invalid click position")
        if not all(re.fullmatch(r"[A-Za-z0-9_+]+", key) for key in item.get("keys", [])):
            raise ValueError(f"{key}: invalid key")
        if any(not isinstance(a, str) for a in item.get("args", [])):
            raise ValueError(f"{key}: args must be strings")
    if not items or set(selected) - ids:
        raise ValueError("Empty game list or unknown game ID")
    return [item for item in items if not selected or item["id"] in selected]


def game_info(game, library):
    base = (library / game["folder"]).resolve(strict=True)
    exe = (base / game["exe"]).resolve(strict=True)
    if not base.is_relative_to(library) or base == library or not exe.is_relative_to(base):
        raise ValueError("Keep each game inside its own directory under the library")
    if not exe.is_file() or exe.suffix.casefold() != ".exe" or "," in str(base):
        raise ValueError("Expected a game EXE in a directory without commas")
    if any(p.is_symlink() for p in base.rglob("*")):
        raise ValueError("Game folders containing symbolic links are not supported")
    with exe.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    return base, {"exe": exe.relative_to(base).as_posix(), "sha256": digest,
                  "arch": machine(exe), "engine": engine(exe.parent)}


def probe(game, library, out, image):
    key = game["id"]
    row = {"id": key, "name": game.get("name", key), "status": "infra", "frames": []}
    dest = out / key
    dest.mkdir()
    log = dest / "wine.log"
    container = "pc-test-" + uuid.uuid4().hex
    try:
        folder, info = game_info(game, library)
        row.update(info)
        if row["arch"] not in ("x86", "x64"):
            raise ValueError("No x86/x64 Wine target for this PE file")
        case = dict(exe=info["exe"], seconds=game.get("seconds", 12),
                    windows=game.get("windows"), click=game.get("click"), start=game.get("start", False),
                    keys=game.get("keys", []), args=game.get("args", []))
        row["options"] = case
        cmd = ["docker", "run", "--init", "--rm", "--name", container, "--network", "none",
               "--cap-drop", "ALL", "--security-opt", "no-new-privileges", "--memory", "3g",
               "--pids-limit", "384", "--cpus", "3", "--log-driver", "none",
               "--mount", f"type=bind,src={folder},target=/game,readonly", image,
               json.dumps(case)]
        with (dest / "container.log").open("wb") as errors:
            proc = sp.run(cmd, stdout=sp.PIPE, stderr=errors, timeout=case["seconds"] + 100)
        if proc.returncode:
            raise RuntimeError(f"Docker exit {proc.returncode}. See container.log")
        result = json.loads(proc.stdout)
        log.write_text(result["log"], encoding="utf-8")
        first, last = result["frames"][0], result["frames"][-1]
        result["changed"] = first["png"] != last["png"]
        for i, frame in enumerate(result["frames"]):
            path = dest / f"screen-{i+1}.png"
            path.write_bytes(base64.b64decode(frame.pop("png"), validate=True))
            frame["image"] = path.relative_to(out).as_posix()
        row["status"] = classify(result, game)
        del result["log"]
        row.update(result)
    except sp.TimeoutExpired:
        sp.run(["docker", "rm", "-f", container], capture_output=True, timeout=20)
        row["status"] = "timeout"
    except (ValueError, RuntimeError, OSError, KeyError) as exc:
        row["error"] = str(exc)
    if not log.exists():
        log.write_text(row.get("error", row["status"]), encoding="utf-8")
    print(f'{key}: {row["status"]}', flush=True)
    return row


def host_test(name, out):
    script = ROOT / "horizon-wine" / name
    log = out / ("host-" + script.stem + ".log")
    env = dict(os.environ, GIT_CONFIG_COUNT="1", GIT_CONFIG_KEY_0="safe.directory",
               GIT_CONFIG_VALUE_0=str(ROOT), PYTHONDONTWRITEBYTECODE="1")
    env.setdefault("WINE_NX_PE_BUILD_DIR", str(Path.home() / "autorun-build/horizon-wine/build-wine-amd64-pe"))
    env.setdefault("WINE_NX_BUILD_DIR", str(Path.home() / "autorun-build/horizon-wine/build-switch-amd64"))
    with log.open("wb") as fp:
        try:
            p = sp.run(["python3" if script.suffix == ".py" else "sh", str(script)],
                       cwd=ROOT, env=env, timeout=600, stdout=fp, stderr=sp.STDOUT)
            status = "pass" if not p.returncode else "fail"
        except sp.TimeoutExpired:
            status = "timeout"
    print(f"{name}: {status}", flush=True)
    skipped = [s.strip() for s in log.read_text(errors="replace").splitlines() if ": skipped" in s]
    return dict(id=script.stem, status=status, log=log.name, skipped=skipped)


def compare(old, new):
    changes = []
    for group, good in [("games", "visible"), ("host", "pass")]:
        current = {r["id"]: r for r in new[group]}
        for row in old.get(group, []):
            key = row["id"]
            now = current.get(key, {})
            if now.get("status") != row["status"]:
                changes.append(dict(id=key, before=row["status"], after=now.get("status", "missing"),
                                    regression=row["status"] == good))
            elif group == "games" and any(now.get(field) != row.get(field)
                                          for field in ("sha256", "options", "version")):
                changes.append(dict(id=key, before=row["status"], after="inputs-changed", regression=False))
    return changes


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["scan", "games", "host", "all", "extended"], nargs="?", default="all")
    parser.add_argument("--config", type=Path, default=HERE / "games.json")
    parser.add_argument("--library", type=Path, default=Path.home() / "pc-games")
    parser.add_argument("--only", nargs="+", default=[])
    parser.add_argument("--baseline", type=Path)
    parser.add_argument("--out", type=Path, default=RESULTS)
    args = parser.parse_args()
    library = args.library.expanduser().resolve()
    games = cases(args.config, args.only) if args.mode != "host" else []
    if args.mode == "scan":
        for game in games:
            print(game["id"], game_info(game, library)[1])
        return 0
    old = json.loads(args.baseline.read_text(encoding="utf-8")) if args.baseline else {}
    stamp = datetime.now().astimezone()
    out = args.out / stamp.strftime("%Y%m%d-%H%M%S-%f")
    out.mkdir(parents=True)
    git = "git.exe" if str(ROOT).startswith("/mnt/") and shutil.which("git.exe") else "git"
    data = dict(date=stamp.isoformat(timespec="seconds"), revision=process(git, "rev-parse", "HEAD", cwd=ROOT),
                dirty=bool(process(git, "status", "--porcelain", "--ignore-submodules=all", cwd=ROOT)),
                mode=args.mode, games=[], host=[], changes=[], switch="not_tested")
    if args.mode != "games":
        scripts = HOST + (EXTENDED if args.mode == "extended" else [])
        with ThreadPoolExecutor(max_workers=3) as pool:
            data["host"] = list(pool.map(lambda t: host_test(t, out), scripts))
    if games:
        image = process("docker", "image", "inspect", IMAGE, "--format", "{{.Id}}")
        data["image"] = image
        for game in games:
            data["games"].append(probe(game, library, out, image))
    if old:
        data["changes"] = compare(old, data)
    write_report(out, data)
    print(out / "index.html")
    return int(any(x["status"] != "visible" for x in data["games"]) or
               any(x["status"] != "pass" for x in data["host"]) or
               any(x["regression"] for x in data["changes"]))


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (sp.CalledProcessError, OSError, ValueError, KeyError) as err:
        print(getattr(err, "output", None) or err, file=sys.stderr)
        sys.exit(2)
