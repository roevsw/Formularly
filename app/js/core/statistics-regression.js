/**
 * Correlation and regression models:
 * Pearson r, Spearman rank correlation, simple linear, polynomial (including
 * quadratic), exponential, logarithmic, power and multiple linear regression.
 *
 * Fits return coefficients, residuals, goodness-of-fit statistics and a
 * predict() function. Least-squares solves use Householder QR on centred and
 * scaled design matrices for numerical stability.
 */
import { StatisticsError, assertNonNegativeInteger, toNumbers, toPairs } from './statistics-common.js';
import { mean, rank } from './statistics-descriptive.js';

// ---------------------------------------------------------------------------
// Small dense linear algebra
// ---------------------------------------------------------------------------

/**
 * Solve the least-squares problem min ||A x − b||₂ using Householder QR.
 * A is m×n (m >= n) given as an array of row arrays; b has length m.
 */
function solveLeastSquares(A, b) {
  const m = A.length;
  const n = A[0] ? A[0].length : 0;
  if (n === 0 || m < n) throw new StatisticsError('least-squares system has an invalid shape', 'ESHAPE');
  const R = A.map(row => row.slice());
  const y = b.slice();
  const colNorms = new Array(n).fill(0);
  for (let j = 0; j < n; j++) {
    let total = 0;
    for (let i = 0; i < m; i++) total += R[i][j] * R[i][j];
    colNorms[j] = Math.sqrt(total);
  }
  for (let k = 0; k < n; k++) {
    let norm = 0;
    for (let i = k; i < m; i++) norm += R[i][k] * R[i][k];
    norm = Math.sqrt(norm);
    if (norm === 0) throw new StatisticsError('regression design matrix is singular', 'ESINGULAR');
    const alpha = R[k][k] >= 0 ? -norm : norm;
    const v = new Array(m - k);
    v[0] = R[k][k] - alpha;
    for (let i = k + 1; i < m; i++) v[i - k] = R[i][k];
    let vv = 0;
    for (let i = 0; i < v.length; i++) vv += v[i] * v[i];
    if (vv > 0) {
      for (let j = k; j < n; j++) {
        let dot = 0;
        for (let i = k; i < m; i++) dot += v[i - k] * R[i][j];
        const factor = (2 * dot) / vv;
        for (let i = k; i < m; i++) R[i][j] -= factor * v[i - k];
      }
      let dotY = 0;
      for (let i = k; i < m; i++) dotY += v[i - k] * y[i];
      const factorY = (2 * dotY) / vv;
      for (let i = k; i < m; i++) y[i] -= factorY * v[i - k];
    }
  }
  const x = new Array(n).fill(0);
  for (let i = n - 1; i >= 0; i--) {
    let s = y[i];
    for (let j = i + 1; j < n; j++) s -= R[i][j] * x[j];
    if (Math.abs(R[i][i]) <= 1e-12 * Math.max(1, colNorms[i])) {
      throw new StatisticsError('regression design matrix is singular', 'ESINGULAR');
    }
    x[i] = s / R[i][i];
  }
  return x;
}

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

function clampUnit(value) {
  if (value > 1 && value < 1 + 1e-12) return 1;
  if (value < -1 && value > -1 - 1e-12) return -1;
  return Math.max(-1, Math.min(1, value));
}

function sumSquared(values) {
  let total = 0;
  for (let i = 0; i < values.length; i++) total += values[i] * values[i];
  return total;
}

function fitStatistics(y, predicted) {
  const n = y.length;
  const residuals = new Array(n);
  let sse = 0;
  let mae = 0;
  for (let i = 0; i < n; i++) {
    const r = y[i] - predicted[i];
    residuals[i] = r;
    sse += r * r;
    mae += Math.abs(r);
  }
  const yMean = mean(y);
  let sst = 0;
  for (let i = 0; i < n; i++) {
    const d = y[i] - yMean;
    sst += d * d;
  }
  let r2;
  if (sst === 0) r2 = sse === 0 ? 1 : 0;
  else {
    r2 = 1 - sse / sst;
    // Guard against tiny floating-point excursions outside the unit interval.
    if (r2 > 1 && r2 < 1 + 1e-12) r2 = 1;
    if (r2 < 0 && r2 > -1e-12) r2 = 0;
  }
  return {
    n,
    sse,
    mse: sse / n,
    rmse: Math.sqrt(sse / n),
    mae,
    r2,
    residuals,
    yMean,
  };
}

