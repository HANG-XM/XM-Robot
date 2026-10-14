# 打包 Python 核心为单文件 exe，并复制到 Electron resources 目录。
# 用法：powershell -ExecutionPolicy Bypass -File core/build_core.ps1

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

Write-Host "==> PyInstaller 构建 qqbot-core ..."
pyinstaller build.spec --clean --noconfirm
if ($LASTEXITCODE -ne 0) { throw "PyInstaller 构建失败（exit $LASTEXITCODE）" }

$target = Join-Path $PSScriptRoot "..\electron\resources\qqbot-core.exe"
Copy-Item (Join-Path $PSScriptRoot "dist\qqbot-core.exe") $target -Force
Write-Host "==> 已复制产物到 $target"
