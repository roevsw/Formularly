/**
 * Plugin sandbox checks: manifest validation, URL policy, source auditing,
 * permission enforcement, storage isolation, approval and real worker
 * isolation through node:worker_threads.
 *
 * Run with `node --test tests/js/plugin-sandbox.test.mjs`.
 */
import test from 'node:test';
import assert from 'node:assert/strict';
import {
  createPluginHost,
  createMemoryStorage,
  validateManifest,
  validateTemplateSpec,
  validateSymbolSpec,
  describePermissions,
  resolvePluginUrl,
  fetchPluginSource,
  auditPluginSource,
  rewritePluginImports,
  extractImportSpecifiers,
  maskPluginSource,
  PluginSandboxError,
  DEFAULT_PLUGIN_PERMISSIONS,
  PLUGIN_STORAGE_LIMIT_BYTES,
} from '../../app/js/core/plugin-sandbox.js';
import { createNodeWorkerIsolateFactory } from './helpers/node-worker-isolate.mjs';

const BASE = 'http://localhost/app/index.html';

function trackingIsolateFactory() {
  const nodeFactory = createNodeWorkerIsolateFactory();
  const isolated = [];
  const factory = () => {
    const inner = nodeFactory();
    const entry = { terminated: 0 };
    isolated.push(entry);
    return {
      post(message) { inner.post(message); },
      onMessage(listener) { inner.onMessage(listener); },
      terminate() { entry.terminated += 1; inner.terminate(); },
    };
  };
  factory.isolated = isolated;
  return factory;
}

function makeHost(extra = {}) {
  const calls = [];
  const storage = extra.storage || createMemoryStorage();
  const isolateFactory = extra.isolateFactory || trackingIsolateFactory();
  const host = createPluginHost({
    api: {
      doc: { children: [{ type: 'math', id: 'doc-1' }] },
      latex: 'x^2 + 1',
      insertLatex(source) { calls.push(['insertLatex', source]); },
      insertTemplate(spec) { calls.push(['insertTemplate', spec]); },
      registerTemplate(spec) { calls.push(['registerTemplate', spec.id]); },
      registerSymbol(symbol) { calls.push(['registerSymbol', symbol.char]); },
      translate(format) { calls.push(['translate', format]); return `translated:${format}`; },
      render() { calls.push(['render']); return '<svg>ok</svg>'; },
      toast(message, type, ms) { calls.push(['toast', message, type, ms]); },
    },
    policy: {
      baseUrl: BASE,
      autoApprove: true,
      timeoutMs: 4000,
      ...(extra.policy || {}),
    },
    fetchImpl: extra.fetchImpl || sourceFetch(extra.sources || {}),
    isolateFactory,
    storage,
    onApproval: extra.onApproval,
    onRegister: extra.onRegister,
  });
  return { host, calls, storage, isolateFactory };
}

const PLUGIN_URL = 'http://localhost/app/plugins/sample.js';

function sourceFetch(sources, headers = {}) {
  return async (url) => {
    const key = String(url);
    const source = sources[key] ?? sources[new URL(key).pathname];
    if (source === undefined) {
      return { ok: false, status: 404, url: key, headers: { get: () => '' }, text: async () => '' };
    }
    const meta = typeof source === 'string' ? { body: source } : source;
    return {
      ok: meta.ok !== false,
      status: meta.status || 200,
      url: meta.url || key,
      headers: { get: name => (meta.headers && meta.headers[name.toLowerCase()]) || headers[name.toLowerCase()] || '' },
      text: async () => meta.body,
    };
  };
}

function pluginSource(manifest, extra = '') {
  return `export default {
    manifest: ${JSON.stringify(manifest)},
    async install(api) { ${extra} },
  };`;
}

// ---------------------------------------------------------------------------
// Manifest, templates and symbols
// ---------------------------------------------------------------------------
test('manifest: defaults to the three declarative permissions and normalises fields', () => {
  const result = validateManifest({ id: 'demo-pack', name: ' Demo Pack ', version: '1.2.3', description: ' Demo ', author: ' Author ' });
  assert.equal(result.ok, true);
  assert.deepEqual(result.manifest.permissions, [...DEFAULT_PLUGIN_PERMISSIONS]);
  assert.deepEqual(result.manifest.permissions, ['templates', 'symbols', 'notifications']);
  assert.deepEqual(result.manifest.allowedOrigins, []);
  assert.equal(result.manifest.name, 'Demo Pack');
  assert.equal(result.manifest.description, 'Demo');
  assert.equal(result.manifest.author, 'Author');
});

