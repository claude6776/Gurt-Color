// Masks, motion and scene math for the live preview. Mirrors engine/gurt_engine/spatial.py and plan.py; tests/test_preview.py compares them.
import type { Grade } from "./api";

export type Adj = Record<string, number>;
export type Key = { t: number; x: number; y: number; s: number; rot: number };
export type Kind = "ellipse" | "rect" | "polygon" | "brush" | "subject" | "sky" | "road";
export type Mask = {
  id: string; name: string; kind: Kind; on: boolean; invert: boolean; opacity: number; feather: number; t: number; x: number; y: number; w: number; h: number; rot: number;
  points: number[][]; strokes: { erase: boolean; size: number; pts: number[][] }[]; bitmap: { w: number; h: number; data: string } | null; adj: Adj; keys: Key[]; track: string | null; lost: "fade" | "hold"; from: string | null;
};
export type Track = { t: Float32Array; m: Float32Array; c: Float32Array; e?: Float32Array; from: number; to: number; good: number; lost: number[][] };
export type Cut = { t: number; blend: number; why: string; grade: Grade };
export type Segment = { id: string; a: number; b: number; name: string; on: boolean };
export const ADJ = ["exposure", "contrast", "highlights", "shadows", "whites", "blacks", "saturation", "warmth", "tint", "detail"];
export const MASK_N = 20;
export const isRaster = (k: Kind) => k === "polygon" || k === "brush" || k === "subject";
export const isPlane = (k: Kind) => k === "sky" || k === "road";
export const plainDetail = () => ({ on: true, detail: 0, texture: 0, sharpen: 0, highlights: 40, shadows: 30, noise: 30 });
export const plainVignette = () => ({ on: true, follow: null as string | null, amount: 0, x: 50, y: 50, radius: 75, feather: 60, aspect: 0, round: 0, highlights: 30, shadows: 0 });
export const newMask = (kind: Kind, k: Partial<Mask> = {}): Mask => ({
  id: Math.random().toString(16).slice(2, 10).padEnd(8, "0"), name: kind, kind, on: true, invert: false, opacity: 100, feather: 50, t: 0, x: 0.5, y: 0.5, w: 0.25, h: 0.25, rot: 0, points: [], strokes: [], bitmap: null,
  adj: Object.fromEntries(ADJ.map((a) => [a, 0])), keys: [], track: null, lost: "fade", from: null, ...k,
});
export const live = (g: Grade) => (g.masks ?? []).filter((m) => m.on && m.opacity > 0 && ADJ.some((a) => m.adj[a]));
export const hasDetail = (g: Grade) => !!(g.detail?.on && (g.detail.detail || g.detail.texture || g.detail.sharpen)) || live(g).some((m) => m.adj.detail);
export function effects(g: Grade): string[] {
  const n = live(g).length, o: string[] = [];
  if (n) o.push(`${n} mask${n > 1 ? "s" : ""}`);
  if (live(g).some((m) => m.track || m.keys.length > 1)) o.push("tracking");
  if (g.vignette?.on && g.vignette.amount) o.push("vignette");
  if (g.detail?.on && (g.detail.detail || g.detail.texture || g.detail.sharpen)) o.push("midtone detail");
  if (g.adapt) o.push("light smoothing");
  return o;
}

/* motion: (a, b, x, y) means X' = aX - bY + x, Y' = bX + aY + y */
type M = [number, number, number, number];
const ID: M = [1, 0, 0, 0];
export const mul = ([a, b, x, y]: M, [c, d, u, v]: M): M => [a * c - b * d, a * d + b * c, a * u - b * v + x, b * u + a * v + y];
export function inv([a, b, x, y]: M): M { const k = Math.max(a * a + b * b, 1e-9), c = a / k, d = -b / k; return [c, d, -(c * x - d * y), -(d * x + c * y)]; }
const clamp = (v: number, a: number, b: number) => Math.min(Math.max(v, a), b);

