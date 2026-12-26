"""Finds things to grade on their own: your bike and arms, other riders, people and vehicles. Runs on this PC only.

Two small open models, loaded on first use. `find` labels a whole frame. `outline` traces whatever was clicked on. Both
make mistakes, so what they return is an ordinary mask the user can paint on. Without them, every other mask still works.
"""
from __future__ import annotations

import threading
from pathlib import Path

import numpy as np

from .color import GradeError

HERE = Path(__file__).parent / "models"
NAMES = {2: "bicycle", 6: "bus", 7: "car", 14: "motorcycle", 15: "person"}
RIDE = (2, 14)
_s, _lock = {}, threading.Lock()


def available() -> bool:
    return (HERE / "subjects.onnx").exists() and (HERE / "outline.onnx").exists()


def _session(name):
    with _lock:
        if name not in _s:
            try:
                import onnxruntime as ort
                ort.set_default_logger_severity(3)
                o = ort.SessionOptions()
                o.intra_op_num_threads = max(2, min(8, (__import__("os").cpu_count() or 4) - 2))
                # both files hold 8-bit integer weights, which run faster on the processor than through DirectML
                _s[name] = ort.InferenceSession(str(HERE / f"{name}.onnx"), o, providers=["CPUExecutionProvider"])
            except Exception as e:
                raise GradeError("The subject finder isn't available. You can still draw or paint a mask.") from e
        return _s[name]


def _labels(rgb: np.ndarray) -> np.ndarray:
    """uint8 converted frame in, probability per class at 1/2 scale out."""
    import cv2
    h, w = rgb.shape[:2]
    W, H = (928, max(128, round(928 * h / w / 32) * 32)) if w >= h else (max(128, round(928 * w / h / 32) * 32), 928)
    x = ((cv2.resize(rgb, (W, H), interpolation=cv2.INTER_AREA).astype(np.float32) / 255 - [.485, .456, .406]) / [.229, .224, .225]).transpose(2, 0, 1)[None].astype(np.float32)
    z = _session("subjects").run(["out"], {"input": x})[0][0][:, ::2, ::2]
    z = np.exp(z - z.max(0))
    return z / z.sum(0)


