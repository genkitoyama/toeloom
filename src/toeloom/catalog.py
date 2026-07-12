"""Op-type + parameter catalog, harvested from a real TouchDesigner build.

``data/paramcat.json.gz`` (written by ``toeloom harvest``) is the single
source of truth for: `.n` type tokens, param names/styles/defaults, menu
tokens, UI slider ranges, the create-name -> `.n` token map, and the TD
build it all came from. Everything here works WITHOUT launching TD.

Type tokens and param names are build-dependent. The catalog self-describes
its build so callers can refuse to weave against a different TD
(``build_mismatch``) — drifting silently is how nodes vanish on load.

    from toeloom import catalog
    catalog.resolve_type("moviefileinTOP")   # -> "TOP:moviefilein"
    catalog.names("TOP:level")               # {"brightness1", ...}
    catalog.validate("TOP:comp", {"operand": "max"})   # -> issue dicts
"""
import difflib
import gzip
import json
import re
from pathlib import Path

CAT_PATH = Path(__file__).resolve().parent / "data" / "paramcat.json.gz"
_DIGITS = re.compile(r"\d+")

# operator families TD uses as the `FAMILY:` prefix in `.n` headers
FAMILIES = ("TOP", "CHOP", "SOP", "MAT", "COMP", "DAT", "POP")

# node tile size [W, H] when a spec gives only [X, Y]
FAMILY_DEFAULT_WH = {
    "TOP": [130, 72], "CHOP": [130, 72], "SOP": [130, 72], "POP": [130, 72],
    "MAT": [130, 72], "DAT": [130, 72], "COMP": [120, 120],
}

# DATs whose body lives in a `.text` sidecar (Python / GLSL / table text etc.)
TEXT_DAT_TYPES = {"DAT:text", "DAT:execute", "DAT:chopexec", "DAT:datexec", "DAT:opexec",
                  "DAT:panelexec", "DAT:parexec", "DAT:script", "DAT:eval", "DAT:examine"}


class CatalogMissing(RuntimeError):
    """Raised when an operation that needs the catalog runs without one."""


_cache = None


def load(path=None):
    """Return the catalog dict ({} if not harvested). Cached after first read."""
    global _cache
    if path is None and _cache is not None:
        return _cache
    p = Path(path) if path else CAT_PATH
    if not p.exists():
        data = {}
    else:
        with gzip.open(p, "rt", encoding="utf-8") as fh:
            data = json.load(fh)
    if path is None:
        _cache = data
    return data


def available():
    return bool(load().get("ops"))


def require():
    """Fail-closed guard: raise with an actionable message if no catalog."""
    if not available():
        raise CatalogMissing(
            "no parameter catalog at %s — type/param validation is impossible. "
            "Run `toeloom harvest` once against your TD install (or pass --force "
            "to skip validation, at your own risk)." % CAT_PATH)


def catalog_build(catalog=None):
    """TD build the catalog was harvested from (e.g. '2025.32460'), or None."""
    cat = catalog if catalog is not None else load()
    return cat.get("build")


def build_mismatch(app_build, catalog=None):
    """Warning string when the installed TD and the catalog disagree (else None).
    `.n` tokens and param names are build-dependent; weaving across a mismatch
    is how you get 'built fine, nodes silently gone on load'."""
    cb = catalog_build(catalog)
    if not app_build or not cb or app_build == cb:
        return None
    return ("catalog: installed TD is build %s but the catalog came from build %s. "
            "Re-harvest with `toeloom harvest` (type/param validation is stale)."
            % (app_build, cb))


def family_of(td_type):
    return td_type.split(":", 1)[0]


def valid_family(td_type):
    return family_of(td_type) in FAMILIES


def default_wh(td_type):
    return FAMILY_DEFAULT_WH.get(family_of(td_type), [130, 72])


def known(td_type, catalog=None):
    cat = catalog if catalog is not None else load()
    return td_type in (cat.get("ops") or {})


def to_n_token(create_name, catalog=None):
    """Map a Python create() name (e.g. 'geometryCOMP') to its `.n` token.
    Harvested map first; names with no divergence fall back to the mechanical
    '<type><FAMILY>' -> 'FAMILY:type' rule. None if it can't be mapped."""
    cat = catalog if catalog is not None else load()
    tok = (cat.get("create_to_n") or {}).get(create_name)
    if tok:
        return tok
    for fam in FAMILIES:
        if create_name.endswith(fam):
            return fam + ":" + create_name[: -len(fam)]
    return None


