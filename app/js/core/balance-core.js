/**
 * Canonical balancing for reactions with more than one positive solution.
 *
 * The conservation matrix A (one row per conserved element and, for ionic
 * reactions, a charge row) defines the solution space A x = 0.  When its
 * nullspace has several positive directions, several different stoichiometries
 * conserve every atom and the total charge.
 *
 * This module chooses one balance deterministically: the balance with the
 * smallest total number of formula units, with ties broken lexicographically
 * in the input species order.  For redox systems a caller may pass chemically
 * preferred candidate vectors (for example the combination of the oxidation
 * and reduction half-reactions); the first valid candidate is then used.
 * Other valid balances are returned alongside the chosen one.
 *
 * All arithmetic is exact BigInt rational arithmetic.
 */

export const SELECTION_RULE = 'smallest-total-coefficients';
export const HALF_REACTION_RULE = 'half-reaction-preference';
const MAX_ENUMERATED = 1500000;

function bigGcd(a, b) {
  a = a < 0n ? -a : a;
  b = b < 0n ? -b : b;
  while (b) {
    const t = a % b;
    a = b;
    b = t;
  }
  return a || 1n;
}

function bigLcm(a, b) {
  if (a === 0n || b === 0n) return 0n;
  const g = bigGcd(a, b);
  return (a < 0n ? -a : a) / g * (b < 0n ? -b : b);
}

export class BalanceFraction {
  constructor(n = 0n, d = 1n) {
    n = BigInt(n);
    d = BigInt(d);
    if (d === 0n) throw new Error('Division by zero');
    if (d < 0n) {
      n = -n;
      d = -d;
    }
    const g = bigGcd(n, d);
    this.n = n / g;
    this.d = d / g;
  }
  add(o) { return new BalanceFraction(this.n * o.d + o.n * this.d, this.d * o.d); }
  sub(o) { return new BalanceFraction(this.n * o.d - o.n * this.d, this.d * o.d); }
  mul(o) { return new BalanceFraction(this.n * o.n, this.d * o.d); }
  div(o) { return new BalanceFraction(this.n * o.d, this.d * o.n); }
  neg() { return new BalanceFraction(-this.n, this.d); }
  isZero() { return this.n === 0n; }
  sign() { return this.n > 0n ? 1 : this.n < 0n ? -1 : 0; }
  toString() { return this.d === 1n ? this.n.toString() : `${this.n}/${this.d}`; }
  toNumber() { return Number(this.n) / Number(this.d); }
}

export function toBalanceFraction(value) {
  if (value instanceof BalanceFraction) return value;
  if (typeof value === 'bigint') return new BalanceFraction(value);
  if (typeof value === 'number') {
    if (!Number.isFinite(value)) throw new Error('Not a finite number');
    if (Number.isInteger(value)) return new BalanceFraction(BigInt(value));
    return toBalanceFraction(String(value));
  }
  if (typeof value === 'string') {
    const text = value.trim();
    if (text.includes('/')) {
      const [a, b] = text.split('/');
      return new BalanceFraction(BigInt(a.trim()), BigInt(b.trim()));
    }
    if (text.includes('.')) {
      const negative = text.startsWith('-');
      const body = negative ? text.slice(1) : text;
      const [whole, frac] = body.split('.');
      const den = 10n ** BigInt(frac.length);
      const num = BigInt((whole || '0') + frac);
      return new BalanceFraction(negative ? -num : num, den);
    }
    return new BalanceFraction(BigInt(text));
  }
  if (value && typeof value === 'object') {
    if ('n' in value && 'd' in value) return new BalanceFraction(BigInt(value.n), BigInt(value.d));
    if ('numerator' in value && 'denominator' in value) {
      return new BalanceFraction(BigInt(value.numerator), BigInt(value.denominator));
    }
  }
  throw new Error(`Cannot convert ${value} to a fraction`);
}

export function speciesSignature(elements, charge = 0) {
  const parts = [];
  for (const el of Object.keys(elements || {}).sort()) {
    const count = Number(elements[el]);
    if (count) parts.push(`${el}${count}`);
  }
  return `${parts.join('')}|${toBalanceFraction(charge ?? 0).toString()}`;
}

