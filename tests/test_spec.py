"""toeloom.spec: TD-free spec validation (structure / types / references /
params). Pure Python — uses the packaged catalog.

    python3 -m unittest discover -s tests
"""
import contextlib
import unittest

from toeloom import catalog
from toeloom import spec as S


def comp(name, children=None, **kw):
    d = {"node": name, "type": "COMP:base"}
    if children is not None:
        d["children"] = children
    d.update(kw)
    return d


def show(children):
    return {"add": [{"node": "project1/show", "type": "COMP:container",
                     "children": children}]}


def _errs(spec):
    return S.errors(S.lint(spec))


@contextlib.contextmanager
def no_catalog():
    """Temporarily hide the packaged catalog (simulates a fresh, unharvested env)."""
    saved = catalog._cache
    catalog._cache = {}
    try:
        yield
    finally:
        catalog._cache = saved


class TestStructure(unittest.TestCase):
    def test_missing_type_is_error(self):
        e = _errs({"add": [{"node": "project1/x"}]})
        self.assertTrue(any(i["kind"] == "missing-type" for i in e))

    def test_missing_node_is_error(self):
        e = _errs({"add": [{"type": "TOP:noise"}]})
        self.assertTrue(any(i["kind"] == "missing-node" for i in e))

    def test_params_typo_key_warns_with_hint(self):
        iss = S.lint({"add": [{"node": "project1/x", "type": "TOP:noise",
                               "parms": {"period": 1}}]})
        w = [i for i in iss if i["kind"] == "unknown-node-key"]
        self.assertEqual(len(w), 1)
        self.assertIn("params", w[0]["detail"])

    def test_duplicate_node_is_error(self):
        e = _errs({"add": [{"node": "project1/x", "type": "TOP:noise"},
                           {"node": "project1/x", "type": "TOP:null"}]})
        self.assertTrue(any(i["kind"] == "duplicate-node" for i in e))

    def test_bad_param_value_dict_is_error(self):
        e = _errs({"add": [{"node": "project1/x", "type": "TOP:noise",
                            "params": {"period": {"expression": "absTime.seconds"}}}]})
        self.assertTrue(any(i["kind"] == "bad-param-value" for i in e))

    def test_empty_edit_warns(self):
        iss = S.lint({"edits": [{"node": "project1/x"}]})
        self.assertTrue(any(i["kind"] == "empty-edit" for i in iss))

    def test_template_needs_no_type(self):
        self.assertEqual(_errs({"add": [{"node": "project1/x",
                                         "template": "project1/ref"}]}), [])


class TestTypes(unittest.TestCase):
    def test_token_and_create_name_both_pass(self):
        self.assertEqual(_errs({"add": [
            {"node": "project1/a", "type": "TOP:level"},
            {"node": "project1/b", "type": "levelTOP"}]}), [])

    def test_unknown_type_is_error(self):
        e = _errs({"add": [{"node": "project1/x", "type": "TOP:doesnotexist"}]})
        self.assertTrue(any(i["kind"] == "unknown-type" for i in e))

    def test_create_name_confused_as_token_is_error(self):
        # the classic trap: CHOP:audiospectrum (create name) vs CHOP:audiospect (token)
        e = _errs({"add": [{"node": "project1/x", "type": "CHOP:audiospectrum"}]})
        self.assertTrue(any(i["kind"] == "unknown-type" for i in e))
        self.assertEqual(_errs({"add": [{"node": "project1/x",
                                         "type": "CHOP:audiospect"}]}), [])

    def test_missing_catalog_is_error_not_silence(self):
        with no_catalog():
            e = _errs({"add": [{"node": "project1/x", "type": "TOP:level"}]})
        self.assertTrue(any(i["kind"] == "no-catalog" for i in e))

    def test_normalize_rewrites_create_names(self):
        spec = {"add": [{"node": "project1/a", "type": "levelTOP",
                         "children": [{"node": "m", "type": "moviefileinTOP"}]}]}
        S.normalize(spec)
        self.assertEqual(spec["add"][0]["type"], "TOP:level")
        self.assertEqual(spec["add"][0]["children"][0]["type"], "TOP:moviefilein")


