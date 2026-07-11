"""Integration: a realistic composed spec using EVERY recipe lints clean
against the packaged catalog. Pure Python — no TD (the same shape is built on
a real TD in the e2e).

    python3 -m unittest discover -s tests
"""
import unittest

from toeloom import layout
from toeloom import recipes as R
from toeloom import spec as S
from toeloom.compose import compose


def build_show_spec():
    """A small audio-reactive show touching every recipe once."""
    control = R.control_panel("control", [
        {"name": "Spin", "type": "Float", "default": 10, "min": 0, "max": 90},
        {"name": "Trail", "type": "Float", "default": 0.85, "min": 0, "max": 1},
    ])
    audio = R.audio_bands("audio")
    beat = R.beat_novelty("beat")
    scene = {"node": "scene", "type": "COMP:base", "children": [
        R.local_ctrl(),                                   # pulls ../control
        {"node": "instIn", "type": "CHOP:in"},            # wired from audio/bLow
        R.orbit_target(),
        R.orbit_cam(spin="op('ctrl')['Spin']"),
        R.geo_instanced("geo", "instIn",
                        shape={"node": "sph", "type": "SOP:sphere"},
                        material={"node": "look", "type": "MAT:phong"}),
        # no light = a pitch-black render with zero node errors — the snap e2e
        # caught exactly that when this spec first shipped without one. And a
        # light at its default origin sits INSIDE the sphere (also black):
        # place it off to the side.
        {"node": "key", "type": "COMP:light", "params": {"tx": 3, "ty": 4, "tz": 6}},
        R.render_top("rndr", camera="cam", geometry="geo", lights="key",
                     w=640, h=360),
        R.out_top("out1", "rndr"),
    ]}
    fx = {"node": "fx", "type": "COMP:base", "children": [
        R.local_ctrl(),
        R.movie_in("mv", playmode="locked"),
        *R.glsl_top("shader", w=640, h=360),
        R.text_top("label", text="toeloom", w=640, h=360),
        *R.ab_deck("xf", sources=["mv", "shader"], cross=0.5),
        *R.feedback_trail("xfNull", decay="op('ctrl')['Trail']"),
        R.out_top("out1", "trailNull"),
    ]}
    io = {"node": "io", "type": "COMP:base", "children": [
        R.osc_in("osc", port=17001),
        R.midi_in("midi"),
    ]}
    return compose("show", [control, audio, beat, scene, fx, io],
                   wires=[
                       {"to": "scene", "in": "instIn", "from": "audio/bLow"},
                       {"to": "beat", "in": "specIn", "from": "audio/specOut"},
                   ],
                   exports=["fx/out1"])


class TestComposedShow(unittest.TestCase):
    def setUp(self):
        self.spec = build_show_spec()

    def test_lints_clean(self):
        errs = S.errors(S.lint(self.spec))
        self.assertEqual(errs, [], S.format_issues(errs))

    def test_auto_layout_no_overlaps(self):
        layout.assign(self.spec)
        self.assertEqual(layout.check_overlaps(self.spec), [])

    def test_wire_families_inferred(self):
        show = self.spec["add"][0]
        by = {c["node"]: c for c in show["children"]}
        self.assertEqual(by["scene"]["comp_inputs"][0]["family"], "CHOP")
        self.assertEqual(by["beat"]["comp_inputs"][0]["family"], "CHOP")

    def test_normalize_keeps_tokens(self):
        S.normalize(self.spec)
        errs = S.errors(S.lint(self.spec))
        self.assertEqual(errs, [])


EXT_CODE = (
    "class ShowExt:\n"
    "\tdef __init__(self, o):\n"
    "\t\tself.ownerComp = o\n"
    "\t@property\n"
    "\tdef Cue(self):\n"
    "\t\treturn int(self.ownerComp.op('state')[0, 1])\n"
    "\tdef Fire(self):\n"
    "\t\tself.ownerComp.op('state')[0, 1] = self.Cue + 1\n"
    "\tdef Reset(self):\n"
    "\t\tself.ownerComp.op('state')[0, 1] = 0\n")


def build_mvvm_spec():
    """A minimal MVVM show: Model (logic+state) / Command (buttons) /
    ViewModel (state signals + user knobs) / View (binds only)."""
    logic = R.logic_comp("logic", "ShowExt", EXT_CODE, state_rows=[["cue", "0"]])
    commands = R.command_buttons("commands", ["Fire", "Reset"], target="../logic")
    knobs = R.control_panel("control", [
        {"name": "Brightness", "type": "Float", "default": 1.0, "min": 0, "max": 2}])
    state = {"node": "state", "type": "COMP:base", "children": [   # ViewModel signals
        {"node": "val", "type": "CHOP:constant",
         "params": {"const0name": "cue",
                    "const0value": {"expr": "op('../logic').Cue", "default": 0}}},
        R.out_chop("cueOut", "val"),
    ]}
    hud = {"node": "hud", "type": "COMP:base", "children": [       # View: binds only
        {"node": "cueIn", "type": "CHOP:in"},
        R.local_ctrl(),
        R.text_top("label", w=640, h=360),
        {"node": "lev", "type": "TOP:level", "inputs": {"0": "label"},
         "params": {"opacity": {"expr": "op('ctrl')['Brightness']", "default": 1}}},
        R.out_top("out1", "lev"),
    ]}
    hud["children"][2]["params"]["text"] = {
        "expr": "'CUE %d' % int(op('cueIn')[0])", "default": "CUE 0"}
    return compose("mvvm", [logic, commands, knobs, state, hud],
                   wires=[{"to": "hud", "in": "cueIn", "from": "state/cueOut"}],
                   exports=["hud/out1"])


class TestMvvmShow(unittest.TestCase):
    def test_lints_clean(self):
        spec = build_mvvm_spec()
        errs = S.errors(S.lint(spec))
        self.assertEqual(errs, [], S.format_issues(errs))

    def test_view_never_calls_model(self):
        # the View binds to ViewModel signals; no op('../logic') refs in hud
        spec = build_mvvm_spec()
        hud = [c for c in spec["add"][0]["children"] if c["node"] == "hud"][0]
        self.assertNotIn("logic", str(hud))


if __name__ == "__main__":
    unittest.main()
