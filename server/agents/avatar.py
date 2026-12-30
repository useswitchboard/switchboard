"""Shared avatar code: dependency-free PNG helpers, and the loader for each platform's generators.

Platform-specific generators live in server/agents/<id>/avatar.py. A platform module defines:
    avatar(seed=None, size=512) -> PNG bytes     the bot's profile picture
A platform without a generator uses its own image (RELAY_AVATAR), and has no /newavatar.
It also fits a platform's own image (RELAY_AVATAR) to Telegram's circular crop: fit_to_circle().
Usage: python3 server/agents/avatar.py out.png [seed] [platform]
       python3 server/agents/avatar.py fit in.png out.png     (also writes out.preview.png, a circle-cropped preview)
"""
import array, importlib.util, os, re, struct, sys, zlib

PLATFORMS = os.path.dirname(os.path.abspath(__file__))   # server/agents/<platform>/avatar.py


def _png(w, h, rows):
    z = zlib.compressobj(9); idat = b"".join([*(z.compress(b"\x00" + bytes(r)) for r in rows), z.flush()])
    def chunk(t, d): return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xffffffff)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + chunk(b"IDAT", idat) + chunk(b"IEND", b"")


def _hsv(h, s, v):
    i = int(h * 6) % 6; f = h * 6 - int(h * 6); p, q, t = v * (1 - s), v * (1 - f * s), v * (1 - (1 - f) * s)
    r, g, b = [(v, t, p), (q, v, p), (p, v, t), (p, q, v), (t, p, v), (v, p, q)][i]
    return int(r * 255), int(g * 255), int(b * 255)



# ---- Fitting a platform's own image (RELAY_AVATAR) to Telegram's circular crop ----

MAX_PIXELS = 1024 * 1024   # a larger picture is uploaded as it is: fitting this one takes seconds of CPU


class Row:
    """One row of a picture: row[x] is the pixel's (r, g, b, a). It keeps the bytes, 4 a pixel: a tuple for each took 20 times that."""
    __slots__ = ("rgba",)
    def __init__(self, rgba): self.rgba = rgba
    def __len__(self): return len(self.rgba) // 4
    def __iter__(self): return struct.iter_unpack("4B", self.rgba)
    def __getitem__(self, x):
        if isinstance(x, slice): return [self[i] for i in range(*x.indices(len(self)))]
        if x < 0: x += len(self)
        if not 0 <= x < len(self): raise IndexError(x)
        return tuple(self.rgba[x * 4:x * 4 + 4])


