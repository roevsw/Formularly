// Protocol example adapter for examples/smoke. It performs real calculations for
// the smoke expressions using only BigInt and Math, and reports every other
// request as unsupported_operation. It is intentionally small: a production
// adapter wraps the full calculator engine instead.

const B = (value) => BigInt(value);

function gcd(a, b) {
  a = a < 0n ? -a : a;
  b = b < 0n ? -b : b;
  while (b !== 0n) { const t = a % b; a = b; b = t; }
  return a;
}

function frac(n, d = 1n) {
  if (d === 0n) throw new RangeError('zero denominator');
  if (d < 0n) { n = -n; d = -d; }
  const g = gcd(n, d);
  return { n: n / g, d: d / g };
}

const add = (a, b) => frac(a.n * b.d + b.n * a.d, a.d * b.d);
const sub = (a, b) => frac(a.n * b.d - b.n * a.d, a.d * b.d);
const mul = (a, b) => frac(a.n * b.n, a.d * b.d);
const div = (a, b) => frac(a.n * b.d, a.d * b.n);
const neg = (a) => frac(-a.n, a.d);

function fracString(f) {
  return f.d === 1n ? f.n.toString() : `${f.n}/${f.d}`;
}

function fracDecimal(f) {
  let d = f.d;
  let twos = 0;
  let fives = 0;
  while (d % 2n === 0n) { d /= 2n; twos += 1; }
  while (d % 5n === 0n) { d /= 5n; fives += 1; }
  if (d !== 1n) return null;
  const k = Math.max(twos, fives);
  let scaled = f.n * (10n ** B(k)) / f.d;
  const negative = scaled < 0n;
  if (negative) scaled = -scaled;
  let digits = scaled.toString();
  if (k === 0) return `${negative ? '-' : ''}${digits}`;
  digits = digits.padStart(k + 1, '0');
  let out = `${digits.slice(0, -k)}.${digits.slice(-k)}`;
  out = out.replace(/(\.\d*?)0+$/, '$1').replace(/\.$/, '');
  return negative ? `-${out}` : out;
}

function parseFrac(text) {
  let s = String(text).trim().replace(/[\u2212\u2013]/g, '-');
  if (s.includes('/')) {
    const [a, b] = s.split('/');
    return frac(B(a), B(b));
  }
  const m = /^([+-]?)(\d+)(?:\.(\d+))?$/.exec(s);
  if (!m) throw new SyntaxError(`bad number ${text}`);
  const sign = m[1] === '-' ? -1n : 1n;
  const whole = m[2];
  const decimals = m[3] ?? '';
  return frac(sign * B(whole + decimals), 10n ** B(decimals.length));
}

function normalize(text) {
  return String(text)
    .replace(/[\u2212\u2013\u2014]/g, '-')
    .replace(/[\u00d7\u00b7\u2219\u22c5]/g, '*')
    .replace(/\u00f7/g, '/')
    .replace(/\s+/g, '');
}

function formatComplex(re, im) {
  if (im === 0n) return re.toString();
  let imText;
  if (im === 1n) imText = 'i';
  else if (im === -1n) imText = '-i';
  else imText = `${im}i`;
  if (re === 0n) return imText;
  return im > 0n ? `${re}+${imText}` : `${re}${imText}`;
}

