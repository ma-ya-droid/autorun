"""Local reports only. All strings from guest processes are untrusted."""
import csv
from html import escape
import json

LABEL = {"visible": "画面を検出", "dialog": "エラー画面", "no_display": "表示を確認できず",
         "unchanged": "画面変化を確認できず", "wrong_title": "想定した画面と不一致",
         "crash": "異常終了・例外", "exited": "観測中に終了", "timeout": "時間切れ",
         "dependency": "DLL・APIを要確認", "infra": "検証環境エラー",
         "pass": "合格", "fail": "失敗", "missing": "未実施", "inputs-changed": "条件変更"}


def csv_value(value):
    text = str(value)
    return "'" + text if text.lstrip().startswith(("=", "+", "-", "@")) else text


def write_report(out, data):
    (out / "results.json").write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    with (out / "games.csv").open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f)
        writer.writerow(["ID", "作品名", "エンジン候補", "CPU", "判定", "不足DLL", "未実装API", "SHA256"])
        for g in data["games"]:
            writer.writerow(map(csv_value, [g["id"], g["name"], g.get("engine", ""), g.get("arch", ""),
                                           LABEL[g["status"]], " ".join(g.get("missing_dlls", [])),
                                           " ".join(g.get("missing_apis", [])), g.get("sha256", "")]))
    host, games = data["host"], data["games"]
    n = sum(g["status"] == "visible" for g in games)
    ok = sum(r["status"] == "pass" for r in host)
    page = ["""<!doctype html><html lang="ja"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; img-src 'self' file:">
<title>Autorun | PC検証記録</title><style>
body{background:#f3f6fa;color:#142d43;font:15px/1.7 system-ui,sans-serif;margin:auto;max-width:1000px;padding:4vw}
h1{font-size:clamp(23px,4vw,36px);line-height:1.35;margin:.3em 0}
h2{font-size:20px;margin:0}small,figcaption{color:#546877}a{color:#096487}
section{background:white;border:1px solid #dae3ed;border-radius:14px;margin:20px 0;padding:22px;overflow-wrap:anywhere}
div{display:flex;gap:14px;justify-content:space-between;align-items:center;flex-wrap:wrap}
figure{flex:1 1 290px;margin:12px 0} img{width:100%;border-radius:5px;display:block}
b{color:#9c370d;background:#fff0df;border-radius:6px;padding:3px 9px}b.ok{color:#006658;background:#ddf6ef}
li{padding:3px}code{font-size:14px}p{margin:7px 0}hr{border:0;border-bottom:1px solid #d7e1ea}</style>
<body><small>AUTORUN &nbsp; / &nbsp; PC COMPATIBILITY</small><h1>PC互換性テスト</h1>""",
            f'<div><span>{escape(data["date"])}　<code>{data["revision"][:10]}{" + 作業中" if data["dirty"] else ""}</code></span>',
            '<span><a href="games.csv">CSV</a>　<a href="results.json">JSON</a></span></div><hr>',
            f'<h2>Wineでの画面検出 {n} / {len(games)}　　Autorunホストテスト合格 {ok} / {len(host)}</h2>',
            '<p>画面検出は観測終了時の判定です。ゲーム進行・音声・Switch実機での動作は別途確認が必要です。</p>']
    if data["changes"]:
        page.append("<section><h2>基準結果からの変化</h2>")
        for change in data["changes"]:
            page.append(f'<p>{escape(change["id"])}　{escape(change["before"])} → {escape(change["after"])}</p>')
        page.append("</section>")
    for g in games:
        key = g["id"]
        css = "ok" if g["status"] == "visible" else ""
        page.append(f'<section><div><h2>{escape(g["name"])}</h2><b class="{css}">{LABEL[g["status"]]}</b></div>')
        page.append("<small>" + escape("　/　".join(g.get(x, "") for x in ("exe", "arch", "engine", "version"))) + "</small>")
        page.append("<div>")
        for frame in g["frames"]:
            img = frame["image"]
            title = escape(" · ".join(frame["windows"])[:200])
            page.append(f'<figure><a href="{img}"><img src="{img}" alt="検証画面"></a><figcaption>{frame["at"]}秒　{title}</figcaption></figure>')
        page.append("</div>")
        if g.get("inputs"):
            page.append("<p>入力前後の画像に差があります。</p>" if g["changed"] else "<p>画像の変化を検出できませんでした。</p>")
        for name, field in [("送信キー", "inputs"), ("不足DLL", "missing_dlls"), ("未実装API", "missing_apis"),
                            ("未実装のインポート候補", "stub_imports"), ("Wineのエラー出力元", "warnings")]:
            if g.get(field):
                page.append(f'<p>{name}　{escape(", ".join(g[field]))}</p>')
        if "error" in g:
            page.append("<p>" + escape(g["error"]) + "</p>")
        page.append(f'<a href="{key}/wine.log">Wineログ</a>')
        if (out / key / "container.log").exists():
            page.append(f'　<a href="{key}/container.log">環境ログ</a>')
        page.append("</section>")
    if host:
        page.append("<section><h2>Autorunホストテスト</h2>")
        for row in host:
            css = "ok" if row["status"] == "pass" else ""
            page.append(f'<p><b class="{css}">{LABEL[row["status"]]}</b>　<a href="{row["log"]}">{escape(row["id"])}</a></p>')
            for skip in row.get("skipped", []):
                page.append("<small>" + escape(skip) + "</small>")
        page.append("</section>")
    page.append("</body></html>")
    (out / "index.html").write_text("\n".join(page), encoding="utf-8")
    (out.parent / "latest.html").write_text(
        f'<!doctype html><meta charset="utf-8"><meta http-equiv="refresh" content="0;url={out.name}/index.html">'
        f'<a href="{out.name}/index.html">最新の検証結果</a>', encoding="utf-8")
