# statecross — MVVM 状態機械+動画クロスフェード

5状態(TD 同梱の Nature サンプル動画 Movie.1〜5)がループする状態機械。遷移トリガは
**Next ボタン** または **Holdtime 秒の経過**(Auto トグルで無効化可)。遷移時は
Fadetime 秒(既定 1s)のクロスフェード。

```
logic(Model)      ShowExt: State / Weight(i)=動画iの重み / Next() / GotoState() / Tick()
                  state table(現在状態) + cues table(状態→動画 — 行を足せば状態が増える)
                  + tick(heartbeat DAT — Tick() は op 駆動。コード原則1: 自己スケジュールしない)
commands(Command) Next ボタン → chopexec → logic.Next()
control(VM)       Auto / Holdtime / Fadetime つまみ
signals(VM)       state + 重み w0..w4 を CHOP チャンネルとして公開
screen(View)      動画5本 × 重み(level) → 加算合成 → HUD → out1
```

```
statecross/
├── statecross.toe   # 成果物 — TD で開くのはこれだけ
├── README.md
├── src/             # make.py / verify_statecross.py / show_ext.py(Extension の単一ソース — 編集はここ)
└── build/           # 中間生成物(git 無視)
```

ビルド: `../../.venv/bin/python src/make.py`(lint→build→実機 verify まで一発)

ネットワークは **MVVM フロー順の1行レイアウト**(Command→Model→ViewModel→View→out1)。
各モジュールは **Annotate コメントボックス**で囲まれ(上=説明文/下=ノード、重なりなし)、
**COMP ノード色もボックスと同じ役割色**: Model=青 / Command=赤 / ViewModel=緑 / View=橙。
全体説明のヘッダーボックスが最上段にある。

## クロスフェードの設計 — 重み付き N レイヤーミキサー

A/B デッキではなく、**動画ごとの重みベクトル(常に合計1)を Model が持つ**:

```
W(t) = (1-k)·W_captured + k·onehot(target)      k: Fadetime かけて 0→1
```

遷移は「**今の重みベクトルをそのまま起点に**目標へ線形補間」なので、フェード中に
ボタンを押しても出力は**構成上つねに連続** — 2デッキ方式で原理的に避けられない
「割り込み時のハードカット」(実測: 隣接フレーム輝度差 20〜36 のスパイク)が、
この設計では消える(同条件の実測で最大 9.7 = 純粋なフェード/映像モーション帯)。

- フェード計算は Filter CHOP でなく **absTime ベースの Python プロパティ** —
  headless snap でもライブでも同一挙動(=フェード中の絵を機械検証できる)。
- verify は「GotoState 前後で重みベクトルが不変(連続)」「重み合計=1」に加え、
  コード原則の構造検査(Extension に自己スケジュールが無い/heartbeat 配線/
  範囲外 Weight=0)を毎回機械検査。
- 動画の差し替えは cues table と screen 内 mv0-4 の file。playmode は locked
  (タイムライン同期・決定的)。実時間の独立クロック再生は `playmode='sequential'` に。
