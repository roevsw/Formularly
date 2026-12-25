/**
 * Reaction stoichiometry.
 *
 * Given a balanced equation (or an equation that can be balanced exactly) this
 * module converts between grams, moles, particles and litres of gas for any
 * species, finds the limiting reagent, reports the excess left over, and
 * computes theoretical, actual and percentage yields. Every result carries a
 * worked step trace and is JSON-serialisable.
 *
 * Main entry points:
 *   stoichiometry({ equation, given, find, ... })
 *   limitingReagent({ equation, reactants, product, actualYield, ... })
 *   massMass / massVolume / volumeVolume / moleMole / ... convenience wrappers
 *   percentYield({ theoretical, actual })
 */

import { AVOGADRO, DEFAULT_SIG_FIGS } from './atomic-weights.js';
import { StoichiometryError } from './errors.js';
import { formatSignificant } from './format.js';
import { molarMassValue, parseFormula } from './formula.js';
import {
  baseUnitForKind, formatInputQuantity, parseQuantity, quantityToMoles,
  resolveGasConditions, resolveKind, resolveUnit,
} from './quantities.js';
import { balanceEquation, parseEquation } from './equation.js';

function fmt(value, sigFigs = 4) {
  return formatSignificant(value, sigFigs, { trim: true });
}

function termParsed(term) {
  return {
    formula: term.formula,
    elements: term.elements,
    charge: term.charge,
    atoms: term.atoms,
    electrons: term.electrons,
    key: term.key,
    atomCount: term.atoms.reduce((sum, a) => sum + a.count, 0),
  };
}

function describeBalance(balance) {
  const parts = [];
  for (const [el, value] of Object.entries(balance.elements)) {
    if (value !== 0) parts.push(`${el}: ${value > 0 ? '+' : ''}${fmt(value)}`);
  }
  if (balance.charge !== 0) parts.push(`charge: ${balance.charge > 0 ? '+' : ''}${fmt(balance.charge)}`);
  return parts.length ? parts.join(', ') : 'atoms do not balance';
}

function prepareEquation(equation, autoBalance = true) {
  if (equation == null || String(equation).trim() === '') {
    throw new StoichiometryError('Missing reaction equation.');
  }
  const parsed = parseEquation(equation);
  if (parsed.balanced) return { eq: parsed, wasBalanced: true };
  if (autoBalance === false) {
    throw new StoichiometryError(
      `The equation is not balanced (${describeBalance(parsed.balance)}). Balance it first or allow automatic balancing.`,
    );
  }
  const eq = balanceEquation(equation);
  return { eq, wasBalanced: false };
}

function matchTerm(terms, speciesInput, side = null, role = 'species') {
  let name;
  if (speciesInput && typeof speciesInput === 'object') {
    name = speciesInput.species ?? speciesInput.formula ?? speciesInput.name;
  } else {
    name = speciesInput;
  }
  if (name == null || String(name).trim() === '') {
    throw new StoichiometryError(`Missing ${role} species.`);
  }
  let parsed;
  try {
    parsed = parseFormula(String(name));
  } catch (error) {
    throw new StoichiometryError(`Could not parse species "${name}": ${error.message}`);
  }
  let candidates = terms.filter(t => t.key === parsed.key);
  if (side) candidates = candidates.filter(t => t.side === side);
  if (!candidates.length) {
    const available = terms.map(t => `${t.formula}${t.state ? `(${t.state})` : ''}`).join(', ');
    throw new StoichiometryError(`Species "${name}" is not in the equation (available species: ${available}).`);
  }
  if (candidates.length > 1) {
    throw new StoichiometryError(
      `Species "${name}" appears on both sides of the equation; add side: "reactant" or side: "product".`,
    );
  }
  return candidates[0];
}

