# toeloom

> Weave **TouchDesigner** `.toe` files from declarative JSON specs — offline, verified
> against a real TD. MIT licensed. **Not affiliated with Derivative Inc.**
> （以下は日本語。免責事項は末尾参照。）

toeloom は、TouchDesigner のネットワークを JSON で宣言的に書き(このファイルを
**spec** と呼びます)、そこから `.toe` を生成するツールチェーンです。

- 生成に TD の起動は不要です(TD 付属の公式 CLI `toeexpand` / `toecollapse` を使います)
- 生成した `.toe` は、headless の実機 TD に読み込ませて検証できます
- さらに PNG スナップショットを撮り、「見た目」まで機械的に確認できます

## インストール

```bash
git clone <this repo> && cd toeloom
python3 -m venv .venv && .venv/bin/pip install -e .
```

前提: macOS または Windows + TouchDesigner。

- TD の場所は自動検出します(macOS: `/Applications/TouchDesigner.app`、
  Windows: `C:\Program Files\Derivative\TouchDesigner.<build>` の最新)。
  別の場所にある場合は環境変数 `TD_APP` で指定してください。
- Windows は実機未検証です。TD を使わないテストは CI の Windows ランナーで
  通していますが、パスが合わない場合は `TD_APP` / `TD_SCAFFOLD` で上書きできます。
- toeloom は「その TD ビルドにどんな op とパラメータがあるか」の一覧
  (**カタログ**)を持っていて、spec の検証に使います。同梱分は
  **TD build 2025.32460** から採取したものです。別ビルドの TD では
  `toeloom harvest` で採取し直してください。ビルドが食い違ったままだと
  build コマンドはエラーで止まります(安全側に倒す仕様です)。

## クイックスタート

```bash
cat > demo.spec.json <<'EOF'
{"add": [
  {"node": "project1/demo", "type": "COMP:container",
   "children": [
     {"node": "src",  "type": "TOP:noise"},
     {"node": "lev",  "type": "TOP:level", "inputs": {"0": "src"},
      "params": {"brightness1": 1.5}},
     {"node": "out1", "type": "TOP:out",   "inputs": {"0": "lev"}}
   ]}
]}
EOF

toeloom lint  demo.spec.json            # TD 不要の事前検証(型・パラメータ・参照)
toeloom build demo.spec.json demo.toe   # .toe を生成
toeloom verify demo.toe                 # headless TD に読み込ませてエラー収集
toeloom snap  demo.toe /project1/demo/out1 --frames 30,150   # 見た目を PNG に
```

- ノードの座標(`tile`)は書かなくても、配線から左→右へ自動配置されます。
- 型名は `.n` トークン(`TOP:level`)でも Python の create 名(`levelTOP`)でも
  書けます。
- 出力先のフォルダに置かれるのは `.toe`(と `external` 指定した .py)だけです。
  作業用の中間ファイルはすべて `build/` フォルダにまとめられます
  (場所は `--builddir` で変更可)。

## CLI

| コマンド | 何をする | TD の要否 |
|---|---|---|
| `toeloom lint spec.json` | spec の事前検証(構造・型・パラメータ・参照)。カタログが無い/知らない型が出た場合は**エラー** | 不要 |
| `toeloom build spec.json out.toe` | spec から `.toe` を生成し、最後に全ノードが消えずに残っているか照合する | 基本は不要* |
| `toeloom build spec.json out.tox` | 同じ spec を**部品(.tox)**として出力。トップの COMP がルートになり、既存プロジェクトへドラッグして使える | 基本は不要* |
| `toeloom verify out.toe [snippet.py]` | headless TD に読み込ませて検証スニペットを実行(省略時は全ノードのエラー収集)。`.tox` は /project1 に読み込んでから実行 | 起動する |
| `toeloom snap out.toe /path/top --frames 30,150` | 実機 TD で指定フレームまで再生し、TOP を PNG 保存+ピクセル統計を表示 | 起動する |
| `toeloom png out.png` | PNG のピクセル実測(白飛び・真っ黒の判定に使う) | 不要 |
| `toeloom probe snippet.py` | `run(OUT)` を書いたスニペットをまっさらなプロジェクトで実行(TD の API 調査用) | 起動する |
| `toeloom harvest` | カタログを TD から採取し直し、前回との差分を表示 | 起動する |
| `toeloom livesync out.toe` | 開いている TD にプロジェクトを保存させ、動かしたつまみの値を回収(下記「ライブ微調整」) | 開いている TD に接続 |
| `toeloom ingest my.toe -o spec.json` | 逆方向: 既存の `.toe` を spec に変換(既定でバイト一致の round-trip) | 不要† |

