/**
 * Gas-laws engine for Formularly.
 *
 * Pure ES module with no imports and no runtime dependencies: it runs in the
 * browser, in the desktop shell, in Office panes and in Node.js. Every
 * public calculation returns a JSON-ready result object:
 *
 *   { ok: true, kind, ...values, steps: [{ title, detail }] }
 *   { ok: false, kind, error: { code, message } }
 *
 * Quantities are given in SI units unless a unit is named, either through a
 * `{ value, unit }` object, a `<name>Unit` field, or a `units` map:
 *
 *   idealGasLaw({ n: 1, T: 273.15, P: 1, PUnit: 'atm', solveFor: 'V', VUnit: 'L' })
 *
 * Default units: P Pa, V m^3, n mol, T K; molar mass g/mol; density g/L.
 * The constants mirror data/gas-data.json and the test suite checks equality.
 */

// ---------------------------------------------------------------------------
// Constants and tabulated data
// ---------------------------------------------------------------------------

/** Molar gas constant, CODATA 2022 (exact): 8.31446261815324 J mol^-1 K^-1. */
export const GAS_CONSTANT = 8.31446261815324;

/** Boltzmann constant, SI exact: 1.380649e-23 J K^-1. */
export const BOLTZMANN_CONSTANT = 1.380649e-23;

export const GAS_CONSTANTS = Object.freeze({
  'J/(mol*K)': GAS_CONSTANT,
  'm3*Pa/(mol*K)': GAS_CONSTANT,
  'L*bar/(mol*K)': GAS_CONSTANT / 100.0,
  'L*atm/(mol*K)': GAS_CONSTANT / 101.325,
  'L*torr/(mol*K)': GAS_CONSTANT * 760.0 / 101.325,
  'cal/(mol*K)': GAS_CONSTANT / 4.184,
  'm3*atm/(mol*K)': GAS_CONSTANT / 101325.0,
  'ft3*psi/(mol*K)': GAS_CONSTANT / (0.028316846592 * 6894.757293168361),
});

export const STANDARD_CONDITIONS = Object.freeze({
  STP_ATM: Object.freeze({
    label: 'STP (273.15 K, 1 atm)',
    T: 273.15,
    TUnit: 'K',
    P: 1.0,
    PUnit: 'atm',
    molarVolumeL: GAS_CONSTANT * 273.15 / 101325.0 * 1000.0,
  }),
  STP_IUPAC: Object.freeze({
    label: 'IUPAC STP (273.15 K, 100 kPa)',
    T: 273.15,
    TUnit: 'K',
    P: 100.0,
    PUnit: 'kPa',
    molarVolumeL: GAS_CONSTANT * 273.15 / 100000.0 * 1000.0,
  }),
  SATP: Object.freeze({
    label: 'IUPAC SATP (298.15 K, 100 kPa)',
    T: 298.15,
    TUnit: 'K',
    P: 100.0,
    PUnit: 'kPa',
    molarVolumeL: GAS_CONSTANT * 298.15 / 100000.0 * 1000.0,
  }),
});

export const UNIT_FACTORS = Object.freeze({
  pressure: Object.freeze({
    Pa: 1.0,
    mPa: 0.001,
    hPa: 100.0,
    kPa: 1000.0,
    MPa: 1000000.0,
    bar: 100000.0,
    mbar: 100.0,
    atm: 101325.0,
    torr: 101325.0 / 760.0,
    mmHg: 101325.0 / 760.0,
    psi: 4.4482216152605 / 0.00064516,
    inHg: 101325.0 / 760.0 * 25.4,
    'N/m^2': 1.0,
  }),
  pressureAliases: Object.freeze({
    pascal: 'Pa', pascals: 'Pa', kilopascal: 'kPa', kilopascals: 'kPa',
    megapascal: 'MPa', megapascals: 'MPa', hectopascal: 'hPa',
    hectopascals: 'hPa', millipascal: 'mPa', millipascals: 'mPa',
    bars: 'bar', millibar: 'mbar', millibars: 'mbar', atmosphere: 'atm',
    atmospheres: 'atm', torrs: 'torr', mmhg: 'mmHg', 'mm hg': 'mmHg',
    'lbf/in^2': 'psi', 'lbf/in2': 'psi', 'lb/in^2': 'psi',
    'lb/in2': 'psi', inhg: 'inHg', 'in hg': 'inHg', 'n/m2': 'N/m^2',
    'n/m^2': 'N/m^2', 'nm-2': 'N/m^2', 'nm^-2': 'N/m^2',
    newtonspermetersquared: 'N/m^2', mpa: 'MPa', pa: 'Pa', kpa: 'kPa',
    hpa: 'hPa',
  }),
  volume: Object.freeze({
    'm^3': 1.0, m3: 1.0, L: 0.001, l: 0.001, mL: 1e-6, ml: 1e-6,
    uL: 1e-9, 'µL': 1e-9, 'cm^3': 1e-6, cm3: 1e-6, 'dm^3': 0.001,
    dm3: 0.001, 'mm^3': 1e-9, mm3: 1e-9, 'ft^3': 0.028316846592,
    ft3: 0.028316846592, 'in^3': 1.6387064e-5, in3: 1.6387064e-5,
    'yd^3': 0.764554857984, yd3: 0.764554857984, gal: 0.003785411784,
    qt: 0.000946352946, pt: 0.000473176473, cup: 0.0002365882365,
    'fl oz': 2.95735295625e-5, floz: 2.95735295625e-5,
  }),
  volumeAliases: Object.freeze({
    liter: 'L', liters: 'L', litre: 'L', litres: 'L', milliliter: 'mL',
    milliliters: 'mL', millilitre: 'mL', millilitres: 'mL',
    microliter: 'uL', microliters: 'uL', microlitre: 'uL',
    microlitres: 'uL', ul: 'uL', cubicmeter: 'm^3', cubicmeters: 'm^3',
    cubicmetre: 'm^3', cubicmetres: 'm^3', cubiccentimeter: 'cm^3',
    cubiccentimeters: 'cm^3', cubiccentimetre: 'cm^3',
    cubiccentimetres: 'cm^3', cc: 'cm^3', cubicdecimeter: 'dm^3',
    cubicdecimetres: 'dm^3', cubicfoot: 'ft^3', cubicfeet: 'ft^3',
    cubicinch: 'in^3', cubicinches: 'in^3', gallon: 'gal', gallons: 'gal',
    usgal: 'gal', usgallon: 'gal', usgallons: 'gal', quart: 'qt',
    quarts: 'qt', pint: 'pt', pints: 'pt',
  }),
  mass: Object.freeze({
    kg: 1.0, g: 0.001, mg: 1e-6, ug: 1e-9, 'µg': 1e-9, ng: 1e-12,
    t: 1000.0, lb: 0.45359237, oz: 0.028349523125,
  }),
  massAliases: Object.freeze({
    kilogram: 'kg', kilograms: 'kg', gram: 'g', grams: 'g',
    milligram: 'mg', milligrams: 'mg', microgram: 'ug',
    micrograms: 'ug', nanogram: 'ng', nanograms: 'ng', tonne: 't',
    tonnes: 't', metrictons: 't', pound: 'lb', pounds: 'lb', lbs: 'lb',
    ounce: 'oz', ounces: 'oz',
  }),
  amount: Object.freeze({
    mol: 1.0, mmol: 0.001, umol: 1e-6, 'µmol': 1e-6, nmol: 1e-9,
    kmol: 1000.0, lbmol: 453.59237,
  }),
  amountAliases: Object.freeze({
    mole: 'mol', moles: 'mol', millimole: 'mmol', millimoles: 'mmol',
    micromole: 'umol', micromoles: 'umol', nanomole: 'nmol',
    nanomoles: 'nmol', kilomole: 'kmol', kilomoles: 'kmol',
    poundmole: 'lbmol', poundmoles: 'lbmol',
  }),
  molarMass: Object.freeze({
    'g/mol': 1.0, 'kg/mol': 1000.0, 'mg/mmol': 1.0, 'g/mmol': 1000.0,
    'kg/kmol': 1.0, 'mg/mol': 0.001, Da: 1.0, amu: 1.0, u: 1.0,
  }),
  molarMassAliases: Object.freeze({
    'gmol-1': 'g/mol', 'gmol^-1': 'g/mol', 'g/mol': 'g/mol',
    'kgmol-1': 'kg/mol', 'kgmol^-1': 'kg/mol', 'kg/mol': 'kg/mol',
    'gmmol-1': 'g/mmol', 'gmmol^-1': 'g/mmol', dalton: 'Da',
    daltons: 'Da', amu: 'amu', u: 'u',
  }),
  density: Object.freeze({
    'g/L': 1.0, 'kg/m^3': 1.0, 'kg/m3': 1.0, 'g/cm^3': 1000.0,
    'g/cm3': 1000.0, 'g/mL': 1000.0, 'g/ml': 1000.0, 'kg/L': 1000.0,
    'kg/l': 1000.0, 'mg/L': 0.001, 'mg/mL': 1.0, 'mg/ml': 1.0,
    'lb/ft^3': 0.45359237 / 0.028316846592,
    'lb/ft3': 0.45359237 / 0.028316846592,
  }),
  densityAliases: Object.freeze({
    'g/l': 'g/L', 'gl-1': 'g/L', 'g/liter': 'g/L', 'g/litre': 'g/L',
    'kg/m3': 'kg/m^3', 'kg/m^3': 'kg/m^3', 'g/cm3': 'g/cm^3',
    'g/cm^3': 'g/cm^3', 'g/ml': 'g/mL', 'gml-1': 'g/mL', 'kg/l': 'kg/L',
    'mg/l': 'mg/L', 'mgl-1': 'mg/L', 'gcm-3': 'g/cm^3',
    'gcm^-3': 'g/cm^3', 'kgm-3': 'kg/m^3', 'kgm^-3': 'kg/m^3',
    'lb/ft3': 'lb/ft^3', 'lb/ft^3': 'lb/ft^3',
  }),
  speed: Object.freeze({
    'm/s': 1.0, 'km/s': 1000.0, 'cm/s': 0.01, 'mm/s': 0.001,
    'km/h': 1.0 / 3.6, mph: 0.44704, 'ft/s': 0.3048,
  }),
  speedAliases: Object.freeze({
    'm/s': 'm/s', 'ms-1': 'm/s', mps: 'm/s', 'km/s': 'km/s',
    'kms-1': 'km/s', 'cm/s': 'cm/s', 'cms-1': 'cm/s', 'km/h': 'km/h',
    'kmh-1': 'km/h', kph: 'km/h', mph: 'mph', 'mi/h': 'mph',
    'ft/s': 'ft/s', 'fts-1': 'ft/s',
  }),
});

const DIMENSION_META = Object.freeze({
  pressure: { baseUnit: 'Pa', defaultUnit: 'Pa' },
  volume: { baseUnit: 'm^3', defaultUnit: 'm^3' },
  mass: { baseUnit: 'kg', defaultUnit: 'kg' },
  amount: { baseUnit: 'mol', defaultUnit: 'mol' },
  molarMass: { baseUnit: 'g/mol', defaultUnit: 'g/mol' },
  density: { baseUnit: 'g/L', defaultUnit: 'g/L' },
  speed: { baseUnit: 'm/s', defaultUnit: 'm/s' },
});

/**
 * Van der Waals coefficients from the CRC Handbook of Chemistry and Physics
 * (53rd ed., R. C. Weast, ed., 1972-1973), in L^2 bar mol^-2 and L mol^-1.
 */
export const VAN_DER_WAALS_UNITS = Object.freeze({ a: 'L^2*bar/mol^2', b: 'L/mol' });

