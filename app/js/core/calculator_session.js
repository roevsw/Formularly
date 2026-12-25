/**
 * Calculator session state for Formularly.
 *
 * Holds the history tape, variables, user-defined functions, the memory
 * register, addressable answers (Ans / Ans(n) / PrevAns), calculator
 * settings, undo/redo stacks and JSON persistence. The module is a
 * dependency-free ES module and keeps every piece of state JSON-safe so a
 * session can be saved, restored and shared with the Python service.
 *
 * Integration contract:
 *   - A session never evaluates mathematics itself. Pass an `evaluate`
 *     callback (and optionally `solveEquation`) to `runStatement`, or call
 *     the lower-level methods directly from the calculator controller.
 *   - Function evaluation is delegated to the supplied evaluator with a
 *     scope object `{ name, params, variables, functions, call }` where
 *     `call(name, args)` invokes another user function with cycle checks.
 */

export const SESSION_VERSION = 1;

export const HISTORY_KINDS = Object.freeze([
  'calculation', 'assignment', 'function', 'equation', 'conversion', 'chemistry', 'other',
]);

export const RESERVED_CONSTANTS = Object.freeze([
  'pi', 'π', 'e', 'tau', 'τ', 'phi', 'φ', 'i', 'inf', '∞', 'nan', 'NaN',
  'Ans', 'ans', 'M', 'MR', 'MC',
]);

export const RESERVED_FUNCTIONS = Object.freeze([
  'sin', 'cos', 'tan', 'cot', 'sec', 'csc',
  'arcsin', 'arccos', 'arctan', 'arccot', 'arcsec', 'arccsc',
  'asin', 'acos', 'atan', 'acot', 'asec', 'acsc',
  'sinh', 'cosh', 'tanh', 'coth', 'sech', 'csch',
  'arsinh', 'arcosh', 'artanh', 'asinh', 'acosh', 'atanh',
  'exp', 'ln', 'log', 'lg', 'log10', 'log2', 'logb',
  'sqrt', 'cbrt', 'root', 'nthroot', 'abs', 'sign', 'sgn', 'floor', 'ceil',
  'round', 'trunc', 'frac', 'mod', 'rem', 'gcd', 'lcm', 'factorial', 'fact',
  'nCr', 'nPr', 'binom', 'perm', 'comb', 'min', 'max', 'sum', 'prod',
  'mean', 'median', 'mode', 'stdev', 'stdevp', 'stddev', 'variance', 'var', 'varp',
  'random', 'rand', 'randint', 'Re', 'Im', 'arg', 'conj', 'cis', 'polar', 'rect',
  'deg', 'rad', 'grad', 'det', 'inv', 'transpose', 'rank', 'trace', 'norm',
  'dot', 'cross', 'solve', 'diff', 'integrate', 'limit', 'series', 'simplify',
  'expand', 'factor', 'subst', 'if', 'and', 'or', 'not', 'xor', 'nand', 'nor',
]);

export const RESERVED_NAMES = Object.freeze([...new Set([...RESERVED_CONSTANTS, ...RESERVED_FUNCTIONS])]);

const RESERVED_LOWER = new Set(RESERVED_NAMES.map((n) => n.toLowerCase()));
const ANSWER_TOKEN_RE = /^(?:ans|prevans)\d*$/;

const GREEK = 'αβγδεζηθικλμνξοπρστυφχψωΑΒΓΔΕΖΗΘΙΚΛΜΝΞΟΠΡΣΤΥΦΧΨΩ';
const IDENT_SOURCE = `[A-Za-z${GREEK}][A-Za-z0-9_${GREEK}]*`;
const IDENT_RE = new RegExp(`^${IDENT_SOURCE}$`);
const FUNCTION_LEFT_RE = new RegExp(`^([A-Za-z${GREEK}][A-Za-z0-9_${GREEK}]*)\\s*\\(([\\s\\S]*)\\)$`);
const SETTING_KEY_RE = /^[A-Za-z0-9_.-]{1,64}$/;
const GREEK_SET = new Set(Array.from(GREEK));

export class SessionError extends Error {
  constructor(code, message, details = undefined) {
    super(message);
    this.name = 'SessionError';
    this.code = code;
    if (details !== undefined) this.details = details;
  }
}

// ---------------------------------------------------------------------------
// Names and JSON-safe values
// ---------------------------------------------------------------------------

function isSettingKey(key) {
  if (typeof key !== 'string' || !SETTING_KEY_RE.test(key)) return false;
  return key !== '__proto__' && key !== 'prototype' && key !== 'constructor';
}

export function isReservedName(name) {
  if (typeof name !== 'string' || !name) return false;
  const lower = name.toLowerCase();
  if (RESERVED_LOWER.has(lower)) return true;
  return ANSWER_TOKEN_RE.test(lower);
}

export function isValidIdentifier(name) {
  if (typeof name !== 'string') return false;
  if (name.length === 0 || Array.from(name).length > 32) return false;
  return IDENT_RE.test(name);
}

export function isValidVariableName(name) {
  return isValidIdentifier(name) && !isReservedName(name);
}

export function isValidFunctionName(name) {
  return isValidIdentifier(name) && !isReservedName(name);
}

function isGreek(ch) {
  return GREEK_SET.has(ch);
}

function isAsciiLetter(ch) {
  return (ch >= 'a' && ch <= 'z') || (ch >= 'A' && ch <= 'Z');
}

function isAsciiDigit(ch) {
  return ch >= '0' && ch <= '9';
}

function isIdentStart(ch) {
  return isAsciiLetter(ch) || isGreek(ch);
}

function isIdentPart(ch) {
  return isAsciiLetter(ch) || isAsciiDigit(ch) || ch === '_' || isGreek(ch);
}

function hasOwn(obj, key) {
  return Object.prototype.hasOwnProperty.call(obj, key);
}

/**
 * Deep-copy a JSON-compatible value, rejecting anything that would not
 * survive JSON serialisation unchanged (functions, symbols, BigInt, NaN,
 * Infinity, class instances, circular structures).
 */
export function cloneJson(value, path = 'value', seen = new Set()) {
  if (!(seen instanceof Set)) seen = new Set();
  if (value === null) return null;
  const t = typeof value;
  if (t === 'string' || t === 'boolean') return value;
  if (t === 'number') {
    if (!Number.isFinite(value)) throw new SessionError('invalid_value', `${path} must be a finite number`);
    return value;
  }
  if (t === 'undefined') throw new SessionError('invalid_value', `${path} must not be undefined`);
  if (Array.isArray(value)) {
    if (seen.has(value)) throw new SessionError('invalid_value', `${path} contains a circular reference`);
    seen.add(value);
    try {
      return value.map((item, i) => cloneJson(item, `${path}[${i}]`, seen));
    } finally {
      seen.delete(value);
    }
  }
  if (t === 'object') {
    const proto = Object.getPrototypeOf(value);
    if (proto !== Object.prototype && proto !== null) {
      throw new SessionError('invalid_value', `${path} must be a plain object`);
    }
    if (seen.has(value)) throw new SessionError('invalid_value', `${path} contains a circular reference`);
    seen.add(value);
    try {
      const out = {};
      for (const key of Object.keys(value)) {
        const item = value[key];
        if (item === undefined) continue;
        out[key] = cloneJson(item, `${path}.${key}`, seen);
      }
      return out;
    } finally {
      seen.delete(value);
    }
  }
  throw new SessionError('invalid_value', `${path} is not JSON-serialisable (${t})`);
}

function cloneEntry(entry) {
  return entry == null ? null : cloneJson(entry);
}

// ---------------------------------------------------------------------------
// Exact decimal and fraction helpers (used by the memory register)
// ---------------------------------------------------------------------------

const DECIMAL_RE = /^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?$/;
const FRACTION_RE = /^([+-]?)(\d+)\s*\/\s*(\d+)$/;

function absBig(x) {
  return x < 0n ? -x : x;
}

function gcdBig(a, b) {
  a = absBig(a);
  b = absBig(b);
  while (b) {
    const t = a % b;
    a = b;
    b = t;
  }
  return a;
}

function pow10Big(n) {
  let out = 1n;
  for (let i = 0; i < n; i++) out *= 10n;
  return out;
}

/** Parse a number or numeric string into an exact rational `{ num, den, isFraction }`. */
export function parseNumeric(value) {
  if (typeof value === 'number') {
    if (!Number.isFinite(value)) throw new SessionError('not_numeric', 'Value must be a finite number');
    return parseNumeric(String(value));
  }
  if (typeof value !== 'string') throw new SessionError('not_numeric', 'Value must be a number or numeric string');
  const s = value.trim().replace(/\u2212/g, '-');
  if (!s) throw new SessionError('not_numeric', 'Value must not be empty');
  const fm = FRACTION_RE.exec(s);
  if (fm) {
    const sign = fm[1] === '-' ? -1n : 1n;
    const num = sign * BigInt(fm[2]);
    const den = BigInt(fm[3]);
    if (den === 0n) throw new SessionError('not_numeric', 'Division by zero in numeric value');
    const g = gcdBig(num, den) || 1n;
    return { num: num / g, den: den / g, isFraction: true };
  }
  if (!DECIMAL_RE.test(s)) throw new SessionError('not_numeric', `Not a numeric value: '${value}'`);
  let sign = 1n;
  let body = s;
  if (body[0] === '+' || body[0] === '-') {
    if (body[0] === '-') sign = -1n;
    body = body.slice(1);
  }
  let exp = 0;
  const eIdx = body.search(/[eE]/);
  if (eIdx >= 0) {
    exp = parseInt(body.slice(eIdx + 1), 10);
    body = body.slice(0, eIdx);
  }
  const dot = body.indexOf('.');
  let digits = body;
  let fracLen = 0;
  if (dot >= 0) {
    fracLen = body.length - dot - 1;
    digits = body.slice(0, dot) + body.slice(dot + 1);
  }
  let num = sign * BigInt(digits || '0');
  const scale = exp - fracLen;
  let den = 1n;
  if (scale >= 0) num *= pow10Big(scale);
  else den = pow10Big(-scale);
  const g = gcdBig(num, den) || 1n;
  return { num: num / g, den: den / g, isFraction: false };
}

