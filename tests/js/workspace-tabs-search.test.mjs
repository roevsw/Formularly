import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..');
const html = fs.readFileSync(path.join(ROOT, 'app/index.html'), 'utf8');
const css = fs.readFileSync(path.join(ROOT, 'app/styles/main.css'), 'utf8');
const appJs = fs.readFileSync(path.join(ROOT, 'app/js/app.js'), 'utf8');

const PANELS = ['equation', 'calculator', 'chemistry', 'solve', 'graph', 'handwriting', 'library', 'periodic', 'history'];

function ruleBody(selectorPattern) {
  const match = selectorPattern.exec(css);
  assert.ok(match, `stylesheet rule not found: ${selectorPattern}`);
  return match[1];
}

test('workspace tab strip keeps an overflow menu and the brand mark', () => {
  const start = html.indexOf('<div class="mode-tabs-wrap"');
  const end = html.indexOf('<div class="topbar-actions">', start);
  assert.ok(start >= 0 && end > start, 'tab wrapper sits before the top-bar actions');
  const strip = html.slice(start, end);
  assert.ok(strip.includes('<nav class="mode-tabs" role="tablist" aria-label="Workspace modes">'));
  assert.match(
    strip,
    /<button class="mode-tabs-more" id="mode-tabs-more" type="button" aria-haspopup="menu" aria-expanded="false" aria-controls="mode-tabs-menu"/
  );
  assert.match(strip, /<div class="mode-tabs-menu" id="mode-tabs-menu" role="menu"/);
  const tabs = [...strip.matchAll(/<button class="mode-tab[^"]*" data-panel="([^"]+)"[^>]*role="tab"/g)].map(match => match[1]);
  assert.deepEqual(tabs, PANELS);
  assert.match(html, /<div class="brand-mark" aria-hidden="true"><span>e<\/span><sup>iπ<\/sup><\/div>/);
  assert.ok(appJs.includes('  initWorkspaceTabs();\n'), 'boot wires the tab overflow helper');
  assert.ok(appJs.includes('state.revealWorkspaceTab?.(panel);'), 'mode selection scrolls the active tab into view');
  assert.ok(appJs.includes("wrap.classList.toggle('is-overflowing', overflowing);"));
  assert.ok(appJs.includes("more.hidden = !overflowing;"));
  assert.ok(appJs.includes("item.setAttribute('role', 'menuitem');"));
});

test('tab strip and overflow menu styles preserve the single-row layout', () => {
  const wrapRule = ruleBody(/\.mode-tabs-wrap\s*\{([^}]*)\}/);
  assert.match(wrapRule, /position:\s*relative/);
  assert.match(wrapRule, /min-width:\s*0/);
  const navRule = ruleBody(/\.mode-tabs\s*\{([^}]*)\}/);
  assert.match(navRule, /overflow-x:\s*auto/);
  assert.match(navRule, /min-width:\s*0/);
  const moreRule = ruleBody(/\.mode-tabs-more\s*\{([^}]*)\}/);
  assert.match(moreRule, /flex:\s*none/);
  const menuRule = ruleBody(/\.mode-tabs-menu\s*\{([^}]*)\}/);
  assert.match(menuRule, /position:\s*absolute/);
  assert.match(menuRule, /max-height:\s*min\(70vh,\s*430px\)/);
  assert.match(menuRule, /overflow-y:\s*auto/);
  assert.match(css, /@media \(max-width: 1120px\)\s*\{[\s\S]*?\.mode-tabs-wrap\s*\{[^}]*width:\s*100%/);
});

test('search fields reserve left padding for the magnifier icon', () => {
  const searchRule = ruleBody(/\.search-box input\[type="search"\][^{]*\{([^}]*)\}/);
  assert.match(searchRule, /padding:\s*7px 9px 7px 29px/);
  const genericRule = ruleBody(/input\[type=search\][^{]*\{([^}]*)\}/);
  assert.match(genericRule, /padding:\s*7px 9px/);
  // The search-field selector has two class/attribute qualifiers plus the
  // element, so it overrides the generic input rule even though it appears first.
  const searchIndex = css.indexOf('.search-box input[type="search"]');
  const genericIndex = css.indexOf('input[type=search], select, textarea');
  assert.ok(searchIndex >= 0 && genericIndex > searchIndex, 'specific search rule precedes the generic input rule');
  assert.match(css, /\.search-box svg\s*\{[^}]*position:\s*absolute[^}]*left:\s*9px[^}]*width:\s*14px/);
  for (const id of ['symbol-search', 'library-search', 'history-search']) {
    const input = new RegExp(`<div class="search-box[^"]*">\\s*<svg>[\\s\\S]*?<input id="${id}" type="search"`);
    assert.match(html, input, `${id} keeps its icon and search input`);
  }
});

test('source and code boxes disable typographic ligatures', () => {
  const match = /([^{}]*\{[^}]*font-variant-ligatures:\s*none[^}]*\})/.exec(css);
  assert.ok(match, 'ligature rule present');
  const block = match[1];
  for (const selector of ['textarea', 'input', 'pre', 'code', '.code-preview', '#latex-input', '.chem-calc-raw', '.chem-calc-extra-text']) {
    assert.ok(block.slice(0, block.indexOf('{')).includes(selector), `ligature rule covers ${selector}`);
  }
  assert.match(block, /font-feature-settings:\s*"liga"\s*0,\s*"calt"\s*0/);
});