export const VAN_DER_WAALS = Object.freeze({
  He: Object.freeze({ name: 'Helium', a: 0.0346, b: 0.0238, aliases: [] }),
  Ne: Object.freeze({ name: 'Neon', a: 0.2135, b: 0.01709, aliases: [] }),
  Ar: Object.freeze({ name: 'Argon', a: 1.355, b: 0.03201, aliases: [] }),
  Kr: Object.freeze({ name: 'Krypton', a: 2.349, b: 0.03978, aliases: [] }),
  Xe: Object.freeze({ name: 'Xenon', a: 4.25, b: 0.05105, aliases: [] }),
  H2: Object.freeze({ name: 'Hydrogen', a: 0.2476, b: 0.02661, aliases: [] }),
  N2: Object.freeze({ name: 'Nitrogen', a: 1.37, b: 0.0387, aliases: [] }),
  O2: Object.freeze({ name: 'Oxygen', a: 1.382, b: 0.03186, aliases: [] }),
  F2: Object.freeze({ name: 'Fluorine', a: 1.171, b: 0.029, aliases: [] }),
  Cl2: Object.freeze({ name: 'Chlorine', a: 6.579, b: 0.05622, aliases: [] }),
  CO2: Object.freeze({ name: 'Carbon dioxide', a: 3.6, b: 0.04267, aliases: ['carbondioxide'] }),
  CO: Object.freeze({ name: 'Carbon monoxide', a: 1.505, b: 0.03985, aliases: ['carbonmonoxide'] }),
  CH4: Object.freeze({ name: 'Methane', a: 2.283, b: 0.04278, aliases: [] }),
  C2H6: Object.freeze({ name: 'Ethane', a: 5.562, b: 0.0638, aliases: [] }),
  C3H8: Object.freeze({ name: 'Propane', a: 8.779, b: 0.08445, aliases: [] }),
  C4H10: Object.freeze({ name: 'Butane', a: 14.66, b: 0.1226, aliases: ['n-butane', 'isobutane'] }),
  C2H4: Object.freeze({ name: 'Ethylene', a: 4.612, b: 0.0582, aliases: ['ethene'] }),
  C2H2: Object.freeze({ name: 'Acetylene', a: 4.516, b: 0.0522, aliases: ['ethyne'] }),
  C3H6: Object.freeze({ name: 'Propene', a: 8.442, b: 0.0824, aliases: ['propylene'] }),
  NH3: Object.freeze({ name: 'Ammonia', a: 4.225, b: 0.0371, aliases: [] }),
  H2O: Object.freeze({ name: 'Water', a: 5.536, b: 0.03049, aliases: [] }),
  SO2: Object.freeze({ name: 'Sulfur dioxide', a: 6.803, b: 0.05636, aliases: ['sulfurdioxide'] }),
  H2S: Object.freeze({ name: 'Hydrogen sulfide', a: 4.49, b: 0.04287, aliases: ['hydrogensulfide'] }),
  HCl: Object.freeze({ name: 'Hydrogen chloride', a: 3.716, b: 0.04081, aliases: ['hydrogenchloride'] }),
  HBr: Object.freeze({ name: 'Hydrogen bromide', a: 4.51, b: 0.04431, aliases: ['hydrogenbromide'] }),
  HI: Object.freeze({ name: 'Hydrogen iodide', a: 6.309, b: 0.053, aliases: ['hydrogeniodide'] }),
  HF: Object.freeze({ name: 'Hydrogen fluoride', a: 9.565, b: 0.0739, aliases: ['hydrogenfluoride'] }),
  NO: Object.freeze({ name: 'Nitric oxide', a: 1.358, b: 0.02789, aliases: ['nitricoxide', 'nitrogenmonoxide'] }),
  NO2: Object.freeze({ name: 'Nitrogen dioxide', a: 5.354, b: 0.04424, aliases: ['nitrogendioxide'] }),
  N2O: Object.freeze({ name: 'Nitrous oxide', a: 3.832, b: 0.04415, aliases: ['nitrousoxide', 'dinitrogenmonoxide'] }),
  O3: Object.freeze({ name: 'Ozone', a: 3.57, b: 0.0487, aliases: [] }),
  SF6: Object.freeze({ name: 'Sulfur hexafluoride', a: 7.857, b: 0.0879, aliases: ['sulfurhexafluoride'] }),
  CCl4: Object.freeze({ name: 'Carbon tetrachloride', a: 19.7483, b: 0.1281, aliases: ['carbontetrachloride', 'tetrachloromethane'] }),
  CH3OH: Object.freeze({ name: 'Methanol', a: 9.649, b: 0.06702, aliases: ['methanol'] }),
  C2H5OH: Object.freeze({ name: 'Ethanol', a: 12.18, b: 0.08407, aliases: ['C2H6O', 'ethanol'] }),
  C6H6: Object.freeze({ name: 'Benzene', a: 18.24, b: 0.1193, aliases: ['benzene'] }),
  C6H14: Object.freeze({ name: 'Hexane', a: 24.71, b: 0.1735, aliases: ['hexane'] }),
  C3H6O: Object.freeze({ name: 'Acetone', a: 16.02, b: 0.1124, aliases: ['acetone', 'propanone'] }),
  HCN: Object.freeze({ name: 'Hydrogen cyanide', a: 11.29, b: 0.0881, aliases: ['hydrogencyanide'] }),
  PH3: Object.freeze({ name: 'Phosphine', a: 4.692, b: 0.05156, aliases: ['phosphine'] }),
  SiF4: Object.freeze({ name: 'Silicon tetrafluoride', a: 4.251, b: 0.05571, aliases: ['silicontetrafluoride'] }),
  CF4: Object.freeze({ name: 'Tetrafluoromethane', a: 4.04, b: 0.0633, aliases: ['tetrafluoromethane', 'carbontetrafluoride'] }),
});

const VDW_NAMES = (() => {
  const map = new Map();
  for (const [key, entry] of Object.entries(VAN_DER_WAALS)) {
    map.set(normalizeName(key), key);
    map.set(normalizeName(entry.name), key);
    for (const alias of entry.aliases) map.set(normalizeName(alias), key);
  }
  return map;
})();

// ---------------------------------------------------------------------------
// Errors and result plumbing
// ---------------------------------------------------------------------------

export class GasLawError extends Error {
  constructor(code, message, details = {}) {
    super(message);
    this.name = 'GasLawError';
    this.code = code;
    this.details = details;
  }
}

function fail(code, message, details = {}) {
  throw new GasLawError(code, message, details);
}

function run(kind, fn) {
  try {
    const payload = fn();
    return { ok: true, kind, ...payload };
  } catch (error) {
    if (error instanceof GasLawError) {
      return { ok: false, kind, error: { code: error.code, message: error.message }, ...error.details };
    }
    return {
      ok: false,
      kind,
      error: { code: 'INTERNAL_ERROR', message: String(error && error.message ? error.message : error) },
    };
  }
}

function isMissing(value) {
  return value === undefined || value === null || value === ''
    || (typeof value === 'number' && Number.isNaN(value));
}

function toNumber(value, field) {
  if (typeof value === 'number') {
    if (!Number.isFinite(value)) fail('INVALID_NUMBER', `${field} must be a finite number.`);
    return value;
  }
  if (typeof value === 'string' && value.trim() !== '') {
    const parsed = Number(value.trim());
    if (Number.isFinite(parsed)) return parsed;
  }
  fail('INVALID_NUMBER', `${field} must be a finite number.`);
}

function normalizeName(text) {
  return String(text).trim().toLowerCase().replace(/[\s_-]+/g, '');
}

function normalizeUnitText(unit) {
  return String(unit).trim()
    .replace(/[·⋅]/g, '*')
    .replace(/[µμ]/g, 'u')
    .replace(/\s+/g, '')
    .toLowerCase();
}

// ---------------------------------------------------------------------------
// Number formatting
// ---------------------------------------------------------------------------

/**
 * Format a finite number to `sigFigs` significant figures (half away from zero)
 * and return it as a number.
 */
export function roundSigFigs(value, sigFigs = 4) {
  return Number(formatSigFigs(value, sigFigs));
}

/**
 * Format a finite number with exactly `sigFigs` significant figures.
 * Plain notation is used for exponents -4..sigFigs-1, otherwise `d.dde±x`.
 */
export function formatSigFigs(value, sigFigs = 4) {
  const x = Number(value);
  if (!Number.isFinite(x)) throw new RangeError('formatSigFigs needs a finite number.');
  if (!Number.isInteger(sigFigs) || sigFigs < 1 || sigFigs > 15) {
    throw new RangeError('sigFigs must be an integer from 1 to 15.');
  }
  if (x === 0) return '0';
  const sign = x < 0 ? '-' : '';
  const ax = Math.abs(x);
  let exp = Math.floor(Math.log10(ax));
  let scaled = ax / Math.pow(10, exp);
  if (scaled >= 10) { scaled /= 10; exp += 1; }
  if (scaled < 1) { scaled *= 10; exp -= 1; }
  let digits = String(Math.floor(scaled * Math.pow(10, sigFigs - 1) + 0.5));
  if (digits.length > sigFigs) { digits = digits.slice(0, sigFigs); exp += 1; }
  while (digits.length < sigFigs) digits = `0${digits}`;
  if (exp >= sigFigs || exp < -4) {
    const mantissa = digits.length > 1 ? `${digits[0]}.${digits.slice(1)}` : digits;
    return `${sign}${mantissa}e${exp >= 0 ? '+' : ''}${exp}`;
  }
  if (exp >= 0) {
    if (exp + 1 >= digits.length) return sign + digits + '0'.repeat(exp + 1 - digits.length);
    return `${sign}${digits.slice(0, exp + 1)}.${digits.slice(exp + 1)}`;
  }
  return `${sign}0.${'0'.repeat(-exp - 1)}${digits}`;
}

/** Like formatSigFigs but trailing fractional zeros are removed. */
export function formatGeneral(value, sigFigs = 10) {
  const text = formatSigFigs(value, sigFigs);
  const match = text.match(/^(-?)(\d+)(?:\.(\d+))?(e[+-]\d+)?$/);
  if (!match) return text;
  const [, sign, intPart, fracPart, expPart] = match;
  let frac = fracPart === undefined ? '' : fracPart.replace(/0+$/, '');
  if (fracPart === undefined) return text;
  if (expPart) return frac ? `${sign}${intPart}.${frac}${expPart}` : `${sign}${intPart}${expPart}`;
  return frac ? `${sign}${intPart}.${frac}` : `${sign}${intPart}`;
}

function display(value, unit, sigFigs, general = false) {
  const text = general ? formatGeneral(value, sigFigs) : formatSigFigs(value, sigFigs);
  const label = unit ? `${text} ${unit}` : text;
  return { rounded: roundSigFigs(value, sigFigs), formatted: label, display: text };
}

// ---------------------------------------------------------------------------
// Unit resolution and conversion
// ---------------------------------------------------------------------------

const NORMALIZED_ALIASES = {};
for (const dimension of Object.keys(DIMENSION_META)) {
  const aliases = UNIT_FACTORS[`${dimension}Aliases`];
  const map = new Map();
  for (const [alias, target] of Object.entries(aliases)) map.set(normalizeUnitText(alias), target);
  NORMALIZED_ALIASES[dimension] = map;
}

function resolveUnit(unit, dimension) {
  const meta = DIMENSION_META[dimension];
  if (!meta) fail('UNKNOWN_DIMENSION', `Unknown unit dimension: ${dimension}.`);
  if (isMissing(unit)) fail('UNKNOWN_UNIT', `A ${dimension} unit is required.`);
  const factors = UNIT_FACTORS[dimension];
  const raw = String(unit).trim();
  if (Object.prototype.hasOwnProperty.call(factors, raw)) {
    return { unit: raw, factor: factors[raw] };
  }
  const normalized = normalizeUnitText(raw);
  const alias = NORMALIZED_ALIASES[dimension].get(normalized);
  if (alias && Object.prototype.hasOwnProperty.call(factors, alias)) {
    return { unit: alias, factor: factors[alias] };
  }
  for (const [key, factor] of Object.entries(factors)) {
    if (normalizeUnitText(key) === normalized) return { unit: key, factor };
  }
  fail('UNKNOWN_UNIT', `Unknown ${dimension} unit: ${unit}.`);
}

function normalizeTemperatureUnit(unit) {
  if (isMissing(unit)) fail('UNKNOWN_UNIT', 'A temperature unit is required.');
  const normalized = String(unit).trim().toLowerCase()
    .replace(/[µμ]/g, 'u')
    .replace(/[°º]/g, '')
    .replace(/\s+/g, '')
    .replace(/^degrees?/, 'deg');
  const map = {
    k: 'K', kelvin: 'K', kelvins: 'K',
    c: '°C', degc: '°C', celsius: '°C',
    f: '°F', degf: '°F', fahrenheit: '°F',
    r: '°R', degr: '°R', rankine: '°R',
  };
  const canonical = map[normalized];
  if (!canonical) fail('UNKNOWN_UNIT', `Unknown temperature unit: ${unit}.`);
  return canonical;
}

export function toKelvin(value, fromUnit) {
  const unit = normalizeTemperatureUnit(fromUnit);
  const v = toNumber(value, 'temperature');
  if (unit === 'K') return v;
  if (unit === '°C') return v + 273.15;
  if (unit === '°F') return (v - 32) * 5 / 9 + 273.15;
  return v * 5 / 9; // °R
}

export function fromKelvin(value, toUnit) {
  const unit = normalizeTemperatureUnit(toUnit);
  const v = toNumber(value, 'temperature');
  if (unit === 'K') return v;
  if (unit === '°C') return v - 273.15;
  if (unit === '°F') return (v - 273.15) * 9 / 5 + 32;
  return v * 9 / 5; // °R
}

function convertDimension(value, fromUnit, toUnit, dimension, options = {}) {
  const v = toNumber(value, 'value');
  const from = resolveUnit(fromUnit, dimension);
  const to = resolveUnit(toUnit, dimension);
  const base = v * from.factor;
  const result = base / to.factor;
  if (!Number.isFinite(base) || !Number.isFinite(result)) {
    fail('NON_PHYSICAL_RESULT', 'The converted value is not a finite number.');
  }
  const sigFigs = options.sigFigs;
  const text = sigFigs === undefined ? formatGeneral(result, 10) : formatSigFigs(result, sigFigs);
  return {
    value: result,
    unit: to.unit,
    formatted: `${text} ${to.unit}`,
    dimension,
    si: { value: base, unit: DIMENSION_META[dimension].baseUnit },
    factorFrom: from.factor,
    factorTo: to.factor,
    steps: [
      { title: 'Convert to base unit', detail: `${formatGeneral(v, 10)} ${from.unit} = ${formatGeneral(base, 10)} ${DIMENSION_META[dimension].baseUnit}` },
      { title: 'Convert to target unit', detail: `${formatGeneral(base, 10)} ${DIMENSION_META[dimension].baseUnit} = ${text} ${to.unit}` },
    ],
  };
}

export function convertPressure(value, fromUnit, toUnit, options = {}) {
  return run('convertPressure', () => convertDimension(value, fromUnit, toUnit, 'pressure', options));
}

export function convertVolume(value, fromUnit, toUnit, options = {}) {
  return run('convertVolume', () => convertDimension(value, fromUnit, toUnit, 'volume', options));
}

export function convertMass(value, fromUnit, toUnit, options = {}) {
  return run('convertMass', () => convertDimension(value, fromUnit, toUnit, 'mass', options));
}

export function convertAmount(value, fromUnit, toUnit, options = {}) {
  return run('convertAmount', () => convertDimension(value, fromUnit, toUnit, 'amount', options));
}

export function convertMolarMass(value, fromUnit, toUnit, options = {}) {
  return run('convertMolarMass', () => convertDimension(value, fromUnit, toUnit, 'molarMass', options));
}

export function convertDensity(value, fromUnit, toUnit, options = {}) {
  return run('convertDensity', () => convertDimension(value, fromUnit, toUnit, 'density', options));
}

