/**
 * Calculator input adapters: plain text, LaTeX and mixed notation to the
 * canonical calculator IR.
 *
 * A single position-tracking lexer recognises plain mathematical notation and
 * the LaTeX constructs a student is likely to paste from the equation editor
 * (\frac, \sqrt[n]{}, ^, _, \begin{pmatrix}, \int, \sum, \lim, \ce, Greek
 * letters, …). A recursive-descent parser then builds the IR. Nothing is ever
 * evaluated with eval or new Function.
 *
 * Resolution rules for letter runs
 *   - known function names (sin, ln, nCr, …) become calls; without parentheses
 *     they take the next power-level term as their argument: sin 30°,
 *     sin x^2, ln e^2
 *   - known constants and Greek names (pi, π, e, i, inf, ans, theta, …) become
 *     symbols
 *   - an unknown multi-letter run followed by "(" is a user function call
 *   - any other multi-letter run is read as a product of single-letter
 *     variables: xy is x·y, while f(x) and g(x) call the user functions f, g
 */

import {
  canonicalize, canonicalizeDecimal, canonicalSymbolName, toCanonicalText,
  FUNCTION_LOOKUP, FUNCTION_TABLE, INVERSE_FUNCTIONS, GREEK_TO_NAME, isFunctionName, constantName,
} from './calc-ir.js';
import { CalcInputError, inputError } from './calc-errors.js';

const MAX_LENGTH = 20000;
const MAX_DEPTH = 80;

const DEFAULT_OPTS = Object.freeze({
  format: 'auto', maxLength: MAX_LENGTH, maxDepth: MAX_DEPTH, functions: null, variables: null,
});

const SUP_MAP = {
  '⁰': '0', '¹': '1', '²': '2', '³': '3', '⁴': '4', '⁵': '5', '⁶': '6', '⁷': '7', '⁸': '8', '⁹': '9',
  '⁺': '+', '⁻': '-', '⁼': '=', '⁽': '(', '⁾': ')', 'ⁿ': 'n', 'ⁱ': 'i',
  'ᵃ': 'a', 'ᵇ': 'b', 'ᶜ': 'c', 'ᵈ': 'd', 'ᵏ': 'k', 'ˣ': 'x', 'ʸ': 'y', 'ᶻ': 'z',
};
const SUB_MAP = {
  '₀': '0', '₁': '1', '₂': '2', '₃': '3', '₄': '4', '₅': '5', '₆': '6', '₇': '7', '₈': '8', '₉': '9',
  '₊': '+', '₋': '-', '₌': '=', '₍': '(', '₎': ')', 'ₐ': 'a', 'ₑ': 'e', 'ₒ': 'o', 'ₓ': 'x',
  'ₕ': 'h', 'ₖ': 'k', 'ₗ': 'l', 'ₘ': 'm', 'ₙ': 'n', 'ₚ': 'p', 'ₛ': 's', 'ₜ': 't', 'ᵢ': 'i', 'ⱼ': 'j',
};
const VULGAR_FRACTIONS = {
  '½': [1, 2], '⅓': [1, 3], '⅔': [2, 3], '¼': [1, 4], '¾': [3, 4], '⅕': [1, 5], '⅖': [2, 5],
  '⅗': [3, 5], '⅘': [4, 5], '⅙': [1, 6], '⅚': [5, 6], '⅐': [1, 7], '⅛': [1, 8], '⅜': [3, 8],
  '⅝': [5, 8], '⅞': [7, 8], '⅑': [1, 9], '⅒': [1, 10],
};
const GREEK_COMMANDS = {
  alpha: 'alpha', beta: 'beta', gamma: 'gamma', delta: 'delta', epsilon: 'epsilon',
  varepsilon: 'epsilon', zeta: 'zeta', eta: 'eta', theta: 'theta', vartheta: 'theta',
  iota: 'iota', kappa: 'kappa', lambda: 'lambda', mu: 'mu', nu: 'nu', xi: 'xi',
  omicron: 'omicron', pi: 'pi', varpi: 'pi', rho: 'rho', varrho: 'rho', sigma: 'sigma',
  varsigma: 'sigma', tau: 'tau', upsilon: 'upsilon', phi: 'phi', varphi: 'phi', chi: 'chi',
  psi: 'psi', omega: 'omega',
  Gamma: 'Gamma', Delta: 'Delta', Theta: 'Theta', Lambda: 'Lambda', Xi: 'Xi', Pi: 'Pi',
  Sigma: 'Sigma', Upsilon: 'Upsilon', Phi: 'Phi', Psi: 'Psi', Omega: 'Omega',
};
const FUNCTION_COMMANDS = [
  'sin', 'cos', 'tan', 'csc', 'sec', 'cot', 'sinh', 'cosh', 'tanh', 'csch', 'sech', 'coth',
  'arcsin', 'arccos', 'arctan', 'arccsc', 'arcsec', 'arccot',
  'arcsinh', 'arccosh', 'arctanh', 'arccsch', 'arcsech', 'arccoth',
  'ln', 'log', 'lg', 'exp', 'det', 'gcd', 'lcm', 'max', 'min', 'abs', 'floor', 'ceil',
  'round', 'sign', 'sgn', 'arg', 'conj', 'Re', 'Im', 'mod',
];
const FUNCTION_COMMAND_SET = new Set(FUNCTION_COMMANDS);
const ACCENT_COMMANDS = new Set([
  'hat', 'widehat', 'tilde', 'widetilde', 'bar', 'vec', 'dot', 'ddot', 'dddot',
  'check', 'breve', 'ring', 'mathring', 'overrightarrow', 'overleftarrow', 'overleftrightarrow',
  'underrightarrow', 'underleftarrow',
]);
const SPACING_COMMANDS = new Set([
  'quad', 'qquad', 'enspace', 'thinspace', 'medspace', 'thickspace', 'negthinspace',
  'displaystyle', 'textstyle', 'scriptstyle', 'scriptscriptstyle', 'limits', 'nolimits',
]);
const TEXT_COMMANDS = new Set([
  'text', 'textrm', 'textbf', 'textit', 'mbox', 'operatorname', 'mathrm', 'mathit',
  'mathbf', 'mathsf', 'mathtt', 'mathcal', 'mathbb', 'mathfrak', 'boldsymbol', 'bm',
]);
const SIZING_COMMANDS = new Set([
  'big', 'Big', 'bigg', 'Bigg', 'bigl', 'bigr', 'Bigl', 'Bigr', 'biggl', 'biggr',
  'Biggl', 'Biggr', 'bigm', 'Bigm', 'biggm', 'Biggm',
]);
const MATRIX_ENV_FENCES = {
  pmatrix: 'paren', matrix: 'paren', array: 'paren', smallmatrix: 'paren', psmallmatrix: 'paren',
  bmatrix: 'bracket', Bmatrix: 'brace', vmatrix: 'bar', Vmatrix: 'norm',
  cases: 'braceLeft', dcases: 'braceLeft', rcases: 'braceLeft',
  aligned: 'paren', alignedat: 'paren', gathered: 'paren', split: 'paren',
};

function normaliseNameList(value) {
  if (value == null) return [];
  if (typeof value === 'string') return [value];
  if (typeof value[Symbol.iterator] === 'function') return [...value].map(String);
  return [];
}

function normaliseOptions(opts = {}) {
  const out = { ...DEFAULT_OPTS, ...opts };
  out.functions = normaliseNameList(opts.functions);
  out.variables = normaliseNameList(opts.variables);
  return out;
}

// ---------------------------------------------------------------------------
// Lexer
// ---------------------------------------------------------------------------

class Lexer {
  constructor(source, start, end, opts, depth = 0) {
    this.src = source;
    this.i = start;
    this.start = start;
    this.end = end;
    this.opts = opts;
    this.depth = depth;
    this.tokens = [];
  }

  error(code, detail, pos = this.i, extra = {}) {
    throw inputError(code, detail, this.src, pos, extra);
  }

  push(token) {
    this.tokens.push(token);
    return token;
  }

  run() {
    const src = this.src;
    while (this.i < this.end) {
      const ch = src[this.i];
      const pos = this.i;
      if (/\s/.test(ch)) { this.i += 1; continue; }
      if (ch === '\\') { this.readCommand(); continue; }
      if (ch === '{') { this.push(this.readGroupToken()); continue; }
      if (ch === '}') this.error('unexpected_token', 'Unexpected "}"', pos);
      if (/[0-9]/.test(ch) || (ch === '.' && /[0-9]/.test(src[this.i + 1] || ''))) {
        this.readNumber();
        continue;
      }
      if (/\p{L}/u.test(ch)) {
        const m = /^[\p{L}]+/u.exec(src.slice(this.i, this.end));
        let raw = m[0];
        const afterLetters = this.i + raw.length;
        const dm = /^[0-9]+/.exec(src.slice(afterLetters, this.end));
        if (dm && FUNCTION_LOOKUP.has((raw + dm[0]).toLowerCase())) {
          raw += dm[0];
        }
        this.i += raw.length;
        this.push({ type: 'ident', value: raw, raw, pos, end: this.i });
        continue;
      }
      if (SUP_MAP[ch] || SUB_MAP[ch]) { this.readScriptRun(ch); continue; }
      if (VULGAR_FRACTIONS[ch]) {
        const [a, b] = VULGAR_FRACTIONS[ch];
        this.i += 1;
        this.push({ type: 'ir', pos, end: this.i, node: { type: 'op', op: '/', args: [{ type: 'num', value: String(a) }, { type: 'num', value: String(b) }] } });
        continue;
      }
      const token = this.readSymbol(ch, pos);
      if (token) { this.push(token); continue; }
      this.error('unsupported_character', `Unexpected character "${ch}"`, pos);
    }
    return this.tokens;
  }

