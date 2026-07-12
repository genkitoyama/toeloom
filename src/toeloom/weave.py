"""One-call spec -> .toe, fail-closed at every step.

    from toeloom.weave import build_toe, verify_toe
    rep = build_toe(spec, "out.toe")        # lint -> author -> expand -> patch
                                            # -> collapse -> survival gate
    res = verify_toe("out.toe", snippet)    # snippet defines run(OUT); onStart

The gates (each one exists because its absence produced a silent failure):

  1. lint      spec.lint errors block the build (bad types weave fine and
               vanish on TD load) — override with force=True
  2. build     installed TD vs catalog build mismatch is an ERROR (stale
               type tokens) — override with allow_build_mismatch=True
  3. clean     stale .toe.dir/.toc/.bkp* are wiped first (else toecollapse
               silently re-collapses the OLD build: "already exists", 0 nodes)
  4. tools     toeexpand/toecollapse output is checked (the CLIs return exit 1
               even on success; a missing TD raises with "set TD_APP")
  5. survival  after collapse the .toe is re-expanded in a temp dir and every
               added node's .n must exist — a misregistered .toc entry means
               the node did NOT survive
  6. verify    (optional, launches TD) run a snippet against the woven .toe
               and read real node errors
"""
import copy
import json
import shutil
import tempfile
from pathlib import Path

from . import catalog, layout, patch, sidecar, td
from . import spec as spec_mod


class WeaveError(RuntimeError):
    """A gate refused the build; .issues carries lint dicts when relevant."""

    def __init__(self, message, issues=None):
        super().__init__(message)
        self.issues = issues or []


def _lint_gate(spec, force):
    issues = spec_mod.lint(spec)
    errs = spec_mod.errors(issues)
    if errs and not force:
        raise WeaveError("lint found %d error(s) — not building "
                         "(force=True to override):\n%s"
                         % (len(errs), spec_mod.format_issues(errs)), issues)
    return issues


def _build_gate(allow_build_mismatch):
    mismatch = catalog.build_mismatch(td.app_build())
    if mismatch and not allow_build_mismatch:
        raise WeaveError(mismatch + " (allow_build_mismatch=True to override)")
    return [mismatch] if mismatch else []


def _survival_gate(out_toe, report):
    """Re-expand the collapsed .toe in a temp dir; every added node's .n must
    have survived. Needs only the toe* CLIs, not a TD launch."""
    expected = [node for kind, node, _ in report if kind in ("add-node", "clone-node")]
    if not expected:
        return {"expected": 0, "found": 0}
    work = Path(tempfile.mkdtemp(prefix="toeloom_survival_"))
    check = work / Path(out_toe).name
    shutil.copy(out_toe, check)
    root = td.expand(check)
    missing = [n for n in expected if not (root / (n + ".n")).exists()]
    shutil.rmtree(work, ignore_errors=True)
    if missing:
        raise WeaveError(
            "%d/%d added node(s) did NOT survive collapse (misregistered .toc "
            "entry or unresolvable type): %s"
            % (len(missing), len(expected), ", ".join(missing[:10])))
    return {"expected": len(expected), "found": len(expected)}


def _externals(spec):
    """Relative `external` code file paths declared in the spec (the DAT loads
    them relative to the .toe's folder at runtime)."""
    out = []
    for node in spec_mod.walk(spec).values():
        ext = node.get("external")
        if ext and not Path(ext).is_absolute():
            out.append(ext)
    return out


def build_toe(spec, out_toe, scaffold=None, clean=True, auto_layout=True,
              force=False, allow_build_mismatch=False, builddir=None):
    """Build `spec` into a fresh `out_toe`. Returns a report dict; raises
    WeaveError when a gate refuses. Does not mutate the caller's spec.

    All intermediates (expanded .toe.dir/.toc, toecollapse .bkp backups,
    authored cparm/table sidecars) live in `builddir` — default
    `<out dir>/build/` — so the delivered directory holds only the .toe
    (plus any `external` code files, which the .toe loads at runtime).
    Pass builddir=out_toe.parent for the legacy build-in-place behavior."""
    issues = _lint_gate(spec, force)
    warnings = ["lint: " + spec_mod.format_issues([i]).split("\n")[0]
                for i in issues if i["level"] == "warn"]
    try:
        td.require_tools(need_scaffold=scaffold is None)   # fail fast, actionably
    except RuntimeError as e:
        raise WeaveError(str(e))
    warnings += _build_gate(allow_build_mismatch or force)

    spec = spec_mod.normalize(copy.deepcopy(spec))
    if auto_layout:
        layout.assign(spec)
        warnings += ["layout: " + w for w in layout.check_overlaps(spec)]

    out_toe = Path(out_toe)
    builddir = Path(builddir) if builddir else out_toe.parent / "build"
    builddir.mkdir(parents=True, exist_ok=True)
    work_toe = builddir / out_toe.name

    authored = {"cparms": [], "tables": []}
    if sidecar.needs_td(spec):
        if td.td_running():
            raise WeaveError(
                "TouchDesigner is running; cparm/table authoring would spawn a "
                "second instance. Close it (or pre-author the sidecar and use "
                "`cparm`/`files`), then retry.")
        authored = sidecar.author_all(spec, builddir)

    if clean:
        shutil.rmtree(str(work_toe) + ".dir", ignore_errors=True)
        Path(str(work_toe) + ".toc").unlink(missing_ok=True)
        for bkp in builddir.glob(work_toe.name + ".bkp*"):
            bkp.unlink()

    shutil.copy(scaffold or td.SCAFFOLD, work_toe)
    td.expand(work_toe)
    report, patch_warnings = patch.patch_dir(str(work_toe) + ".dir", spec)
    td.collapse(work_toe)
    survival = _survival_gate(work_toe, report)

    # deliver: the .toe (and its runtime `external` code files) go to the
    # requested path; everything else stays in builddir
    if work_toe.resolve() != out_toe.resolve():
        out_toe.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(work_toe, out_toe)
        for ext in _externals(spec):
            src = builddir / ext
            if src.exists():
                dst = out_toe.parent / ext
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy(src, dst)

    return {"toe": str(out_toe), "exists": out_toe.exists(),
            "size": out_toe.stat().st_size if out_toe.exists() else 0,
            "builddir": str(builddir),
            "nodes": sum(1 for k, _, _ in report if k in ("add-node", "clone-node")),
            "survival": survival,
            "cparms_authored": authored["cparms"],
            "tables_authored": authored["tables"],
            "warnings": warnings + list(patch_warnings), "report": report}


