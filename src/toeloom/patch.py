"""Offline `.toe.dir` editor — the format backend of toeloom.

Everything that knows about TD's undocumented expanded-text format lives in
this module and nowhere else:

    my.toe --toeexpand--> my.toe.dir/ (+my.toe.toc) --patch_dir(spec)--> edited
                                                --toecollapse--> my.toe

All encoding rules below were probed against real TD tools and round-trip
byte-identically (the tests pin them). TD is needed only for expand/collapse.

Spec shape (add = create nodes, edits = rewrite existing):

    {
      "add": [
        {"node": "project1/src1", "type": "TOP:moviefilein", "tile": [50, 240],
         "params": {"file": "clip.mov"}},
        {"node": "project1/lev1", "type": "levelTOP",        # create names OK too
         "params": {"brightness1": 1.5,
                    "gamma1": {"expr": "absTime.seconds*0.2", "default": 0}},
         "inputs": {"0": "src1"}},
        {"node": "project1/cam1", "template": "project1/refcam",  # clone a real node
         "params": {"fov": 35}},
        {"node": "project1/Mgr", "type": "COMP:base",        # COMP + Python Extension
         "extensions": [{"object": "op('./MgrExt').module.MgrExt(me)", "promote": true}],
         "children": [{"node": "MgrExt", "type": "DAT:text",
                       "code": "class MgrExt: ..."}]}
      ],
      "edits": [
        {"node": "project1/lev1", "tile": [120, -40], "params": {"brightness1": 2.0}}
      ]
    }

Param values: constant `1.5` / expression `{"expr": "...", "default": 0}` /
verbatim `{"mode": M, "raw": "..."}`. Other node fields: `inputs` (wires),
`flags`, `code`/`text` (DAT body), `external` (externalize code to a .py),
`cparm` (graft a TD-authored .cparm), `comp_inputs` (sibling-COMP wiring),
`files` (extra sidecars), `extra` (raw .n lines), `children` (nested COMP).
"""
import re
import struct
from pathlib import Path

from . import catalog

BOM = "﻿"
DEFAULT_FLAGS = "=  viewer 1 parlanguage 0"     # minimal flags seen on real leaf ops
FALLBACK_WH = [130, 72]


def _write_text(path, text):
    """Sidecar files must stay LF even on Windows — text-mode default newline
    translation would emit CRLF and upset toecollapse round-trips (and byte
    exactness). Not Path.write_text(newline=...) — that needs py3.10."""
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)


def _strip(s):
    return s.lstrip(BOM).strip()


def _is_num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _num(v):
    f = float(v)
    return str(int(f)) if f.is_integer() else repr(f)


def _enc_const(value):
    """Encode a constant into a `.parm` rest token (quote strings with spaces).

    Non-ASCII strings are quoted with a UTF-8 BOM prefix (probed: TD writes
    `Bodytext ... \\xef\\xbb\\xbf"日本語"`) — same convention as `.n` comment
    lines; without the BOM TD decodes the bytes as a legacy charset."""
    if _is_num(value):
        return _num(value)
    s = str(value)
    if any(ord(ch) > 127 for ch in s):
        return BOM + '"%s"' % s
    return '"%s"' % s if (s == "" or re.search(r"\s", s)) else s


def _encode_param(name, value, existing_mode=None):
    """Build one `.parm` line."""
    if isinstance(value, dict) and "raw" in value:
        # verbatim param: keep TD's exact `<mode> <rest>` to reproduce any param
        # faithfully (incl. high-bit modes / externaltox).
        return "%s %s %s" % (name, value.get("mode", 0), value["raw"])
    if isinstance(value, dict) and "expr" in value:
        # TD writes live expressions as mode 17 with form `<mode> <value> <expr>`
        # (probed). Bare mode 1 round-trips as text but does NOT activate on load.
        # An expr containing whitespace MUST be double-quoted -- TD writes
        # `tx 17 0 "absTime.seconds * 2"` (probed); unquoted, TD splits on the space
        # and warns "unrecognized parameter" + silently truncates the expr.
        mode = value.get("mode")
        if mode is None:
            mode = existing_mode if (existing_mode and existing_mode & 1) else 17
        expr = value["expr"]
        if any(c.isspace() for c in expr):
            expr = '"%s"' % expr.replace("\\", "\\\\").replace('"', '\\"')
        return "%s %d %s %s" % (name, mode, _enc_const(value.get("default", 0)), expr)
    if existing_mode and (existing_mode & 1):
        mode = 0                       # converting an expression param back to constant
    elif existing_mode is not None:
        mode = existing_mode           # keep the param's own constant mode (0, 16, ...)
    else:
        mode = 0
    return "%s %d %s" % (name, mode, _enc_const(value))


