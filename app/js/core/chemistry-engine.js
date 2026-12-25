/**
 * Unified chemistry calculation engine.
 *
 * This module is the single integration surface for the chemistry calculators:
 * reaction prediction, net ionic equations, oxidation states, stoichiometry and
 * percentage yield, empirical/molecular/hydrate formulae, acid-base pH,
 * electrochemistry and thermochemistry. Entry points accept plain objects or
 * positional arguments, delegate the chemistry to the specialised modules and
 * return JSON-ready results. Snake_case aliases mirror the Python engine.
 */
import {
  empiricalFormula as engineEmpiricalFormula,
  combustionAnalysis,
  molecularFormula as engineMolecularFormula,
  hydrateFormula as engineHydrateFormula,
} from './empirical.js';
import { assignOxidationStates as engineAssignOxidationStates } from './oxidation.js';
import { predictProducts as enginePredictProducts } from './reaction-predict.js';
import { netIonicEquation as engineNetIonicEquation } from './reaction-netionic.js';
import { limitingReagent, percentYield as enginePercentYield } from './stoichiometry/stoichiometry.js';
import {
  strongAcidPH as engineStrongAcidPH,
  strongBasePH as engineStrongBasePH,
  weakAcidPH as engineWeakAcidPH,
  weakBasePH as engineWeakBasePH,
  bufferPH as engineBufferPH,
  mixStrongAcidBase,
} from './acids_bases.js';
import {
  balanceReaction,
  cellPotential as engineCellPotential,
  cellFromNotation as engineCellFromNotation,
  nernst as engineNernst,
  faraday as engineFaraday,
  calorimetry as engineCalorimetry,
  gibbsFromDeltaHDeltaS,
  hessLaw as engineHessLaw,
} from './thermo.js';
import { parseConditions } from './reaction-formula.js';

export const R_GAS_J_PER_MOL_K = 8.314462618;
export const FARADAY_C_PER_MOL = 96485.33212;
export const T_STD_K = 298.15;

const STATE_SUFFIX = /\s*\((?:s|l|g|aq|cr|am)\)\s*$/i;
const ELEMENT_SYMBOL = /^[A-Z][a-z]?$/;

const isMapping = value => value !== null && typeof value === 'object' && !Array.isArray(value);

function pick(mapping, keys, fallback = undefined) {
  if (!isMapping(mapping)) return fallback;
  for (const key of keys) {
    if (mapping[key] !== undefined && mapping[key] !== null) return mapping[key];
  }
  return fallback;
}

function number(value, name) {
  const result = Number(value);
  if (!Number.isFinite(result)) throw new Error(`${name} must be a finite number.`);
  return result;
}

function cleanFormulaKey(text) {
  return String(text ?? '').trim().replace(STATE_SUFFIX, '').replace(/\s+/g, '');
}

function formatSide(species, coefficients, stateMarks = null) {
  return species.map((formula, index) => {
    const coefficient = index < coefficients.length ? Number(coefficients[index]) : 1;
    const prefix = Math.abs(coefficient - 1) < 1e-12 ? '' : String(coefficient);
    const state = stateMarks && stateMarks[index] ? `(${stateMarks[index]})` : '';
    return `${prefix}${formula}${state}`;
  }).join(' + ');
}

function round9(value) {
  return Math.round(value * 1e9) / 1e9;
}

// ---------------------------------------------------------------------------
// Formula composition helpers
// ---------------------------------------------------------------------------

export function empiricalFormula(input, options = {}) {
  let data = input;
  if (isMapping(input)) {
    const mapping = { ...input };
    if (mapping.combustion !== undefined && mapping.combustion !== null) {
      const sample = isMapping(mapping.combustion) ? mapping.combustion : mapping;
      return combustionAnalysis(sample, options);
    }
    const known = new Set(['percent', 'percentage', 'percentages', 'composition', 'masses', 'mass', 'moles', 'entries', 'elements']);
    const keys = Object.keys(mapping);
    if (keys.length && !keys.some(key => known.has(key)) && keys.every(key => ELEMENT_SYMBOL.test(key))) {
      data = { percent: mapping };
    }
  }
  return engineEmpiricalFormula(data, options);
}

