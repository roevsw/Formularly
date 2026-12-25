import test from 'node:test';
import assert from 'node:assert/strict';
import * as NT from '../../app/js/core/number-theory.js';

function makeRng(seed) {
  let state = seed >>> 0;
  const next32 = () => {
    state = (state + 0x6d2b79f5) >>> 0;
    let t = Math.imul(state ^ (state >>> 15), 1 | state);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0);
  };
  return {
    int: (bound) => next32() % bound,
    big: (bits) => {
      let value = 0n;
      for (let i = 0; i < bits; i += 30) {
        value = (value << 30n) | BigInt(next32() & 0x3fffffff);
      }
      const mask = (1n << BigInt(bits)) - 1n;
      return value & mask;
    },
  };
}

test('gcd, lcm and extendedGcd identities on random large integers', () => {
  const rng = makeRng(0x51f15e);
  for (let i = 0; i < 150; i++) {
    let a = rng.big(80) - rng.big(70);
    let b = rng.big(80) - rng.big(70);
    if (a === 0n && b === 0n) a = 1n;
    const g = NT.gcd(a, b);
    const { g: eg, x, y } = NT.extendedGcd(a, b);
    assert.equal(eg, g);
    assert.equal(a * x + b * y, g);
    assert.ok(g >= 0n);
    if (g !== 0n) {
      assert.equal(NT.gcd(a / g, b / g), 1n);
      const product = a / g * b;
      assert.equal(NT.lcm(a, b), product < 0n ? -product : product);
    }
  }
});

test('integerRoot bounds and perfect power detection', () => {
  const rng = makeRng(0xb00b);
  for (let i = 0; i < 120; i++) {
    const n = rng.big(70);
    const k = 2 + rng.int(7);
    const r = NT.integerRoot(n, k);
    assert.ok(r ** BigInt(k) <= n);
    assert.ok((r + 1n) ** BigInt(k) > n, `floor root of ${n} degree ${k}`);
    if (k % 2 === 1) {
      const negative = -n;
      const rn = NT.integerRoot(negative, k);
      assert.equal(rn, n === 0n ? 0n : -r);
      assert.ok(rn ** BigInt(k) >= negative);
      assert.ok((rn - 1n) ** BigInt(k) < negative);
    }
  }
  for (let n = 0; n <= 400; n++) {
    let expected = null;
    for (let exponent = 9; exponent >= 2 && expected === null; exponent--) {
      for (let base = 2; base ** exponent <= n; base++) {
        if (base ** exponent === n) {
          expected = { base: BigInt(base), exponent };
          break;
        }
      }
    }
    const got = NT.isPerfectPower(n);
    if (expected === null) {
      assert.equal(got, null, `isPerfectPower(${n})`);
    } else {
      assert.ok(got !== null, `isPerfectPower(${n})`);
      assert.equal(got.base ** BigInt(got.exponent), BigInt(n));
      assert.ok(got.exponent >= expected.exponent);
    }
  }
});

test('factorization reconstructs random 48-bit composites', () => {
  const rng = makeRng(0xfac702);
  for (let i = 0; i < 80; i++) {
    const n = (rng.big(48) | 1n) + 2n;
    const factors = NT.factorize(n);
    let product = 1n;
    for (const { prime, exponent } of factors) {
      assert.equal(NT.isPrime(prime), true);
      product *= prime ** BigInt(exponent);
    }
    assert.equal(product, n);
    const properSum = NT.divisorSum(n) - n;
    assert.equal(NT.isPerfect(n), properSum === n);
    assert.equal(NT.isAbundant(n), properSum > n);
    assert.equal(NT.isDeficient(n), properSum < n);
  }
});

test('arithmetic functions are multiplicative on coprime arguments', () => {
  const rng = makeRng(0x9e37);
  for (let i = 0; i < 150; i++) {
    const a = rng.int(80) + 1;
    const b = rng.int(80) + 1;
    if (NT.gcd(a, b) !== 1n) continue;
    assert.equal(NT.eulerPhi(a * b), NT.eulerPhi(a) * NT.eulerPhi(b));
    assert.equal(NT.divisorSum(a * b), NT.divisorSum(a) * NT.divisorSum(b));
    assert.equal(NT.divisorCount(a * b), NT.divisorCount(a) * NT.divisorCount(b));
    assert.equal(NT.mobius(a * b), NT.mobius(a) * NT.mobius(b) + 0);
    assert.equal(NT.radical(a * b), NT.radical(a) * NT.radical(b));
    assert.equal(NT.carmichael(a * b), NT.lcm(NT.carmichael(a), NT.carmichael(b)));
    assert.equal(NT.isSquareFree(a * b), NT.isSquareFree(a) && NT.isSquareFree(b));
  }
});

