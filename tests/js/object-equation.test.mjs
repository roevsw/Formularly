import test from 'node:test';
import assert from 'node:assert/strict';
import './xml-dom.js';
import * as A from '../../app/js/core/ast.js';
import { parseLatex, toLatex } from '../../app/js/core/latex.js';
import { renderMathSvg } from '../../app/js/core/render.js';
import { buildMetaXml, parseMetaXml } from '../../office/shared/equation-meta.js';
import {
  PAYLOAD_FORMAT,
  SCHEMA,
  PAYLOAD_VERSION,
  PICTURE_SCHEMA,
  EquationObjectError,
  canonicalJson,
  sha256Hex,
  semanticProjection,
  formatProjection,
  astHash,
  semanticHash,
  formatHash,
  payloadHash,
  newEquationId,
  isValidEquationId,
  normalizeStyle,
  roundHalfUp,
  renderDerivations,
  normaliseRender,
  validateRenderRecord,
  renderEquationMetrics,
  buildEquationObject,
  parseEquationObject,
  tryParseEquationObject,
  verifyEquationObject,
  updateEquationObject,
  duplicateEquationObject,
  embedEquationInSvg,
  extractEquationFromSvg,
  extractEquationFromText,
  toWordOmml,
  equationToOfficeMeta,
  describeEquationObject,
  SVG_METADATA_ID,
} from '../../app/js/core/equation-object.js';

const FIXED_ID = 'eq_0123456789AB';
const FIXED_NOW = '2026-01-02T03:04:05Z';
const QUADRATIC = String.raw`x = \frac{-b \pm \sqrt{b^2 - 4ac}}{2a}`;
const SUMMATION = String.raw`\sum_{k=1}^{n} \frac{1}{k^2} = \frac{\pi^2}{6}`;

function astOf(latex, style = 'display') {
  const doc = A.normalizeMath(A.clone(parseLatex(latex).doc));
  doc.style = style;
  return doc;
}

function fixture(latex = QUADRATIC, opts = {}) {
  return buildEquationObject(astOf(latex), {
    id: FIXED_ID,
    now: FIXED_NOW,
    title: 'Quadratic formula',
    description: 'Roots of ax^2 + bx + c = 0',
    ...opts,
  });
}

test('sha256 matches known vectors', () => {
  assert.equal(sha256Hex(''), 'e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855');
  assert.equal(sha256Hex('abc'), 'ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad');
  assert.equal(
    sha256Hex('The quick brown fox jumps over the lazy dog'),
    'd7a8fbb307d7809469ca9abcb0082e4f8d5651e46d3cdb762d02d0bf37c9e592',
  );
  assert.match(sha256Hex('unicode: αβγ∑'), /^[0-9a-f]{64}$/);
});

test('canonicalJson sorts keys and formats numbers like the payload format', () => {
  assert.equal(canonicalJson({ b: 1, a: [true, null, 'x'] }), '{"a":[true,null,"x"],"b":1}');
  assert.equal(canonicalJson({ b: undefined, a: 'α' }), '{"a":"α"}');
  assert.equal(canonicalJson([1, { z: 1, a: 2 }]), '[1,{"a":2,"z":1}]');
  assert.equal(canonicalJson(0), '0');
  assert.equal(canonicalJson(-0), '0');
  assert.equal(canonicalJson(1.0), '1');
  assert.equal(canonicalJson(1.25), '1.25');
  assert.equal(canonicalJson(1e21), '1e+21');
  assert.equal(canonicalJson(1e-7), '1e-7');
  assert.throws(() => canonicalJson(Number.NaN), /non-finite/);
  assert.throws(() => canonicalJson('a\u0000b'), /NUL/);
});

