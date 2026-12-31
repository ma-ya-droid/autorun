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
    "review": "要確認",
    "observed": "描画・入力・画面変化を記録",
}


def screen(path):
    with Image.open(path, formats=["JPEG"]) as image:
        if image.width > 1920 or image.height > 1080 or min(image.size) < 160:
            raise ValueError("Unexpected capture dimensions")
        return image.convert("RGB").resize((320, 180))


def assess(meta, dest):
    token, game = meta["id"], meta["game"]
    app, data = locations(token)
    exe, _, (key, x, y) = GAMES[game]
    log = (dest / "runtime.log").read_text(encoding="utf-8", errors="replace")
    lab = re.findall(r"^\[LAB\] (.*)$", log, re.M)
    build = re.findall(r"^\[BUILD\] \S+ from (.+) \(address space (\d+) bits\)$", log, re.M)
    targets = re.findall(r"^\[TARGET\] (?!starting )(.+)$", log, re.M)
    expected = f"sdmc:/{data}/{exe}"
    failures = re.findall(r"^.*(?:\[FAIL\]|\[EXIT\] parked after runtime handoff|unhandled (?:exception|page fault)|unimplemented function|"
                          r"err:module:import_dll|\[QUIT\] not all of them stopped).*$", log, re.I | re.M)
    stalls = len(re.findall(r"^\[STALL\]", log, re.M))
    result = dict(id=token, game=game, revision=meta["revision"], target=expected,
                  nro_sha256=meta["files"][f"{app}/{NRO}"], exe_sha256=meta["files"][f"{data}/{exe}"],
                  address_bits=int(build[0][1]) if build else None, stalls=stalls,
                  failures=[s[:400] for s in failures[:6]], events=[s[:200] for s in lab[:16]],
                  status="incomplete", issues=[], captures=[])
    issues = result["issues"]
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
        if ratio < .002:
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
    html = f"""<!doctype html><html lang="ja"><meta charset="utf-8">
<meta name="viewport" content="width=device-width"><title>Autorun 実機検証</title>
<style>body{{max-width:1080px;margin:3em auto;padding:0 1em;font:16px/1.6 system-ui;color:#162d38}}
section{{display:flex;gap:1em;flex-wrap:wrap}}figure{{flex:1 1 320px;margin:0}}img{{width:100%}}
pre{{white-space:pre-wrap;overflow-wrap:anywhere;background:#eef4f4;padding:1em}}</style>
<h1>実機検証　{escape(meta['name'])}</h1><h2>{LABELS[status]}</h2>
<p>画面の差にはアニメーションも含まれます。ゲーム内の操作成功、音声、安定性は別途確認してください。</p>
<section>{pictures}</section><p><a href="runtime.log">実行ログ</a>　<a href="results.json">JSON</a></p>
<pre>{escape(raw)}</pre></html>"""
    (dest / "index.html").write_text(html, encoding="utf-8")
    print(status, LABELS[status], dest / "index.html")
    return result
