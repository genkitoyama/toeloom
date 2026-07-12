---
name: td-tool
description: Generate a real, working TouchDesigner .toe from a short natural-language description. Use when the user describes a TD network / component / tool in a few lines and wants an actual verified .toe file (not pseudocode, not a sketch). Runs a generate→probe→verify→repair loop over the toeloom toolchain so the human writes the intent and Claude supplies every detail (op choice, params, wiring, Extension code, custom params) and self-corrects against a live TD engine.
---

# td-tool — 数行の意図から、動く `.toe` を作る

人間は「何をする道具か」を数行で書くだけ。**op選択・param名・配線・Extension構造・Python・カスタムパラメータ・式参照**は全部こちらが補い、**実機TDで検証して、エラーが出たら直す**まで回す。

ツールチェーンは **toeloom**(`/Users/tozangenki/Documents/dev/toeloom`)。
CLI = `/Users/tozangenki/Documents/dev/toeloom/.venv/bin/toeloom`、
ライブラリ利用(make.py 等)は同 venv の python で `from toeloom import ...`。

| コマンド / API | 役割 | TD |
|---|---|---|
| `toeloom params TOP:comp [operand]` | **param名/メニュートークン/default/範囲を即答**(654型21,843param)。推測しない、まずこれ | 不要 |
| `toeloom lint spec.json` / `spec.lint()` | 構造/型/param/参照の事前検証。**未知型・カタログ不在・境界跨ぎ配線=エラー** | 不要 |
| `toeloom build spec.json out.toe` / `weave.build_toe()` | lint→(cparm/table authoring)→expand→patch→collapse→**生存照合** | 一部起動 |
| `toeloom verify out.toe [v.py]` / `weave.verify_toe()` | headless TD で `run(OUT)` snippet 実行(既定=全ノードエラー走査) | 起動 |
| `toeloom snap out.toe /path/top --frames 30,150` / `snap.snap()` | **見た目の自己検証**: 実TDでNフレーム回しTOP→PNG(+ピクセル統計)。1起動で複数フレーム | 起動 |
| `toeloom png x.png` / `png.stats/sample/mean_abs_diff` | PNG ピクセル実測。白飛び/全消え/mono化は**必ずこれで測る**(目視・バイト長は誤診断) | 不要 |
| `toeloom probe probe.py` / `td.run_in_td()` | API/挙動を実機に聞く(`run(OUT)` を素の scaffold で実行) | 起動 |
| `recipes.py` | **検証済みパターン**(instancing/feedback/orbit_cam/render/COMP出力/audio_bands/movie/OSC/MIDI/GLSL/text/ABデッキ/beat/**logic_comp+command_buttons=MVVM**)。罠はコードに封じ込め済み。**土台の層に使う道具**(該当レシピがあるか見る)— 個性の層は自由形 spec が基本 | — |
| `compose.compose()` | モジュールを親COMPにネスト+wires配線+exports公開 | — |
| `toeloom harvest` | TDビルド更新時のカタログ再収穫+差分レポート(build が不一致を検知したら) | 起動 |
| `toeloom livesync out.toe` / `mcp.exec_python()` | **唯一の TD-open コマンド**: 開いている TD を保存→動かしたつまみを回収(下記「ライブ微調整」) | **開いている TD** |

**fail-closed が既定**: lint エラーでビルドは止まる(`--force`)、TDビルド不一致も止まる(`--allow-build-mismatch`)、ユーザーの TD が起動中なら TD を使う操作は自動で拒否/スキップされる。stale 掃除・toe* の exit 1 対策・式の quote・型トークン正規化(create名も可)は全部ツール側で処理済み — 覚える必要はない。

## ステップ0 — 意図の解像度を上げる(質問→ブリーフ)

数行の指示を受けたら、書き始める前に**構造を変える情報だけ**を確認する(最大2〜4問)。「お任せ」なら既定を採用し、**何を仮定したかを完成報告に明記**する。

| 確認軸 | 聞くこと | 既定(お任せ時) |
|---|---|---|
| 出力 | どこへ出す?解像度/fps | 1280×720 / 60fps、COMP出力(out1) |
| 入力 | 音源/映像/センサ/OSC/MIDI は? | 音=同梱サンプル曲、映像=同梱サンプル動画(recipes 既定) |
| 操作 | ライブで触るつまみは? | 主要パラメータ4〜6個を control COMP の cparm に |
| 見た目 | 参照イメージ・色・動きの質感 | 意図から補完し「対面確認箇所」として報告 |
| 実行環境 | 常設/一時、外部システム連携 | 単体 .toe、外部連携なし |

## 意図→モジュール展開の型(分解の解像度を上げる)

数行の意図を「多くの正しいモジュール」に膨らますのがこの仕事の核心。**8層を上から順に埋めて**モジュール一覧を作る(該当なしの層はスキップ。1レイヤ=1モジュール):

| 層 | 問い | 典型モジュール/recipe |
|---|---|---|
| **入力** | 何が入る? | `movie_in` / `video_dev_in` / `osc_in` / `midi_in` / audiofilein |
| **分析** | 入力から何を抽出?**連続値とイベントの両方** | `audio_bands`(帯域=連続)+ `beat_novelty`(イベント) |
| **変調** | 入力が無くても時間で漂う要素は? | **素数比周期の absTime 式**(`0.12*math.sin(absTime.seconds*2π/7)`) |
| **生成** | 視覚要素は何個?各自の**固有の役割**は? | 3D(`geo_instanced`+`orbit_cam`)/ 2D形状 / データ可視化(chopto)/ 背景(noise) |
| **イベント** | 「瞬間」に反応するものは? | `beat_novelty`→フラッシュ/バースト、キューエンジン(Extension) |
| **合成** | どの順で何合成? | mixer(comp: 背景=over, 光もの=screen/add — 意味で使い分け) |
| **ポスト** | 質感は? | `feedback_trail` / bloom / 色収差 / vignette / hsvadj |
| **制御・出力** | 触るつまみ?出口? | `control_panel`+`local_ctrl` / `out_top` / status(TOP:text) |

**差別化の鉄則**: 各生成レイヤは「**異なるデータ × 異なる見た目**」(op数稼ぎの同型コピーをしない。例: 低音=3D球の脈動、スペクトラム=縦縞、中音=リング、高音=走査バー)。
**規模の目安**: 「音に反応するVJ」の1行 → 入力1+分析2+変調1+生成4-5+イベント1+合成1+ポスト1+制御1 = **10〜12モジュール / 100+ op**。生成層で迷ったら「3D / 2D形状 / データ可視化 / 背景」の4系統、分析層で迷ったら「帯域(連続)+ビート(イベント)」の両方。

**土台はレシピ、個性は自由形**: 分析/合成/ポスト/制御は recipes で済ませ、浮いた往復予算を「その作品の署名になる1〜2モジュール」(自由形 spec / `glsl_top` / `code`)に投資する。意図に固有の名詞があるとき(「和風」「書道のにじみ」等)は最低1モジュールをレシピ外で作る。実機検証を通った新パターンは recipes へ**昇格**する(そのとき対応するチェックリスト項目はこのファイルから削る — SKILL は生きている罠だけを載せる)。

## COMP 構成 — 状態を持つ作品は MVVM で組む

キュー/モード/シーン等の**状態を持つ**作品は MVVM を TD 方言で適用する。TD の cook・式・Parameter CHOP は**データバインディングそのもの**なので MVVM が最も自然(MVP の「Presenter が View を命令的に更新」は cook と喧嘩する)。状態の無い小品には適用しない(層を増やすだけ)。

| MVVM | TD 実装 | recipe |
|---|---|---|
| **Model** | logic COMP: promoted Extension(メソッド=ユースケース)+ state Table DAT。**View 側を一切参照しない** | `logic_comp()` |
| **ViewModel** | Model 状態とユーザーつまみを**バインド可能な信号**に変換: cparm(双方向つまみ)/ 式付き CHOP→`out_chop`(連続)/ 1x1 TOP(イベント) | `control_panel()` + 式付き Constant CHOP |
| **View** | 生成/合成/ポスト/出力モジュール群。**バインドするだけ**(`local_ctrl`/wires/式)— メソッドを呼ばない・logic を参照しない | 生成系 recipes |
| **Command** | 入力→Model の**唯一の**逆方向経路: ボタン/OSC/MIDI → chopexec → `op('../logic').Method()` | `command_buttons()` |

- **組み立ては `R.mvvm_compose(name, model=, commands=, viewmodels=[], views=[], wires=, exports=, overview=(題,説明))` — house rules が全部コードで自動適用される**: 1行フロー配置(Command→Model→VM→View→out)・役割色(`R.MVVM_COLORS`: Model=青/Command=赤/ViewModel=緑/View=橙、ノード色と囲みボックス同色)・モジュールごとの Annotate 囲みボックス(上=説明文/下=ノード、重なりなし)・全体ヘッダー。各モジュール dict に `note`(ボックス本文・日本語可)と任意 `title` を付けるだけ。手動で並べない。
- **Extension のコードは `R.extension_skeleton(class_name)` の骨格から始め、周期処理は `logic_comp(heartbeat_every=N)`**(op 駆動 Tick — コード原則1。onFrameStart は non-realtime snap でも発火することを実測済み=自動進行を snap で検証できる)。
- **Extension の命名規約**: promoted API は完全な英単語(`Weight`/`GotoState`/`StateName` — `W`/`Goto` のような省略・頭文字にしない)。private ヘルパと属性も説明的に(`_state_table()`/`_fade_progress()`/`_fade_from_weights` — `_t()`/`_k()`/`_from` のような1〜2文字・曖昧名は禁止)。例外は TD 慣用の `Tick`(ハートビート)と Command ボタン名に一致させるメソッド(`Next` 等 — cparm 命名規則に縛られる)。読み手は補完なしの TD テキストエディタでコードを読む前提で。
- ロジックが数百行に育ったら Model の中で Clean Architecture の依存規則を適用: 純粋 Python を `external` .py に出し(**TD 非依存=単体テスト可能**)、TD API に触る面を Extension に薄く残す。
- 実例: `toeloom/tests/test_integration.py` の `build_mvvm_spec()`(最小形)と `toeloom/examples/statecross/`(状態機械+動画クロスフェード — absTime 計算の Cross プロパティで**フェードを snap で機械検証できる**実戦形)。

## コード原則 — ガードより配置(生成コードの4ルール)

場当たりのガードを増やさない。ガードの大半は「責務の置き場所」のルールで構造的に消す:

1. **状態は op に、計算は Python に、時間も op に。** 永続状態は Table/param。Python はその状態の上の関数。スケジューリング/イベントは op — **Extension は run() で自己スケジュールしない**(再init で旧チェーンが増殖し、同じテーブルを N 倍速で叩く — 実測)。周期処理は素の `Tick()` メソッド+`R.heartbeat()`(または `logic_comp(heartbeat_every=N)`)で op 側から呼ぶ: 呼び先が常に現行インスタンスなので世代ガード自体が不要。インスタンス属性は「消えても無害なキャッシュ」だけ(再init で消える)。
2. **境界を越える関数は total、内部は fail-fast。** 毎cook で引かれる経路(式・property)は範囲外→0.0 等の既定値で受け流す(例外は全 consumer の node error になる — cues 行削除で実際に踏んだ)。イベント起点のコマンド(`GotoState` 等)は入力を丸めるがプログラマエラーは落ちてよい(見える失敗が健全・verify が捕まえる)。private ヘルパは素直に例外を出す。
3. **依存は一方向**(MVVM 節の再確認): View→VM→Model。ガードが生えやすいのは依存が双方向になった場所。
4. **ガードを書きたくなったら、それは toeloom の仕事。** 動いたら recipes/lint/skeleton に昇格し、コードとチェックリストから消す(チェックリストは縮むのが健全)。

## ループ(毎回これを回す)

1. **意図を構造に翻訳** — 役割ごとの COMP、データフロー、公開メソッド、つまみを列挙。
2. **spec を書く** — モジュールの中身は**自由形 spec が基本**(654型どれでも生で書ける)。土台の層(制御/出力/合成/分析)は recipes で正しさを買い、状態持ちの全体は `mvvm_compose()` で合成。ロジックは Extension クラス(子 `DAT:text`)に寄せる。`tile` は書かない(自動配置)。
3. **未知の param名/op名は推測せず `toeloom params`** で照合。カタログで分からない**挙動**だけ `toeloom probe`。
4. **`toeloom lint` → `toeloom build`**。lint エラーは spec の直し方をそのまま教える。
5. **verify snippet** で公開メソッドを実際に呼び、状態とエラーを確認(`toeloom verify`)。
6. **見た目が仕様の一部なら `toeloom snap`** — 序盤と後半(f30,150 等)を撮り、画像を Read で見て意図と照合。消えていたら中間 out を順に撮って原因 op を二分探索。数値判定は `toeloom png`。
7. **エラーを読んで直す → 再ビルド**を無エラーになるまで(TDのエラー文がそのまま直し方を教える)。
8. **正直に報告** — 何を補ったか、headless で確認できない箇所(エッジ発火・動き)を明示。

## ライブ微調整 — TD を開いたまま [touchdesigner-mcp](https://github.com/8beeeaaat/touchdesigner-mcp) で往復

生成(TD 使い捨て起動・spec が真実)とライブ操作(開いている TD を WebServer DAT 経由で触る)は責務が真逆で補完関係。開いている TD は touchdesigner-mcp の MCPツール(param get/set・ノードCRUD・Python実行)で操作する(`.mcp.json` 設定済み・既定 port 9981)。

1. **同梱して生成**: `toeloom build spec.json out.toe --mcp ~/apps/touchdesigner-mcp-td` — `mcp_webserver_base` COMP を external tox 参照で同梱(`.toe` に焼かない)。tox は [releases](https://github.com/8beeeaaat/touchdesigner-mcp/releases/latest) の `touchdesigner-mcp-td.zip` を展開して置いておく(`$TD_MCP_TOX` でも指せる)。
2. **TD で開いてライブ微調整**: 人がつまみを触る/AI が MCP ツールで param を追い込む。
3. **回収**: `toeloom livesync out.toe` — 開いている TD に `project.save()` を打ち込み(**保存先パス照合つき** — 別プロジェクトの誤収穫は中断)、動かしたつまみを kwarg 名つきで回収 → アーキタイプ引数/既定値に書き戻して以後の生成に焼き込む。

**注意点2つ(運用の前提)**:

- **モード分離**: build/verify/snap/probe は TD 起動中は拒否される(プロセスガード)。生成・検証は TD を閉じて、微調整は開いて、の2モードを行き来する。ライブ中に使えるのは `livesync` だけ。
- **バージョンゲート**: touchdesigner-mcp は毎ツール呼び出しで tox↔server のバージョン一致を検査し、不一致は即失敗。npx の server が上がったら zip も取り直して**展開フォルダごと**差し替える(tox は隣の `modules/` を相対参照 — フォルダ構造を崩さない。external tox 参照なので生成済み .toe にも自動で追従)。

(knobs 回収は `toeloom ingest`(.toe→spec 逆コンパイル)の上でネイティブに動く: 保存済み .toe から非デフォルトの custom param=動かしたつまみだけを抜く。`mcp_webserver_base` 自身の cparm は除外。既存 .toe のリファクタや構造の収穫にも `toeloom ingest my.toe -o spec.json` が使える。)

## spec クックブック

```jsonc
{"add": [
  {"node": "project1/Mgr", "type": "COMP:base",
   "extensions": [{"object": "op('./MgrExt').module.MgrExt(me)", "promote": true}],
   "cparm_spec": {"page": "Settings", "params": [
     {"name": "Oscinport", "label": "OSC In Port", "type": "Int", "default": 7000}]},
   "children": [
     {"node": "MgrExt", "type": "DAT:text", "code": "class MgrExt:\n\tdef __init__(self,o):\n\t\tself.ownerComp=o\n\tdef Do(self):\n\t\t..."},
     {"node": "in1", "type": "CHOP:oscin",
      "params": {"port": {"expr": "op('../Mgr').par.Oscinport", "default": 7000}}},
     {"node": "n1", "type": "CHOP:null", "inputs": {"0": "in1"}}
   ]}
]}
```

- **型**: `.n` トークン(`TOP:level`)でも create名(`levelTOP`)でも可(lint が正規化・照合)。
- **値**: `1.5` 定数 / `{"expr": "...", "default": 0}` 式 / `{"mode": M, "raw": "..."}` 逐語。
- **配線**: `"inputs": {"0": "src"}`(index順が switch/merge で意味を持つ)。兄弟COMP→COMP は compose の `wires`(comp_inputs)。
- **DAT本体**: `"code"` 埋め込み / `"external": "src/logic.py"` で外部 .py 化(.toe の隣に配達され DAT が live sync。ファイル不在時は焼き込んだ .text キャッシュで動く=verify/snap 無問題)。Table DAT のセルは `"table_spec"`。
- **ネットワークの説明は `R.annotate(node, title, body, tile=(x,y,w,h), color=(r,g,b))`**(コメントボックス=Annotate COMP を graft。合成不可の~70ファイル内部を同梱テンプレートから移植。改行は word wrap 任せ)。ノード下の `"comment"` フィールドもあるが**ボックスと併用すると散らかる — 既定は annotate のみ**(`role` は spec 内ドキュメントでネットワークには出ない)。`"color": [r,g,b]` でノード色。日本語OK(UTF-8 BOM 規約は封じ込め済み)。
- **promote されたメソッド**(大文字始まり)は `op('Mgr').Do()` で外から呼べる。クラス内の跨ぎ参照は `ownerComp.op('../Sibling')`。

**1ネットワーク ~10-20 op を超えたら機能ごとに COMP モジュールへ分解**(閾値は構造の
ベストプラクティスであって「レシピを使え」ではない)。モジュールの中身は自由形と
レシピの混在が普通:

```python
from toeloom import recipes as R
from toeloom.compose import compose          # 状態持ちなら R.mvvm_compose
from toeloom.weave import build_and_verify
audio = R.audio_bands("audio")                        # 土台の層: レシピで正しさを買う
scene = {"node": "scene", "type": "COMP:base",        # 個性の層: 自由形 spec
         "children": [R.local_ctrl(), {"node": "wave", "type": "TOP:glsl", ...}, ...]}
spec = compose("show", [control, audio, beat, scene, fx],
               wires=[{"to": "scene", "in": "instIn", "from": "audio/bLow"},
                      {"to": "beat", "in": "specIn", "from": "audio/specOut"}],
               exports=["fx/out1"])
res = build_and_verify(spec, "show.toe", verify_snippet)   # lint error なら build せず blocked
```

実例: `toeloom/tests/test_integration.py` の `build_show_spec()`、`examples/statecross/`
(signals/screen モジュールはほぼ自由形 — レシピは骨格と土台だけ)。
**設計原則**: 信号はモジュール内に閉じ、跨ぐのは wires / ローカルpull(`local_ctrl`)/ 式参照を**数本だけ**。`op('../other')` を散らさない — まず同じ階層に引いてからローカル参照(lint が境界跨ぎ配線を error にする)。

## ハマりどころチェックリスト(生きている罠のみ — コード化済みの罠は recipes の docstring が一次ソース)

1. **cparm の名前規則**: 先頭大文字+以降は小文字と数字のみ。`OscInPort` は **TD が拒否** → `Oscinport`+`label:"OSC In Port"`。(authoring 自体は `cparm_spec` で安全 — 手書き `.cparm` は TD をクラッシュさせるのでツールが禁じている。)
2. **COMP出力を外から配線**するには source = `COMP名/out1`(内部 Out op への深いパス)。`COMP名` だけは "Not enough sources"。COMP の出力は `out_top`/`out_chop`(Out op)で公開 — 内部 Null を指すと無接続。
3. **CHOP はパスから引けない**(Select CHOP に `chop` param は無い)→ 配線か `local_ctrl`(Parameter CHOP)。Select **TOP** は `top` パスで引ける。
4. **chopexec/timer のエッジ"発火"は headless で再現不可** → コールバックが呼ぶメソッドを**直接呼んで**状態を検証し、発火自体は対面確認として報告。OSC 受信だけは例外: 検証スニペット内から `socket` で 127.0.0.1 に送れば**実発火まで機械検証できる**。MIDI はデバイスが無く warning が出るのが正常(構造検証まで)。
5. **カスタムPulseボタン→メソッド発火は `command_buttons()`**(parexec 不発/valuechange 罠/stub は封じ込め済み)。信号経路は `par.Btn.pulse()` で headless 検証可、最終 dispatch のみ対面。重いI/Oはメソッド内で `run('...', delayFrames=N)` に遅延。手書きするなら **parchop の `ops='.'` は自opを見る空振り**(正= `../<自COMP名>`; 実測でチャンネル0本)に注意。
6. **Execute系DAT は、ONのイベントtoggleに対応コールバックが無いと実行時エラー**(load 検証では出ない=headless不可視)。①使わないイベントtoggleを明示 off(`DAT:chopexec` の `valuechange` は**既定ON**)、②全標準コールバックの stub を入れる。逆に **Execute DAT は使うイベントの on を忘れない**(`framestart` は既定off)。**外部API/HTTPは Web Client DAT の `reqmethod` を `get`** に(既定だと 403)。
7. **状態表示は Str cparm より `TOP:text`→`TOP:out`(ノードサムネ)が TD流**。サムネは `comp.par.opviewer = './out1'`+`comp.viewer=True` — **`'out1'` 単体だと親ネットワークの同名opを拾う**(opviewer/parexec の `op`/parchop の `ops` 等の相対パス共通の罠。自COMPの子は `./`)。
8. **`subprocess` は GUI アプリの PATH に Homebrew が無い** — 外部CLI(yt-dlp/ffmpeg等)は絶対パス候補で探し、`env['PATH']` に `/opt/homebrew/bin:/usr/local/bin` を足す。
9. **時間発展系 CHOP(lfo/lag/trigger)は headless で状態が進まない**。確実に動く3経路: (a) audiofilein 系 timesliced チェーン (b) **TOPチェーンに埋め込む**(chopto で画像化 — `beat_novelty` が実例) (c) **absTime 式**(TOP param で毎フレーム再評価される — drift/LFO の代替)。エンベロープ整形も feedback trail(decay)で TOP 側に寄せる。
10. **headless verify(frames=0)は構造まで**(param解決/CHOP・SOP値/解像度/node_errors/op数/配線)。**静止フレームの見た目は snap で機械検証できる**が、**動き・トレイル蓄積・エッジ発火**は GUI 対面。snap は**序盤と後半の両方**を撮る(音声反応/周回カメラ/無照明レンダのバグは後半・実測でしか出ない — 照明忘れの真っ黒レンダは node_errors ゼロで通る)。
11. **Circle/Rectangle TOP の `centerx/y` は 0=中心**(±0.5=端)。「0.5=中心」と思うと被写体が画面外=真っ黒。生成TOP の既定は **bgalpha=0**(透明)— 最終出力には黒背景を敷く。
12. **生成系TOP(入力なし)は `outputresolution='custom'`+`resolutionw/h` 必須**(既定 'useinput' はプロジェクト既定に落ちる)。**非商用ライセンスは 1280x720 上限に黙ってクランプ** — 解像度切替の検証は上限内で。**pixel解像度と aspect は別メタデータ**: custom 解像度の fit には `outputaspect='resolution'` を明示(1x1由来チェーンは aspect 1:1 のまま=layout 系で正方形に潰れる)。
13. 新規 **Table DAT は空行1つを持つ**ことがある(`numRows`=1, セル "")。`[0,0]` を使うなら必要に応じ seed。**メディアは空 file でロード可**(構造検証はプレースホルダで進める)。
14. **promote された Extension は callable/property のみ外から見える**(生の self 属性は AttributeError → verify 全体が落ちる)。検証は promote メソッド/property 経由で。**自前 snap スニペットの `runs.kill()` や同一フレーム複数 save はハングする** — 複数時点の撮影は必ず `toeloom snap`。自己再スケジュールする Extension(Tick)は Auto トグルを 0 にして止める(Tick 自体は回してよい)。
15. **headless verify(frames=0)で CHOP チャンネルを `op[...]` で読む前に、その CHOP を `cook(force=True)`**(onStart 時点は未 cook で None が返る — MVVM e2e で実測)。小さい CHOP なら安全(ハング罠は重い同期 cook の話)。param **式**の `.eval()` は依存を自動 cook するので不要。なお **frames=0 でも起動〜quit の間に数フレームは cook する**(実測4 — onFrameStart も数回発火する)。時刻/フレーム依存の assert は同一 `run()` 呼び出し内で完結させること。

## 検証スニペットの型

```python
def run(OUT):
    import json
    res, base = {}, '/project1/<container>'
    m = op(base + '/Mgr')
    res['promoted'] = callable(getattr(m, 'Do', None))   # promote 確認
    m.Do(); res['state'] = op(base + '/Mgr/t1')[0,0].val # 公開メソッド→状態
    errs = []
    def walk(o):
        for c in o.children:
            if c.name == 'td_run':
                continue
            try: e = c.errors(recurse=False)
            except Exception: e = ''
            if e: errs.append([c.path, e])
            walk(c)
    walk(op(base)); res['node_errors'] = errs            # 期待: []
    json.dump(res, open(OUT, 'w'), indent=1, default=str)
```

(`c.errors(recurse=False)` を使う — `c.error()` は非推奨で tdError。全ノード走査だけなら `toeloom verify` の既定 snippet で足りる。)

## スコープの正直さ

- これは**「同じ仕事をする等価ツール」を意図から生成**するモード。細部はオリジナルと違ってよい。
- 既存 `.toe` を参考にしたい時は `toeexpand` して実コード/param/配線を直接読み、spec に起こして build し直す。
- 完成したら「人間が書いた行数 / こちらが補った詳細 / 確認できなかった箇所」を簡潔に報告する。
