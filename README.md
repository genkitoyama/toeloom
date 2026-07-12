# toeloom

> Weave **TouchDesigner** `.toe` files from declarative JSON specs — offline, verified
> against a real TD. MIT licensed. **Not affiliated with Derivative Inc.**
> （以下は日本語。免責事項は末尾参照。）

JSON の spec(=ネットワークの宣言的な記述。Kubernetes の `spec` と同じ発想)から
TouchDesigner のネットワークを**織り上げる**ツールチェーン。
TD を起動せずに `.toe` を生成し(公式 CLI `toeexpand`/`toecollapse` 経由)、
headless の実機 TD で検証し、PNG スナップショットで**見た目まで**機械検証する。

## インストール

```bash
git clone <this repo> && cd toeloom
python3 -m venv .venv && .venv/bin/pip install -e .
```

前提: macOS または Windows + TouchDesigner。macOS は `/Applications/TouchDesigner.app`、
Windows は `C:\Program Files\Derivative\TouchDesigner.<build>`(複数あれば最新)を自動検出
— 別の場所なら `TD_APP` で指定。**Windows は実機未検証**(TD 不要のテストのみ CI の
windows ランナーで検証。パス解決が違ったら `TD_APP`/`TD_SCAFFOLD` で上書きできる)。
同梱のカタログは **TD build 2025.32460** から収穫したもの。別ビルドでは `toeloom harvest`
で再収穫する(ビルドが食い違うと build は**エラーで止まる** — 仕様)。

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

