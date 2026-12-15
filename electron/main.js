/**
 * 小梦框架 Electron 主进程：拉起 Python 核心、主窗口、系统托盘、通知。
 *
 * 与核心握手：核心启动后第一行 stdout 输出 {"port": <int>, "token": "<str>"}。
 */

const { app, BrowserWindow, Tray, Menu, Notification, dialog, ipcMain, nativeImage, shell, net } = require("electron");
const { spawn } = require("node:child_process");
const fs = require("node:fs");
const path = require("node:path");
const readline = require("node:readline");

// ---------- 常量 ----------

const APP_NAME = "小梦框架";
const isDev = !app.isPackaged;

// 固定 userData 路径，避免随 productName 漂移（必须在读取 userData 之前设置）
app.setPath("userData", path.join(app.getPath("appData"), "XiaoMengFramework"));

const CORE_DIR = path.resolve(__dirname, "..", "core");
// onedir 产物：resources/qqbot-core/qqbot-core.exe + _internal/；
// onefile 模式下 kill 只能杀掉 bootloader，会遗留持有 QQ 网关连接的子进程（僵尸双进程）
const CORE_EXE = path.join(process.resourcesPath || "", "qqbot-core", "qqbot-core.exe");
// 生产模式：核心的工作目录（config/、data/、plugins/ 均相对 cwd）必须可写，
// 安装目录（Program Files）只读，故指向 userData。
const CORE_CWD = isDev ? CORE_DIR : app.getPath("userData");
const DEV_URL = "http://127.0.0.1:5173";
const CORE_HANDSHAKE_TIMEOUT = 30_000;

const RES_DIR = isDev ? path.join(__dirname, "resources") : process.resourcesPath;
const TRAY_ICONS = {
  ok: path.join(RES_DIR, "tray-ok.png"), // 绿：连接正常
  warn: path.join(RES_DIR, "tray-warn.png"), // 黄：连接中/断开
  error: path.join(RES_DIR, "tray-error.png"), // 红：崩溃/未启动
};

const BOT_STATUS_TEXT = {
  connected: "已连接",
  connecting: "连接中",
  disconnected: "已断开",
  not_configured: "未配置",
};
const BOT_STATUS_INTERVAL_MS = 10_000;

const SETTINGS_PATH = path.join(app.getPath("userData"), "settings.json");

// ---------- 运行状态 ----------

let mainWindow = null;
let tray = null;
let trayState = "error";
let coreProcess = null;
let coreInfo = null; // { port, token }
let isQuitting = false;
let intentionalKill = false; // 用户/程序主动 kill，不计入崩溃
let restarting = false; // restart-core IPC 执行中
let starting = false; // startCore 握手进行中（含崩溃自动重启）
let crashCount = 0;
let lastCrashAt = 0;

// ---------- 设置（settings.json，存 userData） ----------

function loadSettings() {
  try {
    return JSON.parse(fs.readFileSync(SETTINGS_PATH, "utf8"));
  } catch {
    return {};
  }
}

function saveSettings(patch) {
  const data = { ...loadSettings(), ...patch };
  fs.mkdirSync(path.dirname(SETTINGS_PATH), { recursive: true });
  fs.writeFileSync(SETTINGS_PATH, JSON.stringify(data, null, 2), "utf8");
}

/** 关闭行为："tray"(默认) | "quit" | "ask" */
function getCloseAction() {
  const v = loadSettings().close_action;
  return ["tray", "quit", "ask"].includes(v) ? v : "tray";
}

// ---------- Python 核心生命周期 ----------

