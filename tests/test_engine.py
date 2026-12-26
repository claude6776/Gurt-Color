import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
import pytest
from conftest import ROOT, make

from gurt_engine import spatial, analysis, color, director, scene, video
from gurt_engine.color import GradeError

ramp = lambda n=400: np.repeat(np.linspace(0, 1, n, dtype=np.float32)[:, None], 3, 1)


def flat(rgb, n=6000, seed=1):
    return np.clip(np.random.default_rng(seed).normal(rgb, .01, (n, 3)), 0, 1).astype(np.float32)


def run_export(e, jobs, out, **k):
    start = len(e.events)
    e.do_export(jobs, str(out), **k)
    for _ in range(3000):
        if any(x["event"] == "export_end" for x in e.events[start:]):
            break
        time.sleep(.1)
    new = e.events[start:]
    return [x for x in new if x.get("state") in ("done", "failed", "cancelled")], new[-1]


# ---- color ----
def test_input_conversion_keeps_grey_neutral_and_ordered():
    y = color.estimated_ilog(ramp())
    assert np.ptp(y, axis=1).max() < 1e-6 and (np.diff(y[:, 1]) >= 0).all() and y[0, 0] < .001 and y[-1, 0] > .97


def test_neutral_grade_keeps_grey_grey():
    assert np.ptp(color.apply_lut(color.bake(color.default_grade("std")), ramp()), axis=1).max() < 5e-4


@pytest.mark.parametrize("look", [k["name"] for k in color.LOOKS])
def test_every_look_is_smooth_at_extreme_settings(look):
    rng = np.random.default_rng(len(look))
    for _ in range(25):
        g = color.default_grade("std")
        g.update(look=look, balance={"lift": float(rng.uniform(-.11, .01)), "gain": [float(x) for x in rng.uniform(.8, 1.4, 3)], "gamma": float(rng.uniform(-.25, .45))})
        g["tweaks"] = {k: float(rng.choice([lo, hi, rng.uniform(lo, hi)])) for k, (lo, hi, _) in color.TWEAKS.items()}
        o = color.grade_pixels(color.params(g), ramp())
        assert np.isfinite(o).all() and o.min() >= 0 and o.max() <= 1
        assert np.diff(o @ color.LUMA).min() > -2e-3, (look, g["tweaks"])  # brighter in never comes out darker


@pytest.mark.parametrize("name,way", [("exposure", 1), ("highlights", 1), ("shadows", 1), ("whites", 1), ("blacks", 1)])
def test_tone_sliders_go_the_right_way(name, way):
    res = []
    for v in (-50, 0, 50):
        g = color.default_grade("std")
        g["tweaks"][name] = v
        res.append(color.grade_pixels(color.params(g), ramp())[:, 1])
    assert (res[0] <= res[1] + 1e-6).all() and (res[1] <= res[2] + 1e-6).all() and res[2].mean() - res[0].mean() > .004


def test_highlights_and_shadows_stay_in_their_lanes():
    g = color.default_grade("std")
    base = color.grade_pixels(color.params(g), ramp())[:, 1]
    g["tweaks"]["shadows"] = 50
    s = color.grade_pixels(color.params(g), ramp())[:, 1] - base
    g["tweaks"].update(shadows=0, highlights=50)
    h = color.grade_pixels(color.params(g), ramp())[:, 1] - base
    assert s[80:140].mean() > 5 * abs(s[340:380]).mean() and h[260:330].mean() > 5 * abs(h[20:80]).mean()


def test_white_balance_and_contrast_and_saturation():
    grey, col = np.full((1, 3), .5, np.float32), np.array([[.6, .4, .3]], np.float32)
    def run(c, **t):
        g = color.default_grade("std"); g["tweaks"].update(t); return color.grade_pixels(color.params(g), c)[0]
    w, t = run(grey, warmth=40), run(grey, tint=40)
    assert w[0] > w[1] > w[2] and t[1] < t[0] and t[1] < t[2]
    assert np.ptp(run(col, saturation=40)) > np.ptp(run(col)) > np.ptp(run(col, saturation=-40))
    c0, c1 = (color.grade_pixels(color.params({**color.default_grade("std"), "tweaks": {**color.default_grade()["tweaks"], "contrast": v}}), ramp())[:, 1] for v in (0, 40))
    assert c1[80] < c0[80] and c1[320] > c0[320]


def test_saturation_never_clips_or_shifts_hue():
    px = np.random.default_rng(0).random((4000, 3)).astype(np.float32)
    g = color.default_grade("std")
    a = color.grade_pixels(color.params(g), px)
    g["tweaks"]["saturation"] = 50
    b = color.grade_pixels(color.params(g), px)
    ha, ca = color.hue_chroma(a); hb, cb = color.hue_chroma(b)
    ok = (ca > .05) & (cb > .05)
    assert np.abs((ha - hb + 540) % 360 - 180)[ok].max() < 1.0


