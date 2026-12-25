import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import DATA from '../../app/js/core/nomenclature-data.js';
import * as N from '../../app/js/core/nomenclature.js';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(HERE, '..', '..');
const FIX = JSON.parse(fs.readFileSync(path.join(HERE, '..', 'fixtures', 'nomenclature_cases.json'), 'utf8'));

function chargeSuffix(n) {
  const mag = Math.abs(n);
  return `^${mag > 1 ? mag : ''}${n > 0 ? '+' : '-'}`;
}

function assertJsonSafe(value) {
  assert.deepEqual(JSON.parse(JSON.stringify(value)), value);
}

function canonicalFormula(text) {
  const r = N.parseFormula(text);
  assert.equal(r.ok, true, `expected a valid formula: ${text}`);
  return r.formula;
}

test('data tables: 118 elements with unique symbols, names and atomic numbers', () => {
  assert.equal(DATA.elements.length, 118);
  const zs = new Set(DATA.elements.map((e) => e.z));
  const symbols = new Set(DATA.elements.map((e) => e.symbol));
  const names = new Set(DATA.elements.map((e) => e.name));
  assert.equal(zs.size, 118);
  assert.equal(symbols.size, 118);
  assert.equal(names.size, 118);
  for (let z = 1; z <= 118; z += 1) assert.ok(zs.has(z));
  assert.equal(N.elementBySymbol('H').z, 1);
  assert.equal(N.elementBySymbol('Og').z, 118);
  assert.equal(N.elementByName('aluminium').symbol, 'Al');
  assert.equal(N.elementByName('caesium').symbol, 'Cs');
  assert.equal(N.elementByName('sulphur').symbol, 'S');
  assert.equal(N.elementByName('not an element'), null);
  assert.equal(N.listElements().length, 118);
  assert.equal(N.VERSION, DATA.meta.version);
  assert.equal(DATA.meta.license, 'MIT');
  assert.ok(DATA.meta.sources.length >= 3);
  assert.ok(DATA.meta.sources.every((s) => s.title && s.year));
});

test('shared JSON data matches the generated ES module', () => {
  const jsonPath = path.join(ROOT, 'data', 'nomenclature.json');
  const onDisk = JSON.parse(fs.readFileSync(jsonPath, 'utf8'));
  assert.deepEqual(DATA, onDisk);
  assert.deepEqual(N.dataMeta(), onDisk.meta);
  const meta = N.dataMeta();
  meta.license = 'changed';
  assert.equal(N.dataMeta().license, 'MIT');
});

test('name -> formula fixtures', () => {
  for (const c of FIX.nameToFormula) {
    const r = N.nameToFormula(c.input);
    assert.equal(r.ok, true, `${c.input}: ${JSON.stringify(r.error)}`);
    assert.equal(r.formula, c.formula, c.input);
    assert.equal(r.name, c.name, c.input);
    assert.equal(r.kind, c.kind, c.input);
    if ('charge' in c) assert.equal(r.charge, c.charge, c.input);
    for (const a of c.aliasesInclude || []) {
      assert.ok(r.aliases.includes(a), `${c.input}: aliases missing ${a}`);
    }
    for (const w of c.warningsInclude || []) {
      assert.ok(r.warnings.includes(w), `${c.input}: warnings missing ${w}`);
    }
    assert.ok(Array.isArray(r.steps) && r.steps.length > 0, `${c.input}: steps`);
    assertJsonSafe(r);
  }
});

test('formula -> name fixtures', () => {
  for (const c of FIX.formulaToName) {
    const r = N.formulaToName(c.input);
    assert.equal(r.ok, true, `${c.input}: ${JSON.stringify(r.error)}`);
    assert.equal(r.formula, c.formula, c.input);
    assert.equal(r.name, c.name, c.input);
    assert.equal(r.kind, c.kind, c.input);
    if ('charge' in c) assert.equal(r.charge, c.charge, c.input);
    if ('ambiguous' in c) assert.equal(r.ambiguous, c.ambiguous, c.input);
    if ('candidates' in c) {
      assert.deepEqual(r.candidates.map((x) => x.name), c.candidates, c.input);
    }
    for (const a of c.aliasesInclude || []) {
      assert.ok(r.aliases.includes(a), `${c.input}: aliases missing ${a}`);
    }
    for (const w of c.warningsInclude || []) {
      assert.ok(r.warnings.includes(w), `${c.input}: warnings missing ${w}`);
    }
    assert.ok(Array.isArray(r.steps) && r.steps.length > 0, `${c.input}: steps`);
    assertJsonSafe(r);
  }
});

test('format fixtures and style errors', () => {
  for (const c of FIX.formats) {
    const r = N.formatFormula(c.input, c.style);
    assert.equal(r.ok, true, `${c.input} (${c.style}): ${JSON.stringify(r.error)}`);
    assert.equal(r.text, c.text, `${c.input} (${c.style})`);
    assertJsonSafe(r);
  }
  const bad = N.formatFormula('H2O', 'bogus');
  assert.equal(bad.ok, false);
  assert.equal(bad.error.code, 'unknown_style');
  assert.deepEqual(bad.suggestions, ['plain', 'unicode', 'latex', 'mhchem', 'html']);
  const missing = N.formatFormula('not a thing', 'unicode');
  assert.equal(missing.ok, false);
  assert.equal(typeof missing.error.code, 'string');
  assert.equal(missing.style, 'unicode');
});

test('parse fixtures', () => {
  for (const c of FIX.parse) {
    const r = N.parseFormula(c.input);
    assert.equal(r.ok, true, `${c.input}: ${JSON.stringify(r.error)}`);
    for (const key of ['formula', 'coefficient', 'state', 'charge', 'hydrateCount', 'atomCount', 'composition']) {
      if (key in c) assert.deepEqual(r[key], c[key], `${c.input}.${key}`);
    }
    let atoms = 0;
    for (const n of Object.values(r.composition)) atoms += n;
    assert.equal(atoms, r.atomCount, c.input);
    assertJsonSafe(r);
  }
});