test('manifest: rejects malformed and unknown fields', () => {
  for (const bad of [null, [], 'x']) {
    const result = validateManifest(bad);
    assert.equal(result.ok, false);
    assert.ok(result.errors.some(line => line.includes('object')));
  }
  assert.equal(validateManifest({ id: 'bad id!', name: 'X', version: '1.0.0' }).ok, false);
  assert.equal(validateManifest({ id: 'ok', name: '', version: '1.0.0' }).ok, false);
  assert.equal(validateManifest({ id: 'ok', name: 'Name', version: 'one' }).ok, false);
  assert.equal(validateManifest({ id: 'ok', name: 'Name', version: 5 }).ok, false);
  const defaulted = validateManifest({ id: 'ok', name: 'Name' });
  assert.equal(defaulted.ok, true);
  assert.equal(defaulted.manifest.version, '1.0.0');
  assert.equal(validateManifest({ id: 'ok', name: 'Name', version: '1.0.0', permissions: ['teleport'] }).ok, false);
  assert.equal(validateManifest({ id: 'ok', name: 'Name', version: '1.0.0', permissions: 'templates' }).ok, false);
  assert.equal(validateManifest({ id: 'ok', name: 'Name', version: '1.0.0', permissions: ['network'] }).ok, false);
  assert.equal(validateManifest({ id: 'ok', name: 'Name', version: '1.0.0', allowedOrigins: ['ftp://example.org'] }).ok, false);
});

test('manifest: validates network origins and deduplicates them', () => {
  const result = validateManifest({
    id: 'net', name: 'Net', version: '1.0.0', permissions: ['network', 'network'],
    allowedOrigins: ['https://api.example.org/v1', 'https://api.example.org', 'http://localhost:8080/x'],
  });
  assert.equal(result.ok, true);
  assert.deepEqual(result.manifest.permissions, ['network']);
  assert.deepEqual(result.manifest.allowedOrigins, ['https://api.example.org', 'http://localhost:8080']);
  const descriptions = describePermissions(['templates', 'network']);
  assert.equal(descriptions.length, 2);
  assert.match(descriptions[1].description, /allowedOrigins/);
});

test('templates: validates required fields, payload limits and standard template definitions', () => {
  const simple = validateTemplateSpec({ id: 't1', name: 'T1', latex: 'x^2', category: 'plugins' });
  assert.equal(simple.ok, true);
  assert.equal(simple.spec.latex, 'x^2');
  assert.equal(validateTemplateSpec({ id: 't1', name: 'T1' }).ok, false);
  assert.equal(validateTemplateSpec({ id: 't 1', name: 'T1', latex: 'x' }).ok, false);
  assert.equal(validateTemplateSpec(null).ok, false);
  assert.equal(validateTemplateSpec({ id: 't1', name: 'T1', latex: 'x', slots: 99 }).ok, false);
  assert.equal(validateTemplateSpec({ id: 't1', name: 'T1', latex: 'x', props: () => ({}) }).ok, false);
  const standard = validateTemplateSpec({ id: 'fence', name: 'Fence', template: 'fence', props: { left: '(', right: ')' }, slots: 1 });
  assert.equal(standard.ok, true);
  assert.equal(standard.spec.props.left, '(');
});

test('symbols: validates character fields and keeps only known properties', () => {
  const result = validateSymbolSpec({ char: 'ℏ', name: 'PLANCK', latex: ['\\hbar'], tags: ['physics'], ignored: 'x' });
  assert.equal(result.ok, true);
  assert.deepEqual(result.spec.latex, ['\\hbar']);
  assert.equal(result.spec.ignored, undefined);
  assert.equal(validateSymbolSpec({ name: 'Missing char' }).ok, false);
  assert.equal(validateSymbolSpec({ char: 'x', latex: 'nope' }).ok, false);
  assert.equal(validateSymbolSpec({ char: 'x', latex: [1] }).ok, false);
  const minimal = validateSymbolSpec({ char: '★' });
  assert.equal(minimal.ok, true);
  assert.equal(minimal.spec.name, '★');
});

