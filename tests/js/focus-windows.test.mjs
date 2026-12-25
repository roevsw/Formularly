import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import {
  FOCUS_TOOLS, FOCUS_TOOL_IDS, FOCUS_CHANNEL_NAME, normalizeFocusTool, focusToolMeta,
  sanitizeWindowId, makeFocusWindowId, parseFocusQuery, buildFocusUrl,
  focusWindowTargetName, focusWindowFeatures, effectiveAppearance,
  readSavedAppearance, nextLocalTheme, nextLocalContrast,
} from '../../app/js/core/focus.js';

const TOOL_IDS = ['equation', 'calculator', 'chemistry', 'solve', 'graph', 'handwriting', 'library', 'periodic', 'history'];

test('every tool has a focus descriptor and a known id', () => {
  assert.deepEqual([...FOCUS_TOOL_IDS], TOOL_IDS);
  assert.deepEqual(FOCUS_TOOLS.map(tool => tool.id), TOOL_IDS);
  for (const tool of FOCUS_TOOLS) {
    assert.ok(tool.label.length > 0, tool.id);
    assert.ok(tool.icon.length > 0, tool.id);
    assert.equal(focusToolMeta(tool.id).id, tool.id);
  }
});

test('tool names normalize, accept a few aliases and reject unknown names', () => {
  for (const id of TOOL_IDS) assert.equal(normalizeFocusTool(id), id);
  assert.equal(normalizeFocusTool('  Calculator '), 'calculator');
  assert.equal(normalizeFocusTool('editor'), 'equation');
  assert.equal(normalizeFocusTool('periodic-table'), 'periodic');
  assert.equal(normalizeFocusTool('solve-steps'), 'solve');
  assert.equal(normalizeFocusTool(''), null);
  assert.equal(normalizeFocusTool('nope'), null);
  assert.equal(normalizeFocusTool(null), null);
  assert.equal(focusToolMeta('nope'), null);
});

test('focus queries parse the tool and the optional window id', () => {
  assert.deepEqual(parseFocusQuery('?focus=calculator'), { tool: 'calculator', windowId: null });
  assert.deepEqual(parseFocusQuery('focus=solve&win=w12'), { tool: 'solve', windowId: 'w12' });
  assert.deepEqual(parseFocusQuery('?focus=periodic&window=abc_9'), { tool: 'periodic', windowId: 'abc_9' });
  assert.deepEqual(parseFocusQuery('?focus=graph&win=bad id<>'), { tool: 'graph', windowId: 'badid' });
  assert.equal(parseFocusQuery(''), null);
  assert.equal(parseFocusQuery('?focus=nope'), null);
  assert.equal(parseFocusQuery('?room=abc'), null);
});

test('window ids stay short and URL safe', () => {
  assert.equal(sanitizeWindowId('  win-1_A '), 'win-1_A');
  assert.equal(sanitizeWindowId(''), null);
  assert.equal(sanitizeWindowId('a b/c'), 'abc');
  assert.equal(sanitizeWindowId('x'.repeat(80)).length, 48);
  const id = makeFocusWindowId(1700000000000, () => 0.5);
  assert.match(id, /^[a-z0-9]+$/);
  assert.notEqual(makeFocusWindowId(1700000000000, () => 0.5), makeFocusWindowId(1700000000001, () => 0.5));
});

test('focus addresses keep the application path and drop main-window query and hash data', () => {
  assert.equal(buildFocusUrl('http://127.0.0.1:8000/', 'calculator'), 'http://127.0.0.1:8000/?focus=calculator');
  assert.equal(
    buildFocusUrl('http://127.0.0.1:8000/app/index.html?open=fq1.a.b&room=r1#open=fq1.a.b', 'chemistry', { windowId: 'w 1' }),
    'http://127.0.0.1:8000/app/index.html?focus=chemistry&win=w1',
  );
  assert.equal(buildFocusUrl('https://example.test/app/?focus=graph', 'equation', { windowId: 'abc' }),
    'https://example.test/app/?focus=equation&win=abc');
  assert.throws(() => buildFocusUrl('http://127.0.0.1/', 'nope'), /Unknown focus tool/);
});

