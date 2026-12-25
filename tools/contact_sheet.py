"""Renders every look on frames from some clips, to judge them by eye. python tools/contact_sheet.py out.png clip..."""
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine"))
from gurt_engine import color as c, video as v  # noqa: E402
from gurt_engine.analysis import analyse, detect_mode, sample  # noqa: E402

out, *paths = sys.argv[1:]
conv = None
if paths[0].endswith(".cube"):
    conv = c.read_cube(paths.pop(0))
W, cols = 300, []
for p in paths:
    i = v.probe(p)
    fs = [f for _, f in v.grab_many(i, 6)]
    px, m = sample(fs), None
    m = detect_mode(px)
    r = analyse(px, m, conv, frames=len(fs))
    f = v.grab(i, i["seconds"] / 2, W).astype(np.float32) / 255
    cells = [f, c.convert(f, m, conv)]
    for k in c.LOOKS:
        g = {**c.default_grade(m), "look": k["name"], "balance": r["balance"]}
        cells.append(c.apply_lut(c.bake(g, conv), f))
    cols.append(cells)
names = ["As recorded", "Converted only", *(k["name"] for k in c.LOOKS)]
h = cols[0][0].shape[0]
im = Image.new("RGB", (len(cols) * (W + 4) * 3, (h + 4) * -(-len(names) // 3)), (70, 70, 70))
d = ImageDraw.Draw(im)
for ci, cells in enumerate(cols):
    for n, a in enumerate(cells):
        x, y = ((n % 3) * len(cols) + ci) * (W + 4), (n // 3) * (h + 4)
        im.paste(Image.fromarray((a[:h] * 255).astype(np.uint8)), (x, y))
        if ci == 0:
            d.rectangle((x, y, x + 110, y + 13), fill=(0, 0, 0))
            d.text((x + 3, y + 1), names[n], fill=(255, 255, 255))
im.save(out)
