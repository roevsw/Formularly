import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import statisticsDefault, * as S from '../../app/js/core/statistics.js';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const CORE_DIR = path.resolve(HERE, '../../app/js/core');

function close(actual, expected, tol = 1e-12, label = '') {
  if (expected === 0) {
    assert.ok(Math.abs(actual) <= tol, `${label}: expected 0, got ${actual}`);
    return;
  }
  const err = Math.abs(actual - expected) / Math.abs(expected);
  assert.ok(err <= tol, `${label}: expected ${expected}, got ${actual} (relative error ${err.toExponential(2)})`);
}

function closeAbs(actual, expected, tol = 1e-12, label = '') {
  assert.ok(Math.abs(actual - expected) <= tol, `${label}: expected ${expected}, got ${actual}`);
}

function throwsStat(fn, pattern) {
  assert.throws(fn, err => {
    assert.equal(err.name, 'StatisticsError');
    assert.ok(err instanceof S.StatisticsError);
    if (pattern) assert.match(err.message, pattern);
    return true;
  });
}

// Reference values shared with the Python test suite (tests/statistics-fixtures.json).
const FIXTURES = JSON.parse(
  fs.readFileSync(path.join(HERE, '..', 'statistics-fixtures.json'), 'utf8'),
).cases;

const FIXTURE_FUNCS = {
  normal: [S.normalPdf, S.normalCdf, S.normalSf, S.normalInvCdf],
  binomial: [S.binomialPmf, S.binomialCdf, S.binomialSf, S.binomialInvCdf],
  poisson: [S.poissonPmf, S.poissonCdf, S.poissonSf, S.poissonInvCdf],
  geometric: [S.geometricPmf, S.geometricCdf, S.geometricSf, S.geometricInvCdf],
  hypergeometric: [S.hypergeometricPmf, S.hypergeometricCdf, S.hypergeometricSf, S.hypergeometricInvCdf],
  chi2: [S.chiSquarePdf, S.chiSquareCdf, S.chiSquareSf, S.chiSquareInvCdf],
  t: [S.studentTPdf, S.studentTCdf, S.studentTSf, S.studentTInvCdf],
  exponential: [S.exponentialPdf, S.exponentialCdf, S.exponentialSf, S.exponentialInvCdf],
  uniform: [S.uniformPdf, S.uniformCdf, S.uniformSf, S.uniformInvCdf],
  lognormal: [S.logNormalPdf, S.logNormalCdf, S.logNormalSf, S.logNormalInvCdf],
  beta: [S.betaPdf, S.betaCdf, S.betaSf, S.betaInvCdf],
  gamma: [S.gammaPdf, S.gammaCdf, S.gammaSf, S.gammaInvCdf],
  f: [S.fPdf, S.fCdf, S.fSf, S.fInvCdf],
  nbinom: [S.negativeBinomialPmf, S.negativeBinomialCdf, S.negativeBinomialSf, S.negativeBinomialInvCdf],
};

// ---------------------------------------------------------------------------
// Public surface and dispatcher
// ---------------------------------------------------------------------------

test('public surface exposes distributions, functions and dispatcher', () => {
  assert.equal(typeof S.StatisticsError, 'function');
  assert.equal(Object.keys(S.DISTRIBUTIONS).length, 14);
  assert.ok(S.STAT_FUNCTION_NAMES.includes('mean'));
  assert.ok(S.STAT_FUNCTION_NAMES.includes('normalcdf'));
  assert.ok(S.STAT_FUNCTION_NAMES.includes('linreg'));
  assert.equal(S.evaluateStatistics('mean', [[1, 2, 3, 4]]), 2.5);
  assert.equal(S.evaluateStatistics('NormalCDF', [0, 0, 1]), 0.5);
  close(S.evaluateStatistics('normal_cdf', [1.96, 0, 1]), 0.9750021048517795, 1e-13, 'normal_cdf dispatch');
  close(S.evaluateStatistics('normalInvCdf', [0.975, 0, 1]), 1.959963984540054, 1e-12, 'normalInvCdf dispatch');
  close(S.evaluateStatistics('binomPdf', [3, 10, 0.3]), 0.266827932, 1e-12, 'binomPdf dispatch');
  assert.equal(S.evaluateStatistics('nCr', [10, 3]), 120);
  assert.equal(S.evaluateStatistics('nPr', [10, 3]), 720);
  const fit = S.evaluateStatistics('linreg', [[1, 2, 3, 4], [3, 5, 7, 9]]);
  assert.equal(fit.slope, 2);
  assert.equal(fit.intercept, 1);
  assert.equal(S.evaluateStatistics('stdev', [[2, 4, 4, 4, 5, 5, 7, 9]]), S.stdSample([2, 4, 4, 4, 5, 5, 7, 9]));
  throwsStat(() => S.evaluateStatistics('doesNotExist', [1]), /unknown statistics function/);
  throwsStat(() => S.evaluateStatistics('mean', 'not an array'), /arguments must be an array/);

  assert.equal(S.getDistribution('norm'), S.Normal);
  assert.equal(S.getDistribution('Gaussian'), S.Normal);
  assert.equal(S.getDistribution('chi2'), S.ChiSquare);
  assert.equal(S.getDistribution('chi-square'), S.ChiSquare);
  assert.equal(S.getDistribution('student t'), S.StudentT);
  assert.equal(S.getDistribution('negbin'), S.NegativeBinomial);
  throwsStat(() => S.getDistribution('cauchy-ish'), /unknown distribution/);

  close(S.distributionPdf('normal', 0, 0, 1), 0.3989422804014327, 1e-12, 'distributionPdf');
  close(S.distributionPmf('binomial', 2, 5, 0.5), 0.3125, 1e-12, 'distributionPmf');
  throwsStat(() => S.distributionPmf('normal', 0, 0, 1), /continuous/);
  close(S.distributionCdf('normal', 1.96, 0, 1), 0.9750021048517795, 1e-13, 'distributionCdf');
  close(S.distributionSf('normal', 1.96, 0, 1), 0.024997895148220435, 1e-12, 'distributionSf');
  close(S.distributionInvCdf('normal', 0.975, 0, 1), 1.959963984540054, 1e-12, 'distributionInvCdf');

  const api = statisticsDefault;
  assert.equal(api.mean([1, 2, 3]), 2);
  assert.equal(api.default, undefined);
  assert.equal(api.evaluateStatistics('median', [[3, 1, 2]]), 2);
});

// ---------------------------------------------------------------------------
// Special functions
// ---------------------------------------------------------------------------

test('log-gamma and gamma match high-precision values', () => {
  close(S.logGamma(0.5), 0.5723649429247001, 1e-13, 'lgamma(1/2)');
  close(S.logGamma(1), 0, 1e-13, 'lgamma(1)');
  close(S.logGamma(2), 0, 1e-13, 'lgamma(2)');
  close(S.logGamma(10), 12.801827480081469, 1e-13, 'lgamma(10)');
  close(S.logGamma(170), 701.437263808737, 1e-13, 'lgamma(170)');
  close(S.logGamma(-0.5), 1.2655121234846454, 1e-13, 'lgamma(-1/2)');
  close(S.logGamma(-1.5), 0.860047015376481, 1e-13, 'lgamma(-3/2)');
  assert.equal(S.logGamma(0), Infinity);
  assert.equal(S.logGamma(-3), Infinity);
  assert.ok(Number.isNaN(S.logGamma(NaN)));

  close(S.gamma(0.5), Math.sqrt(Math.PI), 1e-14, 'gamma(1/2)');
  close(S.gamma(0.1), 9.51350769866873, 1e-13, 'gamma(0.1)');
  close(S.gamma(1.5), 0.886226925452758, 1e-13, 'gamma(3/2)');
  assert.equal(S.gamma(5), 24);
  assert.equal(S.gamma(10), 362880);
  close(S.gamma(-0.5), -3.544907701811032, 1e-13, 'gamma(-1/2)');
  close(S.gamma(-2.3), -1.447107394255918, 1e-13, 'gamma(-2.3)');
  assert.equal(S.gamma(172), Infinity);
  assert.ok(Number.isNaN(S.gamma(-2)));
  assert.ok(Number.isNaN(S.gamma(-Infinity)));

  close(S.logBeta(2, 5), Math.log(1 / 30), 1e-13, 'logBeta');
  close(S.beta(2, 5), 1 / 30, 1e-14, 'beta');
});

