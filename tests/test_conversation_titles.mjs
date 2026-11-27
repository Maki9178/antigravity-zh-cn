import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { EventEmitter } from 'node:events';
import test from 'node:test';
import { runInNewContext } from 'node:vm';

const source = readFileSync(new URL('../src/conversation_titles.js', import.meta.url), 'utf8');
const { titlePrompt, parseTitle, preferredTitleModel, firstIndexedRequest } = runInNewContext(
  source + '\n({ titlePrompt, parseTitle, preferredTitleModel, firstIndexedRequest })',
  { Buffer },
);

test('first request determines title language even when the existing title differs', () => {
  const prompt = titlePrompt('Explain how Nginx works. '.repeat(200), '检查 Nginx 配置');
  assert.match(prompt, /in the language of the first request/);
  assert.match(prompt, /Use Simplified Chinese for Chinese requests/);
  assert.match(prompt, /action verb/);
  const input = JSON.parse(prompt.split('\n').at(-1));
  assert.equal(Array.from(input.firstRequest).length, 320);
  assert.equal(input.existingTitle, '检查 Nginx 配置');
});

test('accepts short single-line titles across languages', () => {
  assert.equal(parseTitle('{"title":"排查 Nginx 502 错误。"}'), '排查 Nginx 502 错误');
  assert.equal(parseTitle('{"title":"Troubleshoot Nginx 502"}'), 'Troubleshoot Nginx 502');
  assert.equal(parseTitle('{"title":"排查 Nginx 502"}', 'Troubleshoot Nginx 502'), null);
  assert.equal(parseTitle('{"title":"DNS の仕組みを説明"}'), 'DNS の仕組みを説明');
  for (const value of [
    'Troubleshoot Nginx',
    '{"title":"?"}',
    '{"title":"排查\\n配置"}',
    JSON.stringify({ title: '检查配置'.repeat(40) }),
    '{"title":"**排查**"}',
  ]) {
    assert.equal(parseTitle(value), null);
  }
});

test('uses UTF-8 offsets to read the first request and ignores follow-ups', () => {
  const first = '解释 DNS 缓存\n';
  const offsets = Buffer.from(JSON.stringify([[0, 0], [3, Buffer.byteLength(first)]]));
  const row = { body: first + 'Explain DNS diagnostics next', user_step_byte_offsets: offsets };
  assert.equal(firstIndexedRequest(row), first.trim());
  assert.equal(firstIndexedRequest({ ...row, user_step_byte_offsets: Buffer.from('bad') }), '');
});

test('selects the first-party lightweight Gemini model when available', () => {
  const clientModelConfigs = [
    { label: 'Gemini 4 Flash', disabled: true, modelOrAlias: { model: 'MODEL_GOOGLE_DISABLED' } },
    { label: 'Claude', modelOrAlias: { model: 'MODEL_CUSTOM_CLAUDE' } },
    { label: 'Gemini 4 Neon', modelOrAlias: { model: 'MODEL_PLACEHOLDER_M1' } },
    { label: 'Gemini 4 Hydrogen', modelOrAlias: { model: 'MODEL_PLACEHOLDER_M2' } },
  ];
  assert.equal(preferredTitleModel({ clientModelConfigs }), 'MODEL_PLACEHOLDER_M2');
});