// ---------------------------------------------------------------------------
// URL policy and fetching
// ---------------------------------------------------------------------------
test('url policy: resolves relative and bare names, accepts https and localhost http', () => {
  assert.equal(resolvePluginUrl('./plugins/a.js', { baseUrl: BASE }), 'http://localhost/app/plugins/a.js');
  assert.equal(resolvePluginUrl('plugins/a.js', { baseUrl: BASE }), 'http://localhost/app/plugins/a.js');
  assert.equal(resolvePluginUrl('/plugins/a.json', { baseUrl: BASE }), 'http://localhost/plugins/a.json');
  assert.equal(resolvePluginUrl('https://plugins.example.org/pack.mjs', { baseUrl: BASE }), 'https://plugins.example.org/pack.mjs');
  assert.equal(resolvePluginUrl('http://127.0.0.1:8000/pack.js', { baseUrl: BASE }), 'http://127.0.0.1:8000/pack.js');
});

test('url policy: rejects unsafe schemes, remote http, credentials and non-plugin paths', () => {
  for (const bad of ['javascript:alert(1)//x.js', 'data:text/javascript,alert(1)', 'file:///tmp/x.js', 'http://example.org/x.js', 'https://example.org/x.html', 'https://user:pass@example.org/x.js', '']) {
    assert.throws(() => resolvePluginUrl(bad, { baseUrl: BASE }), PluginSandboxError, bad);
  }
  const allowed = { baseUrl: BASE, allowedOrigins: ['https://plugins.example.org'] };
  assert.equal(resolvePluginUrl('https://plugins.example.org/a.js', allowed), 'https://plugins.example.org/a.js');
  assert.throws(() => resolvePluginUrl('https://other.example.org/a.js', allowed), /allowlist/);
});

test('fetching: enforces size limits and rejects disallowed redirects', async () => {
  const big = 'x'.repeat(2048);
  await assert.rejects(
    () => fetchPluginSource('http://localhost/app/plugins/big.js', { fetchImpl: sourceFetch({ [PLUGIN_URL.replace('sample', 'big')]: big }), maxBytes: 100, policy: { baseUrl: BASE } }),
    error => error.code === 'E_SIZE',
  );
  await assert.rejects(
    () => fetchPluginSource('http://localhost/app/plugins/big.js', {
      fetchImpl: sourceFetch({ 'http://localhost/app/plugins/big.js': { body: 'x', headers: { 'content-length': '9999' } } }),
      maxBytes: 100, policy: { baseUrl: BASE },
    }),
    error => error.code === 'E_SIZE',
  );
  await assert.rejects(
    () => fetchPluginSource('http://localhost/app/plugins/redir.js', {
      fetchImpl: sourceFetch({ 'http://localhost/app/plugins/redir.js': { body: 'x', url: 'http://example.org/evil.js' } }),
      policy: { baseUrl: BASE },
    }),
    error => error.code === 'E_URL',
  );
  await assert.rejects(
    () => fetchPluginSource('http://localhost/app/plugins/missing.js', { fetchImpl: sourceFetch({}), policy: { baseUrl: BASE } }),
    error => error.code === 'E_FETCH',
  );
});

// ---------------------------------------------------------------------------
// Source audit and import rewriting
// ---------------------------------------------------------------------------
test('source audit: relative imports pass and cross-origin imports are rejected', () => {
  const relative = "import { helper } from './helper.js';\nexport default { manifest: {}, helper };";
  const report = auditPluginSource(relative, { baseUrl: PLUGIN_URL });
  assert.equal(report.ok, true);
  assert.equal(report.imports[0].url, 'http://localhost/app/plugins/helper.js');
  assert.throws(
    () => auditPluginSource("import x from 'https://evil.example/x.js';", { baseUrl: PLUGIN_URL }),
    error => error.code === 'E_IMPORT',
  );
  const manifest = { permissions: ['network'], allowedOrigins: ['https://cdn.example.org'] };
  assert.throws(
    () => auditPluginSource("import x from 'https://cdn.example.org/x.js';", { baseUrl: PLUGIN_URL, manifest }),
    error => error.code === 'E_IMPORT',
  );
});