test('modSqrt roots verify and match brute force on random moduli', () => {
  const rng = makeRng(0x5a17);
  for (let i = 0; i < 120; i++) {
    const m = rng.int(220) + 1;
    const n = rng.int(m);
    const roots = NT.modSqrt(n, m);
    for (const root of roots) assert.equal(NT.mod(root * root - BigInt(n), m), 0n);
    for (let j = 1; j < roots.length; j++) assert.ok(roots[j - 1] < roots[j]);
    const brute = [];
    for (let x = 0; x < m; x++) if ((x * x - n) % m === 0) brute.push(BigInt(x));
    assert.deepEqual(roots, brute, `modSqrt(${n}, ${m})`);
  }
});

test('Tonelli-Shanks matches brute force for primes up to 500', () => {
  const primes = NT.sievePrimes(500);
  const rng = makeRng(0x70e11);
  for (let i = 0; i < 150; i++) {
    const p = primes[rng.int(primes.length)];
    if (p === 2n) continue;
    const n = BigInt(rng.int(Number(p)));
    const root = NT.tonelliShanks(n, p);
    const brute = NT.modSqrtPrime(n, p);
    if (brute.length === 0) {
      assert.equal(root, null);
    } else {
      assert.notEqual(root, null);
      assert.equal(NT.mod(root * root, p), NT.mod(n, p));
    }
  }
});

test('partition numbers match the coin-change recurrence', () => {
  const limit = 70;
  const dp = new Array(limit + 1).fill(0n);
  dp[0] = 1n;
  for (let part = 1; part <= limit; part++) {
    for (let total = part; total <= limit; total++) dp[total] += dp[total - part];
  }
  for (let n = 0; n <= limit; n++) assert.equal(NT.partition(n), dp[n], `p(${n})`);
});

test('binomial coefficients satisfy factorial and Lucas checks', () => {
  const rng = makeRng(0xc0ffee);
  for (let i = 0; i < 60; i++) {
    const n = rng.int(60);
    const k = rng.int(n + 1);
    const c = NT.binomial(n, k);
    assert.equal(c, NT.factorial(n) / (NT.factorial(k) * NT.factorial(n - k)));
    for (const p of [2, 3, 5, 7, 11, 13]) {
      assert.equal(NT.binomialModPrime(n, k, p), NT.mod(c, p));
    }
  }
});

test('prime neighbours bracket composites correctly', () => {
  const rng = makeRng(0x7123);
  for (let i = 0; i < 25; i++) {
    const n = BigInt(rng.int(5000) + 2);
    const next = NT.nextPrime(n);
    assert.equal(NT.isPrime(next), true);
    for (let m = n + 1n; m < next; m++) assert.equal(NT.isPrime(m), false, `${m} lies before nextPrime(${n})`);
    if (n > 2n) {
      const prev = NT.prevPrime(n);
      assert.equal(NT.isPrime(prev), true);
      for (let m = prev + 1n; m < n; m++) assert.equal(NT.isPrime(m), false, `${m} lies after prevPrime(${n})`);
    }
  }
});

test('continued fractions reconstruct random large rationals', () => {
  const rng = makeRng(0xcf5);
  for (let i = 0; i < 120; i++) {
    let n = rng.big(60) - rng.big(58);
    let d = rng.big(58) + 1n;
    if (rng.int(2) === 0) { n = -n; d = -d; }
    const terms = NT.continuedFraction(n, d);
    if (terms.length > 1) assert.ok(terms.at(-1) > 1n);
    assert.deepEqual(NT.fromContinuedFraction(terms), NT.reduceFraction(n, d));
    const conv = NT.convergents(terms);
    assert.deepEqual(conv.at(-1), NT.reduceFraction(n, d));
  }
});

test('discrete logarithms verify by exponentiation', () => {
  const rng = makeRng(0xd106);
  for (let i = 0; i < 80; i++) {
    const m = BigInt(rng.int(80) + 2);
    let base = BigInt(rng.int(Number(m)));
    if (NT.gcd(base, m) !== 1n) continue;
    const target = NT.modPow(base, BigInt(rng.int(15)), m);
    const x = NT.discreteLog(base, target, m);
    assert.notEqual(x, null);
    assert.equal(NT.modPow(base, x, m), target);
    assert.ok(x >= 0n && x < NT.multiplicativeOrder(base, m));
  }
});
