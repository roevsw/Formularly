import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

import { ELEMENTS_DATA } from '../../app/js/core/elements-data.js';
import * as E from '../../app/js/core/elements.js';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..');
const jsonDoc = JSON.parse(fs.readFileSync(path.join(ROOT, 'app/data/elements.json'), 'utf8'));

// Independent electron counter used to cross-check the stored configurations.
const CORES = {
  He: ['1s2'],
  Ne: ['1s2', '2s2', '2p6'],
  Ar: ['1s2', '2s2', '2p6', '3s2', '3p6'],
  Kr: ['1s2', '2s2', '2p6', '3s2', '3p6', '3d10', '4s2', '4p6'],
  Xe: ['1s2', '2s2', '2p6', '3s2', '3p6', '3d10', '4s2', '4p6', '4d10', '5s2', '5p6'],
  Rn: ['1s2', '2s2', '2p6', '3s2', '3p6', '3d10', '4s2', '4p6', '4d10', '5s2', '5p6', '4f14', '5d10', '6s2', '6p6'],
};
function electronCount(config) {
  let text = String(config).trim();
  let total = 0;
  const core = text.match(/^\[(He|Ne|Ar|Kr|Xe|Rn)\]\s*/);
  if (core) {
    for (const part of CORES[core[1]]) total += Number(part.match(/\d+$/)[0]);
    text = text.slice(core[0].length);
  }
  for (const m of text.matchAll(/(\d)([spdf])(\d+)/g)) total += Number(m[3]);
  return total;
}

test('data module matches the canonical JSON file', () => {
  assert.deepEqual(ELEMENTS_DATA, jsonDoc);
  assert.equal(E.ELEMENTS.length, 118);
  assert.equal(E.POLYATOMIC_IONS.length, jsonDoc.polyatomicIons.length);
  assert.ok(E.POLYATOMIC_IONS.length >= 35);
  assert.equal(E.DATA_VERSION, jsonDoc.meta.version);
  assert.equal(E.DATA_META.elementCount, 118);
});

test('validateElements passes and the table has 118 unique elements', () => {
  const result = E.validateElements();
  assert.deepEqual(result, { ok: true, errors: [] });
  assert.equal(E.ELEMENTS.length, 118);
  const symbols = new Set(E.ELEMENTS.map(e => e.symbol));
  const names = new Set(E.ELEMENTS.map(e => e.name));
  assert.equal(symbols.size, 118);
  assert.equal(names.size, 118);
  E.ELEMENTS.forEach((el, i) => {
    assert.equal(el.atomicNumber, i + 1);
    assert.equal(E.ELEMENT_SYMBOLS[i], el.symbol);
    assert.match(el.symbol, /^[A-Z][a-z]?$/);
    assert.ok(el.name.length > 2);
    assert.ok(el.atomicWeight > 0);
  });
  assert.equal(E.ELEMENT_SYMBOLS[0], 'H');
  assert.equal(E.ELEMENT_SYMBOLS[117], 'Og');
  assert.equal(E.ELEMENT_NAMES.Fe, 'Iron');
  assert.equal(E.ATOMIC_NUMBER.Au, 79);
  assert.equal(E.ATOMIC_WEIGHTS.O, 15.999);
  assert.equal(E.ELEMENTS_BY_Z[26].symbol, 'Fe');
  assert.equal(E.ELEMENTS_BY_SYMBOL.Hg.atomicNumber, 80);
  assert.ok(Object.isFrozen(E.ELEMENTS_BY_Z));
  assert.ok(Object.isFrozen(E.ELEMENTS_BY_SYMBOL));
});