def _inputs_block(mapping):
    """`inputs { <index> <source> ... }` lines, tab-indented like real files."""
    entries = ["\t%s %s" % (k, mapping[k]) for k in sorted(mapping, key=lambda k: int(k))]
    return ["inputs", "{"] + entries + ["}"]


def _comment_line(text):
    """The `.n` comment line (probed: TD writes `comment "..."` right after
    the FAMILY:type header). Shown under the node in the network editor.
    Single-line: newlines collapse to spaces.

    Non-ASCII text needs a UTF-8 BOM between `comment ` and the opening
    quote (probed byte-for-byte: TD writes `comment \\xef\\xbb\\xbf"日本語"`)
    — without it TD decodes the UTF-8 bytes as a legacy single-byte charset
    and the comment shows as mojibake. ASCII comments carry no BOM."""
    s = " ".join(str(text).split("\n"))
    s = s.replace("\\", "\\\\").replace('"', '\\"')
    mark = BOM if any(ord(ch) > 127 for ch in s) else ""
    return 'comment %s"%s"' % (mark, s)


def _node_comment(add):
    """Explicit `comment` only. (`role` stays a spec-side annotation — an
    earlier auto-fallback wrote it under every node and just cluttered the
    network next to Annotate boxes.)"""
    return add.get("comment")


def _apply_comment(lines, text):
    line = _comment_line(text)
    for i, ln in enumerate(lines):
        if _strip(ln).startswith("comment "):
            lines[i] = line
            return
    lines.insert(1, line)                     # right after the FAMILY:type header


# ---- in-memory editors (shared by add-clone and edits) -------------------

def _apply_tile(lines, x, y):
    for i, ln in enumerate(lines):
        if _strip(ln).startswith("tile "):
            indent = ln[: len(ln) - len(ln.lstrip())]
            tail = _strip(ln).split()[3:]               # preserve W H if present
            lines[i] = indent + " ".join(["tile", _num(x), _num(y), *tail])
            return
    lines.insert(1, "tile %s %s %s" % (_num(x), _num(y), " ".join(map(str, FALLBACK_WH))))


def _apply_inputs(lines, mapping):
    block = _inputs_block(mapping)
    start = next((i for i, ln in enumerate(lines) if _strip(ln) == "inputs"), None)
    if start is None:
        lines[1:1] = block                              # after the FAMILY:type header
    else:
        end = next((j for j in range(start + 1, len(lines)) if _strip(lines[j]) == "}"), start + 1)
        lines[start:end + 1] = block


# operator flags = the `.n` `flags = ...` line. Each set flag is a token (probed):
# render/display/bypass/lock/pickable -> "<name> on", viewer -> "viewer 1",
# cook:false -> "cook off". Editor-only state (current/picked) is intentionally omitted.
_FLAG_TOKENS = [("viewer", "viewer 1"), ("bypass", "bypass on"), ("lock", "lock on"),
                ("render", "render on"), ("display", "display on"), ("pickable", "pickable on")]


def _flags_line(flags):
    """Build the text after `flags ` from a dict; pass a raw string through unchanged."""
    if isinstance(flags, str):
        return flags
    toks = [tok for key, tok in _FLAG_TOKENS if flags.get(key)]
    if flags.get("cook") is False:           # cook flag defaults on; emit only when off
        toks.append("cook off")
    return "=  " + " ".join(toks + ["parlanguage 0"])


def _apply_flags(lines, flags):
    line = "flags " + _flags_line(flags)
    for i, ln in enumerate(lines):
        if _strip(ln).startswith("flags "):
            lines[i] = line
            return
    lines.insert(2, line)                     # after FAMILY:type header + tile


