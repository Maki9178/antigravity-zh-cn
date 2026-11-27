#!/usr/bin/env python3
"""
Antigravity 2.0 简体中文汉化补丁工具（纯 Python 零外部依赖，支持 Windows 与 macOS）

功能：
1. 纯 Python 解析与重打包 Electron app.asar（无需 npm/asar）。
2. 自动备份原始 app.asar（app.asar.bak.v<version>）并记录 SHA-256。
3. 双层汉化：
   - Layer 1 (Electron 主进程): dist/menu.js, dist/tray.js, dist/main.js, dist/updater.js
     并注入 IPC 通道 'ag-zh:get-override-dictionary' 支持加载用户覆盖词典
     (~/.gemini/antigravity/zh-cn-override.json) 及自动对话标题生成。
   - Layer 2 (Hub Web UI 渲染层): 向 dist/preload.js 注入运行时 DOM i18n 引擎与内嵌词典，
     保护代码块/编辑器/终端/对话正文不被误翻，支持 Ctrl+Alt+Shift+L / Cmd+Option+Shift+L 实时切换中英文。
4. 更新容错与跨平台支持：
   - 支持 Windows 与 macOS (.app / Info.plist / 可选 ad-hoc codesign)。
   - 支持 --dry-run、--status、--apply、--reapply、--restore、--best-effort 以及 --target-asar。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import plistlib
import re
import shutil
import struct
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

PATCH_VERSION = "2.0.0"
PATCH_MARKER = "/* __AG_ZH_CN_PATCH_V1__ */"
META_PREFIX = "/* __AG_ZH_CN_META__="
META_SUFFIX = " */"
PATCH_ENTRIES = ("dist/main.js", "dist/menu.js", "dist/tray.js", "dist/updater.js", "dist/preload.js")
UPDATE_STEPS = {
    "CheckForUpdates": ("Check for Updates", "检查更新"),
    "CheckingForUpdates": ("Checking for Updates...", "正在检查更新..."),
    "DownloadingUpdate": ("Downloading Update...", "正在下载更新..."),
    "RestartToUpdate": ("Restart to Update", "重启以完成更新"),
}
REPO_ROOT = Path(__file__).resolve().parent.parent
DICT_PATH = REPO_ROOT / "dict" / "zh-cn-dict.json"
RENDERER_ENGINE_PATH = REPO_ROOT / "src" / "renderer_i18n.js"
TITLE_ENGINE_PATH = REPO_ROOT / "src" / "conversation_titles.js"


def default_ag_dir() -> Path:
    if sys.platform == "darwin":
        system_app = Path("/Applications/Antigravity.app")
        user_app = Path.home() / "Applications" / "Antigravity.app"
        if system_app.exists():
            return system_app
        if user_app.exists():
            return user_app
        return system_app
    return Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "antigravity"


DEFAULT_AG_DIR = default_ag_dir()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def current_dict_digest() -> str:
    if not DICT_PATH.is_file():
        return ""
    return sha256_file(DICT_PATH)[:16]


@contextmanager
def atomic_output(path: Path) -> Iterator[Path]:
    """Replace path only after the complete sibling temporary file is ready."""
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=f".{path.name}.", delete=False) as f:
        temporary = Path(f.name)
    try:
        yield temporary
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


# ---------------------------------------------------------------------------
# Pure-Python Electron ASAR Reader / Writer
# ---------------------------------------------------------------------------

def read_asar(asar_path: Path) -> tuple[dict[str, Any], dict[str, bytes]]:
    """Read an Electron ASAR archive into (header_dict, {rel_posix_path: bytes})."""
    with asar_path.open("rb") as f:
        prefix = f.read(16)
        if len(prefix) != 16:
            raise ValueError("Truncated ASAR header")
        size_payload, header_size, header_payload, json_len = struct.unpack("<IIII", prefix)
        base_offset = 8 + header_size
        body_size = os.fstat(f.fileno()).st_size - base_offset
        if (size_payload != 4 or header_payload != 4 + ((json_len + 3) & ~3)
                or header_size != 4 + header_payload or body_size < 0):
            raise ValueError("Invalid ASAR header sizes")
        header = json.loads(f.read(json_len).decode("utf-8"))
        if not isinstance(header, dict) or not isinstance(header.get("files"), dict):
            raise ValueError("Invalid ASAR file table")

        file_blobs: dict[str, bytes] = {}

        def _walk(node: dict[str, Any], prefix: str = "") -> None:
            children = node.get("files")
            if not isinstance(children, dict):
                raise ValueError(f"Invalid ASAR directory: {prefix or '/'}")
            for name, entry in children.items():
                rel = f"{prefix}/{name}" if prefix else name
                if not isinstance(entry, dict):
                    raise ValueError(f"Invalid ASAR entry: {rel}")
                if "files" in entry:
                    _walk(entry, rel)
                elif entry.get("unpacked") or "link" in entry:
                    # Unpacked files live in app.asar.unpacked, not inside the archive body.
                    continue
                else:
                    offset = entry.get("offset")
                    size = entry.get("size")
                    if (not isinstance(offset, str) or not re.fullmatch(r"[0-9]+", offset)
                            or type(size) is not int or size < 0 or int(offset) + size > body_size):
                        raise ValueError(f"Invalid ASAR entry bounds: {rel}")
                    f.seek(base_offset + int(offset))
                    blob = f.read(size)
                    if len(blob) != size:
                        raise ValueError(f"Truncated ASAR entry: {rel}")
                    file_blobs[rel] = blob

        _walk(header)
        return header, file_blobs


def _build_asar_integrity(blob: bytes, block_size: int = 4 * 1024 * 1024) -> dict[str, Any]:
    blocks = []
    if len(blob) == 0:
        blocks.append(hashlib.sha256(b"").hexdigest())
    else:
        for i in range(0, len(blob), block_size):
            blocks.append(hashlib.sha256(blob[i : i + block_size]).hexdigest())
    return {
        "algorithm": "SHA256",
        "hash": hashlib.sha256(blob).hexdigest(),
        "blockSize": block_size,
        "blocks": blocks,
    }


def write_asar(asar_path: Path, header: dict[str, Any], file_blobs: dict[str, bytes]) -> None:
    """Repack header + file_blobs into a valid Electron ASAR archive with updated offsets & integrity."""
    chunks: list[bytes] = []
    offset = 0

    def _rewrite(node: dict[str, Any], prefix: str = "") -> None:
        nonlocal offset
        for name, entry in node.get("files", {}).items():
            rel = f"{prefix}/{name}" if prefix else name
            if "files" in entry:
                _rewrite(entry, rel)
            elif entry.get("unpacked") or "link" in entry:
                continue
            else:
                blob = file_blobs[rel]
                entry["size"] = len(blob)
                entry["offset"] = str(offset)
                if "integrity" in entry:
                    integrity = entry["integrity"]
                    if not isinstance(integrity, dict):
                        raise ValueError(f"Invalid ASAR integrity metadata: {rel}")
                    block_size = integrity.get("blockSize")
                    if integrity.get("algorithm") != "SHA256" or type(block_size) is not int or block_size <= 0:
                        raise ValueError(f"Invalid ASAR integrity metadata: {rel}")
                    entry["integrity"] = _build_asar_integrity(blob, block_size)
                chunks.append(blob)
                offset += len(blob)

    _rewrite(header)
    header_json = json.dumps(header, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    pad_len = (4 - (len(header_json) % 4)) % 4
    padded_header = header_json + (b"\x00" * pad_len)

    header_obj_size = len(padded_header) + 4
    header_size = header_obj_size + 4

    with atomic_output(asar_path) as tmp_path:
        with tmp_path.open("wb") as f:
            f.write(struct.pack("<IIII", 4, header_size, header_obj_size, len(header_json)))
            f.write(padded_header)
            for chunk in chunks:
                f.write(chunk)
        if asar_path.exists():
            shutil.copymode(asar_path, tmp_path)


# ---------------------------------------------------------------------------
# Anchored Patchers (Layer 1: Main Process, Layer 2: Preload Renderer)
# ---------------------------------------------------------------------------

def replace_exact(
    content: str,
    old: str,
    new: str,
    label: str,
    required: bool = True,
    best_effort: bool = False,
) -> tuple[str, bool]:
    if "\n" in old and "\r\n" in content:
        old = old.replace("\n", "\r\n")
        new = new.replace("\n", "\r\n")
    count = content.count(old)
    if count > 1:
        if best_effort:
            return content, False
        raise RuntimeError(f"Ambiguous anchor for {label}: {count} matches")
    if count:
        return content.replace(old, new, 1), True
    if required and not best_effort:
        raise RuntimeError(f"Anchor not found for {label}: {old!r}")
    return content, False


def patch_menu_js(src: str, *, best_effort: bool = False) -> tuple[str, list[str]]:
    if PATCH_MARKER in src:
        return src, ["dist/menu.js already patched"]
    notes: list[str] = []
    replacements = [
        ("label: 'New Window',", "label: '新建窗口',", "menu.newWindow", True),
        ("label: 'Docs',", "label: '文档',", "menu.docs", True),
        ("label: item.label || 'Actual Size',", "label: item.label && item.label !== 'Actual Size' ? item.label : '实际大小',", "menu.actualSize", True),
        ("label: item.label || 'Zoom In',", "label: item.label && item.label !== 'Zoom In' ? item.label : '放大',", "menu.zoomIn", True),
        ("label: 'Zoom In',", "label: '放大',", "menu.zoomInHidden", False),
        ("label: item.label || 'Zoom Out',", "label: item.label && item.label !== 'Zoom Out' ? item.label : '缩小',", "menu.zoomOut", True),
        ("return { label: 'Connect to WSL', submenu };", "return { label: '连接到 WSL', submenu };", "menu.wslConnect", False if sys.platform == "darwin" else True),
        ("return { label: 'Reopen Locally', click: () => relaunchWithWslDistro('') };", "return { label: '在本地重新打开', click: () => relaunchWithWslDistro('') };", "menu.wslReopen", False if sys.platform == "darwin" else True),
    ]
    out = src
    for old, new, label, req in replacements:
        out, changed = replace_exact(out, old, new, label, required=req, best_effort=best_effort)
        if changed:
            notes.append(label)
        elif req and best_effort:
            notes.append(f"skipped:{label}")

    # Translate menus when Electron installs them, including macOS standard menus and WSL rebuilds.
    helper = """