test('error functions, incomplete gamma and incomplete beta', () => {
  assert.equal(S.erf(0), 0);
  assert.equal(S.erfc(0), 1);
  close(S.erf(1), 0.8427007929497149, 1e-14, 'erf(1)');
  close(S.erf(-2), -0.9953222650189527, 1e-14, 'erf(-2)');
  close(S.erf(1e-5), 1.1283791670579e-5, 1e-13, 'erf(1e-5)');
  close(S.erfc(3), 2.209049699858544e-5, 1e-12, 'erfc(3)');
  close(S.erfc(10), 2.088487583762545e-45, 1e-11, 'erfc(10)');
  close(S.erfc(20), 5.395865611607901e-176, 1e-10, 'erfc(20)');
  close(S.erfc(-1), 1.8427007929497148, 1e-14, 'erfc(-1)');
  for (const x of [-4, -1, -0.3, 0, 0.2, 1.5, 5]) {
    closeAbs(S.erf(x) + S.erfc(x), 1, 1e-14, `erf+erfc at ${x}`);
  }
  close(S.erfInv(0.5), 0.4769362762044699, 1e-12, 'erfInv(0.5)');
  close(S.erf(S.erfInv(0.7)), 0.7, 1e-14, 'erfInv roundtrip');
  assert.equal(S.erfInv(1), Infinity);
  assert.equal(S.erfInv(-1), -Infinity);
  throwsStat(() => S.erfInv(1.1), /between -1 and 1/);

  close(S.gammaP(1, 1), 1 - Math.exp(-1), 1e-14, 'P(1,1)');
  close(S.gammaP(1, 10), 1 - Math.exp(-10), 1e-14, 'P(1,10)');
  close(S.gammaP(5, 5), 0.5595067149347879, 1e-12, 'P(5,5)');
  close(S.gammaQ(2, 2), 0.40600584970983794, 1e-12, 'Q(2,2)');
  close(S.gammaP(0.5, 1), S.erf(1), 1e-14, 'P(1/2,1)=erf(1)');
  close(S.gammaQ(0.5, 4), S.erfc(2), 1e-12, 'Q(1/2,4)=erfc(2)');
  for (const [a, x] of [[0.5, 0.1], [2, 5], [10, 10], [50, 50], [3, 40]]) {
    closeAbs(S.gammaP(a, x) + S.gammaQ(a, x), 1, 1e-12, `P+Q (${a}, ${x})`);
  }
  assert.equal(S.gammaP(1, 0), 0);
  assert.equal(S.gammaQ(1, 0), 1);
  assert.equal(S.gammaP(1, Infinity), 1);
  assert.equal(S.gammaQ(1, Infinity), 0);
  throwsStat(() => S.gammaP(0, 1), /greater than zero/);
  throwsStat(() => S.gammaQ(-1, 1), /greater than zero/);

  close(S.betaI(0.3, 2, 5), 0.579825, 1e-13, 'I_0.3(2,5)');
  close(S.betaI(0.5, 0.5, 0.5), 0.5, 0, 'I_0.5(1/2,1/2)');
  close(S.betaI(0.5, 5, 5), 0.5, 0, 'I_0.5(5,5)');
  close(S.betaI(0.25, 0.5, 0.5), 1 / 3, 1e-13, 'I_0.25(1/2,1/2)');
  close(S.betaI(0.01, 2, 5), 0.0014604476049999997, 1e-13, 'I_0.01(2,5)');
  for (const [x, a, b] of [[0.2, 2, 5], [0.7, 0.5, 3], [0.4, 10, 20]]) {
    closeAbs(S.betaI(x, a, b) + S.betaI(1 - x, b, a), 1, 1e-12, `beta symmetry (${x},${a},${b})`);
  }
  assert.equal(S.betaI(0, 2, 3), 0);
  assert.equal(S.betaI(1, 2, 3), 1);
  throwsStat(() => S.betaI(0.5, 0, 2), /greater than zero/);
  throwsStat(() => S.betaI(0.5, 2, -1), /greater than zero/);
});

test('standard normal CDF and quantiles cover extreme tails', () => {
  close(S.standardNormalPdf(0), 1 / Math.sqrt(2 * Math.PI), 1e-15, 'phi(0)');
  close(S.standardNormalCdf(0), 0.5, 0, 'Phi(0)');
  close(S.standardNormalCdf(1.96), 0.9750021048517795, 1e-13, 'Phi(1.96)');
  close(S.standardNormalCdf(-1.96), 0.024997895148220435, 1e-13, 'Phi(-1.96)');
  close(S.standardNormalSf(3), 0.0013498980316300933, 1e-13, '1-Phi(3)');
  close(S.standardNormalInvCdf(0.975), 1.959963984540054, 1e-12, 'probit(0.975)');
  close(S.standardNormalInvCdf(0.5), 0, 0, 'probit(0.5)');
  const reference = [
    [1e-300, -37.0470962993612],
    [1e-100, -21.27345356096532],
    [1e-20, -9.262340089798405],
    [1e-12, -7.034483825301132],
    [1e-6, -4.753424308822899],
    [0.001, -3.090232306167813],
    [0.999, 3.090232306167813],
    [1 - 1e-12, 7.0344869100478356],
    [1 - 1e-15, 7.941444487415977],
  ];
  for (const [p, z] of reference) {
    close(S.standardNormalInvCdf(p), z, 1e-11, `probit(${p})`);
  }
  for (const p of [1e-10, 0.01, 0.25, 0.5, 0.8, 0.99, 1 - 1e-10]) {
    closeAbs(S.standardNormalCdf(S.standardNormalInvCdf(p)), p, 1e-14, `roundtrip ${p}`);
  }
  assert.equal(S.standardNormalInvCdf(0), -Infinity);
  assert.equal(S.standardNormalInvCdf(1), Infinity);
  throwsStat(() => S.standardNormalInvCdf(-0.1), /between 0 and 1/);
  throwsStat(() => S.standardNormalInvCdf(1.1), /between 0 and 1/);
});

// ---------------------------------------------------------------------------
// Descriptive statistics
// ---------------------------------------------------------------------------

const SAMPLE_A = [2, 4, 4, 4, 5, 5, 7, 9];

test('descriptive statistics on a known sample', () => {
  const a = SAMPLE_A;
  assert.equal(S.sum(a), 40);
  assert.equal(S.sumSquares(a), 232);
  assert.equal(S.count(a), 8);
  assert.equal(S.mean(a), 5);
  assert.equal(S.median(a), 4.5);
  assert.deepEqual(S.mode(a), [4]);
  assert.equal(S.min(a), 2);
  assert.equal(S.max(a), 9);
  assert.equal(S.range(a), 7);
  close(S.varianceSample(a), 32 / 7, 1e-15, 'sample variance');
  assert.equal(S.variancePopulation(a), 4);
  close(S.variance(a), 32 / 7, 1e-15, 'default variance is sample');
  assert.equal(S.variance(a, { sample: false }), 4);
  close(S.stdSample(a), 2.138089935299395, 1e-15, 'sample std');
  assert.equal(S.stdPopulation(a), 2);
  close(S.std(a), 2.138089935299395, 1e-15, 'default std is sample');
  close(S.standardError(a), 2.138089935299395 / Math.sqrt(8), 1e-15, 'standard error');
  close(S.meanAbsoluteDeviation(a), 1.5, 1e-15, 'mean absolute deviation');
  close(S.medianAbsoluteDeviation(a), 0.5, 1e-15, 'median absolute deviation');
  close(S.medianAbsoluteDeviation(a, { scaled: true }), 0.5 * 1.4826, 1e-15, 'scaled MAD');
  close(S.skewness(a), 0.65625, 1e-14, 'moment skewness');
  close(S.skewness(a, { sample: true }), 0.8184875533567996, 1e-13, 'sample skewness');
  close(S.kurtosis(a), -0.21875, 1e-14, 'moment excess kurtosis');
  close(S.kurtosis(a, { sample: true }), 0.940625, 1e-13, 'sample excess kurtosis');
  close(S.coefficientOfVariation(a), 2.138089935299395 / 5, 1e-15, 'coefficient of variation');
  const z = S.zScores(a);
  assert.equal(z.length, 8);
  closeAbs(S.sum(z), 0, 1e-12, 'z-scores sum to zero');
  assert.deepEqual(S.zScores([1, 2, 3]), [-1, 0, 1]);
  const summary = S.describe(a);
  assert.equal(summary.n, 8);
  assert.equal(summary.mean, 5);
  assert.equal(summary.median, 4.5);
  assert.equal(summary.q1, 4);
  assert.equal(summary.q3, 5.5);
  assert.equal(summary.iqr, 1.5);
  assert.equal(summary.std, S.stdSample(a));
});