def _apply_params(lines, params):
    """Edit/add params in a `.parm` line list (with ? delimiters). Mutates lines."""
    name_to_i = {}
    for i, ln in enumerate(lines):
        s = _strip(ln)
        if not s or s == "?":
            continue
        m = re.match(r"^(\S+)\s+(\d+)\b", s)
        if m:
            name_to_i.setdefault(m.group(1), i)
    close = max((i for i, ln in enumerate(lines) if _strip(ln) == "?"), default=None)
    for name, value in params.items():
        if name in name_to_i:
            i = name_to_i[name]
            mode = int(re.match(r"^(\S+)\s+(\d+)", _strip(lines[i])).group(2))
            lines[i] = _encode_param(name, value, existing_mode=mode)
        elif close is not None and close > 0:
            lines.insert(close, _encode_param(name, value))
            close += 1
        else:
            lines.append(_encode_param(name, value))


def _synth_parm(params):
    return "\n".join(["?"] + [_encode_param(k, v) for k, v in params.items()] + ["?"]) + "\n"


# A Python Extension class is wired to a COMP via stock params: `ext0object` holds
# the constructor expr `op('./XExt').module.XExt(me)`, `ext0promote on` exposes its
# methods so other ops can call `op('COMP').Method()`. TD stores both at the
# custom/high mode 67108864 (= 0x4000000, probed from real .toe) and auto-initializes
# them on load. The `extensions` spec field is sugar for these param lines.
_EXT_MODE = 67108864


def _extension_params(exts):
    """Expand `extensions` (list of {object, promote?, name?} or a bare object str)
    into the ext<i>object / ext<i>promote / ext<i>name `.parm` entries TD expects."""
    params = {}
    for i, ext in enumerate(exts):
        if not isinstance(ext, dict):
            ext = {"object": ext}
        params["ext%dobject" % i] = {"mode": _EXT_MODE, "raw": ext["object"]}
        params["ext%dpromote" % i] = {"mode": _EXT_MODE,
                                      "raw": "on" if ext.get("promote", True) else "off"}
        if ext.get("name"):
            params["ext%dname" % i] = {"mode": _EXT_MODE, "raw": ext["name"]}
    return params


# A DAT's body lives in a binary `.text` sidecar: a fixed 27-byte header
# ("2\n*" + five BE-uint32 [1,1,1,1,2]) + BE-uint32 body length + body bytes.
_TEXT_PREFIX = b"2\n*" + struct.pack(">5I", 1, 1, 1, 1, 2)


def _dat_text_blob(code):
    """Frame DAT text (e.g. Python source) the way TD's `.text` sidecar stores it."""
    body = code.encode("utf-8")
    if not body.endswith(b"\n"):
        body += b"\n"
    return _TEXT_PREFIX + struct.pack(">I", len(body)) + body


def _compinputs_network(entries):
    """Build a COMP's `.network` `compinputs` block (external input wiring). Each
    entry: {"from": "<sibling/out>", "in": "<In op name>", "family": "TOP"|"CHOP"|...}.
    Index is the entry's position unless an explicit "index" is given. Format
    (tab-separated, reverse-engineered from a TD save):
        1\\ncompinputs\\n{\\n<idx>\\t<from>\\n\\t<inop>\\n\\t<family>\\n...}\\nend\\n
    """
    lines = ["1", "compinputs", "{"]
    for i, e in enumerate(entries):
        lines.append("%d\t%s" % (e.get("index", i), e["from"]))
        lines.append("\t%s" % e["in"])
        lines.append("\t%s" % e.get("family", "TOP"))
    lines.append("}")
    lines.append("end")
    return "\n".join(lines) + "\n"


# ---- .toc ----------------------------------------------------------------

def _toc_path(root):
    name = root.name
    return root.with_name(name[:-4] + ".toc") if name.endswith(".dir") else None


def _register_toc(toc, parent, adds, warnings):
    # Insertion position matters: a misplaced entry makes the node silently
    # vanish on load. Children go right after their parent's anchor group;
    # top-level entries go before perform.n/.application.
    if parent:
        anchors = (parent + ".n", parent + ".parm", parent + ".panel")
        last = max((i for i, ln in enumerate(toc)
                    if _strip(ln) in anchors or _strip(ln).startswith(parent + "/")),
                   default=None)
        if last is None:
            warnings.append("toc: parent %r not found; appending (verify)" % parent)
            last = len(toc) - 1
        at = last + 1
    else:
        cand = [i for i, ln in enumerate(toc) if _strip(ln) in ("perform.n", ".application")]
        at = min(cand) if cand else len(toc)
    for j, a in enumerate(adds):
        toc.insert(at + j, a)


# ---- graft: transplant a TD-authored subtree ------------------------------