/** 生产模式首次运行：在 userData 下准备工作目录，并释放默认插件。 */
function ensureCoreWorkspace() {
  if (isDev) return;
  for (const dir of ["config", "data", "plugins"]) {
    fs.mkdirSync(path.join(CORE_CWD, dir), { recursive: true });
  }
  // 默认插件（echo/reminder/group_admin_demo/button_demo）随安装包发布。
  // 逐个插件目录补齐「用户目录里还不存在的」：老版本升级后新内置插件也能到位，
  // 同时不覆盖用户已改过的同名插件。
  const src = path.join(process.resourcesPath, "plugins");
  const dest = path.join(CORE_CWD, "plugins");
  if (!fs.existsSync(src)) return;
  for (const name of fs.readdirSync(src)) {
    const from = path.join(src, name);
    const to = path.join(dest, name);
    try {
      if (!fs.statSync(from).isDirectory()) continue;
      if (fs.existsSync(to)) continue;
      fs.cpSync(from, to, { recursive: true });
    } catch (err) {
      console.warn(`[core] 释放内置插件 ${name} 失败：${err}`);
    }
  }
}

/**
 * 杀死核心进程树并确认退出。
 * Windows 用 taskkill /T /F（onefile 时代 kill() 只杀 bootloader 会遗留子进程，
 * onedir 下同样按进程树处理最稳妥）；杀完轮询 tasklist 确认 PID 消失（最长 5 秒）。
 */
function killCore() {
  if (!coreProcess) return Promise.resolve();
  const pid = coreProcess.pid;
  coreProcess = null;
  coreInfo = null;

  if (process.platform !== "win32") {
    try {
      process.kill(pid, "SIGTERM");
    } catch {
      // 进程已不存在
    }
    return Promise.resolve();
  }

  spawn("taskkill", ["/pid", String(pid), "/T", "/F"], { stdio: "ignore" });
  const deadline = Date.now() + 5000;
  const pidAlive = () =>
    new Promise((resolve) => {
      const check = spawn("tasklist", ["/FI", `PID eq ${pid}`, "/FO", "CSV", "/NH"]);
      let out = "";
      check.stdout?.on("data", (d) => (out += d));
      check.once("exit", () => resolve(out.includes(String(pid))));
      check.once("error", () => resolve(false));
    });
  return (async () => {
    while (Date.now() < deadline && (await pidAlive())) {
      await new Promise((r) => setTimeout(r, 250));
    }
  })();
}

/** 生产模式启动前清理上次异常残留的孤儿核心进程（如强杀 Electron 后遗留）。 */
async function cleanupOrphanCores() {
  if (process.platform !== "win32") return;
  const exeName = path.basename(CORE_EXE);
  const list = await new Promise((resolve) => {
    const t = spawn("tasklist", ["/FI", `IMAGENAME eq ${exeName}`, "/FO", "CSV", "/NH"]);
    let out = "";
    t.stdout?.on("data", (d) => (out += d));
    t.once("exit", () => resolve(out));
    t.once("error", () => resolve(""));
  });
  const orphans = list.split("\n").filter((l) => l.includes(exeName)).length;
  if (orphans === 0) return;
  console.log(`[main] 检测到 ${orphans} 个残留核心进程（${exeName}），清理中...`);
  await new Promise((resolve) => {
    const k = spawn("taskkill", ["/IM", exeName, "/F"], { stdio: "ignore" });
    k.once("exit", resolve);
    k.once("error", resolve);
  });
}

/**
 * 启动核心并等待握手。
 * 返回 Promise<{ok:true, port, token} | {ok:false, error}>，30 秒未握手视为失败。
 */
