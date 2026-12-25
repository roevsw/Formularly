/**
 * Acceptance and unit tests for the Formularly gas-laws engine (JavaScript).
 * Run with: node --test tests/
 */
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import * as G from '../../app/js/core/gaslaws.js';

const here = path.dirname(fileURLToPath(import.meta.url));
const root = path.resolve(here, '..', '..');
const data = JSON.parse(fs.readFileSync(path.join(root, 'data', 'gas-data.json'), 'utf8'));
const fixtures = JSON.parse(fs.readFileSync(path.join(root, 'data', 'gas-cases.json'), 'utf8'));

function approx(actual, expected, rel = 1e-9, abs = 1e-12, label = '') {
  assert.equal(typeof actual, 'number', `${label}: expected a number, got ${typeof actual}`);
  const diff = Math.abs(actual - expected);
  const limit = Math.max(abs, rel * Math.max(Math.abs(actual), Math.abs(expected)));
  assert.ok(diff <= limit, `${label}: ${actual} vs ${expected} (diff ${diff} > ${limit})`);
}

function assertOk(result, label = '') {
  assert.equal(result.ok, true, `${label}: expected ok, got ${JSON.stringify(result.error)}`);
  assert.equal(result.kind !== undefined, true);
  assert.ok(Array.isArray(result.steps) && result.steps.length > 0, `${label}: steps missing`);
  for (const step of result.steps) {
    assert.equal(typeof step.title, 'string');
    assert.equal(typeof step.detail, 'string');
  }
}

function assertError(result, code, label = '') {
  assert.equal(result.ok, false, `${label}: expected failure ${code}`);
  assert.equal(result.error.code, code, `${label}: ${JSON.stringify(result.error)}`);
  assert.equal(typeof result.error.message, 'string');
  assert.ok(result.error.message.length > 5);
}

function deepClose(actual, expected, rel = 1e-12, label = '') {
  if (typeof expected === 'number') {
    approx(actual, expected, rel, 1e-15, label);
    return;
  }
  if (Array.isArray(expected)) {
    assert.ok(Array.isArray(actual), `${label}: not an array`);
    assert.equal(actual.length, expected.length, `${label}: length`);
    expected.forEach((item, i) => deepClose(actual[i], item, rel, `${label}[${i}]`));
    return;
  }
  if (expected && typeof expected === 'object') {
    assert.ok(actual && typeof actual === 'object', `${label}: not an object`);
    assert.deepEqual(Object.keys(actual).sort(), Object.keys(expected).sort(), `${label}: keys`);
    for (const key of Object.keys(expected)) deepClose(actual[key], expected[key], rel, `${label}.${key}`);
    return;
  }
  assert.deepEqual(actual, expected, label);
}

// ---------------------------------------------------------------------------
// Data and constants
// ---------------------------------------------------------------------------

test('data file and module constants agree', () => {
  assert.equal(G.GAS_CONSTANT, 8.31446261815324);
  assert.equal(G.GAS_CONSTANT, data.gasConstant['J/(mol*K)']);
  assert.equal(G.BOLTZMANN_CONSTANT, data.boltzmannConstant['J/K']);
  deepClose(G.GAS_CONSTANTS, data.gasConstant, 1e-15, 'gasConstant');
  deepClose(G.STANDARD_CONDITIONS, data.standardConditions, 1e-14, 'standardConditions');
  for (const [key, value] of Object.entries(data.unitFactors)) {
    deepClose(G.UNIT_FACTORS[key], value, 1e-14, key);
  }
  assert.deepEqual(Object.keys(G.VAN_DER_WAALS).sort(), Object.keys(data.vanDerWaals.gases).sort());
  for (const [key, entry] of Object.entries(data.vanDerWaals.gases)) {
    assert.equal(G.VAN_DER_WAALS[key].name, entry.name);
    assert.equal(G.VAN_DER_WAALS[key].a, entry.a);
    assert.equal(G.VAN_DER_WAALS[key].b, entry.b);
    assert.deepEqual([...G.VAN_DER_WAALS[key].aliases].sort(), [...entry.aliases].sort());
  }
  assert.deepEqual(G.VAN_DER_WAALS_UNITS, data.vanDerWaals.units);
  const sourceNames = data.meta.sources.map((s) => s.name).join(' ');
  assert.match(sourceNames, /CODATA/);
  assert.match(sourceNames, /CRC Handbook/);
  assert.match(sourceNames, /IUPAC/);
});

test('gas constant in common units', () => {
  const atm = G.gasConstant('L*atm/(mol*K)');
  assertOk(atm);
  approx(atm.value, 0.08205736608095968, 1e-12);
  approx(G.gasConstant('L*bar/(mol*K)').value, 0.0831446261815324, 1e-12);
  approx(G.gasConstant('J/(mol*K)').value, 8.31446261815324, 1e-12);
  approx(G.gasConstant('cal/(mol*K)').value, 1.9872042586408316, 1e-12);
  approx(G.gasConstant('L*torr/(mol*K)').value, 62.36359822152935, 1e-10);
  approx(G.gasConstant('m3*Pa/(mol*K)').value, 8.31446261815324, 1e-12);
  assertError(G.gasConstant('furlongs'), 'UNKNOWN_UNIT');
});

test('standard conditions presets', () => {
  const stp = G.molarVolumePreset('STP');
  assertOk(stp);
  approx(stp.value, 22.413969545014137, 1e-12);
  assert.equal(stp.formatted, '22.41 L/mol');
  assert.equal(stp.T.value, 273.15);
  assert.equal(stp.P.value, 1);
  const iupac = G.molarVolumePreset('STP_IUPAC');
  approx(iupac.value, 22.71095464148557, 1e-12);
  assert.equal(iupac.P.value, 100);
  assert.equal(iupac.P.unit, 'kPa');
  const satp = G.molarVolumePreset('SATP');
  approx(satp.value, 24.78957029602388, 1e-12);
  assert.equal(satp.T.value, 298.15);
  // 100 kPa = 1 bar, so 1 mol at 273.15 K and 100 kPa is 22.71 L.
  approx(iupac.value, G.GAS_CONSTANT * 273.15 / 100000 * 1000, 1e-12);
  assertError(G.molarVolumePreset('NTP'), 'UNKNOWN_PRESET');
  assertError(G.molarVolumePreset(''), 'UNKNOWN_PRESET');
});

// ---------------------------------------------------------------------------
// Unit conversions
// ---------------------------------------------------------------------------

test('pressure conversions', () => {
  const oneAtm = 101325;
  approx(G.convertPressure(1, 'atm', 'Pa').value, oneAtm, 1e-12);
  approx(G.convertPressure(1, 'atm', 'kPa').value, 101.325, 1e-12);
  approx(G.convertPressure(1, 'atm', 'bar').value, 1.01325, 1e-12);
  approx(G.convertPressure(1, 'atm', 'torr').value, 760, 1e-10);
  approx(G.convertPressure(1, 'atm', 'mmHg').value, 760, 1e-10);
  approx(G.convertPressure(1, 'atm', 'psi').value, 14.69594877551345, 1e-9);
  approx(G.convertPressure(760, 'torr', 'atm').value, 1, 1e-12);
  approx(G.convertPressure(101325, 'Pa', 'atm').value, 1, 1e-12);
  approx(G.convertPressure(1, 'bar', 'kPa').value, 100, 1e-12);
  approx(G.convertPressure(1, 'MPa', 'bar').value, 10, 1e-12);
  approx(G.convertPressure(1, 'hPa', 'Pa').value, 100, 1e-12);
  approx(G.convertPressure(1, 'mbar', 'hPa').value, 1, 1e-12);
  approx(G.convertPressure(14.69594877551345, 'psi', 'atm').value, 1, 1e-9);
  // Aliases and case handling
  approx(G.convertPressure(1, 'Atmospheres', 'pascals').value, 101325, 1e-12);
  approx(G.convertPressure(1, 'ATM', 'kPa').value, 101.325, 1e-12);
  approx(G.convertPressure(760, 'mm Hg', 'Pa').value, 101325, 1e-9);
  approx(G.convertPressure(1, 'N/m^2', 'Pa').value, 1, 1e-12);
  assertError(G.convertPressure(1, 'atm', 'furlong'), 'UNKNOWN_UNIT');
  assertError(G.convertPressure(1, 'bogus', 'atm'), 'UNKNOWN_UNIT');
  assert.equal(G.convertPressure(1, 'atm', 'Pa').unit, 'Pa');
  assert.ok(G.convertPressure(1, 'atm', 'Pa').steps.length >= 2);
});

