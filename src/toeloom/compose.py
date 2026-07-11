"""Compose modules into one parent COMP — the scale-up path for big networks.

Beyond ~10-20 ops, build each functional module as its own node dict (a COMP
with children; see recipes.py for verified building blocks), then nest them:

    from toeloom.compose import compose
    from toeloom.weave import build_and_verify
    spec = compose("viz", [control(), field(), scene(), fx()],
                   wires=[{"to": "scene", "in": "instIn", "from": "field/instXf"}],
                   exports=["fx/out1"])
    build_and_verify(spec, "viz.toe")

Boundary principle: a signal path's wiring stays WITHIN one module (plain
`inputs`); modules connect at THIS level through a few typed links only —
`wires` (visible sibling COMP->COMP, becomes comp_inputs) or path references
(Select TOP/CHOP, param exprs) for genuinely cross-hierarchy control values.
Don't scatter `op('../other')` across module internals: pull the value to a
local op first, then reference it locally.
"""


def _bare(node_path):
    return node_path.strip("/").split("/")[-1]


def _find_child(node, name):
    for ch in node.get("children", []) or []:
        if ch.get("node") == name:
            return ch
    return None


def compose(parent, modules, base="project1", ptype="COMP:container",
            exports=None, extra=None, wires=None, tile=None, meta=None):
    """Nest `modules` (a list of node dicts) as children of a new parent COMP
    `base/parent`. Returns a spec ({"add": [parent]}).

      exports : list of 'module/inner' sources exposed as parent outputs
                (out1, out2, ...). An external COMP source must point at the
                inner Out op ('module/out1') — the bare module name silently
                fails to wire in TD.
      wires   : VISIBLE sibling COMP->COMP wires drawn at this level. Each
                {"to": <module>, "in": <In op in that module>,
                 "from": "<module/out>", ["family": "TOP"]} becomes a
                comp_inputs entry (a `.network` compinputs block) — the only
                thing TD actually connects for COMP inputs. family is
                inferred from the In op's type when omitted.
      extra   : extra glue node dicts at the parent level.
    """
    children = []
    for m in modules:
        c = dict(m)
        c["node"] = _bare(m["node"])              # re-home as a child by last segment
        children.append(c)
    for e in (extra or []):
        c = dict(e)
        c["node"] = _bare(e["node"])
        children.append(c)
    by_name = {c["node"]: c for c in children}
    for w in (wires or []):
        tgt = by_name.get(w["to"])
        if tgt is None:
            raise ValueError("wire target %r is not a composed module" % w.get("to"))
        inop = _find_child(tgt, w["in"])
        fam = w.get("family") or (str(inop["type"]).split(":")[0] if inop else "TOP")
        ci = list(tgt.get("comp_inputs") or [])
        ci.append({"from": w["from"], "in": w["in"], "family": fam})
        tgt["comp_inputs"] = ci
    for i, src in enumerate(exports or []):
        children.append({
            "node": "out1" if i == 0 else "out%d" % (i + 1),
            "type": "TOP:out", "tile": [800, -i * 200],
            "inputs": {"0": src},
        })
    parent_node = {
        "node": "%s/%s" % (base, parent), "type": ptype,
        "tile": tile or [0, 0],
        "children": children,
    }
    spec = {"add": [parent_node]}
    if meta:
        spec["meta"] = meta
    return spec