test('invalid names return structured errors and suggestions', () => {
  for (const c of FIX.invalidNames) {
    const r = N.nameToFormula(c.input);
    assert.equal(r.ok, false, c.input);
    assert.equal(r.direction, 'nameToFormula');
    assert.equal(r.error.code, c.code, `${c.input}: ${r.error.message}`);
    assert.equal(typeof r.error.message, 'string');
    if ('suggestions' in c) assert.deepEqual(r.suggestions, c.suggestions, c.input);
    assertJsonSafe(r);
  }
});

test('invalid formulas return structured errors', () => {
  for (const c of FIX.invalidFormulas) {
    const r = N.parseFormula(c.input);
    assert.equal(r.ok, false, c.input);
    assert.equal(r.error.code, c.code, `${c.input}: ${r.error.message}`);
    assert.ok(!('direction' in r));
    assertJsonSafe(r);
  }
  for (const c of FIX.invalidFormulaNames) {
    const r = N.formulaToName(c.input);
    assert.equal(r.ok, false, c.input);
    assert.equal(r.direction, 'formulaToName');
    assert.equal(r.error.code, c.code, `${c.input}: ${r.error.message}`);
    assertJsonSafe(r);
  }
});

test('names and formulas agree under bidirectional conversion', () => {
  for (const name of FIX.reversibleNames) {
    const a = N.nameToFormula(name);
    assert.equal(a.ok, true, name);
    const b = N.formulaToName(a.formula);
    assert.equal(b.ok, true, `${name} -> ${a.formula}`);
    assert.equal(b.formula, a.formula, name);
    assert.equal(b.name, a.name, name);
    const c = N.nameToFormula(b.name);
    assert.equal(c.ok, true, b.name);
    assert.equal(c.formula, a.formula, name);
    assert.deepEqual(c.composition, a.composition, name);
  }
  for (const formula of FIX.reversibleFormulas) {
    const a = N.formulaToName(formula);
    assert.equal(a.ok, true, formula);
    const b = N.nameToFormula(a.name);
    assert.equal(b.ok, true, `${formula} -> ${a.name}`);
    assert.equal(b.formula, a.formula, formula);
    assert.deepEqual(b.composition, a.composition, formula);
    assert.equal(b.charge, a.charge, formula);
  }
});

test('charge notation: Fe2+, Fe^2+, Fe^{2+} and Unicode agree', () => {
  const forms = ['Fe2+', 'Fe^2+', 'Fe^{2+}', 'Fe²⁺', 'Fe+2'];
  for (const f of forms) {
    if (f === 'Fe+2') continue;
    const p = N.parseFormula(f);
    assert.equal(p.ok, true, f);
    assert.equal(p.formula, 'Fe^2+', f);
    assert.equal(p.charge, 2, f);
    assert.deepEqual(p.composition, { Fe: 1 }, f);
    assert.equal(p.formulaUnicode, 'Fe²⁺', f);
    assert.equal(p.formulaMhchem, '\\ce{Fe^2+}', f);
    assert.equal(p.formulaLatex, '\\mathrm{Fe^{2+}}', f);
    assert.equal(p.formulaHtml, 'Fe<sup>2+</sup>', f);
    assert.ok(!p.formulaUnicode.includes('^'), f);
  }
  const ion = N.formulaToName('Fe2+');
  assert.equal(ion.ok, true);
  assert.equal(ion.formula, 'Fe^2+');
  assert.equal(ion.name, 'iron(II) ion');
  assert.equal(ion.kind, 'ion');
  assert.equal(ion.charge, 2);
  assert.ok(ion.aliases.includes('ferrous ion'));
  assert.equal(N.formulaToName('Fe3+').name, 'iron(III) ion');
  assert.equal(N.formulaToName('Cu+').name, 'copper(I) ion');
  assert.equal(N.formulaToName('Cu2+').name, 'copper(II) ion');
});

test('mhchem and LaTeX charge forms', () => {
  const cases = [
    ['MnO4^-', 'MnO4^-', -1, 'MnO₄⁻', '\\ce{MnO4-}', '\\mathrm{MnO_4^{-}}'],
    ['SO4^2-', 'SO4^2-', -2, 'SO₄²⁻', '\\ce{SO4^2-}', '\\mathrm{SO_4^{2-}}'],
    ['NH4+', 'NH4^+', 1, 'NH₄⁺', '\\ce{NH4+}', '\\mathrm{NH_4^{+}}'],
    ['Fe^{2+}', 'Fe^2+', 2, 'Fe²⁺', '\\ce{Fe^2+}', '\\mathrm{Fe^{2+}}'],
    ['O2^-', 'O2^-', -1, 'O₂⁻', '\\ce{O2-}', '\\mathrm{O_2^{-}}'],
  ];
  for (const [input, formula, charge, unicode, mhchem, latex] of cases) {
    const p = N.parseFormula(input);
    assert.equal(p.ok, true, input);
    assert.equal(p.formula, formula, input);
    assert.equal(p.charge, charge, input);
    assert.equal(p.formulaUnicode, unicode, input);
    assert.equal(p.formulaMhchem, mhchem, input);
    assert.equal(p.formulaLatex, latex, input);
    assert.ok(!p.formulaUnicode.includes('^'), input);
  }
  const perm = N.formulaToName('MnO4^-');
  assert.equal(perm.ok, true);
  assert.equal(perm.name, 'permanganate ion');
  assert.equal(perm.formula, 'MnO4^-');
});