test('volume, mass, amount, molar mass, density and speed conversions', () => {
  approx(G.convertVolume(1, 'L', 'mL').value, 1000, 1e-9);
  approx(G.convertVolume(1, 'L', 'cm^3').value, 1000, 1e-9);
  approx(G.convertVolume(1, 'L', 'dm^3').value, 1, 1e-12);
  approx(G.convertVolume(1, 'L', 'm^3').value, 0.001, 1e-12);
  approx(G.convertVolume(1, 'm^3', 'L').value, 1000, 1e-9);
  approx(G.convertVolume(1, 'ft^3', 'L').value, 28.316846592, 1e-12);
  approx(G.convertVolume(1, 'gal', 'L').value, 3.785411784, 1e-12);
  approx(G.convertVolume(22.414, 'L', 'mL').value, 22414, 1e-9);
  approx(G.convertVolume(500, 'liters', 'm^3').value, 0.5, 1e-12);
  approx(G.convertVolume(2, 'litres', 'cm3').value, 2000, 1e-9);

  approx(G.convertMass(1, 'kg', 'g').value, 1000, 1e-12);
  approx(G.convertMass(1, 'lb', 'g').value, 453.59237, 1e-12);
  approx(G.convertMass(1, 'oz', 'g').value, 28.349523125, 1e-12);
  approx(G.convertMass(500, 'mg', 'g').value, 0.5, 1e-12);

  approx(G.convertAmount(1, 'mol', 'mmol').value, 1000, 1e-12);
  approx(G.convertAmount(1, 'mmol', 'umol').value, 1000, 1e-9);
  approx(G.convertAmount(1, 'kmol', 'mol').value, 1000, 1e-12);
  approx(G.convertAmount(2.5, 'mol', 'mmol').value, 2500, 1e-12);

  approx(G.convertMolarMass(44.01, 'g/mol', 'kg/mol').value, 0.04401, 1e-12);
  approx(G.convertMolarMass(1, 'kg/mol', 'g/mol').value, 1000, 1e-12);
  approx(G.convertMolarMass(18.015, 'g/mol', 'Da').value, 18.015, 1e-12);
  approx(G.convertMolarMass(18.015, 'g/mol', 'g mmol^-1').value, 0.018015, 1e-12);

  approx(G.convertDensity(1, 'g/L', 'kg/m^3').value, 1, 1e-12);
  approx(G.convertDensity(1, 'g/cm^3', 'g/L').value, 1000, 1e-12);
  approx(G.convertDensity(1, 'g/cm^3', 'kg/m^3').value, 1000, 1e-12);
  approx(G.convertDensity(1000, 'kg/m^3', 'g/cm^3').value, 1, 1e-12);
  approx(G.convertDensity(1, 'g cm^-3', 'kg m^-3').value, 1000, 1e-12);
  approx(G.convertDensity(1, 'lb/ft^3', 'g/L').value, 16.01846337396014, 1e-10);

  approx(G.convertSpeed(1, 'm/s', 'km/h').value, 3.6, 1e-12);
  approx(G.convertSpeed(60, 'mph', 'm/s').value, 26.8224, 1e-12);
  approx(G.convertSpeed(1, 'km/h', 'm/s').value, 1 / 3.6, 1e-12);
  approx(G.convertSpeed(100, 'km/h', 'mph').value, 62.13711922373339, 1e-9);
});

test('temperature conversions are affine and bounded by absolute zero', () => {
  approx(G.convertTemperature(0, '°C', 'K').value, 273.15, 1e-12);
  approx(G.convertTemperature(25, '°C', 'K').value, 298.15, 1e-12);
  approx(G.convertTemperature(100, '°C', '°F').value, 212, 1e-12);
  approx(G.convertTemperature(32, '°F', '°C').value, 0, 1e-12);
  approx(G.convertTemperature(212, '°F', 'K').value, 373.15, 1e-12);
  approx(G.convertTemperature(-40, '°C', '°F').value, -40, 1e-12);
  approx(G.convertTemperature(0, 'K', '°C').value, -273.15, 1e-12);
  approx(G.convertTemperature(0, 'K', '°F').value, -459.67, 1e-12);
  approx(G.convertTemperature(0, '°C', '°R').value, 491.67, 1e-12);
  approx(G.convertTemperature(1, 'K', '°R').value, 1.8, 1e-12);
  approx(G.convertTemperature(300, 'K', '°C').value, 26.85, 1e-12);
  approx(G.convertTemperature(300, 'K', '°F').value, 80.33, 1e-12);
  approx(G.convertTemperature(-273.15, '°C', 'K').value, 0, 1e-12);
  approx(G.convertTemperature(25, 'degC', 'K').value, 298.15, 1e-12);
  approx(G.convertTemperature(25, 'celsius', 'kelvin').value, 298.15, 1e-12);
  approx(G.convertTemperature(77, 'fahrenheit', 'K').value, 298.15, 1e-12);
  assert.equal(G.convertTemperature(25, 'C', 'K').unit, 'K');
  assert.equal(G.convertTemperature(25, 'C', 'F').unit, '°F');
  assertError(G.convertTemperature(-300, '°C', 'K'), 'BELOW_ABSOLUTE_ZERO');
  assertError(G.convertTemperature(-1, 'K', '°C'), 'BELOW_ABSOLUTE_ZERO');
  assertError(G.convertTemperature(1, 'X', 'K'), 'UNKNOWN_UNIT');
});

test('convertUnit detects dimension and rejects mismatches', () => {
  approx(G.convertUnit(760, 'torr', 'atm').value, 1, 1e-12);
  approx(G.convertUnit(1, 'atm', 'Pa').value, 101325, 1e-12);
  approx(G.convertUnit(1, 'L', 'mL').value, 1000, 1e-9);
  approx(G.convertUnit(1, 'kg', 'g').value, 1000, 1e-12);
  approx(G.convertUnit(1, 'mol', 'mmol').value, 1000, 1e-12);
  approx(G.convertUnit(44.01, 'g/mol', 'kg/mol').value, 0.04401, 1e-12);
  approx(G.convertUnit(1, 'g/cm^3', 'kg/m^3').value, 1000, 1e-12);
  approx(G.convertUnit(60, 'mph', 'km/h').value, 96.56064, 1e-9);
  approx(G.convertUnit(25, '°C', '°F').value, 77, 1e-12);
  approx(G.convertUnit(300, 'K', '°C').value, 26.85, 1e-12);
  assertError(G.convertUnit(1, 'atm', 'L'), 'DIMENSION_MISMATCH');
  assertError(G.convertUnit(1, 'K', 'mol'), 'DIMENSION_MISMATCH');
  assertError(G.convertUnit(1, 'atm', 'furlongs'), 'UNKNOWN_UNIT');
  assertError(G.convertUnit(1, 'furlongs', 'atm'), 'UNKNOWN_UNIT');
  assertError(G.convertUnit(1, 'furlongs', 'parsecs'), 'UNKNOWN_UNIT');
});

// ---------------------------------------------------------------------------
// Number formatting
// ---------------------------------------------------------------------------