export function molecularFormula(input, molarMass, options = {}) {
  if (isMapping(input)) {
    const source = pick(input, ['empirical', 'empiricalFormula', 'empirical_formula', 'formula']);
    const mass = pick(input, ['molarMass', 'molar_mass', 'molarMassValue'], molarMass);
    if (source === undefined) throw new Error('Include an empirical formula.');
    if (mass === undefined) throw new Error('Include a molar mass.');
    return engineMolecularFormula(source, mass, options);
  }
  return engineMolecularFormula(input, molarMass, options);
}

export function hydrateFormula(input, options = {}) {
  return engineHydrateFormula(input, options);
}

// ---------------------------------------------------------------------------
// Reactions: prediction and net ionic equations
// ---------------------------------------------------------------------------

function conditionFlags(condition) {
  if (condition === null || condition === undefined) return {};
  if (isMapping(condition)) return { ...condition };
  const text = String(condition).trim();
  if (!text) return {};
  return parseConditions(text, null, {});
}

function finalisePrediction(result) {
  if (!isMapping(result)) {
    return { ok: false, error: { code: 'PREDICTION_FAILED', message: 'Product prediction returned no result.' } };
  }
  const out = { ...result };
  const products = Array.isArray(out.products) ? out.products : [];
  const outcome = String(out.outcome || '');
  const reactionType = out.reaction_type || null;
  if (outcome === 'no_reaction' || (!out.predicted && products.length === 0 && outcome !== 'cannot_predict')) {
    out.noReaction = true;
  } else if (out.noReaction === undefined) {
    out.noReaction = false;
  }
  let equation = out.equation;
  const states = isMapping(out.states) ? out.states : {};
  const productStates = Array.isArray(states.products) ? states.products : null;
  const typeText = String(reactionType || '').toLowerCase();
  if (equation && productStates && (typeText.includes('double_replacement') || typeText.includes('precipitation'))) {
    const solidIndexes = productStates.map((state, index) => (state === 's' ? index : -1)).filter(index => index >= 0);
    if (solidIndexes.length) {
      const reactants = out.reactants || [];
      const reactantCoefficients = out.reactant_coefficients || [];
      const productCoefficients = out.product_coefficients || [];
      if (reactants.length && products.length && reactants.length === reactantCoefficients.length && products.length === productCoefficients.length) {
        const marks = productStates.map(state => (state === 's' ? 's' : null));
        const lhs = formatSide(reactants, reactantCoefficients);
        const rhs = formatSide(products, productCoefficients, marks);
        equation = `${lhs} ${out.arrow || '→'} ${rhs}`;
      }
    }
  }
  out.equation = equation;
  if (reactionType) out.type = String(reactionType).replace(/_/g, ' ');
  // Explicit cannot-predict flag so callers never confuse it with a prediction.
  if (outcome === 'cannot_predict') {
    out.predicted = false;
    out.noReaction = false;
    out.cannotPredict = true;
    out.products = [];
  } else if (out.cannotPredict === undefined) {
    out.cannotPredict = false;
  }
  return out;
}

export function predictProducts(input, options = {}) {
  const opts = { ...(options || {}) };
  let condition = opts.condition !== undefined ? opts.condition : null;
  delete opts.condition;
  let payload = input;
  if (isMapping(input)) {
    const mapping = { ...input };
    if (mapping.condition !== undefined) {
      condition = mapping.condition;
      delete mapping.condition;
    } else if (mapping.conditions !== undefined && !isMapping(mapping.conditions)) {
      condition = mapping.conditions;
      delete mapping.conditions;
    }
    const reactants = mapping.reactants !== undefined ? mapping.reactants : mapping.reactant;
    if (condition !== null && condition !== undefined) {
      if (typeof condition === 'string') mapping.above = condition;
      else if (isMapping(condition)) mapping.conditions = { ...(isMapping(mapping.conditions) ? mapping.conditions : {}), ...condition };
    }
    if (typeof reactants === 'string') {
      const flags = conditionFlags(condition);
      try {
        return finalisePrediction(enginePredictProducts(reactants, { ...flags, ...opts }));
      } catch (err) {
        return { ok: false, outcome: 'error', predicted: false, noReaction: false, error: { code: 'PREDICTION_FAILED', message: err.message || String(err) } };
      }
    }
    payload = mapping;
  } else if (condition !== null && condition !== undefined) {
    Object.assign(opts, conditionFlags(condition));
  }
  try {
    return finalisePrediction(enginePredictProducts(payload, opts));
  } catch (err) {
    return { ok: false, outcome: 'error', predicted: false, noReaction: false, error: { code: 'PREDICTION_FAILED', message: err.message || String(err) } };
  }
}

