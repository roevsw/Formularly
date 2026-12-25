/**
 * Natural-display calculator expression parser.
 *
 * Converts the calculator's linear source text into the same equation AST the
 * editor uses, attaching a source span (`src: { start, end }`) to every node
 * and a span per editable slot (`parts`, `cellRanges`, `rowRanges`). Those
 * spans let the entry component map a caret in the linear source to a caret in
 * the typeset 2D layout and back again.
 *
 * The parser accepts everyday calculator syntax (`1/3 + sqrt(2)`, `sin(30)^2`,
 * `nCr(10,3)`, `10!`, `0xFF`, `[[1,2],[3,4]]`) as well as LaTeX
 * (`\frac{1}{3}`, `\sqrt[3]{x}`, `\int_{0}^{1} x^2\,dx`,
 * `\begin{pmatrix} a & b \\ c & d \end{pmatrix}`, `\ce{CH4 + O2 -> CO2 + 2H2O}`).
 * It is deliberately error tolerant: a missing delimiter still produces a
 * layoutable AST while reporting an error with its source position.
 */
import * as A from '../core/ast.js';
import { parseLatex, toLatex } from '../core/latex.js';
import { LATEX_COMMANDS } from '../core/latex-symbols.js';

const SUP_MAP = {
  '⁰': '0', '¹': '1', '²': '2', '³': '3', '⁴': '4', '⁵': '5', '⁶': '6', '⁷': '7', '⁸': '8', '⁹': '9',
  '⁺': '+', '⁻': '−', '⁼': '=', '⁽': '(', '⁾': ')', 'ⁿ': 'n', 'ⁱ': 'i',
  'ᵃ': 'a', 'ᵇ': 'b', 'ᶜ': 'c', 'ᵈ': 'd', 'ᵏ': 'k', 'ˣ': 'x', 'ʸ': 'y', 'ᶻ': 'z',
};
const SUB_MAP = {
  '₀': '0', '₁': '1', '₂': '2', '₃': '3', '₄': '4', '₅': '5', '₆': '6', '₇': '7', '₈': '8', '₉': '9',
  '₊': '+', '₋': '−', '₌': '=', '₍': '(', '₎': ')',
  'ₐ': 'a', 'ₑ': 'e', 'ₒ': 'o', 'ₓ': 'x', 'ₕ': 'h', 'ₖ': 'k', 'ₗ': 'l', 'ₘ': 'm', 'ₙ': 'n', 'ₚ': 'p', 'ₛ': 's', 'ₜ': 't',
  'ᵢ': 'i', 'ⱼ': 'j',
};

const GREEK = {
  alpha: 'α', beta: 'β', gamma: 'γ', delta: 'δ', epsilon: 'ε', varepsilon: 'ε', zeta: 'ζ', eta: 'η',
  theta: 'θ', vartheta: 'ϑ', iota: 'ι', kappa: 'κ', lambda: 'λ', mu: 'μ', nu: 'ν', xi: 'ξ',
  omicron: 'ο', pi: 'π', varpi: 'ϖ', rho: 'ρ', varrho: 'ϱ', sigma: 'σ', varsigma: 'ς', tau: 'τ',
  upsilon: 'υ', phi: 'φ', varphi: 'φ', chi: 'χ', psi: 'ψ', omega: 'ω',
  Gamma: 'Γ', Delta: 'Δ', Theta: 'Θ', Lambda: 'Λ', Xi: 'Ξ', Pi: 'Π', Sigma: 'Σ', Phi: 'Φ', Psi: 'Ψ', Omega: 'Ω',
};

const CONSTANTS = {
  inf: '∞', infinity: '∞', infty: '∞', oo: '∞',
};

const FUNCTION_NAMES = [
  'arcsin', 'arccos', 'arctan', 'arccot', 'arcsec', 'arccsc',
  'asinh', 'acosh', 'atanh', 'sinh', 'cosh', 'tanh', 'coth', 'sech', 'csch',
  'asin', 'acos', 'atan', 'atan2', 'nthroot', 'transpose', 'integrate', 'factorial',
  'stdevp', 'stdev', 'variance', 'approx', 'random', 'round', 'floor', 'gamma', 'log10',
  'sqrt', 'cbrt', 'root', 'frac', 'binom', 'pow', 'sign', 'sgn', 'sin', 'cos', 'tan',
  'cot', 'sec', 'csc', 'log2', 'log', 'ln', 'lg', 'exp', 'abs', 'ceil', 'min', 'max',
  'gcd', 'lcm', 'mod', 'nCr', 'nPr', 'det', 'inv', 'trace', 'rank', 'conj', 'arg',
  'mean', 'median', 'mode', 'var', 'varp', 'sum', 'prod', 'solve', 'diff', 'limit',
  'partfrac', 'apart', 'partfractions', 'partialfraction', 'partialfractions',
  'Re', 'Im', 'erf', 'rand',
];
const FUNCTIONS = new Set(FUNCTION_NAMES);
const FUNCTION_PREFIXES = [...FUNCTION_NAMES].sort((a, b) => b.length - a.length);

const BIG_OPS = {
  int: ['∫', true], iint: ['∬', true], iiint: ['∭', true], iiiint: ['⨌', true],
  oint: ['∮', true], oiint: ['∯', true], oiiint: ['⨰', true],
  sum: ['∑', false], prod: ['∏', false], coprod: ['∐', false],
  bigcup: ['⋃', false], bigcap: ['⋂', false], bigvee: ['⋁', false], bigwedge: ['⋀', false],
  bigoplus: ['⨁', false], bigotimes: ['⨂', false], bigodot: ['⨀', false],
  biguplus: ['⨄', false], bigsqcup: ['⨆', false],
};
const BIG_OP_CHARS = {
  '∫': ['∫', true], '∬': ['∬', true], '∭': ['∭', true], '∮': ['∮', true],
  '∑': ['∑', false], '∏': ['∏', false], '∐': ['∐', false],
};
const LIMIT_FUNCTIONS = new Set(['lim', 'max', 'min', 'sup', 'inf', 'limsup', 'liminf']);
const LATEX_FUNCTIONS = new Set([
  'sin', 'cos', 'tan', 'cot', 'sec', 'csc', 'arcsin', 'arccos', 'arctan', 'arccot', 'arcsec', 'arccsc',
  'sinh', 'cosh', 'tanh', 'coth', 'sech', 'csch', 'arsinh', 'arcosh', 'artanh',
  'log', 'ln', 'lg', 'exp', 'det', 'dim', 'ker', 'deg', 'gcd', 'hom', 'arg', 'Pr', 'tr', 'sgn', 'mod',
  'Re', 'Im', 'diag', 'span', 'rank', 'trace',
]);

const MATRIX_ENVS = {
  matrix: { fence: null, align: 'c' },
  pmatrix: { fence: 'paren', align: 'c' },
  bmatrix: { fence: 'bracket', align: 'c' },
  Bmatrix: { fence: 'brace', align: 'c' },
  vmatrix: { fence: 'bar', align: 'c' },
  Vmatrix: { fence: 'norm', align: 'c' },
  smallmatrix: { fence: null, align: 'c', small: true },
};
const CASES_ENVS = new Set(['cases', 'dcases', 'rcases']);
const ALIGNED_ENVS = new Set(['aligned', 'align', 'align*', 'alignedat', 'alignat', 'split', 'eqnarray', 'eqnarray*']);
const GATHERED_ENVS = new Set(['gathered', 'gather', 'gather*', 'multline', 'multline*']);
const EQUATION_ENVS = new Set(['equation', 'equation*', 'displaymath', 'math']);

const RELATION_TOKENS = [
  ['<==>', '⇔'], ['<=>', '⇌'], ['<->', '↔'], ['-->', '→'], ['<--', '←'],
  ['<=', '≤'], ['>=', '≥'], ['!=', '≠'], ['==', '='], ['->', '→'], ['<-', '←'],
  ['=>', '⇒'], ['=<', '⇐'], ['~=', '≈'], ['-=', '≡'],
];
const RELATION_CHARS = new Set(['=', '<', '>', '≤', '≥', '≠', '≈', '≡', '∼', '≃', '≅', '∝', '→', '←', '↔', '⇒', '⇐', '⇔', '⇌']);
const CLOSE_CHARS = ')]}';
const SYMBOL_CHARS = new Set(['‖', '∥', '⟨', '⟩', '⌊', '⌋', '⌈', '⌉', '′', '″', '‴', '∈', '∉', '⊂', '⊃', '⊆', '⊇', '∪', '∩', '∅', 'ℝ', 'ℤ', 'ℕ', 'ℚ', 'ℂ', '°']);
const SIGN_CHARS = '+-−±∓';

const TEXT_COMMANDS = new Set(['text', 'textrm', 'textnormal', 'mbox', 'textup', 'textit', 'textbf', 'textsf', 'texttt']);

const SPACE_COMMANDS = {
  ',': 'thin', ':': 'medium', '>': 'medium', ';': 'thick', '!': 'negthin', ' ': 'custom', quad: 'quad', qquad: 'qquad',
};

// ---------------------------------------------------------------------------
// Span helpers
// ---------------------------------------------------------------------------
function withSrc(node, start, end) {
  node.src = { start, end };
  return node;
}

function charNode(value, role, start, end) {
  return withSrc(A.char(value, role), start, end);
}

function makeTemplate(name, slots, props = {}) {
  return {
    type: 'template',
    template: name,
    slots: (slots || []).map(s => (Array.isArray(s) ? s.slice() : [])),
    props: { ...(props || {}) },
  };
}

function makeMatrix(rows, props = {}) {
  return {
    type: 'matrix',
    rows: (rows || []).map(cells => ({ cells: (cells || []).map(c => (Array.isArray(c) ? c.slice() : [])) })),
    props: { ...(props || {}) },
  };
}

function makePile(rows, props = {}) {
  return {
    type: 'pile',
    rows: (rows || []).map(r => (Array.isArray(r) ? r.slice() : [])),
    props: { ...(props || {}) },
  };
}

function rangeOfNodes(nodes, fallbackStart, fallbackEnd) {
  if (nodes && nodes.length) {
    const first = nodes[0];
    const last = nodes[nodes.length - 1];
    return {
      start: first?.src?.start ?? fallbackStart,
      end: last?.src?.end ?? fallbackEnd,
    };
  }
  return { start: fallbackStart, end: fallbackStart };
}

function trimRange(src, start, end) {
  let s = Math.max(0, start);
  let e = Math.min(src.length, end);
  while (s < e && /\s/.test(src[s])) s++;
  while (e > s && /\s/.test(src[e - 1])) e--;
  return { start: s, end: e };
}

function isLetterChar(ch) { return !!ch && /[A-Za-z]/.test(ch); }
function isDigitChar(ch) { return !!ch && /[0-9]/.test(ch); }
function isSupChar(ch) { return !!ch && Object.prototype.hasOwnProperty.call(SUP_MAP, ch); }
function isSubChar(ch) { return !!ch && Object.prototype.hasOwnProperty.call(SUB_MAP, ch); }

function unwrapFenceNode(node) {
  if (!node || node.type !== 'template' || node.template !== 'fence') return null;
  const p = node.props || {};
  if (p.middle) return null;
  if (!(p.left === '(' && p.right === ')')) return null;
  const inner = node.slots?.[0] || [];
  const innerRange = node.parts?.[0] || rangeOfNodes(inner, node.src?.start ?? 0, node.src?.end ?? 0);
  return {
    nodes: inner,
    range: innerRange,
    outerStart: node.src?.start ?? innerRange.start,
    outerEnd: node.src?.end ?? innerRange.end,
  };
}