def verify_toe(out_toe, snippet, timeout=90):
    """Load `out_toe` in headless TD and run `snippet` (defines run(OUT)) at
    onStart. Returns the JSON it wrote. Skips (with a note) when the user's TD
    is already running."""
    if td.td_running():
        return {"skipped": "TouchDesigner is running; not launching a second "
                           "instance to verify"}
    if "def run(" not in snippet:
        return {"error": "verify snippet must define run(OUT)"}
    return td.run_in_td(snippet, frames=0, toe=str(out_toe), timeout=timeout)


# A generic verify snippet: op count + every node error, recursively.
VERIFY_SNIPPET = '''
def run(OUT):
    import json
    res = {"op_count": 0, "node_errors": []}
    def walk(o):
        for c in o.children:
            res["op_count"] += 1
            if c.name == "td_run":
                continue
            try:
                e = c.errors(recurse=False)
            except Exception:
                e = ""
            if e:
                res["node_errors"].append([c.path, e])
            walk(c)
    walk(op("/project1"))
    json.dump(res, open(OUT, "w", encoding="utf-8"), indent=1, default=str)
'''


def build_and_verify(spec, out_toe, verify=None, **kw):
    """lint -> build -> verify in one call. `verify` defaults to the generic
    node-error sweep. Returns {"build": ..., "verify": ...}."""
    rep = build_toe(spec, out_toe, **kw)
    res = verify_toe(out_toe, verify or VERIFY_SNIPPET)
    return {"build": rep, "verify": res}


# ---------------------------------------------------------------- .tox

# a bare COMP:base named 'root', saved once by TD — the seed every .tox
# grows from (TD ships no .tox scaffold the way it ships NewProject.toe)
SCAFFOLD_TOX = Path(__file__).resolve().parent / "data" / "scaffold.tox"


def _retarget_tox_root(dirpath, toc_path, new_name, new_type=None):
    """Rename the scaffold's root.n/.parm sidecars to <new_name>.* and rewrite
    the .toc entries; with new_type, also rewrite the root's type line."""
    dirpath = Path(dirpath)
    for suf in (".n", ".parm"):
        src = dirpath / ("root" + suf)
        if src.exists() and new_name != "root":
            src.rename(dirpath / (new_name + suf))
    if new_type:
        npath = dirpath / (new_name + ".n")
        lines = npath.read_text(encoding="utf-8").split("\n")
        lines[0] = new_type
        npath.write_text("\n".join(lines), encoding="utf-8")
    toc = toc_path.read_text(encoding="utf-8").split("\n")
    toc = [(new_name + ln[len("root"):]) if ln in ("root.n", "root.parm")
           else ln for ln in toc]
    toc_path.write_text("\n".join(toc), encoding="utf-8")


