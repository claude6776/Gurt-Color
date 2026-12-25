"""Scene recognition behind one small interface, fully offline.

The bundled MobileNetV2 knows 1000 everyday objects, not lighting, so it only nudges the pixel
statistics in analysis.py. If it can't load, StatsOnly takes over and grading still works.
"""
from __future__ import annotations

from pathlib import Path
from typing import Protocol

import numpy as np

MODEL = Path(__file__).parent / "scene.onnx"
# ImageNet class number -> (plain name, scene tag, weight)
CLASSES = {970: ("mountains", "snow", .4), 795: ("skiing", "snow", 1), 802: ("snowmobile", "snow", 1), 803: ("snowplow", "snow", 1),
           978: ("coast", "sky", 1), 975: ("lakeside", "sky", 1), 977: ("sandbar", "sky", .8), 973: ("coral reef", "sky", 1), 976: ("headland", "sky", .7),
           979: ("valley", "green", .7), 580: ("greenhouse", "green", 1), 972: ("cliffs", "dirt", .7), 671: ("mountain bike", "dirt", .8),
           665: ("motorcycle", "road", .5), 670: ("scooter", "road", .6), 919: ("street sign", "road", 1), 920: ("traffic light", "road", 1),
           829: ("streetcar", "road", 1), 751: ("race car", "road", 1), 468: ("taxi", "road", 1), 609: ("jeep", "dirt", .7),
           762: ("restaurant", "indoor", 1), 624: ("library", "indoor", 1), 846: ("lamp", "indoor", 1), 619: ("lampshade", "indoor", 1), 518: ("rider's helmet", "road", .2)}


class SceneProvider(Protocol):
    name: str

    def scan(self, rgb: np.ndarray) -> dict:
        """uint8 converted frame in; {"extra": {tag: weight}, "seen": [names]} out."""


class StatsOnly:
    name = "pixel statistics"

    def scan(self, rgb):
        return {"extra": {}, "seen": []}


class OnnxScene:
    def __init__(self, model=MODEL):
        import onnxruntime as ort
        ort.set_default_logger_severity(3)
        have = ort.get_available_providers()
        want = [p for p in ("DmlExecutionProvider", "CPUExecutionProvider") if p in have]
        opt = ort.SessionOptions()
        opt.intra_op_num_threads = 4
        opt.enable_mem_pattern = False  # DirectML requires this
        try:
            self.s = ort.InferenceSession(str(model), opt, providers=want)
            self._run(np.zeros((1, 3, 224, 224), np.float32))
        except Exception:  # a GPU driver problem must not cost the feature
            self.s = ort.InferenceSession(str(model), opt, providers=["CPUExecutionProvider"])
        self.name = "scene model on " + ("GPU (DirectML)" if self.s.get_providers()[0].startswith("Dml") else "CPU")

    def _run(self, x):
        return self.s.run(None, {self.s.get_inputs()[0].name: x})[0][0]

    def scan(self, rgb):
        h, w = rgb.shape[:2]
        n, out = min(h, w), np.zeros(1000)
        idx = ((np.arange(224) + .5) * n / 224).astype(int)
        for x0 in {0, (w - n) // 2, w - n}:  # left, middle and right squares cover a wide frame
            crop = rgb[(h - n) // 2 + idx][:, x0 + idx].astype(np.float32) / 255
            x = ((crop - [.485, .456, .406]) / [.229, .224, .225]).transpose(2, 0, 1)[None].astype(np.float32)
            z = self._run(x)
            e = np.exp(z - z.max())
            out = np.maximum(out, e / e.sum())
        extra, seen = {}, []
        for i, (name, tag, weight) in CLASSES.items():
            if out[i] > .12:
                extra[tag] = min(.8, extra.get(tag, 0) + float(out[i]) * weight)
                seen.append((float(out[i]), name))
        return {"extra": extra, "seen": [n for _, n in sorted(seen, reverse=True)][:3]}


def load_provider(model=MODEL) -> SceneProvider:
    try:
        return OnnxScene(model)
    except Exception:
        return StatsOnly()


def scan_safe(provider: SceneProvider, rgb) -> dict:
    try:
        return provider.scan(rgb)
    except Exception:
        return StatsOnly().scan(rgb)
