/**
 * Parser for calculator-style plain text and a practical LaTeX subset.
 *
 * The parser is a hand-written recursive-descent parser with no eval or
 * Function constructor. Errors are ParseError instances with a character
 * offset so the interface can point at the offending input.
 */

import { ParseError, CasError } from './errors.js';
import { Rational } from './rational.js';
import {
  num,
  sym,
  add,
  mul,
  div,
  pow,
  func,
  canonicalFunctionName,
  isExpr,
  ZERO,
  ONE,
} from './expr.js';

// ---------------------------------------------------------------------------
// Vocabulary
// ---------------------------------------------------------------------------

const GREEK = {
  alpha: 'alpha', beta: 'beta', gamma: 'gamma', delta: 'delta', epsilon: 'epsilon',
  varepsilon: 'epsilon', zeta: 'zeta', eta: 'eta', theta: 'theta', vartheta: 'theta',
  iota: 'iota', kappa: 'kappa', lambda: 'lambda', mu: 'mu', nu: 'nu', xi: 'xi',
  omicron: 'omicron', pi: 'pi', varpi: 'pi', rho: 'rho', varrho: 'rho', sigma: 'sigma',
  varsigma: 'sigma', tau: 'tau', upsilon: 'upsilon', phi: 'phi', varphi: 'phi',
  chi: 'chi', psi: 'psi', omega: 'omega',
  Gamma: 'Gamma', Delta: 'Delta', Theta: 'Theta', Lambda: 'Lambda', Xi: 'Xi',
  Pi: 'Pi', Sigma: 'Sigma', Upsilon: 'Upsilon', Phi: 'Phi', Psi: 'Psi', Omega: 'Omega',
};

const UNICODE_GREEK = {
  'α': 'alpha', 'β': 'beta', 'γ': 'gamma', 'δ': 'delta', 'ε': 'epsilon', 'ϵ': 'epsilon',
  'ζ': 'zeta', 'η': 'eta', 'θ': 'theta', 'ϑ': 'theta', 'ι': 'iota', 'κ': 'kappa',
  'λ': 'lambda', 'μ': 'mu', 'ν': 'nu', 'ξ': 'xi', 'ο': 'omicron', 'π': 'pi',
  'ϖ': 'pi', 'ρ': 'rho', 'ϱ': 'rho', 'σ': 'sigma', 'ς': 'sigma', 'τ': 'tau',
  'υ': 'upsilon', 'φ': 'phi', 'ϕ': 'phi', 'χ': 'chi', 'ψ': 'psi', 'ω': 'omega',
  'Γ': 'Gamma', 'Δ': 'Delta', 'Θ': 'Theta', 'Λ': 'Lambda', 'Ξ': 'Xi', 'Π': 'Pi',
  'Σ': 'Sigma', 'Υ': 'Upsilon', 'Φ': 'Phi', 'Ψ': 'Psi', 'Ω': 'Omega',
};

const CONSTANT_NAMES = {
  pi: 'pi',
  e: 'e',
  i: 'i',
  infinity: 'infinity',
  infty: 'infinity',
  theta: 'theta',
};

const FUNCTION_NAMES = new Set([
  'sin', 'cos', 'tan', 'cot', 'sec', 'csc',
  'asin', 'acos', 'atan', 'acot', 'asec', 'acsc',
  'arcsin', 'arccos', 'arctan', 'arccot', 'arcsec', 'arccsc',
  'sinh', 'cosh', 'tanh', 'coth', 'sech', 'csch',
  'asinh', 'acosh', 'atanh',
  'ln', 'log', 'log10', 'log2', 'lg', 'lb', 'exp',
  'sqrt', 'cbrt', 'abs', 'sign', 'sgn', 'floor', 'ceil', 'round',
  'factorial', 'gcd', 'lcm', 'min', 'max', 'nCr', 'nPr',
]);

