import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import numpy as np
import pytest
from conftest import ROOT, make

from gurt_engine import analysis, color, scene, video
from gurt_engine.color import GradeError


# ---- color ----
def test_matches_verified_reference_math():
    for c in json.loads((ROOT / "tests/golden.json").read_text()):
        g = color.default_grade(c["mode"])
        g["look"], g["balance"] = c["look"], c["bal"]
        g["tweaks"] = dict(zip(color.TWEAKS, c["v"]))
        got = color.grade_pixels(color.params(g), color.convert(np.array(c["px"], np.float32), c["mode"], None))
        assert np.abs(got - np.array(c["want"])).max() < 2e-5, c["look"]


def test_grey_stays_grey_in_neutral_grade():
    g = color.default_grade("std")
    ramp = np.repeat(np.linspace(0, 1, 50, dtype=np.float32)[:, None], 3, 1)
    assert np.ptp(color.apply_lut(color.bake(g), ramp), axis=1).max() < 5e-4  # an eighth of one 8-bit step


def test_exposure_brightens_and_everything_stays_in_order():
    g = color.default_grade("log")
    ramp = np.repeat(np.linspace(0, 1, 64, dtype=np.float32)[:, None], 3, 1)
    last = None
    for ev in (-50, -20, 0, 20, 50):
        g["tweaks"]["exposure"] = ev
        y = color.apply_lut(color.bake(g), ramp)[:, 1]
        assert (np.diff(y) >= -1e-6).all()
        assert last is None or (y >= last - 1e-6).all() and y.mean() > last.mean()
        last = y


def test_cube_round_trip_and_unicode_path(tmp_path):
    lut = color.bake(color.default_grade())
    p = tmp_path / "été 100% look.cube"
    color.write_cube(p, lut, 'a "quoted" title')
    assert np.abs(color.read_cube(p) - lut).max() < 1e-6
    assert len(p.read_text().splitlines()) == 4 + 33 ** 3


@pytest.mark.parametrize("text", ["", "hello", "LUT_3D_SIZE 2\n0 0 0\n", "LUT_1D_SIZE 4\n", "LUT_3D_SIZE 9999\n", "LUT_3D_SIZE 2\n" + "nan nan nan\n" * 8, "LUT_3D_SIZE 2\n" + "0 0 nan\n" * 8, "LUT_3D_SIZE x\n"])
def test_bad_cubes_are_refused(tmp_path, text):
    p = tmp_path / "x.cube"
    p.write_text(text)
    with pytest.raises(GradeError):
        color.read_cube(p)


@pytest.mark.parametrize("g", [{"look": "Nope"}, {"look": "Custom"}, {"look": "Custom", "custom": {}}, {"tweaks": {"exposure": "5"}}, {"tweaks": {"exposure": float("nan")}}, {"balance": {"lift": 0}}, {"tweaks": [1]}, {"look": ["x"]}])
def test_bad_grades_are_refused(g):
    with pytest.raises(GradeError):
        color.clean_grade(g)


# ---- analysis ----
def flat(rgb, n=5000):
    return np.clip(np.random.default_rng(1).normal(rgb, .01, (n, 3)), 0, 1).astype(np.float32)


def test_scene_tags():
    assert "sky" in analysis.analyse(np.concatenate([flat([.3, .5, .85]), flat([.5, .5, .5])]), "std")["tags"]
    assert "green" in analysis.analyse(flat([.2, .5, .2]), "std")["tags"]
    assert analysis.analyse(flat([.05, .05, .07]), "std")["ranked"][0] in ("Neon night", "Night ride")
    assert "road" in analysis.analyse(flat([.4, .4, .41]), "std")["tags"]


def test_auto_match_neutralises_a_cast_and_fixes_exposure():
    px = np.concatenate([flat([v * 1.08, v, v * .92]) for v in (.12, .25, .35, .5)])
    b = analysis.analyse(px, "std")["balance"]
    assert b["gain"][0] < b["gain"][1] < b["gain"][2]
    assert b["gamma"] > 0


def test_model_missing_or_broken_falls_back(tmp_path):
    bad = tmp_path / "m.onnx"
    bad.write_bytes(b"junk")
    assert scene.load_provider(bad).name == "pixel statistics"
    assert scene.load_provider(tmp_path / "none.onnx").name == "pixel statistics"

    class Broken:
        name = "x"
        def scan(self, rgb): raise RuntimeError
    assert scene.scan_safe(Broken(), None) == {"extra": {}, "seen": []}