test('plain formula charge disambiguation rules', () => {
  const oxide = N.parseFormula('O2-');
  assert.equal(oxide.charge, -2);
  assert.equal(oxide.formula, 'O^2-');
  const superoxide = N.parseFormula('O2^-');
  assert.equal(superoxide.charge, -1);
  assert.equal(superoxide.formula, 'O2^-');
  assert.equal(N.formulaToName('O2-').name, 'oxide ion');
  assert.equal(N.formulaToName('O2^-').name, 'superoxide ion');
  assert.equal(N.parseFormula('SO42-').formula, 'SO4^2-');
  assert.equal(N.parseFormula('CH3COO-').formula, 'CH3COO^-');
  assert.equal(N.parseFormula('C2H3O2-').formula, 'C2H3O2^-');
  assert.equal(N.parseFormula('Cr2O72-').formula, 'Cr2O7^2-');
  assert.equal(N.parseFormula('Fe(CN)63-').formula, 'Fe(CN)6^3-');
  assert.equal(N.parseFormula('Hg22+').formula, 'Hg2^2+');
  assert.equal(N.formulaToName('CH3COO-').formula, 'C2H3O2^-');
  assert.equal(N.formulaToName('CH3COO-').name, 'acetate ion');
});

test('hydrates: dots, multipliers, monohydrates and names', () => {
  const forms = ['CuSO4·5H2O', 'CuSO4.5H2O', 'CuSO4*5H2O', 'CuSO4⋅5H2O', 'CuSO₄·5H₂O'];
  for (const f of forms) {
    const p = N.parseFormula(f);
    assert.equal(p.ok, true, f);
    assert.equal(p.formula, 'CuSO4·5H2O', f);
    assert.equal(p.hydrateCount, 5, f);
    assert.deepEqual(p.composition, { Cu: 1, H: 10, O: 9, S: 1 }, f);
    assert.equal(p.atomCount, 21, f);
    assert.equal(N.formulaToName(f).name, 'copper(II) sulfate pentahydrate', f);
  }
  const mono = N.parseFormula('CuSO4·H2O');
  assert.equal(mono.hydrateCount, 1);
  assert.equal(mono.formula, 'CuSO4·H2O');
  assert.equal(N.formulaToName('CuSO4·H2O').name, 'copper(II) sulfate monohydrate');
  assert.equal(N.nameToFormula('copper(II) sulfate monohydrate').formula, 'CuSO4·H2O');
  assert.equal(N.nameToFormula('epsom salt').formula, 'MgSO4·7H2O');
  assert.equal(N.nameToFormula('epsom salts').name, 'magnesium sulfate heptahydrate');
  assert.equal(N.nameToFormula('calcium sulfate dihydrate').formula, 'CaSO4·2H2O');
  const h = N.nameToFormula('copper(II) sulfate pentahydrate');
  assert.equal(h.hydrateCount, 5);
  assert.ok(h.aliases.includes('blue vitriol'));
  assert.ok(h.steps.some((s) => s.includes('5 H2O')));
});

test('nested groups, parentheses and brackets', () => {
  const ca = N.parseFormula('Ca(OH)2');
  assert.deepEqual(ca.composition, { Ca: 1, H: 2, O: 2 });
  const al = N.parseFormula('Al2(SO4)3');
  assert.deepEqual(al.composition, { Al: 2, O: 12, S: 3 });
  assert.equal(al.atomCount, 17);
  const ferro = N.parseFormula('K4[Fe(CN)6]');
  assert.deepEqual(ferro.composition, { C: 6, Fe: 1, K: 4, N: 6 });
  assert.equal(ferro.atomCount, 17);
  const cu = N.parseFormula('[Cu(H2O)6]^2+');
  assert.equal(cu.charge, 2);
  assert.deepEqual(cu.composition, { Cu: 1, H: 12, O: 6 });
  assert.equal(cu.formulaUnicode, '[Cu(H₂O)₆]²⁺');
  const deep = N.parseFormula('[Co(NH3)6]Cl3');
  assert.deepEqual(deep.composition, { Cl: 3, Co: 1, H: 18, N: 6 });
  const bad = N.parseFormula('Ca(OH]2');
  assert.equal(bad.ok, false);
  assert.equal(bad.error.code, 'invalid_formula');
});

test('coefficients, state symbols and wrappers', () => {
  const p = N.parseFormula('2 H2O (l)');
  assert.equal(p.ok, true);
  assert.equal(p.coefficient, 2);
  assert.equal(p.state, 'l');
  assert.equal(p.formula, 'H2O');
  assert.equal(p.formulaUnicode, '2H₂O');
  assert.equal(p.formulaMhchem, '\\ce{2H2O}');
  assert.equal(p.formulaLatex, '2\\mathrm{H_2O}');
  assert.equal(p.formulaHtml, '2H<sub>2</sub>O');
  assert.equal(N.parseFormula('H2O(g)').state, 'g');
  assert.equal(N.parseFormula('NaCl (s)').state, 's');
  assert.equal(N.parseFormula('CuSO4 (aq)').state, 'aq');
  assert.equal(N.parseFormula('$H2O$').formula, 'H2O');
  assert.equal(N.parseFormula('\\ce{Fe^2+}').formula, 'Fe^2+');
  assert.equal(N.parseFormula('\\mathrm{SO4^{2-}}').formula, 'SO4^2-');
  const fmt = N.formatFormula('2H2O (l)', 'unicode');
  assert.equal(fmt.text, '2H₂O');
});

