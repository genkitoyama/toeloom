"""toeloom.png: zero-dependency PNG decoder. Pure Python — no TD needed.
(Real TD ``top.save`` output is exercised by the snap e2e, not here.)

    python3 -m unittest discover -s tests
"""
import os
import struct
import tempfile
import unittest
import zlib

from toeloom import png


def make_png(w, h, color_type, rows_filtered, depth=8):
    """Build a PNG from per-row (filter_type, filtered_bytes) pairs."""
    raw = b"".join(bytes([f]) + bytes(row) for f, row in rows_filtered)
    ihdr = struct.pack(">IIBBBBB", w, h, depth, color_type, 0, 0, 0)

    def chunk(ctype, payload):
        return (struct.pack(">I", len(payload)) + ctype + payload
                + struct.pack(">I", zlib.crc32(ctype + payload)))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr)
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


class TestDecode(unittest.TestCase):
    def _decode(self, blob):
        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as fh:
            fh.write(blob)
            path = fh.name
        try:
            return png.decode(path)
        finally:
            os.unlink(path)

    def test_filter0_rgba(self):
        pix = [10, 20, 30, 255, 200, 100, 50, 128]           # 2x1 RGBA
        w, h, px = self._decode(make_png(2, 1, 6, [(0, pix)]))
        self.assertEqual((w, h), (2, 1))
        self.assertEqual(list(px), pix)

    def test_filter_sub(self):
        # real pixels [10,20,30,255],[15,25,35,255] -> Sub stores deltas
        filtered = [10, 20, 30, 255, 5, 5, 5, 0]
        _, _, px = self._decode(make_png(2, 1, 6, [(1, filtered)]))
        self.assertEqual(list(px), [10, 20, 30, 255, 15, 25, 35, 255])

    def test_filter_up(self):
        r1 = [10, 20, 30, 255]
        r2_filtered = [5, 5, 5, 0]                           # real = r1 + 5,5,5,0
        _, _, px = self._decode(make_png(1, 2, 6, [(0, r1), (2, r2_filtered)]))
        self.assertEqual(list(px), [10, 20, 30, 255, 15, 25, 35, 255])

    def test_filter_average_and_paeth(self):
        # at 1px width: Average predicts prev//2, Paeth predicts above (b)
        r1 = [100, 100, 100, 255]
        avg = [(150 - 50) & 0xFF] * 3 + [(255 - 127) & 0xFF]  # real 150,150,150,255
        _, _, px = self._decode(make_png(1, 2, 6, [(0, r1), (3, avg)]))
        self.assertEqual(list(px[4:]), [150, 150, 150, 255])
        pae = [50, 50, 50, 0]                                # real = above + 50
        _, _, px = self._decode(make_png(1, 2, 6, [(0, r1), (4, pae)]))
        self.assertEqual(list(px[4:]), [150, 150, 150, 255])

    def test_gray_expands_to_rgba(self):
        _, _, px = self._decode(make_png(2, 1, 0, [(0, [0, 200])]))
        self.assertEqual(list(px), [0, 0, 0, 255, 200, 200, 200, 255])

    def test_rgb_expands_alpha(self):
        _, _, px = self._decode(make_png(1, 1, 2, [(0, [1, 2, 3])]))
        self.assertEqual(list(px), [1, 2, 3, 255])

    def test_16bit_msb(self):
        row = [0xAB, 0xCD, 0x00, 0x10, 0xFF, 0xFF, 0x80, 0x00]  # RGBA16 1px
        _, _, px = self._decode(make_png(1, 1, 6, [(0, row)], depth=16))
        self.assertEqual(list(px), [0xAB, 0x00, 0xFF, 0x80])

    def test_write_png_round_trips(self):
        buf = bytearray([10, 20, 30, 255, 200, 100, 50, 128])
        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as fh:
            path = fh.name
        self.addCleanup(os.unlink, path)
        png.write_png(path, 2, 1, buf)
        w, h, px = png.decode(path)
        self.assertEqual((w, h, list(px)), (2, 1, list(buf)))


class TestStats(unittest.TestCase):
    def _write(self, blob):
        fh = tempfile.NamedTemporaryFile(suffix=".png", delete=False)
        fh.write(blob)
        fh.close()
        self.addCleanup(os.unlink, fh.name)
        return fh.name

    def test_stats_black_white(self):
        p = self._write(make_png(2, 1, 6, [(0, [0, 0, 0, 255, 255, 255, 255, 255])]))
        s = png.stats(p)
        self.assertEqual(s["nonblack_frac"], 0.5)
        self.assertEqual(s["white_frac"], 0.5)
        self.assertEqual(s["mean"][0], 127.5)

    def test_sample(self):
        p = self._write(make_png(2, 1, 6, [(0, [0, 0, 0, 255, 255, 0, 0, 255])]))
        self.assertEqual(png.sample(p, 0.9, 0.5), [255, 0, 0, 255])

    def test_mean_abs_diff(self):
        a = self._write(make_png(1, 1, 6, [(0, [10, 10, 10, 255])]))
        b = self._write(make_png(1, 1, 6, [(0, [13, 10, 7, 255])]))
        self.assertEqual(png.mean_abs_diff(a, a), 0)
        self.assertEqual(png.mean_abs_diff(a, b), 2.0)

    def test_size_mismatch_raises(self):
        a = self._write(make_png(1, 1, 6, [(0, [0, 0, 0, 255])]))
        b = self._write(make_png(2, 1, 6, [(0, [0] * 8)]))
        with self.assertRaises(ValueError):
            png.mean_abs_diff(a, b)


if __name__ == "__main__":
    unittest.main()
