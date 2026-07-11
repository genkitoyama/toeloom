# statecross — MVVM 状態機械+動画クロスフェード

3状態(intro/main/outro)がループする状態機械。各状態に別の動画が割り当てられ、
遷移時に A/B デッキがクロスフェードする。遷移トリガは **Next ボタン** または
**Holdtime 秒の経過**(Auto トグルで無効化可)。

```
logic(Model)     ShowExt: State/Cross(絶対時刻ベースのフェード計算)/Next()/Tick()
                 state table(実行時状態) + cues table(状態→動画の対応 — 行を足せば状態が増える)
commands(Command) Next ボタン → chopexec → logic.Next()
control(VM)      Auto / Holdtime / Fadetime つまみ
signals(VM)      state/decka/deckb/cross を CHOP チャンネルとして公開
screen(View)     動画3本 → A/B デッキ(VM にバインド) → HUD → out1
```

```
statecross/
├── statecross.toe   # 成果物 — TD で開くのはこれだけ
├── README.md
├── src/             # 再生成スクリプト(make.py / verify_statecross.py)
└── build/           # 中間生成物(git 無視): .toe.dir/.toc/.bkp、cparm/table、snaps/
```

ビルド: `../../.venv/bin/python src/make.py`(lint→build→実機 verify まで一発。
中間生成物は toeloom が `build/` に隔離する)

- クロスフェードは Filter CHOP でなく **Model の `Cross` プロパティ(absTime 計算)** —
  時間発展系 CHOP は headless で進まないが、absTime 式は snap でも実機同様に動く
  (= フェード中の絵を機械検証できる。`toeloom snap ... --frames 30,280,400` で確認済み)。
- 動画は TD 同梱サンプル(Nature/Movie.1-3.mp4)。差し替えは cues table と
  screen 内 mv0-2 の file。playmode は locked(タイムライン同期・決定的)。
  実時間の独立クロック再生にしたい場合は mv0-2 を `playmode='sequential'` に。
