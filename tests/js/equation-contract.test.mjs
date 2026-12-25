// Cross-host contract vectors shared with the Python Word automation tests:
// identity, alternative text, canonical payload JSON/hashes, metadata XML,
// native customXml stores, picture descriptions and PowerPoint tags.
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import './xml-dom.js';
import {
  canonicalJson, sha256Hex, isValidEquationId as engineIsValidId, newEquationId,
  equationToOfficeMeta, canonicalJson as engineCanonicalJson, verifyEquationObject,
} from '../../app/js/core/equation-object.js';
import {
  ID_ALPHABET, mintEquationId, isCanonicalEquationId, isLegacyEquationId, isValidEquationId,
  tagForId, idFromTag, namespaceForId, idFromNamespace, buildAltText, parseAltTextReference,
  equationIdsFromText, canonicalJson as metaCanonicalJson, sha256Hex as metaSha256Hex,
  buildMetaXml, parseMetaXml, toCanonicalPayload, fromCanonicalPayload,
  NATIVE_STORE_NS, META_SCHEMA, PAYLOAD_FORMAT, PAYLOAD_VERSION,
} from '../../office/shared/equation-meta.js';
import { equationIdsFromText as linkIds, findOpenTarget, buildAltText as linkAltText } from '../../office/shared/open-link.js';
import { extractOwnReferenceFromOoxml, exportOwnDocument } from '../../office/shared/own-equation.js';
import { saveEquationMetaOnShape, readEquationMetaFromShape } from '../../office/shared/pptx-addin.js';
import { readEquationAtSelection } from '../../office/shared/word-addin.js';
import { createWordHost, createPowerPointHost, binaryResponse } from './mock-office.js';

const FIXTURE = JSON.parse(fs.readFileSync(new URL('../fixtures/equation-contract.json', import.meta.url), 'utf8'));
const PAYLOAD = FIXTURE.payload;

test('id vectors agree across the editor, add-ins and native rule', () => {
  assert.equal(ID_ALPHABET, '0123456789ABCDEFGHJKMNPQRSTVWXYZ');
  for (const item of FIXTURE.ids) {
    assert.equal(isCanonicalEquationId(item.id), item.canonical, `canonical ${item.id}`);
    assert.equal(isLegacyEquationId(item.id), item.legacy, `legacy ${item.id}`);
    assert.equal(isValidEquationId(item.id), item.accepted, `accepted ${item.id}`);
    assert.equal(engineIsValidId(item.id), item.accepted, `editor accepted ${item.id}`);
  }
  assert.match(newEquationId(), /^eq_[0-9A-HJKMNP-TV-Z]{12}$/);
  for (let i = 0; i < 8; i += 1) {
    const id = mintEquationId();
    assert.match(id, /^eq_[0-9A-HJKMNP-TV-Z]{12}$/);
    assert.equal(isCanonicalEquationId(id), true);
  }
  assert.notEqual(mintEquationId(), mintEquationId());
});

test('tags and namespaces use canonical ids and read legacy tags', () => {
  const id = FIXTURE.canonicalId;
  assert.equal(tagForId(id), `eqe:v1:${id}`);
  assert.equal(idFromTag(`eqe:v1:${id}`), id);
  assert.equal(idFromTag(`meq:${id}`), id);
  assert.equal(idFromTag(`eqe:${id}`), id);
  assert.equal(idFromTag(`eqe:v1:${FIXTURE.legacyUuid}`), FIXTURE.legacyUuid);
  assert.equal(idFromTag('eqe:v1:garbage'), null);
  assert.equal(namespaceForId(id), `urn:eqe:equation:v1:${id}`);
  assert.equal(idFromNamespace(`urn:eqe:equation:v1:${id}`), id);
  assert.equal(idFromNamespace('urn:eqe:equation:v1:garbage'), null);
  assert.equal(idFromNamespace(`urn:eqe:equation:v1:${FIXTURE.legacyUuid}`), FIXTURE.legacyUuid);
});

test('alt-text vectors parse across the add-in helpers', () => {
  for (const item of FIXTURE.altText) {
    const ref = parseAltTextReference(item.text);
    if (item.id === null) {
      assert.equal(ref, null, item.text);
      assert.deepEqual(equationIdsFromText(item.text), []);
      assert.equal(linkIds(item.text).length, 0);
      continue;
    }
    assert.ok(ref, `parse ${item.text}`);
    assert.equal(ref.id, item.id, `id for ${item.text}`);
    assert.equal(ref.rev, item.rev, `rev for ${item.text}`);
    assert.deepEqual(equationIdsFromText(item.text), [item.id], `ids for ${item.text}`);
    assert.deepEqual(linkIds(item.text), [item.id], `link ids for ${item.text}`);
    const target = findOpenTarget(item.text);
    assert.ok(target && target.equationId === item.id, `target for ${item.text}`);
  }
  assert.equal(buildAltText(FIXTURE.canonicalId, 3), `Formularly equation ${FIXTURE.canonicalId} rev 3`);
  assert.equal(buildAltText(FIXTURE.canonicalId), `Formularly equation ${FIXTURE.canonicalId}`);
  assert.equal(linkAltText(FIXTURE.canonicalId, 2), `Formularly equation ${FIXTURE.canonicalId} rev 2`);
});

