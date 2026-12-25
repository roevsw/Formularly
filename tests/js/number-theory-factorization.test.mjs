import test from 'node:test';
import assert from 'node:assert/strict';
import * as NT from '../../app/js/core/number-theory.js';

function factorText(factors) {
  return factors.map(({ prime, exponent }) => `${prime}^${exponent}`).join(' * ');
}

function naiveDivisors(n) {
  const out = [];
  for (let d = 1; d <= n; d++) if (n % d === 0) out.push(BigInt(d));
  return out;
}

test('factorize returns canonical prime factorizations', () => {
  assert.deepEqual(factorText(NT.factorize(360)), '2^3 * 3^2 * 5^1');
  assert.deepEqual(factorText(NT.factorize(-12)), '2^2 * 3^1');
  assert.deepEqual(NT.factorize(1), []);
  assert.deepEqual(NT.factorize(-1), []);
  assert.deepEqual(factorText(NT.factorize(97)), '97^1');
  assert.deepEqual(factorText(NT.factorize(1024)), '2^10');
  assert.deepEqual(factorText(NT.factorize(2n ** 100n)), '2^100');
  assert.deepEqual(factorText(NT.factorize(2n ** 64n - 1n)), '3^1 * 5^1 * 17^1 * 257^1 * 641^1 * 65537^1 * 6700417^1');
  assert.throws(() => NT.factorize(0), RangeError);
});

test('factorize handles 64-bit and larger composites quickly', () => {
  const p = 1000000007n;
  const q = 1000000009n;
  assert.deepEqual(factorText(NT.factorize(p * q)), '1000000007^1 * 1000000009^1');
  const a = 4294967291n;
  const b = 4294967279n;
  assert.equal(NT.isPrime(a), true);
  assert.equal(NT.isPrime(b), true);
  assert.deepEqual(factorText(NT.factorize(a * b)), '4294967279^1 * 4294967291^1');
  const mersenne67 = 2n ** 67n - 1n;
  assert.deepEqual(factorText(NT.factorize(mersenne67)), '193707721^1 * 761838257287^1');
  const big = 32416190071n * 32416187567n; // both primes below 2^35
  assert.equal(NT.isPrime(32416190071n), true);
  assert.equal(NT.isPrime(32416187567n), true);
  assert.deepEqual(factorText(NT.factorize(big)), '32416187567^1 * 32416190071^1');
});

test('factorial prime exponents match Legendre formula', () => {
  const factors = NT.factorize(NT.factorial(100));
  const primes = NT.sievePrimes(100);
  assert.equal(factors.length, primes.length);
  for (let i = 0; i < primes.length; i++) {
    const p = primes[i];
    let exponent = 0;
    let power = p;
    while (power <= 100n) {
      exponent += Number(100n / power);
      power *= p;
    }
    assert.equal(factors[i].prime, p);
    assert.equal(factors[i].exponent, exponent);
  }
  // 100! has exactly 24 trailing zeros (factors of 5).
  assert.equal(factors.find(f => f.prime === 5n).exponent, 24);
});

test('factorization agrees with direct multiplication across many integers', () => {
  let seed = 0x12345678;
  const next = () => {
    seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0;
    return seed;
  };
  for (let i = 0; i < 300; i++) {
    const n = BigInt((next() % 1_000_000) + 1) * BigInt((next() % 1000) + 1);
    const factors = NT.factorize(n);
    let product = 1n;
    let previous = 1n;
    for (const { prime, exponent } of factors) {
      assert.ok(NT.isPrime(prime), `${prime} is not prime`);
      assert.ok(exponent >= 1);
      assert.ok(prime > previous, 'primes must be strictly ascending');
      previous = prime;
      product *= prime ** BigInt(exponent);
    }
    assert.equal(product, n);
  }
});

test('divisors, properDivisors and divisor sums', () => {
  assert.deepEqual(NT.divisors(360).map(String), [
    '1', '2', '3', '4', '5', '6', '8', '9', '10', '12', '15', '18',
    '20', '24', '30', '36', '40', '45', '60', '72', '90', '120', '180', '360',
  ]);
  assert.deepEqual(NT.divisors(-12).map(String), ['1', '2', '3', '4', '6', '12']);
  assert.deepEqual(NT.properDivisors(6).map(String), ['1', '2', '3']);
  assert.deepEqual(NT.properDivisors(1), []);
  assert.equal(NT.divisorCount(360), 24n);
  assert.equal(NT.divisorCount(1), 1n);
  assert.equal(NT.divisorSum(6), 12n);
  assert.equal(NT.divisorSum(6, 0), 4n);
  assert.equal(NT.divisorSum(12, 2), 210n);
  assert.equal(NT.sigma(360), 1170n);
  assert.equal(NT.sigma(100), 217n);
  assert.equal(NT.aliquotSum(6), 6n);
  assert.equal(NT.aliquotSum(12), 16n);
  assert.equal(NT.aliquotSum(1), 0n);
  assert.throws(() => NT.divisors(0), RangeError);
  assert.throws(() => NT.divisorSum(6, -1), RangeError);
});

test('divisor functions match direct enumeration up to 300', () => {
  for (let n = 1; n <= 300; n++) {
    const divisors = naiveDivisors(n);
    assert.deepEqual(NT.divisors(n), divisors, `divisors(${n})`);
    assert.equal(NT.divisorCount(n), BigInt(divisors.length), `tau(${n})`);
    assert.equal(NT.divisorSum(n), divisors.reduce((a, b) => a + b, 0n), `sigma(${n})`);
    assert.equal(NT.divisorSum(n, 2), divisors.reduce((a, b) => a + b * b, 0n), `sigma2(${n})`);
    assert.equal(NT.aliquotSum(n), divisors.reduce((a, b) => a + b, 0n) - BigInt(n));
  }
});

