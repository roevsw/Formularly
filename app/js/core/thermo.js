/**
 * Chemical thermodynamics, equilibrium and electrochemistry for the calculator.
 *
 * Pure ES module with no runtime dependencies; data come from
 * ``./thermo-data.js`` (generated from ``data/thermo.json``), the same file the
 * Python module ``equation_editor/thermo.py`` reads.  Every public function
 * returns a plain JSON-serialisable object containing ``ok``, ``tool``,
 * ``steps`` (worked steps) and ``summary``; invalid input throws ThermoError.
 *
 * Conventions match the Python module:
 *   - standard state 298.15 K, 1 bar; aqueous ions with H+(aq) = 0
 *   - dHf/dGf in kJ/mol, S in J/(mol*K)
 *   - Kp = Kc (RT)^delta_n with R = 0.082057366080960 L*atm/(mol*K)
 *   - ICE calculations use concentrations in mol/L (Kc)
 */
import THERMO_DATA from './thermo-data.js';
import { alignPreferred, chooseBalance, speciesSignature } from './balance-core.js';
import { halfReactionCandidate } from './oxidation.js';

export class ThermoError extends Error {
  constructor(message) {
    super(message);
    this.name = 'ThermoError';
  }
}

export { THERMO_DATA };
export const CONSTANTS = THERMO_DATA.constants;
const R_GAS = Number(CONSTANTS.R_J_per_mol_K);
const R_ATM = Number(CONSTANTS.R_L_atm_per_mol_K);
const R_BAR = Number(CONSTANTS.R_L_bar_per_mol_K);
const FARADAY = Number(CONSTANTS.F_C_per_mol);
const T_STD = Number(CONSTANTS.T_standard_K);

export const ELEMENT_SYMBOLS = [
  'H', 'He', 'Li', 'Be', 'B', 'C', 'N', 'O', 'F', 'Ne', 'Na', 'Mg', 'Al', 'Si', 'P', 'S', 'Cl', 'Ar', 'K', 'Ca',
  'Sc', 'Ti', 'V', 'Cr', 'Mn', 'Fe', 'Co', 'Ni', 'Cu', 'Zn', 'Ga', 'Ge', 'As', 'Se', 'Br', 'Kr', 'Rb', 'Sr', 'Y', 'Zr',
  'Nb', 'Mo', 'Tc', 'Ru', 'Rh', 'Pd', 'Ag', 'Cd', 'In', 'Sn', 'Sb', 'Te', 'I', 'Xe', 'Cs', 'Ba', 'La', 'Ce', 'Pr', 'Nd',
  'Pm', 'Sm', 'Eu', 'Gd', 'Tb', 'Dy', 'Ho', 'Er', 'Tm', 'Yb', 'Lu', 'Hf', 'Ta', 'W', 'Re', 'Os', 'Ir', 'Pt', 'Au', 'Hg',
  'Tl', 'Pb', 'Bi', 'Po', 'At', 'Rn', 'Fr', 'Ra', 'Ac', 'Th', 'Pa', 'U', 'Np', 'Pu', 'Am', 'Cm', 'Bk', 'Cf', 'Es', 'Fm',
  'Md', 'No', 'Lr', 'Rf', 'Db', 'Sg', 'Bh', 'Hs', 'Mt', 'Ds', 'Rg', 'Cn', 'Nh', 'Fl', 'Mc', 'Lv', 'Ts', 'Og',
];
const ELEMENT_SET = new Set(ELEMENT_SYMBOLS);

// ---------------------------------------------------------------------------
// Exact rational arithmetic (BigInt) for equation balancing
// ---------------------------------------------------------------------------
function bigGcd(a, b) {
  a = a < 0n ? -a : a;
  b = b < 0n ? -b : b;
  while (b) { const t = a % b; a = b; b = t; }
  return a;
}
function bigLcm(a, b) {
  if (a === 0n || b === 0n) return 0n;
  const g = bigGcd(a, b);
  return (a < 0n ? -a : a) / g * (b < 0n ? -b : b);
}
class Frac {
  constructor(n, d = 1n) {
    n = BigInt(n); d = BigInt(d);
    if (d === 0n) throw new ThermoError('Division by zero in stoichiometry.');
    if (d < 0n) { n = -n; d = -d; }
    const g = bigGcd(n, d) || 1n;
    this.n = n / g; this.d = d / g;
  }
  static from(x) {
    if (x instanceof Frac) return x;
    if (typeof x === 'bigint') return new Frac(x, 1n);
    if (typeof x === 'number') {
      if (!isFinite(x)) throw new ThermoError('Non-finite coefficient.');
      if (Number.isInteger(x)) return new Frac(BigInt(x), 1n);
      const s = String(x);
      const m = s.match(/^(\d+)(?:\.(\d+))?$/);
      if (m) {
        const decimals = (m[2] || '').length;
        const den = 10n ** BigInt(decimals);
        return new Frac(BigInt(m[1] + (m[2] || '')), den);
      }
      return new Frac(BigInt(Math.round(x * 1e9)), 1000000000n);
    }
    const s = String(x).trim();
    const m = s.match(/^([+-]?\d+)\s*\/\s*(\d+)$/);
    if (m) return new Frac(BigInt(m[1]), BigInt(m[2]));
    const d = s.match(/^([+-]?\d+)(?:\.(\d+))?$/);
    if (d) {
      const decimals = (d[2] || '').length;
      const den = 10n ** BigInt(decimals);
      return new Frac(BigInt(d[1] + (d[2] || '')), den);
    }
    throw new ThermoError(`Invalid coefficient '${x}'.`);
  }
  add(o) { o = Frac.from(o); return new Frac(this.n * o.d + o.n * this.d, this.d * o.d); }
  sub(o) { o = Frac.from(o); return new Frac(this.n * o.d - o.n * this.d, this.d * o.d); }
  mul(o) { o = Frac.from(o); return new Frac(this.n * o.n, this.d * o.d); }
  div(o) { o = Frac.from(o); return new Frac(this.n * o.d, this.d * o.n); }
  neg() { return new Frac(-this.n, this.d); }
  isZero() { return this.n === 0n; }
  sign() { return this.n > 0n ? 1 : (this.n < 0n ? -1 : 0); }
  toNumber() { return Number(this.n) / Number(this.d); }
  toString() { return this.d === 1n ? this.n.toString() : `${this.n}/${this.d}`; }
}

// ---------------------------------------------------------------------------
// Input normalisation and formula parsing
// ---------------------------------------------------------------------------
const SUPERSCRIPT = { '⁰': '0', '¹': '1', '²': '2', '³': '3', '⁴': '4', '⁵': '5', '⁶': '6', '⁷': '7', '⁸': '8', '⁹': '9', '⁺': '+', '⁻': '-' };
const SUBSCRIPT = { '₀': '0', '₁': '1', '₂': '2', '₃': '3', '₄': '4', '₅': '5', '₆': '6', '₇': '7', '₈': '8', '₉': '9' };

function normalizeUnicodeScripts(text) {
  const chars = Array.from(String(text));
  let out = '';
  for (let i = 0; i < chars.length; i++) {
    const ch = chars[i];
    if (ch in SUPERSCRIPT) {
      let buf = '';
      while (i < chars.length && chars[i] in SUPERSCRIPT) { buf += SUPERSCRIPT[chars[i]]; i++; }
      out += '^' + buf;
      i--;
      continue;
    }
    if (ch in SUBSCRIPT) {
      while (i < chars.length && chars[i] in SUBSCRIPT) { out += SUBSCRIPT[chars[i]]; i++; }
      i--;
      continue;
    }
    out += ch;
  }
  return out;
}

export function normalizeChemInput(input) {
  let s = String(input ?? '').trim();
  s = s.replace(/^\$+|\$+$/g, '').trim();
  s = s.replace(/^\\ce\s*\{([\s\S]*)\}$/, '$1');
  s = s.replace(/^\\pu\s*\{([\s\S]*)\}$/, '$1');
  const repl = [
    [/\\rightleftharpoons|\\leftrightharpoons/g, '⇌'],
    [/\\longleftrightarrow/g, '↔'],
    [/\\longrightarrow/g, '→'],
    [/\\longleftarrow/g, '←'],
    [/\\leftrightarrow/g, '↔'],
    [/\\leftarrow/g, '←'],
    [/\\rightarrow/g, '→'],
    [/\\Longrightarrow/g, '⇒'],
    [/\\Longleftarrow/g, '⇐'],
    [/\\Longleftrightarrow/g, '⇔'],
    [/\\Rightarrow/g, '⇒'],
    [/\\Leftarrow/g, '⇐'],
    [/\\Leftrightarrow/g, '⇔'],
    [/\\to\b/g, '→'],
    [/\\gets\b/g, '←'],
    [/\\uparrow/g, '↑'],
    [/\\downarrow/g, '↓'],
    [/\\Delta/g, 'Δ'],
    [/\\delta/g, 'δ'],
    [/\\alpha/g, 'α'],
    [/\\beta/g, 'β'],
    [/\\gamma/g, 'γ'],
    [/\\degree|\\circ/g, '°'],
    [/\\pm/g, '±'],
    [/\\cdot|\\cdots|\\ldots/g, '·'],
    [/\\mathrm\{([^{}]*)\}/g, '$1'],
    [/\\text\{([^{}]*)\}/g, '$1'],
    [/\\mathbf\{([^{}]*)\}/g, '$1'],
    [/\\mathit\{([^{}]*)\}/g, '$1'],
    [/\\quad|\\qquad/g, ' '],
    [/\\[,;:! ]/g, ' '],
  ];
  for (const [pat, rep] of repl) s = s.replace(pat, rep);
  s = s.replace(/−/g, '-').replace(/–/g, '-');
  s = normalizeUnicodeScripts(s);
  s = s.replace(/\s+/g, ' ').trim();
  s = s.replace(/\\ce\s*\{([^{}]*)\}/g, '$1');
  s = s.replace(/\\pu\s*\{([^{}]*)\}/g, '$1');
  if (!s.includes('^')) s = s.replace(/[{}]/g, '');
  s = s.replace(/([A-Za-z0-9)\]])\s*\.\s*(?=\d*[A-Z([])/g, '$1·');
  return s;
}

function extractState(text) {
  const m = String(text).match(/\((s|l|g|aq|cr|am)(?:,[^)]*)?\)\s*$/);
  if (!m) return [String(text).trim(), null];
  return [String(text).slice(0, m.index).trim(), m[1]];
}

function parseElements(s, pos = 0, closer = null) {
  const out = {};
  let i = pos;
  while (i < s.length) {
    const ch = s[i];
    if (ch === closer) return [out, i + 1];
    if (/\s/.test(ch)) { i++; continue; }
    if (ch === '(' || ch === '[') {
      const close = ch === '(' ? ')' : ']';
      let inner;
      [inner, i] = parseElements(s, i + 1, close);
      let j = i;
      while (j < s.length && /[0-9]/.test(s[j])) j++;
      const mult = j > i ? parseInt(s.slice(i, j), 10) : 1;
      for (const [el, cnt] of Object.entries(inner)) out[el] = (out[el] || 0) + cnt * mult;
      i = j;
      continue;
    }
    if (ch === closer) return [out, i + 1];
    if (ch >= 'A' && ch <= 'Z') {
      let j = i + 1;
      if (j < s.length && s[j] >= 'a' && s[j] <= 'z') j++;
      let sym = s.slice(i, j);
      if (!ELEMENT_SET.has(sym)) {
        if (ELEMENT_SET.has(s[i])) { sym = s[i]; j = i + 1; }
        else throw new ThermoError(`Unknown element symbol '${sym}' in formula '${s}'.`);
      }
      i = j;
      while (i < s.length && /[0-9]/.test(s[i])) i++;
      const cnt = i > j ? parseInt(s.slice(j, i), 10) : 1;
      out[sym] = (out[sym] || 0) + cnt;
      continue;
    }
    if (ch === ')' || ch === ']') throw new ThermoError(`Unbalanced brackets in formula '${s}'.`);
    throw new ThermoError(`Unexpected character '${ch}' in formula '${s}'.`);
  }
  if (closer !== null) throw new ThermoError(`Unbalanced brackets in formula '${s}'.`);
  return [out, i];
}

function parseFormulaNoState(text) {
  let s = String(text).trim();
  if (!s) throw new ThermoError('Empty chemical formula.');
  if (/^e\s*\^?\s*[-−]$/.test(s) || s === 'e-' || s === 'e−') return [{}, -1, true];
  s = s.replace(/^\^(?:\{\d+\}|\d+)(?:_(?:\{\d+\}|\d+))?/, '');
  let charge = 0;
  let m = s.match(/\^\s*\{?\s*(\d*)\s*([+\-])\s*\}?\s*$/);
  if (m) {
    const mag = m[1] ? parseInt(m[1], 10) : 1;
    charge = m[2] === '+' ? mag : -mag;
    s = s.slice(0, m.index).trim();
  } else if ((m = s.match(/([+\-])(\d+)\s*$/))) {
    const mag = parseInt(m[2], 10);
    charge = m[1] === '+' ? mag : -mag;
    s = s.slice(0, m.index).trim();
  } else if ((m = s.match(/([+\-])\1\s*$/))) {
    charge = m[1] === '+' ? 2 : -2;
    s = s.slice(0, m.index).trim();
  } else if ((m = s.match(/([+\-])\s*$/))) {
    const sign = m[1] === '+' ? 1 : -1;
    const body = s.slice(0, m.index).trim();
    const m2 = body.match(/^([A-Z][a-z]?)(\d+)$/);
    if (m2) {
      charge = parseInt(m2[2], 10) * sign;
      s = m2[1];
    } else {
      const m3 = body.match(/([\]\)])(\d+)$/);
      if (m3) {
        charge = parseInt(m3[2], 10) * sign;
        s = body.slice(0, m3.index + 1);
      } else {
        charge = sign;
        s = body;
      }
    }
  }
  if (/[·⋅.]/.test(s)) {
    const parts = s.split(/[·⋅.]/).filter(p => p.trim());
    const total = {};
    let totalCharge = 0;
    parts.forEach((partRaw, idx) => {
      let part = partRaw.trim();
      let mult = 1;
      if (idx > 0) {
        const mm = part.match(/^(\d+)\s*(?=[A-Z([])/);
        if (mm) { mult = parseInt(mm[1], 10); part = part.slice(mm[0].length); }
      }
      const [subEl, subQ, subE] = parseFormulaNoState(part);
      if (subE) throw new ThermoError(`Unexpected electron in hydrate formula '${text}'.`);
      for (const [el, cnt] of Object.entries(subEl)) total[el] = (total[el] || 0) + cnt * mult;
      totalCharge += subQ * mult;
    });
    return [total, totalCharge + charge, false];
  }
  const [els] = parseElements(s);
  if (!Object.keys(els).length) throw new ThermoError(`Could not read a chemical formula from '${text}'.`);
  return [els, charge, false];
}

export function formulaSignature(parsed) {
  const entries = Object.entries(parsed.elements || {}).filter(([, v]) => v).sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0));
  return entries.map(([k, v]) => `${k}${v}`).join('') + '|' + String(parsed.charge | 0);
}

export function parseFormula(formula) {
  const raw = normalizeChemInput(formula);
  if (!raw) throw new ThermoError('Empty chemical formula.');
  const [body, state] = extractState(raw);
  const [elements, charge, isElectron] = parseFormulaNoState(body);
  const formulaText = body.replace(/^\^(?:\{\d+\}|\d+)(?:_(?:\{\d+\}|\d+))?/, '');
  const sortedElements = {};
  for (const k of Object.keys(elements).sort()) sortedElements[k] = elements[k];
  const parsed = {
    raw,
    formula: formulaText,
    elements: sortedElements,
    charge: Math.trunc(charge),
    state,
    is_electron: Boolean(isElectron),
  };
  parsed.signature = formulaSignature(parsed);
  parsed.display = formulaText + (state ? `(${state})` : '');
  return parsed;
}

function signatureOf(text) { return parseFormula(text).signature; }

