import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

import { setFontMetrics } from '../../app/js/core/metrics.js';
import { parseLatex, toLatex } from '../../app/js/core/latex.js';
import { toMathML } from '../../app/js/core/mathml.js';
import { toOmml } from '../../app/js/core/omml.js';
import * as C from '../../app/js/core/chemistry.js';
import { layoutMath } from '../../app/js/core/layout.js';
import { renderMathSvg, renderLayoutSvg } from '../../app/js/core/render.js';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..');
const readJson = rel => JSON.parse(fs.readFileSync(path.join(ROOT, rel), 'utf8'));

setFontMetrics(readJson('app/data/font-metrics.json'));
const fixture = readJson('tests/fixtures/chemistry-notation-cases.json');
const astFixture = readJson('tests/fixtures/chemistry-ast.json');

function chemNodes(doc) {
  const node = doc?.type === 'math' ? doc.children?.[0] : doc;
  if (node?.type === 'template' && (node.template === 'chem-formula' || node.template === 'chem-equation')) {
    return node.slots?.[0] || [];
  }
  return doc?.children || [];
}

function walkNodes(nodes, fn) {
  for (const n of nodes || []) {
    if (!n) continue;
    fn(n);
    if (Array.isArray(n.slots)) n.slots.forEach(s => walkNodes(s, fn));
    if (Array.isArray(n.children)) walkNodes(n.children, fn);
    if (Array.isArray(n.rows)) {
      for (const r of n.rows) {
        const cells = Array.isArray(r) ? r : (r.cells || []);
        cells.forEach(c => walkNodes(c, fn));
      }
    }
  }
}

function layoutTexts(doc) {
  return layoutMath(doc).ops.filter(o => o.t === 'text');
}

function svgTextEls(svg) {
  return [...svg.matchAll(/<text([^>]*)>([^<]*)<\/text>/g)].map(m => ({
    attrs: m[1],
    text: m[2].replace(/&amp;/g, '&').replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/&quot;/g, '"').replace(/&#39;/g, "'"),
    y: parseFloat((m[1].match(/\by="([-0-9.]+)"/) || [])[1] ?? 'NaN'),
    fontSize: parseFloat((m[1].match(/\bfont-size="([-0-9.]+)"/) || [])[1] ?? 'NaN'),
  }));
}

function stripXml(xml) {
  return String(xml).replace(/<[^>]*>/g, '');
}

function withoutSource(value) {
  if (Array.isArray(value)) return value.map(withoutSource);
  if (!value || typeof value !== 'object') return value;
  const out = {};
  for (const [k, v] of Object.entries(value)) {
    if (k === 'source') continue;
    out[k] = withoutSource(v);
  }
  return out;
}

function assertCleanChemistryTree(nodes, context) {
  const seenChars = [];
  const checkSequence = (seq, where) => {
    const list = seq || [];
    for (let i = 0; i < list.length; i++) {
      const n = list[i];
      if (!n) continue;
      if (n.type === 'char') {
        assert.ok(!'^_{}'.includes(n.value), `${context}: literal "${n.value}" in chemistry AST at ${where}[${i}]`);
        seenChars.push(n.value);
      }
      if (n.type === 'text') {
        assert.ok(!/[\^_{}]/.test(n.text || ''), `${context}: literal markup in text node "${n.text}"`);
      }
      if (n.type === 'template' && n.template === 'scripts') {
        const base = n.slots?.[0] || [];
        assert.ok(base.length > 0, `${context}: script node without a base at ${where}[${i}]`);
        // A two-letter element must be the whole script base, never just its second letter.
        if (base.length === 1 && base[0].type === 'char' && /^[a-z]$/.test(base[0].value || '')) {
          const prev = list[i - 1];
          if (prev && prev.type === 'char' && /^[A-Z]$/.test(prev.value || '') && C.isElement(prev.value + base[0].value)) {
            assert.fail(`${context}: script attached to "${base[0].value}" instead of element "${prev.value + base[0].value}"`);
          }
        }
      }
      if (Array.isArray(n.slots)) n.slots.forEach((s, si) => checkSequence(s, `${where}[${i}].slots[${si}]`));
      if (Array.isArray(n.children)) checkSequence(n.children, `${where}[${i}].children`);
      if (Array.isArray(n.rows)) {
        n.rows.forEach((r, ri) => {
          const cells = Array.isArray(r) ? r : (r.cells || []);
          cells.forEach((c, ci) => checkSequence(c, `${where}[${i}].rows[${ri}][${ci}]`));
        });
      }
    }
  };
  checkSequence(nodes, 'root');
  return seenChars;
}