test('source audit: dynamic imports must be literal and network APIs need permission', () => {
  assert.throws(() => auditPluginSource('const name = "./x.js"; import(name);', { baseUrl: PLUGIN_URL }), /string literal/);
  assert.doesNotThrow(() => auditPluginSource("import('./helper.js');", { baseUrl: PLUGIN_URL }));
  assert.throws(() => auditPluginSource('fetch("https://example.org");', { baseUrl: PLUGIN_URL, manifest: { permissions: [], allowedOrigins: [] } }), error => error.code === 'E_NETWORK');
  assert.doesNotThrow(() => auditPluginSource('fetch("https://example.org");', { baseUrl: PLUGIN_URL, manifest: { permissions: ['network'], allowedOrigins: ['https://example.org'] } }));
  assert.throws(() => auditPluginSource('new WebSocket("wss://x");', { baseUrl: PLUGIN_URL, manifest: { permissions: ['network'], allowedOrigins: ['https://x.example'] } }), error => error.code === 'E_API');
  assert.throws(() => auditPluginSource('importScripts("x.js");', { baseUrl: PLUGIN_URL }), /importScripts/);
  // Comments and strings are ignored, and property names are not treated as globals.
  assert.doesNotThrow(() => auditPluginSource('// fetch("x")\nconst text = "WebSocket"; const o = { fetch: 1 };', { baseUrl: PLUGIN_URL }));
  assert.doesNotThrow(() => auditPluginSource('const label = `fetch from the network`;', { baseUrl: PLUGIN_URL }));
});

test('imports: extraction and rewriting preserve the rest of the source', () => {
  const source = "import a from './a.js';\nimport './side.js';\nexport { b } from '../b.js';\nconst c = import('./c.js');";
  const specs = extractImportSpecifiers(source).map(entry => entry.specifier).sort();
  assert.deepEqual(specs, ['../b.js', './a.js', './c.js', './side.js']);
  const rewritten = rewritePluginImports(source, 'http://localhost/app/plugins/pack/main.js');
  assert.match(rewritten, /http:\/\/localhost\/app\/plugins\/pack\/a\.js/);
  assert.match(rewritten, /http:\/\/localhost\/app\/plugins\/pack\/side\.js/);
  assert.match(rewritten, /http:\/\/localhost\/app\/plugins\/b\.js/);
  assert.match(rewritten, /import\('http:\/\/localhost\/app\/plugins\/pack\/c\.js'\)/);
  const masked = maskPluginSource("const a = 'x'; // comment\nconst b = \"y\";\n/* block */ const c = 1;");
  assert.equal(masked.length, "const a = 'x'; // comment\nconst b = \"y\";\n/* block */ const c = 1;".length);
  assert.ok(!masked.includes('comment') && !masked.includes('block'));
  assert.ok(masked.includes('const'));
});

// ---------------------------------------------------------------------------
// Sandboxed module loading
// ---------------------------------------------------------------------------
test('module plugin: runs in a worker and registers templates, symbols and API calls', async () => {
  const source = `export default {
    manifest: { id: 'physics-demo', name: 'Physics Demo', version: '1.0.0', permissions: ['templates', 'symbols', 'notifications', 'document:write', 'document:read', 'render'] },
    async install(api) {
      await api.toast('installed', 'success');
      await api.insertLatex('a^2+b^2=c^2');
      api.registerTemplate({ id: 'from-api', name: 'From API', latex: 'x^2' });
      api.registerSymbol({ char: '★', name: 'STAR' });
      const latex = await api.getLatex();
      const doc = await api.getDoc();
      const rendered = await api.render();
      const translated = await api.translate('mathml');
      api.registerTemplate({ id: 'probe', name: 'Probe', latex: JSON.stringify({ latex, docId: doc.children[0].id, rendered, translated }) });
    },
    templates: [{ id: 'inline', name: 'Inline', latex: 'y = mx + c' }],
    symbols: [{ char: 'ℏ', name: 'HBAR' }],
  };`;
  const { host, calls, isolateFactory } = makeHost({ sources: { [PLUGIN_URL]: source } });
  const record = await host.loadFromUrl('./plugins/sample.js');
  assert.equal(record.manifest.id, 'physics-demo');
  assert.equal(record.sandboxed, true);
  assert.equal(record.kind, 'module');
  assert.deepEqual(record.permissions, ['templates', 'symbols', 'notifications', 'document:write', 'document:read', 'render']);
  assert.deepEqual(record.templates.map(entry => entry.id), ['from-api', 'probe', 'inline']);
  assert.deepEqual(record.symbols.map(entry => entry.char), ['★', 'ℏ']);
  assert.equal(record.warnings.length, 0);
  assert.deepEqual(calls.filter(entry => entry[0] === 'insertLatex'), [['insertLatex', 'a^2+b^2=c^2']]);
  assert.ok(calls.some(entry => entry[0] === 'toast' && entry[1] === 'installed'));
  const probe = JSON.parse(record.templates.find(entry => entry.id === 'probe').latex);
  assert.equal(probe.latex, 'x^2 + 1');
  assert.equal(probe.docId, 'doc-1');
  assert.equal(probe.rendered, '<svg>ok</svg>');
  assert.equal(probe.translated, 'translated:mathml');
  assert.equal(host.getPlugins().length, 1);
  assert.equal(isolateFactory.isolated[0].terminated, 1);
});