def resolve_type(type_str, catalog=None):
    """Normalize a spec `type` to a `.n` token. Accepts both vocabularies:
    'TOP:moviefilein' (already a token) and 'moviefileinTOP' (create name).
    Returns the token, or None when it can't be resolved."""
    if ":" in type_str:
        return type_str
    return to_n_token(type_str, catalog)


def pars(td_type, catalog=None):
    """[[name, style, default, menuNames|None, label, [normMin,normMax]|None], ...]
    for a type ([] if unknown)."""
    cat = catalog if catalog is not None else load()
    return cat.get("ops", {}).get(td_type, [])


def names(td_type, catalog=None):
    return {p[0] for p in pars(td_type, catalog)}


def menu_tokens(td_type, par_name, catalog=None):
    for p in pars(td_type, catalog):
        if p[0] == par_name:
            return p[3]
    return None


def norm_range(td_type, par_name, catalog=None):
    """UI slider range [normMin, normMax] — a unit hint (hueoffset ±360 means
    degrees). None if unknown."""
    for p in pars(td_type, catalog):
        if p[0] == par_name:
            return p[5] if len(p) > 5 else None
    return None


def _styles(td_type, catalog=None):
    return {p[0]: p[1] for p in pars(td_type, catalog)}


def _seq_normalize(name):
    """Sequence params normalize to their first block (const3value -> const0value)."""
    return _DIGITS.sub("0", name, count=1) if _DIGITS.search(name) else name


def validate(td_type, params, catalog=None):
    """Validate a spec node's params dict against the catalog. Returns issue
    dicts ([] == clean). Unknown types claim nothing — callers that want
    fail-closed behavior must check ``known()`` / ``require()`` themselves
    (spec.lint does)."""
    cat = catalog if catalog is not None else load()
    kn = names(td_type, cat)
    if not kn:
        return []
    styles = _styles(td_type, cat)
    issues = []
    for k, v in (params or {}).items():
        name = k
        if name not in kn:
            if _seq_normalize(name) in kn:           # sequence block member -> OK
                name = _seq_normalize(name)
            else:
                hint = difflib.get_close_matches(k, kn, n=1)
                issues.append({"level": "warn", "kind": "unknown-param", "par": k,
                               "detail": "%s has no param %r%s"
                               % (td_type, k, " (did you mean %r?)" % hint[0] if hint else "")})
                continue
        # constant string Menu values are checked against tokens
        # (exprs/raw/numbers are exempt; StrMenu allows free input)
        if styles.get(name) == "Menu" and isinstance(v, str):
            menu = menu_tokens(td_type, name, cat)
            if menu and v not in menu:
                hint = difflib.get_close_matches(v, menu, n=1)
                issues.append({"level": "warn", "kind": "bad-menu-value", "par": k,
                               "detail": "%s.%s menu has no %r%s. tokens=%s"
                               % (td_type, k, v,
                                  " (did you mean %r?)" % hint[0] if hint else "",
                                  menu)})
    return issues


# ---------------------------------------------------------------- harvest

# run(OUT) snippet executed inside TD (onStart, headless): create every op
# type once, dump params/menus/ranges + create-name map + the app build.
_SNIPPET = '''
def run(OUT):
    import json
    import td
    FAMILIES = ('TOP', 'CHOP', 'SOP', 'MAT', 'COMP', 'DAT', 'POP')
    scratch = root.create(baseCOMP, 'paramcat_scratch')
    cat, failed, create_to_n = {}, [], {}
    try:
        for name in dir(td):
            if not name.endswith(FAMILIES):
                continue
            try:
                n = scratch.create(getattr(td, name), 'probe')
            except Exception:
                failed.append(name)
                continue
            try:
                key = n.family + ':' + n.type
                if name != n.type + n.family:      # create name diverges from token
                    create_to_n[name] = key
                pars = []
                for p in n.pars():
                    try:
                        d = p.default
                        if d is not None and not isinstance(d, (int, float, str, bool)):
                            d = str(d)
                        menu = None
                        try:
                            if p.isMenu:
                                menu = list(p.menuNames)
                        except Exception:
                            menu = None
                        try:
                            rng = [p.normMin, p.normMax]
                            rng = [x if isinstance(x, (int, float)) else None for x in rng]
                        except Exception:
                            rng = None
                        pars.append([p.name, p.style, d, menu, p.label, rng])
                    except Exception:
                        pass
                cat[key] = pars
            except Exception:
                failed.append(name)
            finally:
                try:
                    n.destroy()
                except Exception:
                    pass
    finally:
        scratch.destroy()
    json.dump({'build': app.build, 'version': app.version,
               'failed': failed, 'ops': cat, 'create_to_n': create_to_n}, open(OUT, 'w', encoding="utf-8"))
'''

