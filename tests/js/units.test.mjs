import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';

import {
  Rational, UnitError, Unit, Quantity, formatNumber, formatRational,
  parseUnit, formatUnit, parseQuantity, quantity, formatQuantity,
  convert, convertValue, convertExact, parseQuery, convertUnitsTool, convertUnitsSafe,
  lookupUnit, listUnits, dimensionLabel, DIMS_NAMES, UNITS, PREFIXES,
} from '../../app/js/core/units.js';
import {
  getConstant, hasConstant, constantQuantity, constantValue, listConstants,
  constantsByCategory, searchConstants, formatConstant,
  PHYSICAL_CONSTANTS, CODATA_EDITIONS, CODATA_SOURCE,
} from '../../app/js/core/constants.js';
import * as index from '../../app/js/core/index.js';

const fixtureCandidates = ['./parity-fixtures.json', '../parity-fixtures.json', '../../parity-fixtures.json', '../tests/parity-fixtures.json', '../../tests/parity-fixtures.json'];
const fixtureUrl = fixtureCandidates.map(rel => new URL(rel, import.meta.url)).find(url => fs.existsSync(url));
if (!fixtureUrl) throw new Error('parity-fixtures.json not found next to the test suite');
const fixtures = JSON.parse(fs.readFileSync(fixtureUrl, 'utf8'));
const close = (actual, expected, eps = 1e-12) => {
  const scale = Math.max(1, Math.abs(expected));
  assert.ok(Math.abs(actual - expected) <= eps * scale, `${actual} != ${expected}`);
};

test('rational arithmetic is exact', () => {
  assert.equal(Rational.from('0.1').add('0.2').toString(), '3/10');
  assert.equal(Rational.from('0.1').add('0.2').toDecimal(), '0.3');
  assert.equal(Rational.from('1/3').add('1/6').toString(), '1/2');
  assert.equal(Rational.from(0.1).add(0.2).toString(), '3/10');
  assert.equal(Rational.from('1e-3').toString(), '1/1000');
  assert.equal(Rational.from('-2.5e2').toString(), '-250');
  assert.equal(Rational.from('.5').toString(), '1/2');
  assert.equal(Rational.from('5.').toString(), '5');
  assert.equal(Rational.from('6/8').toString(), '3/4');
  assert.equal(Rational.from('1.602176634e-19').toString(), '801088317/5000000000000000000000000000');
  assert.throws(() => Rational.from('abc'), UnitError);
  assert.throws(() => Rational.from('1/0'), UnitError);
  assert.throws(() => new Rational(1n, 0n), UnitError);
});

test('rational operations, comparison and powers', () => {
  const a = Rational.from('3/4');
  const b = Rational.from('2/3');
  assert.equal(a.add(b).toString(), '17/12');
  assert.equal(a.sub(b).toString(), '1/12');
  assert.equal(a.mul(b).toString(), '1/2');
  assert.equal(a.div(b).toString(), '9/8');
  assert.equal(a.inv().toString(), '4/3');
  assert.equal(a.neg().toString(), '-3/4');
  assert.equal(a.abs().toString(), '3/4');
  assert.equal(a.compare(b), 1);
  assert.equal(b.compare(a), -1);
  assert.equal(a.compare('3/4'), 0);
  assert.equal(a.equals('0.75'), true);
  assert.equal(Rational.from(2).pow(10).toString(), '1024');
  assert.equal(Rational.from(2).pow(-2).toString(), '1/4');
  assert.equal(Rational.from('9/16').sqrtExact().toString(), '3/4');
  assert.equal(Rational.from('2').sqrtExact(), null);
  assert.equal(Rational.from('27').nthRootExact(3).toString(), '3');
  assert.equal(Rational.from('-8').nthRootExact(3).toString(), '-2');
  assert.equal(Rational.from('16').nthRootExact(4).toString(), '2');
  assert.equal(Rational.from('2').nthRootExact(4), null);
  assert.equal(Rational.from('7').mod(3).toString(), '1');
  assert.equal(Rational.from('-7').mod(3).toString(), '2');
  assert.equal(Rational.from('7/2').floor().toString(), '3');
  assert.equal(Rational.from('-7/2').floor().toString(), '-4');
  assert.equal(Rational.from('7/2').ceil().toString(), '4');
  assert.equal(Rational.from('-7/2').ceil().toString(), '-3');
  assert.equal(Rational.from('7/2').round('half-up').toString(), '4');
  assert.equal(Rational.from('5/2').round('half-even').toString(), '2');
  assert.equal(Rational.from('1/3').isTerminatingDecimal(), false);
  assert.equal(Rational.from('1/8').isTerminatingDecimal(), true);
  assert.equal(Rational.from('1/8').toExactDecimalString(), '0.125');
  assert.equal(Rational.from('3/2').toExactDecimalString(), '1.5');
  assert.equal(Rational.from('1/3').toExactDecimalString(), null);
  assert.equal(Rational.from('1/3').toNumber(), 1 / 3);
  assert.equal(Rational.from('123456789012345678901234567890').toNumber(), 1.2345678901234568e29);
  assert.throws(() => Rational.from(1).div(0), UnitError);
  assert.throws(() => Rational.from('1/2').pow(0.5), UnitError);
});

