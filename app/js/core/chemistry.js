/**
 * Chemistry notation parser, balancer and molecular helpers.
 * All parsers return AST nodes from ast.js so chemistry participates in the
 * same layout, editing, translation and round-trip pipeline as mathematics.
 */
import * as A from './ast.js';
import { parseSmiles } from './smiles.js';
import { alignPreferred, chooseBalance, speciesSignature } from './balance-core.js';
import { halfReactionCandidate } from './oxidation.js';

export {
  parseSmiles, parseSmilesReaction, isSmilesReaction, splitResonanceSmiles,
  resonanceForms, graphToSmiles, smilesSummary, findAromaticRings,
  stereoCenters, hydrogenCount, bondOrderSum, cloneGraph, bondTypeFor,
} from './smiles.js';

// Periodic table (Z = 1..118). Names for common elements; all symbols for parsing/balancing.
export const ELEMENT_SYMBOLS = [
  'H','He','Li','Be','B','C','N','O','F','Ne','Na','Mg','Al','Si','P','S','Cl','Ar','K','Ca',
  'Sc','Ti','V','Cr','Mn','Fe','Co','Ni','Cu','Zn','Ga','Ge','As','Se','Br','Kr','Rb','Sr','Y','Zr',
  'Nb','Mo','Tc','Ru','Rh','Pd','Ag','Cd','In','Sn','Sb','Te','I','Xe','Cs','Ba','La','Ce','Pr','Nd',
  'Pm','Sm','Eu','Gd','Tb','Dy','Ho','Er','Tm','Yb','Lu','Hf','Ta','W','Re','Os','Ir','Pt','Au','Hg',
  'Tl','Pb','Bi','Po','At','Rn','Fr','Ra','Ac','Th','Pa','U','Np','Pu','Am','Cm','Bk','Cf','Es','Fm',
  'Md','No','Lr','Rf','Db','Sg','Bh','Hs','Mt','Ds','Rg','Cn','Nh','Fl','Mc','Lv','Ts','Og',
];
export const ELEMENT_NAMES = {
  H:'Hydrogen', He:'Helium', Li:'Lithium', Be:'Beryllium', B:'Boron', C:'Carbon', N:'Nitrogen', O:'Oxygen',
  F:'Fluorine', Ne:'Neon', Na:'Sodium', Mg:'Magnesium', Al:'Aluminum', Si:'Silicon', P:'Phosphorus',
  S:'Sulfur', Cl:'Chlorine', Ar:'Argon', K:'Potassium', Ca:'Calcium', Mn:'Manganese', Fe:'Iron',
  Co:'Cobalt', Ni:'Nickel', Cu:'Copper', Zn:'Zinc', Br:'Bromine', Ag:'Silver', Sn:'Tin', I:'Iodine',
  Ba:'Barium', Pt:'Platinum', Au:'Gold', Hg:'Mercury', Pb:'Lead', U:'Uranium', Pu:'Plutonium',
};
const SYMBOL_TO_Z = new Map(ELEMENT_SYMBOLS.map((s, i) => [s, i + 1]));
const VALENCE_MAIN = {
  H: 1, He: 2, Li: 1, Be: 2, B: 3, C: 4, N: 5, O: 6, F: 7, Ne: 8,
  Na: 1, Mg: 2, Al: 3, Si: 4, P: 5, S: 6, Cl: 7, Ar: 8,
  K: 1, Ca: 2, Ga: 3, Ge: 4, As: 5, Se: 6, Br: 7, Kr: 8,
  Rb: 1, Sr: 2, In: 3, Sn: 4, Sb: 5, Te: 6, I: 7, Xe: 8,
  Cs: 1, Ba: 2, Tl: 3, Pb: 4, Bi: 5, Po: 6, At: 7, Rn: 8,
};

export function atomicNumber(symbol) { return SYMBOL_TO_Z.get(symbol) || 0; }
export function elementName(symbol) { return ELEMENT_NAMES[symbol] || symbol; }
export function isElement(symbol) { return SYMBOL_TO_Z.has(symbol); }

export function valenceElectrons(symbol) {
  if (symbol in VALENCE_MAIN) return VALENCE_MAIN[symbol];
  const z = atomicNumber(symbol);
  if (!z) return 0;
  if (z <= 2) return z;
  if (z <= 18) return ((z - 2) % 8) || 8;
  // Simple main-group estimate; transition metals use 2 (s shell) by default.
  const period = z <= 54 ? 5 : z <= 86 ? 6 : 7;
  const offset = [0, 2, 10, 18, 36, 54, 86][period] || 86;
  const idx = z - offset;
  if (idx <= 2) return idx;
  if (idx <= 12) return 2;
  return Math.min(8, idx - 12 + 3);
}

// ---------------------------------------------------------------------------
// LaTeX / plain chemistry normalisation
// ---------------------------------------------------------------------------
function unwrapChemCommand(s, cmd) {
  const re = new RegExp('^\\\\' + cmd + '\\s*\\{');
  const m = re.exec(s);
  if (!m) return null;
  const start = m[0].length - 1;
  let depth = 0;
  for (let i = start; i < s.length; i++) {
    if (s[i] === '{') depth++;
    else if (s[i] === '}') {
      depth--;
      if (depth === 0) return i === s.length - 1 ? s.slice(start + 1, i) : null;
    }
  }
  return null;
}

