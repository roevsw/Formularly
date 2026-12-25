/**
 * Canonical calculator expression IR.
 *
 * The IR is a small JSON tree that sits between Formularly's equation-editor
 * AST and any calculator evaluator. Every node is plain data; canonicalisation
 * validates the tree, rewrites presentation-level variants (sqrt calls, unary
 * minus on literals, solution lists) into one canonical shape, and drops
 * unknown properties, so two equivalent inputs always serialise identically.
 *
 * Node types
 *   num        { value }                         canonical decimal literal
 *   sym        { name }                          variable or named constant
 *   neg        { arg }                           unary minus
 *   op         { op, args: [a, b] }              + - * / ^ mod
 *   factorial  { arg }                           postfix !
 *   percent    { arg }                           postfix %
 *   degree     { arg }                           postfix degree sign
 *   call       { name, args }                    function application
 *   root       { index, radicand }               index null for square root
 *   sub        { base, sub }                     subscript
 *   matrix     { fence, rows: Node[][] }         fence: paren bracket brace braceLeft bar norm
 *   vector     { items }                         [1, 2, 3]
 *   list       { items }                         top-level comma list
 *   relation   { op, left, right }               = < > <= >= != ≈ ->
 *   solution   { variable, values }              x = 2, 3 (two or more values)
 *   integral   { lower, upper, variable, integrand }
 *   sum        { lower, upper, variable, body }
 *   product    { lower, upper, variable, body }
 *   limit      { variable, target, direction, body }
 *   derivative { variable, order, body }
 *   accent     { kind, arg }
 *   overunder  { kind, body, annotation }
 *   chem       { raw, kind }                     kind: equation | formula
 */

import { CalcError } from './calc-errors.js';

export const IR_VERSION = 1;

export const BINARY_OPS = Object.freeze(['+', '-', '*', '/', '^', 'mod']);
export const RELATION_OPS = Object.freeze(['=', '<', '>', '<=', '>=', '!=', '≈', '->']);
export const MATRIX_FENCES = Object.freeze(['paren', 'bracket', 'brace', 'braceLeft', 'bar', 'norm']);
export const LIMIT_DIRECTIONS = Object.freeze(['both', 'left', 'right']);
export const CHEM_KINDS = Object.freeze(['equation', 'formula']);

export const GREEK_TO_NAME = Object.freeze({
  'α': 'alpha', 'β': 'beta', 'γ': 'gamma', 'δ': 'delta', 'ε': 'epsilon', 'ϵ': 'epsilon',
  'ζ': 'zeta', 'η': 'eta', 'θ': 'theta', 'ϑ': 'theta', 'ι': 'iota', 'κ': 'kappa',
  'λ': 'lambda', 'μ': 'mu', 'ν': 'nu', 'ξ': 'xi', 'ο': 'omicron', 'π': 'pi', 'ϖ': 'pi',
  'ρ': 'rho', 'ϱ': 'rho', 'σ': 'sigma', 'ς': 'sigma', 'τ': 'tau', 'υ': 'upsilon',
  'φ': 'phi', 'ϕ': 'phi', 'χ': 'chi', 'ψ': 'psi', 'ω': 'omega',
  'Γ': 'Gamma', 'Δ': 'Delta', 'Θ': 'Theta', 'Λ': 'Lambda', 'Ξ': 'Xi', 'Π': 'Pi',
  'Σ': 'Sigma', 'Υ': 'Upsilon', 'Φ': 'Phi', 'Ψ': 'Psi', 'Ω': 'Omega',
});

export const NAME_TO_GREEK = Object.freeze(Object.fromEntries(
  Object.entries(GREEK_TO_NAME)
    .filter(([ch]) => ch !== 'ϵ' && ch !== 'ϑ' && ch !== 'ϖ' && ch !== 'ϱ' && ch !== 'ς' && ch !== 'ϕ')
    .map(([ch, name]) => [name, ch]),
));

const GREEK_NAME_SET = new Set(Object.values(GREEK_TO_NAME));

export const CONSTANT_NAMES = Object.freeze([
  'pi', 'tau', 'phi', 'e', 'i', 'inf', 'ans',
  ...new Set(Object.values(GREEK_TO_NAME)),
]);

const CONSTANT_LOOKUP = new Map();
for (const name of CONSTANT_NAMES) {
  CONSTANT_LOOKUP.set(name.toLowerCase(), name);
}
CONSTANT_LOOKUP.set('infinity', 'inf');

