/**
 * Amount-of-substance conversions: grams, moles, particles and gas volumes.
 *
 * Gas volumes use the ideal-gas law V = nRT/P. STP is taken as 273.15 K and
 * 1 atm (the conventional chemistry definition, molar volume 22.41397 L/mol);
 * SATP is 298.15 K and 1 bar (24.78957 L/mol). Both values follow from the
 * exact SI gas constant R = 8.31446261815324 J mol^-1 K^-1.
 */

import {
  AVOGADRO, GAS_CONSTANT_L_ATM, SATP_MOLAR_VOLUME, SATP_PRESSURE_BAR,
  SATP_TEMPERATURE, STP_MOLAR_VOLUME, STP_PRESSURE_ATM, STP_TEMPERATURE,
} from './atomic-weights.js';
import { StoichiometryError } from './errors.js';
import { formatSignificant } from './format.js';
import { molarMassValue, parseFormula } from './formula.js';

// ---------------------------------------------------------------------------
// Unit tables
// ---------------------------------------------------------------------------
const UNIT_LOOKUP = new Map();

function defineUnit(kind, factor, canonical, names) {
  for (const name of names) {
    UNIT_LOOKUP.set(name, { kind, factor, canonical });
    UNIT_LOOKUP.set(name.toLowerCase(), { kind, factor, canonical });
  }
}

defineUnit('mass', 1, 'g', ['g', 'gram', 'grams', 'mass']);
defineUnit('mass', 1000, 'kg', ['kg', 'kilogram', 'kilograms']);
defineUnit('mass', 1e-3, 'mg', ['mg', 'milligram', 'milligrams']);
defineUnit('mass', 1e-6, 'µg', ['µg', 'μg', 'ug', 'microgram', 'micrograms']);
defineUnit('mass', 453.59237, 'lb', ['lb', 'lbs', 'pound', 'pounds']);
defineUnit('mass', 28.349523125, 'oz', ['oz', 'ounce', 'ounces']);

defineUnit('moles', 1, 'mol', ['mol', 'mole', 'moles', 'amount']);
defineUnit('moles', 1e-3, 'mmol', ['mmol', 'millimole', 'millimoles']);
defineUnit('moles', 1e-6, 'µmol', ['µmol', 'μmol', 'umol', 'micromole', 'micromoles']);
defineUnit('moles', 1000, 'kmol', ['kmol', 'kilomole', 'kilomoles']);

defineUnit('particles', 1, 'particles', [
  'particles', 'particle', 'molecules', 'molecule', 'atoms', 'atom',
  'formula units', 'formula unit', 'entities', 'entity', 'ions', 'ion',
]);
defineUnit('particles', 1e3, 'thousand particles', ['kp']);
defineUnit('particles', 1e6, 'million particles', ['Mp']);

defineUnit('volume', 1, 'L', ['L', 'l', 'liter', 'liters', 'litre', 'litres', 'dm3', 'dm^3', 'dm³', 'volume']);
defineUnit('volume', 1e-3, 'mL', ['mL', 'ml', 'milliliter', 'milliliters', 'millilitre', 'millilitres', 'cm3', 'cm^3', 'cm³']);
defineUnit('volume', 1e-6, 'µL', ['µL', 'μL', 'uL', 'microliter', 'microliters', 'microlitre', 'microlitres']);
defineUnit('volume', 1000, 'm³', ['m3', 'm^3', 'm³']);

const BASE_UNITS = { mass: 'g', moles: 'mol', particles: 'particles', volume: 'L' };
const KIND_ALIASES = {
  mass: 'mass', g: 'mass', gram: 'mass', grams: 'mass', weight: 'mass',
  mol: 'moles', mole: 'moles', moles: 'moles', amount: 'moles',
  particles: 'particles', particle: 'particles', molecules: 'particles',
  molecule: 'particles', atoms: 'particles', atom: 'particles',
  volume: 'volume', l: 'volume', liter: 'volume', litre: 'volume', litres: 'volume', liters: 'volume',
};

const PRESSURE_TO_ATM = new Map([
  ['atm', 1], ['atmosphere', 1], ['atmospheres', 1],
  ['bar', 1 / 1.01325], ['kpa', 1 / 101.325], ['pa', 1 / 101325],
  ['mpa', 1e6 / 101325], ['mmhg', 1 / 760], ['torr', 1 / 760],
  ['psi', 1 / 14.6959487755134], ['n/m2', 1 / 101325],
]);