test('permissions: API calls outside the manifest are rejected and leave host state unchanged', async () => {
  const source = `export default {
    manifest: { id: 'locked', name: 'Locked', version: '1.0.0', permissions: ['templates'] },
    async install(api) {
      const outcomes = {};
      const attempt = async (name, fn) => { try { await fn(); outcomes[name] = 'allowed'; } catch (error) { outcomes[name] = error.message; } };
      await attempt('insertLatex', () => api.insertLatex('x'));
      await attempt('registerSymbol', () => api.registerSymbol({ char: '★' }));
      await attempt('getLatex', () => api.getLatex());
      await attempt('doc', () => api.doc);
      await attempt('render', () => api.render());
      await attempt('storage', () => api.storage.setItem('k', 'v'));
      await attempt('toast', () => api.toast('nope'));
      api.registerTemplate({ id: 'outcome', name: 'Outcome', latex: JSON.stringify(outcomes) });
    },
  };`;
  const { host, calls } = makeHost({ sources: { [PLUGIN_URL]: source } });
  const record = await host.loadFromUrl('./plugins/sample.js');
  const outcomes = JSON.parse(record.templates[0].latex);
  for (const key of ['insertLatex', 'registerSymbol', 'getLatex', 'doc', 'render', 'storage', 'toast']) {
    assert.match(outcomes[key], /Permission denied/, key);
  }
  assert.deepEqual(calls.filter(entry => ['insertLatex', 'registerSymbol', 'toast', 'render'].includes(entry[0])), []);
});

test('permissions: declarative templates or symbols without the matching permission fail cleanly', async () => {
  const decl = JSON.stringify({
    manifest: { id: 'decl-locked', name: 'Decl', version: '1.0.0', permissions: ['notifications'] },
    templates: [{ id: 't', name: 'T', latex: 'x' }],
  });
  const { host } = makeHost({ sources: { 'http://localhost/app/plugins/decl.json': decl } });
  await assert.rejects(() => host.loadFromUrl('./plugins/decl.json'), error => error.code === 'E_PERMISSION');
  const module = `export default {
    manifest: { id: 'mod-locked', name: 'Mod', version: '1.0.0', permissions: ['notifications'] },
    templates: [{ id: 't', name: 'T', latex: 'x' }],
  };`;
  const second = makeHost({ sources: { [PLUGIN_URL]: module } });
  await assert.rejects(() => second.host.loadFromUrl('./plugins/sample.js'), error => error.code === 'E_PERMISSION');
  assert.equal(second.host.getPlugins().length, 0);
});

test('approval: the permission summary is shown before installation and a refusal stops loading', async () => {
  const seen = [];
  const source = pluginSource({ id: 'needs-ok', name: 'Needs OK', version: '1.0.0', permissions: ['templates'] });
  const denied = makeHost({
    sources: { [PLUGIN_URL]: source },
    policy: { autoApprove: false },
    onApproval: async info => { seen.push(info); return false; },
  });
  await assert.rejects(() => denied.host.loadFromUrl('./plugins/sample.js'), error => error.code === 'E_DENIED');
  assert.equal(seen.length, 1);
  assert.equal(seen[0].manifest.id, 'needs-ok');
  assert.deepEqual(seen[0].permissions, ['templates']);
  assert.match(seen[0].sourceUrl, /sample\.js$/);
  assert.equal(seen[0].kind, 'module');
  assert.equal(denied.host.getPlugins().length, 0);
  assert.equal(denied.isolateFactory.isolated[0].terminated, 1);

  const accepted = makeHost({ sources: { [PLUGIN_URL]: source }, policy: { autoApprove: false }, onApproval: async () => true });
  const record = await accepted.host.loadFromUrl('./plugins/sample.js');
  assert.equal(record.manifest.id, 'needs-ok');

  const noHandler = makeHost({ sources: { [PLUGIN_URL]: source }, policy: { autoApprove: false } });
  await assert.rejects(() => noHandler.host.loadFromUrl('./plugins/sample.js'), error => error.code === 'E_DENIED');

  // Reading the permission summary does not consume the installation timeout.
  const slowApproval = makeHost({
    sources: { [PLUGIN_URL]: source },
    policy: { autoApprove: false, timeoutMs: 1500 },
    onApproval: async () => { await new Promise(resolve => setTimeout(resolve, 1800)); return true; },
  });
  const slowRecord = await slowApproval.host.loadFromUrl('./plugins/sample.js');
  assert.equal(slowRecord.manifest.id, 'needs-ok');
});

