import { useSyncExternalStore } from "react";
import { ask, base, call, ExportRecord, Flag, floats, Frame, frame, Grade, Hello, Info, Library, LookInfo, onEvent, pick, Read, save, Style } from "./api";

export type Clip = {
  path: string; name: string; state: "new" | "loading" | "ready" | "failed" | "missing"; error?: string; info?: Info; thumb?: Frame; mode?: "log" | "std"; read?: Read;
  grade: Grade | null; approved: boolean; favorite: boolean; size: number; touched: boolean; stale?: boolean; note?: string; flags?: Flag[];
};
type Snap = { grade: Grade | null; approved: boolean; touched: boolean };
type Step = { label: string; key: string; time: number; changes: { path: string; before: Snap; after: Snap }[] };
export type Row = { id: number; path: string; name: string; look: string; state: string; progress: number; elapsed: number; error?: string; rec?: ExportRecord };
export type Batch = { how: string; before: number; after: number; ranking: { look: string; score: number; suits: number }[]; groups: Record<string, number>; count: number; image?: string };
export type State = {
  hello: Hello | null; fatal: string; clips: Clip[]; sel: string; picked: string[]; view: "grade" | "review"; project: { path: string | null; name: string; dirty: boolean }; recent: { path: string; name: string }[];
  library: Library; conversion: boolean; foundLut: string | null; undo: Step[]; redo: Step[]; toast: { text: string; bad: boolean; path?: string } | null; recovered: boolean;
  scan: { done: number; total: number } | null; directing: { done: number; total: number } | null; batch: Batch | null; reference: string | null; rows: Row[]; exporting: boolean; history: ExportRecord[];
  up: { state: string; version?: string; percent?: number }; clipboard: Style | null;
};
let state: State = {
  hello: null, fatal: "", clips: [], sel: "", picked: [], view: "grade", project: { path: null, name: "Untitled", dirty: false }, recent: [], library: { items: [], favorites: [] }, conversion: false, foundLut: null, undo: [], redo: [], toast: null,
  recovered: false, scan: null, directing: null, batch: null, reference: null, rows: [], exporting: false, history: [], up: { state: "idle" }, clipboard: null,
};
const subs = new Set<() => void>();
export const get = () => state;
export function set(p: Partial<State> | ((s: State) => Partial<State>)) { state = { ...state, ...(typeof p === "function" ? p(state) : p) }; subs.forEach((f) => f()); }
export const useStore = <T,>(f: (s: State) => T): T => useSyncExternalStore((cb) => { subs.add(cb); return () => subs.delete(cb); }, () => f(state));
export const current = (s: State) => s.clips.find((c) => c.path === s.sel);

let toastTimer: ReturnType<typeof setTimeout>;
export function say(text: string, bad = false, path?: string) { clearTimeout(toastTimer); set({ toast: { text, bad, path } }); toastTimer = setTimeout(() => set({ toast: null }), path ? 12000 : bad ? 7000 : 3600); }
export const oops = (e: any) => say(e?.message ?? String(e), true);
const attempt = async (f: () => Promise<void>) => { try { await f(); } catch (e) { oops(e); } };

/* ---- looks ---- */
export const plainTweaks = () => Object.fromEntries(Object.entries(get().hello!.tweaks).map(([k, v]) => [k, v[2]]));
export function allLooks(s: State): LookInfo[] {
  if (!s.hello) return [];
  const t = Object.fromEntries(Object.entries(s.hello.tweaks).map(([k, v]) => [k, v[2]]));
  return [...s.library.items.map((i) => ({ id: i.id, name: i.name, text: i.look === "LUT" ? "Imported LUT" : "Your look", cat: "Mine", mine: true, style: { look: i.look, custom: i.custom, lut: i.lut, tweaks: i.tweaks } })),
    ...s.hello.looks.map((l) => ({ id: l.name, name: l.name, text: l.text, cat: l.cat, mine: false, style: { look: l.name, custom: null, lut: null, tweaks: t } }))];
}
const same = (a: unknown, b: unknown) => JSON.stringify(a) === JSON.stringify(b);
export const mineOf = (g: Grade, s: State = state) => s.library.items.find((i) => i.look === g.look && i.lut === g.lut && same(i.custom, g.custom) && (g.look === "Custom" || g.look === "LUT" || same(i.tweaks, g.tweaks)));
export const lookName = (g: Grade | null, s: State = state): string => (!g ? "" : mineOf(g, s)?.name ?? (g.look === "Custom" ? "Matched look" : g.look === "LUT" ? "Imported LUT" : g.look));

