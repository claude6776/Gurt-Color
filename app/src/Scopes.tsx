import { useEffect, useRef } from "react";
import { Painter } from "./gl";
import type { Frame } from "./api";
import { useSetting } from "./ui";

const KINDS = { hist: ["Histogram", "How much of the picture is dark, middle or bright. Piled against the right edge means blown out."], wave: ["Waveform", "Brightness from left to right across the picture. The top line is pure white, the bottom is pure black."],
  parade: ["RGB parade", "Red, green and blue side by side. Uneven heights in a grey area mean a color cast."], vector: ["Vectorscope", "Hue is the direction and strength is the distance from the middle. The line marks natural skin."] } as const;
type Kind = keyof typeof KINDS;
let probe: Painter | null = null;

/** Every number comes from the graded picture on screen. Hidden scopes are never calculated. */
export function measure(source: Frame | HTMLVideoElement, lut: { d: Float32Array; n: number }) {
  probe ??= new Painter(document.createElement("canvas")); probe.split = 0; probe.setLut(lut.d, lut.n);
  if (source instanceof HTMLVideoElement) probe.setVideo(source, 256); else probe.setFrame(source, 256);
  probe.draw(); return probe.read();
}
function plot(kind: Kind, c: HTMLCanvasElement, { w, h, px }: { w: number; h: number; px: Uint8Array }) {
  const W = kind === "vector" ? 200 : 256, H = kind === "vector" ? 200 : 128, g = c.getContext("2d")!; c.width = W; c.height = H;
  const im = g.createImageData(W, H), d = im.data, hit = (x: number, y: number, r: number, gg: number, b: number) => { const i = (y * W + x) * 4; d[i] = Math.min(255, d[i] + r); d[i + 1] = Math.min(255, d[i + 1] + gg); d[i + 2] = Math.min(255, d[i + 2] + b); };
  for (let i = 3; i < d.length; i += 4) d[i] = 255;
  if (kind === "hist") {
    const b = [0, 1, 2].map(() => new Float32Array(256)); for (let i = 0; i < px.length; i += 4) for (let k = 0; k < 3; k++) b[k][px[i + k]]++;
    const top = Math.max(...b.map((a) => [...a].sort((x, y) => y - x)[4])) || 1;
    b.forEach((a, k) => { for (let x = 0; x < 256; x++) { const v = Math.min(H, Math.round(Math.sqrt(a[x] / top) * H)); for (let y = H - v; y < H; y++) hit(x, y, k === 0 ? 190 : 0, k === 1 ? 170 : 0, k === 2 ? 210 : 0); } });
  } else for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) {
    const i = (y * w + x) * 4, r = px[i], gg = px[i + 1], b = px[i + 2], row = (v: number) => H - 1 - Math.min(H - 1, v >> 1);
    if (kind === "wave") hit(x, row(0.2126 * r + 0.7152 * gg + 0.0722 * b), 26, 32, 28);
    else if (kind === "parade") { const t = (x / 3) | 0; hit(t, row(r), 60, 12, 12); hit(85 + t, row(gg), 10, 52, 14); hit(170 + t, row(b), 16, 22, 70); }
    else { const Y = 0.2126 * r + 0.7152 * gg + 0.0722 * b, u = (b - Y) / 1.8556, v = (r - Y) / 1.5748; hit(Math.round(99.5 + u * 0.78), Math.round(99.5 - v * 0.78), 14 + r / 9, 14 + gg / 9, 14 + b / 9); }
  }
  g.putImageData(im, 0, 0); g.strokeStyle = "#ffffff2e"; g.lineWidth = 1; g.beginPath();
  if (kind === "vector") { g.arc(100, 100, 99, 0, 7); g.moveTo(100, 0); g.lineTo(100, 200); g.moveTo(0, 100); g.lineTo(200, 100); g.stroke(); g.strokeStyle = "#ffc9a8aa"; g.beginPath(); g.moveTo(100, 100); g.lineTo(100 - 99 * Math.sin(0.576), 100 - 99 * Math.cos(0.576)); }
  else for (const y of [0.5, H / 4, H / 2, (H * 3) / 4, H - 0.5]) { g.moveTo(0, y); g.lineTo(W, y); }
  g.stroke();
}
export default function Scopes({ grab, beat }: { grab: () => ReturnType<typeof measure> | null; beat: unknown }) {
  const [on, setOn] = useSetting<string>("scopes", "hist,wave");
  const list = on.split(",").filter(Boolean) as Kind[], refs = useRef<Partial<Record<Kind, HTMLCanvasElement | null>>>({});
  useEffect(() => { if (!list.length) return; const id = requestAnimationFrame(() => { const m = grab(); if (m) for (const k of list) if (refs.current[k]) plot(k, refs.current[k]!, m); }); return () => cancelAnimationFrame(id); }, [beat, on]); // eslint-disable-line
  return <div className="scopes"><div className="chips">{(Object.keys(KINDS) as Kind[]).map((k) => <button key={k} aria-pressed={list.includes(k)} title={KINDS[k][1]} onClick={() => setOn((list.includes(k) ? list.filter((x) => x !== k) : [...list, k]).join(","))}>{KINDS[k][0]}</button>)}</div>
    {list.length > 0 && <div className="plots">{list.map((k) => <canvas key={k} ref={(e) => { refs.current[k] = e; }} className={k} role="img" aria-label={KINDS[k][0]} title={KINDS[k][1]} />)}</div>}</div>;
}
