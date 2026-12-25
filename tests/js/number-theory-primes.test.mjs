import test from 'node:test';
import assert from 'node:assert/strict';
import * as NT from '../../app/js/core/number-theory.js';

const strings = values => values.map(String);

test('sievePrimes returns all primes up to the limit', () => {
  assert.deepEqual(strings(NT.sievePrimes(0)), []);
  assert.deepEqual(strings(NT.sievePrimes(1)), []);
  assert.deepEqual(strings(NT.sievePrimes(2)), ['2']);
  assert.deepEqual(strings(NT.sievePrimes(30)), ['2', '3', '5', '7', '11', '13', '17', '19', '23', '29']);
  assert.equal(NT.sievePrimes(100).length, 25);
  assert.equal(NT.sievePrimes(100000).length, 9592);
  assert.throws(() => NT.sievePrimes(20_000_001), RangeError);
});

test('isPrime matches a sieve exhaustively up to 20000', () => {
  const limit = 20000;
  const sieve = new Uint8Array(limit + 1).fill(1);
  sieve[0] = 0;
  sieve[1] = 0;
  for (let i = 2; i * i <= limit; i++) {
    if (sieve[i]) for (let j = i * i; j <= limit; j += i) sieve[j] = 0;
  }
  for (let n = 0; n <= limit; n++) {
    assert.equal(NT.isPrime(n), Boolean(sieve[n]), `isPrime(${n})`);
  }
});

test('isPrime classifies small primes, composites and negatives', () => {
  for (const n of [-7, -2, 0, 1, 4, 6, 8, 9, 25, 49, 91, 121, 561, 1105, 1729, 2465, 2821, 6601, 8911]) {
    assert.equal(NT.isPrime(n), false, `${n} should be composite`);
  }
  for (const n of [2, 3, 5, 7, 11, 13, 97, 101, 997, 1009, 7919, 104729, 1299709]) {
    assert.equal(NT.isPrime(n), true, `${n} should be prime`);
  }
});

test('strong probable prime witnesses behave as expected', () => {
  assert.equal(NT.isStrongProbablePrime(2047, 2), true); // strong pseudoprime to base 2
  assert.equal(NT.isStrongProbablePrime(2047, 3), false);
  assert.equal(NT.isStrongProbablePrime(1373653, 2), true);
  assert.equal(NT.isStrongProbablePrime(1373653, 3), true);
  assert.equal(NT.isStrongProbablePrime(1373653, 5), false);
  assert.equal(NT.isStrongProbablePrime(97, 2), true);
  assert.equal(NT.isStrongProbablePrime(2, 1), true);
  assert.equal(NT.isStrongProbablePrime(1, 2), false);
  assert.equal(NT.isStrongProbablePrime(4, 3), false);
  assert.equal(NT.millerRabin(97, [2, 3, 5]), true);
  assert.equal(NT.millerRabin(2047, [2]), false); // small factor 23 is caught first
  assert.equal(NT.millerRabin(341550071728321, [2, 3, 5, 7, 11, 13, 17]), true);
  assert.equal(NT.millerRabin(341550071728321, [2, 3, 5, 7, 11, 13, 17, 19, 23]), false);
});

test('isPrime is deterministic across the full 64-bit range', () => {
  const composites = [
    1373653n,
    25326001n,
    3215031751n,
    2152302898747n,
    3474749660383n,
    341550071728321n,
    3825123056546413051n,
    18446744073709551615n, // 2^64 - 1
    1000000016000000063n, // 1000000007 * 1000000009
  ];
  for (const n of composites) assert.equal(NT.isPrime(n), false, `${n} should be composite`);
  const primes = [
    2305843009213693951n, // 2^61 - 1
    18446744073709551557n, // largest prime below 2^64
    1000000007n,
    1000000009n,
    4294967291n,
  ];
  for (const n of primes) assert.equal(NT.isPrime(n), true, `${n} should be prime`);
});

test('isPrime and Baillie-PSW handle large numbers correctly', () => {
  const mersenne89 = 2n ** 89n - 1n;
  const mersenne127 = 2n ** 127n - 1n;
  const mersenne67 = 2n ** 67n - 1n; // 193707721 * 761838257287
  assert.equal(NT.isPrime(mersenne89), true);
  assert.equal(NT.isPrime(mersenne127), true);
  assert.equal(NT.isPrime(mersenne67), false);
  for (const n of [318665857834031151167461n, 3317044064679887385961981n]) {
    assert.equal(NT.isBailliePswProbablePrime(n), false);
    assert.equal(NT.isPrime(n), false);
    assert.equal(NT.isProbablePrime(n), false);
  }
  assert.equal(NT.isProbablePrime(mersenne127), true);
  assert.equal(NT.isProbablePrime(mersenne127, 0), true);
  assert.equal(NT.isProbablePrime(mersenne127, 5), true);
  assert.equal(NT.isProbablePrime(97), true);
  assert.equal(NT.isProbablePrime(91), false);
  assert.throws(() => NT.isProbablePrime(97, -1), RangeError);
  assert.throws(() => NT.isProbablePrime(97, 1.5), RangeError);
});

