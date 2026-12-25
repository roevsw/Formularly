/**
 * Chemical formula parser, molar mass and percent composition.
 *
 * The parser accepts ordinary formula notation as typed in a textbook:
 *
 *   H2O, Ca(OH)2, Al2(SO4)3, K4[Fe(CN)6], CuSO4·5H2O, CuSO4.5H2O,
 *   Fe2+, Fe^2+, Fe^{2+}, MnO4^-, SO4^{2-}, [Fe(CN)6]3-,
 *   ^{238}_{92}U, ^238U, [238U], D2O, H₂O, SO₄²⁻, \ce{MnO4^-}
 *
 * Plain notation follows the same convention as the editor's chemistry
 * parser: a terminal sign after the first atom's count is a charge magnitude
 * (Fe2+ is Fe²⁺), while a terminal sign after later atoms is a unit charge
 * (NH4+ is NH₄⁺). Use the caret form (Fe^2+, O2^-) when there is any doubt.
 */

import {
  ATOMIC_WEIGHTS, ELECTRON_MASS, MOLAR_MASS_SIG_FIGS, isElementSymbol,
} from './atomic-weights.js';
import { formatPercent, formatSignificant } from './format.js';
import { FormulaError } from './errors.js';

const STATE_ALIASES = Object.freeze({
  s: 's', solid: 's',
  l: 'l', liquid: 'l',
  g: 'g', gas: 'g',
  aq: 'aq', aqueous: 'aq',
  cr: 'cr', am: 'am',
});

const SUBSCRIPT_MAP = new Map([
  ['₀', '0'], ['₁', '1'], ['₂', '2'], ['₃', '3'], ['₄', '4'],
  ['₅', '5'], ['₆', '6'], ['₇', '7'], ['₈', '8'], ['₉', '9'],
  ['₊', '+'], ['₋', '-'],
]);

const SUPERSCRIPT_MAP = new Map([
  ['⁰', '0'], ['¹', '1'], ['²', '2'], ['³', '3'], ['⁴', '4'],
  ['⁵', '5'], ['⁶', '6'], ['⁷', '7'], ['⁸', '8'], ['⁹', '9'],
  ['⁺', '+'], ['⁻', '-'],
]);

const UNICODE_MAP = new Map([
  ['−', '-'], ['–', '-'], ['—', '-'],
  ['⋅', '·'], ['∙', '·'], ['•', '·'], ['*', '·'],
]);

export function normalizeUnicode(text) {
  // Superscript runs are charges: Fe²⁺ -> Fe^2+, SO₄²⁻ -> SO4^2-.
  let out = text.replace(/[⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻]+/g, (run) => {
    let ascii = '';
    for (const ch of run) ascii += SUPERSCRIPT_MAP.get(ch) ?? ch;
    return `^${ascii}`;
  }).replace(/\^\^+/g, '^');
  let result = '';
  for (const ch of out) result += SUBSCRIPT_MAP.get(ch) ?? UNICODE_MAP.get(ch) ?? ch;
  return result;
}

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
  throw new FormulaError(`Unclosed \\${command} wrapper.`);
}

export function unwrapLatexMacros(text) {
  const names = ['mathrm', 'text', 'mathbf', 'mathit', 'operatorname', 'ce', 'pu'];
  let s = text;
  for (let pass = 0; pass < 20; pass++) {
    let changed = false;
    for (const name of names) {
      const re = new RegExp(`\\\\${name}\\s*\\{`);
      const m = re.exec(s);
      if (!m) continue;
      const openIndex = m.index + m[0].length - 1;
      let depth = 0;
      let close = -1;
      for (let i = openIndex; i < s.length; i++) {
        if (s[i] === '{') depth++;
        else if (s[i] === '}') {
          depth--;
          if (depth === 0) { close = i; break; }
        }
      }
      if (close < 0) throw new FormulaError(`Unclosed \\${name} wrapper.`);
      s = s.slice(0, m.index) + s.slice(openIndex + 1, close) + s.slice(close + 1);
      changed = true;
    }
    if (!changed) break;
  }
  return s;
}

export function normalizeFormulaInput(input) {
  let s = String(input ?? '').trim();
  if (!s) throw new FormulaError('Empty formula.');
  s = s.replace(/^\$\$?([\s\S]*?)\$\$?$/, '$1').trim();
  s = stripBalancedWrapper(s, 'ce');
  s = stripBalancedWrapper(s, 'pu');
  s = s.replace(/\\left|\\right/g, '');
  s = s.replace(/\\cdot|\\times/g, '·');
  s = s.replace(/\\[,;:! ]/g, ' ');
  s = unwrapLatexMacros(s);
  s = normalizeUnicode(s);
  s = s.replace(/\s+/g, ' ').trim();
  return s;
}

