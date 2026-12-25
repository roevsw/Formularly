/**
 * Acid-base equilibrium engine for Formularly.
 *
 * Pure ES module with no runtime dependencies. Every calculation solves the
 * mass-balance and charge-balance equations for the acid family H_nA (or the
 * conjugate-acid family BH+) including water autoionization; closed-form
 * quadratics are reported alongside where they are the textbook route.
 *
 * Conventions
 *   - Concentrations are mol/L (M); volumes default to millilitres.
 *   - pKa and pKb values are at 25 C unless a custom value is supplied.
 *   - A pKa (or pKb) entry of null means complete dissociation.
 *   - Functions return plain JSON-ready objects; failures use
 *     { ok: false, error: { code, message } } and never throw for bad input.
 */

import { ACIDS_BASE_DATA } from './acids_bases_data.js';

export const META = ACIDS_BASE_DATA.meta;
export const DATA_SOURCES = ACIDS_BASE_DATA.meta.sources;
export const ACIDS = ACIDS_BASE_DATA.acids;
export const BASES = ACIDS_BASE_DATA.bases;
export const INDICATORS = ACIDS_BASE_DATA.indicators;
export const KW_25 = ACIDS_BASE_DATA.constants.kw25;
export const P_KW_25 = ACIDS_BASE_DATA.constants.pKw25;
const STRONG_KA = ACIDS_BASE_DATA.constants.strongKa;
const LN10 = Math.LN10;
const P_KW_FIT = ACIDS_BASE_DATA.constants.pKwFit;

// ---------------------------------------------------------------------------
// Small helpers
// ---------------------------------------------------------------------------

function err(code, message) {
  return { ok: false, error: { code, message }, warnings: [] };
}

function isFiniteNumber(v) {
  return typeof v === 'number' && Number.isFinite(v);
}

function isNonNegative(v) {
  return isFiniteNumber(v) && v >= 0;
}

function isPositive(v) {
  return isFiniteNumber(v) && v > 0;
}

function checkConcentration(name, value, { allowZero = true } = {}) {
  if (!isFiniteNumber(value)) {
    return err('EINVALID_CONCENTRATION', `${name} must be a finite number in mol/L.`);
  }
  if (allowZero ? value < 0 : value <= 0) {
    return err(
      'EINVALID_CONCENTRATION',
      allowZero ? `${name} must not be negative.` : `${name} must be greater than zero.`
    );
  }
  return null;
}

function checkVolume(name, value, { allowZero = true } = {}) {
  if (!isFiniteNumber(value)) {
    return err('EINVALID_VOLUME', `${name} must be a finite number.`);
  }
  if (allowZero ? value < 0 : value <= 0) {
    return err(
      'EINVALID_VOLUME',
      allowZero ? `${name} must not be negative.` : `${name} must be greater than zero.`
    );
  }
  return null;
}

function fmtPH(value, decimals = 2) {
  if (!isFiniteNumber(value)) return 'NaN';
  const d = Math.max(0, Math.min(12, Math.trunc(decimals)));
  const s = value.toFixed(d);
  return /^-0(\.0+)?$/.test(s) ? s.slice(1) : s;
}

function fmtSci(value, sigFigs = 3) {
  if (!isFiniteNumber(value)) return 'NaN';
  if (value === 0) return '0';
  const sf = Math.max(1, Math.min(12, Math.trunc(sigFigs)));
  const exp = Math.floor(Math.log10(Math.abs(value)));
  const mant = value / Math.pow(10, exp);
  if (exp >= -2 && exp < 4) {
    const digits = Math.max(0, sf - 1 - exp);
    return value.toFixed(Math.min(12, digits));
  }
  const rounded = Number(mant.toFixed(sf - 1));
  if (Math.abs(rounded) >= 10) {
    return `${(rounded / 10).toFixed(sf - 1)}e${exp + 1}`;
  }
  return `${rounded.toFixed(sf - 1)}e${exp}`;
}

function num(v) {
  return isFiniteNumber(v) ? Number(v.toPrecision(12)) : v;
}

function step(title, detail, latex) {
  const s = { title, detail };
  if (latex) s.latex = latex;
  return s;
}

// ---------------------------------------------------------------------------
// Data lookup
// ---------------------------------------------------------------------------

function normKeys(value) {
  const raw = String(value ?? '').trim().toLowerCase();
  if (!raw) return [];
  const spaced = raw.replace(/[\s_\-]+/g, ' ').trim();
  const compact = spaced.replace(/\s+/g, '');
  const hyphen = spaced.replace(/\s+/g, '-');
  return [...new Set([raw, spaced, compact, hyphen])];
}

function buildIndex(records) {
  const index = new Map();
  for (const rec of records) {
    const keys = [rec.id, rec.name, rec.formula, ...(rec.aliases || [])];
    for (const key of keys) {
      if (!key) continue;
      for (const nk of normKeys(key)) {
        if (!index.has(nk)) index.set(nk, rec);
      }
    }
  }
  return index;
}

const ACID_INDEX = buildIndex(ACIDS);
const BASE_INDEX = buildIndex(BASES);
const INDICATOR_INDEX = buildIndex(INDICATORS);

export function getAcid(spec) {
  if (spec === null || spec === undefined) return null;
  if (typeof spec === 'object') {
    for (const key of [spec.id, spec.formula, spec.name]) {
      const rec = getAcid(key);
      if (rec) return rec;
    }
    return null;
  }
  for (const nk of normKeys(spec)) {
    if (ACID_INDEX.has(nk)) return ACID_INDEX.get(nk);
  }
  return null;
}

export function getBase(spec) {
  if (spec === null || spec === undefined) return null;
  if (typeof spec === 'object') {
    for (const key of [spec.id, spec.formula, spec.name]) {
      const rec = getBase(key);
      if (rec) return rec;
    }
    return null;
  }
  for (const nk of normKeys(spec)) {
    if (BASE_INDEX.has(nk)) return BASE_INDEX.get(nk);
  }
  return null;
}

export function getIndicator(spec) {
  if (spec === null || spec === undefined) return null;
  if (typeof spec === 'object') {
    if (spec.range && spec.acidColor && spec.baseColor) return spec;
    for (const key of [spec.id, spec.name]) {
      const rec = getIndicator(key);
      if (rec) return rec;
    }
    return null;
  }
  for (const nk of normKeys(spec)) {
    if (INDICATOR_INDEX.has(nk)) return INDICATOR_INDEX.get(nk);
  }
  return null;
}

export function listAcids() {
  return ACIDS.map((rec) => ({ ...rec, pKa: [...rec.pKa] }));
}

export function listBases() {
  return BASES.map((rec) => ({ ...rec, pKb: [...rec.pKb] }));
}

export function listIndicators() {
  return INDICATORS.map((rec) => ({
    ...rec,
    range: [...rec.range],
    acidColor: { ...rec.acidColor, rgb: [...rec.acidColor.rgb] },
    baseColor: { ...rec.baseColor, rgb: [...rec.baseColor.rgb] },
  }));
}

// ---------------------------------------------------------------------------
// Constants and unit conversions
// ---------------------------------------------------------------------------

export function pKaToKa(pKa) {
  if (pKa === null || pKa === undefined || pKa === 'strong' || pKa === 'Strong') return null;
  if (!isFiniteNumber(pKa)) return NaN;
  return Math.pow(10, -pKa);
}

export function kaToPKa(ka) {
  if (ka === null || ka === undefined || ka === 'strong' || ka === 'Strong') return null;
  if (!isPositive(ka)) return NaN;
  return -Math.log10(ka);
}

export function pKbToKb(pKb) {
  return pKaToKa(pKb);
}

export function kbToPKb(kb) {
  return kaToPKa(kb);
}

export function pKwAtTemperature(celsius) {
  if (!isFiniteNumber(celsius)) {
    throw new TypeError('Temperature must be a finite number in degrees Celsius.');
  }
  if (celsius < 0 || celsius > 100) {
    throw new RangeError('Temperature must lie between 0 and 100 degrees Celsius.');
  }
  if (Math.abs(celsius - 25) < 1e-12) return P_KW_25;
  const T = celsius + 273.15;
  return P_KW_FIT.a / T + P_KW_FIT.b * T + P_KW_FIT.c;
}

export function kwAtTemperature(celsius) {
  return Math.pow(10, -pKwAtTemperature(celsius));
}

function resolveKwOptions(options = {}) {
  let kw;
  let temperatureC = 25;
  if (options.kw !== undefined && options.kw !== null) {
    if (!isPositive(options.kw)) return err('EINVALID_KW', 'kw must be a positive number.');
    kw = options.kw;
    if (isFiniteNumber(options.temperatureC)) temperatureC = options.temperatureC;
  } else if (options.temperatureC !== undefined && options.temperatureC !== null) {
    const t = options.temperatureC;
    if (!isFiniteNumber(t) || t < 0 || t > 100) {
      return err('EINVALID_TEMPERATURE', 'temperatureC must be between 0 and 100 degrees Celsius.');
    }
    temperatureC = t;
    kw = kwAtTemperature(t);
  } else if (options.temperatureK !== undefined && options.temperatureK !== null) {
    const tK = options.temperatureK;
    if (!isFiniteNumber(tK) || tK < 273.15 || tK > 373.15) {
      return err('EINVALID_TEMPERATURE', 'temperatureK must be between 273.15 and 373.15 K.');
    }
    temperatureC = tK - 273.15;
    kw = kwAtTemperature(temperatureC);
  } else {
    kw = KW_25;
  }
  return { ok: true, kw, pKw: -Math.log10(kw), temperatureC };
}

export function phFromConcentration(concentration) {
  if (!isPositive(concentration)) return NaN;
  return -Math.log10(concentration);
}

export function concentrationFromPH(pH) {
  if (!isFiniteNumber(pH)) return NaN;
  return Math.pow(10, -pH);
}

export function pohFromPH(pH, options = {}) {
  if (!isFiniteNumber(pH)) return NaN;
  const kwRes = resolveKwOptions(options);
  if (!kwRes.ok) return NaN;
  return kwRes.pKw - pH;
}

export function phFromPOH(pOH, options = {}) {
  return pohFromPH(pOH, options);
}

export function formatPH(value, decimals = 2) {
  return fmtPH(value, decimals);
}

export function formatScientific(value, sigFigs = 3) {
  return fmtSci(value, sigFigs);
}

// ---------------------------------------------------------------------------
// Equilibrium core
// ---------------------------------------------------------------------------

function normalisePKaArray(pKa) {
  if (!Array.isArray(pKa) || pKa.length === 0) {
    return err('EINVALID_PKA', 'pKa must be a non-empty array of numbers or null (strong).');
  }
  const out = [];
  for (const v of pKa) {
    if (v === null || v === 'strong' || v === 'Strong') {
      out.push(null);
    } else if (isFiniteNumber(v)) {
      out.push(v);
    } else {
      return err('EINVALID_PKA', 'Every pKa entry must be a finite number or null for a strong proton.');
    }
  }
  return { ok: true, pKa: out };
}

function pKaToKaList(pKa) {
  return pKa.map((p) => (p === null ? STRONG_KA : Math.pow(10, -p)));
}

function acidFractionsFromLogH(logH, logKaList) {
  const n = logKaList.length;
  const logs = new Array(n + 1);
  logs[0] = 0;
  for (let i = 0; i < n; i++) logs[i + 1] = logs[i] + logKaList[i] - logH;
  let max = logs[0];
  for (let i = 1; i <= n; i++) if (logs[i] > max) max = logs[i];
  const fractions = new Array(n + 1);
  let sum = 0;
  for (let i = 0; i <= n; i++) {
    fractions[i] = Math.pow(10, logs[i] - max);
    sum += fractions[i];
  }
  let avg = 0;
  let second = 0;
  for (let i = 0; i <= n; i++) {
    fractions[i] /= sum;
    avg += i * fractions[i];
    second += i * i * fractions[i];
  }
  return { fractions, avgDeprotonation: avg, secondMoment: second };
}

/**
 * Distribution of H_nA, HA-, ..., A^n- at a given [H+] concentration.
 * @param {number} h hydrogen-ion concentration (mol/L)
 * @param {Array<number|null>} kaList stepwise Ka values; null means strong
 */
export function acidFractions(h, kaList) {
  if (h && typeof h === 'object' && kaList === undefined) {
    const opts = h;
    kaList = opts.kaList ?? opts.ka_list ?? opts.ka;
    h = opts.h ?? opts.concentration;
  }
  if (!isPositive(h)) return err('EINVALID_CONCENTRATION', 'h must be a positive concentration.');
  if (!Array.isArray(kaList) || kaList.length === 0) {
    return err('EINVALID_PKA', 'kaList must be a non-empty array.');
  }
  const ka = [];
  for (const k of kaList) {
    if (k === null || k === 'strong') ka.push(STRONG_KA);
    else if (isPositive(k)) ka.push(k);
    else return err('EINVALID_PKA', 'Every Ka value must be positive or null for a strong proton.');
  }
  const logH = Math.log10(h);
  const logKa = ka.map((k) => Math.log10(k));
  const res = acidFractionsFromLogH(logH, logKa);
  return {
    ok: true,
    h,
    fractions: res.fractions,
    avgDeprotonation: res.avgDeprotonation,
    dominantIndex: res.fractions.indexOf(Math.max(...res.fractions)),
  };
}

function solveSystemCore({ total, kaList, zRef = 0, strongBase = 0, strongAcid = 0, kw }) {
  const logKa = kaList.map((k) => Math.log10(k));
  const spectatorPositive = strongBase + total * zRef;
  const fLog = (logH) => {
    const h = Math.pow(10, logH);
    const fr = acidFractionsFromLogH(logH, logKa);
    return h + spectatorPositive - strongAcid - kw / h - total * fr.avgDeprotonation;
  };
  let lo = -16;
  let hi = 2;
  let guard = 0;
  while (fLog(lo) > 0 && guard++ < 120) lo -= 2;
  guard = 0;
  while (fLog(hi) < 0 && guard++ < 120) hi += 2;
  let iterations = 0;
  for (let i = 0; i < 220; i++) {
    const mid = 0.5 * (lo + hi);
    if (mid === lo || mid === hi) break;
    const v = fLog(mid);
    if (v < 0) lo = mid;
    else hi = mid;
    iterations++;
    if (hi - lo < 1e-14) break;
  }
  const logH = 0.5 * (lo + hi);
  const h = Math.pow(10, logH);
  const fr = acidFractionsFromLogH(logH, logKa);
  const oh = kw / h;
  const pH = -logH;
  const pOH = -Math.log10(oh);
  return {
    h,
    oh,
    pH,
    pOH,
    fractions: fr.fractions,
    avgDeprotonation: fr.avgDeprotonation,
    secondMoment: fr.secondMoment,
    iterations,
  };
}

/**
 * Solve a general acid-family equilibrium.
 *
 * The family is H_nA (fully protonated species has charge zRef, default 0),
 * with stepwise pKa values. Strong base cations and strong acid anions are
 * spectators carrying strongBase and strongAcid mol/L of charge.
 */
export function solveAcidSystem(options = {}) {
  const total = options.total;
  const eC = checkConcentration('total', total);
  if (eC) return eC;
  let pKa = options.pKa;
  if (pKa === undefined && options.ka !== undefined) {
    const arr = Array.isArray(options.ka) ? options.ka : [options.ka];
    pKa = arr.map((k) => (k === null || k === 'strong' ? null : kaToPKa(k)));
  }
  if (pKa !== undefined && !Array.isArray(pKa)) pKa = [pKa];
  const pKaRes = normalisePKaArray(pKa);
  if (!pKaRes.ok) return pKaRes;
  const zRef = options.zRef ?? 0;
  if (!isFiniteNumber(zRef)) return err('EINVALID_ZREF', 'zRef must be a finite number.');
  const strongBase = options.strongBase ?? 0;
  const strongAcid = options.strongAcid ?? 0;
  if (!isNonNegative(strongBase)) return err('EINVALID_CONCENTRATION', 'strongBase must be a non-negative concentration.');
  if (!isNonNegative(strongAcid)) return err('EINVALID_CONCENTRATION', 'strongAcid must be a non-negative concentration.');
  const kwRes = resolveKwOptions(options);
  if (!kwRes.ok) return kwRes;
  const kaList = pKaToKaList(pKaRes.pKa);
  const core = solveSystemCore({
    total,
    kaList,
    zRef,
    strongBase,
    strongAcid,
    kw: kwRes.kw,
  });
  const decimals = options.decimals ?? 2;
  const dominantIndex = core.fractions.indexOf(Math.max(...core.fractions));
  return {
    ok: true,
    kind: 'equilibrium',
    pH: core.pH,
    pHFormatted: fmtPH(core.pH, decimals),
    pOH: core.pOH,
    pOHFormatted: fmtPH(core.pOH, decimals),
    h: core.h,
    oh: core.oh,
    pKw: kwRes.pKw,
    kw: kwRes.kw,
    total,
    pKa: pKaRes.pKa,
    fractions: core.fractions,
    avgDeprotonation: core.avgDeprotonation,
    dominantIndex,
    iterations: core.iterations,
    method: 'Exact mass and charge balance including water autoionization',
    assumptions: [
      'Ideal dilute solution: activities are approximated by concentrations.',
      'pKa values apply at the stated temperature and ionic strength.',
    ],
    warnings: [],
  };
}

