"""Spec validation — everything that can be checked WITHOUT TouchDesigner.

``lint(spec)`` returns issue dicts ({level, node, kind, ref, detail}; level in
error|warn|info) covering:

  - structure: required keys, unknown keys (typo catch), bad param value shapes,
    duplicate node paths
  - types: every `type` must resolve to a `.n` token known to the harvested
    catalog. FAIL-CLOSED: a missing catalog is itself an error — a typo'd type
    weaves fine and then silently vanishes on TD load, so "unvalidated" is
    never reported as clean.
  - references: every static cross-reference (inputs wires, comp_inputs,
    Extension objects, op() in param exprs, op-path params) must resolve
    within the spec tree. Wires crossing UP a COMP boundary are errors (TD
    silently doesn't connect them).
  - params: names + menu tokens checked against the catalog

``normalize(spec)`` rewrites create-names ('levelTOP') to `.n` tokens
('TOP:level') in place — weave runs it after lint passes.
"""
import re

from . import catalog
from .layout import OP_PATH_PARAMS

_OP_LITERAL = re.compile(r"""\bop\(\s*['"]([^'"]+)['"]\s*\)""")

# ops whose callbacks only fire on a live (GUI) network -- structure is checked
# here, edge firing needs a face-to-face check
_GUI_FIRING = {"DAT:datexec", "DAT:chopexec", "DAT:parexec", "DAT:panelexec",
               "DAT:oscin", "DAT:execute", "CHOP:timer"}

_NODE_KEYS = {"node", "type", "template", "tile", "params", "inputs", "flags",
              "code", "text", "external", "extensions", "cparm", "cparm_spec",
              "table_spec", "files", "comp_inputs", "children", "extra",
              "graft", "color",            # graft = transplant an authored subtree
              "comment", "role", "note"}   # comment -> network editor; role/note = docs
                                           # (role doubles as the comment fallback)
_EDIT_KEYS = {"node", "tile", "params", "inputs", "flags", "comment", "color",
              "role", "note"}
_SPEC_KEYS = {"add", "edits", "version", "meta"}


def walk(spec):
    """{abs_path: node_dict} for every node in the spec (children recursed).
    Children carry bare names; top-level entries carry full paths."""
    out = {}

    def _walk(node, parent_path):
        p = str(node.get("node", "")).strip("/")
        ap = (parent_path + "/" + p) if parent_path else p
        out[ap] = node
        for ch in node.get("children", []) or []:
            _walk(ch, ap)
    for n in spec.get("add", []):
        _walk(n, "")
    return out


# ---------------------------------------------------------------- structure

def _check_param_value(ap, pname, pval, add):
    if isinstance(pval, dict):
        if "expr" not in pval and "raw" not in pval:
            add("error", ap, "bad-param-value", pname,
                "dict param value needs 'expr' (+optional default/mode) or "
                "'raw' (+mode); got keys %s" % sorted(pval))
        elif "raw" in pval and "expr" in pval:
            add("error", ap, "bad-param-value", pname,
                "param value can't be both 'expr' and 'raw'")
    elif not isinstance(pval, (int, float, str, bool)):
        add("error", ap, "bad-param-value", pname,
            "param value must be a scalar or an expr/raw dict, got %s"
            % type(pval).__name__)