/* ---- editing, with undo that covers any number of clips ---- */
const snap = (c: Clip): Snap => ({ grade: c.grade, approved: c.approved, touched: c.touched });
export function edit(label: string, list: string[], f: (c: Clip) => Partial<Snap> | null, key = "") {
  const changes: Step["changes"] = [], hit = new Set(list);
  const clips = state.clips.map((c) => {
    if (!hit.has(c.path)) return c;
    const p = f(c); if (!p) return c;
    const next = { ...c, touched: true, ...p };
    changes.push({ path: c.path, before: snap(c), after: snap(next) });
    return next;
  });
  if (!changes.length) return;
  const last = state.undo[state.undo.length - 1], now = Date.now();
  const join = key && last?.key === key && now - last.time < 900 && last.changes.length === changes.length && last.changes.every((c, i) => c.path === changes[i].path);
  const step = { label, key, time: now, changes: join ? changes.map((c, i) => ({ ...c, before: last.changes[i].before })) : changes };
  set({ clips, undo: [...(join ? state.undo.slice(0, -1) : state.undo.slice(-99)), step], redo: [], project: { ...state.project, dirty: true } });
}
function travel(from: "undo" | "redo", side: "before" | "after") {
  const step = state[from][state[from].length - 1]; if (!step) return;
  const by = new Map(step.changes.map((c) => [c.path, c[side]]));
  const other = from === "undo" ? "redo" : "undo";
  set({ clips: state.clips.map((c) => (by.has(c.path) ? { ...c, ...by.get(c.path)! } : c)), [from]: state[from].slice(0, -1), [other]: [...state[other], { ...step, key: "" }], project: { ...state.project, dirty: true } } as Partial<State>);
  say(`${from === "undo" ? "Undid" : "Redid"}: ${step.label}${step.changes.length > 1 ? ` on ${step.changes.length} clips` : ""}`);
}
export const undo = () => travel("undo", "before");
export const redo = () => travel("redo", "after");
/** Change the grade on screen, or on every selected clip when several are selected. Approved clips ask to be unapproved by editing them. */
export function tune(label: string, f: (g: Grade) => Partial<Grade>, key = "") {
  const s = state, list = s.picked.length > 1 && s.picked.includes(s.sel) ? s.picked : [s.sel];
  edit(label, list, (c) => (c.grade ? { grade: { ...c.grade, ...f(c.grade) }, approved: false } : null), key);
}
export const targets = (s: State) => (s.picked.length > 1 && s.picked.includes(s.sel) ? s.picked.length : 1);

