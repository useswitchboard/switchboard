"""Claude avatars: a blocky pixel mascot with a random hat, glasses and held item.

avatar(): the bot's profile picture.
"""
import os, random, sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))))
from switchboard.agents.avatar import _hsv, _png  # noqa: E402  (shared PNG helpers)


# ---- Pixel mascot: a blocky orange critter with a random accessory and held item ----
ORANGE, DARK, BLACK, WHITE = (217, 119, 87), (180, 90, 62), (25, 25, 25), (255, 255, 255)

def _mascot_grid(rnd):
    W = H = 24; g = [[None] * W for _ in range(H)]
    def rect(x0, y0, x1, y1, c):
        for y in range(y0, y1 + 1):
            for x in range(x0, x1 + 1):
                if 0 <= x < W and 0 <= y < H: g[y][x] = c
    rect(5, 9, 18, 16, ORANGE)                      # body
    rect(3, 12, 4, 13, ORANGE); rect(19, 12, 20, 13, ORANGE)   # arms
    for lx in (6, 9, 14, 17): rect(lx, 17, lx, 19, DARK)       # legs
    rect(8, 11, 9, 12, BLACK); rect(14, 11, 15, 12, BLACK)     # eyes
    hat = rnd.choice(["none", "party", "top", "crown", "cap", "beanie"])
    hc = _hsv(rnd.random(), 0.6, 0.85)
    if hat == "party":
        for i in range(5): rect(11 - i // 2, 4 + i, 12 + i // 2, 4 + i, hc)
        g[3][11] = g[3][12] = (255, 220, 80)
    elif hat == "top": rect(8, 3, 15, 7, BLACK); rect(6, 8, 17, 8, BLACK); rect(8, 6, 15, 6, hc)
    elif hat == "crown":
        rect(7, 6, 16, 8, (240, 190, 40))
        for x in (7, 10, 13, 16): g[5][x] = (240, 190, 40)
        g[7][11] = g[7][12] = (200, 40, 60)
    elif hat == "cap": rect(7, 6, 16, 8, hc); rect(15, 8, 20, 8, hc)
    elif hat == "beanie": rect(7, 5, 16, 8, hc); g[4][11] = g[4][12] = WHITE
    if rnd.random() < 0.4:                           # sunglasses
        rect(7, 11, 10, 12, BLACK); rect(13, 11, 16, 12, BLACK); rect(10, 11, 13, 11, BLACK)
    item = rnd.choice(["none", "coffee", "wrench", "flag", "heart", "star", "book"])
    ic = _hsv(rnd.random(), 0.65, 0.85)
    if item == "coffee": rect(21, 10, 22, 13, WHITE); g[11][23] = WHITE; rect(21, 9, 22, 9, (110, 70, 40))
    elif item == "wrench": rect(21, 7, 21, 13, (150, 150, 160)); rect(20, 6, 22, 6, (150, 150, 160)); g[7][21] = None
    elif item == "flag": rect(21, 5, 21, 13, (90, 60, 40)); rect(22, 5, 23, 8, ic)
    elif item == "heart": rect(21, 9, 23, 10, (220, 50, 80)); g[8][21] = g[8][23] = (220, 50, 80); g[11][22] = (220, 50, 80)
    elif item == "star": rect(22, 7, 22, 11, (245, 200, 50)); rect(20, 9, 24 if W > 24 else 23, 9, (245, 200, 50))
    elif item == "book": rect(20, 10, 23, 13, ic); rect(21, 11, 22, 11, WHITE)
    return g, W, H

BGS = [(255, 214, 165), (189, 224, 254), (205, 240, 197), (255, 200, 221), (221, 207, 255), (255, 236, 153)]   # stronger pastels, readable on light & dark

def avatar(seed=None, size=512):
    """Pixel critter cropped to its bounding box and centered, so it fills Telegram's round avatar."""
    rnd = random.Random(seed); g, W, H = _mascot_grid(rnd); bg = rnd.choice(BGS)
    cells = [(x, y) for y in range(H) for x in range(W) if g[y][x]]
    x0, x1 = min(c[0] for c in cells), max(c[0] for c in cells); y0, y1 = min(c[1] for c in cells), max(c[1] for c in cells)
    span = max(x1 - x0 + 1, y1 - y0 + 1)
    # the critter spans ~78% of the image: the circle crop keeps it whole while it fills the avatar
    cell = int(size * 0.78) // span; ox = (size - (x1 - x0 + 1) * cell) // 2; oy = (size - (y1 - y0 + 1) * cell) // 2
    rows = []
    for py in range(size):
        row = bytearray(); gy = (py - oy) // cell + y0 if py >= oy else -1
        for px in range(size):
            gx = (px - ox) // cell + x0 if px >= ox else -1
            c = g[gy][gx] if x0 <= gx <= x1 and y0 <= gy <= y1 else None
            row += bytes(c if c else bg)
        rows.append(row)
    return _png(size, size, rows)
