"""TD-authored binary sidecars: `.cparm` (custom parameters) and `.table`
(Table DAT cells).

Both formats are binary and build-dependent, and a malformed `.cparm`
CRASHES TD on load — so they are never hand-written. Instead TD's official
API authors them: build a scratch COMP with the params/cells, save a .tox,
expand it, extract the sidecar. patch.py then grafts the bytes onto the
target node (`cparm` field / `files[".table"]`).

Declarative use (what weave.py does for you): give any COMP node a
``cparm_spec`` or any Table DAT a ``table_spec`` and the spec below is
authored + grafted automatically. Authoring launches TD once per sidecar.

cparm_spec:
    { "page": "Settings",
      "params": [
        {"name": "Brightness", "type": "Float", "default": 0.5, "min": 0, "max": 2},
        {"name": "Mode", "type": "Menu", "default": "b",
         "menu": [["a", "Alpha"], ["b", "Beta"]]} ] }
    # name rule: leading capital, then lowercase/digits only ("Oscinport",
    # NOT "OscInPort" — TD rejects inner capitals)
    # types: Float Int Toggle Str Menu StrMenu Pulse RGB RGBA File Folder
    #        Python XY XYZ OP

table_spec (either form):
    { "tsv": "name\\tfile\\nintro\\tintro.mov" }
    { "rows": [["name", "file"], ["intro", "intro.mov"]] }
"""
import json
import os
import tempfile
from pathlib import Path

from . import td

# TD-side snippet: author custom params via the official API, save a .tox.
_CPARM_SNIPPET = '''
def run(OUT):
    import json, os

    spec = json.load(open(os.environ["SIDECAR_SPEC"], encoding="utf-8"))
    out_tox = os.environ["SIDECAR_OUT"]

    c = root.create(baseCOMP, "cparm_src")
    page = c.appendCustomPage(spec.get("page", "Custom"))

    METHODS = {"Float": "appendFloat", "Int": "appendInt", "Toggle": "appendToggle",
               "Str": "appendStr", "Menu": "appendMenu", "StrMenu": "appendStrMenu",
               "Pulse": "appendPulse", "RGB": "appendRGB", "RGBA": "appendRGBA",
               "File": "appendFile", "Folder": "appendFolder", "Python": "appendPython",
               "XY": "appendXY", "XYZ": "appendXYZ", "OP": "appendOP"}
    MULTI = {"RGB": "rgb", "RGBA": "rgba", "XY": "xy", "XYZ": "xyz"}
    log = []

    for p in spec.get("params", []):
        m = METHODS.get(p.get("type"))
        if not m or not hasattr(page, m):
            log.append("unsupported type for %s: %s" % (p.get("name"), p.get("type")))
            continue
        try:
            getattr(page, m)(p["name"], label=p.get("label", p["name"]))
        except Exception as e:
            log.append("append %s: %r" % (p["name"], e)); continue
        try:
            if p.get("type") in ("Menu", "StrMenu") and p.get("menu"):
                par = getattr(c.par, p["name"])
                par.menuNames = [x[0] for x in p["menu"]]
                par.menuLabels = [x[1] for x in p["menu"]]
            if "default" in p:
                if p["type"] in MULTI:
                    for i, suf in enumerate(MULTI[p["type"]]):
                        pp = getattr(c.par, p["name"] + suf)
                        pp.default = p["default"][i]; pp.val = p["default"][i]
                else:
                    pp = getattr(c.par, p["name"])
                    pp.default = p["default"]; pp.val = p["default"]
            if "min" in p:
                pp = getattr(c.par, p["name"]); pp.normMin = p["min"]; pp.min = p["min"]
                if p.get("clamp"): pp.clampMin = True
            if "max" in p:
                pp = getattr(c.par, p["name"]); pp.normMax = p["max"]; pp.max = p["max"]
                if p.get("clamp"): pp.clampMax = True
        except Exception as e:
            log.append("attrs %s: %r" % (p["name"], e))

    c.save(out_tox)
    json.dump({"saved": out_tox, "customPars": [p.name for p in c.customPars], "log": log},
              open(OUT, "w", encoding="utf-8"), indent=1, default=str)
'''

