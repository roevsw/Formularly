/**
 * Tokenizer and recursive-descent parser for calculator-style mathematics.
 *
 * Accepted input includes plain text (`2x^2 - 5x + 6 = 0`), Unicode operators
 * (`×`, `÷`, `−`, `√`, `π`, superscripts), and a practical LaTeX subset
 * (`\frac{1}{2}`, `\sqrt{x}`, `\sqrt[3]{x}`, `x^{2}`, `\left(...\right)`,
 * `\begin{cases}...\end{cases}`).  Parsing is purely syntactic: no `eval`,
 * no `Function`, no host objects.
 */

import * as A from './ast.js';
import * as R from './rational.js';

export class ParseError extends Error {
  constructor(message, position = 0, source = '', code = 'parse_error') {
    super(message);
    this.name = 'ParseError';
    this.code = code;
    this.position = position;
    this.source = source;
    const info = locate(source, position);
    this.line = info.line;
    this.column = info.column;
    this.lineText = info.lineText;
    this.snippet = info.snippet;
  }

  toJSON() {
    return {
      name: this.name,
      code: this.code,
      message: this.message,
      position: this.position,
      line: this.line,
      column: this.column,
      snippet: this.snippet,
    };
  }
}

function locate(source, position) {
  const src = String(source ?? '');
  const pos = Math.max(0, Math.min(Number.isFinite(position) ? position : 0, src.length));
  const before = src.slice(0, pos);
  const line = before.split('\n').length;
  const lineStart = src.lastIndexOf('\n', pos - 1) + 1;
  let lineEnd = src.indexOf('\n', pos);
  if (lineEnd < 0) lineEnd = src.length;
  const lineText = src.slice(lineStart, lineEnd);
  const column = pos - lineStart + 1;
  const snippet = `${lineText}\n${' '.repeat(Math.max(0, column - 1))}^`;
  return { line, column, lineText, snippet };
}

const SUPERSCRIPTS = {
  '⁰': '0', '¹': '1', '²': '2', '³': '3', '⁴': '4', '⁵': '5', '⁶': '6', '⁷': '7', '⁸': '8', '⁹': '9',
  '⁻': '-', '⁺': '+', '⁼': '=', '⁽': '(', '⁾': ')', 'ⁿ': 'n', 'ⁱ': 'i',
  'ᵃ': 'a', 'ᵇ': 'b', 'ᶜ': 'c', 'ᵈ': 'd', 'ᵏ': 'k', 'ˣ': 'x', 'ʸ': 'y', 'ᶻ': 'z',
};

const SUBSCRIPTS = {
  '₀': '0', '₁': '1', '₂': '2', '₃': '3', '₄': '4', '₅': '5', '₆': '6', '₇': '7', '₈': '8', '₉': '9',
  '₊': '+', '₋': '-', '₌': '=', '₍': '(', '₎': ')',
  'ₐ': 'a', 'ₑ': 'e', 'ₒ': 'o', 'ₓ': 'x', 'ₕ': 'h', 'ₖ': 'k', 'ₗ': 'l', 'ₘ': 'm', 'ₙ': 'n',
  'ₚ': 'p', 'ₛ': 's', 'ₜ': 't', 'ᵢ': 'i', 'ⱼ': 'j',
};

const GREEK_CMDS = {
  alpha: 'α', beta: 'β', gamma: 'γ', delta: 'δ', epsilon: 'ε', varepsilon: 'ε', zeta: 'ζ',
  eta: 'η', theta: 'θ', vartheta: 'θ', iota: 'ι', kappa: 'κ', lambda: 'λ', mu: 'μ', nu: 'ν',
  xi: 'ξ', omicron: 'ο', rho: 'ρ', varrho: 'ρ', sigma: 'σ', varsigma: 'ς', tau: 'τ',
  upsilon: 'υ', phi: 'φ', varphi: 'φ', chi: 'χ', psi: 'ψ', omega: 'ω',
  Gamma: 'Γ', Delta: 'Δ', Theta: 'Θ', Lambda: 'Λ', Xi: 'Ξ', Sigma: 'Σ', Upsilon: 'Υ',
  Phi: 'Φ', Psi: 'Ψ', Omega: 'Ω',
};