test('render metrics derive Office integer anchors', () => {
  assert.equal(roundHalfUp(2.5), 3);
  assert.deepEqual(renderDerivations({ width_pt: 96, height_pt: 35, depth_pt: 12, dpi: 600 }), {
    width_twips: 1920,
    height_twips: 700,
    depth_twips: 240,
    width_emu: 1219200,
    height_emu: 444500,
    depth_emu: 152400,
    baseline_half_points: -24,
    pixel_width: 800,
    pixel_height: 292,
  });
  const render = normaliseRender({ width_pt: 10, height_pt: 4, depth_pt: 1.5, font_size_pt: 12, dpi: 300, color: '#000000' });
  assert.equal(render.width_twips, 200);
  assert.equal(render.width_emu, 127000);
  assert.equal(render.baseline_half_points, -3);
  assert.equal(render.pixel_width, 42);
  assert.deepEqual(validateRenderRecord(render), []);
  assert.deepEqual(validateRenderRecord(null), ['render.missing']);
  assert.ok(validateRenderRecord({ ...render, width_twips: 999 }).includes('render.width_twips_mismatch'));
  const metrics = renderEquationMetrics(astOf(QUADRATIC), { fontSize: 12, color: '#111827' });
  assert.ok(metrics.svg.startsWith('<svg'));
  assert.ok(metrics.width_em > 0);
  assert.ok(metrics.depth_em > 0);
  assert.equal(metrics.render.font_size_pt, 12);
  assert.equal(metrics.render.dpi, 600);
  assert.equal(metrics.render.color, '#111827');
  assert.ok(Math.abs(metrics.render.height_pt - metrics.height_em * 12) < 0.01);
  assert.equal(metrics.render.baseline_half_points, -roundHalfUp(metrics.render.depth_pt * 2));
  assert.deepEqual(validateRenderRecord(metrics.render), []);
});

test('buildEquationObject creates a complete canonical payload', () => {
  const ast = astOf(QUADRATIC);
  const obj = buildEquationObject(ast, {
    id: FIXED_ID,
    now: FIXED_NOW,
    title: 'Quadratic formula',
    description: 'Roots of ax^2 + bx + c = 0',
  });
  assert.equal(obj.format, PAYLOAD_FORMAT);
  assert.equal(obj.format, SCHEMA);
  assert.equal(obj.version, PAYLOAD_VERSION);
  assert.equal(obj.id, FIXED_ID);
  assert.equal(obj.rev, 1);
  assert.equal(obj.kind, 'display');
  assert.equal(obj.ast.style, 'display');
  assert.equal(obj.source, 'editor');
  assert.equal(obj.created, FIXED_NOW);
  assert.equal(obj.updated, FIXED_NOW);
  assert.equal(obj.metadata.title, 'Quadratic formula');
  assert.equal(obj.metadata.description, 'Roots of ax^2 + bx + c = 0');
  assert.equal(obj.latex, toLatex(ast));
  assert.deepEqual(obj.style, { fontSize: 12, color: '#111827' });
  assert.equal(obj.render.width_twips, roundHalfUp(obj.render.width_pt * 20));
  assert.equal(obj.render.height_emu, roundHalfUp(obj.render.height_pt * 12700));
  assert.equal(obj.render.baseline_half_points, -roundHalfUp(obj.render.depth_pt * 2));
  assert.deepEqual(validateRenderRecord(obj.render), []);
  assert.deepEqual(Object.keys(obj.hashes).sort(), ['ast', 'format', 'payload', 'semantic']);
  assert.equal(obj.hashes.ast, astHash(ast));
  assert.equal(obj.hashes.semantic, semanticHash(ast));
  assert.equal(obj.hashes.format, formatHash(ast, obj.style, obj.render));
  assert.equal(obj.hashes.payload, payloadHash(obj));
  assert.match(obj.hashes.payload, /^[0-9a-f]{64}$/);
  assert.equal('schema' in obj, false);
  assert.equal('anchor' in obj, false);
});

test('buildEquationObject honours kind, style, revision and render options', () => {
  const ast = astOf(QUADRATIC, 'inline');
  const obj = buildEquationObject(ast, {
    id: FIXED_ID,
    now: FIXED_NOW,
    kind: 'inline',
    fontSize: 18,
    color: '#ff0000',
    rev: 4,
    source: 'word',
  });
  assert.equal(obj.kind, 'inline');
  assert.equal(obj.ast.style, 'inline');
  assert.equal(obj.rev, 4);
  assert.equal(obj.source, 'word');
  assert.deepEqual(obj.style, { fontSize: 18, color: '#ff0000' });
  assert.equal(obj.render.font_size_pt, 18);
  assert.equal(obj.render.color, '#ff0000');
  const bare = buildEquationObject(astOf(QUADRATIC), { id: FIXED_ID, now: FIXED_NOW, render: false });
  assert.equal('render' in bare, false);
  const supplied = buildEquationObject(astOf(QUADRATIC), {
    id: FIXED_ID, now: FIXED_NOW,
    render: { width_pt: 96, height_pt: 35, depth_pt: 12, font_size_pt: 12, dpi: 600, color: '#000000' },
  });
  assert.equal(supplied.render.width_twips, 1920);
  assert.equal(supplied.render.baseline_half_points, -24);
  assert.equal(supplied.render.height_emu, 444500);
});

