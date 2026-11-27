#!/usr/bin/env bash
set -euo pipefail

# Antigravity 2.0 简体中文汉化补丁 macOS 安装/更新脚本
# 用法:
#   ./install.sh                  # 安装补丁并执行 ad-hoc 重签
#   ./install.sh --dry-run        # 仅检测锚点，不改动文件
#   ./install.sh --reapply        # 拉取新版词典/代码后一键重打补丁
#   ./install.sh --ensure-patched # 智能检查：仅在未汉化或词典过时时执行
#   ./install.sh --best-effort    # AG 更新导致主进程锚点变化时的兼容模式
#   ./install.sh --no-codesign    # 跳过 ad-hoc codesign

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PATCH_SCRIPT="$SCRIPT_DIR/scripts/patch_ag.py"

AG_DIR=""
DRY_RUN=0
REAPPLY=0
ENSURE_PATCHED=0
BEST_EFFORT=0
DO_CODESIGN=1

while [[ $# -gt 0 ]]; do
  case "$1" in
    --ag-dir)
      AG_DIR="${2:-}"
      shift 2
      ;;
    -n|--dry-run)
      DRY_RUN=1
      shift
      ;;
    --reapply)
      REAPPLY=1
      shift
      ;;
    --ensure-patched)
      ENSURE_PATCHED=1
      shift
      ;;
    --best-effort)
      BEST_EFFORT=1
      shift
      ;;
    --no-codesign)
      DO_CODESIGN=0
      shift
      ;;
    -h|--help)
      sed -n '4,11p' "$0"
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

if [[ "$DRY_RUN" -eq 0 ]]; then
  if pgrep -x "Antigravity" >/dev/null 2>&1; then
    echo "[WARN] 检测到 Antigravity 正在运行，请先完全退出（Cmd+Q）后再运行 ./install.sh。" >&2
    exit 2
  fi
fi

PYTHON_BIN="python3"
if ! command -v "$PYTHON_BIN" >/dev/null 2>&1; then
  echo "[ERROR] 未找到 python3，请先安装 Python 3。" >&2
  exit 1
fi

ARGS=("$PATCH_SCRIPT" "--ag-dir" "$AG_DIR")
if [[ "$DRY_RUN" -eq 1 ]]; then
  ARGS+=("--dry-run")
elif [[ "$ENSURE_PATCHED" -eq 1 ]]; then
  ARGS+=("--ensure-patched")
elif [[ "$REAPPLY" -eq 1 ]]; then
  ARGS+=("--reapply")
else
  ARGS+=("--apply")
fi

if [[ "$BEST_EFFORT" -eq 1 ]]; then
  ARGS+=("--best-effort")
fi

if [[ "$DRY_RUN" -eq 0 && "$DO_CODESIGN" -eq 1 && "$(uname -s)" == "Darwin" ]]; then
  ARGS+=("--codesign")
fi

"$PYTHON_BIN" "${ARGS[@]}"