export function convertSpeed(value, fromUnit, toUnit, options = {}) {
  return run('convertSpeed', () => convertDimension(value, fromUnit, toUnit, 'speed', options));
}

export function convertTemperature(value, fromUnit, toUnit, options = {}) {
  return run('convertTemperature', () => {
    const v = toNumber(value, 'value');
    const from = normalizeTemperatureUnit(fromUnit);
    const to = normalizeTemperatureUnit(toUnit);
    const kelvin = toKelvin(v, from);
    if (kelvin < -1e-12) {
      fail('BELOW_ABSOLUTE_ZERO', `Temperature ${formatGeneral(v, 10)} ${from} is below absolute zero.`);
    }
    const result = fromKelvin(kelvin, to);
    const sigFigs = options.sigFigs;
    const text = sigFigs === undefined ? formatGeneral(result, 10) : formatSigFigs(result, sigFigs);
    return {
      value: result,
      unit: to,
      formatted: `${text} ${to}`,
      dimension: 'temperature',
      si: { value: kelvin, unit: 'K' },
      steps: [
        { title: 'Convert to kelvin', detail: `${formatGeneral(v, 10)} ${from} = ${formatGeneral(kelvin, 10)} K` },
        { title: 'Convert to target unit', detail: `${formatGeneral(kelvin, 10)} K = ${text} ${to}` },
      ],
    };
  });
}

/** Convert between any two units of the same dimension, detecting the dimension. */
export function convertUnit(value, fromUnit, toUnit, options = {}) {
  return run('convertUnit', () => {
    const fromText = String(fromUnit ?? '').trim();
    const toText = String(toUnit ?? '').trim();
    const fromNorm = normalizeTemperatureUnitSafe(fromText);
    const toNorm = normalizeTemperatureUnitSafe(toText);
    if (fromNorm && toNorm) {
      return convertTemperature(value, fromText, toText, options);
    }
    if (fromNorm || toNorm) {
      const otherText = fromNorm ? toText : fromText;
      const other = resolveAnyDimension(otherText);
      if (other) {
        fail('DIMENSION_MISMATCH', `Cannot convert temperature (${fromNorm ? fromText : toText}) to ${other.dimension} (${otherText}).`);
      }
      fail('UNKNOWN_UNIT', `Unknown unit: ${otherText}.`);
    }
    const from = resolveAnyDimension(fromText);
    const to = resolveAnyDimension(toText);
    if (!from && !to) fail('UNKNOWN_UNIT', `Unknown unit: ${fromText} or ${toText}.`);
    if (!from) fail('UNKNOWN_UNIT', `Unknown unit: ${fromText}.`);
    if (!to) fail('UNKNOWN_UNIT', `Unknown unit: ${toText}.`);
    if (from.dimension !== to.dimension) {
      fail('DIMENSION_MISMATCH', `Cannot convert ${from.dimension} (${fromText}) to ${to.dimension} (${toText}).`);
    }
    return convertDimension(value, fromText, toText, from.dimension, options);
  });
}

function normalizeTemperatureUnitSafe(unit) {
  try {
    return normalizeTemperatureUnit(unit);
  } catch (error) {
    return null;
  }
}

function resolveAnyDimension(unitText) {
  for (const dimension of Object.keys(DIMENSION_META)) {
    try {
      const resolved = resolveUnit(unitText, dimension);
      return { dimension, unit: resolved.unit, factor: resolved.factor };
    } catch (error) { /* try next dimension */ }
  }
  return null;
}

export function gasConstant(unit = 'J/(mol*K)') {
  return run('gasConstant', () => {
    const raw = String(unit).trim();
    const key = Object.keys(GAS_CONSTANTS).find((candidate) => candidate === raw)
      ?? Object.keys(GAS_CONSTANTS).find((candidate) => normalizeUnitText(candidate) === normalizeUnitText(raw));
    if (!key) {
      fail('UNKNOWN_UNIT', `Unknown gas-constant unit: ${unit}. Known units: ${Object.keys(GAS_CONSTANTS).join(', ')}.`);
    }
    const value = GAS_CONSTANTS[key];
    return {
      value,
      unit: key,
      formatted: `${formatGeneral(value, 12)} ${key}`,
      steps: [
        { title: 'Molar gas constant', detail: 'R = N_A * k_B = 8.31446261815324 J/(mol*K) (CODATA 2022, exact)' },
        { title: 'Convert', detail: `R = ${formatGeneral(value, 12)} ${key}` },
      ],
    };
  });
}

// ---------------------------------------------------------------------------
// Input helpers
// ---------------------------------------------------------------------------

function readQuantity(args, key, defaultUnit) {
  const raw = args[key];
  if (isMissing(raw)) return null;
  const unitFromArgs = args[`${key}Unit`] ?? (args.units && typeof args.units === 'object' ? args.units[key] : undefined);
  if (typeof raw === 'object' && !Array.isArray(raw)) {
    if (isMissing(raw.value)) fail('MISSING_INPUT', `Quantity ${key} needs a value.`);
    const value = toNumber(raw.value, key);
    const unit = raw.unit ?? unitFromArgs ?? defaultUnit;
    return { value, unit: String(unit) };
  }
  const value = toNumber(raw, key);
  const unit = unitFromArgs ?? defaultUnit;
  return { value, unit: String(unit) };
}

function unitFor(args, key, defaultUnit) {
  return String(args[`${key}Unit`] ?? (args.units && typeof args.units === 'object' ? args.units[key] : undefined) ?? defaultUnit);
}

function requireQuantity(quantity, field) {
  if (quantity === null) fail('MISSING_INPUTS', `Missing required quantity: ${field}.`);
  return quantity;
}

function requirePositive(quantity, field) {
  requireQuantity(quantity, field);
  if (!(quantity.value > 0)) fail('NON_POSITIVE', `${field} must be greater than zero.`);
  return quantity;
}

function readTemperature(args, key = 'T') {
  return siQuantity(requireQuantity(readQuantity(args, key, 'K'), key), 'temperature', key);
}

function siQuantity(quantity, dimension, field) {
  if (dimension === 'temperature') {
    const kelvin = toKelvin(quantity.value, quantity.unit);
    if (kelvin <= 0) fail('TEMPERATURE_RANGE', `${field} must be above absolute zero (0 K).`);
    return kelvin;
  }
  const resolved = resolveUnit(quantity.unit, dimension);
  return quantity.value * resolved.factor;
}

function makeSteps(items) {
  return items
    .filter((item) => item && item.detail !== undefined)
    .map((item) => ({ title: item.title, detail: String(item.detail) }));
}

function parseSigFigs(args) {
  const sigFigs = args.sigFigs === undefined ? 4 : args.sigFigs;
  if (!Number.isInteger(sigFigs) || sigFigs < 1 || sigFigs > 15) {
    fail('INVALID_SIG_FIGS', 'sigFigs must be an integer from 1 to 15.');
  }
  return sigFigs;
}

function toleranceOf(args) {
  const tol = args.tolerance === undefined ? 1e-6 : toNumber(args.tolerance, 'tolerance');
  if (!(tol > 0)) fail('INVALID_TOLERANCE', 'tolerance must be greater than zero.');
  return tol;
}

// ---------------------------------------------------------------------------
// Ideal gas law
// ---------------------------------------------------------------------------

const IDEAL_DEFAULT_UNITS = Object.freeze({ P: 'Pa', V: 'm^3', n: 'mol', T: 'K' });
const IDEAL_SI_UNITS = Object.freeze({ P: 'Pa', V: 'm^3', n: 'mol', T: 'K' });
const IDEAL_DIMENSIONS = Object.freeze({ P: 'pressure', V: 'volume', n: 'amount', T: 'temperature' });

export function idealGasLaw(args = {}) {
  return run('idealGasLaw', () => {
    const input = args && typeof args === 'object' ? args : {};
    const sigFigs = parseSigFigs(input);
    const tolerance = toleranceOf(input);
    const quantities = {};
    const missing = [];
    for (const key of ['P', 'V', 'n', 'T']) {
      const quantity = readQuantity(input, key, IDEAL_DEFAULT_UNITS[key]);
      if (quantity === null) missing.push(key);
      else quantities[key] = quantity;
    }
    let unknown = input.solveFor === undefined || input.solveFor === null ? null : String(input.solveFor);
    if (unknown !== null) {
      if (!['P', 'V', 'n', 'T'].includes(unknown)) {
        fail('INVALID_SOLVE_FOR', `solveFor must be one of P, V, n, T (got ${unknown}).`);
      }
      if (missing.length > 1 || (missing.length === 1 && missing[0] !== unknown)) {
        fail('MISSING_INPUTS', `Provide the three known quantities when solving for ${unknown}.`);
      }
      delete quantities[unknown];
    } else if (missing.length === 1) {
      unknown = missing[0];
    } else if (missing.length > 1) {
      fail('MISSING_INPUTS', `Missing quantities: ${missing.join(', ')}. Provide all but one of P, V, n, T.`);
    }

    // Convert supplied quantities to SI.
    const si = {};
    for (const key of Object.keys(quantities)) {
      const q = quantities[key];
      if (key === 'T') {
        si[key] = siQuantity(q, IDEAL_DIMENSIONS[key], key);
        continue;
      }
      if (key === 'n' && q.value < 0) fail('NON_POSITIVE', 'n must not be negative.');
      if (key !== 'n' && !(q.value > 0)) fail('NON_POSITIVE', `${key} must be greater than zero.`);
      si[key] = siQuantity(q, IDEAL_DIMENSIONS[key], key);
    }

    const R = GAS_CONSTANT;
    const formulaText = 'P*V = n*R*T';
    const rearranged = {
      P: 'P = n*R*T / V',
      V: 'V = n*R*T / P',
      n: 'n = P*V / (R*T)',
      T: 'T = P*V / (n*R)',
    };
    const outputUnit = unitFor(input, unknown, IDEAL_DEFAULT_UNITS[unknown]);

    if (unknown === null) {
      // All four supplied: consistency check.
      const impliedP = si.n * R * si.T / si.V;
      const residual = (si.P - impliedP) / impliedP;
      const consistent = Math.abs(residual) <= tolerance;
      const details = {
        mode: 'check',
        consistent,
        residual,
        implied: { P: impliedP, unit: 'Pa' },
        si,
        tolerance,
      };
      if (!consistent) {
        fail('INCONSISTENT', `The four quantities do not satisfy PV = nRT (relative residual ${formatGeneral(residual, 6)}).`, details);
      }
      const sig = parseSigFigs(input);
      return {
        ...details,
        quantity: null,
        value: residual,
        unit: '1',
        formatted: `consistent (relative residual ${formatGeneral(residual, 3)})`,
        display: formatGeneral(residual, 3),
        sigFigs: sig,
        formula: formulaText,
        rearranged: 'P*V = n*R*T',
        inputs: { ...quantities },
        steps: makeSteps([
          { title: 'Ideal gas law', detail: formulaText },
          { title: 'Check', detail: `P_ideal = n*R*T / V = ${formatGeneral(impliedP, 12)} Pa` },
          { title: 'Compare', detail: `Relative residual = (P - P_ideal) / P_ideal = ${formatGeneral(residual, 6)} (tolerance ${formatGeneral(tolerance, 3)})` },
          { title: 'Result', detail: 'The supplied values satisfy PV = nRT.' },
        ]),
      };
    }

    delete si[unknown];
    if (unknown === 'P') {
      si.P = si.n * R * si.T / si.V;
    } else if (unknown === 'V') {
      si.V = si.n * R * si.T / si.P;
    } else if (unknown === 'n') {
      si.n = si.P * si.V / (R * si.T);
    } else {
      si.T = si.P * si.V / (si.n * R);
    }
    if (!Number.isFinite(si[unknown]) || !(si[unknown] > 0)) {
      fail('NON_PHYSICAL_RESULT', `The solved ${unknown} is not a positive finite number.`);
    }
    const siValue = si[unknown];
    const resolvedOut = unknown === 'T'
      ? { unit: normalizeTemperatureUnit(outputUnit), factor: 1 }
      : resolveUnit(outputUnit, IDEAL_DIMENSIONS[unknown]);
    const value = unknown === 'T' ? fromKelvin(siValue, outputUnit) : siValue / resolvedOut.factor;
    const unitLabel = unknown === 'T' ? normalizeTemperatureUnit(outputUnit) : resolvedOut.unit;
    const disp = display(value, unitLabel, sigFigs);

    const substitution = {
      P: `P = (${formatGeneral(si.n, 9)} mol) * (${formatGeneral(R, 10)} J/(mol*K)) * (${formatGeneral(si.T, 9)} K) / (${formatGeneral(si.V, 9)} m^3)`,
      V: `V = (${formatGeneral(si.n, 9)} mol) * (${formatGeneral(R, 10)} J/(mol*K)) * (${formatGeneral(si.T, 9)} K) / (${formatGeneral(si.P, 9)} Pa)`,
      n: `n = (${formatGeneral(si.P, 9)} Pa) * (${formatGeneral(si.V, 9)} m^3) / ((${formatGeneral(R, 10)} J/(mol*K)) * (${formatGeneral(si.T, 9)} K))`,
      T: `T = (${formatGeneral(si.P, 9)} Pa) * (${formatGeneral(si.V, 9)} m^3) / ((${formatGeneral(si.n, 9)} mol) * (${formatGeneral(R, 10)} J/(mol*K)))`,
    }[unknown];
    const siLabel = IDEAL_SI_UNITS[unknown];
    const resultText = `${formatGeneral(siValue, 9)} ${siLabel}`;
    const convertedText = unitLabel === siLabel ? '' : ` = ${formatGeneral(value, 9)} ${unitLabel}`;

    return {
      mode: 'solve',
      quantity: unknown,
      value,
      unit: unitLabel,
      rounded: disp.rounded,
      formatted: disp.formatted,
      display: disp.display,
      sigFigs,
      formula: formulaText,
      rearranged: rearranged[unknown],
      si,
      inputs: { ...quantities },
      steps: makeSteps([
        { title: 'Ideal gas law', detail: formulaText },
        { title: `Solve for ${unknown}`, detail: rearranged[unknown] },
        { title: 'Substitute SI values', detail: substitution },
        { title: 'Result', detail: `${unknown} = ${resultText}${convertedText} = ${disp.formatted}` },
      ]),
    };
  });
}