test('quantiles, quartiles and percentile use type-7 interpolation', () => {
  const a = SAMPLE_A;
  assert.equal(S.quantile(a, 0), 2);
  assert.equal(S.quantile(a, 1), 9);
  assert.equal(S.quantile(a, 0.25), 4);
  assert.equal(S.quantile(a, 0.5), 4.5);
  assert.equal(S.quantile(a, 0.75), 5.5);
  close(S.quantile(a, 0.1), 3.4, 1e-14, 'q0.1');
  close(S.quantile(a, 0.9), 7.6, 1e-14, 'q0.9');
  const ten = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10];
  close(S.quantile(ten, 0.1), 1.9, 1e-14, 'ten q0.1');
  close(S.quantile(ten, 0.25), 3.25, 1e-14, 'ten q0.25');
  close(S.quantile(ten, 0.75), 7.75, 1e-14, 'ten q0.75');
  close(S.quantile(ten, 0.9), 9.1, 1e-14, 'ten q0.9');
  assert.equal(S.percentile(ten, 25), S.quantile(ten, 0.25));
  assert.equal(S.percentile(ten, 50), S.median(ten));
  assert.equal(S.percentile(a, 0), 2);
  assert.equal(S.percentile(a, 100), 9);
  const q = S.quartiles(a);
  assert.deepEqual(q, { q1: 4, q2: 4.5, q3: 5.5, iqr: 1.5 });
  const five = S.fiveNumberSummary(a);
  assert.deepEqual(five, { min: 2, q1: 4, median: 4.5, q3: 5.5, max: 9, iqr: 1.5, n: 8 });
  assert.equal(S.median([1, 2, 3]), 2);
  assert.equal(S.median([7]), 7);
  assert.equal(S.quantile([42], 0.37), 42);
  assert.equal(S.percentile([1, 2], 0), 1);
  assert.equal(S.percentile([1, 2], 100), 2);
});

test('secondary means, frequency tables, ranks and multiple modes', () => {
  close(S.weightedMean([1, 2, 3], [1, 1, 2]), 2.25, 1e-15, 'weighted mean');
  assert.equal(S.weightedMean([5], [0.3]), 5);
  close(S.geometricMean([1, 4, 16]), 4, 1e-14, 'geometric mean');
  close(S.geometricMean([2, 8]), 4, 1e-14, 'geometric mean 2');
  close(S.harmonicMean([1, 2, 4]), 12 / 7, 15, 'harmonic mean');
  close(S.rms([3, 4]), Math.sqrt(12.5), 1e-15, 'RMS');
  close(S.trimmedMean([1, 2, 3, 4, 5, 6, 7, 8, 9, 10], 0.2), 5.5, 1e-15, 'trimmed mean');
  assert.equal(S.trimmedMean(SAMPLE_A, 0), 5);
  assert.deepEqual(S.mode([1, 1, 2, 2, 3]), [1, 2]);
  assert.deepEqual(S.mode([3, 1, 2]), [1, 2, 3]);
  assert.deepEqual(S.mode([5, 5, 5]), [5]);

  const table = S.frequencyTable([1, 2, 2, 3]);
  assert.equal(table.length, 3);
  assert.deepEqual(table.map(r => r.value), [1, 2, 3]);
  assert.deepEqual(table.map(r => r.count), [1, 2, 1]);
  assert.deepEqual(table.map(r => r.relativeFrequency), [0.25, 0.5, 0.25]);
  assert.deepEqual(table.map(r => r.cumulativeCount), [1, 3, 4]);
  assert.deepEqual(table.map(r => r.cumulativeFrequency), [0.25, 0.75, 1]);
  assert.equal(table[1].value * table[1].count, 4);

  assert.deepEqual(S.rank([10, 20, 20, 30]), [1, 2.5, 2.5, 4]);
  assert.deepEqual(S.rank([3, 1, 2]), [3, 1, 2]);
  assert.deepEqual(S.rank([5, 5, 5]), [2, 2, 2]);

  // Inputs are never mutated; typed arrays and bigints are accepted.
  const original = [3, 1, 2];
  S.mean(original);
  S.median(original);
  S.quantile(original, 0.5);
  assert.deepEqual(original, [3, 1, 2]);
  assert.equal(S.sum(new Float64Array([1.5, 2.5])), 4);
  assert.equal(S.sum([1n, 2n, 3n]), 6);
  assert.equal(S.sumProducts([1, 2, 3], [4, 5, 6]), 32);
});

test('descriptive input validation raises clear errors', () => {
  throwsStat(() => S.mean([]), /at least one value/);
  throwsStat(() => S.mean([1, NaN]), /values\[1\]/);
  throwsStat(() => S.mean([1, Infinity]), /values\[1\]/);
  throwsStat(() => S.mean(['2']), /values\[0\]/);
  throwsStat(() => S.mean(null), /array of numbers/);
  throwsStat(() => S.varianceSample([1]), /at least two values/);
  throwsStat(() => S.standardError([1]), /at least two values/);
  throwsStat(() => S.quantile([1, 2], -0.1), /between 0 and 1/);
  throwsStat(() => S.quantile([1, 2], 1.5), /between 0 and 1/);
  throwsStat(() => S.percentile([1, 2], 101), /between 0 and 100/);
  throwsStat(() => S.percentile([1, 2], NaN), /between 0 and 100/);
  throwsStat(() => S.weightedMean([1, 2], [1, -1]), /must be non-negative/);
  throwsStat(() => S.weightedMean([1, 2], [0, 0]), /positive sum/);
  throwsStat(() => S.weightedMean([1, 2, 3], [1, 2]), /same number of values/);
  throwsStat(() => S.geometricMean([1, 0]), /strictly positive/);
  throwsStat(() => S.harmonicMean([1, -2]), /strictly positive/);
  throwsStat(() => S.trimmedMean(SAMPLE_A, 0.5), /proportion/);
  throwsStat(() => S.trimmedMean(SAMPLE_A, -0.1), /proportion/);
  throwsStat(() => S.skewness([1, 2], { sample: true }), /at least three/);
  throwsStat(() => S.kurtosis([1, 2, 3], { sample: true }), /at least four/);
  throwsStat(() => S.zScores([4, 4, 4]), /standard deviation is zero/);
  throwsStat(() => S.coefficientOfVariation([-1, 1]), /mean is zero/);
  assert.ok(Number.isNaN(S.skewness([2, 2, 2])));
  assert.ok(Number.isNaN(S.kurtosis([2, 2, 2])));
});

// ---------------------------------------------------------------------------
// Correlation and regression
// ---------------------------------------------------------------------------

test('linear regression, covariance and correlation', () => {
  const exact = S.linearRegression([1, 2, 3, 4], [5, 7, 9, 11]);
  assert.equal(exact.slope, 2);
  assert.equal(exact.intercept, 3);
  assert.equal(exact.r, 1);
  assert.equal(exact.r2, 1);
  assert.equal(exact.sse, 0);
  assert.equal(exact.n, 4);
  assert.equal(exact.equation, 'y = 2x + 3');
  assert.equal(exact.predict(10), 23);
  assert.deepEqual(exact.coefficients, [3, 2]);
  assert.ok(exact.residuals.every(v => Math.abs(v) < 1e-12));

  const negative = S.linearRegression([1, 2, 3], [3, 2, 1]);
  assert.equal(negative.slope, -1);
  assert.equal(negative.intercept, 4);
  assert.equal(negative.equation, 'y = -x + 4');
  assert.equal(negative.r, -1);

  const flat = S.linearRegression([1, 2, 3], [5, 5, 5]);
  assert.equal(flat.slope, 0);
  assert.equal(flat.intercept, 5);
  assert.equal(flat.r, 0);
  assert.equal(flat.equation, 'y = 5');

  const xs = [1, 2, 3, 4, 5, 6, 7, 8];
  const ys = [2.1, 3.9, 6.2, 8.1, 9.8, 12.1, 13.9, 16.2];
  const fit = S.linearRegression(xs, ys);
  close(fit.slope, 2.001190476190476, 1e-13, 'slope');
  close(fit.intercept, 0.032142857142856585, 1e-12, 'intercept');
  close(fit.r, 0.9995286022016112, 1e-13, 'r');
  close(fit.r2, 0.9990574266191068, 1e-13, 'r2');
  close(fit.residualStandardError, 0.16262967963570715, 1e-12, 'residual standard error');
  close(fit.slopeStandardError, 0.025094304371049668, 1e-12, 'slope standard error');
  close(fit.interceptStandardError, 0.1267200254600886, 1e-11, 'intercept standard error');
  assert.equal(fit.residuals.length, 8);
  closeAbs(S.sum(fit.residuals), 0, 1e-12, 'residuals sum to zero');
  assert.ok(fit.sse > 0 && fit.sse < 1);
  assert.ok(fit.mae > 0);
  assert.ok(fit.rmse > 0);
  close(fit.predict(9), fit.slope * 9 + fit.intercept, 1e-15, 'predict');

  assert.equal(S.covariance([1, 2, 3], [2, 4, 5]), 1.5);
  assert.equal(S.covariance([1, 2, 3], [2, 4, 5], { sample: false }), 1);
  close(S.correlation([1, 2, 3], [2, 4, 5]), 3 / Math.sqrt(2 * (14 / 3)), 1e-14, 'pearson r');
  close(S.correlation([1, 2, 3, 4], [4, 3, 2, 1]), -1, 1e-15, 'perfect negative r');
  assert.equal(S.correlation(xs, ys), fit.r);

  const rankY = [3, 1, 4, 1, 5, 9, 2, 6];
  close(S.rankCorrelation(xs, rankY), 0.5030030300035688, 1e-12, 'spearman');
  close(S.correlation(xs, rankY), 0.4774552605594227, 1e-12, 'pearson with ties');
});

