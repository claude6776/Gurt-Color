import { useCallback, useEffect, useState } from "react";
import { paths, reveal } from "./api";
import Review, { Toolbar } from "./Director";
import ExportPanel from "./ExportPanel";
import Grade from "./Grade";
import Looks from "./Looks";
import Media from "./Media";
import { add, approve, current, edit, get, matchReference, newProject, openProject, redo, saveProject, say, set, start, styleOf, undo, useConversion, useStore } from "./store";
import { IconButton, Sheet, typing, useSetting } from "./ui";
import Viewer from "./Viewer";

const KEYS = [["Space", "Play or pause"], ["Left / Right", "One frame. Hold Shift for one second"], ["Up / Down", "Previous or next clip"], ["B (hold)", "See the original"], ["C", "Before and after line"], ["F", "Full screen"], ["Scroll", "Zoom the picture. 0 fits it again"], ["A", "Approve this clip"], ["R", "Review the ride"], ["Ctrl Z / Ctrl Y", "Undo or redo"], ["Ctrl C / Ctrl V", "Copy a look, paste it on the selected clips"], ["Ctrl S / O / N", "Save, open or start a project"], ["Ctrl E", "Export"], ["Ctrl A", "Select every clip"]];
let begun = false;

export default function App() {
  const s = useStore((x) => x), [over, setOver] = useState(false), [exporting, setExporting] = useState(false), [keys, setKeys] = useState(false), [banding, setBanding] = useState("low");
  const [l, setL] = useSetting("left", 280), [r, setR] = useSetting("right", 288), [sideL, setSideL] = useSetting("showleft", true), [sideR, setSideR] = useSetting("showright", true);
  useEffect(() => { if (!begun) { begun = true; start(); } }, []);
  const onExport = useCallback(() => setExporting(true), []);
  useEffect(() => {
    const down = (e: KeyboardEvent) => {
      const k = e.key.toLowerCase(), st = get(), mod = e.ctrlKey || e.metaKey;
      if (typing(e) || document.querySelector(".veil")) return;
      if (mod) {
        const go = { z: e.shiftKey ? redo : undo, y: redo, s: () => saveProject(e.shiftKey), o: () => openProject(), n: () => newProject(), e: () => st.clips.length && setExporting(true), a: () => set({ picked: st.clips.map((c) => c.path) }),
          c: () => { const g = current(st)?.grade; if (g) { set({ clipboard: styleOf(g) }); say("Look copied. Select clips and press Ctrl V."); } },
          v: () => { const list = st.picked.length > 1 ? st.picked : [st.sel]; if (st.clipboard) { edit("Paste look", list, (c) => (c.grade ? { grade: { ...c.grade, ...st.clipboard! }, approved: false } : null)); say(`Pasted on ${list.length} clip${list.length > 1 ? "s" : ""}. Each keeps its own fixes.`); } } }[k];
        if (go) { e.preventDefault(); go(); } return;
      }
      if (k === "a" && st.sel) { const c = current(st)!; approve(st.picked.length > 1 ? st.picked : [st.sel], !c.approved); }
      if (k === "r" && st.clips.length) set({ view: st.view === "review" ? "grade" : "review" });
      if (k === "?") setKeys(true);
      if ((k === "arrowup" || k === "arrowdown") && !(e.target as HTMLElement).matches("input,select")) { const i = st.clips.findIndex((c) => c.path === st.sel), c = st.clips[i + (k === "arrowup" ? -1 : 1)]; if (c) { e.preventDefault(); set({ sel: c.path, picked: [] }); } }
    };
    addEventListener("keydown", down); return () => removeEventListener("keydown", down);
  }, []);
  function drop(e: React.DragEvent) {
    e.preventDefault(); setOver(false);
    const p = paths([...e.dataTransfer.files]);
    if (p.length === 1 && /i-?log.*\.cube$/i.test(p[0])) useConversion(p[0]);
    else if (p.length === 1 && /\.(jpe?g|png|webp)$/i.test(p[0]) && current(get())?.grade && get().view === "grade") matchReference(p[0]);
    else add(p);
  }
  const size = (from: number, put: (v: number) => void, dir: number) => (e: React.PointerEvent) => {
    const x = e.clientX, t = e.currentTarget as HTMLElement; t.setPointerCapture(e.pointerId);
    const move = (m: PointerEvent) => put(Math.min(420, Math.max(220, from + dir * (m.clientX - x)))), up = () => { t.removeEventListener("pointermove", move); t.removeEventListener("pointerup", up); };
    t.addEventListener("pointermove", move); t.addEventListener("pointerup", up);
  };
  if (s.fatal) return <div className="fatal glass"><h1>Gurt Color can't start</h1><p>{s.fatal}</p></div>;
  const review = s.view === "review";
  return <div className={"app" + (over ? " over" : "")} style={{ gridTemplateColumns: `${sideL ? l : 0}px minmax(0,1fr) ${sideR && !review ? r : 0}px` }} onDragOver={(e) => { e.preventDefault(); setOver(true); }} onDragLeave={(e) => { if (!e.relatedTarget) setOver(false); }} onDrop={drop}>
    {sideL ? <Media /> : <span />}
    <main>
      <div className="head"><IconButton n="side" label="Show or hide clips" on={sideL} onClick={() => setSideL(!sideL)} /><Toolbar s={s} onExport={onExport} /><button className="icon" aria-label="Keyboard shortcuts" title="Keyboard shortcuts (?)" onClick={() => setKeys(true)}>?</button>{!review && <IconButton n="side" label="Show or hide grading" on={sideR} onClick={() => setSideR(!sideR)} style={{ scale: "-1 1" }} />}</div>
      <div className="work" hidden={review}><Viewer onBanding={setBanding} />{s.clips.length > 0 && <Looks />}</div>
      {review && <Review onExport={onExport} />}
      {sideL && <span className="grip l" onPointerDown={size(l, setL, 1)} />}{sideR && !review && <span className="grip r" onPointerDown={size(r, setR, -1)} />}
    </main>
    {sideR && !review && <Grade banding={banding} onExport={onExport} />}
    {s.toast && <div className={"toast glass" + (s.toast.bad ? " bad" : "")} role="status">{s.toast.text}{s.toast.path && <button onClick={() => { reveal(s.toast!.path!); set({ toast: null }); }}>Show in folder</button>}</div>}
    {exporting && <ExportPanel onClose={() => setExporting(false)} />}
    {keys && <Sheet title="Keyboard shortcuts" onClose={() => setKeys(false)}><dl className="keys">{KEYS.map(([k, t]) => <div key={k}><dt>{k}</dt><dd>{t}</dd></div>)}</dl></Sheet>}
  </div>;
}