// ---------------------------------------------------------------------------
// Combined gas law and the simple gas laws
// ---------------------------------------------------------------------------

const COMBINED_KEYS = ['P1', 'V1', 'T1', 'P2', 'V2', 'T2'];
const COMBINED_BASE = Object.freeze({ P: 'Pa', V: 'm^3', T: 'K' });

function combinedKeyInfo(key) {
  const base = key[0];
  if (base === 'P') return { dimension: 'pressure', defaultUnit: 'Pa' };
  if (base === 'V') return { dimension: 'volume', defaultUnit: 'm^3' };
  return { dimension: 'temperature', defaultUnit: 'K' };
}

export function combinedGasLaw(args = {}) {
  return run('combinedGasLaw', () => {
    const input = args && typeof args === 'object' ? args : {};
    const sigFigs = parseSigFigs(input);
    const tolerance = toleranceOf(input);
    const quantities = {};
    const missing = [];
    for (const key of COMBINED_KEYS) {
      const quantity = readQuantity(input, key, COMBINED_BASE[key[0]]);
      if (quantity === null) missing.push(key);
      else quantities[key] = quantity;
    }
    let unknown = input.solveFor === undefined || input.solveFor === null ? null : String(input.solveFor);
    if (unknown !== null) {
      if (!COMBINED_KEYS.includes(unknown)) {
        fail('INVALID_SOLVE_FOR', `solveFor must be one of ${COMBINED_KEYS.join(', ')} (got ${unknown}).`);
      }
      if (missing.length > 1 || (missing.length === 1 && missing[0] !== unknown)) {
        fail('MISSING_INPUTS', `Provide the five known quantities when solving for ${unknown}.`);
      }
      delete quantities[unknown];
    } else if (missing.length === 1) {
      unknown = missing[0];
    } else if (missing.length > 1) {
      fail('MISSING_INPUTS', `Missing quantities: ${missing.join(', ')}. Provide all but one of ${COMBINED_KEYS.join(', ')}.`);
    }

    const si = {};
    for (const key of Object.keys(quantities)) {
      const info = combinedKeyInfo(key);
      const q = quantities[key];
      if (info.dimension !== 'temperature' && !(q.value > 0)) {
        fail('NON_POSITIVE', `${key} must be greater than zero.`);
      }
      si[key] = siQuantity(q, info.dimension, key);
    }
    if (unknown === null) {
      const lhs = si.P1 * si.V1 / si.T1;
      const rhs = si.P2 * si.V2 / si.T2;
      const residual = (lhs - rhs) / rhs;
      const consistent = Math.abs(residual) <= tolerance;
      const details = {
        mode: 'check',
        consistent,
        residual,
        si,
        tolerance,
      };
      if (!consistent) {
        fail('INCONSISTENT', `The two states do not satisfy P1*V1/T1 = P2*V2/T2 (relative residual ${formatGeneral(residual, 6)}).`, details);
      }
      return {
        ...details,
        quantity: null,
        value: residual,
        unit: '1',
        formatted: `consistent (relative residual ${formatGeneral(residual, 3)})`,
        display: formatGeneral(residual, 3),
        sigFigs,
        formula: 'P1*V1/T1 = P2*V2/T2',
        rearranged: 'P1*V1/T1 = P2*V2/T2',
        inputs: { ...quantities },
        steps: makeSteps([
          { title: 'Combined gas law', detail: 'P1*V1/T1 = P2*V2/T2' },
          { title: 'Compare states', detail: `P1*V1/T1 = ${formatGeneral(lhs, 12)} J/K and P2*V2/T2 = ${formatGeneral(rhs, 12)} J/K` },
          { title: 'Result', detail: 'The supplied values satisfy the combined gas law.' },
        ]),
      };
    }

    delete si[unknown];
    const rearranged = {
      P1: 'P1 = P2*V2*T1 / (V1*T2)',
      V1: 'V1 = P2*V2*T1 / (P1*T2)',
      T1: 'T1 = P1*V1*T2 / (P2*V2)',
      P2: 'P2 = P1*V1*T2 / (T1*V2)',
      V2: 'V2 = P1*V1*T2 / (T1*P2)',
      T2: 'T2 = P2*V2*T1 / (P1*V1)',
    };
    if (unknown === 'P1') si.P1 = si.P2 * si.V2 * si.T1 / (si.V1 * si.T2);
    else if (unknown === 'V1') si.V1 = si.P2 * si.V2 * si.T1 / (si.P1 * si.T2);
    else if (unknown === 'T1') si.T1 = si.P1 * si.V1 * si.T2 / (si.P2 * si.V2);
    else if (unknown === 'P2') si.P2 = si.P1 * si.V1 * si.T2 / (si.T1 * si.V2);
    else if (unknown === 'V2') si.V2 = si.P1 * si.V1 * si.T2 / (si.T1 * si.P2);
    else si.T2 = si.P2 * si.V2 * si.T1 / (si.P1 * si.V1);
    if (!Number.isFinite(si[unknown]) || !(si[unknown] > 0)) {
      fail('NON_PHYSICAL_RESULT', `The solved ${unknown} is not a positive finite number.`);
    }

    const info = combinedKeyInfo(unknown);
    const outputUnit = unitFor(input, unknown, info.defaultUnit);
    const siValue = si[unknown];
    let value;
    let unitLabel;
    if (info.dimension === 'temperature') {
      unitLabel = normalizeTemperatureUnit(outputUnit);
      value = fromKelvin(siValue, unitLabel);
    } else {
      const resolvedOut = resolveUnit(outputUnit, info.dimension);
      unitLabel = resolvedOut.unit;
      value = siValue / resolvedOut.factor;
    }
    const disp = display(value, unitLabel, sigFigs);
    const siLabel = COMBINED_BASE[unknown[0]];
    const convertedText = unitLabel === siLabel ? '' : ` = ${formatGeneral(value, 9)} ${unitLabel}`;
    return {
      mode: 'solve',
      quantity: unknown,
      value,
      unit: unitLabel,
      rounded: disp.rounded,
      formatted: disp.formatted,
      display: disp.display,
      sigFigs,
      formula: 'P1*V1/T1 = P2*V2/T2',
      rearranged: rearranged[unknown],
      si,
      inputs: { ...quantities },
      steps: makeSteps([
        { title: 'Combined gas law', detail: 'P1*V1/T1 = P2*V2/T2 (amount fixed)' },
        { title: `Solve for ${unknown}`, detail: rearranged[unknown] },
        { title: 'Substitute SI values', detail: `${unknown} = ${formatGeneral(siValue, 9)} ${siLabel}` },
        { title: 'Result', detail: `${unknown} = ${formatGeneral(siValue, 9)} ${siLabel}${convertedText} = ${disp.formatted}` },
      ]),
    };
  });
}

function ratioLaw(kind, args, config) {
  return run(kind, () => {
    const input = args && typeof args === 'object' ? args : {};
    const sigFigs = parseSigFigs(input);
    const tolerance = toleranceOf(input);
    const { xKey, yKey, xDimension, yDimension, xDefault, yDefault, exponent, equation, name } = config;
    const keys = [`${xKey}1`, `${yKey}1`, `${xKey}2`, `${yKey}2`];
    const defaults = { [xKey]: xDefault, [yKey]: yDefault };
    const dims = { [xKey]: xDimension, [yKey]: yDimension };
    const quantities = {};
    const missing = [];
    for (const key of keys) {
      const base = key[0];
      const quantity = readQuantity(input, key, defaults[base]);
      if (quantity === null) missing.push(key);
      else quantities[key] = quantity;
    }
    let unknown = input.solveFor === undefined || input.solveFor === null ? null : String(input.solveFor);
    if (unknown !== null) {
      if (!keys.includes(unknown)) fail('INVALID_SOLVE_FOR', `solveFor must be one of ${keys.join(', ')} (got ${unknown}).`);
      if (missing.length > 1 || (missing.length === 1 && missing[0] !== unknown)) {
        fail('MISSING_INPUTS', `Provide the three known quantities when solving for ${unknown}.`);
      }
      delete quantities[unknown];
    } else if (missing.length === 1) {
      unknown = missing[0];
    } else if (missing.length > 1) {
      fail('MISSING_INPUTS', `Missing quantities: ${missing.join(', ')}. Provide all but one of ${keys.join(', ')}.`);
    }

    const si = {};
    for (const key of Object.keys(quantities)) {
      const base = key[0];
      const q = quantities[key];
      if (dims[base] !== 'temperature' && !(q.value > 0)) {
        fail('NON_POSITIVE', `${key} must be greater than zero.`);
      }
      si[key] = siQuantity(q, dims[base], key);
    }

    const x1 = `${xKey}1`;
    const x2 = `${xKey}2`;
    const y1 = `${yKey}1`;
    const y2 = `${yKey}2`;

    if (unknown === null) {
      const lhs = si[x1] * Math.pow(si[y1], exponent);
      const rhs = si[x2] * Math.pow(si[y2], exponent);
      const residual = (lhs - rhs) / rhs;
      const consistent = Math.abs(residual) <= tolerance;
      const details = { mode: 'check', consistent, residual, si, tolerance };
      if (!consistent) {
        fail('INCONSISTENT', `The two states do not satisfy ${equation} (relative residual ${formatGeneral(residual, 6)}).`, details);
      }
      return {
        ...details,
        quantity: null,
        value: residual,
        unit: '1',
        formatted: `consistent (relative residual ${formatGeneral(residual, 3)})`,
        display: formatGeneral(residual, 3),
        sigFigs,
        formula: equation,
        rearranged: equation,
        inputs: { ...quantities },
        steps: makeSteps([
          { title: name, detail: equation },
          { title: 'Compare states', detail: `Relative residual = ${formatGeneral(residual, 6)}` },
          { title: 'Result', detail: `The supplied values satisfy ${name}.` },
        ]),
      };
    }

    delete si[unknown];
    const rearrangedMap = {
      [x2]: exponent === 1 ? `${x2} = ${x1}*${y1}/${y2}` : `${x2} = ${x1}*${y2}/${y1}`,
      [x1]: exponent === 1 ? `${x1} = ${x2}*${y2}/${y1}` : `${x1} = ${x2}*${y1}/${y2}`,
      [y2]: exponent === 1 ? `${y2} = ${y1}*${x1}/${x2}` : `${y2} = ${y1}*${x2}/${x1}`,
      [y1]: exponent === 1 ? `${y1} = ${y2}*${x2}/${x1}` : `${y1} = ${y2}*${x1}/${x2}`,
    };
    if (unknown === x2) si[x2] = si[x1] * Math.pow(si[y1] / si[y2], exponent);
    else if (unknown === x1) si[x1] = si[x2] * Math.pow(si[y2] / si[y1], exponent);
    else if (unknown === y2) si[y2] = si[y1] * Math.pow(si[x1] / si[x2], 1 / exponent);
    else si[y1] = si[y2] * Math.pow(si[x2] / si[x1], 1 / exponent);
    if (!Number.isFinite(si[unknown]) || !(si[unknown] > 0)) {
      fail('NON_PHYSICAL_RESULT', `The solved ${unknown} is not a positive finite number.`);
    }

    const base = unknown[0];
    const outputUnit = unitFor(input, unknown, defaults[base]);
    let value;
    let unitLabel;
    if (dims[base] === 'temperature') {
      unitLabel = normalizeTemperatureUnit(outputUnit);
      value = fromKelvin(si[unknown], unitLabel);
    } else {
      const resolvedOut = resolveUnit(outputUnit, dims[base]);
      unitLabel = resolvedOut.unit;
      value = si[unknown] / resolvedOut.factor;
    }
    const disp = display(value, unitLabel, sigFigs);
    const siUnit = dims[base] === 'temperature' ? 'K' : DIMENSION_META[dims[base]].baseUnit;
    const convertedText = unitLabel === siUnit ? '' : ` = ${formatGeneral(value, 9)} ${unitLabel}`;
    return {
      mode: 'solve',
      quantity: unknown,
      value,
      unit: unitLabel,
      rounded: disp.rounded,
      formatted: disp.formatted,
      display: disp.display,
      sigFigs,
      formula: equation,
      rearranged: rearrangedMap[unknown],
      si,
      inputs: { ...quantities },
      steps: makeSteps([
        { title: name, detail: equation },
        { title: `Solve for ${unknown}`, detail: rearrangedMap[unknown] },
        { title: 'Substitute SI values', detail: `${unknown} = ${formatGeneral(si[unknown], 9)} ${siUnit}` },
        { title: 'Result', detail: `${unknown} = ${formatGeneral(si[unknown], 9)} ${siUnit}${convertedText} = ${disp.formatted}` },
      ]),
    };
  });
}

export function boylesLaw(args = {}) {
  return ratioLaw('boylesLaw', args, {
    xKey: 'P', yKey: 'V', xDimension: 'pressure', yDimension: 'volume',
    xDefault: 'Pa', yDefault: 'm^3', exponent: 1,
    equation: 'P1*V1 = P2*V2', name: "Boyle's law (constant T and n)",
  });
}

export function charlesLaw(args = {}) {
  return ratioLaw('charlesLaw', args, {
    xKey: 'V', yKey: 'T', xDimension: 'volume', yDimension: 'temperature',
    xDefault: 'm^3', yDefault: 'K', exponent: -1,
    equation: 'V1/T1 = V2/T2', name: "Charles's law (constant P and n)",
  });
}

