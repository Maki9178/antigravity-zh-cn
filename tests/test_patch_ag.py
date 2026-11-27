"""Offline ASAR and patch CLI regressions. Uses only Python and Node built-ins."""

import hashlib
import json
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
PATCHER = ROOT / "scripts" / "patch_ag.py"
MARKER = b"/* __AG_ZH_CN_PATCH_V1__ */"
SOURCES = {
    "main.js": b"""'use strict';
const electron_1 = { app: { getName: () => 'Antigravity' } };
const tray = [
    { label: 'No agents running', },
    { label: `Open ${electron_1.app.getName()}`, },
    { label: 'New Window', },
    { label: 'Quit', },
];
const quit = {
    buttons: ['Cancel', 'Quit'],
    title: 'Confirm Quit',
    message: 'Are you sure you want to quit?',
    detail: 'There may be agents or background tasks running.',
};
const wsl = {
    title: 'WSL distro not found',
    message: `The WSL distro "${WSL_DISTRO}" is no longer installed.`,
    detail: 'Antigravity opened on Windows instead.',
};
globalThis.originalMain = true
""",
    "menu.js": b"""'use strict';
function zoomItems(item) {
    return [
        { label: item.label || 'Actual Size', },
        { label: item.label || 'Zoom In', },
        { label: 'Zoom In', },
        { label: item.label || 'Zoom Out', },
    ];
}
function connect(submenu) {
    return { label: 'Connect to WSL', submenu };
}
function reopen(relaunchWithWslDistro) {
    return { label: 'Reopen Locally', click: () => relaunchWithWslDistro('') };
}
function addItemToSubmenu(appMenu, submenuLabel, child) {
    const submenuItem = appMenu.items.find((item) => item.label === submenuLabel);
    submenuItem.submenu.items.push(child);
}
function createMenu() {
    return { items: [
        { label: 'File', submenu: { items: [{ label: 'New Window', }] } },
        { label: 'Help', submenu: { items: [{ label: 'Docs', }, { label: 'Check for Updates' }] } },
        { label: 'Edit', submenu: { items: [{ label: 'Copy' }] } },
        { label: 'View', submenu: { items: [{ label: 'Reset Zoom' }] } },
        { label: 'Window', submenu: { items: [{ label: 'Maximize' }] } },
    ] };
}
function install() {
    const appMenu = createMenu();
    electron_1.Menu.setApplicationMenu(appMenu);
    return appMenu;
}
async function addWslConnectMenu(menu) {
    await Promise.resolve();
    addItemToSubmenu(menu, 'File', connect({ items: [reopen(() => {})] }));
    // Re-apply the menu so the change takes effect.
    electron_1.Menu.setApplicationMenu(menu);
}
module.exports = { install, addWslConnectMenu, zoomItems };
""",
    "tray.js": b"""'use strict';
function update(countItem, count) {
            countItem.label =
                (count > 0 ? `${count}` : 'No') +
                    ' agent' +
                    (count === 1 ? '' : 's') +
                    ' running';
}
module.exports = update;
""",
    "updater.js": b"""'use strict';
var MenuUpdateStep;
(function (MenuUpdateStep) {
    MenuUpdateStep["CheckForUpdates"] = "Check for Updates";
    MenuUpdateStep["CheckingForUpdates"] = "Checking for Updates...";
    MenuUpdateStep["DownloadingUpdate"] = "Downloading Update...";
    MenuUpdateStep["RestartToUpdate"] = "Restart to Update";
})(MenuUpdateStep || (MenuUpdateStep = {}));
const actions = {
    'Check for Updates': () => 'check',
    ["Checking for Updates..."]: () => 'wait',
    [MenuUpdateStep.DownloadingUpdate]: () => 'download',
    [MenuUpdateStep.RestartToUpdate]: () => 'restart',
};
const initial = { label: 'Check for Updates' };
function find(item) { return item.label === 'Check for Updates'; }
const dialog = { title: 'Check for Updates', message: 'No updates available', };
module.exports = { MenuUpdateStep, actions, initial, find, dialog };
""",
    "preload.js": b"""'use strict';
globalThis.originalPreload = true
""",
}