test('atomic weights match the reference values', () => {
  const expected = { H: 1.008, C: 12.011, O: 15.999, Na: 22.99, Cl: 35.45, Ca: 40.078 };
  for (const [symbol, weight] of Object.entries(expected)) {
    assert.equal(E.atomicWeight(symbol), weight, symbol);
    assert.equal(E.atomicWeight(E.atomicNumber(symbol)), weight, symbol);
    assert.equal(E.ATOMIC_WEIGHTS[symbol], weight);
  }
  assert.equal(E.sumAtomicWeights({ H: 2, O: 1 }), 18.015);
  assert.equal(Math.round(E.sumAtomicWeights({ Na: 1, Cl: 1 }) * 100) / 100, 58.44);
  assert.equal(Math.round(E.sumAtomicWeights({ Ca: 1, C: 1, O: 3 }) * 100) / 100, 100.09);
  // Percent composition of water follows from the same weights.
  const water = E.sumAtomicWeights({ H: 2, O: 1 });
  assert.equal((E.atomicWeight('H') * 2 / water * 100).toFixed(2), '11.19');
  assert.equal((E.atomicWeight('O') * 1 / water * 100).toFixed(2), '88.81');
  const info = E.atomicWeightInfo('Na');
  assert.equal(info.kind, 'standard');
  assert.equal(info.uncertainty, 0.001);
  assert.equal(info.standard.kind, 'value');
  assert.equal(info.standard.value, 22.98976928);
  assert.equal(E.atomicWeightInfo('O').standard.kind, 'interval');
  assert.deepEqual(E.atomicWeightInfo('O').standard.interval, [15.99903, 15.99977]);
  assert.equal(E.atomicWeightInfo('Tc').kind, 'bracketed');
  assert.equal(E.atomicWeight('Tc'), 98);
  assert.equal(E.atomicWeightInfo('Tc').standard.kind, 'radioactive');
  assert.equal(E.atomicWeightInfo('Og').value, 295);
});

test('lookup by symbol, name, alias and atomic number', () => {
  assert.equal(E.getElement(8).symbol, 'O');
  assert.equal(E.getElement('8').symbol, 'O');
  assert.equal(E.getElement('O').name, 'Oxygen');
  assert.equal(E.getElement('oxygen').symbol, 'O');
  assert.equal(E.getElement('OXYGEN').symbol, 'O');
  assert.equal(E.getElement('fe').symbol, 'Fe');
  assert.equal(E.getElement('Aluminium').symbol, 'Al');
  assert.equal(E.getElement('aluminium').symbol, 'Al');
  assert.equal(E.getElement('Caesium').symbol, 'Cs');
  assert.equal(E.getElement('Sulphur').symbol, 'S');
  assert.equal(E.getElement('Iron').atomicNumber, 26);
  assert.equal(E.getElement(0), null);
  assert.equal(E.getElement(119), null);
  assert.equal(E.getElement('Xx'), null);
  assert.equal(E.getElement(''), null);
  assert.equal(E.getElement(null), null);
  assert.equal(E.byAtomicNumber(79).symbol, 'Au');
  assert.equal(E.byAtomicNumber(1.5), null);
  assert.equal(E.bySymbol('Cl').atomicNumber, 17);
  assert.equal(E.bySymbol('CL').atomicNumber, 17);
  assert.equal(E.bySymbol('Xx'), null);
  assert.equal(E.byName('mercury').symbol, 'Hg');
  assert.equal(E.byName('unknown'), null);
  assert.throws(() => E.requireElement('Xx'), /Unknown element: Xx/);
  assert.equal(E.requireElement('He').atomicNumber, 2);
  assert.equal(E.atomicNumber('Fe'), 26);
  assert.equal(E.atomicNumber('nope'), 0);
  assert.equal(E.elementName('Fe'), 'Iron');
  assert.equal(E.elementName('nope'), 'nope');
  assert.equal(E.isElement('Fe'), true);
  assert.equal(E.isElement('FE'), false);
  assert.equal(E.isElement('Xx'), false);
  assert.equal(E.isElement(26), false);
});

test('atomic weight lookups reject unknown elements and bad counts', () => {
  assert.throws(() => E.atomicWeight('Xx'), RangeError);
  assert.throws(() => E.atomicWeight(200), RangeError);
  assert.throws(() => E.sumAtomicWeights({ H: 2, Xx: 1 }), RangeError);
  assert.throws(() => E.sumAtomicWeights({ H: -1 }), RangeError);
  assert.throws(() => E.sumAtomicWeights({ H: '2' }), RangeError);
  assert.throws(() => E.sumAtomicWeights(null), TypeError);
  assert.equal(E.sumAtomicWeights({}), 0);
});

