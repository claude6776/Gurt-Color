import { useEffect, useState } from "react";
import { call } from "./api";
import { ADJ, isPlane, isRaster, Kind, live, Mask, newMask } from "./spatial";
import { addMask, current, maskOf, oops, patchMask, say, set, shown, spread, styleOf, targets, trackMask, tuneHere, useStore } from "./store";
import { Icon, Menu, NameForm, Section, Seg, Slider } from "./ui";

const LABEL: Record<string, [string, string]> = { exposure: ["Exposure", "Brighter or darker, only here."], contrast: ["Contrast", ""], highlights: ["Highlights", ""], shadows: ["Shadows", ""], whites: ["Whites", ""], blacks: ["Blacks", ""], warmth: ["Temperature", "Cooler to warmer."], tint: ["Tint", "Green to magenta."], saturation: ["Saturation", ""], detail: ["Midtone detail", "More or less texture, only here."] };
const MAIN = ["exposure", "contrast", "warmth", "saturation", "detail"], MORE = ["highlights", "shadows", "whites", "blacks", "tint"];
const ICON: Record<Kind, string> = { ellipse: "circle", rect: "square", polygon: "poly", brush: "brush", subject: "person", sky: "sky", road: "road" };
type Found = { name: string; kind: string; area: number; sure: number; box: number[]; center: number[]; bitmap: Mask["bitmap"] };