RUNTIME_CHECK = r"""
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const root = process.argv[1];
function run(name, globals = {}) {
  const module = { exports: {} };
  const context = vm.createContext({ module, ...globals });
  vm.runInContext(fs.readFileSync(path.join(root, name), 'utf8'), context, { filename: name });
  return { context, result: module.exports };
}
(async () => {
  const { result: updater } = run('updater.js');
  const { MenuUpdateStep: steps, actions, initial, find, dialog } = updater;
  assert.equal(initial.label, '检查更新');
  assert.ok(find(initial));
  assert.equal(dialog.message, '暂无可用更新');
  assert.deepEqual(Object.values(steps), ['检查更新', '正在检查更新...', '正在下载更新...', '重启以完成更新']);
  assert.deepEqual(Object.values(steps).map((label) => actions[label]()), ['check', 'wait', 'download', 'restart']);

  const menus = [];
  const { result: menu } = run('menu.js', { electron_1: { Menu: { setApplicationMenu: (m) => menus.push(m) } } });
  const initialMenu = menu.install();
  assert.equal(initialMenu.items[0].label, '文件');
  assert.ok(find(initialMenu.items[1].submenu.items[1]));
  assert.equal(initialMenu.items[2].submenu.items[0].label, '复制');
  assert.equal(initialMenu.items[3].label, '视图');
  assert.equal(initialMenu.items[3].submenu.items[0].label, '重置缩放');
  assert.equal(initialMenu.items[4].label, '窗口');
  assert.equal(initialMenu.items[4].submenu.items[0].label, '最大化');
  await menu.addWslConnectMenu(initialMenu);
  assert.equal(menus.length, 2);
  const wsl = menus[1].items[0].submenu.items[1];
  assert.equal(wsl.label, '连接到 WSL');
  assert.equal(wsl.submenu.items[0].label, '在本地重新打开');
  assert.equal(menu.zoomItems({ label: 'Custom zoom' })[0].label, 'Custom zoom');
  assert.equal(menu.zoomItems({ label: 'Actual Size' })[0].label, '实际大小');

  const item = {};
  const { result: updateTray } = run('tray.js');
  updateTray(item, 2);
  assert.equal(item.label, '运行中的智能体：2');
  updateTray(item, 0);
  assert.equal(item.label, '暂无运行中的智能体');

  let readOverride;
  const main = run('main.js', { WSL_DISTRO: 'Ubuntu', require: (id) => {
    if (id === 'electron') return { ipcMain: { handle: (channel, handler) => {
      assert.equal(channel, 'ag-zh:get-override-dictionary');
      readOverride = handler;
    } } };
    if (id === 'fs') return { existsSync: () => true, readFileSync: () => '{"exact":{"Settings":"测试配置"}}' };
    if (id === 'os') return { homedir: () => '/mock-home' };
    if (id === 'path') return path;
    throw new Error(id);
  } });
  assert.equal(main.context.originalMain, true);
  assert.equal(readOverride().exact.Settings, '测试配置');

  let ipc, api;
  const label = { nodeType: 3, nodeValue: 'Settings' };
  const body = { nodeType: 1, tagName: 'BODY', childNodes: [label],
    matches: () => false, getAttribute: () => null, parentElement: null };
  label.parentElement = body;
  const document = { nodeType: 9, body, documentElement: body, title: '', readyState: 'complete' };
  const { context } = run('preload.js', { document, console, require: (id) => {
    assert.equal(id, 'electron');
    return {
      ipcRenderer: { invoke: async (channel) => {
        ipc = channel;
        return { exact: { Settings: '测试配置' } };
      } },
      contextBridge: { exposeInMainWorld: (key, value) => {
        assert.equal(key, 'agZhI18n');
        api = value;
      } },
    };
  } });
  assert.equal(context.originalPreload, true);
  assert.equal(ipc, 'ag-zh:get-override-dictionary');
  assert.equal(label.nodeValue, '设置');
  await Promise.resolve();
  assert.equal(label.nodeValue, '测试配置');
  assert.equal(api.toggle(), false);
  assert.equal(label.nodeValue, 'Settings');
})().catch((error) => { console.error(error); process.exitCode = 1; });
"""


def sha256(blob):
    return hashlib.sha256(blob).hexdigest()


def integrity(data, block_size):
    chunks = [data[index:index + block_size] for index in range(0, len(data), block_size)]
    return {"algorithm": "SHA256", "hash": sha256(data), "blockSize": block_size,
            "blocks": [sha256(chunk) for chunk in chunks or [b""]]}