// name, min args, max args, implicit single argument allowed without parens
const FUNCTION_DEFS = [
  ['sin', 1, 1, true], ['cos', 1, 1, true], ['tan', 1, 1, true],
  ['csc', 1, 1, true], ['sec', 1, 1, true], ['cot', 1, 1, true],
  ['asin', 1, 1, true], ['acos', 1, 1, true], ['atan', 1, 1, true],
  ['acsc', 1, 1, true], ['asec', 1, 1, true], ['acot', 1, 1, true],
  ['sinh', 1, 1, true], ['cosh', 1, 1, true], ['tanh', 1, 1, true],
  ['csch', 1, 1, true], ['sech', 1, 1, true], ['coth', 1, 1, true],
  ['asinh', 1, 1, true], ['acosh', 1, 1, true], ['atanh', 1, 1, true],
  ['acsch', 1, 1, true], ['asech', 1, 1, true], ['acoth', 1, 1, true],
  ['exp', 1, 1, true], ['ln', 1, 1, true], ['log', 1, 2, true],
  ['log10', 1, 1, true], ['log2', 1, 1, true],
  ['abs', 1, 1, true], ['sign', 1, 1, true], ['floor', 1, 1, true],
  ['ceil', 1, 1, true], ['round', 1, 2, true], ['trunc', 1, 1, true],
  ['frac', 1, 1, true], ['deg', 1, 1, true],
  ['min', 1, Infinity, false], ['max', 1, Infinity, false],
  ['gcd', 2, Infinity, false], ['lcm', 2, Infinity, false],
  ['mod', 2, 2, false], ['nCr', 2, 2, false], ['nPr', 2, 2, false],
  ['fact', 1, 1, true], ['sqrt', 1, 1, true], ['cbrt', 1, 1, true],
  ['root', 1, 2, false], ['sub', 2, 2, false],
  ['atan2', 2, 2, false],
  ['re', 1, 1, true], ['im', 1, 1, true], ['arg', 1, 1, true], ['conj', 1, 1, true],
  ['det', 1, 1, false], ['inv', 1, 1, false], ['transpose', 1, 1, false],
  ['rank', 1, 1, false], ['trace', 1, 1, false], ['adj', 1, 1, false],
  ['norm', 1, 2, false], ['dot', 2, 2, false], ['cross', 2, 2, false],
  ['mean', 1, Infinity, false], ['median', 1, Infinity, false], ['mode', 1, Infinity, false],
  ['stdev', 1, Infinity, false], ['stdevp', 1, Infinity, false],
  ['variance', 1, Infinity, false], ['var', 1, Infinity, false], ['varp', 1, Infinity, false],
  ['count', 1, Infinity, false],
  ['random', 0, 0, false], ['rand', 0, 0, false], ['randint', 2, 2, false],
];

export const FUNCTION_TABLE = {};
for (const [name, min, max, implicit] of FUNCTION_DEFS) {
  FUNCTION_TABLE[name] = Object.freeze({ name, min, max, implicit });
}

const FUNCTION_ALIASES = {
  arcsin: 'asin', arccos: 'acos', arctan: 'atan',
  arccsc: 'acsc', arcsec: 'asec', arccot: 'acot',
  arcsinh: 'asinh', arsinh: 'asinh', arccosh: 'acosh', arcosh: 'acosh',
  arctanh: 'atanh', artanh: 'atanh', arccsch: 'acsch', arcsch: 'acsch',
  arcsech: 'asech', arsech: 'asech', arccoth: 'acoth', arcoth: 'acoth',
  sgn: 'sign', lg: 'log10', ncr: 'nCr', npr: 'nPr',
  binom: 'nCr', choose: 'nCr', factorial: 'fact',
};

/** Lower-case lookup of every recognised function name and alias. */
export const FUNCTION_LOOKUP = new Map();
for (const name of Object.keys(FUNCTION_TABLE)) {
  FUNCTION_LOOKUP.set(name.toLowerCase(), { name, meta: FUNCTION_TABLE[name] });
}
for (const [alias, name] of Object.entries(FUNCTION_ALIASES)) {
  FUNCTION_LOOKUP.set(alias, { name, meta: FUNCTION_TABLE[name] });
}

export const INVERSE_FUNCTIONS = Object.freeze({
  sin: 'asin', cos: 'acos', tan: 'atan', csc: 'acsc', sec: 'asec', cot: 'acot',
  sinh: 'asinh', cosh: 'acosh', tanh: 'atanh', csch: 'acsch', sech: 'asech', coth: 'acoth',
});

export const ACCENT_KINDS = Object.freeze([
  'hat', 'widehat', 'tilde', 'widetilde', 'bar', 'vec', 'dot', 'ddot', 'dddot',
  'check', 'breve', 'ring', 'overrightarrow', 'overleftarrow', 'overleftrightarrow',
  'underrightarrow', 'underleftarrow',
]);

export const OVERUNDER_KINDS = Object.freeze([
  'overline', 'underline', 'overbrace', 'underbrace', 'overset', 'underset', 'stackrel',
]);

const RELATION_ALIASES = new Map([
  ['==', '='], ['≤', '<='], ['≥', '>='], ['≠', '!='], ['→', '->'], ['\\to', '->'],
  ['~=', '≈'], ['∼', '≈'], ['≈', '≈'],
]);

const MATRIX_FENCE_ALIASES = new Map([
  ['pmatrix', 'paren'], ['bmatrix', 'bracket'], ['Bmatrix', 'brace'], ['cases', 'braceLeft'],
  ['vmatrix', 'bar'], ['Vmatrix', 'norm'], ['matrix', 'paren'], ['none', 'paren'],
  ['array', 'paren'], ['paren', 'paren'], ['bracket', 'bracket'], ['brace', 'brace'],
  ['braceLeft', 'braceLeft'], ['bar', 'bar'], ['norm', 'norm'],
]);

const DECIMAL_RE = /^-?(0|[1-9]\d*)(\.\d*[1-9])?$/;

export function isFunctionName(name) {
  return FUNCTION_LOOKUP.has(String(name ?? '').toLowerCase());
}