test('buildEquationObject rejects invalid ASTs and ids', () => {
  const malformed = { type: 'math', version: 1, style: 'display', children: [{ type: 'char', value: 3 }] };
  assert.throws(
    () => buildEquationObject(malformed, { id: FIXED_ID, strict: true }),
    err => err instanceof EquationObjectError && err.code === 'invalid-ast',
  );
  assert.equal(buildEquationObject(malformed, { id: FIXED_ID }).ast.children[0].value, '3');
  assert.throws(
    () => buildEquationObject(astOf(QUADRATIC), { id: 'not-an-id' }),
    err => err instanceof EquationObjectError && err.code === 'invalid-id',
  );
  assert.equal(isValidEquationId(newEquationId()), true);
  assert.equal(isValidEquationId('eq_0123456789ab'), false);
  assert.equal(isValidEquationId('123e4567-e89b-12d3-a456-426614174000'), true);
});

test('semantic hash ignores presentation and metadata; format hash covers presentation', () => {
  const base = astOf(QUADRATIC, 'display');
  const colored = A.clone(base);
  colored.children[0].color = '#ff0000';
  assert.equal(semanticHash(colored), semanticHash(base));
  assert.notEqual(formatHash(colored, {}, {}), formatHash(base, {}, {}));
  const withMetadata = A.clone(base);
  withMetadata.metadata = { savedAt: 'later' };
  assert.equal(semanticHash(withMetadata), semanticHash(base));
  const withoutColor = semanticProjection(colored);
  assert.equal('color' in withoutColor.children[0], false);
  assert.deepEqual(formatProjection(colored, {}, {}).nodes[0].attrs, { color: '#ff0000' });
  const inline = astOf(QUADRATIC, 'inline');
  assert.notEqual(semanticHash(inline), semanticHash(base));
  assert.equal(formatHash(inline, {}, {}), formatHash(base, {}, {}));
  const changed = A.clone(base);
  changed.children[0].value = 'y';
  assert.notEqual(semanticHash(changed), semanticHash(base));
  assert.equal(canonicalJson(semanticProjection(inline)).includes('"display"'), false);
});

test('normalizeStyle clamps invalid values and keeps extension keys', () => {
  assert.deepEqual(normalizeStyle({}), { fontSize: 12, color: '#111827' });
  assert.deepEqual(normalizeStyle({ fontSize: 999, color: '  ' }), { fontSize: 12, color: '#111827' });
  assert.deepEqual(normalizeStyle({ fontSize: '14.5', color: ' #2563eb ', bold: 1 }), {
    fontSize: 14.5, color: '#2563eb', bold: 1,
  });
});

test('parseEquationObject serialises and reloads JSON and preserves unknown keys', () => {
  const obj = fixture(SUMMATION, { title: 'Basel' });
  const parsed = parseEquationObject(JSON.stringify(obj));
  assert.equal(canonicalJson(parsed), canonicalJson(obj));
  assert.equal(parsed.id, obj.id);
  assert.equal(parsed.hashes.payload, obj.hashes.payload);
  const extended = JSON.parse(JSON.stringify(obj));
  extended.future_field = { keep: true };
  const withExtra = parseEquationObject(JSON.stringify(extended));
  assert.deepEqual(withExtra.future_field, { keep: true });
  assert.equal(verifyEquationObject(withExtra).ok, true);
  assert.notEqual(withExtra.hashes.payload, obj.hashes.payload);
  const legacy = JSON.parse(JSON.stringify(obj));
  delete legacy.hashes;
  const restamped = parseEquationObject(legacy);
  assert.equal(restamped.hashes.payload, obj.hashes.payload);
});

