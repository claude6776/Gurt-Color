"""Hands masks and their motion to the Resolve effect.

The effect draws masks with the same code exports use (native/gurt_core.h) and bakes each mask's color from its own live
sliders, so moving Exposure in Resolve still moves the masks with it. This file only carries shapes and motion.
"""
from __future__ import annotations

import struct
import uuid
from pathlib import Path

import numpy as np

from .spatial import RASTERS, active_masks, numbers, raster_pack

ORDER = ("exposure", "warmth", "tint", "contrast", "saturation", "highlights", "shadows", "whites", "blacks", "detail")
RATE, LIMIT = 30.0, 8
MOVES = [1, 2, 3, 4, 9, 14]  # center, size, turn, opacity, sky brightness


def write(folder: Path, g: dict, seconds: float, aspect: float, tracks: dict) -> tuple[str, list[str]]:
    """Save the mask file for one grade. Returns its name, or an empty one when there is nothing to carry, and what was left out."""
    masks, gone = active_masks(g), []
    if len(masks) > LIMIT:
        gone.append(f"{len(masks) - LIMIT} masks past the first {LIMIT}")
    lead = next((m for m in g["masks"] if m["id"] == g["vignette"]["follow"]), None)
    if not masks and not lead:
        return "", gone
    masks = masks[:LIMIT]
    moving = any(m["track"] or m["keys"] for m in [*masks, *([lead] if lead else [])])
    T = np.arange(0, max(seconds, 0) + 1 / RATE, 1 / RATE) if moving and seconds else np.zeros(1)
    first, _, v0 = numbers({**g, "vignette": {**g["vignette"], "follow": None}}, 0, aspect, tracks)
    rows, shift = np.zeros((len(T), len(masks), len(MOVES)), np.float32), np.zeros((len(T), 2), np.float32)
    for i, t in enumerate(T):
        table, _, vig = numbers(g, float(t), aspect, tracks)
        rows[i] = table[:len(masks)][:, MOVES]
        shift[i] = vig[1:3] - v0[1:3]
    rows[:, :, 3] = np.unwrap(rows[:, :, 3], axis=0)
    count = sum(m["kind"] in RASTERS for m in masks)
    pics = np.round(raster_pack(g, aspect)[:count] * 255).astype(np.uint8)
    h, w = pics.shape[1:] if count else (0, 0)
    name = uuid.uuid4().hex[:12]
    folder.mkdir(parents=True, exist_ok=True)
    with open(folder / f"{name}.part", "wb") as f:
        f.write(b"GURTFX3\n" + struct.pack("<iiiiiff", len(masks), count, w, h, len(T), RATE, aspect))
        for m, r in zip(masks, first):
            f.write(r.astype("<f4").tobytes() + np.array([m["adj"][k] for k in ORDER], "<f4").tobytes())
        f.write(rows.astype("<f4").tobytes() + shift.astype("<f4").tobytes() + pics.tobytes())
    (folder / f"{name}.part").replace(folder / f"{name}.gurtfx")
    return name, gone