function finaliseNetIonic(result) {
  if (!isMapping(result)) {
    return { ok: false, error: { code: 'NET_IONIC_FAILED', message: 'Net ionic derivation returned no result.' } };
  }
  const out = { ...result };
  const net = isMapping(out.net_ionic) ? out.net_ionic : null;
  const equation = (net && net.equation) || out.equation;
  if (equation) out.equation = equation;
  return out;
}

export function netIonic(input) {
  let payload = input;
  if (isMapping(input) && typeof input.equation === 'string') payload = input.equation;
  try {
    return finaliseNetIonic(engineNetIonicEquation(payload));
  } catch (err) {
    return { ok: false, error: { code: 'NET_IONIC_FAILED', message: err.message || String(err) } };
  }
}

// ---------------------------------------------------------------------------
// Oxidation states and stoichiometry
// ---------------------------------------------------------------------------

export function oxidationStates(input) {
  const formula = isMapping(input) ? pick(input, ['formula', 'species', 'input']) : input;
  if (formula === undefined || formula === null) throw new Error('Include a formula or ion.');
  const result = engineAssignOxidationStates(String(formula));
  const out = { ...result };
  const states = result && result.oxidationStates ? result.oxidationStates : result && result.states;
  if (states) out.states = states;
  return out;
}

function normaliseStoichiometry(result) {
  const products = {};
  for (const entry of result.products || []) {
    if (!isMapping(entry)) continue;
    const formula = entry.formula || entry.species;
    let mass = entry.mass;
    if (mass === undefined && isMapping(entry.theoretical)) mass = entry.theoretical.mass;
    if (formula !== undefined && mass !== undefined) products[String(formula)] = Number(mass);
  }
  const excess = {};
  for (const entry of result.excess || []) {
    if (!isMapping(entry)) continue;
    const formula = entry.formula || entry.species;
    const mass = entry.remainingMass !== undefined ? entry.remainingMass : entry.remaining_mass;
    if (formula !== undefined && mass !== undefined) excess[String(formula)] = Number(mass);
  }
  let limiting = result.limitingSpecies !== undefined ? result.limitingSpecies : result.limiting_species;
  if (limiting === undefined || limiting === null) {
    const raw = result.limiting;
    if (Array.isArray(raw)) limiting = raw.length ? raw[0] : null;
    else if (typeof raw === 'string') limiting = raw;
  }
  return {
    ok: true,
    kind: 'stoichiometry',
    equation: result.equation,
    limiting: limiting === undefined ? null : limiting,
    products,
    excess,
    details: result,
  };
}

function normaliseAmounts(amounts) {
  const fixEntry = entry => {
    if (!isMapping(entry)) return entry;
    const mapped = { ...entry };
    if (mapped.amount !== undefined && mapped.value === undefined) {
      mapped.value = mapped.amount;
      delete mapped.amount;
    }
    return mapped;
  };
  if (isMapping(amounts)) {
    const speciesKey = ['species', 'formula', 'substance', 'name', 'atom', 'molecule'].some(key => amounts[key] !== undefined);
    if (speciesKey) return [fixEntry(amounts)];
    const mapped = {};
    for (const [key, value] of Object.entries(amounts)) mapped[key] = isMapping(value) ? fixEntry(value) : value;
    return mapped;
  }
  if (Array.isArray(amounts)) return amounts.map(fixEntry);
  return amounts;
}

export function stoichiometry(input, given) {
  let equation;
  let amounts;
  if (isMapping(input)) {
    equation = input.equation;
    amounts = pick(input, ['given', 'reactants', 'amounts']);
  } else {
    equation = input;
    amounts = given;
  }
  if (!equation) throw new Error('Include a reaction equation.');
  if (amounts === undefined || amounts === null) throw new Error('Include at least one reactant amount.');
  amounts = normaliseAmounts(amounts);
  const result = limitingReagent({ equation, reactants: amounts });
  return normaliseStoichiometry(result);
}

