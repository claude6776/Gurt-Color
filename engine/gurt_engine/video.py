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


def grab_many(info, n: int = 8) -> list[tuple[float, np.ndarray]]:
    if not info["seconds"]:
        return [(0.0, grab(info, 0))]
    n = max(1, min(n, int(info["seconds"] * 2) or 1))
    last = None

    def one(t):
        nonlocal last
        try:
            return t, grab(info, t)
        except GradeError as e:
            last = e  # a damaged stretch shouldn't block the rest
    with ThreadPoolExecutor(4) as pool:
        out = [x for x in pool.map(one, [info["seconds"] * (i + .5) / n for i in range(n)]) if x]
    if not out:
        try:
            return [(0.0, grab(info, 0))]
        except GradeError:
            raise last
    return out


# ---- export ----
H265 = [("hevc_amf", "AMD", ["-quality", "quality", "-rc", "cqp", "-qp_i", "18", "-qp_p", "20"]), ("hevc_nvenc", "NVIDIA", ["-preset", "p5", "-rc", "vbr", "-cq", "19", "-b:v", "0"]),
        ("hevc_qsv", "Intel", ["-global_quality", "19"]), ("libx265", "CPU", ["-preset", "medium", "-crf", "18", "-x265-params", "log-level=error"])]
H264 = [("h264_amf", "AMD", ["-quality", "quality", "-rc", "cqp", "-qp_i", "17", "-qp_p", "19"]), ("h264_nvenc", "NVIDIA", ["-preset", "p5", "-rc", "vbr", "-cq", "18", "-b:v", "0"]),
        ("h264_qsv", "Intel", ["-global_quality", "18"]), ("libx264", "CPU", ["-preset", "medium", "-crf", "17"])]
_works: dict[str, bool] = {}


def encoder_works(name: str) -> bool:
    """Actually encode a few frames: being listed doesn't mean the GPU or driver supports it."""
    if name not in _works:
        try:
            _works[name] = _run(["-v", "error", "-f", "lavfi", "-i", "color=gray:s=640x360:r=30:d=0.3", "-pix_fmt", "yuv420p", "-c:v", name, "-f", "null", "-"], 25).returncode == 0
        except GradeError:
            _works[name] = False
    return _works[name]


def pick_encoder(fmt: str):
    for name, label, args in {"h265": H265, "h264": H264}[fmt]:
        if label == "CPU" or encoder_works(name):
            return name, label, args


def small_args(name: str, fmt: str, w: int, h: int, fps: float) -> list[str]:
    """Bitrate-limited settings: about 65 Mbps for 4K30 H.264 and 40 for H.265, scaled by size and frame rate."""
    bits = int(w * h * min(max(fps or 30, 24), 120) * (.26 if fmt == "h264" else .16))
    rate = ["-maxrate", str(bits * 5 // 4), "-bufsize", str(bits * 2)]
    if name.endswith("_amf"):
        return ["-quality", "quality", "-rc", "vbr_peak", "-b:v", str(bits), *rate]
    if name.endswith("_nvenc"):
        return ["-preset", "p5", "-rc", "vbr", "-cq", "23", "-b:v", str(bits), *rate]
    if name.endswith("_qsv"):
        return ["-b:v", str(bits), *rate]
    extra = ["-x265-params", "log-level=error"] if name == "libx265" else []
    return ["-preset", "medium", "-crf", "20", "-maxrate", str(bits), "-bufsize", str(bits * 2), *extra]


def free_name(folder: Path, stem: str, ext: str) -> Path:
    stem = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", stem).strip(" .")[:120] or "clip"
    p, n = folder / f"{stem}{ext}", 2
    while p.exists():
        p, n = folder / f"{stem} ({n}){ext}", n + 1
    return p


class Cancelled(Exception):
    pass


def export(info, lut, out_dir, *, fmt="h265", height=0, small=False, suffix="graded", progress=lambda f: None, cancel: threading.Event | None = None) -> dict:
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
    tail = "format=rgb24" if still else f"scale=out_color_matrix=bt709:out_range=tv:flags=accurate_rnd,format={'yuv422p10le' if fmt == 'prores' else 'yuv420p'},setparams=range=tv:color_primaries=bt709:color_trc=bt709:colorspace=bt709"
    attempts = []
    if still:
        attempts.append(([], ["-frames:v", "1", "-update", "1"], "CPU"))
    elif fmt == "prores":
        attempts.append((["-hwaccel", "auto"], ["-c:v", "prores_ks", "-profile:v", "3", "-vendor", "apl0"], "CPU"))
    else:
        name, label, args = pick_encoder(fmt)
        if small:
            args = small_args(name, fmt, w, h, info["fps"])
        tag = ["-tag:v", "hvc1"] if fmt == "h265" else []
        attempts.append((["-hwaccel", "auto"], ["-c:v", name, *args, *tag], label))
        cpu = {"h265": H265, "h264": H264}[fmt][-1]
        if label != "CPU":
            attempts.append(([], ["-c:v", cpu[0], *(small_args(cpu[0], fmt, w, h, info["fps"]) if small else cpu[2]), *tag], "CPU"))
    if len(attempts) == 1 and not still:
        attempts.append(([], attempts[0][1], attempts[0][2]))  # same again without GPU decoding
    audio = [] if still else ["-map", "0:a?", "-c:a", "copy" if info["audio"] in ("aac", "mp3", "ac3", "alac") else "aac", *([] if info["audio"] in ("aac", "mp3", "ac3", "alac") else ["-b:a", "320k"])]
    problem = ""
    with tempfile.TemporaryDirectory(prefix="gurt_", ignore_cleanup_errors=True) as tmp:
        if lut is not None:
            write_cube(Path(tmp) / "g.cube", lut, "Gurt Color")  # relative name: Windows paths break FFmpeg filter syntax
        # float + tetrahedral is FFmpeg's vectorized LUT path, over twice as fast as trilinear and within a level of it
        vf = f"scale={w}:{h}:flags={'lanczos' if (w, h) != (info['width'], info['height']) else 'bilinear'}+accurate_rnd+full_chroma_int{_matrix_in(info)},format=gbrpf32le,lut3d=file=g.cube:interp=tetrahedral,{tail}"
        if lut is None:  # no trip through RGB
            vf = f"scale={w}:{h}:flags=lanczos+accurate_rnd{_matrix_in(info)}:out_color_matrix=bt709:out_range=tv,{tail.split(',', 1)[1]}"
        try:
            for hw, enc, label in attempts:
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
                    os.replace(part, out)
                    progress(1.0)
                    return {"path": str(out), "encoder": label}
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


def _kill_on(cancel, p):
    while p.poll() is None:
        if cancel.wait(.2):
            p.kill()
            return
