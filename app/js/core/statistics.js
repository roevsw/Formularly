/**
 * Statistics and probability engine — public entry point.
 *
 * Re-exports the complete engine:
 *   • statistics-common.js        validation, combinatorics, seeded RNG
 *   • special-functions.js        logGamma/gamma/beta, incomplete gamma/beta, erf
 *   • statistics-descriptive.js   means, quantiles, dispersion, shape, frequency
 *   • statistics-regression.js    correlation, linear/polynomial/non-linear fits
 *   • statistics-distributions.js probability distributions and sampling
 *
 * Also exposes a name → function registry (STAT_FUNCTIONS) for calculator
 * dispatch, e.g. evaluateStatistics('normalcdf', [1.96, 0, 1]).
 */
import * as common from './statistics-common.js';
import * as special from './special-functions.js';
import * as descriptive from './statistics-descriptive.js';
import * as regression from './statistics-regression.js';
import * as distributions from './statistics-distributions.js';

export * from './statistics-common.js';
export * from './special-functions.js';
export * from './statistics-descriptive.js';
export * from './statistics-regression.js';
export * from './statistics-distributions.js';

import { StatisticsError } from './statistics-common.js';
import { getDistribution } from './statistics-distributions.js';

// ---------------------------------------------------------------------------
// Generic distribution accessors
// ---------------------------------------------------------------------------

/** PDF (continuous) or PMF (discrete) of a named distribution. */
export function distributionPdf(name, x, ...params) {
  const dist = getDistribution(name);
  const fn = dist.pdf ?? dist.pmf;
  return fn(x, ...params);
}

/** PMF of a discrete distribution by name (alias of distributionPdf). */
export function distributionPmf(name, k, ...params) {
  const dist = getDistribution(name);
  if (typeof dist.pmf !== 'function') {
    throw new StatisticsError(`distribution "${name}" is continuous and has no PMF`, 'EINVAL');
  }
  return dist.pmf(k, ...params);
}

/** CDF of a named distribution. */
export function distributionCdf(name, x, ...params) {
  return getDistribution(name).cdf(x, ...params);
}

/** Survival function 1 − CDF of a named distribution. */
export function distributionSf(name, x, ...params) {
  return getDistribution(name).sf(x, ...params);
}

/** Inverse CDF of a named distribution. */
export function distributionInvCdf(name, p, ...params) {
  return getDistribution(name).invCdf(p, ...params);
}

// ---------------------------------------------------------------------------
// Calculator-friendly function registry
// ---------------------------------------------------------------------------