function startCore() {
  if (coreProcess) return Promise.resolve({ ok: true, ...coreInfo });
  starting = true;
  ensureCoreWorkspace();
  const cmd = isDev ? "python" : CORE_EXE;
  const args = isDev ? ["-m", "qqbot"] : [];
  // 版本注入：唯一权威是 package.json（app.getVersion()）。打包后核心读不到自己的
  // dist-info（PyInstaller 只带第三方库的），关于页会显示 unknown；用环境变量把
  // 版本传过去，Python 侧不再存第二份版本常量。
  const options = {
    cwd: CORE_CWD,
    env: { ...process.env, QQBOT_APP_VERSION: app.getVersion() },
  };

  setTrayState("warn");
  coreProcess = spawn(cmd, args, options);

  const handshake = new Promise((resolve) => {
    let settled = false;
    const done = (result) => {
      if (settled) return;
      settled = true;
      starting = false;
      clearTimeout(timer);
      resolve(result);
    };
    const timer = setTimeout(() => {
      done({ ok: false, error: "重启超时：30 秒未收到核心握手" });
    }, CORE_HANDSHAKE_TIMEOUT);

    coreProcess.on("error", (err) => {
      notify("critical", APP_NAME, `核心启动失败：${err}`);
      coreProcess = null;
      coreInfo = null;
      setTrayState("error");
      updateTrayMenu();
      done({ ok: false, error: String(err) });
    });

    // 第一行 stdout 为握手 JSON；解析后广播给渲染进程
    const rl = readline.createInterface({ input: coreProcess.stdout });
    rl.once("line", (line) => {
      rl.close();
      try {
        coreInfo = JSON.parse(line);
      } catch {
        notify("critical", APP_NAME, "核心握手失败：无法解析核心输出的端口/token");
        done({ ok: false, error: "无法解析核心握手信息" });
        return;
      }
      broadcast("core-ready", coreInfo);
      updateTrayMenu();
      pollBotStatus(coreInfo);
      done({ ok: true, ...coreInfo });
    });
  });

  coreProcess.on("exit", (code) => onCoreExit(code));
  // 核心日志走 stderr，直接透传到主进程控制台便于排查
  coreProcess.stderr.on("data", (chunk) => process.stderr.write(chunk));
  updateTrayMenu();
  return handshake;
}

/** 停止核心：按进程树杀死并确认退出（killCore 内部轮询，最长 5 秒）。 */
async function stopCore() {
  if (!coreProcess) return;
  intentionalKill = true;
  await killCore();
}

/** 核心进程退出：区分主动 kill / 退出中 / 崩溃。 */
function onCoreExit(code) {
  coreProcess = null;
  coreInfo = null;
  broadcast("core-exit", {});
  updateTrayMenu();

  if (isQuitting || intentionalKill) {
    intentionalKill = false;
    if (!isQuitting) setTrayState("error");
    return;
  }
  if (code !== 0) {
    handleCrash(code);
  } else {
    setTrayState("error");
  }
}

/** 崩溃处理：1 分钟内前 2 次自动重启，第 3 次停止并通知。 */
function handleCrash(code) {
  const now = Date.now();
  if (now - lastCrashAt > 60_000) crashCount = 0;
  lastCrashAt = now;
  crashCount += 1;
  setTrayState("error");
  console.error(`[main] 核心进程崩溃（code=${code}），1 分钟内第 ${crashCount} 次`);

  if (crashCount <= 2 && !restarting && !starting) {
    startCore(); // 自动重启，握手成功后自行广播 core-ready
  } else if (crashCount > 2) {
    notify("critical", APP_NAME, "核心连续崩溃，请检查配置");
  }
}

/** 常驻状态轮询：托盘颜色与提示跟随 /api/status 的真实 bot 状态，直到核心停止/重启。 */
async function pollBotStatus(info) {
  while (coreInfo === info) {
    try {
      const res = await fetch(`http://127.0.0.1:${info.port}/api/status`, {
        headers: { Authorization: `Bearer ${info.token}` },
      });
      const data = await res.json();
      const text = BOT_STATUS_TEXT[data.bot] || data.bot || "未知";
      setTrayState(data.bot === "connected" ? "ok" : "warn", text);
    } catch {
      // 核心不可达：保持当前状态，下一轮再试
    }
    await new Promise((r) => setTimeout(r, BOT_STATUS_INTERVAL_MS));
  }
}

// ---------- 窗口 ----------

