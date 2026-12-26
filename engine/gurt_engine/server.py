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

from . import __version__, video
from .analysis import analyse, detect_mode, match_reference, sample
from .color import LOOKS, TWEAKS, GradeError, apply_lut, bake, banding_risk, clean_grade, effective_balance, read_cube, write_cube
from .director import direct
from .library import Library, atomic_text, load_json
from .projects import Projects
from .scene import load_provider, scan_safe

SLOW = {"open", "frame", "meta", "scan", "scan_all", "direct", "reference", "list", "relink", "find_lut", "diagnostics", "proxy", "hello"}
CLIPS_IN_MEMORY = 400  # sampled pixels only, about 150 KB each
PROXY_LIMIT = 8e9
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
        self.cache, self.proxies = self.dir / "cache", self.dir / "cache/proxy"
        self.proxies.mkdir(parents=True, exist_ok=True)
        self.library, self.projects = Library(self.dir), Projects(self.dir)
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
        return {"version": __version__, "looks": [{"name": k["name"], "text": k["text"], "cat": k["cat"]} for k in LOOKS], "tweaks": TWEAKS, "conversion": self.conv is not None, "note": self.conv_note,
                "resolve": (root / "Blackmagic Design/DaVinci Resolve/Resolve.exe").exists(), "plugin": (common / "OFX/Plugins/GurtColor.ofx.bundle").exists(),
                "library": self.library.state(), "recent": self.projects.recent(), "last": self.projects.last(), "history": load_json(self.dir / "exports.json", [])[-60:]}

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
        return {"info": c["info"], "mode": mode, "read": self.read(c, mode), "thumb": {"w": t.shape[1], "h": t.shape[0], "rgb": b64(t)}}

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

    def do_reference(self, path, image, grade):
        c, g = self.usable(path), clean_grade(grade)
        return {"custom": match_reference(c["px"], self._reference_px(image), g["mode"], effective_balance(g), self.conv)}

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
                msg = {"info": c["info"], "mode": m, "read": r, "thumb": {"w": t.shape[1], "h": t.shape[0], "rgb": b64(t)}}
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
        return {"path": str(out)}

    def do_send_resolve(self, grade):
        """Hand the grade to the plugin as plain numbers. Its "Load from Gurt Color" button reads this file."""
        g = clean_grade(grade)
        if g["look"] == "LUT":
            raise GradeError("Looks made from a LUT can't be sent as sliders. Use Save LUT and load that in Resolve instead.")
        b, k = effective_balance(g), g["custom"]
        t = dict(g["tweaks"])
        for n, v in g["trim"].items():
            t[n] = min(max(t[n] + v, -50), 50)
        rows = {"version": 2, "look": g["look"], "footage": 1 if g["mode"] == "std" else 0, **t, "balBlack": b["lift"], **dict(zip(("balRed", "balGreen", "balBlue"), b["gain"])), "balGamma": b["gamma"]}
        if k:
            rows |= {f"c{part}{ch}": k[part.lower()][i] for part in ("Lift", "Gamma", "Gain") for i, ch in enumerate("RGB")} | {"cCon": k["con"], "cSat": k["sat"]}
        atomic_text(self.dir / "resolve_grade.txt", "".join(f"{a}={v:.6f}\n" if isinstance(v, float) else f"{a}={v}\n" for a, v in rows.items()))
        return {}

    # ---- playback copies ----
    def _proxy_file(self, path, height):
        return self.proxies / f"{self.key(path)}-{height}.mp4"

    def _proxy_ready(self, path):
        for h in (1080, 720, 540):
            f = self._proxy_file(path, h)
            if f.exists():
                os.utime(f)
                return {"file": f.name, "height": h}
        return None

    def do_proxy(self, path, height=720):
        c, f = self.usable(path), self._proxy_file(path, int(height))
        if not c["info"]["seconds"]:
            raise GradeError("Stills don't play.")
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
                if not (low and video.copy_preview(low, f)):
                    video.make_proxy(low or c["info"], f, int(height), tell, stop)
            except video.Cancelled:
                return {"stopped": True}
            old = sorted(self.proxies.glob("*.mp4"), key=lambda p: p.stat().st_mtime)
            while len(old) > 1 and sum(p.stat().st_size for p in old) > PROXY_LIMIT:
                old.pop(0).unlink(missing_ok=True)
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
                q = {"id": self.next_id, "path": j["path"], "raw": raw, "grade": g, "look": "Ungraded" if raw else str(j.get("label") or g["look"])[:60], "cancel": threading.Event(), **opts}
                self.next_id += 1
                self.queue.append(q)
                rows.append({"id": q["id"], "path": q["path"], "look": q["look"]})
            if not (self.worker and self.worker.is_alive()):
                self.worker = threading.Thread(target=self._work, daemon=True)
                self.worker.start()
        return {"rows": rows}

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
                r = video.export(info, None if q["raw"] else self.bake(q["grade"]), q["out"], suffix="for Resolve" if q["raw"] else "graded", progress=progress, cancel=q["cancel"],
                                 **{k: q[k] for k in ("fmt", "height", "quality", "mbps", "depth")})
                spent = time.time() - began
                done, state = done + 1, "done"
                rec = {"out": r["path"], "name": info["name"], "look": q["look"], "encoder": r["encoder"], "bytes": r["bytes"], "seconds": round(spent, 1), "speed": round(info["seconds"] / max(spent, .01), 2), "when": time.strftime("%Y-%m-%d %H:%M"), "note": r["note"]}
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
    e, pool, heavy = Engine(send), ThreadPoolExecutor(4), ThreadPoolExecutor(2)
    for line in sys.stdin.buffer:
        if line.strip():
            try:
                msg = json.loads(line)
            except ValueError:
                continue
            cmd = msg.get("cmd") if isinstance(msg, dict) else None
            if cmd in ("scan_all", "direct", "proxy"):
                heavy.submit(lambda m=msg: send(e.handle(m)))
            elif cmd in SLOW:
                pool.submit(lambda m=msg: send(e.handle(m)))  # sliders stay live while a clip loads
            else:
                send(e.handle(msg))
    e.do_stop_scan()  # the app closed: stop FFmpeg and clean up its partial files
    e.stop_proxy.set()
    e.do_cancel()
    pool.shutdown(wait=False, cancel_futures=True)
    heavy.shutdown(wait=False, cancel_futures=True)
    if e.worker:
        e.worker.join(8)


if __name__ == "__main__":
    main()
