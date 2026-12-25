/**
 * Safe expression parser and evaluator for complex arithmetic.
 *
 * The parser is a recursive-descent/Pratt hybrid producing a small AST; no
 * JavaScript evaluation is used. It accepts natural notation: unicode
 * operators, implicit multiplication, absolute-value bars, superscript
 * exponents, degree literals, polar angle syntax and a library of complex
 * functions. Exact rationals are preserved wherever an operation or special
 * angle value stays rational.
 */

import {
  Rational,
  NumericError,
  DivisionByZeroError,
  formatRational,
} from './numeric.js';
import {
  Complex,
  ComplexError,
  exactTrigFromDegrees,
  exactPolarDegrees,
  specialSinCosDegrees,
} from './complex.js';

export class ComplexParseError extends ComplexError {
  constructor(message, position = null, code = 'ERR_PARSE') {
    super(message, code);
    this.name = 'ComplexParseError';
    this.position = position;
  }
}

export class ComplexEvalError extends ComplexError {
  constructor(message, position = null, code = 'ERR_EVAL') {
    super(message, code);
    this.name = 'ComplexEvalError';
    this.position = position;
  }
}

// ---------------------------------------------------------------------------
// Tokenizer
// ---------------------------------------------------------------------------

const SUPERSCRIPTS = new Map([
  ['⁰', '0'], ['¹', '1'], ['²', '2'], ['³', '3'], ['⁴', '4'],
  ['⁵', '5'], ['⁶', '6'], ['⁷', '7'], ['⁸', '8'], ['⁹', '9'],
  ['⁻', '-'], ['⁺', '+'],
]);

function isDigit(ch) {
  return ch >= '0' && ch <= '9';
}

function isIdentStart(ch) {
  if (!ch) return false;
  if ((ch >= 'a' && ch <= 'z') || (ch >= 'A' && ch <= 'Z') || ch === '_') return true;
  return ch.codePointAt(0) > 127 && /\p{L}/u.test(ch);
}

function isIdentPart(ch) {
  if (!ch) return false;
  if ((ch >= 'a' && ch <= 'z') || (ch >= 'A' && ch <= 'Z') || isDigit(ch) || ch === '_') return true;
  if (SUPERSCRIPTS.has(ch)) return false;
  return ch.codePointAt(0) > 127 && /[\p{L}\p{N}]/u.test(ch);
}

function normalizeOperator(ch) {
  switch (ch) {
    case '×': case '·': case '⋅': case '∗': case '∙': return '*';
    case '÷': case '∕': return '/';
    case '−': case '–': case '—': case '‐': case '‑': return '-';
    case '＋': return '+';
    case '（': return '(';
    case '）': return ')';
    case '［': return '[';
    case '］': return ']';
    case '｛': return '{';
    case '｝': return '}';
    case '，': return ',';
    default: return ch;
  }
}

/** Tokenize an expression into positioned tokens. */
export function tokenize(source) {
  if (typeof source !== 'string') throw new ComplexParseError('Expression must be a string', 1);
  const tokens = [];
  let i = 0;
  const n = source.length;
  while (i < n) {
    const ch = source[i];
    if (/\s/.test(ch)) {
      i += 1;
      continue;
    }
    if (SUPERSCRIPTS.has(ch)) {
      const start = i;
      let text = '';
      while (i < n && SUPERSCRIPTS.has(source[i])) {
        text += SUPERSCRIPTS.get(source[i]);
        i += 1;
      }
      let sign = '';
      if (text[0] === '+' || text[0] === '-') {
        sign = text[0];
        text = text.slice(1);
      }
      if (!/^\d+$/.test(text)) {
        throw new ComplexParseError('Malformed superscript exponent', start + 1);
      }
      tokens.push({ type: 'op', value: '^', pos: start + 1 });
      if (sign === '-') tokens.push({ type: 'op', value: '-', pos: start + 1 });
      tokens.push({
        type: 'number',
        value: new Rational(BigInt(text), 1n),
        text,
        pos: start + 1 + (sign ? 1 : 0),
      });
      continue;
    }
    if (isDigit(ch) || ch === '.') {
      const start = i;
      if (ch === '.') {
        if (!isDigit(source[i + 1])) {
          throw new ComplexParseError("Unexpected '.'", i + 1);
        }
        i += 1;
        while (i < n && isDigit(source[i])) i += 1;
      } else {
        while (i < n && isDigit(source[i])) i += 1;
        if (i < n && source[i] === '.') {
          i += 1;
          while (i < n && isDigit(source[i])) i += 1;
        }
      }
      if (i < n && source[i] === '.') {
        throw new ComplexParseError('Malformed number: multiple decimal points', i + 1);
      }
      if (i < n && (source[i] === 'e' || source[i] === 'E')) {
        let j = i + 1;
        if (j < n && (source[j] === '+' || source[j] === '-')) j += 1;
        if (j < n && isDigit(source[j])) {
          while (j < n && isDigit(source[j])) j += 1;
          i = j;
        }
      }
      const text = source.slice(start, i);
      let value;
      try {
        value = Rational.parseDecimal(text);
      } catch (error) {
        throw new ComplexParseError(error.message, start + 1, 'ERR_NUMBER');
      }
      tokens.push({ type: 'number', value, text, pos: start + 1 });
      continue;
    }
    if (isIdentStart(ch)) {
      const start = i;
      i += 1;
      while (i < n && isIdentPart(source[i])) i += 1;
      tokens.push({ type: 'ident', value: source.slice(start, i), pos: start + 1 });
      continue;
    }
    if (ch === '*' && source[i + 1] === '*') {
      tokens.push({ type: 'op', value: '^', pos: i + 1 });
      i += 2;
      continue;
    }
    const normalized = normalizeOperator(ch);
    if ('+-*/^()[]{},!|%∠°√∛∜∞'.includes(normalized)) {
      if (normalized === '∞') {
        tokens.push({ type: 'ident', value: '∞', pos: i + 1 });
      } else {
        tokens.push({ type: 'op', value: normalized, pos: i + 1 });
      }
      i += 1;
      continue;
    }
    throw new ComplexParseError(`Unexpected character '${ch}'`, i + 1);
  }
  tokens.push({ type: 'eof', value: null, pos: n + 1 });
  return tokens;
}

// ---------------------------------------------------------------------------
// Parser
// ---------------------------------------------------------------------------

const ROOT_PREFIXES = new Map([
  ['√', 'sqrt'],
  ['∛', 'cbrt'],
  ['∜', 'root4'],
]);

class Parser {
  constructor(source) {
    this.source = source;
    this.tokens = tokenize(source);
    this.index = 0;
  }

  peek(offset = 0) {
    return this.tokens[Math.min(this.index + offset, this.tokens.length - 1)];
  }

  previous() {
    return this.tokens[this.index - 1];
  }

  next() {
    const token = this.tokens[this.index];
    this.index += 1;
    return token;
  }

  matchOp(value) {
    const token = this.peek();
    if (token.type === 'op' && token.value === value) {
      this.index += 1;
      return token;
    }
    return null;
  }