function createWindow() {
  mainWindow = new BrowserWindow({
    width: 1400,
    height: 900,
    minWidth: 1000,
    minHeight: 700,
    title: APP_NAME,
    autoHideMenuBar: true,
    webPreferences: {
      preload: path.join(__dirname, "preload.js"),
      contextIsolation: true,
      nodeIntegration: false,
    },
  });

  if (isDev) {
    mainWindow.loadURL(DEV_URL);
  } else {
    mainWindow.loadFile(path.join(__dirname, "renderer", "dist", "index.html"));
  }

  // 任何 target="_blank" / window.open 一律交给系统浏览器，不在应用内开裸窗口
  // （裸窗口没有工具栏、下载没处理，用户看到的就是「点了没反应」）
  mainWindow.webContents.setWindowOpenHandler(({ url }) => {
    if (/^https?:\/\//i.test(url)) shell.openExternal(url);
    return { action: "deny" };
  });

  mainWindow.on("close", (event) => {
    if (isQuitting) return;
    const action = getCloseAction();
    if (action === "tray") {
      event.preventDefault();
      mainWindow.hide();
    } else if (action === "ask") {
      event.preventDefault();
      askCloseAction();
    }
    // action === "quit"：放行关闭，并标记退出（window-all-closed 中据此真正退出）
    if (action === "quit") {
      isQuitting = true;
    }
  });
  mainWindow.on("closed", () => {
    mainWindow = null;
  });
}

/** 关闭行为为 "ask" 时弹原生对话框，支持"记住我的选择"。 */
async function askCloseAction() {
  if (!mainWindow) return;
  const { response, checkboxChecked } = await dialog.showMessageBox(mainWindow, {
    type: "question",
    buttons: ["最小化到托盘", "退出", "取消"],
    defaultId: 0,
    cancelId: 2,
    title: APP_NAME,
    message: "关闭小梦框架窗口？",
    detail: "最小化到托盘后核心将继续运行；退出将同时停止核心。",
    checkboxLabel: "记住我的选择",
    checkboxChecked: false,
    noLink: true,
  });
  if (response === 0) {
    if (checkboxChecked) saveSettings({ close_action: "tray" });
    mainWindow.hide();
  } else if (response === 1) {
    if (checkboxChecked) saveSettings({ close_action: "quit" });
    quitApp();
  }
  // response === 2：取消，什么都不做
}

function showWindow() {
  if (!mainWindow) {
    createWindow();
    return;
  }
  mainWindow.show();
  mainWindow.focus();
}

// ---------- 托盘 ----------

function createTray() {
  tray = new Tray(nativeImage.createFromPath(TRAY_ICONS[trayState]));
  tray.setToolTip(APP_NAME);
  tray.on("double-click", showWindow);
  updateTrayMenu();
}

function setTrayState(state, label) {
  trayState = state;
  if (tray) {
    tray.setImage(nativeImage.createFromPath(TRAY_ICONS[state]));
    tray.setToolTip(label ? `${APP_NAME} · ${label}` : APP_NAME);
  }
}

function updateTrayMenu() {
  if (!tray) return;
  const running = coreProcess !== null;
  const menu = Menu.buildFromTemplate([
    { label: "显示主窗口", click: showWindow },
    {
      label: running ? "停止 Bot" : "启动 Bot",
      click: () => (running ? stopCore() : startCore()),
    },
    { type: "separator" },
    { label: "退出", click: quitApp },
  ]);
  tray.setContextMenu(menu);
}

// ---------- 通知 ----------

// 同类 critical 通知 5 分钟内只弹一次
const CRITICAL_DEDUP_MS = 5 * 60 * 1000;
const lastCriticalAt = new Map();

/**
 * 通知分级：
 * - critical：弹 Windows 系统通知（同类 5 分钟去重）
 * - warn / info：仅广播给渲染进程 UI 内提示
 */
function notify(level, title, body) {
  const payload = { level, title, body: String(body || "") };
  if (level === "critical") {
    const now = Date.now();
    if (now - (lastCriticalAt.get(title) || 0) < CRITICAL_DEDUP_MS) return;
    lastCriticalAt.set(title, now);
    if (Notification.isSupported()) {
      new Notification({ title, body: payload.body }).show();
    }
  }
  broadcast("notify", payload);
}

function broadcast(channel, payload) {
  if (mainWindow && !mainWindow.isDestroyed()) {
    mainWindow.webContents.send(channel, payload);
  }
}

// ---------- 退出 ----------

function quitApp() {
  isQuitting = true;
  app.quit();
}

// ---------- IPC ----------

ipcMain.handle("get-core-info", () => coreInfo);

/** 重启核心：按进程树杀掉旧核心并确认退出后重新 spawn；重启/启动期间防连点。 */
ipcMain.handle("restart-core", async () => {
  if (restarting || starting) return { busy: true };
  restarting = true;
  try {
    await stopCore();
    return await startCore();
  } finally {
    restarting = false;
  }
});

ipcMain.handle("get-close-action", () => getCloseAction());
ipcMain.handle("set-close-action", (_e, value) => {
  if (!["tray", "quit", "ask"].includes(value)) return { ok: false, error: "非法的关闭行为" };
  saveSettings({ close_action: value });
  return { ok: true };
});

ipcMain.on("core-notify", (_event, payload) => {
  notify(payload?.level || "warn", payload?.title || APP_NAME, payload?.detail || payload?.body || "");
});
ipcMain.on("quit-app", quitApp);

// ---------- 配置导入导出 / userData ----------

/** 核心未就绪（无握手信息）时返回错误，避免拿着空 token 打请求。 */
function coreNotReady() {
  return { ok: false, error: "核心未就绪" };
}

/** 导出配置：弹保存对话框，从核心拉取 TOML 文本写入所选路径。 */
ipcMain.handle("export-config", async () => {
  if (!coreInfo) return coreNotReady();
  const win = BrowserWindow.getFocusedWindow() || mainWindow;
  const { canceled, filePath } = await dialog.showSaveDialog(win, {
    title: "导出配置",
    defaultPath: "config.toml",
    filters: [{ name: "TOML 配置", extensions: ["toml"] }],
  });
  if (canceled || !filePath) return { ok: false, cancelled: true };
  try {
    const res = await fetch(`http://127.0.0.1:${coreInfo.port}/api/config/export`, {
      headers: { Authorization: `Bearer ${coreInfo.token}` },
    });
    if (!res.ok) return { ok: false, error: `核心返回 ${res.status}` };
    const content = await res.text();
    fs.writeFileSync(filePath, content, "utf8");
    return { ok: true, path: filePath };
  } catch (err) {
    return { ok: false, error: String(err) };
  }
});

/** 导入配置：弹打开对话框读取 TOML，POST 到核心校验并覆盖。 */
ipcMain.handle("import-config", async () => {
  if (!coreInfo) return coreNotReady();
  const win = BrowserWindow.getFocusedWindow() || mainWindow;
  const { canceled, filePaths } = await dialog.showOpenDialog(win, {
    title: "导入配置",
    filters: [{ name: "TOML 配置", extensions: ["toml"] }],
    properties: ["openFile"],
  });
  if (canceled || filePaths.length === 0) return { ok: false, cancelled: true };
  try {
    const content = fs.readFileSync(filePaths[0], "utf8");
    const res = await fetch(`http://127.0.0.1:${coreInfo.port}/api/config/import`, {
      method: "POST",
      headers: {
        Authorization: `Bearer ${coreInfo.token}`,
        "Content-Type": "application/json",
      },
      body: JSON.stringify({ content }),
    });
    return await res.json(); // 透传核心响应：{ok:true,need_restart:true} 或 {ok:false,error}
  } catch (err) {
    return { ok: false, error: String(err) };
  }
});

/**
 * 选择要随主动消息发送的本地图片/文件。
 *
 * 返回**绝对路径**而不是文件内容：核心是本机进程，自己读文件走分片上传，
 * 经渲染进程转一道 base64 只会把大文件撑爆内存。
 */
ipcMain.handle("pick-media-file", async () => {
  const win = BrowserWindow.getFocusedWindow() || mainWindow;
  const { canceled, filePaths } = await dialog.showOpenDialog(win, {
    title: "选择要发送的图片或文件",
    properties: ["openFile"],
    filters: [
      { name: "图片", extensions: ["png", "jpg", "jpeg", "gif", "webp", "bmp"] },
      { name: "所有文件", extensions: ["*"] },
    ],
  });
  if (canceled || filePaths.length === 0) return { ok: false, cancelled: true };
  const filePath = filePaths[0];
  let size = 0;
  try {
    size = fs.statSync(filePath).size;
  } catch (err) {
    return { ok: false, error: String(err) };
  }
  return { ok: true, path: filePath, name: path.basename(filePath), size };
});

/**
 * 校验拖放文件。路径由 preload 的 webUtils 提供，文件系统操作留在主进程，
 * 避免沙箱 preload 引用 node:fs 导致 window.qqbot 整体暴露失败。
 */
ipcMain.handle("inspect-dropped-file", (_event, payload) => {
  const filePath = payload?.path;
  if (typeof filePath !== "string" || !filePath) {
    return { ok: false, error: "无法读取本地文件路径" };
  }
  try {
    const stat = fs.statSync(filePath);
    if (!stat.isFile()) return { ok: false, error: "请拖入单个文件，不支持文件夹" };
    return {
      ok: true,
      path: filePath,
      name: typeof payload.name === "string" ? payload.name : path.basename(filePath),
      size: stat.size,
      type: typeof payload.type === "string" ? payload.type : "",
    };
  } catch (err) {
    return { ok: false, error: String(err) };
  }
});

/** 打开 userData 目录（配置、日志、数据所在目录）。 */
ipcMain.handle("open-userdata", async () => {
  const result = await shell.openPath(app.getPath("userData"));
  // openPath 返回空串表示成功，否则为错误信息
  return result ? { ok: false, error: result } : { ok: true };
});

/**
 * 用系统默认浏览器 / 播放器打开链接（消息流的图片原图、视频、文件）。
 *
 * 为什么不在应用内开窗口：内嵌窗口打开 QQ 的多媒体地址只能看到图，
 * mp4 播放和文件下载都要另配；系统浏览器直接什么都对。顺带避开
 * 「file:// 页面 Referer 被图床拒绝」那类只在打包后才出现的问题。
 *
 * 只放行 http/https：渲染进程拿到的 url 来自消息内容（外部输入），
 * 不能让它有机会触发 file:// 之类本地协议。
 */
ipcMain.handle("open-external", async (_e, url) => {
  if (typeof url !== "string" || !/^https?:\/\//i.test(url.trim())) {
    return { ok: false, error: "只允许打开 http/https 链接" };
  }
  try {
    await shell.openExternal(url.trim());
    return { ok: true };
  } catch (err) {
    return { ok: false, error: String(err) };
  }
});

// ---------- 语音解码（QQ SILK → WAV） ----------
// 实现放在 voice.js：那里不依赖 Electron，白名单这类安全边界才能单测。
// 这里只负责把 Electron 的网络栈和 IPC 接上去。
const { createVoiceService } = require("./voice");
const voiceService = createVoiceService({ fetchImpl: (url, init) => net.fetch(url, init) });
ipcMain.handle("voice-to-wav", (_e, payload) => voiceService.handle(payload));

// ---------- 应用入口 ----------

const gotLock = app.requestSingleInstanceLock();
if (!gotLock) {
  app.quit();
} else {
  app.on("second-instance", showWindow);

  app.whenReady().then(async () => {
    // 仅生产模式清理孤儿核心：开发模式核心为 python.exe，进程名不同
    if (!isDev) await cleanupOrphanCores();
    startCore();
    createWindow();
    createTray();
  });

  app.on("before-quit", (event) => {
    isQuitting = true;
    if (!coreProcess) return;
    // 先按进程树杀掉核心并确认退出，再真正退出应用，避免遗留孤儿核心
    event.preventDefault();
    killCore().finally(() => app.quit());
  });

  // Windows：窗口关闭后保持托盘运行；仅在用户选择退出（isQuitting）时真正退出
  app.on("window-all-closed", () => {
    if (isQuitting) app.quit();
  });
}
