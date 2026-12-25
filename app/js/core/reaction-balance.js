/**
 * Exact chemical-equation balancing over the rationals.
 *
 * Atom counts (and net charge when ions are present) form a small integer
 * matrix; its nullspace is computed by Gauss–Jordan elimination with exact
 * BigInt fractions, so no floating-point rounding can leak into coefficients.
 * The smallest positive integer nullspace vector is returned and verified.
 */
import {
  ChemError, parseEquation, parseFormula, chargeSuffix, toMhchemFormula,
} from './reaction-formula.js';
import { alignPreferred, chooseBalance, speciesSignature } from './balance-core.js';
import { halfReactionCandidate } from './oxidation.js';

function gcdBig(a, b) {
  a = a < 0n ? -a : a;
  b = b < 0n ? -b : b;
  while (b) { const t = a % b; a = b; b = t; }
  return a || 1n;
}

export class Fraction {
  constructor(n, d = 1n) {
    n = BigInt(n);
    d = BigInt(d);
    if (d === 0n) throw new ChemError('Division by zero in balancer');
    if (d < 0n) { n = -n; d = -d; }
    const g = gcdBig(n, d);
    this.n = n / g;
    this.d = d / g;
  }
  add(o) { return new Fraction(this.n * o.d + o.n * this.d, this.d * o.d); }
  sub(o) { return new Fraction(this.n * o.d - o.n * this.d, this.d * o.d); }
  mul(o) { return new Fraction(this.n * o.n, this.d * o.d); }
  div(o) { return new Fraction(this.n * o.d, this.d * o.n); }
  neg() { return new Fraction(-this.n, this.d); }
  isZero() { return this.n === 0n; }
  isPositive() { return this.n > 0n; }
  isNegative() { return this.n < 0n; }
  toString() { return this.d === 1n ? this.n.toString() : `${this.n}/${this.d}`; }
}

function speciesLabel(parsed) {
  const state = parsed.phases && parsed.phases.length ? `(${parsed.phases[0]})` : '';
  return parsed.skeleton + chargeSuffix(parsed.charge) + state;
}

function formatSide(labels, coefs, arrowFormat = 'unicode') {
  return labels.map((label, i) => {
    const c = coefs[i];
    const cs = c === 1n ? '' : c.toString();
    return `${cs}${arrowFormat === 'latex' ? toMhchemFormula(label) : label}`;
  }).join(' + ');
}

/**
 * Balance a reaction given as reactant/product formula lists.
 * Returns a JSON-ready result; throws ChemError if impossible.
 */
