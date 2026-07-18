"""multi-route-player.toe — channel-player-max/multi-route-player.maxpat の TD版。

元 Max パッチ（Show Controller / OSC とは無関係な現場検証ツール）と同じ機能を
TouchDesigner の CHOP ネットワークで再現する:

- 音ファイルを最大 MAX_FILES(=7) 個スロットで保持
- スロットごとに「モノラル/ステレオ」トグルと「どの出力ch(1..CHANNEL_COUNT=6)へ
  流すか(複数選択可)」を実行中に切替
- 音量はスロットごとに1つ（L/R共通、ライン別調整は無し）
- マスターに DSP ON/OFF・全ファイル頭出し再生・全部一斉停止

TD ならではの実装差:
- ファイル選択は Max の opendialog ではなく、各スロット COMP の File cparm
  （TD のパラメータダイアログ上でファイル選択ボタンが出る標準UI）。
- 再生/停止/頭出しは cparm(Play=Toggle, Cue=Pulse)。マスターの Playall/Stopall は
  DAT:parexec の onPulse で全スロットの Cue.pulse() / Play.val = True/False を叩く。
- 音の合流は CHOP:math(chopop=add) で 6ch を index-align で加算。
- audiodevout の active を master の Dspon に bind すれば ezdac~ の代わりになる。

信号経路（スロット内）— **Math CHOP の計算源は Parameter CHOP + wire で可視化**
（[[feedback-math-chop-wire-inputs]]: expr で隠さず、ネット面で値の流れが読める形にする）:

    ain --srcL---------------------\\
                                    mixedL --outL_i(mul)-+
    pars --vol--------------------+                       +--bus_i(add)--> pack6ch --> out1
                                  |                       |
                  --stMode--rMask--mixedR --outR_i(mul)---+
    ain --srcR---------------------/
    pars --routeL_i / routeR_i --> outL_i / outR_i の gain 入力

信号経路（マスター）:
    slot1/out1 ... slot7/out1 -> busMix(math chopop=add, 6ch) -> audioOut(audiodevout)

Max オリジナル同様、モノラルファイルを読むと chan2 が存在しない可能性がある点は
そのまま踏襲（Stereo=OFF なら実質モノラル動作なので問題は出にくい）。

参照ルール — recipes.control_panel の trap: bare `op('..')` は TD 実機では
親 COMP を指すが、spec.lint はもう1階層上を指すと解釈する。両者が一致する
`op('../<parent name>')` を使う。
"""
import json
import sys
from pathlib import Path

from toeloom.weave import build_and_verify

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent

MAX_FILES = 7
CHANNEL_COUNT = 6
INIT_VOLUME = 0.8
MASTER = "mrp"


