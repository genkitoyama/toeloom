"""statecross — an MVVM state machine that crossfades between videos.

5 states, one per bundled Nature sample movie (Movie.1-5.mp4). Advance to the
next state (looping) by the Next button OR automatically after Holdtime
seconds; the active video crossfades over Fadetime seconds (default 1s).

    Model      logic:    ShowExt (promoted) + `state` table + `cues` table
                         (config: state -> video; add rows to add states)
    Command    commands: Next button (Pulse -> parchop -> chopexec -> Next())
    ViewModel  control:  Auto / Holdtime / Fadetime knobs
               signals:  state + per-video weights w0..w4 as CHOP channels
    View       screen:   5 movie sources x weight (level) -> additive mix ->
                         HUD -> out1

CROSSFADE DESIGN — a weighted N-layer mixer, not an A/B deck. The Model owns
one weight per video (always summing to 1); a transition captures the CURRENT
weight vector as the fade origin and interpolates linearly to the target's
one-hot vector:

    W(t) = (1-k) * W_captured + k * onehot(target)      k: 0->1 over Fadetime

Because the origin is whatever is on screen right now, interrupting a fade
(button mid-fade) just retargets the interpolation — the output is continuous
BY CONSTRUCTION. (A 2-deck crossfader can't do this: the on-screen blend of
two videos can't be loaded onto a single deck, so an interrupt always hard-
swaps some visible layer — measured as 20-36 luma jumps vs a 4-9 fade rate.)

Weights are computed in Python from absTime (not a Filter CHOP) — verifiable
headless in snaps AND identical live.

    /Users/tozangenki/Documents/dev/toeloom/.venv/bin/python src/make.py
"""
import json
import sys
from pathlib import Path

from toeloom import recipes as R
from toeloom.compose import compose
from toeloom.weave import build_and_verify

HERE = Path(__file__).resolve().parent          # src/
ROOT = HERE.parent                              # the delivered directory

N_VIDEOS = 5
EXT_CODE = (HERE / "show_ext.py").read_text(encoding="utf-8")
SAMPLE = "app.installFolder + '/Contents/Resources/tfs/Samples/Map/Nature/Movie.%d.mp4'"



def build_spec():
    logic = R.logic_comp("logic", "ShowExt", EXT_CODE,
                         external="src/show_ext.py",
                         state_rows=[["index", "0"]])
    logic["comment"] = ("Model: 状態機械本体。promotedメソッド=ユースケース、"
                        "状態は state/cues テーブル。コードは src/show_ext.py(編集はそちら)")
    logic["children"].append(
        {"node": "cues", "type": "DAT:table",
         "table_spec": {"rows": [["name", "video"],
                                 ["clip1", "0"], ["clip2", "1"], ["clip3", "2"],
                                 ["clip4", "3"], ["clip5", "4"]]},
         "role": "config: state -> video index (add rows to add states)"})

    commands = R.command_buttons("commands", ["Next"], target="../logic")
    commands["comment"] = "Command: Next ボタン → logic.Next()(入力→Model の唯一の経路)"

    control = R.control_panel("control", [
        {"name": "Auto", "type": "Toggle", "default": True,
         "label": "Auto Advance"},
        {"name": "Holdtime", "type": "Float", "default": 4.0, "min": 0.5, "max": 60,
         "label": "Hold Time (s)"},
        {"name": "Fadetime", "type": "Float", "default": 1.0, "min": 0.05, "max": 10,
         "label": "Fade Time (s)"},
    ])
    control["comment"] = "ViewModel: 操作つまみ(Auto=自動遷移 / Holdtime=保持秒 / Fadetime=フェード秒)"

    weight_chans = {"const0name": "state",
                    "const0value": {"expr": "op('../logic').State", "default": 0}}
    for i in range(N_VIDEOS):
        weight_chans["const%dname" % (i + 1)] = "w%d" % i
        weight_chans["const%dvalue" % (i + 1)] = {
            "expr": "op('../logic').W(%d)" % i, "default": 1 if i == 0 else 0}
    signals = {"node": "signals", "type": "COMP:base",
               "comment": "ViewModel: Model の状態をバインド可能な CHOP チャンネルに(state, w0..w4=各動画の重み)",
               "role": "ViewModel: model state as bindable channels",
               "children": [
                   {"node": "val", "type": "CHOP:constant", "params": weight_chans,
                    "role": "state + per-video weights (pull, re-evaluated per cook)"},
                   R.out_chop("vmOut", "val"),
               ]}

    layers = []
    for i in range(N_VIDEOS):
        layers.append(dict(R.movie_in("mv%d" % i, file_expr=SAMPLE % (i + 1)),
                           role="video source %d" % i))
        layers.append({"node": "lev%d" % i, "type": "TOP:level",
                       "inputs": {"0": "mv%d" % i},
                       "params": {"brightness1": {"expr": "op('vm')['w%d']" % i,
                                                  "default": 1 if i == 0 else 0}},
                       "role": "video %d x its mix weight" % i})
    screen = {"node": "screen", "type": "COMP:base",
              "comment": "View: 動画5本×重み→加算合成→HUD。signals にバインドするだけ(logic を参照しない)",
              "role": "View: binds to the ViewModel only",
              "children": [
                  {"node": "vm", "type": "CHOP:in",
                   "role": "ViewModel signals (wired from signals/vmOut)"},
                  *layers,
                  {"node": "mixadd", "type": "TOP:comp",
                   "inputs": {str(i): "lev%d" % i for i in range(N_VIDEOS)},
                   "params": {"operand": "add"},
                   "role": "weighted sum (weights total 1 -> proper dissolve)"},
                  {"node": "fit", "type": "TOP:fit", "inputs": {"0": "mixadd"},
                   "params": {"outputresolution": "custom",
                              "resolutionw": 1280, "resolutionh": 720,
                              "outputaspect": "resolution"},
                   "role": "unify output resolution"},
                  dict(R.text_top("label", size=28, w=1280, h=720),
                       params={**R.text_top("label", size=28, w=1280, h=720)["params"],
                               "text": {"expr": "'STATE %d' % int(op('vm')['state'])",
                                        "default": "STATE 0"},
                               "positiony": -300}),
                  {"node": "mix", "type": "TOP:comp", "inputs": {"0": "label", "1": "fit"},
                   "params": {"operand": "over"}, "role": "HUD over video"},
                  R.out_top("out1", "mix"),
              ]}

    spec = compose("statecross", [logic, commands, control, signals, screen],
                   wires=[{"to": "screen", "in": "vm", "from": "signals/vmOut"}],
                   exports=["screen/out1"])
    _annotate_modules(spec)
    return spec


