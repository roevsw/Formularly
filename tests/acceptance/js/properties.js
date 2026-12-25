// Deterministic property checks. Each property drives an adapter through the
// same request protocol as the fixtures and compares the answers with exact
// arithmetic or numerical identities computed independently.

import { Rational, fromNumberStrict, parseNumberLiteral, parseComplexLiteral, formatComplex } from './rat.js';
import { evaluateExpression, parseExpression, evaluateAst } from './expr.js';
import { resultText, approxComplexOf, isPlainObject } from './compare.js';

export function xorshift32(seed) {
  let state = (seed >>> 0) || 0x9e3779b9;
  return function next() {
    state ^= state << 13; state >>>= 0;
    state ^= state >>> 17;
    state ^= state << 5; state >>>= 0;
    return state >>> 0;
  };
}

export function randInt(rng, min, max) {
  return min + (rng() % (max - min + 1));
}

export function randNonZero(rng, min, max) {
  for (;;) {
    const v = randInt(rng, min, max);
    if (v !== 0) return v;
  }
}

class PropertyFailure extends Error {
  constructor(message, context) {
    super(message);
    this.name = 'PropertyFailure';
    this.context = context;
  }
}

function makeContext() {
  return { requests: 0 };
}

async function request(adapter, context, req) {
  context.requests += 1;
  const requestObj = { op: req.op, input: req.input ?? null, options: req.options ?? {} };
  let response;
  try {
    response = await adapter(requestObj);
  } catch (err) {
    throw new PropertyFailure(`adapter threw: ${err && err.message ? err.message : String(err)}`, requestObj);
  }
  if (!isPlainObject(response) || typeof response.ok !== 'boolean') {
    throw new PropertyFailure('adapter returned an invalid response envelope', requestObj);
  }
  if (!response.ok) {
    const code = response.error && response.error.code;
    const err = new PropertyFailure(`adapter error ${code ?? 'unknown'}: ${response.error && response.error.message ? response.error.message : ''}`, requestObj);
    err.adapterCode = code;
    throw err;
  }
  return response;
}

function exactText(response, context) {
  const text = resultText(response.result, 'exact') ?? resultText(response.result, 'value');
  if (text === undefined) throw new PropertyFailure('result has no exact/value text', { result: response.result });
  return text;
}

function exactRational(response) {
  const text = exactText(response);
  try {
    return parseNumberLiteral(text);
  } catch (err) {
    throw new PropertyFailure(`result '${text}' is not an exact number literal`, { text });
  }
}

function approxOf(response) {
  const approx = approxComplexOf(response.result);
  if (!approx.ok) throw new PropertyFailure(`result has no numeric value: ${approx.reason}`, { result: response.result });
  return approx;
}

function assertClose(actual, expected, tolerance, message) {
  if (!Number.isFinite(actual) || Math.abs(actual - expected) > tolerance * Math.max(1, Math.abs(expected))) {
    throw new PropertyFailure(`${message}: expected ${expected}, got ${actual}`, { expected, actual, tolerance });
  }
}

function fractionLiteral(r) {
  return r.toString();
}

function signedTerm(coeff, symbol) {
  if (coeff === 0) return '';
  const abs = Math.abs(coeff);
  const body = abs === 1 ? symbol : `${abs}${symbol}`;
  return coeff < 0 ? `-${body}` : `+${body}`;
}

function polynomialString(coefficients, variable = 'x') {
  // coefficients highest degree first
  let out = '';
  const degree = coefficients.length - 1;
  for (let i = 0; i < coefficients.length; i += 1) {
    const c = coefficients[i];
    if (c === 0) continue;
    const power = degree - i;
    const abs = Math.abs(c);
    let term;
    if (power === 0) term = String(abs);
    else if (power === 1) term = abs === 1 ? variable : `${abs}${variable}`;
    else term = abs === 1 ? `${variable}^${power}` : `${abs}${variable}^${power}`;
    if (!out) out = c < 0 ? `-${term}` : term;
    else out += c < 0 ? `-${term}` : `+${term}`;
  }
  return out || '0';
}

