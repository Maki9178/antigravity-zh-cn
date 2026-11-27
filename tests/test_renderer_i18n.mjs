import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import engine from '../src/renderer_i18n.js';

const dictionary = JSON.parse(readFileSync(new URL('../dict/zh-cn-dict.json', import.meta.url)));
const { compileDictionary, translateString, createI18nController } = engine;

class Node {
  childNodes = [];
  parentNode = null;

  constructor(document, type) {
    this.document = document || this;
    this.nodeType = type;
  }

  get parentElement() {
    return this.parentNode?.nodeType === 1 ? this.parentNode : null;
  }

  contains(node) {
    for (let current = node; current; current = current.parentNode) {
      if (current === this) return true;
    }
    return false;
  }

  append(node) {
    if (node.parentNode) {
      const siblings = node.parentNode.childNodes;
      siblings.splice(siblings.indexOf(node), 1);
    }
    node.parentNode = this;
    this.childNodes.push(node);
    this.document.emit({ type: 'childList', target: this, addedNodes: [node] });
    return node;
  }
}

class Text extends Node {
  constructor(document, value) {
    super(document, 3);
    this.value = value;
  }

  get nodeValue() { return this.value; }
  set nodeValue(value) {
    this.value = value;
    this.document.emit({ type: 'characterData', target: this });
  }
}

class Element extends Node {
  constructor(document, tagName, attributes) {
    super(document, 1);
    this.tagName = tagName.toUpperCase();
    this.attributes = new Map(Object.entries(attributes));
  }

  getAttribute(name) { return this.attributes.get(name) ?? null; }
  setAttribute(name, value) {
    this.attributes.set(name, value);
    this.document.emit({ type: 'attributes', target: this, attributeName: name });
  }

  matches(selectors) {
    return selectors.split(',').map((selector) => {
      const attr = /^\[([\w-]+)(?:([=*]+)'([^']*)')?\]$/.exec(selector);
      if (attr) {
        const value = this.getAttribute(attr[1]);
        if (attr[2] === '*=') return value?.includes(attr[3]);
        if (attr[2] === '=') return value === attr[3];
        return value !== null;
      }
      if (/^\.[\w-]+$/.test(selector)) return this.getAttribute('class')?.split(/\s+/).includes(selector.slice(1));
      if (/^[\w-]+$/.test(selector)) return selector.toUpperCase() === this.tagName;
      throw new SyntaxError(selector);
    }).some(Boolean);
  }
}

function setup({ title = '', debug = false } = {}) {
  const storage = new Map(debug ? [['ag_zh_cn_debug', '1']] : []);
  const frames = new Map();
  const records = [];
  const handlers = new Map();
  let activeObserver;
  let nextFrame = 0;
  const doc = new Node(null, 9);
  doc.readyState = 'complete';
  doc.emit = (record) => {
    const settings = activeObserver?.settings;
    if (!settings || !activeObserver.root.contains(record.target)) return;
    if (record.type === 'attributes' && !settings.attributeFilter.includes(record.attributeName)) return;
    records.push(record);
  };

  const element = (parent, tag, attributes = {}) => parent.append(new Element(doc, tag, attributes));
  const text = (parent, value) => parent.append(new Text(doc, value));
  doc.documentElement = element(doc, 'html');
  doc.head = element(doc.documentElement, 'head');
  doc.body = element(doc.documentElement, 'body');
  const titleText = text(element(doc.head, 'title'), title);
  Object.defineProperty(doc, 'title', {
    get: () => titleText.nodeValue,
    set: (value) => { titleText.nodeValue = value; },
  });
  doc.removeEventListener = () => {};

  const win = {
    localStorage: { getItem: (key) => storage.get(key), setItem: (key, value) => storage.set(key, value) },
    MutationObserver: class {
      constructor(callback) { this.callback = callback; }
      observe(root, settings) {
        this.root = root;
        this.settings = settings;
        activeObserver = this;
      }
      disconnect() {
        activeObserver = undefined;
        records.length = 0;
      }
    },
    requestAnimationFrame(callback) {
      frames.set(++nextFrame, callback);
      return nextFrame;
    },
    cancelAnimationFrame: (id) => frames.delete(id),
    addEventListener: (event, callback) => handlers.set(event, callback),
    removeEventListener: (event) => handlers.delete(event),
  };

  function flush() {
    let cycles = 0;
    while (records.length || frames.size) {
      assert.ok(++cycles < 10, 'mutations and animation frames must settle');
      if (records.length) activeObserver?.callback(records.splice(0));
      const callbacks = [...frames.values()];
      frames.clear();
      for (const callback of callbacks) callback();
    }
    return cycles;
  }

  const controller = createI18nController({ document: doc, window: win, dictionary });
  return { doc, element, text, controller, flush, handlers, storage };
}

