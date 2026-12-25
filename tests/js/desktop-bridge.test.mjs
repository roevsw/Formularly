import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import {
  desktopBridge,
  isNativeWindow,
  bytesToBase64,
  base64ToBytes,
  saveWithNativeDialog,
  openWithNativeDialog,
  openNativeWindow,
  printNative,
  exitNative,
} from '../../app/js/ui/desktop-bridge.js';

test('the bridge is only reported inside the native window shell', () => {
  assert.equal(desktopBridge({}), null);
  assert.equal(isNativeWindow({ formularlyDesktop: { isNative: false } }), false);
  const api = { isNative: true };
  assert.equal(desktopBridge({ formularlyDesktop: api }), api);
  assert.equal(isNativeWindow({ formularlyDesktop: api }), true);
});

test('base64 helpers round-trip bytes', () => {
  const bytes = new Uint8Array([0, 1, 2, 120, 94, 50, 255]);
  assert.deepEqual(base64ToBytes(bytesToBase64(bytes)), bytes);
  assert.equal(bytesToBase64(new TextEncoder().encode('x^2')), 'eF4y');
  assert.equal(new TextDecoder().decode(base64ToBytes('eF4y')), 'x^2');
});

test('saveWithNativeDialog sends utf8 text and bytes in the right encoding', async () => {
  const calls = [];
  const api = { isNative: true, saveFile: async payload => { calls.push(payload); return { ok: true, path: '/home/user/eq.eqe' }; } };
  const text = await saveWithNativeDialog(api, {
    suggestedName: 'My Equation.eqe',
    title: 'Save equation',
    data: '{"ast":{}}',
    filters: [{ name: 'Formularly equation', extensions: ['eqe'] }],
  });
  assert.deepEqual(text, { supported: true, ok: true, canceled: false, path: '/home/user/eq.eqe' });
  assert.equal(calls[0].encoding, 'utf8');
  assert.equal(calls[0].data, '{"ast":{}}');
  assert.equal(calls[0].suggestedName, 'My Equation.eqe');
  assert.equal(calls[0].filters.length, 1);

  await saveWithNativeDialog(api, { suggestedName: 'picture.png', data: new Uint8Array([1, 2, 3]) });
  assert.equal(calls[1].encoding, 'base64');
  assert.equal(calls[1].data, bytesToBase64(new Uint8Array([1, 2, 3])));
});

test('saveWithNativeDialog reports cancel and failure without claiming success', async () => {
  const api = { isNative: true, saveFile: async () => ({ ok: false, canceled: true }) };
  assert.deepEqual(await saveWithNativeDialog(api, { data: 'x' }), { supported: true, ok: false, canceled: true, error: '' });
  const failing = { isNative: true, saveFile: async () => ({ ok: false, error: 'disk full' }) };
  assert.deepEqual(await saveWithNativeDialog(failing, { data: 'x' }), { supported: true, ok: false, canceled: false, error: 'disk full' });
  assert.equal((await saveWithNativeDialog(null, { data: 'x' })).supported, false);
});

test('openWithNativeDialog decodes the selected files', async () => {
  const api = {
    isNative: true,
    openFile: async payload => {
      assert.equal(payload.title, 'Open equation');
      assert.equal(payload.multiple, false);
      return { ok: true, files: [{ name: 'eq.eqe', path: '/tmp/eq.eqe', size: 3, mime: 'application/json', encoding: 'base64', data: 'eF4y' }] };
    },
  };
  const result = await openWithNativeDialog(api, { title: 'Open equation', filters: [{ name: 'Formularly', extensions: ['eqe'] }] });
  assert.equal(result.ok, true);
  assert.equal(result.files.length, 1);
  assert.equal(result.files[0].name, 'eq.eqe');
  assert.equal(new TextDecoder().decode(result.files[0].bytes), 'x^2');
  const canceled = await openWithNativeDialog({ isNative: true, openFile: async () => ({ ok: false, canceled: true }) });
  assert.deepEqual(canceled, { supported: true, ok: false, canceled: true, files: [], error: '' });
  assert.equal((await openWithNativeDialog(null)).supported, false);
});

