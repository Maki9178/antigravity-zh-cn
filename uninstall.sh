#!/usr/bin/env bash
set -euo pipefail

# 一键恢复 macOS Antigravity 2.0 原始 app.asar

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PATCH_SCRIPT="$SCRIPT_DIR/scripts/patch_ag.py"
AG_DIR=""

while [[ $# -gt 0 ]]; do
  case "$1" in
    --ag-dir)
      AG_DIR="${2:-}"
      shift 2
      ;;
    -h|--help)
      echo "Usage: ./uninstall.sh [--ag-dir /Applications/Antigravity.app]"
      exit 0
      ;;
    *)
      echo "[ERROR] Unknown argument: $1" >&2
      exit 1
      ;;
  esac
done

if [[ -z "$AG_DIR" ]]; then
  if [[ -d "/Applications/Antigravity.app" ]]; then
    AG_DIR="/Applications/Antigravity.app"
  elif [[ -d "$HOME/Applications/Antigravity.app" ]]; then
    AG_DIR="$HOME/Applications/Antigravity.app"
  else
    AG_DIR="/Applications/Antigravity.app"
  fi
fi

if pgrep -x "Antigravity" >/dev/null 2>&1; then
  echo "[WARN] 检测到 Antigravity 正在运行，请先完全退出（Cmd+Q）后再恢复。" >&2
  exit 2
fi

python3 "$PATCH_SCRIPT" --ag-dir "$AG_DIR" --restore
echo "[NOTE] 若安装时曾执行过 ad-hoc 重签，如需恢复 Apple 官方签名，重新覆盖安装官方 DMG 即可。"
