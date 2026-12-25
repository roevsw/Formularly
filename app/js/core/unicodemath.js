/**
 * Word UnicodeMath ⇄ Equation AST translator.
 *
 * UnicodeMath is the linear equation format Microsoft Office builds up into
 * professional equations (Unicode Technical Note 28).  This module converts
 * between that format and Formularly's JSON AST (see ast.js) so equations can
 * be typed or pasted as linear text and so an equation can be emitted as
 * linear source for Word's equation area or a "Convert to Word equation"
 * command.
 *
 * Fractions use `/`, radicals `√(x)` / `√(n&x)`, scripts `_` and `^`, n-ary
 * operators `∑_(k=1)^n`, matrices `\matrix(a&b@c&d)` / `\pmatrix(...)`,
 * equation arrays `\eqarray(...)`, cases `\cases(...)`, accents `\hat(x)`,
 * over/under bars and braces, `\rect(...)` boxes, quoted literal text and
 * Unicode math alphanumerics for styled letters.  Constructs a linear format
 * cannot express degrade to their closest linear form.
 */
import * as A from './ast.js';
import { LATEX_COMMANDS } from './latex-symbols.js';

export class UnicodeMathError extends Error {
  constructor(message, pos = null) {
    super(pos == null ? message : `${message} at ${pos}`);
    this.name = 'UnicodeMathError';
    this.pos = pos;
  }
}

// ---------------------------------------------------------------------------
// Unicode math alphanumeric alphabets
// ---------------------------------------------------------------------------
const ALNUM_TO_BASE = new Map();
const BASE_TO_ALNUM = new Map();
const UPPER = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ';
const LOWER = 'abcdefghijklmnopqrstuvwxyz';
const DIGITS = '0123456789';

function alnumKey(ch, role, style) {
  return `${ch}|${role || ''}|${style || ''}`;
}

function addBlock(start, baseChars, role, style) {
  for (let i = 0; i < baseChars.length; i++) {
    const cp = String.fromCodePoint(start + i);
    ALNUM_TO_BASE.set(cp, [baseChars[i], role, style]);
    const key = alnumKey(baseChars[i], role, style);
    if (!BASE_TO_ALNUM.has(key)) BASE_TO_ALNUM.set(key, cp);
  }
}
addBlock(0x1D400, UPPER, 'vector', null);
addBlock(0x1D41A, LOWER, 'vector', null);
addBlock(0x1D434, UPPER, 'variable', 'italic');
addBlock(0x1D44E, LOWER, 'variable', 'italic');
addBlock(0x1D468, UPPER, 'tensor', null);
addBlock(0x1D482, LOWER, 'tensor', null);
addBlock(0x1D49C, UPPER, 'script', null);
addBlock(0x1D4B6, LOWER, 'script', null);
addBlock(0x1D4D0, UPPER, 'script', 'bold');
addBlock(0x1D4EA, LOWER, 'script', 'bold');
addBlock(0x1D504, UPPER, 'fraktur', null);
addBlock(0x1D51E, LOWER, 'fraktur', null);
addBlock(0x1D538, UPPER, 'blackboard', null);
addBlock(0x1D552, LOWER, 'blackboard', null);
addBlock(0x1D5A0, UPPER, 'sans', null);
addBlock(0x1D5BA, LOWER, 'sans', null);
addBlock(0x1D5D4, UPPER, 'sans', 'bold');
addBlock(0x1D5EE, LOWER, 'sans', 'bold');
addBlock(0x1D670, UPPER, 'mono', null);
addBlock(0x1D68A, LOWER, 'mono', null);
addBlock(0x1D7CE, DIGITS, 'number', 'bold');
addBlock(0x1D7D8, DIGITS, 'blackboard', null);
addBlock(0x1D7E2, DIGITS, 'sans', null);
addBlock(0x1D7EC, DIGITS, 'sans', 'bold');
addBlock(0x1D7F6, DIGITS, 'mono', null);

const HOLES = {
  'ℬ': ['B', 'script', null], 'ℰ': ['E', 'script', null], 'ℱ': ['F', 'script', null],
  'ℋ': ['H', 'script', null], 'ℐ': ['I', 'script', null], 'ℒ': ['L', 'script', null],
  'ℳ': ['M', 'script', null], 'ℛ': ['R', 'script', null], 'ℯ': ['e', 'script', null],
  'ℊ': ['g', 'script', null], 'ℴ': ['o', 'script', null], 'ℎ': ['h', 'variable', 'italic'],
  'ℭ': ['C', 'fraktur', null], 'ℌ': ['H', 'fraktur', null], 'ℑ': ['I', 'fraktur', null],
  'ℜ': ['R', 'fraktur', null], 'ℨ': ['Z', 'fraktur', null],
  'ℂ': ['C', 'blackboard', null], 'ℍ': ['H', 'blackboard', null],
  'ℕ': ['N', 'blackboard', null], 'ℙ': ['P', 'blackboard', null],
  'ℚ': ['Q', 'blackboard', null], 'ℝ': ['R', 'blackboard', null],
  'ℤ': ['Z', 'blackboard', null],
};
for (const [cp, [base, role, style]] of Object.entries(HOLES)) {
  ALNUM_TO_BASE.set(cp, [base, role, style]);
  const key = alnumKey(base, role, style);
  BASE_TO_ALNUM.set(key, cp);
}

function styledChar(ch, n) {
  if ([...ch].length !== 1) return ch;
  const role = n.role || null;
  const style = n.style || null;
  if (/^[A-Za-z]$/.test(ch)) {
    if (style === 'bold' || style === 'bolditalic' || style === 'bold-italic' || role === 'vector' || role === 'matrix' || role === 'tensor') {
      if (style === 'bolditalic' || style === 'bold-italic' || role === 'tensor') {
        return BASE_TO_ALNUM.get(alnumKey(ch, 'tensor', '')) || ch;
      }
      return BASE_TO_ALNUM.get(alnumKey(ch, 'vector', '')) || ch;
    }
    if (style === 'italic') return BASE_TO_ALNUM.get(alnumKey(ch, 'variable', 'italic')) || ch;
    if (['blackboard', 'fraktur', 'script', 'sans', 'mono'].includes(role)) {
      const st = (role === 'sans' || role === 'script') && style === 'bold' ? 'bold' : '';
      return BASE_TO_ALNUM.get(alnumKey(ch, role, st)) || ch;
    }
    return ch;
  }
  if (/^[0-9]$/.test(ch)) {
    if (style === 'bold' || role === 'vector' || role === 'matrix') return BASE_TO_ALNUM.get(alnumKey(ch, 'number', 'bold')) || ch;
    if (role === 'blackboard') return BASE_TO_ALNUM.get(alnumKey(ch, 'blackboard', '')) || ch;
    if (role === 'sans') return BASE_TO_ALNUM.get(alnumKey(ch, 'sans', style === 'bold' ? 'bold' : '')) || ch;
    if (role === 'mono') return BASE_TO_ALNUM.get(alnumKey(ch, 'mono', '')) || ch;
    return ch;
  }
  return ch;
}

