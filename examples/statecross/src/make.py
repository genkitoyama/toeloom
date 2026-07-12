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
    logic["children"].append(
        {"node": "cues", "type": "DAT:table",
         "table_spec": {"rows": [["name", "video"],
                                 ["clip1", "0"], ["clip2", "1"], ["clip3", "2"],
                                 ["clip4", "3"], ["clip5", "4"]]},
         "role": "config: state -> video index (add rows to add states)"})

    commands = R.command_buttons("commands", ["Next"], target="../logic")

    control = R.control_panel("control", [
        {"name": "Auto", "type": "Toggle", "default": True,
         "label": "Auto Advance"},
        {"name": "Holdtime", "type": "Float", "default": 4.0, "min": 0.5, "max": 60,
         "label": "Hold Time (s)"},
        {"name": "Fadetime", "type": "Float", "default": 1.0, "min": 0.05, "max": 10,
         "label": "Fade Time (s)"},
    ])

    weight_chans = {"const0name": "state",
                    "const0value": {"expr": "op('../logic').State", "default": 0}}
    for i in range(N_VIDEOS):
        weight_chans["const%dname" % (i + 1)] = "w%d" % i
        weight_chans["const%dvalue" % (i + 1)] = {
            "expr": "op('../logic').W(%d)" % i, "default": 1 if i == 0 else 0}
    signals = {"node": "signals", "type": "COMP:base",
               "color": list(R.MVVM_COLORS["viewmodel"]),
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
              "color": list(R.MVVM_COLORS["view"]),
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
    """Network comment boxes (Annotate COMP) documenting the MVVM layout.

    The six top-level nodes are hand-tiled in ONE ROW in MVVM flow order
    (Command -> Model -> ViewModel -> View -> out), 350px apart, so each
    module gets a tall region box with the TEXT AT THE TOP and the node in
    the bottom area — nothing overlaps. Box and node share the role color
    (R.MVVM_COLORS)."""
    show = spec["add"][0]
    by = {c["node"]: c for c in show["children"]}

    ORDER = [
        # name       x     title                  body                                    role color
        ("commands", 0,    "Command",             "Next ボタン → logic.Next()。入力から Model への唯一の経路。", "command"),
        ("logic",    350,  "Model",               "状態機械の本体。promotedメソッド=ユースケース。コードは src/show_ext.py(編集はそちら)、状態→動画の対応は cues テーブル。", "model"),
        ("control",  700,  "ViewModel: つまみ",    "Auto=自動遷移 / Holdtime=保持秒 / Fadetime=フェード秒", "viewmodel"),
        ("signals",  1050, "ViewModel: 信号",      "Model の状態を CHOP チャンネル化(state, w0..w4=各動画の重み)", "viewmodel"),
        ("screen",   1400, "View",                "動画5本×重み→加算合成→HUD。signals にバインドするだけ(logic を参照しない)", "view"),
    ]
    for name, x, title, body, role in ORDER:
        by[name]["tile"] = [x, 0]
        show["children"].append(R.annotate(
            "note_" + name, title, body,
            tile=(x - 35, -30, 220, 310), color=R.MVVM_COLORS[role]))
    by["out1"]["tile"] = [1750, 0]              # compose's default would sit inside a box

    show["children"].append(R.annotate(
        "note_overview", "statecross — MVVM 状態機械",
        "5状態(=5動画)がループ。Next ボタン or Holdtime 秒経過で遷移し、"
        "Fadetime 秒のクロスフェード(重み付きミキサー: 割り込みでもカット無し)。"
        "流れ: Command → Model → ViewModel → View → out1。色=役割(青=Model/赤=Command/緑=ViewModel/橙=View)",
        tile=(-35, 330, 1620, 130), color=(0.45, 0.45, 0.5)))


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
          res["verify"].get("weights_continuous_at_interrupt") is True and
          res["verify"].get("colors_ok") is True and
          res["verify"].get("op_comments_removed") is True and
          res["verify"].get("all_annotates_ok") is True)
    sys.exit(0 if ok else 1)
