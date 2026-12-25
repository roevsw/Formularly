/**
 * Chemical kinetics and rate-law engine.
 *
 * Pure ES module: no build step, no runtime dependencies, no network access.
 * Covers rate laws, reaction orders from initial-rate data, integrated rate
 * laws (zero, first, second and general order), half-lives, Arrhenius
 * calculations, rate-constant unit conversions and pre-equilibrium mechanism
 * analysis with rate-determining steps.
 *
 * Every public entry point returns a plain JSON-serialisable object carrying
 * `ok`. Invalid input produces `{ ok: false, code, error }` rather than a
 * thrown exception, NaN or a silent guess.
 *
 * Physical constants are CODATA 2018 / SI 2019 exact values and are mirrored
 * in data/kinetics_constants.json.
 */

export const KINETICS_VERSION = '0.4.1.0';

export const KINETICS_CONSTANTS = Object.freeze({
  schema: 'formularly.kinetics.constants/1',
  source: 'CODATA 2018 recommended values of the fundamental physical constants (SI 2019 exact definitions): Boltzmann constant k_B = 1.380649e-23 J/K, Avogadro constant N_A = 6.02214076e23 mol^-1, elementary charge e = 1.602176634e-19 C; gas constant R = N_A * k_B = 8.31446261815324 J/(mol*K).',
  licence: 'Factual physical constants are public-domain data suitable for redistribution; cite CODATA 2018 (E. Tiesinga et al., Rev. Mod. Phys. 93, 025010, 2021). Code that consumes this file is MIT-licensed.',
  gasConstant: {
    J_per_mol_K: 8.31446261815324,
    kJ_per_mol_K: 0.00831446261815324,
    cal_per_mol_K: 1.9872042586408316,
    L_bar_per_mol_K: 0.0831446261815324,
    L_atm_per_mol_K: 0.08205736608095968,
  },
  constants: {
    boltzmann_J_per_K: 1.380649e-23,
    boltzmann_eV_per_K: 8.617333262145179e-05,
    avogadro_per_mol: 6.02214076e23,
    elementaryCharge_C: 1.602176634e-19,
  },
  conversions: {
    calorie_J: 4.184,
    electronVolt_J: 1.602176634e-19,
    electronVolt_kJ_per_mol: 96.48533212331002,
    atmosphere_Pa: 101325,
    bar_Pa: 100000,
    celsiusOffset_K: 273.15,
  },
  units: {
    timeSeconds: { s: 1, ms: 0.001, min: 60, h: 3600, d: 86400 },
    concentrationMolar: { M: 1, mM: 0.001, uM: 1e-6, nM: 1e-9 },
    energyJPerMol: { 'J/mol': 1, 'kJ/mol': 1000, 'cal/mol': 4.184, 'kcal/mol': 4184, eV: 96485.33212331002 },
  },
});

export const R_J_PER_MOL_K = KINETICS_CONSTANTS.gasConstant.J_per_mol_K;

const TIME_UNITS_SECONDS = KINETICS_CONSTANTS.units.timeSeconds;
const CONCENTRATION_UNITS_MOLAR = KINETICS_CONSTANTS.units.concentrationMolar;
const ENERGY_UNITS_J_PER_MOL = KINETICS_CONSTANTS.units.energyJPerMol;
const CELSIUS_OFFSET_K = KINETICS_CONSTANTS.conversions.celsiusOffset_K;

/** Integrated rate-law forms used by the calculator's reference panel. */
export const RATE_LAW_FORMS = Object.freeze([
  Object.freeze({
    order: 0,
    name: 'Zero order',
    rateLaw: 'rate = k',
    integrated: '[A] = [A]0 - k t',
    linearForm: '[A] = -k t + [A]0',
    plot: '[A] versus t',
    slope: '-k',
    halfLife: 't1/2 = [A]0 / (2k)',
    unitsOfK: 'M s^-1',
  }),
  Object.freeze({
    order: 1,
    name: 'First order',
    rateLaw: 'rate = k[A]',
    integrated: '[A] = [A]0 exp(-k t)',
    linearForm: 'ln[A] = -k t + ln[A]0',
    plot: 'ln[A] versus t',
    slope: '-k',
    halfLife: 't1/2 = ln 2 / k',
    unitsOfK: 's^-1',
  }),
  Object.freeze({
    order: 2,
    name: 'Second order',
    rateLaw: 'rate = k[A]^2',
    integrated: '1/[A] = 1/[A]0 + k t',
    linearForm: '1/[A] = k t + 1/[A]0',
    plot: '1/[A] versus t',
    slope: 'k',
    halfLife: 't1/2 = 1 / (k [A]0)',
    unitsOfK: 'M^-1 s^-1',
  }),
]);

// ---------------------------------------------------------------------------
// Small helpers: errors, numbers, formatting
// ---------------------------------------------------------------------------

function failure(code, error, extra = {}) {
  return { ok: false, code, error, ...extra };
}

function isNum(v) {
  return typeof v === 'number' && Number.isFinite(v);
}

function cleanNumber(x) {
  if (!Number.isFinite(x)) return x;
  if (x === 0) return 0;
  return Number(x.toPrecision(12));
}

function cleanOrder(x) {
  if (!Number.isFinite(x)) return x;
  const rounded = Math.round(x);
  if (Math.abs(x - rounded) < 1e-9) return rounded;
  for (const d of [2, 3, 4, 5, 6, 8, 10]) {
    const n = Math.round(x * d);
    if (Math.abs(x - n / d) < 1e-9) return cleanNumber(n / d);
  }
  return cleanNumber(x);
}

/** Compact significant-figure formatting shared by text results. */
export function formatNumber(x, sig = 4) {
  if (typeof x !== 'number' || !Number.isFinite(x)) return String(x);
  if (x === 0) return '0';
  const negative = x < 0;
  const a = Math.abs(x);
  const exp = Math.floor(Math.log10(a));
  let body;
  if (exp >= -4 && exp < sig) {
    const decimals = Math.max(0, sig - 1 - exp);
    body = a.toFixed(decimals);
    if (body.includes('.')) body = body.replace(/0+$/, '').replace(/\.$/, '');
  } else {
    const s = a.toExponential(sig - 1);
    const [mantissa, exponent] = s.split('e');
    body = `${mantissa}e${parseInt(exponent, 10)}`;
  }
  return (negative ? '-' : '') + body;
}

/** Formats an order or unit exponent, preferring exact simple fractions. */
export function formatExponent(x) {
  if (!Number.isFinite(x)) return String(x);
  const rounded = Math.round(x);
  if (Math.abs(x - rounded) < 1e-9) return String(rounded);
  for (const d of [2, 3, 4, 5, 6]) {
    const n = Math.round(x * d);
    if (Math.abs(x - n / d) < 1e-9) return `${n}/${d}`;
  }
  return formatNumber(x, 4);
}

function expText(x) {
  const s = formatExponent(x);
  return s.includes('/') ? `(${s})` : s;
}

function formatCoefficient(c) {
  if (Math.abs(c - Math.round(c)) < 1e-12) return String(Math.round(c));
  return formatNumber(c, 6);
}

/** Converts a species formula to upright LaTeX with subscripts and charges. */
export function speciesToLatex(species) {
  const s = String(species ?? '').trim().replace(/\s+/g, '');
  let base = s;
  let charge = '';
  const explicit = s.match(/^(.*?)\^\{?(\d*)([+-])\}?$/);
  if (explicit) {
    base = explicit[1];
    const magnitude = explicit[2] || '';
    const sign = explicit[3];
    charge = magnitude === '' || magnitude === '1' ? sign : `${magnitude}${sign}`;
  } else {
    const tail = s.match(/^(.*?)(\d*)([+-])$/);
    if (tail) {
      const pre = tail[1];
      const digits = tail[2];
      const sign = tail[3];
      if (digits && (/^[A-Z][a-z]?$/.test(pre) || /[\])]$/.test(pre))) {
        base = pre;
        charge = digits === '1' ? sign : `${digits}${sign}`;
      } else {
        base = pre + digits;
        charge = sign;
      }
    }
  }
  let out = '';
  let i = 0;
  while (i < base.length) {
    const ch = base[i];
    if (/[A-Z]/.test(ch)) {
      let sym = ch;
      i += 1;
      if (i < base.length && /[a-z]/.test(base[i])) {
        sym += base[i];
        i += 1;
      }
      out += sym;
    } else if (/[0-9]/.test(ch)) {
      let j = i;
      while (j < base.length && /[0-9]/.test(base[j])) j += 1;
      const digits = base.slice(i, j);
      out += digits.length === 1 ? `_${digits}` : `_{${digits}}`;
      i = j;
    } else if (ch === '·' || ch === '.' || ch === '⋅') {
      out += '\\cdot ';
      i += 1;
    } else {
      out += ch;
      i += 1;
    }
  }
  if (charge) return `\\mathrm{${out}^{${charge}}}`;
  return `\\mathrm{${out}}`;
}

// ---------------------------------------------------------------------------
// Units
// ---------------------------------------------------------------------------

function resolveTimeUnit(unit) {
  const u = unit === undefined || unit === null ? 's' : String(unit);
  if (!(u in TIME_UNITS_SECONDS)) {
    return failure('UNKNOWN_UNIT', `Unknown time unit "${u}". Supported: ${Object.keys(TIME_UNITS_SECONDS).join(', ')}.`);
  }
  return { ok: true, unit: u, seconds: TIME_UNITS_SECONDS[u] };
}

function resolveConcentrationUnit(unit) {
  let u = unit === undefined || unit === null ? 'M' : String(unit);
  if (u === 'µM') u = 'uM';
  if (u === 'mol/L') u = 'M';
  if (!(u in CONCENTRATION_UNITS_MOLAR)) {
    return failure('UNKNOWN_UNIT', `Unknown concentration unit "${u}". Supported: ${Object.keys(CONCENTRATION_UNITS_MOLAR).join(', ')}.`);
  }
  return { ok: true, unit: u, molar: CONCENTRATION_UNITS_MOLAR[u] };
}

function resolveEnergyUnit(unit) {
  let u = unit === undefined || unit === null ? 'kJ/mol' : String(unit).trim();
  const aliases = { J: 'J/mol', kJ: 'kJ/mol', cal: 'cal/mol', kcal: 'kcal/mol' };
  if (u in aliases) u = aliases[u];
  if (!(u in ENERGY_UNITS_J_PER_MOL)) {
    return failure('UNKNOWN_UNIT', `Unknown energy unit "${u}". Supported: J/mol, kJ/mol, cal/mol, kcal/mol, eV.`);
  }
  return { ok: true, unit: u, joulesPerMol: ENERGY_UNITS_J_PER_MOL[u] };
}

function resolveTemperatureUnit(unit) {
  let u = unit === undefined || unit === null ? 'K' : String(unit).trim();
  if (u === '°C' || u === 'C' || u === 'celsius' || u === 'Celsius') u = 'C';
  if (u !== 'K' && u !== 'C') {
    return failure('UNKNOWN_UNIT', `Unknown temperature unit "${u}". Supported: K, C.`);
  }
  return { ok: true, unit: u };
}

function toKelvin(value, unit) {
  if (!isNum(value)) return failure('INVALID_INPUT', 'Temperature must be a finite number.');
  const t = unit === 'C' ? value + CELSIUS_OFFSET_K : value;
  if (!(t > 0)) return failure('INVALID_INPUT', 'Temperature must be above absolute zero (0 K).');
  return { ok: true, kelvin: t };
}

function fromKelvin(kelvin, unit) {
  return unit === 'C' ? kelvin - CELSIUS_OFFSET_K : kelvin;
}

/** Unit of a rate constant for an overall order. */
export function kUnitForOrder(order, opts = {}) {
  if (!isNum(order)) return failure('INVALID_INPUT', 'Order must be a finite number.');
  const t = resolveTimeUnit(opts.timeUnit);
  if (!t.ok) return t;
  const c = resolveConcentrationUnit(opts.concentrationUnit);
  if (!c.ok) return c;
  const exponent = cleanNumber(1 - order);
  const expText = formatExponent(exponent);
  const expLatex = formatExponent(exponent);
  let symbol;
  let latex;
  if (Math.abs(exponent) < 1e-12) {
    symbol = `${t.unit}^-1`;
    latex = `\\mathrm{${t.unit}^{-1}}`;
  } else if (Math.abs(exponent - 1) < 1e-12) {
    symbol = `${c.unit}·${t.unit}^-1`;
    latex = `\\mathrm{${c.unit}\\,${t.unit}^{-1}}`;
  } else if (Number.isInteger(exponent)) {
    symbol = `${c.unit}^${expText}·${t.unit}^-1`;
    latex = `\\mathrm{${c.unit}^{${expLatex}}\\,${t.unit}^{-1}}`;
  } else {
    symbol = `${c.unit}^(${expText})·${t.unit}^-1`;
    latex = `\\mathrm{${c.unit}^{${expLatex}}\\,${t.unit}^{-1}}`;
  }
  return {
    ok: true,
    order: cleanNumber(order),
    timeUnit: t.unit,
    concentrationUnit: c.unit,
    exponent,
    symbol,
    latex,
    description: `Rate constant units for overall order ${formatExponent(order)}: ${symbol}`,
  };
}

function rateUnitInfo(opts = {}) {
  const t = resolveTimeUnit(opts.timeUnit);
  if (!t.ok) return t;
  const c = resolveConcentrationUnit(opts.concentrationUnit);
  if (!c.ok) return c;
  return {
    ok: true,
    symbol: `${c.unit}/${t.unit}`,
    latex: `\\mathrm{${c.unit}\\,${t.unit}^{-1}}`,
    timeUnit: t.unit,
    concentrationUnit: c.unit,
  };
}

/** Converts a rate constant between concentration/time unit systems. */
export function convertK(input) {
  if (!input || typeof input !== 'object') return failure('INVALID_INPUT', 'Expected an options object.');
  const { k, order, from, to } = input;
  if (!isNum(k) || k <= 0) return failure('INVALID_INPUT', 'Rate constant k must be a positive finite number.');
  if (!isNum(order)) return failure('INVALID_INPUT', 'Order must be a finite number.');
  if (!from || !to) return failure('INVALID_INPUT', 'Both "from" and "to" unit sets are required.');
  const fT = resolveTimeUnit(from.timeUnit);
  if (!fT.ok) return fT;
  const fC = resolveConcentrationUnit(from.concentrationUnit);
  if (!fC.ok) return fC;
  const tT = resolveTimeUnit(to.timeUnit);
  if (!tT.ok) return tT;
  const tC = resolveConcentrationUnit(to.concentrationUnit);
  if (!tC.ok) return tC;
  const concFactor = Math.pow(tC.molar / fC.molar, order - 1);
  const timeFactor = tT.seconds / fT.seconds;
  const factor = cleanNumber(concFactor * timeFactor);
  const value = cleanNumber(k * factor);
  const fromUnit = kUnitForOrder(order, { timeUnit: fT.unit, concentrationUnit: fC.unit });
  const toUnit = kUnitForOrder(order, { timeUnit: tT.unit, concentrationUnit: tC.unit });
  return {
    ok: true,
    value,
    factor,
    order: cleanNumber(order),
    fromUnit: fromUnit.symbol,
    toUnit: toUnit.symbol,
    k,
    steps: [
      { title: 'Units of a rate constant', detail: `k has units (concentration)^(1 - n) (time)^-1 with n = ${formatExponent(order)}.` },
      { title: 'Concentration conversion', detail: `(${tC.unit} / ${fC.unit})^(n - 1) = ${formatNumber(concFactor, 6)}` },
      { title: 'Time conversion', detail: `(${tT.unit} / ${fT.unit})^-1 = ${formatNumber(timeFactor, 6)}` },
      { title: 'Result', detail: `${formatNumber(k, 6)} ${fromUnit.symbol} = ${formatNumber(value, 6)} ${toUnit.symbol}` },
    ],
    summary: `${formatNumber(k, 6)} ${fromUnit.symbol} = ${formatNumber(value, 6)} ${toUnit.symbol}`,
  };
}