def _graft_dir(src):
    """Resolve a graft source. '@annotate' -> the packaged Annotate template
    (a network comment box is a full panel COMP with ~70 internal files —
    unsynthesizable; TD authored it once, we transplant + edit params)."""
    if str(src).startswith("@"):
        return Path(__file__).resolve().parent / "data" / str(src)[1:]
    return Path(src)


def _apply_color(lines, rgb):
    """Set the `.n` node color line (network editor tint)."""
    line = "color %s %s %s " % tuple(_num(c) for c in rgb)
    for i, ln in enumerate(lines):
        if _strip(ln).startswith("color "):
            lines[i] = line
            return
    lines.insert(len(lines) - 1 if _strip(lines[-1]) == "end" else len(lines), line)


def _graft_node(root, toc, add, report, warnings, dry):
    """Transplant a pre-authored expanded subtree (template dir with
    `<base>.n/.parm/...` + `<base>/` children + `_entries.txt` in original
    .toc order) under add['node'], then edit the ROOT's tile/params/comment
    like any other node. Internals are copied byte-verbatim."""
    node = add["node"].strip("/")
    parent = node.rsplit("/", 1)[0] if "/" in node else ""
    gdir = _graft_dir(add["graft"])
    entries_file = gdir / "_entries.txt"
    if not gdir.is_dir() or not entries_file.exists():
        warnings.append("graft: %r is not a template dir (needs _entries.txt)" % str(gdir))
        return
    base = next(p.stem for p in sorted(gdir.glob("*.n")))

    n_lines = (gdir / (base + ".n")).read_text(encoding="utf-8").rstrip("\n").split("\n")
    tile = add.get("tile")
    if tile:
        _apply_tile(n_lines, tile[0], tile[1])
        if len(tile) >= 4:                      # box size = node W/H on canvas
            for i, ln in enumerate(n_lines):
                if _strip(ln).startswith("tile "):
                    n_lines[i] = "tile " + " ".join(_num(t) for t in tile[:4])
    if "flags" in add:
        _apply_flags(n_lines, add["flags"])
    if add.get("color"):
        _apply_color(n_lines, add["color"])
    if _node_comment(add) is not None:
        _apply_comment(n_lines, _node_comment(add))

    p_lines = (gdir / (base + ".parm")).read_text(encoding="utf-8").rstrip("\n").split("\n")
    if add.get("params"):
        _apply_params(p_lines, add["params"])

    entries = [ln.strip() for ln in entries_file.read_text(encoding="utf-8").split("\n")
               if ln.strip()]
    remapped = [node + e[len(base):] for e in entries]
    if not dry:
        (root / node).parent.mkdir(parents=True, exist_ok=True)
        for orig, new in zip(entries, remapped):
            src, dst = gdir / orig, root / new
            dst.parent.mkdir(parents=True, exist_ok=True)
            if orig == base + ".n":
                _write_text(dst, "\n".join(n_lines) + "\n")
            elif orig == base + ".parm":
                _write_text(dst, "\n".join(p_lines) + "\n")
            else:
                dst.write_bytes(src.read_bytes())
        _register_toc(toc, parent, remapped, warnings)
    report.append(("graft-node", node, str(add["graft"])))


# ---- add node ------------------------------------------------------------

