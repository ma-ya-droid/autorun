# Switch 実機での互換性テスト

この PC の `test/pc-compatibility` ブランチ用です。以下はリポジトリのルートで実行します。まずは 32 ビットの洞窟物語を使います。

## NetLoader だけで実行する方法

この PC ではこちらを優先します。Switch の hbmenu をアプリケーションモードで開き、Y で NetLoader を待機させます。ここで表示された IPv4 アドレスを使います。コマンド例の IP は説明用です。1 回の転送ごとに待機画面を開き直します。

```powershell
.\tools\pc-compat\pc.cmd device probe 192.168.1.50
```

診断用 NRO でアプリケーションモード、アドレス空間、初期設定、主要ファイルの有無と画面取得を調べます。診断画面の画像は送信しません。結果は `out/probe/<ID>.json` に残ります。初回導入前は runtime、setup、manifest が 0 でも正常です。

通常版と検証版のビルドがなければ、先に `pc.cmd build` と `pc.cmd build lab` を実行します。通常版のビルドは DLL 以外の配布ファイルを `out/build/normal.zip` に保存します。DLL はビルド用コピーの固定バージョンを使います。

```powershell
# 初回導入が必要な場合だけ使用。既存の switch/wine があれば停止
.\tools\pc-compat\pc.cmd device run cave --direct 192.168.1.50 --first-install

# 導入済みの実機で再テスト
.\tools\pc-compat\pc.cmd device run cave --direct 192.168.1.50
```

- 事前に信頼できる同じ LAN に接続します。Windows 側で接続するため、WSL の仮想 IP を本体へ伝える必要はありません。NetLoader へ TCP 28280 で接続し、次に診断は UDP 28772、転送・回収は TCP 28772 を使用します。通信は平文です。外部にポートを公開しないでください。FTP、sys-botbase、キャプチャーボードは不要です。
- 初回は約 1.1 GB のファイルと作業用の空きが必要です。専用フォルダーに新規作成し、実機で展開前に決めた SHA-256 と書き戻した内容を照合します。すべて確認してから `switch/wine` を作成します。通常版 NRO、Windows DLL、フォント、NLS、テストゲームが含まれます。初回の Windows コンポーネント設定が正常終了したら、次にゲームを実行します。ブート設定と常駐モジュールは変更しません。
- 2 回目以降はゲームを新規フォルダーに配置します。ゲーム終了後にログと画像を回収します。強制終了などで回収できなかった場合は、hbmenu の NetLoader を再度待機させて `pc.cmd device recover <ID> --direct 192.168.1.50` を実行します。回収済みのログは `pc.cmd device analyze <ID>` で再判定できます。これらのコマンドには任意で `--codex` を付けられます。
- `device cycle cave --direct 192.168.1.50` は PC の検査、回帰テスト、検証版の再ビルドも実施します。初回以外は `--first-install` を付けません。
- SD に今回の診断用 `switch/autorun-check-<ID>.nro`、転送用 `switch/autorun-deploy-<ID>.nro`、必要時の回収用 `switch/autorun-read-<ID>.nro` も残ります。過去の結果の回収には PC の `out/device/<ID>/transfer/` と SD の該当実行フォルダーが必要です。転送途中に接続が切れた場合は新しい ID の再テストを使います。

## FTP または SD カード経由で転送する場合の準備

- いつもの Autorun がゲームを起動できる検証用の SD カードを使用します。対応する Windows DLL と初期セットアップ完了の印 `switch/wine/registry/components-2.done` が必要です。印を手作業で作らないでください。起動待ちの `switch/wine/run-next.txt` があれば、先に通常版で完了させます。
- アプリケーションモードで検証版の NRO を起動できる必要があります。アルバムのアプレットモードではテストを中止します。Mines と The Question は 39 ビットのアドレス空間も必要です。環境が合わなければ記録して停止します。
- この手順でブート設定、常駐ソフト、通常版 NRO は更新しません。テスト用のゲームは別フォルダーに置きます。Autorun の設定、レジストリ、ユーザーフォルダーは通常版と共通で、ゲームが書き込む可能性があります。大切なデータはバックアップしてください。
- LAN の一括実行には、同一の信頼できる LAN 上で、SD ルートを操作できる FTP サーバーがバックグラウンドで動作し、かつ hbmenu の NetLoader が接続待ちである必要があります。FTP は暗号化されません。匿名接続だけを使い、外部公開はしないでください。FTP アプリと hbmenu を切り替えて使う場合は分割手順を使います。

## FTP を使って Codex に一括で依頼する

実機の接続方法、IP アドレスと FTP ポート、対象のゲームを伝えます。次の例の IP は説明用です。実機の値に置き換えてください。

```powershell
.\tools\pc-compat\pc.cmd device cycle cave --ftp 192.168.1.50:5000 --codex
```