function parseGivenSpec(given, input = {}) {
  const defaultKind = input.givenKind ?? 'mass';
  if (given && typeof given === 'object' && given.normalized === true) {
    const species = input.givenSpecies ?? input.species ?? null;
    if (!species) throw new StoichiometryError('A quantity was supplied without naming its species.');
    return { species, quantity: given };
  }
  if (typeof given === 'string') {
    const m = given.match(/^\s*([^:]+?)\s*:\s*(.+)$/s);
    if (m) {
      return { species: m[1].trim(), quantity: parseQuantity(m[2].trim(), { defaultKind }) };
    }
    const quantity = parseQuantity(given, { defaultKind });
    const species = quantity.species ?? input.givenSpecies ?? input.species ?? null;
    if (!species) throw new StoichiometryError('Name the species, e.g. { species: "H2", mass: 4.0 } or "H2: 4.0 g".');
    return { species, quantity };
  }
  if (given && typeof given === 'object') {
    const species = given.species ?? given.formula ?? given.substance ?? given.name
      ?? input.givenSpecies ?? input.species ?? null;
    if (!species) throw new StoichiometryError('The given amount must name a species, e.g. species: "H2".');
    let quantity;
    if (given.quantity !== undefined) {
      quantity = parseQuantity(given.quantity, {
        defaultKind: given.kind ?? defaultKind,
        unit: given.unit,
        species,
      });
    } else {
      quantity = parseQuantity(given, { defaultKind: given.kind ?? defaultKind, species });
    }
    return { species, quantity };
  }
  throw new StoichiometryError('Could not understand the given amount. Use { species: "H2", mass: 4.0 } or "4.0 g".');
}

function parseFindSpec(findInput, defaultKind = 'mass') {
  if (findInput == null) throw new StoichiometryError('Missing target species (find: "H2O").');
  let species;
  let kindOrUnit = null;
  let explicitUnit = null;
  if (typeof findInput === 'string') {
    const m = findInput.match(/^\s*(.+?)\s*:\s*([A-Za-z%]+)\s*$/);
    if (m) {
      species = m[1].trim();
      kindOrUnit = m[2].trim();
    } else {
      species = findInput.trim();
    }
  } else if (typeof findInput === 'object') {
    species = findInput.species ?? findInput.formula ?? findInput.name;
    explicitUnit = findInput.unit ?? null;
    if (explicitUnit == null) kindOrUnit = findInput.kind ?? findInput.quantity ?? findInput.as ?? null;
  } else {
    throw new StoichiometryError('The target must be a species name or { species, kind } object.');
  }
  if (!species) throw new StoichiometryError('The target must name a species.');

  let unitSpec = null;
  if (explicitUnit != null) {
    unitSpec = resolveUnit(explicitUnit);
    if (!unitSpec) throw new StoichiometryError(`Unknown target unit "${explicitUnit}".`);
  } else if (kindOrUnit != null) {
    unitSpec = resolveUnit(kindOrUnit);
    if (!unitSpec) {
      const kind = resolveKind(kindOrUnit);
      if (!kind) throw new StoichiometryError(`Unknown target quantity kind "${kindOrUnit}".`);
      unitSpec = resolveUnit(baseUnitForKind(kind));
    }
  } else {
    const kind = resolveKind(defaultKind);
    if (!kind) throw new StoichiometryError(`Unknown target quantity kind "${defaultKind}".`);
    unitSpec = resolveUnit(baseUnitForKind(kind));
  }

  return {
    species,
    kind: unitSpec.kind,
    unit: unitSpec.canonical,
    factor: unitSpec.factor,
  };
}

function breakdownFor(moles, term, options = {}) {
  const gas = resolveGasConditions(options);
  const M = term.molarMass ?? molarMassValue(termParsed(term));
  return {
    moles,
    mass: moles * M,
    particles: moles * AVOGADRO,
    volume: moles * gas.molarVolume,
    molarMass: M,
    gas: {
      temperatureK: gas.temperatureK,
      pressureAtm: gas.pressureAtm,
      molarVolume: gas.molarVolume,
    },
  };
}

function normalizeReactants(reactantsInput, input) {
  const defaultKind = input.givenKind ?? 'mass';
  const out = [];
  if (Array.isArray(reactantsInput)) {
    for (const entry of reactantsInput) {
      if (typeof entry === 'string') {
        const m = entry.match(/^\s*([^:]+?)\s*:\s*(.+)$/s);
        if (m) {
          out.push({ species: m[1].trim(), quantity: parseQuantity(m[2].trim(), { defaultKind }) });
        } else {
          const quantity = parseQuantity(entry, { defaultKind });
          if (!quantity.species) {
            throw new StoichiometryError(`Reactant "${entry}" must name a species and amount, e.g. "H2: 10.0 g" or "10.0 g H2".`);
          }
          out.push({ species: quantity.species, quantity });
        }
      } else if (entry && typeof entry === 'object') {
        out.push(parseGivenSpec(entry, input));
      } else {
        throw new StoichiometryError(`Could not understand reactant entry ${JSON.stringify(entry)}.`);
      }
    }
  } else if (reactantsInput && typeof reactantsInput === 'object') {
    for (const [species, value] of Object.entries(reactantsInput)) {
      if (typeof value === 'number' || typeof value === 'string') {
        out.push({ species, quantity: parseQuantity(value, { defaultKind }) });
      } else if (value && typeof value === 'object') {
        if (value.species || value.formula) {
          out.push(parseGivenSpec({ ...value, species: value.species ?? value.formula ?? species }, input));
        } else {
          out.push({ species, quantity: parseQuantity(value, { defaultKind }) });
        }
      } else {
        throw new StoichiometryError(`Could not understand the amount for "${species}".`);
      }
    }
  } else {
    throw new StoichiometryError('reactants must be an array of { species, ... } or an object mapping species to amounts.');
  }
  if (!out.length) throw new StoichiometryError('At least one reactant amount is required.');
  return out;
}