test('canonical formula notation matches layout, LaTeX, MathML, OMML and SVG', () => {
  for (const item of fixture.formulas) {
    const { input, elements, charge, latex } = item;
    const parsed = C.parseChemFormulaClean(input);
    assert.deepEqual(parsed.elements, elements, `elements for ${input}`);
    assert.equal(parsed.charge, charge, `charge for ${input}`);
    assert.deepEqual(parsed.warnings, [], `warnings for ${input}`);
    assert.equal(C.chemNodesToLatex(parsed.nodes), latex, `formula serialiser for ${input}`);

    const src = `\\ce{${input}}`;
    const { doc, warnings } = parseLatex(src);
    assert.deepEqual(warnings, [], `LaTeX parser warnings for ${input}`);
    assert.equal(toLatex(doc), `\\ce{${latex}}`, `canonical LaTeX for ${input}`);
    const again = parseLatex(toLatex(doc));
    assert.equal(toLatex(again.doc), toLatex(doc), `LaTeX round-trip for ${input}`);

    const nodes = chemNodes(doc);
    assertCleanChemistryTree(nodes, input);

    // Layout and SVG never draw caret/underscore/brace glyphs for valid notation.
    const ops = layoutTexts(doc);
    assert.ok(ops.length > 0, `layout text ops for ${input}`);
    assert.ok(!ops.some(o => /[\^_{}]/.test(o.text)), `layout ops for ${input}: ${ops.map(o => o.text).join('')}`);
    const svg = renderMathSvg(doc, { fontSize: 26 }).svg;
    assert.ok(svg.startsWith('<svg') && svg.includes('</svg>'), `SVG for ${input}`);
    const svgText = svgTextEls(svg);
    assert.ok(svgText.length > 0, `SVG text for ${input}`);
    assert.ok(!svgText.some(t => /[\^_{}]/.test(t.text)), `SVG text for ${input}`);
    assert.ok(svg.includes(`data-latex="\\ce{${latex}}"`), `SVG data-latex for ${input}`);

    // MathML and OMML carry real scripts, not literal markup.
    const mml = toMathML(doc, { semantics: false });
    assert.ok(mml.startsWith('<math') && mml.includes('</math>'), `MathML for ${input}`);
    assert.ok(!/[\^_{}]/.test(stripXml(mml)), `MathML text for ${input}: ${stripXml(mml)}`);
    const omml = toOmml(doc);
    assert.ok(omml.includes('<m:oMath'), `OMML for ${input}`);
    assert.ok(!/[\^_{}]/.test(stripXml(omml)), `OMML text for ${input}: ${stripXml(omml)}`);
  }
});

