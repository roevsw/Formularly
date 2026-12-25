import test from 'node:test';
import assert from 'node:assert/strict';
import './xml-dom.js';
import {
  readWordSelectionPayload,
  insertAstIntoWord,
  readPowerPointSelectionPayload,
  insertResultSlideInPowerPoint,
  InsertError,
} from '../../office/shared/selection-office.js';
import { createWordHost, createPowerPointHost, binaryResponse, jsonResponse } from './mock-office.js';
import { parseLatex, toLatex } from '../../app/js/core/latex.js';
import { buildFlatOpc } from '../../office/shared/flat-opc.js';
import { buildEquationParagraphXml } from '../../office/shared/word-addin.js';
import { buildMetaXml, mintEquationId, tagForId, namespaceForId } from '../../office/shared/equation-meta.js';

const quadraticAst = () => parseLatex('x^2 - 5x + 6 = 0').doc;

test('Word: reads plain selected text', async () => {
  const host = createWordHost({ selectionText: 'x^2-5x+6=0' });
  const payload = await host.Word.run(ctx => readWordSelectionPayload(ctx));
  assert.equal(payload.found, true);
  assert.equal(payload.source, 'selection-text');
  assert.equal(payload.text, 'x^2-5x+6=0');
  assert.equal(payload.ast, null);
});

test('Word: reads a native Word equation from selection OOXML', async () => {
  const doc = quadraticAst();
  const flat = buildFlatOpc({ bodyXml: buildEquationParagraphXml(doc, true) });
  const host = createWordHost({ selectionOoxml: flat, selectionText: '' });
  const payload = await host.Word.run(ctx => readWordSelectionPayload(ctx));
  assert.equal(payload.found, true);
  assert.equal(payload.source, 'native-equation');
  assert.ok(payload.ast, 'parsed OMML into an AST');
  assert.match(payload.latex, /x\^\{2\}/);
  assert.match(payload.latex, /=/);
  assert.equal(payload.display, true);
});

test('Word: reads a tagged equation content control with stored AST metadata', async () => {
  const doc = quadraticAst();
  const id = mintEquationId();
  const flat = buildFlatOpc({ bodyXml: buildEquationParagraphXml(doc, true) });
  const metaXml = buildMetaXml({
    id, rev: 3, host: 'word', display: true, ast: doc,
    ommlSha256: 'deadbeef', origin: 'editor',
  });
  const host = createWordHost({
    contentControl: { id: 'cc-1', tag: tagForId(id), title: 'Equation', ooxml: flat },
    customXml: [{ id: 'part-1', namespaceUri: namespaceForId(id), xml: metaXml }],
  });
  const payload = await host.Word.run(ctx => readWordSelectionPayload(ctx));
  assert.equal(payload.found, true);
  assert.equal(payload.source, 'content-control');
  assert.equal(payload.equationId, id);
  assert.equal(payload.tag, tagForId(id));
  assert.equal(toLatex(payload.ast), toLatex(doc));
  assert.match(payload.latex, /x\^\{2\}/);
});

test('Word: empty selection reports why it could not calculate', async () => {
  const host = createWordHost({ selectionText: '   ' });
  const payload = await host.Word.run(ctx => readWordSelectionPayload(ctx));
  assert.equal(payload.found, false);
  assert.match(payload.reason, /No equation or text is selected/);
});