test('duplicate plugin ids are rejected', async () => {
  const source = pluginSource({ id: 'twice', name: 'Twice', version: '1.0.0', permissions: [] });
  const { host } = makeHost({ sources: { [PLUGIN_URL]: source } });
  await host.loadFromUrl('./plugins/sample.js');
  await assert.rejects(() => host.loadFromUrl('./plugins/sample.js'), error => error.code === 'E_DUPLICATE');
  assert.equal(host.getPlugins().length, 1);
});

test('errors: syntax failures, install failures and missing exports reject with clear codes', async () => {
  const hostFor = source => makeHost({ sources: { [PLUGIN_URL]: source } }).host;
  await assert.rejects(() => hostFor('export default { manifest: { id: "broken", name: "Broken", version: "1.0.0" }, install() { throw new Error("boom"); } };').loadFromUrl('./plugins/sample.js'), error => error.code === 'E_PLUGIN' && /boom/.test(error.message));
  await assert.rejects(() => hostFor('this is not javascript').loadFromUrl('./plugins/sample.js'), error => error.code === 'E_PLUGIN');
  await assert.rejects(() => hostFor('export default 42;').loadFromUrl('./plugins/sample.js'), error => /plugin object/.test(error.message));
  await assert.rejects(() => hostFor('export default { install() {} };').loadFromUrl('./plugins/sample.js'), error => error.code === 'E_MANIFEST');
});

test('timeouts: a plugin that never finishes is terminated and reports E_TIMEOUT', async () => {
  const source = `export default {
    manifest: { id: 'slow', name: 'Slow', version: '1.0.0' },
    install() { while (true) { /* keep busy */ } },
  };`;
  const { host, isolateFactory } = makeHost({ sources: { [PLUGIN_URL]: source }, policy: { timeoutMs: 250 } });
  const started = Date.now();
  await assert.rejects(() => host.loadFromUrl('./plugins/sample.js'), error => error.code === 'E_TIMEOUT');
  assert.ok(Date.now() - started < 3000);
  assert.equal(host.getPlugins().length, 0);
  assert.equal(isolateFactory.isolated[0].terminated, 1);
});

test('dependency-free plugin: classic registration and builder templates work in the sandbox', async () => {
  const classic = `EquationEditor.registerPlugin({
    manifest: { id: 'classic', name: 'Classic', version: '1.0.0', permissions: ['templates'] },
    templates: [{ id: 'built', name: 'Built', build: () => ({ type: 'math', children: [{ type: 'text', text: 'x' }] }) }],
  });`;
  const { host } = makeHost({ sources: { [PLUGIN_URL]: classic } });
  const record = await host.loadFromUrl('./plugins/sample.js');
  assert.equal(record.manifest.id, 'classic');
  assert.equal(record.templates[0].id, 'built');
  assert.equal(record.templates[0].ast.children[0].text, 'x');
});

