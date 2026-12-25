/**
 * Oxidation-state assignment, redox analysis and half-reaction balancing.
 *
 * Pure ES module with no runtime dependencies.  The reference tables live in
 * data/oxidation_reference.json and are embedded in oxidation_data.js by
 * scripts/build_data_modules.py so that the module works offline in the browser
 * without a fetch or JSON import.
 *
 * Conventions (matching mhchem / IUPAC recommendations):
 *   - Fe^2+, Fe^{2+} and Fe2+ all mean the iron(II) ion (+2).
 *   - MnO4^- is the permanganate ion (-1); SO4^2- is sulfate (-2).
 *   - CuSO4·5H2O is copper(II) sulfate pentahydrate.
 *   - Charges are exact rationals: KO2 has O = -1/2, Fe3O4 has Fe = +8/3
 *     (sites Fe(II) and Fe(III)).
 */
import { REFERENCE } from './oxidation_data.js';
import { alignPreferred, chooseBalance, speciesSignature } from './balance-core.js';

// ---------------------------------------------------------------------------
// Exact rational arithmetic (BigInt numerator/denominator)
// ---------------------------------------------------------------------------

function bigGcd(a, b) {
  a = a < 0n ? -a : a;
  b = b < 0n ? -b : b;
  while (b) {
    const t = a % b;
    a = b;
    b = t;
  }
  return a || 1n;
}

function bigLcm(a, b) {
  if (a === 0n || b === 0n) return 0n;
  const g = bigGcd(a, b);
  return (a / g) * b;
}

export class Fraction {
  constructor(n = 0n, d = 1n) {
    n = BigInt(n);
    d = BigInt(d);
    if (d === 0n) throw new Error('Division by zero');
    if (d < 0n) {
      n = -n;
      d = -d;
    }
    const g = bigGcd(n, d);
    this.n = n / g;
    this.d = d / g;
  }

  static parse(value) {
    if (value instanceof Fraction) return value;
    if (typeof value === 'bigint') return new Fraction(value);
    if (typeof value === 'number') {
      if (!Number.isFinite(value)) throw new Error('Not a finite number');
      if (Number.isInteger(value)) return new Fraction(BigInt(value));
      return Fraction.parse(value.toString());
    }
    let s = String(value ?? '').trim().replace(/\u2212/g, '-');
    if (!s) throw new Error('Empty fraction');
    let sign = 1n;
    if (s[0] === '+') s = s.slice(1);
    else if (s[0] === '-') {
      sign = -1n;
      s = s.slice(1);
    }
    if (s.includes('/')) {
      const parts = s.split('/');
      if (parts.length !== 2) throw new Error(`Bad fraction: ${value}`);
      return new Fraction(sign * BigInt(parts[0].trim()), BigInt(parts[1].trim()));
    }
    if (s.includes('.')) {
      const [a, b] = s.split('.');
      const den = 10n ** BigInt(b.length);
      const num = BigInt((a || '0') + b);
      return new Fraction(sign * num, den);
    }
    return new Fraction(sign * BigInt(s));
  }

  add(o) {
    o = Fraction.parse(o);
    return new Fraction(this.n * o.d + o.n * this.d, this.d * o.d);
  }

  sub(o) {
    o = Fraction.parse(o);
    return new Fraction(this.n * o.d - o.n * this.d, this.d * o.d);
  }

  mul(o) {
    o = Fraction.parse(o);
    return new Fraction(this.n * o.n, this.d * o.d);
  }

  div(o) {
    o = Fraction.parse(o);
    if (o.n === 0n) throw new Error('Division by zero');
    return new Fraction(this.n * o.d, this.d * o.n);
  }

  neg() {
    return new Fraction(-this.n, this.d);
  }

  abs() {
    return new Fraction(this.n < 0n ? -this.n : this.n, this.d);
  }

  isZero() {
    return this.n === 0n;
  }

  isNeg() {
    return this.n < 0n;
  }

  isPos() {
    return this.n > 0n;
  }

  isInteger() {
    return this.d === 1n;
  }

  eq(o) {
    o = Fraction.parse(o);
    return this.n === o.n && this.d === o.d;
  }

  cmp(o) {
    o = Fraction.parse(o);
    const left = this.n * o.d;
    const right = o.n * this.d;
    return left < right ? -1 : left > right ? 1 : 0;
  }

  toString() {
    return this.d === 1n ? this.n.toString() : `${this.n}/${this.d}`;
  }

  toNumber() {
    return Number(this.n) / Number(this.d);
  }

  toJson() {
    return this.d === 1n ? Number(this.n) : Number(this.n) / Number(this.d);
  }

  toJSON() {
    return this.toJson();
  }
}

const F = (v, d) => (d === undefined ? Fraction.parse(v) : new Fraction(BigInt(v), BigInt(d)));

function fracArrayToJson(arr) {
  return arr.map((v) => (v instanceof Fraction ? v.toJson() : v));
}

// ---------------------------------------------------------------------------
// Reference tables
// ---------------------------------------------------------------------------

const ELEMENT_SET = new Set(REFERENCE.elements);
const EN = REFERENCE.electronegativity;
const ALKALI = new Set(REFERENCE.alkali);
const ALKALINE_EARTH = new Set(REFERENCE.alkalineEarth);
const NONMETALS_H = new Set(REFERENCE.nonmetalsForHydrogen);
const METALLOIDS = new Set(REFERENCE.metalloids);
const NONMETAL_OR_METALLOID = new Set(['H', ...REFERENCE.nonmetalsForHydrogen, ...REFERENCE.metalloids,
  'He', 'Ne', 'Ar', 'Kr', 'Xe', 'Rn', 'Og']);
const FIXED_CATIONS = new Map(Object.entries(REFERENCE.fixedCations || {}).map(([k, v]) => [k, F(v)]));
// Zinc and cadmium are +2 in all ordinary compounds (intermetallics are
// handled separately before the fixed-state rules are applied).
if (!FIXED_CATIONS.has('Zn')) FIXED_CATIONS.set('Zn', F(2));
if (!FIXED_CATIONS.has('Cd')) FIXED_CATIONS.set('Cd', F(2));

function elementsKey(elements) {
  return Object.keys(elements)
    .filter((k) => elements[k] !== 0)
    .sort()
    .map((k) => `${k}${elements[k]}`)
    .join('');
}

function cloneCounts(counts) {
  return Object.fromEntries(Object.entries(counts));
}

function addCounts(target, source, mult = 1) {
  for (const [el, n] of Object.entries(source)) {
    target[el] = (target[el] || 0) + n * mult;
  }
  return target;
}

// --- template (polyatomic ion) table ---------------------------------------
const TEMPLATES_BY_KEY = new Map();
const TEMPLATE_LIST = [];
{
  const seen = new Set();
  for (const t of REFERENCE.ions) {
    const states = {};
    for (const [el, v] of Object.entries(t.states)) states[el] = F(v);
    const sites = t.sites
      ? t.sites.map((s) => ({ element: s.element, os: F(s.oxidationState), count: s.count, label: s.label || null }))
      : Object.entries(states).map(([el, os]) => ({ element: el, os, count: t.elements[el], label: null }));
    const key = elementsKey(t.elements);
    // Homonuclear ions (O2^2-, O2^-, N3^-, I3^-, C2^2-, S2^2-, Hg2^2+ ...) are
    // handled as whole species by solveHomonuclear() and by the peroxide/
    // superoxide/ozonide heuristics; matching them as arbitrary slices would
    // misread CO2 as C +1 / O -1/2.
    if (Object.keys(t.elements).length === 1) continue;
    const signature = `${key}|${t.charge}|${sites.map((s) => `${s.element}:${s.os.toString()}x${s.count}`).join(',')}`;
    if (seen.has(signature)) continue;
    seen.add(signature);
    const entry = {
      formula: t.formula,
      charge: t.charge,
      name: t.name || t.formula,
      elements: t.elements,
      key,
      states,
      sites,
      note: t.note || null,
    };
    TEMPLATE_LIST.push(entry);
    if (!TEMPLATES_BY_KEY.has(key)) TEMPLATES_BY_KEY.set(key, []);
    TEMPLATES_BY_KEY.get(key).push(entry);
  }
}

// --- special whole-formula species (mixed valence, peroxides, acetylides) ---
const SPECIAL_BY_KEY = new Map();
for (const s of REFERENCE.specialSpecies) {
  SPECIAL_BY_KEY.set(elementsKey(s.elements), {
    formula: s.formula,
    name: s.name,
    elements: s.elements,
    sites: s.sites.map((x) => ({ element: x.element, os: F(x.oxidationState), count: x.count, label: x.label || null })),
    note: s.note || null,
  });
}

const ORGANIC_FIXED_BY_KEY = new Map();
for (const s of REFERENCE.organicFixed) {
  ORGANIC_FIXED_BY_KEY.set(s.formula.replace(/[\s-]/g, ''), {
    formula: s.formula,
    name: s.name,
    elements: s.elements,
    sites: s.sites.map((x) => ({ element: x.element, os: F(x.oxidationState), count: x.count, label: x.label || null })),
  });
}

const ORGANIC_ALIASES = new Map(Object.entries(REFERENCE.organicAliases || {}));

// ---------------------------------------------------------------------------
// Unicode / LaTeX normalisation and formula parsing
// ---------------------------------------------------------------------------

const SUB_DIGITS = { '₀': '0', '₁': '1', '₂': '2', '₃': '3', '₄': '4', '₅': '5', '₆': '6', '₇': '7', '₈': '8', '₉': '9' };
const SUP_CHARS = { '⁰': '0', '¹': '1', '²': '2', '³': '3', '⁴': '4', '⁵': '5', '⁶': '6', '⁷': '7', '⁸': '8', '⁹': '9', '⁺': '+', '⁻': '-' };

export function normalizeUnicodeScripts(s) {
  let out = '';
  let i = 0;
  while (i < s.length) {
    const ch = s[i];
    if (Object.prototype.hasOwnProperty.call(SUP_CHARS, ch)) {
      let run = '';
      while (i < s.length && Object.prototype.hasOwnProperty.call(SUP_CHARS, s[i])) {
        run += SUP_CHARS[s[i]];
        i++;
      }
      out += '^' + run;
      continue;
    }
    if (Object.prototype.hasOwnProperty.call(SUB_DIGITS, ch)) {
      let run = '';
      while (i < s.length && Object.prototype.hasOwnProperty.call(SUB_DIGITS, s[i])) {
        run += SUB_DIGITS[s[i]];
        i++;
      }
      out += run;
      continue;
    }
    out += ch;
    i++;
  }
  return out;
}

export function normalizeChemText(input) {
  let s = String(input ?? '').trim();
  s = s.replace(/^\$+|\$+$/g, '').trim();
  s = s.replace(/^\\ce\s*\{([\s\S]*)\}$/, '$1');
  s = s.replace(/^\\pu\s*\{([\s\S]*)\}$/, '$1');
  s = s.replace(/\\ce\s*\{([^{}]*)\}/g, '$1');
  s = s.replace(/\\pu\s*\{([^{}]*)\}/g, '$1');
  s = s.replace(/\\mathrm\s*\{([^{}]*)\}/g, '$1')
    .replace(/\\text\s*\{([^{}]*)\}/g, '$1')
    .replace(/\\mathbf\s*\{([^{}]*)\}/g, '$1')
    .replace(/\\mathit\s*\{([^{}]*)\}/g, '$1');
  s = s.replace(/\\longrightarrow/g, '→')
    .replace(/\\longleftarrow/g, '←')
    .replace(/\\rightleftharpoons|\\leftrightharpoons/g, '⇌')
    .replace(/\\leftrightarrow/g, '↔')
    .replace(/\\rightarrow/g, '→')
    .replace(/\\leftarrow/g, '←')
    .replace(/\\Rightarrow/g, '⇒')
    .replace(/\\Leftarrow/g, '⇐')
    .replace(/\\Longleftrightarrow/g, '⟺')
    .replace(/\\Longrightarrow/g, '⟹')
    .replace(/\\to\b/g, '→')
    .replace(/\\gets\b/g, '←')
    .replace(/\\uparrow/g, '↑')
    .replace(/\\downarrow/g, '↓')
    .replace(/\\Delta/g, 'Δ')
    .replace(/\\delta/g, 'δ')
    .replace(/\\alpha/g, 'α')
    .replace(/\\beta/g, 'β')
    .replace(/\\gamma/g, 'γ')
    .replace(/\\degree|\\circ/g, '°')
    .replace(/\\pm/g, '±')
    .replace(/\\cdot/g, '·')
    .replace(/\\cdots/g, '·')
    .replace(/\\ldots/g, '…')
    .replace(/\\quad|\\qquad/g, ' ')
    .replace(/\\[,;:! ]/g, ' ');
  s = s.replace(/[\u2212\u2013\u2014]/g, '-');
  s = normalizeUnicodeScripts(s);
  s = s.replace(/\s+/g, ' ').trim();
  return s;
}

const STATE_RE = /\s*\((s|l|g|aq|cr|am)\)\s*$/;