export function functionInfo(name) {
  return FUNCTION_LOOKUP.get(String(name ?? '').toLowerCase()) || null;
}

/** Return the canonical constant name for a known constant spelling, or null. */
export function constantName(name) {
  const raw = String(name ?? '').trim();
  if (!raw) return null;
  if (GREEK_TO_NAME[raw]) return GREEK_TO_NAME[raw];
  if (GREEK_NAME_SET.has(raw)) return raw;
  if (raw.length > 1) {
    const lower = raw.toLowerCase();
    if (lower === 'infinity') return 'inf';
    if (['pi', 'tau', 'phi', 'ans', 'inf'].includes(lower) || GREEK_NAME_SET.has(lower)) return lower;
    return null;
  }
  return raw === 'e' || raw === 'i' ? raw : null;
}

/** Map any spelling of a symbol (π, theta, infinity, …) to its canonical name. */
export function canonicalSymbolName(name) {
  const constant = constantName(name);
  return constant || String(name ?? '').trim();
}

/**
 * Convert a numeric literal (string, number or bigint, decimal or exponent
 * notation) into a canonical decimal string without going through floats.
 */
export function canonicalizeDecimal(input) {
  let s;
  if (typeof input === 'bigint') s = input.toString();
  else if (typeof input === 'number') {
    if (!Number.isFinite(input)) throw new CalcError('invalid_number', `Number is not finite: ${input}`);
    s = String(input);
  } else if (typeof input === 'string') s = input.trim();
  else throw new CalcError('invalid_number', `Unsupported numeric literal: ${String(input)}`);
  if (!s) throw new CalcError('invalid_number', 'Empty numeric literal');
  const m = /^([+-]?)(\d*)(?:\.(\d*))?(?:[eE]([+-]?\d+))?$/.exec(s);
  if (!m) throw new CalcError('invalid_number', `Invalid numeric literal: ${s}`);
  const sign = m[1] === '-' ? '-' : '';
  const intRaw = m[2] || '';
  const fracRaw = m[3] || '';
  const expRaw = m[4];
  if (!intRaw && !fracRaw) throw new CalcError('invalid_number', `Invalid numeric literal: ${s}`);
  let digits = (intRaw + fracRaw).replace(/^0+/, '');
  if (!digits) return '0';
  let exp = expRaw ? Number(expRaw) : 0;
  if (!Number.isSafeInteger(exp) || Math.abs(exp) > 10000) {
    throw new CalcError('number_too_large', `Exponent is out of range in ${s}`);
  }
  exp -= fracRaw.length;
  const trimmed = digits.replace(/0+$/, '');
  exp += digits.length - trimmed.length;
  digits = trimmed;
  let out;
  if (exp >= 0) {
    if (digits.length + exp > 100000) throw new CalcError('number_too_large', `Numeric literal is too large: ${s}`);
    out = digits + '0'.repeat(exp);
  } else {
    const point = digits.length + exp;
    if (point > 100000) throw new CalcError('number_too_large', `Numeric literal is too large: ${s}`);
    if (point > 0) out = `${digits.slice(0, point)}.${digits.slice(point)}`;
    else {
      if (-point + digits.length > 100000) throw new CalcError('number_too_large', `Numeric literal is too large: ${s}`);
      out = `0.${'0'.repeat(-point)}${digits}`;
    }
  }
  return sign + out;
}

function invalid(message, path = []) {
  return new CalcError('invalid_ir', path.length ? `${message} at ${path.join('.')}` : message, { path: [...path] });
}

// ---------------------------------------------------------------------------
// Constructors
// ---------------------------------------------------------------------------

export function num(value) {
  return { type: 'num', value: canonicalizeDecimal(value) };
}

export function sym(name) {
  return { type: 'sym', name: canonicalSymbolName(name) };
}

export function neg(arg) {
  return { type: 'neg', arg };
}

export function op(operator, a, b) {
  return { type: 'op', op: operator, args: [a, b] };
}

export const add = (a, b) => op('+', a, b);
export const sub = (a, b) => op('-', a, b);
export const mul = (a, b) => op('*', a, b);
export const div = (a, b) => op('/', a, b);
export const pow = (a, b) => op('^', a, b);
export const mod = (a, b) => op('mod', a, b);

export function factorial(arg) {
  return { type: 'factorial', arg };
}

export function percent(arg) {
  return { type: 'percent', arg };
}

export function degree(arg) {
  return { type: 'degree', arg };
}

export function call(name, args = []) {
  return { type: 'call', name: String(name), args: [...args] };
}

export function root(radicand, index = null) {
  return { type: 'root', index, radicand };
}

export function subscript(base, subNode) {
  return { type: 'sub', base, sub: subNode };
}

export function matrix(rows, fence = 'paren') {
  return { type: 'matrix', fence, rows: rows.map((r) => [...r]) };
}

export function vector(items) {
  return { type: 'vector', items: [...items] };
}

export function list(items) {
  return { type: 'list', items: [...items] };
}

export function relation(operator, left, right) {
  return { type: 'relation', op: operator, left, right };
}

export function solution(variable, values) {
  return { type: 'solution', variable: String(variable), values: [...values] };
}

export function integral(integrand, { variable = null, lower = null, upper = null } = {}) {
  return { type: 'integral', lower, upper, variable, integrand };
}