def add_node(root, toc, add, report, warnings, dry):
    node = add["node"].strip("/")
    parent = node.rsplit("/", 1)[0] if "/" in node else ""
    if (root / (node + ".n")).exists():
        warnings.append("add: %s already exists -- use 'edits', not 'add'" % node)
        return

    if add.get("graft"):
        _graft_node(root, toc, add, report, warnings, dry)
        return

    # `extensions`: attach Python Extension class(es) to this COMP. Sugar that
    # injects the ext<i>object/promote params; the class body itself is a child
    # Text DAT (give it as a `children` entry with `code`).
    if add.get("extensions"):
        add = dict(add)
        add["params"] = dict(add.get("params") or {})
        for k, v in _extension_params(add["extensions"]).items():
            add["params"].setdefault(k, v)

    # externalize a DAT's `code` to a .py file that the DAT loads on start, rather
    # than only embedding it in the .text sidecar. `external` is the file path,
    # relative to the .toe's folder (or absolute). The .text is still written as a
    # cached copy.
    if add.get("external") is not None:
        ext = add["external"]
        if not dry:
            extpath = root.parent / ext
            extpath.parent.mkdir(parents=True, exist_ok=True)
            _write_text(extpath, add.get("code", add.get("text")) or "")
        add = dict(add)
        add["params"] = dict(add.get("params") or {})
        add["params"].setdefault("file", ext)
        add["params"].setdefault("syncfile", 1)
        add["params"].setdefault("loadonstart", 1)
        report.append(("ext-file", node, ext))

    if add.get("template"):                              # clone a real node (authoritative)
        tmpl = add["template"].strip("/")
        tn = root / (tmpl + ".n")
        if not tn.exists():
            warnings.append("add: template %r (.n) not found" % add["template"])
            return
        n_lines = tn.read_text(encoding="utf-8").rstrip("\n").split("\n")
        if "tile" in add:
            _apply_tile(n_lines, add["tile"][0], add["tile"][1])
        if add.get("inputs"):
            _apply_inputs(n_lines, add["inputs"])
        if "flags" in add:
            _apply_flags(n_lines, add["flags"])
        if add.get("color"):
            _apply_color(n_lines, add["color"])
        if _node_comment(add) is not None:
            _apply_comment(n_lines, _node_comment(add))
        n_text = "\n".join(n_lines) + "\n"
        tp = root / (tmpl + ".parm")
        if tp.exists():
            p_lines = tp.read_text(encoding="utf-8").rstrip("\n").split("\n")
            if add.get("params"):
                _apply_params(p_lines, add["params"])
            parm_text = "\n".join(p_lines) + "\n"
        else:
            parm_text = _synth_parm(add["params"]) if add.get("params") else None
        code = add.get("code", add.get("text"))
        if code is not None:
            text_blob = _dat_text_blob(code)                # override the cloned body
        else:
            tt = root / (tmpl + ".text")
            text_blob = tt.read_bytes() if tt.exists() else None   # carry the template's body
        kind, label = "clone-node", "from %s" % add["template"]
    else:                                                # synthesize from grammar
        typ = catalog.resolve_type(str(add["type"])) or str(add["type"])
        if not catalog.valid_family(typ):
            warnings.append("add: %r has an unknown family prefix (typo? expected one of %s)"
                            % (typ, "/".join(sorted(catalog.FAMILIES))))
        elif catalog.available() and not catalog.known(typ):
            # the Python create-name (audiospectrumCHOP) is NOT the .n token
            # (CHOP:audiospect). An unknown token writes a node TD can't resolve --
            # it silently vanishes on load. Warn now instead of failing at verify.
            warnings.append("add: %r is not a known .n type token for this build "
                            "(create-name != .n token). Node may not load." % typ)
        tile = list(add.get("tile", [0, 0]))
        if len(tile) == 2:
            tile += catalog.default_wh(typ)
        n_lines = [typ]
        if _node_comment(add) is not None:
            n_lines.append(_comment_line(_node_comment(add)))
        n_lines += ["tile " + " ".join(_num(t) for t in tile),
                    "flags " + (_flags_line(add["flags"]) if "flags" in add else DEFAULT_FLAGS)]
        if add.get("color"):
            n_lines.append("color %s %s %s " % tuple(_num(c) for c in add["color"]))
        n_lines += add.get("extra", [])          # color / comment / view etc. (raw extra lines)
        if add.get("inputs"):
            n_lines += _inputs_block(add["inputs"])
        n_lines.append("end")
        n_text = "\n".join(n_lines) + "\n"
        parm_text = _synth_parm(add["params"]) if add.get("params") else None
        code = add.get("code", add.get("text"))
        text_blob = _dat_text_blob(code) if code is not None else None
        kind, label = "add-node", typ

    # graft custom parameters from a pre-authored .cparm file. It MUST be
    # authored by TD (sidecar.py) -- a hand-written .cparm crashes TD on load.
    cparm_src = add.get("cparm")
    if cparm_src is not None:
        report.append(("cparm", node, cparm_src))
    # `files`: extra sidecars to graft verbatim by suffix, e.g.
    # {".table": "/path/x.table", ".network": "..."} -- used to
    # carry table data / view state for byte-faithful reproduction.
    files_src = add.get("files") or {}

    # `comp_inputs`: wire a COMP's external inputs (sibling COMP -> this COMP). A
    # COMP's input connections are NOT stored in its `.n` inputs block (that is
    # silently ignored on load) -- they live in a `.network` sidecar's `compinputs`
    # block, mapping input index -> source path + the In operator + family. This is
    # how you draw a VISIBLE wire between two sibling COMPs (vs a path reference).
    comp_inputs = add.get("comp_inputs")
    network_blob = _compinputs_network(comp_inputs) if comp_inputs else None

    toc_adds = [node + ".n"]
    if parm_text is not None:
        toc_adds.append(node + ".parm")
    if text_blob is not None:
        toc_adds.append(node + ".text")
    if cparm_src is not None:
        toc_adds.append(node + ".cparm")
    if network_blob is not None:
        toc_adds.append(node + ".network")
    toc_adds += [node + suf for suf in files_src]
    if not dry:
        (root / node).parent.mkdir(parents=True, exist_ok=True)
        _write_text(root / (node + ".n"), n_text)
        if parm_text is not None:
            _write_text(root / (node + ".parm"), parm_text)
        if text_blob is not None:
            (root / (node + ".text")).write_bytes(text_blob)
        if cparm_src is not None:
            (root / (node + ".cparm")).write_bytes(Path(cparm_src).read_bytes())
        if network_blob is not None:
            _write_text(root / (node + ".network"), network_blob)
        for suf, src in files_src.items():
            (root / (node + suf)).write_bytes(Path(src).read_bytes())
        _register_toc(toc, parent, toc_adds, warnings)
    report.append((kind, node, label))

    # recurse into a COMP's child network (depth-first; .toc stays ordered).
    # child["node"] is relative to this node, e.g. "box1" -> "<node>/box1".
    for child in add.get("children", []):
        sub = dict(child)
        sub["node"] = node + "/" + child["node"].strip("/")
        add_node(root, toc, sub, report, warnings, dry)