export function rrefBalance(matrix, cols) {
  const R = matrix.map((row) => row.map((v) => toBalanceFraction(v)));
  const rows = R.length;
  const pivots = [];
  let row = 0;
  for (let col = 0; col < cols && row < rows; col++) {
    let sel = -1;
    for (let r = row; r < rows; r++) if (!R[r][col].isZero()) { sel = r; break; }
    if (sel === -1) continue;
    [R[row], R[sel]] = [R[sel], R[row]];
    const pivot = R[row][col];
    for (let c = 0; c < cols; c++) R[row][c] = R[row][c].div(pivot);
    for (let r = 0; r < rows; r++) {
      if (r !== row && !R[r][col].isZero()) {
        const factor = R[r][col];
        for (let c = 0; c < cols; c++) R[r][c] = R[r][c].sub(factor.mul(R[row][c]));
      }
    }
    pivots.push(col);
    row += 1;
  }
  return { R, pivots };
}

function primitiveNonnegative(vec) {
  let values = vec.map((v) => toBalanceFraction(v));
  if (values.every((v) => v.isZero())) return null;
  if (values.every((v) => v.sign() <= 0)) values = values.map((v) => v.neg());
  if (!values.every((v) => v.sign() >= 0)) return null;
  let L = 1n;
  for (const v of values) L = bigLcm(L, v.d);
  let ints = values.map((v) => (v.n * L) / v.d);
  let g = 0n;
  for (const v of ints) g = bigGcd(g, v);
  if (g === 0n) return null;
  ints = ints.map((v) => v / g);
  return ints;
}

function primitivePositive(vec) {
  const primitive = primitiveNonnegative(vec);
  if (!primitive || !primitive.every((v) => v > 0n)) return null;
  return primitive;
}

function* combinations(items, size) {
  const indices = Array.from({ length: size }, (_, i) => i);
  if (size > items.length) return;
  while (true) {
    yield indices.map((i) => items[i]);
    let idx = size - 1;
    while (idx >= 0 && indices[idx] === items.length - size + idx) idx -= 1;
    if (idx < 0) return;
    indices[idx] += 1;
    for (let j = idx + 1; j < size; j++) indices[j] = indices[j - 1] + 1;
  }
}

function extremeRays(matrix, n, rank) {
  const rays = new Map();
  for (let col = 0; col < n; col++) {
    if (matrix.every((row) => row[col].isZero())) {
      const ray = Array(n).fill(0n);
      ray[col] = 1n;
      rays.set(ray.map(String).join(','), ray);
    }
  }
  const maxSupport = Math.min(rank + 1, n);
  for (let size = 2; size <= maxSupport; size++) {
    for (const support of combinations(Array.from({ length: n }, (_, i) => i), size)) {
      const sub = matrix.map((row) => support.map((c) => row[c]));
      const { R, pivots } = rrefBalance(sub, size);
      if (pivots.length !== size - 1) continue;
      const free = [];
      for (let c = 0; c < size; c++) if (!pivots.includes(c)) free.push(c);
      if (free.length !== 1) continue;
      const fc = free[0];
      const vec = Array.from({ length: size }, () => new BalanceFraction(0n));
      vec[fc] = new BalanceFraction(1n);
      pivots.forEach((pc, pi) => { vec[pc] = R[pi][fc].neg(); });
      const primitive = primitiveNonnegative(vec);
      if (!primitive) continue;
      const full = Array(n).fill(0n);
      support.forEach((col, idx) => { full[col] = primitive[idx]; });
      rays.set(full.map(String).join(','), full);
    }
  }
  return [...rays.values()].sort((a, b) => {
    for (let i = 0; i < n; i++) {
      if (a[i] !== b[i]) return a[i] < b[i] ? -1 : 1;
    }
    return 0;
  });
}

function rayWeightLimit(count) {
  for (const weight of [3, 2, 1]) {
    if ((weight + 1) ** count <= 5000) return weight;
  }
  return 1;
}