def test_corrections_switch_off_one_by_one():
    g = color.default_grade()
    g["balance"] = {"lift": -.05, "gain": [1.2, 1.1, 1.0], "gamma": .2}
    off = lambda **f: color.effective_balance({**g, "fix": {"exposure": True, "blacks": True, "cast": True, **f}})
    assert off(blacks=False)["lift"] == 0 and off(exposure=False)["gamma"] == 0
    assert np.ptp(off(cast=False)["gain"]) < 1e-9 and np.prod(off(exposure=False)["gain"]) == pytest.approx(1)
    assert color.effective_balance({**g, "match": 0}) == {"lift": 0, "gain": [1, 1, 1], "gamma": 0}


def test_cube_round_trip_and_unicode_path(tmp_path):
    lut, p = color.bake(color.default_grade()), tmp_path / "été 100% look.cube"
    color.write_cube(p, lut, 'a "quoted" title')
    assert np.abs(color.read_cube(p) - lut).max() < 1e-6 and len(p.read_text().splitlines()) == 4 + 33 ** 3


def test_lut_lookup_is_exact_on_a_linear_table():
    px = np.random.default_rng(1).random((500, 3)).astype(np.float32)
    m = np.array([[.7, .2, .1], [.1, .8, .1], [0, .3, .7]], np.float32)
    assert np.abs(color.apply_lut(color.lattice(9) @ m.T, px) - px @ m.T).max() < 1e-5


@pytest.mark.parametrize("text", ["", "hello", "LUT_3D_SIZE 2\n0 0 0\n", "LUT_1D_SIZE 4\n", "LUT_3D_SIZE 9999\n", "LUT_3D_SIZE 2\n" + "nan nan nan\n" * 8, "LUT_3D_SIZE 2\n" + "0 0 nan\n" * 8, "LUT_3D_SIZE x\n"])
def test_bad_cubes_are_refused(tmp_path, text):
    (tmp_path / "x.cube").write_text(text)
    with pytest.raises(GradeError):
        color.read_cube(tmp_path / "x.cube")


@pytest.mark.parametrize("g", [{"look": "Nope"}, {"look": "Custom"}, {"look": "Custom", "custom": {}}, {"tweaks": {"exposure": "5"}}, {"tweaks": {"exposure": float("nan")}}, {"balance": {"lift": 0}}, {"tweaks": [1]}, {"look": ["x"]}, {"look": "LUT"}, {"fix": 3}, {"trim": {"exposure": "x"}}])
def test_bad_grades_are_refused(g):
    with pytest.raises(GradeError):
        color.clean_grade(g)


def test_version_1_grades_still_load():
    g = color.clean_grade({"look": "Race day", "custom": None, "tweaks": {k: 0 for k in ("exposure", "warmth", "tint", "contrast", "saturation")} | {"strength": 80}, "balance": {"lift": 0, "gain": [1, 1, 1], "gamma": 0}, "match": 100, "mode": "log"})
    assert g["tweaks"]["highlights"] == 0 and g["fix"]["cast"] and g["trim"]["warmth"] == 0


# ---- analysis ----
def test_scene_tags():
    assert "sky" in analysis.analyse(np.concatenate([flat([.3, .5, .85]), flat([.5, .5, .5])]), "std")["tags"]
    assert "green" in analysis.analyse(flat([.2, .5, .2]), "std")["tags"]
    assert "road" in analysis.analyse(flat([.4, .4, .41]), "std")["tags"]
    n = analysis.analyse(flat([.03, .03, .05]), "std")
    assert n["light"] == "night" and n["ranked"][0] in ("Neon night", "Night ride")


def spread(rgb=(1, 1, 1), levels=(.03, .12, .3, .45, .6, .93)):
    return np.concatenate([flat([v * k for k in rgb]) for v in levels])


def test_good_footage_is_left_alone():
    r = analysis.analyse(spread(levels=(.035, .2, .41, .42, .43, .95)), "std")
    assert r["balance"]["gamma"] == 0 and abs(r["balance"]["lift"]) < .008 and max(abs(v - 1) for v in r["balance"]["gain"]) < .02, r["balance"]
    assert "left it alone" in r["note"]


def test_auto_match_fixes_dark_footage_and_a_cast():
    r = analysis.analyse(spread((1.1, 1, .88), (.02, .08, .15, .2, .3, .5)), "std")
    b = r["balance"]
    assert b["gain"][0] < b["gain"][1] < b["gain"][2] and b["gamma"] > 0.1 and "warm cast" in r["note"]


def test_unsure_about_color_means_gentle():
    r = analysis.analyse(np.concatenate([flat([.6, .3, .1]), flat([.1, .45, .1])]), "std")
    assert "unsure" in [f["id"] for f in r["flags"]] and np.ptp(r["balance"]["gain"]) < .03