function fmt(value) {
  if (Object.is(value, -0)) return '0';
  if (!Number.isFinite(value)) return String(value);
  const rounded = Number(value.toPrecision(10));
  return String(rounded);
}

function magnitudeText(value, variable) {
  const abs = Math.abs(value);
  const magnitude = variable && Number(abs.toPrecision(10)) === 1 ? '' : fmt(abs);
  return magnitude;
}

function signedTerm(value, variable) {
  return `${value < 0 ? ' - ' : ' + '}${magnitudeText(value, variable)}${variable}`;
}

function formatLinearEquation(intercept, slope) {
  let text = 'y = ';
  if (slope === 0) {
    return `${text}${fmt(intercept)}`;
  }
  if (slope < 0) text += '-';
  text += `${magnitudeText(slope, 'x')}x`;
  if (intercept !== 0) text += signedTerm(intercept, '');
  return text;
}

function formatPolynomialEquation(coefficients) {
  if (coefficients.length === 1) return `y = ${fmt(coefficients[0])}`;
  let text = 'y = ';
  let first = true;
  for (let power = coefficients.length - 1; power >= 0; power--) {
    const coefficient = coefficients[power];
    if (coefficient === 0) continue;
    const variable = power === 0 ? '' : power === 1 ? 'x' : `x^${power}`;
    if (first) {
      text += `${coefficient < 0 ? '-' : ''}${magnitudeText(coefficient, variable)}${variable}`;
      first = false;
    } else {
      text += `${coefficient < 0 ? ' - ' : ' + '}${magnitudeText(coefficient, variable)}${variable}`;
    }
  }
  if (first) text += '0';
  return text;
}

// ---------------------------------------------------------------------------
// Correlation and covariance
// ---------------------------------------------------------------------------

/**
 * Covariance of two samples. `sample` defaults to true (divides by n − 1);
 * pass { sample: false } for the population covariance.
 */
export function covariance(xs, ys, { sample = true } = {}) {
  const [x, y] = toPairs(xs, ys, sample ? 2 : 1);
  const n = x.length;
  const xMean = mean(x);
  const yMean = mean(y);
  let total = 0;
  for (let i = 0; i < n; i++) total += (x[i] - xMean) * (y[i] - yMean);
  return total / (sample ? n - 1 : n);
}

/** Pearson product-moment correlation coefficient r. */
export function correlation(xs, ys) {
  const [x, y] = toPairs(xs, ys, 2);
  const n = x.length;
  const xMean = mean(x);
  const yMean = mean(y);
  let sxx = 0;
  let syy = 0;
  let sxy = 0;
  for (let i = 0; i < n; i++) {
    const dx = x[i] - xMean;
    const dy = y[i] - yMean;
    sxx += dx * dx;
    syy += dy * dy;
    sxy += dx * dy;
  }
  if (sxx === 0 || syy === 0) {
    throw new StatisticsError('correlation is undefined when one of the variables is constant', 'EDOMAIN');
  }
  return clampUnit(sxy / Math.sqrt(sxx * syy));
}

/** Spearman rank correlation (Pearson correlation of average ranks, ties averaged). */
export function rankCorrelation(xs, ys) {
  const [x, y] = toPairs(xs, ys, 2);
  return correlation(rank(x), rank(y));
}

// ---------------------------------------------------------------------------
// Linear and polynomial regression
// ---------------------------------------------------------------------------

/**
 * Ordinary least-squares line y = slope · x + intercept.
 * Requires at least two pairs and at least two distinct x values.
 */