test('window, print and exit helpers forward their requests', async () => {
  const seen = [];
  const api = {
    isNative: true,
    openWindow: async payload => { seen.push(['openWindow', payload]); return { ok: true, windowId: 4 }; },
    print: async () => { seen.push(['print', null]); return { ok: true }; },
    exit: async () => { seen.push(['exit', null]); return { ok: true }; },
  };
  assert.deepEqual(await openNativeWindow(api, '#focus=calculator', { title: 'Calculator', width: 640, height: 480 }), { supported: true, ok: true, windowId: 4 });
  assert.deepEqual(seen[0], ['openWindow', { url: '#focus=calculator', title: 'Calculator', width: 640, height: 480 }]);
  assert.deepEqual(await openNativeWindow(api, { url: '/index.html?focus=editor' }), { supported: true, ok: true, windowId: 4 });
  assert.deepEqual(await printNative(api), { supported: true, ok: true });
  assert.deepEqual(await exitNative(api), { supported: true, ok: true });
  assert.deepEqual(seen.map(entry => entry[0]), ['openWindow', 'openWindow', 'print', 'exit']);
  assert.equal((await openNativeWindow(null, '#x')).supported, false);
  assert.equal((await printNative(null)).supported, false);
  assert.equal((await exitNative(null)).supported, false);
});

// ---------------------------------------------------------------------------
// Focus-window bridge (app/js/desktop-bridge.js)
// ---------------------------------------------------------------------------

const focusWindowCalls = { open: [] };
let focusWindowOpenResult = { focus() {} };

const focusFakeWindow = {
  open(url, target, features) {
    focusWindowCalls.open.push({ url, target, features });
    return focusWindowOpenResult;
  },
};

globalThis.window = focusFakeWindow;
globalThis.location = { href: 'http://127.0.0.1:8123/' };

const focusBridge = await import('../../app/js/desktop-bridge.js');

function resetFocusBridge() {
  focusWindowCalls.open.length = 0;
  focusWindowOpenResult = { focus() {} };
  globalThis.window = focusFakeWindow;
}

function useFocusFetch(handler) {
  globalThis.fetch = async (url, init) => handler(url, init);
}