export function resolveUnit(unit) {
  if (unit == null) return null;
  const text = String(unit).trim();
  if (!text) return null;
  const hit = UNIT_LOOKUP.get(text) ?? UNIT_LOOKUP.get(text.toLowerCase());
  return hit ? { ...hit } : null;
}

export function resolveKind(kind) {
  if (kind == null) return null;
  const text = String(kind).trim();
  if (!text) return null;
  const unit = resolveUnit(text);
  if (unit) return unit.kind;
  return KIND_ALIASES[text] ?? KIND_ALIASES[text.toLowerCase()] ?? null;
}

export function baseUnitForKind(kind) {
  const k = resolveKind(kind);
  if (!k) throw new StoichiometryError(`Unknown quantity kind "${kind}". Use mass, moles, particles or volume.`);
  return BASE_UNITS[k];
}

// ---------------------------------------------------------------------------
// Quantity parsing
// ---------------------------------------------------------------------------
function validateNonNegative(value, what = 'Quantity') {
  if (typeof value !== 'number' || !Number.isFinite(value)) {
    throw new StoichiometryError(`${what} must be a finite number, received ${String(value)}.`);
  }
  if (value < 0) throw new StoichiometryError(`${what} cannot be negative (received ${value}).`);
  return value;
}

function quantityFromUnit(value, unitSpec, options = {}) {
  validateNonNegative(value);
  return {
    kind: unitSpec.kind,
    value: value * unitSpec.factor,
    unit: BASE_UNITS[unitSpec.kind],
    originalValue: value,
    originalUnit: unitSpec.canonical,
    unitFactor: unitSpec.factor,
    species: options.species ?? null,
    raw: options.raw ?? null,
    normalized: true,
  };
}

/**
 * Parse a quantity from a number, a string such as "4.0 g" or "250 mL", or an
 * object such as { mass: 4.0 }, { moles: 0.5 } or { value: 2.5, unit: 'L' }.
 * The returned `value` is always expressed in the base unit of its kind
 * (g, mol, particles or L); `originalValue` keeps the unit as supplied.
 */