test('nextPrime, prevPrime and nthPrime', () => {
  assert.equal(NT.nextPrime(-10), 2n);
  assert.equal(NT.nextPrime(0), 2n);
  assert.equal(NT.nextPrime(1), 2n);
  assert.equal(NT.nextPrime(2), 3n);
  assert.equal(NT.nextPrime(3), 5n);
  assert.equal(NT.nextPrime(100), 101n);
  assert.equal(NT.nextPrime(1000), 1009n);
  assert.equal(NT.nextPrime(10n ** 20n), 100000000000000000039n);

  assert.equal(NT.prevPrime(3), 2n);
  assert.equal(NT.prevPrime(4), 3n);
  assert.equal(NT.prevPrime(5), 3n);
  assert.equal(NT.prevPrime(100), 97n);
  assert.equal(NT.prevPrime(101), 97n);
  assert.throws(() => NT.prevPrime(2), RangeError);
  assert.throws(() => NT.prevPrime(-5), RangeError);

  assert.equal(NT.nthPrime(1), 2n);
  assert.equal(NT.nthPrime(2), 3n);
  assert.equal(NT.nthPrime(3), 5n);
  assert.equal(NT.nthPrime(10), 29n);
  assert.equal(NT.nthPrime(100), 541n);
  assert.equal(NT.nthPrime(1000), 7919n);
  assert.equal(NT.nthPrime(10000), 104729n);
  assert.equal(NT.nthPrime(100000), 1299709n);
  assert.throws(() => NT.nthPrime(0), RangeError);
  assert.throws(() => NT.nthPrime(1_000_001), RangeError);
});

test('Jacobi, Legendre and Kronecker symbols satisfy their identities', () => {
  assert.equal(NT.jacobiSymbol(1001, 9907), -1);
  assert.equal(NT.jacobiSymbol(2, 7), 1);
  assert.equal(NT.jacobiSymbol(3, 7), -1);
  assert.equal(NT.jacobiSymbol(0, 7), 0);
  assert.equal(NT.jacobiSymbol(7, 7), 0);
  assert.equal(NT.jacobiSymbol(5, 1), 1);
  assert.throws(() => NT.jacobiSymbol(1, 0), RangeError);
  assert.throws(() => NT.jacobiSymbol(1, 8), RangeError);
  assert.throws(() => NT.jacobiSymbol(1, -3), RangeError);

  for (const p of [3, 5, 7, 11, 13, 17, 19, 23, 29, 31, 97, 101]) {
    for (let a = -10; a <= 10; a++) {
      const expected = a % p === 0 ? 0 : NT.modPow(BigInt(a), BigInt((p - 1) / 2), BigInt(p)) === 1n ? 1 : -1;
      assert.equal(NT.legendreSymbol(a, p), expected, `legendre(${a}, ${p})`);
    }
    assert.throws(() => NT.legendreSymbol(2, 4), RangeError);
    assert.throws(() => NT.legendreSymbol(2, 9), RangeError);
    assert.throws(() => NT.legendreSymbol(2, 2), RangeError);
  }

  // Multiplicativity of the Jacobi symbol for odd positive moduli.
  const odd = [3, 5, 7, 9, 11, 15, 21, 25, 27, 45, 77];
  for (const m of odd) for (const n of odd) {
    for (const a of [1, 2, 3, 5, 7, 11, -1, -4, 13]) {
      assert.equal(NT.jacobiSymbol(a, m * n), NT.jacobiSymbol(a, m) * NT.jacobiSymbol(a, n) + 0);
    }
  }

  assert.equal(NT.kroneckerSymbol(1, 0), 1);
  assert.equal(NT.kroneckerSymbol(-1, 0), 1);
  assert.equal(NT.kroneckerSymbol(2, 0), 0);
  assert.equal(NT.kroneckerSymbol(2, 4), 0);
  assert.equal(NT.kroneckerSymbol(3, 2), -1);
  assert.equal(NT.kroneckerSymbol(7, 2), 1);
  assert.equal(NT.kroneckerSymbol(5, 4), 1);
  assert.equal(NT.kroneckerSymbol(3, 4), 1);
  assert.equal(NT.kroneckerSymbol(2, 8), 0);
  assert.equal(NT.kroneckerSymbol(3, 8), -1);
  assert.equal(NT.kroneckerSymbol(7, 8), 1);
  assert.equal(NT.kroneckerSymbol(3, -1), 1);
  assert.equal(NT.kroneckerSymbol(-3, -1), -1);
  assert.equal(NT.kroneckerSymbol(7, 15), NT.jacobiSymbol(7, 15));
  for (let n = -12; n <= 24; n++) {
    for (const a of [-5, -2, -1, 0, 1, 2, 3, 4, 5]) {
      const value = NT.kroneckerSymbol(a, n);
      assert.ok(value === -1 || value === 0 || value === 1);
      if (n > 0 && n % 2 === 1) assert.equal(value, NT.jacobiSymbol(a, n));
    }
  }
});