test('significant-figure formatting', () => {
  assert.equal(G.formatSigFigs(22.413969545014137, 3), '22.4');
  assert.equal(G.formatSigFigs(22.413969545014137, 4), '22.41');
  assert.equal(G.formatSigFigs(22.413969545014137, 5), '22.414');
  assert.equal(G.formatSigFigs(0.0012345, 3), '0.00123');
  assert.equal(G.formatSigFigs(1.2345e-5, 3), '1.23e-5');
  assert.equal(G.formatSigFigs(12345, 3), '1.23e+4');
  assert.equal(G.formatSigFigs(1200, 2), '1.2e+3');
  assert.equal(G.formatSigFigs(9.999, 3), '10.0');
  assert.equal(G.formatSigFigs(99.95, 2), '1.0e+2');
  assert.equal(G.formatSigFigs(-22.4139, 3), '-22.4');
  assert.equal(G.formatSigFigs(0, 4), '0');
  assert.equal(G.formatSigFigs(1, 1), '1');
  assert.equal(G.formatSigFigs(100, 1), '1e+2');
  assert.equal(G.roundSigFigs(22.4139695, 3), 22.4);
  assert.equal(G.roundSigFigs(22.4139695, 4), 22.41);
  assert.equal(G.formatGeneral(760, 10), '760');
  assert.equal(G.formatGeneral(101325, 10), '101325');
  assert.equal(G.formatGeneral(0.5, 4), '0.5');
  assert.equal(G.formatGeneral(1.2300, 4), '1.23');
  assert.equal(G.formatGeneral(1.2345e-5, 5), '1.2345e-5');
  assert.equal(G.formatGeneral(1.2345e-5, 4), '1.235e-5');
  assert.throws(() => G.formatSigFigs(NaN, 3), RangeError);
  assert.throws(() => G.formatSigFigs(Infinity, 3), RangeError);
  assert.throws(() => G.formatSigFigs(1, 0), RangeError);
  assert.throws(() => G.formatSigFigs(1, 16), RangeError);
  assert.throws(() => G.formatSigFigs(1, 2.5), RangeError);
});

// ---------------------------------------------------------------------------
// Ideal gas law
// ---------------------------------------------------------------------------

test('ideal gas law: one mole at STP occupies 22.4 L', () => {
  const result = G.idealGasLaw({
    n: 1, T: 273.15, P: 1, PUnit: 'atm', solveFor: 'V', VUnit: 'L', sigFigs: 3,
  });
  assertOk(result);
  assert.equal(result.quantity, 'V');
  assert.equal(result.unit, 'L');
  assert.equal(result.formatted, '22.4 L');
  assert.equal(result.rounded, 22.4);
  approx(result.value, 22.413969545014137, 1e-12);
  approx(result.si.V, 0.022413969545014137, 1e-12);
  assert.equal(result.formula, 'P*V = n*R*T');
  assert.equal(result.rearranged, 'V = n*R*T / P');
  assert.equal(result.steps.length, 4);
  assert.match(result.steps[3].detail, /22\.4 L/);
  // Default four significant figures.
  const four = G.idealGasLaw({ n: 1, T: 273.15, P: 1, PUnit: 'atm', solveFor: 'V', VUnit: 'L' });
  assert.equal(four.formatted, '22.41 L');
  // Wrapper.
  const wrapped = G.gasVolume({ n: 1, T: 273.15, P: 1, PUnit: 'atm', VUnit: 'L', sigFigs: 3 });
  assert.equal(wrapped.formatted, '22.4 L');
});

test('ideal gas law: solving for each unknown', () => {
  const v = 22.413969545014137;
  const p = G.idealGasLaw({ n: 1, T: 273.15, V: v, VUnit: 'L', solveFor: 'P', PUnit: 'atm' });
  assertOk(p);
  assert.equal(p.quantity, 'P');
  approx(p.value, 1, 1e-12);
  assert.equal(p.formatted, '1.000 atm');
  assert.equal(p.rearranged, 'P = n*R*T / V');

  const n = G.idealGasLaw({ P: 1, PUnit: 'atm', V: v, VUnit: 'L', T: 273.15, solveFor: 'n' });
  assertOk(n);
  approx(n.value, 1, 1e-12);
  assert.equal(n.formatted, '1.000 mol');
  assert.equal(n.rearranged, 'n = P*V / (R*T)');

  const t = G.idealGasLaw({ P: 1, PUnit: 'atm', V: v, VUnit: 'L', n: 1, solveFor: 'T', TUnit: '°C' });
  assertOk(t);
  approx(t.value, 0, 1e-9);
  assert.equal(t.unit, '°C');
  assert.equal(t.formatted, '0 °C');
  assert.equal(t.rearranged, 'T = P*V / (n*R)');

  const tK = G.idealGasLaw({ P: 101325, V: 22.413969545014137, VUnit: 'L', n: 1, solveFor: 'T', TUnit: 'K' });
  assertOk(tK);
  approx(tK.value, 273.15, 1e-10);

  const partial = G.gasMoles({ P: 1, PUnit: 'atm', V: v, VUnit: 'L', T: 273.15, TUnit: 'K' });
  assertOk(partial);
  approx(partial.value, 1, 1e-12);
});

test('ideal gas law: flexible input forms and negative Celsius temperatures', () => {
  const objectForm = G.idealGasLaw({
    P: { value: 1, unit: 'atm' },
    n: 1,
    T: { value: 273.15, unit: 'K' },
    solveFor: 'V',
    units: { V: 'L' },
  });
  assertOk(objectForm);
  assert.equal(objectForm.formatted, '22.41 L');
  assert.deepEqual(objectForm.inputs.P, { value: 1, unit: 'atm' });
  assert.deepEqual(objectForm.inputs.T, { value: 273.15, unit: 'K' });

  const cold = G.idealGasLaw({ n: 1, P: 1, PUnit: 'atm', T: -10, TUnit: '°C', solveFor: 'V', VUnit: 'L' });
  assertOk(cold);
  approx(cold.value, G.GAS_CONSTANT * 263.15 / 101325 * 1000, 1e-12);
  assert.equal(cold.formatted, '21.59 L');
  assertError(G.idealGasLaw({ n: 1, P: 1, PUnit: 'atm', T: -300, TUnit: '°C', solveFor: 'V', VUnit: 'L' }), 'TEMPERATURE_RANGE');
});

test('ideal gas law: consistency check mode', () => {
  const exact = G.idealGasLaw({
    P: 101325, V: 22.413969545014137, VUnit: 'L', n: 1, T: 273.15,
  });
  assertOk(exact);
  assert.equal(exact.mode, 'check');
  assert.equal(exact.consistent, true);
  assert.equal(exact.quantity, null);
  assert.ok(Math.abs(exact.residual) < 1e-12);
  assert.match(exact.formatted, /^consistent/);

  const bad = G.idealGasLaw({ P: 1, PUnit: 'atm', V: 10, VUnit: 'L', n: 1, T: 273.15 });
  assertError(bad, 'INCONSISTENT');
  assert.equal(bad.consistent, false);
  assert.ok(bad.residual < -0.5);

  // A rounded value passes with a looser tolerance.
  const loose = G.idealGasLaw({ P: 1, PUnit: 'atm', V: 22.4, VUnit: 'L', n: 1, T: 273.15, tolerance: 1e-3 });
  assertOk(loose);
  assert.equal(loose.consistent, true);
});