export function gayLussacLaw(args = {}) {
  return ratioLaw('gayLussacLaw', args, {
    xKey: 'P', yKey: 'T', xDimension: 'pressure', yDimension: 'temperature',
    xDefault: 'Pa', yDefault: 'K', exponent: -1,
    equation: 'P1/T1 = P2/T2', name: "Gay-Lussac's law (constant V and n)",
  });
}

export function avogadroLaw(args = {}) {
  return ratioLaw('avogadroLaw', args, {
    xKey: 'V', yKey: 'n', xDimension: 'volume', yDimension: 'amount',
    xDefault: 'm^3', yDefault: 'mol', exponent: -1,
    equation: 'V1/n1 = V2/n2', name: "Avogadro's law (constant P and T)",
  });
}

// ---------------------------------------------------------------------------
// Dalton's law of partial pressures
// ---------------------------------------------------------------------------

export function daltonsLaw(args = {}) {
  return run('daltonsLaw', () => {
    const input = args && typeof args === 'object' ? args : {};
    const sigFigs = parseSigFigs(input);
    const tolerance = toleranceOf(input);
    const gases = input.gases;
    if (!Array.isArray(gases) || gases.length === 0) {
      fail('MISSING_INPUTS', 'gases must be a non-empty array of gas entries.');
    }
    const pUnitInput = input.PUnit ?? input.PtotalUnit ?? (input.units && input.units.P) ?? 'Pa';
    const pUnit = resolveUnit(pUnitInput, 'pressure');
    const R = GAS_CONSTANT;
    const entries = gases.map((gas, index) => {
      if (!gas || typeof gas !== 'object') fail('INVALID_INPUT', `gases[${index}] must be an object.`);
      return {
        name: gas.name ?? gas.formula ?? `Gas ${index + 1}`,
        n: isMissing(gas.n) ? null : toNumber(gas.n, `gases[${index}].n`),
        x: isMissing(gas.x) ? null : toNumber(gas.x, `gases[${index}].x`),
        P: isMissing(gas.P) ? null : toNumber(gas.P, `gases[${index}].P`),
      };
    });

    const hasN = entries.some((g) => g.n !== null);
    const hasX = entries.some((g) => g.x !== null);
    const hasP = entries.some((g) => g.P !== null);
    const modes = [hasN, hasX, hasP].filter(Boolean).length;
    if (modes === 0) fail('MISSING_INPUTS', 'Each gas needs an amount n, a mole fraction x, or a partial pressure P.');
    if (modes > 1) fail('MIXED_INPUTS', 'Use only one of n, x, or P across the gas entries.');

    const Tq = readQuantity(input, 'T', 'K');
    const Vq = readQuantity(input, 'V', 'm^3');
    const readPtotal = () => {
      const raw = input.Ptotal;
      if (isMissing(raw)) return null;
      const unitFromArgs = input.PtotalUnit ?? input.PUnit
        ?? (input.units && (input.units.Ptotal ?? input.units.P)) ?? 'Pa';
      if (typeof raw === 'object' && !Array.isArray(raw)) {
        if (isMissing(raw.value)) fail('MISSING_INPUT', 'Quantity Ptotal needs a value.');
        return { value: toNumber(raw.value, 'Ptotal'), unit: String(raw.unit ?? unitFromArgs) };
      }
      return { value: toNumber(raw, 'Ptotal'), unit: String(unitFromArgs) };
    };
    const Ptotalq = readPtotal();
    const nUnit = input.nUnit ?? (input.units && input.units.n) ?? 'mol';
    const amountFactor = resolveUnit(nUnit, 'amount').factor;

    let mode;
    let totalMoles = null;
    let totalPressurePa = null;
    let partialPa = [];
    let fractions = [];

    if (hasN) {
      if (entries.some((g) => g.n === null)) fail('MIXED_INPUTS', 'All gas entries must provide n when amounts are used.');
      if (entries.some((g) => !(g.n >= 0))) fail('NON_POSITIVE', 'Gas amounts n must not be negative.');
      const moles = entries.map((g) => g.n * amountFactor);
      totalMoles = moles.reduce((a, b) => a + b, 0);
      if (!(totalMoles > 0)) fail('NON_POSITIVE', 'The total amount of gas must be greater than zero.');
      fractions = moles.map((m) => m / totalMoles);
      if (Tq && Vq) {
        const T = siQuantity(Tq, 'temperature', 'T');
        const V = siQuantity(Vq, 'volume', 'V');
        if (!(V > 0)) fail('NON_POSITIVE', 'V must be greater than zero.');
        partialPa = moles.map((m) => m * R * T / V);
        totalPressurePa = partialPa.reduce((a, b) => a + b, 0);
        if (Ptotalq) {
          const given = siQuantity(Ptotalq, 'pressure', 'Ptotal');
          const residual = (given - totalPressurePa) / totalPressurePa;
          if (Math.abs(residual) > tolerance) {
            fail('INCONSISTENT', `Ptotal disagrees with the amounts, T and V (relative residual ${formatGeneral(residual, 6)}).`);
          }
        }
        mode = 'ideal';
      } else if (Ptotalq) {
        totalPressurePa = siQuantity(Ptotalq, 'pressure', 'Ptotal');
        if (!(totalPressurePa > 0)) fail('NON_POSITIVE', 'Ptotal must be greater than zero.');
        partialPa = fractions.map((x) => x * totalPressurePa);
        mode = 'moleFraction';
      } else {
        fail('MISSING_INPUTS', 'Provide T and V, or Ptotal, together with the gas amounts n.');
      }
    } else if (hasX) {
      if (entries.some((g) => g.x === null)) fail('MIXED_INPUTS', 'All gas entries must provide x when mole fractions are used.');
      if (entries.some((g) => !(g.x >= 0))) fail('NON_POSITIVE', 'Mole fractions must not be negative.');
      fractions = entries.map((g) => g.x);
      const sum = fractions.reduce((a, b) => a + b, 0);
      if (Math.abs(sum - 1) > 1e-6) {
        fail('MOLE_FRACTIONS_SUM', `Mole fractions must sum to 1 (got ${formatGeneral(sum, 9)}).`);
      }
      if (!Ptotalq) fail('MISSING_INPUTS', 'Ptotal is required when mole fractions x are supplied.');
      totalPressurePa = siQuantity(Ptotalq, 'pressure', 'Ptotal');
      if (!(totalPressurePa > 0)) fail('NON_POSITIVE', 'Ptotal must be greater than zero.');
      partialPa = fractions.map((x) => x * totalPressurePa);
      mode = 'moleFraction';
    } else {
      // Partial pressures.
      const missingP = entries.filter((g) => g.P === null).length;
      if (missingP > 1) fail('MISSING_INPUTS', 'At most one gas may omit its partial pressure P.');
      const factor = pUnit.factor;
      if (missingP === 1 && !Ptotalq) {
        fail('MISSING_INPUTS', 'Ptotal is required to find the missing partial pressure.');
      }
      if (Ptotalq) totalPressurePa = siQuantity(Ptotalq, 'pressure', 'Ptotal');
      partialPa = entries.map((g) => (g.P === null ? null : g.P * factor));
      const knownSum = partialPa.filter((p) => p !== null).reduce((a, b) => a + b, 0);
      if (missingP === 1) {
        const missingIndex = partialPa.indexOf(null);
        const remainder = totalPressurePa - knownSum;
        if (!(remainder > 0)) fail('NON_PHYSICAL_RESULT', 'The missing partial pressure is not positive; check Ptotal and the known partial pressures.');
        partialPa[missingIndex] = remainder;
      } else if (totalPressurePa === null) {
        totalPressurePa = knownSum;
        if (!(totalPressurePa > 0)) fail('NON_POSITIVE', 'The total pressure must be greater than zero.');
      } else {
        const residual = (knownSum - totalPressurePa) / totalPressurePa;
        if (Math.abs(residual) > tolerance) {
          fail('INCONSISTENT', `The partial pressures sum to ${formatGeneral(knownSum / pUnit.factor, 9)} ${pUnit.unit}, not ${formatGeneral(totalPressurePa / pUnit.factor, 9)} ${pUnit.unit}.`);
        }
        totalPressurePa = knownSum;
      }
      fractions = partialPa.map((p) => p / totalPressurePa);
      mode = 'partialPressure';
    }

    const outGases = entries.map((g, index) => {
      const pPa = partialPa[index];
      const pOut = pPa / pUnit.factor;
      const pDisplay = display(pOut, pUnit.unit, sigFigs);
      const item = {
        name: g.name,
        moleFraction: fractions[index],
        percent: fractions[index] * 100,
        partialPressure: pOut,
        unit: pUnit.unit,
        formatted: pDisplay.formatted,
      };
      if (totalMoles !== null) item.n = g.n;
      return item;
    });
    const totalOut = totalPressurePa / pUnit.factor;
    const totalDisplay = display(totalOut, pUnit.unit, sigFigs);
    const steps = [
      { title: "Dalton's law", detail: 'P_total = sum(P_i) and P_i = x_i * P_total' },
    ];
    if (mode === 'ideal') {
      steps.push({ title: 'Partial pressures', detail: 'P_i = n_i * R * T / V' });
      steps.push({
        title: 'Values',
        detail: entries.map((g, index) => `P(${g.name}) = ${formatGeneral(partialPa[index] / pUnit.factor, 9)} ${pUnit.unit}`).join('; '),
      });
    } else if (mode === 'moleFraction') {
      steps.push({ title: 'Mole fractions', detail: entries.map((g, index) => `x(${g.name}) = ${formatGeneral(fractions[index], 9)}`).join('; ') });
      steps.push({ title: 'Partial pressures', detail: 'P_i = x_i * P_total' });
    } else {
      steps.push({ title: 'Mole fractions', detail: 'x_i = P_i / P_total' });
    }
    steps.push({ title: 'Result', detail: `P_total = ${totalDisplay.formatted}` });

    return {
      mode,
      totalPressure: { value: totalOut, unit: pUnit.unit, formatted: totalDisplay.formatted },
      value: totalOut,
      unit: pUnit.unit,
      rounded: totalDisplay.rounded,
      formatted: totalDisplay.formatted,
      display: totalDisplay.display,
      sigFigs,
      totalMoles,
      gases: outGases,
      moleFractions: fractions,
      steps: makeSteps(steps),
    };
  });
}

// ---------------------------------------------------------------------------
// Density and molar mass
// ---------------------------------------------------------------------------

export function gasDensity(args = {}) {
  return run('gasDensity', () => {
    const input = args && typeof args === 'object' ? args : {};
    const sigFigs = parseSigFigs(input);
    const Pq = requirePositive(readQuantity(input, 'P', 'Pa'), 'P');
    const Mq = requirePositive(readQuantity(input, 'molarMass', 'g/mol'), 'molarMass');
    const P = siQuantity(Pq, 'pressure', 'P');
    const T = readTemperature(input);
    const M_gmol = Mq.value * resolveUnit(Mq.unit, 'molarMass').factor;
    if (!(M_gmol > 0)) fail('NON_POSITIVE', 'molarMass must be greater than zero.');
    const densityUnit = input.densityUnit ?? (input.units && input.units.density) ?? 'g/L';
    const outUnit = resolveUnit(densityUnit, 'density');
    const rhoKgM3 = P * (M_gmol / 1000) / (GAS_CONSTANT * T);
    if (!Number.isFinite(rhoKgM3)) fail('NON_PHYSICAL_RESULT', 'The density is not a finite number.');
    const rhoGL = rhoKgM3;
    const value = rhoGL / outUnit.factor;
    const disp = display(value, outUnit.unit, sigFigs);
    return {
      value,
      unit: outUnit.unit,
      rounded: disp.rounded,
      formatted: disp.formatted,
      display: disp.display,
      sigFigs,
      density: { value, unit: outUnit.unit, formatted: disp.formatted },
      molarMass: { value: M_gmol, unit: 'g/mol' },
      si: { densityKgM3: rhoKgM3, P, T, molarMassKgMol: M_gmol / 1000 },
      formula: 'rho = P*M / (R*T)',
      steps: makeSteps([
        { title: 'Ideal gas density', detail: 'rho = P*M / (R*T)' },
        { title: 'Substitute SI values', detail: `rho = (${formatGeneral(P, 9)} Pa) * (${formatGeneral(M_gmol / 1000, 9)} kg/mol) / ((${formatGeneral(GAS_CONSTANT, 10)} J/(mol*K)) * (${formatGeneral(T, 9)} K))` },
        { title: 'Result', detail: `rho = ${formatGeneral(rhoKgM3, 9)} kg/m^3 = ${disp.formatted}` },
      ]),
    };
  });
}

export function molarMassFromDensity(args = {}) {
  return run('molarMassFromDensity', () => {
    const input = args && typeof args === 'object' ? args : {};
    const sigFigs = parseSigFigs(input);
    const Pq = requirePositive(readQuantity(input, 'P', 'Pa'), 'P');
    const rhoq = requirePositive(readQuantity(input, 'density', 'g/L'), 'density');
    const P = siQuantity(Pq, 'pressure', 'P');
    const T = readTemperature(input);
    const rhoGL = rhoq.value * resolveUnit(rhoq.unit, 'density').factor;
    // rho (g/L = kg/m^3) * R * T / P gives kg/mol; multiply by 1000 for g/mol.
    const M_gmol = rhoGL * GAS_CONSTANT * T / P * 1000;
    if (!Number.isFinite(M_gmol)) fail('NON_PHYSICAL_RESULT', 'The molar mass is not a finite number.');
    const outputUnit = input.molarMassUnit ?? (input.units && input.units.molarMass) ?? 'g/mol';
    const outUnit = resolveUnit(outputUnit, 'molarMass');
    const value = M_gmol / outUnit.factor;
    const disp = display(value, outUnit.unit, sigFigs);
    return {
      value,
      unit: outUnit.unit,
      rounded: disp.rounded,
      formatted: disp.formatted,
      display: disp.display,
      sigFigs,
      molarMass: { value: M_gmol, unit: 'g/mol' },
      si: { molarMassKgMol: M_gmol / 1000, P, T, densityKgM3: rhoGL },
      formula: 'M = rho*R*T / P',
      steps: makeSteps([
        { title: 'Molar mass from density', detail: 'M = rho*R*T / P' },
        { title: 'Substitute SI values', detail: `M = (${formatGeneral(rhoGL, 9)} kg/m^3) * (${formatGeneral(GAS_CONSTANT, 10)} J/(mol*K)) * (${formatGeneral(T, 9)} K) / (${formatGeneral(P, 9)} Pa)` },
        { title: 'Result', detail: `M = ${formatGeneral(M_gmol, 9)} g/mol = ${disp.formatted}` },
      ]),
    };
  });
}

