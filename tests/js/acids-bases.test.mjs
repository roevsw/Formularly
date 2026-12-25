import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { spawnSync } from 'node:child_process';

import * as AB from '../../app/js/core/acids_bases.js';
import { ACIDS_BASE_DATA } from '../../app/js/core/acids_bases_data.js';

const DIR = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..');
const readJson = (rel) => JSON.parse(fs.readFileSync(path.join(DIR, rel), 'utf8'));
const VECTORS = readJson('tests/parity_vectors.json');
const fixed6 = (v) => Number(v.toFixed(6));

function approx(actual, expected, tol, msg) {
  assert.ok(
    typeof actual === 'number' && Number.isFinite(actual),
    `${msg || 'value'}: expected a finite number, got ${actual}`
  );
  assert.ok(
    Math.abs(actual - expected) <= tol,
    `${msg || 'value'}: |${actual} - ${expected}| = ${Math.abs(actual - expected)} > ${tol}`
  );
}

function project(value) {
  if (Array.isArray(value)) return value.map(project);
  if (value && typeof value === 'object') {
    const out = {};
    for (const k of Object.keys(value).sort()) {
      if (k === 'steps' || k === 'assumptions' || k === 'method') continue;
      if (value[k] === undefined) continue;
      out[k] = project(value[k]);
    }
    return out;
  }
  return value;
}

function compareDeep(expected, actual, pathName = '') {
  if (typeof expected === 'boolean' || typeof actual === 'boolean') {
    if (expected !== actual) return `${pathName}: ${expected} != ${actual}`;
    return null;
  }
  if (typeof expected === 'number' && typeof actual === 'number') {
    if (Number.isNaN(expected) && Number.isNaN(actual)) return null;
    const scale = Math.max(Math.abs(expected), Math.abs(actual), 1e-12);
    if (Math.abs(expected - actual) > 1e-7 * scale + 1e-15) {
      return `${pathName}: ${expected} != ${actual}`;
    }
    return null;
  }
  if (expected && actual && typeof expected === 'object' && typeof actual === 'object') {
    if (Array.isArray(expected) !== Array.isArray(actual)) return `${pathName}: array/object mismatch`;
    if (Array.isArray(expected)) {
      if (expected.length !== actual.length) return `${pathName}: length ${expected.length} != ${actual.length}`;
      for (let i = 0; i < expected.length; i++) {
        const err = compareDeep(expected[i], actual[i], `${pathName}[${i}]`);
        if (err) return err;
      }
      return null;
    }
    const ek = Object.keys(expected).sort();
    const ak = Object.keys(actual).sort();
    if (ek.join('|') !== ak.join('|')) return `${pathName}: keys ${ek.join(',')} != ${ak.join(',')}`;
    for (const k of ek) {
      const err = compareDeep(expected[k], actual[k], `${pathName}.${k}`);
      if (err) return err;
    }
    return null;
  }
  if (expected !== actual) return `${pathName}: ${JSON.stringify(expected)} != ${JSON.stringify(actual)}`;
  return null;
}

// ---------------------------------------------------------------------------
// Reference data
// ---------------------------------------------------------------------------

