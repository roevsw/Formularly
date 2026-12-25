// A small, safe expression parser and numerical evaluator used only to check
// structural equivalence of calculator output (for example, that a derivative
// result is the same function as the expected formula). It never calls eval or
// Function and supports the arithmetic, functions and constants that calculator
// results normally contain.

import { normalizeUnicodeMath } from './rat.js';

export class ExprError extends Error {
  constructor(message, position = 0) {
    super(message);
    this.name = 'ExprError';
    this.position = position;
  }
}

const CONSTANTS = new Map([
  ['pi', Math.PI],
  ['e', Math.E],
  ['tau', 2 * Math.PI],
  ['phi', (1 + Math.sqrt(5)) / 2],
]);

const FUNCTION_ARITY = new Map([
  ['sin', [1, 1]], ['cos', [1, 1]], ['tan', [1, 1]],
  ['asin', [1, 1]], ['acos', [1, 1]], ['atan', [1, 1]], ['atan2', [2, 2]],
  ['sinh', [1, 1]], ['cosh', [1, 1]], ['tanh', [1, 1]],
  ['asinh', [1, 1]], ['acosh', [1, 1]], ['atanh', [1, 1]],
  ['exp', [1, 1]], ['ln', [1, 1]], ['log', [1, 2]], ['log10', [1, 1]], ['log2', [1, 1]],
  ['sqrt', [1, 1]], ['cbrt', [1, 1]], ['root', [2, 2]], ['abs', [1, 1]],
  ['sign', [1, 1]], ['floor', [1, 1]], ['ceil', [1, 1]], ['round', [1, 1]],
  ['factorial', [1, 1]], ['gamma', [1, 1]], ['nCr', [2, 2]], ['nPr', [2, 2]],
  ['min', [1, 8]], ['max', [1, 8]], ['pow', [2, 2]], ['mod', [2, 2]], ['hypot', [2, 8]],
  ['gcd', [2, 2]], ['lcm', [2, 2]],
]);

const KNOWN_FUNCTIONS = new Set(FUNCTION_ARITY.keys());

function isFunctionName(name) {
  return KNOWN_FUNCTIONS.has(name) || KNOWN_FUNCTIONS.has(name.toLowerCase());
}

function canonicalFunctionName(name) {
  const lower = name.toLowerCase();
  if (lower === 'ncr') return 'nCr';
  if (lower === 'npr') return 'nPr';
  return lower;
}

