import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import { createMiniDocument, jsonResponse } from './mock-office.js';
import { createSelectionCalcPanel, renderLatexSvg, errorTitle } from '../../office/shared/calc-panel.js';
import { setFontMetrics } from '../../app/js/core/metrics.js';

setFontMetrics(JSON.parse(fs.readFileSync(new URL('../../app/data/font-metrics.json', import.meta.url), 'utf8')));

const flush = () => new Promise(resolve => setTimeout(resolve, 0));

function makeHarness({ host = 'word', office = false, ...overrides } = {}) {
  const ids = {
    'calc-action': 'auto',
    'calc-angle': 'deg',
    'calc-input': '',
    'calc-input-preview': '',
    'btn-calc-selection': '',
    'btn-calc-run': '',
    'calc-result': '',
    'calc-msg': '',
    'btn-calc-insert': '',
    'btn-calc-use': '',
    'btn-calc-copy': '',
    'btn-calc-copy-plain': '',
  };
  if (host === 'word') ids['btn-calc-replace'] = '';
  const doc = createMiniDocument(ids);
  const state = { office };
  const panel = createSelectionCalcPanel({
    host,
    doc,
    isOffice: () => state.office,
    ...overrides,
  });
  const el = (id) => doc.getElementById(id);
  return { doc, panel, el, state };
}