test('canonical JSON and SHA-256 match the shared payload vectors', () => {
  assert.equal(canonicalJson(PAYLOAD), FIXTURE.canonicalJson);
  assert.equal(engineCanonicalJson(PAYLOAD), FIXTURE.canonicalJson);
  assert.equal(metaCanonicalJson(PAYLOAD), FIXTURE.canonicalJson);
  assert.equal(sha256Hex(canonicalJson(PAYLOAD.ast)), FIXTURE.astSha256);
  assert.equal(metaSha256Hex(metaCanonicalJson(PAYLOAD.ast)), FIXTURE.astSha256);
  assert.equal(sha256Hex(''), 'e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855');
  assert.equal(sha256Hex('abc'), 'ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad');
  assert.equal(PAYLOAD.hashes.payload, FIXTURE.payloadHash);
  assert.equal(verifyEquationObject(PAYLOAD).ok, true);
  assert.equal(PAYLOAD.format, PAYLOAD_FORMAT);
  assert.equal(PAYLOAD.version, PAYLOAD_VERSION);
});

test('metadata XML written by the automation layer parses into the canonical payload', () => {
  const meta = parseMetaXml(FIXTURE.metaXml);
  assert.equal(meta.id, PAYLOAD.id);
  assert.equal(meta.rev, PAYLOAD.rev);
  assert.equal(meta.schema, META_SCHEMA);
  assert.equal(meta.latex, PAYLOAD.latex);
  assert.equal(meta.language, PAYLOAD.metadata.description);
  assert.equal(meta.metrics.width_pt, 96);
  assert.equal(meta.metrics.baseline_pt, 12);
  assert.deepEqual(meta.ast, PAYLOAD.ast);
  assert.deepEqual(toCanonicalPayload(meta), PAYLOAD);
});

test('legacy add-in metadata with a UUID id still reads', () => {
  const meta = parseMetaXml(FIXTURE.legacyMetaXml);
  assert.equal(meta.id, FIXTURE.legacyUuid);
  assert.equal(meta.rev, 2);
  assert.equal(meta.legacyId, true);
  assert.equal(meta.idInvalid, undefined);
  assert.equal(meta.ommlSha256, 'a'.repeat(64));
  assert.deepEqual(meta.ast, PAYLOAD.ast);
});

test('native customXml store is read as metadata', () => {
  const meta = parseMetaXml(FIXTURE.nativeStoreXml, { eqId: PAYLOAD.id });
  assert.equal(meta.id, PAYLOAD.id);
  assert.equal(meta.rev, PAYLOAD.rev);
  assert.equal(meta.latex, PAYLOAD.latex);
  assert.deepEqual(meta.ast, PAYLOAD.ast);
  assert.deepEqual(toCanonicalPayload(meta), PAYLOAD);
  assert.throws(() => parseMetaXml(FIXTURE.nativeStoreXml, { eqId: 'eq_ZZZZZZZZZZZZ' }), /not in the customXml store/);
});

test('buildMetaXml round-trips the full canonical payload', () => {
  const meta = equationToOfficeMeta(PAYLOAD, { host: 'word' });
  assert.equal(meta.schema, META_SCHEMA);
  assert.equal(meta.latex, PAYLOAD.latex);
  assert.equal(meta.metrics.width_pt, 96);
  assert.equal(meta.payload.id, PAYLOAD.id);
  const xml = buildMetaXml(meta);
  assert.match(xml, /<eqe:payload format="formularly-equation\/1">/);
  assert.match(xml, /<eqe:ast format="eqe-json\/1">/);
  const back = parseMetaXml(xml);
  assert.equal(back.id, PAYLOAD.id);
  assert.equal(back.sha256, PAYLOAD.hashes.ast);
  assert.deepEqual(toCanonicalPayload(back), PAYLOAD);
  assert.deepEqual(fromCanonicalPayload(PAYLOAD, { host: 'word' }).ast, PAYLOAD.ast);
});