// ---------------------------------------------------------------------------
// Character tables
// ---------------------------------------------------------------------------
const BINREL = new Set([...'+−-±∓×÷·⋅∗*∘∙=<>≤≥≠≈≡∼≃≅∝≪≫∈∉∋⊢⊨∣∥⊥→←↔⇒⇐⇔↦⟶⟵⟷⟹⟸⟺,;:']);
const OPENERS = { '(': ')', '[': ']', '{': '}', '⟨': '⟩', '⌊': '⌋', '⌈': '⌉', '⟦': '⟧' };
const CLOSERS = new Set([...')]}⟩⌋⌉⟧']);
const SUP_MAP = {
  '⁰': '0', '¹': '1', '²': '2', '³': '3', '⁴': '4', '⁵': '5', '⁶': '6',
  '⁷': '7', '⁸': '8', '⁹': '9', '⁺': '+', '⁻': '−', '⁼': '=', '⁽': '(',
  '⁾': ')', 'ⁿ': 'n', 'ⁱ': 'i', 'ᵃ': 'a', 'ᵇ': 'b', 'ᶜ': 'c', 'ᵈ': 'd',
  'ᵏ': 'k', 'ˣ': 'x', 'ʸ': 'y', 'ᶻ': 'z',
};
const SUB_MAP = {
  '₀': '0', '₁': '1', '₂': '2', '₃': '3', '₄': '4', '₅': '5', '₆': '6',
  '₇': '7', '₈': '8', '₉': '9', '₊': '+', '₋': '−', '₌': '=', '₍': '(',
  '₎': ')', 'ₐ': 'a', 'ₑ': 'e', 'ₒ': 'o', 'ₓ': 'x', 'ₕ': 'h', 'ₖ': 'k',
  'ₗ': 'l', 'ₘ': 'm', 'ₙ': 'n', 'ₚ': 'p', 'ₛ': 's', 'ₜ': 't', 'ᵢ': 'i',
  'ⱼ': 'j',
};
const SPACE_CHARS = {
  '\u2009': 'thin', '\u205f': 'medium', '\u2005': 'thick', '\u2003': 'quad',
  '\u200b': 'negthin', '\u2004': 'custom', '\u2002': 'custom', '\u200a': 'custom',
  '\u202f': 'thin', '\u00a0': 'custom',
};
const WIDTH_TO_CHAR = {
  thin: '\u2009', medium: '\u205f', thick: '\u2005', quad: '\u2003', negthin: '\u200b',
};
const COMBINING_ACCENTS = {
  '\u0302': 'hat', '\u0303': 'tilde', '\u0304': 'bar', '\u0305': 'bar',
  '\u20d7': 'vec', '\u20d6': 'overleftarrow', '\u20e1': 'overleftrightarrow',
  '\u0307': 'dot', '\u0308': 'ddot', '\u20db': 'dddot', '\u030c': 'check',
  '\u0306': 'breve', '\u030a': 'ring', '\u0301': 'acute', '\u0300': 'grave',
  '\u0332': 'underline',
};
const ALIASES = {
  begin: '〖', end: '〗', open: '├', close: '┤', naryand: '▒', of: '▒',
  above: '┴', below: '┬', vbar: '│', middle: '║', atop: '¦', choose: '⒞',
  sdiv: '⁄', ldiv: '∕', sqrt: '√', cbrt: '∛', qdrt: '∜', overbar: '¯',
  underbar: '▁', box: '□', rect: '▭', matrix: '■', pmatrix: '⒨',
  bmatrix: 'ⓢ', Bmatrix: 'Ⓢ', vmatrix: '⒱', Vmatrix: '⒩', cases: 'Ⓒ',
  eqarray: '█', array: '■',
};
const MATRIX_GLYPHS = {
  '■': ['matrix', null], '⒨': ['pmatrix', 'paren'], 'ⓢ': ['bmatrix', 'bracket'],
  'Ⓢ': ['Bmatrix', 'brace'], '⒱': ['vmatrix', 'bar'], '⒩': ['Vmatrix', 'norm'],
  'Ⓒ': ['cases', 'braceLeft'], '█': ['eqarray', null],
};
const MATRIX_FENCES = {
  matrix: null, pmatrix: 'paren', bmatrix: 'bracket', Bmatrix: 'brace',
  vmatrix: 'bar', Vmatrix: 'norm',
};
const BIG_OPS = {
  sum: '∑', prod: '∏', coprod: '∐', bigcup: '⋃', bigcap: '⋂', bigvee: '⋁',
  bigwedge: '⋀', bigoplus: '⨁', bigotimes: '⨂', bigodot: '⨀', biguplus: '⨄',
  bigsqcup: '⨆', int: '∫', iint: '∬', iiint: '∭', iiiint: '⨌', oint: '∮',
  oiint: '∯', oiiint: '∰',
};
const BIG_OP_CHARS = new Set([...'∑∏∐∫∬∭⨌∮∯∰⋃⋂⋁⋀⨁⨂⨀⨄⨆']);
const INTEGRAL_CHARS = new Set([...'∫∬∭⨌∮∯∰']);
const FUNCTIONS = new Set(['sin', 'cos', 'tan', 'cot', 'sec', 'csc', 'arcsin', 'arccos', 'arctan',
  'arccot', 'arcsec', 'arccsc', 'sinh', 'cosh', 'tanh', 'coth', 'sech', 'csch', 'arsinh',
  'arcosh', 'artanh', 'log', 'ln', 'lg', 'exp', 'det', 'dim', 'ker', 'deg', 'gcd', 'hom',
  'arg', 'Pr', 'tr', 'sgn', 'mod', 'Re', 'Im', 'diag', 'span', 'rank', 'trace', 'lcm']);
const LIMIT_FUNCTIONS = new Set(['lim', 'max', 'min', 'sup', 'inf', 'limsup', 'liminf']);
const ARROW_CHARS = {
  '→': 'rightarrow', '←': 'leftarrow', '↔': 'leftrightarrow', '⇒': 'Rightarrow',
  '⇐': 'Leftarrow', '⇔': 'Leftrightarrow', '↦': 'mapsto', '⇌': 'equilibrium',
  '⟶': 'longrightarrow', '⟵': 'longleftarrow', '⟷': 'longleftrightarrow',
  '⇀': 'rightharpoonup', '↼': 'leftharpoonup',
};
const ARROW_KIND_CHARS = {
  rightarrow: '→', leftarrow: '←', leftrightarrow: '↔', Rightarrow: '⇒',
  Leftarrow: '⇐', Leftrightarrow: '⇔', mapsto: '↦', equilibrium: '⇌',
  longrightarrow: '⟶', longleftarrow: '⟵', longleftrightarrow: '⟷',
  rightharpoonup: '⇀', leftharpoonup: '↼', longequal: '=', xrightarrow: '→', xleftarrow: '←',
};
const ACCENT_COMMANDS = {
  hat: 'hat', widehat: 'widehat', tilde: 'tilde', widetilde: 'widetilde',
  bar: 'bar', vec: 'vec', dot: 'dot', ddot: 'ddot', dddot: 'dddot',
  check: 'check', breve: 'breve', mathring: 'ring', ring: 'ring', acute: 'acute',
  grave: 'grave', overrightarrow: 'overrightarrow', overleftarrow: 'overleftarrow',
  overleftrightarrow: 'overleftrightarrow', underrightarrow: 'underarrow',
  underleftarrow: 'underleftarrow', underarrow: 'underarrow', underdot: 'underdot',
  undertilde: 'undertilde', not: 'not',
};
const ACCENT_TO_COMMAND = {
  hat: 'hat', widehat: 'widehat', tilde: 'tilde', widetilde: 'widetilde',
  bar: 'bar', vec: 'vec', dot: 'dot', ddot: 'ddot', dddot: 'dddot',
  check: 'check', breve: 'breve', ring: 'mathring', acute: 'acute', grave: 'grave',
  overarrow: 'overrightarrow', overrightarrow: 'overrightarrow',
  overleftarrow: 'overleftarrow', overleftrightarrow: 'overleftrightarrow',
  underarrow: 'underrightarrow', underleftarrow: 'underleftarrow',
  underdot: 'underdot', undertilde: 'undertilde', not: 'not',
};
const OVERUNDER_COMMANDS = {
  overline: 'overline', overbar: 'overline', underline: 'underline', underbar: 'underline',
  overbrace: 'overbrace', underbrace: 'underbrace', overparen: 'overbrace',
  underparen: 'underbrace', overbracket: 'overbrace', underbracket: 'underbrace',
  overarrow: 'overarrow', underarrow: 'underarrow',
};
const OVERUNDER_TO_COMMAND = {
  overline: 'overbar', underline: 'underbar', overbrace: 'overbrace',
  underbrace: 'underbrace', overarrow: 'overarrow', underarrow: 'underarrow',
};
const STYLE_COMMANDS = {
  mathbf: 'vector', boldsymbol: 'vector', bm: 'vector', mathit: 'variable',
  mathrm: 'function', mathbb: 'blackboard', mathcal: 'script', mathscr: 'script',
  mathfrak: 'fraktur', mathsf: 'sans', mathtt: 'mono', mathbfit: 'tensor',
  mathnormal: null,
};
const ESCAPE_CHARS = new Set([...'\\()[]{}|^_/&@#"\'%$~`¦⁄∕√∛∜■█⒨ⓢⓈ⒱⒩Ⓒ▭□¯▁├┤〖〗┴┬▒']);

const isLetter = ch => /^\p{L}$/u.test(ch || '');
const isDigit = ch => ch >= '0' && ch <= '9';
const isAlphaAscii = ch => /^[A-Za-z]$/.test(ch || '');

function decodeRun(run) {
  const nodes = [];
  for (const ch of [...run]) {
    if (ALNUM_TO_BASE.has(ch)) {
      const [base, role, style] = ALNUM_TO_BASE.get(ch);
      nodes.push(A.char(base, role, style ? { style } : {}));
    } else {
      nodes.push(A.char(ch));
    }
  }
  return nodes;
}

function isOperandChar(ch) {
  if (!ch) return false;
  if (ALNUM_TO_BASE.has(ch)) return true;
  if (ch === '∞' || 'ⅅⅆⅇⅈⅉ'.includes(ch)) return true;
  return isLetter(ch) || isDigit(ch);
}

function isRunItem(nodes) {
  if (!nodes || !nodes.length) return false;
  for (const n of nodes) {
    if (!n || n.type !== 'char') return false;
    const v = n.value || '';
    if ([...v].length !== 1 || !isOperandChar(v)) return false;
  }
  return true;
}

function splitNodesSeparator(nodes) {
  const segments = [[]];
  for (const n of nodes || []) {
    if (n && n.type === 'char' && (n.value === '│' || n.value === '║')) segments.push([]);
    else segments[segments.length - 1].push(n);
  }
  return segments;
}

function unwrapParens(nodes) {
  if (nodes && nodes.length === 1 && nodes[0] && nodes[0].type === 'template'
      && nodes[0].template === 'fence' && nodes[0].props?.left === '(' && nodes[0].props?.right === ')') {
    return [...(nodes[0].slots?.[0] || [])];
  }
  return nodes || [];
}

