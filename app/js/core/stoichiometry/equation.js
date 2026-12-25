/**
 * Chemical equation parsing and exact balancing.
 *
 * Equations may be written with ASCII or Unicode arrows and conditions:
 *
 *   2H2 + O2 -> 2H2O
 *   CH4 + 2O2 → CO2 + 2H2O
 *   N2 + 3H2 <=> 2NH3
 *   N2 + H2 ->[catalyst][heat] NH3
 *   \ce{MnO4^- + Fe^2+ + H^+ -> Mn^{2+} + Fe^{3+} + H2O}
 *
 * Balance is computed over the rationals from the atom and charge
 * conservation matrix, so ionic and redox equations balance whenever a
 * positive integer solution exists. Coefficients in the input are checked by
 * parseEquation and replaced by the smallest positive integer solution by
 * balanceEquation.
 */

import { formatSignificant } from './format.js';
import { EquationError } from './errors.js';
import { molarMassValue, normalizeUnicode, parseFormula, unwrapLatexMacros } from './formula.js';
import { alignPreferred, chooseBalance, speciesSignature } from '../balance-core.js';
import { halfReactionCandidate } from '../oxidation.js';

// ---------------------------------------------------------------------------
// Input normalisation
// ---------------------------------------------------------------------------
function stripBalancedWrapper(text, command) {
  const re = new RegExp(`^\\\\${command}\\s*\\{`);
  const m = text.match(re);
  if (!m) return text;
  const openIndex = m[0].length - 1;
  let depth = 0;
  for (let i = openIndex; i < text.length; i++) {
    if (text[i] === '{') depth++;
    else if (text[i] === '}') {
      depth--;
      if (depth === 0) {
        const rest = text.slice(i + 1).trim();
        if (rest) return text;
        return text.slice(openIndex + 1, i);
      }
    }
  }
  throw new EquationError(`Unclosed \\${command} wrapper.`);
}

const LATEX_REPLACEMENTS = [
  [/\\longleftrightarrow\b/g, '⇌'],
  [/\\Longleftrightarrow\b/g, '⇌'],
  [/\\leftrightarrow\b/g, '↔'],
  [/\\rightleftharpoons\b/g, '⇌'],
  [/\\leftrightharpoons\b/g, '⇌'],
  [/\\Longrightarrow\b/g, '⇒'],
  [/\\longrightarrow\b/g, '→'],
  [/\\Rightarrow\b/g, '⇒'],
  [/\\Leftarrow\b/g, '⇐'],
  [/\\longleftarrow\b/g, '←'],
  [/\\leftarrow\b/g, '←'],
  [/\\rightarrow\b/g, '→'],
  [/\\to\b/g, '→'],
  [/\\gets\b/g, '←'],
  [/\\uparrow\b/g, '↑'],
  [/\\downarrow\b/g, '↓'],
  [/\\Delta\b/g, 'Δ'],
  [/\\delta\b/g, 'δ'],
  [/\\alpha\b/g, 'α'],
  [/\\beta\b/g, 'β'],
  [/\\gamma\b/g, 'γ'],
  [/\\degree\b/g, '°'],
  [/\\circ\b/g, '°'],
  [/\\pm\b/g, '±'],
  [/\\cdots\b/g, '·'],
  [/\\cdot\b/g, '·'],
  [/\\ldots\b/g, '…'],
  [/\\quad\b/g, ' '],
  [/\\qquad\b/g, ' '],
  [/\\[,;:! ]/g, ' '],
  [/\\left\b/g, ''],
  [/\\right\b/g, ''],
];

export function normalizeEquationInput(input) {
  let s = String(input ?? '').trim();
  if (!s) throw new EquationError('Equation is empty.');
  s = s.replace(/^\$\$?([\s\S]*?)\$\$?$/, '$1').trim();
  s = stripBalancedWrapper(s, 'ce');
  s = stripBalancedWrapper(s, 'pu');
  for (const [pattern, replacement] of LATEX_REPLACEMENTS) s = s.replace(pattern, replacement);
  s = unwrapLatexMacros(s);
  for (const [pattern, replacement] of LATEX_REPLACEMENTS) s = s.replace(pattern, replacement);
  s = normalizeUnicode(s);
  s = s
    .replace(/⟶/g, '→')
    .replace(/⟵/g, '←')
    .replace(/⟹/g, '⇒')
    .replace(/⟺/g, '⇌')
    .replace(/⇄/g, '⇌')
    .replace(/⇔/g, '⇌')
    .replace(/⟷/g, '↔');
  s = s.replace(/\s+/g, ' ').trim();
  return s;
}