// ---------------------------------------------------------------------------
// Declarative JSON plugins
// ---------------------------------------------------------------------------
test('data plugins: JSON plugins load without starting a sandbox worker', async () => {
  const payload = JSON.stringify({
    manifest: { id: 'constants', name: 'Constants', version: '1.0.0', permissions: ['templates', 'symbols', 'notifications'] },
    templates: [{ id: 'c-1', name: 'Speed of light', category: 'constants', categoryName: 'Constants', latex: 'c = 3.00 \\times 10^8' }],
    symbols: [{ char: 'λ', name: 'LAMBDA', latex: ['\\lambda'] }],
  });
  const isolateFactory = trackingIsolateFactory();
  const { host, calls } = makeHost({ sources: { 'http://localhost/app/plugins/constants.json': payload }, isolateFactory });
  const record = await host.loadFromUrl('./plugins/constants.json');
  assert.equal(record.manifest.id, 'constants');
  assert.equal(record.sandboxed, false);
  assert.equal(record.kind, 'json');
  assert.equal(record.templates[0].name, 'Speed of light');
  assert.equal(record.symbols[0].char, 'λ');
  assert.equal(isolateFactory.isolated.length, 0);
  assert.ok(calls.some(entry => entry[0] === 'registerTemplate' && entry[1] === 'c-1'));
  assert.ok(calls.some(entry => entry[0] === 'registerSymbol' && entry[1] === 'λ'));

  const badJson = makeHost({ sources: { 'http://localhost/app/plugins/bad.json': '{not json' } }).host;
  await assert.rejects(() => badJson.loadFromUrl('./plugins/bad.json'), error => error.code === 'E_PARSE');
  const badManifest = makeHost({ sources: { 'http://localhost/app/plugins/bad.json': JSON.stringify({ manifest: { id: 'x' } }) } }).host;
  await assert.rejects(() => badManifest.loadFromUrl('./plugins/bad.json'), error => error.code === 'E_MANIFEST');
  const badTemplate = makeHost({ sources: { 'http://localhost/app/plugins/bad.json': JSON.stringify({ manifest: { id: 'x', name: 'X', version: '1.0.0', permissions: ['templates'] }, templates: [{ id: 't', name: 'T' }] }) } }).host;
  await assert.rejects(() => badTemplate.loadFromUrl('./plugins/bad.json'), error => error.code === 'E_TEMPLATE');
});

// ---------------------------------------------------------------------------
// Isolation and storage
// ---------------------------------------------------------------------------
test('isolation: the worker has no page globals, local storage or process access', async () => {
  const source = `export default {
    manifest: { id: 'isolation-probe', name: 'Isolation Probe', version: '1.0.0', permissions: ['templates'] },
    async install(api) {
      const fetchFn = globalThis['fe' + 'tch'];
      let fetchMessage = 'not called';
      try { await fetchFn('https://example.org/'); fetchMessage = 'allowed'; }
      catch (error) { fetchMessage = error.message; }
      let xhrMessage = 'not called';
      try { new (globalThis['XML' + 'HttpRequest'])(); xhrMessage = 'allowed'; }
      catch (error) { xhrMessage = error.message; }
      const probe = {
        document: typeof document,
        localStorage: typeof localStorage,
        sessionStorage: typeof sessionStorage,
        'indexedDB': typeof globalThis['indexedDB'],
        'caches': typeof globalThis['caches'],
        windowStorage: typeof window.localStorage,
        process: typeof process,
        require: typeof require,
        parent: typeof window.parent,
        pageDocument: typeof window.document,
        fetch: fetchMessage,
        xhr: xhrMessage,
        protocol: typeof location !== 'undefined' ? location.protocol : 'none',
      };
      api.registerTemplate({ id: 'isolation', name: 'Isolation', latex: JSON.stringify(probe) });
    },
  };`;
  const { host } = makeHost({ sources: { [PLUGIN_URL]: source } });
  const record = await host.loadFromUrl('./plugins/sample.js');
  const probe = JSON.parse(record.templates[0].latex);
  for (const key of ['document', 'localStorage', 'sessionStorage', 'indexedDB', 'caches', 'windowStorage', 'process', 'require', 'parent', 'pageDocument']) {
    assert.equal(probe[key], 'undefined', key);
  }
  assert.match(probe.fetch, /blocked/);
  assert.match(probe.xhr, /not available/);
  assert.equal(probe.protocol, 'none');
});

test('network permission: fetch is allowed only for origins listed in the manifest', async () => {
  const source = `export default {
    manifest: { id: 'net-probe', name: 'Net Probe', version: '1.0.0', permissions: ['templates', 'network'], allowedOrigins: ['https://api.example.org'] },
    async install(api) {
      const results = {};
      for (const [name, url] of [['allowed', 'https://api.example.org/data.json'], ['other', 'https://other.example.org/data.json']]) {
        try { results[name] = await (await fetch(url)).text(); }
        catch (error) { results[name] = error.message; }
      }
      api.registerTemplate({ id: 'net', name: 'Net', latex: JSON.stringify(results) });
    },
  };`;
  const { host } = makeHost({ sources: { [PLUGIN_URL]: source } });
  const record = await host.loadFromUrl('./plugins/sample.js');
  const results = JSON.parse(record.templates[0].latex);
  assert.equal(results.allowed, 'test-fetch:https://api.example.org/data.json');
  assert.match(results.other, /not allowed/);
});