  expectOp(value, description = null) {
    const token = this.peek();
    if (token.type === 'op' && token.value === value) {
      this.index += 1;
      return token;
    }
    if (token.type === 'eof') {
      throw new ComplexParseError(
        `Expected ${description || `'${value}'`} before end of expression`,
        token.pos,
      );
    }
    throw new ComplexParseError(
      `Expected ${description || `'${value}'`} but found '${token.value ?? token.type}'`,
      token.pos,
    );
  }

  parse() {
    const first = this.peek();
    if (first.type === 'eof') throw new ComplexParseError('Empty expression', 1);
    const node = this.parseAdditive(new Set());
    const token = this.peek();
    if (token.type !== 'eof') {
      throw new ComplexParseError(`Unexpected token '${token.value ?? token.type}'`, token.pos);
    }
    return node;
  }

  parseAdditive(stop) {
    let left = this.parsePolar(stop);
    while (true) {
      const token = this.peek();
      if (token.type === 'op' && (token.value === '+' || token.value === '-')) {
        this.next();
        const right = this.parsePolar(stop);
        left = { type: 'binary', op: token.value, left, right, pos: token.pos };
      } else {
        break;
      }
    }
    return left;
  }

  parsePolar(stop) {
    let left = this.parseMultiplicative(stop);
    while (true) {
      const token = this.peek();
      if (token.type === 'op' && token.value === '∠') {
        this.next();
        const right = this.parseMultiplicative(stop);
        left = { type: 'binary', op: '∠', left, right, pos: token.pos };
      } else {
        break;
      }
    }
    return left;
  }

  canImplicitMultiply(token, stop) {
    if (token.type === 'number' || token.type === 'ident') return true;
    if (token.type === 'op') {
      if (token.value === '|') return !stop.has('|');
      return ['(', '[', '{', '√', '∛', '∜'].includes(token.value);
    }
    return false;
  }

  parseMultiplicative(stop) {
    let left = this.parseUnary(stop);
    while (true) {
      const token = this.peek();
      if (token.type === 'op' && (token.value === '*' || token.value === '/')) {
        this.next();
        const right = this.parseUnary(stop);
        left = { type: 'binary', op: token.value, left, right, pos: token.pos };
      } else if (this.canImplicitMultiply(token, stop)) {
        const prev = this.previous();
        if (token.type === 'number' && prev && prev.type === 'number') {
          throw new ComplexParseError('Two numbers cannot be multiplied implicitly', token.pos);
        }
        const right = this.parseUnary(stop);
        left = { type: 'binary', op: '*', left, right, pos: token.pos, implicit: true };
      } else {
        break;
      }
    }
    return left;
  }

  parseUnary(stop) {
    const token = this.peek();
    if (token.type === 'op' && (token.value === '+' || token.value === '-')) {
      this.next();
      const arg = this.parseUnary(stop);
      return { type: 'unary', op: token.value, arg, pos: token.pos };
    }
    return this.parsePower(stop);
  }

  parsePower(stop) {
    const base = this.parsePostfix(stop);
    const token = this.peek();
    if (token.type === 'op' && token.value === '^') {
      this.next();
      const exponent = this.parseUnary(stop);
      return { type: 'binary', op: '^', left: base, right: exponent, pos: token.pos };
    }
    return base;
  }

  parsePostfix(stop) {
    let node = this.parsePrimary(stop);
    while (true) {
      const token = this.peek();
      if (token.type === 'op' && (token.value === '!' || token.value === '%' || token.value === '°')) {
        this.next();
        node = { type: 'postfix', op: token.value, arg: node, pos: token.pos };
      } else {
        break;
      }
    }
    return node;
  }

  parsePrimary(stop) {
    const token = this.peek();
    if (token.type === 'number') {
      this.next();
      return { type: 'number', value: token.value, text: token.text, pos: token.pos };
    }
    if (token.type === 'ident') {
      this.next();
      if (this.peek().type === 'op' && this.peek().value === '(') {
        this.next();
        const args = [];
        if (!(this.peek().type === 'op' && this.peek().value === ')')) {
          while (true) {
            args.push(this.parseAdditive(stop));
            if (this.matchOp(',')) {
              if (this.peek().type === 'op' && this.peek().value === ')') {
                throw new ComplexParseError('Missing argument before )', this.peek().pos);
              }
              continue;
            }
            break;
          }
        }
        const close = this.peek();
        if (!(close.type === 'op' && close.value === ')')) {
          throw new ComplexParseError(
            close.type === 'eof'
              ? `Expected ')' to close '${token.value}(' opened at position ${token.pos}`
              : `Expected ')' but found '${close.value ?? close.type}'`,
            close.pos,
          );
        }
        this.next();
        return { type: 'call', name: token.value, args, pos: token.pos };
      }
      return { type: 'ident', name: token.value, pos: token.pos };
    }
    if (token.type === 'op') {
      if (token.value === '(' || token.value === '[' || token.value === '{') {
        const pairs = { '(': ')', '[': ']', '{': '}' };
        this.next();
        const inner = this.parseAdditive(stop);
        const close = this.peek();
        const expected = pairs[token.value];
        if (!(close.type === 'op' && close.value === expected)) {
          throw new ComplexParseError(
            close.type === 'eof'
              ? `Expected '${expected}' to close '${token.value}' opened at position ${token.pos}`
              : `Expected '${expected}' but found '${close.value ?? close.type}'`,
            close.pos,
          );
        }
        this.next();
        return inner;
      }
      if (token.value === '|') {
        this.next();
        const innerStop = new Set(stop);
        innerStop.add('|');
        const inner = this.parseAdditive(innerStop);
        const close = this.peek();
        if (!(close.type === 'op' && close.value === '|')) {
          throw new ComplexParseError(
            close.type === 'eof'
              ? `Expected '|' to close absolute value opened at position ${token.pos}`
              : `Expected '|' but found '${close.value ?? close.type}'`,
            close.pos,
          );
        }
        this.next();
        return { type: 'call', name: 'abs', args: [inner], pos: token.pos };
      }
      if (ROOT_PREFIXES.has(token.value)) {
        this.next();
        const arg = this.parseUnary(stop);
        return { type: 'call', name: ROOT_PREFIXES.get(token.value), args: [arg], pos: token.pos };
      }
    }
    if (token.type === 'eof') {
      throw new ComplexParseError('Unexpected end of expression', token.pos);
    }
    throw new ComplexParseError(`Unexpected token '${token.value ?? token.type}'`, token.pos);
  }
}

/** Parse an expression string into an AST. */
export function parse(source) {
  return new Parser(source).parse();
}

// ---------------------------------------------------------------------------
// Evaluation helpers
// ---------------------------------------------------------------------------

function createContext(options) {
  const angleMode = options.angleMode || 'rad';
  if (!['rad', 'deg', 'grad'].includes(angleMode)) {
    throw new ComplexEvalError(`Unknown angle mode: ${angleMode}`, null, 'ERR_ANGLE_MODE');
  }
  return {
    angleMode,
    exact: options.exact !== false,
    variables: options.variables || null,
    functions: options.functions || null,
    constants: options.constants || null,
  };
}