  readGroupToken() {
    const open = this.i;
    const close = this.findBalancedBrace(open, this.end);
    const start = open + 1;
    const end = close;
    const tokens = new Lexer(this.src, start, end, this.opts, this.depth + 1).run();
    this.i = close + 1;
    return { type: 'group', tokens, pos: open, end: this.i };
  }

  findBalancedBrace(open, limit) {
    const src = this.src;
    let depth = 1;
    let j = open + 1;
    while (j < limit) {
      const c = src[j];
      if (c === '\\') { j += 2; continue; }
      if (c === '{') depth += 1;
      else if (c === '}') {
        depth -= 1;
        if (depth === 0) return j;
      }
      j += 1;
    }
    this.error('unclosed_bracket', 'Unclosed "{"', open);
  }

  readNumber() {
    const pos = this.i;
    const slice = this.src.slice(this.i, this.end);
    let raw;
    let value;
    let m = /^0[xX][0-9a-fA-F]+/.exec(slice);
    if (m) {
      raw = m[0];
      value = BigInt(raw).toString(10);
    } else if ((m = /^0[bB][01]+/.exec(slice))) {
      raw = m[0];
      value = BigInt(raw).toString(10);
    } else if ((m = /^0[oO][0-7]+/.exec(slice))) {
      raw = m[0];
      value = BigInt(raw).toString(10);
    } else if (/^0[xXbBoO]/.test(slice)) {
      this.error('invalid_number', `Invalid base literal "${slice.slice(0, 4)}"`, pos);
    } else {
      m = /^(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?/.exec(slice);
      if (!m) this.error('invalid_number', 'Invalid number', pos);
      raw = m[0];
      try {
        value = canonicalizeDecimal(raw);
      } catch (err) {
        this.error(err.code || 'invalid_number', err.message, pos);
      }
    }
    this.i += raw.length;
    this.push({ type: 'num', value, raw, pos, end: this.i });
  }

  readScriptRun(first) {
    const pos = this.i;
    const isSup = Boolean(SUP_MAP[first]);
    const map = isSup ? SUP_MAP : SUB_MAP;
    let translated = '';
    while (this.i < this.end && map[this.src[this.i]]) {
      translated += map[this.src[this.i]];
      this.i += 1;
    }
    const synthetic = new Lexer(translated, 0, translated.length, this.opts, this.depth + 1).run();
    for (const t of synthetic) { t.pos = pos; t.end = this.i; }
    this.push({ type: 'op', value: isSup ? '^' : '_', pos, end: pos + 1 });
    this.push({ type: 'group', tokens: synthetic, pos, end: this.i });
  }

  readSymbol(ch, pos) {
    const src = this.src;
    const two = src.slice(this.i, this.i + 2);
    const simple = (type, extra = {}) => {
      this.i += 1;
      return { type, pos, end: this.i, ...extra };
    };
    switch (ch) {
      case '+': return simple('op', { value: '+' });
      case '-':
        if (two === '->') { this.i += 2; return { type: 'rel', value: '->', pos, end: this.i }; }
        return simple('op', { value: '-' });
      case '−': case '–': case '—': return simple('op', { value: '-' });
      case '*': case '×': case '·': case '⋅': case '∗': case '∙': return simple('op', { value: '*' });
      case '/': case '÷': case '∕': return simple('op', { value: '/' });
      case '^': return simple('op', { value: '^' });
      case '_': return simple('op', { value: '_' });
      case '!':
        if (two === '!=') { this.i += 2; return { type: 'rel', value: '!=', pos, end: this.i }; }
        return simple('postfix', { value: '!' });
      case '%': return simple('postfix', { value: '%' });
      case '°': return simple('postfix', { value: '°' });
      case '(': return simple('lparen');
      case ')': return simple('rparen');
      case '[': return simple('lbracket');
      case ']': return simple('rbracket');
      case '⟨': return simple('langle');
      case '⟩': return simple('rangle');
      case '⌊': return simple('lfloor');
      case '⌋': return simple('rfloor');
      case '⌈': return simple('lceil');
      case '⌉': return simple('rceil');
      case '|': case '‖': return simple('bar');
      case ',': return simple('comma');
      case ';': return simple('semicolon');
      case '√': return simple('rootop', { index: null });
      case '∛': return simple('rootop', { index: 3 });
      case '∜': return simple('rootop', { index: 4 });
      case '∑': return simple('bigop', { op: '∑' });
      case '∏': return simple('bigop', { op: '∏' });
      case '∫': return simple('bigop', { op: '∫' });
      case '∂': this.i += 1; return { type: 'ident', value: 'partial', raw: 'partial', pos, end: this.i };
      case '∞': this.i += 1; return { type: 'ident', value: 'inf', raw: 'inf', pos, end: this.i };
      case '…': case '⋯': case '⋮': case '⋱':
        this.error('unsupported_token', `Ellipsis "${ch}" is not supported in calculator expressions`, pos);
        break;
      case '~':
        if (two === '~=') { this.i += 2; return { type: 'rel', value: '≈', pos, end: this.i }; }
        this.i += 1; return null;
      case '=':
        if (two === '==') { this.i += 2; return { type: 'rel', value: '=', pos, end: this.i }; }
        return simple('rel', { value: '=' });
      case '<':
        if (two === '<=') { this.i += 2; return { type: 'rel', value: '<=', pos, end: this.i }; }
        return simple('rel', { value: '<' });
      case '>':
        if (two === '>=') { this.i += 2; return { type: 'rel', value: '>=', pos, end: this.i }; }
        return simple('rel', { value: '>' });
      case '≠': return simple('rel', { value: '!=' });
      case '≤': return simple('rel', { value: '<=' });
      case '≥': return simple('rel', { value: '>=' });
      case '≈': return simple('rel', { value: '≈' });
      case '→': return simple('rel', { value: '->' });
      case '±': case '∓': this.error('unsupported_character', `The "${ch}" operator is not supported`, pos); break;
      case '\'': case '′': case '″':
        this.error('unsupported_token', 'Prime notation is not supported; use diff(f, x) instead', pos);
        break;
      case ':': this.error('unsupported_character', 'The ":" operator is not supported; use "/" for division', pos); break;
      default: break;
    }
    return null;
  }

  skipSpaces() {
    while (this.i < this.end && /\s/.test(this.src[this.i])) this.i += 1;
  }

  readBraceRange() {
    this.skipSpaces();
    if (this.i >= this.end || this.src[this.i] !== '{') {
      this.error('missing_argument', 'Expected a braced argument "{...}"', this.i);
    }
    const close = this.findBalancedBrace(this.i, this.end);
    const range = { start: this.i + 1, end: close };
    this.i = close + 1;
    return range;
  }

  readArgRange() {
    this.skipSpaces();
    if (this.i >= this.end) this.error('missing_argument', 'Missing argument', this.i);
    const ch = this.src[this.i];
    if (ch === '{') return this.readBraceRange();
    if (ch === '\\') {
      const start = this.i;
      this.i += 1;
      if (this.i >= this.end) this.error('missing_argument', 'Missing argument', start);
      if (/[A-Za-z]/.test(this.src[this.i])) {
        while (this.i < this.end && /[A-Za-z]/.test(this.src[this.i])) this.i += 1;
      } else {
        this.i += 1;
      }
      return { start, end: this.i };
    }
    const start = this.i;
    const cp = this.src.codePointAt(this.i);
    this.i += cp > 0xffff ? 2 : 1;
    return { start, end: this.i };
  }

  readOptionalBracketRange() {
    const save = this.i;
    this.skipSpaces();
    if (this.i >= this.end || this.src[this.i] !== '[') { this.i = save; return null; }
    const open = this.i;
    let depth = 1;
    let j = open + 1;
    while (j < this.end) {
      const c = this.src[j];
      if (c === '\\') { j += 2; continue; }
      if (c === '[') depth += 1;
      else if (c === ']') {
        depth -= 1;
        if (depth === 0) break;
      }
      j += 1;
    }
    if (j >= this.end) this.error('unclosed_bracket', 'Unclosed "["', open);
    const range = { start: open + 1, end: j };
    this.i = j + 1;
    return range;
  }

  lexRange(range) {
    return new Lexer(this.src, range.start, range.end, this.opts, this.depth + 1).run();
  }

  childOpts() {
    return { ...this.opts, source: this.src };
  }

  parseRange(range) {
    const tokens = this.lexRange(range);
    if (tokens.length === 0) this.error('empty_argument', 'Empty argument', range.start);
    return parseTokens(tokens, this.childOpts(), this.depth + 1);
  }

  readDelimiterToken() {
    this.skipSpaces();
    if (this.i >= this.end) this.error('missing_argument', 'Missing delimiter', this.i);
    const pos = this.i;
    const ch = this.src[this.i];
    const simple = (type) => { this.i += 1; return { type, pos, end: this.i }; };
    switch (ch) {
      case '(': return simple('lparen');
      case ')': return simple('rparen');
      case '[': return simple('lbracket');
      case ']': return simple('rbracket');
      case '|': return simple('bar');
      case '.': this.i += 1; return null;
      case '<': return simple('langle');
      case '>': return simple('rangle');
      case '\\': {
        this.i += 1;
        if (this.i >= this.end) this.error('missing_argument', 'Missing delimiter', pos);
        if (/[A-Za-z]/.test(this.src[this.i])) {
          let j = this.i;
          while (j < this.end && /[A-Za-z]/.test(this.src[j])) j += 1;
          const name = this.src.slice(this.i, j);
          this.i = j;
          const map = {
            '{': 'lbrace', '}': 'rbrace', '|': 'bar',
            lvert: 'bar', rvert: 'bar', vert: 'bar', lVert: 'bar', rVert: 'bar', Vert: 'bar',
            lbrace: 'lbrace', rbrace: 'rbrace',
            langle: 'langle', rangle: 'rangle',
            lfloor: 'lfloor', rfloor: 'rfloor', lceil: 'lceil', rceil: 'rceil',
          };
          if (map[name]) return { type: map[name], pos, end: this.i };
          this.error('unknown_command', `Unsupported delimiter "\\${name}"`, pos);
        }
        const c = this.src[this.i];
        this.i += 1;
        if (c === '{') return { type: 'lbrace', pos, end: this.i };
        if (c === '}') return { type: 'rbrace', pos, end: this.i };
        if (c === '|') return { type: 'bar', pos, end: this.i };
        this.error('unknown_command', `Unsupported delimiter "\\${c}"`, pos);
        return null;
      }
      default:
        this.error('unexpected_token', `Unsupported delimiter "${ch}"`, pos);
        return null;
    }
  }

  readCommand() {
    const src = this.src;
    const pos = this.i;
    if (this.opts.format === 'plain') {
      this.error('unexpected_command', 'LaTeX commands are not allowed when the input format is "plain"', pos);
    }
    this.i += 1;
    if (this.i >= this.end) this.error('unexpected_end', 'Trailing backslash', pos);
    const ch = src[this.i];
    if (!/[A-Za-z]/.test(ch)) {
      this.i += 1;
      switch (ch) {
        case '{': this.push({ type: 'lbrace', pos, end: this.i }); return;
        case '}': this.push({ type: 'rbrace', pos, end: this.i }); return;
        case '%': this.push({ type: 'postfix', value: '%', pos, end: this.i }); return;
        case '|': this.push({ type: 'bar', pos, end: this.i }); return;
        case ',': case ';': case ':': case '!': case ' ': case '>': return;
        case '_': this.push({ type: 'op', value: '_', pos, end: this.i }); return;
        case '^': this.push({ type: 'op', value: '^', pos, end: this.i }); return;
        case '$': return;
        case '\\': this.error('unexpected_row_separator', 'Row separator "\\\\" is only valid inside a matrix', pos); return;
        case '&': this.error('unexpected_token', 'Unexpected "&" outside a matrix', pos); return;
        default: this.error('unknown_command', `Unknown LaTeX command "\\${ch}"`, pos);
      }
      return;
    }
    let j = this.i;
    while (j < this.end && /[A-Za-z]/.test(src[j])) j += 1;
    const name = src.slice(this.i, j);
    this.i = j;
    this.dispatchCommand(name, pos);
  }

  dispatchCommand(name, pos) {
    const src = this.src;
    if (SPACING_COMMANDS.has(name)) return;
    if (name === 'frac' || name === 'dfrac' || name === 'tfrac' || name === 'cfrac') {
      const aRange = this.readArgRange();
      const bRange = this.readArgRange();
      const aTokens = this.lexRange(aRange);
      const bTokens = this.lexRange(bRange);
      const deriv = matchDerivativeTokens(aTokens, bTokens);
      if (deriv) {
        this.push({
          type: 'derivop', variable: deriv.variable, orderTokens: deriv.orderTokens,
          bodyTokens: deriv.bodyTokens, pos, end: this.i,
        });
        return;
      }
      if (aTokens.length === 0 || bTokens.length === 0) this.error('empty_argument', 'Empty numerator or denominator', pos);
      const numNode = parseTokens(aTokens, this.childOpts(), this.depth + 1);
      const denNode = parseTokens(bTokens, this.childOpts(), this.depth + 1);
      this.push({ type: 'ir', node: { type: 'op', op: '/', args: [numNode, denNode] }, pos, end: this.i });
      return;
    }
    if (name === 'sqrt') {
      const idxRange = this.readOptionalBracketRange();
      const argRange = this.readArgRange();
      const index = idxRange ? this.parseRange(idxRange) : null;
      const radicand = this.parseRange(argRange);
      this.push({ type: 'ir', node: { type: 'root', index, radicand }, pos, end: this.i });
      return;
    }
    if (name === 'binom' || name === 'dbinom' || name === 'tbinom') {
      const a = this.parseRange(this.readArgRange());
      const b = this.parseRange(this.readArgRange());
      this.push({ type: 'ir', node: { type: 'call', name: 'nCr', args: [a, b] }, pos, end: this.i });
      return;
    }
    if (name === 'left' || name === 'right' || name === 'middle') {
      const tok = this.readDelimiterToken();
      if (tok) this.push(tok);
      return;
    }
    if (SIZING_COMMANDS.has(name)) {
      const tok = this.readDelimiterToken();
      if (tok) this.push(tok);
      return;
    }
    if (name === 'begin') return this.readEnvironment(pos);
    if (name === 'end') this.error('unexpected_token', 'Unexpected "\\end"', pos);
    if (name === 'ce') {
      const range = this.readBraceRange();
      const raw = src.slice(range.start, range.end).trim();
      if (!raw) this.error('empty_argument', 'Empty \\ce{} expression', pos);
      this.push({ type: 'ir', node: { type: 'chem', raw }, pos, end: this.i });
      return;
    }
    if (TEXT_COMMANDS.has(name)) {
      if (src[this.i] === '*') this.i += 1;
      const range = this.readArgRange();
      const inner = this.lexRange(range);
      for (const t of inner) this.tokens.push(t);
      return;
    }
    if (name === 'textcolor' || name === 'colorbox') {
      this.readArgRange();
      const range = this.readArgRange();
      for (const t of this.lexRange(range)) this.tokens.push(t);
      return;
    }
    if (name === 'color') { this.readArgRange(); return; }
    if (name === 'phantom' || name === 'hphantom' || name === 'vphantom') { this.readArgRange(); return; }
    if (GREEK_COMMANDS[name]) {
      const canonical = GREEK_COMMANDS[name];
      this.push({ type: 'ident', value: canonical, raw: canonical, pos, end: this.i });
      return;
    }
    if (name === 'partial') {
      this.push({ type: 'ident', value: 'partial', raw: 'partial', pos, end: this.i });
      return;
    }
    if (name === 'cdots' || name === 'ldots' || name === 'dots' || name === 'vdots' || name === 'ddots') {
      this.error('unsupported_token', `Ellipsis (\\${name}) is not supported in calculator expressions`, pos);
    }
    if (name === 'infty') {
      this.push({ type: 'ident', value: 'inf', raw: 'inf', pos, end: this.i });
      return;
    }
    if (name === 'circ' || name === 'degree') {
      this.push({ type: 'postfix', value: '°', pos, end: this.i });
      return;
    }
    if (name === 'lim') { this.push({ type: 'bigop', op: 'lim', pos, end: this.i }); return; }
    if (name === 'sum') { this.push({ type: 'bigop', op: '∑', pos, end: this.i }); return; }
    if (name === 'prod') { this.push({ type: 'bigop', op: '∏', pos, end: this.i }); return; }
    if (name === 'int') { this.push({ type: 'bigop', op: '∫', pos, end: this.i }); return; }
    if (name === 'iint' || name === 'iiint' || name === 'oint') {
      this.error('unsupported_command', `Multiple integrals (\\${name}) are not supported`, pos);
    }
    if (FUNCTION_COMMAND_SET.has(name)) {
      const lower = name.toLowerCase();
      const hit = FUNCTION_LOOKUP.get(lower);
      const canonical = hit ? hit.name : name;
      this.push({ type: 'ident', value: canonical, raw: name, pos, end: this.i });
      return;
    }
    switch (name) {
      case 'cdot': case 'times': case 'ast':
        this.push({ type: 'op', value: '*', pos, end: this.i }); return;
      case 'div':
        this.push({ type: 'op', value: '/', pos, end: this.i }); return;
      case 'bmod':
        this.push({ type: 'ident', value: 'mod', raw: 'mod', pos, end: this.i }); return;
      case 'pm': case 'mp':
        this.error('unsupported_command', `The \\${name} operator is not supported`, pos); break;
      case 'le': case 'leq': case 'leqslant':
        this.push({ type: 'rel', value: '<=', pos, end: this.i }); return;
      case 'ge': case 'geq': case 'geqslant':
        this.push({ type: 'rel', value: '>=', pos, end: this.i }); return;
      case 'ne': case 'neq':
        this.push({ type: 'rel', value: '!=', pos, end: this.i }); return;
      case 'approx':
        this.push({ type: 'rel', value: '≈', pos, end: this.i }); return;
      case 'to': case 'rightarrow': case 'longrightarrow':
        this.push({ type: 'rel', value: '->', pos, end: this.i }); return;
      default: break;
    }
    if (ACCENT_COMMANDS.has(name)) {
      const range = this.readArgRange();
      const arg = this.parseRange(range);
      const kind = name === 'mathring' ? 'ring' : name;
      this.push({ type: 'ir', node: { type: 'accent', kind, arg }, pos, end: this.i });
      return;
    }
    if (name === 'overline' || name === 'underline') {
      const body = this.parseRange(this.readArgRange());
      this.push({ type: 'ir', node: { type: 'overunder', kind: name, body, annotation: null }, pos, end: this.i });
      return;
    }
    if (name === 'overbrace' || name === 'underbrace') {
      const body = this.parseRange(this.readArgRange());
      let annotation = null;
      const save = this.i;
      this.skipSpaces();
      if (this.i < this.end && (this.src[this.i] === '^' || this.src[this.i] === '_')) {
        this.i += 1;
        annotation = this.parseRange(this.readArgRange());
      } else this.i = save;
      this.push({ type: 'ir', node: { type: 'overunder', kind: name, body, annotation }, pos, end: this.i });
      return;
    }
    if (name === 'overset' || name === 'underset' || name === 'stackrel') {
      const annotation = this.parseRange(this.readArgRange());
      const body = this.parseRange(this.readArgRange());
      this.push({ type: 'ir', node: { type: 'overunder', kind: name, body, annotation }, pos, end: this.i });
      return;
    }
    this.error('unknown_command', `Unknown LaTeX command "\\${name}"`, pos);
  }

  readEnvironment(pos) {
    this.skipSpaces();
    if (this.src[this.i] !== '{') this.error('missing_argument', 'Expected "{environment}" after \\begin', this.i);
    const envRange = this.readBraceRange();
    const env = this.src.slice(envRange.start, envRange.end).trim();
    const contentStart = this.i;
    const rest = this.src.slice(contentStart, this.end);
    const re = /\\begin\s*\{([^}]*)\}|\\end\s*\{([^}]*)\}/g;
    let depth = 1;
    let contentEnd = -1;
    let after = -1;
    let m;
    while ((m = re.exec(rest)) !== null) {
      if (m[1] !== undefined) depth += 1;
      else {
        depth -= 1;
        if (depth === 0) {
          contentEnd = contentStart + m.index;
          after = contentStart + m.index + m[0].length;
          break;
        }
      }
    }
    if (contentEnd < 0) this.error('unclosed_environment', `Unclosed environment "${env}"`, pos);
    const fence = MATRIX_ENV_FENCES[env];
    if (!fence) this.error('unknown_environment', `Unsupported environment "${env}"`, pos);
    let start = contentStart;
    if (env === 'array' || env === 'alignedat') {
      let k = start;
      while (k < contentEnd && /\s/.test(this.src[k])) k += 1;
      if (this.src[k] === '{') {
        const close = this.findBalancedBrace(k, contentEnd);
        start = close + 1;
      }
    }
    const alignLike = env === 'aligned' || env === 'alignedat' || env === 'split' || env === 'gathered';
    const rowRanges = splitTopLevel(this.src, start, contentEnd, '\\\\');
    const rows = [];
    for (const rowRange of rowRanges) {
      if (this.src.slice(rowRange.start, rowRange.end).trim() === '') continue;
      const cellRanges = splitTopLevel(this.src, rowRange.start, rowRange.end, '&');
      const entries = [];
      for (const cellRange of cellRanges) {
        let s = cellRange.start;
        let e = cellRange.end;
        while (s < e && /\s/.test(this.src[s])) s += 1;
        while (e > s && /\s/.test(this.src[e - 1])) e -= 1;
        if (s >= e) this.error('empty_cell', 'Empty matrix cell', cellRange.start);
        const text = this.src.slice(s, e);
        const tokens = new Lexer(this.src, s, e, this.opts, this.depth + 1).run();
        if (alignLike && entries.length > 0 && /^[=<>≤≥≠≈]/.test(text)) {
          entries[entries.length - 1].tokens.push(...tokens);
        } else {
          entries.push({ tokens });
        }
      }
      const cells = entries.map((entry) => parseTokens(entry.tokens, this.childOpts(), this.depth + 1));
      rows.push(cells);
    }
    if (rows.length === 0) this.error('empty_matrix', `Environment "${env}" has no rows`, pos);
    const width = rows[0].length;
    if (rows.some((r) => r.length !== width)) this.error('ragged_matrix', 'Matrix rows must all have the same length', pos);
    this.i = after;
    this.push({ type: 'ir', node: { type: 'matrix', fence, rows }, pos, end: this.i });
  }
}