export const FUNCTION_ALIASES = Object.freeze({
  sin: 'sin', cos: 'cos', tan: 'tan', cot: 'cot', sec: 'sec', csc: 'csc',
  asin: 'asin', arcsin: 'asin', acos: 'acos', arccos: 'acos', atan: 'atan', arctan: 'atan',
  acot: 'acot', arccot: 'acot', asec: 'asec', arcsec: 'asec', acsc: 'acsc', arccsc: 'acsc',
  sinh: 'sinh', cosh: 'cosh', tanh: 'tanh', coth: 'coth', sech: 'sech', csch: 'csch',
  asinh: 'asinh', arcsinh: 'asinh', acosh: 'acosh', arccosh: 'acosh', atanh: 'atanh', arctanh: 'atanh',
  exp: 'exp', ln: 'ln', log: 'log', log10: 'log10', log2: 'log2', lg: 'log10',
  sqrt: 'sqrt', cbrt: 'cbrt', root: 'root', root4: 'root4', abs: 'abs',
  sign: 'sign', sgn: 'sign', floor: 'floor', ceil: 'ceil', ceiling: 'ceil', round: 'round',
  factorial: 'factorial', gamma: 'gamma', ncr: 'nCr', npr: 'nPr',
  gcd: 'gcd', lcm: 'lcm', mod: 'mod', min: 'min', max: 'max',
  re: 're', im: 'im', conj: 'conj', conjugate: 'conj', arg: 'arg',
});

export const KNOWN_FUNCTIONS = new Set(Object.values(FUNCTION_ALIASES));

function canonicalFunctionName(name) {
  if (Object.prototype.hasOwnProperty.call(FUNCTION_ALIASES, name)) return FUNCTION_ALIASES[name];
  const lower = name.toLowerCase();
  if (Object.prototype.hasOwnProperty.call(FUNCTION_ALIASES, lower)) return FUNCTION_ALIASES[lower];
  return null;
}

const CONSTANT_NAMES = new Map([
  ['pi', 'pi'], ['Pi', 'pi'], ['PI', 'pi'], ['π', 'pi'],
  ['e', 'e'], ['E', 'e'],
  ['i', 'i'],
]);

function isLetter(ch) {
  return !!ch && /\p{L}/u.test(ch);
}
function isDigit(ch) {
  return !!ch && ch >= '0' && ch <= '9';
}
function isAlnum(ch) {
  return isLetter(ch) || isDigit(ch);
}