function mapHas(map, key) {
  if (!map) return false;
  if (map instanceof Map) return map.has(key);
  return Object.prototype.hasOwnProperty.call(map, key);
}

function mapGet(map, key) {
  if (map instanceof Map) return map.get(key);
  return map[key];
}

function toComplexValue(value, name, position, ctx) {
  if (value instanceof Complex) return value;
  if (value instanceof Rational || typeof value === 'bigint' || typeof value === 'number') {
    if (typeof value === 'number' && !ctx.exact) return Complex.fromFloat(value, 0);
    return new Complex(value, 0);
  }
  throw new ComplexEvalError(`Value for '${name}' is not a number`, position, 'ERR_VALUE');
}

function builtinConstant(name, ctx) {
  switch (name) {
    case 'pi':
    case 'π':
      return Complex.fromFloat(Math.PI, 0);
    case 'tau':
    case 'τ':
      return Complex.fromFloat(2 * Math.PI, 0);
    case 'e':
      return Complex.fromFloat(Math.E, 0);
    case 'phi':
    case 'φ':
      return Complex.fromFloat((1 + Math.sqrt(5)) / 2, 0);
    case 'i':
    case 'j':
      return ctx.exact ? Complex.I : Complex.fromFloat(0, 1);
    case '∞':
      return Complex.fromFloat(Infinity, 0);
    default:
      return null;
  }
}

function lookupName(name, ctx) {
  if (mapHas(ctx.variables, name)) {
    return toComplexValue(mapGet(ctx.variables, name), name, null, ctx);
  }
  if (mapHas(ctx.constants, name)) {
    return toComplexValue(mapGet(ctx.constants, name), name, null, ctx);
  }
  return builtinConstant(name, ctx);
}

function lookupMaybe(name, ctx) {
  try {
    return lookupName(name, ctx);
  } catch {
    return null;
  }
}

function evalRationalAst(node, ctx) {
  if (!ctx.exact) return null;
  switch (node.type) {
    case 'number':
      return node.value;
    case 'ident': {
      const value = lookupMaybe(node.name, ctx);
      if (value && value.exact && value.imRat.n === 0n) return value.reRat;
      return null;
    }
    case 'unary': {
      const inner = evalRationalAst(node.arg, ctx);
      if (inner === null) return null;
      return node.op === '-' ? inner.neg() : inner;
    }
    case 'binary': {
      if (node.op === '∠') return null;
      const a = evalRationalAst(node.left, ctx);
      if (a === null) return null;
      const b = evalRationalAst(node.right, ctx);
      if (b === null) return null;
      if (node.op === '+') return a.add(b);
      if (node.op === '-') return a.sub(b);
      if (node.op === '*') return a.mul(b);
      if (node.op === '/') {
        if (b.isZero()) return null;
        return a.div(b);
      }
      if (node.op === '^') {
        if (!b.isInteger()) return null;
        const exp = b.n;
        if (exp > 200n || exp < -200n) return null;
        if (a.isZero() && exp < 0n) return null;
        return a.powInt(exp);
      }
      return null;
    }
    case 'postfix': {
      if (node.op === '%') {
        const inner = evalRationalAst(node.arg, ctx);
        return inner === null ? null : inner.div(new Rational(100n, 1n));
      }
      return null;
    }
    default:
      return null;
  }
}

function extractPiMultiple(node, ctx) {
  switch (node.type) {
    case 'number':
      return node.value.isZero() ? Rational.ZERO : null;
    case 'ident': {
      if (node.name === 'pi' || node.name === 'π') {
        if (mapHas(ctx.variables, node.name) || mapHas(ctx.constants, node.name)) return null;
        return Rational.ONE;
      }
      return null;
    }
    case 'unary': {
      const inner = extractPiMultiple(node.arg, ctx);
      if (inner === null) return null;
      return node.op === '-' ? inner.neg() : inner;
    }
    case 'binary': {
      if (node.op === '+') {
        const a = extractPiMultiple(node.left, ctx);
        const b = extractPiMultiple(node.right, ctx);
        return a === null || b === null ? null : a.add(b);
      }
      if (node.op === '-') {
        const a = extractPiMultiple(node.left, ctx);
        const b = extractPiMultiple(node.right, ctx);
        return a === null || b === null ? null : a.sub(b);
      }
      if (node.op === '*') {
        const leftPi = extractPiMultiple(node.left, ctx);
        if (leftPi !== null) {
          const rightRat = evalRationalAst(node.right, ctx);
          if (rightRat !== null) return leftPi.mul(rightRat);
        }
        const rightPi = extractPiMultiple(node.right, ctx);
        if (rightPi !== null) {
          const leftRat = evalRationalAst(node.left, ctx);
          if (leftRat !== null) return rightPi.mul(leftRat);
        }
        return null;
      }
      if (node.op === '/') {
        const leftPi = extractPiMultiple(node.left, ctx);
        if (leftPi === null) return null;
        const rightRat = evalRationalAst(node.right, ctx);
        if (rightRat === null || rightRat.isZero()) return null;
        return leftPi.div(rightRat);
      }
      return null;
    }
    default:
      return null;
  }
}

const GRAD_TO_DEG = new Rational(9n, 10n);
const DEG_TO_GRAD = new Rational(10n, 9n);

function nodeToDegreesRat(node, ctx) {
  if (!ctx.exact) return null;
  if (node.type === 'unary') {
    const inner = nodeToDegreesRat(node.arg, ctx);
    if (inner === null) return null;
    return node.op === '-' ? inner.neg() : inner;
  }
  if (node.type === 'postfix' && node.op === '°') {
    return evalRationalAst(node.arg, ctx);
  }
  if (ctx.angleMode === 'deg') return evalRationalAst(node, ctx);
  if (ctx.angleMode === 'grad') {
    const grads = evalRationalAst(node, ctx);
    return grads === null ? null : grads.mul(GRAD_TO_DEG);
  }
  const piMultiple = extractPiMultiple(node, ctx);
  if (piMultiple === null) return null;
  return piMultiple.mul(new Rational(180n, 1n));
}

function modDegreesRat(degrees) {
  const modulus = 360n * degrees.d;
  let n = degrees.n % modulus;
  if (n < 0n) n += modulus;
  return new Rational(n, degrees.d);
}

function isDegreeLiteral(node) {
  if (node.type === 'unary') return isDegreeLiteral(node.arg);
  return node.type === 'postfix' && node.op === '°';
}

function containsDegreeLiteral(node) {
  if (!node || typeof node !== 'object') return false;
  if (node.type === 'postfix' && node.op === '°') return true;
  if (node.arg && containsDegreeLiteral(node.arg)) return true;
  if (node.left && containsDegreeLiteral(node.left)) return true;
  if (node.right && containsDegreeLiteral(node.right)) return true;
  if (node.args) {
    for (const arg of node.args) {
      if (containsDegreeLiteral(arg)) return true;
    }
  }
  return false;
}

