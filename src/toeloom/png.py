"""Zero-dependency PNG decoder + image statistics (verifies snap output).

Every real visual bug so far (white-out, vanished output, orbit-camera
blackness) was found by *measuring decoded pixels* — byte-level
approximations misdiagnose (flat regions deflate to nothing and say
nothing about brightness). No PIL; zlib + struct only.

Supports what TD's ``top.save()`` emits: 8/16-bit, gray/gray+alpha/RGB/RGBA,
non-interlaced. 16-bit rounds to the high byte; everything is returned as
RGBA8.

    from toeloom.png import decode, stats, sample, mean_abs_diff
    w, h, px = decode("out1.png")        # px = bytearray, RGBA row-major
    stats("out1.png")   # {"w","h","mean":[r,g,b,a],"luma_mean",
                        #  "nonblack_frac","white_frac"}
    sample("out1.png", 0.5, 0.5)         # one pixel at fractional coords
    mean_abs_diff("a.png", "b.png")      # mean |RGB| delta, 0..255
"""
import struct
import zlib
from pathlib import Path

_MAGIC = b"\x89PNG\r\n\x1a\n"
_CHANNELS = {0: 1, 2: 3, 4: 2, 6: 4}     # color type -> samples per pixel


def decode(path):
    """PNG -> (w, h, RGBA bytearray). Unsupported formats raise ValueError."""
    data = Path(path).read_bytes()
    if not data.startswith(_MAGIC):
        raise ValueError("not a PNG: %s" % path)
    pos, w = len(_MAGIC), None
    idat = bytearray()
    while pos + 8 <= len(data):
        (length,), ctype = struct.unpack(">I", data[pos:pos + 4]), data[pos + 4:pos + 8]
        chunk = data[pos + 8:pos + 8 + length]
        pos += 12 + length
        if ctype == b"IHDR":
            w, h, depth, color, _comp, _filt, interlace = struct.unpack(">IIBBBBB", chunk)
            if color not in _CHANNELS:
                raise ValueError("unsupported color type %d (palette?)" % color)
            if depth not in (8, 16):
                raise ValueError("unsupported bit depth %d" % depth)
            if interlace:
                raise ValueError("interlaced PNG unsupported")
        elif ctype == b"IDAT":
            idat += chunk
        elif ctype == b"IEND":
            break
    if w is None:
        raise ValueError("no IHDR")
    raw = zlib.decompress(bytes(idat))

    nch = _CHANNELS[color]
    bpp = nch * (depth // 8)             # bytes per pixel (filter unit)
    stride = w * bpp
    out = bytearray(h * stride)
    prev = bytearray(stride)
    src = 0
    for y in range(h):
        ftype = raw[src]
        src += 1
        line = bytearray(raw[src:src + stride])
        src += stride
        if ftype == 1:                   # Sub
            for i in range(bpp, stride):
                line[i] = (line[i] + line[i - bpp]) & 0xFF
        elif ftype == 2:                 # Up
            for i in range(stride):
                line[i] = (line[i] + prev[i]) & 0xFF
        elif ftype == 3:                 # Average
            for i in range(stride):
                a = line[i - bpp] if i >= bpp else 0
                line[i] = (line[i] + ((a + prev[i]) >> 1)) & 0xFF
        elif ftype == 4:                 # Paeth
            for i in range(stride):
                a = line[i - bpp] if i >= bpp else 0
                b = prev[i]
                c = prev[i - bpp] if i >= bpp else 0
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                pred = a if (pa <= pb and pa <= pc) else (b if pb <= pc else c)
                line[i] = (line[i] + pred) & 0xFF
        elif ftype != 0:
            raise ValueError("bad filter type %d" % ftype)
        out[y * stride:(y + 1) * stride] = line
        prev = line

    step = depth // 8                    # 16-bit: keep the high byte
    rgba = bytearray(w * h * 4)
    j = 0
    for i in range(0, len(out), bpp):
        s0 = out[i]
        if nch == 1:
            r = g = b = s0
            a = 255
        elif nch == 2:
            r = g = b = s0
            a = out[i + step]
        elif nch == 3:
            r, g, b = s0, out[i + step], out[i + 2 * step]
            a = 255
        else:
            r, g, b, a = s0, out[i + step], out[i + 2 * step], out[i + 3 * step]
        rgba[j:j + 4] = bytes((r, g, b, a))
        j += 4
    return w, h, rgba


def stats(path):
    """Visual summary. White-out = high white_frac; vanished = nonblack_frac ~ 0.
    A mono-collapsed image shows mean R == G == B exactly."""
    w, h, px = decode(path)
    n = w * h
    tot = [0, 0, 0, 0]
    nonblack = white = 0
    for i in range(0, len(px), 4):
        r, g, b, a = px[i], px[i + 1], px[i + 2], px[i + 3]
        tot[0] += r; tot[1] += g; tot[2] += b; tot[3] += a
        luma = (r * 54 + g * 183 + b * 19) >> 8      # approx BT.709
        if luma > 16:
            nonblack += 1
        if luma > 240:
            white += 1
    return {"w": w, "h": h,
            "mean": [round(t / n, 2) for t in tot],
            "luma_mean": round((tot[0] * 54 + tot[1] * 183 + tot[2] * 19) / 256 / n, 2),
            "nonblack_frac": round(nonblack / n, 4),
            "white_frac": round(white / n, 4)}


def sample(path, x_frac, y_frac):
    """One pixel [r,g,b,a] at fractional coords (0..1, 0..1; top-left origin)."""
    w, h, px = decode(path)
    x = min(w - 1, max(0, int(x_frac * w)))
    y = min(h - 1, max(0, int(y_frac * h)))
    i = (y * w + x) * 4
    return list(px[i:i + 4])


def mean_abs_diff(path_a, path_b):
    """Mean absolute RGB delta between two PNGs (0..255). Size mismatch raises."""
    wa, ha, a = decode(path_a)
    wb, hb, b = decode(path_b)
    if (wa, ha) != (wb, hb):
        raise ValueError("size mismatch: %dx%d vs %dx%d" % (wa, ha, wb, hb))
    total = 0
    for i in range(0, len(a), 4):
        total += (abs(a[i] - b[i]) + abs(a[i + 1] - b[i + 1]) + abs(a[i + 2] - b[i + 2]))
    return total / (wa * ha * 3)


def write_png(path, w, h, rgba):
    """Write an RGBA8 buffer as a PNG (filter 0, non-interlaced)."""
    raw = b"".join(b"\x00" + bytes(rgba[y * w * 4:(y + 1) * w * 4]) for y in range(h))
    ihdr = struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)

    def chunk(ctype, payload):
        return (struct.pack(">I", len(payload)) + ctype + payload
                + struct.pack(">I", zlib.crc32(ctype + payload)))
    Path(path).write_bytes(_MAGIC + chunk(b"IHDR", ihdr)
                           + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))
