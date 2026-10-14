# 一键打包：先 PyInstaller 打 Python 核心，再 electron-builder 打 Windows 安装包。
# 用法（仓库根目录）：powershell -ExecutionPolicy Bypass -File build_all.ps1
# 产物：electron/dist/QQBot Setup x.x.x.exe

$ErrorActionPreference = "Stop"

# 步骤一：打核心（子进程执行，避免污染当前会话的工作目录）
powershell -ExecutionPolicy Bypass -File (Join-Path $PSScriptRoot "core\build_core.ps1")
if ($LASTEXITCODE -ne 0) { throw "核心打包失败（exit $LASTEXITCODE）" }

# 步骤二：打 Electron 安装包
# 国内网络走 npmmirror 镜像：ELECTRON_MIRROR 给 Electron 运行时包，
# ELECTRON_BUILDER_BINARIES_MIRROR 给 app-builder/nsis 等构建工具
if (-not $env:ELECTRON_MIRROR) {
  $env:ELECTRON_MIRROR = "https://npmmirror.com/mirrors/electron/"
}
if (-not $env:ELECTRON_BUILDER_BINARIES_MIRROR) {
  $env:ELECTRON_BUILDER_BINARIES_MIRROR = "https://npmmirror.com/mirrors/electron-builder-binaries/"
}

Push-Location (Join-Path $PSScriptRoot "electron")
try {
  Write-Host "==> Vite 构建渲染层 ..."
  npm.cmd run build
  if ($LASTEXITCODE -ne 0) { throw "Vite 构建失败（exit $LASTEXITCODE）" }

  Write-Host "==> electron-builder 打包安装包 ..."
  npx electron-builder
  if ($LASTEXITCODE -ne 0) { throw "electron-builder 打包失败（exit $LASTEXITCODE）" }
} finally {
  Pop-Location
}

Write-Host "==> 打包完成，安装包位于 electron\dist\ 目录"