/** Evaluate an angle expression entirely in degrees (degree literals are units). */
function evalDegreeRationalAst(node, ctx) {
  if (!ctx.exact) return null;
  switch (node.type) {
    case 'number':
      return node.value;
    case 'ident': {
      const value = lookupMaybe(node.name, ctx);
      if (value && value.exact && value.imRat.n === 0n) return value.reRat;
      return null;
    }
    case 'unary': {
      const inner = evalDegreeRationalAst(node.arg, ctx);
      if (inner === null) return null;
      return node.op === '-' ? inner.neg() : inner;
    }
    case 'binary': {
      if (node.op === '∠') return null;
      const a = evalDegreeRationalAst(node.left, ctx);
      if (a === null) return null;
      const b = evalDegreeRationalAst(node.right, ctx);
      if (b === null) return null;
      if (node.op === '+') return a.add(b);
      if (node.op === '-') return a.sub(b);
      if (node.op === '*') return a.mul(b);
      if (node.op === '/') {
        if (b.isZero()) return null;
        return a.div(b);
      }
      if (node.op === '^') {
        if (!b.isInteger()) return null;
        const exp = b.n;
        if (exp > 200n || exp < -200n) return null;
        if (a.isZero() && exp < 0n) return null;
        return a.powInt(exp);
      }
      return null;
    }
    case 'postfix': {
      if (node.op === '°') return evalDegreeRationalAst(node.arg, ctx);
      if (node.op === '%') {
        const inner = evalDegreeRationalAst(node.arg, ctx);
        return inner === null ? null : inner.div(new Rational(100n, 1n));
      }
      return null;
    }
    default:
      return null;
  }
}

function degreeUnitContext(ctx) {
  return { ...ctx, angleMode: 'deg', degreeLiteralIsUnit: true };
}

function angleFromDegrees(degrees, ctx) {
  if (degrees.isZero()) return Complex.ZERO;
  if (ctx.angleMode === 'deg') return Complex.fromRat(degrees, Rational.ZERO);
  if (ctx.angleMode === 'grad') return Complex.fromRat(degrees.mul(DEG_TO_GRAD), Rational.ZERO);
  return Complex.fromFloat((degrees.toNumber() * Math.PI) / 180, 0);
}

function cisFromDegreesNumber(degrees) {
  let k = degrees % 360;
  if (k < 0) k += 360;
  const special = specialSinCosDegrees(k);
  if (special) return Complex.fromFloat(special.cos, special.sin);
  const radians = (k * Math.PI) / 180;
  return Complex.fromFloat(Math.cos(radians), Math.sin(radians));
}

function trigFromDegreesNumber(degrees, fn, position) {
  let k = degrees % 360;
  if (k < 0) k += 360;
  const special = specialSinCosDegrees(k);
  if (special) {
    if (fn === 'sin') return Complex.fromFloat(special.sin, 0);
    if (fn === 'cos') return Complex.fromFloat(special.cos, 0);
    if (special.cos === 0) {
      throw new ComplexEvalError('tan is undefined at this angle', position, 'ERR_DOMAIN');
    }
    return Complex.fromFloat(special.sin / special.cos, 0);
  }
  const radians = (k * Math.PI) / 180;
  if (fn === 'sin') return Complex.fromFloat(Math.sin(radians), 0);
  if (fn === 'cos') return Complex.fromFloat(Math.cos(radians), 0);
  return Complex.fromFloat(Math.tan(radians), 0);
}

function trigFromRadiansNumber(radians, fn) {
  if (fn === 'sin') return Complex.fromFloat(Math.sin(radians), 0);
  if (fn === 'cos') return Complex.fromFloat(Math.cos(radians), 0);
  return Complex.fromFloat(Math.tan(radians), 0);
}

function evalTrigValue(fn, argNode, node, ctx) {
  if (ctx.exact) {
    let degrees = nodeToDegreesRat(argNode, ctx);
    if (degrees === null && containsDegreeLiteral(argNode)) {
      degrees = evalDegreeRationalAst(argNode, ctx);
    }
    if (degrees !== null) {
      const exact = exactTrigFromDegrees(degrees, fn);
      if (exact) {
        if (exact.undefined) {
          throw new ComplexEvalError(
            `tan is undefined at ${formatRational(degrees, { precision: 6 })} degrees`,
            node.pos,
            'ERR_DOMAIN',
          );
        }
        return exact.value;
      }
      const reduced = modDegreesRat(degrees).toNumber();
      return trigFromDegreesNumber(reduced, fn, node.pos);
    }
  }
  if (containsDegreeLiteral(argNode)) {
    const degreeValue = evalNode(argNode, degreeUnitContext(ctx));
    if (degreeValue.isReal()) return trigFromDegreesNumber(degreeValue.re, fn, node.pos);
    const radians = degreeValue.mul(Complex.fromFloat(Math.PI / 180, 0));
    if (fn === 'sin') return radians.sin();
    if (fn === 'cos') return radians.cos();
    return radians.tan();
  }
  const value = evalNode(argNode, ctx);
  if (value.isReal()) {
    if (isDegreeLiteral(argNode)) {
      const degrees = (value.re * 180) / Math.PI;
      const special = specialSinCosDegrees(degrees);
      if (special) {
        if (fn === 'sin') return Complex.fromFloat(special.sin, 0);
        if (fn === 'cos') return Complex.fromFloat(special.cos, 0);
        if (special.cos === 0) {
          throw new ComplexEvalError('tan is undefined at this angle', node.pos, 'ERR_DOMAIN');
        }
        return Complex.fromFloat(special.sin / special.cos, 0);
      }
      return trigFromRadiansNumber(value.re, fn);
    }
    if (ctx.angleMode === 'deg') return trigFromDegreesNumber(value.re, fn, node.pos);
    if (ctx.angleMode === 'grad') return trigFromDegreesNumber(value.re * 0.9, fn, node.pos);
    return trigFromRadiansNumber(value.re, fn);
  }
  if (fn === 'sin') return value.sin();
  if (fn === 'cos') return value.cos();
  return value.tan();
}

function evalCisUnit(thetaNode, node, ctx) {
  if (ctx.exact) {
    let degrees = nodeToDegreesRat(thetaNode, ctx);
    if (degrees === null && containsDegreeLiteral(thetaNode)) {
      degrees = evalDegreeRationalAst(thetaNode, ctx);
    }
    if (degrees !== null) {
      const exact = exactPolarDegrees(Rational.ONE, degrees);
      if (exact) return exact;
      return cisFromDegreesNumber(modDegreesRat(degrees).toNumber());
    }
  }
  if (containsDegreeLiteral(thetaNode)) {
    const degreeValue = evalNode(thetaNode, degreeUnitContext(ctx));
    if (!degreeValue.isReal()) {
      throw new ComplexEvalError('Angle must be a real number', node.pos, 'ERR_DOMAIN');
    }
    return cisFromDegreesNumber(degreeValue.re);
  }
  const angle = evalNode(thetaNode, ctx);
  if (!angle.isReal()) {
    throw new ComplexEvalError('Angle must be a real number', node.pos, 'ERR_DOMAIN');
  }
  if (isDegreeLiteral(thetaNode)) {
    const degrees = (angle.re * 180) / Math.PI;
    const special = specialSinCosDegrees(degrees);
    if (special) return Complex.fromFloat(special.cos, special.sin);
    return Complex.fromFloat(Math.cos(angle.re), Math.sin(angle.re));
  }
  if (ctx.angleMode === 'deg') return cisFromDegreesNumber(angle.re);
  if (ctx.angleMode === 'grad') return cisFromDegreesNumber(angle.re * 0.9);
  return Complex.fromFloat(Math.cos(angle.re), Math.sin(angle.re));
}