function terminatingDecimalLength(den) {
  let d = den;
  let twos = 0;
  let fives = 0;
  while (d % 2n === 0n) { d /= 2n; twos++; }
  while (d % 5n === 0n) { d /= 5n; fives++; }
  if (d !== 1n) return null;
  return Math.max(twos, fives);
}

/** Format an exact rational, preferring a reduced fraction or a terminating decimal. */
export function formatRational(num, den, preferFraction = false) {
  if (den === 0n) throw new SessionError('not_numeric', 'Division by zero in numeric value');
  if (den < 0n) { num = -num; den = -den; }
  const g = gcdBig(num, den) || 1n;
  num /= g;
  den /= g;
  if (num === 0n) return '0';
  if (preferFraction) {
    return den === 1n ? num.toString() : `${num.toString()}/${den.toString()}`;
  }
  const places = terminatingDecimalLength(den);
  if (places === null) {
    return den === 1n ? num.toString() : `${num.toString()}/${den.toString()}`;
  }
  const negative = num < 0n;
  const abs = negative ? -num : num;
  const scaled = abs * pow10Big(places);
  const quotient = scaled / den;
  let digits = quotient.toString();
  let out;
  if (places === 0) {
    out = digits;
  } else {
    if (digits.length <= places) digits = digits.padStart(places + 1, '0');
    const intPart = digits.slice(0, digits.length - places);
    let fracPart = digits.slice(digits.length - places).replace(/0+$/, '');
    out = fracPart ? `${intPart}.${fracPart}` : intPart;
  }
  return negative ? `-${out}` : out;
}

/** Canonical numeric string: exact decimal when possible, fraction when written as one. */
export function normalizeNumeric(value) {
  const p = parseNumeric(value);
  return formatRational(p.num, p.den, p.isFraction);
}

export function addNumeric(a, b) {
  const x = parseNumeric(a);
  const y = parseNumeric(b);
  const num = x.num * y.den + y.num * x.den;
  const den = x.den * y.den;
  return formatRational(num, den, x.isFraction || y.isFraction);
}

export function subtractNumeric(a, b) {
  const x = parseNumeric(a);
  const y = parseNumeric(b);
  const num = x.num * y.den - y.num * x.den;
  const den = x.den * y.den;
  return formatRational(num, den, x.isFraction || y.isFraction);
}

// ---------------------------------------------------------------------------
// Statement parsing and identifier scanning
// ---------------------------------------------------------------------------

function parseError(code, message, position = 0) {
  return { kind: 'error', code, message, position };
}

function scanTopLevelEquals(s) {
  const found = [];
  let parens = 0;
  let brackets = 0;
  let braces = 0;
  for (let i = 0; i < s.length; i++) {
    const ch = s[i];
    if (ch === '\\') { i++; continue; }
    if (ch === '(') parens++;
    else if (ch === ')') parens = Math.max(0, parens - 1);
    else if (ch === '[') brackets++;
    else if (ch === ']') brackets = Math.max(0, brackets - 1);
    else if (ch === '{') braces++;
    else if (ch === '}') braces = Math.max(0, braces - 1);
    if (parens || brackets || braces) continue;
    if (ch === ':' && s[i + 1] === '=') {
      found.push({ start: i, end: i + 2, op: ':=' });
      i++;
      continue;
    }
    if (ch === '=') {
      const prev = i > 0 ? s[i - 1] : '';
      const next = i + 1 < s.length ? s[i + 1] : '';
      if (prev === '<' || prev === '>' || prev === '!' || prev === '=') continue;
      if (next === '=') {
        found.push({ start: i, end: i + 2, op: '==' });
        i++;
        continue;
      }
      if (next === '>') continue;
      found.push({ start: i, end: i + 1, op: '=' });
    }
  }
  return found;
}

/**
 * Classify a calculator input line.
 *
 *   'a = 5'            -> { kind: 'assignment', name: 'a', expression: '5' }
 *   'f(x) = x^2 + 1'   -> { kind: 'function', name: 'f', params: ['x'], expression: 'x^2 + 1' }
 *   'x^2 - 5x + 6 = 0' -> { kind: 'equation', left: 'x^2 - 5x + 6', right: '0' }
 *   '2 + 3 * 4'        -> { kind: 'expression', expression: '2 + 3 * 4' }
 *
 * Invalid definitions return `{ kind: 'error', code, message, position }`.
 * `:=` is accepted as an explicit assignment operator; `==` is always an
 * equation separator.
 */
export function parseStatement(text) {
  if (typeof text !== 'string') return parseError('invalid_input', 'Statement must be a string', 0);
  const original = text.trim();
  if (!original) return parseError('empty_statement', 'Enter an expression', 0);
  const normalized = original.replace(/＝/g, '=').replace(/≔/g, ':=');
  const seps = scanTopLevelEquals(normalized);
  if (seps.length === 0) {
    return { kind: 'expression', expression: original, source: original };
  }
  if (seps.length > 1) {
    return parseError('multiple_equals', 'Only one top-level equals sign is allowed', seps[1].start);
  }
  const sep = seps[0];
  const rawLeft = normalized.slice(0, sep.start);
  const rawRight = normalized.slice(sep.end);
  const left = rawLeft.trim();
  const right = rawRight.trim();
  const leftStart = rawLeft.length - rawLeft.trimStart().length;
  const rightStart = sep.end + (rawRight.length - rawRight.trimStart().length);
  if (!left) return parseError('missing_left_side', 'Missing expression before the equals sign', sep.start);
  if (!right) return parseError('missing_right_side', 'Missing expression after the equals sign', normalized.length);

  if (sep.op === '==') {
    return { kind: 'equation', left: normalized.slice(0, sep.start).trim(), right: normalized.slice(sep.end).trim(), source: original };
  }
  if (sep.op === '=' || sep.op === ':=') {
    const fnMatch = FUNCTION_LEFT_RE.exec(left);
    if (fnMatch) {
      const name = fnMatch[1];
      const paramText = fnMatch[2];
      if (isReservedName(name)) {
        return parseError('reserved_name', `'${name}' is a reserved name and cannot be defined`, leftStart);
      }
      if (!paramText.trim()) {
        return parseError('invalid_parameters', 'A function definition needs at least one parameter', leftStart);
      }
      const params = [];
      const seen = new Set();
      for (const piece of paramText.split(',')) {
        const param = piece.trim();
        if (!param) return parseError('invalid_parameters', 'Empty parameter in function definition', leftStart);
        if (!isValidIdentifier(param)) {
          const at = normalized.indexOf(param, leftStart);
          return parseError('invalid_parameters', `'${param}' is not a valid parameter name`, at >= 0 ? at : leftStart);
        }
        if (isReservedName(param)) {
          const at = normalized.indexOf(param, leftStart);
          return parseError('invalid_parameters', `'${param}' is a reserved name and cannot be a parameter`, at >= 0 ? at : leftStart);
        }
        if (seen.has(param)) {
          const at = normalized.indexOf(param, leftStart);
          return parseError('invalid_parameters', `Duplicate parameter '${param}'`, at >= 0 ? at : leftStart);
        }
        if (param === name) {
          return parseError('invalid_parameters', `Parameter '${param}' cannot have the function's own name`, leftStart);
        }
        seen.add(param);
        params.push(param);
      }
      return { kind: 'function', name, params, expression: right, source: original };
    }
    if (IDENT_RE.test(left)) {
      if (isReservedName(left)) {
        return parseError('reserved_name', `'${left}' is a reserved name and cannot be assigned`, leftStart);
      }
      return { kind: 'assignment', name: left, expression: right, source: original };
    }
    if (sep.op === ':=') {
      return parseError('invalid_assignment', 'The left side of := must be a variable or function definition', leftStart);
    }
    return { kind: 'equation', left: normalized.slice(0, sep.start).trim(), right: normalized.slice(sep.end).trim(), source: original };
  }
  return parseError('invalid_operator', `Unsupported assignment operator '${sep.op}'`, sep.start);
}

/**
 * Scan an expression for identifier names and function calls.
 *
 * LaTeX command names (`\frac`, `\sin`, ...) are skipped. Scientific
 * notation (`1e5`, `2.5E-3`) is not mistaken for identifiers, while
 * implicit multiplication (`2x`) still yields `x`. Identifiers are returned
 * in first-appearance order; `calls` lists the subset followed by `(`.
 */