test('charge magnitude and script placement in AST and layout', () => {
  // Fe2+, Fe^2+ and Fe^{2+} all mean Fe²⁺: the script wraps the whole symbol.
  const feVariants = ['Fe2+', 'Fe^2+', 'Fe^{2+}', 'Fe++'];
  const canonical = feVariants.map(v => JSON.stringify(withoutSource(parseLatex(`\\ce{${v}}`).doc.children)));
  for (const c of canonical) assert.equal(c, canonical[0], 'Fe charge variants must share one AST');
  for (const v of feVariants) {
    const nodes = chemNodes(parseLatex(`\\ce{${v}}`).doc);
    assert.equal(nodes.length, 1, v);
    const script = nodes[0];
    assert.equal(script.template, 'scripts', v);
    assert.deepEqual(script.slots[0].map(n => n.value), ['F', 'e'], `${v} base`);
    assert.equal((script.slots[1] || []).length, 0, `${v} has no subscript`);
    assert.deepEqual(script.slots[2].map(n => n.value), ['2', '+'], `${v} superscript`);
  }

  // A leading coefficient must not turn the charge magnitude into a subscript.
  const fe5 = parseLatex('\\ce{5Fe2+}').doc;
  const fe5Nodes = chemNodes(fe5);
  assert.equal(fe5Nodes.length, 2);
  assert.equal(fe5Nodes[0].value, '5');
  assert.equal(fe5Nodes[1].template, 'scripts');
  assert.deepEqual(fe5Nodes[1].slots[0].map(n => n.value), ['F', 'e']);
  assert.deepEqual(fe5Nodes[1].slots[2].map(n => n.value), ['2', '+']);
  const fe5Ops = layoutTexts(fe5);
  const fe5Two = fe5Ops.filter(o => o.text === '2');
  assert.equal(fe5Two.length, 1);
  assert.ok(fe5Two[0].y < -0.2, `5Fe2+ must draw 2+ as superscript (y=${fe5Two[0].y})`);
  assert.ok(fe5Two[0].size < 0.85, '5Fe2+ superscript is reduced in size');
  assert.ok(!fe5Ops.some(o => o.text === '2' && o.y > 0.1), '5Fe2+ must never draw 2 as a subscript');
  assert.equal(fe5Ops.find(o => o.text === '5').y, 0);

  // MnO4^-: 4 is a subscript, − is a superscript, and no caret is drawn.
  const mno4 = parseLatex('\\ce{MnO4^-}').doc;
  const mno4Nodes = chemNodes(mno4);
  assert.equal(mno4Nodes.length, 3);
  const mno4Script = mno4Nodes[2];
  assert.equal(mno4Script.template, 'scripts');
  assert.deepEqual(mno4Script.slots[0].map(n => n.value), ['O']);
  assert.deepEqual(mno4Script.slots[1].map(n => n.value), ['4']);
  assert.deepEqual(mno4Script.slots[2].map(n => n.value), ['−']);
  const mno4Ops = layoutTexts(mno4);
  const o4 = mno4Ops.find(o => o.text === '4');
  const oMinus = mno4Ops.find(o => o.text === '−');
  assert.ok(o4.y > 0.15, `MnO4^- subscript 4 lowered (y=${o4.y})`);
  assert.ok(oMinus.y < -0.2, `MnO4^- charge raised (y=${oMinus.y})`);
  assert.ok(!mno4Ops.some(o => o.text === '^'), 'MnO4^- must not draw a literal caret');
  const mno4Svg = renderMathSvg(mno4).svg;
  const mno4SvgText = svgTextEls(mno4Svg);
  const svg4 = mno4SvgText.find(t => t.text === '4');
  const svgMinus = mno4SvgText.find(t => t.text === '−');
  const svgO = mno4SvgText.find(t => t.text === 'O');
  assert.ok(svg4.y > svgO.y + 2, 'SVG subscript sits below the baseline');
  assert.ok(svgMinus.y < svgO.y - 5, 'SVG charge sits above the baseline');
  assert.ok(!mno4SvgText.some(t => t.text === '^'), 'SVG never contains a literal caret');

  // SO4^{2-}: magnitude and sign both superscripted, 4 subscripted.
  const so4 = parseLatex('\\ce{SO4^{2-}}').doc;
  const so4Script = chemNodes(so4)[1];
  assert.deepEqual(so4Script.slots[0].map(n => n.value), ['O']);
  assert.deepEqual(so4Script.slots[1].map(n => n.value), ['4']);
  assert.deepEqual(so4Script.slots[2].map(n => n.value), ['2', '−']);

  // NH4+ / NH4^+ / NH4^{ + }: subscript 4 and superscript + on H.
  for (const v of ['NH4+', 'NH4^+', 'NH4^{ + }']) {
    const nodes = chemNodes(parseLatex(`\\ce{${v}}`).doc);
    assert.equal(nodes.length, 2, v);
    assert.equal(nodes[0].value, 'N', v);
    const h = nodes[1];
    assert.equal(h.template, 'scripts', v);
    assert.deepEqual(h.slots[0].map(n => n.value), ['H'], v);
    assert.deepEqual(h.slots[1].map(n => n.value), ['4'], v);
    assert.deepEqual(h.slots[2].map(n => n.value), ['+'], v);
  }
  const nh4Ops = layoutTexts(parseLatex('\\ce{NH4+}').doc);
  assert.ok(nh4Ops.find(o => o.text === '4').y > 0.15);
  assert.ok(nh4Ops.find(o => o.text === '+').y < -0.2);

  // [Fe(CN)6]3- and [Fe(CN)6]^{3-}: 3 is the charge magnitude (not a multiplier).
  for (const v of ['[Fe(CN)6]3-', '[Fe(CN)6]^{3-}', '[Fe(CN)_{6}]^{3-}']) {
    const parsed = C.parseChemFormulaClean(v);
    assert.deepEqual(parsed.elements, { Fe: 1, C: 6, N: 6 }, v);
    assert.equal(parsed.charge, -3, v);
    const nodes = chemNodes(parseLatex(`\\ce{${v}}`).doc);
    assert.equal(nodes.length, 1, v);
    const outer = nodes[0];
    assert.equal(outer.template, 'scripts', v);
    assert.deepEqual(outer.slots[2].map(n => n.value), ['3', '−'], v);
    assert.equal((outer.slots[1] || []).length, 0, v);
    assert.equal(outer.slots[0][0].value, '[', v);
    assert.equal(outer.slots[0][outer.slots[0].length - 1].value, ']', v);
  }
  const cnOps = layoutTexts(parseLatex('\\ce{[Fe(CN)6]^{3-}}').doc);
  assert.ok(cnOps.find(o => o.text === '6').y > 0.15, 'CN subscript 6 lowered');
  assert.ok(cnOps.filter(o => o.text === '3').every(o => o.y < -0.2), 'charge magnitude raised');
  assert.ok(cnOps.filter(o => o.text === '−').every(o => o.y < -0.2), 'charge sign raised');

  // O2- is the oxide ion; O2^- is superoxide. The caret form is unambiguous.
  assert.deepEqual(C.parseChemFormulaClean('O2-').elements, { O: 1 });
  assert.equal(C.parseChemFormulaClean('O2-').charge, -2);
  assert.deepEqual(C.parseChemFormulaClean('O2^-').elements, { O: 2 });
  assert.equal(C.parseChemFormulaClean('O2^-').charge, -1);
});