test('Stock numerals and classical names cover variable-charge metals', () => {
  const cases = [
    ['iron(II) chloride', 'FeCl2'], ['iron(III) chloride', 'FeCl3'],
    ['iron(3) chloride', 'FeCl3'], ['iron (III) chloride', 'FeCl3'],
    ['iron(iii)oxide', 'Fe2O3'], ['ferrous chloride', 'FeCl2'], ['ferric chloride', 'FeCl3'],
    ['copper(I) oxide', 'Cu2O'], ['copper(II) oxide', 'CuO'],
    ['cuprous oxide', 'Cu2O'], ['cupric oxide', 'CuO'],
    ['tin(II) chloride', 'SnCl2'], ['tin(IV) chloride', 'SnCl4'],
    ['stannous chloride', 'SnCl2'], ['stannic chloride', 'SnCl4'],
    ['lead(II) oxide', 'PbO'], ['lead(IV) oxide', 'PbO2'],
    ['plumbous oxide', 'PbO'], ['plumbic oxide', 'PbO2'],
    ['mercury(I) chloride', 'Hg2Cl2'], ['mercury(II) chloride', 'HgCl2'],
    ['mercurous chloride', 'Hg2Cl2'], ['mercuric chloride', 'HgCl2'],
    ['gold(I) chloride', 'AuCl'], ['gold(III) chloride', 'AuCl3'],
    ['aurous chloride', 'AuCl'], ['auric chloride', 'AuCl3'],
    ['chromium(II) chloride', 'CrCl2'], ['chromium(III) chloride', 'CrCl3'],
    ['chromous chloride', 'CrCl2'], ['chromic chloride', 'CrCl3'],
    ['manganese(II) chloride', 'MnCl2'], ['manganese(IV) oxide', 'MnO2'],
    ['cobalt(II) chloride', 'CoCl2'], ['cobalt(III) fluoride', 'CoF3'],
    ['nickel(II) sulfate', 'NiSO4'], ['zinc(II) chloride', 'ZnCl2'],
    ['SODIUM CHLORIDE', 'NaCl'], ['sodium  chloride', 'NaCl'],
  ];
  for (const [name, formula] of cases) {
    const r = N.nameToFormula(name);
    assert.equal(r.ok, true, `${name}: ${JSON.stringify(r.error)}`);
    assert.equal(r.formula, formula, name);
  }
  const iron3 = N.nameToFormula('iron(iii)oxide');
  assert.equal(iron3.ok, true);
  assert.equal(iron3.formula, 'Fe2O3');
  assert.equal(iron3.name, 'iron(III) oxide');
  assert.equal(N.formulaToName('FeCl2').name, 'iron(II) chloride');
  assert.equal(N.formulaToName('FeCl3').name, 'iron(III) chloride');
  assert.equal(N.formulaToName('Cu2O').name, 'copper(I) oxide');
  assert.equal(N.formulaToName('CuO').name, 'copper(II) oxide');
  assert.equal(N.formulaToName('PbO2').name, 'lead(IV) oxide');
  assert.equal(N.formulaToName('MnO2').name, 'manganese(IV) oxide');
  assert.equal(N.formulaToName('Mn2O7').name, 'manganese(VII) oxide');
  assert.equal(N.formulaToName('RuO4').name, 'ruthenium(VIII) oxide');
  assert.equal(N.formulaToName('Hg2Cl2').name, 'mercury(I) chloride');
  assert.equal(N.formulaToName('HgCl2').name, 'mercury(II) chloride');
  for (const name of ['iron chloride', 'copper oxide', 'lead oxide', 'chromium chloride']) {
    const r = N.nameToFormula(name);
    assert.equal(r.ok, false, name);
    assert.equal(r.error.code, 'ambiguous_name', name);
    assert.ok(r.suggestions.length >= 2, name);
  }
  const ironSuggest = N.nameToFormula('iron chloride');
  assert.deepEqual(ironSuggest.suggestions, ['iron(II) chloride', 'iron(III) chloride']);
});

test('polyatomic ions, charge balance and formula assembly', () => {
  const cases = [
    ['ammonium sulfate', '(NH4)2SO4'], ['ammonium phosphate', '(NH4)3PO4'],
    ['ammonium carbonate', '(NH4)2CO3'], ['calcium hydroxide', 'Ca(OH)2'],
    ['aluminum sulfate', 'Al2(SO4)3'], ['aluminum oxide', 'Al2O3'],
    ['calcium phosphate', 'Ca3(PO4)2'], ['calcium hydrogen carbonate', 'Ca(HCO3)2'],
    ['iron(III) sulfate', 'Fe2(SO4)3'], ['iron(II) sulfate', 'FeSO4'],
    ['potassium permanganate', 'KMnO4'], ['potassium dichromate', 'K2Cr2O7'],
    ['potassium chromate', 'K2CrO4'], ['sodium thiosulfate', 'Na2S2O3'],
    ['sodium hypochlorite', 'NaClO'], ['calcium hypochlorite', 'Ca(ClO)2'],
    ['potassium chlorate', 'KClO3'], ['potassium perchlorate', 'KClO4'],
    ['sodium peroxide', 'Na2O2'], ['barium peroxide', 'BaO2'],
    ['sodium oxide', 'Na2O'], ['iron(II) disulfide', 'FeS2'],
    ['potassium superoxide', 'KO2'], ['sodium azide', 'NaN3'],
    ['calcium acetylide', 'CaC2'], ['aluminum carbide', 'Al4C3'],
    ['sodium amide', 'NaNH2'], ['sodium hydride', 'NaH'],
    ['potassium ferricyanide', 'K3Fe(CN)6'], ['potassium ferrocyanide', 'K4Fe(CN)6'],
    ['potassium ferrate', 'K2FeO4'], ['sodium bismuthate', 'NaBiO3'],
    ['sodium tetraborate decahydrate', 'Na2B4O7·10H2O'],
    ['disodium hydrogen phosphate', 'Na2HPO4'], ['monosodium phosphate', 'NaH2PO4'],
    ['diammonium hydrogen phosphate', '(NH4)2HPO4'],
    ['potassium hydrogen phthalate', 'KHC8H4O4'],
    ['sodium borohydride', 'NaBH4'], ['lithium aluminum hydride', 'LiAlH4'],
    ['sodium bicarbonate', 'NaHCO3'], ['sodium bisulfate', 'NaHSO4'],
    ['sodium bisulfite', 'NaHSO3'],
  ];
  for (const [name, formula] of cases) {
    const r = N.nameToFormula(name);
    assert.equal(r.ok, true, `${name}: ${JSON.stringify(r.error)}`);
    assert.equal(r.formula, formula, name);
    const p = N.parseFormula(r.formula);
    assert.equal(p.ok, true, r.formula);
    assert.equal(p.charge, 0, name);
    const back = N.formulaToName(r.formula);
    assert.equal(back.ok, true, r.formula);
  }
  const al = N.nameToFormula('aluminum sulfate');
  assert.ok(al.steps.some((s) => s.startsWith('Cation:')));
  assert.ok(al.steps.some((s) => s.startsWith('Anion:')));
  assert.ok(al.steps.some((s) => s.includes('Charge balance:')));
  const ca = N.nameToFormula('calcium hydroxide');
  assert.equal(ca.formula, 'Ca(OH)2');
  assert.equal(ca.name, 'calcium hydroxide');
  assert.equal(N.formulaToName('Ca(ClO)2').name, 'calcium hypochlorite');
  assert.equal(N.formulaToName('K2MnO4').name, 'potassium manganate');
  assert.equal(N.formulaToName('BaO2').name, 'barium peroxide');
  assert.equal(N.formulaToName('Na2O').name, 'sodium oxide');
  assert.equal(N.formulaToName('FeS2').name, 'iron(II) disulfide');
});