test('parseEquationObject accepts wrappers, .eqe files, picture payloads and missing ids', () => {
  const obj = fixture();
  const wrapped = parseEquationObject(JSON.stringify({ format: PAYLOAD_FORMAT, equation: obj }));
  assert.equal(wrapped.id, FIXED_ID);
  const eqe = parseEquationObject(JSON.stringify({
    format: 'equation-editor', version: 1, title: 'Saved', latex: 'x^2', ast: astOf('x^2'), savedAt: FIXED_NOW,
  }), { now: FIXED_NOW });
  assert.equal(eqe.source, 'import');
  assert.equal(eqe.metadata.title, 'Saved');
  assert.equal(isValidEquationId(eqe.id), true);

  const picture = {
    schema: PICTURE_SCHEMA,
    version: 1,
    format: PAYLOAD_FORMAT,
    id: FIXED_ID,
    rev: 3,
    kind: 'display',
    source: 'editor',
    created: FIXED_NOW,
    updated: FIXED_NOW,
    ast: astOf(SUMMATION),
    latex: toLatex(astOf(SUMMATION)),
    style: { fontSize: 12, color: '#111827' },
    metadata: { title: 'Picture title', alt: 'Picture alt' },
    render: { width_pt: 96, height_pt: 35, depth_pt: 12, font_size_pt: 12, dpi: 600, color: '#000000' },
    sha256: 'a'.repeat(64),
    ast_sha256: 'b'.repeat(64),
  };
  const svgWithPicture = `<svg xmlns="http://www.w3.org/2000/svg"><metadata id="${SVG_METADATA_ID}">${JSON.stringify(picture).replace(/&/g, '&amp;').replace(/</g, '&lt;')}</metadata></svg>`;
  const fromPicture = parseEquationObject(svgWithPicture);
  assert.equal(fromPicture.id, FIXED_ID);
  assert.equal(fromPicture.rev, 3);
  assert.equal(fromPicture.metadata.title, 'Picture title');
  assert.equal(fromPicture.metadata.alt, 'Picture alt');
  assert.equal(fromPicture.hashes.semantic, semanticHash(picture.ast));
  assert.equal(fromPicture.render.width_pt, 96);
  assert.equal(fromPicture.render.baseline_half_points, -24);
  assert.equal('schema' in fromPicture, false);
  assert.equal('sha256' in fromPicture, false);
  assert.deepEqual(validateRenderRecord(fromPicture.render), []);

  const missing = JSON.parse(JSON.stringify(obj));
  delete missing.id;
  assert.throws(
    () => parseEquationObject(missing),
    err => err instanceof EquationObjectError && err.code === 'invalid-id',
  );
  const assigned = parseEquationObject(missing, { assignMissingId: true });
  assert.equal(isValidEquationId(assigned.id), true);
});

test('parseEquationObject reports stable error codes', () => {
  const cases = [
    ['{not json', 'invalid-json'],
    [JSON.stringify({ format: 'other/9', ast: astOf('x') }), 'unsupported-format'],
    [JSON.stringify({ format: PAYLOAD_FORMAT, version: 2, id: FIXED_ID, ast: astOf('x') }), 'unsupported-version'],
    [JSON.stringify({ format: PAYLOAD_FORMAT, id: FIXED_ID }), 'invalid-ast'],
    [JSON.stringify({ format: PAYLOAD_FORMAT, id: FIXED_ID, ast: 'x' }), 'invalid-ast'],
    [JSON.stringify({ format: PAYLOAD_FORMAT, id: 'bad', ast: astOf('x') }), 'invalid-id'],
  ];
  for (const [payload, code] of cases) {
    const result = tryParseEquationObject(payload);
    assert.equal(result.ok, false, code);
    assert.equal(result.error.code, code);
  }
  assert.equal(tryParseEquationObject('').error.code, 'invalid-json');
  const strictBad = JSON.stringify({
    format: PAYLOAD_FORMAT, id: FIXED_ID,
    ast: { type: 'math', version: 1, style: 'display', children: [{ type: 'char', value: 1 }] },
  });
  assert.equal(tryParseEquationObject(strictBad).ok, true);
  assert.equal(tryParseEquationObject(strictBad, { strict: true }).error.code, 'invalid-ast');
});