// ---------------------------------------------------------------------------
// Species index
// ---------------------------------------------------------------------------
const BY_SIG = new Map();
const BY_NAME = new Map();
const SPECIES_BY_DISPLAY = new Map();
for (const entry of THERMO_DATA.species) {
  const p = parseFormula(entry.formula);
  const item = { ...entry, _sig: p.signature, _display: p.formula + (entry.state ? `(${entry.state})` : '') };
  if (!BY_SIG.has(p.signature)) BY_SIG.set(p.signature, []);
  BY_SIG.get(p.signature).push(item);
  const nameKey = String(entry.name || '').toLowerCase();
  if (!BY_NAME.has(nameKey)) BY_NAME.set(nameKey, []);
  BY_NAME.get(nameKey).push(item);
  const dispKey = item._display.toLowerCase();
  if (!BY_NAME.has(dispKey)) BY_NAME.set(dispKey, []);
  BY_NAME.get(dispKey).push(item);
  SPECIES_BY_DISPLAY.set(item._display, item);
}

function lookupSpeciesParsed(parsed, context = '') {
  const candidates = BY_SIG.get(parsed.signature) || [];
  if (!candidates.length) {
    const where = context ? ` in ${context}` : '';
    throw new ThermoError(`No thermodynamic data for '${parsed.display || parsed.formula}'${where}.`);
  }
  if (parsed.state) {
    const hit = candidates.find(c => c.state === parsed.state);
    if (hit) return hit;
    const states = Array.from(new Set(candidates.map(c => c.state))).sort().join(', ');
    throw new ThermoError(`No data for '${parsed.formula}(${parsed.state})'; available phases: ${states}.`);
  }
  return candidates.find(c => c.standard) || candidates[0];
}

export function speciesData(name) {
  if (name && typeof name === 'object' && 'dHf' in name) return name;
  const text = String(name ?? '').trim();
  if (!text) throw new ThermoError('Empty species name.');
  const [body, state] = extractState(normalizeChemInput(text));
  const hits = BY_NAME.get(text.toLowerCase()) || BY_NAME.get(body.toLowerCase());
  if (hits && hits.length) {
    if (state) {
      const hit = hits.find(h => h.state === state);
      if (hit) return stripInternal(hit);
      const states = Array.from(new Set(hits.map(h => h.state))).sort().join(', ');
      throw new ThermoError(`No data for '${body}(${state})'; available phases: ${states}.`);
    }
    return stripInternal(hits.find(h => h.standard) || hits[0]);
  }
  let parsed;
  try { parsed = parseFormula(text); } catch (e) {
    throw new ThermoError(`Unknown species '${text}': not a formula or known name.`);
  }
  return stripInternal(lookupSpeciesParsed(parsed, `species '${text}'`));
}
function stripInternal(item) {
  const out = { ...item };
  delete out._sig; delete out._display;
  return out;
}

// ---------------------------------------------------------------------------
// Equation parsing and exact balancing
// ---------------------------------------------------------------------------
const ARROW_RE = /(<=>|<->|<--|-->|<=|=>|->|<-|⇌|⇄|→|←|↔|⇒|⇐|⟺|⟹|⟶|⟵)/;
const COEF_RE = /^\s*(?:(\d+)\s*\/\s*(\d+)|(\d+(?:\.\d+)?)|([½¼¾]))\s*/;
const UNICODE_FRACTIONS = { '½': [1n, 2n], '¼': [1n, 4n], '¾': [3n, 4n] };