function evalPolarNodes(radiusNode, thetaNode, node, ctx) {
  const unit = evalCisUnit(thetaNode, node, ctx);
  const radius = evalNode(radiusNode, ctx);
  if (!radius.isReal()) {
    throw new ComplexEvalError('Radius must be a real number', node.pos, 'ERR_DOMAIN');
  }
  if (radius.exact) {
    if (radius.reRat.n === 0n) return Complex.ZERO;
    return Complex.fromRat(radius.reRat, Rational.ZERO).mul(unit);
  }
  return Complex.fromFloat(radius.re, 0).mul(unit);
}

function requireArity(name, nodes, min, max, position) {
  if (nodes.length < min || nodes.length > max) {
    let expected;
    if (min === max) expected = `${min} argument${min === 1 ? '' : 's'}`;
    else expected = `${min} to ${max} arguments`;
    throw new ComplexEvalError(`${name} expects ${expected}, got ${nodes.length}`, position, 'ERR_ARITY');
  }
}

function requireReal(z, name, position) {
  if (!z.isReal()) {
    throw new ComplexEvalError(`${name} requires a real number`, position, 'ERR_DOMAIN');
  }
}

function requireIntegerBigInt(z, name, position) {
  if (z.exact) {
    if (z.imRat.n !== 0n || !z.reRat.isInteger()) {
      throw new ComplexEvalError(`${name} requires an integer`, position, 'ERR_DOMAIN');
    }
    return z.reRat.n;
  }
  if (z.im !== 0 || !Number.isInteger(z.re) || !Number.isFinite(z.re)) {
    throw new ComplexEvalError(`${name} requires an integer`, position, 'ERR_DOMAIN');
  }
  return BigInt(z.re);
}

function rationalFloor(r) {
  let q = r.n / r.d;
  if (r.n < 0n && r.n % r.d !== 0n) q -= 1n;
  return q;
}

function rationalCeil(r) {
  let q = r.n / r.d;
  if (r.n > 0n && r.n % r.d !== 0n) q += 1n;
  return q;
}

function rationalRound(r) {
  const neg = r.n < 0n;
  const absN = neg ? -r.n : r.n;
  let q = absN / r.d;
  const rem = absN % r.d;
  if (rem * 2n >= r.d) q += 1n;
  return neg ? -q : q;
}

function integerComplex(bigintValue) {
  return Complex.fromRat(new Rational(bigintValue, 1n), Rational.ZERO);
}

function factorialBigInt(n) {
  if (n < 0n) throw new ComplexEvalError('Factorial requires a non-negative integer', null, 'ERR_DOMAIN');
  if (n > 10000n) throw new ComplexEvalError('Factorial argument is too large', null, 'ERR_RANGE');
  let result = 1n;
  for (let i = 2n; i <= n; i += 1n) result *= i;
  return result;
}

function binomialBigInt(n, k) {
  if (k < 0n || n < 0n || k > n) {
    throw new ComplexEvalError('nCr requires integers with 0 <= r <= n', null, 'ERR_DOMAIN');
  }
  let kk = k > n - k ? n - k : k;
  let result = 1n;
  for (let i = 1n; i <= kk; i += 1n) {
    result = (result * (n - kk + i)) / i;
  }
  return result;
}

function permutationBigInt(n, k) {
  if (k < 0n || n < 0n || k > n) {
    throw new ComplexEvalError('nPr requires integers with 0 <= r <= n', null, 'ERR_DOMAIN');
  }
  let result = 1n;
  for (let i = 0n; i < k; i += 1n) result *= n - i;
  return result;
}

const ASIN_EXACT = new Map([
  ['0', Rational.ZERO],
  ['1/2', new Rational(30n, 1n)],
  ['1', new Rational(90n, 1n)],
  ['-1/2', new Rational(-30n, 1n)],
  ['-1', new Rational(-90n, 1n)],
]);

const ACOS_EXACT = new Map([
  ['1', Rational.ZERO],
  ['1/2', new Rational(60n, 1n)],
  ['0', new Rational(90n, 1n)],
  ['-1/2', new Rational(120n, 1n)],
  ['-1', new Rational(180n, 1n)],
]);

const ATAN_EXACT = new Map([
  ['0', Rational.ZERO],
  ['1', new Rational(45n, 1n)],
  ['-1', new Rational(-45n, 1n)],
]);

function evalInverseTrig(fn, argNode, node, ctx) {
  const value = evalNode(argNode, ctx);
  if (value.isZero() && fn !== 'acos') return Complex.ZERO;
  if (ctx.exact && value.exact && value.imRat.n === 0n) {
    const table = fn === 'asin' ? ASIN_EXACT : fn === 'acos' ? ACOS_EXACT : ATAN_EXACT;
    const degrees = table.get(value.reRat.toString());
    if (degrees !== undefined) return angleFromDegrees(degrees, ctx);
  }
  if (fn === 'asin') return value.asin();
  if (fn === 'acos') return value.acos();
  return value.atan();
}

function evalReciprocalInverseTrig(fn, argNode, node, ctx) {
  const value = evalNode(argNode, ctx);
  if (fn === 'acot' && value.isZero()) {
    return angleFromDegrees(new Rational(90n, 1n), ctx);
  }
  const reciprocal = value.inv();
  if (reciprocal.isZero()) return Complex.ZERO;
  if (ctx.exact && reciprocal.exact && reciprocal.imRat.n === 0n) {
    const table = fn === 'asec' ? ACOS_EXACT : fn === 'acsc' ? ASIN_EXACT : ATAN_EXACT;
    const degrees = table.get(reciprocal.reRat.toString());
    if (degrees !== undefined) return angleFromDegrees(degrees, ctx);
  }
  if (fn === 'asec') return value.asec();
  if (fn === 'acsc') return value.acsc();
  return value.acot();
}

function exactAxisAngleDegrees(z) {
  if (!z.exact) return null;
  if (z.isZero()) return Rational.ZERO;
  if (z.imRat.n === 0n) return z.reRat.n > 0n ? Rational.ZERO : new Rational(180n, 1n);
  if (z.reRat.n === 0n) return z.imRat.n > 0n ? new Rational(90n, 1n) : new Rational(-90n, 1n);
  return null;
}