function sampleAt(tr: Track, t: number): [number[], number] {
  const T = tr.t, n = T.length;
  if (!n) return [[...ID], 1];
  const row = (i: number) => Array.from(tr.m.subarray(i * 4, i * 4 + 4));
  let lo = 0, hi = n; while (lo < hi) { const k = (lo + hi) >> 1; if (T[k] < t) lo = k + 1; else hi = k; }
  if (lo <= 0) return [row(0), tr.c[0]];
  if (lo >= n) return [row(n - 1), tr.c[n - 1]];
  const f = (t - T[lo - 1]) / Math.max(T[lo] - T[lo - 1], 1e-9), a = row(lo - 1), b = row(lo);
  return [a.map((v, i) => v + (b[i] - v) * f), tr.c[lo - 1] + (tr.c[lo] - tr.c[lo - 1]) * f];
}
export type Pose = { x: number; y: number; s: number; r: number; conf: number };
export function poseAt(m: Mask, tr: Track | null | undefined, t: number, A: number): Pose {
  const [now, conf] = tr ? sampleAt(tr, t) : [ID as number[], 1];
  let keys: Key[] = [{ t: m.t, x: m.x, y: m.y, s: 1, rot: isRaster(m.kind) ? 0 : m.rot }, ...m.keys.filter((k) => Math.abs(k.t - m.t) > 5e-4)];
  const same = m.keys.find((k) => Math.abs(k.t - m.t) <= 5e-4); if (same) keys[0] = same;
  keys = keys.sort((a, b) => a.t - b.t);
  const carry = (k: Key) => {
    const [a, b, x, y] = tr ? mul(now as M, inv(sampleAt(tr, k.t)[0] as M)) : ID, X = k.x * A, Y = k.y;
    return [a * X - b * Y + x, b * X + a * Y + y, Math.log(Math.max(k.s, 1e-3)) + 0.5 * Math.log(Math.max(a * a + b * b, 1e-9)), (k.rot * Math.PI) / 180 + Math.atan2(b, a)];
  };
  let i = keys.findIndex((k) => k.t > t); if (i < 0) i = keys.length;
  let p: number[];
  if (i === 0 || i === keys.length) p = carry(keys[Math.min(i, keys.length - 1)]);
  else {
    const u = carry(keys[i - 1]), v = carry(keys[i]), f = (t - keys[i - 1].t) / Math.max(keys[i].t - keys[i - 1].t, 1e-9), P = Math.PI * 2;
    v[3] = u[3] + ((((v[3] - u[3] + Math.PI) % P) + P) % P) - Math.PI;
    p = u.map((q, j) => q + (v[j] - q) * f);
  }
  return { x: p[0], y: p[1], s: Math.exp(p[2]), r: p[3], conf };
}
export const LOST = 0.35;
const fade = (c: number) => clamp((c - LOST * 0.6) / (LOST * 0.8), 0, 1);
export function horizonAt(m: Mask, tr: Track | null | undefined, t: number) {
  const off = m.y - 0.5, tilt = (m.rot * Math.PI) / 180;
  if (!tr || !tr.t.length) return { c: m.y, a: tilt, thr: 0.45 + (m.w - 0.25), conf: 1 };
  const [v, conf] = sampleAt(tr, t);
  return { c: v[0] + off, a: v[1] + tilt, thr: v[2] + (m.w - 0.25), conf };
}

export type Numbers = { table: Float32Array; count: number; det: number[]; vig: number[] };
export function numbers(g: Grade, t: number, A: number, tracks: Map<string, Track>, first = 0): Numbers {
  const list = live(g), table = new Float32Array(Math.max(1, list.length) * MASK_N), of = (m: Mask) => (m.track ? tracks.get(m.track) : null);
  let ri = first;
  list.forEach((m, i) => {
    const r = table.subarray(i * MASK_N, (i + 1) * MASK_N); let o = m.opacity / 100;
    if (isPlane(m.kind)) {
      const h = horizonAt(m, of(m), t); if (m.lost === "fade") o *= fade(h.conf);
      r.set([m.kind === "sky" ? 2 : 3, A / 2, h.c, 1, h.a]); r[14] = h.thr; r[15] = g.mode === "std" ? 2.2 : 1;
    } else {
      const p = poseAt(m, of(m), t, A); if (of(m) && m.lost === "fade") o *= fade(p.conf);
      r.set([isRaster(m.kind) ? 1 : 0, p.x, p.y, p.s, p.r, m.w, m.h, m.kind === "ellipse" ? 2 : 10]);
      if (isRaster(m.kind)) { r[11] = ri++; r[12] = m.x * A; r[13] = m.y; }
    }
    r[8] = Math.max(0.02, m.feather / 100); r[9] = o; r[10] = m.invert ? 1 : 0; r[16] = (m.adj.detail / 50) * 1.6;
  });
  const d = g.detail ?? plainDetail(), v = g.vignette ?? plainVignette(), on = d.on ? 1 : 0;
  const det = [(d.detail / 50) * 1.6 * on, (d.texture / 50) * 1.4 * on, (d.sharpen / 50) * 1.6 * on, d.highlights / 100, d.shadows / 100, d.noise / 100, hasDetail(g) ? 1 : 0];
  let cx = (v.x / 100) * A, cy = v.y / 100; const lead = (g.masks ?? []).find((m) => m.id === v.follow);
  if (lead && !isPlane(lead.kind)) { const p = poseAt(lead, of(lead), t, A); cx += p.x - lead.x * A; cy += p.y - lead.y; }
  const R = v.radius / 100, wide = A >= 1 ? A ** (0.5 + v.aspect / 200) : A ** (0.5 - v.aspect / 200);
  const vig = [(v.amount / 100) * 0.85, cx, cy, R * wide, ((R * A) / wide) * 0.82, 2 + (v.round / 100) * 6, Math.max(0.02, v.feather / 100), v.highlights / 100, v.shadows / 100, v.on && v.amount ? 1 : 0];
  return { table, count: list.length, det, vig };
}
export function mixAt(cuts: Cut[], t: number): [number, number, number] {
  for (let i = 0; i < cuts.length; i++) {
    const c = cuts[i]; let half = c.blend / 2;
    if (i + 1 < cuts.length) half = Math.min(half, (cuts[i + 1].t - c.t) / 2);
    if (i) half = Math.min(half, (c.t - cuts[i - 1].t) / 2);
    if (t < c.t - half) return [i, i, 0];
    if (t < c.t + half) { const x = (t - c.t + half) / (2 * half); return [i, i + 1, x * x * (3 - 2 * x)]; }
  }
  return [cuts.length, cuts.length, 0];
}
/** The scene a moment belongs to, ignoring blends. 0 is the clip's own grade. */
export const sceneAt = (cuts: Cut[], t: number) => { let i = 0; while (i < cuts.length && t >= cuts[i].t) i++; return i; };

