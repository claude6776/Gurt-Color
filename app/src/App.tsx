import { useCallback, useEffect, useRef, useState } from "react";
import { call, clock, floats, Frame, frame, Grade, Hello, Info, paths, pick, Read, reveal, save, update } from "./api";
import ExportPanel, { useEngineEvents } from "./ExportPanel";
import { Painter } from "./gl";

type Clip = { path: string; name: string; state: "new" | "loading" | "ready" | "failed"; error?: string; info?: Info; frames?: Frame[]; grade?: Grade; read?: Read; undo: Grade[]; pending?: Style; stale?: boolean };
type Style = Pick<Grade, "look" | "custom" | "tweaks">;
const base = (p: string) => p.split(/[\\/]/).pop()!;
const LABEL: Record<string, string> = { strength: "Look strength", exposure: "Exposure", warmth: "Warmth", tint: "Tint", contrast: "Contrast", saturation: "Saturation" };
const KEEP = 6; // clips whose frames stay in memory

export default function App() {
  const [hello, setHello] = useState<Hello | null>(null);
  const [fatal, setFatal] = useState("");
  const [clips, setClips] = useState<Clip[]>([]);
  const [sel, setSel] = useState("");
  const [at, setAt] = useState(0);
  const [scrub, setScrub] = useState<Frame | null>(null);
  const [split, setSplit] = useState(0.5);
  const [hold, setHold] = useState(false);
  const [banding, setBanding] = useState("low");
  const [luts, setLuts] = useState<Record<string, Float32Array>>({});
  const [presets, setPresets] = useState<Record<string, Pick<Grade, "look" | "custom" | "tweaks">>>({});
  const [naming, setNaming] = useState<string | null>(null);
  const [toast, setToast] = useState<{ text: string; bad: boolean; path?: string } | null>(null);
  const [scanning, setScanning] = useState(false);
  const [up, setUp] = useState<{ state: string; version?: string; percent?: number }>({ state: "idle" });
  const [exporting, setExporting] = useState(false);
  const [over, setOver] = useState(false);
  const view = useRef<HTMLCanvasElement>(null), painter = useRef<Painter | null>(null), thumbs = useRef<Painter | null>(null);
  const recent = useRef<string[]>([]);
  const clip = clips.find((c) => c.path === sel), grade = clip?.grade;
  const shown = scrub ?? clip?.frames?.[at] ?? null;
  const say = useCallback((text: string, bad = false, path?: string) => setToast({ text, bad, path }), []);
  const oops = useCallback((e: any) => say(e?.message ?? String(e), true), [say]);
  const patch = useCallback((path: string, f: (c: Clip) => Partial<Clip>) => setClips((cs) => cs.map((c) => (c.path === path ? { ...c, ...f(c) } : c))), []);
  useEffect(() => { if (!toast) return; const t = setTimeout(() => setToast(null), toast.path ? 15000 : toast.bad ? 7000 : 3500); return () => clearTimeout(t); }, [toast]);

  /* start: load looks, presets and the last session */
  useEffect(() => {
    try { painter.current = new Painter(view.current!); thumbs.current = new Painter(document.createElement("canvas")); thumbs.current.split = 0; } catch (e: any) { setFatal(e.message); return; }
    call<Hello>("hello").then((h) => {
      setHello(h);
      if (h.note) say(h.note, true);
      call("presets").then((r) => setPresets(r.presets)).catch(oops);
      try {
        const s = JSON.parse(localStorage.getItem("session") ?? "[]") as { path: string; grade?: Grade; pending?: Style; stale?: boolean }[];
        if (Array.isArray(s) && s.length) setClips(s.filter((x) => typeof x?.path === "string").map((x) => ({ path: x.path, name: base(x.path), state: "new", grade: x.grade, pending: x.pending, stale: x.stale, undo: [] })));
      } catch {}
    }).catch((e) => setFatal(e.message));
  }, [oops, say]);
  useEffect(() => { if (!hello) return; const t = setTimeout(() => { try { localStorage.setItem("session", JSON.stringify(clips.map((c) => ({ path: c.path, grade: c.grade, pending: c.pending, stale: c.stale })))); } catch {} }, 400); return () => clearTimeout(t); }, [clips, hello]);
  useEngineEvents((m) => {
    if (m.event === "update") setUp((u) => ({ ...u, ...m }));
    if (m.event === "engine_down") say("The color engine stopped. It restarts on your next click.", true); });

  const add = useCallback(async (p: string[]) => {
    if (!p.length) return;
    try {
      const r = await call("list", { paths: p });
      if (!r.files.length) return say("No footage in there.", true);
      setClips((cs) => { const have = new Set(cs.map((c) => c.path)); return [...cs, ...r.files.filter((f: string) => !have.has(f)).map((f: string) => ({ path: f, name: base(f), state: "new" as const, undo: [] }))]; });
      setSel((s) => s || r.files[0]);
      if (r.skipped) say(`Skipped ${r.skipped} file${r.skipped > 1 ? "s" : ""} I can't open.`);
    } catch (e) { oops(e); }
  }, [oops, say]);

  /* open the selected clip when its frames aren't loaded */
  useEffect(() => {
    setAt(0); setScrub(null);
    if (!hello) return;
    if (!sel) { if (clips[0]) setSel(clips[0].path); return; }
    recent.current = [sel, ...recent.current.filter((p) => p !== sel)].slice(0, KEEP);
    setClips((cs) => cs.map((c) => (c.frames && !recent.current.includes(c.path) ? { ...c, frames: undefined, state: "new" } : c)));
  }, [sel, hello, clips.length === 0]); // eslint-disable-line
  useEffect(() => {
    if (!hello || !clip || clip.state !== "new") return;
    const path = clip.path;
    patch(path, () => ({ state: "loading" }));
    call("open", { path }).then((r) => patch(path, (c) => ({
      state: "ready", info: r.info, frames: r.frames.map(frame), read: r,
      stale: false, grade: c.grade ? (c.stale ? { ...c.grade, balance: r.balance } : c.grade) : { look: r.ranked[0], custom: null, balance: r.balance, match: 100, mode: r.mode, tweaks: Object.fromEntries(Object.entries(hello.tweaks).map(([k, v]) => [k, v[2]])), ...c.pending }, pending: undefined,
    }))).catch((e) => patch(path, () => ({ state: "failed", error: e.message })));
  }, [clip?.path, clip?.state, hello, patch]); // eslint-disable-line

  /* live preview: only the newest slider position is computed */
  const flight = useRef(false), next = useRef<Grade | null>(null);
  const relut = useCallback(async (g: Grade) => {
    next.current = g;
    if (flight.current) return;
    flight.current = true;
    try {
      while (next.current) {
        const want: Grade = next.current; next.current = null;
        const r = await call("lut", { grade: want });
        painter.current!.setLut(floats(r.lut), r.n); painter.current!.draw(); setBanding(r.banding);
      }
    } catch (e) { oops(e); } finally { flight.current = false; }
  }, [oops]);
  useEffect(() => { if (grade) relut(grade); }, [grade, hello?.conversion, relut]);
  useEffect(() => { if (shown && painter.current) { painter.current.setFrame(shown); painter.current.draw(); } }, [shown]);
  useEffect(() => { if (painter.current) { painter.current.split = hold ? 1 : split; painter.current.draw(); } }, [split, hold]);
  const thumbKey = grade && JSON.stringify([grade.mode, grade.balance, grade.match, hello?.conversion]);
  useEffect(() => {
    if (!grade || !thumbKey) return;
    let live = true;
    const t = setTimeout(() => call("thumbs", { grade }).then((r) => { if (live) setLuts(Object.fromEntries(Object.entries(r.luts).map(([k, v]) => [k, floats(v as string)]))); }).catch(oops), 120);
    return () => { live = false; clearTimeout(t); };
  }, [thumbKey, oops]); // eslint-disable-line

  /* editing */
  const lastEdit = useRef({ key: "", time: 0 });
  const edit = useCallback((key: string, f: (g: Grade) => Partial<Grade>) => {
    if (!sel) return;
    const now = Date.now(), join = lastEdit.current.key === sel + key && now - lastEdit.current.time < 800;
    lastEdit.current = { key: sel + key, time: now };
    patch(sel, (c) => (c.grade ? { grade: { ...c.grade, ...f(c.grade) }, undo: join ? c.undo : [...c.undo.slice(-49), c.grade] } : {}));
  }, [sel, patch]);
  const undo = useCallback(() => { lastEdit.current.key = ""; patch(sel, (c) => (c.undo.length ? { grade: c.undo[c.undo.length - 1], undo: c.undo.slice(0, -1) } : {})); }, [sel, patch]);
  useEffect(() => {
    const typing = (e: KeyboardEvent) => (e.target as HTMLElement).matches?.("input:not([type=range]),select,textarea");
    const down = (e: KeyboardEvent) => {
      if (exporting || typing(e)) return;
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "z") { e.preventDefault(); undo(); }
      if (e.key === "b" && !e.ctrlKey) setHold(true);
    };
    const up = (e: KeyboardEvent) => { if (e.key === "b") setHold(false); };
    const blur = () => setHold(false);
    addEventListener("keydown", down); addEventListener("keyup", up); addEventListener("blur", blur);
    return () => { removeEventListener("keydown", down); removeEventListener("keyup", up); removeEventListener("blur", blur); };
  }, [undo, exporting]);

  async function scan() {
    if (!grade) return;
    const path = sel; setScanning(true);
    try {
      const r = await call<Read>("scan", { path, mode: grade.mode });
      patch(path, (c) => ({ read: r, undo: [...c.undo, c.grade!], grade: { ...c.grade!, balance: r.balance, look: r.ranked[0], custom: null } }));
      say(r.seen.length ? `Spotted ${r.seen.join(", ")}. Picked ${r.ranked[0]}.` : `Picked ${r.ranked[0]}.`);
    } catch (e) { oops(e); } finally { setScanning(false); }
  }
  async function setMode(mode: "log" | "std") {
    if (!grade || grade.mode === mode) return;
    const path = sel;
    try { const r = await call<Read>("scan", { path, mode }); patch(path, (c) => ({ read: r, undo: [...c.undo, c.grade!], grade: { ...c.grade!, mode, balance: r.balance } })); } catch (e) { oops(e); }
  }
  async function reference(p?: string) {
    const image = p ?? (await pick("image"))[0], path = sel;
    if (!image || !grade) return;
    try { const r = await call("reference", { path, image, grade }); patch(path, (c) => ({ undo: [...c.undo, c.grade!], grade: { ...c.grade!, look: "Custom", custom: r.custom } })); say("Matched to your image."); } catch (e) { oops(e); }
  }
  async function conversion(path?: string) {
    const p = path ?? (await pick("cube"))[0];
    if (!p) return;
    try { await call("set_conversion", { path: p }); setHello((h) => h && { ...h, conversion: true });
      setClips((cs) => cs.map((c) => (c.state === "failed" ? c : { ...c, state: "new", frames: undefined, stale: !!c.grade }))); // auto match was measured through the old conversion
      say("Insta360 LUT added. Auto match is updating."); } catch (e) { oops(e); }
  }
  function useOnAll() {
    const { look, custom, tweaks } = grade!, style = { look, custom, tweaks };
    setClips((cs) => cs.map((c) => (c.path === sel ? c : c.grade ? { ...c, undo: [...c.undo.slice(-49), c.grade], grade: { ...c.grade, ...style } } : { ...c, pending: style })));
    say(`Look copied to ${clips.length - 1} other clip${clips.length > 2 ? "s" : ""}. Each keeps its own auto match.`);
  }
  async function exportLut() {
    const p = await save(`${clip!.name.replace(/\.[^.]+$/, "")} ${grade!.look}.cube`);
    if (p) try { await call("export_lut", { grade, out: p, title: grade!.look }); say("LUT saved."); } catch (e) { oops(e); }
  }
  async function resolve() { try { await call("send_resolve", { grade }); say("Sent. In Resolve, press Load from Gurt Color on the effect."); } catch (e) { oops(e); } }
  async function preset(name: string) { try { const r = await call("presets", { save: { name, grade } }); setPresets(r.presets); setNaming(null); say("Preset saved."); } catch (e) { oops(e); } }
  function drop(e: React.DragEvent) {
    e.preventDefault(); setOver(false);
    const p = paths([...e.dataTransfer.files]);
    if (p.length === 1 && /\.cube$/i.test(p[0])) conversion(p[0]); else add(p);
  }
  const scrubTimer = useRef<ReturnType<typeof setTimeout>>(undefined), scrubToken = useRef(0);
  const [time, setTime] = useState(0);
  useEffect(() => { scrubToken.current++; clearTimeout(scrubTimer.current); setTime(clip?.frames?.[at]?.t ?? 0); }, [sel, at, clip?.frames]); // eslint-disable-line
  function seek(t: number) {
    setTime(t); clearTimeout(scrubTimer.current);
    const token = ++scrubToken.current, path = sel;
    scrubTimer.current = setTimeout(() => call("frame", { path, t }).then((f) => { if (token === scrubToken.current) setScrub(frame(f)); }).catch(oops), 90);
  }
  const wipe = (e: React.PointerEvent) => { const r = view.current!.getBoundingClientRect(); setSplit(Math.min(1, Math.max(0, (e.clientX - r.left) / r.width))); };
  const names = hello ? [...(clip?.read?.ranked ?? []), "Clean natural"].filter((n, i, a) => a.indexOf(n) === i) : [];
  const best = new Set(clip?.read?.ranked.slice(0, 3));
  if (fatal) return <div className="fatal glass"><h1>Gurt Color can't start</h1><p>{fatal}</p></div>;

  return (
    <div className={"app" + (over ? " over" : "")} onDragOver={(e) => { e.preventDefault(); setOver(true); }} onDragLeave={(e) => { if (!e.relatedTarget) setOver(false); }} onDrop={drop}>
      <nav className="glass side">
        <h1><i />Gurt Color</h1>
        <div className="two"><button onClick={async () => add(await pick("clips"))}>Add clips</button><button onClick={async () => add(await pick("folder"))}>Add folder</button></div>
        <div className="clips" role="listbox" aria-label="Clips">{clips.map((c) => (
          <div key={c.path} role="option" aria-selected={c.path === sel} className={c.state}>
            <button title={c.path} onClick={() => setSel(c.path)}><b>{c.name}</b><small>{c.state === "loading" ? "Loading" : c.state === "failed" ? "Can't open" : c.grade?.look === "Custom" ? "Matched look" : c.grade?.look ?? (c.pending ? (c.pending.look === "Custom" ? "Matched look" : c.pending.look) : "Not graded yet")}</small></button>
            <button className="x" aria-label={`Remove ${c.name}`} onClick={() => { setClips((cs) => cs.filter((x) => x.path !== c.path)); if (c.path === sel) { const i = clips.indexOf(c); setSel((clips[i + 1] ?? clips[i - 1])?.path ?? ""); } }}>×</button>
          </div>))}</div>
        <div className="status">
          <button className={hello?.conversion ? "good" : "warn"} onClick={() => conversion()}>{hello?.conversion ? "Insta360 LUT: on" : "Add Insta360's I-Log LUT"}</button>
          <small>{hello?.conversion ? "Click to replace it." : "Using an estimate until you do. Colors may be a bit off."}</small>
          <small>{hello?.plugin ? "Resolve plugin: installed" : hello?.resolve ? "Resolve plugin: missing. Reinstall Gurt Color." : "Resolve not found. Everything else works."}</small>
          <Updates up={up} version={hello?.version} />
        </div>
      </nav>

      <main>
        <div className="stage">
          <canvas ref={view} style={{ visibility: shown && grade ? "visible" : "hidden", "--ratio": shown ? shown.w / shown.h : undefined } as React.CSSProperties} aria-label="Preview. Drag to compare before and after." title="Drag to compare. Hold B to see the original."
            onPointerDown={(e) => { e.currentTarget.setPointerCapture(e.pointerId); wipe(e); }} onPointerMove={(e) => { if (e.buttons) wipe(e); }} />
          {shown && grade && <Divider canvas={view} at={hold ? 1 : split} />}
          {!clip && hello && <div className="empty"><h2>Drop your footage here</h2><p>Clips, stills or a whole folder.</p><button className="go" onClick={async () => add(await pick("clips"))}>Add clips</button></div>}
          {clip?.state === "loading" && !shown && <div className="empty"><p>Reading {clip.name}</p></div>}
          {clip?.state === "failed" && <div className="empty"><h2>Can't open this one</h2><p>{clip.error}</p><button onClick={() => patch(sel, () => ({ state: "new" }))}>Try again</button></div>}
        </div>
        {clip?.info && clip.frames && clip.info.seconds > 0 && <div className="scrub"><span>{clock(time)}</span><input id="time" aria-label="Time" type="range" min={0} max={clip.info.seconds} step={0.05} value={time} onChange={(e) => seek(+e.target.value)} /><span>{clock(clip.info.seconds)}</span>
          <div className="dots">{clip.frames.map((f, i) => <button key={i} aria-label={`Frame at ${clock(f.t)}`} aria-pressed={!scrub && at === i} onClick={() => { setScrub(null); setAt(i); setTime(f.t); }} />)}</div></div>}
        <div className="looks">{grade && clip?.frames && names.map((n) => <Look key={n} name={n} text={hello!.looks.find((l) => l.name === n)!.text} on={grade.look === n} best={best.has(n)} lut={luts[n]} frame={clip.frames![at] ?? clip.frames![0]} painter={thumbs} onPick={() => edit("look", () => ({ look: n, custom: null }))} />)}</div>
      </main>

      <aside className="glass"><fieldset disabled={!grade || clip?.state !== "ready"}>
        <button className="go" onClick={scan} disabled={scanning}>{scanning ? "Scanning" : "Scan scene"}</button>
        <p className="read">{clip?.read?.text ?? "Add a clip to start."}</p>
        <div className="seg" role="group" aria-label="Footage type"><button aria-pressed={grade?.mode === "log"} onClick={() => setMode("log")}>I-Log</button><button aria-pressed={grade?.mode === "std"} onClick={() => setMode("std")}>Normal</button></div>
        <Slider id="match" label="Auto match" lo={0} hi={100} home={100} v={grade?.match ?? 100} set={(v) => edit("match", () => ({ match: v }))} />
        {hello && Object.entries(hello.tweaks).map(([k, [lo, hi, d]]) => <Slider key={k} id={k} label={LABEL[k]} lo={lo} hi={hi} home={d} v={grade?.tweaks[k] ?? d} set={(v) => edit(k, (g) => ({ tweaks: { ...g.tweaks, [k]: v } }))} />)}
        {banding !== "low" && grade && <p className={"band " + banding}>{banding === "high" ? "Skies may band. Ease off strength or contrast." : "Check smooth skies for banding."}</p>}
        <div className="two"><button onClick={undo} disabled={!clip?.undo.length}>Undo</button><button onClick={() => edit("reset", () => ({ match: 100, tweaks: Object.fromEntries(Object.entries(hello!.tweaks).map(([k, v]) => [k, v[2]])) }))}>Reset</button></div>
        {clips.length > 1 && <button onClick={useOnAll}>Use this look on all clips</button>}
        <button onClick={() => reference()}>Match a reference image</button>
        {naming === null ? <button onClick={() => setNaming("")}>Save as preset</button> : <form className="two" onSubmit={(e) => { e.preventDefault(); if (naming.trim()) preset(naming); }}><input id="preset-name" autoFocus placeholder="Preset name" maxLength={60} value={naming} onChange={(e) => setNaming(e.target.value)} onKeyDown={(e) => e.key === "Escape" && setNaming(null)} /><button disabled={!naming.trim()}>Save</button></form>}
        {Object.keys(presets).length > 0 && <div className="presets">{Object.entries(presets).map(([n, p]) => <span key={n}><button onClick={() => edit("preset", () => p)}>{n}</button><button className="x" aria-label={`Delete ${n}`} onClick={() => call("presets", { remove: n }).then((r) => setPresets(r.presets)).catch(oops)}>×</button></span>)}</div>}
        <hr />
        <button onClick={exportLut}>Save LUT</button>
        <button onClick={resolve}>Send to Resolve</button>
        <button className="go" onClick={() => setExporting(true)}>Export video</button>
      </fieldset></aside>
      {toast && <div className={"toast glass" + (toast.bad ? " bad" : "")} role="status">{toast.text}{toast.path && <button onClick={() => { reveal(toast.path!); setToast(null); }}>Show in folder</button>}</div>}
      {exporting && <ExportPanel jobs={clips.filter((c) => c.state !== "failed").map((c) => ({ path: c.path, name: c.name, grade: c.stale ? null : c.grade ?? null, pending: c.stale ? c.grade : c.pending }))} current={clip ? { path: clip.path, name: clip.name, grade: grade ?? null } : null} onClose={() => setExporting(false)} onDone={(n, last) => { setExporting(false); say(`Export finished. ${n} clip${n > 1 ? "s" : ""} saved.`, false, last); }} />}
    </div>
  );
}