test('OMML and MathML structure for charges', () => {
  const feDoc = parseLatex('\\ce{Fe^{2+}}').doc;
  const feOmml = toOmml(feDoc);
  assert.ok(feOmml.includes('<m:sSup>'), 'Fe²⁺ is an OMML superscript');
  const feSup = (feOmml.match(/<m:sSup>[\s\S]*?<\/m:sSup>/) || [''])[0];
  assert.ok(feSup.includes('<m:e>') && feSup.includes('<m:sup>'));
  assert.equal(stripXml(feSup.match(/<m:e>([\s\S]*?)<\/m:e>/)[1]), 'Fe');
  assert.equal(stripXml(feSup.match(/<m:sup>([\s\S]*?)<\/m:sup>/)[1]), '2+');
  assert.ok(!feOmml.includes('<m:sSub>') && !feOmml.includes('<m:sSubSup>'), 'Fe²⁺ is not a subscript');

  const mno4Doc = parseLatex('\\ce{MnO4^-}').doc;
  const mno4Omml = toOmml(mno4Doc);
  assert.ok(mno4Omml.includes('<m:sSubSup>'), 'MnO4⁻ uses a combined subscript/superscript');
  const mno4Block = mno4Omml.match(/<m:sSubSup>[\s\S]*?<\/m:sSubSup>/)[0];
  assert.equal(stripXml(mno4Block.match(/<m:e>([\s\S]*?)<\/m:e>/)[1]), 'O');
  assert.equal(stripXml(mno4Block.match(/<m:sub>([\s\S]*?)<\/m:sub>/)[1]), '4');
  assert.equal(stripXml(mno4Block.match(/<m:sup>([\s\S]*?)<\/m:sup>/)[1]), '−');
  assert.ok(!/>\^</.test(mno4Omml), 'no literal caret in OMML');

  const nh4Omml = toOmml(parseLatex('\\ce{NH4+}').doc);
  const nh4Block = nh4Omml.match(/<m:sSubSup>[\s\S]*?<\/m:sSubSup>/)[0];
  assert.equal(stripXml(nh4Block.match(/<m:sub>([\s\S]*?)<\/m:sub>/)[1]), '4');
  assert.equal(stripXml(nh4Block.match(/<m:sup>([\s\S]*?)<\/m:sup>/)[1]), '+');

  const feMml = toMathML(feDoc, { semantics: false });
  assert.ok(feMml.includes('<msup>') && !feMml.includes('<msub>'));
  assert.ok(feMml.includes('>F</mi>') && feMml.includes('>e</mi>'));
  assert.equal(stripXml(feMml), 'Fe2+');
  const mno4Mml = toMathML(mno4Doc, { semantics: false });
  assert.ok(mno4Mml.includes('<msubsup>'));
  assert.equal(stripXml(mno4Mml), 'MnO4−');
});