export function percentYield(input, theoretical) {
  let actualValue;
  let theoreticalValue;
  if (isMapping(input)) {
    actualValue = pick(input, ['actual', 'actualYield', 'actual_yield', 'actualMass']);
    theoreticalValue = pick(input, ['theoretical', 'theoreticalYield', 'theoretical_yield', 'theoreticalMass']);
  } else {
    actualValue = input;
    theoreticalValue = theoretical;
  }
  if (actualValue === undefined || theoreticalValue === undefined) throw new Error('Include both actual and theoretical amounts.');
  const result = enginePercentYield({ theoretical: theoreticalValue, actual: actualValue });
  const out = { ...result };
  if (typeof out.percent === 'number') out.value = out.percent;
  return out;
}

// ---------------------------------------------------------------------------
// Acid-base equilibria
// ---------------------------------------------------------------------------

function concentrationFrom(mapping) {
  return pick(mapping, ['C', 'c', 'concentration', 'molarity', 'molarConcentration']);
}

export function strongAcidPH(input, concentration) {
  const mapping = isMapping(input) ? { ...input } : {};
  const value = isMapping(input) ? concentrationFrom(mapping) : concentration;
  const opts = { concentration: value };
  for (const key of ['protons', 'kw', 'decimals', 'temperatureC']) if (mapping[key] !== undefined) opts[key] = mapping[key];
  return engineStrongAcidPH(opts);
}

export function strongBasePH(input, concentration) {
  const mapping = isMapping(input) ? { ...input } : {};
  const value = isMapping(input) ? concentrationFrom(mapping) : concentration;
  const opts = { concentration: value };
  for (const key of ['ohCount', 'kw', 'decimals', 'temperatureC']) if (mapping[key] !== undefined) opts[key] = mapping[key];
  return engineStrongBasePH(opts);
}

export function weakAcidPH(input, ka) {
  if (isMapping(input)) {
    const mapping = { ...input };
    const opts = { concentration: concentrationFrom(mapping) };
    const kaValue = pick(mapping, ['ka', 'Ka']);
    if (kaValue !== undefined) opts.ka = kaValue;
    const pKaValue = pick(mapping, ['pKa', 'pka', 'p_ka']);
    if (pKaValue !== undefined) opts.pKa = pKaValue;
    for (const key of ['kw', 'decimals', 'temperatureC', 'strong', 'formula', 'name', 'id']) if (mapping[key] !== undefined) opts[key] = mapping[key];
    return engineWeakAcidPH(opts);
  }
  const opts = { concentration: input };
  if (ka !== undefined) opts.ka = ka;
  return engineWeakAcidPH(opts);
}

export function weakBasePH(input, kb) {
  if (isMapping(input)) {
    const mapping = { ...input };
    const opts = { concentration: concentrationFrom(mapping) };
    const kbValue = pick(mapping, ['kb', 'Kb']);
    if (kbValue !== undefined) opts.kb = kbValue;
    const pKbValue = pick(mapping, ['pKb', 'pkb', 'p_kb']);
    if (pKbValue !== undefined) opts.pKb = pKbValue;
    for (const key of ['kw', 'decimals', 'temperatureC', 'formula', 'name', 'id']) if (mapping[key] !== undefined) opts[key] = mapping[key];
    return engineWeakBasePH(opts);
  }
  const opts = { concentration: input };
  if (kb !== undefined) opts.kb = kb;
  return engineWeakBasePH(opts);
}

export function bufferPH(input, base, pKa) {
  const mapping = isMapping(input) ? { ...input } : {};
  let acidValue;
  let baseValue;
  let pKaValue;
  let kaValue;
  if (isMapping(input)) {
    acidValue = pick(mapping, ['acid', 'acidConcentration', 'acid_concentration', 'HA']);
    baseValue = pick(mapping, ['base', 'conjugateBase', 'conjugate_base', 'conjugateBaseConcentration', 'conjugate_base_concentration', 'A-']);
    pKaValue = pick(mapping, ['pKa', 'pka', 'p_ka']);
    kaValue = pick(mapping, ['ka', 'Ka']);
  } else {
    acidValue = input;
    baseValue = base;
    pKaValue = pKa;
  }
  const opts = {};
  if (acidValue !== undefined) opts.acidConcentration = acidValue;
  if (baseValue !== undefined) opts.conjugateBaseConcentration = baseValue;
  if (pKaValue !== undefined) opts.pKa = pKaValue;
  if (kaValue !== undefined) opts.ka = kaValue;
  for (const key of ['kw', 'decimals', 'temperatureC', 'bufferIndex']) if (mapping[key] !== undefined) opts[key] = mapping[key];
  return engineBufferPH(opts);
}

