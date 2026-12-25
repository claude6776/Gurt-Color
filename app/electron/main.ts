import { app, BrowserWindow, dialog, ipcMain, Menu, session, shell } from "electron";
import { existsSync } from "node:fs";
import { join } from "node:path";
import { Engine } from "./engine";
import { updates } from "./updates";

// GPU drivers vary; a black preview is worse than a slower one, so allow the software fallback.
app.commandLine.appendSwitch("enable-unsafe-swiftshader");
// Nothing here needs the internet, so stop Chromium's own background downloads too.
for (const s of ["disable-component-update", "disable-background-networking", "disable-domain-reliability"]) app.commandLine.appendSwitch(s);
const COMMANDS = new Set(["hello", "list", "open", "frame", "scan", "lut", "thumbs", "reference", "export_lut", "send_resolve", "set_conversion", "clear_conversion", "presets", "export", "cancel"]);
let win: BrowserWindow | null = null;
let exporting = false;

const engine = new Engine((m) => {
  if (m.event === "export") exporting = true;
  if (m.event === "export_end" || m.event === "engine_down") exporting = false;
  if (win && !win.isDestroyed()) win.webContents.send("event", m);
});

const updater = updates((m) => { if (win && !win.isDestroyed()) win.webContents.send("event", m); });

if (!app.requestSingleInstanceLock()) app.quit();
else {
  app.on("second-instance", () => { if (win) { if (win.isMinimized()) win.restore(); win.focus(); } });
  // The only sites this app can reach are GitHub's, for updates.
  app.commandLine.appendSwitch("host-resolver-rules", "MAP * ~NOTFOUND , EXCLUDE github.com , EXCLUDE *.github.com , EXCLUDE *.githubusercontent.com");
  app.whenReady().then(() => {
    session.defaultSession.setSpellCheckerEnabled(false);
    Menu.setApplicationMenu(null);
    win = new BrowserWindow({
      width: 1440, height: 900, minWidth: 980, minHeight: 640, backgroundColor: "#121014", title: "Gurt Color", show: false,
      webPreferences: { preload: join(__dirname, "preload.js"), contextIsolation: true, sandbox: true, nodeIntegration: false, spellcheck: false },
    });
    win.once("ready-to-show", () => win?.show());
    win.webContents.setWindowOpenHandler(() => ({ action: "deny" }));
    win.webContents.on("will-navigate", (e) => e.preventDefault());
    win.on("close", (e) => {
      if (exporting && dialog.showMessageBoxSync(win!, { type: "warning", message: "An export is still running.", detail: "Quitting stops it. Finished clips are kept.", buttons: ["Keep going", "Quit"], defaultId: 0, cancelId: 0 }) === 0) e.preventDefault();
    });
    win.loadFile(join(__dirname, "ui/index.html"));
    win.webContents.once("did-finish-load", () => setTimeout(() => updater.check(false), 3000));
  });
  app.on("window-all-closed", () => app.quit());
  app.on("will-quit", () => engine.stop());
}

ipcMain.handle("engine", (_e, cmd: string, args: object) => {
  if (!COMMANDS.has(cmd)) return { error: "Unknown command." };
  return engine.call(cmd, args);
});
ipcMain.handle("update", async (_e, what: string) => {
  if (what === "check") await updater.check(true);
  if (what === "download") await updater.download();
  if (what === "install" && !exporting) { await engine.stopAndWait(12000); updater.install(); }
});
const VIDEO = ["mp4", "mov", "m4v", "mkv", "avi", "webm", "insv", "mts"], IMAGE = ["jpg", "jpeg", "png", "webp", "bmp", "tif", "tiff"];
ipcMain.handle("pick", async (_e, what: "clips" | "folder" | "image" | "cube") => {
  const r = await dialog.showOpenDialog(win!, {
    clips: { properties: ["openFile" as const, "multiSelections" as const], filters: [{ name: "Footage", extensions: [...VIDEO, ...IMAGE] }] },
    folder: { properties: ["openDirectory" as const, "createDirectory" as const] },
    image: { properties: ["openFile" as const], filters: [{ name: "Reference", extensions: [...IMAGE, ...VIDEO] }] },
    cube: { properties: ["openFile" as const], filters: [{ name: "3D LUT", extensions: ["cube"] }] },
  }[what]);
  return r.canceled ? [] : r.filePaths;
});
ipcMain.handle("save", async (_e, name: string) => {
  const r = await dialog.showSaveDialog(win!, { defaultPath: name.replace(/[<>:"/\\|?*]/g, "_"), filters: [{ name: "3D LUT", extensions: ["cube"] }] });
  return r.canceled ? null : r.filePath;
});
ipcMain.handle("reveal", (_e, path: string) => { if (existsSync(path)) shell.showItemInFolder(path); });