function formulaKey(elements, charge = 0, electrons = 0) {
  const body = Object.keys(elements)
    .filter(sym => elements[sym])
    .sort()
    .map(sym => `${sym}${elements[sym]}`)
    .join('');
  const e = electrons ? `e${electrons}` : '';
  return `${body}${e}^${charge}`;
}

export function formulaKeyOf(formulaOrParsed) {
  if (formulaOrParsed && typeof formulaOrParsed === 'object' && formulaOrParsed.key) return formulaOrParsed.key;
  const parsed = typeof formulaOrParsed === 'string' ? parseFormula(formulaOrParsed) : formulaOrParsed;
  return formulaKey(parsed.elements, parsed.charge, parsed.electrons || 0);
}

function parseSequence(s, start, end, raw) {
  const atoms = [];
  let charge = 0;
  let electrons = 0;
  let i = start;

  const seenAny = () => atoms.length > 0 || electrons > 0;

  const addAtom = (symbol, massNumber, count) => {
    if (!Number.isInteger(count) || count <= 0) {
      throw new FormulaError(`Invalid atom count ${count} for ${symbol} in "${raw}".`);
    }
    atoms.push({ symbol, massNumber: massNumber ?? null, count });
  };

  const readDigits = () => {
    const begin = i;
    while (i < end && s[i] >= '0' && s[i] <= '9') i++;
    if (i === begin) return null;
    return parseInt(s.slice(begin, i), 10);
  };

  const readSubscript = () => {
    // A LaTeX-style subscript count such as H_2O or H_{12}O.
    let j = i + 1;
    if (j < end && s[j] === '{') {
      const close = s.indexOf('}', j + 1);
      if (close < 0 || close >= end) throw new FormulaError(`Unclosed subscript brace in "${raw}".`);
      const digits = s.slice(j + 1, close);
      if (!/^\d+$/.test(digits)) throw new FormulaError(`Invalid subscript "_{${digits}}" in "${raw}".`);
      i = close + 1;
      return parseInt(digits, 10);
    }
    const begin = j;
    while (j < end && s[j] >= '0' && s[j] <= '9') j++;
    if (j === begin) return null;
    const value = parseInt(s.slice(begin, j), 10);
    i = j;
    return value;
  };

  const readChargeAt = (pos) => {
    if (s[pos] !== '^') return null;
    const rest = s.slice(pos + 1, end);
    let m = rest.match(/^\{?\s*(\d*)\s*([+\-])\s*\}?/);
    let magnitude;
    let sign;
    if (m) {
      magnitude = m[1] ? parseInt(m[1], 10) : 1;
      sign = m[2] === '+' ? 1 : -1;
    } else {
      m = rest.match(/^\{?\s*([+\-])\s*(\d*)\s*\}?/);
      if (!m) return null;
      sign = m[1] === '+' ? 1 : -1;
      magnitude = m[2] ? parseInt(m[2], 10) : 1;
    }
    if (!magnitude) magnitude = 1;
    return { charge: sign * magnitude, next: pos + 1 + m[0].length };
  };

  const isTerminal = (pos) => pos >= end || /[\s,;)\].·]/.test(s[pos]);

  const parseTail = () => {
    // i points just after an element symbol (or isotope-labelled symbol).
    let count = null;
    if (i < end && s[i] >= '0' && s[i] <= '9') count = readDigits();
    else if (i < end && s[i] === '_') count = readSubscript();

    if (i < end && s[i] === '^') {
      const c = readChargeAt(i);
      if (!c) throw new FormulaError(`Invalid charge notation at position ${i + 1} in "${raw}".`);
      i = c.next;
      return { count: count ?? 1, charge: c.charge };
    }

    if (i < end && (s[i] === '+' || s[i] === '-') && isTerminal(i + 1)) {
      const sign = s[i] === '+' ? 1 : -1;
      i++;
      if (count !== null && !seenAny()) {
        // Fe2+, Ca2+: leading atom count is the charge magnitude.
        return { count: 1, charge: sign * count };
      }
      // NH4+, H3O+: trailing sign is a unit charge; earlier digits stay subscripts.
      return { count: count ?? 1, charge: sign };
    }

    return { count: count ?? 1, charge: 0 };
  };

  while (i < end) {
    const ch = s[i];

    if (ch === ' ') { i++; continue; }

    // Hydrate dot: CuSO4·5H2O; the optional number multiplies the next component.
    if (ch === '·' || ch === '.') {
      let j = i + 1;
      while (j < end && s[j] === ' ') j++;
      let mult = 1;
      const digitStart = j;
      while (j < end && s[j] >= '0' && s[j] <= '9') j++;
      if (j > digitStart) mult = parseInt(s.slice(digitStart, j), 10) || 1;
      let k = j;
      let round = 0;
      let square = 0;
      while (k < end) {
        const c = s[k];
        if (c === '(') round++;
        else if (c === ')') round = Math.max(0, round - 1);
        else if (c === '[') square++;
        else if (c === ']') square = Math.max(0, square - 1);
        else if (round === 0 && square === 0 && (c === '·' || c === '.')) break;
        k++;
      }
      const component = s.slice(j, k);
      if (!component.trim()) throw new FormulaError(`Missing formula after hydrate dot in "${raw}".`);
      const sub = parseSequence(component, 0, component.length, raw);
      for (const a of sub.atoms) addAtom(a.symbol, a.massNumber, a.count * mult);
      charge += sub.charge * mult;
      electrons += sub.electrons * mult;
      i = k;
      continue;
    }

    // Groups (...) and [...]
    if (ch === '(' || ch === '[') {
      // Shorthand isotope [238U].
      if (ch === '[') {
        const m = s.slice(i, end).match(/^\[(\d+)([A-Z][a-z]?)\]/);
        if (m && isElementSymbol(m[2])) {
          const massNumber = parseInt(m[1], 10);
          i += m[0].length;
          const tail = parseTail();
          addAtom(m[2], massNumber, tail.count);
          charge += tail.charge;
          continue;
        }
      }
      const close = ch === '(' ? ')' : ']';
      let depth = 0;
      let j = i;
      for (; j < end; j++) {
        if (s[j] === ch) depth++;
        else if (s[j] === close) {
          depth--;
          if (depth === 0) break;
        }
      }
      if (j >= end) throw new FormulaError(`Unclosed "${ch}" in "${raw}".`);
      const inner = s.slice(i + 1, j);
      if (!inner.trim()) throw new FormulaError(`Empty group "${ch}${close}" in "${raw}".`);
      i = j + 1;
      let n = null;
      if (i < end && s[i] >= '0' && s[i] <= '9') n = readDigits();
      else if (i < end && s[i] === '_') n = readSubscript();

      let chargeHere = null;
      if (i < end && s[i] === '^') {
        const c = readChargeAt(i);
        if (!c) throw new FormulaError(`Invalid charge notation at position ${i + 1} in "${raw}".`);
        chargeHere = c.charge;
        i = c.next;
      }

      let mult = n ?? 1;
      let groupCharge = 0;
      if (chargeHere !== null) {
        groupCharge = chargeHere;
      } else if (i < end && (s[i] === '+' || s[i] === '-') && isTerminal(i + 1)) {
        const sign = s[i] === '+' ? 1 : -1;
        i++;
        if (n !== null) {
          // [Fe(CN)6]3-: the number before a terminal sign is the charge magnitude.
          groupCharge = sign * n;
          mult = 1;
        } else {
          groupCharge = sign;
        }
      }

      const sub = parseSequence(inner, 0, inner.length, raw);
      for (const a of sub.atoms) addAtom(a.symbol, a.massNumber, a.count * mult);
      charge += sub.charge * mult + groupCharge;
      electrons += sub.electrons * mult;
      continue;
    }

    // Isotope prefix ^{238}_{92}U or ^238U.
    if (ch === '^') {
      const m = s.slice(i, end).match(/^\^\{?(\d+)\}?(?:_\{?(\d+)\}?)?\s*([A-Z][a-z]?)/);
      if (m && isElementSymbol(m[3])) {
        const massNumber = parseInt(m[1], 10);
        i += m[0].length;
        const tail = parseTail();
        addAtom(m[3], massNumber, tail.count);
        charge += tail.charge;
        continue;
      }
      const c = readChargeAt(i);
      if (c) { charge += c.charge; i = c.next; continue; }
      throw new FormulaError(`Invalid "^" notation at position ${i + 1} in "${raw}".`);
    }

    // Electrons e-, e+ or e^-.
    if (ch === 'e') {
      if (s[i + 1] === '-') { electrons++; charge--; i += 2; continue; }
      if (s[i + 1] === '+') { electrons++; charge++; i += 2; continue; }
      if (s[i + 1] === '^') {
        const c = readChargeAt(i + 1);
        if (c && Math.abs(c.charge) === 1) {
          electrons++;
          charge += c.charge;
          i = c.next;
          continue;
        }
      }
      throw new FormulaError(`Unknown element symbol "e" at position ${i + 1} in "${raw}".`);
    }

    // Deuterium and tritium are written D and T (unless part of Db, Dy, Ds, Ta, Tb, ...).
    if (ch === 'D' || ch === 'T') {
      const two = i + 1 < end && s[i + 1] >= 'a' && s[i + 1] <= 'z' ? ch + s[i + 1] : null;
      if (!two) {
        const massNumber = ch === 'D' ? 2 : 3;
        i++;
        const tail = parseTail();
        addAtom('H', massNumber, tail.count);
        charge += tail.charge;
        continue;
      }
      if (!isElementSymbol(two)) {
        throw new FormulaError(`Unknown element symbol "${two}" at position ${i + 1} in "${raw}".`);
      }
      // Fall through to the ordinary element branch for Db, Dy, Ds, Ta, Tb, ...
    }

    if (ch >= 'A' && ch <= 'Z') {
      let symbol = ch;
      let next = i + 1;
      if (next < end && s[next] >= 'a' && s[next] <= 'z') {
        const two = ch + s[next];
        if (isElementSymbol(two)) { symbol = two; next++; }
        else throw new FormulaError(`Unknown element symbol "${two}" at position ${i + 1} in "${raw}".`);
      } else if (!isElementSymbol(ch)) {
        throw new FormulaError(`Unknown element symbol "${ch}" at position ${i + 1} in "${raw}".`);
      }
      i = next;
      const tail = parseTail();
      addAtom(symbol, null, tail.count);
      charge += tail.charge;
      continue;
    }

    // Standalone trailing charge digits, e.g. SO42- written without a caret.
    if (ch >= '0' && ch <= '9') {
      const n = readDigits();
      if (i < end && (s[i] === '+' || s[i] === '-')) {
        const sign = s[i] === '+' ? 1 : -1;
        charge += sign * n;
        i++;
        continue;
      }
      throw new FormulaError(`Unexpected number "${n}" at position ${i} in "${raw}".`);
    }

    throw new FormulaError(`Unexpected character "${ch}" at position ${i + 1} in "${raw}".`);
  }

  return { atoms, charge, electrons };
}