def slot_spec(idx):
    """Return the spec node for slot{idx} (idx 1..MAX_FILES).

    Control values (Volume/Stereo/L_i/R_i) flow via Parameter CHOP + Select →
    wired into Math CHOP inputs — not baked into Math's `gain` expression —
    so the value pipeline is readable on the network face.
    """
    slot = "slot%d" % idx
    Pref = "op('../%s')" % slot                       # lint-safe cparm ref for boundary binds

    cparms = [
        {"name": "File", "type": "File", "default": "", "label": "Audio File"},
        {"name": "Play", "type": "Toggle", "default": False, "label": "Play"},
        {"name": "Cue", "type": "Pulse", "label": "Cue (rewind & play from start)"},
        {"name": "Stereo", "type": "Toggle", "default": False,
         "label": "Stereo (OFF=mono; R muted)"},
        {"name": "Volume", "type": "Float", "default": INIT_VOLUME, "min": 0.0, "max": 1.0,
         "label": "Volume (L/R共通)"},
    ]
    for ch in range(1, CHANNEL_COUNT + 1):
        cparms.append({"name": "L%d" % ch, "type": "Toggle", "default": False,
                       "label": "L → out%d" % ch})
    for ch in range(1, CHANNEL_COUNT + 1):
        cparms.append({"name": "R%d" % ch, "type": "Toggle", "default": False,
                       "label": "R → out%d" % ch})

    children = [
        # Boundary bind: File/Play/Cue are non-signal (string/toggle/pulse) —
        # expr on audiofilein is the idiomatic form.
        {"node": "ain", "type": "CHOP:audiofilein",
         "params": {
             "file": {"expr": "%s.par.File.eval() or ''" % Pref, "default": ""},
             "play": {"expr": "%s.par.Play" % Pref, "default": 0},
             "cuepulse": {"expr": "%s.par.Cue" % Pref, "default": 0},
             "repeat": "on",
             "playmode": "locked",
             "volume": 1.0,
         },
         "role": "audio source (file/play/cue bound to slot cparms — boundary)"},

        {"node": "srcL", "type": "CHOP:select", "inputs": {"0": "ain"},
         "params": {"channames": "chan1"},
         "role": "L channel of the audio source"},
        {"node": "srcR", "type": "CHOP:select", "inputs": {"0": "ain"},
         "params": {"channames": "chan2"},
         "role": "R channel (missing if mono file — 0-chan; harmless with Stereo=OFF)"},

        # Control side: Parameter CHOP + per-parameter Select — every value
        # that will multiply into the audio is visible as a wired CHOP.
        {"node": "pars", "type": "CHOP:par",
         "params": {"ops": "../%s" % slot, "custom": 1, "builtin": 0},
         "role": "pull slot cparms as channels (source for wire-based gains)"},
        {"node": "vol", "type": "CHOP:select", "inputs": {"0": "pars"},
         "params": {"channames": "Volume"},
         "role": "Volume as a channel"},
        {"node": "stMode", "type": "CHOP:select", "inputs": {"0": "pars"},
         "params": {"channames": "Stereo"},
         "role": "Stereo mode (mono=0, stereo=1) as a channel"},
        {"node": "rMask", "type": "CHOP:math", "inputs": {"0": "vol", "1": "stMode"},
         "params": {"chopop": "mul", "align": "auto", "match": "index"},
         "role": "R-side final gain = Volume × Stereo (0 when Stereo=OFF ⇒ R muted)"},

        # Wired multiplications: audio (L/R) × Volume [/ × Stereo] via chopop=mul.
        {"node": "mixedL", "type": "CHOP:math", "inputs": {"0": "srcL", "1": "vol"},
         "params": {"chopop": "mul", "align": "auto", "match": "index"},
         "role": "L × Volume (post-volume L)"},
        {"node": "mixedR", "type": "CHOP:math", "inputs": {"0": "srcR", "1": "rMask"},
         "params": {"chopop": "mul", "align": "auto", "match": "index"},
         "role": "R × (Volume × Stereo) (post-volume R, muted when mono)"},
    ]

    # Per-output-channel routing: (mixedL × L_i) + (mixedR × R_i) for i in 1..CHANNEL_COUNT.
    merge_inputs = {}
    for ch in range(1, CHANNEL_COUNT + 1):
        rteL = "routeL%d" % ch                       # L_i toggle value as channel
        rteR = "routeR%d" % ch                       # R_i toggle value as channel
        outL = "outL%d" % ch                         # L contribution to out ch i
        outR = "outR%d" % ch                         # R contribution to out ch i
        bus = "bus%d" % ch                           # summed bus for out ch i
        children += [
            {"node": rteL, "type": "CHOP:select", "inputs": {"0": "pars"},
             "params": {"channames": "L%d" % ch},
             "role": "L → out%d toggle as a channel" % ch},
            {"node": rteR, "type": "CHOP:select", "inputs": {"0": "pars"},
             "params": {"channames": "R%d" % ch},
             "role": "R → out%d toggle as a channel" % ch},
            {"node": outL, "type": "CHOP:math", "inputs": {"0": "mixedL", "1": rteL},
             "params": {"chopop": "mul", "align": "auto", "match": "index"},
             "role": "L contribution to out%d (0 unless L%d toggle ON)" % (ch, ch)},
            {"node": outR, "type": "CHOP:math", "inputs": {"0": "mixedR", "1": rteR},
             "params": {"chopop": "mul", "align": "auto", "match": "index"},
             "role": "R contribution to out%d (0 unless R%d toggle ON)" % (ch, ch)},
            {"node": bus, "type": "CHOP:math", "inputs": {"0": outL, "1": outR},
             "params": {"chopop": "add", "align": "auto", "match": "index"},
             "role": "bus for out%d = outL%d + outR%d" % (ch, ch, ch)},
        ]
        merge_inputs[str(ch - 1)] = bus

    children += [
        {"node": "pack6ch", "type": "CHOP:merge", "inputs": merge_inputs,
         "params": {"duplicate": "unique", "align": "auto"},
         "role": "pack bus1..bus%d into a 6-channel CHOP" % CHANNEL_COUNT},
        {"node": "out1", "type": "CHOP:out", "inputs": {"0": "pack6ch"},
         "role": "slot output (6-channel bus, index=out channel number)"},
    ]

    return {
        "node": slot,
        "type": "COMP:base",
        "cparm_spec": {"page": "Slot", "params": cparms},
        "role": "file slot %d: file+play+cue+per-ch routing" % idx,
        "children": children,
    }