test('number formatting covers normal, scientific, engineering and rounding', () => {
  for (const c of fixtures.formats) {
    assert.equal(formatNumber(c.value, c.options), c.expected, `${c.value} ${JSON.stringify(c.options)}`);
  }
  assert.equal(formatNumber('1/3', { sigfigs: 3, format: 'scientific' }), '3.33e-1');
  assert.equal(formatNumber('1/3', { sigfigs: 3, format: 'scientific', notation: 'E' }), '3.33E-1');
  assert.equal(formatNumber('1/3', { sigfigs: 3, format: 'scientific', notation: '×10^', unicodeExponent: false }), '3.33×10^-1');
  assert.equal(formatNumber('1234', { sigfigs: 4, format: 'scientific', notation: '×10^' }), '1.234×10³');
  assert.equal(formatNumber('1/3', { sigfigs: 4, rounding: 'floor' }), '0.3333');
  assert.equal(formatNumber('-1/3', { sigfigs: 4, rounding: 'floor' }), '-0.3334');
  assert.equal(formatNumber('-1/3', { sigfigs: 4, rounding: 'ceiling' }), '-0.3333');
  assert.equal(formatRational('3/4'), '3/4');
  assert.equal(formatRational('4'), '4');
  assert.throws(() => formatNumber(1, { sigfigs: 0 }), UnitError);
  assert.throws(() => formatNumber(1, { format: 'wat' }), UnitError);
  assert.throws(() => formatNumber(1, { rounding: 'wat' }), UnitError);
});

