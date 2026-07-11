"""Auto-placement: left-to-right dataflow, no overlaps, intake column on the left.

Assigns coordinates to spec nodes that have NO ``tile``, derived from the
wiring graph. Hand-written tiles are respected (auto nodes dodge them).

Rules (matching how humans lay out TD networks):
  - dataflow left -> right; column = depth from the inputs (longest path),
    spacing DX=200
  - branches go down; row = barycenter of the predecessors' rows, DY=150
  - intake nodes (In-family / Parameter CHOP) with no predecessors go to a
    dedicated leftmost column (col=-1)
  - cycles (feedback loops) are layered by dropping back-edges — always halts

Edges counted as static references (same view as spec.lint):
  inputs (wires) / comp_inputs (sibling-COMP wires) / op('sibling') inside
  param exprs / op-path params (camera/geometry/lights/top/chop/...,
  whitespace-separated multi-refs allowed).

    from toeloom import layout
    layout.assign(spec)            # mutates + returns spec
    layout.check_overlaps(spec)    # -> ["tile overlap: a <-> b", ...]
"""
import re

from . import catalog

_OP_LITERAL = re.compile(r"""\bop\(\s*['"]([^'"]+)['"]\s*\)""")

# Params whose string value is an op path (or several, space-separated).
# SINGLE source of truth — spec.lint imports this. Includes the GLSL shader
# refs (pixeldat & co.) that an earlier duplicated copy silently lacked.
OP_PATH_PARAMS = {"callbacks", "dat", "chop", "top", "sop", "mat", "comp",
                  "ops", "op", "opviewer", "clone", "cloneof", "rootpath",
                  "compfile", "moviefilein", "select",
                  "camera", "geometry", "lights", "instanceop", "material", "lookat",
                  "pixeldat", "vertexdat", "computedat", "predat"}

DX, DY = 200, 150                       # spacing: ~150-220 across / ~110-170 down
_INTAKE = {"%s:in" % f for f in ("TOP", "CHOP", "SOP", "DAT", "MAT")} | {"CHOP:par"}


# ---------------------------------------------------------------- graph
def _sibling_ref(ref, names):
    """If ref points at a sibling in this network, return its name (first
    segment). './x' (own child), '../x', absolute paths and dynamic refs
    (exprs / globs) return None."""
    if not isinstance(ref, str):
        return None
    r = ref.strip()
    if not r or r.startswith(("/", ".")) or "*" in r:
        return None
    first = r.split("/")[0]
    return first if first in names else None


def _preds(node, names):
    """Siblings this node references (= nodes that belong to its left)."""
    out = set()
    for src in (node.get("inputs") or {}).values():
        s = _sibling_ref(str(src), names)
        if s:
            out.add(s)
    for ci in (node.get("comp_inputs") or []):
        s = _sibling_ref(str(ci.get("from", "")), names)
        if s:
            out.add(s)
    for pname, pval in (node.get("params") or {}).items():
        if isinstance(pval, dict) and "expr" in pval:
            for lit in _OP_LITERAL.findall(str(pval["expr"])):
                s = _sibling_ref(lit, names)
                if s:
                    out.add(s)
        elif isinstance(pval, str) and pname in OP_PATH_PARAMS:
            for tok in pval.split():                 # lights="key fill rim" etc.
                s = _sibling_ref(tok, names)
                if s:
                    out.add(s)
    out.discard(node.get("node"))
    return out


def _assign_cols(order, preds):
    """Column = depth from the inputs (longest path). Cycles: force-place the
    first stuck node (spec order) using only already-placed predecessors —
    this drops the back-edge (e.g. a feedback 'top' ref) and always halts."""
    col, remaining = {}, list(order)
    while remaining:
        progressed = False
        for n in list(remaining):
            if all(p in col for p in preds[n]):
                col[n] = 1 + max((col[p] for p in preds[n]), default=-1)
                remaining.remove(n)
                progressed = True
        if not progressed:
            n = remaining.pop(0)
            placed = [col[p] for p in preds[n] if p in col]
            col[n] = 1 + max(placed, default=-1)
    return col