test('reference data: structure, counts and provenance', () => {
  assert.ok(AB.ACIDS.length >= 40, `acids: ${AB.ACIDS.length}`);
  assert.ok(AB.BASES.length >= 20, `bases: ${AB.BASES.length}`);
  assert.ok(AB.INDICATORS.length >= 15, `indicators: ${AB.INDICATORS.length}`);
  assert.ok(Array.isArray(AB.DATA_SOURCES) && AB.DATA_SOURCES.length >= 3);
  for (const src of AB.DATA_SOURCES) {
    assert.ok(src.id && src.citation && src.licence, 'source entry needs id, citation and licence');
    assert.ok(src.citation.length > 20);
  }
  for (const list of [AB.ACIDS, AB.BASES, AB.INDICATORS]) {
    const ids = new Set();
    for (const rec of list) {
      assert.ok(rec.id && !ids.has(rec.id), `duplicate or missing id ${rec.id}`);
      ids.add(rec.id);
      assert.ok(rec.name, `missing name on ${rec.id}`);
      assert.ok(['crc97', 'vogel', 'harned-owen', 'iupac'].includes(rec.source), `unexpected source on ${rec.id}`);
    }
  }
  for (const rec of [...AB.ACIDS, ...AB.BASES]) {
    assert.ok(rec.formula, `missing formula on ${rec.id}`);
  }
  for (const acid of AB.ACIDS) {
    assert.ok(Array.isArray(acid.pKa) && acid.pKa.length >= 1, `pKa array on ${acid.id}`);
    assert.equal(acid.protons, acid.pKa.length);
    for (const p of acid.pKa) {
      assert.ok(p === null || (typeof p === 'number' && Number.isFinite(p)), `pKa entry on ${acid.id}`);
    }
    const finite = acid.pKa.filter((p) => p !== null);
    for (let i = 1; i < finite.length; i++) {
      assert.ok(finite[i] > finite[i - 1], `pKa values should increase on ${acid.id}`);
    }
  }
  for (const base of AB.BASES) {
    assert.ok(Array.isArray(base.pKb) && base.pKb.length === 1, `pKb array on ${base.id}`);
    for (const p of base.pKb) {
      assert.ok(p === null || (typeof p === 'number' && Number.isFinite(p)), `pKb entry on ${base.id}`);
    }
  }
  for (const ind of AB.INDICATORS) {
    const [lo, hi] = ind.range;
    assert.ok(lo < hi, `range order on ${ind.id}`);
    approx(ind.pKa, (lo + hi) / 2, 1e-9, `${ind.id} pKa midpoint`);
    for (const key of ['acidColor', 'baseColor']) {
      assert.ok(/^#[0-9A-F]{6}$/.test(ind[key].hex), `hex colour on ${ind.id}`);
      assert.equal(ind[key].rgb.length, 3);
      for (const channel of ind[key].rgb) {
        assert.ok(Number.isInteger(channel) && channel >= 0 && channel <= 255);
      }
    }
  }
});

test('reference data: generated module matches the shared JSON file', () => {
  const json = readJson('data/acids_bases.json');
  assert.deepEqual(ACIDS_BASE_DATA, json);
  assert.deepEqual(AB.META, json.meta);
  assert.equal(AB.KW_25, 1e-14);
  assert.equal(AB.P_KW_25, 14);
});

test('reference data: lookup by id, name, formula, alias and case', () => {
  for (const query of ['acetic-acid', 'Acetic Acid', 'CH3COOH', 'ethanoic acid', '  HC2H3O2  ']) {
    assert.equal(AB.getAcid(query).id, 'acetic-acid', query);
  }
  assert.equal(AB.getAcid('sulfuric acid').id, 'sulfuric-acid');
  assert.equal(AB.getAcid('H2SO4').id, 'sulfuric-acid');
  assert.equal(AB.getAcid('not-a-real-acid'), null);
  assert.equal(AB.getBase('NH3').id, 'ammonia');
  assert.equal(AB.getBase('ammonia').id, 'ammonia');
  assert.equal(AB.getBase('sodium hydroxide').id, 'sodium-hydroxide');
  assert.equal(AB.getBase('not-a-real-base'), null);
  assert.equal(AB.getIndicator('phenolphthalein').id, 'phenolphthalein');
  assert.equal(AB.getIndicator('methyl orange').id, 'methyl-orange');
  assert.equal(AB.getIndicator('unknown indicator'), null);
  const copy = AB.listAcids();
  copy[0].pKa[0] = 123;
  assert.notEqual(AB.ACIDS[0].pKa[0], 123);
  assert.ok(AB.listBases().length === AB.BASES.length);
  assert.ok(AB.listIndicators().length === AB.INDICATORS.length);
});

test('reference data: conjugate Ka/Kb pairs sum to pKw', () => {
  const pairs = [
    ['ammonium', 9.25, 'ammonia', 4.75],
    ['acetic-acid', 4.7447, 'acetate', 9.2553],
    ['carbonic-acid', 10.33, 'carbonate', 3.67],
    ['carbonic-acid', 6.35, 'bicarbonate', 7.65],
    ['phosphoric-acid', 12.35, 'phosphate', 1.65],
    ['phosphoric-acid', 7.20, 'hydrogen-phosphate', 6.80],
    ['phosphoric-acid', 2.15, 'dihydrogen-phosphate', 11.85],
    ['hydrofluoric-acid', 3.17, 'fluoride', 10.83],
    ['hydrocyanic-acid', 9.21, 'cyanide', 4.79],
    ['hypochlorous-acid', 7.52, 'hypochlorite', 6.48],
    ['nitrous-acid', 3.35, 'nitrite', 10.65],
    ['formic-acid', 3.745, 'formate', 10.25],
    ['benzoic-acid', 4.204, 'benzoate', 9.80],
    ['sulfurous-acid', 7.20, 'sulfite', 6.80],
    ['oxalic-acid', 4.19, 'oxalate', 9.81],
    ['citric-acid', 6.40, 'citrate', 7.60],
    ['pyridinium', 5.23, 'pyridine', 8.77],
    ['anilinium', 4.60, 'aniline', 9.40],
    ['methylammonium', 10.64, 'methylamine', 3.36],
    ['ethylammonium', 10.75, 'ethylamine', 3.25],
    ['dimethylammonium', 10.73, 'dimethylamine', 3.27],
    ['trimethylammonium', 9.81, 'trimethylamine', 4.19],
  ];
  for (const [acidId, pKa, baseId, pKb] of pairs) {
    const acid = AB.ACIDS.find((a) => a.id === acidId);
    const base = AB.BASES.find((b) => b.id === baseId);
    assert.ok(acid && base, `${acidId}/${baseId}`);
    assert.ok(acid.pKa.some((p) => p !== null && Math.abs(p - pKa) < 0.002), `${acidId} pKa ${pKa}`);
    assert.ok(Math.abs(base.pKb[0] - pKb) < 0.002, `${baseId} pKb ${pKb}`);
    approx(pKa + pKb, 14, 0.02, `${acidId}/${baseId}`);
  }
});

// ---------------------------------------------------------------------------
// Constants, conversions and formatting
// ---------------------------------------------------------------------------

test('pH, pOH, [H+] and [OH-] conversions and formatting', () => {
  approx(AB.pKaToKa(4.7447), 1.8e-5, 1e-8);
  approx(AB.kaToPKa(1.8e-5), 4.744727, 1e-5);
  approx(AB.pKbToKb(4.75), 1.778e-5, 1e-8);
  approx(AB.kbToPKb(1.8e-5), 4.744727, 1e-5);
  assert.equal(AB.pKaToKa(null), null);
  assert.equal(AB.kaToPKa(null), null);
  approx(AB.phFromConcentration(0.01), 2, 1e-12);
  approx(AB.concentrationFromPH(2), 0.01, 1e-15);
  approx(AB.pohFromPH(2), 12, 1e-12);
  approx(AB.phFromPOH(3), 11, 1e-12);
  approx(AB.pohFromPH(2, { temperatureC: 50 }), 13.2611 - 2, 0.002);
  assert.equal(AB.formatPH(2.875277, 2), '2.88');
  assert.equal(AB.formatPH(2.875277, 4), '2.8753');
  assert.equal(AB.formatPH(0, 2), '0.00');
  assert.equal(AB.formatPH(-0.0001, 2), '0.00');
  assert.equal(AB.formatPH(2.625, 2), '2.63');
  assert.equal(AB.formatScientific(0.00133267, 3), '1.33e-3');
  assert.equal(AB.formatScientific(12345, 3), '1.23e4');
});

test('water ionization constant varies with temperature', () => {
  approx(AB.pKwAtTemperature(0), 14.94, 0.01);
  assert.equal(AB.pKwAtTemperature(25), 14.0);
  approx(AB.pKwAtTemperature(50), 13.26, 0.01);
  approx(AB.pKwAtTemperature(100), 12.26, 0.01);
  approx(AB.kwAtTemperature(25), 1e-14, 1e-26);
  approx(AB.kwAtTemperature(50), 5.5e-14, 3e-15);
  assert.throws(() => AB.pKwAtTemperature(-1), RangeError);
  assert.throws(() => AB.pKwAtTemperature(101), RangeError);
  assert.throws(() => AB.pKwAtTemperature('25'), TypeError);
});

// ---------------------------------------------------------------------------
// Strong and weak acids and bases
// ---------------------------------------------------------------------------

test('reference value: 0.010 M HCl gives pH 2.00', () => {
  const r = AB.strongAcidPH({ concentration: 0.010, formula: 'HCl' });
  assert.equal(r.ok, true);
  assert.equal(r.pHFormatted, '2.00');
  approx(r.pH, 2.0, 1e-6);
  approx(r.h, 0.01, 1e-6);
  approx(r.pOH, 12.0, 1e-6);
  approx(r.h * r.oh, r.kw, 1e-18);
  assert.ok(r.steps.length >= 3);
  assert.ok(r.steps.every((s) => s.title && s.detail));
});

test('strong acids include water autoionization in very dilute solutions', () => {
  const dilute = AB.strongAcidPH({ concentration: 1e-8 });
  assert.equal(dilute.ok, true);
  approx(dilute.pH, 6.978, 0.005);
  assert.equal(dilute.pHFormatted, '6.98');
  const water = AB.strongAcidPH({ concentration: 0 });
  assert.equal(water.pHFormatted, '7.00');
  assert.ok(water.warnings.length >= 1);
  const custom = AB.strongAcidPH({ concentration: 0.01, temperatureC: 50 });
  assert.equal(custom.pHFormatted, '2.00');
  approx(custom.pKw, 13.2611, 0.002);
  approx(custom.pOH, 11.2611, 0.002);
});

test('strong bases: NaOH and Ca(OH)2', () => {
  const naoh = AB.strongBasePH({ concentration: 0.010 });
  assert.equal(naoh.pHFormatted, '12.00');
  approx(naoh.pH, 12.0, 1e-6);
  const ca = AB.strongBasePH({ concentration: 0.010, ohCount: 2 });
  approx(ca.pH, 12.30, 0.01);
  approx(ca.oh, 0.02, 1e-5);
  const dilute = AB.strongBasePH({ concentration: 1e-8 });
  approx(dilute.pH, 7.02, 0.01);
  assert.equal(AB.basePH({ base: 'NaOH', concentration: 0.010 }).pHFormatted, '12.00');
  assert.equal(AB.basePH({ base: 'potassium hydroxide', concentration: 0.010 }).pHFormatted, '12.00');
  assert.equal(AB.basePH({ base: 'Ca(OH)2', concentration: 0.010 }).pHFormatted, '12.30');
  assert.equal(AB.basePH({ base: 'barium hydroxide', concentration: 0.010 }).pHFormatted, '12.30');
});

test('reference value: 0.10 M acetic acid (Ka 1.8e-5) gives pH 2.88 exactly', () => {
  const r = AB.acidPH({ acid: 'acetic-acid', concentration: 0.10 });
  assert.equal(r.ok, true);
  assert.equal(r.kind, 'weak-acid');
  assert.equal(r.pHFormatted, '2.88');
  approx(r.pH, 2.8753, 0.001);
  assert.ok(r.approximations);
  assert.equal(r.approximations.quadratic.pHFormatted, '2.88');
  assert.equal(r.approximations.squareRoot.pHFormatted, '2.87');
  assert.equal(r.approximations.squareRoot.valid, true);
  assert.ok(r.approximations.squareRoot.method.includes('approximation'));
  const ka = Math.pow(10, -AB.getAcid('acetic-acid').pKa[0]);
  approx(ka, 1.8e-5, 1e-9);
  const c = 0.10;
  const x = (-ka + Math.sqrt(ka * ka + 4 * ka * c)) / 2;
  approx(r.h, x, x * 1e-6, 'equilibrium [H+] matches the exact quadratic');
  approx(r.pH, -Math.log10(x), 1e-4);
  approx(r.fractions[0] + r.fractions[1], 1, 1e-12);
  approx(r.h * r.fractions[1] / r.fractions[0], ka, ka * 1e-7, 'Ka expression holds');
  assert.ok(r.percentIonized > 1 && r.percentIonized < 2);
});

test('weak acids: formic, HF, boric, phenol and inline pKa', () => {
  const cases = [
    ['formic-acid', 0.05, 2.54],
    ['hydrofluoric-acid', 0.10, 2.10],
    ['boric-acid', 0.10, 5.12],
    ['phenol', 0.10, 5.51],
    ['hypochlorous-acid', 0.10, 4.24],
    ['benzoic-acid', 0.01, 3.11],
  ];
  for (const [id, c, expected] of cases) {
    const r = AB.acidPH({ acid: id, concentration: c });
    assert.equal(r.ok, true, id);
    approx(r.pH, expected, 0.03, `${id} pH`);
    assert.equal(r.pHFormatted, AB.formatPH(r.pH, 2));
    const pKa = AB.getAcid(id).pKa[0];
    const ka = Math.pow(10, -pKa);
    approx(r.h * r.fractions[1] / r.fractions[0], ka, ka * 1e-7, `${id} Ka`);
  }
  const inline = AB.acidPH({ pKa: AB.getAcid('acetic-acid').pKa[0], concentration: 0.10 });
  assert.equal(inline.pHFormatted, '2.88');
  const inlineKa = AB.acidPH({ ka: 1.8e-5, concentration: 0.10 });
  assert.equal(inlineKa.pHFormatted, '2.88');
  const strongInline = AB.acidPH({ pKa: null, concentration: 0.010 });
  assert.equal(strongInline.kind, 'strong-acid');
  assert.equal(strongInline.pHFormatted, '2.00');
});

test('weak bases: ammonia, methylamine, pyridine and inline Kb', () => {
  const nh3 = AB.basePH({ base: 'ammonia', concentration: 0.10 });
  assert.equal(nh3.ok, true);
  assert.equal(nh3.kind, 'weak-base');
  approx(nh3.pH, 11.122, 0.01);
  assert.equal(nh3.pHFormatted, '11.12');
  approx(nh3.pOH, 2.878, 0.01);
  const kb = Math.pow(10, -AB.getBase('ammonia').pKb[0]);
  approx(nh3.oh * nh3.fractions[0] / nh3.fractions[1], kb, kb * 1e-7, 'Kb expression holds');
  const methylamine = AB.basePH({ base: 'methylamine', concentration: 0.05 });
  approx(methylamine.pH, 11.65, 0.02);
  const pyridine = AB.basePH({ base: 'pyridine', concentration: 0.10 });
  approx(pyridine.pH, 9.115, 0.02);
  const inline = AB.basePH({ pKb: 4.75, concentration: 0.10 });
  assert.equal(inline.pHFormatted, '11.12');
  const inlineKb = AB.basePH({ kb: 1.8e-5, concentration: 0.10 });
  assert.equal(inlineKb.pHFormatted, '11.12');
  const inlineConj = AB.basePH({ pKaConjugate: 9.25, concentration: 0.10 });
  assert.equal(inlineConj.pHFormatted, '11.12');
  const strong = AB.basePH({ base: 'hydroxide', concentration: 0.010 });
  assert.equal(strong.kind, 'strong-base');
  assert.equal(strong.pHFormatted, '12.00');
});

test('polyprotic acids: sulfuric and phosphoric', () => {
  const h2so4 = AB.acidPH({ acid: 'sulfuric-acid', concentration: 0.10 });
  assert.equal(h2so4.kind, 'polyprotic-acid');
  approx(h2so4.pH, 0.96, 0.02);
  assert.ok(h2so4.warnings.some((w) => w.includes('strong first proton')));
  const h3po4 = AB.acidPH({ acid: 'phosphoric-acid', concentration: 0.10 });
  approx(h3po4.pH, 1.63, 0.02);
  assert.equal(h3po4.fractions.length, 4);
  approx(h3po4.fractions.reduce((a, b) => a + b, 0), 1, 1e-12);
  assert.equal(h3po4.dominantIndex, 0);
  const carbonic = AB.acidPH({ acid: 'carbonic-acid', concentration: 0.010 });
  approx(carbonic.pH, 4.18, 0.03);
  const oxalic = AB.acidPH({ acid: 'oxalic-acid', concentration: 0.05 });
  approx(oxalic.pH, 1.49, 0.03);
  const citric = AB.acidPH({ acid: 'citric-acid', concentration: 0.05 });
  approx(citric.pH, 2.24, 0.04);
});

test('acid distribution fractions are normalised and consistent', () => {
  const dist = AB.acidFractions(1e-7, [7.11e-3, 6.32e-8, 4.5e-13]);
  assert.equal(dist.ok, true);
  approx(dist.fractions.reduce((a, b) => a + b, 0), 1, 1e-12);
  assert.equal(dist.dominantIndex, 1);
  const atPka = AB.acidFractions(1.8e-5, [1.8e-5]);
  approx(atPka.fractions[0], 0.5, 1e-12);
  approx(atPka.fractions[1], 0.5, 1e-12);
  assert.equal(atPka.avgDeprotonation, 0.5);
  const err = AB.acidFractions(-1, [1e-5]);
  assert.equal(err.ok, false);
  assert.equal(err.error.code, 'EINVALID_CONCENTRATION');
});

// ---------------------------------------------------------------------------
// Salts and buffers
// ---------------------------------------------------------------------------

test('salt solutions: sodium acetate, ammonium chloride and amphiprotic ions', () => {
  const naac = AB.saltPH({ acid: 'acetic-acid', concentration: 0.10 });
  assert.equal(naac.ok, true);
  assert.equal(naac.kind, 'salt');
  approx(naac.pH, 8.872, 0.02);
  const nh4cl = AB.saltPH({ base: 'ammonia', concentration: 0.10 });
  assert.equal(nh4cl.kind, 'salt-of-weak-base');
  approx(nh4cl.pH, 5.125, 0.02);
  const nahco3 = AB.saltPH({ acid: 'carbonic-acid', concentration: 0.10, protonsRemoved: 1 });
  assert.equal(nahco3.saltType, 'amphiprotic');
  approx(nahco3.pH, 8.34, 0.03);
  approx(nahco3.pH, 0.5 * (6.35 + 10.33), 0.04);
  const na2co3 = AB.saltPH({ acid: 'carbonic-acid', concentration: 0.10, protonsRemoved: 2 });
  approx(na2co3.pH, 11.65, 0.05);
  const nah2po4 = AB.saltPH({ acid: 'phosphoric-acid', concentration: 0.05, protonsRemoved: 1 });
  approx(nah2po4.pH, 4.70, 0.04);
  approx(nah2po4.pH, 0.5 * (2.15 + 7.20), 0.05);
  const na2hpo4 = AB.saltPH({ acid: 'phosphoric-acid', concentration: 0.05, protonsRemoved: 2 });
  approx(na2hpo4.pH, 9.69, 0.06);
  const amph = AB.amphiproticPH({ acid: 'carbonic-acid', concentration: 0.10 });
  approx(amph.pH, nahco3.pH, 1e-9);
  const inline = AB.saltPH({ pKa: AB.getAcid('acetic-acid').pKa[0], concentration: 0.10 });
  approx(inline.pH, naac.pH, 1e-9);
  const noBase = AB.saltPH({ acid: 'phosphoric-acid', concentration: 0.10, protonsRemoved: 0 });
  approx(noBase.pH, AB.acidPH({ acid: 'phosphoric-acid', concentration: 0.10 }).pH, 1e-9);
});

test('buffers: exact solver agrees with Henderson-Hasselbalch and capacity peaks at pKa', () => {
  const buf = AB.bufferPH({ acid: 'acetic-acid', acidConcentration: 0.10, conjugateBaseConcentration: 0.10 });
  assert.equal(buf.ok, true);
  assert.equal(buf.kind, 'buffer');
  assert.equal(buf.pHFormatted, '4.74');
  approx(buf.pH, 4.7449, 0.002);
  assert.ok(buf.hendersonHasselbalch);
  assert.equal(buf.hendersonHasselbalch.pHFormatted, '4.74');
  approx(buf.hendersonHasselbalch.pH, 4.7447, 0.002);
  approx(buf.hendersonHasselbalch.differenceFromExact, buf.pH - buf.hendersonHasselbalch.pH, 1e-9);
  const ratio2 = AB.bufferPH({ acid: 'acetic-acid', acidConcentration: 0.10, conjugateBaseConcentration: 0.20 });
  approx(ratio2.hendersonHasselbalch.pH, 4.7447 + Math.log10(2), 0.002);
  approx(ratio2.pH, ratio2.hendersonHasselbalch.pH, 0.01);
  const phosphate = AB.bufferPH({ acid: 'phosphoric-acid', bufferIndex: 1, acidConcentration: 0.05, conjugateBaseConcentration: 0.05 });
  approx(phosphate.pH, 7.20, 0.03);
  const ammonia = AB.bufferPH({ base: 'ammonia', baseConcentration: 0.10, conjugateAcidConcentration: 0.10 });
  approx(ammonia.pH, 9.2495, 0.01);
  approx(ammonia.hendersonHasselbalch.pH, 9.25, 0.001);
  const degenerate = AB.bufferPH({ acid: 'acetic-acid', acidConcentration: 0.10, conjugateBaseConcentration: 0 });
  assert.equal(degenerate.ok, true);
  assert.equal(degenerate.hendersonHasselbalch, null);
  assert.ok(degenerate.warnings.length >= 1);
  assert.equal(AB.hendersonHasselbalch({ pKa: 4.74, acidConcentration: 0.10, conjugateBaseConcentration: 0.20 }).pHFormatted, '5.04');
  approx(AB.bufferRatio({ pKa: 4.74, pH: 5.04 }).ratio, 10 ** 0.3, 1e-9);
  const capCentre = AB.bufferCapacity({ acid: 'acetic-acid', acidConcentration: 0.10, conjugateBaseConcentration: 0.10 });
  const capEdge = AB.bufferCapacity({ acid: 'acetic-acid', acidConcentration: 0.10, conjugateBaseConcentration: 0.10, pH: 6.74 });
  const capEdge2 = AB.bufferCapacity({ acid: 'acetic-acid', acidConcentration: 0.10, conjugateBaseConcentration: 0.10, pH: 2.74 });
  assert.ok(capCentre.beta > capEdge.beta);
  assert.ok(capCentre.beta > capEdge2.beta);
  approx(capCentre.beta, buf.bufferCapacity, 1e-9);
  approx(capCentre.beta, Math.LN10 * 0.2 * 0.25, 0.005);
});

test('preparing buffers hits the target pH and preserves the total concentration', () => {
  const prep = AB.prepareBuffer({ acid: 'acetic-acid', targetPH: 5.0, totalConcentration: 0.10 });
  assert.equal(prep.ok, true);
  assert.equal(prep.exactRefined, true);
  assert.equal(prep.pHFormatted, '5.00');
  approx(prep.acidConcentration + prep.conjugateBaseConcentration, 0.10, 1e-9);
  approx(prep.ratio, 10 ** (5.0 - 4.7447), 0.02);
  const check = AB.bufferPH({
    acid: 'acetic-acid',
    acidConcentration: prep.acidConcentration,
    conjugateBaseConcentration: prep.conjugateBaseConcentration,
  });
  approx(check.pH, 5.0, 0.005);
  const basePrep = AB.prepareBuffer({ base: 'ammonia', targetPH: 9.0, totalConcentration: 0.20 });
  assert.equal(basePrep.ok, true);
  approx(basePrep.pH, 9.0, 0.005);
  approx(basePrep.acidConcentration + basePrep.conjugateBaseConcentration, 0.20, 1e-9);
  const phosphate = AB.prepareBuffer({ acid: 'phosphoric-acid', bufferIndex: 1, targetPH: 7.2, totalConcentration: 0.05 });
  assert.equal(phosphate.pHFormatted, '7.20');
  approx(phosphate.pH, 7.2, 0.005);
});

// ---------------------------------------------------------------------------
// Mixing and dilution
// ---------------------------------------------------------------------------

test('mixing strong and weak acids with strong bases', () => {
  const eq = AB.mixStrongAcidBase({ acidConcentration: 0.10, acidVolumeML: 50, baseConcentration: 0.10, baseVolumeML: 50 });
  assert.equal(eq.region, 'equivalence');
  assert.equal(eq.pHFormatted, '7.00');
  approx(eq.pH, 7, 1e-6);
  const excessBase = AB.mixStrongAcidBase({ acidConcentration: 0.10, acidVolumeML: 50, baseConcentration: 0.10, baseVolumeML: 60 });
  assert.equal(excessBase.region, 'base-excess');
  approx(excessBase.pH, 11.96, 0.01);
  const excessAcid = AB.mixStrongAcidBase({ acidConcentration: 0.10, acidVolumeML: 30, baseConcentration: 0.10, baseVolumeML: 10 });
  assert.equal(excessAcid.region, 'acid-excess');
  approx(excessAcid.pH, 1.30, 0.01);
  const diprotic = AB.mixStrongAcidBase({
    acidConcentration: 0.05,
    acidVolumeML: 50,
    acidProtons: 2,
    baseConcentration: 0.10,
    baseVolumeML: 50,
  });
  assert.equal(diprotic.region, 'equivalence');
  assert.equal(diprotic.pHFormatted, '7.00');
  const half = AB.mixAcidWithStrongBase({
    acid: 'acetic-acid',
    acidConcentration: 0.10,
    acidVolumeML: 25,
    baseConcentration: 0.10,
    baseVolumeML: 12.5,
  });
  assert.equal(half.ok, true);
  approx(half.pH, 4.75, 0.02);
  assert.equal(half.region, 'acid-excess');
  const eqWeak = AB.mixAcidWithStrongBase({
    acid: 'acetic-acid',
    acidConcentration: 0.10,
    acidVolumeML: 25,
    baseConcentration: 0.10,
    baseVolumeML: 25,
  });
  assert.equal(eqWeak.region, 'equivalence');
  approx(eqWeak.pH, 8.72, 0.02);
  const litres = AB.mixAcidWithStrongBase({
    acid: 'acetic-acid',
    acidConcentration: 0.10,
    acidVolumeML: 0.025,
    baseConcentration: 0.10,
    baseVolumeML: 0.0125,
    volumeUnit: 'L',
  });
  approx(litres.pH, half.pH, 1e-9);
});

test('mixing weak bases with strong acids', () => {
  const half = AB.mixBaseWithStrongAcid({
    base: 'ammonia',
    baseConcentration: 0.10,
    baseVolumeML: 25,
    acidConcentration: 0.10,
    acidVolumeML: 12.5,
  });
  assert.equal(half.ok, true);
  approx(half.pH, 9.25, 0.02);
  const eq = AB.mixBaseWithStrongAcid({
    base: 'ammonia',
    baseConcentration: 0.10,
    baseVolumeML: 25,
    acidConcentration: 0.10,
    acidVolumeML: 25,
  });
  assert.equal(eq.region, 'equivalence');
  approx(eq.pH, 5.28, 0.02);
  const strong = AB.mixBaseWithStrongAcid({
    base: 'hydroxide',
    baseConcentration: 0.10,
    baseVolumeML: 25,
    acidConcentration: 0.10,
    acidVolumeML: 35,
  });
  assert.equal(strong.region, 'acid-excess');
  approx(strong.pH, 1.78, 0.02);
});

test('dilution: strong, weak, buffer and pH-described solutions', () => {
  const strong = AB.dilutionPH({ solution: { kind: 'strong-acid', pH: 2.0 }, dilutionFactor: 10 });
  assert.equal(strong.ok, true);
  assert.equal(strong.pHBeforeFormatted, '2.00');
  assert.equal(strong.pHAfterFormatted, '3.00');
  approx(strong.deltaPH, 1.0, 1e-3);
  const strongBase = AB.dilutionPH({ solution: { kind: 'strong-base', pH: 12.0 }, dilutionFactor: 10 });
  assert.equal(strongBase.pHAfterFormatted, '11.00');
  const weak = AB.dilutionPH({ solution: { acid: 'acetic-acid', concentration: 0.10 }, dilutionFactor: 10 });
  assert.equal(weak.pHBeforeFormatted, '2.88');
  approx(weak.pHAfter, 3.38, 0.03);
  const weakFromPH = AB.dilutionPH({ solution: { acid: 'acetic-acid', pH: 2.88 }, dilutionFactor: 10 });
  approx(weakFromPH.pHBefore, 2.88, 0.005);
  approx(weakFromPH.pHAfter, 3.38, 0.03);
  const weakBase = AB.dilutionPH({ solution: { base: 'ammonia', concentration: 0.10 }, dilutionFactor: 10 });
  approx(weakBase.pHBefore, 11.12, 0.01);
  approx(weakBase.pHAfter, 10.63, 0.05);
  const buffer = AB.dilutionPH({
    solution: { buffer: { acid: 'acetic-acid', acidConcentration: 0.10, conjugateBaseConcentration: 0.10 } },
    dilutionFactor: 10,
  });
  approx(buffer.before.pH, buffer.after.pH, 0.01);
  const salt = AB.dilutionPH({ solution: { salt: { acid: 'acetic-acid', concentration: 0.10 } }, dilutionFactor: 10 });
  approx(salt.before.pH, 8.87, 0.02);
  approx(salt.after.pH, 8.38, 0.05);
  const volumes = AB.dilutionPH({ solution: { kind: 'strong-acid', concentration: 0.010 }, initialVolume: 25, finalVolume: 250 });
  approx(volumes.dilutionFactor, 10, 1e-12);
  approx(volumes.pHBefore, 2.0, 1e-5);
  approx(volumes.pHAfter, 3.0, 1e-4);
  const concentrated = AB.dilutionPH({ solution: { kind: 'strong-acid', concentration: 0.001 }, dilutionFactor: 0.1 });
  assert.ok(concentrated.warnings.some((w) => w.includes('concentrated')));
  approx(concentrated.pHAfter, 2.0, 1e-4);
});

// ---------------------------------------------------------------------------
// Titration
// ---------------------------------------------------------------------------

test('titration points: strong acid with strong base', () => {
  const base = {
    analyte: { kind: 'strong-acid' },
    titrant: { kind: 'strong-base' },
    analyteConcentration: 0.10,
    analyteVolumeML: 25,
    titrantConcentration: 0.10,
  };
  const initial = AB.titrationPoint({ ...base, titrantVolumeML: 0 });
  assert.equal(initial.region, 'initial');
  assert.equal(initial.pHFormatted, '1.00');
  const pre = AB.titrationPoint({ ...base, titrantVolumeML: 10 });
  assert.equal(pre.region, 'pre-equivalence');
  approx(pre.pH, 1.37, 0.01);
  const eq = AB.titrationPoint({ ...base, titrantVolumeML: 25 });
  assert.equal(eq.region, 'equivalence');
  assert.equal(eq.pHFormatted, '7.00');
  approx(eq.equivalents, 1, 1e-9);
  approx(eq.equivalentsPerMole, 1, 1e-9);
  const excess = AB.titrationPoint({ ...base, titrantVolumeML: 30 });
  assert.equal(excess.region, 'excess-titrant');
  approx(excess.pH, 11.96, 0.01);
  const eqPH = AB.equivalencePH(base);
  assert.equal(eqPH.ok, true);
  approx(eqPH.pH, eq.pH, 1e-9);
  approx(eqPH.equivalenceVolumeML, 25, 1e-9);
});

test('titration points: weak acid with strong base and key points', () => {
  const base = {
    analyte: { acid: 'acetic-acid' },
    titrant: { kind: 'strong-base' },
    analyteConcentration: 0.10,
    analyteVolumeML: 25,
    titrantConcentration: 0.10,
  };
  const initial = AB.titrationPoint({ ...base, titrantVolumeML: 0 });
  assert.equal(initial.region, 'initial');
  assert.equal(initial.pHFormatted, '2.88');
  const half = AB.titrationPoint({ ...base, titrantVolumeML: 12.5 });
  assert.equal(half.region, 'half-equivalence');
  approx(half.pH, 4.7447, 0.02);
  const eq = AB.titrationPoint({ ...base, titrantVolumeML: 25 });
  assert.equal(eq.region, 'equivalence');
  approx(eq.pH, 8.722, 0.02);
  assert.equal(eq.pHFormatted, '8.72');
  const saltPH = AB.saltPH({ acid: 'acetic-acid', concentration: 0.05 });
  approx(eq.pH, saltPH.pH, 1e-6, 'equivalence point equals the diluted salt solution');
  const after = AB.titrationPoint({ ...base, titrantVolumeML: 26 });
  assert.equal(after.region, 'excess-titrant');
  approx(after.pH, 11.29, 0.02);
  const key = AB.titrationKeyPoints(base);
  assert.equal(key.ok, true);
  assert.deepEqual(key.equivalenceVolumesML.map(fixed6), [25]);
  assert.deepEqual(key.keyPoints.map((k) => k.label), ['initial', 'half-equivalence', 'equivalence']);
  const volumes = key.keyPoints.map((k) => k.volumeML);
  assert.deepEqual(volumes, [0, 12.5, 25]);
  approx(key.keyPoints[0].pH, initial.pH, 1e-9);
  approx(key.keyPoints[2].pH, eq.pH, 1e-9);
  assert.ok(key.keyPoints[2].note.includes('Equivalence'));
});

test('titration curve: monotonic, adaptive and consistent with point solver', () => {
  const params = {
    analyte: { acid: 'acetic-acid' },
    titrant: { kind: 'strong-base' },
    analyteConcentration: 0.10,
    analyteVolumeML: 25,
    titrantConcentration: 0.10,
  };
  const curve = AB.titrationCurve(params);
  assert.equal(curve.ok, true);
  assert.ok(curve.points.length >= 60, `points: ${curve.points.length}`);
  approx(curve.equivalenceVolumeML, 25, 1e-9);
  assert.equal(curve.points[0].volumeML, 0);
  for (let i = 1; i < curve.points.length; i++) {
    assert.ok(curve.points[i].volumeML > curve.points[i - 1].volumeML, 'volumes strictly increase');
    assert.ok(
      curve.points[i].pH >= curve.points[i - 1].pH - 1e-9,
      `pH must not decrease at index ${i}: ${curve.points[i - 1].pH} -> ${curve.points[i].pH}`
    );
  }
  const regions = new Set(curve.points.map((p) => p.region));
  for (const region of ['initial', 'buffer', 'equivalence', 'excess-titrant']) {
    assert.ok(regions.has(region), `curve should include region ${region}`);
  }
  const atEq = curve.points.find((p) => Math.abs(p.volumeML - 25) < 1e-6);
  assert.ok(atEq);
  assert.equal(atEq.pHFormatted, '8.72');
  const probe = AB.titrationPoint({ ...params, titrantVolumeML: 20 });
  const curveProbe = curve.points.find((p) => Math.abs(p.volumeML - 20) < 1e-6);
  assert.ok(curveProbe);
  approx(curveProbe.pH, probe.pH, 1e-9);
  assert.ok(curve.keyPoints.length >= 3);
});

test('titration: weak base analyte and polyprotic acid equivalence points', () => {
  const nh3 = {
    analyte: { base: 'ammonia' },
    titrant: { kind: 'strong-acid' },
    analyteConcentration: 0.10,
    analyteVolumeML: 25,
    titrantConcentration: 0.10,
  };
  const eq = AB.titrationPoint({ ...nh3, titrantVolumeML: 25 });
  assert.equal(eq.region, 'equivalence');
  approx(eq.pH, 5.28, 0.02);
  const half = AB.titrationPoint({ ...nh3, titrantVolumeML: 12.5 });
  assert.equal(half.region, 'half-equivalence');
  approx(half.pH, 9.25, 0.02);
  const curve = AB.titrationCurve({ ...nh3, points: 30 });
  assert.equal(curve.ok, true);
  assert.ok(curve.points.every((p, i, arr) => i === 0 || p.pH <= arr[i - 1].pH + 1e-9));

  const h3po4 = {
    analyte: { acid: 'phosphoric-acid' },
    titrant: { kind: 'strong-base' },
    analyteConcentration: 0.10,
    analyteVolumeML: 25,
    titrantConcentration: 0.10,
  };
  const key = AB.titrationKeyPoints(h3po4);
  assert.equal(key.ok, true);
  assert.deepEqual(key.equivalenceVolumesML.map(fixed6), [25, 50, 75]);
  assert.equal(key.keyPoints.length, 7);
  assert.deepEqual(key.keyPoints.map((k) => k.label), [
    'initial',
    'half-equivalence 1',
    'equivalence 1',
    'half-equivalence 2',
    'equivalence 2',
    'half-equivalence 3',
    'equivalence 3',
  ]);
  const first = key.keyPoints.find((k) => k.label === 'equivalence 1');
  const second = key.keyPoints.find((k) => k.label === 'equivalence 2');
  const third = key.keyPoints.find((k) => k.label === 'equivalence 3');
  approx(first.pH, 4.70, 0.05);
  approx(second.pH, 9.66, 0.08);
  approx(third.pH, 12.18, 0.1);
  assert.equal(first.region, 'equivalence');
  assert.equal(second.region, 'equivalence');
  assert.equal(third.region, 'equivalence');
  const p1 = AB.titrationPoint({ ...h3po4, titrantVolumeML: 25 });
  assert.equal(p1.region, 'equivalence');
  assert.equal(p1.equivalentsPerMole, 1);
  const p2 = AB.titrationPoint({ ...h3po4, titrantVolumeML: 50 });
  assert.equal(p2.region, 'equivalence');
  approx(p2.equivalentsPerMole, 2, 1e-9);
  const curveP = AB.titrationCurve({ ...h3po4, points: 20 });
  assert.equal(curveP.ok, true);
  assert.deepEqual(curveP.equivalenceVolumesML.map(fixed6), [25, 50, 75]);
  assert.equal(curveP.points.filter((p) => p.region === 'equivalence').length, 3);
  const ca = AB.titrationPoint({
    analyte: { kind: 'strong-base', ohCount: 2 },
    titrant: { kind: 'strong-acid' },
    analyteConcentration: 0.05,
    analyteVolumeML: 25,
    titrantConcentration: 0.10,
    titrantVolumeML: 25,
  });
  assert.equal(ca.region, 'equivalence');
  assert.equal(ca.pHFormatted, '7.00');
});

// ---------------------------------------------------------------------------
// Indicators
// ---------------------------------------------------------------------------

test('indicators: colour interpolation, range flags and selection', () => {
  const atPka = AB.indicatorColor('phenolphthalein', 9.15);
  assert.equal(atPka.ok, true);
  approx(atPka.fractionBase, 0.5, 1e-12);
  approx(atPka.fractionAcid, 0.5, 1e-12);
  assert.equal(atPka.inRange, true);
  assert.equal(atPka.color.hex, '#F993C7');
  approx(atPka.color.rgb[0], 249, 1);
  const acid = AB.indicatorColor('phenolphthalein', 2.0);
  assert.ok(acid.fractionBase < 1e-5);
  assert.equal(acid.color.hex, '#FFFFFF');
  assert.equal(acid.inRange, false);
  const base = AB.indicatorColor('phenolphthalein', 12.0);
  assert.ok(base.fractionBase > 0.995);
  assert.equal(base.color.hex, '#F2278E');
  const orange = AB.indicatorColor('methyl orange', 3.0);
  assert.equal(orange.acidColor.name, 'red');
  assert.ok(orange.fractionBase < 0.2);
  const yellow = AB.indicatorColor('methyl orange', 5.0);
  assert.ok(yellow.fractionBase > 0.9);
  const fullyYellow = AB.indicatorColor('methyl orange', 8.0);
  assert.ok(fullyYellow.fractionBase > 0.999);
  assert.equal(fullyYellow.color.hex, '#FFC000');
  const objectForm = AB.indicatorColor({ indicator: 'bromothymol blue', pH: 7.0 });
  assert.equal(objectForm.ok, true);
  assert.equal(objectForm.inRange, true);

  assert.equal(AB.selectIndicator({ pH: 7.0 }).recommended.id, 'bromothymol-blue');
  assert.equal(AB.selectIndicator({ pH: 8.7 }).recommended.id, 'phenolphthalein');
  assert.equal(AB.selectIndicator({ pH: 5.1 }).recommended.id, 'methyl-red');
  assert.equal(AB.selectIndicator({ pH: 3.5 }).recommended.id, 'methyl-orange');
  const nearEdge = AB.selectIndicator({ pH: 14.5 });
  assert.equal(nearEdge.ok, true);
  assert.ok(nearEdge.warnings.length >= 1);
  assert.ok(nearEdge.recommended);
  const fromTitration = AB.selectIndicator({
    analyte: { acid: 'acetic-acid' },
    titrant: { kind: 'strong-base' },
    analyteConcentration: 0.10,
    analyteVolumeML: 25,
    titrantConcentration: 0.10,
  });
  assert.equal(fromTitration.recommended.id, 'phenolphthalein');
  approx(fromTitration.pH, 8.722, 0.02);
  assert.ok(fromTitration.equivalence);
  assert.equal(fromTitration.equivalence.equivalenceVolumeML, 25);
});

// ---------------------------------------------------------------------------
// Errors, steps, invariants and serialisation
// ---------------------------------------------------------------------------

test('validation returns structured errors and never throws', () => {
  const errors = [
    AB.acidPH({ acid: 'not-an-acid', concentration: 0.1 }),
    AB.acidPH({ acid: 'acetic-acid', concentration: -0.1 }),
    AB.acidPH({ acid: 'acetic-acid', concentration: NaN }),
    AB.acidPH({ pKa: [], concentration: 0.1 }),
    AB.acidPH({ pKa: ['nope'], concentration: 0.1 }),
    AB.basePH({ base: 'not-a-base', concentration: 0.1 }),
    AB.basePH({ base: 'ammonia', concentration: -0.1 }),
    AB.strongAcidPH({ concentration: 0.1, temperatureC: 150 }),
    AB.strongAcidPH({}),
    AB.bufferPH({ acid: 'acetic-acid', acidConcentration: 0.1 }),
    AB.bufferPH({ acid: 'acetic-acid', bufferIndex: 1, acidConcentration: 0.1, conjugateBaseConcentration: 0.1 }),
    AB.bufferPH({ base: 'hydroxide', baseConcentration: 0.1, conjugateAcidConcentration: 0.1 }),
    AB.saltPH({ base: 'hydroxide', concentration: 0.1 }),
    AB.saltPH({ acid: 'carbonic-acid', concentration: 0.1, protonsRemoved: 3 }),
    AB.titrationPoint({
      analyte: { acid: 'acetic-acid' },
      titrant: { kind: 'strong-acid' },
      analyteConcentration: 0.1,
      analyteVolumeML: 25,
      titrantConcentration: 0.1,
      titrantVolumeML: 10,
    }),
    AB.titrationPoint({
      analyte: { acid: 'acetic-acid' },
      titrant: { base: 'ammonia' },
      analyteConcentration: 0.1,
      analyteVolumeML: 25,
      titrantConcentration: 0.1,
      titrantVolumeML: 10,
    }),
    AB.titrationCurve({
      analyte: 'not-a-compound',
      titrant: { kind: 'strong-base' },
      analyteConcentration: 0.1,
      analyteVolumeML: 25,
      titrantConcentration: 0.1,
    }),
    AB.titrationCurve({
      analyte: 'acetate',
      titrant: { kind: 'strong-base' },
      analyteConcentration: 0.1,
      analyteVolumeML: 25,
      titrantConcentration: 0.1,
    }),
    AB.dilutionPH({ solution: { kind: 'strong-acid', pH: 9 }, dilutionFactor: 10 }),
    AB.dilutionPH({ solution: { kind: 'strong-acid', concentration: 0.1 }, dilutionFactor: 0 }),
    AB.dilutionPH({ solution: { kind: 'strong-acid', concentration: 0.1 }, dilutionFactor: 10, initialVolume: 10, finalVolume: 100, volumeUnit: 'gallons' }),
    AB.mixAcidWithStrongBase({
      acid: 'acetic-acid',
      acidConcentration: 0.1,
      acidVolumeML: 25,
      baseConcentration: 0.1,
      baseVolumeML: 12.5,
      volumeUnit: 'gallons',
    }),
    AB.indicatorColor('not-an-indicator', 7),
    AB.indicatorColor('phenolphthalein', NaN),
    AB.selectIndicator({ pH: NaN }),
  ];
  for (const r of errors) {
    assert.equal(r.ok, false, JSON.stringify(r));
    assert.equal(typeof r.error.code, 'string');
    assert.ok(r.error.code.length >= 3);
    assert.equal(typeof r.error.message, 'string');
    assert.ok(r.error.message.length > 3);
    assert.ok(Array.isArray(r.warnings));
  }
  assert.equal(AB.acidPH({ acid: 'not-an-acid', concentration: 0.1 }).error.code, 'EUNKNOWN_ACID');
  assert.equal(AB.basePH({ base: 'not-a-base', concentration: 0.1 }).error.code, 'EUNKNOWN_BASE');
  assert.equal(AB.indicatorColor('nope', 7).error.code, 'EUNKNOWN_INDICATOR');
  assert.equal(
    AB.titrationPoint({
      analyte: { acid: 'acetic-acid' },
      titrant: { base: 'ammonia' },
      analyteConcentration: 0.1,
      analyteVolumeML: 25,
      titrantConcentration: 0.1,
      titrantVolumeML: 10,
    }).error.code,
    'EUNSUPPORTED_TITRANT'
  );
});

test('successful results carry worked steps and serialise cleanly to JSON', () => {
  const results = [
    AB.strongAcidPH({ concentration: 0.01 }),
    AB.strongBasePH({ concentration: 0.01 }),
    AB.acidPH({ acid: 'acetic-acid', concentration: 0.1 }),
    AB.acidPH({ acid: 'phosphoric-acid', concentration: 0.1 }),
    AB.basePH({ base: 'ammonia', concentration: 0.1 }),
    AB.saltPH({ acid: 'acetic-acid', concentration: 0.1 }),
    AB.bufferPH({ acid: 'acetic-acid', acidConcentration: 0.1, conjugateBaseConcentration: 0.1 }),
    AB.prepareBuffer({ acid: 'acetic-acid', targetPH: 5.0, totalConcentration: 0.1 }),
    AB.mixStrongAcidBase({ acidConcentration: 0.1, acidVolumeML: 50, baseConcentration: 0.1, baseVolumeML: 50 }),
    AB.dilutionPH({ solution: { kind: 'strong-acid', pH: 2 }, dilutionFactor: 10 }),
    AB.titrationPoint({
      analyte: { acid: 'acetic-acid' },
      titrant: { kind: 'strong-base' },
      analyteConcentration: 0.1,
      analyteVolumeML: 25,
      titrantConcentration: 0.1,
      titrantVolumeML: 12.5,
    }),
    AB.indicatorColor('phenolphthalein', 9.15),
    AB.selectIndicator({ pH: 8.7 }),
  ];
  for (const r of results) {
    assert.equal(r.ok, true);
    assert.ok(Array.isArray(r.steps) && r.steps.length >= 2, `${r.kind} steps`);
    for (const s of r.steps) {
      assert.equal(typeof s.title, 'string');
      assert.ok(s.title.length > 3);
      assert.equal(typeof s.detail, 'string');
      assert.ok(s.detail.length > 10);
      if (s.latex !== undefined) assert.equal(typeof s.latex, 'string');
    }
    const text = JSON.stringify(r);
    assert.ok(!/NaN|Infinity/.test(text), `${r.kind} serialises finite numbers`);
    const parsed = JSON.parse(text);
    assert.equal(parsed.ok, true);
    assert.equal(parsed.pHFormatted, r.pHFormatted);
    assert.equal(parsed.ok, r.ok);
  }
});

test('invariants: pH + pOH = pKw, [H+][OH-] = Kw, monotonic trends and charge balance', () => {
  const acidIds = ['acetic-acid', 'formic-acid', 'hydrofluoric-acid', 'phosphoric-acid', 'sulfuric-acid', 'carbonic-acid'];
  const concentrations = [1e-4, 1e-3, 0.01, 0.1];
  for (const id of acidIds) {
    let previous = Infinity;
    for (const c of concentrations) {
      const r = AB.acidPH({ acid: id, concentration: c });
      approx(r.pH + r.pOH, r.pKw, 1e-8, `${id} pH + pOH`);
      approx(r.h * r.oh, r.kw, r.kw * 1e-8, `${id} Kw`);
      approx(r.fractions.reduce((a, b) => a + b, 0), 1, 1e-12, `${id} fractions`);
      assert.ok(r.pH <= previous + 1e-9, `${id} pH decreases with concentration`);
      previous = r.pH;
      // Charge balance: [H+] - [OH-] - C * average deprotonation = 0 for a pure acid.
      const avg = r.fractions.reduce((acc, f, i) => acc + i * f, 0);
      const residual = r.h - r.oh - c * avg;
      approx(residual, 0, Math.max(1e-12, r.h * 1e-8), `${id} electroneutrality`);
    }
  }
  const baseIds = ['ammonia', 'methylamine', 'pyridine', 'aniline'];
  for (const id of baseIds) {
    let previous = -Infinity;
    for (const c of concentrations) {
      const r = AB.basePH({ base: id, concentration: c });
      approx(r.pH + r.pOH, r.pKw, 1e-8, `${id} pH + pOH`);
      approx(r.h * r.oh, r.kw, r.kw * 1e-8, `${id} Kw`);
      assert.ok(r.pH >= previous - 1e-9, `${id} pH increases with concentration`);
      previous = r.pH;
      // Weak base family BH+ (index 0) / B (index 1): [H+] + [BH+] = [OH-].
      const residual = r.h + c * r.fractions[0] - r.oh;
      approx(residual, 0, Math.max(1e-12, r.oh * 1e-8), `${id} electroneutrality`);
    }
  }
  // Diluting a strong acid tenfold raises pH by 1.00 when water is negligible.
  const diluted = AB.dilutionPH({ solution: { kind: 'strong-acid', concentration: 0.1 }, dilutionFactor: 10 });
  approx(diluted.pHAfter - diluted.pHBefore, 1.0, 1e-3);
  // Diluting a weak acid tenfold raises pH by about 0.5.
  const weak = AB.dilutionPH({ solution: { acid: 'acetic-acid', concentration: 0.1 }, dilutionFactor: 10 });
  approx(weak.pHAfter - weak.pHBefore, 0.5, 0.05);
  // Buffer capacity is symmetric around pKa for a 1:1 buffer.
  const cap1 = AB.bufferCapacity({ acid: 'acetic-acid', acidConcentration: 0.1, conjugateBaseConcentration: 0.1, pH: 4.7447 - 0.5 });
  const cap2 = AB.bufferCapacity({ acid: 'acetic-acid', acidConcentration: 0.1, conjugateBaseConcentration: 0.1, pH: 4.7447 + 0.5 });
  approx(cap1.beta, cap2.beta, 2e-3);
});

test('extreme cases stay finite, warn clearly and never invent values', () => {
  const strong = AB.strongAcidPH({ concentration: 200 });
  assert.equal(strong.ok, true);
  approx(strong.pH, -Math.log10(200), 1e-6);
  assert.ok(strong.warnings.length >= 1);
  const ultraDilute = AB.acidPH({ acid: 'acetic-acid', concentration: 1e-10 });
  assert.equal(ultraDilute.ok, true);
  approx(ultraDilute.pH, 7.0, 0.05);
  const bufferUltraDilute = AB.bufferPH({ acid: 'acetic-acid', acidConcentration: 1e-8, conjugateBaseConcentration: 1e-8 });
  assert.equal(bufferUltraDilute.ok, true);
  assert.ok(bufferUltraDilute.warnings.length >= 1);
  const shortCurve = AB.titrationCurve({
    analyte: { acid: 'acetic-acid' },
    titrant: { kind: 'strong-base' },
    analyteConcentration: 0.1,
    analyteVolumeML: 25,
    titrantConcentration: 0.1,
    maxVolumeML: 5,
  });
  assert.equal(shortCurve.ok, true);
  assert.ok(shortCurve.warnings.some((w) => w.includes('maxVolumeML')));
  const huge = AB.titrationPoint({
    analyte: { acid: 'acetic-acid' },
    titrant: { kind: 'strong-base' },
    analyteConcentration: 0.1,
    analyteVolumeML: 25,
    titrantConcentration: 0.1,
    titrantVolumeML: 1e9,
  });
  assert.equal(huge.ok, true);
  assert.equal(huge.region, 'excess-titrant');
  const unreachable = AB.prepareBuffer({ acid: 'acetic-acid', targetPH: 0.5, totalConcentration: 0.1 });
  assert.equal(unreachable.ok, true);
  assert.ok(unreachable.warnings.length >= 1);
  assert.ok(Number.isFinite(unreachable.pH));
  const strongBaseOnly = AB.mixAcidWithStrongBase({
    acid: 'acetic-acid',
    acidConcentration: 0.1,
    acidVolumeML: 0,
    baseConcentration: 0.05,
    baseVolumeML: 25,
  });
  assert.equal(strongBaseOnly.ok, true);
  approx(strongBaseOnly.pH, 12.70, 0.02);
  const h3po4First = AB.mixAcidWithStrongBase({
    acid: 'phosphoric-acid',
    acidConcentration: 0.05,
    acidVolumeML: 40,
    baseConcentration: 0.10,
    baseVolumeML: 20,
  });
  assert.equal(h3po4First.region, 'equivalence');
  approx(h3po4First.equivalentsPerMole, 1, 1e-9);
});

// ---------------------------------------------------------------------------
// Parity vectors and cross-runtime checks
// ---------------------------------------------------------------------------

test('parity vectors: JavaScript results match the shared expected values', () => {
  let checked = 0;
  for (const c of VECTORS.cases) {
    const fn = AB[c.api];
    assert.equal(typeof fn, 'function', c.api);
    const actual = project(fn(c.options));
    const err = compareDeep(c.expect, actual, `${c.api} (${c.name})`);
    assert.equal(err, null, err || '');
    checked++;
  }
  const scalarMap = {
    pKwAtTemperature: AB.pKwAtTemperature,
    kwAtTemperature: AB.kwAtTemperature,
    pKaToKa: AB.pKaToKa,
    kaToPKa: AB.kaToPKa,
    formatPH: AB.formatPH,
    formatScientific: AB.formatScientific,
  };
  for (const c of VECTORS.scalarCases) {
    const actual = project(scalarMap[c.api](...c.args));
    const err = compareDeep(c.expect, actual, `${c.api} (${c.name})`);
    assert.equal(err, null, err || '');
    checked++;
  }
  assert.ok(checked >= 140, `checked ${checked} vectors`);
  assert.ok(VECTORS.cases.some((c) => c.name.includes('acetic acid 0.10 M')));
  assert.ok(VECTORS.cases.some((c) => c.name.includes('HCl 0.010 M')));
});

test('cross-runtime parity: Python module reproduces the shared vectors', (t) => {
  const candidates = [];
  if (process.env.PYTHON) candidates.push(process.env.PYTHON);
  if (process.platform === 'win32') candidates.push('python', 'py');
  else candidates.push('python3', 'python');
  let python = null;
  for (const c of candidates) {
    const probe = spawnSync(c, ['--version'], { encoding: 'utf8' });
    if (!probe.error && probe.status === 0) {
      python = c;
      break;
    }
  }
  if (!python) {
    t.skip('Python 3 is not available on PATH');
    return;
  }
  const script = `
import json, math, sys
sys.path.insert(0, ${JSON.stringify(DIR)})
from equation_editor import acids_bases as AB

def project(v):
    if isinstance(v, dict):
        return {k: project(x) for k, x in v.items() if k not in ("steps", "assumptions", "method")}
    if isinstance(v, list):
        return [project(x) for x in v]
    return v

def same(a, b):
    if isinstance(a, bool) or isinstance(b, bool):
        return a == b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        if math.isnan(a) and math.isnan(b):
            return True
        return abs(a - b) <= 1e-7 * max(abs(a), abs(b), 1e-12) + 1e-15
    if isinstance(a, dict) and isinstance(b, dict):
        return set(a) == set(b) and all(same(a[k], b[k]) for k in a)
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(same(x, y) for x, y in zip(a, b))
    return a == b

vectors = json.load(open(${JSON.stringify(path.join(DIR, 'tests', 'parity_vectors.json'))}, encoding="utf-8"))
api = AB.ACIDS_BASES_API
for case in vectors["cases"]:
    got = project(api[case["api"]](case["options"]))
    if not same(case["expect"], got):
        print("MISMATCH", case["api"], case["name"])
        sys.exit(1)
scalar = {
    "pKwAtTemperature": AB.pkw_at_temperature,
    "kwAtTemperature": AB.kw_at_temperature,
    "pKaToKa": AB.pka_to_ka,
    "kaToPKa": AB.ka_to_pka,
    "formatPH": AB.format_ph,
    "formatScientific": AB.format_scientific,
}
for case in vectors["scalarCases"]:
    got = scalar[case["api"]](*case["args"])
    if not same(case["expect"], got):
        print("SCALAR MISMATCH", case["api"], case["name"])
        sys.exit(1)
print("PARITY_OK", len(vectors["cases"]) + len(vectors["scalarCases"]))
`;
  const res = spawnSync(python, ['-c', script], { encoding: 'utf8', cwd: DIR, env: { ...process.env, PYTHONUTF8: '1' } });
  assert.equal(res.status, 0, `python parity failed: ${res.stderr || res.stdout}`);
  assert.ok(res.stdout.includes('PARITY_OK'));
});