test('polynomial and quadratic regression', () => {
  const quadExact = S.quadraticRegression([-2, -1, 0, 1, 2, 3], [15, 6, 1, 0, 3, 10]);
  close(quadExact.a, 2, 1e-12, 'a');
  close(quadExact.b, -3, 1e-12, 'b');
  close(quadExact.c, 1, 1e-12, 'c');
  assert.equal(quadExact.model, 'quadratic');
  assert.equal(quadExact.n, 6);
  close(quadExact.r2, 1, 1e-12, 'r2');
  close(quadExact.vertex.x, 0.75, 1e-12, 'vertex x');
  close(quadExact.vertex.y, -0.125, 1e-12, 'vertex y');
  close(quadExact.predict(4), 21, 1e-12, 'predict(4)');
  assert.equal(quadExact.equation, 'y = 2x^2 - 3x + 1');

  const xs = [1, 2, 3, 4, 5, 6, 7, 8];
  const ys = [1.2, 4.1, 9.3, 15.8, 25.1, 35.9, 49.2, 64.1];
  const noisy = S.quadraticRegression(xs, ys);
  close(noisy.coefficients[0], 0.3517857142856917, 1e-11, 'c');
  close(noisy.coefficients[1], -0.13630952380950737, 1e-10, 'b');
  close(noisy.coefficients[2], 1.0136904761904744, 1e-12, 'a');
  assert.ok(noisy.r2 > 0.9999);
  assert.equal(noisy.residuals.length, 8);

  const cubic = S.polynomialRegression([-2, -1, 0, 1, 2, 3], [-8 + 4 + 4, -1 + 2 + 4, 4, 1 - 2 + 4, 8 - 4 + 4, 27 - 6 + 4], 3);
  close(cubic.coefficients[0], 4, 1e-9, 'cubic c0');
  close(cubic.coefficients[1], -2, 1e-9, 'cubic c1');
  close(cubic.coefficients[2], 0, 1e-9, 'cubic c2');
  close(cubic.coefficients[3], 1, 1e-9, 'cubic c3');
  close(cubic.predict(5), 119, 1e-9, 'cubic predict');
  assert.equal(cubic.degree, 3);
  assert.equal(cubic.model, 'cubic');

  const linearDelegate = S.polynomialRegression([1, 2, 3], [2, 4, 6], 1);
  assert.equal(linearDelegate.model, 'linear');
  assert.equal(linearDelegate.slope, 2);
  assert.equal(linearDelegate.intercept, 0);
});

test('exponential, logarithmic and power regression', () => {
  const xs = [1, 2, 3, 4, 5, 6, 7, 8];
  const expY = xs.map(x => 2 * Math.exp(0.5 * x));
  const expFit = S.exponentialRegression(xs, expY);
  close(expFit.a, 2, 1e-12, 'exponential a');
  close(expFit.b, 0.5, 1e-12, 'exponential b');
  close(expFit.base, Math.exp(0.5), 1e-12, 'exponential base');
  close(expFit.r2, 1, 1e-12, 'exponential r2');
  close(expFit.predict(10), 2 * Math.exp(5), 1e-10, 'exponential predict');
  assert.equal(expFit.model, 'exponential');
  assert.match(expFit.equation, /^y = /);

  const expNoisy = xs.map(x => 2.1 * Math.exp(0.45 * x) * (1 + 0.01 * Math.sin(x)));
  const expNoisyFit = S.exponentialRegression(xs, expNoisy);
  close(expNoisyFit.a, 2.105903292848695, 1e-11, 'noisy exponential a');
  close(expNoisyFit.b, 0.449798537685925, 1e-11, 'noisy exponential b');
  assert.ok(expNoisyFit.r2 > 0.99);
  assert.ok(expNoisyFit.r2Log >= expNoisyFit.r2 - 1e-12 || expNoisyFit.r2Log > 0.99);

  const logY = xs.map(x => 3 + 2.5 * Math.log(x));
  const logFit = S.logarithmicRegression(xs, logY);
  close(logFit.a, 3, 1e-12, 'logarithmic a');
  close(logFit.b, 2.5, 1e-12, 'logarithmic b');
  close(logFit.r2, 1, 1e-12, 'logarithmic r2');
  close(logFit.predict(Math.E), 5.5, 1e-12, 'logarithmic predict');

  const powY = xs.map(x => 1.7 * Math.pow(x, 1.4));
  const powFit = S.powerRegression(xs, powY);
  close(powFit.a, 1.7, 1e-12, 'power a');
  close(powFit.b, 1.4, 1e-12, 'power b');
  close(powFit.r2, 1, 1e-12, 'power r2');
  close(powFit.predict(10), 1.7 * Math.pow(10, 1.4), 1e-9, 'power predict');

  const poor = S.exponentialRegression([1, 2, 3, 4, 5, 6, 7, 8, 9, 10], [10, 1, 10, 1, 10, 1, 10, 1, 10, 1]);
  assert.ok(poor.r2 < 0 && poor.r2 > -1, 'poor nonlinear fit keeps a negative r2');
  assert.ok(poor.r2Log > 0 && poor.r2Log < 0.1, 'linearized r2 is reported separately');

  assert.equal(S.regress('linear', [1, 2, 3], [2, 4, 6]).slope, 2);  assert.equal(S.regress('quadratic', [1, 2, 3, 4], [1, 4, 9, 16]).model, 'quadratic');
  close(S.regress('quadratic', [1, 2, 3, 4], [1, 4, 9, 16]).a, 1, 1e-12, 'dispatch quadratic');
  assert.equal(S.regress('exp', xs, expY).model, 'exponential');
  assert.equal(S.regress('log', xs, logY).model, 'logarithmic');
  assert.equal(S.regress('power', xs, powY).model, 'power');
  assert.equal(S.regress('poly', [1, 2, 3, 4], [1, 8, 27, 64], { degree: 3 }).degree, 3);
  throwsStat(() => S.regress('spline', xs, logY), /unknown regression model/);
});

test('multiple linear regression solves planes exactly', () => {
  const rows = [[0, 0], [1, 0], [0, 1], [1, 1], [2, 3], [3, 1]];
  const y = rows.map(([x1, x2]) => 1 + 2 * x1 - 3 * x2);
  const fit = S.multipleLinearRegression(rows, y);
  close(fit.coefficients[0], 1, 1e-10, 'intercept');
  close(fit.coefficients[1], 2, 1e-10, 'x1 coefficient');
  close(fit.coefficients[2], -3, 1e-10, 'x2 coefficient');
  close(fit.r2, 1, 1e-12, 'r2');
  close(fit.predict([4, 5]), -6, 1e-10, 'prediction');
  assert.equal(fit.p, 2);
  assert.equal(fit.n, 6);
  assert.equal(fit.intercept, true);
  assert.match(fit.equation, /^y = /);

  const noIntercept = S.multipleLinearRegression(rows, rows.map(([x1, x2]) => 2 * x1 + 3 * x2), { intercept: false });
  close(noIntercept.coefficients[0], 2, 1e-10, 'no-intercept x1');
  close(noIntercept.coefficients[1], 3, 1e-10, 'no-intercept x2');
  close(noIntercept.predict([1, 2]), 8, 1e-10, 'no-intercept predict');

  const noisy = S.multipleLinearRegression([[1, 2], [2, 1], [3, 4], [4, 3], [5, 5]], [5.1, 4.0, 11.2, 10.1, 15.0]);
  close(noisy.coefficients[0], 0.08, 1e-9, 'noisy intercept');
  close(noisy.coefficients[1], 0.95, 1e-9, 'noisy x1');
  close(noisy.coefficients[2], 2.05, 1e-9, 'noisy x2');
  close(noisy.r2, 0.9997810964634918, 1e-10, 'noisy r2');
  throwsStat(() => noisy.predict([1]), /expects 2 predictor values/);
  throwsStat(() => S.multipleLinearRegression([[1, 2], [3]], [1, 2]), /has 1 predictors/);
  throwsStat(() => S.multipleLinearRegression([[1, 2]], [1, 2, 3]), /same length/);
  throwsStat(() => S.multipleLinearRegression([[1, 2], [2, 4], [3, 6]], [1, 2, 3]), /singular/);
});

