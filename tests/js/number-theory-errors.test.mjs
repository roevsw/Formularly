import test from 'node:test';
import assert from 'node:assert/strict';
import * as NT from '../../app/js/core/number-theory.js';

test('invalid numeric arguments are rejected with clear errors', () => {
  const calls = [
    () => NT.gcd(1.5, 2),
    () => NT.lcm('12x', 3),
    () => NT.floorDiv(1.5, 2),
    () => NT.floorDiv(1, 0),
    () => NT.mod(1, 0),
    () => NT.divMod(1, 0),
    () => NT.bitLength(-1),
    () => NT.integerSqrt(-1),
    () => NT.integerSqrt(2.5),
    () => NT.integerRoot(8, 0),
    () => NT.integerRoot(8, -2),
    () => NT.integerRoot(-8, 2),
    () => NT.valuation(0, 2),
    () => NT.valuation(6, 1),
    () => NT.reduceFraction(1, 0),
    () => NT.isPerfectSquare(2.2),
    () => NT.isPerfectPower(2.2),
  ];
  for (const call of calls) assert.throws(call, (error) => error instanceof RangeError || error instanceof TypeError);
});

test('prime and factorization domain errors', () => {
  assert.throws(() => NT.sievePrimes(20_000_001), RangeError);
  assert.throws(() => NT.isPrime(1.5), RangeError);
  assert.throws(() => NT.isPrime('abc'), TypeError);
  assert.throws(() => NT.prevPrime(2), RangeError);
  assert.throws(() => NT.prevPrime(-7), RangeError);
  assert.throws(() => NT.nthPrime(0), RangeError);
  assert.throws(() => NT.nthPrime(1_000_001), RangeError);
  assert.throws(() => NT.isProbablePrime(97, -1), RangeError);
  assert.throws(() => NT.isProbablePrime(97, 0.5), RangeError);
  assert.throws(() => NT.jacobiSymbol(1, 0), RangeError);
  assert.throws(() => NT.jacobiSymbol(1, 8), RangeError);
  assert.throws(() => NT.jacobiSymbol(1, -3), RangeError);
  assert.throws(() => NT.legendreSymbol(2, 2), RangeError);
  assert.throws(() => NT.legendreSymbol(2, 9), RangeError);
  assert.throws(() => NT.factorize(0), RangeError);
  assert.throws(() => NT.factorize(1000000007n * 1000000009n, { maxSteps: 10 }), RangeError);
  assert.throws(() => NT.factorize(360, { maxSteps: 0 }), RangeError);
  assert.throws(() => NT.factorize(360, { maxSteps: 1.5 }), RangeError);
  assert.equal(NT.factorize(360, { maxSteps: 1 }).length, 3);
  assert.throws(() => NT.factorizationToString('nope'), TypeError);
  assert.throws(() => NT.factorizationToString([{ prime: 2n, exponent: 0 }]), RangeError);
  assert.throws(() => NT.divisors(0), RangeError);
  assert.throws(() => NT.properDivisors(0), RangeError);
  assert.throws(() => NT.divisorCount(0), RangeError);
  assert.throws(() => NT.divisorSum(0), RangeError);
  assert.throws(() => NT.divisorSum(6, -1), RangeError);
  assert.throws(() => NT.aliquotSum(0), RangeError);
  assert.throws(() => NT.isPerfect(0), RangeError);
  assert.throws(() => NT.isAbundant(0), RangeError);
  assert.throws(() => NT.isDeficient(0), RangeError);
  assert.throws(() => NT.radical(0), RangeError);
  assert.throws(() => NT.mobius(0), RangeError);
  assert.throws(() => NT.eulerPhi(0), RangeError);
  assert.throws(() => NT.carmichael(0), RangeError);
  assert.throws(() => NT.isSquareFree(0), RangeError);
  assert.throws(() => NT.omega(0), RangeError);
  assert.throws(() => NT.bigOmega(0), RangeError);
  assert.throws(() => NT.liouville(0), RangeError);
  assert.throws(() => NT.smallestPrimeFactor(1), RangeError);
  assert.throws(() => NT.smallestPrimeFactor(-1), RangeError);
  assert.throws(() => NT.largestPrimeFactor(1), RangeError);
});

