"""toeloom.patch: the `.toe.dir` format encoders. Pure Python — no TD needed.

The decode->re-encode identity tests pin the byte format: every rule here was
probed against real TD tools, and losing one silently breaks generated .toes
(spaced exprs truncate, mode-1 exprs don't fire, misplaced .toc entries make
nodes vanish on load).

    python3 -m unittest discover -s tests
"""
import os
import shutil
import tempfile
import unittest

from toeloom import patch as P

import decoders as D


class TestEncodeParamRoundTrip(unittest.TestCase):
    def _rt(self, line):
        """decode -> re-encode with patch must reproduce the original line."""
        name, value = D.decode_parm_line(line)
        self.assertEqual(P._encode_param(name, value), line)
        return value

    def test_constant_int(self):
        self.assertEqual(self._rt("play 0 1"), 1)

    def test_constant_float(self):
        self.assertEqual(self._rt("gain 0 0.4"), 0.4)

    def test_constant_bare_string(self):
        self.assertEqual(self._rt("operand 0 maximum"), "maximum")

    def test_constant_quoted_string(self):
        self.assertEqual(self._rt('channames 0 "tx ty"'), "tx ty")

    def test_expr_mode17(self):
        v = self._rt("brightness1 17 1 absTime.seconds*0.5")
        self.assertEqual(v, {"expr": "absTime.seconds*0.5", "default": 1})

    def test_expr_with_spaces_quoted(self):
        v = self._rt('tx 17 0 "absTime.seconds * 2"')
        self.assertEqual(v["expr"], "absTime.seconds * 2")

    def test_expr_quoted_default(self):
        v = self._rt('file 17 "" "app.installFolder + \'/x.mp3\'"')
        self.assertEqual(v["default"], "")
        self.assertIn("installFolder", v["expr"])

    def test_expr_nondefault_mode_kept(self):
        v = self._rt("ty 49 0 me.digits")
        self.assertEqual(v.get("mode"), 49)

    def test_high_mode_falls_back_to_raw(self):
        name, v = D.decode_parm_line("ext0object 67108864 op('./E').module.E(me)")
        self.assertEqual(v, {"mode": 67108864, "raw": "op('./E').module.E(me)"})
        self.assertEqual(P._encode_param(name, v),
                         "ext0object 67108864 op('./E').module.E(me)")

    def test_multitoken_constant_falls_back_to_raw(self):
        name, v = D.decode_parm_line("t 0 0 0 0")
        self.assertEqual(v, {"mode": 0, "raw": "0 0 0"})


class TestModePreservation(unittest.TestCase):
    """Editing must not clobber a param's mode (probed TD semantics)."""

    def _edit(self, line, value):
        lines = ["?", line, "?"]
        P._apply_params(lines, {line.split()[0]: value})
        return lines[1]

    def test_constant_mode16_kept_on_constant_edit(self):
        self.assertEqual(self._edit("gain 16 0.4", 0.8), "gain 16 0.8")

    def test_expr_to_constant_resets_mode_0(self):
        self.assertEqual(self._edit("ty 49 0 me.digits", 5), "ty 0 5")

    def test_constant_to_expr_becomes_mode17(self):
        got = self._edit("gain 0 0.4", {"expr": "op('c')[0]", "default": 0.4})
        self.assertEqual(got, "gain 17 0.4 op('c')[0]")

    def test_expr_edit_keeps_existing_expr_mode(self):
        got = self._edit("ty 49 0 me.digits", {"expr": "me.digits*2", "default": 0})
        self.assertEqual(got, "ty 49 0 me.digits*2")

    def test_new_param_appends_before_closing_delimiter(self):
        lines = ["?", "gain 0 0.4", "?"]
        P._apply_params(lines, {"speed": 2})
        self.assertEqual(lines, ["?", "gain 0 0.4", "speed 0 2", "?"])