export function extractIdentifiers(text) {
  if (typeof text !== 'string' || !text) return { identifiers: [], calls: [] };
  const identifiers = [];
  const calls = [];
  const seen = new Set();
  const callSeen = new Set();
  let i = 0;
  const n = text.length;
  while (i < n) {
    const ch = text[i];
    if (ch === '\\') {
      i++;
      if (i < n && isAsciiLetter(text[i])) {
        while (i < n && isAsciiLetter(text[i])) i++;
      }
      continue;
    }
    if (isIdentStart(ch)) {
      if ((ch === 'e' || ch === 'E') && i > 0 && isAsciiDigit(text[i - 1])) {
        const next = i + 1 < n ? text[i + 1] : '';
        if (isAsciiDigit(next) || ((next === '+' || next === '-') && i + 2 < n && isAsciiDigit(text[i + 2]))) {
          i++;
          continue;
        }
      }
      let j = i + 1;
      while (j < n && isIdentPart(text[j])) j++;
      const name = text.slice(i, j);
      if (!seen.has(name)) {
        seen.add(name);
        identifiers.push(name);
      }
      let k = j;
      while (k < n && /\s/.test(text[k])) k++;
      if (k < n && text[k] === '(' && !callSeen.has(name)) {
        callSeen.add(name);
        calls.push(name);
      }
      i = j;
      continue;
    }
    i++;
  }
  return { identifiers, calls };
}

// ---------------------------------------------------------------------------
// Session state, serialisation and validation
// ---------------------------------------------------------------------------

export function emptySessionState() {
  return {
    version: SESSION_VERSION,
    nextSeq: 1,
    history: [],
    answers: [],
    variables: {},
    functions: {},
    memory: { value: '0', updatedAt: null },
    settings: {},
  };
}

function isPlainObject(value) {
  return value !== null && typeof value === 'object' && !Array.isArray(value)
    && (Object.getPrototypeOf(value) === Object.prototype || Object.getPrototypeOf(value) === null);
}

function warning(code, message, extra = undefined) {
  return extra === undefined ? { code, message } : { code, message, ...extra };
}

function sortedObjectClone(map) {
  const out = {};
  for (const key of Object.keys(map).sort()) out[key] = cloneJson(map[key]);
  return out;
}

function canonicalState(state) {
  const history = state.history.map((e) => ({
    id: e.id,
    seq: e.seq,
    input: e.input,
    result: e.result,
    decimal: e.decimal ?? null,
    exact: e.exact === true,
    kind: e.kind,
    time: e.time,
    tags: [...e.tags],
    meta: cloneJson(e.meta ?? {}),
  }));
  const answers = state.answers.map((a) => ({
    value: a.value,
    decimal: a.decimal ?? null,
    exact: a.exact === true,
    entryId: a.entryId,
    seq: a.seq,
    time: a.time,
  }));
  const variables = {};
  for (const name of Object.keys(state.variables).sort()) {
    const v = state.variables[name];
    variables[name] = {
      value: cloneJson(v.value),
      updatedAt: v.updatedAt ?? null,
      source: v.source ?? null,
    };
  }
  const functions = {};
  for (const name of Object.keys(state.functions).sort()) {
    const f = state.functions[name];
    functions[name] = {
      params: [...f.params],
      body: f.body,
      updatedAt: f.updatedAt ?? null,
      source: f.source ?? null,
    };
  }
  const settings = {};
  for (const key of Object.keys(state.settings).sort()) {
    settings[key] = cloneJson(state.settings[key]);
  }
  return {
    version: SESSION_VERSION,
    nextSeq: state.nextSeq,
    history,
    answers,
    variables,
    functions,
    memory: { value: state.memory.value, updatedAt: state.memory.updatedAt ?? null },
    settings,
  };
}

function findCycleFrom(functions, start) {
  const names = new Set(Object.keys(functions));
  const stack = [];
  const onStack = new Set();
  const visited = new Set();
  function dfs(node) {
    stack.push(node);
    onStack.add(node);
    const fn = functions[node];
    const params = new Set(fn.params);
    for (const id of extractIdentifiers(fn.body).identifiers) {
      if (!names.has(id) || params.has(id)) continue;
      if (onStack.has(id)) return stack.slice(stack.indexOf(id)).concat(id);
      if (!visited.has(id)) {
        visited.add(id);
        const cycle = dfs(id);
        if (cycle) return cycle;
      }
    }
    stack.pop();
    onStack.delete(node);
    return null;
  }
  visited.add(start);
  return dfs(start);
}

function cyclicFunctionNames(functions) {
  const bad = new Set();
  for (const name of Object.keys(functions)) {
    if (findCycleFrom(functions, name)) bad.add(name);
  }
  return bad;
}

function normalizeHistoryEntry(raw, ctx) {
  if (!isPlainObject(raw)) return null;
  if (typeof raw.input !== 'string' || !raw.input.trim()) return null;
  let result = raw.result;
  if (typeof result === 'number' && Number.isFinite(result)) result = String(result);
  if (typeof result === 'boolean') result = String(result);
  if (typeof result !== 'string') return null;
  let kind = raw.kind;
  if (typeof kind !== 'string' || !HISTORY_KINDS.includes(kind)) {
    kind = 'other';
    const kindText = raw.kind === undefined || raw.kind === null ? 'missing' : String(raw.kind);
    ctx.warnings.push(warning('unknown_history_kind', `History entry kind '${kindText}' was replaced by 'other'`));
  }
  let decimal = raw.decimal;
  if (typeof decimal === 'number' && Number.isFinite(decimal)) decimal = String(decimal);
  if (typeof decimal !== 'string') decimal = null;
  const exact = raw.exact === true;
  let time = raw.time;
  if (typeof time !== 'number' || !Number.isFinite(time)) time = 0;
  let tags = [];
  if (Array.isArray(raw.tags)) {
    tags = raw.tags.filter((t) => typeof t === 'string');
    if (tags.length !== raw.tags.length) {
      ctx.warnings.push(warning('invalid_tags', 'Non-string history tags were dropped'));
    }
  } else if (raw.tags !== undefined) {
    ctx.warnings.push(warning('invalid_tags', 'History tags must be an array of strings'));
  }
  let meta = {};
  if (raw.meta !== undefined) {
    try {
      meta = cloneJson(raw.meta);
      if (!isPlainObject(meta)) throw new SessionError('invalid_value', 'meta must be an object');
    } catch {
      meta = {};
      ctx.warnings.push(warning('invalid_meta', 'History entry metadata was not JSON-serialisable and was dropped'));
    }
  }
  let seq = raw.seq;
  if (!Number.isInteger(seq) || seq < 1 || ctx.seqs.has(seq)) {
    seq = ctx.nextSeq;
    ctx.warnings.push(warning('repair_seq', `History entry sequence number was repaired to ${seq}`));
  }
  if (seq >= ctx.nextSeq) ctx.nextSeq = seq + 1;
  ctx.seqs.add(seq);
  let id = raw.id;
  if (typeof id !== 'string' || !id || ctx.ids.has(id)) {
    id = `h${seq}`;
    ctx.warnings.push(warning('repair_id', `History entry id was repaired to '${id}'`));
  }
  ctx.ids.add(id);
  return {
    id,
    seq,
    input: raw.input.trim(),
    result,
    decimal,
    exact,
    kind,
    time,
    tags,
    meta,
  };
}

function normalizeAnswerEntry(raw) {
  if (!isPlainObject(raw)) return null;
  let value = raw.value;
  if (typeof value === 'number' && Number.isFinite(value)) value = String(value);
  if (typeof value === 'boolean') value = String(value);
  if (typeof value !== 'string' || value === '') return null;
  let decimal = raw.decimal;
  if (typeof decimal === 'number' && Number.isFinite(decimal)) decimal = String(decimal);
  if (typeof decimal !== 'string') decimal = null;
  let entryId = raw.entryId;
  if (typeof entryId !== 'string') entryId = '';
  let seq = raw.seq;
  if (!Number.isInteger(seq) || seq < 0) seq = 0;
  let time = raw.time;
  if (typeof time !== 'number' || !Number.isFinite(time)) time = 0;
  return { value, decimal, exact: raw.exact === true, entryId, seq, time };
}

/**
 * Validate and repair a serialized session object. Invalid entries are
 * dropped or repaired and reported in `warnings`; an unsupported future
 * version throws `SessionError('unsupported_version', ...)`.
 */