class TestRefs(unittest.TestCase):
    def test_input_wire_resolves(self):
        spec = show([{"node": "a", "type": "TOP:noise"},
                     {"node": "b", "type": "TOP:null", "inputs": {"0": "a"}}])
        self.assertEqual(_errs(spec), [])

    def test_dangling_input(self):
        spec = show([{"node": "b", "type": "TOP:null", "inputs": {"0": "ghost"}}])
        e = _errs(spec)
        self.assertEqual(len(e), 1)
        self.assertTrue(e[0]["kind"].startswith("input"))

    def test_external_comp_output_wire(self):
        # external COMP source = 'comp/out1' (deep path to the inner Out op)
        spec = show([comp("play", [{"node": "out1", "type": "TOP:out"}]),
                     {"node": "out1", "type": "TOP:out", "inputs": {"0": "play/out1"}}])
        self.assertEqual(_errs(spec), [])

    def test_expr_resolves_sibling_comp(self):
        spec = show([comp("core", [{"node": "out", "type": "DAT:null"}]),
                     comp("play", [{"node": "m", "type": "TOP:moviefilein",
                                    "params": {"file": {"expr": "op('../core/out')[1,'f'].val",
                                                        "default": ""}}}])])
        self.assertEqual(_errs(spec), [])

    def test_expr_dangling(self):
        spec = show([comp("play", [{"node": "m", "type": "TOP:moviefilein",
                                    "params": {"file": {"expr": "op('../core/out').x",
                                                        "default": ""}}}])])
        self.assertTrue(any(e["kind"].startswith("expr") for e in _errs(spec)))

    def test_expr_dedup_same_op_twice(self):
        spec = show([comp("play", [{"node": "m", "type": "TOP:moviefilein",
                                    "params": {"file": {"expr": "op('../core/o').a if op('../core/o') else ''",
                                                        "default": ""}}}])])
        self.assertEqual(len(_errs(spec)), 1)

    def test_extension_object_comp_relative(self):
        spec = show([comp("core", [{"node": "Ext", "type": "DAT:text",
                                    "code": "class Ext:\n pass\n"}],
                          extensions=[{"object": "op('./Ext').module.Ext(me)", "promote": True}])])
        self.assertEqual(_errs(spec), [])

    def test_op_path_param_resolves(self):
        spec = show([comp("io", [{"node": "oscIn", "type": "DAT:oscin",
                                  "params": {"callbacks": "route"}},
                                 {"node": "route", "type": "DAT:text", "code": "x=1\n"}])])
        self.assertEqual(_errs(spec), [])

    def test_op_path_param_dangling(self):
        spec = show([comp("io", [{"node": "oscIn", "type": "DAT:oscin",
                                  "params": {"callbacks": "ghost"}}])])
        self.assertTrue(any(e["kind"] == "param:callbacks" for e in _errs(spec)))

    def test_comp_op_path_relative_rule(self):
        # a COMP's op-path param: bare 'x'=sibling(parent net), './x'=own child
        spec = show([{"node": "instOut", "type": "CHOP:null"},
                     comp("geo", [{"node": "look", "type": "MAT:phong"}],
                          params={"instanceop": "instOut",
                                  "material": "./look"})])
        self.assertEqual(_errs(spec), [])

    def test_comp_op_path_bare_not_treated_as_child(self):
        # bare 'look' on the geo must NOT resolve to its child (that needs './look')
        spec = show([comp("geo", [{"node": "look", "type": "MAT:phong"}],
                          params={"material": "look"})])
        self.assertTrue(any(e["kind"] == "param:material" for e in _errs(spec)))

    def test_3d_scene_graph_refs(self):
        spec = show([comp("scene", [{"node": "cam", "type": "COMP:cam"},
                                    {"node": "geo", "type": "COMP:geo"},
                                    {"node": "light", "type": "COMP:light"}]),
                     comp("render", [{"node": "rndr", "type": "TOP:render",
                                      "params": {"camera": "../scene/cam",
                                                 "geometry": "../scene/geo",
                                                 "lights": "../scene/light"}}])])
        self.assertEqual(_errs(spec), [])
        bad = show([comp("render", [{"node": "rndr", "type": "TOP:render",
                                     "params": {"camera": "../scene/ghost"}}])])
        self.assertTrue(any(e["kind"] == "param:camera" for e in _errs(bad)))

    def test_glsl_shader_ref_linted(self):
        # pixeldat is an op-path param (was silently unlinted in an older tool)
        spec = show([comp("fx", [{"node": "glsl", "type": "TOP:glsl",
                                  "params": {"pixeldat": "ghost"}}])])
        self.assertTrue(any(e["kind"] == "param:pixeldat" for e in _errs(spec)))

    def test_absolute_ref(self):
        spec = show([{"node": "a", "type": "TOP:noise"},
                     comp("play", [{"node": "m", "type": "TOP:moviefilein",
                                    "params": {"file": {"expr": "op('/project1/show/a').width",
                                                        "default": ""}}}])])
        self.assertEqual(_errs(spec), [])

    def test_dynamic_ref_skipped(self):
        spec = show([comp("play", [{"node": "m", "type": "TOP:moviefilein",
                                    "params": {"file": {"expr": "op('../%s/out' % x)", "default": ""}}}])])
        self.assertEqual(_errs(spec), [])

    def test_gui_firing_is_info(self):
        spec = show([comp("io", [{"node": "ex", "type": "DAT:datexec",
                                  "params": {"dat": "../io"},
                                  "code": "def onTableChange(d):\n return\n"}])])
        self.assertTrue(any(i["level"] == "info" for i in S.lint(spec)))

    def test_input_crossing_comp_boundary_flagged(self):
        # a wire whose source goes UP across a COMP boundary (..) can't connect
        # in TD -- flag it even though the path technically resolves.
        spec = show([comp("sources", [{"node": "outA", "type": "TOP:null"}]),
                     comp("switcher", [{"node": "sw", "type": "TOP:switch",
                                        "inputs": {"0": "../sources/outA"}}])])
        e = _errs(spec)
        self.assertTrue(any(x["kind"].startswith("input") and ".." in x["ref"] for x in e))

    def test_select_top_path_ref_ok(self):
        spec = show([comp("sources", [{"node": "outA", "type": "TOP:null"}]),
                     comp("switcher", [{"node": "inA", "type": "TOP:select",
                                        "params": {"top": "../sources/outA"}}])])
        self.assertEqual(_errs(spec), [])

    def test_comp_inputs_wire_resolves(self):
        spec = show([comp("sources", [{"node": "outA", "type": "TOP:out"}]),
                     comp("switcher", [{"node": "inA", "type": "TOP:in"}],
                          comp_inputs=[{"from": "sources/outA", "in": "inA", "family": "TOP"}])])
        self.assertEqual(_errs(spec), [])

    def test_comp_inputs_wire_dangling(self):
        spec = show([comp("switcher", [{"node": "inA", "type": "TOP:in"}],
                          comp_inputs=[{"from": "ghost/outA", "in": "inA", "family": "TOP"}])])
        self.assertTrue(any(e["kind"].startswith("compwire") for e in _errs(spec)))

    def test_code_internal_ref_not_linted(self):
        # documents the known blind spot: op() inside `code` is NOT linted
        # (runtime code is too dynamic) — verify covers it on the live engine
        spec = show([comp("io", [{"node": "r", "type": "DAT:text",
                                  "code": "x = op('../ghost')\n"}])])
        self.assertEqual(_errs(spec), [])


class TestParams(unittest.TestCase):
    def test_param_typo_warns(self):
        iss = S.lint({"add": [{"node": "project1/x", "type": "TOP:level",
                               "params": {"brightnes1": 1.5}}]})
        self.assertTrue(any(i["kind"] == "unknown-param" for i in iss))

    def test_param_check_works_through_create_name(self):
        iss = S.lint({"add": [{"node": "project1/x", "type": "levelTOP",
                               "params": {"brightnes1": 1.5}}]})
        self.assertTrue(any(i["kind"] == "unknown-param" for i in iss))


if __name__ == "__main__":
    unittest.main()