// ---------------------------------------------------------------------------
// Arrow and side splitting
// ---------------------------------------------------------------------------
const ARROW_TOKENS = ['<==>', '<=>', '<->', '<--', '-->', '->', '<-', '<=', '=>', '→', '←', '↔', '⇌', '⇒', '⇐'];

function findArrow(s) {
  for (let i = 0; i < s.length; i++) {
    for (const token of ARROW_TOKENS) {
      if (s.startsWith(token, i)) return { index: i, token };
    }
  }
  const eq = s.indexOf('=');
  if (eq >= 0) return { index: eq, token: '=' };
  return null;
}

function canonicalArrow(token) {
  switch (token) {
    case '->': case '-->': case '→': case '=': return '→';
    case '<-': case '<--': case '←': return '←';
    case '<=>': case '<==>': case '⇌': return '⇌';
    case '<->': case '↔': return '↔';
    case '=>': case '⇒': return '⇒';
    case '<=': case '⇐': return '⇐';
    default: return '→';
  }
}

function latexArrow(arrow) {
  if (arrow === '←') return '<-';
  if (arrow === '⇌' || arrow === '↔') return '<=>';
  if (arrow === '⇒') return '=>';
  if (arrow === '⇐') return '<=';
  return '->';
}

function readConditions(s, start) {
  let i = start;
  const conditions = [];
  while (conditions.length < 2) {
    let j = i;
    while (j < s.length && /\s/.test(s[j])) j++;
    const hadSpace = j > i;
    if (s[j] !== '[') break;
    let depth = 0;
    let close = j;
    for (; close < s.length; close++) {
      if (s[close] === '[') depth++;
      else if (s[close] === ']') {
        depth--;
        if (depth === 0) break;
      }
    }
    if (close >= s.length) throw new EquationError('Unclosed condition bracket after the reaction arrow.');
    const content = s.slice(j + 1, close).trim();
    // A bracketed species such as [Fe(CN)6]3- may follow a spaced arrow; only
    // treat a spaced bracket as a condition when it is not a bracketed formula.
    const after = s[close + 1] ?? '';
    const bracketedFormula = /^[A-Z\[\(^]/.test(content) && (/^[0-9+\-^]/.test(after) || /[()]/.test(content));
    if (hadSpace && conditions.length === 0 && bracketedFormula) break;
    conditions.push(content);
    i = close + 1;
  }
  return { conditions, next: i };
}

function splitCompactPlus(chunk) {
  const parts = [];
  let cur = '';
  let round = 0;
  let square = 0;
  for (let i = 0; i < chunk.length; i++) {
    const ch = chunk[i];
    if (ch === '(') round++;
    else if (ch === ')') round = Math.max(0, round - 1);
    else if (ch === '[') square++;
    else if (ch === ']') square = Math.max(0, square - 1);
    if (ch === '+' && round === 0 && square === 0) {
      let k = i + 1;
      while (k < chunk.length && /\s/.test(chunk[k])) k++;
      const nextNonSpace = chunk[k] || '';
      const nextStartsSpecies = /[A-Z0-9([·^]/.test(nextNonSpace);
      const prev = i > 0 ? chunk[i - 1] : '';
      const isCharge = prev === '^' || !nextStartsSpecies;
      if (!isCharge) {
        if (cur.trim()) parts.push(cur.trim());
        cur = '';
        continue;
      }
    }
    cur += ch;
  }
  if (cur.trim()) parts.push(cur.trim());
  return parts;
}

function splitSide(side, sideName) {
  const spaced = side.split(/\s+\+\s+/);
  const out = [];
  for (const chunk of spaced) {
    out.push(...splitCompactPlus(chunk));
  }
  const cleaned = out.map(x => x.trim()).filter(Boolean);
  if (!cleaned.length) throw new EquationError(`The ${sideName} side of the equation is empty.`);
  return cleaned;
}

// ---------------------------------------------------------------------------
// Species terms
// ---------------------------------------------------------------------------
function parseSpeciesToken(token, side, index) {
  const original = token;
  let t = token.trim();
  if (!t) throw new EquationError(`Empty species on the ${side} side.`);

  let state = null;
  const stateMatch = t.match(/\((s|l|g|aq|cr|am)\)\s*$/);
  if (stateMatch) {
    state = stateMatch[1];
    t = t.slice(0, stateMatch.index).trim();
  }

  let coefficient = 1;
  if (/^\d/.test(t)) {
    const cm = t.match(/^(\d+(?:\.\d+)?)\s*(.+)$/s);
    if (!cm) throw new EquationError(`Missing formula after coefficient in "${original}".`);
    coefficient = Number(cm[1]);
    if (!(coefficient > 0)) throw new EquationError(`Coefficient must be positive in "${original}".`);
    t = cm[2].trim();
    if (!/^[A-Z\[\(^]/.test(t) && !/^(?:D|T|e)(?![a-z])/.test(t)) {
      throw new EquationError(`"${original}" is not a valid species with a coefficient.`);
    }
  }

  const parsed = parseFormula(t);
  state = state ?? parsed.state ?? null;
  return {
    raw: original,
    formula: parsed.formula,
    coefficient,
    state,
    elements: parsed.elements,
    charge: parsed.charge,
    atoms: parsed.atoms,
    electrons: parsed.electrons,
    molarMass: molarMassValue(parsed),
    key: parsed.key,
    side,
    index,
  };
}

export function checkBalance(terms, coefficients) {
  const residuals = {};
  let charge = 0;
  terms.forEach((term, i) => {
    const coef = coefficients[i];
    const sign = term.side === 'product' ? 1 : -1;
    for (const [el, count] of Object.entries(term.elements)) {
      residuals[el] = (residuals[el] || 0) + sign * coef * count;
    }
    charge += sign * coef * (term.charge || 0);
  });
  for (const el of Object.keys(residuals)) {
    if (Math.abs(residuals[el]) < 1e-9) residuals[el] = 0;
  }
  if (Math.abs(charge) < 1e-9) charge = 0;
  const balanced = Object.values(residuals).every(v => v === 0) && charge === 0;
  return { balanced, elements: residuals, charge };
}

function describeResiduals(balance) {
  const parts = [];
  for (const [el, value] of Object.entries(balance.elements)) {
    if (value !== 0) parts.push(`${el}: ${value > 0 ? '+' : ''}${formatSignificant(value, 4, { trim: true })}`);
  }
  if (balance.charge !== 0) parts.push(`charge: ${balance.charge > 0 ? '+' : ''}${formatSignificant(balance.charge, 4, { trim: true })}`);
  return parts.length ? parts.join(', ') : 'no atoms on either side';
}

function formatCoefficient(c) {
  if (c === 1) return '';
  if (Number.isInteger(c)) return String(c);
  return formatSignificant(c, 6, { trim: true });
}

function formatConditions(conditions) {
  const { above, below } = conditions ?? {};
  if (above == null && below == null) return '';
  if (below == null) return `[${above ?? ''}]`;
  return `[${above ?? ''}][${below}]`;
}

export function formatEquation(terms, coefficients, arrow, conditions) {
  const nR = terms.filter(t => t.side === 'reactant').length;
  const lhs = terms.slice(0, nR).map((t, i) => `${formatCoefficient(coefficients[i])}${t.formula}${t.state ? `(${t.state})` : ''}`).join(' + ');
  const rhs = terms.slice(nR).map((t, i) => `${formatCoefficient(coefficients[nR + i])}${t.formula}${t.state ? `(${t.state})` : ''}`).join(' + ');
  return `${lhs} ${arrow}${formatConditions(conditions)} ${rhs}`;
}

export function formatEquationLatex(terms, coefficients, arrow, conditions) {
  const nR = terms.filter(t => t.side === 'reactant').length;
  const lhs = terms.slice(0, nR).map((t, i) => `${formatCoefficient(coefficients[i])}${t.formula}${t.state ? `(${t.state})` : ''}`).join(' + ');
  const rhs = terms.slice(nR).map((t, i) => `${formatCoefficient(coefficients[nR + i])}${t.formula}${t.state ? `(${t.state})` : ''}`).join(' + ');
  return `${lhs} ${latexArrow(arrow)}${formatConditions(conditions)} ${rhs}`;
}

export function parseEquation(equation, options = {}) {
  const input = String(equation ?? '').trim();
  const s = normalizeEquationInput(input);
  const arrowHit = findArrow(s);
  if (!arrowHit) throw new EquationError('No reaction arrow found. Use e.g. "H2 + O2 -> H2O".');

  const leftText = s.slice(0, arrowHit.index).trim();
  const afterArrow = s.slice(arrowHit.index + arrowHit.token.length);
  const cond = readConditions(afterArrow, 0);
  const rightText = afterArrow.slice(cond.next).trim();
  if (!leftText) throw new EquationError('The reactant side (left of the arrow) is empty.');
  if (!rightText) throw new EquationError('The product side (right of the arrow) is empty.');

  const leftTokens = splitSide(leftText, 'reactant');
  const rightTokens = splitSide(rightText, 'product');
  const reactants = leftTokens.map((tok, idx) => parseSpeciesToken(tok, 'reactant', idx));
  const products = rightTokens.map((tok, idx) => parseSpeciesToken(tok, 'product', idx));

  const checkDuplicates = (list, side) => {
    const seen = new Map();
    for (const sp of list) {
      if (seen.has(sp.key)) {
        throw new EquationError(`Species "${sp.formula}" appears more than once on the ${side} side; combine the terms.`);
      }
      seen.set(sp.key, sp);
    }
  };
  checkDuplicates(reactants, 'reactant');
  checkDuplicates(products, 'product');

  const terms = [...reactants, ...products].map((sp, idx) => ({ ...sp, index: idx }));
  const coefficients = terms.map(t => t.coefficient);
  const balance = checkBalance(terms, coefficients);
  const arrow = canonicalArrow(arrowHit.token);
  const conditions = { above: cond.conditions[0] ?? null, below: cond.conditions[1] ?? null };
  const equationText = formatEquation(terms, coefficients, arrow, conditions);
  const latex = `\\ce{${formatEquationLatex(terms, coefficients, arrow, conditions)}}`;
  const elements = [...new Set(terms.flatMap(t => Object.keys(t.elements)))].sort();

  if (options.requireBalanced && !balance.balanced) {
    throw new EquationError(`Equation is not balanced (${describeResiduals(balance)}).`);
  }

  return {
    ok: true,
    input,
    equation: equationText,
    latex,
    arrow,
    inputArrow: arrowHit.token,
    conditions,
    reactants: reactants.map(t => t.formula),
    products: products.map(t => t.formula),
    species: terms.map(t => t.formula),
    terms,
    coefficients,
    reactantCoefficients: coefficients.slice(0, reactants.length),
    productCoefficients: coefficients.slice(reactants.length),
    balanced: balance.balanced,
    balance,
    elements,
    charged: terms.some(t => t.charge !== 0),
  };
}

// ---------------------------------------------------------------------------
// Exact balancing over the rationals
// ---------------------------------------------------------------------------
export function balanceEquation(equation, options = {}) {
  const parsed = parseEquation(equation);
  const terms = parsed.terms;
  const nR = parsed.reactants.length;
  const cols = terms.length;
  const elements = parsed.elements;
  const charged = parsed.charged;
  const rowCount = elements.length + (charged ? 1 : 0);
  if (rowCount === 0) throw new EquationError('Could not parse any elements from the reaction.');

  const matrix = [];
  for (const el of elements) {
    const row = terms.map(t => {
      const sign = t.side === 'product' ? 1n : -1n;
      return sign * BigInt(t.elements[el] || 0);
    });
    matrix.push(row);
  }
  if (charged) {
    matrix.push(terms.map(t => {
      const sign = t.side === 'product' ? 1n : -1n;
      return sign * BigInt(t.charge || 0);
    }));
  }

  const targets = terms.map((t) => [
    t.side === 'reactant' ? 'left' : 'right',
    speciesSignature(t.elements, t.charge || 0),
  ]);
  const preferred = [];
  if (typeof equation === 'string') {
    const candidate = halfReactionCandidate(equation);
    if (candidate) {
      const aligned = alignPreferred(candidate, targets);
      if (aligned) preferred.push(aligned);
    }
  }
  const chosen = chooseBalance(matrix, { maxAlternatives: 4, preferred });
  if (!chosen.ok) {
    if (chosen.code === 'no_nullspace') {
      throw new EquationError('This reaction has no non-trivial balanced solution (the composition matrix has full column rank).');
    }
    throw new EquationError('No strictly positive integer coefficients balance this equation. Check the formulas and products.');
  }
  const coefficients = chosen.coefficients.map(v => {
    if (v > 9007199254740991n) throw new EquationError('Balanced coefficients exceed the safe integer range.');
    return Number(v);
  });

  const balancedTerms = terms.map((t, i) => ({ ...t, coefficient: coefficients[i] }));
  const balance = checkBalance(balancedTerms, coefficients);
  if (!balance.balanced) {
    throw new EquationError(`Internal balance check failed (${describeResiduals(balance)}).`);
  }

  const equationFor = (values) => {
    const altTerms = terms.map((t, i) => ({ ...t, coefficient: values[i] }));
    return formatEquation(altTerms, values, parsed.arrow, parsed.conditions);
  };
  const alternativeCoefficients = chosen.alternatives.map(vec => vec.map(v => {
    if (v > 9007199254740991n) throw new EquationError('Balanced coefficients exceed the safe integer range.');
    return Number(v);
  }));
  const alternativeEquations = alternativeCoefficients.map(values => equationFor(values));
  const equationText = equationFor(coefficients);
  const latex = `\\ce{${formatEquationLatex(balancedTerms, coefficients, parsed.arrow, parsed.conditions)}}`;
  const speciesList = balancedTerms.map((t, i) => `${t.formula}: ${coefficients[i]}`);
  const unknownTerms = balancedTerms.map((t, i) => `x${i + 1} ${t.formula}${t.state ? `(${t.state})` : ''}`);
  const unknownLhs = unknownTerms.slice(0, nR).join(' + ');
  const unknownRhs = unknownTerms.slice(nR).join(' + ');
  const steps = [
    {
      step: 1,
      title: 'Assign unknown coefficients',
      detail: `${unknownLhs} ${parsed.arrow}${formatConditions(parsed.conditions)} ${unknownRhs}`,
    },
    {
      step: 2,
      title: 'Write conservation equations',
      detail: `Equate the number of atoms of ${elements.join(', ')} on both sides${charged ? ', and equate total charge' : ''}.`,
    },
    {
      step: 3,
      title: 'Solve the linear system',
      detail: `Row-reduce the composition matrix and take the smallest positive integer nullspace vector: ${speciesList.join(', ')}.`,
    },
  ];
  if (chosen.underdetermined) {
    const detail = chosen.selectionRule === 'half-reaction-preference'
      ? `The reaction is underdetermined (${chosen.degreesOfFreedom} independent balances); the balance from the paired half-reactions was selected.`
      : `The reaction is underdetermined (${chosen.degreesOfFreedom} independent balances); the preferred stoichiometry has the smallest total number of formula units.`;
    steps.push({ step: steps.length + 1, title: 'Underdetermined system', detail });
    if (alternativeEquations.length) {
      steps.push({ step: steps.length + 1, title: 'Alternative balances', detail: alternativeEquations.join('; ') });
    }
  }
  steps.push({
    step: steps.length + 1,
    title: 'Verify',
    detail: 'Every element and the total charge balance on both sides of the equation.',
  });

  return {
    ok: true,
    input: parsed.input,
    equation: equationText,
    latex,
    arrow: parsed.arrow,
    inputArrow: parsed.inputArrow,
    conditions: parsed.conditions,
    reactants: parsed.reactants,
    products: parsed.products,
    species: balancedTerms.map(t => t.formula),
    terms: balancedTerms,
    coefficients,
    reactantCoefficients: coefficients.slice(0, nR),
    productCoefficients: coefficients.slice(nR),
    underdetermined: chosen.underdetermined,
    degreesOfFreedom: chosen.degreesOfFreedom,
    alternatives: alternativeEquations,
    alternativeCoefficients,
    selectionRule: chosen.selectionRule,
    elements,
    charged,
    balanced: true,
    verified: true,
    balance,
    matrix: matrix.map(r => r.map(v => Number(v))),
    steps,
    summary: `Balanced equation: ${equationText}`,
  };
}

export default {
  normalizeEquationInput, parseEquation, balanceEquation, checkBalance,
  formatEquation, formatEquationLatex,
};