function focusJsonResponse(status, value) {
  return new Response(JSON.stringify(value), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

test('focus bridge: tools, labels, sizes and address shape match the native definition', () => {
  const source = fs.readFileSync(new URL('../../native/crates/formularly-core/src/focus.rs', import.meta.url), 'utf8');
  const toolsBlock = /pub const FOCUS_TOOLS: \[&str; \d+\] = \[([\s\S]*?)\];/.exec(source);
  assert.ok(toolsBlock, 'FOCUS_TOOLS table found in focus.rs');
  const rustTools = [...toolsBlock[1].matchAll(/"([a-z]+)"/g)].map(match => match[1]);
  assert.deepEqual([...focusBridge.FOCUS_TOOLS], rustTools);
  assert.equal(focusBridge.FOCUS_TOOLS.length, 9);

  const labelsBlock = /pub const FOCUS_TOOL_LABELS: \[\(&str, &str\); \d+\] = \[([\s\S]*?)\];/.exec(source);
  assert.ok(labelsBlock, 'FOCUS_TOOL_LABELS table found in focus.rs');
  const rustLabels = {};
  for (const match of labelsBlock[1].matchAll(/\("([a-z]+)", "([^"]+)"\)/g)) {
    rustLabels[match[1]] = match[2];
  }
  assert.deepEqual({ ...focusBridge.FOCUS_TOOL_LABELS }, rustLabels);
  assert.equal(focusBridge.focusWindowTitle('calculator'), 'Calculator — Formularly');
  assert.equal(focusBridge.focusToolLabel('periodic'), 'Periodic table');
  assert.equal(focusBridge.focusToolLabel('catalog'), 'Formularly');

  const sizesBlock = /pub const FOCUS_WINDOW_SIZES: \[\(&str, u32, u32\); \d+\] = \[([\s\S]*?)\];/.exec(source);
  assert.ok(sizesBlock, 'FOCUS_WINDOW_SIZES table found in focus.rs');
  const rustSizes = {};
  for (const match of sizesBlock[1].matchAll(/\("([a-z]+)", (\d+), (\d+)\)/g)) {
    rustSizes[match[1]] = [Number(match[2]), Number(match[3])];
  }
  const jsSizes = Object.fromEntries(
    Object.entries(focusBridge.FOCUS_WINDOW_SIZES).map(([tool, size]) => [tool, [...size]])
  );
  assert.deepEqual(jsSizes, rustSizes);
  for (const tool of focusBridge.FOCUS_TOOLS) {
    assert.ok(Object.isFrozen(focusBridge.FOCUS_WINDOW_SIZES[tool]), `${tool} size is frozen`);
  }
  const minWidth = /pub const FOCUS_MIN_WIDTH: u32 = (\d+);/.exec(source);
  const minHeight = /pub const FOCUS_MIN_HEIGHT: u32 = (\d+);/.exec(source);
  assert.equal(focusBridge.FOCUS_MIN_WIDTH, Number(minWidth[1]));
  assert.equal(focusBridge.FOCUS_MIN_HEIGHT, Number(minHeight[1]));
  assert.equal(focusBridge.isFocusTool('calculator'), true);
  assert.equal(focusBridge.isFocusTool('catalog'), false);
  assert.equal(focusBridge.isFocusTool(''), false);
});

test('focus bridge: focusUrl builds the app address with the tool and optional window id', () => {
  assert.equal(focusBridge.focusUrl('calculator'), 'http://127.0.0.1:8123/?focus=calculator');
  assert.equal(
    focusBridge.focusUrl('calculator', 'calc-1'),
    'http://127.0.0.1:8123/?focus=calculator&win=calc-1'
  );
  assert.throws(() => focusBridge.focusUrl('catalog'), /Unknown tool 'catalog'/);
  assert.throws(() => focusBridge.focusUrl('solve', 'bad id'), /focus window id/);
  assert.throws(() => focusBridge.focusUrl('solve', 'bad.id'), /focus window id/);

  // Called from inside a focus window the base is still the app address.
  globalThis.location = { href: 'http://127.0.0.1:8123/?focus=graph&win=old' };
  assert.equal(
    focusBridge.focusUrl('history', 'h1'),
    'http://127.0.0.1:8123/?focus=history&win=h1'
  );
  globalThis.location = { href: 'http://127.0.0.1:8123/' };
});

test('focus bridge: openFocus asks the desktop shell first and returns its answer', async () => {
  resetFocusBridge();
  const seen = [];
  useFocusFetch(async (url, init) => {
    seen.push({ url, init });
    return focusJsonResponse(200, {
      ok: true,
      url: 'http://127.0.0.1:8123/?focus=calculator&win=w1',
      opened: 'app',
    });
  });
  const result = await focusBridge.openFocus({ tool: 'calculator', window: 'w1' });
  assert.deepEqual(result, {
    ok: true,
    url: 'http://127.0.0.1:8123/?focus=calculator&win=w1',
    opened: 'app',
  });
  assert.equal(seen.length, 1);
  assert.equal(seen[0].url, '/api/desktop/focus');
  assert.equal(seen[0].init.method, 'POST');
  assert.equal(seen[0].init.credentials, 'same-origin');
  assert.deepEqual(JSON.parse(seen[0].init.body), { tool: 'calculator', window: 'w1' });
  assert.equal(focusWindowCalls.open.length, 0, 'no popup when the shell opened the window');
});

test('focus bridge: openFocus opens a popup when no desktop shell manages the page', async () => {
  resetFocusBridge();
  useFocusFetch(async () =>
    focusJsonResponse(503, { ok: false, code: 'desktop_unavailable', error: 'not managed by the desktop shell' })
  );
  const result = await focusBridge.openFocus('periodic');
  assert.equal(result.ok, true);
  assert.equal(result.opened, 'popup');
  assert.equal(result.url, 'http://127.0.0.1:8123/?focus=periodic');
  assert.equal(focusWindowCalls.open.length, 1);
  assert.equal(focusWindowCalls.open[0].url, 'http://127.0.0.1:8123/?focus=periodic');
  assert.equal(focusWindowCalls.open[0].target, 'formularly-focus-periodic');
  assert.match(focusWindowCalls.open[0].features, /formularly-focus/);
  assert.match(focusWindowCalls.open[0].features, /\bpopup\b/);
  assert.match(focusWindowCalls.open[0].features, /width=1240,height=840/);
  assert.match(focusWindowCalls.open[0].features, /resizable=yes/);
});

test('focus bridge: openFocus falls back to a popup when the service cannot be reached', async () => {
  resetFocusBridge();
  useFocusFetch(async () => {
    throw new TypeError('Failed to fetch');
  });
  const result = await focusBridge.openFocus({ tool: 'solve', window: 'w2' });
  assert.equal(result.ok, true);
  assert.equal(result.opened, 'popup');
  assert.equal(result.url, 'http://127.0.0.1:8123/?focus=solve&win=w2');
  assert.equal(focusWindowCalls.open.length, 1);
  assert.match(focusWindowCalls.open[0].features, /width=960,height=760/);
});

test('focus bridge: openFocus reports a blocked popup instead of pretending it opened', async () => {
  resetFocusBridge();
  useFocusFetch(async () => {
    throw new TypeError('offline');
  });
  focusWindowOpenResult = null;
  const result = await focusBridge.openFocus('graph');
  assert.equal(result.ok, false);
  assert.equal(result.code, 'popup_blocked');
  assert.match(result.error, /pop-ups/);
});

test('focus bridge: openFocus returns validation errors without opening anything', async () => {
  resetFocusBridge();
  let fetched = 0;
  useFocusFetch(async () => {
    fetched += 1;
    return focusJsonResponse(200, { ok: true, url: 'x', opened: 'app' });
  });
  const unknown = await focusBridge.openFocus('catalog');
  assert.equal(unknown.ok, false);
  assert.equal(unknown.code, 'invalid_tool');
  const badWindow = await focusBridge.openFocus({ tool: 'solve', window: 'bad id' });
  assert.equal(badWindow.ok, false);
  assert.equal(badWindow.code, 'invalid_window');
  const numberWindow = await focusBridge.openFocus({ tool: 'solve', window: 7 });
  assert.equal(numberWindow.ok, false);
  assert.equal(numberWindow.code, 'invalid_window');
  assert.equal(fetched, 0);
  assert.equal(focusWindowCalls.open.length, 0);

  // A shell-side refusal such as a wrong secret is reported, not hidden.
  useFocusFetch(async () => focusJsonResponse(502, { ok: false, code: 'focus_failed', error: 'Window host refused' }));
  const refused = await focusBridge.openFocus({ tool: 'graph' });
  assert.equal(refused.ok, false);
  assert.equal(refused.code, 'focus_failed');
  assert.equal(refused.error, 'Window host refused');
  assert.equal(focusWindowCalls.open.length, 0);
});

test('focus bridge: openFocus accepts a focus address as well as a tool name', async () => {
  resetFocusBridge();
  let body = null;
  useFocusFetch(async (_url, init) => {
    body = JSON.parse(init.body);
    return focusJsonResponse(200, { ok: true, url: 'http://127.0.0.1:8123/?focus=solve&win=w9', opened: 'app' });
  });
  const result = await focusBridge.openFocus('http://127.0.0.1:8123/?focus=solve&win=w9');
  assert.equal(result.ok, true);
  assert.deepEqual(body, { tool: 'solve', window: 'w9' });

  useFocusFetch(async (_url, init) => {
    body = JSON.parse(init.body);
    return focusJsonResponse(200, { ok: true, url: 'http://127.0.0.1:8123/?focus=history', opened: 'app' });
  });
  const relative = await focusBridge.openFocus('?focus=history');
  assert.equal(relative.ok, true);
  assert.deepEqual(body, { tool: 'history' });
});

test('focus bridge: openFocus accepts the desktop call shape (url, tool, window)', async () => {
  resetFocusBridge();
  let body = null;
  useFocusFetch(async (_url, init) => {
    body = JSON.parse(init.body);
    return focusJsonResponse(200, { ok: true, url: 'http://127.0.0.1:8123/?focus=chemistry&win=w5', opened: 'app' });
  });
  const result = await focusBridge.openFocus('http://127.0.0.1:8123/?focus=chemistry&win=w5', 'chemistry', 'w5');
  assert.equal(result.ok, true);
  assert.deepEqual(body, { tool: 'chemistry', window: 'w5' });

  // The older `window` query name is still understood.
  useFocusFetch(async (_url, init) => {
    body = JSON.parse(init.body);
    return focusJsonResponse(200, { ok: true, url: 'http://127.0.0.1:8123/?focus=graph', opened: 'app' });
  });
  await focusBridge.openFocus('http://127.0.0.1:8123/?focus=graph&window=w7');
  assert.deepEqual(body, { tool: 'graph', window: 'w7' });

  // A tool passed separately fills in when the address carries no query.
  useFocusFetch(async (_url, init) => {
    body = JSON.parse(init.body);
    return focusJsonResponse(200, { ok: true, url: 'http://127.0.0.1:8123/?focus=library', opened: 'app' });
  });
  await focusBridge.openFocus('http://127.0.0.1:8123/', 'library', 'w8');
  assert.deepEqual(body, { tool: 'library', window: 'w8' });
});

test('focus bridge: the native window host opens another native window, not a popup', async () => {
  resetFocusBridge();
  let localFetch = 0;
  useFocusFetch(async () => {
    localFetch += 1;
    return focusJsonResponse(503, { ok: false, code: 'desktop_unavailable' });
  });
  const nativeCalls = [];
  const injected = {
    isNative: true,
    version: '0.3.0.6',
    platform: 'linux',
    baseUrl: 'http://127.0.0.1:8123/',
    async openWindow(payload) {
      nativeCalls.push(payload);
      return nativeCalls.length === 1 ? { ok: true, windowId: 7 } : { ok: false, error: 'No display' };
    },
  };
  const nativeWindow = {};
  Object.defineProperty(nativeWindow, 'formularlyDesktop', {
    value: injected,
    enumerable: true,
    configurable: false,
    writable: false,
  });
  globalThis.window = nativeWindow;
  await import('../../app/js/desktop-bridge.js?native=1');

  // The bridge augments the injected object instead of replacing it.
  assert.equal(nativeWindow.formularlyDesktop, injected);
  assert.equal(typeof injected.openFocus, 'function');
  assert.deepEqual(injected.focusTools, [...focusBridge.FOCUS_TOOLS]);

  const result = await injected.openFocus('http://127.0.0.1:8123/?focus=calculator&win=w1', 'calculator', 'w1');
  assert.equal(result.ok, true);
  assert.equal(result.opened, 'app');
  assert.equal(result.windowId, 7);
  assert.equal(result.url, 'http://127.0.0.1:8123/?focus=calculator&win=w1');
  assert.equal(nativeCalls.length, 1);
  assert.deepEqual(nativeCalls[0], {
    url: 'http://127.0.0.1:8123/?focus=calculator&win=w1',
    width: 620,
    height: 820,
    minWidth: focusBridge.FOCUS_MIN_WIDTH,
    minHeight: focusBridge.FOCUS_MIN_HEIGHT,
    resizable: true,
    title: 'Calculator — Formularly',
  });
  assert.equal(localFetch, 0, 'the native host path does not ask the service');
  assert.equal(focusWindowCalls.open.length, 0, 'no browser popup in the native window host');

  // A refusal from the window host is reported; no popup is attempted.
  const refused = await focusBridge.openFocus('periodic');
  assert.equal(refused.ok, false);
  assert.equal(refused.code, 'focus_failed');
  assert.equal(refused.error, 'No display');
  assert.equal(focusWindowCalls.open.length, 0);
  globalThis.window = focusFakeWindow;
});

test('focus bridge: a host-provided openFocus hook is kept and used', async () => {
  resetFocusBridge();
  let localFetch = 0;
  useFocusFetch(async () => {
    localFetch += 1;
    return focusJsonResponse(200, { ok: true, url: 'x', opened: 'app' });
  });
  const hostCalls = [];
  const hostBridge = {
    isDesktop: true,
    async openFocus(url, tool, windowId) {
      hostCalls.push({ url, tool, windowId });
      return { ok: true, url, opened: 'app', host: true };
    },
  };
  const hostWindow = {};
  Object.defineProperty(hostWindow, 'formularlyDesktop', {
    value: hostBridge,
    enumerable: true,
    configurable: false,
    writable: false,
  });
  globalThis.window = hostWindow;
  await import('../../app/js/desktop-bridge.js?host=1');
  assert.equal(hostWindow.formularlyDesktop.openFocus, hostBridge.openFocus);

  const result = await focusBridge.openFocus({ tool: 'history', window: 'h1' });
  assert.equal(result.ok, true);
  assert.equal(result.host, true);
  assert.equal(hostCalls.length, 1);
  assert.deepEqual(hostCalls[0], {
    url: 'http://127.0.0.1:8123/?focus=history&win=h1',
    tool: 'history',
    windowId: 'h1',
  });
  assert.equal(localFetch, 0);
  assert.equal(focusWindowCalls.open.length, 0);
  globalThis.window = focusFakeWindow;
});

test('focus bridge: the bridge registers window.formularlyDesktop unless the host already did', async () => {
  resetFocusBridge();
  assert.equal(typeof focusFakeWindow.formularlyDesktop.openFocus, 'function');
  assert.equal(focusFakeWindow.formularlyDesktop.focusUrl, focusBridge.focusUrl);
  assert.deepEqual([...focusFakeWindow.formularlyDesktop.focusTools], [...focusBridge.FOCUS_TOOLS]);

  const existing = focusFakeWindow.formularlyDesktop;
  await import('../../app/js/desktop-bridge.js?again=1');
  assert.equal(focusFakeWindow.formularlyDesktop, existing, 'an existing bridge is kept');
});