// ---------------------------------------------------------------------------
// Strong and weak acids and bases
// ---------------------------------------------------------------------------

function resolveAcidSpec(spec) {
  if (spec === null || spec === undefined) {
    return err('EUNKNOWN_ACID', 'No acid was specified.');
  }
  if (typeof spec === 'string') {
    const rec = getAcid(spec);
    if (!rec) return err('EUNKNOWN_ACID', `Unknown acid: ${spec}`);
    return {
      ok: true,
      acid: {
        id: rec.id,
        name: rec.name,
        formula: rec.formula,
        pKa: [...rec.pKa],
        protons: rec.pKa.length,
        conjugateBase: rec.conjugateBase,
        source: rec.source,
        note: rec.note || null,
      },
    };
  }
  if (typeof spec === 'object') {
    if (spec.acid !== undefined && spec.pKa === undefined && spec.ka === undefined) {
      return resolveAcidSpec(spec.acid);
    }
    const inline = spec.pKa !== undefined || spec.ka !== undefined || spec.strong === true;
    if (inline) {
      let pKa;
      if (spec.pKa !== undefined) {
        pKa = Array.isArray(spec.pKa) ? [...spec.pKa] : [spec.pKa];
      } else if (spec.ka !== undefined) {
        const arr = Array.isArray(spec.ka) ? spec.ka : [spec.ka];
        pKa = arr.map((k) => (k === null || k === 'strong' ? null : kaToPKa(k)));
      } else {
        pKa = [null];
      }
      const norm = normalisePKaArray(pKa);
      if (!norm.ok) return norm;
      return {
        ok: true,
        acid: {
          id: spec.id || null,
          name: spec.name || 'custom acid',
          formula: spec.formula || null,
          pKa: norm.pKa,
          protons: norm.pKa.length,
          conjugateBase: spec.conjugateBase || null,
          source: 'inline',
          note: null,
        },
      };
    }
    const rec = getAcid(spec.id) || getAcid(spec.formula) || getAcid(spec.name);
    if (rec) return resolveAcidSpec(rec.id);
  }
  return err('EUNKNOWN_ACID', 'The acid specification was not recognised.');
}

function resolveBaseSpec(spec) {
  if (spec === null || spec === undefined) {
    return err('EUNKNOWN_BASE', 'No base was specified.');
  }
  if (typeof spec === 'string') {
    const rec = getBase(spec);
    if (!rec) return err('EUNKNOWN_BASE', `Unknown base: ${spec}`);
    const pKb = [...rec.pKb];
    const strong = pKb.every((p) => p === null);
    const pKaConjugate = pKb.map((p) => (p === null ? null : P_KW_25 - p));
    return {
      ok: true,
      base: {
        id: rec.id,
        name: rec.name,
        formula: rec.formula,
        pKb,
        kb: pKb.map((p) => pKaToKa(p)),
        pKaConjugate,
        strong,
        basicSites: rec.basicSites || pKb.length,
        conjugateAcid: rec.conjugateAcid,
        source: rec.source,
        note: rec.note || null,
      },
    };
  }
  if (typeof spec === 'object') {
    if (spec.base !== undefined && spec.pKb === undefined && spec.kb === undefined) {
      return resolveBaseSpec(spec.base);
    }
    const inline = spec.pKb !== undefined || spec.kb !== undefined || spec.pKaConjugate !== undefined || spec.strong === true;
    if (inline) {
      let pKb;
      if (spec.pKb !== undefined) {
        pKb = Array.isArray(spec.pKb) ? [...spec.pKb] : [spec.pKb];
      } else if (spec.kb !== undefined) {
        const arr = Array.isArray(spec.kb) ? spec.kb : [spec.kb];
        pKb = arr.map((k) => (k === null || k === 'strong' ? null : kbToPKb(k)));
      } else if (spec.pKaConjugate !== undefined) {
        const arr = Array.isArray(spec.pKaConjugate) ? spec.pKaConjugate : [spec.pKaConjugate];
        pKb = arr.map((p) => (p === null ? null : P_KW_25 - p));
      } else {
        pKb = [null];
      }
      const norm = normalisePKaArray(pKb);
      if (!norm.ok) return norm;
      const strong = norm.pKa.every((p) => p === null);
      return {
        ok: true,
        base: {
          id: spec.id || null,
          name: spec.name || 'custom base',
          formula: spec.formula || null,
          pKb: norm.pKa,
          kb: norm.pKa.map((p) => pKaToKa(p)),
          pKaConjugate: norm.pKa.map((p) => (p === null ? null : P_KW_25 - p)),
          strong,
          basicSites: spec.basicSites || norm.pKa.length,
          conjugateAcid: spec.conjugateAcid || null,
          source: 'inline',
          note: null,
        },
      };
    }
    const rec = getBase(spec.id) || getBase(spec.formula) || getBase(spec.name);
    if (rec) return resolveBaseSpec(rec.id);
  }
  return err('EUNKNOWN_BASE', 'The base specification was not recognised.');
}

export function strongAcidPH(options = {}) {
  const concentration = options.concentration;
  const eC = checkConcentration('concentration', concentration);
  if (eC) return eC;
  const protons = options.protons ?? 1;
  if (!isPositive(protons)) return err('EINVALID_STOICHIOMETRY', 'protons must be a positive number.');
  const kwRes = resolveKwOptions(options);
  if (!kwRes.ok) return kwRes;
  const decimals = options.decimals ?? 2;
  const { kw, pKw } = kwRes;
  const C = concentration * protons;
  const h = (C + Math.sqrt(C * C + 4 * kw)) / 2;
  const oh = kw / h;
  const pH = -Math.log10(h);
  const pOH = -Math.log10(oh);
  const warnings = [];
  if (concentration > 1) {
    warnings.push('Concentration exceeds 1 M; the ideal-solution approximation is less reliable at high ionic strength.');
  }
  if (concentration === 0) {
    warnings.push('Zero concentration: the result is pure water at the stated temperature.');
  }
  const steps = [
    step(
      'Identify the acid and its dissociation',
      `${options.formula || 'The strong acid'} is a strong acid; it dissociates completely, giving ${protons} mol H+ per mol of acid.`,
      '\\ce{HA -> H+ + A-}'
    ),
    step(
      'Set up the proton balance including water',
      `[H+] = ${fmtSci(C, 3)} + [OH-] with [OH-] = Kw/[H+], so [H+]^2 - (${fmtSci(C, 3)})[H+] - Kw = 0.`,
      '[\\ce{H+}]^2 - C_{\\mathrm{H^+}}[\\ce{H+}] - K_w = 0'
    ),
    step(
      'Solve the quadratic',
      `[H+] = (${fmtSci(C, 3)} + sqrt((${fmtSci(C, 3)})^2 + 4Kw))/2 = ${fmtSci(h, 4)} M.`,
      `[\\ce{H+}] = \\frac{C + \\sqrt{C^2 + 4K_w}}{2} = ${fmtSci(h, 4)}\\ \\mathrm{M}`
    ),
    step(
      'Compute pH and pOH',
      `pH = -log10(${fmtSci(h, 4)}) = ${fmtPH(pH, decimals)}; pOH = ${fmtPH(pOH, decimals)}.`,
      `\\mathrm{pH} = -\\log_{10}[\\ce{H+}] = ${fmtPH(pH, decimals)}`
    ),
  ];
  return {
    ok: true,
    kind: 'strong-acid',
    concentration,
    protons,
    h: num(h),
    oh: num(oh),
    pH: num(pH),
    pHFormatted: fmtPH(pH, decimals),
    pOH: num(pOH),
    pOHFormatted: fmtPH(pOH, decimals),
    pKw: kwRes.pKw,
    kw,
    method: 'Exact strong-acid quadratic including water autoionization',
    assumptions: ['Strong acid is completely dissociated.', 'Ideal dilute solution.'],
    warnings,
    steps,
  };
}

export function strongBasePH(options = {}) {
  const concentration = options.concentration;
  const eC = checkConcentration('concentration', concentration);
  if (eC) return eC;
  const ohCount = options.ohCount ?? 1;
  if (!isPositive(ohCount)) return err('EINVALID_STOICHIOMETRY', 'ohCount must be a positive number.');
  const kwRes = resolveKwOptions(options);
  if (!kwRes.ok) return kwRes;
  const decimals = options.decimals ?? 2;
  const { kw, pKw } = kwRes;
  const C = concentration * ohCount;
  const oh = (C + Math.sqrt(C * C + 4 * kw)) / 2;
  const h = kw / oh;
  const pH = -Math.log10(h);
  const pOH = -Math.log10(oh);
  const warnings = [];
  if (concentration > 1) {
    warnings.push('Concentration exceeds 1 M; the ideal-solution approximation is less reliable at high ionic strength.');
  }
  if (concentration === 0) {
    warnings.push('Zero concentration: the result is pure water at the stated temperature.');
  }
  const steps = [
    step(
      'Identify the base and its dissociation',
      `${options.formula || 'The strong base'} is a strong base; each formula unit gives ${ohCount} mol OH-.`,
      '\\ce{BOH -> B+ + OH-}'
    ),
    step(
      'Set up the hydroxide balance including water',
      `[OH-] = ${fmtSci(C, 3)} + [H+] with [H+] = Kw/[OH-], so [OH-]^2 - (${fmtSci(C, 3)})[OH-] - Kw = 0.`,
      '[\\ce{OH-}]^2 - C_{\\mathrm{OH^-}}[\\ce{OH-}] - K_w = 0'
    ),
    step(
      'Solve the quadratic',
      `[OH-] = (${fmtSci(C, 3)} + sqrt((${fmtSci(C, 3)})^2 + 4Kw))/2 = ${fmtSci(oh, 4)} M.`,
      `[\\ce{OH-}] = \\frac{C + \\sqrt{C^2 + 4K_w}}{2} = ${fmtSci(oh, 4)}\\ \\mathrm{M}`
    ),
    step(
      'Compute pOH and pH',
      `pOH = -log10(${fmtSci(oh, 4)}) = ${fmtPH(pOH, decimals)}; pH = pKw - pOH = ${fmtPH(pH, decimals)}.`,
      `\\mathrm{pH} = ${fmtPH(pH, decimals)},\\quad \\mathrm{pOH} = ${fmtPH(pOH, decimals)}`
    ),
  ];
  return {
    ok: true,
    kind: 'strong-base',
    concentration,
    ohCount,
    h: num(h),
    oh: num(oh),
    pH: num(pH),
    pHFormatted: fmtPH(pH, decimals),
    pOH: num(pOH),
    pOHFormatted: fmtPH(pOH, decimals),
    pKw: kwRes.pKw,
    kw,
    method: 'Exact strong-base quadratic including water autoionization',
    assumptions: ['Strong base is completely dissociated.', 'Ideal dilute solution.'],
    warnings,
    steps,
  };
}

function buildAcidSteps(acid, C, core, options, kaList, pKaFinite) {
  const decimals = options.decimals ?? 2;
  const name = acid.name || 'The acid';
  const formula = acid.formula || 'HA';
  const strong = acid.pKa.every((p) => p === null);
  const steps = [];
  if (strong && acid.pKa.length === 1) {
    steps.push(
      step(
        'Identify the acid and its dissociation',
        `${name} (${formula}) is a strong monoprotic acid and dissociates completely.`,
        `\\ce{${formula} -> H+ + A-}`
      )
    );
  } else if (acid.pKa.length === 1) {
    steps.push(
      step(
        'Write the dissociation equation and Ka expression',
        `${name} (${formula}) is a weak monoprotic acid: HA <=> H+ + A-, with Ka = [H+][A-]/[HA] = ${fmtSci(kaList[0], 3)}.`,
        `\\ce{HA <=> H+ + A-},\\quad K_a=\\frac{[\\ce{H+}][\\ce{A-}]}{[\\ce{HA}]}=${fmtSci(kaList[0], 3)}`
      )
    );
  } else {
    steps.push(
      step(
        'Write the stepwise dissociation constants',
        `${name} (${formula}) has ${acid.pKa.length} ionizable protons with pKa values ${acid.pKa.map((p) => (p === null ? 'strong' : p)).join(', ')}.`,
        `\\ce{H_nA <=> H+ + H_{n-1}A- <=> \\dots}`
      )
    );
  }
  if (acid.pKa.length === 1 && !strong) {
    const Ka = kaList[0];
    const x = core.h;
    steps.push(
      step(
        'Set up the equilibrium table',
        `Initial [HA] = ${fmtSci(C, 3)} M. Change: -x, +x, +x. Equilibrium: ${fmtSci(C, 3)} - x, x, x.`,
        `K_a=\\frac{x^2}{C-x}`
      )
    );
    steps.push(
      step(
        'Solve the equilibrium quadratic',
        `x^2 + Ka*x - Ka*C = 0 with Ka = ${fmtSci(Ka, 3)} and C = ${fmtSci(C, 3)} M gives x = ${fmtSci(x, 4)} M.`,
        `x=\\frac{-K_a+\\sqrt{K_a^2+4K_aC}}{2}=${fmtSci(x, 4)}\\ \\mathrm{M}`
      )
    );
  } else if (strong && acid.pKa.length === 1) {
    steps.push(
      step(
        'Find the hydrogen-ion concentration',
        `[H+] = C = ${fmtSci(C, 3)} M (water autoionization is included in the exact charge balance).`,
        `[\\ce{H+}] = C = ${fmtSci(C, 3)}\\ \\mathrm{M}`
      )
    );
  } else {
    steps.push(
      step(
        'Solve the full mass and charge balance',
        `With C = ${fmtSci(C, 3)} M and the stepwise Ka values, the charge balance [H+] + spectators = [OH-] + C*(average deprotonation) gives [H+] = ${fmtSci(core.h, 4)} M.`,
        `[\\ce{H+}] = ${fmtSci(core.h, 4)}\\ \\mathrm{M}`
      )
    );
  }
  steps.push(
    step(
      'Compute pH and pOH',
      `pH = -log10(${fmtSci(core.h, 4)}) = ${fmtPH(core.pH, decimals)}; pOH = ${fmtPH(core.pOH, decimals)}.`,
      `\\mathrm{pH} = -\\log_{10}[\\ce{H+}] = ${fmtPH(core.pH, decimals)}`
    )
  );
  if (pKaFinite) {
    steps.push(
      step(
        'Check the quadratic result',
        `The exact charge-balance pH is ${fmtPH(core.pH, decimals)}; the weak-acid quadratic gives ${fmtPH(pKaFinite.quadratic.pH, decimals)} and the square-root approximation gives ${fmtPH(pKaFinite.squareRoot.pH, decimals)}.`,
        `\\mathrm{pH}_{\\text{quad}} = ${fmtPH(pKaFinite.quadratic.pH, decimals)}`
      )
    );
  }
  return steps;
}

/**
 * pH of any acid: strong, weak, or polyprotic.
 * Options: { acid | pKa | ka, concentration, kw?, temperatureC?, decimals? }
 */