`cycle` は `doctor` → `compare` → `build lab` → `device run` の順です。作業ツリーがクリーンな状態で実行します。PC の回帰テストやビルドが失敗したら転送前に中止します。ビルド済みなら `device run cave --ftp 192.168.1.50:5000 --codex` で実機部分から開始できます。アドレスの探索は行いません。

1. 16 桁のランダムな実行 ID を作り、検証用 NRO とゲームを SD 上の専用フォルダーに転送します。NRO と EXE の SHA-256 を読み戻して確認してから、起動指示を置きます。
2. nxlink で同じ NRO をその実行 ID のフォルダーへ送り、hbmenu に起動を依頼します。テストごとに NetLoader の待ち受けが必要です。本体の電源投入やフリーズからの強制復帰は行いません。
3. 検証版が起動指示を使用済みにします。初回描画から所定の時間を待って画像を取得し、ゲームの入力処理で押下と解放を確認します。4 秒以上経過したら再度撮影し、終了を要求します。待機中は本体を操作せず、フォーカスを外さないでください。入力は Autorun 内で合成するため、実際のボタンの動作は確認できません。
4. PC は最大約 190 秒間、5 秒ごとに結果を確認します。実機側は開始から 120 秒で中止を試みます。起動エラーやフリーズ時は本体操作が必要な場合があります。回収だけ失敗した場合は同じ ID で `collect` を再実行できます。
5. `--codex` を付けたときだけ、撮影できた前後の画像 2 枚とゲーム ID、操作内容を Codex CLI に渡し、文字化け、エラー画面、操作の反応を日本語で確認します。CLI は読み取り専用、Web 検索とサブエージェントは無効です。レポートの判定値は書き換えません。画像を送信したくない場合はこのオプションを省略します。

## SD カードまたは単独の FTP アプリを使う

```powershell
.\tools\pc-compat\pc.cmd build lab
.\tools\pc-compat\pc.cmd device prepare cave
```

`prepare` が出力した ID を控えます。すでに用意した未使用の ID ならこの 2 行は不要です。以下の ID とドライブを実際のものに置き換えてください。

```powershell
$id = '0123456789abcdef'
.\tools\pc-compat\pc.cmd device deploy $id --sd F:
```

転送後、SD カードを安全に取り外して本体で使用します。hbmenu から `switch/autorun-lab-<ID>/autorun-lab.nro` を 1 回開きます。通常の Autorun と同じアイコンが表示される場合はパスを確認してください。終了後にカードを PC に戻して回収します。

```powershell
.\tools\pc-compat\pc.cmd device collect $id --sd F: --codex
```

単独の FTP アプリを使う場合は、転送と回収の両方で `--sd F:` を `--ftp 192.168.1.50:5000` に置き換えます。FTP アプリを終了して検証版を起動し、終了後に FTP アプリを再度開きます。

## 対象と結果

`pc.cmd device list` で各作品の最新 ID、NRO のコミット、回収済みの結果を確認できます。`no-hardware-result` は実機での判定がまだない状態です。

| ID | 作品 | 最初の描画からの待ち時間 | 送る入力 |
|---|---|---:|---|
| `cave` | 洞窟物語 x86 | 14 秒 | Z |
| `mines` | Mines x64 | 8 秒 | 画面中央をクリック |
| `question` | The Question x64 | 18 秒 | 画面座標 (157, 275) をクリック |

座標は Switch で未調整です。テスト対象は `games.json` の 3 本の配布版に限定し、既知の EXE のハッシュを確認します。PC 版の `games.local.json` は読みません。

- PC の `out/device/<ID>/run.json` にビルドのコミットと各ファイルのハッシュを保存します。`sd/` は転送元です。`read-*/` に実機のログ、取得できた画像、`results.json`、`index.html`、レビュー時の `codex.txt` が残ります。ゲームファイルや画像は Git に追加しません。
- SD に作成するのは `switch/autorun-lab-<ID>/` と `switch/wine/drive_c/autorun-lab-<ID>/` です。自動削除は行いません。再テストは新しい ID で行います。
- 終了コード 0 の `observed` は、実行・対象の一致、入力の記録、フレーム増加、画像の変化、終了処理を確認できた状態です。アニメーションでも画面は変わります。操作への反応は画像を見て判断します。音声、実プレイ全体、スリープ復帰は評価しません。
- 終了コード 1 は要確認、失敗、中止、不一致または証拠不足です。画像取得サービスが使えない場合も成功にしません。2 は準備、通信、CLI などのエラーです。実機ログを回収できない場合、実機での合否は未判定です。
- `pc.cmd doctor` の自動テストでは一時フォルダーと合成画像を使います。これらは実機結果に登録しません。