function satisfies(matrix, vec) {
  for (const row of matrix) {
    let total = new BalanceFraction(0n);
    for (let i = 0; i < row.length; i++) {
      total = total.add(row[i].mul(new BalanceFraction(vec[i])));
    }
    if (!total.isZero()) return false;
  }
  return true;
}

export function alignPreferred(candidate, targets) {
  const totals = new Map();
  for (const item of candidate) {
    const [side, signature, coefficient] = item;
    const key = `${side}|${signature}`;
    const value = toBalanceFraction(coefficient);
    totals.set(key, totals.has(key) ? totals.get(key).add(value) : value);
  }
  if (totals.size !== targets.length) return null;
  const out = [];
  for (const [side, signature] of targets) {
    const key = `${side}|${signature}`;
    if (!totals.has(key)) return null;
    const value = totals.get(key);
    if (value.sign() <= 0) return null;
    out.push(value);
  }
  return out;
}

function collectRaySolutions(rays, n, maxWeight, limit = 256) {
  const found = new Map();
  const m = rays.length;
  const weights = Array(m).fill(0);
  const visit = (idx) => {
    if (found.size >= limit) return;
    if (idx === m) {
      if (!weights.some((w) => w > 0)) return;
      const raw = Array(n).fill(0n);
      for (let j = 0; j < m; j++) {
        const w = weights[j];
        if (!w) continue;
        const ray = rays[j];
        for (let i = 0; i < n; i++) raw[i] += BigInt(w) * ray[i];
      }
      if (raw.some((v) => v <= 0n)) return;
      const primitive = primitiveNonnegative(raw);
      if (primitive && primitive.every((v) => v > 0n)) {
        found.set(primitive.map(String).join(','), primitive);
      }
      return;
    }
    for (let w = 0; w <= maxWeight; w++) {
      weights[idx] = w;
      visit(idx + 1);
      if (found.size >= limit) return;
    }
  };
  visit(0);
  return [...found.values()];
}

function* compositions(total, parts, prefix = []) {
  if (parts === 1) {
    if (total >= 1) yield [...prefix, total];
    return;
  }
  for (let value = 1; value <= total - parts + 1; value++) {
    yield* compositions(total - value, parts - 1, [...prefix, value]);
  }
}

function compareVectors(a, b) {
  for (let i = 0; i < a.length; i++) {
    if (a[i] !== b[i]) return a[i] < b[i] ? -1 : 1;
  }
  return 0;
}

function sumVector(vec) {
  return vec.reduce((acc, v) => acc + v, 0n);
}