export function acidPH(options = {}) {
  let spec = options.acid;
  if (spec === undefined && (options.pKa !== undefined || options.ka !== undefined || options.strong !== undefined)) {
    spec = {
      id: options.id,
      name: options.name,
      formula: options.formula,
      pKa: options.pKa,
      ka: options.ka,
      strong: options.strong,
      conjugateBase: options.conjugateBase,
    };
  }
  const res = resolveAcidSpec(spec);
  if (!res.ok) return res;
  const acid = res.acid;
  const concentration = options.concentration;
  const eC = checkConcentration('concentration', concentration);
  if (eC) return eC;
  const kwRes = resolveKwOptions(options);
  if (!kwRes.ok) return kwRes;
  const decimals = options.decimals ?? 2;
  const kaList = pKaToKaList(acid.pKa);
  const core = solveSystemCore({
    total: concentration,
    kaList,
    zRef: options.zRef ?? 0,
    strongBase: options.strongBase ?? 0,
    strongAcid: options.strongAcid ?? 0,
    kw: kwRes.kw,
  });
  const strong = acid.pKa.every((p) => p === null);
  const kind = strong && acid.pKa.length === 1 ? 'strong-acid' : strong ? 'strong-polyprotic-acid' : acid.pKa.length === 1 ? 'weak-acid' : 'polyprotic-acid';
  const warnings = [];
  if (concentration > 1) warnings.push('Concentration exceeds 1 M; the ideal-solution approximation is less reliable at high ionic strength.');
  if (core.pH < 0 || core.pH > 14) {
    warnings.push('pH lies outside the usual 0-14 range at 25 C; this is expected for concentrated or non-ambient solutions.');
  }
  let approximations = null;
  if (acid.pKa.length === 1 && acid.pKa[0] !== null && concentration > 0) {
    const Ka = kaList[0];
    const xQuad = (-Ka + Math.sqrt(Ka * Ka + 4 * Ka * concentration)) / 2;
    const pHQuad = -Math.log10(xQuad);
    const xSqrt = Math.sqrt(Ka * concentration);
    const pHSqrt = -Math.log10(xSqrt);
    approximations = {
      quadratic: {
        x: num(xQuad),
        pH: num(pHQuad),
        pHFormatted: fmtPH(pHQuad, decimals),
        method: 'Weak-acid quadratic neglecting water autoionization',
      },
      squareRoot: {
        x: num(xSqrt),
        pH: num(pHSqrt),
        pHFormatted: fmtPH(pHSqrt, decimals),
        valid: xSqrt / concentration < 0.05,
        method: 'Square-root approximation pH = 0.5(pKa - log10 C); valid only when x << C',
      },
    };
    const diff = Math.abs(pHQuad - core.pH);
    if (diff > 0.01) {
      warnings.push(`The quadratic neglecting water differs from the exact charge balance by ${diff.toFixed(3)} pH units; the exact value is reported.`);
    }
  }
  if (acid.pKa.length > 1 && acid.pKa.some((p) => p === null) && acid.pKa.filter((p) => p !== null).length > 0) {
    warnings.push('The strong first proton is treated as completely dissociated; later protons use their tabulated Ka values.');
  }
  const dominantIndex = core.fractions.indexOf(Math.max(...core.fractions));
  const steps = buildAcidSteps(acid, concentration, core, { decimals }, kaList, acid.pKa.length === 1 ? approximations : null);
  return {
    ok: true,
    kind,
    acid: {
      id: acid.id,
      name: acid.name,
      formula: acid.formula,
      pKa: acid.pKa,
      ka: kaList.map((k, i) => (acid.pKa[i] === null ? null : k)),
    },
    concentration,
    h: num(core.h),
    oh: num(core.oh),
    pH: num(core.pH),
    pHFormatted: fmtPH(core.pH, decimals),
    pOH: num(core.pOH),
    pOHFormatted: fmtPH(core.pOH, decimals),
    pKw: kwRes.pKw,
    kw: kwRes.kw,
    fractions: core.fractions,
    dominantIndex,
    percentIonized: num((1 - core.fractions[0]) * 100),
    approximations,
    method: 'Exact mass and charge balance including water autoionization',
    assumptions: [
      'Ideal dilute solution: activities are approximated by concentrations.',
      'Tabulated pKa values apply at 25 C unless supplied inline.',
    ],
    warnings,
    steps,
  };
}

export function weakAcidPH(options = {}) {
  return acidPH(options);
}

export function polyproticPH(options = {}) {
  return acidPH(options);
}

function buildBaseSteps(base, C, core, options, Kb) {
  const decimals = options.decimals ?? 2;
  const name = base.name || 'The base';
  const formula = base.formula || 'B';
  const steps = [];
  steps.push(
    step(
      'Write the base hydrolysis equation and Kb expression',
      `${name} (${formula}) is a weak base: B + H2O <=> BH+ + OH-, with Kb = [BH+][OH-]/[B] = ${fmtSci(Kb, 3)}.`,
      `\\ce{B + H2O <=> BH+ + OH-},\\quad K_b=\\frac{[\\ce{BH+}][\\ce{OH-}]}{[\\ce{B}]}=${fmtSci(Kb, 3)}`
    )
  );
  steps.push(
    step(
      'Set up the equilibrium table',
      `Initial [B] = ${fmtSci(C, 3)} M. Change: -x, +x, +x. Equilibrium: ${fmtSci(C, 3)} - x, x, x.`,
      `K_b=\\frac{x^2}{C-x}`
    )
  );
  steps.push(
    step(
      'Solve the equilibrium quadratic',
      `x^2 + Kb*x - Kb*C = 0 with Kb = ${fmtSci(Kb, 3)} and C = ${fmtSci(C, 3)} M gives x = [OH-] = ${fmtSci(core.oh, 4)} M.`,
      `x=\\frac{-K_b+\\sqrt{K_b^2+4K_bC}}{2}=${fmtSci(core.oh, 4)}\\ \\mathrm{M}`
    )
  );
  steps.push(
    step(
      'Compute pOH and pH',
      `pOH = -log10(${fmtSci(core.oh, 4)}) = ${fmtPH(core.pOH, decimals)}; pH = pKw - pOH = ${fmtPH(core.pH, decimals)}.`,
      `\\mathrm{pH} = ${fmtPH(core.pH, decimals)},\\quad \\mathrm{pOH} = ${fmtPH(core.pOH, decimals)}`
    )
  );
  return steps;
}

/**
 * pH of a base: strong or weak monoprotic base (or inline Kb / pKb / conjugate pKa).
 * Options: { base | pKb | kb | pKaConjugate, concentration, kw?, temperatureC?, decimals? }
 */
export function basePH(options = {}) {
  let spec = options.base;
  if (
    spec === undefined &&
    (options.pKb !== undefined || options.kb !== undefined || options.pKaConjugate !== undefined || options.strong !== undefined)
  ) {
    spec = {
      id: options.id,
      name: options.name,
      formula: options.formula,
      pKb: options.pKb,
      kb: options.kb,
      pKaConjugate: options.pKaConjugate,
      strong: options.strong,
      conjugateAcid: options.conjugateAcid,
      basicSites: options.basicSites,
    };
  }
  const res = resolveBaseSpec(spec);
  if (!res.ok) return res;
  const base = res.base;
  const concentration = options.concentration;
  const eC = checkConcentration('concentration', concentration);
  if (eC) return eC;
  const kwRes = resolveKwOptions(options);
  if (!kwRes.ok) return kwRes;
  const decimals = options.decimals ?? 2;
  if (base.strong) {
    const ohCount = options.ohCount ?? base.basicSites ?? 1;
    const r = strongBasePH({
      concentration,
      ohCount,
      kw: options.kw,
      temperatureC: options.temperatureC,
      temperatureK: options.temperatureK,
      decimals,
      formula: base.formula,
    });
    if (!r.ok) return r;
    return {
      ...r,
      base: {
        id: base.id,
        name: base.name,
        formula: base.formula,
        pKb: base.pKb,
        strong: true,
      },
      percentIonized: 100,
    };
  }
  if (base.pKb.length !== 1 || base.pKb[0] === null) {
    return err('EUNSUPPORTED_BASE', 'Only monoprotic weak bases or strong bases are supported by basePH.');
  }
  const pKb = base.pKb[0];
  const Kb = Math.pow(10, -pKb);
  const pKaConj = base.pKaConjugate[0];
  const kaList = [Math.pow(10, -pKaConj)];
  const core = solveSystemCore({
    total: concentration,
    kaList,
    zRef: 1,
    strongBase: 0,
    strongAcid: 0,
    kw: kwRes.kw,
  });
  const warnings = [];
  if (concentration > 1) warnings.push('Concentration exceeds 1 M; the ideal-solution approximation is less reliable at high ionic strength.');
  if (core.pH < 0 || core.pH > 14) {
    warnings.push('pH lies outside the usual 0-14 range at 25 C; this is expected for concentrated or non-ambient solutions.');
  }
  let approximations = null;
  if (concentration > 0) {
    const xQuad = (-Kb + Math.sqrt(Kb * Kb + 4 * Kb * concentration)) / 2;
    const pOHQuad = -Math.log10(xQuad);
    const pHQuad = kwRes.pKw - pOHQuad;
    const xSqrt = Math.sqrt(Kb * concentration);
    const pHSqrt = kwRes.pKw + Math.log10(xSqrt);
    approximations = {
      quadratic: {
        x: num(xQuad),
        pOH: num(pOHQuad),
        pH: num(pHQuad),
        pHFormatted: fmtPH(pHQuad, decimals),
        method: 'Weak-base quadratic neglecting water autoionization',
      },
      squareRoot: {
        x: num(xSqrt),
        pOH: num(pOHQuad),
        pH: num(pHSqrt),
        pHFormatted: fmtPH(pHSqrt, decimals),
        valid: xSqrt / concentration < 0.05,
        method: 'Square-root approximation pOH = 0.5(pKb - log10 C); valid only when x << C',
      },
    };
    const diff = Math.abs(pHQuad - core.pH);
    if (diff > 0.01) {
      warnings.push(`The quadratic neglecting water differs from the exact charge balance by ${diff.toFixed(3)} pH units; the exact value is reported.`);
    }
  }
  const dominantIndex = core.fractions.indexOf(Math.max(...core.fractions));
  return {
    ok: true,
    kind: 'weak-base',
    base: {
      id: base.id,
      name: base.name,
      formula: base.formula,
      pKb: base.pKb,
      kb: [Kb],
      pKaConjugate: base.pKaConjugate,
    },
    concentration,
    h: num(core.h),
    oh: num(core.oh),
    pH: num(core.pH),
    pHFormatted: fmtPH(core.pH, decimals),
    pOH: num(core.pOH),
    pOHFormatted: fmtPH(core.pOH, decimals),
    pKw: kwRes.pKw,
    kw: kwRes.kw,
    fractions: core.fractions,
    dominantIndex,
    percentIonized: num((1 - core.fractions[0]) * 100),
    approximations,
    method: 'Exact mass and charge balance including water autoionization',
    assumptions: [
      'Ideal dilute solution: activities are approximated by concentrations.',
      'Ka(conjugate acid) * Kb = Kw at the tabulated temperature (25 C).',
    ],
    warnings,
    steps: buildBaseSteps(base, concentration, core, { decimals }, Kb),
  };
}

export function weakBasePH(options = {}) {
  return basePH(options);
}

/**
 * pH of a salt solution: a fully or partly neutralised acid (NaA, NaHA, Na2A)
 * or the salt of a weak base with a strong acid (BHCl).
 */
export function saltPH(options = {}) {
  const decimals = options.decimals ?? 2;
  const kwRes = resolveKwOptions(options);
  if (!kwRes.ok) return kwRes;
  const concentration = options.concentration;
  const eC = checkConcentration('concentration', concentration, { allowZero: false });
  if (eC) return eC;

  if (options.acid !== undefined || options.pKa !== undefined || options.ka !== undefined) {
    let spec = options.acid;
    if (spec === undefined) {
      spec = { id: options.id, name: options.name, formula: options.formula, pKa: options.pKa, ka: options.ka };
    }
    const res = resolveAcidSpec(spec);
    if (!res.ok) return res;
    const acid = res.acid;
    const n = acid.pKa.length;
    const protonsRemoved = options.protonsRemoved ?? n;
    if (!Number.isInteger(protonsRemoved) || protonsRemoved < 0 || protonsRemoved > n) {
      return err('EINVALID_STOICHIOMETRY', `protonsRemoved must be an integer from 0 to ${n}.`);
    }
    const kaList = pKaToKaList(acid.pKa);
    const P = protonsRemoved * concentration;
    const core = solveSystemCore({ total: concentration, kaList, zRef: 0, strongBase: P, strongAcid: 0, kw: kwRes.kw });
    const amphiprotic = protonsRemoved > 0 && protonsRemoved < n;
    const warnings = [];
    if (amphiprotic) {
      warnings.push('Amphiprotic ion: both acid and base hydrolysis are included in the exact charge balance.');
    }
    const steps = [
      step(
        'Identify the salt and its source acid',
        `${acid.name || 'The acid'} has ${n} ionizable proton(s); ${protonsRemoved} proton(s) are neutralised by the counter-ions, giving a formal salt concentration of ${fmtSci(concentration, 3)} M.`,
        `\\ce{H_nA + ${protonsRemoved} OH- -> H_{${n - protonsRemoved}}A^{${protonsRemoved}-} + ${protonsRemoved} H2O}`
      ),
      step(
        'Set up the charge balance',
        `The spectator cations contribute ${fmtSci(P, 3)} M of positive charge; solving the acid-family mass balance and charge balance gives [H+] = ${fmtSci(core.h, 4)} M.`,
        `[\\ce{H+}] + ${fmtSci(P, 3)} = [\\ce{OH-}] + C\\,\\bar z([\\ce{H+}])`
      ),
      step(
        'Compute pH',
        `pH = -log10(${fmtSci(core.h, 4)}) = ${fmtPH(core.pH, decimals)}; pOH = ${fmtPH(core.pOH, decimals)}.`,
        `\\mathrm{pH} = ${fmtPH(core.pH, decimals)}`
      ),
    ];
    return {
      ok: true,
      kind: 'salt',
      saltType: amphiprotic ? 'amphiprotic' : protonsRemoved === n ? 'conjugate-base' : 'partial-salt',
      acid: { id: acid.id, name: acid.name, formula: acid.formula, pKa: acid.pKa },
      concentration,
      protonsRemoved,
      h: num(core.h),
      oh: num(core.oh),
      pH: num(core.pH),
      pHFormatted: fmtPH(core.pH, decimals),
      pOH: num(core.pOH),
      pOHFormatted: fmtPH(core.pOH, decimals),
      pKw: kwRes.pKw,
      kw: kwRes.kw,
      fractions: core.fractions,
      dominantIndex: core.fractions.indexOf(Math.max(...core.fractions)),
      method: 'Exact mass and charge balance including water autoionization',
      assumptions: ['Ideal dilute solution.', 'Counter-ions are spectators.'],
      warnings,
      steps,
    };
  }

  if (options.base !== undefined || options.pKb !== undefined || options.kb !== undefined || options.pKaConjugate !== undefined) {
    let spec = options.base;
    if (spec === undefined) {
      spec = { id: options.id, name: options.name, formula: options.formula, pKb: options.pKb, kb: options.kb, pKaConjugate: options.pKaConjugate };
    }
    const res = resolveBaseSpec(spec);
    if (!res.ok) return res;
    const base = res.base;
    if (base.strong) {
      return err(
        'EINVALID_SALT',
        'A salt of a strong base needs the parent acid to determine the pH; supply the acid instead, or note that a strong-acid/strong-base salt is neutral.'
      );
    }
    if (base.pKb.length !== 1) return err('EUNSUPPORTED_BASE', 'Only monoprotic weak bases are supported by saltPH.');
    const pKaConj = base.pKaConjugate[0];
    const kaList = [Math.pow(10, -pKaConj)];
    const core = solveSystemCore({
      total: concentration,
      kaList,
      zRef: 1,
      strongBase: 0,
      strongAcid: concentration,
      kw: kwRes.kw,
    });
    const steps = [
      step(
        'Identify the salt of the weak base',
        `${base.name || 'The weak base'} is protonated in the salt; its conjugate acid has pKa = ${fmtSci(pKaConj, 3)}.`,
        `\\ce{BH+ <=> B + H+}`
      ),
      step(
        'Set up the charge balance',
        `The counter-anion contributes ${fmtSci(concentration, 3)} M of negative charge; solving the mass and charge balance gives [H+] = ${fmtSci(core.h, 4)} M.`,
        `[\\ce{BH+}] + [\\ce{H+}] = [\\ce{X-}] + [\\ce{OH-}]`
      ),
      step(
        'Compute pH',
        `pH = -log10(${fmtSci(core.h, 4)}) = ${fmtPH(core.pH, decimals)}.`,
        `\\mathrm{pH} = ${fmtPH(core.pH, decimals)}`
      ),
    ];
    return {
      ok: true,
      kind: 'salt-of-weak-base',
      saltType: 'conjugate-acid',
      base: { id: base.id, name: base.name, formula: base.formula, pKb: base.pKb, pKaConjugate: base.pKaConjugate },
      concentration,
      h: num(core.h),
      oh: num(core.oh),
      pH: num(core.pH),
      pHFormatted: fmtPH(core.pH, decimals),
      pOH: num(core.pOH),
      pOHFormatted: fmtPH(core.pOH, decimals),
      pKw: kwRes.pKw,
      kw: kwRes.kw,
      fractions: core.fractions,
      dominantIndex: core.fractions.indexOf(Math.max(...core.fractions)),
      method: 'Exact mass and charge balance including water autoionization',
      assumptions: ['Ideal dilute solution.', 'The counter-anion is a spectator.'],
      warnings: [],
      steps,
    };
  }
  return err('EINVALID_SALT', 'saltPH requires an acid (or pKa) or a weak base (or pKb).');
}