export function normalizeSessionState(raw, options = {}) {
  const historyLimit = Number.isInteger(options.historyLimit) && options.historyLimit > 0 ? options.historyLimit : 500;
  const answerLimit = Number.isInteger(options.answerLimit) && options.answerLimit > 0 ? options.answerLimit : 20;
  const maxParams = Number.isInteger(options.maxParams) && options.maxParams > 0 ? options.maxParams : 8;
  const warnings = [];
  if (!isPlainObject(raw)) throw new SessionError('invalid_session', 'Session state must be a JSON object');
  const version = raw.version === undefined ? 1 : raw.version;
  if (!Number.isInteger(version) || version < 1) {
    throw new SessionError('invalid_session', `Unsupported session version: ${String(raw.version)}`);
  }
  if (version > SESSION_VERSION) {
    throw new SessionError('unsupported_version', `Session version ${version} is newer than supported version ${SESSION_VERSION}`);
  }

  const state = emptySessionState();
  let nextSeq = Number.isInteger(raw.nextSeq) && raw.nextSeq >= 1 ? raw.nextSeq : 1;
  const ctx = { nextSeq, seqs: new Set(), ids: new Set(), warnings };

  if (raw.history !== undefined && !Array.isArray(raw.history)) {
    warnings.push(warning('invalid_history', 'History was not an array and was discarded'));
  }
  if (Array.isArray(raw.history)) {
    for (const item of raw.history) {
      const entry = normalizeHistoryEntry(item, ctx);
      if (entry) state.history.push(entry);
      else warnings.push(warning('invalid_history_entry', 'An invalid history entry was dropped'));
    }
  }
  if (state.history.length > historyLimit) {
    const drop = state.history.length - historyLimit;
    state.history = state.history.slice(drop);
    warnings.push(warning('history_trimmed', `${drop} old history entries exceeded the history limit`));
  }
  state.nextSeq = Math.max(ctx.nextSeq, nextSeq);

  if (!Array.isArray(raw.answers)) {
    state.answers = state.history
      .filter((e) => e.kind !== 'function')
      .slice(-answerLimit)
      .reverse()
      .map((e) => ({
        value: e.result,
        decimal: e.decimal,
        exact: e.exact,
        entryId: e.id,
        seq: e.seq,
        time: e.time,
      }));
    if (raw.answers !== undefined) warnings.push(warning('answers_rebuilt', 'Answers were rebuilt from the history tape'));
  } else {
    for (const item of raw.answers) {
      const ans = normalizeAnswerEntry(item);
      if (ans) state.answers.push(ans);
      else warnings.push(warning('invalid_answer', 'An invalid answer entry was dropped'));
    }
    if (state.answers.length > answerLimit) {
      state.answers = state.answers.slice(0, answerLimit);
      warnings.push(warning('answers_trimmed', 'Answers exceeded the answer limit'));
    }
  }

  const variables = {};
  if (raw.variables !== undefined && !isPlainObject(raw.variables)) {
    warnings.push(warning('invalid_variables', 'Variables were not an object and were discarded'));
  }
  if (isPlainObject(raw.variables)) {
    for (const name of Object.keys(raw.variables)) {
      if (!isValidVariableName(name)) {
        warnings.push(warning('invalid_variable_name', `Variable name '${name}' is not allowed and was dropped`));
        continue;
      }
      const rawEntry = raw.variables[name];
      let entry;
      if (isPlainObject(rawEntry) && hasOwn(rawEntry, 'value') && hasOwn(rawEntry, 'updatedAt')) {
        try {
          entry = {
            value: cloneJson(rawEntry.value),
            updatedAt: typeof rawEntry.updatedAt === 'number' && Number.isFinite(rawEntry.updatedAt) ? rawEntry.updatedAt : null,
            source: typeof rawEntry.source === 'string' ? rawEntry.source : null,
          };
        } catch {
          warnings.push(warning('invalid_variable', `Variable '${name}' has an invalid value and was dropped`));
          continue;
        }
      } else {
        try {
          entry = { value: cloneJson(rawEntry), updatedAt: null, source: null };
          warnings.push(warning('bare_variable_value', `Variable '${name}' had a bare value and was wrapped`));
        } catch {
          warnings.push(warning('invalid_variable', `Variable '${name}' has an invalid value and was dropped`));
          continue;
        }
      }
      variables[name] = entry;
    }
  }

  const functions = {};
  if (raw.functions !== undefined && !isPlainObject(raw.functions)) {
    warnings.push(warning('invalid_functions', 'Functions were not an object and were discarded'));
  }
  if (isPlainObject(raw.functions)) {
    for (const name of Object.keys(raw.functions)) {
      if (!isValidFunctionName(name)) {
        warnings.push(warning('invalid_function_name', `Function name '${name}' is not allowed and was dropped`));
        continue;
      }
      if (hasOwn(variables, name)) {
        warnings.push(warning('name_conflict', `'${name}' is both a variable and a function; the variable was dropped`));
        delete variables[name];
      }
      const rawEntry = raw.functions[name];
      if (!isPlainObject(rawEntry) || !Array.isArray(rawEntry.params) || typeof rawEntry.body !== 'string' || !rawEntry.body.trim()) {
        warnings.push(warning('invalid_function', `Function '${name}' is malformed and was dropped`));
        continue;
      }
      const params = rawEntry.params;
      if (params.length < 1 || params.length > maxParams) {
        warnings.push(warning('invalid_function', `Function '${name}' has an invalid number of parameters and was dropped`));
        continue;
      }
      const seen = new Set();
      let valid = true;
      for (const p of params) {
        if (typeof p !== 'string' || !isValidIdentifier(p) || isReservedName(p) || seen.has(p) || p === name) {
          valid = false;
          break;
        }
        seen.add(p);
      }
      if (!valid) {
        warnings.push(warning('invalid_function', `Function '${name}' has invalid parameters and was dropped`));
        continue;
      }
      functions[name] = {
        params: [...params],
        body: rawEntry.body.trim(),
        updatedAt: typeof rawEntry.updatedAt === 'number' && Number.isFinite(rawEntry.updatedAt) ? rawEntry.updatedAt : null,
        source: typeof rawEntry.source === 'string' ? rawEntry.source : null,
      };
    }
  }
  const cyclic = cyclicFunctionNames(functions);
  for (const name of cyclic) {
    delete functions[name];
    warnings.push(warning('recursive_function', `Function '${name}' is recursive and was dropped`));
  }
  state.variables = variables;
  state.functions = functions;

  let memoryValue = '0';
  let memoryUpdatedAt = null;
  if (raw.memory !== undefined) {
    const rawMem = raw.memory;
    let candidate = rawMem;
    if (isPlainObject(rawMem)) {
      candidate = rawMem.value;
      if (typeof rawMem.updatedAt === 'number' && Number.isFinite(rawMem.updatedAt)) memoryUpdatedAt = rawMem.updatedAt;
    }
    try {
      memoryValue = normalizeNumeric(candidate === undefined ? '0' : candidate);
    } catch {
      memoryValue = '0';
      warnings.push(warning('invalid_memory', 'Memory value was not numeric and was reset to 0'));
    }
  }
  state.memory = { value: memoryValue, updatedAt: memoryUpdatedAt };

  if (raw.settings !== undefined && !isPlainObject(raw.settings)) {
    warnings.push(warning('invalid_settings', 'Settings were not an object and were discarded'));
  }
  if (isPlainObject(raw.settings)) {
    for (const key of Object.keys(raw.settings)) {
      if (!isSettingKey(key)) {
        warnings.push(warning('invalid_setting', `Setting key '${key}' is not allowed and was dropped`));
        continue;
      }
      try {
        state.settings[key] = cloneJson(raw.settings[key]);
      } catch {
        warnings.push(warning('invalid_setting', `Setting '${key}' is not JSON-serialisable and was dropped`));
      }
    }
  }
  return { state: canonicalState(state), warnings };
}

/** Serialise a session state (or SessionStore) to compact, key-sorted JSON. */
export function serializeSession(sessionOrState) {
  let state = sessionOrState;
  if (state && typeof state.toJSON === 'function') state = state.toJSON();
  const { state: normalized } = normalizeSessionState(state);
  return JSON.stringify(canonicalState(normalized));
}

/**
 * Parse JSON (or accept a plain object) into a validated session state.
 * Returns `{ state, warnings }`; throws SessionError for invalid JSON or
 * unsupported versions.
 */
export function deserializeSession(input) {
  let raw = input;
  if (typeof input === 'string') {
    try {
      raw = JSON.parse(input);
    } catch {
      throw new SessionError('invalid_json', 'Session data is not valid JSON');
    }
  }
  return normalizeSessionState(raw);
}

// ---------------------------------------------------------------------------
// Evaluation result normalisation
// ---------------------------------------------------------------------------

function sessionErrorPayload(err) {
  if (err instanceof SessionError) {
    const out = { code: err.code, message: err.message };
    if (err.details !== undefined) out.details = err.details;
    return out;
  }
  return { code: 'evaluation_failed', message: String(err && err.message ? err.message : err) };
}

/**
 * Normalise an evaluator return value.
 *
 * Accepted forms:
 *   - a plain value (`'1/2'`, `42`, ...), displayed with String()
 *   - `{ ok: true, value, display?, decimal?, exact?, meta? }`
 *   - `{ ok: false, error: { code?, message?, position? } | string }`
 */
export function normalizeEvaluationResult(raw) {
  if (raw !== null && typeof raw === 'object' && !Array.isArray(raw)) {
    if (raw.ok === false) {
      let err = raw.error;
      if (typeof err === 'string') err = { code: 'evaluation_failed', message: err };
      if (!err || typeof err !== 'object') err = { code: 'evaluation_failed', message: 'Evaluation failed' };
      const out = {
        code: typeof err.code === 'string' && err.code ? err.code : 'evaluation_failed',
        message: typeof err.message === 'string' && err.message ? err.message : 'Evaluation failed',
      };
      if (typeof err.position === 'number' && Number.isFinite(err.position)) out.position = err.position;
      if (err.details !== undefined) {
        try { out.details = cloneJson(err.details); } catch { /* ignore non-JSON details */ }
      }
      return { ok: false, error: out };
    }
    if (raw.ok === true) {
      const value = hasOwn(raw, 'value') ? raw.value : (hasOwn(raw, 'display') ? raw.display : null);
      let display;
      if (raw.display !== undefined && raw.display !== null) display = String(raw.display);
      else if (typeof value === 'string' || typeof value === 'number' || typeof value === 'boolean') display = String(value);
      else if (value === null || value === undefined) display = '';
      else {
        try { display = JSON.stringify(value); } catch { display = String(value); }
      }
      let meta = {};
      if (raw.meta !== undefined && raw.meta !== null) {
        if (!isPlainObject(raw.meta)) throw new SessionError('invalid_value', 'Evaluation meta must be an object');
        meta = cloneJson(raw.meta);
      }
      return {
        ok: true,
        value,
        display,
        decimal: raw.decimal !== undefined && raw.decimal !== null ? String(raw.decimal) : null,
        exact: raw.exact === true,
        meta,
      };
    }
  }
  if (raw === undefined || raw === null) {
    return { ok: false, error: { code: 'evaluation_failed', message: 'Evaluator returned no result' } };
  }
  if (typeof raw === 'number' && !Number.isFinite(raw)) {
    return { ok: false, error: { code: 'evaluation_failed', message: 'Evaluator returned a non-finite number' } };
  }
  if (typeof raw === 'string' || typeof raw === 'number' || typeof raw === 'boolean') {
    return { ok: true, value: raw, display: String(raw), decimal: null, exact: false, meta: {} };
  }
  let display;
  try { display = JSON.stringify(raw); } catch { display = String(raw); }
  return { ok: true, value: raw, display, decimal: null, exact: false, meta: {} };
}