function parseChargeDigits(digits, signChar) {
  const mag = digits ? BigInt(digits) : 1n;
  return new Fraction(signChar === '+' ? mag : -mag, 1n);
}

/**
 * Parse a single chemical species (formula with optional charge, coefficient
 * and state symbol).  Throws on invalid input; use parseFormula() for a
 * result-object wrapper.
 */
export function parseFormulaStrict(input) {
  const original = String(input ?? '').trim();
  let text = normalizeChemText(original);
  if (!text) throw new Error('Empty formula');
  let state = null;
  const st = text.match(STATE_RE);
  if (st) {
    state = st[1];
    text = text.slice(0, st.index).trim();
  }
  let coefficient = 1;
  const cm = text.match(/^(\d+(?:\.\d+)?)\s*(?=[A-Za-z(\[])/);
  if (cm) {
    coefficient = Number(cm[1]);
    text = text.slice(cm[0].length).trim();
  }
  if (!text) throw new Error('Empty formula');

  // Electron species: e-, e^-, e+
  const em = text.match(/^e(?:\^)?([+-])$/i);
  if (em) {
    return {
      ok: true,
      raw: original,
      formula: text,
      body: 'e',
      charge: em[1] === '+' ? 1 : -1,
      chargeFraction: F(em[1] === '+' ? 1 : -1),
      elements: {},
      components: [],
      coefficient,
      state,
      isElectron: true,
    };
  }
  // Photon token hν / hv
  if (/^h(?:\u03bd|v)$/.test(text)) {
    return {
      ok: true,
      raw: original,
      formula: text,
      body: text,
      charge: 0,
      chargeFraction: F(0),
      elements: {},
      components: [],
      coefficient,
      state,
      isPhoton: true,
    };
  }

  let body = text;
  let charge = new Fraction(0n, 1n);
  let chargeParsed = false;

  // 1. Explicit caret charge at the end: Fe^2+, MnO4^-, SO4^{2-}, [Fe(CN)6]^{3-}
  const caret = body.match(/\^(?:\{(\d*[+-])\}|(\d*[+-]))$/);
  if (caret) {
    const content = caret[1] ?? caret[2];
    const signChar = content[content.length - 1];
    const digits = content.slice(0, -1);
    charge = parseChargeDigits(digits, signChar);
    body = body.slice(0, caret.index).trim();
    chargeParsed = true;
  }

  // 2. Space-separated terminal charge: "SO4 2-" or "Fe 2+"
  if (!chargeParsed) {
    const spaced = body.match(/\s+(\d*)([+-])\s*$/);
    if (spaced) {
      charge = parseChargeDigits(spaced[1], spaced[2]);
      body = body.slice(0, spaced.index).trim();
      chargeParsed = true;
    }
  }

  // 3. Attached terminal sign: Fe2+, NH4+, MnO4-, [Fe(CN)6]3-
  if (!chargeParsed) {
    const tail = body.match(/(\d*)([+-])$/);
    if (tail) {
      const digits = tail[1];
      const signChar = tail[2];
      const prefix = body.slice(0, tail.index);
      if (digits === '') {
        charge = parseChargeDigits('', signChar);
        body = prefix;
      } else {
        const singleElement = /^[A-Z][a-z]?$/.test(prefix) && ELEMENT_SET.has(prefix);
        const bracketEnd = /[)\]]$/.test(prefix);
        const diatomicCation = signChar === '+' && digits === '2' && ['H', 'N', 'O', 'F', 'Cl', 'Br', 'I'].includes(prefix) && ELEMENT_SET.has(prefix);
        const trihalideAnion = signChar === '-' && digits === '3' && (prefix === 'I' || prefix === 'Br');
        if ((singleElement && !diatomicCation && !trihalideAnion) || bracketEnd) {
          charge = parseChargeDigits(digits, signChar);
          body = prefix;
        } else {
          // digits belong to the last atom/group subscript; sign is charge ±1
          charge = parseChargeDigits('', signChar);
          body = body.slice(0, tail.index + digits.length);
        }
      }
      chargeParsed = true;
    }
  }
  if (!body) throw new Error('Missing formula before charge');

  // Split hydrate components at top level.
  const components = [];
  {
    let depthParen = 0;
    let depthBracket = 0;
    let start = 0;
    const rawParts = [];
    for (let i = 0; i < body.length; i++) {
      const ch = body[i];
      if (ch === '(') depthParen++;
      else if (ch === ')') depthParen = Math.max(0, depthParen - 1);
      else if (ch === '[') depthBracket++;
      else if (ch === ']') depthBracket = Math.max(0, depthBracket - 1);
      else if (depthParen === 0 && depthBracket === 0 && ['·', '⋅', '.', '*'].includes(ch)) {
        rawParts.push(body.slice(start, i));
        start = i + 1;
      }
    }
    rawParts.push(body.slice(start));
    for (let pi = 0; pi < rawParts.length; pi++) {
      let part = rawParts[pi].trim();
      if (!part) throw new Error('Empty hydrate component');
      let multiplier = 1;
      if (pi > 0) {
        const mm = part.match(/^(\d+)\s*(.*)$/);
        if (mm) {
          multiplier = Number(mm[1]);
          part = mm[2].trim();
          if (!part) throw new Error('Empty hydrate component');
        }
      }
      if (!part) throw new Error('Empty hydrate component');
      components.push({ multiplier, text: part });
    }
  }

  // Parse sequence items for each component.
  function parseSequence(seqText) {
    const items = [];
    let i = 0;
    const n = seqText.length;
    while (i < n) {
      const ch = seqText[i];
      if (/\s/.test(ch)) {
        i++;
        continue;
      }
      // isotope bracket [238U] or [238U]2+
      if (ch === '[') {
        const iso = seqText.slice(i).match(/^\[(\d+)([A-Z][a-z]?)\]/);
        if (iso) {
          let sym = iso[2];
          if (!ELEMENT_SET.has(sym)) {
            const one = sym[0];
            if (!ELEMENT_SET.has(one)) throw new Error(`Unknown element: ${sym}`);
            sym = one;
          }
          i += iso[0].length;
          let digits = '';
          while (i < n && /[0-9]/.test(seqText[i])) digits += seqText[i++];
          items.push({ type: 'element', symbol: sym, count: digits ? parseInt(digits, 10) : 1, isotope: Number(iso[1]) });
          continue;
        }
      }
      // isotope prefix ^{238}_{92}U / ^238_92U
      if (ch === '^') {
        const iso = seqText.slice(i).match(/^\^(?:\{(\d+)\}|(\d+))(?:_\{(\d+)\}|_(\d+))?/);
        if (iso) {
          i += iso[0].length;
          continue;
        }
        throw new Error(`Unexpected '^' in formula near "${seqText.slice(i)}"`);
      }
      if (ch === '(' || ch === '[') {
        const close = ch === '(' ? ')' : ']';
        let depth = 0;
        let j = i;
        for (; j < n; j++) {
          if (seqText[j] === ch) depth++;
          else if (seqText[j] === close) {
            depth--;
            if (depth === 0) break;
          }
        }
        if (j >= n) throw new Error(`Unclosed '${ch}' in formula`);
        const inner = seqText.slice(i + 1, j);
        i = j + 1;
        let digits = '';
        while (i < n && /[0-9]/.test(seqText[i])) digits += seqText[i++];
        const count = digits ? parseInt(digits, 10) : 1;
        if (count <= 0) throw new Error('Group multiplier must be positive');
        items.push({ type: 'group', open: ch, close, items: parseSequence(inner), count });
        continue;
      }
      if (/[A-Z]/.test(ch)) {
        const two = seqText.slice(i, i + 2);
        let sym;
        if (two.length === 2 && ELEMENT_SET.has(two)) {
          sym = two;
        } else if (ELEMENT_SET.has(ch)) {
          sym = ch;
        } else {
          throw new Error(`Unknown element symbol near "${seqText.slice(i)}"`);
        }
        i += sym.length;
        let digits = '';
        while (i < n && /[0-9]/.test(seqText[i])) digits += seqText[i++];
        const count = digits ? parseInt(digits, 10) : 1;
        if (count <= 0) throw new Error('Atom count must be positive');
        items.push({ type: 'element', symbol: sym, count });
        continue;
      }
      if (ch >= 'a' && ch <= 'z') {
        throw new Error(`Unexpected lowercase letter '${ch}' in formula "${seqText}"`);
      }
      throw new Error(`Unexpected character '${ch}' in formula "${seqText}"`);
    }
    return items;
  }

  const parsedComponents = components.map((c) => ({ multiplier: c.multiplier, text: c.text, items: parseSequence(c.text) }));
  const elements = {};
  for (const c of parsedComponents) {
    addCounts(elements, countItems(c.items), c.multiplier);
  }
  const chargeNum = charge.toJson();
  return {
    ok: true,
    raw: original,
    formula: text,
    body,
    charge: Number.isInteger(chargeNum) ? chargeNum : chargeNum,
    chargeFraction: charge,
    elements,
    components: parsedComponents,
    coefficient,
    state,
    isElectron: false,
  };
}

export function parseFormula(input) {
  try {
    return parseFormulaStrict(input);
  } catch (err) {
    return { ok: false, raw: String(input ?? ''), error: err.message || String(err) };
  }
}

function countItems(items) {
  const counts = {};
  for (const item of items) {
    if (item.type === 'element') {
      counts[item.symbol] = (counts[item.symbol] || 0) + item.count;
    } else if (item.type === 'group') {
      addCounts(counts, countItems(item.items), item.count);
    }
  }
  return counts;
}

function scaleItems(items, mult) {
  return items.map((item) => {
    if (item.type === 'element') return { ...item, count: item.count * mult };
    if (item.type === 'group') return { ...item, count: item.count * mult };
    return item;
  });
}

// ---------------------------------------------------------------------------
// Oxidation-state assignment
// ---------------------------------------------------------------------------

function compositionFormula(elements) {
  const keys = Object.keys(elements).sort();
  if (keys.length === 1) return `${keys[0]}${elements[keys[0]] === 1 ? '' : elements[keys[0]]}`;
  // For readable labels use Hill order: C, H, then alphabetical.
  const order = [];
  if (elements.C) order.push('C');
  if (elements.H) order.push('H');
  for (const k of keys) if (k !== 'C' && k !== 'H') order.push(k);
  return order.map((k) => `${k}${elements[k] === 1 ? '' : elements[k]}`).join('');
}

function sortedSites(sites) {
  const agg = new Map();
  for (const s of sites) {
    const key = `${s.element}|${s.os.toString()}|${s.label || ''}`;
    if (!agg.has(key)) agg.set(key, { element: s.element, os: s.os, count: 0, label: s.label || null });
    agg.get(key).count += s.count;
  }
  return [...agg.values()].sort((a, b) => {
    if (a.element !== b.element) return a.element < b.element ? -1 : 1;
    const c = b.os.cmp(a.os);
    if (c !== 0) return c;
    const la = a.label || '';
    const lb = b.label || '';
    return la < lb ? -1 : la > lb ? 1 : 0;
  });
}

function sitesToResult(sites, totalElements, charge, extra) {
  const agg = sortedSites(sites);
  const oxidationStates = {};
  const oxidationStatesExact = {};
  const sums = {};
  for (const el of Object.keys(totalElements).sort()) {
    let totalOs = new Fraction(0n, 1n);
    let count = 0;
    for (const s of agg) {
      if (s.element !== el) continue;
      totalOs = totalOs.add(s.os.mul(F(s.count)));
      count += s.count;
    }
    if (count > 0) {
      const avg = totalOs.div(F(count));
      oxidationStates[el] = avg.toJson();
      oxidationStatesExact[el] = avg.toString();
      sums[el] = avg;
    }
  }
  let computed = new Fraction(0n, 1n);
  for (const s of agg) computed = computed.add(s.os.mul(F(s.count)));
  const chargeF = F(charge);
  const result = {
    ok: true,
    sites: agg.map((s) => ({
      element: s.element,
      oxidationState: s.os.toJson(),
      exact: s.os.toString(),
      count: s.count,
      ...(s.label ? { label: s.label } : {}),
    })),
    oxidationStates,
    oxidationStatesExact,
    sum: {
      computed: computed.toJson(),
      exact: computed.toString(),
      charge: chargeF.toJson(),
      ok: computed.eq(chargeF),
    },
    ...extra,
  };
  return result;
}

function isSimpleMetalForPeroxide(el) {
  return ALKALI.has(el) || ALKALINE_EARTH.has(el) || FIXED_CATIONS.has(el);
}