export function balanceReaction(reactants, products, options = {}) {
  const reactantList = (reactants || []).map(s => (typeof s === 'string' ? parseFormula(s) : s));
  const productList = (products || []).map(s => (typeof s === 'string' ? parseFormula(s) : s));
  if (!reactantList.length || !productList.length) {
    throw new ChemError('Both sides of the reaction must contain at least one species.');
  }
  const parsed = [...reactantList, ...productList];
  const nR = reactantList.length;
  const labels = parsed.map(speciesLabel);
  const elementSet = new Set();
  for (const p of parsed) for (const k of Object.keys(p.elements)) elementSet.add(k);
  const elements = [...elementSet].sort();
  const charged = parsed.some(p => p.charge !== 0);
  const rows = elements.length + (charged ? 1 : 0);
  if (!rows) throw new ChemError('Could not parse any elements from the reaction.');
  const cols = parsed.length;
  const matrix = Array.from({ length: rows }, () => Array(cols).fill(0n));
  elements.forEach((el, r) => {
    parsed.forEach((p, c) => {
      const sign = c < nR ? -1n : 1n;
      matrix[r][c] = BigInt(p.elements[el] || 0) * sign;
    });
  });
  if (charged) {
    const r = rows - 1;
    parsed.forEach((p, c) => {
      const sign = c < nR ? -1n : 1n;
      matrix[r][c] = BigInt(p.charge || 0) * sign;
    });
  }
  const targets = parsed.map((p, idx) => [
    idx < nR ? 'left' : 'right',
    speciesSignature(p.elements, p.charge),
  ]);
  const preferred = [];
  const candidate = halfReactionCandidate(`${labels.slice(0, nR).join(' + ')} -> ${labels.slice(nR).join(' + ')}`);
  if (candidate) {
    const aligned = alignPreferred(candidate, targets);
    if (aligned) preferred.push(aligned);
  }
  const chosen = chooseBalance(matrix, { maxAlternatives: 4, preferred });
  if (!chosen.ok) {
    if (chosen.code === 'no_nullspace') {
      throw new ChemError('This reaction has no non-trivial balanced solution: the species cannot conserve every element and charge.');
    }
    throw new ChemError('No positive integer coefficients satisfy atom and charge conservation for these species.');
  }
  const ints = chosen.coefficients;
  // Verify conservation exactly from the parsed formulas.
  const atomTotals = {};
  for (const el of elements) atomTotals[el] = 0n;
  let chargeTotal = 0n;
  parsed.forEach((p, i) => {
    const sign = i < nR ? -1n : 1n;
    for (const [el, cnt] of Object.entries(p.elements)) {
      atomTotals[el] += sign * ints[i] * BigInt(cnt);
    }
    chargeTotal += sign * ints[i] * BigInt(p.charge || 0);
  });
  const verified = Object.values(atomTotals).every(v => v === 0n) && chargeTotal === 0n;
  if (!verified) throw new ChemError('Internal error: balanced coefficients failed verification.');

  const rCoefs = ints.slice(0, nR);
  const pCoefs = ints.slice(nR);
  const arrow = options.arrow || '→';
  const lhs = formatSide(labels.slice(0, nR), rCoefs);
  const rhs = formatSide(labels.slice(nR), pCoefs);
  const lhsLatex = formatSide(labels.slice(0, nR), rCoefs, 'latex');
  const rhsLatex = formatSide(labels.slice(nR), pCoefs, 'latex');
  const latexArrow = options.latexArrow || '->';
  const equation = `${lhs} ${arrow} ${rhs}`;
  const ascii = `${lhs} -> ${rhs}`;
  const latex = `\\ce{${lhsLatex} ${latexArrow} ${rhsLatex}}`;
  const coefficients = ints.map(v => (v <= 9007199254740991n ? Number(v) : v.toString()));
  const equationFor = (values) => {
    const left = formatSide(labels.slice(0, nR), values.slice(0, nR));
    const right = formatSide(labels.slice(nR), values.slice(nR));
    return `${left} ${arrow} ${right}`;
  };
  const alternativeCoefficients = chosen.alternatives.map(vec => vec.map(v => (v <= 9007199254740991n ? Number(v) : v.toString())));
  const alternativeEquations = chosen.alternatives.map(vec => equationFor(vec));
  const steps = [
    { step: 'Assign coefficients', detail: 'Give each species an unknown positive coefficient: ' + parsed.map((p, i) => `x${i + 1}·${labels[i]}`).join(', ') + '.' },
    { step: 'Conservation equations', detail: `Equate the count of each element (${elements.join(', ')})${charged ? ' and the total charge' : ''} on both sides.` },
    { step: 'Solve the linear system', detail: 'Row-reduce the composition matrix and choose the smallest positive integer nullspace vector.' },
  ];
  if (chosen.underdetermined) {
    const detail = chosen.selectionRule === 'half-reaction-preference'
      ? `The reaction is underdetermined (${chosen.degreesOfFreedom} independent balances); the balance from the paired half-reactions was selected.`
      : `The reaction is underdetermined (${chosen.degreesOfFreedom} independent balances); the preferred stoichiometry has the smallest total number of formula units.`;
    steps.push({ step: 'Underdetermined system', detail });
    if (alternativeEquations.length) {
      steps.push({ step: 'Alternative balances', detail: alternativeEquations.join('; ') });
    }
  }
  steps.push({ step: 'Check', detail: 'Coefficients: ' + labels.map((l, i) => `${l} = ${ints[i].toString()}`).join(', ') + '.' });
  return {
    ok: true,
    reactants: labels.slice(0, nR),
    products: labels.slice(nR),
    reactant_coefficients: rCoefs.map(Number),
    product_coefficients: pCoefs.map(Number),
    coefficients,
    equation,
    ascii,
    latex,
    arrow,
    elements,
    charged,
    verified,
    underdetermined: chosen.underdetermined,
    degrees_of_freedom: chosen.degreesOfFreedom,
    alternatives: alternativeEquations,
    alternative_coefficients: alternativeCoefficients,
    selection_rule: chosen.selectionRule,
    atom_totals: Object.fromEntries(Object.entries(atomTotals).map(([k, v]) => [k, Number(v)])),
    charge_total: Number(chargeTotal),
    matrix: matrix.map(row => row.map(v => Number(v))),
    solution: coefficients.map(String),
    steps,
  };
}

/** Balance a full equation string such as "CH4 + O2 -> CO2 + H2O". */
export function balanceEquation(input) {
  const parsed = parseEquation(input);
  if (!parsed.hasArrow) throw new ChemError('No reaction arrow found. Use e.g. "H2 + O2 -> H2O".');
  if (!parsed.reactants.length || !parsed.products.length) {
    throw new ChemError('Both sides of the reaction must contain at least one species.');
  }
  const arrow = parsed.arrow_kind === 'equilibrium' ? '⇌' : parsed.arrow;
  const latexArrow = parsed.arrow_kind === 'equilibrium' ? '<=>' : (parsed.arrow_kind === 'leftarrow' ? '<-' : '->');
  const res = balanceReaction(parsed.reactants, parsed.products, { arrow, latexArrow });
  res.conditions = parsed.conditions;
  res.conditions_text = parsed.conditions && parsed.conditions.text ? parsed.conditions.text : '';
  if (res.conditions_text) {
    res.equation_with_conditions = `${res.equation.replace(` ${arrow} `, ` --[${res.conditions_text}]--> `)}`;
  }
  return res;
}

export function tryBalanceEquation(input) {
  try {
    return balanceEquation(input);
  } catch (err) {
    return { ok: false, error: err.message, input };
  }
}

export function tryBalanceReaction(reactants, products, options = {}) {
  try {
    return balanceReaction(reactants, products, options);
  } catch (err) {
    return { ok: false, error: err.message };
  }
}

export default { Fraction, balanceEquation, balanceReaction, tryBalanceEquation, tryBalanceReaction };