const PROPERTIES = {
  async rational_add_commutes(adapter, spec, rng, context) {
    for (let i = 0; i < spec.iterations; i += 1) {
      const a = new Rational(BigInt(rng() % 19) - 9n, BigInt(randInt(rng, 1, 9)));
      const b = new Rational(BigInt(rng() % 19) - 9n, BigInt(randInt(rng, 1, 9)));
      const expected = a.add(b);
      const r1 = await request(adapter, context, { op: 'evaluate', input: `(${a}) + (${b})`, options: { exact: true } });
      const r2 = await request(adapter, context, { op: 'evaluate', input: `(${b}) + (${a})`, options: { exact: true } });
      const v1 = exactRational(r1);
      const v2 = exactRational(r2);
      if (!v1.eq(expected) || !v2.eq(expected)) {
        throw new PropertyFailure(`fraction sum mismatch: expected ${expected}, got ${v1} and ${v2}`, { a: `${a}`, b: `${b}` });
      }
    }
  },

  async rational_field_laws(adapter, spec, rng, context) {
    for (let i = 0; i < spec.iterations; i += 1) {
      const a = new Rational(BigInt(rng() % 13) - 6n, BigInt(randInt(rng, 1, 7)));
      const b = new Rational(BigInt(rng() % 13) - 6n, BigInt(randInt(rng, 1, 7)));
      const c = new Rational(BigInt(rng() % 13) - 6n, BigInt(randInt(rng, 1, 7)));
      const assocExpected = a.add(b).add(c);
      const rAssoc = await request(adapter, context, { op: 'evaluate', input: `((${a}) + (${b})) + (${c})`, options: { exact: true } });
      if (!exactRational(rAssoc).eq(assocExpected)) {
        throw new PropertyFailure(`associativity failed for ${a}, ${b}, ${c}`, { expected: `${assocExpected}` });
      }
      const distExpected = a.mul(b.add(c));
      const rDist = await request(adapter, context, { op: 'evaluate', input: `(${a}) * ((${b}) + (${c}))`, options: { exact: true } });
      if (!exactRational(rDist).eq(distExpected)) {
        throw new PropertyFailure(`distributivity failed for ${a}, ${b}, ${c}`, { expected: `${distExpected}` });
      }
    }
  },

  async decimal_sum_exact(adapter, spec, rng, context) {
    for (let i = 0; i < spec.iterations; i += 1) {
      const placesA = randInt(rng, 1, 4);
      const placesB = randInt(rng, 1, 4);
      const aInt = randInt(rng, -9999, 9999);
      const bInt = randInt(rng, -9999, 9999);
      const aText = (aInt / 10 ** placesA).toFixed(placesA);
      const bText = (bInt / 10 ** placesB).toFixed(placesB);
      const expected = parseNumberLiteral(aText).add(parseNumberLiteral(bText));
      const response = await request(adapter, context, { op: 'evaluate', input: `(${aText}) + (${bText})`, options: { exact: true } });
      const got = exactRational(response);
      if (!got.eq(expected)) {
        throw new PropertyFailure(`decimal sum mismatch: ${aText} + ${bText} expected ${expected}, got ${got}`, { input: `(${aText}) + (${bText})` });
      }
    }
  },

  async trig_pythagorean(adapter, spec, rng, context) {
    for (let i = 0; i < spec.iterations; i += 1) {
      const angle = randInt(rng, -720, 720);
      const response = await request(adapter, context, {
        op: 'evaluate', input: `sin(${angle})^2 + cos(${angle})^2`, options: { angleMode: 'deg', exact: false },
      });
      const value = approxOf(response);
      assertClose(value.re, 1, 1e-9, `sin^2+cos^2 at ${angle} deg`);
    }
  },

  async log_exp_roundtrip(adapter, spec, rng, context) {
    for (let i = 0; i < spec.iterations; i += 1) {
      const x = randInt(rng, 5, 2000) / 100;
      const r1 = await request(adapter, context, { op: 'evaluate', input: `exp(ln(${x}))`, options: { exact: false } });
      assertClose(approxOf(r1).re, x, 1e-9, `exp(ln(${x}))`);
      const y = randInt(rng, -500, 500) / 100;
      const r2 = await request(adapter, context, { op: 'evaluate', input: `ln(exp(${y}))`, options: { exact: false } });
      assertClose(approxOf(r2).re, y, 1e-9, `ln(exp(${y}))`);
    }
  },

  async base_roundtrip(adapter, spec, rng, context) {
    for (let i = 0; i < spec.iterations; i += 1) {
      const n = (rng() % 0xffffffff) >>> 0;
      const toHex = await request(adapter, context, { op: 'convertBase', input: String(n), options: { from: 'dec', to: 'hex' } });
      const hexText = String(resultText(hexToResult(toHex), 'value') ?? '').trim().replace(/^0x/i, '').toUpperCase();
      const expectedHex = n.toString(16).toUpperCase();
      if (hexText !== expectedHex) throw new PropertyFailure(`dec→hex mismatch for ${n}: expected ${expectedHex}, got ${hexText}`, { n });
      const back = await request(adapter, context, { op: 'convertBase', input: `0x${hexText}`, options: { from: 'hex', to: 'dec' } });
      const decText = String(resultText(back.result, 'value') ?? '').trim();
      const decValue = parseNumberLiteral(decText);
      if (!decValue.eq(new Rational(BigInt(n)))) {
        throw new PropertyFailure(`hex→dec mismatch for ${hexText}: expected ${n}, got ${decText}`, { n });
      }
      const bin = await request(adapter, context, { op: 'convertBase', input: String(n & 0xffff), options: { from: 'dec', to: 'bin' } });
      const binText = String(resultText(bin.result, 'value') ?? '').trim().replace(/^0b/i, '');
      const expectedBin = (n & 0xffff).toString(2);
      if (binText !== expectedBin) throw new PropertyFailure(`dec→bin mismatch for ${n & 0xffff}`, { n: n & 0xffff });
    }
  },

  async complex_norm(adapter, spec, rng, context) {
    for (let i = 0; i < spec.iterations; i += 1) {
      const a = randNonZero(rng, -9, 9);
      const b = randNonZero(rng, -9, 9);
      const aText = a < 0 ? `(${a})` : String(a);
      const bText = b < 0 ? `(${b})` : String(b);
      const expr = `((${aText})+(${bText})*i)*((${aText})-(${bText})*i)`;
      const response = await request(adapter, context, { op: 'evaluate', input: expr, options: { complex: true, exact: true } });
      const text = exactText(response);
      let c;
      try { c = parseComplexLiteral(text); } catch (err) { throw new PropertyFailure(`complex result '${text}' is not a complex literal`, { expr }); }
      const expected = new Rational(BigInt(a * a + b * b));
      if (!c.re.eq(expected) || !c.im.isZero()) {
        throw new PropertyFailure(`${expr}: expected ${expected}, got ${text}`, { expr });
      }
      const absResp = await request(adapter, context, { op: 'evaluate', input: `abs((${aText})+(${bText})*i)`, options: { complex: true } });
      assertClose(approxOf(absResp).re, Math.hypot(a, b), 1e-9, `abs(${a}+${b}i)`);
    }
  },

  async matrix_inverse_identity(adapter, spec, rng, context) {
    let done = 0;
    let attempts = 0;
    while (done < spec.iterations && attempts < spec.iterations * 20) {
      attempts += 1;
      const a = randInt(rng, -4, 4);
      const b = randInt(rng, -4, 4);
      const c = randInt(rng, -4, 4);
      const d = randInt(rng, -4, 4);
      const det = a * d - b * c;
      if (det === 0) continue;
      const matrix = [[a, b], [c, d]];
      const invResp = await request(adapter, context, { op: 'matrix', input: null, options: { operation: 'inverse', a: matrix } });
      const invMatrix = extractMatrix(invResp.result);
      if (!invMatrix) throw new PropertyFailure('inverse result has no matrix', { matrix });
      const prodResp = await request(adapter, context, { op: 'matrix', input: null, options: { operation: 'multiply', a: matrix, b: invMatrix } });
      const prod = extractMatrix(prodResp.result);
      if (!prod || prod.length !== 2 || !Array.isArray(prod[0]) || prod[0].length !== 2) {
        throw new PropertyFailure('product result is not a 2x2 matrix', { matrix });
      }
      for (let r = 0; r < 2; r += 1) {
        for (let col = 0; col < 2; col += 1) {
          const want = r === col ? 1 : 0;
          const got = approxComplexOf(prod[r][col]);
          if (!got.ok) throw new PropertyFailure(`product entry (${r},${col}) is not numeric`, { matrix });
          if (Math.abs(got.re - want) > 1e-9 || Math.abs(got.im) > 1e-9) {
            throw new PropertyFailure(`A*A^-1 entry (${r},${col}) is ${got.re}, expected ${want}`, { matrix });
          }
        }
      }
      done += 1;
    }
    if (done < spec.iterations) throw new PropertyFailure('could not generate enough invertible matrices');
  },

  async statistics_shift(adapter, spec, rng, context) {
    for (let i = 0; i < spec.iterations; i += 1) {
      const n = randInt(rng, 4, 8);
      const data = Array.from({ length: n }, () => randInt(rng, -20, 20));
      const shift = randInt(rng, -10, 10);
      const shifted = data.map((v) => v + shift);
      const meanA = await request(adapter, context, { op: 'stat', input: null, options: { operation: 'mean', data } });
      const meanB = await request(adapter, context, { op: 'stat', input: null, options: { operation: 'mean', data: shifted } });
      const sdA = await request(adapter, context, { op: 'stat', input: null, options: { operation: 'std', data, sample: true } });
      const sdB = await request(adapter, context, { op: 'stat', input: null, options: { operation: 'std', data: shifted, sample: true } });
      const ma = approxOf(meanA).re;
      const mb = approxOf(meanB).re;
      assertClose(mb, ma + shift, 1e-9, 'mean shift');
      assertClose(approxOf(sdB).re, approxOf(sdA).re, 1e-9, 'standard deviation shift invariance');
    }
  },

  async regression_line_exact(adapter, spec, rng, context) {
    for (let i = 0; i < spec.iterations; i += 1) {
      const slope = randNonZero(rng, -9, 9);
      const intercept = randInt(rng, -9, 9);
      const xs = [0, 1, 2, 3, 4, 5];
      const ys = xs.map((x) => slope * x + intercept);
      const response = await request(adapter, context, {
        op: 'stat', input: null, options: { operation: 'regression', model: 'linear', xs, ys },
      });
      const result = response.result;
      if (!isPlainObject(result)) throw new PropertyFailure('regression result must be an object', { result });
      for (const [field, expected] of [['slope', slope], ['intercept', intercept]]) {
        const got = approxComplexOf(result[field]);
        if (!got.ok) throw new PropertyFailure(`regression ${field} is not numeric`, { result });
        assertClose(got.re, expected, 1e-8, `regression ${field}`);
      }
      const r = approxComplexOf(result.r);
      if (!r.ok) throw new PropertyFailure('regression r is not numeric', { result });
      assertClose(Math.abs(r.re), 1, 1e-8, 'regression |r|');
    }
  },

  async quadratic_roots(adapter, spec, rng, context) {
    let done = 0;
    while (done < spec.iterations) {
      const r1 = randInt(rng, -6, 6);
      const r2 = randNonZero(rng, -6, 6);
      if (r1 === r2) continue;
      done += 1;
      const b = -(r1 + r2);
      const c = r1 * r2;
      const equation = `${polynomialString([1, b, c])} = 0`;
      const response = await request(adapter, context, { op: 'solve', input: equation, options: { variable: 'x', domain: 'complex' } });
      const sols = normalizeForProperty(response.result);
      if (!sols.ok) throw new PropertyFailure(`solve result: ${sols.reason}`, { equation });
      const gotRoots = sols.assignments.map((a) => approxComplexOf(a.x));
      if (gotRoots.length !== 2 || gotRoots.some((g) => !g.ok)) {
        throw new PropertyFailure(`expected two roots for ${equation}, got ${JSON.stringify(response.result)}`, { equation });
      }
      for (const want of [r1, r2]) {
        if (!gotRoots.some((g) => Math.abs(g.re - want) <= 1e-8 * Math.max(1, Math.abs(want)) && Math.abs(g.im) <= 1e-8)) {
          throw new PropertyFailure(`root ${want} missing for ${equation}`, { equation, got: gotRoots });
        }
      }
    }
  },

  async integral_power(adapter, spec, rng, context) {
    for (let n = 0; n <= 6; n += 1) {
      if (n >= spec.iterations) break;
      const power = n === 0 ? '1' : n === 1 ? 'x' : `x^${n}`;
      const response = await request(adapter, context, {
        op: 'integrate', input: power, options: { variable: 'x', lower: '0', upper: '1' },
      });
      assertClose(approxOf(response).re, 1 / (n + 1), 1e-8, `integral of ${power} on [0,1]`);
    }
  },

  async derivative_polynomial(adapter, spec, rng, context) {
    for (let i = 0; i < spec.iterations; i += 1) {
      const a = randNonZero(rng, -5, 5);
      const b = randInt(rng, -5, 5);
      const c = randInt(rng, -5, 5);
      const d = randInt(rng, -5, 5);
      const expression = polynomialString([a, b, c, d]);
      const response = await request(adapter, context, {
        op: 'differentiate', input: expression, options: { variable: 'x' },
      });
      const text = resultText(response.result, 'value') ?? resultText(response.result, 'display');
      if (text === undefined) throw new PropertyFailure('derivative result has no expression text', { expression });
      let actualAst;
      try { actualAst = parseExpression(String(text)); } catch (err) { throw new PropertyFailure(`derivative '${text}' does not parse: ${err.message}`, { expression }); }
      for (const x of [0.37, 0.91, 1.23, 2.11]) {
        const expected = 3 * a * x * x + 2 * b * x + c;
        let got;
        try { got = evaluateAst(actualAst, { x }); } catch (err) { throw new PropertyFailure(`derivative '${text}' failed at x=${x}: ${err.message}`, { expression }); }
        assertClose(got, expected, 1e-7, `derivative of ${expression} at x=${x}`);
      }
    }
  },

  async distribution_inverse_roundtrip(adapter, spec, rng, context) {
    const probabilities = [0.05, 0.1, 0.25, 0.5, 0.75, 0.9, 0.95];
    for (let i = 0; i < spec.iterations; i += 1) {
      const which = i % 3;
      let distribution;
      let parameters;
      if (which === 0) {
        distribution = 'normal';
        parameters = { mean: randInt(rng, -5, 5), sd: randInt(rng, 1, 4) };
      } else if (which === 1) {
        distribution = 'chiSquare';
        parameters = { df: randInt(rng, 1, 10) };
      } else {
        distribution = 'studentT';
        parameters = { df: randInt(rng, 1, 15) };
      }
      const p = probabilities[randInt(rng, 0, probabilities.length - 1)];
      const inv = await request(adapter, context, {
        op: 'distribution', input: null, options: { distribution, operation: 'inverseCdf', p, parameters },
      });
      const x = approxOf(inv).re;
      const cdf = await request(adapter, context, {
        op: 'distribution', input: null, options: { distribution, operation: 'cdf', x, parameters },
      });
      assertClose(approxOf(cdf).re, p, 1e-6, `${distribution} CDF(inverseCDF(${p}))`);
    }
  },

  async number_theory_gcd_lcm(adapter, spec, rng, context) {
    for (let i = 0; i < spec.iterations; i += 1) {
      const a = randInt(rng, 1, 500);
      const b = randInt(rng, 1, 500);
      const gcdResp = await request(adapter, context, { op: 'evaluate', input: `gcd(${a},${b})`, options: { exact: true } });
      const lcmResp = await request(adapter, context, { op: 'evaluate', input: `lcm(${a},${b})`, options: { exact: true } });
      const g = exactRational(gcdResp);
      const l = exactRational(lcmResp);
      if (g.d !== 1n || l.d !== 1n) throw new PropertyFailure('gcd/lcm must be integers', { a, b });
      if (g.n * l.n !== BigInt(a) * BigInt(b)) {
        throw new PropertyFailure(`gcd*lcm != a*b for ${a}, ${b}: ${g} * ${l}`, { a, b });
      }
      if (BigInt(a) % g.n !== 0n || BigInt(b) % g.n !== 0n) throw new PropertyFailure(`gcd ${g} does not divide ${a} and ${b}`, { a, b });
    }
  },

  async combinatorics_symmetry(adapter, spec, rng, context) {
    for (let i = 0; i < spec.iterations; i += 1) {
      const n = randInt(rng, 5, 25);
      const k = randInt(rng, 0, n);
      const r1 = await request(adapter, context, { op: 'evaluate', input: `nCr(${n},${k})`, options: { exact: true } });
      const r2 = await request(adapter, context, { op: 'evaluate', input: `nCr(${n},${n - k})`, options: { exact: true } });
      const v1 = exactRational(r1);
      const v2 = exactRational(r2);
      if (!v1.eq(v2)) throw new PropertyFailure(`nCr(${n},${k}) != nCr(${n},${n - k})`, { n, k, v1: `${v1}`, v2: `${v2}` });
      if (v1.d !== 1n || v1.n <= 0n) throw new PropertyFailure(`nCr(${n},${k}) is not a positive integer`, { n, k });
    }
  },

  async decimal_precision_bound(adapter, spec, rng, context) {
    for (let i = 0; i < spec.iterations; i += 1) {
      const precision = randInt(rng, 3, 12);
      const response = await request(adapter, context, {
        op: 'evaluate', input: '1/3', options: { exact: false, precision },
      });
      const text = resultText(response.result, 'decimal') ?? resultText(response.result, 'value');
      if (text === undefined) throw new PropertyFailure('decimal result has no text', { precision });
      let value;
      try { value = parseNumberLiteral(text).toNumber(); } catch (err) { throw new PropertyFailure(`decimal '${text}' is not numeric`, { precision }); }
      const bound = 0.5 * 10 ** (-precision);
      if (Math.abs(value - 1 / 3) > bound * 1.000001) {
        throw new PropertyFailure(`1/3 to ${precision} significant digits gave ${text}, error exceeds ${bound}`, { precision, text });
      }
    }
  },
};

