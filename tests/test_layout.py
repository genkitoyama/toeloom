"""toeloom.layout: auto tile assignment from the wiring graph.
Pure Python — no TouchDesigner needed.

    python3 -m unittest discover -s tests
"""
import unittest

from toeloom import layout as L


def show(children):
    return {"version": 1, "add": [{"node": "project1/show", "type": "COMP:container",
                                   "children": children}]}


def tiles(spec):
    return {n["node"]: n["tile"] for n in spec["add"][0]["children"]}


class TestChain(unittest.TestCase):
    def test_left_to_right(self):
        spec = show([{"node": "a", "type": "TOP:noise"},
                     {"node": "b", "type": "TOP:level", "inputs": {"0": "a"}},
                     {"node": "c", "type": "TOP:null", "inputs": {"0": "b"}}])
        t = tiles(L.assign(spec))
        self.assertLess(t["a"][0], t["b"][0])
        self.assertLess(t["b"][0], t["c"][0])
        self.assertEqual(t["a"][1], t["b"][1])        # straight chain stays on one row

    def test_all_nodes_get_tiles(self):
        spec = show([{"node": "a", "type": "TOP:noise"},
                     {"node": "b", "type": "TOP:null", "inputs": {"0": "a"}}])
        L.assign(spec)
        for n in spec["add"][0]["children"]:
            self.assertIn("tile", n)
            self.assertEqual(len(n["tile"]), 2)

    def test_branches_get_distinct_rows(self):
        spec = show([{"node": "src", "type": "TOP:noise"},
                     {"node": "b1", "type": "TOP:level", "inputs": {"0": "src"}},
                     {"node": "b2", "type": "TOP:level", "inputs": {"0": "src"}}])
        t = tiles(L.assign(spec))
        self.assertEqual(t["b1"][0], t["b2"][0])      # same column
        self.assertNotEqual(t["b1"][1], t["b2"][1])   # different rows


class TestReferences(unittest.TestCase):
    def test_expr_reference_orders(self):
        spec = show([{"node": "lfo", "type": "CHOP:lfo"},
                     {"node": "lev", "type": "TOP:level",
                      "params": {"brightness1": {"expr": "op('lfo')[0]", "default": 1}}}])
        t = tiles(L.assign(spec))
        self.assertLess(t["lfo"][0], t["lev"][0])

    def test_scene_refs_order_render(self):
        spec = show([{"node": "cam", "type": "COMP:cam"},
                     {"node": "geo", "type": "COMP:geo"},
                     {"node": "rndr", "type": "TOP:render",
                      "params": {"camera": "cam", "geometry": "geo", "lights": "key fill"}},
                     {"node": "key", "type": "COMP:light"},
                     {"node": "fill", "type": "COMP:light"}])
        t = tiles(L.assign(spec))
        for n in ("cam", "geo", "key", "fill"):
            self.assertLess(t[n][0], t["rndr"][0])

    def test_up_and_own_child_refs_ignored(self):
        spec = show([{"node": "geo", "type": "COMP:geo",
                      "params": {"material": "./look", "instanceop": "../other/x"}}])
        L.assign(spec)                                # must not raise / self-reference


class TestIntakeAndCycles(unittest.TestCase):
    def test_intake_goes_left(self):
        spec = show([{"node": "ctrl", "type": "CHOP:par", "params": {"ops": "../control"}},
                     {"node": "aud", "type": "CHOP:in"},
                     {"node": "grid", "type": "SOP:grid"}])
        t = tiles(L.assign(spec))
        self.assertLess(t["ctrl"][0], t["grid"][0])
        self.assertLess(t["aud"][0], t["grid"][0])

    def test_feedback_cycle_terminates(self):
        spec = show([{"node": "src", "type": "TOP:noise"},
                     {"node": "fb", "type": "TOP:feedback", "inputs": {"0": "src"},
                      "params": {"top": "tn"}},
                     {"node": "dc", "type": "TOP:level", "inputs": {"0": "fb"}},
                     {"node": "tr", "type": "TOP:comp", "inputs": {"0": "src", "1": "dc"}},
                     {"node": "tn", "type": "TOP:null", "inputs": {"0": "tr"}}])
        t = tiles(L.assign(spec))
        self.assertLess(t["src"][0], t["fb"][0])      # forward edges still order
        self.assertLess(t["fb"][0], t["dc"][0])
        self.assertLess(t["tr"][0], t["tn"][0])


class TestManualTiles(unittest.TestCase):
    def test_manual_tile_preserved(self):
        spec = show([{"node": "a", "type": "TOP:noise", "tile": [123, 456]},
                     {"node": "b", "type": "TOP:null", "inputs": {"0": "a"}}])
        t = tiles(L.assign(spec))
        self.assertEqual(t["a"], [123, 456])

    def test_auto_dodges_manual(self):
        spec = show([{"node": "pinned", "type": "TOP:noise", "tile": [0, 0]},
                     {"node": "a", "type": "TOP:ramp"}])   # would also land at (0, 0)
        t = tiles(L.assign(spec))
        self.assertNotEqual(t["a"], [0, 0])

    def test_no_overlap_after_assign(self):
        spec = show([{"node": "a", "type": "TOP:noise"},
                     {"node": "b", "type": "TOP:ramp"},
                     {"node": "c", "type": "TOP:comp", "inputs": {"0": "a", "1": "b"}},
                     {"node": "d", "type": "TOP:null", "inputs": {"0": "c"}}])
        self.assertEqual(L.check_overlaps(L.assign(spec)), [])


class TestNesting(unittest.TestCase):
    def test_children_networks_recursed(self):
        spec = show([{"node": "mod", "type": "COMP:base",
                      "children": [{"node": "x", "type": "TOP:noise"},
                                   {"node": "y", "type": "TOP:null", "inputs": {"0": "x"}}]}])
        L.assign(spec)
        kids = {n["node"]: n for n in spec["add"][0]["children"][0]["children"]}
        self.assertIn("tile", kids["x"])
        self.assertLess(kids["x"]["tile"][0], kids["y"]["tile"][0])

    def test_top_level_grouped_by_parent(self):
        spec = {"version": 1, "add": [
            {"node": "project1/a", "type": "TOP:noise"},
            {"node": "project1/b", "type": "TOP:null", "inputs": {"0": "a"}}]}
        L.assign(spec)
        a, b = spec["add"]
        self.assertLess(a["tile"][0], b["tile"][0])


if __name__ == "__main__":
    unittest.main()