class TestNSynthesis(unittest.TestCase):
    def test_plain_round_trip(self):
        text = "TOP:level\ntile 240 0 130 72\nflags =  viewer 1 parlanguage 0\nend\n"
        n = D.parse_n(text)
        self.assertEqual(n["type"], "TOP:level")
        self.assertNotIn("flags", n)                 # default flags are omitted
        self.assertEqual(D.synth_n_lines(n), text.rstrip("\n").split("\n"))

    def test_inputs_and_flags_round_trip(self):
        text = ("TOP:comp\ntile 100 -160 130 72\n"
                "flags =  render on display on parlanguage 0\n"
                "inputs\n{\n\t0 src1\n\t1 ../fx/out1\n}\nend\n")
        n = D.parse_n(text)
        self.assertEqual(n["inputs"], {"0": "src1", "1": "../fx/out1"})
        self.assertEqual(n["flags"], {"render": True, "display": True})
        self.assertEqual(D.synth_n_lines(n), text.rstrip("\n").split("\n"))

    def test_unknown_flags_kept_raw(self):
        n = D.parse_n("COMP:container\ntile 0 0 120 120\n"
                      "flags =  picked on current on viewer 1 parlanguage 0\nend\n")
        self.assertEqual(n["flags"], "=  picked on current on viewer 1 parlanguage 0")

    def test_extra_lines_kept(self):
        n = D.parse_n("COMP:base\ntile 0 0 120 120\nflags =  viewer 1 parlanguage 0\n"
                      "color 0.56 0.56 0.56 \nend\n")
        self.assertEqual(n["extra"], ["color 0.56 0.56 0.56 "])


class TestSidecars(unittest.TestCase):
    def test_text_blob_round_trip(self):
        code = "class E:\n\tdef __init__(self, o):\n\t\tself.o = o\n"
        self.assertEqual(D.decode_text_blob(P._dat_text_blob(code)), code)

    def test_text_blob_forces_trailing_newline(self):
        self.assertEqual(D.decode_text_blob(P._dat_text_blob("x = 1")), "x = 1\n")

    def test_text_blob_bad_frame(self):
        self.assertIsNone(D.decode_text_blob(b"not a text sidecar"))

    def test_compinputs_network_format(self):
        entries = [{"from": "audio/bLvl", "in": "aud", "family": "CHOP"},
                   {"from": "mixer/out1", "in": "in_mix", "family": "TOP"}]
        self.assertEqual(
            P._compinputs_network(entries),
            "1\ncompinputs\n{\n0\taudio/bLvl\n\taud\n\tCHOP\n"
            "1\tmixer/out1\n\tin_mix\n\tTOP\n}\nend\n")