# ---- edit existing -------------------------------------------------------

def patch_node(n_path, edit, node, report, dry):
    lines = n_path.read_text(encoding="utf-8").split("\n")
    if "comment" in edit:
        _apply_comment(lines, edit["comment"])
        report.append(("comment", node, edit["comment"]))
    if edit.get("color"):
        _apply_color(lines, edit["color"])
        report.append(("color", node, edit["color"]))
    if "tile" in edit:
        _apply_tile(lines, edit["tile"][0], edit["tile"][1])
        report.append(("tile", node, "%s %s" % (_num(edit["tile"][0]), _num(edit["tile"][1]))))
    if "inputs" in edit:
        _apply_inputs(lines, edit["inputs"])
        report.append(("inputs", node, ", ".join("%s->%s" % (k, edit["inputs"][k]) for k in edit["inputs"])))
    if "flags" in edit:
        _apply_flags(lines, edit["flags"])
        report.append(("flags", node, _flags_line(edit["flags"])))
    if not dry:
        _write_text(n_path, "\n".join(lines))


def patch_parm(parm_path, params, node, report, dry):
    lines = parm_path.read_text(encoding="utf-8").split("\n")
    _apply_params(lines, params)
    for name in params:
        report.append(("edit-parm", node, name))
    if not dry:
        _write_text(parm_path, "\n".join(lines))


# ---- driver --------------------------------------------------------------

def patch_dir(toedir, spec, dry=False):
    """Apply a spec to an expanded `.toe.dir`. Returns (report, warnings)."""
    root = Path(toedir)
    report, warnings = [], []
    if not catalog.available():
        warnings.append("no parameter catalog -- type tokens are UNVALIDATED "
                        "(run `toeloom harvest`)")

    toc_path = _toc_path(root)
    toc = toc_path.read_text(encoding="utf-8").split("\n") if (toc_path and toc_path.exists()) else None
    additions = spec.get("add", [])
    if additions and toc is None:
        warnings.append("no .toc next to %s -- cannot register new nodes; 'add' skipped" % root.name)
    else:
        for a in additions:
            add_node(root, toc, a, report, warnings, dry)

    for edit in spec.get("edits", []):
        node = edit["node"].strip("/")
        n_path = root / (node + ".n")
        parm_path = root / (node + ".parm")
        if not n_path.exists():
            warnings.append("edit: node .n not found: %s" % n_path)
            continue
        if any(k in edit for k in ("tile", "inputs", "flags", "comment", "color")):
            patch_node(n_path, edit, node, report, dry)
        if edit.get("params"):
            if parm_path.exists():
                patch_parm(parm_path, edit["params"], node, report, dry)
            else:
                warnings.append("edit: %s has no .parm file -- add it via 'add' instead" % node)

    if toc is not None and additions and not dry:
        _write_text(toc_path, "\n".join(toc))
    return report, warnings