test('modular arithmetic domain errors', () => {
  assert.throws(() => NT.modPow(2, 3, 0), RangeError);
  assert.throws(() => NT.modPow(2, -1, 4), RangeError);
  assert.throws(() => NT.modInverse(0, 5), RangeError);
  assert.throws(() => NT.modInverse(2, 4), RangeError);
  assert.throws(() => NT.modInverse(2, 0), RangeError);
  assert.throws(() => NT.modInverse(2, 1), RangeError);
  assert.throws(() => NT.tryModInverse(2, 0), RangeError);
  assert.throws(() => NT.crt([1n], [2n, 3n]), RangeError);
  assert.throws(() => NT.crt([1n], [0n]), RangeError);
  assert.throws(() => NT.crt([1n], [-2n]), RangeError);
  assert.throws(() => NT.crt([1n, 2n], [2n, 4n]), RangeError);
  assert.throws(() => NT.crt([1]), TypeError);
  assert.throws(() => NT.crt([['x', 2n]]), TypeError);
  assert.throws(() => NT.crt([{ residue: 1n }]), TypeError);
  assert.throws(() => NT.binomialModPrime(5, 2, 4), RangeError);
  assert.throws(() => NT.binomialModPrime(5, 2, 1), RangeError);
  assert.throws(() => NT.binomialModPrime(-1, 2, 7), RangeError);
  assert.throws(() => NT.binomialModPrime(5, -1, 7), RangeError);
  assert.throws(() => NT.tonelliShanks(2, 2), RangeError);
  assert.throws(() => NT.tonelliShanks(2, 4), RangeError);
  assert.throws(() => NT.tonelliShanks(2, 9), RangeError);
  assert.deepEqual(NT.modSqrtPrime(2, 2), [0n]);
  assert.throws(() => NT.modSqrtPrime(2, 9), RangeError);
  assert.throws(() => NT.modSqrt(1, 0), RangeError);
  assert.throws(() => NT.modSqrt(1, -5), RangeError);
  assert.throws(() => NT.isQuadraticResidue(1, 2), RangeError);
  assert.throws(() => NT.isQuadraticResidue(1, 9), RangeError);
  assert.throws(() => NT.multiplicativeOrder(2, 4), RangeError);
  assert.throws(() => NT.multiplicativeOrder(2, 1), RangeError);
  assert.throws(() => NT.multiplicativeOrder(2, 0), RangeError);
  assert.throws(() => NT.primitiveRoot(9), RangeError);
  assert.throws(() => NT.primitiveRoot(1), RangeError);
  assert.throws(() => NT.primitiveRoots(15), RangeError);
  assert.throws(() => NT.primitiveRoots(1_000_003), RangeError);
  assert.throws(() => NT.discreteLog(2, 1, 1), RangeError);
  assert.throws(() => NT.discreteLog(2, 1, 4), RangeError);
  assert.throws(() => NT.linearCongruence(1, 1, 0), RangeError);
  assert.throws(() => NT.linearCongruence(1, 1, -5), RangeError);
});

test('combinatorics domain errors and guards', () => {
  assert.throws(() => NT.factorial(-1), RangeError);
  assert.throws(() => NT.factorial(100001), RangeError);
  assert.throws(() => NT.factorial(1.5), RangeError);
  assert.throws(() => NT.doubleFactorial(-2), RangeError);
  assert.throws(() => NT.doubleFactorial(100001), RangeError);
  assert.throws(() => NT.subfactorial(-1), RangeError);
  assert.throws(() => NT.subfactorial(100001), RangeError);
  assert.throws(() => NT.binomial(-1, 1000001), RangeError);
  assert.throws(() => NT.binomial(3000003, 1500001), RangeError);
  assert.throws(() => NT.permutations(-1, 2), RangeError);
  assert.throws(() => NT.permutations(2, -1), RangeError);
  assert.throws(() => NT.permutations(2000001, 1000001), RangeError);
  assert.throws(() => NT.multinomial(1, -1), RangeError);
  assert.throws(() => NT.catalan(-1), RangeError);
  assert.throws(() => NT.catalan(100001), RangeError);
  assert.throws(() => NT.fibonacci(1_000_001), RangeError);
  assert.throws(() => NT.fibonacci(-1_000_001), RangeError);
  assert.throws(() => NT.lucas(1_000_001), RangeError);
  assert.throws(() => NT.stirlingFirstKind(-1, 1), RangeError);
  assert.throws(() => NT.stirlingSecondKind(1, -1), RangeError);
  assert.throws(() => NT.stirlingSecondKind(1001, 2), RangeError);
  assert.throws(() => NT.bell(-1), RangeError);
  assert.throws(() => NT.bell(2001), RangeError);
  assert.throws(() => NT.partition(-1), RangeError);
  assert.throws(() => NT.partition(10001), RangeError);
  assert.throws(() => NT.bernoulli(-1), RangeError);
  assert.throws(() => NT.bernoulli(301), RangeError);
});

test('rational and continued fraction domain errors', () => {
  assert.throws(() => NT.parseDecimalFraction(''), SyntaxError);
  assert.throws(() => NT.parseDecimalFraction('1.2.3'), SyntaxError);
  assert.throws(() => NT.parseDecimalFraction('1e'), SyntaxError);
  assert.throws(() => NT.parseDecimalFraction('1e100001'), RangeError);
  assert.throws(() => NT.parseDecimalFraction(NaN), RangeError);
  assert.throws(() => NT.parseDecimalFraction({}), TypeError);
  assert.throws(() => NT.continuedFraction(1, 0), RangeError);
  assert.throws(() => NT.fromContinuedFraction([]), RangeError);
  assert.throws(() => NT.fromContinuedFraction('1,2'), RangeError);
  assert.throws(() => NT.fromContinuedFraction([1, 0]), RangeError);
  assert.throws(() => NT.convergents('1,2'), TypeError);
  assert.throws(() => NT.bestRationalApproximation(1, 0, 5), RangeError);
  assert.throws(() => NT.bestRationalApproximation(1, 2, 0), RangeError);
  assert.throws(() => NT.bestRationalApproximation(1, 2, -3), RangeError);
  assert.throws(() => NT.rationalReconstruction(1, 1, 10, 10), RangeError);
  assert.throws(() => NT.rationalReconstruction(1, 100, 0, 10), RangeError);
  assert.throws(() => NT.rationalReconstruction(1, 100, 10, 0), RangeError);
});

test('inputs may be passed as integer strings or safe numbers', () => {
  assert.equal(NT.gcd('48', 18), 6n);
  assert.equal(NT.isPrime('97'), true);
  assert.equal(NT.factorize('360').length, 3);
  assert.equal(NT.eulerPhi('36'), 12n);
  assert.equal(NT.binomial('10', '3'), 120n);
  assert.equal(NT.modPow('2', '10', '1000'), 24n);
  assert.equal(NT.fibonacci('10'), 55n);
  assert.deepEqual(NT.continuedFraction('415', '93').map(String), ['4', '2', '6', '7']);
  assert.deepEqual(NT.parseDecimalFraction('0.25'), { numerator: 1n, denominator: 4n });
});
