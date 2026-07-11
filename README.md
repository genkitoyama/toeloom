# toeloom

> Weave **TouchDesigner** `.toe` files from declarative JSON specs — offline, verified
> against a real TD. MIT licensed. **Not affiliated with Derivative Inc.**
> （以下は日本語。免責事項は末尾参照。）

JSON の spec から TouchDesigner のネットワークを**織り上げる**ツールチェーン。
TD を起動せずに `.toe` を生成し(公式 CLI `toeexpand`/`toecollapse` 経由)、
headless の実機 TD で検証し、PNG スナップショットで**見た目まで**機械検証する。

[td-json-net](https://github.com/genkitoyama/td-json-net) の後継。実戦で使っていた側
(オフライン生成)だけを、fail-closed 設計で一から書き直した(設計判断は後述)。

## インストール

```bash
git clone <this repo> && cd toeloom
python3 -m venv .venv && .venv/bin/pip install -e .
```

前提: macOS + TouchDesigner(`/Applications/TouchDesigner.app`。別の場所なら `TD_APP` で指定)。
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

## CLI

| コマンド | 何をする | TD |
|---|---|---|
| `toeloom lint spec.json` | 構造/型/param/参照の検証。**カタログ不在・未知型はエラー** | 不要 |
| `toeloom build spec.json out.toe` | lint→(cparm/table authoring)→expand→patch→collapse→**生存照合** | CLI のみ*/一部起動 |
| `toeloom verify out.toe [snippet.py]` | headless TD で snippet(既定=全ノードエラー走査)を実行 | 起動 |
| `toeloom snap out.toe /path/top --frames 30,150` | 実機で回して TOP→PNG(+ピクセル統計) | 起動 |
| `toeloom png out.png` | PNG のピクセル実測(白飛び/全消え判定) | 不要 |
| `toeloom probe snippet.py` | `run(OUT)` snippet を素の scaffold で実行(API 調査) | 起動 |
| `toeloom harvest` | 型/param カタログを再収穫+差分レポート | 起動 |

*`cparm_spec`/`table_spec` を含む spec は authoring のため TD を1回起動する。
ユーザーの TD が起動中のときは(多重起動を避けるため)TD を使う操作を拒否/スキップする。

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

## 設計判断

**fail-closed** — 前身の td-json-net で「検証装置が黙って素通しする」事故を繰り返した反省:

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

**持ち込まなかったもの** — route①(TD 内 Python API 経路)、レシピ/アーキタイプ集、
設計ブリーフのリンタ、knobs 回収、ドキュメント7本。理由: 未検証か、効用がコンテキスト
コストに見合わないか、v0.2 で必要になってから移植すれば足りるもの。

## v0.2 ロードマップ

- recipes(検証済みパターン関数)+ compose(モジュール合成)の移植
- ingest(既存 .toe → spec、バイト一致 round-trip)
- regress(ゴールデンイメージ回帰)+ `.tox` 出力
- GitHub Actions CI(TD 不要テストは全部そのまま CI で走る)
- Windows 対応(`td.py` 先頭のプラットフォームブロック差し替えのみで済む設計)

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