export type Cubes = { n: number; exposures: number[]; count: number; luts: Float32Array };
const interp = (x: number, X: Float32Array, Y: Float32Array) => { const n = X.length; if (!n) return 0; if (x <= X[0]) return Y[0]; if (x >= X[n - 1]) return Y[n - 1]; let i = 1; while (X[i] < x) i++; return Y[i - 1] + ((Y[i] - Y[i - 1]) * (x - X[i - 1])) / Math.max(X[i] - X[i - 1], 1e-9); };
/** LUTs for this moment, moved along the clip's slow light curve when light smoothing is on. */
export function lutsAt(c: Cubes, g: Grade, curve: Track | null | undefined, t: number): [Float32Array, number] {
  const size = c.n ** 3 * 3 * (c.count + 1), set = (i: number) => c.luts.subarray(i * size, (i + 1) * size);
  if (c.exposures.length < 2) return [c.luts, 0];
  const zero = c.exposures.indexOf(0), e = curve?.e ? (interp(t, curve.t, curve.e) * (g.adapt ?? 0)) / 100 : 0;
  if (Math.abs(e) < 0.02) return [set(zero), 0];
  const x = clamp(e, c.exposures[0], c.exposures[c.exposures.length - 1]); let k = 0; while (k < c.exposures.length - 2 && c.exposures[k + 1] <= x) k++;
  const f = (x - c.exposures[k]) / (c.exposures[k + 1] - c.exposures[k]), a = set(k), b = set(k + 1), o = new Float32Array(size);
  for (let i = 0; i < size; i++) o[i] = a[i] + (b[i] - a[i]) * f;
  return [o, Math.round(e * 100)];
}
/** Two scenes at once. The renderer is linear in every mask, so mixing the numbers equals mixing two pictures. */
export function blend(la: Float32Array, na: Numbers, lb: Float32Array, nb: Numbers, x: number, n: number): [Float32Array, Numbers] {
  const q = n ** 3 * 3, o = new Float32Array(q * (1 + na.count + nb.count));
  for (let i = 0; i < q; i++) o[i] = la[i] * (1 - x) + lb[i] * x;
  for (let k = 1; k <= na.count; k++) for (let i = 0; i < q; i++) o[k * q + i] = o[i] + la[k * q + i] - la[i];
  for (let k = 1; k <= nb.count; k++) for (let i = 0; i < q; i++) o[(na.count + k) * q + i] = o[i] + lb[k * q + i] - lb[i];
  const table = new Float32Array(Math.max(1, na.count + nb.count) * MASK_N);
  table.set(na.table.subarray(0, na.count * MASK_N)); table.set(nb.table.subarray(0, nb.count * MASK_N), na.count * MASK_N);
  for (let k = 0; k < na.count + nb.count; k++) table[k * MASK_N + 9] *= k < na.count ? 1 - x : x;
  const mix = (a: number[], b: number[]) => a.map((v, i) => v * (1 - x) + b[i] * x), det = mix(na.det, nb.det); det[6] = Math.max(na.det[6], nb.det[6]);
  const va = na.vig[9] ? na.vig : [0, ...nb.vig.slice(1)], vb = nb.vig[9] ? nb.vig : [0, ...na.vig.slice(1)], vig = mix(va, vb); vig[9] = Math.max(na.vig[9], nb.vig[9]);
  return [o, { table, count: na.count + nb.count, det, vig }];
}