export function titrationStrong(input, acidVolumeML, baseConcentration, baseVolumeML) {
  const mapping = isMapping(input) ? { ...input } : {};
  let acidConc;
  let acidVol;
  let baseConc;
  let baseVol;
  if (isMapping(input)) {
    acidConc = pick(mapping, ['Ca', 'acidConcentration', 'acid_concentration', 'acid']);
    acidVol = pick(mapping, ['Va', 'acidVolumeML', 'acid_volume_ml', 'acidVolume']);
    baseConc = pick(mapping, ['Cb', 'baseConcentration', 'base_concentration', 'base']);
    baseVol = pick(mapping, ['Vb', 'baseVolumeML', 'base_volume_ml', 'baseVolume']);
  } else {
    acidConc = input;
    acidVol = acidVolumeML;
    baseConc = baseConcentration;
    baseVol = baseVolumeML;
  }
  const opts = {
    acidConcentration: acidConc,
    acidVolumeML: acidVol,
    baseConcentration: baseConc,
    baseVolumeML: baseVol,
  };
  for (const key of ['kw', 'decimals', 'temperatureC', 'volumeUnit', 'ohCount']) if (mapping[key] !== undefined) opts[key] = mapping[key];
  return mixStrongAcidBase(opts);
}

// ---------------------------------------------------------------------------
// Electrochemistry
// ---------------------------------------------------------------------------

export function eCell(input, anode) {
  let cathodeValue;
  let anodeValue;
  let temperature;
  let cellNotation;
  if (isMapping(input)) {
    cathodeValue = pick(input, ['cathode', 'cathodeHalf', 'cathode_half', 'reduction']);
    anodeValue = pick(input, ['anode', 'anodeHalf', 'anode_half', 'oxidation']);
    cellNotation = pick(input, ['cell', 'cellNotation', 'cell_notation', 'notation']);
    temperature = pick(input, ['T', 'temperature', 'temperatureK', 'temperature_k']);
  } else {
    cathodeValue = input;
    anodeValue = anode;
    if (typeof input === 'string' && (anode === undefined || anode === null) && (input.includes('||') || input.includes('‖'))) {
      cellNotation = input;
      cathodeValue = undefined;
      anodeValue = undefined;
    }
  }
  let result;
  if (cellNotation !== undefined && cellNotation !== null && cellNotation !== '') {
    const notation = String(cellNotation).replace(/‖/g, '||');
    result = temperature !== undefined && temperature !== null
      ? engineCellFromNotation(notation, temperature)
      : engineCellFromNotation(notation);
  } else {
    result = temperature !== undefined
      ? engineCellPotential(cathodeValue, anodeValue, temperature)
      : engineCellPotential(cathodeValue, anodeValue);
  }
  const out = { ...result };
  if (typeof out.E0_cell_V === 'number') {
    out.value = out.E0_cell_V;
    out.E = out.E0_cell_V;
  }
  return out;
}

export function nernst(input, n, Q, temperature) {
  let params;
  if (isMapping(input)) {
    params = {
      E0: pick(input, ['E0', 'E0_V', 'E0_cell_V', 'standardPotential']),
      n: pick(input, ['n', 'n_electrons', 'electrons']),
      Q: pick(input, ['Q', 'q', 'reactionQuotient']),
      T: pick(input, ['T', 'T_K', 'temperature', 'temperatureK'], T_STD_K),
    };
    for (const key of ['equation', 'concentrations']) if (input[key] !== undefined) params[key] = input[key];
  } else {
    params = { E0: input, n, Q, T: temperature !== undefined ? temperature : T_STD_K };
  }
  const result = engineNernst(params);
  const out = { ...result };
  if (typeof out.E_V === 'number') {
    out.value = out.E_V;
    out.E = out.E_V;
  }
  return out;
}