test('exact phrases, anchored templates and original whitespace', () => {
  const compiled = compileDictionary(dictionary);
  assert.equal(translateString(' \tSettings\n ', compiled), ' \t设置\n ');
  assert.equal(translateString('3 tools called', compiled), '已调用 3 次工具');
  assert.equal(translateString('  Step 2 of 4  ', compiled), '  第 2 / 4 步  ');
  assert.equal(translateString('Permission Request', compiled), '权限请求');
  assert.equal(translateString('Type / for commands', compiled), '输入 / 查看命令');
  for (const value of ['Open the chest', 'Go', 'In', 'At', 'As', 'Settings applied to a file', '1 agent running later']) {
    assert.equal(translateString(value, compiled), null, value);
  }
});

test('translates home controls and the composer hint while preserving names and draft text', () => {
  const { doc, element, text, controller, flush } = setup();
  const greeting = text(element(doc.body, 'h1'), "Good to see you, 小 Maki. What's next?");
  const brand = text(element(doc.body, 'button'), 'Antigravity');
  const model = text(element(doc.body, 'button'), 'Gemini 4 Neon Medium');
  const workspace = text(element(doc.body, 'button'), "Maki's Chest");
  const hint = 'Ask anything, @ to mention, / for actions';
  const editor = element(doc.body, 'div', { contenteditable: 'true', class: 'ProseMirror' });
  const paragraph = element(editor, 'p', { 'data-placeholder': hint, title: 'Review' });
  paragraph.isContentEditable = true;
  const draft = text(paragraph, 'Review');
  const ignored = element(editor, 'p', { 'data-placeholder': 'Settings' });
  ignored.isContentEditable = true;
  controller.start();

  assert.equal(greeting.nodeValue, '很高兴见到你，小 Maki。接下来想做什么？');
  assert.equal(brand.nodeValue, 'Antigravity');
  assert.equal(model.nodeValue, 'Gemini 4 Neon Medium');
  assert.equal(workspace.nodeValue, "Maki's Chest");
  assert.equal(paragraph.getAttribute('data-placeholder'), '有问题，随便问；输入 @ 可添加提及，输入 / 可查看操作');
  assert.equal(paragraph.getAttribute('title'), 'Review');
  assert.equal(draft.nodeValue, 'Review');
  assert.equal(ignored.getAttribute('data-placeholder'), 'Settings');

  controller.toggle();
  assert.equal(paragraph.getAttribute('data-placeholder'), hint);
  controller.toggle();
  paragraph.setAttribute('data-placeholder', 'Settings');
  flush();
  assert.equal(paragraph.getAttribute('data-placeholder'), 'Settings');
});

test('translates all home greeting variants, with or without a display name', () => {
  const compiled = compileDictionary(dictionary);
  const greetings = [
    ['Hey Maki, what should we build today?', '你好，Maki。我们今天要构建什么？'],
    ['Welcome back, Maki. Where should we pick up?', '欢迎回来，Maki。想从哪里继续？'],
    ["Good to see you, Maki. What's next?", '很高兴见到你，Maki。接下来想做什么？'],
    ['Hey there, what should we build today?', '你好，我们今天要构建什么？'],
    ['Welcome back. Where should we pick up?', '欢迎回来。想从哪里继续？'],
    ["Good to see you. What's next?", '很高兴见到你。接下来想做什么？'],
  ];
  for (const [original, expected] of greetings) {
    assert.equal(translateString(original, compiled), expected);
  }
});

test('translates long exact settings descriptions while leaving arbitrary text alone', () => {
  const compiled = compileDictionary(dictionary);
  const longLabel = Object.keys(dictionary.exact).find((label) => label.startsWith('When toggled on, Antigravity will use your AI credits'));
  assert.ok(longLabel.length > 160);
  assert.equal(translateString(longLabel, compiled), dictionary.exact[longLabel]);
  assert.equal(translateString(longLabel + ' Anything else?', compiled), null);
});