test('Word: inserting a result after the selection requests an own equation document', async () => {
  const host = createWordHost({ selectionText: 'x^2-5x+6=0' });
  const requests = [];
  const fetchImpl = async (url, init) => {
    requests.push({ url, init, body: JSON.parse(init.body) });
    return binaryResponse([0x50, 0x4b], { headers: { 'X-Equation-Id': 'eq_AAAAAAAAAAAA', 'X-Equation-Rev': '1', 'X-Equation-Validation': '{"ok":true}' } });
  };
  const res = await host.Word.run(ctx => insertAstIntoWord(ctx, {
    latex: 'x = 2, \\quad x = 3',
    display: true,
    placement: 'after',
    fetchImpl,
  }));
  assert.equal(res.placement, 'after');
  assert.equal(res.mode, 'own-equation');
  assert.equal(res.id, 'eq_AAAAAAAAAAAA');
  assert.equal(requests.length, 1);
  assert.equal(requests[0].url, '/api/export/docx');
  assert.equal(requests[0].init.method, 'POST');
  assert.equal(requests[0].body.title, '');
  assert.equal(requests[0].body.inline, false);
  assert.equal(requests[0].body.latex, 'x = 2, \\quad x = 3');
  assert.equal(host.calls.insertedOoxml.length, 0);
  assert.equal(host.calls.contentControls.length, 0);
  assert.equal(host.calls.insertedFiles.length, 1);
  const insert = host.calls.insertedFiles[0];
  assert.equal(insert.location, 'After');
  assert.equal(insert.base64, 'UEs=');
  assert.equal(host.calls.customXmlAdded.length, 1);
  const metaXml = host.calls.customXmlAdded[0];
  assert.match(metaXml, /origin="calculator"/);
  assert.match(metaXml, /id="eq_AAAAAAAAAAAA"/);
  assert.match(metaXml, /<eqe:ast/);
  assert.ok(host.calls.syncs >= 1);
});

test('Word: replacing the selection inserts an inline own equation at Replace', async () => {
  const host = createWordHost({ selectionText: 'x^2-5x+6=0' });
  const requests = [];
  const fetchImpl = async (url, init) => {
    requests.push({ url, init, body: JSON.parse(init.body) });
    return binaryResponse([1, 2, 3], { headers: { 'X-Equation-Id': 'eq_BBBBBBBBBBBB', 'X-Equation-Rev': '1' } });
  };
  const res = await host.Word.run(ctx => insertAstIntoWord(ctx, {
    ast: parseLatex('x = 2').doc,
    display: false,
    placement: 'replace',
    fetchImpl,
  }));
  assert.equal(res.placement, 'replace');
  assert.equal(requests[0].body.inline, true);
  assert.equal(host.calls.insertedFiles[0].location, 'Replace');
  assert.equal(host.calls.insertedOoxml.length, 0);
  assert.equal(host.calls.contentControls.length, 0);
  assert.equal(host.calls.customXmlAdded.length, 1);
  assert.match(host.calls.customXmlAdded[0], /display="false"/);
});

test('Word: insertion rejects empty results', async () => {
  const host = createWordHost({});
  await assert.rejects(
    host.Word.run(ctx => insertAstIntoWord(ctx, { placement: 'after' })),
    err => err instanceof InsertError && err.code === 'empty_result',
  );
});