/** Split a source range on a delimiter at brace and environment depth zero. */
function splitTopLevel(src, start, end, delimiter) {
  const ranges = [];
  let depth = 0;
  let envDepth = 0;
  let segStart = start;
  let i = start;
  const isRowSep = delimiter === '\\\\';
  while (i < end) {
    const ch = src[i];
    if (ch === '\\') {
      if (isRowSep && src[i + 1] === '\\' && depth === 0 && envDepth === 0) {
        ranges.push({ start: segStart, end: i });
        i += 2;
        if (src[i] === '[') {
          let j = i + 1;
          while (j < end && src[j] !== ']') j += 1;
          i = j + 1;
        }
        segStart = i;
        continue;
      }
      if (src.startsWith('begin{', i + 1)) {
        const close = src.indexOf('}', i + 7);
        if (close >= 0 && close < end) {
          envDepth += 1;
          i = close + 1;
          continue;
        }
      }
      if (src.startsWith('end{', i + 1)) {
        const close = src.indexOf('}', i + 5);
        if (close >= 0 && close < end) {
          envDepth = Math.max(0, envDepth - 1);
          i = close + 1;
          continue;
        }
      }
      i += 2;
      continue;
    }
    if (ch === '{') depth += 1;
    else if (ch === '}') depth -= 1;
    else if (ch === delimiter && depth === 0 && envDepth === 0) {
      ranges.push({ start: segStart, end: i });
      i += 1;
      segStart = i;
      continue;
    }
    i += 1;
  }
  ranges.push({ start: segStart, end });
  return ranges;
}