/** Normalise LaTeX/plain chemistry notation while keeping braces that carry meaning.
 *
 * Notation rules shared by the editor, balancer and server:
 *   - explicit charges use a caret: Fe^2+, Fe^{2+}, MnO4^-, SO4^{2-}, NH4^{ + }
 *   - a sign directly after the first element (or leading bracketed group) with
 *     no following atom is the charge magnitude: Fe2+, Ca2+, O2-, [Fe(CN)6]3-
 *   - digits after any later element or group are atom counts and a trailing
 *     sign is a unit charge: NH4+, MnO4-, CH3COO-
 *   - repeated signs (Fe++, Fe---) give the charge magnitude
 *   - use the caret form to remove every ambiguity (O2^- is O2 with charge -1,
 *     O2- is the oxide ion O2-)
 */
export function normalizeChemInput(input) {
  let s = String(input ?? '').trim();
  for (let guard = 0; guard < 8; guard++) {
    let inner = unwrapChemCommand(s, 'ce');
    if (inner == null) inner = unwrapChemCommand(s, 'pu');
    if (inner == null) break;
    s = inner.trim();
  }
  s = s.replace(/<\s*-\s*-\s*>/g, '<-->');
  s = s.replace(/([A-Za-z0-9)\]])\s*\*\s*(?=\d*[A-Z(\[])/g, '$1·');
  const commands = [
    [/\\rightleftharpoons/g, '⇌'],
    [/\\leftrightharpoons/g, '⇋'],
    [/\\rightleftarrows/g, '⇄'],
    [/\\leftrightarrows/g, '⇆'],
    [/\\longleftrightarrow/g, '⟷'],
    [/\\leftrightarrow/g, '↔'],
    [/\\Longleftrightarrow/g, '⟺'],
    [/\\Longrightarrow/g, '⟹'],
    [/\\longrightarrow/g, '⟶'],
    [/\\longleftarrow/g, '⟵'],
    [/\\leftarrow/g, '←'],
    [/\\rightarrow/g, '→'],
    [/\\Rightarrow/g, '⇒'],
    [/\\Leftarrow/g, '⇐'],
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
    [/\\cdot/g, '·'],
    [/\\cdots/g, '⋯'],
    [/\\ldots/g, '…'],
    [/\\nu\b/g, 'ν'],
    [/\\hbar/g, 'ℏ'],
    [/\\quad|\\qquad/g, ' '],
    [/\\[,;:! ]/g, ' '],
  ];
  for (const [re, rep] of commands) s = s.replace(re, rep);
  for (let guard = 0; guard < 6; guard++) {
    const next = s
      .replace(/\\(?:mathrm|text|mathbf|mathit|mathsf|mathtt|operatorname|ce|pu)\s*\{([^{}]*)\}/g, '$1')
      .replace(/\\bar\s*\{([^{}]*)\}/g, '$1\u0304');
    if (next === s) break;
    s = next;
  }
  return s.replace(/\s+/g, ' ').trim();
}

// ---------------------------------------------------------------------------
// Notation helpers shared by formulas, equations and serialisation
// ---------------------------------------------------------------------------
function isSignChar(ch) { return ch === '+' || ch === '-' || ch === '−'; }
function signValue(ch) { return ch === '+' ? 1 : -1; }

/** Read a run of charge signs. Repeated identical signs give the magnitude. */
function readSignRun(s, i) {
  let j = i;
  while (j < s.length && isSignChar(s[j])) j++;
  if (j === i) return null;
  const run = s.slice(i, j);
  const allPlus = [...run].every(c => c === '+');
  const allMinus = [...run].every(c => c !== '+');
  if (allPlus || allMinus) return { value: signValue(run[0]) * run.length, end: j };
  return { value: signValue(run[0]), end: i + 1 };
}

function isStateAt(s, i) {
  return /^\((?:s|l|g|aq|cr|am)\)/.test(s.slice(i));
}

function isTerminalAfter(s, i) {
  if (i >= s.length) return true;
  const ch = s[i];
  if (/[\s,;)\]·.⋅]/.test(ch)) return true;
  if (ch === '(' && isStateAt(s, i)) return true;
  return false;
}

/** Read a caret charge: ^2+, ^{2+}, ^-, ^{ + }, ^{++}. Returns null if none. */
function readCaretCharge(s, i) {
  if (s[i] !== '^') return null;
  const n = s.length;
  let j = i + 1;
  const skip = () => { while (j < n && /\s/.test(s[j])) j++; };
  skip();
  let braced = false;
  if (s[j] === '{') { braced = true; j++; skip(); }
  const signFirst = isSignChar(s[j] || '');
  let digits = '', signs = '';
  if (signFirst) {
    const ss = j;
    while (j < n && isSignChar(s[j])) j++;
    signs = s.slice(ss, j);
    skip();
    const ds = j;
    while (j < n && /[0-9]/.test(s[j])) j++;
    digits = s.slice(ds, j);
  } else {
    const ds = j;
    while (j < n && /[0-9]/.test(s[j])) j++;
    digits = s.slice(ds, j);
    skip();
    const ss = j;
    while (j < n && isSignChar(s[j])) j++;
    signs = s.slice(ss, j);
  }
  skip();
  if (braced) {
    if (s[j] !== '}') return null;
    j++;
  }
  if (!signs) return null;
  let magnitude;
  if (digits) magnitude = parseInt(digits, 10) || 1;
  else if ([...signs].every(c => c === signs[0])) magnitude = signs.length;
  else magnitude = 1;
  return { value: signValue(signs[0]) * magnitude, end: j, signFirst, explicit: digits.length > 0 };
}

