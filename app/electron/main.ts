import { app, BrowserWindow, clipboard, dialog, ipcMain, Menu, protocol, session, shell } from "electron";
import { createReadStream, existsSync, statSync } from "node:fs";
import { basename, join } from "node:path";
import { Readable } from "node:stream";
import { Engine } from "./engine";
import { updates } from "./updates";

// GPU drivers vary; a black preview is worse than a slower one, so allow the software fallback.
app.commandLine.appendSwitch("enable-unsafe-swiftshader");
// The only sites this app can reach are GitHub's, for updates. Stop Chromium's own background downloads too.
for (const s of ["disable-component-update", "disable-background-networking", "disable-domain-reliability"]) app.commandLine.appendSwitch(s);
app.commandLine.appendSwitch("host-resolver-rules", "MAP * ~NOTFOUND , EXCLUDE github.com , EXCLUDE *.github.com , EXCLUDE *.githubusercontent.com");
protocol.registerSchemesAsPrivileged([{ scheme: "gurt-play", privileges: { standard: true, secure: true, supportFetchAPI: true, stream: true, corsEnabled: true } }]);

const COMMANDS = new Set(["hello", "bye", "diagnostics", "list", "meta", "open", "frame", "scan", "lut", "thumbs", "reference", "scan_all", "stop_scan", "direct", "look_add", "look_change", "look_import", "look_export",
  "project_save", "project_open", "autosave", "relink", "find_lut", "set_conversion", "clear_conversion", "export_lut", "send_resolve", "proxy", "stop_proxy", "export", "cancel",
  "cubes", "raster", "still", "apply_look", "subjects", "outline", "track", "horizon", "track_get", "scenes", "stop_job", "span", "check", "storage", "storage_set", "storage_clear", "reference_clip"]);
const dataDir = process.env.GURT_DATA || join(app.getPath("appData"), "Gurt Color");
let win: BrowserWindow | null = null;
let exporting = false, leaving = false;
let copies = join(dataDir, "cache", "proxy"); // the person can move playback copies to another drive
const tell = (m: object) => { if (win && !win.isDestroyed()) win.webContents.send("event", m); };

const engine = new Engine((m) => {
  if (m.event === "proxy_dir") { copies = String(m.dir); return; }
  if (m.event === "export") exporting = true;
  if (m.event === "export_end" || m.event === "engine_down") exporting = false;
  tell(m);
});
const updater = updates(tell);

/** Serves playback copies, and only those, with the byte ranges a video player needs to seek. */
function playback(req: Request): Response {
  const name = basename(decodeURIComponent(new URL(req.url).pathname));
  const file = join(copies, name);
  if (!/^[0-9a-f]{20}-\d{3,4}\.mp4$/.test(name) || !existsSync(file)) return new Response(null, { status: 404 });
  const size = statSync(file).size, m = /bytes=(\d+)-(\d*)/.exec(req.headers.get("range") ?? "");
  const from = m ? +m[1] : 0, to = m && m[2] ? Math.min(+m[2], size - 1) : size - 1;
  if (from > to) return new Response(null, { status: 416 });
  const head: Record<string, string> = { "Content-Type": "video/mp4", "Accept-Ranges": "bytes", "Content-Length": String(to - from + 1), "Access-Control-Allow-Origin": "*" };
  if (m) head["Content-Range"] = `bytes ${from}-${to}/${size}`;
  return new Response(Readable.toWeb(createReadStream(file, { start: from, end: to })) as any, { status: m ? 206 : 200, headers: head });
}