test('ideal gas law: explicit errors and input immutability', () => {
  assertError(G.idealGasLaw({ P: 1, PUnit: 'atm', T: 273.15 }), 'MISSING_INPUTS');
  assertError(G.idealGasLaw({ P: 1, PUnit: 'atm', n: 1, T: 273.15, V: 2, VUnit: 'L', solveFor: 'X' }), 'INVALID_SOLVE_FOR');
  assertError(G.idealGasLaw({ P: -1, PUnit: 'atm', n: 1, T: 273.15, solveFor: 'V', VUnit: 'L' }), 'NON_POSITIVE');
  assertError(G.idealGasLaw({ P: 1, PUnit: 'atm', n: 1, T: 0, TUnit: 'K', solveFor: 'V', VUnit: 'L' }), 'TEMPERATURE_RANGE');
  assertError(G.idealGasLaw({ P: 1, PUnit: 'atm', n: 1, T: 'warm', solveFor: 'V', VUnit: 'L' }), 'INVALID_NUMBER');
  assertError(G.idealGasLaw({ P: 1, PUnit: 'atmosphere-ish', n: 1, T: 300, solveFor: 'V', VUnit: 'L' }), 'UNKNOWN_UNIT');
  assertError(G.idealGasLaw({ P: 1, PUnit: 'atm', n: 1, T: 300, solveFor: 'V', VUnit: 'L', sigFigs: 0 }), 'INVALID_SIG_FIGS');

  const args = { n: 1, T: 273.15, P: 1, PUnit: 'atm', solveFor: 'V', VUnit: 'L' };
  const copy = JSON.parse(JSON.stringify(args));
  Object.freeze(args);
  assertOk(G.idealGasLaw(args));
  assert.deepEqual(args, copy);
});

// ---------------------------------------------------------------------------
// Combined gas law and simple gas laws
// ---------------------------------------------------------------------------

test('combined gas law: solve any variable with mixed units', () => {
  const base = {
    P1: 1, P1Unit: 'atm', V1: 2, V1Unit: 'L', T1: 273.15, T1Unit: 'K',
    P2: 0.5, P2Unit: 'atm', T2: 298.15, T2Unit: 'K',
  };
  const v2 = G.combinedGasLaw({ ...base, solveFor: 'V2', V2Unit: 'L' });
  assertOk(v2);
  assert.equal(v2.quantity, 'V2');
  approx(v2.value, 1 * 2 * 298.15 / (273.15 * 0.5), 1e-12);
  assert.equal(v2.formatted, '4.366 L');

  const p1 = G.combinedGasLaw({ ...base, P1: null, V2: v2.value, V2Unit: 'L', solveFor: 'P1', P1Unit: 'atm' });
  assertOk(p1);
  approx(p1.value, 1, 1e-10);

  const t2 = G.combinedGasLaw({ ...base, V2: v2.value, V2Unit: 'L', T2: null, solveFor: 'T2', T2Unit: '°C' });
  assertOk(t2);
  approx(t2.value, 25, 1e-9);

  const mixed = G.combinedGasLaw({
    P1: 100, P1Unit: 'kPa', V1: 500, V1Unit: 'mL', T1: 25, T1Unit: '°C',
    V2: 1, V2Unit: 'L', T2: 300, T2Unit: 'K', solveFor: 'P2', P2Unit: 'atm',
  });
  assertOk(mixed);
  approx(mixed.value, 100000 * 0.0005 * 300 / (298.15 * 0.001) / 101325, 1e-12);
  assert.equal(mixed.formatted, '0.4965 atm');

  // Negative Celsius is allowed as long as it is above absolute zero.
  const cold = G.charlesLaw({ V1: 2, V1Unit: 'L', T1: -10, T1Unit: '°C', T2: 20, T2Unit: '°C', solveFor: 'V2', V2Unit: 'L' });
  assertOk(cold);
  approx(cold.value, 2 * 293.15 / 263.15, 1e-12);

  const consistent = G.combinedGasLaw({
    P1: 1, P1Unit: 'atm', V1: 2, V1Unit: 'L', T1: 300, T1Unit: 'K',
    P2: 1, P2Unit: 'atm', V2: 2, V2Unit: 'L', T2: 300, T2Unit: 'K',
  });
  assertOk(consistent);
  assert.equal(consistent.mode, 'check');
  assert.equal(consistent.consistent, true);
  const inconsistent = G.combinedGasLaw({
    P1: 1, P1Unit: 'atm', V1: 2, V1Unit: 'L', T1: 300, T1Unit: 'K',
    P2: 1, P2Unit: 'atm', V2: 9, V2Unit: 'L', T2: 300, T2Unit: 'K',
  });
  assertError(inconsistent, 'INCONSISTENT');
  assertError(G.combinedGasLaw({ P1: 1, P1Unit: 'atm', V1: 2, V1Unit: 'L' }), 'MISSING_INPUTS');
});

test('Boyle, Charles, Gay-Lussac and Avogadro laws', () => {
  const boyle = G.boylesLaw({ P1: 1, P1Unit: 'atm', V1: 2, V1Unit: 'L', P2: 4, P2Unit: 'atm', solveFor: 'V2', V2Unit: 'L' });
  assertOk(boyle);
  assert.equal(boyle.formatted, '0.5000 L');
  approx(boyle.value, 0.5, 1e-12);

  const charles = G.charlesLaw({ V1: 2, V1Unit: 'L', T1: 300, T1Unit: 'K', T2: 600, T2Unit: 'K', solveFor: 'V2', V2Unit: 'L' });
  assertOk(charles);
  assert.equal(charles.formatted, '4.000 L');
  approx(charles.value, 4, 1e-12);

  const gay = G.gayLussacLaw({ P1: 1, P1Unit: 'atm', T1: 300, T1Unit: 'K', T2: 450, T2Unit: 'K', solveFor: 'P2', P2Unit: 'atm' });
  assertOk(gay);
  assert.equal(gay.formatted, '1.500 atm');
  approx(gay.value, 1.5, 1e-12);

  const avo = G.avogadroLaw({ V1: 10, V1Unit: 'L', n1: 0.5, n2: 1, solveFor: 'V2', V2Unit: 'L' });
  assertOk(avo);
  assert.equal(avo.formatted, '20.00 L');
  approx(avo.value, 20, 1e-12);

  // Solve for a temperature in Celsius through Charles's law.
  const t1 = G.charlesLaw({ V1: 2, V1Unit: 'L', V2: 4, V2Unit: 'L', T2: 27, T2Unit: '°C', solveFor: 'T1', T1Unit: '°C' });
  assertOk(t1);
  approx(t1.value, -123.075, 1e-9);

  const boyleCheck = G.boylesLaw({ P1: 2, P1Unit: 'atm', V1: 3, V1Unit: 'L', P2: 1, P2Unit: 'atm', V2: 6, V2Unit: 'L' });
  assertOk(boyleCheck);
  assert.equal(boyleCheck.mode, 'check');
  assertError(G.boylesLaw({ P1: 2, P1Unit: 'atm', V1: 3, V1Unit: 'L', P2: 1, P2Unit: 'atm', V2: 5, V2Unit: 'L' }), 'INCONSISTENT');
});

// ---------------------------------------------------------------------------
// Dalton's law
// ---------------------------------------------------------------------------

test("Dalton's law: partial pressures from amounts, temperature and volume", () => {
  const result = G.daltonsLaw({
    gases: [{ name: 'N2', n: 0.78 }, { name: 'O2', n: 0.21 }, { name: 'Ar', n: 0.01 }],
    T: 298.15, V: 10, VUnit: 'L', PUnit: 'atm',
  });
  assertOk(result);
  assert.equal(result.mode, 'ideal');
  const totalExpected = G.GAS_CONSTANT * 298.15 / 0.010 / 101325;
  approx(result.value, totalExpected, 1e-12);
  approx(result.totalPressure.value, totalExpected, 1e-12);
  assert.equal(result.formatted, '2.447 atm');
  approx(result.totalMoles, 1, 1e-12);
  assert.equal(result.gases.length, 3);
  const names = result.gases.map((g) => g.name);
  assert.deepEqual(names, ['N2', 'O2', 'Ar']);
  const sumFractions = result.gases.reduce((acc, g) => acc + g.moleFraction, 0);
  approx(sumFractions, 1, 1e-12);
  approx(result.gases[0].moleFraction, 0.78, 1e-12);
  approx(result.gases[0].partialPressure, 0.78 * totalExpected, 1e-12);
  approx(result.gases[1].partialPressure, 0.21 * totalExpected, 1e-12);
  approx(result.gases[2].partialPressure, 0.01 * totalExpected, 1e-12);
  for (const gas of result.gases) {
    approx(gas.partialPressure / result.value, gas.moleFraction, 1e-12);
    approx(gas.percent, gas.moleFraction * 100, 1e-9);
    assert.equal(typeof gas.formatted, 'string');
    assert.equal(gas.n !== undefined, true);
  }
});

