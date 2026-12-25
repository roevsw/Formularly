import test from 'node:test';
import assert from 'node:assert/strict';
import * as NT from '../../app/js/core/number-theory.js';

test('modPow matches repeated multiplication and handles negative exponents', () => {
  for (let base = -5; base <= 5; base++) {
    for (let exponent = 0; exponent <= 12; exponent++) {
      for (const modulus of [1, 2, 3, 4, 5, 7, 8, 9, 10, 12, 17, 25]) {
        let expected = 1 % modulus;
        for (let i = 0; i < exponent; i++) expected = (expected * base) % modulus;
        expected = ((expected % modulus) + modulus) % modulus;
        assert.equal(NT.modPow(base, exponent, modulus), BigInt(expected), `${base}^${exponent} mod ${modulus}`);
      }
    }
  }
  assert.equal(NT.modPow(2, 10, 1000), 24n);
  assert.equal(NT.modPow(2, -1, 5), 3n);
  assert.equal(NT.modPow(3, -2, 7), 4n);
  assert.equal(NT.modPow(2, 0, 1), 0n);
  assert.equal(NT.modPow(7, 0, 13), 1n);
  assert.equal(NT.modPow(-2, 3, 5), 2n);
  assert.throws(() => NT.modPow(2, 3, 0), RangeError);
  assert.throws(() => NT.modPow(2, -1, 4), RangeError);
});

test('Fermat and Euler congruences hold for large moduli', () => {
  const p = 1000000007n;
  assert.equal(NT.modPow(2n, p - 1n, p), 1n);
  assert.equal(NT.modPow(3n, p - 1n, p), 1n);
  assert.equal(NT.modPow(123456789n, p - 1n, p), 1n);
  assert.equal(NT.modPow(2n, p - 2n, p), NT.modInverse(2n, p));
  const n = 1000000008n;
  assert.equal(NT.gcd(13n, n), 1n);
  assert.equal(NT.modPow(13n, NT.eulerPhi(n), n), 1n);
  assert.equal(NT.modPow(13n, NT.carmichael(n), n), 1n);
});

test('modInverse and tryModInverse', () => {
  assert.equal(NT.modInverse(3, 11), 4n);
  assert.equal(NT.modInverse(-3, 11), 7n);
  assert.throws(() => NT.modInverse(7, 1), RangeError);
  assert.throws(() => NT.modInverse(2, 4), RangeError);
  assert.throws(() => NT.modInverse(0, 5), RangeError);
  assert.throws(() => NT.modInverse(2, 0), RangeError);
  assert.equal(NT.tryModInverse(2, 4), null);
  assert.equal(NT.tryModInverse(2, 1), null);
  assert.equal(NT.tryModInverse(3, 11), 4n);
  assert.throws(() => NT.tryModInverse(3, 0), RangeError);
  for (let m = 2; m <= 60; m++) {
    for (let a = -20; a <= 20; a++) {
      const inverse = NT.tryModInverse(a, m);
      if (NT.gcd(a, m) === 1n) {
        assert.notEqual(inverse, null);
        assert.equal(NT.mod(BigInt(a) * inverse, m), 1n, `${a} * inv mod ${m}`);
      } else {
        assert.equal(inverse, null);
      }
    }
  }
});