/* ---- clips ---- */
const blank = (path: string): Clip => ({ path, name: base(path), state: "new", grade: null, approved: false, favorite: false, size: 0, touched: false });
export const patch = (path: string, f: (c: Clip) => Partial<Clip>) => set((s) => ({ clips: s.clips.map((c) => (c.path === path ? { ...c, ...f(c) } : c)) }));
export const add = (p: string[]) => attempt(async () => {
  if (!p.length) return;
  const proj = p.find((x) => /\.gurtcolor$/i.test(x)); if (proj) return openProject(proj);
  const cube = p.length === 1 && /\.(cube|gurtlook)$/i.test(p[0]) ? p[0] : null; if (cube) return importLook(cube);
  const r = await call("list", { paths: p });
  if (!r.files.length) return say("No footage in there.", true);
  set((s) => { const have = new Set(s.clips.map((c) => c.path)); return { clips: [...s.clips, ...r.files.filter((f: string) => !have.has(f)).map(blank)], sel: s.sel || r.files[0], project: { ...s.project, dirty: true } }; });
  if (r.skipped) say(`Skipped ${r.skipped} file${r.skipped > 1 ? "s" : ""} I can't open.`);
  loadMeta();
});
export function remove(list: string[]) {
  const gone = new Set(list);
  set((s) => {
    const clips = s.clips.filter((c) => !gone.has(c.path)), i = s.clips.findIndex((c) => c.path === s.sel);
    return { clips, sel: gone.has(s.sel) ? (clips[Math.min(i, clips.length - 1)]?.path ?? "") : s.sel, picked: s.picked.filter((p) => !gone.has(p)), view: clips.length ? s.view : "grade", batch: clips.length ? s.batch : null, project: { ...s.project, dirty: true } };
  });
}
const starter = (r: { read: Read; mode: "log" | "std" }): Grade => ({ look: "Clean natural", custom: null, lut: null, balance: r.read.balance, match: 100, mode: r.mode, fix: { exposure: true, blacks: true, cast: true }, trim: { exposure: 0, warmth: 0, tint: 0 }, tweaks: plainTweaks() });
export function arrived(path: string, r: any) {
  if (r.error) return patch(path, () => ({ state: "failed", error: r.error }));
  patch(path, (c) => ({
    state: "ready", error: undefined, info: r.info, size: r.info.size, mode: r.mode, read: r.read, flags: c.flags && !c.stale ? c.flags : r.read.flags, note: c.note && !c.stale ? c.note : r.read.note, thumb: r.thumb ? frame(r.thumb) : c.thumb, stale: false,
    grade: c.grade ? (c.stale ? { ...c.grade, balance: r.read.balance } : c.grade) : starter(r),
  }));
}
let loading = 0;
/** Fill in the clip list two at a time, the selected clip first. */
export function loadMeta() {
  while (loading < 2 && !state.scan) {
    const c = state.clips.find((x) => x.path === state.sel && x.state === "new") ?? state.clips.find((x) => x.state === "new");
    if (!c || !state.hello) return;
    loading++;
    patch(c.path, () => ({ state: "loading" }));
    call("meta", { path: c.path }).then((r) => arrived(c.path, r), (e) => arrived(c.path, { error: e.message })).finally(() => { loading--; loadMeta(); });
  }
}
export const approve = (list: string[], on: boolean) => edit(on ? "Approve" : "Unapprove", list, (c) => (c.grade && c.approved !== on ? { approved: on, touched: c.touched } : null));

/* ---- Gurt Director ---- */
export async function gradeSelected() { // one clip: scan it and pick the best look
  const c = current(state); if (!c?.grade) return;
  await attempt(async () => {
    const r = await call<Read & { mode: "log" | "std" }>("scan", { path: c.path, mode: c.grade!.mode });
    patch(c.path, () => ({ read: r, flags: r.flags, note: r.note }));
    edit("Grade this clip", [c.path], (x) => ({ grade: { ...x.grade!, balance: r.balance, match: 100, look: r.ranked[0], custom: null, lut: null, trim: { exposure: 0, warmth: 0, tint: 0 } }, approved: false }));
    say(r.seen.length ? `Spotted ${r.seen.join(", ")}. Picked ${r.ranked[0]}.` : `Picked ${r.ranked[0]}.`);
  });
}
export async function direct(how: string, opts: { look?: Grade; image?: string; ref_clip?: string } = {}) {
  if (state.scan || state.directing) return;
  const list = state.picked.length > 1 ? state.picked : state.clips.map((c) => c.path);
  await attempt(async () => {
    try {
      set({ scan: { done: 0, total: list.length }, view: "review" });
      const r = await call("scan_all", { paths: list });
      set({ scan: null });
      if (r.stopped) return say("Stopped. Scanned clips are kept.");
      const ok = state.clips.filter((c) => list.includes(c.path) && c.state === "ready");
      if (!ok.length) return say("None of these clips could be read.", true);
      set({ directing: { done: 0, total: 1 } });
      const d = await call("direct", { how, ...opts, clips: ok.map((c) => ({ path: c.path, mode: c.grade?.mode ?? c.mode, grade: c.grade, locked: c.approved })) });
      const by = new Map<string, any>(d.clips.map((x: any) => [x.path, x]));
      set((s) => ({ clips: s.clips.map((c) => (by.has(c.path) ? { ...c, read: by.get(c.path).read, flags: by.get(c.path).flags, note: by.get(c.path).note } : c)) }));
      edit("Build grade", ok.filter((c) => !c.approved).map((c) => c.path), (c) => ({ grade: by.get(c.path).grade, approved: false }));
      const kept = ok.filter((c) => c.approved).length;
      set({ batch: { how, before: d.before, after: d.after, ranking: d.ranking, groups: d.groups, count: ok.length, image: opts.image } });
      say(`Graded ${ok.length - kept} clip${ok.length - kept === 1 ? "" : "s"}.${kept ? ` Left ${kept} approved alone.` : ""}`);
    } finally { set({ scan: null, directing: null }); loadMeta(); }
  });
}
export const styleOf = (g: Grade): Style => ({ look: g.look, custom: g.custom, lut: g.lut, tweaks: g.tweaks });
export function spread(style: Style, list: string[], label = "Copy look") {
  edit(label, list, (c) => (c.grade && !c.approved ? { grade: { ...c.grade, ...style } } : null));
  const kept = state.clips.filter((c) => list.includes(c.path) && c.approved).length;
  say(`${label === "Paste look" ? "Pasted" : "Copied"} to ${list.length - kept} clip${list.length - kept === 1 ? "" : "s"}. Each keeps its own fixes.${kept ? ` ${kept} approved left alone.` : ""}`);
}

