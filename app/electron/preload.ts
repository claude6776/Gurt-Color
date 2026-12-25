import { contextBridge, ipcRenderer, webUtils } from "electron";
const go = (name: string) => (...a: unknown[]) => ipcRenderer.invoke(name, ...a);
contextBridge.exposeInMainWorld("gurt", {
  call: (cmd: string, args: object = {}) => ipcRenderer.invoke("engine", cmd, args),
  pick: go("pick"), save: go("save"), ask: go("ask"), reveal: go("reveal"), copy: go("copy"), update: go("update"),
  paths: (files: File[]) => files.map((f) => webUtils.getPathForFile(f)).filter(Boolean),
  onEvent: (f: (m: any) => void) => { ipcRenderer.on("event", (_e, m) => f(m)); },
});