test('unit expressions parse symbols, words, prefixes and operators', () => {
  const cases = [
    ['m', 'm', '1', { L: 1 }],
    ['km', 'km', '1000', { L: 1 }],
    ['kilometers', 'km', '1000', { L: 1 }],
    ['µm', 'µm', '1/1000000', { L: 1 }],
    ['um', 'um', '1/1000000', { L: 1 }],
    ['mm', 'mm', '1/1000', { L: 1 }],
    ['Mm', 'Mm', '1000000', { L: 1 }],
    ['kg', 'kg', '1', { M: 1 }],
    ['mg', 'mg', '1/1000000', { M: 1 }],
    ['km/h', 'km/h', '5/18', { L: 1, T: -1 }],
    ['m/s^2', 'm/s²', '1', { L: 1, T: -2 }],
    ['m s^-2', 'm/s²', '1', { L: 1, T: -2 }],
    ['kg·m/s²', 'kg·m/s²', '1', { L: 1, M: 1, T: -2 }],
    ['kg m / s^2', 'kg·m/s²', '1', { L: 1, M: 1, T: -2 }],
    ['N·m', 'N·m', '1', { L: 2, M: 1, T: -2 }],
    ['J mol^-1 K^-1', 'J/(mol·K)', '1', { L: 2, M: 1, N: -1, T: -2, Θ: -1 }],
    ['m^(1/2)', 'm^(1/2)', '1', { L: '1/2' }],
    ['m^0.5', 'm^(1/2)', '1', { L: '1/2' }],
    ['cm²', 'cm²', '1/10000', { L: 2 }],
    ['square meter', 'm²', '1', { L: 2 }],
    ['cubic centimeter', 'cm³', '1/1000000', { L: 3 }],
    ['1/s', '1/s', '1', { T: -1 }],
    ['nautical mile per hour', 'nmi/h', '463/900', { L: 1, T: -1 }],
    ['kWh', 'kWh', '3600000', { L: 2, M: 1, T: -2 }],
    ['Wh', 'Wh', '3600', { L: 2, M: 1, T: -2 }],
    ['kilowatt-hour', 'kWh', '3600000', { L: 2, M: 1, T: -2 }],
    ['MWh', 'MWh', '3600000000', { L: 2, M: 1, T: -2 }],
    ['MeV', 'MeV', '801088317/5000000000000000000000', { L: 2, M: 1, T: -2 }],
    ['mM', 'mM', '1', { L: -3, N: 1 }],
    ['µM', 'µM', '1/1000', { L: -3, N: 1 }],
    ['MiB', 'MiB', '8388608', { B: 1 }],
    ['KiB', 'KiB', '8192', { B: 1 }],
    ['kB', 'kB', '8000', { B: 1 }],
    ['GB', 'GB', '8000000000', { B: 1 }],
    ['GiB', 'GiB', '8589934592', { B: 1 }],
    ['°C', '°C', '1', { Θ: 1 }],
    ['C', 'C', '1', { I: 1, T: 1 }],
    ['F', 'F', '1', { I: 2, L: -2, M: -1, T: 4 }],
    ['°F', '°F', '5/9', { Θ: 1 }],
    ["'", 'ft', '381/1250', { L: 1 }],
    ['′', 'arcmin', 'π/10800', { A: 1 }],
  ];
  for (const [text, display, factor, dims] of cases) {
    const u = parseUnit(text);
    if (factor === 'π/10800') {
      assert.equal(u.exactFactor, false);
      close(u.factor.toNumber(), Math.PI / 10800, 1e-15);
    } else {
      assert.equal(u.factor.toString(), factor, text);
    }
    assert.equal(formatUnit(u), display, text);
    assert.deepEqual(u.dims, dims, text);
  }
  assert.equal(formatUnit(parseUnit('m/s^2'), { unicode: false }), 'm/s^2');
  assert.equal(parseUnit('kg m^2 / (s^3 A)').dims.I, -1);
  assert.equal(parseUnit('m^2/s^2').dims.L, 2);
  assert.equal(formatUnit(parseUnit('m^2/s^2')), 'm²/s²');
  assert.equal(parseUnit('PiB').symbol, 'PiB');
  assert.equal(parseUnit('kb').symbol, 'kb');
  assert.equal(parseUnit('EiB').factor.toString(), '9223372036854775808');
  assert.equal(parseUnit('YiB').factor.toString(), '9671406556917033397649408');
  assert.equal(parseUnit('R').symbol, '°R');
  assert.equal(formatUnit(parseUnit('J mol^-1 K^-1'), { unicode: false }), 'J/(mol*K)');
  assert.equal(parseUnit('').factor.toString(), '1');
  assert.equal(parseUnit('').isDimensionless(), true);
  assert.equal(parseUnit('one').isDimensionless(), true);
  assert.equal(parseUnit('percent'), UNITS.get('%'));
  assert.equal(parseUnit('°C').kind, 'temp');
  assert.equal(parseUnit('°C').offset.toString(), '5463/20');
  assert.equal(parseUnit('Δ°C').kind, 'tempDiff');
  assert.equal(parseUnit('K').kind, 'temp');
  assert.equal(parseUnit('mK').factor.toString(), '1/1000');
});

test('unit parser rejects bad input with clear errors', () => {
  assert.throws(() => parseUnit('furlongs'), (e) => e instanceof UnitError && e.code === 'UNKNOWN_UNIT' && /furlongs/.test(e.message));
  assert.throws(() => parseUnit('m//s'), (e) => e instanceof UnitError && e.code === 'UNIT_SYNTAX');
  assert.throws(() => parseUnit('(m'), (e) => e instanceof UnitError && e.code === 'UNIT_SYNTAX');
  assert.throws(() => parseUnit('m^'), (e) => e instanceof UnitError && e.code === 'UNIT_SYNTAX');
  assert.throws(() => parseUnit('2 m'), (e) => e instanceof UnitError && e.code === 'UNIT_SYNTAX');
  assert.throws(() => parseUnit('°C/s'), (e) => e instanceof UnitError && e.code === 'AFFINE_TEMPERATURE');
  assert.throws(() => parseUnit('m @ s'), (e) => e instanceof UnitError);
  assert.equal(lookupUnit('nope'), null);
  assert.equal(lookupUnit('km').symbol, 'km');
});