if (!app.requestSingleInstanceLock()) app.quit();
else {
  app.on("second-instance", () => { if (win) { if (win.isMinimized()) win.restore(); win.focus(); } });
  app.whenReady().then(() => {
    session.defaultSession.setSpellCheckerEnabled(false);
    protocol.handle("gurt-play", playback);
    Menu.setApplicationMenu(null);
    win = new BrowserWindow({
      width: 1520, height: 940, minWidth: 1100, minHeight: 680, backgroundColor: "#121014", title: "Gurt Color", show: false,
      webPreferences: { preload: join(__dirname, "preload.js"), contextIsolation: true, sandbox: true, nodeIntegration: false, spellcheck: false },
    });
    win.once("ready-to-show", () => win?.show());
    win.webContents.setWindowOpenHandler(() => ({ action: "deny" }));
    win.webContents.on("will-navigate", (e) => e.preventDefault());
    win.webContents.on("render-process-gone", (_e, d) => { console.error("window crashed:", d.reason); if (d.reason !== "clean-exit") win?.webContents.reload(); });
    win.on("close", (e) => {
      if (exporting && dialog.showMessageBoxSync(win!, { type: "warning", message: "An export is still running.", detail: "Quitting stops it. Finished clips are kept.", buttons: ["Keep going", "Quit"], defaultId: 0, cancelId: 0 }) === 0) return e.preventDefault();
      if (!leaving) { // let the page save its last changes, then mark a clean exit
        leaving = true;
        e.preventDefault();
        tell({ event: "leaving" });
        setTimeout(() => engine.call("bye", {}).finally(() => win?.close()), 250);
        setTimeout(() => win?.destroy(), 3000);
      }
    });
    win.loadFile(join(__dirname, "ui/index.html"));
    win.webContents.once("did-finish-load", () => setTimeout(() => updater.check(false), 3000));
  });
  app.on("window-all-closed", () => app.quit());
  app.on("will-quit", () => engine.stop());
}

ipcMain.handle("engine", (_e, cmd: string, args: object) => (COMMANDS.has(cmd) ? engine.call(cmd, args) : { error: "Unknown command." }));
ipcMain.handle("update", async (_e, what: string) => {
  if (what === "check") await updater.check(true);
  if (what === "download") await updater.download();
  if (what === "install" && !exporting) { leaving = true; await engine.call("bye", {}); await engine.stopAndWait(12000); updater.install(); }
});
const VIDEO = ["mp4", "mov", "m4v", "mkv", "avi", "webm", "insv", "mts"], IMAGE = ["jpg", "jpeg", "png", "webp", "bmp", "tif", "tiff"];
const one = ["openFile" as const], KINDS = {
  clips: { properties: ["openFile" as const, "multiSelections" as const], filters: [{ name: "Footage", extensions: [...VIDEO, ...IMAGE] }] },
  folder: { properties: ["openDirectory" as const, "createDirectory" as const] },
  image: { properties: one, filters: [{ name: "Reference", extensions: [...IMAGE, ...VIDEO] }] },
  cube: { properties: one, filters: [{ name: "3D LUT", extensions: ["cube"] }] },
  look: { properties: one, filters: [{ name: "Look or 3D LUT", extensions: ["gurtlook", "cube"] }] },
  project: { properties: one, filters: [{ name: "Gurt Color project", extensions: ["gurtcolor"] }] },
};
ipcMain.handle("pick", async (_e, what: keyof typeof KINDS) => { const r = await dialog.showOpenDialog(win!, KINDS[what]); return r.canceled ? [] : r.filePaths; });
const SAVE = { cube: "3D LUT", gurtlook: "Gurt Color look", gurtcolor: "Gurt Color project" };
ipcMain.handle("save", async (_e, name: string, ext: keyof typeof SAVE) => {
  const r = await dialog.showSaveDialog(win!, { defaultPath: name.replace(/[<>:"/\\|?*]/g, "_"), filters: [{ name: SAVE[ext], extensions: [ext] }] });
  return r.canceled ? null : r.filePath;
});
ipcMain.handle("ask", (_e, message: string, detail: string, yes: string) => dialog.showMessageBoxSync(win!, { type: "question", message, detail, buttons: [yes, "Cancel"], defaultId: 0, cancelId: 1 }) === 0);
ipcMain.handle("reveal", (_e, path: string) => { if (existsSync(path)) shell.showItemInFolder(path); });
ipcMain.handle("copy", (_e, text: string) => clipboard.writeText(String(text)));
