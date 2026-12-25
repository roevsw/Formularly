/**
 * Chemistry calculations for the calculator workspace.
 *
 * The module is DOM-free so it can run in the browser, in a worker or under
 * Node. Formula parsing, molar mass, reaction prediction, stoichiometry, pH,
 * gas laws, oxidation states, net ionic equations and electrochemistry all
 * return plain JSON-ready objects. Reaction equations are balanced with exact
 * rational arithmetic and verified before a result is returned.
 */
import { normalizeChemInput } from './chemistry.js';
import { nameForFormula, namesFor, recordsFor } from './reaction-names.js';
import { alignPreferred, chooseBalance, speciesSignature } from './balance-core.js';
import { halfReactionCandidate } from './oxidation.js';

import { ATOMIC_WEIGHTS, ELEMENT_NAMES } from './atomic-weights-data.js';

export { ATOMIC_WEIGHTS, ELEMENT_NAMES };

const SUBSCRIPTS = { 0: '₀', 1: '₁', 2: '₂', 3: '₃', 4: '₄', 5: '₅', 6: '₆', 7: '₇', 8: '₈', 9: '₉' };
const SUPERSCRIPTS = { 0: '⁰', 1: '¹', 2: '²', 3: '³', 4: '⁴', 5: '⁵', 6: '⁶', 7: '⁷', 8: '⁸', 9: '⁹', '+': '⁺', '-': '⁻' };

const ARROW_RE = /(<=>|<->|<--|-->|<=|=>|->|<-|⇌|⇄|→|←|↔|⇒|⇐|⟺|⟹)/;
const CONDITION_RE = /\((heat|Δ|delta|ignition|catalyst|electricity|hv|light|pressure)\)\s*$/i;
const STATE_RE = /\((s|l|g|aq|cr|am)\)/gi;

function gcdBig(a, b) {
  a = a < 0n ? -a : a; b = b < 0n ? -b : b;
  while (b) { const t = a % b; a = b; b = t; }
  return a || 1n;
}
/** Format a number to a requested number of significant figures. */
export function formatSignificant(value, sig = 5, { trim = true } = {}) {
  if (!Number.isFinite(value)) return String(value);
  if (value === 0) return '0';
  const sign = value < 0 ? '-' : '';
  const abs = Math.abs(value);
  const exp = Math.floor(Math.log10(abs));
  let decimals = sig - 1 - exp;
  let v = abs;
  if (decimals < 0) {
    const factor = 10 ** (-decimals);
    v = Math.round(v / factor) * factor;
    decimals = 0;
  }
  let out = v.toFixed(Math.max(0, decimals));
  if (trim && out.includes('.')) out = out.replace(/\.?0+$/, '');
  return sign + out;
}

function fmtFixed(value, decimals = 2) {
  if (!Number.isFinite(value)) return String(value);
  return value.toFixed(decimals);
}

function toSubscript(text) {
  return [...String(text)].map(ch => SUBSCRIPTS[ch] || ch).join('');
}
function toSuperscript(text) {
  return [...String(text)].map(ch => SUPERSCRIPTS[ch] || ch).join('');
}

/** Convert formula digits to subscripts (charges are handled separately). */
export function toUnicodeFormula(formula) {
  return String(formula ?? '').replace(/(\d+)/g, m => toSubscript(m));
}

/** Format an ion with a trailing Unicode superscript charge. */
export function formatIon(formula, charge) {
  const base = toUnicodeFormula(formula);
  if (!charge) return base;
  const mag = Math.abs(charge);
  const sign = charge > 0 ? '+' : '-';
  return base + toSuperscript(mag === 1 ? sign : `${mag}${sign}`);
}

/** Strip the charge suffix from a species formula, keeping the ion's atoms. */
export function speciesBaseFormula(formula, charge = 0) {
  const base = String(formula ?? '').trim();
  const q = Number(charge || 0);
  if (!q) return base;
  const caret = base.match(/^(.*?)\^(\d*)([+-])$/);
  if (caret) return caret[1];
  const m = base.match(/^(.*?)(\d*)([+-])$/);
  if (!m) return base;
  const digits = m[2];
  if (digits && Number(digits) === Math.abs(q) && /[A-Za-z)\]]$/.test(m[1])) return m[1];
  return m[1] + digits;
}

/** Formula in Unicode text: subscripts for atom counts, superscripts for the charge. */
export function speciesDisplayFormula(formula, charge = 0) {
  const q = Number(charge || 0);
  return formatIon(speciesBaseFormula(formula, q), q);
}

/** Normalize chemistry text while preserving reaction arrow conditions. */
export function normalizeChemText(input) {
  let s = String(input ?? '').trim();
  if (!s) return '';
  s = normalizeChemInput(s);
  s = cleanFormulaText(s);
  return s;
}

function cleanFormulaText(s) {
  return String(s ?? '')
    .replace(/[−–—]/g, '-')
    .replace(/_\s*\{\s*(\d+)\s*\}/g, '$1')
    .replace(/_\s*(\d+)/g, '$1')
    .replace(/\^\s*\{\s*(\d*)\s*([+-])\s*\}/g, '^$1$2')
    .replace(/\^\s*\{?\s*(\d+)\s*([+-])\}?/g, '^$1$2')
    .replace(/\^\s*([+-])\s*(\d+)\}?/g, '^$2$1')
    .replace(/\^\s+/g, '^')
    .replace(/\s+/g, ' ')
    .trim();
}

/** Split one side of a reaction into species, keeping charge signs attached. */
export function splitSpeciesSide(side) {
  const s = String(side ?? '').trim();
  if (!s) return [];
  const parts = [];
  let cur = '';
  let depth = 0;
  for (let i = 0; i < s.length; i++) {
    const ch = s[i];
    if ('([{'.includes(ch)) depth += 1;
    else if (')]}'.includes(ch)) depth = Math.max(0, depth - 1);
    if (ch === '+' && depth === 0) {
      const prev = s[i - 1] ?? '';
      const next = s[i + 1] ?? '';
      const prevSpace = /\s/.test(prev);
      const nextSpace = next === '' || /\s/.test(next);
      const nextStartsSpecies = next !== '' && /[A-Z0-9([·.]/.test(next);
      const prevCanEndSpecies = /[A-Za-z0-9)\].]/.test(prev);
      const prevIsCaret = prev === '^';
      const nextIsCaret = next === '^';
      const separator = !prevIsCaret && !nextIsCaret && (
        (!nextSpace && (prevSpace || prevCanEndSpecies)) ||
        (nextSpace && prevSpace) ||
        (prev === '+' && nextStartsSpecies)
      );
      if (separator) {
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

/** Split a reaction into left/right sides, arrow and optional conditions. */
export function splitReactionInput(input) {
  let raw = normalizeChemText(input);
  let hintCondition = null;
  const hm = raw.match(CONDITION_RE);
  if (hm) {
    hintCondition = hm[1];
    raw = raw.slice(0, hm.index).trim();
  }
  const m = ARROW_RE.exec(raw);
  if (!m) {
    return { raw, hasArrow: false, leftText: raw, rightText: '', arrowRaw: null, arrow: '→', condition: hintCondition, above: hintCondition, below: null };
  }
  const leftText = raw.slice(0, m.index).trim();
  let rest = raw.slice(m.index + m[0].length).trim();
  let above = null;
  let below = null;
  const readBracket = () => {
    if (rest[0] !== '[') return null;
    let depth = 0, j = 0;
    for (; j < rest.length; j++) {
      if (rest[j] === '[') depth += 1;
      else if (rest[j] === ']') { depth -= 1; if (depth === 0) break; }
    }
    if (j >= rest.length) return null;
    const val = rest.slice(1, j).trim();
    rest = rest.slice(j + 1).trim();
    return val;
  };
  above = readBracket();
  if (above != null) below = readBracket();
  const arrowRaw = m[0];
  const arrow = ({
    '<=>': '⇌', '⇌': '⇌', '⇄': '⇌',
    '<->': '↔', '↔': '↔',
    '<--': '←', '<-': '←', '←': '←', '⟵': '←',
    '=>': '⇒', '⇒': '⇒',
    '<=': '⇐', '⇐': '⇐',
    '-->': '→', '->': '→', '→': '→', '⟶': '→',
    '⟺': '⟺', '⟹': '⟹',
  })[arrowRaw] || '→';
  return {
    raw, hasArrow: true, leftText, rightText: rest.trim(), arrowRaw, arrow,
    condition: above || hintCondition || null, above, below,
  };
}

function isTerminalSign(s, i) {
  if (i >= s.length || !'+-'.includes(s[i])) return false;
  const next = s[i + 1];
  return next == null || /[\s,;)\]·.]/.test(next);
}

function readCaretCharge(s, i) {
  if (s[i] !== '^') return null;
  let j = i + 1;
  if (s[j] === '{') j += 1;
  let m = s.slice(j).match(/^(\d*)([+-])\}?/);
  if (m) {
    const mag = m[1] ? parseInt(m[1], 10) : 1;
    return { charge: (m[2] === '+' ? 1 : -1) * mag, next: j + m[0].length };
  }
  m = s.slice(j).match(/^([+-])(\d*)\}?/);
  if (m) {
    const mag = m[2] ? parseInt(m[2], 10) : 1;
    return { charge: (m[1] === '+' ? 1 : -1) * mag, next: j + m[0].length };
  }
  return null;
}

function parseFormulaSegment(input) {
  const s = String(input ?? '').trim();
  if (!s) return { elements: {}, order: [], charge: 0 };
  const elements = {};
  const order = [];
  let charge = 0;
  let i = 0;
  let atomsSeen = 0;
  let electrons = 0;

  const add = (sym, count) => {
    if (!(sym in ATOMIC_WEIGHTS)) throw new Error(`Unknown element "${sym}"`);
    if (!(sym in elements)) order.push(sym);
    elements[sym] = (elements[sym] || 0) + count;
  };
  const readDigits = () => {
    const start = i;
    while (i < s.length && /[0-9]/.test(s[i])) i += 1;
    return i > start ? parseInt(s.slice(start, i), 10) : null;
  };
  const signValue = ch => (ch === '+' ? 1 : -1);

  while (i < s.length) {
    const ch = s[i];
    if (/\s/.test(ch)) { i += 1; continue; }

    // Electron written as e- / e^- / e+.
    if (ch === 'e' && i + 1 < s.length && '+-'.includes(s[i + 1]) && isTerminalSign(s, i + 1)) {
      electrons += 1;
      charge += signValue(s[i + 1]);
      atomsSeen += 1;
      i += 2;
      continue;
    }
    if (ch === 'e' && s[i + 1] === '^') {
      const c = readCaretCharge(s, i + 1);
      if (c) { electrons += 1; charge += c.charge; atomsSeen += 1; i = c.next; continue; }
    }

    // Isotope prefix such as ^238U or ^238_92U.
    if (ch === '^') {
      const isotope = s.slice(i).match(/^\^\{?(\d+)\}?(?:_\{?(\d+)\}?)?/);
      if (isotope) {
        i += isotope[0].length;
        const m = s.slice(i).match(/^([A-Z][a-z]?)/);
        if (m) {
          let sym = m[1];
          if (sym.length === 2 && !(sym in ATOMIC_WEIGHTS)) sym = sym[0];
          i += sym.length;
          add(sym, 1);
          atomsSeen += 1;
          continue;
        }
      }
      throw new Error(`Unexpected "^" in "${s}"`);
    }

    // Grouped formula (... ) or [...].
    if (ch === '(' || ch === '[') {
      const open = ch;
      const close = ch === '(' ? ')' : ']';
      let depth = 0, j = i;
      for (; j < s.length; j++) {
        if (s[j] === open) depth += 1;
        else if (s[j] === close) { depth -= 1; if (depth === 0) break; }
      }
      if (j >= s.length) throw new Error(`Unclosed "${open}" in "${s}"`);
      const inner = s.slice(i + 1, j);
      i = j + 1;
      const innerRes = parseFormulaSegment(inner);
      let digits = readDigits();
      let multiplier = digits ?? 1;
      let postCharge = 0;
      if (s[i] === '^') {
        const c = readCaretCharge(s, i);
        if (!c) throw new Error(`Invalid charge after group in "${s}"`);
        postCharge = c.charge;
        i = c.next;
      } else if (i < s.length && '+-'.includes(s[i]) && isTerminalSign(s, i)) {
        const sign = signValue(s[i]);
        if (digits != null && atomsSeen === 0) {
          postCharge = sign * digits;
          multiplier = 1;
          digits = null;
        } else {
          postCharge = sign;
        }
        i += 1;
      }
      for (const [sym, count] of Object.entries(innerRes.elements)) add(sym, count * multiplier);
      charge += innerRes.charge * multiplier + postCharge;
      atomsSeen += 1;
      continue;
    }

    // Element symbol.
    const em = s.slice(i).match(/^([A-Z][a-z]?)/);
    if (em) {
      let sym = em[1];
      if (sym.length === 2 && !(sym in ATOMIC_WEIGHTS)) sym = sym[0];
      i += sym.length;
      const digits = readDigits();
      let count = digits ?? 1;
      if (s[i] === '^') {
        const c = readCaretCharge(s, i);
        if (!c) throw new Error(`Invalid charge after ${sym} in "${s}"`);
        charge += c.charge;
        i = c.next;
      } else if (i < s.length && '+-'.includes(s[i]) && isTerminalSign(s, i)) {
        const sign = signValue(s[i]);
        if (digits != null && atomsSeen === 0) {
          // Fe2+ / Ca2+ / O2-: the number is the charge magnitude.
          charge += sign * digits;
          count = 1;
        } else if (digits != null) {
          // NH4+ / CH3COO-: the number is a subscript, the sign is ±1.
          charge += sign;
          count = digits;
        } else {
          charge += sign;
          count = 1;
        }
        i += 1;
      }
      add(sym, count);
      atomsSeen += 1;
      continue;
    }

    if (ch === '·' || ch === '.' || ch === '⋅') { i += 1; continue; }
    throw new Error(`Cannot parse "${s}" near "${s.slice(i, i + 8)}"`);
  }
  return { elements, order, charge, electrons };
}

function splitHydrate(text) {
  const s = String(text ?? '').trim();
  const segments = [];
  let cur = '';
  let depth = 0;
  for (let i = 0; i < s.length; i++) {
    const ch = s[i];
    if ('([{'.includes(ch)) depth += 1;
    else if (')]}'.includes(ch)) depth = Math.max(0, depth - 1);
    if (depth === 0 && (ch === '·' || ch === '⋅' || ch === '.')) {
      segments.push(cur);
      cur = '';
    } else cur += ch;
  }
  segments.push(cur);
  return segments.map(x => x.trim()).filter(Boolean);
}

