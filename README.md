# Antigravity 2.0 简体中文汉化补丁 (`antigravity-zh-cn`)

面向 Google Antigravity 2.0 桌面端（Windows 已实测 `v44.9.1`，支持 macOS `.app` 适配）的非侵入式、可一键回滚简体中文汉化补丁。

## 核心特性

1. **零外部依赖纯 Python ASAR 补丁器（`scripts/patch_ag.py`）**
   - 直接解析与重打包 Electron `app.asar`（无需安装 `npm` 或 `asar` CLI）。
   - 自动按版本号备份原版 `app.asar.bak.v<version>` 并生成 `.sha256` 校验文件，支持逐字节无损恢复。
   - 支持 `--dry-run`、`--status`、`--apply`、`--reapply`、`--ensure-patched`、`--best-effort`、`--restore` 及 `--codesign`（macOS）。
2. **双层汉化（不修改体积庞大的 `language_server` 二进制）**
   - **Layer 1（Electron 主进程）**：锚点本地化 `dist/menu.js`、`dist/tray.js`、`dist/updater.js`、`dist/main.js` 中的顶部菜单（含 macOS 标准菜单与 Windows WSL 子菜单）、系统托盘、退出确认框与更新状态提示；注入 `ag-zh:get-override-dictionary` IPC 通道与自动对话标题模块。
   - **Layer 2（Hub Web UI 渲染层）**：向 `dist/preload.js` 注入轻量 DOM i18n 引擎与 **942 条精确词条 + 29 条正则模板**，配合 `MutationObserver` 动态跟踪界面变化。
3. **严格内容保护与热切换**
   - 保护代码块、编辑器、终端输出、对话正文、文件路径与输入内容不被误翻；保留 `Antigravity`、`Gemini`、`MCP`、`SSH` 等专有名词。
   - 随时按 **`Ctrl+Alt+Shift+L`**（Windows）或 **`Cmd+Option+Shift+L`** / **`Ctrl+Option+Shift+L`**（macOS）在中文与原始英文之间无损切换。
   - 支持热覆盖词典：`~/.gemini/antigravity/zh-cn-override.json`（无需重新打包 `app.asar`）。
4. **自动多语言短标题（可托盘一键开关）**
   - 新对话首次空闲后，调用本机 Antigravity 自身的轻量 Gemini 模型（优先 `Hydrogen`/`Flash`，每次新对话空闲触发 1 次轻量调用）按首条请求的语言生成简洁短标题（中文请求生成简体中文，英文请求保持英文，自动剥离 URL/代码块后再判语言），保留历史对话与用户手动改名，支持失败退避重试与备用模型回退。
   - **托盘菜单一键开关**：右键系统托盘图标中的 **「自动中文短标题」** 即可实时启用/停用，配置自动保存至 `~/.gemini/antigravity/zh-cn-override.json`。
   - 也可通过环境变量 `AG_ZH_AUTO_TITLE=0` 强制关闭。

---

## 快速开始

### Windows（PowerShell）

```powershell
# 1. 仅检测锚点（不改动任何文件，运行中也可执行）
.\install.ps1 -DryRun

# 2. 完全退出 Antigravity（含系统托盘）后安装补丁
.\install.ps1

# 3. 拉取新版汉化包后一键更新补丁（无需先卸载）
.\install.ps1 -Reapply

# 4. 查看当前状态（含版本、补丁状态、词典是否最新）
python .\scripts\patch_ag.py --status

# 5. 一键恢复原版 app.asar（校验 SHA-256）
.\uninstall.ps1
```

### macOS（Terminal）

```bash
chmod +x install.sh uninstall.sh

# 1. 仅检测锚点（不改动文件）
./install.sh --dry-run

# 2. 完全退出 Antigravity（Cmd+Q）后安装补丁（自动执行 ad-hoc 重签）
./install.sh

# 3. 拉取新版汉化包后一键更新补丁
./install.sh --reapply

# 4. 查看当前状态
python3 ./scripts/patch_ag.py --status

# 5. 一键恢复原版 app.asar
./uninstall.sh
```

> **macOS 说明与实测边界**：
> - 自动识别 `/Applications/Antigravity.app` 与 `~/Applications/Antigravity.app`，通过 `Contents/Info.plist` 读取版本号并定位 `Contents/Resources/app.asar`。
> - 修改 `app.asar` 会使原 Apple 代码签名失效，因此 `install.sh` 默认会执行 `codesign --force --deep --sign -` 做本地 ad-hoc 重签（可通过 `--no-codesign` 跳过）。若未来 Antigravity macOS 版启用了 Electron `EnableEmbeddedAsarIntegrityValidation` Fuse，则可能需要重新安装官方原版或等待适配。
> - macOS 适配代码已通过离线 `.app` 目录结构与菜单单元测试，**尚未在真实 macOS 机器上完成实机启动验收**，欢迎 macOS 用户反馈实测结果。

---

## Antigravity 更新后如何保持可用？

Antigravity 自动更新时会用新版 `app.asar` 覆盖旧文件，界面会暂时恢复英文（**不会**影响你的历史对话或 `~/.gemini/antigravity/zh-cn-override.json` 热覆盖词典）：

1. **常规更新（锚点未变）**：完全退出 Antigravity 后，执行 `.\install.ps1 -EnsurePatched`（Windows）或 `./install.sh --ensure-patched`（macOS）。该命令仅在检测到 AG 更新导致汉化失效或仓库词典更新时才重新写入，否则直接跳过；也可纳入启动前快捷脚本或定时检查任务。
2. **主进程改版（锚点失效时）**：如果新版 Antigravity 调整了菜单/托盘/更新器代码导致默认严格模式报错，可启用**兼容模式**：
   - Windows：`.\install.ps1 -EnsurePatched -BestEffort`
   - macOS：`./install.sh --ensure-patched --best-effort`
   - 兼容模式会自动跳过失效的主进程锚点并打印报告，确保核心的 **Layer 2 渲染层界面汉化** 依然正常生效。
3. **新版新增界面文案**：无需等待仓库更新，可直接在 `~/.gemini/antigravity/zh-cn-override.json` 中补充新词条：
   ```json
   {
     "exact": {
       "New Feature Label": "新功能名称"
     },
     "patterns": []
   }
   ```
   重启 Antigravity 后自动生效。

---

## 运行测试

```bash
# 渲染引擎单元测试
node --test tests/test_renderer_i18n.mjs

# 自动对话标题模块单元测试
node --test tests/test_conversation_titles.mjs

# Python ASAR 补丁器与 CLI 单元测试
python3 -B -m unittest discover -s tests -p test_patch_ag.py -v
```

## 开源协议

MIT License