test('conversion queries match the shared parity fixtures', () => {
  for (const c of fixtures.conversions) {
    const r = parseQuery(c.query);
    assert.equal(r.exact, c.exact, c.query);
    close(r.result, c.result, 1e-12);
    assert.equal(r.formatted, c.formatted, c.query);
    assert.equal(r.ok, true);
    assert.equal(r.steps.length, 3);
    assert.ok(r.dimension_label.length > 0);
  }
});

test('exact conversions match the shared parity fixtures', () => {
  for (const c of fixtures.exact_conversions) {
    const r = convert(c.value, c.from, c.to);
    assert.equal(r.exact, c.exact, `${c.value} ${c.from} -> ${c.to}`);
    close(r.result, c.result, 1e-12);
  }
  assert.equal(convertExact('1', 'in', 'cm').toString(), '127/50');
  assert.equal(convertValue('1', 'kWh', 'J'), 3600000);
});

test('parseQuery handles phrasing variants and errors', () => {
  assert.equal(parseQuery('convert 5 kg to lb').exact, '500000000/45359237');
  assert.equal(parseQuery('what is 1 day in hours').result, 24);
  assert.equal(parseQuery('5 m/s = km/h').result, 18);
  assert.equal(parseQuery('1 in to cm').result, 2.54);
  assert.equal(parseQuery('1 in in cm').result, 2.54);
  assert.equal(parseQuery('how many cm in 5 m').result, 500);
  assert.equal(parseQuery('km to m', 5).result, 5000);
  assert.equal(parseQuery('72 °F in °C').result, 22.22222222222222);
  assert.throws(() => parseQuery('1 m to s'), (e) => e instanceof UnitError && e.code === 'INCOMPATIBLE_DIMENSIONS');
  assert.throws(() => parseQuery('hello world'), (e) => e instanceof UnitError && e.code === 'QUERY_SYNTAX');
  assert.throws(() => parseQuery(''), UnitError);
  const converted = convertUnitsTool({ value: 100, from_unit: '°C', to_unit: '°F' });
  assert.equal(converted.result, 212);
  assert.equal(convertUnitsTool({ query: '1 eV to J' }).result, 1.602176634e-19);
  assert.throws(() => convertUnitsTool({}), UnitError);
});