export function sum(body, { variable = null, lower = null, upper = null } = {}) {
  return { type: 'sum', lower, upper, variable, body };
}

export function product(body, { variable = null, lower = null, upper = null } = {}) {
  return { type: 'product', lower, upper, variable, body };
}

export function limit(body, { variable, target, direction = 'both' } = {}) {
  return { type: 'limit', variable: String(variable), target, direction, body };
}

export function derivative(body, { variable, order = null } = {}) {
  return { type: 'derivative', variable: String(variable), order: order ?? num(1), body };
}

export function accent(kind, arg) {
  return { type: 'accent', kind: String(kind), arg };
}

export function overunder(kind, body, annotation = null) {
  return { type: 'overunder', kind: String(kind), body, annotation };
}

export function chem(raw, kind = 'equation') {
  return { type: 'chem', raw: String(raw), kind };
}

// ---------------------------------------------------------------------------
// Canonicalisation
// ---------------------------------------------------------------------------

function canonicalFunctionName(name) {
  const raw = String(name ?? '').trim();
  if (!raw) return raw;
  const hit = FUNCTION_LOOKUP.get(raw.toLowerCase());
  return hit ? hit.name : raw;
}

function deriveChemKind(raw) {
  return /->|→|⇌|<=>|\+/.test(raw) ? 'equation' : 'formula';
}

function canonicalizeArray(items, path, depth) {
  if (!Array.isArray(items)) throw invalid('Expected an array of nodes', path);
  return items.map((item, index) => canonicalizeNode(item, [...path, index], depth + 1));
}

function requireChild(node, path, depth) {
  return canonicalizeNode(node, path, depth + 1);
}

/**
 * Validate and normalise any IR node. Returns a fresh node with canonical
 * property order; unknown extra properties are discarded.
 */
export function canonicalize(input, path = [], depth = 0) {
  return canonicalizeNode(input, path, depth);
}

