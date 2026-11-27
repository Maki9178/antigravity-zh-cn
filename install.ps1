<#
.SYNOPSIS
    安装或更新 Antigravity 2.0 简体中文汉化补丁（安装前请先完全退出 Antigravity 桌面端）
#>
param(
    [string]$AgDir = "$env:LOCALAPPDATA\Programs\antigravity",
    [switch]$DryRun,
    [switch]$Reapply,
    [switch]$EnsurePatched,
    [switch]$BestEffort
)

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$ScriptPath = Join-Path $RepoRoot "scripts\patch_ag.py"

if (-not $DryRun) {
    $running = Get-Process -Name "Antigravity" -ErrorAction SilentlyContinue
    if ($running) {
        Write-Warning "检测到 Antigravity 正在运行（PID: $($running.Id -join ', ')）。"
        Write-Warning "请先右键系统托盘退出 Antigravity，再重新运行 .\install.ps1（避免 app.asar 被进程占用）。"
        exit 2
    }
}

$argsList = @($ScriptPath, "--ag-dir", $AgDir)
if ($DryRun) {
    $argsList += "--dry-run"
} elseif ($EnsurePatched) {
    $argsList += "--ensure-patched"
} elseif ($Reapply) {
    $argsList += "--reapply"
} else {
    $argsList += "--apply"
}
if ($BestEffort) {
    $argsList += "--best-effort"
}

python @argsList
exit $LASTEXITCODE
