/**
 * Chemical formula and reaction-equation parsing.
 *
 * Notation follows mhchem where it matters:
 *   - Fe^2+, Fe^{2+} and plain Fe2+ (a single element symbol followed by a
 *     terminal sign) all mean the Fe(II) cation;
 *   - MnO4^-, SO4^2- and [Fe(CN)6]^3- carry an explicit caret charge;
 *   - plain NH4+ / OH- / MnO4- carry a unit charge, while a trailing
 *     digit+sign on a multi-element formula without a caret (SO42-) is read
 *     as a subscript followed by a unit charge — write SO4^2- for sulfate;
 *   - hydrates use a middle dot: CuSO4·5H2O (also CuSO4.5H2O);
 *   - state symbols (s), (l), (g), (aq), (cr), (am) are kept separately;
 *   - a leading number is the stoichiometric coefficient.
 *
 * Pure ES module: no dependencies beyond the shared reaction data.
 */
import { REACTION_DATA } from './reaction-data.js';

export const ELEMENTS = REACTION_DATA.elements;
export const ELEMENT_SET = new Set(ELEMENTS);
export const ELEMENT_NAMES = REACTION_DATA.element_names;

export class ChemError extends Error {
  constructor(message) {
    super(message);
    this.name = 'ChemError';
  }
}

export function isElementSymbol(sym) {
  return ELEMENT_SET.has(sym);
}

export function elementName(sym) {
  return ELEMENT_NAMES[sym] || sym;
}

export function atomicNumber(sym) {
  const i = ELEMENTS.indexOf(sym);
  return i >= 0 ? i + 1 : 0;
}

// ---------------------------------------------------------------------------
// Text normalisation
// ---------------------------------------------------------------------------
const SUP_MAP = { '⁰': '0', '¹': '1', '²': '2', '³': '3', '⁴': '4', '⁵': '5', '⁶': '6', '⁷': '7', '⁸': '8', '⁹': '9', '⁺': '+', '⁻': '-' };
const SUB_MAP = { '₀': '0', '₁': '1', '₂': '2', '₃': '3', '₄': '4', '₅': '5', '₆': '6', '₇': '7', '₈': '8', '₉': '9' };
const UNICODE_SUP = ['⁰', '¹', '²', '³', '⁴', '⁵', '⁶', '⁷', '⁸', '⁹'];
const UNICODE_SUB = ['₀', '₁', '₂', '₃', '₄', '₅', '₆', '₇', '₈', '₉'];