/** Read a superscript that is not a charge, e.g. an oxidation-state numeral. */
function readSuperscriptRaw(s, i) {
  if (s[i] !== '^') return null;
  const n = s.length;
  let j = i + 1;
  while (j < n && /\s/.test(s[j])) j++;
  if (s[j] === '{') {
    let depth = 0, k = j;
    for (; k < n; k++) {
      if (s[k] === '{') depth++;
      else if (s[k] === '}') { depth--; if (depth === 0) break; }
    }
    if (k >= n) return null;
    const content = s.slice(j + 1, k).trim();
    if (!content) return null;
    return { content, end: k + 1 };
  }
  const m = /^[0-9A-Za-z]+/.exec(s.slice(j));
  if (!m) return null;
  return { content: m[0], end: j + m[0].length };
}

/** Read an explicit subscript: _{2}, _2, _{ 12 }. Returns null if none. */
function readSubscript(s, i) {
  if (s[i] !== '_') return null;
  const n = s.length;
  let j = i + 1;
  const skip = () => { while (j < n && /\s/.test(s[j])) j++; };
  skip();
  let braced = false;
  if (s[j] === '{') { braced = true; j++; skip(); }
  const start = j;
  while (j < n && /[0-9]/.test(s[j])) j++;
  if (j === start) return null;
  const digits = s.slice(start, j);
  skip();
  if (braced) {
    if (s[j] !== '}') return null;
    j++;
  }
  return { value: parseInt(digits, 10), end: j };
}

/** Read an isotope prescript: ^{238}_{92}U, ^227_90Th, _{92}^{238}U. */
function readIsotope(s, i) {
  const n = s.length;
  let j = i;
  let mass = null, atomic = null;
  const skip = () => { while (j < n && /\s/.test(s[j])) j++; };
  const readDigits = () => {
    skip();
    let braced = false;
    if (s[j] === '{') { braced = true; j++; skip(); }
    const start = j;
    while (j < n && /[0-9]/.test(s[j])) j++;
    if (j === start) return null;
    const digits = s.slice(start, j);
    skip();
    if (braced) {
      if (s[j] !== '}') return null;
      j++;
    }
    return digits;
  };
  if (s[j] === '^') {
    j++;
    mass = readDigits();
    if (mass == null) return null;
    skip();
    if (s[j] === '_') {
      j++;
      atomic = readDigits();
      if (atomic == null) return null;
    }
  } else if (s[j] === '_') {
    j++;
    atomic = readDigits();
    if (atomic == null) return null;
    skip();
    if (s[j] === '^') {
      j++;
      mass = readDigits();
      if (mass == null) return null;
    }
  } else {
    return null;
  }
  skip();
  const em = s.slice(j).match(/^([A-Z][a-z]?)/);
  if (!em) return null;
  let sym = em[1];
  if (sym.length === 2 && !isElement(sym)) sym = sym[0];
  j += sym.length;
  let k = j;
  let count = 1;
  if (s[k] === '_') {
    const sb = readSubscript(s, k);
    if (sb) { count = sb.value; k = sb.end; }
  } else {
    while (k < n && /[0-9]/.test(s[k])) k++;
    if (k > j) count = parseInt(s.slice(j, k), 10);
  }
  return { mass, atomic, symbol: sym, count, end: k };
}

/** Split one side of a reaction on '+' separators without splitting charges.
 *  A plus is a separator when the next non-space character starts a species
 *  (compact "H2+O2" and spaced "H2 + O2" both work; "Fe2+ + Cl-" keeps Fe2+).
 */