export function faraday(input, timeS, electrons, molarMass) {
  let params;
  if (isMapping(input)) {
    params = {
      current_A: pick(input, ['current', 'current_A', 'currentA', 'I']),
      n: pick(input, ['electrons', 'n', 'electronCount']),
      molarMass_g_per_mol: pick(input, ['molarMass', 'molar_mass', 'molarMass_g_per_mol', 'M']),
    };
    if (pick(input, ['time_s', 'timeS']) !== undefined) {
      params.time_s = pick(input, ['time_s', 'timeS']);
    } else if (input.time !== undefined) {
      params.time = input.time;
      params.time_unit = pick(input, ['timeUnit', 'time_unit'], 's');
    } else if (pick(input, ['minutes', 'time_min']) !== undefined) {
      params.time_min = pick(input, ['minutes', 'time_min']);
    } else if (pick(input, ['hours', 'time_h']) !== undefined) {
      params.time_h = pick(input, ['hours', 'time_h']);
    }
    for (const key of ['charge_C', 'charge', 'moles', 'moles_electrons', 'mass_g', 'mass']) {
      if (input[key] !== undefined) params[key] = input[key];
    }
  } else {
    params = { current_A: input, time_s: timeS, n: electrons, molarMass_g_per_mol: molarMass };
  }
  const result = engineFaraday(params);
  const out = { ...result };
  if (typeof out.mass_g === 'number') {
    out.value = out.mass_g;
    out.mass = out.mass_g;
  }
  return out;
}

// ---------------------------------------------------------------------------
// Thermochemistry
// ---------------------------------------------------------------------------

function formationLookup(formation) {
  const table = {};
  for (const [key, value] of Object.entries(formation)) {
    const numeric = Number(value);
    if (Number.isFinite(numeric)) table[cleanFormulaKey(key)] = numeric;
  }
  return table;
}

export function hess(input, formation) {
  let equation;
  let terms;
  let target;
  let formationValues = formation;
  if (isMapping(input)) {
    equation = pick(input, ['equation', 'reaction']);
    terms = pick(input, ['terms']);
    target = pick(input, ['target']);
    if (formationValues === undefined) formationValues = pick(input, ['formation', 'enthalpies', 'formationEnthalpies']);
  } else {
    equation = input;
  }
  if (terms !== undefined && terms !== null) {
    const result = engineHessLaw(terms, target);
    const out = { ...result };
    if (typeof out.dH_kJ === 'number') out.value = out.dH_kJ;
    return out;
  }
  if (!equation) throw new Error('Include a reaction equation or a list of thermochemical terms.');
  if (!isMapping(formationValues)) throw new Error('Include standard enthalpies of formation keyed by formula.');
  const table = formationLookup(formationValues);
  const balanced = balanceReaction(String(equation));
  const reactants = balanced.reactants || [];
  const products = balanced.products || [];
  const coefficients = (balanced.coefficients || []).map(Number);
  if (!reactants.length || !products.length || coefficients.length !== reactants.length + products.length) {
    throw new Error('The reaction could not be balanced for Hess\'s law.');
  }
  let sumReactants = 0;
  for (let i = 0; i < reactants.length; i++) {
    const key = cleanFormulaKey(reactants[i]);
    if (!(key in table)) throw new Error(`Missing standard enthalpy of formation for ${reactants[i]}.`);
    sumReactants += coefficients[i] * table[key];
  }
  let sumProducts = 0;
  const offset = reactants.length;
  for (let i = 0; i < products.length; i++) {
    const key = cleanFormulaKey(products[i]);
    if (!(key in table)) throw new Error(`Missing standard enthalpy of formation for ${products[i]}.`);
    sumProducts += coefficients[offset + i] * table[key];
  }
  const deltaH = round9(sumProducts - sumReactants);
  const equationText = balanced.equation || String(equation);
  return {
    ok: true,
    tool: 'hess',
    equation: equationText,
    value: deltaH,
    dH_kJ: deltaH,
    steps: [
      { rule: 'Balance the reaction', detail: equationText },
      { rule: "Hess's law from formation enthalpies", detail: 'ΔH° = Σ ν ΔHf°(products) − Σ ν ΔHf°(reactants)' },
      { rule: 'Substitute', detail: `ΔH° = (${sumProducts}) − (${sumReactants}) = ${deltaH} kJ/mol` },
    ],
    summary: `ΔH° = ${deltaH} kJ/mol`,
  };
}