// ---------------------------------------------------------------------------
// Molar volume
// ---------------------------------------------------------------------------

export function molarVolume(args = {}) {
  return run('molarVolume', () => {
    const input = args && typeof args === 'object' ? args : {};
    const sigFigs = parseSigFigs(input);
    const Tq = readQuantity(input, 'T', 'K') ?? { value: 273.15, unit: 'K' };
    const Pq = readQuantity(input, 'P', 'Pa') ?? { value: 1, unit: 'atm' };
    const T = siQuantity(requireQuantity(Tq, 'T'), 'temperature', 'T');
    const P = siQuantity(requirePositive(Pq, 'pressure', 'P'), 'pressure', 'P');
    const vUnitInput = input.VUnit ?? (input.units && input.units.V) ?? 'L';
    const vUnit = resolveUnit(vUnitInput, 'volume');
    const vmM3 = GAS_CONSTANT * T / P;
    const value = vmM3 / vUnit.factor;
    const unitLabel = `${vUnit.unit}/mol`;
    const disp = display(value, unitLabel, sigFigs);
    return {
      value,
      unit: unitLabel,
      rounded: disp.rounded,
      formatted: disp.formatted,
      display: disp.display,
      sigFigs,
      molarVolume: { value, unit: unitLabel, formatted: disp.formatted },
      si: { molarVolumeM3: vmM3, T, P },
      formula: 'V_m = R*T / P',
      steps: makeSteps([
        { title: 'Molar volume', detail: 'V_m = R*T / P' },
        { title: 'Substitute SI values', detail: `V_m = (${formatGeneral(GAS_CONSTANT, 10)} J/(mol*K)) * (${formatGeneral(T, 9)} K) / (${formatGeneral(P, 9)} Pa)` },
        { title: 'Result', detail: `V_m = ${formatGeneral(vmM3 * 1000, 9)} L/mol = ${disp.formatted}` },
      ]),
    };
  });
}

export function molarVolumePreset(name = 'STP_ATM') {
  return run('molarVolumePreset', () => {
    const raw = String(name).trim().toUpperCase().replace(/[\s-]+/g, '_');
    const aliases = {
      STP: 'STP_ATM',
      STP_ATM: 'STP_ATM',
      NIST: 'STP_ATM',
      TRADITIONAL_STP: 'STP_ATM',
      STP_IUPAC: 'STP_IUPAC',
      STP_BAR: 'STP_IUPAC',
      IUPAC: 'STP_IUPAC',
      IUPAC_STP: 'STP_IUPAC',
      SATP: 'SATP',
      IUPAC_SATP: 'SATP',
    };
    const key = aliases[raw];
    if (!key || !STANDARD_CONDITIONS[key]) {
      fail('UNKNOWN_PRESET', `Unknown standard-condition preset: ${name}. Use STP_ATM, STP_IUPAC or SATP.`);
    }
    const preset = STANDARD_CONDITIONS[key];
    const value = preset.molarVolumeL;
    const text = formatSigFigs(value, 4);
    return {
      preset: key,
      label: preset.label,
      T: { value: preset.T, unit: preset.TUnit },
      P: { value: preset.P, unit: preset.PUnit },
      value,
      unit: 'L/mol',
      formatted: `${text} L/mol`,
      display: text,
      molarVolume: { value, unit: 'L/mol', formatted: `${text} L/mol` },
      definition: preset.label,
      steps: makeSteps([
        { title: 'Standard conditions', detail: preset.label },
        { title: 'Molar volume', detail: 'V_m = R*T / P' },
        { title: 'Result', detail: `V_m = ${formatGeneral(value, 9)} L/mol` },
      ]),
    };
  });
}

// ---------------------------------------------------------------------------
// Van der Waals equation
// ---------------------------------------------------------------------------

const VDW_R = GAS_CONSTANT / 100.0; // L*bar/(mol*K)

const VDW_A_FACTORS = Object.freeze({
  'L^2*bar/mol^2': 1.0,
  'L2*bar/mol2': 1.0,
  'L^2*atm/mol^2': 1.01325,
  'L2*atm/mol2': 1.01325,
  'Pa*m^6/mol^2': 10.0,
  'Pa*m6/mol2': 10.0,
});

const VDW_B_FACTORS = Object.freeze({
  'L/mol': 1.0,
  'mL/mol': 0.001,
  'cm^3/mol': 0.001,
  'cm3/mol': 0.001,
  'm^3/mol': 1000.0,
  'm3/mol': 1000.0,
});

function lookupVdwFactor(table, unit, field) {
  const raw = String(unit ?? '').trim();
  if (Object.prototype.hasOwnProperty.call(table, raw)) return table[raw];
  const normalized = normalizeUnitText(raw);
  for (const [key, factor] of Object.entries(table)) {
    if (normalizeUnitText(key) === normalized) return factor;
  }
  fail('UNKNOWN_UNIT', `Unknown ${field} unit: ${unit}.`);
}

export function vanDerWaalsConstants(gas) {
  return run('vanDerWaalsConstants', () => {
    if (isMissing(gas)) fail('MISSING_INPUT', 'A gas name or formula is required.');
    const key = VDW_NAMES.get(normalizeName(gas));
    if (!key) {
      fail('UNKNOWN_GAS', `No van der Waals constants are tabulated for ${gas}. Known gases: ${Object.keys(VAN_DER_WAALS).join(', ')}.`);
    }
    const entry = VAN_DER_WAALS[key];
    return {
      gas: key,
      name: entry.name,
      a: entry.a,
      b: entry.b,
      aUnit: VAN_DER_WAALS_UNITS.a,
      bUnit: VAN_DER_WAALS_UNITS.b,
      source: 'CRC Handbook of Chemistry and Physics, 53rd ed. (1972-1973)',
      formatted: `a = ${formatGeneral(entry.a, 9)} L^2*bar/mol^2, b = ${formatGeneral(entry.b, 9)} L/mol`,
      steps: makeSteps([
        { title: 'Van der Waals constants', detail: `${entry.name} (${key})` },
        { title: 'Values', detail: `a = ${formatGeneral(entry.a, 9)} L^2*bar/mol^2; b = ${formatGeneral(entry.b, 9)} L/mol` },
      ]),
    };
  });
}

function realRootsCubic(A, B, C, D) {
  // Real roots of A*x^3 + B*x^2 + C*x + D = 0, sorted ascending.
  const scaleA = Math.max(Math.abs(B), Math.abs(C), Math.abs(D), 1);
  if (Math.abs(A) <= 1e-300 * scaleA) {
    // Quadratic or linear.
    if (Math.abs(B) <= 1e-300) {
      if (Math.abs(C) <= 1e-300) return [];
      return [-D / C];
    }
    const disc = C * C - 4 * B * D;
    if (disc > 0) {
      const sq = Math.sqrt(disc);
      return [(-C - sq) / (2 * B), (-C + sq) / (2 * B)].sort((a, b) => a - b);
    }
    if (disc === 0) return [-C / (2 * B)];
    return [];
  }
  const b = B / A;
  const c = C / A;
  const d = D / A;
  const p = c - b * b / 3;
  const q = 2 * b * b * b / 27 - b * c / 3 + d;
  const disc = q * q / 4 + p * p * p / 27;
  const tol = 1e-12 * (Math.abs(q * q / 4) + Math.abs(p * p * p / 27) + 1e-300);
  let roots;
  if (disc > tol) {
    const sd = Math.sqrt(disc);
    const u = Math.cbrt(-q / 2 + sd);
    const v = Math.cbrt(-q / 2 - sd);
    roots = [u + v - b / 3];
  } else if (disc < -tol) {
    const m = 2 * Math.sqrt(-p / 3);
    const denom = Math.sqrt(-(p * p * p) / 27);
    let arg = denom === 0 ? 0 : (-q / 2) / denom;
    arg = Math.max(-1, Math.min(1, arg));
    const phi = Math.acos(arg);
    roots = [0, 1, 2].map((k) => m * Math.cos((phi + 2 * Math.PI * k) / 3) - b / 3);
  } else if (Math.abs(p) < 1e-300 && Math.abs(q) < 1e-300) {
    roots = [-b / 3];
  } else {
    const u = Math.cbrt(-q / 2);
    roots = [2 * u - b / 3, -u - b / 3];
  }
  // Newton refinement on the original polynomial.
  const refined = [];
  for (let x of roots) {
    for (let iter = 0; iter < 6; iter += 1) {
      const fx = ((A * x + B) * x + C) * x + D;
      const dfx = (3 * A * x + 2 * B) * x + C;
      if (Math.abs(dfx) < 1e-300) break;
      const step = fx / dfx;
      if (!Number.isFinite(step)) break;
      x -= step;
      if (Math.abs(step) <= 1e-14 * Math.max(1, Math.abs(x))) break;
    }
    refined.push(x);
  }
  refined.sort((a, b2) => a - b2);
  const unique = [];
  for (const root of refined) {
    if (unique.length === 0) {
      unique.push(root);
    } else {
      const last = unique[unique.length - 1];
      if (Math.abs(root - last) > 1e-9 * Math.max(1, Math.abs(last))) unique.push(root);
    }
  }
  return unique;
}

