"""Platform block of td.py — Windows install discovery, tool paths, build
lookup, running-TD guard — plus the LF guarantee of patch's sidecar writes.
Pure Python, everything mocked; no TouchDesigner needed.

    python3 -m unittest discover -s tests
"""
import os
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

from toeloom import patch, td


class TestToolPaths(unittest.TestCase):
    def test_windows_layout(self):
        app = r"C:\Program Files\Derivative\TouchDesigner.2025.32460"
        exp, col, bin_, scaf = td._tool_paths(app, is_win=True)
        self.assertTrue(exp.endswith(os.path.join("bin", "toeexpand.exe")))
        self.assertTrue(col.endswith(os.path.join("bin", "toecollapse.exe")))
        self.assertTrue(bin_.endswith(os.path.join("bin", "TouchDesigner.exe")))
        self.assertTrue(scaf.endswith(os.path.join(
            "Samples", "Setup", "Base", "NewProject.toe")))

    def test_macos_layout_unchanged(self):
        exp, col, bin_, scaf = td._tool_paths(
            "/Applications/TouchDesigner.app", is_win=False)
        self.assertEqual(
            exp, "/Applications/TouchDesigner.app/Contents/MacOS/toeexpand")
        self.assertEqual(
            scaf, "/Applications/TouchDesigner.app"
                  "/Contents/Resources/tfs/Samples/Setup/Base/NewProject.toe")


class TestWinDefaultApp(unittest.TestCase):
    def test_picks_newest_build(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp) / "Derivative"
            (d / "TouchDesigner.2023.11340").mkdir(parents=True)
            (d / "TouchDesigner.2025.32460").mkdir()
            (d / "TouchDesigner.2024.28110").mkdir()
            got = td._win_default_app(programfiles=tmp)
            self.assertTrue(got.endswith("TouchDesigner.2025.32460"))

    def test_missing_install_still_returns_a_path(self):
        # fail-closed happens later in require_tools, with a clear message
        with tempfile.TemporaryDirectory() as tmp:
            got = td._win_default_app(programfiles=tmp)
            self.assertIn("TouchDesigner", got)


class TestAppBuildWindows(unittest.TestCase):
    def test_parsed_from_install_folder_name(self):
        app = r"C:\Program Files\Derivative\TouchDesigner.2025.32460"
        with mock.patch.object(td, "_IS_WIN", True), \
             mock.patch.object(td, "TD_APP", app):
            self.assertEqual(td.app_build(), "2025.32460")

    def test_unparseable_name_is_none(self):
        with mock.patch.object(td, "_IS_WIN", True), \
             mock.patch.object(td, "TD_APP", r"D:\tools\TouchDesigner"):
            self.assertIsNone(td.app_build())


class TestTdRunningWindows(unittest.TestCase):
    def _run(self, stdout):
        return mock.Mock(return_value=types.SimpleNamespace(
            stdout=stdout, stderr="", returncode=0))

    def test_tasklist_detects_running_td(self):
        fake = self._run("TouchDesigner.exe    1234 Console    1  512,000 K\n")
        with mock.patch.object(td, "_IS_WIN", True), \
             mock.patch.object(td.subprocess, "run", fake):
            self.assertTrue(td.td_running())
        self.assertEqual(fake.call_args[0][0][0], "tasklist")

    def test_tasklist_no_match_is_false(self):
        fake = self._run("INFO: No tasks are running which match the "
                         "specified criteria.\n")
        with mock.patch.object(td, "_IS_WIN", True), \
             mock.patch.object(td.subprocess, "run", fake):
            self.assertFalse(td.td_running())


class TestRequireToolsMessage(unittest.TestCase):
    def test_actionable_error_mentions_td_app(self):
        with mock.patch.object(td, "TOEEXPAND", "/nope/toeexpand"), \
             mock.patch.object(td, "TOECOLLAPSE", "/nope/toecollapse"), \
             mock.patch.object(td, "SCAFFOLD", "/nope/NewProject.toe"):
            with self.assertRaises(RuntimeError) as cm:
                td.require_tools()
            self.assertIn("TD_APP", str(cm.exception))


class TestSidecarWritesAreLF(unittest.TestCase):
    def test_write_text_emits_lf_bytes(self):
        # trivially true on POSIX; on the Windows CI runner this is the real
        # assertion (default text mode would write CRLF and break round-trips)
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "x.n"
            patch._write_text(p, "a\nb\n")
            self.assertEqual(p.read_bytes(), b"a\nb\n")


if __name__ == "__main__":
    unittest.main()