function unwrapFractionOperand(nodes, fallbackStart, fallbackEnd) {
  if (nodes.length === 1) {
    const f = unwrapFenceNode(nodes[0]);
    if (f) return { ...f, emptyParens: f.nodes.length === 0 };
  }
  const range = rangeOfNodes(nodes, fallbackStart, fallbackEnd);
  return { nodes, range, outerStart: range.start, outerEnd: range.end, emptyParens: false };
}

// ---------------------------------------------------------------------------
// Parser
// ---------------------------------------------------------------------------
export class NaturalParser {
  constructor(src) {
    this.src = String(src ?? '');
    this.pos = 0;
    this.limit = this.src.length;
    this.errors = [];
    this.warnings = [];
  }

  eof() { return this.pos >= this.limit; }
  peek(k = 0) { return this.src[this.pos + k]; }
  rest() { return this.src.slice(this.pos, this.limit); }
  startsWith(s) { return this.src.startsWith(s, this.pos); }

  skipWs() {
    while (this.pos < this.limit && /\s/.test(this.src[this.pos])) this.pos++;
  }

  err(message, start = this.pos, end = start) {
    const s = Math.max(0, start);
    if (this.errors.some(e => e.start === s && e.message === message)) return;
    this.errors.push({ message, start: s, end: Math.max(s, end) });
  }

  warn(message, start = this.pos) {
    this.warnings.push({ message, start });
  }

  atCommand(name) {
    const token = '\\' + name;
    if (!this.src.startsWith(token, this.pos)) return false;
    const next = this.src[this.pos + token.length];
    return !next || !/[A-Za-z]/.test(next);
  }

  // ---- top level ---------------------------------------------------------
  parse() {
    const children = this.parseSequence('', {});
    this.skipWs();
    if (!this.eof()) {
      const start = this.pos;
      const ch = this.peek();
      this.pos++;
      this.err(`Unexpected “${ch}”`, start, this.pos);
      children.push(charNode(ch, 'symbol', start, this.pos));
    }
    return { version: 1, type: 'math', style: 'display', children };
  }

  matchRelationAt() {
    const rest = this.rest();
    for (const [raw, value] of RELATION_TOKENS) {
      if (rest.startsWith(raw)) return { raw, value };
    }
    if (rest.length && RELATION_CHARS.has(rest[0])) return { raw: rest[0], value: rest[0] };
    return null;
  }

  isBinRelStart() {
    if (this.eof()) return false;
    const ch = this.peek();
    if (SIGN_CHARS.includes(ch)) return true;
    if (this.matchRelationAt()) return true;
    if (ch === ',' || ch === ';') return true;
    if (CLOSE_CHARS.includes(ch)) return true;
    return false;
  }

  parseSequence(stopChars = '', opts = {}) {
    const out = [];
    const stopAtBinRel = !!opts.stopAtBinRel;
    while (true) {
      this.skipWs();
      if (this.eof()) break;
      const ch = this.peek();
      if (stopChars && stopChars.includes(ch)) break;
      if (this.atCommand('right') || this.atCommand('end') || this.atCommand('middle')) break;
      if (stopAtBinRel && this.isBinRelStart()) break;
      const rel = this.matchRelationAt();
      if (rel) {
        const start = this.pos;
        this.pos += rel.raw.length;
        out.push(charNode(rel.value, 'relation', start, this.pos));
        continue;
      }
      if (SIGN_CHARS.includes(ch)) {
        const start = this.pos;
        this.pos++;
        const value = ch === '-' ? '−' : ch;
        out.push(charNode(value, 'operator', start, this.pos));
        continue;
      }
      if (ch === ',' || ch === ';') {
        const start = this.pos;
        this.pos++;
        out.push(charNode(ch, 'punctuation', start, this.pos));
        continue;
      }
      const before = this.pos;
      const term = this.parseMultiplicative(stopChars, opts);
      if (term.length) { out.push(...term); continue; }
      if (this.pos === before) {
        const start = this.pos;
        const cp = this.src.codePointAt(this.pos);
        const s = cp != null ? String.fromCodePoint(cp) : ch;
        this.pos += s.length;
        this.err(`Unexpected “${s}”`, start, this.pos);
        out.push(charNode(s, 'symbol', start, this.pos));
      }
    }
    return out;
  }

  isFactorStart() {
    if (this.eof()) return false;
    const ch = this.peek();
    if (isDigitChar(ch) || isLetterChar(ch)) return true;
    if (ch === '.' && isDigitChar(this.peek(1))) return true;
    if (ch === '(' || ch === '[' || ch === '{') return true;
    if (ch === '\\' || ch === '√' || ch === '∛' || ch === '∜') return true;
    if (ch === '∫' || ch === '∑' || ch === '∏' || ch === '∐' || ch === '∬' || ch === '∭' || ch === '∮') return true;
    if (ch === '|' || ch === '∞') return true;
    if (SYMBOL_CHARS.has(ch)) return true;
    if (isSupChar(ch) || isSubChar(ch)) return true;
    if (/\p{L}/u.test(ch)) return true;
    return false;
  }

  parseMultiplicative(stopChars = '', opts = {}) {
    const out = [];
    while (true) {
      this.skipWs();
      if (this.eof()) break;
      const ch = this.peek();
      if (stopChars && stopChars.includes(ch)) break;
      if (this.atCommand('right') || this.atCommand('end') || this.atCommand('middle')) break;
      if (CLOSE_CHARS.includes(ch)) break;
      if (opts.stopAtBinRel && this.isBinRelStart()) break;
      if (SIGN_CHARS.includes(ch)) {
        const prev = out[out.length - 1];
        const afterMul = prev && prev.type === 'char' && prev.value === '·';
        if (!afterMul) break;
        const factor = this.parseFactor(stopChars, opts);
        if (!factor.length) break;
        out.push(...factor);
        continue;
      }
      if (this.matchRelationAt()) break;
      if (ch === ',' || ch === ';') break;
      if (this.startsWith('**') || ch === '^' || ch === '_') {
        // A script marker with no base starts an empty-base script template.
        const factor = this.parseFactor(stopChars, opts);
        if (!factor.length) break;
        out.push(...factor);
        continue;
      }
      if (ch === '*' || ch === '×' || ch === '·' || ch === '∙') {
        const start = this.pos;
        this.pos++;
        out.push(charNode('·', 'operator', start, this.pos));
        continue;
      }
      if (ch === '/' || ch === '÷') {
        const slashStart = this.pos;
        this.pos++;
        const num = unwrapFractionOperand(out.splice(0, out.length), slashStart, slashStart);
        if (!num.nodes.length && !num.emptyParens) {
          this.err('Missing numerator before division', slashStart, slashStart + 1);
          num.range = { start: slashStart, end: slashStart };
          num.outerStart = slashStart;
        }
        const den = this.parseFractionOperand(stopChars, opts);
        if (!den.nodes.length && !den.emptyParens) this.err('Missing denominator after division', slashStart, slashStart + 1);
        const node = makeTemplate('frac', [num.nodes, den.nodes], { variant: 'bar' });
        node.src = { start: num.outerStart, end: den.outerEnd };
        node.parts = [num.range, den.range];
        out.push(node);
        continue;
      }
      if (isLetterChar(ch) && out.length) {
        const m = /^mod(?![A-Za-z0-9])/.exec(this.rest());
        if (m) {
          const start = this.pos;
          this.pos += 3;
          out.push(withSrc(A.text('mod', 'operator'), start, this.pos));
          continue;
        }
      }
      if (!this.isFactorStart()) break;
      // Guard against two adjacent numeric literals visually merging (`2 3`).
      if (out.length && /[0-9.]/.test(ch)) {
        const prev = out[out.length - 1];
        const prevIsNumber = prev && ((prev.type === 'char' && prev.role === 'number') || (prev.type === 'template' && prev.template === 'scripts' && prev.slots?.[0]?.some(n => n.role === 'number')));
        if (prevIsNumber) {
          const p = this.pos;
          out.push({ type: 'char', value: '·', role: 'operator', src: { start: p, end: p } });
        }
      }
      const before = this.pos;
      const factor = this.parseFactor(stopChars, opts);
      if (!factor.length) {
        if (this.pos === before) break;
        out.push(...factor);
        continue;
      }
      out.push(...factor);
    }
    return out;
  }

  parseFractionOperand(stopChars, opts) {
    const start = this.pos;
    this.skipWs();
    const prefix = [];
    while (!this.eof() && (this.peek() === '+' || this.peek() === '-' || this.peek() === '−')) {
      const s = this.pos;
      this.pos++;
      prefix.push(charNode(this.src[s] === '-' ? '−' : this.src[s], 'operator', s, this.pos));
      this.skipWs();
    }
    const factor = this.parseFactor(stopChars, opts);
    const nodes = [...prefix, ...factor];
    const unwrapped = unwrapFractionOperand(nodes, start, this.pos);
    return unwrapped;
  }

  parseFactor(stopChars = '', opts = {}) {
    this.skipWs();
    const prefix = [];
    while (!this.eof() && (this.peek() === '+' || this.peek() === '-' || this.peek() === '−')) {
      const s = this.pos;
      this.pos++;
      prefix.push(charNode(this.src[s] === '-' ? '−' : this.src[s], 'operator', s, this.pos));
      this.skipWs();
    }
    let host = this.parsePrimary(stopChars, opts);
    if (!host.length) {
      const scriptHere = this.startsWith('**') || this.peek() === '^' || this.peek() === '_';
      if (!scriptHere) return prefix;
    }
    const baseStart = host.length ? (host[0].src?.start ?? this.pos) : this.pos;
    let guard = 0;
    while (!this.eof() && guard++ < 200) {
      if (!opts.scriptAtom && (this.startsWith('**') || this.peek() === '^' || this.peek() === '_')) {
        const markerStart = this.pos;
        let kind = '^';
        if (this.startsWith('**')) { kind = '^'; this.pos += 2; }
        else { kind = this.peek(); this.pos += 1; }
        const arg = this.parseScriptArgument(kind);
        if (!arg.nodes.length && !arg.explicitEmpty) {
          this.err(kind === '^' ? 'Missing exponent' : 'Missing subscript', markerStart, Math.min(this.pos, markerStart + 1));
        }
        const baseRange = host.length ? rangeOfNodes(host, baseStart, markerStart) : { start: markerStart, end: markerStart };
        host = [this.mergeScripts(host, baseRange, kind, arg)];
        continue;
      }
      if (isSupChar(this.peek()) || isSubChar(this.peek())) {
        host = this.attachUnicodeScripts(host);
        continue;
      }
      const ch = this.peek();
      if (!opts.scriptAtom && (ch === "'" || ch === '′')) {
        const runStart = this.pos;
        const supNodes = [];
        while (!this.eof() && (this.peek() === "'" || this.peek() === '′')) {
          const s = this.pos;
          this.pos += 1;
          supNodes.push(charNode('′', 'symbol', s, this.pos));
        }
        const arg = { nodes: supNodes, range: { start: runStart, end: this.pos }, outerStart: runStart, outerEnd: this.pos };
        const baseRange = host.length ? rangeOfNodes(host, baseStart, runStart) : { start: runStart, end: runStart };
        host = [this.mergeScripts(host, baseRange, '^', arg)];
        continue;
      }
      if (ch === '!' || ch === '%' || ch === '°') {
        const s = this.pos;
        this.pos++;
        host = [...host, charNode(ch, 'operator', s, this.pos)];
        continue;
      }
      break;
    }
    return [...prefix, ...host];
  }

