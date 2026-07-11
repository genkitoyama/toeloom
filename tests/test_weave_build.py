"""toeloom.weave build_toe integration: needs the toe* CLIs (a TD install)
but never launches TD. Skipped where TouchDesigner isn't installed (CI).

    python3 -m unittest discover -s tests
"""
import tempfile
import unittest
from pathlib import Path

from toeloom import td
from toeloom.weave import build_toe

SPEC = {"add": [{"node": "project1/demo", "type": "COMP:container", "children": [
    {"node": "src", "type": "TOP:noise"},
    {"node": "lev", "type": "TOP:level", "inputs": {"0": "src"},
     "params": {"brightness1": 1.5}},
    {"node": "out1", "type": "TOP:out", "inputs": {"0": "lev"}}]}]}


@unittest.skipUnless(Path(td.TOEEXPAND).exists(), "TouchDesigner not installed")
class TestBuildDirectoryHygiene(unittest.TestCase):
    def setUp(self):
        self.work = Path(tempfile.mkdtemp(prefix="toeloom_build_"))
        self.out = self.work / "demo.toe"

    def test_delivered_dir_holds_only_the_toe(self):
        rep = build_toe(SPEC, self.out)
        self.assertTrue(self.out.exists())
        self.assertEqual(rep["survival"], {"expected": 4, "found": 4})
        top = sorted(p.name for p in self.work.iterdir())
        self.assertEqual(top, ["build", "demo.toe"])       # no .dir/.toc/.bkp/cparm_*
        build = {p.name for p in (self.work / "build").iterdir()}
        self.assertIn("demo.toe.dir", build)               # intermediates live here
        self.assertIn("demo.toe.toc", build)

    def test_rebuild_into_same_path_is_clean(self):
        build_toe(SPEC, self.out)
        spec2 = {"add": [{"node": "project1/other", "type": "TOP:ramp"}]}
        rep = build_toe(spec2, self.out)
        self.assertEqual(rep["nodes"], 1)
        self.assertEqual(rep["survival"], {"expected": 1, "found": 1})
        # stale expansion of the FIRST build must not leak into the second
        root = self.work / "build" / "demo.toe.dir"
        self.assertFalse((root / "project1" / "demo.n").exists())
        self.assertTrue((root / "project1" / "other.n").exists())

    def test_external_code_file_delivered_next_to_toe(self):
        spec = {"add": [{"node": "project1/logicdat", "type": "DAT:text",
                         "external": "code/logic.py", "code": "x = 1\n"}]}
        build_toe(spec, self.out)
        # the DAT loads code/logic.py relative to the .toe at runtime -- it
        # must be delivered alongside, not stranded in build/
        self.assertTrue((self.work / "code" / "logic.py").exists())

    def test_legacy_build_in_place(self):
        rep = build_toe(SPEC, self.out, builddir=self.work)
        self.assertTrue((self.work / "demo.toe.dir").is_dir())
        self.assertEqual(rep["builddir"], str(self.work))


if __name__ == "__main__":
    unittest.main()
