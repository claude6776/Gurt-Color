import { useSyncExternalStore } from "react";
import { ask, base, call, fetchTrack, ExportRecord, Flag, floats, Frame, frame, Grade, Hello, Info, Library, LookInfo, onEvent, pick, Read, save, Style } from "./api";
import { Cut, isPlane, live, Mask, newMask, plainDetail, plainVignette, sceneAt, Segment, Track } from "./spatial";

export type Clip = {
  path: string; name: string; state: "new" | "loading" | "ready" | "failed" | "missing"; error?: string; info?: Info; thumb?: Frame; mode?: "log" | "std"; read?: Read;
  grade: Grade | null; approved: boolean; favorite: boolean; size: number; touched: boolean; plain?: boolean; stale?: boolean; note?: string; flags?: Flag[];
  cuts: Cut[]; segments: Segment[]; curve: string | null; versions: { name: string; grade: Grade }[]; qc?: (Flag & { scene: number })[]; found?: { t: number; kind: string; why: string; blend: number }[];
};
export type Snap = { grade: Grade | null; approved: boolean; touched: boolean; cuts: Cut[]; segments: Segment[]; curve: string | null; versions: Clip["versions"] };
export type Tool = "ellipse" | "rect" | "polygon" | "brush" | "erase" | "pick" | null;
export type Compare = { kind: "original" } | { kind: "version"; i: number } | { kind: "clip"; path: string } | { kind: "scene"; i: number } | { kind: "image"; path: string };
type Step = { label: string; key: string; time: number; changes: { path: string; before: Snap; after: Snap }[] };
export type Row = { id: number; path: string; name: string; look: string; part?: string; effects?: string[]; state: string; progress: number; elapsed: number; error?: string; rec?: ExportRecord };
export type Batch = { how: string; before: number; after: number; ranking: { look: string; score: number; suits: number }[]; groups: Record<string, number>; count: number; image?: string };
export type State = {
  hello: Hello | null; fatal: string; clips: Clip[]; sel: string; picked: string[]; view: "grade" | "review"; project: { path: string | null; name: string; dirty: boolean }; recent: { path: string; name: string }[];
  library: Library; conversion: boolean; foundLut: string | null; undo: Step[]; redo: Step[]; toast: { text: string; bad: boolean; path?: string } | null; recovered: boolean;
  scan: { done: number; total: number } | null; directing: { done: number; total: number } | null; batch: Batch | null; reference: string | null; rows: Row[]; exporting: boolean; history: ExportRecord[];
  up: { state: string; version?: string; percent?: number }; clipboard: Style | null;
  panel: "whole" | "areas" | "scenes"; time: number; jump: { t: number; until?: number; n: number } | null; mask: string; tool: Tool; brush: number; overlay: boolean; clicks: { x: number; y: number; add: boolean }[]; job: { kind: string; path: string; progress: number } | null; tracks: Map<string, Track>; mark: number | null; against: Compare; checking: boolean;
};
let state: State = {
  hello: null, fatal: "", clips: [], sel: "", picked: [], view: "grade", project: { path: null, name: "Untitled", dirty: false }, recent: [], library: { items: [], favorites: [] }, conversion: false, foundLut: null, undo: [], redo: [], toast: null,
  recovered: false, scan: null, directing: null, batch: null, reference: null, rows: [], exporting: false, history: [], up: { state: "idle" }, clipboard: null,
  panel: "whole", time: 0, jump: null, mask: "", tool: null, brush: 0.08, overlay: false, clicks: [], job: null, tracks: new Map(), mark: null, against: { kind: "original" }, checking: false,
};
const subs = new Set<() => void>();
export const get = () => state;
(window as any).gurtState = get; // read by the UI tests
export function set(p: Partial<State> | ((s: State) => Partial<State>)) { state = { ...state, ...(typeof p === "function" ? p(state) : p) }; subs.forEach((f) => f()); }
export const useStore = <T,>(f: (s: State) => T): T => useSyncExternalStore((cb) => { subs.add(cb); return () => subs.delete(cb); }, () => f(state));
export const current = (s: State) => s.clips.find((c) => c.path === s.sel);
/** Which scene the playhead is in, and the grade being shown and edited. 0 is the clip's own grade. */
export const sceneOf = (s: State) => sceneAt(current(s)?.cuts ?? [], s.time);
export const gradeIn = (c: Clip | undefined, i: number): Grade | null => (!c ? null : i > 0 ? (c.cuts[i - 1]?.grade ?? c.grade) : c.grade);
export const shown = (s: State) => gradeIn(current(s), sceneOf(s));
export const allGrades = (c: Clip): Grade[] => (c.grade ? [c.grade, ...c.cuts.map((k) => k.grade)] : []);
const putGrade = (c: Clip, i: number, g: Grade): Partial<Snap> => (i > 0 ? { cuts: c.cuts.map((k, j) => (j === i - 1 ? { ...k, grade: g } : k)) } : { grade: g });
const everyGrade = (c: Clip, f: (g: Grade) => Grade): Partial<Snap> => ({ grade: c.grade && f(c.grade), cuts: c.cuts.map((k) => ({ ...k, grade: f(k.grade) })) });
export const goTo = (t: number, until?: number) => set((s) => ({ jump: { t, until, n: (s.jump?.n ?? 0) + 1 } }));

