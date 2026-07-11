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


if __name__ == "__main__":
    unittest.main()