test('groups, periods, blocks and series counts', () => {
  const groupCounts = [7, 6, 2, 4, 4, 4, 4, 4, 4, 4, 4, 4, 6, 6, 6, 6, 6, 7];
  for (let g = 1; g <= 18; g++) {
    assert.equal(E.elementsInGroup(g).length, groupCounts[g - 1], `group ${g}`);
  }
  assert.deepEqual(E.elementsInGroup(1).map(e => e.symbol), ['H', 'Li', 'Na', 'K', 'Rb', 'Cs', 'Fr']);
  assert.deepEqual(E.elementsInGroup(18).map(e => e.symbol), ['He', 'Ne', 'Ar', 'Kr', 'Xe', 'Rn', 'Og']);
  assert.deepEqual(E.elementsInPeriod(1).map(e => e.symbol), ['H', 'He']);
  assert.deepEqual(E.elementsInPeriod(1).length, 2);
  assert.equal(E.elementsInPeriod(4).length, 18);
  assert.equal(E.elementsInPeriod(6).length, 32);
  assert.equal(E.elementsInPeriod(7).length, 32);
  assert.equal(E.elementsInBlock('s').length, 14);
  assert.equal(E.elementsInBlock('p').length, 36);
  assert.equal(E.elementsInBlock('d').length, 38);
  assert.equal(E.elementsInBlock('f').length, 30);
  assert.equal(E.elementsInSeries('lanthanide').length, 15);
  assert.equal(E.elementsInSeries('actinide').length, 15);
  assert.equal(E.elementsInSeries('unknown').length, 0);
  assert.ok(E.elementsByCategory('noble gas').length === 7);
  assert.ok(E.elementsByCategory('alkali metal').length === 6);
  assert.ok(E.elementsByCategory('halogen').length === 6);
  const total = E.elementsInBlock('s').length + E.elementsInBlock('p').length + E.elementsInBlock('d').length + E.elementsInBlock('f').length;
  assert.equal(total, 118);
  assert.throws(() => E.elementsInGroup(0), RangeError);
  assert.throws(() => E.elementsInGroup(19), RangeError);
  assert.throws(() => E.elementsInPeriod(8), RangeError);
  assert.throws(() => E.elementsInBlock('g'), RangeError);
  const fe = E.requireElement('Fe');
  assert.deepEqual([fe.group, fe.period, fe.block, fe.category], [8, 4, 'd', 'transition metal']);
  const u = E.requireElement('U');
  assert.deepEqual([u.group, u.period, u.block, u.series], [null, 7, 'f', 'actinide']);
  assert.equal(E.requireElement('La').series, 'lanthanide');
  assert.equal(E.requireElement('Hf').group, 4);
  assert.equal(E.requireElement('Og').category, 'noble gas');
});

test('searchElements ranks exact, prefix and substring matches', () => {
  assert.deepEqual(E.searchElements(''), []);
  assert.deepEqual(E.searchElements('   '), []);
  assert.deepEqual(E.searchElements('zzz'), []);
  assert.equal(E.searchElements('iron')[0].symbol, 'Fe');
  assert.equal(E.searchElements('fe')[0].symbol, 'Fe');
  assert.equal(E.searchElements('26')[0].symbol, 'Fe');
  assert.equal(E.searchElements('26').length, 1);
  assert.deepEqual(E.searchElements('200'), []);
  assert.equal(E.searchElements('n')[0].symbol, 'N');
  assert.deepEqual(E.searchElements('hydro').map(e => e.symbol), ['H']);
  assert.ok(E.searchElements('mer').some(e => e.symbol === 'Hg'));
  assert.ok(E.searchElements('alum').some(e => e.symbol === 'Al'));
  assert.ok(E.searchElements('caesium').some(e => e.symbol === 'Cs'));
  assert.equal(E.searchElements('a', { limit: 3 }).length, 3);
  const all = E.searchElements('a');
  assert.equal(new Set(all.map(e => e.atomicNumber)).size, all.length);
});

