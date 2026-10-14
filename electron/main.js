/**
 * Electron 主进程：拉起 Python 核心、主窗口、系统托盘、Windows 通知。
 *
 * 与核心握手：核心启动后第一行 stdout 输出 {"port": <int>, "token": "<str>"}。
 */

const { app, BrowserWindow, Tray, Menu, Notification, ipcMain } = require("electron");
const { spawn } = require("node:child_process");
const fs = require("node:fs");
const path = require("node:path");
const readline = require("node:readline");

// ---------- 常量 ----------

const isDev = !app.isPackaged;
const CORE_DIR = path.resolve(__dirname, "..", "core");
const CORE_EXE = path.join(process.resourcesPath || "", "qqbot-core.exe");
// 生产模式：核心的工作目录（config/、data/、plugins/ 均相对 cwd）必须可写，
// 安装目录（Program Files）只读，故指向 userData。
const CORE_CWD = isDev ? CORE_DIR : app.getPath("userData");
const TRAY_ICON = isDev
  ? path.join(__dirname, "resources", "tray.png")
  : path.join(process.resourcesPath, "tray.png");
const DEV_URL = "http://127.0.0.1:5173";

// ---------- 运行状态 ----------

let mainWindow = null;
let tray = null;
let coreProcess = null;
let coreInfo = null; // { port, token }
let isQuitting = false;

// ---------- Python 核心生命周期 ----------

/** 生产模式首次运行：在 userData 下准备工作目录，并释放默认插件。 */
function ensureCoreWorkspace() {
  if (isDev) return;
  for (const dir of ["config", "data", "plugins"]) {
    fs.mkdirSync(path.join(CORE_CWD, dir), { recursive: true });
  }
  // 默认插件（echo/reminder）随安装包发布；用户目录已存在则不覆盖
  const src = path.join(process.resourcesPath, "plugins");
  const dest = path.join(CORE_CWD, "plugins");
  if (fs.existsSync(src) && fs.readdirSync(dest).length === 0) {
    fs.cpSync(src, dest, { recursive: true });
  }
}

function startCore() {
  if (coreProcess) return;
  ensureCoreWorkspace();
  const cmd = isDev ? "python" : CORE_EXE;
  const args = isDev ? ["-m", "qqbot"] : [];
  const options = { cwd: CORE_CWD };

  coreProcess = spawn(cmd, args, options);
  coreProcess.on("error", (err) => {
    notify("核心启动失败", String(err));
    coreProcess = null;
  });
  coreProcess.on("exit", () => {
    coreProcess = null;
    coreInfo = null;
    broadcast("core-exit", {});
    updateTrayMenu();
  });

  // 第一行 stdout 为握手 JSON；解析后广播给渲染进程
  const rl = readline.createInterface({ input: coreProcess.stdout });
  rl.once("line", (line) => {
    rl.close();
    try {
      coreInfo = JSON.parse(line);
    } catch {
      notify("核心握手失败", "无法解析核心输出的端口/token");
      return;
    }
    broadcast("core-ready", coreInfo);
    updateTrayMenu();
  });
  // 核心日志走 stderr，直接透传到主进程控制台便于排查
  coreProcess.stderr.on("data", (chunk) => process.stderr.write(chunk));
}

function stopCore() {
  if (!coreProcess) return;
  const proc = coreProcess;
  coreProcess = null;
  coreInfo = null;
  proc.kill();
  broadcast("core-exit", {});
  updateTrayMenu();
}

// ---------- 窗口 ----------

function createWindow() {
  mainWindow = new BrowserWindow({
    width: 1400,
    height: 900,
    minWidth: 1000,
    minHeight: 700,
    title: "QQBot 桌面管理台",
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

  // 关闭窗口不退出，最小化到托盘
  mainWindow.on("close", (event) => {
    if (!isQuitting) {
      event.preventDefault();
      mainWindow.hide();
    }
  });
  mainWindow.on("closed", () => {
    mainWindow = null;
  });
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
  tray = new Tray(TRAY_ICON);
  tray.setToolTip("QQBot 桌面管理台");
  tray.on("double-click", showWindow);
  updateTrayMenu();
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

function notify(title, body) {
  if (!Notification.isSupported()) return;
  new Notification({ title, body: String(body || "") }).show();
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
// 重启核心：先停后起，握手完成后会自动广播 core-ready
ipcMain.handle("restart-core", () => {
  stopCore();
  startCore();
});
ipcMain.on("core-notify", (_event, payload) => {
  notify(payload?.title || "QQBot", payload?.detail || payload?.body || "");
});
ipcMain.on("minimize-to-tray", () => mainWindow?.hide());
ipcMain.on("quit-app", quitApp);

// ---------- 应用入口 ----------

const gotLock = app.requestSingleInstanceLock();
if (!gotLock) {
  app.quit();
} else {
  app.on("second-instance", showWindow);

  app.whenReady().then(() => {
    startCore();
    createWindow();
    createTray();
  });

  app.on("before-quit", () => {
    isQuitting = true;
    if (coreProcess) {
      coreProcess.kill();
      coreProcess = null;
    }
  });

  // Windows：所有窗口关闭时保持托盘运行，不退出
  app.on("window-all-closed", () => {});
}
