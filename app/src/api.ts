export type Tweaks = Record<string, number>;
export type Grade = { look: string; custom: any; tweaks: Tweaks; balance: { lift: number; gain: number[]; gamma: number }; match: number; mode: "log" | "std" };
export type Info = { path: string; name: string; width: number; height: number; seconds: number; fps: number; codec: string; image: boolean };
export type Frame = { t: number; w: number; h: number; rgb: Uint8Array };
export type Read = { balance: Grade["balance"]; tags: string[]; ranked: string[]; text: string; seen: string[]; by: string };
export type Hello = { version: string; looks: { name: string; text: string }[]; tweaks: Record<string, [number, number, number]>; conversion: boolean; note: string; resolve: boolean; plugin: boolean };

const g = (window as any).gurt as {
  call(cmd: string, args?: object): Promise<{ ok?: any; error?: string }>;
  pick(what: "clips" | "folder" | "image" | "cube"): Promise<string[]>;
  save(name: string): Promise<string | null>;
  reveal(path: string): void;
  update(what: "check" | "download" | "install"): Promise<void>;
  paths(files: File[]): string[];
  onEvent(f: (m: any) => void): void;
};
export const { pick, save, reveal, paths, onEvent, update } = g;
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
export const floats = (b64: string) => new Float32Array(bytes(b64).buffer);
export const frame = (f: any): Frame => ({ ...f, rgb: bytes(f.rgb) });
export const clock = (s: number) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;