def _rgba(ctype, cur, plte, trns):
    """A PNG row's bytes, unfiltered, as 4 a pixel."""
    if ctype == 6: return bytes(cur)
    out = bytearray(b"\xff") * (len(cur) // {0: 1, 2: 3, 3: 1, 4: 2}[ctype] * 4)
    if ctype == 0: out[0::4] = out[1::4] = out[2::4] = cur
    elif ctype == 2: out[0::4], out[1::4], out[2::4] = cur[0::3], cur[1::3], cur[2::3]
    elif ctype == 4: out[0::4] = out[1::4] = out[2::4] = cur[0::2]; out[3::4] = cur[1::2]
    else:
        if max(cur) >= len(plte): raise IndexError("a color that isn't in the picture's palette")
        for k in range(3): out[k::4] = cur.translate(bytes(c[k] for c in plte[:256]).ljust(256, b"\0"))
        out[3::4] = cur.translate((trns or b"")[:256].ljust(256, b"\xff"))
    return bytes(out)


def _decode_png(data):
    """8-bit, non-interlaced PNG -> (w, h, a Row each), or None if the format isn't supported or the picture
    is larger than MAX_PIXELS (a small file can claim a huge size, or unpack to far more data than its size needs)."""
    if data[:8] != b"\x89PNG\r\n\x1a\n": return None
    i, idat, plte, trns = 8, b"", None, None
    while i < len(data):
        n = struct.unpack(">I", data[i:i + 4])[0]; t = data[i + 4:i + 8]; c = data[i + 8:i + 8 + n]; i += 12 + n
        if t == b"IHDR": w, h, depth, ctype, _, _, interlace = struct.unpack(">IIBBBBB", c)
        elif t == b"PLTE": plte = [tuple(c[k:k + 3]) for k in range(0, len(c), 3)]
        elif t == b"tRNS": trns = c
        elif t == b"IDAT": idat += c
        elif t == b"IEND": break
    if depth != 8 or interlace or ctype not in (0, 2, 3, 4, 6) or (ctype == 3 and not plte): return None
    if not 0 < w * h <= MAX_PIXELS: return None
    bpp = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[ctype]; stride = w * bpp
    raw = zlib.decompressobj().decompress(idat, h * (1 + stride))   # never more than the image needs
    if len(raw) < h * (1 + stride): return None
    prev = bytearray(stride); rows = []; pos = 0
    for _ in range(h):
        f = raw[pos]; cur = bytearray(raw[pos + 1:pos + 1 + stride]); pos += 1 + stride
        for x in range(stride):
            a = cur[x - bpp] if x >= bpp else 0; b = prev[x]; cc = prev[x - bpp] if x >= bpp else 0
            if f == 1: cur[x] = (cur[x] + a) & 255
            elif f == 2: cur[x] = (cur[x] + b) & 255
            elif f == 3: cur[x] = (cur[x] + (a + b) // 2) & 255
            elif f == 4:
                pa, pb, pc = abs(b - cc), abs(a - cc), abs(a + b - 2 * cc)
                cur[x] = (cur[x] + (a if pa <= pb and pa <= pc else b if pb <= pc else cc)) & 255
        prev = cur; rows.append(Row(_rgba(ctype, cur, plte, trns)))
    return w, h, rows


def _decode(data):
    img = _decode_png(data)
    if img: return img
    try:   # other formats (JPEG, 16-bit PNG, ...) when Pillow happens to be installed
        import io
        from PIL import Image
        im = Image.open(io.BytesIO(data))   # reads only the header: the size is known before any pixel is decoded
        if im.size[0] * im.size[1] > MAX_PIXELS: return None
        im = im.convert("RGBA"); w, h = im.size; b = im.tobytes()
        return w, h, [Row(b[y * w * 4:(y + 1) * w * 4]) for y in range(h)]
    except Exception:
        return None


def fit_to_circle(data, size=1024, fill=0.98):
    """Fit an avatar image to Telegram's circular crop. Returns a square PNG (size x size), or None if the image
    can't be read (then it's used as it is).
    - The background is black, with no transparency: transparent areas, and in an opaque image the background
      colour (taken from the corners), become black, including holes in the shape such as eyes.
    - The shape is centered on its centre of mass (not its bounding box) and scaled as large as possible while
      it still fits fully inside the circle (`fill` = 98% of the radius)."""
    img = _decode(data)
    if not img: return None
    w, h, rows = img
    alpha = any(p[3] < 250 for r in rows[::max(1, h // 64)] for p in r[::max(1, w // 64)])
    if alpha: is_bg = lambda p: p[3] < 128
    else:
        corners = [rows[0][0], rows[0][-1], rows[-1][0], rows[-1][-1]]
        bg = max(corners, key=corners.count)
        is_bg = lambda p: abs(p[0] - bg[0]) + abs(p[1] - bg[1]) + abs(p[2] - bg[2]) < 60
    step = max(1, int((w * h / 250000) ** 0.5))   # measure the shape on at most ~250k pixels
    xs, ys = array.array("I"), array.array("I")
    for y in range(0, h, step):
        for x, p in zip(range(0, w, step), rows[y][::step]):
            if not is_bg(p): xs.append(x); ys.append(y)
    if not xs: return None
    cx = sum(xs) / len(xs) + 0.5; cy = sum(ys) / len(ys) + 0.5
    r = max(((x + 0.5 - cx) ** 2 + (y + 0.5 - cy) ** 2) ** 0.5 for x, y in zip(xs, ys)) + step
    scale = fill * (size / 2) / r; half = size / 2; raw = [row.rgba for row in rows]   # the inner loop below asks for 4 million pixels
    def col(x, y):
        if not (0 <= x < w and 0 <= y < h): return (0, 0, 0)
        p = raw[y][x * 4:x * 4 + 4]
        if is_bg(p): return (0, 0, 0)
        a = p[3] / 255 if alpha else 1
        return (p[0] * a, p[1] * a, p[2] * a)   # composite on black
    out = []
    for oy in range(size):
        row = bytearray(); sy = cy + (oy + 0.5 - half) / scale - 0.5; y0 = int(sy // 1); fy = sy - y0
        for ox in range(size):
            sx = cx + (ox + 0.5 - half) / scale - 0.5; x0 = int(sx // 1); fx = sx - x0
            a, b, c, d = col(x0, y0), col(x0 + 1, y0), col(x0, y0 + 1), col(x0 + 1, y0 + 1)
            row += bytes(int(a[k] * (1 - fx) * (1 - fy) + b[k] * fx * (1 - fy) + c[k] * (1 - fx) * fy + d[k] * fx * fy + 0.5) for k in range(3))
        out.append(row)
    return _png(size, size, out)


def circle_preview(png):
    """What Telegram shows: the fitted image with everything outside the inscribed circle greyed out."""
    w, h, rows = _decode_png(png); c = w / 2
    out = [bytearray(b"".join(bytes(p[:3]) if (x + 0.5 - c) ** 2 + (y + 0.5 - c) ** 2 <= c * c else b"\x80\x80\x80"
                              for x, p in enumerate(r))) for y, r in enumerate(rows)]
    return _png(w, h, out)

_cache = {}


def platform_module(plat):
    """server/agents/<plat>/avatar.py as a module, or None when the platform has no generators."""
    plat = (plat or "").lower()
    if not re.fullmatch(r"[a-z0-9_]+", plat): return None
    if plat not in _cache:
        path = os.path.join(PLATFORMS, plat, "avatar.py"); mod = None
        if os.path.isfile(path):
            spec = importlib.util.spec_from_file_location(f"switchboard_avatar_{plat}", path)
            mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
        _cache[plat] = mod
    return _cache[plat]


def _fn(plat, name):
    mod = platform_module(plat)
    return getattr(mod, name, None) if mod else None


def has_avatar(plat): return _fn(plat, "avatar") is not None


def avatar_for(plat, seed=None):
    """The platform's generated profile picture, or None if it has no generator."""
    f = _fn(plat, "avatar"); return f(seed) if f else None


if __name__ == "__main__":
    if sys.argv[1:2] == ["fit"]:   # python3 server/agents/avatar.py fit in.png out.png  -> also writes out.preview.png
        fitted = fit_to_circle(open(sys.argv[2], "rb").read())
        if fitted is None: sys.exit("can't read that image (8-bit PNG, or any format with Pillow installed)")
        open(sys.argv[3], "wb").write(fitted)
        open(os.path.splitext(sys.argv[3])[0] + ".preview.png", "wb").write(circle_preview(fitted))
        sys.exit()
    out = sys.argv[1] if len(sys.argv) > 1 else "avatar.png"
    seed = sys.argv[2] if len(sys.argv) > 2 else None
    plat = sys.argv[3] if len(sys.argv) > 3 else "claude"
    data = avatar_for(plat, seed)
    if data is None: sys.exit(f"platform {plat!r} has no avatar generator")
    open(out, "wb").write(data)