function positiveIntOption(value, fallback, name, min = 1) {
  if (value === undefined || value === null) return fallback;
  if (!Number.isInteger(value) || value < min) {
    throw new SessionError('invalid_options', `${name} must be an integer >= ${min}`);
  }
  return value;
}

// ---------------------------------------------------------------------------
// SessionStore
// ---------------------------------------------------------------------------

/**
 * Mutable calculator session with undo/redo and optional autosave.
 *
 * Every mutating method pushes one undo step; `transaction(label, fn)`
 * groups several operations into a single step and rolls the state back if
 * `fn` throws. Read methods always return deep copies.
 */
export class SessionStore {
  constructor(options = {}) {
    if (options === null || typeof options !== 'object' || Array.isArray(options)) {
      throw new SessionError('invalid_options', 'Options must be an object');
    }
    this.historyLimit = positiveIntOption(options.historyLimit, 500, 'historyLimit', 1);
    this.answerLimit = positiveIntOption(options.answerLimit, 20, 'answerLimit', 1);
    this.undoLimit = positiveIntOption(options.undoLimit, 100, 'undoLimit', 0);
    this.maxFunctionDepth = positiveIntOption(options.maxFunctionDepth, 32, 'maxFunctionDepth', 1);
    this.maxParams = positiveIntOption(options.maxParams, 8, 'maxParams', 1);
    this._now = typeof options.now === 'function' ? options.now : () => Date.now();
    this._arithmetic = options.arithmetic ?? null;
    if (this._arithmetic !== null) {
      if (typeof this._arithmetic !== 'object' || typeof this._arithmetic.add !== 'function' || typeof this._arithmetic.sub !== 'function') {
        throw new SessionError('invalid_options', 'arithmetic must provide add(a, b) and sub(a, b) functions');
      }
    }
    this._storage = null;
    this.storageKey = typeof options.storageKey === 'string' && options.storageKey ? options.storageKey : 'formularly.calculator.session';
    this._undoStack = [];
    this._redoStack = [];
    this._txDepth = 0;
    this._listeners = new Set();
    this.lastSaveReport = null;
    this.lastLoadReport = null;

    if (options.serialized !== undefined) {
      const { state } = deserializeSession(options.serialized);
      this._state = state;
    } else if (options.state !== undefined) {
      const { state } = normalizeSessionState(options.state, { historyLimit: this.historyLimit, answerLimit: this.answerLimit, maxParams: this.maxParams });
      this._state = state;
    } else {
      this._state = emptySessionState();
    }
    if (options.storage !== undefined && options.storage !== null) {
      if (typeof options.storage.getItem !== 'function' || typeof options.storage.setItem !== 'function') {
        throw new SessionError('storage_unavailable', 'Storage must provide getItem and setItem');
      }
      this._storage = options.storage;
      if (options.restore === true) this.loadFromStorage();
    }
  }

  // -- snapshots ------------------------------------------------------------

  getState() {
    return canonicalState(this._state);
  }

  toJSON() {
    return this.getState();
  }

  serialize() {
    return JSON.stringify(this.getState());
  }

  _snapshot() {
    return canonicalState(this._state);
  }

  _pushUndo(label, snapshot) {
    if (this.undoLimit <= 0) return;
    this._undoStack.push({ label, state: snapshot });
    if (this._undoStack.length > this.undoLimit) {
      this._undoStack.splice(0, this._undoStack.length - this.undoLimit);
    }
    this._redoStack = [];
  }

  _afterChange(type, label) {
    this._autosave();
    this._notify(type, label);
  }

  _autosave() {
    if (this._storage) this.saveToStorage();
  }

  _notify(type, label) {
    const event = { type, label, session: this, save: this.lastSaveReport };
    for (const listener of this._listeners) {
      try { listener(event); } catch { /* listeners must never break state changes */ }
    }
  }

  _mutate(label, fn) {
    if (this._txDepth > 0) return fn();
    const before = this._snapshot();
    let result;
    try {
      result = fn();
    } catch (err) {
      this._state = before;
      throw err;
    }
    this._pushUndo(label, before);
    this._afterChange('change', label);
    return result;
  }

  /**
   * Run `fn` as one undoable step. Nested transactions join the outer one.
   * Throwing inside `fn` restores the state from before the transaction.
   */
  transaction(label, fn) {
    if (typeof fn !== 'function') throw new SessionError('invalid_options', 'transaction requires a function');
    if (this._txDepth > 0) {
      this._txDepth += 1;
      try { return fn(); } finally { this._txDepth -= 1; }
    }
    const before = this._snapshot();
    this._txDepth = 1;
    let result;
    try {
      result = fn();
    } catch (err) {
      this._txDepth = 0;
      this._state = before;
      throw err;
    }
    this._txDepth = 0;
    const after = this._snapshot();
    if (JSON.stringify(before) !== JSON.stringify(after)) {
      this._pushUndo(label, before);
      this._afterChange('change', label);
    }
    return result;
  }

  // -- undo / redo ----------------------------------------------------------

  canUndo() { return this._undoStack.length > 0; }
  canRedo() { return this._redoStack.length > 0; }
  undoLabel() { return this._undoStack.length ? this._undoStack[this._undoStack.length - 1].label : null; }
  redoLabel() { return this._redoStack.length ? this._redoStack[this._redoStack.length - 1].label : null; }

  undo() {
    if (!this._undoStack.length) return { ok: false, label: null };
    const entry = this._undoStack.pop();
    this._redoStack.push({ label: entry.label, state: this._snapshot() });
    this._state = entry.state;
    this._afterChange('undo', entry.label);
    return { ok: true, label: entry.label };
  }

  redo() {
    if (!this._redoStack.length) return { ok: false, label: null };
    const entry = this._redoStack.pop();
    if (this.undoLimit > 0) {
      this._undoStack.push({ label: entry.label, state: this._snapshot() });
      if (this._undoStack.length > this.undoLimit) {
        this._undoStack.splice(0, this._undoStack.length - this.undoLimit);
      }
    }
    this._state = entry.state;
    this._afterChange('redo', entry.label);
    return { ok: true, label: entry.label };
  }

  clearUndoHistory() {
    this._undoStack = [];
    this._redoStack = [];
  }

  // -- history tape ---------------------------------------------------------

  addHistory(entry, options = {}) {
    if (!isPlainObject(entry)) throw new SessionError('invalid_history_entry', 'History entry must be an object');
    const input = typeof entry.input === 'string' ? entry.input.trim() : '';
    if (!input) throw new SessionError('invalid_history_entry', 'History input must be a non-empty string');
    let result = entry.result;
    if (typeof result === 'number' && Number.isFinite(result)) result = String(result);
    if (typeof result === 'boolean') result = String(result);
    if (typeof result !== 'string') throw new SessionError('invalid_history_entry', 'History result must be a string or number');
    let decimal = entry.decimal;
    if (typeof decimal === 'number' && Number.isFinite(decimal)) decimal = String(decimal);
    if (decimal !== undefined && decimal !== null && typeof decimal !== 'string') {
      throw new SessionError('invalid_history_entry', 'History decimal must be a string or null');
    }
    const kind = entry.kind === undefined ? 'calculation' : entry.kind;
    if (!HISTORY_KINDS.includes(kind)) {
      throw new SessionError('invalid_history_entry', `Unknown history kind '${String(kind)}'`);
    }
    const exact = entry.exact === true;
    let tags = [];
    if (entry.tags !== undefined) {
      if (!Array.isArray(entry.tags) || entry.tags.some((t) => typeof t !== 'string')) {
        throw new SessionError('invalid_history_entry', 'History tags must be an array of strings');
      }
      tags = [...entry.tags];
    }
    let meta = {};
    if (entry.meta !== undefined) {
      if (!isPlainObject(entry.meta)) throw new SessionError('invalid_history_entry', 'History meta must be an object');
      meta = cloneJson(entry.meta);
    }
    const time = entry.time !== undefined && entry.time !== null ? entry.time : (options.time !== undefined && options.time !== null ? options.time : this._now());
    if (typeof time !== 'number' || !Number.isFinite(time)) {
      throw new SessionError('invalid_history_entry', 'History time must be a finite number');
    }
    const recordAns = options.recordAns !== undefined ? options.recordAns === true : kind !== 'function';
    return this._mutate('history:add', () => {
      const seq = this._state.nextSeq;
      this._state.nextSeq = seq + 1;
      const id = `h${seq}`;
      const item = { id, seq, input, result, decimal: decimal ?? null, exact, kind, time, tags, meta };
      this._state.history.push(item);
      if (this._state.history.length > this.historyLimit) {
        this._state.history.splice(0, this._state.history.length - this.historyLimit);
      }
      if (recordAns) {
        this._state.answers.unshift({ value: result, decimal: decimal ?? null, exact, entryId: id, seq, time });
        if (this._state.answers.length > this.answerLimit) this._state.answers.length = this.answerLimit;
      }
      return cloneJson(item);
    });
  }

  /** Return history entries (newest first by default). */
  getHistory(options = {}) {
    let list = this._state.history.slice();
    if (options.kind) list = list.filter((e) => e.kind === options.kind);
    if ((options.order || 'desc') === 'asc') {
      // already chronological
    } else {
      list.reverse();
    }
    if (Number.isInteger(options.limit) && options.limit >= 0) list = list.slice(0, options.limit);
    return list.map(cloneJson);
  }

