/**
 * Chemical nomenclature engine: formula <-> name conversion.
 *
 * Pure ES module, no runtime dependencies. The tables live in
 * `nomenclature-data.js` (generated from `data/nomenclature.json`) so the
 * module works offline in the browser, in Node and inside Word/PowerPoint panes.
 *
 * Plain formula grammar:
 *   - element symbols with integer subscripts: H2O, Ca(OH)2, Fe(CN)6
 *   - hydrate dots: CuSO4·5H2O (also written with '.', '*', '⋅')
 *   - charges: Fe^2+, Fe^{2+}, SO4^2-, MnO4^-, NH4+ (a trailing sign with no
 *     caret is a unit charge unless the token is a single element symbol, in
 *     which case trailing digits are the charge: Fe2+ = Fe^2+, O2- = O^2-)
 *   - optional leading coefficient and trailing state: 2 H2O (l)
 * Unicode subscripts and superscripts (CuSO₄·5H₂O, Fe²⁺) are accepted.
 */
import DATA from './nomenclature-data.js';

export const VERSION = DATA.meta.version;

const FORMAT_STYLES = ['plain', 'unicode', 'latex', 'mhchem', 'html'];

const SUB_DIGITS = '₀₁₂₃₄₅₆₇₈₉';
const SUP_DIGITS = '⁰¹²³⁴⁵⁶⁷⁸⁹';
const SUP_MAP = {
  '⁰': '0', '¹': '1', '²': '2', '³': '3', '⁴': '4', '⁵': '5', '⁶': '6', '⁷': '7', '⁸': '8', '⁹': '9',
  '⁺': '+', '⁻': '-'
};

const ROMAN_VALUES = { i: 1, ii: 2, iii: 3, iv: 4, v: 5, vi: 6, vii: 7, viii: 8 };

class NomenclatureError extends Error {
  constructor(code, message, suggestions = []) {
    super(message);
    this.name = 'NomenclatureError';
    this.code = code;
    this.suggestions = suggestions;
  }
}

// ---------------------------------------------------------------------------
// Normalisation helpers
// ---------------------------------------------------------------------------

function stripFormulaWrapper(input) {
  let t = String(input ?? '').trim();
  if (t.length >= 2 && t.startsWith('$') && t.endsWith('$')) t = t.slice(1, -1).trim();
  const m = t.match(/^\\(?:ce|mathrm|text)\{([\s\S]*)\}$/);
  if (m) t = m[1].trim();
  return t;
}

function normalizeNameKey(name) {
  let t = String(name ?? '').trim().toLowerCase();
  if (!t) return '';
  t = t.replace(/[−–—]/g, '-');
  t = t.replace(/[’‘]/g, "'");
  t = t.replace(/\s+/g, ' ');
  // Tighten Stock numerals: "iron (III) chloride" -> "iron(iii) chloride".
  t = t.replace(/\s*\(\s*([ivxlcdm]+|\d+\+?|\+?\d+)\s*\)/g, '($1)');
  t = t.replace(/\)(?=[a-z])/g, ') ');
  t = t.replace(/sulph/g, 'sulf').replace(/caesium/g, 'cesium').replace(/aluminium/g, 'aluminum');
  t = t.replace(/\.+$/, '').trim();
  return t;
}

function normalizeFormulaText(input) {
  let s = stripFormulaWrapper(input);
  // Unicode subscripts -> ASCII digits.
  s = s.replace(/[₀-₉]/g, (ch) => String(SUB_DIGITS.indexOf(ch)));
  // Unicode superscript runs -> caret form.
  s = s.replace(/[⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻]+/g, (run) => '^' + [...run].map((ch) => SUP_MAP[ch] || '').join(''));
  s = s.replace(/\^+/g, '^');
  s = s.replace(/[−–—]/g, '-');
  s = s.replace(/[⋅•∙*·.]/g, '·');
  let state = null;
  const st = s.match(/\s*\((s|l|g|aq|cr|am)\)\s*$/i);
  if (st) {
    state = st[1].toLowerCase();
    s = s.slice(0, st.index);
  }
  s = s.replace(/\s+/g, '');
  return { text: s, state };
}

function sortCounts(counts) {
  const out = {};
  for (const key of Object.keys(counts).sort()) {
    if (counts[key] > 0) out[key] = counts[key];
  }
  return out;
}

function countsSignature(counts) {
  return Object.keys(counts).sort().map((k) => `${k}:${counts[k]}`).join(',');
}

function ionSignature(counts, charge) {
  return `${countsSignature(counts)}|${charge}`;
}

function gcd(a, b) {
  a = Math.abs(a); b = Math.abs(b);
  while (b) { [a, b] = [b, a % b]; }
  return a || 1;
}

function dedupeStrings(list) {
  const seen = new Set();
  const out = [];
  for (const item of list) {
    if (item === null || item === undefined) continue;
    const s = String(item).trim();
    if (!s || seen.has(s)) continue;
    seen.add(s);
    out.push(s);
  }
  return out;
}

function fmtSigned(n) {
  return n > 0 ? `+${n}` : String(n);
}

function toSubscript(n) {
  return String(n).split('').map((d) => SUB_DIGITS[Number(d)]).join('');
}

function toSuperscript(n) {
  return String(n).split('').map((d) => SUP_DIGITS[Number(d)]).join('');
}

// ---------------------------------------------------------------------------
// Neutral formula parsing (no charge grammar)
// ---------------------------------------------------------------------------

const ELEMENT_SYMBOL_SET = new Set(DATA.elements.map((e) => e.symbol));

function parseNeutralCounts(text) {
  if (!text) throw new NomenclatureError('invalid_formula', 'The formula is empty.');
  const stack = [{ counts: {}, order: [], open: null }];
  let i = 0;
  while (i < text.length) {
    const ch = text[i];
    if (ch === '(' || ch === '[' || ch === '{') {
      stack.push({ counts: {}, order: [], open: ch });
      i += 1;
      continue;
    }
    if (ch === ')' || ch === ']' || ch === '}') {
      if (stack.length === 1) throw new NomenclatureError('invalid_formula', `Unmatched closing '${ch}' in formula.`);
      const frame = stack.pop();
      const expected = frame.open === '(' ? ')' : frame.open === '[' ? ']' : '}';
      if (ch !== expected) throw new NomenclatureError('invalid_formula', `Mismatched brackets '${frame.open}' and '${ch}' in formula.`);
      i += 1;
      let j = i;
      while (j < text.length && /[0-9]/.test(text[j])) j += 1;
      let mult = 1;
      if (j > i) {
        mult = parseInt(text.slice(i, j), 10);
        if (!(mult >= 1)) throw new NomenclatureError('invalid_formula', 'Subscripts must be positive integers.');
        i = j;
      }
      if (frame.order.length === 0) throw new NomenclatureError('invalid_formula', 'Empty parentheses in formula.');
      const parent = stack[stack.length - 1];
      for (const el of frame.order) {
        parent.counts[el] = (parent.counts[el] || 0) + frame.counts[el] * mult;
        if (!parent.order.includes(el)) parent.order.push(el);
      }
      continue;
    }
    if (/[A-Z]/.test(ch)) {
      let sym = ch;
      i += 1;
      if (i < text.length && /[a-z]/.test(text[i])) { sym += text[i]; i += 1; }
      if (!ELEMENT_SYMBOL_SET.has(sym)) {
        throw new NomenclatureError('invalid_formula', `Unknown element symbol '${sym}'.`);
      }
      let j = i;
      while (j < text.length && /[0-9]/.test(text[j])) j += 1;
      let count = 1;
      if (j > i) {
        count = parseInt(text.slice(i, j), 10);
        if (!(count >= 1)) throw new NomenclatureError('invalid_formula', 'Subscripts must be positive integers.');
        i = j;
      }
      const frame = stack[stack.length - 1];
      frame.counts[sym] = (frame.counts[sym] || 0) + count;
      if (!frame.order.includes(sym)) frame.order.push(sym);
      continue;
    }
    if (/[a-z]/.test(ch)) {
      throw new NomenclatureError('invalid_formula', `Lowercase letter '${ch}' does not start an element symbol.`);
    }
    if (/[0-9]/.test(ch)) {
      throw new NomenclatureError('invalid_formula', 'Unexpected digit in formula.');
    }
    throw new NomenclatureError('invalid_formula', `Unexpected character '${ch}' in formula.`);
  }
  if (stack.length !== 1) {
    throw new NomenclatureError('invalid_formula', `Unclosed '${stack[stack.length - 1].open}' in formula.`);
  }
  const base = stack[0];
  if (base.order.length === 0) throw new NomenclatureError('invalid_formula', 'The formula contains no elements.');
  return { counts: base.counts, order: base.order };
}

