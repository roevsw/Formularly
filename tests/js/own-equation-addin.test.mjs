// Own-equation behaviour of the Office add-ins: insert/update go through the
// local service and insert Formularly's own equation objects, while the
// explicit Convert to Word equation action still writes OMML.
import test from 'node:test';
import './xml-dom.js';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { parseLatex, toLatex } from '../../app/js/core/latex.js';
import { addPngTextChunks } from '../../app/js/core/eqpicture.js';
import { createWordHost, createPowerPointHost, binaryResponse } from './mock-office.js';
import {
  insertEquation, saveEquation, readEquationAtSelection, convertToWordEquation, insertBareEquation,
} from '../../office/shared/word-addin.js';
import {
  insertEquationAsNewSlide, readEquationMetaFromShape, saveEquationMetaOnShape,
} from '../../office/shared/pptx-addin.js';
import {
  pictureFormatForHost, exportOwnPicture, parsePngEquationPayload,
} from '../../office/shared/own-equation.js';
import {
  namespaceForId, buildMetaXml, parseMetaXml, tagForId, buildStoreXml, buildAltText, NATIVE_STORE_NS,
} from '../../office/shared/equation-meta.js';

const ID = 'eq_AAAAAAAAAAAA';

function ownResponse(bytes = [0x50, 0x4b, 0x03, 0x04], id = ID, rev = 1) {
  return async (url, init) => {
    ownResponse.last = { url, body: JSON.parse(init.body) };
    return binaryResponse(bytes, {
      headers: { 'X-Equation-Id': id, 'X-Equation-Rev': String(rev), 'X-Equation-Validation': '{"ok":true}' },
    });
  };
}

test('Word insertEquation writes Formularly own equation via /api/export/docx', async () => {
  const host = createWordHost({});
  const ast = parseLatex('x^2 = 4').doc;
  const res = await host.Word.run(ctx => insertEquation(ctx, {
    ast, display: true, title: 'Equation', fetchImpl: ownResponse(),
  }));
  assert.equal(res.mode, 'own-equation');
  assert.equal(res.id, ID);
  assert.equal(res.rev, 1);
  assert.equal(res.tag, tagForId(ID));
  assert.equal(ownResponse.last.url, '/api/export/docx');
  assert.equal(ownResponse.last.body.inline, false);
  assert.equal(ownResponse.last.body.title, '');
  assert.equal(ownResponse.last.body.id, undefined);
  assert.equal(host.calls.insertedOoxml.length, 0, 'no OMML written');
  assert.equal(host.calls.contentControls.length, 0, 'no content control wrapper');
  assert.equal(host.calls.insertedFiles.length, 1);
  assert.equal(host.calls.insertedFiles[0].location, 'Replace');
  assert.equal(host.calls.insertedFiles[0].base64, 'UEsDBA==');
  assert.equal(host.calls.customXmlAdded.length, 1);
  assert.match(host.calls.customXmlAdded[0], /id="eq_AAAAAAAAAAAA"/);
  assert.equal(res.wrappedWithSdt, false);
});

test('Word insertBareEquation also inserts an own equation without a content control', async () => {
  const host = createWordHost({});
  const res = await host.Word.run(ctx => insertBareEquation(ctx, {
    ast: parseLatex('y = 1').doc, display: false, fetchImpl: ownResponse(),
  }));
  assert.equal(res.mode, 'own-equation');
  assert.equal(ownResponse.last.body.inline, true);
  assert.equal(host.calls.insertedOoxml.length, 0);
  assert.equal(host.calls.insertedFiles.length, 1);
});

test('Word readEquationAtSelection recognises an own equation and its metadata', async () => {
  const ast = parseLatex('x^2 = 4').doc;
  const xml = buildMetaXml({ id: ID, rev: 2, schema: 'eqe.equation/1', host: 'word', display: true, ast, origin: 'editor' });
  const host = createWordHost({
    selectionOoxml: `<w:document><w:body><w:p><w:r><w:object><o:OLEObject ProgID="Formularly.Equation"/></w:object></w:r></w:p><wp:docPr descr="Formularly equation ${ID}"/></w:body></w:document>`,
    customXml: [{ namespaceUri: namespaceForId(ID), xml }],
  });
  const res = await host.Word.run(ctx => readEquationAtSelection(ctx));
  assert.equal(res.found, true);
  assert.equal(res.mode, 'own-equation');
  assert.equal(res.id, ID);
  assert.equal(res.rev, 2);
  assert.equal(res.display, true);
  assert.equal(res.storedAst.type, 'math');
  assert.equal(host.calls.insertedOoxml.length, 0);
});