function hexToResult(response) {
  return { value: resultText(response.result, 'value') };
}

function extractMatrix(result) {
  if (Array.isArray(result)) return result;
  if (isPlainObject(result)) {
    for (const key of ['matrix', 'value', 'rows', 'entries']) {
      if (Array.isArray(result[key])) return result[key];
    }
  }
  return null;
}

function normalizeForProperty(result) {
  if (Array.isArray(result)) return { ok: true, assignments: result.filter(isPlainObject) };
  if (isPlainObject(result)) {
    if (result.solutions !== undefined) return normalizeForProperty(result.solutions);
    if (Array.isArray(result.solutions)) return { ok: true, assignments: result.solutions };
    const keys = Object.keys(result).filter((k) => !['kind', 'steps', 'latex', 'display'].includes(k));
    if (keys.length === 1 && Array.isArray(result[keys[0]])) {
      return { ok: true, assignments: result[keys[0]].map((v) => ({ [keys[0]]: v })) };
    }
    if (keys.length > 0 && keys.every((k) => !Array.isArray(result[k]))) {
      return { ok: true, assignments: [{ ...Object.fromEntries(keys.map((k) => [k, result[k]])) }] };
    }
  }
  return { ok: false, reason: 'unrecognized solution shape' };
}

export async function runProperty(adapter, spec) {
  const started = Date.now();
  const fn = PROPERTIES[spec.kind];
  if (!fn) {
    return { id: spec.id, kind: spec.kind, status: 'fail', iterations: spec.iterations, checked: 0, failures: [`unknown property kind '${spec.kind}'`], durationMs: 0 };
  }
  const rng = xorshift32(spec.seed);
  const context = makeContext();
  let checked = 0;
  try {
    await fn(adapter, { ...spec, options: spec.options ?? {} }, rng, context);
    checked = spec.iterations;
    return { id: spec.id, kind: spec.kind, status: 'pass', iterations: spec.iterations, checked, failures: [], durationMs: Date.now() - started, requests: context.requests };
  } catch (err) {
    if (err instanceof PropertyFailure) {
      if (err.adapterCode === 'unsupported_operation') {
        return { id: spec.id, kind: spec.kind, status: 'skip', iterations: spec.iterations, checked, failures: [], reason: err.message, durationMs: Date.now() - started, requests: context.requests };
      }
      return {
        id: spec.id, kind: spec.kind, status: 'fail', iterations: spec.iterations, checked: Math.max(0, checked), checkedIterations: checked,
        failures: [err.message], context: err.context ?? null, durationMs: Date.now() - started, requests: context.requests,
      };
    }
    return {
      id: spec.id, kind: spec.kind, status: 'fail', iterations: spec.iterations, checked,
      failures: [err && err.message ? err.message : String(err)], durationMs: Date.now() - started, requests: context.requests,
    };
  }
}

export { PROPERTIES };
