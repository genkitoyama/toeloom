"""toeloom.mcp: live-tweak bridge to touchdesigner-mcp. Pure Python — no TD
(HTTP is a canned local server; the knobs bridge is a fake script).

    python3 -m unittest discover -s tests
"""
import contextlib
import io
import json
import os
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from toeloom import cli
from toeloom import mcp as M
from toeloom import spec as S
from toeloom.compose import compose


def _mk_tox(tmp):
    """Mimic the extracted touchdesigner-mcp-td folder (tox + modules/)."""
    d = Path(tmp) / "touchdesigner-mcp-td"
    d.mkdir()
    (d / M.TOX_NAME).write_bytes(b"tox")
    (d / "modules").mkdir()
    return d


class TestResolveTox(unittest.TestCase):
    def test_dir_or_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = _mk_tox(tmp)
            self.assertEqual(M.resolve_tox(d), (d / M.TOX_NAME).resolve())
            self.assertEqual(M.resolve_tox(d / M.TOX_NAME), (d / M.TOX_NAME).resolve())

    def test_env_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = _mk_tox(tmp)
            old = os.environ.get(M.ENV_TOX)
            os.environ[M.ENV_TOX] = str(d)
            try:
                self.assertEqual(M.resolve_tox(), (d / M.TOX_NAME).resolve())
            finally:
                if old is None:
                    del os.environ[M.ENV_TOX]
                else:
                    os.environ[M.ENV_TOX] = old

    def test_missing_is_fail_closed(self):
        with self.assertRaises(ValueError):
            M.resolve_tox("/no/such/place")
        old = os.environ.pop(M.ENV_TOX, None)
        try:
            with self.assertRaises(ValueError):
                M.resolve_tox()
        finally:
            if old is not None:
                os.environ[M.ENV_TOX] = old


class TestAttach(unittest.TestCase):
    def test_attach_idempotent_and_lints(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = _mk_tox(tmp)
            spec = compose("show", [{"node": "viz", "type": "COMP:base"}])
            n1 = M.attach_mcp(spec, d)
            n2 = M.attach_mcp(spec, d)
            self.assertIs(n1, n2)                      # attached once
            self.assertIn("project1/" + M.NODE_NAME,
                          [n["node"] for n in spec["add"]])
            self.assertEqual(n1["params"]["enableexternaltox"], 1)
            self.assertTrue(n1["params"]["externaltox"].endswith(M.TOX_NAME))
            self.assertFalse(S.errors(S.lint(spec)))

    def test_base_derived_from_spec(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = _mk_tox(tmp)
            spec = {"add": [{"node": "root/x", "type": "COMP:base"}]}
            n = M.attach_mcp(spec, d)
            self.assertEqual(n["node"], "root/" + M.NODE_NAME)


class _Handler(BaseHTTPRequestHandler):
    canned = {}
    last_path = None
    last_body = None

    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0))
        _Handler.last_body = json.loads(self.rfile.read(n))
        _Handler.last_path = self.path
        body = json.dumps(self.canned).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