  attachUnicodeScripts(host) {
    const sup = isSupChar(this.peek());
    const runStart = this.pos;
    const nodes = [];
    if (sup) {
      while (!this.eof() && isSupChar(this.peek())) {
        const s = this.pos;
        const ch = this.src[s];
        this.pos += 1;
        nodes.push(charNode(SUP_MAP[ch], /[0-9]/.test(SUP_MAP[ch]) ? 'number' : 'operator', s, this.pos));
      }
    } else {
      while (!this.eof() && isSubChar(this.peek())) {
        const s = this.pos;
        const ch = this.src[s];
        this.pos += 1;
        nodes.push(charNode(SUB_MAP[ch], /[0-9]/.test(SUB_MAP[ch]) ? 'number' : 'operator', s, this.pos));
      }
    }
    const range = { start: runStart, end: this.pos };
    if (!host.length) return nodes;
    const baseRange = rangeOfNodes(host, runStart, runStart);
    const arg = { nodes, range, outerStart: runStart, outerEnd: this.pos };
    return [this.mergeScripts(host, baseRange, sup ? '^' : '_', arg)];
  }

  mergeScripts(host, baseRange, kind, arg) {
    const slotIndex = kind === '^' ? 2 : 1;
    let srcStart = baseRange.start;
    let slotBase = baseRange;
    // A single parenthesised atom used as a base loses its redundant
    // parentheses: (x)^2 displays as x^2, ()^() as an empty-base template.
    if (host.length === 1) {
      const f = unwrapFenceNode(host[0]);
      const simpleInner = f && (f.nodes.length === 0 || (f.nodes.length === 1 && (f.nodes[0].type === 'char' || f.nodes[0].type === 'text')));
      if (simpleInner) {
        host = f.nodes;
        slotBase = f.range;
        srcStart = f.outerStart;
      }
    }
    const last = host.length === 1 ? host[0] : null;
    if (last && last.type === 'template' && last.template === 'scripts' && !last.props?.tensor) {
      const existing = last.slots[slotIndex] || [];
      last.parts = last.parts || [slotBase, null, null];
      if (existing.length && arg.nodes.length) {
        // Repeated marker of the same kind nests to the right: x^2^3 = x^(2^3).
        const inner = makeTemplate('scripts', [[], [], []], { hasSub: false, hasSup: false });
        inner.slots[slotIndex] = arg.nodes;
        inner.parts = [null, null, null];
        inner.parts[slotIndex] = arg.range;
        inner.props[kind === '^' ? 'hasSup' : 'hasSub'] = true;
        inner.slots[0] = existing;
        inner.parts[0] = rangeOfNodes(existing, srcStart, srcStart);
        inner.src = { start: inner.parts[0].start, end: arg.outerEnd ?? arg.range.end };
        last.slots[slotIndex] = [inner];
        last.parts[slotIndex] = { start: inner.src.start, end: inner.src.end };
      } else {
        last.slots[slotIndex] = arg.nodes;
        last.parts[slotIndex] = arg.range;
      }
      if (!Array.isArray(last.scriptOrder)) last.scriptOrder = [];
      const key = kind === '^' ? 'sup' : 'sub';
      if (!last.scriptOrder.includes(key)) last.scriptOrder.push(key);
      if (kind === '^') last.props.hasSup = true;
      else last.props.hasSub = true;
      last.src = { start: last.src?.start ?? srcStart, end: arg.outerEnd ?? arg.range.end };
      return last;
    }
    const slots = [host, kind === '_' ? arg.nodes : [], kind === '^' ? arg.nodes : []];
    const node = makeTemplate('scripts', slots, {
      hasSub: kind === '_',
      hasSup: kind === '^',
    });
    node.src = { start: srcStart, end: arg.outerEnd ?? arg.range.end };
    node.parts = [
      slotBase,
      kind === '_' ? arg.range : null,
      kind === '^' ? arg.range : null,
    ];
    node.scriptOrder = [kind === '^' ? 'sup' : 'sub'];
    return node;
  }

  parseScriptArgument(kind = '^') {
    this.skipWs();
    const start = this.pos;
    if (this.eof()) {
      return { nodes: [], range: { start, end: start }, outerStart: start, outerEnd: start };
    }
    const ch = this.peek();
    if (ch === '{') {
      this.pos++;
      const innerStart = this.pos;
      const nodes = this.parseSequence('}', {});
      const innerEnd = this.pos;
      if (this.peek() === '}') this.pos++;
      else this.err('Missing closing brace', start, this.pos);
      const range = nodes.length ? rangeOfNodes(nodes, innerStart, innerEnd) : { start: innerStart, end: innerStart };
      return { nodes, range, outerStart: start, outerEnd: this.pos, explicitEmpty: nodes.length === 0 };
    }
    if (ch === '(') {
      const openStart = this.pos;
      this.pos++;
      const innerStart = this.pos;
      const nodes = this.parseSequence(')', {});
      const innerEnd = this.pos;
      if (this.peek() === ')') this.pos++;
      else this.err('Missing closing parenthesis', openStart, this.pos);
      const range = nodes.length ? rangeOfNodes(nodes, innerStart, innerEnd) : { start: innerStart, end: innerStart };
      return { nodes, range, outerStart: openStart, outerEnd: this.pos, explicitEmpty: nodes.length === 0 };
    }
    const nodes = this.parseFactor('', { scriptAtom: true });
    const range = rangeOfNodes(nodes, start, this.pos);
    return { nodes, range, outerStart: start, outerEnd: range.end };
  }

  // ---- primaries ---------------------------------------------------------
  parsePrimary(stopChars = '', opts = {}) {
    this.skipWs();
    if (this.eof()) return [];
    const ch = this.peek();
    if (stopChars && stopChars.includes(ch)) return [];
    if (ch === '\\') {
      const out = [];
      this.parseLatexCommandInto(out, stopChars, opts);
      return out;
    }
    if (this.startsWith('[[')) return [this.parseBracketMatrix()];
    if (isDigitChar(ch) || (ch === '.' && isDigitChar(this.peek(1)))) return this.parseNumber();
    if (isLetterChar(ch)) return this.parseIdentifier(stopChars, opts);
    if (ch === '(' || ch === '[' || ch === '{') return [this.parseGroup()];
    if (ch === '√' || ch === '∛' || ch === '∜') return [this.parseRadical()];
    if (BIG_OP_CHARS[ch]) return [this.parseUnicodeBigOp()];
    if (ch === '∞') { const s = this.pos; this.pos++; return [charNode('∞', 'symbol', s, this.pos)]; }
    if (ch === '|') { const s = this.pos; this.pos++; return [charNode('|', 'symbol', s, this.pos)]; }
    if (SYMBOL_CHARS.has(ch)) { const s = this.pos; this.pos++; return [charNode(ch, 'symbol', s, this.pos)]; }
    if (/\p{L}/u.test(ch)) {
      const s = this.pos;
      const cp = this.src.codePointAt(this.pos);
      const str = String.fromCodePoint(cp);
      this.pos += str.length;
      return [charNode(str, 'variable', s, this.pos)];
    }
    return [];
  }