test('quantity arithmetic is exact and dimensionally checked', () => {
  const add = quantity('0.1 m').add(quantity('0.2 m'));
  assert.equal(add.value.toString(), '3/10');
  assert.equal(add.format(), '0.3 m');
  assert.equal(quantity('1/3 m').add(quantity('1/6 m')).format({ fraction: true }), '1/2 m');
  assert.equal(quantity('2 m').add(quantity('30 cm')).format(), '2.3 m');
  assert.equal(quantity('1 km').add(quantity('500 m')).format(), '1.5 km');
  assert.equal(quantity('500 m').add(quantity('1 km')).format(), '1500 m');
  assert.equal(quantity('5 m').sub(quantity('200 cm')).format(), '3 m');
  assert.equal(quantity(2, 'm').mul(quantity(3, 'm')).format(), '6 m²');
  assert.equal(quantity(2, 'm').mul(quantity(3, 'm')).format({ unicode: false }), '6 m^2');
  assert.equal(quantity(5, 'm').div(quantity(2, 's')).format(), '2.5 m/s');
  assert.equal(quantity(5, 'm').div(quantity(2, 's')).format({ fraction: true }), '5/2 m/s');
  assert.equal(quantity(2, 'm').pow(3).format(), '8 m³');
  assert.equal(quantity(9, 'm^2').sqrt().format(), '3 m');
  assert.equal(quantity(27, 'm^3').cbrt().format(), '3 m');
  assert.equal(quantity(1, 'km').div(quantity(500, 'm')).format(), '2');
  assert.equal(quantity(1, 'km').div(quantity(500, 'm')).isDimensionless, true);
  assert.equal(quantity(50, '%').mul(200).format(), '100');
  assert.equal(quantity(200).mul(quantity(50, '%')).format(), '100');
  assert.equal(quantity(1, 'N').mul(quantity(1, 'm')).to('J').format(), '1 J');
  assert.equal(quantity(5, 'kg m/s^2').simplify().format(), '5 N');
  assert.equal(quantity(1, 'J').div(quantity(1, 's')).simplify().format(), '1 W');
  assert.equal(quantity(1, 'V').mul(quantity(1, 'A')).simplify().format(), '1 W');
  assert.equal(quantity(2, 'km').mul(quantity(3, 'm')).to('m^2').format(), '6000 m²');
  assert.equal(quantity('9.81 m/s^2').toBase().format(), '9.81 m/s²');
  assert.equal(quantity('60 mph').toBase().format(), '26.8224 m/s');
  assert.equal(quantity('50 %').toBase().format(), '0.5');
  assert.equal(quantity('3/2 m').format({ fraction: true }), '3/2 m');
  assert.equal(quantity('3/2 m').format({ mixed: true }), '1 1/2 m');
  assert.equal(quantity('5 m').to('cm').format(), '500 cm');
  assert.equal(quantity('5 m').to('ft').format(), '16.4041994751 ft');
  assert.equal(quantity(2, 'm').sqrt().isApproximate, true);
  assert.equal(quantity(4, 'm').sqrt().isApproximate, false);
  assert.equal(quantity(9, 'm^2').sqrt().isApproximate, false);
  assert.throws(() => quantity('1 m').add(quantity('1 s')), (e) => e instanceof UnitError && e.code === 'INCOMPATIBLE_DIMENSIONS');
  assert.throws(() => quantity('1 m').sub(quantity('1 s')), UnitError);
  assert.throws(() => quantity('1 m').compare(quantity('1 s')), UnitError);
  assert.throws(() => quantity('1 m').div(quantity('0 s')), (e) => e instanceof UnitError && e.code === 'DIV_ZERO');
  assert.throws(() => quantity('-4 m^2').sqrt(), (e) => e instanceof UnitError && e.code === 'DOMAIN');
  assert.equal(quantity('1 m').equals(quantity('100 cm')), true);
  assert.equal(quantity('1 m').approxEquals(quantity('100.0000001 cm'), 1e-6), true);
  assert.equal(quantity('1 m').equals(quantity('1 s')), false);
  const n = quantity(5, 'm').neg();
  assert.equal(n.format(), '-5 m');
  assert.equal(n.abs().format(), '5 m');
});

test('temperature arithmetic and conversions follow affine rules', () => {
  assert.equal(quantity(100, '°C').to('°F').format(), '212 °F');
  assert.equal(quantity(-40, '°C').to('°F').format(), '-40 °F');
  assert.equal(quantity(0, 'K').to('°C').format(), '-273.15 °C');
  assert.equal(quantity(32, '°F').to('K').format(), '273.15 K');
  assert.equal(quantity(300, 'K').to('°C').format(), '26.85 °C');
  assert.equal(quantity(100, '°C').sub(quantity(20, '°C')).format(), '80 ΔK');
  assert.equal(quantity(100, '°C').sub(quantity(20, '°C')).to('Δ°F').format(), '144 Δ°F');
  assert.equal(quantity(100, '°C').add(quantity(10, 'Δ°C')).format(), '110 °C');
  assert.equal(quantity(100, '°C').add(quantity(18, 'Δ°F')).format(), '110 °C');
  assert.equal(quantity(100, '°C').add(quantity(10, 'K')).format(), '110 °C');
  assert.equal(quantity(100, '°C').sub(quantity(10, 'Δ°C')).format(), '90 °C');
  assert.equal(quantity(100, '°C').sub(quantity(10, 'K')).format(), '90 °C');
  assert.equal(quantity(100, '°C').add(quantity(10, 'K')).sub(quantity(10, 'K')).format(), '100 °C');
  assert.equal(quantity(300, 'K').sub(quantity(20, '°C')).format(), '6.85 ΔK');
  assert.equal(quantity(300, 'K').add(quantity(10, 'K')).format(), '310 K');
  assert.equal(quantity(300, 'K').sub(quantity(10, 'K')).format(), '290 K');
  assert.equal(quantity(212, '°F').sub(quantity(100, '°C')).format(), '0 ΔK');
  assert.equal(quantity(10, 'Δ°C').to('K').format(), '10 K');
  assert.equal(quantity(18, 'Δ°F').to('Δ°C').format(), '10 Δ°C');
  assert.equal(quantity(100, '°C').toBase().format(), '373.15 K');
  assert.throws(() => quantity(100, '°C').add(quantity(20, '°C')), (e) => e instanceof UnitError && e.code === 'AFFINE_TEMPERATURE');
  assert.throws(() => quantity(20, '°C').mul(2), (e) => e instanceof UnitError && e.code === 'AFFINE_TEMPERATURE');
  assert.throws(() => quantity(100, '°C').to('Δ°C'), (e) => e instanceof UnitError && e.code === 'TEMPERATURE_KIND');
  assert.throws(() => quantity(10, 'Δ°C').to('°C'), (e) => e instanceof UnitError && e.code === 'TEMPERATURE_KIND');
  assert.throws(() => quantity(100, '°C').to('m'), (e) => e instanceof UnitError && e.code === 'INCOMPATIBLE_DIMENSIONS');
});