test('regression rejects invalid data with specific messages', () => {
  throwsStat(() => S.linearRegression([1, 2], [1]), /same number of values/);
  throwsStat(() => S.linearRegression([1], [2]), /at least 2 data pairs/);
  throwsStat(() => S.linearRegression([2, 2, 2], [1, 2, 3]), /all equal/);
  throwsStat(() => S.correlation([1, 1, 1], [1, 2, 3]), /constant/);
  throwsStat(() => S.correlation([1, 2, 3], [4, 4, 4]), /constant/);
  throwsStat(() => S.covariance([1, 2], [1, 2, 3]), /same number of values/);
  throwsStat(() => S.quadraticRegression([1, 2], [1, 4]), /at least 3 data pairs/);
  throwsStat(() => S.exponentialRegression([1, 2, 3], [2, -1, 4]), /greater than zero/);
  throwsStat(() => S.logarithmicRegression([-1, 2, 3], [1, 2, 3]), /greater than zero/);
  throwsStat(() => S.powerRegression([1, 2, 3], [1, 0, 3]), /greater than zero/);
  throwsStat(() => S.polynomialRegression([1, 2, 3, 4], [1, 2, 3, 4], 0), /at least 1/);
  throwsStat(() => S.polynomialRegression([1, 1, 1, 1], [1, 2, 3, 4], 2), /all equal/);
  throwsStat(() => S.polynomialRegression([1, 1, 2, 2], [1, 2, 3, 4], 2), /singular/);
  throwsStat(() => S.linearRegression([1, 2], [NaN, 3]), /x\[0\]|y\[0\]/);
});

// ---------------------------------------------------------------------------
// Probability distributions
// ---------------------------------------------------------------------------

test('distribution functions match independent reference values', () => {
  for (const entry of FIXTURES) {
    const [pdf, cdf, sf, inv] = FIXTURE_FUNCS[entry.name];
    const params = entry.params;
    const label = `${entry.name}(${params.join(', ')})`;
    entry.xs.forEach((x, i) => {
      close(pdf(x, ...params), entry.pdf[i], 1e-9, `${label} pdf(${x})`);
      close(cdf(x, ...params), entry.cdf[i], 1e-9, `${label} cdf(${x})`);
      close(sf(x, ...params), entry.sf[i], 1e-9, `${label} sf(${x})`);
    });
    entry.ps.forEach((p, i) => {
      close(inv(p, ...params), entry.ppf[i], 1e-8, `${label} invCdf(${p})`);
    });
  }
});

test('continuous distributions satisfy CDF, survival and quantile identities', () => {
  const cases = [
    ['normal', [0, 1], [-7, -1, 0.3, 2.5]],
    ['normal', [12, 3.5], [2, 12, 20]],
    ['chiSquare', [1], [0.05, 1, 5]],
    ['chiSquare', [8], [2, 8, 20]],
    ['studentT', [1], [-3, 0, 3]],
    ['studentT', [7], [-2, 0, 2]],
    ['exponential', [0.8], [0.2, 1, 4]],
    ['uniform', [1, 4], [1.5, 2.5, 3.5]],
    ['logNormal', [0.2, 0.6], [0.4, 1, 5]],
    ['beta', [2, 7], [0.05, 0.3, 0.8]],
    ['gamma', [2.5, 1.5], [0.5, 2, 6]],
    ['f', [4, 9], [0.3, 1, 4]],
  ];
  for (const [name, params, xs] of cases) {
    const d = S.DISTRIBUTIONS[name];
    for (const x of xs) {
      const c = d.cdf(x, ...params);
      const sf = d.sf(x, ...params);
      closeAbs(c + sf, 1, 1e-12, `${name} cdf+sf at ${x}`);
      assert.ok(d.pdf(x, ...params) >= 0, `${name} pdf non-negative at ${x}`);
      if (c > 1e-10 && c < 1 - 1e-10) {
        const back = d.invCdf(c, ...params);
        close(back, x, 1e-7, `${name} invCdf(cdf(${x}))`);
      }
    }
    let previous = -Infinity;
    for (const p of [1e-6, 0.01, 0.1, 0.25, 0.5, 0.75, 0.9, 0.99, 1 - 1e-6]) {
      const x = d.invCdf(p, ...params);
      assert.ok(x > previous, `${name} quantile increases at ${p}`);
      previous = x;
      closeAbs(d.cdf(x, ...params), p, 1e-9, `${name} cdf(invCdf(${p}))`);
    }
  }
});

test('discrete distributions sum to one and quantiles are minimal', () => {
  const cases = [
    ['binomial', [10, 0.3], 0, 10],
    ['binomial', [40, 0.85], 0, 40],
    ['binomial', [5, 0.5], 0, 5],
    ['poisson', [2.5], 0, 40],
    ['poisson', [60], 0, 160],
    ['geometric', [0.2], 1, 160],
    ['geometric', [0.75], 1, 40],
    ['hypergeometric', [20, 7, 5], 0, 5],
    ['hypergeometric', [60, 25, 12], 0, 12],
    ['hypergeometric', [15, 14, 7], 6, 7],
    ['negativeBinomial', [4, 0.4], 0, 80],
    ['negativeBinomial', [1, 0.2], 0, 200],
  ];
  for (const [name, params, lo, hi] of cases) {
    const d = S.DISTRIBUTIONS[name];
    const [supportLo, supportHi] = d.support(...params);
    assert.equal(supportLo, lo, `${name} support lower bound`);
    if (Number.isFinite(supportHi)) assert.equal(supportHi, hi, `${name} support upper bound`);
    let total = 0;
    let previousCdf = 0;
    for (let k = lo; k <= hi; k++) {
      const pmf = d.pmf(k, ...params);
      assert.ok(pmf >= 0, `${name} pmf non-negative at ${k}`);
      total += pmf;
      const cdf = d.cdf(k, ...params);
      const sf = d.sf(k, ...params);
      closeAbs(cdf + sf, 1, 1e-11, `${name} cdf+sf at ${k}`);
      closeAbs(cdf - previousCdf, pmf, 1e-10, `${name} cdf increment at ${k}`);
      assert.ok(cdf >= previousCdf - 1e-15, `${name} cdf monotone at ${k}`);
      previousCdf = cdf;
    }
    closeAbs(total, 1, 1e-9, `${name}(${params}) pmf sum`);
    closeAbs(d.cdf(hi, ...params), 1, 1e-9, `${name} cdf at upper bound`);
    assert.equal(d.pmf(lo - 1, ...params), 0, `${name} pmf below support`);
    if (name === 'binomial' || name === 'hypergeometric') {
      assert.equal(d.pmf(hi + 1, ...params), 0, `${name} pmf above support`);
    }
    for (const p of [0.001, 0.05, 0.2, 0.5, 0.8, 0.95, 0.999]) {
      const k = d.invCdf(p, ...params);
      assert.ok(Number.isInteger(k), `${name} quantile integer at ${p}`);
      assert.ok(k >= lo && k <= hi, `${name} quantile in support at ${p}`);
      assert.ok(d.cdf(k, ...params) >= p - 1e-12, `${name} quantile cdf at ${p}`);
      if (k > lo) {
        assert.ok(d.cdf(k - 1, ...params) < p + 1e-12, `${name} quantile minimal at ${p}`);
      }
    }
  }
});

