"""FFmpeg work: probing, frame grabs and streamed exports. No whole video is ever held in memory."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

from .color import GradeError, write_cube

VIDEO = {".mp4", ".mov", ".m4v", ".mkv", ".avi", ".webm", ".insv", ".mts"}
IMAGE = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff"}
NOWIN = {"creationflags": 0x08000000 | 0x00004000} if sys.platform == "win32" else {}  # no console, below-normal priority


def find_ffmpeg() -> str:
    env = os.environ.get("GURT_FFMPEG")
    if env and Path(env).is_file():
        return env
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        found = shutil.which("ffmpeg")
        if not found:
            raise GradeError("FFmpeg is missing. Reinstall Gurt Color.")
        return found


def _run(args, timeout=60):
    try:
        return subprocess.run([find_ffmpeg(), "-hide_banner", "-nostdin", *args], stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout, **NOWIN)
    except subprocess.TimeoutExpired as e:
        raise GradeError("That file took too long to read.") from e
    except OSError as e:
        raise GradeError("FFmpeg couldn't start. Reinstall Gurt Color.") from e


def probe(path) -> dict:
    p = Path(path)
    if not p.is_file():
        raise GradeError(f"{p.name} isn't there anymore.")
    err = _run(["-i", str(p)]).stderr.decode("utf-8", "replace")
    m = re.search(r"Stream #0:(\d+).*?: Video: (.*)", err)
    if not m:
        raise GradeError(f"{p.name} isn't a video or image I can open.")
    v = m[2]
    size = re.search(r"\b(\d{2,5})x(\d{2,5})\b", v)
    dur = re.search(r"Duration: (\d+):(\d+):([\d.]+)", err)
    fps = re.search(r"([\d.]+)k? fps", v)
    rot = re.search(r"rotation of (-?[\d.]+) degrees", err)
    if not size:
        raise GradeError(f"{p.name} has no picture I can read.")
    w, h = int(size[1]), int(size[2])
    if rot and round(abs(float(rot[1]))) % 180 == 90:
        w, h = h, w
    pix = re.search(r",\s*((?:yuvj?|gbr|rgb|bgr|gray|nv|p0|pal)\w*)", v)
    colour = (re.search(r"\(((?:tv|pc|bt|smpte|unknown|progressive|gbr)[^)]*)\)", v) or [None, ""])[1]
    seconds = int(dur[1]) * 3600 + int(dur[2]) * 60 + float(dur[3]) if dur else 0.0
    image = p.suffix.lower() in IMAGE
    return {"path": str(p), "name": p.name, "width": w, "height": h, "seconds": 0.0 if image else seconds, "fps": float(fps[1]) if fps else 0.0,
            "codec": v.split()[0].strip(","), "pix": pix[1] if pix else "", "image": image, "audio": (re.search(r"Audio: (\w+)", err) or [None, ""])[1],
            "hdr": bool(re.search(r"smpte2084|arib-std-b67|DOVI|dolby vision", err, re.I)), "matrix": next((x for x in ("bt2020", "bt709", "smpte170m", "bt470bg") if x in colour), ""),
            "rgb": bool(pix and pix[1].startswith(("gbr", "rgb", "bgr", "pal", "gray")))}


def _matrix_in(info) -> str:
    """Untagged HD is Rec.709. FFmpeg would guess Rec.601 and shift the colors."""
    if info["rgb"] or info["matrix"] or info["image"]:
        return ""
    return ":in_color_matrix=bt709" if max(info["width"], info["height"]) >= 1280 else ""


def grab(info, t: float, width: int = 1280) -> np.ndarray:
    w = min(width, info["width"]) // 2 * 2 or 2
    h = max(2, round(info["height"] * w / info["width"] / 2) * 2)
    seek = ["-ss", f"{max(0, t):.3f}"] if info["seconds"] else []
    r = _run([*seek, "-i", info["path"], "-map", "0:v:0", "-frames:v", "1", "-vf", f"scale={w}:{h}:flags=area+accurate_rnd+full_chroma_int+full_chroma_inp{_matrix_in(info)},format=rgb24", "-f", "rawvideo", "-"])
    need = w * h * 3
    if len(r.stdout) < need:
        raise GradeError(f"Couldn't read a frame from {info['name']}.")
    return np.frombuffer(r.stdout[:need], np.uint8).reshape(h, w, 3)


def grab_many(info, n: int = 0, width: int = 640) -> list[tuple[float, np.ndarray]]:
    if not info["seconds"]:
        return [(0.0, grab(info, 0, width))]
    n = max(1, min(n or min(24, 8 + int(info["seconds"] / 60)), int(info["seconds"] * 2) or 1))  # a long ride needs more looks
    last = None

    def one(t):
        nonlocal last
        try:
            return t, grab(info, t, width)
        except GradeError as e:
            last = e  # a damaged stretch shouldn't block the rest
    with ThreadPoolExecutor(4) as pool:
        out = [x for x in pool.map(one, [info["seconds"] * (i + .5) / n for i in range(n)]) if x]
    if not out:
        try:
            return [(0.0, grab(info, 0, width))]
        except GradeError:
            raise last
    return out


# ---- encoders ----
HARDWARE = {"h265": [("hevc_amf", "AMD"), ("hevc_nvenc", "NVIDIA"), ("hevc_qsv", "Intel")], "h264": [("h264_amf", "AMD"), ("h264_nvenc", "NVIDIA"), ("h264_qsv", "Intel")]}
SOFTWARE = {"h265": "libx265", "h264": "libx264"}
QUALITY = {"small": .55, "balanced": 1.0, "best": 2.0}  # times the balanced bitrate
_works: dict[tuple, bool] = {}


def pixel_format(name: str, depth: int) -> str:
    return "yuv420p" if depth == 8 else "yuv420p10le" if name.startswith("lib") else "p010le"


def encoder_works(name: str, depth: int = 8) -> bool:
    """Actually encode a few frames: being listed doesn't mean the GPU or driver supports it."""
    if (name, depth) not in _works:
        try:
            _works[name, depth] = _run(["-v", "error", "-f", "lavfi", "-i", "color=gray:s=640x360:r=30:d=0.3", "-pix_fmt", pixel_format(name, depth), "-c:v", name, "-f", "null", "-"], 25).returncode == 0
        except GradeError:
            _works[name, depth] = False
    return _works[name, depth]


