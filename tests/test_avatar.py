"""The shared avatar loader (switchboard/agents/avatar.py) and the per-platform generators in switchboard/agents/<id>/avatar.py."""
import os, sys, unittest

from fake_telegram import ROOT

sys.path.insert(0, ROOT)
from switchboard.agents import avatar  # noqa: E402


class TestAvatars(unittest.TestCase):
    def test_platform_generators(self):
        for plat in ("claude",):
            png = avatar.avatar_for(plat, seed="1")
            self.assertTrue(png.startswith(b"\x89PNG"), plat)
            self.assertEqual(png, avatar.avatar_for(plat, seed="1"))   # deterministic per seed
            self.assertNotEqual(png, avatar.avatar_for(plat, seed="2"))

    def test_unknown_or_unsafe_platform_has_no_generator(self):
        for plat in ("other", "grokbot", "../claude", "", None):   # GrokBot uses its own picture, never a generated one
            self.assertFalse(avatar.has_avatar(plat)); self.assertIsNone(avatar.avatar_for(plat, seed="1"))

    def test_every_platform_avatar_module_defines_avatar(self):
        base = os.path.join(ROOT, "switchboard", "agents")
        for plat in sorted(os.listdir(base)):
            if os.path.isfile(os.path.join(base, plat, "avatar.py")):
                self.assertTrue(avatar.has_avatar(plat), plat)


def rgba_png(w, h, px):
    """A minimal 8-bit RGBA PNG (no Pillow needed). px(x, y) -> (r, g, b, a)."""
    import struct, zlib
    raw = b"".join(b"\x00" + b"".join(bytes(px(x, y)) for x in range(w)) for y in range(h))
    def chunk(t, d): return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xffffffff)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


class TestFitToCircle(unittest.TestCase):
    """RELAY_AVATAR is fitted to Telegram's circular crop before upload."""

    def test_off_centre_transparent_shape_is_centred_scaled_and_on_black(self):
        # a 20px disc at (15, 25) on a transparent 80x60 canvas, with a transparent 4px "eye" hole
        def px(x, y):
            d = ((x + .5 - 15) ** 2 + (y + .5 - 25) ** 2) ** .5; eye = ((x + .5 - 15) ** 2 + (y + .5 - 25) ** 2) ** .5 < 2
            return (255, 100, 50, 255) if d < 10 and not eye else (0, 0, 0, 0)
        out = avatar.fit_to_circle(rgba_png(80, 60, px), size=200)
        w, h, rows = avatar._decode_png(out)
        self.assertEqual((w, h), (200, 200))
        self.assertEqual(rows[0][0][:3], (0, 0, 0))            # black background, no transparency
        self.assertEqual(rows[100][100][:3], (0, 0, 0))        # the hole stays black, at the centre
        self.assertEqual(rows[100][140][:3], (255, 100, 50))   # the shape fills the circle...
        self.assertEqual(rows[100][3][:3], (0, 0, 0))          # ...but stays inside it (98% of the radius)
        self.assertGreater(sum(1 for r in rows for p in r if p[0] > 128), 0.8 * 3.1416 * 98 ** 2)

    def test_opaque_background_becomes_black_and_unreadable_images_are_left_alone(self):
        white = avatar.fit_to_circle(rgba_png(40, 40, lambda x, y: (0, 0, 255, 255) if 10 <= x < 30 and 10 <= y < 30 else (255, 255, 255, 255)), size=100)
        rows = avatar._decode_png(white)[2]
        self.assertEqual((rows[0][0][:3], rows[50][50][:3]), ((0, 0, 0), (0, 0, 255)))
        self.assertIsNone(avatar.fit_to_circle(b"not an image"))

    def test_preview_greys_out_the_corners(self):
        out = avatar.fit_to_circle(rgba_png(10, 10, lambda x, y: (255, 0, 0, 255) if 3 <= x < 7 and 3 <= y < 7 else (0, 0, 0, 0)), size=64)
        rows = avatar._decode_png(avatar.circle_preview(out))[2]
        self.assertEqual(rows[0][0][:3], (128, 128, 128))

    def test_oversized_pictures_are_not_decoded(self):
        # a small file can claim a huge picture (every pixel becomes a Python tuple), or unpack to far more data than it
        # needs: either took the server's memory. Such a picture is uploaded as it is, unfitted.
        import struct, time, tracemalloc, zlib
        def png(w, h, extra=0):
            ch = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xffffffff)
            co = zlib.compressobj(9); body = b"".join(co.compress(b"\x00" * (w * 4 + 1)) for _ in range(h))
            body += b"".join(co.compress(bytes(1 << 20)) for _ in range(extra >> 20)) + co.flush()
            return b"\x89PNG\r\n\x1a\n" + ch(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)) + ch(b"IDAT", body) + ch(b"IEND", b"")
        huge, over, padded = png(16000, 16000), png(1025, 1024), png(4, 4, extra=500 << 20)
        tracemalloc.start(); t = time.time()
        try:
            self.assertIsNone(avatar.fit_to_circle(huge))                    # a small file claiming 256M pixels
            self.assertIsNone(avatar._decode_png(over))                      # just over the limit
            img = avatar._decode_png(padded)                                 # 4x4, with 500 MB of zeros after it
            self.assertEqual(img[:2], (4, 4))
            self.assertLess(tracemalloc.get_traced_memory()[1], 50_000_000)   # peak under 50 MB (each of these needed GBs)
        finally: tracemalloc.stop()
        self.assertLess(time.time() - t, 60)
        self.assertIsNotNone(avatar._decode_png(png(64, 64)))               # a normal picture still decodes


if __name__ == "__main__":
    unittest.main()
