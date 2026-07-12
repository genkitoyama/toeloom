"""Reverse direction: decompile an existing `.toe` (or toeexpand'ed
`.toe.dir`) into a spec that patch.py / weave.py accept.

    my.toe --toeexpand--> my.toe.dir --ingest--> spec.json --weave--> my2.toe

Uses:
  - edit/refactor an existing project (fix the spec, weave it back)
  - harvest good structures from real projects into recipes
  - round-trip verification (ingest -> rebuild -> byte-diff pins the format
    knowledge in both directions)

Fidelity design (the important part): every element is decoded into its
readable spec form and then RE-ENCODED with patch.py's encoders; only when
the re-encoding reproduces the original bytes is the decoded form kept
(exactness check). Anything that does not round-trip is preserved raw:

  - param    : falls back to {"mode": M, "raw": REST} (patch's verbatim path)
  - flags    : falls back to the raw string (patch passes strings through)
  - comment/color: promoted to fields only when position + bytes reproduce;
                   otherwise kept as raw `extra` lines
  - .network : falls back to `files` when not a plain compinputs block
  - .n       : a warning is reported when line order / unknown lines cannot
               be reproduced (the rebuild is still semantically equivalent)

Binary sidecars that cannot be decoded (.cparm/.table/.panel/...) are dumped
as bytes and referenced from the spec (`cparm` / `files`) — patch.py grafts
them back verbatim on rebuild, so authored custom params and panels survive
the round trip byte-identically.

Library:
    from toeloom import ingest
    spec, warnings = ingest.ingest_dir("my.toe.dir", at="project1")
    spec, warnings = ingest.ingest_toe("my.toe")     # runs toeexpand (CLI only)

CLI:
    toeloom ingest my.toe -o my.spec.json [--at project1] [--sidecars DIR]
"""
import shutil
import tempfile
from pathlib import Path

from . import patch
from . import td

BOM = patch.BOM


def _strip(s):
    return s.lstrip(BOM).strip()


def _num_or_str(tok):
    """Turn a numeric-looking token into int/float — but only when
    patch._num round-trips it back to the same text."""
    try:
        f = float(tok)
    except ValueError:
        return tok
    if patch._num(f) == tok:
        return int(f) if f.is_integer() else f
    return tok


def _split_rest(rest):
    """Split a `.parm` REST honoring `"..."` quoting + backslash escapes.
    Returns [(text, was_quoted), ...]."""
    toks, i, n = [], 0, len(rest)
    while i < n:
        while i < n and rest[i].isspace():
            i += 1
        if i >= n:
            break
        if rest[i] == '"':
            i += 1
            buf = []
            while i < n:
                c = rest[i]
                if c == "\\" and i + 1 < n and rest[i + 1] in '\\"':
                    buf.append(rest[i + 1])
                    i += 2
                    continue
                if c == '"':
                    i += 1
                    break
                buf.append(c)
                i += 1
            toks.append(("".join(buf), True))
        else:
            j = i
            while j < n and not rest[j].isspace():
                j += 1
            toks.append((rest[i:j], False))
            i = j
    return toks


# ---------------------------------------------------------------- .parm
def decode_parm_line(line):
    """One `NAME MODE REST` line -> (name, value). Tries the readable forms
    (number / string / {"expr","default"}); when patch._encode_param does not
    reproduce the original line, falls back to {"mode", "raw"} (verbatim)."""
    s = _strip(line)
    parts = s.split(None, 2)
    if len(parts) < 2 or not parts[1].isdigit():
        return None
    name, mode = parts[0], int(parts[1])
    rest = parts[2] if len(parts) > 2 else ""
    toks = _split_rest(rest)

    value = None
    if (mode & 1) and len(toks) >= 2:
        # expression: `<default> <expr>` (a whitespace expr is fully quoted)
        default = toks[0][0] if toks[0][1] else _num_or_str(toks[0][0])
        expr = toks[1][0] if len(toks) == 2 else None
        if expr is not None:
            value = {"expr": expr, "default": default}
            if mode != 17:
                value["mode"] = mode
    elif not (mode & 1) and len(toks) == 1:
        value = toks[0][0] if toks[0][1] else _num_or_str(toks[0][0])

    if value is not None and patch._encode_param(name, value) == s:
        return name, value
    return name, {"mode": mode, "raw": rest}


