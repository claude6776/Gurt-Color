import { useState } from "react";
import { call, copy, Grade as G, save } from "./api";
import { allLooks, approve, current, edges, edit, get, gradeSelected, lookName, matchClip, matchReference, oops, patch, plainTweaks, redo, saveVersion, say, sceneOf, set, shown, spread, State, styleOf, targets, tune, undo, useConversion, useLook, useStore, useVersion } from "./store";
import Areas from "./Areas";
import Scenes from "./Scenes";
import { effects, isPlane, live, plainDetail, plainVignette } from "./spatial";
import { Section, Seg, Slider } from "./ui";

const LIGHT = [["exposure", "Exposure", "Overall brightness."], ["contrast", "Contrast", "Difference between dark and bright."], ["highlights", "Highlights", "Bright areas like sky and pavement in sun."], ["shadows", "Shadows", "Dark areas like the ground under trees."], ["whites", "Whites", "The very brightest end."], ["blacks", "Blacks", "The very darkest end."]];
const COLOR = [["warmth", "Temperature", "Cooler to warmer."], ["tint", "Tint", "Green to magenta."], ["saturation", "Saturation", "Vivid paint and lights are protected from going too far."]];
const FIX: [string, string][] = [["exposure", "Exposure"], ["blacks", "Black level"], ["cast", "Color cast"]];

