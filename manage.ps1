#requires -Version 5.1
# Arke 自定义补丁管理器包装脚本：把全部参数原样转给 tools/arke_custom.py
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$pyScript = Join-Path $root 'tools\arke_custom.py'

$python = Get-Command python -ErrorAction SilentlyContinue
if ($python) {
    if ($python.CommandType -eq 'Alias') { $exePath = $python.Definition }
    elseif ($python.Path) { $exePath = $python.Path }
    else { $exePath = $python.Source }
    if ($exePath) {
        & $exePath $pyScript @args
        exit $LASTEXITCODE
    }
}

$pyLauncher = Get-Command py -ErrorAction SilentlyContinue
if ($pyLauncher) {
    if ($pyLauncher.CommandType -eq 'Alias') { $exePath = $pyLauncher.Definition }
    elseif ($pyLauncher.Path) { $exePath = $pyLauncher.Path }
    else { $exePath = $pyLauncher.Source }
    if ($exePath) {
        & $exePath -3 $pyScript @args
        exit $LASTEXITCODE
    }
}

Write-Host '未找到 Python 3。请安装 Python 3，或直接运行：python tools\arke_custom.py'
exit 1