function splitTopLevelDots(text) {
  const segments = [];
  let depth = 0;
  let buf = '';
  for (const ch of text) {
    if (ch === '(' || ch === '[' || ch === '{') { depth += 1; buf += ch; continue; }
    if (ch === ')' || ch === ']' || ch === '}') { depth -= 1; if (depth < 0) throw new NomenclatureError('invalid_formula', 'Unbalanced brackets in formula.'); buf += ch; continue; }
    if (ch === '·' && depth === 0) { segments.push(buf); buf = ''; continue; }
    buf += ch;
  }
  if (depth !== 0) throw new NomenclatureError('invalid_formula', 'Unbalanced brackets in formula.');
  segments.push(buf);
  if (segments.some((s) => s.length === 0)) throw new NomenclatureError('invalid_formula', 'Empty part around a hydrate dot.');
  return segments;
}

function parseNeutralFormulaParts(body) {
  const segments = splitTopLevelDots(body);
  const baseText = segments[0];
  const base = parseNeutralCounts(baseText);
  const counts = { ...base.counts };
  const order = [...base.order];
  const hydrateParts = [];
  const otherAdducts = [];
  let hydrateCount = 0;
  const canonicalSegments = [baseText];
  for (let k = 1; k < segments.length; k += 1) {
    const seg = segments[k];
    const m = seg.match(/^(\d+)([\s\S]+)$/);
    let mult = 1;
    let rest = seg;
    if (m) {
      mult = parseInt(m[1], 10);
      if (!(mult >= 1)) throw new NomenclatureError('invalid_formula', 'Hydrate multipliers must be positive integers.');
      rest = m[2];
    }
    const p = parseNeutralCounts(rest);
    const keys = Object.keys(p.counts);
    const isWater = keys.length === 2 && p.counts.H === 2 && p.counts.O === 1;
    if (isWater) {
      hydrateCount += mult;
      hydrateParts.push({ multiplier: mult, formula: 'H2O' });
      canonicalSegments.push(`${mult > 1 ? mult : ''}H2O`);
    } else {
      otherAdducts.push({ multiplier: mult, formula: rest });
      canonicalSegments.push(`${mult > 1 ? mult : ''}${rest}`);
    }
    for (const el of keys) {
      counts[el] = (counts[el] || 0) + p.counts[el] * mult;
      if (!order.includes(el)) order.push(el);
    }
  }
  return {
    body: canonicalSegments.join('·'),
    baseBody: baseText,
    baseCounts: base.counts,
    baseOrder: base.order,
    counts,
    order,
    hydrateCount,
    hydrateParts,
    otherAdducts
  };
}

// ---------------------------------------------------------------------------
// Formula rendering
// ---------------------------------------------------------------------------

function canonicalChargeSuffix(charge, style = 'plain') {
  if (!charge) return '';
  const mag = Math.abs(charge);
  const sign = charge > 0 ? '+' : '-';
  if (style === 'plain') return `^${mag > 1 ? mag : ''}${sign}`;
  if (style === 'unicode') {
    return `${mag > 1 ? toSuperscript(mag) : ''}${charge > 0 ? '⁺' : '⁻'}`;
  }
  if (style === 'latex') return `^{${mag > 1 ? mag : ''}${sign}}`;
  if (style === 'mhchem') return mag > 1 ? `^${mag}${sign}` : sign;
  if (style === 'html') return `<sup>${mag > 1 ? mag : ''}${sign}</sup>`;
  return '';
}

function renderFormulaStyles(body, charge, coefficient) {
  let bodyPlain = '';
  let bodyUnicode = '';
  let bodyLatex = '';
  let bodyMhchem = '';
  let bodyHtml = '';
  let i = 0;
  let afterDot = false;
  const sep = { plain: '·', unicode: '·', latex: '\\cdot ', mhchem: '.', html: '·' };
  while (i < body.length) {
    const ch = body[i];
    if (ch === '·') {
      bodyPlain += sep.plain; bodyUnicode += sep.unicode; bodyLatex += sep.latex; bodyMhchem += sep.mhchem; bodyHtml += sep.html;
      i += 1;
      afterDot = true;
      continue;
    }
    if (afterDot && /[0-9]/.test(ch)) {
      let j = i;
      while (j < body.length && /[0-9]/.test(body[j])) j += 1;
      const digits = body.slice(i, j);
      bodyPlain += digits; bodyUnicode += digits; bodyLatex += digits; bodyMhchem += digits; bodyHtml += digits;
      i = j;
      afterDot = false;
      continue;
    }
    afterDot = false;
    if (/[0-9]/.test(ch)) {
      let j = i;
      while (j < body.length && /[0-9]/.test(body[j])) j += 1;
      const digits = body.slice(i, j);
      bodyPlain += digits;
      bodyUnicode += toSubscript(digits);
      bodyLatex += `_${digits}`;
      bodyMhchem += digits;
      bodyHtml += `<sub>${digits}</sub>`;
      i = j;
      continue;
    }
    bodyPlain += ch; bodyUnicode += ch;
    bodyLatex += ch === '{' || ch === '}' ? '' : ch;
    bodyMhchem += ch;
    bodyHtml += ch;
    i += 1;
  }
  const coef = coefficient && coefficient !== 1 ? String(coefficient) : '';
  const plain = `${coef}${bodyPlain}${canonicalChargeSuffix(charge, 'plain')}`;
  const unicode = `${coef}${bodyUnicode}${canonicalChargeSuffix(charge, 'unicode')}`;
  const latex = `${coef}\\mathrm{${bodyLatex}${canonicalChargeSuffix(charge, 'latex')}}`;
  const mhchem = `\\ce{${coef}${bodyMhchem}${canonicalChargeSuffix(charge, 'mhchem')}}`;
  const html = `${coef}${bodyHtml}${canonicalChargeSuffix(charge, 'html')}`;
  return { plain, unicode, latex, mhchem, html };
}