  getHistoryEntry(id) {
    const found = this._state.history.find((e) => e.id === id);
    return found ? cloneJson(found) : null;
  }

  searchHistory(query, options = {}) {
    const q = String(query ?? '').trim().toLowerCase();
    if (Number.isInteger(options.limit) && options.limit <= 0) return [];
    const list = [];
    for (let i = this._state.history.length - 1; i >= 0; i--) {
      const entry = this._state.history[i];
      if (options.kind && entry.kind !== options.kind) continue;
      if (q) {
        const haystack = [
          entry.input,
          entry.result,
          entry.decimal ?? '',
          entry.kind,
          ...entry.tags,
          JSON.stringify(entry.meta ?? {}),
        ].join('\n').toLowerCase();
        if (!haystack.includes(q)) continue;
      }
      list.push(cloneJson(entry));
      if (Number.isInteger(options.limit) && options.limit >= 0 && list.length >= options.limit) break;
    }
    if ((options.order || 'desc') === 'asc') list.reverse();
    return list;
  }

  /** Text of a history entry for reuse in the editor or entry line. */
  reuseHistory(id, part = 'input') {
    const entry = this.getHistoryEntry(id);
    if (!entry) throw new SessionError('history_not_found', `No history entry with id '${String(id)}'`);
    if (!['input', 'result', 'decimal', 'equation'].includes(part)) {
      throw new SessionError('invalid_history_part', `Unknown history part '${String(part)}'`);
    }
    if (part === 'input') return entry.input;
    if (part === 'result') return entry.result;
    if (part === 'decimal') return entry.decimal;
    if (entry.kind === 'equation') return `${entry.input} -> ${entry.result}`;
    if (entry.kind === 'function' || entry.kind === 'assignment') return entry.input;
    return `${entry.input} = ${entry.result}`;
  }

  deleteHistory(id) {
    const index = this._state.history.findIndex((e) => e.id === id);
    if (index < 0) return false;
    this._mutate('history:delete', () => {
      this._state.history.splice(index, 1);
    });
    return true;
  }

  clearHistory(options = {}) {
    const count = this._state.history.length;
    const keepAnswers = options.keepAnswers === true;
    const hasAnswers = this._state.answers.length > 0;
    if (count === 0 && (keepAnswers || !hasAnswers)) return 0;
    this._mutate('history:clear', () => {
      this._state.history = [];
      if (!keepAnswers) this._state.answers = [];
    });
    return count;
  }

  // -- answers --------------------------------------------------------------

  getAns(index = 1) {
    if (!Number.isInteger(index) || index < 1) return null;
    const answer = this._state.answers[index - 1];
    return answer ? answer.value : null;
  }

  getAnswer(index = 1) {
    if (!Number.isInteger(index) || index < 1) return null;
    const answer = this._state.answers[index - 1];
    return answer ? cloneJson(answer) : null;
  }

  getAnswers() {
    return this._state.answers.map(cloneJson);
  }

  /**
   * Resolve an answer token: `Ans`, `Ans(n)`, `AnsN` (1-based, newest
   * first) and `PrevAns`, `PrevAns(n)` (n-th previous answer, so
   * `PrevAns` == `Ans(2)`). Returns the value string or null.
   */
  resolveAnswerToken(token) {
    if (typeof token !== 'string') return null;
    const t = token.trim();
    let m = /^ans\((\d+)\)$/i.exec(t);
    if (m) return this.getAns(parseInt(m[1], 10));
    if (/^ans$/i.test(t)) return this.getAns(1);
    m = /^ans(\d+)$/i.exec(t);
    if (m) return this.getAns(parseInt(m[1], 10));
    m = /^prevans\((\d+)\)$/i.exec(t);
    if (m) return this.getAns(parseInt(m[1], 10) + 1);
    if (/^prevans$/i.test(t)) return this.getAns(2);
    return null;
  }

  // -- variables ------------------------------------------------------------

  _assertVariableName(name) {
    if (typeof name !== 'string' || !isValidVariableName(name)) {
      if (typeof name === 'string' && isReservedName(name)) {
        throw new SessionError('reserved_name', `'${name}' is a reserved name and cannot be used as a variable`);
      }
      throw new SessionError('invalid_variable_name', `'${String(name)}' is not a valid variable name`);
    }
  }

  setVariable(name, value, opts = {}) {
    this._assertVariableName(name);
    if (hasOwn(this._state.functions, name)) {
      throw new SessionError('name_conflict', `'${name}' is already defined as a function`);
    }
    const cloned = cloneJson(value);
    const time = opts.time !== undefined && opts.time !== null ? opts.time : this._now();
    if (typeof time !== 'number' || !Number.isFinite(time)) {
      throw new SessionError('invalid_value', 'Variable timestamp must be a finite number');
    }
    const source = typeof opts.source === 'string' ? opts.source : null;
    return this._mutate('variable:set', () => {
      this._state.variables[name] = { value: cloned, updatedAt: time, source };
      return { name, value: cloneJson(cloned), updatedAt: time, source };
    });
  }

  getVariable(name) {
    if (typeof name !== 'string' || !hasOwn(this._state.variables, name)) return undefined;
    return cloneJson(this._state.variables[name].value);
  }

  hasVariable(name) {
    return typeof name === 'string' && hasOwn(this._state.variables, name);
  }

  getVariableEntry(name) {
    if (typeof name !== 'string' || !hasOwn(this._state.variables, name)) return null;
    const entry = this._state.variables[name];
    return { name, value: cloneJson(entry.value), updatedAt: entry.updatedAt ?? null, source: entry.source ?? null };
  }

  getVariables() {
    const out = {};
    for (const name of Object.keys(this._state.variables).sort()) {
      out[name] = cloneJson(this._state.variables[name].value);
    }
    return out;
  }

  getVariableEntries() {
    return Object.keys(this._state.variables).sort().map((name) => this.getVariableEntry(name));
  }

  deleteVariable(name) {
    if (typeof name !== 'string' || !hasOwn(this._state.variables, name)) return false;
    this._mutate('variable:delete', () => {
      delete this._state.variables[name];
    });
    return true;
  }

  clearVariables() {
    const count = Object.keys(this._state.variables).length;
    if (count === 0) return 0;
    this._mutate('variable:clear', () => {
      this._state.variables = {};
    });
    return count;
  }

  // -- user functions -------------------------------------------------------

  _validateFunctionDefinition(name, params, body) {
    if (typeof name !== 'string' || !isValidFunctionName(name)) {
      if (typeof name === 'string' && isReservedName(name)) {
        throw new SessionError('reserved_name', `'${name}' is a reserved name and cannot be defined`);
      }
      throw new SessionError('invalid_name', `'${String(name)}' is not a valid function name`);
    }
    if (hasOwn(this._state.variables, name)) {
      throw new SessionError('name_conflict', `'${name}' is already defined as a variable`);
    }
    if (!Array.isArray(params)) throw new SessionError('invalid_parameters', 'Function parameters must be an array of names');
    if (params.length < 1 || params.length > this.maxParams) {
      throw new SessionError('invalid_parameters', `Function '${name}' needs between 1 and ${this.maxParams} parameters`);
    }
    const seen = new Set();
    const clean = [];
    for (const p of params) {
      if (typeof p !== 'string' || !isValidIdentifier(p)) {
        throw new SessionError('invalid_parameters', `'${String(p)}' is not a valid parameter name`);
      }
      if (isReservedName(p)) {
        throw new SessionError('invalid_parameters', `'${p}' is a reserved name and cannot be a parameter`);
      }
      if (seen.has(p)) throw new SessionError('invalid_parameters', `Duplicate parameter '${p}'`);
      if (p === name) {
        throw new SessionError('invalid_parameters', `Parameter '${p}' cannot have the function's own name`);
      }
      seen.add(p);
      clean.push(p);
    }
    if (typeof body !== 'string' || !body.trim()) {
      throw new SessionError('invalid_body', 'Function body must be a non-empty expression');
    }
    return { name, params: clean, body: body.trim() };
  }

  defineFunction(name, params, body, opts = {}) {
    const clean = this._validateFunctionDefinition(name, params, body);
    const time = opts.time !== undefined && opts.time !== null ? opts.time : this._now();
    if (typeof time !== 'number' || !Number.isFinite(time)) {
      throw new SessionError('invalid_value', 'Function timestamp must be a finite number');
    }
    const source = typeof opts.source === 'string'
      ? opts.source
      : `${clean.name}(${clean.params.join(', ')}) = ${clean.body}`;
    const candidate = {};
    for (const existing of Object.keys(this._state.functions)) {
      candidate[existing] = this._state.functions[existing];
    }
    candidate[clean.name] = { params: clean.params, body: clean.body };
    const cycle = findCycleFrom(candidate, clean.name);
    if (cycle) {
      throw new SessionError('recursive_function', `Function '${clean.name}' is recursive (${cycle.join(' -> ')})`, { cycle });
    }
    if (opts.validateBody !== undefined && opts.validateBody !== null) {
      if (typeof opts.validateBody !== 'function') {
        throw new SessionError('invalid_options', 'validateBody must be a function');
      }
      let verdict;
      try {
        verdict = opts.validateBody(clean.body, [...clean.params]);
      } catch (err) {
        if (err instanceof SessionError) throw err;
        throw new SessionError('invalid_body', String(err && err.message ? err.message : err));
      }
      if (verdict === false) throw new SessionError('invalid_body', 'Function body is not a valid expression');
      if (verdict && typeof verdict === 'object' && verdict.ok === false) {
        const err = verdict.error && typeof verdict.error === 'object' ? verdict.error : {};
        const details = typeof err.position === 'number' ? { position: err.position } : undefined;
        throw new SessionError(
          typeof err.code === 'string' && err.code ? err.code : 'invalid_body',
          typeof err.message === 'string' && err.message ? err.message : 'Function body is not a valid expression',
          details,
        );
      }
    }
    return this._mutate('function:define', () => {
      this._state.functions[clean.name] = { params: [...clean.params], body: clean.body, updatedAt: time, source };
      return { name: clean.name, params: [...clean.params], body: clean.body, updatedAt: time, source };
    });
  }

