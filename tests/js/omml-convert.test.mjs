import test from 'node:test';
import assert from 'node:assert/strict';

import * as A from '../../app/js/core/ast.js';
import { parseLatex, toLatex } from '../../app/js/core/latex.js';
import { toOmml, fromOmml } from '../../app/js/core/omml.js';

const NS = 'xmlns:m="http://schemas.openxmlformats.org/officeDocument/2006/math" '
  + 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"';

const run = (text, upright = true) => `<m:r>${upright ? '<m:rPr><m:sty m:val="p"/></m:rPr>' : ''}<m:t xml:space="preserve">${text}</m:t></m:r>`;
const sub = (base, s) => `<m:sSub><m:e>${base}</m:e><m:sub>${s}</m:sub></m:sSub>`;
const sup = (base, s) => `<m:sSup><m:e>${base}</m:e><m:sup>${s}</m:sup></m:sSup>`;

test('OMML operator bodies keep the relation outside the integral and sum', () => {
  const integral = `<m:oMath ${NS}><m:nary><m:naryPr><m:chr m:val="∫"/><m:limLoc m:val="subSup"/></m:naryPr>`
    + `<m:sub>${run('−')}${run('∞')}</m:sub><m:sup>${run('∞')}</m:sup>`
    + `<m:e>${sup(run('e', false), `${run('−')}${sup(run('x', false), run('2'))}`)}`
    + `${run('d', false)}${run('x', false)}${run('=')}<m:rad><m:radPr><m:degHide m:val="1"/></m:radPr><m:deg/><m:e>${run('π', false)}</m:e></m:rad></m:e></m:nary></m:oMath>`;
  const ast = fromOmml(integral);
  const nary = ast.children[0];
  assert.equal(nary.type, 'template');
  assert.equal(nary.template, 'nary');
  // The "=" and the right-hand side are siblings of the operator, not its body.
  assert.equal(ast.children[1].value, '=');
  assert.equal(ast.children[2].template, 'root');
  assert.ok(!nary.slots[0].some(n => n.type === 'char' && n.value === '='));
  const latex = toLatex(ast);
  assert.ok(latex.startsWith('\\int_{-\\infty }^{\\infty }'), latex);
  assert.ok(!latex.includes('{e^{-x^{2}}'), latex);
  assert.ok(latex.includes('dx=\\sqrt{\\pi }'), latex);
  assert.equal(toLatex(parseLatex(latex).doc), latex);

  const sum = `<m:oMath ${NS}><m:nary><m:naryPr><m:chr m:val="∑"/><m:limLoc m:val="undOvr"/></m:naryPr>`
    + `<m:sub>${run('n', false)}${run('=')}${run('1')}</m:sub><m:sup>${run('∞')}</m:sup>`
    + `<m:e><m:f><m:num>${run('1')}</m:num><m:den>${sup(run('n', false), run('2'))}</m:den></m:f>`
    + `${run('=')}<m:f><m:num>${sup(run('π', false), run('2'))}</m:num><m:den>${run('6')}</m:den></m:f></m:e></m:nary></m:oMath>`;
  const sumAst = fromOmml(sum);
  assert.equal(sumAst.children[0].template, 'nary');
  assert.equal(sumAst.children[1].value, '=');
  assert.equal(sumAst.children[2].template, 'frac');
  assert.ok(!sumAst.children[0].slots[0].some(n => n.type === 'char' && n.value === '='));
  const sumLatex = toLatex(sumAst);
  assert.ok(sumLatex.includes('\\frac{1}{n^{2}}=\\frac{\\pi ^{2}}{6}'), sumLatex);
});

test('\\mathrm{det}(A) parses as one function atom and serialises cleanly', () => {
  for (const src of ['\\mathrm{det}(A)', '\\mathrm{det}{(}A)']) {
    const doc = parseLatex(src).doc;
    assert.equal(doc.children[0].type, 'text', src);
    assert.equal(doc.children[0].text, 'det', src);
    assert.equal(doc.children[0].role, 'function', src);
    assert.equal(doc.children[1].value, '(', src);
    const out = toLatex(doc);
    assert.equal(out, '\\det(A)', src);
    assert.equal(A.toPlainText(doc), 'det(A)', src);
    assert.equal(toLatex(parseLatex(out).doc), out, src);
  }
  const sized = parseLatex('\\mathrm{det}\\left(A\\right)').doc;
  assert.equal(sized.children[0].type, 'text');
  assert.equal(sized.children[0].text, 'det');
  assert.equal(sized.children[1].template, 'fence');
  assert.equal(toLatex(sized), '\\det\\left( A \\right)');
  // Other upright function names collapse the same way; upright words that
  // are not functions (element symbols, labels) stay letters.
  assert.equal(toLatex(parseLatex('\\mathrm{sin}^2 x').doc), '\\sin^{2}x');
  assert.equal(toLatex(parseLatex('\\mathrm{NaCl}').doc), '\\mathrm{NaCl}');
  assert.equal(toLatex(parseLatex('\\mathrm{H}_2\\mathrm{O}').doc), '\\mathrm{H}_{2}\\mathrm{O}');
  // Word stores det as m:func with fName "det" and the parenthesis as its body.
  const func = `<m:oMath ${NS}><m:func><m:fName>${run('det')}</m:fName><m:e>${run('(')}</m:e></m:func>${run('A', false)}${run(')')}</m:oMath>`;
  const ast = fromOmml(func);
  assert.equal(ast.children[0].type, 'text');
  assert.equal(ast.children[0].text, 'det');
  assert.equal(toLatex(ast), '\\det(A)');
});

