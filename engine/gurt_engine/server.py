"""JSON-lines service on stdin/stdout. Only the desktop app talks to it; there is no network port.

Request:  {"id": 1, "cmd": "lut", "args": {...}}
Reply:    {"id": 1, "ok": {...}}  or  {"id": 1, "error": "message for the user"}
Events:   {"event": "export" | "scan" | "direct" | "proxy", ...}
"""
from __future__ import annotations

import base64
import hashlib
import json
import logging
import logging.handlers
import os
import platform
import re
import sys
import threading
import time
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

from . import __version__, layers, quality, reference, resolve, scenes, spatial, subjects, track, video
from .analysis import analyse, detect_mode, sample
from .color import BY_NAME, LOOKS, TWEAKS, GradeError, apply_lut, bake, banding_risk, effective_balance, read_cube, write_cube
from .director import direct
from .plan import Plan, clean_cuts, clean_segments
from .profiles import PROFILES
from .library import Library, atomic_text, load_json
from .projects import Projects, back_up_app_data
from .scene import load_provider, scan_safe
from .spatial import clean_grade
from .storage import Storage
from .tracks import Tracks, summary

SLOW = {"open", "frame", "meta", "scan", "scan_all", "direct", "reference", "list", "relink", "find_lut", "diagnostics", "proxy", "hello", "cubes", "raster", "subjects", "outline", "span", "check", "storage", "storage_set", "storage_clear", "still", "reference_clip", "apply_look", "send_resolve"}
HEAVY = {"scan_all", "direct", "proxy", "track", "horizon", "scenes"}
CLIPS_IN_MEMORY = 400  # sampled pixels only, about 150 KB each
JOBS = ("track", "horizon", "scenes")
ANALYSIS = 4  # raise when the sampling changes, so old cache files are ignored
log = logging.getLogger("gurt")
b64 = lambda a: base64.b64encode(a.tobytes()).decode()


def data_dir() -> Path:
    base = os.environ.get("GURT_DATA") or (os.path.join(os.environ["APPDATA"], "Gurt Color") if os.environ.get("APPDATA") else os.path.expanduser("~/.gurt-color"))
    p = Path(base)
    p.mkdir(parents=True, exist_ok=True)
    return p