test('distribution moments match closed-form values', () => {
  const table = [
    ['Normal', [0, 1], 0, 1, 1, 0, 0],
    ['Normal', [5, 2.5], 5, 6.25, 2.5, 0, 0],
    ['Binomial', [10, 0.3], 3, 2.1, 1.449137674618944, 0.27602622373694163, -0.12380952380952381],
    ['Binomial', [100, 0.02], 2, 1.96, 1.4, 0.6857142857142857, 0.4502040816326531],
    ['Poisson', [0.5], 0.5, 0.5, 0.7071067811865476, 1.4142135623730951, 2],
    ['Poisson', [25], 25, 25, 5, 0.2, 0.04],
    ['Geometric', [0.3], 3.3333333333333335, 7.777777777777779, 2.7888667551135855, 2.031888635868469, 6.128571428571429],
    ['Hypergeometric', [20, 7, 5], 1.75, 0.8980263157894737, 0.9476425042121495, 0.1758750435167848, -0.25296272355095883],
    ['Hypergeometric', [100, 40, 20], 8, 3.878787878787879, 1.9694638556693238, 0.06217376330078541, -0.06517922890805807],
    ['ChiSquare', [5], 5, 10, 3.1622776601683795, 1.2649110640673518, 2.4],
    ['ChiSquare', [10], 10, 20, 4.47213595499958, 0.8944271909999159, 1.2],
    ['StudentT', [5], 0, 1.6666666666666667, 1.2909944487358056, 0, 6],
    ['StudentT', [10], 0, 1.25, 1.118033988749895, 0, 1],
    ['Exponential', [2.5], 0.4, 0.16000000000000003, 0.4, 2, 6],
    ['Uniform', [2, 7], 4.5, 2.083333333333333, 1.4433756729740643, 0, -1.2],
    ['LogNormal', [0, 1], 1.6487212707001282, 4.670774270471604, 2.1611974158950877, 6.184877138632554, 110.9363921763115],
    ['Beta', [2, 5], 0.2857142857142857, 0.025510204081632654, 0.15971914124998499, 0.5962847939999439, -0.12],
    ['Beta', [0.5, 0.5], 0.5, 0.125, 0.3535533905932738, 0, -1.5],
    ['Gamma', [9, 2], 4.5, 2.25, 1.5, 0.6666666666666666, 0.6666666666666666],
    ['F', [5, 10], 1.25, 1.3541666666666667, 1.1636866703140785, 3.867020319812938, 50.86153846153847],
    ['F', [10, 20], 1.1111111111111112, 0.43209876543209874, 0.6573421981221795, 1.8351920959819217, 6.893877551020408],
    ['NegativeBinomial', [5, 0.5], 5, 10, 3.1622776601683795, 0.9486832980505138, 1.3],
    ['NegativeBinomial', [2, 0.8], 0.5, 0.625, 0.7905694150420947, 1.8973665961010278, 4.6],
  ];
  for (const [name, params, mean, variance, sd, skew, kurt] of table) {
    const d = S[name];
    close(d.mean(...params), mean, 1e-10, `${name} mean`);
    close(d.variance(...params), variance, 1e-10, `${name} variance`);
    close(d.sd(...params), sd, 1e-10, `${name} sd`);
    close(d.skewness(...params), skew, 1e-9, `${name} skewness`);
    close(d.kurtosis(...params), kurt, 1e-9, `${name} kurtosis`);
  }
  // Degenerate or heavy-tailed moments.
  assert.ok(Number.isNaN(S.StudentT.mean(1)));
  assert.ok(Number.isNaN(S.StudentT.variance(1)));
  assert.equal(S.StudentT.variance(2), Infinity);
  assert.equal(S.StudentT.skewness(4), 0);
  assert.ok(Number.isNaN(S.StudentT.skewness(3)));
  assert.ok(Number.isNaN(S.StudentT.kurtosis(4)));
  assert.equal(S.F.mean(1, 2), Infinity);
  assert.ok(Number.isNaN(S.F.variance(1, 1)));
  assert.equal(S.F.variance(5, 3), Infinity);
  assert.ok(Number.isNaN(S.F.skewness(1, 6)));
  assert.ok(Number.isNaN(S.F.kurtosis(1, 8)));
  assert.ok(Number.isNaN(S.Geometric.skewness(1)));
  assert.ok(Number.isNaN(S.Geometric.kurtosis(1)));
  assert.ok(Number.isNaN(S.Binomial.skewness(10, 0)));
  assert.ok(Number.isNaN(S.Poisson.skewness(0)));
  assert.ok(Number.isNaN(S.Hypergeometric.skewness(20, 0, 5)));
  assert.ok(Number.isNaN(S.Hypergeometric.kurtosis(20, 0, 5)));
  assert.ok(Number.isNaN(S.Beta.mode(0.5, 0.5)));
  close(S.Beta.mode(2, 5), 0.2, 1e-15, 'Beta mode');
  assert.equal(S.Beta.mode(1, 3), 0);
  assert.equal(S.Beta.mode(3, 1), 1);
  assert.equal(S.Gamma.mode(2, 4), 0.25);
  assert.equal(S.ChiSquare.mode(10), 8);
  assert.equal(S.ChiSquare.mode(1), 0);
  assert.equal(S.Hypergeometric.mode(20, 7, 5), 2);
});

