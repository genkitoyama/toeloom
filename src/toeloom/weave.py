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
    json.dump(res, open(OUT, "w"), indent=1, default=str)
'''


def build_and_verify(spec, out_toe, verify=None, **kw):
    """lint -> build -> verify in one call. `verify` defaults to the generic
    node-error sweep. Returns {"build": ..., "verify": ...}."""
    rep = build_toe(spec, out_toe, **kw)
    res = verify_toe(out_toe, verify or VERIFY_SNIPPET)
    return {"build": rep, "verify": res}