def test_reference_match_moves_toward_reference():
    px, ref = flat([.4, .4, .4]) * np.linspace(.3, 1.6, 5000)[:, None].astype(np.float32), flat([.6, .45, .3]) * np.linspace(.3, 1.5, 5000)[:, None].astype(np.float32)
    g = color.default_grade("std")
    before = color.apply_lut(color.bake(g), px).mean(0)
    g.update(look="Custom", custom=analysis.match_reference(px, ref, "std", g["balance"]))
    after, want = color.apply_lut(color.bake(color.clean_grade(g)), px).mean(0), ref.mean(0)
    assert np.abs(after - want).sum() < np.abs(before - want).sum() * .7


# ---- video ----
def test_probe_and_ilog_detection(engine, clips):
    r = engine.do_open(str(clips[0]))
    assert (r["info"]["width"], r["info"]["height"], r["mode"], r["info"]["hdr"]) == (3840, 2160, "log", False)
    assert len(r["frames"]) == 6 and r["info"]["audio"] == "aac"


def test_normal_footage_is_not_treated_as_ilog(engine, tmp_path):
    p = make(tmp_path / "n.mp4", "-f", "lavfi", "-i", "testsrc2=s=1280x720:d=1")
    assert engine.do_open(str(p))["mode"] == "std"


def test_hdr_is_refused(engine, tmp_path):
    p = make(tmp_path / "h.mp4", "-f", "lavfi", "-i", "testsrc2=s=320x240:d=1", "-pix_fmt", "yuv420p10le", "-c:v", "libx265", "-x265-params", "log-level=error:colorprim=bt2020:transfer=smpte2084:colormatrix=bt2020nc")
    assert "HDR" in engine.handle({"id": 1, "cmd": "open", "args": {"path": str(p)}})["error"]


def run_export(e, jobs, out, **k):
    e.do_export(jobs, str(out), **k)
    e.job.join(240)
    return [x for x in e.events if x.get("state") in ("done", "failed", "cancelled")], e.events[-1]


def test_export_pixels_match_the_preview(engine, tmp_path):
    """Known patches in, exact LUT colors out: catches matrix, range and channel-order mistakes."""
    patches = [(60, 60, 60), (128, 128, 128), (190, 120, 90), (90, 150, 100), (100, 120, 180), (210, 205, 200)]
    raw = tmp_path / "p.rgb"
    raw.write_bytes(np.repeat(np.repeat(np.array(patches, np.uint8)[None], 320, 1), 1080, 0).tobytes() * 30)
    p = make(tmp_path / "p.mp4", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", "1920x1080", "-r", "30", "-i", str(raw), "-vf",
             "scale=out_color_matrix=bt709:out_range=tv:flags=accurate_rnd+full_chroma_int,format=yuv420p", "-crf", "8")  # untagged, like some cameras
    g = color.default_grade("log")
    g["look"] = "Golden trail"
    want = color.apply_lut(color.bake(g), np.array(patches, np.float32) / 255)
    for fmt in ("h264", "h265", "prores"):
        done, _ = run_export(engine, [{"path": str(p), "grade": g}], tmp_path, fmt=fmt)
        f = video.grab(video.probe(done[-1]["out"]), .5, 1920).astype(float) / 255
        got = np.array([f[540, 160 + 320 * i] for i in range(6)])
        assert np.abs(got - want).max() < 4 / 255, (fmt, got * 255, want * 255)


def test_export_keeps_audio_length_and_source(engine, clips, tmp_path):
    before = clips[0].stat()
    done, end = run_export(engine, [{"path": str(clips[0]), "grade": None}], tmp_path, height=1080)
    i, s = video.probe(done[0]["out"]), video.probe(clips[0])
    assert (i["width"], i["height"], i["audio"]) == (1920, 1080, "aac") and abs(i["seconds"] - s["seconds"]) < .1
    assert end["done"] == 1 and clips[0].stat().st_mtime_ns == before.st_mtime_ns


def test_batch_adapts_each_clip_and_survives_a_bad_one(engine, clips, tmp_path):
    junk = tmp_path / "junk.mp4"
    junk.write_bytes(b"nope")
    jobs = [{"path": str(p), "how": "auto", "grade": None} for p in [clips[0], junk, clips[1]]]
    done, end = run_export(engine, jobs, tmp_path, height=720, fmt="h264")
    assert [d["state"] for d in done] == ["done", "failed", "done"] and (end["done"], end["failed"]) == (2, 1)
    assert done[0]["look"] != done[2]["look"]