test('distribution boundaries and degenerate parameters', () => {
  // Normal symmetry and centre.
  assert.equal(S.normalCdf(5, 5, 2.5), 0.5);
  closeAbs(S.normalInvCdf(1 - 0.03, 5, 2.5) - 5, -(S.normalInvCdf(0.03, 5, 2.5) - 5), 1e-12, 'normal symmetry');
  assert.equal(S.normalInvCdf(0, 0, 1), -Infinity);
  assert.equal(S.normalInvCdf(1, 0, 1), Infinity);
  assert.equal(S.normalPdf(Infinity, 0, 1), 0);
  assert.equal(S.normalCdf(Infinity, 0, 1), 1);
  assert.equal(S.normalCdf(-Infinity, 0, 1), 0);

  // Binomial degeneracies.
  assert.equal(S.binomialPmf(0, 10, 0), 1);
  assert.equal(S.binomialPmf(1, 10, 0), 0);
  assert.equal(S.binomialPmf(10, 10, 1), 1);
  assert.equal(S.binomialCdf(0, 10, 0), 1);
  assert.equal(S.binomialCdf(9, 10, 1), 0);
  assert.equal(S.binomialCdf(10, 10, 1), 1);
  assert.equal(S.binomialInvCdf(0.999, 10, 0), 0);
  assert.equal(S.binomialInvCdf(0.5, 10, 1), 10);
  assert.equal(S.binomialInvCdf(0, 10, 1), 0);
  assert.equal(S.binomialPmf(0, 0, 0.5), 1);
  assert.equal(S.binomialCdf(0, 0, 0.5), 1);
  assert.equal(S.binomialInvCdf(0.7, 0, 0.5), 0);
  assert.equal(S.Binomial.mean(0, 0.5), 0);
  assert.equal(S.Binomial.variance(0, 0.5), 0);
  assert.equal(S.Binomial.mode(10, 0.3), 3);
  assert.equal(S.Binomial.mode(10, 0), 0);
  assert.equal(S.Binomial.mode(10, 1), 10);
  assert.equal(S.binomialPmf(2.5, 10, 0.3), 0);
  assert.equal(S.binomialPmf(-1, 10, 0.3), 0);

  // Poisson degeneracy.
  assert.equal(S.poissonPmf(0, 0), 1);
  assert.equal(S.poissonPmf(1, 0), 0);
  assert.equal(S.poissonCdf(0, 0), 1);
  assert.equal(S.poissonSf(0, 0), 0);
  assert.equal(S.poissonInvCdf(0.99, 0), 0);
  assert.equal(S.poissonInvCdf(1, 4), Infinity);
  assert.equal(S.Poisson.mean(0), 0);
  assert.equal(S.Poisson.mode(2.7), 2);
  assert.equal(S.poissonPmf(1.2, 3), 0);

  // Geometric support starts at 1.
  assert.equal(S.geometricPmf(0, 0.3), 0);
  assert.equal(S.geometricCdf(0, 0.3), 0);
  assert.equal(S.geometricCdf(1, 0.3), 0.3);
  close(S.geometricCdf(2, 0.3), 0.51, 1e-15, 'geometric cdf(2)');
  close(S.geometricSf(5, 0.3), Math.pow(0.7, 5), 1e-15, 'geometric sf(5)');
  assert.equal(S.geometricInvCdf(0.3, 0.3), 1);
  assert.equal(S.geometricInvCdf(0.3000000001, 0.3), 2);
  assert.equal(S.geometricInvCdf(0, 0.3), 1);
  assert.equal(S.geometricInvCdf(1, 0.3), Infinity);
  close(S.geometricInvCdf(1 - 1e-9, 0.3), Math.ceil(Math.log(1e-9) / Math.log(0.7)), 1e-12, 'geometric tail quantile');
  assert.equal(S.geometricPmf(1, 1), 1);
  assert.equal(S.geometricCdf(5, 1), 1);
  assert.equal(S.geometricInvCdf(0.5, 1), 1);
  assert.equal(S.Geometric.median(1), 1);
  assert.equal(S.Geometric.median(0.5), 1);
  assert.equal(S.Geometric.median(0.3), 2);
  assert.equal(S.Geometric.variance(1), 0);

  // Hypergeometric degeneracies and support.
  assert.equal(S.hypergeometricPmf(0, 20, 0, 5), 1);
  assert.equal(S.hypergeometricPmf(1, 20, 0, 5), 0);
  assert.equal(S.hypergeometricCdf(0, 20, 0, 5), 1);
  assert.equal(S.hypergeometricInvCdf(0.99, 20, 0, 5), 0);
  assert.equal(S.hypergeometricPmf(5, 20, 20, 5), 1);
  assert.equal(S.hypergeometricCdf(4, 20, 20, 5), 0);
  assert.equal(S.hypergeometricInvCdf(0.01, 20, 20, 5), 5);
  assert.equal(S.hypergeometricPmf(2.5, 20, 7, 5), 0);
  assert.deepEqual(S.Hypergeometric.support(20, 7, 5), [0, 5]);
  assert.deepEqual(S.Hypergeometric.support(20, 7, 18), [5, 7]);
  assert.equal(S.Hypergeometric.variance(1, 0, 0), 0);
  assert.equal(S.hypergeometricInvCdf(0, 20, 7, 5), 0);
  assert.equal(S.hypergeometricInvCdf(1, 20, 7, 5), 5);

  // Negative binomial degeneracy.
  assert.equal(S.negativeBinomialPmf(0, 3, 1), 1);
  assert.equal(S.negativeBinomialPmf(2, 3, 1), 0);
  assert.equal(S.negativeBinomialCdf(0, 3, 1), 1);
  assert.equal(S.negativeBinomialInvCdf(0.99, 3, 1), 0);
  assert.equal(S.negativeBinomialInvCdf(1, 3, 0.5), Infinity);
  assert.equal(S.negativeBinomialPmf(1.5, 3, 0.5), 0);
  assert.equal(S.negativeBinomialPmf(3, 5, 0.5), 35 / 256);

  // Chi-square endpoint limits.
  assert.equal(S.chiSquarePdf(0, 2), 0.5);
  assert.equal(S.chiSquarePdf(0, 1), Infinity);
  assert.equal(S.chiSquarePdf(0, 4), 0);
  assert.equal(S.chiSquarePdf(-1, 4), 0);
  assert.equal(S.chiSquareCdf(0, 4), 0);
  assert.equal(S.chiSquareSf(0, 4), 1);
  assert.equal(S.chiSquareInvCdf(0, 4), 0);
  assert.equal(S.chiSquareInvCdf(1, 4), Infinity);
  close(S.chiSquareCdf(2, 2), 1 - Math.exp(-1), 1e-14, 'chi2(2) is exponential(1/2)');
  close(S.chiSquareInvCdf(0.95, 2), -2 * Math.log(0.05), 1e-12, 'chi2(2) quantile closed form');

  // Student t closed forms.
  close(S.studentTCdf(1, 1), 0.75, 1e-14, 'Cauchy cdf(1)');
  close(S.studentTInvCdf(0.75, 1), 1, 1e-12, 'Cauchy quantile(0.75)');
  close(S.studentTCdf(1, 2), 0.5 + 1 / (2 * Math.sqrt(3)), 1e-13, 't(2) cdf(1)');
  close(S.studentTInvCdf(0.95, 2), Math.SQRT2 * 0.9 / Math.sqrt(1 - 0.81), 1e-12, 't(2) quantile closed form');
  assert.equal(S.studentTInvCdf(0, 5), -Infinity);
  assert.equal(S.studentTInvCdf(1, 5), Infinity);
  assert.equal(S.studentTInvCdf(0.5, 5), 0);
  close(S.studentTPdf(0, 1), 1 / Math.PI, 1e-15, 'Cauchy density at 0');
  assert.equal(S.studentTPdf(Infinity, 5), 0);
  assert.equal(S.StudentT.median(3), 0);

  // Exponential and uniform.
  close(S.exponentialInvCdf(0.5, 2.5), Math.LN2 / 2.5, 1e-15, 'exponential median');
  close(S.exponentialCdf(0.5, 2.5), 1 - Math.exp(-1.25), 1e-15, 'exponential cdf');
  assert.equal(S.exponentialPdf(-1, 1), 0);
  assert.equal(S.exponentialInvCdf(1, 1), Infinity);
  assert.equal(S.exponentialInvCdf(0, 1), 0);
  assert.equal(S.uniformPdf(1.99, 2, 7), 0);
  assert.equal(S.uniformPdf(7.01, 2, 7), 0);
  assert.equal(S.uniformCdf(1, 2, 7), 0);
  assert.equal(S.uniformCdf(8, 2, 7), 1);
  assert.equal(S.uniformInvCdf(0, 2, 7), 2);
  assert.equal(S.uniformInvCdf(1, 2, 7), 7);
  assert.equal(S.uniformInvCdf(0.25, 2, 7), 3.25);

  // Log-normal, beta, gamma and F endpoints.
  assert.equal(S.logNormalCdf(0, 0, 1), 0);
  close(S.logNormalCdf(Math.exp(0.7), 0.7, 0.4), 0.5, 1e-14, 'log-normal median');
  assert.equal(S.logNormalInvCdf(0.5, 0.7, 0.4), Math.exp(0.7));
  assert.equal(S.logNormalInvCdf(0, 0, 1), 0);
  assert.equal(S.logNormalInvCdf(1, 0, 1), Infinity);
  assert.equal(S.betaPdf(0, 2, 5), 0);
  assert.equal(S.betaPdf(0, 1, 5), 5);
  assert.equal(S.betaPdf(1, 1, 3), 0);
  assert.equal(S.betaPdf(1, 3, 1), 3);
  assert.equal(S.betaPdf(1, 1, 1), 1);
  assert.equal(S.betaPdf(0, 0.5, 0.5), Infinity);
  assert.equal(S.betaPdf(1, 0.5, 0.5), Infinity);
  assert.equal(S.betaPdf(-0.1, 2, 5), 0);
  assert.equal(S.betaCdf(0, 2, 5), 0);
  assert.equal(S.betaCdf(1, 2, 5), 1);
  assert.equal(S.gammaPdf(0, 1, 2), 2);
  assert.equal(S.gammaPdf(0, 2, 2), 0);
  assert.equal(S.gammaPdf(0, 0.5, 2), Infinity);
  assert.equal(S.gammaCdf(0, 2, 2), 0);
  assert.equal(S.gammaInvCdf(0, 2, 2), 0);
  assert.equal(S.gammaInvCdf(1, 2, 2), Infinity);
  close(S.gammaCdf(1, 2, 3), 1 - 4 * Math.exp(-3), 1e-13, 'gamma(2,3) cdf closed form');
  assert.equal(S.fCdf(0, 5, 10), 0);
  assert.equal(S.fCdf(Infinity, 5, 10), 1);
  assert.equal(S.fInvCdf(0, 5, 10), 0);
  assert.equal(S.fInvCdf(1, 5, 10), Infinity);
  close(S.fCdf(1, 1, 1), 0.5, 1e-14, 'F(1,1) median is 1');
  for (const p of [0.01, 0.05, 0.25, 0.5]) {
    close(S.fInvCdf(p, 5, 10) * S.fInvCdf(1 - p, 10, 5), 1, 1e-9, `F reciprocal symmetry at ${p}`);
  }
});

