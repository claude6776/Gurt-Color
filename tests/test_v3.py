"""Version 3: masks, tracking, scenes, trimming, layered looks, storage and moving up from version 2. Everything here is made up, no real footage."""
import base64, copy, json, os, shutil, sys, time
from pathlib import Path

import cv2
import numpy as np
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "engine"))
from gurt_engine import color, layers, plan, projects, quality, reference, scenes, server, spatial, track, tracks, video
from gurt_engine.native import Renderer
from gurt_engine.storage import Storage


@pytest.fixture
def engine(tmp_path, monkeypatch):
    monkeypatch.setenv("GURT_DATA", str(tmp_path / "data"))
    return server.Engine(lambda m: None)


def write(path, frames, fps=30, audio=True):
    h, w = frames[0].shape[:2]
    raw = path.with_suffix(".rgb"); raw.write_bytes(b"".join(f.astype(np.uint8).tobytes() for f in frames))
    a = ["-f", "lavfi", "-i", f"sine=440:duration={len(frames) / fps}"] if audio else []
    r = video._run(["-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{w}x{h}", "-r", str(fps), "-i", str(raw), *a, "-c:v", "libx264", "-qp", "8", "-pix_fmt", "yuv420p", "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-c:a", "aac", str(path)])
    raw.unlink(); assert r.returncode == 0, r.stderr
    return path


rng = np.random.default_rng(3)
GROUND = cv2.GaussianBlur(rng.integers(60, 150, (540, 900, 3)).astype(np.uint8), (0, 0), 1.6)


