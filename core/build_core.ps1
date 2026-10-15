﻿# 打包 Python 核心为 onedir 目录（dist/qqbot-core/），并复制到 Electron resources 目录。
# 用法：powershell -ExecutionPolicy Bypass -File core/build_core.ps1

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

Write-Host "==> PyInstaller 构建 qqbot-core（onedir）..."
pyinstaller build.spec --clean --noconfirm
if ($LASTEXITCODE -ne 0) { throw "PyInstaller 构建失败（exit $LASTEXITCODE）" }

$dist = Join-Path $PSScriptRoot "dist\qqbot-core"
if (-not (Test-Path (Join-Path $dist "qqbot-core.exe"))) {
    throw "构建产物异常：未找到 $dist\qqbot-core.exe"
}

$target = Join-Path $PSScriptRoot "..\electron\resources\qqbot-core"
if (Test-Path $target) { Remove-Item $target -Recurse -Force }
Copy-Item $dist $target -Recurse -Force
Write-Host "==> 已复制产物目录到 $target"