test('LaTeX serialisation is canonical across equivalent notation', () => {
  const groups = [
    [['Fe2+', 'Fe^2+', 'Fe^{2+}', 'Fe++'], 'Fe^{2+}'],
    [['NH4+', 'NH4^+', 'NH4^{ + }', 'NH_{4}^{+}'], 'NH_{4}^{+}'],
    [['MnO4-', 'MnO4^-', 'MnO4^{-}', 'MnO_{4}^{-}'], 'MnO_{4}^{-}'],
    [['SO4^2-', 'SO4^{2-}', 'SO_{4}^{2-}'], 'SO_{4}^{2-}'],
    [['[Fe(CN)6]3-', '[Fe(CN)6]^{3-}', '[Fe(CN)_{6}]^{3-}'], '[Fe(CN)_{6}]^{3-}'],
    [['5Fe2+', '5Fe^{2+}'], '5Fe^{2+}'],
    [['O2^-', 'O_{2}^{-}'], 'O_{2}^{-}'],
    [['CuSO4·5H2O', 'CuSO_{4}·5H_{2}O'], 'CuSO_{4}·5H_{2}O'],
    [['^{238}_{92}U', '^{238}_{92}U'], '^{238}_{92}U'],
  ];
  for (const [variants, expected] of groups) {
    for (const input of variants) {
      const tex = toLatex(parseLatex(`\\ce{${input}}`).doc);
      assert.equal(tex, `\\ce{${expected}}`, input);
      assert.equal(toLatex(parseLatex(tex).doc), tex, `stable ${input}`);
    }
  }
  // Explicit canonical AST equality for Fe charge forms.
  const feForms = ['Fe2+', 'Fe^2+', 'Fe^{2+}', 'Fe++'].map(v => JSON.stringify(withoutSource(parseLatex(`\\ce{${v}}`).doc.children)));
  assert.ok(feForms.every(f => f === feForms[0]));
});

test('reaction notation, balancing and canonical output', () => {
  for (const item of fixture.reactions) {
    const { input, display, coefficients, equation, latex, canonical_latex: canonicalLatex, verified } = item;
    const { doc, warnings } = parseLatex(`\\ce{${input}}`);
    assert.deepEqual(warnings, [], `warnings for ${input}`);
    assert.equal(toLatex(doc), `\\ce{${display}}`, `display for ${input}`);
    assertCleanChemistryTree(chemNodes(doc), input);
    const balanced = C.balanceChemicalEquation(input);
    assert.equal(balanced.verified, true, `verified ${input}`);
    assert.deepEqual(balanced.coefficients, coefficients, `coefficients ${input}`);
    assert.equal(balanced.equation, equation, `equation ${input}`);
    assert.equal(balanced.latex, latex, `balanced latex ${input}`);
    assert.equal(balanced.canonical_latex, canonicalLatex, `canonical balanced latex ${input}`);

    const balancedDoc = parseLatex(balanced.latex).doc;
    assert.equal(toLatex(balancedDoc), canonicalLatex, `balanced latex canonicalises ${input}`);
    const canonicalDoc = parseLatex(balanced.canonical_latex).doc;
    assert.equal(toLatex(canonicalDoc), canonicalLatex, `canonical latex round-trip ${input}`);
    assertCleanChemistryTree(chemNodes(canonicalDoc), `${input} (balanced)`);
    const ops = layoutTexts(canonicalDoc);
    assert.ok(!ops.some(o => /[\^_{}]/.test(o.text)), `balanced layout ${input}`);
  }

  // Balanced redox equation keeps 5Fe2+ as five Fe²⁺ ions, not Fe₂⁺.
  const redox = C.balanceChemicalEquation('MnO4- + Fe2+ + H+ -> Mn2+ + Fe3+ + H2O');
  assert.equal(redox.equation, 'MnO4- + 5Fe2+ + 8H+ -> Mn2+ + 5Fe3+ + 4H2O');
  assert.equal(redox.latex, '\\ce{MnO4- + 5Fe2+ + 8H+ -> Mn2+ + 5Fe3+ + 4H2O}');
  assert.equal(redox.canonical_latex, '\\ce{MnO_{4}^{-} + 5Fe^{2+} + 8H^{+} -> Mn^{2+} + 5Fe^{3+} + 4H_{2}O}');
  const redoxNodes = chemNodes(parseLatex(redox.canonical_latex).doc);
  const feScripts = [];
  walkNodes(redoxNodes, n => {
    if (n.type === 'template' && n.template === 'scripts' && n.slots?.[0]?.map(x => x.value).join('') === 'Fe') feScripts.push(n);
  });
  assert.equal(feScripts.length, 2, 'two iron ions in the balanced redox equation');
  const feCharges = feScripts.map(s => {
    assert.equal((s.slots[1] || []).length, 0, 'iron charge is not a subscript');
    return s.slots[2].map(n => n.value === '−' ? '-' : n.value).join('');
  });
  assert.deepEqual(feCharges, ['2+', '3+'], '5Fe2+ keeps Fe2+ as Fe²⁺ and 5Fe3+ as Fe³⁺');
  const redoxOps = layoutTexts(parseLatex(redox.canonical_latex).doc);
  const oxideScripts = redoxOps.filter(o => o.text === '2' && o.y > 0.1);
  // Only the O2 / H2O atom subscripts sit low; Fe charge 2 must be raised.
  assert.ok(redoxOps.some(o => o.text === '2' && o.y < -0.2), 'Fe²⁺ charge raised in balanced equation');

  // Arrow conditions keep their text and spacing.
  const condDoc = parseLatex('\\ce{N2 + 3H2 <=>[Fe][400 K] 2NH3}').doc;
  assert.equal(toLatex(condDoc), '\\ce{N_{2} + 3H_{2} <=>[Fe][400 K] 2NH_{3}}');
  const condTexts = layoutTexts(condDoc).map(o => o.text).join('');
  assert.ok(condTexts.includes('400') && condTexts.includes('K'));

  for (const bad of fixture.invalid) {
    assert.throws(() => C.balanceChemicalEquation(bad.input), /No reaction arrow|no non-trivial|positive coefficients/);
  }
});