test('verifyEquationObject checks structure and all four hashes', () => {
  const obj = fixture();
  const good = verifyEquationObject(obj);
  assert.equal(good.ok, true);
  assert.equal(good.hash_valid, true);
  assert.equal(good.hashes_present, true);
  assert.equal(good.ast_match, true);
  assert.equal(good.semantic_match, true);
  assert.equal(good.format_match, true);
  assert.equal(good.payload_match, true);

  const tampered = A.clone(obj);
  tampered.ast.children[0].value = 'z';
  const bad = verifyEquationObject(tampered);
  assert.equal(bad.ok, false);
  assert.equal(bad.semantic_match, false);
  assert.equal(bad.payload_match, false);
  assert.ok(bad.errors.some(e => e.code === 'hash.semantic_mismatch'));
  assert.ok(bad.errors.some(e => e.code === 'hash.payload_mismatch'));

  const restyled = A.clone(obj);
  restyled.style.color = '#000000';
  const fmt = verifyEquationObject(restyled);
  assert.equal(fmt.ok, false);
  assert.equal(fmt.semantic_match, true);
  assert.equal(fmt.format_match, false);
  assert.equal(fmt.payload_match, false);

  const missingRender = A.clone(obj);
  delete missingRender.render;
  assert.ok(verifyEquationObject(missingRender).errors.some(e => e.code === 'render.missing'));

  const badRender = A.clone(obj);
  badRender.render.width_twips += 1;
  assert.ok(verifyEquationObject(badRender).errors.some(e => e.code === 'render.invalid'));

  const legacy = A.clone(obj);
  delete legacy.hashes;
  const missing = verifyEquationObject(legacy);
  assert.equal(missing.ok, false);
  assert.equal(missing.hashes_present, false);
  assert.ok(missing.errors.some(e => e.code === 'payload.hashes_missing'));
});

test('updateEquationObject applies revision and hash rules', () => {
  const base = fixture();
  const later = '2026-02-03T04:05:06Z';

  const same = updateEquationObject(base, A.clone(base.ast), { now: later });
  assert.equal(same.changed, false);
  assert.equal(same.formatChanged, false);
  assert.equal(same.metadataChanged, false);
  assert.equal(same.revisionBumped, false);
  assert.equal(same.object.rev, 1);
  assert.equal(same.object.updated, FIXED_NOW);
  assert.equal(same.object.hashes.payload, base.hashes.payload);

  const rootMeta = A.clone(base.ast);
  rootMeta.metadata = { timestamp: 'x' };
  const metaRes = updateEquationObject(base, rootMeta, { now: later });
  assert.equal(metaRes.changed, false);
  assert.equal(metaRes.revisionBumped, false);
  assert.equal(metaRes.object.rev, 1);

  const editedAst = A.clone(base.ast);
  editedAst.children[0].value = 'y';
  const edited = updateEquationObject(base, editedAst, { now: later });
  assert.equal(edited.changed, true);
  assert.equal(edited.revisionBumped, true);
  assert.equal(edited.previousRev, 1);
  assert.equal(edited.object.rev, 2);
  assert.equal(edited.object.updated, later);
  assert.equal(edited.object.created, FIXED_NOW);
  assert.equal(edited.object.id, FIXED_ID);
  assert.equal(edited.object.metadata.title, 'Quadratic formula');
  assert.notEqual(edited.object.hashes.semantic, base.hashes.semantic);
  assert.equal(verifyEquationObject(edited.object).ok, true);

  const coloredAst = A.clone(base.ast);
  coloredAst.children[0].color = '#00ff00';
  const formatted = updateEquationObject(base, coloredAst, { now: later });
  assert.equal(formatted.changed, false);
  assert.equal(formatted.formatChanged, true);
  assert.equal(formatted.revisionBumped, false);
  assert.equal(formatted.object.rev, 1);
  assert.equal(formatted.object.updated, later);
  assert.equal(verifyEquationObject(formatted.object).ok, true);

  const styled = updateEquationObject(base, base.ast, { now: later, color: '#00ff00', fontSize: 16 });
  assert.equal(styled.changed, false);
  assert.equal(styled.formatChanged, true);
  assert.equal(styled.revisionBumped, false);
  assert.equal(styled.object.rev, 1);
  assert.equal(styled.object.style.color, '#00ff00');
  assert.equal(styled.object.style.fontSize, 16);
  assert.equal(styled.object.render.font_size_pt, 16);
  assert.equal(styled.object.render.color, '#00ff00');

  const inlined = updateEquationObject(base, base.ast, { now: later, kind: 'inline' });
  assert.equal(inlined.changed, true);
  assert.equal(inlined.revisionBumped, true);
  assert.equal(inlined.object.kind, 'inline');
  assert.equal(inlined.object.ast.style, 'inline');
  assert.equal(inlined.object.rev, 2);

  const retitled = updateEquationObject(base, base.ast, { now: later, title: 'Renamed', description: 'Desc' });
  assert.equal(retitled.changed, false);
  assert.equal(retitled.formatChanged, false);
  assert.equal(retitled.metadataChanged, true);
  assert.equal(retitled.object.rev, 1);
  assert.equal(retitled.object.updated, later);
  assert.equal(retitled.object.metadata.title, 'Renamed');
  assert.equal(retitled.object.metadata.description, 'Desc');
  const cleared = updateEquationObject(retitled.object, base.ast, { now: later, title: null });
  assert.equal('title' in cleared.object.metadata, false);

  const forced = updateEquationObject(base, base.ast, { now: later, force: true });
  assert.equal(forced.changed, false);
  assert.equal(forced.revisionBumped, true);
  assert.equal(forced.object.rev, 2);

  const fromWrapper = updateEquationObject(base, { ast: editedAst }, { now: later });
  assert.equal(fromWrapper.object.rev, 2);

  const suppliedRender = { width_pt: 96, height_pt: 35, depth_pt: 12, font_size_pt: 12, dpi: 600, color: '#000000' };
  const withRender = updateEquationObject(base, base.ast, { now: later, render: suppliedRender });
  assert.equal(withRender.object.render.width_twips, 1920);
  assert.equal(withRender.object.render.baseline_half_points, -24);
  const keptRender = updateEquationObject(base, base.ast, { now: later, render: false });
  assert.equal(keptRender.object.render.width_pt, base.render.width_pt);

  assert.throws(
    () => updateEquationObject(base, null),
    err => err instanceof EquationObjectError && err.code === 'invalid-ast',
  );
  assert.throws(
    () => updateEquationObject(base, {
      type: 'math', version: 1, style: 'display', children: [{ type: 'char', value: 5 }],
    }, { strict: true }),
    err => err instanceof EquationObjectError && err.code === 'invalid-ast',
  );
});