function matchDerivativeTokens(numTokens, denTokens) {
  if (!numTokens.length || !denTokens.length) return null;
  const nt = numTokens;
  if (nt[0].type !== 'ident') return null;
  const rawNum = String(nt[0].raw ?? nt[0].value);
  if (rawNum === 'partial' || rawNum === '∂') {
    const bodyTokens = nt.slice(1);
    const dt = denTokens;
    if (!dt.length || dt[0].type !== 'ident') return null;
    const rawDen = String(dt[0].raw ?? dt[0].value);
    if (rawDen === 'partial' || rawDen === '∂') {
      if (dt.length !== 2) return null;
      const v = dt[1].type === 'ident' ? String(dt[1].raw ?? dt[1].value) : null;
      if (!v || [...v].length !== 1) return null;
      return { variable: canonicalSymbolName(v), orderTokens: null, bodyTokens: bodyTokens.length ? bodyTokens : null };
    }
    if (/^∂[\p{L}]$/u.test(rawDen) && dt.length === 1) {
      return { variable: canonicalSymbolName(rawDen.slice(1)), orderTokens: null, bodyTokens: bodyTokens.length ? bodyTokens : null };
    }
    return null;
  }
  if (rawNum !== 'd') return null;
  let orderTokens = null;
  if (nt.length === 1) orderTokens = null;
  else if (nt[1].type === 'op' && nt[1].value === '^') {
    orderTokens = nt.slice(2);
    if (!orderTokens.length) return null;
  } else return null;
  const dt = denTokens;
  if (dt[0].type !== 'ident') return null;
  const raw0 = dt[0].raw ?? dt[0].value;
  let variable = null;
  let idx = 0;
  if (/^d[\p{L}]$/u.test(raw0)) { variable = raw0.slice(1); idx = 1; }
  else if (raw0 === 'd' && dt[1] && dt[1].type === 'ident' && [...(dt[1].raw ?? dt[1].value)].length === 1) {
    variable = dt[1].raw ?? dt[1].value;
    idx = 2;
  } else return null;
  let denOrder = null;
  if (dt[idx] && dt[idx].type === 'op' && dt[idx].value === '^') {
    denOrder = dt.slice(idx + 1);
    if (!denOrder.length) return null;
    idx = dt.length;
  }
  if (idx !== dt.length) return null;
  return { variable: canonicalSymbolName(variable), orderTokens: orderTokens || denOrder || null, bodyTokens: null };
}