/** Converts a reaction rate between concentration/time unit systems. */
export function convertRate(input) {
  if (!input || typeof input !== 'object') return failure('INVALID_INPUT', 'Expected an options object.');
  const { rate, from, to } = input;
  if (!isNum(rate) || rate < 0) return failure('INVALID_INPUT', 'Rate must be a non-negative finite number.');
  if (!from || !to) return failure('INVALID_INPUT', 'Both "from" and "to" unit sets are required.');
  const fT = resolveTimeUnit(from.timeUnit);
  if (!fT.ok) return fT;
  const fC = resolveConcentrationUnit(from.concentrationUnit);
  if (!fC.ok) return fC;
  const tT = resolveTimeUnit(to.timeUnit);
  if (!tT.ok) return tT;
  const tC = resolveConcentrationUnit(to.concentrationUnit);
  if (!tC.ok) return tC;
  const factor = (fC.molar / tC.molar) * (tT.seconds / fT.seconds);
  const value = cleanNumber(rate * factor);
  const fromUnit = rateUnitInfo({ timeUnit: fT.unit, concentrationUnit: fC.unit });
  const toUnit = rateUnitInfo({ timeUnit: tT.unit, concentrationUnit: tC.unit });
  return {
    ok: true,
    value,
    factor: cleanNumber(factor),
    fromUnit: fromUnit.symbol,
    toUnit: toUnit.symbol,
    rate,
    steps: [
      { title: 'Rate units', detail: `A rate is an amount of concentration per unit time: ${fromUnit.symbol}.` },
      { title: 'Convert', detail: `${formatNumber(rate, 6)} ${fromUnit.symbol} × ${formatNumber(factor, 6)} = ${formatNumber(value, 6)} ${toUnit.symbol}` },
    ],
    summary: `${formatNumber(rate, 6)} ${fromUnit.symbol} = ${formatNumber(value, 6)} ${toUnit.symbol}`,
  };
}

// ---------------------------------------------------------------------------
// Reaction equations (stoichiometric coefficients, species, states)
// ---------------------------------------------------------------------------

