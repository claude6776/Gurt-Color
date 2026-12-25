"""JSON-lines service on stdin/stdout. Only the desktop app talks to it; there is no network port.

Request:  {"id": 1, "cmd": "lut", "args": {...}}
Reply:    {"id": 1, "ok": {...}}  or  {"id": 1, "error": "message for the user"}
Events:   {"event": "export", ...}
"""
from __future__ import annotations

import base64
import json
import os
import sys
import threading
import traceback
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

from . import __version__, video
from .analysis import analyse, detect_mode, match_reference, sample
from .color import LOOKS, TWEAKS, GradeError, apply_lut, bake, banding_risk, clean_grade, convert, params, read_cube, write_cube
from .scene import StatsOnly, load_provider, scan_safe

CLIP_CACHE = 12
SLOW = {"open", "frame", "scan", "reference", "list"}
b64 = lambda a: base64.b64encode(a.tobytes()).decode()


def data_dir() -> Path:
    base = os.environ.get("GURT_DATA") or (os.path.join(os.environ["APPDATA"], "Gurt Color") if os.environ.get("APPDATA") else os.path.expanduser("~/.gurt-color"))
    p = Path(base)
    p.mkdir(parents=True, exist_ok=True)
    return p


def atomic_text(path: Path, text: str):
    tmp = path.with_name(path.name + ".part")
    tmp.write_text(text, "utf-8", newline="\n")
    os.replace(tmp, path)