function rawOxygenState(fullElements, rawCounts) {
  const keys = Object.keys(fullElements);
  if (keys.includes('F') && keys.every((k) => k === 'O' || k === 'F')) return null; // OF2, O2F2: O positive
  const hasNonMetal = keys.some((k) => k !== 'O' && k !== 'H' && !isSimpleMetalForPeroxide(k));
  if (hasNonMetal) return F(-2);
  // Only H, O and simple fixed-charge metals remain.
  const nO = fullElements.O || 0;
  if (nO === 0) return F(-2);
  let pos = 0n;
  for (const k of keys) {
    if (k === 'O') continue;
    if (k === 'H') pos += BigInt(fullElements.H);
    else if (ALKALI.has(k)) pos += BigInt(fullElements[k]);
    else if (ALKALINE_EARTH.has(k)) pos += 2n * BigInt(fullElements[k]);
    else if (FIXED_CATIONS.has(k)) pos += BigInt(FIXED_CATIONS.get(k).n) * BigInt(fullElements[k]);
  }
  if (pos === 0n) return F(-2);
  if (pos === 2n * BigInt(nO)) return F(-2);
  if (pos === BigInt(nO)) return F(-1);
  if (2n * pos === BigInt(nO)) return F(-1, 2n);
  if (3n * pos === BigInt(nO)) return F(-1, 3n);
  return F(-2);
}

const PREFERRED_NEGATIVE = {
  Cl: -1, Br: -1, I: -1, At: -1, Ts: -1,
  S: -2, Se: -2, Te: -2, Po: -2,
  N: -3, P: -3, As: -3, Sb: -3,
  C: -4, Si: -4, Ge: -4,
  B: -3,
};

const PREFERRED_POSITIVE = {
  Ti: 4, V: 5, Cr: 3, Mn: 2, Fe: 3, Co: 2, Ni: 2, Cu: 2, Zn: 2,
  Zr: 4, Nb: 5, Mo: 6, Tc: 7, Ru: 3, Rh: 3, Pd: 2, Ag: 1,
  Hf: 4, Ta: 5, W: 6, Re: 7, Os: 4, Ir: 3, Pt: 2, Au: 3, Hg: 2,
  Sn: 2, Pb: 2, Bi: 3,
};

function solveRawCandidate(candidate, charge, componentElements) {
  const raw = cloneCounts(candidate.raw);
  const fixedSites = candidate.fixed.map((s) => ({ ...s }));
  const rawStates = new Map();
  const unresolved = [];
  const steps = [];
  const rules = [];
  const warnings = [];

  for (const [el, count] of Object.entries(raw)) {
    if (count === 0) continue;
    let st = null;
    if (el === 'F') {
      st = F(-1);
      rules.push('F is -1 in compounds');
    } else if (el === 'O') {
      st = rawOxygenState(componentElements, raw);
      if (st === null) {
        rules.push('O is positive when bonded only to F');
      } else if (st.eq(F(-2))) {
        rules.push('O is -2 (oxide)');
      } else if (st.eq(F(-1))) {
        rules.push('O is -1 (peroxide)');
      } else if (st.eq(F(-1, 2n))) {
        rules.push('O is -1/2 (superoxide)');
      } else if (st.eq(F(-1, 3n))) {
        rules.push('O is -1/3 (ozonide)');
      }
    } else if (el === 'H') {
      const withNonmetal = Object.keys(componentElements).some((k) => NONMETALS_H.has(k));
      st = F(withNonmetal ? 1 : -1);
      rules.push(withNonmetal ? 'H is +1 with nonmetals' : 'H is -1 in metal/boron/silicon hydrides');
    } else if (ALKALI.has(el)) {
      st = F(1);
      rules.push(`${el} (alkali metal) is +1`);
    } else if (ALKALINE_EARTH.has(el)) {
      st = F(2);
      rules.push(`${el} (alkaline earth) is +2`);
    } else if (FIXED_CATIONS.has(el)) {
      st = FIXED_CATIONS.get(el);
      rules.push(`${el} is +${st.toString()} in its ordinary compounds`);
    }
    if (st !== null) {
      rawStates.set(el, st);
      fixedSites.push({ element: el, os: st, count, label: null });
      steps.push(`${el} (${count} atom${count === 1 ? '' : 's'}): ${st.toString()}`);
    } else {
      unresolved.push({ element: el, count });
      steps.push(`${el} (${count} atom${count === 1 ? '' : 's'}): to be determined from the residual`);
    }
  }

  let fixedSum = new Fraction(0n, 1n);
  for (const s of fixedSites) fixedSum = fixedSum.add(s.os.mul(F(s.count)));

  let residual = F(charge).sub(fixedSum);
  if (unresolved.length === 0) {
    if (!residual.isZero()) return null;
  } else {
    const sorted = [...unresolved].sort((a, b) => {
      const ea = EN[a.element] ?? 1.0;
      const eb = EN[b.element] ?? 1.0;
      if (ea !== eb) return eb - ea;
      return a.element < b.element ? -1 : a.element > b.element ? 1 : 0;
    });
    for (let i = 0; i < sorted.length; i++) {
      const { element, count } = sorted[i];
      let st;
      if (i === sorted.length - 1) {
        st = residual.div(F(count));
        residual = F(0);
      } else {
        let pref = null;
        if (Object.prototype.hasOwnProperty.call(PREFERRED_NEGATIVE, element)) pref = F(PREFERRED_NEGATIVE[element]);
        else if (Object.prototype.hasOwnProperty.call(PREFERRED_POSITIVE, element)) pref = F(PREFERRED_POSITIVE[element]);
        else pref = F(0);
        st = pref;
        residual = residual.sub(st.mul(F(count)));
      }
      fixedSites.push({ element, os: st, count, label: null });
      steps.push(`${element}: assigned ${st.toString()} (residual ${residual.toString()} remaining)`);
      if (!st.isInteger()) {
        warnings.push(`Average oxidation state of ${element} is ${st.toString()}; the atoms are not all equivalent.`);
      }
    }
  }

  // Final validation and check step
  let total = new Fraction(0n, 1n);
  for (const s of fixedSites) total = total.add(s.os.mul(F(s.count)));
  if (!total.eq(F(charge))) return null;

  const checkParts = fixedSites
    .slice()
    .sort((a, b) => (a.element < b.element ? -1 : a.element > b.element ? 1 : 0))
    .map((s) => `${s.count === 1 ? '' : s.count}(${s.os.toString()})`);
  steps.push(`Check: ${checkParts.join(' + ')} = ${total.toString()} (species charge ${F(charge).toString()})`);

  return { sites: fixedSites, steps, rules: [...new Set(rules)], warnings };
}

function rawCountsOfItems(items, mult = 1) {
  const counts = {};
  for (const item of items) {
    if (item.type === 'element') counts[item.symbol] = (counts[item.symbol] || 0) + item.count * mult;
    else if (item.type === 'group') addCounts(counts, rawCountsOfItems(item.items, mult * item.count), 1);
  }
  return counts;
}

function templateSitesScaled(template, multiplier) {
  return template.sites.map((s) => ({ element: s.element, os: s.os, count: s.count * multiplier, label: s.label || null }));
}

function sequenceCandidates(items, mult, limit = 300) {
  const results = [];
  function rec(idx, fixed, raw) {
    if (results.length >= limit) return;
    if (idx >= items.length) {
      results.push({ fixed: fixed.slice(), raw: cloneCounts(raw) });
      return;
    }
    const item = items[idx];
    if (item.type === 'group') {
      const innerCounts = countItems(item.items);
      const key = elementsKey(innerCounts);
      const tpls = TEMPLATES_BY_KEY.get(key) || [];
      for (const t of tpls) {
        const sites = templateSitesScaled(t, item.count * mult);
        rec(idx + 1, fixed.concat(sites), raw);
      }
      const flat = sequenceCandidates(item.items, mult * item.count, limit - results.length);
      for (const c of flat) {
        rec(idx + 1, fixed.concat(c.fixed), addCounts(cloneCounts(raw), c.raw));
      }
      return;
    }
    // Element item: try template slices (longest first), then raw.
    const slices = [];
    let counts = {};
    for (let j = idx; j < items.length; j++) {
      if (items[j].type !== 'element') break;
      counts = { ...counts, [items[j].symbol]: (counts[items[j].symbol] || 0) + items[j].count };
      const key = elementsKey(counts);
      if (TEMPLATES_BY_KEY.has(key)) slices.push({ end: j + 1, key });
    }
    slices.sort((a, b) => b.end - a.end);
    for (const sl of slices) {
      for (const t of TEMPLATES_BY_KEY.get(sl.key)) {
        const sites = templateSitesScaled(t, mult);
        rec(sl.end, fixed.concat(sites), raw);
      }
    }
    const newRaw = cloneCounts(raw);
    newRaw[item.symbol] = (newRaw[item.symbol] || 0) + item.count * mult;
    rec(idx + 1, fixed, newRaw);
  }
  rec(0, [], {});
  return results;
}

// ---------------------------------------------------------------------------
// Organic condensed-formula tokenizer
// ---------------------------------------------------------------------------

const ORGANIC_TOKEN_SPECS = {
  COOH: { atoms: [['C', 1], ['O', 2], ['H', 1]], slots: 1, left: 'C', right: 'C' },
  COO: { atoms: [['C', 1], ['O', 2]], slots: 2, left: 'C', right: 'O' },
  CHO: { atoms: [['C', 1], ['O', 1], ['H', 1]], slots: 1, left: 'C', right: 'C' },
  'SO3H': { atoms: [['S', 1], ['O', 3], ['H', 1]], slots: 1, left: 'S', right: 'S' },
  NO2: { atoms: [['N', 1], ['O', 2]], slots: 1, left: 'N', right: 'N' },
  CH4: { atoms: [['C', 1], ['H', 4]], slots: 0, left: 'C', right: 'C' },
  CH3: { atoms: [['C', 1], ['H', 3]], slots: 1, left: 'C', right: 'C' },
  CH2: { atoms: [['C', 1], ['H', 2]], slots: 2, left: 'C', right: 'C' },
  CH: { atoms: [['C', 1], ['H', 1]], slots: 3, left: 'C', right: 'C' },
  NH3: { atoms: [['N', 1], ['H', 3]], slots: 1, left: 'N', right: 'N' },
  NH2: { atoms: [['N', 1], ['H', 2]], slots: 1, left: 'N', right: 'N' },
  NH: { atoms: [['N', 1], ['H', 1]], slots: 2, left: 'N', right: 'N' },
  CN: { atoms: [['C', 1], ['N', 1]], slots: 1, left: 'C', right: 'C' },
  CO: { atoms: [['C', 1], ['O', 1]], slots: 2, left: 'C', right: 'C' },
  OH: { atoms: [['O', 1], ['H', 1]], slots: 1, left: 'O', right: 'O' },
  SH: { atoms: [['S', 1], ['H', 1]], slots: 1, left: 'S', right: 'S' },
  Cl: { atoms: [['Cl', 1]], slots: 1, left: 'Cl', right: 'Cl' },
  Br: { atoms: [['Br', 1]], slots: 1, left: 'Br', right: 'Br' },
  CH: { atoms: [['C', 1], ['H', 1]], slots: 3, left: 'C', right: 'C' },
  O: { atoms: [['O', 1]], slots: 2, left: 'O', right: 'O' },
  N: { atoms: [['N', 1]], slots: 3, left: 'N', right: 'N' },
  S: { atoms: [['S', 1]], slots: 2, left: 'S', right: 'S' },
  I: { atoms: [['I', 1]], slots: 1, left: 'I', right: 'I' },
  F: { atoms: [['F', 1]], slots: 1, left: 'F', right: 'F' },
  C: { atoms: [['C', 1]], slots: 4, left: 'C', right: 'C' },
  H: { atoms: [['H', 1]], slots: 1, left: 'H', right: 'H' },
};
const ORGANIC_TOKEN_NAMES = Object.keys(ORGANIC_TOKEN_SPECS).sort((a, b) => b.length - a.length);
const ORGANIC_TOKEN_RE = new RegExp('^(?:' + ORGANIC_TOKEN_NAMES.join('|') + ')');

function contribToCarbon(el) {
  if (!el) return 0;
  if (el === 'H') return -1;
  if (el === 'C') return 0;
  if (['O', 'N', 'S', 'F', 'Cl', 'Br', 'I'].includes(el)) return 1;
  return 0;
}

