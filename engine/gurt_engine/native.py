"""Loads the C++ frame renderer. Picks the AVX2 build when the processor supports it."""
from __future__ import annotations

import ctypes as C
import os
import sys
import threading
from pathlib import Path

import numpy as np

from .color import GradeError

_lib, _lock = None, threading.Lock()
F, P = C.POINTER(C.c_float), C.c_void_p


def _fast() -> bool:
    try:
        from numpy._core._multiarray_umath import __cpu_features__ as f
    except ImportError:
        try:
            from numpy.core._multiarray_umath import __cpu_features__ as f
        except ImportError:
            return False
    return bool(f.get("AVX2") and f.get("FMA3"))


def load():
    global _lib
    with _lock:
        if _lib is None:
            ext, here = ".dll" if sys.platform == "win32" else ".so", Path(__file__).parent
            for name in (["gurt_render_avx2"] if _fast() else []) + ["gurt_render"]:
                try:
                    lib = C.CDLL(str(here / (name + ext)))
                    if lib.gurt_version() != 3:
                        continue
                except OSError:
                    continue
                lib.gurt_new.restype, lib.gurt_new.argtypes, lib.gurt_free.argtypes = P, [C.c_int], [P]
                tail = [F, C.c_int, F, C.c_int, F, C.c_int, C.c_int, F, F]
                lib.gurt_rgb.argtypes = [P, F, F, C.c_int, C.c_int, *tail, C.c_int]
                lib.gurt_yuv.argtypes = [P, P, P, *[C.c_int] * 6, *tail, C.c_uint]
                lib.gurt_rgb.restype = lib.gurt_yuv.restype = None
                lib.which = name
                _lib = lib
                break
            else:
                raise GradeError("The part that renders masks is missing. Reinstall Gurt Color.")
        return _lib


f32 = lambda a: np.ascontiguousarray(a, np.float32)
ptr = lambda a: a.ctypes.data_as(F)


def pack_luts(luts: np.ndarray) -> np.ndarray:
    """rgb to rgb plus padding, which the processor reads four at a time."""
    out = np.zeros((*luts.shape[:-1], 4), np.float32)
    out[..., :3] = luts
    return out


class Renderer:
    def __init__(self, threads: int = 0):
        self.lib = load()
        self.c = self.lib.gurt_new(threads or min(32, os.cpu_count() or 4))

    def close(self):
        if self.c:
            self.lib.gurt_free(self.c)
            self.c = None

    __del__ = close

    @staticmethod
    def _tail(luts4, table, rasters, det, vig):
        k = [f32(luts4), f32(table), f32(rasters), f32(det), f32(vig)]
        L, T, R, D, V = k
        return k, [ptr(L), L.shape[1], ptr(T), len(T), ptr(R), R.shape[2], R.shape[1], ptr(D), ptr(V)]

    def rgb(self, src, luts4, table, rasters, det, vig, trilinear=False) -> np.ndarray:
        src = f32(src)
        out = np.empty_like(src)
        keep, tail = self._tail(luts4, table, rasters, det, vig)
        self.lib.gurt_rgb(self.c, ptr(src), ptr(out), src.shape[1], src.shape[0], *tail, int(trilinear))
        return out

    def yuv(self, src, dst, w, h, in_bytes, in_sub, out_bits, out_sub, luts4, table, rasters, det, vig, seed=0):
        keep, tail = self._tail(luts4, table, rasters, det, vig)
        self.lib.gurt_yuv(self.c, src.ctypes.data, dst.ctypes.data, w, h, in_bytes, in_sub, out_bits, out_sub, *tail, seed & 0xffffffff)
