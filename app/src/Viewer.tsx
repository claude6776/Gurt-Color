import { useCallback, useEffect, useRef, useState } from "react";
import { call, clock, floats, Frame, frame, Grade, pick } from "./api";
import { Painter } from "./gl";
import Scopes, { measure } from "./Scopes";
import { add, current, oops, patch, relink, set, useStore } from "./store";
import { IconButton, typing, useSetting } from "./ui";
import { onEvent } from "./api";

const proxyHear = new Set<(m: any) => void>();
onEvent((m) => { if (m.event === "proxy") proxyHear.forEach((f) => f(m)); });

export default function Viewer({ onBanding }: { onBanding: (b: string) => void }) {
  const clip = useStore(current), conversion = useStore((s) => s.conversion), ready = useStore((s) => !!s.hello);
  const grade = clip?.grade ?? null, info = clip?.info, path = clip?.path ?? "";
  const [still, setStill] = useState<Frame | null>(null), [time, setTime] = useState(0), [playing, setPlaying] = useState(false), [making, setMaking] = useState<number | null>(null);
  const [split, setSplit] = useState(0.5), [compare, setCompare] = useSetting("compare", true), [hold, setHold] = useState(false), [warn, setWarn] = useSetting("clipping", false), [muted, setMuted] = useSetting("muted", false);
  const [wide, setWide] = useSetting("quality", 1280), [play, setPlay] = useSetting("proxy", 720), [scopes, setScopes] = useSetting("showscopes", false);
  const [zoom, setZoom] = useState({ k: 1, x: 0.5, y: 0.5 }), [beat, setBeat] = useState(0), [box, setBox] = useState({ l: 0, t: 0, w: 0, h: 0 });
  const canvas = useRef<HTMLCanvasElement>(null), video = useRef<HTMLVideoElement>(null), stage = useRef<HTMLDivElement>(null), p = useRef<Painter | null>(null), proxy = useRef<{ path: string; file: string; height: number } | null>(null);
  const source = useRef<Frame | HTMLVideoElement | null>(null), token = useRef(0), live = useRef({ playing: false, path: "" });
  live.current = { playing, path };
  const redraw = useCallback(() => { p.current?.draw(); setBeat((b) => b + 1); }, []);

  useEffect(() => { try { p.current = new Painter(canvas.current!); } catch (e: any) { set({ fatal: e.message }); } }, []);

  /* frames */
  const show = useCallback((f: Frame) => { source.current = f; setStill(f); p.current?.setFrame(f); redraw(); }, [redraw]);
  const seek = useCallback((t: number, wait = 90) => {
    setTime(t); const me = ++token.current, at = live.current.path;
    if (!at) return;
    setTimeout(() => { if (me === token.current) call("frame", { path: at, t, width: wide }).then((f) => { if (me === token.current && at === live.current.path) show(frame(f)); }).catch(oops); }, wait);
  }, [wide, show]);
  useEffect(() => { // a new clip, or new preview quality
    video.current?.pause(); setPlaying(false); setMaking(null); setZoom({ k: 1, x: 0.5, y: 0.5 });
    if (!path || !ready || clip?.state === "missing") { setStill(null); source.current = null; return; }
    const me = ++token.current; setStill(null);
    call("open", { path, width: wide }).then((r) => { if (me !== token.current) return; proxy.current = r.proxy ? { path, ...r.proxy } : null; setTime(r.frame.t); show(frame(r.frame)); }).catch(() => {}); // the clip list explains what went wrong
  }, [path, ready, wide, clip?.state === "failed"]); // eslint-disable-line

  /* live grade: only the newest slider position is computed */
  const flight = useRef(false), next = useRef<Grade | null>(null);
  const relut = useCallback(async (g: Grade) => {
    next.current = g; if (flight.current) return; flight.current = true;
    try { while (next.current) { const want: Grade = next.current; next.current = null; const r = await call("lut", { grade: want }); p.current!.setLut(floats(r.lut), r.n); redraw(); onBanding(r.banding); } } catch (e) { oops(e); } finally { flight.current = false; }
  }, [redraw, onBanding]);
  useEffect(() => { if (grade) relut(grade); }, [grade, conversion, relut]);
  useEffect(() => { const q = p.current; if (!q) return; q.split = hold ? 1 : compare ? split : 0; q.warn = warn; const w = 1 / zoom.k; q.box = [zoom.x - w / 2, zoom.y - w / 2, w, w]; q.draw(); }, [split, hold, compare, warn, zoom]);

  /* playback */
  const toggle = useCallback(async () => {
    const v = video.current!; if (!info?.seconds || !path) return;
    if (live.current.playing) { v.pause(); setPlaying(false); seek(v.currentTime, 0); return; }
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
      token.current++; v.currentTime = time >= info.seconds - 0.1 ? 0 : time; await v.play(); setPlaying(true);
    } catch (e) { setMaking(null); if (live.current.path === at) oops(e); }
  }, [path, info?.seconds, play, time, seek]);
  useEffect(() => { const f = (m: any) => { if (m.path === live.current.path) setMaking((x) => (x === null ? x : m.progress)); }; proxyHear.add(f); return () => void proxyHear.delete(f); }, []);
  useEffect(() => {
    const v = video.current!; if (!playing) return;
    let id = 0, last = 0, stop = false;
    const step = (now: number) => { if (stop) return; source.current = v; p.current!.setVideo(v); p.current!.draw(); if (now - last > 120) { last = now; setTime(v.currentTime); setBeat((b) => b + 1); } id = v.requestVideoFrameCallback(step); };
    id = v.requestVideoFrameCallback(step);
    v.onended = () => { setPlaying(false); seek(v.duration, 0); };
    return () => { stop = true; v.cancelVideoFrameCallback(id); };
  }, [playing, seek]);
  const fps = info?.fps || 30;
  const hop = useCallback((d: number) => { if (!info?.seconds) return; if (live.current.playing) { video.current!.pause(); setPlaying(false); } seek(Math.min(info.seconds, Math.max(0, time + d)), 0); }, [info?.seconds, time, seek]);

  /* keys */
  useEffect(() => {
    const down = (e: KeyboardEvent) => {
      if (typing(e) || document.querySelector(".veil") || e.ctrlKey || e.metaKey || e.altKey) return;
      if (e.key === " ") { if ((e.target as HTMLElement).tagName !== "BUTTON") { e.preventDefault(); toggle(); } }
      else if (e.key.toLowerCase() === "b") setHold(true);
      else if (e.key.toLowerCase() === "c") setCompare(!compare);
      else if (e.key.toLowerCase() === "f") document.fullscreenElement ? document.exitFullscreen() : stage.current?.requestFullscreen();
      else if (e.key === "0") setZoom({ k: 1, x: 0.5, y: 0.5 });
      else if ((e.key === "ArrowLeft" || e.key === "ArrowRight") && !(e.target as HTMLElement).matches("input[type=range]")) { e.preventDefault(); hop((e.key === "ArrowLeft" ? -1 : 1) * (e.shiftKey ? 1 : 1 / fps)); }
    };
    const up = (e: KeyboardEvent) => { if (e.key.toLowerCase() === "b") setHold(false); }, blur = () => setHold(false);
    addEventListener("keydown", down); addEventListener("keyup", up); addEventListener("blur", blur);
    return () => { removeEventListener("keydown", down); removeEventListener("keyup", up); removeEventListener("blur", blur); };
  }, [toggle, hop, fps, compare, setCompare]);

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
  const grab = useCallback(() => (source.current && p.current?.currentLut ? measure(source.current, p.current.currentLut) : null), []);

  return <div className="viewer">
    <div className="stage" ref={stage}>
      <canvas ref={canvas} className="view" style={{ visibility: on ? "visible" : "hidden", "--ratio": info ? info.width / info.height : 1.7778, cursor: zoom.k > 1 ? "grab" : compare ? "ew-resize" : "default" } as React.CSSProperties} aria-label="Preview" onPointerDown={down} onPointerMove={move} onPointerUp={() => (drag.current = null)} onDoubleClick={() => setZoom(zoom.k > 1 ? { k: 1, x: 0.5, y: 0.5 } : clampZoom(3, 0.5, 0.5))} />
      <video ref={video} muted={muted} crossOrigin="anonymous" playsInline hidden />
      {on && (compare || hold) && <div className="divider" style={{ left: box.l, top: box.t, width: box.w, height: box.h }}>{at >= 0 && at <= 1 && !hold && <i style={{ left: `${at * 100}%` }} />}{at > 0.12 && <span>{hold ? "As recorded" : "Before"}</span>}{at < 0.88 && <span className="r">After</span>}</div>}
      {!clip && ready && <div className="empty"><h2>Drop your ride here</h2><p>Clips, a whole folder, or a saved project. Then press Grade my ride and Gurt makes them match.</p><button className="go" onClick={async () => add(await pick("clips"))}>Add clips</button></div>}
      {clip && !still && !playing && (clip.state === "failed" ? <div className="empty"><h2>Can't open this one</h2><p>{clip.error}</p><button onClick={() => { patch(path, () => ({ state: "new" })); }}>Try again</button></div>
        : clip.state === "missing" ? <div className="empty"><h2>This file moved</h2><p>{clip.path}</p><button onClick={() => relink()}>Find it</button></div> : <div className="empty"><span className="spin" /><p>Reading {clip.name}</p></div>)}
      {making !== null && <div className="making glass"><span className="spin" />Getting smooth playback ready{making > 0.01 ? `, ${Math.round(making * 100)}%` : ""}. Exports always use your original.<button onClick={() => call("stop_proxy")}>Stop</button></div>}
    </div>
    <div className="bar">
      <IconButton n="back" label="Back one frame (Left arrow)" disabled={!info?.seconds} onClick={() => hop(-1 / fps)} /><IconButton n={playing ? "pause" : "play"} fill label={playing ? "Pause (Space)" : "Play (Space)"} disabled={!info?.seconds || making !== null} onClick={toggle} /><IconButton n="next" label="Forward one frame (Right arrow)" disabled={!info?.seconds} onClick={() => hop(1 / fps)} />
      <span className="tc">{clock(time, fps)}</span>
      <input id="time" aria-label="Time" type="range" min={0} max={info?.seconds || 1} step={0.01} value={time} disabled={!info?.seconds} style={{ "--a": "0%", "--b": `${(time / (info?.seconds || 1)) * 100}%` } as React.CSSProperties} onChange={(e) => { const t = +e.target.value; if (playing) { video.current!.currentTime = t; setTime(t); } else seek(t); }} />
      <span className="tc dim">{info ? clock(info.seconds, fps) : ""}</span>
      <IconButton n={muted ? "mute" : "sound"} label={muted ? "Sound is off" : "Sound is on"} on={!muted} onClick={() => setMuted(!muted)} /><IconButton n="split" label="Before and after line (C). Hold B for the original." on={compare} onClick={() => setCompare(!compare)} /><IconButton n="clip" label="Mark blown out areas red and pure black areas blue" on={warn} onClick={() => setWarn(!warn)} />
      <button className="chip" aria-pressed={scopes} onClick={() => setScopes(!scopes)}>Scopes</button>
      <select id="quality" aria-label="Preview quality" title="Preview quality for still frames. Playback uses a smaller copy. Exports always use your original." value={`${wide}/${play}`} onChange={(e) => { const [a, b] = e.target.value.split("/").map(Number); setWide(a); setPlay(b); }}><option value="1280/540">Fast preview</option><option value="1280/720">Good preview</option><option value="1920/1080">Sharp preview</option><option value="3840/1080">Full size stills</option></select>
      <button className="chip" title="Scroll on the picture to zoom, drag to move. Press 0 to fit." onClick={() => setZoom({ k: 1, x: 0.5, y: 0.5 })}>{zoom.k === 1 ? "Fit" : `${Math.round(zoom.k * 100)}%`}</button><IconButton n="full" label="Full screen (F)" onClick={() => (document.fullscreenElement ? document.exitFullscreen() : stage.current?.requestFullscreen())} />
    </div>
    {scopes && on && <Scopes grab={grab} beat={beat} />}
  </div>;
}
