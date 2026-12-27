import { memo, useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { clock, pick, update } from "./api";
import { add, approve, Clip, get, lookName, newProject, openProject, patch, relink, remove, saveProject, set, State, useStore } from "./store";
import { diagnostics } from "./Grade";
import Storage from "./Storage";
import { Icon, Menu, useSetting } from "./ui";
import type { Frame } from "./api";

export const Thumb = memo(function Thumb({ f }: { f?: Frame }) {
  const c = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    if (!f || !c.current) return;
    const d = new ImageData(f.w, f.h); for (let i = 0, j = 0; i < f.rgb.length; i += 3, j += 4) { d.data[j] = f.rgb[i]; d.data[j + 1] = f.rgb[i + 1]; d.data[j + 2] = f.rgb[i + 2]; d.data[j + 3] = 255; }
    c.current.width = f.w; c.current.height = f.h; c.current.getContext("2d")!.putImageData(d, 0, 0);
  }, [f]);
  return <canvas ref={c} className="thumb" width={16} height={9} />;
});
export const status = (c: Clip, s: State) => (c.state === "failed" ? "Can't open" : c.state === "missing" ? "File moved" : c.state === "loading" ? "Reading" : c.state === "new" && !c.grade ? "Waiting" : c.approved ? `Approved, ${lookName(c.grade, s)}` : c.touched ? lookName(c.grade, s) : c.grade && c.grade.look !== "Clean natural" ? `Auto, ${lookName(c.grade, s)}` : "Auto matched");

const Item = memo(function Item({ c, on, picked, text, onPick }: { c: Clip; on: boolean; picked: boolean; text: string; onPick: (c: Clip, e: React.MouseEvent) => void }) {
  const el = useRef<HTMLDivElement>(null);
  useEffect(() => { if (on) el.current?.scrollIntoView({ block: "nearest" }); }, [on]);
  const f = c.flags?.length ? c.flags.map((x) => x.text).join("\n") : "";
  return <div ref={el} role="option" aria-selected={on} className={`clip ${c.state}${picked ? " picked" : ""}`}>
    <button className="main" title={c.info ? `${c.name}\n${c.info.width}×${c.info.height}, ${c.info.fps ? c.info.fps + " fps, " : ""}${c.info.codec} ${c.info.pix}` : c.name} onClick={(e) => onPick(c, e)}>
      <Thumb f={c.thumb} /><span><b>{c.name.replace(/\.[^.]+$/, "")}</b><small>{text}</small><small>{c.info ? [c.info.seconds ? clock(c.info.seconds) : "Still", c.info.width >= 3800 ? "4K" : `${Math.min(c.info.width, c.info.height)}p`, c.grade?.mode === "std" ? "Normal" : "I-Log", ...(c.cuts.length ? [`${c.cuts.length + 1} scenes`] : []), ...(c.segments.length ? [`${c.segments.length} part${c.segments.length > 1 ? "s" : ""}`] : [])].join("  ·  ") : "\u00a0"}</small></span></button>
    {f && <span className="flag" title={f}><Icon n="warn" /></span>}{c.approved && <span className="flag ok" title="Approved"><Icon n="check" /></span>}
    <button className="icon fav" aria-pressed={c.favorite} aria-label={`Favorite ${c.name}`} onClick={() => patch(c.path, (x) => ({ favorite: !x.favorite }))}><Icon n="star" fill={c.favorite} /></button>
    <button className="icon x" aria-label={`Remove ${c.name}`} title="Remove from this project. The file stays where it is." onClick={() => remove([c.path])}><Icon n="close" /></button>
  </div>;
});