function applyRole(nodes, role) {
  for (const n of nodes || []) {
    if (!n || typeof n !== 'object') continue;
    if (n.type === 'char') {
      if (/[\p{L}\p{Nd}]/u.test(n.value || '')) n.role = role;
    } else {
      for (const slot of n.slots || []) applyRole(slot, role);
      if (Array.isArray(n.children)) applyRole(n.children, role);
    }
  }
}

function applyColor(nodes, color) {
  for (const n of nodes || []) {
    if (n && typeof n === 'object') n.color = color;
  }
}

// ---------------------------------------------------------------------------
// Parser
// ---------------------------------------------------------------------------
export class UnicodeMathParser {
  constructor(source, opts = {}) {
    this.source = String(source ?? '');
    this.style = opts.style || 'display';
    this.strict = !!opts.strict;
    this.warnings = [];
    this.src = this.preprocess(this.source);
    this.pos = 0;
    this.n = this.src.length;
    this.stopStack = [];
  }

  preprocess(src) {
    let out = '';
    let i = 0;
    let inQuote = false;
    const n = src.length;
    while (i < n) {
      const ch = src[i];
      if (ch === '"') { inQuote = !inQuote; out += ch; i++; continue; }
      if (inQuote) { out += ch; i++; continue; }
      if (ch === '\\' && i + 1 < n && isAlphaAscii(src[i + 1])) {
        let j = i + 1;
        while (j < n && isAlphaAscii(src[j])) j++;
        const name = src.slice(i + 1, j);
        if (Object.prototype.hasOwnProperty.call(ALIASES, name)) { out += ALIASES[name]; i = j; continue; }
        out += src.slice(i, j);
        i = j;
        continue;
      }
      out += ch;
      i++;
    }
    return out;
  }

  eof() { return this.pos >= this.n; }
  peek(offset = 0) { return this.src[this.pos + offset] ?? ''; }
  startswith(s) { return this.src.startsWith(s, this.pos); }
  warn(msg) {
    if (this.strict) throw new UnicodeMathError(msg, this.pos);
    this.warnings.push(msg);
  }
  skipWs() {
    while (this.pos < this.n && ' \t\r\n'.includes(this.src[this.pos])) this.pos++;
  }

  readControlName() {
    if (this.peek() !== '\\') return '';
    this.pos++;
    if (this.pos >= this.n) return '';
    const ch = this.src[this.pos];
    if (isAlphaAscii(ch)) {
      let j = this.pos;
      while (j < this.n && isAlphaAscii(this.src[j])) j++;
      const name = this.src.slice(this.pos, j);
      this.pos = j;
      return name;
    }
    this.pos++;
    return ch;
  }

  readRawBalanced(openCh = null) {
    this.skipWs();
    const ch = this.peek();
    if (openCh == null) {
      if (!'([{'.includes(ch)) return null;
      openCh = ch;
    }
    if (ch !== openCh) return null;
    const closeCh = { '(': ')', '{': '}', '[': ']' }[openCh] || ')';
    this.pos++;
    let depth = 1;
    const start = this.pos;
    let inQuote = false;
    while (this.pos < this.n) {
      const c = this.src[this.pos];
      if (c === '"') inQuote = !inQuote;
      else if (!inQuote) {
        if (c === openCh) depth++;
        else if (c === closeCh) {
          depth--;
          if (depth === 0) {
            const content = this.src.slice(start, this.pos);
            this.pos++;
            return content;
          }
        }
      }
      this.pos++;
    }
    this.warn(`unclosed ${openCh}${closeCh}`);
    return this.src.slice(start, this.pos);
  }

  splitTop(text, sep) {
    const parts = [];
    let depth = 0;
    let inQuote = false;
    let start = 0;
    for (let i = 0; i < text.length; i++) {
      const ch = text[i];
      if (ch === '"') { inQuote = !inQuote; continue; }
      if (inQuote) continue;
      if ('([{⟨⌊⌈'.includes(ch)) depth++;
      else if (')]}⟩⌋⌉'.includes(ch)) depth = Math.max(0, depth - 1);
      else if (ch === sep && depth === 0) { parts.push(text.slice(start, i)); start = i + 1; }
    }
    parts.push(text.slice(start));
    return parts;
  }

  hasTop(text, chars) {
    let depth = 0;
    let inQuote = false;
    for (const ch of text) {
      if (ch === '"') { inQuote = !inQuote; continue; }
      if (inQuote) continue;
      if ('([{⟨⌊⌈'.includes(ch)) depth++;
      else if (')]}⟩⌋⌉'.includes(ch)) depth = Math.max(0, depth - 1);
      else if (depth === 0 && chars.includes(ch)) return true;
    }
    return false;
  }

  parseBalanced(stopChars = '') {
    const saved = this.stopStack;
    this.stopStack = [''];
    try {
      return this.parseSequence(stopChars);
    } finally {
      this.stopStack = saved;
    }
  }

  parseSub(text) {
    const sub = new UnicodeMathParser(text, { style: this.style, strict: this.strict });
    const nodes = sub.parseSequence();
    this.warnings.push(...sub.warnings);
    return nodes;
  }

  parse() {
    const nodes = this.parseSequence();
    while (this.pos < this.n) {
      const ch = this.src[this.pos++];
      if (' \t\r\n'.includes(ch)) continue;
      nodes.push(A.char(ch));
      nodes.push(...this.parseSequence());
    }
    return A.createMath(nodes, { style: this.style });
  }

  parseSequence(stopChars = '', opts = {}) {
    const { stopBinrel = false, stopRight = false } = opts;
    const items = [];
    const push = nodes => items.push(nodes);
    this.stopStack.push(stopChars);
    try {
      this.parseSequenceItems(items, stopChars, stopBinrel, stopRight);
    } finally {
      this.stopStack.pop();
    }
    const out = [];
    for (const g of items) out.push(...g);
    return out;
  }

  parseSequenceItems(items, stopChars, stopBinrel, stopRight) {
    const push = nodes => items.push(nodes);
    while (true) {
      this.skipWs();
      if (this.eof()) break;
      const ch = this.peek();
      if (stopChars.includes(ch)) break;
      if (this.stopStack.some(s => s && s.includes(ch))) break;
      if (CLOSERS.has(ch) || ch === '〗') break;
      if (stopRight && this.startswith('\\right')) break;
      if (stopBinrel && items.length && BINREL.has(ch)) break;
      if ((ch === '&' || ch === '@') && stopChars.includes(ch)) break;
      if ((ch === '┴' || ch === '┬') && items.length) {
        this.pos++;
        const label = this.parseOperand();
        const base = items.pop();
        push([A.template('overunder', [base, label], { kind: ch === '┴' ? 'overset' : 'underset' })]);
        continue;
      }
      if ('/⁄∕¦'.includes(ch)) {
        this.pos++;
        const num = items.length ? items.pop() : [];
        const den = this.parseOperand();
        const n2 = unwrapParens(num);
        const d2 = unwrapParens(den);
        if (ch === '¦') push([A.template('frac', [n2, d2], { variant: 'piece' })]);
        else if (ch === '⁄' || ch === '∕') push([A.template('frac', [n2, d2], { variant: 'slash' })]);
        else push([A.template('frac', [n2, d2], { variant: 'bar' })]);
        continue;
      }
      if (ch === '⒞') {
        this.pos++;
        const den = this.parseOperand();
        const num = items.length ? items.pop() : [];
        push([A.template('binom', [num, den], {})]);
        continue;
      }
      if (ch === '▒') { this.pos++; continue; }
      if (Object.prototype.hasOwnProperty.call(SPACE_CHARS, ch)) {
        this.pos++;
        const width = SPACE_CHARS[ch];
        if (width === 'custom') {
          const em = { '\u2004': 1 / 3, '\u2002': 0.5, '\u200a': 0.055, '\u00a0': 0.25 }[ch] ?? 0.25;
          push([A.space('custom', em)]);
        } else push([A.space(width)]);
        continue;
      }
      if (BINREL.has(ch) && !(ch in ARROW_CHARS && (this.peek(1) === '^' || this.peek(1) === '_'))) {
        this.pos++;
        push([A.char(ch)]);
        continue;
      }
      if (ch === '_' || ch === '^') { push(this.parsePrescript()); continue; }
      if (Object.prototype.hasOwnProperty.call(SUP_MAP, ch) || Object.prototype.hasOwnProperty.call(SUB_MAP, ch)) {
        const mp = Object.prototype.hasOwnProperty.call(SUP_MAP, ch) ? SUP_MAP : SUB_MAP;
        const buf = [];
        while (!this.eof() && Object.prototype.hasOwnProperty.call(mp, this.peek())) {
          buf.push(mp[this.peek()]);
          this.pos++;
        }
        push(buf.map(c => A.char(c)));
        continue;
      }
      const atomStart = this.pos;
      const atom = this.parseAtomGroup();
      if (this.pos === atomStart) { this.pos++; push([A.char(ch)]); continue; }
      if (items.length && isRunItem(items[items.length - 1]) && isRunItem(atom)
          && atomStart > 0 && isOperandChar(this.src[atomStart - 1])) {
        items[items.length - 1].push(...atom);
      } else push(atom);
    }
  }

