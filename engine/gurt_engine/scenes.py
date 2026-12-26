"""Where the light or place changes inside a clip, and a gentle exposure curve for slow changes.

Everything is measured from small frames read in one quick pass. Boundaries are suggestions the user accepts, moves or
removes. A short dip, such as passing under a bridge, isn't a new scene.
"""
from __future__ import annotations

import numpy as np

from .color import LUMA, convert
from .track import stream

RATE, W = 4, 64
MIN_SCENE = 6.0


def read(info, conv, mode, *, start=0.0, end=None, progress=lambda f: None, cancel=None) -> dict:
    """Per-sample measurements: brightness in stops, color balance, colorfulness, how even the light is, and a small histogram."""
    end = info["seconds"] if end is None else min(end, info["seconds"])
    rate = RATE if end - start < 1200 else 2
    T, V, H = [], [], []
    for t, f in stream(info, start, end, rate, W, cancel):
        c = convert(f.reshape(-1, 3).astype(np.float32) / 255, mode, conv)
        y = c @ LUMA
        q = np.quantile(y, [.1, .25, .5, .75, .9])
        mid = c[(y > q[0]) & (y < q[4])]
        m = mid.mean(0) if len(mid) else c.mean(0)
        T.append(t)
        V.append([np.log2(max(float(y[(y >= q[1]) & (y <= q[3])].mean()), .004)) * 2.2, (m[0] - m[2]) / max(m.mean(), .02), (m[1] - (m[0] + m[2]) / 2) / max(m.mean(), .02), float(np.ptp(c, axis=1).mean()), float(q[4] - q[0]), float(q[2])])
        h = np.concatenate([np.histogramdd(p, bins=(4, 4, 4), range=((0, 1),) * 3)[0].ravel() for p in np.array_split(c, 2)])
        H.append(h / max(h.sum(), 1))
        progress(min(.99, (t - start) / max(end - start, .1)))
    return {"t": np.array(T), "v": np.array(V).reshape(-1, 6), "h": np.array(H), "stopped": bool(cancel and cancel.is_set())}


def _median(a, r):
    r = min(r, max(0, len(a) - 1))
    return np.stack([np.median(np.lib.stride_tricks.sliding_window_view(np.pad(a[:, i], r, mode="edge"), 2 * r + 1), 1) for i in range(a.shape[1])], 1) if r else a


SCALE = np.array([1.0, .45, .30, .16, .35, .30])  # how big a difference in each measurement is clearly visible


def find(r: dict, sensitivity=50.0) -> list[dict]:
    """Suggested boundaries: [{t, kind: cut | light, why, blend, strength}]."""
    T, V, H = r["t"], r["v"], r["h"]
    if len(T) < 8:
        return []
    step = float(np.median(np.diff(T)))
    need = 1.35 * 2 ** ((50 - sensitivity) / 50)
    out = []
    # cuts: one frame unlike the last, while its neighbors on each side agree with each other
    d = np.abs(np.diff(H, axis=0)).sum(1) / 2
    base = np.median(d) + 1e-3
    for i in range(1, len(d) - 1):
        if d[i] > .42 and d[i] > 4.5 * base and d[i] == d[max(0, i - 3): i + 4].max() and np.median(d[max(0, i - 4): i]) < .5 * d[i] and np.median(d[i + 1: i + 5]) < .5 * d[i]:
            a, b = H[max(0, i - 5): i + 1].mean(0), H[i + 1: i + 7].mean(0)
            if np.abs(a - b).sum() / 2 > .38:  # it stays different, so not a flash
                out.append({"t": float((T[i] + T[i + 1]) / 2), "kind": "cut", "why": "The shot changes", "blend": 0.0, "strength": round(float(d[i]), 2)})
    # lasting changes in light: compare the time before with the time after. A sudden big change shows within seconds,
    # a smaller one only counts when it lasts, because heads turn and shadows pass all the time.
    S = _median(V, max(1, int(round(.8 / step)))) / SCALE
    for seconds, noise, bar in ((5, 1.3, 1.0), (22, .45, .56)):
        n = max(2, int(round(seconds / step)))
        if len(T) <= 2 * n + 2:
            continue
        C = np.zeros(len(T))
        for i in range(n, len(T) - n):
            a, b = S[i - n: i], S[i: i + n]
            ma, mb = np.median(a, 0), np.median(b, 0)
            spread = np.median(np.abs(a - ma), 0) + np.median(np.abs(b - mb), 0)
            C[i] = float(np.linalg.norm(np.maximum(0, np.abs(mb - ma) - noise * spread)))
        for i in np.argsort(-C):
            if C[i] < need * bar:
                break
            if all(abs(T[i] - x["t"]) > max(MIN_SCENE, seconds) for x in out):
                v = np.median(V[i: i + n], 0) - np.median(V[i - n: i], 0)
                k = int(np.argmax(np.abs(v / SCALE)))
                why = ("It gets brighter" if v[0] > 0 else "It gets darker") if k in (0, 5) else ("The light turns warmer" if v[1] > 0 else "The light turns cooler") if k == 1 else "The place changes" if k in (2, 3) else "The light gets harsher" if v[4] > 0 else "The light gets softer"
                out.append({"t": float(T[i]), "kind": "light", "why": why, "blend": 1.6 if seconds < 10 else 2.5, "strength": round(float(C[i]), 2)})
    out.sort(key=lambda x: x["t"])
    keep = []
    for x in out:  # drop crowding, strongest first
        if keep and x["t"] - keep[-1]["t"] < MIN_SCENE and x["kind"] != "cut":
            continue
        keep.append(x)
    return keep[:60]