function splitReactionSide(text) {
  const s = String(text ?? '').trim();
  if (!s) return [];
  if (/\s\+\s/.test(s)) return s.split(/\s+\+\s+/).map(x => x.trim()).filter(Boolean);
  const out = [];
  let cur = '';
  let depth = 0;
  for (let i = 0; i < s.length; i += 1) {
    const ch = s[i];
    if ('([{'.includes(ch)) depth += 1;
    else if (')]}'.includes(ch)) depth = Math.max(0, depth - 1);
    if (ch === '+' && depth === 0) {
      const prev = s[i - 1] || '';
      const next = s[i + 1] || '';
      if (prev !== '^' && /[A-Za-z0-9([]/.test(next)) {
        if (cur.trim()) out.push(cur.trim());
        cur = '';
        continue;
      }
    }
    cur += ch;
  }
  if (cur.trim()) out.push(cur.trim());
  return out;
}

function parseSpeciesToken(token) {
  let s = String(token).trim();
  let state = null;
  const stateMatch = s.match(/\((s|l|g|aq|cr|am)\)$/);
  if (stateMatch) {
    state = stateMatch[1];
    s = s.slice(0, s.length - stateMatch[0].length).trim();
  }
  let coefficient = 1;
  const coefMatch = s.match(/^(\d+(?:\.\d+)?)\s*/);
  if (coefMatch) {
    coefficient = Number(coefMatch[1]);
    s = s.slice(coefMatch[0].length).trim();
  }
  s = s.replace(/\s+/g, '');
  if (!s) return failure('PARSE_ERROR', `Could not read a species from "${token}".`);
  if (!(coefficient > 0)) return failure('PARSE_ERROR', `Coefficient must be positive in "${token}".`);
  return { ok: true, coefficient, species: s, state };
}

function formatSpeciesToken(part) {
  const coef = Math.abs(part.coefficient - 1) < 1e-12 ? '' : formatCoefficient(part.coefficient);
  const state = part.state ? `(${part.state})` : '';
  return `${coef}${part.species}${state}`;
}

/** Parses a reaction equation into reactants, products, states and arrow type. */
export function parseEquation(input) {
  if (typeof input !== 'string' || !input.trim()) {
    return failure('PARSE_ERROR', 'Equation must be a non-empty string.');
  }
  let text = input.trim();
  const ce = text.match(/^\\ce\s*\{([\s\S]*)\}$/);
  if (ce) text = ce[1].trim();
  text = text
    .replace(/\\longrightarrow|\\rightarrow|\\to\b/g, '→')
    .replace(/\\rightleftharpoons|\\leftrightharpoons|\\leftrightarrow/g, '⇌')
    .replace(/\\leftarrow|\\gets\b/g, '←');
  const arrowMatch = text.match(/(<=>|<->|<--|-->|⟶|⇌|⇄|→|←|->|<-|=>)/);
  if (!arrowMatch) return failure('PARSE_ERROR', 'No reaction arrow found. Use e.g. "2NO + O2 -> 2NO2".');
  const rawArrow = arrowMatch[0];
  if (['<--', '<-', '←'].includes(rawArrow)) {
    return failure('PARSE_ERROR', 'Left-pointing arrows are not supported; write the reaction in the forward direction.');
  }
  const leftText = text.slice(0, arrowMatch.index).trim();
  let rightText = text.slice(arrowMatch.index + rawArrow.length).trim();
  // Drop conditions written as [heat] directly after the arrow.
  rightText = rightText.replace(/^(?:\[[^\]]*\]\s*)+/, '').trim();
  if (!leftText || !rightText) {
    return failure('PARSE_ERROR', 'Both sides of the equation must contain at least one species.');
  }
  const reversible = ['<=>', '<->', '⇌', '⇄'].includes(rawArrow);
  const arrow = reversible ? '⇌' : '→';
  const parseSide = (sideText) => {
    const tokens = splitReactionSide(sideText);
    if (!tokens.length) return failure('PARSE_ERROR', `Empty side in "${sideText}".`);
    const out = [];
    for (const tok of tokens) {
      const parsed = parseSpeciesToken(tok);
      if (!parsed.ok) return parsed;
      out.push({ coefficient: parsed.coefficient, species: parsed.species, state: parsed.state });
    }
    return { ok: true, parts: out };
  };
  const left = parseSide(leftText);
  if (!left.ok) return left;
  const right = parseSide(rightText);
  if (!right.ok) return right;
  const lhs = left.parts.map(formatSpeciesToken).join(' + ');
  const rhs = right.parts.map(formatSpeciesToken).join(' + ');
  const equation = `${lhs} ${arrow} ${rhs}`;
  return {
    ok: true,
    reactants: left.parts,
    products: right.parts,
    arrow,
    reversible,
    text: equation,
    latex: `\\ce{${equation}}`,
  };
}

function reactionSpeciesOrder(parsed) {
  const seen = new Set();
  const order = [];
  for (const part of parsed.reactants) {
    if (!seen.has(part.species)) {
      seen.add(part.species);
      order.push(part.species);
    }
  }
  return order;
}

// ---------------------------------------------------------------------------
// Rate-law expressions
// ---------------------------------------------------------------------------

function parseOrders(orders) {
  if (orders === undefined || orders === null) {
    return failure('INVALID_INPUT', 'Rate-law orders are required.');
  }
  let terms = [];
  if (Array.isArray(orders)) {
    for (const item of orders) {
      if (!item || typeof item !== 'object' || typeof item.species !== 'string') {
        return failure('INVALID_INPUT', 'Each order entry must look like { species, order }.');
      }
      terms.push({ species: item.species.trim(), order: item.order });
    }
  } else if (typeof orders === 'object') {
    for (const [species, order] of Object.entries(orders)) {
      terms.push({ species: String(species).trim(), order });
    }
  } else {
    return failure('INVALID_INPUT', 'Orders must be an object mapping species to order or an array of { species, order }.');
  }
  if (!terms.length) return failure('INVALID_INPUT', 'At least one rate-law term is required.');
  const seen = new Set();
  for (const term of terms) {
    if (!term.species) return failure('INVALID_INPUT', 'Species names in a rate law cannot be empty.');
    if (seen.has(term.species)) return failure('INVALID_INPUT', `Duplicate order for species "${term.species}".`);
    seen.add(term.species);
    if (!isNum(term.order)) return failure('INVALID_INPUT', `Order for "${term.species}" must be a finite number.`);
    term.order = cleanOrder(term.order);
  }
  return { ok: true, terms };
}

function constantLatex(symbol) {
  if (symbol === 'k') return 'k';
  const idx = symbol.indexOf('_');
  if (idx > 0) {
    return `${symbol.slice(0, idx)}_{\\mathrm{${symbol.slice(idx + 1)}}}`;
  }
  return `\\mathrm{${symbol}}`;
}

function rateLawExpression(terms, constantSymbol = 'k') {
  const positive = terms.filter(t => t.order > 0);
  const negative = terms.filter(t => t.order < 0);
  const termText = (t) => {
    const exp = Math.abs(t.order);
    return exp === 1 ? `[${t.species}]` : `[${t.species}]^${expText(exp)}`;
  };
  const termLatex = (t) => {
    const exp = Math.abs(t.order);
    return exp === 1 ? `[${speciesToLatex(t.species)}]` : `[${speciesToLatex(t.species)}]^{${formatExponent(exp)}}`;
  };
  const numText = positive.map(termText).join('');
  const denText = negative.map(termText).join('');
  const numLatex = positive.map(termLatex).join('');
  const denLatex = negative.map(termLatex).join('');
  let expression = `rate = ${constantSymbol}${numText}`;
  if (denText) expression += `/${negative.length > 1 ? `(${denText})` : denText}`;
  let latex = `\\mathrm{rate} = ${constantLatex(constantSymbol)}${numLatex}`;
  if (denLatex) latex = `\\mathrm{rate} = \\dfrac{${constantLatex(constantSymbol)}${numLatex}}{${denLatex}}`;
  return { expression, latex };
}

/** Builds the rate-law expression and units from a reaction and empirical orders. */
export function rateLaw(input) {
  if (!input || typeof input !== 'object') return failure('INVALID_INPUT', 'Expected an options object.');
  const parsedOrders = parseOrders(input.orders);
  if (!parsedOrders.ok) return parsedOrders;
  let reaction = null;
  let reactantOrder = [];
  if (input.reaction !== undefined && input.reaction !== null) {
    reaction = parseEquation(input.reaction);
    if (!reaction.ok) return reaction;
    reactantOrder = reactionSpeciesOrder(reaction);
    const provided = new Map(parsedOrders.terms.map(t => [t.species, t]));
    const missing = reactantOrder.filter(sp => !provided.has(sp));
    if (missing.length) {
      return failure('INVALID_INPUT', `Missing rate-law order for reactant${missing.length > 1 ? 's' : ''}: ${missing.join(', ')}.`);
    }
    const sorted = [];
    for (const sp of reactantOrder) sorted.push(provided.get(sp));
    const extras = parsedOrders.terms
      .filter(t => !reactantOrder.includes(t.species))
      .sort((a, b) => cmpStr(a.species, b.species));
    parsedOrders.terms = [...sorted, ...extras];
  } else {
    parsedOrders.terms.sort((a, b) => cmpStr(a.species, b.species));
  }
  const terms = parsedOrders.terms.map(t => ({
    species: t.species,
    order: t.order,
    reactantCoefficient: reaction ? (reaction.reactants.find(r => r.species === t.species)?.coefficient ?? null) : null,
  }));
  const overallOrder = cleanOrder(terms.reduce((sum, t) => sum + t.order, 0));
  const units = kUnitForOrder(overallOrder, input);
  if (!units.ok) return units;
  const rendered = rateLawExpression(terms, input.constantSymbol || 'k');
  const orders = {};
  for (const t of terms) orders[t.species] = t.order;
  const steps = [
    { title: 'Rate law', detail: rendered.expression },
    { title: 'Overall order', detail: `Sum the exponents: ${terms.map(t => formatExponent(t.order)).join(' + ')} = ${formatExponent(overallOrder)}.` },
    { title: 'Units of k', detail: `For overall order ${formatExponent(overallOrder)}, k has units ${units.symbol}.` },
  ];
  return {
    ok: true,
    reaction: reaction ? reaction.text : null,
    terms,
    orders,
    overallOrder,
    expression: rendered.expression,
    latex: rendered.latex,
    kUnit: { symbol: units.symbol, latex: units.latex, timeUnit: units.timeUnit, concentrationUnit: units.concentrationUnit },
    steps,
    summary: `${rendered.expression} (overall order ${formatExponent(overallOrder)})`,
  };
}

/** Evaluates a rate law at given concentrations. */
export function evaluateRateLaw(input) {
  if (!input || typeof input !== 'object') return failure('INVALID_INPUT', 'Expected an options object.');
  const { k, concentrations } = input;
  if (!isNum(k) || k < 0) return failure('INVALID_INPUT', 'Rate constant k must be a non-negative finite number.');
  if (!concentrations || typeof concentrations !== 'object') {
    return failure('INVALID_INPUT', 'concentrations must be an object mapping species to concentration.');
  }
  const parsedOrders = parseOrders(input.orders);
  if (!parsedOrders.ok) return parsedOrders;
  const terms = parsedOrders.terms;
  for (const t of terms) {
    if (!(t.species in concentrations)) {
      return failure('INVALID_INPUT', `Concentration missing for species "${t.species}".`);
    }
    const c = concentrations[t.species];
    if (!isNum(c) || c < 0) {
      return failure('INVALID_INPUT', `Concentration for "${t.species}" must be a non-negative finite number.`);
    }
    if (c === 0 && t.order < 0) {
      return failure('NO_SOLUTION', `Zero concentration for "${t.species}" with negative order ${formatExponent(t.order)} is undefined.`);
    }
  }
  let rate = k;
  const factorParts = [];
  const termsOut = [];
  for (const t of terms) {
    const c = concentrations[t.species];
    const contribution = Math.pow(c, t.order);
    rate *= contribution;
    factorParts.push(t.order === 1 ? formatNumber(c, 6) : `${formatNumber(c, 6)}^${expText(t.order)}`);
    termsOut.push({ species: t.species, order: t.order, concentration: c, contribution: cleanNumber(contribution) });
  }
  rate = cleanNumber(rate);
  const overallOrder = cleanOrder(terms.reduce((sum, t) => sum + t.order, 0));
  const units = rateUnitInfo(input);
  if (!units.ok) return units;
  const kUnits = kUnitForOrder(overallOrder, input);
  const substitution = termsOut.length
    ? `rate = ${formatNumber(k, 6)} × ${termsOut.map(t => (t.order === 1 ? `[${t.species}]` : `[${t.species}]^${expText(t.order)}`)).join(' × ')} = ${formatNumber(k, 6)} × ${factorParts.join(' × ')} = ${formatNumber(rate, 6)} ${units.symbol}`
    : `rate = ${formatNumber(rate, 6)} ${units.symbol}`;
  return {
    ok: true,
    rate,
    units: units.symbol,
    latexUnits: units.latex,
    k,
    orders: Object.fromEntries(terms.map(t => [t.species, t.order])),
    overallOrder,
    terms: termsOut,
    kUnit: kUnits.ok ? kUnits.symbol : null,
    substitution,
    steps: [
      { title: 'Substitute concentrations', detail: substitution },
      { title: 'Result', detail: `rate = ${formatNumber(rate, 6)} ${units.symbol}` },
    ],
    summary: `rate = ${formatNumber(rate, 6)} ${units.symbol}`,
  };
}

/** Multiplicative change in rate when concentrations are scaled. */
export function rateChangeFactor(input) {
  if (!input || typeof input !== 'object') return failure('INVALID_INPUT', 'Expected an options object.');
  const parsedOrders = parseOrders(input.orders);
  if (!parsedOrders.ok) return parsedOrders;
  const changes = input.changes;
  if (!changes || typeof changes !== 'object') {
    return failure('INVALID_INPUT', 'changes must be an object mapping species to concentration factors.');
  }
  let factor = 1;
  const parts = [];
  for (const t of parsedOrders.terms) {
    let f = 1;
    if (t.species in changes) {
      f = changes[t.species];
      if (!isNum(f) || f < 0) return failure('INVALID_INPUT', `Change factor for "${t.species}" must be a non-negative finite number.`);
      if (f === 0 && t.order < 0) return failure('NO_SOLUTION', `A zero factor for "${t.species}" with negative order ${formatExponent(t.order)} is undefined.`);
    }
    const contribution = Math.pow(f, t.order);
    factor *= contribution;
    if (f !== 1) {
      parts.push(`${formatNumber(f, 6)}^${expText(t.order)}`);
    }
  }
  factor = cleanNumber(factor);
  const extra = {};
  if (input.rate !== undefined && input.rate !== null) {
    if (!isNum(input.rate) || input.rate < 0) return failure('INVALID_INPUT', 'rate must be a non-negative finite number.');
    extra.originalRate = input.rate;
    extra.newRate = cleanNumber(input.rate * factor);
  }
  const steps = [];
  if (parts.length) {
    steps.push({ title: 'Scale each concentration term', detail: `The rate is multiplied by ${parts.join(' × ')}.` });
  } else {
    steps.push({ title: 'No concentration changes', detail: 'All concentration factors are 1, so the rate is unchanged.' });
  }
  steps.push({ title: 'Result', detail: `Rate factor = ${formatNumber(factor, 6)}${extra.newRate !== undefined ? `; new rate = ${formatNumber(extra.newRate, 6)}` : ''}.` });
  return {
    ok: true,
    factor,
    ...extra,
    steps,
    summary: `The rate changes by a factor of ${formatNumber(factor, 6)}${extra.newRate !== undefined ? ` (new rate ${formatNumber(extra.newRate, 6)})` : ''}.`,
  };
}

/** Average rate over a time interval from two concentration readings. */
export function averageRate(input) {
  if (!input || typeof input !== 'object') return failure('INVALID_INPUT', 'Expected an options object.');
  const { from, to } = input;
  if (!from || !to || typeof from !== 'object' || typeof to !== 'object') {
    return failure('INVALID_INPUT', 'from and to must look like { t, c } (time and concentration).');
  }
  if (!isNum(from.t) || !isNum(from.c) || !isNum(to.t) || !isNum(to.c)) {
    return failure('INVALID_INPUT', 'Times and concentrations must be finite numbers.');
  }
  if (!(to.t > from.t)) return failure('INVALID_INPUT', 'The final time must be greater than the initial time.');
  const coefficient = input.coefficient === undefined ? 1 : input.coefficient;
  if (!isNum(coefficient) || coefficient <= 0) return failure('INVALID_INPUT', 'coefficient must be a positive finite number.');
  let role = input.role === undefined ? 'reactant' : String(input.role).toLowerCase();
  if (!['reactant', 'product'].includes(role)) return failure('INVALID_INPUT', 'role must be "reactant" or "product".');
  const units = input.timeUnit || input.concentrationUnit
    ? rateUnitInfo(input)
    : { ok: true, symbol: 'M/s', latex: '\\mathrm{M\\,s^{-1}}', timeUnit: 's', concentrationUnit: 'M' };
  if (!units.ok) return units;
  const deltaT = to.t - from.t;
  const deltaC = to.c - from.c;
  const changeRate = cleanNumber(deltaC / deltaT);
  const speciesRate = cleanNumber(role === 'reactant' ? -changeRate : changeRate);
  const reactionRate = cleanNumber(speciesRate / coefficient);
  const warnings = [];
  if (speciesRate < 0) warnings.push(`The concentration moved in the direction opposite to a ${role}; check the data or the role.`);
  return {
    ok: true,
    role,
    coefficient,
    deltaT: cleanNumber(deltaT),
    deltaC: cleanNumber(deltaC),
    changeRate,
    speciesRate,
    reactionRate,
    units: units.symbol,
    warnings,
    steps: [
      { title: 'Interval', detail: `Δt = ${formatNumber(to.t, 6)} - ${formatNumber(from.t, 6)} = ${formatNumber(deltaT, 6)} ${units.timeUnit}; Δc = ${formatNumber(to.c, 6)} - ${formatNumber(from.c, 6)} = ${formatNumber(deltaC, 6)} ${units.concentrationUnit}.` },
      { title: 'Rate of change of the species', detail: `Δc/Δt = ${formatNumber(changeRate, 6)} ${units.symbol}; for a ${role}, the rate of ${role === 'reactant' ? 'disappearance' : 'formation'} is ${formatNumber(speciesRate, 6)} ${units.symbol}.` },
      { title: 'Reaction rate', detail: `Divide by the stoichiometric coefficient ${formatCoefficient(coefficient)}: reaction rate = ${formatNumber(reactionRate, 6)} ${units.symbol}.` },
    ],
    summary: `Average reaction rate = ${formatNumber(reactionRate, 6)} ${units.symbol} over ${formatNumber(deltaT, 6)} ${units.timeUnit}.`,
  };
}

/** Signed rates of change of every species from one species' rate. */
export function stoichiometricRates(input) {
  if (!input || typeof input !== 'object') return failure('INVALID_INPUT', 'Expected an options object.');
  const parsed = parseEquation(input.reaction);
  if (!parsed.ok) return parsed;
  const given = input.given;
  if (!given || typeof given !== 'object' || typeof given.species !== 'string') {
    return failure('INVALID_INPUT', 'given must look like { species, rate } or { species, rate, direction }.');
  }
  if (!isNum(given.rate) || given.rate < 0) {
    return failure('INVALID_INPUT', 'given.rate must be a non-negative finite number.');
  }
  let signedGiven = given.rate;
  if (given.direction !== undefined) {
    const dir = String(given.direction).toLowerCase();
    if (!['consumed', 'formation', 'formed', 'produced', 'reactant', 'product'].includes(dir)) {
      return failure('INVALID_INPUT', 'given.direction must be "consumed" or "formed".');
    }
    signedGiven = ['consumed', 'reactant'].includes(dir) ? -given.rate : given.rate;
  }
  const net = new Map();
  const order = [];
  const add = (parts, sign) => {
    for (const part of parts) {
      if (!net.has(part.species)) {
        net.set(part.species, 0);
        order.push(part.species);
      }
      net.set(part.species, net.get(part.species) + sign * part.coefficient);
    }
  };
  add(parsed.reactants, -1);
  add(parsed.products, 1);
  const nu = net.get(given.species);
  if (nu === undefined) {
    return failure('INVALID_INPUT', `Species "${given.species}" is not present in the reaction.`);
  }
  if (!nu) {
    return failure('INVALID_INPUT', `Species "${given.species}" cancels from the net reaction.`);
  }
  const reactionRate = cleanNumber(signedGiven / nu);
  const rates = {};
  for (const sp of order) {
    const n = net.get(sp);
    if (n !== 0) rates[sp] = cleanNumber(n * reactionRate);
  }
  const units = input.timeUnit || input.concentrationUnit
    ? rateUnitInfo(input)
    : { ok: true, symbol: 'M/s', latex: '\\mathrm{M\\,s^{-1}}', timeUnit: 's', concentrationUnit: 'M' };
  if (!units.ok) return units;
  return {
    ok: true,
    reaction: parsed.text,
    given: { species: given.species, signedRate: cleanNumber(signedGiven), coefficient: nu },
    reactionRate,
    rates,
    units: units.symbol,
    steps: [
      { title: 'Relate species rates', detail: 'For aA + bB -> cC + dD, -(1/a)d[A]/dt = -(1/b)d[B]/dt = (1/c)d[C]/dt = (1/d)d[D]/dt = reaction rate.' },
      { title: 'Divide by the stoichiometric coefficient', detail: `Reaction rate = (${formatNumber(signedGiven, 6)}) / (${formatCoefficient(nu)}) = ${formatNumber(reactionRate, 6)} ${units.symbol}.` },
      { title: 'Scale by each coefficient', detail: order.filter(sp => net.get(sp) !== 0).map(sp => `${sp}: ${formatNumber(net.get(sp) * reactionRate, 6)}`).join(', ') },
    ],
    summary: `Reaction rate = ${formatNumber(reactionRate, 6)} ${units.symbol}; ` + Object.entries(rates).map(([sp, r]) => `${sp} ${formatNumber(r, 6)}`).join(', '),
  };
}

// ---------------------------------------------------------------------------
// Linear regression and least squares
// ---------------------------------------------------------------------------

function cmpStr(a, b) {
  return a < b ? -1 : a > b ? 1 : 0;
}

function linearRegression(xs, ys) {
  const n = xs.length;
  if (n < 2) return failure('INVALID_INPUT', 'At least two data points are required for a linear fit.');
  if (xs.length !== ys.length) return failure('INVALID_INPUT', 'x and y arrays must have the same length.');
  let meanX = 0;
  let meanY = 0;
  for (let i = 0; i < n; i += 1) {
    if (!isNum(xs[i]) || !isNum(ys[i])) return failure('INVALID_INPUT', 'Fit data must be finite numbers.');
    meanX += xs[i];
    meanY += ys[i];
  }
  meanX /= n;
  meanY /= n;
  let sxx = 0;
  let sxy = 0;
  let syy = 0;
  for (let i = 0; i < n; i += 1) {
    const dx = xs[i] - meanX;
    const dy = ys[i] - meanY;
    sxx += dx * dx;
    sxy += dx * dy;
    syy += dy * dy;
  }
  if (sxx === 0) return failure('NO_SOLUTION', 'The x values must not all be equal.');
  const slope = sxy / sxx;
  const intercept = meanY - slope * meanX;
  let ssRes = 0;
  for (let i = 0; i < n; i += 1) {
    const pred = slope * xs[i] + intercept;
    const r = ys[i] - pred;
    ssRes += r * r;
  }
  const r2 = syy === 0 ? 1 : 1 - ssRes / syy;
  return { ok: true, slope, intercept, r2, n, meanX, meanY, sxx, sxy, syy, ssRes };
}

function solveLinearSystem(matrix, rhs) {
  const n = rhs.length;
  const a = matrix.map((row, i) => [...row, rhs[i]]);
  for (let col = 0; col < n; col += 1) {
    let pivot = col;
    for (let r = col + 1; r < n; r += 1) {
      if (Math.abs(a[r][col]) > Math.abs(a[pivot][col])) pivot = r;
    }
    if (Math.abs(a[pivot][col]) < 1e-14) return null;
    [a[col], a[pivot]] = [a[pivot], a[col]];
    for (let r = 0; r < n; r += 1) {
      if (r === col) continue;
      const factor = a[r][col] / a[col][col];
      if (factor === 0) continue;
      for (let c = col; c <= n; c += 1) a[r][c] -= factor * a[col][c];
    }
  }
  const x = new Array(n).fill(0);
  for (let i = 0; i < n; i += 1) x[i] = a[i][n] / a[i][i];
  return x;
}

function normalizeExperiments(input) {
  if (!input || typeof input !== 'object') return failure('INVALID_INPUT', 'Expected an options object.');
  const raw = input.experiments;
  if (!Array.isArray(raw) || raw.length < 2) {
    return failure('INVALID_INPUT', 'At least two experiments are required.');
  }
  const reserved = new Set(['concentrations', 'rate', 'initialRate', 'name', 'run', 'id', 'note', 'units']);
  const runs = [];
  for (let i = 0; i < raw.length; i += 1) {
    const ex = raw[i];
    if (!ex || typeof ex !== 'object') return failure('INVALID_INPUT', `Experiment ${i + 1} must be an object.`);
    const rate = ex.rate !== undefined ? ex.rate : ex.initialRate;
    if (!isNum(rate) || rate <= 0) {
      return failure('INVALID_INPUT', `Experiment ${i + 1} needs a positive finite rate (use "rate" or "initialRate").`);
    }
    let concentrations;
    if (ex.concentrations && typeof ex.concentrations === 'object') {
      concentrations = { ...ex.concentrations };
    } else {
      concentrations = {};
      for (const [key, value] of Object.entries(ex)) {
        if (!reserved.has(key)) concentrations[key] = value;
      }
    }
    const keys = Object.keys(concentrations);
    if (!keys.length) return failure('INVALID_INPUT', `Experiment ${i + 1} has no concentrations.`);
    for (const key of keys) {
      const c = concentrations[key];
      if (!isNum(c) || c < 0) {
        return failure('INVALID_INPUT', `Concentration of "${key}" in experiment ${i + 1} must be a non-negative finite number.`);
      }
    }
    runs.push({ index: i + 1, concentrations, rate });
  }
  let reactants = input.reactants;
  if (reactants !== undefined && reactants !== null) {
    if (!Array.isArray(reactants) || !reactants.length) {
      return failure('INVALID_INPUT', 'reactants must be a non-empty array of species names.');
    }
    reactants = reactants.map(r => String(r).trim());
  } else {
    const seen = new Set();
    reactants = [];
    for (const run of runs) {
      for (const key of Object.keys(run.concentrations)) {
        if (!seen.has(key)) {
          seen.add(key);
          reactants.push(key);
        }
      }
    }
  }
  for (const run of runs) {
    for (const r of reactants) {
      if (!(r in run.concentrations)) {
        return failure('INVALID_INPUT', `Experiment ${run.index} is missing a concentration for "${r}".`);
      }
    }
  }
  return { ok: true, runs, reactants };
}

function defaultUnits(input) {
  const t = resolveTimeUnit(input.timeUnit);
  if (!t.ok) return t;
  const c = resolveConcentrationUnit(input.concentrationUnit);
  if (!c.ok) return c;
  return { ok: true, timeUnit: t.unit, concentrationUnit: c.unit };
}

// ---------------------------------------------------------------------------
// Method of initial rates
// ---------------------------------------------------------------------------

/** Determines reaction orders and k from a table of initial-rate experiments. */
export function ordersFromInitialRates(input) {
  const normalized = normalizeExperiments(input);
  if (!normalized.ok) return normalized;
  const units = defaultUnits(input || {});
  if (!units.ok) return units;
  const { runs, reactants } = normalized;
  const sameConcentration = (a, b) => Math.abs(a - b) <= 1e-9 * Math.max(1, Math.abs(a), Math.abs(b));
  const orders = {};
  const pairSteps = [];
  const warnings = [];
  let method = 'ratios';
  let fallbackNeeded = false;
  const pairData = {};
  for (const r of reactants) {
    const pairs = [];
    for (let i = 0; i < runs.length; i += 1) {
      for (let j = i + 1; j < runs.length; j += 1) {
        let sameOthers = true;
        const held = [];
        for (const other of reactants) {
          if (other === r) continue;
          const a = runs[i].concentrations[other];
          const b = runs[j].concentrations[other];
          if (!sameConcentration(a, b)) {
            sameOthers = false;
            break;
          }
          held.push(`${other} = ${formatNumber(a, 6)} ${units.concentrationUnit}`);
        }
        if (!sameOthers) continue;
        const ci = runs[i].concentrations[r];
        const cj = runs[j].concentrations[r];
        if (ci === cj || !(ci > 0) || !(cj > 0)) continue;
        if (!(runs[i].rate > 0) || !(runs[j].rate > 0)) continue;
        const order = Math.log(runs[j].rate / runs[i].rate) / Math.log(cj / ci);
        pairs.push({ i, j, order });
      }
    }
    pairData[r] = pairs;
    if (!pairs.length) fallbackNeeded = true;
  }
  if (!fallbackNeeded) {
    for (const r of reactants) {
      const pairs = pairData[r];
      const values = pairs.map(p => p.order);
      const mean = values.reduce((a, b) => a + b, 0) / values.length;
      orders[r] = cleanOrder(mean);
      const spread = Math.max(...values) - Math.min(...values);
      if (spread > 1e-6) {
        warnings.push(`Orders for "${r}" differ between run pairs by ${formatNumber(spread, 3)}; using their average.`);
      }
      for (const p of pairs) {
        const heldText = [];
        for (const other of reactants) {
          if (other === r) continue;
          heldText.push(`${other} = ${formatNumber(runs[p.i].concentrations[other], 6)} ${units.concentrationUnit}`);
        }
        pairSteps.push({
          title: `Order in ${r}: compare runs ${p.i + 1} and ${p.j + 1}`,
          detail: `${heldText.length ? `${heldText.join(', ')} held constant. ` : ''}rate ratio = ${formatNumber(runs[p.j].rate / runs[p.i].rate, 6)}, concentration ratio = ${formatNumber(runs[p.j].concentrations[r] / runs[p.i].concentrations[r], 6)}; order = ln(rate ratio) / ln(concentration ratio) = ${formatNumber(p.order, 6)}.`,
        });
      }
    }
  } else {
    method = 'least_squares';
    const validRuns = runs.filter(run => reactants.every(r => run.concentrations[r] > 0));
    const p = reactants.length + 1;
    if (validRuns.length < p) {
      const missing = reactants.filter(r => !pairData[r].length);
      return failure(
        'INVALID_INPUT',
        `Cannot isolate the order in ${missing.join(', ')}: no pair of runs holds the other reactants constant, and there are not enough runs with positive concentrations for a least-squares fit.`,
      );
    }
    const xtx = Array.from({ length: p }, () => new Array(p).fill(0));
    const xty = new Array(p).fill(0);
    for (const run of validRuns) {
      const row = [1, ...reactants.map(r => Math.log(run.concentrations[r]))];
      const y = Math.log(run.rate);
      for (let a = 0; a < p; a += 1) {
        xty[a] += row[a] * y;
        for (let b = 0; b < p; b += 1) xtx[a][b] += row[a] * row[b];
      }
    }
    const beta = solveLinearSystem(xtx, xty);
    if (!beta) {
      return failure('NO_SOLUTION', 'The initial-rate experiments do not vary the concentrations independently enough to determine every order.');
    }
    for (let k = 0; k < reactants.length; k += 1) orders[reactants[k]] = cleanOrder(beta[k + 1]);
    pairSteps.push({
      title: 'Least-squares fit of ln(rate) versus ln(concentration)',
      detail: `The orders are not isolated by any single-factor pair of runs, so ln(rate) = ln(k) + ${reactants.map((r, idx) => `${formatExponent(beta[idx + 1])} ln[${r}]`).join(' + ')} was fitted over ${validRuns.length} runs.`,
    });
  }
  const kValues = [];
  for (const run of runs) {
    let denom = 1;
    for (const r of reactants) {
      const c = run.concentrations[r];
      if (c === 0 && orders[r] < 0) {
        return failure('NO_SOLUTION', `Run ${run.index} has zero concentration of "${r}" with negative order; k is undefined.`);
      }
      denom *= Math.pow(c, orders[r]);
    }
    if (!(denom > 0)) {
      return failure('NO_SOLUTION', `Run ${run.index} gives a zero concentration product; k is undefined.`);
    }
    kValues.push({ run: run.index, k: cleanNumber(run.rate / denom) });
  }
  const kList = kValues.map(v => v.k);
  const kMean = cleanNumber(kList.reduce((a, b) => a + b, 0) / kList.length);
  const minK = Math.min(...kList);
  const maxK = Math.max(...kList);
  const relativeSpread = kMean > 0 ? cleanNumber((maxK - minK) / kMean) : 0;
  if (relativeSpread > 1e-3) {
    warnings.push(`The rate constant varies between runs (relative spread ${formatNumber(relativeSpread, 3)}); check the data.`);
  }
  const overallOrder = cleanOrder(reactants.reduce((sum, r) => sum + orders[r], 0));
  const terms = reactants.map(r => ({ species: r, order: orders[r] }));
  const rendered = rateLawExpression(terms, input.constantSymbol || 'k');
  const kUnits = kUnitForOrder(overallOrder, units);
  kValues.forEach((v) => {
    pairSteps.push({ title: `Rate constant from run ${v.run}`, detail: `k = rate / Π[species]^order = ${formatNumber(v.k, 6)} ${kUnits.ok ? kUnits.symbol : ''}`.trim() + '.' });
  });
  const steps = [
    { title: 'Method of initial rates', detail: 'Compare runs in which one reactant changes concentration while the others are held constant; the ratio of rates gives the order in that reactant.' },
    ...pairSteps,
    { title: 'Write the rate law', detail: rendered.expression },
    { title: 'Overall order', detail: `Sum the individual orders: ${reactants.map(r => formatExponent(orders[r])).join(' + ')} = ${formatExponent(overallOrder)}.` },
    { title: 'Rate constant', detail: `Mean k = ${formatNumber(kMean, 6)} ${kUnits.ok ? kUnits.symbol : ''} (relative spread ${formatNumber(relativeSpread, 3)}).`.trim() },
  ];
  return {
    ok: true,
    reactants,
    orders,
    overallOrder,
    k: kMean,
    kUnit: kUnits.ok ? { symbol: kUnits.symbol, latex: kUnits.latex } : null,
    expression: rendered.expression,
    latex: rendered.latex,
    method,
    runs: runs.length,
    kValues,
    consistency: { minK: cleanNumber(minK), maxK: cleanNumber(maxK), relativeSpread },
    warnings,
    steps,
    summary: `${rendered.expression}; k = ${formatNumber(kMean, 6)} ${kUnits.ok ? kUnits.symbol : ''} (overall order ${formatExponent(overallOrder)}).`.trim(),
  };
}

// ---------------------------------------------------------------------------
// Integrated rate laws and half-life
// ---------------------------------------------------------------------------

function concentrationAtTime(order, c0, k, t) {
  const isFirst = Math.abs(order - 1) < 1e-12;
  if (isFirst) {
    return { c: c0 * Math.exp(-k * t), depleted: false, depletionTime: null };
  }
  const base = Math.pow(c0, 1 - order) + (order - 1) * k * t;
  if (base <= 0) {
    const depletionTime = order < 1 ? cleanNumber(Math.pow(c0, 1 - order) / ((1 - order) * k)) : null;
    return { c: 0, depleted: true, depletionTime };
  }
  return { c: Math.pow(base, 1 / (1 - order)), depleted: false, depletionTime: null };
}

function halfLifeValue(order, k, c0) {
  if (Math.abs(order - 1) < 1e-12) return Math.LN2 / k;
  return (Math.pow(2, order - 1) - 1) / ((order - 1) * k * Math.pow(c0, order - 1));
}

function formulaForOrder(order) {
  if (Math.abs(order) < 1e-12) return '[A] = [A]0 - k t';
  if (Math.abs(order - 1) < 1e-12) return '[A] = [A]0 exp(-k t)';
  return `[A]^(${formatExponent(1 - order)}) = [A]0^(${formatExponent(1 - order)}) + (${formatExponent(order - 1)}) k t`;
}

/** Half-life of a reaction of order n. */
export function halfLife(input) {
  if (!input || typeof input !== 'object') return failure('INVALID_INPUT', 'Expected an options object.');
  const order = input.order === undefined ? 1 : input.order;
  if (!isNum(order) || order < 0) return failure('INVALID_INPUT', 'Order must be a non-negative finite number.');
  const units = defaultUnits(input);
  if (!units.ok) return units;
  const k = input.k;
  if (!isNum(k) || k <= 0) return failure('INVALID_INPUT', 'Rate constant k must be a positive finite number.');
  let c0 = input.c0;
  if (Math.abs(order - 1) >= 1e-12) {
    if (!isNum(c0) || c0 <= 0) return failure('INVALID_INPUT', 'Initial concentration c0 must be positive for this order.');
  } else if (c0 !== undefined && c0 !== null && (!isNum(c0) || c0 <= 0)) {
    return failure('INVALID_INPUT', 'Initial concentration c0 must be positive when supplied.');
  }
  const value = cleanNumber(halfLifeValue(order, k, c0));
  let formula;
  let detail;
  if (Math.abs(order) < 1e-12) {
    formula = 't1/2 = [A]0 / (2k)';
    detail = `t1/2 = ${formatNumber(c0, 6)} / (2 × ${formatNumber(k, 6)}) = ${formatNumber(value, 6)} ${units.timeUnit}`;
  } else if (Math.abs(order - 1) < 1e-12) {
    formula = 't1/2 = ln 2 / k';
    detail = `t1/2 = ln 2 / ${formatNumber(k, 6)} = ${formatNumber(value, 6)} ${units.timeUnit}`;
  } else {
    formula = 't1/2 = (2^(n-1) - 1) / ((n-1) k [A]0^(n-1))';
    detail = `t1/2 = (2^(${formatExponent(order - 1)}) - 1) / ((${formatExponent(order - 1)}) × ${formatNumber(k, 6)} × ${formatNumber(c0, 6)}^(${formatExponent(order - 1)})) = ${formatNumber(value, 6)} ${units.timeUnit}`;
  }
  const kUnits = kUnitForOrder(order, units);
  return {
    ok: true,
    order: cleanOrder(order),
    halfLife: value,
    unit: units.timeUnit,
    k,
    c0: c0 === undefined ? null : c0,
    kUnit: kUnits.ok ? kUnits.symbol : null,
    formula,
    steps: [
      { title: 'Integrated rate law for this order', detail: formulaForOrder(order) },
      { title: 'Half-life relation', detail: formula },
      { title: 'Substitute', detail },
    ],
    summary: `t1/2 = ${formatNumber(value, 6)} ${units.timeUnit} for order ${formatExponent(order)}.`,
  };
}

/** Solves the integrated rate law for any one of k, c0, c or t. */
export function integratedRateLaw(input) {
  if (!input || typeof input !== 'object') return failure('INVALID_INPUT', 'Expected an options object.');
  const order = input.order === undefined ? 1 : input.order;
  if (!isNum(order) || order < 0) return failure('INVALID_INPUT', 'Order must be a non-negative finite number.');
  const units = defaultUnits(input);
  if (!units.ok) return units;
  const fields = ['k', 'c0', 'c', 't'];
  const values = {
    k: input.k === undefined || input.k === null ? undefined : input.k,
    c0: input.c0 === undefined || input.c0 === null ? undefined : input.c0,
    c: input.c === undefined || input.c === null ? undefined : input.c,
    t: input.t === undefined || input.t === null ? undefined : input.t,
  };
  for (const f of fields) {
    if (values[f] !== undefined && !isNum(values[f])) {
      return failure('INVALID_INPUT', `${f} must be a finite number.`);
    }
  }
  if (values.k !== undefined && values.k <= 0) return failure('INVALID_INPUT', 'Rate constant k must be positive.');
  if (values.c0 !== undefined && values.c0 <= 0) return failure('INVALID_INPUT', 'Initial concentration c0 must be positive.');
  if (values.c !== undefined && values.c < 0) return failure('INVALID_INPUT', 'Concentration c must be non-negative.');
  if (values.t !== undefined && values.t < 0) return failure('INVALID_INPUT', 'Time t must be non-negative.');
  const missing = fields.filter(f => values[f] === undefined);
  if (missing.length > 1) {
    return failure('INVALID_INPUT', `Provide all but one of k, c0, c and t (missing: ${missing.join(', ')}).`);
  }
  const isFirst = Math.abs(order - 1) < 1e-12;
  let { k, c0, c, t } = values;
  let unknown = missing.length ? missing[0] : null;
  let depleted = false;
  let depletionTime = null;
  if (unknown === null) {
    const predicted = concentrationAtTime(order, c0, k, t);
    const tol = 1e-6 * Math.max(1, c0);
    if (Math.abs(predicted.c - c) > tol) {
      return failure('INCONSISTENT_INPUT', `The supplied values are inconsistent: c0 = ${formatNumber(c0, 6)}, k = ${formatNumber(k, 6)}, t = ${formatNumber(t, 6)} predict c = ${formatNumber(predicted.c, 6)}.`, { predictedConcentration: cleanNumber(predicted.c) });
    }
  } else if (unknown === 'c') {
    const result = concentrationAtTime(order, c0, k, t);
    c = result.c;
    depleted = result.depleted;
    depletionTime = result.depletionTime;
  } else if (unknown === 'c0') {
    if (c === 0 && order >= 1) return failure('NO_SOLUTION', 'For order >= 1 a zero concentration is reached only as t -> infinity.');
    if (isFirst) {
      c0 = c * Math.exp(k * t);
    } else {
      const base = Math.pow(c, 1 - order) - (order - 1) * k * t;
      if (!(base > 0)) {
        return failure('NO_SOLUTION', 'The supplied values imply a non-positive initial concentration.');
      }
      c0 = Math.pow(base, 1 / (1 - order));
    }
  } else if (unknown === 'k') {
    if (!(t > 0)) return failure('INVALID_INPUT', 'Time t must be positive to solve for k.');
    if (isFirst) {
      if (!(c > 0)) return failure('NO_SOLUTION', 'Concentration c must be positive to solve for k (first order never reaches zero in finite time).');
      if (c > c0) return failure('NO_SOLUTION', 'Concentration increased; the implied rate constant would be negative.');
      k = Math.log(c0 / c) / t;
    } else {
      k = (Math.pow(c, 1 - order) - Math.pow(c0, 1 - order)) / ((order - 1) * t);
    }
    if (!(k > 0)) return failure('NO_SOLUTION', 'The supplied values imply a non-positive rate constant.');
  } else if (unknown === 't') {
    if (isFirst) {
      if (!(c > 0)) return failure('NO_SOLUTION', 'For first order the concentration approaches zero only as t -> infinity.');
      if (c > c0) return failure('NO_SOLUTION', 'Concentration increased; the implied time would be negative.');
      t = Math.log(c0 / c) / k;
    } else {
      if (order > 1 && c === 0) {
        return failure('NO_SOLUTION', 'For order > 1 the concentration approaches zero only as t -> infinity.');
      }
      t = (Math.pow(c, 1 - order) - Math.pow(c0, 1 - order)) / ((order - 1) * k);
      if (t < 0) return failure('NO_SOLUTION', 'Concentration increased; the implied time would be negative.');
    }
  }
  k = cleanNumber(k);
  c0 = cleanNumber(c0);
  c = cleanNumber(c);
  t = cleanNumber(t);
  if (Math.abs(order) < 1e-12 && unknown === 'c') {
    const result = concentrationAtTime(order, c0, k, t);
    depleted = result.depleted;
    depletionTime = result.depletionTime;
  } else if (order > 0 && order < 1 && unknown === 'c') {
    const result = concentrationAtTime(order, c0, k, t);
    depleted = result.depleted;
    depletionTime = result.depletionTime;
  }
  const fractionRemaining = c0 > 0 ? cleanNumber(c / c0) : null;
  const hl = cleanNumber(halfLifeValue(order, k, c0));
  const kUnits = kUnitForOrder(order, units);
  const rateUnits = rateUnitInfo(units);
  let value = null;
  let unit = null;
  if (unknown === 'k') {
    value = k;
    unit = kUnits.ok ? kUnits.symbol : null;
  } else if (unknown === 'c' || unknown === 'c0') {
    value = unknown === 'c' ? c : c0;
    unit = units.concentrationUnit;
  } else if (unknown === 't') {
    value = t;
    unit = units.timeUnit;
  }
  const steps = [
    { title: 'Integrated rate law', detail: formulaForOrder(order) },
    { title: 'Known values', detail: `order = ${formatExponent(order)}, k = ${formatNumber(k, 6)} ${kUnits.ok ? kUnits.symbol : ''}, [A]0 = ${formatNumber(c0, 6)} ${units.concentrationUnit}, [A] = ${formatNumber(c, 6)} ${units.concentrationUnit}, t = ${formatNumber(t, 6)} ${units.timeUnit}`.replace(/ {2,}/g, ' ') },
    { title: 'Solve', detail: unknown ? `${unknown} = ${formatNumber(value, 6)} ${unit || ''}`.trim() : `The supplied values are consistent (c = ${formatNumber(c, 6)} ${units.concentrationUnit}).` },
    { title: 'Half-life', detail: `t1/2 = ${formatNumber(hl, 6)} ${units.timeUnit} (order ${formatExponent(order)}).` },
  ];
  if (depleted) {
    steps.push({ title: 'Complete conversion', detail: `The limiting reactant is consumed at t = ${formatNumber(depletionTime, 6)} ${units.timeUnit}; the concentration is zero thereafter.` });
  }
  return {
    ok: true,
    order: cleanOrder(order),
    unknown,
    value,
    unit,
    k,
    c0,
    c,
    t,
    fractionRemaining,
    percentRemaining: fractionRemaining === null ? null : cleanNumber(fractionRemaining * 100),
    halfLife: hl,
    depleted,
    depletionTime,
    kUnit: kUnits.ok ? kUnits.symbol : null,
    rateUnit: rateUnits.ok ? rateUnits.symbol : null,
    formula: formulaForOrder(order),
    steps,
    summary: unknown
      ? `${unknown} = ${formatNumber(value, 6)} ${unit || ''}`.trim() + ` (order ${formatExponent(order)}; t1/2 = ${formatNumber(hl, 6)} ${units.timeUnit}).`
      : `[A] = ${formatNumber(c, 6)} ${units.concentrationUnit} after ${formatNumber(t, 6)} ${units.timeUnit}; t1/2 = ${formatNumber(hl, 6)} ${units.timeUnit}.`,
  };
}

/** Time required for the concentration to fall to a given fraction of its initial value. */
export function timeToFraction(input) {
  if (!input || typeof input !== 'object') return failure('INVALID_INPUT', 'Expected an options object.');
  const { order, k, c0, fraction } = input;
  if (!isNum(fraction) || fraction <= 0 || fraction > 1) {
    return failure('INVALID_INPUT', 'fraction must be in the range (0, 1].');
  }
  if (!isNum(c0) || c0 <= 0) return failure('INVALID_INPUT', 'Initial concentration c0 must be a positive finite number.');
  if (!isNum(k) || k <= 0) return failure('INVALID_INPUT', 'Rate constant k must be a positive finite number.');
  const target = c0 * fraction;
  const res = integratedRateLaw({ order, k, c0, c: target, t: undefined, timeUnit: input.timeUnit, concentrationUnit: input.concentrationUnit });
  if (!res.ok) return res;
  const hl = res.halfLife;
  return {
    ...res,
    fraction,
    halfLives: hl > 0 ? cleanNumber(res.t / hl) : null,
    steps: [
      ...res.steps,
      { title: 'Fraction remaining', detail: `[A] = ${formatNumber(fraction, 6)} × [A]0 = ${formatNumber(target, 6)} ${res.rateUnit ? res.rateUnit.split('/')[0] : 'M'}; this is ${formatNumber(hl > 0 ? res.t / hl : 0, 4)} half-lives.` },
    ],
    summary: `Time to reach ${formatNumber(fraction * 100, 4)}% of [A]0: t = ${formatNumber(res.t, 6)} ${input.timeUnit || 's'}.`,
  };
}

// ---------------------------------------------------------------------------
// Order determination from concentration-time or rate-concentration data
// ---------------------------------------------------------------------------

function normalizePairs(data, firstKeys = null, secondKeys = null) {
  if (!Array.isArray(data) || data.length < 2) {
    return failure('INVALID_INPUT', 'At least two data points are required.');
  }
  const pick = (obj, keys) => {
    if (keys) {
      for (const key of keys) {
        if (key in obj) return obj[key];
      }
      return undefined;
    }
    const ks = Object.keys(obj);
    return ks.length ? obj[ks[0]] : undefined;
  };
  const pairs = [];
  for (const item of data) {
    if (Array.isArray(item)) {
      if (item.length < 2) return failure('INVALID_INPUT', 'Each data point must have two values.');
      pairs.push([item[0], item[1]]);
    } else if (item && typeof item === 'object') {
      let x;
      let y;
      if (firstKeys || secondKeys) {
        x = pick(item, firstKeys);
        y = pick(item, secondKeys);
      } else {
        const keys = Object.keys(item);
        if (keys.length < 2) return failure('INVALID_INPUT', 'Each data point must have two values.');
        x = item[keys[0]];
        y = item[keys[1]];
      }
      pairs.push([x, y]);
    } else {
      return failure('INVALID_INPUT', 'Data points must be [x, y] pairs or objects.');
    }
  }
  for (const [x, y] of pairs) {
    if (!isNum(x) || !isNum(y)) return failure('INVALID_INPUT', 'Data points must be finite numbers.');
  }
  return { ok: true, pairs };
}

function normalizeTimeConcentrationData(data) {
  if (!Array.isArray(data) || data.length < 3) {
    return failure('INVALID_INPUT', 'At least three (time, concentration) data points are required.');
  }
  const points = [];
  for (const item of data) {
    let t;
    let c;
    if (Array.isArray(item)) {
      [t, c] = item;
    } else if (item && typeof item === 'object') {
      t = item.t !== undefined ? item.t : item.time !== undefined ? item.time : item[Object.keys(item)[0]];
      c = item.c !== undefined ? item.c : item.concentration !== undefined ? item.concentration : item[Object.keys(item)[1]];
    }
    if (!isNum(t) || !isNum(c)) return failure('INVALID_INPUT', 'Each data point needs finite time and concentration values.');
    if (!(c > 0)) return failure('INVALID_INPUT', 'Concentrations must be positive for order analysis.');
    points.push({ t, c });
  }
  const distinctT = new Set(points.map(p => p.t));
  if (distinctT.size < 2) return failure('INVALID_INPUT', 'At least two distinct times are required.');
  return { ok: true, points };
}

function fitIntegratedData(points, order) {
  const isFirst = Math.abs(order - 1) < 1e-12;
  const isZero = Math.abs(order) < 1e-12;
  const xs = points.map(p => p.t);
  const ys = points.map(p => (isFirst ? Math.log(p.c) : isZero ? p.c : Math.pow(p.c, 1 - order)));
  const reg = linearRegression(xs, ys);
  if (!reg.ok) return reg;
  let k;
  let c0;
  if (isFirst) {
    k = -reg.slope;
    c0 = Math.exp(reg.intercept);
  } else {
    k = reg.slope / (order - 1);
    c0 = reg.intercept > 0 ? Math.pow(reg.intercept, 1 / (1 - order)) : null;
  }
  return {
    ok: true,
    order: cleanOrder(order),
    k: cleanNumber(k),
    c0: c0 === null ? null : cleanNumber(c0),
    r2: cleanNumber(reg.r2),
    slope: cleanNumber(reg.slope),
    intercept: cleanNumber(reg.intercept),
    points: points.length,
    linearised: points.map((p, idx) => [p.t, cleanNumber(ys[idx])]),
  };
}

/** Fits a single integrated rate law (order 0, 1, 2 or general) to time-concentration data. */
export function fitIntegratedRateLaw(input) {
  if (!input || typeof input !== 'object') return failure('INVALID_INPUT', 'Expected an options object.');
  const order = input.order === undefined ? 1 : input.order;
  if (!isNum(order) || order < 0) return failure('INVALID_INPUT', 'Order must be a non-negative finite number.');
  const units = defaultUnits(input);
  if (!units.ok) return units;
  const data = normalizeTimeConcentrationData(input.data);
  if (!data.ok) return data;
  const fit = fitIntegratedData(data.points, order);
  if (!fit.ok) return fit;
  const kUnits = kUnitForOrder(order, units);
  const hl = fit.k > 0 && fit.c0 !== null && fit.c0 > 0 ? cleanNumber(halfLifeValue(order, fit.k, fit.c0)) : null;
  const plot = Math.abs(order) < 1e-12 ? '[A] versus t (slope -k)' : Math.abs(order - 1) < 1e-12 ? 'ln[A] versus t (slope -k)' : Math.abs(order - 2) < 1e-12 ? '1/[A] versus t (slope k)' : `[A]^(${formatExponent(1 - order)}) versus t (slope (n-1)k)`;
  return {
    ok: true,
    order: fit.order,
    k: fit.k,
    c0: fit.c0,
    r2: fit.r2,
    slope: fit.slope,
    intercept: fit.intercept,
    points: fit.points,
    halfLife: hl,
    plot,
    linearisedData: fit.linearised,
    kUnit: kUnits.ok ? kUnits.symbol : null,
    steps: [
      { title: 'Linearise the integrated rate law', detail: `Plot ${plot}.` },
      { title: 'Least-squares fit', detail: `slope = ${formatNumber(fit.slope, 6)}, intercept = ${formatNumber(fit.intercept, 6)}, R^2 = ${formatNumber(fit.r2, 6)}.` },
      { title: 'Extract constants', detail: `k = ${formatNumber(fit.k, 6)} ${kUnits.ok ? kUnits.symbol : ''}, [A]0 = ${fit.c0 === null ? 'n/a' : formatNumber(fit.c0, 6)} ${units.concentrationUnit}.`.replace(/ {2,}/g, ' ') },
    ],
    summary: `Order ${formatExponent(fit.order)} fit: k = ${formatNumber(fit.k, 6)} ${kUnits.ok ? kUnits.symbol : ''}, R^2 = ${formatNumber(fit.r2, 6)}.`.replace(/ {2,}/g, ' '),
  };
}

/** Chooses the reaction order whose linearised plot fits time-concentration data best. */
export function determineOrder(input) {
  if (!input || typeof input !== 'object') return failure('INVALID_INPUT', 'Expected an options object.');
  const units = defaultUnits(input);
  if (!units.ok) return units;
  const data = normalizeTimeConcentrationData(input.data);
  if (!data.ok) return data;
  let ordersToTest = input.ordersToTest;
  if (ordersToTest === undefined || ordersToTest === null) ordersToTest = [0, 1, 2];
  if (!Array.isArray(ordersToTest) || !ordersToTest.length) {
    return failure('INVALID_INPUT', 'ordersToTest must be a non-empty array of orders.');
  }
  for (const o of ordersToTest) {
    if (!isNum(o) || o < 0) return failure('INVALID_INPUT', 'Every candidate order must be a non-negative finite number.');
  }
  const fits = [];
  for (const o of ordersToTest) {
    const fit = fitIntegratedData(data.points, o);
    if (!fit.ok) return fit;
    fits.push(fit);
  }
  let best = fits[0];
  for (const fit of fits) {
    if (fit.r2 > best.r2 + 1e-12) best = fit;
  }
  const kUnits = kUnitForOrder(best.order, units);
  const hl = best.k > 0 && best.c0 !== null && best.c0 > 0 ? cleanNumber(halfLifeValue(best.order, best.k, best.c0)) : null;
  const plotFor = (o) => (Math.abs(o) < 1e-12 ? '[A] versus t' : Math.abs(o - 1) < 1e-12 ? 'ln[A] versus t' : Math.abs(o - 2) < 1e-12 ? '1/[A] versus t' : `[A]^(${formatExponent(1 - o)}) versus t`);
  const steps = [
    { title: 'Test each order', detail: fits.map(f => `order ${formatExponent(f.order)}: ${plotFor(f.order)} gives R^2 = ${formatNumber(f.r2, 6)}, k = ${formatNumber(f.k, 6)}`).join('; ') + '.' },
    { title: 'Choose the best linear fit', detail: `Order ${formatExponent(best.order)} has the highest R^2 (${formatNumber(best.r2, 6)}) and gives k = ${formatNumber(best.k, 6)} ${kUnits.ok ? kUnits.symbol : ''}.`.replace(/ {2,}/g, ' ') },
  ];
  return {
    ok: true,
    order: best.order,
    k: best.k,
    c0: best.c0,
    r2: best.r2,
    fits: fits.map(f => ({ order: f.order, k: f.k, c0: f.c0, r2: f.r2, slope: f.slope, intercept: f.intercept, points: f.points, plot: plotFor(f.order), linearisedData: f.linearised })),
    halfLife: hl,
    kUnit: kUnits.ok ? kUnits.symbol : null,
    units: { timeUnit: units.timeUnit, concentrationUnit: units.concentrationUnit },
    steps,
    summary: `Best fit: order ${formatExponent(best.order)}, k = ${formatNumber(best.k, 6)} ${kUnits.ok ? kUnits.symbol : ''}, R^2 = ${formatNumber(best.r2, 6)}.`.replace(/ {2,}/g, ' '),
  };
}

/** Single-reactant order from rate versus concentration data (log-log method). */
export function orderFromRateData(input) {
  if (!input || typeof input !== 'object') return failure('INVALID_INPUT', 'Expected an options object.');
  const units = defaultUnits(input);
  if (!units.ok) return units;
  const normalized = normalizePairs(input.data, ['c', 'concentration', '[A]', 'x'], ['rate', 'initialRate', 'v', 'y']);
  if (!normalized.ok) return normalized;
  if (normalized.pairs.length < 2) return failure('INVALID_INPUT', 'At least two (concentration, rate) points are required.');
  for (const [c, rate] of normalized.pairs) {
    if (!(c > 0) || !(rate > 0)) return failure('INVALID_INPUT', 'Concentrations and rates must be positive for a log-log fit.');
  }
  const xs = normalized.pairs.map(([c]) => Math.log(c));
  const ys = normalized.pairs.map(([, rate]) => Math.log(rate));
  const reg = linearRegression(xs, ys);
  if (!reg.ok) return reg;
  const order = cleanOrder(reg.slope);
  const k = Math.exp(reg.intercept);
  const species = typeof input.species === 'string' && input.species.trim() ? input.species.trim() : 'A';
  const terms = [{ species, order }];
  const rendered = rateLawExpression(terms, input.constantSymbol || 'k');
  const kUnits = kUnitForOrder(order, units);
  return {
    ok: true,
    species,
    order,
    overallOrder: order,
    k: cleanNumber(k),
    r2: cleanNumber(reg.r2),
    slope: cleanNumber(reg.slope),
    intercept: cleanNumber(reg.intercept),
    expression: rendered.expression,
    latex: rendered.latex,
    kUnit: kUnits.ok ? kUnits.symbol : null,
    steps: [
      { title: 'Log-log form', detail: 'For rate = k[A]^n, ln(rate) = ln(k) + n ln[A]; the slope is the order and the intercept is ln k.' },
      { title: 'Least-squares fit', detail: `slope = ${formatNumber(reg.slope, 6)} = order; intercept = ${formatNumber(reg.intercept, 6)}; k = exp(intercept) = ${formatNumber(k, 6)} ${kUnits.ok ? kUnits.symbol : ''}.`.replace(/ {2,}/g, ' ') },
      { title: 'Rate law', detail: rendered.expression },
    ],
    summary: `${rendered.expression}; k = ${formatNumber(k, 6)} ${kUnits.ok ? kUnits.symbol : ''} (R^2 = ${formatNumber(reg.r2, 6)}).`.replace(/ {2,}/g, ' '),
  };
}

/** Reaction order from how half-life varies with initial concentration. */
export function orderFromHalfLives(input) {
  if (!input || typeof input !== 'object') return failure('INVALID_INPUT', 'Expected an options object.');
  const units = defaultUnits(input);
  if (!units.ok) return units;
  const normalized = normalizePairs(input.data, ['c0', 'initialConcentration', 'concentration', 'c'], ['tHalf', 'halfLife', 'half-life', 't1/2']);
  if (!normalized.ok) return normalized;
  if (normalized.pairs.length < 2) return failure('INVALID_INPUT', 'At least two (initial concentration, half-life) points are required.');
  for (const [c0, th] of normalized.pairs) {
    if (!(c0 > 0) || !(th > 0)) return failure('INVALID_INPUT', 'Concentrations and half-lives must be positive.');
  }
  const xs = normalized.pairs.map(([c0]) => Math.log(c0));
  const ys = normalized.pairs.map(([, th]) => Math.log(th));
  const reg = linearRegression(xs, ys);
  if (!reg.ok) return reg;
  const order = cleanOrder(1 - reg.slope);
  const kValues = normalized.pairs.map(([c0, th]) => {
    const k = Math.abs(order - 1) < 1e-12
      ? Math.LN2 / th
      : (Math.pow(2, order - 1) - 1) / ((order - 1) * th * Math.pow(c0, order - 1));
    return cleanNumber(k);
  });
  const k = cleanNumber(kValues.reduce((a, b) => a + b, 0) / kValues.length);
  const kUnits = kUnitForOrder(order, units);
  return {
    ok: true,
    order,
    k,
    kValues,
    r2: cleanNumber(reg.r2),
    slope: cleanNumber(reg.slope),
    kUnit: kUnits.ok ? kUnits.symbol : null,
    steps: [
      { title: 'Half-life scaling', detail: 'For order n, t1/2 is proportional to [A]0^(1 - n); a log-log plot of t1/2 versus [A]0 has slope 1 - n.' },
      { title: 'Fit', detail: `slope = ${formatNumber(reg.slope, 6)}, so n = 1 - slope = ${formatExponent(order)} (R^2 = ${formatNumber(reg.r2, 6)}).` },
      { title: 'Rate constant', detail: `k = ${formatNumber(k, 6)} ${kUnits.ok ? kUnits.symbol : ''} from the mean of ${kValues.length} points.`.replace(/ {2,}/g, ' ') },
    ],
    summary: `Order ${formatExponent(order)} from half-life data; k = ${formatNumber(k, 6)} ${kUnits.ok ? kUnits.symbol : ''}.`.replace(/ {2,}/g, ' '),
  };
}

// ---------------------------------------------------------------------------
// Arrhenius equation
// ---------------------------------------------------------------------------

function arrheniusSteps(unknown, formula, detail, resultText) {
  return [
    { title: 'Arrhenius equation', detail: 'k = A exp(-Ea / (R T)), equivalently ln k = ln A - Ea / (R T), with R = 8.31446261815324 J/(mol·K).' },
    { title: 'Rearrange for the unknown', detail: formula },
    { title: 'Substitute', detail },
    { title: 'Result', detail: resultText },
  ];
}

/** Solves the Arrhenius equation for any one of k, A, Ea or T. */
export function arrheniusSolve(input) {
  if (!input || typeof input !== 'object') return failure('INVALID_INPUT', 'Expected an options object.');
  const eUnit = resolveEnergyUnit(input.energyUnit);
  if (!eUnit.ok) return eUnit;
  const tUnit = resolveTemperatureUnit(input.temperatureUnit);
  if (!tUnit.ok) return tUnit;
  const fields = ['k', 'A', 'Ea', 'T'];
  const supplied = {};
  for (const f of fields) supplied[f] = input[f] === undefined || input[f] === null ? undefined : input[f];
  for (const f of ['k', 'A']) {
    if (supplied[f] !== undefined && (!isNum(supplied[f]) || supplied[f] <= 0)) {
      return failure('INVALID_INPUT', `${f} must be a positive finite number.`);
    }
  }
  if (supplied.Ea !== undefined && !isNum(supplied.Ea)) {
    return failure('INVALID_INPUT', 'Ea must be a finite number.');
  }
  let TK = null;
  if (supplied.T !== undefined) {
    const tk = toKelvin(supplied.T, tUnit.unit);
    if (!tk.ok) return tk;
    TK = tk.kelvin;
  }
  const missing = fields.filter(f => supplied[f] === undefined);
  if (missing.length > 1) {
    return failure('INVALID_INPUT', `Provide all but one of k, A, Ea and T (missing: ${missing.join(', ')}).`);
  }
  const R = R_J_PER_MOL_K;
  let k = supplied.k;
  let A = supplied.A;
  let EaJ = supplied.Ea !== undefined ? supplied.Ea * eUnit.joulesPerMol : undefined;
  let unknown = missing.length ? missing[0] : null;
  let formula;
  let value = null;
  if (unknown === 'k') {
    formula = 'k = A exp(-Ea / (R T))';
    k = A * Math.exp(-EaJ / (R * TK));
    value = cleanNumber(k);
  } else if (unknown === 'A') {
    formula = 'A = k exp(Ea / (R T))';
    A = k * Math.exp(EaJ / (R * TK));
    value = cleanNumber(A);
  } else if (unknown === 'Ea') {
    formula = 'Ea = R T ln(A / k)';
    EaJ = R * TK * Math.log(A / k);
    value = cleanNumber(EaJ / eUnit.joulesPerMol);
  } else if (unknown === 'T') {
    formula = 'T = Ea / (R ln(A / k))';
    if (!(EaJ > 0)) return failure('NO_SOLUTION', 'Ea must be positive to solve for T.');
    const denom = R * Math.log(A / k);
    if (!(denom > 0)) return failure('NO_SOLUTION', 'A must be greater than k for a positive activation energy and a finite temperature.');
    TK = EaJ / denom;
    if (!(TK > 0)) return failure('NO_SOLUTION', 'The supplied values give a non-positive temperature.');
    value = cleanNumber(fromKelvin(TK, tUnit.unit));
  } else {
    formula = 'k = A exp(-Ea / (R T))';
    const kPred = A * Math.exp(-EaJ / (R * TK));
    const tol = 1e-6 * Math.max(1, Math.abs(kPred));
    if (Math.abs(kPred - k) > tol) {
      return failure('INCONSISTENT_INPUT', `The supplied values are inconsistent: they predict k = ${formatNumber(kPred, 6)}.`, { predictedK: cleanNumber(kPred) });
    }
  }
  if (unknown === 'k') k = value;
  if (unknown === 'A') A = value;
  if (unknown === 'Ea') {
    // EaJ already holds the solved value in J/mol.
  }
  const kOut = cleanNumber(k);
  const AOut = cleanNumber(A);
  const EaJOut = cleanNumber(EaJ);
  const EaOut = cleanNumber(EaJ / eUnit.joulesPerMol);
  const TKOut = cleanNumber(TK);
  const TOut = cleanNumber(fromKelvin(TK, tUnit.unit));
  const warnings = [];
  if (EaJ < 0) warnings.push('The activation energy is negative; check the data (for Ea > 0 the rate constant increases with temperature).');
  const unit = unknown === 'Ea' ? eUnit.unit : unknown === 'T' ? tUnit.unit : unknown ? 'k units' : null;
  const detail = `Ea = ${formatNumber(EaJ, 6)} J/mol, T = ${formatNumber(TK, 6)} K, R = 8.31446261815324 J/(mol·K).`;
  const resultText = unknown === 'k'
    ? `k = ${formatNumber(kOut, 6)}`
    : unknown === 'A'
      ? `A = ${formatNumber(AOut, 6)}`
      : unknown === 'Ea'
        ? `Ea = ${formatNumber(EaOut, 6)} ${eUnit.unit} (${formatNumber(EaJ, 6)} J/mol)`
        : unknown === 'T'
          ? `T = ${formatNumber(TOut, 6)} ${tUnit.unit} (${formatNumber(TK, 6)} K)`
          : `The supplied values satisfy the Arrhenius equation (k = ${formatNumber(kOut, 6)}).`;
  return {
    ok: true,
    unknown,
    value: unknown ? value : null,
    unit,
    k: kOut,
    A: AOut,
    Ea: EaOut,
    EaJPerMol: EaJOut,
    EaKJPerMol: cleanNumber(EaJ / 1000),
    T: TOut,
    T_K: TKOut,
    energyUnit: eUnit.unit,
    temperatureUnit: tUnit.unit,
    formula,
    warnings,
    steps: arrheniusSteps(unknown, formula, detail, resultText),
    summary: resultText,
  };
}

/** Two-point Arrhenius relation; solves for any one of k1, k2, Ea, T1 or T2. */
export function arrheniusTwoPoint(input) {
  if (!input || typeof input !== 'object') return failure('INVALID_INPUT', 'Expected an options object.');
  const eUnit = resolveEnergyUnit(input.energyUnit);
  if (!eUnit.ok) return eUnit;
  const tUnit = resolveTemperatureUnit(input.temperatureUnit);
  if (!tUnit.ok) return tUnit;
  const fields = ['k1', 'k2', 'Ea', 'T1', 'T2'];
  const supplied = {};
  for (const f of fields) supplied[f] = input[f] === undefined || input[f] === null ? undefined : input[f];
  for (const f of ['k1', 'k2']) {
    if (supplied[f] !== undefined && (!isNum(supplied[f]) || supplied[f] <= 0)) {
      return failure('INVALID_INPUT', `${f} must be a positive finite number.`);
    }
  }
  if (supplied.Ea !== undefined && !isNum(supplied.Ea)) return failure('INVALID_INPUT', 'Ea must be a finite number.');
  const T1K = supplied.T1 !== undefined ? toKelvin(supplied.T1, tUnit.unit) : null;
  if (T1K && !T1K.ok) return T1K;
  const T2K = supplied.T2 !== undefined ? toKelvin(supplied.T2, tUnit.unit) : null;
  if (T2K && !T2K.ok) return T2K;
  const missing = fields.filter(f => supplied[f] === undefined);
  if (missing.length > 1) {
    return failure('INVALID_INPUT', `Provide all but one of k1, k2, Ea, T1 and T2 (missing: ${missing.join(', ')}).`);
  }
  const unknown = missing.length ? missing[0] : null;
  const R = R_J_PER_MOL_K;
  let k1 = supplied.k1;
  let k2 = supplied.k2;
  let EaJ = supplied.Ea !== undefined ? supplied.Ea * eUnit.joulesPerMol : undefined;
  let t1 = T1K ? T1K.kelvin : null;
  let t2 = T2K ? T2K.kelvin : null;
  let formula;
  let value = null;
  if (unknown === 'Ea') {
    formula = 'Ea = R ln(k2 / k1) / (1/T1 - 1/T2)';
    const denom = 1 / t1 - 1 / t2;
    if (Math.abs(denom) < 1e-15) return failure('NO_SOLUTION', 'T1 and T2 must be different to determine Ea.');
    EaJ = R * Math.log(k2 / k1) / denom;
    value = cleanNumber(EaJ / eUnit.joulesPerMol);
  } else if (unknown === 'k2') {
    formula = 'k2 = k1 exp(-(Ea / R)(1/T2 - 1/T1))';
    k2 = k1 * Math.exp(-(EaJ / R) * (1 / t2 - 1 / t1));
    value = cleanNumber(k2);
  } else if (unknown === 'k1') {
    formula = 'k1 = k2 exp((Ea / R)(1/T2 - 1/T1))';
    k1 = k2 * Math.exp((EaJ / R) * (1 / t2 - 1 / t1));
    value = cleanNumber(k1);
  } else if (unknown === 'T2') {
    formula = '1/T2 = 1/T1 - (R / Ea) ln(k2 / k1)';
    if (EaJ === 0) return failure('NO_SOLUTION', 'Ea must be non-zero to solve for a temperature.');
    const denom = 1 / t1 - (R / EaJ) * Math.log(k2 / k1);
    if (!(denom > 0)) return failure('NO_SOLUTION', 'The supplied values give a non-positive reciprocal temperature.');
    t2 = 1 / denom;
    value = cleanNumber(fromKelvin(t2, tUnit.unit));
  } else if (unknown === 'T1') {
    formula = '1/T1 = 1/T2 + (R / Ea) ln(k2 / k1)';
    if (EaJ === 0) return failure('NO_SOLUTION', 'Ea must be non-zero to solve for a temperature.');
    const denom = 1 / t2 + (R / EaJ) * Math.log(k2 / k1);
    if (!(denom > 0)) return failure('NO_SOLUTION', 'The supplied values give a non-positive reciprocal temperature.');
    t1 = 1 / denom;
    value = cleanNumber(fromKelvin(t1, tUnit.unit));
  } else {
    formula = 'ln(k2 / k1) = -(Ea / R)(1/T2 - 1/T1)';
    const pred = k1 * Math.exp(-(EaJ / R) * (1 / t2 - 1 / t1));
    const tol = 1e-6 * Math.max(1, Math.abs(pred));
    if (Math.abs(pred - k2) > tol) {
      return failure('INCONSISTENT_INPUT', `The supplied values are inconsistent: they predict k2 = ${formatNumber(pred, 6)}.`, { predictedK2: cleanNumber(pred) });
    }
  }
  const k1Out = cleanNumber(k1);
  const k2Out = cleanNumber(k2);
  const EaJOut = cleanNumber(EaJ);
  const EaOut = cleanNumber(EaJ / eUnit.joulesPerMol);
  const t1KOut = cleanNumber(t1);
  const t2KOut = cleanNumber(t2);
  const T1Out = cleanNumber(fromKelvin(t1, tUnit.unit));
  const T2Out = cleanNumber(fromKelvin(t2, tUnit.unit));
  const warnings = [];
  if (EaJ < 0) warnings.push('The activation energy is negative; check the data (for Ea > 0 the rate constant increases with temperature).');
  const unit = unknown === 'Ea' ? eUnit.unit : unknown === 'T1' || unknown === 'T2' ? tUnit.unit : unknown ? 'k units' : null;
  const detail = `k1 = ${formatNumber(k1Out, 6)}, T1 = ${formatNumber(t1, 6)} K; k2 = ${formatNumber(k2Out, 6)}, T2 = ${formatNumber(t2, 6)} K; Ea = ${formatNumber(EaJ, 6)} J/mol.`;
  const resultText = unknown === 'Ea'
    ? `Ea = ${formatNumber(EaOut, 6)} ${eUnit.unit} (${formatNumber(EaJ, 6)} J/mol)`
    : unknown === 'k2'
      ? `k2 = ${formatNumber(k2Out, 6)}`
      : unknown === 'k1'
        ? `k1 = ${formatNumber(k1Out, 6)}`
        : unknown === 'T2'
          ? `T2 = ${formatNumber(T2Out, 6)} ${tUnit.unit} (${formatNumber(t2, 6)} K)`
          : unknown === 'T1'
            ? `T1 = ${formatNumber(T1Out, 6)} ${tUnit.unit} (${formatNumber(t1, 6)} K)`
            : `The supplied values satisfy the two-point Arrhenius relation (k2 = ${formatNumber(k2Out, 6)}).`;
  return {
    ok: true,
    unknown,
    value,
    unit,
    k1: k1Out,
    k2: k2Out,
    Ea: EaOut,
    EaJPerMol: EaJOut,
    EaKJPerMol: cleanNumber(EaJ / 1000),
    T1: T1Out,
    T2: T2Out,
    T1_K: t1KOut,
    T2_K: t2KOut,
    energyUnit: eUnit.unit,
    temperatureUnit: tUnit.unit,
    formula,
    warnings,
    steps: [
      { title: 'Two-point Arrhenius equation', detail: 'ln(k2 / k1) = -(Ea / R)(1/T2 - 1/T1), with R = 8.31446261815324 J/(mol·K).' },
      { title: 'Rearrange for the unknown', detail: formula },
      { title: 'Substitute', detail },
      { title: 'Result', detail: resultText },
    ],
    summary: resultText,
  };
}

function normalizeArrheniusData(data) {
  if (!Array.isArray(data) || data.length < 2) {
    return failure('INVALID_INPUT', 'At least two (temperature, rate constant) data points are required.');
  }
  const points = [];
  for (const item of data) {
    let T;
    let k;
    if (Array.isArray(item)) {
      [T, k] = item;
    } else if (item && typeof item === 'object') {
      T = item.T !== undefined ? item.T : item.temperature !== undefined ? item.temperature : item.t;
      k = item.k !== undefined ? item.k : item.rateConstant !== undefined ? item.rateConstant : item.rate;
    }
    if (!isNum(T) || !isNum(k)) return failure('INVALID_INPUT', 'Each data point needs a finite temperature and rate constant.');
    if (!(k > 0)) return failure('INVALID_INPUT', 'Rate constants must be positive for an Arrhenius fit.');
    points.push({ T, k });
  }
  return { ok: true, points };
}

/** Linear fit of ln k versus 1/T giving Ea and A. */
export function arrheniusFit(input) {
  if (!input || typeof input !== 'object') return failure('INVALID_INPUT', 'Expected an options object.');
  const eUnit = resolveEnergyUnit(input.energyUnit);
  if (!eUnit.ok) return eUnit;
  const tUnit = resolveTemperatureUnit(input.temperatureUnit);
  if (!tUnit.ok) return tUnit;
  const normalized = normalizeArrheniusData(input.data);
  if (!normalized.ok) return normalized;
  const R = R_J_PER_MOL_K;
  const points = [];
  for (const p of normalized.points) {
    const tk = toKelvin(p.T, tUnit.unit);
    if (!tk.ok) return tk;
    points.push({ T: cleanNumber(p.T), T_K: cleanNumber(tk.kelvin), invT: 1 / tk.kelvin, k: cleanNumber(p.k), lnK: Math.log(p.k) });
  }
  const xs = points.map(p => p.invT);
  const ys = points.map(p => p.lnK);
  const reg = linearRegression(xs, ys);
  if (!reg.ok) return reg;
  const EaJ = -reg.slope * R;
  const A = Math.exp(reg.intercept);
  const warnings = [];
  if (EaJ < 0) warnings.push('The fit gives a non-positive activation energy; check the data.');
  const EaOut = cleanNumber(EaJ / eUnit.joulesPerMol);
  const AOut = cleanNumber(A);
  const pointsOut = points.map(p => ({
    T: p.T,
    T_K: p.T_K,
    invT: cleanNumber(p.invT),
    k: p.k,
    lnK: cleanNumber(p.lnK),
  }));
  const detail = `slope = ${formatNumber(-reg.slope, 6)} K, intercept = ${formatNumber(reg.intercept, 6)}, R^2 = ${formatNumber(reg.r2, 6)}.`;
  const resultText = `Ea = ${formatNumber(EaOut, 6)} ${eUnit.unit} (${formatNumber(EaJ, 6)} J/mol), A = ${formatNumber(AOut, 6)}.`;
  return {
    ok: true,
    Ea: EaOut,
    EaJPerMol: cleanNumber(EaJ),
    EaKJPerMol: cleanNumber(EaJ / 1000),
    A: AOut,
    slope: cleanNumber(reg.slope),
    intercept: cleanNumber(reg.intercept),
    r2: cleanNumber(reg.r2),
    energyUnit: eUnit.unit,
    temperatureUnit: tUnit.unit,
    points: pointsOut,
    warnings,
    steps: [
      { title: 'Linearise the Arrhenius equation', detail: 'ln k = ln A - (Ea / R)(1/T); plot ln k against 1/T.' },
      { title: 'Least-squares fit', detail },
      { title: 'Extract Ea and A', detail: `Ea = -slope × R = ${formatNumber(EaJ, 6)} J/mol; A = exp(intercept) = ${formatNumber(AOut, 6)}.` },
      { title: 'Result', detail: resultText },
    ],
    summary: resultText,
  };
}

/** Rate enhancement expected when a catalyst lowers the activation energy. */
export function catalystFactor(input) {
  if (!input || typeof input !== 'object') return failure('INVALID_INPUT', 'Expected an options object.');
  const eUnit = resolveEnergyUnit(input.energyUnit);
  if (!eUnit.ok) return eUnit;
  const tUnit = resolveTemperatureUnit(input.temperatureUnit);
  if (!tUnit.ok) return tUnit;
  const { EaUncatalyzed, EaCatalyzed } = input;
  if (!isNum(EaUncatalyzed) || !isNum(EaCatalyzed)) {
    return failure('INVALID_INPUT', 'EaUncatalyzed and EaCatalyzed must be finite numbers.');
  }
  const TInput = input.T === undefined || input.T === null ? fromKelvin(298.15, tUnit.unit) : input.T;
  const tk = toKelvin(TInput, tUnit.unit);
  if (!tk.ok) return tk;
  const deltaJ = (EaUncatalyzed - EaCatalyzed) * eUnit.joulesPerMol;
  if (deltaJ < 0) {
    return failure('INVALID_INPUT', 'The catalyzed activation energy must not exceed the uncatalyzed activation energy.');
  }
  const factor = Math.exp(deltaJ / (R_J_PER_MOL_K * tk.kelvin));
  const factorOut = cleanNumber(factor);
  const deltaOut = cleanNumber(EaUncatalyzed - EaCatalyzed);
  return {
    ok: true,
    factor: factorOut,
    deltaEa: deltaOut,
    energyUnit: eUnit.unit,
    T: cleanNumber(TInput),
    T_K: cleanNumber(tk.kelvin),
    temperatureUnit: tUnit.unit,
    steps: [
      { title: 'Catalyst effect', detail: 'A catalyst provides a lower-energy pathway; assuming the same pre-exponential factor A, the rate is multiplied by exp((Ea(uncatalyzed) - Ea(catalyzed)) / (R T)).' },
      { title: 'Activation energy difference', detail: `ΔEa = ${formatNumber(EaUncatalyzed, 6)} - ${formatNumber(EaCatalyzed, 6)} = ${formatNumber(deltaOut, 6)} ${eUnit.unit} = ${formatNumber(deltaJ, 6)} J/mol.` },
      { title: 'Result', detail: `Rate factor = exp(${formatNumber(deltaJ, 6)} / (8.31446261815324 × ${formatNumber(tk.kelvin, 6)})) = ${formatNumber(factorOut, 6)}.` },
    ],
    summary: `The catalyzed reaction is ${formatNumber(factorOut, 6)} times faster at ${formatNumber(TInput, 6)} ${tUnit.unit}.`,
  };
}

// ---------------------------------------------------------------------------
// Mechanisms and rate-determining steps
// ---------------------------------------------------------------------------

function molecularityName(n) {
  if (n === 1) return 'unimolecular';
  if (n === 2) return 'bimolecular';
  if (n === 3) return 'termolecular';
  return `${n}-molecular`;
}

function parseMechanismStep(step, index) {
  let eqText;
  let slowFlag = false;
  if (typeof step === 'string') {
    eqText = step;
  } else if (step && typeof step === 'object') {
    eqText = step.equation;
    slowFlag = step.slow === true;
  }
  if (typeof eqText !== 'string' || !eqText.trim()) {
    return failure('PARSE_ERROR', `Step ${index + 1} needs an equation string.`);
  }
  const parsed = parseEquation(eqText);
  if (!parsed.ok) return failure(parsed.code, `Step ${index + 1}: ${parsed.error}`);
  for (const part of [...parsed.reactants, ...parsed.products]) {
    if (Math.abs(part.coefficient - Math.round(part.coefficient)) > 1e-9 || part.coefficient < 1) {
      return failure('PARSE_ERROR', `Step ${index + 1}: elementary-step coefficients must be positive integers ("${part.species}").`);
    }
    part.coefficient = Math.round(part.coefficient);
  }
  const molecularity = parsed.reactants.reduce((sum, r) => sum + r.coefficient, 0);
  return { ok: true, equation: eqText.trim(), text: parsed.text, reactants: parsed.reactants, products: parsed.products, reversible: parsed.reversible, molecularity, molecularityName: molecularityName(molecularity), slowFlag };
}

/** Rate law of a single elementary step. */
export function elementaryRateLaw(input) {
  if (!input || typeof input !== 'object') return failure('INVALID_INPUT', 'Expected an options object.');
  const parsed = parseMechanismStep(input.equation, 0);
  if (!parsed.ok) return parsed;
  const units = defaultUnits(input);
  if (!units.ok) return units;
  const orders = {};
  for (const r of parsed.reactants) orders[r.species] = (orders[r.species] || 0) + r.coefficient;
  const terms = [];
  const seen = new Set();
  for (const r of parsed.reactants) {
    if (seen.has(r.species)) continue;
    seen.add(r.species);
    terms.push({ species: r.species, order: cleanOrder(orders[r.species]) });
  }
  const overallOrder = cleanOrder(terms.reduce((sum, t) => sum + t.order, 0));
  const rendered = rateLawExpression(terms, input.constantSymbol || 'k');
  const kUnits = kUnitForOrder(overallOrder, units);
  const warnings = [];
  if (parsed.molecularity > 3) warnings.push(`Molecularity ${parsed.molecularity} is unusual for a single elementary step.`);
  return {
    ok: true,
    equation: parsed.text,
    reactants: parsed.reactants,
    products: parsed.products,
    reversible: parsed.reversible,
    molecularity: parsed.molecularity,
    molecularityName: parsed.molecularityName,
    orders,
    overallOrder,
    expression: rendered.expression,
    latex: rendered.latex,
    kUnit: kUnits.ok ? kUnits.symbol : null,
    warnings,
    steps: [
      { title: 'Elementary step', detail: `${parsed.text} is ${parsed.molecularityName} (molecularity ${parsed.molecularity}).` },
      { title: 'Rate law', detail: 'For an elementary step the orders are the reactant coefficients: ' + rendered.expression + '.' },
    ],
    summary: `${parsed.text}: ${rendered.expression} (${parsed.molecularityName}).`,
  };
}

function monoClean(mono) {
  const powers = {};
  for (const [k, v] of Object.entries(mono.powers || {})) {
    if (Math.abs(v) > 1e-12) powers[k] = cleanNumber(v);
  }
  const kPowers = {};
  for (const [k, v] of Object.entries(mono.kPowers || {})) {
    if (Math.abs(v) > 1e-12) kPowers[k] = cleanNumber(v);
  }
  return { powers, kPowers };
}

function monoMul(a, b) {
  const out = { powers: { ...a.powers }, kPowers: { ...a.kPowers } };
  for (const [k, v] of Object.entries(b.powers)) out.powers[k] = (out.powers[k] || 0) + v;
  for (const [k, v] of Object.entries(b.kPowers)) out.kPowers[k] = (out.kPowers[k] || 0) + v;
  return monoClean(out);
}

function monoPow(a, exponent) {
  const out = { powers: {}, kPowers: {} };
  for (const [k, v] of Object.entries(a.powers)) out.powers[k] = v * exponent;
  for (const [k, v] of Object.entries(a.kPowers)) out.kPowers[k] = v * exponent;
  return monoClean(out);
}

function monoFromSpecies(species, exponent = 1) {
  return monoClean({ powers: { [species]: exponent }, kPowers: {} });
}

function cyclicDerivedSet(derived, allowed) {
  const cyclic = new Set();
  const state = new Map();
  const visit = (sp) => {
    const st = state.get(sp) || 0;
    if (st === 1) {
      cyclic.add(sp);
      return true;
    }
    if (st === 2) return cyclic.has(sp);
    state.set(sp, 1);
    let found = false;
    const expr = derived[sp];
    if (expr) {
      for (const dep of Object.keys(expr.powers)) {
        if (dep === sp) {
          cyclic.add(sp);
          found = true;
          continue;
        }
        if (allowed.has(dep) && derived[dep]) {
          if (visit(dep)) {
            cyclic.add(sp);
            found = true;
          }
        }
      }
    }
    state.set(sp, 2);
    return found;
  };
  for (const sp of allowed) if (derived[sp]) visit(sp);
  return cyclic;
}

function monoExpand(mono, derived, allowedSpecies = null, maxIterations = 24) {
  const allowed = allowedSpecies || new Set(Object.keys(derived));
  const cyclic = cyclicDerivedSet(derived, allowed);
  let cur = monoClean(mono);
  for (let iteration = 0; iteration < maxIterations; iteration += 1) {
    let changed = false;
    let next = { powers: {}, kPowers: { ...cur.kPowers } };
    for (const [species, exponent] of Object.entries(cur.powers)) {
      const canSubstitute = derived[species] && !cyclic.has(species) && allowed.has(species) && Math.abs(exponent) > 1e-12;
      if (canSubstitute) {
        changed = true;
        next = monoMul(next, monoPow(derived[species], exponent));
      } else {
        next.powers[species] = (next.powers[species] || 0) + exponent;
      }
    }
    cur = monoClean(next);
    if (!changed) break;
  }
  return cur;
}

function monoText(mono) {
  const parts = [];
  for (const [species, exp] of Object.entries(mono.powers).sort((a, b) => cmpStr(a[0], b[0]))) {
    parts.push(exp === 1 ? `[${species}]` : `[${species}]^${expText(exp)}`);
  }
  const kParts = [];
  for (const [sym, exp] of Object.entries(mono.kPowers).sort((a, b) => cmpStr(a[0], b[0]))) {
    kParts.push(exp === 1 ? sym : `${sym}^${expText(exp)}`);
  }
  const all = [...kParts, ...parts];
  return all.length ? all.join('·') : '1';
}

function findOverallMultipliers(netMaps, probedSpecies, maxMultiplier) {
  const n = netMaps.length;
  const m = new Array(n).fill(1);
  let best = null;
  let bestSum = Infinity;
  const lexLess = (a, b) => {
    if (!b) return true;
    for (let i = 0; i < a.length; i += 1) {
      if (a[i] !== b[i]) return a[i] < b[i];
    }
    return false;
  };
  const rec = (idx, sum) => {
    if (sum + (n - idx) > bestSum) return;
    if (idx === n) {
      for (const sp of probedSpecies) {
        let total = 0;
        for (let i = 0; i < n; i += 1) total += m[i] * (netMaps[i].get(sp) || 0);
        if (total !== 0) return;
      }
      if (sum < bestSum || (sum === bestSum && lexLess(m, best))) {
        bestSum = sum;
        best = [...m];
      }
      return;
    }
    for (let v = 1; v <= maxMultiplier; v += 1) {
      m[idx] = v;
      rec(idx + 1, sum + v);
    }
  };
  rec(0, 0);
  return best ? { multipliers: best, sum: bestSum } : null;
}

/**
 * Analyses a proposed mechanism: combines the steps into the overall reaction,
 * classifies intermediates and catalysts, and derives the rate law from the
 * rate-determining step using the pre-equilibrium approximation.
 */
export function analyzeMechanism(input) {
  if (!input || typeof input !== 'object') return failure('INVALID_INPUT', 'Expected an options object.');
  const rawSteps = input.steps;
  if (!Array.isArray(rawSteps) || !rawSteps.length) {
    return failure('INVALID_INPUT', 'steps must be a non-empty array of elementary steps.');
  }
  if (rawSteps.length > 7) {
    return failure('INVALID_INPUT', 'At most seven elementary steps are supported for combination into an overall reaction.');
  }
  const maxMultiplier = input.maxMultiplier === undefined ? 6 : input.maxMultiplier;
  if (!Number.isInteger(maxMultiplier) || maxMultiplier < 1 || maxMultiplier > 12) {
    return failure('INVALID_INPUT', 'maxMultiplier must be an integer from 1 to 12.');
  }
  const units = defaultUnits(input);
  if (!units.ok) return units;
  const parsedSteps = [];
  for (let i = 0; i < rawSteps.length; i += 1) {
    const parsed = parseMechanismStep(rawSteps[i], i);
    if (!parsed.ok) return parsed;
    parsedSteps.push(parsed);
  }
  const flaggedSlow = [];
  for (let i = 0; i < parsedSteps.length; i += 1) {
    if (parsedSteps[i].slowFlag) flaggedSlow.push(i);
  }
  let slowIndex;
  if (input.slowStep !== undefined && input.slowStep !== null) {
    if (!Number.isInteger(input.slowStep) || input.slowStep < 1 || input.slowStep > parsedSteps.length) {
      return failure('INVALID_INPUT', `slowStep must be an integer from 1 to ${parsedSteps.length}.`);
    }
    slowIndex = input.slowStep - 1;
    if (flaggedSlow.length && (flaggedSlow.length > 1 || flaggedSlow[0] !== slowIndex)) {
      return failure('INVALID_INPUT', 'slowStep conflicts with the step marked slow: true.');
    }
  } else if (flaggedSlow.length === 1) {
    slowIndex = flaggedSlow[0];
  } else if (flaggedSlow.length > 1) {
    return failure('INVALID_INPUT', 'Only one step can be marked slow: true.');
  } else {
    return failure('INVALID_INPUT', 'Identify the rate-determining step with slowStep (1-based index) or slow: true on one step.');
  }
  const warnings = [];
  for (const st of parsedSteps) {
    if (st.molecularity > 3) warnings.push(`Step "${st.text}" has molecularity ${st.molecularity}; elementary steps above third order are rare.`);
  }
  const netMaps = parsedSteps.map((st) => {
    const map = new Map();
    for (const r of st.reactants) map.set(r.species, (map.get(r.species) || 0) - r.coefficient);
    for (const p of st.products) map.set(p.species, (map.get(p.species) || 0) + p.coefficient);
    return map;
  });
  const firstSeen = [];
  const seen = new Set();
  const appearsReactant = new Set();
  const appearsProduct = new Set();
  const firstRole = new Map();
  for (const st of parsedSteps) {
    for (const r of st.reactants) {
      if (!seen.has(r.species)) {
        seen.add(r.species);
        firstSeen.push(r.species);
      }
      appearsReactant.add(r.species);
      if (!firstRole.has(r.species)) firstRole.set(r.species, 'reactant');
    }
    for (const p of st.products) {
      if (!seen.has(p.species)) {
        seen.add(p.species);
        firstSeen.push(p.species);
      }
      appearsProduct.add(p.species);
      if (!firstRole.has(p.species)) firstRole.set(p.species, 'product');
    }
  }
  const probedSpecies = firstSeen.filter(sp => appearsReactant.has(sp) && appearsProduct.has(sp));
  const combo = findOverallMultipliers(netMaps, probedSpecies, maxMultiplier);
  if (!combo) {
    return failure('NO_SOLUTION', `No integer combination of the steps (multipliers 1..${maxMultiplier}) cancels every intermediate to give an overall reaction.`);
  }
  const { multipliers } = combo;
  const netOverall = new Map();
  for (let i = 0; i < parsedSteps.length; i += 1) {
    for (const [sp, coeff] of netMaps[i].entries()) {
      netOverall.set(sp, (netOverall.get(sp) || 0) + multipliers[i] * coeff);
    }
  }
  const overallReactants = firstSeen.filter(sp => (netOverall.get(sp) || 0) < 0).map(sp => ({ species: sp, coefficient: -(netOverall.get(sp) || 0) }));
  const overallProducts = firstSeen.filter(sp => (netOverall.get(sp) || 0) > 0).map(sp => ({ species: sp, coefficient: netOverall.get(sp) || 0 }));
  if (!overallReactants.length || !overallProducts.length) {
    return failure('NO_SOLUTION', 'The combined steps do not give a reaction with both reactants and products.');
  }
  const allReversible = parsedSteps.every(st => st.reversible);
  const arrow = allReversible ? '⇌' : '→';
  const sideText = (parts) => parts.map(p => `${p.coefficient === 1 ? '' : p.coefficient}${p.species}`).join(' + ');
  const overallEquation = `${sideText(overallReactants)} ${arrow} ${sideText(overallProducts)}`;
  const overall = {
    equation: overallEquation,
    latex: `\\ce{${overallEquation}}`,
    reactants: overallReactants,
    products: overallProducts,
    multipliers,
    arrow,
  };
  const intermediates = [];
  const catalysts = [];
  for (const sp of probedSpecies) {
    if (firstRole.get(sp) === 'product') intermediates.push(sp);
    else catalysts.push(sp);
  }
  const intermediateSet = new Set(intermediates);
  // Derive concentrations of intermediates from fast pre-equilibria before the slow step.
  const derived = {};
  const equilibriumSteps = [];
  for (let j = 0; j < slowIndex; j += 1) {
    const st = parsedSteps[j];
    if (!st.reversible) continue;
    const Kname = `K${j + 1}`;
    equilibriumSteps.push({
      step: j + 1,
      K: Kname,
      expression: `${Kname} = (${st.products.map(p => `[${p.species}]^${p.coefficient}`).join(' ')} ) / (${st.reactants.map(r => `[${r.species}]^${r.coefficient}`).join(' ')})`.replace('( ', '('),
    });
    const derivedBefore = { ...derived };
    const producedHere = {};
    for (const prod of st.products) {
      const pP = prod.coefficient;
      let mono = { powers: {}, kPowers: { [Kname]: 1 / pP } };
      for (const rt of st.reactants) {
        const base = intermediateSet.has(rt.species) && derivedBefore[rt.species]
          ? derivedBefore[rt.species]
          : monoFromSpecies(rt.species, 1);
        mono = monoMul(mono, monoPow(base, rt.coefficient / pP));
      }
      for (const other of st.products) {
        if (other.species === prod.species) continue;
        const base = intermediateSet.has(other.species) && derivedBefore[other.species]
          ? derivedBefore[other.species]
          : monoFromSpecies(other.species, 1);
        mono = monoMul(mono, monoPow(base, -other.coefficient / pP));
      }
      producedHere[prod.species] = monoClean(monoExpand(mono, derivedBefore, intermediateSet));
    }
    Object.assign(derived, producedHere);
  }
  const slowStep = parsedSteps[slowIndex];
  let rateMono = { powers: {}, kPowers: { [`k${slowIndex + 1}`]: 1 } };
  for (const rt of slowStep.reactants) {
    const base = intermediateSet.has(rt.species) && derived[rt.species]
      ? derived[rt.species]
      : monoFromSpecies(rt.species, 1);
    rateMono = monoMul(rateMono, monoPow(base, rt.coefficient));
  }
  rateMono = monoClean(monoExpand(rateMono, derived, intermediateSet));
  const leftover = Object.keys(rateMono.powers).filter(sp => intermediateSet.has(sp) && Math.abs(rateMono.powers[sp]) > 1e-12);
  let rateLawDerived = true;
  let note = null;
  if (leftover.length) {
    rateLawDerived = false;
    note = `The rate law cannot be written in terms of the overall reactants by the pre-equilibrium approximation because intermediate concentration(s) remain: ${leftover.join(', ')}. A steady-state treatment or additional information is needed.`;
    warnings.push(note);
  }
  let rateLawResult = null;
  if (rateLawDerived) {
    const orders = {};
    for (const [sp, exp] of Object.entries(rateMono.powers)) {
      const cleaned = cleanOrder(exp);
      if (Math.abs(cleaned) > 1e-12) orders[sp] = cleaned;
    }
    const orderKeys = Object.keys(orders);
    const overallReactantOrder = overallReactants.map(r => r.species).filter(sp => orderKeys.includes(sp));
    const extras = orderKeys.filter(sp => !overallReactantOrder.includes(sp)).sort(cmpStr);
    const terms = [...overallReactantOrder, ...extras].map(sp => ({ species: sp, order: orders[sp] }));
    const overallOrder = cleanOrder(terms.reduce((sum, t) => sum + t.order, 0));
    const rendered = rateLawExpression(terms, 'k_obs');
    const kUnits = kUnitForOrder(overallOrder, units);
    const factorEntries = Object.entries(rateMono.kPowers)
      .filter(([, exp]) => Math.abs(exp) > 1e-12)
      .map(([symbol, exponent]) => ({ symbol, exponent: cleanOrder(exponent) }))
      .sort((a, b) => {
        const aSlow = a.symbol.startsWith('k');
        const bSlow = b.symbol.startsWith('k');
        if (aSlow !== bSlow) return aSlow ? -1 : 1;
        return cmpStr(a.symbol, b.symbol);
      });
    const factorText = (f) => (Math.abs(f.exponent - 1) < 1e-12 ? f.symbol : `${f.symbol}^${expText(f.exponent)}`);
    const factorLatex = (f) => {
      const sym = f.symbol.startsWith('k') ? `k_{${f.symbol.slice(1)}}` : `K_{${f.symbol.slice(1)}}`;
      return Math.abs(f.exponent - 1) < 1e-12 ? sym : `${sym}^{${formatExponent(f.exponent)}}`;
    };
    const constantFactor = {
      text: `k_obs = ${factorEntries.map(factorText).join('·')}`,
      latex: `k_{\\mathrm{obs}} = ${factorEntries.map(factorLatex).join('\\,')}`,
      factors: factorEntries,
    };
    rateLawResult = {
      orders,
      overallOrder,
      expression: rendered.expression,
      latex: rendered.latex,
      constantFactor,
      kUnit: kUnits.ok ? kUnits.symbol : null,
    };
  }
  const elementarySteps = parsedSteps.map((st, i) => ({
    index: i + 1,
    equation: st.text,
    reactants: st.reactants,
    products: st.products,
    reversible: st.reversible,
    molecularity: st.molecularity,
    molecularityName: st.molecularityName,
    role: i === slowIndex ? 'slow' : st.reversible ? 'fast equilibrium' : 'fast',
  }));
  const worked = [];
  worked.push({ title: 'Elementary steps', detail: elementarySteps.map(s => `(${s.index}) ${s.equation} [${s.role}]`).join('; ') + '.' });
  worked.push({ title: 'Rate-determining step', detail: `Step ${slowIndex + 1} is slow: ${slowStep.text}.` });
  worked.push({ title: 'Combine the steps', detail: `Multipliers (${multipliers.join(', ')}) cancel the intermediates and give ${overallEquation}.` });
  worked.push({ title: 'Classify species', detail: `Intermediates: ${intermediates.length ? intermediates.join(', ') : 'none'}. Catalysts: ${catalysts.length ? catalysts.join(', ') : 'none'}.` });
  for (const eqs of equilibriumSteps) {
    worked.push({ title: `Pre-equilibrium for step ${eqs.step}`, detail: eqs.expression });
  }
  if (rateLawDerived) {
    worked.push({ title: 'Slow-step rate law', detail: `rate = ${monoText({ powers: {}, kPowers: { [`k${slowIndex + 1}`]: 1 } })} × ${slowStep.reactants.map(r => `[${r.species}]^${r.coefficient}`).join(' × ')} (elementary step).` });
    worked.push({ title: 'Substitute intermediate concentrations', detail: `rate = ${rateLawResult.expression}` });
    worked.push({ title: 'Collect constants', detail: `${rateLawResult.constantFactor.text}; k_obs is the observed second-order or overall rate constant.`.replace('second-order or overall ', '') });
    worked.push({ title: 'Final rate law', detail: `${rateLawResult.expression} (overall order ${formatExponent(rateLawResult.overallOrder)}).` });
  } else {
    worked.push({ title: 'Rate law', detail: note });
  }
  const summary = rateLawDerived
    ? `Overall: ${overallEquation}. Slow step ${slowIndex + 1}: ${slowStep.text}. Rate law: ${rateLawResult.expression}, where ${rateLawResult.constantFactor.text}.`
    : `Overall: ${overallEquation}. Slow step ${slowIndex + 1}: ${slowStep.text}. Rate law not derived by pre-equilibrium: ${note}`;
  return {
    ok: true,
    slowStep: slowIndex + 1,
    elementarySteps,
    overall,
    intermediates,
    catalysts,
    rateLawDerived,
    rateLaw: rateLawResult,
    note,
    warnings,
    steps: worked,
    summary,
  };
}

export default {
  KINETICS_VERSION,
  KINETICS_CONSTANTS,
  R_J_PER_MOL_K,
  RATE_LAW_FORMS,
  formatNumber,
  formatExponent,
  speciesToLatex,
  kUnitForOrder,
  convertK,
  convertRate,
  parseEquation,
  rateLaw,
  evaluateRateLaw,
  rateChangeFactor,
  averageRate,
  stoichiometricRates,
  ordersFromInitialRates,
  halfLife,
  integratedRateLaw,
  timeToFraction,
  fitIntegratedRateLaw,
  determineOrder,
  orderFromRateData,
  orderFromHalfLives,
  arrheniusSolve,
  arrheniusTwoPoint,
  arrheniusFit,
  catalystFactor,
  elementaryRateLaw,
  analyzeMechanism,
};