def test_never_overwrites(engine, clips, tmp_path):
    a, _ = run_export(engine, [{"path": str(clips[0])}], tmp_path, height=720, fmt="h264")
    b, _ = run_export(engine, [{"path": str(clips[0])}], tmp_path, height=720, fmt="h264")
    assert len({x["out"] for x in b}) == 2


def test_cancel_removes_partial_file(engine, clips, tmp_path):
    engine.do_export([{"path": str(clips[0])}] * 3, str(tmp_path))
    time.sleep(1.5)
    engine.do_cancel()
    engine.job.join(20)
    assert engine.events[-1]["cancelled"] and not [f for f in tmp_path.iterdir() if f.is_file()]


def test_awkward_names_vertical_and_stills(engine, tmp_path):
    d = tmp_path / "it's 100% [raw], ok; é"
    d.mkdir()
    v = make(d / "a'b, c [1]; %d é.mp4", "-f", "lavfi", "-i", "testsrc=s=406x720:d=1")
    s = make(d / "still %03d.png", "-f", "lavfi", "-i", "testsrc=s=301x201", "-frames:v", "1", "-update", "1")
    done, _ = run_export(engine, [{"path": str(v)}, {"path": str(s)}], d, height=360, fmt="h264")
    assert [x["state"] for x in done] == ["done", "done"], done
    i = video.probe(done[0]["out"])
    assert i["height"] > i["width"] and i["width"] <= 360
    assert video.probe(done[1]["out"])["width"] == 301


# ---- service ----
def test_presets_and_damaged_file(engine):
    engine.do_presets(save={"name": "Mine", "grade": {"look": "Race day", "tweaks": {"warmth": 9}}})
    assert engine.do_presets()["presets"]["Mine"]["tweaks"]["warmth"] == 9
    (engine.dir / "presets.json").write_text("{oops")
    assert engine.do_presets()["presets"] == {} and (engine.dir / "presets.damaged.json").exists()


def test_conversion_lut_saved_and_reloaded(engine, tmp_path):
    from gurt_engine.server import Engine
    p = tmp_path / "official.cube"
    color.write_cube(p, color.estimated_ilog(color.lattice(17)), "x")
    engine.do_set_conversion(str(p))
    assert Engine().conv is not None
    color.write_cube(p, 1 - color.lattice(17), "inverted")
    with pytest.raises(GradeError):
        engine.do_set_conversion(str(p))


def test_send_to_resolve_file(engine):
    engine.do_send_resolve({"look": "Night ride", "match": 50, "balance": {"lift": -.1, "gain": [1.2, 1, 1], "gamma": .2}})
    kv = dict(x.split("=") for x in (engine.dir / "resolve_grade.txt").read_text().split("\n") if x)
    assert kv["look"] == "Night ride" and float(kv["balRed"]) == pytest.approx(1.1) and float(kv["balBlack"]) == pytest.approx(-.05)


def test_service_protocol_survives_garbage(tmp_path):
    env = {**os.environ, "GURT_DATA": str(tmp_path), "PYTHONPATH": str(ROOT / "engine")}
    msgs = b'garbage\n[]\n{"id":1,"cmd":"__init__"}\n{"id":2,"cmd":"open","args":{"path":"/nope.mp4"}}\n{"id":3,"cmd":"open","args":{"bad":1}}\n{"id":4,"cmd":"hello"}\n'
    r = subprocess.run([sys.executable, "-m", "gurt_engine.server"], input=msgs, capture_output=True, env=env, timeout=60)
    out = [json.loads(x) for x in r.stdout.splitlines()]
    by = {o["id"]: o for o in out}
    assert set(by) >= {None, 1, 4} and all("error" in o for i, o in by.items() if i != 4) and by[4]["ok"]["version"]