test('preserves existing and user-renamed conversations and persists a new generated title', async () => {
  const oldId = '1b7d87ad-0000-4000-8000-0ee1f1d75043';
  const manualId = '1b7d87ad-0001-4000-8000-0ee1f1d75043';
  const newId = '1b7d87ad-0002-4000-8000-0ee1f1d75043';
  const rows = [{ conversation_id: oldId, title: 'Existing title' }];
  const requests = [];
  let tick;
  let quit;
  let observe;

  class Database {
    prepare(sql) {
      if (sql.includes('WHERE source')) return { all: () => rows };
      if (sql.includes('FROM conversations_fts')) {
        return { get: () => ({ body: '排查 Nginx 502 为什么出现', user_step_byte_offsets: Buffer.from('[[0,0]]') }) };
      }
      if (sql.includes('WHERE conversation_id')) return { get: (id) => rows.find((row) => row.conversation_id === id) };
      return { all: () => rows.slice() };
    }

    close() {}
  }

  const response = {
    GetCascadeModelConfigs: { clientModelConfigs: [{ label: 'Gemini Flash', modelOrAlias: { model: 3 } }] },
    GetModelResponse: { response: '{"title":"排查 Nginx 502 错误"}' },
    UpdateConversationAnnotations: {},
  };

  const modules = {
    electron: {
      app: { once: (_, callback) => { quit = callback; } },
      session: { defaultSession: { webRequest: {
        onBeforeRequest: (_, callback) => { observe = callback; },
      } } },
    },
    'node:sqlite': { DatabaseSync: Database },
    '@bufbuild/protobuf/wire': {},
    'node:path': { join: (...parts) => parts.join('/') },
    'node:os': { homedir: () => '/fake' },
    'node:https': {
      request(options, callback) {
        const req = new EventEmitter();
        req.end = (body) => {
          const name = options.path.split('/').pop();
          requests.push({ name, body: JSON.parse(body), host: options.hostname });
          const res = new EventEmitter();
          res.statusCode = 200;
          res.setEncoding = () => {};
          callback(res);
          res.emit('data', JSON.stringify(response[name]));
          res.emit('end');
          req.emit('close');
        };
        return req;
      },
    },
    './authBootstrap': { getActiveLsPort: () => 12345, getActiveLsCsrfToken: () => 'mock' },
    './actuator/pinnedLsCert': { PINNED_LS_CERTS_PEM: ['mock'] },
  };

  runInNewContext(source + '\nstartConversationTitles()', {
    require: (name) => modules[name],
    process: { env: {} },
    Buffer,
    URL,
    console,
    setInterval: (fn) => { tick = fn; return { unref() {} }; },
    clearInterval() {},
    setTimeout,
    clearTimeout,
  });
  rows.push({ conversation_id: manualId, title: 'My title' }, { conversation_id: newId, title: 'Nginx 502 troubleshooting' });
  const checkEdit = (cascadeId, annotations) => observe({
    url: 'https://127.0.0.1:12345/exa.language_server_pb.LanguageServerService/UpdateConversationAnnotations',
    method: 'POST',
    webContentsId: 2,
    uploadData: [{ bytes: Buffer.from(JSON.stringify({ cascadeIds: [cascadeId], annotations })) }],
  }, (decision) => assert.equal(decision.cancel, false));
  checkEdit(manualId, { title: 'My title' });
  checkEdit(newId, { lastUserViewTime: '2026-11-27T00:00:00Z' });
  await tick();
  await tick();
  quit();

  assert.deepEqual(requests.map((request) => request.name), [
    'GetCascadeModelConfigs', 'GetModelResponse', 'UpdateConversationAnnotations',
  ]);
  assert.ok(requests.every((request) => request.host === '127.0.0.1'));
  assert.deepEqual(requests[2].body, {
    cascadeIds: [newId],
    annotations: { title: '排查 Nginx 502 错误' },
    mergeAnnotations: true,
  });
});