function extractLimitDirection(tokens) {
  const out = [...tokens];
  let direction = 'both';
  const n = out.length;
  if (n >= 2) {
    const last = out[n - 1];
    const prev = out[n - 2];
    if (last.type === 'group' && last.tokens.length === 1 && last.tokens[0].type === 'op'
      && (last.tokens[0].value === '+' || last.tokens[0].value === '-') && prev.type === 'op' && prev.value === '^') {
      direction = last.tokens[0].value === '+' ? 'right' : 'left';
      out.length -= 2;
      return { tokens: out, direction };
    }
    if (last.type === 'op' && (last.value === '+' || last.value === '-') && prev.type === 'op' && prev.value === '^' && n >= 3) {
      const before = out[n - 3];
      if (['num', 'ident', 'ir', 'group', 'rparen', 'rbracket', 'rangle'].includes(before.type)) {
        direction = last.value === '+' ? 'right' : 'left';
        out.length -= 2;
        return { tokens: out, direction };
      }
    }
    if (last.type === 'op' && (last.value === '+' || last.value === '-')
      && ['num', 'ident', 'ir', 'group', 'rparen', 'rbracket', 'rangle'].includes(prev.type)) {
      direction = last.value === '+' ? 'right' : 'left';
      out.pop();
    }
  }
  return { tokens: out, direction };
}

// ---------------------------------------------------------------------------
// Parser
// ---------------------------------------------------------------------------

function describeToken(t) {
  if (!t) return 'end of expression';
  switch (t.type) {
    case 'num': return `"${t.raw ?? t.value}"`;
    case 'ident': return `"${t.raw ?? t.value}"`;
    case 'op': case 'postfix': case 'rel': return `"${t.value}"`;
    case 'lparen': return '"("';
    case 'rparen': return '")"';
    case 'lbracket': return '"["';
    case 'rbracket': return '"]"';
    case 'langle': return '"⟨"';
    case 'rangle': return '"⟩"';
    case 'lbrace': return '"{"';
    case 'rbrace': return '"}"';
    case 'lfloor': return '"⌊"';
    case 'rfloor': return '"⌋"';
    case 'lceil': return '"⌈"';
    case 'rceil': return '"⌉"';
    case 'bar': return '"|"';
    case 'comma': return '","';
    case 'semicolon': return '";"';
    case 'group': return '"{…}"';
    case 'ir': return 'a sub-expression';
    case 'funcpow': return 'a function power';
    case 'funcsub': return 'a function with a subscript';
    case 'derivop': return 'a derivative operator';
    case 'bigop': return `"${t.op}"`;
    case 'rootop': return '"√"';
    default: return `"${t.type}"`;
  }
}

class Parser {
  constructor(tokens, opts, depth = 0) {
    this.tokens = tokens;
    this.i = 0;
    this.opts = opts;
    this.source = opts.source ?? null;
    this.depth = depth;
    this.maxDepth = opts.maxDepth ?? MAX_DEPTH;
    this.absDepth = 0;
    this.nesting = 0;
    this.functions = new Set(opts.functions || []);
    this.functionsLower = new Set([...this.functions].map((f) => String(f).toLowerCase()));
    this.variables = new Set(opts.variables || []);
  }

  childOpts() {
    return { ...this.opts, source: this.source };
  }

  peek(k = 0) {
    return this.tokens[this.i + k];
  }

  next() {
    return this.tokens[this.i++];
  }

  error(code, detail, tokOrPos) {
    let pos = 0;
    if (typeof tokOrPos === 'number') pos = tokOrPos;
    else if (tokOrPos && typeof tokOrPos.pos === 'number') pos = tokOrPos.pos;
    else if (this.source != null) pos = this.source.length;
    throw inputError(code, detail, this.source, pos);
  }

  parse() {
    if (this.depth > this.maxDepth) this.error('nesting_too_deep', 'Expression is nested too deeply', 0);
    if (this.tokens.length === 0) {
      throw inputError('empty_input', 'The expression is empty', this.source, 0);
    }
    const node = this.parseRelationList();
    const leftover = this.peek();
    if (leftover) this.error('unexpected_token', `Unexpected ${describeToken(leftover)}`, leftover);
    try {
      return canonicalize(node);
    } catch (err) {
      if (err && err.name === 'CalcInputError') throw err;
      throw inputError('invalid_expression', err?.message || 'Invalid expression', this.source, 0);
    }
  }

  parseRelationList() {
    const items = [this.parseRelation()];
    while (this.peek()?.type === 'comma') {
      this.next();
      const t = this.peek();
      if (!t) this.error('unexpected_end', 'Expected an expression after ","', this.source ? this.source.length : 0);
      items.push(this.parseRelation());
    }
    return items.length === 1 ? items[0] : { type: 'list', items };
  }

  parseRelation() {
    const left = this.parseAdd();
    const t = this.peek();
    if (t && t.type === 'rel') {
      this.next();
      const right = this.parseAdd();
      const nxt = this.peek();
      if (nxt && nxt.type === 'rel') {
        this.error('unexpected_relation', `Unexpected relation "${nxt.value}" (use parentheses for chained relations)`, nxt);
      }
      return { type: 'relation', op: t.value, left, right };
    }
    return left;
  }

  parseAdd() {
    let left = this.parseMul();
    for (;;) {
      const t = this.peek();
      if (!t || t.type !== 'op' || (t.value !== '+' && t.value !== '-')) break;
      this.next();
      const right = this.parseMul();
      left = { type: 'op', op: t.value, args: [left, right] };
    }
    return left;
  }

  parseMul() {
    let left = this.parseUnary();
    for (;;) {
      const t = this.peek();
      if (!t) break;
      if (t.type === 'op' && (t.value === '*' || t.value === '/')) {
        this.next();
        const right = this.parseUnary();
        left = { type: 'op', op: t.value, args: [left, right] };
        continue;
      }
      if (t.type === 'ident' && String(t.raw ?? t.value).toLowerCase() === 'mod') {
        this.next();
        const right = this.parseUnary();
        left = { type: 'op', op: 'mod', args: [left, right] };
        continue;
      }
      if (this.startsPrimary(t)) {
        if (t.type === 'num' && this.tokens[this.i - 1] && this.tokens[this.i - 1].type === 'num') {
          this.error('unexpected_token', 'Missing operator between numbers', t);
        }
        const right = this.parseUnary();
        left = { type: 'op', op: '*', args: [left, right] };
        continue;
      }
      break;
    }
    return left;
  }

  startsPrimary(t) {
    if (!t) return false;
    switch (t.type) {
      case 'num': case 'ident': case 'lparen': case 'lbracket': case 'langle':
      case 'lbrace': case 'lfloor': case 'lceil': case 'rootop': case 'ir':
      case 'funcpow': case 'bigop': case 'derivop': case 'group': case 'funcsub':
        return true;
      case 'bar':
        return this.absDepth === 0;
      default:
        return false;
    }
  }

  parseUnary() {
    const t = this.peek();
    if (t && t.type === 'op' && (t.value === '-' || t.value === '+')) {
      this.next();
      const arg = this.parseUnary();
      return t.value === '-' ? { type: 'neg', arg } : arg;
    }
    return this.parsePower();
  }

  parsePower() {
    const base = this.parsePostfix();
    const t = this.peek();
    if (t && t.type === 'op' && t.value === '^') {
      const n1 = this.peek(1);
      if (n1 && n1.type === 'postfix' && n1.value === '°') {
        this.next(); this.next();
        return { type: 'degree', arg: base };
      }
      if (n1 && n1.type === 'group' && n1.tokens.length === 1 && n1.tokens[0].type === 'postfix' && n1.tokens[0].value === '°') {
        this.next(); this.next();
        return { type: 'degree', arg: base };
      }
      this.next();
      const exponent = this.parseUnary();
      return { type: 'op', op: '^', args: [base, exponent] };
    }
    return base;
  }

  parsePostfix() {
    let node = this.parsePrimary();
    for (;;) {
      const t = this.peek();
      if (!t) break;
      if (t.type === 'postfix') {
        this.next();
        if (t.value === '!') node = { type: 'factorial', arg: node };
        else if (t.value === '%') node = { type: 'percent', arg: node };
        else if (t.value === '°') node = { type: 'degree', arg: node };
        continue;
      }
      if (t.type === 'op' && t.value === '_') {
        this.next();
        const subArg = this.parseScriptOperand();
        node = { type: 'sub', base: node, sub: subArg };
        continue;
      }
      break;
    }
    return node;
  }

  parseScriptOperand() {
    const t = this.peek();
    if (!t) this.error('unexpected_end', 'Expected a subscript', this.source ? this.source.length : 0);
    if (t.type === 'op' && (t.value === '-' || t.value === '+')) {
      this.next();
      const inner = this.parseScriptOperand();
      return t.value === '-' ? { type: 'neg', arg: inner } : inner;
    }
    if (t.type === 'group') {
      this.next();
      if (t.tokens.length === 0) this.error('empty_group', 'Empty subscript', t);
      const inner = parseTokens(t.tokens, this.childOpts(), this.depth + 1);
      return inner.type === 'list' ? { type: 'vector', items: inner.items } : inner;
    }
    if (t.type === 'lbrace') {
      this.next();
      const inner = this.parseRelation();
      this.expect('rbrace', 'Unclosed "{"', t);
      return inner.type === 'list' ? { type: 'vector', items: inner.items } : inner;
    }
    if (t.type === 'lparen') return this.parseParen();
    return this.parsePrimary();
  }