  parseOperand() {
    this.skipWs();
    if (this.eof()) return [];
    const ch = this.peek();
    if (CLOSERS.has(ch) || ch === '〗' || ',;:'.includes(ch)) return [];
    if (BINREL.has(ch) && !'+-−'.includes(ch)) return [];
    if ('+-−'.includes(ch) && !isOperandChar(this.peek(1))) return [];
    let nodes = this.parseAtomGroup();
    while (!this.eof()) {
      const nxt = this.peek();
      if (' \t\r\n'.includes(nxt) || BINREL.has(nxt) || CLOSERS.has(nxt) || '〗&@/⁄∕¦_^┴┬'.includes(nxt)) break;
      if (this.stopStack.some(s => s && s.includes(nxt))) break;
      if (!startsFactorChar(nxt)) break;
      const before = this.pos;
      const more = this.parseAtomGroup();
      if (this.pos === before) break;
      nodes = [...nodes, ...more];
    }
    return unwrapParens(nodes);
  }

  parseAtomGroup(opts = {}) {
    const { postfix = true } = opts;
    this.skipWs();
    if (this.eof()) return [];
    const ch = this.peek();
    const fin = nodes => (postfix ? this.applyPostfix(nodes) : nodes);
    if (ch === '"') return [this.parseQuoted()];
    if (ch in OPENERS) {
      if (ch === '(') {
        const pre = this.tryPrescriptGroup();
        if (pre) return pre;
      }
      if (ch === '{' && this.peek(1) === '}' && (this.peek(2) === '_' || this.peek(2) === '^')) {
        this.pos += 2;
        return postfix ? this.applyPostfix([], true) : [];
      }
      return fin(this.parseBracketGroup());
    }
    if (ch === '|' || ch === '‖') return this.parseBarGroup(ch);
    if (ch === '〖') {
      this.pos++;
      const inner = this.parseBalanced('〗');
      if (this.peek() === '〗') this.pos++;
      return fin(inner);
    }
    if (ch === '\\') return fin(this.parseControl());
    if ('√∛∜'.includes(ch)) return fin(this.parseRadical());
    if (BIG_OP_CHARS.has(ch)) return fin(this.parseNaryAtom(ch));
    if (ch in MATRIX_GLYPHS) {
      this.pos++;
      return fin([this.parseMatrixCommand(MATRIX_GLYPHS[ch][0])]);
    }
    if (ch === '▭' || ch === '□') return fin(this.parseEnclosure(ch));
    if (ch === '¯') { this.pos++; return fin([A.template('overunder', [this.parseOperand()], { kind: 'overline' })]); }
    if (ch === '▁') { this.pos++; return fin([A.template('overunder', [this.parseOperand()], { kind: 'underline' })]); }
    const nodes = this.parseWordOrChar();
    const nxt = this.peek();
    if (nodes.length > 1 && nxt && ("_^'".includes(nxt) || nxt in COMBINING_ACCENTS
        || Object.prototype.hasOwnProperty.call(SUP_MAP, nxt) || Object.prototype.hasOwnProperty.call(SUB_MAP, nxt))) {
      const last = [nodes[nodes.length - 1]];
      return [...nodes.slice(0, -1), ...(postfix ? this.applyPostfix(last) : last)];
    }
    return fin(nodes);
  }

  readOperandRun() {
    let run = '';
    while (!this.eof()) {
      const ch = this.peek();
      if (isOperandChar(ch)) { run += ch; this.pos++; continue; }
      if ((ch === '.' || ch === ',') && run && isDigit(run[run.length - 1]) && isDigit(this.peek(1))) {
        run += ch; this.pos++; continue;
      }
      break;
    }
    return decodeRun(run);
  }

  parseWordOrChar() {
    const ch = this.peek();
    if ((isLetter(ch) && !ALNUM_TO_BASE.has(ch)) || ch === '∞') {
      let j = this.pos;
      while (j < this.n && ((isLetter(this.src[j]) && !ALNUM_TO_BASE.has(this.src[j])) || this.src[j] === '∞')) j++;
      const word = this.src.slice(this.pos, j);
      if (word === 'lim' && this.src[j] === '\u00a0' && ['sup', 'inf'].includes(this.src.slice(j + 1, j + 4))) {
        this.pos = j + 4;
        return [this.parseLimitFunction(`lim ${this.src.slice(j + 1, j + 4)}`)];
      }
      if (LIMIT_FUNCTIONS.has(word)) { this.pos = j; return [this.parseLimitFunction(word)]; }
      if (FUNCTIONS.has(word)) { this.pos = j; return [A.text(word, 'function')]; }
      this.pos = j;
      return decodeRun(word);
    }
    if (isDigit(ch)) {
      let j = this.pos;
      while (j < this.n) {
        const c = this.src[j];
        if (isDigit(c)) j++;
        else if ((c === '.' || c === ',') && isDigit(this.src[j + 1])) j++;
        else break;
      }
      const run = this.src.slice(this.pos, j);
      this.pos = j;
      return [...run].map(c => A.char(c));
    }
    this.pos++;
    if (ALNUM_TO_BASE.has(ch)) {
      const [base, role, style] = ALNUM_TO_BASE.get(ch);
      return [A.char(base, role, style ? { style } : {})];
    }
    return [A.char(ch)];
  }

  parseQuoted() {
    this.pos++;
    let buf = '';
    while (this.pos < this.n) {
      const c = this.src[this.pos];
      if (c === '\\' && (this.src[this.pos + 1] === '"' || this.src[this.pos + 1] === '\\')) {
        buf += this.src[this.pos + 1];
        this.pos += 2;
        continue;
      }
      if (c === '"') { this.pos++; break; }
      buf += c;
      this.pos++;
    }
    return A.text(buf, 'text');
  }

  tryPrescriptGroup() {
    const start = this.pos;
    const content = this.readRawBalanced('(');
    if (content == null) { this.pos = start; return null; }
    const stripped = content.trim();
    if (!stripped.startsWith('_') && !stripped.startsWith('^')) { this.pos = start; return null; }
    const inner = this.parseSub(content);
    if (!(inner.length === 1 && inner[0].type === 'template' && inner[0].template === 'scripts'
          && !((inner[0].slots?.[0] || []).length))) {
      this.pos = start;
      return null;
    }
    const slots = inner[0].slots || [[], [], []];
    const sub = slots[1] || [];
    const sup = slots[2] || [];
    this.skipWs();
    const base = (this.eof() || CLOSERS.has(this.peek()))
      ? [] : unwrapParens(this.parseAtomGroup({ postfix: false }));
    const node = A.template('scripts', [base, sub, sup], { pre: true, hasSub: !!sub.length, hasSup: !!sup.length });
    return this.applyPostfix([node]);
  }

  parseBracketGroup() {
    const openCh = this.peek();
    const closeCh = OPENERS[openCh];
    this.pos++;
    const inner = this.parseBalanced(closeCh);
    if (this.peek() === closeCh) this.pos++;
    else this.warn(`missing ${closeCh}`);
    if (openCh === '(' && inner.length === 1) {
      const node = inner[0];
      if (node.type === 'template' && node.template === 'frac' && node.props?.variant === 'piece') {
        return [A.template('binom', [node.slots?.[0] || [], node.slots?.[1] || []], {})];
      }
    }
    const segments = splitNodesSeparator(inner);
    if (segments.length > 1) {
      return [A.template('fence', segments, { left: openCh, right: closeCh, middle: '|' })];
    }
    return [A.template('fence', [inner], { left: openCh, right: closeCh })];
  }

  parseBarGroup(delim) {
    this.pos++;
    let inner = this.parseSequence(delim);
    if (inner.length === 1 && inner[0] && inner[0].type === 'template' && inner[0].template === 'fence'
        && inner[0].props?.left === '(' && inner[0].props?.right === ')') {
      inner = [...(inner[0].slots?.[0] || [])];
    }
    if (this.peek() === delim) {
      this.pos++;
      return this.applyPostfix([A.template('fence', [inner], { left: delim, right: delim })]);
    }
    return this.applyPostfix([A.char(delim), ...inner]);
  }