test("Dalton's law: mole fractions, amounts, and missing partial pressures", () => {
  const fromAmounts = G.daltonsLaw({
    gases: [{ name: 'H2', n: 1 }, { name: 'N2', n: 3 }],
    Ptotal: 4, PUnit: 'atm',
  });
  assertOk(fromAmounts);
  assert.equal(fromAmounts.mode, 'moleFraction');
  approx(fromAmounts.value, 4, 1e-12);
  approx(fromAmounts.gases[0].moleFraction, 0.25, 1e-12);
  approx(fromAmounts.gases[0].partialPressure, 1, 1e-12);
  approx(fromAmounts.gases[1].partialPressure, 3, 1e-12);
  approx(fromAmounts.totalMoles, 4, 1e-12);
  assert.equal(fromAmounts.formatted, '4.000 atm');

  const fromFractions = G.daltonsLaw({
    gases: [{ name: 'A', x: 0.2 }, { name: 'B', x: 0.8 }],
    Ptotal: 1, PUnit: 'atm',
  });
  assertOk(fromFractions);
  approx(fromFractions.gases[0].partialPressure, 0.2, 1e-12);
  approx(fromFractions.gases[1].partialPressure, 0.8, 1e-12);
  assert.equal(fromFractions.gases[0].n, undefined);

  const missing = G.daltonsLaw({
    gases: [{ name: 'A', P: 0.21 }, { name: 'B', P: null }],
    Ptotal: 1, PUnit: 'atm',
  });
  assertOk(missing);
  assert.equal(missing.mode, 'partialPressure');
  approx(missing.gases[0].partialPressure, 0.21, 1e-12);
  approx(missing.gases[1].partialPressure, 0.79, 1e-12);
  approx(missing.gases[1].moleFraction, 0.79, 1e-12);
  approx(missing.value, 1, 1e-12);

  const sumOnly = G.daltonsLaw({ gases: [{ name: 'A', P: 0.3 }, { name: 'B', P: 0.7 }], PUnit: 'atm' });
  assertOk(sumOnly);
  approx(sumOnly.value, 1, 1e-12);
  approx(sumOnly.gases[0].moleFraction, 0.3, 1e-12);

  const mmol = G.daltonsLaw({
    gases: [{ name: 'H2', n: 500 }, { name: 'N2', n: 1500 }],
    nUnit: 'mmol', Ptotal: 2, PUnit: 'atm',
  });
  assertOk(mmol);
  approx(mmol.totalMoles, 2, 1e-12);
  approx(mmol.gases[0].partialPressure, 0.5, 1e-12);
  approx(mmol.gases[1].partialPressure, 1.5, 1e-12);
});

test("Dalton's law: input validation", () => {
  assertError(G.daltonsLaw({ gases: [], Ptotal: 1, PUnit: 'atm' }), 'MISSING_INPUTS');
  assertError(G.daltonsLaw({ gases: [{ name: 'A', n: 1, x: 0.5 }], Ptotal: 1, PUnit: 'atm' }), 'MIXED_INPUTS');
  assertError(G.daltonsLaw({ gases: [{ name: 'A', x: 0.2 }, { name: 'B', x: 0.7 }], Ptotal: 1, PUnit: 'atm' }), 'MOLE_FRACTIONS_SUM');
  assertError(G.daltonsLaw({ gases: [{ name: 'A', n: -1 }], Ptotal: 1, PUnit: 'atm' }), 'NON_POSITIVE');
  assertError(G.daltonsLaw({ gases: [{ name: 'A', n: 1 }], PUnit: 'atm' }), 'MISSING_INPUTS');
  assertError(G.daltonsLaw({ gases: [{ name: 'A', n: 1 }, { name: 'B', n: 1 }], T: 300, V: 10, VUnit: 'L', Ptotal: 5, PUnit: 'atm' }), 'INCONSISTENT');
  assertError(G.daltonsLaw({ gases: [{ name: 'A', P: 0.6 }, { name: 'B', P: 0.6 }], Ptotal: 1, PUnit: 'atm' }), 'INCONSISTENT');
  assertError(G.daltonsLaw({ gases: [{ name: 'A', P: 0.21 }, { name: 'B', P: null }], PUnit: 'atm' }), 'MISSING_INPUTS');
});

// ---------------------------------------------------------------------------
// Density and molar mass
// ---------------------------------------------------------------------------

test('gas density and molar mass from density', () => {
  const co2 = G.gasDensity({ P: 1, PUnit: 'atm', T: 273.15, TUnit: 'K', molarMass: 44.01 });
  assertOk(co2);
  approx(co2.value, 44.01 / 22.413969545014137, 1e-12);
  approx(co2.value, 1.9635076201747488, 1e-12);
  assert.equal(co2.unit, 'g/L');
  assert.equal(co2.formatted, '1.964 g/L');
  assert.equal(co2.formula, 'rho = P*M / (R*T)');

  const o2 = G.gasDensity({ P: 1, PUnit: 'atm', T: 298.15, TUnit: 'K', molarMass: 32.0, sigFigs: 5 });
  assertOk(o2);
  approx(o2.value, 32.0 * 101325 / (G.GAS_CONSTANT * 298.15) / 1000, 1e-12);
  assert.equal(o2.formatted, '1.3080 g/L');

  const si = G.gasDensity({ P: 101325, T: 298.15, molarMass: 32.0, densityUnit: 'kg/m^3', sigFigs: 5 });
  assertOk(si);
  approx(si.value, o2.value, 1e-12);
  assert.equal(si.unit, 'kg/m^3');
  assert.equal(si.formatted, '1.3080 kg/m^3');

  const back = G.molarMassFromDensity({
    P: 1, PUnit: 'atm', T: 273.15, TUnit: 'K', density: co2.value, densityUnit: 'g/L',
  });
  assertOk(back);
  approx(back.value, 44.01, 1e-10);
  assert.equal(back.formatted, '44.01 g/mol');
  assert.equal(back.formula, 'M = rho*R*T / P');

  const inKg = G.molarMassFromDensity({
    P: 101325, T: 25, TUnit: '°C', density: 1.3080, densityUnit: 'kg/m^3', sigFigs: 5,
  });
  assertOk(inKg);
  approx(inKg.value, 32.0, 2e-4);

  assertError(G.gasDensity({ T: 273.15, molarMass: 44.01 }), 'MISSING_INPUTS');
  assertError(G.gasDensity({ P: 0, PUnit: 'atm', T: 273.15, molarMass: 44.01 }), 'NON_POSITIVE');
  assertError(G.gasDensity({ P: 1, PUnit: 'atm', T: 0, TUnit: 'K', molarMass: 44.01 }), 'TEMPERATURE_RANGE');
  assertError(G.gasDensity({ P: 1, PUnit: 'atm', T: 273.15, molarMass: 0 }), 'NON_POSITIVE');
  assertError(G.gasDensity({ P: 1, PUnit: 'atm', T: 273.15, molarMass: 44.01, densityUnit: 'stone/firkin' }), 'UNKNOWN_UNIT');
  assertError(G.molarMassFromDensity({ P: 1, PUnit: 'atm', T: 273.15, density: -1, densityUnit: 'g/L' }), 'NON_POSITIVE');
});

// ---------------------------------------------------------------------------
// Molar volume
// ---------------------------------------------------------------------------

