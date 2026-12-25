/**
 * Complete-ionic and net-ionic equation conversion.
 *
 * Strong electrolytes (soluble salts, strong acids, strong bases) are split
 * into their ions; weak acids/bases, gases, precipitates, water, metals and
 * molecular compounds are kept intact. Ions appearing with equal coefficients
 * on both sides are spectator ions and are cancelled.
 */
import {
  ChemError, parseEquation, parseFormula, chargeSuffix, hillKey,
  toUnicodeFormula, toMhchemFormula,
} from './reaction-formula.js';
import {
  findAcid, findBase, decomposeIonic, solubility, isStrongBase, stateFor,
} from './reaction-ions.js';
import { nameForFormula, namesFor } from './reaction-names.js';

function gcdInt(a, b) {
  a = Math.abs(a); b = Math.abs(b);
  while (b) { const t = a % b; a = b; b = t; }
  return a || 1;
}

function ionFormula(base, charge) {
  return base + chargeSuffix(charge);
}

/** Dissociate one species into ions, or return null if it stays molecular. */
export function dissociateSpecies(parsed) {
  if (parsed.charge !== 0) {
    return [{ base: parsed.skeleton, formula: parsed.formula, charge: parsed.charge, count: 1 }];
  }
  if (parsed.is_electron) return null;
  const phases = parsed.phases || [];
  if (phases.includes('s') || phases.includes('g') || phases.includes('l') || phases.includes('cr')) {
    return null;
  }
  const key = hillKey(parsed.elements, 0);
  // Water and common molecular substances never dissociate in these equations.
  const molecularKeys = new Set(['H2O', 'H2O2', 'NH3', 'CH4', 'CO2', 'CO', 'SO2', 'SO3', 'NO', 'NO2', 'N2O', 'O2', 'O3', 'H2', 'N2', 'F2', 'Cl2', 'Br2', 'I2'].map(f => hillKey(parseFormula(f).elements, 0)));
  if (molecularKeys.has(key)) return null;
  const acid = findAcid(parsed);
  if (acid) {
    if (!acid.strong) return null;
    const terms = [];
    if (acid.h_count > 0) terms.push({ base: 'H', formula: ionFormula('H', 1), charge: 1, count: acid.h_count });
    terms.push({ base: acid.anion, formula: ionFormula(acid.anion, acid.anion_charge), charge: acid.anion_charge, count: 1 });
    return terms;
  }
  const base = findBase(parsed);
  if (base) {
    if (base.molecular) return null;
    if (!isStrongBase(base.cation.formula)) return null;
    const terms = [];
    terms.push({ base: base.cation.formula, formula: ionFormula(base.cation.formula, base.cation.charge), charge: base.cation.charge, count: base.cation_count || 1 });
    terms.push({ base: 'OH', formula: ionFormula('OH', -1), charge: -1, count: base.anion_count || 1 });
    return terms;
  }
  const ionic = decomposeIonic(parsed);
  if (!ionic) return null;
  const sol = solubility(parsed);
  const forceAq = phases.includes('aq');
  const canDissociate = sol.category === 'soluble' || (forceAq && sol.category !== 'insoluble' && sol.category !== 'slightly_soluble');
  if (!canDissociate) return null;
  return [
    { base: ionic.cation.formula, formula: ionFormula(ionic.cation.formula, ionic.cation.charge), charge: ionic.cation.charge, count: ionic.cation_count },
    { base: ionic.anion.formula, formula: ionFormula(ionic.anion.formula, ionic.anion.charge), charge: ionic.anion.charge, count: ionic.anion_count },
  ];
}

function stateSuffix(parsed) {
  if (parsed.phases && parsed.phases.length) return parsed.phases[0];
  const st = stateFor(parsed.formula);
  if (st) return st;
  const sol = solubility(parsed);
  if (sol.category === 'insoluble' || sol.category === 'slightly_soluble') return 's';
  return null;
}