export function linearRegression(xs, ys) {
  const [x, y] = toPairs(xs, ys, 2);
  const n = x.length;
  const xMean = mean(x);
  const yMean = mean(y);
  let sxx = 0;
  let syy = 0;
  let sxy = 0;
  for (let i = 0; i < n; i++) {
    const dx = x[i] - xMean;
    const dy = y[i] - yMean;
    sxx += dx * dx;
    syy += dy * dy;
    sxy += dx * dy;
  }
  if (sxx === 0) {
    throw new StatisticsError('x values are all equal; the least-squares line is undefined', 'EDOMAIN');
  }
  const slope = sxy / sxx;
  const intercept = yMean - slope * xMean;
  const predicted = x.map(value => slope * value + intercept);
  const fit = fitStatistics(y, predicted);
  const r = syy === 0 ? 0 : clampUnit(sxy / Math.sqrt(sxx * syy));
  const residualStandardError = n > 2 ? Math.sqrt(fit.sse / (n - 2)) : NaN;
  return {
    model: 'linear',
    degree: 1,
    n,
    slope,
    intercept,
    coefficients: [intercept, slope],
    r,
    r2: fit.r2,
    sxx,
    syy,
    sxy,
    covariance: sxy / (n - 1),
    sse: fit.sse,
    mse: fit.mse,
    rmse: fit.rmse,
    mae: fit.mae,
    residualStandardError,
    slopeStandardError: residualStandardError / Math.sqrt(sxx),
    interceptStandardError: residualStandardError * Math.sqrt(1 / n + (xMean * xMean) / sxx),
    residuals: fit.residuals,
    xMean,
    yMean,
    equation: formatLinearEquation(intercept, slope),
    predict: value => slope * value + intercept,
  };
}

/**
 * Least-squares polynomial of a chosen degree. Coefficients are returned in
 * ascending powers: coefficients[i] multiplies x^i.
 */
export function polynomialRegression(xs, ys, degree = 2) {
  assertNonNegativeInteger(degree, 'degree');
  if (degree < 1) throw new StatisticsError('degree must be at least 1', 'EDOMAIN');
  if (degree === 1) return linearRegression(xs, ys);
  const [x, y] = toPairs(xs, ys, degree + 1);
  const n = x.length;
  const xMean = mean(x);
  let xScale = 0;
  for (let i = 0; i < n; i++) {
    const d = Math.abs(x[i] - xMean);
    if (d > xScale) xScale = d;
  }
  if (xScale === 0) {
    throw new StatisticsError('x values are all equal; polynomial regression is undefined', 'EDOMAIN');
  }
  // Fit in u = (x − xMean) / xScale so the Vandermonde matrix is well conditioned.
  const design = new Array(n);
  for (let i = 0; i < n; i++) {
    const u = (x[i] - xMean) / xScale;
    const row = new Array(degree + 1);
    let power = 1;
    for (let j = 0; j <= degree; j++) {
      row[j] = power;
      power *= u;
    }
    design[i] = row;
  }
  const centeredCoefficients = solveLeastSquares(design, y);
  // Convert from powers of u to powers of x for display and coefficient access.
  const coefficients = new Array(degree + 1).fill(0);
  const inverseScale = 1 / xScale;
  const shift = -xMean * inverseScale;
  const binomial = (nValue, kValue) => {
    let result = 1;
    for (let i = 1; i <= kValue; i++) result = (result * (nValue - kValue + i)) / i;
    return Math.round(result);
  };
  for (let j = 0; j <= degree; j++) {
    const c = centeredCoefficients[j];
    if (c === 0) continue;
    for (let i = 0; i <= j; i++) {
      coefficients[i] += c * binomial(j, i) * Math.pow(inverseScale, i) * Math.pow(shift, j - i);
    }
  }
  const predict = value => {
    const u = (value - xMean) / xScale;
    let total = 0;
    for (let j = degree; j >= 0; j--) total = total * u + centeredCoefficients[j];
    return total;
  };
  const predicted = x.map(predict);
  const fit = fitStatistics(y, predicted);
  const result = {
    model: degree === 2 ? 'quadratic' : degree === 3 ? 'cubic' : 'polynomial',
    degree,
    n,
    coefficients,
    centeredCoefficients,
    xMean,
    xScale,
    r2: fit.r2,
    sse: fit.sse,
    mse: fit.mse,
    rmse: fit.rmse,
    mae: fit.mae,
    residuals: fit.residuals,
    yMean: fit.yMean,
    equation: formatPolynomialEquation(coefficients),
    predict,
  };
  if (degree === 2) {
    const [c, b, a] = coefficients;
    result.a = a;
    result.b = b;
    result.c = c;
    if (a !== 0) {
      const vertexX = -b / (2 * a);
      result.vertex = { x: vertexX, y: predict(vertexX) };
    } else {
      result.vertex = null;
    }
  }
  return result;
}

/** Least-squares parabola y = a x² + b x + c. */
export function quadraticRegression(xs, ys) {
  return polynomialRegression(xs, ys, 2);
}

