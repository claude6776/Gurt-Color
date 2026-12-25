import { useState } from "react";
import { call, copy, Grade as G, save } from "./api";
import { approve, current, edit, get, gradeSelected, lookName, matchReference, oops, patch, plainTweaks, redo, say, spread, styleOf, targets, tune, undo, useConversion, useStore } from "./store";
import { Section, Seg, Slider } from "./ui";

const LIGHT = [["exposure", "Exposure", "Overall brightness."], ["contrast", "Contrast", "Difference between dark and bright."], ["highlights", "Highlights", "Bright areas like sky and pavement in sun."], ["shadows", "Shadows", "Dark areas like the ground under trees."], ["whites", "Whites", "The very brightest end."], ["blacks", "Blacks", "The very darkest end."]];
const COLOR = [["warmth", "Temperature", "Cooler to warmer."], ["tint", "Tint", "Green to magenta."], ["saturation", "Saturation", "Vivid paint and lights are protected from going too far."]];
const FIX: [string, string][] = [["exposure", "Exposure"], ["blacks", "Black level"], ["cast", "Color cast"]];

export default function Grade({ banding, onExport }: { banding: string; onExport: () => void }) {
  const s = useStore((x) => x), clip = current(s), g = clip?.grade ?? null, r = clip?.read, [busy, setBusy] = useState(false), n = targets(s);
  const T = (list: string[][]) => s.hello && list.map(([k, label, tip]) => { const [lo, hi, home] = s.hello!.tweaks[k]; return <Slider key={k} id={k} label={label} tip={tip} lo={lo} hi={hi} home={home} v={g?.tweaks[k] ?? home} set={(v) => tune(label, (x) => ({ tweaks: { ...x.tweaks, [k]: v } }), "t-" + k)} />; });
  const B = (id: string, label: string, get: (g: G) => number, put: (g: G, v: number) => G["balance"], lo: number, hi: number, home: number) => <Slider key={id} id={id} label={label} lo={lo} hi={hi} home={home} step={0.01} v={g ? get(g) : home} set={(v) => tune(label, (x) => ({ balance: put(x, v) }), "b-" + id)} />;
  async function mode(m: "log" | "std") {
    if (!g || g.mode === m) return; const path = clip!.path;
    try { const x = await call("scan", { path, mode: m }); patch(path, () => ({ read: x, flags: x.flags, note: x.note })); edit("Footage type", [path], (c) => ({ grade: { ...c.grade!, mode: m, balance: x.balance }, approved: false })); } catch (e) { oops(e); }
  }
  const nudge = g ? Object.entries(g.trim).filter(([, v]) => v) : [];
  return <aside className="glass" aria-label="Grading"><fieldset disabled={!g || clip?.state !== "ready"}>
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
    <Section id="look" title="Look" extra={g && <output>{lookName(g, s)}</output>}>{T([["strength", "Look strength", "How much of the look to apply."]])}<button onClick={() => matchReference()} title="A screenshot, movie frame, photo or clip. The result is a close guess you can keep editing.">Match a reference</button>
      {s.clips.length > 1 && <button title="Copies the look and sliders. Every clip keeps its own exposure and color fixes." onClick={() => spread(styleOf(g!), s.clips.filter((c) => c.path !== clip!.path).map((c) => c.path))}>Use this look on all clips</button>}</Section>
    <Section id="light" title="Light">{T(LIGHT)}{banding !== "low" && g && <p className={"flagline " + banding}>{banding === "high" ? "Smooth skies may show stripes. Ease off contrast or look strength." : "Check smooth skies for faint stripes."}</p>}</Section>
    <Section id="color" title="Color">{T(COLOR)}</Section>
    <Section id="adv" title="Fine-tune auto match" open={false}>
      {B("b-lift", "Black level", (x) => x.balance.lift, (x, v) => ({ ...x.balance, lift: v }), -0.3, 0.3, r?.balance.lift ?? 0)}{B("b-gamma", "Middle tones", (x) => x.balance.gamma, (x, v) => ({ ...x.balance, gamma: v }), -0.5, 1, r?.balance.gamma ?? 0)}
      {["Red", "Green", "Blue"].map((c, i) => B("b-" + c, c, (x) => x.balance.gain[i], (x, v) => ({ ...x.balance, gain: x.balance.gain.map((y, j) => (j === i ? v : y)) }), 0.5, 2, r?.balance.gain[i] ?? 1))}
    </Section>
    <div className="four"><button title="Ctrl+Z" disabled={!s.undo.length} onClick={undo}>Undo</button><button title="Ctrl+Y" disabled={!s.redo.length} onClick={redo}>Redo</button><button title="Every slider back to normal. Keeps the look and auto match." onClick={() => tune("Reset sliders", () => ({ tweaks: plainTweaks() }))}>Reset</button><button aria-pressed={clip?.approved} title="Approved clips are left alone when you regrade the ride (A)" onClick={() => approve(get().picked.length > 1 ? get().picked : [clip!.path], !clip!.approved)}>{clip?.approved ? "Approved" : "Approve"}</button></div>
    <hr />
    <button onClick={async () => { const p = await save(`${clip!.name.replace(/\.[^.]+$/, "")} ${lookName(g)}.cube`, "cube"); if (p) call("export_lut", { grade: g, out: p, title: lookName(g) }).then(() => say("LUT saved. It includes the I-Log conversion.", false, p)).catch(oops); }}>Save LUT</button>
    <button onClick={() => call("send_resolve", { grade: g }).then(() => say("Sent. In Resolve, press Load from Gurt Color on the effect.")).catch(oops)}>Send to Resolve</button>
    <button className="go" onClick={onExport}>Export</button>
  </fieldset></aside>;
}
export async function diagnostics() { try { const r = await call("diagnostics"); copy(r.text); say("Copied. Paste it when you report a problem."); } catch (e) { oops(e); } }