function startsChemSpecies(s, j) {
  const rest = s.slice(j);
  if (!rest) return false;
  if (isStateAt(s, j)) return false; // state suffix belongs to the previous species
  return /^[A-Z0-9([·⋅.{^_]/.test(rest) || /^e[-+−^]/.test(rest) || /^h[νv]/.test(rest);
}

export function splitChemSide(text) {
  const s = String(text ?? '');
  const parts = [];
  let cur = '', depth = 0;
  for (let i = 0; i < s.length; i++) {
    const ch = s[i];
    if ('([{'.includes(ch)) depth++;
    else if (')]}'.includes(ch)) depth = Math.max(0, depth - 1);
    if (ch === '+' && depth === 0) {
      let j = i + 1;
      while (j < s.length && /\s/.test(s[j])) j++;
      const next = s[j] || '';
      const prev = s[i - 1] || '';
      const startsSpecies = startsChemSpecies(s, j);
      if ((startsSpecies && prev !== '^') || (next === '' && /\s/.test(prev))) {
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

// Parse a single chemical formula into { nodes, elements, charge, raw }.
export function parseChemFormula(input, opts = {}) {
  return parseChemFormulaClean(input, opts);
}

/** Clean, deterministic formula parser used by all callers. */
export function parseChemFormulaClean(input, opts = {}) {
  let raw = String(input ?? '').trim();
  raw = normalizeChemInput(raw);
  const elements = {};
  let charge = 0;
  const warnings = [];
  const num = n => A.textToNodes(String(n), 'number');
  const elNodes = sym => [...sym].map(c => A.char(c, 'chem'));
  const chargeNodes = (c, signFirst = false, explicit = false) => {
    const sign = c > 0 ? '+' : '−';
    const mag = Math.abs(c);
    if (mag === 1 && !(signFirst && explicit)) return [A.char(sign, 'chem')];
    return signFirst ? [A.char(sign, 'chem'), ...num(mag)] : [...num(mag), A.char(sign, 'chem')];
  };
  const superscriptNodes = raw => [...String(raw ?? '')].map(ch => /[0-9]/.test(ch) ? A.char(ch, 'number') : A.char(ch, 'chem'));
  const makeScripts = (base, sub, sup, props = {}) => {
    const hasSub = !!(sub && sub.length);
    const hasSup = !!(sup && sup.length);
    if (!hasSub && !hasSup) return base;
    return [A.template('scripts', [base, sub || [], sup || []], { ...props, hasSub, hasSup })];
  };

  function parseSequence(s) {
    const out = [];
    const n = s.length;
    let i = 0;
    let atomsSeen = 0;
    let prevSpace = false;
    while (i < n) {
      const ch = s[i];
      if (/\s/.test(ch)) { i++; prevSpace = true; continue; }
      const hadSpace = prevSpace;
      prevSpace = false;
      // State symbols
      const st = s.slice(i).match(/^\((s|l|g|aq|cr|am)\)/);
      if (st) { out.push(A.text(st[0], 'chem-state')); i += st[0].length; continue; }
      // Hydrate / adduct dot; a following coefficient multiplies the next chunk.
      if (ch === '·' || ch === '.' || ch === '⋅') {
        out.push(A.char('·', 'symbol'));
        i++;
        let mult = 1;
        const ds = i;
        while (i < n && /[0-9]/.test(s[i])) i++;
        if (i > ds) mult = parseInt(s.slice(ds, i), 10) || 1;
        let k = i, depth = 0;
        while (k < n) {
          const cc = s[k];
          if (cc === '(' || cc === '[' || cc === '{') depth++;
          else if (cc === ')' || cc === ']' || cc === '}') depth = Math.max(0, depth - 1);
          else if (depth === 0 && (cc === '·' || cc === '.' || cc === '⋅')) break;
          k++;
        }
        const comp = s.slice(i, k);
        if (comp) {
          const sub = parseChemFormulaClean(comp, {});
          for (const [el, cnt] of Object.entries(sub.elements)) elements[el] = (elements[el] || 0) + cnt * mult;
          charge += sub.charge * mult;
          if (mult !== 1) out.push(...num(mult));
          out.push(...sub.nodes);
          atomsSeen += 1;
          i = k;
          continue;
        }
        continue;
      }
      // Leading coefficient / standalone charge with digits
      if (/[0-9]/.test(ch)) {
        let j = i;
        while (j < n && /[0-9]/.test(s[j])) j++;
        const digits = s.slice(i, j);
        const value = parseInt(digits, 10);
        const sr = readSignRun(s, j);
        if (sr) {
          charge += (sr.value > 0 ? 1 : -1) * value;
          out.push(...num(value), A.char(sr.value > 0 ? '+' : '−', 'chem'));
          i = sr.end;
          continue;
        }
        out.push(...num(value));
        i = j;
        continue;
      }
      // Isotope prescripts and stray carets
      if (ch === '^' || ch === '_') {
        const iso = readIsotope(s, i);
        if (iso) {
          const count = iso.count || 1;
          elements[iso.symbol] = (elements[iso.symbol] || 0) + count;
          atomsSeen += 1;
          let base = elNodes(iso.symbol);
          if (count !== 1) base = makeScripts(base, num(count), null);
          let k = iso.end;
          let c = 0, cSignFirst = false, cExplicit = false;
          if (s[k] === '^') {
            const cc = readCaretCharge(s, k);
            if (cc) { c = cc.value; cSignFirst = cc.signFirst; cExplicit = cc.explicit; k = cc.end; }
          }
          if (!c) {
            const sr = readSignRun(s, k);
            if (sr && isTerminalAfter(s, sr.end)) { c = sr.value; k = sr.end; }
          }
          if (c) charge += c;
          let node = [A.template('scripts', [base, iso.atomic != null ? num(iso.atomic) : [], num(iso.mass)], {
            pre: true, hasSub: iso.atomic != null, hasSup: true,
          })];
          if (c) node = makeScripts(node, null, chargeNodes(c, cSignFirst, cExplicit));
          out.push(...node);
          i = k;
          continue;
        }
        if (ch === '^') {
          const cc = readCaretCharge(s, i);
          if (cc) { charge += cc.value; i = cc.end; continue; }
          // mhchem gas-evolution marker: a space followed by ^
          if (hadSpace && (i + 1 >= n || /[\s)\]},;]/.test(s[i + 1]))) {
            out.push(A.char('↑', 'symbol'));
            i++;
            continue;
          }
          warnings.push('Ignored a caret without a charge');
          i++;
          continue;
        }
        warnings.push('Ignored a stray underscore');
        i++;
        continue;
      }
      // Groups () [] {}
      if (ch === '(' || ch === '[' || ch === '{') {
        const close = ch === '(' ? ')' : ch === '[' ? ']' : '}';
        let depth = 0, j = i;
        for (; j < n; j++) {
          if (s[j] === ch) depth++;
          else if (s[j] === close) { depth--; if (depth === 0) break; }
        }
        if (j < n) {
          const inner = s.slice(i + 1, j);
          let k = j + 1;
          const ds = k;
          while (k < n && /[0-9]/.test(s[k])) k++;
          let count = k > ds ? parseInt(s.slice(ds, k), 10) : null;
          let explicitSub = false;
          if (count == null && s[k] === '_') {
            const sb = readSubscript(s, k);
            if (sb) { count = sb.value; explicitSub = true; k = sb.end; }
          }
          let c = 0, cSignFirst = false, cExplicit = false, rawSup = null;
          if (s[k] === '^') {
            const cc = readCaretCharge(s, k);
            if (cc) { c = cc.value; cSignFirst = cc.signFirst; cExplicit = cc.explicit; k = cc.end; }
            else {
              const rs = readSuperscriptRaw(s, k);
              if (rs) { rawSup = rs.content; k = rs.end; }
            }
          }
          if (!c) {
            const sr = readSignRun(s, k);
            if (sr && isTerminalAfter(s, sr.end)) {
              if (count != null && atomsSeen === 0 && !explicitSub) {
                c = count * (sr.value > 0 ? 1 : -1);
                count = null;
              } else {
                c = sr.value;
              }
              k = sr.end;
            }
          }
          const innerRes = parseChemFormulaClean(inner, {});
          const mult = count != null ? count : 1;
          for (const [el, cnt] of Object.entries(innerRes.elements)) elements[el] = (elements[el] || 0) + cnt * mult;
          charge += innerRes.charge * mult + c;
          atomsSeen += 1;
          const base = [A.char(ch, 'open'), ...innerRes.nodes, A.char(close, 'close')];
          const subNodes = count != null && count !== 1 ? num(count) : [];
          const supNodes = c ? chargeNodes(c, cSignFirst, cExplicit) : (rawSup != null ? superscriptNodes(rawSup) : []);
          out.push(...makeScripts(base, subNodes, supNodes));
          i = k;
          continue;
        }
      }
      // Electron / photon tokens
      if (ch === 'e' && (s[i + 1] === '-' || s[i + 1] === '−' || s[i + 1] === '^')) {
        let k = i + 1;
        let c = -1;
        if (s[k] === '^') {
          const cc = readCaretCharge(s, k);
          if (cc) { c = cc.value; k = cc.end; }
          else { c = 0; k = i + 1; }
        } else {
          k++;
        }
        if (c) {
          charge += c;
          atomsSeen += 1;
          out.push(...makeScripts([A.char('e', 'chem')], null, chargeNodes(c)));
          i = k;
          continue;
        }
      }
      if (ch === 'e' && s[i + 1] === '+' && !/[A-Za-z]/.test(s[i + 2] || '')) {
        charge += 1;
        atomsSeen += 1;
        out.push(...makeScripts([A.char('e', 'chem')], null, [A.char('+', 'chem')]));
        i += 2;
        continue;
      }
      if (ch === 'h' && (s[i + 1] === 'ν' || s[i + 1] === 'v')) {
        out.push(A.char('h', 'chem'), A.char('ν', 'chem'));
        i += 2;
        continue;
      }
      // Element symbol
      const em = s.slice(i).match(/^([A-Z][a-z]?)/);
      if (em) {
        let sym = em[1];
        if (sym.length === 2 && !isElement(sym)) sym = sym[0];
        let k = i + sym.length;
        let count = null;
        let explicitSub = false;
        let c = 0, cSignFirst = false, cExplicit = false, rawSup = null;
        if (s[k] === '^') {
          const cc = readCaretCharge(s, k);
          if (cc) { c = cc.value; cSignFirst = cc.signFirst; cExplicit = cc.explicit; k = cc.end; }
          else {
            const rs = readSuperscriptRaw(s, k);
            if (rs) { rawSup = rs.content; k = rs.end; }
          }
        }
        if (!c) {
          const ds = k;
          while (k < n && /[0-9]/.test(s[k])) k++;
          if (k > ds) count = parseInt(s.slice(ds, k), 10);
          if (count == null && s[k] === '_') {
            const sb = readSubscript(s, k);
            if (sb) { count = sb.value; explicitSub = true; k = sb.end; }
          }
          if (s[k] === '^') {
            const cc = readCaretCharge(s, k);
            if (cc) { c = cc.value; cSignFirst = cc.signFirst; cExplicit = cc.explicit; k = cc.end; }
            else if (rawSup == null) {
              const rs = readSuperscriptRaw(s, k);
              if (rs) { rawSup = rs.content; k = rs.end; }
            }
          }
          if (!c) {
            const sr = readSignRun(s, k);
            if (sr && isTerminalAfter(s, sr.end)) {
              if (count != null && atomsSeen === 0 && !explicitSub) {
                c = count * (sr.value > 0 ? 1 : -1);
                count = null;
              } else {
                c = sr.value;
              }
              k = sr.end;
            }
          }
        }
        const mult = count != null ? count : 1;
        elements[sym] = (elements[sym] || 0) + mult;
        atomsSeen += 1;
        if (c) charge += c;
        const subNodes = count != null && count !== 1 ? num(count) : [];
        const supNodes = c ? chargeNodes(c, cSignFirst, cExplicit) : (rawSup != null ? superscriptNodes(rawSup) : []);
        out.push(...makeScripts(elNodes(sym), subNodes, supNodes));
        i = k;
        continue;
      }
      // mhchem precipitate marker: a space followed by v
      if (ch === 'v' && hadSpace && (i + 1 >= n || /[\s)\]},;]/.test(s[i + 1]))) {
        out.push(A.char('↓', 'symbol'));
        i++;
        continue;
      }
      // Anything else is kept as an upright symbol (e.g. condition text);
      // a top-level plus separates mixture components.
      out.push(A.char(ch === '−' ? '−' : ch, ch === '+' ? 'operator' : 'symbol'));
      i++;
    }
    return out;
  }

  const nodes = parseSequence(raw);
  return { nodes, elements, charge, raw, formula: raw, warnings };
}

// ---------------------------------------------------------------------------
// Reaction equations
// ---------------------------------------------------------------------------
// Reaction arrows. Longest tokens first so <=>> and <<=> and <--> are not
// left as stray < or > characters.
const ARROW_TOKEN_SOURCE = '<<=>|<=>>|<=>|<==>|<-->|<->|<--|-->|<=|=>|->|<-|⇌|⇋|⇄|⇆|↔|←|→|⇒|⇐|⟺|⟹|⟸|⟶|⟵|⟷';
export const CHEM_ARROW_RE = new RegExp(`(?:${ARROW_TOKEN_SOURCE})`);
const ARROW_RE = new RegExp(`(${ARROW_TOKEN_SOURCE})`, 'g');

/** mhchem arrow kind for a reaction arrow token. */
export function chemArrowKind(token) {
  const t = String(token ?? '').replace(/\s+/g, '');
  switch (t) {
    case '<-': case '←': return 'leftarrow';
    case '<->': case '↔': return 'leftrightarrow';
    case '<=>': case '⇌': return 'equilibrium';
    case '⇋': return 'leftrightharpoons';
    case '<=>>': return 'equilibriumRight';
    case '<<=>': return 'equilibriumLeft';
    case '<-->': case '⇄': return 'rightleftarrows';
    case '⇆': return 'leftrightarrows';
    case '=>': case '⇒': return 'Rightarrow';
    case '<=': case '⇐': return 'Leftarrow';
    case '-->': case '⟶': return 'longrightarrow';
    case '<--': case '⟵': return 'longleftarrow';
    case '⟷': return 'longleftrightarrow';
    case '⟺': case '<==>': return 'Leftrightarrow';
    case '⟹': return 'Longrightarrow';
    case '⟸': return 'Longleftarrow';
    default: return 'rightarrow';
  }
}

/** Canonical Unicode character for a chemistry arrow kind. */
export const CHEM_ARROW_SYMBOL = Object.freeze({
  rightarrow: '→', leftarrow: '←', leftrightarrow: '↔',
  equilibrium: '⇌', equilibriumRight: '⇌', equilibriumLeft: '⇌',
  rightleftarrows: '⇄', leftrightarrows: '⇆',
  Rightarrow: '⇒', Leftarrow: '⇐', Leftrightarrow: '⇔',
  longrightarrow: '⟶', longleftarrow: '⟵', longleftrightarrow: '⟷',
  Longleftrightarrow: '⟺', Longrightarrow: '⟹', Longleftarrow: '⟸', longequal: '=',
  leftrightharpoons: '⇋',
  mapsto: '↦', rightharpoonup: '⇀', leftharpoonup: '↼',
});

/** Canonical mhchem token for a chemistry arrow kind. */
export const CHEM_ARROW_LATEX = Object.freeze({
  rightarrow: '->', leftarrow: '<-', leftrightarrow: '<->',
  equilibrium: '<=>', equilibriumRight: '<=>>', equilibriumLeft: '<<=>',
  rightleftarrows: '<-->', leftrightarrows: '⇆',
  Rightarrow: '=>', Leftarrow: '<=', Leftrightarrow: '<==>',
  longrightarrow: '-->', longleftarrow: '<--', longleftrightarrow: '⟷',
  Longleftrightarrow: '<==>', Longrightarrow: '=>', Longleftarrow: '<=', longequal: '==',
  leftrightharpoons: '⇋',
});

/** Spoken word for a chemistry arrow kind. */
export const CHEM_ARROW_SPEECH = Object.freeze({
  rightarrow: 'yields', leftarrow: 'yields left', leftrightarrow: 'resonates with',
  equilibrium: 'is in equilibrium with', equilibriumRight: 'is in equilibrium with',
  equilibriumLeft: 'is in equilibrium with', rightleftarrows: 'is in equilibrium with',
  leftrightarrows: 'is in equilibrium with', Rightarrow: 'yields', Leftarrow: 'yields left',
  Leftrightarrow: 'is in equilibrium with', longrightarrow: 'yields', longleftarrow: 'yields left',
  longleftrightarrow: 'resonates with', Longleftrightarrow: 'is in equilibrium with',
  Longrightarrow: 'yields', Longleftarrow: 'yields left', longequal: 'equals',
  leftrightharpoons: 'is in equilibrium with',
});

export function parseChemEquation(input) {
  let raw = String(input ?? '').trim();
  raw = normalizeChemInput(raw);
  const tokens = [];
  let last = 0;
  ARROW_RE.lastIndex = 0;
  let m;
  while ((m = ARROW_RE.exec(raw))) {
    const before = raw.slice(last, m.index);
    tokens.push({ type: 'text', value: before });
    let i = ARROW_RE.lastIndex;
    let above = null, below = null;
    const readBracket = () => {
      if (raw[i] !== '[') return null;
      let depth = 0, j = i;
      for (; j < raw.length; j++) {
        if (raw[j] === '[') depth++;
        else if (raw[j] === ']') { depth--; if (depth === 0) break; }
      }
      if (j >= raw.length) return null;
      const val = raw.slice(i + 1, j); i = j + 1; return val;
    };
    above = readBracket();
    if (above != null) below = readBracket();
    tokens.push({ type: 'arrow', value: m[0], above, below });
    last = i;
    ARROW_RE.lastIndex = i;
  }
  tokens.push({ type: 'text', value: raw.slice(last) });


  const parseCondition = rawCond => {
    if (rawCond == null) return [];
    const text = String(rawCond).trim();
    if (!text) return [];
    const out = [];
    text.split(/\s+/).forEach((part, idx) => {
      if (idx > 0) out.push(A.space('custom', 0.25));
      out.push(...parseChemFormulaClean(part).nodes);
    });
    return out;
  };
  const nodes = [];
  const warnings = [];
  for (const tok of tokens) {
    if (tok.type === 'text') {
      const t = tok.value.trim();
      if (!t) continue;
      const parts = splitChemSide(t);
      parts.forEach((p, idx) => {
        if (idx > 0) nodes.push(A.char('+', 'operator'));
        const f = parseChemFormulaClean(p);
        warnings.push(...f.warnings);
        nodes.push(...f.nodes);
      });
    } else {
      const above = parseCondition(tok.above);
      const below = parseCondition(tok.below);
      nodes.push(A.arrow(chemArrowKind(tok.value), above, below));
    }
  }
  return { type: 'row', children: nodes, raw, warnings };
}

// ---------------------------------------------------------------------------
// Canonical mhchem serialisation (shared by the LaTeX writer and balancer)
// ---------------------------------------------------------------------------
export function chemNodesToLatex(nodes) {
  const ser = (list, inScript = false) => {
    let out = '';
    for (const n of list || []) {
      if (!n) continue;
      if (n.type === 'char') {
        const v = n.value ?? '';
        if (v === '−') out += '-';
        else if (!inScript && v === '+' && n.role === 'operator') out += ' + ';
        else out += v;
      } else if (n.type === 'text') {
        out += n.text ?? '';
      } else if (n.type === 'space') {
        out += ' ';
      } else if (n.type === 'template') {
        if (n.template === 'scripts') {
          const base = ser(n.slots?.[0] || [], inScript);
          const sub = ser(n.slots?.[1] || [], true);
          const sup = ser(n.slots?.[2] || [], true);
          if (n.props?.pre) {
            out += `${sup ? `^{${sup}}` : ''}${sub ? `_{${sub}}` : ''}${base}`;
          } else {
            out += base + (sub ? `_{${sub}}` : '') + (sup ? `^{${sup}}` : '');
          }
        } else if (n.template === 'arrow') {
          const above = ser(n.slots?.[0] || [], true);
          const below = ser(n.slots?.[1] || [], true);
          const sym = CHEM_ARROW_LATEX[n.props?.kind] || '->';
          out += ` ${sym}${above || below ? `[${above}]` : ''}${below ? `[${below}]` : ''} `;
        } else if (n.template === 'chem-formula' || n.template === 'chem-equation') {
          out += ser(n.slots?.[0] || [], inScript);
        } else {
          out += (n.slots || []).map(sl => ser(sl || [], inScript)).join('');
        }
      } else if (n.type === 'arrow') {
        const above = ser(n.slots?.[0] || [], true);
        const below = ser(n.slots?.[1] || [], true);
        const sym = CHEM_ARROW_LATEX[n.props?.kind] || '->';
        out += ` ${sym}${above || below ? `[${above}]` : ''}${below ? `[${below}]` : ''} `;
      } else if (n.type === 'row') {
        out += ser(n.children || [], inScript);
      }
    }
    return out;
  };
  return ser(nodes).replace(/\s+/g, ' ').trim();
}

// ---------------------------------------------------------------------------
// Balancing — canonical stoichiometry
// ---------------------------------------------------------------------------
export function countFormulaAtoms(formula) {
  const res = parseChemFormulaClean(formula);
  return { elements: res.elements, charge: res.charge };
}

export function balanceChemicalEquation(input) {
  let raw = String(input ?? '').trim();
  raw = normalizeChemInput(raw);
  // Split into left/right around the reaction arrow (conditions in brackets).
  const m = raw.match(new RegExp(`^(.*?)\\s*(${ARROW_TOKEN_SOURCE})\\s*(?:\\[([^\\]]*)\\])?\\s*(?:\\[([^\\]]*)\\])?\\s*(.*)$`));
  if (!m) throw new Error('No reaction arrow found. Use e.g. "H2 + O2 -> H2O".');
  const leftText = m[1], arrowSym = m[2], aboveCond = m[3] || '', belowCond = m[4] || '', rightText = m[5];
  const stripCoef = sp => sp.replace(/^\s*\d+(?:\.\d+)?\s*/, '').trim();
  const reactants = splitChemSide(leftText).map(stripCoef).filter(Boolean);
  const products = splitChemSide(rightText).map(stripCoef).filter(Boolean);
  if (!reactants.length || !products.length) throw new Error('Both sides of the reaction must contain at least one species.');

  const species = [...reactants, ...products];
  const parsed = species.map(f => parseChemFormulaClean(f));
  const elementSet = new Set();
  for (const p of parsed) for (const k of Object.keys(p.elements)) elementSet.add(k);
  const rowsKeys = [...elementSet].sort();
  const charged = parsed.some(p => p.charge !== 0);
  const rowCount = rowsKeys.length + (charged ? 1 : 0);
  const colCount = species.length;
  const mat = Array.from({ length: rowCount }, () => Array(colCount).fill(0n));
  rowsKeys.forEach((el, r) => {
    parsed.forEach((p, c) => {
      const sign = c < reactants.length ? -1n : 1n;
      mat[r][c] = BigInt(p.elements[el] || 0) * sign;
    });
  });
  if (charged) {
    const r = rowCount - 1;
    parsed.forEach((p, c) => {
      const sign = c < reactants.length ? -1n : 1n;
      mat[r][c] = BigInt(p.charge || 0) * sign;
    });
  }
  if (rowCount === 0) throw new Error('Could not parse any elements from the reaction.');

  const targets = species.map((sp, idx) => [
    idx < reactants.length ? 'left' : 'right',
    speciesSignature(parsed[idx].elements, parsed[idx].charge),
  ]);
  const preferred = [];
  const candidate = halfReactionCandidate(input);
  if (candidate) {
    const aligned = alignPreferred(candidate, targets);
    if (aligned) preferred.push(aligned);
  }
  const chosen = chooseBalance(mat, { maxAlternatives: 4, preferred });
  if (!chosen.ok) {
    if (chosen.code === 'no_nullspace') throw new Error('This reaction has no non-trivial balanced solution (no nullspace).');
    throw new Error('No strictly positive coefficients found for this reaction.');
  }
  const ints = chosen.coefficients;
  const arrowText = arrowSym + (aboveCond || belowCond ? `[${aboveCond}]` : '') + (belowCond ? `[${belowCond}]` : '');
  const equationFor = (values) => {
    const lhsText = reactants.map((sp, i) => `${values[i] === 1n ? '' : values[i].toString()}${sp}`).join(' + ');
    const rhsText = products.map((sp, i) => `${values[reactants.length + i] === 1n ? '' : values[reactants.length + i].toString()}${sp}`).join(' + ');
    return `${lhsText} ${arrowText} ${rhsText}`;
  };
  const balanced = equationFor(ints);
  const coefficients = ints.map(v => (v <= 9007199254740991n ? Number(v) : v.toString()));
  const alternativeCoefficients = chosen.alternatives.map(vec => vec.map(v => (v <= 9007199254740991n ? Number(v) : v.toString())));
  const alternativeEquations = chosen.alternatives.map(vec => equationFor(vec));
  const latex = `\\ce{${balanced}}`;
  let canonicalLatex = latex;
  try {
    canonicalLatex = `\\ce{${chemNodesToLatex(parseChemEquation(balanced).children)}}`;
  } catch { /* keep the raw balanced form */ }
  return {
    reactants, products, coefficients,
    reactantCoefficients: coefficients.slice(0, reactants.length),
    productCoefficients: coefficients.slice(reactants.length),
    equation: balanced,
    latex,
    canonical_latex: canonicalLatex,
    elements: rowsKeys,
    charged,
    underdetermined: chosen.underdetermined,
    degreesOfFreedom: chosen.degreesOfFreedom,
    alternatives: alternativeEquations,
    alternativeCoefficients,
    selectionRule: chosen.selectionRule,
    matrix: mat.map(r => r.map(v => Number(v))),
    solution: coefficients,
    verified: verifyBalanced(reactants, products, ints, parsed),
  };
}

function verifyBalanced(reactants, products, ints, parsed) {
  const totals = {};
  let charge = 0;
  parsed.forEach((p, i) => {
    const coef = Number(ints[i]);
    for (const [k, v] of Object.entries(p.elements)) totals[k] = (totals[k] || 0) + coef * v * (i < reactants.length ? -1 : 1);
    charge += coef * (p.charge || 0) * (i < reactants.length ? -1 : 1);
  });
  return Object.values(totals).every(v => v === 0) && charge === 0;
}

// ---------------------------------------------------------------------------
// Electron configurations and orbital diagrams
// ---------------------------------------------------------------------------
const ORBITALS = [['1s',2],['2s',2],['2p',6],['3s',2],['3p',6],['4s',2],['3d',10],['4p',6],['5s',2],['4d',10],['5p',6],['6s',2],['4f',14],['5d',10],['6p',6],['7s',2],['5f',14],['6d',10],['7p',6]];

export function electronConfigurationForZ(z) {
  let remaining = z;
  const parts = [];
  for (const [label, cap] of ORBITALS) {
    if (remaining <= 0) break;
    const n = Math.min(cap, remaining);
    parts.push({ label, n });
    remaining -= n;
  }
  return parts.map(p => `${p.label}${p.n > 1 ? p.n : ''}`).join(' ');
}

export function parseElectronConfig(input) {
  let text = String(input ?? '').trim();
  const z = atomicNumber(text);
  if (z) text = electronConfigurationForZ(z);
  if (!text) throw new Error('Empty electron configuration');
  const re = /([1-7])([spdf])(\d*)/g;
  let m; const subshells = [];
  while ((m = re.exec(text))) {
    const n = Number(m[1]), l = m[2], count = m[3] ? Number(m[3]) : 1;
    const boxesCount = { s: 1, p: 3, d: 5, f: 7 }[l];
    const cap = boxesCount * 2;
    if (count > cap) throw new Error(`Too many electrons in ${m[0]} (capacity ${cap})`);
    const boxes = Array.from({ length: boxesCount }, () => ({ up: false, down: false }));
    // Hund's rule: fill singly first
    for (let e = 0; e < count; e++) {
      if (e < boxesCount) boxes[e].up = true;
      else boxes[e - boxesCount].down = true;
    }
    subshells.push({ n, l, label: `${n}${l}`, electrons: count, boxes });
  }
  if (!subshells.length) throw new Error('No orbitals matched. Use e.g. "1s2 2s2 2p3" or an element symbol like "O".');
  return { subshells, totalElectrons: subshells.reduce((a, s) => a + s.electrons, 0), config: text };
}

export function lewisStructure(element) {
  const sym = String(element || 'O').trim();
  if (!isElement(sym)) throw new Error(`Unknown element: ${sym}`);
  const dots = valenceElectrons(sym);
  return { element: sym, dots, atomicNumber: atomicNumber(sym), name: elementName(sym) };
}

export default {
  ELEMENT_SYMBOLS, parseChemFormula, parseChemFormulaClean, parseChemEquation, balanceChemicalEquation,
  parseElectronConfig, electronConfigurationForZ, lewisStructure, parseSmiles, atomicNumber, elementName,
  valenceElectrons, isElement, normalizeChemInput, countFormulaAtoms, chemNodesToLatex, splitChemSide,
  CHEM_ARROW_RE, CHEM_ARROW_SYMBOL, CHEM_ARROW_LATEX, CHEM_ARROW_SPEECH, chemArrowKind,
};
