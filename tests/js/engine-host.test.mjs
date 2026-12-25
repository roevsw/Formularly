import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import { fileURLToPath } from 'node:url';
import { setFontMetrics } from '../../app/js/core/metrics.js';
import { parseLatex, toLatex } from '../../app/js/core/latex.js';
import { renderMathSvg } from '../../app/js/core/render.js';
import { renderEquationMetrics, semanticHash, formatHash } from '../../app/js/core/equation-object.js';
import { computeAnchor } from '../../app/js/core/eqmetrics.js';

setFontMetrics(JSON.parse(fs.readFileSync(new URL('../../app/data/font-metrics.json', import.meta.url), 'utf8')));

const QUADRATIC = String.raw`x = \frac{-b \pm \sqrt{b^2 - 4ac}}{2a}`;
const QUADRATIC_LATEX = String.raw`x=\frac{-b\pm \sqrt{b^{2}-4ac}}{2a}`;
const QUADRATIC_AST_HASH = 'ac413bc1d46ccb20bb71fe8b8c867b47951114e26f73f07250c54672b11e46e0';
const QUADRATIC_FORMAT_HASH = 'e50dfca393fb1b1762ef0874ed6b814eff8ea95ec3aeb4d67fd1923b71111127';
const FIXED_ID = 'eq_0123456789AB';
const FIXED_NOW = '2026-01-02T03:04:05Z';

function loadEngine() {
  const bundlePath = fileURLToPath(new URL('../../native/crates/formularly-js/src/engine_bundle.js', import.meta.url));
  const source = fs.readFileSync(bundlePath, 'utf8');
  new Function(source)();
  const engine = globalThis.FormularlyEngine;
  assert.ok(engine && typeof engine.invoke === 'function', 'bundle exposes FormularlyEngine.invoke');
  return engine;
}

function invoke(engine, method, args) {
  return JSON.parse(engine.invoke(method, JSON.stringify(args)));
}

test('engine bundle reports version and methods', () => {
  const engine = loadEngine();
  assert.equal(engine.version, '0.4.1.0');
  const health = invoke(engine, 'health', []).value;
  assert.equal(health.ok, true);
  assert.equal(health.version, '0.4.1.0');
  assert.equal(health.payloadFormat, 'formularly-equation');
  for (const method of ['renderEquation', 'renderAst', 'buildEquationObject', 'verifyEquationObject', 'equationToOfficeMeta', 'toWordOmml', 'batch']) {
    assert.ok(health.methods.includes(method), `method ${method}`);
  }
});

test('bundle rendering matches the application modules', () => {
  const engine = loadEngine();
  const result = invoke(engine, 'renderEquation', [QUADRATIC, '{}']);
  assert.equal(result.ok, true);
  const rendered = result.value;
  const doc = parseLatex(QUADRATIC, {}).doc;
  assert.equal(rendered.latex, QUADRATIC_LATEX);
  assert.equal(rendered.latex, toLatex(doc));
  const direct = renderMathSvg(doc, { fontSize: 24, color: '#111827' });
  assert.equal(rendered.svg, direct.svg);
  const metrics = renderEquationMetrics(doc, { fontSize: 12, color: '#111827' });
  assert.equal(rendered.render.width_pt, metrics.render.width_pt);
  assert.equal(rendered.render.height_pt, metrics.render.height_pt);
  assert.equal(rendered.render.depth_pt, metrics.render.depth_pt);
  assert.equal(rendered.render.baseline_half_points, metrics.render.baseline_half_points);
  const anchor = computeAnchor(direct.layout, 12, { quantize: 'ceil' });
  assert.equal(rendered.anchor.baseline16ths, anchor.baseline16ths);
  assert.equal(rendered.anchor.positionHalfpoints, anchor.positionHalfpoints);
  assert.equal(rendered.anchor.exactBaseline, true);
  assert.equal(rendered.hashes.ast, QUADRATIC_AST_HASH);
  assert.equal(rendered.hashes.semantic, semanticHash(doc));
  assert.equal(rendered.hashes.format, QUADRATIC_FORMAT_HASH);
  assert.equal(rendered.hashes.format, formatHash(doc, { fontSize: 12, color: '#111827' }, metrics.render));
});

test('bundle builds and verifies the canonical equation object', () => {
  const engine = loadEngine();
  const ast = invoke(engine, 'parseLatex', [QUADRATIC, '{}']).value;
  const options = { id: FIXED_ID, now: FIXED_NOW, title: 'Quadratic formula', description: 'Roots of ax^2 + bx + c = 0', render: false };
  const built = invoke(engine, 'buildEquationObject', [JSON.stringify(ast), JSON.stringify(options)]);
  assert.equal(built.ok, true);
  assert.equal(built.value.object.id, FIXED_ID);
  assert.ok(built.value.canonical.includes('"payload":"8ed33608e2c4b4c0d66d8e32904e3c94e26f98235627bc0810e074244314e60f"'));

  const full = invoke(engine, 'buildEquationObject', [QUADRATIC, JSON.stringify({
    id: FIXED_ID, now: FIXED_NOW, title: 'Quadratic formula', description: 'Roots of ax^2 + bx + c = 0',
  })]);
  assert.equal(full.ok, true);
  assert.equal(full.value.object.render.width_pt, 107.2265);
  assert.equal(full.value.object.hashes.payload, 'a0a6d99844f6cc3048767f3e3e7bca86180a4d726c55d5de217f291b072beac2');
  const verified = invoke(engine, 'verifyEquationObject', [full.value.canonical, '{}']);
  assert.equal(verified.value.ok, true);
  assert.equal(verified.value.hash_valid, true);

  const meta = invoke(engine, 'equationToOfficeMeta', [full.value.canonical, '{"host":"word"}']);
  assert.equal(meta.ok, true);
  assert.equal(meta.value.id, FIXED_ID);
  assert.equal(meta.value.host, 'word');
  assert.equal(meta.value.ommlSha256.length, 64);
});

test('bundle batch calls keep order and surface structured errors', () => {
  const engine = loadEngine();
  const batch = invoke(engine, 'batch', [JSON.stringify([
    { method: 'renderEquation', args: [QUADRATIC, '{}'] },
    { method: 'chemistry', args: ['no_such_action', '[]'] },
    { method: 'renderEquation', args: [String.raw`\ce{2H2 + O2 -> 2H2O}`, '{}'] },
  ])]);
  assert.equal(batch.ok, true);
  assert.equal(batch.value.length, 3);
  assert.equal(batch.value[0].ok, true);
  assert.equal(batch.value[1].ok, false);
  assert.equal(batch.value[1].error.code, 'unknown-chemistry-action');
  assert.equal(batch.value[2].ok, true);
  assert.ok(batch.value[2].value.latex.includes('\\ce{'));
  const bad = invoke(engine, 'parseEquationObject', ['{"format":"bogus"}', '{}']);
  assert.equal(bad.ok, false);
  assert.equal(bad.error.code, 'unsupported-format');
  assert.equal(bad.error.name, 'EquationObjectError');
});