export function amphiproticPH(options = {}) {
  const opts = { ...options };
  if (opts.protonsRemoved === undefined) opts.protonsRemoved = 1;
  return saltPH(opts);
}

// ---------------------------------------------------------------------------
// Buffers
// ---------------------------------------------------------------------------

function resolveBufferModel(options = {}, requireConcentrations = true) {
  if (options.base !== undefined || options.pKb !== undefined || options.kb !== undefined) {
    let spec = options.base;
    if (spec === undefined) spec = { pKb: options.pKb, kb: options.kb, name: options.name, formula: options.formula };
    const res = resolveBaseSpec(spec);
    if (!res.ok) return res;
    const base = res.base;
    if (base.strong) {
      return err('EINVALID_BUFFER', 'A strong base does not form a buffer; choose a weak base and its conjugate acid.');
    }
    if (base.pKb.length !== 1) return err('EUNSUPPORTED_BASE', 'Only monoprotic weak bases are supported for buffers.');
    const Cb = options.baseConcentration ?? options.conjugateBaseConcentration;
    const Ca = options.conjugateAcidConcentration ?? options.acidConcentration;
    if (requireConcentrations) {
      const eA = checkConcentration('conjugateAcidConcentration', Ca);
      if (eA) return eA;
      const eB = checkConcentration('baseConcentration', Cb);
      if (eB) return eB;
      if (Ca + Cb <= 0) return err('EINVALID_CONCENTRATION', 'At least one buffer component must have a positive concentration.');
    } else {
      if (Ca !== undefined && !isNonNegative(Ca)) return err('EINVALID_CONCENTRATION', 'conjugateAcidConcentration must not be negative.');
      if (Cb !== undefined && !isNonNegative(Cb)) return err('EINVALID_CONCENTRATION', 'baseConcentration must not be negative.');
    }
    const safeCa = isFiniteNumber(Ca) ? Ca : 0;
    const safeCb = isFiniteNumber(Cb) ? Cb : 0;
    return {
      ok: true,
      mode: 'base-buffer',
      pKa: base.pKaConjugate,
      pKaIndex: 0,
      Ka: Math.pow(10, -base.pKaConjugate[0]),
      zRef: 1,
      total: safeCa + safeCb,
      strongBase: 0,
      strongAcid: safeCa,
      acidConcentration: Ca,
      conjugateBaseConcentration: Cb,
      acid: base,
      component: {
        acidForm: base.conjugateAcid || `${base.name} conjugate acid`,
        baseForm: base.name,
      },
    };
  }
  let spec = options.acid;
  if (spec === undefined) {
    spec = { pKa: options.pKa, ka: options.ka, id: options.id, name: options.name, formula: options.formula };
  }
  const res = resolveAcidSpec(spec);
  if (!res.ok) return res;
  const acid = res.acid;
  const n = acid.pKa.length;
  const k = options.bufferIndex ?? 0;
  if (!Number.isInteger(k) || k < 0 || k >= n) {
    return err('EINVALID_BUFFER_INDEX', `bufferIndex must be an integer from 0 to ${n - 1}.`);
  }
  const Ca = options.acidConcentration;
  const Cb = options.conjugateBaseConcentration;
  if (requireConcentrations) {
    const eA = checkConcentration('acidConcentration', Ca);
    if (eA) return eA;
    const eB = checkConcentration('conjugateBaseConcentration', Cb);
    if (eB) return eB;
    if (Ca + Cb <= 0) return err('EINVALID_CONCENTRATION', 'At least one buffer component must have a positive concentration.');
  } else {
    if (Ca !== undefined && !isNonNegative(Ca)) return err('EINVALID_CONCENTRATION', 'acidConcentration must not be negative.');
    if (Cb !== undefined && !isNonNegative(Cb)) return err('EINVALID_CONCENTRATION', 'conjugateBaseConcentration must not be negative.');
  }
  const safeCa = isFiniteNumber(Ca) ? Ca : 0;
  const safeCb = isFiniteNumber(Cb) ? Cb : 0;
  const kaList = pKaToKaList(acid.pKa);
  return {
    ok: true,
    mode: 'acid-buffer',
    pKa: acid.pKa,
    pKaIndex: k,
    Ka: acid.pKa[k] === null ? null : kaList[k],
    zRef: 0,
    total: safeCa + safeCb,
    strongBase: k * safeCa + (k + 1) * safeCb,
    strongAcid: 0,
    acidConcentration: Ca,
    conjugateBaseConcentration: Cb,
    acid,
    component: {
      acidForm: acid.name || 'acid',
      baseForm: acid.conjugateBase || 'conjugate base',
    },
  };
}

export function hendersonHasselbalch(options = {}) {
  const pKa = options.pKa;
  const Ca = options.acidConcentration;
  const Cb = options.conjugateBaseConcentration;
  if (!isFiniteNumber(pKa)) return err('EINVALID_PKA', 'pKa must be a finite number.');
  const eA = checkConcentration('acidConcentration', Ca, { allowZero: false });
  if (eA) return eA;
  const eB = checkConcentration('conjugateBaseConcentration', Cb, { allowZero: false });
  if (eB) return eB;
  const decimals = options.decimals ?? 2;
  const ratio = Cb / Ca;
  const pH = pKa + Math.log10(ratio);
  const steps = [
    step(
      'Write the Henderson-Hasselbalch equation',
      'pH = pKa + log10([A-]/[HA]).',
      '\\mathrm{pH} = \\mathrm{p}K_a + \\log_{10}\\frac{[\\ce{A-}]}{[\\ce{HA}]}'
    ),
    step(
      'Insert the buffer ratio',
      `[A-]/[HA] = ${fmtSci(Cb, 3)}/${fmtSci(Ca, 3)} = ${fmtSci(ratio, 4)}; pH = ${fmtSci(pKa, 4)} + log10(${fmtSci(ratio, 4)}) = ${fmtPH(pH, decimals)}.`,
      `\\mathrm{pH} = ${fmtSci(pKa, 4)} + \\log_{10}(${fmtSci(ratio, 4)}) = ${fmtPH(pH, decimals)}`
    ),
  ];
  return {
    ok: true,
    kind: 'henderson-hasselbalch',
    pH: num(pH),
    pHFormatted: fmtPH(pH, decimals),
    pKa,
    ratio,
    acidConcentration: Ca,
    conjugateBaseConcentration: Cb,
    method: 'Henderson-Hasselbalch approximation',
    assumptions: [
      'Approximation: ignores water autoionization and changes in dissociation of the buffer components.',
      'Most accurate when 0.1 <= [A-]/[HA] <= 10 and concentrations are well above Ka and Kw.',
    ],
    warnings: [],
    steps,
  };
}

export function bufferRatio(options = {}) {
  const pKa = options.pKa;
  const pH = options.pH;
  if (!isFiniteNumber(pKa)) return err('EINVALID_PKA', 'pKa must be a finite number.');
  if (!isFiniteNumber(pH)) return err('EINVALID_PH', 'pH must be a finite number.');
  const decimals = options.decimals ?? 2;
  const ratio = Math.pow(10, pH - pKa);
  return {
    ok: true,
    kind: 'buffer-ratio',
    pH: num(pH),
    pHFormatted: fmtPH(pH, decimals),
    pKa,
    ratio: num(ratio),
    ratioFormatted: fmtSci(ratio, 4),
    method: 'Henderson-Hasselbalch ratio [A-]/[HA] = 10^(pH - pKa)',
    assumptions: ['Henderson-Hasselbalch approximation.'],
    warnings: [],
    steps: [
      step(
        'Rearrange Henderson-Hasselbalch for the concentration ratio',
        `[A-]/[HA] = 10^(pH - pKa) = 10^(${fmtSci(pH, 4)} - ${fmtSci(pKa, 4)}) = ${fmtSci(ratio, 4)}.`,
        `\\frac{[\\ce{A-}]}{[\\ce{HA}]} = 10^{\\mathrm{pH}-\\mathrm{p}K_a} = ${fmtSci(ratio, 4)}`
      ),
    ],
  };
}

export function bufferPH(options = {}) {
  const model = resolveBufferModel(options);
  if (!model.ok) return model;
  const kwRes = resolveKwOptions(options);
  if (!kwRes.ok) return kwRes;
  const decimals = options.decimals ?? 2;
  const Ca = model.acidConcentration;
  const Cb = model.conjugateBaseConcentration;
  const pKa = model.pKa[model.pKaIndex];
  if (pKa === null) {
    return err(
      'INVALID_BUFFER',
      'The selected acid form is a strong acid; choose a buffer pair with a finite pKa (for example bufferIndex 1 for HSO4-/SO4^2-).'
    );
  }
  const kaList = pKaToKaList(model.pKa);
  const core = solveSystemCore({
    total: model.total,
    kaList,
    zRef: model.zRef,
    strongBase: model.strongBase,
    strongAcid: model.strongAcid,
    kw: kwRes.kw,
  });
  const warnings = [];
  let hh = null;
  if (Ca > 0 && Cb > 0) {
    const ratio = Cb / Ca;
    const pHHH = pKa + Math.log10(ratio);
    hh = {
      pH: num(pHHH),
      pHFormatted: fmtPH(pHHH, decimals),
      ratio: num(ratio),
      differenceFromExact: num(core.pH - pHHH),
      method: 'Henderson-Hasselbalch approximation',
    };
    if (Math.abs(core.pH - pHHH) > 0.05) {
      warnings.push(
        `Henderson-Hasselbalch differs from the exact charge balance by ${Math.abs(core.pH - pHHH).toFixed(3)} pH units; the exact value is reported.`
      );
    }
    if (ratio > 10 || ratio < 0.1) {
      warnings.push('Buffer ratio lies outside 0.1-10; buffer capacity is low near this composition.');
    }
  } else {
    warnings.push('One buffer component is zero; the solution is not a buffer and Henderson-Hasselbalch is undefined.');
  }
  if (Ca + Cb < 1e-5) {
    warnings.push('Total buffer concentration is very low; water autoionization affects the pH.');
  }
  const variance = Math.max(0, core.secondMoment - core.avgDeprotonation * core.avgDeprotonation);
  const beta = LN10 * (core.h + kwRes.kw / core.h + model.total * variance);
  const steps = [
    step(
      'Identify the buffer pair',
      `${model.component.acidForm} / ${model.component.baseForm} with pKa = ${fmtSci(pKa, 4)} and concentrations ${fmtSci(Ca, 3)} M and ${fmtSci(Cb, 3)} M.`,
      `\\mathrm{p}K_a = ${fmtSci(pKa, 4)}`
    ),
    step(
      'Henderson-Hasselbalch estimate',
      hh
        ? `pH = pKa + log10([A-]/[HA]) = ${fmtSci(pKa, 4)} + log10(${fmtSci(Cb, 3)}/${fmtSci(Ca, 3)}) = ${fmtPH(hh.pH, decimals)}.`
        : 'Henderson-Hasselbalch is undefined because one buffer component is absent.',
      hh ? `\\mathrm{pH} = ${fmtPH(hh.pH, decimals)}` : undefined
    ),
    step(
      'Exact mass and charge balance',
      `Solving all acid-base equilibria with water autoionization gives [H+] = ${fmtSci(core.h, 4)} M and pH = ${fmtPH(core.pH, decimals)}.`,
      `\\mathrm{pH}_{\\text{exact}} = ${fmtPH(core.pH, decimals)}`
    ),
    step(
      'Buffer capacity',
      `beta = ln(10)([H+] + Kw/[H+] + C_total*Var(i)) = ${fmtSci(beta, 3)} mol/(L pH).`,
      `\\beta = ${fmtSci(beta, 3)}\\ \\mathrm{mol\\,L^{-1}\\,pH^{-1}}`
    ),
  ];
  return {
    ok: true,
    kind: 'buffer',
    mode: model.mode,
    pH: num(core.pH),
    pHFormatted: fmtPH(core.pH, decimals),
    pOH: num(core.pOH),
    pOHFormatted: fmtPH(core.pOH, decimals),
    h: num(core.h),
    oh: num(core.oh),
    pKw: kwRes.pKw,
    kw: kwRes.kw,
    pKa,
    pKaIndex: model.pKaIndex,
    acidConcentration: Ca,
    conjugateBaseConcentration: Cb,
    totalConcentration: model.total,
    components: model.component,
    hendersonHasselbalch: hh,
    bufferCapacity: num(beta),
    fractions: core.fractions,
    dominantIndex: core.fractions.indexOf(Math.max(...core.fractions)),
    method: 'Exact mass and charge balance including water autoionization',
    assumptions: ['Ideal dilute solution.', 'Tabulated pKa values apply at the stated temperature.'],
    warnings,
    steps,
  };
}

export function bufferCapacity(options = {}) {
  const model = resolveBufferModel(options);
  if (!model.ok) return model;
  const kwRes = resolveKwOptions(options);
  if (!kwRes.ok) return kwRes;
  const decimals = options.decimals ?? 2;
  const kaList = pKaToKaList(model.pKa);
  let h;
  let pH;
  if (options.pH !== undefined) {
    if (!isFiniteNumber(options.pH)) return err('EINVALID_PH', 'pH must be a finite number.');
    pH = options.pH;
    h = Math.pow(10, -pH);
  } else {
    const core = solveSystemCore({
      total: model.total,
      kaList,
      zRef: model.zRef,
      strongBase: model.strongBase,
      strongAcid: model.strongAcid,
      kw: kwRes.kw,
    });
    h = core.h;
    pH = core.pH;
  }
  const logKa = kaList.map((k) => Math.log10(k));
  const fr = acidFractionsFromLogH(Math.log10(h), logKa);
  const variance = Math.max(0, fr.secondMoment - fr.avgDeprotonation * fr.avgDeprotonation);
  const beta = LN10 * (h + kwRes.kw / h + model.total * variance);
  return {
    ok: true,
    kind: 'buffer-capacity',
    beta: num(beta),
    betaFormatted: fmtSci(beta, 3),
    pH: num(pH),
    pHFormatted: fmtPH(pH, decimals),
    totalConcentration: model.total,
    pKa: model.pKa,
    pKaIndex: model.pKaIndex,
    method: 'beta = ln(10)([H+] + Kw/[H+] + C_total*Var(i))',
    assumptions: ['Ideal dilute solution.', 'Buffer capacity in mol/(L pH unit).'],
    warnings: [],
    steps: [
      step(
        'Compute the buffer capacity',
        `At pH ${fmtPH(pH, decimals)}, beta = ln(10)*([H+] + Kw/[H+] + C_total*Var(i)) = ${fmtSci(beta, 3)} mol/(L pH).`,
        `\\beta = ${fmtSci(beta, 3)}\\ \\mathrm{mol\\,L^{-1}\\,pH^{-1}}`
      ),
    ],
  };
}