def parse_parm(text):
    """Whole `.parm` -> params dict (file order preserved)."""
    params = {}
    for line in text.split("\n"):
        s = _strip(line)
        if not s or s == "?":
            continue
        decoded = decode_parm_line(line)
        if decoded:
            params[decoded[0]] = decoded[1]
    return params


# ---------------------------------------------------------------- flags
def _decode_flags(raw):
    """The text after `flags ` -> dict. Falls back to the raw string when
    patch._flags_line cannot reproduce it (patch passes strings through).
    Returns None for the default flags (= omit the field)."""
    if raw == patch.DEFAULT_FLAGS:
        return None
    toks = raw.split()
    flags, i = {}, 0
    if toks and toks[0] == "=":
        i = 1
    while i + 1 < len(toks):
        key, val = toks[i], toks[i + 1]
        if key == "parlanguage":
            pass
        elif (key, val) == ("viewer", "1"):
            flags["viewer"] = True
        elif (key, val) == ("cook", "off"):
            flags["cook"] = False
        elif val == "on" and key in ("bypass", "lock", "render", "display", "pickable"):
            flags[key] = True
        else:
            return raw                              # unknown token -> raw pass-through
        i += 2
    if patch._flags_line(flags) == raw:
        return flags
    return raw


# ---------------------------------------------------------------- comment / color
def _decode_comment(line):
    """Reverse of patch._comment_line. Returns the text or None."""
    s = line
    if not s.startswith("comment "):
        return None
    body = s[len("comment "):].lstrip(BOM)
    if len(body) < 2 or body[0] != '"' or body[-1] != '"':
        return None
    inner = body[1:-1]
    out, i, n = [], 0, len(inner)
    while i < n:
        c = inner[i]
        if c == "\\" and i + 1 < n and inner[i + 1] in '\\"':
            out.append(inner[i + 1])
            i += 2
            continue
        out.append(c)
        i += 1
    text = "".join(out)
    return text if patch._comment_line(text) == line else None


def _decode_color(line):
    """Reverse of the `.n` color line patch writes. Returns [r, g, b] or None."""
    toks = line.split()
    if len(toks) != 4 or toks[0] != "color":
        return None
    try:
        rgb = [float(t) for t in toks[1:]]
    except ValueError:
        return None
    rgb = [int(c) if float(c).is_integer() else c for c in rgb]
    if "color %s %s %s " % tuple(patch._num(c) for c in rgb) == line:
        return rgb
    return None


# ---------------------------------------------------------------- .n
def _synth_n_lines(node):
    """Reproduce the `.n` lines patch.add_node writes for this decoded node
    (the exactness oracle — field order mirrors patch.py's synthesize path)."""
    lines = [node["type"]]
    if "comment" in node:
        lines.append(patch._comment_line(node["comment"]))
    tile = node.get("tile", [0, 0])
    lines.append("tile " + " ".join(patch._num(t) if isinstance(t, (int, float))
                                    else str(t) for t in tile))
    flags = node.get("flags")
    lines.append("flags " + (patch.DEFAULT_FLAGS if flags is None
                             else patch._flags_line(flags)))
    if node.get("color"):
        lines.append("color %s %s %s " % tuple(patch._num(c) for c in node["color"]))
    lines += node.get("extra", [])
    if node.get("inputs"):
        lines += patch._inputs_block(node["inputs"])
    lines.append("end")
    return lines


