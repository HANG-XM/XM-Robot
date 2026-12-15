const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const preloadPath = path.join(__dirname, "..", "preload.js");
const source = fs.readFileSync(preloadPath, "utf8");

function loadApi({
  filePath = "C:\\temp\\image.png",
  stat = { isFile: () => true, size: 1234 },
} = {}) {
  let api;
  const context = {
    require(name) {
      if (name === "electron") {
        return {
          contextBridge: { exposeInMainWorld: (_key, value) => (api = value) },
          ipcRenderer: {
            invoke: async (channel, payload) => {
              assert.equal(channel, "inspect-dropped-file");
              assert.equal(payload.path, filePath);
              if (!stat) throw new Error("文件不存在");
              return {
                ok: true,
                path: filePath,
                name: payload.name,
                size: stat.size,
                type: payload.type,
              };
            },
          },
          webUtils: { getPathForFile: () => filePath },
        };
      }
      // 沙箱 preload 只允许 electron；任何 node:* 引用都会让 window.qqbot 暴露失败。
      throw new Error(`sandboxed preload cannot require: ${name}`);
    },
  };
  vm.runInNewContext(source, context, { filename: preloadPath });
  return api;
}

const fakeFile = { name: "image.png", type: "image/png" };

test("拖放文件：preload 可在沙箱加载并通过主进程返回路径与大小", async () => {
  const api = loadApi();
  const result = await api.resolveDroppedFile(fakeFile);
  assert.equal(result.ok, true);
  assert.equal(result.path, "C:\\temp\\image.png");
  assert.equal(result.name, "image.png");
  assert.equal(result.size, 1234);
  assert.equal(result.type, "image/png");
});

test("拖放文件：路径缺失或主进程读取异常时返回结构化失败", async () => {
  assert.equal((await loadApi({ filePath: "" }).resolveDroppedFile(fakeFile)).ok, false);
  const failed = await loadApi({ stat: null }).resolveDroppedFile(fakeFile);
  assert.equal(failed.ok, false);
  assert.match(failed.error, /文件不存在/);
});

test("主进程拖放校验：拒绝目录并返回文件元数据", () => {
  const mainSource = fs.readFileSync(path.join(__dirname, "..", "main.js"), "utf8");
  const start = mainSource.indexOf('ipcMain.handle("inspect-dropped-file"');
  assert.ok(start >= 0, "主进程必须注册 inspect-dropped-file");
  const end = mainSource.indexOf("\n});", start) + 4;
  let handler;
  const context = {
    ipcMain: { handle: (_channel, fn) => (handler = fn) },
    path,
    fs: {
      statSync: (filePath) =>
        filePath === "folder"
          ? { isFile: () => false, size: 0 }
          : { isFile: () => true, size: 42 },
    },
  };
  vm.runInNewContext(mainSource.slice(start, end), context);
  assert.deepEqual({ ...handler(null, { path: "folder" }) }, {
    ok: false,
    error: "请拖入单个文件，不支持文件夹",
  });
  assert.deepEqual({ ...handler(null, { path: "image.png", name: "图.png", type: "image/png" }) }, {
    ok: true,
    path: "image.png",
    name: "图.png",
    size: 42,
    type: "image/png",
  });
});