const SINGLE_ARGUMENT_FUNCTIONS = new Set([
  'sin', 'cos', 'tan', 'cot', 'sec', 'csc',
  'asin', 'acos', 'atan', 'acot', 'asec', 'acsc',
  'sinh', 'cosh', 'tanh', 'coth', 'sech', 'csch',
  'asinh', 'acosh', 'atanh',
  'ln', 'exp', 'abs', 'sign', 'floor', 'ceil', 'round', 'factorial',
]);

const FUNCTION_STOP_NAMES = new Set([
  'sin', 'cos', 'tan', 'cot', 'sec', 'csc',
  'asin', 'acos', 'atan', 'acot', 'asec', 'acsc',
  'arcsin', 'arccos', 'arctan', 'arccot', 'arcsec', 'arccsc',
  'sinh', 'cosh', 'tanh', 'coth', 'sech', 'csch',
  'asinh', 'acosh', 'atanh',
  'ln', 'log', 'log10', 'log2', 'lg', 'lb', 'exp',
]);

const SPACING_COMMANDS = new Set([
  '', ',', ';', ':', '!', ' ', 'quad', 'qquad', 'enspace', 'thinspace',
  'displaystyle', 'textstyle', 'scriptstyle', 'scriptscriptstyle',
  'limits', 'nolimits', 'mathstrut',
]);

const OPERATOR_COMMANDS = {
  cdot: '*', times: '*', ast: '*', cdotp: '*', cdotsc: '*', cdotb: '*',
  div: '/', lvert: '|', rvert: '|', vert: '|', mid: '|',
  '%': '%',
};

const FRAC_COMMANDS = new Set(['frac', 'dfrac', 'tfrac', 'cfrac']);
const FONT_COMMANDS = new Set([
  'operatorname', 'mathrm', 'mathbf', 'mathit', 'mathsf', 'mathtt', 'textbf',
  'textit', 'text', 'textrm', 'textnormal', 'mbox', 'textup', 'boldsymbol',
]);

const SUPERSCRIPT_MAP = {
  '⁰': '0', '¹': '1', '²': '2', '³': '3', '⁴': '4',
  '⁵': '5', '⁶': '6', '⁷': '7', '⁸': '8', '⁹': '9',
  '⁺': '+', '⁻': '-', '⁽': '(', '⁾': ')', 'ⁿ': 'n', 'ⁱ': 'i',
};

const SUPERSCRIPT_CHARS = new Set(Object.keys(SUPERSCRIPT_MAP));

// ---------------------------------------------------------------------------
// Tokenizer
// ---------------------------------------------------------------------------

function isLetter(ch) {
  return /\p{L}/u.test(ch);
}

function readIdentifier(src, i) {
  // Special multi-character names containing digits.
  const rest = src.slice(i);
  const special = /^(log10|log2|nCr|nPr)(?![A-Za-z0-9])/.exec(rest);
  if (special) return special[1];
  let j = i;
  while (j < src.length && isLetter(src[j])) j += 1;
  return src.slice(i, j);
}

