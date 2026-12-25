export type Tweaks = Record<string, number>;
export type Style = { look: string; custom: any; lut: string | null; tweaks: Tweaks };
export type Balance = { lift: number; gain: number[]; gamma: number };
export type Grade = Style & { balance: Balance; match: number; mode: "log" | "std"; fix: Record<string, boolean>; trim: Record<string, number> };
export type Info = { path: string; name: string; width: number; height: number; seconds: number; fps: number; codec: string; pix: string; image: boolean; audio: string; size: number };
export type Frame = { t: number; w: number; h: number; rgb: Uint8Array };
export type Flag = { id: string; text: string };
export type Read = { balance: Balance; tags: string[]; ranked: string[]; text: string; note: string; sure: number; flags: Flag[]; light: string; seen: string[]; by: string; stats: Record<string, number> };
export type LookInfo = { id: string; name: string; text: string; cat: string; mine: boolean; style: Style };
export type Library = { items: (Style & { id: string; name: string })[]; favorites: string[] };
export type Hello = {
  version: string; looks: { name: string; text: string; cat: string }[]; tweaks: Record<string, [number, number, number]>; conversion: boolean; note: string; resolve: boolean; plugin: boolean;
  library: Library; recent: { path: string; name: string }[]; last: { project: any; path: string | null; crashed: boolean } | null; history: ExportRecord[];
};
export type ExportRecord = { out: string; name: string; look: string; encoder: string; bytes: number; seconds: number; speed: number; when: string; note: string };

type Kind = "clips" | "folder" | "image" | "cube" | "look" | "project";
const g = (window as any).gurt as {
  call(cmd: string, args?: object): Promise<{ ok?: any; error?: string }>;
  pick(what: Kind): Promise<string[]>;
  save(name: string, ext: "cube" | "gurtlook" | "gurtcolor"): Promise<string | null>;
  ask(message: string, detail: string, yes: string): Promise<boolean>;
  reveal(path: string): void;
  copy(text: string): void;
  update(what: "check" | "download" | "install"): Promise<void>;
  paths(files: File[]): string[];
  onEvent(f: (m: any) => void): void;
};
export const { pick, save, ask, reveal, copy, paths, onEvent, update } = g;
export async function call<T = any>(cmd: string, args: object = {}): Promise<T> {
  const r = await g.call(cmd, args);
  if (r.error !== undefined) throw new Error(r.error);
  return r.ok;
}
export function bytes(b64: string): Uint8Array {
  const s = atob(b64), o = new Uint8Array(s.length);
  for (let i = 0; i < s.length; i++) o[i] = s.charCodeAt(i);
  return o;
}
export const floats = (b64: string) => new Float32Array(bytes(b64).buffer as ArrayBuffer);
export const frame = (f: any): Frame => ({ t: f.t ?? 0, w: f.w, h: f.h, rgb: bytes(f.rgb) });
export const base = (p: string) => p.split(/[\\/]/).pop()!;
export const clock = (s: number, fps = 0) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}${fps ? "." + String(Math.floor((s % 1) * fps + 0.001)).padStart(2, "0") : ""}`;
export const size = (b: number) => (b > 1e9 ? `${(b / 1e9).toFixed(1)} GB` : `${Math.max(1, Math.round(b / 1e6))} MB`);