function splitSide(sideRaw) {
  const side = sideRaw.trim();
  if (!side) return [];
  if (/\s+\+\s+/.test(side)) return side.split(/\s+\+\s+/).map(s => s.trim()).filter(Boolean);
  const out = [];
  let cur = '';
  for (let idx = 0; idx < side.length; idx++) {
    const ch = side[idx];
    if (ch === '+') {
      const prev = idx > 0 ? side[idx - 1] : '';
      const nxt = idx + 1 < side.length ? side[idx + 1] : '';
      const isCharge = '^−-'.includes(prev) || ' )]('.includes(nxt) || nxt === '';
      const starts = Boolean(nxt) && /[A-Z0-9([]/.test(nxt);
      if (!isCharge && starts && cur.trim()) { out.push(cur.trim()); cur = ''; continue; }
    }
    cur += ch;
  }
  if (cur.trim()) out.push(cur.trim());
  return out;
}

function parseTerm(token) {
  token = token.trim();
  if (!token) throw new ThermoError('Empty species in equation.');
  let coef = new Frac(1n, 1n);
  let rest = token;
  const m = token.match(COEF_RE);
  if (m) {
    if (m[1] !== undefined) coef = new Frac(BigInt(m[1]), BigInt(m[2]));
    else if (m[3] !== undefined) coef = Frac.from(m[3]);
    else if (m[4] !== undefined) coef = new Frac(UNICODE_FRACTIONS[m[4]][0], UNICODE_FRACTIONS[m[4]][1]);
    rest = token.slice(m[0].length).trim();
  }
  const parsed = parseFormula(rest);
  return { coef, parsed, raw: token };
}

function formatCoef(coef) { return coef.d === 1n ? coef.n.toString() : `${coef.n}/${coef.d}`; }

function formatSide(terms, coefs) {
  return terms.map((term, i) => {
    const c = coefs[i];
    let prefix;
    if (c instanceof Frac) {
      if (c.n === 1n && c.d === 1n) prefix = '';
      else if (c.d === 1n) prefix = c.n.toString();
      else prefix = formatCoef(c) + ' ';
    } else {
      prefix = Number(c) === 1 ? '' : String(c);
    }
    return prefix + term.parsed.display;
  }).join(' + ');
}

function balancedTotals(terms, coefs, nReactants) {
  const totals = {};
  let charge = new Frac(0n);
  terms.forEach((term, idx) => {
    const sign = idx < nReactants ? -1 : 1;
    const c = coefs[idx];
    for (const [el, cnt] of Object.entries(term.parsed.elements)) {
      totals[el] = (totals[el] || new Frac(0n)).add(c.mul(Frac.from(sign * cnt)));
    }
    charge = charge.add(c.mul(Frac.from(sign * term.parsed.charge)));
  });
  return [totals, charge];
}

function solveIntegerBalance(terms, nReactants, preferred = []) {
  const elements = Array.from(new Set(terms.flatMap(t => Object.keys(t.parsed.elements)))).sort();
  const charged = terms.some(t => t.parsed.charge);
  const keys = elements.concat(charged ? ['charge'] : []);
  if (!keys.length) throw new ThermoError('Could not read any elements from the reaction.');
  const matrix = keys.map(el => terms.map((t, idx) => {
    const sign = idx < nReactants ? -1 : 1;
    const value = el === 'charge' ? t.parsed.charge : (t.parsed.elements[el] || 0);
    return new Frac(BigInt(sign * value), 1n);
  }));
  const chosen = chooseBalance(matrix, { maxAlternatives: 4, preferred });
  if (!chosen.ok) {
    if (chosen.code === 'no_nullspace') throw new ThermoError('This reaction has no non-trivial balanced solution.');
    throw new ThermoError('No strictly positive coefficients balance this reaction.');
  }
  return chosen;
}
export function parseReaction(equation) {
  const s = normalizeChemInput(equation);
  const m = s.match(ARROW_RE);
  if (!m) throw new ThermoError('No reaction arrow found. Use e.g. "H2 + O2 -> H2O".');
  const left = s.slice(0, m.index);
  const arrow = m[1];
  let right = s.slice(m.index + arrow.length);
  const conds = [];
  for (;;) {
    const mc = right.match(/^\s*\[([^\]]*)\]/);
    if (!mc) break;
    conds.push(mc[1].trim());
    right = right.slice(mc[0].length);
  }
  const leftTokens = splitSide(left);
  const rightTokens = splitSide(right);
  if (!leftTokens.length || !rightTokens.length) throw new ThermoError('Both sides of the reaction must contain at least one species.');
  const reactants = leftTokens.map(parseTerm);
  const products = rightTokens.map(parseTerm);
  const terms = reactants.concat(products);
  const nR = reactants.length;
  const given = terms.map(t => t.coef);
  const [totals, charge] = balancedTotals(terms, given, nR);
  const asWritten = Object.values(totals).every(v => v.isZero()) && charge.isZero();
  const preferred = [];
  try {
    const candidate = typeof equation === 'string' ? halfReactionCandidate(equation) : null;
    if (candidate) {
      const targets = terms.map((t, idx) => [
        idx < nR ? 'left' : 'right',
        speciesSignature(t.parsed.elements, t.parsed.charge),
      ]);
      const aligned = alignPreferred(candidate, targets);
      if (aligned) preferred.push(aligned);
    }
  } catch {
    // A reaction that cannot be split into half-reactions uses the linear solver only.
  }
  const chosen = solveIntegerBalance(terms, nR, preferred);
  const integerCoefs = chosen.coefficients.map(v => Number(v));
  let coefs;
  if (asWritten) {
    coefs = given.slice();
  } else {
    coefs = chosen.coefficients.map(v => new Frac(v, 1n));
  }
  const [totals2, charge2] = balancedTotals(terms, coefs, nR);
  const verified = Object.values(totals2).every(v => v.isZero()) && charge2.isZero();
  const tag = conds.map(c => `[${c}]`).join('');
  const formatBalanced = (values) => {
    let text = formatSide(reactants, values.slice(0, nR).map(v => new Frac(BigInt(v)))) + ` ${arrow} ` +
      formatSide(products, values.slice(nR).map(v => new Frac(BigInt(v))));
    if (conds.length) text = text.replace(` ${arrow} `, ` ${arrow}${tag} `);
    return text;
  };
  let eqText = formatSide(reactants, coefs.slice(0, nR)) + ` ${arrow} ` + formatSide(products, coefs.slice(nR));
  const balancedText = formatBalanced(integerCoefs);
  if (conds.length) eqText = eqText.replace(` ${arrow} `, ` ${arrow}${tag} `);
  const alternativeCoefficients = chosen.alternatives.map(vec => vec.map(v => Number(v)));
  const alternativeEquations = alternativeCoefficients.map(formatBalanced);
  return {
    input: String(equation),
    arrow,
    conditions: conds,
    reactants,
    products,
    terms,
    n_reactants: nR,
    coefficients: coefs.map(c => c.toNumber()),
    coefficient_fractions: coefs.map(c => c.toString()),
    integer_coefficients: integerCoefs,
    as_written_balanced: asWritten,
    balanced_by_solver: !asWritten,
    equation: eqText,
    balanced_equation: balancedText,
    underdetermined: chosen.underdetermined,
    degrees_of_freedom: chosen.degreesOfFreedom,
    alternatives: alternativeEquations,
    alternative_coefficients: alternativeCoefficients,
    selection_rule: chosen.selectionRule,
    latex: '\\ce{' + balancedText + '}',
    verified,
  };
}

export function balanceReaction(equation) {
  const parsed = parseReaction(equation);
  const steps = [
    { rule: 'Write the unbalanced equation', detail: parsed.equation },
    { rule: 'Set up conservation equations', detail: 'Equate atoms of each element' + (parsed.terms.some(t => t.parsed.charge) ? ' and total charge' : '') + ' on both sides using unknown coefficients.' },
    { rule: 'Solve and reduce', detail: 'Row-reduce the composition matrix and divide by the greatest common divisor.' },
  ];
  if (parsed.underdetermined) {
    const detail = parsed.selection_rule === 'half-reaction-preference'
      ? `The reaction is underdetermined (${parsed.degrees_of_freedom} independent balances); the balance from the paired half-reactions was selected.`
      : `The reaction is underdetermined (${parsed.degrees_of_freedom} independent balances); the preferred stoichiometry has the smallest total number of formula units.`;
    steps.push({ rule: 'Underdetermined system', detail });
    if (parsed.alternatives.length) {
      steps.push({ rule: 'Alternative balances', detail: parsed.alternatives.join('; ') });
    }
  }
  steps.push({ rule: 'Balanced equation', detail: parsed.balanced_equation });
  return {
    ok: true,
    tool: 'balance_reaction',
    input: String(equation),
    equation: parsed.balanced_equation,
    as_written: parsed.equation,
    coefficients: parsed.integer_coefficients,
    reactants: parsed.reactants.map(t => t.parsed.display),
    products: parsed.products.map(t => t.parsed.display),
    verified: parsed.verified,
    underdetermined: parsed.underdetermined,
    degrees_of_freedom: parsed.degrees_of_freedom,
    alternatives: parsed.alternatives,
    alternative_coefficients: parsed.alternative_coefficients,
    selection_rule: parsed.selection_rule,
    latex: parsed.latex,
    steps,
    summary: `Balanced equation: ${parsed.balanced_equation}`,
  };
}

export function reactionLatex(equation) { return parseReaction(equation).latex; }

// ---------------------------------------------------------------------------
// Formatting helpers
// ---------------------------------------------------------------------------
function fmt(x, sig = 5) {
  if (x === null || x === undefined) return 'n/a';
  if (typeof x === 'number') {
    if (Number.isNaN(x)) return 'NaN';
    if (!Number.isFinite(x)) return x > 0 ? 'inf' : '-inf';
    if (x === 0) return '0';
    const ax = Math.abs(x);
    if (ax >= 1e6 || ax < 1e-3) {
      const s = x.toExponential(sig - 1);
      let [mant, exp] = s.split('e');
      if (mant.includes('.')) mant = mant.replace(/0+$/, '').replace(/\.$/, '');
      const ei = parseInt(exp, 10);
      return `${mant}e${ei >= 0 ? '+' : ''}${ei}`;
    }
    const s = Number(x.toPrecision(sig)).toString();
    return s;
  }
  return String(x);
}
function roundSig(x, sig = 4) {
  if (!Number.isFinite(x) || x === 0) return x;
  return Number(x.toPrecision(sig));
}
function fmtLocal(x, sig = 6) {
  if (!Number.isFinite(x)) return x > 0 ? 'inf' : (x < 0 ? '-inf' : 'NaN');
  if (x === 0) return '0';
  const s = x.toFixed(sig);
  return s.replace(/\.?0+$/, '');
}

// ---------------------------------------------------------------------------
// Thermochemistry
// ---------------------------------------------------------------------------
function resolveTerms(parsedEq, useInteger = false) {
  const coefs = useInteger ? parsedEq.integer_coefficients : parsedEq.coefficients;
  const nR = parsedEq.n_reactants;
  return parsedEq.terms.map((term, idx) => {
    const sp = lookupSpeciesParsed(term.parsed, parsedEq.equation);
    return {
      index: idx,
      side: idx < nR ? 'reactant' : 'product',
      sign: idx < nR ? -1 : 1,
      coefficient: Number(coefs[idx]),
      coefficient_text: formatCoef(Frac.from(coefs[idx])),
      display: term.parsed.display,
      formula: sp.formula,
      state: sp.state,
      name: sp.name || sp.formula,
      dHf: Number(sp.dHf),
      dGf: Number(sp.dGf),
      S: Number(sp.S),
    };
  });
}

export function reactionEnthalpy(equation) {
  const parsed = parseReaction(equation);
  const terms = resolveTerms(parsed);
  let total = 0;
  for (const t of terms) total += t.sign * t.coefficient * t.dHf;
  const dH = roundSig(total, 6);
  const kind = dH < 0 ? 'exothermic' : (dH > 0 ? 'endothermic' : 'thermoneutral');
  const detailTerms = terms.map(t => `${t.display}: ${fmt(t.dHf)} kJ/mol`).join('; ');
  const arithmetic = '[' + terms.filter(t => t.side === 'product').map(t => `${fmt(t.coefficient)}×(${fmt(t.dHf)})`).join(' + ') + '] − [' +
    terms.filter(t => t.side === 'reactant').map(t => `${fmt(t.coefficient)}×(${fmt(t.dHf)})`).join(' + ') + ']';
  const steps = [
    { rule: 'Standard enthalpies of formation', detail: detailTerms },
    { rule: 'Products minus reactants', detail: `ΔH° = ${arithmetic} = ${fmt(dH)} kJ/mol` },
    { rule: 'Sign', detail: dH < 0 ? 'ΔH° < 0 (exothermic)' : (dH > 0 ? 'ΔH° > 0 (endothermic)' : 'ΔH° = 0') },
  ];
  return {
    ok: true, tool: 'reaction_enthalpy', equation: parsed.equation, balanced_equation: parsed.balanced_equation,
    dH_kJ: dH, units: 'kJ/mol', exothermic: dH < 0, terms, latex: parsed.latex, steps,
    summary: `ΔH° = ${fmt(dH)} kJ/mol (${kind}) for ${parsed.equation}`,
  };
}

export function reactionEntropy(equation) {
  const parsed = parseReaction(equation);
  const terms = resolveTerms(parsed);
  let total = 0;
  for (const t of terms) total += t.sign * t.coefficient * t.S;
  const dS = roundSig(total, 6);
  const detailTerms = terms.map(t => `${t.display}: ${fmt(t.S)} J/(mol·K)`).join('; ');
  const arithmetic = '[' + terms.filter(t => t.side === 'product').map(t => `${fmt(t.coefficient)}×(${fmt(t.S)})`).join(' + ') + '] − [' +
    terms.filter(t => t.side === 'reactant').map(t => `${fmt(t.coefficient)}×(${fmt(t.S)})`).join(' + ') + ']';
  const steps = [
    { rule: 'Standard molar entropies', detail: detailTerms },
    { rule: 'Products minus reactants', detail: `ΔS° = ${arithmetic} = ${fmt(dS)} J/(mol·K)` },
  ];
  return {
    ok: true, tool: 'reaction_entropy', equation: parsed.equation, balanced_equation: parsed.balanced_equation,
    dS_J_per_mol_K: dS, units: 'J/(mol*K)', terms, latex: parsed.latex, steps,
    summary: `ΔS° = ${fmt(dS)} J/(mol·K) for ${parsed.equation}`,
  };
}

function spontaneity(dG, dH = null, dS = null) {
  const tol = 1e-9;
  let label; let spont; let note;
  if (dG < -tol) { label = 'spontaneous'; spont = true; note = 'ΔG° < 0: the forward reaction is spontaneous under standard conditions.'; }
  else if (dG > tol) { label = 'nonspontaneous'; spont = false; note = 'ΔG° > 0: the forward reaction is nonspontaneous under standard conditions.'; }
  else { label = 'equilibrium'; spont = null; note = 'ΔG° = 0: the reaction is at equilibrium under standard conditions.'; }
  const out = { spontaneous: spont, classification: label, explanation: note };
  if (dH !== null && dS !== null && Math.abs(dS) > 1e-15) {
    if ((dH > 0 && dS > 0) || (dH < 0 && dS < 0)) {
      out.T_crossover_K = roundSig(dH * 1000.0 / dS, 6);
    }
    if (dH < 0 && dS > 0) out.dominant_factor = 'enthalpy (ΔH < 0) and entropy (ΔS > 0) both favour the reaction at every temperature';
    else if (dH > 0 && dS < 0) out.dominant_factor = 'enthalpy (ΔH > 0) and entropy (ΔS < 0) both oppose the reaction at every temperature';
    else if (dH > 0 && dS > 0) out.dominant_factor = 'entropy-driven: spontaneous above the crossover temperature';
    else if (dH < 0 && dS < 0) out.dominant_factor = 'enthalpy-driven: spontaneous below the crossover temperature';
  }
  return out;
}

export function gibbsFromDeltaHDeltaS(dHkJ, dSJK, T = T_STD) {
  if (typeof dHkJ === 'object' && dHkJ !== null) {
    const o = dHkJ;
    dHkJ = o.dH_kJ ?? o.dH; dSJK = o.dS_J_per_mol_K ?? o.dS_J_per_K ?? o.dS; T = o.T ?? o.T_K ?? T;
  }
  const dH = Number(dHkJ); const dS = Number(dSJK); const Tk = Number(T);
  if (!(Tk > 0)) throw new ThermoError('Temperature must be positive (in kelvin).');
  const dG = roundSig(dH - Tk * dS / 1000.0, 8);
  const sp = spontaneity(dG, dH, dS);
  const steps = [
    { rule: 'Gibbs energy relation', detail: 'ΔG = ΔH − TΔS' },
    { rule: 'Substitute', detail: `ΔG = (${fmt(dH)} kJ/mol) − (${fmt(Tk)} K)(${fmt(dS)} J/(mol·K))/1000 = ${fmt(dG)} kJ/mol` },
    { rule: 'Spontaneity', detail: sp.explanation },
  ];
  if ('T_crossover_K' in sp) steps.push({ rule: 'Crossover temperature', detail: `T = ΔH/ΔS = ${fmt(sp.T_crossover_K)} K (${sp.dominant_factor})` });
  return {
    ok: true, tool: 'gibbs_from_delta_h_delta_s', dH_kJ: dH, dS_J_per_mol_K: dS, T_K: Tk, dG_kJ: dG,
    ...sp, steps, summary: `ΔG = ${fmt(dG)} kJ/mol at ${fmt(Tk)} K (${sp.classification})`,
  };
}

export function reactionGibbs(equation, T = T_STD) {
  if (typeof equation === 'object' && equation !== null) { T = equation.T ?? equation.T_K ?? T; equation = equation.equation; }
  const Tk = Number(T);
  if (!(Tk > 0)) throw new ThermoError('Temperature must be positive (in kelvin).');
  const parsed = parseReaction(equation);
  const terms = resolveTerms(parsed);
  let dHsum = 0; let dSsum = 0; let dGsum = 0;
  for (const t of terms) { dHsum += t.sign * t.coefficient * t.dHf; dSsum += t.sign * t.coefficient * t.S; dGsum += t.sign * t.coefficient * t.dGf; }
  const dH = roundSig(dHsum, 6); const dS = roundSig(dSsum, 6); const dGForm = roundSig(dGsum, 6);
  const dGT = roundSig(dH - Tk * dS / 1000.0, 6);
  const sp = spontaneity(dGT, dH, dS);
  const detailTerms = terms.map(t => `${t.display}: ΔHf = ${fmt(t.dHf)} kJ/mol, S = ${fmt(t.S)} J/(mol·K), ΔGf = ${fmt(t.dGf)} kJ/mol`).join('; ');
  const steps = [
    { rule: 'Thermochemical data', detail: detailTerms },
    { rule: 'Reaction enthalpy', detail: `ΔH° = ${fmt(dH)} kJ/mol` },
    { rule: 'Reaction entropy', detail: `ΔS° = ${fmt(dS)} J/(mol·K)` },
    { rule: 'Gibbs energy at temperature', detail: `ΔG°(${fmt(Tk)} K) = ΔH° − TΔS° = ${fmt(dGT)} kJ/mol` },
    { rule: 'Formation Gibbs energies (298.15 K)', detail: `ΔG°f sum = ${fmt(dGForm)} kJ/mol` },
    { rule: 'Spontaneity', detail: sp.explanation },
  ];
  if ('T_crossover_K' in sp) steps.push({ rule: 'Crossover temperature', detail: `T = ΔH/ΔS = ${fmt(sp.T_crossover_K)} K (${sp.dominant_factor})` });
  return {
    ok: true, tool: 'reaction_gibbs', equation: parsed.equation, balanced_equation: parsed.balanced_equation,
    T_K: Tk, dH_kJ: dH, dS_J_per_mol_K: dS, dG_kJ: dGT, dG_from_formation_kJ: dGForm,
    assumptions: 'ΔH° and ΔS° are taken at 298.15 K and assumed constant with temperature (ΔCp ≈ 0).',
    terms, latex: parsed.latex, steps, ...sp,
    summary: `ΔG°(${fmt(Tk)} K) = ${fmt(dGT)} kJ/mol (${sp.classification}) for ${parsed.equation}`,
  };
}

export function deltaGFromK(K, T = T_STD) {
  if (typeof K === 'object' && K !== null) { T = K.T ?? K.T_K ?? T; K = K.K; }
  const Kf = Number(K); const Tk = Number(T);
  if (!(Kf > 0)) throw new ThermoError('Equilibrium constant K must be positive.');
  if (!(Tk > 0)) throw new ThermoError('Temperature must be positive (in kelvin).');
  const dG = roundSig(-R_GAS * Tk * Math.log(Kf) / 1000.0, 7);
  const steps = [
    { rule: 'Relation between ΔG° and K', detail: 'ΔG° = −RT ln K' },
    { rule: 'Substitute', detail: `ΔG° = −(8.314462618)(${fmt(Tk)}) ln(${fmt(Kf)}) = ${fmt(dG)} kJ/mol` },
  ];
  return { ok: true, tool: 'delta_g_from_k', K: Kf, T_K: Tk, dG_kJ: dG, steps, summary: `ΔG° = ${fmt(dG)} kJ/mol for K = ${fmt(Kf)} at ${fmt(Tk)} K` };
}

export function equilibriumConstantFromThermo(equation, T = T_STD) {
  const Tk = Number(T);
  const g = reactionGibbs(equation, Tk);
  const dG = g.dG_kJ;
  const lnK = -dG * 1000.0 / (R_GAS * Tk);
  const K = Math.exp(lnK);
  const steps = g.steps.concat([
    { rule: 'Equilibrium constant', detail: 'K = exp(−ΔG°/(RT))' },
    { rule: 'Substitute', detail: `ln K = −(${fmt(dG)}×1000)/(8.314462618×${fmt(Tk)}) = ${fmt(lnK)}; K = ${fmt(K)}` },
  ]);
  return {
    ok: true, tool: 'equilibrium_constant_from_thermo', equation: g.equation, T_K: Tk, dG_kJ: dG,
    lnK, K, spontaneous: g.spontaneous, steps, summary: `K = ${fmt(K)} at ${fmt(Tk)} K (ΔG° = ${fmt(dG)} kJ/mol)`,
  };
}

export function hessLaw(terms, target = null) {
  if (typeof terms === 'object' && !Array.isArray(terms) && terms !== null) {
    target = terms.target ?? target;
    terms = terms.terms;
  }
  if (!Array.isArray(terms) || !terms.length) throw new ThermoError('Provide at least one thermochemical equation.');
  const net = new Map();
  let totalDH = 0;
  const termSteps = [];
  terms.forEach((term, idx) => {
    if (typeof term === 'string') throw new ThermoError("Each Hess's law term must include an equation and dH_kJ.");
    const eq = term.equation || term.reaction || term.input;
    if (!eq) throw new ThermoError(`Term ${idx + 1} has no equation.`);
    let dH = term.dH_kJ ?? term.dH ?? term.deltaH_kJ;
    if (dH === undefined || dH === null) throw new ThermoError(`Term ${idx + 1} has no dH_kJ value.`);
    dH = Number(dH);
    let factor = Number(term.factor ?? 1);
    if (term.reverse) factor = -factor;
    const parsed = parseReaction(eq);
    const coefs = parsed.coefficients.map(Number);
    const nR = parsed.n_reactants;
    parsed.terms.forEach((t, j) => {
      const sign = j < nR ? -1 : 1;
      const p = t.parsed;
      const key = p.signature;
      if (!net.has(key)) net.set(key, { display: p.display, formula: p.formula, net: 0 });
      net.get(key).net += factor * sign * coefs[j];
    });
    const contrib = factor * dH;
    totalDH += contrib;
    termSteps.push({ rule: `Term ${idx + 1}`, detail: `${fmt(factor)} × [${parsed.equation}], ΔH = ${fmt(factor)} × (${fmt(dH)}) = ${fmt(contrib)} kJ` });
  });
  const products = []; const reactants = [];
  const eps = 1e-9;
  for (const entry of net.values()) {
    if (entry.net > eps) products.push([entry, entry.net]);
    else if (entry.net < -eps) reactants.push([entry, -entry.net]);
    else entry.net = 0;
  }
  if (!products.length || !reactants.length) throw new ThermoError('The combined equations do not form a reaction (species cancel completely or only one side remains).');
  const allVals = reactants.map(([, v]) => v).concat(products.map(([, v]) => v));
  const fracs = allVals.map(v => Frac.from(v));
  let L = 1n;
  for (const f of fracs) L = bigLcm(L, f.d);
  let ints = fracs.map(f => (f.n * L) / f.d);
  let g = 0n;
  for (const v of ints) g = bigGcd(g, v);
  if (g > 1n) ints = ints.map(v => v / g);
  const scale = fracs[0].n !== 0n ? new Frac(ints[0], 1n).div(fracs[0]) : new Frac(1n);
  const dHResult = totalDH / scale.toNumber();
  const coefsAll = ints.map(v => new Frac(v, 1n));
  const fmtTerms = (items, cs) => items.map(([item], i) => {
    const c = cs[i];
    let prefix;
    if (c.n === 1n && c.d === 1n) prefix = '';
    else if (c.d === 1n) prefix = c.n.toString();
    else prefix = formatCoef(c) + ' ';
    return prefix + item.display;
  }).join(' + ');
  const resultEq = fmtTerms(reactants, coefsAll.slice(0, reactants.length)) + ' -> ' + fmtTerms(products, coefsAll.slice(reactants.length));
  const steps = termSteps.concat([
    { rule: 'Add the equations', detail: 'Species appearing on both sides are cancelled.' },
    { rule: 'Sum the enthalpies', detail: `ΔH = ${fmt(totalDH)} kJ for the unscaled sum; scaled by ${fmt(scale.toNumber())} → ΔH = ${fmt(dHResult)} kJ` },
    { rule: 'Resulting equation', detail: resultEq },
  ]);
  const out = { ok: true, tool: 'hess_law', equation: resultEq, dH_kJ: roundSig(dHResult, 6), terms: termSteps, steps };
  if (target) {
    const tgt = parseReaction(target);
    const tgtCoefs = tgt.coefficients.map(Number);
    const tgtNet = new Map();
    tgt.terms.forEach((t, j) => {
      const sign = j < tgt.n_reactants ? -1 : 1;
      const k = t.parsed.signature;
      tgtNet.set(k, (tgtNet.get(k) || 0) + sign * tgtCoefs[j]);
    });
    const keys = new Set([...tgtNet.keys(), ...Array.from(net.entries()).filter(([, v]) => Math.abs(v.net) > eps).map(([k]) => k)]);
    const ratios = [];
    for (const k of keys) {
      const a = net.has(k) ? net.get(k).net : 0;
      const b = tgtNet.has(k) ? tgtNet.get(k) : 0;
      if (Math.abs(b) < eps && Math.abs(a) < eps) continue;
      if (Math.abs(b) < eps || Math.abs(a) < eps) throw new ThermoError('The summed equations do not match the target reaction (species mismatch).');
      ratios.push(b / a);
    }
    if (!ratios.length || Math.max(...ratios) - Math.min(...ratios) > 1e-6 * Math.max(1, ...ratios.map(Math.abs))) {
      throw new ThermoError('The summed equations are not proportional to the target reaction.');
    }
    const kScale = ratios.reduce((a, b) => a + b, 0) / ratios.length;
    const dHTarget = roundSig(dHResult * kScale, 6);
    steps.push({ rule: 'Scale to target', detail: `Target is ${fmt(kScale)} × the summed equation → ΔH° = ${fmt(dHTarget)} kJ` });
    out.target_equation = tgt.equation;
    out.target_scale = kScale;
    out.dH_target_kJ = dHTarget;
    out.matches_target = true;
    out.summary = `ΔH° = ${fmt(dHTarget)} kJ/mol for ${tgt.equation}`;
  } else {
    out.summary = `ΔH° = ${fmt(out.dH_kJ)} kJ/mol for ${resultEq}`;
  }
  return out;
}

export function calorimetry(data = {}) {
  const d = { ...data };
  let mass = d.mass_g ?? d.mass;
  let cp = d.cp_J_per_g_K ?? d.cp;
  let dT = d.delta_T_K ?? d.deltaT_K ?? d.deltaT ?? d.delta_T;
  let q = d.q_J ?? d.q;
  let C = d.heat_capacity_J_per_K ?? d.heat_capacity;
  mass = mass !== undefined && mass !== null ? Number(mass) : null;
  cp = cp !== undefined && cp !== null ? Number(cp) : null;
  dT = dT !== undefined && dT !== null ? Number(dT) : null;
  q = q !== undefined && q !== null ? Number(q) : null;
  C = C !== undefined && C !== null ? Number(C) : null;
  let solvedFor = null;
  if (C !== null && mass === null && cp === null) {
    if (q === null && dT !== null) { q = C * dT; solvedFor = 'q_J'; }
    else if (dT === null && q !== null) {
      if (C === 0) throw new ThermoError('Heat capacity cannot be zero.');
      dT = q / C; solvedFor = 'delta_T_K';
    } else if (q !== null && dT !== null) {
      if (Math.abs(C * dT - q) > 1e-6 * Math.max(Math.abs(q), Math.abs(C * dT), 1e-12)) {
        throw new ThermoError('Inconsistent calorimetry inputs: q does not equal C × ΔT.');
      }
    } else throw new ThermoError('calorimetry needs two of q_J, delta_T_K and heat_capacity_J_per_K.');
  } else if (q === null) {
    if (mass === null || cp === null || dT === null) throw new ThermoError('calorimetry needs q_J or all of mass_g, cp_J_per_g_K and delta_T_K.');
    q = mass * cp * dT; solvedFor = 'q_J';
  } else if (mass === null) {
    if (cp === null || dT === null || dT === 0) throw new ThermoError('Cannot solve for mass_g without cp_J_per_g_K and a non-zero delta_T_K.');
    mass = q / (cp * dT); solvedFor = 'mass_g';
  } else if (cp === null) {
    if (mass === 0 || dT === null || dT === 0) throw new ThermoError('Cannot solve for cp_J_per_g_K without mass_g and a non-zero delta_T_K.');
    cp = q / (mass * dT); solvedFor = 'cp_J_per_g_K';
  } else if (dT === null) {
    if (mass === 0 || cp === 0) throw new ThermoError('Cannot solve for delta_T_K without non-zero mass_g and cp_J_per_g_K.');
    dT = q / (mass * cp); solvedFor = 'delta_T_K';
  } else if (Math.abs(mass * cp * dT - q) > 1e-6 * Math.max(Math.abs(q), Math.abs(mass * cp * dT), 1e-12)) {
    throw new ThermoError('Inconsistent calorimetry inputs: q does not equal m × c × ΔT.');
  }
  const qkJ = q / 1000.0;
  const steps = [{ rule: 'Heat equation', detail: 'q = m c ΔT' }];
  if (solvedFor === 'q_J') {
    if (mass !== null && cp !== null) steps.push({ rule: 'Substitute', detail: `q = (${fmt(mass)} g)(${fmt(cp)} J/(g·K))(${fmt(dT)} K) = ${fmt(q)} J = ${fmt(qkJ)} kJ` });
    else steps.push({ rule: 'Substitute', detail: `q = CΔT = (${fmt(C)} J/K)(${fmt(dT)} K) = ${fmt(q)} J = ${fmt(qkJ)} kJ` });
  }
  else if (solvedFor === 'mass_g') steps.push({ rule: 'Rearrange', detail: `m = q/(cΔT) = ${fmt(q)}/((${fmt(cp)})(${fmt(dT)})) = ${fmt(mass)} g` });
  else if (solvedFor === 'cp_J_per_g_K') steps.push({ rule: 'Rearrange', detail: `c = q/(mΔT) = ${fmt(q)}/((${fmt(mass)})(${fmt(dT)})) = ${fmt(cp)} J/(g·K)` });
  else if (solvedFor === 'delta_T_K') {
    if (mass !== null && cp !== null) steps.push({ rule: 'Rearrange', detail: `ΔT = q/(mc) = ${fmt(q)}/((${fmt(mass)})(${fmt(cp)})) = ${fmt(dT)} K` });
    else steps.push({ rule: 'Rearrange', detail: `ΔT = q/C = ${fmt(q)}/${fmt(C)} = ${fmt(dT)} K` });
  } else if (solvedFor === 'heat_capacity_J_per_K') steps.push({ rule: 'Rearrange', detail: `C = q/ΔT = ${fmt(q)}/${fmt(dT)} = ${fmt(C)} J/K` });
  else steps.push({ rule: 'Result', detail: `q = ${fmt(q)} J = ${fmt(qkJ)} kJ` });
  return {
    ok: true, tool: 'calorimetry', q_J: q, q_kJ: qkJ, mass_g: mass, cp_J_per_g_K: cp, delta_T_K: dT,
    heat_capacity_J_per_K: C, solved_for: solvedFor, steps,
    summary: `q = ${fmt(qkJ)} kJ` + (solvedFor ? ` (${solvedFor} solved)` : ''),
  };
}

export function reactionCalorimetry(data = {}) {
  const mass = data.mass_g ?? data.mass;
  const cp = data.cp_J_per_g_K ?? data.cp ?? 4.184;
  const dT = data.delta_T_K ?? data.deltaT_K ?? data.deltaT;
  const moles = data.moles;
  if (mass === undefined || mass === null || dT === undefined || dT === null || moles === undefined || moles === null) {
    throw new ThermoError('reaction_calorimetry needs mass_g, delta_T_K and moles of the limiting reactant.');
  }
  const m = Number(mass); const c = Number(cp); const dt = Number(dT); const n = Number(moles);
  if (!(n > 0)) throw new ThermoError('moles must be positive.');
  const qSurr = m * c * dt;
  const qRxn = -qSurr;
  const dH = qRxn / n / 1000.0;
  const dHr = roundSig(dH, 6);
  const steps = [
    { rule: 'Heat absorbed by the solution', detail: `q_solution = m c ΔT = (${fmt(m)})(${fmt(c)})(${fmt(dt)}) = ${fmt(qSurr)} J` },
    { rule: 'Heat released by the reaction', detail: `q_reaction = −q_solution = ${fmt(qRxn)} J = ${fmt(qRxn / 1000.0)} kJ` },
    { rule: 'Enthalpy per mole', detail: `ΔH = q_reaction / n = ${fmt(qRxn)} J / ${fmt(n)} mol = ${fmt(dHr)} kJ/mol` },
  ];
  return {
    ok: true, tool: 'reaction_calorimetry', mass_g: m, cp_J_per_g_K: c, delta_T_K: dt, moles: n,
    q_surroundings_J: qSurr, q_reaction_J: qRxn, q_reaction_kJ: qRxn / 1000.0, dH_kJ_per_mol: dHr, steps,
    summary: `ΔH = ${fmt(dHr)} kJ/mol`,
  };
}

// ---------------------------------------------------------------------------
// Equilibrium
// ---------------------------------------------------------------------------
function isOmitted(state) { return state === 's' || state === 'l' || state === 'cr'; }
function activitySymbol(parsed, kind) { return kind === 'Kp' ? `P(${parsed.formula})` : `[${parsed.formula}]`; }
function expressionText(terms, kind) {
  if (!terms.length) return '1';
  const parts = terms.map(([parsed, coef]) => {
    const sym = activitySymbol(parsed, kind);
    const c = Math.round(coef);
    return c === 1 ? sym : `${sym}^${c}`;
  });
  return parts.length === 1 ? parts[0] : parts.join('');
}

export function equilibriumExpression(equation) {
  const parsed = parseReaction(equation);
  const coefs = parsed.integer_coefficients;
  const nR = parsed.n_reactants;
  const terms = parsed.terms;
  const anyAq = terms.some(t => t.parsed.state === 'aq');
  const productsActive = []; const reactantsActive = [];
  const included = []; const omitted = [];
  let deltaNGas = 0;
  terms.forEach((term, idx) => {
    const p = term.parsed;
    const state = p.state;
    const c = coefs[idx];
    const isProduct = idx >= nR;
    if (isOmitted(state)) {
      omitted.push({ species: p.display, reason: 'pure solid or liquid (unit activity)' });
      return;
    }
    const isGas = state === 'g' || (state === null && !anyAq);
    if (isGas) deltaNGas += isProduct ? c : -c;
    included.push({ species: p.display, side: isProduct ? 'product' : 'reactant', coefficient: c, phase: state || (isGas ? 'g' : 'aq') });
    if (isProduct) productsActive.push([p, c]); else reactantsActive.push([p, c]);
  });
  const build = kind => {
    const num = expressionText(productsActive, kind);
    let den = expressionText(reactantsActive, kind);
    if (!reactantsActive.length) return num;
    if (!productsActive.length) return `1 / ${den}`;
    if (reactantsActive.length > 1 || (reactantsActive.length === 1 && reactantsActive[0][1] !== 1)) den = `(${den})`;
    return `${num} / ${den}`;
  };
  const termLatex = (sp, coef, kind) => {
    const base = kind === 'Kc' ? `[\\ce{${sp.formula}}]` : `P_{\\ce{${sp.formula}}}`;
    return coef === 1 ? base : `${base}^{${coef}}`;
  };
  const fracLatex = (numTerms, denTerms, kind) => {
    const num = numTerms.map(([p, c]) => termLatex(p, c, kind)).join('') || '1';
    const den = denTerms.map(([p, c]) => termLatex(p, c, kind)).join('') || '1';
    if (!denTerms.length) return num;
    if (!numTerms.length) return `\\frac{1}{${den}}`;
    return `\\frac{${num}}{${den}}`;
  };
  const kc = build('Kc'); const kp = build('Kp');
  const steps = [
    { rule: 'Balanced equation', detail: parsed.balanced_equation },
    { rule: 'Products over reactants', detail: 'Raise each activity to its stoichiometric coefficient; omit pure solids and liquids.' },
  ];
  if (omitted.length) steps.push({ rule: 'Omitted species', detail: omitted.map(o => o.species).join(', ') });
  steps.push({ rule: 'Kc expression', detail: `Kc = ${kc}` });
  steps.push({ rule: 'Kp expression', detail: `Kp = ${kp}` });
  if (deltaNGas !== 0) steps.push({ rule: 'Change in gas moles', detail: `Δn_gas = ${deltaNGas >= 0 ? '+' : ''}${deltaNGas}; Kp = Kc(RT)^${deltaNGas}` });
  return {
    ok: true, tool: 'equilibrium_expression', equation: parsed.balanced_equation,
    kc_expression: kc, kp_expression: kp,
    kc_latex: 'K_c = ' + fracLatex(productsActive, reactantsActive, 'Kc'),
    kp_latex: 'K_p = ' + fracLatex(productsActive, reactantsActive, 'Kp'),
    Kc: kc, Kp: kp, delta_n_gas: deltaNGas, included, omitted, latex: parsed.latex, steps,
    summary: `Kc = ${kc}` + (kp !== kc ? `; Kp = ${kp}` : ''),
  };
}

export function kpFromKc(Kc, deltaN, T = T_STD, pressureUnit = 'atm') {
  if (typeof Kc === 'object' && Kc !== null) {
    const o = Kc; Kc = o.Kc; deltaN = o.delta_n ?? o.deltaN; T = o.T ?? o.T_K ?? T; pressureUnit = o.pressure_unit ?? pressureUnit;
  }
  const kc = Number(Kc); const dn = Number(deltaN); const Tk = Number(T);
  if (!(Tk > 0)) throw new ThermoError('Temperature must be positive (in kelvin).');
  if (kc < 0) throw new ThermoError('Kc must be non-negative.');
  const unit = String(pressureUnit || 'atm').toLowerCase();
  let R;
  if (unit.startsWith('bar')) R = R_BAR;
  else if (unit.startsWith('atm')) R = R_ATM;
  else throw new ThermoError("pressure_unit must be 'atm' or 'bar'.");
  const RT = R * Tk;
  const Kp = kc * Math.pow(RT, dn);
  const steps = [
    { rule: 'Relation', detail: 'Kp = Kc (RT)^Δn' },
    { rule: 'Substitute', detail: `RT = (${fmt(R)} L·${unit}/(mol·K))(${fmt(Tk)} K) = ${fmt(RT)} L·${unit}/mol` },
    { rule: 'Result', detail: `Kp = (${fmt(kc)})(${fmt(RT)})^${fmt(dn)} = ${fmt(Kp)}` },
  ];
  return { ok: true, tool: 'kp_from_kc', Kc: kc, Kp, delta_n: dn, T_K: Tk, RT, pressure_unit: unit, steps, summary: `Kp = ${fmt(Kp)} from Kc = ${fmt(kc)}, Δn = ${fmt(dn)} at ${fmt(Tk)} K` };
}

export function kcFromKp(Kp, deltaN, T = T_STD, pressureUnit = 'atm') {
  if (typeof Kp === 'object' && Kp !== null) {
    const o = Kp; Kp = o.Kp; deltaN = o.delta_n ?? o.deltaN; T = o.T ?? o.T_K ?? T; pressureUnit = o.pressure_unit ?? pressureUnit;
  }
  const kp = Number(Kp); const dn = Number(deltaN); const Tk = Number(T);
  if (!(Tk > 0)) throw new ThermoError('Temperature must be positive (in kelvin).');
  const unit = String(pressureUnit || 'atm').toLowerCase();
  const R = unit.startsWith('bar') ? R_BAR : R_ATM;
  const RT = R * Tk;
  const Kc = kp / Math.pow(RT, dn);
  const steps = [
    { rule: 'Relation', detail: 'Kc = Kp / (RT)^Δn' },
    { rule: 'Substitute', detail: `RT = ${fmt(RT)} L·${unit}/mol; Δn = ${fmt(dn)}` },
    { rule: 'Result', detail: `Kc = ${fmt(Kc)}` },
  ];
  return { ok: true, tool: 'kc_from_kp', Kc, Kp: kp, delta_n: dn, T_K: Tk, RT, pressure_unit: unit, steps, summary: `Kc = ${fmt(Kc)} from Kp = ${fmt(kp)}, Δn = ${fmt(dn)} at ${fmt(Tk)} K` };
}

function matchConcentrationKeys(parsedEq, values) {
  if (!values || typeof values !== 'object') throw new ThermoError('Concentrations must be provided as an object mapping species to numbers.');
  const parsedInputs = [];
  for (const [k, v] of Object.entries(values)) {
    let p;
    try { p = parseFormula(k); } catch (e) { continue; }
    parsedInputs.push({ key: k, sig: p.signature, state: p.state, value: Number(v) });
  }
  const out = {};
  const unmatched = [];
  parsedEq.terms.forEach((term, idx) => {
    const p = term.parsed;
    if (isOmitted(p.state)) return;
    let found;
    for (const pi of parsedInputs) {
      if (pi.sig === p.signature && (p.state === null || pi.state === p.state)) { found = pi.value; break; }
    }
    if (found === undefined) {
      for (const pi of parsedInputs) {
        if (pi.sig === p.signature) { found = pi.value; break; }
      }
    }
    if (found === undefined) unmatched.push(p.display); else out[idx] = found;
  });
  if (unmatched.length) throw new ThermoError('Missing concentration values for: ' + unmatched.join(', '));
  return out;
}

export function reactionQuotient(equation, concentrations, kind = 'Kc') {
  const parsed = parseReaction(equation);
  const coefs = parsed.integer_coefficients;
  const nR = parsed.n_reactants;
  const values = matchConcentrationKeys(parsed, concentrations);
  let num = 1; let den = 1;
  const termsOut = [];
  let zeroReactant = false;
  parsed.terms.forEach((term, idx) => {
    const p = term.parsed;
    if (isOmitted(p.state)) return;
    const val = values[idx] ?? 1;
    const isProduct = idx >= nR;
    const c = coefs[idx];
    termsOut.push({ species: p.display, value: val, coefficient: c, side: isProduct ? 'product' : 'reactant' });
    if (isProduct) num *= Math.pow(val, c);
    else { if (val === 0) zeroReactant = true; den *= Math.pow(val, c); }
  });
  let Q = null; let infinite = false;
  if (zeroReactant || den === 0) infinite = true;
  else Q = num / den;
  const steps = [
    { rule: 'Balanced equation', detail: parsed.balanced_equation },
    { rule: 'Reaction quotient', detail: 'Q = (products)^coeff / (reactants)^coeff' },
    { rule: 'Substitute', detail: termsOut.map(t => `${t.species} = ${fmt(t.value)}`).join('; ') },
  ];
  let summary;
  if (infinite) {
    steps.push({ rule: 'Result', detail: 'Q is unbounded (a reactant is zero) → reaction proceeds forward' });
    summary = 'Q → ∞ (reactant concentration is zero); reaction proceeds forward';
  } else {
    steps.push({ rule: 'Result', detail: `Q = ${fmt(Q)}` });
    summary = `Q = ${fmt(Q)}`;
  }
  return {
    ok: true, tool: 'reaction_quotient', equation: parsed.balanced_equation,
    Q: infinite ? null : Q, infinite, kind, values: termsOut, steps, summary,
  };
}

export function equilibriumDirection(Q, K, rtol = 1e-6) {
  if (typeof Q === 'object' && Q !== null && K === undefined) {
    const o = Q; Q = o.Q; K = o.K; rtol = o.rtol ?? rtol;
  }
  K = Number(K);
  if (!(K > 0)) throw new ThermoError('Equilibrium constant K must be positive.');
  if (Q === null || Q === undefined || (typeof Q === 'number' && !Number.isFinite(Q))) {
    return {
      ok: true, tool: 'equilibrium_direction', Q: null, K, direction: 'forward', ratio: null, comparison: 'Q > K',
      explanation: 'A reactant is exhausted, so Q is unbounded and the reaction shifts toward products.',
      steps: [{ rule: 'Compare Q and K', detail: 'Q → ∞ > K → net reaction proceeds forward (toward products)' }],
      summary: 'Reaction proceeds forward (Q → ∞ > K)',
    };
  }
  Q = Number(Q);
  let direction; let comparison; let explanation;
  if (Math.abs(Q - K) <= rtol * Math.max(Math.abs(K), 1e-300)) {
    direction = 'equilibrium'; comparison = 'Q = K'; explanation = 'Q equals K within tolerance; the system is at equilibrium.';
  } else if (Q < K) {
    direction = 'forward'; comparison = 'Q < K'; explanation = 'Q < K, so the forward reaction is favoured until Q reaches K.';
  } else {
    direction = 'reverse'; comparison = 'Q > K'; explanation = 'Q > K, so the reverse reaction is favoured until Q reaches K.';
  }
  const ratio = K !== 0 ? Q / K : Infinity;
  const steps = [
    { rule: 'Compare Q and K', detail: `Q = ${fmt(Q)}, K = ${fmt(K)}, Q/K = ${fmt(ratio)}` },
    { rule: 'Direction', detail: `${comparison}: ${explanation}` },
  ];
  return { ok: true, tool: 'equilibrium_direction', Q, K, ratio, direction, comparison, explanation, steps, summary: `Net reaction proceeds ${direction} (${comparison})` };
}

function polyMul(a, b) {
  const out = new Array(a.length + b.length - 1).fill(0);
  for (let i = 0; i < a.length; i++) for (let j = 0; j < b.length; j++) out[i + j] += a[i] * b[j];
  return out;
}
function polyPowLinear(c0, slope, exponent) {
  let poly = [1];
  for (let i = 0; i < exponent; i++) poly = polyMul(poly, [c0, slope]);
  return poly;
}
function polyTrim(coeffs) {
  const out = coeffs.slice();
  const scale = out.reduce((m, c) => Math.max(m, Math.abs(c)), 0);
  const tol = 1e-14 * Math.max(1, scale);
  while (out.length > 1 && Math.abs(out[out.length - 1]) <= tol) out.pop();
  return out;
}
function solveQuadratic(a, b, c) {
  if (Math.abs(a) < 1e-300) {
    if (Math.abs(b) < 1e-300) return [[], 'none'];
    return [[-c / b], 'linear'];
  }
  let disc = b * b - 4 * a * c;
  if (disc < 0) {
    if (disc > -1e-12 * Math.max(1, b * b, Math.abs(4 * a * c))) disc = 0;
    else return [[], 'complex'];
  }
  const sq = Math.sqrt(disc);
  if (sq === 0) return [[-b / (2 * a)], 'double'];
  const q = -0.5 * (b + Math.sign(b || 1) * sq);
  const roots = [];
  if (q !== 0) { roots.push(q / a); roots.push(c / q); }
  else { roots.push((-b + sq) / (2 * a)); roots.push((-b - sq) / (2 * a)); }
  roots.sort((x, y) => x - y);
  return [roots, 'two'];
}

export function solveICE(equation, K, initial = null, rtol = 1e-12) {
  if (typeof equation === 'object' && equation !== null) {
    const o = equation; equation = o.equation; K = o.K; initial = o.initial ?? null; rtol = o.rtol ?? rtol;
  }
  const Kf = Number(K);
  if (!(Kf > 0)) throw new ThermoError('Equilibrium constant K must be positive.');
  const parsed = parseReaction(equation);
  const coefs = parsed.integer_coefficients;
  const nR = parsed.n_reactants;
  const active = [];
  const allSigs = new Set();
  parsed.terms.forEach((term, idx) => {
    const p = term.parsed;
    allSigs.add(p.signature);
    if (isOmitted(p.state)) return;
    const c = coefs[idx];
    active.push({
      idx, parsed: p, display: p.display,
      nu: idx >= nR ? Number(c) : -Number(c),
      isProduct: idx >= nR, coefficient: c,
    });
  });
  if (!active.length) throw new ThermoError('No dissolved or gaseous species participate in this equilibrium.');
  const products = active.filter(a => a.isProduct);
  const reactants = active.filter(a => !a.isProduct);
  const initValues = {};
  for (const a of active) initValues[a.idx] = 0;
  if (initial) {
    if (typeof initial !== 'object') throw new ThermoError('initial must be an object mapping species to concentrations.');
    const parsedInputs = [];
    for (const [k, v] of Object.entries(initial)) {
      let p;
      try { p = parseFormula(k); } catch (e) { throw new ThermoError(`Could not parse species '${k}' in initial concentrations.`); }
      if (!allSigs.has(p.signature)) throw new ThermoError(`Species '${k}' in initial concentrations is not part of the equilibrium.`);
      parsedInputs.push({ sig: p.signature, state: p.state, value: Number(v) });
    }
    for (const a of active) {
      let val = null;
      for (const pi of parsedInputs) {
        if (pi.sig === a.parsed.signature && (a.parsed.state === null || pi.state === a.parsed.state)) { val = pi.value; break; }
      }
      if (val === null) {
        for (const pi of parsedInputs) { if (pi.sig === a.parsed.signature) { val = pi.value; break; } }
      }
      if (val !== null) initValues[a.idx] = Number(val);
    }
  }
  for (const a of active) {
    a.c0 = initValues[a.idx];
    if (a.c0 < 0) throw new ThermoError(`Initial concentration for ${a.display} cannot be negative.`);
  }
  let xLo = -Infinity; let xHi = Infinity;
  for (const a of active) {
    if (a.nu > 0) { const bound = -a.c0 / a.nu; if (bound > xLo) xLo = bound; }
    else { const bound = a.c0 / (-a.nu); if (bound < xHi) xHi = bound; }
  }
  const hasLo = xLo !== -Infinity;
  const hasHi = xHi !== Infinity;
  const eps = 1e-12;

  const Qof = x => {
    let num = 1; let den = 1;
    for (const a of active) {
      let c = a.c0 + a.nu * x;
      if (c < 0 && c > -1e-12) c = 0;
      if (a.isProduct) num *= Math.pow(c, a.coefficient); else den *= Math.pow(c, a.coefficient);
    }
    if (den === 0) return Infinity;
    return num / den;
  };
  const fOf = x => {
    let total = 0;
    for (const a of active) {
      let c = a.c0 + a.nu * x;
      if (c <= 0) c = 1e-300;
      total += a.nu * Math.log(c);
    }
    return total - Math.log(Kf);
  };
  const Q0 = Qof(0);
  let direction;
  if (!Number.isFinite(Q0)) direction = 'reverse';
  else if (Q0 === 0) direction = 'forward';
  else if (Math.abs(Q0 - Kf) <= rtol * Math.max(Kf, 1e-300)) direction = 'equilibrium';
  else if (Q0 < Kf) direction = 'forward';
  else direction = 'reverse';
  let x = direction === 'equilibrium' ? 0 : null;

  let NP = [1];
  for (const a of products) NP = polyMul(NP, polyPowLinear(a.c0, a.nu, a.coefficient));
  let DP = [1];
  for (const a of reactants) DP = polyMul(DP, polyPowLinear(a.c0, -Math.abs(a.nu), a.coefficient));
  const deg = Math.max(NP.length, DP.length) - 1;
  const PP = new Array(deg + 1).fill(0);
  NP.forEach((c, i) => { PP[i] += c; });
  DP.forEach((c, i) => { PP[i] -= Kf * c; });
  const Ppoly = polyTrim(PP);
  const degree = Ppoly.length - 1;
  let method = 'bisection';
  let polyInfo = null;
  if (x === null) {
    if (direction === 'forward' && hasHi && xHi <= eps) throw new ThermoError('A reactant is initially zero, so the reaction cannot proceed forward.');
    if (direction === 'reverse' && hasLo && xLo >= -eps) throw new ThermoError('No products are present initially, so the reverse reaction cannot proceed.');
    let roots = [];
    if (degree === 1) {
      const a1 = Ppoly[1]; const a0 = Ppoly[0];
      if (Math.abs(a1) > 0) roots = [-a0 / a1];
      method = 'linear';
    } else if (degree === 2) {
      const a2 = Ppoly[2]; const a1 = Ppoly[1]; const a0 = Ppoly[0];
      [roots] = solveQuadratic(a2, a1, a0);
      method = 'quadratic';
      polyInfo = { a: a2, b: a1, c: a0 };
    }
    if (degree === 1 || degree === 2) {
      const valid = [];
      for (let r of roots) {
        if (hasLo && r < xLo - 1e-9) continue;
        if (hasHi && r > xHi + 1e-9) continue;
        let ok = true;
        for (const a of active) if (a.c0 + a.nu * r < -1e-9) { ok = false; break; }
        if (ok) {
          if (hasLo) r = Math.max(r, xLo);
          if (hasHi) r = Math.min(r, xHi);
          valid.push(r);
        }
      }
      if (valid.length) {
        valid.sort((p, q) => Math.abs(fOf(p)) - Math.abs(fOf(q)));
        x = valid[0];
      } else {
        method = 'bisection';
      }
    }
    if (x === null) {
      let a;
      let b;
      if (direction === 'forward') {
        a = 0;
        b = hasHi ? xHi : 1.0;
        if (!hasHi) {
          let guard = 0;
          while (fOf(b) < 0) { b *= 2; guard++; if (guard > 200) throw new ThermoError('Could not bracket the equilibrium root; check K and initial concentrations.'); }
        }
      } else {
        a = hasLo ? xLo : -1.0;
        b = 0;
        if (!hasLo) {
          let guard = 0;
          while (fOf(a) > 0) { a *= 2; guard++; if (guard > 200) throw new ThermoError('Could not bracket the equilibrium root; check K and initial concentrations.'); }
        }
      }
      let fa = fOf(a);
      for (let it = 0; it < 250; it++) {
        const mid = 0.5 * (a + b);
        const fm = fOf(mid);
        if (fm === 0 || Math.abs(b - a) <= 1e-14 * Math.max(1, Math.abs(mid))) { a = mid; b = mid; break; }
        if ((fa < 0 && fm < 0) || (fa > 0 && fm > 0)) { a = mid; fa = fm; } else { b = mid; }
      }
      x = 0.5 * (a + b);
      method = 'bisection';
    }
  }
  if (Math.abs(x) < 1e-15) x = 0;
  const equilibrium = {};
  const iceRows = [];
  for (const a of active) {
    let cEq = a.c0 + a.nu * x;
    if (cEq < 0 && cEq > -1e-9) cEq = 0;
    equilibrium[a.display] = cEq;
    const nu = a.nu;
    const change = (nu > 0 ? '+' : '−') + (Math.abs(nu) === 1 ? 'x' : `${Math.abs(nu)}x`);
    iceRows.push({ species: a.display, initial: a.c0, change_coefficient: nu, change, equilibrium: cEq });
  }
  const Qeq = Qof(x);
  const residual = Kf ? Math.abs(Qeq - Kf) / Kf : 0;
  let polyText = null;
  if (degree >= 1) {
    const termsPoly = [];
    for (let power = degree; power >= 0; power--) {
      const c = Ppoly[power];
      if (Math.abs(c) < 1e-300) continue;
      const label = power > 1 ? `x^${power}` : (power === 1 ? 'x' : '');
      termsPoly.push(`${c >= 0 ? '+' : ''}${Number(c.toPrecision(6))}${label}`);
    }
    polyText = termsPoly.length ? termsPoly.join(' ') + ' = 0' : '0 = 0';
  }
  const steps = [
    { rule: 'Balanced equation', detail: parsed.balanced_equation },
    { rule: 'Equilibrium expression', detail: `K = ${equilibriumExpression(equation).kc_expression}` },
    { rule: 'ICE table', detail: iceRows.map(r => `${r.species}: initial ${fmt(r.initial)}, change ${r.change}, equilibrium ${fmt(r.equilibrium)}`).join('; ') },
  ];
  if (polyText) steps.push({ rule: 'Substitute into K', detail: `${polyText} (degree ${degree} in x)` });
  steps.push({ rule: 'Solve for x', detail: `x = ${fmt(x)} mol/L (${method}); Q(0) = ${Number.isFinite(Q0) ? fmt(Q0) : '∞'}, K = ${fmt(Kf)} → ${direction}` });
  steps.push({ rule: 'Equilibrium concentrations', detail: Object.entries(equilibrium).map(([k, v]) => `${k} = ${fmt(v)} M`).join(', ') });
  steps.push({ rule: 'Check', detail: `Q at equilibrium = ${fmt(Qeq)} (residual ${residual.toExponential(2)})` });
  return {
    ok: true, tool: 'solve_ice', equation: parsed.balanced_equation, K: Kf, x, direction, method,
    polynomial_degree: degree, polynomial: polyText, quadratic: polyInfo,
    initial: Object.fromEntries(active.map(a => [a.display, a.c0])),
    change: Object.fromEntries(active.map(a => [a.display, a.nu])),
    equilibrium, Q0: Number.isFinite(Q0) ? Q0 : null, Q0_infinite: !Number.isFinite(Q0),
    Q_equilibrium: Qeq, residual, ice: iceRows, steps,
    summary: `x = ${fmt(x)} mol/L; ` + Object.entries(equilibrium).map(([k, v]) => `[${k}] = ${fmt(v)} M`).join(', '),
  };
}

function solveLinearSystem(matrix, rhs) {
  const n = rhs.length;
  if (n === 0) return [];
  const aug = matrix.map((row, i) => [...row.map(Number), Number(rhs[i])]);
  for (let col = 0; col < n; col++) {
    let pivot = col;
    let best = Math.abs(aug[col][col]);
    for (let r = col + 1; r < n; r++) {
      const value = Math.abs(aug[r][col]);
      if (value > best) { best = value; pivot = r; }
    }
    if (best < 1e-300) throw new ThermoError('Singular linear system while solving coupled equilibria.');
    if (pivot !== col) { const tmp = aug[col]; aug[col] = aug[pivot]; aug[pivot] = tmp; }
    const pv = aug[col][col];
    for (let j = col; j <= n; j++) aug[col][j] /= pv;
    for (let r = 0; r < n; r++) {
      if (r !== col && aug[r][col] !== 0) {
        const factor = aug[r][col];
        for (let j = col; j <= n; j++) aug[r][j] -= factor * aug[col][j];
      }
    }
  }
  return aug.map(row => row[n]);
}

function conservationBasis(nu) {
  const ns = nu.length;
  const m = ns ? nu[0].length : 0;
  const rows = [];
  for (let j = 0; j < m; j++) {
    const row = [];
    for (let i = 0; i < ns; i++) row.push(Number(nu[i][j]));
    rows.push(row);
  }
  const pivots = [];
  let row = 0;
  for (let col = 0; col < ns && row < m; col++) {
    let pivot = -1;
    let best = 1e-12;
    for (let r = row; r < m; r++) {
      const value = Math.abs(rows[r][col]);
      if (value > best) { best = value; pivot = r; }
    }
    if (pivot < 0) continue;
    if (pivot !== row) { const tmp = rows[row]; rows[row] = rows[pivot]; rows[pivot] = tmp; }
    const pv = rows[row][col];
    for (let j = 0; j < ns; j++) rows[row][j] /= pv;
    for (let r = 0; r < m; r++) {
      if (r !== row && rows[r][col] !== 0) {
        const factor = rows[r][col];
        for (let j = 0; j < ns; j++) rows[r][j] -= factor * rows[row][j];
      }
    }
    pivots.push(col);
    row++;
  }
  const rank = row;
  const pivotSet = new Set(pivots);
  const basis = [];
  for (let free = 0; free < ns; free++) {
    if (pivotSet.has(free)) continue;
    const a = new Array(ns).fill(0);
    a[free] = 1;
    for (let r = 0; r < pivots.length; r++) a[pivots[r]] = -rows[r][free];
    basis.push(a);
  }
  return { basis, rank };
}

function normalizeCoupledEquilibria(equilibria) {
  const items = [];
  if (Array.isArray(equilibria)) {
    equilibria.forEach((entry, idx) => {
      const defaultLabel = `R${idx + 1}`;
      if (entry && typeof entry === 'object' && !Array.isArray(entry)) {
        const eq = entry.equation !== undefined ? entry.equation : entry.reaction;
        const kval = entry.K !== undefined ? entry.K : entry.Kc;
        const label = String(entry.label || entry.name || defaultLabel);
        items.push([label, eq, kval]);
      } else if (Array.isArray(entry) && entry.length === 2) {
        items.push([defaultLabel, entry[0], entry[1]]);
      } else {
        throw new ThermoError("Each equilibrium must be an equation with its K value ({'equation': ..., 'K': ...} or [equation, K]).");
      }
    });
  } else if (equilibria && typeof equilibria === 'object') {
    for (const [name, entry] of Object.entries(equilibria)) {
      const label = String(name);
      if (entry && typeof entry === 'object' && !Array.isArray(entry)) {
        const eq = entry.equation !== undefined ? entry.equation : entry.reaction;
        const kval = entry.K !== undefined ? entry.K : entry.Kc;
        items.push([label, eq, kval]);
      } else if (Array.isArray(entry) && entry.length === 2) {
        items.push([label, entry[0], entry[1]]);
      } else {
        throw new ThermoError(`Equilibrium '${label}' must be an equation with its K value ({'equation': ..., 'K': ...} or [equation, K]).`);
      }
    }
  } else {
    throw new ThermoError('equilibria must be a list of {equation, K} entries or a mapping of names to entries.');
  }
  if (!items.length) throw new ThermoError('At least one equilibrium equation is required.');
  const seen = new Set();
  const out = [];
  for (const [label, eq, kval] of items) {
    if (typeof eq !== 'string' || !eq.trim()) throw new ThermoError(`Equilibrium '${label}' needs an equation string.`);
    if (seen.has(label)) throw new ThermoError(`Duplicate equilibrium label '${label}'.`);
    seen.add(label);
    const kf = Number(kval);
    if (kval === null || kval === undefined || kval === '' || Number.isNaN(kf)) {
      throw new ThermoError(`Equilibrium constant K for '${label}' must be a number.`);
    }
    if (!Number.isFinite(kf) || kf <= 0) throw new ThermoError('Equilibrium constant K must be positive and finite.');
    out.push([label, eq, kf]);
  }
  return out;
}

export function solveCoupledEquilibria(equilibria, initial = null, rtol = 1e-12, maxIterations = 200) {
  if (equilibria && typeof equilibria === 'object' && !Array.isArray(equilibria)
      && (Array.isArray(equilibria.equilibria) || Array.isArray(equilibria.reactions))) {
    const options = equilibria;
    const list = Array.isArray(options.equilibria) ? options.equilibria : options.reactions;
    if (initial === null || initial === undefined) initial = options.initial ?? null;
    rtol = options.rtol !== undefined ? Number(options.rtol) : rtol;
    maxIterations = options.max_iterations !== undefined ? Number(options.max_iterations) : maxIterations;
    equilibria = list;
  }
  const entries = normalizeCoupledEquilibria(equilibria);

  const rawTerms = [];
  const allSigs = new Set();
  for (const [label, eq, kf] of entries) {
    const parsed = parseReaction(eq);
    rawTerms.push({ label, parsed, K: kf });
    for (const term of parsed.terms) allSigs.add(term.parsed.signature);
  }

  const sigStates = new Map();
  for (const item of rawTerms) {
    for (const term of item.parsed.terms) {
      const p = term.parsed;
      if (!sigStates.has(p.signature)) sigStates.set(p.signature, new Set());
      sigStates.get(p.signature).add(p.state);
    }
  }
  const canonicalState = new Map();
  const stateKey = (sig, state) => `${sig}|${state === null || state === undefined ? '' : state}`;
  for (const [sig, states] of sigStates.entries()) {
    const explicitActive = [...states].filter(s => s !== null && s !== undefined && !isOmitted(s)).sort();
    if (states.has(null) && explicitActive.length === 1) {
      canonicalState.set(stateKey(sig, null), explicitActive[0]);
    } else if (states.has(null) && explicitActive.length > 1) {
      throw new ThermoError('A species is written both with and without a phase symbol while several phases are used; write the phase in every equilibrium.');
    } else {
      canonicalState.set(stateKey(sig, null), null);
    }
    for (const s of explicitActive) canonicalState.set(stateKey(sig, s), s);
  }

  const speciesKeys = [];
  const speciesDisplay = [];
  const speciesExplicit = [];
  const indexOf = new Map();
  const speciesIndex = (p) => {
    const canonRaw = canonicalState.get(stateKey(p.signature, p.state));
    const canon = canonRaw === undefined ? p.state : canonRaw;
    const key = stateKey(p.signature, canon);
    if (!indexOf.has(key)) {
      indexOf.set(key, speciesKeys.length);
      speciesKeys.push([p.signature, canon]);
      speciesDisplay.push(p.display);
      speciesExplicit.push(p.state !== null && p.state !== undefined);
    } else if (p.state !== null && p.state !== undefined && !speciesExplicit[indexOf.get(key)]) {
      speciesDisplay[indexOf.get(key)] = p.display;
      speciesExplicit[indexOf.get(key)] = true;
    }
    return indexOf.get(key);
  };

  const reactions = [];
  for (const item of rawTerms) {
    const parsed = item.parsed;
    const coefs = parsed.integer_coefficients;
    const nR = parsed.n_reactants;
    const net = new Map();
    parsed.terms.forEach((term, idx) => {
      const p = term.parsed;
      if (isOmitted(p.state)) return;
      const si = speciesIndex(p);
      const c = Number(coefs[idx]);
      const nu = idx >= nR ? c : -c;
      net.set(si, (net.get(si) || 0) + nu);
    });
    const activeTerms = [...net.entries()].filter(([, nu]) => nu !== 0);
    if (!activeTerms.length) throw new ThermoError('No dissolved or gaseous species participate in this equilibrium.');
    reactions.push({
      label: item.label,
      equation: parsed.balanced_equation,
      K: item.K,
      active: activeTerms,
      parsed,
    });
  }
  const nSpecies = speciesKeys.length;

  const c0 = new Array(nSpecies).fill(0);
  if (initial !== null && initial !== undefined) {
    if (typeof initial !== 'object' || Array.isArray(initial)) {
      throw new ThermoError('initial must be an object mapping species to concentrations.');
    }
    for (const [key, value] of Object.entries(initial)) {
      let p;
      try { p = parseFormula(key); } catch (e) {
        if (e instanceof ThermoError) throw new ThermoError(`Could not parse species '${key}' in initial concentrations.`);
        throw e;
      }
      if (!allSigs.has(p.signature)) {
        throw new ThermoError(`Species '${key}' in initial concentrations is not part of the equilibrium.`);
      }
      const val = Number(value);
      if (!Number.isFinite(val)) {
        throw new ThermoError(`Initial concentration for '${key}' must be a number.`);
      }
      if (val < 0) {
        throw new ThermoError(`Initial concentration for '${key}' cannot be negative.`);
      }
      let matches = [];
      for (let i = 0; i < speciesKeys.length; i++) if (speciesKeys[i][0] === p.signature) matches.push(i);
      if (p.state !== null && p.state !== undefined) {
        matches = matches.filter(i => speciesKeys[i][1] === p.state);
      } else if (matches.length > 1) {
        throw new ThermoError(`Species '${key}' in initial concentrations needs a phase symbol because several phases are present.`);
      }
      for (const i of matches) c0[i] = val;
    }
  }

  let available = new Set();
  for (let i = 0; i < nSpecies; i++) if (c0[i] > 0) available.add(i);
  let changed = true;
  while (changed) {
    changed = false;
    for (const rxn of reactions) {
      const reactants = new Set(rxn.active.filter(([, nu]) => nu < 0).map(([si]) => si));
      const products = new Set(rxn.active.filter(([, nu]) => nu > 0).map(([si]) => si));
      const allReact = [...reactants].every(si => available.has(si));
      const allProd = [...products].every(si => available.has(si));
      if (allReact && !allProd) {
        for (const si of products) available.add(si);
        changed = true;
      }
      if (allProd && !allReact) {
        for (const si of reactants) available.add(si);
        changed = true;
      }
    }
  }
  const keep = [];
  const inactiveLabels = [];
  reactions.forEach((rxn, j) => {
    const ok = rxn.active.every(([si]) => available.has(si));
    if (ok) keep.push(j); else inactiveLabels.push(rxn.label);
  });
  const closure = [];
  for (let i = 0; i < nSpecies; i++) if (available.has(i)) closure.push(i);
  const ns = closure.length;
  const pos = new Map(closure.map((si, k) => [si, k]));
  const m = keep.length;
  const c0s = closure.map(si => c0[si]);

  const extents = new Array(reactions.length).fill(0);
  const equilibrium = c0.slice();
  let iterations = 0;
  let maxLogResidual = 0;
  let maxRelativeResidual = 0;
  let basis = [];
  let bcons = [];
  let finalY = null;
  const reactionLogs = new Array(reactions.length).fill(null);

  if (m > 0) {
    const N = Array.from({ length: ns }, () => new Array(m).fill(0));
    const logs = [];
    keep.forEach((j, jj) => {
      const rxn = reactions[j];
      logs.push(Math.log(rxn.K));
      reactionLogs[j] = logs[logs.length - 1];
      for (const [si, nu] of rxn.active) N[pos.get(si)][jj] += nu;
    });
    const cb = conservationBasis(N);
    basis = cb.basis;
    const rank = cb.rank;
    if (rank < m) {
      throw new ThermoError(`The ${m} equilibrium reactions are linearly dependent (rank ${rank}); remove redundant equilibria before solving.`);
    }
    bcons = basis.map(a => a.reduce((acc, v, i) => acc + v * c0s[i], 0));
    let cEst = c0s.reduce((acc, v) => acc + (v > 0 ? v : 0), 0);
    keep.forEach((j) => {
      const rxn = reactions[j];
      const reacts = rxn.active.filter(([, nu]) => nu < 0).map(([, nu]) => nu);
      const prods = rxn.active.filter(([, nu]) => nu > 0).map(([, nu]) => nu);
      if (!reacts.length && prods.length) {
        cEst = Math.max(cEst, Math.exp(Math.min(700, Math.log(rxn.K) / prods.reduce((a, b) => a + b, 0))));
      } else if (!prods.length && reacts.length) {
        cEst = Math.max(cEst, Math.exp(Math.min(700, -Math.log(rxn.K) / reacts.reduce((a, b) => a + b, 0))));
      }
    });
    cEst = Math.max(cEst, 1e-12);
    const consScale = basis.map((a, k) => {
      let mag = 0;
      for (let i = 0; i < ns; i++) mag += Math.abs(a[i]) * c0s[i];
      return Math.max(Math.abs(bcons[k]), mag, cEst);
    });

    const floorC = Math.max(cEst * 1e-6, 1e-12);
    const y0 = c0s.map(v => (v > 0 ? Math.log(v) : Math.log(floorC)));
    const ntn = Array.from({ length: m }, (_, a) => Array.from({ length: m }, (_, b) => {
      let sum = 0;
      for (let i = 0; i < ns; i++) sum += N[i][a] * N[i][b];
      return sum;
    }));
    const rhsProj = logs.map((logK, j) => {
      let sum = logK;
      for (let i = 0; i < ns; i++) sum -= N[i][j] * y0[i];
      return sum;
    });
    const lam = solveLinearSystem(ntn, rhsProj);
    let y = y0.map((v, i) => {
      let val = v;
      for (let j = 0; j < m; j++) val += N[i][j] * lam[j];
      return Math.min(700, Math.max(-700, val));
    });

    const rawResidual = (yv) => {
      const c = yv.map(v => Math.exp(v));
      const r = new Array(ns).fill(0);
      for (let j = 0; j < m; j++) {
        let sum = 0;
        for (let i = 0; i < ns; i++) sum += N[i][j] * yv[i];
        r[j] = sum - logs[j];
      }
      for (let k = 0; k < basis.length; k++) {
        let sum = 0;
        for (let i = 0; i < ns; i++) sum += basis[k][i] * c[i];
        r[m + k] = sum - bcons[k];
      }
      return { r, c };
    };
    const meritOf = (r) => {
      let total = 0;
      for (let j = 0; j < m; j++) total += r[j] * r[j];
      for (let k = 0; k < basis.length; k++) {
        const v = r[m + k] / consScale[k];
        total += v * v;
      }
      return total;
    };
    const isConverged = (r, c) => {
      for (let j = 0; j < m; j++) if (Math.abs(r[j]) > rtol) return false;
      for (let k = 0; k < basis.length; k++) {
        let mag = 0;
        for (let i = 0; i < ns; i++) mag += Math.abs(basis[k][i]) * c[i];
        const denom = Math.max(Math.abs(bcons[k]), mag, 1e-300);
        if (Math.abs(r[m + k]) > rtol * denom) return false;
      }
      return true;
    };

    let converged = false;
    for (let it = 0; it < maxIterations; it++) {
      const { r, c } = rawResidual(y);
      if (isConverged(r, c)) {
        iterations = it;
        converged = true;
        break;
      }
      const merit = meritOf(r);
      const J = Array.from({ length: ns }, () => new Array(ns).fill(0));
      for (let j = 0; j < m; j++) for (let i = 0; i < ns; i++) J[j][i] = N[i][j];
      for (let k = 0; k < basis.length; k++) {
        for (let i = 0; i < ns; i++) J[m + k][i] = basis[k][i] * c[i];
      }
      const d = solveLinearSystem(J, r.map(v => -v));
      let md = 0;
      for (const v of d) md = Math.max(md, Math.abs(v));
      let alpha = md > 30 ? Math.min(1, 30 / md) : 1;
      let accepted = false;
      for (let tries = 0; tries < 80; tries++) {
        const yn = y.map((v, i) => v + alpha * d[i]);
        if (yn.every(v => v > -700 && v < 700)) {
          const { r: rn } = rawResidual(yn);
          if (meritOf(rn) <= (1 - 1e-4 * alpha) * merit) {
            y = yn; accepted = true; break;
          }
        }
        alpha *= 0.5;
      }
      if (!accepted) y = y.map((v, i) => Math.min(700, Math.max(-700, v + alpha * d[i])));
    }
    if (!converged) {
      const { r } = rawResidual(y);
      let worst = 0;
      for (const v of r) worst = Math.max(worst, Math.abs(v));
      throw new ThermoError(`Coupled equilibrium did not converge within ${maxIterations} iterations (largest residual ${worst.toExponential(2)}).`);
    }
    finalY = y.slice();
    const cEq = y.map(v => Math.exp(v));
    closure.forEach((si, k) => { equilibrium[si] = cEq[k]; });
    const ntnX = Array.from({ length: m }, (_, a) => Array.from({ length: m }, (_, b) => {
      let sum = 0;
      for (let i = 0; i < ns; i++) sum += N[i][a] * N[i][b];
      return sum;
    }));
    const rhsX = Array.from({ length: m }, (_, j) => {
      let sum = 0;
      for (let i = 0; i < ns; i++) sum += N[i][j] * (cEq[i] - c0s[i]);
      return sum;
    });
    const xVals = solveLinearSystem(ntnX, rhsX);
    keep.forEach((j, jj) => { extents[j] = xVals[jj]; });
    maxLogResidual = 0;
    maxRelativeResidual = 0;
    keep.forEach((j, jj) => {
      let logQ = 0;
      for (const [si, nu] of reactions[j].active) logQ += nu * y[pos.get(si)];
      const deltaLog = logQ - logs[jj];
      maxRelativeResidual = Math.max(maxRelativeResidual, Math.abs(Math.expm1(deltaLog)));
      maxLogResidual = Math.max(maxLogResidual, Math.abs(deltaLog));
    });
  }

  const reactionDetails = reactions.map((rxn, j) => {
    const kf = rxn.K;
    let num = 1;
    let den = 1;
    for (const [si, nu] of rxn.active) {
      if (nu > 0) num *= c0[si] ** nu;
      else den *= c0[si] ** (-nu);
    }
    const q0Infinite = den === 0;
    const q0 = q0Infinite ? null : num / den;
    const isActive = keep.includes(j);
    let direction; let qVal = null; let resid = null;
    if (!isActive) {
      direction = 'inactive';
    } else {
      let logQ = 0;
      for (const [si, nu] of rxn.active) logQ += nu * finalY[pos.get(si)];
      const deltaLog = logQ - reactionLogs[j];
      qVal = kf * Math.exp(deltaLog);
      if (!Number.isFinite(qVal)) qVal = kf;
      resid = Math.abs(Math.expm1(deltaLog));
      if (q0Infinite) direction = 'reverse';
      else if (q0 === 0) direction = 'forward';
      else if (Math.abs(q0 - kf) <= rtol * Math.max(kf, 1e-300)) direction = 'equilibrium';
      else if (q0 < kf) direction = 'forward';
      else direction = 'reverse';
    }
    return {
      label: rxn.label,
      equation: rxn.equation,
      K: kf,
      status: isActive ? 'active' : 'inactive',
      direction,
      extent: extents[j],
      Q0: q0,
      Q0_infinite: q0Infinite,
      Q: qVal,
      residual: resid,
    };
  });

  const clean = (v) => (Math.abs(v) < 1e-300 ? 0 : v);
  const equilibriumMap = {};
  const initialMap = {};
  const changeMap = {};
  for (let i = 0; i < nSpecies; i++) {
    equilibriumMap[speciesDisplay[i]] = clean(equilibrium[i]);
    initialMap[speciesDisplay[i]] = clean(c0[i]);
    changeMap[speciesDisplay[i]] = clean(equilibrium[i] - c0[i]);
  }
  const extentMap = {};
  reactions.forEach((rxn, j) => { extentMap[rxn.label] = clean(extents[j]); });

  const steps = [
    { rule: 'Balanced equations', detail: reactions.map(rxn => rxn.equation).join('; ') },
  ];
  if (m > 0) {
    const consText = [];
    basis.forEach((a, k) => {
      const terms = [];
      for (let i = 0; i < ns; i++) {
        if (Math.abs(a[i]) < 1e-15) continue;
        const mag = Math.abs(a[i]);
        const prefix = Math.abs(mag - 1) < 1e-12 ? '' : `${fmt(mag)} `;
        const sign = a[i] > 0 ? '+' : '−';
        terms.push([sign, prefix, speciesDisplay[closure[i]]]);
      }
      if (terms.length) {
        const [firstSign, firstPrefix, firstSp] = terms[0];
        const head = (firstSign === '−' ? '−' : '') + firstPrefix + `[${firstSp}]`;
        const tail = terms.slice(1).map(([sign, prefix, sp]) => ` ${sign} ${prefix}[${sp}]`).join('');
        consText.push(`${head}${tail} = ${fmt(bcons[k])}`);
      }
    });
    steps.push({
      rule: 'Simultaneous equilibria',
      detail: `${m} coupled equilibria in ${ns} dissolved or gaseous species; solve all mass-action equations together.`,
    });
    if (consText.length) steps.push({ rule: 'Conservation laws', detail: consText.join('; ') });
    steps.push({
      rule: 'Solve the coupled system',
      detail: `Newton-Raphson in ln(concentration) converged in ${iterations} iterations (max |ln(Q/K)| = ${fmt(maxLogResidual)}).`,
    });
    steps.push({
      rule: 'Equilibrium concentrations',
      detail: Array.from({ length: nSpecies }, (_, i) => `[${speciesDisplay[i]}] = ${fmt(clean(equilibrium[i]))} M`).join(', '),
    });
    steps.push({
      rule: 'Check',
      detail: `Q_j = K_j for ${m} active equilibria (max relative residual ${fmt(maxRelativeResidual)}).`,
    });
  } else {
    steps.push({
      rule: 'No equilibrium can proceed',
      detail: 'Every equilibrium is missing a reactant or product with zero initial concentration.',
    });
    steps.push({
      rule: 'Equilibrium concentrations',
      detail: Array.from({ length: nSpecies }, (_, i) => `[${speciesDisplay[i]}] = ${fmt(clean(equilibrium[i]))} M`).join(', '),
    });
  }
  if (inactiveLabels.length) steps.push({ rule: 'Inactive equilibria', detail: inactiveLabels.join(', ') });

  const summary = Array.from({ length: nSpecies }, (_, i) => `[${speciesDisplay[i]}] = ${fmt(clean(equilibrium[i]))} M`).join('; ');
  return {
    ok: true,
    tool: 'solve_coupled_equilibria',
    equations: reactions.map(rxn => rxn.equation),
    equilibrium: equilibriumMap,
    initial: initialMap,
    change: changeMap,
    extents: extentMap,
    reactions: reactionDetails,
    inactive_reactions: inactiveLabels,
    residual: maxRelativeResidual,
    max_log_residual: maxLogResidual,
    iterations,
    converged: true,
    method: 'Newton-Raphson in log-concentrations with conservation laws',
    steps,
    summary,
  };
}

export function vanTHoff(input = {}) {
  let { K1, T1, K2, T2, dH_kJ } = input;
  if (dH_kJ === undefined) throw new ThermoError("van_t_hoff needs dH_kJ (reaction enthalpy in kJ/mol).");
  const dH = Number(dH_kJ);
  const missing = Object.entries({ K1, T1, K2, T2 }).filter(([, v]) => v === undefined || v === null).map(([k]) => k);
  if (missing.length !== 1) throw new ThermoError('van_t_hoff needs exactly three of K1, T1, K2, T2.');
  const target = missing[0];
  let solved;
  if (target === 'K2') {
    const k1 = Number(K1); const t1 = Number(T1); const t2 = Number(T2);
    if (!(k1 > 0) || !(t1 > 0) || !(t2 > 0)) throw new ThermoError('K1, T1 and T2 must be positive.');
    const lnRatio = -(dH * 1000.0 / R_GAS) * (1.0 / t2 - 1.0 / t1);
    solved = { K1: k1, T1: t1, T2: t2, K2: k1 * Math.exp(lnRatio), ln_ratio: lnRatio };
  } else if (target === 'K1') {
    const k2 = Number(K2); const t1 = Number(T1); const t2 = Number(T2);
    if (!(k2 > 0) || !(t1 > 0) || !(t2 > 0)) throw new ThermoError('K2, T1 and T2 must be positive.');
    const lnRatio = -(dH * 1000.0 / R_GAS) * (1.0 / t2 - 1.0 / t1);
    solved = { K1: k2 * Math.exp(-lnRatio), T1: t1, T2: t2, K2: k2, ln_ratio: lnRatio };
  } else if (target === 'T2') {
    const k1 = Number(K1); const k2 = Number(K2); const t1 = Number(T1);
    if (!(k1 > 0) || !(k2 > 0) || !(t1 > 0)) throw new ThermoError('K1, K2 and T1 must be positive.');
    let t2; let lnRatio;
    if (Math.abs(dH) < 1e-15) {
      if (Math.abs(k2 - k1) > 1e-12 * k1) throw new ThermoError('With ΔH = 0, K2 must equal K1 at every temperature.');
      t2 = t1; lnRatio = 0;
    } else {
      lnRatio = Math.log(k2 / k1);
      const invT2 = 1.0 / t1 - (R_GAS / (dH * 1000.0)) * lnRatio;
      if (invT2 <= 0) throw new ThermoError("The van't Hoff equation has no positive solution for T2 with these data.");
      t2 = 1.0 / invT2;
    }
    solved = { K1: k1, T1: t1, T2: t2, K2: k2, ln_ratio: lnRatio };
  } else {
    const k1 = Number(K1); const k2 = Number(K2); const t2 = Number(T2);
    if (!(k1 > 0) || !(k2 > 0) || !(t2 > 0)) throw new ThermoError('K1, K2 and T2 must be positive.');
    let t1; let lnRatio;
    if (Math.abs(dH) < 1e-15) { t1 = t2; lnRatio = 0; }
    else {
      lnRatio = Math.log(k2 / k1);
      const invT1 = 1.0 / t2 + (R_GAS / (dH * 1000.0)) * lnRatio;
      if (invT1 <= 0) throw new ThermoError("The van't Hoff equation has no positive solution for T1 with these data.");
      t1 = 1.0 / invT1;
    }
    solved = { K1: k1, T1: t1, T2: t2, K2: k2, ln_ratio: lnRatio };
  }
  const lnRatio = solved.ln_ratio;
  const steps = [
    { rule: "van't Hoff equation", detail: "ln(K2/K1) = −(ΔH/R)(1/T2 − 1/T1)" },
    { rule: 'Substitute', detail: `ΔH = ${fmt(dH)} kJ/mol; T1 = ${fmt(solved.T1)} K; T2 = ${fmt(solved.T2)} K; ln(K2/K1) = ${fmt(lnRatio)}` },
    { rule: 'Solve', detail: `K1 = ${fmt(solved.K1)}, K2 = ${fmt(solved.K2)}` },
  ];
  return {
    ok: true, tool: 'van_t_hoff', solved_for: target,
    K1: solved.K1, T1_K: solved.T1, K2: solved.K2, T2_K: solved.T2, dH_kJ: dH, ln_K_ratio: lnRatio, steps,
    summary: `${target} = ${fmt(solved[target])} (K1 = ${fmt(solved.K1)}, K2 = ${fmt(solved.K2)})`,
  };
}

// ---------------------------------------------------------------------------
// Electrochemistry
// ---------------------------------------------------------------------------
function parseHalfReaction(text) {
  const parsed = parseReaction(text);
  const left = []; const right = [];
  let nE = 0;
  parsed.terms.forEach((term, idx) => {
    const p = term.parsed;
    const coef = Number(parsed.coefficients[idx]);
    if (p.is_electron || p.formula === 'e') { nE += coef; return; }
    (idx >= parsed.n_reactants ? right : left).push([p, coef]);
  });
  if (!Number.isInteger(nE) || nE <= 0) throw new ThermoError(`Half-reaction '${text}' must contain a positive whole number of electrons.`);
  const totals = {}; let charge = 0;
  parsed.terms.forEach((term, idx) => {
    const p = term.parsed; const c = Number(parsed.coefficients[idx]);
    const sign = idx < parsed.n_reactants ? -1 : 1;
    for (const [el, cnt] of Object.entries(p.elements)) totals[el] = (totals[el] || 0) + sign * c * cnt;
    charge += sign * c * p.charge;
  });
  if (Object.values(totals).some(v => Math.abs(v) > 1e-9) || Math.abs(charge) > 1e-9) {
    throw new ThermoError(`Half-reaction '${text}' is not balanced.`);
  }
  return { left, right, n_electrons: nE, parsed };
}

const POT_CACHE = [];
function potentialEntry(raw) {
  if (!raw._parsed) {
    raw._parsed = parseHalfReaction(raw.half_reaction);
    raw._ox_sig = signatureOf(raw.oxidized);
    raw._red_sig = signatureOf(raw.reduced);
  }
  return raw;
}
for (const p of THERMO_DATA.reductionPotentials) POT_CACHE.push(potentialEntry({ ...p }));

function findPotentialBySpecies(a, b) {
  for (const p of POT_CACHE) {
    if ((p._ox_sig === a && p._red_sig === b) || (p._ox_sig === b && p._red_sig === a)) return p;
  }
  return null;
}

export function standardPotential(spec) {
  if (spec && typeof spec === 'object') {
    if ('E0_V' in spec || 'E0' in spec) return spec;
    if ('id' in spec) spec = spec.id;
  }
  const text = String(spec ?? '').trim();
  if (!text) throw new ThermoError('Empty standard potential reference.');
  const clean = normalizeChemInput(text);
  const key = clean.replace(/\s+/g, '').toLowerCase();
  for (const p of POT_CACHE) {
    if (p.id.toLowerCase() === key || p.id.replace(/\s+/g, '').toLowerCase() === key) return p;
  }
  const sep = clean.includes('/') ? '/' : (clean.includes('|') ? '|' : null);
  if (sep) {
    const parts = clean.split(sep).map(s => s.trim());
    if (parts.length === 2 && parts[0] && parts[1]) {
      try {
        const s1 = signatureOf(parts[0]); const s2 = signatureOf(parts[1]);
        const p = findPotentialBySpecies(s1, s2);
        if (p) return p;
      } catch (e) { /* fall through */ }
    }
  }
  if (ARROW_RE.test(clean)) {
    const hr = parseHalfReaction(clean);
    const skip = new Set([signatureOf('H+'), signatureOf('H2O'), signatureOf('OH-')]);
    const leftSigs = hr.left.map(([p]) => p.signature).filter(s => !skip.has(s));
    const rightSigs = hr.right.map(([p]) => p.signature).filter(s => !skip.has(s));
    if (leftSigs.length && rightSigs.length) {
      const p = findPotentialBySpecies(leftSigs[0], rightSigs[0]);
      if (p) return p;
    }
  }
  throw new ThermoError(`Unknown standard potential '${text}'. Use an id such as 'Cu2+/Cu' or a couple like 'Zn2+/Zn'.`);
}

function combineHalfReactions(cathode, anode) {
  const cp = potentialEntry({ ...cathode });
  const ap = potentialEntry({ ...anode });
  const nc = cp._parsed.n_electrons;
  const na = ap._parsed.n_electrons;
  const g = (function gcd(a, b) { while (b) { [a, b] = [b, a % b]; } return a; })(nc, na);
  const kc = na / g; const ka = nc / g;
  const net = new Map();
  const addSide = (terms, mult, sign) => {
    for (const [p, coef] of terms) {
      if (!net.has(p.signature)) net.set(p.signature, { display: p.display, formula: p.formula, net: 0, state: p.state });
      net.get(p.signature).net += sign * mult * coef;
    }
  };
  addSide(cp._parsed.left, kc, -1);
  addSide(cp._parsed.right, kc, 1);
  addSide(ap._parsed.right, ka, -1);
  addSide(ap._parsed.left, ka, 1);
  const products = []; const reactants = [];
  for (const entry of net.values()) {
    const v = entry.net;
    if (Math.abs(v) < 1e-9) continue;
    const frac = Frac.from(v);
    if (frac.sign() > 0) products.push([entry, frac]); else reactants.push([entry, frac.neg()]);
  }
  if (!products.length || !reactants.length) throw new ThermoError('The two half-reactions do not combine into a reaction.');
  const allFracs = reactants.map(([, f]) => f).concat(products.map(([, f]) => f));
  let L = 1n;
  for (const f of allFracs) L = bigLcm(L, f.d);
  let ints = allFracs.map(f => (f.n * L) / f.d);
  let gg = 0n;
  for (const v of ints) gg = bigGcd(gg, v);
  if (gg > 1n) ints = ints.map(v => v / gg);
  const fmtTerms = (items, cs) => items.map(([item], i) => (cs[i] === 1n ? '' : cs[i].toString()) + item.display).join(' + ');
  const lhs = fmtTerms(reactants, ints.slice(0, reactants.length));
  const rhs = fmtTerms(products, ints.slice(reactants.length));
  const equation = `${lhs} -> ${rhs}`;
  const nTotal = kc * nc;
  const fmtHalfSide = (terms, mult) => terms.map(([p, coef]) => {
    const count = Number(mult) * Number(coef);
    return `${count === 1 ? '' : String(count)}${p.display}`;
  }).join(' + ');
  const electronsText = nTotal === 1 ? 'e-' : `${nTotal}e-`;
  const oxidationHalf = `${fmtHalfSide(ap._parsed.right, ka)} -> ${fmtHalfSide(ap._parsed.left, ka)} + ${electronsText}`;
  const reductionHalf = `${fmtHalfSide(cp._parsed.left, kc)} + ${electronsText} -> ${fmtHalfSide(cp._parsed.right, kc)}`;
  let verified = false;
  try { verified = parseReaction(equation).verified; } catch (e) { verified = false; }
  return {
    equation, reactants: reactants.map(([e]) => e.display), products: products.map(([e]) => e.display),
    n_electrons: nTotal, cathode_multiplier: kc, anode_multiplier: ka, verified,
    oxidation_half_reaction: oxidationHalf, reduction_half_reaction: reductionHalf,
  };
}

export function cellPotential(cathode = null, anode = null, T = T_STD) {
  if (cathode && typeof cathode === 'object' && !('half_reaction' in cathode) && !('E0_V' in cathode) && ('cathode' in cathode || 'anode' in cathode)) {
    const o = cathode;
    T = o.T ?? o.T_K ?? T;
    anode = o.anode ?? anode;
    cathode = o.cathode ?? null;
  }
  if (cathode === null || cathode === undefined || anode === null || anode === undefined) throw new ThermoError('cell_potential needs both cathode and anode half-reactions.');
  const Tk = Number(T);
  const cat = standardPotential(cathode);
  const an = standardPotential(anode);
  const E0 = Number(cat.E0_V) - Number(an.E0_V);
  const combo = combineHalfReactions(cat, an);
  const n = combo.n_electrons;
  const dGJ = -n * FARADAY * E0;
  const dGkJ = dGJ / 1000.0;
  const lnK = n * FARADAY * E0 / (R_GAS * Tk);
  const K = Math.exp(lnK);
  const spontaneous = E0 > 0;
  const display = `${E0.toFixed(2)} V`;
  const steps = [
    { rule: 'Cathode (reduction)', detail: `${cat.id}: ${combo.reduction_half_reaction}  E° = ${cat.E0_V >= 0 ? '+' : ''}${Number(cat.E0_V).toFixed(4)} V` },
    { rule: 'Anode (oxidation)', detail: `${an.id}: ${combo.oxidation_half_reaction}  E° = ${an.E0_V >= 0 ? '+' : ''}${Number(an.E0_V).toFixed(4)} V` },
    { rule: 'Standard cell potential', detail: `E°cell = E°cathode − E°anode = ${fmt(cat.E0_V)} − (${fmt(an.E0_V)}) = ${E0.toFixed(4)} V` },
    { rule: 'Electrons transferred', detail: `n = ${n} (LCM of ${cat.n} and ${an.n})` },
    { rule: 'Overall cell reaction', detail: combo.equation },
    { rule: 'Standard Gibbs energy', detail: `ΔG° = −nFE° = −(${n})(96485.33212)(${E0.toFixed(4)}) = ${dGJ.toFixed(2)} J/mol = ${dGkJ.toFixed(3)} kJ/mol` },
    { rule: 'Equilibrium constant', detail: `ln K = nFE°/(RT) = ${fmt(lnK)}; K = ${fmt(K)}` },
  ];
  return {
    ok: true, tool: 'cell_potential', cathode: cat.id, anode: an.id,
    E0_cathode_V: Number(cat.E0_V), E0_anode_V: Number(an.E0_V), E0_cell_V: E0, E0_cell_display: display,
    n_electrons: n, equation: combo.equation, latex: '\\ce{' + combo.equation + '}',
    half_reactions: { oxidation: combo.oxidation_half_reaction, reduction: combo.reduction_half_reaction },
    oxidation_half_reaction: combo.oxidation_half_reaction,
    reduction_half_reaction: combo.reduction_half_reaction,
    dG_kJ_per_mol: roundSig(dGkJ, 6), K, lnK, spontaneous, verified: combo.verified, T_K: Tk, steps,
    summary: `E°cell = ${display}; ${combo.equation}; ΔG° = ${dGkJ.toFixed(1)} kJ/mol; K = ${fmt(K)}`,
  };
}

export function cellFromNotation(notation, T = T_STD) {
  let s = normalizeChemInput(notation).replace(/[‖∥]/g, '||').replace(/[│¦]/g, '|');
  if (!s.includes('||')) throw new ThermoError("Cell notation needs a salt bridge '||' between the two half-cells.");
  const [left, right] = [s.slice(0, s.indexOf('||')), s.slice(s.indexOf('||') + 2)];
  const inert = new Set(['pt', 'c', 'graphite', 'au', 'pd']);
  const tokens = side => {
    let cleaned = side.replace(/\(([^)]*?)\s*,\s*[^)]*\)/g, '($1)');
    cleaned = cleaned.replace(/\(\s*[0-9.]+\s*M\s*\)/g, '');
    return cleaned.split(/[|,]/).map(tok => tok.trim()).filter(Boolean);
  };
  const leftTokens = tokens(left); const rightTokens = tokens(right);
  if (!leftTokens.length || !rightTokens.length) throw new ThermoError('Could not read the half-cells in the cell notation.');
  const matchHalf = (tokList, sideName) => {
    const sigs = [];
    for (const tok of tokList) {
      const [body] = extractState(tok);
      if (inert.has(body.toLowerCase())) continue;
      const candidates = [body];
      if (body.includes('/')) for (const x of body.split('/')) if (x.trim()) candidates.push(x.trim());
      for (const cand of candidates) {
        try { sigs.push(signatureOf(cand)); } catch (e) { /* ignore */ }
      }
    }
    for (const p of POT_CACHE) {
      if (sigs.includes(p._ox_sig) && sigs.includes(p._red_sig)) return p;
    }
    throw new ThermoError(`Could not identify the ${sideName} half-reaction from [${tokList.join(', ')}].`);
  };
  const anode = matchHalf(leftTokens, 'left (anode)');
  const cathode = matchHalf(rightTokens, 'right (cathode)');
  const res = cellPotential(cathode, anode, T);
  res.notation = String(notation);
  res.tool = 'cell_from_notation';
  res.steps = [{ rule: 'Cell notation', detail: `${notation}: left half-cell = anode (oxidation), right half-cell = cathode (reduction)` }].concat(res.steps);
  return res;
}