test('picture OOXML descriptions yield the canonical reference', () => {
  const id = FIXTURE.canonicalId;
  assert.deepEqual(extractOwnReferenceFromOoxml(`<wp:docPr descr="Formularly equation ${id} rev 3"/>`), { id, rev: 3 });
  assert.deepEqual(extractOwnReferenceFromOoxml(`<pic:cNvPr descr="x squared [eqe:v1:${id}#r2]"/>`), { id, rev: 2 });
  assert.deepEqual(extractOwnReferenceFromOoxml(`<p:cNvPr name="Formularly Equation ${id}"/>`), { id, rev: null });
  assert.deepEqual(extractOwnReferenceFromOoxml(`<wp:docPr descr="Formularly equation ${FIXTURE.legacyUuid} rev 5"/>`), { id: FIXTURE.legacyUuid, rev: 5 });
  assert.equal(extractOwnReferenceFromOoxml('<wp:docPr descr="plain picture"/>'), null);
});

test('Word reads an own equation from the native customXml store', async () => {
  const id = FIXTURE.canonicalId;
  const host = createWordHost({
    selectionOoxml: `<w:document><w:body><w:p><w:r><w:drawing><wp:docPr descr="Formularly equation ${id} rev ${PAYLOAD.rev}"/></w:drawing></w:r></w:p></w:body></w:document>`,
    customXml: [{ namespaceUri: NATIVE_STORE_NS, xml: FIXTURE.nativeStoreXml }],
  });
  const res = await host.Word.run(ctx => readEquationAtSelection(ctx));
  assert.equal(res.found, true);
  assert.equal(res.mode, 'own-equation');
  assert.equal(res.id, id);
  assert.equal(res.rev, PAYLOAD.rev);
  assert.equal(res.latex, PAYLOAD.latex);
  assert.equal(res.storedAst.type, 'math');
});

test('Word export reads the revision header from the local service', async () => {
  let calls = 0;
  const fetchImpl = async () => {
    calls += 1;
    return binaryResponse([0x50, 0x4b], {
      headers: { 'X-Equation-Id': FIXTURE.canonicalId, 'X-Equation-Rev': '7', 'X-Equation-Validation': '{"ok":true}' },
    });
  };
  const built = await exportOwnDocument({ latex: 'x = 2', id: FIXTURE.canonicalId, fetchImpl });
  assert.equal(calls, 1);
  assert.equal(built.id, FIXTURE.canonicalId);
  assert.equal(built.rev, 7);
});

test('PowerPoint shape tags use the canonical FEQ_* names and read legacy tags', async () => {
  const previousOffice = globalThis.Office;
  globalThis.Office = { context: { requirements: { isSetSupported: () => true } } };
  try {
  const host = createPowerPointHost({ shapes: [{ id: 's1', name: 'Equation', text: '' }] });
  const meta = { id: FIXTURE.canonicalId, rev: 3, host: 'powerpoint', display: true, ast: PAYLOAD.ast, latex: PAYLOAD.latex, origin: 'editor' };
  const saved = await host.PowerPoint.run(async (ctx) => {
    const shapes = ctx.presentation.getSelectedShapes();
    const shape = shapes.items[0];
    const res = await saveEquationMetaOnShape(ctx, shape, meta);
    const read = await readEquationMetaFromShape(ctx, shape);
    return { res, read };
  });
  assert.equal(saved.res.id, FIXTURE.canonicalId);
  assert.equal(saved.read.found, true);
  assert.equal(saved.read.id, FIXTURE.canonicalId);
  assert.equal(saved.read.rev, 3);
  assert.equal(saved.read.metadata.latex, PAYLOAD.latex);

  const legacyHost = createPowerPointHost({
    shapes: [{ id: 's2', name: 'Equation', text: '', tags: { 'eqe.id': FIXTURE.canonicalId, 'eqe.rev': '2' } }],
  });
  const legacy = await legacyHost.PowerPoint.run(async (ctx) => {
    const shape = ctx.presentation.getSelectedShapes().items[0];
    return readEquationMetaFromShape(ctx, shape);
  });
  assert.equal(legacy.found, true);
  assert.equal(legacy.id, FIXTURE.canonicalId);
  assert.equal(legacy.rev, 2);

  const namedHost = createPowerPointHost({
    shapes: [{ id: 's3', name: `Formularly Equation ${FIXTURE.canonicalId}`, text: '' }],
  });
  const named = await namedHost.PowerPoint.run(async (ctx) => {
    const shape = ctx.presentation.getSelectedShapes().items[0];
    return readEquationMetaFromShape(ctx, shape);
  });
  assert.equal(named.found, true);
  assert.equal(named.id, FIXTURE.canonicalId);
  } finally {
    if (previousOffice === undefined) delete globalThis.Office;
    else globalThis.Office = previousOffice;
  }
});
