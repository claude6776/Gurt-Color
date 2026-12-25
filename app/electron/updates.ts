import { app } from "electron";
import { autoUpdater } from "electron-updater";

type Send = (m: object) => void;
/** Checks this project's GitHub releases. Downloads and installs only when the user clicks. */
export function updates(send: Send) {
  const tell = (state: string, more: object = {}) => send({ event: "update", state, ...more });
  let asked = false;
  autoUpdater.autoDownload = false;
  autoUpdater.autoInstallOnAppQuit = false;
  autoUpdater.on("update-available", (i) => tell("available", { version: i.version }));
  autoUpdater.on("update-not-available", () => tell("current"));
  autoUpdater.on("download-progress", (p) => tell("downloading", { percent: Math.round(p.percent) }));
  autoUpdater.on("update-downloaded", (i) => tell("ready", { version: i.version }));
  autoUpdater.on("error", (e) => { console.error("update:", e.message); tell(asked ? "failed" : "idle"); }); // being offline at startup isn't news
  return {
    async check(byUser: boolean) {
      asked = byUser;
      if (!app.isPackaged) return tell(byUser ? "current" : "idle");
      if (byUser) tell("checking");
      try { await autoUpdater.checkForUpdates(); } catch { /* reported by the error event */ }
    },
    async download() { asked = true; tell("downloading", { percent: 0 }); try { await autoUpdater.downloadUpdate(); } catch { /* same */ } },
    install() { autoUpdater.quitAndInstall(true, true); },
  };
}
