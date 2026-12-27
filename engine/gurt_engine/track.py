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


LOOK_W = 192


def _feel(f):
    """A small picture where color counts more than brightness, so shade doesn't change what a thing looks like."""
    import cv2
    f = cv2.resize(f, (LOOK_W, max(8, round(f.shape[0] * LOOK_W / f.shape[1]))), interpolation=cv2.INTER_AREA)
    a = cv2.cvtColor(f.astype(np.float32) / 255, cv2.COLOR_RGB2LAB)
    return cv2.GaussianBlur(a * np.float32([.5, 2.5, 2.5]), (0, 0), .8)


class Follower:
    """Tracks one region with a similarity motion (move, turn, grow).

    Two methods check each other. Appearance finds roughly where the thing is by color and shape, which survives hard
    bumps. Texture points then place it exactly. A texture match that lands on something that looks different is thrown
    out, so the mask can't slide onto the background and claim to be right.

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
        self.k = LOOK_W / self.w  # tracking pixels to appearance pixels
        self.seen = [(_feel(frame), IDENTITY)]
        d = cv2.distanceTransform(self.region.astype(np.uint8), cv2.DIST_L2, 3)
        self.weigh = np.sqrt(d / max(d.max(), 1)).astype(np.float32)  # the middle of a mask is surely the thing, the rim may be background
        pic, inside = self.seen[0][0], cv2.resize(self.weigh, self.seen[0][0].shape[1::-1], interpolation=cv2.INTER_AREA)
        ring = np.clip(cv2.dilate((inside > .1).astype(np.uint8), np.ones((15, 15), np.uint8)) - (inside > .1), 0, 1).astype(bool)
        tone = (pic * inside[..., None]).sum((0, 1))[1:] / max(float(inside.sum()), 1e-3)
        self.stands_out = max(6.0, float(np.hypot(*(tone - (pic[ring].mean(0)[1:] if ring.any() else tone)))))  # how different its color is from what's around it
        ys, xs = np.nonzero(self.region)
        self.mid = (float(xs.mean()), float(ys.mean()))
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

    def _patch(self, ref, m):
        """One remembered view, turned and sized like pose m, cut to its box. Returns picture, weights and the box corner."""
        cv, k, (pic, pm) = self.cv, self.k, ref
        a, b, x, y = m
        ys, xs = np.nonzero(self.region)
        p = _apply(m, np.float32([[xs.min(), ys.min()], [xs.max(), ys.min()], [xs.min(), ys.max()], [xs.max(), ys.max()]])) * k
        x0, y0 = np.floor(p.min(0)).astype(int)
        x1, y1 = np.ceil(p.max(0)).astype(int) + 1
        size = (int(min(x1 - x0, 400)), int(min(y1 - y0, 400)))
        w = cv.warpAffine(self.weigh, np.float32([[a * k, -b * k, x * k - x0], [b * k, a * k, y * k - y0]]), size)
        d = m_mul(m, m_inv(pm))
        t = cv.warpAffine(pic, np.float32([[d[0], -d[1], d[2] * k - x0], [d[1], d[0], d[3] * k - y0]]), size, borderMode=cv.BORDER_REPLICATE)
        return t, w, x0, y0

    def _score(self, f, m, first=False):
        """How much the thing at pose m looks like what was marked, by color and shape. 1 is identical."""
        best = 0.0
        for ref in self.seen[:1] if first else self.seen:
            t, w, x0, y0 = self._patch(ref, m)
            H, W = f.shape[:2]
            a, b, c, d = max(0, x0), max(0, y0), min(W, x0 + t.shape[1]), min(H, y0 + t.shape[0])
            if c - a < 3 or d - b < 3:
                continue
            q, t, w = f[b:d, a:c], t[b - y0:d - y0, a - x0:c - x0], w[b - y0:d - y0, a - x0:c - x0, None]
            n = float(w.sum())
            if n < .25 * float(self.weigh.sum()) * (self.k * np.hypot(m[0], m[1])) ** 2 or n < 4:
                continue
            mt, mq = (t * w).sum((0, 1)) / n, (q * w).sum((0, 1)) / n
            off = float(np.hypot(*(mt - mq)[1:])) / self.stands_out  # 1 means it's the color of the background instead
            t, q = t - mt, q - mq
            best = max(best, float((t * q * w).sum() / max(np.sqrt(float((t * t * w).sum()) * float((q * q * w).sum())), 1e-3)) - .5 * float(np.clip(off - .4, 0, 1)))
        return best

    def _slide(self, f, m, ref, room=None):
        """Best place for pose m near where it is now, or anywhere when room is None. Returns pose and score."""
        cv = self.cv
        H, W = f.shape[:2]
        t, w, x0, y0 = self._patch(ref, m)
        th, tw = t.shape[:2]
        if min(th, tw) < 4 or t.std() < .3:
            return None, -1.0
        X0, Y0, X1, Y1 = (-(W // 4), -(H // 3), W + W // 4, H + H // 2) if room is None else (x0 - room, y0 - room, x0 + tw + room, y0 + th + room)
        a, b, c, d = max(0, X0), max(0, Y0), min(W, X1), min(H, Y1)
        if c - a < 3 or d - b < 3 or X1 - X0 < tw or Y1 - Y0 < th:
            return None, -1.0
        pad = cv.copyMakeBorder(f[b:d, a:c], b - Y0, Y1 - d, a - X0, X1 - c, cv.BORDER_REPLICATE)
        z = np.nan_to_num(cv.matchTemplate(pad, t, cv.TM_CCOEFF_NORMED, mask=np.repeat(w[..., None], 3, 2)), nan=0, posinf=0, neginf=0)
        gy, gx = np.ogrid[:z.shape[0], :z.shape[1]]
        z = np.where(z > 1.001, 0, z) - .22 * np.minimum(np.hypot(gx + X0 - x0, gy + Y0 - y0) / W, .6)  # nearer is likelier
        j, i = np.unravel_index(int(z.argmax()), z.shape)
        fine = lambda l, c, r: float(np.clip(.5 * (l - r) / min(l - 2 * c + r, -1e-6), -.5, .5))
        dx = fine(z[j, i - 1], z[j, i], z[j, i + 1]) if 0 < i < z.shape[1] - 1 else 0
        dy = fine(z[j - 1, i], z[j, i], z[j + 1, i]) if 0 < j < z.shape[0] - 1 else 0
        return (m[0], m[1], m[2] + (i + dx + X0 - x0) / self.k, m[3] + (j + dy + Y0 - y0) / self.k), float(z[j, i])

    def _look(self, f, near):
        """Find the thing again: anywhere at its last size first, then a little bigger, smaller or turned right there."""
        best, top, ref = None, -1.0, self.seen[0]
        for r in self.seen[:1] + self.seen[-1:] if len(self.seen) > 1 else self.seen:
            m, v = self._slide(f, near, r)
            if v > top:
                best, top, ref = m, v, r
        if not best:
            return None
        for s, r in ((1.08, 0.0), (.92, 0.0), (1.0, .1), (1.0, -.1)):
            a, b = s * np.cos(r), s * np.sin(r)
            x, y = _apply(best, np.float32([self.mid]))[0]
            m, v = self._slide(f, m_mul((a, b, x - a * x + b * y, y - b * x - a * y), best), ref, 5)
            if m:  # a small patch matches easily, so sizes far from the start have to earn it
                v += .05 * (abs(np.log(np.hypot(best[0], best[1]))) - abs(np.log(np.hypot(m[0], m[1])))) - .02
            if v > top:
                best, top = m, v
        return best

    def step(self, frame):
        g, f = _gray(frame), _feel(frame)
        guess = m_mul(self.v, self.m)
        seen = self._score(f, guess)
        spot, sure = None, 0.0
        if seen < .86:  # it isn't simply where it was heading
            spot = self._look(f, self.m)
            sure = self._score(f, spot) if spot else 0.0
            if spot and sure > seen + .03:
                guess, self.v = spot, m_mul(spot, m_inv(self.m))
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
            now = self._score(f, best)
            if spot and now < sure - .06:  # texture found something, but it isn't the thing
                best = None
            else:
                conf = max(conf, .9 * float(np.clip((now - .45) / .4, 0, 1))) if now > .7 else conf * float(np.clip((now - .2) / .4, 0, 1))
        if (best is None or conf < LOST) and spot and sure > .5 and self._sane(spot, IDENTITY):
            best, conf = spot, .85 * float(np.clip((sure - .4) / .4, 0, 1))
        if best is not None:  # whatever it was matched to, it must still resemble what the user marked
            conf *= float(np.clip((self._score(f, best, True) - .15) / .25, 0, 1))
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
            if conf > .6 and .5 < self._score(f, best, True) < .85 and self.age % 6 == 0:  # remember how it looks in this light too
                self.seen = [self.seen[0], *self.seen[1:][-1:], (f, best)]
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
    at = max(0.0, min(at, info["seconds"] - 2.5 / (info["fps"] or 30)))  # the very end of a clip has no frame of its own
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
