import { contextBridge, ipcRenderer, webUtils } from "electron";
contextBridge.exposeInMainWorld("gurt", {
  call: (cmd: string, args: object = {}) => ipcRenderer.invoke("engine", cmd, args),
  pick: (what: string) => ipcRenderer.invoke("pick", what),
  save: (name: string) => ipcRenderer.invoke("save", name),
  reveal: (path: string) => ipcRenderer.invoke("reveal", path),
  update: (what: string) => ipcRenderer.invoke("update", what),
  paths: (files: File[]) => files.map((f) => webUtils.getPathForFile(f)).filter(Boolean),
  onEvent: (f: (m: any) => void) => { ipcRenderer.on("event", (_e, m) => f(m)); },
});
