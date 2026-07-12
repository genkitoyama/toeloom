"""Recover the knob values a user tuned in TD's GUI, in a form that goes
back into code.

Workflow (the slider loop — and the harvest half of `toeloom livesync`):

    1. weave a .toe whose COMPs expose cparm sliders (cparm_spec)
    2. the user (or an AI via touchdesigner-mcp) tunes them in TD and saves
    3. knob_values("tuned.toe") -> only the knobs that MOVED, with values
    4. write those values back into the recipe arguments / defaults

How it works: `.parm` stores non-default values only, so ingesting the tuned
.toe and extracting the custom-mode params (the cparm bit) yields exactly
"what the user moved". Knob -> kwarg naming is lower() for now; when recipes
grow a knob->kwarg table (as td-json-net's archetypes had), plug it into
_kwarg_for.

Direct tweaks beyond the sliders are caught by spec_diff (a semantic diff
between the generated spec and the ingested tuned spec).

Library:
    from toeloom import knobs
    tuned = knobs.knob_values("tuned.toe", at="project1")
    # -> {"project1/viz/rings": [{"knob": "Baseradius", "kwarg": "baseradius",
    #                             "value": 0.42}, ...], ...}
    changes = knobs.spec_diff(spec_generated, spec_ingested)
"""
import json
from pathlib import Path

from . import ingest
from . import patch

_CUSTOM = patch._EXT_MODE           # 67108864 = the custom-parameter mode bit


def _kwarg_for(knob):
    """Knob name -> code-side kwarg name. lower() until recipes carry a map."""
    return knob.lower()


def _parse_value(raw):
    toks = ingest._split_rest(raw)
    if len(toks) != 1:
        return raw
    text, quoted = toks[0]
    if quoted:
        return text
    try:
        f = float(text)
        return int(f) if f.is_integer() else f
    except ValueError:
        return text


def _ingest(src, at):
    src = Path(src)
    if src.is_dir():
        return ingest.ingest_dir(src, at=at)
    return ingest.ingest_toe(src, at=at)


def _walk(adds, prefix=""):
    for a in adds:
        path = a["node"].strip("/") if not prefix else prefix + "/" + a["node"].strip("/")
        yield path, a
        yield from _walk(a.get("children", []) or [], path)


def _group_rgb(knobs):
    """Bundle RGB(A) knobs (Colorr/Colorg/Colorb) into one entry
    {kwarg: 'color', value: [r, g, b]}. Touching one component makes TD save
    the whole group (the others land at their defaults), so returning the
    bundle matches the write-back target (color=(r, g, b)). A base is only
    bundled when at least its r/g/b components are all present — TD appends
    r/g/b(/a) to the cparm base name, so a real group always shows all three."""
    by_base = {}
    for k in knobs:
        name = k["knob"]
        if len(name) > 1 and name[-1] in "rgba":
            by_base.setdefault(name[:-1], {})[name[-1]] = k["value"]
    groups = {base: comps for base, comps in by_base.items()
              if {"r", "g", "b"} <= set(comps)}
    grouped, used = [], set()
    for k in knobs:
        name = k["knob"]
        base = name[:-1] if len(name) > 1 and name[-1] in "rgba" else None
        if base in groups:
            if base in used:
                continue
            used.add(base)
            comps = groups[base]
            value = [comps[c] for c in ("r", "g", "b", "a") if c in comps]
            grouped.append({"knob": base, "kwarg": base.lower(), "value": value})
        else:
            grouped.append(k)
    return grouped


def knob_values(src, at="project1", spec=None):
    """From a tuned .toe (or .toe.dir, or an already-ingested spec), recover
    the knobs the USER MOVED. Returns {COMP path: [{"knob", "kwarg",
    "value"}, ...]}. (.parm keeps non-defaults only = untouched knobs never
    appear. RGB components are bundled into one value=[r, g, b] entry.)"""
    if spec is None:
        spec, _ = _ingest(src, at)
    out = {}
    for path, node in _walk(spec.get("add", [])):
        knobs = []
        for name, v in (node.get("params") or {}).items():
            if not (isinstance(v, dict) and v.get("mode", 0) & _CUSTOM):
                continue
            if not name[:1].isupper():
                continue                       # internal customs like ext0object
            knobs.append({"knob": name, "kwarg": _kwarg_for(name),
                          "value": _parse_value(v.get("raw", ""))})
        if knobs:
            out[path] = _group_rgb(knobs)
    return out


def spec_diff(spec_a, spec_b):
    """Semantic diff of two specs (generated vs ingested-tuned).
    [{"node", "kind": added|removed|param, "param"?, "a"?, "b"?}, ...]
    Catches direct tweaks beyond the sliders (param rewrites, added nodes)."""
    a = {p: n for p, n in _walk(spec_a.get("add", []))}
    b = {p: n for p, n in _walk(spec_b.get("add", []))}
    diffs = []
    for p in sorted(set(a) - set(b)):
        diffs.append({"node": p, "kind": "removed"})
    for p in sorted(set(b) - set(a)):
        diffs.append({"node": p, "kind": "added", "type": b[p].get("type")})
    for p in sorted(set(a) & set(b)):
        pa, pb = a[p].get("params") or {}, b[p].get("params") or {}
        for k in sorted(set(pa) | set(pb)):
            if pa.get(k) != pb.get(k):
                diffs.append({"node": p, "kind": "param", "param": k,
                              "a": pa.get(k), "b": pb.get(k)})
    return diffs


def format_knobs(values):
    if not values:
        return "knobs: nothing moved (all defaults)"
    lines = ["knobs: %d module(s) tuned" % len(values)]
    for path, ks in values.items():
        lines.append("  %s" % path)
        for k in ks:
            lines.append("    %-12s = %-10s (kwarg: %s)"
                         % (k["knob"], json.dumps(k["value"], ensure_ascii=False),
                            k["kwarg"]))
    return "\n".join(lines)