export function nernst(data = {}) {
  const d = { ...data };
  let E0 = d.E0 ?? d.E0_V ?? d.E0_cell_V;
  let n = d.n ?? d.n_electrons;
  const T = Number(d.T ?? d.T_K ?? T_STD);
  let Q = d.Q;
  if ((Q === undefined || Q === null) && d.equation !== undefined && d.concentrations !== undefined) {
    Q = reactionQuotient(d.equation, d.concentrations).Q;
  }
  if (E0 === undefined || E0 === null || n === undefined || n === null || Q === undefined || Q === null) {
    throw new ThermoError('nernst needs E0 (V), n (electrons) and Q (or reaction + concentrations).');
  }
  E0 = Number(E0); n = Number(n); Q = Number(Q);
  if (!(n > 0)) throw new ThermoError('n must be positive.');
  if (!(Q > 0)) throw new ThermoError('Reaction quotient Q must be positive for the Nernst equation.');
  if (!(T > 0)) throw new ThermoError('Temperature must be positive (in kelvin).');
  const factor = R_GAS * T / (n * FARADAY);
  const lnQ = Math.log(Q);
  const E = E0 - factor * lnQ;
  const slope10 = Math.LN10 * R_GAS * T / (n * FARADAY);
  const steps = [
    { rule: 'Nernst equation', detail: 'E = E° − (RT/nF) ln Q' },
    { rule: 'Substitute', detail: `E = ${fmt(E0)} − (8.314462618×${fmt(T)}/(${fmt(n)}×96485.33212)) ln(${fmt(Q)})` },
    { rule: 'Evaluate', detail: `RT/(nF) = ${fmt(factor)} V; ln Q = ${fmt(lnQ)}; E = ${fmt(E)} V` },
  ];
  if (Math.abs(T - T_STD) < 1e-9) {
    steps.push({ rule: '298.15 K form', detail: `E = E° − (0.05916 V/n) log₁₀ Q = ${fmt(E0)} − (${slope10.toFixed(4)}) log₁₀(${fmt(Q)}) = ${fmt(E)} V` });
  }
  return {
    ok: true, tool: 'nernst', E_V: E, E0_V: E0, n, Q, T_K: T, lnQ,
    nernst_factor_V: factor, slope_V_per_decade: slope10, steps,
    summary: `E = ${fmt(E, 4)} V (E° = ${fmt(E0)} V, n = ${fmt(n)}, Q = ${fmt(Q)}, T = ${fmt(T)} K)`,
  };
}