\* spec にカスタムパラメータ(`cparm_spec`)や Table の中身(`table_spec`)が
含まれる場合だけ、その部分を TD 本体に書かせるため TD を1回起動します。
なお、あなたが TD を開いて作業中のときは、二重起動を避けるため TD を使う操作は
自動的に拒否またはスキップされます(`livesync` だけは逆に「開いている TD」が相手です)。

† `.toe` を渡した場合は `toeexpand`(CLI。TD の起動なし)を1回使います。
展開済みの `.toe.dir` を渡せば TD は完全に不要です。

## ライブ微調整(TD を開いたまま)— touchdesigner-mcp 連携

toeloom 自体は「TD を閉じてバッチ生成する」道具です。生成した `.toe` を TD で
開いたまま AI に微調整させる**ライブ側**は、外部プロジェクトの
[touchdesigner-mcp](https://github.com/8beeeaaat/touchdesigner-mcp)
(TD 内で動く MCP サーバー。WebServer DAT 経由・既定ポート 9981)に任せ、
toeloom は入口と出口だけを受け持ちます:

```bash
toeloom build spec.json out.toe --mcp ~/apps/touchdesigner-mcp-td   # ① MCP を同梱して生成
# ② .toe を TD で開く → AI が MCP ツールでパラメータを微調整(人がつまみを触るのも自由)
toeloom livesync out.toe                                            # ③ 保存させて、つまみの値を回収
```

- `--mcp` は MCP サーバーの COMP(`mcp_webserver_base`)を **external tox 参照**で
  同梱します。中身は `.toe` に焼き込まれず、
  [releases](https://github.com/8beeeaaat/touchdesigner-mcp/releases/latest) の
  `touchdesigner-mcp-td.zip` を展開したフォルダを参照します。フォルダを更新すれば
  生成済みの `.toe` も追従します。場所は `$TD_MCP_TOX` でも指定できます。
- `livesync` は保存の前に「開いているプロジェクトの保存先が、対象の `.toe` と
  一致するか」を確認します。別のプロジェクトが開いていたら、何もせず中断します。
- つまみの回収は `toeloom ingest` の応用です。保存された `.toe` を spec に逆変換し、
  デフォルト値から動かされたカスタムパラメータだけを抜き出します(同梱した
  MCP サーバー自身のパラメータは対象外)。
- 運用の目安: **生成・verify・snap は TD を閉じて、微調整は TD を開いて**。
  この2つのモードを行き来します。touchdesigner-mcp は tox とサーバーの
  バージョン一致を毎回検査します(詳細は `src/toeloom/mcp.py` の docstring)。

## spec 文法(要点)

```jsonc
{"add": [
  {"node": "project1/Mgr", "type": "COMP:base",
   // COMP の公開つまみ(TD 本体に書かせる。.cparm の手書きは TD をクラッシュさせる)
   "cparm_spec": {"page": "Settings", "params": [
     {"name": "Oscinport", "label": "OSC In Port", "type": "Int", "default": 7000}]},
   // Python Extension(promote したメソッドは op('Mgr').Do() で外から呼べる)
   "extensions": [{"object": "op('./MgrExt').module.MgrExt(me)", "promote": true}],
   "children": [
     {"node": "MgrExt", "type": "DAT:text", "code": "class MgrExt:\n\t..."},
     {"node": "in1", "type": "CHOP:oscin",
      "params": {"port": {"expr": "op('../Mgr').par.Oscinport", "default": 7000}}},
     {"node": "n1", "type": "CHOP:null", "inputs": {"0": "in1"}}
   ]}
],
 "edits": [
  {"node": "project1/lev1", "tile": [120, -40], "params": {"brightness1": 2.0}}
]}
```

- **値は3形式**: 定数(`1.5`)、式(`{"expr": "...", "default": 0}`)、
  TD の内部表現をそのまま書く raw(`{"mode": M, "raw": "..."}`)。
- **配線**は `"inputs": {"0": "src"}`。兄弟の COMP 同士を線でつなぐときは
  `"comp_inputs"` を使います(参照先は `モジュール名/out1` のように、内部の
  Out ノードまで書きます)。配線が COMP の境界を上(`..`)に越える spec は
  lint がエラーにします — TD 上では黙って繋がらないためです。
- **DAT の本文**は `"code"` で埋め込むか、`"external": "logic.py"` で外部
  ファイルにします。
- **Table DAT のセル**は `"table_spec"`。カスタムパラメータと同じく TD 本体に
  書かせて、安全に生成します。
- 文法の一次情報は `src/toeloom/patch.py` の docstring です。

## Python API — レシピと規模拡大

**1つのネットワークが 10〜20 op を超えたら、機能ごとに COMP モジュールへ分解する**
— これは TD の一般的なベストプラクティスです。モジュールの中身は**自由に書く spec
が基本**で、`recipes` は「実機検証済みの定番部品」を集めたライブラリです。
使い分けの基準は単純です:

- **土台の層**(制御・出力・合成・音声分析など、正しさが大事で個性の出ない部分)は
  レシピを使う。instancing のフラグ忘れや feedback のループの切り方といった罠を、
  もう一度踏み直さずに済みます。
- **個性の層**(その作品の見せ場)は自由に spec を書く。レシピの戻り値はただの
  dict なので、その場で書き換えても、自由に書いたノードと混ぜても構いません。
- 自由に書いたパターンが実機検証を通ったら、レシピへ**昇格**させる。レシピ集は
  過去の検証の記録であって、表現の上限ではありません。

```python
from toeloom import recipes as R
from toeloom.weave import build_and_verify

logic = R.logic_comp("logic", "ShowExt", CODE, external="src/show_ext.py",
                     state_rows=[["index", "0"]], heartbeat_every=30)
spec = R.mvvm_compose(
    "show", model=logic,
    commands=R.command_buttons("commands", ["Next"]),
    viewmodels=[R.control_panel("control", [...])], views=[screen],
    wires=[{"to": "screen", "in": "vm", "from": "signals/vmOut"}],
    exports=["screen/out1"],
    overview=("show", "ネットワーク上部のヘッダーボックスに出る説明"))
build_and_verify(spec, "show.toe", verify_snippet)
```

- `recipes.py` の部品: instancing / feedback / orbit_cam / audio_bands / movie /
  OSC / MIDI / GLSL / text / A-B デッキ / beat / annotate / MVVM 一式。
  ハマりどころは部品のコードに封じ込めてあり、その経緯は各 docstring に
  書いてあります。
- 実例: [`examples/statecross/`](./examples/statecross/) — MVVM の状態機械+動画
  クロスフェード。`src/make.py` で再生成でき、設計の解説は同ディレクトリの
  README にあります。

## 生成コードの規約(house rules)

生成された `.toe` を「人が開いて読める・手で直せる」ものにするためのルールです。
プロンプト頼みではなく、toeloom のコードとして実装されています。

**状態を持つ作品は MVVM 構成にする。** `R.mvvm_compose()` が次を自動で適用します:
モジュールを Command → Model → ViewModel → View → out の順に1列へ並べる /
役割ごとの色(Model=青、Command=赤、ViewModel=緑、View=橙)をノードと囲み
ボックスの両方に付ける / モジュールごとに説明ボックスを置く(上に説明文、下に
ノード) / 全体のヘッダーボックスを置く。

**コード原則4か条** — 場当たりのガードではなく、置き場所のルールで守ります:

1. **状態は op に、計算は Python に、時間も op に。** Extension が `run()` で
   自分を再スケジュールするのは禁止です。周期処理は `R.heartbeat()` が op 側から
   呼ぶので、再初期化してもハートビートが増えません。
2. **境界は total、内部は fail-fast。** 式から毎フレーム呼ばれる API は、範囲外の
   入力に対して例外ではなく既定値(0.0 など)を返します。例外は参照している全
   ノードのエラーになるためです。内部のヘルパは普通に例外を出して構いません。
3. **依存は一方向。** View → ViewModel → Model の向きだけ。
4. **ガードを書きたくなったら、それは toeloom 本体の仕事。** recipes / lint /
   skeleton に組み込んで、手元のコードからは消します。

**Extension のコード**は `R.extension_skeleton()` の骨格から書き始め、`external`
で .py ファイルに出して単一ソースにします(TD はそのファイルを live sync し、
ファイルが無い環境では焼き込み済みのキャッシュで動きます)。promote する API 名は
省略しない完全な英単語にします(`Weight` / `GotoState`。`W` / `Goto` は不可)。

**ネットワーク上の説明**は Annotate のコメントボックスで書きます(`R.annotate()`)。
ノードの下に付く op コメントは、既定では使いません。

## 設計判断

**fail-closed** — `.toe` の生成には「生成は成功したのに、TD で開くと何も言わずに
壊れている」という罠が多くあります。そこで toeloom の検証は、確認できないときに
黙って通さず、止まります:

1. 知らない型トークン → **エラー**。typo した型は生成までは通ってしまい、TD で
   開いた瞬間にノードごと消えます(いちばん怖い罠)。
2. カタログが無い → **エラー**。「検証していない」を「問題なし」と報告しません。
3. インストールされた TD とカタログのビルドが違う → **エラー**。型トークンは
   ビルドに依存するためです。
4. `toeexpand` / `toecollapse` の成否は生成物の有無で判定します(これらの CLI は
   成功時も exit code 1 を返すことがあります)。エラー出力は診断に含めます。
5. 生成の最後に `.toe` をもう一度展開し、追加した全ノードが残っているかを
   照合します(survival gate)。

抑止を外したいときは `--force` / `--allow-build-mismatch` を明示します。

**spec が安定インターフェース** — Derivative は公式の JSON ベース `.toe` テキスト
フォーマットを開発中です(2025 リリースには未搭載)。それが出たら、toeloom で
差し替わるのはフォーマットを読み書きする部分(`patch.py` / `weave.py`)だけで、
spec・検証ループ・カタログはそのまま使えます。このリポジトリはそれまでの
橋渡しです。

## ロードマップ

完了済み: recipes+compose / GitHub Actions CI / `toeloom params` /
touchdesigner-mcp 連携(ライブ微調整) / ingest(バイト一致 round-trip。
`livesync` のつまみ回収もこの上で動く) / `.tox` 部品出力 / Windows 対応。

残り:

- **regress(ゴールデンイメージ回帰)** — recipes や layout を変更したとき、
  構造の検証では見えない「見た目の劣化」(白飛び・真っ黒・ノードの重なり)を、
  snap した画像の差分で機械検出する。

## 開発

```bash
.venv/bin/python -m unittest discover -s tests   # TD 不要・全テスト
```

テストの中心は **decode→encode の往復**です(`tests/decoders.py`)。TD が書き出した
行をデコードし、toeloom のエンコーダで再エンコードして、元の1行と完全一致する
ことを確認します。これで、フォーマット知識の退行を TD なしで検出できます。

## ライセンス / 免責事項

MIT ライセンス([LICENSE](./LICENSE))。

- 本プロジェクトは独立した OSS であり、**Derivative Inc. とは無関係・非公認**です。
  TouchDesigner は Derivative Inc. の商標です。
- `.toe`/`.tox`/`.cparm` は非公開フォーマットで、本プロジェクトは**相互運用目的で
  リバースエンジニアリング**したものです。Derivative のコード・バイナリ・アセットは
  一切同梱していません。ユーザー自身の licensed な TouchDesigner が生成するテキスト
  展開(`toeexpand` 出力)を読み書きします。
- フォーマット解読は [WebToe](https://github.com/frank890417/WebToe)(MIT)の reader
  実装に多くを負っています(謝辞)。
- 内部フォーマットは**ビルド依存・非公開**で、TD のバージョンにより変わりえます。
  生成物は必ず自分のビルドで verify してから使ってください(toeloom はそれを
  強制します)。
