import { useCallback, useEffect, useRef, useState } from "react";
import { base, call, clock, Frame, frame, Grade, pick } from "./api";
import { Composer } from "./compose";
import { Painter } from "./gl";
import Overlay from "./Overlay";
import Scopes from "./Scopes";
import { live as liveMasks } from "./spatial";
import { add, allGrades, Compare, current, edges, follow, get, gradeIn, lookName, markPart, needTracks, oops, patch, relink, sceneOf, set, useStore } from "./store";
import Timeline from "./Timeline";
import { IconButton, typing, useSetting } from "./ui";
import { onEvent } from "./api";

const proxyHear = new Set<(m: any) => void>();
onEvent((m) => { if (m.event === "proxy") proxyHear.forEach((f) => f(m)); });

const IDENTITY = (() => { const d = new Float32Array(24); for (let i = 0; i < 8; i++) d.set([i & 1, (i >> 1) & 1, i >> 2], i * 3); return d; })();
/** A mask with no changes yet still needs drawing, so its area can be shown. */
const ghosts = new WeakMap<Grade, Map<string, Grade>>();
function ghost(g: Grade, id: string): Grade {
  if (!g.masks?.some((m) => m.id === id && m.on) || liveMasks(g).some((m) => m.id === id)) return g;
  let q = ghosts.get(g); if (!q) ghosts.set(g, (q = new Map())); let o = q.get(id);
  if (!o) q.set(id, (o = { ...g, masks: g.masks.map((m) => (m.id === id ? { ...m, opacity: Math.max(1, m.opacity), adj: { ...m.adj, exposure: 0.001 } } : m)) })); return o;
}

