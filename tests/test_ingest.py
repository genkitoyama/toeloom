"""toeloom.ingest: .toe.dir -> spec decompiler (exactness-checked) and
toeloom.knobs on top of it. Pure Python — no TouchDesigner needed, except
the statecross integration round-trip which uses the toeexpand/toecollapse
CLIs (skipped when TD tools are absent, e.g. on CI).

    python3 -m unittest discover -s tests
"""
import shutil
import tempfile
import unittest
from pathlib import Path

from toeloom import ingest as I
from toeloom import knobs as K
from toeloom import patch as P
from toeloom import td

REPO = Path(__file__).resolve().parent.parent
STATECROSS = REPO / "examples" / "statecross" / "statecross.toe"
_TOOLS = Path(td.TOEEXPAND).exists() and Path(td.TOECOLLAPSE).exists()


class TestDecodeParmLine(unittest.TestCase):
    def _rt(self, line):
        """decode -> re-encode must reproduce the original line."""
        name, value = I.decode_parm_line(line)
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
        name, v = I.decode_parm_line("ext0object 67108864 op('./E').module.E(me)")
        self.assertEqual(v, {"mode": 67108864, "raw": "op('./E').module.E(me)"})
        self.assertEqual(P._encode_param(name, v),
                         "ext0object 67108864 op('./E').module.E(me)")

    def test_multitoken_constant_falls_back_to_raw(self):
        name, v = I.decode_parm_line("t 0 0 0 0")
        self.assertEqual(v, {"mode": 0, "raw": "0 0 0"})


class TestParseN(unittest.TestCase):
    def test_plain(self):
        n = I.parse_n("TOP:level\ntile 240 0 130 72\nflags =  viewer 1 parlanguage 0\nend\n")
        self.assertEqual(n["type"], "TOP:level")
        self.assertEqual(n["tile"], [240, 0, 130, 72])
        self.assertNotIn("flags", n)                 # default flags are omitted

    def test_inputs_and_flags(self):
        text = ("TOP:comp\ntile 100 -160 130 72\n"
                "flags =  render on display on parlanguage 0\n"
                "inputs\n{\n\t0 src1\n\t1 ../fx/out1\n}\nend\n")
        n = I.parse_n(text)
        self.assertEqual(n["inputs"], {"0": "src1", "1": "../fx/out1"})
        self.assertEqual(n["flags"], {"render": True, "display": True})
        self.assertEqual(I._synth_n_lines(n), text.rstrip("\n").split("\n"))

    def test_unknown_flags_kept_raw(self):
        n = I.parse_n("COMP:container\ntile 0 0 120 120\n"
                      "flags =  picked on current on viewer 1 parlanguage 0\nend\n")
        self.assertEqual(n["flags"], "=  picked on current on viewer 1 parlanguage 0")

    def test_color_promoted_at_canonical_position(self):
        text = ("COMP:base\ntile 0 0 120 120\nflags =  viewer 1 parlanguage 0\n"
                "color 0.56 0.56 0.56 \nend\n")
        n = I.parse_n(text)
        self.assertEqual(n["color"], [0.56, 0.56, 0.56])
        self.assertEqual(I._synth_n_lines(n), text.rstrip("\n").split("\n"))

    def test_comment_promoted_after_header(self):
        text = ('CHOP:null\ncomment "smoothed level"\ntile 0 0 130 72\n'
                "flags =  viewer 1 parlanguage 0\nend\n")
        n = I.parse_n(text)
        self.assertEqual(n["comment"], "smoothed level")
        self.assertEqual(I._synth_n_lines(n), text.rstrip("\n").split("\n"))

    def test_td_saved_layout_falls_back_to_raw_mid(self):
        # TD itself writes inputs entries as `0 \tsrc` and puts color AFTER
        # the inputs block — unreproducible via fields, so the whole middle
        # is kept as raw extra lines and the synthesis stays byte-identical
        text = ("COMP:container\ntile 0 0 160 90\n"
                "flags =  viewer 1 parlanguage 0\n"
                "inputs\n{\n0 \ttextSpacer\n}\ncolor 0.55 0.55 0.55 \nend\n")
        n = I.parse_n(text)
        self.assertNotIn("inputs", n)                # demoted for fidelity
        self.assertEqual(I._synth_n_lines(n), text.rstrip("\n").split("\n"))