/* __AG_ZH_CN_PATCH_V1__ */
function __agZhTopLabel(label) {
    const labels = {
        File: '文件',
        Edit: '编辑',
        View: '视图',
        Window: '窗口',
        Help: '帮助',
    };
    return Object.prototype.hasOwnProperty.call(labels, label) ? labels[label] : label;
}
function __agZhLocalizeTopMenus(appMenu) {
    if (!appMenu || !Array.isArray(appMenu.items)) return appMenu;
    const subMap = {
        Undo: '撤销',
        Redo: '重做',
        Cut: '剪切',
        Copy: '复制',
        Paste: '粘贴',
        'Paste and Match Style': '粘贴并匹配样式',
        Delete: '删除',
        'Select All': '全选',
        Reload: '重新加载',
        'Force Reload': '强制重新加载',
        'Toggle Developer Tools': '切换开发者工具',
        'Toggle Full Screen': '切换全屏',
        'Zoom In': '放大',
        'Zoom Out': '缩小',
        'Reset Zoom': '重置缩放',
        Minimize: '最小化',
        Maximize: '最大化',
        Restore: '恢复',
        Zoom: '缩放',
        Close: '关闭',
        'Close Window': '关闭窗口',
        Quit: '退出',
        Exit: '退出',
        'About Antigravity': '关于 Antigravity',
        'Hide Antigravity': '隐藏 Antigravity',
        'Hide Others': '隐藏其他',
        'Show All': '全部显示',
        'Quit Antigravity': '退出 Antigravity',
        Services: '服务',
        'Bring All to Front': '前置全部窗口',
        'Settings...': '设置...',
        'Preferences...': '偏好设置...',
        Speech: '语音',
        'Start Speaking': '开始朗读',
        'Stop Speaking': '停止朗读',
        ...__AG_ZH_UPDATE_LABELS__,
    };
    for (const item of appMenu.items) {
        if (item && typeof item.label === 'string') {
            item.label = __agZhTopLabel(item.label);
        }
        if (item && item.submenu && Array.isArray(item.submenu.items)) {
            for (const sub of item.submenu.items) {
                if (sub && Object.prototype.hasOwnProperty.call(subMap, sub.label)) {
                    sub.label = subMap[sub.label];
                }
            }
        }
    }
    return appMenu;
}
"""
    helper = helper.replace(
        "__AG_ZH_UPDATE_LABELS__", json.dumps(dict(UPDATE_STEPS.values()), ensure_ascii=False)
    )
    out, alias_changed = replace_exact(
        out,
        "const submenuItem = appMenu.items.find((item) => item.label === submenuLabel);",
        "const submenuItem = appMenu.items.find((item) => __agZhTopLabel(item.label) === __agZhTopLabel(submenuLabel));",
        "menu.addItemToSubmenu.alias",
        required=True,
        best_effort=best_effort,
    )
    if not alias_changed and best_effort:
        notes.append("skipped:menu.addItemToSubmenu.alias")

    out, count = re.subn(
        r"electron_1\.Menu\.setApplicationMenu\(\s*([A-Za-z_$][\w$]*)\s*\)",
        r"electron_1.Menu.setApplicationMenu(__agZhLocalizeTopMenus(\1))",
        out,
    )
    if not count:
        if best_effort:
            notes.append("skipped:menu.localizeTopMenus.hook")
            return PATCH_MARKER + "\n" + out, notes
        raise RuntimeError("Anchor not found for menu.localizeTopMenus.hook")
    out = out + "\n" + helper
    notes.append("menu.topMenus")
    return out, notes


def patch_tray_js(src: str, *, best_effort: bool = False) -> tuple[str, list[str]]:
    if PATCH_MARKER in src:
        return src, ["dist/tray.js already patched"]
    old = """            countItem.label =
                (count > 0 ? `${count}` : 'No') +
                    ' agent' +
                    (count === 1 ? '' : 's') +
                    ' running';"""
    new = """            countItem.label = count > 0 ? `运行中的智能体：${count}` : '暂无运行中的智能体';"""
    out, changed = replace_exact(src, old, new, "tray.agentCount", required=True, best_effort=best_effort)
    out = PATCH_MARKER + "\n" + out
    return out, ["tray.agentCount" if changed else "skipped:tray.agentCount"]


def patch_updater_js(src: str, *, best_effort: bool = False) -> tuple[str, list[str]]:
    if PATCH_MARKER in src:
        return src, ["dist/updater.js already patched"]
    missing = [key for key, (label, _) in UPDATE_STEPS.items() if src.count(f'MenuUpdateStep["{key}"] = "{label}";') != 1]
    if missing:
        if best_effort:
            return PATCH_MARKER + "\n" + src, [f"skipped:updater({','.join(missing)})"]
        raise RuntimeError(f"Expected one updater state anchor: {missing[0]}")
    # Enum values double as labels. Keep literal action keys and comparisons in sync.
    labels = dict(UPDATE_STEPS.values())
    labels["No updates available"] = "暂无可用更新"
    quoted_label = re.compile(r"""(['"])(""" + "|".join(map(re.escape, labels)) + r""")\1""")
    out = quoted_label.sub(lambda match: match[1] + labels[match[2]] + match[1], src)
    return PATCH_MARKER + "\n" + out, ["updater.localizedStepsAndActionKeys"]


def patch_main_js(src: str, *, best_effort: bool = False, include_titles: bool = True) -> tuple[str, list[str]]:
    if PATCH_MARKER in src:
        return src, ["dist/main.js already patched"]
    notes: list[str] = []
    replacements = [
        ("label: 'No agents running',", "label: '暂无运行中的智能体',", "main.trayNoAgents", True),
        ("label: `Open ${electron_1.app.getName()}`,", "label: `打开 ${electron_1.app.getName()}`,", "main.trayOpen", True),
        ("label: 'New Window',", "label: '新建窗口',", "main.trayNewWindow", False),
        ("label: 'Quit',", "label: '退出',", "main.trayQuit", True),
        ("buttons: ['Cancel', 'Quit'],", "buttons: ['取消', '退出'],", "main.quitButtons", True),
        ("title: 'Confirm Quit',", "title: '确认退出',", "main.quitTitle", True),
        ("message: 'Are you sure you want to quit?',", "message: '确定要退出 Antigravity 吗？',", "main.quitMessage", True),
        ("detail: 'There may be agents or background tasks running.',", "detail: '当前可能仍有智能体或后台任务正在运行。',", "main.quitDetail", True),
        ("title: 'WSL distro not found',", "title: '未找到 WSL 发行版',", "main.wslNotFoundTitle", False),
        ("message: `The WSL distro \"${WSL_DISTRO}\" is no longer installed.`,", "message: `WSL 发行版 \"${WSL_DISTRO}\" 已不再安装。`,", "main.wslNotFoundMsg", False),
        ("detail: 'Antigravity opened on Windows instead.',", "detail: 'Antigravity 已改为在 Windows 本地打开。',", "main.wslNotFoundDetail", False),
    ]
    out = src
    for old, new, label, req in replacements:
        out, changed = replace_exact(out, old, new, label, required=req, best_effort=best_effort)
        if changed:
            notes.append(label)
        elif req and best_effort:
            notes.append(f"skipped:{label}")

    # Register IPC handler for loading user override dictionary (~/.gemini/antigravity/zh-cn-override.json)
    ipc_snippet = """
/* __AG_ZH_CN_PATCH_V1__ */
;(function __agZhRegisterIpc() {
    try {
        const __e = require('electron');
        const __fs = require('fs');
        const __os = require('os');
        const __path = require('path');
        if (__e && __e.ipcMain && typeof __e.ipcMain.handle === 'function') {
            __e.ipcMain.handle('ag-zh:get-override-dictionary', () => {
                try {
                    const p = __path.join(__os.homedir(), '.gemini', 'antigravity', 'zh-cn-override.json');
                    if (!__fs.existsSync(p)) return null;
                    const raw = __fs.readFileSync(p, 'utf8');
                    return JSON.parse(raw);
                } catch (_err) {
                    return null;
                }
            });
        }
    } catch (_err) {}
})();
"""
    out = out + "\n" + ipc_snippet
    notes.append("main.ipcOverrideHandler")
    if include_titles and TITLE_ENGINE_PATH.is_file():
        title_engine = TITLE_ENGINE_PATH.read_text(encoding="utf-8")
        out += ("\n;(function () {\n" + title_engine +
                "\nrequire('electron').app?.whenReady().then(startConversationTitles).catch((error) => {"
                "\n    console.warn('[ag-zh-cn] automatic title startup:', error.code ?? error.message);"
                "\n});\n})();\n")
        notes.append("main.automaticConversationTitles")
    elif not include_titles:
        notes.append("skipped:main.automaticConversationTitles")
    return out, notes


def patch_preload_js(src: str, dict_data: dict[str, Any], engine_js: str) -> tuple[str, list[str]]:
    if PATCH_MARKER in src:
        return src, ["dist/preload.js already patched"]

    meta = {
        "patchVersion": PATCH_VERSION,
        "dictExact": len(dict_data.get("exact", {})),
        "dictPatterns": len(dict_data.get("patterns", [])),
        "dictSha256": current_dict_digest(),
    }
    meta_comment = f"{META_PREFIX}{json.dumps(meta, separators=(',', ':'))}{META_SUFFIX}"
    dict_json = json.dumps(dict_data, ensure_ascii=False)
    bootstrap = f"""
{PATCH_MARKER}
{meta_comment}
;(function __agZhPreloadBootstrap() {{
    try {{
        const __agZhEngineFactory = function () {{
            const module = {{ exports: {{}} }};
            const exports = module.exports;
            {engine_js}
            return module.exports;
        }};
        const __agZh = __agZhEngineFactory();
        const __agZhEmbeddedDict = {dict_json};
        const __agZhController = __agZh.createI18nController({{
            document: typeof document !== 'undefined' ? document : null,
            window: typeof window !== 'undefined' ? window : globalThis,
            dictionary: __agZhEmbeddedDict,
        }});
        __agZhController.start();

        // Load optional user override dictionary from main process via IPC
        try {{
            const {{ ipcRenderer }} = require('electron');
            if (ipcRenderer && typeof ipcRenderer.invoke === 'function') {{
                ipcRenderer.invoke('ag-zh:get-override-dictionary').then((overrideDict) => {{
                    if (overrideDict && typeof overrideDict === 'object') {{
                        __agZhController.updateDictionary(overrideDict);
                    }}
                }}).catch(() => undefined);
            }}
        }} catch (_ipcErr) {{}}

        // Expose lightweight debug & toggle API via contextBridge if available
        try {{
            const {{ contextBridge }} = require('electron');
            if (contextBridge && typeof contextBridge.exposeInMainWorld === 'function') {{
                contextBridge.exposeInMainWorld('agZhI18n', {{
                    toggle: () => __agZhController.toggle(),
                    setEnabled: (v) => __agZhController.setEnabled(Boolean(v)),
                    isEnabled: () => __agZhController.isEnabled(),
                    getUntranslated: () => __agZhController.getUntranslated(),
                    version: '{PATCH_VERSION}',
                }});
            }}
        }} catch (_bridgeErr) {{}}
    }} catch (err) {{
        try {{ console.warn('[ag-zh-cn] bootstrap failed:', err); }} catch (_e) {{}}
    }}
}})();
"""
    return src + "\n" + bootstrap, ["preload.rendererI18nInjected"]


# ---------------------------------------------------------------------------
# Path Resolution, macOS Helpers & CLI Operations
# ---------------------------------------------------------------------------

def is_macos_app_bundle(ag_dir: Path) -> bool:
    return (
        ag_dir.name.endswith(".app")
        or (ag_dir / "Contents" / "Info.plist").is_file()
        or (ag_dir / "Contents" / "Resources" / "app.asar").is_file()
    )


def read_macos_bundle_version(ag_dir: Path) -> str | None:
    plist_path = ag_dir / "Contents" / "Info.plist"
    if not plist_path.is_file():
        return None
    try:
        with plist_path.open("rb") as f:
            plist = plistlib.load(f)
        for key in ("CFBundleShortVersionString", "CFBundleVersion"):
            value = plist.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
    except Exception:
        return None
    return None


def resolve_paths(ag_dir: Path, target_asar: Path | None) -> tuple[Path, str]:
    macos_bundle = is_macos_app_bundle(ag_dir)
    version: str | None = None
    if macos_bundle:
        version = read_macos_bundle_version(ag_dir)
    if not version:
        ver_file = ag_dir / "version"
        version = ver_file.read_text(encoding="utf-8-sig").strip() if ver_file.exists() else "unknown"
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.+_-]*", version):
        raise ValueError(f"Invalid installation version: {version!r}")
    if target_asar:
        asar_path = target_asar
    elif macos_bundle:
        asar_path = ag_dir / "Contents" / "Resources" / "app.asar"
    else:
        asar_path = ag_dir / "resources" / "app.asar"
    return asar_path, version


def backup_path(asar_path: Path, version: str) -> Path:
    return asar_path.with_name(f"{asar_path.name}.bak.v{version}")


def list_backups(asar_path: Path) -> list[Path]:
    if not asar_path.parent.is_dir():
        return []
    return sorted(
        path for path in asar_path.parent.iterdir()
        if path.name.startswith(f"{asar_path.name}.bak.v")
        and not path.name.endswith(".sha256")
        and path.is_file()
    )


def read_backup_hash(backup: Path) -> str:
    metadata = backup.with_name(backup.name + ".sha256")
    if not metadata.is_file():
        raise ValueError(f"Backup SHA-256 record missing: {metadata}")
    digest = metadata.read_text(encoding="utf-8").strip().split(maxsplit=1)
    if not digest or not re.fullmatch(r"[a-fA-F0-9]{64}", digest[0]):
        raise ValueError(f"Invalid backup SHA-256 record: {metadata}")
    return digest[0].lower()


def patched_entries(blobs: dict[str, bytes]) -> list[str]:
    marker = PATCH_MARKER.encode("ascii")
    return [rel for rel in PATCH_ENTRIES if marker in blobs.get(rel, b"")]


def extract_patch_meta(blobs: dict[str, bytes]) -> dict[str, Any] | None:
    preload = blobs.get("dist/preload.js", b"").decode("utf-8", errors="ignore")
    start = preload.find(META_PREFIX)
    if start < 0:
        return None
    end = preload.find(META_SUFFIX, start + len(META_PREFIX))
    if end < 0:
        return None
    try:
        return json.loads(preload[start + len(META_PREFIX):end])
    except json.JSONDecodeError:
        return None


def codesign_macos_bundle(ag_dir: Path) -> None:
    if sys.platform != "darwin" or not is_macos_app_bundle(ag_dir):
        return
    codesign_bin = shutil.which("codesign")
    if not codesign_bin:
        print("[WARN] 'codesign' not found; skipped ad-hoc re-signing.")
        return
    result = subprocess.run(
        [codesign_bin, "--force", "--deep", "--sign", "-", str(ag_dir)],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        raise RuntimeError(f"Ad-hoc codesign failed: {(result.stderr or result.stdout).strip()}")
    print(f"[OK] Ad-hoc re-signed macOS app bundle: {ag_dir}")


def cmd_status(asar_path: Path, version: str, ag_dir: Path) -> int:
    if not asar_path.exists():
        print(f"[ERROR] app.asar not found: {asar_path}")
        return 1
    _, blobs = read_asar(asar_path)
    patched_files = patched_entries(blobs)
    bak = backup_path(asar_path, version)
    all_backups = list_backups(asar_path)
    status = "PATCHED" if len(patched_files) == len(PATCH_ENTRIES) else "PARTIAL" if patched_files else "ORIGINAL"
    print(f"Antigravity version : {version}")
    print(f"Target app.asar     : {asar_path}")
    print(f"SHA-256             : {sha256_file(asar_path)}")
    print(f"Patched status      : {status} ({len(patched_files)}/{len(PATCH_ENTRIES)} files)")
    if patched_files:
        print(f"Patched entries     : {', '.join(patched_files)}")
    meta = extract_patch_meta(blobs)
    if meta:
        cur_digest = current_dict_digest()
        sync_state = "UP-TO-DATE" if cur_digest and meta.get("dictSha256") == cur_digest else "OUTDATED (run --reapply)"
        print(f"Patch metadata      : v{meta.get('patchVersion', '?')} (exact={meta.get('dictExact')}, patterns={meta.get('dictPatterns')}, dict={sync_state})")
    print(f"Backup file         : {bak} ({'EXISTS' if bak.exists() else 'MISSING'})")
    other_backups = [b.name for b in all_backups if b != bak]
    if other_backups:
        print(f"Older backups       : {', '.join(other_backups)}")
    if status == "ORIGINAL" and not bak.exists() and other_backups:
        print("[INFO] Antigravity appears to have updated since the previous backup. Run --apply to patch the new version.")
    if is_macos_app_bundle(ag_dir):
        print(f"macOS app bundle    : {ag_dir}")
    return 0


def _apply_patches_to_blobs(
    blobs: dict[str, bytes],
    dict_data: dict[str, Any],
    engine_js: str,
    *,
    best_effort: bool,
) -> dict[str, list[str]]:
    if "dist/preload.js" not in blobs:
        raise RuntimeError("Expected packed entry missing in ASAR: dist/preload.js")
    if not best_effort:
        for rel in PATCH_ENTRIES:
            if rel not in blobs:
                raise RuntimeError(f"Expected packed entry missing in ASAR: {rel}")

    report: dict[str, list[str]] = {}
    has_title_deps = ("dist/authBootstrap.js" in blobs and "dist/actuator/pinnedLsCert.js" in blobs)
    include_titles = True if not best_effort else has_title_deps

    for rel, fn in (
        ("dist/menu.js", lambda s: patch_menu_js(s, best_effort=best_effort)),
        ("dist/tray.js", lambda s: patch_tray_js(s, best_effort=best_effort)),
        ("dist/updater.js", lambda s: patch_updater_js(s, best_effort=best_effort)),
        ("dist/main.js", lambda s: patch_main_js(s, best_effort=best_effort, include_titles=include_titles)),
    ):
        if rel not in blobs:
            report[rel] = [f"skipped:missing({rel})"]
            continue
        patched_text, notes = fn(blobs[rel].decode("utf-8"))
        blobs[rel] = patched_text.encode("utf-8")
        report[rel] = notes

    preload_patched, preload_notes = patch_preload_js(
        blobs["dist/preload.js"].decode("utf-8"), dict_data, engine_js
    )
    blobs["dist/preload.js"] = preload_patched.encode("utf-8")
    report["dist/preload.js"] = preload_notes
    return report


def cmd_apply(
    asar_path: Path,
    version: str,
    ag_dir: Path,
    *,
    dry_run: bool,
    reapply: bool = False,
    best_effort: bool = False,
    codesign: bool = False,
) -> int:
    if not asar_path.exists():
        print(f"[ERROR] app.asar not found: {asar_path}")
        return 1
    if not DICT_PATH.exists() or not RENDERER_ENGINE_PATH.exists():
        print(f"[ERROR] Missing dictionary or engine file under {REPO_ROOT}")
        return 1

    dict_data = json.loads(DICT_PATH.read_text(encoding="utf-8"))
    engine_js = RENDERER_ENGINE_PATH.read_text(encoding="utf-8")

    orig_sha = sha256_file(asar_path)
    header, blobs = read_asar(asar_path)
    patched = patched_entries(blobs)

    bak = backup_path(asar_path, version)
    bak_meta = bak.with_name(bak.name + ".sha256")
    source_is_backup = False

    if patched:
        if reapply:
            if not bak.is_file():
                raise RuntimeError(f"Cannot --reapply without a verified backup for version {version}: {bak}")
            expected_sha = read_backup_hash(bak)
            if sha256_file(bak) != expected_sha:
                raise RuntimeError(f"Backup SHA-256 mismatch: {bak}")
            header, blobs = read_asar(bak)
            if patched_entries(blobs):
                raise RuntimeError(f"Backup archive is already patched and cannot be used as original: {bak}")
            source_is_backup = True
        elif len(patched) == len(PATCH_ENTRIES):
            print(f"[INFO] {asar_path} is already patched with {PATCH_MARKER}. Run --reapply to update or --restore to roll back.")
            return 0
        else:
            raise RuntimeError("Archive is partially patched. Restore a verified original before applying.")

    try:
        report = _apply_patches_to_blobs(blobs, dict_data, engine_js, best_effort=best_effort)
    except RuntimeError as err:
        if not best_effort and ("Anchor not found" in str(err) or "Ambiguous anchor" in str(err) or "Expected one updater" in str(err)):
            raise RuntimeError(
                f"{err}\n[HINT] Antigravity may have updated its main-process bundle. "
                "Retry with --best-effort to keep renderer localization active."
            ) from err
        raise

    if dry_run:
        mode = "BEST-EFFORT DRY-RUN" if best_effort else "DRY-RUN"
        print(f"[{mode}] All anchors matched successfully. No files modified.")
        for k, v in report.items():
            print(f"  {k}: {', '.join(v)}")
        print(f"  Dictionary exact entries: {len(dict_data.get('exact', {}))}, patterns: {len(dict_data.get('patterns', []))}")
        return 0

    if source_is_backup:
        print(f"[OK] Re-applying from verified backup: {bak}")
    else:
        if bak.exists():
            if sha256_file(bak) != orig_sha or (bak_meta.exists() and read_backup_hash(bak) != orig_sha):
                raise RuntimeError(f"Existing backup does not match the current original: {bak}")
        else:
            with atomic_output(bak) as temporary:
                shutil.copy2(asar_path, temporary)
                if sha256_file(temporary) != orig_sha:
                    raise RuntimeError("Target ASAR changed while preparing the backup")
        if not bak_meta.exists():
            with atomic_output(bak_meta) as temporary:
                temporary.write_text(f"{orig_sha}  {asar_path.name}\n", encoding="utf-8")
        elif read_backup_hash(bak) != orig_sha:
            raise RuntimeError(f"Backup hash record does not match the current original: {bak_meta}")
        if sha256_file(asar_path) != orig_sha:
            raise RuntimeError("Target ASAR changed before apply")
        print(f"[OK] Backup verified: {bak} (sha256={orig_sha[:16]}...)")

    write_asar(asar_path, header, blobs)
    new_sha = sha256_file(asar_path)
    print(f"[OK] Patched app.asar written: {asar_path}")
    print(f"     New SHA-256: {new_sha}")
    for k, v in report.items():
        print(f"     {k}: {', '.join(v)}")
    print(f"     Dict entries: {len(dict_data.get('exact', {}))} exact, {len(dict_data.get('patterns', []))} patterns")

    if codesign:
        codesign_macos_bundle(ag_dir)
    elif sys.platform == "darwin" and is_macos_app_bundle(ag_dir):
        print(f"[NOTE] On macOS, modifying app.asar invalidates the original code signature.")
        print(f"       If Antigravity fails to launch, run: codesign --force --deep --sign - \"{ag_dir}\"")
    return 0


def cmd_restore(asar_path: Path, version: str, ag_dir: Path, *, codesign: bool = False) -> int:
    bak = backup_path(asar_path, version)
    if not bak.is_file() and version == "unknown":
        candidates = list_backups(asar_path)
        if len(candidates) == 1:
            bak = candidates[0]
        elif candidates:
            raise RuntimeError("Multiple backups found. Supply --ag-dir with the matching version file.")
    if not bak.is_file():
        raise RuntimeError(f"No backup found for version {version}: {bak}")

    expected_sha = read_backup_hash(bak)
    with atomic_output(asar_path) as temporary:
        shutil.copy2(bak, temporary)
        if sha256_file(temporary) != expected_sha:
            raise RuntimeError(f"Backup SHA-256 mismatch: {bak}")
    print(f"[OK] Restored {asar_path} from {bak}")
    print(f"     Verified SHA-256: {expected_sha}")
    if codesign:
        codesign_macos_bundle(ag_dir)
    return 0


def cmd_ensure_patched(
    asar_path: Path,
    version: str,
    ag_dir: Path,
    *,
    best_effort: bool = False,
    codesign: bool = False,
) -> int:
    """For update-watcher hooks: check status and patch automatically only when needed."""
    if not asar_path.exists():
        print(f"[ERROR] app.asar not found: {asar_path}")
        return 1
    _, blobs = read_asar(asar_path)
    patched_files = patched_entries(blobs)
    meta = extract_patch_meta(blobs)
    cur_digest = current_dict_digest()
    if len(patched_files) == len(PATCH_ENTRIES) and meta and meta.get("dictSha256") == cur_digest:
        print(f"[OK] Antigravity v{version} is already patched and up-to-date (dict={cur_digest}).")
        return 0
    reapply = len(patched_files) > 0
    print(f"[INFO] Antigravity v{version} needs localization update ({'reapply' if reapply else 'apply'})...")
    return cmd_apply(
        asar_path,
        version,
        ag_dir,
        dry_run=False,
        reapply=reapply,
        best_effort=best_effort,
        codesign=codesign,
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="Antigravity 2.0 简体中文汉化补丁工具（Windows / macOS）")
    parser.add_argument("--ag-dir", type=Path, default=DEFAULT_AG_DIR, help="Antigravity 安装目录（macOS 可传入 .app 路径）")
    parser.add_argument("--target-asar", type=Path, default=None, help="指定目标 app.asar 路径（适合离线测试副本）")
    parser.add_argument("--best-effort", action="store_true", help="兼容模式：跳过新版 Antigravity 失效的主进程锚点，确保核心渲染层汉化可用")
    parser.add_argument("--codesign", action="store_true", help="macOS 专用：写入后对 .app 执行 ad-hoc 重签")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--apply", action="store_true", help="应用汉化补丁")
    group.add_argument("--reapply", action="store_true", help="从当前版本备份重新应用最新汉化补丁（若尚未补丁则直接应用）")
    group.add_argument("--ensure-patched", action="store_true", help="智能检查：仅在未汉化（如 AG 更新后）或词典过时时自动补丁")
    group.add_argument("--dry-run", action="store_true", help="仅检测锚点，不写入磁盘")
    group.add_argument("--restore", action="store_true", help="从备份一键恢复原始 app.asar")
    group.add_argument("--status", action="store_true", help="查看当前汉化状态")
    args = parser.parse_args()

    try:
        asar_path, version = resolve_paths(args.ag_dir, args.target_asar)
        if args.status:
            return cmd_status(asar_path, version, args.ag_dir)
        if args.restore:
            return cmd_restore(asar_path, version, args.ag_dir, codesign=args.codesign)
        if args.ensure_patched:
            return cmd_ensure_patched(
                asar_path,
                version,
                args.ag_dir,
                best_effort=args.best_effort,
                codesign=args.codesign,
            )
        return cmd_apply(
            asar_path,
            version,
            args.ag_dir,
            dry_run=args.dry_run,
            reapply=args.reapply,
            best_effort=args.best_effort,
            codesign=args.codesign,
        )
    except (OSError, ValueError, RuntimeError, KeyError) as error:
        print(f"[ERROR] {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