test('covalent names, Greek prefixes and ambiguity diagnostics', () => {
  const nameCases = [
    ['carbon dioxide', 'CO2'], ['carbon monoxide', 'CO'], ['sulfur dioxide', 'SO2'],
    ['sulfur trioxide', 'SO3'], ['nitrogen monoxide', 'NO'], ['nitrogen dioxide', 'NO2'],
    ['dinitrogen monoxide', 'N2O'], ['dinitrogen trioxide', 'N2O3'],
    ['dinitrogen tetroxide', 'N2O4'], ['dinitrogen pentoxide', 'N2O5'],
    ['dichlorine monoxide', 'Cl2O'], ['dichlorine heptoxide', 'Cl2O7'],
    ['oxygen difluoride', 'OF2'], ['disulfur dichloride', 'S2Cl2'],
    ['phosphorus trichloride', 'PCl3'], ['phosphorus pentachloride', 'PCl5'],
    ['phosphorus pentafluoride', 'PF5'], ['sulfur hexafluoride', 'SF6'],
    ['sulfur tetrafluoride', 'SF4'], ['silicon tetrachloride', 'SiCl4'],
    ['silicon tetrafluoride', 'SiF4'], ['boron trifluoride', 'BF3'],
    ['nitrogen trifluoride', 'NF3'], ['bromine pentafluoride', 'BrF5'],
    ['iodine monochloride', 'ICl'], ['xenon tetrafluoride', 'XeF4'],
    ['xenon difluoride', 'XeF2'], ['krypton difluoride', 'KrF2'],
    ['tetraphosphorus decoxide', 'P4O10'], ['tetraphosphorus hexoxide', 'P4O6'],
    ['dihydrogen monoxide', 'H2O'], ['diphosphorus pentoxide', 'P2O5'],
  ];
  for (const [name, formula] of nameCases) {
    const r = N.nameToFormula(name);
    assert.equal(r.ok, true, `${name}: ${JSON.stringify(r.error)}`);
    assert.equal(r.formula, formula, name);
  }
  const fallback = [
    ['Cl2O', 'dichlorine monoxide'], ['Cl2O7', 'dichlorine heptoxide'],
    ['OF2', 'oxygen difluoride'], ['S2Cl2', 'disulfur dichloride'],
    ['PBr3', 'phosphorus tribromide'], ['NCl3', 'nitrogen trichloride'],
    ['BrF5', 'bromine pentafluoride'], ['ICl', 'iodine monochloride'],
    ['XeO4', 'xenon tetroxide'], ['XeF2', 'xenon difluoride'],
    ['SiS2', 'silicon disulfide'], ['P4S3', 'tetraphosphorus trisulfide'],
    ['B2O3', 'diboron trioxide'],
  ];
  for (const [formula, name] of fallback) {
    const r = N.formulaToName(formula);
    assert.equal(r.ok, true, `${formula}: ${JSON.stringify(r.error)}`);
    assert.equal(r.name, name, formula);
    assert.equal(r.kind, 'covalent', formula);
  }
  for (const ambiguous of ['nitrogen oxide', 'sulfur oxide', 'carbon oxide', 'phosphorus oxide']) {
    const r = N.nameToFormula(ambiguous);
    assert.equal(r.ok, false, ambiguous);
    assert.equal(r.error.code, 'ambiguous_name', ambiguous);
    assert.ok(r.error.message.includes('Greek prefixes'), ambiguous);
  }
  assert.equal(N.nameToFormula('nitrogen tetroxide').formula, 'N2O4');
  assert.equal(N.nameToFormula('phosphorus pentoxide').formula, 'P4O10');
  assert.equal(N.formulaToName('N2O').name, 'dinitrogen monoxide');
  assert.equal(N.formulaToName('NO').name, 'nitrogen monoxide');
  assert.equal(N.formulaToName('P4O10').name, 'tetraphosphorus decoxide');
  assert.equal(N.formulaToName('CS2').name, 'carbon disulfide');
});