// ---------------------------------------------------------------------------
// Single-amount stoichiometry
// ---------------------------------------------------------------------------
export function stoichiometry(input) {
  if (!input || typeof input !== 'object') {
    throw new StoichiometryError('stoichiometry expects an input object with equation, given and find.');
  }

  if (input.reactants !== undefined || input.limiting === true || Array.isArray(input.given)) {
    if (Array.isArray(input.given) && input.given.length === 1 && input.reactants === undefined && input.limiting !== true) {
      input = { ...input, given: input.given[0] };
    } else {
      const reactants = input.reactants ?? input.given;
      return limitingReagent({ ...input, reactants, given: undefined });
    }
  }

  const { eq, wasBalanced } = prepareEquation(input.equation, input.autoBalance !== false);
  const givenInput = input.given;
  if (givenInput == null) throw new StoichiometryError('Missing given amount (given: { species, mass } or "4.0 g").');
  const givenSpec = parseGivenSpec(givenInput, input);
  const givenSide = givenInput && typeof givenInput === 'object' ? givenInput.side ?? null : null;
  const givenTerm = matchTerm(eq.terms, givenSpec.species, givenSide, 'given');
  const givenQ = givenSpec.quantity;
  const givenMoles = quantityToMoles(givenQ, termParsed(givenTerm), input).moles;

  const findInput = input.find ?? input.target ?? input.product;
  if (findInput == null) throw new StoichiometryError('Missing target species (find: "H2O").');
  const findSpec = parseFindSpec(findInput, input.findKind ?? 'mass');
  const targetSide = findInput && typeof findInput === 'object' ? findInput.side ?? null : null;
  const targetTerm = matchTerm(eq.terms, findSpec.species, targetSide, 'target');

  const sigFigs = input.sigFigs ?? DEFAULT_SIG_FIGS;
  const moleRatio = targetTerm.coefficient / givenTerm.coefficient;
  const targetMoles = givenMoles * moleRatio;
  const givenBreak = breakdownFor(givenMoles, givenTerm, input);
  const targetBreak = breakdownFor(targetMoles, targetTerm, input);
  const targetBase = targetBreak[findSpec.kind];
  const outValue = targetBase / findSpec.factor;
  const formatted = `${formatSignificant(outValue, sigFigs)} ${findSpec.unit}`;
  const givenText = formatInputQuantity(givenQ);
  const M_given = fmt(givenTerm.molarMass, 5);
  const M_target = fmt(targetTerm.molarMass, 5);

  const steps = [];
  steps.push({
    step: 1,
    title: 'Balance the equation',
    detail: wasBalanced
      ? `The equation is already balanced: ${eq.equation}`
      : `Balanced equation: ${eq.equation} (coefficients completed from the unbalanced input).`,
  });
  steps.push({
    step: 2,
    title: 'Molar masses',
    detail: `M(${givenTerm.formula}) = ${M_given} g/mol; M(${targetTerm.formula}) = ${M_target} g/mol.`,
  });
  if (givenQ.kind === 'mass') {
    steps.push({
      step: 3,
      title: 'Convert the given amount to moles',
      detail: `n(${givenTerm.formula}) = m / M = ${givenText} ÷ ${M_given} g/mol = ${fmt(givenMoles)} mol`,
    });
  } else if (givenQ.kind === 'moles') {
    steps.push({
      step: 3,
      title: 'Amount in moles',
      detail: `n(${givenTerm.formula}) = ${givenText} = ${fmt(givenMoles)} mol`,
    });
  } else if (givenQ.kind === 'particles') {
    steps.push({
      step: 3,
      title: 'Convert particles to moles',
      detail: `n(${givenTerm.formula}) = N / N_A = ${givenText} ÷ 6.02214076×10^23 mol⁻¹ = ${fmt(givenMoles)} mol`,
    });
  } else {
    const gas = givenBreak.gas;
    steps.push({
      step: 3,
      title: 'Convert gas volume to moles',
      detail: `n(${givenTerm.formula}) = PV / RT = ${fmt(givenMoles)} mol at ${fmt(gas.temperatureK, 5)} K and ${fmt(gas.pressureAtm, 5)} atm`,
    });
  }
  steps.push({
    step: 4,
    title: 'Apply the mole ratio',
    detail: `n(${targetTerm.formula}) = n(${givenTerm.formula}) × (${targetTerm.coefficient} mol ${targetTerm.formula} / ${givenTerm.coefficient} mol ${givenTerm.formula}) = ${fmt(targetMoles)} mol`,
  });
  if (findSpec.kind === 'mass') {
    const rawOut = formatSignificant(targetBreak.mass, Math.max(sigFigs + 2, 5), { trim: true });
    steps.push({
      step: 5,
      title: 'Convert moles to the requested mass',
      detail: `m(${targetTerm.formula}) = n × M = ${fmt(targetMoles)} mol × ${M_target} g/mol = ${rawOut} g → ${formatted}`,
    });
  } else if (findSpec.kind === 'moles') {
    steps.push({ step: 5, title: 'Requested amount', detail: `n(${targetTerm.formula}) = ${formatted}` });
  } else if (findSpec.kind === 'particles') {
    steps.push({
      step: 5,
      title: 'Convert moles to particles',
      detail: `N = n × N_A = ${fmt(targetMoles)} mol × 6.02214076×10^23 mol⁻¹ = ${formatted}`,
    });
  } else {
    const gas = targetBreak.gas;
    steps.push({
      step: 5,
      title: 'Convert moles to gas volume',
      detail: `V = nRT / P = ${fmt(targetMoles)} mol × 0.082057366 L·atm·mol⁻¹·K⁻¹ × ${fmt(gas.temperatureK, 5)} K ÷ ${fmt(gas.pressureAtm, 5)} atm = ${formatted}`,
    });
  }

  const assumptions = [];
  if (!wasBalanced) assumptions.push('Coefficients were completed automatically from the unbalanced equation.');
  if (findSpec.kind === 'volume') {
    const gas = targetBreak.gas;
    assumptions.push(`Gas volume assumes ideal-gas behaviour at ${fmt(gas.temperatureK, 5)} K and ${fmt(gas.pressureAtm, 5)} atm.`);
    if (targetTerm.state && targetTerm.state !== 'g') {
      assumptions.push(`${targetTerm.formula} is labelled (${targetTerm.state}); the volume is the ideal-gas volume at the stated conditions.`);
    }
  }

  const summary = `${givenText} ${givenTerm.formula} produces ${formatted} ${targetTerm.formula}.`;

  return {
    ok: true,
    kind: 'stoichiometry',
    input,
    equation: eq.equation,
    latex: eq.latex,
    wasBalanced,
    terms: eq.terms,
    reactants: eq.reactants,
    products: eq.products,
    given: {
      species: givenTerm.formula,
      formula: givenTerm.formula,
      side: givenTerm.side,
      coefficient: givenTerm.coefficient,
      molarMass: givenTerm.molarMass,
      quantity: {
        kind: givenQ.kind,
        value: givenQ.originalValue,
        unit: givenQ.originalUnit,
        baseValue: givenQ.value,
        baseUnit: givenQ.unit,
        formatted: givenText,
      },
      moles: givenMoles,
      mass: givenBreak.mass,
      particles: givenBreak.particles,
      volume: givenBreak.volume,
    },
    target: {
      species: targetTerm.formula,
      formula: targetTerm.formula,
      side: targetTerm.side,
      coefficient: targetTerm.coefficient,
      molarMass: targetTerm.molarMass,
      moleRatio,
      moles: targetMoles,
      mass: targetBreak.mass,
      particles: targetBreak.particles,
      volume: targetBreak.volume,
      quantity: {
        kind: findSpec.kind,
        value: outValue,
        unit: findSpec.unit,
        baseValue: targetBase,
        baseUnit: baseUnitForKind(findSpec.kind),
        formatted,
      },
      value: outValue,
      unit: findSpec.unit,
      formatted,
    },
    result: { value: outValue, unit: findSpec.unit, formatted },
    gas: targetBreak.gas,
    steps,
    assumptions,
    summary,
  };
}