PAREXEC_CODE = '''# multi-route-player master callbacks.
# Watches Playall / Stopall pulses on the master COMP; cascades to every slotN.

def onPulse(par):
    m = par.owner
    slots = [c for c in m.children if c.name.startswith('slot')]
    if par.name == 'Playall':
        for s in slots:
            s.par.Play.val = True
            s.par.Cue.pulse()          # rewind & play from start
    elif par.name == 'Stopall':
        for s in slots:
            s.par.Play.val = False
    return

def onValueChange(par, prev): return
def onValuesChanged(changes): return
def onExpressionChange(par, val, prev): return
def onExportChange(par, val, prev): return
def onEnableChange(par, val, prev): return
def onModeChange(par, val, prev): return
'''


def master_spec():
    """Return the master COMP holding all slots + master mix/dev out."""
    Pref = "op('../%s')" % MASTER

    cparms = [
        {"name": "Dspon", "type": "Toggle", "default": True,
         "label": "DSP / Audio Device Active"},
        {"name": "Playall", "type": "Pulse",
         "label": "全ファイル 頭出し再生 (Cue → 直近選択音源を先頭から)"},
        {"name": "Stopall", "type": "Pulse",
         "label": "全部一斉停止 (各スロットの Play を OFF)"},
    ]

    children = [slot_spec(i) for i in range(1, MAX_FILES + 1)]

    mix_inputs = {str(i): "slot%d/out1" % (i + 1) for i in range(MAX_FILES)}
    children.append(
        {"node": "busMix", "type": "CHOP:math", "inputs": mix_inputs,
         "params": {"chopop": "add", "align": "auto", "match": "index"},
         "role": "sum all slots (6ch, index-aligned)"})

    # audioOut.active is a boundary Toggle (Dspon on/off), not a signal-flow
    # computation — expr bind is idiomatic here.
    children.append(
        {"node": "audioOut", "type": "CHOP:audiodevout", "inputs": {"0": "busMix"},
         "params": {
             "active": {"expr": "%s.par.Dspon" % Pref, "default": 1},
             "outputs": "*",
         },
         "role": "shared audio device out (6ch; active=Dspon)"})

    children.append(
        {"node": "pulseCb", "type": "DAT:parexec",
         "params": {
             "active": 1,
             "op": "../%s" % MASTER,
             "pars": "Playall Stopall",
             "onpulse": 1,
             "valuechange": 0,
             "custom": 1,
             "builtin": 0,
         },
         "code": PAREXEC_CODE,
         "role": "cascade Playall/Stopall to every slot"})

    return {
        "node": "project1/%s" % MASTER,
        "type": "COMP:base",
        "cparm_spec": {"page": "Master", "params": cparms},
        "role": "multi-route-player master: DSP on/off + all-cue + all-stop",
        "children": children,
    }


def build_spec():
    return {"add": [master_spec()]}


if __name__ == "__main__":
    out = str(ROOT / "multi-route-player.toe")
    res = build_and_verify(build_spec(), out)
    print(json.dumps({"build": {k: res["build"][k] for k in
                                ("nodes", "survival", "cparms_authored",
                                 "tables_authored", "warnings")},
                      "verify": res["verify"]}, ensure_ascii=False, indent=1))
    ok = (res["verify"].get("node_errors") == [] and
          not res["build"]["survival"].get("missing", []))
    sys.exit(0 if ok else 1)
