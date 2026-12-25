/**
 * Descriptive statistics for one-variable samples:
 * sums, means, medians, modes, quantiles, dispersion, shape and frequency tables.
 *
 * All functions accept an array (or iterable) of finite numbers and never
 * mutate it. Invalid input raises StatisticsError with a specific message.
 */
import { StatisticsError, assertProbability, toNumbers, toPairs } from './statistics-common.js';

function sortedCopy(values) {
  return values.slice().sort((a, b) => a - b);
}

/** Arithmetic sum of a sample. */
export function sum(values) {
  const data = toNumbers(values);
  let total = 0;
  for (let i = 0; i < data.length; i++) total += data[i];
  return total;
}

/** Sum of squares of a sample. */
export function sumSquares(values) {
  const data = toNumbers(values);
  let total = 0;
  for (let i = 0; i < data.length; i++) total += data[i] * data[i];
  return total;
}

/** Sum of element-wise products of two equal-length samples. */
export function sumProducts(xs, ys) {
  const [x, y] = toPairs(xs, ys, 1);
  let total = 0;
  for (let i = 0; i < x.length; i++) total += x[i] * y[i];
  return total;
}

/** Number of values in a sample (after validation). */
export function count(values) {
  return toNumbers(values).length;
}

/** Smallest value in a sample. */
export function min(values) {
  const data = toNumbers(values);
  let best = data[0];
  for (let i = 1; i < data.length; i++) if (data[i] < best) best = data[i];
  return best;
}

/** Largest value in a sample. */
export function max(values) {
  const data = toNumbers(values);
  let best = data[0];
  for (let i = 1; i < data.length; i++) if (data[i] > best) best = data[i];
  return best;
}

/** max − min. */
export function range(values) {
  const data = toNumbers(values);
  let lo = data[0];
  let hi = data[0];
  for (let i = 1; i < data.length; i++) {
    if (data[i] < lo) lo = data[i];
    if (data[i] > hi) hi = data[i];
  }
  return hi - lo;
}

/** Arithmetic mean. */
export function mean(values) {
  const data = toNumbers(values);
  let total = 0;
  for (let i = 0; i < data.length; i++) total += data[i];
  return total / data.length;
}

/** Weighted arithmetic mean; weights must be non-negative with a positive total. */
export function weightedMean(values, weights) {
  const [data, w] = toPairs(values, weights, 1);
  let numerator = 0;
  let denominator = 0;
  for (let i = 0; i < data.length; i++) {
    if (w[i] < 0) throw new StatisticsError(`weights[${i}] must be non-negative (received ${w[i]})`, 'EDOMAIN');
    numerator += data[i] * w[i];
    denominator += w[i];
  }
  if (!(denominator > 0)) throw new StatisticsError('weights must have a positive sum', 'EDOMAIN');
  return numerator / denominator;
}

/** Geometric mean; every value must be strictly positive. */
export function geometricMean(values) {
  const data = toNumbers(values);
  let logSum = 0;
  for (let i = 0; i < data.length; i++) {
    if (!(data[i] > 0)) {
      throw new StatisticsError(`geometricMean requires strictly positive values (values[${i}] = ${data[i]})`, 'EDOMAIN');
    }
    logSum += Math.log(data[i]);
  }
  return Math.exp(logSum / data.length);
}

/** Harmonic mean; every value must be strictly positive. */
export function harmonicMean(values) {
  const data = toNumbers(values);
  let reciprocalSum = 0;
  for (let i = 0; i < data.length; i++) {
    if (!(data[i] > 0)) {
      throw new StatisticsError(`harmonicMean requires strictly positive values (values[${i}] = ${data[i]})`, 'EDOMAIN');
    }
    reciprocalSum += 1 / data[i];
  }
  return data.length / reciprocalSum;
}

/** Root mean square (quadratic mean). */
export function rms(values) {
  const data = toNumbers(values);
  let total = 0;
  for (let i = 0; i < data.length; i++) total += data[i] * data[i];
  return Math.sqrt(total / data.length);
}

/**
 * Trimmed mean: discard floor(n · proportion) values from each end, then average.
 * proportion must satisfy 0 <= proportion < 0.5.
 */
export function trimmedMean(values, proportion = 0.1) {
  const data = toNumbers(values);
  if (typeof proportion !== 'number' || !Number.isFinite(proportion) || proportion < 0 || proportion >= 0.5) {
    throw new StatisticsError('proportion must be a finite number in [0, 0.5)', 'EDOMAIN');
  }
  const sorted = sortedCopy(data);
  const cut = Math.floor(sorted.length * proportion);
  if (2 * cut >= sorted.length) {
    throw new StatisticsError('trimming proportion removes every value', 'EDOMAIN');
  }
  let total = 0;
  for (let i = cut; i < sorted.length - cut; i++) total += sorted[i];
  return total / (sorted.length - 2 * cut);
}

/** Median: middle value, or the mean of the two middle values for even n. */
export function median(values) {
  const sorted = sortedCopy(toNumbers(values));
  const n = sorted.length;
  const mid = n >> 1;
  return n % 2 === 1 ? sorted[mid] : (sorted[mid - 1] + sorted[mid]) / 2;
}

