"""toeloom.mcp: live-tweak bridge to touchdesigner-mcp (8beeeaaat).

toeloom generates .toe files batch-style (TD closed; the spec JSON is the
truth). touchdesigner-mcp drives an OPEN TouchDesigner through a WebServer
DAT (default http://127.0.0.1:9981). The two are complementary; the
round-trip:

    1. toeloom build spec.json out.toe --mcp ~/apps/touchdesigner-mcp-td
         -> bundles the mcp_webserver_base COMP as an external-tox reference
    2. open the .toe in TD; the AI tweaks params via touchdesigner-mcp
       (or a human turns the knobs)
    3. toeloom livesync out.toe
         -> POSTs project.save() into the open TD, then harvests moved knobs

Two operational caveats (memo):
  1. Mode split: td.run_in_td / snap refuse to run while a TD is open
     (process guard — licence/pref clash). Generate/verify with TD closed,
     live-tweak with TD open; no build/verify during a live session
     (recover changes through livesync's save -> ingest path instead).
  2. Version gate: touchdesigner-mcp checks tox <-> server version on every
     tool call and fails fast on a mismatch. When the npx server updates,
     re-download touchdesigner-mcp-td.zip and replace the whole extracted
     folder. The tox references its sibling modules/ by relative path, so
     keep the folder structure intact — externaltox must point INTO the
     extracted folder. Nothing is baked into the .toe (TD re-reads the tox
     on every open), so a folder swap updates already-built .toe files too.

Get the tox: https://github.com/8beeeaaat/touchdesigner-mcp/releases/latest
(point --mcp or $TD_MCP_TOX at the extracted touchdesigner-mcp-td folder)
"""
import json
import os
import urllib.error
import urllib.request
from pathlib import Path

TOX_NAME = "mcp_webserver_base.tox"
NODE_NAME = "mcp_webserver_base"        # placement name recommended upstream
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 9981                     # WebServer DAT default
ENV_TOX = "TD_MCP_TOX"


def resolve_tox(path=None):
    """Resolve the absolute path of mcp_webserver_base.tox from an explicit
    path or $TD_MCP_TOX. Accepts the extracted folder or the tox itself;
    raises ValueError (fail-closed) when it cannot be found."""
    raw = path or os.environ.get(ENV_TOX)
    if not raw:
        raise ValueError(
            "no tox location given (--mcp PATH or $%s); download "
            "touchdesigner-mcp-td.zip from the touchdesigner-mcp releases "
            "and point at the extracted folder" % ENV_TOX)
    p = Path(raw).expanduser()
    if p.is_dir():
        p = p / TOX_NAME
    if not p.is_file():
        raise ValueError("tox not found: %s (check the extracted "
                         "touchdesigner-mcp-td folder)" % p)
    return p.resolve()


def _spec_base(spec):
    """Derive the root COMP ('project1') from the spec's first top node."""
    for n in spec.get("add", []):
        parts = n.get("node", "").strip("/").split("/")
        if parts and parts[0]:
            return parts[0]
    return "project1"


def mcp_node(tox=None, name=NODE_NAME):
    """Spec node that carries the touchdesigner-mcp WebServer COMP as an
    external-tox reference (read from disk on every open, never baked in)."""
    p = resolve_tox(tox)
    return {"node": name, "type": "COMP:base",
            "params": {"externaltox": str(p), "enableexternaltox": 1}}


def attach_mcp(spec, tox=None, base=None, name=NODE_NAME):
    """Add the mcp node next to the spec's top COMP (idempotent). base
    defaults to the spec's own root. Returns the attached node."""
    base = base or _spec_base(spec)
    path = base.strip("/") + "/" + name
    for n in spec.get("add", []):
        if n.get("node") == path:
            return n                               # already attached
    node = mcp_node(tox, name=path)
    spec.setdefault("add", []).append(node)
    return node


def exec_python(script, host=DEFAULT_HOST, port=DEFAULT_PORT, timeout=15.0):
    """Run Python inside the OPEN TouchDesigner via touchdesigner-mcp's
    WebServer (POST /api/td/server/exec). Returns {"success", "value",
    "stdout", "stderr", "error"}; connection failures come back as
    success=False with a hint instead of raising, so CLIs can just print."""
    url = "http://%s:%d/api/td/server/exec" % (host, port)
    body = json.dumps({"script": script}).encode("utf-8")
    req = urllib.request.Request(url, data=body,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, OSError, ValueError) as e:
        return {"success": False, "value": None, "stdout": "", "stderr": "",
                "error": "cannot reach mcp_webserver_base (%s): %s — open the "
                         "project in TD and check the tox / port" % (url, e)}
    data = payload.get("data") or {}
    # the live tox returns the evaluated value directly in "result"; the
    # OpenAPI spec wraps it as {"result": {"value": ...}} — accept both
    result = data.get("result")
    value = result.get("value") if isinstance(result, dict) else result
    return {"success": bool(payload.get("success")),
            "value": value,
            "stdout": data.get("stdout", "") or "",
            "stderr": data.get("stderr", "") or "",
            "error": payload.get("error")}