  expect(type, message, openTok) {
    const t = this.peek();
    if (!t) {
      const pos = this.source != null ? this.source.length : 0;
      throw inputError(type === 'rparen' || type === 'rbracket' || type === 'rbrace' || type === 'rangle'
        ? 'unclosed_bracket' : 'unexpected_end', message || `Expected "${type}"`, this.source, pos);
    }
    if (t.type !== type) {
      this.error('unexpected_token', `${message ? `${message}: ` : ''}unexpected ${describeToken(t)}`, t);
    }
    return this.next();
  }

  parsePrimary() {
    this.nesting += 1;
    if (this.nesting > this.maxDepth) {
      this.nesting -= 1;
      this.error('nesting_too_deep', 'Expression is nested too deeply', this.peek() || 0);
    }
    try {
      return this.parsePrimaryInner();
    } finally {
      this.nesting -= 1;
    }
  }

  parsePrimaryInner() {
    const t = this.peek();
    if (!t) {
      const pos = this.source != null ? this.source.length : 0;
      throw inputError('unexpected_end', 'Unexpected end of expression; an operand is missing', this.source, pos);
    }
    switch (t.type) {
      case 'num':
        this.next();
        return { type: 'num', value: t.value };
      case 'ident':
        this.next();
        return this.resolveIdent(t);
      case 'lparen':
        return this.parseParen();
      case 'lbracket':
        return this.parseBracket();
      case 'langle':
        return this.parseAngle();
      case 'lbrace': {
        this.next();
        if (this.peek()?.type === 'rbrace') this.error('empty_group', 'Empty braces are not an expression', t);
        const items = [this.parseRelation()];
        while (this.peek()?.type === 'comma') {
          const comma = this.next();
          if (this.peek()?.type === 'rbrace') this.error('unexpected_token', 'Expected an expression after ","', comma);
          items.push(this.parseRelation());
        }
        this.expect('rbrace', 'Unclosed "{"', t);
        return items.length === 1 ? items[0] : { type: 'list', items };
      }
      case 'lfloor': {
        this.next();
        if (this.peek()?.type === 'rfloor') this.error('empty_argument', 'Empty floor brackets', t);
        const inner = this.parseRelation();
        this.expect('rfloor', 'Unclosed "⌊"', t);
        return { type: 'call', name: 'floor', args: [inner] };
      }
      case 'lceil': {
        this.next();
        if (this.peek()?.type === 'rceil') this.error('empty_argument', 'Empty ceiling brackets', t);
        const inner = this.parseRelation();
        this.expect('rceil', 'Unclosed "⌈"', t);
        return { type: 'call', name: 'ceil', args: [inner] };
      }
      case 'bar':
        return this.parseAbsolute();
      case 'group': {
        this.next();
        if (t.tokens.length === 0) this.error('empty_group', 'Empty braces are not an expression', t);
        return parseTokens(t.tokens, this.childOpts(), this.depth + 1);
      }
      case 'ir':
        this.next();
        return t.node;
      case 'rootop':
        this.next();
        return this.parseRootOp(t);
      case 'funcpow':
        this.next();
        return this.parseFuncPow(t);
      case 'derivop':
        this.next();
        return this.parseDerivOp(t);
      case 'funcsub':
        this.next();
        return this.parseFuncSub(t);
      case 'bigop':
        this.next();
        return this.parseBigOp(t);
      default:
        this.error('unexpected_token', `Unexpected ${describeToken(t)}`, t);
    }
  }

  parseParen() {
    const open = this.next();
    if (this.peek()?.type === 'rparen') this.error('empty_parentheses', 'Empty parentheses are not an expression', open);
    const first = this.parseRelation();
    if (this.peek()?.type === 'comma') {
      const items = [first];
      while (this.peek()?.type === 'comma') {
        const comma = this.next();
        if (this.peek()?.type === 'rparen') this.error('unexpected_token', 'Expected an expression after ","', comma);
        items.push(this.parseRelation());
      }
      this.expect('rparen', 'Unclosed "("', open);
      return { type: 'vector', items };
    }
    this.expect('rparen', 'Unclosed "("', open);
    return first;
  }

  parseBracket() {
    const open = this.next();
    if (this.peek()?.type === 'rbracket') this.error('empty_brackets', 'Empty brackets are not an expression', open);
    const rows = [];
    let row = [];
    for (;;) {
      const t = this.peek();
      if (!t) this.error('unclosed_bracket', 'Unclosed "["', open);
      row.push(this.parseRelation());
      const sep = this.peek();
      if (!sep) this.error('unclosed_bracket', 'Unclosed "["', open);
      if (sep.type === 'comma') {
        this.next();
        if (this.peek()?.type === 'rbracket') this.error('unexpected_token', 'Expected an expression after ","', sep);
        continue;
      }
      if (sep.type === 'semicolon') {
        this.next();
        rows.push(row);
        row = [];
        if (this.peek()?.type === 'rbracket') this.error('unexpected_token', 'Expected an expression after ";"', sep);
        continue;
      }
      if (sep.type === 'rbracket') {
        this.next();
        rows.push(row);
        break;
      }
      this.error('unexpected_token', `Unexpected ${describeToken(sep)} in a matrix or vector`, sep);
    }
    if (rows.length === 1) {
      const only = rows[0];
      if (only.every((n) => n.type === 'vector')) {
        const lengths = new Set(only.map((v) => v.items.length));
        if (lengths.size > 1) this.error('ragged_matrix', 'Matrix rows must all have the same length', open);
        return { type: 'matrix', fence: 'bracket', rows: only.map((v) => v.items) };
      }
      return { type: 'vector', items: only };
    }
    const normalised = rows.map((r) => (r.length === 1 && r[0].type === 'vector' ? r[0].items : r));
    const lengths = new Set(normalised.map((r) => r.length));
    if (lengths.size > 1) this.error('ragged_matrix', 'Matrix rows must all have the same length', open);
    return { type: 'matrix', fence: 'bracket', rows: normalised };
  }

  parseAngle() {
    const open = this.next();
    if (this.peek()?.type === 'rangle') this.error('empty_vector', 'Empty vector', open);
    const items = [this.parseRelation()];
    while (this.peek()?.type === 'comma') {
      this.next();
      if (this.peek()?.type === 'rangle') this.error('unexpected_token', 'Expected an expression after ","', this.peek());
      items.push(this.parseRelation());
    }
    this.expect('rangle', 'Unclosed "⟨"', open);
    return { type: 'vector', items };
  }

  parseAbsolute() {
    const open = this.next();
    if (this.peek()?.type === 'bar') this.error('empty_absolute', 'Empty absolute-value bars', open);
    this.absDepth += 1;
    let inner;
    try {
      inner = this.parseRelation();
    } finally {
      this.absDepth -= 1;
    }
    this.expect('bar', 'Unclosed "|"', open);
    return { type: 'call', name: 'abs', args: [inner] };
  }

  parseRootOp(tok) {
    let index = tok.index != null ? { type: 'num', value: String(tok.index) } : null;
    if (index == null && this.peek()?.type === 'lbracket') {
      const open = this.next();
      index = this.parseRelation();
      this.expect('rbracket', 'Unclosed "["', open);
    }
    const arg = this.parseUnary();
    return { type: 'root', index, radicand: arg };
  }

  parseFuncPow(tok) {
    let args;
    if (this.peek()?.type === 'lparen') args = this.parseCallArgs(tok);
    else {
      const nxt = this.peek();
      const unaryOk = nxt && (nxt.type === 'op' && (nxt.value === '-' || nxt.value === '+'));
      if (!this.startsPrimary(nxt) && !unaryOk) {
        this.error('missing_argument', `Function ${tok.name} is missing its argument`, tok);
      }
      args = [this.parseUnary()];
    }
    const exponent = parseTokens(tok.expTokens, this.childOpts(), this.depth + 1);
    const info = FUNCTION_LOOKUP.get(tok.name.toLowerCase());
    this.checkArity(info ? info.name : tok.name, args, tok, info);
    if (exponent.type === 'num' && exponent.value === '-1') {
      const inv = INVERSE_FUNCTIONS[tok.name];
      if (inv) return { type: 'call', name: inv, args };
    }
    const name = info ? info.name : tok.name;
    return { type: 'op', op: '^', args: [{ type: 'call', name, args }, exponent] };
  }

  parseDerivOp(tok) {
    const order = tok.orderTokens && tok.orderTokens.length
      ? parseTokens(tok.orderTokens, this.childOpts(), this.depth + 1)
      : { type: 'num', value: '1' };
    const body = tok.bodyTokens && tok.bodyTokens.length
      ? parseTokens(tok.bodyTokens, this.childOpts(), this.depth + 1)
      : this.parseMul();
    return { type: 'derivative', variable: tok.variable, order, body };
  }

