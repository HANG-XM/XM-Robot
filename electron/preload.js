/**
 * preload：以 contextBridge 向渲染进程暴露最小 IPC 能力。
 */

const { contextBridge, ipcRenderer } = require("electron");

contextBridge.exposeInMainWorld("qqbot", {
  /** 获取核心握手信息 { port, token }；未就绪时为 null */
  getCoreInfo: () => ipcRenderer.invoke("get-core-info"),
  /** 核心就绪回调（核心每次启动/重启后触发） */
  onCoreReady: (cb) => ipcRenderer.on("core-ready", (_e, info) => cb(info)),
  /** 主进程通知回调（预留：主->渲染方向通知） */
  onNotification: (cb) => ipcRenderer.on("notify", (_e, payload) => cb(payload)),
  /** 渲染进程请求主进程弹 Windows 通知 */
  sendNotify: (payload) => ipcRenderer.send("core-notify", payload),
  /** 最小化到托盘 */
  minimizeToTray: () => ipcRenderer.send("minimize-to-tray"),
  /** 重启核心（配置变更后由引导页/设置页触发） */
  restartCore: () => ipcRenderer.invoke("restart-core"),
  /** 退出应用（同时终止 Python 核心） */
  quit: () => ipcRenderer.send("quit-app"),
});