// ---------------------------------------------------------------------------
// Charge grammar
// ---------------------------------------------------------------------------

function knownIonBySignature(body, charge) {
  if (typeof IDX === 'undefined' || !IDX) return null;
  try {
    const parsed = parseNeutralCounts(body);
    return IDX.ionBySignature.get(ionSignature(parsed.counts, charge)) || null;
  } catch {
    return null;
  }
}

function extractCharge(text) {
  let m;
  const patterns = [
    /\^\{(\d*)([+-])\}$/,
    /\^\{([+-])(\d*)\}$/,
    /\^(\d*)([+-])$/,
    /\^([+-])(\d*)$/
  ];
  for (const re of patterns) {
    m = text.match(re);
    if (m) {
      let digits, signChar;
      if (re === patterns[0] || re === patterns[2]) { digits = m[1]; signChar = m[2]; }
      else { signChar = m[1]; digits = m[2]; }
      const body = text.slice(0, m.index);
      if (!body) throw new NomenclatureError('invalid_formula', 'A charge needs a formula before it.');
      const mag = digits === '' ? 1 : parseInt(digits, 10);
      if (!(mag >= 1)) throw new NomenclatureError('invalid_formula', 'Charge magnitude must be a positive integer.');
      if (body.includes('^')) throw new NomenclatureError('invalid_formula', 'Unexpected caret in formula.');
      return { body, charge: (signChar === '+' ? 1 : -1) * mag };
    }
  }
  if (text.includes('^')) throw new NomenclatureError('invalid_formula', 'Malformed charge notation; use ^2+, ^{2+}, ^+ or ^-.');
  if (!text.endsWith('+') && !text.endsWith('-')) {
    return { body: text, charge: 0 };
  }
  const sign = text.endsWith('+') ? 1 : -1;
  const stripped = text.slice(0, -1);
  if (!stripped) throw new NomenclatureError('invalid_formula', 'A charge needs a formula before it.');
  if (!/[0-9]$/.test(stripped)) {
    return { body: stripped, charge: sign };
  }
  // Single element token: trailing digits are the charge magnitude (Fe2+ = Fe^2+).
  const single = stripped.match(/^([A-Z][a-z]?)(\d+)$/);
  if (single) {
    const digits = single[2];
    if (digits.length === 1) {
      const mag = parseInt(digits, 10);
      if (!(mag >= 1)) throw new NomenclatureError('invalid_formula', 'Charge magnitude must be a positive integer.');
      return { body: single[1], charge: sign * mag };
    }
    const mag = parseInt(digits.slice(-1), 10);
    if (!(mag >= 1)) throw new NomenclatureError('invalid_formula', 'Charge magnitude must be a positive integer.');
    const countStr = digits.slice(0, -1);
    const body = single[1] + (countStr === '1' ? '' : countStr);
    return { body, charge: sign * mag };
  }
  // Multi-element plain form: disambiguate with the curated ion table when possible.
  const lastDigit = parseInt(stripped.slice(-1), 10);
  if (lastDigit >= 1) {
    const candB = stripped.slice(0, -1);
    if (candB && knownIonBySignature(candB, sign * lastDigit)) {
      return { body: candB, charge: sign * lastDigit };
    }
  }
  if (knownIonBySignature(stripped, sign)) {
    return { body: stripped, charge: sign };
  }
  return { body: stripped, charge: sign };
}

// ---------------------------------------------------------------------------
// Internal formula parser
// ---------------------------------------------------------------------------