  defineFunctionFromText(text, opts = {}) {
    const parsed = parseStatement(text);
    if (parsed.kind === 'error') throw new SessionError(parsed.code, parsed.message, { position: parsed.position });
    if (parsed.kind !== 'function') {
      throw new SessionError('not_a_function', 'Expected a function definition such as f(x) = x^2 + 1');
    }
    return this.defineFunction(parsed.name, parsed.params, parsed.expression, { source: parsed.source, ...opts });
  }

  getFunction(name) {
    if (typeof name !== 'string' || !hasOwn(this._state.functions, name)) return null;
    const f = this._state.functions[name];
    return { name, params: [...f.params], body: f.body, updatedAt: f.updatedAt ?? null, source: f.source ?? null };
  }

  hasFunction(name) {
    return typeof name === 'string' && hasOwn(this._state.functions, name);
  }

  getFunctions() {
    const out = {};
    for (const name of Object.keys(this._state.functions).sort()) out[name] = this.getFunction(name);
    return out;
  }

  getFunctionEntries() {
    return Object.keys(this._state.functions).sort().map((name) => this.getFunction(name));
  }

  deleteFunction(name) {
    if (typeof name !== 'string' || !hasOwn(this._state.functions, name)) return false;
    this._mutate('function:delete', () => {
      delete this._state.functions[name];
    });
    return true;
  }

  clearFunctions() {
    const count = Object.keys(this._state.functions).length;
    if (count === 0) return 0;
    this._mutate('function:clear', () => {
      this._state.functions = {};
    });
    return count;
  }

  /** Classify identifiers in a function body into params, user functions, built-ins and free variables. */
  getFunctionReferences(name) {
    const fn = this.getFunction(name);
    if (!fn) throw new SessionError('unknown_function', `Unknown function '${String(name)}'`);
    const { identifiers, calls } = extractIdentifiers(fn.body);
    const paramSet = new Set(fn.params);
    const local = [];
    const functions = [];
    const builtins = [];
    const variables = [];
    for (const id of identifiers) {
      if (paramSet.has(id)) local.push(id);
      else if (this.hasFunction(id)) functions.push(id);
      else if (isReservedName(id)) builtins.push(id);
      else variables.push(id);
    }
    return { name: fn.name, params: [...fn.params], identifiers, calls, local, functions, builtins, variables };
  }

  /** Names of user functions ordered so every dependency comes before its caller. */
  getFunctionOrder() {
    const functions = this.getFunctions();
    const result = [];
    const status = new Map();
    const visit = (name) => {
      const st = status.get(name) || 0;
      if (st === 2) return;
      if (st === 1) throw new SessionError('recursive_function', `Function '${name}' is recursive`);
      status.set(name, 1);
      const paramSet = new Set(functions[name].params);
      for (const id of extractIdentifiers(functions[name].body).identifiers) {
        if (hasOwn(functions, id) && !paramSet.has(id)) visit(id);
      }
      status.set(name, 2);
      result.push(name);
    };
    for (const name of Object.keys(functions).sort()) visit(name);
    return result;
  }

  /**
   * Evaluate a user function with already-evaluated arguments.
   * `evaluate(body, scope)` receives the body text and a scope:
   *   { name, params: {p: value}, variables, functions, depth,
   *     call(otherName, otherArgs) }
   * Throws SessionError for unknown functions, wrong arity and runaway
   * recursion; evaluator errors propagate unchanged.
   */
  callFunction(name, args, evaluate, options = {}) {
    if (typeof evaluate !== 'function') {
      throw new SessionError('invalid_evaluator', 'callFunction requires an evaluator function');
    }
    const fn = this.getFunction(name);
    if (!fn) throw new SessionError('unknown_function', `Unknown function '${String(name)}'`);
    if (!Array.isArray(args)) throw new SessionError('invalid_arguments', 'Function arguments must be an array');
    if (args.length !== fn.params.length) {
      throw new SessionError('arity_mismatch', `Function '${fn.name}' expects ${fn.params.length} argument(s), got ${args.length}`, { expected: fn.params.length, got: args.length });
    }
    const depth = options.depth === undefined ? 0 : options.depth;
    if (!Number.isInteger(depth) || depth < 0) {
      throw new SessionError('invalid_options', 'Call depth must be a non-negative integer');
    }
    if (depth >= this.maxFunctionDepth) {
      throw new SessionError('recursion_limit', `Function call depth exceeded ${this.maxFunctionDepth}`);
    }
    const paramScope = {};
    fn.params.forEach((p, i) => { paramScope[p] = args[i]; });
    const scope = {
      name: fn.name,
      params: paramScope,
      variables: this.getVariables(),
      functions: this.getFunctions(),
      depth,
      call: (nestedName, nestedArgs) => this.callFunction(nestedName, nestedArgs, evaluate, { depth: depth + 1 }),
    };
    return evaluate(fn.body, scope);
  }

  /** Hooks object for an expression evaluator or equation solver. */
  createHooks(evaluate) {
    if (typeof evaluate !== 'function') {
      throw new SessionError('invalid_evaluator', 'createHooks requires an evaluator function');
    }
    return {
      getVariable: (name) => this.getVariable(name),
      hasVariable: (name) => this.hasVariable(name),
      getVariables: () => this.getVariables(),
      getFunction: (name) => this.getFunction(name),
      hasFunction: (name) => this.hasFunction(name),
      getFunctions: () => this.getFunctions(),
      callFunction: (name, args) => this.callFunction(name, args, evaluate),
      getAns: (index = 1) => this.getAns(index),
      resolveAnswerToken: (token) => this.resolveAnswerToken(token),
      memoryRecall: () => this.memoryRecall(),
      getSetting: (key, fallback = null) => this.getSetting(key, fallback),
      getSettings: () => this.getSettings(),
    };
  }

  // -- memory register ------------------------------------------------------

  _normalizeMemoryInput(value) {
    if (this._arithmetic && typeof this._arithmetic.normalize === 'function') {
      const out = this._arithmetic.normalize(value);
      if (typeof out !== 'string' && typeof out !== 'number') {
        throw new SessionError('not_numeric', 'Custom arithmetic normalise must return a string or number');
      }
      return String(out);
    }
    return normalizeNumeric(value);
  }

  _memoryCombine(op, value) {
    const current = this._state.memory.value;
    let out;
    if (this._arithmetic) {
      out = this._arithmetic[op](current, value);
      if (typeof out !== 'string' && typeof out !== 'number') {
        throw new SessionError('not_numeric', 'Custom arithmetic must return a string or number');
      }
      out = String(out);
    } else {
      const operand = normalizeNumeric(value);
      out = op === 'add' ? addNumeric(current, operand) : subtractNumeric(current, operand);
    }
    return out;
  }

  memoryStore(value) {
    const stored = this._normalizeMemoryInput(value);
    const time = this._now();
    return this._mutate('memory:store', () => {
      this._state.memory = { value: stored, updatedAt: time };
      return stored;
    });
  }

  memoryAdd(value) {
    return this._mutate('memory:add', () => {
      const out = this._memoryCombine('add', value);
      this._state.memory = { value: out, updatedAt: this._now() };
      return out;
    });
  }

  memorySub(value) {
    return this._mutate('memory:sub', () => {
      const out = this._memoryCombine('sub', value);
      this._state.memory = { value: out, updatedAt: this._now() };
      return out;
    });
  }

  memoryRecall() {
    return this._state.memory.value;
  }

  memoryClear() {
    return this._mutate('memory:clear', () => {
      this._state.memory = { value: '0', updatedAt: this._now() };
      return '0';
    });
  }

  getMemory() {
    return { value: this._state.memory.value, updatedAt: this._state.memory.updatedAt ?? null };
  }

  // -- calculator settings --------------------------------------------------

  setSetting(key, value) {
    if (!isSettingKey(key)) {
      throw new SessionError('invalid_setting', `'${String(key)}' is not a valid setting key`);
    }
    const cloned = cloneJson(value);
    return this._mutate('setting:set', () => {
      this._state.settings[key] = cloned;
      return cloneJson(cloned);
    });
  }

  getSetting(key, fallback = null) {
    if (typeof key !== 'string' || !hasOwn(this._state.settings, key)) return fallback;
    return cloneJson(this._state.settings[key]);
  }

  getSettings() {
    const out = {};
    for (const key of Object.keys(this._state.settings).sort()) out[key] = cloneJson(this._state.settings[key]);
    return out;
  }

  deleteSetting(key) {
    if (typeof key !== 'string' || !hasOwn(this._state.settings, key)) return false;
    this._mutate('setting:delete', () => {
      delete this._state.settings[key];
    });
    return true;
  }

  clearSettings() {
    const count = Object.keys(this._state.settings).length;
    if (count === 0) return 0;
    this._mutate('setting:clear', () => {
      this._state.settings = {};
    });
    return count;
  }

  // -- statements -----------------------------------------------------------