export function deltaGFromE(data = null, n = null, E = null, T = T_STD) {
  if (data && typeof data === 'object') {
    n = data.n ?? n;
    E = data.E ?? data.E_V ?? data.E0 ?? E;
    T = data.T ?? data.T_K ?? T;
  }
  if (n === null || n === undefined || E === null || E === undefined) throw new ThermoError('delta_g_from_e needs n (electrons) and E (volts).');
  n = Number(n); E = Number(E); T = Number(T);
  if (!(T > 0)) throw new ThermoError('Temperature must be positive (in kelvin).');
  const dGJ = -n * FARADAY * E;
  const lnK = n * FARADAY * E / (R_GAS * T);
  const K = Math.exp(lnK);
  const steps = [
    { rule: 'Gibbs energy from cell potential', detail: 'ΔG° = −nFE°' },
    { rule: 'Substitute', detail: `ΔG° = −(${fmt(n)})(96485.33212)(${fmt(E)}) = ${dGJ.toFixed(2)} J/mol = ${fmt(dGJ / 1000.0)} kJ/mol` },
    { rule: 'Equilibrium constant', detail: `K = exp(nFE°/(RT)) = exp(${fmt(lnK)}) = ${fmt(K)}` },
  ];
  return {
    ok: true, tool: 'delta_g_from_e', n, E_V: E, T_K: T, dG_J_per_mol: dGJ,
    dG_kJ_per_mol: roundSig(dGJ / 1000.0, 7), lnK, K, steps,
    summary: `ΔG° = ${(dGJ / 1000.0).toFixed(3)} kJ/mol; K = ${fmt(K)}`,
  };
}

