import test from 'node:test';
import assert from 'node:assert/strict';
import * as NT from '../../app/js/core/number-theory.js';

test('parseDecimalFraction converts decimal text exactly', () => {
  assert.deepEqual(NT.parseDecimalFraction('0.1'), { numerator: 1n, denominator: 10n });
  assert.deepEqual(NT.parseDecimalFraction('0.300'), { numerator: 3n, denominator: 10n });
  assert.deepEqual(NT.parseDecimalFraction('-1.25'), { numerator: -5n, denominator: 4n });
  assert.deepEqual(NT.parseDecimalFraction('1e-3'), { numerator: 1n, denominator: 1000n });
  assert.deepEqual(NT.parseDecimalFraction('2.5e2'), { numerator: 250n, denominator: 1n });
  assert.deepEqual(NT.parseDecimalFraction('.5'), { numerator: 1n, denominator: 2n });
  assert.deepEqual(NT.parseDecimalFraction('2.'), { numerator: 2n, denominator: 1n });
  assert.deepEqual(NT.parseDecimalFraction('+001.2500'), { numerator: 5n, denominator: 4n });
  assert.deepEqual(NT.parseDecimalFraction('0'), { numerator: 0n, denominator: 1n });
  assert.deepEqual(NT.parseDecimalFraction('-0.000'), { numerator: 0n, denominator: 1n });
  assert.deepEqual(NT.parseDecimalFraction(' 3.5 '), { numerator: 7n, denominator: 2n });
  assert.deepEqual(NT.parseDecimalFraction(0.125), { numerator: 1n, denominator: 8n });
  assert.deepEqual(NT.parseDecimalFraction(12n), { numerator: 12n, denominator: 1n });
  for (const bad of ['', '1,5', 'abc', '1e', '.', '1.2.3', '--1']) {
    assert.throws(() => NT.parseDecimalFraction(bad), SyntaxError, bad);
  }
  assert.throws(() => NT.parseDecimalFraction(Infinity), RangeError);
  assert.throws(() => NT.parseDecimalFraction(NaN), RangeError);
  assert.throws(() => NT.parseDecimalFraction({}), TypeError);
  assert.throws(() => NT.parseDecimalFraction('1e100001'), RangeError);
});

test('continuedFraction gives canonical simple continued fractions', () => {
  assert.deepEqual(NT.continuedFraction(415, 93).map(String), ['4', '2', '6', '7']);
  assert.deepEqual(NT.continuedFraction(355, 113).map(String), ['3', '7', '16']);
  assert.deepEqual(NT.continuedFraction(22, 7).map(String), ['3', '7']);
  assert.deepEqual(NT.continuedFraction(3, 2).map(String), ['1', '2']);
  assert.deepEqual(NT.continuedFraction(-3, 2).map(String), ['-2', '2']);
  assert.deepEqual(NT.continuedFraction(3, -2).map(String), ['-2', '2']);
  assert.deepEqual(NT.continuedFraction(5, 5).map(String), ['1']);
  assert.deepEqual(NT.continuedFraction(0, 7).map(String), ['0']);
  assert.deepEqual(NT.continuedFraction(8, 5).map(String), ['1', '1', '1', '2']);
  assert.throws(() => NT.continuedFraction(1, 0), RangeError);

  // Every non-integer canonical expansion ends in a term greater than 1.
  for (let n = -30; n <= 30; n++) {
    for (let d = 1; d <= 30; d++) {
      const terms = NT.continuedFraction(n, d);
      if (terms.length > 1) assert.ok(terms.at(-1) > 1n, `${n}/${d}`);
      assert.equal(terms[0], NT.floorDiv(n, d));
    }
  }
});

test('fromContinuedFraction and convergents invert the expansion', () => {
  assert.deepEqual(NT.fromContinuedFraction([4, 2, 6, 7]), { numerator: 415n, denominator: 93n });
  assert.deepEqual(NT.fromContinuedFraction([0]), { numerator: 0n, denominator: 1n });
  assert.deepEqual(NT.fromContinuedFraction([-2, 2]), { numerator: -3n, denominator: 2n });
  assert.deepEqual(NT.fromContinuedFraction([3, 7, 16]), { numerator: 355n, denominator: 113n });
  assert.throws(() => NT.fromContinuedFraction([]), RangeError);
  assert.throws(() => NT.fromContinuedFraction('3,7'), RangeError);
  assert.throws(() => NT.fromContinuedFraction([1, 0]), RangeError);

  assert.deepEqual(NT.convergents([4, 2, 6, 7]), [
    { numerator: 4n, denominator: 1n },
    { numerator: 9n, denominator: 2n },
    { numerator: 58n, denominator: 13n },
    { numerator: 415n, denominator: 93n },
  ]);
  for (let n = -40; n <= 40; n++) {
    for (let d = 5; d <= 40; d++) {
      const terms = NT.continuedFraction(n, d);
      const value = NT.fromContinuedFraction(terms);
      const reduced = NT.reduceFraction(n, d);
      assert.deepEqual(value, reduced, `reconstructed ${n}/${d}`);
      const conv = NT.convergents(terms);
      assert.equal(conv.length, terms.length);
      assert.deepEqual(conv.at(-1), reduced);
    }
  }
});