export function chooseBalance(matrix, options = {}) {
  const maxAlternatives = options.maxAlternatives ?? 4;
  const rows = matrix.map((row) => row.map((v) => toBalanceFraction(v)));
  const n = rows.length ? rows[0].length : 0;
  if (!n) return { ok: false, code: 'no_nullspace', degreesOfFreedom: 0 };
  const { R, pivots } = rrefBalance(rows, n);
  const r = pivots.length;
  const free = [];
  for (let c = 0; c < n; c++) if (!pivots.includes(c)) free.push(c);
  const d = free.length;
  if (d === 0) return { ok: false, code: 'no_nullspace', degreesOfFreedom: 0 };

  if (d === 1) {
    const fc = free[0];
    const vec = Array.from({ length: n }, () => new BalanceFraction(0n));
    vec[fc] = new BalanceFraction(1n);
    pivots.forEach((pc, pi) => { vec[pc] = R[pi][fc].neg(); });
    const primitive = primitivePositive(vec);
    if (!primitive) return { ok: false, code: 'no_positive_solution', degreesOfFreedom: 1 };
    return {
      ok: true,
      coefficients: primitive,
      underdetermined: false,
      degreesOfFreedom: 1,
      alternatives: [],
      selectionRule: SELECTION_RULE,
    };
  }

  const rays = extremeRays(rows, n, r);
  if (!rays.length) return { ok: false, code: 'no_positive_solution', degreesOfFreedom: d };
  for (let i = 0; i < n; i++) {
    if (!rays.some((ray) => ray[i] > 0n)) {
      return { ok: false, code: 'no_positive_solution', degreesOfFreedom: d };
    }
  }
  if (rays.length === 1) {
    return {
      ok: true,
      coefficients: rays[0].slice(),
      underdetermined: false,
      degreesOfFreedom: d,
      alternatives: [],
      selectionRule: SELECTION_RULE,
    };
  }

  const raySolutions = collectRaySolutions(rays, n, rayWeightLimit(rays.length));
  let best = null;
  let bestSum = null;
  for (const vec of raySolutions) {
    const total = sumVector(vec);
    if (best === null || total < bestSum || (total === bestSum && compareVectors(vec, best) < 0)) {
      best = vec;
      bestSum = total;
    }
  }
  if (best === null) return { ok: false, code: 'no_positive_solution', degreesOfFreedom: d };
  let initialBestSum = bestSum;

  const preferredVectors = [];
  if (options.preferred) {
    for (const candidate of options.preferred) {
      try {
        if (!candidate || candidate.length !== n) continue;
        const primitive = primitivePositive(candidate);
        if (!primitive || !satisfies(rows, primitive)) continue;
        const key = primitive.map(String).join(',');
        if (preferredVectors.some((v) => v.map(String).join(',') === key)) continue;
        preferredVectors.push(primitive);
        const total = sumVector(primitive);
        if (total < bestSum) {
          best = primitive;
          bestSum = total;
        }
      } catch {
        // Malformed candidate values are ignored.
      }
    }
  }

  const pivotForms = [];
  pivots.forEach((pc, pi) => {
    const coeffs = free.map((fc) => R[pi][fc].neg());
    let denom = 1n;
    for (const coeff of coeffs) denom = bigLcm(denom, coeff.d);
    const numer = coeffs.map((coeff) => (coeff.n * denom) / coeff.d);
    pivotForms.push({ denom, numer });
  });

  const solutions = new Map();
  const addSolution = (vec) => { solutions.set(vec.map(String).join(','), vec); };
  for (const vec of raySolutions) addSolution(vec);
  for (const vec of preferredVectors) addSolution(vec);
  addSolution(best);

  let enumerated = 0;
  let totalT = d;
  while (totalT <= Number(bestSum) - r && enumerated < MAX_ENUMERATED) {
    for (const t of compositions(totalT, d)) {
      let g = 0;
      for (const value of t) g = g === 0 ? value : Number(bigGcd(BigInt(g), BigInt(value)));
      if (g !== 1) continue;
      enumerated += 1;
      if (enumerated > MAX_ENUMERATED) break;
      const vec = Array(n).fill(0n);
      for (let j = 0; j < d; j++) vec[free[j]] = BigInt(t[j]);
      let ok = true;
      for (let pi = 0; pi < pivots.length; pi++) {
        const { denom, numer } = pivotForms[pi];
        let acc = 0n;
        for (let j = 0; j < d; j++) acc += BigInt(t[j]) * numer[j];
        if (acc % denom !== 0n) { ok = false; break; }
        const value = acc / denom;
        if (value < 1n) { ok = false; break; }
        vec[pivots[pi]] = value;
      }
      if (!ok) continue;
      const total = sumVector(vec);
      if (total <= initialBestSum) addSolution(vec);
      if (total < bestSum || (total === bestSum && compareVectors(vec, best) < 0)) {
        best = vec;
        bestSum = total;
      }
    }
    totalT += 1;
  }

  const chosen = preferredVectors.length ? preferredVectors[0] : best;
  const selectionRule = preferredVectors.length && compareVectors(chosen, best) !== 0
    ? HALF_REACTION_RULE
    : SELECTION_RULE;
  addSolution(best);
  const chosenKey = chosen.map(String).join(',');
  const alternatives = [...solutions.entries()]
    .filter(([key]) => key !== chosenKey)
    .map(([, vec]) => vec)
    .sort((a, b) => {
      const sa = sumVector(a);
      const sb = sumVector(b);
      if (sa !== sb) return sa < sb ? -1 : 1;
      return compareVectors(a, b);
    })
    .slice(0, Math.max(0, maxAlternatives));
  return {
    ok: true,
    coefficients: chosen.slice(),
    underdetermined: true,
    degreesOfFreedom: d,
    alternatives,
    selectionRule,
  };
}