function Status() {
  const h = useStore((s) => s.hello), up = useStore((s) => s.up), [store, setStore] = useState(false);
  const word = { checking: "checking", current: "up to date", failed: "couldn't check, try again" }[up.state] ?? "check for updates";
  return <div className="status">
    {h && !h.plugin && <small>{h.resolve ? "Resolve effect: missing. Reinstall Gurt Color." : "Resolve not found. Everything else works."}</small>}
    {up.state === "available" ? <button className="go" onClick={() => update("download")}>Update to {up.version}</button> : up.state === "downloading" ? <button disabled>Downloading {up.percent ?? 0}%</button> : up.state === "ready" ? <button className="go" onClick={() => update("install")}>Restart to update</button>
      : <button className="plain" disabled={up.state === "checking"} onClick={() => update("check")}>Version {h?.version}: {word}</button>}
    <button className="plain" title="Version, graphics encoder and Windows details. No footage or file names." onClick={diagnostics}>Copy diagnostics</button>
    <button className="plain" title="Playback copies: how much space they use, and clearing them" onClick={() => setStore(true)}>Storage</button>{store && createPortal(<Storage onClose={() => setStore(false)} />, document.body)}
  </div>;
}
export default function Media() {
  const s = useStore((x) => x), { clips, sel, picked } = s;
  const [q, setQ] = useState(""), [show, setShow] = useSetting<string>("filter", "all");
  const anchor = useRef("");
  const list = useMemo(() => clips.filter((c) => (!q || c.name.toLowerCase().includes(q.toLowerCase())) && (show === "all" || (show === "todo" && !c.approved) || (show === "ok" && c.approved) || (show === "fav" && c.favorite) || (show === "flag" && !!c.flags?.length))), [clips, q, show]);
  const seen = useRef(list); seen.current = list;
  const choose = useRef((c: Clip, e: React.MouseEvent) => {
    const { picked, sel } = get();
    if (e.shiftKey && anchor.current) {
      const l = seen.current.map((x) => x.path), [a, b] = [l.indexOf(anchor.current), l.indexOf(c.path)].sort((x, y) => x - y);
      return set({ picked: l.slice(Math.max(0, a), b + 1), sel: c.path });
    }
    anchor.current = c.path;
    if (e.ctrlKey || e.metaKey) { const p = new Set(picked.length ? picked : [sel]); if (p.has(c.path) && p.size > 1) p.delete(c.path); else p.add(c.path); return set({ picked: [...p], sel: p.has(c.path) ? c.path : [...p][0] }); }
    set({ sel: c.path, picked: [] });
  }).current;
  const missing = clips.filter((c) => c.state === "missing").length;
  return <nav className="glass side" aria-label="Media">
    <div className="top"><h1><i />Gurt Color</h1>
      <Menu label="Project"><button onClick={() => newProject()}>New project<kbd>Ctrl N</kbd></button><button onClick={() => openProject()}>Open<kbd>Ctrl O</kbd></button><button onClick={() => saveProject()}>Save<kbd>Ctrl S</kbd></button><button onClick={() => saveProject(true)}>Save as</button>
        {s.recent.length > 0 && <><hr /><small>Recent</small>{s.recent.slice(0, 6).map((r) => <button key={r.path} title={r.path} onClick={() => openProject(r.path)}>{r.name}</button>)}</>}</Menu></div>
    <p className="pname" title={s.project.path ?? "Kept automatically. Save it to give it a name."}>{s.project.name}{s.project.dirty && s.project.path ? " (edited)" : ""}</p>
    <div className="two"><button onClick={async () => add(await pick("clips"))}>Add clips</button><button onClick={async () => add(await pick("folder"))}>Add folder</button></div>
    {clips.length > 0 && <><input id="search" type="search" placeholder={`Search ${clips.length} clip${clips.length > 1 ? "s" : ""}`} value={q} onChange={(e) => setQ(e.target.value)} />
      <select id="filter" aria-label="Show" value={show} onChange={(e) => setShow(e.target.value)}><option value="all">All clips</option><option value="todo">Not approved</option><option value="ok">Approved</option><option value="flag">With warnings</option><option value="fav">Favorites</option></select></>}
    {missing > 0 && <button className="warn" onClick={() => relink()}>{missing} clip{missing > 1 ? "s" : ""} moved. Find {missing > 1 ? "them" : "it"}</button>}
    <div className="clips" role="listbox" aria-label="Clips" aria-multiselectable>{list.map((c) => <Item key={c.path} c={c} on={c.path === sel} picked={picked.includes(c.path)} text={status(c, s)} onPick={choose} />)}{clips.length > 0 && !list.length && <p className="dim">Nothing matches.</p>}</div>
    {picked.length > 1 && <div className="bulk"><b>{picked.length} selected</b><div className="two"><button onClick={() => approve(picked, true)}>Approve</button><button onClick={() => remove(picked)}>Remove</button></div></div>}
    <Status />
  </nav>;
}