test('isolation: web storage globals are locked and timers keep working in the sandbox', async () => {
  const source = `export default {
    manifest: { id: 'storage-probe', name: 'Storage Probe', version: '1.0.0', permissions: ['templates'] },
    async install(api) {
      const probe = {
        local: typeof globalThis.localStorage,
        session: typeof globalThis.sessionStorage,
      };
      try { globalThis.localStorage = { setItem() {} }; } catch (error) { probe.assignError = error.name; }
      probe.localAfter = typeof globalThis.localStorage;
      const desc = Object.getOwnPropertyDescriptor(globalThis, 'localStorage');
      probe.writable = desc ? desc.writable : null;
      probe.configurable = desc ? desc.configurable : null;
      probe.hasGetter = !!(desc && typeof desc.get === 'function');
      probe.timer = await new Promise((resolve) => setTimeout(() => resolve('tick'), 5));
      api.registerTemplate({ id: 'storage-probe', name: 'Storage Probe', latex: JSON.stringify(probe) });
    },
  };`;
  const { host } = makeHost({ sources: { [PLUGIN_URL]: source } });
  const record = await host.loadFromUrl('./plugins/sample.js');
  const probe = JSON.parse(record.templates[0].latex);
  assert.equal(probe.local, 'undefined');
  assert.equal(probe.session, 'undefined');
  assert.equal(probe.localAfter, 'undefined');
  assert.equal(probe.writable, false);
  assert.equal(probe.configurable, false);
  assert.equal(probe.hasGetter, false);
  assert.equal(probe.timer, 'tick');
});

test('storage: data is namespaced per plugin and bounded by a quota', async () => {
  const source = `export default {
    manifest: { id: 'store-a', name: 'Store A', version: '1.0.0', permissions: ['storage', 'templates'] },
    async install(api) {
      await api.storage.setItem('shared', 'from-a');
      await api.storage.setItem('second', 'two');
      const keys = await api.storage.keys();
      const value = await api.storage.getItem('shared');
      await api.storage.removeItem('second');
      const afterRemove = await api.storage.keys();
      api.registerTemplate({ id: 'storage', name: 'Storage', latex: JSON.stringify({ keys: keys.sort(), value, afterRemove }) });
    },
  };`;
  const storage = createMemoryStorage();
  const { host } = makeHost({ sources: { [PLUGIN_URL]: source }, storage });
  const record = await host.loadFromUrl('./plugins/sample.js');
  const report = JSON.parse(record.templates[0].latex);
  assert.deepEqual(report.keys, ['second', 'shared']);
  assert.equal(report.value, 'from-a');
  assert.deepEqual(report.afterRemove, ['shared']);

  const second = pluginSource({ id: 'store-b', name: 'Store B', version: '1.0.0', permissions: ['storage', 'templates'] }, "const v = await api.storage.getItem('shared'); api.registerTemplate({ id: 'b', name: 'B', latex: String(v) });");
  const secondHost = makeHost({ sources: { [PLUGIN_URL]: second }, storage });
  const recordB = await secondHost.host.loadFromUrl('./plugins/sample.js');
  assert.equal(recordB.templates[0].latex, 'null');

  const huge = 'x'.repeat(PLUGIN_STORAGE_LIMIT_BYTES + 10);
  const quotaSource = pluginSource({ id: 'store-big', name: 'Store Big', version: '1.0.0', permissions: ['storage', 'templates'] },
    `try { await api.storage.setItem('big', ${JSON.stringify(huge)}); } catch (error) { api.registerTemplate({ id: 'quota', name: 'Quota', latex: error.code }); }`);
  const quotaHost = makeHost({ sources: { [PLUGIN_URL]: quotaSource }, storage: createMemoryStorage() });
  const quotaRecord = await quotaHost.host.loadFromUrl('./plugins/sample.js');
  assert.equal(quotaRecord.templates[0].latex, 'E_QUOTA');
});

test('host: plugin listing, lookup and termination bookkeeping stay consistent', async () => {
  const source = pluginSource({ id: 'list-check', name: 'List Check', version: '2.0.0', permissions: ['templates'] });
  const factory = trackingIsolateFactory();
  const { host } = makeHost({ sources: { [PLUGIN_URL]: source }, isolateFactory: factory });
  const record = await host.loadFromUrl('./plugins/sample.js');
  assert.equal(host.getPlugin('list-check'), record);
  assert.equal(host.getPlugin('missing'), null);
  assert.equal(host.getPlugins()[0].manifest.version, '2.0.0');
  assert.equal(factory.isolated.length, 1);
  assert.equal(factory.isolated[0].terminated, 1);
});
