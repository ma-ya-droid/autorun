# Autorun の PC 互換性テスト

Switch に転送し、実機の画面を Codex で確認する手順は [実機での互換性テスト](DEVICE.md) にあります。PC のテストと実機の結果は別々に保存します。

Windows ではクローンのルートで PowerShell を開き、次を実行します。

```powershell
.\tools\pc-compat\pc.cmd doctor
.\tools\pc-compat\pc.cmd all
```

実行後に [最新のレポート](out/latest.html) をブラウザーで開きます。各回の `out/<日時>/` に HTML、CSV、JSON、ホストテストのログ、作品ごとの PNG とログが残ります。出力先と追加作品の設定は Git 管理外です。古い失敗の記録も残るので、再実行の際は日時とコミットを確認してください。

## 何がわかるか

- **Wine での確認**　Debian の x86 / x64 版 Wine で実行します。日本語ロケールと日本語フォントを入れ、各作品を新しいコンテナ内の `C:\検証 ゲーム` にコピーします。元フォルダーは読み取り専用です。外部ネットワーク、ホスト画面、ホストの音声機器は接続しません。セーブと設定の変更はコンテナ終了時に消えます。信頼できる配布物だけを指定してください。
- **Autorun の確認**　この作業ツリーの C コードをホスト向けにコンパイルしてテストします。日本語ロケールと CP932、ファイル名、WoW64 のブリッジ、DLL の管理、ゲーム別の設定が通常の対象です。ランチャー、ランタイム、音声は拡張テストで追加します。個別のスキップは各ログと JSON に記録します。
- **Switch 向けの確認**　専用の Linux ビルド用コピーでランタイム NRO を作れます。PC の Wine は Autorun の変更を読み込みません。Box64 / FEX、実機の GPU、音声、速度、スリープ復帰などは別途検証が必要です。

## コマンド

以下は `.\tools\pc-compat\pc.cmd` の後に指定する引数です。

| 引数 | 内容 |
|---|---|
| `doctor` | Docker イメージ、開発ツール、サブモジュール、判定処理の単体テスト、登録した EXE を確認 |
| `scan` | 起動せずに PE の種類、SHA-256、エンジン候補を表示 |
| `host` | 通常の Autorun ホストテスト 6 本 |
| `games` | ゲームだけを起動。例は `games --only question` |
| `all` | 通常のホストテストと登録作品を実行。引数省略時も同じ |
| `extended` | ホストテスト 9 本と登録作品を実行 |
| `baseline out/<日時>/results.json` | 内容を確認済みの成功結果から通常テスト用の比較基準を保存。既存の基準を置き換えます |
| `compare` | 通常テストを再実行して `out/baseline.json` と比較 |
| `codex` | 比較が失敗した場合だけ Codex CLI に原因調査と修正を依頼し、再テスト |
| `build` | 現在のコミットから Switch 用ランタイムを作成。成果物は `out/build/wine-nx-runtime.nro` |
| `build lab` | 自動検証用の NRO を `out/build/lab/` に作成 |
| `build usb` | Windows 用の仮想環境と、この PC 用の USB 受信アプリを `out/usb/` に作成 |
| `device usb-install <IP>` | 初回だけ NetLoader から USB 受信アプリを SD に新規配置し、読み戻しを確認 |
| `device usb-status` | 専用受信アプリとの往復通信を確認。ゲームは起動しません |
| `device run mines --usb --box64 --repeat 2` | [USB での連続テスト](DEVICE.md)。途中で失敗または要確認になった場合は停止 |
| `device --help` | 実機用の準備、転送、回収と一括実行のコマンドを表示 |
| `device probe <IP>` | hbmenu NetLoader からの実機診断。詳細は [実機テスト手順](DEVICE.md) |
| `novel` | PC の隔離コンテナ内で The Question の日本語表示、本文送り 10 回、選択肢、クイックセーブとロードを検証 |
| `bootstrap` | この PC の Docker イメージを再ビルドして、未導入のサンプルを取得 |