def check_structure(spec, add):
    for key in spec:
        if key not in _SPEC_KEYS:
            add("warn", "", "unknown-spec-key", key,
                "top-level spec keys are %s" % sorted(_SPEC_KEYS))
    seen_paths = set()

    def _node(node, parent_path, is_child):
        name = node.get("node")
        ap = ((parent_path + "/" if parent_path else "")
              + str(name or "?").strip("/"))
        if not name or not isinstance(name, str):
            add("error", ap, "missing-node", name,
                "every add entry needs a non-empty string 'node'")
            return
        if ap in seen_paths:
            add("error", ap, "duplicate-node", ap,
                "the same node path is added twice")
        seen_paths.add(ap)
        if not node.get("type") and not node.get("template"):
            add("error", ap, "missing-type", None,
                "an add entry needs 'type' (or 'template' to clone)")
        for key in node:
            if key not in _NODE_KEYS:
                hint = ""
                if key in ("parms", "parameters", "param"):
                    hint = " (did you mean 'params'?)"
                add("warn", ap, "unknown-node-key", key,
                    "unknown key on an add entry%s" % hint)
        for pname, pval in (node.get("params") or {}).items():
            _check_param_value(ap, pname, pval, add)
        for ch in node.get("children", []) or []:
            _node(ch, ap, True)

    for n in spec.get("add", []):
        _node(n, "", False)

    for e in spec.get("edits", []):
        ap = str(e.get("node", "?")).strip("/")
        if not e.get("node"):
            add("error", ap, "missing-node", None, "an edit entry needs 'node'")
        for key in e:
            if key not in _EDIT_KEYS:
                add("warn", ap, "unknown-edit-key", key, "unknown key on an edit entry")
        if not any(k in e for k in ("tile", "params", "inputs", "flags")):
            add("warn", ap, "empty-edit", None,
                "edit entry changes nothing (no tile/params/inputs/flags)")
        for pname, pval in (e.get("params") or {}).items():
            _check_param_value(ap, pname, pval, add)


# ---------------------------------------------------------------- types

def check_types(spec, add):
    """Fail-closed type validation: no catalog = error, unknown type = error."""
    nodes = [(ap, n) for ap, n in walk(spec).items() if not n.get("template")]
    if not catalog.available():
        add("error", "", "no-catalog", str(catalog.CAT_PATH),
            "no parameter catalog — type tokens CANNOT be validated. "
            "Run `toeloom harvest` (or --force to weave unvalidated).")
        return
    for ap, node in nodes:
        typ = node.get("type")
        if not typ:
            continue                              # missing-type already reported
        tok = catalog.resolve_type(str(typ))
        if tok is None or not catalog.valid_family(tok):
            add("error", ap, "unknown-type", typ,
                "can't resolve %r to a FAMILY:token type" % typ)
        elif not catalog.known(tok):
            add("error", ap, "unknown-type", typ,
                "%r is not a type token of TD build %s (create-name != token; "
                "a wrong token weaves fine and silently vanishes on load)"
                % (tok, catalog.catalog_build()))


def normalize(spec):
    """Rewrite create-names to `.n` tokens in place. Returns the spec."""
    for node in walk(spec).values():
        typ = node.get("type")
        if typ and ":" not in str(typ):
            tok = catalog.resolve_type(str(typ))
            if tok:
                node["type"] = tok
    return spec


# ---------------------------------------------------------------- references

def _resolve(ref, own_parts, allpaths):
    """Resolve a TD-relative ref owned by the op at `own_parts` (its full path).
    Returns the resolved absolute path if it exists in allpaths, '' if it
    resolves out of tree / can't, or None if the ref is dynamic (skip).

    TD relative-path rule (confirmed on the live engine): a ref is relative to
    the op's PARENT network -- bare 'x' = sibling, '../x' = up from the parent.
    A LEADING './' (or '.') instead means the op ITSELF (a COMP's own child).
    So for a Geo COMP: instanceop='inst' -> sibling, material='./look' -> own
    child."""
    if ref is None:
        return None
    ref = ref.strip()
    if not ref or any(c in ref for c in "()[]{}+ '\"") or "*" in ref:
        return None                               # expression / glob / dynamic -> skip
    if ref.startswith("/"):
        cand = ref.strip("/")
        return cand if cand in allpaths else ""
    if ref == "." or ref.startswith("./"):
        cwd = list(own_parts)                      # './x' -> the op itself (own child)
    else:
        cwd = list(own_parts[:-1])                 # bare / '..' -> the op's parent net
    for seg in ref.split("/"):
        if seg in ("", "."):
            continue
        if seg == "..":
            if cwd:
                cwd.pop()
            else:
                return ""
        else:
            cwd.append(seg)
    cand = "/".join(cwd)
    return cand if cand in allpaths else ""


