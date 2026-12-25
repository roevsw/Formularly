import test from 'node:test';
import assert from 'node:assert/strict';
import * as NT from '../../app/js/core/number-theory.js';

test('factorial and double factorial', () => {
  assert.equal(NT.factorial(0), 1n);
  assert.equal(NT.factorial(1), 1n);
  assert.equal(NT.factorial(5), 120n);
  assert.equal(NT.factorial(10), 3628800n);
  assert.equal(NT.factorial(20), 2432902008176640000n);
  assert.equal(
    NT.factorial(100).toString(),
    '93326215443944152681699238856266700490715968264381621468592963895217599993229915608941463976156518286253697920827223758251185210916864000000000000000000000000',
  );
  assert.equal(NT.factorial(1000).toString().length, 2568);
  assert.throws(() => NT.factorial(-1), RangeError);
  assert.throws(() => NT.factorial(100001), RangeError);
  assert.throws(() => NT.factorial(2.5), RangeError);

  assert.equal(NT.doubleFactorial(-1), 1n);
  assert.equal(NT.doubleFactorial(0), 1n);
  assert.equal(NT.doubleFactorial(1), 1n);
  assert.equal(NT.doubleFactorial(5), 15n);
  assert.equal(NT.doubleFactorial(6), 48n);
  assert.equal(NT.doubleFactorial(9), 945n);
  assert.equal(NT.doubleFactorial(10), 3840n);
  assert.throws(() => NT.doubleFactorial(-2), RangeError);
});

test('binomial coefficients, permutations and multinomials', () => {
  assert.equal(NT.binomial(10, 3), 120n);
  assert.equal(NT.binomial(10, 0), 1n);
  assert.equal(NT.binomial(10, 10), 1n);
  assert.equal(NT.binomial(10, -1), 0n);
  assert.equal(NT.binomial(10, 11), 0n);
  assert.equal(NT.binomial(52, 5), 2598960n);
  assert.equal(NT.binomial(100, 50), 100891344545564193334812497256n);
  assert.equal(NT.binomial(-1, 3), -1n);
  assert.equal(NT.binomial(-1, 4), 1n);
  assert.equal(NT.binomial(-2, 3), -4n);
  assert.equal(NT.binomial(-2, 0), 1n);
  assert.throws(() => NT.binomial(-1, 1000001), RangeError);

  assert.equal(NT.permutations(5, 2), 20n);
  assert.equal(NT.permutations(5, 0), 1n);
  assert.equal(NT.permutations(5, 5), 120n);
  assert.equal(NT.permutations(5, 6), 0n);
  assert.equal(NT.permutations(10, 3), 720n);
  assert.equal(NT.permutations(52, 5), 311875200n);
  assert.throws(() => NT.permutations(-1, 2), RangeError);
  assert.throws(() => NT.permutations(5, -1), RangeError);

  assert.equal(NT.multinomial(2, 1, 1), 12n);
  assert.equal(NT.multinomial(1, 1, 1, 1), 24n);
  assert.equal(NT.multinomial(3, 2), 10n);
  assert.equal(NT.multinomial(5), 1n);
  assert.equal(NT.multinomial(), 1n);
  assert.throws(() => NT.multinomial(1, -1), RangeError);
});

test('Pascal identities and closed forms', () => {
  for (let n = 0; n <= 30; n++) {
    let rowSum = 0n;
    let alternating = 0n;
    for (let k = 0; k <= n; k++) {
      const value = NT.binomial(n, k);
      assert.equal(value, NT.binomial(n, n - k));
      assert.equal(value, NT.permutations(n, k) / NT.factorial(k));
      rowSum += value;
      alternating += k % 2 === 0 ? value : -value;
      if (n > 0 && k > 0) {
        assert.equal(value, NT.binomial(n - 1, k - 1) + NT.binomial(n - 1, k));
      }
    }
    assert.equal(rowSum, 2n ** BigInt(n));
    assert.equal(alternating, n === 0 ? 1n : 0n);
  }
});

