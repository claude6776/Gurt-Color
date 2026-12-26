// Turns a clip's grades into what the painter needs at one moment. Mask positions update at once; only color changes wait for the engine.
import { call, floats, Grade } from "./api";
import type { Painter } from "./gl";
import { blend, Cubes, Cut, isRaster, live, lutsAt, Mask, mixAt, numbers, Track } from "./spatial";

const colorKey = (g: Grade) => JSON.stringify([g.mode, g.balance, g.match, g.fix, g.trim, g.look, g.custom, g.lut, g.tweaks, !!g.adapt, live(g).map((m) => [m.id, m.adj])]);
const shapeKey = (m: Mask, A: number) => JSON.stringify([m.points, m.strokes, m.bitmap?.data, m.feather, A.toFixed(4)]);
type Set3 = { c: Cubes; ids: string; banding: string }; type Ras = { d: Uint8Array; w: number; h: number };

export class Composer {
  private cubes = new Map<string, Set3>(); private ras = new Map<string, Ras>(); private byId = new Map<string, Ras>(); private asked = new Set<string>();
  private last = new Map<string, { g: Grade; s: Set3 }>(); private want = new Map<string, { key: string; g: Grade }>(); private busy = false; private joined: { key: string; d: Uint8Array; w: number; h: number; k: number } | null = null; private epoch = 0;
  constructor(private ready: () => void, private failed: (e: unknown) => void) {}
  /** The I-Log conversion or the library changed, so every LUT is out of date. */
  forget() { this.epoch++; this.cubes.clear(); }
  private color(slot: string, g: Grade): { g: Grade; s: Set3 } | null {
    const key = colorKey(g), s = this.cubes.get(key), old = this.last.get(slot);
    if (s) { this.cubes.delete(key); this.cubes.set(key, s); const o = { g, s }; this.last.set(slot, o); if (this.last.size > 60) this.last.delete(this.last.keys().next().value!); return o; }
    this.want.set(slot, { key, g }); this.fetch();
    // masks can still move while new colors are on their way
    return old && old.s.ids === live(g).map((m) => m.id).join() ? { g, s: old.s } : old ?? null;
  }
  private async fetch() {
    if (this.busy) return; this.busy = true;
    try { while (this.want.size) { const [slot, { key, g }] = this.want.entries().next().value!, at = this.epoch; this.want.delete(slot); if (this.cubes.has(key)) continue;
      const r = await call("cubes", { grade: g }); if (at !== this.epoch) { this.want.set(slot, { key, g }); continue; }
      this.cubes.set(key, { c: { n: r.n, exposures: r.exposures, count: r.masks.length, luts: floats(r.luts) }, ids: r.masks.join(), banding: r.banding }); while (this.cubes.size > 24) this.cubes.delete(this.cubes.keys().next().value!); this.ready(); }
    } catch (e) { this.want.clear(); this.failed(e); } finally { this.busy = false; }
  }
  private shape(m: Mask, A: number): Ras | null {
    const key = shapeKey(m, A), have = this.ras.get(key); if (have) { this.byId.set(m.id, have); return have; }
    if (!this.asked.has(key)) { this.asked.add(key); call("raster", { mask: m, aspect: A }).then((r) => { this.ras.set(key, { d: Uint8Array.from(atob(r.data), (c) => c.charCodeAt(0)), w: r.w, h: r.h }); if (this.ras.size > 60) this.ras.delete(this.ras.keys().next().value!); this.ready(); }).catch(this.failed).finally(() => this.asked.delete(key)); }
    return this.byId.get(m.id) ?? null;
  }
  private rasters(p: Painter, list: Mask[], A: number) {
    if (!list.length) return; const got = list.map((m) => this.shape(m, A)), one = got.find(Boolean); if (!one) { const z = new Uint8Array(list.length); p.setRasters(z, 1, 1, list.length); return; }
    const key = list.map((m) => shapeKey(m, A)).join("|") + got.map((g) => (g ? g.d.length + "/" + g.d[g.d.length >> 1] : "-")).join(), same = this.joined?.key === key && got.every(Boolean) && list.every((m) => this.ras.has(shapeKey(m, A)));
    if (!same) { const n = one.w * one.h, d = new Uint8Array(n * list.length); got.forEach((g, i) => g && g.w === one.w && g.h === one.h && d.set(g.d, i * n)); this.joined = { key, d, w: one.w, h: one.h, k: list.length }; }
    const j = this.joined!; p.setRasters(j.d, j.w, j.h, j.k);
  }
  /** Set the painter up for time t. False when there's nothing to draw with yet. */
  frame(p: Painter, clip: string, grade: Grade, cuts: Cut[], curve: Track | null, tracks: Map<string, Track>, t: number, A: number, tint = ""): { banding: string } | false {
    const [i, j, f] = mixAt(cuts, t), at = (k: number) => (k ? cuts[k - 1].grade : grade), a = this.color(`${clip}:${i}`, at(i)), b = j !== i ? this.color(`${clip}:${j}`, at(j)) : null;
    if (!a) return false;
    const ra = live(a.g).filter((m) => isRaster(m.kind)), [la] = lutsAt(a.s.c, a.g, curve, t), na = numbers(a.g, t, A, tracks, 0), n = a.s.c.n;
    p.tint = tint && f < 0.5 ? live(a.g).findIndex((m) => m.id === tint) : -1;
    if (b) {
      const rb = live(b.g).filter((m) => isRaster(m.kind)), [lb] = lutsAt(b.s.c, b.g, curve, t), nb = numbers(b.g, t, A, tracks, ra.length), [l, q] = blend(la, na, lb, nb, f, n);
      if (tint && f >= 0.5) { const k = live(b.g).findIndex((m) => m.id === tint); p.tint = k < 0 ? -1 : na.count + k; }
      this.rasters(p, [...ra, ...rb], A); p.setLut(l, n, 1 + q.count); p.numbers = q;
    } else { this.rasters(p, ra, A); p.setLut(la, n, 1 + na.count); p.numbers = na; }
    // have the next scene's colors ready before playback gets there
    if (!b && cuts[i] && cuts[i].t - t < 4) this.color(`${clip}:${i + 1}`, cuts[i].grade);
    return { banding: a.s.banding };
  }
}