test('Word saveEquation updates an own equation with the same id and bumped revision', async () => {
  const ast = parseLatex('x = 3').doc;
  const xml = buildMetaXml({ id: ID, rev: 2, host: 'word', display: true, ast, origin: 'editor' });
  const host = createWordHost({
    customXml: [{ namespaceUri: namespaceForId(ID), xml }],
  });
  const res = await host.Word.run(ctx => saveEquation(ctx, {
    id: ID, ast, display: true, fetchImpl: ownResponse([1, 2], ID, 3),
  }));
  assert.equal(res.id, ID);
  assert.equal(res.rev, 3);
  assert.equal(ownResponse.last.body.id, ID);
  assert.equal(ownResponse.last.body.rev, 3);
  assert.equal(host.calls.insertedFiles.length, 1);
  assert.equal(host.calls.insertedOoxml.length, 0);
});

test('Word convertToWordEquation is the explicit OMML path', async () => {
  const host = createWordHost({});
  const res = await host.Word.run(ctx => convertToWordEquation(ctx, {
    ast: parseLatex('x = 1').doc, display: true, title: 'Equation',
  }));
  assert.equal(host.calls.insertedFiles.length, 0);
  assert.equal(host.calls.insertedOoxml.length, 1);
  assert.match(host.calls.insertedOoxml[0].flat, /<m:oMath>/);
  assert.equal(host.calls.contentControls.length, 1);
  assert.ok(res.omml.includes('m:oMath'));
});

test('PowerPoint insertEquationAsNewSlide inserts an own equation slide', async () => {
  const host = createPowerPointHost({});
  const res = await host.PowerPoint.run(ctx => insertEquationAsNewSlide(ctx, {
    ast: parseLatex('x^2 + 1 = 0').doc, title: 'Formularly equation', fetchImpl: ownResponse([0x50, 0x4b], ID, 1),
  }));
  assert.equal(res.mode, 'own-equation');
  assert.equal(res.id, ID);
  assert.equal(ownResponse.last.url, '/api/export/pptx');
  assert.equal(ownResponse.last.body.title, 'Formularly equation');
  assert.equal(host.calls.insertedSlides.length, 1);
  assert.equal(host.calls.insertedSlides[0].base64, 'UEs=');
  assert.equal(host.calls.insertedSlides[0].options.formatting, 'UseDestinationTheme');
});

test('picture carrier follows the Office host: EMF on Windows desktop, PNG on Mac and web', async () => {
  assert.equal(pictureFormatForHost('PC'), 'emf');
  assert.equal(pictureFormatForHost('Mac'), 'png');
  assert.equal(pictureFormatForHost('OfficeOnline'), 'png');
  assert.equal(pictureFormatForHost(null), 'png');

  const host = createWordHost({});
  const ast = parseLatex('x^2 = 4').doc;
  await host.Word.run(ctx => insertEquation(ctx, {
    ast, display: true, platform: 'Mac', fetchImpl: ownResponse(),
  }));
  assert.equal(ownResponse.last.body.picture, 'png');

  await host.Word.run(ctx => insertEquation(ctx, {
    ast, display: true, platform: 'PC', fetchImpl: ownResponse(),
  }));
  assert.equal(ownResponse.last.body.picture, 'emf');

  const ppt = createPowerPointHost({});
  await ppt.PowerPoint.run(ctx => insertEquationAsNewSlide(ctx, {
    ast, platform: 'OfficeOnline', fetchImpl: ownResponse([0x50, 0x4b], ID, 1),
  }));
  assert.equal(ownResponse.last.url, '/api/export/pptx');
  assert.equal(ownResponse.last.body.picture, 'png');

  await crossCheckPictureOverride(host, ast);
});

async function crossCheckPictureOverride(host, ast) {
  await host.Word.run(ctx => insertEquation(ctx, {
    ast, display: true, picture: 'png', platform: 'PC', fetchImpl: ownResponse(),
  }));
  assert.equal(ownResponse.last.body.picture, 'png');
  await assert.rejects(
    () => host.Word.run(ctx => insertEquation(ctx, {
      ast, display: true, picture: 'gif', fetchImpl: ownResponse(),
    })),
    /Unsupported picture format/
  );
}

