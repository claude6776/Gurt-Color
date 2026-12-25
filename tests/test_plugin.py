"""Runs the real Windows plugin in a tiny OpenFX host (Wine on Linux) and compares it with the engine."""
import os
import shutil
import subprocess
import sys

import numpy as np
import pytest
from conftest import ROOT

from gurt_engine import analysis, color
from gurt_engine.server import Engine

OFX = ROOT / "build/GurtColor.ofx.bundle/Contents/Win64/GurtColor.ofx"
CXX = os.environ.get("CXX", "x86_64-w64-mingw32-g++-posix")
WIN = sys.platform == "win32"
pytestmark = pytest.mark.skipif(not OFX.exists() or not shutil.which(CXX) or not (WIN or shutil.which("wine")), reason="needs the built plugin, MinGW and Wine")
W, H = 100, 50


def test_plugin_matches_engine(tmp_path, monkeypatch):
    app = tmp_path / "appdata" / "Gurt Color"
    app.mkdir(parents=True)
    monkeypatch.setenv("GURT_DATA", str(app))
    subprocess.run([CXX, "-std=c++17", "-O1", "-DNOMINMAX", "-DWINDOWS", f"-I{ROOT}/ofx_plugin/include", "-static", "-o", str(tmp_path / "host.exe"), str(ROOT / "tests/ofx_host.cpp")], check=True)
    shutil.copy(OFX, tmp_path)
    rng = np.random.default_rng(3)
    rnd, scene = rng.random((H, W, 4), np.float32), np.ones((H, W, 4), np.float32)
    scene[..., :3] = np.clip(np.where(np.arange(H)[:, None, None] < 24, [.45, .5, .6], [.3, .29, .27]) + rng.normal(0, .02, (H, W, 3)), 0, 1)
    conv = color.estimated_ilog(color.lattice(17)) ** np.array([1, 1.1, 1.2], np.float32)
    color.write_cube(tmp_path / "conv é.cube", conv, "c")
    grades, rows = [], []
    for li in range(len(color.LOOKS) + 1):
        for q in range(3):
            g = color.default_grade("std" if q == 1 else "log")
            g["tweaks"] = {k: float(rng.uniform(lo, hi)) for k, (lo, hi, _) in color.TWEAKS.items()}
            g["balance"] = {"lift": -.08, "gain": [1.2, 1.1, 1.15], "gamma": .1}
            cus = [*rng.uniform(-.05, .05, 3), *rng.uniform(-.1, .1, 3), *rng.uniform(.9, 1.1, 3), 1.2, .8]
            if li < len(color.LOOKS):
                g["look"] = color.LOOKS[li]["name"]
            else:
                g.update(look="Custom", custom=color.clean_look({"lift": cus[:3], "gamma": cus[3:6], "gain": cus[6:9], "con": cus[9], "sat": cus[10]}))
            grades.append((g, conv if q == 2 else None))
            rows.append([li, g["mode"] == "std", q == 2, *(g["tweaks"][k] for k in ("strength", "exposure", "warmth", "tint", "contrast", "saturation", "highlights", "shadows", "whites", "blacks")), -.08, 1.2, 1.1, 1.15, .1, *cus])
    (tmp_path / "cases.bin").write_bytes(np.array([len(rows), W, H], np.int32).tobytes() + rnd.tobytes() + scene.tobytes() + np.array(rows, np.float64).tobytes())
    sent = {"look": "Custom", "custom": {"lift": [.01, 0, .02], "gamma": [0, .05, 0], "gain": [1.07, 1, .9], "con": 1.2, "sat": .9}, "tweaks": {"strength": 80, "warmth": 12}, "match": 50, "balance": {"lift": -.1, "gain": [1.3, 1.2, 1.1], "gamma": .1}, "mode": "log"}
    Engine().do_send_resolve(sent)
    env = {"PATH": "/usr/bin:/bin", "HOME": os.path.expanduser("~"), "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8", "WINEPREFIX": os.environ.get("WINEPREFIX", os.path.expanduser("~/.wine")), "WINEDEBUG": "-all"} if not WIN else dict(os.environ)
    env["APPDATA"] = str(tmp_path / "appdata")
    cmd = [str(tmp_path / "host.exe")] if WIN else ["wine", "cmd", "/c", f"set APPDATA=Z:{str(tmp_path / 'appdata').replace('/', chr(92))}&& host.exe"]
    log = subprocess.run(cmd, cwd=tmp_path, env=env, capture_output=True, text=True, errors="replace", timeout=300).stdout
    print(log)
    got = np.fromfile(tmp_path / "out.bin", np.float32).reshape(len(rows), H, W, 4)
    for (g, c), o in zip(grades, got):
        assert np.abs(color.apply_lut(color.bake(g, c), rnd[..., :3]) - o[..., :3]).max() < 1e-4, g["look"]
        assert np.array_equal(o[..., 3], rnd[..., 3])
    for want in ("nan safe 1", "leaked images 0 open edits 0", "loaded look 16 strength 80.00 warmth 12.00 red 1.1500 cGainR 1.0700 footage 0"):
        assert want in log
    # the effect's own Auto balance agrees with the app's on the same frame
    want, line = analysis.analyse(scene[::-1, :, :3].reshape(-1, 3), "log")["balance"], next(x for x in log.splitlines() if x.startswith("auto (direct)"))
    assert np.abs(np.array([float(x) for x in line.split("bal ")[1].split()]) - [want["lift"], *want["gain"], want["gamma"]]).max() < 2e-3, (line, want)
    o = np.fromfile(tmp_path / "out2.bin", np.float32).reshape(H, W, 4)
    assert np.abs(color.apply_lut(color.bake(color.clean_grade(sent)), rnd[..., :3]) - o[..., :3]).max() < 1e-4