let toastTimer: ReturnType<typeof setTimeout>;
export function say(text: string, bad = false, path?: string) { clearTimeout(toastTimer); set({ toast: { text, bad, path } }); toastTimer = setTimeout(() => set({ toast: null }), path ? 12000 : bad ? 7000 : 3600); }
export const oops = (e: any) => say(e?.message ?? String(e), true);
const attempt = async (f: () => Promise<void>) => { try { await f(); } catch (e) { oops(e); } };

/* ---- looks ---- */
export const plainTweaks = () => Object.fromEntries(Object.entries(get().hello!.tweaks).map(([k, v]) => [k, v[2]]));
export function allLooks(s: State): LookInfo[] {
  if (!s.hello) return [];
  const t = Object.fromEntries(Object.entries(s.hello.tweaks).map(([k, v]) => [k, v[2]]));
  return [...s.library.items.map((i) => ({ id: i.id, name: i.name, text: i.look === "LUT" ? "Imported LUT" : "Your look", cat: "Mine", mine: true, layered: !!(i.masks?.length || i.vignette?.amount || i.detail?.detail), variants: {}, style: { look: i.look, custom: i.custom, lut: i.lut, tweaks: i.tweaks, detail: i.detail, vignette: i.vignette, masks: i.masks } })),
    ...s.hello.looks.map((l) => ({ id: l.name, name: l.name, text: l.text, cat: l.cat, mine: false, layered: !!l.layers, variants: l.variants ?? {}, style: { look: l.name, custom: null, lut: null, tweaks: t } }))];
}
const same = (a: unknown, b: unknown) => JSON.stringify(a) === JSON.stringify(b);
export const mineOf = (g: Grade, s: State = state) => s.library.items.find((i) => i.look === g.look && i.lut === g.lut && same(i.custom, g.custom) && (g.look === "Custom" || g.look === "LUT" || same(i.tweaks, g.tweaks)));
export const lookName = (g: Grade | null, s: State = state): string => (!g ? "" : mineOf(g, s)?.name ?? (g.look === "Custom" ? "Matched look" : g.look === "LUT" ? "Imported LUT" : g.look));

