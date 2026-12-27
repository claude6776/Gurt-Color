import { ReactNode, useEffect, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";

const PATHS: Record<string, string> = {
  play: "M8 5v14l11-7z", pause: "M7.5 5h2v14h-2zM14.5 5h2v14h-2z", back: "M6 5h2v14H6zM19 5v14l-10-7z", next: "M16 5h2v14h-2zM5 5v14l10-7z", star: "M12 3l2.7 5.8 6.3.8-4.6 4.3 1.2 6.2L12 17l-5.6 3.1 1.2-6.2L3 9.6l6.3-.8z", check: "M4 12.5l5 5L20 6.5",
  warn: "M12 3L2 20h20zM12 10v4M12 17v.5", full: "M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5", split: "M12 3v18M4 6h5v12H4zM15 6h5v12h-5z", more: "M5 12h.01M12 12h.01M19 12h.01", sound: "M4 9v6h4l5 4V5L8 9zM17 9a4 4 0 010 6", mute: "M4 9v6h4l5 4V5L8 9zM16 9l5 6M21 9l-5 6", close: "M6 6l12 12M18 6L6 18", side: "M4 5h16v14H4zM9 5v14", clip: "M4 18c4 0 4-12 8-12s4 12 8 12",
  eye: "M2.5 12S6 5.5 12 5.5 21.5 12 21.5 12 18 18.5 12 18.5 2.5 12 2.5 12zM12 9.2a2.8 2.8 0 100 5.6 2.8 2.8 0 000-5.6", circle: "M12 5c5 0 8.5 3 8.5 7S17 19 12 19s-8.5-3-8.5-7S7 5 12 5z", square: "M4 6h16v12H4z", poly: "M5 8l8-4 7 7-5 8-9-2z", brush: "M20 4l-9 9M11 13c-3 0-4 2-4 4 0 1.500-1.500 2-3 2 2 2 8 2 9-2 .4-1.600-.5-4-2-4z",
  person: "M12 11a3.500 3.500 0 100-7 3.500 3.500 0 000 7zM5 20c0-4 3-6.500 7-6.500s7 2.500 7 6.500", sky: "M7 18h10a4 4 0 00.5-8A6 6 0 006 11.500 3.300 3.300 0 007 18z", road: "M8 4L4 20M16 4l4 16M12 5v3M12 11v3M12 17v3", click: "M9 3v3M3 9h3M5 5l2 2M10 10l10 4-4.500 1.500L14 20z",
};
export const Icon = ({ n, fill }: { n: string; fill?: boolean }) => <svg viewBox="0 0 24 24" width="18" height="18" fill={fill ? "currentColor" : "none"} stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden><path d={PATHS[n]} /></svg>;
export const IconButton = ({ n, label, on, fill, ...p }: { n: string; label: string; on?: boolean; fill?: boolean } & React.ButtonHTMLAttributes<HTMLButtonElement>) => <button className="icon" title={label} aria-label={label} aria-pressed={on} {...p}><Icon n={n} fill={fill} /></button>;

export function Slider({ id, label, lo, hi, home, v, set, tip, step = 1 }: { id: string; label: string; lo: number; hi: number; home: number; v: number; set: (v: number) => void; tip?: string; step?: number }) {
  const show = step < 1 ? v.toFixed(2) : Math.round(v), at = ((v - lo) / (hi - lo)) * 100, from = ((home - lo) / (hi - lo)) * 100;
  return <label className={"slider" + (Math.abs(v - home) < step / 2 ? "" : " moved")} htmlFor={id} title={`${tip ? tip + " " : ""}Double-click to reset.`} onDoubleClick={(e) => { e.preventDefault(); set(home); }}><span>{label}</span><output>{step >= 1 && lo < 0 && v > 0 ? "+" : ""}{show}</output>
    <input id={id} type="range" min={lo} max={hi} step={step} value={v} style={{ "--a": `${Math.min(at, from)}%`, "--b": `${Math.max(at, from)}%` } as React.CSSProperties} onChange={(e) => set(+e.target.value)} /></label>;
}
export function Seg<T extends string>({ label, v, set, options, disabled }: { label: string; v: T; set: (v: T) => void; options: [T, string][]; disabled?: boolean }) {
  return <div className="seg" role="group" aria-label={label}>{options.map(([k, t]) => <button key={k} aria-pressed={v === k} disabled={disabled} onClick={() => set(k)}>{t}</button>)}</div>;
}
export function Section({ id, title, children, extra, open = true }: { id: string; title: string; children: ReactNode; extra?: ReactNode; open?: boolean }) {
  const [on, setOn] = useState(() => { try { return (localStorage.getItem("sec-" + id) ?? (open ? "1" : "0")) === "1"; } catch { return open; } });
  return <section className="sec"><header><button aria-expanded={on} onClick={() => { setOn(!on); try { localStorage.setItem("sec-" + id, on ? "0" : "1"); } catch {} }}><i>{on ? "▾" : "▸"}</i>{title}</button>{extra}</header>{on && <div className="body">{children}</div>}</section>;
}
export function Menu({ label, children, name }: { label: ReactNode; children: ReactNode; name?: string }) {
  const [at, setAt] = useState<DOMRect | null>(null), box = useRef<HTMLDivElement>(null), drop = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => { // under the button, or above it when there is no room
    const d = drop.current; if (!at || !d) return;
    d.style.left = `${Math.max(8, Math.min(at.left, innerWidth - d.offsetWidth - 8))}px`;
    d.style.top = `${at.bottom + 6 + d.offsetHeight > innerHeight - 8 ? Math.max(8, at.top - 6 - d.offsetHeight) : at.bottom + 6}px`;
  }, [at]);
  useEffect(() => { if (!at) return; const f = (e: Event) => { const t = e.target as Node; if (e.type === "keydown" ? (e as KeyboardEvent).key === "Escape" : !box.current?.contains(t) && !drop.current?.contains(t)) setAt(null); }; addEventListener("pointerdown", f); addEventListener("keydown", f); return () => { removeEventListener("pointerdown", f); removeEventListener("keydown", f); }; }, [at]);
  return <div className="menu" ref={box}><button aria-haspopup="menu" aria-label={name} aria-expanded={!!at} onClick={(e) => { e.stopPropagation(); setAt(at ? null : e.currentTarget.getBoundingClientRect()); }}>{label}</button>{at && createPortal(<div ref={drop} className="drop" role="menu" onClick={() => setAt(null)}>{children}</div>, document.body)}</div>;
}
export function Sheet({ title, onClose, children, wide }: { title: string; onClose: () => void; children: ReactNode; wide?: boolean }) {
  useEffect(() => { const k = (e: KeyboardEvent) => e.key === "Escape" && onClose(); addEventListener("keydown", k); return () => removeEventListener("keydown", k); });
  return <div className="veil" onPointerDown={(e) => e.target === e.currentTarget && onClose()}><div className={"sheet" + (wide ? " wide" : "")} role="dialog" aria-label={title}><header><h2>{title}</h2><IconButton n="close" label="Close" onClick={onClose} /></header>{children}</div></div>;
}
export function NameForm({ start = "", label, onDone }: { start?: string; label: string; onDone: (name: string | null) => void }) {
  const [v, setV] = useState(start);
  return <form className="name" onSubmit={(e) => { e.preventDefault(); if (v.trim()) onDone(v.trim()); }}><input id="look-name" autoFocus maxLength={60} placeholder="Name" value={v} onChange={(e) => setV(e.target.value)} onKeyDown={(e) => e.key === "Escape" && (e.stopPropagation(), onDone(null))} /><button className="go" disabled={!v.trim()}>{label}</button></form>;
}
type Wide<T> = T extends boolean ? boolean : T extends number ? number : string;
export function useSetting<S extends string | number | boolean>(key: string, d: S): [Wide<S>, (v: Wide<S>) => void] {
  type T = Wide<S>;
  const [v, setV] = useState<T>(() => { try { const s = localStorage.getItem("set-" + key); return s === null ? (d as unknown as T) : JSON.parse(s); } catch { return d as unknown as T; } });
  useEffect(() => { const f = (e: Event) => setV((e as CustomEvent).detail); addEventListener("set-" + key, f); return () => removeEventListener("set-" + key, f); }, [key]); // the same setting can be on screen twice
  return [v, (x) => { setV(x); dispatchEvent(new CustomEvent("set-" + key, { detail: x })); try { localStorage.setItem("set-" + key, JSON.stringify(x)); } catch {} }];
}
export const typing = (e: Event) => (e.target as HTMLElement).matches?.("input:not([type=range]):not([type=checkbox]),select,textarea");