def find(rgb: np.ndarray) -> list[dict]:
    """Subjects in a frame, biggest first. Each has a soft picture of where it is."""
    import cv2
    p = _labels(rgb)
    h, w = p.shape[1:]
    ride, person, car = p[2] + p[14], p[15], p[6] + p[7]
    out = []

    def add(name, kind, soft, core):
        area = float(core.mean())
        ys, xs = np.nonzero(core)
        sure = float(soft[core].mean())
        out.append({"name": name, "kind": kind, "area": round(area, 4), "sure": round(sure, 2), "box": [round(float(v), 4) for v in (xs.min() / w, ys.min() / h, (xs.max() + 1) / w, (ys.max() + 1) / h)],
                    "center": [round(float(xs.mean() / w), 4), round(float(ys.mean() / h), 4)], "mask": core.astype(np.float32)})

    # a bike and whoever is on it belong together, so the light on them matches
    both = np.clip(ride + person, 0, 1)
    on = cv2.morphologyEx((both > .5).astype(np.uint8), cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (max(3, w // 60), max(3, w // 60))))
    n, lab, st, _ = cv2.connectedComponentsWithStats(on)
    own = np.zeros((h, w), bool)
    for i in range(1, n):
        core = lab == i
        low, big = (st[i, 1] + st[i, 3]) / h, st[i, 4] / (w * h)
        if (low >= .97 and big > .015) or (low > .72 and big > .035 and st[i, 1] > .12 * h):
            own |= core  # reaches the bottom edge, or is big and low: it's the one being ridden
    if own.mean() > .03 and ride[own].max() > .5:
        own = _whole(own, h, w)
        add("My bike and me", "own", both, own)
    for i in range(1, n):
        core = lab == i
        if core.mean() < .0008 or (own & core).sum() > .3 * core.sum() or both[core].mean() < .6:
            continue
        r, q = float((ride[core] > .5).mean()), float((person[core] > .5).mean())
        add("Rider" if r > .15 and q > .12 else "Motorcycle" if r > q else "Person", "other", both, core)
    n, lab, st, _ = cv2.connectedComponentsWithStats((car > .55).astype(np.uint8))
    for i in range(1, n):
        core = lab == i
        fill = st[i, 4] / max(1, st[i, 2] * st[i, 3])
        if st[i, 4] > .0012 * w * h and fill > .42 and car[core].mean() > .78 and not (own & core).sum() > .2 * core.sum():
            add("Vehicle", "other", car, core)
    out.sort(key=lambda s: (s["kind"] != "own", -s["area"]))
    return out[:8]


def _whole(own, h, w):
    """The model misses parts of a bike seen from the saddle, such as a bright tank. Close the shape and run it to the bottom edge."""
    import cv2
    k = max(5, w // 14) | 1
    pad = cv2.copyMakeBorder(own.astype(np.uint8), k, k, k, k, cv2.BORDER_CONSTANT)
    pad[h + k:, :] = pad[h + k - 1]
    m = cv2.morphologyEx(pad, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k)))[k:-k, k:-k] > 0
    a, b = None, None
    for y in range(int(h * .55), h):  # between the arms is always bike, and it never narrows much toward the camera
        x = np.nonzero(m[y])[0]
        if len(x):
            a, b = (x[0], x[-1]) if a is None else (min(x[0], a + 1), max(x[-1], b - 1))
        if a is not None:
            m[y, a:b + 1] = True
    return m


def outline(rgb: np.ndarray, points: list[dict]) -> np.ndarray:
    """Trace the thing under the clicks. points: [{x, y, add}] in 0..1; add=False means "not this"."""
    import cv2
    pts = [p for p in points if 0 <= p["x"] <= 1 and 0 <= p["y"] <= 1][-6:]
    if not any(p.get("add", True) for p in pts):
        raise GradeError("Click on the thing you want first.")
    h, w = rgb.shape[:2]
    x = cv2.resize(rgb, (1024, 1024), interpolation=cv2.INTER_AREA).astype(np.float32).transpose(2, 0, 1)[None] / 255
    c, l = np.zeros((1, 1, 6, 2), np.float32), -np.ones((1, 1, 6), np.float32)
    for i, p in enumerate(pts):
        c[0, 0, i], l[0, 0, i] = (p["x"] * 1024, p["y"] * 1024), 1 if p.get("add", True) else 0
    m, q = _session("outline").run(["output_masks", "iou_predictions"], {"batched_images": x, "batched_point_coords": c, "batched_point_labels": l})
    m, q = m[0, 0] > 0, q[0, 0].copy()
    for i in range(len(m)):  # must agree with the clicks, and "everything" is not an answer
        for p in pts:
            hit = m[i, min(1023, int(p["y"] * 1024)), min(1023, int(p["x"] * 1024))]
            q[i] -= .5 * (hit != p.get("add", True))
        q[i] -= .6 * (m[i].mean() > .7) + .6 * (m[i].mean() < .0002)
    i = int(q.argmax())
    if q[i] < .05:
        raise GradeError("Couldn't trace that. Click nearer its middle, or paint it with the brush.")
    a = m[i].astype(np.uint8)
    n, lab, st, _ = cv2.connectedComponentsWithStats(a)
    keep = {int(lab[min(1023, int(p["y"] * 1024)), min(1023, int(p["x"] * 1024))]) for p in pts if p.get("add", True)} - {0}
    a = np.isin(lab, [j for j in range(1, n) if j in keep or st[j, 4] > .08 * a.sum()]) if keep else a > 0
    return cv2.resize(a.astype(np.float32), (w, h), interpolation=cv2.INTER_AREA)