/** All values tied for the highest frequency, sorted ascending. */
export function mode(values) {
  const data = toNumbers(values);
  const counts = new Map();
  let best = 0;
  for (const value of data) {
    const next = (counts.get(value) || 0) + 1;
    counts.set(value, next);
    if (next > best) best = next;
  }
  const modes = [];
  for (const [value, frequency] of counts) if (frequency === best) modes.push(value);
  return modes.sort((a, b) => a - b);
}

/**
 * Quantile with linear interpolation between order statistics (type 7, the
 * default used by NumPy, R and Excel PERCENTILE.INC). p = 0 gives the minimum
 * and p = 1 the maximum.
 */
export function quantile(values, p) {
  assertProbability(p, 'p');
  const sorted = sortedCopy(toNumbers(values));
  const n = sorted.length;
  if (n === 1) return sorted[0];
  if (p === 0) return sorted[0];
  if (p === 1) return sorted[n - 1];
  const h = (n - 1) * p;
  const lo = Math.floor(h);
  const hi = Math.ceil(h);
  if (lo === hi) return sorted[lo];
  return sorted[lo] + (h - lo) * (sorted[hi] - sorted[lo]);
}

/** Percentile k in [0, 100] using the same interpolation as quantile(). */
export function percentile(values, k) {
  if (typeof k !== 'number' || !Number.isFinite(k) || k < 0 || k > 100) {
    throw new StatisticsError(`k must be between 0 and 100 (received ${k})`, 'EDOMAIN');
  }
  return quantile(values, k / 100);
}

/** Three quartiles and the interquartile range. */
export function quartiles(values) {
  const data = toNumbers(values);
  const q1 = quantile(data, 0.25);
  const q2 = quantile(data, 0.5);
  const q3 = quantile(data, 0.75);
  return { q1, q2, q3, iqr: q3 - q1 };
}

/** Five-number summary plus interquartile range and sample size. */
export function fiveNumberSummary(values) {
  const data = toNumbers(values);
  const sorted = sortedCopy(data);
  const n = sorted.length;
  const q1 = quantile(sorted, 0.25);
  const med = quantile(sorted, 0.5);
  const q3 = quantile(sorted, 0.75);
  return { min: sorted[0], q1, median: med, q3, max: sorted[n - 1], iqr: q3 - q1, n };
}

/**
 * Variance. `sample` defaults to true (divides by n − 1); pass
 * { sample: false } for the population variance (divides by n).
 */
export function variance(values, { sample = true } = {}) {
  const data = toNumbers(values);
  const n = data.length;
  if (sample && n < 2) {
    throw new StatisticsError('sample variance requires at least two values', 'EDOMAIN');
  }
  let total = 0;
  for (let i = 0; i < n; i++) total += data[i];
  const mu = total / n;
  let sumSquaredDeviations = 0;
  for (let i = 0; i < n; i++) {
    const d = data[i] - mu;
    sumSquaredDeviations += d * d;
  }
  return sumSquaredDeviations / (sample ? n - 1 : n);
}

/** Sample variance (divides by n − 1). */
export function varianceSample(values) {
  return variance(values, { sample: true });
}

/** Population variance (divides by n). */
export function variancePopulation(values) {
  return variance(values, { sample: false });
}

/** Standard deviation; sample by default, population with { sample: false }. */
export function std(values, { sample = true } = {}) {
  return Math.sqrt(variance(values, { sample }));
}

/** Sample standard deviation (n − 1 denominator). */
export function stdSample(values) {
  return std(values, { sample: true });
}

/** Population standard deviation (n denominator). */
export function stdPopulation(values) {
  return std(values, { sample: false });
}

/** Standard error of the mean: sample standard deviation divided by √n. */
export function standardError(values) {
  const data = toNumbers(values);
  if (data.length < 2) throw new StatisticsError('standard error requires at least two values', 'EDOMAIN');
  return stdSample(data) / Math.sqrt(data.length);
}

/** Mean absolute deviation around the mean. */
export function meanAbsoluteDeviation(values) {
  const data = toNumbers(values);
  const mu = mean(data);
  let total = 0;
  for (let i = 0; i < data.length; i++) total += Math.abs(data[i] - mu);
  return total / data.length;
}

/**
 * Median absolute deviation around the median. Pass { scaled: true } to
 * multiply by 1.4826 (consistent estimator for normal data).
 */
export function medianAbsoluteDeviation(values, { scaled = false } = {}) {
  const data = toNumbers(values);
  const med = median(data);
  const deviations = data.map(x => Math.abs(x - med));
  const mad = median(deviations);
  return scaled ? mad * 1.4826 : mad;
}

/**
 * Skewness. Default is the moment coefficient g1 = m3 / m2^(3/2);
 * with { sample: true } returns the adjusted Fisher–Pearson G1 (n >= 3).
 * Returns NaN when the sample has zero variance.
 */