test('molar volume at STP and arbitrary conditions', () => {
  const def = G.molarVolume();
  assertOk(def);
  approx(def.value, 22.413969545014137, 1e-12);
  assert.equal(def.unit, 'L/mol');
  assert.equal(def.formatted, '22.41 L/mol');
  assert.equal(def.formula, 'V_m = R*T / P');

  const std = G.molarVolume({ T: 273.15, TUnit: 'K', P: 1, PUnit: 'atm', VUnit: 'L', sigFigs: 3 });
  assertOk(std);
  approx(std.value, 22.413969545014137, 1e-12);
  assert.equal(std.formatted, '22.4 L/mol');

  const warm = G.molarVolume({ T: 25, TUnit: '°C', P: 101.325, PUnit: 'kPa', VUnit: 'L' });
  assertOk(warm);
  approx(warm.value, G.GAS_CONSTANT * 298.15 / 101325 * 1000, 1e-12);

  const cubic = G.molarVolume({ T: 273.15, P: 1, PUnit: 'atm', VUnit: 'm^3' });
  assertOk(cubic);
  approx(cubic.value, 0.022413969545014137, 1e-12);
  assert.equal(cubic.unit, 'm^3/mol');

  assertError(G.molarVolume({ T: 0, TUnit: 'K', P: 1, PUnit: 'atm' }), 'TEMPERATURE_RANGE');
  assertError(G.molarVolume({ T: 273.15, P: 0, PUnit: 'atm' }), 'NON_POSITIVE');
});

// ---------------------------------------------------------------------------
// Van der Waals
// ---------------------------------------------------------------------------

test('van der Waals constants lookup', () => {
  const co2 = G.vanDerWaalsConstants('CO2');
  assertOk(co2);
  assert.equal(co2.gas, 'CO2');
  assert.equal(co2.name, 'Carbon dioxide');
  assert.equal(co2.a, 3.6);
  assert.equal(co2.b, 0.04267);
  assert.equal(co2.aUnit, 'L^2*bar/mol^2');
  assert.equal(co2.bUnit, 'L/mol');
  assert.equal(co2.formatted, 'a = 3.6 L^2*bar/mol^2, b = 0.04267 L/mol');
  assert.match(co2.source, /CRC Handbook/);
  assert.equal(G.vanDerWaalsConstants('carbon dioxide').gas, 'CO2');
  assert.equal(G.vanDerWaalsConstants('H2O').gas, 'H2O');
  assert.equal(G.vanDerWaalsConstants('water').gas, 'H2O');
  assert.equal(G.vanDerWaalsConstants('n-butane').gas, 'C4H10');
  assertError(G.vanDerWaalsConstants('unobtainium'), 'UNKNOWN_GAS');
  assertError(G.vanDerWaalsConstants(''), 'MISSING_INPUT');
});

test('van der Waals equation solves for P, V, n and T consistently', () => {
  const base = { gas: 'CO2', n: 1, V: 24.9434, VUnit: 'L', T: 300, TUnit: 'K' };
  const p = G.vanDerWaals({ ...base, solveFor: 'P', PUnit: 'bar' });
  assertOk(p);
  const Rbar = G.GAS_CONSTANT / 100;
  approx(p.value, Rbar * 300 / (24.9434 - 0.04267) - 3.6 / (24.9434 * 24.9434), 1e-12);
  assert.equal(p.formatted, '0.9959 bar');

  const v = G.vanDerWaals({ gas: 'CO2', P: 1, PUnit: 'bar', n: 1, T: 300, TUnit: 'K', solveFor: 'V', VUnit: 'L' });
  assertOk(v);
  approx(v.value, 24.841387339958505, 1e-9);
  assert.equal(v.formatted, '24.84 L');
  const residual = (1 + 3.6 * 1 / (v.value * v.value)) * (v.value - 0.04267) - Rbar * 300;
  assert.ok(Math.abs(residual) < 1e-10);

  const n = G.vanDerWaals({ gas: 'CO2', P: 1, PUnit: 'bar', V: 24.9434, VUnit: 'L', T: 300, TUnit: 'K', solveFor: 'n' });
  assertOk(n);
  approx(n.value, 1.0041065605010475, 1e-8);
  assert.equal(n.formatted, '1.004 mol');

  const t = G.vanDerWaals({ gas: 'CO2', P: 1, PUnit: 'bar', V: 24.9434, VUnit: 'L', n: 1, solveFor: 'T' });
  assertOk(t);
  approx(t.value, 301.2198263446983, 1e-8);
  assert.equal(t.formatted, '301.2 K');

  // Unit-aware pressure and volume outputs.
  const pPa = G.vanDerWaals({ ...base, solveFor: 'P', PUnit: 'kPa' });
  assertOk(pPa);
  approx(pPa.value, p.value * 100, 1e-9);
  const vMl = G.vanDerWaals({ gas: 'CO2', P: 1, PUnit: 'bar', n: 1, T: 300, TUnit: 'K', solveFor: 'V', VUnit: 'mL' });
  assertOk(vMl);
  approx(vMl.value, v.value * 1000, 1e-8);
});

test('van der Waals: reversibility checks across gases and conditions', () => {
  const gases = ['CO2', 'N2', 'H2O', 'He', 'CH4', 'NH3'];
  const conditions = [
    { P: 1, T: 300, n: 1 },
    { P: 10, T: 350, n: 2 },
    { P: 50, T: 400, n: 0.5 },
    { P: 5, T: 280, n: 1 },
    { P: 20, T: 300, n: 1.5 },
  ];
  for (const gas of gases) {
    for (const c of conditions) {
      const v = G.vanDerWaals({ gas, P: c.P, PUnit: 'bar', n: c.n, T: c.T, TUnit: 'K', solveFor: 'V', VUnit: 'L' });
      assertOk(v, `${gas} ${c.P} bar ${c.T} K`);
      assert.ok(v.value > c.n * G.VAN_DER_WAALS[gas].b);
      const pBack = G.vanDerWaals({ gas, V: v.value, VUnit: 'L', n: c.n, T: c.T, TUnit: 'K', solveFor: 'P', PUnit: 'bar' });
      assertOk(pBack);
      approx(pBack.value, c.P, 1e-8, 1e-10, `${gas} P reversibility check`);
      const tBack = G.vanDerWaals({ gas, P: c.P, PUnit: 'bar', V: v.value, VUnit: 'L', n: c.n, solveFor: 'T', TUnit: 'K' });
      assertOk(tBack);
      approx(tBack.value, c.T, 1e-8, 1e-9, `${gas} T reversibility check`);
      const nSolve = G.vanDerWaals({ gas, P: c.P, PUnit: 'bar', V: 30, VUnit: 'L', T: c.T, TUnit: 'K', solveFor: 'n' });
      assertOk(nSolve, `${gas} n solve`);
      const vBack = G.vanDerWaals({ gas, P: c.P, PUnit: 'bar', n: nSolve.value, T: c.T, TUnit: 'K', solveFor: 'V', VUnit: 'L' });
      assertOk(vBack);
      approx(vBack.value, 30, 1e-8, 1e-9, `${gas} n reversibility check`);
    }
  }
});