export function qCalorimetry(input, c, deltaT) {
  const params = {};
  if (isMapping(input)) {
    const mapping = input;
    const candidates = {
      mass_g: pick(mapping, ['mass', 'mass_g', 'm']),
      cp_J_per_g_K: pick(mapping, ['c', 'cp', 'cp_J_per_g_K', 'specificHeat']),
      delta_T_K: pick(mapping, ['deltaT', 'delta_T', 'delta_T_K', 'deltaT_K', 'dT']),
      q_J: pick(mapping, ['q', 'q_J', 'heat']),
      heat_capacity_J_per_K: pick(mapping, ['heatCapacity', 'heat_capacity', 'heat_capacity_J_per_K', 'C']),
    };
    for (const [key, value] of Object.entries(candidates)) if (value !== undefined) params[key] = value;
  } else {
    if (input !== undefined) params.mass_g = input;
    if (c !== undefined) params.cp_J_per_g_K = c;
    if (deltaT !== undefined) params.delta_T_K = deltaT;
  }
  const result = engineCalorimetry(params);
  const out = { ...result };
  if (typeof out.q_J === 'number') out.value = out.q_J;
  return out;
}

export function gibbs(input, dS, temperature) {
  let dH;
  let dSValue;
  let tValue;
  if (isMapping(input)) {
    dH = pick(input, ['dH', 'dH_kJ', 'deltaH', 'delta_h']);
    dSValue = pick(input, ['dS', 'dS_J_per_mol_K', 'dS_J_per_K', 'deltaS']);
    tValue = pick(input, ['T', 'T_K', 'temperature'], T_STD_K);
  } else {
    dH = input;
    dSValue = dS;
    tValue = temperature !== undefined ? temperature : T_STD_K;
  }
  const result = gibbsFromDeltaHDeltaS(dH, dSValue, tValue);
  const out = { ...result };
  if (typeof out.dG_kJ === 'number') out.value = out.dG_kJ;
  return out;
}

export function equilibriumFromGibbs(input, temperature) {
  let dG;
  let tValue;
  if (isMapping(input)) {
    dG = pick(input, ['dG', 'dG_kJ', 'deltaG', 'delta_g']);
    tValue = pick(input, ['T', 'T_K', 'temperature'], T_STD_K);
  } else {
    dG = input;
    tValue = temperature !== undefined ? temperature : T_STD_K;
  }
  const dGValue = number(dG, 'dG');
  const tValueK = number(tValue, 'T');
  if (tValueK <= 0) throw new Error('Temperature must be positive (in kelvin).');
  const lnK = -dGValue * 1000 / (R_GAS_J_PER_MOL_K * tValueK);
  const kValue = Math.exp(lnK);
  return {
    ok: true,
    tool: 'equilibrium_from_gibbs',
    value: kValue,
    K: kValue,
    lnK,
    dG_kJ: dGValue,
    T_K: tValueK,
    steps: [
      { rule: 'Gibbs energy and equilibrium', detail: 'ΔG° = −RT ln K' },
      { rule: 'Solve for K', detail: 'K = exp(−ΔG° / (RT))' },
      { rule: 'Substitute', detail: `K = exp(−(${dGValue}×1000)/(${R_GAS_J_PER_MOL_K}×${tValueK})) = ${kValue.toPrecision(6)}` },
    ],
    summary: `K = ${kValue.toPrecision(6)} at ${tValueK} K`,
  };
}

export function gibbsFromK(input, temperature) {
  let kValue;
  let tValue;
  if (isMapping(input)) {
    kValue = pick(input, ['K', 'k', 'equilibriumConstant']);
    tValue = pick(input, ['T', 'T_K', 'temperature'], T_STD_K);
  } else {
    kValue = input;
    tValue = temperature !== undefined ? temperature : T_STD_K;
  }
  const kNumber = number(kValue, 'K');
  const tNumber = number(tValue, 'T');
  if (kNumber <= 0) throw new Error('Equilibrium constant K must be positive.');
  if (tNumber <= 0) throw new Error('Temperature must be positive (in kelvin).');
  const deltaG = -R_GAS_J_PER_MOL_K * tNumber * Math.log(kNumber) / 1000;
  return {
    ok: true,
    tool: 'gibbs_from_k',
    value: deltaG,
    dG_kJ: deltaG,
    K: kNumber,
    T_K: tNumber,
    steps: [
      { rule: 'Relation between ΔG° and K', detail: 'ΔG° = −RT ln K' },
      { rule: 'Substitute', detail: `ΔG° = −(${R_GAS_J_PER_MOL_K})(${tNumber}) ln(${kNumber}) = ${deltaG.toPrecision(6)} kJ/mol` },
    ],
    summary: `ΔG° = ${deltaG.toPrecision(6)} kJ/mol`,
  };
}