function evalAtan2(yNode, xNode, node, ctx) {
  const y = evalNode(yNode, ctx);
  const x = evalNode(xNode, ctx);
  requireReal(y, 'atan2', node.pos);
  requireReal(x, 'atan2', node.pos);
  if (y.isZero() && x.isZero()) {
    throw new ComplexEvalError('atan2(0, 0) is undefined', node.pos, 'ERR_DOMAIN');
  }
  if (ctx.exact && y.exact && x.exact) {
    const yn = y.reRat.n;
    const xn = x.reRat.n;
    if (yn === 0n) {
      return angleFromDegrees(xn > 0n ? Rational.ZERO : new Rational(180n, 1n), ctx);
    }
    if (xn === 0n) {
      return angleFromDegrees(new Rational(yn > 0n ? 90n : -90n, 1n), ctx);
    }
    const ay = y.reRat.abs();
    const ax = x.reRat.abs();
    if (ay.equals(ax)) {
      let degrees;
      if (xn > 0n && yn > 0n) degrees = 45n;
      else if (xn < 0n && yn > 0n) degrees = 135n;
      else if (xn < 0n && yn < 0n) degrees = -135n;
      else degrees = -45n;
      return angleFromDegrees(new Rational(degrees, 1n), ctx);
    }
  }
  const radians = Math.atan2(y.re, x.re);
  if (ctx.angleMode === 'deg') return Complex.fromFloat((radians * 180) / Math.PI, 0);
  if (ctx.angleMode === 'grad') return Complex.fromFloat((radians * 200) / Math.PI, 0);
  return Complex.fromFloat(radians, 0);
}

// ---------------------------------------------------------------------------
// Built-in function library
// ---------------------------------------------------------------------------

const BUILTINS = Object.create(null);

function defineBuiltin(names, min, max, runner) {
  for (const name of names) BUILTINS[name] = { min, max, run: runner };
}

defineBuiltin(['sqrt'], 1, 1, (args, node, ctx) => evalNode(args[0], ctx).sqrt());
defineBuiltin(['cbrt'], 1, 1, (args, node, ctx) => evalNode(args[0], ctx).cbrt());
defineBuiltin(['root4'], 1, 1, (args, node, ctx) => evalNode(args[0], ctx).root(4));
defineBuiltin(['root', 'nthroot', 'nth_root'], 2, 2, (args, node, ctx) => {
  const value = evalNode(args[0], ctx);
  const degree = requireIntegerBigInt(evalNode(args[1], ctx), 'root', node.pos);
  if (degree < 1n) throw new ComplexEvalError('Root degree must be a positive integer', node.pos, 'ERR_DOMAIN');
  if (degree > 100000n) throw new ComplexEvalError('Root degree is too large', node.pos, 'ERR_RANGE');
  return value.root(Number(degree));
});
defineBuiltin(['abs', 'modulus', 'magnitude'], 1, 1, (args, node, ctx) => {
  const value = evalNode(args[0], ctx);
  const exact = value.absExact();
  if (exact) return Complex.fromRat(exact, Rational.ZERO);
  return Complex.fromFloat(value.abs(), 0);
});
defineBuiltin(['arg', 'angle'], 1, 1, (args, node, ctx) => {
  const value = evalNode(args[0], ctx);
  if (value.isZero()) return Complex.ZERO;
  if (ctx.exact) {
    const axis = exactAxisAngleDegrees(value);
    if (axis !== null) return angleFromDegrees(axis, ctx);
  }
  const radians = value.arg();
  if (ctx.angleMode === 'deg') return Complex.fromFloat((radians * 180) / Math.PI, 0);
  if (ctx.angleMode === 'grad') return Complex.fromFloat((radians * 200) / Math.PI, 0);
  return Complex.fromFloat(radians, 0);
});
defineBuiltin(['re', 'real'], 1, 1, (args, node, ctx) => {
  const value = evalNode(args[0], ctx);
  if (value.exact) return Complex.fromRat(value.reRat, Rational.ZERO);
  return Complex.fromFloat(value.re, 0);
});
defineBuiltin(['im', 'imag', 'imaginary'], 1, 1, (args, node, ctx) => {
  const value = evalNode(args[0], ctx);
  if (value.exact) return Complex.fromRat(value.imRat, Rational.ZERO);
  return Complex.fromFloat(value.im, 0);
});
defineBuiltin(['conj', 'conjugate'], 1, 1, (args, node, ctx) => evalNode(args[0], ctx).conj());
defineBuiltin(['sign', 'sgn'], 1, 1, (args, node, ctx) => evalNode(args[0], ctx).sign());
defineBuiltin(['inv', 'reciprocal'], 1, 1, (args, node, ctx) => evalNode(args[0], ctx).inv());
defineBuiltin(['pow', 'power'], 2, 2, (args, node, ctx) => evalNode(args[0], ctx).pow(evalNode(args[1], ctx)));

defineBuiltin(['exp'], 1, 1, (args, node, ctx) => evalNode(args[0], ctx).exp());
defineBuiltin(['ln'], 1, 1, (args, node, ctx) => evalNode(args[0], ctx).ln());
defineBuiltin(['log'], 1, 2, (args, node, ctx) => {
  const value = evalNode(args[0], ctx);
  if (args.length === 1) return value.log10();
  return value.log(evalNode(args[1], ctx));
});
defineBuiltin(['log10', 'lg'], 1, 1, (args, node, ctx) => evalNode(args[0], ctx).log10());
defineBuiltin(['log2'], 1, 1, (args, node, ctx) => evalNode(args[0], ctx).log2());

defineBuiltin(['sin'], 1, 1, (args, node, ctx) => evalTrigValue('sin', args[0], node, ctx));
defineBuiltin(['cos'], 1, 1, (args, node, ctx) => evalTrigValue('cos', args[0], node, ctx));
defineBuiltin(['tan'], 1, 1, (args, node, ctx) => evalTrigValue('tan', args[0], node, ctx));
defineBuiltin(['sec'], 1, 1, (args, node, ctx) => {
  const value = evalTrigValue('cos', args[0], node, ctx);
  try {
    return value.inv();
  } catch (error) {
    throw new ComplexEvalError('sec is undefined at this angle', node.pos, 'ERR_DOMAIN');
  }
});
defineBuiltin(['csc'], 1, 1, (args, node, ctx) => {
  const value = evalTrigValue('sin', args[0], node, ctx);
  try {
    return value.inv();
  } catch (error) {
    throw new ComplexEvalError('csc is undefined at this angle', node.pos, 'ERR_DOMAIN');
  }
});
defineBuiltin(['cot'], 1, 1, (args, node, ctx) => {
  const value = evalTrigValue('tan', args[0], node, ctx);
  try {
    return value.inv();
  } catch (error) {
    throw new ComplexEvalError('cot is undefined at this angle', node.pos, 'ERR_DOMAIN');
  }
});