function withOffice(office, fn) {
  const previous = globalThis.Office;
  globalThis.Office = office;
  return Promise.resolve().then(fn).finally(() => {
    if (previous === undefined) delete globalThis.Office;
    else globalThis.Office = previous;
  });
}

const WEB_OFFICE = {
  context: {
    platform: 'OfficeOnline',
    requirements: {
      isSetSupported: (name, version) => {
        if (name === 'PowerPointApi') return Number.parseFloat(version) <= 1.7;
        if (name === 'WordApi') return Number.parseFloat(version) <= 1.9;
        return false;
      },
    },
  },
};

function pngWithPayload(payload) {
  const icon = readFileSync(new URL('../../office/word-addin/assets/icon-16.png', import.meta.url));
  return addPngTextChunks(icon, { itxt: { 'formularly.equation': JSON.stringify(payload) } });
}

test('Word for the web inserts the PNG picture carrier with alt text and customXml metadata', async () => {
  await withOffice(WEB_OFFICE, async () => {
    const host = createWordHost({});
    const ast = parseLatex('x^2 = 4').doc;
    const requests = [];
    const fetchImpl = async (url, init) => {
      requests.push({ url, body: JSON.parse(init.body) });
      return binaryResponse(pngWithPayload({ id: ID, rev: 1, latex: 'x^{2}=4', ast }), {
        headers: { 'X-Equation-Id': ID, 'X-Equation-Rev': '1' },
      });
    };
    const res = await host.Word.run(ctx => insertEquation(ctx, {
      ast, display: true, platform: 'OfficeOnline', fetchImpl,
    }));
    assert.equal(res.mode, 'own-equation');
    assert.equal(res.carrier, 'png-picture');
    assert.equal(res.id, ID);
    assert.equal(res.rev, 1);
    assert.equal(requests[0].url, '/api/export/png');
    assert.equal(requests[0].body.picture, 'png');
    assert.equal(requests[0].body.inline, false);
    assert.equal(host.calls.insertedFiles.length, 0, 'no docx with OLE inserted on Word for the web');
    assert.equal(host.calls.insertedOoxml.length, 0, 'no OMML written');
    assert.equal(host.calls.contentControls.length, 0, 'no content control');
    assert.equal(host.calls.insertedPictures.length, 1);
    const picture = host.calls.insertedPictures[0];
    assert.equal(picture.location, 'Replace');
    assert.equal(picture.altTextDescription, buildAltText(ID, 1));
    assert.equal(picture.altTextTitle, 'Formularly equation');
    assert.equal(picture.paragraph.alignment, 'Centered');
    assert.equal(host.calls.customXmlAdded.length, 1);
    const meta = parseMetaXml(host.calls.customXmlAdded[0]);
    assert.equal(meta.id, ID);
    assert.equal(meta.rev, 1);
    assert.equal(meta.latex, 'x^{2}=4');
    assert.equal(meta.ast.type, 'math');
    assert.equal(parsePngEquationPayload(pngWithPayload({ id: ID, rev: 1, latex: 'x^{2}=4', ast })).id, ID);
  });
});

test('Word for the web updates the same equation id, bumps the revision and replaces the picture', async () => {
  await withOffice(WEB_OFFICE, async () => {
    const firstAst = parseLatex('x^2 = 4').doc;
    const nextAst = parseLatex('x^2 = 9').doc;
    const metaXml = buildMetaXml({ id: ID, rev: 1, host: 'word', display: true, ast: firstAst, latex: 'x^{2}=4', origin: 'editor' });
    const host = createWordHost({
      customXml: [{ namespaceUri: namespaceForId(ID), xml: metaXml }],
    });
    const requests = [];
    const fetchImpl = async (url, init) => {
      const body = JSON.parse(init.body);
      requests.push({ url, body });
      return binaryResponse(pngWithPayload({ id: body.id || ID, rev: body.rev || 2, latex: 'x^{2}=9', ast: nextAst }), {
        headers: { 'X-Equation-Id': body.id || ID, 'X-Equation-Rev': String(body.rev || 2) },
      });
    };
    const res = await host.Word.run(ctx => saveEquation(ctx, {
      id: ID, ast: nextAst, display: false, fetchImpl,
    }));
    assert.equal(res.id, ID);
    assert.equal(res.rev, 2);
    assert.equal(requests[0].url, '/api/export/png');
    assert.equal(requests[0].body.id, ID);
    assert.equal(requests[0].body.rev, 2);
    assert.equal(requests[0].body.inline, true);
    assert.equal(host.calls.insertedFiles.length, 0);
    assert.equal(host.calls.insertedPictures.length, 1);
    assert.equal(host.calls.insertedPictures[0].altTextDescription, buildAltText(ID, 2));
    assert.equal(host.calls.contentControls.length, 0);
    const stored = host.customXml.find(part => part.namespaceUri === namespaceForId(ID));
    const updated = parseMetaXml(stored.xml);
    assert.equal(updated.id, ID);
    assert.equal(updated.rev, 2);
    assert.equal(updated.display, false);
  });
});