test('electron configurations carry exactly Z electrons and match known exceptions', () => {
  for (const el of E.ELEMENTS) {
    assert.equal(electronCount(el.electronConfigurationFull), el.atomicNumber, `${el.symbol} full`);
    assert.equal(electronCount(el.electronConfiguration), el.atomicNumber, `${el.symbol} shorthand`);
    assert.equal(el.electronConfigurationFull.startsWith(el.atomicNumber === 1 ? '1s1' : '1s2'), true, el.symbol);
  }
  const expected = {
    H: '1s1', He: '1s2', Li: '[He] 2s1', C: '[He] 2s2 2p2', O: '[He] 2s2 2p4',
    Cr: '[Ar] 3d5 4s1', Cu: '[Ar] 3d10 4s1', Nb: '[Kr] 4d4 5s1', Mo: '[Kr] 4d5 5s1',
    Ru: '[Kr] 4d7 5s1', Rh: '[Kr] 4d8 5s1', Pd: '[Kr] 4d10', Ag: '[Kr] 4d10 5s1',
    La: '[Xe] 5d1 6s2', Ce: '[Xe] 4f1 5d1 6s2', Gd: '[Xe] 4f7 5d1 6s2',
    Lu: '[Xe] 4f14 5d1 6s2', Pt: '[Xe] 4f14 5d9 6s1', Au: '[Xe] 4f14 5d10 6s1',
    Ac: '[Rn] 6d1 7s2', Th: '[Rn] 6d2 7s2', U: '[Rn] 5f3 6d1 7s2', Lr: '[Rn] 5f14 7s2 7p1',
    Og: '[Rn] 5f14 6d10 7s2 7p6',
  };
  for (const [symbol, config] of Object.entries(expected)) {
    assert.equal(E.requireElement(symbol).electronConfiguration, config, symbol);
  }
  assert.equal(E.requireElement('Cr').electronConfigurationFull, '1s2 2s2 2p6 3s2 3p6 3d5 4s1');
  assert.equal(E.requireElement('Pd').electronConfigurationFull, '1s2 2s2 2p6 3s2 3p6 3d10 4s2 4p6 4d10');
  assert.equal(E.electronConfigurationForZ(26), '1s2 2s2 2p6 3s2 3p6 3d6 4s2');
  assert.equal(E.electronConfigurationForZ(24), '1s2 2s2 2p6 3s2 3p6 3d5 4s1');
  assert.equal(E.electronConfigurationForZ(0), '');
  assert.equal(E.electronConfigurationForZ(119), '');
  assert.equal(E.valenceElectrons('H'), 1);
  assert.equal(E.valenceElectrons('He'), 2);
  assert.equal(E.valenceElectrons('Na'), 1);
  assert.equal(E.valenceElectrons('O'), 6);
  assert.equal(E.valenceElectrons('Cl'), 7);
  assert.equal(E.valenceElectrons('Ne'), 8);
  assert.equal(E.valenceElectrons('Fe'), 2);
  assert.equal(E.valenceElectrons('Xx'), 0);
  assert.equal(E.requireElement('Lr').electronConfigurationPredicted, false);
  assert.equal(E.requireElement('Og').electronConfigurationPredicted, true);
  assert.ok(E.requireElement('Lr').electronConfigurationNote);
});

test('oxidation states and common ions', () => {
  for (const el of E.ELEMENTS) {
    const ox = el.oxidationStates;
    assert.ok(Array.isArray(ox), el.symbol);
    assert.equal(new Set(ox).size, ox.length, el.symbol);
    assert.deepEqual(ox, [...ox].sort((a, b) => a - b), el.symbol);
    assert.ok(ox.every(Number.isInteger), el.symbol);
  }
  assert.ok(E.commonOxidationStates('Mn').includes(7));
  assert.ok(E.commonOxidationStates('Cr').includes(6));
  assert.ok(E.commonOxidationStates('O').includes(-2));
  assert.ok(E.commonOxidationStates('O').includes(-1));
  assert.ok(E.commonOxidationStates('O').includes(2));
  assert.deepEqual(E.commonOxidationStates('Fe'), [2, 3]);
  assert.ok(E.commonOxidationStates('Cl').includes(7));
  assert.ok(E.commonOxidationStates('Xe').includes(8));
  const fe = E.commonIons('Fe');
  assert.deepEqual(fe.map(i => i.formula), ['Fe^2+', 'Fe^3+']);
  assert.deepEqual(fe.map(i => i.charge), [2, 3]);
  assert.equal(fe[0].display, 'Fe\u00b2\u207a');
  assert.deepEqual(E.commonIons('Na')[0], { formula: 'Na^+', charge: 1, name: 'sodium ion', display: 'Na\u207a' });
  assert.equal(E.commonIons('O')[0].formula, 'O^2-');
  assert.equal(E.commonIons('O')[0].display, 'O\u00b2\u207b');
  assert.equal(E.commonIons('Cl')[0].formula, 'Cl^-');
  for (const el of E.ELEMENTS) {
    for (const ion of el.commonIons) {
      assert.ok(ion.formula.startsWith(el.symbol), ion.formula);
      const m = ion.formula.match(/\^(\d*)([+-])$/);
      assert.ok(m, ion.formula);
      const mag = m[1] ? Number(m[1]) : 1;
      assert.equal(ion.charge, m[2] === '+' ? mag : -mag, ion.formula);
      assert.ok(ion.name.length > 2);
      assert.ok(ion.display.length >= 2);
    }
  }
  // Returned arrays are copies and cannot mutate the database.
  const mn = E.commonOxidationStates('Mn');
  mn.push(99);
  assert.ok(!E.commonOxidationStates('Mn').includes(99));
  const ions = E.commonIons('Fe');
  ions[0].charge = 99;
  assert.equal(E.commonIons('Fe')[0].charge, 2);
});