export function cellPotentialFromGibbs(input, n) {
  let dG;
  let nValue;
  if (isMapping(input)) {
    dG = pick(input, ['dG', 'dG_kJ', 'deltaG', 'delta_g']);
    nValue = pick(input, ['n', 'electrons', 'nElectrons']);
  } else {
    dG = input;
    nValue = n;
  }
  const dGValue = number(dG, 'dG');
  const nNumber = number(nValue, 'n');
  if (nNumber <= 0) throw new Error('n (electrons) must be positive.');
  const potential = -dGValue * 1000 / (nNumber * FARADAY_C_PER_MOL);
  return {
    ok: true,
    tool: 'cell_potential_from_gibbs',
    value: potential,
    E: potential,
    E_V: potential,
    dG_kJ: dGValue,
    n: nNumber,
    steps: [
      { rule: 'Gibbs energy and cell potential', detail: 'ΔG° = −nFE°' },
      { rule: 'Solve for E°', detail: 'E° = −ΔG° / (nF)' },
      { rule: 'Substitute', detail: `E° = −(${dGValue}×1000)/(${nNumber}×${FARADAY_C_PER_MOL}) = ${potential.toPrecision(6)} V` },
    ],
    summary: `E° = ${potential.toPrecision(6)} V`,
  };
}

// ---------------------------------------------------------------------------
// Snake_case aliases matching the Python engine
// ---------------------------------------------------------------------------

export const empirical_formula = empiricalFormula;
export const molecular_formula = molecularFormula;
export const hydrate_formula = hydrateFormula;
export const hydrateFromMassLoss = hydrateFormula;
export const predict_products = predictProducts;
export const predictReaction = predictProducts;
export const netIonicEquation = netIonic;
export const net_ionic_equation = netIonic;
export const net_ionic = netIonic;
export const oxidation_states = oxidationStates;
export const assignOxidationStates = oxidationStates;
export const solveStoichiometry = stoichiometry;
export const stoichiometryFor = stoichiometry;
export const percent_yield = percentYield;
export const strong_acid_ph = strongAcidPH;
export const strong_acids_ph = strongAcidPH;
export const strong_base_ph = strongBasePH;
export const weak_acid_ph = weakAcidPH;
export const weak_base_ph = weakBasePH;
export const buffer_ph = bufferPH;
export const titration_strong_ph = titrationStrong;
export const titration_strong = titrationStrong;
export const titration_ph = titrationStrong;
export const cellPotential = eCell;
export const standardCellPotential = eCell;
export const eCellFromPotentials = eCell;
export const e_cell = eCell;
export const nernstEquation = nernst;
export const nernstPotential = nernst;
export const nernst_equation = nernst;
export const faradayLaw = faraday;
export const electrolysisMass = faraday;
export const faraday_law = faraday;
export const electrolysis_mass = faraday;
export const hessLaw = hess;
export const hess_law = hess;
export const reactionEnthalpy = hess;
export const q_calorimetry = qCalorimetry;
export const calorimetry = qCalorimetry;
export const heatGain = qCalorimetry;
export const gibbsFreeEnergy = gibbs;
export const gibbs_free_energy = gibbs;
export const deltaG = gibbs;
export const delta_g = gibbs;
export const equilibrium_from_gibbs = equilibriumFromGibbs;
export const kFromGibbs = equilibriumFromGibbs;
export const gibbs_from_k = gibbsFromK;
export const deltaGFromK = gibbsFromK;
export const cell_potential_from_gibbs = cellPotentialFromGibbs;
export const eFromGibbs = cellPotentialFromGibbs;

export default {
  R_GAS_J_PER_MOL_K,
  FARADAY_C_PER_MOL,
  T_STD_K,
  empiricalFormula,
  molecularFormula,
  hydrateFormula,
  predictProducts,
  netIonic,
  oxidationStates,
  stoichiometry,
  percentYield,
  strongAcidPH,
  strongBasePH,
  weakAcidPH,
  weakBasePH,
  bufferPH,
  titrationStrong,
  eCell,
  nernst,
  faraday,
  hess,
  qCalorimetry,
  gibbs,
  equilibriumFromGibbs,
  gibbsFromK,
  cellPotentialFromGibbs,
};