  parseFuncSub(tok) {
    const subTokens = tok.subTokens || [];
    const base = subTokens.length ? parseTokens(subTokens, this.childOpts(), this.depth + 1) : null;
    const args = this.parseFunctionArgs(tok.name, tok, FUNCTION_LOOKUP.get(tok.name.toLowerCase()));
    if (tok.name !== 'log') {
      this.error('unsupported_notation', `Function ${tok.name} with a subscript is not supported`, tok);
    }
    if (args.length !== 1) this.error('wrong_arity', 'log with a base subscript expects one argument', tok);
    return { type: 'call', name: 'log', args: [args[0], base] };
  }

  readScriptTokens(opTok) {
    const t = this.peek();
    if (!t) this.error('missing_limit', 'Expected a script after the operator', opTok);
    if (t.type === 'group') {
      this.next();
      if (t.tokens.length === 0) this.error('empty_group', 'Empty script', t);
      return t.tokens;
    }
    if (t.type === 'lbrace') {
      this.next();
      const inner = this.collectUntil('rbrace', t);
      this.expect('rbrace', 'Unclosed "{"', t);
      return inner;
    }
    if (t.type === 'lparen') {
      this.next();
      const inner = this.collectUntil('rparen', t);
      this.expect('rparen', 'Unclosed "("', t);
      return inner;
    }
    if (t.type === 'num' || t.type === 'ident' || t.type === 'ir') {
      this.next();
      return [t];
    }
    this.error('unexpected_token', `Unexpected ${describeToken(t)} after a script`, t);
    return [];
  }

  collectUntil(closeType, openTok) {
    const out = [];
    let depth = 0;
    for (;;) {
      const t = this.peek();
      if (!t) this.error('unclosed_bracket', 'Unclosed group', openTok);
      if (depth === 0 && t.type === closeType) break;
      if (t.type === 'lparen' || t.type === 'lbracket' || t.type === 'lbrace') depth += 1;
      else if (t.type === 'rparen' || t.type === 'rbracket' || t.type === 'rbrace') depth -= 1;
      out.push(this.next());
    }
    return out;
  }

  parseBigOp(tok) {
    const opChar = tok.op;
    let subTokens = tok.subTokens ?? null;
    let supTokens = tok.supTokens ?? null;
    for (let guard = 0; guard < 4; guard++) {
      const t = this.peek();
      if (t && t.type === 'op' && t.value === '_' && subTokens == null) {
        this.next();
        subTokens = this.readScriptTokens(tok);
        continue;
      }
      if (t && t.type === 'op' && t.value === '^' && supTokens == null) {
        this.next();
        supTokens = this.readScriptTokens(tok);
        continue;
      }
      break;
    }
    if (opChar === 'lim' || opChar === '→') {
      if (!subTokens || !subTokens.length) {
        this.error('missing_limit', 'A limit needs a subscript such as x -> 0', tok);
      }
      const { tokens: cleanTokens, direction } = extractLimitDirection(subTokens);
      let relNode;
      try {
        relNode = parseTokens(cleanTokens, this.childOpts(), this.depth + 1);
      } catch (err) {
        this.error('invalid_limit', 'Limit subscript must have the form x -> a', tok);
      }
      if (!relNode || relNode.type !== 'relation' || relNode.op !== '->' || relNode.left.type !== 'sym') {
        this.error('invalid_limit', 'Limit subscript must have the form x -> a', tok);
      }
      const body = this.parseMul();
      return { type: 'limit', variable: relNode.left.name, target: relNode.right, direction, body };
    }
    const subNode = subTokens && subTokens.length ? parseTokens(subTokens, this.childOpts(), this.depth + 1) : null;
    const supNode = supTokens && supTokens.length ? parseTokens(supTokens, this.childOpts(), this.depth + 1) : null;
    if (opChar === '∫') {
      const { integrand, variable } = this.scanIntegral(tok);
      return { type: 'integral', lower: subNode, upper: supNode, variable, integrand };
    }
    if (opChar === '∑' || opChar === '∏') {
      const body = this.parseMul();
      return { type: opChar === '∑' ? 'sum' : 'product', lower: subNode, upper: supNode, variable: null, body };
    }
    this.error('unsupported_operator', `Unsupported operator "${opChar}"`, tok);
    return null;
  }

  scanIntegral(opTok) {
    const toks = this.tokens;
    let depth = 0;
    let j = this.i;
    let diff = null;
    for (; j < toks.length; j++) {
      const t = toks[j];
      if (t.type === 'lparen' || t.type === 'lbracket' || t.type === 'lbrace') { depth += 1; continue; }
      if (t.type === 'rparen' || t.type === 'rbracket' || t.type === 'rbrace') {
        if (depth === 0) break;
        depth -= 1;
        continue;
      }
      if (depth > 0) continue;
      if (t.type === 'comma' || t.type === 'semicolon' || t.type === 'rel') break;
      if (t.type === 'ident') {
        const raw = String(t.raw ?? t.value);
        if (/^d[\p{L}]$/u.test(raw)) {
          diff = { variable: canonicalSymbolName(raw.slice(1)), start: j, end: j + 1 };
          break;
        }
        if (raw === 'd') {
          const nxt = toks[j + 1];
          if (nxt && nxt.type === 'ident') {
            const raw2 = String(nxt.raw ?? nxt.value);
            if ([...raw2].length === 1) {
              diff = { variable: canonicalSymbolName(raw2), start: j, end: j + 2 };
              break;
            }
          }
        }
      }
    }
    const integrandEnd = diff ? diff.start : j;
    const integrandTokens = toks.slice(this.i, integrandEnd);
    this.i = diff ? diff.end : j;
    if (integrandTokens.length === 0) {
      if (!diff) this.error('missing_integrand', 'The integral has no integrand', opTok);
      return { integrand: { type: 'num', value: '1' }, variable: diff.variable };
    }
    const integrand = parseTokens(integrandTokens, this.childOpts(), this.depth + 1);
    return { integrand, variable: diff ? diff.variable : null };
  }

  parseCallArgs(fnTok) {
    const open = this.expect('lparen', 'Expected "("', fnTok);
    if (this.peek()?.type === 'rparen') {
      this.next();
      return [];
    }
    const args = [this.parseRelation()];
    while (this.peek()?.type === 'comma') {
      const comma = this.next();
      if (this.peek()?.type === 'rparen') this.error('unexpected_token', 'Expected an expression after ","', comma);
      args.push(this.parseRelation());
    }
    this.expect('rparen', 'Unclosed "("', open);
    return args;
  }

  checkArity(name, args, tok, info) {
    const meta = info ? info.meta : FUNCTION_TABLE[name];
    if (!meta) return;
    if (args.length < meta.min || args.length > meta.max) {
      const expected = meta.min === meta.max
        ? `${meta.min}`
        : `${meta.min} to ${meta.max === Infinity ? 'many' : meta.max}`;
      this.error('wrong_arity', `Function ${name} expects ${expected} argument${meta.max === 1 ? '' : 's'}, got ${args.length}`, tok);
    }
  }

  makeCall(name, args, tok, info) {
    const canonicalName = info ? info.name : name;
    this.checkArity(canonicalName, args, tok, info);
    return { type: 'call', name: canonicalName, args };
  }

  resolveIdent(tok) {
    const raw = String(tok.raw ?? tok.value);
    if (GREEK_TO_NAME[raw]) return { type: 'sym', name: GREEK_TO_NAME[raw] };
    const lower = raw.toLowerCase();
    const fnInfo = FUNCTION_LOOKUP.get(lower);
    const isUserFunction = this.functions.has(raw) || this.functionsLower.has(lower);
    if (fnInfo || isUserFunction) {
      const name = fnInfo ? fnInfo.name : raw;
      if (this.peek()?.type === 'op' && this.peek().value === '^') {
        this.next();
        const expTokens = this.readScriptTokens(tok);
        const exponent = parseTokens(expTokens, this.childOpts(), this.depth + 1);
        const args = this.parseFunctionArgs(name, tok, fnInfo);
        this.checkArity(name, args, tok, fnInfo);
        if (exponent.type === 'num' && exponent.value === '-1') {
          const inv = INVERSE_FUNCTIONS[name];
          if (inv) return { type: 'call', name: inv, args };
        }
        return { type: 'op', op: '^', args: [{ type: 'call', name, args }, exponent] };
      }
      if (this.peek()?.type === 'op' && this.peek().value === '_' && name === 'log') {
        this.next();
        const subTokens = this.readScriptTokens(tok);
        const base = parseTokens(subTokens, this.childOpts(), this.depth + 1);
        const args = this.parseFunctionArgs(name, tok, fnInfo);
        if (args.length !== 1) this.error('wrong_arity', 'log with a base subscript expects one argument', tok);
        return { type: 'call', name: 'log', args: [args[0], base] };
      }
      const args = this.parseFunctionArgs(name, tok, fnInfo);
      return this.makeCall(name, args, tok, fnInfo);
    }
    const constant = constantName(raw);
    if (constant) return { type: 'sym', name: constant };
    if (this.variables.has(raw) || this.variables.has(lower)) return { type: 'sym', name: raw };
    if (raw.length === 1) {
      if (this.peek()?.type === 'lparen' && 'fghFGH'.includes(raw)) {
        const args = this.parseCallArgs(tok);
        return this.makeCall(raw, args, tok, null);
      }
      return { type: 'sym', name: raw };
    }
    if (this.peek()?.type === 'lparen') {
      const args = this.parseCallArgs(tok);
      return this.makeCall(raw, args, tok, null);
    }
    const letters = [...raw];
    let node = { type: 'sym', name: GREEK_TO_NAME[letters[0]] || letters[0] };
    for (let k = 1; k < letters.length; k++) {
      node = { type: 'op', op: '*', args: [node, { type: 'sym', name: GREEK_TO_NAME[letters[k]] || letters[k] }] };
    }
    return node;
  }

