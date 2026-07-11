"""toeloom.compose: module nesting + wires + exports. Pure Python — no TD.

    python3 -m unittest discover -s tests
"""
import unittest

from toeloom import spec as S
from toeloom.compose import compose


def comp(name, children=None, **kw):
    d = {"node": name, "type": "COMP:base"}
    if children is not None:
        d["children"] = children
    d.update(kw)
    return d


def _errs(spec):
    return S.errors(S.lint(spec))


class TestCompose(unittest.TestCase):
    def test_nest_rehome_by_bare_name(self):
        spec = compose("show", [comp("project1/core", [{"node": "out1", "type": "TOP:out"}])])
        top = spec["add"][0]
        self.assertEqual(top["node"], "project1/show")
        self.assertIn("core", [c["node"] for c in top["children"]])  # re-homed

    def test_export_adds_out_node(self):
        spec = compose("show", [comp("core", [{"node": "out1", "type": "TOP:out"}])],
                       exports=["core/out1"])
        outs = [c for c in spec["add"][0]["children"] if c["node"] == "out1"]
        self.assertEqual(len(outs), 1)
        self.assertEqual(outs[0]["inputs"]["0"], "core/out1")

    def test_meta_passthrough(self):
        spec = compose("show", [comp("core")], meta={"name": "x"})
        self.assertEqual(spec.get("meta", {}).get("name"), "x")

    def test_wires_become_comp_inputs(self):
        # compose `wires` -> comp_inputs on the target, family inferred from In op
        spec = compose("vj", [
            comp("sources", [{"node": "outA", "type": "TOP:out"}]),
            comp("switcher", [{"node": "inA", "type": "TOP:in"}]),
        ], wires=[{"to": "switcher", "in": "inA", "from": "sources/outA"}])
        sw = [c for c in spec["add"][0]["children"] if c["node"] == "switcher"][0]
        ci = sw["comp_inputs"]
        self.assertEqual(len(ci), 1)
        self.assertEqual(ci[0]["from"], "sources/outA")
        self.assertEqual(ci[0]["in"], "inA")
        self.assertEqual(ci[0]["family"], "TOP")        # inferred from inA's type
        self.assertEqual(_errs(spec), [])               # and it lints clean

    def test_unknown_wire_target_raises(self):
        with self.assertRaises(ValueError):
            compose("vj", [comp("a")], wires=[{"to": "ghost", "in": "inA", "from": "a/out1"}])

    def test_composed_then_lint_clean(self):
        spec = compose("show",
                       [comp("core", [{"node": "out1", "type": "TOP:out"}])],
                       exports=["core/out1"])
        self.assertEqual(_errs(spec), [])


if __name__ == "__main__":
    unittest.main()
