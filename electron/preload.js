/**
 * preload：以 contextBridge 向渲染进程暴露最小 IPC 能力。
 */

// Electron 默认启用 preload 沙箱：这里只能 require("electron")，不能 require node:fs，
// 否则整个 preload 会在暴露 window.qqbot 之前抛错。
const { contextBridge, ipcRenderer, webUtils } = require("electron");

contextBridge.exposeInMainWorld("qqbot", {
  /** 获取核心握手信息 { port, token }；未就绪时为 null */
  getCoreInfo: () => ipcRenderer.invoke("get-core-info"),
  /** 核心就绪回调（核心每次启动/重启后触发）；返回 off 函数用于注销 */
  onCoreReady: (cb) => {
    const listener = (_e, info) => cb(info);
    ipcRenderer.on("core-ready", listener);
    return () => ipcRenderer.removeListener("core-ready", listener);
  },
  /** 核心进程退出回调（重启间隙广播）；返回 off 函数用于注销 */
  onCoreExit: (cb) => {
    const listener = (_e, payload) => cb(payload);
    ipcRenderer.on("core-exit", listener);
    return () => ipcRenderer.removeListener("core-exit", listener);
  },
  /** 主进程通知回调（含分级：payload = { level, title, body }）；返回 off 函数用于注销 */
  onNotification: (cb) => {
    const listener = (_e, payload) => cb(payload);
    ipcRenderer.on("notify", listener);
    return () => ipcRenderer.removeListener("notify", listener);
  },
  /** 渲染进程请求主进程转发通知（critical 弹系统通知，其余 UI 内提示） */
  sendNotify: (payload) => ipcRenderer.send("core-notify", payload),
  /** 重启核心；重启期间重复调用返回 { busy: true } */
  restartCore: () => ipcRenderer.invoke("restart-core"),
  /** 读取关闭行为："tray" | "quit" | "ask" */
  getCloseAction: () => ipcRenderer.invoke("get-close-action"),
  /** 设置关闭行为 */
  setCloseAction: (value) => ipcRenderer.invoke("set-close-action", value),
  /** 退出应用（同时终止 Python 核心） */
  quit: () => ipcRenderer.send("quit-app"),
  /** 导出配置：弹保存对话框，从核心拉取并写入所选路径 */
  exportConfig: () => ipcRenderer.invoke("export-config"),
  /** 导入配置：弹打开对话框，POST 到核心校验并覆盖 */
  importConfig: () => ipcRenderer.invoke("import-config"),
  /** 在资源管理器中打开 userData 目录 */
  openUserData: () => ipcRenderer.invoke("open-userdata"),
  /** 选择要发送的图片/文件：返回 { ok, path, name, size } 或 { ok:false, cancelled:true } */
  pickMediaFile: () => ipcRenderer.invoke("pick-media-file"),
  /**
   * 解析拖放文件的本地绝对路径。路径只在主进程/preload 边界出现，
   * 渲染进程不直接依赖已废弃的 File.path，也不读取文件内容。
   */
  resolveDroppedFile: async (file) => {
    try {
      if (!file || typeof file.name !== "string") {
        return { ok: false, error: "未收到有效文件" };
      }
      const filePath = webUtils.getPathForFile(file);
      if (!filePath) return { ok: false, error: "无法读取本地文件路径" };
      // 文件系统访问只在主进程完成；沙箱 preload 不直接读取文件内容。
      return await ipcRenderer.invoke("inspect-dropped-file", {
        path: filePath,
        name: file.name,
        type: file.type || "",
      });
    } catch (err) {
      return { ok: false, error: err?.message || "读取拖放文件失败" };
    }
  },
  /**
   * 用系统默认浏览器/播放器打开链接（消息流里的图片原图、视频、文件）。
   * 只接受 http/https；返回 { ok } 或 { ok:false, error }。
   */
  openExternal: (url) => ipcRenderer.invoke("open-external", url),
  /**
   * 把 QQ 语音（SILK）解成 WAV 给 <audio> 播。
   * 传 { url }，返回 { ok:true, wav: Uint8Array, durationMs } 或 { ok:false, error }。
   * 解码在主进程完成：SILK 解码器是 wasm，渲染进程在 file:// 下加载不了它。
   */
  decodeVoice: (payload) => ipcRenderer.invoke("voice-to-wav", payload),
});