export function faraday(data = {}) {
  const d = { ...data };
  let n = d.n ?? d.electrons;
  if (n === undefined || n === null) throw new ThermoError('faraday needs n, the number of electrons per formula unit.');
  n = Number(n);
  if (!(n > 0)) throw new ThermoError('n must be positive.');
  let current = d.current_A ?? d.current;
  let timeS = d.time_s;
  if ((timeS === undefined || timeS === null) && d.time !== undefined) {
    const unit = String(d.time_unit ?? 's').toLowerCase();
    const mult = { s: 1, sec: 1, min: 60, h: 3600, hr: 3600 }[unit];
    if (mult === undefined) throw new ThermoError("time_unit must be 's', 'min' or 'h'.");
    timeS = Number(d.time) * mult;
  } else if ((timeS === undefined || timeS === null) && d.time_min !== undefined) timeS = Number(d.time_min) * 60;
  else if ((timeS === undefined || timeS === null) && d.time_h !== undefined) timeS = Number(d.time_h) * 3600;
  current = current !== undefined && current !== null ? Number(current) : null;
  timeS = timeS !== undefined && timeS !== null ? Number(timeS) : null;
  let charge = d.charge_C ?? d.charge;
  charge = charge !== undefined && charge !== null ? Number(charge) : null;
  let moles = d.moles;
  moles = moles !== undefined && moles !== null ? Number(moles) : null;
  let molesE = d.moles_electrons;
  molesE = molesE !== undefined && molesE !== null ? Number(molesE) : null;
  let mass = d.mass_g ?? d.mass;
  mass = mass !== undefined && mass !== null ? Number(mass) : null;
  const M = d.molarMass_g_per_mol ?? d.molar_mass;
  const Mv = M !== undefined && M !== null ? Number(M) : null;

  const estimates = [];
  if (current !== null && timeS !== null) estimates.push(['current × time', current * timeS]);
  if (charge !== null) estimates.push(['charge_C', charge]);
  if (moles !== null) estimates.push(['moles', moles * n * FARADAY]);
  if (molesE !== null) estimates.push(['moles_electrons', molesE * FARADAY]);
  if (mass !== null && Mv !== null && Mv > 0) estimates.push(['mass', (mass / Mv) * n * FARADAY]);
  if (!estimates.length) throw new ThermoError('faraday needs current and time, charge_C, moles, moles_electrons, or mass_g with molarMass_g_per_mol.');
  const Q = estimates[0][1];
  for (const [label, val] of estimates.slice(1)) {
    if (Q === 0) {
      if (Math.abs(val) > 1e-9) throw new ThermoError(`Inconsistent electrolysis inputs: ${estimates[0][0]} gives 0 C but ${label} gives ${fmt(val)} C.`);
    } else if (Math.abs(val - Q) > 1e-6 * Math.max(Math.abs(Q), Math.abs(val))) {
      throw new ThermoError(`Inconsistent electrolysis inputs: ${estimates[0][0]} gives ${fmt(Q)} C but ${label} gives ${fmt(val)} C.`);
    }
  }
  const molesElectrons = Q / FARADAY;
  const molesSub = molesElectrons / n;
  if (Mv !== null) mass = molesSub * Mv;
  if (current !== null && current !== 0) timeS = Q / current;
  if (timeS !== null && timeS !== 0 && current === null) current = Q / timeS;
  const steps = [
    { rule: 'Charge passed', detail: current !== null && timeS !== null ? `Q = I t = ${fmt(Q)} C` : `Q = ${fmt(Q)} C` },
    { rule: 'Moles of electrons', detail: `n(e⁻) = Q/F = ${fmt(Q)}/96485.33212 = ${fmt(molesElectrons)} mol` },
    { rule: 'Moles of substance', detail: `n(substance) = n(e⁻)/${fmt(n)} = ${fmt(molesSub)} mol` },
  ];
  if (mass !== null) steps.push({ rule: 'Mass', detail: `m = n(substance) × M = ${fmt(molesSub)} × ${fmt(Mv)} = ${fmt(mass)} g` });
  if (timeS !== null) steps.push({ rule: 'Time', detail: `t = Q/I = ${fmt(Q)}/${fmt(current)} = ${fmt(timeS)} s (${fmt(timeS / 60)} min, ${fmt(timeS / 3600)} h)` });
  const summaryParts = [`Q = ${fmt(Q)} C`, `n(e⁻) = ${fmt(molesElectrons)} mol`, `n = ${fmt(molesSub)} mol`];
  if (mass !== null) summaryParts.push(`m = ${fmt(mass)} g`);
  if (timeS !== null) summaryParts.push(`t = ${fmt(timeS)} s`);
  return {
    ok: true, tool: 'faraday', n, charge_C: Q, moles_electrons: molesElectrons, moles_substance: molesSub,
    mass_g: mass, molarMass_g_per_mol: Mv, current_A: current, time_s: timeS,
    time_min: timeS !== null ? timeS / 60 : null, time_h: timeS !== null ? timeS / 3600 : null,
    steps, summary: summaryParts.join('; '),
  };
}

export function electrolysis(data = {}) {
  const res = faraday(data);
  res.tool = 'electrolysis';
  return res;
}

const api = {
  ThermoError, CONSTANTS, THERMO_DATA, parseFormula, parseReaction, balanceReaction, speciesData,
  equilibriumExpression, kpFromKc, kcFromKp, reactionQuotient, equilibriumDirection, solveICE, solveCoupledEquilibria,
  vanTHoff, reactionEnthalpy, reactionEntropy, reactionGibbs, gibbsFromDeltaHDeltaS,
  equilibriumConstantFromThermo, deltaGFromK, hessLaw, calorimetry, reactionCalorimetry,
  standardPotential, cellPotential, cellFromNotation, nernst, deltaGFromE, faraday, electrolysis,
  reactionLatex, normalizeChemInput, formulaSignature,
};
export default api;