export function prepareBuffer(options = {}) {
  const model = resolveBufferModel(options, false);
  if (!model.ok) return model;
  const kwRes = resolveKwOptions(options);
  if (!kwRes.ok) return kwRes;
  const decimals = options.decimals ?? 2;
  const targetPH = options.targetPH;
  const totalConcentration = options.totalConcentration;
  if (!isFiniteNumber(targetPH)) return err('EINVALID_PH', 'targetPH must be a finite number.');
  const eT = checkConcentration('totalConcentration', totalConcentration, { allowZero: false });
  if (eT) return eT;
  const pKa = model.pKa[model.pKaIndex];
  if (pKa === null) {
    return err('INVALID_BUFFER', 'Cannot prepare a buffer from a strong acid form; choose a finite pKa.');
  }
  const kaList = pKaToKaList(model.pKa);
  const ratio = Math.pow(10, targetPH - pKa);
  const fHH = ratio / (1 + ratio);
  const warnings = [];
  if (Math.abs(targetPH - pKa) > 2) {
    warnings.push('Target pH is more than 2 units from pKa; the buffer capacity is low and small errors change the pH strongly.');
  }
  const exactDesired = options.exact !== false;
  const pHForFraction = (f) => {
    const Cb = totalConcentration * f;
    const Ca = totalConcentration * (1 - f);
    let strongBase = 0;
    let strongAcid = 0;
    if (model.mode === 'base-buffer') strongAcid = Ca;
    else strongBase = model.pKaIndex * Ca + (model.pKaIndex + 1) * Cb;
    const core = solveSystemCore({
      total: totalConcentration,
      kaList,
      zRef: model.zRef,
      strongBase,
      strongAcid,
      kw: kwRes.kw,
    });
    return core.pH;
  };
  let f = fHH;
  let exactConverged = false;
  if (exactDesired) {
    let lo = 1e-12;
    let hi = 1 - 1e-12;
    const pHlo = pHForFraction(lo);
    const pHhi = pHForFraction(hi);
    if (targetPH > pHlo && targetPH < pHhi) {
      for (let i = 0; i < 160; i++) {
        const mid = 0.5 * (lo + hi);
        if (mid === lo || mid === hi) break;
        if (pHForFraction(mid) < targetPH) lo = mid;
        else hi = mid;
        if (hi - lo < 1e-14) break;
      }
      f = 0.5 * (lo + hi);
      exactConverged = true;
    } else {
      warnings.push('Target pH is outside the range reachable by this buffer pair at the stated concentration; the Henderson-Hasselbalch composition is returned.');
    }
  }
  const Cb = totalConcentration * f;
  const Ca = totalConcentration * (1 - f);
  const achievedPH = pHForFraction(f);
  if (exactDesired && Math.abs(achievedPH - targetPH) > 0.01) {
    warnings.push(`Exact refinement reached pH ${fmtPH(achievedPH, decimals)} instead of ${fmtPH(targetPH, decimals)}.`);
  }
  const steps = [
    step(
      'Calculate the Henderson-Hasselbalch ratio',
      `[A-]/[HA] = 10^(pH - pKa) = 10^(${fmtSci(targetPH, 4)} - ${fmtSci(pKa, 4)}) = ${fmtSci(ratio, 4)}.`,
      `\\frac{[\\ce{A-}]}{[\\ce{HA}]} = 10^{\\mathrm{pH}-\\mathrm{p}K_a} = ${fmtSci(ratio, 4)}`
    ),
    step(
      'Split the total buffer concentration',
      `With C_total = ${fmtSci(totalConcentration, 4)} M, [HA] = C_total/(1 + ratio) = ${fmtSci(totalConcentration / (1 + ratio), 4)} M and [A-] = C_total*ratio/(1 + ratio) = ${fmtSci((totalConcentration * ratio) / (1 + ratio), 4)} M.`,
      `C_{\\ce{HA}} = \\frac{C_{\\text{tot}}}{1+r},\\quad C_{\\ce{A-}} = \\frac{C_{\\text{tot}}\\,r}{1+r}`
    ),
  ];
  if (exactDesired) {
    steps.push(
      step(
        'Refine with the exact charge balance',
        exactConverged
          ? `Adjusting the ratio to include water autoionization and dissociation gives [HA] = ${fmtSci(Ca, 4)} M, [A-] = ${fmtSci(Cb, 4)} M and pH = ${fmtPH(achievedPH, decimals)}.`
          : `Exact refinement was not reachable; the Henderson-Hasselbalch composition gives pH = ${fmtPH(achievedPH, decimals)}.`,
        `\\mathrm{pH} = ${fmtPH(achievedPH, decimals)}`
      )
    );
  }
  return {
    ok: true,
    kind: 'prepare-buffer',
    mode: model.mode,
    targetPH: num(targetPH),
    targetPHFormatted: fmtPH(targetPH, decimals),
    pH: num(achievedPH),
    pHFormatted: fmtPH(achievedPH, decimals),
    pKa,
    pKaIndex: model.pKaIndex,
    totalConcentration,
    acidConcentration: num(Ca),
    conjugateBaseConcentration: num(Cb),
    baseConcentration: model.mode === 'base-buffer' ? num(Cb) : undefined,
    conjugateAcidConcentration: model.mode === 'base-buffer' ? num(Ca) : undefined,
    ratio: num(Cb / Ca),
    fractionBase: num(f),
    exactRefined: exactConverged,
    components: model.component,
    method: exactConverged ? 'Exact charge-balance refinement of Henderson-Hasselbalch composition' : 'Henderson-Hasselbalch composition',
    assumptions: ['Ideal dilute solution.', 'Total buffer concentration held fixed during refinement.'],
    warnings,
    steps,
  };
}

// ---------------------------------------------------------------------------
// Mixing and dilution
// ---------------------------------------------------------------------------

function volumeFactor(unit) {
  if (unit === undefined || unit === null) return { ok: true, factor: 1e-3 };
  const u = String(unit).trim().toLowerCase();
  if (u === 'ml' || u === 'millilitre' || u === 'milliliter' || u === 'cm3') return { ok: true, factor: 1e-3 };
  if (u === 'l' || u === 'litre' || u === 'liter' || u === 'dm3') return { ok: true, factor: 1 };
  return err('EINVALID_UNIT', `Unsupported volume unit: ${unit}. Use mL or L.`);
}

function strongNeutralizationPH(acidConc, baseConc, kw) {
  const net = acidConc - baseConc;
  const scale = Math.max(acidConc, baseConc, 1e-12);
  if (Math.abs(net) <= 1e-15 * scale) {
    const h = Math.sqrt(kw);
    const oh = Math.sqrt(kw);
    return { h, oh, pH: -Math.log10(h), pOH: -Math.log10(oh), neutral: true };
  }
  if (net > 0) {
    const h = (net + Math.sqrt(net * net + 4 * kw)) / 2;
    const oh = kw / h;
    return { h, oh, pH: -Math.log10(h), pOH: -Math.log10(oh), neutral: false };
  }
  const c = -net;
  const oh = (c + Math.sqrt(c * c + 4 * kw)) / 2;
  const h = kw / oh;
  return { h, oh, pH: -Math.log10(h), pOH: -Math.log10(oh), neutral: false };
}

export function mixAcidWithStrongBase(options = {}) {
  const res = resolveAcidSpec(options.acid);
  if (!res.ok) return res;
  const acid = res.acid;
  const eAc = checkConcentration('acidConcentration', options.acidConcentration);
  if (eAc) return eAc;
  const eBc = checkConcentration('baseConcentration', options.baseConcentration);
  if (eBc) return eBc;
  const eAv = checkVolume('acidVolumeML', options.acidVolumeML);
  if (eAv) return eAv;
  const eBv = checkVolume('baseVolumeML', options.baseVolumeML);
  if (eBv) return eBv;
  const vf = volumeFactor(options.volumeUnit);
  if (!vf.ok) return vf;
  const ohCount = options.ohCount ?? 1;
  if (!isPositive(ohCount)) return err('EINVALID_STOICHIOMETRY', 'ohCount must be a positive number.');
  const kwRes = resolveKwOptions(options);
  if (!kwRes.ok) return kwRes;
  const decimals = options.decimals ?? 2;
  const Va = options.acidVolumeML * vf.factor;
  const Vb = options.baseVolumeML * vf.factor;
  const Vtot = Va + Vb;
  if (Vtot <= 0) return err('EINVALID_VOLUME', 'The total volume must be positive.');
  const nAcid = options.acidConcentration * Va;
  const nOH = options.baseConcentration * Vb * ohCount;
  const C_T = nAcid / Vtot;
  const P = nOH / Vtot;
  const kaList = pKaToKaList(acid.pKa);
  const core = solveSystemCore({ total: C_T, kaList, zRef: 0, strongBase: P, strongAcid: 0, kw: kwRes.kw });
  const protons = acid.pKa.length;
  const eqPerMole = nAcid > 0 ? nOH / nAcid : Infinity;
  const r = eqPerMole / protons;
  let nearEq = false;
  for (let k = 1; k <= protons; k++) {
    if (Math.abs(eqPerMole - k) < 1e-7) nearEq = true;
  }
  const region = nOH === 0 ? 'initial' : nearEq ? 'equivalence' : eqPerMole < protons ? 'acid-excess' : 'base-excess';
  const steps = [
    step(
      'Calculate the amount of acid and base',
      `n(acid) = ${fmtSci(options.acidConcentration, 3)} M x ${fmtSci(options.acidVolumeML, 4)} ${options.volumeUnit || 'mL'} = ${fmtSci(nAcid, 4)} mol; n(OH-) = ${fmtSci(options.baseConcentration, 3)} M x ${fmtSci(options.baseVolumeML, 4)} ${options.volumeUnit || 'mL'} x ${ohCount} = ${fmtSci(nOH, 4)} mol.`,
      `n_{\\text{acid}}=${fmtSci(nAcid, 4)}\\ \\mathrm{mol},\\quad n_{\\ce{OH-}}=${fmtSci(nOH, 4)}\\ \\mathrm{mol}`
    ),
    step(
      'Find the concentrations after mixing',
      `Total volume = ${fmtSci(Vtot * 1000, 5)} mL. Analytical acid = ${fmtSci(C_T, 4)} M; strong-base equivalents = ${fmtSci(P, 4)} M.`,
      `C_{\\text{acid}}=${fmtSci(C_T, 4)}\\ \\mathrm{M},\\quad C_{\\ce{OH-}}=${fmtSci(P, 4)}\\ \\mathrm{M}`
    ),
    step(
      'Solve the equilibrium',
      `The exact mass and charge balance gives [H+] = ${fmtSci(core.h, 4)} M and pH = ${fmtPH(core.pH, decimals)}.`,
      `\\mathrm{pH} = ${fmtPH(core.pH, decimals)}`
    ),
  ];
  return {
    ok: true,
    kind: 'mixture-acid-base',
    region,
    acid: { id: acid.id, name: acid.name, formula: acid.formula, pKa: acid.pKa },
    base: { ohCount },
    molesAcid: num(nAcid),
    molesOH: num(nOH),
    totalVolumeML: num(Vtot * 1000),
    totalVolumeL: num(Vtot),
    analyticalAcid: num(C_T),
    analyticalBase: num(P),
    equivalents: num(r),
    equivalentsPerMole: num(eqPerMole),
    h: num(core.h),
    oh: num(core.oh),
    pH: num(core.pH),
    pHFormatted: fmtPH(core.pH, decimals),
    pOH: num(core.pOH),
    pOHFormatted: fmtPH(core.pOH, decimals),
    pKw: kwRes.pKw,
    kw: kwRes.kw,
    fractions: core.fractions,
    method: 'Exact mass and charge balance after mixing',
    assumptions: ['Ideal dilute solution.', 'Volumes are additive.'],
    warnings: [],
    steps,
  };
}

export function mixStrongAcidBase(options = {}) {
  const acidProtons = options.acidProtons ?? 1;
  if (!isPositive(acidProtons)) return err('EINVALID_STOICHIOMETRY', 'acidProtons must be a positive number.');
  const r = mixAcidWithStrongBase({
    acid: { pKa: [null], name: 'strong acid', formula: options.formula || null },
    acidConcentration: options.acidConcentration,
    acidVolumeML: options.acidVolumeML,
    baseConcentration: options.baseConcentration,
    baseVolumeML: options.baseVolumeML,
    ohCount: options.baseOhCount ?? 1,
    volumeUnit: options.volumeUnit,
    kw: options.kw,
    temperatureC: options.temperatureC,
    temperatureK: options.temperatureK,
    decimals: options.decimals,
  });
  if (!r.ok) return r;
  // Scale the formal acid concentration by the number of protons.
  if (acidProtons !== 1) {
    const scaled = mixStrongAcidBaseRaw(options, acidProtons);
    return scaled;
  }
  return { ...r, kind: 'mixture-strong-acid-base' };
}

function mixStrongAcidBaseRaw(options, acidProtons) {
  const eAc = checkConcentration('acidConcentration', options.acidConcentration);
  if (eAc) return eAc;
  const eBc = checkConcentration('baseConcentration', options.baseConcentration);
  if (eBc) return eBc;
  const eAv = checkVolume('acidVolumeML', options.acidVolumeML);
  if (eAv) return eAv;
  const eBv = checkVolume('baseVolumeML', options.baseVolumeML);
  if (eBv) return eBv;
  const vf = volumeFactor(options.volumeUnit);
  if (!vf.ok) return vf;
  const ohCount = options.baseOhCount ?? 1;
  if (!isPositive(ohCount)) return err('EINVALID_STOICHIOMETRY', 'baseOhCount must be a positive number.');
  const kwRes = resolveKwOptions(options);
  if (!kwRes.ok) return kwRes;
  const decimals = options.decimals ?? 2;
  const Va = options.acidVolumeML * vf.factor;
  const Vb = options.baseVolumeML * vf.factor;
  const Vtot = Va + Vb;
  if (Vtot <= 0) return err('EINVALID_VOLUME', 'The total volume must be positive.');
  const nH = options.acidConcentration * Va * acidProtons;
  const nOH = options.baseConcentration * Vb * ohCount;
  const s = strongNeutralizationPH(nH / Vtot, nOH / Vtot, kwRes.kw);
  const r = nH > 0 ? nOH / nH : Infinity;
  const region = nOH === 0 ? 'initial' : Math.abs(r - 1) < 1e-7 ? 'equivalence' : r < 1 ? 'acid-excess' : 'base-excess';
  return {
    ok: true,
    kind: 'mixture-strong-acid-base',
    region,
    molesH: num(nH),
    molesOH: num(nOH),
    totalVolumeML: num(Vtot * 1000),
    totalVolumeL: num(Vtot),
    equivalents: num(r),
    h: num(s.h),
    oh: num(s.oh),
    pH: num(s.pH),
    pHFormatted: fmtPH(s.pH, decimals),
    pOH: num(s.pOH),
    pOHFormatted: fmtPH(s.pOH, decimals),
    pKw: kwRes.pKw,
    kw: kwRes.kw,
    method: 'Exact strong acid-strong base neutralisation including water autoionization',
    assumptions: ['Strong acid and strong base are completely dissociated.', 'Volumes are additive.'],
    warnings: [],
    steps: [
      step(
        'Calculate the neutralising equivalents',
        `n(H+) = ${fmtSci(nH, 4)} mol; n(OH-) = ${fmtSci(nOH, 4)} mol.`,
        `n_{\\ce{H+}}=${fmtSci(nH, 4)}\\ \\mathrm{mol},\\quad n_{\\ce{OH-}}=${fmtSci(nOH, 4)}\\ \\mathrm{mol}`
      ),
      step(
        'Find the excess concentration',
        `After mixing in ${fmtSci(Vtot, 5)} L, the net excess is ${fmtSci(Math.abs(nH - nOH), 4)} mol, giving [H+] = ${fmtSci(s.h, 4)} M and [OH-] = ${fmtSci(s.oh, 4)} M.`,
        `[\\ce{H+}]=${fmtSci(s.h, 4)}\\ \\mathrm{M}`
      ),
      step(
        'Compute pH',
        `pH = ${fmtPH(s.pH, decimals)}; pOH = ${fmtPH(s.pOH, decimals)}.`,
        `\\mathrm{pH} = ${fmtPH(s.pH, decimals)}`
      ),
    ],
  };
}