test('polyatomic ion table and lookups', () => {
  assert.equal(E.POLYATOMIC_IONS.length, 38);
  const formulas = new Set(E.POLYATOMIC_IONS.map(p => p.formula));
  assert.equal(formulas.size, E.POLYATOMIC_IONS.length);
  for (const p of E.POLYATOMIC_IONS) {
    assert.notEqual(p.charge, 0);
    assert.ok(p.category === 'cation' || p.category === 'anion');
    assert.equal(p.category, p.charge > 0 ? 'cation' : 'anion');
    const total = Object.values(p.composition).reduce((a, b) => a + b, 0);
    assert.ok(total > 0, p.formula);
    assert.ok(p.display.length > 0);
    assert.equal(E.polyatomicIon(p.formula), p, p.formula);
    assert.equal(E.polyatomicIon(p.display), p, p.display);
    assert.equal(E.polyatomicIon(p.name), p, p.name);
  }
  assert.equal(E.polyatomicIon('SO4^2-').name, 'sulfate');
  assert.equal(E.polyatomicIon('SO4\u00b2\u207b').name, 'sulfate');
  assert.equal(E.polyatomicIon('sulfate').formula, 'SO4^2-');
  assert.equal(E.polyatomicIon('bicarbonate').formula, 'HCO3^-');
  assert.equal(E.polyatomicIon('hydrogen carbonate').formula, 'HCO3^-');
  assert.equal(E.polyatomicIon('acetate').formula, 'CH3COO^-');
  assert.equal(E.polyatomicIon('MnO4^-').name, 'permanganate');
  assert.equal(E.polyatomicIon('MnO4^2-').name, 'manganate');
  assert.equal(E.polyatomicIon('Cr2O7^2-').name, 'dichromate');
  assert.equal(E.polyatomicIon('NH4^+').name, 'ammonium');
  assert.equal(E.polyatomicIon('aluminate').formula, 'Al(OH)4^-');
  assert.deepEqual(E.polyatomicIon('SO4^2-').composition, { S: 1, O: 4 });
  assert.deepEqual(E.polyatomicIon('CH3COO^-').composition, { C: 2, H: 3, O: 2 });
  assert.equal(E.polyatomicIon('Xx^2+'), null);
  assert.ok(E.findPolyatomicIons('chlor').some(p => p.name === 'perchlorate'));
  assert.ok(E.findPolyatomicIons('sulf').length >= 4);
  assert.deepEqual(E.findPolyatomicIons(''), []);
});

test('periodic table layout uses the standard 18-column grid', () => {
  const layout = E.periodicTableLayout();
  assert.equal(layout.length, 118);
  const cells = new Set(layout.map(c => `${c.row},${c.column}`));
  assert.equal(cells.size, 118);
  const pos = Object.fromEntries(layout.map(c => [c.symbol, [c.column, c.row]]));
  assert.deepEqual(pos.H, [1, 1]);
  assert.deepEqual(pos.He, [18, 1]);
  assert.deepEqual(pos.Li, [1, 2]);
  assert.deepEqual(pos.B, [13, 2]);
  assert.deepEqual(pos.Ne, [18, 2]);
  assert.deepEqual(pos.Sc, [3, 4]);
  assert.deepEqual(pos.Zn, [12, 4]);
  assert.deepEqual(pos.Hf, [4, 6]);
  assert.deepEqual(pos.Rn, [18, 6]);
  assert.deepEqual(pos.La, [3, 9]);
  assert.deepEqual(pos.Lu, [17, 9]);
  assert.deepEqual(pos.Ac, [3, 10]);
  assert.deepEqual(pos.Lr, [17, 10]);
  assert.deepEqual(pos.Rf, [4, 7]);
  assert.deepEqual(pos.Og, [18, 7]);
  assert.ok(!layout.some(c => c.row === 8));
  for (const cell of layout) {
    assert.ok(cell.column >= 1 && cell.column <= 18, cell.symbol);
    assert.ok(cell.row >= 1 && cell.row <= 10 && cell.row !== 8, cell.symbol);
  }
});