test('Catalan, derangement and sequence values', () => {
  const catalans = [1n, 1n, 2n, 5n, 14n, 42n, 132n, 429n, 1430n, 4862n, 16796n, 58786n, 208012n];
  for (let n = 0; n < catalans.length; n++) {
    assert.equal(NT.catalan(n), catalans[n], `Catalan(${n})`);
  }
  assert.equal(NT.catalan(20), 6564120420n);
  for (let n = 0; n <= 25; n++) {
    assert.equal(NT.catalan(n), NT.binomial(2 * n, n) - NT.binomial(2 * n, n + 1));
  }

  const derangements = [1n, 0n, 1n, 2n, 9n, 44n, 265n, 1854n, 14833n, 133496n, 1334961n];
  for (let n = 0; n < derangements.length; n++) {
    assert.equal(NT.subfactorial(n), derangements[n], `!${n}`);
    assert.equal(NT.derangements(n), derangements[n]);
  }
  for (let n = 1; n <= 30; n++) {
    const expected = BigInt(n) * NT.subfactorial(n - 1) + (n % 2 === 0 ? 1n : -1n);
    assert.equal(NT.subfactorial(n), expected, `derangement recurrence at ${n}`);
  }
});

test('Fibonacci and Lucas numbers', () => {
  const fib = [0n, 1n, 1n, 2n, 3n, 5n, 8n, 13n, 21n, 34n, 55n];
  for (let n = 0; n < fib.length; n++) assert.equal(NT.fibonacci(n), fib[n]);
  assert.equal(NT.fibonacci(20), 6765n);
  assert.equal(NT.fibonacci(50), 12586269025n);
  assert.equal(NT.fibonacci(100), 354224848179261915075n);
  assert.equal(NT.fibonacci(200), 280571172992510140037611932413038677189525n);
  assert.equal(NT.fibonacci(0), 0n);
  assert.equal(NT.fibonacci(-1), 1n);
  assert.equal(NT.fibonacci(-2), -1n);
  assert.equal(NT.fibonacci(-9), 34n);
  assert.equal(NT.fibonacci(-10), -55n);
  assert.throws(() => NT.fibonacci(1_000_001), RangeError);

  const lucas = [2n, 1n, 3n, 4n, 7n, 11n, 18n, 29n, 47n, 76n, 123n];
  for (let n = 0; n < lucas.length; n++) assert.equal(NT.lucas(n), lucas[n], `L_${n}`);
  assert.equal(NT.lucas(20), 15127n);
  assert.equal(NT.lucas(100), 792070839848372253127n);
  assert.equal(NT.lucas(-1), -1n);
  assert.equal(NT.lucas(-2), 3n);
  assert.equal(NT.lucas(-3), -4n);
  assert.equal(NT.lucas(-4), 7n);
  assert.throws(() => NT.lucas(-1_000_001), RangeError);

  let a = 0n;
  let b = 1n;
  for (let n = 0; n <= 100; n++) {
    assert.equal(NT.fibonacci(n), a);
    const next = a + b;
    a = b;
    b = next;
    const fn = NT.fibonacci(n);
    const fn1 = NT.fibonacci(n + 1);
    const fn2 = NT.fibonacci(n + 2);
    assert.equal(fn2, fn1 + fn);
    const sign = n % 2 === 0 ? 1n : -1n;
    assert.equal(fn1 * fn1 - fn * fn2, sign);
    assert.equal(NT.fibonacci(2 * n), fn * NT.lucas(n));
    if (n >= 1) assert.equal(NT.lucas(n), NT.fibonacci(n - 1) + NT.fibonacci(n + 1));
    assert.equal(NT.lucas(n) ** 2n - 5n * fn ** 2n, 4n * sign);
  }
});

