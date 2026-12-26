import { useMemo, useRef, useState } from "react";
import { isPlane, isRaster, newMask, poseAt, horizonAt } from "./spatial";
import { addMask, current, moveMask, patchMask, set, shown, useStore } from "./store";

type Zoom = { k: number; x: number; y: number };
/** Handles, brush and clicks drawn over the picture. Everything is placed in the clip's own 0..1 coordinates. */
export default function Overlay({ box, zoom, time }: { box: { l: number; t: number; w: number; h: number }; zoom: Zoom; time: number }) {
  const s = useStore((x) => x), clip = current(s), g = shown(s), m = g?.masks?.find((x) => x.id === s.mask), A = clip?.info ? clip.info.width / clip.info.height : 16 / 9, tr = m?.track ? s.tracks.get(m.track) : null;
  const el = useRef<SVGSVGElement>(null), [poly, setPoly] = useState<number[][]>([]), [stroke, setStroke] = useState<number[][] | null>(null), [hover, setHover] = useState<number[] | null>(null), drag = useRef<((p: number[]) => void) | null>(null);
  const X = (u: number) => ((u - zoom.x) * zoom.k + 0.5) * box.w, Y = (v: number) => ((v - zoom.y) * zoom.k + 0.5) * box.h, H = box.h * zoom.k; // H: one height unit in pixels
  const at = (e: { clientX: number; clientY: number }) => { const r = el.current!.getBoundingClientRect(); return [((e.clientX - r.left) / r.width - 0.5) / zoom.k + zoom.x, ((e.clientY - r.top) / r.height - 0.5) / zoom.k + zoom.y]; };
  const pose = m && !isPlane(m.kind) ? poseAt(m, tr, time, A) : null, tool = s.tool, drawing = tool === "polygon" || tool === "brush" || tool === "erase" || tool === "pick" || tool === "ellipse" || tool === "rect";
  const path = useMemo(() => { if (!m || !tr || isPlane(m.kind)) return ""; const o: string[] = [], n = tr.t.length, hop = Math.max(1, Math.floor(n / 240)); for (let i = 0; i < n; i += hop) { if (Math.abs(tr.t[i] - time) > 4) continue; const p = poseAt(m, tr, tr.t[i], A); o.push(`${o.length ? "L" : "M"}${X(p.x / A).toFixed(1)} ${Y(p.y).toFixed(1)}`); } return o.join(" "); }, [m, tr, box, zoom, Math.round(time * 2), A]); // eslint-disable-line
  if (!g || !box.w) return null;
  // a painted mask lives in the frame it was drawn on, so undo the motion before adding to it
  const toRef = (p: number[]) => { if (!m || !pose) return p; const dx = p[0] * A - pose.x, dy = p[1] - pose.y, c = Math.cos(pose.r), n = Math.sin(pose.r); return [((dx * c + dy * n) / pose.s + m.x * A) / A, (-dx * n + dy * c) / pose.s + m.y]; };
  const finishPoly = () => { if (poly.length > 2) { const x = poly.reduce((a, p) => a + p[0], 0) / poly.length, y = poly.reduce((a, p) => a + p[1], 0) / poly.length; addMask(newMask("polygon", { name: "Outline", points: poly, x, y, t: time, feather: 25 })); } setPoly([]); set({ tool: null }); };
  const down = (e: React.PointerEvent) => {
    if (e.button) return; const p = at(e); (e.currentTarget as Element).setPointerCapture(e.pointerId); e.stopPropagation();
    if (tool === "polygon") { if (poly.length > 2 && Math.hypot(X(p[0]) - X(poly[0][0]), Y(p[1]) - Y(poly[0][1])) < 14) return finishPoly(); return setPoly([...poly, p]); }
    if (tool === "pick") return set({ clicks: [...s.clicks, { x: p[0], y: p[1], add: !e.altKey }].slice(-6) });
    if (tool === "brush" || tool === "erase") { setStroke([p]); return; }
    if (tool === "ellipse" || tool === "rect") { const n = newMask(tool, { name: tool === "ellipse" ? "Ellipse" : "Rectangle", x: p[0], y: p[1], w: 0.02, h: 0.02, t: time, feather: 60 }); addMask(n); set({ tool: null }); drag.current = (q) => patchMask(n.id, () => ({ w: Math.max(0.02, Math.abs(q[0] - p[0]) * A), h: Math.max(0.02, Math.abs(q[1] - p[1])) }), `Add ${n.name}`, "draw-" + n.id); }
  };
  const move = (e: React.PointerEvent) => { const p = at(e); if (tool) setHover(p); if (drag.current && e.buttons) drag.current(p); else if (stroke && e.buttons) { const l = stroke[stroke.length - 1]; if (Math.hypot((p[0] - l[0]) * A, p[1] - l[1]) > s.brush * 0.12) setStroke([...stroke, p]); } };
  const up = () => {
    drag.current = null; if (!stroke) return; const pts = stroke, erase = tool === "erase"; setStroke(null);
    if (m && isRaster(m.kind)) patchMask(m.id, (q) => ({ strokes: [...q.strokes, { erase, size: s.brush / (pose?.s ?? 1), pts: pts.map(toRef) }] }), erase ? "Erase" : "Paint");
    else if (!erase) { const x = pts.reduce((a, p) => a + p[0], 0) / pts.length, y = pts.reduce((a, p) => a + p[1], 0) / pts.length; addMask(newMask("brush", { name: "Painted", strokes: [{ erase: false, size: s.brush, pts }], x, y, t: time, feather: 30 })); }
  };
  const grip = (f: (p: number[], from: number[]) => void) => (e: React.PointerEvent) => { if (tool) return; e.stopPropagation(); el.current!.setPointerCapture(e.pointerId); const from = at(e); drag.current = (p) => f(p, from); };
  const P = pose && m ? { x: pose.x / A, y: pose.y, s: pose.s, rot: (pose.r * 180) / Math.PI } : null, key = m ? "move-" + m.id : "";
  const spin = (qx: number, qy: number) => { const c = Math.cos(pose!.r), n = Math.sin(pose!.r); return [X((pose!.x + (qx * c - qy * n) * pose!.s) / A), Y(pose!.y + (qx * n + qy * c) * pose!.s)]; };
  const dot = (p: number[], name: string, on: (e: React.PointerEvent) => void, cur: string, r = 6) => <circle key={name} cx={p[0]} cy={p[1]} r={r} className="grab" style={{ cursor: cur }} onPointerDown={on}><title>{name}</title></circle>;
  const handles = () => {
    if (!m || !m.on) return null;
    if (isPlane(m.kind)) {
      const h = horizonAt(m, tr, time), v = (u: number) => h.c + (u - 0.5) * A * Math.tan(h.a), y0 = m.y, r0 = m.rot;
      return <g><line x1={X(0)} y1={Y(v(0))} x2={X(1)} y2={Y(v(1))} className="plane" />{dot([X(0.5), Y(v(0.5))], "Move the horizon", grip((p, f) => patchMask(m.id, () => ({ y: Math.min(1.5, Math.max(-0.5, y0 + p[1] - f[1])) }), "Move horizon", key)), "ns-resize", 7)}{dot([X(0.9), Y(v(0.9))], "Tilt the horizon", grip((p, f) => patchMask(m.id, () => ({ rot: r0 + (Math.atan2(p[1] - f[1], 0.4 * A) * 180) / Math.PI }), "Tilt horizon", key)), "ns-resize")}</g>;
    }
    if (!P) return null; const bad = !!tr && pose!.conf < 0.35, big = isRaster(m.kind) ? 0.12 : m.w, tall = isRaster(m.kind) ? 0.12 : m.h;
    const c = [X(P.x), Y(P.y)], a = spin(big, 0), b = spin(0, tall), t = spin(0, -tall - 0.05 / pose!.s);
    const from = (p: number[]) => { const dx = p[0] * A - pose!.x, dy = p[1] - pose!.y; return [Math.hypot(dx, dy), Math.atan2(dy, dx)]; }, free = !m.track && !m.keys.length && !isRaster(m.kind);
    return <g className={bad ? "lost" : ""}>{path && <path d={path} className="trail" />}
      {!isRaster(m.kind) && <g transform={`translate(${c[0]} ${c[1]}) rotate(${P.rot})`}>{m.kind === "ellipse" ? <><ellipse rx={m.w * P.s * H} ry={m.h * P.s * H} className="shape" /><ellipse rx={m.w * P.s * H * (1 - m.feather / 100)} ry={m.h * P.s * H * (1 - m.feather / 100)} className="soft" /></> : <><rect x={-m.w * P.s * H} y={-m.h * P.s * H} width={2 * m.w * P.s * H} height={2 * m.h * P.s * H} className="shape" /></>}</g>}
      {dot(c, "Move", grip((p, f) => moveMask(m, { x: P.x + p[0] - f[0], y: P.y + p[1] - f[1], s: free ? 1 : P.s, rot: P.rot }, time, key)), "move", 8)}
      {free && dot(a, "Width", grip((p) => patchMask(m.id, () => ({ w: Math.max(0.01, from(p)[0] / P.s) }), "Resize mask", key + "w")), "ew-resize")}{free && dot(b, "Height", grip((p) => patchMask(m.id, () => ({ h: Math.max(0.01, from(p)[0] / P.s) }), "Resize mask", key + "h")), "ns-resize")}
      {!free && dot(a, "Size", grip((p, f) => moveMask(m, { x: P.x, y: P.y, s: Math.max(0.05, (P.s * from(p)[0]) / Math.max(from(f)[0], 1e-3)), rot: P.rot }, time, key)), "nesw-resize")}
      {dot(t, "Turn", grip((p, f) => moveMask(m, { x: P.x, y: P.y, s: free ? 1 : P.s, rot: P.rot + ((from(p)[1] - from(f)[1]) * 180) / Math.PI }, time, key)), "grab", 5)}
      {bad && <text x={c[0] + 14} y={c[1] - 12}>Lost here</text>}</g>;
  };
  const line = (p: number[][]) => p.map((q, i) => `${i ? "L" : "M"}${X(q[0])} ${Y(q[1])}`).join(" ");
  return <svg ref={el} className="over" data-draw={drawing} style={{ left: box.l, top: box.t, width: box.w, height: box.h }} onPointerDown={drawing ? down : undefined} onPointerMove={move} onPointerUp={up} onPointerCancel={up} onPointerLeave={() => setHover(null)} onDoubleClick={(e) => { if (tool === "polygon") { e.stopPropagation(); finishPoly(); } }} aria-label="Mask editor">
    {!drawing && s.panel === "areas" && handles()}
    {tool === "polygon" && <><path d={line(hover ? [...poly, hover] : poly)} className="shape" />{poly.map((p, i) => <circle key={i} cx={X(p[0])} cy={Y(p[1])} r={i ? 3.5 : 7} className="grab" />)}</>}
    {stroke && <path d={line(stroke.length > 1 ? stroke : [stroke[0], [stroke[0][0] + 1e-4, stroke[0][1]]])} className={tool === "erase" ? "rub" : "paint"} style={{ strokeWidth: s.brush * H }} />}
    {(tool === "brush" || tool === "erase") && hover && <circle cx={X(hover[0])} cy={Y(hover[1])} r={(s.brush * H) / 2} className="shape" />}
    {tool === "pick" && s.clicks.map((p, i) => <circle key={i} cx={X(p.x)} cy={Y(p.y)} r={6} className={p.add ? "yes" : "no"} />)}
  </svg>;
}