def parse_n(text):
    """`.n` -> {"type", "tile", "flags"?, "comment"?, "color"?, "extra"?,
    "inputs"?}. comment/color/inputs are promoted to spec fields only when
    the full re-synthesis is byte-identical; otherwise the whole middle is
    kept as raw `extra` lines in file order (byte-faithful, e.g. TD-saved
    files that write inputs as `0 \\tsrc` or color after the inputs block)."""
    lines = text.rstrip("\n").split("\n")
    node = {"type": _strip(lines[0])}
    mid, raw_mid, inputs = [], [], {}
    i = 1
    while i < len(lines):
        s = _strip(lines[i])
        if s == "end":
            break
        if s.startswith("tile "):
            node["tile"] = [_num_or_str(t) for t in s.split()[1:]]
        elif s.startswith("flags "):
            fl = _decode_flags(s[len("flags "):])
            if fl is not None:
                node["flags"] = fl
        elif s == "inputs":
            raw_mid.append(lines[i])                 # keep the raw block too
            i += 1                                   # skip "{"
            raw_mid.append(lines[i])
            while i + 1 < len(lines) and _strip(lines[i + 1]) != "}":
                i += 1
                raw_mid.append(lines[i])
                idx, _, src = _strip(lines[i]).partition(" ")
                inputs[idx] = src.strip()
            i += 1                                   # skip "}"
            raw_mid.append(lines[i])
        else:
            mid.append(lines[i])                     # comment/color/view etc.
            raw_mid.append(lines[i])
        i += 1

    # try promoting fields; keep the first variant whose full synthesis
    # reproduces the original bytes
    original = text.rstrip("\n").split("\n")
    comment = _decode_comment(mid[0]) if mid else None
    color = None
    color_at = 0 if comment is None else 1
    if len(mid) > color_at:
        color = _decode_color(mid[color_at])
    variants = []
    if comment is not None and color is not None:
        variants.append({"comment": comment, "color": color, "extra": mid[2:],
                         "inputs": inputs})
    if comment is not None:
        variants.append({"comment": comment, "extra": mid[1:], "inputs": inputs})
    if color is not None and comment is None:
        variants.append({"color": color, "extra": mid[1:], "inputs": inputs})
    variants.append({"extra": mid, "inputs": inputs})
    variants.append({"extra": raw_mid, "inputs": {}})    # byte-faithful fallback
    for v in variants:
        cand = dict(node)
        for k in ("comment", "color"):
            if k in v:
                cand[k] = v[k]
        if v["extra"]:
            cand["extra"] = v["extra"]
        if v["inputs"]:
            cand["inputs"] = v["inputs"]
        if _synth_n_lines(cand) == original:
            return cand
    if inputs:
        node["inputs"] = inputs
    if mid:
        node["extra"] = mid
    return node                                      # caller warns on mismatch


# ---------------------------------------------------------------- .text / .network
def decode_text_blob(blob):
    """Extract the DAT body from a `.text` sidecar (fixed 27-byte header +
    length + body). None when the frame is unexpected or the re-encoding
    would not be byte-identical (-> `files` fallback)."""
    import struct
    head = patch._TEXT_PREFIX
    if not blob.startswith(head) or len(blob) < len(head) + 4:
        return None
    (length,) = struct.unpack(">I", blob[len(head):len(head) + 4])
    body = blob[len(head) + 4:]
    if len(body) != length:
        return None
    try:
        code = body.decode("utf-8")
    except UnicodeDecodeError:
        return None
    return code if patch._dat_text_blob(code) == blob else None


def decode_network(text):
    """A `.network` compinputs block -> comp_inputs list. None when
    patch._compinputs_network cannot reproduce it (-> `files` fallback)."""
    lines = text.rstrip("\n").split("\n")
    if lines[:3] != ["1", "compinputs", "{"] or lines[-2:] != ["}", "end"]:
        return None
    body = lines[3:-2]
    if len(body) % 3 != 0:
        return None
    entries = []
    for k in range(0, len(body), 3):
        idx_from, inop, family = body[k], body[k + 1], body[k + 2]
        idx, _, frm = idx_from.partition("\t")
        if not idx.isdigit() or not inop.startswith("\t") or not family.startswith("\t"):
            return None
        e = {"from": frm, "in": inop[1:], "family": family[1:]}
        if int(idx) != len(entries):
            e["index"] = int(idx)
        entries.append(e)
    if patch._compinputs_network(entries) == text:
        return entries
    return None


# ---------------------------------------------------------------- driver
def _toc_entries(dirpath):
    toc = patch._toc_path(Path(dirpath))
    if toc is None or not toc.exists():
        raise FileNotFoundError("no .toc next to %s (point at toeexpand output)" % dirpath)
    return [_strip(ln) for ln in toc.read_text(encoding="utf-8").split("\n") if _strip(ln)]


def _sidecar_order(entries):
    """{node: [suffix, ...]} in .toc order (the rebuild registration order)."""
    order = {}
    for e in entries:
        if e.startswith("."):
            continue
        stem, dot, suf = e.rpartition(".")
        if dot:
            order.setdefault(stem, []).append("." + suf)
    return order


