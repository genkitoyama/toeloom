# statecross — MVVM 状態機械+動画クロスフェード

5つの状態がループする状態機械です。状態ごとに別の動画(TD 同梱の Nature サンプル
Movie.1〜5)が割り当てられ、遷移するとクロスフェードで切り替わります。

- 遷移のきっかけは **Next ボタン**、または **Holdtime 秒の経過**(自動遷移は
  Auto トグルで止められます)
- フェードの長さは **Fadetime** つまみ(既定 1秒)

## 構成(MVVM)

```
logic(Model)      ShowExt: State / Weight(i)=動画iの重み / Next() / GotoState() / Tick()
                  state table(現在の状態) + cues table(状態→動画の対応表。行を足せば状態が増える)
                  + tick(heartbeat DAT。Tick() は op 側から呼ばれる — Extension は自分を再スケジュールしない)
commands(Command) Next ボタン → chopexec → logic.Next()
control(VM)       Auto / Holdtime / Fadetime のつまみ
signals(VM)       状態と各動画の重み(w0..w4)を CHOP チャンネルとして公開
screen(View)      動画5本 × 重み(level) → 加算合成 → HUD → out1
```

```
statecross/
├── statecross.toe   # 成果物 — TD で開くのはこれだけ
├── README.md
├── src/             # make.py / verify_statecross.py / show_ext.py(Extension の単一ソース。編集はここ)
└── build/           # 作業用の中間ファイル(git 対象外)
```

再生成: `../../.venv/bin/python src/make.py`(lint → build → 実機 verify まで一発)

TD で開くと、モジュールが Command → Model → ViewModel → View → out1 の順に
1列に並んでいます。各モジュールは Annotate のコメントボックスで囲まれ(上に説明文、
下にノード)、ノードの色もボックスと同じ役割色です:
Model=青 / Command=赤 / ViewModel=緑 / View=橙。最上段に全体説明のヘッダーが
あります。

## クロスフェードの設計 — 重み付きレイヤーミキサー

A/B デッキ方式ではなく、**動画ごとの重み(合計は常に1)を Model が持つ**方式です。
遷移では、いま画面に出ている重みの組をそのまま出発点にして、目標の動画へ直線的に
補間します:

```
W(t) = (1-k)·いまの重み + k·目標動画の重み(=1)      k: Fadetime かけて 0→1
```

出発点が常に「いまの画面そのもの」なので、**フェードの途中でボタンを押しても映像は
途切れません**。2デッキのクロスフェーダーでは、画面上のブレンド済み画像を1つの
デッキに載せられないため、割り込むとどこかのレイヤーが必ずハードカットします
(実測: 隣接フレームの輝度差に 20〜36 のスパイク)。この方式に変えたところ、同じ
条件で最大 9.7 — 通常のフェードと同じ範囲 — まで下がりました。

補足:

- フェードの計算は Filter CHOP ではなく、absTime から計算する Python プロパティ
  です。headless の snap でもライブでも同じ動きになるため、「フェード中の絵」まで
  機械検証できます。
- verify は毎回、次を機械検査します: GotoState の前後で重みが飛ばない(連続)/
  重みの合計が1 / Extension が自分を再スケジュールしていない / heartbeat の配線 /
  範囲外の Weight(i) が 0 を返す。
- 動画の差し替えは cues table と screen 内 mv0〜mv4 の file。playmode は
  locked(タイムライン同期で再現性あり)にしてあります。実時間で独立に再生したい
  場合は `playmode='sequential'` に変更してください。