test('Chinese remainder theorem handles coprime and non-coprime moduli', () => {
  assert.deepEqual(NT.crt([2n, 3n, 2n], [3n, 5n, 7n]), { value: 23n, modulus: 105n });
  assert.deepEqual(NT.crt([[1n, 4n], [3n, 6n]]), { value: 9n, modulus: 12n });
  assert.deepEqual(NT.crt([{ residue: 5n, modulus: 7n }]), { value: 5n, modulus: 7n });
  assert.deepEqual(NT.crt([], []), { value: 0n, modulus: 1n });
  assert.deepEqual(NT.crt([-1n, 8n], [5n, 6n]), { value: 14n, modulus: 30n });
  assert.throws(() => NT.crt([1n, 2n], [2n, 4n]), RangeError);
  assert.throws(() => NT.crt([1n], [2n, 3n]), RangeError);
  assert.throws(() => NT.crt([1n], [0n]), RangeError);
  assert.throws(() => NT.crt([1n], [-5n]), RangeError);
  assert.throws(() => NT.crt([1]), TypeError);
  assert.throws(() => NT.crt([['bad', 2n]]), TypeError);

  let seed = 7;
  const next = () => {
    seed = (Math.imul(seed, 1103515245) + 12345) & 0x7fffffff;
    return seed;
  };
  for (let trial = 0; trial < 100; trial++) {
    const moduli = [BigInt(next() % 20 + 2), BigInt(next() % 15 + 2), BigInt(next() % 10 + 2)];
    const x = BigInt(next() % 5000);
    const residues = moduli.map(m => NT.mod(x, m));
    const { value, modulus } = NT.crt(residues, moduli);
    assert.equal(modulus, NT.lcm(...moduli));
    assert.ok(value >= 0n && value < modulus);
    for (let i = 0; i < moduli.length; i++) {
      assert.equal(NT.mod(value, moduli[i]), residues[i]);
    }
  }
});

test('binomialModPrime matches exact binomial residues', () => {
  const cases = [[5, 2, 7, 3n], [10, 3, 7, 1n], [1000, 500, 7, null], [10, 0, 7, 1n], [10, 10, 7, 1n], [10, 11, 7, 0n]];
  for (const [n, k, p, expected] of cases) {
    const got = NT.binomialModPrime(n, k, p);
    assert.equal(got, expected ?? NT.mod(NT.binomial(n, k), p), `C(${n},${k}) mod ${p}`);
  }
  for (let n = 0; n <= 40; n++) {
    for (let k = 0; k <= 40; k++) {
      for (const p of [2, 3, 5, 7, 11, 13]) {
        assert.equal(NT.binomialModPrime(n, k, p), NT.mod(NT.binomial(n, k), p));
      }
    }
  }
  assert.throws(() => NT.binomialModPrime(5, 2, 4), RangeError);
  assert.throws(() => NT.binomialModPrime(-1, 2, 7), RangeError);
  assert.throws(() => NT.binomialModPrime(5, -1, 7), RangeError);
});

test('Tonelli-Shanks and modSqrtPrime agree with brute force', () => {
  const primes = [2, 3, 5, 7, 11, 13, 17, 19, 23, 29, 31, 37, 41, 43, 47, 97, 101];
  for (const p of primes) {
    for (let n = 0; n < p; n++) {
      const expected = [];
      for (let x = 0; x < p; x++) if ((x * x - n) % p === 0) expected.push(BigInt(x));
      assert.deepEqual(NT.modSqrtPrime(n, p), expected.sort((a, b) => (a < b ? -1 : a > b ? 1 : 0)), `modSqrtPrime(${n}, ${p})`);
      if (p > 2) {
        const root = NT.tonelliShanks(n, p);
        if (expected.length === 0) assert.equal(root, null);
        else {
          assert.ok(root !== null);
          assert.equal(NT.mod(root * root, p), BigInt(n % p));
        }
      }
    }
  }
  assert.equal(NT.modSqrtPrime(4, 2).length, 1);
  assert.deepEqual(NT.modSqrtPrime(4, 1000003), [2n, 1000001n]);
  assert.throws(() => NT.tonelliShanks(2, 4), RangeError);
  assert.throws(() => NT.tonelliShanks(2, 2), RangeError);
  assert.throws(() => NT.modSqrtPrime(2, 9), RangeError);
});