defineBuiltin(['asin'], 1, 1, (args, node, ctx) => evalInverseTrig('asin', args[0], node, ctx));
defineBuiltin(['acos'], 1, 1, (args, node, ctx) => evalInverseTrig('acos', args[0], node, ctx));
defineBuiltin(['atan'], 1, 1, (args, node, ctx) => evalInverseTrig('atan', args[0], node, ctx));
defineBuiltin(['asec'], 1, 1, (args, node, ctx) => evalReciprocalInverseTrig('asec', args[0], node, ctx));
defineBuiltin(['acsc'], 1, 1, (args, node, ctx) => evalReciprocalInverseTrig('acsc', args[0], node, ctx));
defineBuiltin(['acot'], 1, 1, (args, node, ctx) => evalReciprocalInverseTrig('acot', args[0], node, ctx));
defineBuiltin(['atan2'], 2, 2, (args, node, ctx) => evalAtan2(args[0], args[1], node, ctx));

defineBuiltin(['sinh'], 1, 1, (args, node, ctx) => evalNode(args[0], ctx).sinh());
defineBuiltin(['cosh'], 1, 1, (args, node, ctx) => evalNode(args[0], ctx).cosh());
defineBuiltin(['tanh'], 1, 1, (args, node, ctx) => evalNode(args[0], ctx).tanh());
defineBuiltin(['sech'], 1, 1, (args, node, ctx) => evalNode(args[0], ctx).sech());
defineBuiltin(['csch'], 1, 1, (args, node, ctx) => evalNode(args[0], ctx).csch());
defineBuiltin(['coth'], 1, 1, (args, node, ctx) => evalNode(args[0], ctx).coth());
defineBuiltin(['asinh'], 1, 1, (args, node, ctx) => evalNode(args[0], ctx).asinh());
defineBuiltin(['acosh'], 1, 1, (args, node, ctx) => evalNode(args[0], ctx).acosh());
defineBuiltin(['atanh'], 1, 1, (args, node, ctx) => evalNode(args[0], ctx).atanh());
defineBuiltin(['asech'], 1, 1, (args, node, ctx) => evalNode(args[0], ctx).asech());
defineBuiltin(['acsch'], 1, 1, (args, node, ctx) => evalNode(args[0], ctx).acsch());
defineBuiltin(['acoth'], 1, 1, (args, node, ctx) => evalNode(args[0], ctx).acoth());

defineBuiltin(['cis'], 1, 1, (args, node, ctx) => evalPolarNodes(
  { type: 'number', value: Rational.ONE, pos: node.pos },
  args[0],
  node,
  ctx,
));
defineBuiltin(['polar', 'rect'], 2, 2, (args, node, ctx) => evalPolarNodes(args[0], args[1], node, ctx));

defineBuiltin(['floor'], 1, 1, (args, node, ctx) => {
  const value = evalNode(args[0], ctx);
  requireReal(value, 'floor', node.pos);
  if (value.exact) return integerComplex(rationalFloor(value.reRat));
  return Complex.fromFloat(Math.floor(value.re), 0);
});
defineBuiltin(['ceil'], 1, 1, (args, node, ctx) => {
  const value = evalNode(args[0], ctx);
  requireReal(value, 'ceil', node.pos);
  if (value.exact) return integerComplex(rationalCeil(value.reRat));
  return Complex.fromFloat(Math.ceil(value.re), 0);
});
defineBuiltin(['trunc'], 1, 1, (args, node, ctx) => {
  const value = evalNode(args[0], ctx);
  requireReal(value, 'trunc', node.pos);
  if (value.exact) return integerComplex(value.reRat.n / value.reRat.d);
  return Complex.fromFloat(Math.trunc(value.re), 0);
});
defineBuiltin(['round'], 1, 1, (args, node, ctx) => {
  const value = evalNode(args[0], ctx);
  requireReal(value, 'round', node.pos);
  if (value.exact) return integerComplex(rationalRound(value.reRat));
  const rounded = Math.sign(value.re) * Math.round(Math.abs(value.re));
  return Complex.fromFloat(rounded === 0 ? 0 : rounded, 0);
});
defineBuiltin(['mod'], 2, 2, (args, node, ctx) => {
  const a = evalNode(args[0], ctx);
  const b = evalNode(args[1], ctx);
  requireReal(a, 'mod', node.pos);
  requireReal(b, 'mod', node.pos);
  if (b.isZero()) throw new ComplexEvalError('Division by zero in mod', node.pos, 'ERR_DIVISION_BY_ZERO');
  if (a.exact && b.exact) {
    const q = rationalFloor(a.reRat.div(b.reRat));
    return Complex.fromRat(a.reRat.sub(b.reRat.mul(new Rational(q, 1n))), Rational.ZERO);
  }
  return Complex.fromFloat(a.re - b.re * Math.floor(a.re / b.re), 0);
});
defineBuiltin(['gcd'], 2, 8, (args, node, ctx) => {
  let g = 0n;
  for (const argNode of args) {
    const value = requireIntegerBigInt(evalNode(argNode, ctx), 'gcd', node.pos);
    let a = g < 0n ? -g : g;
    let b = value < 0n ? -value : value;
    while (b !== 0n) {
      const t = a % b;
      a = b;
      b = t;
    }
    g = a;
  }
  return integerComplex(g);
});
defineBuiltin(['lcm'], 2, 8, (args, node, ctx) => {
  let result = 1n;
  for (const argNode of args) {
    const value = requireIntegerBigInt(evalNode(argNode, ctx), 'lcm', node.pos);
    const abs = value < 0n ? -value : value;
    if (abs === 0n) return Complex.ZERO;
    let a = result < 0n ? -result : result;
    let b = abs;
    while (b !== 0n) {
      const t = a % b;
      a = b;
      b = t;
    }
    result = (result / a) * abs;
  }
  return integerComplex(result < 0n ? -result : result);
});
defineBuiltin(['fact', 'factorial'], 1, 1, (args, node, ctx) => {
  const n = requireIntegerBigInt(evalNode(args[0], ctx), 'factorial', node.pos);
  try {
    return integerComplex(factorialBigInt(n));
  } catch (error) {
    throw new ComplexEvalError(error.message, node.pos, error.code);
  }
});
defineBuiltin(['ncr', 'binom', 'binomial'], 2, 2, (args, node, ctx) => {
  const n = requireIntegerBigInt(evalNode(args[0], ctx), 'nCr', node.pos);
  const k = requireIntegerBigInt(evalNode(args[1], ctx), 'nCr', node.pos);
  try {
    return integerComplex(binomialBigInt(n, k));
  } catch (error) {
    throw new ComplexEvalError(error.message, node.pos, error.code);
  }
});
defineBuiltin(['npr', 'perm', 'permutations'], 2, 2, (args, node, ctx) => {
  const n = requireIntegerBigInt(evalNode(args[0], ctx), 'nPr', node.pos);
  const k = requireIntegerBigInt(evalNode(args[1], ctx), 'nPr', node.pos);
  try {
    return integerComplex(permutationBigInt(n, k));
  } catch (error) {
    throw new ComplexEvalError(error.message, node.pos, error.code);
  }
});