export function vanDerWaals(args = {}) {
  return run('vanDerWaals', () => {
    const input = args && typeof args === 'object' ? args : {};
    const sigFigs = parseSigFigs(input);
    const tolerance = toleranceOf(input);

    let a;
    let b;
    let gasKey = null;
    const hasA = !isMissing(input.a);
    const hasB = !isMissing(input.b);
    if (hasA !== hasB) fail('INCOMPLETE_CONSTANTS', 'Provide both a and b, or a gas name.');
    if (hasA && hasB) {
      const aFactor = lookupVdwFactor(VDW_A_FACTORS, input.aUnit ?? VAN_DER_WAALS_UNITS.a, 'a');
      const bFactor = lookupVdwFactor(VDW_B_FACTORS, input.bUnit ?? VAN_DER_WAALS_UNITS.b, 'b');
      a = toNumber(input.a, 'a') * aFactor;
      b = toNumber(input.b, 'b') * bFactor;
      if (a < 0) fail('NON_POSITIVE', 'a must not be negative.');
      if (!(b > 0)) fail('NON_POSITIVE', 'b must be greater than zero.');
    } else {
      if (isMissing(input.gas)) fail('MISSING_GAS_CONSTANTS', 'Provide a gas name or both van der Waals constants a and b.');
      gasKey = VDW_NAMES.get(normalizeName(input.gas));
      if (!gasKey) {
        fail('UNKNOWN_GAS', `No van der Waals constants are tabulated for ${input.gas}. Known gases: ${Object.keys(VAN_DER_WAALS).join(', ')}.`);
      }
      a = VAN_DER_WAALS[gasKey].a;
      b = VAN_DER_WAALS[gasKey].b;
    }

    const keys = ['P', 'V', 'n', 'T'];
    const defaults = { P: 'Pa', V: 'm^3', n: 'mol', T: 'K' };
    const quantities = {};
    const missing = [];
    for (const key of keys) {
      const quantity = readQuantity(input, key, defaults[key]);
      if (quantity === null) missing.push(key);
      else quantities[key] = quantity;
    }
    let unknown = input.solveFor === undefined || input.solveFor === null ? null : String(input.solveFor);
    if (unknown !== null) {
      if (!keys.includes(unknown)) fail('INVALID_SOLVE_FOR', `solveFor must be one of P, V, n, T (got ${unknown}).`);
      if (missing.length > 1 || (missing.length === 1 && missing[0] !== unknown)) {
        fail('MISSING_INPUTS', `Provide the three known quantities when solving for ${unknown}.`);
      }
      delete quantities[unknown];
    } else if (missing.length === 1) {
      unknown = missing[0];
    } else if (missing.length > 1) {
      fail('MISSING_INPUTS', `Missing quantities: ${missing.join(', ')}. Provide all but one of P, V, n, T.`);
    }

    // Internal units: bar, L, mol, K.
    const internal = {};
    for (const key of Object.keys(quantities)) {
      const q = quantities[key];
      if (key === 'P') internal.P = q.value * resolveUnit(q.unit, 'pressure').factor / 1e5;
      else if (key === 'V') internal.V = q.value * resolveUnit(q.unit, 'volume').factor * 1000;
      else if (key === 'n') internal.n = q.value * resolveUnit(q.unit, 'amount').factor;
      else internal.T = toKelvin(q.value, q.unit);
      if (key === 'T') {
        if (!(internal.T > 0)) fail('TEMPERATURE_RANGE', 'T must be above absolute zero (0 K).');
      } else if (!(internal[key] > 0)) {
        fail('NON_POSITIVE', `${key} must be greater than zero.`);
      }
    }
    if (unknown === null) {
      const lhs = (internal.P + a * internal.n * internal.n / (internal.V * internal.V)) * (internal.V - internal.n * b);
      const rhs = internal.n * VDW_R * internal.T;
      const residual = (lhs - rhs) / rhs;
      const consistent = Math.abs(residual) <= tolerance;
      const details = { mode: 'check', consistent, residual, internal, tolerance };
      if (!consistent) {
        fail('INCONSISTENT', `The supplied values do not satisfy the van der Waals equation (relative residual ${formatGeneral(residual, 6)}).`, details);
      }
      return {
        ...details,
        quantity: null,
        value: residual,
        unit: '1',
        formatted: `consistent (relative residual ${formatGeneral(residual, 3)})`,
        display: formatGeneral(residual, 3),
        sigFigs,
        formula: '(P + a*n^2/V^2)*(V - n*b) = n*R*T',
        rearranged: '(P + a*n^2/V^2)*(V - n*b) = n*R*T',
        constants: { gas: gasKey, a, b, aUnit: VAN_DER_WAALS_UNITS.a, bUnit: VAN_DER_WAALS_UNITS.b },
        inputs: { ...quantities },
        steps: makeSteps([
          { title: 'Van der Waals equation', detail: '(P + a*n^2/V^2)*(V - n*b) = n*R*T' },
          { title: 'Result', detail: `Relative residual = ${formatGeneral(residual, 6)}` },
        ]),
      };
    }

    const R = VDW_R;
    let roots = null;
    if (unknown === 'P') {
      if (!(internal.V > internal.n * b)) fail('NON_PHYSICAL_STATE', 'V must be greater than n*b.');
      internal.P = internal.n * R * internal.T / (internal.V - internal.n * b) - a * internal.n * internal.n / (internal.V * internal.V);
    } else if (unknown === 'T') {
      if (!(internal.V > internal.n * b)) fail('NON_PHYSICAL_STATE', 'V must be greater than n*b.');
      internal.T = (internal.P + a * internal.n * internal.n / (internal.V * internal.V)) * (internal.V - internal.n * b) / (internal.n * R);
    } else if (unknown === 'V') {
      const A3 = internal.P;
      const A2 = -(internal.P * internal.n * b + internal.n * R * internal.T);
      const A1 = a * internal.n * internal.n;
      const A0 = -a * internal.n * internal.n * internal.n * b;
      const all = realRootsCubic(A3, A2, A1, A0);
      roots = all.filter((root) => root > internal.n * b + 1e-12 * Math.max(1, internal.n * b));
      if (roots.length === 0) fail('NO_PHYSICAL_ROOT', 'No gas-phase volume root exists for these conditions.');
      internal.V = Math.max(...roots);
    } else {
      const A3 = a * b;
      const A2 = -a * internal.V;
      const A1 = internal.P * b * internal.V * internal.V + R * internal.T * internal.V * internal.V;
      const A0 = -internal.P * internal.V * internal.V * internal.V;
      const all = realRootsCubic(A3, A2, A1, A0);
      const limit = internal.V / b;
      roots = all.filter((root) => root > 0 && root < limit);
      if (roots.length === 0) fail('NO_PHYSICAL_ROOT', 'No gas-phase amount root exists for these conditions.');
      internal.n = Math.min(...roots);
    }
    if (!Number.isFinite(internal[unknown]) || !(internal[unknown] > 0)) {
      fail('NON_PHYSICAL_RESULT', `The solved ${unknown} is not a positive finite number.`);
    }

    const outputUnit = unitFor(input, unknown, defaults[unknown]);
    let value;
    let unitLabel;
    if (unknown === 'P') {
      const resolved = resolveUnit(outputUnit, 'pressure');
      unitLabel = resolved.unit;
      value = internal.P * 1e5 / resolved.factor;
    } else if (unknown === 'V') {
      const resolved = resolveUnit(outputUnit, 'volume');
      unitLabel = resolved.unit;
      value = internal.V / 1000 / resolved.factor;
    } else if (unknown === 'n') {
      const resolved = resolveUnit(outputUnit, 'amount');
      unitLabel = resolved.unit;
      value = internal.n / resolved.factor;
    } else {
      unitLabel = normalizeTemperatureUnit(outputUnit);
      value = fromKelvin(internal.T, unitLabel);
    }
    const disp = display(value, unitLabel, sigFigs);
    const rearranged = {
      P: 'P = n*R*T / (V - n*b) - a*n^2 / V^2',
      T: 'T = (P + a*n^2 / V^2) * (V - n*b) / (n*R)',
      V: 'Solve the cubic in V: P*V^3 - (P*n*b + n*R*T)*V^2 + a*n*V - a*n^2*b = 0 (largest root above n*b)',
      n: 'Solve the cubic in n: a*b*n^3 - a*V*n^2 + (P*b*V^2 + R*T*V^2)*n - P*V^3 = 0 (smallest positive root)',
    };
    const steps = [
      { title: 'Van der Waals equation', detail: '(P + a*n^2/V^2)*(V - n*b) = n*R*T' },
      { title: `Solve for ${unknown}`, detail: rearranged[unknown] },
      { title: 'Constants', detail: `a = ${formatGeneral(a, 9)} L^2*bar/mol^2; b = ${formatGeneral(b, 9)} L/mol` },
      { title: 'Substitute (bar, L, mol, K)', detail: `P = ${formatGeneral(internal.P, 9)} bar; V = ${formatGeneral(internal.V, 9)} L; n = ${formatGeneral(internal.n, 9)} mol; T = ${formatGeneral(internal.T, 9)} K` },
      { title: 'Result', detail: `${unknown} = ${disp.formatted}` },
    ];
    if (roots !== null) {
      steps.push({ title: 'Physical roots', detail: roots.map((root) => formatGeneral(root, 9)).join(', ') });
    }
    return {
      mode: 'solve',
      quantity: unknown,
      value,
      unit: unitLabel,
      rounded: disp.rounded,
      formatted: disp.formatted,
      display: disp.display,
      sigFigs,
      formula: '(P + a*n^2/V^2)*(V - n*b) = n*R*T',
      rearranged: rearranged[unknown],
      constants: { gas: gasKey, a, b, aUnit: VAN_DER_WAALS_UNITS.a, bUnit: VAN_DER_WAALS_UNITS.b },
      internal,
      si: {
        P: internal.P * 1e5,
        V: internal.V / 1000,
        n: internal.n,
        T: internal.T,
      },
      inputs: { ...quantities },
      steps: makeSteps(steps),
    };
  });
}

// ---------------------------------------------------------------------------
// Compressibility factor and van der Waals critical constants
// ---------------------------------------------------------------------------

/** Compressibility factor Z = P*V / (n*R*T); Z = 1 for an ideal gas. */
export function compressibilityFactor(args = {}) {
  return run('compressibilityFactor', () => {
    const input = args && typeof args === 'object' ? args : {};
    const sigFigs = parseSigFigs(input);
    const Pq = requirePositive(readQuantity(input, 'P', 'Pa'), 'P');
    const Vq = requirePositive(readQuantity(input, 'V', 'm^3'), 'V');
    const nq = requirePositive(readQuantity(input, 'n', 'mol'), 'n');
    const P = siQuantity(Pq, 'pressure', 'P');
    const V = siQuantity(Vq, 'volume', 'V');
    const n = nq.value * resolveUnit(nq.unit, 'amount').factor;
    const T = readTemperature(input);
    const Z = P * V / (n * GAS_CONSTANT * T);
    if (!Number.isFinite(Z)) fail('NON_PHYSICAL_RESULT', 'The compressibility factor is not a finite number.');
    const disp = display(Z, '', sigFigs);
    return {
      value: Z,
      unit: '1',
      rounded: disp.rounded,
      formatted: disp.formatted,
      display: disp.display,
      sigFigs,
      formula: 'Z = P*V / (n*R*T)',
      si: { P, V, n, T },
      steps: makeSteps([
        { title: 'Compressibility factor', detail: 'Z = P*V / (n*R*T)' },
        { title: 'Substitute SI values', detail: `Z = (${formatGeneral(P, 9)} Pa) * (${formatGeneral(V, 9)} m^3) / ((${formatGeneral(n, 9)} mol) * (${formatGeneral(GAS_CONSTANT, 10)} J/(mol*K)) * (${formatGeneral(T, 9)} K))` },
        { title: 'Result', detail: `Z = ${disp.formatted}` + (Math.abs(Z - 1) < 1e-9 ? ' (ideal gas)' : '') },
      ]),
    };
  });
}

/** Critical constants predicted by the van der Waals equation. */
export function vanDerWaalsCritical(args = {}) {
  return run('vanDerWaalsCritical', () => {
    const input = args && typeof args === 'object' ? args : {};
    const sigFigs = parseSigFigs(input);
    let a;
    let b;
    let gasKey = null;
    const hasA = !isMissing(input.a);
    const hasB = !isMissing(input.b);
    if (hasA !== hasB) fail('INCOMPLETE_CONSTANTS', 'Provide both a and b, or a gas name.');
    if (hasA && hasB) {
      const aFactor = lookupVdwFactor(VDW_A_FACTORS, input.aUnit ?? VAN_DER_WAALS_UNITS.a, 'a');
      const bFactor = lookupVdwFactor(VDW_B_FACTORS, input.bUnit ?? VAN_DER_WAALS_UNITS.b, 'b');
      a = toNumber(input.a, 'a') * aFactor;
      b = toNumber(input.b, 'b') * bFactor;
      if (!(a > 0)) fail('NON_POSITIVE', 'a must be greater than zero.');
      if (!(b > 0)) fail('NON_POSITIVE', 'b must be greater than zero.');
    } else {
      if (isMissing(input.gas)) fail('MISSING_GAS_CONSTANTS', 'Provide a gas name or both van der Waals constants a and b.');
      gasKey = VDW_NAMES.get(normalizeName(input.gas));
      if (!gasKey) {
        fail('UNKNOWN_GAS', `No van der Waals constants are tabulated for ${input.gas}. Known gases: ${Object.keys(VAN_DER_WAALS).join(', ')}.`);
      }
      a = VAN_DER_WAALS[gasKey].a;
      b = VAN_DER_WAALS[gasKey].b;
    }
    const Tc = 8 * a / (27 * VDW_R * b);
    const Pc = a / (27 * b * b);
    const Vc = 3 * b;
    const tcDisp = display(Tc, 'K', sigFigs);
    const pcDisp = display(Pc, 'bar', sigFigs);
    const vcDisp = display(Vc, 'L/mol', sigFigs);
    return {
      constants: { gas: gasKey, a, b, aUnit: VAN_DER_WAALS_UNITS.a, bUnit: VAN_DER_WAALS_UNITS.b },
      Tc: { value: Tc, unit: 'K', formatted: tcDisp.formatted },
      Pc: { value: Pc, unit: 'bar', formatted: pcDisp.formatted },
      Vc: { value: Vc, unit: 'L/mol', formatted: vcDisp.formatted },
      value: Tc,
      unit: 'K',
      rounded: tcDisp.rounded,
      formatted: tcDisp.formatted,
      display: tcDisp.display,
      sigFigs,
      formula: 'Tc = 8*a/(27*R*b); Pc = a/(27*b^2); Vc = 3*b',
      steps: makeSteps([
        { title: 'Van der Waals critical constants', detail: 'Tc = 8*a/(27*R*b); Pc = a/(27*b^2); Vc = 3*b' },
        { title: 'Constants', detail: `a = ${formatGeneral(a, 9)} L^2*bar/mol^2; b = ${formatGeneral(b, 9)} L/mol` },
        { title: 'Result', detail: `Tc = ${tcDisp.formatted}; Pc = ${pcDisp.formatted}; Vc = ${vcDisp.formatted}` },
      ]),
    };
  });
}

// ---------------------------------------------------------------------------
// Graham's law of effusion
// ---------------------------------------------------------------------------

