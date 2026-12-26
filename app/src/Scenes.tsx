import { useState } from "react";
import { clock } from "./api";
import { current, edges, findScenes, goTo, joinCut, lookName, markPart, moveCut, patchPart, sceneOf, set, shareLook, splitAt, tuneAll, useStore } from "./store";
import { call } from "./api";
import { Icon, IconButton, Section, Slider, useSetting } from "./ui";

export default function Scenes() {
  const s = useStore((x) => x), c = current(s), [sens, setSens] = useSetting("scene-sens", 50), [editing, setEditing] = useState("");
  if (!c?.grade || !c.info) return <p className="dim">Add a clip to start.</p>; if (!c.info.seconds) return <p className="dim">A still has no scenes.</p>;
  const i = sceneOf(s), fps = c.info.fps || 30, job = s.job?.path === c.path && s.job.kind === "scenes" ? s.job : null, g = i ? c.cuts[i - 1].grade : c.grade, total = c.segments.filter((p) => p.on).reduce((a, p) => a + p.b - p.a, 0), curve = c.curve ? s.tracks.get(c.curve) : null, swing = curve?.e ? Math.max(...curve.e) - Math.min(...curve.e) : 0;
  return <>
    <Section id="sc-find" title="Scenes">
      <p className="dim">When the light or place changes, each scene can have its own exposure and color fixes.</p>
      {job ? <div className="prog"><i style={{ width: `${job.progress * 100}%` }} /><span>Looking for changes, {Math.round(job.progress * 100)}%</span><button onClick={() => call("stop_job", { kind: "scenes" })}>Stop</button></div> : <button className="go" disabled={!!s.job} onClick={() => findScenes(sens)}>Find scene changes</button>}
      <Slider id="sens" label="Sensitivity" tip="Higher finds smaller changes." lo={0} hi={100} home={50} v={sens} set={setSens} />
      {!!c.found?.length && <><div className="rows">{c.found.map((f, k) => <div key={k} className="xrow"><button className="link" onClick={() => goTo(f.t)}>{clock(f.t)}</button><em>{f.why}</em><button onClick={() => splitAt([f])}>Split</button></div>)}</div><button className="go" onClick={() => splitAt(c.found!)}>Split at all {c.found.length}</button></>}
      <button onClick={() => splitAt([{ t: Math.round(s.time * fps) / fps, blend: 0, why: "Split by hand" }])}>Split here, at {clock(s.time, fps)}</button>
    </Section>
    {c.cuts.length > 0 && <Section id="sc-list" title="In this clip"><div className="masks">{edges(c).map(([a, b], k) => <div key={k} className="mrow" aria-selected={k === i}><button className="main" onClick={() => goTo(a + Math.min(0.5, (b - a) / 2) + (k ? c.cuts[k - 1].blend / 2 : 0))}><span className="num">{k + 1}</span><span><b>{lookName(k ? c.cuts[k - 1].grade : c.grade, s)}</b><small>{clock(a)} to {clock(b)}{k && c.cuts[k - 1].why ? `. ${c.cuts[k - 1].why}` : ""}</small></span></button>{k > 0 && <IconButton n="close" label={`Join scene ${k + 1} to the one before`} onClick={() => joinCut(k - 1)} />}</div>)}</div>
      {i > 0 && <Slider id="blend" label="Blend into this scene, seconds" tip="0 switches at once, which is right for a cut." lo={0} hi={6} home={c.cuts[i - 1].blend > 0 ? 1.6 : 0} step={0.1} v={c.cuts[i - 1].blend} set={(v) => moveCut(i - 1, { blend: v }, "blend")} />}
      <button onClick={shareLook} title="Copies this scene's look, sliders and masks to every scene. Exposure and color fixes stay their own.">Use this scene's look on all scenes</button></Section>}
    <Section id="sc-even" title="Slow light changes" extra={<output>{Math.round(g.adapt ?? 0)}%</output>}>
      <Slider id="adapt" label="Even out" tip="Gently steadies exposure when clouds or shade come and go. Quick changes are left alone." lo={0} hi={100} home={0} v={g.adapt ?? 0} set={(v) => { if (v && !c.curve && !s.job) findScenes(sens); tuneAll("Even out light", () => ({ adapt: v }), "adapt"); }} />
      <p className="dim">{!c.curve ? "The first use reads the whole clip once." : swing < 3 ? "The light barely drifts in this clip, so this won't do much." : "Real changes stay visible. This only takes the edge off."}</p>
    </Section>
    <Section id="sc-parts" title="Keep only parts" extra={c.segments.length > 0 && <output>{clock(total)}</output>}>
      <p className="dim">Mark the good bits. Export saves each part as its own file, from your original.</p>
      <div className="two"><button onClick={() => markPart("in")} title="I">Start here</button><button className={s.mark !== null ? "go" : ""} onClick={() => markPart("out")} title="O">End here</button></div>
      {s.mark !== null && <p className="flagline">Starts at {clock(s.mark, fps)}. <button className="link" onClick={() => set({ mark: null })}>Cancel</button></p>}
      <div className="masks">{c.segments.map((p, k) => <div key={p.id} className="mrow" data-off={!p.on} aria-selected={s.time >= p.a && s.time <= p.b}><button className="icon" aria-label={`Play part ${k + 1}`} title="Play this part" onClick={() => goTo(p.a, p.b)}><Icon n="play" fill /></button>
        {editing === p.id ? <input id="part-name" autoFocus maxLength={60} defaultValue={p.name} onBlur={(e) => { patchPart(p.id, { name: e.target.value.trim() }); setEditing(""); }} onKeyDown={(e) => e.key === "Enter" && (e.target as HTMLElement).blur()} /> : <button className="main" title="Double-click to name it" onClick={() => goTo(p.a)} onDoubleClick={() => setEditing(p.id)}><span><b>{p.name || `Part ${k + 1}`}</b><small>{clock(p.a, fps)} to {clock(p.b, fps)}, {(p.b - p.a).toFixed(1)} s</small></span></button>}
        <input type="checkbox" aria-label={`Export part ${k + 1}`} title="Include in exports" checked={p.on} onChange={(e) => patchPart(p.id, { on: e.target.checked })} /><IconButton n="close" label={`Remove part ${k + 1}`} onClick={() => patchPart(p.id, null)} /></div>)}</div>
    </Section>
  </>;
}
