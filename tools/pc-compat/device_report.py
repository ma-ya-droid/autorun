"""Conservative hardware-only evidence checks. A pixel change is not a gameplay verdict."""
from html import escape
import json
import re

from PIL import Image, ImageChops, ImageStat

from device_io import GAMES, NRO, locations

LABELS = {
    "mismatch": "実行ID・ビルド・対象が一致しません",
    "incomplete": "証拠不足または途中終了",
    "failed": "実行失敗",
    "aborted": "実行中止",
    "setup_stalled": "初期設定が進まず、ゲームは未起動",
    "setup_failed": "初期設定でエラー、ゲームは未起動",
    "address_conflict": "アドレス競合で起動失敗",
    "review": "要確認",
    "observed": "描画・入力・画面変化を記録",
}


def screen(path):
    with Image.open(path, formats=["JPEG"]) as image:
        if image.width > 1920 or image.height > 1080 or min(image.size) < 160:
            raise ValueError("Unexpected capture dimensions")
        return image.convert("RGB").resize((320, 180))


def mines_tiles(path):
    """Raised edges in the measured 9x9 board. Ignore the timer and the cursor tip."""
    with Image.open(path, formats=["JPEG"]) as image:
        if image.size != (1280, 720):
            return set()
        pixels = image.convert("L")
    def raised(x, y):
        # Compare the light top/left edges with the dark bottom/right edges.
        contrasts = []
        for d in range(-6, 7):
            contrasts.append(pixels.getpixel((x+d, y-9)) - pixels.getpixel((x+d, y+9)))
            contrasts.append(pixels.getpixel((x-9, y+d)) - pixels.getpixel((x+9, y+d)))
        return sum(c > 60 for c in contrasts) >= 18
    return {(i, j) for i in range(9) for j in range(9) if raised(44+20*i, 82+20*j)}


def assess(meta, dest):
    token, game = meta["id"], meta["game"]
    app, data = locations(token)
    exe, _, action = GAMES[game]
    # The first hardware package did not yet record its scenario in run.json.
    key, x, y = meta.get("action", (0, 640, 360) if game == "mines" else action)
    setup_only = not (dest / "runtime.log").exists()
    log = (dest / ("setup.log" if setup_only else "runtime.log")).read_text(encoding="utf-8", errors="replace")
    lab = re.findall(r"^\[LAB\] (.*)$", log, re.M)
    build = re.findall(r"^\[BUILD\] \S+ from (.+) \(address space (\d+) bits\)$", log, re.M)
    targets = re.findall(r"^\[TARGET\] (?!starting )(.+)$", log, re.M)
    expected = "sdmc:/switch/wine/drive_c/windows/autorun-setup.exe" if setup_only else f"sdmc:/{data}/{exe}"
    failures = re.findall(r"^.*(?:\[FAIL\]|\[EXIT\] parked after runtime handoff|unhandled (?:exception|page fault)|unimplemented function|"
                          r"err:module:import_dll|\[QUIT\] not all of them stopped).*$", log, re.I | re.M)
    stalls = len(re.findall(r"^\[STALL\] no frame", log, re.M))
    result = dict(id=token, game=game, revision=meta["revision"], target=expected,
                  nro_sha256=meta["files"][f"{app}/{NRO}"], exe_sha256=meta["files"][f"{data}/{exe}"],
                  address_bits=int(build[0][1]) if build else None, stalls=stalls,
                  failures=[s[:400] for s in failures[:6]], events=[s[:200] for s in lab[:16]],
                  status="incomplete", issues=[], captures=[])
    issues = result["issues"]
    result["action"] = [key, x, y]
    result["phase"] = "setup" if setup_only else "game"
    result["cpu"] = next(iter(re.findall(r"^\[CPU\] (\S+)", log, re.M)), None)
    result["exceptions"] = re.findall(r"^\[EXC\].*?\bcode=(0x[0-9a-fA-F]+)", log, re.M)[:8]
    exits = re.findall(r"^\[EXIT\] NtTerminateProcess\(self\) exit_code=(0x[0-9a-fA-F]+)", log, re.M)
    result["exit_code"] = exits[-1].lower() if exits else None
    metrics = re.findall(r"^\[PROGRESS\] (\d+)s .*?\bframes=(\d+) heap_used_mb=(\d+) heap_free_mb=(\d+)",
                         log, re.M)
    result["progress"] = [dict(seconds=int(t), frames=int(n), heap_used_mb=int(used), heap_free_mb=int(free))
                          for t, n, used, free in metrics[-30:]]
    setup = dest / "setup.log"
    if setup.exists():
        init = setup.read_text(encoding="utf-8", errors="replace")
        result["registration_errors"] = re.findall(
            r"^\[AUTORUN SETUP\] register ([^\s:]+\.dll): (?!ok,)(.*)$", init, re.M)
        result["setup_ok"] = (f"[LAB] begin id={token} game={game}" in init and
                              "[SETUP] Windows components set up (version 2, exit code 0x0)" in init and
                              "[FAIL]" not in init)
        if not result["setup_ok"]:
            issues.append("初期設定の正常終了を確認できません")
    if not lab or not build:
        return result
    if (len(build) != 1 or build[0][0] != f"sdmc:/{app}/{NRO}" or
            lab[0] != f"begin id={token} game={game}" or (targets and targets != [expected])):
        result["status"] = "mismatch"
        return result
    if failures:
        result["status"] = "failed"
        return result
    if any(s.startswith("abort=") for s in lab):
        result["status"] = "aborted"
        return result
    if setup_only:
        if result["registration_errors"] or (exits and int(exits[-1], 16)):
            result["status"] = "setup_failed"
        elif stalls and not result.get("setup_ok") and result["exceptions"]:
            result["status"] = "setup_stalled"
        return result
    if exits and int(exits[-1], 16):
        if int(exits[-1], 16) == 0xc0000018:
            result["status"] = "address_conflict"
            issues.append("STATUS_CONFLICTING_ADDRESSES。EXE の固定アドレスと実機のメモリ配置を確認してください")
        else:
            result["status"] = "failed"
        return result
    if not targets or len(lab) != 8:
        return result
    before = re.fullmatch(r"before frames=(\d+) ms=(\d+)", lab[1])
    after = re.fullmatch(r"after frames=(\d+) ms=(\d+)", lab[4])
    if not (before and after and lab[3] == f"sampled key={key} x={x} y={y}" and
            lab[6] == f"end id={token} completed=1" and lab[7] == f"closed id={token} lent=0" and
            "[QUIT] device lab;" in log and "[EXIT] closing this program;" in log):
        return result
    if not re.search(r"^\[CPU\] (?:FEX|Box64)", log, re.M):
        issues.append("CPU の実行方式を確認できません")
    if game != "cave" and result["address_bits"] != 39:
        issues.append("x64 に必要な 39 ビットのアドレス空間を確認できません")
    if stalls:
        issues.append("フレームの停止を検出しました。読み込み中の可能性があります")
    if "lines dropped" in log:
        issues.append("一部のログが欠落しています")
    frames = [int(m[1]) for m in (before, after)]
    elapsed = [int(m[2]) for m in (before, after)]
    result.update(frames=frames, elapsed_ms=elapsed)
    if elapsed[1] > elapsed[0] and frames[1] >= frames[0]:
        result["frame_counter_delta_per_second"] = round(
            1000 * (frames[1] - frames[0]) / (elapsed[1] - elapsed[0]), 2)
    if not (0 < frames[0] < frames[1] and 0 < elapsed[0] <= elapsed[1] - 4000 < 120000):
        issues.append("継続した描画を確認できません")
    pictures = []
    for name, entry in (("before", lab[2]), ("after", lab[5])):
        try:
            if entry != f"capture={name} rc=00000000 saved=1":
                raise ValueError("Capture service unavailable")
            image = screen(dest / (name + ".jpg"))
            pictures.append(image)
            result["captures"].append(name)
            if max(ImageStat.Stat(image).stddev) < 4:
                issues.append(f"{name} がほぼ単色です")
        except (OSError, ValueError, Image.DecompressionBombError):
            issues.append(f"{name} の画像を確認できません")
    if len(pictures) == 2:
        diff = ImageChops.difference(*pictures).convert("L")
        ratio = sum(diff.histogram()[16:]) / (diff.width * diff.height)
        result["changed_percent"] = round(100 * ratio, 2)
        if game == "mines" and meta.get("transport") == "usb" and (x, y) == (124, 162):
            before_tiles = mines_tiles(dest / "before.jpg")
            after_tiles = mines_tiles(dest / "after.jpg")
            lost = before_tiles - after_tiles
            near_center = {(i, j) for i, j in lost if abs(i-4) <= 1 and abs(j-4) <= 1}
            # A lone cursor or a disappearing window is insufficient for unattended repeats.
            changed = (len(before_tiles) >= 75 and len(after_tiles) >= 5 and
                       (4, 4) in lost and len(near_center) >= 2)
            result["mines_board"] = dict(raised_before=len(before_tiles), raised_after=len(after_tiles),
                                         center_and_neighbor_changed=changed)
            if not changed:
                issues.append("Mines の中央と隣接マスの変化を確認できません")
        elif ratio < .002:
            issues.append("入力前後の変化が小さすぎます")
    result["status"] = "review" if issues else "observed"
    return result