test('general modSqrt matches brute force for every modulus up to 80', () => {
  for (let m = 1; m <= 80; m++) {
    for (let n = 0; n < m; n++) {
      const expected = [];
      for (let x = 0; x < m; x++) if ((x * x - n) % m === 0) expected.push(BigInt(x));
      const got = NT.modSqrt(n, m);
      assert.deepEqual(got, expected, `modSqrt(${n}, ${m})`);
      for (const root of got) assert.equal(NT.mod(root * root - BigInt(n), m), 0n);
    }
  }
  assert.deepEqual(NT.modSqrt(0, 8), [0n, 4n]);
  assert.deepEqual(NT.modSqrt(1, 8), [1n, 3n, 5n, 7n]);
  assert.deepEqual(NT.modSqrt(4, 8), [2n, 6n]);
  assert.deepEqual(NT.modSqrt(9, 16), [3n, 5n, 11n, 13n]);
  assert.deepEqual(NT.modSqrt(1, 16), [1n, 7n, 9n, 15n]);
  assert.deepEqual(NT.modSqrt(4, 12), [2n, 4n, 8n, 10n]);
  assert.deepEqual(NT.modSqrt(0, 1), [0n]);
  assert.deepEqual(NT.modSqrt(1, 9), [1n, 8n]);
  assert.equal(NT.modSqrt(1, 105).length, 8); // 2^3 roots across 3*5*7
  assert.throws(() => NT.modSqrt(1, 0), RangeError);
  assert.throws(() => NT.modSqrt(1, -5), RangeError);
});

test('quadratic residues and multiplicative order', () => {
  assert.equal(NT.isQuadraticResidue(4, 7), true);
  assert.equal(NT.isQuadraticResidue(3, 7), false);
  assert.equal(NT.isQuadraticResidue(0, 7), true);
  assert.throws(() => NT.isQuadraticResidue(1, 8), RangeError);
  assert.equal(NT.multiplicativeOrder(3, 7), 6n);
  assert.equal(NT.multiplicativeOrder(2, 7), 3n);
  assert.equal(NT.multiplicativeOrder(3, 10), 4n);
  assert.equal(NT.multiplicativeOrder(2, 9), 6n);
  assert.equal(NT.multiplicativeOrder(1, 13), 1n);
  assert.throws(() => NT.multiplicativeOrder(2, 4), RangeError);
  assert.throws(() => NT.multiplicativeOrder(2, 1), RangeError);
  for (let n = 2; n <= 80; n++) {
    for (let a = 1; a < n; a++) {
      if (NT.gcd(a, n) !== 1n) continue;
      let order = 1n;
      while (NT.modPow(a, order, n) !== 1n) order++;
      assert.equal(NT.multiplicativeOrder(a, n), order, `ord_${n}(${a})`);
    }
  }
});

test('primitive roots are complete and valid', () => {
  assert.equal(NT.primitiveRoot(2), 1n);
  assert.deepEqual(NT.primitiveRoots(2), [1n]);
  assert.equal(NT.primitiveRoot(3), 2n);
  assert.equal(NT.primitiveRoot(5), 2n);
  assert.equal(NT.primitiveRoot(7), 3n);
  assert.equal(NT.primitiveRoot(11), 2n);
  assert.equal(NT.primitiveRoot(13), 2n);
  assert.equal(NT.primitiveRoot(17), 3n);
  assert.deepEqual(NT.primitiveRoots(7), [3n, 5n]);
  assert.deepEqual(NT.primitiveRoots(11), [2n, 6n, 7n, 8n]);
  assert.deepEqual(NT.primitiveRoots(13), [2n, 6n, 7n, 11n]);
  for (const p of [3, 5, 7, 11, 13, 17, 19, 23, 29, 31, 37, 41, 43]) {
    const roots = NT.primitiveRoots(p);
    assert.equal(roots.length, Number(NT.eulerPhi(BigInt(p) - 1n)));
    for (const g of roots) {
      assert.equal(NT.multiplicativeOrder(g, p), BigInt(p) - 1n);
      assert.ok(g >= 2n && g < BigInt(p));
    }
  }
  assert.throws(() => NT.primitiveRoot(9), RangeError);
  assert.throws(() => NT.primitiveRoots(15), RangeError);
  assert.throws(() => NT.primitiveRoots(1000003), RangeError);
});