/* ---- looks library ---- */
export const importLook = (p?: string) => attempt(async () => { const path = p ?? (await pick("look"))[0]; if (!path) return; const r = await call("look_import", { path }); set({ library: { items: r.items, favorites: r.favorites } }); say(`Added ${r.added.name} to My looks.`); });
export const saveLook = (name: string) => attempt(async () => { const g = current(state)?.grade; if (!g) return; set({ library: await call("look_add", { name, grade: g }) }); say("Saved to My looks."); });
export const changeLook = (id: string, k: object) => attempt(async () => set({ library: await call("look_change", { id, ...k }) }));
export const matchReference = (p?: string) => attempt(async () => {
  const c = current(state), image = p ?? (await pick("image"))[0]; if (!image || !c?.grade) return;
  const r = await call("reference", { path: c.path, image, grade: c.grade });
  edit("Match reference", [c.path], (x) => ({ grade: { ...x.grade!, look: "Custom", custom: r.custom, lut: null }, approved: false }));
  set({ reference: image }); say("Matched. It's a close guess, so fine-tune it with Look strength.");
});

/* ---- projects ---- */
export const data = (s: State) => ({
  app: "gurt-color", version: 2, selected: s.sel, reference: s.reference, batch: s.batch, clips: s.clips.map((c) => ({ path: c.path, size: c.size, grade: c.touched || c.approved ? c.grade : null, approved: c.approved, favorite: c.favorite })),
  history: [...s.undo.slice(-60).map((u) => ({ what: u.label, clips: u.changes.length, at: new Date(u.time).toISOString() })), ...s.rows.filter((r) => r.rec).map((r) => ({ what: "Export", out: r.rec!.out, at: r.rec!.when }))],
});
function load(p: any, path: string | null, name: string) {
  const clips: Clip[] = p.clips.map((c: any) => ({ ...blank(c.path), grade: c.grade, touched: !!c.grade, approved: c.approved, favorite: c.favorite, size: c.size, state: c.missing ? "missing" : "new" }));
  set({ clips, sel: clips.some((c) => c.path === p.selected) ? p.selected : (clips[0]?.path ?? ""), picked: [], undo: [], redo: [], view: "grade", batch: p.batch ?? null, reference: p.reference ?? null, project: { path, name, dirty: false } });
  loadMeta();
}
const settled = async () => !state.project.dirty || !state.clips.length || ask("Leave this project?", state.project.path ? "Changes since your last save will be lost." : "It hasn't been saved as a project yet.", "Leave it");
export const newProject = () => attempt(async () => { if (await settled()) load({ clips: [] }, null, "Untitled"); });
export const openProject = (p?: string) => attempt(async () => {
  if (!(await settled())) return;
  const path = p ?? (await pick("project"))[0]; if (!path) return;
  const r = await call("project_open", { path });
  load(r.project, r.path, r.name); set({ recent: r.recent });
});
export const saveProject = (as = false) => attempt(async () => {
  const path = !as && state.project.path ? state.project.path : await save(`${state.project.name === "Untitled" ? "My ride" : state.project.name}.gurtcolor`, "gurtcolor"); if (!path) return;
  const r = await call("project_save", { path, data: data(state) });
  set({ project: { path: r.path, name: r.name, dirty: false }, recent: r.recent }); say("Project saved.");
});
export const relink = () => attempt(async () => {
  const [folder] = await pick("folder"); if (!folder) return;
  const missing = state.clips.filter((c) => c.state === "missing");
  const { found } = await call("relink", { missing: missing.map((c) => ({ path: c.path, size: c.size })), folder });
  const n = Object.keys(found).length;
  set((s) => ({ clips: s.clips.map((c) => (found[c.path] ? { ...c, path: found[c.path], name: base(found[c.path]), state: "new" } : c)), sel: found[s.sel] ?? s.sel, picked: s.picked.map((p) => found[p] ?? p), undo: [], redo: [], project: { ...s.project, dirty: true } }));
  say(n ? `Found ${n} of ${missing.length}.` : "None of them are in that folder.", !n); loadMeta();
});
export const useConversion = (p?: string) => attempt(async () => {
  const path = p ?? (await pick("cube"))[0]; if (!path) return;
  await call("set_conversion", { path });
  // auto match was measured through the old conversion, so measure again; approved clips keep their numbers
  set((s) => ({ conversion: true, foundLut: null, clips: s.clips.map((c) => (c.state === "ready" ? { ...c, state: "new", stale: !c.approved } : c)) }));
  say("Insta360 LUT added. Colors are now exact, and auto match is updating."); loadMeta();
});

