<#
.SYNOPSIS
    一键卸载 Antigravity 2.0 简体中文汉化补丁并恢复原始 app.asar
#>
param(
    [string]$AgDir = "$env:LOCALAPPDATA\Programs\antigravity"
)

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$ScriptPath = Join-Path $RepoRoot "scripts\patch_ag.py"

$running = Get-Process -Name "Antigravity" -ErrorAction SilentlyContinue
if ($running) {
    Write-Warning "检测到 Antigravity 正在运行（PID: $($running.Id -join ', ')）。请先完全退出后再恢复。"
    exit 2
}

python $ScriptPath --ag-dir $AgDir --restore
exit $LASTEXITCODE
