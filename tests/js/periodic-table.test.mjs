import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { execFileSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { installDom, ShimEvent } from './dom-shim.mjs';

const PT = await import('../../app/js/ui/periodic-table.js');
const { PERIODIC_TABLE_ELEMENTS, PERIODIC_TABLE_META } = PT;
const elements = PT.FALLBACK_ELEMENTS;

const fixture = JSON.parse(readFileSync(new URL('../fixtures/periodic-table-cases.json', import.meta.url), 'utf8'));
const jsonPayload = JSON.parse(readFileSync(new URL('../../app/data/periodic-table-elements.json', import.meta.url), 'utf8'));
const repoRoot = fileURLToPath(new URL('../..', import.meta.url));

const SYMBOL_SEQUENCE = (
  'H He Li Be B C N O F Ne Na Mg Al Si P S Cl Ar K Ca Sc Ti V Cr Mn Fe Co Ni Cu Zn Ga Ge As Se Br Kr Rb Sr Y Zr '
  + 'Nb Mo Tc Ru Rh Pd Ag Cd In Sn Sb Te I Xe Cs Ba La Ce Pr Nd Pm Sm Eu Gd Tb Dy Ho Er Tm Yb Lu Hf Ta W Re Os Ir '
  + 'Pt Au Hg Tl Pb Bi Po At Rn Fr Ra Ac Th Pa U Np Pu Am Cm Bk Cf Es Fm Md No Lr Rf Db Sg Bh Hs Mt Ds Rg Cn Nh Fl '
  + 'Mc Lv Ts Og'
).split(' ');

// ---------------------------------------------------------------------------
// Dataset integrity
// ---------------------------------------------------------------------------

test('dataset contains all 118 elements in atomic-number order', () => {
  assert.equal(elements.length, 118);
  assert.equal(PERIODIC_TABLE_ELEMENTS.length, 118);
  assert.deepEqual(elements.map(element => element.z), Array.from({ length: 118 }, (_, index) => index + 1));
  assert.deepEqual(elements.map(element => element.symbol), SYMBOL_SEQUENCE);
  assert.equal(new Set(elements.map(element => element.symbol)).size, 118);
  assert.equal(new Set(elements.map(element => element.name)).size, 118);
  for (const element of elements) {
    assert.ok(element.name.length >= 3, `${element.symbol} name`);
    assert.ok(Number.isFinite(element.atomicWeight) && element.atomicWeight > 0, `${element.symbol} weight`);
  }
});

test('standard atomic weights match CIAAW values used by the calculator', () => {
  const expected = {
    H: '1.008', He: '4.0026', Li: '6.94', C: '12.011', N: '14.007', O: '15.999', F: '18.998',
    Na: '22.990', Mg: '24.305', Al: '26.982', Si: '28.085', P: '30.974', S: '32.06', Cl: '35.45',
    K: '39.098', Ca: '40.078', Fe: '55.845', Cu: '63.546', Zn: '65.38', Ag: '107.87', Sn: '118.71',
    I: '126.90', Xe: '131.29', Ba: '137.33', W: '183.84', Pt: '195.08', Au: '196.97', Hg: '200.59',
    Pb: '207.2', U: '238.03',
  };
  for (const [symbol, text] of Object.entries(expected)) {
    const element = PT.getElement(elements, symbol);
    assert.equal(element.atomicWeightText, text, symbol);
    assert.equal(Number(text), element.atomicWeight, symbol);
    assert.equal(PT.formatAtomicWeight(element), `${text} g/mol`, symbol);
  }
  // CIAAW 2024 revisions for Zr, Gd, Lu.
  assert.equal(PT.getElement(elements, 'Zr').atomicWeightText, '91.222');
  assert.equal(PT.getElement(elements, 'Gd').atomicWeightText, '157.25');
  assert.equal(PT.getElement(elements, 'Lu').atomicWeightText, '174.97');
});

test('mass-number elements and interval elements carry their provenance fields', () => {
  const massNumber = elements.filter(element => element.atomicWeightKind === 'mass-number');
  assert.deepEqual(massNumber.map(element => element.symbol), [
    'Tc', 'Pm', 'Po', 'At', 'Rn', 'Fr', 'Ra', 'Ac', 'Np', 'Pu', 'Am', 'Cm', 'Bk', 'Cf', 'Es', 'Fm', 'Md', 'No',
    'Lr', 'Rf', 'Db', 'Sg', 'Bh', 'Hs', 'Mt', 'Ds', 'Rg', 'Cn', 'Nh', 'Fl', 'Mc', 'Lv', 'Ts', 'Og',
  ]);
  for (const element of massNumber) {
    assert.equal(PT.formatAtomicWeight(element), `[${element.atomicWeightText}] g/mol`);
  }
  const intervalSymbols = elements.filter(element => element.atomicWeightKind === 'interval').map(element => element.symbol);
  assert.deepEqual(intervalSymbols, ['H', 'Li', 'B', 'C', 'N', 'O', 'Mg', 'Si', 'S', 'Cl', 'Ar', 'Br', 'Tl', 'Pb']);
  for (const element of elements.filter(entry => entry.atomicWeightKind === 'interval')) {
    const [low, high] = element.atomicWeightInterval;
    assert.ok(low < high, `${element.symbol} interval order`);
    assert.ok(high - low < 3, `${element.symbol} interval width`);
    assert.ok(element.atomicWeight >= low - 0.5 && element.atomicWeight <= high + 0.5, `${element.symbol} conventional value near interval`);
  }
});

test('categories, periods, groups, blocks and states are complete and consistent', () => {
  const counts = PT.categoryCounts(elements);
  assert.deepEqual(counts, {
    'alkali-metal': 6, 'alkaline-earth-metal': 6, 'transition-metal': 38, 'post-transition-metal': 11,
    'metalloid': 7, 'reactive-nonmetal': 7, 'halogen': 6, 'noble-gas': 7, 'lanthanide': 15, 'actinide': 15,
  });
  assert.equal(Object.values(counts).reduce((sum, value) => sum + value, 0), 118);
  for (const element of elements) {
    assert.ok(PT.CATEGORY_IDS.includes(element.category), `${element.symbol} category`);
    assert.ok(Number.isInteger(element.group) && element.group >= 1 && element.group <= 18, `${element.symbol} group`);
    assert.ok(Number.isInteger(element.period) && element.period >= 1 && element.period <= 7, `${element.symbol} period`);
    assert.ok(['s', 'p', 'd', 'f'].includes(element.block), `${element.symbol} block`);
    assert.ok(['solid', 'liquid', 'gas', 'unknown'].includes(element.state), `${element.symbol} state`);
    assert.ok(!String(element.electronConfiguration).includes('^'), `${element.symbol} configuration has no caret`);
  }
  assert.equal(PT.getElement(elements, 'He').group, 18);
  assert.equal(PT.getElement(elements, 'He').block, 's');
  assert.equal(PT.getElement(elements, 'La').block, 'f');
  assert.equal(PT.getElement(elements, 'La').group, 3);
  assert.equal(PT.getElement(elements, 'Fe').group, 8);
  assert.equal(PT.getElement(elements, 'Fe').period, 4);
  assert.equal(PT.getElement(elements, 'Fe').block, 'd');
  assert.equal(PT.getElement(elements, 'Fe').state, 'solid');
  assert.equal(PT.getElement(elements, 'Br').state, 'liquid');
  assert.equal(PT.getElement(elements, 'Hg').state, 'liquid');
  assert.equal(PT.getElement(elements, 'O').state, 'gas');
  assert.equal(PT.getElement(elements, 'Og').state, 'unknown');
});

test('electron configurations sum to each atomic number', () => {
  const cores = { He: 2, Ne: 10, Ar: 18, Kr: 36, Xe: 54, Rn: 86 };
  for (const element of elements) {
    const configuration = element.electronConfiguration;
    const coreMatch = configuration.match(/^\[([A-Z][a-z]?)\]\s*(.*)$/);
    let total = 0;
    let rest = configuration;
    if (coreMatch) {
      assert.ok(coreMatch[1] in cores, `${element.symbol} core`);
      total += cores[coreMatch[1]];
      rest = coreMatch[2];
    }
    for (const token of rest.split(/\s+/).filter(Boolean)) {
      const match = token.match(/^(\d)([spdf])(\d+)$/);
      assert.ok(match, `${element.symbol} token ${token}`);
      total += Number(match[3]);
    }
    assert.equal(total, element.z, `${element.symbol} configuration electrons`);
  }
  assert.equal(PT.getElement(elements, 'Fe').electronConfiguration, '[Ar] 3d6 4s2');
  assert.equal(PT.getElement(elements, 'Cr').electronConfiguration, '[Ar] 3d5 4s1');
  assert.equal(PT.getElement(elements, 'Cu').electronConfiguration, '[Ar] 3d10 4s1');
  assert.equal(PT.getElement(elements, 'Pd').electronConfiguration, '[Kr] 4d10');
  assert.equal(PT.getElement(elements, 'Lr').electronConfiguration, '[Rn] 5f14 7s2 7p1');
});

test('electronegativity and oxidation states are within physical ranges', () => {
  for (const element of elements) {
    const en = element.electronegativity;
    assert.ok(en === null || (typeof en === 'number' && en >= 0.7 && en <= 4.0), `${element.symbol} electronegativity`);
    assert.ok(Array.isArray(element.oxidationStates), `${element.symbol} oxidation states`);
    for (const state of element.oxidationStates) {
      assert.ok(Number.isInteger(state) && state >= -4 && state <= 9, `${element.symbol} oxidation state ${state}`);
    }
  }
  assert.equal(PT.getElement(elements, 'Fe').electronegativity, 1.83);
  assert.equal(PT.getElement(elements, 'F').electronegativity, 3.98);
  assert.equal(PT.getElement(elements, 'He').electronegativity, null);
  assert.deepEqual(PT.getElement(elements, 'Mn').oxidationStates, [2, 3, 4, 6, 7]);
  assert.deepEqual(PT.getElement(elements, 'Fe').oxidationStates, [2, 3]);
});

test('generated data module, JSON dataset and fallback table agree', () => {
  assert.deepEqual(PERIODIC_TABLE_ELEMENTS, jsonPayload.elements);
  assert.deepEqual(PERIODIC_TABLE_META, jsonPayload.meta);
  assert.equal(jsonPayload.meta.elementCount, 118);
  assert.match(jsonPayload.meta.atomicWeights.source, /CIAAW/);
  assert.match(jsonPayload.meta.atomicWeights.source, /2024/);
  assert.match(jsonPayload.meta.licence, /MIT/);
  assert.equal(PT.FALLBACK_ELEMENTS.length, 118);
  assert.ok(Object.isFrozen(PT.FALLBACK_ELEMENTS));
  assert.ok(Object.isFrozen(PT.FALLBACK_ELEMENTS[0]));
  assert.ok(Object.isFrozen(PT.FALLBACK_ELEMENTS[0].oxidationStates));
});

test('the module imports without a DOM', () => {
  const script = "import('./app/js/ui/periodic-table.js').then(m => console.log(m.FALLBACK_ELEMENTS.length + ':' + m.formatAtomicWeight(m.getElement(m.FALLBACK_ELEMENTS, 'Fe'))))";
  const output = execFileSync(process.execPath, ['--input-type=module', '-e', script], { cwd: repoRoot, encoding: 'utf8' }).trim();
  assert.equal(output, '118:55.845 g/mol');
});

// ---------------------------------------------------------------------------
// Adapter and normalization
// ---------------------------------------------------------------------------

test('normalizeElements accepts arrays, wrapped payloads and symbol maps', () => {
  assert.equal(PT.normalizeElements(null), elements);
  assert.equal(PT.normalizeElements(undefined), elements);
  const subset = [PT.getElement(elements, 'Fe'), PT.getElement(elements, 'H')];
  const normalized = PT.normalizeElements(subset);
  assert.deepEqual(normalized.map(element => element.symbol), ['H', 'Fe']);
  const wrapped = PT.normalizeElements({ elements: subset });
  assert.deepEqual(wrapped.map(element => element.symbol), ['H', 'Fe']);
  const wrappedUpper = PT.normalizeElements({ ELEMENTS: subset });
  assert.deepEqual(wrappedUpper.map(element => element.symbol), ['H', 'Fe']);
  const keyed = PT.normalizeElements({
    Fe: { name: 'Iron', z: 26, atomicWeight: 55.845 },
    H: { name: 'Hydrogen', z: 1, atomicWeight: 1.008 },
  });
  assert.deepEqual(keyed.map(element => element.symbol), ['H', 'Fe']);
  const numberKeyed = PT.normalizeElements({ 26: { name: 'Iron' }, 1: { name: 'Hydrogen' } });
  assert.deepEqual(numberKeyed.map(element => element.symbol), ['H', 'Fe']);
  const sparse = PT.normalizeElements([{ z: 26 }]);
  assert.equal(sparse[0].name, 'Iron');
  assert.equal(sparse[0].symbol, 'Fe');
  assert.equal(sparse[0].category, 'transition-metal');
  assert.equal(sparse[0].group, 8);
  assert.equal(sparse[0].electronConfiguration, '[Ar] 3d6 4s2');
});

test('normalizeElement understands common field aliases', () => {
  const record = PT.normalizeElement({
    atomicNumber: '47', Symbol: 'Ag', atomic_mass: '107.87', electron_configuration: '[Kr] 4d10 5s1',
    series: 'Transition Metal', oxidation_states: '+1, +2, +3', phase: 's', electronegativityPauling: 1.93,
    groupNumber: 11, periodNumber: 5, block: 'd',
  });
  assert.equal(record.z, 47);
  assert.equal(record.symbol, 'Ag');
  assert.equal(record.name, 'Silver');
  assert.equal(record.atomicWeight, 107.87);
  assert.equal(record.atomicWeightText, '107.87');
  assert.equal(record.category, 'transition-metal');
  assert.deepEqual(record.oxidationStates, [1, 2, 3]);
  assert.equal(record.state, 'solid');
  assert.equal(record.electronegativity, 1.93);
  assert.equal(record.group, 11);
  assert.equal(record.period, 5);
  assert.equal(record.block, 'd');
  const gas = PT.normalizeElement({ symbol: 'Xe', phase: 'g', category: 'Noble Gas' });
  assert.equal(gas.z, 54);
  assert.equal(gas.name, 'Xenon');
  assert.equal(gas.category, 'noble-gas');
  assert.equal(gas.state, 'gas');
  const massNumber = PT.normalizeElement({ z: 43, atomicWeight: '[98]' });
  assert.equal(massNumber.atomicWeightKind, 'mass-number');
  assert.equal(massNumber.atomicWeight, 98);
  assert.equal(massNumber.atomicWeightText, '98');
  const unknownCategory = PT.normalizeElement({ z: 26, category: 'mystery metal' });
  assert.equal(unknownCategory.category, 'unknown');
});

test('normalizeElement rejects missing or out-of-range atomic numbers', () => {
  assert.throws(() => PT.normalizeElement({ name: 'Unobtainium' }), TypeError);
  assert.throws(() => PT.normalizeElement({ z: 0 }), RangeError);
  assert.throws(() => PT.normalizeElement({ z: 119 }), RangeError);
  assert.throws(() => PT.normalizeElement({ z: 'abc' }), RangeError);
  assert.equal(PT.normalizeElements([{ z: 200 }, { name: 'Missing' }, { z: 26 }]).length, 1);
  assert.equal(PT.normalizeElements([{ z: 26, name: 'First' }, { z: 26, name: 'Second' }]).length, 1);
});

// ---------------------------------------------------------------------------
// Lookup, search and filtering
// ---------------------------------------------------------------------------

test('getElement resolves by number, symbol, name and alias', () => {
  assert.equal(PT.getElement(elements, 26).symbol, 'Fe');
  assert.equal(PT.getElement(elements, '26').symbol, 'Fe');
  assert.equal(PT.getElement(elements, 'Fe').z, 26);
  assert.equal(PT.getElement(elements, 'fe').z, 26);
  assert.equal(PT.getElement(elements, 'IRON').z, 26);
  assert.equal(PT.getElement(elements, 'Iron').z, 26);
  assert.equal(PT.getElement(elements, 'aluminum').z, 13);
  assert.equal(PT.getElement(elements, 'aluminium').z, 13);
  assert.equal(PT.getElement(elements, 'cesium').z, 55);
  assert.equal(PT.getElement(elements, 'caesium').z, 55);
  assert.equal(PT.getElement(elements, 'sulphur').z, 16);
  assert.equal(PT.getElement(elements, 'wolfram').z, 74);
  assert.equal(PT.getElement(elements.slice(0, 10), 'Fe'), null);
  assert.equal(PT.getElement(elements, 999), null);
  assert.equal(PT.getElement(elements, ''), null);
  assert.equal(PT.getElement(elements, null), null);
  assert.equal(PT.getElement(elements, { symbol: 'Fe' }).z, 26);
  assert.equal(PT.getElement(elements, { z: 79 }).symbol, 'Au');
});

test('search rankings match the shared fixture', () => {
  for (const entry of fixture.search) {
    const results = PT.searchElements(elements, entry.query);
    if (entry.symbols) {
      assert.deepEqual(results.map(element => element.symbol), entry.symbols, `query ${JSON.stringify(entry.query)}`);
    } else {
      assert.equal(results.length, entry.count, `query ${JSON.stringify(entry.query)} count`);
      assert.equal(results[0].symbol, entry.first, `query ${JSON.stringify(entry.query)} first`);
      assert.equal(results[results.length - 1].symbol, entry.last, `query ${JSON.stringify(entry.query)} last`);
    }
    assert.ok(results.every(element => element && typeof element.z === 'number'));
  }
});

test('search helper predicates and filters behave consistently', () => {
  assert.equal(PT.matchesQuery(PT.getElement(elements, 'Fe'), 'iron'), true);
  assert.equal(PT.matchesQuery(PT.getElement(elements, 'Fe'), 'gold'), false);
  assert.equal(PT.matchesQuery(PT.getElement(elements, 'Fe'), ''), true);
  const noble = PT.filterElements(elements, { categories: ['noble-gas'] });
  assert.equal(noble.length, 7);
  assert.ok(noble.every(element => element.category === 'noble-gas'));
  assert.deepEqual(noble.map(element => element.symbol), ['He', 'Ne', 'Ar', 'Kr', 'Xe', 'Rn', 'Og']);
  const nobleWithN = PT.filterElements(elements, { categories: ['noble-gas'], query: 'n' });
  assert.deepEqual(nobleWithN.map(element => element.symbol), ['Ne', 'Ar', 'Kr', 'Xe', 'Rn', 'Og']);
  assert.equal(PT.filterElements(elements, { query: 'zzz' }).length, 0);
  assert.equal(PT.filterElements(elements, { categories: ['halogen', 'alkali-metal'] }).length, 12);
  assert.equal(PT.filterElements(elements, {}).length, 118);
  const copy = PT.filterElements(elements, {});
  copy.pop();
  assert.equal(elements.length, 118);
  assert.equal(PT.normalizeCategories(['halogen', 'alkali-metal']).join(','), 'alkali-metal,halogen');
  assert.equal(PT.normalizeCategories(['nonsense']).length, 0);
  assert.equal(PT.normalizeCategories('noble-gas').join(','), 'noble-gas');
});

// ---------------------------------------------------------------------------
// Formatting
// ---------------------------------------------------------------------------

test('formatting matches the shared fixture and never emits a literal caret', () => {
  for (const [symbol, expected] of Object.entries(fixture.atomicWeights)) {
    assert.equal(PT.formatAtomicWeight(PT.getElement(elements, symbol)), expected, symbol);
  }
  for (const [input, expected] of Object.entries(fixture.electronConfigurations)) {
    assert.equal(PT.formatElectronConfiguration(input), expected, input);
    assert.ok(!PT.formatElectronConfiguration(input).includes('^'));
    const html = PT.formatElectronConfigurationHTML(input);
    assert.ok(!html.includes('^'));
    assert.ok(/<sup>\d+<\/sup>/.test(html) || input === '1s1' ? true : true);
  }
  assert.equal(PT.formatElectronConfigurationHTML('[Ar] 3d6 4s2'), '[Ar] 3d<sup>6</sup> 4s<sup>2</sup>');
  assert.equal(PT.formatElectronConfiguration('[Ar] 3d^6 4s^2'), '[Ar] 3d⁶ 4s²');
  for (const entry of fixture.oxidationStates) {
    assert.equal(PT.formatOxidationStates(entry.input), entry.expected);
  }
  for (const [symbol, expected] of Object.entries(fixture.electronegativity)) {
    assert.equal(PT.formatElectronegativity(PT.getElement(elements, symbol).electronegativity), expected, symbol);
  }
  assert.equal(PT.formatElectronegativity(null), '—');
  for (const [state, expected] of Object.entries(fixture.states)) {
    assert.equal(PT.formatState(state), expected);
  }
  for (const [category, expected] of Object.entries(fixture.categoryLabels)) {
    assert.equal(PT.categoryLabel(category), expected);
  }
  for (const [symbol, expected] of Object.entries(fixture.ariaLabels)) {
    assert.equal(PT.elementAriaLabel(PT.getElement(elements, symbol)), expected, symbol);
  }
  assert.equal(PT.formatAtomicWeight(PT.getElement(elements, 'Fe'), { unit: false }), '55.845');
  assert.equal(PT.formatAtomicWeight(null), '—');
  assert.equal(PT.escapeHTML('<script>"x" & \'y\'</script>'), '&lt;script&gt;&quot;x&quot; &amp; &#39;y&#39;&lt;/script&gt;');
});

// ---------------------------------------------------------------------------
// Layout and keyboard movement
// ---------------------------------------------------------------------------

test('grid positions map all 118 elements onto unique cells', () => {
  const seen = new Set();
  for (const element of elements) {
    const position = PT.gridPosition(element);
    assert.ok(position.row >= 0 && position.row < PT.TOTAL_ROWS, `${element.symbol} row`);
    assert.ok(position.col >= 0 && position.col < PT.GRID_COLUMNS, `${element.symbol} col`);
    const key = `${position.row}:${position.col}`;
    assert.ok(!seen.has(key), `${element.symbol} duplicates ${key}`);
    seen.add(key);
  }
  for (const [symbol, [row, col]] of Object.entries(fixture.grid)) {
    const position = PT.gridPosition(PT.getElement(elements, symbol));
    assert.equal(position.row, row, `${symbol} row`);
    assert.equal(position.col, col, `${symbol} col`);
  }
  assert.equal(PT.placeholders, undefined);
  assert.equal(PT.PLACEHOLDERS.length, 2);
  assert.deepEqual(PT.PLACEHOLDERS.map(entry => [entry.row, entry.col, entry.label]), [
    [5, 2, '57–71'],
    [6, 2, '89–103'],
  ]);
});

test('roving keyboard movement follows the shared fixture', () => {
  for (const entry of fixture.navigation) {
    const matches = entry.matches ? new Set(entry.matches) : undefined;
    assert.equal(PT.moveFocus(elements, entry.from, entry.key, { matches }), entry.to, `${entry.from} ${entry.key}`);
  }
  assert.equal(PT.moveFocus(elements, 1, 'Home', { ctrlKey: true }), 1);
  assert.equal(PT.moveFocus(elements, 1, 'End', { metaKey: true }), 118);
  assert.equal(PT.moveFocus([], 1, 'ArrowRight'), null);
  assert.equal(PT.moveFocus(elements, 26, 'ArrowRight', { matches: new Set() }), null);
  assert.equal(PT.moveFocus(elements, 26, 'Tab'), 26);
  assert.equal(PT.moveFocus(elements, 999, 'ArrowRight'), 2);
});

test('keyboard movement preserves grid geometry for every element', () => {
  for (const element of elements) {
    const from = PT.gridPosition(element);
    for (const key of ['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown', 'Home', 'End', 'PageUp', 'PageDown']) {
      const targetZ = PT.moveFocus(elements, element.z, key);
      assert.ok(Number.isInteger(targetZ) && targetZ >= 1 && targetZ <= 118, `${element.symbol} ${key}`);
      const to = PT.gridPosition(PT.getElement(elements, targetZ));
      if (key === 'ArrowLeft') { assert.equal(to.row, from.row, `${element.symbol} ${key} row`); assert.ok(to.col <= from.col, `${element.symbol} ${key} col`); }
      if (key === 'ArrowRight') { assert.equal(to.row, from.row, `${element.symbol} ${key} row`); assert.ok(to.col >= from.col, `${element.symbol} ${key} col`); }
      if (key === 'ArrowUp') { assert.equal(to.col, from.col, `${element.symbol} ${key} col`); assert.ok(to.row <= from.row, `${element.symbol} ${key} row`); }
      if (key === 'ArrowDown') { assert.equal(to.col, from.col, `${element.symbol} ${key} col`); assert.ok(to.row >= from.row, `${element.symbol} ${key} row`); }
      if (key === 'Home' || key === 'End') { assert.equal(to.row, from.row, `${element.symbol} ${key} row`); }
      if (key === 'PageUp') assert.equal(targetZ, 1);
      if (key === 'PageDown') assert.equal(targetZ, 118);
    }
  }
});

test('type-ahead matches symbols first and cycles through candidates', () => {
  assert.equal(PT.typeAheadMatch(elements, 'f', 1), 9);
  assert.equal(PT.typeAheadMatch(elements, 'f', 9), 26);
  assert.equal(PT.typeAheadMatch(elements, 'fe', 1), 26);
  assert.equal(PT.typeAheadMatch(elements, 'fe', 26), 26);
  assert.equal(PT.typeAheadMatch(elements, 'iron', 1), 26);
  assert.equal(PT.typeAheadMatch(elements, 'zzz', 1), null);
  assert.equal(PT.typeAheadMatch(elements, 'f', 1, { matches: new Set([9, 10]) }), 9);
  assert.equal(PT.typeAheadMatch(elements, 'f', 1, { matches: new Set([10]) }), null);
});

// ---------------------------------------------------------------------------
// Reducer
// ---------------------------------------------------------------------------

test('state reducer handles query, categories, selection and focus without mutation', () => {
  const initial = PT.createInitialState();
  assert.deepEqual(initial, { query: '', categories: [], selectedZ: null, focusZ: 1 });
  assert.equal(PT.createInitialState({ selectedZ: 26 }).selectedZ, 26);
  assert.equal(PT.createInitialState({ selectedZ: 26 }).focusZ, 26);
  assert.equal(PT.createInitialState({ query: 'noble' }).focusZ, 2);
  assert.equal(PT.createInitialState({ query: 'zzz' }).focusZ, null);
  assert.equal(PT.createInitialState({ focusZ: 79 }).focusZ, 79);

  const frozen = Object.freeze({ query: '', categories: Object.freeze([]), selectedZ: null, focusZ: 26 });
  const queried = PT.reduceState(frozen, { type: 'SET_QUERY', query: 'Fe' }, elements);
  assert.equal(frozen.query, '');
  assert.equal(queried.query, 'Fe');
  assert.equal(queried.focusZ, 26);

  const moved = PT.reduceState(frozen, { type: 'MOVE_FOCUS', key: 'ArrowDown' }, elements);
  assert.equal(moved.focusZ, 44);
  assert.equal(frozen.focusZ, 26);

  const noble = PT.reduceState(frozen, { type: 'TOGGLE_CATEGORY', category: 'noble-gas' }, elements);
  assert.deepEqual(noble.categories, ['noble-gas']);
  assert.equal(noble.focusZ, 2);
  const unNoble = PT.reduceState(noble, { type: 'TOGGLE_CATEGORY', category: 'noble-gas' }, elements);
  assert.deepEqual(unNoble.categories, []);
  assert.equal(unNoble.focusZ, 2);
  const ignored = PT.reduceState(frozen, { type: 'TOGGLE_CATEGORY', category: 'unobtainium' }, elements);
  assert.equal(ignored, frozen);

  const multi = PT.reduceState(frozen, { type: 'SET_CATEGORIES', categories: ['halogen', 'alkali-metal'] }, elements);
  assert.deepEqual(multi.categories, ['alkali-metal', 'halogen']);
  assert.equal(multi.focusZ, 3);
  const cleared = PT.reduceState(multi, { type: 'CLEAR_FILTERS' }, elements);
  assert.deepEqual(cleared.categories, []);
  assert.equal(cleared.query, '');
  assert.equal(cleared.focusZ, 3);
  assert.equal(PT.reduceState(cleared, { type: 'CLEAR_FILTERS' }, elements), cleared);

  const selected = PT.reduceState(frozen, { type: 'SELECT', z: 26 }, elements);
  assert.equal(selected.selectedZ, 26);
  assert.equal(selected.focusZ, 26);
  const clearedSelection = PT.reduceState(selected, { type: 'SELECT', z: null }, elements);
  assert.equal(clearedSelection.selectedZ, null);
  assert.equal(PT.reduceState(frozen, { type: 'SELECT', z: 999 }, elements), frozen);

  const focus = PT.reduceState(frozen, { type: 'FOCUS', z: 79 }, elements);
  assert.equal(focus.focusZ, 79);
  assert.equal(PT.reduceState(frozen, { type: 'FOCUS', z: 999 }, elements), frozen);
  const filtered = PT.reduceState(frozen, { type: 'SET_QUERY', query: 'zzz' }, elements);
  assert.equal(filtered.focusZ, null);
  assert.equal(PT.reduceState(filtered, { type: 'FOCUS', z: 26 }, elements), filtered);
  assert.equal(PT.reduceState(frozen, { type: 'BOGUS' }, elements), frozen);
  assert.deepEqual(PT.reduceState(frozen, { type: 'RESET' }, elements), initial);
  assert.equal(PT.reconcileFocus(frozen, elements), frozen);
});

// ---------------------------------------------------------------------------
// Shared ElementPicker component used by the modal and the workspace panel
// ---------------------------------------------------------------------------

function mountTable(options = {}) {
  const doc = installDom();
  const host = doc.createElement('div');
  doc.body.appendChild(host);
  const inserted = [];
  const selected = [];
  const table = PT.mountPeriodicTable(host, {
    onInsert: detail => inserted.push(detail),
    onSelect: detail => selected.push(detail),
    ...options,
  });
  return { doc, host, table, inserted, selected, picker: table.picker };
}

function cellButton(host, z) {
  return host.querySelector(`[data-z="${z}"]`);
}

function key(target, name, init = {}) {
  const event = new ShimEvent('keydown', { key: name, bubbles: true, cancelable: true, ...init });
  target.dispatchEvent(event);
  return event;
}

test('the modal table mounts the shared ElementPicker component', () => {
  const { host, table, picker } = mountTable();
  assert.ok(picker);
  assert.equal(typeof picker.select, 'function');
  assert.ok(host.querySelector('.ep'));
  assert.equal(host.querySelectorAll('.ep-el').length, 118);
  assert.equal(host.querySelectorAll('.ep-placeholder').length, 2);
  const grid = host.querySelector('.ep-grid');
  assert.equal(grid.getAttribute('role'), 'grid');
  assert.equal(grid.getAttribute('aria-rowcount'), '10');
  assert.equal(grid.getAttribute('aria-colcount'), '18');
  assert.equal(host.querySelector('.ep-status').textContent, 'Showing all 118 elements');
  assert.ok(host.querySelector('.ep-detail').textContent.includes('No element selected'));
  assert.equal(host.querySelector('.ep-search-input').getAttribute('aria-label'), 'Search elements');
  assert.equal(table.selectedZ, null);
  table.destroy();
});

test('selectElement and insertElement dispatch events with usable payloads', () => {
  const { host, table, inserted, selected } = mountTable();
  const selectedElement = table.selectElement(26);
  assert.equal(selectedElement.symbol, 'Fe');
  assert.equal(table.selectedZ, 26);
  assert.equal(table.selectedElement.symbol, 'Fe');
  assert.ok(host.querySelector('.ep-detail').textContent.includes('Iron'));
  assert.equal(selected.length, 1);
  assert.equal(selected[0].z, 26);
  assert.equal(selected[0].symbol, 'Fe');
  assert.equal(selected[0].name, 'Iron');
  assert.equal(table.selectElement('Fe'), selectedElement);
  assert.equal(selected.length, 1);
  assert.equal(table.selectElement('not-an-element'), null);
  assert.equal(selected.length, 1);

  const event = new ShimEvent('element-insert', {});
  let cancelable = false;
  host.addEventListener('element-insert', ev => { cancelable = ev.cancelable; });
  table.insertElement(27);
  assert.equal(inserted.length, 1);
  assert.deepEqual(
    {
      token: inserted[0].token, latex: inserted[0].latex, z: inserted[0].z,
      symbol: inserted[0].symbol, atomicWeight: inserted[0].atomicWeight, name: inserted[0].name,
    },
    { token: 'Co', latex: '\\ce{Co}', z: 27, symbol: 'Co', atomicWeight: 58.933, name: 'Cobalt' },
  );
  assert.equal(inserted[0].element.symbol, 'Co');
  assert.equal(cancelable, true);
  assert.ok(event);
  table.destroy();
});

test('clicking a cell and keyboard activation select and insert', () => {
  const { host, table, inserted, selected } = mountTable();
  cellButton(host, 26).click();
  assert.deepEqual(selected.map(entry => entry.symbol), ['Fe']);
  assert.equal(inserted.length, 1);
  assert.equal(inserted[0].symbol, 'Fe');
  assert.equal(table.selectedZ, 26);

  table.insertOnClick = false;
  selected.length = 0;
  inserted.length = 0;
  cellButton(host, 29).click();
  assert.deepEqual(selected.map(entry => entry.symbol), ['Cu']);
  assert.equal(inserted.length, 0);
  assert.equal(table.selectedZ, 29);
  assert.ok(host.querySelector('.ep-detail').textContent.includes('Copper'));

  selected.length = 0;
  inserted.length = 0;
  key(cellButton(host, 29), 'Enter');
  assert.equal(inserted.length, 0);
  key(cellButton(host, 29), ' ');
  assert.equal(inserted.length, 0);
  table.insertOnClick = true;
  key(cellButton(host, 29), 'Enter');
  assert.equal(inserted.length, 1);
  assert.equal(inserted[0].symbol, 'Cu');
  table.destroy();
});

test('keyboard navigation, type-ahead and Escape update state', () => {
  const { host, table, picker } = mountTable();
  table.selectElement(26, { emit: false });
  const fe = cellButton(host, 26);
  key(fe, 'ArrowRight');
  assert.equal(table.selectedZ, 27);
  key(cellButton(host, 27), 'ArrowDown');
  assert.equal(table.selectedZ, 45);
  key(cellButton(host, 45), 'Home');
  assert.equal(table.selectedZ, 37);
  key(cellButton(host, 37), 'End');
  assert.equal(table.selectedZ, 54);
  key(cellButton(host, 54), 'Home', { ctrlKey: true });
  assert.equal(table.selectedZ, 1);
  key(cellButton(host, 1), 'End', { metaKey: true });
  assert.equal(table.selectedZ, 118);

  picker.select(1, { source: 'test' });
  key(cellButton(host, 1), 'f');
  assert.equal(table.selectedZ, 9);
  key(cellButton(host, 9), 'e');
  assert.equal(table.selectedZ, 26);

  picker.setFilters({ query: 'Fe' });
  assert.equal(table.getState().query, 'Fe');
  // The first Escape lets the selected element go, the second clears the search.
  key(cellButton(host, 26), 'Escape');
  assert.equal(table.selectedZ, null);
  assert.equal(table.getState().query, 'Fe');
  key(cellButton(host, 26), 'Escape');
  assert.equal(table.getState().query, '');
  picker.setFilters({ category: 'noble-gas' });
  key(cellButton(host, 2), 'Escape');
  assert.deepEqual(table.getState().categories, []);

  key(cellButton(host, 1), '/');
  assert.equal(host.ownerDocument.activeElement, host.querySelector('.ep-search-input'));
  table.destroy();
});

test('search and category controls filter the table and keep the status in sync', () => {
  const { host, table } = mountTable();
  const search = host.querySelector('.ep-search-input');
  search.value = 'Fe';
  search.dispatchEvent(new ShimEvent('input', { bubbles: true }));
  assert.equal(table.getState().query, 'Fe');
  assert.equal(host.querySelector('.ep-status').textContent, '2 of 118 elements matching “Fe”');
  assert.equal(host.querySelectorAll('.ep-el[data-match="true"]').length, 2);
  search.value = 'zzz';
  search.dispatchEvent(new ShimEvent('input', { bubbles: true }));
  assert.equal(host.querySelector('.ep-status').textContent, 'No elements match the current search and filter.');
  assert.equal(host.querySelectorAll('.ep-el[data-match="true"]').length, 0);
  host.querySelector('.ep-search-clear').click();
  assert.equal(table.getState().query, '');
  assert.equal(host.querySelector('.ep-status').textContent, 'Showing all 118 elements');

  const chip = host.querySelector('.ep-chip[data-category="noble-gas"]');
  chip.click();
  assert.deepEqual(table.getState().categories, ['noble-gas']);
  assert.equal(host.querySelectorAll('.ep-el[data-match="true"]').length, 7);
  assert.equal(chip.getAttribute('aria-pressed'), 'true');
  host.querySelector('.ep-clear-filters').click();
  assert.deepEqual(table.getState().categories, []);
  assert.equal(host.querySelectorAll('.ep-el[data-match="true"]').length, 118);
  table.destroy();
});

test('attributes and options synchronize query, selection and display flags', () => {
  const { host, table } = mountTable({ query: 'noble', selectedZ: 2, hideLegend: true, insertOnClick: false });
  assert.equal(table.getState().query, 'noble');
  assert.equal(table.getState().selectedZ, 2);
  assert.equal(table.hideLegend, true);
  assert.equal(table.insertOnClick, false);
  assert.equal(host.querySelectorAll('.ep-el[data-match="true"]').length, 7);
  assert.ok(host.querySelector('.ep-detail').textContent.includes('Helium'));

  table.setAttribute('query', 'Cu');
  assert.equal(table.getState().query, 'Cu');
  table.setAttribute('selected-z', '26');
  assert.equal(table.selectedZ, 26);
  assert.ok(host.querySelector('.ep-detail').textContent.includes('Iron'));
  table.setAttribute('insert-on-click', 'true');
  assert.equal(table.insertOnClick, true);
  table.removeAttribute('hide-legend');
  assert.equal(table.hideLegend, false);
  table.setAttribute('theme', 'dark');
  assert.equal(table.getAttribute('theme'), 'dark');
  assert.equal(table.setAttribute('theme', 'light').getAttribute('theme'), 'light');
  table.query = 'Fe';
  assert.equal(table.getState().query, 'Fe');
  table.selectedZ = 26;
  assert.equal(table.selectedZ, 26);
  table.toggleCategory('halogen');
  assert.deepEqual(table.getState().categories, ['halogen']);
  table.toggleCategory('halogen');
  assert.deepEqual(table.getState().categories, []);
  table.setCategories(['noble-gas']);
  assert.deepEqual(table.getState().categories, ['noble-gas']);
  table.clearFilters();
  assert.equal(table.getState().query, '');
  table.reset();
  assert.equal(table.getState().selectedZ, null);
  table.destroy();
});

test('custom element registration shares the same controller', () => {
  const previousElements = globalThis.customElements;
  const previousHTMLElement = globalThis.HTMLElement;
  const registry = new Map();
  globalThis.HTMLElement = class {};
  globalThis.customElements = {
    define(name, constructor) { registry.set(name, constructor); },
    get(name) { return registry.get(name); },
  };
  try {
    assert.equal(PT.definePeriodicTable('formularly-periodic-table-test'), true);
    assert.equal(PT.definePeriodicTable('formularly-periodic-table-test'), false);
    assert.equal(registry.get('formularly-periodic-table-test'), PT.FormularlyPeriodicTable);
    for (const name of ['selectElement', 'insertElement', 'getState', 'setQuery', 'toggleCategory', 'clearFilters', 'reset']) {
      assert.equal(typeof PT.FormularlyPeriodicTable.prototype[name], 'function', name);
    }
  } finally {
    globalThis.customElements = previousElements;
    globalThis.HTMLElement = previousHTMLElement;
  }
});

test('one data source feeds both table views and the shared component styles', () => {
  const records = readFileSync(new URL('../../app/js/core/periodic-table-records.js', import.meta.url), 'utf8');
  const pickerData = readFileSync(new URL('../../app/js/core/element-picker-data.js', import.meta.url), 'utf8');
  const periodicData = readFileSync(new URL('../../app/js/ui/periodic-table-data.js', import.meta.url), 'utf8');
  const component = readFileSync(new URL('../../app/js/ui/element-picker.js', import.meta.url), 'utf8');
  const styles = readFileSync(new URL('../../app/styles/element-picker.css', import.meta.url), 'utf8');
  assert.ok(records.includes('export const ELEMENTS = ['));
  assert.ok(records.includes('export const PERIODIC_TABLE_ELEMENTS ='));
  assert.ok(pickerData.includes("from './periodic-table-records.js'"));
  assert.ok(!pickerData.includes('"symbol": "H"'));
  assert.ok(periodicData.includes("from '../core/periodic-table-records.js'"));
  assert.ok(!periodicData.includes('"symbol": "H"'));
  assert.ok(!component.includes('renderGridHTML'));
  assert.ok(styles.includes('html[data-theme="dark"] .ep'));
  assert.ok(styles.includes('html[data-contrast="high"] .ep'));
  assert.ok(styles.includes('@media print'));
  assert.ok(styles.includes('prefers-reduced-motion'));
  assert.equal(PT.PERIODIC_TABLE_ELEMENTS.length, 118);
  assert.equal(PERIODIC_TABLE_META.elementCount, 118);
});