test('quantity parsing, formatting and JSON round-trip', () => {
  assert.equal(parseQuantity('9.81 m/s^2').format(), '9.81 m/s²');
  assert.equal(parseQuantity('-40 °C').format(), '-40 °C');
  assert.equal(parseQuantity('−40 °C').format(), '-40 °C');
  assert.equal(parseQuery('−40 °C to °F').result, -40);
  assert.equal(parseQuantity('1/2 in').to('mm').format(), '12.7 mm');
  assert.equal(parseQuantity('3 1/2 ft').to('in').format(), '42 in');
  assert.equal(parseQuantity('5').format(), '5');
  assert.equal(parseQuantity('1e3 m').format(), '1000 m');
  assert.equal(formatQuantity('2.5 kg'), '2.5 kg');
  assert.equal(quantity(50, '%').format(), '50%');
  assert.equal(quantity(30, '°').format(), '30°');
  assert.equal(quantity(30, '°C').format({ space: false }), '30°C');
  assert.equal(quantity(1, 'm').format({ unit: false }), '1');
  const q = quantity('5/2 m/s');
  const round = Quantity.fromJSON(JSON.parse(JSON.stringify(q)));
  assert.equal(round.format({ fraction: true }), '5/2 m/s');
  assert.equal(round.value.equals(q.value), true);
  assert.throws(() => parseQuantity('m/s'), (e) => e instanceof UnitError && e.code === 'QUANTITY_SYNTAX');
  assert.throws(() => parseQuantity(''), UnitError);
  assert.equal(new Quantity('3/2 m').format({ fraction: true }), '3/2 m');
});