function escapeRegex(text) {
  return text.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

// Small numeric expression evaluator for smoke session statements.
function evalNumeric(expression, env) {
  const src = normalize(expression);
  let index = 0;
  const peek = () => src[index];
  function parseAdd() {
    let value = parseMul();
    while (peek() === '+' || peek() === '-') {
      const op = src[index++];
      const rhs = parseMul();
      value = op === '+' ? value + rhs : value - rhs;
    }
    return value;
  }
  function parseMul() {
    let value = parsePow();
    while (peek() === '*' || peek() === '/') {
      const op = src[index++];
      const rhs = parsePow();
      value = op === '*' ? value * rhs : value / rhs;
    }
    return value;
  }
  function parsePow() {
    const base = parseUnary();
    if (peek() === '^') { index += 1; return base ** parsePow(); }
    return base;
  }
  function parseUnary() {
    if (peek() === '-') { index += 1; return -parseUnary(); }
    if (peek() === '+') { index += 1; return parseUnary(); }
    return parsePrimary();
  }
  function parsePrimary() {
    if (peek() === '(') {
      index += 1;
      const value = parseAdd();
      if (src[index] !== ')') throw new SyntaxError('missing )');
      index += 1;
      return value;
    }
    const num = /^\d+(?:\.\d+)?/.exec(src.slice(index));
    if (num) { index += num[0].length; return Number(num[0]); }
    const id = /^[A-Za-z_]\w*/.exec(src.slice(index));
    if (id) {
      index += id[0].length;
      if (!(id[0] in env)) throw new SyntaxError(`unknown variable ${id[0]}`);
      return env[id[0]];
    }
    throw new SyntaxError(`unexpected character at ${index}`);
  }
  const value = parseAdd();
  if (index !== src.length) throw new SyntaxError(`unexpected input at ${index}`);
  return value;
}

function numberResult(value, exactText = null, decimalText = null) {
  const result = { kind: 'number', value: String(value) };
  if (exactText !== null) result.exact = exactText;
  if (decimalText !== null) result.decimal = decimalText;
  return { ok: true, result };
}

function handleEvaluate(request) {
  const input = normalize(request.input);
  const options = request.options ?? {};
  const bad = /([+\-*/^])([*/^])/.exec(input);
  if (bad) return { ok: false, error: { code: 'syntax_error', message: `Unexpected '${bad[2]}'`, position: bad.index + 1 } };
  if (/[+\-*/^]$/.test(input)) return { ok: false, error: { code: 'syntax_error', message: 'Missing operand', position: input.length } };
  let depth = 0;
  for (let i = 0; i < input.length; i += 1) {
    if (input[i] === '(') depth += 1;
    if (input[i] === ')') { depth -= 1; if (depth < 0) return { ok: false, error: { code: 'syntax_error', message: 'Unexpected )', position: i } }; }
  }
  if (depth > 0) return { ok: false, error: { code: 'syntax_error', message: 'Unclosed (', position: input.lastIndexOf('(') } };

  let m = /^(\d+)!$/.exec(input);
  if (m) {
    let value = 1n;
    for (let k = 2n; k <= B(m[1]); k += 1n) value *= k;
    return numberResult(value.toString(), value.toString());
  }

  m = /^([+-]?\d+(?:\/\d+)?)\+([+-]?\d+(?:\/\d+)?)$/.exec(input);
  if (m && input.includes('/')) {
    const sum = add(parseFrac(m[1]), parseFrac(m[2]));
    const dec = fracDecimal(sum);
    return numberResult(fracString(sum), fracString(sum), dec);
  }

  m = /^([+-]?\d+\.\d+)\+([+-]?\d+\.\d+)$/.exec(input);
  if (m) {
    const sum = add(parseFrac(m[1]), parseFrac(m[2]));
    const dec = fracDecimal(sum);
    return numberResult(dec, fracString(sum), dec);
  }

  const angleMode = options.angleMode ?? 'rad';
  m = /^sin\((-?\d+)\)\^2\+cos\((-?\d+)\)\^2$/.exec(input);
  if (m) {
    const angle = Number(m[1]);
    const rad = angleMode === 'deg' ? (angle * Math.PI) / 180 : angleMode === 'grad' ? (angle * Math.PI) / 200 : angle;
    const value = Math.sin(rad) ** 2 + Math.cos(rad) ** 2;
    return numberResult(value);
  }
  m = /^(sin|cos)\((-?\d+)\)$/.exec(input);
  if (m) {
    const fn = m[1];
    const angle = Number(m[2]);
    if (angleMode === 'deg') {
      const reduced = ((angle % 360) + 360) % 360;
      const table = fn === 'sin'
        ? { 0: 0, 30: 0.5, 90: 1, 150: 0.5, 180: 0, 210: -0.5, 270: -1, 330: -0.5 }
        : { 0: 1, 60: 0.5, 90: 0, 120: -0.5, 180: -1, 240: -0.5, 270: 0, 300: 0.5 };
      if (reduced in table) {
        const value = table[reduced];
        const exact = value === 0.5 ? '1/2' : value === -0.5 ? '-1/2' : String(value);
        return numberResult(String(value), exact, String(value));
      }
    }
    const rad = angleMode === 'deg' ? (angle * Math.PI) / 180 : angleMode === 'grad' ? (angle * Math.PI) / 200 : angle;
    const value = fn === 'sin' ? Math.sin(rad) : Math.cos(rad);
    return numberResult(value);
  }

  m = /^\((\d+)\+(\d+)i\)\*\((\d+)([+-])(\d*)i\)$/.exec(input);
  if (m) {
    const a = B(m[1]);
    const b = B(m[2]);
    const c = B(m[3]);
    const d = m[4] === '-' ? -B(m[5] || '1') : B(m[5] || '1');
    return { ok: true, result: { kind: 'complex', exact: formatComplex(a * c - b * d, a * d + b * c) } };
  }
  m = /^sqrt\(-(\d+)\)$/.exec(input);
  if (m && options.complex) {
    const n = Number(m[1]);
    const root = Math.round(Math.sqrt(n));
    if (root * root === n) return { ok: true, result: { kind: 'complex', exact: formatComplex(0n, B(root)) } };
  }

  if (options.format === 'scientific') {
    const raw = evalNumeric(input, {});
    const precision = options.precision ?? 12;
    if (raw === 0) return numberResult('0e0', '0', '0e0');
    let exponent = Math.floor(Math.log10(Math.abs(raw)));
    const factor = 10 ** (exponent - precision + 1);
    const rounded = Math.round(raw / factor) * factor;
    if (rounded !== 0) exponent = Math.floor(Math.log10(Math.abs(rounded)));
    const mantissa = rounded / 10 ** exponent;
    const text = `${mantissa.toFixed(Math.max(0, precision - 1))}e${exponent}`;
    return numberResult(text, String(rounded), text);
  }

  try {
    const value = evalNumeric(input, {});
    if (!Number.isFinite(value)) return { ok: false, error: { code: 'domain_error', message: 'Result is not finite' } };
    const text = Number.isInteger(value) ? String(value) : String(value);
    return numberResult(text, text, text);
  } catch (err) {
    return { ok: false, error: { code: 'syntax_error', message: err.message, position: 0 } };
  }
}

function handleSolve(request) {
  const input = normalize(request.input);
  const m = /^x\^2-(\d+)x\+(\d+)=0$/.exec(input);
  if (!m) return { ok: false, error: { code: 'unsupported_operation', message: 'smoke adapter only solves monic quadratics' } };
  const b = Number(m[1]);
  const c = Number(m[2]);
  const disc = b * b - 4 * c;
  if (disc < 0) return { ok: false, error: { code: 'no_solution', message: 'No real roots' } };
  const root = Math.round(Math.sqrt(disc));
  if (root * root !== disc) return { ok: false, error: { code: 'unsupported_operation', message: 'irrational roots are not handled by the smoke adapter' } };
  const r1 = (b + root) / 2;
  const r2 = (b - root) / 2;
  return {
    ok: true,
    result: { kind: 'solutions', solutions: [{ x: String(r1) }, { x: String(r2) }] },
    steps: ['Factor the quadratic', `x = ${r1} or x = ${r2}`],
  };
}

function handleDifferentiate(request) {
  const input = normalize(request.input);
  if (input === 'x*sin(x)') return { ok: true, result: { kind: 'expression', value: 'sin(x) + x*cos(x)' } };
  let m = /^x\^(\d+)$/.exec(input);
  if (m) {
    const n = Number(m[1]);
    return { ok: true, result: { kind: 'expression', value: n === 1 ? '1' : `${n}x^${n - 1}` } };
  }
  if (input === 'sin(x)') return { ok: true, result: { kind: 'expression', value: 'cos(x)' } };
  return { ok: false, error: { code: 'unsupported_operation', message: 'smoke adapter only differentiates a few forms' } };
}

function handleIntegrate(request) {
  const input = normalize(request.input);
  const options = request.options ?? {};
  const m = /^x\^(\d+)$/.exec(input);
  if (!m) return { ok: false, error: { code: 'unsupported_operation', message: 'smoke adapter only integrates powers' } };
  const n = Number(m[1]);
  const lo = parseFrac(options.lower ?? '0');
  const hi = parseFrac(options.upper ?? '1');
  const power = (f, k) => frac(f.n ** B(k), f.d ** B(k));
  const value = div(sub(power(hi, n + 1), power(lo, n + 1)), frac(B(n + 1)));
  return numberResult(fracString(value), fracString(value), fracDecimal(value) ?? String(Number(value.n) / Number(value.d)));
}

function handleStat(request) {
  const options = request.options ?? {};
  if (options.operation !== 'mean' || !Array.isArray(options.data) || options.data.length === 0) {
    return { ok: false, error: { code: 'unsupported_operation', message: 'smoke adapter only computes the mean' } };
  }
  const sum = options.data.reduce((acc, value) => acc + value, 0);
  return numberResult(String(sum / options.data.length));
}

function handleMatrix(request) {
  const options = request.options ?? {};
  if (options.operation !== 'det') return { ok: false, error: { code: 'unsupported_operation', message: 'smoke adapter only computes determinants' } };
  const a = options.a ?? [];
  if (a.length === 2 && a[0].length === 2) {
    const det = B(a[0][0]) * B(a[1][1]) - B(a[0][1]) * B(a[1][0]);
    return numberResult(det.toString(), det.toString());
  }
  return { ok: false, error: { code: 'unsupported_operation', message: 'smoke adapter only handles 2x2 matrices' } };
}

function handleSession(request) {
  const statements = request.options?.statements ?? [];
  const env = {};
  const values = [];
  for (const statement of statements) {
    const m = /^([A-Za-z_]\w*)=(.+)$/.exec(normalize(statement));
    if (m) {
      const value = evalNumeric(m[2], env);
      env[m[1]] = value;
      values.push(String(value));
    } else {
      values.push(String(evalNumeric(statement, env)));
    }
  }
  return { ok: true, result: { kind: 'list', value: values } };
}

function handleConvertBase(request) {
  const options = request.options ?? {};
  const from = options.from ?? 'auto';
  const to = options.to ?? 'dec';
  let text = String(request.input).trim().replace(/^[+]/, '');
  let base = from;
  if (base === 'auto') {
    if (/^0x/i.test(text)) { base = 'hex'; text = text.slice(2); }
    else if (/^0b/i.test(text)) { base = 'bin'; text = text.slice(2); }
    else if (/^0o/i.test(text)) { base = 'oct'; text = text.slice(2); }
    else base = 'dec';
  }
  const radix = { bin: 2, oct: 8, dec: 10, hex: 16 }[base];
  if (!radix) return { ok: false, error: { code: 'invalid_argument', message: `unknown base ${base}` } };
  let value;
  try {
    if (!/^[0-9a-fA-F]+$/.test(text) || [...text].some((ch) => parseInt(ch, 16) >= radix)) throw new Error('invalid digit');
    value = BigInt(parseInt(text, radix));
  } catch {
    return { ok: false, error: { code: 'invalid_argument', message: `invalid base-${radix} input` } };
  }
  const radixOut = { bin: 2, oct: 8, dec: 10, hex: 16 }[to];
  if (!radixOut) return { ok: false, error: { code: 'invalid_argument', message: `unknown base ${to}` } };
  const out = value.toString(radixOut);
  return { ok: true, result: { kind: 'text', value: to === 'hex' ? out.toUpperCase() : out } };
}

export default function smokeAdapter(request) {
  try {
    switch (request.op) {
      case 'evaluate': return handleEvaluate(request);
      case 'solve': return handleSolve(request);
      case 'differentiate': return handleDifferentiate(request);
      case 'integrate': return handleIntegrate(request);
      case 'stat': return handleStat(request);
      case 'matrix': return handleMatrix(request);
      case 'session': return handleSession(request);
      case 'convertBase': return handleConvertBase(request);
      default:
        return { ok: false, error: { code: 'unsupported_operation', message: `smoke adapter does not implement ${request.op}` } };
    }
  } catch (err) {
    return { ok: false, error: { code: 'invalid_argument', message: err.message } };
  }
}