function unwrapMacrosOnce(s) {
  // Replace \ce{...}, \pu{...}, \mathrm{...}, \text{...}, \mathbf{...},
  // \mathit{...} and \operatorname{...} with the contents of their braces.
  const re = /\\(?:ce|pu|mathrm|text|mathbf|mathit|operatorname|textrm|textbf)\s*\{/g;
  let out = '';
  let last = 0;
  let m;
  while ((m = re.exec(s))) {
    const open = m.index + m[0].length - 1;
    let depth = 0;
    let i = open;
    for (; i < s.length; i++) {
      if (s[i] === '{') depth++;
      else if (s[i] === '}') { depth--; if (depth === 0) break; }
    }
    if (i >= s.length) break; // unbalanced: leave as-is
    out += s.slice(last, m.index) + s.slice(open + 1, i);
    last = i + 1;
    re.lastIndex = last;
  }
  return out + s.slice(last);
}

export function normalizeChemText(input) {
  let s = String(input ?? '').trim();
  if (!s) return '';
  // Strip inline-math delimiters.
  s = s.replace(/^\$+|\$+$/g, '').trim();
  // Unwrap LaTeX wrappers (iteratively for nested \ce{\mathrm{...}}).
  for (let k = 0; k < 8; k++) {
    const next = unwrapMacrosOnce(s);
    if (next === s) break;
    s = next;
  }
  // LaTeX commands and symbols.
  const repl = [
    [/\\rightleftharpoons|\\leftrightharpoons/g, '⇌'],
    [/\\longleftrightarrow/g, '↔'],
    [/\\longleftarrow/g, '←'],
    [/\\longrightarrow/g, '→'],
    [/\\leftrightarrow/g, '↔'],
    [/\\rightarrow/g, '→'],
    [/\\leftarrow/g, '←'],
    [/\\Leftrightarrow/g, '⇔'],
    [/\\Longleftrightarrow/g, '⟺'],
    [/\\Longrightarrow/g, '⟹'],
    [/\\Rightarrow/g, '⇒'],
    [/\\Leftarrow/g, '⇐'],
    [/\\to(?![A-Za-z])/g, '→'],
    [/\\gets(?![A-Za-z])/g, '←'],
    [/\\uparrow/g, '↑'],
    [/\\downarrow/g, '↓'],
    [/\\Delta/g, 'Δ'],
    [/\\delta/g, 'δ'],
    [/\\alpha/g, 'α'],
    [/\\beta/g, 'β'],
    [/\\gamma/g, 'γ'],
    [/\\degree/g, '°'],
    [/\\circ(?![A-Za-z])/g, '°'],
    [/\\pm/g, '±'],
    [/\\cdotp|\\cdot/g, '·'],
    [/\\cdots/g, '⋯'],
    [/\\ldots/g, '…'],
    [/\\qquad|\\quad/g, ' '],
    [/\\[,;:! ]/g, ' '],
    [/\\%/g, '%'],
  ];
  for (const [re, val] of repl) s = s.replace(re, val);
  // Unicode minus signs → ASCII hyphen-minus.
  s = s.replace(/[−–]/g, '-');
  // Unicode sub/superscripts → parseable ASCII.
  let out = '';
  for (let i = 0; i < s.length; i++) {
    const ch = s[i];
    if (ch in SUP_MAP) {
      let run = '';
      while (i < s.length && s[i] in SUP_MAP) { run += SUP_MAP[s[i]]; i++; }
      i--;
      out += '^' + run;
    } else if (ch in SUB_MAP) {
      while (i < s.length && s[i] in SUB_MAP) { out += SUB_MAP[s[i]]; i++; }
      i--;
    } else {
      out += ch;
    }
  }
  s = out;
  // Normalise hydrate separators.
  s = s.replace(/[⋅∙]/g, '·');
  s = s.replace(/\s+/g, ' ').trim();
  return s;
}

/** Convert a formula skeleton's digits and charge to Unicode scripts. */
export function toUnicodeFormula(formula) {
  let text = String(formula ?? '').trim();
  if (!text) return '';
  let state = '';
  const sm = text.match(/\s*\((s|l|g|aq|cr|am)\)\s*$/);
  if (sm) { state = `(${sm[1]})`; text = text.slice(0, sm.index).trim(); }
  let coeff = '';
  const cm = text.match(/^(\d+(?:\.\d+)?)\s*(?=[A-Z(\[\^])/);
  if (cm) { coeff = cm[1]; text = text.slice(cm[0].length); }
  let charge = '';
  const chm = extractCharge(text);
  if (chm.charge !== 0) {
    const sign = chm.charge > 0 ? '⁺' : '⁻';
    const mag = Math.abs(chm.charge);
    charge = (mag === 1 ? '' : [...String(mag)].map(d => UNICODE_SUP[+d]).join('')) + sign;
    text = chm.skeleton;
  }
  let body = '';
  for (const ch of text) {
    if (ch >= '0' && ch <= '9') body += UNICODE_SUB[+ch];
    else body += ch;
  }
  return coeff + body + charge + state;
}

/** Render a canonical formula for mhchem (unit charges without a caret). */
export function toMhchemFormula(formula) {
  let text = String(formula ?? '').trim();
  if (!text) return '';
  let state = '';
  const sm = text.match(/\s*\((s|l|g|aq|cr|am)\)\s*$/);
  if (sm) { state = `(${sm[1]})`; text = text.slice(0, sm.index).trim(); }
  let coeff = '';
  const cm = text.match(/^(\d+(?:\.\d+)?)\s*(?=[A-Z(\[\^])/);
  if (cm) { coeff = cm[1]; text = text.slice(cm[0].length); }
  const chm = extractCharge(text);
  let body = chm.skeleton;
  let suffix = '';
  if (chm.charge !== 0) {
    const sign = chm.charge > 0 ? '+' : '-';
    const mag = Math.abs(chm.charge);
    suffix = mag === 1 ? sign : `^${mag}${sign}`;
  }
  return coeff + body + suffix + state;
}

// ---------------------------------------------------------------------------
// Formula parsing
// ---------------------------------------------------------------------------
function readNumberAt(s, i) {
  let j = i;
  while (j < s.length && s[j] >= '0' && s[j] <= '9') j++;
  if (j === i) return null;
  return { value: parseInt(s.slice(i, j), 10), end: j };
}

/**
 * Split a terminal charge from a formula skeleton.
 * Returns { skeleton, charge }.
 */
export function extractCharge(text) {
  let t = String(text ?? '').trim();
  if (!t) return { skeleton: '', charge: 0 };
  // 1) Explicit caret form: Fe^2+, Fe^{2+}, MnO4^-, [Fe(CN)6]^3-, e^-
  let m = t.match(/\^(?:\{(\d*)([+-])\}|(\d*)([+-]))$/);
  if (m) {
    const digits = m[1] !== undefined ? m[1] : m[3];
    const sign = m[2] !== undefined ? m[2] : m[4];
    const mag = digits ? parseInt(digits, 10) : 1;
    return { skeleton: t.slice(0, m.index).trim(), charge: sign === '+' ? mag : -mag };
  }
  // 2) Group followed by digits and a sign: [Fe(CN)6]3-, (SO4)2-
  m = t.match(/^(.+[)\]])(\d*)([+-])$/);
  if (m && /^[A-Z(\[]/.test(t)) {
    const mag = m[2] ? parseInt(m[2], 10) : 1;
    return { skeleton: m[1].trim(), charge: m[3] === '+' ? mag : -mag };
  }
  // 3) Single element symbol with optional magnitude: Fe2+, Ca2+, O2-, H+
  m = t.match(/^([A-Z][a-z]?)(\d*)([+-])$/);
  if (m && ELEMENT_SET.has(m[1])) {
    const mag = m[2] ? parseInt(m[2], 10) : 1;
    return { skeleton: m[1], charge: m[3] === '+' ? mag : -mag };
  }
  // 4) Trailing unit sign on a multi-element species: NH4+, OH-, MnO4-
  m = t.match(/^(.+?)([+-])$/);
  if (m && !/[+\-]$/.test(m[1].replace(/\^.*$/, ''))) {
    // Guard: a caret form that failed above should not silently become unit charge.
    if (!m[1].includes('^') && !/[+-]$/.test(m[1])) {
      return { skeleton: m[1].trim(), charge: m[2] === '+' ? 1 : -1 };
    }
  }
  return { skeleton: t, charge: 0 };
}

export function chargeSuffix(charge) {
  if (!charge) return '';
  const sign = charge > 0 ? '+' : '-';
  const mag = Math.abs(charge);
  return mag === 1 ? `^${sign}` : `^${mag}${sign}`;
}

function parseSkeletonSequence(s) {
  const elements = {};
  let i = 0;
  const add = (sym, count) => {
    elements[sym] = (elements[sym] || 0) + count;
  };
  while (i < s.length) {
    const ch = s[i];
    if (ch === ' ') { i++; continue; }
    if (ch === '(' || ch === '[') {
      const close = ch === '(' ? ')' : ']';
      let depth = 0;
      let j = i;
      for (; j < s.length; j++) {
        if (s[j] === ch) depth++;
        else if (s[j] === close) { depth--; if (depth === 0) break; }
      }
      if (j >= s.length) throw new ChemError(`Unclosed '${ch}' in formula "${s}"`);
      const inner = s.slice(i + 1, j);
      if (!inner.trim()) throw new ChemError(`Empty group in formula "${s}"`);
      const innerEls = parseSkeletonSequence(inner);
      i = j + 1;
      const num = readNumberAt(s, i);
      const mult = num ? num.value : 1;
      if (num) i = num.end;
      for (const [el, cnt] of Object.entries(innerEls)) add(el, cnt * mult);
      continue;
    }
    if (ch === '{' || ch === '}' || ch === '^' || ch === '_') {
      throw new ChemError(`Unexpected '${ch}' in formula "${s}"`);
    }
    if (ch >= 'A' && ch <= 'Z') {
      let sym = ch;
      if (i + 1 < s.length && s[i + 1] >= 'a' && s[i + 1] <= 'z') {
        const two = s.slice(i, i + 2);
        if (ELEMENT_SET.has(two)) sym = two;
      }
      if (!ELEMENT_SET.has(sym)) throw new ChemError(`Unknown element symbol '${sym}' in "${s}"`);
      i += sym.length;
      const num = readNumberAt(s, i);
      const count = num ? num.value : 1;
      if (num) i = num.end;
      if (count <= 0) throw new ChemError(`Invalid subscript in "${s}"`);
      add(sym, count);
      continue;
    }
    if (ch >= 'a' && ch <= 'z') {
      throw new ChemError(`Unknown element symbol starting with '${ch}' in "${s}"`);
    }
    throw new ChemError(`Unexpected character '${ch}' in formula "${s}"`);
  }
  return elements;
}

function parseSkeleton(skeleton) {
  // Isotope prefixes: ^{238}U, ^238U, ^{238}_{92}U
  let s = skeleton.trim();
  const iso = s.match(/^\^(?:\{(\d+)\}|(\d+))(?:_(?:\{(\d+)\}|(\d+)))?\s*([A-Z][a-z]?)/);
  if (iso) {
    const sym = iso[5];
    if (!ELEMENT_SET.has(sym)) throw new ChemError(`Unknown isotope element '${sym}'`);
    // Mass/atomic numbers do not change the element count.
    s = sym + s.slice(iso[0].length);
  }
  // Hydrate components separated by middle dots.
  const parts = s.split('·').map(p => p.trim()).filter(Boolean);
  if (!parts.length) throw new ChemError('Empty formula');
  const elements = {};
  for (let part of parts) {
    let mult = 1;
    const mm = part.match(/^(\d+)(?=[A-Z(\[])/);
    if (mm) { mult = parseInt(mm[1], 10); part = part.slice(mm[0].length); }
    if (!part) throw new ChemError(`Missing formula after hydrate multiplier in "${skeleton}"`);
    const els = parseSkeletonSequence(part);
    for (const [el, cnt] of Object.entries(els)) {
      elements[el] = (elements[el] || 0) + cnt * mult;
    }
  }
  return elements;
}

/**
 * Parse one chemical species.
 * Returns { raw, formula, skeleton, elements, charge, phases, coefficient, is_electron }.
 */
export function parseFormula(input) {
  const raw = String(input ?? '').trim();
  if (!raw) throw new ChemError('Empty formula');
  let text = normalizeChemText(raw);
  if (!text) throw new ChemError('Empty formula');

  const phases = [];
  for (;;) {
    const sm = text.match(/\s*\(\s*(s|l|g|aq|cr|am)\s*\)\s*$/);
    if (!sm) break;
    phases.unshift(sm[1]);
    text = text.slice(0, sm.index).trim();
  }
  if (!text) throw new ChemError(`Formula "${raw}" has no chemical content`);

  let coefficient = null;
  const cm = text.match(/^(\d+(?:\.\d+)?)\s*(?=[A-Z(\[\^])/);
  if (cm) {
    coefficient = Number(cm[1]);
    if (!(coefficient > 0)) throw new ChemError(`Invalid coefficient in "${raw}"`);
    text = text.slice(cm[0].length).trim();
  }

  // Hydrate dots written as a period: CuSO4.5H2O → CuSO4·5H2O.
  text = text.replace(/([A-Za-z0-9)\]])\s*\.\s*(?=\d*[A-Z(\[])/g, '$1·');

  const { skeleton, charge } = extractCharge(text);
  if (!skeleton) throw new ChemError(`Missing formula before charge in "${raw}"`);

  if (skeleton === 'e') {
    if (!charge) throw new ChemError(`Electron must carry a charge: "${raw}"`);
    const formula = 'e' + chargeSuffix(charge);
    return { raw, formula, skeleton: 'e', elements: {}, charge, phases, coefficient, is_electron: true };
  }
  // Molecular tokens that are not elements.
  if (skeleton === 'hν' || skeleton === 'hv') {
    return { raw, formula: 'hν', skeleton: 'hν', elements: {}, charge: 0, phases, coefficient, is_electron: false, is_photon: true };
  }

  const elements = parseSkeleton(skeleton);
  if (!Object.keys(elements).length) throw new ChemError(`No elements found in "${raw}"`);
  const formula = skeleton + chargeSuffix(charge);
  return { raw, formula, skeleton, elements, charge, phases, coefficient, is_electron: false };
}

export function tryParseFormula(input) {
  try {
    return parseFormula(input);
  } catch (err) {
    return { ok: false, error: err.message, raw: String(input ?? '') };
  }
}

export function formulaState(formula) {
  const p = parseFormula(formula);
  return p.phases[0] || null;
}

export function withState(formula, state) {
  if (!state) return formula;
  const bare = String(formula).replace(/\s*\((s|l|g|aq|cr|am)\)\s*$/, '');
  return `${bare}(${state})`;
}

// ---------------------------------------------------------------------------
// Formula keys and ionic formula assembly
// ---------------------------------------------------------------------------
/** Hill-order composition key, e.g. H2O → H2O, CH3COOH → C2H4O2. */
export function hillKey(elements, charge = 0) {
  const syms = Object.keys(elements).filter(k => elements[k]);
  const hasC = syms.includes('C');
  syms.sort((a, b) => {
    if (hasC) {
      if (a === 'C') return -1;
      if (b === 'C') return 1;
      if (a === 'H') return -1;
      if (b === 'H') return 1;
    }
    return a < b ? -1 : a > b ? 1 : 0;
  });
  let out = '';
  for (const s of syms) out += s + (elements[s] === 1 ? '' : String(elements[s]));
  if (charge) out += `|${charge > 0 ? '+' : ''}${charge}`;
  return out;
}

export function formulaKey(formula) {
  const p = typeof formula === 'string' ? parseFormula(formula) : formula;
  return hillKey(p.elements, p.charge);
}

export function parseEquation(input) {
  const raw = String(input ?? '').trim();
  let text = normalizeChemText(raw);
  if (!text) throw new ChemError('Empty equation');

  const arrowRe = /(<=>|<==>|<-->|<->|<--|-->|<=|=>|->|<-|⇌|⇄|↔|⟷|→|←|⟹|⟺|⇒|⇐)/;
  const m = arrowRe.exec(text);
  let leftText = text;
  let rightText = '';
  let arrowRaw = null;
  let above = null;
  let below = null;
  let arrowEnd = 0;
  if (m) {
    leftText = text.slice(0, m.index);
    arrowRaw = m[0];
    arrowEnd = m.index + m[0].length;
    // Optional condition brackets directly after the arrow.
    let k = arrowEnd;
    const readBracket = () => {
      while (k < text.length && /\s/.test(text[k])) k++;
      if (text[k] !== '[') return null;
      let depth = 0;
      let j = k;
      for (; j < text.length; j++) {
        if (text[j] === '[') depth++;
        else if (text[j] === ']') { depth--; if (depth === 0) break; }
      }
      if (j >= text.length) return null;
      const val = text.slice(k + 1, j);
      k = j + 1;
      return val;
    };
    above = readBracket();
    if (above !== null) below = readBracket();
    rightText = text.slice(k);
  } else {
    // Allow trailing condition words in parentheses, e.g. "CaCO3 (heat)".
    const cm = leftText.match(/\s*\((heat|Δ|delta|electrolysis|electric current|catalyst|conc|concentrated|dilute|steam|hot|cold|light|hy|hν|ignition|excess|limited|incomplete|acidic|basic|alkaline)(?:\s*[,;]\s*([^()]*))?\)\s*$/i);
    if (cm) {
      above = cm[0].trim().replace(/^\(|\)$/g, '');
      leftText = leftText.slice(0, cm.index);
    }
  }

  const reactants = splitSpeciesList(leftText).map(parseFormula);
  const products = splitSpeciesList(rightText).map(parseFormula);

  let arrow = '→';
  let arrowKind = 'rightarrow';
  if (arrowRaw) {
    if (/^(<=>|<==>|⇌|⇄)$/.test(arrowRaw)) { arrow = '⇌'; arrowKind = 'equilibrium'; }
    else if (/^(<->|↔|⟷|<=)$/.test(arrowRaw)) { arrow = '↔'; arrowKind = 'leftrightarrow'; }
    else if (/^(<-|<--|←|⇐)$/.test(arrowRaw)) { arrow = '←'; arrowKind = 'leftarrow'; }
    else { arrow = '→'; arrowKind = 'rightarrow'; }
  }
  const conditions = parseConditions(above, below);
  return {
    raw, left: leftText.trim(), right: rightText.trim(),
    reactants, products,
    hasArrow: !!arrowRaw,
    arrow, arrow_kind: arrowKind,
    arrow_raw: arrowRaw,
    above, below,
    conditions,
  };
}

/** Split a side of a reaction on '+' separators, respecting charges and brackets. */
export function splitSpeciesList(side) {
  const s = String(side ?? '').trim();
  if (!s) return [];
  const parts = [];
  let cur = '';
  let depth = 0;
  for (let i = 0; i < s.length; i++) {
    const ch = s[i];
    if (ch === '(' || ch === '[' || ch === '{') depth++;
    else if (ch === ')' || ch === ']' || ch === '}') depth = Math.max(0, depth - 1);
    if (ch === '+' && depth === 0) {
      const prev = s[i - 1] ?? '';
      const next = s[i + 1] ?? '';
      const startsSpecies = /[A-Z0-9(\[]/.test(next);
      const prevIsSpace = /\s/.test(prev);
      const nextIsSpace = /\s/.test(next);
      const isCharge = prev === '^' || prev === '{' || prev === '_';
      const separator = !isCharge && (
        (prevIsSpace && (nextIsSpace || startsSpecies)) ||
        (!prevIsSpace && !nextIsSpace && startsSpecies && prev !== '^')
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

const CONDITION_PATTERNS = [
  ['heat', /(?:^|[^a-z])(?:Δ|delta|heat|heating|hot|reflux)(?:[^a-z]|$)/i],
  ['hot', /(?:^|[^a-z])(?:hot|high temperature|high temp|strong heat)(?:[^a-z]|$)/i],
  ['cold', /(?:^|[^a-z])(?:cold|ice|ice-cold|0\s*°?c)(?:[^a-z]|$)/i],
  ['electrolysis', /(?:^|[^a-z])(?:electrolysis|electrolytic|electric current|electro)(?:[^a-z]|$)/i],
  ['light', /(?:^|[^a-z])(?:light|hv|hν|sunlight|uv)(?:[^a-z]|$)/i],
  ['ignition', /(?:^|[^a-z])(?:ignition|ignite|burn|burning|combustion|flame)(?:[^a-z]|$)/i],
  ['concentrated', /(?:^|[^a-z])(?:conc\.?|concentrated)(?:[^a-z]|$)/i],
  ['dilute', /(?:^|[^a-z])(?:dil\.?|dilute)(?:[^a-z]|$)/i],
  ['steam', /(?:^|[^a-z])(?:steam|h2o\s*\(g\))(?:[^a-z]|$)/i],
  ['excess', /(?:^|[^a-z])(?:excess|excess of)(?:[^a-z]|$)/i],
  ['limited', /(?:^|[^a-z])(?:limited|incomplete|insufficient|deficient)(?:[^a-z]|$)/i],
  ['acidic', /(?:^|[^a-z])(?:acidic|acid|h\+)(?:[^a-z]|$)/i],
  ['basic', /(?:^|[^a-z])(?:basic|alkaline|base|oh-)(?:[^a-z]|$)/i],
  ['high_pressure', /(?:^|[^a-z])(?:high pressure|high p|pressure|\d+\s*atm)(?:[^a-z]|$)/i],
  ['electric_arc', /(?:^|[^a-z])(?:electric arc|arc|electric discharge|spark)(?:[^a-z]|$)/i],
];

export function emptyConditions() {
  return {
    heat: false, hot: false, cold: false, electrolysis: false, light: false,
    ignition: false, concentrated: false, dilute: false, steam: false,
    excess: false, limited: false, acidic: false, basic: false,
    high_pressure: false, electric_arc: false,
    catalyst: null, raw: [], text: '',
  };
}

export function parseConditions(above, below, options = {}) {
  const c = emptyConditions();
  const tokens = [];
  for (const part of [above, below]) {
    if (part == null) continue;
    const t = normalizeChemText(String(part)).trim();
    if (!t) continue;
    tokens.push(t);
    for (const [key, re] of CONDITION_PATTERNS) {
      if (re.test(t)) c[key] = true;
    }
    // Catalyst names: explicit "catalyst" word or a recognised catalyst formula.
    const cat = t.match(/\b(MnO2|V2O5|Pt|Pd|Ni|Fe|AlCl3|H2SO4|ZnCl2|Cu|Cr2O3|TiO2|Rh|Pd\/C|catalyst)\b/i);
    if (cat) c.catalyst = cat[1];
  }
  const opts = options || {};
  for (const key of Object.keys(emptyConditions())) {
    if (key === 'catalyst' || key === 'raw' || key === 'text') continue;
    if (opts[key]) c[key] = true;
  }
  if (opts.catalyst && !c.catalyst) c.catalyst = String(opts.catalyst);
  if (opts.conditions && typeof opts.conditions === 'object') {
    const extra = parseConditions(String(opts.conditions), null, {});
    for (const key of Object.keys(c)) {
      if (key === 'catalyst' || key === 'raw' || key === 'text') continue;
      if (extra[key]) c[key] = true;
    }
    if (extra.catalyst && !c.catalyst) c.catalyst = extra.catalyst;
    if (String(opts.conditions).trim()) tokens.push(String(opts.conditions).trim());
  }
  c.raw = tokens;
  c.text = tokens.join('; ');
  return c;
}

export function describeConditions(c) {
  if (!c) return '';
  const labels = [];
  if (c.heat) labels.push('heat');
  if (c.hot) labels.push('hot');
  if (c.cold) labels.push('cold');
  if (c.electrolysis) labels.push('electrolysis');
  if (c.light) labels.push('light');
  if (c.ignition) labels.push('ignition');
  if (c.concentrated) labels.push('concentrated');
  if (c.dilute) labels.push('dilute');
  if (c.steam) labels.push('steam');
  if (c.excess) labels.push('excess');
  if (c.limited) labels.push('limited');
  if (c.acidic) labels.push('acidic');
  if (c.basic) labels.push('basic');
  if (c.high_pressure) labels.push('high pressure');
  if (c.electric_arc) labels.push('electric arc');
  if (c.catalyst) labels.push(`catalyst: ${c.catalyst}`);
  if (!labels.length && c.text) return c.text;
  return labels.join(', ');
}

export default {
  ChemError, ELEMENTS, ELEMENT_SET, ELEMENT_NAMES,
  parseFormula, tryParseFormula, parseEquation, splitSpeciesList,
  normalizeChemText, extractCharge, chargeSuffix, hillKey, formulaKey,
  formulaState, withState, toUnicodeFormula, toMhchemFormula,
  parseConditions, emptyConditions, describeConditions,
  isElementSymbol, elementName, atomicNumber,
};
