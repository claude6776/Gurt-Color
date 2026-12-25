import { useEffect, useRef, useState } from "react";
import { call, Grade, onEvent, pick, reveal } from "./api";

export type Job = { path: string; name: string; grade: Grade | null; pending?: Partial<Grade> };
type Row = { name: string; state: string; progress: number; error?: string; out?: string; look?: string; encoder?: string };
const listeners = new Set<(m: any) => void>();
onEvent((m) => listeners.forEach((f) => f(m)));
export const useEngineEvents = (f: (m: any) => void) => useEffect(() => { listeners.add(f); return () => void listeners.delete(f); });
const remember = (k: string, d: string) => { try { return localStorage.getItem(k) ?? d; } catch { return d; } };

export default function ExportPanel({ jobs, current, onClose, onDone }: { jobs: Job[]; current: Job | null; onClose: () => void; onDone: (count: number, last: string) => void }) {
  const [scope, setScope] = useState<"one" | "all">(jobs.length > 1 ? "all" : "one");
  const [kind, setKind] = useState("graded");
  const raw = kind === "raw";
  const [how, setHow] = useState("own");
  const [fmt, setFmt] = useState(() => remember("fmt", "h265"));
  const [height, setHeight] = useState(() => remember("height", "0"));
  const [size, setSize] = useState(() => remember("size", "small"));
  const [out, setOut] = useState(() => remember("out", ""));
  const [rows, setRows] = useState<Row[]>([]);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState("");
  const [ended, setEnded] = useState(false);
  const lastOut = useRef("");
  useEngineEvents((m) => {
    if (m.event === "export" && m.out) lastOut.current = m.out;
    if (m.event === "export") setRows((r) => r.map((x, i) => (i === m.index ? { ...x, state: m.state, progress: m.progress ?? x.progress, error: m.error, out: m.out, look: m.look, encoder: m.encoder } : x)));
    if (m.event === "export_end" && !m.cancelled && !m.failed && m.done) return onDone(m.done, lastOut.current); // closing makes it clear it worked and stops a second export
    if (m.event === "export_end") { setBusy(false); setEnded(true); setNote(m.cancelled ? "Stopped. Finished clips are kept." : `${m.done} done${m.failed ? `, ${m.failed} failed` : ""}.`); }
    if (m.event === "engine_down" && busy) { setBusy(false); setNote("The color engine stopped, so the export did too. Finished clips are kept."); }
  });
  const began = useRef(0);
  const [left, setLeft] = useState("");
  useEffect(() => { // time left, from the average speed so far
    const total = rows.reduce((a, r) => a + (["done", "failed"].includes(r.state) ? 1 : r.progress), 0);
    const s = (Date.now() - began.current) / 1000;
    const rest = total > 0 ? (s / total) * (rows.length - total) : 0;
    setLeft(busy && s > 4 && total > 0.03 ? (rest > 90 ? `About ${Math.round(rest / 60)} min left` : `About ${Math.max(5, Math.round(rest / 5) * 5)} sec left`) : busy ? "Working" : "");
  }, [rows, busy]);
  const list = scope === "all" ? jobs : current ? [current] : [];
  async function folder() { const [p] = await pick("folder"); if (p) { setOut(p); try { localStorage.setItem("out", p); } catch {} } }
  async function start() {
    setNote(""); setEnded(false);
    setRows(list.map((j) => ({ name: j.name, state: "waiting", progress: 0 })));
    setBusy(true); began.current = Date.now();
    try {
      try { localStorage.setItem("fmt", fmt); localStorage.setItem("height", height); localStorage.setItem("size", size); } catch {}
      await call("export", {
        out, fmt: raw ? "h264" : fmt, height: raw ? 0 : +height, small: size === "small",
        jobs: list.map((j) => {
          if (raw) return { path: j.path, how: "raw" };
          if (scope === "one") return { path: j.path, grade: current!.grade, how: "same" };
          if (how === "own") return { path: j.path, grade: j.grade ?? j.pending, how: j.grade ? "same" : j.pending ? "match" : "auto" };
          return { path: j.path, grade: current?.grade, how };
        }),
      });
    } catch (e: any) { setBusy(false); setRows([]); setNote(e.message); }
  }
  useEffect(() => { const k = (e: KeyboardEvent) => { if (e.key === "Escape" && !busy) onClose(); }; addEventListener("keydown", k); return () => removeEventListener("keydown", k); });
  const opts = (v: string, set: (s: string) => void, o: [string, string][], label: string) => (
    <div className="seg" role="group" aria-label={label}>{o.map(([k, t]) => <button key={k} aria-pressed={v === k} disabled={busy} onClick={() => set(k)}>{t}</button>)}</div>
  );
  return (
    <div className="veil"><div className="sheet glass" role="dialog" aria-label="Export">
      <h2>Export</h2>
      {opts(kind, setKind, [["graded", "Graded video"], ["raw", "For Resolve"]], "Export type")}
      {raw && <p>Makes H.264 copies that free Resolve can open. No grade is added, so grade them in Resolve with the Gurt Color effect. Sound is kept and your originals stay untouched.</p>}
      {jobs.length > 1 && opts(scope, (s) => setScope(s as any), [["all", `All ${jobs.length} clips`], ["one", "This clip"]], "Clips")}
      {!raw && scope === "all" && <label className="field">Grade
        <select id="how" value={how} disabled={busy} onChange={(e) => setHow(e.target.value)}>
          <option value="own">Each clip's own grade (auto for untouched clips)</option>
          <option value="match">This look, matched to each clip</option>
          <option value="auto">Best look per clip</option>
          <option value="same">This exact grade on everything</option>
        </select></label>}
      {!raw && opts(fmt, setFmt, [["h265", "H.265"], ["h264", "H.264"], ["prores", "ProRes"]], "Format")}
      {!raw && opts(height, setHeight, [["0", "Original size"], ["2160", "4K"], ["1440", "1440p"], ["1080", "1080p"]], "Size")}
      {(raw || fmt !== "prores") && opts(size, setSize, [["small", "Smaller files"], ["best", "Best quality"]], "File size")}
      {(raw || fmt !== "prores") && <small>{size === "small" ? "Best for posting. Looks the same on a phone." : "About twice the size. For heavy grading or cropping in."}</small>}
      <button className="path" onClick={folder} disabled={busy}>{out || "Choose a folder"}</button>
      {rows.length > 0 && <div className="rows">{rows.map((r, i) => (
        <div key={i} className={"xrow " + r.state}><span title={r.name}>{r.name}</span>
          <em>{r.state === "running" ? `${Math.round(r.progress * 100)}%` : r.state === "done" ? [r.look === "Custom" ? "Matched look" : r.look, r.encoder].filter(Boolean).join(", ") : r.state}</em>
          {r.out && <button onClick={() => reveal(r.out!)}>Show</button>}
          {r.error && <small>{r.error}</small>}<i style={{ width: `${r.progress * 100}%` }} /></div>))}</div>}
      <p role="status">{note || left}</p>
      <div className="acts">{busy ? <button onClick={() => call("cancel")}>Stop</button> : <button className={ended ? "go" : ""} onClick={onClose}>Close</button>}
        <button className={ended ? "" : "go"} disabled={busy || !out || !list.length} onClick={start}>{busy ? "Exporting" : `${ended ? "Export again: " : "Export "}${list.length} clip${list.length === 1 ? "" : "s"}`}</button></div>
    </div></div>
  );
}