test('display-only reactions round-trip cleanly', () => {
  for (const item of fixture.displays) {
    const { doc, warnings } = parseLatex(`\\ce{${item.input}}`);
    assert.deepEqual(warnings, [], item.input);
    assert.equal(toLatex(doc), `\\ce{${item.display}}`, item.input);
    assertCleanChemistryTree(chemNodes(doc), item.input);
    const ops = layoutTexts(doc);
    assert.ok(!ops.some(o => /[\^_{}]/.test(o.text)), `layout text ${item.input}`);
    const svgText = svgTextEls(renderMathSvg(doc).svg);
    assert.ok(!svgText.some(t => /[\^_{}]/.test(t.text)), `SVG text ${item.input}`);
  }
  const nuclear = parseLatex('\\ce{^{238}_{92}U -> ^{234}_{90}Th + ^{4}_{2}He}');
  assert.equal(toLatex(nuclear.doc), '\\ce{^{238}_{92}U -> ^{234}_{90}Th + ^{4}_{2}He}');
  const ops = layoutTexts(nuclear.doc);
  assert.ok(!ops.some(o => o.text === '^' || o.text === '_'), 'isotope notation draws no literal markers');
  const uOps = ops.filter(o => o.type !== 'space');
  assert.ok(uOps.some(o => o.text === 'U' && Math.abs(o.y) < 0.05));
});

test('chemistry helpers normalise notation and split species', () => {
  assert.equal(C.normalizeChemInput('\\ce{Fe^{2+}}'), 'Fe^{2+}');
  assert.equal(C.normalizeChemInput('\\pu{Fe^{2+}}'), 'Fe^{2+}');
  assert.ok(C.normalizeChemInput('\\ce{2H2 + O2 ->[\\text{ignition}] 2H2O}').includes('[ignition]'));
  assert.deepEqual(C.splitChemSide('Fe2+ + Cl-'), ['Fe2+', 'Cl-']);
  assert.deepEqual(C.splitChemSide('H2+O2'), ['H2', 'O2']);
  assert.deepEqual(C.splitChemSide('Fe2+(aq) + Cl-(aq)'), ['Fe2+(aq)', 'Cl-(aq)']);
  assert.deepEqual(C.splitChemSide('NH4+ + OH-'), ['NH4+', 'OH-']);
  assert.deepEqual(C.splitChemSide('H2 ^ + O2'), ['H2 ^', 'O2']);
  const pu = C.parseChemFormulaClean('\\pu{Fe^{2+}}');
  assert.deepEqual(pu.elements, { Fe: 1 });
  assert.equal(pu.charge, 2);
  assert.equal(C.chemNodesToLatex(pu.nodes), 'Fe^{2+}');
});

test('chemical AST snapshots agree with the document bridge', () => {
  for (const [input, entry] of Object.entries(astFixture.cases)) {
    const { doc } = parseLatex(`\\ce{${input}}`);
    assert.equal(toLatex(doc), entry.latex, input);
    assert.deepEqual(doc.children[0], entry.ast, `AST snapshot for ${input}`);
    assertCleanChemistryTree(chemNodes(doc), input);
  }
});