def _serve(canned):
    _Handler.canned = canned
    srv = HTTPServer(("127.0.0.1", 0), _Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def _closed_port():
    srv = HTTPServer(("127.0.0.1", 0), _Handler)
    port = srv.server_address[1]
    srv.server_close()                                 # never listened
    return port


_DBG = "20260712_09:27:01.1 [DEBUG]\tScript evaluated. Raw result: None\n"


class TestExecPython(unittest.TestCase):
    def test_roundtrip_live_shape(self):
        # what the real tox returns: result IS the evaluated value, and
        # stdout carries the tox's own [DEBUG] log lines (実機 e2e で確認)
        srv = _serve({"success": True, "error": None,
                      "data": {"result": "/tmp/x.toe", "stdout": _DBG}})
        try:
            r = M.exec_python("project.save()", port=srv.server_address[1])
        finally:
            srv.shutdown()
            srv.server_close()
        self.assertTrue(r["success"])
        self.assertEqual(r["value"], "/tmp/x.toe")
        self.assertEqual(_Handler.last_path, "/api/td/server/exec")
        self.assertEqual(_Handler.last_body, {"script": "project.save()"})

    def test_roundtrip_spec_shape(self):
        # the upstream OpenAPI spec wraps it as {"result": {"value": ...}}
        srv = _serve({"success": True, "error": None,
                      "data": {"result": {"value": 42}, "stdout": ""}})
        try:
            r = M.exec_python("6*7", port=srv.server_address[1])
        finally:
            srv.shutdown()
            srv.server_close()
        self.assertTrue(r["success"])
        self.assertEqual(r["value"], 42)

    def test_unreachable_is_soft_error(self):
        r = M.exec_python("1+1", port=_closed_port(), timeout=2.0)
        self.assertFalse(r["success"])
        self.assertIn("cannot reach", r["error"])


class TestLivesyncCLI(unittest.TestCase):
    def _fake_td_json_net(self, tmp):
        """A fake td-json-net checkout with an importable knobs module."""
        root = Path(tmp) / "td-json-net"
        (root / "toedir").mkdir(parents=True)
        (root / "toedir" / "knobs.py").write_text(
            "def knob_values(src, at='project1'):\n"
            "    return {'project1/demo':\n"
            "            [{'knob': 'Gain', 'kwarg': 'gain', 'value': 0.42}],\n"
            "            'project1/mcp_webserver_base':\n"
            "            [{'knob': 'Port', 'kwarg': 'port', 'value': 9981}]}\n",
            encoding="utf-8")
        return root

    def test_blocked_when_td_unreachable(self):
        with tempfile.TemporaryDirectory() as tmp:
            toe = Path(tmp) / "x.toe"
            toe.write_bytes(b"toe")
            rc = cli.main(["livesync", str(toe), "--port", str(_closed_port())])
            self.assertEqual(rc, 1)

    def test_blocked_when_td_saved_other_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            toe = Path(tmp) / "x.toe"
            toe.write_bytes(b"toe")
            srv = _serve({"success": True, "error": None,
                          "data": {"result": "/somewhere/else.toe",
                                   "stdout": _DBG}})
            try:
                rc = cli.main(["livesync", str(toe),
                               "--port", str(srv.server_address[1])])
            finally:
                srv.shutdown()
                srv.server_close()
            self.assertEqual(rc, 1)

    def test_blocked_when_no_path_reported(self):
        # save succeeded but TD reported no path -> fail closed
        with tempfile.TemporaryDirectory() as tmp:
            toe = Path(tmp) / "x.toe"
            toe.write_bytes(b"toe")
            srv = _serve({"success": True, "error": None,
                          "data": {"result": None, "stdout": _DBG}})
            try:
                rc = cli.main(["livesync", str(toe),
                               "--port", str(srv.server_address[1])])
            finally:
                srv.shutdown()
                srv.server_close()
            self.assertEqual(rc, 1)

    def test_save_and_bridge_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            toe = Path(tmp) / "x.toe"
            toe.write_bytes(b"toe")
            srv = _serve({"success": True, "error": None,
                          "data": {"result": str(toe), "stdout": _DBG}})
            old = os.environ.get("TD_JSON_NET")
            os.environ["TD_JSON_NET"] = str(self._fake_td_json_net(tmp))
            buf = io.StringIO()
            try:
                with contextlib.redirect_stdout(buf):
                    rc = cli.main(["livesync", str(toe),
                                   "--port", str(srv.server_address[1])])
            finally:
                srv.shutdown()
                srv.server_close()
                if old is None:
                    del os.environ["TD_JSON_NET"]
                else:
                    os.environ["TD_JSON_NET"] = old
            self.assertEqual(rc, 0)
            out = buf.getvalue()
            self.assertIn("project1/demo", out)             # user knob reported
            self.assertIn("gain", out)
            self.assertNotIn("mcp_webserver_base", out)     # infra cparm filtered

    def test_bridge_blocked_without_td_json_net(self):
        with tempfile.TemporaryDirectory() as tmp:
            toe = Path(tmp) / "x.toe"
            toe.write_bytes(b"toe")
            old = os.environ.get("TD_JSON_NET")
            os.environ["TD_JSON_NET"] = str(Path(tmp) / "nowhere")
            try:
                rc = cli.main(["livesync", str(toe), "--no-save"])
            finally:
                if old is None:
                    del os.environ["TD_JSON_NET"]
                else:
                    os.environ["TD_JSON_NET"] = old
            self.assertEqual(rc, 1)


if __name__ == "__main__":
    unittest.main()