test('acids and organic acid names', () => {
  const cases = [
    ['hydrochloric acid', 'HCl'], ['hydrobromic acid', 'HBr'], ['hydroiodic acid', 'HI'],
    ['hydrofluoric acid', 'HF'], ['hydrosulfuric acid', 'H2S'], ['hydrocyanic acid', 'HCN'],
    ['hydrazoic acid', 'HN3'], ['sulfuric acid', 'H2SO4'], ['sulfurous acid', 'H2SO3'],
    ['nitric acid', 'HNO3'], ['nitrous acid', 'HNO2'], ['phosphoric acid', 'H3PO4'],
    ['phosphorous acid', 'H3PO3'], ['hypophosphorous acid', 'H3PO2'], ['carbonic acid', 'H2CO3'],
    ['perchloric acid', 'HClO4'], ['chloric acid', 'HClO3'], ['chlorous acid', 'HClO2'],
    ['hypochlorous acid', 'HClO'], ['perbromic acid', 'HBrO4'], ['periodic acid', 'HIO4'],
    ['chromic acid', 'H2CrO4'], ['dichromic acid', 'H2Cr2O7'], ['permanganic acid', 'HMnO4'],
    ['boric acid', 'H3BO3'], ['silicic acid', 'H4SiO4'],
    ['acetic acid', 'CH3COOH'], ['ethanoic acid', 'CH3COOH'], ['formic acid', 'HCOOH'],
    ['propionic acid', 'CH3CH2COOH'], ['butyric acid', 'CH3CH2CH2COOH'],
    ['benzoic acid', 'C6H5COOH'], ['oxalic acid', 'H2C2O4'], ['lactic acid', 'C3H6O3'],
    ['citric acid', 'C6H8O7'], ['tartaric acid', 'C4H6O6'], ['ascorbic acid', 'C6H8O6'],
    ['salicylic acid', 'C7H6O3'], ['acetylsalicylic acid', 'C9H8O4'],
    ['trifluoroacetic acid', 'C2HF3O2'], ['trichloroacetic acid', 'C2HCl3O2'],
    ['phenol', 'C6H6O'],
  ];
  for (const [name, formula] of cases) {
    const r = N.nameToFormula(name);
    assert.equal(r.ok, true, `${name}: ${JSON.stringify(r.error)}`);
    assert.equal(r.formula, formula, name);
    assert.equal(r.kind, 'acid', name);
  }
  for (const acid of DATA.acids) {
    const canonical = canonicalFormula(acid.formula);
    const byName = N.nameToFormula(acid.name);
    assert.equal(byName.ok, true, acid.name);
    assert.equal(byName.formula, canonical, acid.name);
    const byFormula = N.formulaToName(acid.formula);
    assert.equal(byFormula.ok, true, acid.formula);
    assert.equal(byFormula.name, acid.name, acid.formula);
  }
  const hcl = N.formulaToName('HCl');
  assert.equal(hcl.name, 'hydrogen chloride');
  assert.equal(hcl.kind, 'acid');
  assert.ok(hcl.aliases.includes('hydrochloric acid'));
  assert.ok(hcl.aliases.includes('muriatic acid'));
  const acetic = N.formulaToName('CH3COOH');
  assert.ok(acetic.aliases.includes('ethanoic acid'));
  assert.ok(acetic.aliases.includes('vinegar'));
});

test('all curated table entries resolve and agree', () => {
  for (const acid of DATA.acids) {
    const canonical = canonicalFormula(acid.formula);
    const n = N.nameToFormula(acid.name);
    assert.equal(n.ok, true, acid.name);
    assert.equal(n.formula, canonical, acid.name);
    const f = N.formulaToName(acid.formula);
    assert.equal(f.ok, true, acid.formula);
    assert.equal(f.name, acid.name, acid.formula);
  }
  for (const comp of DATA.compounds) {
    const canonical = canonicalFormula(comp.formula);
    const n = N.nameToFormula(comp.name);
    assert.equal(n.ok, true, comp.name);
    assert.equal(n.formula, canonical, comp.name);
    const f = N.formulaToName(comp.formula);
    assert.equal(f.ok, true, comp.formula);
    const names = [f.name, ...f.candidates.map((c) => c.name)];
    assert.ok(names.includes(comp.name), `${comp.name} not among ${names}`);
  }
  for (const alias of DATA.commonAliases) {
    const canonical = canonicalFormula(alias.formula);
    const n = N.nameToFormula(alias.name);
    assert.equal(n.ok, true, alias.name);
    assert.equal(n.formula, canonical, alias.name);
    const f = N.formulaToName(alias.formula);
    assert.equal(f.ok, true, alias.formula);
    assert.ok(f.name === alias.name || f.aliases.includes(alias.name), alias.name);
  }
  for (const ion of [...DATA.cations, ...DATA.anions]) {
    const formula = ion.formula + chargeSuffix(ion.charge);
    const canonical = canonicalFormula(formula);
    const f = N.formulaToName(formula);
    assert.equal(f.ok, true, formula);
    assert.equal(f.name, `${ion.name} ion`, formula);
    assert.equal(f.kind, 'ion', formula);
    assert.equal(f.formula, canonical, formula);
    const n = N.nameToFormula(`${ion.name} ion`);
    assert.equal(n.ok, true, ion.name);
    assert.equal(n.formula, canonical, ion.name);
    assert.ok(!f.formulaUnicode.includes('^'), formula);
    assert.ok(f.formulaMhchem.startsWith('\\ce{') && f.formulaMhchem.endsWith('}'), formula);
  }
});

test('common names, minerals and notes', () => {
  const cases = [
    ['table salt', 'NaCl'], ['rock salt', 'NaCl'], ['baking soda', 'NaHCO3'],
    ['washing soda', 'Na2CO3·10H2O'], ['soda ash', 'Na2CO3'], ['caustic soda', 'NaOH'],
    ['lye', 'NaOH'], ['quicklime', 'CaO'], ['slaked lime', 'Ca(OH)2'],
    ['limestone', 'CaCO3'], ['gypsum', 'CaSO4·2H2O'], ['blue vitriol', 'CuSO4·5H2O'],
    ['bluestone', 'CuSO4·5H2O'], ['green vitriol', 'FeSO4·7H2O'],
    ['copperas', 'FeSO4·7H2O'], ['borax', 'Na2B4O7·10H2O'], ['saltpeter', 'KNO3'],
    ['Chile saltpeter', 'NaNO3'], ['sal ammoniac', 'NH4Cl'], ['baking ammonia', 'NH4HCO3'],
    ['cream of tartar', 'KHC4H4O6'], ['milk of magnesia', 'Mg(OH)2'],
    ['alumina', 'Al2O3'], ['hypo', 'Na2S2O3·5H2O'], ["Glauber's salt", 'Na2SO4·10H2O'],
    ['litharge', 'PbO'], ['calomel', 'Hg2Cl2'], ['corrosive sublimate', 'HgCl2'],
    ['galena', 'PbS'], ['cinnabar', 'HgS'], ['hematite', 'Fe2O3'],
    ['pyrite', 'FeS2'], ['rutile', 'TiO2'], ['magnetite', 'Fe3O4'],
    ['red lead', 'Pb3O4'], ['Rochelle salt', 'KNaC4H4O6·4H2O'],
    ['alum', 'KAl(SO4)2·12H2O'], ['copper sulfate', 'CuSO4'],
    ['manganese dioxide', 'MnO2'], ['titanium dioxide', 'TiO2'],
  ];
  for (const [name, formula] of cases) {
    const r = N.nameToFormula(name);
    assert.equal(r.ok, true, `${name}: ${JSON.stringify(r.error)}`);
    assert.equal(r.formula, formula, name);
  }
  assert.ok(N.nameToFormula('copper sulfate').warnings.some((w) => w.includes('copper(II)')));
  assert.ok(N.nameToFormula('manganese dioxide').warnings.some((w) => w.includes('manganese(IV)')));
  assert.ok(N.nameToFormula('titanium dioxide').warnings.some((w) => w.includes('titanium(IV)')));
  assert.ok(N.formulaToName('NaCl').aliases.includes('table salt'));
  assert.ok(N.formulaToName('MgSO4·7H2O').aliases.includes('epsom salts'));
  assert.ok(N.formulaToName('Fe3O4').aliases.includes('magnetite'));
  assert.ok(N.formulaToName('CaSO4·2H2O').aliases.includes('gypsum'));
  assert.ok(N.formulaToName('KAl(SO4)2·12H2O').aliases.includes('alum'));
});