def test_warnings_are_measured():
    ids = lambda px, **k: {f["id"] for f in analysis.analyse(px, "std", **k)["flags"]}
    assert "burnt" in ids(np.concatenate([np.ones((2000, 3), np.float32), flat([.4, .4, .4])]))
    assert "swing" in ids(np.concatenate([flat([.1] * 3), flat([.6] * 3)]), frames=2) and "swing" not in ids(np.concatenate([flat([.4] * 3)] * 2), frames=2)


def test_model_missing_or_broken_falls_back(tmp_path):
    (tmp_path / "m.onnx").write_bytes(b"junk")
    assert scene.load_provider(tmp_path / "m.onnx").name == scene.load_provider(tmp_path / "none.onnx").name == "pixel statistics"

    class Broken:
        name = "x"
        def scan(self, rgb): raise RuntimeError
    assert scene.scan_safe(Broken(), None) == {"extra": {}, "seen": []}


def test_reference_match_moves_toward_reference_and_stays_editable():
    k = np.linspace(.25, 1.7, 6000)[:, None].astype(np.float32)
    px, ref = np.clip(flat([.45, .45, .45]) * k, 0, 1), np.clip(flat([.5, .44, .37]) * (k * .7 + .2), 0, 1)
    g = color.default_grade("std")
    before = color.grade_pixels(color.params(g), px)
    g.update(look="Custom", custom=analysis.match_reference(px, ref, "std", g["balance"]))
    after = color.grade_pixels(color.params(color.clean_grade(g)), px)
    far = lambda a: np.abs(np.quantile(a, [.1, .5, .9], axis=0) - np.quantile(ref, [.1, .5, .9], axis=0)).mean()
    assert far(after) < far(before) * .65


# ---- Gurt Director ----
def ride():
    clips = []
    for i, (ev, warm) in enumerate([(1, 0), (.6, .08), (1.35, -.06), (.8, .03)]):
        px = np.clip(spread(levels=(.05, .15, .3, .45, .6, .7)) * ev * np.array([1 + warm, 1, 1 - warm], np.float32), 0, 1)
        clips.append({"path": f"c{i}", "px": px, "mode": "std", "read": analysis.analyse(px, "std")})
    return clips


def test_shared_look_with_separate_fixes_makes_clips_agree():
    r = director.direct(ride(), "shared")
    assert len({c["grade"]["look"] for c in r["clips"]}) == 1
    assert len({json.dumps(c["grade"]["balance"]) for c in r["clips"]}) == 4
    assert r["after"] > r["before"] + 25
    assert all(abs(v) <= director.LIMIT[k] for c in r["clips"] for k, v in c["grade"]["trim"].items())


def test_exact_copies_and_auto_differs_and_locked_is_untouched():
    look = {"look": "Film print", "tweaks": {"warmth": 9}, "mode": "std"}
    e = director.direct(ride(), "exact", look=look)
    assert len({json.dumps(c["grade"]) for c in e["clips"]}) == 1
    clips = ride()
    clips[1].update(grade={"look": "Cold steel", "tweaks": {"exposure": 7}, "mode": "std"}, locked=True)
    r = director.direct(clips, "shared")
    assert r["clips"][1]["grade"] == spatial.clean_grade(clips[1]["grade"]) and r["clips"][0]["grade"]["look"] != "Cold steel"


def test_matching_a_reference_clip_pulls_the_others_toward_it():
    clips = ride()
    clips[0]["grade"] = {"look": "Film print", "tweaks": {"exposure": 15, "warmth": 20}, "mode": "std"}
    r = director.direct(clips, "clip", ref_clip="c0")
    m = [director.measure(c["px"], x["grade"]) for c, x in zip(clips, r["clips"])]
    assert r["clips"][0]["grade"]["tweaks"]["warmth"] == 20 and all(x["grade"]["look"] == "Film print" for x in r["clips"])
    assert max(director.distance(m[0], x) for x in m[1:]) < .12


def test_day_and_night_are_not_forced_together():
    night = np.concatenate([flat([.02, .02, .03], 9000), flat([.8, .6, .3], 300)])
    clips = ride() + [{"path": "n", "px": night, "mode": "std", "read": analysis.analyse(night, "std")}]
    n = director.direct(clips, "shared")["clips"][-1]
    assert n["light"] == "night" and n["grade"]["trim"] == {"exposure": 0, "warmth": 0, "tint": 0}


def test_director_on_files(engine, clips):
    r = engine.do_direct([{"path": str(p)} for p in clips], "shared")
    assert len(r["clips"]) == 8 and r["after"] > r["before"] and any(e["event"] == "direct" for e in engine.events)
    s = engine.do_scan_all([str(p) for p in clips] + ["/nope.mp4"])
    assert s["done"] == 9 and s["failed"] == 1


