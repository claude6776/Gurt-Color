import { memo, useEffect, useMemo, useRef, useState } from "react";
import { call, floats, frame, pick } from "./api";
import { effects } from "./spatial";
import { paintSmall } from "./gl";
import { approve, checkAll, Clip, current, direct, edit, lookName, set, spread, State, styleOf, useStore } from "./store";
import { Seg, useSetting } from "./ui";

const MODES: [string, string, string][] = [
  ["shared", "One look for the ride", "Picks the look that suits the whole ride, then evens out every clip."], ["auto", "Best look per scene", "Clips from the same light share a look. Desert, street and night can differ."],
  ["clip", "Match the clip I'm on", "Copies its look, then nudges the others toward it."], ["image", "Match a reference", "A screenshot or photo sets the look for the whole ride."], ["exact", "Copy this exact grade", "Same look and sliders on everything. Each clip keeps its own exposure and color fixes."],
];
const IDENTITY = new Float32Array([0, 0, 0, 1, 0, 0, 0, 1, 0, 1, 1, 0, 0, 0, 1, 1, 0, 1, 0, 1, 1, 1, 1, 1]);
const cache = new Map<string, Float32Array>();
const Card = memo(function Card({ c, look, on, open }: { c: Clip; look: string; on: boolean; open: (c: Clip) => void }) {
  const box = useRef<HTMLDivElement>(null), a = useRef<HTMLCanvasElement>(null), b = useRef<HTMLCanvasElement>(null), [seen, setSeen] = useState(false);
  const conversion = useStore((s) => s.conversion), key = c.grade && JSON.stringify([c.grade, c.cuts, conversion]);
  useEffect(() => { const o = new IntersectionObserver((e) => e.some((x) => x.isIntersecting) && setSeen(true), { rootMargin: "300px" }); o.observe(box.current!); return () => o.disconnect(); }, []);
  useEffect(() => {
    if (!seen || !key || !c.thumb) return; let live = true;
    const paint = (l: Float32Array) => { if (!live || !a.current || !b.current) return; const n = l === IDENTITY ? 2 : 17; paintSmall(a.current, c.thumb!, l, n, 1, 200); paintSmall(b.current, c.thumb!, l, n, 0, 200); };
    if (effects(c.grade!).length || c.cuts.length) { // more than color, so ask the export renderer for the real thing
      paint(IDENTITY); const t = setTimeout(() => call("still", { path: c.path, t: (c.info?.seconds ?? 0) / 2, grade: c.grade, cuts: c.cuts, curve: c.curve, width: 320 }).then((r) => { if (live && b.current) paintSmall(b.current, frame(r), IDENTITY, 2, 0, 200); }).catch(() => {}), 60);
      return () => { live = false; clearTimeout(t); };
    }
    const have = cache.get(key); if (have) return paint(have);
    const t = setTimeout(() => call("lut", { grade: c.grade, n: 17 }).then((r) => { const l = floats(r.lut); cache.set(key, l); if (cache.size > 300) cache.delete(cache.keys().next().value!); paint(l); }).catch(() => {}), 60);
    return () => { live = false; clearTimeout(t); };
  }, [seen, key, c.thumb]); // eslint-disable-line
  return <div ref={box} className={`card ${c.state}${c.approved ? " ok" : ""}`} data-on={on}>
    <button className="main" onClick={() => open(c)} title="Open this clip"><div className="pair"><canvas ref={a} width={16} height={9} /><canvas ref={b} width={16} height={9} /></div><b>{c.name}</b><small>{c.state === "failed" ? c.error : c.state === "missing" ? "File moved" : look || "Waiting"}</small></button>
    {c.note && c.state === "ready" && <p>{c.note}</p>}{c.flags?.map((f) => <p key={f.id} className="flagline">{f.text}</p>)}{c.qc?.map((f, i) => <p key={"q" + i} className="flagline">{c.cuts.length ? `Scene ${f.scene + 1}: ` : ""}{f.text}</p>)}
    {c.grade && <div className="two"><button aria-pressed={c.approved} onClick={() => approve([c.path], !c.approved)}>{c.approved ? "Approved" : "Approve"}</button><button onClick={() => open(c)}>Adjust</button></div>}
  </div>;
});
const word = (n: number) => (n >= 80 ? "Very even" : n >= 60 ? "Even" : n >= 40 ? "Some jumps" : "Uneven");