test('registry and helpers are complete and consistent', () => {
  const defs = listUnits();
  assert.ok(defs.length >= 120, `units: ${defs.length}`);
  for (const d of defs) {
    assert.ok(UNITS.get(d.symbol), d.symbol);
    assert.equal(d.kind === 'temp' || d.kind === 'tempDiff' || d.kind === 'linear', true);
  }
  assert.ok(PREFIXES.some(p => p.symbol === 'µ' && p.factor.toString() === '1/1000000'));
  assert.ok(PREFIXES.some(p => p.symbol === 'Qi' || p.symbol === 'Q'));
  assert.equal(DIMS_NAMES.L, 'length');
  assert.equal(dimensionLabel({ L: 1, T: -1 }), 'length · time^-1');
  assert.equal(dimensionLabel({}), 'dimensionless');
  assert.equal(dimensionLabel({ L: '1/2' }), 'length^1/2');
  assert.equal(formatUnit(parseUnit('kg m^2 s^-2')), 'kg·m²/s²');
  assert.equal(formatUnit(parseUnit('kg m^2 s^-2'), { unicode: false }), 'kg*m^2/s^2');
  // Source stays free of dynamic code evaluation.
  for (const file of ['units.js', 'constants.js', 'codata-data.js', 'index.js']) {
    const source = fs.readFileSync(new URL(`../../app/js/core/${file}`, import.meta.url), 'utf8');
    assert.equal(/\beval\s*\(|new\s+Function\b/.test(source), false, file);
  }
});

test('physical constants match CODATA fixtures for both editions', () => {
  assert.deepEqual([...CODATA_EDITIONS], ['2018', '2022']);
  assert.ok(CODATA_SOURCE.url.includes('physics.nist.gov'));
  assert.equal(listConstants().length, 80);
  for (const c of fixtures.constants) {
    for (const edition of ['2018', '2022']) {
      const r = getConstant(c.id, { edition });
      assert.equal(r.valueString, edition === '2018' ? c.value2018 : c.value2022, `${c.id} ${edition}`);
      assert.equal(r.exact, edition === '2018' ? c.exact2018 : c.exact2022, `${c.id} ${edition}`);
      assert.equal(r.uncertaintyString, edition === '2018' ? c.uncertainty2018 : c.uncertainty2022, `${c.id} ${edition}`);
      assert.equal(r.unit, c.unit, c.id);
      assert.equal(r.edition, edition);
      assert.equal(r.source, `CODATA ${edition}`);
    }
  }
  // Every constant unit parses and yields a usable quantity.
  for (const edition of ['2018', '2022']) {
    for (const r of listConstants({ edition })) {
      assert.ok(r.unitObject instanceof Unit, r.id);
      assert.equal(r.quantity.value.equals(r.value), true, r.id);
    }
  }
});

test('constant lookup, search, categories and formatting', () => {
  assert.equal(getConstant('c').id, 'speed_of_light');
  assert.equal(getConstant('speed of light').id, 'speed_of_light');
  assert.equal(getConstant('speed_of_light').id, 'speed_of_light');
  assert.equal(getConstant('h').id, 'planck_constant');
  assert.equal(getConstant('ħ').id, 'reduced_planck_constant');
  assert.equal(getConstant('hbar').id, 'reduced_planck_constant');
  assert.equal(getConstant('N_A').id, 'avogadro_constant');
  assert.equal(getConstant('NA').id, 'avogadro_constant');
  assert.equal(getConstant('k_B').id, 'boltzmann_constant');
  assert.equal(getConstant('kB').id, 'boltzmann_constant');
  assert.equal(getConstant('epsilon0').id, 'vacuum_permittivity');
  assert.equal(getConstant('ε₀').id, 'vacuum_permittivity');
  assert.equal(getConstant('mu0').id, 'vacuum_permeability');
  assert.equal(getConstant('m_e').id, 'electron_mass');
  assert.equal(getConstant('M_e').id, 'electron_molar_mass');
  assert.equal(getConstant('planck').id, 'planck_constant');
  assert.equal(getConstant('alpha', { edition: '2018' }).valueString, '7.2973525693e-3');
  assert.equal(getConstant('alpha', { edition: '2022' }).valueString, '7.2973525643e-3');
  assert.equal(hasConstant('c'), true);
  assert.equal(hasConstant('nonsense_constant'), false);
  assert.throws(() => getConstant('nonsense_constant'), (e) => e instanceof UnitError && e.code === 'UNKNOWN_CONSTANT');
  assert.throws(() => getConstant('c', { edition: '1998' }), (e) => e instanceof UnitError && e.code === 'CODATA_EDITION');
  const hits = searchConstants('planck').map(r => r.id);
  assert.ok(hits.includes('planck_constant') && hits.includes('planck_length') && hits.includes('reduced_planck_constant'));
  assert.equal(searchConstants('').length, 80);
  const atomic = constantsByCategory('atomic');
  assert.ok(atomic.length > 10 && atomic.every(r => r.category === 'atomic'));
  assert.equal(formatConstant('c'), '299792458 m s^-1');
  assert.equal(formatConstant('G', { uncertainty: true }), '6.6743e-11 ± 1.5e-15 m^3 kg^-1 s^-2');
  assert.equal(formatConstant('e'), '1.602176634e-19 C');
  assert.equal(getConstant('c').value.toExactDecimalString(), '299792458');
  assert.equal(getConstant('G').exact, false);
  assert.ok(Math.abs(getConstant('G').uncertainty.toNumber() - 1.5e-15) < 1e-27);
  assert.equal(getConstant('zero_celsius').value.toString(), '5463/20');
});

test('constants satisfy defining relations exactly or to stored precision', () => {
  const c = getConstant('speed_of_light').value;
  const h = getConstant('planck_constant').value;
  const e = getConstant('elementary_charge').value;
  const kB = getConstant('boltzmann_constant').value;
  const NA = getConstant('avogadro_constant').value;
  assert.equal(NA.mul(kB).equals(getConstant('molar_gas_constant').value), true);
  assert.equal(NA.mul(e).equals(getConstant('faraday_constant').value), true);
  assert.equal(e.equals(getConstant('electron_volt').value), true);
  // hbar = h / (2 pi) to the 40 significant digits stored.
  const hbar = getConstant('reduced_planck_constant').value;
  close(hbar.div(h.div(2).div(Rational.from('3.141592653589793238462643383279502884197169399375105820974944'))).toNumber(), 1, 1e-35);
  // hc / kB = second radiation constant.
  const c2 = h.mul(c).div(kB);
  close(c2.div(getConstant('second_radiation_constant').value).toNumber(), 1, 1e-35);
  // Conductance quantum = 2 e^2 / h.
  close(Rational.from(2).mul(e).mul(e).div(h).div(getConstant('conductance_quantum').value).toNumber(), 1, 1e-35);
  // Stefan-Boltzmann = 2 pi^5 k^4 / (15 h^3 c^2).
  const pi = Rational.from('3.141592653589793238462643383279502884197169399375105820974944');
  const sigma = Rational.from(2).mul(pi.pow(5)).mul(kB.pow(4)).div(Rational.from(15).mul(h.pow(3)).mul(c.pow(2)));
  close(sigma.div(getConstant('stefan_boltzmann_constant').value).toNumber(), 1, 1e-35);
  // Quantity conversions of constants.
  assert.equal(constantQuantity('h').to('eV s').format({ sigfigs: 12 }), '4.13566769692e-15 eV·s');
  assert.equal(constantQuantity('electron_mass').to('u').format({ sigfigs: 10 }), '0.000548579909 u');
  assert.equal(constantValue('c'), 299792458);
  assert.equal(constantQuantity('zero_celsius').to('°C').format(), '0 °C');
  assert.equal(PHYSICAL_CONSTANTS.speed_of_light.values['2022'].value, '299792458');
});

test('public entry point re-exports both modules', () => {
  assert.equal(typeof index.parseUnit, 'function');
  assert.equal(typeof index.getConstant, 'function');
  assert.equal(typeof index.formatNumber, 'function');
  const start = Date.now();
  for (let i = 0; i < 2000; i++) convert(60, 'mph', 'm/s');
  assert.ok(Date.now() - start < 3000);
});

test('convert_units accepts argument aliases and reports failures without throwing', () => {
  assert.equal(convertUnitsTool({ input: '10 km to miles' }).formatted, '6.213711922 mi');
  assert.equal(convertUnitsTool({ expression: '5 m/s = km/h' }).result, 18);
  assert.equal(convertUnitsTool({ text: '1 eV to J' }).result, 1.602176634e-19);
  assert.equal(convertUnitsTool({ value: 100, from: '°C', to: '°F' }).result, 212);
  assert.equal(convertUnitsTool({ value: 1, source_unit: 'm', target_unit: 'cm' }).result, 100);

  const full = convertUnitsTool({ query: '1 eV to J' });
  assert.equal(full.tool, 'convert_units');
  assert.equal(full.latex, full.formatted);
  assert.equal(full.result_latex, full.formatted);
  assert.equal(full.summary, full.formatted);
  assert.equal(full.query, '1 eV to J');

  assert.deepEqual(convertUnitsSafe({}), {
    ok: false,
    tool: 'convert_units',
    error: 'Provide a unit query or value + from_unit + to_unit.',
    code: 'unit_error',
    unit_code: 'QUERY_SYNTAX',
  });
  const incompatible = convertUnitsSafe({ query: '1 m to s' });
  assert.equal(incompatible.ok, false);
  assert.equal(incompatible.tool, 'convert_units');
  assert.equal(incompatible.code, 'unit_error');
  assert.equal(incompatible.unit_code, 'INCOMPATIBLE_DIMENSIONS');
});