test('isomer ambiguity is reported, exact condensed formulas stay specific', () => {
  const ambiguous = [
    ['C2H6O', 'ethanol', ['ethanol', 'dimethyl ether']],
    ['C2H4O2', 'acetic acid', ['acetic acid', 'methyl formate']],
    ['C3H6O', 'acetone', ['acetone', 'propanal']],
    ['C2H4O', 'acetaldehyde', ['acetaldehyde', 'ethylene oxide']],
    ['C4H8O2', 'butyric acid', ['butyric acid', 'ethyl acetate']],
    ['C4H10', 'butane', ['butane', 'isobutane']],
    ['C5H12', 'pentane', ['pentane', 'isopentane', 'neopentane']],
    ['C3H6', 'propene', ['propene', 'cyclopropane']],
    ['C3H8O', '1-propanol', ['1-propanol', '2-propanol']],
    ['C6H12O6', 'glucose', ['glucose', 'fructose']],
    ['C12H22O11', 'sucrose', ['sucrose', 'lactose', 'maltose']],
    ['CH4N2O', 'urea', ['urea', 'ammonium cyanate']],
  ];
  for (const [formula, primary, names] of ambiguous) {
    const r = N.formulaToName(formula);
    assert.equal(r.ok, true, formula);
    assert.equal(r.ambiguous, true, formula);
    assert.equal(r.name, primary, formula);
    assert.deepEqual(r.candidates.map((c) => c.name), names, formula);
    assert.ok(r.candidates.every((c) => c.formula && c.name), formula);
    assert.ok(r.warnings.some((w) => w.includes('shared by')), formula);
  }
  const exact = [
    ['CH3CH2OH', 'ethanol'], ['C2H5OH', 'ethanol'], ['CH3OCH3', 'dimethyl ether'],
    ['CH3COOH', 'acetic acid'], ['HCOOCH3', 'methyl formate'],
    ['CH3COCH3', 'acetone'], ['CH3CH2CHO', 'propanal'], ['CH3CHO', 'acetaldehyde'],
    ['(CH2)2O', 'ethylene oxide'], ['CH3CH2CH2OH', '1-propanol'],
    ['CH3CH(OH)CH3', '2-propanol'], ['CO(NH2)2', 'urea'], ['NH4OCN', 'ammonium cyanate'],
    ['CH3COOCH2CH3', 'ethyl acetate'], ['CH3CH2CH2COOH', 'butyric acid'],
  ];
  for (const [formula, name] of exact) {
    const r = N.formulaToName(formula);
    assert.equal(r.ok, true, `${formula}: ${JSON.stringify(r.error)}`);
    assert.equal(r.name, name, formula);
    assert.equal(r.ambiguous, false, formula);
    assert.deepEqual(r.candidates, [], formula);
  }
  const fru = N.nameToFormula('fructose');
  assert.equal(fru.ok, true);
  assert.equal(fru.name, 'fructose');
  assert.equal(fru.ambiguous, false);
  assert.equal(N.nameToFormula('isobutane').formula, 'C4H10');
  assert.equal(N.nameToFormula('isobutane').name, 'isobutane');
  assert.equal(N.formulaToName('C4H10').name, 'butane');
});

test('elements and elemental molecular forms', () => {
  const cases = [
    ['iron', 'Fe', 'iron'], ['sodium', 'Na', 'sodium'], ['gold', 'Au', 'gold'],
    ['oxygen', 'O2', 'oxygen'], ['oxygen atom', 'O', 'oxygen'], ['nitrogen', 'N2', 'nitrogen'],
    ['hydrogen', 'H2', 'hydrogen'], ['chlorine', 'Cl2', 'chlorine'],
    ['fluorine', 'F2', 'fluorine'], ['bromine', 'Br2', 'bromine'],
    ['iodine', 'I2', 'iodine'], ['sulfur', 'S8', 'sulfur'], ['phosphorus', 'P4', 'phosphorus'],
    ['carbon', 'C', 'carbon'], ['tungsten', 'W', 'tungsten'],
  ];
  for (const [name, formula, canonicalName] of cases) {
    const r = N.nameToFormula(name);
    assert.equal(r.ok, true, name);
    assert.equal(r.formula, formula, name);
    assert.equal(r.name, canonicalName, name);
    assert.equal(r.kind, 'element', name);
  }
  for (const [formula, name] of [['Fe', 'iron'], ['O', 'oxygen'], ['O2', 'oxygen'], ['S8', 'sulfur'], ['P4', 'phosphorus']]) {
    const r = N.formulaToName(formula);
    assert.equal(r.ok, true, formula);
    assert.equal(r.name, name, formula);
    assert.equal(r.kind, 'element', formula);
  }
});