function organicAtomStates(token, leftEl, rightEl) {
  const out = [];
  const push = (element, os, count = 1, label = null) => out.push({ element, os: F(os), count, label });
  switch (token) {
    case 'CH3':
      push('C', -3 + contribToCarbon(leftEl) + contribToCarbon(rightEl), 1, 'CH3');
      push('H', 1, 3);
      break;
    case 'CH2':
      push('C', -2 + contribToCarbon(leftEl) + contribToCarbon(rightEl), 1, 'CH2');
      push('H', 1, 2);
      break;
    case 'CH':
      push('C', -1 + contribToCarbon(leftEl) + contribToCarbon(rightEl), 1, 'CH');
      push('H', 1, 1);
      break;
    case 'CH4':
      if (leftEl || rightEl) return null;
      push('C', -4, 1, 'CH4');
      push('H', 1, 4);
      break;
    case 'C':
      push('C', contribToCarbon(leftEl) + contribToCarbon(rightEl), 1, 'C');
      break;
    case 'COOH':
      push('C', 3 + contribToCarbon(leftEl) + contribToCarbon(rightEl), 1, 'COOH');
      push('O', -2, 1);
      push('O', -2, 1, 'O-H');
      push('H', 1, 1);
      break;
    case 'CHO':
      push('C', 1 + contribToCarbon(leftEl) + contribToCarbon(rightEl), 1, 'CHO');
      push('O', -2, 1);
      push('H', 1, 1);
      break;
    case 'CO':
      push('C', 2 + contribToCarbon(leftEl) + contribToCarbon(rightEl), 1, 'CO');
      push('O', -2, 1);
      break;
    case 'COO':
      push('C', 3 + contribToCarbon(leftEl), 1, 'COO');
      push('O', -2, 1);
      push('O', -2, 1, 'O-C');
      break;
    case 'CN':
      push('C', 3 + contribToCarbon(leftEl) + contribToCarbon(rightEl), 1, 'CN');
      push('N', -3, 1);
      break;
    case 'NO2':
      push('N', 3, 1, 'NO2');
      push('O', -2, 2);
      break;
    case 'SO3H':
      push('S', 4, 1, 'SO3H');
      push('O', -2, 3);
      push('H', 1, 1);
      break;
    case 'OH':
      push('O', -2, 1);
      push('H', 1, 1);
      break;
    case 'O': {
      const peroxide = leftEl === 'O' || rightEl === 'O';
      push('O', peroxide ? -1 : -2, 1, peroxide ? 'peroxide O' : null);
      break;
    }
    case 'NH3':
      push('N', -3, 1);
      push('H', 1, 3);
      break;
    case 'NH2':
      push('N', -3, 1);
      push('H', 1, 2);
      break;
    case 'NH':
      push('N', -3, 1);
      push('H', 1, 1);
      break;
    case 'N':
      push('N', -3, 1);
      break;
    case 'SH':
      push('S', -2, 1);
      push('H', 1, 1);
      break;
    case 'S':
      push('S', -2, 1);
      break;
    case 'Cl':
      push('Cl', -1, 1);
      break;
    case 'Br':
      push('Br', -1, 1);
      break;
    case 'I':
      push('I', -1, 1);
      break;
    case 'F':
      push('F', -1, 1);
      break;
    case 'H':
      push('H', 1, 1);
      break;
    default:
      return null;
  }
  return out;
}

function tryOrganicTokenizer(text, elements, charge) {
  let key = text.replace(/[\s-]/g, '');
  if (ORGANIC_ALIASES.has(key)) key = ORGANIC_ALIASES.get(key);
  // Only C/H/N/O/S/halogen organic-looking formulas
  const allowed = new Set(['C', 'H', 'O', 'N', 'S', 'F', 'Cl', 'Br', 'I']);
  if (!Object.keys(elements).every((k) => allowed.has(k))) return null;
  if (!elements.C) return null;
  const tokens = [];
  let i = 0;
  while (i < key.length) {
    const m = key.slice(i).match(ORGANIC_TOKEN_RE);
    if (!m) return null;
    tokens.push(m[0]);
    i += m[0].length;
  }
  if (!tokens.length) return null;
  // Validate element counts match the parsed formula exactly.
  const checkCounts = {};
  for (const t of tokens) {
    for (const [el, n] of ORGANIC_TOKEN_SPECS[t].atoms) {
      checkCounts[el] = (checkCounts[el] || 0) + n;
    }
  }
  if (elementsKey(checkCounts) !== elementsKey(elements)) return null;
  const sites = [];
  for (let idx = 0; idx < tokens.length; idx++) {
    const t = tokens[idx];
    const spec = ORGANIC_TOKEN_SPECS[t];
    const nLeft = idx > 0 ? 1 : 0;
    const nRight = idx < tokens.length - 1 ? 1 : 0;
    if (nLeft + nRight > spec.slots) return null;
    const leftEl = idx > 0 ? ORGANIC_TOKEN_SPECS[tokens[idx - 1]].right : null;
    const rightEl = idx < tokens.length - 1 ? ORGANIC_TOKEN_SPECS[tokens[idx + 1]].left : null;
    // Only attach through a side the token actually exposes.
    const atoms = organicAtomStates(t, leftEl, rightEl);
    if (!atoms) return null;
    for (const a of atoms) sites.push(a);
  }
  let total = new Fraction(0n, 1n);
  for (const s of sites) total = total.add(s.os.mul(F(s.count)));
  if (!total.eq(F(charge))) return null;
  return { sites, tokens, expanded: key };
}

function solveHomonuclear(elements, charge) {
  const keys = Object.keys(elements);
  if (keys.length !== 1) return null;
  const el = keys[0];
  const count = elements[el];
  const os = F(charge).div(F(count));
  return {
    sites: [{ element: el, os, count, label: null }],
    steps: [
      `Only one element (${el}); oxidation state = charge / atoms = ${F(charge).toString()} / ${count} = ${os.toString()}.`,
    ],
    rules: ['homonuclear species: oxidation state = total charge / atom count'],
    warnings: os.isInteger() ? [] : [`Fractional average oxidation state for ${el} (${os.toString()}).`],
  };
}

function solveSpecialSites(sites, charge, label) {
  let total = new Fraction(0n, 1n);
  for (const s of sites) total = total.add(s.os.mul(F(s.count)));
  if (!total.eq(F(charge))) return null;
  return {
    sites: sites.map((s) => ({ ...s })),
    steps: [`Assigned using ${label}.`, `Check: sum = ${total.toString()} (species charge ${F(charge).toString()}).`],
    rules: [label],
    warnings: [],
  };
}

function solveComponent(compItems, charge, compText) {
  const elements = countItems(compItems);
  const keys = Object.keys(elements);
  if (!keys.length) throw new Error('No atoms in formula');

  // Homonuclear species (O2, Fe, O2^2-, O2^-, O3^-, N3^-, Hg2^2+ ...)
  const homo = solveHomonuclear(elements, charge);
  if (homo) return { ...homo, elements };

  // Intermetallic / alloy: all elements are metals.
  if (keys.every((k) => !NONMETAL_OR_METALLOID.has(k))) {
    const sites = keys.map((el) => ({ element: el, os: F(0), count: elements[el], label: 'alloy' }));
    return {
      sites,
      steps: ['All elements are metals: treated as a metallic alloy with formal oxidation state 0.'],
      rules: ['intermetallic alloy: formal oxidation state 0'],
      warnings: ['Alloy/intermetallic compound: oxidation states are formal and not chemically well-defined.'],
      elements,
    };
  }

  const key = elementsKey(elements);
  // Special mixed-valence / peroxide / acetylide species
  if (SPECIAL_BY_KEY.has(key)) {
    const sp = SPECIAL_BY_KEY.get(key);
    const sites = sp.sites.map((s) => ({ ...s }));
    const solved = solveSpecialSites(sites, charge, `special species table: ${sp.name}`);
    if (solved) {
      if (sp.note) solved.warnings.push(sp.note);
      return { ...solved, elements };
    }
  }

  // Fixed organic structural formulas (aromatic rings etc.)
  const organicKey = String(compText || '').replace(/[\s-]/g, '');
  if (ORGANIC_FIXED_BY_KEY.has(organicKey)) {
    const sp = ORGANIC_FIXED_BY_KEY.get(organicKey);
    const sites = sp.sites.map((s) => ({ ...s }));
    const solved = solveSpecialSites(sites, charge, `organic structure: ${sp.name}`);
    if (solved) return { ...solved, elements };
  }

  // Condensed organic formula tokenizer (CH3CH2OH, CH3COOH, ...)
  const org = tryOrganicTokenizer(String(compText || ''), elements, charge);
  if (org) {
    return {
      sites: org.sites,
      steps: [`Parsed condensed organic structure ${org.expanded}.`, 'Carbon oxidation states follow bond polarity (C-H -1, C-heteroatom +1).'],
      rules: ['organic condensed structure'],
      warnings: [],
      elements,
    };
  }

  // Template segmentation fallback
  const candidates = sequenceCandidates(compItems, 1);
  let lastCandidateSteps = null;
  for (const cand of candidates) {
    const solved = solveRawCandidate(cand, charge, elements);
    if (solved) {
      // Add template recognition notes for any template-fixed sites
      if (cand.fixed.length) {
        solved.steps.unshift(`Applied ${cand.fixed.length} polyatomic-ion/ligand oxidation-state assignment${cand.fixed.length === 1 ? '' : 's'}.`);
      }
      return { ...solved, elements };
    }
    lastCandidateSteps = solved;
  }
  // Last resort: raw-only candidate (no templates) for diagnostics
  const rawOnly = { fixed: [], raw: cloneCounts(elements) };
  const solvedRaw = solveRawCandidate(rawOnly, charge, elements);
  if (solvedRaw) return { ...solvedRaw, elements };
  throw new Error(`Cannot assign oxidation states for ${compText} (charge ${F(charge).toString()}): the formula and charge are inconsistent.`);
}

/**
 * Assign oxidation states to every atom of a formula or ion.
 *
 * @param {string} input formula, optionally with charge and/or hydrate dot
 * @param {object} [options] reserved
 * @returns {object} result object (ok:false with error on invalid input)
 */
export function assignOxidationStates(input, options = {}) {
  const parsed = parseFormula(input);
  if (!parsed.ok) return { ok: false, input: String(input ?? ''), error: parsed.error };
  if (parsed.isElectron) {
    return {
      ok: true,
      input: String(input ?? ''),
      formula: parsed.formula,
      charge: parsed.charge,
      elements: {},
      oxidationStates: {},
      oxidationStatesExact: {},
      sites: [],
      sum: { computed: 0, exact: '0', charge: parsed.charge, ok: true },
      steps: ['Electron: no atoms; charge -1.'],
      rules: ['electron'],
      warnings: [],
    };
  }
  try {
    const allSites = [];
    const allSteps = [];
    const allRules = [];
    const allWarnings = [];
    let elements = {};
    const comps = parsed.components;
    for (let idx = 0; idx < comps.length; idx++) {
      const comp = comps[idx];
      const items = scaleItems(comp.items, comp.multiplier);
      const compCharge = F(parsed.chargeFraction).div(F(1));
      // Hydrate components are neutral; a nonzero species charge belongs to the first component.
      const chargeForComp = idx === 0 ? compCharge : F(0);
      const solved = solveComponent(items, chargeForComp, comp.text);
      addCounts(elements, solved.elements, 1);
      for (const s of solved.sites) allSites.push(s);
      for (const st of solved.steps) allSteps.push(st);
      for (const r of solved.rules) allRules.push(r);
      for (const w of solved.warnings) allWarnings.push(w);
    }
    const result = sitesToResult(allSites, elements, parsed.chargeFraction, {
      input: String(input ?? ''),
      formula: parsed.formula,
      body: parsed.body,
      charge: parsed.charge,
      elements,
      steps: allSteps,
      rules: [...new Set(allRules)],
      warnings: [...new Set(allWarnings)],
      dataVersion: REFERENCE.version,
    });
    if (!result.sum.ok) {
      return { ok: false, input: String(input ?? ''), error: 'Internal oxidation-state sum check failed.' };
    }
    return result;
  } catch (err) {
    return { ok: false, input: String(input ?? ''), error: err.message || String(err) };
  }
}

// ---------------------------------------------------------------------------
// Equation parsing and exact linear balancing
// ---------------------------------------------------------------------------

const ARROW_RE = /(<=>|<->|<--|-->|<=|=>|->|<-|⇌|⇄|→|←|↔|⇒|⇐|⟺|⟹|=)/;