class TestSidecars(unittest.TestCase):
    def test_text_blob_roundtrip(self):
        code = "class E:\n\tdef __init__(self, o):\n\t\tself.o = o\n"
        self.assertEqual(I.decode_text_blob(P._dat_text_blob(code)), code)

    def test_text_blob_bad_frame(self):
        self.assertIsNone(I.decode_text_blob(b"not a text sidecar"))

    def test_text_blob_without_trailing_newline_is_rejected(self):
        # re-encoding would append "\n" -> not byte-identical -> files fallback
        import struct
        body = b"x = 1"
        blob = P._TEXT_PREFIX + struct.pack(">I", len(body)) + body
        self.assertIsNone(I.decode_text_blob(blob))

    def test_network_roundtrip(self):
        entries = [{"from": "audio/bLvl", "in": "aud", "family": "CHOP"},
                   {"from": "mixer/out1", "in": "in_mix", "family": "TOP"}]
        text = P._compinputs_network(entries)
        self.assertEqual(I.decode_network(text), entries)

    def test_network_bad(self):
        self.assertIsNone(I.decode_network("1\nsomethingelse\n{\n}\nend\n"))


def _mini_scaffold(work):
    """A minimal expanded project dir + toc that patch_dir can add nodes to."""
    root = Path(work) / "mini.toe.dir"
    (root / "project1").mkdir(parents=True)
    (Path(work) / "mini.toe.toc").write_text(
        ".build\nproject1.n\nproject1.parm\n", encoding="utf-8")
    (root / "project1.n").write_text(
        "COMP:container\ntile 0 0 400 244\nflags =  viewer 1 parlanguage 0\nend\n",
        encoding="utf-8")
    (root / "project1.parm").write_text("?\n?\n", encoding="utf-8")
    return root