test('Stirling numbers and Bell numbers', () => {
  assert.deepEqual([1, 2, 3, 4, 5].map(k => NT.stirlingSecondKind(5, k).toString()), ['1', '15', '25', '10', '1']);
  assert.equal(NT.stirlingSecondKind(10, 5), 42525n);
  assert.equal(NT.stirlingSecondKind(10, 3), 9330n);
  assert.equal(NT.stirlingSecondKind(7, 4), 350n);
  assert.equal(NT.stirlingSecondKind(0, 0), 1n);
  assert.equal(NT.stirlingSecondKind(5, 0), 0n);
  assert.equal(NT.stirlingSecondKind(5, 6), 0n);

  const signedFirst = [0n, 24n, -50n, 35n, -10n, 1n];
  for (let k = 1; k <= 5; k++) assert.equal(NT.stirlingFirstKind(5, k), signedFirst[k], `s(5,${k})`);
  assert.deepEqual([1, 2, 3, 4, 5, 6].map(k => NT.stirlingFirstKind(6, k).toString()), ['-120', '274', '-225', '85', '-15', '1']);
  assert.equal(NT.stirlingFirstKind(0, 0), 1n);
  assert.equal(NT.stirlingFirstKind(6, 0), 0n);

  for (let n = 0; n <= 12; n++) {
    let sum = 0n;
    for (let k = 0; k <= n; k++) sum += NT.stirlingSecondKind(n, k);
    assert.equal(sum, NT.bell(n), `Bell(${n}) from Stirling numbers`);
  }
  const bells = [1n, 1n, 2n, 5n, 15n, 52n, 203n, 877n, 4140n, 21147n, 115975n, 678570n, 4213597n];
  for (let n = 0; n < bells.length; n++) assert.equal(NT.bell(n), bells[n], `B_${n}`);
  assert.equal(NT.bell(15), 1382958545n);
  assert.equal(NT.bell(20), 51724158235372n);

  // Signed first-kind Stirling numbers expand falling factorials.
  for (let n = 0; n <= 8; n++) {
    let value = 0n;
    for (let k = 0; k <= n; k++) value += NT.stirlingFirstKind(n, k) * 3n ** BigInt(k);
    let falling = 1n;
    for (let j = 0; j < n; j++) falling *= 3n - BigInt(j);
    assert.equal(value, falling, `falling factorial expansion at n=${n}`);
  }
});

test('integer partitions and Bernoulli numbers', () => {
  const partitions = [1n, 1n, 2n, 3n, 5n, 7n, 11n, 15n, 22n, 30n, 42n];
  for (let n = 0; n < partitions.length; n++) assert.equal(NT.partition(n), partitions[n], `p(${n})`);
  assert.equal(NT.partition(20), 627n);
  assert.equal(NT.partition(50), 204226n);
  assert.equal(NT.partition(100), 190569292n);
  assert.equal(NT.partition(200), 3972999029388n);
  assert.equal(NT.partition(500), 2300165032574323995027n);
  assert.equal(NT.partition(1000), 24061467864032622473692149727991n);
  assert.throws(() => NT.partition(-1), RangeError);

  const expected = new Map([
    [0, [1n, 1n]],
    [1, [-1n, 2n]],
    [2, [1n, 6n]],
    [4, [-1n, 30n]],
    [6, [1n, 42n]],
    [8, [-1n, 30n]],
    [10, [5n, 66n]],
    [12, [-691n, 2730n]],
    [14, [7n, 6n]],
    [16, [-3617n, 510n]],
    [18, [43867n, 798n]],
    [20, [-174611n, 330n]],
  ]);
  for (const [n, [num, den]] of expected) {
    assert.deepEqual(NT.bernoulli(n), { numerator: num, denominator: den }, `B_${n}`);
  }
  for (const n of [3, 5, 7, 9, 11, 13, 15, 17, 19, 21, 23, 25]) {
    assert.deepEqual(NT.bernoulli(n), { numerator: 0n, denominator: 1n }, `B_${n} is zero`);
  }

  // Sum_{k=0}^{m} C(m+1, k) B_k = 0 for m >= 1.
  for (let m = 1; m <= 10; m++) {
    let numerator = 0n;
    let denominator = 1n;
    for (let k = 0; k <= m; k++) {
      const b = NT.bernoulli(k);
      const term = NT.binomial(m + 1, k);
      numerator = numerator * b.denominator + term * b.numerator * denominator;
      denominator *= b.denominator;
      const g = NT.gcd(numerator, denominator);
      numerator /= g;
      denominator /= g;
    }
    assert.equal(numerator, 0n, `Bernoulli identity at m=${m}`);
  }
  assert.throws(() => NT.bernoulli(-1), RangeError);
  assert.throws(() => NT.bernoulli(301), RangeError);
});