def write_fixture(path, sources, *, invalid_offset=False):
    """Build a pickle/ASAR fixture independently, with file bodies out of header order."""
    contents = {**{f"dist/{name}": source for name, source in sources.items()},
                "说明.txt": b"12345678", "empty.txt": b""}
    entries = {}
    body = bytearray()
    for name, blob in reversed(list(contents.items())):
        entries[name] = {"offset": str(len(body)), "size": len(blob), "integrity": integrity(blob, 4)}
        body.extend(blob)
    entries["说明.txt"]["executable"] = True
    if invalid_offset:
        entries["说明.txt"]["offset"] = str(len(body) + 10)
    table = {"files": {
        "dist": {"files": {name: entries[f"dist/{name}"] for name in sources}},
        "说明.txt": entries["说明.txt"],
        "empty.txt": entries["empty.txt"],
        "native.node": {"size": 17, "unpacked": True},
        "alias": {"link": "说明.txt"},
    }}
    encoded = json.dumps(table, ensure_ascii=False, separators=(",", ":")).encode()
    padded = encoded + b"\0" * (-len(encoded) % 4)
    path.write_bytes(struct.pack("<IIII", 4, len(padded) + 8, len(padded) + 4, len(encoded))
                     + padded + body)
    return contents


def unpack(path):
    data = path.read_bytes()
    size_payload, header_size, header_payload, json_size = struct.unpack_from("<IIII", data)
    assert size_payload == 4
    assert header_size == header_payload + 4
    assert header_payload == 4 + (json_size + 3) // 4 * 4
    assert data[16 + json_size:8 + header_size] == b"\0" * (-json_size % 4)
    table = json.loads(data[16:16 + json_size])["files"]
    body = memoryview(data)[8 + header_size:]
    entries = {f"dist/{name}": value for name, value in table["dist"]["files"].items()}
    entries.update({name: table[name] for name in ("说明.txt", "empty.txt")})
    blobs = {}
    offset = 0
    for name, entry in entries.items():
        assert int(entry["offset"]) == offset, name
        blob = bytes(body[offset:offset + entry["size"]])
        assert entry["integrity"] == integrity(blob, 4), name
        blobs[name] = blob
        offset += len(blob)
    assert offset == len(body)
    return table, blobs