function Updates({ up, version }: { up: { state: string; version?: string; percent?: number }; version?: string }) {
  if (up.state === "available") return <button className="go" onClick={() => update("download")}>Update to {up.version}</button>;
  if (up.state === "downloading") return <button disabled>Downloading {up.percent ?? 0}%</button>;
  if (up.state === "ready") return <button className="go" onClick={() => update("install")}>Restart to update</button>;
  const word = { checking: "checking", current: "up to date", failed: "couldn't check, try again" }[up.state] ?? "check for updates";
  return <button className="plain" disabled={up.state === "checking"} onClick={() => update("check")}>Version {version}: {word}</button>;
}
function Slider({ id, label, lo, hi, home, v, set }: { id: string; label: string; lo: number; hi: number; home: number; v: number; set: (v: number) => void }) {
  return <label className="slider" htmlFor={id}><span>{label}</span><output>{Math.round(v)}</output>
    <input id={id} type="range" min={lo} max={hi} step={1} value={v} onChange={(e) => set(+e.target.value)} onDoubleClick={() => set(home)} title="Double-click to reset" /></label>;
}
function Divider({ canvas, at }: { canvas: React.RefObject<HTMLCanvasElement | null>; at: number }) {
  const [box, setBox] = useState({ l: 0, t: 0, w: 0, h: 0 });
  useEffect(() => {
    const c = canvas.current!, f = () => setBox({ l: c.offsetLeft, t: c.offsetTop, w: c.offsetWidth, h: c.offsetHeight });
    const o = new ResizeObserver(f); o.observe(c); o.observe(c.parentElement!); f();
    return () => o.disconnect();
  }, [canvas]);
  return <div className="divider" style={{ left: box.l, top: box.t, width: box.w, height: box.h }}><i style={{ left: `${at * 100}%` }} />{at > 0.12 && <span>Before</span>}{at < 0.88 && <span className="r">After</span>}</div>;
}
function Look({ name, text, on, best, lut, frame, painter, onPick }: { name: string; text: string; on: boolean; best: boolean; lut?: Float32Array; frame: Frame; painter: React.RefObject<Painter | null>; onPick: () => void }) {
  const c = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    const p = painter.current; if (!lut || !p || !c.current) return;
    p.setFrame(frame, 224); p.setLut(lut, 17); p.draw();
    c.current.width = p.canvas.width; c.current.height = p.canvas.height;
    c.current.getContext("2d")!.drawImage(p.canvas, 0, 0);
  }, [lut, frame, painter]);
  return <button className="look" aria-pressed={on} title={text} onClick={onPick}><canvas ref={c} width={224} height={126} /><b>{name}</b>{best && <small>Suggested</small>}</button>;
}