  parseFunctionArgs(name, tok, fnInfo) {
    if (this.peek()?.type === 'lparen') return this.parseCallArgs(tok);
    if (fnInfo && fnInfo.meta.implicit) {
      const nxt = this.peek();
      const unaryOk = nxt && nxt.type === 'op' && (nxt.value === '-' || nxt.value === '+');
      if (!this.startsPrimary(nxt) && !unaryOk) {
        this.error('missing_argument', `Function ${name} is missing its argument`, tok);
      }
      return [this.parseUnary()];
    }
    this.error('missing_parens', `Function ${name} requires parentheses, for example ${name}(…)`, tok);
    return [];
  }
}

function takeScriptToken(tokens, index) {
  const t = tokens[index];
  if (!t) return null;
  if (t.type === 'group') return { tokens: [t], next: index + 1 };
  if (t.type === 'num' || t.type === 'ident' || t.type === 'ir') return { tokens: [t], next: index + 1 };
  if (t.type === 'op' && (t.value === '-' || t.value === '+')) {
    const n = tokens[index + 1];
    if (n && (n.type === 'num' || n.type === 'ident' || n.type === 'ir' || n.type === 'group')) {
      return { tokens: [t, n], next: index + 2 };
    }
  }
  return null;
}

/**
 * Recognise plain-text derivative operators: d/dx, d^2/dx^2, d/dt, …
 * The pattern is rewritten into a single derivop token before parsing.
 */
function rewriteDerivativeTokens(tokens) {
  let changed = false;
  const out = [];
  for (let i = 0; i < tokens.length;) {
    const t = tokens[i];
    if (t && t.type === 'ident' && String(t.raw ?? t.value) === 'partial') {
      let j = i + 1;
      let depth = 0;
      while (j < tokens.length) {
        const tk = tokens[j];
        if (tk.type === 'lparen' || tk.type === 'lbracket' || tk.type === 'lbrace') depth += 1;
        else if (tk.type === 'rparen' || tk.type === 'rbracket' || tk.type === 'rbrace') {
          if (depth === 0) break;
          depth -= 1;
        } else if (depth === 0 && tk.type === 'op' && tk.value === '/') break;
        j += 1;
      }
      if (j > i + 1 && tokens[j] && tokens[j].type === 'op' && tokens[j].value === '/') {
        const bodyTokens = tokens.slice(i + 1, j);
        const dTok = tokens[j + 1];
        let variable = null;
        let k = j + 1;
        if (dTok && dTok.type === 'ident') {
          const raw0 = String(dTok.raw ?? dTok.value);
          if (raw0 === 'partial' && tokens[j + 2] && tokens[j + 2].type === 'ident') {
            const raw1 = String(tokens[j + 2].raw ?? tokens[j + 2].value);
            if ([...raw1].length === 1) { variable = canonicalSymbolName(raw1); k = j + 3; }
          } else if (/^∂[\p{L}]$/u.test(raw0)) {
            variable = canonicalSymbolName(raw0.slice(1));
            k = j + 2;
          }
        }
        if (variable) {
          out.push({ type: 'derivop', variable, orderTokens: null, bodyTokens, pos: t.pos, end: tokens[k - 1]?.end ?? t.end });
          i = k;
          changed = true;
          continue;
        }
      }
    }
    if (t && t.type === 'ident' && String(t.raw ?? t.value) === 'd') {
      let j = i + 1;
      let numOrder = null;
      let ok = true;
      if (tokens[j] && tokens[j].type === 'op' && tokens[j].value === '^') {
        const s = takeScriptToken(tokens, j + 1);
        if (s) { numOrder = s.tokens; j = s.next; } else ok = false;
      }
      if (ok && tokens[j] && tokens[j].type === 'op' && tokens[j].value === '/') {
        j += 1;
        let variable = null;
        const dTok = tokens[j];
        if (dTok && dTok.type === 'ident') {
          const raw0 = String(dTok.raw ?? dTok.value);
          const m = /^d(\p{L})$/u.exec(raw0);
          if (m) { variable = canonicalSymbolName(m[1]); j += 1; }
          else if (raw0 === 'd' && tokens[j + 1] && tokens[j + 1].type === 'ident') {
            const raw1 = String(tokens[j + 1].raw ?? tokens[j + 1].value);
            if ([...raw1].length === 1) { variable = canonicalSymbolName(raw1); j += 2; }
          }
        }
        if (variable) {
          let denOrder = null;
          if (tokens[j] && tokens[j].type === 'op' && tokens[j].value === '^') {
            const s = takeScriptToken(tokens, j + 1);
            if (s) { denOrder = s.tokens; j = s.next; }
          }
          out.push({ type: 'derivop', variable, orderTokens: numOrder || denOrder || null, pos: t.pos, end: tokens[j - 1]?.end ?? t.end });
          i = j;
          changed = true;
          continue;
        }
      }
    }
    out.push(t);
    i += 1;
  }
  return changed ? out : tokens;
}

/** Parse a token stream produced by the text lexer or the editor AST bridge. */
export function parseTokens(tokens, opts = {}, depth = 0) {
  const normalised = normaliseOptions(opts);
  const rewritten = rewriteDerivativeTokens(tokens);
  const parser = new Parser(rewritten, normalised, depth);
  return parser.parse();
}

// ---------------------------------------------------------------------------
// Public entry points
// ---------------------------------------------------------------------------

function stripDelimiters(text) {
  const src = String(text ?? '');
  let start = 0;
  let end = src.length;
  const trimmedStart = (() => { let i = 0; while (i < src.length && /\s/.test(src[i])) i += 1; return i; })();
  let trimmedEnd = src.length;
  while (trimmedEnd > trimmedStart && /\s/.test(src[trimmedEnd - 1])) trimmedEnd -= 1;
  const inner = src.slice(trimmedStart, trimmedEnd);
  const wrap = (open, close) => {
    if (inner.startsWith(open) && inner.endsWith(close) && inner.length >= open.length + close.length) {
      start = trimmedStart + open.length;
      end = trimmedEnd - close.length;
      return true;
    }
    return false;
  };
  if (wrap('$$', '$$')) return { start, end };
  if (wrap('$', '$')) return { start, end };
  if (wrap('\\(', '\\)')) return { start, end };
  if (wrap('\\[', '\\]')) return { start, end };
  return { start: 0, end: src.length };
}

/** Tokenise calculator input (plain text, LaTeX or a mix). */
export function tokenizeCalculatorInput(text, opts = {}) {
  const source = String(text ?? '');
  const options = normaliseOptions(opts);
  if (source.length > options.maxLength) {
    throw inputError('input_too_long', `Input exceeds ${options.maxLength} characters`, source, options.maxLength);
  }
  const { start, end } = stripDelimiters(source);
  const lexer = new Lexer(source, start, end, options, 0);
  return lexer.run();
}

/** Parse calculator input into canonical IR. */
export function parseCalculatorInput(text, opts = {}) {
  const source = String(text ?? '');
  const options = normaliseOptions(opts);
  if (source.length > options.maxLength) {
    throw inputError('input_too_long', `Input exceeds ${options.maxLength} characters`, source, options.maxLength);
  }
  const { start, end } = stripDelimiters(source);
  const lexer = new Lexer(source, start, end, options, 0);
  const tokens = lexer.run();
  return parseTokens(tokens, { ...options, source }, 0);
}

/** Non-throwing wrapper around parseCalculatorInput. */
export function tryParseCalculatorInput(text, opts = {}) {
  try {
    return { ok: true, value: parseCalculatorInput(text, opts) };
  } catch (err) {
    const error = typeof err?.toJSON === 'function'
      ? err.toJSON()
      : { name: err?.name || 'Error', code: err?.code || 'invalid_expression', message: String(err?.message || err) };
    return { ok: false, error };
  }
}

/** Canonical plain-text form of any calculator input. */
export function normalizeCalculatorInput(text, opts = {}) {
  return toCanonicalText(parseCalculatorInput(text, opts));
}

/** Rough format probe: 'latex', 'mixed' or 'plain'. */
export function detectInputFormat(text) {
  const src = String(text ?? '');
  const hasLatex = /\\[A-Za-z]+|\\[{}\\]|\$\$?[^$]+\$\$?|\\\(|\\\[/.test(src);
  if (!hasLatex) return 'plain';
  const withoutCommands = src.replace(/\\[A-Za-z]+/g, '').replace(/\$+/g, '');
  return /[0-9A-Za-z]/.test(withoutCommands) ? 'mixed' : 'latex';
}

export { isFunctionName };

export default {
  tokenizeCalculatorInput, parseTokens, parseCalculatorInput, tryParseCalculatorInput,
  normalizeCalculatorInput, detectInputFormat,
};