test('formatting: plain, Unicode, LaTeX, mhchem and HTML', () => {
  const hydrate = N.formatFormula('CuSO4·5H2O', 'unicode');
  assert.equal(hydrate.text, 'CuSO₄·5H₂O');
  assert.ok(!hydrate.text.includes('^'));
  const iron = N.formatFormula('Fe^{2+}', 'unicode');
  assert.equal(iron.text, 'Fe²⁺');
  const mh = N.formatFormula('MnO4^-', 'mhchem');
  assert.equal(mh.text, '\\ce{MnO4-}');
  const sulfate = N.formatFormula('SO4^2-', 'latex');
  assert.equal(sulfate.text, '\\mathrm{SO_4^{2-}}');
  const hydroxide = N.formatFormula('Ca(OH)2', 'html');
  assert.equal(hydroxide.text, 'Ca(OH)<sub>2</sub>');
  const byName = N.formatFormula('copper(II) sulfate pentahydrate', 'mhchem');
  assert.equal(byName.text, '\\ce{CuSO4.5H2O}');
  const ionName = N.formatFormula('permanganate ion', 'unicode');
  assert.equal(ionName.text, 'MnO₄⁻');
  const coeff = N.formatFormula('2H2O (l)', 'unicode');
  assert.equal(coeff.text, '2H₂O');
  for (const style of ['plain', 'unicode', 'latex', 'mhchem', 'html']) {
    for (const sample of ['H2O', 'Fe^2+', 'SO4^2-', 'CuSO4·5H2O', 'Ca(OH)2', 'CH3COOH']) {
      const r = N.formatFormula(sample, style);
      assert.equal(r.ok, true, `${sample}/${style}`);
      assert.equal(typeof r.text, 'string');
      assert.ok(r.text.length > 0);
      assertJsonSafe(r);
    }
  }
  assert.ok(N.formatFormula('Fe^2+', 'unicode').text === 'Fe²⁺');
  assert.ok(N.formatFormula('CuSO4·5H2O', 'mhchem').text.startsWith('\\ce{'));
  assert.ok(N.formatFormula('CuSO4·5H2O', 'latex').text.startsWith('\\mathrm{'));
});

test('convert detects formulas and names', () => {
  const f = N.convert('NaCl');
  assert.equal(f.ok, true);
  assert.equal(f.direction, 'formulaToName');
  assert.equal(f.name, 'sodium chloride');
  const n = N.convert('sodium chloride');
  assert.equal(n.ok, true);
  assert.equal(n.direction, 'nameToFormula');
  assert.equal(n.formula, 'NaCl');
  const h = N.convert('HCl');
  assert.equal(h.direction, 'formulaToName');
  assert.equal(h.name, 'hydrogen chloride');
  const a = N.convert('hydrochloric acid');
  assert.equal(a.direction, 'nameToFormula');
  assert.equal(a.formula, 'HCl');
  const bad = N.convert('not a chemical');
  assert.equal(bad.ok, false);
  assert.equal(typeof bad.error.code, 'string');
});

test('errors are structured, JSON-safe and never thrown from public calls', () => {
  const inputs = ['', '   ', 'Xy2O', 'Na(Cl', 'H2O)', 'Na2O·', 'C0H4', 'fe2o3', 'Na+Cl-',
    'CuSO4·5H2O^2-', 'Fe^{2+', 'Fe^0+', '2', 'H2O (x)', 'unobtainium chloride',
    'iron chloride', 'nitrogen oxide', 'NaCl', 'sodium chloride', 'not a thing',
    'calcium sulfate hemihydrate', null, undefined];
  for (const input of inputs) {
    const a = N.nameToFormula(input);
    const b = N.formulaToName(input);
    const c = N.parseFormula(input);
    for (const r of [a, b, c]) {
      assert.equal(typeof r.ok, 'boolean');
      assertJsonSafe(r);
      if (!r.ok) {
        assert.equal(typeof r.error.code, 'string');
        assert.equal(typeof r.error.message, 'string');
        assert.ok(Array.isArray(r.suggestions));
      }
    }
  }
  const parseErr = N.parseFormula('Xy2O');
  assert.equal(parseErr.ok, false);
  assert.equal(parseErr.error.code, 'invalid_formula');
  assert.ok(parseErr.error.message.includes('Xy'));
  const nameErr = N.nameToFormula('iron chloride');
  assert.equal(nameErr.error.code, 'ambiguous_name');
  assert.deepEqual(nameErr.suggestions, ['iron(II) chloride', 'iron(III) chloride']);
  const looksFormula = N.nameToFormula('NaCl');
  assert.equal(looksFormula.error.code, 'looks_like_formula');
  const looksName = N.formulaToName('sodium chloride');
  assert.equal(looksName.error.code, 'looks_like_name');
});

test('conversion preserves composition, charge and is deterministic', () => {
  for (const c of FIX.nameToFormula) {
    const a = N.nameToFormula(c.input);
    const b = N.nameToFormula(c.input);
    assert.deepEqual(a, b, c.input);
    const parsed = N.parseFormula(a.formula);
    assert.equal(parsed.ok, true, a.formula);
    assert.deepEqual(parsed.composition, a.composition, c.input);
    assert.equal(parsed.atomCount, a.atomCount, c.input);
    assert.equal(parsed.charge, a.charge, c.input);
    const back = N.formulaToName(a.formula);
    if (back.ok) {
      assert.deepEqual(back.composition, a.composition, c.input);
      assert.equal(back.charge, a.charge, c.input);
    }
  }
  for (const c of FIX.formulaToName) {
    const a = N.formulaToName(c.input);
    const b = N.formulaToName(c.input);
    assert.deepEqual(a, b, c.input);
    const parsed = N.parseFormula(a.formula);
    assert.equal(parsed.ok, true, a.formula);
    assert.deepEqual(parsed.composition, a.composition, c.input);
    assert.equal(parsed.atomCount, a.atomCount, c.input);
    assert.equal(parsed.charge, a.charge, c.input);
    if (a.ambiguous) {
      assert.ok(a.candidates.length > 1, c.input);
      assert.ok(a.warnings.length > 0, c.input);
    } else {
      assert.deepEqual(a.candidates, [], c.input);
    }
  }
});