export default function Areas() {
  const s = useStore((x) => x), clip = current(s), g = shown(s), m = maskOf(s), [found, setFound] = useState<Found[] | null>(null), [busy, setBusy] = useState(""), [naming, setNaming] = useState(false), still = !clip?.info?.seconds;
  useEffect(() => { setFound(null); }, [s.sel, Math.round(s.time * 4)]); // eslint-disable-line
  const work = async (what: string, f: () => Promise<void>) => { setBusy(what); try { await f(); } catch (e) { oops(e); } setBusy(""); };
  const find = () => work("find", async () => { const r = await call("subjects", { path: s.sel, t: s.time, mode: g!.mode }); setFound(r.found); if (!r.found.length) say("No bikes, people or vehicles stand out in this frame. Try another moment, or click on what you want."); });
  const useIt = (f: Found) => { addMask(newMask("subject", { name: f.name, bitmap: f.bitmap, x: f.center[0], y: f.center[1], t: s.time, feather: 18, adj: { ...newMask("subject").adj, exposure: 12 } })); setFound(null); };
  // every click re-traces, so a second click can add a missed part and Alt+click can take one away
  useEffect(() => { if (s.tool !== "pick" || !s.clicks.some((c) => c.add)) return; let on = true; work("pick", async () => {
    const r = await call("outline", { path: s.sel, t: s.time, points: s.clicks, mode: g!.mode }); if (!on) return; const have = maskOf(s);
    if (have?.from === "click") patchMask(have.id, () => ({ bitmap: r.bitmap, x: r.center[0], y: r.center[1] }), "Trace"); else addMask(newMask("subject", { name: "Clicked area", bitmap: r.bitmap, x: r.center[0], y: r.center[1], t: s.time, feather: 12, from: "click", adj: { ...newMask("subject").adj, exposure: 12 } }), "Trace what I clicked");
  }); return () => { on = false; }; }, [s.clicks]); // eslint-disable-line
  const stopPick = () => { if (m?.from === "click") patchMask(m.id, () => ({ from: null })); set({ tool: null, clicks: [] }); };
  const plane = (kind: "sky" | "road") => addMask(newMask(kind, { name: kind === "sky" ? "Sky" : "Road", feather: 30, y: still ? 0.4 : 0.5, t: s.time, adj: { ...newMask(kind).adj, ...(kind === "sky" ? { exposure: -10 } : { detail: 25 }) } }));
  const drop = (id: string) => { tuneHere("Delete mask", (x) => ({ masks: x.masks!.filter((q) => q.id !== id), vignette: x.vignette?.follow === id ? { ...x.vignette, follow: null } : x.vignette })); set({ mask: "" }); };
  const twin = (q: Mask, flip = false) => addMask({ ...q, id: Math.random().toString(16).slice(2, 10), name: flip ? `Everything but ${q.name}` : `${q.name} copy`, invert: flip ? !q.invert : q.invert, from: null, adj: flip ? { ...newMask("ellipse").adj, exposure: -10 } : { ...q.adj } }, flip ? "Add background" : "Duplicate mask");
  const S = (a: string) => { const [label, tip] = LABEL[a]; return <Slider key={a} id={"m-" + a} label={label} tip={tip} lo={-50} hi={50} home={0} v={m!.adj[a]} set={(v) => patchMask(m!.id, (q) => ({ adj: { ...q.adj, [a]: v } }), `${m!.name}: ${label}`, `ma-${m!.id}-${a}`)} />; };
  const N = (id: string, label: string, k: "feather" | "opacity", tip: string) => <Slider id={id} label={label} tip={tip} lo={0} hi={100} home={k === "feather" ? 50 : 100} v={m![k]} set={(v) => patchMask(m!.id, () => ({ [k]: v }), label, `m${k}-${m!.id}`)} />;
  if (!clip || !g) return <p className="dim">Add a clip to start.</p>;
  const tr = m?.track ? s.tracks.get(m.track) : null, D = clip.info?.seconds ?? 0, job = s.job?.path === s.sel ? s.job : null, part = clip.segments.find((p) => s.time >= p.a && s.time <= p.b);
  return <>
    {targets(s) > 1 && <p className="multi">Masks belong to one clip. Only {clip.name} changes.</p>}
    {s.tool === "pick" ? <div className="hint"><p>{busy === "pick" ? "Tracing" : "Click on the thing you want. Click again to add a missed part, Alt+click to take one away."}</p><button className="go" onClick={stopPick}>Done</button></div>
      : s.tool === "polygon" ? <div className="hint"><p>Click around the edge. Click the first point to finish.</p><button onClick={() => set({ tool: null })}>Cancel</button></div>
        : s.tool === "brush" || s.tool === "erase" ? <div className="hint"><Seg label="Brush" v={s.tool} set={(tool) => set({ tool })} options={[["brush", "Paint"], ["erase", "Erase"]]} /><Slider id="brush-size" label="Brush size" lo={1} hi={50} home={8} v={s.brush * 100} set={(v) => set({ brush: v / 100 })} /><button className="go" onClick={() => set({ tool: null })}>Done</button></div>
          : <Section id="add" title="Add a mask">
            <button className="go" disabled={!!busy || !s.hello?.subjects} title={s.hello?.subjects ? "Looks for your bike, other riders, people and vehicles in this frame" : "The subject finder isn't installed"} onClick={find}>{busy === "find" ? "Looking" : "Find subjects"}</button>
            {found && found.length > 0 && <div className="found">{found.map((f, i) => <button key={i} onClick={() => useIt(f)}><Icon n="person" />{f.name}<small>{f.sure > 0.75 ? "clear" : f.sure > 0.55 ? "likely" : "rough"}</small></button>)}</div>}
            <div className="tools"><button onClick={() => set({ tool: "pick", clicks: [], mask: "" })} disabled={!s.hello?.subjects}><Icon n="click" />Click it</button><button onClick={() => plane("sky")}><Icon n="sky" />Sky</button><button onClick={() => plane("road")}><Icon n="road" />Road</button><button onClick={() => set({ tool: "ellipse" })}><Icon n="circle" />Ellipse</button><button onClick={() => set({ tool: "rect" })}><Icon n="square" />Rectangle</button><button onClick={() => set({ tool: "polygon" })}><Icon n="poly" />Outline</button><button onClick={() => set({ tool: "brush", mask: m && isRaster(m.kind) ? m.id : "" })}><Icon n="brush" />Paint</button></div>
          </Section>}
    <div className="masks" role="listbox" aria-label="Masks">{(g.masks ?? []).map((q) => { const t = q.track ? s.tracks.get(q.track) : null; return <div key={q.id} className="mrow" role="option" aria-selected={q.id === s.mask} data-off={!q.on}><button className="main" onClick={() => set({ mask: q.id === s.mask ? "" : q.id })}><Icon n={ICON[q.kind]} /><span><b>{q.name}</b><small>{!live({ ...g, masks: [q] }).length && q.on ? "No changes yet" : isPlane(q.kind) ? (q.track ? "Follows the horizon" : "Finding the horizon") : q.track ? (t?.lost.length ? `Tracked, lost ${t.lost.length}x` : "Tracked") : q.keys.length ? `${q.keys.length} keyframe${q.keys.length > 1 ? "s" : ""}` : still ? "" : "Stays put"}</small></span></button>
      <button className="icon" aria-pressed={q.on} aria-label={q.on ? `Turn off ${q.name}` : `Turn on ${q.name}`} onClick={() => patchMask(q.id, () => ({ on: !q.on }), q.on ? "Turn off mask" : "Turn on mask")}><Icon n="eye" /></button>
      <Menu name={`Options for ${q.name}`} label={<Icon n="more" />}><button onClick={() => { set({ mask: q.id }); setNaming(true); }}>Rename</button><button onClick={() => twin(q)}>Duplicate</button><button onClick={() => twin(q, true)}>Add the background as its own mask</button><button onClick={() => drop(q.id)}>Delete</button></Menu></div>; })}
      {!(g.masks ?? []).length && !s.tool && <p className="dim">A mask lets you change one part of the picture. Try Find subjects, then brighten your bike.</p>}</div>
    {m && naming && <NameForm start={m.name} label="Rename" onDone={(n) => { if (n) patchMask(m.id, () => ({ name: n }), "Rename mask"); setNaming(false); }} />}
    {m && !s.tool && <>
      <Section id="m-adj" title={m.name} extra={<label className="check"><input id="overlay" type="checkbox" checked={s.overlay} onChange={(e) => set({ overlay: e.target.checked })} />Show</label>}>{MAIN.map(S)}<details><summary>More</summary><div className="body">{MORE.map(S)}</div></details>
        <button className="plain" disabled={!ADJ.some((a) => m.adj[a])} onClick={() => patchMask(m.id, () => ({ adj: newMask("ellipse").adj }), "Reset mask")}>Reset these sliders</button></Section>
      <Section id="m-edge" title="Edges">{N("m-feather", "Softness", "feather", "How gradually the mask fades out.")}{N("m-opacity", "Strength", "opacity", "How much of this mask's change to use.")}
        <label className="check"><input id="m-invert" type="checkbox" checked={m.invert} onChange={(e) => patchMask(m.id, () => ({ invert: e.target.checked }), "Invert mask")} />Everything except this</label>
        {isRaster(m.kind) && <div className="two"><button onClick={() => set({ tool: "brush" })}>Paint more</button><button onClick={() => set({ tool: "erase" })}>Erase some</button></div>}
        {isPlane(m.kind) && <Slider id="m-thr" label={m.kind === "sky" ? "Sky brightness" : "Brightest road"} tip="Move this if the mask catches too much or too little." lo={-20} hi={20} home={0} v={(m.w - 0.25) * 100} set={(v) => patchMask(m.id, () => ({ w: 0.25 + v / 100 }), "Mask brightness", "mthr")} />}</Section>
      {!still && !isPlane(m.kind) && <Section id="m-track" title="Tracking" extra={tr && <output>{Math.round(tr.good * 100)}%</output>}>
        {job?.kind === "track" ? <div className="prog"><i style={{ width: `${job.progress * 100}%` }} /><span>Following {m.name}, {Math.round(job.progress * 100)}%</span><button onClick={() => call("stop_job", { kind: "track" })}>Stop</button></div> : <>
          <p className="dim">{tr ? tr.lost.length ? "Red on the timeline is where it was lost. Go there, drag the mask back, and a keyframe fixes it." : "It held on the whole way. Drag the mask at any moment to correct it there." : `Follows what's inside the mask, starting from ${Math.abs(s.time - m.t) < 0.05 ? "this frame" : "the frame you drew it on"}.`}</p>
          {part ? <button className="go" disabled={!!s.job} onClick={() => trackMask(part.a, part.b)}>Track through this part</button> : <button className="go" disabled={!!s.job} onClick={() => trackMask(0, D)}>{D > 120 ? "Track the whole clip" : "Track it"}</button>}
          {!part && D > 40 && <button disabled={!!s.job} onClick={() => trackMask(Math.max(0, m.t - 15), Math.min(D, m.t + 15))}>Track 15 seconds each way</button>}
          {(tr || m.keys.length > 0) && <button className="plain" onClick={() => patchMask(m.id, () => ({ track: null, keys: [] }), "Clear tracking")}>Clear tracking and keyframes</button>}
          <label className="check"><input id="m-lost" type="checkbox" checked={m.lost === "fade"} onChange={(e) => patchMask(m.id, () => ({ lost: e.target.checked ? "fade" : "hold" }), "When lost")} />Fade out where it's lost</label></>}</Section>}
      {isPlane(m.kind) && !still && <p className="dim">{job?.kind === "horizon" ? `Finding the horizon, ${Math.round(job.progress * 100)}%` : tr && tr.good < 0.6 ? "There's little sky in much of this clip, so the mask fades out there." : m.track ? "Follows the horizon as you turn and lean. Drag the line to adjust it." : ""}</p>}
      {s.clips.length > 1 && <button title="Copies the look, sliders and masks. Tracked masks start untracked in other clips." onClick={() => spread(styleOf(g), s.clips.filter((c) => c.path !== clip.path).map((c) => c.path), "Copy grade and masks")}>Use this grade and its masks on all clips</button>}
    </>}
  </>;
}
