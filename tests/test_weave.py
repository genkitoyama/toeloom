"""toeloom.weave: fail-closed gate behavior. Pure Python — the TD-dependent
steps are stubbed or skipped; the full pipeline runs in the e2e (needs TD).

    python3 -m unittest discover -s tests
"""
import contextlib
import unittest
from unittest import mock

from toeloom import catalog
from toeloom.weave import WeaveError, _build_gate, _lint_gate, _survival_gate, build_toe


@contextlib.contextmanager
def no_catalog():
    saved = catalog._cache
    catalog._cache = {}
    try:
        yield
    finally:
        catalog._cache = saved


class TestLintGate(unittest.TestCase):
    BAD = {"add": [{"node": "project1/x", "type": "TOP:doesnotexist"}]}
    GOOD = {"add": [{"node": "project1/x", "type": "TOP:noise"}]}

    def test_lint_errors_block(self):
        with self.assertRaises(WeaveError) as cm:
            _lint_gate(self.BAD, force=False)
        self.assertIn("unknown-type", str(cm.exception))
        self.assertTrue(cm.exception.issues)

    def test_force_overrides(self):
        _lint_gate(self.BAD, force=True)          # must not raise

    def test_clean_spec_passes(self):
        self.assertEqual([i for i in _lint_gate(self.GOOD, force=False)
                          if i["level"] == "error"], [])

    def test_missing_catalog_blocks(self):
        with no_catalog():
            with self.assertRaises(WeaveError) as cm:
                _lint_gate(self.GOOD, force=False)
        self.assertIn("no-catalog", str(cm.exception))

    def test_build_toe_does_not_mutate_caller_spec(self):
        spec = {"add": [{"node": "project1/x", "type": "levelTOP"}]}
        # stop right after the lint+build gates by faking a mismatch
        with mock.patch("toeloom.td.app_build", return_value="9999.1"):
            with self.assertRaises(WeaveError):
                build_toe(spec, "/tmp/never_written.toe")
        self.assertEqual(spec["add"][0]["type"], "levelTOP")   # untouched


class TestBuildGate(unittest.TestCase):
    def test_mismatch_is_error_by_default(self):
        with mock.patch("toeloom.td.app_build", return_value="9999.1"):
            with self.assertRaises(WeaveError) as cm:
                _build_gate(allow_build_mismatch=False)
            self.assertIn("harvest", str(cm.exception))

    def test_mismatch_allowed_becomes_warning(self):
        with mock.patch("toeloom.td.app_build", return_value="9999.1"):
            warns = _build_gate(allow_build_mismatch=True)
        self.assertEqual(len(warns), 1)

    def test_matching_build_is_silent(self):
        with mock.patch("toeloom.td.app_build",
                        return_value=catalog.catalog_build()):
            self.assertEqual(_build_gate(False), [])

    def test_unknown_app_build_is_silent(self):
        # no TD installed -> can't compare; the tools gate reports that instead
        with mock.patch("toeloom.td.app_build", return_value=None):
            self.assertEqual(_build_gate(False), [])


class TestSurvivalGate(unittest.TestCase):
    def test_no_adds_is_trivially_ok(self):
        self.assertEqual(_survival_gate("/nonexistent.toe", []),
                         {"expected": 0, "found": 0})

    def test_missing_node_raises(self):
        # fake re-expansion: expand() returns a dir WITHOUT the expected .n
        import tempfile
        from pathlib import Path
        toe = Path(tempfile.mkdtemp()) / "x.toe"
        toe.write_bytes(b"fake")
        empty = Path(tempfile.mkdtemp())
        with mock.patch("toeloom.td.expand", return_value=empty):
            with self.assertRaises(WeaveError) as cm:
                _survival_gate(toe, [("add-node", "project1/ghost", "TOP:noise")])
        self.assertIn("did NOT survive", str(cm.exception))

    def test_surviving_node_passes(self):
        import tempfile
        from pathlib import Path
        toe = Path(tempfile.mkdtemp()) / "x.toe"
        toe.write_bytes(b"fake")
        root = Path(tempfile.mkdtemp())
        (root / "project1").mkdir()
        (root / "project1" / "a.n").write_text("TOP:noise\nend\n", encoding="utf-8")
        with mock.patch("toeloom.td.expand", return_value=root):
            self.assertEqual(_survival_gate(toe, [("add-node", "project1/a", "x")]),
                             {"expected": 1, "found": 1})


if __name__ == "__main__":
    unittest.main()
