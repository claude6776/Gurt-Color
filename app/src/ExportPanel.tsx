import { useEffect, useRef, useState } from "react";
import { base, call, pick, reveal, size } from "./api";
import { current, get, lookName, allGrades, oops, say, set, settle, useStore } from "./store";
import { effects } from "./spatial";
import { Seg, Sheet, useSetting } from "./ui";

const WORD: Record<string, string> = { waiting: "Waiting", done: "Done", failed: "Failed", cancelled: "Stopped" };
const BITS = { h264: 0.475, h265: 0.292 } as Record<string, number>, TIMES = { small: 0.55, balanced: 1, best: 2 } as Record<string, number>; // same as the engine's bitrate rule
const left = (s: number) => (s > 90 ? `about ${Math.round(s / 60)} min left` : `about ${Math.max(5, Math.round(s / 5) * 5)} sec left`);

export default function ExportPanel({ onClose }: { onClose: () => void }) {
  const s = useStore((x) => x), clip = current(s), approved = s.clips.filter((c) => c.approved && c.grade).length;
  const [tab, setTab] = useState("new"), [kind, setKind] = useState("graded"), raw = kind === "raw";
  const [scope, setScope] = useState(s.picked.length > 1 ? "picked" : s.clips.length > 1 ? "all" : "one");
  const [fmt, setFmt] = useSetting<string>("fmt", "h265"), [height, setHeight] = useSetting<string>("height", "0"), [quality, setQuality] = useSetting<string>("q", "small"), [mbps, setMbps] = useSetting("mbps", 60), [depth, setDepth] = useSetting("depth", 8), [out, setOut] = useSetting<string>("out", "");
  const f = raw ? "h264" : fmt, all = scope === "all" ? s.clips : scope === "approved" ? s.clips.filter((c) => c.approved) : scope === "picked" ? s.clips.filter((c) => s.picked.includes(c.path)) : clip ? [clip] : [];
  const list = all.filter((c) => c.state !== "failed" && c.state !== "missing" && (raw ? !c.info?.image : c.grade)), waiting = all.filter((c) => !c.grade && (c.state === "new" || c.state === "loading")).length;
  const running = s.rows.find((r) => r.state === "running"), live = s.rows.filter((r) => r.state === "running" || r.state === "waiting");
  // The sheet closes itself when a batch started here ends well, so it's clear it worked and nothing gets exported twice.
  const was = useRef(s.exporting);
  useEffect(() => { if (was.current && !s.exporting && get().rows.length && !get().rows.some((r) => r.state === "failed" || r.state === "cancelled")) onClose(); was.current = s.exporting; }, [s.exporting]); // eslint-disable-line
  async function folder() { const [p] = await pick("folder"); if (p) setOut(p); }
  const [prep, setPrep] = useState(false), parts = (c: (typeof list)[0]) => c.segments.filter((p) => p.on), files = list.reduce((a, c) => a + Math.max(1, parts(c).length), 0), long = (c: (typeof list)[0]) => (parts(c).length ? parts(c).reduce((a, p) => a + p.b - p.a, 0) : c.info!.seconds);
  const extras = raw ? [] : [...new Set(list.flatMap((c) => [...(c.cuts.length ? ["scenes"] : []), ...allGrades(c).flatMap(effects).map((e) => e.replace(/^\d+ masks?$/, "masks"))]))];
  const start = async () => {
    try {
      if (!raw) { setPrep(true); await settle(list.map((c) => c.path)); }
      const list2 = list.map((c) => get().clips.find((x) => x.path === c.path)!).filter(Boolean);
      const r = await call("export", { out, fmt: f, height: raw ? 0 : +height, quality: f === "prores" ? "small" : quality, mbps, depth: f === "h265" ? depth : 8, jobs: list2.map((c) => (raw ? { path: c.path, how: "raw", segments: c.segments } : { path: c.path, grade: c.grade, label: lookName(c.grade, s), cuts: c.cuts, curve: c.curve, segments: c.segments })) });
      set((x) => ({ exporting: true, rows: [...x.rows.filter((q) => q.state === "running" || q.state === "waiting"), ...r.rows.filter((q: any) => !x.rows.some((y) => y.id === q.id)).map((q: any) => ({ ...q, name: q.part ? `${base(q.path)}, ${q.part}` : base(q.path), state: "waiting", progress: 0, elapsed: 0 }))] }));
      setTab("queue"); say(`${r.rows.length} clip${r.rows.length > 1 ? "s" : ""} added. You can keep grading.`);
    } catch (e) { oops(e); } finally { setPrep(false); }
  };
  const i = list.filter((c) => c.info && c.info.seconds), guess = f === "prores" || quality === "custom" ? (quality === "custom" && f !== "prores" ? i.reduce((a, c) => a + (long(c) * mbps) / 8, 0) : 0)
    : i.reduce((a, c) => { const n = c.info!, k = +height && !raw ? Math.min(1, +height / Math.min(n.width, n.height)) : 1; const fps = 30 * (Math.min(120, Math.max(24, n.fps || 30)) / 30) ** 0.6; return a + (long(c) * n.width * n.height * k * k * fps * BITS[f] * TIMES[quality]) / 8e6; }, 0);
  const over = !s.exporting && s.rows.length > 0;
  return <Sheet title="Export" onClose={onClose}>
    <Seg label="Export page" v={tab} set={setTab} options={[["new", "New"], ["queue", live.length ? `Queue ${live.length}` : "Queue"], ["past", "History"]]} />
    {tab === "new" && <>
      <Seg label="Export type" v={kind} set={setKind} options={[["graded", "Graded video"], ["raw", "For Resolve"]]} />
      {raw && <p>Makes H.264 copies that free Resolve can open. No grade is added, so grade them there with the Gurt Color effect. Sound is kept and your originals stay untouched.</p>}
      {s.clips.length > 1 && <Seg label="Clips" v={scope} set={setScope} options={[["all", `All ${s.clips.length}`], ...(approved ? [["approved", `Approved ${approved}`] as [string, string]] : []), ...(s.picked.length > 1 ? [["picked", `Selected ${s.picked.length}`] as [string, string]] : []), ["one", "This clip"]]} />}
      {!raw && <Seg label="Format" v={fmt} set={setFmt} options={[["h265", "H.265"], ["h264", "H.264"], ["prores", "ProRes"]]} />}
      {!raw && <Seg label="Size" v={height} set={setHeight} options={[["0", "Original size"], ["2160", "4K"], ["1440", "1440p"], ["1080", "1080p"]]} />}
      {f !== "prores" && <Seg label="Quality" v={quality} set={setQuality} options={[["small", "Smaller files"], ["balanced", "Balanced"], ["best", "Best quality"], ["custom", "Custom"]]} />}
      {f !== "prores" && quality === "custom" && <label className="field inline">Megabits per second<input id="mbps" type="number" min={2} max={400} value={mbps} onChange={(e) => setMbps(Math.min(400, Math.max(2, +e.target.value || 2)))} /></label>}
      {f === "h265" && <label className="check"><input id="ten" type="checkbox" checked={depth === 10} onChange={(e) => setDepth(e.target.checked ? 10 : 8)} />10-bit color. Smoother skies, but a few phones and sites can't play it.</label>}
      <small>{f === "prores" ? "Very large files, for more editing. 10-bit." : { small: "Best for posting. Looks the same on a phone.", balanced: "A bit more detail for big screens.", best: "For heavy grading or cropping in later.", custom: "Higher keeps more detail and makes bigger files." }[quality]}{guess > 0 ? ` Up to about ${size(guess * 1e6)}.` : ""} Existing files are never replaced.{f === "h265" ? " Free Resolve on Windows can't open H.265, so pick H.264 if you'll edit this there." : ""}</small>
      <button className="path" title={out} onClick={folder}>{out || "Choose a folder"}</button>
      {files > list.length || list.some((c) => parts(c).length) ? <p>Only the parts you marked, {files} file{files === 1 ? "" : "s"} in all.</p> : null}
      {!raw && list.length > 0 && <p className="dim">Included: {["color", ...extras].join(", ")}.</p>}
      {waiting > 0 && !raw && <p className="flagline">{waiting} clip{waiting > 1 ? "s are" : " is"} still being read and won't be included yet.</p>}
      <div className="acts"><button onClick={onClose}>Close</button><button className="go" disabled={!out || !list.length || prep} onClick={start}>{prep ? "Finding the horizon" : <>{s.exporting ? "Add to queue" : "Export"} {files} {files === list.length ? "clip" : "file"}{files === 1 ? "" : "s"}</>}</button></div></>}
    {tab === "queue" && <>
      <div className="rows">{!s.rows.length && <p className="dim">Nothing in the queue.</p>}{s.rows.map((r) => <div key={r.id} className={"xrow " + r.state}><span title={r.path}>{r.name}</span>
        <em>{r.state === "running" ? `${Math.round(r.progress * 100)}%${r.progress > 0.03 && r.elapsed > 3 ? `, ${left((r.elapsed / r.progress) * (1 - r.progress))}` : ""}` : r.rec ? `${size(r.rec.bytes)}, ${r.rec.encoder}` : WORD[r.state] ?? r.state}</em>
        {r.rec ? <button onClick={() => reveal(r.rec!.out)}>Show</button> : ["running", "waiting"].includes(r.state) ? <button onClick={() => call("cancel", { id: r.id })}>Stop</button> : <span />}
        {r.error && <small className="bad">{r.error}</small>}{(r.rec?.note || (r.effects?.length ?? 0) > 1) && <small>{[(r.effects?.length ?? 0) > 1 && `With ${r.effects!.join(", ")}.`, r.rec?.note].filter(Boolean).join(" ")}</small>}<i style={{ width: `${r.progress * 100}%` }} /></div>)}</div>
      <p role="status">{running ? `${live.length} left. You can close this and keep working.` : over ? [["done", "done"], ["failed", "failed"], ["cancelled", "stopped"]].map(([k, t]) => [s.rows.filter((r) => r.state === k).length, t] as const).filter(([n]) => n).map(([n, t]) => `${n} ${t}`).join(", ") + ". Finished clips are kept."  : ""}</p>
      <div className="acts">{s.exporting ? <button onClick={() => call("cancel")}>Stop all</button> : null}<button className={over ? "go" : ""} onClick={onClose}>Close</button></div></>}
    {tab === "past" && <div className="rows tall">{!s.history.length && <p className="dim">Finished exports show up here.</p>}{[...s.history].reverse().map((r, k) => <div key={k} className="xrow"><span title={r.out}>{base(r.out)}</span><em>{size(r.bytes)}</em><button onClick={() => reveal(r.out)}>Show</button><small>{r.when}. {r.look}{r.effects && r.effects.length > 1 ? `, with ${r.effects.slice(1).join(", ")}` : ""}. {r.encoder}{r.speed ? `, ${r.speed}x real time` : ""}.{r.note ? " " + r.note : ""}</small></div>)}</div>}
  </Sheet>;
}