  applyPostfix(nodes, allowEmpty = false) {
    if (!nodes.length && !allowEmpty) return nodes;
    let base = nodes;
    let sub = null;
    let sup = null;
    let changed = false;
    while (true) {
      const ch = this.peek();
      if (ch === '_' && sub == null) { this.pos++; sub = this.parseScriptOperand('_'); changed = true; continue; }
      if (ch === '^' && sup == null) { this.pos++; sup = this.parseScriptOperand('^'); changed = true; continue; }
      if (ch === "'") {
        const primes = [];
        while (this.peek() === "'") { this.pos++; primes.push(A.char('′', 'symbol')); }
        sup = [...(sup || []), ...primes];
        changed = true;
        continue;
      }
      if (ch in COMBINING_ACCENTS) {
        const kind = COMBINING_ACCENTS[ch];
        this.pos++;
        const target = unwrapParens(base);
        if (kind === 'underline') return [A.template('overunder', [target], { kind: 'underline' })];
        return [A.template('accent', [target], { kind })];
      }
      if (Object.prototype.hasOwnProperty.call(SUP_MAP, ch)) {
        const buf = [];
        while (!this.eof() && Object.prototype.hasOwnProperty.call(SUP_MAP, this.peek())) {
          buf.push(SUP_MAP[this.peek()]);
          this.pos++;
        }
        sup = [...(sup || []), ...buf.map(c => A.char(c))];
        changed = true;
        continue;
      }
      if (Object.prototype.hasOwnProperty.call(SUB_MAP, ch)) {
        const buf = [];
        while (!this.eof() && Object.prototype.hasOwnProperty.call(SUB_MAP, this.peek())) {
          buf.push(SUB_MAP[this.peek()]);
          this.pos++;
        }
        sub = [...(sub || []), ...buf.map(c => A.char(c))];
        changed = true;
        continue;
      }
      break;
    }
    if (!changed) return base;
    if (base.length === 1 && base[0].type === 'char' && base[0].value in ARROW_CHARS) {
      return [A.template('arrow', [sup || [], sub || []], { kind: ARROW_CHARS[base[0].value] })];
    }
    if (base.length === 1 && base[0].type === 'template' && base[0].template === 'scripts') {
      const node = base[0];
      node.props = node.props || {};
      node.slots = node.slots || [[], [], []];
      const slots = node.slots;
      const hasPre = !!((slots.length > 1 && slots[1]?.length) || (slots.length > 2 && slots[2]?.length));
      if (node.props.pre && hasPre && ((sub && sub.length) || (sup && sup.length))) {
        return [A.template('scripts', [slots[0] || [], slots[1] || [], slots[2] || [], sub || [], sup || []],
          { pre: true, tensor: true, hasSub: true, hasSup: true })];
      }
      if (sub) { slots[1] = sub; node.props.hasSub = true; }
      if (sup) { slots[2] = [...(slots[2] || []), ...sup]; node.props.hasSup = true; }
      return [node];
    }
    return [A.template('scripts', [base, sub || [], sup || []], {})];
  }

  parseScriptOperand(kind) {
    this.skipWs();
    if (this.eof()) return [];
    const ch = this.peek();
    if (Object.prototype.hasOwnProperty.call(SUP_MAP, ch) || Object.prototype.hasOwnProperty.call(SUB_MAP, ch)) {
      const mp = Object.prototype.hasOwnProperty.call(SUP_MAP, ch) ? SUP_MAP : SUB_MAP;
      const buf = [];
      while (!this.eof() && Object.prototype.hasOwnProperty.call(mp, this.peek())) {
        buf.push(mp[this.peek()]);
        this.pos++;
      }
      return buf.map(c => A.char(c));
    }
    if (ch === '(') {
      const content = this.readRawBalanced('(');
      return this.nestedSameKind(this.parseSub(content || ''), kind);
    }
    if (ch === '[' || ch === '{') {
      const content = this.readRawBalanced(ch);
      const inner = this.parseSub(content || '');
      return this.nestedSameKind([A.template('fence', [inner], { left: ch, right: OPENERS[ch] })], kind);
    }
    if (ch === '〖') {
      this.pos++;
      const inner = this.parseBalanced('〗');
      if (this.peek() === '〗') this.pos++;
      return this.nestedSameKind(inner, kind);
    }
    if (ch === '\\') return this.nestedSameKind(this.parseControl(), kind);
    if ('+-−'.includes(ch) && isOperandChar(this.peek(1))) {
      this.pos++;
      const sign = A.char(ch);
      return [sign, ...this.parseScriptOperand(kind)];
    }
    if (isOperandChar(ch)) return this.nestedSameKind(this.readOperandRun(), kind);
    if ('√∛∜'.includes(ch)) return this.nestedSameKind(this.parseRadical(), kind);
    if (BINREL.has(ch) || CLOSERS.has(ch) || ch === '&' || ch === '@') {
      this.pos++;
      return [A.char(ch)];
    }
    this.pos++;
    return [A.char(ch)];
  }

  nestedSameKind(nodes, kind) {
    let cur = nodes;
    while (this.peek() === kind) {
      this.pos++;
      const inner = this.parseScriptOperand(kind);
      cur = [kind === '_' ? A.template('scripts', [cur, inner, []], {}) : A.template('scripts', [cur, [], inner], {})];
    }
    return cur;
  }

  parsePrescript() {
    const ch = this.peek();
    this.pos++;
    let sub = [];
    let sup = [];
    if (ch === '_') {
      sub = this.parseScriptOperand('_');
      if (this.peek() === '^') { this.pos++; sup = this.parseScriptOperand('^'); }
    } else {
      sup = this.parseScriptOperand('^');
      if (this.peek() === '_') { this.pos++; sub = this.parseScriptOperand('_'); }
    }
    this.skipWs();
    if (this.eof() || CLOSERS.has(this.peek()) || '&@'.includes(this.peek())) {
      return [A.template('scripts', [[], sub, sup], { pre: true, hasSub: !!sub.length, hasSup: !!sup.length })];
    }
    const base = unwrapParens(this.parseAtomGroup({ postfix: false }));
    const node = A.template('scripts', [base, sub, sup], { pre: true, hasSub: !!sub.length, hasSup: !!sup.length });
    return this.applyPostfix([node]);
  }

  parseRadical() {
    const ch = this.peek();
    this.pos++;
    let node;
    if (ch === '√' && this.peek() === '(') {
      const content = this.readRawBalanced('(') || '';
      if (this.hasTop(content, '&')) {
        const parts = this.splitTop(content, '&');
        const index = parts.length ? this.parseSub(parts[0]) : [];
        const radicand = parts.length > 1 ? this.parseSub(parts.slice(1).join('&')) : [];
        node = A.template('root', [radicand, index], { index: true });
      } else {
        node = A.template('root', [this.parseSub(content)], { index: false });
      }
    } else if (ch === '√') {
      node = A.template('root', [this.parseOperand()], { index: false });
    } else if (ch === '∛') {
      node = A.template('root', [this.parseOperand(), [A.char('3')]], { index: true });
    } else {
      node = A.template('root', [this.parseOperand(), [A.char('4')]], { index: true });
    }
    return this.applyPostfix([node]);
  }

  parseLimitFunction(name) {
    let sub = [];
    let sup = [];
    while (true) {
      if (this.peek() === '_' && !sub.length) { this.pos++; sub = this.parseScriptOperand('_'); continue; }
      if (this.peek() === '^' && !sup.length) { this.pos++; sup = this.parseScriptOperand('^'); continue; }
      break;
    }
    const body = this.parseNaryand();
    return A.template('nary', [body, sub, sup, [], []], { op: name, limits: 'abovebelow', operatorText: true });
  }

  parseNaryAtom(glyph) {
    this.pos++;
    let sub = [];
    let sup = [];
    while (true) {
      if (this.peek() === '_' && !sub.length) { this.pos++; sub = this.parseScriptOperand('_'); continue; }
      if (this.peek() === '^' && !sup.length) { this.pos++; sup = this.parseScriptOperand('^'); continue; }
      break;
    }
    const body = this.parseNaryand();
    const integral = INTEGRAL_CHARS.has(glyph);
    const node = A.template('nary', [body, sub, sup, [], []],
      { op: glyph, limits: integral ? 'scripts' : 'auto', integral });
    return this.applyPostfix([node]);
  }

  parseNaryand() {
    this.skipWs();
    if (this.eof()) return [];
    const ch = this.peek();
    if (CLOSERS.has(ch) || ch === '〗' || '&@▒'.includes(ch) || ',;:'.includes(ch)) {
      if (ch === '▒') this.pos++;
      return [];
    }
    if (BINREL.has(ch) && !'+-−'.includes(ch)) return [];
    if (ch === '〖') {
      this.pos++;
      const inner = this.parseBalanced('〗');
      if (this.peek() === '〗') this.pos++;
      return inner;
    }
    return this.parseSequence('', { stopBinrel: true });
  }