test('chemistry in OMML is preserved as \\ce{...}', () => {
  const reaction = `<m:oMath ${NS}>${run('2')}${sub(run('H'), run('2'))}${run('+')}`
    + `${sub(run('O'), run('2'))}<m:limUpp><m:e>${run('→')}</m:e><m:lim>${run('ignition')}</m:lim></m:limUpp>`
    + `${run('2')}${sub(run('H'), run('2'))}${run('O')}</m:oMath>`;
  const ast = fromOmml(reaction);
  assert.equal(ast.children.length, 1);
  assert.equal(ast.children[0].type, 'template');
  assert.equal(ast.children[0].template, 'chem-equation');
  const latex = toLatex(ast);
  assert.equal(latex, '\\ce{2H_{2} + O_{2} ->[ignition] 2H_{2}O}');
  assert.equal(toLatex(parseLatex(latex).doc), latex);

  const formula = `<m:oMath ${NS}>${run('S')}<m:sSubSup><m:e>${run('O')}</m:e><m:sub>${run('4')}</m:sub><m:sup>${run('2−')}</m:sup></m:sSubSup></m:oMath>`;
  const f = fromOmml(formula);
  assert.equal(f.children[0].template, 'chem-formula');
  assert.equal(toLatex(f), '\\ce{SO_{4}^{2-}}');
});

test('ordinary mathematics is not misread as chemistry', () => {
  for (const src of ['x_1 + y_2 = 0', 'A=0', 'e^{i\\pi}=-1', '\\int_0^1 x\\,dx=\\frac{1}{2}', '\\frac{a}{b}']) {
    const doc = parseLatex(src).doc;
    const om = toOmml(doc, { display: false });
    const back = fromOmml(om);
    assert.ok(!back.children.some(n => n.type === 'template' && /^chem/.test(n.template || '')), src);
  }
  // An OMML sum with a relation stays mathematics after conversion.
  const sum = `<m:oMath ${NS}><m:nary><m:naryPr><m:chr m:val="∑"/></m:naryPr>`
    + `<m:sub>${run('k', false)}${run('=')}${run('1')}</m:sub><m:sup>${run('n', false)}</m:sup>`
    + `<m:e>${run('k', false)}${run('=')}${sup(run('k', false), run('2'))}</m:e></m:nary></m:oMath>`;
  const ast = fromOmml(sum);
  assert.equal(ast.children[0].template, 'nary');
  assert.equal(ast.children[1].value, '=');
  assert.equal(toLatex(ast), '\\sum\\nolimits_{k=1}^{n} k=k^{2}');
});

test('chemistry reactions and formulas round-trip through OMML unchanged', async () => {
  const fs = await import('node:fs');
  const path = await import('node:path');
  const { fileURLToPath } = await import('node:url');
  const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..');
  const fixture = JSON.parse(fs.readFileSync(path.join(root, 'tests/fixtures/chemistry-notation-cases.json'), 'utf8'));
  const norm = s => String(s).replace(/\s+/g, '');
  const check = (source, label) => {
    const doc = parseLatex(source).doc;
    const expected = norm(toLatex(doc));
    for (const display of [true, false]) {
      const xml = toOmml(doc, { display });
      const back = fromOmml(xml);
      assert.equal(norm(toLatex(back)), expected, `${label} (${display ? 'display' : 'inline'})`);
      if (display) assert.ok(xml.startsWith('<m:oMathPara'), label);
      else assert.ok(xml.startsWith('<m:oMath'), label);
    }
  };
  for (const item of fixture.reactions) check(`\\ce{${item.input}}`, item.input);
  for (const item of fixture.formulas) check(`\\ce{${item.input}}`, item.input);
});