export default function Viewer({ onBanding }: { onBanding: (b: string) => void }) {
  const clip = useStore(current), conversion = useStore((s) => s.conversion), ready = useStore((s) => !!s.hello), tracks = useStore((s) => s.tracks), library = useStore((s) => s.library.items), against = useStore((s) => s.against), jump = useStore((s) => s.jump), panel = useStore((s) => s.panel), mask = useStore((s) => s.mask), tool = useStore((s) => s.tool), overlay = useStore((s) => s.overlay), clips = useStore((s) => s.clips), reference = useStore((s) => s.reference);
  const grade = clip?.grade ?? null, info = clip?.info, path = clip?.path ?? "";
  const [still, setStill] = useState<Frame | null>(null), [time, setTime] = useState(0), [playing, setPlaying] = useState(false), [making, setMaking] = useState<number | null>(null);
  const [split, setSplit] = useState(0.5), [compare, setCompare] = useSetting("compare", true), [hold, setHold] = useState(false), [warn, setWarn] = useSetting("clipping", false), [muted, setMuted] = useSetting("muted", false);
  const [wide, setWide] = useSetting("quality", 1280), [play, setPlay] = useSetting("proxy", 720), [scopes, setScopes] = useSetting("showscopes", false);
  const [zoom, setZoom] = useState({ k: 1, x: 0.5, y: 0.5 }), [beat, setBeat] = useState(0), [box, setBox] = useState({ l: 0, t: 0, w: 0, h: 0 });
  const canvas = useRef<HTMLCanvasElement>(null), video = useRef<HTMLVideoElement>(null), stage = useRef<HTMLDivElement>(null), p = useRef<Painter | null>(null), proxy = useRef<{ path: string; file: string; height: number } | null>(null);
  const source = useRef<Frame | HTMLVideoElement | null>(null), token = useRef(0), live = useRef({ playing: false, path: "" });
  live.current = { playing, path };
  const composer = useRef<Composer | null>(null), other = useRef<HTMLCanvasElement>(null), p2 = useRef<Painter | null>(null), c2 = useRef<Composer | null>(null), drawnAt = useRef(0), until = useRef<number | null>(null), [side, setSide] = useState<Frame | null>(null);
  const args = useRef({ clip, tracks, against, mask: "", tint: false, onBanding, compare, side }); args.current = { clip, tracks, against, mask: panel === "areas" ? mask : "", tint: overlay || !!tool, onBanding, compare, side };
  /** Draw whatever frame is loaded, graded for its own moment. */
  const paint = useCallback(() => {
    const { clip, tracks, against, mask, tint, onBanding, compare, side } = args.current, q = p.current, src = source.current; if (!q || !src || !clip?.grade || !clip.info) return;
    const t = drawnAt.current, A = clip.info.width / clip.info.height, g = mask ? ghost(clip.grade, mask) : clip.grade, cuts = mask ? clip.cuts.map((k) => ({ ...k, grade: ghost(k.grade, mask) })) : clip.cuts;
    const show = mask && (tint || g !== clip.grade || cuts.some((k, i) => k.grade !== clip.cuts[i].grade)) ? mask : "", r = composer.current!.frame(q, clip.path, g, cuts, clip.curve ? tracks.get(clip.curve) ?? null : null, tracks, t, A, show);
    if (!r) return; onBanding(r.banding); q.draw();
    if (!compare || against.kind === "original" || !other.current) return;
    const z = (p2.current ??= new Painter(other.current)), o = against.kind === "version" ? clip.versions[against.i]?.grade : against.kind === "scene" ? gradeIn(clip, against.i) : null; z.split = 0;
    if (o) { if (src instanceof HTMLVideoElement) z.setVideo(src); else z.setFrame(src); if (!c2.current!.frame(z, `${clip.path}#${against.kind}${"i" in against ? against.i : ""}`, o, [], null, tracks, t, A)) return; z.box = q.box; }
    else if (side) { z.setFrame(side); z.setLut(IDENTITY, 2, 1); z.numbers = { ...z.numbers, count: 0, det: [0, 0, 0, 0, 0, 0, 0], vig: z.numbers.vig.map((v, i) => (i === 9 ? 0 : v)) }; z.box = [0, 0, 1, 1]; }
    z.draw();
  }, []);
  const redraw = useCallback(() => { paint(); setBeat((b) => b + 1); }, [paint]);

  useEffect(() => { try { p.current = new Painter(canvas.current!); composer.current = new Composer(() => redraw(), oops); c2.current = new Composer(() => redraw(), oops); p.current.onRestore = redraw; } catch (e: any) { set({ fatal: e.message }); } }, []); // eslint-disable-line

  /* frames */
  const show = useCallback((f: Frame) => { source.current = f; drawnAt.current = f.t; setStill(f); p.current?.setFrame(f); redraw(); }, [redraw]);
  const seek = useCallback((t: number, wait = 90) => {
    setTime(t); set({ time: t }); const me = ++token.current, at = live.current.path;
    if (!at) return;
    setTimeout(() => { if (me === token.current) call("frame", { path: at, t, width: wide }).then((f) => { if (me === token.current && at === live.current.path) show(frame(f)); }).catch(oops); }, wait);
  }, [wide, show]);
  useEffect(() => { // a new clip, or new preview quality
    video.current?.pause(); setPlaying(false); setMaking(null); setZoom({ k: 1, x: 0.5, y: 0.5 });
    if (!path || !ready || clip?.state === "missing") { setStill(null); source.current = null; return; }
    const me = ++token.current; setStill(null); set({ mask: "", tool: null, clicks: [], mark: null, against: { kind: "original" }, time: 0 });
    call("open", { path, width: wide }).then((r) => { if (me !== token.current) return; proxy.current = r.proxy ? { path, ...r.proxy } : null; setTime(r.frame.t); set({ time: r.frame.t }); show(frame(r.frame)); }).catch(() => {}); // the clip list explains what went wrong
  }, [path, ready, wide, clip?.state === "failed"]); // eslint-disable-line

  /* live grade */
  useEffect(() => { composer.current?.forget(); c2.current?.forget(); redraw(); }, [conversion, library, redraw]);
  useEffect(() => { if (clip) needTracks([clip.curve, ...allGrades(clip).flatMap((g) => (g.masks ?? []).map((m) => m.track))]); }, [clip]);
  useEffect(() => { if (clip?.state === "ready") follow(); }, [path, clip?.state]); // the sky mask a new clip arrived with
  useEffect(() => { if (grade && !playing) redraw(); }, [grade, clip?.cuts, clip?.curve, tracks, against, mask, panel, overlay, tool, side, compare]); // eslint-disable-line
  useEffect(() => { // another clip or a picture on the left side
    setSide(null); if (against.kind !== "clip" && against.kind !== "image") return; let on = true; const c = against.kind === "clip" ? get().clips.find((x) => x.path === against.path) : null, mid = (c?.info?.seconds ?? 0) / 2;
    (c ? call("still", { path: c.path, t: mid, grade: c.grade, cuts: c.cuts, curve: c.curve, width: wide }) : call("frame", { path: against.path, t: 0, width: wide })).then((f) => { if (on) setSide(frame(f)); }).catch(oops); return () => { on = false; };
  }, [against, wide]);
  useEffect(() => { const q = p.current; if (!q) return; q.split = hold ? 1 : compare && against.kind === "original" ? split : 0; q.warn = warn; const w = 1 / zoom.k; q.box = [zoom.x - w / 2, zoom.y - w / 2, w, w]; redraw(); }, [split, hold, compare, warn, zoom, against]); // eslint-disable-line

  /* playback */
  const stop = useCallback(() => { const v = video.current!; v.pause(); until.current = null; setPlaying(false); }, []);
  const toggle = useCallback(async (from?: number, end?: number) => {
    const v = video.current!; if (!info?.seconds || !path) return;
    if (live.current.playing) { stop(); if (from === undefined) return seek(v.currentTime, 0); } const start = from ?? time;
    const at = path;
    try {
      if (proxy.current?.path !== at || proxy.current.height !== play) {
        setMaking(0);
        const r = await call("proxy", { path: at, height: play });
        if (r.stopped || live.current.path !== at) return setMaking(null);
        proxy.current = { path: at, ...r }; setMaking(null);
      }
      const url = `gurt-play://proxy/${proxy.current!.file}`;
      if (v.src !== url) { v.src = url; await new Promise<void>((ok, no) => { v.onloadeddata = () => ok(); v.onerror = () => no(new Error("The playback copy wouldn't play. Try another playback quality.")); }); }
      token.current++; until.current = end ?? null; v.currentTime = start >= info.seconds - 0.1 ? 0 : start; await v.play(); setPlaying(true);
    } catch (e) { setMaking(null); if (live.current.path === at) oops(e); }
  }, [path, info?.seconds, play, time, seek, stop]);
  useEffect(() => { const f = (m: any) => { if (m.path === live.current.path) setMaking((x) => (x === null ? x : m.progress)); }; proxyHear.add(f); return () => void proxyHear.delete(f); }, []);
  useEffect(() => {
    const v = video.current!; if (!playing) return;
    let id = 0, last = 0, slow = 0, off = false;
    const step = (now: number, meta: { mediaTime: number }) => {
      if (off) return; source.current = v; drawnAt.current = meta.mediaTime; p.current!.setVideo(v); paint();
      if (now - last > 120) { last = now; setTime(meta.mediaTime); setBeat((b) => b + 1); } if (now - slow > 600) { slow = now; set({ time: meta.mediaTime }); }
      if (until.current !== null && meta.mediaTime >= until.current - 0.02) { const t = until.current; stop(); return seek(t, 0); }
      id = v.requestVideoFrameCallback(step);
    };
    id = v.requestVideoFrameCallback(step);
    v.onended = () => { setPlaying(false); seek(v.duration, 0); };
    return () => { off = true; v.cancelVideoFrameCallback(id); };
  }, [playing, seek, stop, paint]);
  useEffect(() => { if (!jump) return; if (jump.until !== undefined) { toggle(jump.t, jump.until); return; } if (live.current.playing) { video.current!.currentTime = jump.t; setTime(jump.t); set({ time: jump.t }); } else seek(jump.t, 40); }, [jump]); // eslint-disable-line
  const fps = info?.fps || 30;
  const hop = useCallback((d: number) => { if (!info?.seconds) return; if (live.current.playing) stop(); seek(Math.min(info.seconds, Math.max(0, time + d)), 0); }, [info?.seconds, time, seek, stop]);

  /* keys */
  useEffect(() => {
    const down = (e: KeyboardEvent) => {
      if (typing(e) || document.querySelector(".veil") || e.ctrlKey || e.metaKey || e.altKey) return;
      if (e.key === " ") { if ((e.target as HTMLElement).tagName !== "BUTTON") { e.preventDefault(); toggle(); } }
      else if (e.key.toLowerCase() === "b") setHold(true);
      else if (e.key.toLowerCase() === "c") setCompare(!compare);
      else if (e.key.toLowerCase() === "f") document.fullscreenElement ? document.exitFullscreen() : stage.current?.requestFullscreen();
      else if (e.key.toLowerCase() === "i" || e.key.toLowerCase() === "o") { set({ time: live.current.playing ? video.current!.currentTime : time }); markPart(e.key.toLowerCase() === "i" ? "in" : "out"); }
      else if (e.key === "Escape") set({ tool: null, clicks: [] });
      else if (e.key === "0") setZoom({ k: 1, x: 0.5, y: 0.5 });
      else if ((e.key === "ArrowLeft" || e.key === "ArrowRight") && !(e.target as HTMLElement).matches("input[type=range]")) { e.preventDefault(); hop((e.key === "ArrowLeft" ? -1 : 1) * (e.shiftKey ? 1 : 1 / fps)); }
    };
    const up = (e: KeyboardEvent) => { if (e.key.toLowerCase() === "b") setHold(false); }, blur = () => setHold(false);
    addEventListener("keydown", down); addEventListener("keyup", up); addEventListener("blur", blur);
    return () => { removeEventListener("keydown", down); removeEventListener("keyup", up); removeEventListener("blur", blur); };
  }, [toggle, hop, fps, compare, setCompare, time]);

  /* zoom, pan and the before/after line */
  const clampZoom = (k: number, x: number, y: number) => { const kk = Math.min(8, Math.max(1, k)), h = 0.5 / kk; return { k: kk, x: Math.min(1 - h, Math.max(h, x)), y: Math.min(1 - h, Math.max(h, y)) }; };
  const drag = useRef<{ what: "wipe" | "pan"; x: number; y: number; z: typeof zoom } | null>(null);
  const spot = (e: { clientX: number; clientY: number }) => { const r = canvas.current!.getBoundingClientRect(); return { u: (e.clientX - r.left) / r.width, v: (e.clientY - r.top) / r.height }; };
  const wipeTo = (u: number) => setSplit(Math.min(1, Math.max(0, zoom.x + (u - 0.5) / zoom.k)));
  const wipeAt = (split - zoom.x) * zoom.k + 0.5;
  const down = (e: React.PointerEvent) => { canvas.current!.setPointerCapture(e.pointerId); const { u } = spot(e), what = zoom.k === 1 && compare ? "wipe" : compare && Math.abs(u - wipeAt) < 0.03 ? "wipe" : "pan"; drag.current = { what, x: e.clientX, y: e.clientY, z: zoom }; if (what === "wipe") wipeTo(u); };
  const move = (e: React.PointerEvent) => { const d = drag.current; if (!d || !e.buttons) return; if (d.what === "wipe") return wipeTo(spot(e).u); const r = canvas.current!.getBoundingClientRect(); setZoom(clampZoom(d.z.k, d.z.x - (e.clientX - d.x) / r.width / d.z.k, d.z.y - (e.clientY - d.y) / r.height / d.z.k)); };
  useEffect(() => { const c = canvas.current!, f = (e: WheelEvent) => { e.preventDefault(); const { u, v } = spot(e); setZoom((z) => { const k = Math.min(8, Math.max(1, z.k * Math.exp(-e.deltaY / 500))), px = z.x + (u - 0.5) / z.k, py = z.y + (v - 0.5) / z.k; return clampZoom(k, px - (u - 0.5) / k, py - (v - 0.5) / k); }); }; c.addEventListener("wheel", f, { passive: false }); return () => c.removeEventListener("wheel", f); }, []); // eslint-disable-line
  useEffect(() => { const c = canvas.current!, f = () => setBox({ l: c.offsetLeft, t: c.offsetTop, w: c.offsetWidth, h: c.offsetHeight }), o = new ResizeObserver(f); o.observe(c); o.observe(c.parentElement!); return () => o.disconnect(); }, []);
  const on = !!grade && (!!still || playing), at = hold ? 1 : wipeAt;
  const grab = useCallback(() => p.current?.sample() ?? null, []);
  const s = get(), scene = sceneOf(s), rivals: [string, string, Compare][] = clip ? [["original", "Original", { kind: "original" }], ...clip.versions.map((v, i): [string, string, Compare] => ["v" + i, `Version: ${v.name}`, { kind: "version", i }]), ...(clip.cuts.length ? edges(clip).map((_, i): [string, string, Compare] => ["s" + i, `Scene ${i + 1}'s grade`, { kind: "scene", i }]) : []), ...clips.filter((c) => c.path !== path && c.grade && c.state === "ready").slice(0, 60).map((c): [string, string, Compare] => ["c" + c.path, `Clip: ${c.name}`, { kind: "clip", path: c.path }]), ...(reference ? [["ref", `Reference: ${base(reference)}`, { kind: "image", path: reference }] as [string, string, Compare]] : [])] : [];
  const rival = against.kind === "original" ? "original" : against.kind === "version" ? "v" + against.i : against.kind === "scene" ? "s" + against.i : against.kind === "clip" ? "c" + against.path : "ref", left = rivals.find((r) => r[0] === rival)?.[1] ?? "Before", sided = against.kind !== "original" && compare && !hold;

  return <div className="viewer">
    <div className="stage" ref={stage}>
      <canvas ref={canvas} className="view" style={{ visibility: on ? "visible" : "hidden", "--ratio": info ? info.width / info.height : 1.7778, cursor: zoom.k > 1 ? "grab" : compare ? "ew-resize" : "default" } as React.CSSProperties} aria-label="Preview" onPointerDown={down} onPointerMove={move} onPointerUp={() => (drag.current = null)} onDoubleClick={() => setZoom(zoom.k > 1 ? { k: 1, x: 0.5, y: 0.5 } : clampZoom(3, 0.5, 0.5))} />
      <canvas ref={other} className="view other" hidden={!on || !sided} style={{ left: box.l, top: box.t, width: box.w, height: box.h, clipPath: `inset(0 ${(1 - Math.min(1, Math.max(0, wipeAt))) * 100}% 0 0)` }} aria-hidden />
      <video ref={video} muted={muted} crossOrigin="anonymous" playsInline hidden />
      {on && (compare || hold) && <div className="divider" style={{ left: box.l, top: box.t, width: box.w, height: box.h }}>{at >= 0 && at <= 1 && !hold && <i style={{ left: `${at * 100}%` }} />}{at > 0.12 && <span>{hold ? "As recorded" : against.kind === "original" ? "Before" : left}</span>}{at < 0.88 && <span className="r">{clip && clip.cuts.length && !playing ? `Scene ${scene + 1}, ${lookName(gradeIn(clip, scene), s)}` : "After"}</span>}</div>}
      {on && !playing && (panel === "areas" || tool) && <Overlay box={box} zoom={zoom} time={time} />}
      {!clip && ready && <div className="empty"><h2>Drop your ride here</h2><p>Clips, a whole folder, or a saved project. Then press Grade my ride and Gurt makes them match.</p><button className="go" onClick={async () => add(await pick("clips"))}>Add clips</button></div>}
      {clip && !still && !playing && (clip.state === "failed" ? <div className="empty"><h2>Can't open this one</h2><p>{clip.error}</p><button onClick={() => { patch(path, () => ({ state: "new" })); }}>Try again</button></div>
        : clip.state === "missing" ? <div className="empty"><h2>This file moved</h2><p>{clip.path}</p><button onClick={() => relink()}>Find it</button></div> : <div className="empty"><span className="spin" /><p>Reading {clip.name}</p></div>)}
      {making !== null && <div className="making glass"><span className="spin" />Getting smooth playback ready{making > 0.01 ? `, ${Math.round(making * 100)}%` : ""}. Exports always use your original.<button onClick={() => call("stop_proxy")}>Stop</button></div>}
    </div>
    <Timeline time={time} />
    <div className="bar">
      <IconButton n="back" label="Back one frame (Left arrow)" disabled={!info?.seconds} onClick={() => hop(-1 / fps)} /><IconButton n={playing ? "pause" : "play"} fill label={playing ? "Pause (Space)" : "Play (Space)"} disabled={!info?.seconds || making !== null} onClick={() => toggle()} /><IconButton n="next" label="Forward one frame (Right arrow)" disabled={!info?.seconds} onClick={() => hop(1 / fps)} />
      <span className="tc">{clock(time, fps)}</span>
      <input id="time" aria-label="Time" type="range" min={0} max={info?.seconds || 1} step={0.01} value={time} disabled={!info?.seconds} style={{ "--a": "0%", "--b": `${(time / (info?.seconds || 1)) * 100}%` } as React.CSSProperties} onChange={(e) => { const t = +e.target.value; if (playing) { video.current!.currentTime = t; setTime(t); set({ time: t }); } else seek(t); }} />
      <span className="tc dim">{info ? clock(info.seconds, fps) : ""}</span>
      <IconButton n={muted ? "mute" : "sound"} label={muted ? "Sound is off" : "Sound is on"} on={!muted} onClick={() => setMuted(!muted)} /><IconButton n="split" label="Before and after line (C). Hold B for the original." on={compare} onClick={() => setCompare(!compare)} />{compare && rivals.length > 1 && <select id="against" aria-label="Compare with" title="What the left side shows" value={rival} onChange={(e) => set({ against: rivals.find((r) => r[0] === e.target.value)![2] })}>{rivals.map(([k, t]) => <option key={k} value={k}>{t}</option>)}</select>}<IconButton n="clip" label="Mark blown out areas red and pure black areas blue" on={warn} onClick={() => setWarn(!warn)} />
      <button className="chip" aria-pressed={scopes} onClick={() => setScopes(!scopes)}>Scopes</button>
      <select id="quality" aria-label="Preview quality" title="Preview quality for still frames. Playback uses a smaller copy. Exports always use your original." value={`${wide}/${play}`} onChange={(e) => { const [a, b] = e.target.value.split("/").map(Number); setWide(a); setPlay(b); }}><option value="1280/540">Fast preview</option><option value="1280/720">Good preview</option><option value="1920/1080">Sharp preview</option><option value="3840/1080">Full size stills</option></select>
      <button className="chip" title="Scroll on the picture to zoom, drag to move. Press 0 to fit." onClick={() => setZoom({ k: 1, x: 0.5, y: 0.5 })}>{zoom.k === 1 ? "Fit" : `${Math.round(zoom.k * 100)}%`}</button><IconButton n="full" label="Full screen (F)" onClick={() => (document.fullscreenElement ? document.exitFullscreen() : stage.current?.requestFullscreen())} />
    </div>
    {scopes && on && <Scopes grab={grab} beat={beat} />}
  </div>;
}