def confirm_cuts(info, found: list[dict]) -> list[dict]:
    """A real cut happens between two frames. A fast head turn is spread over many, so check at full speed."""
    out = []
    for x in found:
        if x["kind"] == "cut":
            f = [cv.reshape(-1, 3).astype(np.float32) for _, cv in stream(info, max(0, x["t"] - .45), x["t"] + .45, 60, 48)]
            d = np.array([np.abs(a - b).mean() for a, b in zip(f, f[1:])]) if len(f) > 6 else np.zeros(1)
            k = int(d.argmax())
            rest = np.delete(d, range(max(0, k - 1), min(len(d), k + 2)))
            if len(rest) < 3 or d[k] < 9 or d[k] < 3.2 * np.quantile(rest, .85) + 2:
                continue
            x = {**x, "t": round(max(0, x["t"] - .45) + (k + 1) / min(60, info["fps"] or 60), 3)}
        out.append(x)
    return out


def adapt_curve(r: dict, spans: list[tuple[float, float]]) -> dict:
    """How far exposure wanders from each scene's own middle, very slowly, as a correction in slider units.

    Fast changes, such as sky swinging into view, are the picture moving rather than the light, so they're ignored.
    Half of what's left is kept as well: real changes in light should still be seen.
    """
    T, y = r["t"], r["v"][:, 0].copy()
    step = float(np.median(np.diff(T))) if len(T) > 1 else .25
    y = _median(y[:, None], max(1, int(round(2.5 / step))))[:, 0]
    out = np.zeros(len(T))
    s = max(1.0, 4.0 / step)
    for a, b in spans:
        k = np.nonzero((T >= a) & (T < b))[0]
        if len(k) < 12:
            continue
        z = y[k]
        g = np.exp(-.5 * (np.arange(-int(3 * s), int(3 * s) + 1) / s) ** 2)
        p = np.pad(z, len(g) // 2, mode="edge")
        z = np.convolve(p, g / g.sum(), "valid")[: len(k)]
        off = np.median(z) - z
        out[k] = np.clip(np.sign(off) * np.maximum(0, np.abs(off) - .15) * 13, -18, 18)
    keep = slice(None, None, max(1, int(round(.5 / step))))
    return {"t": T[keep], "e": out[keep]}


def flicker(e: np.ndarray, t: np.ndarray) -> float:
    """Fastest change of a correction, in slider units per second. Above about 6 is visible as pumping."""
    return float(np.abs(np.diff(e) / np.maximum(np.diff(t), 1e-3)).max()) if len(e) > 1 else 0.0