`visible` は観測終了時にプロセスが生きていて、描画とウィンドウを検出したという判定です。タイトル指定がある場合は一致も必要です。白紙、早期終了、既知のエラー表示、DLL 読み込み失敗、未実装 API の呼び出しなどを区別します。未実装のインポート候補のみでは失敗と断定しません。入力前後の画像の差にはアニメーションも含まれます。画面の内容は PNG で確認してください。終了コードは 0 が成功、1 が失敗または要確認、2 が設定・実行エラーです。

## 作品を追加する

`novel` は付属デモの一時コピーにだけ計測用の Ren'Py スクリプトを加えます。本文のハッシュと日本語文字数、選択肢、セーブファイルの作成、ロード後の本文の一致と画面の差を確認し、`out/novel/` に記録します。選択肢を表示した場合は上側を選びます。ゲーム本体とセーブ領域はコンテナの終了時に破棄されます。この結果は PC の計測用デモに限られ、Switch 版での動作は別に確認します。

`games.json` を `games.local.json` にコピーし、テストする作品の情報を編集します。1作品を1フォルダーにまとめてください。異なる作品で同じ `Game.exe` を使う場合も `id` を分けると記録が分かれます。エンジン判定はファイル名に基づく推定です。DLL の追加やゲーム本体の書き換えは行いません。

```json
[
  {"id":"sample", "name":"検証作品", "folder":"Sample", "exe":"Game.exe", "seconds":16, "keys":["Return"]}
]
```

```powershell
.\tools\pc-compat\pc.cmd scan --config games.local.json --library /mnt/d/Games
.\tools\pc-compat\pc.cmd games --config games.local.json --library /mnt/d/Games --only sample
```

この例の対象は `D:\Games\Sample\Game.exe` です。ライブラリを省略すると WSL の `/home/autorun/pc-games` を使います。パスは WSL 形式です。フォルダー内のシンボリックリンクは対象外です。EXE の引数は `args` 配列で、Wine が返す Windows の版は `windows` に `win10`、`win7`、`winxp` のいずれかで指定します。`start` が true なら `wine start /wait /unix` を使います。画面サイズは 1280×720 です。観測時間の半分で最初の画像を保存してから、`click` の座標を左クリックし、`keys` の順番にキーを送ります。両方とも省略可能です。`title` はウィンドウ名に含まれるべき文字列です。`expect_change` は入力前後で画像が変わることを要求します。

## Codex で修正を繰り返す

`pc.cmd codex` はローカルの `test/pc-compatibility` 上で未保存の差分がない場合に使います。通常の比較が失敗したとき、ログイン済みの Codex CLI が失敗したテストの記録を読み、必要なら作業ツリーを修正します。Codex 利用時はモデルに渡された内容が処理されるので、機密情報を含むログは事前に確認してください。ゲーム実行中のコンテナはオフラインです。イメージの定義を変更した場合は再ビルドし、最後にもう一度比較します。修正は最大 1 回です。Git へのコミットやプッシュ、基準結果の更新は行いません。修正内容は `git diff`、調査メモは失敗した回の `codex.txt` で確認します。

## この PC の構成

- WSL2 の専用 Ubuntu 24.04 環境は `AutorunDev`、開発ユーザーは `autorun` です。Docker Engine を WSL 内で動かします。Windows での編集対象はこのクローンです。
- `origin` は個人フォーク、`upstream` は本家です。リポジトリ本体とサブモジュールは `core.autocrlf=false` でチェックアウトします。配布ファイルの改行が変わると検証に失敗します。
- Linux 側の `~/autorun-build` はビルド用のコピーです。ここには直接編集を加えず、Windows の検証ブランチに変更を保存してから `build` を実行します。未コミットの差分やサブモジュールの更新があると停止します。LLVM-MinGW 20260505 と本家指定の switch-dev、Box64、FFmpeg を使います。生成する NRO は開発用です。SD カード一式やブート用ファイルは作りません。
- 検証用の配布物は [開発室Pixelの洞窟物語](https://studiopixel.jp/archives/)、[Simon Tatham の Mines](https://www.chiark.greenend.org.uk/~sgtatham/puzzles/)、[Ren'Py 8.6.2 同梱の The Question](https://www.renpy.org/release/8.6.2) です。取得先と検証時の SHA-256 は `fetch_games.py` にあります。配布物の更新で値が変わったときは配布元を確認してください。ゲームや SDK はこのリポジトリに含めません。