def pick_encoder(fmt: str, depth: int = 8) -> tuple[str, str]:
    return next(((n, who) for n, who in HARDWARE[fmt] if encoder_works(n, depth)), (SOFTWARE[fmt], "CPU"))


def target_bits(fmt: str, w: int, h: int, fps: float, quality: str, mbps: float = 0) -> int:
    """Balanced is about 118 Mbps for 4K30 H.264 and 73 for H.265. Small is about 65 and 40.
    Twice the frames need about 1.5 times the data, not double, because neighboring frames are so alike."""
    if quality == "custom":
        return int(min(max(mbps, 2), 400) * 1e6)
    rate = 30 * (min(max(fps or 30, 24), 120) / 30) ** .6
    return int(w * h * rate * (.475 if fmt == "h264" else .292) * QUALITY[quality])


def encoder_args(name: str, bits: int, quality: str) -> list[str]:
    rate = ["-maxrate", str(bits * 5 // 4), "-bufsize", str(bits * 2)]
    if name.endswith("_amf"):
        return ["-quality", "quality", "-rc", "vbr_peak", "-b:v", str(bits), *rate]
    if name.endswith("_nvenc"):
        return ["-preset", "p5", "-rc", "vbr", "-cq", {"small": "23", "best": "16"}.get(quality, "19"), "-b:v", str(bits), *rate]
    if name.endswith("_qsv"):
        return ["-b:v", str(bits), *rate]
    extra = ["-x265-params", "log-level=error"] if name == "libx265" else []
    if quality == "custom":
        return ["-preset", "medium", "-b:v", str(bits), *rate, *extra]
    return ["-preset", "medium", "-crf", {"small": "20", "best": "14"}.get(quality, "17"), "-maxrate", str(bits), "-bufsize", str(bits * 2), *extra]


# ---- export ----
def free_name(folder: Path, stem: str, ext: str) -> Path:
    stem = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", stem).strip(" .")[:120] or "clip"
    p, n = folder / f"{stem}{ext}", 2
    while p.exists():
        p, n = folder / f"{stem} ({n}){ext}", n + 1
    return p


class Cancelled(Exception):
    pass


def export(info, lut, out_dir, *, fmt="h265", height=0, quality="balanced", mbps=0, depth=8, suffix="graded", progress=lambda f: None, cancel: threading.Event | None = None) -> dict:
    """Stream decode -> LUT -> encode. The source is never touched and nothing is overwritten.

    lut=None only changes the format: colors stay as recorded, so I-Log is still I-Log.
    """
    cancel = cancel or threading.Event()
    folder = Path(out_dir)
    if not folder.is_dir():
        raise GradeError("That export folder doesn't exist.")
    still = info["image"]
    ext = ".png" if still else ".mov" if fmt == "prores" else ".mp4"
    out = free_name(folder, f"{Path(info['name']).stem} {suffix}", ext)
    part = out.with_name(out.stem + ".part" + ext)
    w, h = info["width"], info["height"]
    if height and height < min(w, h):  # "1080p" means the short side, so vertical clips work too
        w, h = (round(w * height / h), height) if w >= h else (height, round(h * height / w))
    w, h = (w, h) if still else (w // 2 * 2, h // 2 * 2)
    depth = 10 if depth == 10 and fmt == "h265" else 8

    # FFmpeg only smooths the step down to 8 bits when it comes from 16-bit integers, not float. Don't ask for
    # error diffusion: it isn't used for video formats, but asking still pins the conversion to one CPU core.
    def tail(pix):
        return "format=rgb24" if still else f"scale=out_color_matrix=bt709:out_range=tv:flags=accurate_rnd,format={pix},setparams=range=tv:color_primaries=bt709:color_trc=bt709:colorspace=bt709"
    attempts = []  # (decode options, encode options, who does it, pixel format)
    if still:
        attempts.append(([], ["-frames:v", "1", "-update", "1"], "CPU", "rgb24"))
    elif fmt == "prores":
        attempts.append((["-hwaccel", "auto"], ["-c:v", "prores_ks", "-profile:v", "3", "-vendor", "apl0"], "CPU", "yuv422p10le"))
    else:
        name, label = pick_encoder(fmt, depth)
        bits = target_bits(fmt, w, h, info["fps"], quality, mbps)
        tag = ["-tag:v", "hvc1"] if fmt == "h265" else []
        attempts.append((["-hwaccel", "auto"], ["-c:v", name, *encoder_args(name, bits, quality), *tag], label, pixel_format(name, depth)))
        if label != "CPU":
            cpu = SOFTWARE[fmt]
            attempts.append(([], ["-c:v", cpu, *encoder_args(cpu, bits, quality), *tag], "CPU", pixel_format(cpu, depth)))
    if len(attempts) == 1 and not still:
        attempts.append(([], *attempts[0][1:]))  # same again without GPU decoding
    audio = [] if still else ["-map", "0:a?", "-c:a", "copy" if info["audio"] in ("aac", "mp3", "ac3", "alac") else "aac", *([] if info["audio"] in ("aac", "mp3", "ac3", "alac") else ["-b:a", "320k"])]
    problem = ""
    with tempfile.TemporaryDirectory(prefix="gurt_", ignore_cleanup_errors=True) as tmp:
        if lut is not None:
            write_cube(Path(tmp) / "g.cube", lut, "Gurt Color")  # relative name: Windows paths break FFmpeg filter syntax
        # 16-bit + tetrahedral has a vectorized path, as fast as float
        grade_vf = f"scale={w}:{h}:flags={'lanczos' if (w, h) != (info['width'], info['height']) else 'bilinear'}+accurate_rnd+full_chroma_int{_matrix_in(info)},format=gbrp16le,lut3d=file=g.cube:interp=tetrahedral,"
        if lut is None:  # no trip through RGB
            grade_vf = f"scale={w}:{h}:flags=lanczos+accurate_rnd{_matrix_in(info)}:out_color_matrix=bt709:out_range=tv,"
        try:
            for n, (hw, enc, label, pix) in enumerate(attempts):
                vf = grade_vf + (tail(pix) if lut is not None else tail(pix).split(",", 1)[1])
                err = open(Path(tmp) / "err.txt", "w+b")
                p = subprocess.Popen([find_ffmpeg(), "-hide_banner", "-nostdin", "-v", "error", "-y", *hw, "-i", os.path.abspath(info["path"]), "-map", "0:v:0", *audio, "-map_metadata", "0", "-vf", vf, *enc,
                                      *(["-movflags", "+faststart"] if not still else []), "-progress", "pipe:1", os.path.abspath(part)], stdout=subprocess.PIPE, stderr=err, cwd=tmp, **NOWIN)
                watcher = threading.Thread(target=lambda: _kill_on(cancel, p), daemon=True)
                watcher.start()
                for line in p.stdout:
                    m = re.match(rb"out_time_us=(\d+)", line)
                    if m and info["seconds"]:
                        progress(min(.999, int(m[1]) / 1e6 / info["seconds"]))
                code = p.wait()
                err.seek(0)
                problem = err.read().decode("utf-8", "replace").strip().splitlines()[-1:] or [""]
                err.close()
                if cancel.is_set():
                    raise Cancelled()
                if code == 0 and part.exists() and part.stat().st_size > 0:
                    check_output(part, info, w, h)
                    os.replace(part, out)
                    progress(1.0)
                    first = attempts[0][2]
                    return {"path": str(out), "encoder": label, "bytes": out.stat().st_size, "note": f"The {first} encoder failed, so the CPU did this one." if first != label else ""}
                if "No space left" in problem[0]:
                    raise GradeError("The drive is full.")
        finally:
            for _ in range(20):
                try:
                    part.unlink(missing_ok=True)
                    break
                except PermissionError:
                    cancel.wait(.1)
    raise GradeError(f"Couldn't export {info['name']}. {problem[0]}".strip())


def check_output(path, src, w, h):
    """Open the finished file and make sure it is whole before calling it done."""
    o = probe(path)
    bad = "the picture size is wrong" if (o["width"], o["height"]) != (w, h) else ""
    if not src["image"]:
        if abs(o["seconds"] - src["seconds"]) > max(.5, src["seconds"] * .02):
            bad = f"it's {o['seconds']:.1f} seconds long instead of {src['seconds']:.1f}"
        elif src["audio"] and not o["audio"]:
            bad = "the sound is missing"
        else:
            grab(o, max(0, o["seconds"] - .4), 320)
    if bad:
        raise GradeError(f"The export didn't pass its check: {bad}. Nothing was saved.")


def camera_preview(info) -> dict | None:
    """The small LRV video Insta360 cameras save beside each clip, if it is really the same footage in the same color."""
    p = Path(info["path"])
    if not p.name.upper().startswith("VID_") or not info["seconds"]:
        return None
    want = "LRV_" + p.stem[4:]
    try:
        near = next((f for f in p.parent.iterdir() if f.stem.upper() == want.upper() and f.suffix.lower() in (".lrv", ".mp4")), None)
        low = near and probe(near)
        if not low or abs(low["seconds"] - info["seconds"]) > .5 or abs(low["width"] / low["height"] - info["width"] / info["height"]) > .03:
            return None
        for part in (.15, .5, .85):  # a different color mode or timing would make the preview lie about the export
            t = info["seconds"] * part
            if np.abs(grab(low, t, 32).astype(np.float32) - grab(info, t, 32)).mean() > 6:
                return None
        return low
    except (GradeError, OSError):
        return None


def copy_preview(low, dest: Path) -> bool:
    """Repackage a camera preview so it can play. Takes seconds because nothing is encoded."""
    if low["codec"] != "h264" or low["pix"] not in ("yuv420p", "yuvj420p"):
        return False
    part, m = dest.with_name(dest.stem + ".part.mp4"), 1 if low["matrix"] == "bt709" or _matrix_in(low) else 6
    r = _run(["-v", "error", "-y", "-i", low["path"], "-map", "0:v:0", "-map", "0:a:0?", "-c", "copy", "-bsf:v", f"h264_metadata=matrix_coefficients={m}:colour_primaries=1:transfer_characteristics=1", "-movflags", "+faststart", str(part)], 600)
    try:
        if r.returncode == 0:
            os.replace(part, dest)
            return True
        return False
    finally:
        part.unlink(missing_ok=True)


def make_proxy(info, dest: Path, height: int, progress=lambda f: None, cancel: threading.Event | None = None):
    """A small, ungraded, quick-to-seek copy for smooth playback. Exports never read it."""
    cancel = cancel or threading.Event()
    w, h = info["width"], info["height"]
    k = min(1, height / min(w, h))
    w, h = round(w * k / 2) * 2, round(h * k / 2) * 2
    part = dest.with_name(dest.stem + ".part.mp4")
    vf = f"scale={w}:{h}:flags=area+accurate_rnd{_matrix_in(info)}:out_color_matrix=bt709:out_range=tv,format=yuv420p,setparams=range=tv:color_primaries=bt709:color_trc=bt709:colorspace=bt709"
    try:
        for hw in (["-hwaccel", "auto"], []):
            p = subprocess.Popen([find_ffmpeg(), "-hide_banner", "-nostdin", "-v", "quiet", "-y", *hw, "-i", info["path"], "-map", "0:v:0", "-map", "0:a:0?", "-vf", vf, "-c:v", "libx264", "-preset", "veryfast", "-crf", "17", "-g", "15", "-bf", "0",
                                  "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", "-progress", "pipe:1", str(part)], stdout=subprocess.PIPE, **NOWIN)
            threading.Thread(target=_kill_on, args=(cancel, p), daemon=True).start()
            for line in p.stdout:
                m = re.match(rb"out_time_us=(\d+)", line)
                if m and info["seconds"]:
                    progress(min(.99, int(m[1]) / 1e6 / info["seconds"]))
            if p.wait() == 0:
                os.replace(part, dest)
                return
            if cancel.is_set():
                raise Cancelled()
        raise GradeError(f"Couldn't make a playback copy of {info['name']}.")
    finally:
        try:
            part.unlink(missing_ok=True)
        except OSError:
            pass


def _kill_on(cancel, p):
    while p.poll() is None:
        if cancel.wait(.2):
            p.kill()
            return