function buildTerms(speciesList, coefficients) {
  const terms = [];
  speciesList.forEach((sp, idx) => {
    const parsed = typeof sp === 'string' ? parseFormula(sp) : sp;
    const coef = coefficients && coefficients[idx] != null
      ? Number(coefficients[idx])
      : (parsed.coefficient != null ? Number(parsed.coefficient) : 1);
    const ions = dissociateSpecies(parsed);
    if (ions) {
      for (const ion of ions) {
        terms.push({
          formula: ion.formula, base: ion.base, charge: ion.charge,
          coeff: coef * ion.count, ion: true, state: null,
          key: `${ion.formula}|${ion.charge}`,
        });
      }
    } else {
      const st = stateSuffix(parsed);
      const formula = parsed.formula + (st ? `(${st})` : '');
      terms.push({
        formula, base: parsed.skeleton, charge: parsed.charge,
        coeff: coef, ion: false, state: st, key: `${parsed.formula}|${parsed.charge}|mol`,
      });
    }
  });
  return terms;
}

function formatTerms(terms, mode) {
  const render = (t) => {
    const f = mode === 'display' ? toUnicodeFormula(t.formula)
      : mode === 'latex' ? toMhchemFormula(t.formula)
        : t.formula;
    return `${t.coeff > 1 ? t.coeff : ''}${f}`;
  };
  return terms.map(render).join(' + ');
}

function equationBundle(leftTerms, rightTerms, arrow = '→', latexArrow = '->') {
  const eq = `${formatTerms(leftTerms, 'equation')} ${arrow} ${formatTerms(rightTerms, 'equation')}`;
  const display = `${formatTerms(leftTerms, 'display')} ${arrow} ${formatTerms(rightTerms, 'display')}`;
  const latex = `\\ce{${formatTerms(leftTerms, 'latex')} ${latexArrow} ${formatTerms(rightTerms, 'latex')}}`;
  return { equation: eq, display, latex };
}

function normaliseInput(input) {
  if (typeof input === 'string') {
    const parsed = parseEquation(input);
    if (!parsed.hasArrow || !parsed.reactants.length || !parsed.products.length) {
      throw new ChemError('Both sides of the equation are required for a net ionic equation.');
    }
    return {
      reactants: parsed.reactants,
      products: parsed.products,
      reactantCoefficients: null,
      productCoefficients: null,
      arrow: parsed.arrow,
      arrow_kind: parsed.arrow_kind,
    };
  }
  if (input && typeof input === 'object') {
    let reactants = input.reactants || [];
    let products = input.products || [];
    if (!reactants.length && input.left) reactants = input.left;
    if (!products.length && input.right) products = input.right;
    let rc = input.reactant_coefficients || input.reactantCoefficients || null;
    let pc = input.product_coefficients || input.productCoefficients || null;
    // Inference result files may store species objects.
    const norm = (list) => list.map(x => (typeof x === 'string' ? x : (x && (x.formula || x.raw)) || String(x)));
    reactants = norm(reactants);
    products = norm(products);
    if (!reactants.length || !products.length) throw new ChemError('Both reactant and product lists are required.');
    return {
      reactants, products,
      reactantCoefficients: rc, productCoefficients: pc,
      arrow: input.arrow || '→',
      arrow_kind: input.arrow_kind || 'rightarrow',
    };
  }
  throw new ChemError('netIonicEquation expects an equation string or a reaction object.');
}

/**
 * Convert a molecular equation to complete-ionic and net-ionic equations.
 */