function canonicalizeNode(input, path, depth) {
  if (depth > 256) throw invalid('Expression is too deeply nested', path);
  if (!input || typeof input !== 'object' || Array.isArray(input)) {
    throw invalid('Node must be an object', path);
  }
  const type = input.type;
  switch (type) {
    case 'num': {
      let value;
      try {
        value = canonicalizeDecimal(input.value);
      } catch (err) {
        throw invalid(err.message, path);
      }
      return { type: 'num', value };
    }
    case 'sym': {
      if (typeof input.name !== 'string' || !input.name.trim()) throw invalid('Symbol name must be a non-empty string', path);
      return { type: 'sym', name: canonicalSymbolName(input.name) };
    }
    case 'neg': {
      const arg = requireChild(input.arg, [...path, 'arg'], depth);
      if (arg.type === 'solution' || arg.type === 'list' || arg.type === 'relation') {
        throw invalid('Invalid operand for unary minus', [...path, 'arg']);
      }
      if (arg.type === 'num') {
        if (arg.value === '0') return { type: 'num', value: '0' };
        return { type: 'num', value: arg.value.startsWith('-') ? arg.value.slice(1) : `-${arg.value}` };
      }
      if (arg.type === 'neg') return arg.arg;
      return { type: 'neg', arg };
    }
    case 'op': {
      const operator = String(input.op ?? '').trim();
      const opMap = { '−': '-', '×': '*', '·': '*', '⋅': '*', '÷': '/', '∕': '/', '**': '^', '∗': '*', '∙': '*' };
      const canonicalOp = opMap[operator] || operator;
      if (!BINARY_OPS.includes(canonicalOp)) throw invalid(`Unknown operator "${operator}"`, path);
      if (!Array.isArray(input.args) || input.args.length !== 2) throw invalid(`Operator "${canonicalOp}" expects exactly two operands`, path);
      const a = canonicalizeNode(input.args[0], [...path, 'args', 0], depth + 1);
      const b = canonicalizeNode(input.args[1], [...path, 'args', 1], depth + 1);
      if (a.type === 'list' || b.type === 'list' || a.type === 'solution' || b.type === 'solution') {
        throw invalid('Lists and solution sets cannot be operands of an operator', path);
      }
      return { type: 'op', op: canonicalOp, args: [a, b] };
    }
    case 'factorial':
    case 'percent':
    case 'degree': {
      const arg = requireChild(input.arg, [...path, 'arg'], depth);
      if (arg.type === 'list' || arg.type === 'solution' || arg.type === 'relation') {
        throw invalid(`Postfix "${type}" cannot be applied to this expression`, path);
      }
      return { type, arg };
    }
    case 'call': {
      if (typeof input.name !== 'string' || !input.name.trim()) throw invalid('Function name must be a non-empty string', path);
      if (!Array.isArray(input.args)) throw invalid('Function args must be an array', path);
      const name = canonicalFunctionName(input.name);
      const args = input.args.map((a, i) => canonicalizeNode(a, [...path, 'args', i], depth + 1));
      for (const a of args) {
        if (a.type === 'list' || a.type === 'solution') throw invalid('Lists and solution sets cannot be function arguments', path);
      }
      if (name === 'sqrt' && args.length === 1) return canonicalizeNode({ type: 'root', index: null, radicand: args[0] }, path, depth);
      if (name === 'cbrt' && args.length === 1) return canonicalizeNode({ type: 'root', index: { type: 'num', value: '3' }, radicand: args[0] }, path, depth);
      if (name === 'root') {
        if (args.length === 1) return canonicalizeNode({ type: 'root', index: null, radicand: args[0] }, path, depth);
        if (args.length === 2) return canonicalizeNode({ type: 'root', index: args[1], radicand: args[0] }, path, depth);
      }
      if (name === 'sub' && args.length === 2) return canonicalizeNode({ type: 'sub', base: args[0], sub: args[1] }, path, depth);
      if (name === 'mod' && args.length === 2) return canonicalizeNode({ type: 'op', op: 'mod', args }, path, depth);
      if ((name === 'fact' || name === 'factorial') && args.length === 1) return canonicalizeNode({ type: 'factorial', arg: args[0] }, path, depth);
      if (name === 'deg' && args.length === 1) return canonicalizeNode({ type: 'degree', arg: args[0] }, path, depth);
      const meta = FUNCTION_TABLE[name];
      if (meta) {
        if (args.length < meta.min || args.length > meta.max) {
          const expect = meta.min === meta.max ? `${meta.min}` : `${meta.min}..${meta.max}`;
          throw invalid(`Function ${name} expects ${expect} argument${meta.max === 1 ? '' : 's'}, got ${args.length}`, path);
        }
      }
      return { type: 'call', name, args };
    }
    case 'root': {
      const radicand = requireChild(input.radicand, [...path, 'radicand'], depth);
      let index = input.index == null ? null : requireChild(input.index, [...path, 'index'], depth);
      if (index && index.type === 'num' && index.value === '2') index = null;
      if (['list', 'solution', 'relation'].includes(radicand.type)) throw invalid('Invalid radicand', path);
      if (index && ['list', 'solution', 'relation'].includes(index.type)) throw invalid('Invalid root index', path);
      return { type: 'root', index, radicand };
    }
    case 'sub': {
      const base = requireChild(input.base, [...path, 'base'], depth);
      const subNode = requireChild(input.sub, [...path, 'sub'], depth);
      if (['list', 'solution', 'relation'].includes(base.type) || subNode.type === 'solution' || subNode.type === 'relation') {
        throw invalid('Invalid subscript operands', path);
      }
      return { type: 'sub', base, sub: subNode };
    }
    case 'matrix': {
      if (!Array.isArray(input.rows) || input.rows.length === 0) throw invalid('Matrix must have at least one row', path);
      const fenceRaw = input.fence == null ? 'paren' : String(input.fence);
      const fence = MATRIX_FENCE_ALIASES.get(fenceRaw);
      if (!fence) throw invalid(`Unknown matrix fence "${fenceRaw}"`, path);
      let cols = null;
      const rows = input.rows.map((row, r) => {
        if (!Array.isArray(row) || row.length === 0) throw invalid('Matrix rows must be non-empty arrays', [...path, 'rows', r]);
        if (cols == null) cols = row.length;
        else if (row.length !== cols) throw invalid('Matrix rows must all have the same length', [...path, 'rows', r]);
        return row.map((cell, c) => {
          const node = canonicalizeNode(cell, [...path, 'rows', r, c], depth + 1);
          if (node.type === 'list' || node.type === 'solution') {
            throw invalid('Invalid matrix cell', [...path, 'rows', r, c]);
          }
          return node;
        });
      });
      return { type: 'matrix', fence, rows };
    }
    case 'vector': {
      if (!Array.isArray(input.items) || input.items.length === 0) throw invalid('Vector must have at least one item', path);
      const items = canonicalizeArray(input.items, [...path, 'items'], depth);
      for (const item of items) {
        if (item.type === 'list' || item.type === 'solution' || item.type === 'relation') throw invalid('Invalid vector item', path);
      }
      return { type: 'vector', items };
    }
    case 'list': {
      if (!Array.isArray(input.items) || input.items.length === 0) throw invalid('List must have at least one item', path);
      const flattened = [];
      input.items.forEach((item, i) => {
        const node = canonicalizeNode(item, [...path, 'items', i], depth + 1);
        if (node.type === 'list') flattened.push(...node.items);
        else flattened.push(node);
      });
      if (flattened.length === 1) return flattened[0];
      return normalizeList(flattened);
    }
    case 'relation': {
      const operator = RELATION_ALIASES.get(String(input.op ?? '')) || String(input.op ?? '');
      if (!RELATION_OPS.includes(operator)) throw invalid(`Unknown relation "${input.op}"`, path);
      const left = requireChild(input.left, [...path, 'left'], depth);
      const right = requireChild(input.right, [...path, 'right'], depth);
      if (operator === '=' && left.type === 'sym' && right.type === 'list') {
        return canonicalizeNode({ type: 'solution', variable: left.name, values: right.items }, path, depth);
      }
      if (left.type === 'solution' || right.type === 'solution') {
        throw invalid('Solution sets cannot be relation operands', path);
      }
      if (left.type === 'list' || right.type === 'list') {
        throw invalid('Lists cannot be relation operands', path);
      }
      return { type: 'relation', op: operator, left, right };
    }
    case 'solution': {
      if (typeof input.variable !== 'string' || !input.variable.trim()) throw invalid('Solution variable must be a non-empty string', path);
      if (!Array.isArray(input.values) || input.values.length === 0) throw invalid('Solution must have at least one value', path);
      const variable = canonicalSymbolName(input.variable);
      const values = input.values.map((v, i) => {
        const node = canonicalizeNode(v, [...path, 'values', i], depth + 1);
        if (node.type === 'relation' || node.type === 'solution' || node.type === 'list') {
          throw invalid('Solution values must be plain expressions', [...path, 'values', i]);
        }
        return node;
      });
      if (values.length === 1) return { type: 'relation', op: '=', left: { type: 'sym', name: variable }, right: values[0] };
      return { type: 'solution', variable, values };
    }
    case 'integral': {
      const integrand = requireChild(input.integrand, [...path, 'integrand'], depth);
      if (['list', 'solution', 'relation'].includes(integrand.type)) throw invalid('Invalid integrand', [...path, 'integrand']);
      const lower = input.lower == null ? null : requireChild(input.lower, [...path, 'lower'], depth);
      const upper = input.upper == null ? null : requireChild(input.upper, [...path, 'upper'], depth);
      const variable = input.variable == null ? null : canonicalSymbolName(String(input.variable));
      return { type: 'integral', lower, upper, variable, integrand };
    }
    case 'sum':
    case 'product': {
      const body = requireChild(input.body, [...path, 'body'], depth);
      if (['list', 'solution', 'relation'].includes(body.type)) throw invalid(`Invalid ${type} body`, [...path, 'body']);
      let lower = input.lower == null ? null : requireChild(input.lower, [...path, 'lower'], depth);
      let upper = input.upper == null ? null : requireChild(input.upper, [...path, 'upper'], depth);
      let variable = input.variable == null ? null : canonicalSymbolName(String(input.variable));
      if (variable == null && lower && lower.type === 'relation' && lower.op === '=' && lower.left.type === 'sym') {
        variable = lower.left.name;
        lower = lower.right;
      }
      if (lower == null) variable = null;
      return { type, lower, upper, variable, body };
    }
    case 'limit': {
      if (typeof input.variable !== 'string' || !input.variable.trim()) throw invalid('Limit variable must be a non-empty string', path);
      const target = requireChild(input.target, [...path, 'target'], depth);
      const body = requireChild(input.body, [...path, 'body'], depth);
      const directionRaw = input.direction == null ? 'both' : String(input.direction);
      if (!LIMIT_DIRECTIONS.includes(directionRaw)) throw invalid(`Unknown limit direction "${directionRaw}"`, path);
      if (['list', 'solution', 'relation'].includes(body.type)) throw invalid('Invalid limit body', [...path, 'body']);
      return { type: 'limit', variable: canonicalSymbolName(input.variable), target, direction: directionRaw, body };
    }
    case 'derivative': {
      if (typeof input.variable !== 'string' || !input.variable.trim()) throw invalid('Derivative variable must be a non-empty string', path);
      const body = requireChild(input.body, [...path, 'body'], depth);
      const order = input.order == null ? { type: 'num', value: '1' } : requireChild(input.order, [...path, 'order'], depth);
      if (['list', 'solution', 'relation'].includes(body.type)) throw invalid('Invalid derivative body', [...path, 'body']);
      return { type: 'derivative', variable: canonicalSymbolName(input.variable), order, body };
    }
    case 'accent': {
      if (typeof input.kind !== 'string' || !input.kind.trim()) throw invalid('Accent kind must be a non-empty string', path);
      const arg = requireChild(input.arg, [...path, 'arg'], depth);
      if (['list', 'solution', 'relation'].includes(arg.type)) throw invalid('Invalid accent operand', path);
      return { type: 'accent', kind: input.kind, arg };
    }
    case 'overunder': {
      if (typeof input.kind !== 'string' || !input.kind.trim()) throw invalid('Over/under kind must be a non-empty string', path);
      const body = requireChild(input.body, [...path, 'body'], depth);
      const annotation = input.annotation == null ? null : requireChild(input.annotation, [...path, 'annotation'], depth);
      if (['list', 'solution', 'relation'].includes(body.type)) throw invalid('Invalid over/under body', path);
      if (annotation && ['list', 'solution', 'relation'].includes(annotation.type)) throw invalid('Invalid over/under annotation', path);
      return { type: 'overunder', kind: input.kind, body, annotation };
    }
    case 'chem': {
      if (typeof input.raw !== 'string' || !input.raw.trim()) throw invalid('Chemistry expression must be a non-empty string', path);
      const raw = input.raw.trim();
      const kind = deriveChemKind(raw);
      return { type: 'chem', raw, kind };
    }
    default:
      throw invalid(`Unknown node type "${String(type)}"`, path);
  }
}