export function Toolbar({ s, onExport }: { s: State; onExport: () => void }) {
  const [how, setHow] = useSetting<string>("how", "shared"), clip = current(s), n = s.picked.length > 1 ? s.picked.length : s.clips.length, busy = !!s.scan || !!s.directing;
  const needs = (how === "clip" || how === "exact") && !clip?.grade;
  async function go() {
    if (how === "image") { const [image] = await pick("image"); if (image) direct("image", { image }); }
    else if (how === "clip") direct("clip", { ref_clip: clip!.path });
    else if (how === "exact") direct("exact", { look: clip!.grade! });
    else direct(how);
  }
  const p = s.scan ? s.scan.done / Math.max(1, s.scan.total) : s.directing ? s.directing.done / Math.max(1, s.directing.total) : 0;
  return <div className="toolbar glass">
    <Seg label="View" v={s.view} set={(view) => set({ view })} options={[["grade", "Grade"], ["review", "Review"]]} />
    <select id="how" aria-label="How to grade the ride" title={MODES.find((m) => m[0] === how)![2]} value={how} disabled={busy} onChange={(e) => setHow(e.target.value)}>{MODES.map(([k, t]) => <option key={k} value={k}>{t}</option>)}</select>
    {busy ? <div className="prog" role="status"><i style={{ width: `${p * 100}%` }} /><span>{s.scan ? `Reading clip ${Math.min(s.scan.done + 1, s.scan.total)} of ${s.scan.total}` : "Matching clips"}</span>{s.scan && <button onClick={() => call("stop_scan")}>Stop</button>}</div>
      : <button className="go" disabled={!n || needs} onClick={go}>{s.picked.length > 1 ? `Grade ${n} selected` : "Grade my ride"}</button>}
    <span className="gap" />{s.exporting && <button className="chip" onClick={onExport}>Exporting {s.rows.filter((r) => ["running", "waiting"].includes(r.state)).length} left</button>}
  </div>;
}
export default function Review({ onExport }: { onExport: () => void }) {
  const s = useStore((x) => x), b = s.batch, [only, setOnly] = useState("all"), ready = s.clips.filter((c) => c.grade), left = ready.filter((c) => !c.approved);
  const list = useMemo(() => s.clips.filter((c) => only === "all" || (only === "flag" ? !!c.flags?.length || c.qc?.length || c.state === "failed" : !c.approved)), [s.clips, only]);
  const [open] = useState(() => (c: Clip) => set({ sel: c.path, picked: [], view: "grade" }));
  const flagged = s.clips.filter((c) => c.flags?.length || c.qc?.length || c.state === "failed").length, clip = current(s);
  return <div className="review">
    <header>
      <div>{b ? <><h2>{b.how === "auto" ? "Each scene has its best look" : `${ready.length ? lookName((clip?.grade ? clip : ready[0]).grade, s) : "Graded"} for the ride`}</h2>
        <p className="dim" title="How close neighboring clips are in brightness, contrast and color once graded. Measured when the ride was last graded.">Match between clips: <b>{word(b.after)}, {Math.round(b.after)}</b> out of 100. Before evening out: {Math.round(b.before)}.</p></>
        : <><h2>Review the ride</h2><p className="dim">Press Grade my ride to read every clip and make them match. Nothing is exported until you say so.</p></>}</div>
      {b && b.how === "shared" && b.ranking.length > 1 && <div className="chips"><small>Or try</small>{b.ranking.slice(1, 4).map((r) => <button key={r.look} onClick={() => edit(`Look: ${r.look}`, ready.filter((c) => !c.approved).map((c) => c.path), (c) => ({ grade: { ...c.grade!, look: r.look, custom: null, lut: null } }))}>{r.look}</button>)}</div>}
    </header>
    <div className="rbar"><Seg label="Show" v={only} set={setOnly} options={[["all", `All ${s.clips.length}`], ["todo", `To approve ${left.length}`], ["flag", `Check these ${flagged}`]]} /><span className="gap" />
      {clip?.grade && <button title={`Copies the look and sliders from ${clip.name}`} onClick={() => spread(styleOf(clip.grade!), s.clips.filter((c) => c.path !== clip.path).map((c) => c.path))}>Use {clip.name}'s look on all</button>}
      <button disabled={!ready.length || s.checking} title="Looks at finished frames of every clip for blown highlights, odd color, stripes, lost tracking and clips that don't match" onClick={checkAll}>{s.checking ? "Checking" : "Check every clip"}</button>
      <button disabled={!left.length} onClick={() => approve(left.map((c) => c.path), true)}>Approve all</button><button className="go" disabled={!ready.length} onClick={onExport}>Export ride</button></div>
    <div className="cards">{list.map((c) => <Card key={c.path} c={c} look={lookName(c.grade, s)} on={c.path === s.sel} open={open} />)}{!list.length && <p className="dim">{only === "flag" ? "Nothing needs a second look." : "All approved."}</p>}</div>
  </div>;
}
