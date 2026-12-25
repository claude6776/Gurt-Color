"""Makes test footage: drawn riding scenes encoded like I-Log (inverse of the built-in estimate). Synthetic, not camera files."""
import subprocess
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "engine"))
from gurt_engine import color  # noqa: E402
from gurt_engine.video import find_ffmpeg  # noqa: E402

_x = np.linspace(0, 1, 4097)
_a, _k, _m, _g, _q = color._CURVE
_y = _a * _x + (1 - _a - _q) * _g * (1 / (1 + np.exp(-_k * (_x - _m))) - 1 / (1 + np.exp(_k * _m))) + _q * _x * _x
_inv = np.linalg.inv(color._MIX)


def to_ilog(rgb):
    lin = np.clip(rgb, 0, .985) ** color._POWER @ _inv.T
    return np.interp(np.maximum(lin, 0) ** (1 / color._POWER), _y, _x)


def scene(kind, w=1920, h=1080, seed=1):
    """A simple display-referred picture: sky, hills, ground, trail, trees and a bike."""
    rng = np.random.default_rng(seed)
    pal = {"desert": ((.32, .5, .74), (.93, .78, .58), (.52, .36, .33), (.66, .42, .26), (.27, .31, .15)), "forest": ((.6, .68, .74), (.82, .85, .84), (.3, .42, .33), (.36, .44, .22), (.12, .22, .1)),
           "street": ((.42, .56, .76), (.8, .85, .9), (.5, .5, .52), (.36, .36, .37), (.2, .3, .16)), "snow": ((.3, .5, .78), (.85, .9, .96), (.7, .77, .87), (.92, .94, .97), (.14, .24, .2)),
           "night": ((.012, .014, .03), (.03, .03, .05), (.03, .03, .035), (.07, .068, .07), (.02, .03, .02))}[kind]
    sky0, sky1, hill, ground, tree = (np.array(v) for v in pal)
    y, x = np.mgrid[0:h, 0:w] / np.array([h, w]).reshape(2, 1, 1)
    im = sky0 + (sky1 - sky0) * np.clip(y / .5, 0, 1)[..., None]
    ridge = .42 + .05 * np.sin(x * 9 + seed) + .03 * np.sin(x * 23 + seed * 2)
    im = np.where((y > ridge)[..., None], hill * (1.1 - .3 * y[..., None]), im)
    im = np.where((y > .56)[..., None], ground * (1.15 - .5 * (y[..., None] - .56)), im)
    im = np.where(((abs(x - .5) < .04 + (y - .56) * .5) & (y > .56))[..., None], ground * (.75 if kind == "street" else 1.2), im)
    for i in range(26 if kind == "forest" else 10):
        cx, by = rng.random(), .57 + rng.random() * .25
        s = (by - .45) * (1.3 if kind == "forest" else .7)
        if abs(cx - .5) > .14:
            im = np.where(((y < by) & (y > by - s) & (abs(x - cx) < (y - by + s) * .22))[..., None], tree, im)
    for cx in (.455, .545):
        d = np.hypot((x - cx) * w / h, y - .8)
        im = np.where(((d < .055) & (d > .035))[..., None], .05, im)
    im = np.where(((abs(x - .5) < .045) & (abs(y - .74) < .03))[..., None], np.array((.85, .3, .08)) * (.35 if kind == "night" else 1), im)
    im = np.where((np.hypot((x - .5) * w / h, y - .64) < .028)[..., None], np.array((.9, .89, .86)) * (.3 if kind == "night" else 1), im)
    if kind == "night":
        for _ in range(9):
            d = np.hypot((x - rng.random()) * w / h, y - .3 - .2 * rng.random())
            im = im + np.exp(-(d / .02) ** 2)[..., None] * np.array((1, .78, .45)) + np.exp(-(d / .12) ** 2)[..., None] * np.array((.12, .08, .04))
    grain = np.random.default_rng(seed + 9).normal(0, .008, (h, w, 1))
    return np.clip(im + grain, 0, 1)


def shoot(im, stops=0.0, warm=0.0):
    """Change exposure in light, not in code values, and tint the light source."""
    lin = im ** 2.4 * 2.0 ** stops * np.array([1 + warm, 1, 1 - warm])
    return (lin / (1 + np.maximum(lin - .8, 0))) ** (1 / 2.4)


def write(path, frames, fps=30, seconds=3, size="1920x1080", codec=("-c:v", "libx264", "-preset", "veryfast", "-crf", "14")):
    p = subprocess.Popen([find_ffmpeg(), "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", "1920x1080", "-r", str(len(frames) / seconds), "-i", "-", "-f", "lavfi", "-i", "sine=f=220", "-t", str(seconds), "-r", str(fps),
                          "-vf", f"scale={size.replace('x', ':')}:out_color_matrix=bt709:out_range=tv:flags=accurate_rnd+full_chroma_int,format=yuv420p", "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", *codec, "-c:a", "aac", "-shortest", str(path)], stdin=subprocess.PIPE)
    for f in frames:
        p.stdin.write((np.clip(f, 0, 1) * 255 + .5).astype(np.uint8).tobytes())
    p.stdin.close()
    assert p.wait() == 0


RIDE = [("desert", 0, 0), ("desert", -1.1, .05), ("forest", -.6, -.07), ("forest", -1.6, -.05), ("street", .5, .04), ("street", -.4, -.08), ("night", 0, .02), ("night", -.5, .06)]
if __name__ == "__main__":
    out = Path(sys.argv[1] if len(sys.argv) > 1 else ROOT / "data")
    out.mkdir(exist_ok=True)
    for i, (kind, ev, warm) in enumerate(RIDE):
        write(out / f"ride{i + 1}_{kind}.mp4", [to_ilog(shoot(scene(kind, seed=i + 1), ev, warm))] * 2, seconds=2)
    write(out / "desert_4k.mp4", [to_ilog(scene("desert"))] * 2, seconds=2, size="3840x2160")