export function netIonicEquation(input) {
  const norm = normaliseInput(input);
  const leftTerms = buildTerms(norm.reactants, norm.reactantCoefficients);
  const rightTerms = buildTerms(norm.products, norm.productCoefficients);
  const arrow = norm.arrow_kind === 'equilibrium' ? '⇌' : '→';
  const latexArrow = norm.arrow_kind === 'equilibrium' ? '<=>' : '->';

  const anyIons = leftTerms.some(t => t.ion) || rightTerms.some(t => t.ion);
  const complete = equationBundle(leftTerms, rightTerms, arrow, latexArrow);
  if (!anyIons) {
    return {
      ok: true,
      ionic: false,
      outcome: 'not_ionic',
      equation: complete.equation,
      display: complete.display,
      latex: complete.latex,
      complete_ionic: complete,
      net_ionic: complete,
      spectators: [],
      spectator_display: [],
      spectator_names: [],
      note: 'No strong electrolyte is present; the molecular equation is already the net equation.',
    };
  }

  // Aggregate by ion key, preserving first-appearance order.
  const aggregate = (terms) => {
    const order = [];
    const map = new Map();
    for (const t of terms) {
      if (!map.has(t.key)) { map.set(t.key, { ...t, coeff: 0 }); order.push(t.key); }
      map.get(t.key).coeff += t.coeff;
    }
    return order.map(k => map.get(k));
  };
  const aggLeft = aggregate(leftTerms);
  const aggRight = aggregate(rightTerms);
  const rightMap = new Map(aggRight.map(t => [t.key, t]));
  const cancelled = new Map();
  const netLeft = [];
  for (const t of aggLeft) {
    const other = rightMap.get(t.key);
    const matched = other ? Math.min(t.coeff, other.coeff) : 0;
    if (matched > 0) cancelled.set(t.key, { ...t, coeff: matched });
    const rest = t.coeff - matched;
    if (rest > 0) netLeft.push({ ...t, coeff: rest });
  }
  const leftMap = new Map(aggLeft.map(t => [t.key, t]));
  const netRight = [];
  for (const t of aggRight) {
    const other = leftMap.get(t.key);
    const matched = other ? Math.min(t.coeff, other.coeff) : 0;
    const rest = t.coeff - matched;
    if (rest > 0) netRight.push({ ...t, coeff: rest });
  }

  const spectators = [...cancelled.values()];
  const spectDisplay = spectators.map(t => toUnicodeFormula(t.formula));
  if (!netLeft.length && !netRight.length) {
    return {
      ok: true,
      ionic: true,
      outcome: 'no_reaction',
      equation: null,
      display: null,
      latex: null,
      complete_ionic: complete,
      net_ionic: null,
      spectators: spectators.map(t => t.formula),
      spectator_display: spectDisplay,
      spectator_names: namesFor(spectators.map(t => t.formula)),
      note: 'All ions appear unchanged on both sides; there is no net ionic reaction.',
    };
  }
  // Reduce to the simplest whole-number coefficients.
  let g = 0;
  for (const t of [...netLeft, ...netRight]) g = gcdInt(g, t.coeff);
  const reduce = (list) => list.map(t => ({ ...t, coeff: g > 1 ? t.coeff / g : t.coeff }));
  const rl = reduce(netLeft);
  const rr = reduce(netRight);
  const net = equationBundle(rl, rr, arrow, latexArrow);
  const ionRecord = (t) => {
    const known = nameForFormula(t.formula);
    return {
      formula: t.formula, charge: t.charge, coeff: t.coeff,
      display: `${t.coeff > 1 ? t.coeff : ''}${toUnicodeFormula(t.formula)}`,
      name: known || t.formula, name_known: !!known,
    };
  };
  return {
    ok: true,
    ionic: true,
    outcome: 'reaction',
    equation: net.equation,
    display: net.display,
    latex: net.latex,
    complete_ionic: complete,
    net_ionic: net,
    spectators: spectators.map(t => t.formula),
    spectator_display: spectDisplay,
    spectator_names: namesFor(spectators.map(t => t.formula)),
    net_left: rl.map(ionRecord),
    net_right: rr.map(ionRecord),
  };
}

export function tryNetIonicEquation(input) {
  try {
    return netIonicEquation(input);
  } catch (err) {
    return { ok: false, error: err.message };
  }
}

export default { dissociateSpecies, netIonicEquation, tryNetIonicEquation };