test('PNG picture export falls back to the payload chunk when the service sends no identity headers', async () => {
  const ast = parseLatex('a+b').doc;
  const payload = { id: ID, rev: 4, latex: 'a+b', ast };
  const built = await exportOwnPicture({
    ast, display: true, id: ID, rev: 4,
    fetchImpl: async () => binaryResponse(pngWithPayload(payload)),
  });
  assert.equal(built.id, ID);
  assert.equal(built.rev, 4);
  assert.equal(built.latex, 'a+b');
  assert.equal(built.ast.type, 'math');
});

test('Word reads an own equation from the native store through picture alt text', async () => {
  const ast = parseLatex('x^2 = 4').doc;
  const payload = { format: 'formularly-equation', version: 1, id: ID, rev: 3, kind: 'display', latex: 'x^{2}=4', ast };
  const storeXml = buildStoreXml([payload]);
  for (const altAttr of [
    `<wp:docPr id="2" name="Picture 2" descr="Formularly equation ${ID} rev 3"/>`,
    `<v:shape id="_x0000_i1025"><v:imagedata r:id="rId9" o:title="Formularly equation ${ID} rev 3"/></v:shape>`,
  ]) {
    const host = createWordHost({
      selectionOoxml: `<w:document><w:body><w:p><w:r><w:drawing>${altAttr}</w:drawing></w:r></w:p></w:body></w:document>`,
      customXml: [{ namespaceUri: NATIVE_STORE_NS, xml: storeXml }],
    });
    const res = await host.Word.run(ctx => readEquationAtSelection(ctx));
    assert.equal(res.found, true, altAttr);
    assert.equal(res.mode, 'own-equation');
    assert.equal(res.id, ID);
    assert.equal(res.rev, 3);
    assert.equal(res.latex, 'x^{2}=4');
    assert.equal(res.storedAst.type, 'math');
  }
});

test('PowerPoint inserts after the selected slide and stores metadata with the presentation', async () => {
  await withOffice(WEB_OFFICE, async () => {
    const host = createPowerPointHost({ selectedSlideId: '256#42' });
    const ast = parseLatex('x^2 + 1 = 0').doc;
    const res = await host.PowerPoint.run(ctx => insertEquationAsNewSlide(ctx, {
      ast, title: 'Formularly equation', platform: 'OfficeOnline',
      fetchImpl: ownResponse([0x50, 0x4b], ID, 1),
    }));
    assert.equal(res.mode, 'own-equation');
    assert.equal(res.targetSlideId, '256#42');
    assert.equal(res.metadataStored, true);
    assert.equal(host.calls.insertedSlides.length, 1);
    assert.equal(host.calls.insertedSlides[0].options.targetSlideId, '256#42');
    assert.equal(host.presentationXml.length, 1);
    assert.equal(host.presentationXml[0].namespaceUri, namespaceForId(ID));
    const meta = parseMetaXml(host.presentationXml[0].xml);
    assert.equal(meta.id, ID);
    assert.equal(meta.rev, 1);
    assert.equal(meta.latex, 'x^{2}+1=0');
    assert.equal(meta.ast.type, 'math');
  });
});