  parseControl() {
    const name = this.readControlName();
    if (!isAlphaAscii(name[0])) {
      if (name === '\\' || name === '') return [];
      if (name === ' ') return [A.space('thin')];
      return [A.char(name)];
    }
    if (this.peek() === ' ') this.pos++;
    if (name === 'quad') return [A.space('quad')];
    if (name === 'qquad') return [A.space('quad'), A.space('quad')];
    if (['thin', 'thinsp', 'hairsp'].includes(name)) return [A.space('thin')];
    if (['medsp', 'medspace'].includes(name)) return [A.space('medium')];
    if (['thicksp', 'thickspace'].includes(name)) return [A.space('thick')];
    if (['emsp', 'emspace'].includes(name)) return [A.space('custom', 1.0)];
    if (name === 'ensp') return [A.space('custom', 0.5)];
    if (name === 'nbsp') return [A.space('custom', 0.25)];
    if (name === 'zwsp') return [A.space('negthin')];
    if (name in BIG_OPS) return [this.parseNaryNamed(BIG_OPS[name])];
    if (LIMIT_FUNCTIONS.has(name)) return [this.parseLimitFunction(name)];
    if (name === 'limsup' || name === 'liminf') {
      return [this.parseLimitFunction(name === 'limsup' ? 'lim sup' : 'lim inf')];
    }
    if (FUNCTIONS.has(name)) return [A.text(name, 'function')];
    if (name === 'operatorname') {
      let raw = this.readRawBalanced();
      if (raw == null) raw = this.readRawBalanced('{');
      return [A.text((raw || '').trim(), 'function')];
    }
    if (['text', 'textrm', 'textnormal', 'mbox', 'textup', 'textit', 'textbf', 'textsf', 'texttt'].includes(name)) {
      let raw = this.readRawBalanced();
      if (raw == null) raw = this.readRawBalanced('{');
      let role = 'text';
      if (name === 'textbf') role = 'vector';
      else if (name === 'texttt') role = 'mono';
      else if (name === 'textsf') role = 'sans';
      return [A.text((raw || '').replace(/\\(["\\])/g, '$1'), role)];
    }
    if (['frac', 'dfrac', 'tfrac', 'binom'].includes(name)) {
      const a = this.parseControlOperand();
      const b = this.parseControlOperand();
      if (name === 'binom') return [A.template('binom', [a, b], {})];
      return [A.template('frac', [a, b], { variant: 'bar' })];
    }
    if (name in ACCENT_COMMANDS && !(name in OVERUNDER_COMMANDS)) {
      const base = this.parseControlOperand();
      return [A.template('accent', [base], { kind: ACCENT_COMMANDS[name] })];
    }
    if (name in OVERUNDER_COMMANDS) {
      const kind = OVERUNDER_COMMANDS[name];
      const base = this.parseControlOperand();
      let label = null;
      if ((kind === 'overbrace' || kind === 'underbrace') && (this.peek() === '^' || this.peek() === '_')) {
        const marker = this.peek();
        this.pos++;
        label = this.parseScriptOperand(marker);
      }
      const slots = label ? [base, label] : [base];
      return [A.template('overunder', slots, { kind })];
    }
    if (['overset', 'underset', 'stackrel'].includes(name)) {
      const label = this.parseControlOperand();
      const base = this.parseControlOperand();
      return [A.template('overunder', [base, label], { kind: name })];
    }
    if (name === 'longdiv' || name === 'root') {
      const a = this.parseControlOperand();
      if (name === 'longdiv') return [A.template('longdiv', [a, this.parseControlOperand()], {})];
      return [A.template('root', [a], { index: false })];
    }
    if (['phantom', 'hphantom', 'vphantom', 'smash'].includes(name)) {
      return [A.template('phantom', [this.parseControlOperand()], { kind: name })];
    }
    if (name === 'boxed' || name === 'box') return [A.box('rect', this.parseControlOperand())];
    if (['cancel', 'bcancel', 'xcancel'].includes(name)) {
      const kind = name === 'bcancel' ? 'cross' : name === 'xcancel' ? 'double' : 'single';
      return [A.strike(kind, this.parseControlOperand())];
    }
    if (name in STYLE_COMMANDS) {
      const body = this.parseControlOperand();
      if (STYLE_COMMANDS[name]) applyRole(body, STYLE_COMMANDS[name]);
      return body;
    }
    if (name === 'color' || name === 'textcolor') {
      const raw = this.readRawBalanced();
      const body = this.parseControlOperand();
      if (raw) applyColor(body, raw.trim());
      return body;
    }
    if (name === 'left') {
      const left = this.readDelimiterChar();
      const body = this.parseSequence('', { stopRight: true });
      let right = '';
      if (this.startswith('\\right')) {
        this.pos += '\\right'.length;
        right = this.readDelimiterChar();
      } else this.warn('missing \\right');
      return [A.template('fence', [body], { left, right })];
    }
    if (name === 'right' || name === 'middle') {
      const d = this.readDelimiterChar();
      return [A.char(d || '|')];
    }
    if (['matrix', 'pmatrix', 'bmatrix', 'Bmatrix', 'vmatrix', 'Vmatrix', 'cases', 'eqarray'].includes(name)) {
      return [this.parseMatrixCommand(name)];
    }
    if (name in LATEX_COMMANDS) return [A.char(LATEX_COMMANDS[name])];
    this.warn(`unknown control word \\${name}`);
    return [{ type: 'char', value: '□', role: 'symbol', props: { unknownUnicodeMath: `\\${name}` } }];
  }

  parseNaryNamed(glyph) {
    let sub = [];
    let sup = [];
    while (true) {
      if (this.peek() === '_' && !sub.length) { this.pos++; sub = this.parseScriptOperand('_'); continue; }
      if (this.peek() === '^' && !sup.length) { this.pos++; sup = this.parseScriptOperand('^'); continue; }
      break;
    }
    const body = this.parseNaryand();
    const integral = INTEGRAL_CHARS.has(glyph);
    return A.template('nary', [body, sub, sup, [], []],
      { op: glyph, limits: integral ? 'scripts' : 'auto', integral });
  }

  parseControlOperand() {
    this.skipWs();
    if (this.eof()) return [];
    const ch = this.peek();
    if (ch === '(' || ch === '{') {
      const content = this.readRawBalanced(ch);
      return this.parseSub(content || '');
    }
    return unwrapParens(this.parseAtomGroup());
  }

  readDelimiterChar() {
    this.skipWs();
    if (this.eof()) return '';
    const ch = this.peek();
    if (ch === '\\') {
      const name = this.readControlName();
      if (name === '{' || name === 'lbrace') return '{';
      if (name === '}' || name === 'rbrace') return '}';
      if (['|', 'Vert', 'lVert', 'rVert'].includes(name)) return '‖';
      if (name === 'vert') return '|';
      if (name === 'langle') return '⟨';
      if (name === 'rangle') return '⟩';
      if (name in LATEX_COMMANDS) return LATEX_COMMANDS[name];
      return name;
    }
    this.pos++;
    return ch === '.' ? '' : ch;
  }

  parseMatrixCommand(name) {
    if (name in MATRIX_GLYPHS) name = MATRIX_GLYPHS[name][0];
    this.skipWs();
    if (!'([{'.includes(this.peek())) return A.matrix([[[]]], { fence: null, align: 'c' });
    const content = this.readRawBalanced(this.peek()) || '';
    const rowsText = this.splitTop(content, '@');
    if (name === 'cases') {
      const rows = rowsText.map(rtext => {
        let cells = this.splitTop(rtext, '&');
        if (cells.length && !cells[0].trim()) cells = cells.slice(1);
        return cells.map(c => this.parseSub(c));
      });
      const maxCols = Math.max(...rows.map(r => r.length), 1);
      const norm = rows.map(r => Array.from({ length: maxCols }, (_, c) => r[c] || []));
      return A.matrix(norm, { fence: 'braceLeft', align: 'l', colAligns: Array(maxCols).fill('l'), env: 'cases', colGap: 0.85 });
    }
    const rows = rowsText.map(rtext => this.splitTop(rtext, '&').map(c => this.parseSub(c)));
    const maxCols = Math.max(...rows.map(r => r.length), 1);
    const norm = rows.map(r => Array.from({ length: maxCols }, (_, c) => r[c] || []));
    if (name === 'eqarray') {
      if (norm.every(r => r.length <= 1)) return A.pile(norm.map(r => r[0] || []), { align: 'c' });
      const colAligns = Array.from({ length: maxCols }, (_, c) => (c % 2 === 0 ? 'r' : 'l'));
      return A.matrix(norm, { fence: null, align: 'al', colAligns, env: 'aligned', rowGap: 0.28 });
    }
    return A.matrix(norm, { fence: MATRIX_FENCES[name] ?? null, align: 'c' });
  }

  parseEnclosure(glyph) {
    this.pos++;
    this.skipWs();
    if (glyph === '□') return [A.box('rect', this.parseControlOperand())];
    if (this.peek() === '(') {
      const content = this.readRawBalanced('(') || '';
      if (this.hasTop(content, '&')) {
        const parts = this.splitTop(content, '&');
        const maskText = parts[0].trim();
        const bodyText = parts.slice(1).join('&');
        if (/^\d+$/.test(maskText)) {
          const mask = parseInt(maskText, 10);
          const body = this.parseSub(bodyText);
          if (mask === 14) return [A.template('overunder', [body], { kind: 'overline' })];
          if (mask === 13) return [A.template('overunder', [body], { kind: 'underline' })];
          if (mask === 16) return [A.strike('single', body)];
          if (mask === 64 || mask === 128) return [A.strike('cross', body)];
          if (mask === 192 || mask === 48) return [A.strike('double', body)];
          return [A.box('rect', body, { mask })];
        }
      }
      return [A.box('rect', this.parseSub(content))];
    }
    return [A.box('rect', this.parseControlOperand())];
  }
}

export function parseUnicodeMathDetails(source, opts = {}) {
  const parser = new UnicodeMathParser(source, opts);
  return { doc: parser.parse(), warnings: parser.warnings, source: String(source ?? '') };
}

export function parseUnicodeMath(source, opts = {}) {
  return parseUnicodeMathDetails(source, opts).doc;
}

export const fromUnicodeMath = parseUnicodeMath;
export const unicodemathToAst = parseUnicodeMath;

export function splitEquationNumber(text) {
  let depth = 0;
  let inQuote = false;
  for (let i = 0; i < text.length; i++) {
    const ch = text[i];
    if (ch === '"') { inQuote = !inQuote; continue; }
    if (inQuote) continue;
    if ('([{'.includes(ch)) depth++;
    else if (')]}'.includes(ch)) depth = Math.max(0, depth - 1);
    else if (ch === '#' && depth === 0) return [text.slice(0, i).trimEnd(), text.slice(i + 1).trim()];
  }
  return [text, ''];
}

// ---------------------------------------------------------------------------
// Serialiser
// ---------------------------------------------------------------------------
function allAlnumRun(nodes) {
  if (!nodes || !nodes.length) return false;
  for (const n of nodes) {
    if (!n || n.type !== 'char') return false;
    const v = n.value || '';
    if ([...v].length !== 1) return false;
    if (ALNUM_TO_BASE.has(v)) continue;
    if (!(isLetter(v) || isDigit(v) || v === '∞')) return false;
  }
  return true;
}

function needsParens(nodes, fenceParens = true) {
  if (!nodes || !nodes.length) return false;
  if (allAlnumRun(nodes)) return false;
  if (nodes.length === 1 && nodes[0]) {
    const n = nodes[0];
    const t = n.type;
    if (t === 'char' || t === 'space') return false;
    if (t === 'text' && n.role === 'function') return false;
    if (t === 'template') {
      const name = n.template;
      if (name === 'fence') return fenceParens;
      if (['root', 'accent', 'box', 'strike', 'phantom', 'scripts'].includes(name)) return false;
      return true;
    }
    if (t === 'fence') return fenceParens;
    if (['matrix', 'accent', 'overunder', 'arrow', 'box', 'strike'].includes(t)) return false;
    return false;
  }
  return true;
}

function startsFactorChar(ch) {
  if (!ch) return false;
  if (isOperandChar(ch) || ch in OPENERS || '|‖〖\\√∛∜▭□¯▁"'.includes(ch)) return true;
  if (ch in MATRIX_GLYPHS || BIG_OP_CHARS.has(ch)) return true;
  return false;
}

function endsRunChar(text) {
  if (!text) return false;
  const ch = text[text.length - 1];
  return !!ch && (isOperandChar(ch) || ch === '′');
}

function nextStartsRun(nxt) {
  if (!nxt) return false;
  const nt = nxt.type;
  if (nt === 'char') {
    const v = nxt.value || '';
    return !!v && isOperandChar(v[0]);
  }
  if (nt === 'text') return nxt.role === 'function';
  if (nt === 'template') {
    const name = nxt.template;
    if (name === 'frac') return true;
    if (['nary', 'accent', 'box', 'strike', 'phantom', 'fence'].includes(name)) return false;
    if (name === 'scripts') {
      const base = nxt.slots?.[0] || [];
      return base.length ? nextStartsRun(base[0]) : false;
    }
  }
  return false;
}

function needsSeparatorAfter(node, nxt) {
  const t = node.type;
  if (t === 'char') return false;
  const nt = nxt.type;
  let startsFactor = true;
  if (nt === 'char') {
    const v = nxt.value || '';
    if (!v) return false;
    startsFactor = startsFactorChar(v[0]);
  } else if (nt === 'space') return false;
  if (t === 'template') {
    const name = node.template;
    if (name === 'frac') return startsFactor;
    if (name === 'scripts') return nextStartsRun(nxt) && !(node.props?.pre);
    if (name === 'nary') return startsFactor;
  }
  return false;
}

function containsBar(nodes, delim) {
  for (const n of nodes || []) {
    if (!n || typeof n !== 'object') continue;
    const t = n.type;
    if (t === 'template' && n.template === 'fence') {
      const p = n.props || {};
      if (p.left === delim && p.right === delim) return true;
      for (const slot of n.slots || []) if (containsBar(slot, delim)) return true;
    } else if (t === 'matrix' || t === 'pile' || t === 'lines') {
      continue;
    } else {
      for (const slot of n.slots || []) if (containsBar(slot, delim)) return true;
      if (Array.isArray(n.children) && containsBar(n.children, delim)) return true;
    }
  }
  return false;
}

function hasTopBinrel(nodes) {
  for (const n of nodes || []) {
    if (!n) continue;
    if (n.type === 'char') {
      if (BINREL.has(n.value || '') && !n.props?.alignMark) return true;
    } else if (n.type === 'template' && n.template === 'fence') {
      continue;
    } else if (n.type === 'matrix' || n.type === 'pile' || n.type === 'lines') continue;
  }
  return false;
}

export class UnicodeMathWriter {
  write(docOrNode) {
    if (Array.isArray(docOrNode)) return this.seq(docOrNode);
    if (docOrNode && typeof docOrNode === 'object') {
      if (docOrNode.type === 'math') return this.seq(docOrNode.children || []);
      if (docOrNode.type === 'row') return this.seq(docOrNode.children || []);
      return this.node(docOrNode);
    }
    return '';
  }

  operand(nodes) {
    if (!nodes || !nodes.length) return '()';
    const body = this.seq(nodes);
    return needsParens(nodes) ? `(${body})` : body;
  }

  scriptBase(nodes) {
    if (!nodes || !nodes.length) return '{}';
    const body = this.seq(nodes);
    return needsParens(nodes, false) ? `(${body})` : body;
  }

  scriptOperand(nodes) {
    if (!nodes || !nodes.length) return '()';
    if (allAlnumRun(nodes)) return this.seq(nodes);
    if (nodes.length === 1 && nodes[0]?.type === 'char' && '∞+-−'.includes(nodes[0].value)) return nodes[0].value;
    return `(${this.seq(nodes)})`;
  }

  escapeChar(ch) {
    return ESCAPE_CHARS.has(ch) ? `\\${ch}` : ch;
  }

  seq(nodes) {
    let out = '';
    const list = nodes || [];
    for (let i = 0; i < list.length; i++) {
      const n = list[i];
      if (!n || typeof n !== 'object') continue;
      const t = n.type;
      const nxt = list[i + 1] || null;
      if (t === 'char') {
        const v = n.value || '';
        if ([...v].length === 1) out += this.charText(n);
        else for (const ch of [...v]) out += this.escapeChar(ch);
      } else if (t === 'text') {
        const txt = this.text(n);
        if (n.role === 'function' && out && /[\p{L}\p{Nd}]$/u.test(out) && /^\p{L}/u.test(txt)) out += ' ';
        out += txt;
        const nxt = list[i + 1];
        if (n.role === 'function' && nxt && nxt.type === 'char' && isAlphaAscii((nxt.value || '')[0])) out += ' ';
      } else if (t === 'space') out += this.space(n);
      else if (t === 'template') {
        let forceNary = false;
        if (n.template === 'nary' && nxt && nxt.type !== 'space') {
          if (nxt.type === 'char') {
            const nv = nxt.value || '';
            forceNary = !!nv && !BINREL.has(nv) && !CLOSERS.has(nv);
          } else forceNary = true;
        }
        out += this.template(n, forceNary);
      }
      else if (t === 'matrix') out += this.matrix(n);
      else if (t === 'pile') out += this.pile(n);
      else if (t === 'lines') out += this.lines(n);
      else if (t === 'accent') out += this.accent(n);
      else if (t === 'overunder') out += this.overunder(n);
      else if (t === 'fence') out += this.fence(n);
      else if (t === 'arrow') out += this.arrow(n);
      else if (t === 'box') out += this.box(n);
      else if (t === 'strike') out += this.strike(n);
      else if (t === 'row') out += this.seq(n.children || []);
      else if (t === 'chem-structure') out += this.quote(n.props?.smiles || '');
      else if (t === 'orbital') out += this.quote(n.props?.config || '');
      else if (t === 'lewis') out += this.quote(n.props?.element || 'O');
      if (nxt && nxt.type !== 'space' && needsSeparatorAfter(n, nxt)) out += ' ';
      else if (nxt && nxt.type === 'template' && nxt.template === 'frac' && endsRunChar(out)) out += ' ';
    }
    return out;
  }

  charText(n) {
    const props = n.props || {};
    if (props.alignMark) return '&';
    if (props.unknownUnicodeMath) return props.unknownUnicodeMath;
    const ch = n.value || '';
    if ([...ch].length === 1) {
      const styled = styledChar(ch, n);
      if (styled !== ch) return styled;
    }
    return [...ch].map(c => this.escapeChar(c)).join('');
  }

  text(n) {
    const txt = n.text || '';
    if (n.role === 'function') {
      if (FUNCTIONS.has(txt) || LIMIT_FUNCTIONS.has(txt) || txt === 'lim sup' || txt === 'lim inf') return txt;
      return `\\operatorname(${txt})`;
    }
    return this.quote(txt);
  }

  quote(text) {
    return `"${String(text).replace(/\\/g, '\\\\').replace(/"/g, '\\"')}"`;
  }

  space(n) {
    const width = n.width || 'thin';
    if (width === 'custom') {
      const em = n.em;
      if (em == null) return '\u2004';
      if (em >= 1.0) return '\u2003';
      if (em >= 0.5) return '\u2002';
      if (em >= 0.25) return '\u2004';
      return '\u2009';
    }
    return WIDTH_TO_CHAR[width] || '\u2009';
  }

  splitAlign(row) {
    const cells = [[]];
    for (const node of row || []) {
      if (node && node.type === 'char' && node.props?.alignMark) cells.push([]);
      else cells[cells.length - 1].push(node);
    }
    return cells;
  }

  template(n, forceNary = false) {
    const name = n.template;
    const p = n.props || {};
    const s = n.slots || [];
    const S = i => this.seq(s[i] || []);
    const O = i => this.operand(s[i] || []);
    if (name === 'frac') {
      const variant = p.variant || 'bar';
      const sep = variant === 'slash' || variant === 'beveled' ? '⁄' : '/';
      return `${O(0)}${sep}${O(1)}`;
    }
    if (name === 'binom') return `(${S(0)}¦${S(1)})`;
    if (name === 'mixed') return `${S(0)} ${O(1)}/${O(2)}`;
    if (name === 'root') {
      if (s.length > 1 && s[1]?.length) return `√(${S(1)}&${S(0)})`;
      return `√(${S(0)})`;
    }
    if (name === 'longdiv') return `\\longdiv(${S(0)})(${S(1)})`;
    if (name === 'scripts') return this.scripts(n);
    if (name === 'nary') return this.nary(n, forceNary);
    if (name === 'fence') return this.fence(n);
    if (name === 'cases') {
      const rows = (s || []).map(row => this.splitAlign(row).map(c => this.seq(c)).join('&'));
      return `\\cases(${rows.join('@')})`;
    }
    if (name === 'accent') return this.accent(n);
    if (name === 'overunder') return this.overunder(n);
    if (name === 'arrow') return this.arrow(n);
    if (name === 'box') return this.box(n);
    if (name === 'strike') return this.strike(n);
    if (name === 'phantom') return `\\phantom(${S(0)})`;
    if (name === 'chem-formula' || name === 'chem-equation') return this.quote(A.toPlainText(s[0] || []));
    if (name === 'space') return this.space(p);
    return (s || []).map((_, i) => S(i)).join('');
  }

  scripts(n) {
    const p = n.props || {};
    const s = n.slots || [];
    const base = s[0] || [];
    if (p.tensor || (p.pre && s.length >= 5)) {
      const pre = this.prescript(s[1] || [], s[2] || []);
      return pre + this.scriptBase(base) + this.postScripts(s[3] || [], s[4] || []);
    }
    if (p.pre) return this.prescript(s[1] || [], s[2] || []) + this.scriptBase(base);
    return this.scriptBase(base) + this.postScripts(s[1] || [], s[2] || []);
  }

  prescript(sub, sup) {
    let inner = '';
    if (sub && sub.length) inner += `_${this.scriptOperand(sub)}`;
    if (sup && sup.length) inner += `^${this.scriptOperand(sup)}`;
    return inner ? `(${inner})` : '';
  }

  postScripts(sub, supList) {
    let out = '';
    const sup = [...(supList || [])];
    let primes = 0;
    while (sup.length && sup[sup.length - 1]?.type === 'char' && sup[sup.length - 1].value === '′') {
      sup.pop();
      primes++;
    }
    if (sub && sub.length) out += `_${this.scriptOperand(sub)}`;
    if (sup.length) out += `^${this.scriptOperand(sup)}`;
    out += "'".repeat(primes);
    return out;
  }

  nary(n, forceGroup = false) {
    const p = n.props || {};
    const s = n.slots || [];
    const op = p.op || '∑';
    const opText = (p.operatorText || [...op].length > 1) ? op.replace(/ /g, '\u00a0') : op;
    let out = opText;
    if (s[1]?.length) out += `_${this.scriptOperand(s[1])}`;
    if (s[2]?.length) out += `^${this.scriptOperand(s[2])}`;
    const body = s[0] || [];
    if (body.length) {
      const bodyText = this.seq(body);
      out += (forceGroup || hasTopBinrel(body)) ? `〖${bodyText}〗` : ` ${bodyText}`;
    } else if (forceGroup) {
      out += '〖〗';
    }
    return out;
  }

  fence(n) {
    const p = n.props || {};
    const s = n.slots || [];
    const left = p.left || '├';
    const right = p.right || '┤';
    let body;
    if (s.length > 1) body = s.map(x => this.seq(x)).join('│');
    else {
      const inner = s[0] || [];
      body = this.seq(inner);
      if ((left === '|' || left === '‖') && right === left && containsBar(inner, left)) body = `(${body})`;
    }
    return `${left === '' ? '├' : left}${body}${right === '' ? '┤' : right}`;
  }

  matrix(n) {
    const p = n.props || {};
    const rows = n.rows || [];
    const body = rows.map(r => {
      const cells = Array.isArray(r) ? r : (r.cells || []);
      return cells.map(c => this.seq(c || [])).join('&');
    }).join('@');
    const env = p.env;
    const fence = p.fence;
    if (env === 'aligned') return `\\eqarray(${body})`;
    if (env === 'cases' || fence === 'braceLeft') return `\\cases(${body})`;
    const name = { paren: 'pmatrix', bracket: 'bmatrix', brace: 'Bmatrix', bar: 'vmatrix', norm: 'Vmatrix' }[fence] || 'matrix';
    return `\\${name}(${body})`;
  }

  pile(n) {
    const rows = n.rows || [];
    return `\\eqarray(${rows.map(row => this.splitAlign(row).map(c => this.seq(c)).join('&')).join('@')})`;
  }

  lines(n) {
    const rows = n.lines || [];
    return `\\eqarray(${rows.map(row => this.seq(row)).join('@')})`;
  }

  accent(n) {
    const p = n.props || {};
    const kind = p.kind || n.kind || 'hat';
    const body = this.seq((n.slots || [[]])[0]);
    return `\\${ACCENT_TO_COMMAND[kind] || 'hat'}(${body})`;
  }

  overunder(n) {
    const p = n.props || {};
    const kind = p.kind || n.kind || 'overline';
    const s = n.slots || [];
    const base = this.seq(s[0] || []);
    const label = this.seq(s[1] || []);
    if (kind === 'overset' || kind === 'stackrel') return `${this.scriptBase(s[0] || [])}┴(${this.seq(s[1] || [])})`;
    if (kind === 'underset') return `${this.scriptBase(s[0] || [])}┬(${this.seq(s[1] || [])})`;
    const cmd = OVERUNDER_TO_COMMAND[kind] || 'overbar';
    let out = `\\${cmd}(${base})`;
    if (kind === 'overbrace' && label) out += `^(${label})`;
    else if (kind === 'underbrace' && label) out += `_(${label})`;
    return out;
  }

  arrow(n) {
    const p = n.props || {};
    const kind = p.kind || 'rightarrow';
    const s = n.slots || [];
    let out = ARROW_KIND_CHARS[kind] || '→';
    if (s[0]?.length) out += `^${this.scriptOperand(s[0])}`;
    if (s[1]?.length) out += `_${this.scriptOperand(s[1])}`;
    return out;
  }

  box(n) {
    const p = n.props || {};
    const body = this.seq((n.slots || [[]])[0]);
    return p.shape && p.shape !== 'rect' ? `\\box(${body})` : `\\rect(${body})`;
  }

  strike(n) {
    const p = n.props || {};
    const kind = p.kind || 'single';
    const mask = { single: 16, cross: 64, double: 192 }[kind] || 16;
    return `\\rect(${mask}&${this.seq((n.slots || [[]])[0])})`;
  }

  node(n) {
    if (!n || typeof n !== 'object') return '';
    const t = n.type;
    if (t === 'char') return this.charText(n);
    if (t === 'text') return this.text(n);
    if (t === 'space') return this.space(n);
    if (t === 'template') return this.template(n);
    if (t === 'matrix') return this.matrix(n);
    if (t === 'pile') return this.pile(n);
    if (t === 'lines') return this.lines(n);
    if (t === 'accent') return this.accent(n);
    if (t === 'overunder') return this.overunder(n);
    if (t === 'fence') return this.fence(n);
    if (t === 'arrow') return this.arrow(n);
    if (t === 'box') return this.box(n);
    if (t === 'strike') return this.strike(n);
    if (t === 'row') return this.seq(n.children || []);
    return '';
  }
}

export function toUnicodeMath(docOrNode) {
  const doc = docOrNode && docOrNode.type === 'math' ? A.normalizeMath(docOrNode)
    : (docOrNode ? A.normalizeMath(docOrNode) : A.createMath([]));
  return new UnicodeMathWriter().write(doc);
}

export const astToUnicodeMath = toUnicodeMath;

export default { parseUnicodeMath, toUnicodeMath, fromUnicodeMath, splitEquationNumber };
