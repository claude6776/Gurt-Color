import { app } from "electron";
import { ChildProcess, spawn } from "node:child_process";
import { existsSync } from "node:fs";
import { join } from "node:path";

type Reply = { ok?: unknown; error?: string };
/** Runs the Python color engine as a child process and speaks JSON lines with it. */
export class Engine {
  private p: ChildProcess | null = null;
  private wait = new Map<number, (r: Reply) => void>();
  private id = 0;
  private stopping = false;
  constructor(private onEvent: (m: any) => void) {}

  private start() {
    const root = app.isPackaged ? join(process.resourcesPath, "engine") : join(app.getAppPath(), "..", "engine");
    const exe = app.isPackaged ? join(root, "python", process.platform === "win32" ? "python.exe" : "bin/python3") : process.env.GURT_PYTHON || (process.platform === "win32" ? "python" : "python3");
    if (app.isPackaged && !existsSync(exe)) return "The color engine is missing. Reinstall Gurt Color.";
    const env = { ...process.env, PYTHONIOENCODING: "utf-8", PYTHONUTF8: "1", ...(app.isPackaged ? {} : { PYTHONPATH: root }) };
    const p = spawn(exe, ["-u", ...(app.isPackaged ? ["-I"] : []), "-m", "gurt_engine.server"], { cwd: root, env, windowsHide: true, stdio: ["pipe", "pipe", "pipe"] });
    this.p = p;
    let parts: Buffer[] = [];
    p.stdout!.on("data", (d: Buffer) => {
      for (let i; (i = d.indexOf(10)) >= 0; d = d.subarray(i + 1)) {
        parts.push(d.subarray(0, i));
        this.line(Buffer.concat(parts).toString());
        parts = [];
      }
      if (d.length) parts.push(d);
    });
    p.stderr!.on("data", (d) => console.error(String(d).trimEnd()));
    p.stdin!.on("error", () => {});
    const down = () => {
      if (this.p !== p) return;
      this.p = null;
      for (const f of this.wait.values()) f({ error: "The color engine stopped. Try that again." });
      this.wait.clear();
      if (!this.stopping) this.onEvent({ event: "engine_down" });
    };
    p.on("error", down);
    p.on("exit", down);
    return null;
  }
  private line(s: string) {
    let m: any;
    try { m = JSON.parse(s); } catch { return; }
    if (m.event) return this.onEvent(m);
    this.wait.get(m.id)?.(m);
    this.wait.delete(m.id);
  }
  call(cmd: string, args: object): Promise<Reply> {
    if (!this.p) { const problem = this.start(); if (problem) return Promise.resolve({ error: problem }); }
    const id = ++this.id;
    return new Promise((res) => {
      this.wait.set(id, res);
      this.p!.stdin!.write(JSON.stringify({ id, cmd, args }) + "\n");
    });
  }
  /** Closing stdin lets the engine stop FFmpeg and remove its partial file. */
  stop() { this.stopping = true; this.p?.stdin?.end(); }
  /** The installer can't replace files the engine still has open. */
  stopAndWait(ms: number): Promise<void> {
    const p = this.p;
    this.stop();
    if (!p) return Promise.resolve();
    return new Promise((done) => { const t = setTimeout(() => { p.kill(); done(); }, ms); p.once("exit", () => { clearTimeout(t); done(); }); });
  }
}