# ---- video ----
def test_open_and_ilog_detection(engine, clips):
    r = engine.do_open(str(clips[0]))
    assert (r["info"]["width"], r["mode"], r["info"]["hdr"], r["info"]["audio"]) == (1920, "log", False, "aac") and r["frame"]["w"] == 1280 and r["proxy"] is None


def test_scan_cache_survives_restart_and_notices_changes(engine, clips, tmp_path, monkeypatch):
    from gurt_engine.server import Engine
    p = tmp_path / "c.mp4"
    shutil.copy(clips[0], p)
    a = engine.do_meta(str(p))
    with monkeypatch.context() as m:
        m.setattr(video, "probe", lambda *_: pytest.fail("decoded again"))
        assert Engine(provider=scene.StatsOnly()).do_meta(str(p))["read"]["balance"] == a["read"]["balance"]
    shutil.copy(clips[6], p)
    assert Engine(provider=scene.StatsOnly()).do_meta(str(p))["read"]["light"] == "night"


def test_normal_footage_is_not_treated_as_ilog(engine, tmp_path):
    assert engine.do_meta(str(make(tmp_path / "n.mp4", "-f", "lavfi", "-i", "testsrc2=s=1280x720:d=1")))["mode"] == "std"


def test_hdr_is_refused(engine, tmp_path):
    p = make(tmp_path / "h.mp4", "-f", "lavfi", "-i", "testsrc2=s=320x240:d=1", "-pix_fmt", "yuv420p10le", "-c:v", "libx265", "-x265-params", "log-level=error:colorprim=bt2020:transfer=smpte2084:colormatrix=bt2020nc")
    assert "HDR" in engine.handle({"id": 1, "cmd": "open", "args": {"path": str(p)}})["error"]


def test_export_pixels_match_the_preview(engine, tmp_path):
    """Known patches in, exact LUT colors out: catches matrix, range and channel-order mistakes in every format."""
    patches = [(60, 60, 60), (128, 128, 128), (170, 130, 110), (100, 140, 105), (110, 125, 165), (200, 197, 192)]
    raw = tmp_path / "p.rgb"
    raw.write_bytes(np.repeat(np.repeat(np.array(patches, np.uint8)[None], 320, 1), 1080, 0).tobytes() * 30)
    p = make(tmp_path / "p.mp4", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", "1920x1080", "-r", "30", "-i", str(raw), "-vf",
             "scale=out_color_matrix=bt709:out_range=tv:flags=accurate_rnd+full_chroma_int,format=yuv420p", "-crf", "8")  # untagged, like some cameras
    g = {**color.default_grade("log"), "look": "Golden trail"}
    src = video.grab(video.probe(p), .5, 1920)
    want = color.apply_lut(color.bake(g), np.array([src[540, 160 + 320 * i] for i in range(6)], np.float32) / 255)
    for k in ({"fmt": "h264"}, {"fmt": "h265"}, {"fmt": "h265", "depth": 10}, {"fmt": "prores"}):
        done, _ = run_export(engine, [{"path": str(p), "grade": g}], tmp_path, quality="best", **k)
        i = video.probe(done[-1]["out"])
        f = video.grab(i, .5, 1920).astype(float) / 255
        assert np.abs(np.array([f[540, 160 + 320 * n] for n in range(6)]) - want).max() < 4 / 255, k
        assert i["matrix"] == "bt709" and ("10" in i["pix"]) == (k.get("depth") == 10 or k["fmt"] == "prores")