test('PowerPoint reads AST metadata from the presentation when the shape only carries tags', async () => {
  await withOffice(WEB_OFFICE, async () => {
    const ast = parseLatex('x = 2').doc;
    const metaXml = buildMetaXml({ id: ID, rev: 5, host: 'powerpoint', display: true, ast, latex: 'x=2', origin: 'editor' });
    const host = createPowerPointHost({
      shapes: [{
        id: 'shape-1',
        name: `Formularly Equation ${ID}`,
        text: '',
        tags: { FEQ_ID: ID, FEQ_REV: '5', FEQ_KIND: 'display' },
      }],
      presentationXml: [{ namespaceUri: namespaceForId(ID), xml: metaXml }],
    });
    const res = await host.PowerPoint.run(async ctx => readEquationMetaFromShape(ctx, ctx.presentation.getSelectedShapes().items[0]));
    assert.equal(res.found, true);
    assert.equal(res.id, ID);
    assert.equal(res.rev, 5);
    assert.equal(res.metaSource, 'presentation-customXmlPart');
    assert.equal(res.metadata.latex, 'x=2');
    assert.equal(res.metadata.ast.type, 'math');
  });
});

test('PowerPoint metadata saves to shape tags, shape customXml and presentation customXml', async () => {
  await withOffice(WEB_OFFICE, async () => {
    const host = createPowerPointHost({ shapes: [{ id: 'shape-1', name: 'Equation', text: '' }] });
    const ast = parseLatex('y = x^2').doc;
    const meta = { id: ID, rev: 2, host: 'powerpoint', display: true, ast, latex: 'y=x^{2}', origin: 'editor' };
    const res = await host.PowerPoint.run(async ctx => {
      const shape = ctx.presentation.getSelectedShapes().items[0];
      const saved = await saveEquationMetaOnShape(ctx, shape, meta);
      const read = await readEquationMetaFromShape(ctx, shape);
      return { saved, read };
    });
    assert.equal(res.saved.stored, 'tags+customXmlPart');
    assert.equal(res.saved.presentationStored, true);
    assert.equal(res.read.found, true);
    assert.equal(res.read.rev, 2);
    assert.equal(res.read.metaSource, 'shape-customXmlPart');
    assert.equal(res.read.metadata.latex, 'y=x^{2}');
    assert.equal(host.presentationXml.length, 1);
    const stored = parseMetaXml(host.presentationXml[0].xml);
    assert.equal(stored.id, ID);
    assert.equal(stored.rev, 2);
  });
});

test('Word for the web picture carrier works without Office identity headers and keeps chemistry arrows', async () => {
  await withOffice(WEB_OFFICE, async () => {
    const latex = '\\ce{2H2 + O2 ->[ignition] 2H2O}';
    const ast = parseLatex(latex).doc;
    const payload = { id: ID, rev: 1, latex, ast };
    const host = createWordHost({});
    const res = await host.Word.run(ctx => insertEquation(ctx, {
      ast, latex, display: true, platform: 'OfficeOnline',
      fetchImpl: async () => binaryResponse(pngWithPayload(payload)),
    }));
    assert.equal(res.id, ID);
    assert.equal(res.carrier, 'png-picture');
    const meta = parseMetaXml(host.calls.customXmlAdded[0]);
    const chem = meta.ast.children.find(node => node.type === 'template' && node.template === 'chem-equation');
    assert.ok(chem, 'chemistry template preserved in customXml metadata');
    const arrow = chem.slots.flat().find(node => node.type === 'template' && node.template === 'arrow');
    assert.equal(arrow.props.kind, 'rightarrow');
    assert.equal(toLatex(meta.ast), toLatex(ast));
    assert.match(meta.latex, /\\ce\{2H2 \+ O2 ->\[ignition\] 2H2O\}/);
  });
});

test('Word reads a selected PNG equation picture when alt text is missing by decoding its payload chunk', async () => {
  const ast = parseLatex('x^2 = 4').doc;
  const payload = { format: 'formularly-equation', version: 1, id: ID, rev: 6, kind: 'display', latex: 'x^{2}=4', ast };
  const host = createWordHost({
    selectionOoxml: '<w:document><w:body><w:p><w:r><w:drawing><wp:docPr id="2" name="Picture 2" descr=""/></w:drawing></w:r></w:p></w:body></w:document>',
    inlinePictures: [{ altTextDescription: '', altTextTitle: '', base64: Buffer.from(pngWithPayload(payload)).toString('base64') }],
  });
  const res = await host.Word.run(ctx => readEquationAtSelection(ctx));
  assert.equal(res.found, true);
  assert.equal(res.id, ID);
  assert.equal(res.rev, 6);
  assert.equal(res.latex, 'x^{2}=4');
  assert.equal(res.storedAst.type, 'math');
  assert.equal(res.metadata.source, 'png-payload');
});