test('bestRationalApproximation is optimal over bounded denominators', () => {
  assert.deepEqual(NT.bestRationalApproximation(3, 7, 5), { numerator: 2n, denominator: 5n });
  assert.deepEqual(NT.bestRationalApproximation(3, 7, 7), { numerator: 3n, denominator: 7n });
  assert.deepEqual(NT.bestRationalApproximation(3, 7, 100), { numerator: 3n, denominator: 7n });
  assert.deepEqual(NT.bestRationalApproximation(355, 113, 112), { numerator: 333n, denominator: 106n });
  assert.deepEqual(NT.bestRationalApproximation(355, 113, 113), { numerator: 355n, denominator: 113n });
  assert.deepEqual(NT.bestRationalApproximation(1, 3, 2), { numerator: 1n, denominator: 2n });
  assert.deepEqual(NT.bestRationalApproximation(-5, 4, 1), { numerator: -1n, denominator: 1n });
  assert.deepEqual(NT.bestRationalApproximation(1, 2, 1), { numerator: 0n, denominator: 1n });
  assert.deepEqual(NT.bestRationalApproximation(1, 2, 2), { numerator: 1n, denominator: 2n });
  assert.throws(() => NT.bestRationalApproximation(1, 0, 5), RangeError);
  assert.throws(() => NT.bestRationalApproximation(1, 2, 0), RangeError);

  // Exhaustive check against brute force on a bounded grid.
  for (let d = 1; d <= 18; d++) {
    for (let n = -25; n <= 25; n++) {
      for (let bound = 1; bound <= 12; bound++) {
        const got = NT.bestRationalApproximation(n, d, bound);
        const gp = Number(got.numerator);
        const gq = Number(got.denominator);
        assert.ok(gq >= 1 && gq <= bound);
        let bestErr = null;
        for (let q = 1; q <= bound; q++) {
          for (let p = -80; p <= 80; p++) {
            const errNum = Math.abs(n * q - d * p);
            if (bestErr === null || errNum * bestErr.q < bestErr.errNum * q) {
              bestErr = { q, errNum };
            }
          }
        }
        const gotErr = Math.abs(n * gq - d * gp);
        assert.ok(gotErr * bestErr.q <= bestErr.errNum * gq, `best approx ${n}/${d} bound ${bound}`);
      }
    }
  }
});

test('rationalReconstruction recovers bounded fractions', () => {
  const m = 10007n;
  const residue = NT.mod(3n * NT.modInverse(7n, m), m);
  assert.deepEqual(NT.rationalReconstruction(residue, m, 100n, 100n), { numerator: 3n, denominator: 7n });
  assert.deepEqual(NT.rationalReconstruction(0n, m, 100n, 100n), { numerator: 0n, denominator: 1n });
  assert.deepEqual(NT.rationalReconstruction(1n, m, 1n, 1n), { numerator: 1n, denominator: 1n });
  assert.equal(NT.rationalReconstruction(2n, m, 1n, 1n), null);
  assert.equal(NT.rationalReconstruction(1234n, 10007n, 10n, 10n), null);

  let state = 2025;
  const next = () => {
    state = (Math.imul(state, 48271) + 11) >>> 0;
  };
  const modulus = 1000003n;
  for (let i = 0; i < 300; i++) {
    state = (Math.imul(state, 48271) + 11) % 2147483647;
    let numerator = BigInt(state % 400) - 200n;
    state = (Math.imul(state, 48271) + 11) % 2147483647;
    const denominator = BigInt(state % 200) + 1n;
    if (NT.gcd(numerator, denominator) !== 1n) continue;
    const value = NT.mod(numerator * NT.modInverse(denominator, modulus), modulus);
    const got = NT.rationalReconstruction(value, modulus, 200n, 200n);
    assert.deepEqual(got, { numerator, denominator }, `reconstruct ${numerator}/${denominator}`);
  }
  assert.throws(() => NT.rationalReconstruction(1n, 1n, 10n, 10n), RangeError);
  assert.throws(() => NT.rationalReconstruction(1n, 100n, 0n, 10n), RangeError);
  assert.throws(() => NT.rationalReconstruction(1n, 100n, 10n, 0n), RangeError);
});