toeloom lint  demo.spec.json            # TD 不要の事前検証(型/param/参照)
toeloom build demo.spec.json demo.toe   # .toe 生成(+collapse 生存照合)
toeloom verify demo.toe                 # headless TD でロード+ノードエラー収集
toeloom snap  demo.toe /project1/demo/out1 --frames 30,150   # 見た目を PNG に
```

`tile` は書かなくてよい(配線グラフから左→右に自動配置)。型は `.n` トークン
(`TOP:level`)でも Python の create 名(`levelTOP`)でもよい。

成果物ディレクトリには **`.toe`(と `external` 指定した .py)だけ**が置かれる。
中間生成物(展開 `.toe.dir`/`.toc`/`.bkp`、authoring した cparm/table、snap の PNG)は
すべて `build/` に隔離される(`--builddir` で変更可)。

## CLI

| コマンド | 何をする | TD |
|---|---|---|
| `toeloom lint spec.json` | 構造/型/param/参照の検証。**カタログ不在・未知型はエラー** | 不要 |
| `toeloom build spec.json out.toe` | lint→(cparm/table authoring)→expand→patch→collapse→**生存照合** | CLI のみ*/一部起動 |
| `toeloom build spec.json out.tox` | 同じ spec を**単体部品(.tox)**として出力 — 唯一のトップCOMPがルートになり、既存プロジェクトにドラッグして使える | CLI のみ*/一部起動 |
| `toeloom verify out.toe [snippet.py]` | headless TD で snippet(既定=全ノードエラー走査)を実行(`.tox` は /project1 に loadTox してから) | 起動 |
| `toeloom snap out.toe /path/top --frames 30,150` | 実機で回して TOP→PNG(+ピクセル統計) | 起動 |
| `toeloom png out.png` | PNG のピクセル実測(白飛び/全消え判定) | 不要 |
| `toeloom probe snippet.py` | `run(OUT)` snippet を素の scaffold で実行(API 調査) | 起動 |
| `toeloom harvest` | 型/param カタログを再収穫+差分レポート | 起動 |
| `toeloom livesync out.toe` | **開いている TD** を保存→動かしたつまみを回収(下記「ライブ微調整」) | 開いている TD |
| `toeloom ingest my.toe -o spec.json` | 逆方向: 既存 `.toe` を spec に逆コンパイル(既定でバイト一致 round-trip) | 不要† |

*`cparm_spec`/`table_spec` を含む spec は authoring のため TD を1回起動する。
ユーザーの TD が起動中のときは(多重起動を避けるため)TD を使う操作を拒否/スキップする
(例外は `livesync` — こちらは逆に、開いている TD が相手)。
†`.toe` を渡すと `toeexpand`(CLI のみ・TD 起動なし)を1回走らせる。展開済み `.toe.dir` を渡せば完全に不要。

## ライブ微調整(TD を開いたまま)— touchdesigner-mcp 連携

生成(バッチ・spec が真実)の対になる**ライブ側**は
[touchdesigner-mcp](https://github.com/8beeeaaat/touchdesigner-mcp)
(MCP サーバー、WebServer DAT 経由・既定 port 9981)に任せ、toeloom は両端だけを持つ:

```bash
toeloom build spec.json out.toe --mcp ~/apps/touchdesigner-mcp-td   # ① 同梱して生成
# ② TD で開く → AI が MCP ツールで param を微調整(人がつまみを触るのも自由)
toeloom livesync out.toe                                            # ③ 保存→つまみ回収
```

- `--mcp` は `mcp_webserver_base` COMP を **external tox 参照**で同梱する。`.toe` には焼かない
  ので、[releases](https://github.com/8beeeaaat/touchdesigner-mcp/releases/latest) の
  `touchdesigner-mcp-td.zip` 展開フォルダを差し替えれば生成済み `.toe` も追従する。
  場所は `$TD_MCP_TOX` でも指定可。
- `livesync` は開いている TD に `project.save()` を打ち込み(**保存先パス照合つき** — 別の
  プロジェクトが開いていたら誤収穫せず中断)、動かしたつまみを kwarg 名つきで回収する。
- つまみ回収は `.toe` ingest(`toeloom ingest`)の上に乗る: 保存済み `.toe` を spec に
  逆コンパイルし、非デフォルトの custom param(=ユーザーが動かしたつまみ)だけを抜き出す。
  `mcp_webserver_base` 自身の cparm はインフラなので回収レポートから除外する。
- 運用は2モードの行き来: **生成/verify/snap は TD を閉じて、微調整は開いて**。
  touchdesigner-mcp は tox↔サーバーのバージョン一致を毎呼び出しで検査する
  (詳細は `src/toeloom/mcp.py` の docstring)。

## spec 文法(要点)

```jsonc
{"add": [
  {"node": "project1/Mgr", "type": "COMP:base",
   // COMP の公開つまみ(TD が authoring する。.cparm 手書きは TD をクラッシュさせる)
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

- **値**: `1.5` 定数 / `{"expr": "...", "default": 0}` 式 / `{"mode": M, "raw": "..."}` 逐語。
- **配線**: `"inputs": {"0": "src"}`。兄弟 COMP→COMP の可視配線は `"comp_inputs"`
  (source は `モジュール名/out1` 形式)。配線で COMP 境界を上(`..`)に跨ぐと lint がエラーにする
  (TD では黙って繋がらない)。
- **DAT 本体**: `"code"`(埋め込み)/ `"external": "logic.py"`(外部 .py 化)。
- **Table DAT のセル**: `"table_spec": {"rows": [[...], ...]}`(TD が authoring)。
- 詳細はソースの docstring(`src/toeloom/patch.py` が文法の一次ソース)。

## Python API — レシピと規模拡大

**1ネットワーク ~10-20 op を超えたら機能ごとに COMP モジュールへ分解する**(TD の
一般的ベストプラクティス)。モジュールの中身は**自由形の spec が基本**で、recipes は
「実機検証済みの定番部品」のライブラリ — 使い分けは損得:

- **土台の層**(制御・出力・合成・分析など、正しさが大事で個性が要らない所)は
  レシピで買う — instancing のフラグや feedback のループ切りのような罠を再発見しない
- **個性の層**(作品の署名になる見た目)は自由形 spec で書く。レシピは plain dict を
  返すだけなので、出力をその場で書き換える・自由形ノードと混在させるのも自由
- 自由形で実機検証を通ったパターンは recipes へ**昇格**する — カタログは過去の検証の
  記録であって、表現の上限ではない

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

- `recipes.py` = 実機検証済みのパターン部品(instancing / feedback / orbit_cam /
  audio_bands / movie / OSC / MIDI / GLSL / text / ABデッキ / beat / annotate /
  MVVM 一式)。ハマりどころはコードに封じ込め済み — docstring が罠の一次ソース。
- 実例: [`examples/statecross/`](./examples/statecross/) — MVVM 状態機械+動画
  クロスフェード(`src/make.py` で再生成。設計解説は同ディレクトリの README)。

## 生成コードの規約(house rules)

生成された .toe を「人が開いて読める・手で直せる」ものにするためのルール。
プロンプト頼みではなく**全部コード化**されている:

- **状態を持つ作品は MVVM 構成**: `R.mvvm_compose()` が以下を自動適用 —
  1行フロー配置(Command→Model→ViewModel→View→out)、**役割色**
  (Model=青 / Command=赤 / ViewModel=緑 / View=橙 — COMP ノード色と Annotate
  囲みボックスが同色)、モジュールごとの説明ボックス(上=説明文/下=ノード)、
  全体ヘッダーボックス。
- **コード原則4か条**(ガードより配置):
  ①状態は op に、計算は Python に、**時間も op に**(Extension は run() で
  自己スケジュールしない — `R.heartbeat()` が op 側から Tick を呼ぶので
  再init でハートビートが増殖しない)
  ②境界は total・内部は fail-fast(式から毎cook 呼ばれる API は範囲外→既定値)
  ③依存は一方向(View→VM→Model)
  ④ガードを書きたくなったらそれは toeloom の仕事(recipes/lint/skeleton へ昇格)。
- **Extension のコード**: `R.extension_skeleton()` の骨格から始め、`external` .py で
  単一ソース化(TD が live sync、不在時は焼き込みキャッシュで動く)。promoted API は
  完全な英単語(`Weight`/`GotoState` — `W`/`Goto` のような省略名禁止)。
- ネットワークの説明は **Annotate コメントボックス**(`R.annotate()` — TD authoring
  済みテンプレートの graft)。ノード下の op comment は既定では使わない。

## 設計判断

**fail-closed** — `.toe` 生成は「生成は通るのにロードで無言で壊れる」罠だらけなので、
検証装置は壊れたら止まるように作ってある:

1. 未知の型トークン = **エラー**(生成は通るのに TD ロードで無言消滅する最悪の罠)
2. カタログ不在 = **エラー**(「検証してない」を clean と報告しない)
3. インストール TD とカタログのビルド不一致 = **エラー**(`.n` トークンはビルド依存)
4. `toeexpand`/`toecollapse` は生成物で成否判定(exit code は成功でも 1)+ stderr を診断に含める
5. collapse 後に再 expand して**全ノードの生存を照合**(survival gate)

override は `--force` / `--allow-build-mismatch` で明示的に。

**spec が安定インターフェース** — Derivative は公式の JSON ベース `.toe` テキスト
フォーマットを開発中(2025 リリース非搭載)。それが来たら差し替わるのは
`patch.py`/`weave.py`(バックエンド)だけで、spec・検証ループ・カタログは生き残る。
本リポジトリはそれまでの橋渡し。

## ロードマップ

recipes+compose の移植、GitHub Actions CI、`toeloom params`、touchdesigner-mcp 連携
(ライブ微調整)、ingest(既存 .toe → spec のバイト一致 round-trip / `livesync` の
つまみ回収もネイティブ化)、`.tox` 単体部品出力、Windows 対応は完了済み。残り:

- regress(ゴールデンイメージ回帰) — recipes/layout/build を変えたとき、構造検証では
  気づけない**見た目のデグレ**(白飛び・全消え・tile 重なり)を snap の知覚差分で機械検出

## 開発

```bash
.venv/bin/python -m unittest discover -s tests   # TD 不要・全テスト
```

テストの核は **decode↔encode 往復**(`tests/decoders.py`): TD が書いた行をデコードし、
toeloom のエンコーダで再エンコードして原文一致を assert する。フォーマット知識の
リグレッションを TD なしで検出する。

## ライセンス / 免責事項

MIT ライセンス([LICENSE](./LICENSE))。

- 本プロジェクトは独立した OSS であり、**Derivative Inc. とは無関係・非公認**です。
  TouchDesigner は Derivative Inc. の商標です。
- `.toe`/`.tox`/`.cparm` は非公開フォーマットで、本プロジェクトは**相互運用目的で
  リバースエンジニアリング**したものです。Derivative のコード・バイナリ・アセットは
  一切同梱していません。ユーザー自身の licensed な TouchDesigner が生成するテキスト
  展開(`toeexpand` 出力)を読み書きします。
- フォーマット解読は [WebToe](https://github.com/frank890417/WebToe)(MIT)の reader
  実装に多くを負っています。謝辞。
- 内部フォーマットは**ビルド依存・非公開**で TD のバージョンにより変わりえます。
  生成物は必ず自分のビルドで verify してから使ってください(toeloom はそれを強制します)。