  parseNumber() {
    const start = this.pos;
    const rest = this.rest();
    const m = /^0[xX][0-9a-fA-F]+/.exec(rest)
      || /^0[bB][01]+/.exec(rest)
      || /^0[oO][0-7]+/.exec(rest)
      || /^(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?/.exec(rest);
    if (!m) return [];
    const raw = m[0];
    this.pos = start + raw.length;
    const nodes = [];
    for (let i = 0; i < raw.length; i++) {
      nodes.push(charNode(raw[i], 'number', start + i, start + i + 1));
    }
    return nodes;
  }

  parseIdentifier(stopChars, opts) {
    const start = this.pos;
    const rest = this.rest();
    const m = /^[A-Za-z]+/.exec(rest);
    if (!m) return [];
    let word = m[0];
    if (word === 'log' || word === 'lg' || word === 'ln') {
      const dm = /^(10|2)(?![0-9])/.exec(rest.slice(word.length));
      if (dm) word += dm[1];
    }
    const exactGreek = GREEK[word];
    if (exactGreek) {
      this.pos = start + word.length;
      return [charNode(exactGreek, 'symbol', start, this.pos)];
    }
    const exactConst = CONSTANTS[word];
    if (exactConst) {
      this.pos = start + word.length;
      return [charNode(exactConst, 'symbol', start, this.pos)];
    }
    if (FUNCTIONS.has(word)) {
      this.pos = start + word.length;
      return this.buildFunctionCall(word, start, stopChars, opts);
    }
    const prefix = FUNCTION_PREFIXES.find(name => name.length < word.length && word.startsWith(name));
    if (prefix) {
      this.pos = start + prefix.length;
      return this.buildFunctionCall(prefix, start, stopChars, opts);
    }
    this.pos = start + word.length;
    if (word.length === 1) return [charNode(word, 'variable', start, this.pos)];
    if (word === 'ans' || word === 'Ans' || word === 'ANS') return [withSrc(A.text(word, 'variable'), start, this.pos)];
    const chars = [];
    for (let i = 0; i < word.length; i++) chars.push(charNode(word[i], 'variable', start + i, start + i + 1));
    return chars;
  }

  buildFunctionCall(name, start, stopChars, opts) {
    const afterName = this.pos;
    this.skipWs();
    if (this.peek() !== '(') {
      this.pos = afterName;
      return [withSrc(A.text(name, 'function'), start, afterName)];
    }
    const special = ['frac', 'binom', 'pow', 'nthroot', 'root', 'cbrt', 'sqrt', 'abs', 'floor', 'ceil'];
    if (!special.includes(name)) {
      const fence = this.parseGroup();
      return [withSrc(A.text(name, 'function'), start, afterName), fence];
    }
    const args = this.parseCallArgs();
    const a = args.args[0] || { nodes: [], range: { start: args.openStart + 1, end: args.openStart + 1 } };
    const b = args.args[1] || { nodes: [], range: { start: args.closeEnd, end: args.closeEnd } };
    const make = (node) => {
      node.src = { start, end: args.closeEnd };
      return node;
    };
    if (name === 'sqrt') {
      const node = makeTemplate('root', [a.nodes], { index: false });
      node.parts = [a.range];
      return [make(node)];
    }
    if (name === 'cbrt') {
      const fixed = charNode('3', 'number', a.range.start, a.range.start);
      const node = makeTemplate('root', [a.nodes, [fixed]], { index: true });
      node.parts = [a.range, null];
      return [make(node)];
    }
    if (name === 'nthroot' || name === 'root') {
      if (args.args.length >= 2) {
        const node = makeTemplate('root', [b.nodes, a.nodes], { index: true });
        node.parts = [b.range, a.range];
        return [make(node)];
      }
      const node = makeTemplate('root', [a.nodes], { index: false });
      node.parts = [a.range];
      return [make(node)];
    }
    if (name === 'frac') {
      const node = makeTemplate('frac', [a.nodes, b.nodes], { variant: 'bar' });
      node.parts = [a.range, b.range];
      if (args.args.length < 2) this.err('frac() needs two arguments', start, args.closeEnd);
      return [make(node)];
    }
    if (name === 'binom') {
      const node = makeTemplate('binom', [a.nodes, b.nodes], {});
      node.parts = [a.range, b.range];
      return [make(node)];
    }
    if (name === 'pow') {
      const node = makeTemplate('scripts', [a.nodes, [], b.nodes], { hasSub: false, hasSup: true });
      node.parts = [a.range, null, b.range];
      return [make(node)];
    }
    if (name === 'abs') {
      const node = makeTemplate('fence', [a.nodes], { left: '|', right: '|' });
      node.parts = [a.range];
      return [make(node)];
    }
    if (name === 'floor' || name === 'ceil') {
      const node = makeTemplate('fence', [a.nodes], name === 'floor' ? { left: '⌊', right: '⌋' } : { left: '⌈', right: '⌉' });
      node.parts = [a.range];
      return [make(node)];
    }
    return [withSrc(A.text(name, 'function'), start, afterName)];
  }

  parseCallArgs() {
    const openStart = this.pos;
    this.pos += 1; // (
    const args = [];
    let argStart = this.pos;
    let guard = 0;
    while (guard++ < 200) {
      this.skipWs();
      if (this.peek() === ',' || this.peek() === ')') {
        const at = this.pos;
        args.push({ nodes: [], range: { start: at, end: at } });
      } else if (this.eof()) {
        this.err('Missing closing parenthesis', openStart, this.pos);
        const at = this.pos;
        args.push({ nodes: [], range: { start: at, end: at } });
        break;
      } else {
        const nodes = this.parseSequence(',)', {});
        const range = rangeOfNodes(nodes, argStart, this.pos);
        args.push({ nodes, range });
      }
      this.skipWs();
      if (this.peek() === ',') { this.pos++; continue; }
      if (this.peek() === ')') { this.pos++; return { args, openStart, closeEnd: this.pos }; }
      if (this.eof()) { this.err('Missing closing parenthesis', openStart, this.pos); break; }
      // parseSequence only stops at , ) or EOF, so this is unreachable in normal flow.
      const s = this.pos;
      this.pos++;
      this.err(`Unexpected “${this.src[s]}” in argument list`, s, this.pos);
    }
    return { args, openStart, closeEnd: this.pos };
  }

  parseGroup() {
    const openStart = this.pos;
    const open = this.peek();
    this.pos++;
    const close = open === '(' ? ')' : open === '[' ? ']' : '}';
    const nodes = this.parseSequence(close, {});
    this.skipWs();
    let closeEnd = this.pos;
    if (this.peek() === close) { this.pos++; closeEnd = this.pos; }
    else this.err(`Missing closing “${close}”`, openStart, openStart + 1);
    const innerRange = nodes.length
      ? rangeOfNodes(nodes, openStart + 1, this.pos)
      : { start: openStart + 1, end: openStart + 1 };
    const node = makeTemplate('fence', [nodes], { left: open, right: close });
    node.src = { start: openStart, end: closeEnd };
    node.parts = [innerRange];
    return node;
  }

  parseRadical() {
    const start = this.pos;
    const sym = this.peek();
    this.pos++;
    let indexNodes = null;
    let indexRange = null;
    if (sym === '√' && this.peek() === '[') {
      const bracketStart = this.pos;
      this.pos++;
      indexNodes = this.parseSequence(']', {});
      if (this.peek() === ']') this.pos++;
      else this.err('Missing closing “]”', bracketStart, this.pos);
      indexRange = indexNodes.length ? rangeOfNodes(indexNodes, bracketStart + 1, this.pos) : { start: bracketStart + 1, end: bracketStart + 1 };
    } else if (sym === '∛') {
      const fixed = charNode('3', 'number', start, start);
      indexNodes = [fixed];
    } else if (sym === '∜') {
      const fixed = charNode('4', 'number', start, start);
      indexNodes = [fixed];
    }
    this.skipWs();
    const radStart = this.pos;
    let radNodes = [];
    if (!this.eof() && this.isFactorStart()) {
      if (this.peek() === '(') {
        const g = this.parseGroup();
        radNodes = g.slots?.[0] || [];
        const r = g.parts?.[0] || { start: radStart + 1, end: radStart + 1 };
        const node = makeTemplate('root', [radNodes, ...(indexNodes ? [indexNodes] : [])], { index: !!indexNodes });
        node.src = { start, end: g.src.end };
        node.parts = indexNodes ? [r, indexRange] : [r];
        return node;
      }
      radNodes = this.parsePrimary('', {});
    }
    if (!radNodes.length) this.err('Missing radicand', start, this.pos);
    const radRange = radNodes.length ? rangeOfNodes(radNodes, radStart, this.pos) : { start: this.pos, end: this.pos };
    const node = makeTemplate('root', [radNodes, ...(indexNodes ? [indexNodes] : [])], { index: !!indexNodes });
    node.src = { start, end: radRange.end };
    node.parts = indexNodes ? [radRange, indexRange] : [radRange];
    return node;
  }

  parseBracketMatrix() {
    const start = this.pos;
    this.pos += 1; // outer [
    const rows = [];
    const rangesRows = [];
    let guard = 0;
    let closed = false;
    while (!this.eof() && guard++ < 400) {
      this.skipWs();
      if (this.peek() === ']') { this.pos++; closed = true; break; }
      if (this.peek() !== '[') {
        this.err('Expected “[” to open a matrix row', this.pos);
        break;
      }
      this.pos++; // row [
      const cells = [];
      const ranges = [];
      let rowGuard = 0;
      while (!this.eof() && rowGuard++ < 400) {
        this.skipWs();
        const cellStart = this.pos;
        const nodes = this.parseSequence(',;]', {});
        const range = nodes.length ? rangeOfNodes(nodes, cellStart, this.pos) : { start: cellStart, end: cellStart };
        cells.push(nodes);
        ranges.push(range);
        this.skipWs();
        const ch = this.peek();
        if (ch === ',' || ch === ';') { this.pos++; continue; }
        if (ch === ']') { this.pos++; break; }
        if (this.eof()) { this.err('Missing closing “]” for matrix', start, this.pos); break; }
        break;
      }
      rows.push(cells);
      rangesRows.push(ranges);
      this.skipWs();
      if (this.peek() === ',') { this.pos++; continue; }
      if (this.peek() === ']') { this.pos++; closed = true; break; }
      if (this.eof()) { this.err('Missing closing “]” for matrix', start, this.pos); break; }
    }
    if (!closed) this.err('Missing closing “]” for matrix', start, this.pos);
    if (!rows.length) { rows.push([[]]); rangesRows.push([{ start, end: start }]); }
    const nCols = Math.max(1, ...rows.map(r => r.length));
    const grid = rows.map((row, r) => Array.from({ length: nCols }, (_, c) => {
      if (row[c]) return row[c];
      const end = rangesRows[r]?.[rangesRows[r].length - 1]?.end ?? start;
      rangesRows[r][c] = { start: end, end };
      return [];
    }));
    const node = makeMatrix(grid, { fence: 'bracket', align: 'c' });
    node.src = { start, end: this.pos };
    node.cellRanges = rangesRows.map((row, r) => Array.from({ length: nCols }, (_, c) => row[c] || { start, end: start }));
    return node;
  }

  // ---- LaTeX commands ---------------------------------------------------
  readCommandName() {
    let i = this.pos;
    if (i >= this.limit) { this.pos = i; return ''; }
    if (isLetterChar(this.src[i])) {
      let j = i;
      while (j < this.limit && isLetterChar(this.src[j])) j++;
      const name = this.src.slice(i, j);
      this.pos = j;
      return name;
    }
    const ch = this.src[i];
    this.pos = i + 1;
    return ch;
  }

  readRawGroup() {
    this.skipWs();
    if (this.eof()) return '';
    if (this.peek() !== '{') {
      const s = this.pos;
      this.pos++;
      return this.src[s];
    }
    const start = this.pos;
    this.pos++;
    let depth = 1;
    let out = '';
    while (!this.eof()) {
      const ch = this.peek();
      if (ch === '\\' && this.pos + 1 < this.limit) {
        out += ch + this.src[this.pos + 1];
        this.pos += 2;
        continue;
      }
      if (ch === '{') { depth++; out += ch; this.pos++; continue; }
      if (ch === '}') {
        depth--;
        this.pos++;
        if (depth === 0) return out;
        out += ch;
        continue;
      }
      out += ch;
      this.pos++;
    }
    this.err('Missing closing brace', start, this.pos);
    return out;
  }

  readDelimiter() {
    this.skipWs();
    if (this.eof()) return '';
    if (this.peek() === '\\') {
      this.pos++;
      const name = this.readCommandName();
      const map = { '{': '{', '}': '}', lbrace: '{', rbrace: '}', '|': '‖', Vert: '‖', vert: '|', langle: '⟨', rangle: '⟩', lfloor: '⌊', rfloor: '⌋', lceil: '⌈', rceil: '⌉', backslash: '\\' };
      if (name in map) return map[name];
      if (LATEX_COMMANDS[name]) return LATEX_COMMANDS[name];
      return '';
    }
    const ch = this.peek();
    this.pos++;
    return ch === '.' ? '' : ch;
  }

  parseLatexArg() {
    this.skipWs();
    const start = this.pos;
    if (this.eof()) {
      const at = this.pos;
      return { nodes: [], range: { start: at, end: at }, start, end: at };
    }
    if (this.peek() === '{') {
      this.pos++;
      const innerStart = this.pos;
      const nodes = this.parseSequence('}', {});
      const innerEnd = this.pos;
      if (this.peek() === '}') this.pos++;
      else this.err('Missing closing brace', start, this.pos);
      const range = nodes.length ? rangeOfNodes(nodes, innerStart, innerEnd) : { start: innerStart, end: innerStart };
      return { nodes, range, start, end: this.pos };
    }
    const nodes = this.parseSingleToken();
    const range = rangeOfNodes(nodes, start, this.pos);
    return { nodes, range, start, end: this.pos };
  }

  parseOptionalArg() {
    this.skipWs();
    if (this.peek() !== '[') return null;
    const start = this.pos;
    this.pos++;
    const innerStart = this.pos;
    const nodes = this.parseSequence(']', {});
    const innerEnd = this.pos;
    if (this.peek() === ']') this.pos++;
    else this.err('Missing closing “]”', start, this.pos);
    const range = nodes.length ? rangeOfNodes(nodes, innerStart, innerEnd) : { start: innerStart, end: innerStart };
    return { nodes, range, start, end: this.pos };
  }

  parseSingleToken() {
    this.skipWs();
    const start = this.pos;
    if (this.eof()) return [];
    const ch = this.peek();
    if (ch === '\\') {
      const out = [];
      this.parseLatexCommandInto(out, '', {});
      return out;
    }
    if (isDigitChar(ch)) return this.parseNumber().slice(0, 1);
    if (isLetterChar(ch)) {
      this.pos++;
      return [charNode(ch, 'variable', start, this.pos)];
    }
    if (ch === '{' || ch === '(' || ch === '[') return [this.parseGroup()];
    const cp = this.src.codePointAt(this.pos);
    const s = String.fromCodePoint(cp);
    this.pos += s.length;
    return [charNode(s, 'symbol', start, this.pos)];
  }

  parseLatexCommandInto(out, stopChars, opts) {
    const start = this.pos;
    this.pos++; // backslash
    const name = this.readCommandName();
    if (!name) {
      this.err('Stray backslash', start, this.pos);
      out.push(charNode('\\', 'symbol', start, this.pos));
      return;
    }
    // Spacing commands
    if (name in SPACE_COMMANDS) {
      const kind = SPACE_COMMANDS[name];
      if (kind === 'qquad') {
        out.push(withSrc(A.space('quad'), start, this.pos));
        out.push(withSrc(A.space('quad'), start, this.pos));
      } else if (kind === 'custom') {
        out.push(withSrc(A.space('custom', 0.25), start, this.pos));
      } else {
        out.push(withSrc(A.space(kind), start, this.pos));
      }
      return;
    }
    // Escaped literals
    const literal = { '{': ['{', 'open'], '}': ['}', 'close'], '%': ['%', 'operator'], '$': ['$', 'symbol'], '#': ['#', 'symbol'], '&': ['&', 'punctuation'], '_': ['_', 'symbol'], '|': ['‖', 'symbol'] };
    if (name in literal) {
      const [ch, role] = literal[name];
      out.push(charNode(ch, role, start, this.pos));
      return;
    }
    // Fractions and binomials
    if (['frac', 'dfrac', 'tfrac', 'cfrac', 'slashfrac', 'bevelfrac', 'piecefrac', 'continuedfrac', 'binom', 'dbinom', 'tbinom'].includes(name)) {
      const variant = name.includes('slash') ? 'slash' : name.includes('bevel') ? 'beveled' : name.includes('piece') || name === 'tfrac' ? 'piece' : 'bar';
      const a = this.parseLatexArg();
      const b = this.parseLatexArg();
      if (!a.nodes.length) this.err('Missing numerator', start, a.end);
      if (!b.nodes.length) this.err('Missing denominator', a.end, b.end);
      const isBinom = name === 'binom' || name === 'dbinom' || name === 'tbinom';
      const node = isBinom
        ? makeTemplate('binom', [a.nodes, b.nodes], {})
        : makeTemplate('frac', [a.nodes, b.nodes], { variant, ...(name === 'cfrac' || name === 'continuedfrac' ? { continued: true } : {}) });
      node.src = { start, end: b.end };
      node.parts = [a.range, b.range];
      out.push(node);
      return;
    }
    if (name === 'sqrt') {
      const index = this.parseOptionalArg();
      const rad = this.parseLatexArg();
      if (!rad.nodes.length) this.err('Missing radicand', start, rad.end);
      const node = index
        ? makeTemplate('root', [rad.nodes, index.nodes], { index: true })
        : makeTemplate('root', [rad.nodes], { index: false });
      node.src = { start, end: rad.end };
      node.parts = index ? [rad.range, index.range] : [rad.range];
      out.push(node);
      return;
    }
    if (name === 'left') {
      const left = this.readDelimiter();
      const segments = [];
      const ranges = [];
      let segStart = this.pos;
      let nodes = this.parseSequence('', {});
      segments.push(nodes);
      ranges.push(rangeOfNodes(nodes, segStart, this.pos));
      let middle = null;
      let guard = 0;
      while (this.atCommand('middle') && guard++ < 50) {
        this.pos += 7;
        const m = this.readDelimiter();
        if (middle == null) middle = m; else middle += m;
        segStart = this.pos;
        nodes = this.parseSequence('', {});
        segments.push(nodes);
        ranges.push(rangeOfNodes(nodes, segStart, this.pos));
      }
      let right = '';
      if (this.atCommand('right')) {
        this.pos += 6;
        right = this.readDelimiter();
      } else {
        this.err('Missing \\right for \\left', start, this.pos);
      }
      const node = makeTemplate('fence', segments, {
        left: left === '.' ? '' : left,
        right: right === '.' ? '' : right,
        ...(segments.length > 1 ? { middle: middle || '|' } : {}),
      });
      node.src = { start, end: this.pos };
      node.parts = ranges;
      out.push(node);
      return;
    }
    if (name === 'begin') {
      this.parseEnvironment(start, out);
      return;
    }
    if (name === 'end') {
      this.readRawGroup();
      this.err('Unexpected \\end', start, this.pos);
      return;
    }
    if (name in BIG_OPS) {
      const [op, integral] = BIG_OPS[name];
      out.push(this.parseNary(start, op, integral, stopChars, opts, false));
      return;
    }
    if (LIMIT_FUNCTIONS.has(name)) {
      out.push(this.parseNary(start, name, false, stopChars, opts, true, 'abovebelow'));
      return;
    }
    if (LATEX_FUNCTIONS.has(name)) {
      out.push(withSrc(A.text(name, 'function'), start, this.pos));
      return;
    }
    if (name === 'operatorname' || name === 'operatorname*') {
      if (name.endsWith('*')) this.pos++;
      const raw = this.readRawGroup();
      out.push(withSrc(A.text(raw, 'function'), start, this.pos));
      return;
    }
    if (TEXT_COMMANDS.has(name)) {
      const raw = this.readRawGroup();
      let role = 'text';
      if (name === 'textbf') role = 'vector';
      if (name === 'texttt') role = 'mono';
      out.push(withSrc(A.text(raw, role), start, this.pos));
      return;
    }
    if (['ce', 'pu', 'chemfig', 'orbital'].includes(name)) {
      const raw = this.readRawGroup();
      const chunk = this.src.slice(start, this.pos);
      this.pushOpaqueLatex(chunk, start, this.pos, out);
      return;
    }
    if (name in LATEX_COMMANDS) {
      const value = LATEX_COMMANDS[name];
      if (value === '\u2003') out.push(withSrc(A.space('quad'), start, this.pos));
      else if (value === '\u2009') out.push(withSrc(A.space('thin'), start, this.pos));
      else out.push(charNode(value, undefined, start, this.pos));
      return;
    }
    // Unknown or decorative command: hand the whole command chunk to the core
    // LaTeX parser and treat the result as one opaque atom for caret purposes.
    const savedPos = this.pos;
    let guard = 0;
    while (guard++ < 20) {
      const probe = this.pos;
      this.skipWs();
      if (this.peek() === '{' || this.peek() === '[') {
        this.consumeBalancedGroup();
        continue;
      }
      this.pos = probe;
      break;
    }
    if (this.pos === savedPos) { /* leave as is */ }
    const chunk = this.src.slice(start, this.pos);
    this.pushOpaqueLatex(chunk, start, this.pos, out);
  }

  consumeBalancedGroup() {
    const open = this.peek();
    const close = open === '{' ? '}' : ']';
    const start = this.pos;
    this.pos++;
    let depth = 1;
    while (!this.eof()) {
      const ch = this.peek();
      if (ch === '\\' && this.pos + 1 < this.limit) { this.pos += 2; continue; }
      if (ch === open) { depth++; this.pos++; continue; }
      if (ch === close) {
        depth--;
        this.pos++;
        if (depth === 0) return;
        continue;
      }
      this.pos++;
    }
    this.err(`Missing closing “${close}”`, start, this.pos);
  }

  pushOpaqueLatex(chunk, start, end, out) {
    let parsed;
    try {
      parsed = parseLatex(chunk);
    } catch (e) {
      this.err(`Could not parse LaTeX: ${e.message}`, start, end);
      return;
    }
    for (const w of parsed.warnings || []) this.warn(w, start);
    const nodes = parsed.doc?.children || [];
    if (!nodes.length) {
      const raw = chunk.replace(/^\\[A-Za-z]+/, '').replace(/[{}]/g, '').trim();
      if (raw) out.push(charNode(raw, 'text', start, end));
      return;
    }
    const open = chunk.indexOf('{');
    const close = chunk.lastIndexOf('}');
    const inner = open >= 0 && close > open ? { start: start + open + 1, end: start + close } : { start, end };
    for (const n of nodes) {
      n.src = { start, end };
      n.opaque = true;
      if (n.type === 'template' && (n.template === 'chem-formula' || n.template === 'chem-equation')) {
        n.parts = [inner];
      }
      out.push(n);
    }
  }

  parseNary(start, op, integral, stopChars, opts, operatorText = false, limitsOpt = null) {
    let sub = null;
    let sup = null;
    let limits = limitsOpt || 'auto';
    let guard = 0;
    while (!this.eof() && guard++ < 20) {
      const probe = this.pos;
      this.skipWs();
      if (this.atCommand('limits')) { this.pos += 7; limits = 'abovebelow'; continue; }
      if (this.atCommand('nolimits')) { this.pos += 9; limits = 'scripts'; continue; }
      if (this.peek() === '_' && !sub) {
        this.pos++;
        sub = this.parseScriptArgument('_');
        continue;
      }
      if (this.peek() === '^' && !sup) {
        this.pos++;
        sup = this.parseScriptArgument('^');
        continue;
      }
      this.pos = probe;
      break;
    }
    this.skipWs();
    const bodyStart = this.pos;
    const body = this.parseSequence(stopChars, { ...opts, stopAtBinRel: true });
    const bodyRange = body.length ? rangeOfNodes(body, bodyStart, this.pos) : { start: bodyStart, end: bodyStart };
    const node = makeTemplate('nary', [body, sub ? sub.nodes : [], sup ? sup.nodes : [], [], []], {
      op,
      limits,
      ...(integral ? { integral: true } : {}),
      ...(operatorText ? { operatorText: true } : {}),
    });
    node.src = { start, end: this.pos };
    node.parts = [bodyRange, sub ? sub.range : null, sup ? sup.range : null, null, null];
    return node;
  }

  parseUnicodeBigOp() {
    const start = this.pos;
    const ch = this.peek();
    this.pos++;
    const [op, integral] = BIG_OP_CHARS[ch];
    return this.parseNary(start, op, integral, '', {}, false);
  }

  parseRangeNodes(range) {
    const savedPos = this.pos;
    const savedLimit = this.limit;
    this.pos = range.start;
    this.limit = range.end;
    const nodes = this.parseSequence('', {});
    this.pos = savedPos;
    this.limit = savedLimit;
    return nodes;
  }

  parseEnvironment(start, out) {
    const envRaw = this.readRawGroup();
    const env = envRaw.trim();
    let colSpec = null;
    if (env === 'array') {
      this.skipWs();
      if (this.peek() === '{') colSpec = this.readRawGroup();
    } else if (env === 'alignat' || env === 'alignedat') {
      this.skipWs();
      if (this.peek() === '{') this.readRawGroup();
    }
    const contentStart = this.pos;
    let i = this.pos;
    let braceDepth = 0;
    const envStack = [env];
    const rows = [];
    let row = [];
    let cellStart = i;
    const pushCell = (s, e) => {
      const r = trimRange(this.src, s, e);
      row.push(r);
    };
    let endStart = -1;
    while (i < this.limit) {
      const ch = this.src[i];
      if (ch === '\\') {
        if (this.src.startsWith('\\begin{', i)) {
          const close = this.src.indexOf('}', i + 7);
          envStack.push(close >= 0 ? this.src.slice(i + 7, close).trim() : '');
          i = close >= 0 ? close + 1 : this.limit;
          continue;
        }
        if (this.src.startsWith('\\end{', i)) {
          const close = this.src.indexOf('}', i + 5);
          const nm = close >= 0 ? this.src.slice(i + 5, close).trim() : '';
          if (envStack.length === 1 && nm === env) { endStart = i; break; }
          if (envStack.length > 1) envStack.pop();
          i = close >= 0 ? close + 1 : this.limit;
          continue;
        }
        if (envStack.length === 1 && braceDepth === 0) {
          if (this.src[i + 1] === '\\') {
            pushCell(cellStart, i);
            rows.push(row);
            row = [];
            i += 2;
            if (this.src[i] === '*') i++;
            if (this.src[i] === '[') {
              const close = this.src.indexOf(']', i);
              i = close >= 0 ? close + 1 : this.limit;
            }
            cellStart = i;
            continue;
          }
          if (this.src.startsWith('\\cr', i) && !/[A-Za-z]/.test(this.src[i + 3] || '')) {
            pushCell(cellStart, i);
            rows.push(row);
            row = [];
            i += 3;
            cellStart = i;
            continue;
          }
        }
        if (i + 1 < this.limit) {
          if (isLetterChar(this.src[i + 1])) {
            let j = i + 1;
            while (j < this.limit && isLetterChar(this.src[j])) j++;
            i = j;
            continue;
          }
          i += 2;
          continue;
        }
        i++;
        continue;
      }
      if (ch === '{') { braceDepth++; i++; continue; }
      if (ch === '}') { braceDepth = Math.max(0, braceDepth - 1); i++; continue; }
      if (envStack.length === 1 && braceDepth === 0 && ch === '&') {
        pushCell(cellStart, i);
        cellStart = i + 1;
        i++;
        continue;
      }
      i++;
    }
    if (endStart < 0) {
      this.err(`Missing \\end{${env}}`, start, this.pos);
      endStart = this.limit;
    }
    pushCell(cellStart, endStart);
    rows.push(row);
    while (rows.length > 1 && rows[rows.length - 1].every(r => r.start === r.end)) rows.pop();
    this.pos = endStart;
    if (this.atCommand('end')) {
      this.pos += 4;
      this.readRawGroup();
    }
    const envEnd = this.pos;

    const parseGrid = () => {
      const maxCols = Math.max(1, ...rows.map(r => r.length));
      const parsed = rows.map(r => Array.from({ length: maxCols }, (_, c) => this.parseRangeNodes(r[c] || { start: endStart, end: endStart })));
      const ranges = rows.map(r => Array.from({ length: maxCols }, (_, c) => r[c] || { start: endStart, end: endStart }));
      return { parsed, ranges, maxCols };
    };

    if (env === 'array') {
      const { parsed, ranges, maxCols } = parseGrid();
      const colAligns = [];
      const colLines = [];
      if (colSpec) {
        let colIdx = 0;
        for (const ch of colSpec.replace(/\s/g, '')) {
          if (ch === '|') colLines.push({ after: Math.max(0, colIdx - 1), style: 'solid' });
          else if ('lcr'.includes(ch)) { colAligns.push(ch); colIdx++; }
        }
      }
      const node = makeMatrix(parsed, {
        fence: null,
        align: colAligns[0] || 'c',
        ...(colAligns.length ? { colAligns } : {}),
        ...(colLines.length ? { colLines } : {}),
      });
      node.src = { start, end: envEnd };
      node.cellRanges = ranges;
      out.push(node);
      return;
    }
    if (env in MATRIX_ENVS) {
      const cfg = MATRIX_ENVS[env];
      const { parsed, ranges, maxCols } = parseGrid();
      const node = makeMatrix(parsed, { fence: cfg.fence, align: cfg.align, ...(cfg.small ? { small: true } : {}) });
      node.src = { start, end: envEnd };
      node.cellRanges = ranges;
      out.push(node);
      return;
    }
    if (CASES_ENVS.has(env)) {
      const { parsed, ranges, maxCols } = parseGrid();
      const node = makeMatrix(parsed, {
        fence: env === 'rcases' ? 'braceRight' : 'braceLeft',
        align: 'l',
        colAligns: Array.from({ length: maxCols }, () => 'l'),
        env: 'cases',
        colGap: 0.85,
      });
      node.src = { start, end: envEnd };
      node.cellRanges = ranges;
      out.push(node);
      return;
    }
    if (ALIGNED_ENVS.has(env)) {
      const { parsed, ranges, maxCols } = parseGrid();
      const node = makeMatrix(parsed, {
        fence: null,
        align: 'al',
        colAligns: Array.from({ length: maxCols }, (_, c) => (c % 2 === 0 ? 'r' : 'l')),
        env: 'aligned',
        rowGap: 0.28,
      });
      node.src = { start, end: envEnd };
      node.cellRanges = ranges;
      out.push(node);
      return;
    }
    if (GATHERED_ENVS.has(env)) {
      const rowNodes = [];
      const rowRanges = [];
      for (const r of rows) {
        const nodes = [];
        let first = null;
        let last = null;
        r.forEach((cell, idx) => {
          if (idx > 0) nodes.push({ type: 'char', value: '&', role: 'space', props: { alignMark: true } });
          const cn = this.parseRangeNodes(cell);
          if (cn.length && !first) first = cn[0].src?.start ?? cell.start;
          if (cn.length) last = cn[cn.length - 1].src?.end ?? cell.end;
          nodes.push(...cn);
        });
        rowNodes.push(nodes);
        rowRanges.push({ start: first ?? (r[0]?.start ?? endStart), end: last ?? (r[0]?.start ?? endStart) });
      }
      const align = env.startsWith('gather') ? 'c' : 'l';
      const node = makePile(rowNodes.length ? rowNodes : [[]], { align });
      node.src = { start, end: envEnd };
      node.rowRanges = rowRanges.length ? rowRanges : [{ start: contentStart, end: contentStart }];
      out.push(node);
      return;
    }
    if (EQUATION_ENVS.has(env)) {
      for (const r of rows) {
        for (const cell of r) out.push(...this.parseRangeNodes(cell));
      }
      return;
    }
    this.warn(`Unknown environment ${env}`, start);
    const rowNodes = rows.map(r => r.flatMap(cell => this.parseRangeNodes(cell)));
    const node = makePile(rowNodes.length ? rowNodes : [[]], { align: 'l' });
    node.src = { start, end: envEnd };
    node.rowRanges = rows.map(r => ({ start: r[0]?.start ?? endStart, end: r[r.length - 1]?.end ?? endStart }));
    out.push(node);
    if (colSpec) this.pos = envEnd;
  }
}

// ---------------------------------------------------------------------------
// Public parse entry point
// ---------------------------------------------------------------------------
/**
 * Keep a visible space where the source separates two words that the layout
 * would otherwise join, such as `5 km to m` or `2 x`.
 */
function addWordSpaces(children, src) {
  const out = [];
  for (let index = 0; index < children.length; index += 1) {
    const node = children[index];
    out.push(node);
    const next = children[index + 1];
    if (!node || !next) continue;
    const end = node.src?.end;
    const start = next.src?.start;
    if (end == null || start == null || start <= end) continue;
    const gap = src.slice(end, start);
    if (!/\s/.test(gap)) continue;
    const before = src[end - 1] || '';
    const after = src[start] || '';
    if (/[A-Za-z0-9)\]]/.test(before) && /[A-Za-z0-9(\[]/.test(after)) {
      out.push({ type: 'space', width: 'custom', em: 0.28, props: { wordSpace: true }, src: { start: end, end: start } });
    }
  }
  return out;
}

export function parseNaturalExpression(text, opts = {}) {
  const src = String(text ?? '');
  const parser = new NaturalParser(src);
  let doc;
  try {
    doc = parser.parse();
  } catch (e) {
    parser.err(`Could not parse expression: ${e.message}`, 0, src.length);
    doc = { version: 1, type: 'math', style: 'display', children: [] };
  }
  doc.children = addWordSpaces(doc.children || [], src);
  doc.style = opts.style === 'inline' ? 'inline' : 'display';
  const errors = [...parser.errors].sort((a, b) => a.start - b.start);
  const warnings = [...parser.warnings].sort((a, b) => a.start - b.start);
  return { doc, errors, warnings, source: src };
}

/** Strip span metadata and normalise the AST for use elsewhere. */
export function cleanAst(doc) {
  return A.normalizeMath(doc || A.createMath([]));
}

const TRAILING_OPERATORS = new Set(['+', '−', '-', '·', '*', '×', '/', '÷', '=', '<', '>', '≤', '≥', '≠', '≈', '≡', '→', '←', '↔', '⇒', '⇐', '⇔', '⇌', '±', '∓', ',', ';']);

/**
 * Detect expressions that parse cleanly but are not finished: empty template
 * slots, a trailing operator, an empty matrix cell or empty chemistry.
 * Returns `[{ message, start, end }]` in source order.
 */
export function findIncomplete(doc) {
  const out = [];
  const add = (message, src) => {
    const start = src?.start ?? 0;
    if (out.some(e => e.message === message && e.start === start)) return;
    out.push({ message, start, end: src?.end ?? start });
  };
  const slotEmpty = nodes => !nodes || nodes.length === 0 || nodes.every(n => A.isEmptyNode(n));
  const visitSequence = (nodes) => {
    const list = (nodes || []).filter(Boolean);
    if (!list.length) return;
    const last = list[list.length - 1];
    if (last.type === 'char' && TRAILING_OPERATORS.has(last.value)) {
      add('Expression ends with an operator', last.src);
    }
    for (const node of list) visitNode(node);
  };
  const visitNode = (node) => {
    if (!node || typeof node !== 'object') return;
    if (node.type === 'template') {
      const t = node.template;
      const slots = node.slots || [];
      if (t === 'frac') {
        if (slotEmpty(slots[0]) || slotEmpty(slots[1])) add('Fill in both parts of the fraction', node.src);
      } else if (t === 'root') {
        if (slotEmpty(slots[0])) add('Missing radicand', node.src);
        if (node.props?.index && slotEmpty(slots[1])) add('Missing root index', node.src);
      } else if (t === 'scripts') {
        if (slotEmpty(slots[0])) add('Missing base for the script', node.src);
        if (node.props?.hasSub && slotEmpty(slots[1])) add('Missing subscript', node.src);
        if (node.props?.hasSup && slotEmpty(slots[2])) add('Missing exponent', node.src);
      } else if (t === 'fence') {
        if (slots.length && slots.every(slotEmpty)) add('Empty parentheses', node.src);
      } else if (t === 'nary') {
        if (slotEmpty(slots[0])) add('Missing the expression the operator applies to', node.src);
        if (slotEmpty(slots[1]) && slotEmpty(slots[2])) add('Fill in the limits or the body', node.src);
      } else if (t === 'chem-formula' || t === 'chem-equation') {
        if (!String(node.props?.source || '').trim()) add('Enter a formula or reaction', node.src);
      } else if (t === 'mixed' || t === 'longdiv' || t === 'binom') {
        if (slots.some(slotEmpty)) add('Fill in every part of the template', node.src);
      }
      for (const slot of slots) visitSequence(slot);
      return;
    }
    if (node.type === 'matrix') {
      const rows = node.rows || [];
      if (!rows.length || rows.some(r => (r.cells || []).some(cell => slotEmpty(cell)))) {
        add('Fill in every matrix cell', node.src);
      }
      for (const row of rows) for (const cell of row.cells || []) visitSequence(cell);
      return;
    }
    if (node.type === 'pile') {
      for (const row of node.rows || []) visitSequence(row);
      return;
    }
    if (Array.isArray(node.slots)) {
      for (const slot of node.slots) visitSequence(slot);
    }
  };
  visitSequence(doc?.children || []);
  return out.sort((a, b) => a.start - b.start);
}

// ---------------------------------------------------------------------------
// Spans → editable containers, caret stops, raw offsets
// ---------------------------------------------------------------------------
function samePath(a, b) {
  if (!a || !b || a.length !== b.length) return false;
  for (let i = 0; i < a.length; i++) {
    const x = a[i], y = b[i];
    if (!x || !y || x.nodeIndex !== y.nodeIndex || x.slot !== y.slot || x.row !== y.row || x.col !== y.col) return false;
  }
  return true;
}

export function pathKey(path) {
  return (path || []).map(s => `${s.nodeIndex}:${s.slot ?? ''}:${s.row ?? ''}:${s.col ?? ''}`).join('/');
}

/** Resolve the node at a container path (last step's nodeIndex) or null. */
function ownerNodeAt(doc, path) {
  if (!path || !path.length) return null;
  const parent = A.resolveContainer(doc, path.slice(0, -1));
  const idx = path[path.length - 1].nodeIndex;
  return parent?.[idx] || null;
}

/** Nearest ancestor node with a src span (for opaque chunks). */
function ancestorSpan(doc, path) {
  for (let depth = path.length; depth >= 0; depth--) {
    const owner = depth === 0 ? doc : ownerNodeAt(doc, path.slice(0, depth));
    if (owner?.src) return owner.src;
  }
  return null;
}

/** Source range of the contents of a container path. */
export function containerRange(doc, path, textLength = 0) {
  if (!path || !path.length) return { start: 0, end: textLength };
  const owner = ownerNodeAt(doc, path);
  const last = path[path.length - 1];
  if (owner) {
    if (last.slot != null) {
      if (owner.parts && owner.parts[last.slot]) return owner.parts[last.slot];
      if (owner.parts && owner.parts[last.slot] === null) return { start: 0, end: 0 };
      const slot = owner.slots?.[last.slot] || [];
      if (slot.length) return rangeOfNodes(slot, owner.src?.start ?? 0, owner.src?.end ?? textLength);
    } else if (last.row != null && last.col != null) {
      if (owner.cellRanges?.[last.row]?.[last.col]) return owner.cellRanges[last.row][last.col];
      const cell = owner.rows?.[last.row]?.cells?.[last.col] || [];
      if (cell.length) return rangeOfNodes(cell, owner.src?.start ?? 0, owner.src?.end ?? textLength);
    } else if (last.row != null) {
      if (owner.rowRanges?.[last.row]) return owner.rowRanges[last.row];
      const row = owner.rows?.[last.row] || [];
      if (row.length) return rangeOfNodes(row, owner.src?.start ?? 0, owner.src?.end ?? textLength);
    }
    if (owner.src) return { start: owner.src.start, end: owner.src.end };
  }
  const span = ancestorSpan(doc, path);
  if (span) return { start: span.start, end: span.end };
  return { start: 0, end: textLength };
}

/** Raw source offset for a boundary (`offset` of `container.length` + 1). */
export function rawOfBoundary(doc, path, offset, textLength = 0) {
  const container = A.resolveContainer(doc, path);
  const range = containerRange(doc, path, textLength);
  if (!container || !container.length) return range.start;
  if (offset <= 0) return container[0]?.src?.start ?? range.start;
  if (offset >= container.length) return container[container.length - 1]?.src?.end ?? range.end;
  return container[offset]?.src?.start ?? container[offset - 1]?.src?.end ?? range.start;
}

function editableSlotSkipped(node, slotIndex) {
  const p = node.props || {};
  if (node.template === 'scripts' && !p.tensor) {
    const slot = node.slots?.[slotIndex];
    if (!slot?.length && ((slotIndex === 1 && p.hasSub === false) || (slotIndex === 2 && p.hasSup === false))) return true;
  }
  if (node.parts && node.parts[slotIndex] === null) return true;
  return false;
}

/**
 * Caret stops in reading order. Each stop is `{ raw, path, offset }`.
 * Consecutive stops with the same raw offset collapse to the first one.
 */
export function collectStops(doc, textLength = 0) {
  const stops = [];
  const push = (path, offset, raw) => {
    const prev = stops[stops.length - 1];
    if (prev && prev.raw === raw) return;
    stops.push({ raw, path, offset });
  };
  const visitContainer = (container, path) => {
    const list = Array.isArray(container) ? container : [];
    const range = containerRange(doc, path, textLength);
    const len = list.length;
    const boundary = (i) => {
      if (!len) return range.start;
      if (i <= 0) return list[0]?.src?.start ?? range.start;
      if (i >= len) return list[len - 1]?.src?.end ?? range.end;
      // Place the caret at the start of the next atom so typing joins it
      // directly even when the source has spaces between tokens.
      return list[i]?.src?.start ?? list[i - 1]?.src?.end ?? range.start;
    };
    push(path, 0, boundary(0));
    for (let i = 0; i < len; i++) {
      const node = list[i];
      const nodePath = [...path, { nodeIndex: i }];
      if (node) visitNode(node, nodePath);
      push(path, i + 1, boundary(i + 1));
    }
  };
  const visitNode = (node, stepPath) => {
    if (!node) return;
    const nodeIndex = stepPath[stepPath.length - 1].nodeIndex;
    const parentPath = stepPath.slice(0, -1);
    if (node.opaque) {
      if (node.type === 'template' && (node.template === 'chem-formula' || node.template === 'chem-equation') && node.parts?.length) {
        const slot = node.slots?.[0] || [];
        const range = node.parts[0];
        const slotPath = [...parentPath, { nodeIndex, slot: 0 }];
        push(slotPath, 0, range.start);
        if (slot.length) push(slotPath, slot.length, range.end);
      }
      return;
    }
    if (node.type === 'matrix') {
      (node.rows || []).forEach((row, r) => {
        (row.cells || []).forEach((cell, c) => {
          visitContainer(cell, [...parentPath, { nodeIndex, row: r, col: c }]);
        });
      });
      return;
    }
    if (node.type === 'pile') {
      (node.rows || []).forEach((row, r) => {
        visitContainer(row, [...parentPath, { nodeIndex, row: r }]);
      });
      return;
    }
    if (Array.isArray(node.slots)) {
      let order = node.slots.map((_, i) => i);
      if (node.template === 'nary') order = [1, 2, 0, 3, 4];
      else if (node.template === 'root' && node.slots.length > 1) order = [1, 0];
      else if (node.template === 'scripts') {
        const seq = Array.isArray(node.scriptOrder) && node.scriptOrder.length ? node.scriptOrder : ['sub', 'sup'];
        order = [0];
        for (const k of seq) {
          const idx = k === 'sub' ? 1 : 2;
          if (!order.includes(idx)) order.push(idx);
        }
        for (const idx of [1, 2, 3, 4]) {
          if (!order.includes(idx) && idx < node.slots.length && (node.slots[idx] || []).length) order.push(idx);
        }
      }
      for (const s of order) {
        if (s >= node.slots.length) continue;
        if (editableSlotSkipped(node, s)) continue;
        visitContainer(node.slots[s] || [], [...parentPath, { nodeIndex, slot: s }]);
      }
    }
  };
  visitContainer(doc?.children || [], []);
  return stops;
}

/** Find the stop index for a raw offset (exact, else nearest). */
export function locateStopIndex(stops, raw, preferPath = null) {
  if (!stops || !stops.length) return -1;
  let bestExact = -1;
  for (let i = 0; i < stops.length; i++) {
    if (stops[i].raw === raw) {
      if (preferPath && samePath(stops[i].path, preferPath)) return i;
      if (bestExact < 0) bestExact = i;
    }
  }
  if (bestExact >= 0) return bestExact;
  let best = 0;
  let bd = Infinity;
  for (let i = 0; i < stops.length; i++) {
    const d = Math.abs(stops[i].raw - raw);
    if (d < bd) { bd = d; best = i; }
  }
  return best;
}

/**
 * Editable slot containers in document order (excluding the root container).
 * Each entry is `{ path, start, end }` using raw source offsets.
 */
export function collectSlots(stops) {
  const slots = [];
  const seen = new Map();
  for (const stop of stops || []) {
    const key = pathKey(stop.path);
    if (!stop.path.length) continue;
    if (!seen.has(key)) {
      const entry = { path: stop.path, start: stop.raw, end: stop.raw, key };
      seen.set(key, entry);
      slots.push(entry);
    } else {
      const entry = seen.get(key);
      entry.end = Math.max(entry.end, stop.raw);
    }
  }
  return slots;
}

/**
 * Structural backspace/delete at a caret location.
 * Returns `{ text, caret }` or null when nothing can be deleted.
 */
export function structuralDelete(doc, text, loc, dir) {
  if (!loc || !Array.isArray(loc.path)) return null;
  const container = A.resolveContainer(doc, loc.path);
  if (!container) return null;
  const len = container.length;
  const range = containerRange(doc, loc.path, text.length);
  const boundary = (i) => {
    if (!len) return range.start;
    if (i <= 0) return container[0]?.src?.start ?? range.start;
    if (i >= len) return container[len - 1]?.src?.end ?? range.end;
    return container[i]?.src?.start ?? container[i - 1]?.src?.end ?? range.start;
  };
  const apply = (from, to, caret) => ({
    text: text.slice(0, from) + text.slice(to),
    caret: Math.max(0, Math.min(from, text.length - (to - from))),
  });
  if (dir < 0) {
    if (loc.offset > 0) {
      const from = boundary(loc.offset - 1);
      const to = boundary(loc.offset);
      if (to > from) return apply(from, to, from);
    }
    if (loc.path.length) {
      const owner = ownerNodeAt(doc, loc.path);
      if (owner?.src && owner.src.end > owner.src.start) {
        return apply(owner.src.start, owner.src.end, owner.src.start);
      }
    }
    return null;
  }
  if (loc.offset < len) {
    const from = boundary(loc.offset);
    const to = boundary(loc.offset + 1);
    if (to > from) return apply(from, to, from);
  }
  if (loc.path.length) {
    const parentPath = loc.path.slice(0, -1);
    const last = loc.path[loc.path.length - 1];
    const parent = A.resolveContainer(doc, parentPath);
    const next = parent?.[last.nodeIndex + 1];
    if (next?.src && next.src.end > next.src.start) {
      return apply(next.src.start, next.src.end, next.src.start);
    }
  }
  return null;
}

/** Insert text at a raw offset; returns the new text and caret offset. */
export function insertRaw(text, caret, insert, replaceEnd = caret) {
  const start = Math.max(0, Math.min(caret, text.length));
  const end = Math.max(start, Math.min(replaceEnd ?? caret, text.length));
  return {
    text: text.slice(0, start) + insert + text.slice(end),
    caret: start + insert.length,
  };
}

// ---------------------------------------------------------------------------
// AST → natural source text
// ---------------------------------------------------------------------------
const SYMBOL_TO_TEXT = {
  'π': 'pi', 'θ': 'theta', 'α': 'alpha', 'β': 'beta', 'γ': 'gamma', 'δ': 'delta', 'ε': 'epsilon',
  'λ': 'lambda', 'μ': 'mu', 'σ': 'sigma', 'φ': 'phi', 'ω': 'omega', 'Δ': 'Delta', 'Σ': 'Sigma', 'Ω': 'Omega',
  '∞': 'inf', '≤': '<=', '≥': '>=', '≠': '!=', '≈': '≈', '→': '->', '←': '<-', '⇌': '<=>',
  '×': '*', '·': '*', '÷': '/', '−': '-', '±': '±', '∓': '∓',
};
const NARY_TO_TEXT = {
  '∫': '\\int', '∬': '\\iint', '∭': '\\iiint', '∮': '\\oint',
  '∑': '\\sum', '∏': '\\prod', '∐': '\\coprod',
};

function isSimpleOperand(node) {
  if (!node) return true;
  if (node.type === 'char' || node.type === 'text' || node.type === 'space') return true;
  if (node.type === 'template') {
    if (node.template === 'root' || node.template === 'fence' || node.template === 'scripts' || node.template === 'chem-formula' || node.template === 'chem-equation') return true;
    return false;
  }
  if (node.type === 'matrix' || node.type === 'pile' || node.type === 'chem-structure' || node.type === 'orbital' || node.type === 'lewis') return true;
  return false;
}

function wrapOperand(nodes) {
  const list = nodes || [];
  if (list.length === 0) return '()';
  if (list.length === 1 && isSimpleOperand(list[0])) return serializeNode(list[0], {});
  return `(${serializeSequence(list)})`;
}

function wrapScript(nodes) {
  const list = nodes || [];
  if (list.length === 0) return '()';
  if (list.length === 1) {
    const n = list[0];
    if (n.type === 'char' && /^[0-9]$/.test(n.value || '')) return n.value;
    if (n.type === 'char' && /^[A-Za-zπ-ω]$/.test(n.value || '')) return SYMBOL_TO_TEXT[n.value] || n.value;
    if (n.type === 'char' && n.value === '′') return "'";
    if (n.type === 'template' && (n.template === 'frac' || n.template === 'root' || n.template === 'fence')) return serializeNode(n, {});
  }
  return `(${serializeSequence(list)})`;
}

const ROLE_STYLE_CMD = { vector: 'mathbf', blackboard: 'mathbb', fraktur: 'mathfrak', script: 'mathcal', mono: 'mathtt', sans: 'mathsf' };

function serializeChar(node) {
  const v = node.value ?? '';
  if (node.role === 'space') {
    if (node.props?.alignMark) return ' & ';
    if (v === '\u00a0') return ' ';
    return '';
  }
  let base = SYMBOL_TO_TEXT[v] ?? v;
  if (/[{}^_&%#$]/.test(base)) base = '\\' + base;
  const styleCmd = node.style === 'bold' ? 'mathbf' : node.style === 'italic' ? 'mathit' : ROLE_STYLE_CMD[node.role];
  if (styleCmd && /[A-Za-z0-9\u0370-\u03ff]/u.test(v)) return `\\${styleCmd}{${base}}`;
  return base;
}

function serializeTemplate(node) {
  const p = node.props || {};
  const t = node.template;
  const s = node.slots || [];
  if (t === 'frac') {
    const num = wrapOperand(s[0] || []);
    const den = wrapOperand(s[1] || []);
    return `${num}/${den}`;
  }
  if (t === 'binom') return `binom(${serializeSequence(s[0] || [])},${serializeSequence(s[1] || [])})`;
  if (t === 'root') {
    const rad = serializeSequence(s[0] || []);
    if (p.index || s.length > 1) return `nthroot(${serializeSequence(s[1] || [])},${rad})`;
    return `sqrt(${rad})`;
  }
  if (t === 'scripts') {
    const baseNodes = s[0] || [];
    let base = baseNodes.length === 1 && isSimpleOperand(baseNodes[0])
      ? serializeNode(baseNodes[0], {})
      : (baseNodes.length ? `(${serializeSequence(baseNodes)})` : '()');
    const sub = s[1] || [];
    const sup = s[2] || [];
    const primesOnly = sup.length > 0 && sup.every(n => n.type === 'char' && n.value === '′');
    if (sub.length) base += `_${wrapScript(sub)}`;
    if (primesOnly) base += "'".repeat(sup.length);
    else if (sup.length) base += `^${wrapScript(sup)}`;
    if (!sub.length && !sup.length) base += '^()';
    return base;
  }
  if (t === 'fence') {
    const left = p.left ?? '(';
    const right = p.right ?? ')';
    if (s.length > 1) {
      const body = s.map(seg => serializeSequence(seg || [])).join(` \\middle${p.middle || '|'} `);
      return `\\left${left || '.'} ${body} \\right${right || '.'}`;
    }
    const body = serializeSequence(s[0] || []);
    if (left === '|' && right === '|') return `abs(${body})`;
    if (left === '⌊' && right === '⌋') return `floor(${body})`;
    if (left === '⌈' && right === '⌉') return `ceil(${body})`;
    const standard = new Set(['(', ')', '[', ']', '{', '}', '|', '‖', '⟨', '⟩', '⌊', '⌋', '⌈', '⌉']);
    if (standard.has(left) && standard.has(right)) return `${left}${body}${right}`;
    return `\\left${left || '.'} ${body} \\right${right || '.'}`;
  }
  if (t === 'nary') {
    const op = p.op || '∑';
    let cmd = NARY_TO_TEXT[op];
    if (!cmd) {
      if (p.operatorText) cmd = op === 'lim' ? '\\lim' : `\\operatorname{${op}}`;
      else cmd = op;
    }
    const sub = s[1] || [];
    const sup = s[2] || [];
    const body = s[0] || [];
    let res = cmd;
    if (sub.length) res += `_{${serializeSequence(sub)}}`;
    if (sup.length) res += `^{${serializeSequence(sup)}}`;
    if (body.length) res += ` ${serializeSequence(body)}`;
    return res;
  }
  if (t === 'chem-formula' || t === 'chem-equation') {
    if (p.source) return `\\ce{${p.source}}`;
    const body = serializeSequence(s[0] || []);
    return `\\ce{${body}}`;
  }
  if (t === 'mixed') {
    const whole = serializeSequence(s[0] || []);
    return `${whole} ${wrapOperand(s[1] || [])}/${wrapOperand(s[2] || [])}`;
  }
  if (t === 'longdiv') return `longdiv(${serializeSequence(s[0] || [])},${serializeSequence(s[1] || [])})`;
  return toLatex(node);
}

function matrixEnvFor(node) {
  const p = node.props || {};
  if (p.env === 'cases') return 'cases';
  if (p.env === 'aligned') return 'aligned';
  if ((p.colLines && p.colLines.length) || (p.rowLines && p.rowLines.length)) {
    const cols = Math.max(...(node.rows || []).map(r => r.cells?.length || 0), 1);
    const aligns = p.colAligns?.length ? p.colAligns : Array(cols).fill(p.align || 'c');
    let spec = '';
    const lineAfter = new Map((p.colLines || []).map(l => [l.after, l.style || 'solid']));
    for (let c = 0; c < cols; c++) {
      spec += aligns[c] || 'c';
      if (lineAfter.has(c)) spec += '|';
    }
    const rows = (node.rows || []).map(r => (r.cells || []).map(c => serializeSequence(c || [])).join(' & ')).join(' \\\\ ');
    return `array}{${spec}`;
  }
  return { paren: 'pmatrix', bracket: 'bmatrix', brace: 'Bmatrix', bar: 'vmatrix', norm: 'Vmatrix' }[p.fence] || 'matrix';
}

function serializeMatrix(node) {
  const p = node.props || {};
  const rows = (node.rows || []).map(r => (r.cells || []).map(c => serializeSequence(c || [])).join(' & '));
  const body = rows.join(' \\\\ ');
  if (p.env === 'cases') return `\\begin{cases} ${body} \\end{cases}`;
  if (p.env === 'aligned') return `\\begin{aligned} ${body} \\end{aligned}`;
  const env = matrixEnvFor(node);
  if (env.startsWith('array}{')) {
    const spec = env.slice('array}{'.length);
    const inner = `\\begin{array}{${spec}} ${body} \\end{array}`;
    const delims = { paren: ['(', ')'], bracket: ['[', ']'], brace: ['\\{', '\\}'], bar: ['|', '|'], norm: ['\\|', '\\|'] }[p.fence];
    return delims ? `\\left${delims[0]} ${inner} \\right${delims[1]}` : inner;
  }
  if (p.fence === 'braceLeft') return `\\left\\{ \\begin{matrix} ${body} \\end{matrix} \\right.`;
  if (p.fence === 'braceRight') return `\\left. \\begin{matrix} ${body} \\end{matrix} \\right\\}`;
  return `\\begin{${env}} ${body} \\end{${env}}`;
}

function serializePile(node) {
  const p = node.props || {};
  const rows = (node.rows || []).map(r => serializeSequence(r || []));
  const body = rows.join(' \\\\ ');
  if (p.align === 'al') return `\\begin{aligned} ${body} \\end{aligned}`;
  return `\\begin{gathered} ${body} \\end{gathered}`;
}

function serializeNode(node, ctx = {}) {
  if (!node) return '';
  switch (node.type) {
    case 'char': return serializeChar(node);
    case 'text': {
      const text = node.text || '';
      if (!text) return '';
      if (node.role === 'function') return /^[A-Za-z]+$/.test(text) ? text : `\\operatorname{${text}}`;
      if (node.role === 'variable') return text;
      if (node.role === 'text') return `\\text{${text.replace(/([{}%$#&_\\])/g, '\\$1')}}`;
      return toLatex(node);
    }
    case 'space': return ' ';
    case 'template': return serializeTemplate(node);
    case 'matrix': return serializeMatrix(node);
    case 'pile': return serializePile(node);
    case 'lines': return toLatex(node);
    case 'chem-structure': return `\\chemfig{${node.props?.smiles || ''}}`;
    case 'orbital': return `\\orbital{${node.props?.config || ''}}`;
    case 'lewis': return `\\ce{${node.props?.element || 'O'}}`;
    default: return '';
  }
}

function serializeSequence(nodes) {
  const list = nodes || [];
  let out = '';
  let prev = null;
  for (let i = 0; i < list.length; i++) {
    const node = list[i];
    if (!node) continue;
    const piece = serializeNode(node, {});
    const isOp = node.type === 'char' && (node.role === 'operator' || node.role === 'relation');
    const isPunct = node.type === 'char' && node.role === 'punctuation';
    if (isOp || isPunct) {
      if (out && !out.endsWith(' ') && !out.endsWith('(')) out += ' ';
      out += piece;
      const next = list[i + 1];
      if (next && next.type === 'char' && next.role === 'punctuation') { /* punctuation spaces itself */ }
      else out += ' ';
    } else {
      // A scripted or radical atom ending in a digit must not swallow the next
      // numeric literal: log_2 8, x^2 3.
      const prevIsDelimited = prev && prev.type === 'template' && ['scripts', 'root', 'frac'].includes(prev.template);
      if (out && prevIsDelimited && /[0-9]$/.test(out) && /^[0-9]/.test(piece)) out += ' ';
      out += piece;
    }
    prev = node;
  }
  return out.replace(/\s+/g, ' ').trim();
}

/** Serialize an AST node/document back to natural calculator source text. */
export function astToNaturalText(docOrNode) {
  if (!docOrNode) return '';
  if (typeof docOrNode === 'string') return docOrNode;
  if (Array.isArray(docOrNode)) return serializeSequence(docOrNode);
  if (docOrNode.type === 'math') return serializeSequence(docOrNode.children || []);
  if (docOrNode.type === 'row') return serializeSequence(docOrNode.children || []);
  return serializeNode(docOrNode, {});
}

export default {
  parseNaturalExpression,
  cleanAst,
  findIncomplete,
  collectStops,
  collectSlots,
  locateStopIndex,
  containerRange,
  rawOfBoundary,
  pathKey,
  structuralDelete,
  insertRaw,
  astToNaturalText,
  NaturalParser,
};