def _mini_scaffold(work, name="mini"):
    """Hand-written minimal expanded dir (.toc + project1 anchor) — no TD."""
    root = os.path.join(work, name + ".toe.dir")
    os.makedirs(os.path.join(root, "project1"))
    with open(os.path.join(work, name + ".toe.toc"), "w", encoding="utf-8", newline="\n") as fh:
        fh.write("\n".join([".build", "project1.n", "project1.parm", "perform.n"]) + "\n")
    for fname, text in [("project1.n", "COMP:container\ntile 0 0 400 244\n"
                         "flags =  viewer 1 parlanguage 0\nend\n"),
                        ("project1.parm", "?\n?\n"),
                        ("perform.n", "COMP:window\ntile 0 300 130 72\n"
                         "flags =  viewer 1 parlanguage 0\nend\n")]:
        with open(os.path.join(root, fname), "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
    return root


SPEC = {"add": [
    {"node": "project1/box", "type": "COMP:base", "tile": [0, 0, 120, 120],
     "params": {"opacity": 0.5},
     "children": [
         {"node": "n1", "type": "TOP:noise", "tile": [0, 0, 130, 72],
          "params": {"period": {"expr": "absTime.seconds", "default": 1}}},
         {"node": "out1", "type": "TOP:out", "tile": [200, 0, 130, 72],
          "inputs": {"0": "n1"}},
     ]},
    {"node": "project1/note", "type": "DAT:text", "tile": [0, -200, 130, 72],
     "code": "hello = 1\n"},
]}


class TestPatchDir(unittest.TestCase):
    def setUp(self):
        self.work = tempfile.mkdtemp(prefix="toeloom_patch_")
        self.addCleanup(shutil.rmtree, self.work)
        self.root = _mini_scaffold(self.work)
        self.report, self.warnings = P.patch_dir(self.root, SPEC)

    def test_no_warnings_and_all_files_written(self):
        self.assertEqual(self.warnings, [])
        for rel in ("project1/box.n", "project1/box.parm", "project1/box/n1.n",
                    "project1/box/n1.parm", "project1/box/out1.n",
                    "project1/note.n", "project1/note.text"):
            self.assertTrue(os.path.exists(os.path.join(self.root, rel)), rel)

    def test_toc_registration_order(self):
        with open(os.path.join(self.work, "mini.toe.toc"), encoding="utf-8") as fh:
            toc = [ln for ln in fh.read().split("\n") if ln]
        # children registered depth-first right after their parent; everything
        # added before perform.n (misordered entries vanish on load)
        self.assertLess(toc.index("project1/box.n"), toc.index("project1/box/n1.n"))
        self.assertLess(toc.index("project1/box/n1.n"), toc.index("project1/box/out1.n"))
        self.assertLess(toc.index("project1/note.n"), toc.index("perform.n"))
        self.assertLess(toc.index("project1/note.n"), toc.index("project1/note.text"))

    def test_expr_written_as_mode17(self):
        with open(os.path.join(self.root, "project1/box/n1.parm"), encoding="utf-8") as fh:
            self.assertIn("period 17 1 absTime.seconds", fh.read())

    def test_add_existing_node_warns(self):
        report, warnings = P.patch_dir(self.root, {"add": [SPEC["add"][0]]})
        self.assertTrue(any("already exists" in w for w in warnings))

    def test_byte_identical_rebuild(self):
        root2 = _mini_scaffold(self.work, "mini2")
        P.patch_dir(root2, SPEC)
        for base, _, files in os.walk(self.root):
            for f in files:
                p1 = os.path.join(base, f)
                p2 = p1.replace("mini.toe.dir", "mini2.toe.dir")
                with open(p1, "rb") as a, open(p2, "rb") as b:
                    self.assertEqual(a.read(), b.read(), p1)


class TestTypeHandling(unittest.TestCase):
    def _patch(self, node):
        work = tempfile.mkdtemp(prefix="toeloom_patch_")
        self.addCleanup(shutil.rmtree, work)
        root = _mini_scaffold(work)
        return root, P.patch_dir(root, {"add": [node]})

    def test_create_name_resolves_to_token(self):
        root, (report, warnings) = self._patch(
            {"node": "project1/lev", "type": "levelTOP", "tile": [0, 0]})
        with open(os.path.join(root, "project1/lev.n"), encoding="utf-8") as fh:
            self.assertTrue(fh.read().startswith("TOP:level\n"))
        self.assertEqual(warnings, [])

    def test_unknown_token_warns(self):
        _, (report, warnings) = self._patch(
            {"node": "project1/x", "type": "TOP:doesnotexist", "tile": [0, 0]})
        self.assertTrue(any("not a known .n type token" in w for w in warnings))

    def test_unknown_family_warns(self):
        _, (report, warnings) = self._patch(
            {"node": "project1/x", "type": "GLITCH:nope", "tile": [0, 0]})
        self.assertTrue(any("unknown family" in w for w in warnings))


class TestEdits(unittest.TestCase):
    def test_edit_param_and_tile(self):
        work = tempfile.mkdtemp(prefix="toeloom_patch_")
        self.addCleanup(shutil.rmtree, work)
        root = _mini_scaffold(work)
        P.patch_dir(root, {"add": [{"node": "project1/lev", "type": "TOP:level",
                                    "tile": [0, 0], "params": {"opacity": 0.5}}]})
        report, warnings = P.patch_dir(root, {"edits": [
            {"node": "project1/lev", "tile": [120, -40], "params": {"opacity": 0.9}}]})
        self.assertEqual(warnings, [])
        with open(os.path.join(root, "project1/lev.n"), encoding="utf-8") as fh:
            self.assertIn("tile 120 -40 130 72", fh.read())   # W/H tail preserved
        with open(os.path.join(root, "project1/lev.parm"), encoding="utf-8") as fh:
            self.assertIn("opacity 0 0.9", fh.read())


if __name__ == "__main__":
    unittest.main()


class TestComments(unittest.TestCase):
    """`comment "..."` in .n — probed format: right after the type header,
    double-quoted, shown under the node in the network editor."""

    def _n_text(self, node):
        work = tempfile.mkdtemp(prefix="toeloom_patch_")
        self.addCleanup(shutil.rmtree, work)
        root = _mini_scaffold(work)
        P.patch_dir(root, {"add": [node]})
        with open(os.path.join(root, "project1/%s.n" % node["node"].split("/")[-1]), encoding="utf-8") as fh:
            return fh.read()

    def test_comment_line_position_and_quoting(self):
        text = self._n_text({"node": "project1/m", "type": "COMP:base",
                             "comment": "Model: state machine"})
        lines = text.split("\n")
        self.assertEqual(lines[0], "COMP:base")
        self.assertEqual(lines[1], 'comment "Model: state machine"')

    def test_role_alone_writes_no_comment(self):
        # role is a spec-side annotation only — an earlier auto-fallback wrote
        # it under every node and cluttered the network next to Annotate boxes
        text = self._n_text({"node": "project1/m", "type": "COMP:base",
                             "role": "spec-side docs only"})
        self.assertNotIn("comment", text)

    def test_comment_written_alongside_role(self):
        text = self._n_text({"node": "project1/m", "type": "COMP:base",
                             "role": "docs", "comment": "wins"})
        self.assertIn('comment "wins"', text)
        self.assertNotIn("docs", text)

    def test_escaping_and_newline_collapse(self):
        text = self._n_text({"node": "project1/m", "type": "COMP:base",
                             "comment": 'say "hi"\nback\\slash'})
        self.assertIn('comment "say \\"hi\\" back\\\\slash"', text)

    def test_comment_round_trips_through_decoder(self):
        n = D.parse_n('COMP:base\ncomment "Model: state machine"\n'
                      "tile 0 0 120 120\nflags =  viewer 1 parlanguage 0\nend\n")
        self.assertEqual(n["comment"], "Model: state machine")
        self.assertEqual(D.synth_n_lines(n)[1], 'comment "Model: state machine"')

    def test_edit_sets_comment(self):
        work = tempfile.mkdtemp(prefix="toeloom_patch_")
        self.addCleanup(shutil.rmtree, work)
        root = _mini_scaffold(work)
        P.patch_dir(root, {"add": [{"node": "project1/m", "type": "COMP:base"}]})
        P.patch_dir(root, {"edits": [{"node": "project1/m", "comment": "added later"}]})
        with open(os.path.join(root, "project1/m.n"), encoding="utf-8") as fh:
            self.assertIn('comment "added later"', fh.read())

    def test_non_ascii_comment_gets_utf8_bom(self):
        # probed: TD flags UTF-8 comments with a BOM before the quote --
        # without it the bytes decode as a legacy charset (mojibake)
        text = self._n_text({"node": "project1/m", "type": "COMP:base",
                             "comment": "状態機械"})
        self.assertIn('comment ﻿"状態機械"', text)

    def test_ascii_comment_has_no_bom(self):
        text = self._n_text({"node": "project1/m", "type": "COMP:base",
                             "comment": "plain ascii"})
        self.assertIn('comment "plain ascii"', text)
        self.assertNotIn("﻿", text)

    def test_bom_comment_round_trips_through_decoder(self):
        n = D.parse_n('COMP:base\ncomment ﻿"状態機械"\n'
                      "tile 0 0 120 120\nflags =  viewer 1 parlanguage 0\nend\n")
        self.assertEqual(n["comment"], "状態機械")
        self.assertEqual(D.synth_n_lines(n)[1], 'comment ﻿"状態機械"')


class TestBomStringValues(unittest.TestCase):
    """Non-ASCII .parm string values carry a UTF-8 BOM before the quote
    (probed: TD writes `Bodytext ... ﻿"日本語"`) — without it the value
    decodes as a legacy charset (mojibake)."""

    def test_encode_non_ascii_constant(self):
        self.assertEqual(P._encode_param("Bodytext", "重み付きミキサー"),
                         'Bodytext 0 ﻿"重み付きミキサー"')

    def test_encode_ascii_unchanged(self):
        self.assertEqual(P._encode_param("Titletext", "View: mixer"),
                         'Titletext 0 "View: mixer"')

    def test_bom_value_round_trips(self):
        name, v = D.decode_parm_line('Bodytext 0 ﻿"状態機械"')
        self.assertEqual(v, "状態機械")
        self.assertEqual(P._encode_param(name, v), 'Bodytext 0 ﻿"状態機械"')


class TestGraft(unittest.TestCase):
    """Grafting the packaged Annotate template: whole subtree transplanted,
    root params/tile/color edited, toc order preserved."""

    def _graft(self, **kw):
        work = tempfile.mkdtemp(prefix="toeloom_patch_")
        self.addCleanup(shutil.rmtree, work)
        root = _mini_scaffold(work)
        node = {"node": "project1/note1", "type": "COMP:annotate",
                "graft": "@annotate",
                "params": {"Titletext": "Model", "Bodytext": "状態機械の本体"},
                "tile": [100, -50, 600, 300]}
        node.update(kw)
        report, warnings = P.patch_dir(root, {"add": [node]})
        return work, root, report, warnings

    def test_subtree_files_copied(self):
        work, root, report, warnings = self._graft()
        self.assertEqual(warnings, [])
        self.assertEqual(report[0][0], "graft-node")
        for rel in ("project1/note1.n", "project1/note1.parm", "project1/note1.cparm",
                    "project1/note1/annotation.n",
                    "project1/note1/annotation/body/bodyText.n"):
            self.assertTrue(os.path.exists(os.path.join(root, rel)), rel)

    def test_root_params_and_tile_edited(self):
        work, root, _, _ = self._graft()
        with open(os.path.join(root, "project1/note1.parm"), encoding="utf-8") as fh:
            parm = fh.read()
        self.assertIn('Titletext 67108928 Model', parm)
        self.assertIn('Bodytext 67108928 ﻿"状態機械の本体"', parm)
        with open(os.path.join(root, "project1/note1.n"), encoding="utf-8") as fh:
            n = fh.read()
        self.assertIn("tile 100 -50 600 300", n)     # box position AND size

    def test_color_tints_node(self):
        work, root, _, _ = self._graft(color=[0.2, 0.4, 0.8])
        with open(os.path.join(root, "project1/note1.n"), encoding="utf-8") as fh:
            self.assertIn("color 0.2 0.4 0.8 ", fh.read())

    def test_toc_registers_whole_subtree_in_template_order(self):
        work, root, _, _ = self._graft()
        with open(os.path.join(work, "mini.toe.toc"), encoding="utf-8") as fh:
            toc = [ln for ln in fh.read().split("\n") if ln]
        self.assertIn("project1/note1.n", toc)
        self.assertIn("project1/note1/annotation.n", toc)
        self.assertLess(toc.index("project1/note1.n"),
                        toc.index("project1/note1/annotation.n"))
        self.assertLess(toc.index("project1/note1/annotation.n"),
                        toc.index("perform.n"))

    def test_recipe_annotate_shape(self):
        from toeloom import recipes as R
        a = R.annotate("note1", "Model", body="本体", tile=(0, 0, 500, 250),
                       color=(0.2, 0.3, 0.4))
        self.assertEqual(a["graft"], "@annotate")
        self.assertEqual(a["params"]["Titletext"], "Model")
        self.assertEqual(a["tile"], [0, 0, 500, 250])
        self.assertEqual(a["color"], [0.2, 0.3, 0.4])


class TestNodeColor(unittest.TestCase):
    """`color r g b ` in .n = the node's network-editor tint (MVVM role
    colors ride on this; an Annotate's Backcolor binds to it via me.color)."""

    def _n_text(self, node):
        work = tempfile.mkdtemp(prefix="toeloom_patch_")
        self.addCleanup(shutil.rmtree, work)
        root = _mini_scaffold(work)
        P.patch_dir(root, {"add": [node]})
        with open(os.path.join(root, "project1/%s.n" % node["node"].split("/")[-1]), encoding="utf-8") as fh:
            return fh.read()

    def test_synthesized_node_color(self):
        text = self._n_text({"node": "project1/m", "type": "COMP:base",
                             "color": [0.25, 0.42, 0.72]})
        self.assertIn("color 0.25 0.42 0.72 ", text)

    def test_edit_sets_color(self):
        work = tempfile.mkdtemp(prefix="toeloom_patch_")
        self.addCleanup(shutil.rmtree, work)
        root = _mini_scaffold(work)
        P.patch_dir(root, {"add": [{"node": "project1/m", "type": "COMP:base"}]})
        P.patch_dir(root, {"edits": [{"node": "project1/m", "color": [0.8, 0.52, 0.24]}]})
        with open(os.path.join(root, "project1/m.n"), encoding="utf-8") as fh:
            self.assertIn("color 0.8 0.52 0.24 ", fh.read())

    def test_mvvm_recipes_carry_role_colors(self):
        from toeloom import recipes as R
        self.assertEqual(R.logic_comp("l", "E", "class E:\n\tpass\n")["color"],
                         list(R.MVVM_COLORS["model"]))
        self.assertEqual(R.command_buttons("c", ["Go"])["color"],
                         list(R.MVVM_COLORS["command"]))
        self.assertEqual(R.control_panel("p", [])["color"],
                         list(R.MVVM_COLORS["viewmodel"]))