test('distribution validation raises StatisticsError', () => {
  throwsStat(() => S.normalPdf(0, 0, 0), /greater than zero/);
  throwsStat(() => S.normalPdf(0, 0, -1), /greater than zero/);
  throwsStat(() => S.normalCdf(NaN), /must be a number/);
  throwsStat(() => S.normalInvCdf(1.2), /between 0 and 1/);
  throwsStat(() => S.binomialPmf(1, -1, 0.5), /non-negative integer/);
  throwsStat(() => S.binomialPmf(1, 10.5, 0.5), /integer/);
  throwsStat(() => S.binomialPmf(1, 10, 1.5), /between 0 and 1/);
  throwsStat(() => S.poissonPmf(1, -2), /non-negative/);
  throwsStat(() => S.geometricPmf(1, 0), /greater than zero/);
  throwsStat(() => S.geometricPmf(1, 1.2), /between 0 and 1/);
  throwsStat(() => S.hypergeometricPmf(1, 10, 11, 5), /K must not exceed N/);
  throwsStat(() => S.hypergeometricPmf(1, 10, 5, 11), /n must not exceed N/);
  throwsStat(() => S.hypergeometricPmf(1, 0, 0, 0), /positive integer/);
  throwsStat(() => S.chiSquarePdf(1, 0), /greater than zero/);
  throwsStat(() => S.studentTPdf(0, 0), /greater than zero/);
  throwsStat(() => S.exponentialPdf(1, 0), /greater than zero/);
  throwsStat(() => S.uniformPdf(1, 5, 5), /greater than a/);
  throwsStat(() => S.uniformPdf(1, 5, 2), /greater than a/);
  throwsStat(() => S.logNormalPdf(1, 0, 0), /greater than zero/);
  throwsStat(() => S.betaPdf(0.5, 0, 2), /greater than zero/);
  throwsStat(() => S.gammaPdf(1, 0, 2), /greater than zero/);
  throwsStat(() => S.fPdf(1, 0, 2), /greater than zero/);
  throwsStat(() => S.negativeBinomialPmf(1, 0, 0.5), /greater than zero/);
  throwsStat(() => S.negativeBinomialPmf(1, 2, 0), /greater than zero/);
  throwsStat(() => S.betaInvCdf(-0.01, 2, 3), /between 0 and 1/);
  throwsStat(() => S.betaInvCdf(1.01, 2, 3), /between 0 and 1/);
});

// ---------------------------------------------------------------------------
// Sampling, combinatorics and randomness
// ---------------------------------------------------------------------------

test('seeded sampling is deterministic and statistically plausible', () => {
  const rngA = S.createRng(42);
  const rngB = S.createRng(42);
  const seqA = Array.from({ length: 8 }, () => rngA());
  const seqB = Array.from({ length: 8 }, () => rngB());
  assert.deepEqual(seqA, seqB);
  assert.ok(seqA.every(v => v >= 0 && v < 1));
  assert.notDeepEqual(seqA, Array.from({ length: 8 }, () => S.createRng(43)()));
  const stringRng1 = S.createRng('formularly');
  const stringRng2 = S.createRng('formularly');
  const stringSeq1 = Array.from({ length: 5 }, () => stringRng1());
  const stringSeq2 = Array.from({ length: 5 }, () => stringRng2());
  assert.deepEqual(stringSeq1, stringSeq2);
  assert.notEqual(S.createRng('a')(), S.createRng('b')());

  const dieRng = S.createRng(7);
  for (let i = 0; i < 200; i++) {
    const roll = dieRng.int(1, 6);
    assert.ok(Number.isInteger(roll) && roll >= 1 && roll <= 6);
  }
  const uint = S.createRng(3)();
  assert.ok(Number.isInteger(S.createRng(3).uint32()));
  assert.ok(uint >= 0 && uint < 1);
  throwsStat(() => S.createRng(1).int(5, 2), /max must be greater/);

  const normalDraws = S.sampleDistribution('normal', [10, 2], { size: 4000, rng: S.createRng(12345) });
  assert.equal(normalDraws.length, 4000);
  assert.ok(normalDraws.every(Number.isFinite));
  closeAbs(S.mean(normalDraws), 10, 0.15, 'sampled normal mean');
  closeAbs(S.stdSample(normalDraws), 2, 0.12, 'sampled normal sd');

  const uniformDraws = S.sampleDistribution(S.Uniform, [2, 5], { size: 1500, rng: S.createRng(99) });
  assert.ok(uniformDraws.every(v => v >= 2 && v < 5));
  closeAbs(S.mean(uniformDraws), 3.5, 0.12, 'sampled uniform mean');

  const binomialDraws = S.sampleDistribution('binomial', [10, 0.4], { size: 2500, rng: S.createRng('binom') });
  assert.ok(binomialDraws.every(k => Number.isInteger(k) && k >= 0 && k <= 10));
  closeAbs(S.mean(binomialDraws), 4, 0.15, 'sampled binomial mean');

  const poissonDraws = S.sampleDistribution('poisson', [3], { size: 2000, rng: S.createRng(2024) });
  assert.ok(poissonDraws.every(k => Number.isInteger(k) && k >= 0));
  closeAbs(S.mean(poissonDraws), 3, 0.18, 'sampled Poisson mean');
  assert.equal(S.sampleDistribution('normal', [0, 1], { size: 0, rng: S.createRng(1) }).length, 0);
  throwsStat(() => S.sampleDistribution('normal', [0, 1], { size: 1, rng: () => 2 }), /rng must return/);
  throwsStat(() => S.sampleDistribution('nope', [], { size: 1 }), /unknown distribution/);
  throwsStat(() => S.sampleDistribution('normal', [0, -1], { size: 1, rng: () => 0.5 }), /greater than zero/);
});

test('combinatorics helpers return exact integers where representable', () => {
  assert.equal(S.factorial(0), 1);
  assert.equal(S.factorial(1), 1);
  assert.equal(S.factorial(10), 3628800);
  assert.equal(S.factorial(20), 2432902008176640000);
  close(S.factorial(170), 7.257415615307999e306, 1e-13, '170!');
  assert.equal(S.factorial(171), Infinity);
  assert.equal(S.nCr(10, 3), 120);
  assert.equal(S.nCr(52, 5), 2598960);
  assert.equal(S.nCr(0, 0), 1);
  assert.equal(S.nCr(5, 6), 0);
  assert.equal(S.nCr(5, -1), 0);
  assert.equal(S.nCr(100000, 3), 166661666700000);
  assert.equal(S.nCr(20, 10), 184756);
  assert.equal(S.nPr(10, 3), 720);
  assert.equal(S.nPr(52, 5), 311875200);
  assert.equal(S.nPr(5, 0), 1);
  assert.equal(S.nPr(5, 6), 0);
  close(S.nCr(100, 50), 1.0089134454556419e29, 1e-13, 'C(100,50)');
  close(Math.exp(S.logChoose(10, 3)), 120, 1e-13, 'exp(logChoose)');
  close(Math.exp(S.logChoose(200, 100)) / S.nCr(200, 100), 1, 1e-12, 'logChoose large');
  close(S.factorial(25) / S.nCr(25, 12), S.factorial(12) * S.factorial(13), 1e-12, '25! / C(25,12) = 12!·13!');
  throwsStat(() => S.factorial(-1), /non-negative/);
  throwsStat(() => S.factorial(2.5), /integer/);
  throwsStat(() => S.nCr(-1, 2), /non-negative/);
  throwsStat(() => S.nCr(5.5, 2), /integer/);
  throwsStat(() => S.nPr(5, 1.5), /integer/);
});

test('modules stay dependency-free and avoid dynamic evaluation', () => {
  const files = [
    'statistics-common.js',
    'special-functions.js',
    'statistics-descriptive.js',
    'statistics-regression.js',
    'statistics-distributions.js',
    'statistics.js',
  ];
  let totalBytes = 0;
  for (const file of files) {
    const source = fs.readFileSync(path.join(CORE_DIR, file), 'utf8');
    totalBytes += source.length;
    assert.ok(source.length > 200, `${file} is populated`);
    assert.ok(source.endsWith('\n'), `${file} ends with a newline`);
    assert.ok(!/\beval\s*\(/.test(source), `${file} does not use eval`);
    assert.ok(!/new\s+Function\b/.test(source), `${file} does not use the Function constructor`);
    assert.ok(!/\brequire\s*\(/.test(source), `${file} does not use require`);
    assert.ok(!/\bprocess\./.test(source), `${file} does not reference process`);
    assert.ok(!/\bwindow\.|\bdocument\./.test(source), `${file} does not touch the DOM`);
    assert.ok(!/console\.(log|debug|warn|error)/.test(source), `${file} has no console logging`);
    for (const match of source.matchAll(/from\s+['"]([^'"]+)['"]/g)) {
      assert.ok(match[1].startsWith('./'), `${file} imports only local modules (found ${match[1]})`);
    }
  }
  assert.ok(totalBytes > 40000, 'engine source is substantial');
});

test('throughput smoke check completes quickly', () => {
  const start = performance.now();
  let acc = 0;
  for (let i = 0; i < 2000; i++) {
    const x = -6 + i * 0.006;
    acc += S.normalCdf(x);
    acc += S.normalPdf(x);
  }
  for (let i = 1; i < 400; i++) {
    acc += S.normalInvCdf(i / 401);
  }
  for (let i = 1; i < 60; i++) {
    acc += S.studentTInvCdf(0.5 + i / 130, 10);
    acc += S.chiSquareInvCdf(i / 61, 7);
  }
  const elapsed = performance.now() - start;
  assert.ok(Number.isFinite(acc));
  assert.ok(elapsed < 5000, `throughput check took ${elapsed.toFixed(1)} ms`);
});