test('reaction arrow kinds and conditions survive OMML', () => {
  const cases = [
    ['->', 'rightarrow'], ['<-', 'leftarrow'], ['<->', 'leftrightarrow'], ['<=>', 'equilibrium'],
    ['<=>>', 'equilibriumRight'], ['<<=>', 'equilibriumLeft'], ['<-->', 'rightleftarrows'],
    ['⇆', 'leftrightarrows'], ['⇋', 'leftrightharpoons'], ['=>', 'Rightarrow'], ['<=', 'Leftarrow'],
    ['<==>', 'Leftrightarrow'], ['-->', 'longrightarrow'], ['<--', 'longleftarrow'], ['⟷', 'longleftrightarrow'],
    ['⟹', 'Longrightarrow'], ['⟸', 'Longleftarrow'], ['⟺', 'Longleftrightarrow'],
  ];
  for (const [token, kind] of cases) {
    for (const source of [`\\ce{H2 ${token} O2}`, `\\ce{H2 ${token}[heat] O2}`, `\\ce{H2 ${token}[heat][cat] O2}`]) {
      const doc = parseLatex(source).doc;
      const xml = toOmml(doc, { display: true });
      const back = fromOmml(xml);
      const eq = back.children[0];
      assert.equal(eq.template, 'chem-equation', source);
      const arrow = eq.slots[0].find(n => n.type === 'template' && n.template === 'arrow');
      const canonXml = parseLatex(toLatex(doc)).doc.children[0].slots[0].find(n => n.template === 'arrow');
      assert.equal(arrow?.props?.kind, canonXml?.props?.kind, source);
      const norm = t => String(t).replace(/\s+/g, '');
      assert.equal(norm(toLatex(back)), norm(toLatex(doc)), source);
      assert.equal(norm(toLatex(parseLatex(toLatex(back)).doc)), norm(toLatex(back)), source);
      const state = /\[heat\]/.test(source);
      assert.equal((arrow?.slots?.[0] || []).length > 0, state, `${source} above`);
      assert.equal((arrow?.slots?.[1] || []).length > 0, /\[cat\]/.test(source), `${source} below`);
    }
  }
  // The two unequal-harpoon variants share the ⇌ glyph in Word but carry their
  // kind in a run style, so they are distinguishable when read back.
  const right = toOmml(parseLatex('\\ce{H2 <=>> O2}').doc, { display: false });
  const left = toOmml(parseLatex('\\ce{H2 <<=> O2}').doc, { display: false });
  assert.ok(right.includes('FormularlyChemArrowEquilibriumRight'));
  assert.ok(left.includes('FormularlyChemArrowEquilibriumLeft'));
  assert.ok(right.includes('>⇌<') && left.includes('>⇌<'));
  assert.equal(fromOmml(right).children[0].slots[0].find(n => n.template === 'arrow').props.kind, 'equilibriumRight');
  assert.equal(fromOmml(left).children[0].slots[0].find(n => n.template === 'arrow').props.kind, 'equilibriumLeft');
});

test('chemistry symbols: states, charges, electrons, hydrates and isotopes survive OMML', () => {
  const cases = [
    '\\ce{Fe^{3+} + e^{-} -> Fe^{2+}}',
    '\\ce{2H+ + 2e- -> H2}',
    '\\ce{Fe2+(aq) + 2Cl-(aq) -> FeCl2(s)}',
    '\\ce{AgCl(s) <=> Ag+ + Cl-}',
    '\\ce{CuSO4·5H2O -> CuSO4 + 5H2O}',
    '\\ce{Na2CO3·10H2O}',
    '\\ce{CO2(g) + H2O(l)}',
    '\\ce{H2 ^ + O2 -> H2O}',
    '\\ce{BaSO4 v}',
    '\\ce{^{238}_{92}U}',
    '\\ce{^{4}_{2}He^{2+}}',
    '\\ce{[Fe(CN)6]3-}',
    '\\ce{[Cu(NH3)4]^2+}',
    '\\ce{hν + H2O}',
    '\\ce{MnO4^- + 8H+ + 5e- -> Mn^{2+} + 4H2O}',
  ];
  for (const source of cases) {
    const doc = parseLatex(source).doc;
    const back = fromOmml(toOmml(doc, { display: true }));
    const norm = s => String(s).replace(/\s+/g, '');
    assert.equal(norm(toLatex(back)), norm(toLatex(doc)), source);
    assert.ok(back.children[0].template === 'chem-equation' || back.children[0].template === 'chem-formula', source);
  }
});

test('OMML keeps the display/inline style of its root element', () => {
  const doc = parseLatex('x^2 + 1').doc;
  const inline = fromOmml(toOmml(doc, { display: false }));
  const display = fromOmml(toOmml(doc, { display: true }));
  assert.equal(inline.style, 'inline');
  assert.equal(display.style, 'display');
});