// ---------------------------------------------------------------------------
// Non-polynomial models fitted by linearization
// ---------------------------------------------------------------------------

function checkPositive(values, name) {
  for (let i = 0; i < values.length; i++) {
    if (!(values[i] > 0)) {
      throw new StatisticsError(`${name}[${i}] must be greater than zero for this model (received ${values[i]})`, 'EDOMAIN');
    }
  }
}

/**
 * Exponential fit y = a·e^(b·x), obtained by least squares on ln y = ln a + b x.
 * Requires all y > 0. Reports r² in original space and r²Log / rLog in the
 * linearized space.
 */
export function exponentialRegression(xs, ys) {
  const [x, y] = toPairs(xs, ys, 2);
  checkPositive(y, 'y');
  const logY = y.map(Math.log);
  const linear = linearRegression(x, logY);
  const a = Math.exp(linear.intercept);
  const b = linear.slope;
  const predicted = x.map(value => a * Math.exp(b * value));
  const fit = fitStatistics(y, predicted);
  return {
    model: 'exponential',
    n: x.length,
    a,
    b,
    base: Math.exp(b),
    coefficients: [a, b],
    r2: fit.r2,
    r2Log: linear.r2,
    rLog: linear.r,
    sse: fit.sse,
    mse: fit.mse,
    rmse: fit.rmse,
    mae: fit.mae,
    residuals: fit.residuals,
    xMean: linear.xMean,
    yMean: fit.yMean,
    equation: `y = ${fmt(a)}e^(${fmt(b)}x)`,
    predict: value => a * Math.exp(b * value),
  };
}

/**
 * Logarithmic fit y = a + b·ln x. Requires all x > 0.
 */
export function logarithmicRegression(xs, ys) {
  const [x, y] = toPairs(xs, ys, 2);
  checkPositive(x, 'x');
  const logX = x.map(Math.log);
  const linear = linearRegression(logX, y);
  const a = linear.intercept;
  const b = linear.slope;
  const predicted = x.map(value => a + b * Math.log(value));
  const fit = fitStatistics(y, predicted);
  return {
    model: 'logarithmic',
    n: x.length,
    a,
    b,
    coefficients: [a, b],
    r: linear.r,
    r2: fit.r2,
    sse: fit.sse,
    mse: fit.mse,
    rmse: fit.rmse,
    mae: fit.mae,
    residuals: fit.residuals,
    xMean: linear.xMean,
    yMean: fit.yMean,
    equation: `y = ${fmt(a)}${b < 0 ? ' - ' : ' + '}${fmt(Math.abs(b))}ln(x)`,
    predict: value => a + b * Math.log(value),
  };
}

/**
 * Power fit y = a·x^b, obtained by least squares on ln y = ln a + b·ln x.
 * Requires all x > 0 and y > 0.
 */
export function powerRegression(xs, ys) {
  const [x, y] = toPairs(xs, ys, 2);
  checkPositive(x, 'x');
  checkPositive(y, 'y');
  const logX = x.map(Math.log);
  const logY = y.map(Math.log);
  const linear = linearRegression(logX, logY);
  const a = Math.exp(linear.intercept);
  const b = linear.slope;
  const predicted = x.map(value => a * Math.pow(value, b));
  const fit = fitStatistics(y, predicted);
  return {
    model: 'power',
    n: x.length,
    a,
    b,
    coefficients: [a, b],
    r2: fit.r2,
    r2Log: linear.r2,
    rLog: linear.r,
    sse: fit.sse,
    mse: fit.mse,
    rmse: fit.rmse,
    mae: fit.mae,
    residuals: fit.residuals,
    xMean: linear.xMean,
    yMean: fit.yMean,
    equation: `y = ${fmt(a)}x^(${fmt(b)})`,
    predict: value => a * Math.pow(value, b),
  };
}

// ---------------------------------------------------------------------------
// Multiple linear regression
// ---------------------------------------------------------------------------

/**
 * Multiple linear regression y = b0 + b1·x1 + … + bp·xp.
 * `rows` is an array of predictor vectors (all of equal length p); `ys` holds
 * the response. Pass { intercept: false } to force the plane through the origin.
 */
