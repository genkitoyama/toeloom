"""Test-only decoders for the expanded `.toe.dir` text format.

These are the minimal inverses of toeloom.patch's encoders, used to pin the
format byte-for-byte WITHOUT TouchDesigner: decode a line the way TD wrote
it, re-encode with patch, assert identity. (A full .toe -> spec importer is
a v0.2 feature; only what the tests need lives here.)
"""
import struct

from toeloom import patch

BOM = "﻿"


def _strip(s):
    return s.lstrip(BOM).strip()


def _num_or_str(tok):
    """Numeric-looking tokens become int/float (only when patch._num round-trips)."""
    try:
        f = float(tok)
    except ValueError:
        return tok
    if patch._num(f) == tok:
        return int(f) if f.is_integer() else f
    return tok


def _split_rest(rest):
    """Split a `.parm` REST respecting '"..."' quoting + backslash escapes.
    Returns [(text, was_quoted), ...]."""
    toks, i, n = [], 0, len(rest)
    while i < n:
        while i < n and rest[i].isspace():
            i += 1
        if i >= n:
            break
        if rest[i] == BOM and i + 1 < n and rest[i + 1] == '"':
            i += 1                       # UTF-8 BOM flags a non-ASCII string value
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


def decode_parm_line(line):
    """One `NAME MODE REST` line -> (name, value). Tries the readable forms
    (number / string / {"expr","default"}); falls back to {"mode","raw"} when
    re-encoding with patch._encode_param would not reproduce the original."""
    s = _strip(line)
    parts = s.split(None, 2)
    if len(parts) < 2 or not parts[1].isdigit():
        return None
    name, mode = parts[0], int(parts[1])
    rest = parts[2] if len(parts) > 2 else ""
    toks = _split_rest(rest)

    value = None
    if (mode & 1) and len(toks) >= 2:
        # expression: `<default> <expr>` (a spaced expr is quoted as one token)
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


def _decode_flags(raw):
    """flags text -> dict when patch._flags_line reproduces it, else the raw
    string (patch passes strings through), or None for the default flags."""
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
            return raw
        i += 2
    if patch._flags_line(flags) == raw:
        return flags
    return raw


def parse_n(text):
    """`.n` text -> {"type", "tile", "comment"?, "flags"?, "extra"?, "inputs"?}."""
    lines = text.rstrip("\n").split("\n")
    node = {"type": _strip(lines[0])}
    extra, inputs = [], {}
    i = 1
    while i < len(lines):
        s = _strip(lines[i])
        if s == "end":
            break
        if s.startswith("comment ") and s.endswith('"'):
            body = s[len("comment "):].lstrip(BOM)     # UTF-8 BOM flags non-ASCII
            if body.startswith('"'):
                node["comment"] = body[1:-1].replace('\\"', '"').replace("\\\\", "\\")
            else:
                extra.append(lines[i])
        elif s.startswith("tile "):
            node["tile"] = [_num_or_str(t) for t in s.split()[1:]]
        elif s.startswith("flags "):
            fl = _decode_flags(s[len("flags "):])
            if fl is not None:
                node["flags"] = fl
        elif s == "inputs":
            i += 1                                   # skip "{"
            while i + 1 < len(lines) and _strip(lines[i + 1]) != "}":
                i += 1
                idx, _, src = _strip(lines[i]).partition(" ")
                inputs[idx] = src.strip()
            i += 1                                   # skip "}"
        else:
            extra.append(lines[i])                   # color / comment / view kept raw
        i += 1
    if extra:
        node["extra"] = extra
    if inputs:
        node["inputs"] = inputs
    return node


def synth_n_lines(node):
    """Reproduce the `.n` lines patch(add_node) writes for a parse_n result."""
    tile = node.get("tile", [0, 0])
    flags = node.get("flags")
    flags_text = patch.DEFAULT_FLAGS if flags is None else patch._flags_line(flags)
    lines = [node["type"]]
    if node.get("comment") is not None:
        lines.append(patch._comment_line(node["comment"]))
    lines += ["tile " + " ".join(patch._num(t) if isinstance(t, (int, float))
                                 else str(t) for t in tile),
              "flags " + flags_text]
    lines += node.get("extra", [])
    if node.get("inputs"):
        lines += patch._inputs_block(node["inputs"])
    lines.append("end")
    return lines


def decode_text_blob(blob):
    """Extract the DAT body from a `.text` sidecar; None if the frame is off."""
    head = patch._TEXT_PREFIX
    if not blob.startswith(head) or len(blob) < len(head) + 4:
        return None
    (length,) = struct.unpack(">I", blob[len(head):len(head) + 4])
    body = blob[len(head) + 4:]
    if len(body) != length:
        return None
    try:
        return body.decode("utf-8")
    except UnicodeDecodeError:
        return None