test('multiplicative functions phi, mu, lambda, radical and friends', () => {
  assert.equal(NT.eulerPhi(1), 1n);
  assert.equal(NT.eulerPhi(2), 1n);
  assert.equal(NT.eulerPhi(10), 4n);
  assert.equal(NT.eulerPhi(36), 12n);
  assert.equal(NT.eulerPhi(97), 96n);
  assert.equal(NT.eulerPhi(1000000007n), 1000000006n);
  assert.equal(NT.mobius(1), 1);
  assert.equal(NT.mobius(2), -1);
  assert.equal(NT.mobius(6), 1);
  assert.equal(NT.mobius(12), 0);
  assert.equal(NT.mobius(30), -1);
  assert.equal(NT.mobius(36), 0);
  assert.equal(NT.carmichael(1), 1n);
  assert.equal(NT.carmichael(2), 1n);
  assert.equal(NT.carmichael(4), 2n);
  assert.equal(NT.carmichael(8), 2n);
  assert.equal(NT.carmichael(16), 4n);
  assert.equal(NT.carmichael(15), 4n);
  assert.equal(NT.carmichael(561), 80n);
  assert.equal(NT.carmichael(1000000007n), 1000000006n);
  assert.equal(NT.radical(360), 30n);
  assert.equal(NT.radical(-12), 6n);
  assert.equal(NT.radical(1), 1n);
  assert.equal(NT.isSquareFree(1), true);
  assert.equal(NT.isSquareFree(6), true);
  assert.equal(NT.isSquareFree(12), false);
  assert.equal(NT.isSquareFree(30), true);
  assert.equal(NT.isSquareFree(36), false);
  assert.equal(NT.omega(1), 0);
  assert.equal(NT.omega(360), 3);
  assert.equal(NT.bigOmega(360), 6);
  assert.equal(NT.bigOmega(1), 0);
  assert.equal(NT.liouville(1), 1);
  assert.equal(NT.liouville(2), -1);
  assert.equal(NT.liouville(4), 1);
  assert.equal(NT.liouville(6), 1);
  assert.equal(NT.liouville(12), -1);
  assert.equal(NT.smallestPrimeFactor(360), 2n);
  assert.equal(NT.smallestPrimeFactor(361), 19n);
  assert.equal(NT.smallestPrimeFactor(1000000007n), 1000000007n);
  assert.equal(NT.largestPrimeFactor(360), 5n);
  assert.equal(NT.largestPrimeFactor(361), 19n);
  assert.equal(NT.largestPrimeFactor(-1000000007n), 1000000007n);
});

test('totient and Mobius identities hold numerically', () => {
  for (let n = 1; n <= 120; n++) {
    let coprime = 0;
    for (let k = 1; k <= n; k++) if (NT.gcd(k, n) === 1n) coprime++;
    assert.equal(NT.eulerPhi(n), BigInt(coprime), `phi(${n})`);
  }
  for (let n = 1; n <= 60; n++) {
    let sumPhi = 0n;
    let sumMu = 0;
    for (const d of NT.divisors(n)) {
      sumPhi += NT.eulerPhi(d);
      sumMu += NT.mobius(d);
    }
    assert.equal(sumPhi, BigInt(n), `sum phi divisors of ${n}`);
    assert.equal(sumMu, n === 1 ? 1 : 0, `sum mu divisors of ${n}`);
  }
});

test('Carmichael lambda is the exponent of the unit group', () => {
  for (let n = 2; n <= 60; n++) {
    const lambda = NT.carmichael(n);
    let lcmOrders = 1n;
    for (let a = 1; a < n; a++) {
      if (NT.gcd(a, n) === 1n) {
        const order = NT.multiplicativeOrder(a, n);
        assert.equal(NT.modPow(BigInt(a), lambda, BigInt(n)), 1n, `a=${a} n=${n}`);
        lcmOrders = NT.lcm(lcmOrders, order);
      }
    }
    assert.equal(lambda, lcmOrders, `lambda(${n})`);
    assert.equal(NT.eulerPhi(n) % lambda, 0n, `lambda(${n}) divides phi(${n})`);
  }
});

test('perfect, abundant and deficient numbers', () => {
  for (const n of [6, 28, 496, 8128]) {
    assert.equal(NT.isPerfect(n), true, `${n} should be perfect`);
    assert.equal(NT.isAbundant(n), false);
    assert.equal(NT.isDeficient(n), false);
  }
  assert.equal(NT.isPerfect(1), false);
  assert.equal(NT.isDeficient(1), true);
  assert.equal(NT.isAbundant(12), true);
  assert.equal(NT.isDeficient(8), true);
  assert.equal(NT.isAbundant(945), true); // smallest odd abundant number
  assert.equal(NT.isPerfect(33550336), true);
});

test('factorization formatting', () => {
  assert.equal(NT.formatFactorization(360), '2^3 · 3^2 · 5');
  assert.equal(NT.formatFactorization(-12), '-2^2 · 3');
  assert.equal(NT.formatFactorization(97), '97');
  assert.equal(NT.formatFactorization(1), '1');
  assert.equal(NT.formatFactorization(-1), '-1');
  assert.equal(NT.formatFactorization(0), '0');
  assert.equal(
    NT.factorizationToString(NT.factorize(123456), -1n),
    '-2^6 · 3 · 643',
  );
  assert.throws(() => NT.factorizationToString('not-an-array'), TypeError);
  assert.throws(() => NT.factorizationToString([{ prime: 2n, exponent: 0 }]), RangeError);
});