# TD-side snippet: author Table DAT cells (t.text / appendRow DO populate the
# binary .table; a TSV written to the .text sidecar is ignored on load).
_TABLE_SNIPPET = '''
def run(OUT):
    import json, os

    spec = json.load(open(os.environ["SIDECAR_SPEC"], encoding="utf-8"))
    out_tox = os.environ["SIDECAR_OUT"]

    c = root.create(baseCOMP, "table_src")
    t = c.create(tableDAT, "tbl")
    if spec.get("tsv") is not None:
        t.text = spec["tsv"]                       # API parses TSV into cells
    else:
        t.clear()
        for row in spec.get("rows", []):
            t.appendRow([str(x) for x in row])

    c.save(out_tox)
    json.dump({"saved": out_tox, "numRows": t.numRows, "numCols": t.numCols,
               "cell00": (t[0, 0].val if t.numRows and t.numCols else None)},
              open(OUT, "w", encoding="utf-8"), indent=1, default=str)
'''

_KINDS = {
    "cparm": (_CPARM_SNIPPET, "cparm_src.cparm"),
    "table": (_TABLE_SNIPPET, "*.table"),
}


def _author(kind, spec_dict, out_path, timeout=90):
    """Run the TD-side authoring snippet for `kind`, extract the sidecar bytes
    to out_path. Returns {ok: True, ...} or {error: ...}."""
    snippet, pattern = _KINDS[kind]
    work = Path(tempfile.mkdtemp(prefix="toeloom_%s_" % kind))
    spec_path = work / "spec.json"
    spec_path.write_text(json.dumps(spec_dict), encoding="utf-8")
    tox = work / "src.tox"
    os.environ["SIDECAR_SPEC"] = str(spec_path)
    os.environ["SIDECAR_OUT"] = str(tox)
    authored = td.run_in_td(snippet, timeout=timeout)
    if not tox.exists():
        return {"error": "TD did not author the .tox", "detail": authored}
    td.expand(tox)
    cands = sorted((work / "src.tox.dir").rglob(pattern))
    if not cands:
        return {"error": "no .%s produced (empty spec?)" % kind, "detail": authored}
    Path(out_path).write_bytes(cands[0].read_bytes())
    return {"ok": True, kind: str(out_path), "authored": authored}


def make_cparm(spec_dict, out_cparm, timeout=90):
    return _author("cparm", spec_dict, out_cparm, timeout)


def make_table(spec_dict, out_table, timeout=90):
    return _author("table", spec_dict, out_table, timeout)


def _walk(entries):
    for e in entries:
        yield e
        yield from _walk(e.get("children", []))


def needs_td(spec):
    """True when weaving this spec must launch TD (inline sidecar specs)."""
    return any(isinstance(e.get("cparm_spec"), dict) or isinstance(e.get("table_spec"), dict)
               for e in _walk(spec.get("add", [])))


def author_all(spec, work):
    """Author every inline cparm_spec/table_spec in the spec (mutating it to
    reference the produced files). Returns {"cparms": [...], "tables": [...]}
    node lists. Raises on authoring failure."""
    work = Path(work)
    out = {"cparms": [], "tables": []}
    for i, e in enumerate(_walk(spec.get("add", []))):
        cs = e.get("cparm_spec")
        if isinstance(cs, dict):
            cp = work / ("cparm_%d.cparm" % i)
            res = make_cparm(cs, cp)
            if not res.get("ok"):
                raise RuntimeError("cparm authoring failed for %r: %s" % (e.get("node"), res))
            e.pop("cparm_spec")
            e["cparm"] = str(cp)
            out["cparms"].append(e.get("node"))
        ts = e.get("table_spec")
        if isinstance(ts, dict):
            tp = work / ("table_%d.table" % i)
            res = make_table(ts, tp)
            if not res.get("ok"):
                raise RuntimeError("table authoring failed for %r: %s" % (e.get("node"), res))
            e.pop("table_spec")
            files = dict(e.get("files") or {})
            files[".table"] = str(tp)
            e["files"] = files
            out["tables"].append(e.get("node"))
    return out