function normalizeList(items) {
  const isPlain = (n) => !['relation', 'solution', 'list'].includes(n.type);
  if (items.length >= 2) {
    const allSameEquation = items.every((n) => n.type === 'relation' && n.op === '=' && n.left.type === 'sym')
      && items.every((n) => n.left.name === items[0].left.name);
    if (allSameEquation) {
      return canonicalizeNode({ type: 'solution', variable: items[0].left.name, values: items.map((n) => n.right) }, [], 0);
    }
    if (items[0].type === 'relation' && items[0].op === '=' && items[0].left.type === 'sym' && items.slice(1).every(isPlain)) {
      return canonicalizeNode({ type: 'solution', variable: items[0].left.name, values: [items[0].right, ...items.slice(1)] }, [], 0);
    }
  }
  return { type: 'list', items };
}

/** Structural validation; never throws. */
export function validateIR(node) {
  try {
    canonicalize(node);
    return { ok: true, errors: [] };
  } catch (err) {
    return { ok: false, errors: [{ code: err.code || 'invalid_ir', message: err.message, path: err.path || [] }] };
  }
}

// ---------------------------------------------------------------------------
// Serialisation and equality
// ---------------------------------------------------------------------------

function sortKeysDeep(value) {
  if (Array.isArray(value)) return value.map(sortKeysDeep);
  if (value && typeof value === 'object') {
    const out = {};
    for (const key of Object.keys(value).sort()) out[key] = sortKeysDeep(value[key]);
    return out;
  }
  return value;
}