# params whose menu items are enumerated from the machine (devices, network
# interfaces, fonts...). They differ across hosts on the SAME build, so the
# diff report labels them as benign noise.
_DYNAMIC_MENU_PARAMS = {"localaddress", "targetaddress", "device", "serialport",
                        "port", "font", "source", "monitor"}


def harvest(out_path=CAT_PATH, timeout=600):
    """Re-harvest the catalog from the installed TD (one launch). Refuses to
    run while TD is open. Returns the new catalog dict."""
    from . import td as tdmod                       # local: td imports patch imports catalog
    if tdmod.td_running():
        raise RuntimeError("TouchDesigner is running; close it first (harvest launches TD).")
    res = tdmod.run_in_td(_SNIPPET, frames=0, timeout=timeout)
    if "ops" not in res:
        raise RuntimeError("harvest failed: %s" % json.dumps(res)[:500])
    out_path = Path(out_path)
    with gzip.open(out_path, "wt", encoding="utf-8") as fh:
        json.dump(res, fh, ensure_ascii=False)
    global _cache
    _cache = None                                   # next load() sees the fresh file
    return res


def catalog_diff(old, new):
    """Impact summary of a re-harvest. Keys (all empty-if-none):
    types_added/types_removed/params_added/params_removed/menus_changed/
    menus_changed_dynamic/defaults_changed/create_to_n_changed"""
    oops, nops = old.get("ops") or {}, new.get("ops") or {}
    d = {"types_added": sorted(set(nops) - set(oops)),
         "types_removed": sorted(set(oops) - set(nops)),
         "params_added": {}, "params_removed": {},
         "menus_changed": [], "menus_changed_dynamic": [],
         "defaults_changed": [], "create_to_n_changed": {}}
    for t in sorted(set(oops) & set(nops)):
        op_ = {p[0]: p for p in oops[t]}
        np_ = {p[0]: p for p in nops[t]}
        added, removed = sorted(set(np_) - set(op_)), sorted(set(op_) - set(np_))
        if added:
            d["params_added"][t] = added
        if removed:
            d["params_removed"][t] = removed
        for name in set(op_) & set(np_):
            if (op_[name][3] or None) != (np_[name][3] or None):
                key = ("menus_changed_dynamic" if name in _DYNAMIC_MENU_PARAMS
                       else "menus_changed")
                d[key].append([t, name])
            if op_[name][2] != np_[name][2]:
                d["defaults_changed"].append([t, name, op_[name][2], np_[name][2]])
    oc, nc = old.get("create_to_n") or {}, new.get("create_to_n") or {}
    for k in sorted(set(oc) | set(nc)):
        if oc.get(k) != nc.get(k):
            d["create_to_n_changed"][k] = [oc.get(k), nc.get(k)]
    return d


def format_diff(d):
    """Human summary of catalog_diff. One line when nothing changed."""
    n = (len(d["types_added"]) + len(d["types_removed"]) + len(d["params_added"])
         + len(d["params_removed"]) + len(d["menus_changed"]) + len(d["defaults_changed"])
         + len(d["create_to_n_changed"]))
    dyn = len(d.get("menus_changed_dynamic") or [])
    if n == 0:
        note = " (%d dynamic-menu diffs = host noise)" % dyn if dyn else ""
        return "diff: no changes (types/params/menus/defaults/create_to_n identical)" + note
    lines = ["diff: CHANGES — check the impact on your specs"]
    if d["types_added"]:
        lines.append("  types added %d: %s" % (len(d["types_added"]), ", ".join(d["types_added"][:12])))
    if d["types_removed"]:
        lines.append("  types removed %d: %s" % (len(d["types_removed"]), ", ".join(d["types_removed"][:12])))
    for key, label in (("params_added", "params added"), ("params_removed", "params removed")):
        if d[key]:
            total = sum(len(v) for v in d[key].values())
            sample = next(iter(d[key].items()))
            lines.append("  %s %d types/%d params (e.g. %s %s)"
                         % (label, len(d[key]), total, sample[0], sample[1][:4]))
    if d["menus_changed"]:
        lines.append("  menus changed %d (e.g. %s)" % (len(d["menus_changed"]), d["menus_changed"][:4]))
    if d.get("menus_changed_dynamic"):
        lines.append("  dynamic menus changed %d (device/interface/font enumeration — host noise)"
                     % len(d["menus_changed_dynamic"]))
    if d["defaults_changed"]:
        lines.append("  defaults changed %d (e.g. %s)" % (len(d["defaults_changed"]), d["defaults_changed"][:3]))
    if d["create_to_n_changed"]:
        lines.append("  create_to_n changed: %s" % d["create_to_n_changed"])
    return "\n".join(lines)