export function mixBaseWithStrongAcid(options = {}) {
  const res = resolveBaseSpec(options.base);
  if (!res.ok) return res;
  const base = res.base;
  const eBc = checkConcentration('baseConcentration', options.baseConcentration);
  if (eBc) return eBc;
  const eAc = checkConcentration('acidConcentration', options.acidConcentration);
  if (eAc) return eAc;
  const eBv = checkVolume('baseVolumeML', options.baseVolumeML);
  if (eBv) return eBv;
  const eAv = checkVolume('acidVolumeML', options.acidVolumeML);
  if (eAv) return eAv;
  const vf = volumeFactor(options.volumeUnit);
  if (!vf.ok) return vf;
  const protons = options.protons ?? 1;
  if (!isPositive(protons)) return err('EINVALID_STOICHIOMETRY', 'protons must be a positive number.');
  const kwRes = resolveKwOptions(options);
  if (!kwRes.ok) return kwRes;
  const decimals = options.decimals ?? 2;
  const Va = options.acidVolumeML * vf.factor;
  const Vb = options.baseVolumeML * vf.factor;
  const Vtot = Va + Vb;
  if (Vtot <= 0) return err('EINVALID_VOLUME', 'The total volume must be positive.');
  const nBase = options.baseConcentration * Vb;
  const nH = options.acidConcentration * Va * protons;

  if (base.strong) {
    const ohCount = options.ohCount ?? base.basicSites ?? 1;
    const nOH = nBase * ohCount;
    const s = strongNeutralizationPH(nH / Vtot, nOH / Vtot, kwRes.kw);
    const r = nOH > 0 ? nH / nOH : Infinity;
    const region = nH === 0 ? 'initial' : Math.abs(r - 1) < 1e-7 ? 'equivalence' : r < 1 ? 'base-excess' : 'acid-excess';
    return {
      ok: true,
      kind: 'mixture-base-strong-acid',
      region,
      base: { id: base.id, name: base.name, formula: base.formula, pKb: base.pKb, strong: true },
      molesOH: num(nOH),
      molesH: num(nH),
      totalVolumeML: num(Vtot * 1000),
      equivalents: num(r),
      h: num(s.h),
      oh: num(s.oh),
      pH: num(s.pH),
      pHFormatted: fmtPH(s.pH, decimals),
      pOH: num(s.pOH),
      pOHFormatted: fmtPH(s.pOH, decimals),
      pKw: kwRes.pKw,
      kw: kwRes.kw,
      method: 'Exact strong acid-strong base neutralisation including water autoionization',
      assumptions: ['Strong base is completely dissociated.', 'Volumes are additive.'],
      warnings: [],
      steps: [
        step('Calculate the neutralising equivalents', `n(OH-) = ${fmtSci(nOH, 4)} mol; n(H+) = ${fmtSci(nH, 4)} mol.`),
        step('Compute pH', `pH = ${fmtPH(s.pH, decimals)}; pOH = ${fmtPH(s.pOH, decimals)}.`, `\\mathrm{pH} = ${fmtPH(s.pH, decimals)}`),
      ],
    };
  }

  if (base.pKb.length !== 1) return err('EUNSUPPORTED_BASE', 'Only monoprotic weak bases are supported by mixBaseWithStrongAcid.');
  const pKaConj = base.pKaConjugate[0];
  const kaList = [Math.pow(10, -pKaConj)];
  const C_T = nBase / Vtot;
  const N = nH / Vtot;
  const core = solveSystemCore({ total: C_T, kaList, zRef: 1, strongBase: 0, strongAcid: N, kw: kwRes.kw });
  const sites = base.basicSites || 1;
  const eqPerMole = nBase > 0 ? nH / nBase : Infinity;
  const r = eqPerMole / sites;
  let nearEq = false;
  for (let k = 1; k <= sites; k++) {
    if (Math.abs(eqPerMole - k) < 1e-7) nearEq = true;
  }
  const region = nH === 0 ? 'initial' : nearEq ? 'equivalence' : eqPerMole < sites ? 'base-excess' : 'acid-excess';
  const steps = [
    step(
      'Calculate the amount of base and acid',
      `n(base) = ${fmtSci(options.baseConcentration, 3)} M x ${fmtSci(options.baseVolumeML, 4)} = ${fmtSci(nBase, 4)} mol; n(H+) = ${fmtSci(nH, 4)} mol.`,
      `n_{\\text{base}}=${fmtSci(nBase, 4)}\\ \\mathrm{mol},\\quad n_{\\ce{H+}}=${fmtSci(nH, 4)}\\ \\mathrm{mol}`
    ),
    step(
      'Find the analytical concentrations after mixing',
      `Total volume = ${fmtSci(Vtot * 1000, 5)} mL. Analytical base = ${fmtSci(C_T, 4)} M; strong acid = ${fmtSci(N, 4)} M.`,
      `C_{\\text{base}}=${fmtSci(C_T, 4)}\\ \\mathrm{M},\\quad C_{\\ce{H+}}=${fmtSci(N, 4)}\\ \\mathrm{M}`
    ),
    step(
      'Solve the equilibrium',
      `The conjugate acid has pKa = ${fmtSci(pKaConj, 4)}; exact mass and charge balance gives [H+] = ${fmtSci(core.h, 4)} M and pH = ${fmtPH(core.pH, decimals)}.`,
      `\\mathrm{pH} = ${fmtPH(core.pH, decimals)}`
    ),
  ];
  return {
    ok: true,
    kind: 'mixture-base-strong-acid',
    region,
    base: { id: base.id, name: base.name, formula: base.formula, pKb: base.pKb, pKaConjugate: base.pKaConjugate },
    molesBase: num(nBase),
    molesH: num(nH),
    totalVolumeML: num(Vtot * 1000),
    totalVolumeL: num(Vtot),
    analyticalBase: num(C_T),
    analyticalAcid: num(N),
    equivalents: num(r),
    equivalentsPerMole: num(eqPerMole),
    h: num(core.h),
    oh: num(core.oh),
    pH: num(core.pH),
    pHFormatted: fmtPH(core.pH, decimals),
    pOH: num(core.pOH),
    pOHFormatted: fmtPH(core.pOH, decimals),
    pKw: kwRes.pKw,
    kw: kwRes.kw,
    fractions: core.fractions,
    method: 'Exact mass and charge balance after mixing',
    assumptions: ['Ideal dilute solution.', 'Volumes are additive.'],
    warnings: [],
    steps,
  };
}

function solveSolutionSpec(solution, kw, options) {
  // Returns { ok, pH, pHFormatted, pOH, h, oh, description, ... } for a solution description.
  if (!solution || typeof solution !== 'object') return err('EINVALID_SOLUTION', 'solution must be an object describing the solution.');
  const decimals = options.decimals ?? 2;
  const common = { kw, decimals };
  if (solution.kind === 'strong-acid') {
    if (solution.pH !== undefined) {
      if (!isFiniteNumber(solution.pH)) return err('EINVALID_PH', 'pH must be a finite number.');
      const h = Math.pow(10, -solution.pH);
      const protons = solution.protons ?? 1;
      const C = (h - kw / h) / protons;
      if (!(C > 0)) return err('EINVALID_PH', 'The stated pH is at or above neutral and cannot describe a strong-acid solution.');
      return { ...strongAcidPH({ concentration: C, protons, kw, decimals }), inferredConcentration: num(C) };
    }
    return strongAcidPH({ concentration: solution.concentration, protons: solution.protons ?? 1, ...common });
  }
  if (solution.kind === 'strong-base') {
    if (solution.pH !== undefined) {
      if (!isFiniteNumber(solution.pH)) return err('EINVALID_PH', 'pH must be a finite number.');
      const pKw = -Math.log10(kw);
      const oh = Math.pow(10, -(pKw - solution.pH));
      const ohCount = solution.ohCount ?? 1;
      const C = (oh - kw / oh) / ohCount;
      if (!(C > 0)) return err('EINVALID_PH', 'The stated pH is at or below neutral and cannot describe a strong-base solution.');
      return { ...strongBasePH({ concentration: C, ohCount, kw, decimals }), inferredConcentration: num(C) };
    }
    return strongBasePH({ concentration: solution.concentration, ohCount: solution.ohCount ?? 1, ...common });
  }
  if (solution.acid !== undefined || solution.pKa !== undefined || solution.ka !== undefined) {
    if (solution.pH !== undefined) {
      if (!isFiniteNumber(solution.pH)) return err('EINVALID_PH', 'pH must be a finite number.');
      const res = resolveAcidSpec(solution.acid ?? { pKa: solution.pKa, ka: solution.ka });
      if (!res.ok) return res;
      const acid = res.acid;
      const kaList = pKaToKaList(acid.pKa);
      const pHAt = (C) => solveSystemCore({ total: C, kaList, zRef: 0, strongBase: 0, strongAcid: 0, kw }).pH;
      let lo = -16;
      let hi = 5;
      let flo = pHAt(Math.pow(10, lo));
      let fhi = pHAt(Math.pow(10, hi));
      if (!(solution.pH <= flo && solution.pH >= fhi)) {
        return err('EINVALID_PH', 'The target pH is outside the range reachable by this acid up to 1e5 M.');
      }
      for (let i = 0; i < 160; i++) {
        const mid = 0.5 * (lo + hi);
        if (mid === lo || mid === hi) break;
        if (pHAt(Math.pow(10, mid)) > solution.pH) lo = mid;
        else hi = mid;
        if (hi - lo < 1e-14) break;
      }
      const C = Math.pow(10, 0.5 * (lo + hi));
      return { ...acidPH({ acid, concentration: C, kw, decimals }), inferredConcentration: num(C) };
    }
    return acidPH({ acid: solution.acid ?? { pKa: solution.pKa, ka: solution.ka }, concentration: solution.concentration, zRef: solution.zRef ?? 0, kw, decimals });
  }
  if (solution.base !== undefined || solution.pKb !== undefined || solution.kb !== undefined) {
    if (solution.pH !== undefined) {
      if (!isFiniteNumber(solution.pH)) return err('EINVALID_PH', 'pH must be a finite number.');
      const res = resolveBaseSpec(solution.base ?? { pKb: solution.pKb, kb: solution.kb });
      if (!res.ok) return res;
      const base = res.base;
      if (base.strong) {
        return solveSolutionSpec({ kind: 'strong-base', pH: solution.pH, ohCount: base.basicSites || 1 }, kw, options);
      }
      const pKaConj = base.pKaConjugate[0];
      const kaList = [Math.pow(10, -pKaConj)];
      const pHAt = (C) => solveSystemCore({ total: C, kaList, zRef: 1, strongBase: 0, strongAcid: 0, kw }).pH;
      let lo = -16;
      let hi = 5;
      const flo = pHAt(Math.pow(10, lo));
      const fhi = pHAt(Math.pow(10, hi));
      if (!(solution.pH <= flo && solution.pH >= fhi)) {
        return err('EINVALID_PH', 'The target pH is outside the range reachable by this base up to 1e5 M.');
      }
      for (let i = 0; i < 160; i++) {
        const mid = 0.5 * (lo + hi);
        if (mid === lo || mid === hi) break;
        if (pHAt(Math.pow(10, mid)) > solution.pH) lo = mid;
        else hi = mid;
        if (hi - lo < 1e-14) break;
      }
      const C = Math.pow(10, 0.5 * (lo + hi));
      return { ...basePH({ base, concentration: C, kw, decimals }), inferredConcentration: num(C) };
    }
    return basePH({ base: solution.base ?? { pKb: solution.pKb, kb: solution.kb }, concentration: solution.concentration, kw, decimals });
  }
  if (solution.buffer !== undefined) {
    return bufferPH({ ...solution.buffer, kw, decimals });
  }
  if (solution.salt !== undefined) {
    return saltPH({ ...solution.salt, kw, decimals });
  }
  return err('INVALID_SOLUTION', 'Unrecognised solution description.');
}

function scaleSolution(solution, factor) {
  const s = { ...solution };
  if (s.concentration !== undefined) s.concentration = s.concentration / factor;
  if (s.acidConcentration !== undefined) s.acidConcentration = s.acidConcentration / factor;
  if (s.conjugateBaseConcentration !== undefined) s.conjugateBaseConcentration = s.conjugateBaseConcentration / factor;
  if (s.buffer) {
    s.buffer = { ...s.buffer };
    if (s.buffer.acidConcentration !== undefined) s.buffer.acidConcentration = s.buffer.acidConcentration / factor;
    if (s.buffer.conjugateBaseConcentration !== undefined) s.buffer.conjugateBaseConcentration = s.buffer.conjugateBaseConcentration / factor;
    if (s.buffer.baseConcentration !== undefined) s.buffer.baseConcentration = s.buffer.baseConcentration / factor;
    if (s.buffer.conjugateAcidConcentration !== undefined) s.buffer.conjugateAcidConcentration = s.buffer.conjugateAcidConcentration / factor;
  }
  if (s.salt) {
    s.salt = { ...s.salt };
    if (s.salt.concentration !== undefined) s.salt.concentration = s.salt.concentration / factor;
  }
  return s;
}

export function dilutionPH(options = {}) {
  const solution = options.solution;
  if (!solution || typeof solution !== 'object') return err('INVALID_SOLUTION', 'solution must describe the solution being diluted.');
  if (options.volumeUnit !== undefined && options.volumeUnit !== null) {
    const vfCheck = volumeFactor(options.volumeUnit);
    if (!vfCheck.ok) return vfCheck;
  }
  let factor = options.dilutionFactor;
  if (factor === undefined && options.initialVolume !== undefined && options.finalVolume !== undefined) {
    const e1 = checkVolume('initialVolume', options.initialVolume, { allowZero: false });
    if (e1) return e1;
    const e2 = checkVolume('finalVolume', options.finalVolume, { allowZero: false });
    if (e2) return e2;
    factor = options.finalVolume / options.initialVolume;
  }
  if (!isPositive(factor)) return err('EINVALID_DILUTION', 'dilutionFactor must be a positive number (final volume / initial volume).');
  const kwRes = resolveKwOptions(options);
  if (!kwRes.ok) return kwRes;
  const decimals = options.decimals ?? 2;
  const before = solveSolutionSpec(solution, kwRes.kw, { decimals });
  if (!before.ok) return before;
  const scaled = scaleSolution(solution, factor);
  if (solution.pH !== undefined && before.inferredConcentration !== undefined && scaled.pH !== undefined) {
    delete scaled.pH;
    scaled.concentration = before.inferredConcentration / factor;
  }
  const after = solveSolutionSpec(scaled, kwRes.kw, { decimals });
  if (!after.ok) return after;
  const deltaPH = after.pH - before.pH;
  const beforeConcentration = before.inferredConcentration ?? solution.concentration ?? null;
  const afterConcentration = after.inferredConcentration ?? (scaled.concentration !== undefined ? scaled.concentration : null);
  const warnings = [];
  if (factor < 1) warnings.push('dilutionFactor is less than 1; the solution was concentrated rather than diluted.');
  if (Math.abs(factor - 1) < 1e-12) warnings.push('dilutionFactor is 1; the pH is unchanged.');
  const steps = [
    step(
      'Calculate the dilution factor',
      `Dilution factor = ${fmtSci(factor, 4)} (final volume / initial volume). Each analytical concentration is divided by ${fmtSci(factor, 4)}.`,
      `C_2 = \\frac{C_1}{${fmtSci(factor, 4)}}`
    ),
    step(
      'Compute the initial pH',
      `Initial pH = ${fmtPH(before.pH, decimals)}.`,
      `\\mathrm{pH}_1 = ${fmtPH(before.pH, decimals)}`
    ),
    step(
      'Compute the pH after dilution',
      afterConcentration !== null
        ? `After dilution the analytical concentration is ${fmtSci(afterConcentration, 4)} M and the exact equilibrium pH is ${fmtPH(after.pH, decimals)}.`
        : `After dilution the exact equilibrium pH is ${fmtPH(after.pH, decimals)}.`,
      `\\mathrm{pH}_2 = ${fmtPH(after.pH, decimals)}`
    ),
  ];
  return {
    ok: true,
    kind: 'dilution',
    dilutionFactor: num(factor),
    before: {
      pH: before.pH,
      pHFormatted: before.pHFormatted ?? fmtPH(before.pH, decimals),
      pOH: before.pOH,
      h: before.h,
      oh: before.oh,
      concentration: beforeConcentration === null ? null : num(beforeConcentration),
    },
    after: {
      pH: after.pH,
      pHFormatted: after.pHFormatted ?? fmtPH(after.pH, decimals),
      pOH: after.pOH,
      h: after.h,
      oh: after.oh,
      concentration: afterConcentration === null ? null : num(afterConcentration),
    },
    pHBefore: before.pH,
    pHAfter: after.pH,
    pHBeforeFormatted: fmtPH(before.pH, decimals),
    pHAfterFormatted: fmtPH(after.pH, decimals),
    deltaPH: num(deltaPH),
    pKw: kwRes.pKw,
    method: 'Re-equilibration of the diluted analytical concentrations',
    assumptions: ['Ideal dilute solution.', 'Volumes are additive.'],
    warnings,
    steps,
  };
}

// ---------------------------------------------------------------------------
// Titration
// ---------------------------------------------------------------------------

