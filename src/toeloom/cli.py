"""toeloom CLI — one entry point for the whole loop.

    toeloom lint    spec.json                 TD-free validation (fail-closed)
    toeloom build   spec.json out.toe         lint -> weave -> survival gate
    toeloom build   spec.json out.tox         same, as a standalone component
    toeloom verify  out.toe snippet.py        run snippet in headless TD
    toeloom snap    out.toe /path/to/top ...  frames -> PNGs (+pixel stats)
    toeloom png     out.png ...               pixel stats of existing PNGs
    toeloom params  TOP:comp [operand]        param names/menus (no TD; instant)
    toeloom probe   snippet.py                run snippet on a fresh scaffold
    toeloom harvest                           re-harvest the catalog from TD
    toeloom livesync out.toe                  save the OPEN TD + harvest knobs
    toeloom ingest  my.toe -o spec.json       decompile a .toe into a spec
"""
import argparse
import gzip
import json
import sys
from pathlib import Path


def _load_spec(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        sys.exit("no such spec file: %s" % path)
    except json.JSONDecodeError as e:
        sys.exit("spec is not valid JSON: %s (%s)" % (path, e))


def cmd_lint(args):
    from . import spec as spec_mod
    issues = spec_mod.lint(_load_spec(args.spec))
    print(spec_mod.format_issues(issues))
    return 1 if spec_mod.errors(issues) else 0


def cmd_build(args):
    from . import spec as spec_mod
    from .weave import (WeaveError, build_toe, build_tox, verify_toe,
                        verify_tox)
    spec = _load_spec(args.spec)
    is_tox = args.out.endswith(".tox")   # extension switches to component output
    if is_tox and args.mcp:
        print("BLOCKED: --mcp targets a full project (.toe) — the mcp COMP is "
              "attached NEXT TO the root, which a single-root .tox cannot hold")
        return 1
    if is_tox and args.scaffold:
        print("BLOCKED: --scaffold applies to .toe builds; a .tox weaves from "
              "the bundled component scaffold")
        return 1
    if args.mcp:                # bundle touchdesigner-mcp for live tweaking
        from . import mcp as mcp_mod
        try:
            mcp_mod.attach_mcp(spec, args.mcp)
        except ValueError as e:
            print("BLOCKED: %s" % e)
            return 1
    try:
        if is_tox:
            rep = build_tox(spec, args.out,
                            auto_layout=not args.no_layout, force=args.force,
                            allow_build_mismatch=args.allow_build_mismatch,
                            builddir=args.builddir)
        else:
            rep = build_toe(spec, args.out, scaffold=args.scaffold,
                            auto_layout=not args.no_layout, force=args.force,
                            allow_build_mismatch=args.allow_build_mismatch,
                            builddir=args.builddir)
    except (WeaveError, RuntimeError) as e:
        print("BLOCKED: %s" % e)
        return 1
    if is_tox:
        print("built %s  root=%s  nodes=%d  survival=%d/%d  cparms=%s  size=%d"
              % (rep["tox"], rep["root"], rep["nodes"], rep["survival"]["found"],
                 rep["survival"]["expected"], rep["cparms_authored"], rep["size"]))
    else:
        print("built %s  nodes=%d  survival=%d/%d  cparms=%s  tables=%s  size=%d"
              % (rep["toe"], rep["nodes"], rep["survival"]["found"],
                 rep["survival"]["expected"], rep["cparms_authored"],
                 rep["tables_authored"], rep["size"]))
    for w in rep["warnings"]:
        print("  WARN:", w)
    if args.verify:
        verify_fn = verify_tox if is_tox else verify_toe
        res = verify_fn(args.out, Path(args.verify).read_text(encoding="utf-8"))
        print("verify:", json.dumps(res, indent=1, ensure_ascii=False))
        errs = res.get("node_errors")
        return 1 if (errs or "error" in res) else 0
    return 0


def cmd_verify(args):
    from .weave import VERIFY_SNIPPET, verify_toe, verify_tox
    snippet = (Path(args.snippet).read_text(encoding="utf-8") if args.snippet
               else VERIFY_SNIPPET)
    verify_fn = verify_tox if args.toe.endswith(".tox") else verify_toe
    res = verify_fn(args.toe, snippet, timeout=args.timeout)
    print(json.dumps(res, indent=1, ensure_ascii=False))
    # "raw" = the snippet crashed (traceback) or wrote non-JSON — not a pass
    bad = res.get("node_errors") or "error" in res or "raw" in res
    return 1 if bad else 0


def cmd_snap(args):
    from . import png
    from .snap import snap
    frames = [int(x) for x in args.frames.split(",")]
    res = snap(args.toe, args.tops, frames=frames if len(frames) > 1 else frames[0],
               outdir=args.outdir, realtime=args.realtime)
    print(json.dumps(res, indent=1, ensure_ascii=False))
    if "skipped" in res or "error" in res:
        return 1
    bad = False
    for top, entry in res.items():
        if not isinstance(entry, dict):
            continue
        paths = list(entry.get("pngs", {}).values()) if "pngs" in entry else (
            [entry["png"]] if "png" in entry else [])
        if "error" in entry or not paths:      # a top that saved nothing = failure
            bad = True
        for p in paths:
            try:
                print(p, json.dumps(png.stats(p)))
            except Exception as e:
                print(p, "stats failed: %s" % e)
                bad = True
    return 1 if bad else 0


def cmd_png(args):
    from . import png
    for p in args.pngs:
        print(p, json.dumps(png.stats(p)))
    return 0


def cmd_params(args):
    from . import catalog
    try:
        catalog.require()
    except catalog.CatalogMissing as e:
        sys.exit(str(e))
    td_type = catalog.resolve_type(args.type) or args.type
    plist = catalog.pars(td_type)
    if not plist:
        sys.exit("unknown type %r (build %s)" % (args.type, catalog.catalog_build()))
    if args.param:
        for p in plist:
            if p[0] == args.param or catalog._seq_normalize(args.param) == p[0]:
                print(json.dumps({"name": p[0], "style": p[1], "default": p[2],
                                  "menu": p[3], "label": p[4],
                                  "range": p[5] if len(p) > 5 else None},
                                 ensure_ascii=False, indent=1))
                return 0
        sys.exit("param %r not found on %s" % (args.param, td_type))
    for p in plist:
        menu = (" menu=%s" % p[3]) if p[3] else ""
        rng = (" range=%s" % p[5]) if len(p) > 5 and p[5] else ""
        print("%-24s %-8s default=%r%s%s  (%s)" % (p[0], p[1], p[2], menu, rng, p[4]))
    return 0


def cmd_probe(args):
    from . import td
    snippet = Path(args.snippet).read_text(encoding="utf-8")
    if "def run(" not in snippet:
        sys.exit("snippet must define run(OUT) — see the toeloom README")
    res = td.run_in_td(snippet, frames=args.frames, toe=args.toe,
                       timeout=args.timeout)
    print(json.dumps(res, indent=1, ensure_ascii=False))
    return 1 if "error" in res else 0


def cmd_harvest(args):
    from . import catalog
    out = Path(args.out) if args.out else catalog.CAT_PATH
    old = {}
    if out.exists():
        with gzip.open(out, "rt", encoding="utf-8") as fh:
            old = json.load(fh)
    res = catalog.harvest(out)
    ops = res["ops"]
    npars = sum(len(v) for v in ops.values())
    print("build %s %s: %d op types, %d params, %d create_to_n, "
          "%d create-failures -> %s"
          % (res.get("version"), res.get("build"), len(ops), npars,
             len(res.get("create_to_n", {})), len(res.get("failed", [])), out))
    if old:
        if old.get("build") != res.get("build"):
            print("build %s -> %s" % (old.get("build"), res.get("build")))
        print(catalog.format_diff(catalog.catalog_diff(old, res)))
    return 0


def _harvest_knobs(toe, at):
    """Harvest moved knobs from a saved .toe (native: toeloom.knobs)."""
    from . import knobs
    from . import mcp as mcp_mod
    try:
        values = knobs.knob_values(toe, at=at)
    except (RuntimeError, FileNotFoundError) as e:
        print("BLOCKED: %s" % e)
        return 1
    # the bundled mcp COMP's own cparms (Port etc.) are infrastructure,
    # not user knobs — keep them out of the report
    values = {p: ks for p, ks in values.items()
              if p.rsplit("/", 1)[-1] != mcp_mod.NODE_NAME}
    print(knobs.format_knobs(values))
    return 0


def cmd_ingest(args):
    from . import ingest as ingest_mod
    src = Path(args.src).expanduser()
    if not src.exists():
        sys.exit("no such file or directory: %s" % src)
    sidecars = args.sidecars
    if sidecars is None and args.out:
        sidecars = str(Path(args.out).with_suffix("")) + ".sidecars"
    if src.is_dir():
        spec, warnings = ingest_mod.ingest_dir(src, at=args.at, sidecars=sidecars)
    else:
        spec, warnings = ingest_mod.ingest_toe(src, at=args.at, sidecars=sidecars)
    text = json.dumps(spec, ensure_ascii=False, indent=2)
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")
        n_nodes = sum(1 for _ in ingest_mod.walk(spec["add"]))
        print("ingested %s -> %s  (%d nodes)" % (src.name, args.out, n_nodes))
    else:
        print(text)
    for w in warnings:
        print("WARN:", w)
    return 0


def cmd_livesync(args):
    from . import mcp as mcp_mod
    toe = Path(args.toe).expanduser()
    if not args.no_save:
        # the last line is an EXPRESSION: the tox evaluates it and hands the
        # string back in result — stdout is polluted with the tox's own
        # [DEBUG] log lines, so never parse the path out of stdout
        r = mcp_mod.exec_python(
            "project.save()\nproject.folder + '/' + project.name",
            host=args.host, port=args.port)
        if not r["success"]:
            print("BLOCKED: %s" % (r["error"] or r["stderr"] or "exec failed"))
            print("  (save manually in TD, then re-run with --no-save)")
            return 1
        saved = r["value"] if isinstance(r["value"], str) else ""
        if not saved:
            print("BLOCKED: saved, but TD did not report the project path "
                  "(unexpected touchdesigner-mcp response shape)")
            print("  (verify what TD has open, then re-run with --no-save)")
            return 1
        if Path(saved).expanduser().resolve() != toe.resolve():
            print("BLOCKED: the open TD saved a different file: %s" % saved)
            print("  (refusing to harvest %s — stale knob values)" % toe)
            return 1
        print("saved -> %s" % saved)
    if not toe.exists():
        sys.exit("no such .toe: %s" % toe)
    return _harvest_knobs(toe, args.at)


def main(argv=None):
    ap = argparse.ArgumentParser(
        prog="toeloom",
        description="Weave TouchDesigner .toe files from declarative JSON specs.")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("lint", help="validate a spec without TD (fail-closed)")
    p.add_argument("spec")
    p.set_defaults(fn=cmd_lint)

    p = sub.add_parser("build", help="spec -> .toe (lint, weave, survival gate)")
    p.add_argument("spec")
    p.add_argument("out",
                   help="out.toe — or out.tox to weave the spec's single top "
                        "COMP into a standalone component")
    p.add_argument("--verify", metavar="SNIPPET_PY",
                   help="after building, run this run(OUT) snippet in headless TD")
    p.add_argument("--scaffold", help="base .toe to expand (default: TD's NewProject)")
    p.add_argument("--force", action="store_true",
                   help="build despite lint errors / missing catalog")
    p.add_argument("--allow-build-mismatch", action="store_true",
                   help="build although installed TD != catalog build")
    p.add_argument("--no-layout", action="store_true",
                   help="skip auto-placement of tile-less nodes")
    p.add_argument("--builddir",
                   help="where intermediates live (default: <out dir>/build)")
    p.add_argument("--mcp", metavar="TOX_OR_DIR",
                   help="bundle touchdesigner-mcp's mcp_webserver_base as an "
                        "external tox for live tweaking (path to the "
                        "extracted touchdesigner-mcp-td folder; or $TD_MCP_TOX)")
    p.set_defaults(fn=cmd_build)

    p = sub.add_parser("verify", help="run a verify snippet against a .toe in headless TD")
    p.add_argument("toe", help=".toe — or .tox (loadTox into /project1 first)")
    p.add_argument("snippet", nargs="?",
                   help="run(OUT) snippet (default: generic node-error sweep)")
    p.add_argument("--timeout", type=int, default=90)
    p.set_defaults(fn=cmd_verify)

    p = sub.add_parser("snap", help="render frames in a real TD, save TOPs as PNGs")
    p.add_argument("toe")
    p.add_argument("tops", nargs="+", metavar="/project1/x/out1")
    p.add_argument("--frames", default="60", help="e.g. 60 or 30,150 (one launch)")
    p.add_argument("--outdir")
    p.add_argument("--realtime", action="store_true",
                   help="wall-clock playback (default: deterministic non-realtime)")
    p.set_defaults(fn=cmd_snap)

    p = sub.add_parser("png", help="pixel stats of PNGs (white-out / blackness checks)")
    p.add_argument("pngs", nargs="+")
    p.set_defaults(fn=cmd_png)

    p = sub.add_parser("params", help="param names/menus/defaults of a type (no TD; instant)")
    p.add_argument("type", help="e.g. TOP:comp or compositeTOP")
    p.add_argument("param", nargs="?", help="one param for full detail (menu tokens, range)")
    p.set_defaults(fn=cmd_params)

    p = sub.add_parser("probe", help="run a run(OUT) snippet in headless TD")
    p.add_argument("snippet")
    p.add_argument("--toe", help="probe against this .toe instead of a fresh scaffold")
    p.add_argument("--frames", type=int, default=0)
    p.add_argument("--timeout", type=int, default=90)
    p.set_defaults(fn=cmd_probe)

    p = sub.add_parser("harvest", help="re-harvest the type/param catalog from installed TD")
    p.add_argument("--out", help="write to this .json.gz (default: the packaged catalog)")
    p.set_defaults(fn=cmd_harvest)

    p = sub.add_parser("livesync",
                       help="save the OPEN TD via touchdesigner-mcp, then "
                            "harvest moved knobs (the one TD-open command)")
    p.add_argument("toe", help="the .toe being tuned (must be what TD has open)")
    p.add_argument("--at", default="project1")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=9981)
    p.add_argument("--no-save", action="store_true",
                   help="skip project.save() (already saved manually in TD)")
    p.set_defaults(fn=cmd_livesync)

    p = sub.add_parser("ingest",
                       help="decompile an existing .toe (or .toe.dir) into a "
                            "spec (byte-faithful round-trip by default)")
    p.add_argument("src", help="a .toe, or a toeexpand'ed .toe.dir")
    p.add_argument("-o", "--out", help="write the spec here (default: stdout)")
    p.add_argument("--at", default="project1",
                   help="network whose children to ingest (default: project1)")
    p.add_argument("--sidecars", metavar="DIR",
                   help="dump undecodable binary sidecars here (default: "
                        "<out>.sidecars when -o is given, else reference "
                        "them in place)")
    p.set_defaults(fn=cmd_ingest)

    args = ap.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