const NUMBER_RE = /^(?:0[xX][0-9a-fA-F]+|0[bB][01]+|0[oO][0-7]+|(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)/;

/**
 * Convert input text into tokens.  Each token carries its character span in
 * the original source so errors can point at the exact input location.
 */
export function tokenize(input, opts = {}) {
  const source = String(input ?? '');
  const latex = opts.latex ?? /\\[A-Za-z]/.test(source);
  const tokens = [];
  let i = 0;

  const push = (type, value, pos, end = pos + 1, extra = null) => {
    const tok = { type, value, pos, end };
    if (extra) Object.assign(tok, extra);
    tokens.push(tok);
  };

  const readRawGroup = () => {
    // Assumes source[i] === '{'; returns the raw contents and advances past '}'.
    if (source[i] !== '{') return null;
    let depth = 0;
    let start = i + 1;
    for (; i < source.length; i += 1) {
      if (source[i] === '{') depth += 1;
      else if (source[i] === '}') {
        depth -= 1;
        if (depth === 0) {
          const content = source.slice(start, i);
          i += 1;
          return content;
        }
      }
    }
    throw new ParseError("Missing closing '}'", start - 1, source);
  };

  while (i < source.length) {
    const ch = source[i];
    const pos = i;

    if (/\s/.test(ch)) { i += 1; continue; }

    // Numbers (including 0x/0b/0o integer literals).
    if (isDigit(ch) || (ch === '.' && isDigit(source[i + 1]))) {
      const m = NUMBER_RE.exec(source.slice(i));
      if (!m) throw new ParseError(`Invalid number starting at position ${i}`, i, source);
      push('num', m[0], pos, i + m[0].length);
      i += m[0].length;
      continue;
    }

    // LaTeX commands.
    if (ch === '\\') {
      if (i + 1 >= source.length) throw new ParseError('Trailing backslash', i, source);
      const next = source[i + 1];
      if (isLetter(next)) {
        let j = i + 1;
        while (j < source.length && /[A-Za-z]/.test(source[j])) j += 1;
        const name = source.slice(i + 1, j);
        i = j;
        const lower = name.toLowerCase();
        // Spacing and sizing commands carry no mathematical content.
        if (['quad', 'qquad', 'displaystyle', 'textstyle', 'scriptstyle', 'limits', 'nolimits', 'big', 'Big', 'bigg', 'Bigg', 'bigl', 'bigr', 'Bigl', 'Bigr'].includes(name)) {
          continue;
        }
        if (name === 'left' || name === 'right') {
          // Skip an immediately following '.' delimiter (invisible fence).
          if (source[i] === '.') i += 1;
          continue;
        }
        if (name === 'frac' || name === 'dfrac' || name === 'tfrac' || name === 'cfrac') {
          push('cmd', 'frac', pos, i);
          continue;
        }
        if (name === 'sqrt') { push('cmd', 'sqrt', pos, i); continue; }
        if (name === 'cdot' || name === 'times' || name === 'ast') { push('op', '*', pos, i); continue; }
        if (name === 'div') { push('op', '/', pos, i); continue; }
        if (name === 'pm') { push('op', 'pm', pos, i); continue; }
        if (name === 'mp') { push('op', 'mp', pos, i); continue; }
        if (name === 'le' || name === 'leq') { push('op', '<=', pos, i); continue; }
        if (name === 'ge' || name === 'geq') { push('op', '>=', pos, i); continue; }
        if (name === 'ne' || name === 'neq') { push('op', '!=', pos, i); continue; }
        if (name === 'lvert' || name === 'rvert' || name === 'vert' || name === 'lVert' || name === 'rVert' || name === 'Vert') {
          push('op', '|', pos, i); continue;
        }
        if (name === 'pi') { push('ident', 'pi', pos, i); continue; }
        if (name === 'infty' || name === 'infinity') { push('ident', 'inf', pos, i); continue; }
        if (name === 'operatorname' || name === 'mathrm' || name === 'mathit' || name === 'mathbf' || name === 'mathsf' || name === 'texttt' || name === 'text' || name === 'textrm') {
          while (i < source.length && /\s/.test(source[i])) i += 1;
          const raw = readRawGroup();
          if (raw === null) throw new ParseError(`Expected '{...}' after \\${name}`, pos, source);
          const content = raw.trim();
          if (!content) throw new ParseError(`Empty argument to \\${name}`, pos, source);
          push('ident', content.replace(/\s+/g, ''), pos, i);
          continue;
        }
        if (name === 'begin' || name === 'end') {
          const raw = readRawGroup();
          throw new ParseError(`The ${name}{${raw ?? ''}} environment is only supported at the top level of a system of equations`, pos, source);
        }
        if (Object.prototype.hasOwnProperty.call(GREEK_CMDS, name)) {
          push('ident', GREEK_CMDS[name], pos, i);
          continue;
        }
        const fn = canonicalFunctionName(name);
        if (fn) { push('ident', fn, pos, i, { fn: true }); continue; }
        throw new ParseError(`Unknown LaTeX command '\\${name}'`, pos, source);
      }
      // Single-character commands and escaped symbols.
      const sym = next;
      if (sym === '\\') throw new ParseError('Unexpected line break inside an expression', pos, source);
      if ([',', ';', ':', '!', ' '].includes(sym)) { i += 2; continue; }
      if (sym === '{') { push('op', '(', pos, pos + 2); i += 2; continue; }
      if (sym === '}') { push('op', ')', pos, pos + 2); i += 2; continue; }
      if (sym === '|') { push('op', '|', pos, pos + 2); i += 2; continue; }
      if (sym === '%') { push('op', '%', pos, pos + 2); i += 2; continue; }
      throw new ParseError(`Unknown LaTeX command '\\${sym}'`, pos, source);
    }

    // Unicode superscript runs become an explicit power.
    if (SUPERSCRIPTS[ch]) {
      let run = '';
      while (i < source.length && SUPERSCRIPTS[source[i]]) { run += SUPERSCRIPTS[source[i]]; i += 1; }
      push('op', '^', pos, pos + 1);
      if (/^[+-]?\d+$/.test(run)) {
        push('num', run, pos, i);
      } else if (run.length === 1 && isLetter(run)) {
        push('ident', run, pos, i);
      } else {
        // Insert a parenthesised token group for anything more complex.
        tokens.push({ type: 'op', value: '(', pos, end: pos });
        for (const c of run) {
          if (isDigit(c)) tokens.push({ type: 'num', value: c, pos, end: pos });
          else if (isLetter(c)) tokens.push({ type: 'ident', value: c, pos, end: pos });
          else tokens.push({ type: 'op', value: c, pos, end: pos });
        }
        tokens.push({ type: 'op', value: ')', pos, end: pos });
      }
      continue;
    }

    // Identifiers (Unicode letters included), optional subscripts.
    if (isLetter(ch) || ch === '_') {
      let j = i;
      let word = '';
      while (j < source.length && isLetter(source[j])) { word += source[j]; j += 1; }
      if (!word) throw new ParseError("Unexpected '_'", i, source);
      // Subscript: x_1, x_{1}, x₁
      let suffix = '';
      if (j < source.length && source[j] === '_') {
        j += 1;
        if (source[j] === '{') {
          const close = source.indexOf('}', j + 1);
          if (close < 0) throw new ParseError("Missing '}' in subscript", j, source);
          suffix = source.slice(j + 1, close);
          j = close + 1;
        } else {
          let sub = '';
          while (j < source.length && isAlnum(source[j])) { sub += source[j]; j += 1; }
          if (!sub) throw new ParseError('Subscript is missing its label', i, source);
          suffix = sub;
        }
      } else if (j < source.length && SUBSCRIPTS[source[j]]) {
        let sub = '';
        while (j < source.length && SUBSCRIPTS[source[j]]) { sub += SUBSCRIPTS[source[j]]; j += 1; }
        suffix = sub;
      }
      i = j;

      let pieces = [word];
      const knownConst = CONSTANT_NAMES.has(word);
      const knownFn = canonicalFunctionName(word);
      if (latex && !knownConst && !knownFn && word.length > 1 && /^[A-Za-z]+$/.test(word)) {
        // In LaTeX, adjacent letters are separate factors (xy means x*y),
        // except a leading function name such as sinx -> sin(x).
        pieces = [];
        let rest = word;
        while (rest.length > 0) {
          let matched = null;
          for (let len = Math.min(rest.length, 12); len >= 1; len -= 1) {
            const head = rest.slice(0, len);
            if (head.length > 1 && (canonicalFunctionName(head) || head === 'pi')) { matched = head; break; }
          }
          if (matched) {
            pieces.push(matched);
            rest = rest.slice(matched.length);
          } else {
            pieces.push(rest[0]);
            rest = rest.slice(1);
          }
        }
      }
      for (let k = 0; k < pieces.length; k += 1) {
        const isLast = k === pieces.length - 1;
        push('ident', pieces[k] + (isLast && suffix ? `_${suffix}` : ''), pos, i);
      }
      continue;
    }

    // Unicode operators and delimiters.
    const single = {
      '×': 'op', '·': 'op', '⋅': 'op', '∙': 'op', '÷': 'op', '−': 'op', '–': 'op', '—': 'op',
      '＋': 'op', '（': 'op', '）': 'op', '，': 'op', '；': 'op', '＝': 'op', '≤': 'op', '≥': 'op', '≠': 'op',
    };
    if (single[ch]) {
      const map = { '×': '*', '·': '*', '⋅': '*', '∙': '*', '÷': '/', '−': '-', '–': '-', '—': '-', '＋': '+', '（': '(', '）': ')', '，': ',', '；': ';', '＝': '=', '≤': '<=', '≥': '>=', '≠': '!=' };
      if (ch === '−' || ch === '–' || ch === '—') push('op', '-', pos, pos + 1);
      else push('op', map[ch], pos, pos + 1);
      i += 1;
      continue;
    }
    if (ch === '√') { push('cmd', 'sqrt', pos, pos + 1); i += 1; continue; }
    if (ch === '∛') { push('cmd', 'cbrt', pos, pos + 1); i += 1; continue; }
    if (ch === '∜') { push('cmd', 'root4', pos, pos + 1); i += 1; continue; }
    if (ch === '°') { push('op', 'deg', pos, pos + 1); i += 1; continue; }
    if (ch === 'π') { push('ident', 'π', pos, pos + 1); i += 1; continue; }
    if (ch === '∞') { push('ident', 'inf', pos, pos + 1); i += 1; continue; }

    // ASCII operators (longest match first).
    const two = source.slice(i, i + 2);
    if (['**', '<=', '>=', '!=', '=='].includes(two)) {
      push('op', two === '==' ? '=' : two, pos, i + 2);
      i += 2;
      continue;
    }
    if ('+-*/^!%()[]{}|,;=<>:'.includes(ch)) {
      push('op', ch, pos, pos + 1);
      i += 1;
      continue;
    }

    throw new ParseError(`Unexpected character '${ch}'`, pos, source);
  }

  tokens.push({ type: 'eof', value: '', pos: source.length, end: source.length });
  return tokens;
}

export class Parser {
  constructor(tokens, source = '') {
    this.tokens = tokens;
    this.source = source;
    this.i = 0;
    this.absDepth = 0;
    this.depth = 0;
  }

  peek(k = 0) {
    return this.tokens[Math.min(this.i + k, this.tokens.length - 1)];
  }

  advance() {
    const tok = this.tokens[this.i];
    if (tok.type !== 'eof') this.i += 1;
    return tok;
  }

  isOp(value, k = 0) {
    const tok = this.peek(k);
    return tok.type === 'op' && tok.value === value;
  }

  isCmd(value, k = 0) {
    const tok = this.peek(k);
    return tok.type === 'cmd' && tok.value === value;
  }

  error(message, tok = this.peek(), position = null) {
    throw new ParseError(message, position ?? tok.pos, this.source);
  }

  expectOp(value, hint = null) {
    if (this.isOp(value)) return this.advance();
    const tok = this.peek();
    const found = tok.type === 'eof' ? 'end of input' : `'${tok.value}'`;
    this.error(hint || `Expected '${value}' but found ${found}`, tok);
  }

  parse() {
    if (this.peek().type === 'eof') this.error('Empty expression', this.peek(), 0);
    const expr = this.parseAdd();
    const tok = this.peek();
    if (tok.type !== 'eof') {
      this.error(`Unexpected token '${tok.value}'`, tok);
    }
    return expr;
  }

  parseAdd() {
    let left = this.parseMul();
    for (;;) {
      if (this.isOp('+')) {
        this.advance();
        const right = this.parseMul();
        left = A.add(left, right);
      } else if (this.isOp('-')) {
        this.advance();
        const right = this.parseMul();
        left = A.sub(left, right);
      } else break;
    }
    return left;
  }

  canStartImplicit(tok) {
    if (!tok) return false;
    if (tok.type === 'num' || tok.type === 'ident') return true;
    if (tok.type === 'cmd') return ['frac', 'sqrt', 'cbrt', 'root4'].includes(tok.value);
    if (tok.type === 'op') {
      if (tok.value === '(' || tok.value === '[' || tok.value === '{') return true;
      if (tok.value === '|') return this.absDepth === 0;
    }
    return false;
  }

  parseMul() {
    let left = this.parseUnary();
    for (;;) {
      const tok = this.peek();
      if (tok.type === 'op' && (tok.value === '*' || tok.value === '/')) {
        this.advance();
        const right = this.parseUnary();
        try {
          left = tok.value === '*' ? A.mul(left, right) : A.div(left, right);
        } catch (err) {
          if (err instanceof RangeError) this.error(err.message, tok);
          throw err;
        }
      } else if (tok.type === 'ident' && tok.value === 'mod' && this.peek(1).type !== 'op') {
        // Infix modulo: 7 mod 3 (the function form mod(7, 3) also works).
        this.advance();
        const right = this.parseUnary();
        left = A.call('mod', [left, right]);
      } else if (this.canStartImplicit(tok)) {
        const right = this.parseUnary();
        left = A.mul(left, right);
      } else break;
    }
    return left;
  }

  parseUnary() {
    const tok = this.peek();
    if (tok.type === 'op' && (tok.value === '+' || tok.value === '-')) {
      this.advance();
      const operand = this.parseUnary();
      return tok.value === '+' ? operand : A.neg(operand);
    }
    return this.parsePower();
  }

  parsePower() {
    const base = this.parsePostfix();
    const tok = this.peek();
    if (tok.type === 'op' && (tok.value === '^' || tok.value === '**')) {
      this.advance();
      const exp = this.parseUnary();
      try {
        return A.pow(base, exp);
      } catch (err) {
        if (err instanceof RangeError) this.error(err.message, tok);
        throw err;
      }
    }
    return base;
  }

  parsePostfix() {
    let node = this.parseAtom();
    for (;;) {
      const tok = this.peek();
      if (tok.type === 'op' && tok.value === '!') {
        this.advance();
        if (A.isNum(node)) {
          const v = node.value;
          if (R_isInteger(v)) {
            if (v.n < 0n) this.error('Factorial requires a non-negative integer', tok);
            if (v.n > 2000n) this.error('Factorial argument is too large', tok);
            let acc = 1n;
            for (let k = 2n; k <= v.n; k += 1n) acc *= k;
            node = A.num(acc);
          } else {
            node = A.factorial(node);
          }
        } else {
          node = A.factorial(node);
        }
      } else if (tok.type === 'op' && tok.value === '%') {
        this.advance();
        node = A.percent(node);
      } else if (tok.type === 'op' && tok.value === 'deg') {
        this.advance();
        node = A.degree(node);
      } else break;
    }
    return node;
  }

  parseArgumentList() {
    const open = this.expectOp('(');
    const args = [];
    if (this.isOp(')')) {
      this.advance();
      return { args, open };
    }
    for (;;) {
      args.push(this.parseAdd());
      if (this.isOp(',')) { this.advance(); continue; }
      break;
    }
    if (!this.isOp(')')) {
      this.error(`Expected ')' to close '(' opened at position ${open.pos}`, this.peek());
    }
    this.advance();
    return { args, open };
  }

  parseBraceGroup() {
    const open = this.expectOp('{');
    const value = this.parseAdd();
    if (!this.isOp('}')) {
      this.error(`Expected '}' to close '{' opened at position ${open.pos}`, this.peek());
    }
    this.advance();
    return value;
  }

  parseArgGroup() {
    if (this.isOp('{')) return this.parseBraceGroup();
    if (this.isOp('(')) {
      this.advance();
      const value = this.parseAdd();
      this.expectOp(')', "Expected ')' to close function argument");
      return value;
    }
    return this.parseAtom();
  }

  parseAtom() {
    const tok = this.peek();
    if (tok.type === 'eof') this.error('Unexpected end of expression', tok);

    if (tok.type === 'num') {
      this.advance();
      try {
        return A.num(parseNumberToken(tok.value));
      } catch (err) {
        this.error(`Invalid number '${tok.value}'`, tok);
      }
    }

    if (tok.type === 'cmd') {
      this.advance();
      if (tok.value === 'frac') {
        const numerator = this.parseArgGroup();
        const denominator = this.parseArgGroup();
        try { return A.div(numerator, denominator); }
        catch (err) { if (err instanceof RangeError) this.error(err.message, tok); throw err; }
      }
      if (tok.value === 'sqrt' || tok.value === 'cbrt' || tok.value === 'root4') {
        let index = null;
        if (tok.value === 'sqrt' && this.isOp('[')) {
          this.advance();
          index = this.parseAdd();
          this.expectOp(']', "Expected ']' to close the root index");
        }
        let arg;
        if (this.isOp('{')) arg = this.parseBraceGroup();
        else arg = this.parsePower();
        if (index) return A.pow(arg, A.div(A.int(1), index));
        if (tok.value === 'cbrt') return A.call('cbrt', [arg]);
        if (tok.value === 'root4') return A.pow(arg, A.div(A.int(1), A.int(4)));
        return A.call('sqrt', [arg]);
      }
      this.error(`Unsupported command '\\${tok.value}'`, tok);
    }

    if (tok.type === 'ident') {
      this.advance();
      const name = tok.value;
      if (CONSTANT_NAMES.has(name)) {
        return A.constant(CONSTANT_NAMES.get(name));
      }
      const fn = canonicalFunctionName(name);
      const next = this.peek();
      // \sin^2 x and sin^2(x)
      if (fn && this.isOp('^')) {
        this.advance();
        let exp;
        if (this.isOp('{')) exp = this.parseBraceGroup();
        else exp = this.parsePostfix();
        let arg;
        if (this.isOp('(')) arg = this.parseAtom();
        else if (this.isOp('{')) arg = this.parseBraceGroup();
        else arg = this.parsePower();
        return A.pow(A.call(fn, [arg]), exp);
      }
      if (fn) {
        if (this.isOp('(')) {
          const { args } = this.parseArgumentList();
          return A.call(fn, args);
        }
        if (this.isOp('{')) {
          return A.call(fn, [this.parseBraceGroup()]);
        }
        if (this.canStartImplicit(next)) {
          const arg = this.parsePower();
          return A.call(fn, [arg]);
        }
        this.error(`Function '${name}' is missing its argument`, tok);
      }
      if (this.isOp('(')) {
        // f(x), g(x,y), myfunc(x) are function applications; single-letter
        // names other than f/g/h are implicit multiplication (x(x+1)).
        const isFunctionName = name.length > 1 || ['f', 'g', 'h', 'F', 'G', 'H'].includes(name);
        if (isFunctionName) {
          const { args } = this.parseArgumentList();
          return A.call(name, args);
        }
      }
      return A.variable(name);
    }

    if (tok.type === 'op') {
      if (tok.value === '(' || tok.value === '[') {
        const open = tok;
        const close = tok.value === '(' ? ')' : ']';
        this.advance();
        this.depth += 1;
        if (this.depth > 100) this.error('Expression nesting is too deep', open);
        if (this.isOp(close)) this.error('Empty parentheses are not allowed', this.peek());
        const inner = this.parseAdd();
        this.depth -= 1;
        if (!this.isOp(close)) {
          this.error(`Expected '${close}' to close '${open.value}' opened at position ${open.pos}`, this.peek());
        }
        this.advance();
        return inner;
      }
      if (tok.value === '{') return this.parseBraceGroup();
      if (tok.value === '|') {
        this.advance();
        this.absDepth += 1;
        if (this.isOp('|')) this.error('Empty absolute value bars', this.peek());
        const inner = this.parseAdd();
        this.absDepth -= 1;
        if (!this.isOp('|')) {
          this.error(`Expected '|' to close the absolute value opened at position ${tok.pos}`, this.peek());
        }
        this.advance();
        return A.call('abs', [inner]);
      }
      if (tok.value === 'pm' || tok.value === 'mp') {
        this.error("'±' is not valid inside a single expression; split the cases explicitly", tok);
      }
    }

    this.error(`Unexpected token '${tok.value}' where an expression was expected`, tok);
  }
}

function R_isInteger(v) {
  return v && v.d === 1n;
}

function parseNumberToken(text) {
  if (/^0[xX][0-9a-fA-F]+$/.test(text)) return R.rational(BigInt(text));
  if (/^0[bB][01]+$/.test(text)) return R.rational(BigInt(text));
  if (/^0[oO][0-7]+$/.test(text)) return R.rational(BigInt(text));
  return R.parseDecimal(text);
}

// ---------------------------------------------------------------------------
// Top-level parsing helpers
// ---------------------------------------------------------------------------

/** Strip common math delimiters and command prefixes. */
export function cleanInput(input) {
  let s = String(input ?? '').trim();
  if (s.startsWith('$$') && s.endsWith('$$') && s.length >= 4) s = s.slice(2, -2).trim();
  else if (s.startsWith('$') && s.endsWith('$') && s.length >= 2) s = s.slice(1, -1).trim();
  else if (s.startsWith('\\(') && s.endsWith('\\)')) s = s.slice(2, -2).trim();
  else if (s.startsWith('\[') && s.endsWith('\]')) s = s.slice(2, -2).trim();
  s = s.replace(/^\s*(?:solve|find|compute|calculate)\s+/i, '');
  return s;
}

/** Extract a trailing `for x` variable hint, returning both parts. */
export function extractVariableHint(text) {
  const m = /\s+for\s+([A-Za-z\u0370-\u03ff][A-Za-z0-9_]*)\s*$/.exec(text);
  if (!m) return { text, variable: null };
  return { text: text.slice(0, m.index).trim(), variable: m[1] };
}

/** Parse a single expression into an AST. */
export function parseExpression(input, opts = {}) {
  const source = String(input ?? '').trim();
  const tokens = tokenize(source, opts);
  return new Parser(tokens, source).parse();
}

/**
 * Scan a string for top-level relational operators, ignoring parentheses,
 * brackets, braces and LaTeX command names.
 */
export function findTopLevelRelations(source) {
  const relations = [];
  let depth = 0;
  for (let i = 0; i < source.length; i += 1) {
    const ch = source[i];
    if (ch === '\\') {
      const cmdStart = i;
      i += 1;
      if (i < source.length && /[A-Za-z]/.test(source[i])) {
        while (i + 1 < source.length && /[A-Za-z]/.test(source[i + 1])) i += 1;
        const cmd = source.slice(cmdStart + 1, i + 1);
        if (depth === 0) {
          if (['le', 'leq', 'lt'].includes(cmd)) relations.push({ op: '<=', index: cmdStart, length: i - cmdStart + 1 });
          else if (['ge', 'geq', 'gt'].includes(cmd)) relations.push({ op: '>=', index: cmdStart, length: i - cmdStart + 1 });
          else if (['ne', 'neq'].includes(cmd)) relations.push({ op: '!=', index: cmdStart, length: i - cmdStart + 1 });
        }
      }
      continue;
    }
    if (ch === '(' || ch === '[' || ch === '{') { depth += 1; continue; }
    if (ch === ')' || ch === ']' || ch === '}') { depth = Math.max(0, depth - 1); continue; }
    if (depth !== 0) continue;
    const two = source.slice(i, i + 2);
    if (two === '<=' || two === '>=' || two === '!=') {
      relations.push({ op: two, index: i, length: 2 });
      i += 1;
      continue;
    }
    if (two === '==') {
      relations.push({ op: '=', index: i, length: 2 });
      i += 1;
      continue;
    }
    if (ch === '=' || ch === '<' || ch === '>') {
      relations.push({ op: ch, index: i, length: 1 });
    } else if (ch === '≤' || ch === '≥' || ch === '≠' || ch === '＝') {
      const op = ch === '≤' ? '<=' : ch === '≥' ? '>=' : ch === '≠' ? '!=' : '=';
      relations.push({ op, index: i, length: 1 });
    }
  }
  return relations;
}

function buildEquationFromText(text, baseOffset = 0) {
  const source = text;
  const relations = findTopLevelRelations(source);
  if (relations.length === 0) {
    const expr = parseExpression(source);
    return { type: 'equation', lhs: expr, rhs: A.int(0), op: '=', implicitRhs: true, source };
  }
  const bad = relations.find((r) => r.op !== '=');
  if (bad) {
    throw new ParseError(`Inequality '${bad.op}' is not supported; provide an equation using '='`, baseOffset + bad.index, source, 'unsupported_relation');
  }
  if (relations.length > 1) {
    throw new ParseError('Chained equalities are not supported; write one equation per relation', baseOffset + relations[1].index, source);
  }
  const rel = relations[0];
  const lhsText = source.slice(0, rel.index).trim();
  const rhsText = source.slice(rel.index + rel.length).trim();
  if (!lhsText) throw new ParseError("Missing left-hand side before '='", baseOffset + rel.index, source);
  if (!rhsText) throw new ParseError("Missing right-hand side after '='", baseOffset + rel.index + rel.length, source);
  const lhs = parseExpression(lhsText);
  const rhs = parseExpression(rhsText);
  return { type: 'equation', lhs, rhs, op: '=', source };
}

/** Parse one equation (`lhs = rhs`); an expression is treated as `expr = 0`. */
export function parseEquation(input, opts = {}) {
  const source = cleanInput(input);
  if (!source) throw new ParseError('Empty equation', 0, source);
  const eq = buildEquationFromText(source, 0);
  if (opts.requireEquals && !eq.source.includes('=')) {
    throw new ParseError("Expected an equation containing '='", 0, source);
  }
  return eq;
}

function extractCasesBody(text) {
  const m = /\\begin\{cases\}([\s\S]*?)\\end\{cases\}/.exec(text);
  if (!m) return null;
  const before = text.slice(0, m.index).trim();
  const after = text.slice(m.index + m[0].length).trim();
  if (before || after) return { error: 'Text around a cases environment is not supported' };
  return { body: m[1] };
}

function splitCasesRows(body) {
  const rows = [];
  let depth = 0;
  let start = 0;
  for (let i = 0; i < body.length; i += 1) {
    const ch = body[i];
    if (ch === '\\') {
      if (i + 1 < body.length && body[i + 1] === '\\') {
        if (depth === 0) {
          rows.push(body.slice(start, i));
          start = i + 2;
        }
        i += 1;
        continue;
      }
      i += 1;
      if (i < body.length && /[A-Za-z]/.test(body[i])) {
        while (i + 1 < body.length && /[A-Za-z]/.test(body[i + 1])) i += 1;
      }
      continue;
    }
    if (ch === '(' || ch === '[' || ch === '{') depth += 1;
    else if (ch === ')' || ch === ']' || ch === '}') depth = Math.max(0, depth - 1);
  }
  rows.push(body.slice(start));
  return rows.map((r) => r.trim()).filter(Boolean);
}

/** Split a system of equations on top-level `;`, newlines or commas. */
export function splitSystemEquations(text) {
  const parts = [];
  let depth = 0;
  let start = 0;
  for (let i = 0; i < text.length; i += 1) {
    const ch = text[i];
    if (ch === '\\') {
      i += 1;
      if (i < text.length && /[A-Za-z]/.test(text[i])) {
        while (i + 1 < text.length && /[A-Za-z]/.test(text[i + 1])) i += 1;
      }
      continue;
    }
    if (ch === '(' || ch === '[' || ch === '{') depth += 1;
    else if (ch === ')' || ch === ']' || ch === '}') depth = Math.max(0, depth - 1);
    else if (depth === 0 && (ch === ';' || ch === '\n' || ch === ',')) {
      parts.push(text.slice(start, i));
      start = i + 1;
    }
  }
  parts.push(text.slice(start));
  return parts.map((p) => p.trim()).filter(Boolean);
}

/**
 * Parse any calculator problem: a single expression, an equation, or a system
 * of equations.  Returns `{ kind, equation?, equations?, expr?, source, variable? }`.
 */
export function parseProblem(input) {
  let source = cleanInput(input);
  if (!source) throw new ParseError('Empty input', 0, source);
  const hint = extractVariableHint(source);
  source = hint.text;
  const variable = hint.variable;

  const cases = extractCasesBody(source);
  if (cases) {
    if (cases.error) throw new ParseError(cases.error, 0, source);
    const rows = splitCasesRows(cases.body);
    const equations = [];
    for (const row of rows) {
      // Alignment ampersands separate columns; treat them as equation breaks.
      for (const cell of row.split('&')) {
        const trimmed = cell.trim();
        if (trimmed) equations.push(buildEquationFromText(trimmed));
      }
    }
    if (equations.length === 0) throw new ParseError('Empty cases environment', 0, source);
    if (equations.length === 1) return { kind: 'equation', equation: equations[0], source, variable };
    return { kind: 'system', equations, source, variable: null };
  }

  const parts = splitSystemEquations(source);
  if (parts.length > 1) {
    const equations = parts.map((p) => buildEquationFromText(p));
    return { kind: 'system', equations, source, variable: null };
  }

  const relations = findTopLevelRelations(source);
  if (relations.length === 0) {
    return { kind: 'expression', expr: parseExpression(source), source, variable };
  }
  const equation = buildEquationFromText(source, 0);
  return { kind: 'equation', equation, source, variable };
}

export default {
  ParseError, Parser, tokenize, parseExpression, parseEquation, parseProblem,
  cleanInput, extractVariableHint, findTopLevelRelations, splitSystemEquations,
  FUNCTION_ALIASES, KNOWN_FUNCTIONS,
};