def build_tox(spec, out_tox, clean=True, auto_layout=True, force=False,
              allow_build_mismatch=False, builddir=None):
    """Weave the spec's SINGLE top node (compose's parent COMP) into a
    standalone `.tox` component — drop it into any existing project.

    The same spec used for build_toe works verbatim: the top node's name
    ('fxbox' of 'project1/fxbox') becomes the root COMP. type / params /
    flags / cparm_spec apply to the root; children weave as usual.
    comp_inputs on the root is meaningless (a lone component has no
    siblings) and is dropped with a warning. Same gates and builddir
    isolation as build_toe. Verify with verify_tox."""
    issues = _lint_gate(spec, force)
    warnings = ["lint: " + spec_mod.format_issues([i]).split("\n")[0]
                for i in issues if i["level"] == "warn"]

    # structural gates first (they need no TD install)
    spec = spec_mod.normalize(copy.deepcopy(spec))
    tops = spec.get("add", [])
    if len(tops) != 1:
        raise WeaveError("build_tox: the spec must have exactly ONE top node "
                         "(the root COMP — compose's parent); got %d" % len(tops))
    top = tops[0]
    if not str(top.get("type", "COMP:base")).startswith("COMP:"):
        raise WeaveError("build_tox: the root must be a COMP:* (got %r)"
                         % top.get("type"))
    name = top["node"].strip("/").split("/")[-1]

    try:
        td.require_tools(need_scaffold=False)
    except RuntimeError as e:
        raise WeaveError(str(e))
    if not SCAFFOLD_TOX.exists():
        raise WeaveError("bundled component scaffold missing: %s" % SCAFFOLD_TOX)
    warnings += _build_gate(allow_build_mismatch or force)

    if auto_layout:
        layout.assign(spec)
        warnings += ["layout: " + w for w in layout.check_overlaps(spec)]

    out_tox = Path(out_tox)
    builddir = Path(builddir) if builddir else out_tox.parent / "build"
    builddir.mkdir(parents=True, exist_ok=True)
    work_tox = builddir / out_tox.name

    authored = {"cparms": [], "tables": []}
    if sidecar.needs_td(spec):
        if td.td_running():
            raise WeaveError(
                "TouchDesigner is running; cparm/table authoring would spawn a "
                "second instance. Close it (or pre-author the sidecar and use "
                "`cparm`/`files`), then retry.")
        authored = sidecar.author_all(spec, builddir)

    if clean:
        shutil.rmtree(str(work_tox) + ".dir", ignore_errors=True)
        Path(str(work_tox) + ".toc").unlink(missing_ok=True)
        for bkp in builddir.glob(work_tox.name + ".bkp*"):
            bkp.unlink()

    shutil.copy(SCAFFOLD_TOX, work_tox)
    tox_dir = td.expand(work_tox)
    toc_path = Path(str(work_tox) + ".toc")
    _retarget_tox_root(tox_dir, toc_path, name, new_type=top.get("type"))

    # the root is an EXISTING node now -> params/flags go through `edits`;
    # children weave as regular adds under <name>/
    derived = {"version": 1, "add": [], "edits": []}
    root_edit = {"node": name}
    for key in ("params", "flags"):
        if top.get(key):
            root_edit[key] = top[key]
    if len(root_edit) > 1:
        derived["edits"].append(root_edit)
    if top.get("comp_inputs"):
        warnings.append("tox: comp_inputs on the root is dropped "
                        "(a standalone component has no siblings)")
    for ch in top.get("children", []) or []:
        c = copy.deepcopy(ch)
        c["node"] = name + "/" + ch["node"].strip("/")
        derived["add"].append(c)
    report, patch_warnings = patch.patch_dir(str(tox_dir), derived)
    warnings += list(patch_warnings)

    # graft the root's TD-authored .cparm (children first: the root's sidecar
    # group must close after theirs in the .toc)
    if top.get("cparm"):
        (tox_dir / (name + ".cparm")).write_bytes(Path(top["cparm"]).read_bytes())
        toc = [ln for ln in toc_path.read_text(encoding="utf-8").split("\n") if ln]
        toc.append(name + ".cparm")
        toc_path.write_text("\n".join(toc) + "\n", encoding="utf-8")

    td.collapse(work_tox)
    survival = _survival_gate(work_tox, report)

    if work_tox.resolve() != out_tox.resolve():
        out_tox.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(work_tox, out_tox)
        for ext in _externals(spec):
            src = builddir / ext
            if src.exists():
                dst = out_tox.parent / ext
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy(src, dst)

    return {"tox": str(out_tox), "exists": out_tox.exists(),
            "size": out_tox.stat().st_size if out_tox.exists() else 0,
            "builddir": str(builddir), "root": name,
            "nodes": sum(1 for k, _, _ in report if k in ("add-node", "clone-node")),
            "survival": survival,
            "cparms_authored": authored["cparms"],
            "tables_authored": authored["tables"],
            "warnings": warnings, "report": report}


def verify_tox(out_tox, snippet, timeout=90):
    """loadTox `out_tox` into headless TD's /project1, then run the snippet's
    run(OUT). The loaded COMP is /project1/<root name>. Skips (with a note)
    when the user's TD is already running."""
    if td.td_running():
        return {"skipped": "TouchDesigner is running; not launching a second "
                           "instance to verify"}
    if "def run(" not in snippet:
        return {"error": "verify snippet must define run(OUT)"}
    combined = ("_TOXPATH = %r\n" % str(Path(out_tox).resolve())) + snippet + (
        "\n\n_user_run = run\n"
        "def run(OUT):\n"
        "    op('/project1').loadTox(_TOXPATH)\n"
        "    _user_run(OUT)\n")
    return td.run_in_td(combined, frames=0, timeout=timeout)
