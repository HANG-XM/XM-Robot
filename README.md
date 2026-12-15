# 小梦框架 · XM Robot

小梦框架是一个面向 QQ 机器人的桌面工作台，由 **Python 核心 + Electron 桌面端 + 可扩展插件系统** 组成。它把消息处理、插件管理、运行监控、日志检索和敏感操作审计集中在一个界面中，适合个人机器人与小型社群自动化场景。

> 当前版本：**0.3.32**
>
> 桌面端：Electron · Vue 3 · Naive UI
>
> 核心端：Python 3.11+ · FastAPI · QQ BotPy v2

## 功能概览

### 桌面工作台

- 现代化深浅色主题、分组导航与窄窗口自适应布局
- 仪表盘展示机器人连接状态、消息趋势、主动额度与数据洞察
- 实时消息流、历史检索、CSV 导出与附件预览
- 运行日志过滤、正逆序查看与导出
- 操作记录审计，敏感操作可追溯
- 首次运行分步引导与配置保存反馈

### 消息与群管理

- 文本、图片、文件、语音与图文卡片消息
- 群聊/单聊、被动回复、私聊回复与消息撤回
- 群成员列表、详情、禁言与批量移除
- 黑名单、命令统计、定时任务与主动消息
- 消息昵称、头像与附件落库展示

### 插件系统

- 单文件与多文件插件包
- 命令、事件钩子与定时任务
- 权限声明与插件启停生命周期
- 扫描新插件、热重载与状态持久化
- Schema 驱动的配置表单，支持分组、折叠、小组双列与差异覆盖
- 内置 `echo`、`reminder`、`group_admin_demo`、`button_demo`、`ai_reply`、`status_card` 等插件

## 安装

### Windows 桌面版

前往 [Releases](https://github.com/HANG-XM/XM-Robot/releases) 下载最新安装包：

```text
小梦框架 Setup 0.3.32.exe
```

安装后可创建桌面快捷方式。首次启动时，在引导页填写 QQ 机器人凭证并测试连接。

### 从源码运行

要求：

- Python **3.11+**
- Node.js 与 npm
- Windows 10/11（桌面端与打包脚本面向 Windows）

```bash
# 安装核心与开发依赖
python -m pip install -e "./core[dev]"

# 安装桌面端依赖
npm --prefix electron install

# 启动开发环境
npm --prefix electron run dev
```

## 项目结构

```text
XM-Robot/
├── core/
│   ├── src/qqbot/          # 机器人核心、API、框架与插件运行时
│   ├── plugins/            # 内置插件
│   ├── tests/              # 核心测试
│   └── pyproject.toml
├── electron/
│   ├── main.js             # Electron 主进程与核心进程管理
│   ├── preload.js          # 沙箱化 IPC 桥接
│   ├── renderer/src/       # Vue 桌面界面
│   └── test/               # Electron 相关测试
├── docs/
│   ├── 插件开发文档.md
│   ├── 框架问题清单.md
│   └── 项目分析报告.md
├── CHANGELOG.md
└── build_all.ps1           # Windows 完整打包流程
```

## 开发与验证

```bash
# 核心测试
python -m pytest core/tests

# Electron 测试
npm --prefix electron test

# 前端生产构建
npm --prefix electron run build

# Windows 完整打包
powershell -ExecutionPolicy Bypass -File ./build_all.ps1
```

当前版本回归结果：

- 核心测试：**564 passed**
- Electron 测试：**18 passed**
- 前端生产构建：通过
- 安装包产物验证：**196 PASS / 0 FAIL**

## 插件开发

最小插件由 `plugin.toml` 与 `main.py` 组成：

```text
plugins/hello/
├── plugin.toml
└── main.py
```

```python
from qqbot.plugin import Plugin, on_command


class HelloPlugin(Plugin):
    @on_command("hello", aliases=["你好"])
    async def hello(self, ctx) -> None:
        name = " ".join(ctx.args) or "世界"
        await ctx.reply(f"你好，{name}！")
```

完整 API、权限模型、事件钩子、定时任务与配置 Schema 说明见：[插件开发文档](docs/插件开发文档.md)。

## 配置与数据

生产环境的数据目录默认位于：

```text
%APPDATA%/XiaoMengFramework/
```

其中包含机器人配置、插件目录、数据库与运行日志。可从桌面端「关于」页直接打开数据目录。

请勿提交以下敏感文件：

```text
**/config/config.toml
**/config/.env
*.db
*.log
docs/ai-reply-配置.json
```

API Key、机器人 Secret 与访问令牌应仅保存在本机配置或环境变量中。

## 文档

- [更新日志](CHANGELOG.md)
- [插件开发文档](docs/插件开发文档.md)
- [框架问题清单](docs/框架问题清单.md)
- [项目分析报告](docs/项目分析报告.md)

## 安全说明

- 桌面端 preload 保持沙箱兼容，文件路径与文件校验通过主进程 IPC 处理
- 主动消息附件通过拖放或文件选择获取本地路径，文件内容不进入渲染进程
- 插件权限需要在 `plugin.toml` 中声明
- 批量移除等破坏性操作不会由框架自动二次确认，请由插件命令自行做好权限校验