def ingest_dir(dirpath, at="project1", sidecars=None):
    """Ingest the nodes under network `at` from a toeexpand'ed `dirpath`.
    Returns (spec, warnings); the spec goes straight into weave/patch.
    Undecodable sidecars are dumped into `sidecars` (or referenced in place
    when None) and grafted back verbatim on rebuild."""
    root = Path(dirpath)
    entries = _toc_entries(root)
    warnings = []
    sidecar_dir = Path(sidecars) if sidecars else None

    at = at.strip("/")
    prefix = at + "/"
    # .toc is a depth-first flat list; collect node paths relative to `at`
    stems = [e[len(prefix):-2] for e in entries
             if e.startswith(prefix) and e.endswith(".n")]
    if not stems:
        warnings.append("ingest: no nodes under %r (check --at)" % at)

    order = _sidecar_order(entries)

    def _dump_sidecar(node_rel, suffix):
        src = root / at / (node_rel + suffix)
        if sidecar_dir is None:
            return str(src)                          # reference the original in place
        sidecar_dir.mkdir(parents=True, exist_ok=True)
        dst = sidecar_dir / (node_rel.replace("/", "_") + suffix)
        shutil.copy(src, dst)
        return str(dst)

    def build_node(rel):
        """rel: node path relative to `at`. Returns its spec dict (children included)."""
        full = at + "/" + rel
        n_text = (root / (full + ".n")).read_text(encoding="utf-8")
        node = parse_n(n_text)
        if _synth_n_lines(node) != n_text.rstrip("\n").split("\n"):
            warnings.append("ingest: %s .n line order/unknown lines do not re-synthesize "
                            "byte-identically (rebuild is semantically equivalent)" % full)

        spec_node = {"node": rel.split("/")[-1], "type": node["type"]}
        for key in ("tile", "flags", "comment", "color", "extra", "inputs"):
            if key in node:
                spec_node[key] = node[key]

        parm_path = root / (full + ".parm")
        if parm_path.exists():
            spec_node["params"] = parse_parm(parm_path.read_text(encoding="utf-8"))

        files = {}
        for suffix in order.get(prefix + rel, []):
            if suffix in (".n", ".parm"):
                continue
            path = root / (full + suffix)
            if suffix == ".text":
                code = decode_text_blob(path.read_bytes())
                if code is not None:
                    spec_node["code"] = code
                    continue
                warnings.append("ingest: %s .text frame is unexpected -> raw via files" % full)
            elif suffix == ".network":
                ci = decode_network(path.read_text(encoding="utf-8"))
                if ci is not None:
                    spec_node["comp_inputs"] = ci
                    continue
                warnings.append("ingest: %s .network is not a compinputs block -> files" % full)
            elif suffix == ".cparm":
                spec_node["cparm"] = _dump_sidecar(rel, suffix)
                continue
            files[suffix] = _dump_sidecar(rel, suffix)
        if files:
            spec_node["files"] = files

        kids = [s for s in stems
                if s.startswith(rel + "/") and "/" not in s[len(rel) + 1:]]
        if kids:
            spec_node["children"] = [build_node(k) for k in kids]
        return spec_node

    adds = []
    for s in stems:
        if "/" in s:
            continue                                 # children ride in their parent
        top = build_node(s)
        top["node"] = at + "/" + s                   # top level uses the full path
        adds.append(top)

    return {"version": 1, "add": adds}, warnings


def ingest_toe(toe, at="project1", sidecars=None, workdir=None):
    """Copy the `.toe` aside, toeexpand it (CLI only — no TD launch), and
    ingest_dir the result. The original file is never touched."""
    toe = Path(toe)
    work = Path(workdir) if workdir else Path(tempfile.mkdtemp(prefix="toeloom_ingest_"))
    work.mkdir(parents=True, exist_ok=True)
    tmp = work / toe.name
    shutil.copy(toe, tmp)
    td.expand(tmp)
    return ingest_dir(Path(str(tmp) + ".dir"), at=at, sidecars=sidecars)


def walk(adds):
    for a in adds:
        yield a
        yield from walk(a.get("children", []))
