"""Run only in the disposable, offline Wine container. Emit one JSON object."""
import base64
import io
import json
import os
from pathlib import Path
import shutil
import subprocess as sp
import sys
import tempfile
import time

from PIL import ImageGrab


def snapshot():
    titles = sp.run(["xdotool", "search", "--onlyvisible", "--name", ".",
                     "getwindowname", "%@"], capture_output=True, timeout=4).stdout
    image = ImageGrab.grab()
    buf = io.BytesIO()
    image.save(buf, "PNG")
    return {"windows": titles.decode(errors="replace").splitlines()[:20],
            "spread": max(hi - lo for lo, hi in image.getextrema()),
            "png": base64.b64encode(buf.getvalue()).decode("ascii")}


def run(case):
    work = Path(os.environ["WINEPREFIX"]) / "drive_c" / "検証 ゲーム"
    shutil.copytree("/game", work)
    exe = work / case["exe"]
    # The prefix is initialized in the image. Do not reinstall it on every run.
    sp.run(["wineboot", "--init"], check=True, stdout=sp.DEVNULL, timeout=45)
    if case.get("windows"):
        sp.run(["winecfg", "-v", case["windows"]], stdout=sp.DEVNULL, check=True, timeout=25)
    result = {"version": sp.check_output(["wine", "--version"], text=True).strip(),
              "frames": [], "inputs": []}
    with tempfile.TemporaryFile() as log:
        start = time.monotonic()
        # GUI runtimes such as Ren'Py need Windows-created standard handles.
        loader = ["wine", "start", "/wait", "/unix"] if case.get("start") else ["wine"]
        game = sp.Popen([*loader, str(exe), *case.get("args", [])], cwd=exe.parent,
                        stdin=sp.DEVNULL, stdout=log, stderr=sp.STDOUT)
        try:
            for at in (case["seconds"] / 2, case["seconds"]):
                try:
                    game.wait(timeout=max(0, start + at - time.monotonic()))
                except sp.TimeoutExpired:
                    pass
                frame = snapshot()
                frame["at"] = round(time.monotonic() - start, 2)
                result["frames"].append(frame)
                if game.poll() is not None:
                    break
                if len(result["frames"]) == 1 and frame["windows"]:
                    if case.get("click"):
                        x, y = case["click"]
                        sp.run(["xdotool", "mousemove", str(x), str(y), "click", "1"], check=True, timeout=3)
                        result["inputs"].append(f"click({x}, {y})")
                    for key in case.get("keys", []):
                        sp.run(["xdotool", "key", "--delay", "90", key], check=True, timeout=3)
                        result["inputs"].append(key)
            result["exit"] = game.poll()  # None means still running at the cutoff.
            size = os.fstat(log.fileno()).st_size
            log.seek(0)
            content = log.read(131072)
            if size > 131072:
                log.seek(max(131072, size - 131072))
                content += b"\n[...]\n" + log.read(131072)
            result["log"] = content.decode(errors="replace")
        finally:
            sp.run(["wineserver", "-k"], timeout=10, check=False)
    return result


if __name__ == "__main__":
    print(json.dumps(run(json.loads(sys.argv[1]))))