export function parseQuantity(input, options = {}) {
  if (input && typeof input === 'object' && input.normalized === true && input.kind && typeof input.value === 'number') {
    return input;
  }
  const defaultKind = resolveKind(options.defaultKind ?? options.kind ?? 'mass') ?? 'mass';
  let defaultUnit = options.defaultUnit ?? options.unit;
  if (defaultUnit == null) defaultUnit = BASE_UNITS[defaultKind];
  const defaultSpec = resolveUnit(defaultUnit);
  if (!defaultSpec) throw new StoichiometryError(`Unknown unit "${defaultUnit}".`);

  if (typeof input === 'number') {
    return quantityFromUnit(validateNonNegative(input), defaultSpec, options);
  }

  if (typeof input === 'string') {
    const text = input.trim();
    if (!text) throw new StoichiometryError('Empty quantity.');
    const m = text.match(/^([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)\s*(.*)$/s);
    if (!m) throw new StoichiometryError(`Could not parse quantity "${input}". Use e.g. "4.0 g" or "0.50 mol".`);
    const number = Number(m[1]);
    let rest = m[2].trim();
    let unitSpec = null;
    let species = null;

    if (!rest) {
      unitSpec = defaultSpec;
    } else {
      const tokens = rest.split(/\s+/);
      if (tokens.length >= 2) {
        const two = `${tokens[0]} ${tokens[1]}`;
        const twoSpec = resolveUnit(two);
        if (twoSpec) {
          unitSpec = twoSpec;
          species = tokens.slice(2).join(' ').replace(/^of\s+/i, '') || null;
        }
      }
      if (!unitSpec) {
        const oneSpec = resolveUnit(tokens[0]);
        if (oneSpec) {
          unitSpec = oneSpec;
          species = tokens.slice(1).join(' ').replace(/^of\s+/i, '') || null;
        }
      }
      if (!unitSpec) {
        // Bare species after a number: "4.0 H2" uses the default unit.
        if (/^[A-Z\[\(^]/.test(rest) || /^(?:D|T)(?![a-z])/.test(rest)) {
          unitSpec = defaultSpec;
          species = rest.replace(/^of\s+/i, '');
        } else {
          throw new StoichiometryError(`Unknown unit "${tokens[0]}" in quantity "${input}".`);
        }
      }
      if (rest && !species && unitSpec) {
        // Unit only; no species in the string.
        species = null;
      }
    }
    const q = quantityFromUnit(number, unitSpec, { species, raw: text });
    q.species = species ?? options.species ?? null;
    return q;
  }

  if (input && typeof input === 'object') {
    if (input.quantity !== undefined && input.mass === undefined && input.moles === undefined &&
        input.particles === undefined && input.volume === undefined && input.value === undefined) {
      const q = parseQuantity(input.quantity, {
        ...options,
        defaultKind: input.kind ?? options.defaultKind,
        defaultUnit: input.unit ?? options.unit,
        species: input.species ?? options.species,
      });
      return q;
    }
    const species = input.species ?? input.formula ?? input.substance ?? options.species ?? null;
    const direct = [
      ['mass', 'mass'], ['grams', 'mass'], ['weight', 'mass'],
      ['moles', 'moles'], ['mol', 'moles'], ['amount', 'moles'],
      ['particles', 'particles'], ['molecules', 'particles'], ['atoms', 'particles'],
      ['volume', 'volume'], ['litres', 'volume'], ['liters', 'volume'], ['litre', 'volume'], ['liter', 'volume'],
    ];
    for (const [key, kind] of direct) {
      if (input[key] === undefined) continue;
      let rawValue = input[key];
      if (typeof rawValue === 'string' || (rawValue && typeof rawValue === 'object')) {
        const nested = parseQuantity(rawValue, { ...options, species });
        if (input.unit !== undefined) {
          const override = resolveUnit(input.unit);
          if (!override) throw new StoichiometryError(`Unknown unit "${input.unit}".`);
          if (override.kind !== nested.kind) {
            throw new StoichiometryError(`Unit "${input.unit}" is not compatible with ${nested.kind}.`);
          }
          return quantityFromUnit(nested.originalValue * (nested.unitFactor || 1) / override.factor, override, { species, raw: nested.raw });
        }
        return { ...nested, species: nested.species ?? species };
      }
      if (input.unit !== undefined) {
        const unitSpec = resolveUnit(input.unit);
        if (!unitSpec) throw new StoichiometryError(`Unknown unit "${input.unit}".`);
        if (unitSpec.kind !== kind) {
          throw new StoichiometryError(`Unit "${input.unit}" is not compatible with ${kind}.`);
        }
        return quantityFromUnit(Number(rawValue), unitSpec, { species, raw: input.raw });
      }
      const spec = resolveUnit(BASE_UNITS[kind]);
      return quantityFromUnit(Number(rawValue), spec, { species, raw: input.raw });
    }
    if (input.value !== undefined) {
      const unitSpec = resolveUnit(input.unit ?? (input.kind ? BASE_UNITS[resolveKind(input.kind)] : defaultUnit));
      if (!unitSpec) throw new StoichiometryError(`Unknown unit "${input.unit}".`);
      if (input.kind) {
        const declared = resolveKind(input.kind);
        if (declared && declared !== unitSpec.kind) {
          throw new StoichiometryError(`Kind "${input.kind}" is not compatible with unit "${input.unit}".`);
        }
      }
      return quantityFromUnit(Number(input.value), unitSpec, { species, raw: input.raw });
    }
    throw new StoichiometryError('Quantity object must contain mass, moles, particles, volume or value.');
  }

  throw new StoichiometryError(`Unsupported quantity: ${String(input)}.`);
}

/** Human-readable quantity text, e.g. "4.0 g" or "2.5 mol". */
export function formatInputQuantity(q) {
  if (!q) return '';
  if (q.raw) return q.raw;
  const value = q.originalValue ?? q.value;
  const unit = q.originalUnit ?? q.unit;
  return `${formatSignificant(value, 6, { trim: true })} ${unit}`;
}

// ---------------------------------------------------------------------------
// Temperature, pressure and gas molar volume
// ---------------------------------------------------------------------------
export function resolveTemperature(temperature, unit = 'K') {
  if (temperature == null) return STP_TEMPERATURE;
  if (typeof temperature === 'number') {
    if (!Number.isFinite(temperature)) throw new StoichiometryError('Temperature must be a finite number.');
    let kelvin = temperature;
    const u = String(unit).trim().toLowerCase();
    if (u === 'c' || u === '°c' || u === 'degc' || u === 'celsius') kelvin = temperature + 273.15;
    else if (u === 'f' || u === '°f' || u === 'degf' || u === 'fahrenheit') kelvin = (temperature - 32) * 5 / 9 + 273.15;
    else if (u !== 'k' && u !== 'kelvin') throw new StoichiometryError(`Unknown temperature unit "${unit}". Use K, °C or °F.`);
    if (kelvin <= 0) throw new StoichiometryError(`Temperature must be above absolute zero (received ${kelvin} K).`);
    return kelvin;
  }
  if (typeof temperature === 'string') {
    const m = temperature.trim().match(/^([+-]?(?:\d+(?:\.\d*)?|\.\d+))\s*([a-zA-Z°µ]*)$/);
    if (!m) throw new StoichiometryError(`Could not parse temperature "${temperature}".`);
    return resolveTemperature(Number(m[1]), m[2] || 'K');
  }
  if (typeof temperature === 'object' && temperature !== null && temperature.value !== undefined) {
    return resolveTemperature(Number(temperature.value), temperature.unit ?? 'K');
  }
  throw new StoichiometryError(`Unsupported temperature: ${String(temperature)}.`);
}

export function resolvePressure(pressure, unit = 'atm') {
  if (pressure == null) return STP_PRESSURE_ATM;
  if (typeof pressure === 'number') {
    if (!Number.isFinite(pressure)) throw new StoichiometryError('Pressure must be a finite number.');
    const key = String(unit).trim().toLowerCase();
    const factor = PRESSURE_TO_ATM.get(key);
    if (factor == null) throw new StoichiometryError(`Unknown pressure unit "${unit}". Use atm, bar, kPa, Pa, mmHg or psi.`);
    if (pressure <= 0) throw new StoichiometryError(`Pressure must be positive (received ${pressure}).`);
    return pressure * factor;
  }
  if (typeof pressure === 'string') {
    const m = pressure.trim().match(/^([+-]?(?:\d+(?:\.\d*)?|\.\d+))\s*([a-zA-Z/0-9²³]*)$/);
    if (!m) throw new StoichiometryError(`Could not parse pressure "${pressure}".`);
    return resolvePressure(Number(m[1]), m[2] || 'atm');
  }
  if (typeof pressure === 'object' && pressure !== null && pressure.value !== undefined) {
    return resolvePressure(Number(pressure.value), pressure.unit ?? 'atm');
  }
  throw new StoichiometryError(`Unsupported pressure: ${String(pressure)}.`);
}

/** Resolve temperature (K) and pressure (atm) from an options object. */
export function resolveGasConditions(options = {}) {
  const standard = options.standard ? String(options.standard).trim().toUpperCase() : null;
  if (standard === 'SATP') {
    return {
      standard: 'SATP',
      temperatureK: SATP_TEMPERATURE,
      pressureAtm: SATP_PRESSURE_BAR / 1.01325,
      molarVolume: SATP_MOLAR_VOLUME,
    };
  }
  if (standard === 'STP') {
    return {
      standard: 'STP',
      temperatureK: STP_TEMPERATURE,
      pressureAtm: STP_PRESSURE_ATM,
      molarVolume: STP_MOLAR_VOLUME,
    };
  }
  let temperatureK;
  if (options.temperatureC != null) temperatureK = resolveTemperature(options.temperatureC, 'C');
  else temperatureK = resolveTemperature(options.temperature, options.temperatureUnit ?? 'K');
  const pressureAtm = resolvePressure(options.pressure, options.pressureUnit ?? 'atm');
  const molarVolume = GAS_CONSTANT_L_ATM * temperatureK / pressureAtm;
  return { standard: null, temperatureK, pressureAtm, molarVolume };
}

/** Molar volume of an ideal gas in L/mol at the conditions in options (STP by default). */
export function molarVolume(options = {}) {
  return resolveGasConditions(options).molarVolume;
}

/** Molar volume of an ideal gas at 273.15 K and 1 atm: 22.41397 L/mol. */
export function molarVolumeAtSTP() {
  return STP_MOLAR_VOLUME;
}

// ---------------------------------------------------------------------------
// Core conversions
// ---------------------------------------------------------------------------
export function molesToGasVolume(moles, options = {}) {
  validateNonNegative(moles, 'Moles');
  return moles * molarVolume(options);
}

export function gasVolumeToMoles(volumeL, options = {}) {
  validateNonNegative(volumeL, 'Volume');
  return volumeL / molarVolume(options);
}

export function gramsToMoles(massGrams, formulaOrParsed, options = {}) {
  validateNonNegative(massGrams, 'Mass');
  return massGrams / molarMassValue(formulaOrParsed, options);
}

export function molesToGrams(moles, formulaOrParsed, options = {}) {
  validateNonNegative(moles, 'Moles');
  return moles * molarMassValue(formulaOrParsed, options);
}

export function molesToParticles(moles) {
  validateNonNegative(moles, 'Moles');
  return moles * AVOGADRO;
}

export function particlesToMoles(particles) {
  validateNonNegative(particles, 'Particle count');
  return particles / AVOGADRO;
}

/**
 * Convert any supported quantity to moles for a given formula.
 * Returns { moles, molarMass, parsed, quantity }.
 */
export function quantityToMoles(quantity, formulaOrParsed, options = {}) {
  const q = parseQuantity(quantity, options);
  const parsed = typeof formulaOrParsed === 'string' ? parseFormula(formulaOrParsed) : formulaOrParsed;
  const M = molarMassValue(parsed, options);
  let moles;
  if (q.kind === 'mass') moles = q.value / M;
  else if (q.kind === 'moles') moles = q.value;
  else if (q.kind === 'particles') moles = q.value / AVOGADRO;
  else if (q.kind === 'volume') moles = q.value / molarVolume(options);
  else throw new StoichiometryError(`Unsupported quantity kind "${q.kind}".`);
  return { moles, molarMass: M, parsed, quantity: q };
}

/** Convert moles of a formula into the requested kind (base unit). */
export function molesToQuantity(moles, kind, formulaOrParsed, options = {}) {
  validateNonNegative(moles, 'Moles');
  const k = resolveKind(kind);
  if (!k) throw new StoichiometryError(`Unknown quantity kind "${kind}". Use mass, moles, particles or volume.`);
  const parsed = typeof formulaOrParsed === 'string' ? parseFormula(formulaOrParsed) : formulaOrParsed;
  const M = molarMassValue(parsed, options);
  let value;
  if (k === 'mass') value = moles * M;
  else if (k === 'moles') value = moles;
  else if (k === 'particles') value = moles * AVOGADRO;
  else value = moles * molarVolume(options);
  return {
    kind: k,
    value,
    unit: BASE_UNITS[k],
    moles,
    molarMass: M,
    parsed,
    originalValue: value,
    originalUnit: BASE_UNITS[k],
    unitFactor: 1,
    normalized: true,
  };
}

/**
 * Convert between grams, moles, particles and litres of gas.
 *
 *   convertQuantity({ formula: 'H2O', value: 18.015, from: 'g', to: 'mol' })
 *   convertQuantity('O2', 32.0, 'g', 'L', { temperature: 273.15, pressure: 1 })
 */
export function convertQuantity(inputOrFormula, value, from, to, options = {}) {
  let formula;
  let opts = options;
  if (inputOrFormula && typeof inputOrFormula === 'object') {
    const obj = inputOrFormula;
    ({ formula } = obj);
    value = obj.value;
    from = obj.from;
    to = obj.to;
    opts = { ...obj };
    delete opts.formula; delete opts.value; delete opts.from; delete opts.to;
  } else {
    formula = inputOrFormula;
  }
  if (!formula) throw new StoichiometryError('convertQuantity requires a formula.');
  const fromSpec = resolveUnit(from);
  const toSpec = resolveUnit(to);
  if (!fromSpec) throw new StoichiometryError(`Unknown unit "${from}". Use g, mol, particles or L (with prefixes).`);
  if (!toSpec) throw new StoichiometryError(`Unknown unit "${to}". Use g, mol, particles or L (with prefixes).`);
  validateNonNegative(Number(value), 'Value');

  const parsed = parseFormula(formula);
  const M = molarMassValue(parsed, opts);
  const q = quantityFromUnit(Number(value), fromSpec, { species: parsed.formula, raw: `${value} ${fromSpec.canonical}` });
  const inMoles = quantityToMoles(q, parsed, opts).moles;
  const outBase = molesToQuantity(inMoles, toSpec.kind, parsed, opts).value;
  const outValue = outBase / toSpec.factor;
  const sigFigs = opts.sigFigs ?? 3;
  const formatted = `${formatSignificant(outValue, sigFigs)} ${toSpec.canonical}`;
  const gas = resolveGasConditions(opts);

  const fromText = `${formatSignificant(Number(value), 6, { trim: true })} ${fromSpec.canonical}`;
  const steps = [];
  if (fromSpec.kind === 'mass') {
    steps.push({
      title: 'Convert to moles',
      detail: `n = m / M = ${fromText} ÷ ${formatSignificant(M, 5, { trim: true })} g/mol = ${formatSignificant(inMoles, 4, { trim: true })} mol`,
    });
  } else if (fromSpec.kind === 'moles') {
    steps.push({ title: 'Amount in moles', detail: `n = ${fromText} = ${formatSignificant(inMoles, 4, { trim: true })} mol` });
  } else if (fromSpec.kind === 'particles') {
    steps.push({
      title: 'Convert to moles',
      detail: `n = N / N_A = ${fromText} ÷ 6.02214076×10^23 mol⁻¹ = ${formatSignificant(inMoles, 4, { trim: true })} mol`,
    });
  } else {
    steps.push({
      title: 'Convert gas volume to moles',
      detail: `n = PV / RT = ${formatSignificant(inMoles, 4, { trim: true })} mol at ${formatSignificant(gas.temperatureK, 5, { trim: true })} K and ${formatSignificant(gas.pressureAtm, 5, { trim: true })} atm`,
    });
  }
  if (toSpec.kind === 'mass') {
    steps.push({ title: 'Convert to mass', detail: `m = n × M = ${formatSignificant(inMoles, 4, { trim: true })} mol × ${formatSignificant(M, 5, { trim: true })} g/mol = ${formatted}` });
  } else if (toSpec.kind === 'moles') {
    steps.push({ title: 'Requested amount', detail: `n = ${formatted}` });
  } else if (toSpec.kind === 'particles') {
    steps.push({ title: 'Convert to particles', detail: `N = n × N_A = ${formatSignificant(inMoles, 4, { trim: true })} mol × 6.02214076×10^23 mol⁻¹ = ${formatted}` });
  } else {
    steps.push({ title: 'Convert to gas volume', detail: `V = nRT / P = ${formatted} at ${formatSignificant(gas.temperatureK, 5, { trim: true })} K and ${formatSignificant(gas.pressureAtm, 5, { trim: true })} atm` });
  }

  return {
    ok: true,
    kind: 'unit-conversion',
    formula: parsed.formula,
    input: {
      value: Number(value),
      unit: fromSpec.canonical,
      kind: fromSpec.kind,
      baseValue: q.value,
      baseUnit: q.unit,
    },
    output: {
      value: outValue,
      unit: toSpec.canonical,
      kind: toSpec.kind,
      baseValue: outBase,
      baseUnit: BASE_UNITS[toSpec.kind],
      formatted,
    },
    value: outValue,
    unit: toSpec.canonical,
    formatted,
    moles: inMoles,
    molarMass: M,
    gas: { temperatureK: gas.temperatureK, pressureAtm: gas.pressureAtm, molarVolume: gas.molarVolume },
    steps,
    summary: `${fromText} ${parsed.formula} = ${formatted}`,
  };
}

export default {
  resolveUnit, resolveKind, baseUnitForKind, parseQuantity, formatInputQuantity,
  resolveTemperature, resolvePressure, resolveGasConditions, molarVolume, molarVolumeAtSTP,
  molesToGasVolume, gasVolumeToMoles, gramsToMoles, molesToGrams,
  molesToParticles, particlesToMoles, quantityToMoles, molesToQuantity, convertQuantity,
};