/* ---- autosave ---- */
let saved: unknown = null, saver: ReturnType<typeof setTimeout>;
const autosave = () => { if (!state.hello) return; const s = state; if (saved === s.clips) return; saved = s.clips; call("autosave", { data: data(s), path: s.project.path }).catch(() => {}); };
subs.add(() => { if (state.hello && saved !== state.clips) { clearTimeout(saver); saver = setTimeout(autosave, 700); } });

/* ---- events from the engine ---- */
onEvent((m) => {
  if (m.event === "scan") { arrived(m.path, m); set({ scan: state.scan && { done: m.done, total: m.total } }); }
  if (m.event === "direct" && state.directing) set({ directing: { done: m.done, total: m.total } });
  if (m.event === "update") set({ up: { ...state.up, ...m } });
  if (m.event === "leaving") { clearTimeout(saver); autosave(); }
  if (m.event === "export") set((s) => ({ exporting: true, rows: s.rows.map((r) => (r.id === m.id ? { ...r, state: m.state, progress: m.progress ?? r.progress, elapsed: m.elapsed ?? r.elapsed, error: m.error, rec: m.state === "done" ? m : r.rec } : r)), history: m.state === "done" ? [...s.history, m].slice(-60) : s.history }));
  if (m.event === "export_end") {
    const last = [...state.rows].reverse().find((r) => r.rec);
    set({ exporting: false });
    if (m.failed) say(`${m.done} exported, ${m.failed} failed. Open Export to see why.`, true); else if (m.done) say(`Export finished. ${m.done} clip${m.done > 1 ? "s" : ""} saved.`, false, last?.rec!.out);
  }
  if (m.event === "engine_down") { set((s) => ({ scan: null, directing: null, exporting: false, rows: s.rows.map((r) => (["waiting", "running"].includes(r.state) ? { ...r, state: "failed", error: "The color engine stopped." } : r)), clips: s.clips.map((c) => (c.state === "loading" ? { ...c, state: "new" } : c)) })); say("The color engine stopped. It restarts on your next click.", true); }
});

export async function start() {
  try {
    const h = await call<Hello>("hello");
    set({ hello: h, library: h.library, conversion: h.conversion, recent: h.recent, history: h.history });
    if (h.note) say(h.note, true);
    let old: any = null; // the session version 1 kept in the browser store
    try { old = JSON.parse(localStorage.getItem("session") ?? "null"); localStorage.removeItem("session"); } catch {}
    if (h.last?.project.clips.length) {
      load(h.last.project, h.last.path, h.last.path ? base(h.last.path).replace(/\.gurtcolor$/i, "") : "Untitled");
      set((s) => ({ project: { ...s.project, dirty: true }, recovered: h.last!.crashed }));
      if (h.last.crashed) say("Gurt Color closed unexpectedly last time. Your work is back.");
    } else if (Array.isArray(old) && old.length) load({ clips: old.filter((x: any) => typeof x?.path === "string").map((x: any) => ({ path: x.path, grade: x.grade ? { fix: { exposure: true, blacks: true, cast: true }, trim: { exposure: 0, warmth: 0, tint: 0 }, lut: null, ...x.grade, tweaks: { ...plainTweaks(), ...x.grade.tweaks } } : null, size: 0 })) }, null, "Untitled");
    if (!h.conversion) call("find_lut").then((r) => set({ foundLut: r.path })).catch(() => {});
  } catch (e: any) { set({ fatal: e.message }); }
}
export { floats };
