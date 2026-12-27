"""Assembles build/engine for the installer: Windows Python, NumPy, OpenCV, ONNX Runtime (DirectML), FFmpeg, the models and the engine.

Runs on any OS, after native/build.sh and tools/get_models.py. Downloads come from GitHub and PyPI and are cached in build/cache.
"""
import shutil
import subprocess
import sys
import tarfile
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CACHE, OUT = ROOT / "build/cache", ROOT / "build/engine"
PY = "https://github.com/astral-sh/python-build-standalone/releases/download/20250106/cpython-3.12.8%2B20250106-x86_64-pc-windows-msvc-install_only_stripped.tar.gz"
WHEELS = ["numpy==2.0.2", "onnxruntime-directml==1.24.4", "imageio-ffmpeg==0.8.2", "opencv-python-headless==5.0.0.93"]

need = [ROOT / "engine/gurt_engine" / f for f in ("gurt_render.dll", "gurt_render_avx2.dll", "models/subjects.onnx", "models/outline.onnx")]
if missing := [f.name for f in need if not f.exists()]:
    raise SystemExit(f"run native/build.sh and tools/get_models.py first, missing: {missing}")
CACHE.mkdir(parents=True, exist_ok=True)
tgz = CACHE / "python.tar.gz"
if not tgz.exists():
    urllib.request.urlretrieve(PY, tgz)
if len(list(CACHE.glob("*.whl"))) < len(WHEELS):
    subprocess.run([sys.executable, "-m", "pip", "download", "-q", "--no-deps", "--only-binary=:all:", "--platform", "win_amd64", "--python-version", "312", "-d", str(CACHE), *WHEELS], check=True)
shutil.rmtree(OUT, ignore_errors=True)
with tarfile.open(tgz) as t:
    t.extractall(OUT, filter="data")
py = OUT / "python"
site = py / "Lib/site-packages"
for d in ["tcl", "include", "libs", "Scripts", "Lib/test", "Lib/idlelib", "Lib/tkinter", "Lib/turtledemo", "Lib/ensurepip", "Lib/lib2to3", "Lib/site-packages"]:
    shutil.rmtree(py / d, ignore_errors=True)
for pat in ("DLLs/tcl*", "DLLs/tk*", "DLLs/_tkinter*", "DLLs/_test*", "DLLs/sqlite3*", "DLLs/_sqlite3*"):
    for f in py.glob(pat):
        f.unlink()
site.mkdir()
for w in CACHE.glob("*.whl"):
    with zipfile.ZipFile(w) as z:
        z.extractall(site)
for d in [*site.glob("numpy/**/tests"), site / "onnxruntime/tools", site / "onnxruntime/transformers", site / "onnxruntime/quantization", site / "onnxruntime/datasets"]:
    shutil.rmtree(d, ignore_errors=True)
for f in site.glob("cv2/opencv_videoio_ffmpeg*"):
    f.unlink()  # Gurt Color reads video through its own FFmpeg
shutil.copytree(ROOT / "engine/gurt_engine", site / "gurt_engine", ignore=shutil.ignore_patterns("__pycache__", "*.so", "*.part*"))
print("engine folder:", round(sum(f.stat().st_size for f in OUT.rglob("*") if f.is_file()) / 1e6), "MB")