/** Canonical JSON (recursively sorted keys) for hashing, caching and equality. */
export function serializeIR(node) {
  return JSON.stringify(sortKeysDeep(canonicalize(node)));
}

/** Parse canonical JSON or a plain object back into a canonical IR node. */
export function deserializeIR(input) {
  const data = typeof input === 'string' ? JSON.parse(input) : input;
  return canonicalize(data);
}

export function irKey(node) {
  return serializeIR(node);
}

export function irEquals(a, b) {
  return serializeIR(a) === serializeIR(b);
}

// ---------------------------------------------------------------------------
// Inspection helpers
// ---------------------------------------------------------------------------

export function isNumberNode(node) {
  return Boolean(node && node.type === 'num');
}

export function numberValue(node) {
  return node && node.type === 'num' ? node.value : null;
}

/** Direct child nodes of an IR node, in source order. */
export function irChildren(node) {
  if (!node || typeof node !== 'object') return [];
  switch (node.type) {
    case 'neg': case 'factorial': case 'percent': case 'degree': case 'accent': return [node.arg];
    case 'op': return [...node.args];
    case 'call': return [...node.args];
    case 'root': return node.index ? [node.radicand, node.index] : [node.radicand];
    case 'sub': return [node.base, node.sub];
    case 'matrix': return node.rows.flat();
    case 'vector': case 'list': return [...node.items];
    case 'relation': return [node.left, node.right];
    case 'solution': return [...node.values];
    case 'integral': return [node.lower, node.upper, node.integrand].filter(Boolean);
    case 'sum': case 'product': return [node.lower, node.upper, node.body].filter(Boolean);
    case 'limit': return [node.target, node.body];
    case 'derivative': return [node.order, node.body];
    case 'overunder': return node.annotation ? [node.body, node.annotation] : [node.body];
    default: return [];
  }
}

/** Depth-first walk over an IR tree. Returning false from `fn` skips children. */
export function walkIR(node, fn, parent = null, path = []) {
  if (!node) return;
  const result = fn(node, parent, path);
  if (result === false) return;
  irChildren(node).forEach((child, index) => walkIR(child, fn, node, [...path, index]));
}

// ---------------------------------------------------------------------------
// Canonical text
// ---------------------------------------------------------------------------

export function precedenceOf(node) {
  switch (node.type) {
    case 'num': return node.value.startsWith('-') ? 4 : 7;
    case 'sym': case 'call': case 'root': case 'matrix': case 'vector': case 'chem':
    case 'integral': case 'sum': case 'product': case 'limit': case 'derivative':
    case 'accent': case 'overunder':
      return 7;
    case 'sub': case 'factorial': case 'percent': case 'degree': return 6;
    case 'op': return node.op === '^' ? 5 : (node.op === '+' || node.op === '-') ? 2 : 3;
    case 'neg': return 4;
    case 'relation': return 1;
    case 'list': case 'solution': return 0;
    default: return 0;
  }
}

const REL_DISPLAY = { '=': '=', '<': '<', '>': '>', '<=': '<=', '>=': '>=', '!=': '!=', '≈': '≈', '->': '->' };

function matrixLatexEnv(fence) {
  switch (fence) {
    case 'paren': return 'pmatrix';
    case 'bracket': return 'bmatrix';
    case 'brace': return 'Bmatrix';
    case 'braceLeft': return 'cases';
    case 'bar': return 'vmatrix';
    case 'norm': return 'Vmatrix';
    default: return 'pmatrix';
  }
}

/**
 * Deterministic plain-text form of an IR node. The output re-parses through
 * `parseCalculatorInput` to the same canonical IR.
 */
export function toCanonicalText(node) {
  const canonical = canonicalize(node);
  return printNode(canonical);
}

function wrapText(node, minPrec) {
  const text = printNode(node);
  if (node.type === 'integral' && !node.variable && minPrec > 0) return `(${text})`;
  return precedenceOf(node) < minPrec ? `(${text})` : text;
}