class Engine:
    def __init__(self, send=lambda m: None, provider=None):
        self.send, self.dir = send, data_dir()
        back_up_app_data(self.dir)
        self.cache = self.dir / "cache"
        self.cache.mkdir(exist_ok=True)
        self.storage, self.tracks = Storage(self.dir), Tracks(self.dir)
        self.library, self.projects = Library(self.dir), Projects(self.dir, self.tracks)
        self.stop_job, self.renderer, self._rlock = {k: threading.Event() for k in JOBS}, None, threading.Lock()
        self.clips: OrderedDict[str, dict] = OrderedDict()
        self.lock, self.busy = threading.Lock(), {}
        self._provider, self._plock = provider, threading.Lock()
        self.conv, self.conv_note = None, ""
        self.queue: list[dict] = []
        self.qlock, self.worker, self.next_id = threading.Lock(), None, 1
        self.stop_scan, self.stop_proxy = threading.Event(), threading.Event()
        p = self.dir / "conversion.cube"
        if p.exists():
            try:
                self.conv = read_cube(p)
            except GradeError:
                self.conv_note = "Your saved Insta360 LUT is damaged. Add it again."

    # ---- helpers ----
    @property
    def provider(self):
        with self._plock:
            if self._provider is None:
                self._provider = load_provider()
            return self._provider

    @staticmethod
    def key(path) -> str:
        s = os.stat(path)
        return hashlib.sha1(f"{ANALYSIS}|{path}|{s.st_size}|{s.st_mtime_ns}".encode("utf-8", "surrogatepass")).hexdigest()[:20]

    def clip(self, path) -> dict:
        """Facts, sampled pixels and a small picture for a clip. Cached in memory and on disk until the file changes."""
        path = str(Path(path))
        try:
            key = self.key(path)
        except OSError:
            raise GradeError(f"{Path(path).name} isn't there anymore.")
        with self.lock:
            c = self.clips.get(path)
            if c and c["key"] == key:
                self.clips.move_to_end(path)
                return c
            gate = self.busy.setdefault(path, threading.Lock())
        with gate:  # two requests for one clip shouldn't both decode it
            with self.lock:
                c = self.clips.get(path)
                if c and c["key"] == key:
                    return c
            c = self._load(path, key)
            with self.lock:
                self.clips[path] = c
                while len(self.clips) > CLIPS_IN_MEMORY:
                    self.clips.popitem(last=False)
            return c

    def _load(self, path, key):
        file = self.cache / f"{key}.npz"
        try:
            with np.load(file, allow_pickle=False) as z:
                info = json.loads(str(z["info"]))
                return {"key": key, "info": info, "px": z["px"].astype(np.float32) / 255, "count": int(z["count"]), "thumb": z["thumb"], "mid": z["mid"]}
        except Exception:
            pass  # not cached yet, or unreadable
        info = video.probe(path)
        info["size"] = os.path.getsize(path)
        if info["hdr"]:
            z = np.zeros((2, 2, 3), np.uint8)
            return {"key": key, "info": info, "px": None, "count": 0, "thumb": z, "mid": z}
        frames = [f for _, f in video.grab_many(info)]
        mid = frames[len(frames) // 2]
        k = max(1, mid.shape[1] // 200)
        c = {"key": key, "info": info, "px": sample(frames), "count": len(frames), "thumb": np.ascontiguousarray(mid[::k, ::k]), "mid": mid}
        try:
            tmp = self.cache / f"{key}.{threading.get_ident()}.part.npz"
            np.savez_compressed(tmp, info=json.dumps(info), px=np.round(c["px"] * 255).astype(np.uint8), count=c["count"], thumb=c["thumb"], mid=mid)
            os.replace(tmp, file)
        except OSError:
            log.warning("couldn't cache the scan of a clip")
        return c

    def usable(self, path):
        c = self.clip(path)
        if c["info"]["hdr"]:
            raise GradeError(f"{c['info']['name']} is HDR. Gurt Color only handles normal and I-Log footage.")
        return c

    def bake(self, g, size=33):
        return bake(g, self.conv, size, self.library.lut(g))

    def read(self, c, mode, scan=False):
        """Analyse a clip. The scene model runs once per clip and its answer is kept."""
        key = (mode, scan, id(self.conv))
        if key in c.setdefault("reads", {}):
            return c["reads"][key]
        extra, seen, by = {}, [], "color measurements"
        if scan:
            r0 = analyse(c["px"], mode, self.conv, frames=c["count"])
            g = clean_grade({"mode": mode, "balance": r0["balance"]})
            r = scan_safe(self.provider, (apply_lut(bake(g, self.conv, 17), c["mid"].astype(np.float32) / 255) * 255).astype(np.uint8))
            extra, seen, by = r["extra"], r["seen"], self.provider.name
        c["reads"][key] = {**analyse(c["px"], mode, self.conv, extra, c["count"]), "seen": seen, "by": by}
        return c["reads"][key]

    @staticmethod
    def mode_of(c, mode):
        return mode if mode in ("log", "std") else detect_mode(c["px"])

    # ---- app ----
    def do_hello(self):
        root = Path(os.environ.get("ProgramFiles", r"C:\Program Files"))
        common = Path(os.environ.get("CommonProgramFiles", str(root / "Common Files")))
        return {"version": __version__, "looks": [{"name": k["name"], "text": k["text"], "cat": k["cat"], "layers": k.get("layers"), "variants": {n: v["text"] for n, v in k.get("variants", {}).items()}} for k in LOOKS], "tweaks": TWEAKS,
                "detail": spatial.DETAIL, "vignette": spatial.VIGNETTE, "subjects": subjects.available(), "storage": self.storage.state(), "profiles": PROFILES, "conversion": self.conv is not None, "note": self.conv_note,
                "resolve": (root / "Blackmagic Design/DaVinci Resolve/Resolve.exe").exists(), "plugin": (common / "OFX/Plugins/GurtColor.ofx.bundle").exists(),
                "library": self.library.state(), "recent": self.projects.recent(), "last": self.projects.last(), "history": load_json(self.dir / "exports.json", [])[-60:]}

    def after_hello(self):
        self.send({"event": "proxy_dir", "dir": str(self.storage.dir)})
        self.storage.tidy()

    def do_bye(self):
        self.projects.closed()
        return {}

    def do_diagnostics(self):
        enc = {f"{f} {d}-bit": pick for f, d in (("h264", 8), ("h265", 8), ("h265", 10)) for pick in [" / ".join(video.pick_encoder(f, d))]}
        rows = [f"Gurt Color {__version__}", f"Windows: {platform.platform()}", f"CPU: {platform.processor()} ({os.cpu_count()} threads)", f"Scene model: {self.provider.name}",
                "I-Log conversion: " + ("Insta360 LUT" if self.conv is not None else "built-in estimate"), *(f"{k}: {v}" for k, v in enc.items()),
                "FFmpeg: " + video._run(["-version"]).stdout.decode("utf-8", "replace").splitlines()[0], f"Data folder: {self.dir}"]
        return {"text": "\n".join(rows), "log": str(self.dir / "logs"), "encoders": enc}

    # ---- clips ----
    def do_list(self, paths):
        out, ok, bad = [], video.VIDEO | video.IMAGE, 0
        for p in map(Path, paths):
            if p.is_dir():
                try:
                    out += sorted((f for f in p.iterdir() if f.suffix.lower() in ok and not f.name.startswith(".") and f.is_file()), key=lambda f: f.name.lower())
                except OSError:
                    bad += 1
            elif p.suffix.lower() in ok:
                out.append(p)
            else:
                bad += 1
        return {"files": [str(p) for p in dict.fromkeys(out)][:1000], "skipped": bad}

    def do_meta(self, path):
        """What the clip list shows, without a full-size frame."""
        c = self.usable(path)
        mode = detect_mode(c["px"])
        t = c["thumb"]
        return {"info": c["info"], "mode": mode, "read": self.read(c, mode), "start": self.start(self.read(c, mode), mode), "thumb": {"w": t.shape[1], "h": t.shape[0], "rgb": b64(t)}}

    @staticmethod
    def start(r, mode):
        """What a new clip looks like when it arrives: finished, when there's a layered look made for this kind of place."""
        name = r["ranked"][0]
        if not BY_NAME[name].get("layers"):
            return None
        return layers.apply_look(clean_grade({"mode": mode, "balance": r["balance"]}), name, layers.variant_for(BY_NAME[name], r["tags"], r.get("shade", 0)))

    def do_open(self, path, width=1280):
        r = self.do_meta(path)
        return {**r, "frame": self.do_frame(path, r["info"]["seconds"] / 2, width), "proxy": self._proxy_ready(path)}

    def do_frame(self, path, t, width=1280):
        c = self.usable(path)
        f = video.grab(c["info"], min(float(t), max(0, c["info"]["seconds"] - .05)), int(width))
        return {"t": float(t), "w": f.shape[1], "h": f.shape[0], "rgb": b64(f)}

    def do_scan(self, path, mode=None):
        c = self.usable(path)
        m = self.mode_of(c, mode)
        return {**self.read(c, m, True), "mode": m}

    # ---- live preview ----
    def do_lut(self, grade, n=33):
        g, n = clean_grade(grade), 17 if n == 17 else 33
        lut = self.bake(g, n)
        return {"n": n, "lut": b64(lut), "banding": banding_risk(lut)}

    def do_cubes(self, grade, exposures=None):
        """Everything the preview needs to draw a grade: the global LUT, one per mask, and the same again for light smoothing."""
        g = clean_grade(grade)
        es = [0.0] if not g["adapt"] else [float(e) for e in (exposures or (-18, -9, 0, 9, 18))][:5]
        look = self.library.lut(g)
        sets = [spatial.luts_for(g, self.conv, look, 33, e) for e in es]
        return {"n": 33, "exposures": es, "masks": [m["id"] for m in spatial.active_masks(g)], "luts": b64(np.stack(sets).astype(np.float32)), "banding": banding_risk(sets[len(es) // 2][0])}

    def do_raster(self, mask, aspect):
        a = spatial.draw_raster(spatial.clean_mask(mask), float(aspect))
        return {"w": a.shape[1], "h": a.shape[0], "data": b64(np.round(a * 255).astype(np.uint8))}

    def do_still(self, path, t, grade, cuts=None, curve=None, width=1280):
        """A finished frame, drawn by the export renderer."""
        c = self.usable(path)
        f = video.grab(c["info"], min(float(t), max(0, c["info"]["seconds"] - .05)), int(width))
        o = np.round(self._draw(c["info"], f, grade, cuts, curve, float(t)) * 255).astype(np.uint8)
        return {"t": float(t), "w": o.shape[1], "h": o.shape[0], "rgb": b64(o)}

    def _plan(self, info, grade, cuts=None, curve=None, size=33):
        g, cuts = clean_grade(grade), clean_cuts(cuts)
        return Plan(g, cuts, conv=self.conv, lut_of=self.library.lut, tracks=self.tracks.for_grades([g] + [c["grade"] for c in cuts]), curve=self.tracks.get(curve), aspect=info["width"] / info["height"], size=size)

    def _draw(self, info, frame, grade, cuts, curve, t):
        from .native import Renderer
        p = self._plan(info, grade, cuts, curve)
        with self._rlock:
            self.renderer = self.renderer or Renderer(4)
            return self.renderer.rgb(frame.astype(np.float32) / 255, *p.at(t))

    def do_apply_look(self, grade, name, variant=None, path=None, span=None):
        """Switch look, bringing its layers. Picks the version for this light unless one is given."""
        g = clean_grade(grade)
        if name not in BY_NAME:
            raise GradeError("That look isn't there anymore.")
        if variant is None and path:
            c = self.usable(path)
            r = self.do_span(path, [span], g["mode"])["reads"][0] if span else self.read(c, g["mode"])
            variant = layers.variant_for(BY_NAME[name], r["tags"], r.get("shade", 0))
        return {"grade": layers.apply_look(g, name, variant), "variant": variant}

    # ---- subjects, tracking, scenes ----
    def _view(self, path, t, mode, width=960):
        """A frame as a person would see it, for the finders."""
        c = self.usable(path)
        f = video.grab(c["info"], min(float(t), max(0, c["info"]["seconds"] - .05)), width).astype(np.float32) / 255
        return np.round(apply_lut(bake(clean_grade({"mode": mode}), self.conv, 33), f) * 255).astype(np.uint8)

    def do_subjects(self, path, t, mode="log"):
        found = subjects.find(self._view(path, t, mode))
        return {"found": [{**{k: v for k, v in s.items() if k != "mask"}, "bitmap": spatial.pack_bitmap(self._small(s["mask"]))} for s in found]}

    def do_outline(self, path, t, points, mode="log"):
        a = subjects.outline(self._view(path, t, mode), points)
        ys, xs = np.nonzero(a > .5)
        if not len(xs):
            raise GradeError("Couldn't trace that. Try clicking nearer its middle.")
        return {"bitmap": spatial.pack_bitmap(self._small(a)), "center": [float(xs.mean() / a.shape[1]), float(ys.mean() / a.shape[0])], "area": float((a > .5).mean())}

    @staticmethod
    def _small(a):
        import cv2
        h = spatial.RASTER_H
        return np.clip(cv2.resize(a, (max(16, round(h * a.shape[1] / a.shape[0])), h), interpolation=cv2.INTER_AREA), 0, 1)

    def _quick(self, info):
        """The camera's small copy, when it truly matches, reads many times faster than 4K."""
        return video.camera_preview(info) or info

    def _job(self, kind, path):
        self.stop_job[kind].set()
        self.stop_job[kind] = stop = threading.Event()
        last = [0.0]

        def tell(x):
            if time.monotonic() - last[0] > .15:
                last[0] = time.monotonic()
                self.send({"event": "job", "kind": kind, "path": path, "progress": x})
        return stop, tell

    def do_track(self, path, mask, start, end):
        c, m = self.usable(path), spatial.clean_mask(mask)
        info = c["info"]
        if not info["seconds"]:
            raise GradeError("A still has nothing to track.")
        stop, tell = self._job("track", path)
        aspect = info["width"] / info["height"]
        if m["kind"] in spatial.RASTERS:
            region = spatial.draw_raster({**m, "feather": 0}, aspect)
        else:
            w, h = spatial.raster_size(aspect)
            X, Y = np.meshgrid((np.arange(w) + .5) / h, (np.arange(h) + .5) / h)
            r = np.zeros(20)
            r[:10] = 0, m["x"] * aspect, m["y"], 1, np.radians(m["rot"]), m["w"], m["h"], 2 if m["kind"] == "ellipse" else 10, .02, 1
            region = spatial.mask_weight(r, None, np.zeros((h, w, 3)), X, Y, aspect).astype(np.float32)
        tr = track.track_region(self._quick(info), region, m["t"], float(start), float(end), progress=tell, cancel=stop)
        if tr.pop("stopped"):
            return {"stopped": True}
        return {"track": self.tracks.add(**tr), **summary(tr)}

    def do_horizon(self, path, start, end, mode="log"):
        info = self.usable(path)["info"]
        stop, tell = self._job("horizon", path)
        tr = track.track_horizon(self._quick(info), float(start), float(end) or info["seconds"], progress=tell, cancel=stop, std=mode == "std") if info["seconds"] else self._still_horizon(info, mode)
        if tr.pop("stopped"):
            return {"stopped": True}
        return {"track": self.tracks.add(**tr), **summary(tr)}

    @staticmethod
    def _still_horizon(info, mode):
        c, a, thr, conf = track.read_horizon(video.grab(info, 0, 256), .2 if mode == "std" else .1)
        return {"t": np.array([0.0]), "m": np.array([[c, a, thr, 0]]), "c": np.array([conf]), "stopped": False}

    def do_track_get(self, id):
        tr = self.tracks.get(id)
        if tr is None:
            return {"missing": True}
        return {"n": len(tr["t"]), **{k: b64(v.astype(np.float32)) for k, v in tr.items()}, **(summary(tr) if "c" in tr else {})}

    def do_scenes(self, path, mode="log", sensitivity=50):
        """Look for changes in light and place. Suggests boundaries and measures the slow light curve."""
        info = self.usable(path)["info"]
        if info["seconds"] < 8:
            return {"found": [], "curve": None}
        stop, tell = self._job("scenes", path)
        quick = self._quick(info)
        r = scenes.read(quick, self.conv, mode, progress=tell, cancel=stop)
        if r["stopped"]:
            return {"stopped": True}
        found = scenes.confirm_cuts(quick, scenes.find(r, float(sensitivity)))
        edges = [0.0, *[x["t"] for x in found], info["seconds"] + 1]
        c = scenes.adapt_curve(r, list(zip(edges, edges[1:])))
        return {"found": found, "curve": self.tracks.add(**c), "swing": round(float(np.ptp(c["e"])), 1), "seconds": info["seconds"]}

    def do_stop_job(self, kind=None):
        for k in JOBS:
            if kind in (None, k):
                self.stop_job[k].set()
        return {}

    def do_span(self, path, spans, mode="log"):
        """Read parts of a clip on their own, so each scene gets its own exposure and color fixes."""
        c = self.usable(path)
        out = []
        for a, b in spans[:200]:
            a, b = float(a), min(float(b), c["info"]["seconds"])
            n = max(3, min(10, int((b - a) / 3)))
            px = []
            for i in range(n):
                try:
                    px.append(video.grab(c["info"], a + (b - a) * (i + .5) / n, 480))
                except GradeError:
                    continue
            if not px:
                raise GradeError("Couldn't read part of that clip.")
            out.append(analyse(sample(px), mode, self.conv, frames=len(px)))
        return {"reads": out}

    # ---- quality ----
    def do_check(self, clips):
        """Look over finished frames of every clip and scene."""
        rows, out = [], {}
        for x in clips:
            try:
                c = self.usable(x["path"])
                info, cuts = c["info"], clean_cuts(x.get("cuts"))
                edges = [0.0, *[k["t"] for k in cuts], info["seconds"]]
                for i, g in enumerate([clean_grade(x["grade"])] + [k["grade"] for k in cuts]):
                    a, b = edges[i], edges[i + 1]
                    ts = [0.0] if not info["seconds"] else [a + (b - a) * f for f in ((.2, .5, .8) if b - a > 2 else (.5,))]
                    raw = [video.grab(info, t, 320) for t in ts]
                    done = [quality.picture(self._draw(info, f, x["grade"], x.get("cuts"), x.get("curve"), t)) for f, t in zip(raw, ts)]
                    plain = [quality.picture(apply_lut(bake(clean_grade({"mode": g["mode"]}), self.conv, 17), f.astype(np.float32) / 255)) for f in raw]
                    p, light = quality.average(done), (x.get("light") or "day")
                    key = [x["path"], i]
                    rows.append({"key": key, "light": light, "p": p})
                    out[(x["path"], i)] = quality.warnings(p, quality.average(plain), g, self.bake(g), self.tracks.for_grades([g]), self.tracks.get(x.get("curve")), light == "night")
            except GradeError as e:
                out[(x["path"], 0)] = [{"id": "read", "text": str(e)}]
        odd = quality.outliers(rows)
        for o in odd:
            out[tuple(o["key"])].append({"id": "odd", "text": o["text"]})
        return {"rows": [{"path": k[0], "scene": k[1], "flags": v} for k, v in out.items()], "odd": len(odd)}

    # ---- storage ----
    def do_storage(self):
        return self.storage.state()

    def do_storage_set(self, **k):
        r = self.storage.change(**k)
        self.send({"event": "proxy_dir", "dir": r["where"]})
        return r

    def do_storage_clear(self):
        return self.storage.clear()

    def do_thumbs(self, grade):
        """One small LUT per look, on this clip's own corrections, for the look browser."""
        g = clean_grade(grade)
        base = {k: g[k] for k in ("mode", "balance", "match", "fix", "trim")}
        luts, plain = {}, {k: v[2] for k, v in TWEAKS.items()}
        for id, look in [(k["name"], {"look": k["name"], "tweaks": plain}) for k in LOOKS] + [(i["id"], i) for i in self.library.items]:
            try:
                luts[id] = b64(self.bake(clean_grade({**base, **{k: look.get(k) for k in ("look", "custom", "lut", "tweaks")}}), 17))
            except GradeError:
                continue  # a look whose LUT is gone just shows without a picture
        return {"n": 17, "luts": luts}

    def _reference_px(self, image):
        info = video.probe(image)
        return sample([video.grab(info, info["seconds"] / 2, 480)], 20000)

    def do_reference(self, path, image, grade, t=None):
        info = video.probe(image)
        return self._match(path, grade, t, video.grab(info, info["seconds"] / 2, 480).astype(np.float32) / 255)

    def do_reference_clip(self, path, grade, other, other_t, other_grade, other_cuts=None, t=None):
        """Match another clip or scene as it looks graded."""
        c = self.usable(other)
        f = video.grab(c["info"], float(other_t), 480)
        return self._match(path, grade, t, self._draw(c["info"], f, other_grade, other_cuts, None, float(other_t)))

    def _match(self, path, grade, t, ref):
        c, g = self.usable(path), clean_grade(grade)
        tags = self.read(c, g["mode"])
        r = reference.fit(c["px"], ref.reshape(-1, 3), g["mode"], effective_balance(g), self.conv, tags=tags["tags"], shade=tags.get("shade", 0))
        q = layers.apply_look(g, r["look"], layers.variant_for(BY_NAME[r["look"]], tags["tags"], tags.get("shade", 0)))
        q = clean_grade({**q, "tweaks": r["tweaks"]})
        f = video.grab(c["info"], c["info"]["seconds"] / 2 if t is None else float(t), 480).astype(np.float32) / 255
        area = {} if q["layers"] else reference.regions(apply_lut(self.bake(q), f), ref, g["mode"], f)  # a layered look has its own sky and edges
        if area.get("vignette"):
            r["notes"].append("Darkened the edges")
        if area.get("sky"):
            r["notes"].append("Adjusted the sky on its own")
        return {**r, "grade": q, "regions": area}

    # ---- Gurt Director ----
    def do_scan_all(self, paths):
        """Scan a session. Results arrive as events, so the review screen fills in as it goes."""
        self.stop_scan = stop = threading.Event()
        done, failed = 0, 0

        def one(p):
            nonlocal done, failed
            if stop.is_set():
                return
            try:
                c = self.usable(p)
                m = detect_mode(c["px"])
                r = self.read(c, m, True)
                t = c["thumb"]
                msg = {"info": c["info"], "mode": m, "read": r, "start": self.start(r, m), "thumb": {"w": t.shape[1], "h": t.shape[0], "rgb": b64(t)}}
            except GradeError as e:
                failed += 1
                msg = {"error": str(e)}
            except Exception:
                log.exception("scan failed")
                failed += 1
                msg = {"error": "Something went wrong reading this clip."}
            done += 1
            self.send({"event": "scan", "path": p, "done": done, "total": len(paths), **msg})
        with ThreadPoolExecutor(2) as pool:
            list(pool.map(one, paths))
        return {"done": done, "failed": failed, "stopped": stop.is_set()}

    def do_stop_scan(self):
        self.stop_scan.set()
        return {}

    def do_direct(self, clips, how, look=None, image=None, ref_clip=None):
        rows = []
        for x in clips:
            c = self.usable(x["path"])
            m = self.mode_of(c, x.get("mode"))
            rows.append({"path": x["path"], "px": c["px"][:: max(1, len(c["px"]) // 12000)], "mode": m, "read": self.read(c, m, True), "grade": x.get("grade"), "locked": bool(x.get("locked"))})
        if not rows:
            raise GradeError("Add some clips first.")
        if how == "image" and not image:
            raise GradeError("Choose a reference picture first.")
        if how == "clip" and not any(r["path"] == ref_clip and r["grade"] for r in rows):
            raise GradeError("Choose a graded clip to match first.")
        if how == "exact" and not look:
            raise GradeError("Choose a grade to copy first.")
        last = [0.0]

        def step(i, n):
            if time.monotonic() - last[0] > .15 or i == n:
                last[0] = time.monotonic()
                self.send({"event": "direct", "done": i, "total": n})
        return direct(rows, how, conv=self.conv, look=look, ref=self._reference_px(image) if how == "image" else None, ref_clip=ref_clip, luts=self.library.lut, step=step)

    # ---- looks ----
    def do_look_add(self, name, grade):
        self.library.add(name, clean_grade(grade))
        return self.library.state()

    def do_look_change(self, id, **k):
        self.library.change(id, **{a: k[a] for a in ("name", "remove", "copy", "favorite") if a in k})
        return self.library.state()

    def do_look_import(self, path):
        x = self.library.import_file(path)
        return {**self.library.state(), "added": x}

    def do_look_export(self, id, out):
        self.library.export_file(id, out)
        return {}

    # ---- projects ----
    def do_project_save(self, path, data):
        return self.projects.save(path, data)

    def do_project_open(self, path):
        return self.projects.open(path)

    def do_autosave(self, data, path=None):
        self.projects.autosave(data, path)
        return {}

    def do_relink(self, missing, folder):
        return self.projects.relink(missing, folder)

    # ---- I-Log conversion, LUT out, Resolve ----
    def do_find_lut(self):
        """Look for Insta360's own LUT in the usual places, so nobody has to dig for it."""
        home, best = Path.home(), None
        for base in ("Downloads", "Desktop", "Documents"):
            root = home / base
            for at, dirs, files in os.walk(root):
                if len(Path(at).relative_to(root).parts) >= 3:
                    dirs[:] = []
                dirs[:] = [d for d in dirs if not d.startswith((".", "__MACOSX", "node_modules"))]
                for f in files:
                    if re.search(r"ace.?pro.?2.*i-?log.*\.cube$", f, re.I) and not f.startswith("._"):
                        best = best or os.path.join(at, f)
            if best:
                break
        return {"path": best}

    def do_set_conversion(self, path):
        lut = read_cube(path)
        n = lut.shape[0]
        d = np.arange(n)
        if np.ptp(lut) < .2 or np.any(np.diff(lut[d, d, d] @ [.2126, .7152, .0722]) < -.02):
            raise GradeError("That LUT doesn't look like an I-Log conversion.")
        write_cube(self.dir / "conversion.cube", lut, "I-Log conversion")
        self.conv, self.conv_note = lut, ""
        return {"conversion": True}

    def do_clear_conversion(self):
        (self.dir / "conversion.cube").unlink(missing_ok=True)
        self.conv = None
        return {"conversion": False}

    def do_export_lut(self, grade, out, title="Gurt Color"):
        out = Path(out)
        if out.suffix.lower() != ".cube":
            out = out.with_name(out.name + ".cube")
        try:
            write_cube(out, self.bake(clean_grade(grade)), title)
        except OSError as e:
            raise GradeError("Couldn't save the LUT there. Try another folder.") from e
        return {"path": str(out), "left_out": spatial.effects(clean_grade(grade))}

    def do_send_resolve(self, grade, path=None, start=0, scenes=0):
        """Hand the grade to the plugin: plain numbers, plus a file with mask shapes and motion. Its "Load from Gurt Color" button reads both."""
        g = clean_grade(grade)
        if g["look"] == "LUT":
            raise GradeError("Looks made from a LUT can't be sent as sliders. Use Save LUT and load that in Resolve instead.")
        b, k = effective_balance(g), g["custom"]
        t = dict(g["tweaks"])
        for n, v in g["trim"].items():
            t[n] = min(max(t[n] + v, -50), 50)
        info = self.usable(path)["info"] if path else {"seconds": 0, "width": 16, "height": 9}
        areas, gone = resolve.write(self.dir / "resolve", g, info["seconds"], info["width"] / info["height"], self.tracks.for_grades([g]))
        if g["adapt"]:
            gone.append("light smoothing")
        if scenes:
            gone.append("the clip's other scenes, so split it in Resolve and send each one")
        d, v = g["detail"], g["vignette"]
        rows = {"version": 3, "look": g["look"], "footage": 1 if g["mode"] == "std" else 0, **t, "balBlack": b["lift"], **dict(zip(("balRed", "balGreen", "balBlue"), b["gain"])), "balGamma": b["gamma"],
                "dDetail": d["detail"] * d["on"], "dTexture": d["texture"] * d["on"], "dSharpen": d["sharpen"] * d["on"], "dHigh": d["highlights"], "dShadow": d["shadows"], "dNoise": d["noise"],
                "vAmount": v["amount"] * v["on"], "vX": v["x"], "vY": v["y"], "vRadius": v["radius"], "vFeather": v["feather"], "vAspect": v["aspect"], "vRound": v["round"], "vHigh": v["highlights"], "vShadow": v["shadows"],
                "areaFile": areas, "areaStart": float(start)}
        if k:
            rows |= {f"c{part}{ch}": k[part.lower()][i] for part in ("Lift", "Gamma", "Gain") for i, ch in enumerate("RGB")} | {"cCon": k["con"], "cSat": k["sat"]}
        atomic_text(self.dir / "resolve_grade.txt", "".join(f"{a}={v:.6f}\n" if isinstance(v, float) else f"{a}={v}\n" for a, v in rows.items()))
        return {"left_out": gone, "masks": bool(areas)}

    # ---- playback copies ----
    def _proxy_file(self, path, height):
        return self.storage.dir / f"{self.key(path)}-{height}.mp4"

    def _proxy_ready(self, path):
        for h in (1080, 720, 540):
            f = self._proxy_file(path, h)
            if f.exists():
                self.storage.play(f.name)
                return {"file": f.name, "height": h}
        return None

    def do_proxy(self, path, height=720):
        c, f = self.usable(path), self._proxy_file(path, int(height))
        if not c["info"]["seconds"]:
            raise GradeError("Stills don't play.")
        self.send({"event": "proxy_dir", "dir": str(self.storage.dir)})
        if not f.exists():
            self.stop_proxy.set()  # only the clip on screen matters
            self.stop_proxy = stop = threading.Event()
            last = [0.0]

            def tell(x):
                if time.monotonic() - last[0] > .2:
                    last[0] = time.monotonic()
                    self.send({"event": "proxy", "path": path, "progress": x})
            try:
                low = video.camera_preview(c["info"])
                self.storage.room_for(os.path.getsize(low["path"]) if low else c["info"]["seconds"] * (video.proxy_bits(int(height)) + 128_000) / 8)
                if not (low and video.copy_preview(low, f)):
                    video.make_proxy(low or c["info"], f, int(height), tell, stop)
            except video.Cancelled:
                return {"stopped": True}
        self.storage.play(f.name)
        self.storage.tidy()
        return {"file": f.name, "height": int(height)}

    def do_stop_proxy(self):
        self.stop_proxy.set()
        return {}

    # ---- export queue ----
    def do_export(self, jobs, out, fmt="h265", height=0, quality="small", mbps=0, depth=8):
        if fmt not in ("h265", "h264", "prores") or quality not in ("small", "balanced", "best", "custom") or not jobs:
            raise GradeError("Nothing to export.")
        if not Path(out).is_dir():
            raise GradeError("That export folder doesn't exist.")
        opts = {"out": out, "fmt": fmt, "height": int(height), "quality": quality, "mbps": float(mbps or 0), "depth": int(depth)}
        rows = []
        with self.qlock:
            for j in jobs:
                raw = j.get("how") == "raw"
                g = None if raw else clean_grade(j.get("grade"))
                parts = [x for x in clean_segments(j.get("segments")) if x["on"]] or [None]
                for n, part in enumerate(parts, 1):
                    extra = {"cuts": [] if raw else clean_cuts(j.get("cuts")), "curve": j.get("curve"), "span": (part["a"], part["b"]) if part else None, "part": (part["name"] or f"part {n}") if part else ""}
                    q = {**extra, "id": self.next_id, "path": j["path"], "raw": raw, "grade": g, "look": "Ungraded" if raw else str(j.get("label") or g["look"])[:60], "cancel": threading.Event(), **opts}
                    self.next_id += 1
                    self.queue.append(q)
                    rows.append({"id": q["id"], "path": q["path"], "look": q["look"], "part": q["part"], "effects": self._effects(q)})
            if not (self.worker and self.worker.is_alive()):
                self.worker = threading.Thread(target=self._work, daemon=True)
                self.worker.start()
        return {"rows": rows}

    @staticmethod
    def _effects(q):
        if q["raw"]:
            return []
        all = [e for g in [q["grade"], *[c["grade"] for c in q["cuts"]]] for e in spatial.effects(g)]
        return list(dict.fromkeys(["color grade", *([f"{len(q['cuts']) + 1} scenes"] if q["cuts"] else []), *all]))

    def _work(self):
        done = failed = 0
        while True:
            with self.qlock:
                if not self.queue:
                    self.worker = None
                    self.send({"event": "export_end", "done": done, "failed": failed})
                    return
                q = self.queue[0]
            tell = lambda state, **k: self.send({"event": "export", "id": q["id"], "path": q["path"], "state": state, **k})
            began, state = time.time(), "failed"
            try:
                if q["cancel"].is_set():
                    raise video.Cancelled()
                tell("running", progress=0)
                last = [0.0]

                def progress(f):
                    if f - last[0] >= .004:
                        last[0] = f
                        tell("running", progress=f, elapsed=time.time() - began)
                info = self.usable(q["path"])["info"]
                if q["raw"] and info["image"]:
                    raise GradeError("Stills already open in Resolve.")
                plan = None if q["raw"] else self._plan(info, q["grade"], q["cuts"], q["curve"])
                simple = plan is not None and plan.simple
                plan = None if info["image"] and simple else plan
                name = ("for Resolve" if q["raw"] else "graded") + (f" {q['part']}" if q["part"] else "")
                go = lambda plan: video.export(info, None if q["raw"] or plan else self.bake(q["grade"]), q["out"], suffix=name, plan=plan, span=q["span"], progress=progress, cancel=q["cancel"],
                                               **{k: q[k] for k in ("fmt", "height", "quality", "mbps", "depth")})
                try:
                    r = go(plan)
                except GradeError as e:
                    if not (plan and simple) or "full" in str(e):
                        raise
                    log.warning("new renderer failed, using FFmpeg for the color: %s", e)  # a single LUT doesn't need it
                    last[0], r = 0.0, go(None)
                spent = time.time() - began
                done, state = done + 1, "done"
                rec = {"out": r["path"], "name": info["name"], "look": q["look"], "encoder": r["encoder"], "bytes": r["bytes"], "seconds": round(spent, 1), "speed": round(((q["span"][1] - q["span"][0]) if q["span"] else info["seconds"]) / max(spent, .01), 2), "effects": self._effects(q), "when": time.strftime("%Y-%m-%d %H:%M"), "note": r["note"]}
                log.info("exported %s fmt=%s encoder=%s speed=%.2fx", Path(r["path"]).suffix, q["fmt"], r["encoder"], rec["speed"])
                atomic_text(self.dir / "exports.json", json.dumps([*load_json(self.dir / "exports.json", []), rec][-200:]))
                tell("done", progress=1, **rec)
            except video.Cancelled:
                tell("cancelled")
            except GradeError as e:
                failed += 1
                log.warning("export failed: %s", e)
                tell("failed", error=str(e))
            except Exception:
                failed += 1
                log.exception("export failed")
                tell("failed", error="Something went wrong with this clip.")
            with self.qlock:
                self.queue.pop(0)

    def do_cancel(self, id=None):
        with self.qlock:
            for q in self.queue:
                if id is None or q["id"] == id:
                    q["cancel"].set()
        return {}

    def handle(self, msg: dict) -> dict:
        i = msg.get("id") if isinstance(msg, dict) else None
        try:
            fn = getattr(self, "do_" + str(msg["cmd"]), None)
            if not fn:
                raise GradeError("Unknown command.")
            return {"id": i, "ok": fn(**msg.get("args", {}))}
        except GradeError as e:
            return {"id": i, "error": str(e)}
        except Exception:
            log.exception("command failed: %s", msg.get("cmd") if isinstance(msg, dict) else "?")
            return {"id": i, "error": "Something went wrong in the color engine."}


def main():
    out, wl = sys.stdout.buffer, threading.Lock()
    sys.stdout = sys.stderr  # stray prints must not corrupt the protocol
    folder = data_dir() / "logs"
    folder.mkdir(exist_ok=True)
    h = logging.handlers.RotatingFileHandler(folder / "engine.log", maxBytes=1_000_000, backupCount=3, encoding="utf-8")
    logging.basicConfig(level=logging.INFO, handlers=[h, logging.StreamHandler(sys.stderr)], format="%(asctime)s %(levelname)s %(message)s")
    log.info("engine %s started", __version__)

    def send(m):
        with wl:
            out.write(json.dumps(m, separators=(",", ":")).encode() + b"\n")
            out.flush()
    e, pool, heavy = Engine(send), ThreadPoolExecutor(4), ThreadPoolExecutor(3)
    pool.submit(e.after_hello)
    for line in sys.stdin.buffer:
        if line.strip():
            try:
                msg = json.loads(line)
            except ValueError:
                continue
            cmd = msg.get("cmd") if isinstance(msg, dict) else None
            if cmd in HEAVY:
                heavy.submit(lambda m=msg: send(e.handle(m)))
            elif cmd in SLOW:
                pool.submit(lambda m=msg: send(e.handle(m)))  # sliders stay live while a clip loads
            else:
                send(e.handle(msg))
    e.do_stop_scan()  # the app closed: stop FFmpeg and clean up its partial files
    e.stop_proxy.set()
    e.do_stop_job()
    e.do_cancel()
    pool.shutdown(wait=False, cancel_futures=True)
    heavy.shutdown(wait=False, cancel_futures=True)
    if e.worker:
        e.worker.join(8)


if __name__ == "__main__":
    main()
