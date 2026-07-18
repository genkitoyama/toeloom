# multi-route-player — 現場検証用マルチルーティング音再生

音ファイルを最大 **7 個**スロットで持ち、スロットごとに:

- **モノラル/ステレオ** の切替
- **どの出力ch(1..6)へ流すか** を **複数選択**
- 共通音量、Play/Cue

を実行中に切り替えられる音再生ツールです。1本の BGM を L と R で別スピーカーに
出したい、同じファイルを ch1・ch3・ch5 に同時に流したい、といった現場での
配線・鳴り方の検証に使います。

**元ネタ**: [channel-player-max/multi-route-player.maxpat](https://github.com/genkitoyama/OPENHUB-Plural-Ensemble-Show-Controller/tree/main/channel-player-max) の TD 移植です(Show
Controller / OSC とは無関係な独立ツール)。Max 版の設計意図・現場ノート(モノラル
ファイル問題、L→複数ch同時出力の必要性など)はそちらの README を参照してください。

## 使い方

1. `multi-route-player.toe` を TD で開く。
2. `/project1/mrp` を開き、`slot1..slot7` の各 COMP のパラメータダイアログから:
   - **File** — 音ファイルを選ぶ
   - **Play** — 再生 ON、**Cue** — 頭出しパルス
   - **Stereo** — OFF なら R 系統がまるごと無音(=モノラル扱い)
   - **Volume** — 0.0〜1.0
   - **L1..L6 / R1..R6** — L/R それぞれ「どの出力chに出すか」の複数選択トグル
3. マスター `mrp` の cparm で:
   - **Dspon** — 音を出す/止めるマスタースイッチ(audiodevout.active に bind)
   - **Playall** — 全スロットに `Play=True` + `Cue.pulse()` を送る
   - **Stopall** — 全スロットに `Play=False`
4. 出力デバイスは TD の **Preferences → Audio** で 6ch 以上のものを選ぶ。

## 構成

```
/project1/mrp                          — マスター COMP
├── cparms: Dspon / Playall / Stopall
├── slot1..slot7                       — 各ファイルスロット
│   └── cparms: File / Play / Cue / Stereo / Volume / L1..L6 / R1..R6
├── busMix       — 全スロット出力を index-add
├── audioOut     — audiodevout(active=Dspon)
└── pulseCb      — DAT:parexec: Playall/Stopall を全スロットへ cascade
```

```
multi-route-player/
├── multi-route-player.toe   # 成果物 — TD で開くのはこれだけ
├── README.md
├── src/make.py              # ジェネレータ
└── build/                   # 作業用の中間ファイル(git 対象外)
```

再生成: `../../.venv/bin/python src/make.py` (lint → build → 実機 verify 一発)

## 信号経路 — Math CHOP の計算源は wire で可視化

Max パッチでの `sfplay~ → *~(音量) → *~(モノステ切替) → *~(chゲート) → dac~` を、
TD の CHOP ネットワークで組み直したものです。**Math CHOP の計算源(音量やトグル値)
は `params.gain` の expr で埋めず、Parameter CHOP から wire で入力ピンに繋ぐ形**
にしています。ノード面を見るだけで値がどこから来て何に掛かっているか読める、
というのが狙いです(expr で埋めると gain=1 の pass-through Math に見えてしまう)。

スロット内(1つあたり):

```
ain(audiofilein 2ch)
  ├── srcL(select chan1) ────────── mixedL(mul) ─── outL_i(mul) ┐
  │                                    ↑                          │
  │                                   vol                          │
  │                                    ↑                          ├── bus_i(add) ─┐
  pars(parameter chop, 全 cparm)      pars                        │                │
  │   ├── vol(select "Volume") ─────► vol                         │                │
  │   ├── stMode(select "Stereo") ──► rMask(mul,×vol) ──► mixedR ─┤                │
  │   ├── routeL_i(select "L_i") ──────────────────────► outL_i    │               │
  │   └── routeR_i(select "R_i") ──────────────────────► outR_i ──┘                │
  └── srcR(select chan2) ────────── mixedR(mul,×rMask) ─── outR_i(mul) ┘           │
                                                                                   │
                                     bus1..bus6 ─► pack6ch(merge) ─► out1(6-ch bus)
```

各行の意味:

| ノード | 役割 |
|---|---|
| `ain` | audiofilein — File/Play/Cue は cparm から expr で bind(境界) |
| `srcL` / `srcR` | ain の chan1/chan2 を分離 |
| `pars` | Parameter CHOP — slot の cparm を全部チャンネル化した「値の卸元」 |
| `vol` | pars から `Volume` を取り出したチャンネル |
| `stMode` | pars から `Stereo` を取り出したチャンネル(0/1) |
| `rMask` | `vol × stMode` = R 側の最終ゲイン(Stereo=OFF なら 0 で R 全消し) |
| `mixedL` / `mixedR` | 音源に音量を掛けた post-volume 信号 |
| `routeL_i` / `routeR_i` | pars から `L_i` / `R_i` トグル値を取り出し |
| `outL_i` / `outR_i` | `mixedL × routeL_i` / `mixedR × routeR_i` — 出力ch別ゲート |
| `bus_i` | `outL_i + outR_i` — 出力ch i の最終バス |
| `pack6ch` | bus1..bus6 を 6ch にパック |
| `out1` | スロット出力(CHOP:out) |

境界(信号フローの一部ではない bind)は expr のまま:
- `audiofilein.file / .play / .cuepulse` ← 各スロット cparm
- `audiodevout.active` ← master の Dspon
- `DAT:parexec` の Playall/Stopall → 全スロットの Play/Cue

**モノラルファイル注意**: `audiofilein` は読み込んだファイルの ch数がそのまま
出るため、モノラルファイルを読むと `chan2` が存在せず `srcR` は 0 チャンネルに
なります(Max 版の「1ch再生問題」と同じ挙動)。Stereo=OFF なら R 系統は
どのみち rMask=0 で無音になるので実害はありません。

## 実装メモ

- **`op('..')` の trap**: 内部の binding は `op('../<parent name>')` の形で書きます。
  bare `op('..')` は TD 実機では親 COMP を指しますが、spec.lint はもう1階層上を
  指すと解釈します(recipes.control_panel の docstring 参照)。両者が一致する
  `../<parent name>` を使えば lint も TD も同じノードを見ます。
- **cparm 名**: 先頭大文字・以降小文字(TD の制約)。`L1`〜`L6`, `R1`〜`R6` は
  内輪では小文字の方が良さそうですがトグル名の一貫性のため `Ln`/`Rn` にしています。
- **命名規約**: ノード名は「値の中身/役割」が伝わる名前を優先(例: `bus1` は
  出力ch1 の最終バス、`rMask` は R 側マスク)。TD 面で流れが追えるようにする
  ためで、この規約は toeloom 全体のスタイルというよりこの例の方針です。

## 主な TD 実装差 (Max 比)

| Max | TD |
|---|---|
| `opendialog` でファイル選択 | slot cparm `File`(TD 標準のファイル選択UI) |
| `*~` で音量/ゲート | `CHOP:math chopop=mul` を wire 入力で |
| `ezdac~` の DSP スイッチ | master cparm `Dspon` → `audiodevout.active` |
| `toggle` × 6 で複数ch選択 | slot cparm `L1..L6`/`R1..R6` (Toggle) → Parameter CHOP |
| `sfplay~ 2` を常時 2ch 読み | `audiofilein` + `Select chan1/chan2` |
| loadbang で自動 DSP ON | `Dspon` cparm 既定 True |