function splitSideText(side) {
  const s = String(side ?? '').trim();
  if (!s) return [];
  const parts = [];
  const re = /\s+\+\s+|\s*\+\s*(?=[A-Z0-9(\[·])(?!(?:\((?:s|l|g|aq|cr|am)\)))/g;
  let last = 0;
  let m;
  while ((m = re.exec(s))) {
    const piece = s.slice(last, m.index).trim();
    if (piece) parts.push(piece);
    last = m.index + m[0].length;
  }
  const tail = s.slice(last).trim();
  if (tail) parts.push(tail);
  return parts;
}

function parseSpeciesList(sideText) {
  const parts = splitSideText(sideText);
  const species = [];
  for (const part of parts) {
    const parsed = parseFormulaStrict(part);
    const formula = parsed.formula + (parsed.state ? `(${parsed.state})` : '');
    species.push({ raw: part, formula, parsed, coeff: F(parsed.coefficient) });
  }
  return species;
}

export function parseEquationStrict(input) {
  const original = String(input ?? '').trim();
  const text = normalizeChemText(original);
  if (!text) throw new Error('Empty equation');
  ARROW_RE.lastIndex = 0;
  const m = ARROW_RE.exec(text);
  if (!m) throw new Error('No reaction arrow found. Use e.g. "H2 + O2 -> H2O".');
  const arrow = m[1];
  let leftText = text.slice(0, m.index).trim();
  let rightText = text.slice(m.index + arrow.length).trim();
  let above = null;
  let below = null;
  const readBracket = () => {
    if (!rightText.startsWith('[')) return null;
    let depth = 0;
    for (let j = 0; j < rightText.length; j++) {
      if (rightText[j] === '[') depth++;
      else if (rightText[j] === ']') {
        depth--;
        if (depth === 0) {
          const val = rightText.slice(1, j);
          rightText = rightText.slice(j + 1).trim();
          return val;
        }
      }
    }
    return null;
  };
  above = readBracket();
  if (above !== null) below = readBracket();
  if (!leftText || !rightText) throw new Error('Both sides of the reaction must contain at least one species.');
  const left = parseSpeciesList(leftText);
  const right = parseSpeciesList(rightText);
  if (!left.length || !right.length) throw new Error('Both sides of the reaction must contain at least one species.');
  return { ok: true, raw: original, text, arrow, above, below, leftText, rightText, left, right };
}

export function parseEquation(input) {
  try {
    return parseEquationStrict(input);
  } catch (err) {
    return { ok: false, raw: String(input ?? ''), error: err.message || String(err) };
  }
}

function rrefFractions(matrix, cols) {
  const R = matrix.map((row) => row.map((v) => F(v)));
  const rows = R.length;
  const pivots = [];
  let row = 0;
  for (let col = 0; col < cols && row < rows; col++) {
    let sel = -1;
    for (let r = row; r < rows; r++) {
      if (!R[r][col].isZero()) {
        sel = r;
        break;
      }
    }
    if (sel === -1) continue;
    [R[row], R[sel]] = [R[sel], R[row]];
    const pv = R[row][col];
    for (let c = 0; c < cols; c++) R[row][c] = R[row][c].div(pv);
    for (let r = 0; r < rows; r++) {
      if (r !== row && !R[r][col].isZero()) {
        const f = R[r][col];
        for (let c = 0; c < cols; c++) R[r][c] = R[r][c].sub(f.mul(R[row][c]));
      }
    }
    pivots.push(col);
    row++;
  }
  return { R, pivots };
}

function nullspaceBasis(matrix, cols) {
  const { R, pivots } = rrefFractions(matrix, cols);
  const pivotSet = new Set(pivots);
  const free = [];
  for (let c = 0; c < cols; c++) if (!pivotSet.has(c)) free.push(c);
  const basis = [];
  for (const fc of free) {
    const vec = Array.from({ length: cols }, () => F(0));
    vec[fc] = F(1);
    pivots.forEach((pc, pi) => {
      vec[pc] = R[pi][fc].neg();
    });
    basis.push(vec);
  }
  return { basis, free, R, pivots };
}

function integerVector(vec) {
  let L = 1n;
  for (const x of vec) L = bigLcm(L, x.d);
  let ints = vec.map((x) => (x.n * L) / x.d);
  if (ints.every((v) => v < 0n)) ints = ints.map((v) => -v);
  let g = 0n;
  for (const v of ints) g = bigGcd(g, v);
  if (g === 0n) g = 1n;
  ints = ints.map((v) => v / g);
  return ints;
}

function speciesDisplayOrder(list) {
  const rank = (f) => {
    if (f === 'H2O') return 1;
    if (f === 'H^+' || f === 'OH^-') return 2;
    if (f === 'e^-') return 3;
    return 0;
  };
  return list
    .map((s, i) => ({ ...s, i }))
    .sort((a, b) => {
      const ra = rank(a.formula);
      const rb = rank(b.formula);
      if (ra !== rb) return ra - rb;
      return a.i - b.i;
    });
}

function formatSideList(list) {
  const ordered = speciesDisplayOrder(list);
  return ordered
    .map((s) => {
      const c = s.coeff;
      const cStr = c.eq(F(1)) ? '' : c.toString();
      return `${cStr}${s.formula}`;
    })
    .join(' + ');
}

function formatEquationSides(left, right, arrow = '->') {
  return `${formatSideList(left)} ${arrow} ${formatSideList(right)}`;
}

function balanceAtomsAndCharge(speciesLeft, speciesRight) {
  const atoms = {};
  let leftCharge = F(0);
  let rightCharge = F(0);
  for (const s of speciesLeft) {
    for (const [el, n] of Object.entries(s.parsed.elements)) {
      atoms[el] = atoms[el] || { left: 0, right: 0 };
      atoms[el].left += n * s.coeff.toNumber();
    }
    leftCharge = leftCharge.add(s.parsed.chargeFraction.mul(s.coeff));
  }
  for (const s of speciesRight) {
    for (const [el, n] of Object.entries(s.parsed.elements)) {
      atoms[el] = atoms[el] || { left: 0, right: 0 };
      atoms[el].right += n * s.coeff.toNumber();
    }
    rightCharge = rightCharge.add(s.parsed.chargeFraction.mul(s.coeff));
  }
  let atomsOk = true;
  const atomReport = {};
  for (const el of Object.keys(atoms).sort()) {
    const a = atoms[el];
    const ok = Math.abs(a.left - a.right) < 1e-9;
    if (!ok) atomsOk = false;
    atomReport[el] = { left: a.left, right: a.right, ok };
  }
  return {
    atoms: atomReport,
    atomsOk,
    charge: { left: leftCharge.toJson(), right: rightCharge.toJson(), leftExact: leftCharge.toString(), rightExact: rightCharge.toString(), ok: leftCharge.eq(rightCharge) },
    ok: atomsOk && leftCharge.eq(rightCharge),
  };
}

export function halfReactionCandidate(input, medium = null) {
  try {
    const normText = normalizeChemText(input);
    let chosenMedium = String(medium || '').toLowerCase();
    if (!['acidic', 'basic'].includes(chosenMedium)) {
      chosenMedium = /(?:^|[^A-Za-z])OH\^?-/.test(normText) && !/(?:^|[^A-Za-z])H\^?\+/.test(normText) ? 'basic' : 'acidic';
    }
    const result = tryHalfReactionBalance(input, chosenMedium);
    if (!result.ok) return null;
    const parsed = parseEquationStrict(result.equation);
    const out = [];
    for (const [side, list] of [['left', parsed.left], ['right', parsed.right]]) {
      for (const s of list) {
        out.push([side, speciesSignature(s.parsed.elements, s.parsed.chargeFraction), s.coeff]);
      }
    }
    return out;
  } catch (err) {
    return null;
  }
}

export function balanceChemicalEquation(input) {
  const parsed = parseEquation(input);
  if (!parsed.ok) return { ok: false, input: String(input ?? ''), error: parsed.error };
  try {
    const reactants = parsed.left;
    const products = parsed.right;
    const species = [...reactants, ...products];
    const columns = species.length;
    const parsedFormulas = species.map((s) => s.parsed);
    const elementSet = new Set();
    for (const p of parsedFormulas) for (const el of Object.keys(p.elements)) elementSet.add(el);
    const elements = [...elementSet].sort();
    const charged = parsedFormulas.some((p) => !p.chargeFraction.isZero());
    const rows = elements.length + (charged ? 1 : 0);
    if (rows === 0) throw new Error('Could not parse any elements from the reaction.');
    const matrix = Array.from({ length: rows }, () => Array.from({ length: columns }, () => F(0)));
    elements.forEach((el, r) => {
      parsedFormulas.forEach((p, c) => {
        const sign = c < reactants.length ? -1 : 1;
        matrix[r][c] = F((p.elements[el] || 0) * sign);
      });
    });
    if (charged) {
      parsedFormulas.forEach((p, c) => {
        const sign = c < reactants.length ? -1 : 1;
        matrix[rows - 1][c] = p.chargeFraction.mul(F(sign));
      });
    }
    const targets = species.map((s, c) => [
      c < reactants.length ? 'left' : 'right',
      speciesSignature(s.parsed.elements, s.parsed.chargeFraction),
    ]);
    const preferred = [];
    const candidate = halfReactionCandidate(input);
    if (candidate) {
      const aligned = alignPreferred(candidate, targets);
      if (aligned) preferred.push(aligned);
    }
    const chosen = chooseBalance(matrix, { maxAlternatives: 4, preferred });
    if (!chosen.ok) {
      if (chosen.code === 'no_nullspace') throw new Error('This reaction has no non-trivial balanced solution (no nullspace).');
      throw new Error('No strictly positive integer coefficients found for this reaction.');
    }
    const coeffs = chosen.coefficients.map((v) => Number(v));
    const arrowWithConditions = parsed.arrow
      + (parsed.above !== null ? `[${parsed.above}]` : '')
      + (parsed.below !== null ? `[${parsed.below}]` : '');
    const equationFor = (values) => {
      const leftItems = reactants.map((s, i) => ({ formula: s.formula, parsed: s.parsed, coeff: F(values[i]) }));
      const rightItems = products.map((s, i) => ({ formula: s.formula, parsed: s.parsed, coeff: F(values[reactants.length + i]) }));
      return formatEquationSides(leftItems, rightItems, arrowWithConditions);
    };
    const leftOut = reactants.map((s, i) => ({ formula: s.formula, parsed: s.parsed, coeff: F(coeffs[i]) }));
    const rightOut = products.map((s, i) => ({ formula: s.formula, parsed: s.parsed, coeff: F(coeffs[reactants.length + i]) }));
    const equation = equationFor(coeffs);
    const alternativeCoefficients = chosen.alternatives.map((vec) => vec.map((v) => Number(v)));
    const alternativeEquations = alternativeCoefficients.map((vec) => equationFor(vec));
    const check = balanceAtomsAndCharge(leftOut, rightOut);
    if (!check.ok) throw new Error('Internal balance verification failed.');
    const steps = [
      'Assign unknown coefficients to each species.',
      'Write one atom-conservation equation per element, plus charge conservation if ionic.',
      'Row-reduce the composition matrix and choose the smallest positive integer nullspace vector.',
    ];
    if (chosen.underdetermined) {
      if (chosen.selectionRule === 'half-reaction-preference') {
        steps.push(
          `The reaction is underdetermined (${chosen.degreesOfFreedom} independent balances); `
          + 'the balance from the paired half-reactions was selected.',
        );
      } else {
        steps.push(
          `The reaction is underdetermined (${chosen.degreesOfFreedom} independent balances); `
          + 'the preferred stoichiometry has the smallest total number of formula units.',
        );
      }
      if (alternativeEquations.length) steps.push(`Other valid balances: ${alternativeEquations.join('; ')}`);
    }
    steps.push(`Coefficients: ${species.map((s, i) => `${s.formula}: ${coeffs[i]}`).join(', ')}`);
    steps.push('Verify atom and charge conservation.');
    return {
      ok: true,
      input: String(input ?? ''),
      reactants: reactants.map((s) => s.formula),
      products: products.map((s) => s.formula),
      coefficients: coeffs,
      reactantCoefficients: coeffs.slice(0, reactants.length),
      productCoefficients: coeffs.slice(reactants.length),
      equation,
      balanced: equation,
      latex: `\\ce{${equation}}`,
      elements,
      charged,
      verified: check.ok,
      atoms: check.atoms,
      charge: check.charge,
      underdetermined: chosen.underdetermined,
      degreesOfFreedom: chosen.degreesOfFreedom,
      alternatives: alternativeEquations,
      alternativeCoefficients,
      selectionRule: chosen.selectionRule,
      steps,
    };
  } catch (err) {
    return { ok: false, input: String(input ?? ''), error: err.message || String(err) };
  }
}

function oxStateForSpecies(formula, cache) {
  if (cache.has(formula)) return cache.get(formula);
  const res = assignOxidationStates(formula);
  cache.set(formula, res);
  return res;
}

function pairElementTransitions(element, leftEntries, rightEntries) {
  const L = leftEntries
    .filter((e) => e.count.cmp(F(0)) > 0)
    .map((e) => ({ ...e, rem: e.count }))
    .sort((a, b) => {
      const c = a.os.cmp(b.os);
      if (c !== 0) return c;
      return a.species < b.species ? -1 : a.species > b.species ? 1 : 0;
    });
  const R = rightEntries
    .filter((e) => e.count.cmp(F(0)) > 0)
    .map((e) => ({ ...e, rem: e.count }))
    .sort((a, b) => {
      const c = a.os.cmp(b.os);
      if (c !== 0) return c;
      return a.species < b.species ? -1 : a.species > b.species ? 1 : 0;
    });
  const transitions = [];
  let i = 0;
  let j = 0;
  while (i < L.length && j < R.length) {
    const q = L[i].rem.cmp(R[j].rem) <= 0 ? L[i].rem : R[j].rem;
    if (q.cmp(F(0)) > 0) {
      const diff = R[j].os.sub(L[i].os);
      if (!diff.isZero()) {
        transitions.push({
          element,
          from: L[i].os,
          to: R[j].os,
          count: q,
          deltaPerAtom: diff,
          electrons: q.mul(diff.abs()),
          type: diff.isPos() ? 'oxidation' : 'reduction',
          reactantSpecies: L[i].species,
          productSpecies: R[j].species,
        });
      }
      L[i].rem = L[i].rem.sub(q);
      R[j].rem = R[j].rem.sub(q);
    }
    if (L[i].rem.isZero()) i++;
    if (R[j].rem.isZero()) j++;
  }
  const unmatchedLeft = L.slice(i).reduce((a, e) => a.add(e.rem), F(0));
  const unmatchedRight = R.slice(j).reduce((a, e) => a.add(e.rem), F(0));
  return { transitions, unmatchedLeft, unmatchedRight };
}

function aggregateTransitions(transitions) {
  const map = new Map();
  for (const t of transitions) {
    const key = [t.element, t.from.toString(), t.to.toString(), t.type, t.reactantSpecies, t.productSpecies].join('|');
    if (!map.has(key)) map.set(key, { ...t, count: F(0), electrons: F(0) });
    const e = map.get(key);
    e.count = e.count.add(t.count);
    e.electrons = e.electrons.add(t.electrons);
  }
  return [...map.values()].sort((a, b) => {
    if (a.element !== b.element) return a.element < b.element ? -1 : 1;
    return a.from.cmp(b.from);
  });
}

export function analyzeRedox(input) {
  const parsed = parseEquation(input);
  if (!parsed.ok) return { ok: false, input: String(input ?? ''), error: parsed.error };
  try {
    const cache = new Map();
    const describeSpecies = (s) => {
      const ox = oxStateForSpecies(s.formula, cache);
      if (!ox.ok) throw new Error(`Cannot assign oxidation states for ${s.formula}: ${ox.error}`);
      return {
        formula: s.formula,
        coefficient: s.coeff.toJson(),
        coefficientExact: s.coeff.toString(),
        charge: s.parsed.charge,
        elements: s.parsed.elements,
        oxidationStates: ox.oxidationStates,
        oxidationStatesExact: ox.oxidationStatesExact,
        sites: ox.sites,
        _ox: ox,
        _parsed: s.parsed,
        _coeff: s.coeff,
      };
    };
    const reactants = parsed.left.map(describeSpecies);
    const products = parsed.right.map(describeSpecies);
    const check = balanceAtomsAndCharge(
      reactants.map((r) => ({ formula: r.formula, parsed: r._parsed, coeff: r._coeff })),
      products.map((r) => ({ formula: r.formula, parsed: r._parsed, coeff: r._coeff })),
    );
    const leftByEl = {};
    const rightByEl = {};
    for (const sp of reactants) {
      for (const site of sp._ox.sites) {
        leftByEl[site.element] = leftByEl[site.element] || [];
        leftByEl[site.element].push({ os: F(site.exact), count: F(site.count).mul(sp._coeff), species: sp.formula });
      }
    }
    for (const sp of products) {
      for (const site of sp._ox.sites) {
        rightByEl[site.element] = rightByEl[site.element] || [];
        rightByEl[site.element].push({ os: F(site.exact), count: F(site.count).mul(sp._coeff), species: sp.formula });
      }
    }
    const elements = [...new Set([...Object.keys(leftByEl), ...Object.keys(rightByEl)])].sort();
    const allTransitions = [];
    const unmatched = {};
    for (const el of elements) {
      const { transitions, unmatchedLeft, unmatchedRight } = pairElementTransitions(el, leftByEl[el] || [], rightByEl[el] || []);
      for (const t of transitions) allTransitions.push(t);
      if (!unmatchedLeft.isZero() || !unmatchedRight.isZero()) {
        unmatched[el] = { left: unmatchedLeft.toString(), right: unmatchedRight.toString() };
      }
    }
    const transitions = aggregateTransitions(allTransitions);
    let lost = F(0);
    let gained = F(0);
    for (const t of transitions) {
      if (t.type === 'oxidation') lost = lost.add(t.electrons);
      else gained = gained.add(t.electrons);
    }
    const elementMap = new Map();
    for (const t of transitions) {
      if (!elementMap.has(t.element)) {
        elementMap.set(t.element, {
          element: t.element,
          oxidisedAtoms: F(0),
          reducedAtoms: F(0),
          electronsLost: F(0),
          electronsGained: F(0),
          transitions: [],
        });
      }
      const e = elementMap.get(t.element);
      e.transitions.push(t);
      if (t.type === 'oxidation') {
        e.oxidisedAtoms = e.oxidisedAtoms.add(t.count);
        e.electronsLost = e.electronsLost.add(t.electrons);
      } else {
        e.reducedAtoms = e.reducedAtoms.add(t.count);
        e.electronsGained = e.electronsGained.add(t.electrons);
      }
    }
    const elementChanges = [...elementMap.values()].map((e) => ({
      element: e.element,
      type: e.oxidisedAtoms.isPos() && e.reducedAtoms.isPos() ? 'both' : e.oxidisedAtoms.isPos() ? 'oxidation' : 'reduction',
      oxidisedAtoms: e.oxidisedAtoms.toJson(),
      reducedAtoms: e.reducedAtoms.toJson(),
      electronsLost: e.electronsLost.toJson(),
      electronsGained: e.electronsGained.toJson(),
      transitions: e.transitions.map((t) => ({
        from: t.from.toJson(),
        to: t.to.toJson(),
        exactFrom: t.from.toString(),
        exactTo: t.to.toString(),
        atoms: t.count.toJson(),
        atomsExact: t.count.toString(),
        electrons: t.electrons.toJson(),
        electronsExact: t.electrons.toString(),
        type: t.type,
        reactantSpecies: t.reactantSpecies,
        productSpecies: t.productSpecies,
      })),
    }));
    const oxidisedElements = elementChanges.filter((e) => e.type === 'oxidation' || e.type === 'both').map((e) => e.element).sort();
    const reducedElements = elementChanges.filter((e) => e.type === 'reduction' || e.type === 'both').map((e) => e.element).sort();
    const agentMap = (list) => {
      const m = new Map();
      for (const t of transitions) {
        if (!list.includes(t.type)) continue;
        if (!m.has(t.reactantSpecies)) m.set(t.reactantSpecies, new Set());
        m.get(t.reactantSpecies).add(t.element);
      }
      return [...m.entries()]
        .map(([formula, els]) => ({ formula, elements: [...els].sort() }))
        .sort((a, b) => (a.formula < b.formula ? -1 : a.formula > b.formula ? 1 : 0));
    };
    const oxidisingAgents = agentMap(['reduction']);
    const reducingAgents = agentMap(['oxidation']);
    const steps = [];
    for (const t of transitions) {
      const verb = t.type === 'oxidation' ? 'oxidation (loses electrons)' : 'reduction (gains electrons)';
      steps.push(
        `${t.element}: ${t.from.toString()} → ${t.to.toString()} (${verb}); ` +
          `${t.count.toString()} atom${t.count.eq(F(1)) ? '' : 's'}, ${t.electrons.toString()} e^-; ` +
          `${t.reactantSpecies} → ${t.productSpecies}`,
      );
    }
    if (!transitions.length) steps.push('No element changes oxidation state: this is not a redox reaction.');
    else {
      steps.push(`Electrons lost = ${lost.toString()}; electrons gained = ${gained.toString()}${lost.eq(gained) ? ' (balanced)' : ' (equation is not balanced)'}.`);
      if (reducingAgents.length) steps.push(`Reducing agent${reducingAgents.length === 1 ? '' : 's'}: ${reducingAgents.map((a) => a.formula).join(', ')}`);
      if (oxidisingAgents.length) steps.push(`Oxidising agent${oxidisingAgents.length === 1 ? '' : 's'}: ${oxidisingAgents.map((a) => a.formula).join(', ')}`);
    }
    const publicSpecies = (sp) => ({
      formula: sp.formula,
      coefficient: sp.coefficient,
      coefficientExact: sp.coefficientExact,
      charge: sp.charge,
      elements: sp.elements,
      oxidationStates: sp.oxidationStates,
      oxidationStatesExact: sp.oxidationStatesExact,
      sites: sp.sites,
    });
    return {
      ok: true,
      input: String(input ?? ''),
      equation: parsed.text,
      proof: { atoms: check.atoms, charge: check.charge },
      balanced: check.ok,
      isRedox: transitions.length > 0,
      reactants: reactants.map(publicSpecies),
      products: products.map(publicSpecies),
      transitions: transitions.map((t) => ({
        element: t.element,
        from: t.from.toJson(),
        to: t.to.toJson(),
        exactFrom: t.from.toString(),
        exactTo: t.to.toString(),
        atoms: t.count.toJson(),
        atomsExact: t.count.toString(),
        electrons: t.electrons.toJson(),
        electronsExact: t.electrons.toString(),
        type: t.type,
        reactantSpecies: t.reactantSpecies,
        productSpecies: t.productSpecies,
      })),
      elementChanges,
      oxidisedElements,
      reducedElements,
      oxidizedElements: oxidisedElements,
      oxidisingAgents,
      reducingAgents,
      oxidizingAgents: oxidisingAgents,
      electronsTransferred: lost.toJson(),
      electronsTransferredExact: lost.toString(),
      electronBalance: {
        lost: lost.toJson(),
        gained: gained.toJson(),
        lostExact: lost.toString(),
        gainedExact: gained.toString(),
        balanced: lost.eq(gained),
      },
      unmatched,
      steps,
    };
  } catch (err) {
    return { ok: false, input: String(input ?? ''), error: err.message || String(err) };
  }
}

// ---------------------------------------------------------------------------
// Half-reactions and redox equation assembly
// ---------------------------------------------------------------------------

function speciesKeyParsed(parsed) {
  return `${elementsKey(parsed.elements)}|${parsed.chargeFraction.toString()}`;
}

function isElectronParsed(parsed) {
  return !!parsed.isElectron;
}

function isWaterParsed(parsed) {
  return elementsKey(parsed.elements) === 'H2O1' && parsed.chargeFraction.isZero();
}

function isProtonParsed(parsed) {
  return elementsKey(parsed.elements) === 'H1' && parsed.chargeFraction.eq(F(1));
}

function isHydroxideParsed(parsed) {
  return elementsKey(parsed.elements) === 'H1O1' && parsed.chargeFraction.eq(F(-1));
}

function isMediumSpecies(parsed) {
  return isElectronParsed(parsed) || isWaterParsed(parsed) || isProtonParsed(parsed) || isHydroxideParsed(parsed);
}

function makeList() {
  const list = [];
  return {
    list,
    add(formula, parsed, coeff) {
      const f = F(coeff);
      if (f.isZero()) return;
      const key = speciesKeyParsed(parsed);
      const existing = list.find((s) => speciesKeyParsed(s.parsed) === key);
      if (existing) {
        existing.coeff = existing.coeff.add(f);
        if (existing.coeff.isZero()) list.splice(list.indexOf(existing), 1);
      } else {
        list.push({ formula, parsed, coeff: f });
      }
    },
    clone() {
      const out = makeList();
      for (const s of list) out.add(s.formula, s.parsed, s.coeff);
      return out;
    },
    find(parsed) {
      const key = speciesKeyParsed(parsed);
      return list.find((s) => speciesKeyParsed(s.parsed) === key) || null;
    },
    remove(parsed) {
      const key = speciesKeyParsed(parsed);
      const idx = list.findIndex((s) => speciesKeyParsed(s.parsed) === key);
      if (idx >= 0) list.splice(idx, 1);
    },
    total(elements) {
      let tot = F(0);
      for (const s of list) {
        for (const [el, n] of Object.entries(s.parsed.elements)) {
          if (el === elements) tot = tot.add(s.coeff.mul(F(n)));
        }
      }
      return tot;
    },
    charge() {
      let tot = F(0);
      for (const s of list) tot = tot.add(s.parsed.chargeFraction.mul(s.coeff));
      return tot;
    },
    cancelCommon(other) {
      for (const s of [...list]) {
        const o = other.find(s.parsed);
        if (o) {
          const m = s.coeff.cmp(o.coeff) <= 0 ? s.coeff : o.coeff;
          s.coeff = s.coeff.sub(m);
          o.coeff = o.coeff.sub(m);
        }
      }
      for (const target of [this, other]) {
        for (let i = target.list.length - 1; i >= 0; i--) {
          if (target.list[i].coeff.isZero()) target.list.splice(i, 1);
        }
      }
    },
  };
}

function simplifyLists(left, right) {
  let L = 1n;
  for (const s of [...left.list, ...right.list]) L = bigLcm(L, s.coeff.d);
  let g = 0n;
  for (const s of [...left.list, ...right.list]) {
    const v = (s.coeff.n * L) / s.coeff.d;
    g = bigGcd(g, v < 0n ? -v : v);
  }
  if (g === 0n) g = 1n;
  for (const s of [...left.list, ...right.list]) {
    s.coeff = new Fraction((s.coeff.n * L) / s.coeff.d, g);
  }
  return g;
}

function listToPublic(list) {
  return speciesDisplayOrder(list).map((s) => ({
    formula: s.formula,
    coefficient: s.coeff.toJson(),
    coefficientExact: s.coeff.toString(),
  }));
}

function halfFormFromLists(left, right, arrow = '->') {
  const eq = formatEquationSides(left.list, right.list, arrow);
  const check = balanceAtomsAndCharge(left.list, right.list);
  return {
    left: listToPublic(left.list),
    right: listToPublic(right.list),
    equation: eq,
    latex: `\\ce{${eq}}`,
    atoms: check.atoms,
    charge: check.charge,
    verified: check.ok,
  };
}

function splitCoreAndMedium(sideSpecies) {
  const core = [];
  for (const s of sideSpecies) {
    if (isMediumSpecies(s.parsed)) continue;
    core.push(s);
  }
  return core;
}

function gcdn(a, b) {
  a = a < 0n ? -a : a;
  b = b < 0n ? -b : b;
  while (b) {
    const t = a % b;
    a = b;
    b = t;
  }
  return a || 1n;
}

export function balanceHalfReaction(input, options = {}) {
  try {
    let text = input;
    let inputMedium = null;
    if (input && typeof input === 'object') {
      if (typeof input.equation === 'string') text = input.equation;
      else if (typeof input.input === 'string') text = input.input;
      inputMedium = input.medium || null;
    }
    const parsed = parseEquationStrict(text);
    const mediumRaw = String(options.medium || inputMedium || '').toLowerCase();
    let medium = mediumRaw || (/(?:^|[^A-Za-z])OH\^?-/.test(parsed.text) && !/(?:^|[^A-Za-z])H\^?\+/.test(parsed.text) ? 'basic' : 'acidic');
    if (!['acidic', 'basic'].includes(medium)) throw new Error(`Unknown medium: ${options.medium} (use "acidic" or "basic")`);
    const arrow = options.arrow || '->';

    const coreLeft = splitCoreAndMedium(parsed.left);
    const coreRight = splitCoreAndMedium(parsed.right);
    const core = [...coreLeft, ...coreRight];
    if (!core.length) throw new Error('No redox-active species found in half-reaction.');

    const elementSet = new Set();
    for (const s of core) {
      for (const el of Object.keys(s.parsed.elements)) {
        if (el !== 'H' && el !== 'O') elementSet.add(el);
      }
    }
    const elements = [...elementSet].sort();
    const cols = core.length;
    const matrix = elements.map((el) =>
      core.map((s, idx) => {
        const sign = idx < coreLeft.length ? -1 : 1;
        return F((s.parsed.elements[el] || 0) * sign);
      }),
    );
    let coeffVec = null;
    if (elements.length === 0) {
      if (coreLeft.length <= 1 && coreRight.length <= 1) {
        coeffVec = core.map(() => F(1));
      } else {
        throw new Error('Half-reaction is underdetermined (multiple independent redox species).');
      }
    } else {
      const { basis } = nullspaceBasis(matrix, cols);
      if (!basis.length) throw new Error('Half-reaction has no non-trivial balanced solution.');
      if (basis.length > 1) throw new Error('Input is not a single half-reaction (more than one independent balance).');
      const vec = basis[0];
      if (vec.every((x) => x.isZero())) throw new Error('Half-reaction has zero coefficients.');
      if (vec.every((x) => x.isNeg())) coeffVec = vec.map((x) => x.neg());
      else if (vec.every((x) => x.isPos())) coeffVec = vec;
      else if (vec.every((x) => !x.isPos())) coeffVec = vec.map((x) => x.neg());
      else throw new Error('Half-reaction requires mixed-sign coefficients; check the input sides.');
    }
    let L = 1n;
    for (const x of coeffVec) L = bigLcm(L, x.d);
    let intVec = coeffVec.map((x) => (x.n * L) / x.d);
    let g = 0n;
    for (const v of intVec) g = gcdn(g, v);
    if (g === 0n) g = 1n;
    intVec = intVec.map((v) => v / g);
    if (intVec.every((v) => v < 0n)) intVec = intVec.map((v) => -v);

    const left = makeList();
    const right = makeList();
    core.forEach((s, idx) => {
      const target = idx < coreLeft.length ? left : right;
      target.add(s.formula, s.parsed, F(intVec[idx]));
    });

    const waterParsed = parseFormulaStrict('H2O');
    const protonParsed = parseFormulaStrict('H^+');
    const hydroxideParsed = parseFormulaStrict('OH^-');
    const electronParsed = parseFormulaStrict('e^-');

    const steps = [];
    const leftO = left.total('O');
    const rightO = right.total('O');
    if (leftO.cmp(rightO) > 0) {
      const n = leftO.sub(rightO);
      right.add('H2O', waterParsed, n);
      steps.push(`Balance O: add ${n.toString()} H2O to the product side.`);
    } else if (rightO.cmp(leftO) > 0) {
      const n = rightO.sub(leftO);
      left.add('H2O', waterParsed, n);
      steps.push(`Balance O: add ${n.toString()} H2O to the reactant side.`);
    }
    const leftH = left.total('H');
    const rightH = right.total('H');
    if (leftH.cmp(rightH) > 0) {
      const n = leftH.sub(rightH);
      right.add('H^+', protonParsed, n);
      steps.push(`Balance H: add ${n.toString()} H^+ to the product side.`);
    } else if (rightH.cmp(leftH) > 0) {
      const n = rightH.sub(leftH);
      left.add('H^+', protonParsed, n);
      steps.push(`Balance H: add ${n.toString()} H^+ to the reactant side.`);
    }
    const leftQ = left.charge();
    const rightQ = right.charge();
    if (leftQ.cmp(rightQ) > 0) {
      const n = leftQ.sub(rightQ);
      left.add('e^-', electronParsed, n);
      steps.push(`Balance charge: add ${n.toString()} e^- to the reactant side.`);
    } else if (rightQ.cmp(leftQ) > 0) {
      const n = rightQ.sub(leftQ);
      right.add('e^-', electronParsed, n);
      steps.push(`Balance charge: add ${n.toString()} e^- to the product side.`);
    }
    simplifyLists(left, right);

    const acidicLeft = left.clone();
    const acidicRight = right.clone();
    const acidicForm = halfFormFromLists(acidicLeft, acidicRight, arrow);
    if (!acidicForm.verified) throw new Error(`Internal acidic half-reaction verification failed: ${acidicForm.equation}`);

    const basicLeft = acidicLeft.clone();
    const basicRight = acidicRight.clone();
    for (const [sideList, otherList] of [[basicLeft, basicRight], [basicRight, basicLeft]]) {
      const proton = sideList.find(protonParsed);
      if (proton) {
        const c = proton.coeff;
        sideList.remove(protonParsed);
        sideList.add('H2O', waterParsed, c);
        otherList.add('OH^-', hydroxideParsed, c);
        steps.push(`Convert to basic medium: ${c.toString()} H^+ + ${c.toString()} OH^- -> ${c.toString()} H2O.`);
      }
    }
    basicLeft.cancelCommon(basicRight);
    simplifyLists(basicLeft, basicRight);
    const basicForm = halfFormFromLists(basicLeft, basicRight, arrow);
    if (!basicForm.verified) throw new Error(`Internal basic half-reaction verification failed: ${basicForm.equation}`);

    const chosenLeft = medium === 'basic' ? basicLeft : acidicLeft;
    const chosenRight = medium === 'basic' ? basicRight : acidicRight;
    const chosen = medium === 'basic' ? basicForm : acidicForm;
    const electronEntry = chosenLeft.find(electronParsed) || chosenRight.find(electronParsed);
    if (!electronEntry) throw new Error('Half-reaction does not transfer electrons.');
    const electrons = electronEntry.coeff;
    const electronSide = chosenLeft.find(electronParsed) ? 'reactant' : 'product';
    const type = electronSide === 'reactant' ? 'reduction' : 'oxidation';
    return {
      ok: true,
      input: String(text ?? ''),
      medium,
      type,
      electrons: electrons.toJson(),
      electronsExact: electrons.toString(),
      electronSide,
      equation: chosen.equation,
      latex: chosen.latex,
      left: chosen.left,
      right: chosen.right,
      acidic: acidicForm,
      basic: basicForm,
      atoms: chosen.atoms,
      charge: chosen.charge,
      verified: chosen.verified,
      steps: [
        ...steps,
        `Medium: ${medium}.`,
        `Half-reaction type: ${type}; ${electrons.toString()} electron${electrons.eq(F(1)) ? '' : 's'} on the ${electronSide} side.`,
        'Verify atom and charge balance.',
      ],
      dataVersion: REFERENCE.version,
    };
  } catch (err) {
    return { ok: false, input: String(typeof input === 'object' && input ? input.equation || input.input || '' : input ?? ''), error: err.message || String(err) };
  }
}

function halfListsFromForm(form) {
  const toList = (entries) => {
    const list = makeList();
    for (const e of entries) {
      const parsed = parseFormulaStrict(e.formula);
      list.add(e.formula, parsed, F(e.coefficient));
    }
    return list;
  };
  return { left: toList(form.left), right: toList(form.right) };
}

export function combineHalfReactions(oxidationInput, reductionInput, options = {}) {
  try {
    const mediumOpt = options.medium || 'acidic';
    const medium = String(mediumOpt).toLowerCase();
    if (!['acidic', 'basic'].includes(medium)) throw new Error(`Unknown medium: ${mediumOpt}`);
    const runHalf = (x) => {
      if (typeof x === 'string') return balanceHalfReaction(x, { medium });
      if (x && typeof x === 'object') {
        if (x.ok && x.acidic && x.basic) {
          const src = x.input || x.equation;
          return balanceHalfReaction(src, { medium });
        }
        if (typeof x.equation === 'string') return balanceHalfReaction(x.equation, { medium });
      }
      throw new Error('Each half-reaction must be a string or a balanceHalfReaction() result.');
    };
    let oxHalf = runHalf(oxidationInput);
    if (!oxHalf.ok) throw new Error(`Oxidation half-reaction: ${oxHalf.error}`);
    let redHalf = runHalf(reductionInput);
    if (!redHalf.ok) throw new Error(`Reduction half-reaction: ${redHalf.error}`);
    if (oxHalf.type === 'reduction' && redHalf.type === 'oxidation') {
      [oxHalf, redHalf] = [redHalf, oxHalf];
    }
    if (oxHalf.type !== 'oxidation' || redHalf.type !== 'reduction') {
      throw new Error(`Need one oxidation and one reduction half-reaction; got ${oxHalf.type} and ${redHalf.type}.`);
    }
    const eOx = F(oxHalf.electronsExact);
    const eRed = F(redHalf.electronsExact);
    if (!eOx.isInteger() || !eRed.isInteger()) throw new Error('Half-reaction electron counts must be integers.');
    const lcm = bigLcm(eOx.n, eRed.n);
    const mOx = lcm / eOx.n;
    const mRed = lcm / eRed.n;
    const oxForm = medium === 'basic' ? oxHalf.basic : oxHalf.acidic;
    const redForm = medium === 'basic' ? redHalf.basic : redHalf.acidic;
    const oxLists = halfListsFromForm(oxForm);
    const redLists = halfListsFromForm(redForm);
    const left = makeList();
    const right = makeList();
    for (const s of oxLists.left.list) left.add(s.formula, s.parsed, s.coeff.mul(F(mOx)));
    for (const s of oxLists.right.list) right.add(s.formula, s.parsed, s.coeff.mul(F(mOx)));
    for (const s of redLists.left.list) left.add(s.formula, s.parsed, s.coeff.mul(F(mRed)));
    for (const s of redLists.right.list) right.add(s.formula, s.parsed, s.coeff.mul(F(mRed)));
    const electronParsed = parseFormulaStrict('e^-');
    left.remove(electronParsed);
    right.remove(electronParsed);
    left.cancelCommon(right);
    const divisor = simplifyLists(left, right);
    const netElectrons = lcm / divisor;
    const check = balanceAtomsAndCharge(left.list, right.list);
    if (!check.ok) throw new Error('Combined half-reactions failed atom/charge verification.');
    const equation = formatEquationSides(left.list, right.list, '->');
    const steps = [
      `Oxidation: ${oxHalf.equation} (${oxHalf.electronsExact} e^-)`,
      `Reduction: ${redHalf.equation} (${redHalf.electronsExact} e^-)`,
      `LCM of electrons = ${lcm.toString()}: multiply oxidation by ${mOx.toString()}, reduction by ${mRed.toString()}.`,
      'Add the half-reactions, cancel electrons and common H2O/H+/OH- species.',
      ...(divisor !== 1n ? [`Divide all coefficients by ${divisor.toString()}.`] : []),
      `Balanced redox equation: ${equation}`,
      'Verify atom and charge balance.',
    ];
    return {
      ok: true,
      medium,
      equation,
      latex: `\\ce{${equation}}`,
      left: listToPublic(left.list),
      right: listToPublic(right.list),
      coefficients: [...left.list, ...right.list].map((s) => s.coeff.toJson()),
      electronsTransferred: Number(netElectrons),
      electronsTransferredExact: netElectrons.toString(),
      oxidation: {
        input: oxHalf.input,
        equation: oxHalf.equation,
        electronsExact: oxHalf.electronsExact,
        multiplier: Number(mOx),
      },
      reduction: {
        input: redHalf.input,
        equation: redHalf.equation,
        electronsExact: redHalf.electronsExact,
        multiplier: Number(mRed),
      },
      atoms: check.atoms,
      charge: check.charge,
      verified: check.ok,
      steps,
      dataVersion: REFERENCE.version,
    };
  } catch (err) {
    return { ok: false, error: err.message || String(err) };
  }
}

function equationSpeciesMaps(equation) {
  const parsed = parseEquationStrict(equation);
  const mapSide = (species) => {
    const m = new Map();
    for (const s of species) {
      const key = speciesKeyParsed(s.parsed);
      m.set(key, (m.get(key) || F(0)).add(s.coeff));
    }
    for (const [k, v] of [...m.entries()]) if (v.isZero()) m.delete(k);
    return m;
  };
  return { left: mapSide(parsed.left), right: mapSide(parsed.right) };
}

function mapsEqual(a, b) {
  if (a.size !== b.size) return false;
  for (const [k, v] of a.entries()) {
    if (!b.has(k) || !b.get(k).eq(v)) return false;
  }
  return true;
}

function equationsMatch(eqA, eqB) {
  try {
    const a = equationSpeciesMaps(eqA);
    const b = equationSpeciesMaps(eqB);
    return mapsEqual(a.left, b.left) && mapsEqual(a.right, b.right);
  } catch (err) {
    return false;
  }
}

function sameSpeciesSets(eqA, eqB) {
  try {
    const a = equationSpeciesMaps(eqA);
    const b = equationSpeciesMaps(eqB);
    const sameKeys = (x, y) => x.size === y.size && [...x.keys()].every((k) => y.has(k));
    return sameKeys(a.left, b.left) && sameKeys(a.right, b.right);
  } catch (err) {
    return false;
  }
}

export function deriveHalfReactions(equation, medium = 'acidic') {
  const analysis = analyzeRedox(equation);
  if (!analysis.ok) return { ok: false, error: analysis.error };
  if (!analysis.isRedox) return { ok: false, error: 'Equation is not a redox reaction.' };
  const pairsOf = (type) => {
    const seen = new Set();
    const out = [];
    for (const t of analysis.transitions) {
      if (t.type !== type) continue;
      const key = `${t.reactantSpecies}->${t.productSpecies}`;
      if (seen.has(key)) continue;
      seen.add(key);
      out.push({ reactant: t.reactantSpecies, product: t.productSpecies });
    }
    return out;
  };
  const tryPairs = (pairs, wantedType) => {
    const out = [];
    for (const p of pairs) {
      const res = balanceHalfReaction(`${p.reactant} -> ${p.product}`, { medium });
      if (res.ok && res.type === wantedType) out.push({ ...res, pair: p });
    }
    return out;
  };
  const oxCandidates = tryPairs(pairsOf('oxidation'), 'oxidation');
  const redCandidates = tryPairs(pairsOf('reduction'), 'reduction');
  if (!oxCandidates.length || !redCandidates.length) {
    return { ok: false, error: 'Could not balance a half-reaction for every changed species; write the reaction as a net ionic equation.' };
  }
  let firstCombined = null;
  for (const ox of oxCandidates) {
    for (const red of redCandidates) {
      const combined = combineHalfReactions(ox, red, { medium });
      if (!combined.ok) continue;
      if (!firstCombined) firstCombined = combined;
      if (equationsMatch(combined.equation, analysis.equation)) {
        return { ...combined, matchesInput: true, oxidationPair: ox.pair, reductionPair: red.pair };
      }
    }
  }
  if (firstCombined) {
    return {
      ok: false,
      error: 'Derived half-reactions do not reproduce the complete equation (spectator species are present); write the net ionic equation.',
      combined: firstCombined,
    };
  }
  return { ok: false, error: 'Could not combine half-reactions for this redox equation.' };
}

function tryHalfReactionBalance(input, medium) {
  let parsed;
  try {
    parsed = parseEquationStrict(input);
  } catch (err) {
    return { ok: false, error: err.message || String(err) };
  }
  // Water/H+/OH- may be the product or reactant of a half-reaction (e.g.
  // O2 -> H2O), so they stay in the candidate pool; electrons do not.
  const gather = (side) => side.filter((s) => !isElectronParsed(s.parsed));
  const leftCore = gather(parsed.left);
  const rightCore = gather(parsed.right);
  const cache = new Map();
  const ox = (s) => {
    if (!cache.has(s.formula)) cache.set(s.formula, assignOxidationStates(s.formula));
    return cache.get(s.formula);
  };
  const candidates = new Map();
  for (const r of leftCore) {
    const ro = ox(r);
    if (!ro.ok) continue;
    for (const p of rightCore) {
      const po = ox(p);
      if (!po.ok) continue;
      for (const rs of ro.sites) {
        for (const ps of po.sites) {
          if (rs.element !== ps.element) continue;
          const from = F(rs.exact);
          const to = F(ps.exact);
          const cmp = to.cmp(from);
          if (cmp === 0) continue;
          const type = cmp > 0 ? 'oxidation' : 'reduction';
          const key = `${r.formula}->${p.formula}|${type}`;
          if (!candidates.has(key)) candidates.set(key, { reactant: r.formula, product: p.formula, type });
        }
      }
    }
  }
  const oxHalves = [];
  const redHalves = [];
  for (const c of candidates.values()) {
    const h = balanceHalfReaction(`${c.reactant} -> ${c.product}`, { medium });
    if (!h.ok) continue;
    if (h.type === 'oxidation') oxHalves.push(h);
    else redHalves.push(h);
  }
  if (!oxHalves.length || !redHalves.length) return { ok: false, error: 'No half-reaction pair available.' };
  for (const o of oxHalves) {
    for (const r of redHalves) {
      const combined = combineHalfReactions(o, r, { medium });
      if (!combined.ok) continue;
      if (sameSpeciesSets(combined.equation, parsed.text)) {
        return { ...combined, matchesInput: true };
      }
    }
  }
  return { ok: false, error: 'No half-reaction pair reproduces the species set of the equation.' };
}

export function balanceRedoxEquation(input, options = {}) {
  const normText = normalizeChemText(input);
  const autoMedium = /(?:^|[^A-Za-z])OH\^?-/.test(normText) && !/(?:^|[^A-Za-z])H\^?\+/.test(normText) ? 'basic' : 'acidic';
  const medium = String(options.medium || autoMedium).toLowerCase();
  if (!['acidic', 'basic'].includes(medium)) {
    return { ok: false, input: String(input ?? ''), error: `Unknown medium: ${options.medium}` };
  }
  const halfBal = tryHalfReactionBalance(input, medium);
  let equation = null;
  let baseSummary = null;
  let method = null;
  if (halfBal.ok) {
    equation = halfBal.equation;
    method = 'half-reactions';
    const p = parseEquationStrict(equation);
    const coeffs = [...p.left.map((s) => s.coeff), ...p.right.map((s) => s.coeff)].map((c) => c.toJson());
    const check = balanceAtomsAndCharge(p.left, p.right);
    baseSummary = {
      reactants: p.left.map((s) => s.formula),
      products: p.right.map((s) => s.formula),
      coefficients: coeffs,
      reactantCoefficients: coeffs.slice(0, p.left.length),
      productCoefficients: coeffs.slice(p.left.length),
      verified: check.ok,
      atoms: check.atoms,
      charge: check.charge,
    };
    const meta = balanceChemicalEquation(input);
    if (meta.ok) {
      for (const key of ['underdetermined', 'degreesOfFreedom', 'selectionRule', 'alternatives', 'alternativeCoefficients']) {
        baseSummary[key] = meta[key];
      }
    } else {
      baseSummary.underdetermined = false;
      baseSummary.degreesOfFreedom = 1;
      baseSummary.selectionRule = 'smallest-total-coefficients';
      baseSummary.alternatives = [];
      baseSummary.alternativeCoefficients = [];
    }
  } else {
    const bal = balanceChemicalEquation(input);
    if (!bal.ok) return bal;
    equation = bal.equation;
    method = 'linear-system';
    baseSummary = bal;
  }
  const analysis = analyzeRedox(equation);
  if (!analysis.ok) return { ok: false, input: String(input ?? ''), error: analysis.error };
  const derived = deriveHalfReactions(equation, medium);
  const steps = [
    method === 'half-reactions'
      ? 'Balanced by the half-reaction method (electrons equalised between oxidation and reduction).'
      : 'Balanced by exact atom/charge conservation (linear system).',
    ...analysis.steps,
  ];
  if (baseSummary.underdetermined) {
    steps.push(
      `The reaction is underdetermined (${baseSummary.degreesOfFreedom ?? 0} independent balances); `
      + 'the preferred balance is shown above.',
    );
    if (baseSummary.alternatives && baseSummary.alternatives.length) {
      steps.push(`Other valid balances: ${baseSummary.alternatives.join('; ')}`);
    }
  }
  steps.push(...(derived.ok ? derived.steps : [`Half-reaction split: ${derived.error}`]));
  return {
    ok: true,
    input: String(input ?? ''),
    equation,
    balanced: equation,
    latex: `\\ce{${equation}}`,
    reactants: baseSummary.reactants,
    products: baseSummary.products,
    coefficients: baseSummary.coefficients,
    reactantCoefficients: baseSummary.reactantCoefficients,
    productCoefficients: baseSummary.productCoefficients,
    verified: baseSummary.verified,
    atoms: baseSummary.atoms,
    charge: baseSummary.charge,
    underdetermined: baseSummary.underdetermined ?? false,
    degreesOfFreedom: baseSummary.degreesOfFreedom ?? 0,
    alternatives: baseSummary.alternatives ?? [],
    alternativeCoefficients: baseSummary.alternativeCoefficients ?? [],
    selectionRule: baseSummary.selectionRule ?? 'smallest-total-coefficients',
    method,
    medium,
    analysis,
    halfReactions: derived.ok ? derived : null,
    halfReactionsError: derived.ok ? null : derived.error,
    steps,
    dataVersion: REFERENCE.version,
  };
}

// ---------------------------------------------------------------------------
// Formatting helpers
// ---------------------------------------------------------------------------

export function formatOxidationStates(input) {
  const result = typeof input === 'string' ? assignOxidationStates(input) : input;
  if (!result || !result.ok) return `Error: ${result ? result.error : 'invalid input'}`;
  const parts = [];
  const els = Object.keys(result.oxidationStatesExact).sort();
  for (const el of els) {
    const sites = (result.sites || []).filter((s) => s.element === el);
    const distinct = new Set(sites.map((s) => s.exact));
    const signed = (v) => (v.startsWith('-') || v === '0' ? v : `+${v}`);
    if (distinct.size > 1) {
      const detail = sites.map((s) => `${signed(s.exact)}${s.label ? ` (${s.label})` : ''}`).join(', ');
      parts.push(`${el}: ${detail}`);
    } else {
      parts.push(`${el}: ${signed(result.oxidationStatesExact[el])}`);
    }
  }
  return parts.join(', ');
}

export function oxidationStatesToLatex(input) {
  const result = typeof input === 'string' ? assignOxidationStates(input) : input;
  if (!result || !result.ok) return '';
  return Object.keys(result.oxidationStatesExact)
    .sort()
    .map((el) => {
      const v = result.oxidationStatesExact[el];
      const sup = v === '0' ? '0' : v.startsWith('-') ? v : `+${v}`;
      return `\\mathrm{${el}}^{${sup}}`;
    })
    .join(', ');
}

export function toLatex(equationOrSpecies) {
  const raw = String(equationOrSpecies ?? '').trim();
  if (raw.startsWith('\\ce{')) return raw;
  return `\\ce{${raw}}`;
}

export function formatRedoxAnalysis(input) {
  const a = typeof input === 'string' ? analyzeRedox(input) : input;
  if (!a || !a.ok) return `Error: ${a ? a.error : 'invalid input'}`;
  if (!a.isRedox) return 'Not a redox reaction (no element changes oxidation state).';
  const lines = [];
  for (const t of a.transitions) {
    lines.push(`${t.element}: ${t.exactFrom} → ${t.exactTo} (${t.type}); ${t.atomsExact} atom(s), ${t.electronsExact} e^-; ${t.reactantSpecies} → ${t.productSpecies}`);
  }
  lines.push(`Electrons transferred: ${a.electronsTransferredExact}`);
  if (a.reducingAgents.length) lines.push(`Reducing agent(s): ${a.reducingAgents.map((x) => x.formula).join(', ')}`);
  if (a.oxidisingAgents.length) lines.push(`Oxidising agent(s): ${a.oxidisingAgents.map((x) => x.formula).join(', ')}`);
  return lines.join('\n');
}

export { REFERENCE };

export default {
  REFERENCE,
  Fraction,
  normalizeUnicodeScripts,
  normalizeChemText,
  parseFormula,
  parseFormulaStrict,
  parseEquation,
  parseEquationStrict,
  assignOxidationStates,
  analyzeRedox,
  balanceChemicalEquation,
  balanceHalfReaction,
  combineHalfReactions,
  deriveHalfReactions,
  balanceRedoxEquation,
  formatOxidationStates,
  oxidationStatesToLatex,
  formatRedoxAnalysis,
  toLatex,
};