const distRegistry = {
  normalpdf: distributions.normalPdf,
  normalcdf: distributions.normalCdf,
  normalsf: distributions.normalSf,
  normalinv: distributions.normalInvCdf,
  normalinvcdf: distributions.normalInvCdf,
  invnorm: distributions.normalInvCdf,
  binompdf: distributions.binomialPmf,
  binompmf: distributions.binomialPmf,
  binomialpdf: distributions.binomialPmf,
  binomialpmf: distributions.binomialPmf,
  binomcdf: distributions.binomialCdf,
  binomialcdf: distributions.binomialCdf,
  binomsf: distributions.binomialSf,
  binomialsf: distributions.binomialSf,
  binominv: distributions.binomialInvCdf,
  binomialinv: distributions.binomialInvCdf,
  binominvcdf: distributions.binomialInvCdf,
  binomialinvcdf: distributions.binomialInvCdf,
  poissonpdf: distributions.poissonPmf,
  poissonpmf: distributions.poissonPmf,
  poissoncdf: distributions.poissonCdf,
  poissonsf: distributions.poissonSf,
  poissoninv: distributions.poissonInvCdf,
  poissoninvcdf: distributions.poissonInvCdf,
  geompdf: distributions.geometricPmf,
  geompmf: distributions.geometricPmf,
  geometricpdf: distributions.geometricPmf,
  geometricpmf: distributions.geometricPmf,
  geomcdf: distributions.geometricCdf,
  geometriccdf: distributions.geometricCdf,
  geomsf: distributions.geometricSf,
  geometricsf: distributions.geometricSf,
  geominv: distributions.geometricInvCdf,
  geometricinv: distributions.geometricInvCdf,
  geometricinvcdf: distributions.geometricInvCdf,
  hypergeopdf: distributions.hypergeometricPmf,
  hypergeopmf: distributions.hypergeometricPmf,
  hypergeometricpdf: distributions.hypergeometricPmf,
  hypergeometricpmf: distributions.hypergeometricPmf,
  hypergeocdf: distributions.hypergeometricCdf,
  hypergeometriccdf: distributions.hypergeometricCdf,
  hypergeosf: distributions.hypergeometricSf,
  hypergeometricsf: distributions.hypergeometricSf,
  hypergeoinv: distributions.hypergeometricInvCdf,
  hypergeometricinv: distributions.hypergeometricInvCdf,
  hypergeometricinvcdf: distributions.hypergeometricInvCdf,
  chi2pdf: distributions.chiSquarePdf,
  chisquarepdf: distributions.chiSquarePdf,
  chi2cdf: distributions.chiSquareCdf,
  chisquarecdf: distributions.chiSquareCdf,
  chi2sf: distributions.chiSquareSf,
  chisquaresf: distributions.chiSquareSf,
  chi2inv: distributions.chiSquareInvCdf,
  chisquareinv: distributions.chiSquareInvCdf,
  chi2invcdf: distributions.chiSquareInvCdf,
  chisquareinvcdf: distributions.chiSquareInvCdf,
  tpdf: distributions.studentTPdf,
  studenttpdf: distributions.studentTPdf,
  tcdf: distributions.studentTCdf,
  studenttcdf: distributions.studentTCdf,
  tsf: distributions.studentTSf,
  studenttsf: distributions.studentTSf,
  tinv: distributions.studentTInvCdf,
  studenttinv: distributions.studentTInvCdf,
  studenttinvcdf: distributions.studentTInvCdf,
  exppdf: distributions.exponentialPdf,
  exponentialpdf: distributions.exponentialPdf,
  expcdf: distributions.exponentialCdf,
  exponentialcdf: distributions.exponentialCdf,
  expsf: distributions.exponentialSf,
  exponentialsf: distributions.exponentialSf,
  expinv: distributions.exponentialInvCdf,
  exponentialinv: distributions.exponentialInvCdf,
  exponentialinvcdf: distributions.exponentialInvCdf,
  uniformpdf: distributions.uniformPdf,
  uniformcdf: distributions.uniformCdf,
  uniformsf: distributions.uniformSf,
  uniforminv: distributions.uniformInvCdf,
  uniforminvcdf: distributions.uniformInvCdf,
  lognormalpdf: distributions.logNormalPdf,
  lognormalcdf: distributions.logNormalCdf,
  lognormalsf: distributions.logNormalSf,
  lognormalinv: distributions.logNormalInvCdf,
  lognormalinvcdf: distributions.logNormalInvCdf,
  betapdf: distributions.betaPdf,
  betacdf: distributions.betaCdf,
  betasf: distributions.betaSf,
  betainv: distributions.betaInvCdf,
  betainvcdf: distributions.betaInvCdf,
  gammapdf: distributions.gammaPdf,
  gammacdf: distributions.gammaCdf,
  gammasf: distributions.gammaSf,
  gammainv: distributions.gammaInvCdf,
  gammainvcdf: distributions.gammaInvCdf,
  fpdf: distributions.fPdf,
  fcdf: distributions.fCdf,
  fsf: distributions.fSf,
  finv: distributions.fInvCdf,
  finvcdf: distributions.fInvCdf,
  negbinpdf: distributions.negativeBinomialPmf,
  negbinpmf: distributions.negativeBinomialPmf,
  negativebinomialpdf: distributions.negativeBinomialPmf,
  negativebinomialpmf: distributions.negativeBinomialPmf,
  negbincdf: distributions.negativeBinomialCdf,
  negativebinomialcdf: distributions.negativeBinomialCdf,
  negbinsf: distributions.negativeBinomialSf,
  negativebinomialsf: distributions.negativeBinomialSf,
  negbininv: distributions.negativeBinomialInvCdf,
  negativebinomialinv: distributions.negativeBinomialInvCdf,
  negativebinomialinvcdf: distributions.negativeBinomialInvCdf,
};

/**
 * Name → function registry for evaluating statistics from calculator input.
 * Keys are lower-case, without spaces or underscores.
 */