test('duplicateEquationObject allocates a new identity, resets revision and rekeys media', () => {
  const base = fixture(QUADRATIC, { extra: { origin: 'editor' } });
  base.rev = 5;
  const copy = duplicateEquationObject(base, { id: 'eq_FFFFFFFFFFFF', now: '2026-03-04T05:06:07Z', host: 'pptx' });
  assert.equal(copy.id, 'eq_FFFFFFFFFFFF');
  assert.equal(copy.rev, 1);
  assert.equal(copy.hashes.semantic, base.hashes.semantic);
  assert.equal(copy.hashes.format, base.hashes.format);
  assert.equal(copy.metadata.title, 'Quadratic formula');
  assert.equal(copy.created, '2026-03-04T05:06:07Z');
  assert.equal(copy.hashes.payload, payloadHash(copy));
  assert.equal(base.id, FIXED_ID);
  assert.equal(base.rev, 5);

  const withMedia = fixture(QUADRATIC, {
    render: {
      width_pt: 96, height_pt: 35, depth_pt: 12, font_size_pt: 12, dpi: 600, color: '#000000',
      media: { png: `word/media/eqe_${FIXED_ID}.png`, svg: `word/media/eqe_${FIXED_ID}.svg` },
    },
  });
  const moved = duplicateEquationObject(withMedia, { id: 'eq_AAAAAAAAAAAA', now: FIXED_NOW, host: 'powerpoint' });
  assert.equal(moved.render.media.png, 'ppt/media/eqe_eq_AAAAAAAAAAAA.png');
  assert.equal(moved.render.media.svg, 'ppt/media/eqe_eq_AAAAAAAAAAAA.svg');
  assert.equal(verifyEquationObject(moved).ok, true);
});