class PatchCliTests(unittest.TestCase):
    def setUp(self):
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.working = Path(workspace.name)
        self.target = self.working / "app.asar"
        self.backup = self.working / "app.asar.bak.v44.9.1"
        self.digest_record = self.working / "app.asar.bak.v44.9.1.sha256"
        (self.working / "version").write_text("44.9.1\n", encoding="utf-8")
        self.contents = write_fixture(self.target, SOURCES)

    def cli(self, action, *, success=True):
        result = subprocess.run([sys.executable, str(PATCHER), "--ag-dir", str(self.working),
                                 "--target-asar", str(self.target), action],
                                capture_output=True, encoding="utf-8")
        self.assertEqual(result.returncode, 0 if success else 1, result.stdout + result.stderr)
        return result.stdout + result.stderr

    def run_node(self, *args):
        node = shutil.which("node")
        self.assertIsNotNone(node, "Node.js is required for patched JavaScript validation")
        result = subprocess.run([node, *map(str, args)], capture_output=True, encoding="utf-8")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_dry_run_apply_status_idempotency_and_restore(self):
        original = self.target.read_bytes()
        digest = sha256(original)
        self.assertIn("ORIGINAL (0/5 files)", self.cli("--status"))
        self.assertIn("All anchors matched", self.cli("--dry-run"))
        self.assertEqual(self.target.read_bytes(), original)
        self.assertFalse(self.backup.exists())
        self.assertFalse(self.digest_record.exists())

        self.assertIn("Patched app.asar written", self.cli("--apply"))
        patched = self.target.read_bytes()
        self.assertNotEqual(sha256(patched), digest)
        self.assertEqual(self.backup.read_bytes(), original)
        self.assertTrue(self.digest_record.read_text(encoding="utf-8").startswith(digest))
        self.assertIn("PATCHED (5/5 files)", self.cli("--status"))
        self.assertIn("already patched", self.cli("--apply"))
        self.assertEqual(self.target.read_bytes(), patched)
        self.assertEqual(self.backup.read_bytes(), original)

        table, blobs = unpack(self.target)
        self.assertEqual(table["native.node"], {"size": 17, "unpacked": True})
        self.assertEqual(table["alias"], {"link": "说明.txt"})
        self.assertTrue(table["说明.txt"]["executable"])
        self.assertEqual(blobs["说明.txt"], self.contents["说明.txt"])
        self.assertEqual(blobs["empty.txt"], b"")
        extracted = self.working / "extracted"
        extracted.mkdir()
        for name in SOURCES:
            blob = blobs[f"dist/{name}"]
            self.assertEqual(blob.count(MARKER), 1, name)
            entry = extracted / name
            entry.write_bytes(blob)
            self.run_node("--check", entry)
        self.run_node("-e", RUNTIME_CHECK, extracted)

        self.assertIn(f"Verified SHA-256: {digest}", self.cli("--restore"))
        self.assertEqual(sha256(self.target.read_bytes()), digest)
        self.assertEqual(self.target.read_bytes(), original)
        self.assertIn("ORIGINAL (0/5 files)", self.cli("--status"))
        self.assertIn("Backup verified", self.cli("--apply"))
        self.assertEqual(self.target.read_bytes(), patched)

    def test_corrupt_backup_and_missing_digest_leave_target_intact(self):
        self.cli("--apply")
        patched = self.target.read_bytes()
        self.digest_record.unlink()
        self.assertIn("SHA-256 record missing", self.cli("--restore", success=False))
        self.assertEqual(self.target.read_bytes(), patched)
        self.digest_record.write_text(f"{sha256(self.backup.read_bytes())}  app.asar\n", encoding="utf-8")
        self.backup.write_bytes(b"damaged")
        self.assertIn("Backup SHA-256 mismatch", self.cli("--restore", success=False))
        self.assertEqual(self.target.read_bytes(), patched)

    def test_invalid_offsets_and_truncated_header_fail_without_backup(self):
        write_fixture(self.target, SOURCES, invalid_offset=True)
        damaged = self.target.read_bytes()
        self.assertIn("Invalid ASAR entry bounds", self.cli("--apply", success=False))
        self.assertEqual(self.target.read_bytes(), damaged)
        self.assertFalse(self.backup.exists())
        self.target.write_bytes(b"\x04\x00\x00\x00")
        self.assertIn("Truncated ASAR header", self.cli("--status", success=False))

    def test_missing_or_ambiguous_anchors_never_write_a_backup(self):
        sources = dict(SOURCES)
        sources.pop("preload.js")
        write_fixture(self.target, sources)
        self.assertIn("Expected packed entry missing", self.cli("--dry-run", success=False))
        sources["preload.js"] = SOURCES["preload.js"]
        sources["menu.js"] += b"\nconst duplicate = { label: 'Docs', };\n"
        write_fixture(self.target, sources)
        original = self.target.read_bytes()
        self.assertIn("Ambiguous anchor for menu.docs", self.cli("--apply", success=False))
        self.assertEqual(self.target.read_bytes(), original)
        self.assertFalse(self.backup.exists())

    def test_partial_patch_is_reported_and_cannot_create_a_backup(self):
        write_fixture(self.target, {**SOURCES, "tray.js": MARKER + SOURCES["tray.js"]})
        partial = self.target.read_bytes()
        self.assertIn("PARTIAL (1/5 files)", self.cli("--status"))
        self.assertIn("Archive is partially patched", self.cli("--apply", success=False))
        self.assertEqual(self.target.read_bytes(), partial)
        self.assertFalse(self.backup.exists())

    def test_original_different_from_existing_backup_is_rejected(self):
        original = self.target.read_bytes()
        self.backup.write_bytes(b"archive from a different build")
        self.assertIn("Existing backup does not match", self.cli("--apply", success=False))
        self.assertEqual(self.target.read_bytes(), original)
        self.assertEqual(self.backup.read_bytes(), b"archive from a different build")

    def test_crlf_tray_anchor(self):
        source = SOURCES["tray.js"].replace(b"\n", b"\r\n")
        write_fixture(self.target, {**SOURCES, "tray.js": source})
        self.assertIn("tray.agentCount", self.cli("--dry-run"))

    def test_reapply_updates_from_verified_backup(self):
        original = self.target.read_bytes()
        self.cli("--apply")
        first_patched = self.target.read_bytes()
        self.assertIn("UP-TO-DATE", self.cli("--status"))
        output = self.cli("--reapply")
        self.assertIn("Re-applying from verified backup", output)
        self.assertEqual(self.target.read_bytes(), first_patched)
        self.assertEqual(self.backup.read_bytes(), original)

    def test_best_effort_skips_broken_main_process_anchors_and_keeps_preload(self):
        broken = dict(SOURCES)
        broken["menu.js"] = b"'use strict';\nmodule.exports = {};\n"
        broken.pop("tray.js")
        write_fixture(self.target, broken)
        # Strict mode fails with a hint to use --best-effort.
        strict = subprocess.run(
            [sys.executable, str(PATCHER), "--ag-dir", str(self.working), "--target-asar", str(self.target), "--apply"],
            capture_output=True, encoding="utf-8",
        )
        self.assertEqual(strict.returncode, 1)
        # Best-effort mode succeeds and still injects preload.js.
        resilient = subprocess.run(
            [sys.executable, str(PATCHER), "--ag-dir", str(self.working), "--target-asar", str(self.target),
             "--apply", "--best-effort"],
            capture_output=True, encoding="utf-8",
        )
        self.assertEqual(resilient.returncode, 0, resilient.stdout + resilient.stderr)
        self.assertIn("preload.rendererI18nInjected", resilient.stdout)
        self.assertIn("skipped:missing(dist/tray.js)", resilient.stdout)

    def test_macos_app_bundle_resolution_and_plist_version(self):
        app_bundle = self.working / "Antigravity.app"
        contents = app_bundle / "Contents"
        resources = contents / "Resources"
        resources.mkdir(parents=True)
        (contents / "Info.plist").write_text(
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n'
            '<plist version="1.0"><dict>'
            '<key>CFBundleShortVersionString</key><string>44.9.1-mac</string>'
            '</dict></plist>\n',
            encoding="utf-8",
        )
        mac_asar = resources / "app.asar"
        write_fixture(mac_asar, SOURCES)
        result = subprocess.run(
            [sys.executable, str(PATCHER), "--ag-dir", str(app_bundle), "--apply"],
            capture_output=True, encoding="utf-8",
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue((resources / "app.asar.bak.v44.9.1-mac").is_file())
        status = subprocess.run(
            [sys.executable, str(PATCHER), "--ag-dir", str(app_bundle), "--status"],
            capture_output=True, encoding="utf-8",
        )
        self.assertEqual(status.returncode, 0, status.stdout + status.stderr)
        self.assertIn("Antigravity version : 44.9.1-mac", status.stdout)
        self.assertIn("PATCHED (5/5 files)", status.stdout)

    def test_status_detects_ag_update_with_older_backup(self):
        self.cli("--apply")
        # Simulate Antigravity auto-updating to 44.10.0 with a fresh original app.asar.
        (self.working / "version").write_text("44.10.0\n", encoding="utf-8")
        write_fixture(self.target, SOURCES)
        status = self.cli("--status")
        self.assertIn("Antigravity version : 44.10.0", status)
        self.assertIn("ORIGINAL (0/5 files)", status)
        self.assertIn("app.asar.bak.v44.9.1", status)
        self.assertIn("appears to have updated", status)
        self.cli("--apply")
        self.assertTrue((self.working / "app.asar.bak.v44.10.0").is_file())

    def test_ensure_patched_is_noop_when_current_and_patches_after_update(self):
        self.cli("--apply")
        noop = self.cli("--ensure-patched")
        self.assertIn("already patched and up-to-date", noop)
        # Simulate AG auto-update replacing app.asar with a fresh unpatched build.
        (self.working / "version").write_text("44.10.0\n", encoding="utf-8")
        write_fixture(self.target, SOURCES)
        reapplied = self.cli("--ensure-patched")
        self.assertIn("needs localization update (apply)", reapplied)
        self.assertIn("PATCHED (5/5 files)", self.cli("--status"))

    def test_powershell_scripts_have_single_utf8_bom_and_status_shows_current_version(self):
        for name in ("install.ps1", "uninstall.ps1"):
            raw = (ROOT / name).read_bytes()
            self.assertTrue(raw.startswith(b"\xef\xbb\xbf"), name)
            self.assertFalse(raw[3:].startswith(b"\xef\xbb\xbf"), f"Duplicate BOM in {name}")
        self.cli("--apply")
        self.assertIn("Patch metadata      : v2.1.0", self.cli("--status"))


if __name__ == "__main__":
    unittest.main()