// ---------------------------------------------------------------------------
// Limiting reagent and yield
// ---------------------------------------------------------------------------
export function limitingReagent(input) {
  if (!input || typeof input !== 'object') {
    throw new StoichiometryError('limitingReagent expects an input object with equation and reactants.');
  }
  const { eq, wasBalanced } = prepareEquation(input.equation, input.autoBalance !== false);
  const reactantsInput = input.reactants ?? input.given;
  if (reactantsInput == null) {
    throw new StoichiometryError('Missing reactants: pass an array of { species, ... } or an object mapping species to amounts.');
  }
  const entries = normalizeReactants(reactantsInput, input);
  const reactantTerms = eq.terms.filter(t => t.side === 'reactant');
  const productTerms = eq.terms.filter(t => t.side === 'product');
  if (!productTerms.length) throw new StoichiometryError('The equation has no products.');

  const seen = new Set();
  const supplied = entries.map(entry => {
    const term = matchTerm(reactantTerms, entry.species, entry.side ?? null, 'reactant');
    if (seen.has(term.key)) {
      throw new StoichiometryError(`Reactant "${term.formula}" was given more than once; combine the amounts.`);
    }
    seen.add(term.key);
    const q = entry.quantity;
    const initialMoles = quantityToMoles(q, termParsed(term), input).moles;
    return { term, quantity: q, initialMoles, initialMass: initialMoles * term.molarMass };
  });

  for (const s of supplied) s.extent = s.initialMoles / s.term.coefficient;
  const minExtent = Math.min(...supplied.map(s => s.extent));
  const tolerance = 1e-12 * Math.max(1, Math.abs(minExtent));
  for (const s of supplied) s.limiting = Math.abs(s.extent - minExtent) <= tolerance;
  const limitingSupplied = supplied.filter(s => s.limiting);
  const limitingSpecies = limitingSupplied.map(s => s.term.formula);
  const tie = limitingSupplied.length > 1;
  const sigFigs = input.sigFigs ?? DEFAULT_SIG_FIGS;
  const gas = resolveGasConditions(input);

  const reactantSummaries = reactantTerms.map(term => {
    const s = supplied.find(x => x.term.index === term.index);
    if (!s) {
      return {
        species: term.formula,
        formula: term.formula,
        side: 'reactant',
        coefficient: term.coefficient,
        molarMass: term.molarMass,
        given: null,
        initialMoles: null,
        initialMass: null,
        extent: null,
        limiting: false,
        excess: true,
        assumedExcess: true,
        consumedMoles: null,
        consumedMass: null,
        remainingMoles: null,
        remainingMass: null,
        remainingFormatted: null,
      };
    }
    const consumedMoles = term.coefficient * minExtent;
    let remainingMoles = s.initialMoles - consumedMoles;
    if (remainingMoles < 1e-12 * Math.max(1, s.initialMoles)) remainingMoles = 0;
    const remainingMass = remainingMoles * term.molarMass;
    return {
      species: term.formula,
      formula: term.formula,
      side: 'reactant',
      coefficient: term.coefficient,
      molarMass: term.molarMass,
      given: {
        kind: s.quantity.kind,
        value: s.quantity.originalValue,
        unit: s.quantity.originalUnit,
        baseValue: s.quantity.value,
        baseUnit: s.quantity.unit,
        formatted: formatInputQuantity(s.quantity),
      },
      initialMoles: s.initialMoles,
      initialMass: s.initialMass,
      extent: s.extent,
      limiting: s.limiting,
      excess: !s.limiting,
      consumedMoles,
      consumedMass: consumedMoles * term.molarMass,
      remainingMoles,
      remainingMass,
      remainingFormatted: `${formatSignificant(remainingMass, sigFigs)} g`,
    };
  });

  const productSummaries = productTerms.map(term => {
    const theoreticalMoles = term.coefficient * minExtent;
    const theoreticalMass = theoreticalMoles * term.molarMass;
    return {
      species: term.formula,
      formula: term.formula,
      side: 'product',
      coefficient: term.coefficient,
      molarMass: term.molarMass,
      theoretical: {
        moles: theoreticalMoles,
        mass: theoreticalMass,
        particles: theoreticalMoles * AVOGADRO,
        volume: theoreticalMoles * gas.molarVolume,
        formatted: `${formatSignificant(theoreticalMass, sigFigs)} g`,
      },
      moles: theoreticalMoles,
      mass: theoreticalMass,
      formatted: `${formatSignificant(theoreticalMass, sigFigs)} g`,
    };
  });

  const productInput = input.product ?? input.find ?? input.target ?? null;
  let productSpec;
  let selectedTerm;
  if (productInput != null) {
    productSpec = parseFindSpec(productInput, input.findKind ?? 'mass');
    selectedTerm = matchTerm(productTerms, productSpec.species, productInput && typeof productInput === 'object' ? productInput.side ?? null : null, 'product');
  } else {
    productSpec = { species: productTerms[0].formula, kind: 'mass', unit: 'g', factor: 1 };
    selectedTerm = productTerms[0];
  }
  const selectedSummary = productSummaries.find(p => p.species === selectedTerm.formula && p.side === 'product');
  const theoreticalBase = selectedSummary.theoretical[productSpec.kind];
  const theoreticalOutValue = theoreticalBase / productSpec.factor;
  const theoreticalFormatted = `${formatSignificant(theoreticalOutValue, sigFigs)} ${productSpec.unit}`;
  selectedSummary.formatted = theoreticalFormatted;
  selectedSummary.quantity = {
    kind: productSpec.kind,
    value: theoreticalOutValue,
    unit: productSpec.unit,
    baseValue: theoreticalBase,
    baseUnit: baseUnitForKind(productSpec.kind),
    formatted: theoreticalFormatted,
  };

  let yieldResult = null;
  const actualInput = input.actualYield ?? input.actual ?? null;
  const percentInput = input.percentYield ?? null;
  if (actualInput != null) {
    if (selectedSummary.theoretical.moles <= 0) {
      throw new StoichiometryError('Cannot compute a percentage yield when the theoretical yield is zero.');
    }
    const actualQ = parseQuantity(actualInput, { defaultKind: 'mass' });
    const actualMoles = quantityToMoles(actualQ, termParsed(selectedTerm), input).moles;
    const actualMass = actualMoles * selectedTerm.molarMass;
    const percent = (actualMoles / selectedSummary.theoretical.moles) * 100;
    yieldResult = {
      product: selectedTerm.formula,
      theoretical: {
        moles: selectedSummary.theoretical.moles,
        mass: selectedSummary.theoretical.mass,
        formatted: theoreticalFormatted,
      },
      actual: {
        moles: actualMoles,
        mass: actualMass,
        massFormatted: `${formatSignificant(actualMass, sigFigs)} g`,
        quantity: {
          kind: actualQ.kind,
          value: actualQ.originalValue,
          unit: actualQ.originalUnit,
          baseValue: actualQ.value,
          baseUnit: actualQ.unit,
          formatted: formatInputQuantity(actualQ),
        },
      },
      percent,
      percentFormatted: `${formatSignificant(percent, 3)} %`,
      formatted: `${formatSignificant(percent, 3)} %`,
      formula: 'percent yield = (actual yield / theoretical yield) × 100',
      exceedsTheoretical: percent > 100 + 1e-9,
    };
  } else if (percentInput != null) {
    let percent = percentInput;
    if (typeof percent === 'string') {
      const m = percent.match(/^([+-]?(?:\d+(?:\.\d*)?|\.\d+))\s*%?$/);
      if (!m) throw new StoichiometryError(`Could not parse percent yield "${percentInput}".`);
      percent = Number(m[1]);
    }
    if (typeof percent !== 'number' || !Number.isFinite(percent) || percent < 0) {
      throw new StoichiometryError('percentYield must be a non-negative number.');
    }
    const actualMoles = selectedSummary.theoretical.moles * percent / 100;
    const actualMass = actualMoles * selectedTerm.molarMass;
    yieldResult = {
      product: selectedTerm.formula,
      theoretical: {
        moles: selectedSummary.theoretical.moles,
        mass: selectedSummary.theoretical.mass,
        formatted: theoreticalFormatted,
      },
      actual: {
        moles: actualMoles,
        mass: actualMass,
        massFormatted: `${formatSignificant(actualMass, sigFigs)} g`,
        quantity: {
          kind: 'mass',
          value: actualMass,
          unit: 'g',
          baseValue: actualMass,
          baseUnit: 'g',
          formatted: `${formatSignificant(actualMass, sigFigs)} g`,
        },
      },
      percent,
      percentFormatted: `${formatSignificant(percent, 3)} %`,
      formatted: `${formatSignificant(percent, 3)} %`,
      formula: 'percent yield = (actual yield / theoretical yield) × 100',
      exceedsTheoretical: percent > 100 + 1e-9,
    };
  }

  const steps = [];
  steps.push({
    step: 1,
    title: 'Balance the equation',
    detail: wasBalanced
      ? `The equation is already balanced: ${eq.equation}`
      : `Balanced equation: ${eq.equation} (coefficients completed from the unbalanced input).`,
  });
  steps.push({
    step: 2,
    title: 'Molar masses',
    detail: [...reactantTerms, ...productTerms]
      .map(t => `M(${t.formula}) = ${fmt(t.molarMass, 5)} g/mol`).join('; ') + '.',
  });
  const conversionDetails = supplied.map(s => {
    const text = formatInputQuantity(s.quantity);
    if (s.quantity.kind === 'mass') {
      return `n(${s.term.formula}) = ${text} ÷ ${fmt(s.term.molarMass, 5)} g/mol = ${fmt(s.initialMoles)} mol`;
    }
    if (s.quantity.kind === 'moles') return `n(${s.term.formula}) = ${text} = ${fmt(s.initialMoles)} mol`;
    if (s.quantity.kind === 'particles') {
      return `n(${s.term.formula}) = ${text} ÷ 6.02214076×10^23 mol⁻¹ = ${fmt(s.initialMoles)} mol`;
    }
    return `n(${s.term.formula}) = ${fmt(s.initialMoles)} mol (from ${text} of gas)`;
  });
  steps.push({ step: 3, title: 'Convert each reactant to moles', detail: conversionDetails.join('; ') + '.' });
  const extentDetails = supplied.map(s => `ξ(${s.term.formula}) = n / ν = ${fmt(s.initialMoles)} mol ÷ ${s.term.coefficient} = ${fmt(s.extent)} mol`);
  const limitingText = tie
    ? `${limitingSpecies.join(' and ')} are both limiting because their extents are equal (${fmt(minExtent)} mol).`
    : `${limitingSpecies[0]} is the limiting reagent because it has the smallest extent, ξ = ${fmt(minExtent)} mol.`;
  steps.push({
    step: 4,
    title: 'Find the limiting reagent',
    detail: `${extentDetails.join('; ')}. ${limitingText}`,
  });
  steps.push({
    step: 5,
    title: 'Calculate the theoretical yield',
    detail: `n(${selectedTerm.formula}) = ν × ξ = ${selectedTerm.coefficient} × ${fmt(minExtent)} mol = ${fmt(selectedSummary.theoretical.moles)} mol; m = n × M = ${fmt(selectedSummary.theoretical.moles)} mol × ${fmt(selectedTerm.molarMass, 5)} g/mol = ${theoreticalFormatted}`,
  });
  const excessRows = reactantSummaries.filter(r => r.given && !r.limiting);
  if (excessRows.length) {
    steps.push({
      step: 6,
      title: 'Calculate the excess remaining',
      detail: excessRows.map(r => `n(${r.formula}) remaining = ${fmt(r.initialMoles)} − ${r.coefficient} × ${fmt(minExtent)} = ${fmt(r.remainingMoles)} mol; m = ${fmt(r.remainingMoles)} mol × ${fmt(r.molarMass, 5)} g/mol = ${r.remainingFormatted}`).join('; ') + '.',
    });
  } else {
    steps.push({ step: 6, title: 'Excess reactant', detail: 'No excess reactant remains from the supplied amounts.' });
  }
  if (yieldResult) {
    steps.push({
      step: 7,
      title: 'Calculate the percentage yield',
      detail: `percent yield = (actual ÷ theoretical) × 100 = (${fmt(yieldResult.actual.moles)} mol ÷ ${fmt(yieldResult.theoretical.moles)} mol) × 100 = ${yieldResult.percentFormatted}`,
    });
  }

  const assumptions = [];
  if (!wasBalanced) assumptions.push('Coefficients were completed automatically from the unbalanced equation.');
  const assumedExcess = reactantSummaries.filter(r => r.assumedExcess).map(r => r.species);
  if (assumedExcess.length) {
    assumptions.push(`${assumedExcess.join(', ')} ${assumedExcess.length === 1 ? 'was' : 'were'} not given an amount and ${assumedExcess.length === 1 ? 'is' : 'are'} treated as present in excess.`);
  }
  if (productSpec.kind === 'volume') {
    assumptions.push(`Gas volume assumes ideal-gas behaviour at ${fmt(gas.temperatureK, 5)} K and ${fmt(gas.pressureAtm, 5)} atm.`);
  }

  const summary = tie
    ? `${limitingSpecies.join(' and ')} are limiting; theoretical yield of ${selectedTerm.formula} is ${theoreticalFormatted}.`
    : `${limitingSpecies[0]} is limiting; theoretical yield of ${selectedTerm.formula} is ${theoreticalFormatted}.`;

  return {
    ok: true,
    kind: 'limiting-reagent',
    input,
    equation: eq.equation,
    latex: eq.latex,
    wasBalanced,
    terms: eq.terms,
    reactants: reactantSummaries,
    limiting: limitingSpecies,
    limitingSpecies: tie ? null : limitingSpecies[0],
    limitingTied: tie,
    excess: reactantSummaries
      .filter(r => r.given && !r.limiting && r.remainingMoles > 0)
      .map(r => ({
        species: r.species,
        remainingMoles: r.remainingMoles,
        remainingMass: r.remainingMass,
        formatted: r.remainingFormatted,
      })),
    assumedExcess,
    products: productSummaries,
    product: selectedSummary,
    theoreticalYield: {
      ...selectedSummary.theoretical,
      quantity: selectedSummary.quantity,
      formatted: theoreticalFormatted,
    },
    yield: yieldResult,
    steps,
    assumptions,
    summary,
  };
}