function parseFormulaInternal(input) {
  const original = String(input ?? '');
  if (!original.trim()) throw new NomenclatureError('empty_input', 'Enter a chemical formula.');
  const norm = normalizeFormulaText(original);
  let text = norm.text;
  const state = norm.state;
  if (!text) throw new NomenclatureError('invalid_formula', 'The formula is empty.');
  let coefficient = 1;
  const cm = text.match(/^(\d+)(?=[A-Z(\[{])/);
  if (cm) {
    coefficient = parseInt(cm[1], 10);
    if (!(coefficient >= 1)) throw new NomenclatureError('invalid_formula', 'A coefficient must be a positive integer.');
    text = text.slice(cm[1].length);
  }
  const chargePart = extractCharge(text);
  const body = chargePart.body;
  const charge = chargePart.charge;
  if (!body) throw new NomenclatureError('invalid_formula', 'The formula is empty.');
  if (charge !== 0 && body.includes('·')) {
    throw new NomenclatureError('invalid_formula', 'A charge cannot be assigned to a hydrate formula.');
  }
  const parts = parseNeutralFormulaParts(body);
  const composition = sortCounts(parts.counts);
  let atomCount = 0;
  for (const n of Object.values(composition)) atomCount += n;
  const styles = renderFormulaStyles(parts.body, charge, coefficient);
  const baseChargeSuffix = canonicalChargeSuffix(charge, 'plain');
  return {
    input: original,
    formula: renderFormulaStyles(parts.body, charge, 1).plain,
    formulaUnicode: styles.unicode,
    formulaMhchem: styles.mhchem,
    formulaLatex: styles.latex,
    formulaHtml: styles.html,
    coefficient,
    state,
    charge,
    composition,
    atomCount,
    elements: parts.order,
    hydrateCount: parts.hydrateCount,
    hydrateParts: parts.hydrateParts,
    otherAdducts: parts.otherAdducts,
    baseFormula: parts.baseBody + baseChargeSuffix,
    baseBody: parts.baseBody,
    baseCounts: parts.baseCounts
  };
}

// ---------------------------------------------------------------------------
// Indexes over the shared tables
// ---------------------------------------------------------------------------

function buildIndexes() {
  const idx = {
    ionBySignature: new Map(),
    ionByName: new Map(),
    cations: [],
    anions: [],
    cationByKey: new Map(),
    anionByKey: new Map(),
    variableElementByName: new Map(),
    entryByName: new Map(),
    compoundByExact: new Map(),
    compoundByComp: new Map(),
    acidByExact: new Map(),
    acidByComp: new Map(),
    aliasByName: new Map(),
    aliasByKey: new Map(),
    covalentSecondWord: new Map(),
    prefixByValue: new Map(),
    prefixByName: new Map(),
    hydratePrefixByWord: new Map(),
    hydratePrefixByCount: new Map(),
    elementByNormName: new Map(),
    elementBySymbol: new Map(),
    nonmetalOrder: new Map(DATA.nonmetalOrder.map((s, i) => [s, i]))
  };

  function addUnique(map, key, value) {
    if (!key) return;
    if (!map.has(key)) { map.set(key, []); }
    const arr = map.get(key);
    if (!arr.includes(value)) arr.push(value);
  }

  // Elements
  for (const el of DATA.elements) {
    idx.elementBySymbol.set(el.symbol, el);
    idx.elementByNormName.set(normalizeNameKey(el.name), el);
    for (const a of el.aliases || []) idx.elementByNormName.set(normalizeNameKey(a), el);
  }

  // Prefixes and hydrate words
  for (const p of DATA.prefixes) {
    idx.prefixByValue.set(p.value, p);
    idx.prefixByName.set(p.name, p);
  }
  for (const h of DATA.hydratePrefixes) {
    idx.hydratePrefixByWord.set(h.word, h.count);
    idx.hydratePrefixByCount.set(h.count, h.word);
  }
  idx.hydratePrefixByCount.set(1, 'monohydrate');

  // Covalent second-word vocabulary
  for (const [sym, ide] of Object.entries(DATA.covalentAnionNames)) {
    for (const p of DATA.prefixes) {
      const words = sym === 'O'
        ? [p.oxideStem + 'oxide', p.name + 'oxide']
        : [p.name + ide];
      for (const w of new Set(words)) {
        if (!idx.covalentSecondWord.has(w)) idx.covalentSecondWord.set(w, { symbol: sym, count: p.value });
      }
    }
  }

  // Ions
  const allIons = [
    ...DATA.cations.map((ion) => ({ ...ion, type: 'cation' })),
    ...DATA.anions.map((ion) => ({ ...ion, type: 'anion' }))
  ];
  for (const ion of allIons) {
    if (ion.type === 'cation') idx.cations.push(ion); else idx.anions.push(ion);
    const parsed = parseNeutralCounts(ion.formula);
    ion.counts = parsed.counts;
    ion.order = parsed.order;
    const sig = ionSignature(ion.counts, ion.charge);
    if (idx.ionBySignature.has(sig)) {
      const prev = idx.ionBySignature.get(sig);
      throw new Error(`Duplicate ion signature for ${ion.formula} (${ion.name}) and ${prev.name}`);
    }
    idx.ionBySignature.set(sig, ion);
    const keys = [ion.name, ...(ion.aliases || [])];
    if (ion.type === 'cation' && ion.classical) keys.push(ion.classical);
    for (const k of keys) {
      const nk = normalizeNameKey(k);
      if (!nk) continue;
      const existing = idx.ionByName.get(nk);
      if (existing && existing !== ion) throw new Error(`Duplicate ion name key '${nk}'`);
      idx.ionByName.set(nk, ion);
    }
    if (ion.type === 'cation') {
      const baseKeys = [ion.name, ...(ion.aliases || [])];
      if (ion.classical) baseKeys.push(ion.classical);
      if (ion.element) {
        const baseName = normalizeNameKey(idx.elementBySymbol.get(ion.element).name);
        const os = ion.oxidationState;
        baseKeys.push(`${baseName}(${os})`);
        baseKeys.push(`${baseName}(${os}+)`);
        baseKeys.push(`${baseName}(+${os})`);
        baseKeys.push(`${baseName}(${Object.keys(ROMAN_VALUES).find((k) => ROMAN_VALUES[k] === os) || os})`);
        if (!ion.fixed) addUnique(idx.variableElementByName, baseName, ion);
      }
      for (const k of baseKeys) {
        const nk = normalizeNameKey(k);
        if (!nk) continue;
        const existing = idx.cationByKey.get(nk);
        if (existing && existing !== ion) throw new Error(`Duplicate cation name key '${nk}'`);
        idx.cationByKey.set(nk, ion);
      }
    } else {
      for (const k of keys) {
        const nk = normalizeNameKey(k);
        if (!nk) continue;
        const existing = idx.anionByKey.get(nk);
        if (existing && existing !== ion) throw new Error(`Duplicate anion name key '${nk}'`);
        idx.anionByKey.set(nk, ion);
      }
    }
  }

  // Molecular entries (compounds and acids)
  function registerEntry(entry, table) {
    const norm = normalizeFormulaText(entry.formula);
    if (norm.state) throw new Error(`Stored formula has a state suffix: ${entry.formula}`);
    const parts = parseNeutralFormulaParts(norm.text);
    const exactKey = parts.body;
    const compKey = countsSignature(parts.counts);
    const exactMap = table === 'acid' ? idx.acidByExact : idx.compoundByExact;
    const compMap = table === 'acid' ? idx.acidByComp : idx.compoundByComp;
    addUnique(exactMap, exactKey, entry);
    for (const aliasFormula of entry.formulaAliases || []) {
      const ap = parseNeutralFormulaParts(normalizeFormulaText(aliasFormula).text);
      addUnique(exactMap, ap.body, entry);
    }
    addUnique(compMap, compKey, entry);
    const nameKeys = [entry.name, entry.systematicName, ...(entry.aliases || [])];
    for (const nkRaw of nameKeys) {
      const nk = normalizeNameKey(nkRaw);
      if (!nk) continue;
      const existing = idx.entryByName.get(nk);
      if (existing && existing.entry !== entry) {
        throw new Error(`Duplicate compound/acid name key '${nk}': ${existing.entry.name} vs ${entry.name}`);
      }
      idx.entryByName.set(nk, { entry, table, matched: nkRaw === entry.name ? 'name' : (nkRaw === entry.systematicName ? 'systematic' : 'alias') });
    }
  }
  for (const a of DATA.acids) registerEntry(a, 'acid');
  for (const c of DATA.compounds) registerEntry(c, 'compound');

  // Common aliases
  for (const rec of DATA.commonAliases) {
    const norm = normalizeFormulaText(rec.formula);
    const parts = parseNeutralFormulaParts(norm.text);
    const exactKey = parts.body;
    const key = `${countsSignature(parts.counts)}|${parts.hydrateCount}`;
    const aliasRec = { name: rec.name, aliases: rec.aliases || [], formula: exactKey, note: rec.note || null };
    addUnique(idx.aliasByKey, key, aliasRec);
    const nameKeys = [rec.name, ...(rec.aliases || [])];
    for (const nkRaw of nameKeys) {
      const nk = normalizeNameKey(nkRaw);
      if (!nk) continue;
      const existing = idx.aliasByName.get(nk);
      if (existing && existing.formula !== exactKey) {
        throw new Error(`Duplicate common alias name key '${nk}': ${existing.formula} vs ${exactKey}`);
      }
      if (!existing) {
        idx.aliasByName.set(nk, { formula: exactKey, note: rec.note || null, matched: nkRaw });
      } else if (!existing.note && rec.note) {
        existing.note = rec.note;
      }
    }
  }
  return idx;
}

let IDX = null;

// ---------------------------------------------------------------------------
// Result construction
// ---------------------------------------------------------------------------

function aliasesForParsed(parsed) {
  const key = `${countsSignature(parsed.composition)}|${parsed.hydrateCount}`;
  const recs = IDX.aliasByKey.get(key) || [];
  const out = [];
  for (const rec of recs) {
    out.push(rec.name, ...rec.aliases);
  }
  return out;
}

function buildSuccess(direction, input, canonicalFormula, fields, originalParsed = null) {
  const p = parseFormulaInternal(canonicalFormula);
  const state = originalParsed ? originalParsed.state : p.state;
  const coefficient = originalParsed ? originalParsed.coefficient : p.coefficient;
  const name = fields.name;
  const systematicName = fields.systematicName || name;
  const aliases = dedupeStrings([
    ...(fields.aliases || []),
    ...(systematicName !== name ? [systematicName] : []),
    ...aliasesForParsed(p)
  ]).filter((a) => a !== name);
  const warnings = dedupeStrings(fields.warnings || []);
  if (Array.isArray(fields.candidates) && fields.candidates.length > 1) {
    const queryFormula = originalParsed ? originalParsed.formula : p.formula;
    const note = `Molecular formula ${queryFormula} is shared by ${fields.candidates.length} curated species: ${fields.candidates.map((c) => c.name).join(', ')}.`;
    if (!warnings.includes(note)) warnings.push(note);
  }
  return {
    ok: true,
    direction,
    input: String(input ?? ''),
    formula: p.formula,
    formulaUnicode: p.formulaUnicode,
    formulaMhchem: p.formulaMhchem,
    formulaLatex: p.formulaLatex,
    formulaHtml: p.formulaHtml,
    name,
    systematicName,
    aliases,
    kind: fields.kind,
    charge: p.charge,
    composition: p.composition,
    atomCount: p.atomCount,
    coefficient,
    state,
    hydrateCount: p.hydrateCount,
    ambiguous: !!fields.ambiguous,
    candidates: fields.candidates || [],
    warnings,
    steps: fields.steps || []
  };
}

function errorResult(direction, input, err) {
  const code = err && err.code ? err.code : 'error';
  const message = err && err.message ? err.message : String(err);
  const suggestions = err && Array.isArray(err.suggestions) ? err.suggestions : [];
  return { ok: false, direction, input: String(input ?? ''), error: { code, message }, suggestions };
}

function entrySuccess(direction, input, entry, originalParsed, steps, warnings = []) {
  return buildSuccess(direction, input, entry.formula, {
    name: entry.name,
    systematicName: entry.systematicName || entry.name,
    aliases: entry.aliases || [],
    kind: entry.kind,
    steps,
    warnings
  }, originalParsed);
}

function ionCanonicalFormula(ion) {
  return ion.formula + canonicalChargeSuffix(ion.charge, 'plain');
}

function ionSuccess(direction, input, ion, originalParsed, steps) {
  const aliases = [];
  for (const a of ion.aliases || []) aliases.push(`${a} ion`);
  if (ion.type === 'cation' && ion.classical) aliases.push(`${ion.classical} ion`);
  return buildSuccess(direction, input, ionCanonicalFormula(ion), {
    name: `${ion.name} ion`,
    systematicName: `${ion.name} ion`,
    aliases,
    kind: 'ion',
    steps
  }, originalParsed);
}

function hydrateWordFor(count) {
  const word = IDX.hydratePrefixByCount.get(count);
  if (!word) throw new NomenclatureError('unknown_formula', `No Greek prefix is tabulated for a ${count}-fold hydrate.`);
  return word;
}

// ---------------------------------------------------------------------------
// Formula -> name
// ---------------------------------------------------------------------------

function ionicMatches(counts) {
  const matches = [];
  const target = counts;
  for (const c of IDX.cations) {
    const cCounts = c.counts;
    for (const a of IDX.anions) {
      const aCounts = a.counts;
      const cq = c.charge;
      const aq = -a.charge;
      if (!(cq > 0) || !(aq > 0)) continue;
      const g = gcd(cq, aq);
      const x = aq / g;
      const y = cq / g;
      let ok = true;
      for (const el of Object.keys(target)) {
        const expected = x * (cCounts[el] || 0) + y * (aCounts[el] || 0);
        if (expected !== target[el]) { ok = false; break; }
      }
      if (ok) {
        for (const el of Object.keys(cCounts)) if (!(el in target)) { ok = false; break; }
      }
      if (ok) {
        for (const el of Object.keys(aCounts)) if (!(el in target)) { ok = false; break; }
      }
      if (ok) matches.push({ cation: c, anion: a, x, y, score: (c.priority || 0) + (a.priority || 0) });
    }
  }
  matches.sort((m, n) => {
    if (n.score !== m.score) return n.score - m.score;
    const nm = `${m.cation.name} ${m.anion.name}`;
    const nn = `${n.cation.name} ${n.anion.name}`;
    return nm < nn ? -1 : nm > nn ? 1 : 0;
  });
  return matches;
}

function ionPartFormula(ion, count) {
  if (count === 1) return ion.formula;
  return ion.kind === 'polyatomic' ? `(${ion.formula})${count}` : `${ion.formula}${count}`;
}

function assembleIonicFormula(cation, anion, x, y) {
  return ionPartFormula(cation, x) + ionPartFormula(anion, y);
}

function ionicNameFor(cation, anion) {
  return `${cation.name} ${anion.name}`;
}

function covalentPrefixWord(count, element, prefixByValue) {
  const p = prefixByValue.get(count);
  if (!p) return null;
  if (element === 'O') return p.oxideStem + 'oxide';
  return p.name + (DATA.covalentAnionNames[element] || '');
}

function covalentNameFor(counts) {
  const symbols = Object.keys(counts);
  if (symbols.length !== 2) return null;
  if (!symbols.every((s) => IDX.nonmetalOrder.has(s))) return null;
  const [a, b] = symbols;
  const e1 = IDX.nonmetalOrder.get(a) <= IDX.nonmetalOrder.get(b) ? a : b;
  const e2 = e1 === a ? b : a;
  const c1 = counts[e1];
  const c2 = counts[e2];
  if (c1 > 12 || c2 > 12) return null;
  if (c2 === 1) {
    const p2 = DATA.prefixes.find((p) => p.value === 1);
    if (!p2) return null;
  }
  const firstPrefix = c1 === 1 ? '' : (IDX.prefixByValue.get(c1)?.name || null);
  if (c1 > 1 && !firstPrefix) return null;
  const secondWord = covalentPrefixWord(c2, e2, IDX.prefixByValue);
  if (!secondWord) return null;
  const name1 = IDX.elementBySymbol.get(e1).name.toLowerCase();
  const name2 = IDX.elementBySymbol.get(e2).name.toLowerCase();
  const prefix1 = c1 === 1 ? '' : `${firstPrefix}`;
  const name = `${prefix1}${name1} ${secondWord}`;
  const formula = `${e1}${c1 > 1 ? c1 : ''}${e2}${c2 > 1 ? c2 : ''}`;
  return { name, formula, e1, e2, c1, c2, firstPrefix: c1 === 1 ? '(none)' : firstPrefix, secondWord };
}

function formulaToNameInternal(input) {
  const original = String(input ?? '');
  const parsed = parseFormulaInternal(original);

  // Ions
  if (parsed.charge !== 0) {
    const ion = IDX.ionBySignature.get(ionSignature(parsed.baseCounts, parsed.charge));
    if (!ion) {
      throw new NomenclatureError('unknown_ion', `No curated ion matches ${parsed.formula}.`, []);
    }
    const steps = [`Ion composition matches ${ion.name} with charge ${fmtSigned(ion.charge)}.`];
    return ionSuccess('formulaToName', original, ion, parsed, steps);
  }

  const exactKey = parsed.formula;
  const compKey = countsSignature(parsed.composition);

  // Exact curated molecular/acid entries (acids take precedence in a tie)
  let exactMatches = [...(IDX.acidByExact.get(exactKey) || []), ...(IDX.compoundByExact.get(exactKey) || [])];
  if (exactMatches.length > 0) {
    const primary = exactMatches[0];
    const candidates = exactMatches.length > 1
      ? exactMatches.map((e) => ({ name: e.name, formula: parseFormulaInternal(e.formula).formula }))
      : [];
    const steps = [`Formula matches the curated entry '${primary.name}' -> ${parseFormulaInternal(primary.formula).formula}.`];
    if (exactMatches.length > 1) steps.push(`Showing ${primary.name} first; the other candidates are listed separately.`);
    return buildSuccess('formulaToName', original, primary.formula, {
      name: primary.name,
      systematicName: primary.systematicName || primary.name,
      aliases: primary.aliases || [],
      kind: primary.kind,
      ambiguous: exactMatches.length > 1,
      candidates,
      steps
    }, parsed);
  }

  // Composition matches (molecular/acid tables); reports isomer ambiguity honestly
  const compMatches = [...(IDX.acidByComp.get(compKey) || []), ...(IDX.compoundByComp.get(compKey) || [])];
  const uniqueComp = [];
  for (const e of compMatches) if (!uniqueComp.includes(e)) uniqueComp.push(e);
  if (uniqueComp.length > 0) {
    const primary = uniqueComp[0];
    const candidates = uniqueComp.length > 1
      ? uniqueComp.map((e) => ({ name: e.name, formula: parseFormulaInternal(e.formula).formula }))
      : [];
    const steps = [`Composition ${parsed.formula} matches ${primary.name} (${parseFormulaInternal(primary.formula).formula}).`];
    if (uniqueComp.length > 1) steps.push(`Showing ${primary.name} first; ${uniqueComp.length - 1} other curated species share the composition.`);
    return buildSuccess('formulaToName', original, primary.formula, {
      name: primary.name,
      systematicName: primary.systematicName || primary.name,
      aliases: primary.aliases || [],
      kind: primary.kind,
      ambiguous: uniqueComp.length > 1,
      candidates,
      steps
    }, parsed);
  }

  // Hydrates (curated hydrate entries were already matched above)
  if (parsed.hydrateCount > 0) {
    if (parsed.otherAdducts.length > 0) {
      throw new NomenclatureError('unknown_formula', 'Only water hydrates are named by this engine.', []);
    }
    const baseFormula = parsed.baseFormula;
    const base = formulaToNameInternal(baseFormula);
    const word = hydrateWordFor(parsed.hydrateCount);
    const name = `${base.name} ${word}`;
    const systematicName = base.systematicName && base.systematicName !== base.name
      ? `${base.systematicName} ${word}` : name;
    const aliases = [];
    for (const a of base.aliases) aliases.push(`${a} ${word}`);
    const canonicalFormula = `${base.formula}·${parsed.hydrateCount > 1 ? parsed.hydrateCount : ''}H2O`;
    const steps = [
      `Hydrate notation separates ${base.formula} and ${parsed.hydrateCount} H2O.`,
      `Base compound: ${base.name}.`,
      `Name: ${name}.`
    ];
    return buildSuccess('formulaToName', original, canonicalFormula, {
      name, systematicName, aliases, kind: 'hydrate', steps
    }, parsed);
  }

  // Ionic compounds
  const matches = ionicMatches(parsed.composition);
  if (matches.length > 0) {
    const topScore = matches[0].score;
    const top = matches.filter((m) => m.score === topScore);
    const primary = top[0];
    const name = ionicNameFor(primary.cation, primary.anion);
    const formula = assembleIonicFormula(primary.cation, primary.anion, primary.x, primary.y);
    const aliases = [];
    const nameLike = (s) => typeof s === 'string' && !/[0-9]/.test(s) && !/^[A-Z0-9]+$/.test(s);
    const anionNames = [primary.anion.name, ...(primary.anion.aliases || []).filter(nameLike)];
    for (let anionIndex = 0; anionIndex < anionNames.length; anionIndex += 1) {
      const an = anionNames[anionIndex];
      if (anionIndex > 0) aliases.push(`${primary.cation.name} ${an}`);
      if (primary.cation.classical) aliases.push(`${primary.cation.classical} ${an}`);
    }
    const steps = [
      `Composition ${parsed.formula} matches ${primary.cation.formula} (charge ${fmtSigned(primary.cation.charge)}) and ${primary.anion.formula} (charge ${fmtSigned(primary.anion.charge)}).`,
      `Charge balance gives ${primary.x} cation(s) per ${primary.y} anion(s).`,
      `Name: ${name}.`
    ];
    const candidates = top.length > 1
      ? top.map((m) => ({ name: ionicNameFor(m.cation, m.anion), formula: assembleIonicFormula(m.cation, m.anion, m.x, m.y) }))
      : [];
    if (top.length > 1) steps.push(`Showing ${name} first; ${top.length - 1} other ionic partitions tie on the same charge balance.`);
    return buildSuccess('formulaToName', original, formula, {
      name,
      systematicName: name,
      aliases,
      kind: 'ionic',
      ambiguous: top.length > 1,
      candidates,
      steps
    }, parsed);
  }

  // Binary covalent compounds made of two nonmetals
  const covalent = covalentNameFor(parsed.composition);
  if (covalent) {
    const steps = [
      `Binary nonmetal formula: ${covalent.c1} ${covalent.e1} and ${covalent.c2} ${covalent.e2}.`,
      `Naming order places ${covalent.e1} before ${covalent.e2} by electronegativity; prefixes give ${covalent.name}.`
    ];
    return buildSuccess('formulaToName', original, covalent.formula, {
      name: covalent.name,
      systematicName: covalent.name,
      aliases: [],
      kind: 'covalent',
      steps
    }, parsed);
  }

  // Single element
  if (Object.keys(parsed.composition).length === 1) {
    const sym = Object.keys(parsed.composition)[0];
    const el = IDX.elementBySymbol.get(sym);
    if (el) {
      const name = el.name.toLowerCase();
      const steps = [`Formula ${sym} is the element ${name}.`];
      return buildSuccess('formulaToName', original, sym, {
        name, systematicName: name, aliases: [], kind: 'element', steps
      }, parsed);
    }
  }

  if (Object.keys(parsed.composition).some((s) => !IDX.nonmetalOrder.has(s))) {
    throw new NomenclatureError('unknown_formula',
      `No single cation/anion pair matches ${parsed.formula}; it may be a mixed-valence compound or a non-stoichiometric phase.`, []);
  }
  throw new NomenclatureError('unknown_formula', `No nomenclature rule or curated entry matches ${parsed.formula}.`, []);
}

// ---------------------------------------------------------------------------
// Name -> formula
// ---------------------------------------------------------------------------

function parseCovalentName(key) {
  const words = key.split(' ').filter(Boolean);
  if (words.length !== 2) return null;
  const [w1, w2] = words;
  // First element: optional Greek prefix + element name.
  let e1 = null;
  let c1 = 1;
  if (IDX.elementByNormName.has(w1)) {
    e1 = IDX.elementByNormName.get(w1);
  } else {
    const prefixes = [...DATA.prefixes].sort((a, b) => b.name.length - a.name.length);
    for (const p of prefixes) {
      if (w1.startsWith(p.name) && w1.length > p.name.length) {
        const rest = w1.slice(p.name.length);
        if (IDX.elementByNormName.has(rest)) {
          e1 = IDX.elementByNormName.get(rest);
          c1 = p.value;
          break;
        }
      }
    }
  }
  if (!e1 || !IDX.nonmetalOrder.has(e1.symbol)) return null;
  const second = IDX.covalentSecondWord.get(w2);
  if (!second) return null;
  const e2 = IDX.elementBySymbol.get(second.symbol);
  if (!e2 || !IDX.nonmetalOrder.has(e2.symbol)) return null;
  if (e1.symbol === e2.symbol) return null;
  if (c1 > 12 || second.count > 12) return null;
  const formula = `${e1.symbol}${c1 > 1 ? c1 : ''}${e2.symbol}${second.count > 1 ? second.count : ''}`;
  const steps = [
    `Covalent name: ${c1} ${e1.name.toLowerCase()} and ${second.count} ${e2.name.toLowerCase()}.`,
    `Formula: ${formula}.`
  ];
  return { formula, steps, e1, e2, c1, c2: second.count };
}

function nameToFormulaInternal(input) {
  const original = String(input ?? '');
  let raw = original.trim();
  if (!raw) throw new NomenclatureError('empty_input', 'Enter a chemical name.');
  let state = null;
  const st = raw.match(/\s*\((s|l|g|aq)\)\s*$/i);
  if (st) { state = st[1].toLowerCase(); raw = raw.slice(0, st.index); }
  const key = normalizeNameKey(raw);
  if (!key) throw new NomenclatureError('empty_input', 'Enter a chemical name.');

  // 1. Curated molecular and acid names (systematic names and aliases)
  let hit = IDX.entryByName.get(key);
  if (hit) {
    const entry = hit.entry;
    const parsed = parseFormulaInternal(entry.formula);
    const steps = [`Recognized name '${key}' -> ${parsed.formula} (${entry.name}).`];
    return entrySuccess('nameToFormula', original, entry, { ...parsed, state, coefficient: 1 }, steps);
  }

  // 2. Ion names (with or without the word "ion")
  const ionKey = key.replace(/\s+(ion|anion|cation)$/, '');
  const ionHit = (/\s+(ion|anion|cation)$/.test(key) || !IDX.elementByNormName.has(key))
    ? IDX.ionByName.get(ionKey) : null;
  if (ionHit) {
    const parsed = parseFormulaInternal(ionCanonicalFormula(ionHit));
    const steps = [`Ion name '${ionHit.name}' -> ${ionHit.formula} (charge ${fmtSigned(ionHit.charge)}).`];
    return ionSuccess('nameToFormula', original, ionHit, { ...parsed, state, coefficient: 1 }, steps);
  }

  // 3. Everyday/common aliases
  let aliasHit = IDX.aliasByName.get(key);
  if (aliasHit) {
    const base = formulaToNameInternal(aliasHit.formula);
    const warnings = aliasHit.note ? [aliasHit.note] : [];
    const steps = [`Recognized common name '${key}' -> ${aliasHit.formula} (${base.name}).`];
    return buildSuccess('nameToFormula', original, base.formula, {
      name: base.name,
      systematicName: base.systematicName,
      aliases: base.aliases,
      kind: base.kind,
      steps,
      warnings
    }, { ...parseFormulaInternal(base.formula), state, coefficient: 1 });
  }

  // 4. Hydrates: "<compound> [prefix]hydrate"
  const words = key.split(' ');
  const lastWord = words[words.length - 1];
  if (lastWord === 'hemihydrate' || lastWord === 'sesquihydrate') {
    throw new NomenclatureError('invalid_hydrate', 'Half-integer hydrates are not supported; write a whole-number hydrate multiplier.', []);
  }
  if (IDX.hydratePrefixByWord.has(lastWord) || lastWord === 'hydrate') {
    const hydrateCount = lastWord === 'hydrate' ? 1 : IDX.hydratePrefixByWord.get(lastWord);
    const baseKey = words.slice(0, -1).join(' ').trim();
    if (!baseKey) throw new NomenclatureError('invalid_hydrate', 'A hydrate name needs a base compound before the hydrate word.');
    const base = nameToFormulaInternal(baseKey);
    if (base.hydrateCount > 0 || base.formula.includes('·')) {
      throw new NomenclatureError('invalid_hydrate', 'Nested hydrate names are not supported; write one hydrate multiplier.', []);
    }
    const fullFormula = `${base.formula}·${hydrateCount > 1 ? hydrateCount : ''}H2O`;
    const res = formulaToNameInternal(fullFormula);
    const prefixWord = IDX.hydratePrefixByCount.get(hydrateCount) || lastWord;
    const steps = [
      ...base.steps,
      `Hydrate: ${prefixWord} adds ${hydrateCount} H2O per formula unit -> ${fullFormula}.`
    ];
    return buildSuccess('nameToFormula', original, res.formula, {
      name: res.name,
      systematicName: res.systematicName,
      aliases: res.aliases,
      kind: res.kind,
      steps,
      warnings: [...base.warnings]
    }, { ...parseFormulaInternal(res.formula), state, coefficient: 1 });
  }

  // 5. Systematic ionic: cation name + anion name
  const ionic = [];
  for (let i = 0; i < key.length; i += 1) {
    if (key[i] !== ' ') continue;
    const left = key.slice(0, i).trim();
    const right = key.slice(i + 1).trim();
    if (!left || !right) continue;
    const c = IDX.cationByKey.get(left);
    const a = IDX.anionByKey.get(right);
    if (c && a) {
      const g = gcd(c.charge, -a.charge);
      const x = -a.charge / g;
      const y = c.charge / g;
      const formula = assembleIonicFormula(c, a, x, y);
      if (!ionic.some((m) => m.formula === formula && m.cation === c && m.anion === a)) {
        ionic.push({ cation: c, anion: a, x, y, formula });
      }
    }
  }
  if (ionic.length > 0) {
    const primary = ionic[0];
    const res = formulaToNameInternal(primary.formula);
    const steps = [
      `Cation: ${primary.cation.name} -> ${ionCanonicalFormula(primary.cation)} (charge ${fmtSigned(primary.cation.charge)}).`,
      `Anion: ${primary.anion.name} -> ${ionCanonicalFormula(primary.anion)} (charge ${fmtSigned(primary.anion.charge)}).`,
      `Charge balance: ${primary.x} x (${fmtSigned(primary.cation.charge)}) + ${primary.y} x (${fmtSigned(primary.anion.charge)}) = 0, giving ${res.formula}.`
    ];
    return buildSuccess('nameToFormula', original, res.formula, {
      name: res.name,
      systematicName: res.systematicName,
      aliases: res.aliases,
      kind: res.kind,
      steps,
      ambiguous: ionic.length > 1,
      candidates: ionic.length > 1
        ? ionic.map((m) => ({ name: ionicNameFor(m.cation, m.anion), formula: m.formula }))
        : []
    }, { ...parseFormulaInternal(res.formula), state, coefficient: 1 });
  }

  // 6. Binary covalent: prefix + element + prefix + -ide
  const covalent = parseCovalentName(key);
  if (covalent) {
    const res = formulaToNameInternal(covalent.formula);
    return buildSuccess('nameToFormula', original, res.formula, {
      name: res.name,
      systematicName: res.systematicName,
      aliases: res.aliases,
      kind: res.kind,
      steps: covalent.steps
    }, { ...parseFormulaInternal(res.formula), state, coefficient: 1 });
  }

  // 7. Element names (atoms, and metals not listed as molecular entries)
  const elementKey = key.replace(/\s+atom$/, '');
  const el = IDX.elementByNormName.get(elementKey);
  if (el) {
    const formula = el.symbol;
    const steps = [`Element name '${elementKey}' -> ${el.symbol}.`];
    return buildSuccess('nameToFormula', original, formula, {
      name: el.name.toLowerCase(),
      systematicName: el.name.toLowerCase(),
      aliases: [],
      kind: 'element',
      steps
    }, { ...parseFormulaInternal(formula), state, coefficient: 1 });
  }

  // 8. Diagnostics: missing oxidation state, unknown half, formula passed by mistake
  if (key.endsWith(' acid')) {
    throw new NomenclatureError('unknown_name', `Unrecognized acid name '${key}'.`, []);
  }
  for (let i = 0; i < key.length; i += 1) {
    if (key[i] !== ' ') continue;
    const left = key.slice(0, i).trim();
    const right = key.slice(i + 1).trim();
    if (!left || !right) continue;
    if (IDX.variableElementByName.has(left) && IDX.anionByKey.has(right)) {
      const a = IDX.anionByKey.get(right);
      const options = IDX.variableElementByName.get(left);
      const suggestions = options.map((c) => {
        const g = gcd(c.charge, -a.charge);
        const x = -a.charge / g;
        const y = c.charge / g;
        return `${c.name} ${a.name}`;
      });
      const first = options[0];
      throw new NomenclatureError('ambiguous_name',
        `Oxidation state is required for ${left}; use a Stock numeral such as '${suggestions[0]}' or a classical name.`,
        suggestions);
    }
  }
  for (let i = 0; i < key.length; i += 1) {
    if (key[i] !== ' ') continue;
    const left = key.slice(0, i).trim();
    const right = key.slice(i + 1).trim();
    if (!left || !right) continue;
    const leftEl = IDX.elementByNormName.get(left);
    if (leftEl && IDX.nonmetalOrder.has(leftEl.symbol) && IDX.anionByKey.has(right)) {
      throw new NomenclatureError('ambiguous_name',
        `The name '${key}' is ambiguous; binary nonmetal compounds need Greek prefixes such as monoxide, dioxide or tetroxide.`, []);
    }
    if (IDX.cationByKey.has(left) && !IDX.anionByKey.has(right)) {
      throw new NomenclatureError('unknown_anion', `Unrecognized anion '${right}'.`, []);
    }
    if (!IDX.cationByKey.has(left) && IDX.anionByKey.has(right)) {
      throw new NomenclatureError('unknown_cation', `Unrecognized cation '${left}'.`, []);
    }
  }
  try {
    parseFormulaInternal(original);
    throw new NomenclatureError('looks_like_formula', 'This input is a chemical formula; use formulaToName or convert.', []);
  } catch (err) {
    if (err instanceof NomenclatureError && err.code === 'looks_like_formula') throw err;
  }
  throw new NomenclatureError('unknown_name', `No nomenclature rule or curated entry matches '${key}'.`, []);
}

// ---------------------------------------------------------------------------
// Public API
// ---------------------------------------------------------------------------

IDX = buildIndexes();

function parseFormulaPublic(input) {
  try {
    const p = parseFormulaInternal(input);
    return {
      ok: true,
      input: p.input,
      formula: p.formula,
      formulaUnicode: p.formulaUnicode,
      formulaMhchem: p.formulaMhchem,
      formulaLatex: p.formulaLatex,
      formulaHtml: p.formulaHtml,
      coefficient: p.coefficient,
      state: p.state,
      charge: p.charge,
      composition: p.composition,
      atomCount: p.atomCount,
      elements: p.elements,
      hydrateCount: p.hydrateCount,
      baseFormula: p.baseFormula
    };
  } catch (err) {
    if (err instanceof NomenclatureError) {
      const res = errorResult('parseFormula', input, err);
      delete res.direction;
      return res;
    }
    throw err;
  }
}

export function parseFormula(input) {
  return parseFormulaPublic(input);
}

export function nameToFormula(input, options = {}) {
  try {
    return nameToFormulaInternal(input);
  } catch (err) {
    if (err instanceof NomenclatureError) return errorResult('nameToFormula', input, err);
    throw err;
  }
}

export function formulaToName(input, options = {}) {
  try {
    return formulaToNameInternal(input);
  } catch (err) {
    if (!(err instanceof NomenclatureError)) throw err;
    if (err.code === 'invalid_formula' || err.code === 'empty_input') {
      try {
        nameToFormulaInternal(input);
        return errorResult('formulaToName', input,
          new NomenclatureError('looks_like_name', 'This input is a chemical name; use nameToFormula or convert.', []));
      } catch (err2) {
        if (!(err2 instanceof NomenclatureError)) throw err2;
      }
    }
    return errorResult('formulaToName', input, err);
  }
}

/** Best-effort common name for a formula; returns null when it cannot be named. */
export function formulaName(input) {
  const text = String(input ?? '').trim();
  if (!text) return null;
  try {
    const result = formulaToName(text);
    return result && result.ok && typeof result.name === 'string' ? result.name : null;
  } catch {
    return null;
  }
}

export function convert(input, options = {}) {
  try {
    parseFormulaInternal(input);
  } catch (err) {
    if (err instanceof NomenclatureError) return nameToFormula(input, options);
    throw err;
  }
  return formulaToName(input, options);
}

export function formatFormula(input, style = 'plain') {
  if (!FORMAT_STYLES.includes(style)) {
    const err = new NomenclatureError('unknown_style', `Unknown formula style '${style}'.`, FORMAT_STYLES);
    const res = errorResult('formatFormula', input, err);
    return { ...res, style };
  }
  try {
    const p = parseFormulaInternal(input);
    const key = style === 'plain' ? 'formula' : style === 'unicode' ? 'formulaUnicode' : style === 'latex' ? 'formulaLatex' : style === 'mhchem' ? 'formulaMhchem' : 'formulaHtml';
    let text;
    if (style === 'plain') text = `${p.coefficient !== 1 ? p.coefficient : ''}${p.formula}`;
    else text = p[key];
    return { ok: true, input: String(input ?? ''), style, formula: p.formula, text };
  } catch (err) {
    if (!(err instanceof NomenclatureError)) throw err;
    // Fall back to a chemical name.
    try {
      const res = nameToFormulaInternal(input);
      const p = parseFormulaInternal(res.formula);
      const key = style === 'plain' ? 'formula' : style === 'unicode' ? 'formulaUnicode' : style === 'latex' ? 'formulaLatex' : style === 'mhchem' ? 'formulaMhchem' : 'formulaHtml';
      return { ok: true, input: String(input ?? ''), style, formula: p.formula, text: p[key] };
    } catch (err2) {
      if (err2 instanceof NomenclatureError) {
        const res = errorResult('formatFormula', input, err2);
        return { ...res, style };
      }
      throw err2;
    }
  }
}

export function elementByName(name) {
  const key = normalizeNameKey(name);
  const el = IDX.elementByNormName.get(key);
  return el ? { z: el.z, symbol: el.symbol, name: el.name, aliases: [...(el.aliases || [])] } : null;
}

export function elementBySymbol(symbol) {
  const el = IDX.elementBySymbol.get(String(symbol ?? '').trim());
  return el ? { z: el.z, symbol: el.symbol, name: el.name, aliases: [...(el.aliases || [])] } : null;
}

export function listElements() {
  return DATA.elements.map((el) => ({ z: el.z, symbol: el.symbol, name: el.name, aliases: [...(el.aliases || [])] }));
}

export const dataMeta = () => JSON.parse(JSON.stringify(DATA.meta));