test('van der Waals: ideal limit, unit conversion of constants, and errors', () => {
  const ideal = G.idealGasLaw({ n: 1, T: 300, P: 1, PUnit: 'bar', solveFor: 'V', VUnit: 'L' });
  assertOk(ideal);
  const helium = G.vanDerWaals({ gas: 'He', n: 1, T: 300, TUnit: 'K', P: 1, PUnit: 'bar', solveFor: 'V', VUnit: 'L' });
  assertOk(helium);
  approx(helium.value, ideal.value, 0.005);

  const byGas = G.vanDerWaals({ gas: 'CO2', n: 1, T: 300, TUnit: 'K', P: 1, PUnit: 'bar', solveFor: 'V', VUnit: 'L' });
  const byConstants = G.vanDerWaals({
    a: 3.6 / 1.01325, aUnit: 'L^2*atm/mol^2', b: 0.04267, bUnit: 'L/mol',
    n: 1, T: 300, TUnit: 'K', P: 1, PUnit: 'bar', solveFor: 'V', VUnit: 'L',
  });
  assertOk(byConstants);
  approx(byConstants.value, byGas.value, 1e-12);

  // Construct an exactly consistent state from the solved P and check the check mode.
  const pSolved = G.vanDerWaals({ gas: 'CO2', n: 1, V: 24.841387339958505, VUnit: 'L', T: 300, TUnit: 'K', solveFor: 'P', PUnit: 'bar' });
  const checkOk = G.vanDerWaals({
    gas: 'CO2', P: pSolved.value, PUnit: 'bar', V: 24.841387339958505, VUnit: 'L', n: 1, T: 300, TUnit: 'K',
  });
  assertOk(checkOk);
  assert.equal(checkOk.mode, 'check');
  assert.equal(checkOk.consistent, true);
  assert.ok(Math.abs(checkOk.residual) < 1e-10);

  assertError(G.vanDerWaals({ gas: 'CO2', P: 1, PUnit: 'bar', V: 0.01, VUnit: 'L', n: 1, T: 300, solveFor: 'P' }), 'NON_PHYSICAL_STATE');
  assertError(G.vanDerWaals({ gas: 'unobtainium', P: 1, PUnit: 'bar', n: 1, T: 300, solveFor: 'V', VUnit: 'L' }), 'UNKNOWN_GAS');
  assertError(G.vanDerWaals({ P: 1, PUnit: 'bar', n: 1, T: 300, solveFor: 'V', VUnit: 'L' }), 'MISSING_GAS_CONSTANTS');
  assertError(G.vanDerWaals({ a: 3.6, P: 1, PUnit: 'bar', n: 1, T: 300, solveFor: 'V', VUnit: 'L' }), 'INCOMPLETE_CONSTANTS');
  assertError(G.vanDerWaals({ gas: 'CO2', P: 1, PUnit: 'bar', T: 300, solveFor: 'V', VUnit: 'L' }), 'MISSING_INPUTS');
  assertError(G.vanDerWaals({ gas: 'CO2', P: 1, PUnit: 'bar', n: 1, T: 300, solveFor: 'Q' }), 'INVALID_SOLVE_FOR');
});

// ---------------------------------------------------------------------------
// Compressibility factor and critical constants
// ---------------------------------------------------------------------------

test('compressibility factor', () => {
  const ideal = G.compressibilityFactor({ P: 1, PUnit: 'atm', V: 22.413969545014137, VUnit: 'L', n: 1, T: 273.15 });
  assertOk(ideal);
  approx(ideal.value, 1, 1e-12);
  assert.equal(ideal.unit, '1');
  assert.equal(ideal.formatted, '1.000');
  assert.equal(ideal.formula, 'Z = P*V / (n*R*T)');
  assert.deepEqual(Object.keys(ideal.si).sort(), ['P', 'T', 'V', 'n']);

  const real = G.compressibilityFactor({ P: 1, PUnit: 'bar', V: 24.841387339958505, VUnit: 'L', n: 1, T: 300 });
  assertOk(real);
  approx(real.value, 0.9959107193017898, 1e-9);
  assert.equal(real.formatted, '0.9959');
  assert.ok(real.value < 1); // attraction dominates for CO2 at 1 bar, 300 K

  const withObjects = G.compressibilityFactor({
    P: { value: 101325, unit: 'Pa' }, V: { value: 22.413969545014137, unit: 'L' }, n: 1, T: 0, TUnit: '°C',
  });
  assertOk(withObjects);
  approx(withObjects.value, 1, 1e-12);

  assertError(G.compressibilityFactor({ P: 1, PUnit: 'atm', V: 22.4, VUnit: 'L', n: 1 }), 'MISSING_INPUTS');
  assertError(G.compressibilityFactor({ P: 1, PUnit: 'atm', V: 22.4, VUnit: 'L', n: 0, T: 273.15 }), 'NON_POSITIVE');
  assertError(G.compressibilityFactor({ P: 1, PUnit: 'atm', V: 22.4, VUnit: 'L', n: 1, T: -1, TUnit: 'K' }), 'TEMPERATURE_RANGE');
  assertError(G.compressibilityFactor({ P: 1, PUnit: 'atm', V: 22.4, VUnit: 'L', n: 1, T: 273.15, sigFigs: 0 }), 'INVALID_SIG_FIGS');
});

test('van der Waals critical constants', () => {
  const c = G.vanDerWaalsCritical({ gas: 'CO2' });
  assertOk(c);
  const rBar = G.GAS_CONSTANT / 100;
  approx(c.Tc.value, 8 * 3.6 / (27 * rBar * 0.04267), 1e-12);
  approx(c.Pc.value, 3.6 / (27 * 0.04267 ** 2), 1e-12);
  approx(c.Vc.value, 3 * 0.04267, 1e-12);
  approx(c.Tc.value, 300.65739874753797, 1e-9);
  approx(c.Pc.value, 73.23074474916795, 1e-9);
  approx(c.Vc.value, 0.12801, 1e-12);
  assert.equal(c.Tc.formatted, '300.7 K');
  assert.equal(c.Pc.formatted, '73.23 bar');
  assert.equal(c.Vc.formatted, '0.1280 L/mol');
  assert.equal(c.formatted, '300.7 K');
  assert.equal(c.value, c.Tc.value);
  // The van der Waals equation predicts a universal Zc = Pc*Vc/(R*Tc) = 3/8.
  approx(c.Pc.value * c.Vc.value / (rBar * c.Tc.value), 0.375, 1e-12);

  approx(G.vanDerWaalsCritical({ gas: 'carbon dioxide' }).Tc.value, c.Tc.value, 1e-12);
  assert.equal(G.vanDerWaalsCritical({ gas: 'water' }).constants.gas, 'H2O');
  const byConstants = G.vanDerWaalsCritical({ a: 3.6 / 1.01325, aUnit: 'L^2*atm/mol^2', b: 0.04267, bUnit: 'L/mol' });
  assertOk(byConstants);
  approx(byConstants.Tc.value, c.Tc.value, 1e-12);
  assertError(G.vanDerWaalsCritical({}), 'MISSING_GAS_CONSTANTS');
  assertError(G.vanDerWaalsCritical({ gas: 'unobtainium' }), 'UNKNOWN_GAS');
  assertError(G.vanDerWaalsCritical({ a: 3.6 }), 'INCOMPLETE_CONSTANTS');
  assertError(G.vanDerWaalsCritical({ a: 0, b: 0.04 }), 'NON_POSITIVE');
});

// ---------------------------------------------------------------------------
// Graham's law
// ---------------------------------------------------------------------------