export function parseFormula(input, options = {}) {
  const raw = String(input ?? '').trim();
  let s = normalizeFormulaInput(input);

  let state = null;
  s = s.replace(/\((s|l|g|aq|cr|am|solid|liquid|gas|aqueous)\)/g, (m, p1) => {
    state = STATE_ALIASES[p1] ?? p1;
    return ' ';
  }).trim();

  let coefficient = 1;
  const cm = s.match(/^(\d+(?:\.\d+)?)\s*(.*)$/s);
  if (cm) {
    const rest = cm[2].trim();
    if (rest && (/^[A-Z\[\(^]/.test(rest) || /^(?:D|T|e)(?![a-z])/.test(rest))) {
      coefficient = Number(cm[1]);
      if (!(coefficient > 0)) throw new FormulaError(`Coefficient must be positive in "${raw}".`);
      s = rest;
    }
  }
  if (!s) throw new FormulaError(`Empty formula "${raw}".`);

  const parsed = parseSequence(s, 0, s.length, raw);
  if (!parsed.atoms.length && parsed.electrons === 0) {
    throw new FormulaError(`No atoms found in formula "${raw}".`);
  }

  const elements = {};
  for (const a of parsed.atoms) elements[a.symbol] = (elements[a.symbol] || 0) + a.count;
  const atomCount = parsed.atoms.reduce((sum, a) => sum + a.count, 0);

  const isoMap = new Map();
  for (const a of parsed.atoms) {
    if (a.massNumber != null) {
      const k = `${a.symbol}-${a.massNumber}`;
      isoMap.set(k, (isoMap.get(k) || 0) + a.count);
    }
  }
  const isotopes = [...isoMap.entries()].map(([k, count]) => {
    const [symbol, mass] = k.split('-');
    return { symbol, massNumber: Number(mass), count };
  });

  const formulaText = s.replace(/\s+/g, '');
  return {
    raw,
    formula: formulaText,
    elements,
    charge: parsed.charge,
    state,
    coefficient,
    atoms: parsed.atoms,
    electrons: parsed.electrons,
    atomCount,
    isotopes,
    key: formulaKey(elements, parsed.charge, parsed.electrons),
  };
}

/** Hill-system formula string, e.g. "C6H12O6" or "Fe^2+". */
export function canonicalFormula(formulaOrParsed) {
  const parsed = typeof formulaOrParsed === 'string' ? parseFormula(formulaOrParsed) : formulaOrParsed;
  const symbols = Object.keys(parsed.elements);
  const ordered = [];
  if (symbols.includes('C')) ordered.push('C');
  if (symbols.includes('H')) ordered.push('H');
  for (const sym of symbols.filter(s => s !== 'C' && s !== 'H').sort()) ordered.push(sym);
  let text = ordered.map(sym => `${sym}${parsed.elements[sym] === 1 ? '' : parsed.elements[sym]}`).join('');
  if (parsed.electrons) text += parsed.electrons === 1 ? 'e-' : `e${parsed.electrons}-`;
  if (parsed.charge) {
    const sign = parsed.charge > 0 ? '+' : '-';
    const mag = Math.abs(parsed.charge);
    text += `^${mag === 1 ? '' : mag}${sign}`;
  }
  return text || parsed.formula;
}

export function molarMassValue(formulaOrParsed, options = {}) {
  const parsed = typeof formulaOrParsed === 'string' ? parseFormula(formulaOrParsed) : formulaOrParsed;
  const weights = options.weights ? { ...ATOMIC_WEIGHTS, ...options.weights } : ATOMIC_WEIGHTS;
  let total = 0;
  for (const a of parsed.atoms) {
    const w = a.massNumber != null ? a.massNumber : weights[a.symbol];
    if (typeof w !== 'number' || !Number.isFinite(w)) {
      throw new FormulaError(`No atomic weight is available for element "${a.symbol}".`);
    }
    total += w * a.count;
  }
  total += (parsed.electrons || 0) * (options.electronMass ?? ELECTRON_MASS);
  return total;
}

export function molarMass(formulaOrParsed, options = {}) {
  const parsed = typeof formulaOrParsed === 'string' ? parseFormula(formulaOrParsed) : formulaOrParsed;
  const value = molarMassValue(parsed, options);
  const sigFigs = options.sigFigs ?? MOLAR_MASS_SIG_FIGS;
  const formatted = formatSignificant(value, sigFigs, { trim: options.trim ?? true });
  const weights = options.weights ? { ...ATOMIC_WEIGHTS, ...options.weights } : ATOMIC_WEIGHTS;

  const composition = Object.entries(parsed.elements).map(([element, count]) => {
    let mass = 0;
    for (const a of parsed.atoms) {
      if (a.symbol === element) {
        mass += (a.massNumber != null ? a.massNumber : weights[element]) * a.count;
      }
    }
    const percent = value > 0 ? (mass / value) * 100 : 0;
    return {
      element,
      count,
      mass,
      percent,
      percentFormatted: formatPercent(percent, 2),
    };
  });
  const percentComposition = Object.fromEntries(composition.map(c => [c.element, c.percent]));

  return {
    formula: parsed.formula,
    value,
    unit: 'g/mol',
    formatted,
    display: `${formatted} g/mol`,
    charge: parsed.charge,
    state: parsed.state,
    elements: parsed.elements,
    atomCount: parsed.atomCount,
    composition,
    percentComposition,
  };
}

export function percentComposition(formulaOrParsed, options = {}) {
  const mm = molarMass(formulaOrParsed, options);
  const decimals = options.decimals ?? 2;
  const composition = mm.composition.map(c => ({
    ...c,
    percentFormatted: formatPercent(c.percent, decimals),
  }));
  return {
    formula: mm.formula,
    molarMass: mm.value,
    composition,
    byElement: mm.percentComposition,
    formatted: composition.map(c => `${c.element} ${formatPercent(c.percent, decimals)}`).join(', '),
  };
}

export function formatMolarMass(formulaOrParsed, options = {}) {
  return `${molarMass(formulaOrParsed, options).formatted} g/mol`;
}

export default {
  parseFormula, normalizeFormulaInput, formulaKeyOf, canonicalFormula,
  molarMass, molarMassValue, percentComposition, formatMolarMass,
};