function printNode(node) {
  switch (node.type) {
    case 'num': return node.value;
    case 'sym': return node.name;
    case 'neg': return `-${wrapText(node.arg, 5)}`;
    case 'op': {
      const [a, b] = node.args;
      if (node.op === '^') return `${wrapText(a, 6)}^${wrapText(b, 5)}`;
      if (node.op === 'mod') return `${wrapText(a, 3)} mod ${wrapText(b, 4)}`;
      const prec = precedenceOf(node);
      return `${wrapText(a, prec)} ${node.op} ${wrapText(b, prec + 1)}`;
    }
    case 'factorial': return `${wrapText(node.arg, 6)}!`;
    case 'percent': return `${wrapText(node.arg, 6)}%`;
    case 'degree': return `${wrapText(node.arg, 6)}°`;
    case 'call': return `${node.name}(${node.args.map(printNode).join(', ')})`;
    case 'root': return node.index
      ? `root(${printNode(node.radicand)}, ${printNode(node.index)})`
      : `sqrt(${printNode(node.radicand)})`;
    case 'sub': return `sub(${printNode(node.base)}, ${printNode(node.sub)})`;
    case 'matrix': return printMatrix(node);
    case 'vector': return `[${node.items.map(printNode).join(', ')}]`;
    case 'list': return node.items.map(printNode).join(', ');
    case 'relation': return `${wrapText(node.left, 2)} ${REL_DISPLAY[node.op] || node.op} ${wrapText(node.right, 2)}`;
    case 'solution': return `${node.variable} = ${node.values.map(printNode).join(', ')}`;
    case 'integral': return printIntegral(node);
    case 'sum': return printNary(node, '\\sum');
    case 'product': return printNary(node, '\\prod');
    case 'limit': return printLimit(node);
    case 'derivative': return printDerivative(node);
    case 'accent': return `\\${node.kind}{${printNode(node.arg)}}`;
    case 'overunder': return printOverunder(node);
    case 'chem': return `\\ce{${node.raw}}`;
    default: throw invalid(`Cannot print node type "${node.type}"`);
  }
}

function printMatrix(node) {
  if (node.fence === 'bracket') {
    return `[${node.rows.map((row) => `[${row.map(printNode).join(', ')}]`).join(', ')}]`;
  }
  const env = matrixLatexEnv(node.fence);
  const rows = node.rows.map((row) => row.map(printNode).join(' & ')).join(' \\\\ ');
  return `\\begin{${env}}${rows}\\end{${env}}`;
}

function printBounds(lower, upper) {
  let out = '';
  if (lower) out += `_{${printNode(lower)}}`;
  if (upper) out += `^{${printNode(upper)}}`;
  return out;
}

function printIntegral(node) {
  const bounds = printBounds(node.lower, node.upper);
  const diff = node.variable ? ` \\, d${node.variable}` : '';
  return `\\int${bounds} {${printNode(node.integrand)}}${diff}`;
}

function printNary(node, command) {
  const sub = node.variable && node.lower
    ? `_{${node.variable}=${printNode(node.lower)}}`
    : node.lower ? `_{${printNode(node.lower)}}` : '';
  const sup = node.upper ? `^{${printNode(node.upper)}}` : '';
  return `${command}${sub}${sup} {${printNode(node.body)}}`;
}

function printLimit(node) {
  const suffix = node.direction === 'right' ? '^{+}' : node.direction === 'left' ? '^{-}' : '';
  return `\\lim_{${node.variable} \\to ${printNode(node.target)}${suffix}} {${printNode(node.body)}}`;
}

function printDerivative(node) {
  const orderIsOne = node.order.type === 'num' && node.order.value === '1';
  if (orderIsOne) return `\\frac{d}{d${node.variable}} {${printNode(node.body)}}`;
  const orderText = printNode(node.order);
  return `\\frac{d^{${orderText}}}{d${node.variable}^{${orderText}}} {${printNode(node.body)}}`;
}

function printOverunder(node) {
  const body = printNode(node.body);
  const annotation = node.annotation ? printNode(node.annotation) : null;
  switch (node.kind) {
    case 'overline': return `\\overline{${body}}`;
    case 'underline': return `\\underline{${body}}`;
    case 'overbrace': return `\\overbrace{${body}}${annotation ? `^{${annotation}}` : ''}`;
    case 'underbrace': return `\\underbrace{${body}}${annotation ? `_{${annotation}}` : ''}`;
    case 'overset': return `\\overset{${annotation ?? ''}}{${body}}`;
    case 'underset': return `\\underset{${annotation ?? ''}}{${body}}`;
    case 'stackrel': return `\\stackrel{${annotation ?? ''}}{${body}}`;
    default: return `\\overline{${body}}`;
  }
}

export default {
  IR_VERSION, BINARY_OPS, RELATION_OPS, MATRIX_FENCES, LIMIT_DIRECTIONS, CHEM_KINDS,
  isFunctionName, functionInfo, constantName,
  GREEK_TO_NAME, NAME_TO_GREEK, CONSTANT_NAMES, FUNCTION_TABLE, FUNCTION_LOOKUP, INVERSE_FUNCTIONS,
  ACCENT_KINDS, OVERUNDER_KINDS,
  canonicalSymbolName, canonicalizeDecimal,
  num, sym, neg, op, add, sub, mul, div, pow, mod, factorial, percent, degree, call, root,
  subscript, matrix, vector, list, relation, solution, integral, sum, product, limit, derivative,
  accent, overunder, chem, canonicalize, validateIR, serializeIR, deserializeIR, irKey, irEquals,
  isNumberNode, numberValue, irChildren, walkIR, precedenceOf, toCanonicalText,
};