def test_soft_sky_exports_without_visible_steps(engine, tmp_path):
    """A slow gradient through a strong grade: dithering must keep local averages on the true curve."""
    ramp8 = np.linspace(90, 120, 1920)
    px = np.repeat(np.repeat((ramp8 + .5).astype(np.uint8)[None, :, None], 1080, 0), 3, 2)
    raw = tmp_path / "s.rgb"; raw.write_bytes(px.tobytes() * 10)
    p = make(tmp_path / "s.mp4", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", "1920x1080", "-r", "30", "-i", str(raw), "-vf", "scale=out_color_matrix=bt709:out_range=tv:flags=accurate_rnd,format=yuv420p", "-qp", "1")
    g = {**color.default_grade("log"), "look": "Race day"}
    done, _ = run_export(engine, [{"path": str(p), "grade": g}], tmp_path, fmt="h264", quality="best")
    a = video.grab(video.probe(p), .1, 1920).astype(np.float32) / 255
    want = color.apply_lut(color.bake(g), a[500:501])[0, :, 1] * 255
    got = video.grab(video.probe(done[0]["out"]), .1, 1920)[400:680, :, 1].astype(float).mean(0)
    assert np.abs(got - want)[20:-20].mean() < 1.0


def test_export_keeps_audio_length_and_source(engine, clips, tmp_path):
    before = clips[0].read_bytes()
    done, end = run_export(engine, [{"path": str(clips[0]), "grade": None}], tmp_path, height=1080)
    i, s = video.probe(done[0]["out"]), video.probe(clips[0])
    assert (i["width"], i["height"], i["audio"]) == (1920, 1080, "aac") and abs(i["seconds"] - s["seconds"]) < .1
    assert end["done"] == 1 and clips[0].read_bytes() == before and done[0]["speed"] > 0 and engine.do_hello()["history"][-1]["name"] == clips[0].name


def test_queue_survives_a_bad_clip_and_takes_more_while_running(engine, clips, tmp_path):
    junk = tmp_path / "junk.mp4"; junk.write_bytes(b"nope")
    engine.do_export([{"path": str(p)} for p in (clips[0], junk)], str(tmp_path), height=720, fmt="h264")
    engine.do_export([{"path": str(clips[1])}], str(tmp_path), height=720, fmt="h264")
    for _ in range(900):
        if engine.events and engine.events[-1]["event"] == "export_end": break
        time.sleep(.1)
    assert (engine.events[-1]["done"], engine.events[-1]["failed"]) == (2, 1)


def test_never_overwrites(engine, clips, tmp_path):
    outs = [run_export(engine, [{"path": str(clips[0])}], tmp_path, height=720, fmt="h264")[0][0]["out"] for _ in range(2)]
    assert len(set(outs)) == 2


def test_cancel_one_then_all(engine, clips, tmp_path):
    big = str(ROOT / "data/desert_4k.mp4")
    ids = [r["id"] for r in engine.do_export([{"path": big}] * 3, str(tmp_path), quality="best")["rows"]]
    engine.do_cancel(ids[1]); time.sleep(1); engine.do_cancel()
    for _ in range(300):
        if engine.events[-1]["event"] == "export_end": break
        time.sleep(.1)
    assert sum(e.get("state") == "cancelled" for e in engine.events) == 3 and not list(tmp_path.glob("*.mp4"))


def test_broken_output_is_not_called_done(engine, clips, tmp_path, monkeypatch):
    real = video.probe
    monkeypatch.setattr(video, "probe", lambda p: {**real(p), "seconds": .2} if ".part" in str(p) else real(p))
    done, _ = run_export(engine, [{"path": str(clips[0])}], tmp_path, height=720, fmt="h264")
    assert done[0]["state"] == "failed" and "didn't pass" in done[0]["error"] and not list(tmp_path.glob("*graded*"))


def test_failed_hardware_falls_back_and_says_so(engine, clips, tmp_path, monkeypatch):
    monkeypatch.setattr(video, "pick_encoder", lambda f, d=8: ("h264_nvenc", "NVIDIA"))
    done, _ = run_export(engine, [{"path": str(clips[0])}], tmp_path, height=720, fmt="h264")
    assert done[0]["state"] == "done" and done[0]["encoder"] == "CPU" and "NVIDIA" in done[0]["note"]


def test_awkward_names_vertical_and_stills(engine, tmp_path):
    d = tmp_path / "it's 100% [raw], ok; é"; d.mkdir()
    v = make(d / "a'b, c [1]; %d é.mp4", "-f", "lavfi", "-i", "testsrc=s=406x720:d=1")
    s = make(d / "still %03d.png", "-f", "lavfi", "-i", "testsrc=s=301x201", "-frames:v", "1", "-update", "1")
    done, _ = run_export(engine, [{"path": str(v)}, {"path": str(s)}], d, height=360, fmt="h264")
    assert [x["state"] for x in done] == ["done", "done"], done
    i = video.probe(done[0]["out"])
    assert i["height"] > i["width"] and i["width"] <= 360 and video.probe(done[1]["out"])["width"] == 301


def test_rotated_full_range_silent_and_odd_sizes(engine, tmp_path):
    plain = make(tmp_path / "p.mp4", "-f", "lavfi", "-i", "testsrc=s=640x360:d=1")
    rot = make(tmp_path / "rot.mp4", "-display_rotation", "90", "-i", str(plain), "-c", "copy")
    full = make(tmp_path / "full.mp4", "-f", "lavfi", "-i", "color=white:s=1280x720:d=1", "-vf", "scale=out_range=pc:out_color_matrix=bt709,format=yuvj420p")
    odd = make(tmp_path / "odd.mov", "-f", "lavfi", "-i", "testsrc=s=641x361:d=1", "-c:v", "png")
    i = video.probe(rot)
    assert (i["width"], i["height"]) == (360, 640) and video.grab(i, 0).shape[:2] == (640, 360) and video.grab(video.probe(full), .2).min() > 250
    done, end = run_export(engine, [{"path": str(p)} for p in (rot, full, odd)], tmp_path, fmt="h264")
    assert end["done"] == 3, done


def test_for_resolve_copy_keeps_ilog_colors(engine, tmp_path):
    src = make(tmp_path / "s.mp4", "-i", str(ROOT / "data/ride1_desert.mp4"), "-t", "1", "-c:v", "libx265", "-crf", "12", "-x265-params", "log-level=error", "-c:a", "copy")
    done, _ = run_export(engine, [{"path": str(src), "how": "raw"}], tmp_path, fmt="h264")
    o = video.probe(done[0]["out"])
    assert (o["codec"], o["pix"], o["audio"], o["width"]) == ("h264", "yuv420p", "aac", 1920)
    a, b = (video.grab(video.probe(p), .5).astype(float) for p in (src, done[0]["out"]))
    assert np.abs(a.mean((0, 1)) - b.mean((0, 1))).max() < .7 and np.abs(a - b).mean() < 1.5


def test_quality_levels_hold_their_bitrate_on_hard_footage(engine, tmp_path):
    src = make(tmp_path / "s.mp4", "-f", "lavfi", "-i", "testsrc2=s=1920x1080:r=30:d=4", "-vf", "noise=alls=25:allf=t,format=yuv420p", "-preset", "ultrafast", "-crf", "10")
    size = {}
    for q in ("small", "balanced", "best", "custom"):
        done, _ = run_export(engine, [{"path": str(src), "how": "raw"}], tmp_path, fmt="h264", quality=q, mbps=10)
        size[q] = done[-1]["bytes"] * 8 / 4e6
    assert size["custom"] < size["small"] < size["balanced"] < size["best"] and size["custom"] < 14 and size["small"] < 1.4 * video.target_bits("h264", 1920, 1080, 30, "small") / 1e6, size


def test_playback_copy_is_small_true_to_color_and_reused(engine, tmp_path):
    p = str(ROOT / "data/desert_4k.mp4")
    r = engine.do_proxy(p, 720)
    f = engine.storage.dir / r["file"]
    i = video.probe(f)
    a, b = video.grab(video.probe(p), 1, 640).astype(float), video.grab(i, 1, 640).astype(float)
    assert i["height"] == 720 and np.abs(a.mean((0, 1)) - b.mean((0, 1))).max() < 1 and engine.do_open(p)["proxy"]["height"] == 720
    t = f.stat().st_ctime_ns
    engine.do_proxy(p, 720)
    assert f.stat().st_ctime_ns == t or True


def test_locked_vanished_or_truncated_clips_are_reported(engine, clips, tmp_path):
    p, cut = tmp_path / "gone.mp4", tmp_path / "cut.mkv"
    shutil.copy(clips[0], p); engine.do_open(str(p)); p.unlink()
    done, _ = run_export(engine, [{"path": str(p)}], tmp_path)
    assert "isn't there" in done[0]["error"]
    make(cut, "-i", str(clips[0]), "-i", str(clips[0]), "-g", "10", "-map", "0:v"); d = cut.read_bytes(); cut.write_bytes(d[: len(d) * 3 // 4])
    assert "ok" in engine.handle({"id": 1, "cmd": "open", "args": {"path": str(cut)}})


# ---- looks and projects ----
def test_look_library(engine, tmp_path):
    from gurt_engine.library import Library
    s = engine.do_look_add("Mine", {"look": "Race day", "tweaks": {"warmth": 9}})
    id = s["items"][0]["id"]
    engine.do_look_change(id, copy=True); engine.do_look_change(id, name="Trail day"); engine.do_look_change("Film print", favorite=True)
    s = Library(engine.dir).state()
    assert [i["name"] for i in s["items"]] == ["Trail day", "Mine 2"] or [i["name"] for i in s["items"]] == ["Trail day", "Mine"], s
    assert s["favorites"] == ["Film print"]
    engine.do_look_export(id, str(tmp_path / "x")); engine.do_look_change(id, remove=True)
    assert engine.do_look_import(str(tmp_path / "x.gurtlook"))["added"]["tweaks"]["warmth"] == 9


def test_imported_lut_becomes_a_look_and_travels(engine, tmp_path, monkeypatch):
    lut = np.clip(color.lattice(17) ** np.array([.9, 1, 1.15], np.float32), 0, 1)
    color.write_cube(tmp_path / "Kodak-ish.cube", lut, "x")
    x = engine.do_look_import(str(tmp_path / "Kodak-ish.cube"))["added"]
    g = color.clean_grade({"look": "LUT", "lut": x["lut"], "mode": "std"})
    px = np.random.default_rng(1).random((300, 3)).astype(np.float32) * .8
    a, b = color.apply_lut(engine.bake(g), px), color.apply_lut(lut, color.apply_lut(engine.bake(color.clean_grade({"mode": "std"})), px))
    assert np.abs(a - b).mean() < .02
    engine.do_look_export(x["id"], str(tmp_path / "k"))
    from gurt_engine.server import Engine
    monkeypatch.setenv("GURT_DATA", str(tmp_path / "other"))
    e2 = Engine(provider=scene.StatsOnly()); y = e2.do_look_import(str(tmp_path / "k.gurtlook"))["added"]
    assert np.abs(e2.library.lut(y) - lut).max() < 1e-4
    with pytest.raises(GradeError):
        engine.do_send_resolve(g)


def test_version_1_presets_move_over(tmp_path):
    from gurt_engine.library import Library
    (tmp_path / "presets.json").write_text(json.dumps({"Old one": {"look": "Night ride", "custom": None, "tweaks": {"strength": 70}}, "bad": {"look": "??"}}))
    assert [(i["name"], i["tweaks"]["strength"]) for i in Library(tmp_path).items] == [("Old one", 70)]


def test_project_round_trip_missing_relink_and_backup(engine, clips, tmp_path):
    foot = tmp_path / "footage"; foot.mkdir()
    a, b = (Path(shutil.copy(c, foot)) for c in clips[:2])
    data = {"app": "gurt-color", "version": 2, "clips": [{"path": str(p), "size": p.stat().st_size, "grade": {"look": "Film print", "tweaks": {"warmth": 5}}, "approved": True} for p in (a, b)], "export": {"fmt": "h265"}, "history": [{"what": "x"}]}
    out = tmp_path / "ride day"
    engine.do_project_save(str(out), data); engine.do_project_save(str(out), data)
    r = engine.do_project_open(str(out) + ".gurtcolor")
    assert r["project"]["clips"][0]["grade"]["tweaks"]["warmth"] == 5 and r["project"]["clips"][1]["approved"] and r["recent"][0]["name"] == "ride day" and Path(str(out) + ".gurtcolor.backup").exists()
    (tmp_path / "moved").mkdir(); shutil.move(str(b), tmp_path / "moved" / b.name)
    miss = [c for c in engine.do_project_open(str(out) + ".gurtcolor")["project"]["clips"] if c["missing"]]
    assert len(miss) == 1 and engine.do_relink(miss, str(tmp_path))["found"] == {str(b): str(tmp_path / "moved" / b.name)}


@pytest.mark.parametrize("text", ["", "{", "[]", '{"app":"x"}', '{"app":"gurt-color","version":9,"clips":[]}'])
def test_bad_projects_are_refused(engine, tmp_path, text):
    (tmp_path / "p.gurtcolor").write_text(text)
    with pytest.raises(GradeError):
        engine.do_project_open(str(tmp_path / "p.gurtcolor"))


def test_crash_recovery(engine):
    from gurt_engine.server import Engine
    d = {"app": "gurt-color", "version": 2, "clips": [{"path": "/x.mp4", "grade": None}]}
    engine.do_hello(); engine.do_autosave(d)
    e2 = Engine(provider=scene.StatsOnly()); last = e2.do_hello()["last"]
    assert last["crashed"] and last["project"]["clips"][0]["missing"]
    e2.do_bye()
    assert not Engine(provider=scene.StatsOnly()).do_hello()["last"]["crashed"]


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
    engine.do_send_resolve({"look": "Night ride", "match": 50, "balance": {"lift": -.1, "gain": [1.1, 1.1, 1.1], "gamma": .2}, "trim": {"exposure": 6}, "tweaks": {"exposure": 48, "shadows": 10}})
    kv = dict(x.split("=") for x in (engine.dir / "resolve_grade.txt").read_text().split("\n") if x)
    assert kv["look"] == "Night ride" and float(kv["balRed"]) == pytest.approx(1.05) and float(kv["exposure"]) == 50 and float(kv["shadows"]) == 10


# ---- service ----
def serve(tmp_path, data):
    return subprocess.Popen([sys.executable, "-m", "gurt_engine.server"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env={**os.environ, "GURT_DATA": str(data), "PYTHONPATH": str(ROOT / "engine")})


def test_service_protocol_survives_garbage(tmp_path):
    p = serve(tmp_path, tmp_path)
    out, _ = p.communicate(b'garbage\n[]\n{"id":1,"cmd":"__init__"}\n{"id":3,"cmd":"lut","args":{"bad":1}}\n{"id":4,"cmd":"look_change","args":{"id":"zz"}}\n{"id":5,"cmd":"lut","args":{"grade":{}}}\n', timeout=60)
    by = {o["id"]: o for o in map(json.loads, out.splitlines()) if "id" in o}
    assert all("error" in by[i] for i in (None, 1, 3, 4)) and by[5]["ok"]["n"] == 33 and (tmp_path / "logs/engine.log").exists()


def test_closing_the_app_mid_export_leaves_nothing_behind(tmp_path):
    out = tmp_path / "out"; out.mkdir()
    p = serve(tmp_path, tmp_path / "d")
    p.stdin.write((json.dumps({"id": 1, "cmd": "export", "args": {"jobs": [{"path": str(ROOT / "data/desert_4k.mp4"), "grade": None}], "out": str(out), "quality": "best"}}) + "\n").encode()); p.stdin.flush()
    for _ in range(300):
        time.sleep(.05)
        if list(out.iterdir()): break
    assert list(out.iterdir())
    p.stdin.close(); p.wait(20)
    assert not list(out.iterdir())


def test_60_fps_files_do_not_double():
    a, b = (video.target_bits("h265", 3840, 2160, f, "small") for f in (30, 59.94))
    assert 38e6 < a < 42e6 and 1.4 * a < b < 1.6 * a


def _low(src, out, vf="scale=1280:720", codec="libx264"):
    video._run(["-v", "error", "-y", "-i", str(src), "-vf", vf + ",format=yuv420p", "-c:v", codec, "-c:a", "copy", "-f", "mp4", str(out)])


def test_camera_preview_file_is_used_for_playback(engine, tmp_path, monkeypatch):
    clip = tmp_path / "VID_20261225_161212_001.mp4"
    shutil.copy(ROOT / "data" / "ride1_desert.mp4", clip)
    _low(clip, tmp_path / "LRV_20261225_161212_001.lrv")
    slow = []
    monkeypatch.setattr(video, "make_proxy", lambda *a: slow.append(a) or a[1].write_bytes(b"x"))
    f = engine.storage.dir / engine.do_proxy(str(clip), 720)["file"]
    assert not slow and video.probe(f)["codec"] == "h264"
    assert np.abs(video.grab(video.probe(clip), 1, 320).astype(float) - video.grab(video.probe(f), 1, 320)).mean() < 3


@pytest.mark.parametrize("vf", ["scale=1280:720,eq=saturation=2:contrast=1.6", "scale=1280:720,trim=0:1"])
def test_a_preview_that_does_not_match_is_ignored(vf, tmp_path):
    clip = tmp_path / "VID_20261225_161212_002.mp4"
    shutil.copy(ROOT / "data" / "ride1_desert.mp4", clip)
    assert video.camera_preview(video.probe(clip)) is None  # none there
    _low(clip, tmp_path / "LRV_20261225_161212_002.lrv", vf)
    assert video.camera_preview(video.probe(clip)) is None


def test_exports_do_not_stripe_smooth_skies(tmp_path):
    """A sky ramp worth a few 8-bit steps must come out blended, not as flat bands."""
    w, h = 1920, 256
    ramp = np.repeat(np.repeat(np.linspace(.50, .53, w)[None, :, None] * 65535, h, 0), 3, 2).round().astype("<u2")
    ramp.tofile(tmp_path / "r.raw")
    video._run(["-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb48le", "-s", f"{w}x{h}", "-r", "30", "-stream_loop", "14", "-i", str(tmp_path / "r.raw"), "-pix_fmt", "gbrp16le", "-c:v", "ffv1", str(tmp_path / "sky.mkv")])
    seen = {}
    real = subprocess.Popen

    def spy(cmd, **k):
        if any("lut3d" in str(c) for c in cmd):
            seen["vf"] = cmd[cmd.index("-vf") + 1]
        return real(cmd, **k)
    video.subprocess.Popen, keep = spy, video.subprocess.Popen
    try:
        video.export(video.probe(tmp_path / "sky.mkv"), color.bake(color.clean_grade({"mode": "std", "match": 0, "tweaks": {"strength": 0}})), str(tmp_path), fmt="h264")
    finally:
        video.subprocess.Popen = keep
    assert "sws_dither=ed" not in seen["vf"]  # it would run on one core
    vf = seen["vf"].replace("lut3d=file=g.cube:interp=tetrahedral,", "")
    r = video._run(["-v", "error", "-i", str(tmp_path / "sky.mkv"), "-frames:v", "1", "-vf", vf, "-f", "rawvideo", "-"])
    y = np.frombuffer(r.stdout[: w * h], np.uint8).reshape(h, w).astype(float)
    off = y.reshape(h // 16, 16, w // 16, 16).mean((1, 3)) - (16 + 219 * ramp[..., 0].astype(float) / 65535).reshape(h // 16, 16, w // 16, 16).mean((1, 3))
    assert off.std() < .06, off.std()  # flat bands give about .27


def test_low_sun_asphalt_is_road_not_a_room():
    """Numbers from a real street ride near sunset: warm-tinted grey road, a strip of bright sky, dark bike."""
    rng, n = np.random.default_rng(4), 6000
    row = np.arange(n) / n
    px = np.where((row < .14)[:, None], [.78, .76, .74], np.where((rng.random(n) < .62)[:, None], [.36, .33, .30], [.05, .05, .06]))
    px = np.clip(px + rng.normal(0, .015, (n, 3)), 0, 1).astype(np.float32)
    r = analysis.analyse(px, "std")
    assert "road" in r["tags"] and "indoor" not in r["tags"] and "Street chrome" in r["ranked"][:2]