export function tokenizeExpression(text) {
  if (typeof text !== 'string') throw new ExprError('expression must be text', 0);
  const src = normalizeUnicodeMath(text);
  const tokens = [];
  let i = 0;
  while (i < src.length) {
    const ch = src[i];
    if (/\s/.test(ch)) { i += 1; continue; }
    if (ch === '\u221a') { tokens.push({ type: 'op', value: '\u221a', pos: i }); i += 1; continue; }
    if (ch === '\u03c0') { tokens.push({ type: 'ident', value: 'pi', pos: i }); i += 1; continue; }
    if ('+-*/^!%(),|'.includes(ch)) { tokens.push({ type: 'op', value: ch, pos: i }); i += 1; continue; }
    const numMatch = /^(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?/.exec(src.slice(i));
    if (numMatch) {
      tokens.push({ type: 'num', value: numMatch[0], pos: i });
      i += numMatch[0].length;
      continue;
    }
    const idMatch = /^[A-Za-z_\u0370-\u03ff][A-Za-z0-9_\u0370-\u03ff]*/.exec(src.slice(i));
    if (idMatch) {
      tokens.push({ type: 'ident', value: idMatch[0], pos: i });
      i += idMatch[0].length;
      continue;
    }
    throw new ExprError(`Unexpected character '${ch}'`, i);
  }
  tokens.push({ type: 'eof', value: '', pos: src.length });
  return tokens;
}

class Parser {
  constructor(tokens) {
    this.tokens = tokens;
    this.index = 0;
  }

  peek(offset = 0) {
    return this.tokens[Math.min(this.index + offset, this.tokens.length - 1)];
  }

  next() {
    const tok = this.peek();
    this.index += 1;
    return tok;
  }

  isOp(value, offset = 0) {
    const tok = this.peek(offset);
    return tok.type === 'op' && tok.value === value;
  }

  expectOp(value) {
    const tok = this.peek();
    if (tok.type !== 'op' || tok.value !== value) {
      throw new ExprError(`Expected '${value}'`, tok.pos);
    }
    return this.next();
  }

  parse() {
    if (this.peek().type === 'eof') throw new ExprError('Empty expression', 0);
    const node = this.parseAdditive();
    const tok = this.peek();
    if (tok.type !== 'eof') throw new ExprError(`Unexpected token '${tok.value}'`, tok.pos);
    return node;
  }

  parseAdditive() {
    let left = this.parseMultiplicative();
    while (this.isOp('+') || this.isOp('-')) {
      const op = this.next();
      const right = this.parseMultiplicative();
      left = { type: 'binary', op: op.value, left, right, pos: op.pos };
    }
    return left;
  }

  startsPrimary(tok) {
    if (tok.type === 'num' || tok.type === 'ident') return true;
    return tok.type === 'op' && ['(', '|', '\u221a'].includes(tok.value);
  }

  startsImplicit(tok) {
    if (tok.type === 'op' && tok.value === '|') return false;
    return this.startsPrimary(tok);
  }

  parseMultiplicative() {
    let left = this.parseUnary();
    for (;;) {
      if (this.isOp('*') || this.isOp('/')) {
        const op = this.next();
        const right = this.parseUnary();
        left = { type: 'binary', op: op.value, left, right, pos: op.pos };
      } else if (this.startsImplicit(this.peek())) {
        const tok = this.peek();
        const right = this.parseUnary();
        left = { type: 'binary', op: '*', left, right, pos: tok.pos, implicit: true };
      } else {
        break;
      }
    }
    return left;
  }

  parseUnary() {
    if (this.isOp('+') || this.isOp('-')) {
      const op = this.next();
      return { type: 'unary', op: op.value, arg: this.parseUnary(), pos: op.pos };
    }
    return this.parsePower();
  }

  parsePower() {
    const base = this.parsePostfix();
    if (this.isOp('^')) {
      const op = this.next();
      const exponent = this.parseUnary();
      return { type: 'binary', op: '^', left: base, right: exponent, pos: op.pos };
    }
    return base;
  }

  parsePostfix() {
    let node = this.parsePrimary();
    while (this.isOp('!') || this.isOp('%')) {
      const op = this.next();
      node = { type: 'postfix', op: op.value, arg: node, pos: op.pos };
    }
    return node;
  }

  parseArguments(openPos) {
    const args = [];
    if (this.isOp(')')) { this.next(); return args; }
    args.push(this.parseAdditive());
    while (this.isOp(',')) {
      this.next();
      args.push(this.parseAdditive());
    }
    const close = this.peek();
    if (!this.isOp(')')) throw new ExprError("Expected ')'", close.pos);
    this.next();
    return args;
  }

  parsePrimary() {
    const tok = this.peek();
    if (tok.type === 'num') {
      this.next();
      const value = Number(tok.value);
      if (!Number.isFinite(value)) throw new ExprError('Invalid number', tok.pos);
      return { type: 'num', value, pos: tok.pos };
    }
    if (tok.type === 'ident') {
      this.next();
      const name = tok.value;
      if (this.isOp('(')) {
        this.next();
        const args = this.parseArguments(tok.pos);
        return { type: 'call', name, args, pos: tok.pos };
      }
      if (isFunctionName(name)) {
        if (!this.startsPrimary(this.peek())) {
          throw new ExprError(`Expected an argument for function '${name}'`, this.peek().pos);
        }
        const arg = this.parsePower();
        return { type: 'call', name, args: [arg], pos: tok.pos };
      }
      return { type: 'var', name, pos: tok.pos };
    }
    if (tok.type === 'op' && tok.value === '(') {
      this.next();
      const inner = this.parseAdditive();
      const close = this.peek();
      if (!this.isOp(')')) throw new ExprError("Expected ')'", close.pos);
      this.next();
      return inner;
    }
    if (tok.type === 'op' && tok.value === '|') {
      this.next();
      const inner = this.parseAdditive();
      const close = this.peek();
      if (!this.isOp('|')) throw new ExprError("Expected '|'", close.pos);
      this.next();
      return { type: 'call', name: 'abs', args: [inner], pos: tok.pos };
    }
    if (tok.type === 'op' && tok.value === '\u221a') {
      this.next();
      if (!this.startsPrimary(this.peek())) {
        throw new ExprError('Expected an argument for radical', this.peek().pos);
      }
      const arg = this.parsePower();
      return { type: 'call', name: 'sqrt', args: [arg], pos: tok.pos };
    }
    if (tok.type === 'eof') throw new ExprError('Unexpected end of expression', tok.pos);
    throw new ExprError(`Unexpected token '${tok.value}'`, tok.pos);
  }
}

export function parseExpression(text) {
  return new Parser(tokenizeExpression(text)).parse();
}

function factorialNumber(n) {
  if (!Number.isFinite(n)) return NaN;
  if (Number.isInteger(n)) {
    if (n < 0) return NaN;
    if (n > 170) return Infinity;
    let result = 1;
    for (let k = 2; k <= n; k += 1) result *= k;
    return result;
  }
  return Math.gamma(n + 1);
}

function nCrNumber(n, k) {
  if (!Number.isInteger(n) || !Number.isInteger(k) || n < 0 || k < 0 || k > n) return NaN;
  let kk = Math.min(k, n - k);
  let result = 1;
  for (let i = 1; i <= kk; i += 1) result = (result * (n - kk + i)) / i;
  return Math.round(result);
}

function nPrNumber(n, k) {
  if (!Number.isInteger(n) || !Number.isInteger(k) || n < 0 || k < 0 || k > n) return NaN;
  let result = 1;
  for (let i = 0; i < k; i += 1) result *= n - i;
  return result;
}

function roundHalfAway(x) {
  return Math.sign(x) * Math.floor(Math.abs(x) + 0.5);
}

function callFunction(rawName, args, pos) {
  const name = canonicalFunctionName(rawName);
  const arity = FUNCTION_ARITY.get(name);
  if (!arity) throw new ExprError(`Unknown function '${rawName}'`, pos);
  if (args.length < arity[0] || args.length > arity[1]) {
    throw new ExprError(`Wrong number of arguments for '${rawName}'`, pos);
  }
  const a = args;
  switch (name) {
    case 'sin': return Math.sin(a[0]);
    case 'cos': return Math.cos(a[0]);
    case 'tan': return Math.tan(a[0]);
    case 'asin': return Math.asin(a[0]);
    case 'acos': return Math.acos(a[0]);
    case 'atan': return Math.atan(a[0]);
    case 'atan2': return Math.atan2(a[0], a[1]);
    case 'sinh': return Math.sinh(a[0]);
    case 'cosh': return Math.cosh(a[0]);
    case 'tanh': return Math.tanh(a[0]);
    case 'asinh': return Math.asinh(a[0]);
    case 'acosh': return Math.acosh(a[0]);
    case 'atanh': return Math.atanh(a[0]);
    case 'exp': return Math.exp(a[0]);
    case 'ln': return Math.log(a[0]);
    case 'log': return a.length === 1 ? Math.log(a[0]) : Math.log(a[0]) / Math.log(a[1]);
    case 'log10': return Math.log10(a[0]);
    case 'log2': return Math.log2(a[0]);
    case 'sqrt': return Math.sqrt(a[0]);
    case 'cbrt': return Math.cbrt(a[0]);
    case 'root': {
      const [x, n] = a;
      if (n === 0) return NaN;
      if (x < 0) return Number.isInteger(n) && Math.abs(n % 2) === 1 ? -Math.pow(-x, 1 / n) : NaN;
      return Math.pow(x, 1 / n);
    }
    case 'abs': return Math.abs(a[0]);
    case 'sign': return Math.sign(a[0]);
    case 'floor': return Math.floor(a[0]);
    case 'ceil': return Math.ceil(a[0]);
    case 'round': return roundHalfAway(a[0]);
    case 'factorial': return factorialNumber(a[0]);
    case 'gamma': return Math.gamma(a[0]);
    case 'nCr': return nCrNumber(a[0], a[1]);
    case 'nPr': return nPrNumber(a[0], a[1]);
    case 'min': return Math.min(...a);
    case 'max': return Math.max(...a);
    case 'pow': return Math.pow(a[0], a[1]);
    case 'mod': return a[0] - a[1] * Math.floor(a[0] / a[1]);
    case 'hypot': return Math.hypot(...a);
    case 'gcd': {
      if (!Number.isInteger(a[0]) || !Number.isInteger(a[1])) return NaN;
      let x = Math.abs(a[0]);
      let y = Math.abs(a[1]);
      while (y !== 0) { const t = x % y; x = y; y = t; }
      return x;
    }
    case 'lcm': {
      if (!Number.isInteger(a[0]) || !Number.isInteger(a[1])) return NaN;
      if (a[0] === 0 || a[1] === 0) return 0;
      let x = Math.abs(a[0]);
      let y = Math.abs(a[1]);
      let g = x;
      let b = y;
      while (b !== 0) { const t = g % b; g = b; b = t; }
      return (x / g) * y;
    }
    default: throw new ExprError(`Unknown function '${rawName}'`, pos);
  }
}

export function evaluateAst(node, env = {}) {
  switch (node.type) {
    case 'num': return node.value;
    case 'var': {
      const name = node.name;
      const lower = name.toLowerCase();
      if (lower === 'pi' && !(name in env)) return CONSTANTS.get('pi');
      if (name === 'e' && !(name in env)) return CONSTANTS.get('e');
      if (name === 'tau' && !(name in env)) return CONSTANTS.get('tau');
      if (name === 'phi' && !(name in env)) return CONSTANTS.get('phi');
      if (Object.prototype.hasOwnProperty.call(env, name)) return env[name];
      throw new ExprError(`Unknown variable '${name}'`, node.pos);
    }
    case 'unary': {
      const v = evaluateAst(node.arg, env);
      return node.op === '-' ? -v : v;
    }
    case 'postfix': {
      const v = evaluateAst(node.arg, env);
      if (node.op === '!') return factorialNumber(v);
      if (node.op === '%') return v / 100;
      throw new ExprError(`Unknown postfix operator '${node.op}'`, node.pos);
    }
    case 'binary': {
      const l = evaluateAst(node.left, env);
      const r = evaluateAst(node.right, env);
      switch (node.op) {
        case '+': return l + r;
        case '-': return l - r;
        case '*': return l * r;
        case '/': return l / r;
        case '^': return Math.pow(l, r);
        default: throw new ExprError(`Unknown operator '${node.op}'`, node.pos);
      }
    }
    case 'call': {
      const args = node.args.map((arg) => evaluateAst(arg, env));
      return callFunction(node.name, args, node.pos);
    }
    default:
      throw new ExprError('Invalid expression node', node.pos || 0);
  }
}

export function evaluateExpression(text, env = {}) {
  return evaluateAst(parseExpression(text), env);
}

export function collectVariables(node, out = new Set()) {
  switch (node.type) {
    case 'var': {
      const lower = node.name.toLowerCase();
      if (!(lower === 'pi' && node.name === 'pi') && !['e', 'tau', 'phi'].includes(node.name)) out.add(node.name);
      break;
    }
    case 'unary': collectVariables(node.arg, out); break;
    case 'postfix': collectVariables(node.arg, out); break;
    case 'binary': collectVariables(node.left, out); collectVariables(node.right, out); break;
    case 'call': for (const arg of node.args) collectVariables(arg, out); break;
    default: break;
  }
  return out;
}

const SAMPLE_POINTS = [0.37, 0.61, 0.83, 0.91, 1.23, 1.47, 2.11, 3.17, 4.23];
const SAMPLE_DEFAULTS = {
  a: 1.7, b: 2.3, c: 0.61, d: 1.3, k: 1.9, m: 2.7, n: 0.83, t: 1.11, u: 0.47,
  v: 1.37, w: 0.29, y: 1.29, z: 0.53, r: 0.73, s: 0.43, C: 3.1, K: 2.9,
};

function sampleValueFor(name) {
  if (Object.prototype.hasOwnProperty.call(SAMPLE_DEFAULTS, name)) return SAMPLE_DEFAULTS[name];
  let hash = 0;
  for (let i = 0; i < name.length; i += 1) hash = (hash * 31 + name.charCodeAt(i)) % 9973;
  return 0.4 + ((hash * 37) % 900) / 1000;
}

export function equivalentExpressions(expectedText, actualText, options = {}) {
  const tolerance = options.tolerance ?? 1e-7;
  let expectedAst;
  let actualAst;
  try {
    expectedAst = parseExpression(String(expectedText));
  } catch (err) {
    return { ok: false, reason: `expected expression does not parse: ${err.message}` };
  }
  try {
    actualAst = parseExpression(String(actualText));
  } catch (err) {
    return { ok: false, reason: `actual expression does not parse: ${err.message}` };
  }
  const expectedVars = collectVariables(expectedAst);
  const actualVars = collectVariables(actualAst);
  const allVars = new Set([...expectedVars, ...actualVars]);
  let sampleVar = options.variable ?? null;
  if (sampleVar && !allVars.has(sampleVar)) sampleVar = null;
  if (!sampleVar) {
    if (allVars.has('x')) sampleVar = 'x';
    else if (allVars.size === 1) sampleVar = [...allVars][0];
  }
  const samples = [];
  for (const point of SAMPLE_POINTS) {
    const env = {};
    for (const name of allVars) env[name] = name === sampleVar ? point : sampleValueFor(name);
    let a;
    let b;
    try {
      a = evaluateAst(expectedAst, env);
      b = evaluateAst(actualAst, env);
    } catch (err) {
      continue;
    }
    if (!Number.isFinite(a) || !Number.isFinite(b)) continue;
    samples.push({ point, expected: a, actual: b });
  }
  const minimum = options.upToConstant ? 3 : (sampleVar ? 3 : 1);
  if (samples.length < minimum) {
    return { ok: false, reason: `only ${samples.length} finite sample point(s); need ${minimum}` };
  }
  if (options.upToConstant) {
    const diffs = samples.map((s) => s.actual - s.expected);
    const spread = Math.max(...diffs) - Math.min(...diffs);
    const scale = Math.max(1, ...samples.map((s) => Math.max(Math.abs(s.actual), Math.abs(s.expected))));
    if (spread > tolerance * scale * 10) {
      return { ok: false, reason: `difference is not constant (spread ${spread})`, samples };
    }
    return { ok: true, samples };
  }
  for (const s of samples) {
    const scale = Math.max(1, Math.abs(s.expected), Math.abs(s.actual));
    if (Math.abs(s.actual - s.expected) > tolerance * scale) {
      return {
        ok: false,
        reason: `expressions differ at ${sampleVar ?? 'constant'} = ${s.point}: expected ${s.expected}, got ${s.actual}`,
        samples,
      };
    }
  }
  return { ok: true, samples };
}