test('discrete logarithms agree with brute force', () => {
  assert.equal(NT.discreteLog(2, 3, 5), 3n);
  assert.equal(NT.discreteLog(3, 2, 7), 2n);
  assert.equal(NT.discreteLog(2, 1, 7), 0n);
  assert.equal(NT.discreteLog(2, 3, 7), null);
  assert.equal(NT.discreteLog(2, 4, 7), 2n);
  assert.equal(NT.discreteLog(2, 6, 13), 5n);
  assert.equal(NT.discreteLog(3, 6, 13), null);
  for (let m = 2; m <= 45; m++) {
    for (let base = 1; base < m; base++) {
      if (NT.gcd(base, m) !== 1n) continue;
      const table = new Map();
      let current = 1;
      for (let x = 0; x < 200; x++) {
        if (!table.has(current)) table.set(current, x);
        current = (current * base) % m;
      }
      for (let target = 0; target < m; target++) {
        const expected = table.has(target) ? BigInt(table.get(target)) : null;
        assert.equal(NT.discreteLog(base, target, m), expected, `dlog ${base}^x=${target} mod ${m}`);
      }
    }
  }
  assert.throws(() => NT.discreteLog(2, 1, 1), RangeError);
  assert.throws(() => NT.discreteLog(2, 1, 4), RangeError);
});

test('linear congruences return all solutions in range', () => {
  assert.deepEqual(NT.linearCongruence(2, 2, 4), { solvable: true, x0: 1n, period: 2n, solutions: [1n, 3n] });
  assert.deepEqual(NT.linearCongruence(3, 1, 7), { solvable: true, x0: 5n, period: 7n, solutions: [5n] });
  assert.deepEqual(NT.linearCongruence(6, 9, 15), { solvable: true, x0: 4n, period: 5n, solutions: [4n, 9n, 14n] });
  assert.deepEqual(NT.linearCongruence(2, 3, 4), { solvable: false, x0: null, period: null, solutions: [] });
  assert.deepEqual(NT.linearCongruence(0, 0, 5).solutions, [0n, 1n, 2n, 3n, 4n]);
  assert.equal(NT.linearCongruence(0, 1, 5).solvable, false);
  for (let m = 1; m <= 30; m++) {
    for (let a = 0; a < m; a++) {
      for (let b = 0; b < m; b++) {
        const result = NT.linearCongruence(a, b, m);
        const expected = [];
        for (let x = 0; x < m; x++) if ((a * x - b) % m === 0) expected.push(BigInt(x));
        assert.deepEqual(result.solutions, expected, `${a}x = ${b} mod ${m}`);
        assert.equal(result.solvable, expected.length > 0);
      }
    }
  }
  assert.throws(() => NT.linearCongruence(1, 1, 0), RangeError);
});

test('modSqrt lifts prime powers and combines them by CRT', () => {
  assert.deepEqual(NT.modSqrt(225n, 729n).map(String), ['15', '228', '258', '471', '501', '714']);
  for (const [base, maxExponent] of [[2n, 7], [3n, 5], [5n, 3]]) {
    for (let exponent = 1; exponent <= maxExponent; exponent++) {
      const modulus = base ** BigInt(exponent);
      const limit = Number(modulus);
      for (let n = 0; n < limit; n++) {
        const brute = [];
        for (let x = 0; x < limit; x++) {
          if ((x * x - n) % limit === 0) brute.push(BigInt(x));
        }
        assert.deepEqual(NT.modSqrt(BigInt(n), modulus), brute, `modSqrt(${n}, ${modulus})`);
      }
    }
  }
  const modulus = 2n ** 10n * 3n ** 4n * 5n ** 2n * 7n ** 2n;
  const residue = NT.mod(12345n * 12345n, modulus);
  const roots = NT.modSqrt(residue, modulus);
  assert.ok(roots.length > 100);
  assert.equal(new Set(roots.map(String)).size, roots.length);
  for (let i = 0; i < roots.length; i++) {
    assert.equal(NT.mod(roots[i] * roots[i] - residue, modulus), 0n);
    if (i > 0) assert.ok(roots[i - 1] < roots[i]);
  }
});