export const STAT_FUNCTIONS = Object.freeze({
  // Descriptive statistics
  sum: descriptive.sum,
  sumsq: descriptive.sumSquares,
  count: descriptive.count,
  min: descriptive.min,
  max: descriptive.max,
  range: descriptive.range,
  mean: descriptive.mean,
  average: descriptive.mean,
  avg: descriptive.mean,
  weightedmean: descriptive.weightedMean,
  geomean: descriptive.geometricMean,
  geometricmean: descriptive.geometricMean,
  harmean: descriptive.harmonicMean,
  harmonicmean: descriptive.harmonicMean,
  rms: descriptive.rms,
  trimmean: descriptive.trimmedMean,
  trimmedmean: descriptive.trimmedMean,
  median: descriptive.median,
  mode: descriptive.mode,
  quantile: descriptive.quantile,
  percentile: descriptive.percentile,
  quartiles: descriptive.quartiles,
  iqr: values => descriptive.quartiles(values).iqr,
  mad: descriptive.medianAbsoluteDeviation,
  medabsdev: descriptive.medianAbsoluteDeviation,
  meandev: descriptive.meanAbsoluteDeviation,
  variance: descriptive.variance,
  var: descriptive.variance,
  vars: descriptive.varianceSample,
  varp: descriptive.variancePopulation,
  variancep: descriptive.variancePopulation,
  stdev: descriptive.stdSample,
  std: descriptive.stdSample,
  stds: descriptive.stdSample,
  stdevp: descriptive.stdPopulation,
  stdp: descriptive.stdPopulation,
  stderr: descriptive.standardError,
  skewness: descriptive.skewness,
  kurtosis: descriptive.kurtosis,
  cv: descriptive.coefficientOfVariation,
  zscores: descriptive.zScores,
  freqtable: descriptive.frequencyTable,
  frequencytable: descriptive.frequencyTable,
  describe: descriptive.describe,
  // Combinatorics
  factorial: common.factorial,
  ncr: common.nCr,
  comb: common.nCr,
  npr: common.nPr,
  perm: common.nPr,
  // Correlation and regression
  covariance: regression.covariance,
  correlation: regression.correlation,
  spearman: regression.rankCorrelation,
  linreg: regression.linearRegression,
  linearreg: regression.linearRegression,
  linearregression: regression.linearRegression,
  quadreg: regression.quadraticRegression,
  quadraticreg: regression.quadraticRegression,
  expreg: regression.exponentialRegression,
  exponentialreg: regression.exponentialRegression,
  lnreg: regression.logarithmicRegression,
  logreg: regression.logarithmicRegression,
  powreg: regression.powerRegression,
  powerreg: regression.powerRegression,
  regress: regression.regress,
  // Distributions
  ...distRegistry,
  pdf: distributionPdf,
  pmf: distributionPmf,
  cdf: distributionCdf,
  sf: distributionSf,
  invcdf: distributionInvCdf,
});

/** Sorted list of names accepted by evaluateStatistics(). */
export const STAT_FUNCTION_NAMES = Object.freeze(Object.keys(STAT_FUNCTIONS).sort());

/**
 * Evaluate a named statistics or probability function with positional
 * arguments. Names are case-insensitive and ignore spaces, underscores and
 * hyphens, so 'normalCdf', 'normal_cdf' and 'normalfn' variants resolve to the
 * same entry.
 */
export function evaluateStatistics(name, args = []) {
  if (!Array.isArray(args)) throw new StatisticsError('arguments must be an array', 'EINVAL');
  const key = String(name ?? '')
    .toLowerCase()
    .replace(/[\s_-]/g, '');
  const fn = STAT_FUNCTIONS[key];
  if (typeof fn !== 'function') {
    throw new StatisticsError(`unknown statistics function "${name}"`, 'EINVAL');
  }
  return fn(...args);
}

const api = {
  ...common,
  ...special,
  ...descriptive,
  ...regression,
  ...distributions,
  distributionPdf,
  distributionPmf,
  distributionCdf,
  distributionSf,
  distributionInvCdf,
  STAT_FUNCTIONS,
  STAT_FUNCTION_NAMES,
  evaluateStatistics,
};
delete api.default;

export default api;