test('Word: a balanced chemistry result is inserted as an own equation', async () => {
  const { calculateSelection } = await import('../../office/shared/selection-calc.js');
  const out = await calculateSelection('\\ce{CH4 + O2 -> CO2 + H2O}');
  assert.equal(out.ok, true);
  const host = createWordHost({ selectionText: '' });
  const requests = [];
  const fetchImpl = async (url, init) => {
    requests.push({ url, init, body: JSON.parse(init.body) });
    return binaryResponse([0x50, 0x4b], { headers: { 'X-Equation-Id': 'eq_CHEM00000001', 'X-Equation-Rev': '1' } });
  };
  const res = await host.Word.run(ctx => insertAstIntoWord(ctx, {
    latex: out.result.latex,
    display: true,
    placement: 'after',
    fetchImpl,
  }));
  assert.equal(res.placement, 'after');
  assert.equal(res.id, 'eq_CHEM00000001');
  assert.equal(host.calls.insertedFiles.length, 1);
  assert.equal(host.calls.insertedOoxml.length, 0);
  assert.match(String(requests[0].body.latex), /ce\{|CH4/);
});

test('PowerPoint: reads text from the selected shape', async () => {
  const host = createPowerPointHost({ shapes: [{ id: 's1', name: 'Equation', text: 'E = mc^2' }] });
  const payload = await host.PowerPoint.run(ctx => readPowerPointSelectionPayload(ctx));
  assert.equal(payload.found, true);
  assert.equal(payload.source, 'shape-text');
  assert.equal(payload.text, 'E = mc^2');
});

test('PowerPoint: reads equation metadata stored on the selected shape', async () => {
  const doc = quadraticAst();
  const id = mintEquationId();
  const metaXml = buildMetaXml({
    id, rev: 2, host: 'powerpoint', display: true, ast: doc,
    ommlSha256: 'feedface', origin: 'editor',
  });
  const host = createPowerPointHost({
    shapes: [{
      id: 's2',
      name: 'Equation',
      text: 'x^2 - 5x + 6 = 0',
      tags: { 'eqe.id': id, 'eqe.rev': '2' },
      customXml: { namespaceUri: namespaceForId(id), xml: metaXml },
    }],
  });
  const previous = globalThis.Office;
  globalThis.Office = { context: { requirements: { isSetSupported: () => true } } };
  try {
    const payload = await host.PowerPoint.run(ctx => readPowerPointSelectionPayload(ctx));
    assert.equal(payload.found, true);
    assert.equal(payload.source, 'shape-metadata');
    assert.equal(payload.equationId, id);
    assert.equal(payload.rev, 2);
    assert.equal(toLatex(payload.ast), toLatex(doc));
  } finally {
    if (previous === undefined) delete globalThis.Office;
    else globalThis.Office = previous;
  }
});

test('PowerPoint: no selected shape reports the reason', async () => {
  const host = createPowerPointHost({ shapes: [] });
  const payload = await host.PowerPoint.run(ctx => readPowerPointSelectionPayload(ctx));
  assert.equal(payload.found, false);
  assert.match(payload.reason, /Select a text box or equation shape/);
});

test('PowerPoint: inserts the result as a new equation slide through /api/export/pptx', async () => {
  const host = createPowerPointHost({});
  const requests = [];
  const fetchImpl = async (url, init) => {
    requests.push({ url, init, body: JSON.parse(init.body) });
    return binaryResponse([0x50, 0x4b, 0x03, 0x04], {
      headers: { 'X-Equation-Id': 'eq_RESULT000001', 'X-Equation-Rev': '1' },
    });
  };
  const res = await host.PowerPoint.run(ctx => insertResultSlideInPowerPoint(ctx, {
    latex: 'x = 2, \\quad x = 3',
    title: 'Formularly result',
    fetchImpl,
  }));
  assert.equal(res.inserted, true);
  assert.equal(res.mode, 'own-equation');
  assert.equal(res.bytes, 4);
  assert.equal(requests.length, 1);
  assert.equal(requests[0].url, '/api/export/pptx');
  assert.equal(requests[0].init.method, 'POST');
  assert.equal(requests[0].body.render_fallback, undefined);
  assert.equal(requests[0].body.title, 'Formularly result');
  assert.equal(requests[0].body.latex, 'x = 2, \\quad x = 3');
  assert.equal(host.calls.insertedSlides.length, 1);
  assert.equal(host.calls.insertedSlides[0].base64, 'UEsDBA==');
  assert.equal(host.calls.insertedSlides[0].options.formatting, 'UseDestinationTheme');
  assert.equal(host.calls.insertedSlides[0].options.targetSlideId, '256#1');
  assert.equal(res.id, 'eq_RESULT000001');
});

test('PowerPoint: slide export failures keep the service message', async () => {
  const host = createPowerPointHost({});
  const fetchImpl = async () => jsonResponse({ error: { message: 'PPTX builder failed: template missing' } }, { ok: false, status: 503 });
  await assert.rejects(
    host.PowerPoint.run(ctx => insertResultSlideInPowerPoint(ctx, { latex: 'x = 2', fetchImpl })),
    err => err instanceof InsertError && err.code === 'http_error' && /template missing/.test(err.message) && /HTTP 503/.test(err.message),
  );
  assert.equal(host.calls.insertedSlides.length, 0);
});

test('PowerPoint: unreachable service explains how to start it', async () => {
  const host = createPowerPointHost({});
  const fetchImpl = async () => { throw new TypeError('fetch failed'); };
  await assert.rejects(
    host.PowerPoint.run(ctx => insertResultSlideInPowerPoint(ctx, { latex: 'x = 2', fetchImpl })),
    err => err instanceof InsertError && err.code === 'server_unavailable'
      && /not reachable/.test(err.message)
      && /formularly serve --https --port 8443/.test(err.message),
  );
});

test('PowerPoint: insertion rejects empty results', async () => {
  const host = createPowerPointHost({});
  await assert.rejects(
    host.PowerPoint.run(ctx => insertResultSlideInPowerPoint(ctx, { fetchImpl: async () => binaryResponse([1]) })),
    err => err instanceof InsertError && err.code === 'empty_result',
  );
});