test('retries with fallback model after transient title model failure', async () => {
  const newId = '1b7d87ad-0003-4000-8000-0ee1f1d75043';
  const rows = [];
  const modelsUsed = [];
  let renamed = null;
  let tick;
  let quit;
  let now = 1_000_000;

  class Database {
    prepare(sql) {
      if (sql.includes('WHERE source')) return { all: () => rows };
      if (sql.includes('FROM conversations_fts')) {
        return { get: () => ({ body: '优化构建脚本性能', user_step_byte_offsets: Buffer.from('[[0,0]]') }) };
      }
      if (sql.includes('WHERE conversation_id')) return { get: (id) => rows.find((row) => row.conversation_id === id) };
      return { all: () => [] };
    }
    close() {}
  }

  const modules = {
    electron: {
      app: { once: (_, callback) => { quit = callback; } },
      session: { defaultSession: { webRequest: { onBeforeRequest() {} } } },
    },
    'node:sqlite': { DatabaseSync: Database },
    '@bufbuild/protobuf/wire': {},
    'node:fs': { readFileSync: () => { throw Object.assign(new Error('ENOENT'), { code: 'ENOENT' }); } },
    'node:path': { join: (...parts) => parts.join('/') },
    'node:os': { homedir: () => '/fake' },
    'node:https': {
      request(options, callback) {
        const req = new EventEmitter();
        req.end = (body) => {
          const name = options.path.split('/').pop();
          const parsed = JSON.parse(body);
          const res = new EventEmitter();
          res.setEncoding = () => {};
          if (name === 'GetCascadeModelConfigs') {
            res.statusCode = 200;
            callback(res);
            res.emit('data', JSON.stringify({
              clientModelConfigs: [
                { label: 'Gemini Flash', modelOrAlias: { model: 'MODEL_GOOGLE_FLASH' } },
                { label: 'Gemini Pro', modelOrAlias: { model: 'MODEL_GOOGLE_PRO' } },
              ],
            }));
            res.emit('end');
          } else if (name === 'GetModelResponse') {
            modelsUsed.push(parsed.model);
            if (modelsUsed.length === 1) {
              res.statusCode = 503;
              res.resume = () => {};
              callback(res);
            } else {
              res.statusCode = 200;
              callback(res);
              res.emit('data', JSON.stringify({ response: '{"title":"优化构建脚本性能"}' }));
              res.emit('end');
            }
          } else if (name === 'UpdateConversationAnnotations') {
            renamed = parsed.annotations.title;
            res.statusCode = 200;
            callback(res);
            res.emit('data', '{}');
            res.emit('end');
          }
          req.emit('close');
        };
        return req;
      },
    },
    './authBootstrap': { getActiveLsPort: () => 12345, getActiveLsCsrfToken: () => 'mock' },
    './actuator/pinnedLsCert': { PINNED_LS_CERTS_PEM: ['mock'] },
  };

  const FakeDate = class extends Date {
    static now() { return now; }
  };

  runInNewContext(source + '\nstartConversationTitles()', {
    require: (name) => modules[name],
    process: { env: {} },
    Buffer,
    URL,
    Date: FakeDate,
    console: { warn() {} },
    setInterval: (fn) => { tick = fn; return { unref() {} }; },
    clearInterval() {},
    setTimeout,
    clearTimeout,
  });

  rows.push({ conversation_id: newId, title: 'Optimize build script' });
  await tick(); // First attempt fails on MODEL_GOOGLE_FLASH
  assert.deepEqual(modelsUsed, ['MODEL_GOOGLE_FLASH']);
  assert.equal(renamed, null);

  await tick(); // Still within backoff window, should not retry yet
  assert.deepEqual(modelsUsed, ['MODEL_GOOGLE_FLASH']);

  now += 15_000; // Advance past 10s backoff
  await tick(); // Second attempt falls back to MODEL_GOOGLE_PRO and succeeds
  quit();

  assert.deepEqual(modelsUsed, ['MODEL_GOOGLE_FLASH', 'MODEL_GOOGLE_PRO']);
  assert.equal(renamed, '优化构建脚本性能');
});

test('can be disabled via AG_ZH_AUTO_TITLE=0', () => {
  let dbOpened = false;
  const modules = {
    electron: { app: { once() {} }, session: { defaultSession: { webRequest: { onBeforeRequest() {} } } } },
    'node:sqlite': { DatabaseSync: class { constructor() { dbOpened = true; } } },
    '@bufbuild/protobuf/wire': {},
    'node:path': { join: (...parts) => parts.join('/') },
    'node:os': { homedir: () => '/fake' },
    'node:https': { request() {} },
    './authBootstrap': { getActiveLsPort: () => 12345, getActiveLsCsrfToken: () => 'mock' },
    './actuator/pinnedLsCert': { PINNED_LS_CERTS_PEM: ['mock'] },
  };
  runInNewContext(source + '\nstartConversationTitles()', {
    require: (name) => modules[name],
    process: { env: { AG_ZH_AUTO_TITLE: '0' } },
    Buffer,
    URL,
    console,
    setInterval: () => ({ unref() {} }),
    clearInterval() {},
    setTimeout,
    clearTimeout,
  });
  assert.equal(dbOpened, false);
});

