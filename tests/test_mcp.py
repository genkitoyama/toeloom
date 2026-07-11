"""toeloom.mcp: live-tweak bridge to touchdesigner-mcp. Pure Python — no TD
(HTTP is a canned local server; the knobs bridge is a fake script).

    python3 -m unittest discover -s tests
"""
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


class TestExecPython(unittest.TestCase):
    def test_roundtrip(self):
        srv = _serve({"success": True, "error": None,
                      "data": {"result": {"value": None}, "stdout": "/tmp/x.toe\n"}})
        try:
            r = M.exec_python("project.save()", port=srv.server_address[1])
        finally:
            srv.shutdown()
            srv.server_close()
        self.assertTrue(r["success"])
        self.assertEqual(r["stdout"].strip(), "/tmp/x.toe")
        self.assertEqual(_Handler.last_path, "/api/td/server/exec")
        self.assertEqual(_Handler.last_body, {"script": "project.save()"})

    def test_unreachable_is_soft_error(self):
        r = M.exec_python("1+1", port=_closed_port(), timeout=2.0)
        self.assertFalse(r["success"])
        self.assertIn("cannot reach", r["error"])


class TestLivesyncCLI(unittest.TestCase):
    def _fake_td_json_net(self, tmp, rc=0):
        """A fake td-json-net checkout whose knobs.py just echoes."""
        root = Path(tmp) / "td-json-net"
        (root / "toedir").mkdir(parents=True)
        (root / "toedir" / "knobs.py").write_text(
            "import sys\nprint('knobs: fake-harvest', sys.argv[1])\n"
            "sys.exit(%d)\n" % rc, encoding="utf-8")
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
                          "data": {"result": {"value": None},
                                   "stdout": "/somewhere/else.toe\n"}})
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
                          "data": {"result": {"value": None},
                                   "stdout": str(toe) + "\n"}})
            old = os.environ.get("TD_JSON_NET")
            os.environ["TD_JSON_NET"] = str(self._fake_td_json_net(tmp))
            try:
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