// ---------------------------------------------------------------------------
// Percentage yield
// ---------------------------------------------------------------------------
export function percentYield(inputOrTheoretical, actual) {
  let theoretical;
  let actualValue;
  let unit = '';
  if (inputOrTheoretical && typeof inputOrTheoretical === 'object') {
    theoretical = inputOrTheoretical.theoretical ?? inputOrTheoretical.theoreticalYield ?? inputOrTheoretical.theoreticalMass;
    actualValue = inputOrTheoretical.actual ?? inputOrTheoretical.actualYield ?? inputOrTheoretical.actualMass;
    unit = inputOrTheoretical.unit ?? '';
  } else {
    theoretical = inputOrTheoretical;
    actualValue = actual;
  }
  const readNumber = (value) => {
    if (typeof value === 'number') return value;
    if (value && typeof value === 'object') {
      if (typeof value.mass === 'number') return value.mass;
      if (typeof value.moles === 'number') return value.moles;
      if (typeof value.value === 'number') return value.value;
    }
    if (typeof value === 'string') {
      const m = value.match(/^([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)/);
      if (m) return Number(m[1]);
    }
    throw new StoichiometryError(`percentYield could not read a number from ${JSON.stringify(value)}.`);
  };
  theoretical = readNumber(theoretical);
  actualValue = readNumber(actualValue);
  if (!(theoretical > 0)) throw new StoichiometryError('Theoretical yield must be positive.');
  if (!(actualValue >= 0)) throw new StoichiometryError('Actual yield cannot be negative.');
  const percent = (actualValue / theoretical) * 100;
  const formatted = `${formatSignificant(percent, 3)} %`;
  return {
    ok: true,
    kind: 'percent-yield',
    theoretical,
    actual: actualValue,
    unit,
    fraction: actualValue / theoretical,
    percent,
    formatted,
    percentFormatted: formatted,
    exceedsTheoretical: percent > 100 + 1e-9,
    steps: [
      { step: 1, title: 'Percent yield formula', detail: 'percent yield = (actual yield ÷ theoretical yield) × 100' },
      { step: 2, title: 'Substitute', detail: `(${fmt(actualValue, 6)} ÷ ${fmt(theoretical, 6)}) × 100 = ${fmt(percent, 4)} %` },
    ],
  };
}

// ---------------------------------------------------------------------------
// Convenience problem forms
// ---------------------------------------------------------------------------
export const massMass = (input) => stoichiometry({ ...input, givenKind: 'mass', findKind: 'mass' });
export const massVolume = (input) => stoichiometry({ ...input, givenKind: 'mass', findKind: 'volume' });
export const volumeVolume = (input) => stoichiometry({ ...input, givenKind: 'volume', findKind: 'volume' });
export const volumeMass = (input) => stoichiometry({ ...input, givenKind: 'volume', findKind: 'mass' });
export const moleMole = (input) => stoichiometry({ ...input, givenKind: 'moles', findKind: 'moles' });
export const massMole = (input) => stoichiometry({ ...input, givenKind: 'mass', findKind: 'moles' });
export const moleMass = (input) => stoichiometry({ ...input, givenKind: 'moles', findKind: 'mass' });

export default {
  stoichiometry, limitingReagent, percentYield,
  massMass, massVolume, volumeVolume, volumeMass, moleMole, massMole, moleMass,
};