export function skewness(values, { sample = false } = {}) {
  const data = toNumbers(values);
  const n = data.length;
  if (sample && n < 3) throw new StatisticsError('sample skewness requires at least three values', 'EDOMAIN');
  const mu = mean(data);
  let m2 = 0;
  let m3 = 0;
  for (let i = 0; i < n; i++) {
    const d = data[i] - mu;
    const d2 = d * d;
    m2 += d2;
    m3 += d2 * d;
  }
  m2 /= n;
  m3 /= n;
  if (m2 === 0) return NaN;
  const g1 = m3 / Math.pow(m2, 1.5);
  if (!sample) return g1;
  return (Math.sqrt(n * (n - 1)) / (n - 2)) * g1;
}

/**
 * Excess kurtosis (0 for a normal distribution). Default is the moment
 * coefficient g2 = m4 / m2² − 3; { sample: true } applies the unbiased
 * Fisher adjustment (n >= 4). Returns NaN when the sample has zero variance.
 */
export function kurtosis(values, { sample = false } = {}) {
  const data = toNumbers(values);
  const n = data.length;
  if (sample && n < 4) throw new StatisticsError('sample kurtosis requires at least four values', 'EDOMAIN');
  const mu = mean(data);
  let m2 = 0;
  let m4 = 0;
  for (let i = 0; i < n; i++) {
    const d = data[i] - mu;
    const d2 = d * d;
    m2 += d2;
    m4 += d2 * d2;
  }
  m2 /= n;
  m4 /= n;
  if (m2 === 0) return NaN;
  const g2 = m4 / (m2 * m2) - 3;
  if (!sample) return g2;
  return (((n + 1) * g2 + 6) * (n - 1)) / ((n - 2) * (n - 3));
}

/** Coefficient of variation: standard deviation divided by the mean. */
export function coefficientOfVariation(values, { sample = true } = {}) {
  const data = toNumbers(values);
  const mu = mean(data);
  if (mu === 0) throw new StatisticsError('coefficient of variation is undefined when the mean is zero', 'EDOMAIN');
  return std(data, { sample }) / mu;
}

/** Standardized z-scores (x − mean) / std for each value. */
export function zScores(values, { sample = true } = {}) {
  const data = toNumbers(values);
  const mu = mean(data);
  const s = std(data, { sample });
  if (s === 0) throw new StatisticsError('z-scores are undefined when the standard deviation is zero', 'EDOMAIN');
  return data.map(x => (x - mu) / s);
}

/** Frequency table sorted by value with counts, relative and cumulative frequencies. */
export function frequencyTable(values) {
  const data = sortedCopy(toNumbers(values));
  const n = data.length;
  const rows = [];
  let i = 0;
  let cumulative = 0;
  while (i < n) {
    let j = i;
    while (j < n && data[j] === data[i]) j++;
    const frequency = j - i;
    cumulative += frequency;
    rows.push({
      value: data[i],
      count: frequency,
      relativeFrequency: frequency / n,
      cumulativeCount: cumulative,
      cumulativeFrequency: cumulative / n,
    });
    i = j;
  }
  return rows;
}

/** Competition ranks (1-based), averaging ties: [10, 20, 20, 30] → [1, 2.5, 2.5, 4]. */
export function rank(values) {
  const data = toNumbers(values);
  const order = data
    .map((value, index) => ({ value, index }))
    .sort((a, b) => a.value - b.value || a.index - b.index);
  const ranks = new Array(data.length);
  let i = 0;
  while (i < order.length) {
    let j = i;
    while (j + 1 < order.length && order[j + 1].value === order[i].value) j++;
    const averageRank = (i + j) / 2 + 1;
    for (let k = i; k <= j; k++) ranks[order[k].index] = averageRank;
    i = j + 1;
  }
  return ranks;
}

/** Convenience summary of a sample; every field is computed by the functions above. */
export function describe(values, { sample = true } = {}) {
  const data = toNumbers(values);
  const n = data.length;
  const sorted = sortedCopy(data);
  const mu = mean(data);
  const med = median(data);
  const q = quartiles(data);
  const varianceValue = variance(data, { sample });
  return {
    n,
    sum: sum(data),
    mean: mu,
    median: med,
    mode: mode(data),
    min: sorted[0],
    max: sorted[n - 1],
    range: sorted[n - 1] - sorted[0],
    variance: varianceValue,
    std: Math.sqrt(varianceValue),
    q1: q.q1,
    q3: q.q3,
    iqr: q.iqr,
    skewness: skewness(data),
    kurtosis: kurtosis(data),
  };
}

export default {
  sum,
  sumSquares,
  sumProducts,
  count,
  min,
  max,
  range,
  mean,
  weightedMean,
  geometricMean,
  harmonicMean,
  rms,
  trimmedMean,
  median,
  mode,
  quantile,
  percentile,
  quartiles,
  fiveNumberSummary,
  variance,
  varianceSample,
  variancePopulation,
  std,
  stdSample,
  stdPopulation,
  standardError,
  meanAbsoluteDeviation,
  medianAbsoluteDeviation,
  skewness,
  kurtosis,
  coefficientOfVariation,
  zScores,
  frequencyTable,
  rank,
  describe,
};