/** Names of all built-in functions (lowercase keys). */
export function builtinFunctionNames() {
  return Object.keys(BUILTINS).sort();
}

// ---------------------------------------------------------------------------
// AST evaluator
// ---------------------------------------------------------------------------

function callExtraFunction(entry, argValues, name, node) {
  let fn;
  if (typeof entry === 'function') fn = entry;
  else if (entry && typeof entry.fn === 'function') {
    fn = entry.fn;
    const arity = entry.arity;
    if (arity !== undefined && argValues.length !== arity) {
      throw new ComplexEvalError(`${name} expects ${arity} argument${arity === 1 ? '' : 's'}`, node.pos, 'ERR_ARITY');
    }
    if (entry.minArgs !== undefined && argValues.length < entry.minArgs) {
      throw new ComplexEvalError(`${name} expects at least ${entry.minArgs} arguments`, node.pos, 'ERR_ARITY');
    }
    if (entry.maxArgs !== undefined && argValues.length > entry.maxArgs) {
      throw new ComplexEvalError(`${name} expects at most ${entry.maxArgs} arguments`, node.pos, 'ERR_ARITY');
    }
  } else {
    throw new ComplexEvalError(`Function '${name}' is not callable`, node.pos, 'ERR_VALUE');
  }
  const result = fn(...argValues);
  if (result instanceof Complex) return result;
  if (result instanceof Rational || typeof result === 'bigint' || typeof result === 'number') {
    return new Complex(result, 0);
  }
  throw new ComplexEvalError(`Function '${name}' returned an unsupported value`, node.pos, 'ERR_VALUE');
}

function evalNode(node, ctx) {
  switch (node.type) {
    case 'number':
      if (ctx.exact) return Complex.fromRat(node.value, Rational.ZERO);
      return Complex.fromFloat(node.value.toNumber(), 0);
    case 'ident': {
      const value = lookupName(node.name, ctx);
      if (value === null) {
        throw new ComplexEvalError(`Unknown name '${node.name}'`, node.pos, 'ERR_UNKNOWN_NAME');
      }
      return value;
    }
    case 'unary': {
      const value = evalNode(node.arg, ctx);
      return node.op === '-' ? value.neg() : value;
    }
    case 'binary': {
      if (node.op === '∠') return evalPolarNodes(node.left, node.right, node, ctx);
      const left = evalNode(node.left, ctx);
      const right = evalNode(node.right, ctx);
      try {
        if (node.op === '+') return left.add(right);
        if (node.op === '-') return left.sub(right);
        if (node.op === '*') return left.mul(right);
        if (node.op === '/') return left.div(right);
        if (node.op === '^') return left.pow(right);
      } catch (error) {
        if (error instanceof DivisionByZeroError) {
          throw new ComplexEvalError('Division by zero', node.pos, 'ERR_DIVISION_BY_ZERO');
        }
        if (error instanceof ComplexError) {
          if (error.position === undefined || error.position === null) {
            throw new ComplexEvalError(error.message, node.pos, error.code);
          }
          throw error;
        }
        if (error instanceof NumericError) {
          throw new ComplexEvalError(error.message, node.pos, error.code);
        }
        throw error;
      }
      throw new ComplexEvalError(`Unknown operator '${node.op}'`, node.pos);
    }
    case 'postfix': {
      if (node.op === '°') {
        const value = evalNode(node.arg, ctx);
        if (value.isZero()) return Complex.ZERO;
        if (ctx.degreeLiteralIsUnit) return value;
        const factor = Complex.fromFloat(Math.PI / 180, 0);
        return value.mul(factor);
      }
      if (node.op === '%') {
        return evalNode(node.arg, ctx).div(Complex.fromRat(new Rational(100n, 1n), Rational.ZERO));
      }
      if (node.op === '!') {
        const value = evalNode(node.arg, ctx);
        try {
          const n = requireIntegerBigInt(value, 'factorial', node.pos);
          return integerComplex(factorialBigInt(n));
        } catch (error) {
          if (error instanceof ComplexEvalError) throw error;
          throw new ComplexEvalError(error.message, node.pos, error.code);
        }
      }
      throw new ComplexEvalError(`Unknown postfix operator '${node.op}'`, node.pos);
    }
    case 'call': {
      const name = node.name;
      const lower = name.toLowerCase();
      if (ctx.functions && mapHas(ctx.functions, name)) {
        const entry = mapGet(ctx.functions, name);
        const argValues = node.args.map((arg) => evalNode(arg, ctx));
        return callExtraFunction(entry, argValues, name, node);
      }
      if (Object.prototype.hasOwnProperty.call(BUILTINS, lower)) {
        const builtin = BUILTINS[lower];
        requireArity(lower, node.args, builtin.min, builtin.max, node.pos);
        try {
          return builtin.run(node.args, node, ctx);
        } catch (error) {
          if (error instanceof ComplexEvalError) throw error;
          if (error instanceof ComplexError) {
            throw new ComplexEvalError(error.message, node.pos, error.code);
          }
          if (error instanceof DivisionByZeroError) {
            throw new ComplexEvalError('Division by zero', node.pos, 'ERR_DIVISION_BY_ZERO');
          }
          if (error instanceof NumericError) {
            throw new ComplexEvalError(error.message, node.pos, error.code);
          }
          throw error;
        }
      }
      // A constant or variable followed by parentheses is implicit multiplication.
      const resolved = lookupMaybe(name, ctx);
      if (resolved !== null) {
        if (node.args.length !== 1) {
          throw new ComplexEvalError(`'${name}' is not a function`, node.pos, 'ERR_UNKNOWN_FUNCTION');
        }
        return resolved.mul(evalNode(node.args[0], ctx));
      }
      throw new ComplexEvalError(`Unknown function '${name}'`, node.pos, 'ERR_UNKNOWN_FUNCTION');
    }
    default:
      throw new ComplexEvalError(`Unknown AST node '${node.type}'`, node.pos);
  }
}

/** Evaluate an expression string or AST and return a Complex value. */
export function evaluate(expression, options = {}) {
  const ctx = createContext(options);
  const ast = typeof expression === 'string' ? parse(expression) : expression;
  try {
    return evalNode(ast, ctx);
  } catch (error) {
    if (error instanceof ComplexError) throw error;
    if (error instanceof DivisionByZeroError) {
      throw new ComplexEvalError('Division by zero', null, 'ERR_DIVISION_BY_ZERO');
    }
    if (error instanceof NumericError) {
      throw new ComplexEvalError(error.message, null, error.code);
    }
    throw error;
  }
}

/** Non-throwing evaluation returning { ok, value } or { ok, error }. */
export function tryEvaluate(expression, options = {}) {
  try {
    return { ok: true, value: evaluate(expression, options) };
  } catch (error) {
    return { ok: false, error };
  }
}

/** Parse and evaluate a complex expression (alias for evaluate). */
export function parseComplex(expression, options = {}) {
  return evaluate(expression, options);
}

/** Parse and evaluate a complex expression, returning a Complex value. */
export function evaluateComplex(expression, options = {}) {
  return evaluate(expression, options);
}