class TestIngestDir(unittest.TestCase):
    """Ingest a mini .toe.dir synthesized by patch.py (no TD needed)."""

    def setUp(self):
        self.work = tempfile.mkdtemp(prefix="toeloom_ingest_")
        self.root = _mini_scaffold(self.work)
        self.spec = {"version": 1, "add": [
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
        report, warnings = P.patch_dir(self.root, self.spec)
        assert not warnings, warnings

    def tearDown(self):
        shutil.rmtree(self.work)

    def test_roundtrip_spec(self):
        spec2, warnings = I.ingest_dir(self.root)
        self.assertEqual(warnings, [])
        adds = {a["node"]: a for a in spec2["add"]}
        self.assertEqual(set(adds), {"project1/box", "project1/note"})
        self.assertEqual(adds["project1/box"]["params"], {"opacity": 0.5})
        kids = {c["node"]: c for c in adds["project1/box"]["children"]}
        self.assertEqual(kids["n1"]["params"]["period"],
                         {"expr": "absTime.seconds", "default": 1})
        self.assertEqual(kids["out1"]["inputs"], {"0": "n1"})
        self.assertEqual(adds["project1/note"]["code"], "hello = 1\n")

    def test_rebuild_is_byte_identical(self):
        spec2, _ = I.ingest_dir(self.root)
        work2 = Path(self.work)
        root2 = work2 / "mini2.toe.dir"
        (root2 / "project1").mkdir(parents=True)
        shutil.copy(work2 / "mini.toe.toc", work2 / "mini2.toe.toc")
        for name in ("project1.n", "project1.parm"):
            shutil.copy(self.root / name, root2 / name)
        P.patch_dir(root2, spec2)
        for p1 in self.root.rglob("*"):
            if not p1.is_file():
                continue
            p2 = root2 / p1.relative_to(self.root)
            self.assertEqual(p1.read_bytes(), p2.read_bytes(), str(p1))


class TestKnobs(unittest.TestCase):
    def _spec(self):
        return {"add": [
            {"node": "project1/viz", "type": "COMP:base", "params": {
                "Baseradius": {"mode": 67108864, "raw": "0.42"},
                "Colorr": {"mode": 67108864, "raw": "1"},
                "Colorg": {"mode": 67108864, "raw": "0.5"},
                "Colorb": {"mode": 67108864, "raw": "0.25"},
                "ext0object": {"mode": 67108864, "raw": "op('./E').module.E(me)"},
                "opacity": 0.5}},
            {"node": "project1/still", "type": "COMP:base",
             "params": {"w": 1280}},
        ]}

    def test_knob_values_moved_only(self):
        values = K.knob_values(None, spec=self._spec())
        self.assertEqual(set(values), {"project1/viz"})   # untouched COMP absent
        knobs = {k["knob"]: k for k in values["project1/viz"]}
        self.assertEqual(knobs["Baseradius"]["value"], 0.42)
        self.assertEqual(knobs["Baseradius"]["kwarg"], "baseradius")
        self.assertNotIn("ext0object", knobs)             # internal customs excluded
        self.assertEqual(knobs["Color"]["value"], [1, 0.5, 0.25])  # RGB bundled
        self.assertEqual(knobs["Color"]["kwarg"], "color")
        self.assertNotIn("Colorr", knobs)                 # components merged away

    def test_spec_diff(self):
        a = self._spec()
        b = {"add": [dict(a["add"][0]), {"node": "project1/extra", "type": "TOP:out"}]}
        b["add"][0] = {"node": "project1/viz", "type": "COMP:base",
                       "params": dict(a["add"][0]["params"], opacity=0.9)}
        diffs = K.spec_diff(a, b)
        kinds = {(d["node"], d["kind"]) for d in diffs}
        self.assertIn(("project1/extra", "added"), kinds)
        self.assertIn(("project1/still", "removed"), kinds)
        self.assertIn(("project1/viz", "param"), kinds)

    def test_format(self):
        self.assertIn("nothing moved", K.format_knobs({}))


@unittest.skipUnless(_TOOLS and STATECROSS.exists(),
                     "needs TD's toeexpand/toecollapse CLIs + statecross example")
class TestStatecrossRoundTrip(unittest.TestCase):
    """Real-data integration: expand the committed statecross.toe, ingest,
    rebuild from the spec, and require BYTE-IDENTICAL files; then collapse
    the rebuild and re-expand to prove it survives (all CLI — no TD GUI)."""

    def test_roundtrip(self):
        work = Path(tempfile.mkdtemp(prefix="toeloom_rt_"))
        try:
            toe = work / "a.toe"
            shutil.copy(STATECROSS, toe)
            td.expand(toe)
            root = Path(str(toe) + ".dir")
            spec, warnings = I.ingest_dir(root, at="project1")
            # only the known-benign warning class is allowed
            for w in warnings:
                self.assertIn(".text frame is unexpected", w, w)

            root2 = work / "b.toe.dir"
            shutil.copytree(root, root2)
            shutil.rmtree(root2 / "project1")
            toc1 = Path(str(toe) + ".toc").read_text(encoding="utf-8").split("\n")
            (work / "b.toe.toc").write_text(
                "\n".join(l for l in toc1 if not l.strip().startswith("project1/")),
                encoding="utf-8")
            report, w2 = P.patch_dir(root2, spec)
            self.assertEqual(w2, [])

            orig = {p.relative_to(root): p for p in root.rglob("*") if p.is_file()}
            new = {p.relative_to(root2): p for p in root2.rglob("*") if p.is_file()}
            self.assertEqual(set(orig), set(new))
            for rel in orig:
                self.assertEqual(orig[rel].read_bytes(), new[rel].read_bytes(), str(rel))
            t2 = (work / "b.toe.toc").read_text(encoding="utf-8").split("\n")
            self.assertEqual({l.strip() for l in toc1 if l.strip()},
                             {l.strip() for l in t2 if l.strip()})
            # (toc ORDER may differ: TD's canonical per-node suffix order is
            # .cparm before .parm; patch registers .parm first. Both load.)

            td.collapse(work / "b.toe")
            shutil.copy(work / "b.toe", work / "c.toe")
            td.expand(work / "c.toe")
            cro = Path(str(work / "c.toe") + ".dir")
            self.assertEqual({p.relative_to(cro) for p in cro.rglob("*") if p.is_file()},
                             set(new))
        finally:
            shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