def test_rotated_full_range_silent_and_odd_sizes(engine, tmp_path):
    plain = make(tmp_path / "p.mp4", "-f", "lavfi", "-i", "testsrc=s=640x360:d=1")
    rot = make(tmp_path / "rot.mp4", "-display_rotation", "90", "-i", str(plain), "-c", "copy")
    full = make(tmp_path / "full.mp4", "-f", "lavfi", "-i", "color=white:s=1280x720:d=1", "-vf", "scale=out_range=pc:out_color_matrix=bt709,format=yuvj420p")
    odd = make(tmp_path / "odd.mov", "-f", "lavfi", "-i", "testsrc=s=641x361:d=1", "-c:v", "png")
    i = video.probe(rot)
    assert (i["width"], i["height"]) == (360, 640) and video.grab(i, 0).shape[:2] == (640, 360)
    assert video.grab(video.probe(full), .2).min() > 250
    done, end = run_export(engine, [{"path": str(p), "how": "auto"} for p in (rot, full, odd)], tmp_path, fmt="h264")
    assert end["done"] == 3, done
    o = video.probe(done[0]["out"])
    assert (o["width"], o["height"]) == (360, 640)
    assert o["audio"] == ""


def test_closing_the_app_mid_export_leaves_nothing_behind(clips, tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    env = {**os.environ, "GURT_DATA": str(tmp_path), "PYTHONPATH": str(ROOT / "engine")}
    p = subprocess.Popen([sys.executable, "-m", "gurt_engine.server"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, env=env)
    p.stdin.write((json.dumps({"id": 1, "cmd": "export", "args": {"jobs": [{"path": str(clips[0]), "grade": None}], "out": str(out)}}) + "\n").encode())
    p.stdin.flush()
    for _ in range(100):
        time.sleep(.1)
        if list(out.iterdir()):
            break
    assert list(out.iterdir())
    p.stdin.close()
    p.wait(20)
    assert not list(out.iterdir())


def test_locked_or_vanished_clip_is_reported(engine, clips, tmp_path):
    import shutil
    p = tmp_path / "gone.mp4"
    shutil.copy(clips[0], p)
    engine.do_open(str(p))
    p.unlink()
    done, end = run_export(engine, [{"path": str(p), "grade": None}], tmp_path)
    assert end["failed"] == 1 and "isn't there" in done[0]["error"]


def test_truncated_clip_does_not_hang(engine, clips, tmp_path):
    p = tmp_path / "cut.mkv"
    make(p, "-i", str(clips[0]), "-c", "copy")
    data = p.read_bytes()
    p.write_bytes(data[: len(data) // 2])
    r = engine.handle({"id": 1, "cmd": "open", "args": {"path": str(p)}})
    assert "ok" in r and r["ok"]["frames"]


def test_for_resolve_copy_keeps_ilog_colors(engine, tmp_path):
    src = make(tmp_path / "s.mp4", "-i", str(ROOT / "data/desert_ilog_sample.mp4"), "-t", "1", "-vf", "scale=1920:1080", "-c:v", "libx265", "-crf", "12", "-x265-params", "log-level=error", "-c:a", "copy")
    assert video.probe(src)["codec"] == "hevc"
    done, _ = run_export(engine, [{"path": str(src), "how": "raw"}], tmp_path, fmt="h264")
    o = video.probe(done[0]["out"])
    assert (o["codec"], o["pix"], o["audio"], o["width"]) == ("h264", "yuv420p", "aac", 1920)
    a, b = (video.grab(video.probe(p), .5).astype(float) for p in (src, done[0]["out"]))
    assert np.abs(a.mean((0, 1)) - b.mean((0, 1))).max() < .5 and np.abs(a - b).mean() < 1.5
    assert analysis.detect_mode(analysis.sample([b.astype(np.uint8)])) == "log"


def test_smaller_files_hold_their_bitrate_on_hard_footage(engine, tmp_path):
    src = make(tmp_path / "s.mp4", "-f", "lavfi", "-i", "testsrc2=s=1920x1080:r=30:d=4", "-vf", "noise=alls=25:allf=t,format=yuv420p", "-preset", "ultrafast", "-crf", "10")
    size = {}
    for small in (True, False):
        done, _ = run_export(engine, [{"path": str(src), "how": "raw"}], tmp_path, fmt="h264", small=small)
        size[small] = Path(done[-1]["out"]).stat().st_size
    target = 1920 * 1080 * 30 * .26 / 8 * 4
    print(size, target)
    assert size[True] < target * 1.35 and size[True] < size[False] * .7


def test_every_encoder_has_small_settings():
    for fmt, encs in (("h264", video.H264), ("h265", video.H265)):
        for name, *_ in encs:
            a = video.small_args(name, fmt, 3840, 2160, 30)
            assert "-maxrate" in a and len(a) % 2 == 0
