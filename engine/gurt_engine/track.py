"""Following things through a clip: motion tracking for masks, and the horizon for sky and road masks.

Frames come from the camera's small preview file when there is one, so tracking reads video quickly. Every sample keeps
a confidence measured from the picture. Low confidence is shown to the user, never hidden.
"""
from __future__ import annotations

import subprocess
import threading

import numpy as np

from .color import GradeError
from .spatial import IDENTITY, LOST, m_inv, m_mul
from .video import NOWIN, _kill_on, _matrix_in, find_ffmpeg

TRACK_W, TRACK_FPS, CHUNK = 640, 30, 4.0


def stream(info, start: float, end: float, fps: float, width: int, cancel=None):
    """(time, rgb) for a stretch of video, decoded in one pass."""
    w = min(width, info["width"]) // 2 * 2
    h = max(2, round(info["height"] * w / info["width"] / 2) * 2)
    rate = min(fps, info["fps"] or fps)
    cancel = cancel or threading.Event()
    p = subprocess.Popen([find_ffmpeg(), "-hide_banner", "-nostdin", "-v", "error", "-ss", f"{max(0, start):.3f}", "-i", info["path"], "-t", f"{max(.05, end - start):.3f}", "-map", "0:v:0",
                          "-vf", f"fps={rate:.5f},scale={w}:{h}:flags=area+accurate_rnd{_matrix_in(info)},format=rgb24", "-f", "rawvideo", "-"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=w * h * 3 * 4, **NOWIN)
    threading.Thread(target=_kill_on, args=(cancel, p), daemon=True).start()
    try:
        i = 0
        while not cancel.is_set():
            b = p.stdout.read(w * h * 3)
            if len(b) < w * h * 3:
                break
            yield start + i / rate, np.frombuffer(b, np.uint8).reshape(h, w, 3)
            i += 1
    finally:
        p.kill()
        p.stdout.close()
        p.wait()


def _gray(f):
    import cv2
    g = cv2.cvtColor(f, cv2.COLOR_RGB2GRAY)
    return cv2.createCLAHE(3.0, (8, 5)).apply(g)  # log footage is flat, and light changes shouldn't look like motion


def _similarity(a, b, px):
    """Motion that carries points a onto b, and the share that agree."""
    import cv2
    if len(a) < 6:
        return None, 0.0, 0
    M, ok = cv2.estimateAffinePartial2D(a.reshape(-1, 1, 2), b.reshape(-1, 1, 2), method=cv2.RANSAC, ransacReprojThreshold=px, maxIters=600, confidence=.995)
    if M is None:
        return None, 0.0, 0
    n = int(ok.sum())
    return (float(M[0, 0]), float(M[1, 0]), float(M[0, 2]), float(M[1, 2])), n / len(a), n


def _apply(m, p):
    a, b, x, y = m
    return np.stack([a * p[:, 0] - b * p[:, 1] + x, b * p[:, 0] + a * p[:, 1] + y], 1).astype(np.float32)


class Follower:
    """Tracks one region with a similarity motion (move, turn, grow).

    Each new frame is matched to the anchor frame, which can't drift. If the thing has changed too much for that, it is
    matched to the previous frame instead, and a fresh anchor is taken while things are going well.
    """

    def __init__(self, frame, region: np.ndarray):
        import cv2
        self.cv = cv2
        self.h, self.w = frame.shape[:2]
        self.region = cv2.resize(region, (self.w, self.h)) > .5
        if self.region.sum() < 60:
            raise GradeError("That mask is too small to follow. Make it a little bigger.")
        self.prev = self.first = _gray(frame)
        self.m, self.v = IDENTITY, IDENTITY  # reference frame to now, and the last step
        self.anchor, self.anchor_m, self.age, self.bad = self.first, IDENTITY, 0, 0
        self.pts = self._corners(self.first, IDENTITY)
        self.anchor_pts = self.pts
        if len(self.pts) < 8:
            raise GradeError("There isn't enough detail inside that mask to follow it. Include an edge or some texture, or add keyframes by hand.")
        self.orb = cv2.ORB_create(1200, fastThreshold=8)
        self.kp, self.des = self.orb.detectAndCompute(self.first, self.region.astype(np.uint8) * 255)

    def _warp(self, m, soft=False):
        a, b, x, y = m
        M = np.float32([[a, -b, x], [b, a, y]])
        r = self.cv.warpAffine(self.region.astype(np.float32), M, (self.w, self.h), borderMode=self.cv.BORDER_REPLICATE)
        return r if soft else r > .5

    def _corners(self, g, m, n=220):
        r = self._warp(m).astype(np.uint8)
        if r.sum() < 40:
            return np.zeros((0, 2), np.float32)
        r = self.cv.erode(r, np.ones((3, 3), np.uint8))
        p = self.cv.goodFeaturesToTrack(g, n, .004, 5, mask=r * 255, blockSize=5)
        return np.zeros((0, 2), np.float32) if p is None else p.reshape(-1, 2)

    def _flow(self, a, b, p, guess):
        o = dict(winSize=(21, 21), maxLevel=3, criteria=(3, 20, .03), flags=self.cv.OPTFLOW_USE_INITIAL_FLOW, minEigThreshold=1e-4)
        q, s, _ = self.cv.calcOpticalFlowPyrLK(a, b, p.reshape(-1, 1, 2), guess.reshape(-1, 1, 2).copy(), **o)
        r, t, _ = self.cv.calcOpticalFlowPyrLK(b, a, q, p.reshape(-1, 1, 2).copy(), **o)
        good = (s.ravel() == 1) & (t.ravel() == 1) & (np.abs(r.reshape(-1, 2) - p).max(1) < 1.2)
        return q.reshape(-1, 2), good

    def _alike(self, g, m):
        """How much the region still looks like the anchor, -1 to 1, ignoring overall brightness."""
        a, b, x, y = m_mul(m, m_inv(self.anchor_m))
        back = self.cv.warpAffine(self.anchor, np.float32([[a, -b, x], [b, a, y]]), (self.w, self.h), borderMode=self.cv.BORDER_REPLICATE)
        r = self._warp(m)
        if r.sum() < 40:
            return 0.0
        p, q = self.cv.GaussianBlur(back, (0, 0), 2)[r].astype(np.float32), self.cv.GaussianBlur(g, (0, 0), 2)[r].astype(np.float32)
        p, q = p - p.mean(), q - q.mean()
        return float((p * q).sum() / max(np.sqrt((p * p).sum() * (q * q).sum()), 1e-3))

    def _sane(self, m, step):
        s, c = np.hypot(m[0], m[1]), _apply(m, np.float32([[np.nonzero(self.region)[1].mean(), np.nonzero(self.region)[0].mean()]]))[0]
        k = np.hypot(step[0], step[1])
        return .12 < s < 8 and .75 < k < 1.33 and -.4 * self.w < c[0] < 1.4 * self.w and -.4 * self.h < c[1] < 1.6 * self.h

    def step(self, frame):
        g = _gray(frame)
        guess = m_mul(self.v, self.m)
        best, conf = None, 0.0
        if len(self.anchor_pts) >= 8:  # straight to the anchor: no drift
            to = m_mul(guess, m_inv(self.anchor_m))
            q, ok = self._flow(self.anchor, g, self.anchor_pts, _apply(to, self.anchor_pts))
            M, share, n = _similarity(self.anchor_pts[ok], q[ok], 2.5)
            if M and n >= 10 and share > .5 and ok.mean() > .3:
                m = m_mul(M, self.anchor_m)
                if self._sane(m, m_mul(m, m_inv(self.m))):
                    best, conf = m, min(1.0, share * (.35 + ok.mean()) * min(1, n / 18))
        if best is None and len(self.pts) >= 6:  # frame to frame
            q, ok = self._flow(self.prev, g, self.pts, _apply(self.v, self.pts))
            M, share, n = _similarity(self.pts[ok], q[ok], 2.0)
            if M and n >= 7 and share > .4 and self._sane(m_mul(M, self.m), M):
                best, conf = m_mul(M, self.m), .8 * min(1.0, share * (.35 + ok.mean()) * min(1, n / 14))
        if best is not None:
            like = self._alike(g, best)
            conf *= float(np.clip((like + .1) / .65, 0, 1))
        if best is None or conf < LOST * .7:
            self.bad += 1
            found = self._reacquire(frame, g) if self.bad % 8 == 3 else None
            if found:
                best, conf, self.bad = found[0], found[1], 0
                self.v = IDENTITY
            else:
                self.v = tuple(np.array(self.v) * .6 + np.array(IDENTITY) * .4)
                conf = min(conf, LOST * .5)
        else:
            self.bad = 0
        if best is not None and conf >= LOST * .7:
            step = m_mul(best, m_inv(self.m))
            self.v = step if self.bad == 0 and np.hypot(step[2], step[3]) < self.w * .2 else IDENTITY
            self.m = best
            self.age += 1
            if conf > .55 and self.age > 12 and (len(self.anchor_pts) < 8 or self._stale(best)):
                self.anchor, self.anchor_m, self.anchor_pts, self.age = g, best, self._corners(g, best), 0
        self.pts = self._corners(g, self.m)
        self.prev = g
        return self.m, float(np.clip(conf, 0, 1))

    def _stale(self, m):
        d = m_mul(m, m_inv(self.anchor_m))
        s = np.hypot(d[0], d[1])
        return s > 1.35 or s < .74 or abs(np.arctan2(d[1], d[0])) > .35 or np.hypot(d[2], d[3]) > self.w * .5

    def _reacquire(self, frame, g):
        """Look for the original thing again. Only accepted when many details line up and it looks the same."""
        if self.des is None or len(self.kp) < 12:
            return None
        k, d = self.orb.detectAndCompute(g, None)
        if d is None or len(k) < 12:
            return None
        pairs = [x for x in self.cv.BFMatcher(self.cv.NORM_HAMMING).knnMatch(self.des, d, k=2) if len(x) == 2 and x[0].distance < .75 * x[1].distance]
        a = np.float32([self.kp[x[0].queryIdx].pt for x in pairs]).reshape(-1, 2)
        b = np.float32([k[x[0].trainIdx].pt for x in pairs]).reshape(-1, 2)
        M, share, n = _similarity(a, b, 4.0)
        if not M or n < 12 or share < .3 or not .2 < np.hypot(M[0], M[1]) < 5:
            return None
        keep = self.anchor, self.anchor_m
        self.anchor, self.anchor_m = self.first, IDENTITY
        like = self._alike(g, M)
        if like < .45:
            self.anchor, self.anchor_m = keep
            return None
        self.anchor_pts, self.age = self._corners(self.first, IDENTITY), 0
        return M, min(1.0, .4 + like / 2)


def smooth(t, m, c, seconds: float):
    """Even out jitter. Samples count by their confidence, so one bad frame can't tug on good ones."""
    if len(t) < 3 or seconds <= 0:
        return m
    step = float(np.median(np.diff(t)))
    r = max(1, int(round(seconds / step)))
    k = np.exp(-.5 * (np.arange(-2 * r, 2 * r + 1) / r) ** 2)
    w = np.maximum(c, .02)
    pad = lambda a: np.concatenate([np.repeat(a[:1], 2 * r, 0), a, np.repeat(a[-1:], 2 * r, 0)])
    W = np.convolve(pad(w), k, "valid")
    return np.stack([np.convolve(pad(m[:, i] * w), k, "valid") / W for i in range(m.shape[1])], 1)


def _spans(low, a, b):
    out = []
    while a < b - 1e-3:
        out.append((a, min(b, a + low)))
        a += low
    return out


def track_region(info, region: np.ndarray, at: float, start: float, end: float, *, progress=lambda f: None, cancel=None) -> dict:
    """Follow the region drawn at time `at` through start..end. Returns times, motions in height units, and confidence."""
    cancel = cancel or threading.Event()
    end = min(end, info["seconds"])
    start = max(0.0, min(start, at))
    total, done = max(end - start, .1), 0.0
    head = next(iter(stream(info, at, at + .2, TRACK_FPS, TRACK_W, cancel)), None)
    if head is None:
        raise GradeError("Couldn't read the frame that mask was drawn on.")
    frame = head[1]
    h = frame.shape[0]
    rows = {round(at, 4): (IDENTITY, 1.0)}

    def run(frames):
        nonlocal done
        f = run.f
        last = None
        for t, x in frames:
            if cancel.is_set():
                return
            m, c = f.step(x)
            rows[round(t, 4)] = ((m[0], m[1], m[2] / h, m[3] / h), c)
            if last is not None:
                done += abs(t - last)
                progress(min(.99, done / total))
            last = t
    if end - at > .05:
        run.f = Follower(frame, region)
        run(x for x in stream(info, at, end, TRACK_FPS, TRACK_W, cancel) if x[0] > at + 1e-4)
    if at - start > .05:
        run.f = Follower(frame, region)
        for a, b in reversed(_spans(CHUNK, start, at)):  # backwards, a few seconds of frames at a time
            run(reversed([(t, x) for t, x in stream(info, a, b, TRACK_FPS, TRACK_W, cancel) if t < at - 1e-4]))
    T = np.array(sorted(rows), np.float64)
    M, C = np.array([rows[t][0] for t in T], np.float64), np.array([rows[t][1] for t in T], np.float64)
    if len(C) > 6:  # confidence is judged over a moment, not one frame
        C = np.minimum(C, np.convolve(np.pad(C, 2, mode="edge"), np.ones(5) / 5, "valid") + .15)
    S = smooth(T, M, C, .07)
    i = int(np.searchsorted(T, round(at, 4)))
    fix = m_inv(tuple(S[min(i, len(S) - 1)]))  # smoothing must not move the frame the user drew on
    S = np.array([m_mul(tuple(s), fix) for s in S])
    return {"t": T, "m": S, "c": C, "stopped": cancel.is_set()}


# ---- horizon ----
def sky_peak(f):
    return float(np.quantile(f[: max(3, f.shape[0] // 12)].max(-1), .93)) / 255


def read_horizon(f: np.ndarray, warm=.10, level=0.0):
    """(height of the skyline at mid-frame, tilt, brightness that separates sky, confidence) for one small frame.

    `level` is how bright sky usually is in this clip. Sunlit road can fill a frame with no sky in it, and only the rest of
    the clip can tell the two apart.
    """
    import cv2
    h, w = f.shape[:2]
    x = cv2.GaussianBlur(f, (0, 0), 1.2).astype(np.float32) / 255
    M = x.max(-1)
    peak = float(np.quantile(M[: max(3, h // 12)], .93))  # sky is the brightest thing along the top edge
    upper = M[: int(h * .5)]
    otsu, _ = cv2.threshold((upper * 255).astype(np.uint8), 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    level = max(level, peak)
    cut = max(otsu / 255, level * .76, .42)
    sky = ((M > cut) & (x[..., 0] - x[..., 2] < warm * 2.2)).astype(np.uint8)
    sky = cv2.morphologyEx(sky, cv2.MORPH_CLOSE, np.ones((3, 7), np.uint8))  # wires and poles
    n, lab, stat, _ = cv2.connectedComponentsWithStats(sky, connectivity=4)
    top = np.unique(lab[:2])
    keep = np.isin(lab, [i for i in top if i and stat[i, 4] > .004 * w * h])
    area = keep.mean()
    if area < .008:
        return .3, 0.0, .5, 0.0
    gone = ~keep
    edge = np.where(gone.any(0), gone.argmax(0), h).astype(np.float32)
    col = edge > h * .015
    if col.mean() < .12:
        return .3, 0.0, .5, 0.0
    X, Y = (np.arange(w)[col] + .5) / h, edge[col] / h
    # a line along the low side of the skyline: trees may poke above it, sky shouldn't hang far below it
    k = np.polyfit(X, Y, 1) if len(X) > 8 else np.array([0, Y.mean()])
    for _ in range(12):
        r = Y - np.polyval(k, X)
        wt = np.where(r > 0, .8, .2) / np.maximum(np.abs(r), .01)
        k = np.polyfit(X, Y, 1, w=np.sqrt(wt))
    slope = float(np.clip(k[0], -1.2, 1.2))
    inside, outside = M[keep], M[(~keep) & (np.arange(h)[:, None] < int(h * .75))]
    lo, hi = float(np.quantile(inside, .06)), float(np.quantile(outside, .85)) if len(outside) else .3
    gap = lo - hi
    return float(np.polyval(k, w / h / 2)), float(np.arctan(slope)), float(np.clip(lo - .06 if gap < .02 else (lo * .65 + hi * .35), max(.36, level * .66), .92)), float(np.clip(min(area / .02, col.mean() / .3, 1) * np.clip((gap + .06) / .12, .1, 1) * np.clip((peak - .45) / .12, 0, 1) * np.clip((peak / level - .76) / .12, 0, 1), 0, 1))


def track_horizon(info, start: float, end: float, *, progress=lambda f: None, cancel=None, std=False) -> dict:
    from .video import grab
    T, R, C = [], [], []
    level = float(np.quantile([sky_peak(grab(info, start + (end - start) * (i + .5) / 10, 256)) for i in range(10)], .85))
    for t, f in stream(info, start, end, 10, 256, cancel):
        level = max(level * .9993, min(sky_peak(f), level * 1.02))  # half a minute or so to get used to dusk or a tunnel
        c, a, thr, conf = read_horizon(f, .2 if std else .10, level)
        T.append(t)
        R.append((c, a, thr))
        C.append(conf)
        progress(min(.99, (t - start) / max(end - start, .1)))
    if not T:
        raise GradeError("Couldn't read this clip to find the horizon.")
    T, R, C = np.array(T), np.array(R), np.array(C)
    if C.max() > .1:  # where there's no sky, carry the nearest known horizon and let the mask fade out
        good = C > .1
        R = np.stack([np.interp(T, T[good], R[good, i]) for i in range(3)], 1)
    from_med = np.stack([np.median(np.lib.stride_tricks.sliding_window_view(np.pad(R[:, i], 2, mode="edge"), 5), 1) for i in range(3)], 1)
    odd = np.abs(R[:, 0] - from_med[:, 0]) > .12  # single wild readings
    R[odd], C[odd] = from_med[odd], C[odd] * .5
    S = smooth(T, R, C, .18)
    S[:, 2] = smooth(T, R[:, 2:], C, 1.2)[:, 0]  # how bright sky is changes slowly
    return {"t": T, "m": np.concatenate([S, np.zeros((len(S), 1))], 1), "c": np.convolve(np.pad(C, 2, mode="edge"), np.ones(5) / 5, "valid"), "stopped": bool(cancel and cancel.is_set())}