test('protects source code, editors, terminals, user messages and form values', () => {
  const { doc, element, text, controller } = setup();
  const blocked = [
    ['pre', {}], ['code', {}], ['textarea', {}], ['div', { class: 'monaco-editor' }],
    ['div', { class: 'cm-editor' }], ['div', { class: 'xterm' }],
    ['div', { 'data-testid': 'assistant-message-content' }],
    ['div', { 'data-testid': 'terminal-output' }], ['div', { class: 'markdown-body' }],
    ['div', { contenteditable: 'plaintext-only' }], ['div', { role: 'textbox' }],
    ['div', { 'data-ag-zh-ignore': 'true' }], ['option', {}],
  ].map(([tag, attributes]) => {
    const outer = element(doc.body, tag, attributes);
    const inner = element(outer, 'span', { title: 'Open' });
    const input = element(outer, 'input', { placeholder: 'Search', value: 'Settings' });
    return [text(inner, 'Settings'), inner, input];
  });
  const textarea = element(doc.body, 'textarea', { placeholder: 'Ask anything...' });
  const value = text(textarea, 'Settings');
  const svg = element(doc.body, 'svg');
  svg.tagName = 'svg';
  const diagramText = text(element(svg, 'text'), 'Settings');
  const ordinary = text(element(doc.body, 'button'), 'Settings');
  controller.start();

  for (const [node, el, input] of blocked) {
    assert.equal(node.nodeValue, 'Settings');
    assert.equal(el.getAttribute('title'), 'Open');
    assert.equal(input.getAttribute('placeholder'), 'Search');
    assert.equal(input.getAttribute('value'), 'Settings');
  }
  assert.equal(value.nodeValue, 'Settings');
  assert.equal(diagramText.nodeValue, 'Settings');
  assert.equal(textarea.getAttribute('placeholder'), '有问题，随便问…');
  assert.equal(ordinary.nodeValue, '设置');
});

test('paths and URLs stay intact even with a broad override pattern', () => {
  const compiled = compileDictionary({ patterns: [{ pattern: '^.+$', replace: '已更改' }] });
  for (const value of [
    'C:\\tmp\\Settings', 'C:/tmp/Settings', '\\\\server\\share', '/etc', '/usr/local/bin',
    'dist/main.js', 'dist\\main.js', './Settings', '../Settings', '~/Settings',
    'config.json', '.env', 'https://a.invalid', 'file:///a', 'www.a.invalid',
    'Open ./config', 'Open C:\\Program Files\\Settings',
  ]) {
    assert.equal(translateString(value, compiled), null, value);
  }
});

test('toggle tracks the latest app value on reused nodes, attributes and document titles', () => {
  const { doc, element, text, controller, flush, handlers, storage } = setup({ title: 'Settings' });
  const button = element(doc.body, 'button', { 'aria-label': 'Open', title: 'Cancel' });
  const label = text(button, ' \tOpen ');
  controller.start();
  assert.equal(label.nodeValue, ' \t打开 ');
  assert.equal(button.getAttribute('aria-label'), '打开');
  assert.equal(doc.title, '设置');

  label.nodeValue = '\nClose\t';
  button.setAttribute('aria-label', 'Close');
  button.setAttribute('title', '');
  doc.title = 'Help';
  assert.equal(flush(), 2);
  assert.equal(label.nodeValue, '\n关闭\t');
  assert.equal(button.getAttribute('aria-label'), '关闭');
  assert.equal(button.getAttribute('title'), '');
  assert.equal(doc.title, '帮助');

  const hotkey = { ctrlKey: true, altKey: true, shiftKey: true, key: 'L' };
  handlers.get('keydown')({ ...hotkey, repeat: true });
  assert.equal(controller.isEnabled(), true);
  assert.equal(controller.toggle(), false);
  assert.equal(storage.get('ag_zh_cn_enabled'), '0');
  assert.equal(label.nodeValue, '\nClose\t');
  assert.equal(button.getAttribute('aria-label'), 'Close');
  assert.equal(doc.title, 'Help');
  label.nodeValue = 'Undocumented action';
  handlers.get('keydown')(hotkey);
  assert.equal(label.nodeValue, 'Undocumented action');
  controller.stop();
  assert.equal(handlers.has('keydown'), false);
  assert.equal(flush(), 0);
});

test('dictionary overrides retranslate and restore original values while retaining protections', () => {
  const { doc, element, text, controller, flush } = setup({ title: 'Settings' });
  const outer = element(doc.body, 'section');
  const label = text(outer, 'Settings');
  const button = element(outer, 'button', { title: 'Settings', 'aria-description': 'Help' });
  const code = text(element(doc.body, 'div', { class: 'monaco-editor' }), 'Settings');
  const count = text(outer, '2 artifacts');
  controller.start();

  controller.updateDictionary({
    exact: { Settings: '配置' },
    patterns: [{ pattern: '^(\\d+) artifacts$', replace: '$1 件产物' }, { pattern: '[', replace: '?' }],
    protectedSelectors: ['[', "[data-private='true']"],
    translatableAttributes: ['aria-description', 'value', ']'],
  });
  assert.equal(label.nodeValue, '配置');
  assert.equal(count.nodeValue, '2 件产物');
  assert.equal(code.nodeValue, 'Settings');
  assert.equal(doc.title, '配置');
  assert.equal(button.getAttribute('title'), 'Settings');
  assert.equal(button.getAttribute('aria-description'), '帮助');
  button.setAttribute('aria-description', 'Close');
  outer.setAttribute('data-private', 'true');
  flush();
  assert.equal(label.nodeValue, 'Settings');
  assert.equal(button.getAttribute('aria-description'), 'Close');

  outer.setAttribute('data-private', 'false');
  flush();
  assert.equal(label.nodeValue, '配置');
  assert.equal(button.getAttribute('aria-description'), '关闭');
  controller.updateDictionary({ exact: { Settings: 'Settings' } });
  assert.equal(label.nodeValue, 'Settings');
  assert.equal(doc.title, 'Settings');
  assert.equal(controller.toggle(), false);
  assert.equal(count.nodeValue, '2 artifacts');
});