def _annotate_modules(spec):
    """Network comment boxes (Annotate COMP) documenting the MVVM layout:
    one colored box enclosing each module COMP + an overview header. Placed
    AFTER auto-layout so each box wraps its module's final position."""
    from toeloom import layout
    layout.assign(spec)
    show = spec["add"][0]
    by = {c["node"]: c for c in show["children"]}

    notes = [
        ("logic", "Model", "状態機械の本体。promotedメソッド=ユースケース。\n"
         "コードは src/show_ext.py(編集はそちら)、状態→動画の対応は cues テーブル。",
         (0.25, 0.42, 0.72)),
        ("commands", "Command", "Next ボタン → logic.Next()。\n"
         "入力から Model への唯一の経路。", (0.72, 0.35, 0.3)),
        ("control", "ViewModel: つまみ", "Auto=自動遷移 / Holdtime=保持秒 /\n"
         "Fadetime=フェード秒", (0.32, 0.6, 0.38)),
        ("signals", "ViewModel: 信号", "Model の状態を CHOP チャンネル化\n"
         "(state, w0..w4=各動画の重み)", (0.32, 0.6, 0.38)),
        ("screen", "View", "動画5本×重み→加算合成→HUD。\n"
         "signals にバインドするだけ(logic を参照しない)", (0.8, 0.52, 0.24)),
    ]
    xs, ys = [], []
    for name, title, body, color in notes:
        x, y = by[name]["tile"][:2]
        xs.append(x); ys.append(y)
        show["children"].append(R.annotate(
            "note_" + name, title, body,
            tile=(x - 30, y - 60, 190, 235), color=color))

    show["children"].append(R.annotate(
        "note_overview", "statecross — MVVM 状態機械",
        "5状態(=5動画)がループ。Next ボタン or Holdtime 秒経過で遷移し、\n"
        "Fadetime 秒のクロスフェード(重み付きミキサー: 割り込みでもカット無し)。\n"
        "流れ: commands → logic(Model) → signals(VM) → screen(View) → out1",
        tile=(min(xs) - 30, max(ys) + 200, 980, 150), color=(0.45, 0.45, 0.5)))


if __name__ == "__main__":
    out = str(ROOT / "statecross.toe")
    res = build_and_verify(build_spec(), out,
                           (HERE / "verify_statecross.py").read_text(encoding="utf-8"))
    print(json.dumps({"build": {k: res["build"][k] for k in
                                ("nodes", "survival", "cparms_authored",
                                 "tables_authored", "warnings")},
                      "verify": res["verify"]}, ensure_ascii=False, indent=1))
    ok = (res["verify"].get("node_errors") == [] and
          res["verify"].get("loop_back_to_0") == 0 and
          res["verify"].get("weights_continuous_at_interrupt") is True)
    sys.exit(0 if ok else 1)