test('pop-up target names and features carry the focus marker', () => {
  assert.equal(focusWindowTargetName('calculator', 'abc'), 'formularly-focus-calculator-abc');
  assert.equal(focusWindowTargetName('calculator', null), 'formularly-focus-calculator');
  assert.equal(focusWindowTargetName('nope', 'x'), 'formularly-focus-tool-x');
  for (const id of TOOL_IDS) {
    const features = focusWindowFeatures(id, { windowId: 'w' });
    assert.match(features, /^formularly-focus,/);
    assert.match(features, /width=\d+,height=\d+/);
  }
  assert.match(focusWindowFeatures('periodic'), /width=1240,height=840/);
  assert.match(focusWindowFeatures('unknown'), /width=\d+,height=\d+/);
});

test('focus appearance inherits the main window unless the window overrides it', () => {
  assert.deepEqual(effectiveAppearance({ theme: 'light', contrast: false }, {}), { theme: 'light', contrast: false });
  assert.deepEqual(effectiveAppearance({ theme: 'dark', contrast: true }, {}), { theme: 'dark', contrast: true });
  assert.deepEqual(effectiveAppearance({ theme: 'dark', contrast: true }, { theme: null, contrast: null }), { theme: 'dark', contrast: true });
  assert.deepEqual(effectiveAppearance({ theme: 'dark', contrast: true }, { theme: 'light' }), { theme: 'light', contrast: true });
  assert.deepEqual(effectiveAppearance({ theme: 'light', contrast: false }, { contrast: true }), { theme: 'light', contrast: true });
  assert.deepEqual(effectiveAppearance({ theme: 'dark', contrast: true }, { theme: 'light', contrast: false }), { theme: 'light', contrast: false });
  // Unknown local values are ignored rather than corrupting the appearance.
  assert.deepEqual(effectiveAppearance({ theme: 'dark', contrast: true }, { theme: 'blue', contrast: 'yes' }), { theme: 'dark', contrast: true });
  assert.deepEqual(effectiveAppearance({}, {}), { theme: 'light', contrast: false });
  assert.equal(nextLocalTheme('light'), 'dark');
  assert.equal(nextLocalTheme('dark'), 'light');
  assert.equal(nextLocalContrast(false), true);
  assert.equal(nextLocalContrast(true), false);
});

test('saved appearance reads only known fields and tolerates broken storage', () => {
  assert.deepEqual(readSavedAppearance('{"theme":"dark","contrast":true,"reduceMotion":false,"other":1}'),
    { theme: 'dark', contrast: true, reduceMotion: false });
  assert.deepEqual(readSavedAppearance('{"theme":"sepia"}'), { theme: undefined, contrast: undefined, reduceMotion: undefined });
  assert.equal(readSavedAppearance('not json'), null);
  assert.equal(readSavedAppearance(''), null);
  assert.equal(readSavedAppearance(null), null);
});

test('the application shell exposes the focus window hooks and keeps local overrides out of storage', () => {
  const app = fs.readFileSync(new URL('../../app/js/app.js', import.meta.url), 'utf8');
  const html = fs.readFileSync(new URL('../../app/index.html', import.meta.url), 'utf8');
  const css = fs.readFileSync(new URL('../../app/styles/focus-window.css', import.meta.url), 'utf8');
  assert.match(html, /href="\.\/styles\/focus-window\.css"/);
  assert.match(html, /id="focus-bar"/);
  assert.match(html, /id="focus-theme-btn"/);
  assert.match(html, /id="focus-contrast-btn"/);
  assert.match(html, /id="i-popout"/);
  assert.match(app, /parseFocusQuery\(location\.search\)/);
  assert.match(app, /function detachTool\(/);
  assert.match(app, /desktop\.openFocus\(url, meta\.id, windowId\)/);
  assert.match(app, /window\.open\(url, name, features\)/);
  assert.match(app, /data-detach-tool/);
  assert.match(app, /function installDetachControls/);
  assert.match(app, /if \(isFocusWindow\(\)\) return;[\s\S]{0,160}localStorage\.setItem\('eqe\.prefs'/);
  assert.match(app, /new BroadcastChannel\(FOCUS_CHANNEL_NAME\)/);
  assert.match(app, /addEventListener\('storage'/);
  assert.match(css, /body\.focus-mode\[data-focus-tool="equation"\]/);
  assert.match(css, /body\.focus-mode:not\(\[data-focus-tool="equation"\]\)/);
  assert.ok(FOCUS_CHANNEL_NAME.startsWith('formularly-'));
});