export function tokenize(input) {
  const src = String(input ?? '');
  const tokens = [];
  let i = 0;
  const n = src.length;
  while (i < n) {
    const ch = src[i];
    if (/\s/.test(ch)) {
      i += 1;
      continue;
    }
    // Numbers, including decimals and scientific notation.
    if (/[0-9.]/.test(ch)) {
      const m = /^(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?/.exec(src.slice(i));
      if (m && m[0] !== '.') {
        tokens.push({ type: 'num', value: m[0], start: i, end: i + m[0].length });
        i += m[0].length;
        continue;
      }
      if (ch === '.') {
        tokens.push({ type: 'op', value: '.', start: i, end: i + 1 });
        i += 1;
        continue;
      }
    }
    if (ch === '\\') {
      const start = i;
      if (src[i + 1] === '\\') {
        tokens.push({ type: 'cmd', name: '\\', start, end: i + 2 });
        i += 2;
        continue;
      }
      if (i + 1 >= n) throw new ParseError('Unexpected backslash', start, src);
      let j = i + 1;
      if (/[A-Za-z]/.test(src[j])) {
        while (j < n && /[A-Za-z]/.test(src[j])) j += 1;
        const name = src.slice(i + 1, j);
        i = j;
        if (SPACING_COMMANDS.has(name)) continue;
        if (name === 'left' || name === 'right') {
          if (src[i] === '.') i += 1;
          continue;
        }
        if (OPERATOR_COMMANDS[name]) {
          tokens.push({ type: 'op', value: OPERATOR_COMMANDS[name], start, end: i });
          continue;
        }
        if (Object.prototype.hasOwnProperty.call(GREEK, name)) {
          tokens.push({ type: 'ident', value: GREEK[name], start, end: i });
          continue;
        }
        if (name === 'infty') {
          tokens.push({ type: 'ident', value: 'infinity', start, end: i });
          continue;
        }
        if (name === 'lbrace' || name === 'rbrace') {
          tokens.push({ type: 'cmd', name, start, end: i });
          continue;
        }
        tokens.push({ type: 'cmd', name, start, end: i });
        continue;
      }
      // Single-character command such as \, \{ \% \!
      const name = src[i + 1];
      i += 2;
      if (SPACING_COMMANDS.has(name)) continue;
      if (OPERATOR_COMMANDS[name]) {
        tokens.push({ type: 'op', value: OPERATOR_COMMANDS[name], start, end: i });
        continue;
      }
      if (name === '{' || name === '}' || name === '_' || name === '^' || name === '%' || name === '|' || name === '$') {
        tokens.push({ type: 'op', value: name, start, end: i });
        continue;
      }
      tokens.push({ type: 'cmd', name, start, end: i });
      continue;
    }
    if (Object.prototype.hasOwnProperty.call(UNICODE_GREEK, ch)) {
      tokens.push({ type: 'ident', value: UNICODE_GREEK[ch], start: i, end: i + 1 });
      i += 1;
      continue;
    }
    if (SUPERSCRIPT_CHARS.has(ch)) {
      const start = i;
      let mapped = '';
      while (i < n && SUPERSCRIPT_CHARS.has(src[i])) {
        mapped += SUPERSCRIPT_MAP[src[i]];
        i += 1;
      }
      tokens.push({ type: 'sup', value: mapped, start, end: i });
      continue;
    }
    const symbolOps = {
      '×': '*', '·': '*', '⋅': '*', '∗': '*', '∙': '*',
      '÷': '/', '−': '-', '–': '-', '—': '-',
      '√': 'sqrt', '∛': 'cbrt',
    };
    if (Object.prototype.hasOwnProperty.call(symbolOps, ch)) {
      const mapped = symbolOps[ch];
      if (mapped === 'sqrt' || mapped === 'cbrt') {
        tokens.push({ type: 'cmd', name: mapped, start: i, end: i + 1 });
      } else {
        tokens.push({ type: 'op', value: mapped, start: i, end: i + 1 });
      }
      i += 1;
      continue;
    }
    if ('+-*/^_()[]{},!|%'.includes(ch)) {
      tokens.push({ type: 'op', value: ch, start: i, end: i + 1 });
      i += 1;
      continue;
    }
    if (isLetter(ch)) {
      const ident = readIdentifier(src, i);
      tokens.push({ type: 'ident', value: ident, start: i, end: i + ident.length });
      i += ident.length;
      continue;
    }
    throw new ParseError(`Unexpected character '${ch}'`, i, src);
  }
  tokens.push({ type: 'eof', value: '', start: n, end: n });
  return tokens;
}

// ---------------------------------------------------------------------------
// Parser
// ---------------------------------------------------------------------------

const OPEN_TO_CLOSE = { '(': ')', '[': ']', '{': '}' };

class Parser {
  constructor(tokens, source, opts = {}) {
    this.tokens = tokens;
    this.source = source;
    this.pos = 0;
    this.opts = opts || {};
    const extraFns = this.opts.functionNames || this.opts.functions || [];
    this.functionNames = new Set(
      (typeof extraFns === 'string' ? [extraFns] : Array.from(extraFns)).map((s) => String(s)),
    );
  }

  peek(k = 0) {
    const idx = Math.min(this.pos + k, this.tokens.length - 1);
    return this.tokens[idx];
  }

  next() {
    const t = this.peek();
    if (t.type !== 'eof') this.pos += 1;
    return t;
  }

  eof() {
    return this.peek().type === 'eof';
  }

  error(message, token = this.peek()) {
    return new ParseError(message, token ? token.start : this.source.length, this.source);
  }

  expectOp(value) {
    const t = this.peek();
    if (t.type === 'op' && t.value === value) {
      this.pos += 1;
      return t;
    }
    const got = t.type === 'eof' ? 'end of input' : `'${t.value ?? t.name ?? ''}'`;
    throw this.error(`Expected '${value}' but found ${got}`);
  }

  parse() {
    if (this.eof()) throw new ParseError('Empty expression', 0, this.source);
    const expr = this.parseExpression(new Set());
    const t = this.peek();
    if (t.type !== 'eof') {
      const got = t.type === 'op' ? `'${t.value}'` : `'${t.value ?? t.name ?? ''}'`;
      throw this.error(`Unexpected ${got}`, t);
    }
    return expr;
  }

  parseExpression(stop) {
    return this.parseAdd(stop);
  }

  parseAdd(stop) {
    let left = this.parseMul(stop);
    while (true) {
      const t = this.peek();
      if (t.type !== 'op') break;
      if (stop && stop.has(t.value)) break;
      if (t.value === '+' || t.value === '-') {
        this.pos += 1;
        const right = this.parseMul(stop);
        left = t.value === '+' ? add(left, right) : add(left, mul(num(-1), right));
      } else {
        break;
      }
    }
    return left;
  }

  startsAtom(token, stop) {
    if (!token) return false;
    if (token.type === 'num' || token.type === 'ident' || token.type === 'cmd' || token.type === 'sup') return true;
    if (token.type === 'op') {
      if (token.value === '(' || token.value === '[' || token.value === '{') return true;
      if (token.value === '|') return !(stop && stop.has('|'));
    }
    return false;
  }

  startsFunctionToken(token) {
    if (!token) return false;
    if (token.type === 'ident') {
      const lower = token.value.toLowerCase();
      return FUNCTION_STOP_NAMES.has(lower) || this.functionNames.has(token.value);
    }
    if (token.type === 'cmd') {
      const lower = token.name.toLowerCase();
      return FUNCTION_STOP_NAMES.has(lower) || FUNCTION_STOP_NAMES.has(lower.replace(/^arc/, 'a'));
    }
    return false;
  }

  parseMul(stop) {
    let left = this.parseUnary(stop);
    while (true) {
      const t = this.peek();
      if (t.type === 'op') {
        if (stop && stop.has(t.value)) break;
        if (t.value === '*' || t.value === '/') {
          this.pos += 1;
          const right = this.parseUnary(stop);
          left = t.value === '*' ? mul(left, right) : div(left, right);
          continue;
        }
        if (t.value === '.') {
          // A stray dot is not multiplication.
          break;
        }
      }
      if (this.startsAtom(t, stop)) {
        if (t.type === 'sup') {
          // A superscript directly after an expression is handled in parsePostfix.
          break;
        }
        const right = this.parsePower(stop);
        left = mul(left, right);
        continue;
      }
      break;
    }
    return left;
  }

  parseUnary(stop) {
    const t = this.peek();
    if (t.type === 'op' && (t.value === '+' || t.value === '-')) {
      this.pos += 1;
      const operand = this.parseUnary(stop);
      return t.value === '-' ? mul(num(-1), operand) : operand;
    }
    return this.parsePower(stop);
  }

  parsePower(stop) {
    let base = this.parsePostfix(stop);
    const t = this.peek();
    if (t.type === 'op' && t.value === '^') {
      this.pos += 1;
      const exponent = this.parseExponent(stop);
      base = pow(base, exponent);
      // Allow chained scripts such as x^2^3 (right associative already) and x^2! (postfix on power).
      while (true) {
        const post = this.peek();
        if (post.type === 'op' && post.value === '!') {
          this.pos += 1;
          base = func('factorial', base);
        } else if (post.type === 'sup') {
          this.pos += 1;
          base = pow(base, this.parseSuperscript(post));
        } else {
          break;
        }
      }
    }
    return base;
  }

  parseExponent(stop) {
    const t = this.peek();
    if (t.type === 'op' && t.value === '{') {
      return this.parseDelimited('{', '}');
    }
    return this.parseUnary(stop);
  }

  parsePostfix(stop) {
    let node = this.parseAtom(stop);
    while (true) {
      const t = this.peek();
      if (t.type === 'op' && t.value === '!') {
        this.pos += 1;
        node = func('factorial', node);
        continue;
      }
      if (t.type === 'op' && t.value === '%') {
        this.pos += 1;
        node = div(node, num(100));
        continue;
      }
      if (t.type === 'sup') {
        this.pos += 1;
        node = pow(node, this.parseSuperscript(t));
        continue;
      }
      break;
    }
    return node;
  }

  parseSuperscript(token) {
    const mapped = token.value;
    if (/^\d+$/.test(mapped)) return num(BigInt(mapped));
    if (/^-\d+$/.test(mapped)) return num(-BigInt(mapped.slice(1)));
    try {
      return parse(mapped, { ...this.opts, _baseOffset: token.start });
    } catch (err) {
      if (err instanceof ParseError) {
        throw new ParseError(`Invalid superscript '${mapped}'`, token.start, this.source);
      }
      throw err;
    }
  }

  parseDelimited(open, close) {
    this.expectOp(open);
    const expr = this.parseExpression(new Set([close]));
    this.expectOp(close);
    return expr;
  }

  parseArgument() {
    const t = this.peek();
    if (t.type === 'op' && t.value === '{') return this.parseDelimited('{', '}');
    return this.parseAtom(new Set());
  }

  parseParenArguments(open, close) {
    this.expectOp(open);
    const args = [];
    if (this.peek().type === 'op' && this.peek().value === close) {
      this.pos += 1;
      return args;
    }
    while (true) {
      args.push(this.parseExpression(new Set([close, ','])));
      const t = this.peek();
      if (t.type === 'op' && t.value === ',') {
        this.pos += 1;
        continue;
      }
      break;
    }
    this.expectOp(close);
    return args;
  }

  parseAtom(stop) {
    const t = this.peek();
    if (t.type === 'num') {
      this.pos += 1;
      try {
        return num(Rational.parse(t.value));
      } catch (err) {
        throw new ParseError(`Invalid number '${t.value}'`, t.start, this.source);
      }
    }
    if (t.type === 'ident') {
      this.pos += 1;
      return this.parseIdentifier(t, stop);
    }
    if (t.type === 'cmd') {
      this.pos += 1;
      return this.parseCommand(t, stop);
    }
    if (t.type === 'op') {
      if (t.value === '(' || t.value === '[') {
        return this.parseDelimited(t.value, OPEN_TO_CLOSE[t.value]);
      }
      if (t.value === '{') return this.parseDelimited('{', '}');
      if (t.value === '|') {
        this.pos += 1;
        const body = this.parseExpression(new Set(['|']));
        const close = this.peek();
        if (!(close.type === 'op' && close.value === '|')) {
          throw this.error("Unclosed '|'", close);
        }
        this.pos += 1;
        return func('abs', body);
      }
    }
    const got = t.type === 'eof' ? 'end of input' : `'${t.value ?? t.name ?? ''}'`;
    throw this.error(`Unexpected ${got}`, t);
  }

  canonicalKnownFunction(name) {
    const lower = String(name).toLowerCase();
    if (lower === 'log10' || lower === 'lg') return 'log10';
    if (lower === 'log2' || lower === 'lb') return 'log2';
    if (lower === 'ncr') return 'nCr';
    if (lower === 'npr') return 'nPr';
    return canonicalFunctionName(lower);
  }

  isKnownFunction(name) {
    const lower = String(name).toLowerCase();
    if (lower === 'ncr' || lower === 'npr') return true;
    return FUNCTION_NAMES.has(lower) || FUNCTION_NAMES.has(lower.replace(/^arc/, 'a'));
  }

  parseSubscriptSuffix(name) {
    const t = this.peek();
    if (!(t.type === 'op' && t.value === '_')) return name;
    this.pos += 1;
    const next = this.peek();
    if (next.type === 'op' && next.value === '{') {
      this.pos += 1;
      let sub = '';
      let depth = 1;
      while (!this.eof() && depth > 0) {
        const tok = this.next();
        if (tok.type === 'op' && tok.value === '{') {
          depth += 1;
          sub += '{';
        } else if (tok.type === 'op' && tok.value === '}') {
          depth -= 1;
          if (depth > 0) sub += '}';
        } else if (tok.type === 'eof') {
          break;
        } else {
          sub += tok.value ?? tok.name ?? '';
        }
      }
      if (depth !== 0) throw this.error('Unclosed subscript brace', next);
      return `${name}_${sub}`;
    }
    if (next.type === 'num' || next.type === 'ident') {
      this.pos += 1;
      return `${name}_${next.value}`;
    }
    throw this.error('Expected subscript after _', next);
  }

  splitWord(word, token) {
    // Unknown multi-letter names are read as a product of single-letter variables.
    const chars = [...word];
    const factors = chars.map((ch) => sym(UNICODE_GREEK[ch] || GREEK[ch] || ch));
    if (factors.length === 1) return factors[0];
    return mul(...factors);
  }

  parseIdentifier(token, stop) {
    const name = token.value;
    const lower = name.toLowerCase();

    // User-configured function names (for example f and g).
    if (this.functionNames.has(name) || this.functionNames.has(lower)) {
      return this.parseFunctionCall(name, token);
    }

    if (this.isKnownFunction(name)) {
      return this.parseFunctionCall(name, token);
    }

    // Constants and Greek names.
    if (Object.prototype.hasOwnProperty.call(GREEK, name)) {
      return sym(GREEK[name]);
    }
    if (Object.prototype.hasOwnProperty.call(CONSTANT_NAMES, lower) && name.length > 1) {
      return sym(CONSTANT_NAMES[lower]);
    }
    if (name.length === 1) {
      if (Object.prototype.hasOwnProperty.call(CONSTANT_NAMES, name)) {
        // Single letters keep their case: E and I are variables, e and i are constants.
        return sym(CONSTANT_NAMES[name]);
      }
      return sym(this.parseSubscriptSuffix(name));
    }

    // Unknown multi-letter names are read as a product of single-letter
    // variables (xy -> x*y, ab(a+b) -> a*b*(a+b)). Pass functionNames to the
    // parser to treat a multi-letter name as a user function instead.
    const chars = [...name];
    const factors = [];
    for (let idx = 0; idx < chars.length; idx += 1) {
      const ch = chars[idx];
      const mapped = UNICODE_GREEK[ch] || GREEK[ch] || ch;
      if (idx === chars.length - 1 && mapped.length === 1) {
        factors.push(sym(this.parseSubscriptSuffix(mapped)));
      } else {
        factors.push(sym(mapped));
      }
    }
    return factors.length === 1 ? factors[0] : mul(...factors);
  }

  parseFunctionCall(rawName, token) {
    let name = this.canonicalKnownFunction(rawName);
    let exponent = null;
    let subscriptBase = null;

    // \sin^2 x and \sin^{2}(x)
    if (this.peek().type === 'op' && this.peek().value === '^') {
      this.pos += 1;
      exponent = this.parseExponent(new Set());
    }
    // log_b(x) / \log_{10}(x)
    if (name === 'log' && this.peek().type === 'op' && this.peek().value === '_') {
      this.pos += 1;
      const next = this.peek();
      if (next.type === 'op' && next.value === '{') {
        subscriptBase = this.parseDelimited('{', '}');
      } else {
        subscriptBase = this.parsePower(new Set());
      }
    }

    let args;
    const t = this.peek();
    if (t.type === 'op' && (t.value === '(' || t.value === '[')) {
      args = this.parseParenArguments(t.value, OPEN_TO_CLOSE[t.value]);
    } else if (t.type === 'op' && t.value === '{') {
      args = [this.parseDelimited('{', '}')];
    } else if (this.startsAtom(t, null)) {
      args = [this.parseUnparenthesizedArgument()];
    } else {
      throw this.error(`Function '${rawName}' needs an argument`, t);
    }

    if (name === 'sqrt' || name === 'cbrt') {
      if (args.length !== 1) throw this.error(`Function '${rawName}' takes one argument`, token);
      const exponentValue = name === 'sqrt' ? num(Rational.of('1/2')) : num(Rational.of('1/3'));
      const result = pow(args[0], exponentValue);
      return exponent ? pow(result, exponent) : result;
    }

    if (SINGLE_ARGUMENT_FUNCTIONS.has(name) && args.length !== 1) {
      throw this.error(`Function '${rawName}' takes one argument`, token);
    }
    if ((name === 'nCr' || name === 'nPr') && args.length !== 2) {
      throw this.error(`Function '${rawName}' takes two arguments`, token);
    }
    if ((name === 'gcd' || name === 'lcm' || name === 'min' || name === 'max') && args.length < 1) {
      throw this.error(`Function '${rawName}' needs at least one argument`, token);
    }

    if (name === 'log10' || name === 'log2') {
      if (args.length !== 1) throw this.error(`Function '${rawName}' takes one argument`, token);
      let result = func('log', args[0], num(name === 'log10' ? 10 : 2));
      return exponent ? pow(result, exponent) : result;
    }

    if (name === 'log') {
      if (subscriptBase !== null) {
        if (args.length !== 1) throw this.error('log with a subscript base takes one argument', token);
        args = [args[0], subscriptBase];
      }
      if (args.length === 1) {
        let result = func('ln', args[0]);
        return exponent ? pow(result, exponent) : result;
      }
      if (args.length !== 2) throw this.error('log takes one or two arguments', token);
      let result = func('log', args[0], args[1]);
      return exponent ? pow(result, exponent) : result;
    }

    let result = func(name, ...args);
    if (exponent) result = pow(result, exponent);
    return result;
  }

  parseUnparenthesizedArgument() {
    const factors = [];
    const first = this.peek();
    if (first.type === 'op' && (first.value === '+' || first.value === '-')) {
      factors.push(this.parseUnary(new Set()));
    } else {
      factors.push(this.parsePower(new Set()));
    }
    while (true) {
      const t = this.peek();
      if (!this.startsAtom(t, null)) break;
      if (t.type === 'sup') {
        // Apply to the accumulated argument via multiplication is almost never intended.
        break;
      }
      if (this.startsFunctionToken(t)) break;
      factors.push(this.parsePower(new Set()));
    }
    return factors.length === 1 ? factors[0] : mul(...factors);
  }

  readRawGroup() {
    const t = this.peek();
    if (!(t.type === 'op' && t.value === '{')) {
      throw this.error("Expected '{'", t);
    }
    this.pos += 1;
    let raw = '';
    let depth = 1;
    while (!this.eof() && depth > 0) {
      const tok = this.next();
      if (tok.type === 'op' && tok.value === '{') {
        depth += 1;
        raw += '{';
      } else if (tok.type === 'op' && tok.value === '}') {
        depth -= 1;
        if (depth > 0) raw += '}';
      } else if (tok.type === 'eof') {
        break;
      } else {
        raw += tok.value ?? tok.name ?? '';
      }
    }
    if (depth !== 0) throw this.error('Unclosed brace group', t);
    return raw;
  }

  parseCommand(token, stop) {
    const name = token.name;
    if (FRAC_COMMANDS.has(name)) {
      const a = this.parseArgument();
      const b = this.parseArgument();
      return div(a, b);
    }
    if (name === 'binom' || name === 'dbinom' || name === 'tbinom') {
      const n = this.parseArgument();
      const k = this.parseArgument();
      return func('nCr', n, k);
    }
    if (name === 'sqrt') {
      let index = null;
      if (this.peek().type === 'op' && this.peek().value === '[') {
        index = this.parseDelimited('[', ']');
      }
      const arg = this.parseArgument();
      if (index === null) return pow(arg, num(Rational.of('1/2')));
      return pow(arg, div(num(1), index));
    }
    if (name === 'cbrt') {
      const arg = this.parseArgument();
      return pow(arg, num(Rational.of('1/3')));
    }
    if (name === 'lbrace' || name === 'rbrace') {
      throw this.error(`Unsupported brace command '\\${name}'`, token);
    }
    if (FONT_COMMANDS.has(name)) {
      const raw = this.readRawGroup().replace(/\s+/g, '');
      if (!raw) throw this.error(`Empty \\${name}{} group`, token);
      const lower = raw.toLowerCase();
      if (this.isKnownFunction(raw)) {
        return this.parseFunctionCall(raw, token);
      }
      if (Object.prototype.hasOwnProperty.call(CONSTANT_NAMES, lower) && raw.length > 1) {
        return sym(CONSTANT_NAMES[lower]);
      }
      if (raw.length === 1) return sym(raw);
      // Treat a multi-letter operator name as a function call if followed by an argument.
      const next = this.peek();
      if (next.type === 'op' && (next.value === '(' || next.value === '[')) {
        return this.parseFunctionCall(raw, token);
      }
      return this.splitWord(raw, token);
    }
    if (this.isKnownFunction(name)) {
      return this.parseFunctionCall(name, token);
    }
    if (name === 'phi' || name === 'varphi') return sym('phi');
    if (name === 'epsilon' || name === 'varepsilon') return sym('epsilon');
    if (name === 'pi' || name === 'theta') return sym(name);
    throw this.error(`Unknown LaTeX command '\\${name}'`, token);
  }
}

export function parse(input, opts = {}) {
  if (isExpr(input)) return input;
  const src = String(input ?? '');
  if (!src.trim()) throw new ParseError('Empty expression', 0, src);
  const tokens = tokenize(src);
  const parser = new Parser(tokens, src, opts);
  const expr = parser.parse();
  return expr;
}

/** Splits a top-level equation at its single '=' and parses both sides. */
export function parseEquation(input, opts = {}) {
  const src = String(input ?? '');
  let depth = 0;
  let eqIndex = -1;
  for (let i = 0; i < src.length; i += 1) {
    const ch = src[i];
    if (ch === '(' || ch === '[' || ch === '{') depth += 1;
    else if (ch === ')' || ch === ']' || ch === '}') depth = Math.max(0, depth - 1);
    else if (ch === '=' && depth === 0) {
      if (eqIndex !== -1) throw new ParseError('Multiple = signs in equation', i, src);
      eqIndex = i;
    }
  }
  if (eqIndex === -1) throw new ParseError("Expected '=' in equation", src.length, src);
  const lhsText = src.slice(0, eqIndex);
  const rhsText = src.slice(eqIndex + 1);
  if (!lhsText.trim() || !rhsText.trim()) {
    throw new ParseError('Both sides of the equation are required', eqIndex, src);
  }
  return { lhs: parse(lhsText, opts), rhs: parse(rhsText, opts) };
}

export default { parse, parseEquation, tokenize };