test('SVG payload embedding serialises and reloads and replaces existing metadata', () => {
  const obj = fixture(QUADRATIC, { title: 'A <b> & "quoted" title' });
  const svg = renderMathSvg(obj.ast, { fontSize: 24 }).svg;
  const embedded = embedEquationInSvg(svg, obj);
  assert.ok(embedded.includes(`<metadata id="${SVG_METADATA_ID}"`));
  assert.equal(embedded.split('<metadata').length - 1, 1);
  const extracted = extractEquationFromSvg(embedded);
  assert.equal(extracted.id, obj.id);
  assert.equal(extracted.hashes.payload, obj.hashes.payload);
  assert.equal(extracted.metadata.title, obj.metadata.title);
  const parsed = parseEquationObject(embedded);
  assert.equal(parsed.id, FIXED_ID);
  assert.deepEqual(parsed.ast, obj.ast);
  assert.equal(parsed.hashes.payload, obj.hashes.payload);
  const twice = embedEquationInSvg(embedded, obj);
  assert.equal(twice.split('<metadata').length - 1, 1);
  assert.equal(extractEquationFromSvg('<svg xmlns="http://www.w3.org/2000/svg"></svg>'), null);
  assert.equal(extractEquationFromText(JSON.stringify(obj)).id, FIXED_ID);
  const dataUrl = 'data:image/svg+xml;base64,' + Buffer.from(embedded, 'utf8').toString('base64');
  assert.equal(extractEquationFromText(dataUrl).id, FIXED_ID);
  assert.equal(extractEquationFromText('plain text'), null);
  assert.throws(
    () => embedEquationInSvg('<div>no svg</div>', obj),
    err => err instanceof EquationObjectError && err.code === 'invalid-svg',
  );
});

test('toWordOmml produces display and inline Word math', () => {
  const obj = fixture();
  const display = toWordOmml(obj);
  assert.equal(display.display, true);
  assert.match(display.omml, /<m:oMathPara/);
  assert.match(display.omml, /<m:oMath/);
  assert.match(display.omml, /<m:f>/);
  assert.match(display.omml, /<m:rad>/);
  assert.equal(display.latex, obj.latex);
  const inline = toWordOmml(obj, { display: false });
  assert.equal(inline.display, false);
  assert.match(inline.omml, /^<m:oMath/);
  assert.doesNotMatch(inline.omml, /oMathPara/);
  const fromAst = toWordOmml(astOf('x^2 + 1', 'inline'));
  assert.equal(fromAst.display, false);
  assert.match(fromAst.omml, /<m:sSup>/);
});

test('equationToOfficeMeta bridges to the shared metadata XML helpers', () => {
  const obj = buildEquationObject(astOf(QUADRATIC), {
    id: '123e4567-e89b-12d3-a456-426614174000', now: FIXED_NOW, source: 'editor',
  });
  const meta = equationToOfficeMeta(obj, { host: 'pptx' });
  assert.equal(meta.id, obj.id);
  assert.equal(meta.rev, 1);
  assert.equal(meta.host, 'powerpoint');
  assert.equal(meta.display, true);
  assert.equal(meta.schema, 'eqe.equation/1');
  assert.match(meta.ommlSha256, /^[0-9a-f]{64}$/);
  assert.equal(meta.origin, 'editor');
  const xml = buildMetaXml(meta);
  const parsed = parseMetaXml(xml);
  assert.equal(parsed.id, obj.id);
  assert.equal(parsed.rev, 1);
  assert.equal(parsed.display, true);
  assert.equal(parsed.ommlSha256, meta.ommlSha256);
  assert.equal(toLatex(parsed.ast), obj.latex);
});

test('describeEquationObject exposes readable summaries', () => {
  const obj = fixture(SUMMATION, { title: 'Basel problem', description: 'zeta(2)' });
  const summary = describeEquationObject(obj);
  assert.equal(summary.id, FIXED_ID);
  assert.equal(summary.rev, 1);
  assert.equal(summary.kind, 'display');
  assert.equal(summary.title, 'Basel problem');
  assert.equal(summary.description, 'zeta(2)');
  assert.equal(summary.semantic_hash, obj.hashes.semantic);
  assert.equal(summary.payload_hash, obj.hashes.payload);
  assert.ok(summary.nodeCount > 3);
  assert.equal(summary.latex, obj.latex);
});