def report(meta, dest):
    result = assess(meta, dest)
    status = result["status"]
    raw = json.dumps(result, ensure_ascii=False, indent=2)
    (dest / "results.json").write_text(raw + "\n", encoding="utf-8")
    pictures = "".join(f'<figure><img src="{name}.jpg"><figcaption>{label}</figcaption></figure>'
                       for name, label in [("before", "入力前"), ("after", "入力後")]
                       if name in result["captures"])
    setup_link = '<a href="setup.log">初期設定ログ</a>　' if (dest / "setup.log").is_file() else ""
    game_link = '<a href="runtime.log">実行ログ</a>　' if (dest / "runtime.log").is_file() else ""
    details = "".join(f"<li>{escape(issue)}</li>" for issue in result["issues"])
    html = f"""<!doctype html><html lang="ja"><meta charset="utf-8">
<meta name="viewport" content="width=device-width"><title>Autorun 実機検証</title>
<style>body{{max-width:1080px;margin:3em auto;padding:0 1em;font:16px/1.6 system-ui;color:#162d38}}
section{{display:flex;gap:1em;flex-wrap:wrap}}figure{{flex:1 1 320px;margin:0}}img{{width:100%}}
pre{{white-space:pre-wrap;overflow-wrap:anywhere;background:#eef4f4;padding:1em}}</style>
<h1>実機検証　{escape(meta['name'])}</h1><h2>{LABELS[status]}</h2>
<ul>{details}</ul>
<p>画面の差にはアニメーションも含まれます。ゲーム内の操作成功、音声、安定性は別途確認してください。</p>
<section>{pictures}</section><p>{setup_link}{game_link}<a href="results.json">JSON</a></p>
<p>描画回数は複数の内部カウンターの合計です。実際の表示 FPS は別途計測が必要です。</p>
<pre>{escape(raw)}</pre></html>"""
    (dest / "index.html").write_text(html, encoding="utf-8")
    print(status, LABELS[status], dest / "index.html")
    return result