export default function Grade({ banding, onExport }: { banding: string; onExport: () => void }) {
  const s = useStore((x) => x), clip = current(s), g = shown(s), at = sceneOf(s), r = clip?.read, [busy, setBusy] = useState(false), n = targets(s);
  const T = (list: string[][]) => s.hello && list.map(([k, label, tip]) => { const [lo, hi, home] = s.hello!.tweaks[k]; return <Slider key={k} id={k} label={label} tip={tip} lo={lo} hi={hi} home={home} v={g?.tweaks[k] ?? home} set={(v) => tune(label, (x) => ({ tweaks: { ...x.tweaks, [k]: v } }), "t-" + k)} />; });
  const B = (id: string, label: string, get: (g: G) => number, put: (g: G, v: number) => G["balance"], lo: number, hi: number, home: number) => <Slider key={id} id={id} label={label} lo={lo} hi={hi} home={home} step={0.01} v={g ? get(g) : home} set={(v) => tune(label, (x) => ({ balance: put(x, v) }), "b-" + id)} />;
  async function mode(m: "log" | "std") {
    if (!g || g.mode === m) return; const path = clip!.path;
    try { const x = await call("scan", { path, mode: m }), spans = clip!.cuts.length ? (await call("span", { path, spans: edges(clip!), mode: m })).reads : null; patch(path, () => ({ read: x, flags: x.flags, note: x.note })); edit("Footage type", [path], (c) => ({ grade: { ...c.grade!, mode: m, balance: spans?.[0].balance ?? x.balance }, cuts: c.cuts.map((k, i) => ({ ...k, grade: { ...k.grade, mode: m, balance: spans?.[i + 1]?.balance ?? x.balance } })), approved: false })); } catch (e) { oops(e); }
  }
  const nudge = g ? Object.entries(g.trim).filter(([, v]) => v) : [];
  const look = g && s.hello?.looks.find((l) => l.name === g.look), vs = Object.entries(look?.variants ?? {}), now = g?.layers?.split("|")[1] ?? "";
  const D = (k: string, label: string, tip: string) => { const [lo, hi, home] = s.hello!.detail[k], d = g?.detail ?? plainDetail(); return <Slider key={k} id={"d-" + k} label={label} tip={tip} lo={lo} hi={hi} home={home} v={d[k as "detail"]} set={(v) => tune(label, (x) => ({ detail: { ...(x.detail ?? plainDetail()), on: true, [k]: v } }), "d-" + k)} />; };
  const V = (k: string, label: string, tip: string) => { const [lo, hi, home] = s.hello!.vignette[k], d = g?.vignette ?? plainVignette(); return <Slider key={k} id={"v-" + k} label={label} tip={tip} lo={lo} hi={hi} home={home} v={d[k as "amount"]} set={(v) => tune(`Vignette ${label.toLowerCase()}`, (x) => ({ vignette: { ...(x.vignette ?? plainVignette()), on: true, [k]: v } }), "v-" + k)} />; };
  const tab = <Seg label="What to grade" v={s.panel} set={(panel) => set({ panel, tool: null })} options={[["whole", "Whole picture"], ["areas", g && live(g).length ? `Areas ${live(g).length}` : "Areas"], ["scenes", clip?.cuts.length ? `Scenes ${clip.cuts.length + 1}` : "Scenes"]]} />;
  const inScene = clip && clip.cuts.length > 0 && s.panel !== "scenes" && <p className="multi">Changing scene {at + 1} of {clip.cuts.length + 1}.</p>;
  if (s.panel !== "whole") return <aside className="glass" aria-label="Grading">{tab}<fieldset disabled={!g || clip?.state !== "ready"}>{inScene}{s.panel === "areas" ? <Areas /> : <Scenes />}<Foot s={s} onExport={onExport} /></fieldset></aside>;
  return <aside className="glass" aria-label="Grading">{tab}<fieldset disabled={!g || clip?.state !== "ready"}>
    {inScene}
    {n > 1 && <p className="multi">Sliders change all {n} selected clips.</p>}
    <button className="go big" disabled={busy} onClick={async () => { setBusy(true); await gradeSelected(); setBusy(false); }}>{busy ? "Reading the scene" : "Grade this clip"}</button>
    <Section id="scene" title="Scene">
      <p>{r?.text ?? "Add a clip to start."}</p>{clip?.note && <p className="dim">{clip.note}</p>}
      {clip?.flags?.map((f) => <p key={f.id} className="flagline">{f.text}</p>)}
      {r && <p className="dim" title="How much neutral grey there was to judge color by">Color fix confidence: {r.sure > 0.7 ? "high" : r.sure > 0.3 ? "medium" : "low"}</p>}
    </Section>
    <Section id="fix" title="Auto match" extra={g && <output>{Math.round(g.match)}%</output>}>
      <Seg label="Footage type" v={g?.mode ?? "log"} set={mode} options={[["log", "I-Log"], ["std", "Normal color"]]} />
      {g?.mode !== "std" && <button className={s.conversion ? "plain" : "warn"} title="Free on Insta360's Ace Pro 2 download page" onClick={() => useConversion(s.foundLut ?? undefined)}>{s.conversion ? "Using Insta360's own LUT. Replace" : s.foundLut ? "Found Insta360's LUT in your files. Use it" : "Add Insta360's I-Log LUT for exact color"}</button>}
      <Slider id="match" label="Amount" lo={0} hi={100} home={100} v={g?.match ?? 100} set={(v) => tune("Auto match", () => ({ match: v }), "match")} />
      <div className="checks">{FIX.map(([k, label]) => <label key={k}><input id={"fix-" + k} type="checkbox" checked={g?.fix[k] ?? true} onChange={(e) => { const v = e.target.checked; tune(`${label} fix`, (x) => ({ fix: { ...x.fix, [k]: v } })); }} />{label}</label>)}</div>
      {nudge.length > 0 && <p className="dim">Nudged to fit the ride: {nudge.map(([k, v]) => `${k} ${v > 0 ? "+" : ""}${Math.round(v)}`).join(", ")}. <button className="link" onClick={() => tune("Clear nudge", () => ({ trim: { exposure: 0, warmth: 0, tint: 0 } }))}>Clear</button></p>}
    </Section>
    <Section id="look" title="Look" extra={g && <output>{lookName(g, s)}</output>}>{T([["strength", "Look strength", "How much of the look to apply."]])}
      {vs.length > 0 && <label className="field"><small>Version for the light</small><select id="variant" value={now} title={look!.variants[now]} onChange={(e) => useLook(allLooks(s).find((l) => l.id === look!.name)!, e.target.value)}>{!now && <option value="">Choose one</option>}{vs.map(([k]) => <option key={k} value={k}>{k}</option>)}</select></label>}
      {look?.layers && <p className="dim">On top of color: {effects(g!).join(", ") || "nothing, its layers are turned off"}. Change them in Areas, Detail and Edges.</p>}
      <button onClick={() => matchReference()} title="A screenshot, movie frame, photo or clip. The result is a close guess you can keep editing.">Match a reference</button>
      {s.clips.filter((c) => c.grade && c.path !== clip?.path).length > 0 && <select id="match-clip" aria-label="Match another clip" value="" onChange={(e) => { const c = s.clips.find((x) => x.path === e.target.value); if (c) matchClip(c); }}><option value="">Match another graded clip</option>{s.clips.filter((c) => c.grade && c.path !== clip?.path).map((c) => <option key={c.path} value={c.path}>{c.name}</option>)}</select>}
      <button title="Keeps this grade beside the clip, so you can try something else and compare." onClick={saveVersion}>Keep this version</button>{!!clip?.versions.length && <select id="versions" aria-label="Go back to a version" value="" onChange={(e) => useVersion(+e.target.value)}><option value="">Go back to a version</option>{clip.versions.map((v, i) => <option key={i} value={i}>{v.name}</option>)}</select>}
      {s.clips.length > 1 && <button title="Copies the look and sliders. Every clip keeps its own exposure and color fixes." onClick={() => spread(styleOf(g!), s.clips.filter((c) => c.path !== clip!.path).map((c) => c.path))}>Use this look on all clips</button>}</Section>
    <Section id="light" title="Light">{T(LIGHT)}{banding !== "low" && g && <p className={"flagline " + banding}>{banding === "high" ? "Smooth skies may show stripes. Ease off contrast or look strength." : "Check smooth skies for faint stripes."}</p>}</Section>
    <Section id="color" title="Color">{T(COLOR)}</Section>
    {s.hello && <Section id="detail" title="Detail" extra={<label className="check"><input id="detail-on" type="checkbox" checked={g?.detail?.on ?? true} onChange={(e) => { const on = e.target.checked; tune("Detail", (x) => ({ detail: { ...(x.detail ?? plainDetail()), on } })); }} />On</label>}>
      {D("detail", "Midtone detail", "Brings out shapes in gravel, bark and gear without making edges glow.")}{D("texture", "Texture", "Fine surface detail.")}{D("sharpen", "Sharpen", "The very finest edges.")}
      <details><summary>Protection</summary><div className="body">{D("highlights", "Protect highlights", "Keeps skies and shiny paint smooth.")}{D("shadows", "Protect shadows", "Keeps dark areas clean.")}{D("noise", "Protect noise", "Leaves grain alone.")}</div></details>
      <button className="plain" onClick={() => tune("Reset detail", () => ({ detail: plainDetail() }))}>Reset detail</button></Section>}
    {s.hello && <Section id="edges" title="Edges" extra={<label className="check"><input id="vig-on" type="checkbox" checked={g?.vignette?.on ?? true} onChange={(e) => { const on = e.target.checked; tune("Vignette", (x) => ({ vignette: { ...(x.vignette ?? plainVignette()), on } })); }} />On</label>}>
      {V("amount", "Vignette", "Darkens the edges, or brightens them below zero.")}{V("radius", "Size", "How far in it reaches.")}{V("feather", "Softness", "How gradual it is.")}
      <details><summary>More</summary><div className="body">{V("x", "Left to right", "Where the middle is.")}{V("y", "Up and down", "Where the middle is.")}{V("aspect", "Shape", "Taller or wider.")}{V("round", "Squareness", "")}{V("highlights", "Protect highlights", "Keeps bright skies bright.")}{V("shadows", "Protect shadows", "Keeps dark corners from going black.")}
        {(g?.masks ?? []).some((m) => !isPlane(m.kind)) && <label className="field"><small>Move with</small><select id="vig-follow" value={g?.vignette?.follow ?? ""} onChange={(e) => { const follow = e.target.value || null; tune("Vignette follows", (x) => ({ vignette: { ...(x.vignette ?? plainVignette()), follow } })); }}><option value="">Nothing, stays put</option>{g!.masks!.filter((m) => !isPlane(m.kind)).map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}</select></label>}</div></details>
      <button className="plain" onClick={() => tune("Reset vignette", () => ({ vignette: plainVignette() }))}>Reset vignette</button></Section>}
    <Section id="adv" title="Fine-tune auto match" open={false}>
      {B("b-lift", "Black level", (x) => x.balance.lift, (x, v) => ({ ...x.balance, lift: v }), -0.3, 0.3, r?.balance.lift ?? 0)}{B("b-gamma", "Middle tones", (x) => x.balance.gamma, (x, v) => ({ ...x.balance, gamma: v }), -0.5, 1, r?.balance.gamma ?? 0)}
      {["Red", "Green", "Blue"].map((c, i) => B("b-" + c, c, (x) => x.balance.gain[i], (x, v) => ({ ...x.balance, gain: x.balance.gain.map((y, j) => (j === i ? v : y)) }), 0.5, 2, r?.balance.gain[i] ?? 1))}
    </Section>
    <Foot s={s} onExport={onExport} />
  </fieldset></aside>;
}
function Foot({ s, onExport }: { s: State; onExport: () => void }) {
  const clip = current(s), g = shown(s), extra = g ? effects(g) : [];
  return <><div className="four"><button title="Ctrl+Z" disabled={!s.undo.length} onClick={undo}>Undo</button><button title="Ctrl+Y" disabled={!s.redo.length} onClick={redo}>Redo</button><button title="Every slider back to normal. Keeps the look, masks and auto match." onClick={() => tune("Reset sliders", () => ({ tweaks: plainTweaks() }))}>Reset</button><button aria-pressed={clip?.approved} title="Approved clips are left alone when you regrade the ride (A)" onClick={() => approve(get().picked.length > 1 ? get().picked : [clip!.path], !clip!.approved)}>{clip?.approved ? "Approved" : "Approve"}</button></div>
    <hr />
    <button title={extra.length ? `A LUT can only hold color for the whole picture. It will leave out ${extra.join(", ")}.` : "A color file other editors can use"} onClick={async () => { const p = await save(`${clip!.name.replace(/\.[^.]+$/, "")} ${lookName(g)}.cube`, "cube"); if (p) call("export_lut", { grade: g, out: p, title: lookName(g) }).then((r) => say(r.left_out.length ? `LUT saved, color only. A LUT can't hold ${r.left_out.join(", ")}.` : "LUT saved. It includes the I-Log conversion.", false, p)).catch(oops); }}>Save LUT{extra.length ? ", color only" : ""}</button>
    <button onClick={() => call("send_resolve", { grade: g, path: clip!.path, scenes: clip!.cuts.length }).then((r) => say(r?.left_out?.length ? `Sent, except ${r.left_out.join(", ")}. Press Load from Gurt Color on the effect.` : "Sent. In Resolve, press Load from Gurt Color on the effect.")).catch(oops)}>Send to Resolve</button>
    <button className="go" onClick={onExport}>Export</button></>;
}
export async function diagnostics() { try { const r = await call("diagnostics"); copy(r.text); say("Copied. Paste it when you report a problem."); } catch (e) { oops(e); } }
