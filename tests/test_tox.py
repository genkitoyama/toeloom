"""toeloom .tox output: weave a spec's single top COMP into a standalone
component. TD-free — builds run through the toe* CLIs only (no cparm/table
authoring, no TD launch); verify_tox execution needs a live TD and is
exercised separately.

    python3 -m unittest discover -s tests
"""
import json
import tempfile
import unittest
from pathlib import Path

from toeloom import cli, td, weave


def _spec(**root_extra):
    root = {"node": "project1/fxbox", "type": "COMP:base",
            "children": [
                {"node": "n1", "type": "TOP:noise"},
                {"node": "out1", "type": "TOP:out", "inputs": {"0": "n1"}}]}
    root.update(root_extra)
    return {"version": 1, "add": [root]}


@unittest.skipUnless(Path(td.TOEEXPAND).exists(),
                     "TouchDesigner toe* CLIs not installed")
class TestBuildTox(unittest.TestCase):
    def test_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "fxbox.tox"
            rep = weave.build_tox(_spec(params={"opshortcut": "fxb"}), out)
            self.assertTrue(rep["exists"])
            self.assertEqual(rep["root"], "fxbox")
            self.assertEqual(rep["survival"], {"expected": 2, "found": 2})
            # delivered dir holds only the .tox; intermediates live in build/
            self.assertEqual([p.name for p in Path(tmp).iterdir() if p.is_file()],
                             ["fxbox.tox"])
            # re-expand and inspect: root retargeted + typed, children alive,
            # root params applied through the edits path
            check = Path(tmp) / "check" / "fxbox.tox"
            check.parent.mkdir()
            check.write_bytes(out.read_bytes())
            root = td.expand(check)
            n = (root / "fxbox.n").read_text(encoding="utf-8").split("\n")
            self.assertEqual(n[0], "COMP:base")
            self.assertTrue((root / "fxbox" / "n1.n").exists())
            self.assertTrue((root / "fxbox" / "out1.n").exists())
            self.assertIn("opshortcut",
                          (root / "fxbox.parm").read_text(encoding="utf-8"))

    def test_comp_inputs_on_root_dropped_with_warning(self):
        with tempfile.TemporaryDirectory() as tmp:
            rep = weave.build_tox(
                _spec(comp_inputs=[{"in": "in1", "from": "other/out1"}]),
                Path(tmp) / "fxbox.tox", force=True)
            self.assertTrue(any("comp_inputs" in w for w in rep["warnings"]))

    def test_cli_extension_switch(self):
        with tempfile.TemporaryDirectory() as tmp:
            spec_path = Path(tmp) / "s.json"
            spec_path.write_text(json.dumps(_spec()), encoding="utf-8")
            rc = cli.main(["build", str(spec_path),
                           str(Path(tmp) / "fxbox.tox")])
            self.assertEqual(rc, 0)
            self.assertTrue((Path(tmp) / "fxbox.tox").exists())


class TestToxGuards(unittest.TestCase):
    def test_multiple_tops_refused(self):
        spec = {"add": [{"node": "project1/a", "type": "COMP:base"},
                        {"node": "project1/b", "type": "COMP:base"}]}
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(weave.WeaveError) as cm:
                weave.build_tox(spec, Path(tmp) / "x.tox")
            self.assertIn("ONE top node", str(cm.exception))

    def test_non_comp_root_refused(self):
        spec = {"add": [{"node": "project1/n1", "type": "TOP:noise"}]}
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(weave.WeaveError) as cm:
                weave.build_tox(spec, Path(tmp) / "x.tox")
            self.assertIn("COMP:*", str(cm.exception))

    def test_mcp_flag_refused_for_tox(self):
        with tempfile.TemporaryDirectory() as tmp:
            spec_path = Path(tmp) / "s.json"
            spec_path.write_text(json.dumps(_spec()), encoding="utf-8")
            rc = cli.main(["build", str(spec_path), str(Path(tmp) / "x.tox"),
                           "--mcp", tmp])
            self.assertEqual(rc, 1)

    def test_scaffold_flag_refused_for_tox(self):
        with tempfile.TemporaryDirectory() as tmp:
            spec_path = Path(tmp) / "s.json"
            spec_path.write_text(json.dumps(_spec()), encoding="utf-8")
            rc = cli.main(["build", str(spec_path), str(Path(tmp) / "x.tox"),
                           "--scaffold", "base.toe"])
            self.assertEqual(rc, 1)


if __name__ == "__main__":
    unittest.main()