test('preview mode: typed arithmetic calculates locally and explains insert limits', async () => {
  const { panel, el } = makeHarness({ office: false });
  el('calc-input').value = '1/3 + 1/6';
  const res = await panel.runTyped();
  assert.equal(res.ok, true);
  assert.equal(res.source, 'local');
  assert.match(el('calc-result').innerHTML, /<svg/);
  assert.match(el('calc-result').innerHTML, /data-latex="\\frac\{1\}\{2\}"/);
  assert.match(el('calc-result').innerHTML, /calc-result-decimal">= 0\.5/);
  assert.equal(el('calc-msg').textContent, 'Calculated locally.');
  assert.equal(el('btn-calc-copy').disabled, false);

  const inserted = await panel.insert('after');
  assert.equal(inserted, null);
  assert.match(el('calc-msg').textContent, /Preview mode/);
});

test('preview mode: Calculate selected equation falls back to the text box or explains', async () => {
  const { panel, el } = makeHarness({ office: false });
  let out = await panel.runSelection();
  assert.equal(out, null);
  assert.match(el('calc-msg').textContent, /Preview mode/);
  assert.equal(el('calc-input')._focused, true);

  el('calc-input').value = '2+3*4';
  out = await panel.runSelection();
  assert.equal(out.ok, true);
  assert.equal(out.result.latex, '14');
  assert.match(el('calc-msg').textContent, /Preview mode/);
  assert.match(el('calc-msg').textContent, /input box/);
});

test('chemistry balancing renders typeset chemistry and steps entirely offline', async () => {
  let fetchCalls = 0;
  const { panel, el } = makeHarness({
    office: false,
    fetchImpl: () => { fetchCalls++; throw new Error('the service must not be called'); },
  });
  el('calc-input').value = '\\ce{CH4 + O2 -> CO2 + H2O}';
  const res = await panel.runTyped();
  assert.equal(res.ok, true);
  assert.equal(res.mode, 'balance');
  assert.equal(res.source, 'local');
  assert.equal(fetchCalls, 0);
  const html = el('calc-result').innerHTML;
  assert.match(html, /calc-result-math/);
  assert.match(html, /data-latex="\\ce\{CH4 \+ 2O2/);
  assert.match(html, /<svg/);
  assert.match(html, /calc-steps-block/);
  assert.match(html, /calc-step-math/);
  assert.match(html, /Balanced equation/);
  assert.equal(el('calc-input-preview').innerHTML.includes('<svg'), false); // preview not refreshed until input event
});

test('office mode: reads the selection, calls the service and typesets result and steps', async () => {
  const calls = [];
  const fetchImpl = async (url, init) => {
    calls.push(JSON.parse(init.body));
    return jsonResponse({
      ok: true,
      result: {
        latex: 'x = 2, x = 3',
        summary: 'x = 2, 3',
        verified: true,
        steps: [
          { rule: 'Factor', detail: 'Factor the quadratic.', latex: '\\frac{(x-2)(x-3)}{1} = 0' },
          { rule: 'State solutions', detail: 'Solutions', latex: '\\Delta = 1' },
        ],
      },
    });
  };
  const { panel, el } = makeHarness({
    office: true,
    fetchImpl,
    readSelection: async () => ({ found: true, source: 'selection-text', text: 'x^2-5x+6=0', latex: null }),
  });
  const res = await panel.runSelection();
  assert.equal(res.ok, true);
  assert.equal(res.mode, 'solve');
  assert.equal(calls[0].name, 'solve_equation');
  assert.equal(el('calc-input').value, 'x^2-5x+6=0');
  const html = el('calc-result').innerHTML;
  assert.match(html, /data-latex="x = 2, x = 3"/);
  assert.match(html, /calc-result-label">Result/);
  assert.match(html, /Verified/);
  assert.match(html, /Formularly service/);
  assert.match(html, /calc-steps-block/);
  assert.match(html, /calc-step-rule">Factor/);
  assert.match(html, /calc-step-math/);
  assert.match(html, /data-latex="\\frac\{\(x-2\)\(x-3\)\}\{1\} = 0"/);
  assert.equal(el('calc-msg').textContent, 'Calculated by the Formularly service.');
});

test('service parse errors keep the real reason and a specific title', async () => {
  const fetchImpl = async () => jsonResponse({
    ok: false,
    error: 'Could not parse expression: unbalanced parenthesis',
    result: { ok: false, error: { code: 'parse_error', message: 'Could not parse expression: unbalanced parenthesis' } },
  });
  const { panel, el } = makeHarness({
    office: true,
    fetchImpl,
    readSelection: async () => ({ found: true, source: 'selection-text', text: 'x^2-5x+6=0' }),
  });
  const res = await panel.runSelection();
  assert.equal(res.ok, false);
  const html = el('calc-result').innerHTML;
  assert.match(html, /calc-error/);
  assert.match(html, /Could not parse the input/);
  assert.match(html, /Could not parse expression: unbalanced parenthesis/);
  assert.ok(!/Could not reach the compute service/.test(html));
  assert.ok(!/Could not reach the compute service/.test(el('calc-msg').textContent));
  assert.equal(errorTitle('parse_error'), 'Could not parse the input');
});

test('unavailable service shows the start command in the result card', async () => {
  const fetchImpl = async () => { throw new TypeError('fetch failed'); };
  const { panel, el } = makeHarness({
    office: true,
    fetchImpl,
    readSelection: async () => ({ found: true, source: 'selection-text', text: 'x^2-5x+6=0' }),
  });
  const res = await panel.runSelection();
  assert.equal(res.ok, false);
  const html = el('calc-result').innerHTML;
  assert.match(html, /Formularly service unavailable/);
  assert.match(html, /formularly serve/);
  assert.match(el('calc-msg').textContent, /Formularly service is not reachable/);
});

test('insert sends the result as native maths and replace uses the replace placement', async () => {
  const inserted = [];
  const { panel, el } = makeHarness({
    office: true,
    readSelection: async () => ({ found: true, source: 'selection-text', text: '2+3*4' }),
    insertResult: async (payload) => { inserted.push(payload); return { id: 'eq-1' }; },
  });
  await panel.runSelection();
  assert.equal(el('btn-calc-insert').disabled, false);
  let out = await panel.insert('after');
  assert.deepEqual(out, { id: 'eq-1' });
  assert.equal(inserted.length, 1);
  assert.equal(inserted[0].placement, 'after');
  assert.equal(inserted[0].latex, '14');
  assert.equal(inserted[0].display, true);
  assert.equal(inserted[0].origin, 'calculator');
  assert.match(el('calc-msg').textContent, /Inserted the result after the selection/);

  await panel.insert('replace');
  assert.equal(inserted[1].placement, 'replace');
  assert.match(el('calc-msg').textContent, /Replaced the selection/);
});

test('insert failures surface the host error; missing result asks to calculate first', async () => {
  const { panel, el } = makeHarness({
    office: true,
    readSelection: async () => ({ found: true, source: 'selection-text', text: '2+3*4' }),
    insertResult: async () => { throw new Error('Word is busy'); },
  });
  let out = await panel.insert('after');
  assert.equal(out, null);
  assert.equal(el('calc-msg').textContent, 'Calculate a result first.');

  await panel.runSelection();
  out = await panel.insert('after');
  assert.equal(out, null);
  assert.equal(el('calc-msg').textContent, 'Insert failed: Word is busy');
});

test('PowerPoint host inserts a new slide and has no replace action', async () => {
  const inserted = [];
  const { panel, el } = makeHarness({
    host: 'powerpoint',
    office: true,
    readSelection: async () => ({ found: true, source: 'shape-text', text: '1/3 + 1/6' }),
    insertResult: async (payload) => { inserted.push(payload); return { inserted: true, mode: 'new-slide' }; },
  });
  assert.equal(el('btn-calc-replace'), null);
  const res = await panel.runSelection();
  assert.equal(res.ok, true);
  assert.equal(res.result.latex, '\\frac{1}{2}');
  await panel.insert('slide');
  assert.equal(inserted[0].placement, 'slide');
  assert.match(el('calc-msg').textContent, /new slide/);
});

test('copy actions copy LaTeX or plain result and use the equation box hook', async () => {
  const copied = [];
  const used = [];
  const { panel, el } = makeHarness({
    office: true,
    readSelection: async () => ({ found: true, source: 'selection-text', text: '1/3 + 1/6' }),
    copyText: async (text) => { copied.push(text); return true; },
    onUseInEquation: (latex) => used.push(latex),
  });
  await panel.runSelection();
  assert.equal(await panel.copyLatex(), true);
  assert.equal(copied[0], '\\frac{1}{2}');
  assert.equal(el('calc-msg').textContent, 'Copied the LaTeX source.');
  assert.equal(await panel.copyResult(), true);
  assert.equal(copied[1], '1/2');
  assert.equal(el('calc-msg').textContent, 'Copied the result.');
  assert.equal(panel.useInEquation(), true);
  assert.deepEqual(used, ['\\frac{1}{2}']);
  assert.equal(el('calc-msg').textContent, 'Moved the result into the equation box.');
});

test('angle mode and action selectors are respected', async () => {
  const { panel, el } = makeHarness({ office: false });
  el('calc-angle').value = 'rad';
  el('calc-input').value = 'sin(90)';
  let res = await panel.runTyped();
  assert.equal(res.ok, true);
  assert.match(res.result.decimal, /^0\.893996663601/);

  el('calc-angle').value = 'deg';
  el('calc-input').value = 'sin(30)';
  res = await panel.runTyped();
  assert.equal(res.ok, true);
  assert.equal(res.result.exact, '1/2');
  assert.match(el('calc-result').innerHTML, /data-latex="\\frac\{1\}\{2\}"/);

  el('calc-action').value = 'simplify';
  el('calc-input').value = 'x^2 + 2x + 1';
  res = await panel.runTyped();
  assert.equal(res.ok, false);
  assert.equal(res.error.code, 'server_unavailable');
});

test('selection read failures and empty selections report clearly', async () => {
  let { panel, el } = makeHarness({
    office: true,
    readSelection: async () => { throw new Error('Word document is busy'); },
  });
  let out = await panel.runSelection();
  assert.equal(out, null);
  assert.equal(el('calc-msg').textContent, 'Could not read the selection: Word document is busy');
  assert.match(el('calc-result').innerHTML, /calc-error/);

  ({ panel, el } = makeHarness({
    office: true,
    readSelection: async () => ({ found: false, reason: 'No equation found at the cursor.' }),
  }));
  out = await panel.runSelection();
  assert.equal(out, null);
  assert.equal(el('calc-msg').textContent, 'No equation found at the cursor.');
  assert.match(el('calc-result').innerHTML, /No equation found at the cursor/);
});

test('keyboard shortcuts trigger calculation and the input preview typesets', async () => {
  let reads = 0;
  const { panel, el, doc } = makeHarness({
    office: true,
    readSelection: async () => { reads++; return { found: true, source: 'selection-text', text: '2+2' }; },
  });
  doc.dispatch('keydown', { ctrlKey: true, altKey: true, key: 'c' });
  await flush();
  assert.equal(reads, 1);
  assert.match(el('calc-result').innerHTML, /data-latex="4"/);

  el('calc-input').value = '3*3';
  el('calc-input').dispatch('keydown', { ctrlKey: true, key: 'Enter' });
  await flush();
  await flush();
  assert.match(el('calc-result').innerHTML, /data-latex="9"/);

  el('calc-input').value = '\\frac{1}{2}';
  panel.renderInputPreview();
  assert.match(el('calc-input-preview').innerHTML, /<svg/);
  assert.match(el('calc-input-preview').innerHTML, /data-latex="\\frac\{1\}\{2\}"/);

  el('calc-input').value = '';
  panel.renderInputPreview();
  assert.match(el('calc-input-preview').innerHTML, /Typeset preview appears here/);
});

test('renderLatexSvg typesets LaTeX and reports invalid input instead of returning empty markup', () => {
  const ok = renderLatexSvg('\\frac{1}{3} + \\frac{1}{6}');
  assert.equal(ok.ok, true);
  assert.match(ok.svg, /^<svg/);
  assert.match(ok.svg, /data-latex="\\frac\{1\}\{3\}\+\\frac\{1\}\{6\}"/);

  const empty = renderLatexSvg('   ');
  assert.equal(empty.ok, false);
  assert.match(empty.error, /nothing to typeset/i);

  const step = renderLatexSvg('\\Delta = 1', { display: false });
  assert.equal(step.ok, true);
  assert.match(step.svg, /<svg/);
});