function parseTitrationOptions(options = {}) {
  const decoded = { ...options };
  let analyteRaw = decoded.analyte;
  let analyteConcentration = decoded.analyteConcentration;
  let analyteVolumeML = decoded.analyteVolumeML;
  let titrantRaw = decoded.titrant;
  let titrantConcentration = decoded.titrantConcentration;
  let titrantVolumeML = decoded.titrantVolumeML;

  if (typeof analyteRaw === 'string') {
    const asAcid = getAcid(analyteRaw);
    const asBase = getBase(analyteRaw);
    if (asAcid && asBase) {
      return err(
        'EINVALID_ANALYTE',
        `"${analyteRaw}" matches both an acid and a base; specify { acid: ... } or { base: ... }.`
      );
    }
    if (asAcid) analyteRaw = { acid: analyteRaw };
    else if (asBase) analyteRaw = { base: analyteRaw };
    else return err('EUNKNOWN_SPECIES', `Unknown analyte: ${analyteRaw}`);
  }
  if (analyteRaw && typeof analyteRaw === 'object') {
    if (analyteConcentration === undefined) analyteConcentration = analyteRaw.concentration;
    if (analyteVolumeML === undefined) analyteVolumeML = analyteRaw.volumeML ?? analyteRaw.volume;
  }
  if (typeof titrantRaw === 'string') titrantRaw = { species: titrantRaw };
  if (titrantRaw && typeof titrantRaw === 'object') {
    if (titrantConcentration === undefined) titrantConcentration = titrantRaw.concentration;
    if (titrantVolumeML === undefined) titrantVolumeML = titrantRaw.volumeML ?? titrantRaw.volume;
  }
  const eAc = checkConcentration('analyteConcentration', analyteConcentration, { allowZero: false });
  if (eAc) return eAc;
  const eTc = checkConcentration('titrantConcentration', titrantConcentration, { allowZero: false });
  if (eTc) return eTc;
  const eAv = checkVolume('analyteVolumeML', analyteVolumeML, { allowZero: false });
  if (eAv) return eAv;
  if (titrantVolumeML === undefined || titrantVolumeML === null) titrantVolumeML = 0;
  const eTv = checkVolume('titrantVolumeML', titrantVolumeML);
  if (eTv) return eTv;
  const vf = volumeFactor(decoded.volumeUnit);
  if (!vf.ok) return vf;
  const kwRes = resolveKwOptions(decoded);
  if (!kwRes.ok) return kwRes;
  const decimals = decoded.decimals ?? 2;

  if (!analyteRaw || typeof analyteRaw !== 'object') {
    return err('EINVALID_ANALYTE', 'analyte must identify an acid or a base.');
  }
  const kind = analyteRaw.kind;
  let direction = null;
  if (kind === 'strong-acid' || analyteRaw.acid !== undefined || analyteRaw.pKa !== undefined || analyteRaw.ka !== undefined) direction = 'acid-analyte';
  else if (kind === 'strong-base' || analyteRaw.base !== undefined || analyteRaw.pKb !== undefined || analyteRaw.kb !== undefined) direction = 'base-analyte';
  if (!direction) return err('EINVALID_ANALYTE', 'analyte must specify acid, base, or kind.');

  let parsed = {
    direction,
    analyteConcentration,
    analyteVolumeML,
    titrantConcentration,
    titrantVolumeML: titrantVolumeML ?? 0,
    volumeFactor: vf.factor,
    volumeUnit: decoded.volumeUnit || 'mL',
    kw: kwRes.kw,
    pKw: kwRes.pKw,
    decimals,
    temperatureC: kwRes.temperatureC,
  };

  if (direction === 'acid-analyte') {
    let spec = analyteRaw.acid;
    if (spec === undefined) {
      if (kind === 'strong-acid') spec = { pKa: [null], name: 'strong acid' };
      else if (analyteRaw.pKa !== undefined || analyteRaw.ka !== undefined) {
        spec = { pKa: analyteRaw.pKa, ka: analyteRaw.ka, name: analyteRaw.name, formula: analyteRaw.formula };
      }
    }
    const aRes = resolveAcidSpec(spec);
    if (!aRes.ok) return aRes;
    const acid = aRes.acid;
    parsed.acid = acid;
    parsed.analyteProtons = acid.pKa.length;
    parsed.analyteStrong = acid.pKa.every((p) => p === null);
    parsed.kaList = pKaToKaList(acid.pKa);
    parsed.analyteLabel = acid.name || acid.formula || 'acid';
    // Titrant must be a strong base.
    let t = titrantRaw;
    if (t === undefined || t === null) t = { kind: 'strong-base' };
    if (typeof t === 'string') t = { species: t };
    if (t.kind === 'strong-base') {
      parsed.titrantIonCount = t.ohCount ?? decoded.ohCount ?? 1;
      parsed.titrantLabel = t.name || 'strong base';
    } else if (t.kind === 'strong-acid') {
      return err('EINVALID_TITRANT', 'An acid analyte requires a strong-base titrant.');
    } else if (t.species !== undefined) {
      const b = getBase(t.species);
      if (b) {
        if (!b.pKb.every((p) => p === null)) return err('EUNSUPPORTED_TITRANT', 'The titrant must be a strong base; weak bases are not supported as titrants.');
        parsed.titrantIonCount = t.ohCount ?? b.basicSites ?? 1;
        parsed.titrantLabel = b.name;
      } else {
        const a = getAcid(t.species);
        if (a) return err('EINVALID_TITRANT', 'An acid analyte requires a strong-base titrant.');
        return err('EUNKNOWN_SPECIES', `Unknown titrant: ${t.species}`);
      }
    } else if (t.base !== undefined) {
      const b = getBase(t.base);
      if (!b) return err('EUNKNOWN_BASE', `Unknown titrant base: ${t.base}`);
      if (!b.pKb.every((p) => p === null)) return err('EUNSUPPORTED_TITRANT', 'The titrant must be a strong base; weak bases are not supported as titrants.');
      parsed.titrantIonCount = t.ohCount ?? b.basicSites ?? 1;
      parsed.titrantLabel = b.name;
    } else if (t.acid !== undefined) {
      return err('EINVALID_TITRANT', 'An acid analyte requires a strong-base titrant.');
    } else {
      return err('EINVALID_TITRANT', 'The titrant could not be interpreted.');
    }
  } else {
    let spec = analyteRaw.base;
    if (spec === undefined) {
      if (kind === 'strong-base') spec = { pKb: [null], name: 'strong base' };
      else if (analyteRaw.pKb !== undefined || analyteRaw.kb !== undefined) {
        spec = { pKb: analyteRaw.pKb, kb: analyteRaw.kb, name: analyteRaw.name, formula: analyteRaw.formula, basicSites: analyteRaw.basicSites };
      }
    }
    const bRes = resolveBaseSpec(spec);
    if (!bRes.ok) return bRes;
    const base = bRes.base;
    parsed.base = base;
    parsed.analyteStrong = base.strong;
    if (base.strong) {
      parsed.analyteSites = analyteRaw.ohCount ?? decoded.ohCount ?? base.basicSites ?? 1;
      parsed.kaList = null;
    } else {
      if (base.pKb.length !== 1) return err('EUNSUPPORTED_BASE', 'Only monoprotic weak bases are supported as analytes.');
      parsed.analyteSites = base.basicSites || 1;
      const pKaConj = base.pKaConjugate[0];
      parsed.kaList = [Math.pow(10, -pKaConj)];
    }
    parsed.analyteLabel = base.name || base.formula || 'base';
    // Titrant must be a strong acid.
    let t = titrantRaw;
    if (t === undefined || t === null) t = { kind: 'strong-acid' };
    if (typeof t === 'string') t = { species: t };
    if (t.kind === 'strong-acid') {
      parsed.titrantIonCount = t.protons ?? decoded.protons ?? 1;
      parsed.titrantLabel = t.name || 'strong acid';
    } else if (t.kind === 'strong-base') {
      return err('EINVALID_TITRANT', 'A base analyte requires a strong-acid titrant.');
    } else if (t.species !== undefined) {
      const a = getAcid(t.species);
      if (a) {
        if (!a.pKa.every((p) => p === null)) return err('EUNSUPPORTED_TITRANT', 'The titrant must be a strong acid; weak acids are not supported as titrants.');
        parsed.titrantIonCount = (t.protons ?? a.pKa.length) || 1;
        parsed.titrantLabel = a.name;
      } else {
        const b = getBase(t.species);
        if (b) return err('EINVALID_TITRANT', 'A base analyte requires a strong-acid titrant.');
        return err('EUNKNOWN_SPECIES', `Unknown titrant: ${t.species}`);
      }
    } else if (t.acid !== undefined) {
      const a = getAcid(t.acid);
      if (!a) return err('EUNKNOWN_ACID', `Unknown titrant acid: ${t.acid}`);
      if (!a.pKa.every((p) => p === null)) return err('EUNSUPPORTED_TITRANT', 'The titrant must be a strong acid; weak acids are not supported as titrants.');
      parsed.titrantIonCount = t.protons ?? a.pKa.length ?? 1;
      parsed.titrantLabel = a.name;
    } else if (t.base !== undefined) {
      return err('EINVALID_TITRANT', 'A base analyte requires a strong-acid titrant.');
    } else {
      return err('EINVALID_TITRANT', 'The titrant could not be interpreted.');
    }
  }
  if (!isPositive(parsed.titrantIonCount)) return err('EINVALID_STOICHIOMETRY', 'The titrant ion count must be positive.');
  return { ok: true, parsed };
}

function classifyRegion(parsed, eqPerMole, titrantVolumeML) {
  if (titrantVolumeML === 0 || eqPerMole === 0) return 'initial';
  const nEq = parsed.direction === 'acid-analyte' ? parsed.analyteProtons : parsed.analyteSites;
  const tol = 1e-7;
  for (let k = 1; k <= nEq; k++) {
    if (Math.abs(eqPerMole - k) <= tol * Math.max(1, k)) return 'equivalence';
  }
  for (let k = 1; k <= nEq; k++) {
    if (Math.abs(eqPerMole - (k - 0.5)) <= tol) return 'half-equivalence';
  }
  if (eqPerMole < nEq) return parsed.analyteStrong ? 'pre-equivalence' : 'buffer';
  return 'excess-titrant';
}

function computeTitrationPoint(parsed, titrantVolumeML, includeFractions = false) {
  const VaL = parsed.analyteVolumeML * parsed.volumeFactor;
  const VtL = titrantVolumeML * parsed.volumeFactor;
  const Vtot = VaL + VtL;
  if (Vtot <= 0) return err('EINVALID_VOLUME', 'The total volume must be positive.');
  const nAnalyte = parsed.analyteConcentration * VaL;
  const nTitrantEquivalents = parsed.titrantConcentration * VtL * parsed.titrantIonCount;
  const nEq = parsed.direction === 'acid-analyte' ? parsed.analyteProtons : parsed.analyteSites;
  const eqPerMole = nAnalyte > 0 ? nTitrantEquivalents / nAnalyte : Infinity;
  const r = eqPerMole / nEq;
  let core;
  if (parsed.direction === 'acid-analyte') {
    const C_T = nAnalyte / Vtot;
    const P = nTitrantEquivalents / Vtot;
    core = solveSystemCore({ total: C_T, kaList: parsed.kaList, zRef: 0, strongBase: P, strongAcid: 0, kw: parsed.kw });
  } else {
    const nOH = nAnalyte * parsed.analyteSites;
    if (parsed.analyteStrong) {
      const Cbase = nOH / Vtot;
      const Cacid = nTitrantEquivalents / Vtot;
      const s = strongNeutralizationPH(Cacid, Cbase, parsed.kw);
      core = { h: s.h, oh: s.oh, pH: s.pH, pOH: s.pOH, fractions: [], avgDeprotonation: 0, secondMoment: 0 };
    } else {
      const C_T = nAnalyte / Vtot;
      const N = nTitrantEquivalents / Vtot;
      core = solveSystemCore({ total: C_T, kaList: parsed.kaList, zRef: 1, strongBase: 0, strongAcid: N, kw: parsed.kw });
    }
  }
  const region = classifyRegion(parsed, eqPerMole, titrantVolumeML);
  const out = {
    volumeML: num(titrantVolumeML),
    totalVolumeML: num(Vtot * 1000),
    h: num(core.h),
    oh: num(core.oh),
    pH: num(core.pH),
    pHFormatted: fmtPH(core.pH, parsed.decimals),
    pOH: num(core.pOH),
    pOHFormatted: fmtPH(core.pOH, parsed.decimals),
    equivalents: num(r),
    equivalentsPerMole: num(eqPerMole),
    region,
  };
  if (includeFractions && core.fractions.length > 0) {
    out.fractions = core.fractions;
    out.dominantIndex = core.fractions.indexOf(Math.max(...core.fractions));
  }
  return { ok: true, point: out, core };
}

function equivalenceVolumesML(parsed) {
  const VaL = parsed.analyteVolumeML * parsed.volumeFactor;
  const nAnalyte = parsed.analyteConcentration * VaL;
  const nEq = parsed.direction === 'acid-analyte' ? parsed.analyteProtons : parsed.analyteSites;
  const denom = parsed.titrantConcentration * parsed.titrantIonCount;
  const unitL = nAnalyte / denom;
  const unitML = unitL * 1000;
  const list = [];
  for (let k = 1; k <= nEq; k++) list.push(unitML * k);
  return list;
}

function titrationSummary(parsed) {
  return {
    direction: parsed.direction,
    analyte: parsed.direction === 'acid-analyte'
      ? { name: parsed.acid.name, formula: parsed.acid.formula, pKa: parsed.acid.pKa, protons: parsed.analyteProtons, strong: parsed.analyteStrong }
      : { name: parsed.base.name, formula: parsed.base.formula, pKb: parsed.base.pKb, basicSites: parsed.analyteSites, strong: parsed.analyteStrong },
    titrant: {
      kind: parsed.direction === 'acid-analyte' ? 'strong-base' : 'strong-acid',
      ionCount: parsed.titrantIonCount,
      concentration: parsed.titrantConcentration,
    },
    analyteConcentration: parsed.analyteConcentration,
    analyteVolumeML: parsed.analyteVolumeML,
  };
}

function buildKeyPoints(parsed, Veqs) {
  const keys = [];
  const unit = Veqs[0];
  const pointAt = (volumeML, label, note) => {
    const r = computeTitrationPoint(parsed, volumeML, true);
    if (!r.ok) return;
    keys.push({
      label,
      volumeML: num(volumeML),
      ...r.point,
      note: note || null,
    });
  };
  pointAt(0, 'initial', 'Starting solution before any titrant is added.');
  const nEq = Veqs.length;
  for (let k = 1; k <= nEq; k++) {
    const half = (k - 0.5) * unit;
    if (half > 0) {
      let note = 'Half-equivalence point.';
      if (parsed.direction === 'acid-analyte' && !parsed.analyteStrong) {
        const pKa = parsed.acid.pKa[k - 1];
        if (pKa !== null && pKa !== undefined) note = `Half-equivalence point: pKa = ${fmtSci(pKa, 3)} for this step; the exact value accounts for dissociation and dilution.`;
      } else if (parsed.direction === 'base-analyte' && !parsed.analyteStrong) {
        const pKaConj = parsed.base.pKaConjugate[0];
        note = `Half-equivalence point: pKa(conjugate acid) = ${fmtSci(pKaConj, 3)}; the exact value accounts for dissociation and dilution.`;
      }
      pointAt(half, nEq > 1 ? `half-equivalence ${k}` : 'half-equivalence', note);
    }
    let note = 'Equivalence point.';
    if (parsed.direction === 'acid-analyte' && !parsed.analyteStrong) {
      const pKa = parsed.acid.pKa[k - 1];
      if (pKa !== null && pKa !== undefined) {
        const r = computeTitrationPoint(parsed, k * unit, false);
        const VtotL = (parsed.analyteVolumeML + k * unit) * parsed.volumeFactor;
        const nSalt = parsed.analyteConcentration * parsed.analyteVolumeML * parsed.volumeFactor;
        const Csalt = VtotL > 0 ? nSalt / VtotL : 0;
        if (Csalt > 0) {
          const approx = 0.5 * (pKa + parsed.pKw + Math.log10(Csalt));
          note = `Equivalence point of the weak-acid titration; pH is approximately 0.5(pKa + pKw + log10 C_salt) = ${fmtPH(approx, parsed.decimals)}. Exact value computed.`;
        } else if (r.ok) {
          note = 'Equivalence point.';
        }
      }
    } else if (parsed.direction === 'acid-analyte' && parsed.analyteStrong) {
      note = `Strong acid-strong base equivalence point: pH = 0.5 pKw = ${fmtPH(0.5 * parsed.pKw, parsed.decimals)}.`;
    } else if (parsed.direction === 'base-analyte' && !parsed.analyteStrong) {
      note = 'Equivalence point of the weak-base titration; the conjugate acid determines the acidic pH.';
    } else if (parsed.direction === 'base-analyte' && parsed.analyteStrong) {
      note = `Strong base-strong acid equivalence point: pH = 0.5 pKw = ${fmtPH(0.5 * parsed.pKw, parsed.decimals)}.`;
    }
    pointAt(k * unit, nEq > 1 ? `equivalence ${k}` : 'equivalence', note);
  }
  return keys;
}