def _assign_rows(order, preds, col):
    """Row = barycenter of the predecessors' rows; collisions in a column
    shift down (+1). Nodes with no predecessors stack in spec order."""
    bycol = {}
    for n in order:
        bycol.setdefault(col[n], []).append(n)        # keeps spec order
    row = {}
    for c in sorted(bycol):
        taken = set()
        for n in bycol[c]:
            ps = [row[p] for p in preds[n] if p in row]
            r = round(sum(ps) / len(ps)) if ps else 0
            while r in taken:
                r += 1
            row[n] = r
            taken.add(r)
    return row


# ---------------------------------------------------------------- placement
def _wh(node):
    t = node.get("tile")
    if isinstance(t, list) and len(t) >= 4:
        return t[2], t[3]
    w_h = catalog.default_wh(str(node.get("type", "")))
    return w_h[0], w_h[1]


def _rect(node, xy=None):
    x, y = xy if xy else node["tile"][:2]
    w, h = _wh(node)
    return (x, y, w, h)


def _hit(a, b, margin=10):
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    return (ax < bx + bw + margin and bx < ax + aw + margin and
            ay < by + bh + margin and by < ay + ah + margin)


def _bare(node):
    """Short sibling name (top-level entries carry full paths)."""
    return str(node.get("node", "")).strip("/").split("/")[-1]


def _layout_network(nodes):
    """Assign coordinates to the tile-less nodes of one network (sibling list)."""
    auto = [n for n in nodes if "tile" not in n]
    if not auto:
        return
    names = {_bare(n) for n in nodes}
    preds = {_bare(n): _preds(n, names) - {_bare(n)} for n in nodes}
    order = [_bare(n) for n in nodes]
    col = _assign_cols(order, preds)
    for n in nodes:                                   # pure sources of intake type -> far left
        b = _bare(n)
        if n.get("type") in _INTAKE and not preds[b] and col[b] == 0:
            col[b] = -1
    row = _assign_rows(order, preds, col)

    fixed = [_rect(n) for n in nodes if "tile" in n and isinstance(n.get("tile"), list)]
    for n in auto:
        b = _bare(n)
        x = col[b] * DX
        y = -row[b] * DY
        while any(_hit(_rect(n, (x, y)), r) for r in fixed):
            y -= DY                                   # dodge hand-written tiles downward
        n["tile"] = [x, y]
        fixed.append(_rect(n))


def _networks(spec):
    """All networks (= sibling groups) in a spec: top-level entries bundled
    per parent path, then children recursively."""
    groups = {}
    for e in spec.get("add", []):
        parent = "/".join(str(e.get("node", "")).strip("/").split("/")[:-1])
        groups.setdefault(parent, []).append(e)
    out = list(groups.values())

    def walk(node):
        kids = node.get("children") or []
        if kids:
            out.append(kids)
            for k in kids:
                walk(k)
    for e in spec.get("add", []):
        walk(e)
    return out


def assign(spec):
    """Auto-place every tile-less node in every network. Returns the spec."""
    for group in _networks(spec):
        _layout_network(group)
    return spec


def check_overlaps(spec):
    """Report overlapping node pairs (auto or hand-placed). [] == clean.
    Annotate boxes are exempt — enclosing other nodes is their purpose."""
    issues = []
    for group in _networks(spec):
        placed = [(_bare(n), _rect(n)) for n in group
                  if isinstance(n.get("tile"), list) and len(n["tile"]) >= 2
                  and n.get("type") != "COMP:annotate"]
        for i in range(len(placed)):
            for j in range(i + 1, len(placed)):
                if _hit(placed[i][1], placed[j][1], margin=0):
                    issues.append("tile overlap: %s <-> %s" % (placed[i][0], placed[j][0]))
    return issues