test('strips leading, inline, and trailing URLs/code so Chinese requests still produce Chinese titles', () => {
  const longUrl = 'https://example.com/docs/' + 'very-long-english-path-segment/'.repeat(15) + '?query=1';
  const cases = [
    `${longUrl}\n帮我总结这篇文档的核心结论`,
    `请参考 https://github.com/org/repo/pull/1234 分析一下改动风险`,
    `检查这个配置有没有问题 https://developer.mozilla.org/en-US/docs/Web/HTTP/Headers`,
    '```ts\nconst server = createServer({ port: 8080 });\n```\n帮我给这段代码加上超时控制',
  ];
  for (const req of cases) {
    const prompt = titlePrompt(req, 'Summarize documentation');
    assert.match(prompt, /MUST write the title in Simplified Chinese/);
    const input = JSON.parse(prompt.split('\n').at(-1));
    assert.match(input.firstRequest, /[\u4e00-\u9fff]/);
    // Rejects an English-only title when the request contains Chinese prose.
    assert.equal(parseTitle('{"title":"Summarize documentation"}', req), null);
    // Accepts a Chinese title.
    assert.equal(parseTitle('{"title":"总结文档核心结论"}', req), '总结文档核心结论');
  }
});

test('tray menu toggles automatic conversation titles and persists preference', () => {
  const inserted = [];
  const files = new Map();
  let intervalCalls = 0;

  const modules = {
    electron: {
      app: { once() {} },
      session: { defaultSession: { webRequest: { onBeforeRequest() {} } } },
    },
    'node:sqlite': { DatabaseSync: class { prepare() { return { all: () => [], get: () => null }; } close() {} } },
    '@bufbuild/protobuf/wire': {},
    'node:fs': {
      existsSync: (p) => files.has(p),
      mkdirSync() {},
      readFileSync: (p) => {
        if (!files.has(p)) throw Object.assign(new Error('ENOENT'), { code: 'ENOENT' });
        return files.get(p);
      },
      writeFileSync: (p, content) => { files.set(p, content); },
      renameSync: (from, to) => { files.set(to, files.get(from)); files.delete(from); },
    },
    'node:path': { join: (...parts) => parts.join('/') },
    'node:os': { homedir: () => '/fake' },
    'node:https': { request() {} },
    './authBootstrap': { getActiveLsPort: () => 0, getActiveLsCsrfToken: () => '' },
    './actuator/pinnedLsCert': { PINNED_LS_CERTS_PEM: ['mock'] },
    './tray': {
      insertTrayMenuItem(pos, opts) {
        inserted.push({ pos, opts });
      },
    },
  };

  runInNewContext(source + '\nstartConversationTitles()', {
    require: (name) => modules[name],
    process: { env: {}, pid: 42 },
    Buffer,
    URL,
    console,
    setInterval: () => { intervalCalls += 1; return { unref() {} }; },
    clearInterval() {},
    setTimeout,
    clearTimeout,
  });

  assert.equal(inserted.length, 1);
  assert.equal(inserted[0].pos, 2);
  assert.equal(inserted[0].opts.id, 'ag-zh-auto-title');
  assert.equal(inserted[0].opts.checked, true);
  assert.equal(intervalCalls, 1);

  inserted[0].opts.click({ checked: false });
  assert.deepEqual(JSON.parse(files.get('/fake/.gemini/antigravity/zh-cn-override.json')), { autoTitle: false });

  inserted[0].opts.click({ checked: true });
  assert.deepEqual(JSON.parse(files.get('/fake/.gemini/antigravity/zh-cn-override.json')), { autoTitle: true });
});