/* ---- editing, with undo that covers any number of clips ---- */
const snap = (c: Clip): Snap => ({ grade: c.grade, approved: c.approved, touched: c.touched, cuts: c.cuts, segments: c.segments, curve: c.curve, versions: c.versions });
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
  const s = state, list = s.picked.length > 1 && s.picked.includes(s.sel) ? s.picked : [s.sel], i = sceneOf(s);
  // the clip on screen changes in the scene on screen; other selected clips change throughout
  edit(label, list, (c) => (c.grade ? { ...(c.path === s.sel ? putGrade(c, i, { ...gradeIn(c, i)!, ...f(gradeIn(c, i)!) }) : everyGrade(c, (g) => ({ ...g, ...f(g) }))), approved: false } : null), key);
}
/** Change something in every scene of the clip on screen. */
export const tuneAll = (label: string, f: (g: Grade) => Partial<Grade>, key = "") => edit(label, [state.sel], (c) => (c.grade ? { ...everyGrade(c, (g) => ({ ...g, ...f(g) })), approved: false } : null), key);
export const targets = (s: State) => (s.picked.length > 1 && s.picked.includes(s.sel) ? s.picked.length : 1);

/* ---- clips ---- */
const blank = (path: string): Clip => ({ path, name: base(path), state: "new", grade: null, approved: false, favorite: false, size: 0, touched: false, cuts: [], segments: [], curve: null, versions: [] });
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
const starter = (r: { read: Read; mode: "log" | "std" }): Grade => ({ look: "Clean natural", custom: null, lut: null, balance: r.read.balance, match: 100, mode: r.mode, fix: { exposure: true, blacks: true, cast: true }, trim: { exposure: 0, warmth: 0, tint: 0 }, tweaks: plainTweaks(), detail: plainDetail(), vignette: plainVignette(), masks: [], adapt: 0, layers: null });
export function arrived(path: string, r: any) {
  if (r.error) return patch(path, () => ({ state: "failed", error: r.error }));
  patch(path, (c) => ({
    state: "ready", error: undefined, info: r.info, size: r.info.size, mode: r.mode, read: r.read, flags: c.flags && !c.stale ? c.flags : r.read.flags, note: c.note && !c.stale ? c.note : r.read.note, thumb: r.thumb ? frame(r.thumb) : c.thumb, stale: false,
    grade: c.grade ? (c.stale ? { ...c.grade, balance: r.read.balance } : c.grade) : c.plain || !r.start ? starter(r) : { ...starter(r), ...r.start }, // projects from before 3.0 keep the neutral start they were made with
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
    call("meta", { path: c.path }).then((r) => arrived(c.path, r), (e) => arrived(c.path, { error: e.message })).finally(() => { loading--; loadMeta(); follow(); });
  }
}
export const approve = (list: string[], on: boolean) => edit(on ? "Approve" : "Unapprove", list, (c) => (c.grade && c.approved !== on ? { approved: on, touched: c.touched } : null));

/* ---- Gurt Director ---- */
export async function gradeSelected() { // one clip: scan it and pick the best look
  const c = current(state); if (!c?.grade) return;
  await attempt(async () => {
    const r = await call<Read & { mode: "log" | "std" }>("scan", { path: c.path, mode: c.grade!.mode });
    patch(c.path, () => ({ read: r, flags: r.flags, note: r.note }));
    const i = sceneOf(state), local = i || c.cuts.length ? (await call("span", { path: c.path, spans: [edges(c)[i]], mode: c.grade!.mode })).reads[0] : r;
    const d = await call("apply_look", { grade: { ...gradeIn(c, i)!, balance: local.balance, match: 100, trim: { exposure: 0, warmth: 0, tint: 0 } }, name: r.ranked[0], path: c.path, span: c.cuts.length ? edges(c)[i] : null });
    edit("Grade this clip", [c.path], (x) => ({ ...putGrade(x, i, d.grade), approved: false })); follow();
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
      // scenes keep their own exposure and color fixes, and share the ride's look
      edit("Build grade", ok.filter((c) => !c.approved).map((c) => c.path), (c) => { const g = by.get(c.path).grade as Grade; return { grade: g, cuts: c.cuts.map((k) => ({ ...k, grade: { ...g, balance: k.grade.balance, fix: k.grade.fix, match: k.grade.match } })), approved: false }; });
      follow();
      const kept = ok.filter((c) => c.approved).length;
      set({ batch: { how, before: d.before, after: d.after, ranking: d.ranking, groups: d.groups, count: ok.length, image: opts.image } });
      say(`Graded ${ok.length - kept} clip${ok.length - kept === 1 ? "" : "s"}.${kept ? ` Left ${kept} approved alone.` : ""}`);
    } finally { set({ scan: null, directing: null }); loadMeta(); }
  });
}
/** What travels when a look is copied: everything creative, minus where masks moved in the clip they came from. */
export const styleOf = (g: Grade): Style => ({ look: g.look, custom: g.custom, lut: g.lut, tweaks: g.tweaks, detail: g.detail, vignette: g.vignette, layers: g.layers, masks: (g.masks ?? []).map((m) => ({ ...m, track: null, keys: [], t: 0 })) });
export function spread(style: Style, list: string[], label = "Copy look") {
  edit(label, list, (c) => (c.grade && !c.approved ? everyGrade(c, (g) => ({ ...g, ...style })) : null)); follow();
  const kept = state.clips.filter((c) => list.includes(c.path) && c.approved).length;
  say(`${label === "Paste look" ? "Pasted" : "Copied"} to ${list.length - kept} clip${list.length - kept === 1 ? "" : "s"}. Each keeps its own fixes.${kept ? ` ${kept} approved left alone.` : ""}`);
}

/* ---- looks library ---- */
export const importLook = (p?: string) => attempt(async () => { const path = p ?? (await pick("look"))[0]; if (!path) return; const r = await call("look_import", { path }); set({ library: { items: r.items, favorites: r.favorites } }); say(`Added ${r.added.name} to My looks.`); });
export const saveLook = (name: string) => attempt(async () => { const g = current(state)?.grade; if (!g) return; set({ library: await call("look_add", { name, grade: g }) }); say("Saved to My looks."); });
export const changeLook = (id: string, k: object) => attempt(async () => set({ library: await call("look_change", { id, ...k }) }));
export const matchReference = (p?: string) => attempt(async () => {
  const c = current(state), image = p ?? (await pick("image"))[0]; if (!image || !c?.grade) return;
  matched(await call("reference", { path: c.path, image, grade: shown(state), t: state.time }), c.path); set({ reference: image, against: { kind: "image", path: image } });
});
/** Match another clip or scene as it looks graded. */
export const matchClip = (other: Clip, i = 0) => attempt(async () => {
  const c = current(state); if (!c?.grade || !other.grade) return; const [a, b] = edges(other)[i];
  matched(await call("reference_clip", { path: c.path, grade: shown(state), t: state.time, other: other.path, other_t: (a + b) / 2, other_grade: gradeIn(other, i) }), c.path);
});
function matched(r: { grade: Grade; look: string; notes: string[]; regions: { vignette?: { amount: number }; sky?: { adj: Record<string, number> } } }, path: string) {
  const i = sceneOf(state);
  edit("Match reference", [path], (x) => {
    const keep = (r.grade.masks ?? []).filter((m) => m.from !== "reference"), sky = r.regions.sky, mask = sky && { ...newMask("sky", { name: "Sky match", feather: 30, from: "reference" }), adj: { ...newMask("sky").adj, ...sky.adj } };
    return { ...putGrade(x, i, { ...r.grade, masks: mask ? [...keep, mask] : keep, ...(r.regions.vignette ? { vignette: { ...plainVignette(), ...r.regions.vignette, on: true } } : {}) }), approved: false };
  });
  follow(); say(`${r.notes.join(". ")}. Every slider it moved can be changed.`);
}

/* ---- projects ---- */
export const data = (s: State) => ({
  app: "gurt-color", version: 3, selected: s.sel, reference: s.reference, batch: s.batch, clips: s.clips.map((c) => ({ path: c.path, size: c.size, grade: c.touched || c.approved ? c.grade : null, finished: !c.plain, approved: c.approved, favorite: c.favorite, cuts: c.cuts, segments: c.segments, curve: c.curve, versions: c.versions })),
  history: [...s.undo.slice(-60).map((u) => ({ what: u.label, clips: u.changes.length, at: new Date(u.time).toISOString() })), ...s.rows.filter((r) => r.rec).map((r) => ({ what: "Export", out: r.rec!.out, at: r.rec!.when }))],
});
function load(p: any, path: string | null, name: string) {
  const clips: Clip[] = p.clips.map((c: any) => ({ ...blank(c.path), plain: !c.finished, grade: c.grade, touched: !!c.grade, approved: c.approved, favorite: c.favorite, size: c.size, cuts: c.cuts ?? [], segments: c.segments ?? [], curve: c.curve ?? null, versions: c.versions ?? [], state: c.missing ? "missing" : "new" }));
  set({ clips, sel: clips.some((c) => c.path === p.selected) ? p.selected : (clips[0]?.path ?? ""), picked: [], undo: [], redo: [], view: "grade", batch: p.batch ?? null, reference: p.reference ?? null, time: 0, mask: "", tool: null, mark: null, against: { kind: "original" }, project: { path, name, dirty: false } });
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

/** Switch look. Layered looks bring their own masks, edges and detail, in the version that suits the light. */
let picking = 0;
export const useLook = (l: LookInfo, variant?: string) => attempt(async () => {
  const s = state, me = ++picking, list = s.picked.length > 1 && s.picked.includes(s.sel) ? s.picked : [s.sel], here = sceneOf(s), out = new Map<string, Grade[]>();
  for (const path of list) {
    const c = s.clips.find((x) => x.path === path); if (!c?.grade) continue;
    out.set(path, await Promise.all(allGrades(c).map(async (g, i) => (path === s.sel && i !== here ? g : l.mine ? { ...g, ...l.style, ...(l.style.masks ? { masks: [...(g.masks ?? []).filter((m) => !m.from), ...l.style.masks] } : {}) } : (await call("apply_look", { grade: g, name: l.id, variant: variant ?? null, path, span: c.cuts.length && !variant ? edges(c)[i] : null })).grade))));
  }
  if (me !== picking) return;
  edit(`Look: ${l.name}`, [...out.keys()], (c) => { const g = out.get(c.path)!; if (g.length !== c.cuts.length + 1) return null; return { grade: g[0], cuts: c.cuts.map((k, i) => ({ ...k, grade: g[i + 1] })), approved: false }; });
  follow();
});
/** Wait until every sky and road mask in these clips has its horizon, so exports never use a guess. */
export async function settle(list: string[]) {
  const open = () => state.clips.some((c) => list.includes(c.path) && c.state === "ready" && planes(c) && !tried.has(c.path));
  while (open()) { if (state.job) await new Promise((r) => setTimeout(r, 300)); else await follow(list); }
}

/* ---- masks ---- */
export const maskOf = (s: State): Mask | undefined => shown(s)?.masks?.find((m) => m.id === s.mask);
export function addMask(m: Mask, label = `Add ${m.name}`) {
  const g = shown(state); if (!g) return; if ((g.masks ?? []).length >= 12) return say("Twelve masks is the most one grade can hold.", true);
  tuneHere(label, (x) => ({ masks: [...(x.masks ?? []), m] })); set({ mask: m.id, panel: "areas" }); follow();
}
/** Masks belong to the clip on screen, so other selected clips are never touched. */
export function tuneHere(label: string, f: (g: Grade) => Partial<Grade>, key = "") { const i = sceneOf(state); edit(label, [state.sel], (c) => (c.grade ? { ...putGrade(c, i, { ...gradeIn(c, i)!, ...f(gradeIn(c, i)!) }), approved: false } : null), key); }
export const patchMask = (id: string, f: (m: Mask) => Partial<Mask>, label = "Mask", key = "") => tuneHere(label, (g) => ({ masks: (g.masks ?? []).map((m) => (m.id === id ? { ...m, ...f(m) } : m)) }), key);
/** Moving a mask: a plain mask just moves. One that follows something, or has keyframes, gets a keyframe here. */
export function moveMask(m: Mask, to: { x: number; y: number; s: number; rot: number }, t: number, key: string) {
  const free = !m.track && !m.keys.length && (m.kind === "ellipse" || m.kind === "rect");
  if (free) return patchMask(m.id, () => ({ t: Math.round(t * 1000) / 1000, x: to.x, y: to.y, w: Math.max(0.01, m.w * to.s), h: Math.max(0.01, m.h * to.s), rot: to.rot }), "Move mask", key);
  const at = Math.round(t * 1000) / 1000; patchMask(m.id, (q) => ({ keys: [...q.keys.filter((k) => Math.abs(k.t - at) > 0.02), { t: at, ...to }].sort((a, b) => a.t - b.t) }), "Mask keyframe", key);
}
export const trackMask = (start: number, end: number) => attempt(async () => {
  const m = maskOf(state), path = state.sel; if (!m || state.job) return;
  // the frame on screen is where the mask is known to be right
  try {
    set({ job: { kind: "track", path, progress: 0 } });
    const r = await call("track", { path, mask: m, start, end }); if (r.stopped) return say("Stopped tracking.");
    await needTracks([r.track]);
    patchMask(m.id, () => ({ track: r.track }), "Track mask");
    say(r.lost.length ? `Tracked, but it lost ${m.name} ${r.lost.length === 1 ? "once" : `${r.lost.length} times`}. Red on the timeline shows where.` : `Tracked ${m.name} all the way.`, r.good < 0.6);
  } finally { set({ job: null }); follow(); }
});

/* ---- tracking data ---- */
const asked = new Set<string>();
export async function needTracks(ids: (string | null | undefined)[]) {
  for (const id of ids) if (id && !state.tracks.has(id) && !asked.has(id)) {
    asked.add(id); const t = await fetchTrack(id).catch(() => null); asked.delete(id);
    if (t) set((s) => ({ tracks: new Map(s.tracks).set(id, t) }));
  }
}
const planes = (c: Clip) => allGrades(c).some((g) => live(g).some((m) => isPlane(m.kind) && !m.track));
const tried = new Set<string>();
/** Sky and road masks need the horizon. Find it for every clip that uses one, a clip at a time, in the background. */
export async function follow(only?: string[]) {
  if (state.job) return;
  const c = [current(state), ...state.clips].find((x) => x && x.state === "ready" && x.info && planes(x) && !tried.has(x.path) && (only ? only.includes(x.path) : x.path === state.sel || x.touched)); // untouched clips wait until you open or export them
  if (!c) return;
  set({ job: { kind: "horizon", path: c.path, progress: 0 } });
  try {
    const r = await call("horizon", { path: c.path, start: 0, end: c.info!.seconds, mode: c.grade?.mode ?? "log" });
    if (r.stopped) { tried.add(c.path); return; }
    await needTracks([r.track]);
    const put = (g: Grade): Grade => ({ ...g, masks: (g.masks ?? []).map((m) => (isPlane(m.kind) && !m.track ? { ...m, track: r.track, y: 0.5, rot: 0 } : m)) });
    patch(c.path, (x) => ({ ...everyGrade(x, put) } as Partial<Clip>));
  } catch (e) { tried.add(c.path); oops(e); } finally { set({ job: null }); }
  await follow(only);
}

/* ---- scenes and parts ---- */
export const edges = (c: Clip): [number, number][] => { const e = [0, ...c.cuts.map((k) => k.t), c.info?.seconds ?? 0]; return e.slice(0, -1).map((a, i) => [a, e[i + 1]]); };
export const findScenes = (sensitivity: number) => attempt(async () => {
  const c = current(state); if (!c?.grade || state.job) return;
  try {
    set({ job: { kind: "scenes", path: c.path, progress: 0 } });
    const r = await call("scenes", { path: c.path, mode: c.grade.mode, sensitivity }); if (r.stopped) return;
    await needTracks([r.curve]); patch(c.path, () => ({ found: r.found, curve: r.curve }));
    say(r.found.length ? `Found ${r.found.length} change${r.found.length > 1 ? "s" : ""} in light or place.` : "The light stays about the same through this clip, so one grade is right.");
  } finally { set({ job: null }); follow(); }
});
/** Split where asked. Each scene is measured on its own, then shares the look. */
export const splitAt = (at: { t: number; blend: number; why: string }[]) => attempt(async () => {
  const c = current(state); if (!c?.grade || !c.info) return;
  const fresh = at.filter((x) => x.t > 0.2 && x.t < c.info!.seconds - 0.2 && c.cuts.every((k) => Math.abs(k.t - x.t) > 0.3)); if (!fresh.length) return say("There's already a scene boundary there.");
  const cuts = [...c.cuts, ...fresh.map((x) => ({ ...x, grade: gradeIn(c, sceneAt(c.cuts, x.t))! }))].sort((a, b) => a.t - b.t);
  const spans = edges({ ...c, cuts }), { reads } = await call("span", { path: c.path, spans, mode: c.grade.mode });
  const own = (g: Grade, i: number): Grade => ({ ...g, balance: reads[i].balance });
  edit("Split into scenes", [c.path], (x) => ({ grade: own(x.grade!, 0), cuts: cuts.map((k, i) => ({ ...k, grade: own(k.grade, i + 1) })), approved: false }));
  patch(c.path, (x) => ({ found: x.found?.filter((f) => !cuts.some((k) => Math.abs(k.t - f.t) < 0.3)) }));
  say(`${cuts.length + 1} scenes. Each has its own exposure and color fixes, and they share a look.`);
});
export const moveCut = (i: number, p: Partial<Cut>, key = "") => edit("Move scene boundary", [state.sel], (c) => ({ cuts: c.cuts.map((k, j) => (j === i ? { ...k, ...p } : k)).sort((a, b) => a.t - b.t) }), key);
export const joinCut = (i: number) => edit("Join scenes", [state.sel], (c) => ({ cuts: c.cuts.filter((_, j) => j !== i) }));
export const shareLook = () => { const g = shown(state); if (!g) return; tuneAll("Share look across scenes", (x) => (x === g ? {} : { look: g.look, custom: g.custom, lut: g.lut, tweaks: g.tweaks, detail: g.detail, vignette: g.vignette, masks: g.masks, layers: g.layers })); say("Every scene has this look now. Each keeps its own fixes."); };
export function markPart(which: "in" | "out") {
  const c = current(state), t = Math.round(state.time * 1000) / 1000; if (!c?.info?.seconds) return;
  if (which === "in") { set({ mark: t }); return say("Start set. Move to where it should end and press O."); }
  const a = state.mark ?? 0; if (t - a < 0.1) return say("The end has to come after the start.", true);
  const id = Math.random().toString(16).slice(2, 10); set({ mark: null });
  edit("Add part", [c.path], (x) => ({ segments: [...x.segments, { id, a, b: t, name: "", on: true }].sort((p, q) => p.a - q.a), touched: true }));
  say("Part added. Export saves each part as its own file.");
}
export const patchPart = (id: string, p: Partial<Segment> | null, key = "") => edit(p ? "Change part" : "Remove part", [state.sel], (c) => ({ segments: p ? c.segments.map((x) => (x.id === id ? { ...x, ...p } : x)).sort((a, b) => a.a - b.a) : c.segments.filter((x) => x.id !== id) }), key);

/* ---- comparing and checking ---- */
export const saveVersion = () => { const g = shown(state), c = current(state); if (!g || !c) return; edit("Keep version", [c.path], (x) => ({ versions: [...x.versions, { name: `${lookName(g)} ${x.versions.length + 1}`, grade: g }].slice(-12), touched: true })); say("Version kept. Compare with it any time."); };
export const useVersion = (i: number) => { const c = current(state), v = c?.versions[i]; if (v) tuneHere(`Use ${v.name}`, () => v.grade); };
export const checkAll = () => attempt(async () => {
  const list = state.clips.filter((c) => c.grade && c.state === "ready"); if (!list.length || state.checking) return;
  set({ checking: true });
  try {
    const r = await call("check", { clips: list.map((c) => ({ path: c.path, grade: c.grade, cuts: c.cuts, curve: c.curve, light: c.read?.light })) });
    const by = new Map<string, (Flag & { scene: number })[]>(); for (const x of r.rows) by.set(x.path, [...(by.get(x.path) ?? []), ...x.flags.map((f: Flag) => ({ ...f, scene: x.scene }))]);
    set((s) => ({ clips: s.clips.map((c) => (by.has(c.path) ? { ...c, qc: by.get(c.path) } : c)) }));
    const n = [...by.values()].filter((f) => f.length).length; say(n ? `${n} of ${list.length} clips have something worth a look.` : "Checked every clip. Nothing stands out.");
  } finally { set({ checking: false }); }
});

/* ---- autosave ---- */
let saved: unknown = null, saver: ReturnType<typeof setTimeout>;
const autosave = () => { if (!state.hello) return; const s = state; if (saved === s.clips) return; saved = s.clips; call("autosave", { data: data(s), path: s.project.path }).catch(() => {}); };
subs.add(() => { if (state.hello && saved !== state.clips) { clearTimeout(saver); saver = setTimeout(autosave, 700); } });

/* ---- events from the engine ---- */
onEvent((m) => {
  if (m.event === "scan") { arrived(m.path, m); set({ scan: state.scan && { done: m.done, total: m.total } }); }
  if (m.event === "direct" && state.directing) set({ directing: { done: m.done, total: m.total } });
  if (m.event === "job" && state.job?.path === m.path) set({ job: { kind: m.kind, path: m.path, progress: m.progress } });
  if (m.event === "update") set({ up: { ...state.up, ...m } });
  if (m.event === "leaving") { clearTimeout(saver); autosave(); }
  if (m.event === "export") set((s) => ({ exporting: true, rows: s.rows.map((r) => (r.id === m.id ? { ...r, state: m.state, progress: m.progress ?? r.progress, elapsed: m.elapsed ?? r.elapsed, error: m.error, rec: m.state === "done" ? m : r.rec } : r)), history: m.state === "done" ? [...s.history, m].slice(-60) : s.history }));
  if (m.event === "export_end") {
    const last = [...state.rows].reverse().find((r) => r.rec);
    set({ exporting: false });
    if (m.failed) say(`${m.done} exported, ${m.failed} failed. Open Export to see why.`, true); else if (m.done) say(`Export finished. ${m.done} clip${m.done > 1 ? "s" : ""} saved.`, false, last?.rec!.out);
  }
  if (m.event === "engine_down") { set((s) => ({ scan: null, directing: null, exporting: false, job: null, checking: false, rows: s.rows.map((r) => (["waiting", "running"].includes(r.state) ? { ...r, state: "failed", error: "The color engine stopped." } : r)), clips: s.clips.map((c) => (c.state === "loading" ? { ...c, state: "new" } : c)) })); say("The color engine stopped. It restarts on your next click.", true); }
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
