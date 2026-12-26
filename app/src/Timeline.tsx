import { useRef } from "react";
import { clock } from "./api";
import { isPlane } from "./spatial";
import { current, edges, goTo, lookName, moveCut, patchPart, shown, sceneOf, useStore } from "./store";

/** Scenes, parts, keyframes and tracking for the clip on screen. It selects and marks; it doesn't edit video. */
export default function Timeline({ time }: { time: number }) {
  const s = useStore((x) => x), c = current(s), D = c?.info?.seconds ?? 0, el = useRef<HTMLDivElement>(null), drag = useRef<((t: number) => void) | null>(null);
  if (!c?.grade || !D) return null;
  const g = shown(s), m = g?.masks?.find((x) => x.id === s.mask), tr = m?.track ? s.tracks.get(m.track) : null, pct = (t: number) => `${(Math.min(Math.max(t, 0), D) / D) * 100}%`, i = sceneOf(s), fps = c.info!.fps || 30;
  const at = (e: { clientX: number }) => { const r = el.current!.getBoundingClientRect(); return Math.min(D, Math.max(0, ((e.clientX - r.left) / r.width) * D)); };
  const hold = (f: (t: number) => void) => (e: React.PointerEvent) => { e.stopPropagation(); el.current!.setPointerCapture(e.pointerId); drag.current = f; };
  const busy = s.job?.path === c.path, rich = c.cuts.length > 0 || c.segments.length > 0 || c.found?.length || m || s.mark !== null || s.panel !== "whole"; if (!rich) return null;
  return <div className="tl" ref={el} onPointerDown={(e) => { el.current!.setPointerCapture(e.pointerId); drag.current = (t) => goTo(t); goTo(at(e)); }} onPointerMove={(e) => e.buttons && drag.current?.(at(e))} onPointerUp={() => (drag.current = null)} aria-label="Scenes and parts">
    <div className="lane scenes">{edges(c).map(([a, b], k) => <button key={k} className="scene" data-on={k === i} style={{ left: pct(a), width: `calc(${pct(b - a)} - 2px)` }} title={`Scene ${k + 1}: ${clock(a)} to ${clock(b)}\n${lookName(k ? c.cuts[k - 1].grade : c.grade, s)}${k && c.cuts[k - 1].why ? "\n" + c.cuts[k - 1].why : ""}`} tabIndex={-1}><span>{c.cuts.length ? k + 1 : "One scene"}</span></button>)}
      {c.cuts.map((k, j) => <i key={j} className="edge" style={{ left: pct(k.t) }} title={`${k.why || "Scene boundary"}. Drag to move.`} onPointerDown={hold((t) => moveCut(j, { t: Math.round(t * fps) / fps }, "cut-" + j))} />)}
      {c.cuts.map((k, j) => k.blend > 0 && <em key={"b" + j} style={{ left: pct(k.t - k.blend / 2), width: pct(k.blend) }} />)}
      {c.found?.map((f, j) => <i key={"f" + j} className="maybe" style={{ left: pct(f.t) }} title={`Suggested: ${f.why}`} />)}</div>
    {(c.segments.length > 0 || s.mark !== null) && <div className="lane parts">{c.segments.map((p, k) => <span key={p.id} className="part" data-off={!p.on} style={{ left: pct(p.a), width: pct(p.b - p.a) }} title={`${p.name || `Part ${k + 1}`}: ${clock(p.a, fps)} to ${clock(p.b, fps)}`}><i onPointerDown={hold((t) => patchPart(p.id, { a: Math.min(p.b - 0.1, t) }, "pa-" + p.id))} /><i onPointerDown={hold((t) => patchPart(p.id, { b: Math.max(p.a + 0.1, t) }, "pb-" + p.id))} /></span>)}{s.mark !== null && <b className="mark" style={{ left: pct(s.mark) }} />}</div>}
    {m && (tr || m.keys.length > 0) && <div className="lane follow" title={tr ? `${m.name}: ${isPlane(m.kind) ? "horizon found" : "tracked"} for ${Math.round(tr.good * 100)}% of this stretch. Red is where it was lost.` : "Keyframes"}>
      {tr && <span className="good" style={{ left: pct(tr.from), width: pct(tr.to - tr.from) }} />}{tr?.lost.map(([a, b], k) => <span key={k} className="bad" style={{ left: pct(a), width: `max(2px, ${pct(b - a)})` }} />)}
      {m.keys.map((k) => <button key={k.t} className="key" style={{ left: pct(k.t) }} title={`Keyframe at ${clock(k.t, fps)}`} onPointerDown={(e) => { e.stopPropagation(); goTo(k.t); }} />)}</div>}
    <b className="head" style={{ left: pct(time) }} />{busy && <i className="run" style={{ width: `${s.job!.progress * 100}%` }} />}
  </div>;
}