export function grahamsLaw(args = {}) {
  return run('grahamsLaw', () => {
    const input = args && typeof args === 'object' ? args : {};
    const sigFigs = parseSigFigs(input);
    const tolerance = toleranceOf(input);
    const rawMode = String(input.mode ?? 'rate').trim().toLowerCase();
    let mode;
    if (['rate', 'rates', 'effusion', 'diffusion', 'effusionrate'].includes(rawMode)) mode = 'rate';
    else if (['time', 'times', 'effusiontime'].includes(rawMode)) mode = 'time';
    else fail('INVALID_MODE', `mode must be "rate" or "time" (got ${input.mode}).`);

    const keys = mode === 'rate' ? ['M1', 'M2', 'r1', 'r2'] : ['M1', 'M2', 't1', 't2'];
    const molarMassUnitInput = input.molarMassUnit ?? (input.units && input.units.molarMass) ?? 'g/mol';
    const molarMassUnit = resolveUnit(molarMassUnitInput, 'molarMass');
    const values = {};
    const units = {};
    const massFactors = {};
    for (const key of keys) {
      const raw = input[key];
      if (isMissing(raw)) continue;
      if (typeof raw === 'object' && !Array.isArray(raw)) {
        if (isMissing(raw.value)) fail('MISSING_INPUT', `Quantity ${key} needs a value.`);
        values[key] = toNumber(raw.value, key);
        units[key] = raw.unit ?? (key.startsWith('M') ? molarMassUnit.unit : '');
      } else {
        values[key] = toNumber(raw, key);
        units[key] = key.startsWith('M') ? molarMassUnit.unit : (input[`${key}Unit`] ?? '');
      }
      if (!(values[key] > 0)) fail('NON_POSITIVE', `${key} must be greater than zero.`);
      if (key.startsWith('M')) {
        const resolved = resolveUnit(units[key], 'molarMass');
        units[key] = resolved.unit;
        massFactors[key] = resolved.factor;
      } else {
        massFactors[key] = 1;
      }
    }
    const missing = keys.filter((key) => !(key in values));
    let unknown = input.solveFor === undefined || input.solveFor === null ? null : String(input.solveFor);
    if (unknown !== null) {
      if (!keys.includes(unknown)) fail('INVALID_SOLVE_FOR', `solveFor must be one of ${keys.join(', ')} (got ${unknown}).`);
      if (missing.length > 1 || (missing.length === 1 && missing[0] !== unknown)) {
        fail('MISSING_INPUTS', `Provide the three known quantities when solving for ${unknown}.`);
      }
      delete values[unknown];
    } else if (missing.length === 1) {
      unknown = missing[0];
    } else if (missing.length > 1) {
      fail('MISSING_INPUTS', `Missing quantities: ${missing.join(', ')}. Provide all but one of ${keys.join(', ')}.`);
    }

    const M1 = values.M1 === undefined ? null : values.M1 * massFactors.M1;
    const M2 = values.M2 === undefined ? null : values.M2 * massFactors.M2;
    const equation = mode === 'rate'
      ? 'r1 / r2 = sqrt(M2 / M1)'
      : 't1 / t2 = sqrt(M1 / M2)';
    const rearrangedMap = mode === 'rate'
      ? { M1: 'M1 = M2 * (r2 / r1)^2', M2: 'M2 = M1 * (r1 / r2)^2', r1: 'r1 = r2 * sqrt(M2 / M1)', r2: 'r2 = r1 * sqrt(M1 / M2)' }
      : { M1: 'M1 = M2 * (t1 / t2)^2', M2: 'M2 = M1 * (t2 / t1)^2', t1: 't1 = t2 * sqrt(M1 / M2)', t2: 't2 = t1 * sqrt(M2 / M1)' };

    if (unknown === null) {
      const lhs = mode === 'rate' ? values.r1 / values.r2 : values.t1 / values.t2;
      const rhs = mode === 'rate' ? Math.sqrt(M2 / M1) : Math.sqrt(M1 / M2);
      const residual = (lhs - rhs) / rhs;
      const consistent = Math.abs(residual) <= tolerance;
      const details = { mode: 'check', consistent, residual, tolerance };
      if (!consistent) {
        fail('INCONSISTENT', `The supplied values do not satisfy ${equation} (relative residual ${formatGeneral(residual, 6)}).`, details);
      }
      return {
        ...details,
        transport: mode,
        quantity: null,
        value: residual,
        unit: '1',
        formatted: `consistent (relative residual ${formatGeneral(residual, 3)})`,
        display: formatGeneral(residual, 3),
        sigFigs,
        formula: equation,
        rearranged: equation,
        inputs: { ...values },
        steps: makeSteps([
          { title: "Graham's law", detail: equation },
          { title: 'Compare', detail: `Relative residual = ${formatGeneral(residual, 6)}` },
          { title: 'Result', detail: "The supplied values satisfy Graham's law." },
        ]),
      };
    }

    let result;
    let unitLabel;
    if (unknown === 'M1') {
      result = mode === 'rate'
        ? M2 * Math.pow(values.r2 / values.r1, 2)
        : M2 * Math.pow(values.t1 / values.t2, 2);
      unitLabel = molarMassUnit.unit;
    } else if (unknown === 'M2') {
      result = mode === 'rate'
        ? M1 * Math.pow(values.r1 / values.r2, 2)
        : M1 * Math.pow(values.t2 / values.t1, 2);
      unitLabel = molarMassUnit.unit;
    } else if (unknown === 'r1') {
      result = values.r2 * Math.sqrt(M2 / M1);
      unitLabel = units.r1 || '';
    } else if (unknown === 'r2') {
      result = values.r1 * Math.sqrt(M1 / M2);
      unitLabel = units.r2 || '';
    } else if (unknown === 't1') {
      result = values.t2 * Math.sqrt(M1 / M2);
      unitLabel = units.t1 || '';
    } else {
      result = values.t1 * Math.sqrt(M2 / M1);
      unitLabel = units.t2 || '';
    }
    if (!Number.isFinite(result) || !(result > 0)) {
      fail('NON_PHYSICAL_RESULT', `The solved ${unknown} is not a positive finite number.`);
    }
    const outputValue = unknown === 'M1' || unknown === 'M2' ? result / molarMassUnit.factor : result;
    const disp = display(outputValue, unitLabel, sigFigs);
    return {
      mode: 'solve',
      transport: mode,
      quantity: unknown,
      value: outputValue,
      unit: unitLabel,
      rounded: disp.rounded,
      formatted: disp.formatted,
      display: disp.display,
      sigFigs,
      formula: equation,
      rearranged: rearrangedMap[unknown],
      inputs: { ...values },
      steps: makeSteps([
        { title: "Graham's law", detail: equation },
        { title: `Solve for ${unknown}`, detail: rearrangedMap[unknown] },
        { title: 'Result', detail: `${unknown} = ${disp.formatted}` },
      ]),
    };
  });
}

// ---------------------------------------------------------------------------
// Kinetic theory of gases
// ---------------------------------------------------------------------------

function kineticSpeed(args, mode) {
  return run(mode, () => {
    const input = args && typeof args === 'object' ? args : {};
    const sigFigs = parseSigFigs(input);
    const T = readTemperature(input);
    const Mq = requirePositive(readQuantity(input, 'molarMass', 'g/mol'), 'molarMass');
    const M_gmol = Mq.value * resolveUnit(Mq.unit, 'molarMass').factor;
    const M_kgmol = M_gmol / 1000;
    if (!(M_kgmol > 0)) fail('NON_POSITIVE', 'molarMass must be greater than zero.');
    let speed;
    let formula;
    if (mode === 'rmsSpeed') {
      speed = Math.sqrt(3 * GAS_CONSTANT * T / M_kgmol);
      formula = 'v_rms = sqrt(3*R*T / M)';
    } else if (mode === 'meanSpeed') {
      speed = Math.sqrt(8 * GAS_CONSTANT * T / (Math.PI * M_kgmol));
      formula = 'v_mean = sqrt(8*R*T / (pi*M))';
    } else {
      speed = Math.sqrt(2 * GAS_CONSTANT * T / M_kgmol);
      formula = 'v_mp = sqrt(2*R*T / M)';
    }
    const outputUnit = input.speedUnit ?? (input.units && input.units.speed) ?? 'm/s';
    const resolved = resolveUnit(outputUnit, 'speed');
    const value = speed / resolved.factor;
    const disp = display(value, resolved.unit, sigFigs);
    return {
      mode,
      value,
      unit: resolved.unit,
      rounded: disp.rounded,
      formatted: disp.formatted,
      display: disp.display,
      sigFigs,
      si: { speed, T, molarMassKgMol: M_kgmol },
      formula,
      steps: makeSteps([
        { title: 'Kinetic theory', detail: formula },
        { title: 'Substitute SI values', detail: `v = ${formatGeneral(speed, 9)} m/s (T = ${formatGeneral(T, 9)} K, M = ${formatGeneral(M_kgmol, 9)} kg/mol)` },
        { title: 'Result', detail: `v = ${disp.formatted}` },
      ]),
    };
  });
}

export function rmsSpeed(args = {}) {
  return kineticSpeed(args, 'rmsSpeed');
}

export function meanSpeed(args = {}) {
  return kineticSpeed(args, 'meanSpeed');
}

export function mostProbableSpeed(args = {}) {
  return kineticSpeed(args, 'mostProbableSpeed');
}

export function averageKineticEnergy(args = {}) {
  return run('averageKineticEnergy', () => {
    const input = args && typeof args === 'object' ? args : {};
    const sigFigs = parseSigFigs(input);
    const T = readTemperature(input);
    const perMoleJ = 1.5 * GAS_CONSTANT * T;
    const perMoleculeJ = 1.5 * BOLTZMANN_CONSTANT * T;
    const energyUnitRaw = input.energyUnit ?? 'J/mol';
    const energyFactors = { 'J/mol': 1.0, 'kJ/mol': 1000.0, 'cal/mol': 4.184 };
    let energyUnit = Object.keys(energyFactors).find((key) => key === energyUnitRaw)
      ?? Object.keys(energyFactors).find((key) => normalizeUnitText(key) === normalizeUnitText(energyUnitRaw));
    if (!energyUnit) fail('UNKNOWN_UNIT', `Unknown energy unit: ${energyUnitRaw}. Use J/mol, kJ/mol or cal/mol.`);
    const perMoleValue = perMoleJ / energyFactors[energyUnit];
    const perMoleDisp = display(perMoleValue, energyUnit, sigFigs);
    const perMoleculeDisp = display(perMoleculeJ, 'J', sigFigs);
    return {
      value: perMoleValue,
      unit: energyUnit,
      rounded: perMoleDisp.rounded,
      formatted: perMoleDisp.formatted,
      display: perMoleDisp.display,
      sigFigs,
      perMole: { value: perMoleValue, unit: energyUnit, formatted: perMoleDisp.formatted },
      perMolecule: { value: perMoleculeJ, unit: 'J', formatted: perMoleculeDisp.formatted },
      si: { perMoleJ, perMoleculeJ, T },
      formula: 'E = (3/2)*R*T per mole; E = (3/2)*k_B*T per molecule',
      steps: makeSteps([
        { title: 'Average kinetic energy', detail: 'E = (3/2)*R*T per mole; E = (3/2)*k_B*T per molecule' },
        { title: 'Per mole', detail: `E = 1.5 * (${formatGeneral(GAS_CONSTANT, 10)} J/(mol*K)) * (${formatGeneral(T, 9)} K) = ${perMoleDisp.formatted}` },
        { title: 'Per molecule', detail: `E = 1.5 * (${formatGeneral(BOLTZMANN_CONSTANT, 7)} J/K) * (${formatGeneral(T, 9)} K) = ${perMoleculeDisp.formatted}` },
      ]),
    };
  });
}

export function kineticTheory(args = {}) {
  return run('kineticTheory', () => {
    const input = args && typeof args === 'object' ? args : {};
    const sigFigs = parseSigFigs(input);
    const T = readTemperature(input);
    const Mq = requirePositive(readQuantity(input, 'molarMass', 'g/mol'), 'molarMass');
    const M_gmol = Mq.value * resolveUnit(Mq.unit, 'molarMass').factor;
    const M_kgmol = M_gmol / 1000;
    const speedUnitRaw = input.speedUnit ?? (input.units && input.units.speed) ?? 'm/s';
    const speedUnit = resolveUnit(speedUnitRaw, 'speed');
    const rms = Math.sqrt(3 * GAS_CONSTANT * T / M_kgmol);
    const mean = Math.sqrt(8 * GAS_CONSTANT * T / (Math.PI * M_kgmol));
    const mp = Math.sqrt(2 * GAS_CONSTANT * T / M_kgmol);
    const make = (value, label) => {
      const converted = value / speedUnit.factor;
      const disp = display(converted, speedUnit.unit, sigFigs);
      return { value: converted, unit: speedUnit.unit, formatted: disp.formatted, display: disp.display };
    };
    const perMoleJ = 1.5 * GAS_CONSTANT * T;
    const perMoleculeJ = 1.5 * BOLTZMANN_CONSTANT * T;
    const keMole = display(perMoleJ, 'J/mol', sigFigs);
    const keMolecule = display(perMoleculeJ, 'J', sigFigs);
    return {
      T: { value: T, unit: 'K' },
      molarMass: { value: M_gmol, unit: 'g/mol' },
      speedUnit: speedUnit.unit,
      sigFigs,
      values: {
        rmsSpeed: make(rms, 'rmsSpeed'),
        meanSpeed: make(mean, 'meanSpeed'),
        mostProbableSpeed: make(mp, 'mostProbableSpeed'),
        averageKineticEnergyPerMole: { value: perMoleJ, unit: 'J/mol', formatted: keMole.formatted },
        averageKineticEnergyPerMolecule: { value: perMoleculeJ, unit: 'J', formatted: keMolecule.formatted },
      },
      value: rms / speedUnit.factor,
      unit: speedUnit.unit,
      formatted: make(rms, 'rmsSpeed').formatted,
      steps: makeSteps([
        { title: 'Kinetic theory of gases', detail: 'v_rms = sqrt(3*R*T/M); v_mean = sqrt(8*R*T/(pi*M)); v_mp = sqrt(2*R*T/M)' },
        { title: 'Substitute SI values', detail: `T = ${formatGeneral(T, 9)} K, M = ${formatGeneral(M_kgmol, 9)} kg/mol` },
        { title: 'Result', detail: `v_rms = ${make(rms, 'rmsSpeed').formatted}; v_mean = ${make(mean, 'meanSpeed').formatted}; v_mp = ${make(mp, 'mostProbableSpeed').formatted}` },
      ]),
    };
  });
}

// ---------------------------------------------------------------------------
// Convenience wrappers
// ---------------------------------------------------------------------------

/** Volume occupied by `n` moles at temperature T and pressure P. */
export function gasVolume(args = {}) {
  return idealGasLaw({ ...(args && typeof args === 'object' ? args : {}), solveFor: 'V' });
}

/** Amount of gas in a volume V at temperature T and pressure P. */
export function gasMoles(args = {}) {
  return idealGasLaw({ ...(args && typeof args === 'object' ? args : {}), solveFor: 'n' });
}

export default {
  GAS_CONSTANT,
  BOLTZMANN_CONSTANT,
  GAS_CONSTANTS,
  STANDARD_CONDITIONS,
  UNIT_FACTORS,
  VAN_DER_WAALS,
  VAN_DER_WAALS_UNITS,
  GasLawError,
  roundSigFigs,
  formatSigFigs,
  formatGeneral,
  toKelvin,
  fromKelvin,
  convertTemperature,
  convertPressure,
  convertVolume,
  convertMass,
  convertAmount,
  convertMolarMass,
  convertDensity,
  convertSpeed,
  convertUnit,
  gasConstant,
  idealGasLaw,
  combinedGasLaw,
  boylesLaw,
  charlesLaw,
  gayLussacLaw,
  avogadroLaw,
  daltonsLaw,
  gasDensity,
  molarMassFromDensity,
  molarVolume,
  molarVolumePreset,
  vanDerWaalsConstants,
  vanDerWaals,
  vanDerWaalsCritical,
  compressibilityFactor,
  grahamsLaw,
  rmsSpeed,
  meanSpeed,
  mostProbableSpeed,
  averageKineticEnergy,
  kineticTheory,
  gasVolume,
  gasMoles,
};