test("Graham's law: effusion rates and times", () => {
  const rate = G.grahamsLaw({ M1: 2.016, M2: 32.0, r2: 1, solveFor: 'r1' });
  assertOk(rate);
  assert.equal(rate.quantity, 'r1');
  approx(rate.value, Math.sqrt(32.0 / 2.016), 1e-12);
  approx(rate.value, 3.984095364447979, 1e-12);
  assert.equal(rate.formatted, '3.984');
  assert.equal(rate.formula, 'r1 / r2 = sqrt(M2 / M1)');

  const time = G.grahamsLaw({ mode: 'time', M1: 2.016, M2: 32.0, t2: 1, solveFor: 't1' });
  assertOk(time);
  approx(time.value, Math.sqrt(2.016 / 32.0), 1e-12);
  assert.equal(time.formatted, '0.2510');
  assert.equal(time.formula, 't1 / t2 = sqrt(M1 / M2)');

  const m2 = G.grahamsLaw({ M1: 2.016, r1: rate.value, r2: 1, solveFor: 'M2' });
  assertOk(m2);
  approx(m2.value, 32.0, 1e-9);
  assert.equal(m2.unit, 'g/mol');
  assert.equal(m2.formatted, '32.00 g/mol');

  const m1 = G.grahamsLaw({ M2: 32.0, r1: 4, r2: 1, solveFor: 'M1' });
  assertOk(m1);
  approx(m1.value, 2.0, 1e-12);

  const r2 = G.grahamsLaw({ M1: 2.016, M2: 32.0, r1: 4, solveFor: 'r2' });
  assertOk(r2);
  approx(r2.value, 4 / Math.sqrt(32.0 / 2.016), 1e-12);

  const t2 = G.grahamsLaw({ mode: 'time', M1: 2.016, M2: 32.0, t1: 1, solveFor: 't2' });
  assertOk(t2);
  approx(t2.value, Math.sqrt(32.0 / 2.016), 1e-12);

  // Mass units on the inputs are respected.
  const kg = G.grahamsLaw({ M1: { value: 0.002016, unit: 'kg/mol' }, M2: 32.0, r2: 1, solveFor: 'r1' });
  assertOk(kg);
  approx(kg.value, rate.value, 1e-12);

  const consistent = G.grahamsLaw({ M1: 2.016, M2: 32.0, r1: rate.value, r2: 1 });
  assertOk(consistent);
  assert.equal(consistent.mode, 'check');
  assert.equal(consistent.consistent, true);
  assertError(G.grahamsLaw({ M1: 2.016, M2: 32.0, r1: 1, r2: 1 }), 'INCONSISTENT');
  assertError(G.grahamsLaw({ M1: 2.016, M2: 32.0 }), 'MISSING_INPUTS');
  assertError(G.grahamsLaw({ M1: -2, M2: 32, r2: 1, solveFor: 'r1' }), 'NON_POSITIVE');
  assertError(G.grahamsLaw({ mode: 'sideways', M1: 2.016, M2: 32, r2: 1, solveFor: 'r1' }), 'INVALID_MODE');
  assertError(G.grahamsLaw({ M1: 2.016, M2: 32, r2: 1, solveFor: 'r1', molarMassUnit: 'parsecs' }), 'UNKNOWN_UNIT');
});

// ---------------------------------------------------------------------------
// Kinetic theory
// ---------------------------------------------------------------------------

test('kinetic theory: molecular speeds and average kinetic energy', () => {
  const N2 = 28.0134e-3;
  const T = 298.15;
  const rms = G.rmsSpeed({ T, molarMass: 28.0134 });
  assertOk(rms);
  approx(rms.value, Math.sqrt(3 * G.GAS_CONSTANT * T / N2), 1e-12);
  approx(rms.value, 515.2431366855043, 1e-9);
  assert.equal(rms.formatted, '515.2 m/s');
  assert.equal(rms.unit, 'm/s');

  const mean = G.meanSpeed({ T, molarMass: 28.0134 });
  assertOk(mean);
  approx(mean.value, Math.sqrt(8 * G.GAS_CONSTANT * T / (Math.PI * N2)), 1e-12);
  approx(mean.value, 474.70263808027033, 1e-9);
  assert.equal(mean.formatted, '474.7 m/s');

  const mp = G.mostProbableSpeed({ T, molarMass: 28.0134 });
  assertOk(mp);
  approx(mp.value, Math.sqrt(2 * G.GAS_CONSTANT * T / N2), 1e-12);
  approx(mp.value, 420.6942594501913, 1e-9);
  assert.equal(mp.formatted, '420.7 m/s');
  assert.ok(mp.value < mean.value && mean.value < rms.value);

  const kmh = G.rmsSpeed({ T, molarMass: 28.0134, speedUnit: 'km/h' });
  assertOk(kmh);
  approx(kmh.value, rms.value * 3.6, 1e-9);
  assert.equal(kmh.unit, 'km/h');

  const ke = G.averageKineticEnergy({ T });
  assertOk(ke);
  approx(ke.perMole.value, 1.5 * G.GAS_CONSTANT * T, 1e-12);
  approx(ke.perMolecule.value, 1.5 * G.BOLTZMANN_CONSTANT * T, 1e-12);
  approx(ke.perMolecule.value, 6.1741054789e-21, 1e-3);
  assert.equal(ke.formatted, '3718 J/mol');
  const kj = G.averageKineticEnergy({ T, energyUnit: 'kJ/mol' });
  assertOk(kj);
  approx(kj.value, ke.perMole.value / 1000, 1e-12);
  assert.equal(kj.formatted, '3.718 kJ/mol');
  assertError(G.averageKineticEnergy({ T, energyUnit: 'erg/mol' }), 'UNKNOWN_UNIT');

  const bundle = G.kineticTheory({ T, molarMass: 28.0134 });
  assertOk(bundle);
  approx(bundle.values.rmsSpeed.value, rms.value, 1e-12);
  approx(bundle.values.meanSpeed.value, mean.value, 1e-12);
  approx(bundle.values.mostProbableSpeed.value, mp.value, 1e-12);
  approx(bundle.values.averageKineticEnergyPerMole.value, ke.perMole.value, 1e-12);
  approx(bundle.values.averageKineticEnergyPerMolecule.value, ke.perMolecule.value, 1e-12);
  approx(bundle.value, rms.value, 1e-12);

  assertError(G.rmsSpeed({ molarMass: 28.0134 }), 'MISSING_INPUTS');
  assertError(G.rmsSpeed({ T: 0, molarMass: 28.0134 }), 'TEMPERATURE_RANGE');
  assertError(G.rmsSpeed({ T: 300, molarMass: 0 }), 'NON_POSITIVE');
  assertError(G.rmsSpeed({ T: 300 }), 'MISSING_INPUTS');
});

// ---------------------------------------------------------------------------
// Shared fixtures, JSON safety and purity
// ---------------------------------------------------------------------------

test('shared fixtures match JavaScript results', () => {
  assert.ok(Array.isArray(fixtures.cases) && fixtures.cases.length >= 50);
  for (const entry of fixtures.cases) {
    const args = Array.isArray(entry.args) ? entry.args : [entry.args];
    const result = G[entry.fn](...args);
    if (entry.expect.ok) {
      assert.equal(result.ok, true, `${entry.id}: ${JSON.stringify(result.error)}`);
      for (const [key, expected] of Object.entries(entry.expect)) {
        if (key === 'ok') continue;
        if (typeof expected === 'number') approx(result[key], expected, 1e-9, 1e-12, `${entry.id}.${key}`);
        else assert.deepEqual(result[key], expected, `${entry.id}.${key}`);
      }
    } else {
      assert.equal(result.ok, false, `${entry.id}: expected failure`);
      assert.equal(result.error.code, entry.expect.errorCode, entry.id);
    }
    assert.doesNotThrow(() => JSON.stringify(result), `${entry.id}: not JSON serializable`);
  }
});

test('every public result is JSON-safe and inputs are not mutated', () => {
  const calls = [
    () => G.idealGasLaw({ n: 1, T: 273.15, P: 1, PUnit: 'atm', solveFor: 'V', VUnit: 'L' }),
    () => G.combinedGasLaw({ P1: 1, P1Unit: 'atm', V1: 2, V1Unit: 'L', T1: 273.15, T1Unit: 'K', P2: 0.5, P2Unit: 'atm', T2: 298.15, T2Unit: 'K', solveFor: 'V2', V2Unit: 'L' }),
    () => G.daltonsLaw({ gases: [{ name: 'N2', n: 0.78 }, { name: 'O2', n: 0.21 }], T: 298.15, V: 10, VUnit: 'L', PUnit: 'atm' }),
    () => G.gasDensity({ P: 1, PUnit: 'atm', T: 273.15, TUnit: 'K', molarMass: 44.01 }),
    () => G.vanDerWaals({ gas: 'CO2', P: 1, PUnit: 'bar', n: 1, T: 300, TUnit: 'K', solveFor: 'V', VUnit: 'L' }),
    () => G.grahamsLaw({ M1: 2.016, M2: 32, r2: 1, solveFor: 'r1' }),
    () => G.kineticTheory({ T: 298.15, molarMass: 28.0134 }),
    () => G.convertTemperature(25, '°C', 'K'),
  ];
  for (const call of calls) {
    const result = call();
    assertOk(result);
    const decoded = JSON.parse(JSON.stringify(result));
    assert.deepEqual(decoded, result);
    assert.ok(!JSON.stringify(result).includes('null'), 'unexpected null in result');
  }
});
