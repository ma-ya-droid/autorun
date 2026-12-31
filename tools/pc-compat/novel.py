"""Japanese dialogue and quick-save test inside the disposable offline Wine container."""
import json
import os
from pathlib import Path
import shutil
import subprocess as sp
import time

from PIL import ImageChops, ImageGrab

# Only in the container's copy of the SDK demo. The overlay exposes a digest
# of the dialogue, not the script, and binds actions to test keys.
HOOK = """
init 99 python:
    config.save_directory = "autorun-lab-question"
    config.always_shown_screens.append("lab_observer")
    def lab_observe():
        import hashlib, os
        speech = renpy.get_screen("say")
        text = str(speech.scope.get("what", "")) if speech else ""
        phase = ("choice" if renpy.get_screen("choice") else "menu" if renpy.get_screen("main_menu")
                 else "line" if text else "busy")
        jp = sum(1 for c in text if 0x3040 <= ord(c) < 0x3100 or 0x4e00 <= ord(c) < 0xa000)
        value = "%s %s %d" % (phase, hashlib.sha256(text.encode("utf-8")).hexdigest()[:20], jp)
        with open(os.path.join(config.basedir, "lab-state.txt"), "w") as f:
            f.write(value)

screen lab_observer():
    timer 0.3 repeat True action Function(lab_observe, _update_screens=False)
    if renpy.get_screen("main_menu"):
        key "K_F2" action Start()
    if renpy.get_screen("say"):
        key "K_F6" action QuickSave()
        key "K_F7" action QuickLoad(confirm=False)
"""


def exercise():
    work = Path(os.environ["WINEPREFIX"]) / "drive_c" / "novel"
    shutil.copytree("/game", work)
    demo = work / "the_question"
    state = demo / "lab-state.txt"
    (demo / "game" / "autorun_lab.rpy").write_text(HOOK, encoding="utf-8")
    sp.run(["wineboot", "--init"], check=True, timeout=45)
    sp.run(["winecfg", "-v", "win10"], check=True, timeout=30)
    env = dict(os.environ, RENPY_LANGUAGE="japanese", RENPY_DISABLE_SOUND="1")
    game = sp.Popen(["wine", "start", "/wait", "/unix", str(work / "renpy.exe"), "the_question"],
                    cwd=work, env=env)
    actions = []

    def key(name):
        sp.run(["xdotool", "key", "--delay", "80", name], check=True, timeout=4)

    def observe(previous=None, timeout=10):
        end = time.monotonic() + timeout
        while time.monotonic() < end and game.poll() is None:
            time.sleep(.20)
            if not state.exists():
                continue
            current = state.read_text().split()
            if len(current) != 3 or current == previous or current[0] == "busy":
                continue
            time.sleep(.55)
            if current != state.read_text().split():
                continue
            tag, digest, jp = current
            if tag == "line" and int(jp) == 0:
                raise ValueError("Japanese dialogue expected")
            shot = ImageGrab.grab()
            path = f"{len(actions):02d}-{tag}.png"
            shot.save("/out/" + path)
            actions.append(dict(phase=tag, state=digest, japanese_characters=int(jp), image=path))
            print(path, digest, jp, flush=True)
            return current, shot
        raise TimeoutError(f"No new dialogue after {previous}, exit={game.poll()}")

    state0, _ = observe(timeout=45)
    assert state0[0] == "menu"
    key("F2")
    current, shot = observe(state0)
    assert current[0] == "line"
    for _ in range(10):
        key("Return")
        current, shot = observe(current)
        if current[0] == "choice":
            # The demo uses a 1280x720 canvas, centered in a 1099x618 window here.
            sp.run(["xdotool", "mousemove", "640", "258", "click", "1"], check=True, timeout=4)
            current, shot = observe(current)
        assert current[0] == "line"
    saved = current
    key("F6")
    time.sleep(2)
    if not any((work.parent / "users").rglob("quick-*.save")) and not any(demo.rglob("quick-*.save")):
        raise ValueError("No quick-save file appeared")
    key("Return")
    changed, _ = observe(saved)
    key("F7")
    restored, after = observe(changed)
    if restored != saved:
        raise ValueError("Wrong dialogue after load")
    region = (120, 535, 1160, 680)
    hist = ImageChops.difference(shot.crop(region), after.crop(region)).convert("L").histogram()
    ratio = sum(hist[16:]) / sum(hist)
    data = dict(platform="PC Wine (instrumented SDK demo)", language="japanese", advances=10,
                quick_save_restored=restored == saved, dialogue_region_diff=ratio, actions=actions)
    Path("/out/results.json").write_text(json.dumps(data, indent=2))
    print("Restored", restored, "dialogue pixel delta", ratio)
    if ratio > .02:
        raise ValueError("Review the restored scene")


if __name__ == "__main__":
    try:
        exercise()
    except Exception:
        ImageGrab.grab().save("/out/stopped.png")
        for name in ("traceback.txt", "errors.txt", "log.txt"):
            f = Path(os.environ["WINEPREFIX"]) / "drive_c/novel/the_question" / name
            if f.exists():
                shutil.copyfile(f, "/out/" + name)
        raise
    finally:
        sp.run(["wineserver", "-k"], timeout=10, check=False)