export function titrationPoint(options = {}) {
  const pRes = parseTitrationOptions(options);
  if (!pRes.ok) return pRes;
  const parsed = pRes.parsed;
  const res = computeTitrationPoint(parsed, parsed.titrantVolumeML, true);
  if (!res.ok) return res;
  const point = res.point;
  const warnings = [];
  if (parsed.titrantConcentration > 1 || parsed.analyteConcentration > 1) {
    warnings.push('Concentrations exceed 1 M; the ideal-solution approximation is less reliable.');
  }
  const steps = [
    step(
      'Calculate the amount of analyte',
      `n(analyte) = ${fmtSci(parsed.analyteConcentration, 4)} M x ${fmtSci(parsed.analyteVolumeML, 5)} ${parsed.volumeUnit} = ${fmtSci(parsed.analyteConcentration * parsed.analyteVolumeML * parsed.volumeFactor, 4)} mol.`,
      `n_{\\text{analyte}} = ${fmtSci(parsed.analyteConcentration * parsed.analyteVolumeML * parsed.volumeFactor, 4)}\\ \\mathrm{mol}`
    ),
    step(
      'Calculate the amount of titrant added',
      `n(titrant equivalents) = ${fmtSci(parsed.titrantConcentration, 4)} M x ${fmtSci(parsed.titrantVolumeML, 5)} ${parsed.volumeUnit} x ${parsed.titrantIonCount} = ${fmtSci(parsed.titrantConcentration * parsed.titrantVolumeML * parsed.volumeFactor * parsed.titrantIonCount, 4)} mol.`,
      `n_{\\text{titrant}} = ${fmtSci(parsed.titrantConcentration * parsed.titrantVolumeML * parsed.volumeFactor * parsed.titrantIonCount, 4)}\\ \\mathrm{mol}`
    ),
    step(
      'Identify the titration region',
      `The titrant-to-analyte equivalent ratio is ${fmtSci(point.equivalents, 5)}; region: ${point.region}.`,
      `r = ${fmtSci(point.equivalents, 5)}`
    ),
    step(
      'Solve the equilibrium',
      `Total volume = ${fmtSci(point.totalVolumeML, 5)} mL; exact mass and charge balance gives [H+] = ${fmtSci(point.h, 4)} M, pH = ${fmtPH(point.pH, parsed.decimals)}.`,
      `\\mathrm{pH} = ${fmtPH(point.pH, parsed.decimals)}`
    ),
  ];
  return {
    ok: true,
    kind: 'titration-point',
    ...point,
    ...titrationSummary(parsed),
    pKw: parsed.pKw,
    kw: parsed.kw,
    method: 'Exact mass and charge balance after titrant addition',
    assumptions: ['Ideal dilute solution.', 'Volumes are additive.', 'Titrant is a strong acid or strong base.'],
    warnings,
    steps,
  };
}

export function titrationCurve(options = {}) {
  const pRes = parseTitrationOptions(options);
  if (!pRes.ok) return pRes;
  const parsed = pRes.parsed;
  const Veqs = equivalenceVolumesML(parsed);
  const unit = Veqs[0];
  if (!(unit > 0)) return err('INVALID_TITRATION', 'The equivalence volume is zero; check the analyte and titrant concentrations.');
  const maxVolumeML = options.maxVolumeML ?? unit * Veqs.length * 2;
  if (!isPositive(maxVolumeML)) return err('EINVALID_VOLUME', 'maxVolumeML must be positive.');
  const nGrid = Math.max(10, Math.trunc(options.points ?? 80));
  const volumes = [];
  for (let i = 0; i <= nGrid; i++) volumes.push((maxVolumeML * i) / nGrid);
  const add = (v) => {
    if (v > 0 && v <= maxVolumeML + 1e-9) volumes.push(Math.min(v, maxVolumeML));
  };
  for (let k = 1; k <= Veqs.length; k++) {
    const veq = k * unit;
    add(veq);
    add((k - 0.5) * unit);
    for (const frac of [0.0005, 0.001, 0.002, 0.005, 0.01, 0.02, 0.05, 0.1, 0.2, 0.5]) {
      add(veq * (1 - frac));
      add(veq * (1 + frac));
      add((k - 0.5) * unit * (1 + frac));
      add((k - 0.5) * unit * (1 - frac));
    }
  }
  add(maxVolumeML);
  volumes.sort((a, b) => a - b);
  const tol = 1e-6 * Math.max(1, maxVolumeML);
  const unique = [];
  for (const v of volumes) {
    if (!unique.length || Math.abs(v - unique[unique.length - 1]) > tol) unique.push(v);
  }
  const points = [];
  for (const v of unique) {
    const r = computeTitrationPoint(parsed, v, false);
    if (!r.ok) return r;
    points.push({
      volumeML: num(v),
      pH: r.point.pH,
      pHFormatted: r.point.pHFormatted,
      pOH: r.point.pOH,
      totalVolumeML: r.point.totalVolumeML,
      equivalents: r.point.equivalents,
      region: r.point.region,
    });
  }
  const keyPoints = buildKeyPoints(parsed, Veqs);
  const warnings = [];
  if (options.maxVolumeML !== undefined && options.maxVolumeML < Veqs[Veqs.length - 1]) {
    warnings.push('maxVolumeML stops before the final equivalence point.');
  }
  return {
    ok: true,
    kind: 'titration-curve',
    points,
    keyPoints,
    equivalenceVolumesML: Veqs.map((v) => num(v)),
    equivalenceVolumeML: num(Veqs[0]),
    maxVolumeML: num(maxVolumeML),
    ...titrationSummary(parsed),
    pKw: parsed.pKw,
    kw: parsed.kw,
    method: 'Exact mass and charge balance at each titrant volume',
    assumptions: ['Ideal dilute solution.', 'Volumes are additive.', 'Titrant is a strong acid or strong base.'],
    warnings,
    steps: [
      step(
        'Find the equivalence volume',
        `V_eq = n(analyte) x equivalents / (C_titrant x ion count) = ${fmtSci(Veqs[0], 5)} mL` + (Veqs.length > 1 ? ` (${Veqs.length} equivalence points at ${Veqs.map((v) => fmtSci(v, 5)).join(', ')} mL).` : '.'),
        `V_{\\text{eq}} = ${fmtSci(Veqs[0], 5)}\\ \\mathrm{mL}`
      ),
      step(
        'Sample volumes across the titration',
        `The curve contains ${points.length} points from 0 to ${fmtSci(maxVolumeML, 5)} mL, with denser sampling around each equivalence point.`,
        undefined
      ),
    ],
  };
}

export function titrationKeyPoints(options = {}) {
  const pRes = parseTitrationOptions(options);
  if (!pRes.ok) return pRes;
  const parsed = pRes.parsed;
  const Veqs = equivalenceVolumesML(parsed);
  const keyPoints = buildKeyPoints(parsed, Veqs);
  return {
    ok: true,
    kind: 'titration-key-points',
    keyPoints,
    equivalenceVolumesML: Veqs.map((v) => num(v)),
    equivalenceVolumeML: num(Veqs[0]),
    ...titrationSummary(parsed),
    pKw: parsed.pKw,
    kw: parsed.kw,
    method: 'Exact mass and charge balance at each key point',
    assumptions: ['Ideal dilute solution.', 'Volumes are additive.', 'Titrant is a strong acid or strong base.'],
    warnings: [],
    steps: [
      step(
        'Identify the equivalence volumes',
        `Equivalence volume(s): ${Veqs.map((v) => fmtSci(v, 5)).join(', ')} mL.`,
        `V_{\\text{eq}} = ${fmtSci(Veqs[0], 5)}\\ \\mathrm{mL}`
      ),
    ],
  };
}

export function equivalencePH(options = {}) {
  const pRes = parseTitrationOptions(options);
  if (!pRes.ok) return pRes;
  const parsed = pRes.parsed;
  const Veqs = equivalenceVolumesML(parsed);
  const unit = Veqs[0];
  if (!(unit > 0)) return err('INVALID_TITRATION', 'The equivalence volume is zero; check the concentrations.');
  const res = computeTitrationPoint(parsed, unit, true);
  if (!res.ok) return res;
  return {
    ok: true,
    kind: 'equivalence-point',
    ...res.point,
    equivalenceVolumeML: num(unit),
    equivalenceVolumesML: Veqs.map((v) => num(v)),
    ...titrationSummary(parsed),
    pKw: parsed.pKw,
    kw: parsed.kw,
    method: 'Exact mass and charge balance at the first equivalence point',
    assumptions: ['Ideal dilute solution.', 'Volumes are additive.', 'Titrant is a strong acid or strong base.'],
    warnings: [],
    steps: [
      step(
        'Calculate the equivalence volume',
        `V_eq = ${fmtSci(unit, 5)} mL of titrant delivers exactly one equivalent per analyte formula unit.`,
        `V_{\\text{eq}} = ${fmtSci(unit, 5)}\\ \\mathrm{mL}`
      ),
      step(
        'Compute the equivalence pH',
        `At the equivalence point the exact charge balance gives pH = ${fmtPH(res.point.pH, parsed.decimals)}.`,
        `\\mathrm{pH}_{\\text{eq}} = ${fmtPH(res.point.pH, parsed.decimals)}`
      ),
    ],
  };
}

// ---------------------------------------------------------------------------
// Indicators
// ---------------------------------------------------------------------------

function hexFromRgb(rgb) {
  return (
    '#' +
    rgb
      .map((v) => Math.max(0, Math.min(255, Math.floor(v + 0.5))).toString(16).padStart(2, '0'))
      .join('')
      .toUpperCase()
  );
}

export function indicatorColor(indicator, pH) {
  if (indicator && typeof indicator === 'object' && pH === undefined && (indicator.pH !== undefined || indicator.p_h !== undefined)) {
    const opts = indicator;
    pH = opts.pH ?? opts.p_h;
    indicator = opts.indicator ?? opts.id ?? opts.name ?? opts;
  }
  const ind = getIndicator(indicator);
  if (!ind) return err('EUNKNOWN_INDICATOR', 'Unknown acid-base indicator.');
  if (!isFiniteNumber(pH)) return err('EINVALID_PH', 'pH must be a finite number.');
  const pKa = isFiniteNumber(ind.pKa) ? ind.pKa : (ind.range[0] + ind.range[1]) / 2;
  const fractionBase = 1 / (1 + Math.pow(10, pKa - pH));
  const fractionAcid = 1 - fractionBase;
  const rgb = [0, 1, 2].map((i) => ind.acidColor.rgb[i] * fractionAcid + ind.baseColor.rgb[i] * fractionBase);
  const inRange = pH >= ind.range[0] - 1e-9 && pH <= ind.range[1] + 1e-9;
  let name;
  if (fractionBase < 0.05) name = ind.acidColor.name;
  else if (fractionBase > 0.95) name = ind.baseColor.name;
  else name = `transition between ${ind.acidColor.name} and ${ind.baseColor.name}`;
  const decimals = 2;
  const steps = [
    step(
      'Calculate the indicator ratio',
      `pH - pKa = ${fmtSci(pH - pKa, 4)}; [Ind-]/[HInd] = 10^(${fmtSci(pH - pKa, 4)}) = ${fmtSci(Math.pow(10, pH - pKa), 4)}.`,
      `\\frac{[\\ce{Ind-}]}{[\\ce{HInd}]} = 10^{\\mathrm{pH}-\\mathrm{p}K_a}`
    ),
    step(
      'Find the base fraction and blend the colours',
      `fraction base = 1/(1 + 10^(pKa - pH)) = ${fmtSci(fractionBase, 4)}; colour = ${hexFromRgb(rgb)} (${name}).`,
      `f_{\\text{base}} = ${fmtSci(fractionBase, 4)}`
    ),
  ];
  return {
    ok: true,
    kind: 'indicator-color',
    indicator: { id: ind.id, name: ind.name, range: [...ind.range], pKa },
    pH: num(pH),
    pHFormatted: fmtPH(pH, decimals),
    fractionBase: num(fractionBase),
    fractionAcid: num(fractionAcid),
    inRange,
    color: { hex: hexFromRgb(rgb), rgb: rgb.map((v) => Math.floor(v + 0.5)), name },
    acidColor: { ...ind.acidColor, rgb: [...ind.acidColor.rgb] },
    baseColor: { ...ind.baseColor, rgb: [...ind.baseColor.rgb] },
    method: 'Henderson-Hasselbalch indicator ratio with linear RGB blending',
    assumptions: ['Indicator concentration is negligible relative to the analyte.', 'Colour blending is an approximation for display.'],
    warnings: [],
    steps,
  };
}

export function selectIndicator(options = {}) {
  let pH = options.pH;
  let eq = null;
  if (pH === undefined) {
    eq = equivalencePH(options);
    if (!eq.ok) return eq;
    pH = eq.pH;
  }
  if (!isFiniteNumber(pH)) return err('EINVALID_PH', 'pH must be a finite number.');
  const decimals = options.decimals ?? 2;
  const candidates = INDICATORS.map((ind) => {
    const lo = ind.range[0];
    const hi = ind.range[1];
    const mid = (lo + hi) / 2;
    const brackets = pH >= lo - 1e-9 && pH <= hi + 1e-9;
    const distance = pH < lo ? lo - pH : pH > hi ? pH - hi : 0;
    return {
      id: ind.id,
      name: ind.name,
      range: [lo, hi],
      pKa: ind.pKa,
      brackets,
      common: ind.common === true,
      distanceToRange: num(distance),
      distanceToMidpoint: num(Math.abs(pH - mid)),
      acidColor: ind.acidColor.name,
      baseColor: ind.baseColor.name,
      midpoint: mid,
    };
  });
  const bracketing = candidates
    .filter((c) => c.brackets)
    .sort((a, b) => Number(b.common) - Number(a.common) || a.distanceToMidpoint - b.distanceToMidpoint || (a.range[1] - a.range[0]) - (b.range[1] - b.range[0]));
  let ranked = bracketing;
  const warnings = [];
  if (!bracketing.length) {
    warnings.push('No tabulated indicator transitions across this pH; the closest indicators are listed.');
    ranked = [...candidates].sort((a, b) => a.distanceToRange - b.distanceToRange || a.distanceToMidpoint - b.distanceToMidpoint);
  }
  const recommended = ranked[0] || null;
  const steps = [
    step(
      'Compare the equivalence pH with indicator ranges',
      `Target pH = ${fmtPH(pH, decimals)}. ${bracketing.length ? `Indicators whose transition range contains this pH: ${bracketing.map((c) => c.name).join(', ')}.` : 'No indicator range contains this pH; the nearest indicators are ranked.'}`,
      `\\mathrm{pH} = ${fmtPH(pH, decimals)}`
    ),
  ];
  if (recommended) {
    steps.push(
      step(
        'Choose the indicator closest to its transition midpoint',
        `Recommended: ${recommended.name} (range ${recommended.range[0]}-${recommended.range[1]}, pKa ${recommended.pKa}), ${recommended.acidColor} to ${recommended.baseColor}.`,
        `${recommended.name}`
      )
    );
  }
  return {
    ok: true,
    kind: 'indicator-selection',
    pH: num(pH),
    pHFormatted: fmtPH(pH, decimals),
    recommended,
    candidates: ranked.slice(0, 6),
    equivalence: eq
      ? {
          pH: eq.pH,
          pHFormatted: eq.pHFormatted,
          equivalenceVolumeML: eq.equivalenceVolumeML,
          region: eq.region,
        }
      : null,
    method: 'Rank indicators whose transition range brackets the equivalence pH',
    assumptions: ['A sharp equivalence break is assumed; very dilute or weak titrations may need a wider-range indicator.'],
    warnings,
    steps,
  };
}

// ---------------------------------------------------------------------------
// Convenience namespace
// ---------------------------------------------------------------------------

export const acidsBases = {
  META,
  DATA_SOURCES,
  ACIDS,
  BASES,
  INDICATORS,
  KW_25,
  P_KW_25,
  getAcid,
  getBase,
  getIndicator,
  listAcids,
  listBases,
  listIndicators,
  pKaToKa,
  kaToPKa,
  pKbToKb,
  kbToPKb,
  pKwAtTemperature,
  kwAtTemperature,
  phFromConcentration,
  concentrationFromPH,
  pohFromPH,
  phFromPOH,
  formatPH,
  formatScientific,
  acidFractions,
  solveAcidSystem,
  strongAcidPH,
  strongBasePH,
  acidPH,
  weakAcidPH,
  polyproticPH,
  basePH,
  weakBasePH,
  saltPH,
  amphiproticPH,
  hendersonHasselbalch,
  bufferRatio,
  bufferPH,
  bufferCapacity,
  prepareBuffer,
  mixAcidWithStrongBase,
  mixBaseWithStrongAcid,
  mixStrongAcidBase,
  dilutionPH,
  titrationPoint,
  titrationCurve,
  titrationKeyPoints,
  equivalencePH,
  indicatorColor,
  selectIndicator,
};

export default acidsBases;