  /**
   * Parse and run one input line. Assignments and function definitions are
   * stored; calculations, assignments and equations are appended to the
   * history tape (equations need a `solveEquation` callback). Never throws:
   * failures return `{ ok: false, kind, error: { code, message, ... } }`.
   */
  runStatement(text, options = {}) {
    const opts = options !== null && typeof options === 'object' ? options : {};
    const parsed = parseStatement(text);
    if (parsed.kind === 'error') {
      return { ok: false, kind: 'error', error: { code: parsed.code, message: parsed.message, position: parsed.position } };
    }
    const evaluate = opts.evaluate;
    const time = opts.time !== undefined && opts.time !== null ? opts.time : this._now();
    try {
      if (parsed.kind === 'function') {
        return this.transaction('statement:function', () => {
          const fn = this.defineFunction(parsed.name, parsed.params, parsed.expression, {
            source: parsed.source, time, validateBody: opts.validateBody,
          });
          const display = `${fn.name}(${fn.params.join(', ')}) = ${fn.body}`;
          const hist = this.addHistory({
            input: parsed.source,
            result: display,
            kind: 'function',
            exact: false,
            time,
            meta: { name: fn.name, params: [...fn.params] },
          }, { recordAns: false });
          return { ok: true, kind: 'function', name: fn.name, params: [...fn.params], body: fn.body, function: fn, entry: hist };
        });
      }
      if (parsed.kind === 'assignment') {
        if (typeof evaluate !== 'function') {
          return { ok: false, kind: 'assignment', error: { code: 'no_evaluator', message: 'An evaluator is required to evaluate assignments' } };
        }
        let raw;
        try {
          raw = evaluate(parsed.expression, this.createHooks(evaluate));
        } catch (err) {
          return { ok: false, kind: 'assignment', error: sessionErrorPayload(err) };
        }
        const norm = normalizeEvaluationResult(raw);
        if (!norm.ok) return { ok: false, kind: 'assignment', error: norm.error };
        return this.transaction('statement:assignment', () => {
          const variable = this.setVariable(parsed.name, norm.value, { source: parsed.source, time });
          const hist = this.addHistory({
            input: parsed.source,
            result: norm.display,
            decimal: norm.decimal,
            exact: norm.exact,
            kind: 'assignment',
            time,
            meta: { ...norm.meta, name: parsed.name },
          });
          return {
            ok: true, kind: 'assignment', name: parsed.name, value: variable.value,
            display: norm.display, decimal: norm.decimal, exact: norm.exact, entry: hist,
          };
        });
      }
      if (parsed.kind === 'equation') {
        if (typeof opts.solveEquation !== 'function') {
          return { ok: false, kind: 'equation', error: { code: 'equation_not_supported', message: 'Provide solveEquation to evaluate equations' } };
        }
        let raw;
        try {
          raw = opts.solveEquation({
            left: parsed.left,
            right: parsed.right,
            source: parsed.source,
            hooks: typeof evaluate === 'function' ? this.createHooks(evaluate) : null,
          });
        } catch (err) {
          return { ok: false, kind: 'equation', error: sessionErrorPayload(err) };
        }
        const norm = normalizeEvaluationResult(raw);
        if (!norm.ok) return { ok: false, kind: 'equation', error: norm.error };
        return this.transaction('statement:equation', () => {
          const hist = this.addHistory({
            input: parsed.source,
            result: norm.display,
            decimal: norm.decimal,
            exact: norm.exact,
            kind: 'equation',
            time,
            meta: { ...norm.meta, left: parsed.left, right: parsed.right },
          });
          return {
            ok: true, kind: 'equation', left: parsed.left, right: parsed.right,
            result: norm.value, display: norm.display, decimal: norm.decimal, exact: norm.exact, entry: hist,
          };
        });
      }
      if (typeof evaluate !== 'function') {
        return { ok: false, kind: 'calculation', error: { code: 'no_evaluator', message: 'An evaluator is required to evaluate expressions' } };
      }
      let raw;
      try {
        raw = evaluate(parsed.expression, this.createHooks(evaluate));
      } catch (err) {
        return { ok: false, kind: 'calculation', error: sessionErrorPayload(err) };
      }
      const norm = normalizeEvaluationResult(raw);
      if (!norm.ok) return { ok: false, kind: 'calculation', error: norm.error };
      return this.transaction('statement:calculation', () => {
        const hist = this.addHistory({
          input: parsed.source,
          result: norm.display,
          decimal: norm.decimal,
          exact: norm.exact,
          kind: 'calculation',
          time,
          meta: norm.meta,
        });
        return {
          ok: true, kind: 'calculation', result: norm.value,
          display: norm.display, decimal: norm.decimal, exact: norm.exact, entry: hist,
        };
      });
    } catch (err) {
      return { ok: false, kind: parsed.kind, error: sessionErrorPayload(err) };
    }
  }

  // -- persistence ----------------------------------------------------------

  subscribe(listener) {
    if (typeof listener !== 'function') throw new SessionError('invalid_options', 'Listener must be a function');
    this._listeners.add(listener);
    return () => this._listeners.delete(listener);
  }

  attachStorage(storage, key = this.storageKey) {
    if (!storage || typeof storage.getItem !== 'function' || typeof storage.setItem !== 'function') {
      throw new SessionError('storage_unavailable', 'Storage must provide getItem and setItem');
    }
    this._storage = storage;
    if (typeof key === 'string' && key) this.storageKey = key;
    return this;
  }

  detachStorage() {
    this._storage = null;
  }

  saveToStorage(storage = this._storage, key = this.storageKey) {
    if (!storage || typeof storage.setItem !== 'function') {
      const report = { ok: false, error: { code: 'storage_unavailable', message: 'No storage is attached' } };
      this.lastSaveReport = report;
      return report;
    }
    let payload;
    try {
      payload = this.serialize();
    } catch (err) {
      const report = { ok: false, error: { code: 'serialize_error', message: String(err && err.message ? err.message : err) } };
      this.lastSaveReport = report;
      return report;
    }
    try {
      storage.setItem(key, payload);
      const report = { ok: true };
      this.lastSaveReport = report;
      return report;
    } catch (err) {
      const message = String(err && err.message ? err.message : err);
      const code = /quota|exceeded|full/i.test(message) ? 'quota_exceeded' : 'storage_error';
      const report = { ok: false, error: { code, message } };
      this.lastSaveReport = report;
      return report;
    }
  }

  /**
   * Replace the session with saved JSON. Does not throw on corrupt data:
   * returns `{ ok, restored, warnings?, error? }` and leaves the current
   * state untouched when loading fails.
   */
  loadFromStorage(storage = this._storage, key = this.storageKey) {
    if (!storage || typeof storage.getItem !== 'function') {
      const report = { ok: false, restored: false, error: { code: 'storage_unavailable', message: 'No storage is attached' } };
      this.lastLoadReport = report;
      return report;
    }
    let raw;
    try {
      raw = storage.getItem(key);
    } catch (err) {
      const report = { ok: false, restored: false, error: { code: 'storage_error', message: String(err && err.message ? err.message : err) } };
      this.lastLoadReport = report;
      return report;
    }
    if (raw === null || raw === undefined || raw === '') {
      const report = { ok: true, restored: false, warnings: [] };
      this.lastLoadReport = report;
      return report;
    }
    let parsed;
    try {
      parsed = deserializeSession(typeof raw === 'string' ? raw : JSON.stringify(raw));
    } catch (err) {
      const code = err instanceof SessionError && err.code !== 'invalid_json' ? err.code : 'corrupt_storage';
      const report = { ok: false, restored: false, error: { code, message: String(err && err.message ? err.message : err) } };
      this.lastLoadReport = report;
      return report;
    }
    this._state = parsed.state;
    this._undoStack = [];
    this._redoStack = [];
    const report = { ok: true, restored: true, warnings: parsed.warnings };
    this.lastLoadReport = report;
    this._notify('load', 'storage');
    return report;
  }

  clearStorage(storage = this._storage, key = this.storageKey) {
    if (!storage) {
      const report = { ok: false, error: { code: 'storage_unavailable', message: 'No storage is attached' } };
      return report;
    }
    try {
      if (typeof storage.removeItem === 'function') storage.removeItem(key);
      else if (typeof storage.setItem === 'function') storage.setItem(key, '');
      else return { ok: false, error: { code: 'storage_unavailable', message: 'Storage must provide removeItem or setItem' } };
      return { ok: true };
    } catch (err) {
      return { ok: false, error: { code: 'storage_error', message: String(err && err.message ? err.message : err) } };
    }
  }

  restore(input) {
    const { state, warnings } = deserializeSession(input);
    this._state = state;
    this._undoStack = [];
    this._redoStack = [];
    this._afterChange('restore', 'session');
    return { ok: true, warnings };
  }

  /** Clear everything (still undoable). */
  reset() {
    this._mutate('session:reset', () => {
      this._state = emptySessionState();
    });
    return this.getState();
  }
}

/** Convenience factory: `createSession({ ... })` is equivalent to `new SessionStore({ ... })`. */
export function createSession(options = {}) {
  return new SessionStore(options);
}

/** In-memory storage adapter with the same getItem/setItem/removeItem shape as localStorage. */
export function createMemoryStorage(initial = {}) {
  const store = new Map(Object.entries(initial));
  return {
    getItem(key) { return store.has(key) ? store.get(key) : null; },
    setItem(key, value) { store.set(key, String(value)); },
    removeItem(key) { store.delete(key); },
    clear() { store.clear(); },
    key(index) { return Array.from(store.keys())[index] ?? null; },
    get length() { return store.size; },
  };
}