class Engine:
    def __init__(self, send=lambda m: None, provider=None):
        self.send, self.dir = send, data_dir()
        self.clips: OrderedDict[str, dict] = OrderedDict()
        self.lock = threading.Lock()
        self._provider, self._plock = provider, threading.Lock()
        self.conv, self.conv_note = None, ""
        self.cancel, self.job = threading.Event(), None
        p = self.dir / "conversion.cube"
        if p.exists():
            try:
                self.conv = read_cube(p)
            except GradeError:
                self.conv_note = "Your saved Insta360 LUT is damaged. Add it again."

    # -- helpers --
    @property
    def provider(self):
        with self._plock:
            if self._provider is None:
                self._provider = load_provider()
            return self._provider

    def clip(self, path) -> dict:
        path = str(Path(path))
        try:
            stamp = os.stat(path).st_mtime_ns
        except OSError:
            stamp = 0
        with self.lock:
            c = self.clips.get(path)
            if c and c["stamp"] == stamp:
                self.clips.move_to_end(path)
                return c
        info = video.probe(path)
        frames = [] if info["hdr"] else video.grab_many(info)
        c = {"info": info, "frames": frames, "px": sample([f for _, f in frames]) if frames else None, "stamp": stamp}
        with self.lock:
            self.clips[path] = c
            while len(self.clips) > CLIP_CACHE:
                self.clips.popitem(last=False)
        return c

    def usable(self, path):
        c = self.clip(path)
        if c["info"]["hdr"]:
            raise GradeError(f"{c['info']['name']} is HDR. Gurt Color only handles normal and I-Log footage.")
        return c

    def grade_for(self, path, grade, how):
        """how: same = this exact grade, match = same look but matched per clip, auto = best look too."""
        g = clean_grade(grade)
        if how == "same":
            return g
        c = self.usable(path)
        g["mode"] = detect_mode(c["px"])
        r = self.read(c, g["mode"], how == "auto")
        g["balance"] = r["balance"]
        if how == "auto":
            g["look"], g["custom"] = r["ranked"][0], None
        return g

    def read(self, c, mode, scan):
        extra, seen, by = {}, [], "pixel statistics"
        if scan:
            mid = c["frames"][len(c["frames"]) // 2][1]
            small = mid[::2, ::2] if mid.shape[0] > 480 else mid
            r0 = analyse(c["px"], mode, self.conv)
            g = clean_grade({"mode": mode, "balance": r0["balance"]})
            r = scan_safe(self.provider, (apply_lut(bake(g, self.conv, 17), small.astype(np.float32) / 255) * 255).astype(np.uint8))
            extra, seen, by = r["extra"], r["seen"], self.provider.name
        return {**analyse(c["px"], mode, self.conv, extra), "seen": seen, "by": by}

    # -- commands --
    def do_hello(self):
        root = Path(os.environ.get("ProgramFiles", r"C:\Program Files"))
        common = Path(os.environ.get("CommonProgramFiles", str(root / "Common Files")))
        return {"version": __version__, "looks": [{"name": k["name"], "text": k["text"]} for k in LOOKS], "tweaks": TWEAKS, "conversion": self.conv is not None, "note": self.conv_note,
                "resolve": (root / "Blackmagic Design/DaVinci Resolve/Resolve.exe").exists(), "plugin": (common / "OFX/Plugins/GurtColor.ofx.bundle").exists(), "videoTypes": sorted(video.VIDEO | video.IMAGE)}

    def do_list(self, paths):
        out, ok = [], video.VIDEO | video.IMAGE
        for p in map(Path, paths):
            if p.is_dir():
                try:
                    out += sorted((f for f in p.iterdir() if f.suffix.lower() in ok and not f.name.startswith(".") and f.is_file()), key=lambda f: f.name.lower())
                except OSError:
                    pass
            elif p.suffix.lower() in ok:
                out.append(p)
        return {"files": [str(p) for p in dict.fromkeys(out)][:500], "skipped": max(0, len(paths) - len(out)) if not any(Path(p).is_dir() for p in paths) else 0}

    def do_open(self, path):
        c = self.usable(path)
        mode = detect_mode(c["px"])
        return {"info": c["info"], "mode": mode, **self.read(c, mode, False),
                "frames": [{"t": t, "w": f.shape[1], "h": f.shape[0], "rgb": b64(f)} for t, f in c["frames"]]}

    def do_frame(self, path, t):
        c = self.usable(path)
        f = video.grab(c["info"], min(float(t), max(0, c["info"]["seconds"] - .05)))
        return {"t": t, "w": f.shape[1], "h": f.shape[0], "rgb": b64(f)}

    def do_scan(self, path, mode):
        return self.read(self.usable(path), "std" if mode == "std" else "log", True)

    def do_lut(self, grade):
        lut = bake(clean_grade(grade), self.conv)
        return {"n": 33, "lut": b64(lut), "banding": banding_risk(lut)}

    def do_thumbs(self, grade):
        """One small LUT per look at default sliders, for the look cards."""
        g = clean_grade(grade)
        base = {"mode": g["mode"], "balance": g["balance"], "match": g["match"]}
        names = [k["name"] for k in LOOKS]
        return {"n": 17, "luts": {n: b64(bake(clean_grade({**base, "look": n}), self.conv, 17)) for n in names}}

    def do_reference(self, path, image, grade):
        c, g, info = self.usable(path), clean_grade(grade), video.probe(image)
        return {"custom": match_reference(c["px"], sample([video.grab(info, info["seconds"] / 2, 480)], 12000), g["mode"], g["balance"], self.conv)}

    def do_export_lut(self, grade, out, title="Gurt Color"):
        out = Path(out)
        if out.suffix.lower() != ".cube":
            out = out.with_name(out.name + ".cube")
        try:
            write_cube(out, bake(clean_grade(grade), self.conv), title)
        except OSError as e:
            raise GradeError("Couldn't save the LUT there. Try another folder.") from e
        return {"path": str(out)}

    def do_send_resolve(self, grade):
        """Hand the grade to the plugin as plain numbers. Its "Load from Gurt Color" button reads this file."""
        g = clean_grade(grade)
        m, b, k = g["match"] / 100, g["balance"], g["custom"]
        rows = {"version": 1, "look": g["look"], "footage": 1 if g["mode"] == "std" else 0, **g["tweaks"], "balBlack": b["lift"] * m,
                **{n: 1 + (v - 1) * m for n, v in zip(("balRed", "balGreen", "balBlue"), b["gain"])}, "balGamma": b["gamma"] * m}
        if k:
            rows |= {f"c{part}{ch}": k[part.lower()][i] for part in ("Lift", "Gamma", "Gain") for i, ch in enumerate("RGB")} | {"cCon": k["con"], "cSat": k["sat"]}
        atomic_text(self.dir / "resolve_grade.txt", "".join(f"{a}={v:.6f}\n" if isinstance(v, float) else f"{a}={v}\n" for a, v in rows.items()))
        return {}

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

    def do_presets(self, save=None, remove=None):
        f = self.dir / "presets.json"
        try:
            all_ = json.loads(f.read_text("utf-8")) if f.exists() else {}
            if not isinstance(all_, dict):
                raise ValueError
        except (ValueError, OSError):
            if f.exists():
                os.replace(f, f.with_name("presets.damaged.json"))
            all_ = {}
        if save:
            name = str(save["name"]).strip()[:60]
            if not name:
                raise GradeError("Give the preset a name.")
            all_[name] = {k: v for k, v in clean_grade(save["grade"]).items() if k in ("look", "custom", "tweaks")}
        if remove:
            all_.pop(remove, None)
        if save or remove:
            atomic_text(f, json.dumps(all_, indent=1))
        return {"presets": all_}

    def do_export(self, jobs, out, fmt="h265", height=0, small=True):
        if self.job and self.job.is_alive():
            raise GradeError("An export is already running.")
        if fmt not in ("h265", "h264", "prores") or not jobs:
            raise GradeError("Nothing to export.")
        if not Path(out).is_dir():
            raise GradeError("That export folder doesn't exist.")
        self.cancel = threading.Event()
        self.job = threading.Thread(target=self._export, args=(jobs, out, fmt, int(height), bool(small)), daemon=True)
        self.job.start()
        return {"count": len(jobs)}

    def _export(self, jobs, out, fmt, height, small):
        done, failed, cancel = 0, 0, self.cancel
        for i, j in enumerate(jobs):
            if cancel.is_set():
                break
            tell = lambda state, **k: self.send({"event": "export", "index": i, "path": j["path"], "state": state, **k})
            try:
                tell("running", progress=0)
                last = [0.0]

                def progress(f):
                    if f - last[0] >= .005:
                        last[0] = f
                        tell("running", progress=f)
                raw = j.get("how") == "raw"
                g = {"look": "Ungraded"} if raw else self.grade_for(j["path"], j.get("grade"), j.get("how", "same"))
                info = self.usable(j["path"])["info"]
                if raw and info["image"]:
                    raise GradeError("Stills already open in Resolve.")
                r = video.export(info, None if raw else bake(g, self.conv), out, suffix="for Resolve" if raw else "graded", fmt=fmt, height=height, small=small, progress=progress, cancel=cancel)
                done += 1
                tell("done", progress=1, out=r["path"], encoder=r["encoder"], look=g["look"])
            except video.Cancelled:
                tell("cancelled")
            except GradeError as e:
                failed += 1
                tell("failed", error=str(e))
            except Exception:
                failed += 1
                traceback.print_exc(file=sys.stderr)
                tell("failed", error="Something went wrong with this clip.")
        self.send({"event": "export_end", "done": done, "failed": failed, "cancelled": cancel.is_set()})

    def do_cancel(self):
        self.cancel.set()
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
            traceback.print_exc(file=sys.stderr)
            return {"id": i, "error": "Something went wrong in the color engine."}


def main():
    out, wl = sys.stdout.buffer, threading.Lock()
    sys.stdout = sys.stderr  # stray prints must not corrupt the protocol

    def send(m):
        with wl:
            out.write(json.dumps(m, separators=(",", ":")).encode() + b"\n")
            out.flush()
    e, pool = Engine(send), ThreadPoolExecutor(2)
    for line in sys.stdin.buffer:
        if line.strip():
            try:
                msg = json.loads(line)
            except ValueError:
                continue
            if isinstance(msg, dict) and msg.get("cmd") in SLOW:
                pool.submit(lambda m=msg: send(e.handle(m)))  # sliders stay live while a clip loads
            else:
                send(e.handle(msg))
    pool.shutdown(wait=False, cancel_futures=True)
    e.cancel.set()  # the app closed: stop FFmpeg and clean up its partial file
    if e.job:
        e.job.join(8)


if __name__ == "__main__":
    main()