test('coalesces nested mutations and restores translated nodes moved into a chat message', () => {
  const { doc, element, text, controller, flush } = setup();
  controller.start();
  const section = element(doc.body, 'section');
  const node = text(section, 'Settings');
  node.nodeValue = 'Help';
  assert.equal(flush(), 2);
  assert.equal(node.nodeValue, '帮助');
  const chat = element(doc.body, 'article', { 'data-testid': 'chat-message-body' });
  chat.append(node);
  flush();
  assert.equal(node.nodeValue, 'Help');
});

test('debug collects distinct untranslated UI strings and omits protected text and paths', () => {
  const { doc, element, text, controller } = setup({ debug: true });
  const ui = element(doc.body, 'button', { title: 'Unknown tooltip' });
  for (const value of ['Unknown label', 'Unknown label', 'Settings', 'Antigravity', 'src/ui.js', '已完成']) {
    text(ui, value);
  }
  text(element(doc.body, 'div', { 'data-testid': 'chat-message-body' }), 'Private reply');
  controller.start();
  assert.deepEqual(controller.getUntranslated(), ['Unknown label', 'Unknown tooltip']);
});

test('macOS Cmd+Option+Shift+L toggles even when Option produces a dead/special key', () => {
  const { doc, element, text, controller, handlers } = setup();
  const label = text(element(doc.body, 'button'), 'Settings');
  controller.start();
  assert.equal(label.nodeValue, '设置');
  handlers.get('keydown')({ metaKey: true, altKey: true, shiftKey: true, key: 'Ò', code: 'KeyL', repeat: false });
  assert.equal(controller.isEnabled(), false);
  assert.equal(label.nodeValue, 'Settings');
  handlers.get('keydown')({ metaKey: true, altKey: true, shiftKey: true, key: 'Ò', code: 'KeyL', repeat: false });
  assert.equal(controller.isEnabled(), true);
  assert.equal(label.nodeValue, '设置');
  controller.stop();
});

test('translates approval modes (including Turbo descriptions) and thinking effort controls', () => {
  const { doc, element, text, controller } = setup();
  const turboLabel = text(element(doc.body, 'span'), 'Turbo');
  const turboDesc = text(element(doc.body, 'span'), 'Run all commands without restrictions.');
  const defaultDesc = text(element(doc.body, 'span'), 'Ask before sensitive operations.');
  const reviewDesc = text(element(doc.body, 'span'), 'Every command requires approval.');
  const effortHeader = text(element(doc.body, 'span'), 'Thinking effort');
  const effortLevel = text(element(doc.body, 'span'), 'Medium');
  const effortTooltip = text(element(doc.body, 'div'),
    'Controls how much time and quota the model spends reasoning before responding. Higher effort improves accuracy on hard problems, at the cost of slower responses and higher quota use.');
  controller.start();
  assert.equal(turboLabel.nodeValue, '极速');
  assert.equal(turboDesc.nodeValue, '无限制运行所有命令。');
  assert.equal(defaultDesc.nodeValue, '敏感操作前询问。');
  assert.equal(reviewDesc.nodeValue, '每条命令都需要手动批准。');
  assert.equal(effortHeader.nodeValue, '思考强度');
  assert.equal(effortLevel.nodeValue, '中');
  assert.equal(effortTooltip.nodeValue, '控制模型在回复前投入多少时间和额度进行推理。更高的强度能提升复杂问题的准确率，但响应更慢且消耗更多额度。');
  controller.stop();
});

test('exact UI labels containing slashes translate while paths stay protected', () => {
  const { doc, element, text, controller } = setup();
  const slash1 = text(element(doc.body, 'span'), 'Allow/deny specific terminal commands.');
  const slash2 = text(element(doc.body, 'span'), 'Toggle Between Light/Dark Themes');
  const slash3 = text(element(doc.body, 'span'), 'Add to Chat/Quote');
  const pathNode = text(element(doc.body, 'span'), 'dist/main.js');
  controller.start();
  assert.equal(slash1.nodeValue, '允许或拒绝指定终端命令。');
  assert.equal(slash2.nodeValue, '切换浅色/深色主题');
  assert.equal(slash3.nodeValue, '添加到对话/引用');
  assert.equal(pathNode.nodeValue, 'dist/main.js');
  controller.stop();
});