def thing(size=70):
    """An orange plate with markings, about the size a fender is."""
    a = np.zeros((size, size, 3), np.uint8); a[:] = (205, 88, 40)
    cv2.rectangle(a, (10, 12), (size - 14, 22), (240, 235, 225), -1); cv2.circle(a, (size // 2, size - 22), 11, (30, 26, 24), -1); cv2.line(a, (8, size - 8), (size - 8, size - 34), (60, 20, 10), 3)
    return a


def ride(n=90, gone=None, w=640, h=360, light=False):
    """The plate bounces around over ground that slides the other way. Returns frames and where its middle was."""
    out, at, p = [], [], thing()
    for i in range(n):
        x, y = 320 + 150 * np.sin(i / 14), 210 + 60 * np.sin(i / 5.0)
        f = GROUND[60 + i // 3:60 + i // 3 + h, (3 * i) % 250:(3 * i) % 250 + w].copy()
        if not (gone and gone[0] <= i < gone[1]):
            X, Y = int(round(x)) - 35, int(round(y)) - 35
            f[Y:Y + 70, X:X + 70] = p
        if light:
            f = np.clip(f * (1 + .3 * np.sin(i / 20)), 0, 255).astype(np.uint8)
        out.append(f); at.append((x / h, y / h))
    return out, np.array(at)


def region(x, y, w, h, aspect=16 / 9):
    W, H = spatial.raster_size(aspect); X, Y = np.meshgrid((np.arange(W) + .5) / H, (np.arange(H) + .5) / H)
    r = np.zeros(20); r[:10] = 0, x, y, 1, 0, w, h, 2, .02, 1
    return spatial.mask_weight(r, None, np.zeros((H, W, 3)), X, Y, aspect).astype(np.float32)


# ---- masks ----
def test_version_2_grades_mean_exactly_the_same():
    old = {"mode": "log", "look": "Golden trail", "tweaks": {"exposure": 7}}
    g = color.clean_grade(old) if "masks" in color.clean_grade(old) else spatial.clean_grade(old)
    assert not spatial.is_spatial(g) and not spatial.effects(g) and g["masks"] == [] and g["vignette"]["amount"] == 0


@pytest.mark.parametrize("kind", ["ellipse", "rect", "polygon", "brush", "sky", "road"])
def test_fast_renderer_equals_the_reference(kind):
    m = spatial.new_mask(kind); m.update(x=.4, y=.55, w=.2, h=.15, rot=20, feather=40, invert=kind == "rect", opacity=80)
    m["adj"].update(exposure=20, saturation=-15, detail=20)
    if kind == "polygon": m["points"] = [[.2, .3], [.6, .35], [.5, .8]]
    if kind == "brush": m["strokes"] = [{"erase": False, "size": .15, "pts": [[.2, .4], [.7, .6]]}, {"erase": True, "size": .06, "pts": [[.45, .4], [.45, .7]]}]
    g = spatial.clean_grade({"mode": "std", "masks": [m], "detail": {"detail": 30, "texture": 20, "sharpen": 10}, "vignette": {"amount": 40, "x": 40}})
    f = np.clip(cv2.resize(GROUND[:360, :640], (640, 360)).astype(np.float32) / 255 + np.linspace(.3, -.2, 360)[:, None, None], 0, 1).astype(np.float32)
    p = plan.Plan(g, [], conv=None, lut_of=lambda g: None, tracks={}, curve=None, aspect=640 / 360, size=33)
    luts, *rest = p.at(0)
    fast, slow = Renderer(2).rgb(f, luts, *rest, trilinear=True), spatial.render_reference(f, luts[..., :3], *rest)
    assert np.abs(fast - slow).max() < 2e-3


def test_a_mask_changes_only_its_area():
    m = spatial.new_mask("ellipse"); m.update(x=.25, y=.5, w=.15, h=.15, feather=20); m["adj"]["exposure"] = 30
    a, b = spatial.clean_grade({"mode": "std"}), spatial.clean_grade({"mode": "std", "masks": [m]})
    f = np.full((180, 320, 3), .4, np.float32); R = Renderer(1)
    draw = lambda g: R.rgb(f, *plan.Plan(g, [], conv=None, lut_of=lambda g: None, tracks={}, curve=None, aspect=320 / 180, size=33).at(0))
    d = np.abs(draw(a) - draw(b)).max(-1)
    assert d[90, 80] > .05 and d[:, 160:].max() < 1e-4


@pytest.mark.parametrize("bad", [{"kind": "star"}, {"kind": "ellipse", "x": "left"}, {"kind": "subject", "bitmap": {"w": 1e9, "h": 3, "data": "x"}}])
def test_broken_masks_are_refused(bad):
    with pytest.raises(color.GradeError):
        spatial.clean_grade({"masks": [bad]})


# ---- tracking ----
def follow(tmp_path, frames, at, t0, **k):
    i = video.probe(write(tmp_path / "ride.mp4", frames, audio=False)); x, y = at[int(round(t0 * 30))]
    tr = track.track_region(i, region(x, y, .09, .09), t0, 0, i["seconds"], **k)
    m = spatial.clean_mask({"kind": "ellipse", "x": x / (16 / 9), "y": y, "w": .09, "h": .09, "t": t0})
    got = np.array([spatial.pose_at(m, tr, n / 30, 16 / 9)[:2] for n in range(len(frames))])
    return tr, np.hypot(*(got - at).T)


@pytest.mark.parametrize("light", [False, True])
def test_tracking_forward_and_backward(tmp_path, light):
    frames, at = ride(light=light); tr, off = follow(tmp_path, frames, at, 1.5)
    assert np.median(off) < .015 and np.percentile(off, 95) < .05 and (tr["c"] >= spatial.LOST).mean() > .9


def test_tracking_admits_when_the_thing_is_gone(tmp_path):
    frames, at = ride(120, gone=(50, 85)); tr, off = follow(tmp_path, frames, at, .5)
    sure = np.interp(np.arange(120) / 30, tr["t"], tr["c"]) >= spatial.LOST
    assert sure[:45].mean() > .9 and sure[56:80].mean() < .1  # never claims to follow something that isn't there
    assert sure[95:].mean() > .7 and np.median(off[95:]) < .04  # and finds it again
    assert not (sure & (off > .12))[95:].any()


def test_a_fix_by_hand_holds_and_nothing_jumps():
    m = spatial.clean_mask({"kind": "ellipse", "x": .3, "y": .5, "w": .1, "h": .1, "t": 0, "keys": [{"t": 2, "x": .6, "y": .4, "s": 1.5, "rot": 10}]})
    p = np.array([spatial.pose_at(m, None, t, 1.5)[:3] for t in np.linspace(0, 3, 91)])
    assert np.allclose(p[60], [.9, .4, 1.5], atol=1e-3) and np.abs(np.diff(p, axis=0)).max() < .03


def test_masks_too_plain_to_follow_say_so(tmp_path):
    i = video.probe(write(tmp_path / "flat.mp4", [np.full((180, 320, 3), 120)] * 20, audio=False))
    with pytest.raises(color.GradeError, match="detail"):
        track.track_region(i, region(.8, .5, .1, .1), 0, 0, .6)


# ---- scenes ----
def test_cuts_are_found_and_steady_light_is_left_alone(tmp_path):
    a, b = GROUND[:180, :320], np.clip(GROUND[200:380, 300:620].astype(int) + 70, 0, 255)
    cut = video.probe(write(tmp_path / "cut.mp4", [a] * 180 + [b] * 180, audio=False)); same = video.probe(write(tmp_path / "same.mp4", [a] * 300, audio=False))
    f = scenes.confirm_cuts(cut, scenes.find(scenes.read(cut, None, "std"), 50))
    assert len(f) == 1 and abs(f[0]["t"] - 6) < .12 and scenes.find(scenes.read(same, None, "std"), 50) == []


def test_scenes_mix_smoothly():
    g = [spatial.clean_grade({"mode": "std", "tweaks": {"exposure": e}}) for e in (0, 30)]
    p = plan.Plan(g[0], plan.clean_cuts([{"t": 2, "blend": 1, "grade": g[1]}]), conv=None, lut_of=lambda g: None, tracks={}, curve=None, aspect=16 / 9, size=33)
    f = np.full((90, 160, 3), .4, np.float32); R = Renderer(1); y = np.array([R.rgb(f, *p.at(t)).mean() for t in np.linspace(1, 3, 61)])
    assert np.all(np.diff(y) >= -1e-5) and np.diff(y).max() < (y[-1] - y[0]) * .08 and np.ptp(y[:15]) < 1e-6 and np.ptp(y[-15:]) < 1e-6


# ---- export ----
def test_export_parts_scenes_and_masks(engine, tmp_path):
    frames, _ = ride(150); src, out = write(tmp_path / "clip.mp4", frames), tmp_path / "out"; out.mkdir()
    before = src.read_bytes()
    m = spatial.new_mask("ellipse"); m["adj"]["exposure"] = 25
    g = spatial.clean_grade({"mode": "std", "masks": [m], "vignette": {"amount": 40}}); h = spatial.clean_grade({"mode": "std", "tweaks": {"exposure": -20}})
    cuts, parts = [{"t": 2.5, "blend": .4, "grade": h, "why": ""}], [{"id": "a", "a": 1, "b": 3, "name": "jump", "on": True}, {"id": "b", "a": 3.5, "b": 4.5, "name": "", "on": True}, {"id": "c", "a": 0, "b": 1, "name": "", "on": False}]
    done = []; engine.send = lambda m: done.append(m) if m.get("event") in ("export", "export_end") else None
    rows = engine.do_export([{"path": str(src), "grade": g, "cuts": cuts, "segments": parts}], str(out), fmt="h264", quality="best")["rows"]
    assert len(rows) == 2 and {"color grade", "2 scenes", "1 mask", "vignette"} <= set(rows[0]["effects"])
    engine.worker and engine.worker.join(120)
    files = sorted(out.iterdir()); infos = [video.probe(f) for f in files]
    assert sorted(round(i["seconds"], 1) for i in infos) == [1.0, 2.0] and src.read_bytes() == before
    jump = video.probe(next(f for f in files if "jump" in f.name))
    for t in (.4, 1.4, 1.8):  # the right moment, with the right grade
        want = engine.do_still(str(src), 1 + t, g, cuts, width=640); want = np.frombuffer(base64.b64decode(want["rgb"]), np.uint8).reshape(want["h"], want["w"], 3)
        assert np.abs(video.grab(jump, t, 640).astype(float) - want).mean() < 3
    a = video._run(["-v", "error", "-i", str(next(f for f in files if "jump" in f.name)), "-vn", "-f", "f32le", "-ac", "1", "-"]).stdout
    assert abs(len(a) / 4 / 44100 - 2) < .08


def test_lut_export_says_what_it_leaves_out(engine, tmp_path):
    m = spatial.new_mask("ellipse"); m["adj"]["exposure"] = 25
    r = engine.do_export_lut({"mode": "std", "masks": [m], "vignette": {"amount": 30}}, str(tmp_path / "a.cube"))
    assert {"1 mask", "vignette"} <= set(r["left_out"]) and engine.do_export_lut({"mode": "std"}, str(tmp_path / "b.cube"))["left_out"] == []


# ---- looks ----
def test_layered_looks_come_and_go_without_touching_user_masks():
    mine = spatial.new_mask("rect"); mine.update(name="Mine"); mine["adj"]["warmth"] = 10
    g = layers.apply_look(spatial.clean_grade({"masks": [mine]}), "Gurt First Ride Pro", "Golden hour")
    assert g["layers"] and len(g["masks"]) > 1 and g["vignette"]["amount"] > 0
    h = layers.apply_look(g, "Clean natural")
    assert [m["name"] for m in h["masks"]] == ["Mine"] and h["vignette"]["amount"] == 0 and h["detail"]["detail"] == 0


def test_every_version_2_look_is_unchanged():
    want = json.loads((ROOT / "tests/looks_v2.json").read_text())
    for name, sums in want.items():
        cube = color.bake(spatial.clean_grade({"mode": "log", "look": name}), None, 17)
        assert np.allclose(cube[::4, ::4, ::4].ravel(), sums, atol=1e-4), name


# ---- storage ----
def test_storage_only_ever_deletes_its_own_copies(tmp_path):
    s = Storage(tmp_path); d = Path(s.state()["where"]); d.mkdir(parents=True, exist_ok=True)
    names = [f"{i:020x}-720.mp4" for i in range(4)]
    for i, n in enumerate(names):
        (d / n).write_bytes(b"x" * 1000); os.utime(d / n, (time.time() - 90 * 86400,) * 2 if i < 2 else None)
    (d / "My wedding.mp4").write_bytes(b"y" * 1000); (tmp_path / "autosave.gurtcolor").write_text("{}")
    s.change(days=3); s.tidy(); assert not (d / names[0]).exists() and (d / names[3]).exists()
    s.clear(); assert (d / "My wedding.mp4").exists() and (tmp_path / "autosave.gurtcolor").exists() and not (d / names[3]).exists()


# ---- moving up from version 2 ----
def test_version_2_projects_open_and_keep_a_copy(engine, tmp_path):
    clip = write(tmp_path / "a.mp4", [GROUND[:180, :320]] * 10)
    old = {"app": "gurt-color", "version": 2, "selected": str(clip), "clips": [{"path": str(clip), "size": clip.stat().st_size, "grade": {"mode": "std", "look": "Golden trail", "tweaks": {"exposure": 9}}, "approved": True, "favorite": True}]}
    p = tmp_path / "Ride.gurtcolor"; p.write_text(json.dumps(old))
    r = engine.do_project_open(str(p)); c = r["project"]["clips"][0]
    assert c["grade"]["look"] == "Golden trail" and c["grade"]["tweaks"]["exposure"] == 9 and c["approved"] and c["favorite"]
    engine.do_project_save(str(p), {**r["project"], "version": 3})
    kept = [f for f in tmp_path.iterdir() if "version 2" in f.name]
    assert json.loads(p.read_text())["version"] == 3 and len(kept) == 1 and json.loads(kept[0].read_text()) == old


def test_projects_carry_their_tracking(engine, tmp_path):
    clip = write(tmp_path / "a.mp4", [GROUND[:180, :320]] * 10); m = spatial.new_mask("ellipse"); m["adj"]["exposure"] = 5
    m["track"] = engine.tracks.add(t=np.array([0, 1.0]), m=np.array([[1, 0, 0, 0], [1, 0, .2, .1]]), c=np.array([1, .8]))
    p = tmp_path / "Ride.gurtcolor"
    engine.do_project_save(str(p), {"app": "gurt-color", "version": 3, "clips": [{"path": str(clip), "size": 1, "grade": spatial.clean_grade({"masks": [m]})}]})
    shutil.rmtree(engine.dir / "tracks", ignore_errors=True); engine.tracks = tracks.Tracks(engine.dir); engine.projects.tracks = engine.tracks
    engine.do_project_open(str(p)); assert np.allclose(engine.tracks.get(m["track"])["m"][1], [1, 0, .2, .1], atol=1e-4)


def test_a_turned_oval_is_drawn_turned():
    m = spatial.new_mask("ellipse"); m.update(w=.4, h=.1, rot=90, feather=5); m["adj"]["exposure"] = 30
    g = spatial.clean_grade({"mode": "std", "masks": [m]}); p = plan.Plan(g, [], conv=None, lut_of=lambda g: None, tracks={}, curve=None, aspect=16 / 9, size=33)
    o = Renderer(1).rgb(np.full((180, 320, 3), .4, np.float32), *p.at(0))[..., 0]
    assert o[40, 160] > o[0, 0] + .05 and abs(o[90, 110] - o[0, 0]) < 1e-3


def test_deep_shade_gets_its_own_version():
    k = color.BY_NAME["Gurt Trail Pro"]
    assert layers.variant_for(k, ["dirt"], .1) == "Midday dust" and layers.variant_for(k, ["dirt"], .5) == "Deep shade"


def test_tracking_can_start_on_the_last_frame(tmp_path):
    frames, at = ride(45); i = video.probe(write(tmp_path / "ride.mp4", frames, audio=False)); x, y = at[-1]
    tr = track.track_region(i, region(x, y, .09, .09), i["seconds"], 0, i["seconds"])
    assert (tr["c"] >= spatial.LOST).mean() > .8


def test_a_street_at_golden_hour_is_not_a_trail():
    """Shares measured on a real street ride: cool grey road, a third of the frame in golden trees and grass."""
    r = np.random.default_rng(2); n = 6000; u = r.random(n)
    px = np.select([u[:, None] < .34, u[:, None] < .55, u[:, None] < .67, u[:, None] < .85], [[.33, .35, .38], [.52, .38, .20], [.70, .74, .82], [.27, .29, .34]], [.05, .05, .06])
    from gurt_engine import analysis
    tags = analysis.analyse(np.clip(px + r.normal(0, .012, (n, 3)), 0, 1).astype(np.float32), "std")
    assert tags["tags"][0] == "road" and tags["ranked"][0] != "Gurt Trail Pro", tags["tags"]


@pytest.mark.parametrize("size", [(320, 180), (322, 182), (18, 34)])
def test_video_renderer_never_writes_past_the_end_and_keeps_grey(size):
    """Eight pixels at a time, on widths that don't divide by eight."""
    w, h = size; n = w * h * 3 // 2; src = np.full(n, 128, np.uint8); src[:w * h] = np.tile(np.linspace(0, 215, w).astype(np.uint8), h)  # above this the grade rolls highlights off on purpose
    g = spatial.clean_grade({"mode": "std", "match": 0, "tweaks": {"strength": 0}}); a = plan.Plan(g, [], conv=None, lut_of=lambda g: None, tracks={}, curve=None, aspect=w / h, size=33).at(0)
    dst = np.full(n + 64, 77, np.uint8); Renderer(2).yuv(src, dst, w, h, 1, 1, 8, 1, *a, seed=3)
    assert (dst[n:] == 77).all() and np.abs(dst[w * h:n].astype(int) - 128).max() <= 1
    assert np.abs(dst[:w * h].astype(float) - (16 + src[:w * h].astype(float) * 219 / 255)).max() < 2.1


def test_both_builds_of_the_renderer_agree():
    import ctypes as C
    from gurt_engine import native
    here, base = Path(native.__file__).parent, native.load(); f = rng.random((90, 170, 3), np.float32); out = []
    m = spatial.new_mask("rect"); m["adj"].update(exposure=20, detail=20)
    a = plan.Plan(spatial.clean_grade({"mode": "std", "look": "Race day", "masks": [m], "detail": {"detail": 40, "texture": 20}, "vignette": {"amount": 40, "round": 40}}), [], conv=None, lut_of=lambda g: None, tracks={}, curve=None, aspect=17 / 9, size=33).at(0)
    for name in ("gurt_render", "gurt_render_avx2"):
        if "avx2" in name and not native._fast(): continue
        lib = C.CDLL(str(here / (name + (".dll" if sys.platform == "win32" else ".so")))); lib.gurt_new.restype = C.c_void_p; lib.gurt_free.argtypes = [C.c_void_p]; lib.gurt_rgb.argtypes = base.gurt_rgb.argtypes; lib.gurt_rgb.restype = None
        r = native.Renderer.__new__(native.Renderer); r.lib, r.c = lib, lib.gurt_new(2); out.append(r.rgb(f, *a))
    assert all(np.abs(o - out[0]).max() < 1e-4 for o in out)


# ---- a finished base, and matching a reference ----
def dirt(n=6000, seed=4):
    r = np.random.default_rng(seed); u = r.random(n)[:, None]
    return np.clip(np.select([u < .6, u < .8, u < .9], [[.62, .56, .50], [.20, .19, .18], [.45, .55, .70]], [.10, .12, .09]) * r.uniform(.7, 1.3, (n, 1)) + r.normal(0, .01, (n, 3)), 0, 1).astype(np.float32)


def test_plants_in_a_reference_do_not_turn_the_ground_green():
    r = np.random.default_rng(5); u = r.random(8000)[:, None]
    ref = np.clip(np.select([u < .5, u < .9], [[.25, .42, .14], [.60, .33, .16]], [.08, .08, .08]) * r.uniform(.6, 1.4, (8000, 1)), 0, 1).astype(np.float32)
    px, g = dirt(), color.default_grade("std"); f = reference.fit(px, ref, "std", g["balance"], tags=["dirt"])
    g.update(look=f["look"], tweaks=f["tweaks"]); o = color.grade_pixels(color.params(spatial.clean_grade(g)), px); pale = o[:][np.all(np.abs(px / px.max(1, keepdims=True) - np.array([.62, .56, .50]) / .62) < .05, 1)]
    m = pale.mean(0); assert m[0] > m[1] > m[2] and m[1] - (m[0] + m[2]) / 2 < .05  # still earth, not olive
    assert f["look"] in color.BY_NAME and all(lo <= f["tweaks"][k] <= hi for k, (lo, hi, _) in color.TWEAKS.items())


def test_matching_a_reference_gets_closer_with_sliders_only():
    px = dirt(); g = color.default_grade("std"); goal = color.grade_pixels(color.params(spatial.clean_grade({**g, "look": "Gurt Trail Rich", "tweaks": {"saturation": 30, "contrast": 20, "warmth": 15}})), px)
    f = reference.fit(px, goal, "std", g["balance"]); draw = lambda look, t: color.grade_pixels(color.params(spatial.clean_grade({**g, "look": look, "tweaks": t})), px)
    assert np.abs(draw(f["look"], f["tweaks"]) - goal).mean() < .45 * np.abs(draw("Clean natural", {}) - goal).mean()


def test_new_clips_arrive_finished_when_a_layered_look_fits(engine):
    s = engine.start({"ranked": ["Gurt Trail Pro"], "tags": ["dirt"], "shade": .1, "balance": color.default_grade("std")["balance"]}, "std")
    assert s["look"] == "Gurt Trail Pro" and s["masks"] and s["vignette"]["amount"] and engine.start({"ranked": ["Neon night"], "tags": ["night"], "balance": {}}, "std") is None


def test_a_copy_for_resolve_keeps_faint_color(tmp_path, monkeypatch):
    """Log footage is nearly grey. Losing one or two steps of color shows up as patches once it's graded."""
    monkeypatch.setattr(video, "HARDWARE", {"h264": [], "h265": []})
    r = np.random.default_rng(1); h, w = 720, 1280
    tint = cv2.resize(r.normal(0, 3, (12, 20, 3)).astype(np.float32), (w, h), interpolation=cv2.INTER_CUBIC)
    f = np.clip(110 + tint + r.normal(0, 14, (h, w, 1)), 0, 255).astype(np.uint8)
    src = tmp_path / "log.mkv"; (tmp_path / "f.rgb").write_bytes(f.tobytes() * 12)
    video._run(["-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{w}x{h}", "-r", "30", "-i", str(tmp_path / "f.rgb"), "-vf", "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p", "-c:v", "ffv1", str(src)])
    out = video.export(video.probe(str(src)), None, tmp_path, fmt="h264", quality="small", suffix="copy")
    chroma = lambda p: np.frombuffer(video._run(["-v", "error", "-i", str(p), "-frames:v", "1", "-pix_fmt", "yuv420p", "-f", "rawvideo", "-"]).stdout, np.uint8)[w * h:].reshape(-1, w // 2).astype(np.float32)
    small = lambda a: cv2.resize(a, None, fx=1 / 8, fy=1 / 8, interpolation=cv2.INTER_AREA)
    off = (small(chroma(src)) - small(chroma(out["path"]))).std(); print("typical color error", off)
    assert off < .3