export function multipleLinearRegression(rows, ys, { intercept = true } = {}) {
  if (rows === null || rows === undefined || typeof rows[Symbol.iterator] !== 'function') {
    throw new StatisticsError('rows must be an array of predictor vectors', 'EINVAL');
  }
  const X = [];
  let p = -1;
  let index = 0;
  for (const row of rows) {
    if (row === null || row === undefined || typeof row[Symbol.iterator] !== 'function') {
      throw new StatisticsError(`rows[${index}] must be an array of numbers`, 'EINVAL');
    }
    const values = toNumbers(row, `rows[${index}]`);
    if (p === -1) p = values.length;
    else if (values.length !== p) {
      throw new StatisticsError(`rows[${index}] has ${values.length} predictors; expected ${p}`, 'ESHAPE');
    }
    X.push(values);
    index += 1;
  }
  if (X.length === 0) throw new StatisticsError('rows must contain at least one row', 'EEMPTY');
  const y = toNumbers(ys, 'y');
  if (y.length !== X.length) {
    throw new StatisticsError(`rows and y must have the same length (got ${X.length} and ${y.length})`, 'ESHAPE');
  }
  const columns = p + (intercept ? 1 : 0);
  if (X.length < columns) {
    throw new StatisticsError(`at least ${columns} observations are required for ${columns} coefficients`, 'EDOMAIN');
  }
  const design = X.map(row => (intercept ? [1, ...row] : row.slice()));
  const coefficients = solveLeastSquares(design, y);
  const predicted = X.map(row => {
    let total = intercept ? coefficients[0] : 0;
    for (let j = 0; j < p; j++) total += coefficients[j + (intercept ? 1 : 0)] * row[j];
    return total;
  });
  const fit = fitStatistics(y, predicted);
  let equation = 'y = ';
  let first = true;
  for (let j = 0; j < coefficients.length; j++) {
    const c = coefficients[j];
    const variable = intercept && j === 0 ? '' : `x${intercept ? j : j + 1}`;
    const abs = Math.abs(c);
    const magnitude = variable && Number(abs.toPrecision(10)) === 1 ? '' : fmt(abs);
    if (first) {
      equation += `${c < 0 ? '-' : ''}${magnitude}${variable}`;
      first = false;
    } else {
      equation += `${c < 0 ? ' - ' : ' + '}${magnitude}${variable}`;
    }
  }
  if (first) equation += '0';
  return {
    model: 'multiple-linear',
    n: X.length,
    p,
    intercept,
    coefficients,
    r2: fit.r2,
    sse: fit.sse,
    mse: fit.mse,
    rmse: fit.rmse,
    mae: fit.mae,
    residuals: fit.residuals,
    yMean: fit.yMean,
    equation,
    predict: row => {
      const values = toNumbers(row, 'row');
      if (values.length !== p) throw new StatisticsError(`predict expects ${p} predictor values (got ${values.length})`, 'ESHAPE');
      let total = intercept ? coefficients[0] : 0;
      for (let j = 0; j < p; j++) total += coefficients[j + (intercept ? 1 : 0)] * values[j];
      return total;
    },
  };
}

// ---------------------------------------------------------------------------
// Dispatcher
// ---------------------------------------------------------------------------

/**
 * Fit a named model: 'linear', 'quadratic', 'polynomial', 'exponential',
 * 'logarithmic' or 'power'. Options are forwarded (e.g. { degree: 3 }).
 */
export function regress(model, xs, ys, options = {}) {
  const name = String(model ?? '').trim().toLowerCase();
  switch (name) {
    case 'linear':
    case 'lin':
    case 'line':
      return linearRegression(xs, ys);
    case 'quadratic':
    case 'quad':
      return quadraticRegression(xs, ys);
    case 'polynomial':
    case 'poly':
      return polynomialRegression(xs, ys, options.degree ?? 2);
    case 'exponential':
    case 'exp':
      return exponentialRegression(xs, ys);
    case 'logarithmic':
    case 'logarithmisch':
    case 'log':
    case 'ln':
      return logarithmicRegression(xs, ys);
    case 'power':
    case 'pow':
      return powerRegression(xs, ys);
    default:
      throw new StatisticsError(`unknown regression model "${model}"`, 'EINVAL');
  }
}

export default {
  covariance,
  correlation,
  rankCorrelation,
  linearRegression,
  polynomialRegression,
  quadraticRegression,
  exponentialRegression,
  logarithmicRegression,
  powerRegression,
  multipleLinearRegression,
  regress,
};