def _collect_refs(allpaths):
    """Yield (node_path, kind, ref, cwd_parts) for every *static* cross-reference.
    NOTE: op() inside `code`/`text` blobs is NOT collected (runtime code, too
    dynamic) — verify covers that blind spot on the live engine."""
    for ap, node in allpaths.items():
        own = ap.split("/")
        for inlet, src in (node.get("inputs") or {}).items():
            yield (ap, "input:%s" % inlet, src, own)
        for ci in (node.get("comp_inputs") or []):
            yield (ap, "compwire:%s" % ci.get("in", "?"), ci.get("from"), own)
        for ext in (node.get("extensions") or []):
            if isinstance(ext, dict):
                for lit in _OP_LITERAL.findall(ext.get("object", "")):
                    yield (ap, "extension", lit, own)
        for pname, pval in (node.get("params") or {}).items():
            if isinstance(pval, dict) and "expr" in pval:
                for lit in _OP_LITERAL.findall(str(pval["expr"])):
                    yield (ap, "expr:%s" % pname, lit, own)
            elif isinstance(pval, str) and pname in OP_PATH_PARAMS:
                yield (ap, "param:%s" % pname, pval, own)


_DETAIL = {"input": "wire source doesn't resolve (target not in this spec tree)",
           "compwire": "comp_inputs source doesn't resolve",
           "extension": "Extension object's op() ref doesn't resolve",
           "expr": "op() ref in a param expr doesn't resolve",
           "param": "op-path param doesn't resolve"}


def check_refs(spec, add):
    allpaths = walk(spec)
    for ap, kind, ref, cwd in _collect_refs(allpaths):
        # a WIRE (input) cannot cross up a COMP boundary: TD only wires within
        # a network (or a sibling COMP's output into a plain op). `..` in an
        # input source resolves as a path but the wire silently won't form.
        if kind.startswith("input") and ".." in str(ref).split("/"):
            add("error", ap, kind, ref,
                "wire crosses UP a COMP boundary ('..') — TD only wires within "
                "a network / from a sibling COMP's out. Pull the data across "
                "with a Select TOP/CHOP or an expr instead.")
            continue
        if _resolve(ref, cwd, allpaths) == "":
            add("error", ap, kind, ref, _DETAIL.get(kind.split(":")[0],
                                                    "reference doesn't resolve"))

    for ap, node in allpaths.items():
        if node.get("type") in _GUI_FIRING and (node.get("code") or node.get("extensions") is None):
            if node.get("type") != "CHOP:timer" or (node.get("params") or {}).get("callbacks"):
                add("info", ap, "gui-firing", node.get("type"),
                    "this op only fires on a live (GUI) network — structure is "
                    "verified, edge firing needs a face-to-face check")


# ---------------------------------------------------------------- params

def check_params(spec, add):
    if not catalog.available():
        return                                    # check_types already errored
    for ap, node in walk(spec).items():
        tok = catalog.resolve_type(str(node.get("type", ""))) or ""
        for iss in catalog.validate(tok, node.get("params") or {}):
            add(iss["level"], ap, iss["kind"], iss["par"], iss["detail"])


# ---------------------------------------------------------------- entry point

def lint(spec):
    """Run every TD-free check. Returns issue dicts; no error/warn == safe to
    weave. Does not mutate the spec."""
    issues, seen = [], set()

    def add(level, node, kind, ref, detail):
        key = (level, node, kind, str(ref))
        if key in seen:                           # an expr can name the same op twice
            return
        seen.add(key)
        issues.append({"level": level, "node": node, "kind": kind,
                       "ref": ref, "detail": detail})

    check_structure(spec, add)
    check_types(spec, add)
    check_refs(spec, add)
    check_params(spec, add)
    return issues


def errors(issues):
    return [i for i in issues if i["level"] == "error"]


def format_issues(issues):
    """Human/LLM-readable one-line-per-issue summary."""
    if not issues:
        return "lint: clean"
    lines = []
    for i in issues:
        lines.append("%-5s %-30s %-18s %s  -- %s"
                     % (i["level"], i["node"] or "(spec)", i["kind"],
                        i["ref"], i["detail"]))
    counts = {}
    for i in issues:
        counts[i["level"]] = counts.get(i["level"], 0) + 1
    lines.append("lint: " + ", ".join("%d %s" % (counts[k], k)
                                      for k in ("error", "warn", "info") if k in counts))
    return "\n".join(lines)