test('physical properties and categories are plausible', () => {
  const states = Object.fromEntries(E.ELEMENTS.map(e => [e.symbol, e.stateAtSTP]));
  assert.equal(states.H, 'gas');
  assert.equal(states.He, 'gas');
  assert.equal(states.N, 'gas');
  assert.equal(states.O, 'gas');
  assert.equal(states.Br, 'liquid');
  assert.equal(states.Hg, 'liquid');
  assert.equal(states.Fe, 'solid');
  assert.equal(states.C, 'solid');
  assert.equal(states.Rn, 'gas');
  const liquids = E.ELEMENTS.filter(e => e.stateAtSTP === 'liquid').map(e => e.symbol);
  assert.deepEqual(liquids, ['Br', 'Hg']);
  assert.equal(E.requireElement('Fe').meltingPointK, 1811);
  assert.equal(E.requireElement('Fe').boilingPointK, 3134);
  assert.equal(E.requireElement('Fe').densityGcm3, 7.874);
  assert.equal(E.requireElement('H').meltingPointK, 13.81);
  assert.equal(E.requireElement('H').boilingPointK, 20.28);
  assert.equal(E.requireElement('Hg').meltingPointK, 234.32);
  assert.equal(E.requireElement('W').meltingPointK, 3695);
  assert.equal(E.requireElement('F').electronegativity, 3.98);
  assert.equal(E.requireElement('O').electronegativity, 3.44);
  assert.equal(E.requireElement('H').electronegativity, 2.2);
  for (const el of E.ELEMENTS) {
    for (const field of ['meltingPointK', 'boilingPointK', 'densityGcm3', 'atomicRadiusPm', 'ionizationEnergyEv', 'electronAffinityEv']) {
      const v = el[field];
      assert.ok(v === null || (typeof v === 'number' && Number.isFinite(v) && v > 0), `${el.symbol}.${field}=${v}`);
    }
    assert.ok(el.meltingPointK === null || el.meltingPointK > 0);
    assert.ok(el.statePredicted === true || el.statePredicted === false);
  }
  for (let z = 104; z <= 118; z++) {
    assert.equal(E.byAtomicNumber(z).statePredicted, true, `Z=${z}`);
    assert.equal(E.byAtomicNumber(z).electronConfigurationPredicted, true, `Z=${z}`);
  }
  assert.equal(E.requireElement('Fe').statePredicted, false);
  assert.equal(E.requireElement('Fe').discoveryYear, 'Ancient');
  assert.equal(E.requireElement('H').discoveryYear, 1766);
});

test('embedded records are deeply frozen', () => {
  assert.ok(Object.isFrozen(E.ELEMENTS));
  assert.ok(Object.isFrozen(E.ELEMENTS[0]));
  assert.ok(Object.isFrozen(E.ELEMENTS[0].commonIons));
  assert.ok(Object.isFrozen(E.ELEMENTS[0].commonIons[0]));
  assert.ok(Object.isFrozen(E.ELEMENTS[0].oxidationStates));
  assert.ok(Object.isFrozen(E.ELEMENTS[0].standardAtomicWeight));
  assert.ok(Object.isFrozen(E.ELEMENT_SYMBOLS));
  assert.ok(Object.isFrozen(E.ELEMENT_NAMES));
  assert.ok(Object.isFrozen(E.ATOMIC_WEIGHTS));
  assert.ok(Object.isFrozen(E.POLYATOMIC_IONS));
  assert.ok(Object.isFrozen(E.DATA_META));
  assert.throws(() => { E.ELEMENTS[0].name = 'Changed'; }, TypeError);
  assert.throws(() => { E.ELEMENTS.push({}); }, TypeError);
  assert.equal(E.ELEMENTS[0].name, 'Hydrogen');
});