/** Parse a species into element counts, charge, state and formula text. */
export function parseSpecies(input, opts = {}) {
  let raw = String(input ?? '').trim();
  if (!raw) throw new Error('Enter a chemical formula or species.');
  raw = normalizeChemInput(raw);
  raw = cleanFormulaText(raw);

  let state = null;
  const stateMatches = [...raw.matchAll(STATE_RE)];
  if (stateMatches.length) {
    state = stateMatches[stateMatches.length - 1][1].toLowerCase();
    raw = raw.replace(STATE_RE, '').trim();
  }

  let inputCoefficient = null;
  if (opts.stripCoefficient !== false) {
    const cm = raw.match(/^(\d+(?:\.\d+)?)\s*(?=[A-Z([])/);
    if (cm) {
      inputCoefficient = Number(cm[1]);
      raw = raw.slice(cm[0].length).trim();
    }
  }

  const formula = raw.trim();
  if (!formula) throw new Error('Enter a chemical formula or species.');

  const elements = {};
  const order = [];
  let charge = 0;
  let electrons = 0;
  const segments = splitHydrate(formula);
  segments.forEach((seg, index) => {
    let s = seg;
    let multiplier = 1;
    if (index > 0) {
      const dm = s.match(/^(\d+)\s*(.+)$/);
      if (dm) { multiplier = parseInt(dm[1], 10) || 1; s = dm[2]; }
    }
    const res = parseFormulaSegment(s);
    for (const [sym, count] of Object.entries(res.elements)) {
      if (!(sym in elements)) order.push(sym);
      elements[sym] = (elements[sym] || 0) + count * multiplier;
    }
    for (const sym of res.order) if (!order.includes(sym)) order.push(sym);
    charge += res.charge * multiplier;
    electrons += (res.electrons || 0) * multiplier;
  });
  if (!Object.keys(elements).length && !electrons) {
    throw new Error(`No elements found in "${formula}".`);
  }
  let molarMass = 0;
  for (const [sym, count] of Object.entries(elements)) molarMass += ATOMIC_WEIGHTS[sym] * count;
  molarMass += electrons * 0.000548579909;
  const name = nameForFormula(formula);
  return {
    raw: String(input ?? '').trim(),
    formula,
    name: name || null,
    nameKnown: !!name,
    elements,
    order,
    charge,
    state,
    electrons,
    coefficient: inputCoefficient,
    molarMass,
  };
}

/** Extract element counts from a formula (compatibility helper). */
export function parseFormula(input) {
  const sp = parseSpecies(input);
  return { elements: sp.elements, charge: sp.charge, order: sp.order, formula: sp.formula, state: sp.state, molarMass: sp.molarMass };
}

function formatSpeciesFormula(sp) {
  return `${sp.formula}${sp.state ? `(${sp.state})` : ''}`;
}

function speciesWithCoefficient(sp, coefficient) {
  const c = coefficient === 1 ? '' : String(coefficient);
  return `${c}${formatSpeciesFormula(sp)}`;
}

/** Reaction equation in Unicode text: subscripts, superscript charges, states and conditions. */
export function reactionDisplayText(result) {
  if (!result || !Array.isArray(result.reactants) || !Array.isArray(result.products)) return '';
  const coefficients = Array.isArray(result.coefficients) ? result.coefficients : [];
  const side = (list, offset) => list.map((sp, index) => {
    const coefficient = Number(coefficients[offset + index] ?? 1);
    const prefix = coefficient === 1 ? '' : String(coefficient);
    const state = sp.state ? `(${sp.state})` : '';
    return `${prefix}${speciesDisplayFormula(sp.formula, sp.charge || 0)}${state}`;
  }).join(' + ');
  const left = side(result.reactants, 0);
  const right = side(result.products, result.reactants.length);
  const arrow = result.arrow || '→';
  const above = result.above ?? result.condition ?? null;
  const below = result.below ?? null;
  const note = [above, below].filter(Boolean).join(', ');
  return `${left} ${arrow} ${right}${note ? ` (${note})` : ''}`;
}

function latexArrow(arrow) {
  return ({ '→': '->', '←': '<-', '↔': '<->', '⇌': '<=>', '⇒': '=>', '⇐': '<=', '⟶': '->', '⟵': '<-', '⟹': '=>', '⟺': '<=>' })[arrow] || '->';
}

function speciesToLatex(sp) {
  let f = sp.formula;
  f = f.replace(/\^([+-])/g, '^$1').replace(/\^(\d+)([+-])/g, '^$1$2');
  return `${f}${sp.state ? `(${sp.state})` : ''}`;
}

function formatBalancedLatex(reactants, products, arrow, above = null, below = null, coefficients = []) {
  const side = (list, offset) => list.map((sp, idx) => {
    const coef = coefficients[offset + idx];
    const c = coef === 1 || coef === 1n ? '' : String(coef);
    return `${c}${speciesToLatex(sp)}`;
  }).join(' + ');
  let sep = ` ${latexArrow(arrow)} `;
  if (above != null && above !== '') sep = ` ${latexArrow(arrow)}[${above}]${below != null && below !== '' ? `[${below}]` : ''} `;
  return `\\ce{${side(reactants, 0)}${sep}${side(products, reactants.length)}}`;
}

function verifyBalance(reactants, products, coefficients) {
  const totals = {};
  let charge = 0n;
  const visit = (list, offset, factor) => {
    list.forEach((sp, idx) => {
      const coef = BigInt(coefficients[offset + idx]);
      for (const [el, count] of Object.entries(sp.elements)) {
        totals[el] = (totals[el] || 0n) + factor * coef * BigInt(count);
      }
      charge += factor * coef * BigInt(sp.charge || 0);
    });
  };
  visit(reactants, 0, -1n);
  visit(products, reactants.length, 1n);
  return Object.values(totals).every(v => v === 0n) && charge === 0n;
}

/** Balance a reaction with exact rational arithmetic. */
export function balanceReaction(input) {
  const split = splitReactionInput(input);
  if (!split.hasArrow) {
    throw new Error('No reaction arrow found. Use an arrow such as "H2 + O2 -> H2O".');
  }
  const leftRaw = splitSpeciesSide(split.leftText);
  const rightRaw = splitSpeciesSide(split.rightText);
  if (leftRaw.length && !rightRaw.length) {
    throw new Error('No products after the arrow. Use "Predict products" to find them, or write the products to balance.');
  }
  if (!leftRaw.length || !rightRaw.length) {
    throw new Error('Both sides of the reaction must contain at least one species.');
  }
  const reactants = leftRaw.map(s => parseSpecies(s));
  const products = rightRaw.map(s => parseSpecies(s));
  const all = [...reactants, ...products];
  const elementOrder = [];
  for (const sp of all) for (const el of sp.order) if (!elementOrder.includes(el)) elementOrder.push(el);
  const charged = all.some(sp => sp.charge !== 0);
  const rowKeys = [...elementOrder];
  if (charged) rowKeys.push('__charge__');
  if (!rowKeys.length) throw new Error('Could not parse any elements from the reaction.');
  const cols = all.length;
  const mat = Array.from({ length: rowKeys.length }, () => Array(cols).fill(0n));
  rowKeys.forEach((key, r) => {
    all.forEach((sp, c) => {
      const sign = c < reactants.length ? -1n : 1n;
      const value = key === '__charge__' ? sp.charge : (sp.elements[key] || 0);
      mat[r][c] = BigInt(value) * sign;
    });
  });

  const targets = all.map((sp, idx) => [
    idx < reactants.length ? 'left' : 'right',
    speciesSignature(sp.elements, sp.charge),
  ]);
  const preferred = [];
  if (typeof input === 'string') {
    const candidate = halfReactionCandidate(input);
    if (candidate) {
      const aligned = alignPreferred(candidate, targets);
      if (aligned) preferred.push(aligned);
    }
  }
  const chosen = chooseBalance(mat, { maxAlternatives: 4, preferred });
  if (!chosen.ok) {
    if (chosen.code === 'no_nullspace') throw new Error('This reaction has no non-trivial balanced solution.');
    throw new Error('No strictly positive coefficients found for this reaction.');
  }
  const ints = chosen.coefficients;
  const coefficients = ints.map(v => (v <= 9007199254740991n ? Number(v) : v.toString()));
  const verified = verifyBalance(reactants, products, ints);
  if (!verified) throw new Error('The balanced equation did not pass the atom and charge check.');
  const equationFor = (values) => `${reactants.map((sp, i) => speciesWithCoefficient(sp, values[i])).join(' + ')} ${split.arrow} ${products.map((sp, i) => speciesWithCoefficient(sp, values[reactants.length + i])).join(' + ')}`;
  const equation = equationFor(coefficients);
  const reactantCoefficients = coefficients.slice(0, reactants.length);
  const productCoefficients = coefficients.slice(reactants.length);
  const alternativeCoefficients = chosen.alternatives.map(vec => vec.map(v => (v <= 9007199254740991n ? Number(v) : v.toString())));
  const alternativeEquations = alternativeCoefficients.map(vec => equationFor(vec));
  return {
    ok: true,
    equation,
    latex: formatBalancedLatex(reactants, products, split.arrow, split.above, split.below, coefficients),
    arrow: split.arrow,
    condition: split.condition,
    reactants,
    products,
    species: all,
    coefficients,
    reactantCoefficients,
    productCoefficients,
    reactant_names: namesFor(reactants),
    product_names: namesFor(products),
    reactant_records: recordsFor(reactants, reactantCoefficients, reactants.map(sp => sp.state || null)),
    product_records: recordsFor(products, productCoefficients, products.map(sp => sp.state || null)),
    underdetermined: chosen.underdetermined,
    degreesOfFreedom: chosen.degreesOfFreedom,
    alternatives: alternativeEquations,
    alternativeCoefficients,
    selectionRule: chosen.selectionRule,
    columns: rowKeys.filter(k => k !== '__charge__'),
    charged,
    verified,
    matrix: mat.map(r => r.map(v => Number(v))),
  };
}

// ---------------------------------------------------------------------------
// Molar mass and formula quantities
// ---------------------------------------------------------------------------
export function molarMass(input) {
  const sp = parseSpecies(input);
  const total = sp.molarMass;
  const composition = sp.order.map(sym => {
    const mass = ATOMIC_WEIGHTS[sym] * sp.elements[sym];
    return {
      element: sym,
      name: ELEMENT_NAMES[sym] || sym,
      count: sp.elements[sym],
      mass,
      percent: total > 0 ? (mass / total) * 100 : 0,
    };
  });
  return {
    ok: true,
    formula: sp.formula,
    displayFormula: speciesDisplayFormula(sp.formula, sp.charge),
    charge: sp.charge,
    state: sp.state,
    elements: sp.elements,
    composition,
    molarMass: total,
    formatted: `${formatSignificant(total, 5)} g/mol`,
    value: formatSignificant(total, 5),
    unit: 'g/mol',
    latex: `M(\\ce{${sp.formula}}) = ${formatSignificant(total, 5)}\\ \\mathrm{g/mol}`,
    text: `M(${sp.formula}) = ${formatSignificant(total, 5)} g/mol`,
  };
}

/** Calculate percent composition for each element in a formula. */
export function percentComposition(input) {
  const mm = molarMass(input);
  return { ...mm, composition: mm.composition.map(c => ({ ...c, percentText: `${fmtFixed(c.percent, 2)} %` })) };
}

function formatFormulaFromCounts(counts, order) {
  const keys = order || Object.keys(counts);
  return keys.map(el => `${el}${counts[el] > 1 ? counts[el] : ''}`).join('');
}

/** Determine an empirical formula from percent composition or masses. */
export function empiricalFormula(input) {
  let entries;
  if (Array.isArray(input)) entries = input.map(e => [e.element, Number(e.value)]);
  else entries = Object.entries(input || {}).map(([el, v]) => [el, Number(v)]);
  entries = entries.filter(([el, v]) => el in ATOMIC_WEIGHTS && Number.isFinite(v) && v > 0);
  if (entries.length < 2) throw new Error('Provide at least two element percentages or masses.');
  const moles = entries.map(([el, v]) => ({ el, n: v / ATOMIC_WEIGHTS[el] }));
  const min = Math.min(...moles.map(m => m.n));
  let ratios = moles.map(m => ({ el: m.el, n: m.n / min }));
  let ints = ratios.map(r => Math.max(1, Math.round(r.n)));
  const tolerance = 0.08;
  for (let scale = 1; scale <= 8; scale++) {
    const scaled = ratios.map(r => r.n * scale);
    if (scaled.every(x => Math.abs(x - Math.round(x)) <= tolerance * Math.max(1, x))) {
      ints = scaled.map(x => Math.max(1, Math.round(x)));
      break;
    }
  }
  const g = ints.reduce((a, b) => gcdBig(BigInt(a), BigInt(b)), 0n);
  const reduced = ints.map(x => Number(BigInt(x) / g));
  const counts = {};
  const order = [];
  moles.forEach((m, i) => { order.push(m.el); counts[m.el] = reduced[i]; });
  const formula = formatFormulaFromCounts(counts, order);
  return {
    ok: true,
    formula,
    displayFormula: toUnicodeFormula(formula),
    counts,
    steps: moles.map((m, i) => `${m.el}: ${formatSignificant(m.n, 4)} mol → ratio ${formatSignificant(ratios[i].n, 4)} → ${reduced[i]}`),
  };
}

/** Estimate molecular formula from empirical formula and molar mass. */
export function molecularFormula(empirical, molarMassValue) {
  const emp = parseSpecies(empirical);
  const n = Math.max(1, Math.round(Number(molarMassValue) / emp.molarMass));
  const counts = {};
  for (const [el, c] of Object.entries(emp.elements)) counts[el] = c * n;
  const formula = formatFormulaFromCounts(counts, emp.order);
  return { ok: true, empirical: emp.formula, multiplier: n, formula, molarMass: emp.molarMass * n };
}

// ---------------------------------------------------------------------------
// Reaction prediction rules
// ---------------------------------------------------------------------------
const NONMETALS = new Set([
  'H', 'He', 'B', 'C', 'N', 'O', 'F', 'Ne', 'Si', 'P', 'S', 'Cl', 'Ar',
  'Ge', 'As', 'Se', 'Br', 'Kr', 'Sb', 'Te', 'I', 'Xe', 'At', 'Rn', 'Ts', 'Og',
]);
const DIATOMICS = { H: 'H2', N: 'N2', O: 'O2', F: 'F2', Cl: 'Cl2', Br: 'Br2', I: 'I2' };

const ACTIVITY_SERIES = ['Li', 'K', 'Ba', 'Ca', 'Na', 'Mg', 'Al', 'Zn', 'Cr', 'Fe', 'Ni', 'Sn', 'Pb', 'H', 'Cu', 'Hg', 'Ag', 'Pt', 'Au'];
const ACTIVITY_RANK = new Map(ACTIVITY_SERIES.map((s, i) => [s, i]));

const OXIDATION_CHARGES = {
  H: 1, Li: 1, Na: 1, K: 1, Rb: 1, Cs: 1, Fr: 1,
  Be: 2, Mg: 2, Ca: 2, Sr: 2, Ba: 2, Ra: 2,
  Al: 3, Ga: 3, In: 3, Tl: 1, Sc: 3, Y: 3,
  Zn: 2, Cd: 2, Hg: 2, Cu: 2, Ag: 1,
  Fe: 2, Co: 2, Ni: 2, Mn: 2, Cr: 3, Sn: 2, Pb: 2, Pt: 2, Au: 3,
};
const NONMETAL_ANION_CHARGES = {
  F: -1, Cl: -1, Br: -1, I: -1, O: -2, S: -2, Se: -2, Te: -2,
  N: -3, P: -3, As: -3, C: -4, Si: -4, H: -1,
};

const ACIDS = {
  HCl: { name: 'hydrochloric acid', cation: 'H', cationCharge: 1, anion: 'Cl', anionCharge: -1, strong: true },
  HBr: { name: 'hydrobromic acid', cation: 'H', cationCharge: 1, anion: 'Br', anionCharge: -1, strong: true },
  HI: { name: 'hydroiodic acid', cation: 'H', cationCharge: 1, anion: 'I', anionCharge: -1, strong: true },
  HF: { name: 'hydrofluoric acid', cation: 'H', cationCharge: 1, anion: 'F', anionCharge: -1, strong: false },
  HNO3: { name: 'nitric acid', cation: 'H', cationCharge: 1, anion: 'NO3', anionCharge: -1, strong: true },
  HNO2: { name: 'nitrous acid', cation: 'H', cationCharge: 1, anion: 'NO2', anionCharge: -1, strong: false },
  H2SO4: { name: 'sulfuric acid', cation: 'H', cationCharge: 1, anion: 'SO4', anionCharge: -2, strong: true },
  H2SO3: { name: 'sulfurous acid', cation: 'H', cationCharge: 1, anion: 'SO3', anionCharge: -2, strong: false },
  H3PO4: { name: 'phosphoric acid', cation: 'H', cationCharge: 1, anion: 'PO4', anionCharge: -3, strong: false },
  H2CO3: { name: 'carbonic acid', cation: 'H', cationCharge: 1, anion: 'CO3', anionCharge: -2, strong: false },
  HClO4: { name: 'perchloric acid', cation: 'H', cationCharge: 1, anion: 'ClO4', anionCharge: -1, strong: true },
  HClO3: { name: 'chloric acid', cation: 'H', cationCharge: 1, anion: 'ClO3', anionCharge: -1, strong: true },
  CH3COOH: { name: 'acetic acid', cation: 'H', cationCharge: 1, anion: 'CH3COO', anionCharge: -1, strong: false },
  C2H4O2: { name: 'acetic acid', cation: 'H', cationCharge: 1, anion: 'CH3COO', anionCharge: -1, strong: false },
  HCOOH: { name: 'formic acid', cation: 'H', cationCharge: 1, anion: 'HCOO', anionCharge: -1, strong: false },
  CH2O2: { name: 'formic acid', cation: 'H', cationCharge: 1, anion: 'HCOO', anionCharge: -1, strong: false },
};

const BASES = {
  NaOH: { name: 'sodium hydroxide', cation: 'Na', cationCharge: 1, anion: 'OH', anionCharge: -1, strong: true },
  KOH: { name: 'potassium hydroxide', cation: 'K', cationCharge: 1, anion: 'OH', anionCharge: -1, strong: true },
  LiOH: { name: 'lithium hydroxide', cation: 'Li', cationCharge: 1, anion: 'OH', anionCharge: -1, strong: true },
  RbOH: { name: 'rubidium hydroxide', cation: 'Rb', cationCharge: 1, anion: 'OH', anionCharge: -1, strong: true },
  CsOH: { name: 'caesium hydroxide', cation: 'Cs', cationCharge: 1, anion: 'OH', anionCharge: -1, strong: true },
  'Ca(OH)2': { name: 'calcium hydroxide', cation: 'Ca', cationCharge: 2, anion: 'OH', anionCharge: -1, strong: true },
  'Ba(OH)2': { name: 'barium hydroxide', cation: 'Ba', cationCharge: 2, anion: 'OH', anionCharge: -1, strong: true },
  'Sr(OH)2': { name: 'strontium hydroxide', cation: 'Sr', cationCharge: 2, anion: 'OH', anionCharge: -1, strong: true },
  'Mg(OH)2': { name: 'magnesium hydroxide', cation: 'Mg', cationCharge: 2, anion: 'OH', anionCharge: -1, strong: false },
  'Al(OH)3': { name: 'aluminium hydroxide', cation: 'Al', cationCharge: 3, anion: 'OH', anionCharge: -1, strong: false },
  'Fe(OH)3': { name: 'iron(III) hydroxide', cation: 'Fe', cationCharge: 3, anion: 'OH', anionCharge: -1, strong: false },
  'Cu(OH)2': { name: 'copper(II) hydroxide', cation: 'Cu', cationCharge: 2, anion: 'OH', anionCharge: -1, strong: false },
  'Zn(OH)2': { name: 'zinc hydroxide', cation: 'Zn', cationCharge: 2, anion: 'OH', anionCharge: -1, strong: false },
  NH4OH: { name: 'aqueous ammonia', cation: 'NH4', cationCharge: 1, anion: 'OH', anionCharge: -1, strong: false },
};

// Ion library used for double replacement, net ionic equations and solubility.
const CATIONS = [
  { formula: 'H', charge: 1 }, { formula: 'Li', charge: 1 }, { formula: 'Na', charge: 1 },
  { formula: 'K', charge: 1 }, { formula: 'Rb', charge: 1 }, { formula: 'Cs', charge: 1 },
  { formula: 'Ag', charge: 1 }, { formula: 'NH4', charge: 1 }, { formula: 'Cu', charge: 1 },
  { formula: 'Be', charge: 2 }, { formula: 'Mg', charge: 2 }, { formula: 'Ca', charge: 2 },
  { formula: 'Sr', charge: 2 }, { formula: 'Ba', charge: 2 }, { formula: 'Zn', charge: 2 },
  { formula: 'Cd', charge: 2 }, { formula: 'Hg', charge: 2 }, { formula: 'Sn', charge: 2 },
  { formula: 'Pb', charge: 2 }, { formula: 'Fe', charge: 2 }, { formula: 'Co', charge: 2 },
  { formula: 'Ni', charge: 2 }, { formula: 'Mn', charge: 2 }, { formula: 'Cu', charge: 2 },
  { formula: 'Fe', charge: 3 }, { formula: 'Al', charge: 3 }, { formula: 'Cr', charge: 3 },
  { formula: 'Au', charge: 3 },
];
const ANIONS = [
  { formula: 'F', charge: -1 }, { formula: 'Cl', charge: -1 }, { formula: 'Br', charge: -1 },
  { formula: 'I', charge: -1 }, { formula: 'OH', charge: -1 }, { formula: 'NO3', charge: -1 },
  { formula: 'NO2', charge: -1 }, { formula: 'ClO3', charge: -1 }, { formula: 'ClO4', charge: -1 },
  { formula: 'MnO4', charge: -1 }, { formula: 'CH3COO', charge: -1 }, { formula: 'HCOO', charge: -1 },
  { formula: 'HCO3', charge: -1 }, { formula: 'HSO4', charge: -1 }, { formula: 'CN', charge: -1 },
  { formula: 'O', charge: -2 }, { formula: 'S', charge: -2 }, { formula: 'Se', charge: -2 },
  { formula: 'CO3', charge: -2 }, { formula: 'SO4', charge: -2 }, { formula: 'SO3', charge: -2 },
  { formula: 'CrO4', charge: -2 }, { formula: 'Cr2O7', charge: -2 }, { formula: 'C2O4', charge: -2 },
  { formula: 'SiO3', charge: -2 }, { formula: 'HPO4', charge: -2 },
  { formula: 'PO4', charge: -3 }, { formula: 'N', charge: -3 }, { formula: 'P', charge: -3 },
];

function isPolyatomic(formula) {
  return /[()]/.test(formula) || !/^[A-Z][a-z]?$/.test(formula);
}

function combineIons(cation, cationCharge, anion, anionCharge) {
  const g = Number(gcdBig(BigInt(Math.abs(cationCharge)), BigInt(Math.abs(anionCharge))));
  let cCount = Math.abs(anionCharge) / g;
  let aCount = Math.abs(cationCharge) / g;
  if (!Number.isFinite(cCount) || cCount <= 0 || !Number.isFinite(aCount) || aCount <= 0) {
    cCount = 1; aCount = 1;
  }
  if (['CH3COO', 'HCOO'].includes(anion)) {
    if (cCount === 1 && aCount === 1) return `${anion}${cation}`;
    const cPart = cCount === 1 ? cation : (isPolyatomic(cation) ? `(${cation})${cCount}` : `${cation}${cCount}`);
    const aPart = aCount === 1 ? anion : `(${anion})${aCount}`;
    return `${cPart}${aPart}`;
  }
  const cPart = cCount === 1 ? cation : (isPolyatomic(cation) ? `(${cation})${cCount}` : `${cation}${cCount}`);
  const aPart = aCount === 1 ? anion : (isPolyatomic(anion) ? `(${anion})${aCount}` : `${anion}${aCount}`);
  return `${cPart}${aPart}`;
}

function speciesKey(sp) {
  const entries = Object.entries(sp.elements).sort(([a], [b]) => a.localeCompare(b));
  return `${entries.map(([k, v]) => `${k}${v}`).join('')}|${sp.charge}`;
}

function keyForIonCounts(cation, anion) {
  const g = Number(gcdBig(BigInt(Math.abs(cation.charge)), BigInt(Math.abs(anion.charge))));
  const cCount = Math.abs(anion.charge) / g;
  const aCount = Math.abs(cation.charge) / g;
  const counts = {};
  const add = (f, mult) => {
    const sp = parseFormulaSegment(f);
    for (const [el, n] of Object.entries(sp.elements)) counts[el] = (counts[el] || 0) + n * mult;
  };
  add(cation.formula, cCount);
  add(anion.formula, aCount);
  const entries = Object.entries(counts).sort(([a], [b]) => a.localeCompare(b));
  return `${entries.map(([k, v]) => `${k}${v}`).join('')}|0`;
}

/** Decompose a neutral formula into a cation and anion from the ion library. */
export function decomposeIonic(formula) {
  let sp;
  try { sp = parseSpecies(formula); } catch { return null; }
  if (sp.charge !== 0) return null;
  if (['H2O', 'H2O2', 'NH3', 'CO2', 'CO', 'SO2', 'SO3', 'N2O'].includes(sp.formula)) return null;
  const key = speciesKey(sp);
  for (const cation of CATIONS) {
    for (const anion of ANIONS) {
      if (cation.charge <= 0 || anion.charge >= 0) continue;
      try {
        if (keyForIonCounts(cation, anion) === key) {
          const g = Number(gcdBig(BigInt(Math.abs(cation.charge)), BigInt(Math.abs(anion.charge))));
          return {
            cation: { ...cation },
            anion: { ...anion },
            formula: combineIons(cation.formula, cation.charge, anion.formula, anion.charge),
            cationCount: Math.abs(anion.charge) / g,
            anionCount: Math.abs(cation.charge) / g,
          };
        }
      } catch { /* try next pair */ }
    }
  }
  return null;
}

export function isSoluble(formulaOrIon, anionFormula = null, cationFormula = null) {
  let cation = cationFormula;
  let anion = anionFormula;
  if (typeof formulaOrIon === 'object' && formulaOrIon) {
    cation = formulaOrIon.cation?.formula || formulaOrIon.cation;
    anion = formulaOrIon.anion?.formula || formulaOrIon.anion;
  } else if (!anion) {
    const d = decomposeIonic(formulaOrIon);
    if (!d) return false;
    cation = d.cation.formula;
    anion = d.anion.formula;
  }
  if (!cation || !anion) return false;
  // Oxides, peroxides, nitrides, phosphides, carbides and hydrides react with
  // water instead of dissolving into separate ions; keep them molecular.
  if (['O', 'O2', 'N', 'P', 'C', 'H'].includes(anion)) return false;
  if (['Li', 'Na', 'K', 'Rb', 'Cs', 'NH4'].includes(cation)) return true;
  if (['NO3', 'NO2', 'ClO3', 'ClO4', 'CH3COO', 'HCOO'].includes(anion)) return true;
  if (['Cl', 'Br', 'I'].includes(anion)) return !['Ag', 'Pb', 'Hg'].includes(cation);
  if (anion === 'SO4') return !['Ba', 'Pb', 'Ag'].includes(cation) && !(cation === 'Ca' || cation === 'Sr');
  if (anion === 'OH') return ['Ba', 'Sr', 'Ca'].includes(cation);
  if (['CO3', 'PO4', 'S', 'Se', 'SO3', 'SiO3', 'CrO4', 'Cr2O7', 'C2O4'].includes(anion)) return false;
  if (['F'].includes(anion)) return !['Mg', 'Ca', 'Sr', 'Ba', 'Pb', 'Ag'].includes(cation);
  return true;
}

function acidInfo(sp) {
  return ACIDS[sp.formula] || ACIDS[sp.formula.replace(/\(.*?\)/g, '')] || null;
}
function baseInfo(sp) {
  return BASES[sp.formula] || BASES[sp.formula.replace(/\(.*?\)/g, '')] || null;
}

function elementalSpecies(sym) {
  return DIATOMICS[sym] || sym;
}

function elementalSymbol(sp) {
  if (!sp || sp.order.length !== 1 || sp.charge !== 0 || sp.electrons) return null;
  const sym = sp.order[0];
  const count = sp.elements[sym];
  if (count === 1) return sym;
  if (DIATOMICS[sym] && sp.formula === DIATOMICS[sym]) return sym;
  if ((sym === 'P' && count === 4) || (sym === 'S' && count === 8)) return sym;
  return null;
}

function isElemental(sp) {
  return !!elementalSymbol(sp);
}

function reactionResult(skeleton, {
  type, confidence = 'high', explanation = '', notes = [], conditions = null,
  extra = {}, arrow = '→', above = null, below = null,
}) {
  const balanced = balanceReaction(skeleton.replace(/->/g, arrow));
  const result = {
    ok: true,
    reactionType: type,
    confidence,
    explanation,
    notes,
    condition: conditions || balanced.condition || null,
    skeleton,
    ...balanced,
    ...extra,
  };
  if (above != null) result.above = above;
  if (below != null) result.below = below;
  return result;
}

function noReaction(reason, { type = 'no reaction', confidence = 'high', notes = [] } = {}) {
  return {
    ok: true,
    noReaction: true,
    reactionType: type,
    confidence,
    equation: 'No reaction',
    latex: '',
    text: 'No reaction',
    explanation: reason,
    notes,
    reactant_names: [],
    product_names: [],
    reactant_records: [],
    product_records: [],
  };
}

function findO2(reactants) {
  return reactants.find(sp => sp.formula === 'O2');
}

function combustionRule(reactants) {
  const o2 = findO2(reactants);
  if (!o2 || reactants.length !== 2) return null;
  const fuel = reactants.find(sp => sp !== o2);
  if (!fuel) return null;
  const els = Object.keys(fuel.elements);
  if (!els.every(el => ['C', 'H', 'O'].includes(el))) return null;
  if (!fuel.elements.C || !fuel.elements.H) return null;
  if (fuel.formula === 'CO2' || fuel.formula === 'CO' || fuel.formula === 'H2O') return null;
  const isAlcohol = !!fuel.elements.O;
  return reactionResult(`${fuel.formula} + O2 -> CO2 + H2O`, {
    type: 'combustion',
    confidence: 'high',
    explanation: isAlcohol
      ? 'Complete combustion of an oxygen-containing fuel in oxygen produces carbon dioxide and water.'
      : 'Complete combustion of a hydrocarbon in oxygen produces carbon dioxide and water.',
    notes: [
      `Carbon balance gives ${fuel.elements.C} CO₂; hydrogen balance gives ${formatSignificant(fuel.elements.H / 2, 4)} H₂O.`,
      'Assumes complete combustion with excess oxygen.',
    ],
  });
}

function neutralizationRule(reactants) {
  if (reactants.length !== 2) return null;
  let acid = null, base = null;
  for (const sp of reactants) {
    const ai = acidInfo(sp);
    const bi = baseInfo(sp);
    if (ai && !base) acid = { sp, info: ai };
    if (bi && !acid) base = { sp, info: bi };
    if (bi && !base) base = { sp, info: bi };
  }
  if (!acid || !base) {
    const acids = reactants.map(sp => ({ sp, info: acidInfo(sp) })).filter(x => x.info);
    const ammonia = reactants.find(sp => sp.formula === 'NH3');
    if (acids.length === 1 && ammonia && reactants.length === 2) {
      const a = acids[0];
      const salt = combineIons('NH4', 1, a.info.anion, a.info.anionCharge);
      return reactionResult(`${a.sp.formula} + NH3 -> ${salt}`, {
        type: 'neutralisation',
        confidence: 'high',
        explanation: 'Ammonia acts as a base and accepts a proton from the acid to form an ammonium salt.',
      });
    }
    return null;
  }
  const salt = combineIons(base.info.cation, base.info.cationCharge, acid.info.anion, acid.info.anionCharge);
  const needsWater = !(base.info.cation === 'NH4');
  const products = needsWater ? `${salt} + H2O` : salt;
  return reactionResult(`${acid.sp.formula} + ${base.sp.formula} -> ${products}`, {
    type: 'neutralisation',
    confidence: 'high',
    explanation: `A Brønsted acid (${acid.info.name}) and base (${base.info.name}) neutralise to form ${salt}${needsWater ? ' and water' : ''}.`,
    notes: ['Hydrogen ions from the acid combine with hydroxide ions from the base to form water.'],
  });
}

function metalPlusWaterRule(reactants) {
  if (reactants.length !== 2) return null;
  const metal = reactants.find(sp => isElemental(sp) && !NONMETALS.has(sp.formula));
  const water = reactants.find(sp => sp.formula === 'H2O');
  if (!metal || !water) return null;
  const sym = metal.formula;
  if (['Li', 'Na', 'K', 'Rb', 'Cs'].includes(sym)) {
    return reactionResult(`${sym} + H2O -> ${sym}OH + H2`, {
      type: 'single replacement',
      confidence: 'high',
      explanation: `The alkali metal ${sym} reduces water, forming the hydroxide and hydrogen gas.`,
      notes: ['Reaction is vigorous and exothermic.'],
    });
  }
  if (['Ca', 'Sr', 'Ba'].includes(sym)) {
    return reactionResult(`${sym} + H2O -> ${sym}(OH)2 + H2`, {
      type: 'single replacement',
      confidence: 'high',
      explanation: `The alkaline-earth metal ${sym} reacts with water to form ${sym}(OH)₂ and hydrogen gas.`,
    });
  }
  return null;
}

function singleReplacementRule(reactants) {
  if (reactants.length !== 2) return null;
  // Metal + acid
  for (const order of [0, 1]) {
    const metal = reactants[order];
    const other = reactants[1 - order];
    if (isElemental(metal) && !NONMETALS.has(metal.formula)) {
      const ai = acidInfo(other);
      if (ai) {
        const sym = metal.formula;
        const metalRank = ACTIVITY_RANK.get(sym);
        const hRank = ACTIVITY_RANK.get('H');
        if (metalRank == null) return null;
        if (metalRank > hRank) {
          return noReaction(`${sym} is below hydrogen in the activity series, so it does not displace H⁺ from ${ai.name}.`, {
            type: 'single replacement',
            notes: ['Copper, silver, gold and platinum-group metals do not react with dilute non-oxidising acids.'],
          });
        }
        const charge = OXIDATION_CHARGES[sym] || 2;
        const salt = combineIons(sym, charge, ai.anion, ai.anionCharge);
        return reactionResult(`${sym} + ${other.formula} -> ${salt} + H2`, {
          type: 'single replacement',
          confidence: 'high',
          explanation: `${sym} is above hydrogen in the activity series, so it displaces H₂ from ${ai.name}.`,
          notes: [`The metal is oxidised to ${sym}${charge > 1 ? `(${charge}+)` : '+'} and H⁺ is reduced to H₂.`],
        });
      }
    }
  }
  // Metal + salt solution
  for (const order of [0, 1]) {
    const metal = reactants[order];
    const saltSp = reactants[1 - order];
    if (!isElemental(metal) || NONMETALS.has(metal.formula)) continue;
    const salt = decomposeIonic(saltSp.formula);
    if (!salt) continue;
    const saltMetal = salt.cation.formula;
    if (NONMETALS.has(saltMetal) && saltMetal !== 'NH4') continue;
    const rankMetal = ACTIVITY_RANK.get(metal.formula);
    const rankSalt = ACTIVITY_RANK.get(saltMetal);
    if (rankMetal == null || rankSalt == null) return null;
    if (rankMetal >= rankSalt) {
      return noReaction(`${metal.formula} is not more reactive than ${saltMetal} in the activity series, so no displacement occurs.`, {
        type: 'single replacement',
        notes: [`Activity order: … ${metal.formula} vs ${saltMetal} …`],
      });
    }
    const newSalt = combineIons(metal.formula, OXIDATION_CHARGES[metal.formula] || 2, salt.anion.formula, salt.anion.charge);
    const displaced = elementalSpecies(saltMetal);
    return reactionResult(`${metal.formula} + ${saltSp.formula} -> ${newSalt} + ${displaced}`, {
      type: 'single replacement',
      confidence: 'high',
      explanation: `${metal.formula} is above ${saltMetal} in the activity series, so it displaces ${saltMetal} from ${saltSp.formula}.`,
      notes: ['The more reactive metal forms the new salt; the less reactive metal is deposited.'],
    });
  }
  // Halogen displacement: halogen + halide salt.
  for (const order of [0, 1]) {
    const halogen = reactants[order];
    const saltSp = reactants[1 - order];
    const halogens = { F2: 'F', Cl2: 'Cl', Br2: 'Br', I2: 'I' };
    const halSym = halogens[halogen.formula];
    if (!halSym) continue;
    const salt = decomposeIonic(saltSp.formula);
    if (!salt || !['F', 'Cl', 'Br', 'I'].includes(salt.anion.formula)) continue;
    const orderHal = ['F', 'Cl', 'Br', 'I'];
    if (orderHal.indexOf(halSym) >= orderHal.indexOf(salt.anion.formula)) {
      return noReaction(`${halSym}₂ is less reactive than ${salt.anion.formula}₂, so no halogen displacement occurs.`, { type: 'single replacement' });
    }
    const newSalt = combineIons(salt.cation.formula, salt.cation.charge, halSym, -1);
    const displaced = elementalSpecies(salt.anion.formula);
    return reactionResult(`${halogen.formula} + ${saltSp.formula} -> ${newSalt} + ${displaced}`, {
      type: 'single replacement',
      confidence: 'high',
      explanation: `${halSym}₂ is above ${salt.anion.formula}₂ in group 17, so it displaces ${salt.anion.formula}⁻.`,
    });
  }
  return null;
}

function doubleReplacementRule(reactants) {
  if (reactants.length !== 2) return null;
  const d1 = decomposeIonic(reactants[0].formula);
  const d2 = decomposeIonic(reactants[1].formula);
  if (!d1 || !d2) return null;
  const c1 = d1.cation, a1 = d1.anion, c2 = d2.cation, a2 = d2.anion;
  // Acid + carbonate/bicarbonate/sulfite/sulfide -> gas + water + salt.
  const acidSp = reactants.find(sp => acidInfo(sp));
  if (acidSp) {
    const ai = acidInfo(acidSp);
    const other = reactants.find(sp => sp !== acidSp);
    const od = other ? decomposeIonic(other.formula) : null;
    if (od && ['CO3', 'HCO3', 'SO3', 'HSO3', 'S'].includes(od.anion.formula)) {
      const salt = combineIons(od.cation.formula, od.cation.charge, ai.anion, ai.anionCharge);
      const gasMap = { CO3: 'CO2', HCO3: 'CO2', SO3: 'SO2', HSO3: 'SO2', S: 'H2S' };
      const gas = gasMap[od.anion.formula];
      const water = od.anion.formula === 'S' ? '' : ' + H2O';
      const productText = `${salt}${water}${gas ? ` + ${gas}` : ''}`;
      return reactionResult(`${acidSp.formula} + ${other.formula} -> ${productText}`, {
        type: 'double replacement',
        confidence: 'high',
        explanation: `The acid protonates ${od.anion.formula === 'CO3' || od.anion.formula === 'HCO3' ? 'carbonate' : od.anion.formula === 'S' ? 'sulfide' : 'sulfite'}, releasing ${gas} gas.`,
        notes: ['Gas evolution drives the reaction forward.'],
        extra: { gas: gas ? `${gas}(g)` : null },
      });
    }
  }
  // Acid + metal oxide -> salt + water.
  for (const order of [0, 1]) {
    const acidSp = reactants[order];
    const oxideSp = reactants[1 - order];
    const ai = acidInfo(acidSp);
    if (!ai) continue;
    const oxide = decomposeIonic(oxideSp.formula);
    if (!oxide || oxide.anion.formula !== 'O') continue;
    const salt = combineIons(oxide.cation.formula, oxide.cation.charge, ai.anion, ai.anionCharge);
    return reactionResult(`${acidSp.formula} + ${oxideSp.formula} -> ${salt} + H2O`, {
      type: 'double replacement',
      confidence: 'high',
      explanation: 'A metal oxide behaves as a base and is neutralised by the acid, forming a salt and water.',
    });
  }

  const p1 = combineIons(c1.formula, c1.charge, a2.formula, a2.charge);
  const p2 = combineIons(c2.formula, c2.charge, a1.formula, a1.charge);
  const p1Soluble = isSoluble(p1, a2.formula, c1.formula);
  const p2Soluble = isSoluble(p2, a1.formula, c2.formula);
  if (p1Soluble && p2Soluble) {
    return noReaction('Both possible double-replacement products are soluble, so no precipitate or gas forms.', {
      type: 'double replacement',
      notes: ['All ions remain in solution as spectator ions.'],
    });
  }
  const ordered = [
    p1Soluble ? { formula: p1, state: null } : { formula: p1, state: 's' },
    p2Soluble ? { formula: p2, state: null } : { formula: p2, state: 's' },
  ];
  const productText = ordered.map(p => `${p.formula}${p.state ? `(${p.state})` : ''}`).join(' + ');
  const precipitates = ordered.filter(p => p.state === 's').map(p => p.formula);
  return reactionResult(`${reactants[0].formula} + ${reactants[1].formula} -> ${productText}`, {
    type: 'double replacement',
    confidence: 'high',
    explanation: `Ions exchange partners; ${precipitates.join(' and ')} ${precipitates.length > 1 ? 'are' : 'is'} insoluble and precipitate${precipitates.length > 1 ? '' : 's'} from solution.`,
    notes: ['Solubility rules: nitrates, acetates and group 1/ammonium salts are soluble; most chlorides, sulfates, carbonates and hydroxides have exceptions.'],
    extra: { precipitates, productsIonic: { p1Soluble, p2Soluble } },
  });
}

function synthesisRule(reactants) {
  if (reactants.length !== 2) return null;
  const [a, b] = reactants;
  const ea = elementalSymbol(a), eb = elementalSymbol(b);
  const isMetal = sym => !NONMETALS.has(sym);
  if (ea && eb) {
    const pick = (metal, nonmetal) => {
      if (!isMetal(metal) || isMetal(nonmetal)) return null;
      let mCharge = OXIDATION_CHARGES[metal];
      let nCharge = NONMETAL_ANION_CHARGES[nonmetal];
      if (metal === 'Fe' && nonmetal === 'Cl') mCharge = 3;
      if (metal === 'Fe' && nonmetal === 'O') mCharge = 3;
      if (metal === 'Cu' && nonmetal === 'O') mCharge = 2;
      if (!mCharge || !nCharge) return null;
      return { metal, nonmetal, formula: combineIons(metal, mCharge, nonmetal, nCharge) };
    };
    let combo = pick(ea, eb);
    if (!combo) combo = pick(eb, ea);
    if (combo) {
      let product = combo.formula;
      if ((combo.metal === 'H' && combo.nonmetal === 'O') || (combo.metal === 'O' && combo.nonmetal === 'H')) product = 'H2O';
      if ((combo.metal === 'N' && combo.nonmetal === 'H') || (combo.metal === 'H' && combo.nonmetal === 'N')) product = 'NH3';
      if (combo.metal === 'C' && combo.nonmetal === 'O') product = 'CO2';
      if (combo.metal === 'S' && combo.nonmetal === 'O') product = 'SO2';
      if (combo.metal === 'Na' && combo.nonmetal === 'Cl') product = 'NaCl';
      if (combo.metal === 'Mg' && combo.nonmetal === 'O') product = 'MgO';
      if (combo.metal === 'Al' && combo.nonmetal === 'O') product = 'Al2O3';
      if (combo.metal === 'Fe' && combo.nonmetal === 'O') product = 'Fe2O3';
      if (combo.metal === 'Fe' && combo.nonmetal === 'Cl') product = 'FeCl3';
      let skeleton = `${a.formula} + ${b.formula} -> ${product}`;
      if ((ea === 'H' && eb === 'O') || (ea === 'O' && eb === 'H')) skeleton = 'H2 + O2 -> H2O';
      if ((ea === 'N' && eb === 'H') || (ea === 'H' && eb === 'N')) skeleton = 'N2 + H2 -> NH3';
      return reactionResult(skeleton, {
        type: 'synthesis',
        confidence: 'high',
        explanation: `Two elements combine to form ${product}.`,
        notes: ['The formula follows from the common oxidation states of the two elements.'],
      });
    }
  }
  const key = [a.formula, b.formula].sort().join('+');
  const table = {
    'H2+O2': { skeleton: 'H2 + O2 -> H2O', type: 'synthesis', explanation: 'Hydrogen burns in oxygen to form water.' },
    'H2+N2': { skeleton: 'N2 + H2 -> NH3', type: 'synthesis', explanation: 'Nitrogen and hydrogen combine to form ammonia.' },
    'O2+S': { skeleton: 'S + O2 -> SO2', type: 'synthesis', explanation: 'Sulfur burns in oxygen to form sulfur dioxide.' },
    'C+O2': { skeleton: 'C + O2 -> CO2', type: 'synthesis', explanation: 'Carbon burns in excess oxygen to form carbon dioxide.' },
    'Cl2+H2': { skeleton: 'H2 + Cl2 -> HCl', type: 'synthesis', explanation: 'Hydrogen and chlorine combine to form hydrogen chloride.' },
    'Br2+H2': { skeleton: 'H2 + Br2 -> HBr', type: 'synthesis', explanation: 'Hydrogen and bromine combine to form hydrogen bromide.' },
    'H2+I2': { skeleton: 'H2 + I2 -> HI', type: 'synthesis', explanation: 'Hydrogen and iodine combine to form hydrogen iodide.' },
    'F2+H2': { skeleton: 'H2 + F2 -> HF', type: 'synthesis', explanation: 'Hydrogen and fluorine combine to form hydrogen fluoride.' },
    'CaO+H2O': { skeleton: 'CaO + H2O -> Ca(OH)2', type: 'synthesis', explanation: 'Calcium oxide reacts with water to form calcium hydroxide.' },
    'H2O+SO3': { skeleton: 'SO3 + H2O -> H2SO4', type: 'synthesis', explanation: 'Sulfur trioxide dissolves in water to form sulfuric acid.' },
    'HCl+NH3': { skeleton: 'NH3 + HCl -> NH4Cl', type: 'synthesis', explanation: 'Ammonia and hydrogen chloride combine to form ammonium chloride.' },
    'CO2+H2O': { skeleton: 'CO2 + H2O -> H2CO3', type: 'synthesis', explanation: 'Carbon dioxide dissolves in water to form carbonic acid.' },
  };
  if (table[key]) return reactionResult(table[key].skeleton, { type: table[key].type, confidence: 'high', explanation: table[key].explanation });
  return null;
}

function decompositionRule(reactants) {
  if (reactants.length !== 1) return null;
  const sp = reactants[0];
  const d = decomposeIonic(sp.formula);
  if (d) {
    if (d.anion.formula === 'CO3') {
      if (['Li', 'Na', 'K', 'Rb', 'Cs', 'NH4'].includes(d.cation.formula)) {
        return noReaction(`${sp.formula} is a group 1/ammonium carbonate and is thermally stable under ordinary heating.`, { type: 'decomposition' });
      }
      const oxide = combineIons(d.cation.formula, d.cation.charge, 'O', -2);
      return reactionResult(`${sp.formula} -> ${oxide} + CO2`, {
        type: 'decomposition',
        confidence: 'high',
        explanation: 'Heating a metal carbonate (other than group 1/ammonium) gives the metal oxide and carbon dioxide.',
        conditions: 'heat',
        notes: ['Thermal decomposition of carbonates: MCO₃ → MO + CO₂.'],
      });
    }
    if (d.anion.formula === 'HCO3') {
      const carbonate = combineIons(d.cation.formula, d.cation.charge, 'CO3', -2);
      return reactionResult(`${sp.formula} -> ${carbonate} + H2O + CO2`, {
        type: 'decomposition',
        confidence: 'high',
        explanation: 'Heating a bicarbonate gives the carbonate, water and carbon dioxide.',
        conditions: 'heat',
      });
    }
    if (d.anion.formula === 'ClO3') {
      const chloride = combineIons(d.cation.formula, d.cation.charge, 'Cl', -1);
      return reactionResult(`${sp.formula} -> ${chloride} + O2`, {
        type: 'decomposition',
        confidence: 'high',
        explanation: 'Heating a chlorate gives the chloride and oxygen gas.',
        conditions: 'heat',
      });
    }
  }
  if (sp.formula === 'H2O2') {
    return reactionResult('H2O2 -> H2O + O2', {
      type: 'decomposition',
      confidence: 'high',
      explanation: 'Hydrogen peroxide decomposes into water and oxygen.',
      notes: ['The decomposition is slow at room temperature and catalysed by MnO₂ or light.'],
    });
  }
  if (sp.formula === 'H2CO3') {
    return reactionResult('H2CO3 -> H2O + CO2', {
      type: 'decomposition',
      confidence: 'high',
      explanation: 'Carbonic acid is unstable and decomposes into water and carbon dioxide.',
    });
  }
  if (sp.formula === 'NH4NO3') {
    return reactionResult('NH4NO3 -> N2O + H2O', {
      type: 'decomposition',
      confidence: 'medium',
      explanation: 'Ammonium nitrate decomposes on heating to nitrous oxide and water.',
      conditions: 'heat',
    });
  }
  return null;
}

function redoxRule(reactants) {
  const match = f => {
    try {
      const key = speciesKey(parseSpecies(f));
      return reactants.some(sp => speciesKey(sp) === key);
    } catch {
      return false;
    }
  };
  if (match('MnO4^-') || match('MnO4')) {
    if (match('Fe^2+') && match('H^+')) {
      return reactionResult('MnO4^- + Fe2+ + H+ -> Mn2+ + Fe3+ + H2O', {
        type: 'redox',
        confidence: 'high',
        explanation: 'Acidic permanganate oxidises iron(II) to iron(III) while Mn(VII) is reduced to Mn(II).',
        notes: ['Permanganate is the oxidising agent; iron(II) is the reducing agent.'],
      });
    }
    if (match('H2O2') && match('H^+')) {
      return reactionResult('MnO4^- + H2O2 + H+ -> Mn2+ + O2 + H2O', {
        type: 'redox',
        confidence: 'high',
        explanation: 'Acidic permanganate oxidises hydrogen peroxide to oxygen while Mn(VII) is reduced to Mn(II).',
      });
    }
  }
  if (match('Cr2O7^2-')) {
    if (match('Fe^2+') && match('H^+')) {
      return reactionResult('Cr2O7^2- + Fe2+ + H+ -> Cr3+ + Fe3+ + H2O', {
        type: 'redox',
        confidence: 'high',
        explanation: 'Acidic dichromate oxidises iron(II) to iron(III) while Cr(VI) is reduced to Cr(III).',
      });
    }
  }
  for (const order of [0, 1]) {
    const metal = reactants[order];
    const ion = reactants[1 - order];
    if (!metal || !ion) continue;
    if (!isElemental(metal) || NONMETALS.has(metal.formula)) continue;
    if (ion.order.length !== 1 || ion.charge <= 0) continue;
    const saltMetal = ion.order[0];
    const r1 = ACTIVITY_RANK.get(metal.formula), r2 = ACTIVITY_RANK.get(saltMetal);
    if (r1 == null || r2 == null) continue;
    if (r1 >= r2) return noReaction(`${metal.formula} is not more reactive than ${saltMetal}, so it cannot displace ${saltMetal} from solution.`, { type: 'redox' });
    const chargeMetal = OXIDATION_CHARGES[metal.formula] || 2;
    const ionTex = `${saltMetal}${ion.charge > 1 ? `^${ion.charge}+` : '+'}`;
    const productIon = `${metal.formula}${chargeMetal > 1 ? `^${chargeMetal}+` : '+'}`;
    return reactionResult(`${metal.formula} + ${ionTex} -> ${productIon} + ${saltMetal}`, {
      type: 'redox',
      confidence: 'high',
      explanation: `${metal.formula} is more active than ${saltMetal} and displaces it from solution.`,
      notes: ['This is a single-displacement redox reaction in which the metal is oxidised and the metal ion is reduced.'],
    });
  }
  return null;
}

function hydrateRule(reactants) {
  if (reactants.length !== 2) return null;
  const key = reactants.map(s => s.formula).sort().join('+');
  const table = {
    'H2O+P2O5': 'P2O5 + 3H2O -> 2H3PO4',
    'H2O+P4O10': 'P4O10 + 6H2O -> 4H3PO4',
    'CaO+H2O': 'CaO + H2O -> Ca(OH)2',
    'H2O+SO3': 'SO3 + H2O -> H2SO4',
    'H2O+Na2O': 'Na2O + H2O -> 2NaOH',
    'H2O+K2O': 'K2O + H2O -> 2KOH',
    'H2O+BaO': 'BaO + H2O -> Ba(OH)2',
  };
  if (!table[key]) return null;
  return reactionResult(table[key], {
    type: 'synthesis',
    confidence: 'high',
    explanation: 'A basic or acidic oxide adds water to form the corresponding hydroxide or oxyacid.',
  });
}

/** Predict products from reactants or balance an equation that already has both sides. */
export function predictProducts(input) {
  const split = splitReactionInput(input);
  const leftText = split.leftText.trim();
  if (!leftText) throw new Error('Enter at least one reactant.');
  const reactantFormulas = splitSpeciesSide(leftText);
  if (!reactantFormulas.length) throw new Error('Enter at least one reactant.');
  const reactants = reactantFormulas.map(s => parseSpecies(s));

  if (split.hasArrow && split.rightText.trim()) {
    const balanced = balanceReaction(input);
    const type = classifyReaction(balanced.reactants, balanced.products);
    return {
      ...balanced,
      reactionType: type,
      confidence: 'high',
      explanation: `The equation is already complete; it has been balanced and verified (${type}).`,
      notes: ['Atom and charge totals are conserved.'],
    };
  }

  let result = null;
  const rules = [
    metalPlusWaterRule,
    combustionRule,
    neutralizationRule,
    redoxRule,
    singleReplacementRule,
    hydrateRule,
    decompositionRule,
    doubleReplacementRule,
    synthesisRule,
  ];
  for (const rule of rules) {
    result = rule(reactants);
    if (result) break;
  }
  if (!result && split.condition && /heat|Δ|delta/i.test(split.condition)) {
    result = decompositionRule(reactants);
  }
  if (!result) {
    throw new Error('Cannot predict products for this reaction from the built-in rules. Write the products explicitly or use a curated reaction database.');
  }
  if (split.condition && !result.condition) result.condition = split.condition;
  return result;
}

/**
 * Balance an equation, predicting the products first when only reactants are
 * given. A full equation with products after the arrow is balanced as written;
 * reactants with or without a trailing arrow are predicted and balanced in one
 * go. When the products cannot be predicted, the error asks for them explicitly.
 */
export function balanceReactionOrPredict(input) {
  const raw = String(input ?? '').trim();
  if (!raw) throw new Error('Enter a reaction or reactants first.');
  const split = splitReactionInput(raw);
  if (split.hasArrow && split.rightText.trim()) {
    const balanced = balanceReaction(raw);
    return { ...balanced, predictedProducts: false };
  }
  if (!split.leftText.trim()) throw new Error('Enter at least one reactant before the arrow.');
  let result;
  try {
    result = predictProducts(raw);
  } catch (err) {
    const reason = err && err.message ? err.message : String(err);
    throw new Error(`Could not predict products for "${raw}". Write the products after the arrow to balance the equation, for example "H2 + O2 -> H2O". (${reason})`);
  }
  if (result && result.noReaction) return { ...result, predictedProducts: true };
  if (!result || !result.equation) {
    throw new Error(`Could not predict products for "${raw}". Write the products after the arrow to balance the equation, for example "H2 + O2 -> H2O".`);
  }
  const type = result.reactionType || classifyReaction(result.reactants, result.products);
  return {
    ...result,
    reactionType: type,
    predictedProducts: true,
    explanation: result.explanation || `The products were predicted from the reactants and the equation is balanced (${type}).`,
    notes: Array.isArray(result.notes) && result.notes.length ? result.notes : ['Atom and charge totals are conserved.'],
  };
}

export const balanceOrPredict = balanceReactionOrPredict;

/** Classify a balanced reaction from its species. */
export function classifyReaction(reactants, products) {
  if (reactants.length === 1) return 'decomposition';
  if (products.length === 1) return 'synthesis';
  const ra = reactants.map(sp => acidInfo(sp)).filter(Boolean);
  const rb = reactants.map(sp => baseInfo(sp)).filter(Boolean);
  if (ra.length && rb.length) return 'neutralisation';
  const hasO2 = reactants.some(sp => sp.formula === 'O2');
  if (hasO2 && products.some(sp => sp.formula === 'CO2') && products.some(sp => sp.formula === 'H2O')) return 'combustion';
  if (products.some(sp => sp.state === 's' && sp.order.length >= 2)) return 'double replacement';
  if (reactants.some(sp => isElemental(sp)) && products.some(sp => isElemental(sp))) return 'single replacement';
  return 'reaction';
}

// ---------------------------------------------------------------------------
// Stoichiometry
// ---------------------------------------------------------------------------
function coefficientFor(result, species) {
  const sp = parseSpecies(species);
  const key = speciesKey(sp);
  const all = [...result.reactants, ...result.products];
  const idx = all.findIndex(x => speciesKey(x) === key);
  if (idx === -1) throw new Error(`Species "${species}" is not in the balanced equation.`);
  return { index: idx, coefficient: Number(result.coefficients[idx]), species: all[idx], side: idx < result.reactants.length ? 'reactant' : 'product' };
}

function amountToMoles(amount, unit, sp) {
  const value = Number(amount);
  if (!Number.isFinite(value)) throw new Error('Enter a numeric amount.');
  switch ((unit || 'g').toLowerCase()) {
    case 'g': case 'gram': case 'grams': return value / sp.molarMass;
    case 'mol': case 'mole': case 'moles': return value;
    case 'mmol': return value / 1000;
    case 'particles': case 'molecules': case 'atoms': case 'formula units': return value / 6.02214076e23;
    case 'l': case 'liter': case 'liters': case 'litre': case 'litres': return value / 22.41396954;
    case 'ml': return (value / 1000) / 22.41396954;
    default: throw new Error(`Unsupported amount unit "${unit}".`);
  }
}

function molesToAmount(moles, unit, sp) {
  switch ((unit || 'g').toLowerCase()) {
    case 'g': case 'gram': case 'grams': return moles * sp.molarMass;
    case 'mol': case 'mole': case 'moles': return moles;
    case 'mmol': return moles * 1000;
    case 'particles': case 'molecules': case 'atoms': case 'formula units': return moles * 6.02214076e23;
    case 'l': case 'liter': case 'liters': case 'litre': case 'litres': return moles * 22.41396954;
    case 'ml': return moles * 22.41396954 * 1000;
    default: throw new Error(`Unsupported amount unit "${unit}".`);
  }
}

/**
 * Stoichiometry for a balanced equation.
 * `amounts` is an array of { species, amount, unit } or an object mapping
 * species to grams/moles. Returns limiting reagent, theoretical yield and
 * excess reactant information.
 */
export function stoichiometry({ equation, amounts, target = null, yieldPercent = null }) {
  if (!equation) throw new Error('Enter a balanced equation or a reaction to balance.');
  let reaction;
  try {
    reaction = balanceReaction(equation);
  } catch (err) {
    throw new Error(`Could not balance the equation: ${err.message}`);
  }
  let given = [];
  if (Array.isArray(amounts)) given = amounts;
  else if (amounts && typeof amounts === 'object') {
    given = Object.entries(amounts).map(([species, value]) => {
      if (value && typeof value === 'object') return { species, ...value };
      return { species, amount: value, unit: 'g' };
    });
  }
  given = given.filter(g => g && g.species && g.amount !== '' && g.amount != null);
  if (!given.length) throw new Error('Enter at least one known amount for a reactant.');
  const parsedGiven = given.map(g => {
    const info = coefficientFor(reaction, g.species);
    const sp = info.species;
    const moles = amountToMoles(g.amount, g.unit || 'g', sp);
    if (moles < 0) throw new Error('Amounts must be non-negative.');
    return { ...g, sp, coefficient: info.coefficient, side: info.side, index: info.index, moles, extent: info.coefficient > 0 ? moles / info.coefficient : Infinity };
  });
  const reactantsGiven = parsedGiven.filter(g => g.side === 'reactant');
  if (!reactantsGiven.length) throw new Error('At least one given species must be a reactant.');
  const limiting = reactantsGiven.reduce((a, b) => (a.extent <= b.extent ? a : b));
  const extent = limiting.extent;
  const productInfos = reaction.products.map((sp, idx) => ({
    sp,
    coefficient: Number(reaction.coefficients[reaction.reactants.length + idx]),
    index: reaction.reactants.length + idx,
  }));
  let targetInfo = null;
  if (target) {
    targetInfo = productInfos.find(p => speciesKey(p.sp) === speciesKey(parseSpecies(target)));
    if (!targetInfo) {
      const idx = reaction.reactants.findIndex(sp => speciesKey(sp) === speciesKey(parseSpecies(target)));
      if (idx === -1) throw new Error(`Species "${target}" is not in the balanced equation.`);
      targetInfo = { sp: reaction.reactants[idx], coefficient: Number(reaction.coefficients[idx]), index: idx };
    }
  } else {
    targetInfo = productInfos[0] || null;
  }
  const targetMoles = targetInfo ? extent * targetInfo.coefficient : 0;
  const targetGrams = targetInfo ? targetMoles * targetInfo.sp.molarMass : 0;
  const percent = yieldPercent != null && yieldPercent !== '' ? Number(yieldPercent) : null;
  const actualYield = percent != null ? targetGrams * percent / 100 : null;
  const excess = parsedGiven.filter(g => g.side === 'reactant' && g !== limiting).map(g => {
    const used = extent * g.coefficient;
    const left = g.moles - used;
    return {
      species: g.sp.formula,
      initialMoles: g.moles,
      usedMoles: used,
      excessMoles: left,
      excessGrams: left * g.sp.molarMass,
      excessFormatted: `${formatSignificant(left * g.sp.molarMass, 3, { trim: false })} g`,
    };
  });
  const targetDisplay = targetInfo ? formatSignificant(targetGrams, 3, { trim: false }) : '0';
  const steps = [
    `Balanced equation: ${reaction.equation}`,
    ...parsedGiven.map(g => `${g.sp.formula}: ${formatSignificant(Number(g.amount), 3, { trim: false })} ${g.unit || 'g'} ÷ ${formatSignificant(g.sp.molarMass, 5)} g/mol = ${formatSignificant(g.moles, 4)} mol`),
    `Limiting reagent: ${limiting.sp.formula} (extent ${formatSignificant(extent, 4)} mol)`,
    targetInfo ? `Theoretical yield of ${targetInfo.sp.formula}: ${formatSignificant(extent, 4)} × ${targetInfo.coefficient} = ${formatSignificant(targetMoles, 4)} mol × ${formatSignificant(targetInfo.sp.molarMass, 5)} g/mol = ${targetDisplay} g` : 'No product selected.',
  ];
  return {
    ok: true,
    equation: reaction.equation,
    latex: reaction.latex,
    reaction,
    limiting: {
      species: limiting.sp.formula,
      moles: limiting.moles,
      coefficient: limiting.coefficient,
      extentMoles: extent,
      display: limiting.sp.formula,
    },
    target: targetInfo ? {
      species: targetInfo.sp.formula,
      moles: targetMoles,
      grams: targetGrams,
      display: `${targetDisplay} g ${toUnicodeFormula(targetInfo.sp.formula)}`,
      value: targetDisplay,
      unit: 'g',
    } : null,
    theoreticalYield: targetInfo ? {
      species: targetInfo.sp.formula,
      moles: targetMoles,
      grams: targetGrams,
      formatted: `${targetDisplay} g`,
    } : null,
    actualYield: actualYield != null ? { grams: actualYield, formatted: `${formatSignificant(actualYield, 3, { trim: false })} g`, percent } : null,
    excess,
    givens: parsedGiven.map(g => ({ species: g.sp.formula, amount: Number(g.amount), unit: g.unit || 'g', moles: g.moles, coefficient: g.coefficient })),
    steps,
  };
}

// ---------------------------------------------------------------------------
// Solutions, acids/bases, gas laws
// ---------------------------------------------------------------------------
export function dilution({ c1, v1, c2, v2, units = 'mL' }) {
  const vals = {
    c1: c1 === '' || c1 == null ? null : Number(c1),
    v1: v1 === '' || v1 == null ? null : Number(v1),
    c2: c2 === '' || c2 == null ? null : Number(c2),
    v2: v2 === '' || v2 == null ? null : Number(v2),
  };
  const missing = Object.entries(vals).filter(([, v]) => v == null || Number.isNaN(v));
  if (missing.length !== 1) throw new Error('Enter exactly three of C₁, V₁, C₂ and V₂, leaving the unknown blank.');
  const [key] = missing[0];
  if (['c1', 'c2', 'v1', 'v2'].some(k => k !== key && (!Number.isFinite(vals[k]) || vals[k] < 0))) throw new Error('Concentrations and volumes must be non-negative numbers.');
  if (vals.c1 != null && vals.c2 != null && vals.c1 === 0 && vals.c2 === 0) throw new Error('Concentrations cannot both be zero.');
  const solved = { ...vals };
  if (key === 'c1') solved.c1 = (vals.c2 * vals.v2) / vals.v1;
  else if (key === 'c2') solved.c2 = (vals.c1 * vals.v1) / vals.v2;
  else if (key === 'v1') solved.v1 = (vals.c2 * vals.v2) / vals.c1;
  else solved.v2 = (vals.c1 * vals.v1) / vals.c2;
  if (!Number.isFinite(solved[key])) throw new Error('The dilution equation is undefined for these values (check for a zero divisor).');
  const labels = { c1: 'C₁', v1: 'V₁', c2: 'C₂', v2: 'V₂' };
  const latexLabels = { c1: 'C_1', v1: 'V_1', c2: 'C_2', v2: 'V_2' };
  const unit = key.startsWith('c') ? 'M' : units;
  const value = formatSignificant(solved[key], 3);
  return {
    ok: true,
    unknown: key,
    value: solved[key],
    formatted: `${value} ${unit}`,
    ...solved,
    values: solved,
    equation: 'C₁V₁ = C₂V₂',
    latex: `${latexLabels[key]} = ${value}\\ \\mathrm{${unit}}`,
    text: `${labels[key]} = ${value} ${unit}`,
    steps: [
      'Dilution conserves solute: C₁V₁ = C₂V₂.',
      `${labels[key]} = ${value} ${unit}`,
    ],
  };
}

export function molarity({ moles, mass, molarMass: mm, volumeL }) {
  let n = moles != null && moles !== '' ? Number(moles) : null;
  if (n == null && mass != null && mm != null) n = Number(mass) / Number(mm);
  const v = Number(volumeL);
  if (n == null || !Number.isFinite(n) || !Number.isFinite(v) || v <= 0) throw new Error('Enter moles (or mass and molar mass) and a positive volume in litres.');
  const value = n / v;
  return { ok: true, molarity: value, formatted: `${formatSignificant(value, 3)} M`, text: `M = ${formatSignificant(value, 3)} M` };
}

/** pH / pOH for strong or weak acids and bases, plus buffer calculations. */
export function ph({ concentration, type = 'strong-acid', ka = null, kb = null, pKa = null, acid = null, base = null, protons = 1, hydroxide = 1 } = {}) {
  const c = Number(concentration);
  const t = String(type || 'strong-acid').toLowerCase().replace(/[_\s]+/g, '-');
  if (t === 'buffer') {
    let pKaV = pKa != null && pKa !== '' ? Number(pKa) : (ka != null && ka !== '' ? -Math.log10(Number(ka)) : null);
    const a = Number(acid), b = Number(base);
    if (!Number.isFinite(pKaV) || !Number.isFinite(a) || !Number.isFinite(b) || a <= 0 || b <= 0) throw new Error('For a buffer enter pKa (or Ka), acid concentration and conjugate base concentration.');
    const pH = pKaV + Math.log10(b / a);
    return {
      ok: true, type: 'buffer', pH, pOH: 14 - pH,
      formatted: `pH = ${fmtFixed(pH, 2)}`, value: fmtFixed(pH, 2), pKa: pKaV,
      latex: `\\mathrm{pH} = ${fmtFixed(pH, 2)}`, text: `pH = ${fmtFixed(pH, 2)}`,
      steps: ['Henderson–Hasselbalch: pH = pKa + log([A⁻]/[HA]).', `pH = ${fmtFixed(pKaV, 2)} + log(${b}/${a}) = ${fmtFixed(pH, 2)}`],
    };
  }
  if (!Number.isFinite(c) || c <= 0) throw new Error('Enter a positive concentration in mol/L.');
  if (t === 'strong-acid' || t === 'strongacid') {
    const h = c * (Number(protons) || 1);
    const pH = -Math.log10(h);
    return {
      ok: true, type: 'strong-acid', pH, pOH: 14 - pH, hydrogen: h,
      formatted: `pH = ${fmtFixed(pH, 2)}`, value: fmtFixed(pH, 2),
      latex: `\\mathrm{pH} = ${fmtFixed(pH, 2)}`, text: `pH = ${fmtFixed(pH, 2)}`,
      steps: ['A strong acid dissociates completely: [H⁺] = c × protons.', `[H⁺] = ${formatSignificant(h, 4)} M`, `pH = −log₁₀([H⁺]) = ${fmtFixed(pH, 2)}`],
    };
  }
  if (t === 'strong-base' || t === 'strongbase') {
    const oh = c * (Number(hydroxide) || 1);
    const pOH = -Math.log10(oh);
    const pH = 14 - pOH;
    return {
      ok: true, type: 'strong-base', pH, pOH, hydroxide: oh,
      formatted: `pH = ${fmtFixed(pH, 2)}`, value: fmtFixed(pH, 2),
      latex: `\\mathrm{pH} = ${fmtFixed(pH, 2)}`, text: `pH = ${fmtFixed(pH, 2)}`,
      steps: ['A strong base dissociates completely: [OH⁻] = c × hydroxide.', `[OH⁻] = ${formatSignificant(oh, 4)} M`, `pOH = ${fmtFixed(pOH, 2)}; pH = 14 − pOH = ${fmtFixed(pH, 2)}`],
    };
  }
  if (t === 'weak-acid' || t === 'weakacid') {
    const kaV = ka != null && ka !== '' ? Number(ka) : (pKa != null && pKa !== '' ? 10 ** (-Number(pKa)) : NaN);
    if (!Number.isFinite(kaV) || kaV <= 0) throw new Error('Enter a positive Ka (or pKa) for the weak acid.');
    const disc = kaV * kaV + 4 * kaV * c;
    const x = (-kaV + Math.sqrt(disc)) / 2;
    const pH = -Math.log10(x);
    const approx = Math.sqrt(kaV * c);
    const approxPH = -Math.log10(approx);
    const pct = (x / c) * 100;
    return {
      ok: true, type: 'weak-acid', pH, pOH: 14 - pH, hydrogen: x, ka: kaV,
      percentIonization: pct, approximationPH: approxPH,
      formatted: `pH = ${fmtFixed(pH, 2)}`, value: fmtFixed(pH, 2),
      latex: `\\mathrm{pH} = ${fmtFixed(pH, 2)}`, text: `pH = ${fmtFixed(pH, 2)}`,
      steps: [
        'Weak acid equilibrium: Ka = x² / (c − x), solved as x² + Ka·x − Ka·c = 0.',
        `x = [H⁺] = ${formatSignificant(x, 4)} M (${fmtFixed(pct, 2)} % ionised)`,
        `pH = −log₁₀(${formatSignificant(x, 4)}) = ${fmtFixed(pH, 2)}`,
        `The √(Ka·c) approximation would give pH ${fmtFixed(approxPH, 2)}; the quadratic result is reported.`,
      ],
    };
  }
  if (t === 'weak-base' || t === 'weakbase') {
    const kbV = kb != null && kb !== '' ? Number(kb) : (pKa != null && pKa !== '' ? 10 ** (-(14 - Number(pKa))) : NaN);
    if (!Number.isFinite(kbV) || kbV <= 0) throw new Error('Enter a positive Kb (or pKa of the conjugate acid) for the weak base.');
    const disc = kbV * kbV + 4 * kbV * c;
    const x = (-kbV + Math.sqrt(disc)) / 2;
    const pOH = -Math.log10(x);
    const pH = 14 - pOH;
    return {
      ok: true, type: 'weak-base', pH, pOH, hydroxide: x, kb: kbV,
      formatted: `pH = ${fmtFixed(pH, 2)}`, value: fmtFixed(pH, 2),
      latex: `\\mathrm{pH} = ${fmtFixed(pH, 2)}`, text: `pH = ${fmtFixed(pH, 2)}`,
      steps: [
        'Weak base equilibrium: Kb = x² / (c − x), solved as x² + Kb·x − Kb·c = 0.',
        `x = [OH⁻] = ${formatSignificant(x, 4)} M`,
        `pOH = ${fmtFixed(pOH, 2)}; pH = 14 − pOH = ${fmtFixed(pH, 2)}`,
      ],
    };
  }
  throw new Error(`Unknown acid/base type "${type}". Use strong-acid, strong-base, weak-acid, weak-base or buffer.`);
}

const GAS_CONSTANT = 0.082057366080960; // L·atm·mol⁻¹·K⁻¹

function toKelvin(value, unit) {
  return String(unit || 'K').toUpperCase() === 'C' ? Number(value) + 273.15 : Number(value);
}
function toAtm(value, unit) {
  const v = Number(value);
  switch (String(unit || 'atm').toLowerCase()) {
    case 'atm': return v;
    case 'kpa': return v / 101.325;
    case 'pa': return v / 101325;
    case 'bar': return v / 1.01325;
    case 'mmhg': case 'torr': return v / 760;
    default: throw new Error(`Unsupported pressure unit "${unit}".`);
  }
}
function toLiter(value, unit) {
  const v = Number(value);
  switch (String(unit || 'L').toLowerCase()) {
    case 'l': return v;
    case 'ml': case 'cm3': return v / 1000;
    case 'm3': return v * 1000;
    default: throw new Error(`Unsupported volume unit "${unit}".`);
  }
}

/** Ideal gas law PV = nRT, solving for any single missing quantity. */
export function gasLaw({ P = null, V = null, n = null, T = null, unknown = null, pressureUnit = 'atm', volumeUnit = 'L', temperatureUnit = 'K' } = {}) {
  const vals = {
    P: P === '' || P == null ? null : toAtm(P, pressureUnit),
    V: V === '' || V == null ? null : toLiter(V, volumeUnit),
    n: n === '' || n == null ? null : Number(n),
    T: T === '' || T == null ? null : toKelvin(T, temperatureUnit),
  };
  let solve = unknown;
  if (!solve) {
    const missing = Object.entries(vals).filter(([, v]) => v == null || Number.isNaN(v));
    if (missing.length !== 1) throw new Error('Leave exactly one of P, V, n or T blank (or choose the unknown).');
    solve = missing[0][0];
  } else if (!(solve in vals)) {
    throw new Error('Unknown must be P, V, n or T.');
  } else if (vals[solve] != null) {
    vals[solve] = null;
  }
  const others = Object.entries(vals).filter(([k]) => k !== solve);
  if (others.some(([, v]) => v == null || !Number.isFinite(v))) throw new Error('Enter numeric values for the three known quantities.');
  const R = GAS_CONSTANT;
  let value;
  if (solve === 'P') value = (vals.n * R * vals.T) / vals.V;
  else if (solve === 'V') value = (vals.n * R * vals.T) / vals.P;
  else if (solve === 'n') value = (vals.P * vals.V) / (R * vals.T);
  else value = (vals.P * vals.V) / (vals.n * R);
  if (!Number.isFinite(value)) throw new Error('The gas law expression is undefined for these values.');
  const units = { P: 'atm', V: 'L', n: 'mol', T: 'K' };
  const display = formatSignificant(value, 3);
  return {
    ok: true,
    unknown: solve,
    value,
    unit: units[solve],
    formatted: `${solve} = ${display} ${units[solve]}`,
    latex: `${solve} = ${display}\\ \\mathrm{${units[solve]}}`,
    text: `${solve} = ${display} ${units[solve]}`,
    inputs: vals,
    gasConstant: R,
    steps: [
      'Ideal gas law: PV = nRT.',
      `R = ${R} L·atm·mol⁻¹·K⁻¹`,
      `${solve} = ${display} ${units[solve]}`,
    ],
  };
}

/** Combined gas law P₁V₁/T₁ = P₂V₂/T₂. */
export function combinedGasLaw({ P1, V1, T1, P2, V2, T2, unknown = null } = {}) {
  const vals = {
    P1: P1 === '' || P1 == null ? null : Number(P1),
    V1: V1 === '' || V1 == null ? null : Number(V1),
    T1: T1 === '' || T1 == null ? null : Number(T1),
    P2: P2 === '' || P2 == null ? null : Number(P2),
    V2: V2 === '' || V2 == null ? null : Number(V2),
    T2: T2 === '' || T2 == null ? null : Number(T2),
  };
  let solve = unknown;
  if (!solve) {
    const missing = Object.entries(vals).filter(([, v]) => v == null || Number.isNaN(v));
    if (missing.length !== 1) throw new Error('Leave exactly one of P₁, V₁, T₁, P₂, V₂ or T₂ blank.');
    solve = missing[0][0];
  } else vals[solve] = null;
  if (Object.entries(vals).filter(([k]) => k !== solve).some(([, v]) => v == null || !Number.isFinite(v))) throw new Error('Enter numeric values for the five known quantities.');
  let value;
  if (solve === 'P1') value = (vals.P2 * vals.V2 * vals.T1) / (vals.V1 * vals.T2);
  else if (solve === 'V1') value = (vals.P2 * vals.V2 * vals.T1) / (vals.P1 * vals.T2);
  else if (solve === 'T1') value = (vals.P1 * vals.V1 * vals.T2) / (vals.P2 * vals.V2);
  else if (solve === 'P2') value = (vals.P1 * vals.V1 * vals.T2) / (vals.V2 * vals.T1);
  else if (solve === 'V2') value = (vals.P1 * vals.V1 * vals.T2) / (vals.P2 * vals.T1);
  else value = (vals.P2 * vals.V2 * vals.T1) / (vals.P1 * vals.V1);
  if (!Number.isFinite(value)) throw new Error('The combined gas law expression is undefined for these values.');
  const display = formatSignificant(value, 3);
  return {
    ok: true, unknown: solve, value, formatted: `${solve} = ${display}`, text: `${solve} = ${display}`,
    latex: `${solve} = ${display}`, steps: ['Combined gas law: P₁V₁/T₁ = P₂V₂/T₂.', `${solve} = ${display}`],
  };
}

// ---------------------------------------------------------------------------
// Oxidation states
// ---------------------------------------------------------------------------
function fixedOxidationStates(sp) {
  const states = {};
  const els = sp.elements;
  const order = sp.order;
  if ('F' in els && Object.keys(els).length > 1) states.F = -1;
  if ('O' in els && Object.keys(els).length > 1) {
    const others = order.filter(e => e !== 'O');
    if (others.length === 1 && others[0] === 'F') states.O = 2;
    else if (els.O === 2 && others.length === 1 && ['H', 'Li', 'Na', 'K', 'Rb', 'Cs', 'Ca', 'Ba', 'Sr', 'Mg', 'Zn'].includes(others[0])) states.O = -1;
    else if (els.O === 2 && others.length === 1 && ['K', 'Rb', 'Cs'].includes(others[0]) && els[others[0]] === 1) states.O = -0.5;
    else states.O = -2;
  }
  if ('H' in els && Object.keys(els).length > 1) {
    const others = order.filter(e => e !== 'H');
    const allMetal = others.length > 0 && others.every(e => !NONMETALS.has(e));
    states.H = allMetal ? -1 : 1;
  }
  for (const sym of ['Li', 'Na', 'K', 'Rb', 'Cs', 'Fr']) if (sym in els) states[sym] = 1;
  for (const sym of ['Be', 'Mg', 'Ca', 'Sr', 'Ba', 'Ra']) if (sym in els) states[sym] = 2;
  if ('Al' in els) states.Al = 3;
  if ('Zn' in els) states.Zn = 2;
  if ('Ag' in els) states.Ag = 1;
  for (const sym of ['Cl', 'Br', 'I']) {
    if (sym in els && !('O' in els) && !('F' in els)) states[sym] = -1;
  }
  return states;
}

/** Compute oxidation states for every element in a formula or ion. */
export function oxidationStates(input, target = null) {
  const sp = parseSpecies(input);
  const els = sp.elements;
  const order = sp.order;
  if (order.length === 1 && els[order[0]] === 1 && sp.charge === 0) {
    return {
      ok: true, formula: sp.formula, displayFormula: speciesDisplayFormula(sp.formula, 0), charge: 0,
      states: { [order[0]]: 0 }, formattedStates: { [order[0]]: '0' }, order,
      target: order[0], targetState: 0, targetFormatted: '0',
      formatted: `${order[0]}: 0`, text: `${order[0]} has oxidation state 0 in the elemental form.`,
      latex: `\\mathrm{${order[0]}} = 0`,
      steps: ['An uncombined element has oxidation state 0.'],
    };
  }
  const states = fixedOxidationStates(sp);
  // Heuristic for common oxoanions: S +6, C +4, P +5, N +5 when bonded to oxygen.
  if ('O' in els) {
    if ('S' in els && !('S' in states)) states.S = 6;
    if ('C' in els && !('C' in states)) states.C = 4;
    if ('P' in els && !('P' in states)) states.P = 5;
    if ('N' in els && !('N' in states)) states.N = 5;
    for (const hal of ['Cl', 'Br', 'I']) {
      if (hal in els && !(hal in states)) {
        const oxygens = els.O || 0;
        let ox = 1;
        if (oxygens === 2) ox = 3;
        else if (oxygens === 3) ox = 5;
        else if (oxygens >= 4) ox = 7;
        states[hal] = ox;
      }
    }
    if ('Cr' in els && !('Cr' in states)) states.Cr = 6;
    if ('Mn' in els && !('Mn' in states)) states.Mn = 7;
  }
  const unknown = order.filter(el => !(el in states));
  let solvedTarget = target ? String(target).trim() : null;
  let solvedState = null;
  if (unknown.length === 1) {
    const el = unknown[0];
    let knownSum = sp.charge;
    for (const [sym, st] of Object.entries(states)) knownSum -= st * els[sym];
    const value = knownSum / els[el];
    states[el] = value;
    if (!solvedTarget) solvedTarget = el;
  } else if (unknown.length === 0) {
    if (!solvedTarget) solvedTarget = order[0];
  } else if (solvedTarget && unknown.includes(solvedTarget)) {
    throw new Error(`Oxidation states are underdetermined for ${sp.formula}: more than one element is unknown (${unknown.join(', ')}).`);
  }
  if (solvedTarget) {
    if (!(solvedTarget in states)) throw new Error(`Element "${solvedTarget}" is not present in ${sp.formula}.`);
    solvedState = states[solvedTarget];
  }
  let sum = 0;
  for (const [sym, st] of Object.entries(states)) sum += st * els[sym];
  const formattedStates = {};
  for (const el of order) formattedStates[el] = states[el] == null ? null : (states[el] > 0 ? `+${states[el]}` : String(states[el]));
  const targetText = solvedTarget ? `${solvedTarget}: ${formattedStates[solvedTarget] ?? solvedState}` : order.map(el => `${el}: ${formattedStates[el] ?? '?'}`).join(', ');
  const steps = [
    'The sum of oxidation states equals the overall charge of the species.',
    'Assign fixed states first: F = −1, O = −2 (peroxides −1), H = +1 with nonmetals, group 1 = +1, group 2 = +2.',
    `Solve for the remaining element so the sum equals ${sp.charge >= 0 ? '+' : ''}${sp.charge}.`,
  ];
  return {
    ok: true,
    formula: sp.formula,
    displayFormula: speciesDisplayFormula(sp.formula, sp.charge),
    charge: sp.charge,
    states,
    formattedStates,
    order,
    target: solvedTarget,
    targetState: solvedState,
    targetFormatted: solvedTarget ? formattedStates[solvedTarget] : null,
    formatted: targetText,
    text: targetText,
    latex: solvedTarget ? `\\mathrm{${solvedTarget}} = ${formattedStates[solvedTarget]}` : Object.entries(formattedStates).map(([el, st]) => `\\mathrm{${el}} = ${st}`).join(',\\ '),
    sumCheck: sum,
    balanced: Math.abs(sum - sp.charge) < 1e-9,
    steps,
  };
}

/** Analyse a complete redox equation and identify oxidised/reduced elements. */
export function redoxAnalysis(input) {
  let reaction;
  try { reaction = balanceReaction(input); } catch (err) { throw new Error(`Could not balance the reaction: ${err.message}`); }
  const before = new Map();
  const after = new Map();
  const collect = (list, map) => {
    for (const sp of list) {
      try {
        const ox = oxidationStates(sp.formula);
        for (const [el, st] of Object.entries(ox.states)) {
          if (st == null) continue;
          if (!map.has(el)) map.set(el, []);
          map.get(el).push({ state: st, species: sp.formula });
        }
      } catch { /* skip species whose states are underdetermined */ }
    }
  };
  collect(reaction.reactants, before);
  collect(reaction.products, after);
  const changes = [];
  for (const [el, starts] of before.entries()) {
    const ends = after.get(el) || [];
    if (!ends.length) continue;
    const s = starts[0].state, e = ends[0].state;
    if (s !== e) changes.push({ element: el, from: s, to: e, change: e - s, oxidised: e > s, reduced: e < s });
  }
  return {
    ok: true,
    equation: reaction.equation,
    changes,
    oxidised: changes.filter(c => c.oxidised).map(c => c.element),
    reduced: changes.filter(c => c.reduced).map(c => c.element),
    steps: changes.map(c => `${c.element}: ${c.from > 0 ? '+' : ''}${c.from} → ${c.to > 0 ? '+' : ''}${c.to} (${c.oxidised ? 'oxidation' : 'reduction'})`),
  };
}

// ---------------------------------------------------------------------------
// Net ionic equations
// ---------------------------------------------------------------------------
function ionLabel(formula, charge) {
  return formatIon(formula, charge);
}

function strongElectrolyteIons(formula) {
  const normalized = normalizeChemText(formula);
  const acid = ACIDS[normalized];
  if (acid && acid.strong) {
    const hCount = Math.abs(acid.anionCharge);
    const list = Array.from({ length: hCount }, () => ({ formula: 'H', charge: 1 }));
    list.push({ formula: acid.anion, charge: acid.anionCharge });
    return list;
  }
  const base = BASES[normalized];
  if (base && base.strong) {
    const ohCount = base.cationCharge;
    const list = [{ formula: base.cation, charge: base.cationCharge }];
    for (let i = 0; i < ohCount; i++) list.push({ formula: 'OH', charge: -1 });
    return list;
  }
  const d = decomposeIonic(normalized);
  if (d && isSoluble(normalized, d.anion.formula, d.cation.formula)) {
    const list = [];
    for (let i = 0; i < d.cationCount; i++) list.push({ formula: d.cation.formula, charge: d.cation.charge });
    for (let i = 0; i < d.anionCount; i++) list.push({ formula: d.anion.formula, charge: d.anion.charge });
    return list;
  }
  return null;
}

/** Derive the net ionic equation from a complete or predicted reaction. */
export function netIonicEquation(input) {
  let reaction;
  if (typeof input === 'object' && input && input.reactants && input.products) reaction = input;
  else {
    const split = splitReactionInput(input);
    if (!split.hasArrow || !split.rightText.trim()) {
      reaction = predictProducts(input);
      if (reaction.noReaction) {
        return { ok: false, noReaction: true, message: reaction.explanation, equation: 'No reaction', text: 'No reaction', latex: '' };
      }
    } else {
      reaction = balanceReaction(input);
    }
  }
  if (reaction.noReaction) return { ok: false, noReaction: true, message: reaction.explanation, equation: 'No reaction', text: 'No reaction', latex: '' };

  const leftMap = new Map();
  const rightMap = new Map();
  const formulaWithCharge = (formula, charge) => {
    const f = String(formula || '');
    if (!charge || /(?:\^\d*[+-]|[+-])$/.test(f)) return f;
    const mag = Math.abs(charge);
    return `${f}^${mag > 1 ? mag : ''}${charge > 0 ? '+' : '-'}`;
  };
  const namedIon = (ion) => {
    const lookup = formulaWithCharge(ion.formula, ion.charge || 0);
    const known = ion.nameKnown != null ? !!ion.nameKnown : !!nameForFormula(lookup);
    const name = ion.name || nameForFormula(lookup) || ion.formula;
    return { ...ion, name, nameKnown: known };
  };
  const addIon = (map, ion, count) => {
    const key = `${ion.formula}|${ion.charge}`;
    if (!map.has(key)) map.set(key, { ...namedIon(ion), count: 0 });
    map.get(key).count += count;
  };
  let hadChargedSpecies = false;
  let splitStrongElectrolyte = false;
  const splitOne = (sp, sideMap, coefficient) => {
    const charge = Number(sp.charge || 0);
    if (charge !== 0) {
      hadChargedSpecies = true;
      addIon(sideMap, {
        formula: speciesBaseFormula(sp.formula, charge),
        charge,
        molecular: false,
        state: sp.state || null,
        name: sp.name || null,
        nameKnown: sp.nameKnown,
      }, coefficient);
      return;
    }
    const ionic = sp.state && sp.state !== 'aq' ? null : strongElectrolyteIons(sp.formula);
    if (ionic && ionic.length) {
      splitStrongElectrolyte = true;
      for (const ion of ionic) addIon(sideMap, ion, coefficient);
    } else {
      addIon(sideMap, { formula: sp.formula, charge: 0, molecular: true, state: sp.state, name: sp.name || null, nameKnown: sp.nameKnown }, coefficient);
    }
  };
  reaction.reactants.forEach((sp, i) => splitOne(sp, leftMap, Number(reaction.coefficients[i])));
  reaction.products.forEach((sp, i) => splitOne(sp, rightMap, Number(reaction.coefficients[reaction.reactants.length + i])));

  for (const [, left] of [...leftMap.entries()]) {
    const key = `${left.formula}|${left.charge}`;
    const right = rightMap.get(key);
    if (!right) continue;
    const cancel = Math.min(left.count, right.count);
    left.count -= cancel;
    right.count -= cancel;
  }
  const collect = map => [...map.values()].filter(x => x.count > 0);
  const leftIons = collect(leftMap);
  const rightIons = collect(rightMap);
  if (!leftIons.length && !rightIons.length) {
    return { ok: false, noReaction: true, message: 'All ions are spectators; there is no net ionic change.', equation: 'No net ionic reaction', text: 'No net ionic reaction', latex: '' };
  }
  const gcdCounts = list => list.reduce((g, x) => gcdBig(BigInt(g), BigInt(x.count)), 0n) || 1n;
  let g = gcdBig(gcdCounts(leftIons), gcdCounts(rightIons));
  if (g <= 0n) g = 1n;
  const fmtList = list => list.map(x => {
    const c = Number(BigInt(x.count) / g);
    const prefix = c === 1 ? '' : String(c);
    if (x.molecular) return `${prefix}${x.formula}${x.state ? `(${x.state})` : ''}`;
    return `${prefix}${ionLabel(x.formula, x.charge)}`;
  }).join(' + ');
  const displayList = list => list.map(x => {
    const c = Number(BigInt(x.count) / g);
    const prefix = c === 1 ? '' : String(c);
    if (x.molecular) return `${prefix}${toUnicodeFormula(x.formula)}${x.state ? `(${x.state})` : ''}`;
    return `${prefix}${ionLabel(x.formula, x.charge)}`;
  }).join(' + ');
  const equation = `${fmtList(leftIons)} → ${fmtList(rightIons)}`;
  const display = `${displayList(leftIons)} → ${displayList(rightIons)}`;
  const latexParts = list => list.map(x => {
    const c = Number(BigInt(x.count) / g);
    const prefix = c === 1 ? '' : String(c);
    if (x.molecular) return `${prefix}${x.formula}${x.state ? `(${x.state})` : ''}`;
    const charge = Math.abs(x.charge) === 1 ? (x.charge > 0 ? '+' : '-') : `${Math.abs(x.charge)}${x.charge > 0 ? '+' : '-'}`;
    return `${prefix}${x.formula}^${charge}`;
  }).join(' + ');
  const latex = `\\ce{${latexParts(leftIons)} -> ${latexParts(rightIons)}}`;
  const ionic = hadChargedSpecies || leftIons.some(x => !x.molecular) || rightIons.some(x => !x.molecular);
  const alreadyIonic = hadChargedSpecies && !splitStrongElectrolyte;
  const spectatorKeys = [...new Set([...leftMap.entries(), ...rightMap.entries()].filter(([, v]) => v.count === 0).map(([key]) => key))];
  const spectatorRecords = spectatorKeys.map(key => {
    const entry = leftMap.get(key) || rightMap.get(key);
    const lookup = formulaWithCharge(entry.formula, entry.charge || 0);
    const known = entry.nameKnown != null ? !!entry.nameKnown : !!nameForFormula(lookup);
    return {
      formula: entry.formula,
      charge: entry.charge,
      name: entry.name || nameForFormula(lookup) || entry.formula,
      name_known: known,
    };
  });
  const steps = ionic
    ? [
        alreadyIonic
          ? 'The equation is already written as ions; no further ionisation is needed.'
          : 'Write soluble strong electrolytes as separate ions; keep solids, gases, water and weak electrolytes molecular.',
        'Cancel identical spectator ions from both sides.',
        `Net ionic equation: ${display}`,
      ]
    : [
        'No soluble strong electrolyte is present; keep solids, gases, water and weak electrolytes molecular.',
        `Net ionic equation: ${display}`,
      ];
  return {
    ok: true,
    ionic,
    alreadyIonic,
    outcome: ionic ? 'reaction' : 'not_ionic',
    equation,
    display,
    latex,
    text: display,
    left: leftIons.map(x => ({ ...x, coefficient: Number(BigInt(x.count) / g) })),
    right: rightIons.map(x => ({ ...x, coefficient: Number(BigInt(x.count) / g) })),
    spectators: spectatorKeys,
    spectator_names: spectatorRecords.map(x => x.name),
    spectator_records: spectatorRecords,
    molecularEquation: reaction.equation,
    ...(ionic ? {} : { note: 'No soluble strong electrolyte is present; the molecular equation is already the net equation.' }),
    steps,
  };
}

// ---------------------------------------------------------------------------
// Electrochemistry
// ---------------------------------------------------------------------------
export const STANDARD_POTENTIALS = {
  'Li+/Li': -3.04, 'K+/K': -2.93, 'Ca2+/Ca': -2.87, 'Na+/Na': -2.71,
  'Mg2+/Mg': -2.37, 'Al3+/Al': -1.66, 'Zn2+/Zn': -0.76, 'Cr3+/Cr': -0.74,
  'Fe2+/Fe': -0.44, 'Cd2+/Cd': -0.40, 'Co2+/Co': -0.28, 'Ni2+/Ni': -0.25,
  'Sn2+/Sn': -0.14, 'Pb2+/Pb': -0.13, '2H+/H2': 0.00, 'Cu2+/Cu': 0.34,
  'I2/I-': 0.54, 'Fe3+/Fe2+': 0.77, 'Ag+/Ag': 0.80, 'Br2/Br-': 1.07,
  'O2/H2O': 1.23, 'Cl2/Cl-': 1.36, 'F2/F-': 2.87,
};

function normalizeCellText(text) {
  const map = { '⁰': '0', '¹': '1', '²': '2', '³': '3', '⁴': '4', '⁵': '5', '⁶': '6', '⁷': '7', '⁸': '8', '⁹': '9', '⁺': '+', '⁻': '-' };
  return String(text ?? '').trim()
    .replace(/[‖∥]/g, '||')
    .replace(/[│¦]/g, '|')
    .replace(/[⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻]/g, ch => map[ch] || ch)
    .replace(/[−–—]/g, '-')
    .replace(/\s+/g, ' ');
}

function baseSpeciesFormula(species, fallback = '') {
  if (species && Array.isArray(species.order) && species.elements && species.order.length === 1) {
    const el = species.order[0];
    const count = Number(species.elements[el]) || 1;
    return `${el}${count > 1 ? count : ''}`;
  }
  const raw = String(species?.formula ?? fallback ?? '');
  return raw.replace(/\^\d*[+-]$/, '').replace(/[+-]$/, '');
}

function parseElectrodeIon(side) {
  const parts = side.split('|').map(x => x.trim()).filter(Boolean);
  if (parts.length < 2) return null;
  const metal = parts.find(p => /^[A-Z][a-z]?$/.test(p));
  const ionText = parts.find(p => p !== metal && /[A-Z]/.test(p));
  if (!metal || !ionText) return null;
  let ion;
  try { ion = parseSpecies(ionText); } catch { return null; }
  const signedCharge = Number(ion.charge) || 0;
  const charge = Math.abs(signedCharge) || (OXIDATION_CHARGES[metal] || 2);
  const base = baseSpeciesFormula(ion, ionText);
  return { metal, ion: ion.formula, base, charge, signedCharge: signedCharge || charge, ionText };
}

function potentialKeyFor(metal, charge) {
  const candidates = [
    `${metal}${charge > 1 ? charge : ''}+/${metal}`,
    `${metal}${charge}+/${metal}`,
  ];
  for (const key of candidates) if (key in STANDARD_POTENTIALS) return key;
  return null;
}

function integerGcd(a, b) {
  a = Math.abs(a); b = Math.abs(b);
  while (b) { [a, b] = [b, a % b]; }
  return a || 1;
}

function integerLcm(a, b) {
  return Math.abs(a * b) / integerGcd(a, b) || 1;
}

function cellSpeciesLabel(base, signedCharge, ascii = false) {
  if (ascii) return `${base}${Math.abs(signedCharge) === 1 ? '' : Math.abs(signedCharge)}${signedCharge < 0 ? '-' : '+'}`;
  return formatIon(base, signedCharge);
}

function cellTerm(coeff, label) {
  return coeff > 1 ? `${coeff}${label}` : label;
}

/** Standard cell potential and Nernst equation from cell notation. */
export function electrochemistry({ cell = '', Q = null, n = null, temperature = 298.15 } = {}) {
  const text = normalizeCellText(cell);
  if (!text) throw new Error('Enter a cell notation such as Zn | Zn2+ || Cu2+ | Cu.');
  const halves = text.split('||');
  if (halves.length !== 2) throw new Error('Use "||" to separate the two half-cells.');
  const left = parseElectrodeIon(halves[0]);
  const right = parseElectrodeIon(halves[1]);
  if (!left || !right) throw new Error('Could not read the electrodes. Use notation like Zn | Zn2+ || Cu2+ | Cu.');
  const keyAnode = potentialKeyFor(left.metal, left.charge);
  const keyCathode = potentialKeyFor(right.metal, right.charge);
  if (!keyAnode || !keyCathode) throw new Error(`No standard potential is available for ${left.metal}/${right.metal}.`);
  const eAnode = STANDARD_POTENTIALS[keyAnode];
  const eCathode = STANDARD_POTENTIALS[keyCathode];
  const eCell = eCathode - eAnode;
  const anodeCharge = Math.max(1, Math.abs(left.signedCharge || left.charge));
  const cathodeCharge = Math.max(1, Math.abs(right.signedCharge || right.charge));
  const balancedElectrons = integerLcm(anodeCharge, cathodeCharge);
  const anodeMultiplier = balancedElectrons / anodeCharge;
  const cathodeMultiplier = balancedElectrons / cathodeCharge;
  const nElectrons = n != null && n !== '' ? Number(n) : balancedElectrons;
  if (!Number.isFinite(nElectrons) || nElectrons <= 0) throw new Error('The number of electrons must be a positive number.');
  const electronUnicode = balancedElectrons === 1 ? 'e⁻' : `${balancedElectrons}e⁻`;
  const electronAscii = balancedElectrons === 1 ? 'e-' : `${balancedElectrons}e-`;
  const anodeMetalUnicode = toUnicodeFormula(left.metal);
  const cathodeMetalUnicode = toUnicodeFormula(right.metal);
  const anodeIonUnicode = cellSpeciesLabel(left.base, left.signedCharge || left.charge);
  const cathodeIonUnicode = cellSpeciesLabel(right.base, right.signedCharge || right.charge);
  const anodeMetalAscii = left.metal;
  const cathodeMetalAscii = right.metal;
  const anodeIonAscii = cellSpeciesLabel(left.base, left.signedCharge || left.charge, true);
  const cathodeIonAscii = cellSpeciesLabel(right.base, right.signedCharge || right.charge, true);
  const halfOx = `${cellTerm(anodeMultiplier, anodeMetalUnicode)} → ${cellTerm(anodeMultiplier, anodeIonUnicode)} + ${electronUnicode}`;
  const halfRed = `${cellTerm(cathodeMultiplier, cathodeIonUnicode)} + ${electronUnicode} → ${cellTerm(cathodeMultiplier, cathodeMetalUnicode)}`;
  const overall = `${cellTerm(anodeMultiplier, anodeMetalUnicode)} + ${cellTerm(cathodeMultiplier, cathodeIonUnicode)} → ${cellTerm(anodeMultiplier, anodeIonUnicode)} + ${cellTerm(cathodeMultiplier, cathodeMetalUnicode)}`;
  const halfOxAscii = `${cellTerm(anodeMultiplier, anodeMetalAscii)} -> ${cellTerm(anodeMultiplier, anodeIonAscii)} + ${electronAscii}`;
  const halfRedAscii = `${cellTerm(cathodeMultiplier, cathodeIonAscii)} + ${electronAscii} -> ${cellTerm(cathodeMultiplier, cathodeMetalAscii)}`;
  const overallAscii = `${cellTerm(anodeMultiplier, anodeMetalAscii)} + ${cellTerm(cathodeMultiplier, cathodeIonAscii)} -> ${cellTerm(anodeMultiplier, anodeIonAscii)} + ${cellTerm(cathodeMultiplier, cathodeMetalAscii)}`;
  const latexTerm = (coeff, base, signedCharge) => {
    const magnitude = Math.abs(signedCharge);
    const charge = signedCharge < 0 ? '-' : '+';
    const suffix = magnitude === 1 ? `^${charge}` : `^${magnitude}${charge}`;
    return `${coeff > 1 ? coeff : ''}${base}${suffix}`;
  };
  const anodeIonLatex = latexTerm(1, left.base, left.signedCharge || left.charge);
  const cathodeIonLatex = latexTerm(1, right.base, right.signedCharge || right.charge);
  const overallLatex = `\\ce{${cellTerm(anodeMultiplier, left.metal)} + ${cellTerm(cathodeMultiplier, cathodeIonLatex)} -> ${cellTerm(anodeMultiplier, anodeIonLatex)} + ${cellTerm(cathodeMultiplier, right.metal)}}`;
  let nernst = null;
  if (Q != null && Q !== '') {
    const qv = Number(Q);
    if (!Number.isFinite(qv) || qv <= 0) throw new Error('The reaction quotient Q must be a positive number.');
    const R = 8.314462618, F = 96485.33212;
    const E = eCell - (R * Number(temperature) / (nElectrons * F)) * Math.log(qv);
    nernst = { Q: qv, E, E25: eCell - (0.05916 / nElectrons) * Math.log10(qv), formatted: `${E.toFixed(2)} V` };
  }
  return {
    ok: true,
    cell: text,
    anode: { ...left, potential: eAnode, reaction: halfOx, reactionAscii: halfOxAscii },
    cathode: { ...right, potential: eCathode, reaction: halfRed, reactionAscii: halfRedAscii },
    electrons: nElectrons,
    balancedElectrons,
    eCell,
    eCellFormatted: `${fmtFixed(eCell, 2)} V`,
    formatted: `E°cell = ${fmtFixed(eCell, 2)} V`,
    value: fmtFixed(eCell, 2),
    latex: `E^\\circ_{\\mathrm{cell}} = ${fmtFixed(eCell, 2)}\\ \\mathrm{V}`,
    text: `E°cell = ${fmtFixed(eCell, 2)} V`,
    halfReactions: {
      oxidation: halfOx,
      reduction: halfRed,
      oxidationAscii: halfOxAscii,
      reductionAscii: halfRedAscii,
    },
    overallReaction: overall,
    overallReactionAscii: overallAscii,
    overallLatex,
    spontaneous: eCell > 0,
    nernst,
    steps: [
      'E°cell = E°cathode − E°anode.',
      `Cathode (${right.metal}): ${fmtFixed(eCathode, 2)} V; anode (${left.metal}): ${fmtFixed(eAnode, 2)} V.`,
      `E°cell = ${fmtFixed(eCathode, 2)} − (${fmtFixed(eAnode, 2)}) = ${fmtFixed(eCell, 2)} V`,
      eCell > 0 ? 'Positive cell potential: the reaction is spontaneous under standard conditions.' : 'Negative cell potential: the reverse reaction is spontaneous under standard conditions.',
    ],
  };
}

export default {
  ATOMIC_WEIGHTS, ELEMENT_NAMES, formatSignificant, toUnicodeFormula, formatIon,
  normalizeChemText, splitSpeciesSide, splitReactionInput, parseSpecies, parseFormula,
  balanceReaction, balanceReactionOrPredict, balanceOrPredict, molarMass, percentComposition, empiricalFormula, molecularFormula,
  predictProducts, classifyReaction, stoichiometry, dilution, molarity, ph, gasLaw,
  combinedGasLaw, oxidationStates, redoxAnalysis, netIonicEquation, electrochemistry,
  decomposeIonic, isSoluble, STANDARD_POTENTIALS,
};
