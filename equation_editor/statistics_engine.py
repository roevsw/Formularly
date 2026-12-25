"""Statistics and probability engine (pure Python standard library).

A dependency-free companion to app/js/core/statistics.js: the same
algorithms, naming and numeric conventions, exposed with Pythonic function
names and dict results for the equation_editor service and its JSON endpoints.

Everything here uses IEEE-754 double precision via the ``math`` module, so
results agree with the JavaScript engine to floating-point tolerance. No
third-party packages are required.
"""

from __future__ import annotations

import math
import random
from types import SimpleNamespace
from typing import Any, Callable, Iterable, Sequence

__all__ = [
    'StatisticsError',
    'is_finite_number', 'to_numbers', 'to_pairs',
    'factorial', 'log_factorial', 'log_choose', 'n_cr', 'n_pr', 'create_rng',
    'log_gamma', 'gamma', 'log_beta', 'beta', 'gamma_p', 'gamma_q',
    'erf', 'erfc', 'erf_inv', 'beta_i',
    'standard_normal_pdf', 'standard_normal_cdf', 'standard_normal_sf', 'standard_normal_inv_cdf',
    'total', 'sum_squares', 'sum_products', 'count', 'minimum', 'maximum', 'data_range',
    'mean', 'weighted_mean', 'geometric_mean', 'harmonic_mean', 'rms', 'trimmed_mean',
    'median', 'mode', 'quantile', 'percentile', 'quartiles', 'five_number_summary',
    'variance', 'variance_sample', 'variance_population', 'std', 'std_sample', 'std_population',
    'standard_error', 'mean_absolute_deviation', 'median_absolute_deviation',
    'skewness', 'kurtosis', 'coefficient_of_variation', 'z_scores',
    'frequency_table', 'rank_values', 'describe',
    'covariance', 'correlation', 'rank_correlation',
    'linear_regression', 'polynomial_regression', 'quadratic_regression',
    'exponential_regression', 'logarithmic_regression', 'power_regression',
    'multiple_linear_regression', 'regress',
    'normal_pdf', 'normal_cdf', 'normal_sf', 'normal_inv_cdf',
    'binomial_pmf', 'binomial_cdf', 'binomial_sf', 'binomial_inv_cdf',
    'poisson_pmf', 'poisson_cdf', 'poisson_sf', 'poisson_inv_cdf',
    'geometric_pmf', 'geometric_cdf', 'geometric_sf', 'geometric_inv_cdf',
    'hypergeometric_pmf', 'hypergeometric_cdf', 'hypergeometric_sf', 'hypergeometric_inv_cdf',
    'chi_square_pdf', 'chi_square_cdf', 'chi_square_sf', 'chi_square_inv_cdf',
    'student_t_pdf', 'student_t_cdf', 'student_t_sf', 'student_t_inv_cdf',
    'exponential_pdf', 'exponential_cdf', 'exponential_sf', 'exponential_inv_cdf',
    'uniform_pdf', 'uniform_cdf', 'uniform_sf', 'uniform_inv_cdf',
    'log_normal_pdf', 'log_normal_cdf', 'log_normal_sf', 'log_normal_inv_cdf',
    'beta_pdf', 'beta_cdf', 'beta_sf', 'beta_inv_cdf',
    'gamma_pdf', 'gamma_cdf', 'gamma_sf', 'gamma_inv_cdf',
    'f_pdf', 'f_cdf', 'f_sf', 'f_inv_cdf',
    'negative_binomial_pmf', 'negative_binomial_cdf', 'negative_binomial_sf', 'negative_binomial_inv_cdf',
    'DISTRIBUTIONS', 'get_distribution', 'distribution_pdf', 'distribution_pmf',
    'distribution_cdf', 'distribution_sf', 'distribution_inv_cdf',
    'sample_distribution', 'STAT_FUNCTIONS', 'evaluate_statistics',
]


class StatisticsError(ValueError):
    """Raised for invalid statistical input or undefined results."""

    def __init__(self, message: str, code: str = 'ESTAT') -> None:
        super().__init__(message)
        self.name = 'StatisticsError'
        self.code = code


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------

def is_finite_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _assert_finite(value: Any, name: str = 'value') -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise StatisticsError(f'{name} must be a finite number (received {value!r})', 'EINVAL')
    return float(value)


def _assert_positive(value: Any, name: str = 'value') -> float:
    x = _assert_finite(value, name)
    if not x > 0:
        raise StatisticsError(f'{name} must be greater than zero (received {value!r})', 'EDOMAIN')
    return x


def _assert_non_negative(value: Any, name: str = 'value') -> float:
    x = _assert_finite(value, name)
    if x < 0:
        raise StatisticsError(f'{name} must be non-negative (received {value!r})', 'EDOMAIN')
    return x


def _assert_integer(value: Any, name: str = 'value') -> int:
    x = _assert_finite(value, name)
    if not float(x).is_integer():
        raise StatisticsError(f'{name} must be an integer (received {value!r})', 'EINVAL')
    return int(x)


def _assert_non_negative_integer(value: Any, name: str = 'value') -> int:
    x = _assert_integer(value, name)
    if x < 0:
        raise StatisticsError(f'{name} must be a non-negative integer (received {value!r})', 'EDOMAIN')
    return x


def _assert_positive_integer(value: Any, name: str = 'value') -> int:
    x = _assert_integer(value, name)
    if x < 1:
        raise StatisticsError(f'{name} must be a positive integer (received {value!r})', 'EDOMAIN')
    return x


def _assert_probability(p: Any, name: str = 'p') -> float:
    x = _assert_finite(p, name)
    if x < 0 or x > 1:
        raise StatisticsError(f'{name} must be between 0 and 1 (received {p!r})', 'EDOMAIN')
    return x


def to_numbers(values: Iterable[Any], name: str = 'values') -> list[float]:
    """Convert an iterable into a non-empty list of finite floats."""
    if values is None or isinstance(values, (str, bytes)):
        raise StatisticsError(f'{name} must be an array of numbers', 'EINVAL')
    try:
        iterator = iter(values)
    except TypeError as exc:
        raise StatisticsError(f'{name} must be an array of numbers', 'EINVAL') from exc
    out: list[float] = []
    for index, item in enumerate(iterator):
        if isinstance(item, bool) or not isinstance(item, (int, float)):
            raise StatisticsError(f'{name}[{index}] must be a finite number (received {item!r})', 'EINVAL')
        value = float(item)
        if not math.isfinite(value):
            raise StatisticsError(f'{name}[{index}] must be a finite number (received {item!r})', 'EINVAL')
        out.append(value)
    if not out:
        raise StatisticsError(f'{name} must contain at least one value', 'EEMPTY')
    return out


def to_pairs(xs: Iterable[Any], ys: Iterable[Any], min_length: int = 2) -> tuple[list[float], list[float]]:
    x = to_numbers(xs, 'x')
    y = to_numbers(ys, 'y')
    if len(x) != len(y):
        raise StatisticsError(
            f'x and y must have the same number of values (got {len(x)} and {len(y)})', 'ESHAPE'
        )
    if len(x) < min_length:
        raise StatisticsError(
            f'at least {min_length} data pair{"s" if min_length != 1 else ""} required (got {len(x)})',
            'EDOMAIN',
        )
    return x, y


# ---------------------------------------------------------------------------
# Combinatorics and seeded randomness
# ---------------------------------------------------------------------------

def factorial(n: int) -> float:
    """n! as a float; exact up to 22 and Infinity above 170."""
    n = _assert_non_negative_integer(n, 'n')
    if n > 170:
        return math.inf
    return float(math.factorial(n))


def log_factorial(n: int) -> float:
    n = _assert_non_negative_integer(n, 'n')
    if n <= 1:
        return 0.0
    return log_gamma(n + 1)


def log_choose(n: int, k: int) -> float:
    n = _assert_non_negative_integer(n, 'n')
    k = _assert_integer(k, 'k')
    if k < 0 or k > n:
        return -math.inf
    k = min(k, n - k)
    if k == 0:
        return 0.0
    if k <= 1000:
        return sum(math.log((n - k + i) / i) for i in range(1, k + 1))
    return log_gamma(n + 1) - log_gamma(k + 1) - log_gamma(n - k + 1)


def n_cr(n: int, k: int) -> float:
    """Binomial coefficient n choose k as a float."""
    n = _assert_non_negative_integer(n, 'n')
    k = _assert_integer(k, 'k')
    if k < 0 or k > n:
        return 0.0
    k = min(k, n - k)
    if k == 0:
        return 1.0
    if k <= 1000 or n <= 10000:
        return float(math.comb(n, k))
    return math.exp(log_choose(n, k))


def n_pr(n: int, k: int) -> float:
    """Number of ordered arrangements n P k as a float."""
    n = _assert_non_negative_integer(n, 'n')
    k = _assert_integer(k, 'k')
    if k < 0 or k > n:
        return 0.0
    if k == 0:
        return 1.0
    if k <= 1000 or n <= 10000:
        result = 1
        for i in range(k):
            result *= n - i
        return float(result)
    return math.exp(log_factorial(n) - log_factorial(n - k))


def _hash_seed(seed: Any) -> int:
    if isinstance(seed, (int, float)) and not isinstance(seed, bool) and math.isfinite(seed):
        value = int(math.floor(seed)) & 0xFFFFFFFF
        return value if value else 0x9E3779B9
    text = str(seed) if seed is not None else ''
    h = 2166136261
    for ch in text:
        h ^= ord(ch)
        h = (h * 16777619) & 0xFFFFFFFF
    return h if h else 0x9E3779B9


def create_rng(seed: Any = 0) -> Callable[[], float]:
    """Deterministic Mulberry32 generator returning floats in [0, 1)."""
    state = _hash_seed(seed)

    def next_value() -> float:
        nonlocal state
        state = (state + 0x6D2B79F5) & 0xFFFFFFFF
        t = state
        t = ((t ^ (t >> 15)) * (1 | t)) & 0xFFFFFFFF
        t = (((t + (((t ^ (t >> 7)) * (61 | t)) & 0xFFFFFFFF)) & 0xFFFFFFFF) ^ t) & 0xFFFFFFFF
        return ((t ^ (t >> 14)) & 0xFFFFFFFF) / 4294967296.0

    def uint32() -> int:
        return int(next_value() * 4294967296) & 0xFFFFFFFF

    def randint(minimum: int, maximum: int) -> int:
        lo = _assert_integer(minimum, 'min')
        hi = _assert_integer(maximum, 'max')
        if hi < lo:
            raise StatisticsError('max must be greater than or equal to min', 'EDOMAIN')
        return lo + int(next_value() * (hi - lo + 1))

    next_value.uint32 = uint32  # type: ignore[attr-defined]
    next_value.int = randint  # type: ignore[attr-defined]
    return next_value


# ---------------------------------------------------------------------------
# Special functions
# ---------------------------------------------------------------------------

_LN_SQRT_2PI = 0.5 * math.log(2 * math.pi)
_SQRT_2PI = math.sqrt(2 * math.pi)
_INV_SQRT_2PI = 1.0 / _SQRT_2PI
_EPS = 1e-16
_FPMIN = 1e-300
_MAX_ITER = 100000

_LANCZOS_G = 7
_LANCZOS = (
    0.99999999999980993,
    676.5203681218851,
    -1259.1392167224028,
    771.32342877765313,
    -176.61502916214059,
    12.507343278686905,
    -0.13857109526572012,
    9.9843695780195716e-6,
    1.5056327351493116e-7,
)


def log_gamma(x: float) -> float:
    """Natural log of |Gamma(x)|; +Infinity at the poles."""
    if not isinstance(x, (int, float)) or isinstance(x, bool) or math.isnan(x):
        return math.nan
    x = float(x)
    if x == math.inf:
        return math.inf
    if x <= 0 and x.is_integer():
        return math.inf
    if x < 0.5:
        return math.log(math.pi / abs(math.sin(math.pi * x))) - log_gamma(1 - x)
    z = x - 1
    total = _LANCZOS[0]
    t = z + _LANCZOS_G + 0.5
    for i in range(1, len(_LANCZOS)):
        total += _LANCZOS[i] / (z + i)
    return _LN_SQRT_2PI + (z + 0.5) * math.log(t) - t + math.log(total)


def gamma(x: float) -> float:
    """Gamma function; NaN at negative integers, Infinity on overflow."""
    if not isinstance(x, (int, float)) or isinstance(x, bool) or math.isnan(x):
        return math.nan
    x = float(x)
    if x == math.inf:
        return math.inf
    if x == -math.inf:
        return math.nan
    if x.is_integer():
        if x <= 0:
            return math.inf if x == 0 else math.nan
        if x > 171.6243769563027:
            return math.inf
        return float(math.factorial(int(x) - 1))
    if x < 0.5:
        return math.pi / (math.sin(math.pi * x) * gamma(1 - x))
    value = log_gamma(x)
    if value > 709.782712893384:
        return math.inf
    return math.exp(value)


def log_beta(a: float, b: float) -> float:
    a = _assert_positive(a, 'a')
    b = _assert_positive(b, 'b')
    return log_gamma(a) + log_gamma(b) - log_gamma(a + b)


def beta(a: float, b: float) -> float:
    return math.exp(log_beta(a, b))


def _gamma_series_p(a: float, x: float) -> float:
    ap = a
    total = 1.0 / a
    delta = total
    for _ in range(1, _MAX_ITER + 1):
        ap += 1
        delta *= x / ap
        total += delta
        if abs(delta) < abs(total) * _EPS:
            break
    return total * math.exp(-x + a * math.log(x) - log_gamma(a))


def _gamma_cf_q(a: float, x: float) -> float:
    b = x + 1 - a
    c = 1.0 / _FPMIN
    d = 1.0 / b
    h = d
    for i in range(1, _MAX_ITER + 1):
        an = -i * (i - a)
        b += 2
        d = an * d + b
        if abs(d) < _FPMIN:
            d = _FPMIN
        c = b + an / c
        if abs(c) < _FPMIN:
            c = _FPMIN
        d = 1.0 / d
        delta = d * c
        h *= delta
        if abs(delta - 1) < _EPS:
            break
    return math.exp(-x + a * math.log(x) - log_gamma(a)) * h


def gamma_p(a: float, x: float) -> float:
    """Regularized lower incomplete gamma P(a, x)."""
    a = _assert_positive(a, 'a')
    if isinstance(x, bool) or not isinstance(x, (int, float)) or math.isnan(x):
        return math.nan
    x = float(x)
    if x <= 0:
        return 0.0
    if x == math.inf:
        return 1.0
    if x < a + 1:
        return _gamma_series_p(a, x)
    return 1.0 - _gamma_cf_q(a, x)


def gamma_q(a: float, x: float) -> float:
    """Regularized upper incomplete gamma Q(a, x)."""
    a = _assert_positive(a, 'a')
    if isinstance(x, bool) or not isinstance(x, (int, float)) or math.isnan(x):
        return math.nan
    x = float(x)
    if x <= 0:
        return 1.0
    if x == math.inf:
        return 0.0
    if x < a + 1:
        return 1.0 - _gamma_series_p(a, x)
    return _gamma_cf_q(a, x)


def erf(x: float) -> float:
    return math.erf(x)


def erfc(x: float) -> float:
    return math.erfc(x)


def erf_inv(y: float) -> float:
    y = _assert_finite(y, 'y')
    if y < -1 or y > 1:
        raise StatisticsError(f'y must be between -1 and 1 (received {y!r})', 'EDOMAIN')
    if y == -1:
        return -math.inf
    if y == 1:
        return math.inf
    return standard_normal_inv_cdf((1 + y) / 2) / math.sqrt(2)


def _beta_cf(a: float, b: float, x: float) -> float:
    qab = a + b
    qap = a + 1
    qam = a - 1
    c = 1.0
    d = 1 - qab * x / qap
    if abs(d) < _FPMIN:
        d = _FPMIN
    d = 1.0 / d
    h = d
    for m in range(1, _MAX_ITER + 1):
        m2 = 2 * m
        aa = (m * (b - m) * x) / ((qam + m2) * (a + m2))
        d = 1 + aa * d
        if abs(d) < _FPMIN:
            d = _FPMIN
        c = 1 + aa / c
        if abs(c) < _FPMIN:
            c = _FPMIN
        d = 1.0 / d
        h *= d * c
        aa = (-(a + m) * (qab + m) * x) / ((a + m2) * (qap + m2))
        d = 1 + aa * d
        if abs(d) < _FPMIN:
            d = _FPMIN
        c = 1 + aa / c
        if abs(c) < _FPMIN:
            c = _FPMIN
        d = 1.0 / d
        delta = d * c
        h *= delta
        if abs(delta - 1) < _EPS:
            break
    return h


def beta_i(x: float, a: float, b: float) -> float:
    """Regularized incomplete beta I_x(a, b)."""
    a = _assert_positive(a, 'a')
    b = _assert_positive(b, 'b')
    if isinstance(x, bool) or not isinstance(x, (int, float)) or math.isnan(x):
        return math.nan
    x = float(x)
    if x <= 0:
        return 0.0
    if x >= 1:
        return 1.0
    if x == 0.5 and a == b:
        return 0.5
    log_front = log_gamma(a + b) - log_gamma(a) - log_gamma(b) + a * math.log(x) + b * math.log1p(-x)
    front = math.exp(log_front)
    if x < (a + 1) / (a + b + 2):
        return front * _beta_cf(a, b, x) / a
    return 1 - front * _beta_cf(b, a, 1 - x) / b


def standard_normal_pdf(z: float) -> float:
    if isinstance(z, bool) or not isinstance(z, (int, float)) or math.isnan(z):
        return math.nan
    return _INV_SQRT_2PI * math.exp(-0.5 * z * z)


def standard_normal_cdf(z: float) -> float:
    if isinstance(z, bool) or not isinstance(z, (int, float)) or math.isnan(z):
        return math.nan
    if z == math.inf:
        return 1.0
    if z == -math.inf:
        return 0.0
    return 0.5 * math.erfc(-z / math.sqrt(2))


def standard_normal_sf(z: float) -> float:
    if isinstance(z, bool) or not isinstance(z, (int, float)) or math.isnan(z):
        return math.nan
    if z == math.inf:
        return 0.0
    if z == -math.inf:
        return 1.0
    return 0.5 * math.erfc(z / math.sqrt(2))


_ACK_A = (
    -3.969683028665376e1, 2.209460984245205e2, -2.759285104469687e2,
    1.38357751867269e2, -3.066479806614716e1, 2.506628277459239,
)
_ACK_B = (
    -5.447609879822406e1, 1.615858368580409e2, -1.556989798598866e2,
    6.680131188771972e1, -1.328068155288572e1,
)
_ACK_C = (
    -7.784894002430293e-3, -3.223964580411365e-1, -2.400758277161838,
    -2.549732539343734, 4.374664141464968, 2.938163982698783,
)
_ACK_D = (7.784695709041462e-3, 3.224671290700398e-1, 2.445134137142996, 3.754408661907416)
_ACK_PLOW = 0.02425
_ACK_PHIGH = 1 - _ACK_PLOW


def standard_normal_inv_cdf(p: float) -> float:
    """Inverse standard normal CDF (Acklam approximation + Halley refinement)."""
    p = _assert_probability(p, 'p')
    if p == 0:
        return -math.inf
    if p == 1:
        return math.inf
    if p < _ACK_PLOW:
        q = math.sqrt(-2 * math.log(p))
        x = (((((_ACK_C[0] * q + _ACK_C[1]) * q + _ACK_C[2]) * q + _ACK_C[3]) * q + _ACK_C[4]) * q + _ACK_C[5]) / (
            (((_ACK_D[0] * q + _ACK_D[1]) * q + _ACK_D[2]) * q + _ACK_D[3]) * q + 1
        )
    elif p <= _ACK_PHIGH:
        q = p - 0.5
        r = q * q
        x = (
            (((((_ACK_A[0] * r + _ACK_A[1]) * r + _ACK_A[2]) * r + _ACK_A[3]) * r + _ACK_A[4]) * r + _ACK_A[5]) * q
            / (((((_ACK_B[0] * r + _ACK_B[1]) * r + _ACK_B[2]) * r + _ACK_B[3]) * r + _ACK_B[4]) * r + 1)
        )
    else:
        q = math.sqrt(-2 * math.log(1 - p))
        x = -(
            (((((_ACK_C[0] * q + _ACK_C[1]) * q + _ACK_C[2]) * q + _ACK_C[3]) * q + _ACK_C[4]) * q + _ACK_C[5])
            / ((((_ACK_D[0] * q + _ACK_D[1]) * q + _ACK_D[2]) * q + _ACK_D[3]) * q + 1)
        )
    if p <= 0.5:
        for _ in range(2):
            err = 0.5 * math.erfc(-x / math.sqrt(2)) - p
            pdf = _INV_SQRT_2PI * math.exp(-0.5 * x * x)
            if pdf == 0 or not math.isfinite(pdf):
                break
            u = err / pdf
            nxt = x - u / (1 + 0.5 * x * u)
            if not math.isfinite(nxt) or nxt == x:
                break
            x = nxt
    else:
        q = 1 - p
        for _ in range(2):
            err = 0.5 * math.erfc(x / math.sqrt(2)) - q
            pdf = _INV_SQRT_2PI * math.exp(-0.5 * x * x)
            if pdf == 0 or not math.isfinite(pdf):
                break
            u = err / pdf
            nxt = x + u / (1 - 0.5 * x * u)
            if not math.isfinite(nxt) or nxt == x:
                break
            x = nxt
    return x


# ---------------------------------------------------------------------------
# Descriptive statistics
# ---------------------------------------------------------------------------

def total(values: Iterable[Any]) -> float:
    return float(sum(to_numbers(values)))


def sum_squares(values: Iterable[Any]) -> float:
    data = to_numbers(values)
    return float(sum(v * v for v in data))


def sum_products(xs: Iterable[Any], ys: Iterable[Any]) -> float:
    x, y = to_pairs(xs, ys, 1)
    return float(sum(a * b for a, b in zip(x, y)))


def count(values: Iterable[Any]) -> int:
    return len(to_numbers(values))


def minimum(values: Iterable[Any]) -> float:
    return min(to_numbers(values))


def maximum(values: Iterable[Any]) -> float:
    return max(to_numbers(values))


def data_range(values: Iterable[Any]) -> float:
    data = to_numbers(values)
    return max(data) - min(data)


def mean(values: Iterable[Any]) -> float:
    data = to_numbers(values)
    return sum(data) / len(data)


def weighted_mean(values: Iterable[Any], weights: Iterable[Any]) -> float:
    data, w = to_pairs(values, weights, 1)
    numerator = 0.0
    denominator = 0.0
    for index, (value, weight) in enumerate(zip(data, w)):
        if weight < 0:
            raise StatisticsError(f'weights[{index}] must be non-negative (received {weight!r})', 'EDOMAIN')
        numerator += value * weight
        denominator += weight
    if not denominator > 0:
        raise StatisticsError('weights must have a positive sum', 'EDOMAIN')
    return numerator / denominator


def geometric_mean(values: Iterable[Any]) -> float:
    data = to_numbers(values)
    total_log = 0.0
    for index, value in enumerate(data):
        if not value > 0:
            raise StatisticsError(
                f'geometric_mean requires strictly positive values (values[{index}] = {value!r})', 'EDOMAIN'
            )
        total_log += math.log(value)
    return math.exp(total_log / len(data))


def harmonic_mean(values: Iterable[Any]) -> float:
    data = to_numbers(values)
    reciprocal_sum = 0.0
    for index, value in enumerate(data):
        if not value > 0:
            raise StatisticsError(
                f'harmonic_mean requires strictly positive values (values[{index}] = {value!r})', 'EDOMAIN'
            )
        reciprocal_sum += 1.0 / value
    return len(data) / reciprocal_sum


def rms(values: Iterable[Any]) -> float:
    data = to_numbers(values)
    return math.sqrt(sum(v * v for v in data) / len(data))


def trimmed_mean(values: Iterable[Any], proportion: float = 0.1) -> float:
    data = to_numbers(values)
    if isinstance(proportion, bool) or not isinstance(proportion, (int, float)) or not math.isfinite(proportion) or proportion < 0 or proportion >= 0.5:
        raise StatisticsError('proportion must be a finite number in [0, 0.5)', 'EDOMAIN')
    ordered = sorted(data)
    cut = int(math.floor(len(ordered) * proportion))
    if 2 * cut >= len(ordered):
        raise StatisticsError('trimming proportion removes every value', 'EDOMAIN')
    kept = ordered[cut:len(ordered) - cut]
    return sum(kept) / len(kept)


def median(values: Iterable[Any]) -> float:
    ordered = sorted(to_numbers(values))
    n = len(ordered)
    mid = n // 2
    return ordered[mid] if n % 2 == 1 else (ordered[mid - 1] + ordered[mid]) / 2


def mode(values: Iterable[Any]) -> list[float]:
    data = to_numbers(values)
    counts: dict[float, int] = {}
    best = 0
    for value in data:
        nxt = counts.get(value, 0) + 1
        counts[value] = nxt
        if nxt > best:
            best = nxt
    return sorted(value for value, frequency in counts.items() if frequency == best)


def quantile(values: Iterable[Any], p: float) -> float:
    p = _assert_probability(p, 'p')
    ordered = sorted(to_numbers(values))
    n = len(ordered)
    if n == 1:
        return ordered[0]
    if p == 0:
        return ordered[0]
    if p == 1:
        return ordered[-1]
    h = (n - 1) * p
    lo = int(math.floor(h))
    hi = int(math.ceil(h))
    if lo == hi:
        return ordered[lo]
    return ordered[lo] + (h - lo) * (ordered[hi] - ordered[lo])


def percentile(values: Iterable[Any], k: float) -> float:
    if isinstance(k, bool) or not isinstance(k, (int, float)) or not math.isfinite(k) or k < 0 or k > 100:
        raise StatisticsError(f'k must be between 0 and 100 (received {k!r})', 'EDOMAIN')
    return quantile(values, k / 100)


def quartiles(values: Iterable[Any]) -> dict[str, float]:
    data = to_numbers(values)
    q1 = quantile(data, 0.25)
    q2 = quantile(data, 0.5)
    q3 = quantile(data, 0.75)
    return {'q1': q1, 'q2': q2, 'q3': q3, 'iqr': q3 - q1}


def five_number_summary(values: Iterable[Any]) -> dict[str, float]:
    ordered = sorted(to_numbers(values))
    q1 = quantile(ordered, 0.25)
    med = quantile(ordered, 0.5)
    q3 = quantile(ordered, 0.75)
    return {
        'min': ordered[0], 'q1': q1, 'median': med, 'q3': q3,
        'max': ordered[-1], 'iqr': q3 - q1, 'n': len(ordered),
    }


def variance(values: Iterable[Any], sample: bool = True) -> float:
    data = to_numbers(values)
    n = len(data)
    if sample and n < 2:
        raise StatisticsError('sample variance requires at least two values', 'EDOMAIN')
    mu = sum(data) / n
    ss = sum((x - mu) ** 2 for x in data)
    return ss / (n - 1 if sample else n)


def variance_sample(values: Iterable[Any]) -> float:
    return variance(values, sample=True)


def variance_population(values: Iterable[Any]) -> float:
    return variance(values, sample=False)


def std(values: Iterable[Any], sample: bool = True) -> float:
    return math.sqrt(variance(values, sample=sample))


def std_sample(values: Iterable[Any]) -> float:
    return std(values, sample=True)


def std_population(values: Iterable[Any]) -> float:
    return std(values, sample=False)


def standard_error(values: Iterable[Any]) -> float:
    data = to_numbers(values)
    if len(data) < 2:
        raise StatisticsError('standard error requires at least two values', 'EDOMAIN')
    return std_sample(data) / math.sqrt(len(data))


def mean_absolute_deviation(values: Iterable[Any]) -> float:
    data = to_numbers(values)
    mu = mean(data)
    return sum(abs(x - mu) for x in data) / len(data)


def median_absolute_deviation(values: Iterable[Any], scaled: bool = False) -> float:
    data = to_numbers(values)
    med = median(data)
    mad = median([abs(x - med) for x in data])
    return mad * 1.4826 if scaled else mad


def skewness(values: Iterable[Any], sample: bool = False) -> float:
    data = to_numbers(values)
    n = len(data)
    if sample and n < 3:
        raise StatisticsError('sample skewness requires at least three values', 'EDOMAIN')
    mu = mean(data)
    m2 = sum((x - mu) ** 2 for x in data) / n
    m3 = sum((x - mu) ** 3 for x in data) / n
    if m2 == 0:
        return math.nan
    g1 = m3 / (m2 ** 1.5)
    if not sample:
        return g1
    return (math.sqrt(n * (n - 1)) / (n - 2)) * g1


def kurtosis(values: Iterable[Any], sample: bool = False) -> float:
    data = to_numbers(values)
    n = len(data)
    if sample and n < 4:
        raise StatisticsError('sample kurtosis requires at least four values', 'EDOMAIN')
    mu = mean(data)
    m2 = sum((x - mu) ** 2 for x in data) / n
    m4 = sum((x - mu) ** 4 for x in data) / n
    if m2 == 0:
        return math.nan
    g2 = m4 / (m2 * m2) - 3
    if not sample:
        return g2
    return ((n + 1) * g2 + 6) * (n - 1) / ((n - 2) * (n - 3))


def coefficient_of_variation(values: Iterable[Any], sample: bool = True) -> float:
    data = to_numbers(values)
    mu = mean(data)
    if mu == 0:
        raise StatisticsError('coefficient of variation is undefined when the mean is zero', 'EDOMAIN')
    return std(data, sample=sample) / mu


def z_scores(values: Iterable[Any], sample: bool = True) -> list[float]:
    data = to_numbers(values)
    mu = mean(data)
    s = std(data, sample=sample)
    if s == 0:
        raise StatisticsError('z-scores are undefined when the standard deviation is zero', 'EDOMAIN')
    return [(x - mu) / s for x in data]


def frequency_table(values: Iterable[Any]) -> list[dict[str, float]]:
    ordered = sorted(to_numbers(values))
    n = len(ordered)
    rows: list[dict[str, float]] = []
    i = 0
    cumulative = 0
    while i < n:
        j = i
        while j < n and ordered[j] == ordered[i]:
            j += 1
        frequency = j - i
        cumulative += frequency
        rows.append({
            'value': ordered[i],
            'count': frequency,
            'relative_frequency': frequency / n,
            'cumulative_count': cumulative,
            'cumulative_frequency': cumulative / n,
        })
        i = j
    return rows


def rank_values(values: Iterable[Any]) -> list[float]:
    data = to_numbers(values)
    order = sorted(range(len(data)), key=lambda idx: (data[idx], idx))
    ranks = [0.0] * len(data)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and data[order[j + 1]] == data[order[i]]:
            j += 1
        average_rank = (i + j) / 2 + 1
        for k in range(i, j + 1):
            ranks[order[k]] = average_rank
        i = j + 1
    return ranks


def describe(values: Iterable[Any], sample: bool = True) -> dict[str, Any]:
    data = to_numbers(values)
    ordered = sorted(data)
    var = variance(data, sample=sample)
    q = quartiles(data)
    return {
        'n': len(data),
        'sum': sum(data),
        'mean': mean(data),
        'median': median(data),
        'mode': mode(data),
        'min': ordered[0],
        'max': ordered[-1],
        'range': ordered[-1] - ordered[0],
        'variance': var,
        'std': math.sqrt(var),
        'q1': q['q1'],
        'q3': q['q3'],
        'iqr': q['iqr'],
        'skewness': skewness(data),
        'kurtosis': kurtosis(data),
    }


# ---------------------------------------------------------------------------
# Correlation and regression
# ---------------------------------------------------------------------------

def _solve_least_squares(matrix: Sequence[Sequence[float]], rhs: Sequence[float]) -> list[float]:
    """Householder QR least-squares solver (mirrors the JavaScript engine)."""
    m = len(matrix)
    n = len(matrix[0]) if m else 0
    if n == 0 or m < n:
        raise StatisticsError('least-squares system has an invalid shape', 'ESHAPE')
    r = [list(row) for row in matrix]
    y = list(rhs)
    col_norms = [math.sqrt(sum(r[i][j] * r[i][j] for i in range(m))) for j in range(n)]
    for k in range(n):
        norm = math.sqrt(sum(r[i][k] * r[i][k] for i in range(k, m)))
        if norm == 0:
            raise StatisticsError('regression design matrix is singular', 'ESINGULAR')
        alpha = -norm if r[k][k] >= 0 else norm
        v = [r[k][k] - alpha] + [r[i][k] for i in range(k + 1, m)]
        vv = sum(t * t for t in v)
        if vv > 0:
            for j in range(k, n):
                dot = sum(v[i - k] * r[i][j] for i in range(k, m))
                factor = 2 * dot / vv
                for i in range(k, m):
                    r[i][j] -= factor * v[i - k]
            dot_y = sum(v[i - k] * y[i] for i in range(k, m))
            factor_y = 2 * dot_y / vv
            for i in range(k, m):
                y[i] -= factor_y * v[i - k]
    x = [0.0] * n
    for i in range(n - 1, -1, -1):
        s = y[i] - sum(r[i][j] * x[j] for j in range(i + 1, n))
        if abs(r[i][i]) <= 1e-12 * max(1.0, col_norms[i]):
            raise StatisticsError('regression design matrix is singular', 'ESINGULAR')
        x[i] = s / r[i][i]
    return x


def _clamp_unit(value: float) -> float:
    if value > 1 and value < 1 + 1e-12:
        return 1.0
    if value < -1 and value > -1 - 1e-12:
        return -1.0
    return max(-1.0, min(1.0, value))


def _fit_statistics(y: Sequence[float], predicted: Sequence[float]) -> dict[str, Any]:
    n = len(y)
    residuals = [y[i] - predicted[i] for i in range(n)]
    sse = sum(r * r for r in residuals)
    mae = sum(abs(r) for r in residuals)
    y_mean = sum(y) / n
    sst = sum((v - y_mean) ** 2 for v in y)
    if sst == 0:
        r2 = 1.0 if sse == 0 else 0.0
    else:
        r2 = 1 - sse / sst
        if 1 < r2 < 1 + 1e-12:
            r2 = 1.0
        if -1e-12 < r2 < 0:
            r2 = 0.0
    return {
        'n': n, 'sse': sse, 'mse': sse / n, 'rmse': math.sqrt(sse / n),
        'mae': mae, 'r2': r2, 'residuals': residuals, 'y_mean': y_mean,
    }


def _fmt(value: float) -> str:
    if value == 0:
        return '0'
    if not math.isfinite(value):
        return str(value)
    return f'{value:.10g}'


def _magnitude_text(value: float, variable: str) -> str:
    absolute = abs(value)
    if variable and float(f'{absolute:.10g}') == 1.0:
        return ''
    return _fmt(absolute)


def _signed_term(value: float, variable: str) -> str:
    return f"{' - ' if value < 0 else ' + '}{_magnitude_text(value, variable)}{variable}"


def _format_linear_equation(intercept: float, slope: float) -> str:
    if slope == 0:
        return f'y = {_fmt(intercept)}'
    text = 'y = ' + ('-' if slope < 0 else '') + f"{_magnitude_text(slope, 'x')}x"
    if intercept != 0:
        text += _signed_term(intercept, '')
    return text


def _format_polynomial_equation(coefficients: Sequence[float]) -> str:
    if len(coefficients) == 1:
        return f'y = {_fmt(coefficients[0])}'
    text = 'y = '
    first = True
    for power in range(len(coefficients) - 1, -1, -1):
        coefficient = coefficients[power]
        if coefficient == 0:
            continue
        variable = '' if power == 0 else ('x' if power == 1 else f'x^{power}')
        magnitude = _magnitude_text(coefficient, variable)
        if first:
            text += f"{'-' if coefficient < 0 else ''}{magnitude}{variable}"
            first = False
        else:
            text += f"{' - ' if coefficient < 0 else ' + '}{magnitude}{variable}"
    if first:
        text += '0'
    return text


def covariance(xs: Iterable[Any], ys: Iterable[Any], sample: bool = True) -> float:
    x, y = to_pairs(xs, ys, 2 if sample else 1)
    n = len(x)
    x_mean = sum(x) / n
    y_mean = sum(y) / n
    return sum((x[i] - x_mean) * (y[i] - y_mean) for i in range(n)) / (n - 1 if sample else n)


def correlation(xs: Iterable[Any], ys: Iterable[Any]) -> float:
    x, y = to_pairs(xs, ys, 2)
    n = len(x)
    x_mean = sum(x) / n
    y_mean = sum(y) / n
    sxx = syy = sxy = 0.0
    for i in range(n):
        dx = x[i] - x_mean
        dy = y[i] - y_mean
        sxx += dx * dx
        syy += dy * dy
        sxy += dx * dy
    if sxx == 0 or syy == 0:
        raise StatisticsError('correlation is undefined when one of the variables is constant', 'EDOMAIN')
    return _clamp_unit(sxy / math.sqrt(sxx * syy))


def rank_correlation(xs: Iterable[Any], ys: Iterable[Any]) -> float:
    x, y = to_pairs(xs, ys, 2)
    return correlation(rank_values(x), rank_values(y))


def linear_regression(xs: Iterable[Any], ys: Iterable[Any]) -> dict[str, Any]:
    x, y = to_pairs(xs, ys, 2)
    n = len(x)
    x_mean = sum(x) / n
    y_mean = sum(y) / n
    sxx = syy = sxy = 0.0
    for i in range(n):
        dx = x[i] - x_mean
        dy = y[i] - y_mean
        sxx += dx * dx
        syy += dy * dy
        sxy += dx * dy
    if sxx == 0:
        raise StatisticsError('x values are all equal; the least-squares line is undefined', 'EDOMAIN')
    slope = sxy / sxx
    intercept = y_mean - slope * x_mean
    predicted = [slope * value + intercept for value in x]
    fit = _fit_statistics(y, predicted)
    r = 0.0 if syy == 0 else _clamp_unit(sxy / math.sqrt(sxx * syy))
    rse = math.sqrt(fit['sse'] / (n - 2)) if n > 2 else math.nan
    return {
        'model': 'linear',
        'degree': 1,
        'n': n,
        'slope': slope,
        'intercept': intercept,
        'coefficients': [intercept, slope],
        'r': r,
        'r2': fit['r2'],
        'sxx': sxx,
        'syy': syy,
        'sxy': sxy,
        'covariance': sxy / (n - 1),
        'sse': fit['sse'],
        'mse': fit['mse'],
        'rmse': fit['rmse'],
        'mae': fit['mae'],
        'residual_standard_error': rse,
        'slope_standard_error': rse / math.sqrt(sxx),
        'intercept_standard_error': rse * math.sqrt(1 / n + (x_mean * x_mean) / sxx),
        'residuals': fit['residuals'],
        'x_mean': x_mean,
        'y_mean': y_mean,
        'equation': _format_linear_equation(intercept, slope),
        'predict': lambda value: slope * value + intercept,
    }


def polynomial_regression(xs: Iterable[Any], ys: Iterable[Any], degree: int = 2) -> dict[str, Any]:
    degree = _assert_non_negative_integer(degree, 'degree')
    if degree < 1:
        raise StatisticsError('degree must be at least 1', 'EDOMAIN')
    if degree == 1:
        return linear_regression(xs, ys)
    x, y = to_pairs(xs, ys, degree + 1)
    n = len(x)
    x_mean = sum(x) / n
    x_scale = max(abs(v - x_mean) for v in x)
    if x_scale == 0:
        raise StatisticsError('x values are all equal; polynomial regression is undefined', 'EDOMAIN')
    design = []
    for value in x:
        u = (value - x_mean) / x_scale
        row = []
        power = 1.0
        for _ in range(degree + 1):
            row.append(power)
            power *= u
        design.append(row)
    centered = _solve_least_squares(design, y)
    coefficients = [0.0] * (degree + 1)
    inv_scale = 1.0 / x_scale
    shift = -x_mean * inv_scale
    for j in range(degree + 1):
        c = centered[j]
        if c == 0:
            continue
        for i in range(j + 1):
            coefficients[i] += c * math.comb(j, i) * (inv_scale ** i) * (shift ** (j - i))

    def predict(value: float) -> float:
        u = (value - x_mean) / x_scale
        total_value = 0.0
        for j in range(degree, -1, -1):
            total_value = total_value * u + centered[j]
        return total_value

    predicted = [predict(value) for value in x]
    fit = _fit_statistics(y, predicted)
    result: dict[str, Any] = {
        'model': 'quadratic' if degree == 2 else ('cubic' if degree == 3 else 'polynomial'),
        'degree': degree,
        'n': n,
        'coefficients': coefficients,
        'centered_coefficients': centered,
        'x_mean': x_mean,
        'x_scale': x_scale,
        'r2': fit['r2'],
        'sse': fit['sse'],
        'mse': fit['mse'],
        'rmse': fit['rmse'],
        'mae': fit['mae'],
        'residuals': fit['residuals'],
        'y_mean': fit['y_mean'],
        'equation': _format_polynomial_equation(coefficients),
        'predict': predict,
    }
    if degree == 2:
        c, b, a = coefficients
        result.update({'a': a, 'b': b, 'c': c})
        if a != 0:
            vx = -b / (2 * a)
            result['vertex'] = {'x': vx, 'y': predict(vx)}
        else:
            result['vertex'] = None
    return result


def quadratic_regression(xs: Iterable[Any], ys: Iterable[Any]) -> dict[str, Any]:
    return polynomial_regression(xs, ys, 2)


def _check_positive(values: Sequence[float], name: str) -> None:
    for index, value in enumerate(values):
        if not value > 0:
            raise StatisticsError(
                f'{name}[{index}] must be greater than zero for this model (received {value!r})', 'EDOMAIN'
            )


def exponential_regression(xs: Iterable[Any], ys: Iterable[Any]) -> dict[str, Any]:
    x, y = to_pairs(xs, ys, 2)
    _check_positive(y, 'y')
    linear = linear_regression(x, [math.log(v) for v in y])
    a = math.exp(linear['intercept'])
    b = linear['slope']
    predicted = [a * math.exp(b * value) for value in x]
    fit = _fit_statistics(y, predicted)
    return {
        'model': 'exponential',
        'n': len(x),
        'a': a,
        'b': b,
        'base': math.exp(b),
        'coefficients': [a, b],
        'r2': fit['r2'],
        'r2_log': linear['r2'],
        'r_log': linear['r'],
        'sse': fit['sse'],
        'mse': fit['mse'],
        'rmse': fit['rmse'],
        'mae': fit['mae'],
        'residuals': fit['residuals'],
        'x_mean': linear['x_mean'],
        'y_mean': fit['y_mean'],
        'equation': f'y = {_fmt(a)}e^({_fmt(b)}x)',
        'predict': lambda value: a * math.exp(b * value),
    }


def logarithmic_regression(xs: Iterable[Any], ys: Iterable[Any]) -> dict[str, Any]:
    x, y = to_pairs(xs, ys, 2)
    _check_positive(x, 'x')
    linear = linear_regression([math.log(v) for v in x], y)
    a = linear['intercept']
    b = linear['slope']
    predicted = [a + b * math.log(value) for value in x]
    fit = _fit_statistics(y, predicted)
    return {
        'model': 'logarithmic',
        'n': len(x),
        'a': a,
        'b': b,
        'coefficients': [a, b],
        'r': linear['r'],
        'r2': fit['r2'],
        'sse': fit['sse'],
        'mse': fit['mse'],
        'rmse': fit['rmse'],
        'mae': fit['mae'],
        'residuals': fit['residuals'],
        'x_mean': linear['x_mean'],
        'y_mean': fit['y_mean'],
        'equation': f"y = {_fmt(a)}{' - ' if b < 0 else ' + '}{_fmt(abs(b))}ln(x)",
        'predict': lambda value: a + b * math.log(value),
    }


def power_regression(xs: Iterable[Any], ys: Iterable[Any]) -> dict[str, Any]:
    x, y = to_pairs(xs, ys, 2)
    _check_positive(x, 'x')
    _check_positive(y, 'y')
    linear = linear_regression([math.log(v) for v in x], [math.log(v) for v in y])
    a = math.exp(linear['intercept'])
    b = linear['slope']
    predicted = [a * (value ** b) for value in x]
    fit = _fit_statistics(y, predicted)
    return {
        'model': 'power',
        'n': len(x),
        'a': a,
        'b': b,
        'coefficients': [a, b],
        'r2': fit['r2'],
        'r2_log': linear['r2'],
        'r_log': linear['r'],
        'sse': fit['sse'],
        'mse': fit['mse'],
        'rmse': fit['rmse'],
        'mae': fit['mae'],
        'residuals': fit['residuals'],
        'x_mean': linear['x_mean'],
        'y_mean': fit['y_mean'],
        'equation': f'y = {_fmt(a)}x^({_fmt(b)})',
        'predict': lambda value: a * (value ** b),
    }


def multiple_linear_regression(
    rows: Iterable[Iterable[Any]], ys: Iterable[Any], intercept: bool = True
) -> dict[str, Any]:
    if rows is None or isinstance(rows, (str, bytes)):
        raise StatisticsError('rows must be an array of predictor vectors', 'EINVAL')
    x_rows: list[list[float]] = []
    p = -1
    for index, row in enumerate(rows):
        values = to_numbers(row, f'rows[{index}]')
        if p == -1:
            p = len(values)
        elif len(values) != p:
            raise StatisticsError(f'rows[{index}] has {len(values)} predictors; expected {p}', 'ESHAPE')
        x_rows.append(values)
    if not x_rows:
        raise StatisticsError('rows must contain at least one row', 'EEMPTY')
    y = to_numbers(ys, 'y')
    if len(y) != len(x_rows):
        raise StatisticsError(f'rows and y must have the same length (got {len(x_rows)} and {len(y)})', 'ESHAPE')
    columns = p + (1 if intercept else 0)
    if len(x_rows) < columns:
        raise StatisticsError(f'at least {columns} observations are required for {columns} coefficients', 'EDOMAIN')
    design = [[1.0, *row] if intercept else list(row) for row in x_rows]
    coefficients = _solve_least_squares(design, y)
    predicted: list[float] = []
    for row in x_rows:
        value = coefficients[0] if intercept else 0.0
        for j in range(p):
            value += coefficients[j + (1 if intercept else 0)] * row[j]
        predicted.append(value)
    fit = _fit_statistics(y, predicted)
    equation = 'y = '
    first = True
    for j, coefficient in enumerate(coefficients):
        variable = '' if intercept and j == 0 else f'x{j if intercept else j + 1}'
        magnitude = _magnitude_text(coefficient, variable)
        if first:
            equation += f"{'-' if coefficient < 0 else ''}{magnitude}{variable}"
            first = False
        else:
            equation += f"{' - ' if coefficient < 0 else ' + '}{magnitude}{variable}"
    if first:
        equation += '0'

    def predict(row: Iterable[Any]) -> float:
        values = to_numbers(row, 'row')
        if len(values) != p:
            raise StatisticsError(f'predict expects {p} predictor values (got {len(values)})', 'ESHAPE')
        result = coefficients[0] if intercept else 0.0
        for j in range(p):
            result += coefficients[j + (1 if intercept else 0)] * values[j]
        return result

    return {
        'model': 'multiple-linear',
        'n': len(x_rows),
        'p': p,
        'intercept': intercept,
        'coefficients': coefficients,
        'r2': fit['r2'],
        'sse': fit['sse'],
        'mse': fit['mse'],
        'rmse': fit['rmse'],
        'mae': fit['mae'],
        'residuals': fit['residuals'],
        'y_mean': fit['y_mean'],
        'equation': equation,
        'predict': predict,
    }


def regress(model: str, xs: Iterable[Any], ys: Iterable[Any], **options: Any) -> dict[str, Any]:
    name = str(model or '').strip().lower()
    if name in ('linear', 'lin', 'line'):
        return linear_regression(xs, ys)
    if name in ('quadratic', 'quad'):
        return quadratic_regression(xs, ys)
    if name in ('polynomial', 'poly'):
        return polynomial_regression(xs, ys, options.get('degree', 2))
    if name in ('exponential', 'exp'):
        return exponential_regression(xs, ys)
    if name in ('logarithmic', 'log', 'ln'):
        return logarithmic_regression(xs, ys)
    if name in ('power', 'pow'):
        return power_regression(xs, ys)
    raise StatisticsError(f'unknown regression model "{model}"', 'EINVAL')


# ---------------------------------------------------------------------------
# Distributions
# ---------------------------------------------------------------------------

def _check_real(x: Any, name: str = 'x') -> float:
    if isinstance(x, bool) or not isinstance(x, (int, float)) or math.isnan(x):
        raise StatisticsError(f'{name} must be a number (received NaN)', 'EINVAL')
    return float(x)


def _clamp01(x: float) -> float:
    return 0.0 if x < 0 else (1.0 if x > 1 else x)


def _inverse_increasing_log(f: Callable[[float], float], p: float, max_iter: int = 120) -> float:
    if f(1.0) < p:
        lo, hi = 0.0, 1.0
        guard = 0
        while f(math.exp(hi)) < p:
            lo = hi
            hi = hi * 2 + 1
            guard += 1
            if hi > 710 or guard > 24:
                return math.inf
    else:
        hi, lo = 0.0, -1.0
        guard = 0
        while f(math.exp(lo)) > p:
            hi = lo
            lo *= 2
            guard += 1
            if lo < -745 or guard > 24:
                return 0.0
    for _ in range(max_iter):
        mid = 0.5 * (lo + hi)
        if mid == lo or mid == hi:
            break
        if f(math.exp(mid)) < p:
            lo = mid
        else:
            hi = mid
    return math.exp(0.5 * (lo + hi))


def _inverse_decreasing_log(g: Callable[[float], float], q: float, max_iter: int = 120) -> float:
    if g(1.0) > q:
        lo, hi = 0.0, 1.0
        guard = 0
        while g(math.exp(hi)) > q:
            lo = hi
            hi = hi * 2 + 1
            guard += 1
            if hi > 710 or guard > 24:
                return math.inf
    else:
        hi, lo = 0.0, -1.0
        guard = 0
        while g(math.exp(lo)) < q:
            hi = lo
            lo *= 2
            guard += 1
            if lo < -745 or guard > 24:
                return 0.0
    for _ in range(max_iter):
        mid = 0.5 * (lo + hi)
        if mid == lo or mid == hi:
            break
        if g(math.exp(mid)) > q:
            lo = mid
        else:
            hi = mid
    return math.exp(0.5 * (lo + hi))


# Normal ---------------------------------------------------------------------

def normal_pdf(x: float, mu: float = 0.0, sigma: float = 1.0) -> float:
    mu = _assert_finite(mu, 'mu')
    sigma = _assert_positive(sigma, 'sigma')
    x = _check_real(x, 'x')
    z = (x - mu) / sigma
    return math.exp(-0.5 * z * z) / (sigma * _SQRT_2PI)


def normal_cdf(x: float, mu: float = 0.0, sigma: float = 1.0) -> float:
    mu = _assert_finite(mu, 'mu')
    sigma = _assert_positive(sigma, 'sigma')
    x = _check_real(x, 'x')
    return standard_normal_cdf((x - mu) / sigma)


def normal_sf(x: float, mu: float = 0.0, sigma: float = 1.0) -> float:
    mu = _assert_finite(mu, 'mu')
    sigma = _assert_positive(sigma, 'sigma')
    x = _check_real(x, 'x')
    return standard_normal_cdf(-(x - mu) / sigma)


def normal_inv_cdf(p: float, mu: float = 0.0, sigma: float = 1.0) -> float:
    mu = _assert_finite(mu, 'mu')
    sigma = _assert_positive(sigma, 'sigma')
    p = _assert_probability(p, 'p')
    return mu + sigma * standard_normal_inv_cdf(p)


# Binomial -------------------------------------------------------------------

def _check_binomial(n: Any, p: Any) -> tuple[int, float]:
    return _assert_non_negative_integer(n, 'n'), _assert_probability(p, 'p')


def binomial_pmf(k: float, n: int, p: float) -> float:
    n, p = _check_binomial(n, p)
    k = _check_real(k, 'k')
    if not float(k).is_integer() or k < 0 or k > n:
        return 0.0
    k = int(k)
    if p == 0:
        return 1.0 if k == 0 else 0.0
    if p == 1:
        return 1.0 if k == n else 0.0
    return math.exp(log_choose(n, k) + k * math.log(p) + (n - k) * math.log1p(-p))


def binomial_cdf(k: float, n: int, p: float) -> float:
    n, p = _check_binomial(n, p)
    k = _check_real(k, 'k')
    if k < 0:
        return 0.0
    if k >= n:
        return 1.0
    kk = int(math.floor(k))
    if p == 0:
        return 1.0
    if p == 1:
        return 0.0
    return beta_i(1 - p, n - kk, kk + 1)


def binomial_sf(k: float, n: int, p: float) -> float:
    n, p = _check_binomial(n, p)
    k = _check_real(k, 'k')
    if k < 0:
        return 1.0
    if k >= n:
        return 0.0
    kk = int(math.floor(k))
    if p == 0:
        return 0.0
    if p == 1:
        return 1.0
    return beta_i(p, kk + 1, n - kk)


def binomial_inv_cdf(prob: float, n: int, p: float) -> int:
    n, p = _check_binomial(n, p)
    prob = _assert_probability(prob, 'prob')
    if p == 0:
        return 0
    if p == 1:
        return 0 if prob == 0 else n
    if prob <= 0:
        return 0
    if prob >= 1:
        return n
    lo, hi = 0, n
    while lo < hi:
        mid = (lo + hi) // 2
        if binomial_cdf(mid, n, p) >= prob:
            hi = mid
        else:
            lo = mid + 1
    return lo


# Poisson --------------------------------------------------------------------

def _check_poisson(lam: Any) -> float:
    return _assert_non_negative(lam, 'lambda')


def poisson_pmf(k: float, lam: float) -> float:
    lam = _check_poisson(lam)
    k = _check_real(k, 'k')
    if not float(k).is_integer() or k < 0:
        return 0.0
    k = int(k)
    if lam == 0:
        return 1.0 if k == 0 else 0.0
    return math.exp(-lam + k * math.log(lam) - log_factorial(k))


def poisson_cdf(k: float, lam: float) -> float:
    lam = _check_poisson(lam)
    k = _check_real(k, 'k')
    if k < 0:
        return 0.0
    if k == math.inf:
        return 1.0
    return gamma_q(math.floor(k) + 1, lam)


def poisson_sf(k: float, lam: float) -> float:
    lam = _check_poisson(lam)
    k = _check_real(k, 'k')
    if k < 0:
        return 1.0
    if k == math.inf:
        return 0.0
    return gamma_p(math.floor(k) + 1, lam)


def poisson_inv_cdf(prob: float, lam: float) -> float:
    lam = _check_poisson(lam)
    prob = _assert_probability(prob, 'prob')
    if lam == 0:
        return 0
    if prob <= 0:
        return 0
    if prob >= 1:
        return math.inf
    hi = max(1, int(math.ceil(lam)))
    while poisson_cdf(hi, lam) < prob:
        hi = hi * 2 + 1
        if hi > 1e15:
            return math.inf
    lo = 0
    while lo < hi:
        mid = (lo + hi) // 2
        if poisson_cdf(mid, lam) >= prob:
            hi = mid
        else:
            lo = mid + 1
    return lo


# Geometric ------------------------------------------------------------------

def _check_geometric(p: Any) -> float:
    p = _assert_probability(p, 'p')
    if not p > 0:
        raise StatisticsError('p must be greater than zero for the geometric distribution', 'EDOMAIN')
    return p


def geometric_pmf(k: float, p: float) -> float:
    p = _check_geometric(p)
    k = _check_real(k, 'k')
    if not float(k).is_integer() or k < 1:
        return 0.0
    k = int(k)
    if p == 1:
        return 1.0 if k == 1 else 0.0
    return math.exp(math.log(p) + (k - 1) * math.log1p(-p))


def geometric_cdf(k: float, p: float) -> float:
    p = _check_geometric(p)
    k = _check_real(k, 'k')
    if k < 1:
        return 0.0
    if k == math.inf:
        return 1.0
    if p == 1:
        return 1.0
    return -math.expm1(math.floor(k) * math.log1p(-p))


def geometric_sf(k: float, p: float) -> float:
    p = _check_geometric(p)
    k = _check_real(k, 'k')
    if k < 1:
        return 1.0
    if k == math.inf:
        return 0.0
    if p == 1:
        return 0.0
    return math.exp(math.floor(k) * math.log1p(-p))


def geometric_inv_cdf(prob: float, p: float) -> float:
    p = _check_geometric(p)
    prob = _assert_probability(prob, 'prob')
    if p == 1:
        return 1
    if prob <= 0:
        return 1
    if prob >= 1:
        return math.inf
    log_q = math.log1p(-p)
    ratio = math.log1p(-prob) / log_q if prob <= 0.5 else math.log(1 - prob) / log_q
    k = max(1, int(math.ceil(ratio)))
    guard = 0
    while k > 1 and geometric_cdf(k - 1, p) >= prob and guard < 4:
        k -= 1
        guard += 1
    guard = 0
    while geometric_cdf(k, p) < prob and guard < 4:
        k += 1
        guard += 1
    if geometric_cdf(k, p) < prob:
        hi = max(1, k)
        while geometric_cdf(hi, p) < prob and hi < 1e300:
            hi *= 2
        lo = 1
        while lo < hi:
            mid = (lo + hi) // 2
            if geometric_cdf(mid, p) >= prob:
                hi = mid
            else:
                lo = mid + 1
        return lo
    return k


# Hypergeometric -------------------------------------------------------------

def _check_hypergeometric(N: Any, K: Any, n: Any) -> tuple[int, int, int]:
    big_n = _assert_positive_integer(N, 'N')
    big_k = _assert_non_negative_integer(K, 'K')
    draws = _assert_non_negative_integer(n, 'n')
    if big_k > big_n:
        raise StatisticsError(f'K must not exceed N (got K = {big_k}, N = {big_n})', 'EDOMAIN')
    if draws > big_n:
        raise StatisticsError(f'n must not exceed N (got n = {draws}, N = {big_n})', 'EDOMAIN')
    return big_n, big_k, draws


def _hyper_support(N: int, K: int, n: int) -> tuple[int, int]:
    return max(0, n - (N - K)), min(n, K)


def _hyper_pmf_unchecked(k: int, N: int, K: int, n: int) -> float:
    lo, hi = _hyper_support(N, K, n)
    if k < lo or k > hi:
        return 0.0
    return math.exp(log_choose(K, k) + log_choose(N - K, n - k) - log_choose(N, n))


def _hyper_lower_sum(kk: int, N: int, K: int, n: int, lo: int) -> float:
    term = _hyper_pmf_unchecked(lo, N, K, n)
    total_value = term
    for j in range(lo, kk):
        term *= ((K - j) * (n - j)) / ((j + 1) * (N - K - n + j + 1))
        total_value += term
    return total_value


def _hyper_upper_sum(kk: int, N: int, K: int, n: int, hi: int) -> float:
    term = _hyper_pmf_unchecked(hi, N, K, n)
    total_value = term
    for j in range(hi, kk + 1, -1):
        term *= (j * (N - K - n + j)) / ((K - j + 1) * (n - j + 1))
        total_value += term
    return total_value


def hypergeometric_pmf(k: float, N: int, K: int, n: int) -> float:
    big_n, big_k, draws = _check_hypergeometric(N, K, n)
    k = _check_real(k, 'k')
    if not float(k).is_integer():
        return 0.0
    return _hyper_pmf_unchecked(int(k), big_n, big_k, draws)


def hypergeometric_cdf(k: float, N: int, K: int, n: int) -> float:
    big_n, big_k, draws = _check_hypergeometric(N, K, n)
    k = _check_real(k, 'k')
    lo, hi = _hyper_support(big_n, big_k, draws)
    if k < lo:
        return 0.0
    if k >= hi:
        return 1.0
    kk = int(math.floor(k))
    if kk <= (lo + hi) / 2:
        return _clamp01(_hyper_lower_sum(kk, big_n, big_k, draws, lo))
    return _clamp01(1 - _hyper_upper_sum(kk, big_n, big_k, draws, hi))


def hypergeometric_sf(k: float, N: int, K: int, n: int) -> float:
    big_n, big_k, draws = _check_hypergeometric(N, K, n)
    k = _check_real(k, 'k')
    lo, hi = _hyper_support(big_n, big_k, draws)
    if k < lo:
        return 1.0
    if k >= hi:
        return 0.0
    kk = int(math.floor(k))
    if kk >= (lo + hi) / 2:
        return _clamp01(_hyper_upper_sum(kk, big_n, big_k, draws, hi))
    return _clamp01(1 - _hyper_lower_sum(kk, big_n, big_k, draws, lo))


def hypergeometric_inv_cdf(prob: float, N: int, K: int, n: int) -> int:
    big_n, big_k, draws = _check_hypergeometric(N, K, n)
    prob = _assert_probability(prob, 'prob')
    lo, hi = _hyper_support(big_n, big_k, draws)
    if prob <= 0:
        return lo
    if prob >= 1:
        return hi
    left, right = lo, hi
    while left < right:
        mid = (left + right) // 2
        if hypergeometric_cdf(mid, big_n, big_k, draws) >= prob:
            right = mid
        else:
            left = mid + 1
    return left


# Chi-square -----------------------------------------------------------------

def chi_square_pdf(x: float, df: float) -> float:
    df = _assert_positive(df, 'df')
    x = _check_real(x, 'x')
    if x < 0 or x == math.inf:
        return 0.0
    half = df / 2
    if x == 0:
        if df > 2:
            return 0.0
        if df == 2:
            return 0.5
        return math.inf
    return math.exp((half - 1) * math.log(x) - x / 2 - half * math.log(2) - log_gamma(half))


def chi_square_cdf(x: float, df: float) -> float:
    df = _assert_positive(df, 'df')
    x = _check_real(x, 'x')
    if x <= 0:
        return 0.0
    if x == math.inf:
        return 1.0
    return gamma_p(df / 2, x / 2)


def chi_square_sf(x: float, df: float) -> float:
    df = _assert_positive(df, 'df')
    x = _check_real(x, 'x')
    if x <= 0:
        return 1.0
    if x == math.inf:
        return 0.0
    return gamma_q(df / 2, x / 2)


def chi_square_inv_cdf(p: float, df: float) -> float:
    df = _assert_positive(df, 'df')
    p = _assert_probability(p, 'p')
    if p <= 0:
        return 0.0
    if p >= 1:
        return math.inf
    half = df / 2
    if p <= 0.5:
        return 2 * _inverse_increasing_log(lambda t: gamma_p(half, t), p)
    return 2 * _inverse_decreasing_log(lambda t: gamma_q(half, t), 1 - p)


# Student t ------------------------------------------------------------------

def student_t_pdf(x: float, df: float) -> float:
    df = _assert_positive(df, 'df')
    x = _check_real(x, 'x')
    if x == math.inf or x == -math.inf:
        return 0.0
    x2 = x * x
    if not math.isfinite(x2):
        return 0.0
    log_constant = log_gamma((df + 1) / 2) - log_gamma(df / 2) - 0.5 * math.log(df * math.pi)
    return math.exp(log_constant - ((df + 1) / 2) * math.log1p(x2 / df))


def student_t_cdf(x: float, df: float) -> float:
    df = _assert_positive(df, 'df')
    x = _check_real(x, 'x')
    if x == -math.inf:
        return 0.0
    if x == math.inf:
        return 1.0
    if x == 0:
        return 0.5
    x2 = x * x
    t = df / (df + x2) if math.isfinite(x2) else 0.0
    ib = beta_i(t, df / 2, 0.5)
    return 1 - 0.5 * ib if x > 0 else 0.5 * ib


def student_t_sf(x: float, df: float) -> float:
    df = _assert_positive(df, 'df')
    x = _check_real(x, 'x')
    if x == -math.inf:
        return 1.0
    if x == math.inf:
        return 0.0
    if x == 0:
        return 0.5
    x2 = x * x
    t = df / (df + x2) if math.isfinite(x2) else 0.0
    ib = beta_i(t, df / 2, 0.5)
    return 0.5 * ib if x > 0 else 1 - 0.5 * ib


def student_t_inv_cdf(p: float, df: float) -> float:
    df = _assert_positive(df, 'df')
    p = _assert_probability(p, 'p')
    if p == 0:
        return -math.inf
    if p == 1:
        return math.inf
    if p == 0.5:
        return 0.0
    if p > 0.5:
        return -student_t_inv_cdf(1 - p, df)

    def survival(t: float) -> float:
        t2 = t * t
        if not math.isfinite(t2):
            return 0.0
        return 0.5 * beta_i(df / (df + t2), df / 2, 0.5)

    return -_inverse_decreasing_log(survival, p)


# Exponential ----------------------------------------------------------------

def exponential_pdf(x: float, rate: float) -> float:
    rate = _assert_positive(rate, 'rate')
    x = _check_real(x, 'x')
    if x < 0 or x == math.inf:
        return 0.0
    return rate * math.exp(-rate * x)


def exponential_cdf(x: float, rate: float) -> float:
    rate = _assert_positive(rate, 'rate')
    x = _check_real(x, 'x')
    if x <= 0:
        return 0.0
    if x == math.inf:
        return 1.0
    return -math.expm1(-rate * x)


def exponential_sf(x: float, rate: float) -> float:
    rate = _assert_positive(rate, 'rate')
    x = _check_real(x, 'x')
    if x <= 0:
        return 1.0
    if x == math.inf:
        return 0.0
    return math.exp(-rate * x)


def exponential_inv_cdf(p: float, rate: float) -> float:
    rate = _assert_positive(rate, 'rate')
    p = _assert_probability(p, 'p')
    if p <= 0:
        return 0.0
    if p >= 1:
        return math.inf
    return (-math.log1p(-p) if p <= 0.5 else -math.log(1 - p)) / rate


# Uniform --------------------------------------------------------------------

def _check_uniform(a: Any, b: Any) -> tuple[float, float]:
    a = _assert_finite(a, 'a')
    b = _assert_finite(b, 'b')
    if not b > a:
        raise StatisticsError(f'b must be greater than a (got a = {a}, b = {b})', 'EDOMAIN')
    return a, b


def uniform_pdf(x: float, a: float = 0.0, b: float = 1.0) -> float:
    a, b = _check_uniform(a, b)
    x = _check_real(x, 'x')
    if x < a or x > b:
        return 0.0
    return 1.0 / (b - a)


def uniform_cdf(x: float, a: float = 0.0, b: float = 1.0) -> float:
    a, b = _check_uniform(a, b)
    x = _check_real(x, 'x')
    if x <= a:
        return 0.0
    if x >= b:
        return 1.0
    return (x - a) / (b - a)


def uniform_sf(x: float, a: float = 0.0, b: float = 1.0) -> float:
    a, b = _check_uniform(a, b)
    x = _check_real(x, 'x')
    if x <= a:
        return 1.0
    if x >= b:
        return 0.0
    return (b - x) / (b - a)


def uniform_inv_cdf(p: float, a: float = 0.0, b: float = 1.0) -> float:
    a, b = _check_uniform(a, b)
    p = _assert_probability(p, 'p')
    return a + p * (b - a)


# Log-normal -----------------------------------------------------------------

def _check_log_normal(mu: Any, sigma: Any) -> tuple[float, float]:
    return _assert_finite(mu, 'mu'), _assert_positive(sigma, 'sigma')


def log_normal_pdf(x: float, mu: float, sigma: float) -> float:
    mu, sigma = _check_log_normal(mu, sigma)
    x = _check_real(x, 'x')
    if x <= 0 or x == math.inf:
        return 0.0
    z = (math.log(x) - mu) / sigma
    return math.exp(-0.5 * z * z) / (x * sigma * _SQRT_2PI)


def log_normal_cdf(x: float, mu: float, sigma: float) -> float:
    mu, sigma = _check_log_normal(mu, sigma)
    x = _check_real(x, 'x')
    if x <= 0:
        return 0.0
    if x == math.inf:
        return 1.0
    return standard_normal_cdf((math.log(x) - mu) / sigma)


def log_normal_sf(x: float, mu: float, sigma: float) -> float:
    mu, sigma = _check_log_normal(mu, sigma)
    x = _check_real(x, 'x')
    if x <= 0:
        return 1.0
    if x == math.inf:
        return 0.0
    return standard_normal_cdf(-(math.log(x) - mu) / sigma)


def log_normal_inv_cdf(p: float, mu: float, sigma: float) -> float:
    mu, sigma = _check_log_normal(mu, sigma)
    p = _assert_probability(p, 'p')
    if p <= 0:
        return 0.0
    if p >= 1:
        return math.inf
    return math.exp(mu + sigma * standard_normal_inv_cdf(p))


# Beta -----------------------------------------------------------------------

def _check_beta(a: Any, b: Any) -> tuple[float, float]:
    return _assert_positive(a, 'a'), _assert_positive(b, 'b')


def beta_pdf(x: float, a: float, b: float) -> float:
    a, b = _check_beta(a, b)
    x = _check_real(x, 'x')
    if x < 0 or x > 1:
        return 0.0
    if x == 0:
        if a > 1:
            return 0.0
        if a == 1:
            return b
        return math.inf
    if x == 1:
        if b > 1:
            return 0.0
        if b == 1:
            return a
        return math.inf
    return math.exp((a - 1) * math.log(x) + (b - 1) * math.log1p(-x) - log_beta(a, b))


def beta_cdf(x: float, a: float, b: float) -> float:
    a, b = _check_beta(a, b)
    x = _check_real(x, 'x')
    return beta_i(x, a, b)


def beta_sf(x: float, a: float, b: float) -> float:
    a, b = _check_beta(a, b)
    x = _check_real(x, 'x')
    if x <= 0:
        return 1.0
    if x >= 1:
        return 0.0
    return beta_i(1 - x, b, a)


def _inverse_beta_i(a: float, b: float, p: float) -> float:
    if p <= 0:
        return 0.0
    if p >= 1:
        return 1.0
    if p > 0.5:
        return 1 - _inverse_beta_i(b, a, 1 - p)
    t_lo = -1.0
    guard = 0
    while beta_i(math.exp(t_lo), a, b) > p:
        t_lo *= 2
        guard += 1
        if t_lo < -745 or guard > 24:
            return 0.0
    t_hi = 0.0
    for _ in range(120):
        mid = 0.5 * (t_lo + t_hi)
        if beta_i(math.exp(mid), a, b) < p:
            t_lo = mid
        else:
            t_hi = mid
    return math.exp(0.5 * (t_lo + t_hi))


def beta_inv_cdf(p: float, a: float, b: float) -> float:
    a, b = _check_beta(a, b)
    p = _assert_probability(p, 'p')
    return _inverse_beta_i(a, b, p)


# Gamma ----------------------------------------------------------------------

def _check_gamma_params(shape: Any, rate: Any) -> tuple[float, float]:
    return _assert_positive(shape, 'shape'), _assert_positive(rate, 'rate')


def gamma_pdf(x: float, shape: float, rate: float) -> float:
    shape, rate = _check_gamma_params(shape, rate)
    x = _check_real(x, 'x')
    if x < 0 or x == math.inf:
        return 0.0
    if x == 0:
        if shape > 1:
            return 0.0
        if shape == 1:
            return rate
        return math.inf
    return math.exp(shape * math.log(rate) + (shape - 1) * math.log(x) - rate * x - log_gamma(shape))


def gamma_cdf(x: float, shape: float, rate: float) -> float:
    shape, rate = _check_gamma_params(shape, rate)
    x = _check_real(x, 'x')
    if x <= 0:
        return 0.0
    if x == math.inf:
        return 1.0
    return gamma_p(shape, rate * x)


def gamma_sf(x: float, shape: float, rate: float) -> float:
    shape, rate = _check_gamma_params(shape, rate)
    x = _check_real(x, 'x')
    if x <= 0:
        return 1.0
    if x == math.inf:
        return 0.0
    return gamma_q(shape, rate * x)


def gamma_inv_cdf(p: float, shape: float, rate: float) -> float:
    shape, rate = _check_gamma_params(shape, rate)
    p = _assert_probability(p, 'p')
    if p <= 0:
        return 0.0
    if p >= 1:
        return math.inf
    if p <= 0.5:
        t = _inverse_increasing_log(lambda u: gamma_p(shape, u), p)
    else:
        t = _inverse_decreasing_log(lambda u: gamma_q(shape, u), 1 - p)
    return t / rate


# F --------------------------------------------------------------------------

def _check_f(df1: Any, df2: Any) -> tuple[float, float]:
    return _assert_positive(df1, 'df1'), _assert_positive(df2, 'df2')


def f_pdf(x: float, df1: float, df2: float) -> float:
    df1, df2 = _check_f(df1, df2)
    x = _check_real(x, 'x')
    if x <= 0 or x == math.inf:
        return 0.0
    log_d1x = math.log(df1) + math.log(x)
    log_d2 = math.log(df2)
    top = max(log_d1x, log_d2)
    log_sum = top + math.log(math.exp(log_d1x - top) + math.exp(log_d2 - top))
    log_value = (
        0.5 * df1 * math.log(df1) + 0.5 * df2 * log_d2
        + (0.5 * df1 - 1) * math.log(x)
        - 0.5 * (df1 + df2) * log_sum
        - log_beta(df1 / 2, df2 / 2)
    )
    return math.exp(log_value)


def _f_split(x: float, df1: float, df2: float) -> tuple[float, float]:
    log_x = math.log(x)
    log_ratio = math.log(df2) - math.log(df1)
    top = max(log_x, log_ratio)
    log_sum = top + math.log(math.exp(log_x - top) + math.exp(log_ratio - top))
    return math.exp(log_x - log_sum), math.exp(log_ratio - log_sum)


def f_cdf(x: float, df1: float, df2: float) -> float:
    df1, df2 = _check_f(df1, df2)
    x = _check_real(x, 'x')
    if x <= 0:
        return 0.0
    if x == math.inf:
        return 1.0
    ratio, _ = _f_split(x, df1, df2)
    return beta_i(ratio, df1 / 2, df2 / 2)


def f_sf(x: float, df1: float, df2: float) -> float:
    df1, df2 = _check_f(df1, df2)
    x = _check_real(x, 'x')
    if x <= 0:
        return 1.0
    if x == math.inf:
        return 0.0
    _, ratio = _f_split(x, df1, df2)
    return beta_i(ratio, df2 / 2, df1 / 2)


def f_inv_cdf(p: float, df1: float, df2: float) -> float:
    df1, df2 = _check_f(df1, df2)
    p = _assert_probability(p, 'p')
    if p <= 0:
        return 0.0
    if p >= 1:
        return math.inf
    if p > 0.5:
        return 1 / f_inv_cdf(1 - p, df2, df1)
    return _inverse_increasing_log(lambda x: f_cdf(x, df1, df2), p)


# Negative binomial ----------------------------------------------------------

def _check_negative_binomial(r: Any, p: Any) -> tuple[float, float]:
    r = _assert_positive(r, 'r')
    p = _assert_probability(p, 'p')
    if not p > 0:
        raise StatisticsError('p must be greater than zero for the negative binomial distribution', 'EDOMAIN')
    return r, p


def negative_binomial_pmf(k: float, r: float, p: float) -> float:
    r, p = _check_negative_binomial(r, p)
    k = _check_real(k, 'k')
    if not float(k).is_integer() or k < 0:
        return 0.0
    k = int(k)
    if p == 1:
        return 1.0 if k == 0 else 0.0
    if r == 1:
        return p * math.exp(k * math.log1p(-p))
    if float(r).is_integer() and k <= 1000 and k + r <= 10000:
        return n_cr(k + int(r) - 1, k) * (p ** int(r)) * ((1 - p) ** k)
    log_probability = log_gamma(k + r) - log_gamma(r) - log_factorial(k) + r * math.log(p) + k * math.log1p(-p)
    return math.exp(log_probability)


def negative_binomial_cdf(k: float, r: float, p: float) -> float:
    r, p = _check_negative_binomial(r, p)
    k = _check_real(k, 'k')
    if k < 0:
        return 0.0
    if k == math.inf:
        return 1.0
    if p == 1:
        return 1.0
    return beta_i(p, r, math.floor(k) + 1)


def negative_binomial_sf(k: float, r: float, p: float) -> float:
    r, p = _check_negative_binomial(r, p)
    k = _check_real(k, 'k')
    if k < 0:
        return 1.0
    if k == math.inf:
        return 0.0
    if p == 1:
        return 0.0
    return beta_i(1 - p, math.floor(k) + 1, r)


def negative_binomial_inv_cdf(prob: float, r: float, p: float) -> float:
    r, p = _check_negative_binomial(r, p)
    prob = _assert_probability(prob, 'prob')
    if p == 1:
        return 0
    if prob <= 0:
        return 0
    if prob >= 1:
        return math.inf
    hi = max(1, int(math.ceil(r * (1 - p) / p)))
    while negative_binomial_cdf(hi, r, p) < prob:
        hi = hi * 2 + 1
        if hi > 1e15:
            return math.inf
    lo = 0
    while lo < hi:
        mid = (lo + hi) // 2
        if negative_binomial_cdf(mid, r, p) >= prob:
            hi = mid
        else:
            lo = mid + 1
    return lo


# ---------------------------------------------------------------------------
# Distribution registry and sampling
# ---------------------------------------------------------------------------

def _dist(name: str, kind: str, params: tuple[str, ...], **methods: Any) -> SimpleNamespace:
    return SimpleNamespace(name=name, kind=kind, param_names=params, **methods)


DISTRIBUTIONS: dict[str, SimpleNamespace] = {
    'normal': _dist(
        'normal', 'continuous', ('mu', 'sigma'),
        pdf=normal_pdf, cdf=normal_cdf, sf=normal_sf, inv_cdf=normal_inv_cdf,
        mean=lambda mu=0.0, sigma=1.0: (_check_mu_sigma(mu, sigma), mu)[1],
        variance=lambda mu=0.0, sigma=1.0: (_check_mu_sigma(mu, sigma), sigma * sigma)[1],
        sd=lambda mu=0.0, sigma=1.0: (_check_mu_sigma(mu, sigma), sigma)[1],
        mode=lambda mu=0.0, sigma=1.0: (_check_mu_sigma(mu, sigma), mu)[1],
        median=lambda mu=0.0, sigma=1.0: (_check_mu_sigma(mu, sigma), mu)[1],
        skewness=lambda mu=0.0, sigma=1.0: (_check_mu_sigma(mu, sigma), 0.0)[1],
        kurtosis=lambda mu=0.0, sigma=1.0: (_check_mu_sigma(mu, sigma), 0.0)[1],
        support=lambda mu=0.0, sigma=1.0: (_check_mu_sigma(mu, sigma), (-math.inf, math.inf))[1],
    ),
    'binomial': _dist(
        'binomial', 'discrete', ('n', 'p'),
        pmf=binomial_pmf, pdf=binomial_pmf, cdf=binomial_cdf, sf=binomial_sf, inv_cdf=binomial_inv_cdf,
        mean=lambda n, p: (_check_binomial(n, p), n * p)[1],
        variance=lambda n, p: (_check_binomial(n, p), n * p * (1 - p))[1],
        sd=lambda n, p: (_check_binomial(n, p), math.sqrt(n * p * (1 - p)))[1],
        mode=lambda n, p: (_check_binomial(n, p), 0 if p == 0 else (n if p == 1 else min(n, math.floor((n + 1) * p))))[1],
        skewness=lambda n, p: (
            _check_binomial(n, p),
            math.nan if n * p * (1 - p) == 0 else (1 - 2 * p) / math.sqrt(n * p * (1 - p)),
        )[1],
        kurtosis=lambda n, p: (
            _check_binomial(n, p),
            math.nan if n * p * (1 - p) == 0 else (1 - 6 * p * (1 - p)) / (n * p * (1 - p)),
        )[1],
        support=lambda n, p: (_check_binomial(n, p), (0, n))[1],
    ),
    'poisson': _dist(
        'poisson', 'discrete', ('lambda',),
        pmf=poisson_pmf, pdf=poisson_pmf, cdf=poisson_cdf, sf=poisson_sf, inv_cdf=poisson_inv_cdf,
        mean=lambda lam: (_check_poisson(lam), lam)[1],
        variance=lambda lam: (_check_poisson(lam), lam)[1],
        sd=lambda lam: (_check_poisson(lam), math.sqrt(lam))[1],
        mode=lambda lam: (_check_poisson(lam), math.floor(lam))[1],
        skewness=lambda lam: (_check_poisson(lam), 1 / math.sqrt(lam) if lam > 0 else math.nan)[1],
        kurtosis=lambda lam: (_check_poisson(lam), 1 / lam if lam > 0 else math.nan)[1],
        support=lambda lam: (_check_poisson(lam), (0, math.inf))[1],
    ),
    'geometric': _dist(
        'geometric', 'discrete', ('p',),
        pmf=geometric_pmf, pdf=geometric_pmf, cdf=geometric_cdf, sf=geometric_sf, inv_cdf=geometric_inv_cdf,
        mean=lambda p: (_check_geometric(p), 1 / p)[1],
        variance=lambda p: (_check_geometric(p), (1 - p) / (p * p))[1],
        sd=lambda p: (_check_geometric(p), math.sqrt(1 - p) / p)[1],
        mode=lambda p: (_check_geometric(p), 1)[1],
        median=lambda p: (_check_geometric(p), 1 if p == 1 else math.ceil(-math.log(2) / math.log1p(-p)))[1],
        skewness=lambda p: (_check_geometric(p), math.nan if p == 1 else (2 - p) / math.sqrt(1 - p))[1],
        kurtosis=lambda p: (_check_geometric(p), math.nan if p == 1 else 6 + (p * p) / (1 - p))[1],
        support=lambda p: (_check_geometric(p), (1, math.inf))[1],
    ),
    'hypergeometric': _dist(
        'hypergeometric', 'discrete', ('N', 'K', 'n'),
        pmf=hypergeometric_pmf, pdf=hypergeometric_pmf, cdf=hypergeometric_cdf,
        sf=hypergeometric_sf, inv_cdf=hypergeometric_inv_cdf,
        mean=lambda N, K, n: (_check_hypergeometric(N, K, n), n * K / N)[1],
        variance=lambda N, K, n: (
            _check_hypergeometric(N, K, n),
            0.0 if N == 1 else n * (K / N) * (1 - K / N) * (N - n) / (N - 1),
        )[1],
        sd=lambda N, K, n: (
            _check_hypergeometric(N, K, n),
            0.0 if N == 1 else math.sqrt(n * (K / N) * (1 - K / N) * (N - n) / (N - 1)),
        )[1],
        support=lambda N, K, n: (_check_hypergeometric(N, K, n), _hyper_support(N, K, n))[1],
        mode=lambda N, K, n: (
            _check_hypergeometric(N, K, n),
            max(_hyper_support(N, K, n)[0], min(_hyper_support(N, K, n)[1], math.floor((n + 1) * (K + 1) / (N + 2)))),
        )[1],
        skewness=lambda N, K, n: (
            _check_hypergeometric(N, K, n),
            math.nan if N <= 2 or n == 0 or K == 0 or K == N or n == N
            else (N - 2 * K) * math.sqrt(N - 1) * (N - 2 * n) / (math.sqrt(n * K * (N - K) * (N - n)) * (N - 2)),
        )[1],
        kurtosis=lambda N, K, n: (
            _check_hypergeometric(N, K, n),
            _hyper_kurtosis(N, K, n),
        )[1],
    ),
    'chiSquare': _dist(
        'chiSquare', 'continuous', ('df',),
        pdf=chi_square_pdf, cdf=chi_square_cdf, sf=chi_square_sf, inv_cdf=chi_square_inv_cdf,
        mean=lambda df: (_assert_positive(df, 'df'), df)[1],
        variance=lambda df: (_assert_positive(df, 'df'), 2 * df)[1],
        sd=lambda df: (_assert_positive(df, 'df'), math.sqrt(2 * df))[1],
        mode=lambda df: (_assert_positive(df, 'df'), max(df - 2, 0))[1],
        skewness=lambda df: (_assert_positive(df, 'df'), math.sqrt(8 / df))[1],
        kurtosis=lambda df: (_assert_positive(df, 'df'), 12 / df)[1],
        support=lambda df: (_assert_positive(df, 'df'), (0, math.inf))[1],
    ),
    'studentT': _dist(
        'studentT', 'continuous', ('df',),
        pdf=student_t_pdf, cdf=student_t_cdf, sf=student_t_sf, inv_cdf=student_t_inv_cdf,
        mean=lambda df: (_assert_positive(df, 'df'), 0.0 if df > 1 else math.nan)[1],
        variance=lambda df: (
            _assert_positive(df, 'df'),
            df / (df - 2) if df > 2 else (math.inf if df == 2 else math.nan),
        )[1],
        sd=lambda df: (
            _assert_positive(df, 'df'),
            math.sqrt(df / (df - 2)) if df > 2 else (math.inf if df == 2 else math.nan),
        )[1],
        mode=lambda df: (_assert_positive(df, 'df'), 0.0)[1],
        median=lambda df: (_assert_positive(df, 'df'), 0.0)[1],
        skewness=lambda df: (_assert_positive(df, 'df'), 0.0 if df > 3 else math.nan)[1],
        kurtosis=lambda df: (_assert_positive(df, 'df'), 6 / (df - 4) if df > 4 else math.nan)[1],
        support=lambda df: (_assert_positive(df, 'df'), (-math.inf, math.inf))[1],
    ),
    'exponential': _dist(
        'exponential', 'continuous', ('rate',),
        pdf=exponential_pdf, cdf=exponential_cdf, sf=exponential_sf, inv_cdf=exponential_inv_cdf,
        mean=lambda rate: (_assert_positive(rate, 'rate'), 1 / rate)[1],
        variance=lambda rate: (_assert_positive(rate, 'rate'), 1 / (rate * rate))[1],
        sd=lambda rate: (_assert_positive(rate, 'rate'), 1 / rate)[1],
        mode=lambda rate: (_assert_positive(rate, 'rate'), 0.0)[1],
        median=lambda rate: (_assert_positive(rate, 'rate'), math.log(2) / rate)[1],
        skewness=lambda rate: (_assert_positive(rate, 'rate'), 2.0)[1],
        kurtosis=lambda rate: (_assert_positive(rate, 'rate'), 6.0)[1],
        support=lambda rate: (_assert_positive(rate, 'rate'), (0, math.inf))[1],
    ),
    'uniform': _dist(
        'uniform', 'continuous', ('a', 'b'),
        pdf=uniform_pdf, cdf=uniform_cdf, sf=uniform_sf, inv_cdf=uniform_inv_cdf,
        mean=lambda a=0.0, b=1.0: (_check_uniform(a, b), (a + b) / 2)[1],
        variance=lambda a=0.0, b=1.0: (_check_uniform(a, b), (b - a) ** 2 / 12)[1],
        sd=lambda a=0.0, b=1.0: (_check_uniform(a, b), (b - a) / math.sqrt(12))[1],
        mode=lambda a=0.0, b=1.0: (_check_uniform(a, b), (a + b) / 2)[1],
        median=lambda a=0.0, b=1.0: (_check_uniform(a, b), (a + b) / 2)[1],
        skewness=lambda a=0.0, b=1.0: (_check_uniform(a, b), 0.0)[1],
        kurtosis=lambda a=0.0, b=1.0: (_check_uniform(a, b), -6 / 5)[1],
        support=lambda a=0.0, b=1.0: (_check_uniform(a, b), (a, b))[1],
    ),
    'logNormal': _dist(
        'logNormal', 'continuous', ('mu', 'sigma'),
        pdf=log_normal_pdf, cdf=log_normal_cdf, sf=log_normal_sf, inv_cdf=log_normal_inv_cdf,
        mean=lambda mu, sigma: (_check_log_normal(mu, sigma), math.exp(mu + sigma * sigma / 2))[1],
        variance=lambda mu, sigma: (
            _check_log_normal(mu, sigma),
            math.expm1(sigma * sigma) * math.exp(2 * mu + sigma * sigma),
        )[1],
        sd=lambda mu, sigma: (
            _check_log_normal(mu, sigma),
            math.sqrt(math.expm1(sigma * sigma)) * math.exp(mu + sigma * sigma / 2),
        )[1],
        mode=lambda mu, sigma: (_check_log_normal(mu, sigma), math.exp(mu - sigma * sigma))[1],
        median=lambda mu, sigma: (_check_log_normal(mu, sigma), math.exp(mu))[1],
        skewness=lambda mu, sigma: (
            _check_log_normal(mu, sigma),
            (math.exp(sigma * sigma) + 2) * math.sqrt(math.expm1(sigma * sigma)),
        )[1],
        kurtosis=lambda mu, sigma: (
            _check_log_normal(mu, sigma),
            math.exp(4 * sigma * sigma) + 2 * math.exp(3 * sigma * sigma) + 3 * math.exp(2 * sigma * sigma) - 6,
        )[1],
        support=lambda mu, sigma: (_check_log_normal(mu, sigma), (0, math.inf))[1],
    ),
    'beta': _dist(
        'beta', 'continuous', ('a', 'b'),
        pdf=beta_pdf, cdf=beta_cdf, sf=beta_sf, inv_cdf=beta_inv_cdf,
        mean=lambda a, b: (_check_beta(a, b), a / (a + b))[1],
        variance=lambda a, b: (_check_beta(a, b), a * b / ((a + b) ** 2 * (a + b + 1)))[1],
        sd=lambda a, b: (_check_beta(a, b), math.sqrt(a * b / ((a + b) ** 2 * (a + b + 1))))[1],
        mode=lambda a, b: (
            _check_beta(a, b),
            math.nan if (a <= 1 and b <= 1) else ((a - 1) / (a + b - 2) if (a > 1 and b > 1) else (0.0 if a <= 1 else 1.0)),
        )[1],
        skewness=lambda a, b: (
            _check_beta(a, b),
            2 * (b - a) * math.sqrt(a + b + 1) / ((a + b + 2) * math.sqrt(a * b)),
        )[1],
        kurtosis=lambda a, b: (
            _check_beta(a, b),
            6 * ((a - b) ** 2 * (a + b + 1) - a * b * (a + b + 2)) / (a * b * (a + b + 2) * (a + b + 3)),
        )[1],
        support=lambda a, b: (_check_beta(a, b), (0, 1))[1],
    ),
    'gamma': _dist(
        'gamma', 'continuous', ('shape', 'rate'),
        pdf=gamma_pdf, cdf=gamma_cdf, sf=gamma_sf, inv_cdf=gamma_inv_cdf,
        mean=lambda shape, rate: (_check_gamma_params(shape, rate), shape / rate)[1],
        variance=lambda shape, rate: (_check_gamma_params(shape, rate), shape / (rate * rate))[1],
        sd=lambda shape, rate: (_check_gamma_params(shape, rate), math.sqrt(shape) / rate)[1],
        mode=lambda shape, rate: (_check_gamma_params(shape, rate), (shape - 1) / rate if shape >= 1 else 0.0)[1],
        skewness=lambda shape, rate: (_check_gamma_params(shape, rate), 2 / math.sqrt(shape))[1],
        kurtosis=lambda shape, rate: (_check_gamma_params(shape, rate), 6 / shape)[1],
        support=lambda shape, rate: (_check_gamma_params(shape, rate), (0, math.inf))[1],
    ),
    'f': _dist(
        'f', 'continuous', ('df1', 'df2'),
        pdf=f_pdf, cdf=f_cdf, sf=f_sf, inv_cdf=f_inv_cdf,
        mean=lambda df1, df2: (_check_f(df1, df2), df2 / (df2 - 2) if df2 > 2 else math.inf)[1],
        variance=lambda df1, df2: (
            _check_f(df1, df2),
            (2 * df2 * df2 * (df1 + df2 - 2)) / (df1 * (df2 - 2) ** 2 * (df2 - 4)) if df2 > 4 else (math.inf if df2 > 2 else math.nan),
        )[1],
        sd=lambda df1, df2: (
            _check_f(df1, df2),
            math.sqrt((2 * df2 * df2 * (df1 + df2 - 2)) / (df1 * (df2 - 2) ** 2 * (df2 - 4))) if df2 > 4 else (math.inf if df2 > 2 else math.nan),
        )[1],
        mode=lambda df1, df2: (_check_f(df1, df2), ((df1 - 2) / df1) * (df2 / (df2 + 2)) if df1 > 2 else 0.0)[1],
        skewness=lambda df1, df2: (
            _check_f(df1, df2),
            math.nan if df2 <= 6 else (2 * df1 + df2 - 2) * math.sqrt(8 * (df2 - 4)) / ((df2 - 6) * math.sqrt(df1 * (df1 + df2 - 2))),
        )[1],
        kurtosis=lambda df1, df2: (
            _check_f(df1, df2),
            math.nan if df2 <= 8 else 12 * (df1 * (5 * df2 - 22) * (df1 + df2 - 2) + (df2 - 4) * (df2 - 2) ** 2) / (df1 * (df2 - 6) * (df2 - 8) * (df1 + df2 - 2)),
        )[1],
        support=lambda df1, df2: (_check_f(df1, df2), (0, math.inf))[1],
    ),
    'negativeBinomial': _dist(
        'negativeBinomial', 'discrete', ('r', 'p'),
        pmf=negative_binomial_pmf, pdf=negative_binomial_pmf, cdf=negative_binomial_cdf,
        sf=negative_binomial_sf, inv_cdf=negative_binomial_inv_cdf,
        mean=lambda r, p: (_check_negative_binomial(r, p), r * (1 - p) / p)[1],
        variance=lambda r, p: (_check_negative_binomial(r, p), r * (1 - p) / (p * p))[1],
        sd=lambda r, p: (_check_negative_binomial(r, p), math.sqrt(r * (1 - p)) / p)[1],
        mode=lambda r, p: (_check_negative_binomial(r, p), 0 if p == 1 else (math.floor((r - 1) * (1 - p) / p) if r > 1 else 0))[1],
        skewness=lambda r, p: (_check_negative_binomial(r, p), math.nan if p == 1 else (2 - p) / math.sqrt(r * (1 - p)))[1],
        kurtosis=lambda r, p: (_check_negative_binomial(r, p), math.nan if p == 1 else 6 / r + (p * p) / (r * (1 - p)))[1],
        support=lambda r, p: (_check_negative_binomial(r, p), (0, math.inf))[1],
    ),
}


def _check_mu_sigma(mu: Any, sigma: Any) -> tuple[float, float]:
    return _assert_finite(mu, 'mu'), _assert_positive(sigma, 'sigma')


def _hyper_kurtosis(N: int, K: int, n: int) -> float:
    p = K / N
    r = p * (1 - p)
    if r == 0 or n == 0 or n == N or N <= 3:
        return math.nan
    c = N ** 3 - 5 * N * N * n - N * N + 5 * N * n * n + 6 * N * n - 6 * n * n
    numerator = -6 * c * r + (N - 1) * (N * N - 6 * N * n + N + 6 * n * n)
    denominator = n * r * (N - n) * (N - 2) * (N - 3)
    return numerator / denominator


_DISTRIBUTION_ALIASES = {
    'normal': 'normal', 'gaussian': 'normal', 'norm': 'normal',
    'binomial': 'binomial', 'binom': 'binomial',
    'poisson': 'poisson', 'pois': 'poisson',
    'geometric': 'geometric', 'geom': 'geometric',
    'hypergeometric': 'hypergeometric', 'hypergeom': 'hypergeometric',
    'chisquare': 'chiSquare', 'chi2': 'chiSquare', 'chi': 'chiSquare',
    'studentt': 'studentT', 'student': 'studentT', 't': 'studentT',
    'exponential': 'exponential', 'exp': 'exponential',
    'uniform': 'uniform',
    'lognormal': 'logNormal',
    'beta': 'beta', 'gamma': 'gamma', 'f': 'f', 'fisher': 'f',
    'negativebinomial': 'negativeBinomial', 'negbin': 'negativeBinomial', 'nb': 'negativeBinomial',
}


def get_distribution(name: str) -> SimpleNamespace:
    key = str(name or '').lower().replace(' ', '').replace('_', '').replace('-', '')
    canonical = _DISTRIBUTION_ALIASES.get(key)
    if canonical is None:
        raise StatisticsError(f'unknown distribution "{name}"', 'EINVAL')
    return DISTRIBUTIONS[canonical]


def distribution_pdf(name: str, x: float, *params: float) -> float:
    dist = get_distribution(name)
    fn = getattr(dist, 'pdf', None) or getattr(dist, 'pmf')
    return fn(x, *params)


def distribution_pmf(name: str, k: float, *params: float) -> float:
    dist = get_distribution(name)
    fn = getattr(dist, 'pmf', None)
    if fn is None:
        raise StatisticsError(f'distribution "{name}" is continuous and has no PMF', 'EINVAL')
    return fn(k, *params)


def distribution_cdf(name: str, x: float, *params: float) -> float:
    return get_distribution(name).cdf(x, *params)


def distribution_sf(name: str, x: float, *params: float) -> float:
    return get_distribution(name).sf(x, *params)


def distribution_inv_cdf(name: str, p: float, *params: float) -> float:
    return get_distribution(name).inv_cdf(p, *params)


def sample_distribution(
    dist: Any, params: Sequence[float] | float = (), size: int = 1, rng: Callable[[], float] | None = None
) -> list[float]:
    """Draw `size` variates by inverse-transform sampling."""
    target = get_distribution(dist) if isinstance(dist, str) else dist
    if target is None or not hasattr(target, 'inv_cdf'):
        raise StatisticsError('sample_distribution requires a distribution with an inv_cdf method', 'EINVAL')
    size = _assert_non_negative_integer(size, 'size')
    generator = rng if rng is not None else random.random
    if not callable(generator):
        raise StatisticsError('rng must be a function returning numbers in [0, 1)', 'EINVAL')
    values = list(params) if isinstance(params, (list, tuple)) else [params]
    out: list[float] = []
    for _ in range(size):
        u = generator()
        if u == 1:
            u = 1 - 2.220446049250313e-16
        if not (isinstance(u, (int, float)) and 0 <= u < 1):
            raise StatisticsError('rng must return numbers in [0, 1)', 'EINVAL')
        out.append(target.inv_cdf(u, *values))
    return out


# ---------------------------------------------------------------------------
# Calculator-style function registry
# ---------------------------------------------------------------------------

STAT_FUNCTIONS: dict[str, Callable[..., Any]] = {
    # Descriptive statistics
    'sum': total, 'sumsq': sum_squares, 'count': count, 'min': minimum, 'max': maximum,
    'range': data_range, 'mean': mean, 'average': mean, 'avg': mean, 'weightedmean': weighted_mean,
    'geomean': geometric_mean, 'geometricmean': geometric_mean,
    'harmean': harmonic_mean, 'harmonicmean': harmonic_mean, 'rms': rms,
    'trimmean': trimmed_mean, 'trimmedmean': trimmed_mean, 'median': median, 'mode': mode,
    'quantile': quantile, 'percentile': percentile, 'quartiles': quartiles,
    'iqr': lambda values: quartiles(values)['iqr'],
    'mad': median_absolute_deviation, 'meandev': mean_absolute_deviation,
    'variance': variance, 'var': variance, 'vars': variance_sample, 'varp': variance_population,
    'variancep': variance_population, 'stdev': std_sample, 'std': std_sample, 'stds': std_sample,
    'stdevp': std_population, 'stdp': std_population, 'stderr': standard_error,
    'skewness': skewness, 'kurtosis': kurtosis, 'cv': coefficient_of_variation,
    'zscores': z_scores, 'freqtable': frequency_table, 'frequencytable': frequency_table,
    'describe': describe,
    # Combinatorics
    'factorial': factorial, 'ncr': n_cr, 'comb': n_cr, 'npr': n_pr, 'perm': n_pr,
    # Regression
    'covariance': covariance, 'correlation': correlation, 'spearman': rank_correlation,
    'linreg': linear_regression, 'linearreg': linear_regression, 'linearregression': linear_regression,
    'quadreg': quadratic_regression, 'quadraticreg': quadratic_regression,
    'expreg': exponential_regression, 'exponentialreg': exponential_regression,
    'lnreg': logarithmic_regression, 'logreg': logarithmic_regression,
    'powreg': power_regression, 'powerreg': power_regression, 'regress': regress,
    # Distributions
    'normalpdf': normal_pdf, 'normalcdf': normal_cdf, 'normalsf': normal_sf,
    'normalinv': normal_inv_cdf, 'normalinvcdf': normal_inv_cdf, 'invnorm': normal_inv_cdf,
    'binompdf': binomial_pmf, 'binompmf': binomial_pmf, 'binomialpdf': binomial_pmf,
    'binomialpmf': binomial_pmf, 'binomcdf': binomial_cdf, 'binomialcdf': binomial_cdf,
    'binomsf': binomial_sf, 'binomialsf': binomial_sf, 'binominv': binomial_inv_cdf,
    'binomialinv': binomial_inv_cdf, 'binominvcdf': binomial_inv_cdf, 'binomialinvcdf': binomial_inv_cdf,
    'poissonpdf': poisson_pmf, 'poissonpmf': poisson_pmf, 'poissoncdf': poisson_cdf,
    'poissonsf': poisson_sf, 'poissoninv': poisson_inv_cdf, 'poissoninvcdf': poisson_inv_cdf,
    'geompdf': geometric_pmf, 'geompmf': geometric_pmf, 'geometricpdf': geometric_pmf,
    'geometricpmf': geometric_pmf, 'geomcdf': geometric_cdf, 'geometriccdf': geometric_cdf,
    'geomsf': geometric_sf, 'geometricsf': geometric_sf, 'geominv': geometric_inv_cdf,
    'geometricinv': geometric_inv_cdf, 'geometricinvcdf': geometric_inv_cdf,
    'hypergeopdf': hypergeometric_pmf, 'hypergeopmf': hypergeometric_pmf,
    'hypergeometricpdf': hypergeometric_pmf, 'hypergeometricpmf': hypergeometric_pmf,
    'hypergeocdf': hypergeometric_cdf, 'hypergeometriccdf': hypergeometric_cdf,
    'hypergeosf': hypergeometric_sf, 'hypergeometricsf': hypergeometric_sf,
    'hypergeoinv': hypergeometric_inv_cdf, 'hypergeometricinv': hypergeometric_inv_cdf,
    'hypergeometricinvcdf': hypergeometric_inv_cdf,
    'chi2pdf': chi_square_pdf, 'chisquarepdf': chi_square_pdf,
    'chi2cdf': chi_square_cdf, 'chisquarecdf': chi_square_cdf,
    'chi2sf': chi_square_sf, 'chisquaresf': chi_square_sf,
    'chi2inv': chi_square_inv_cdf, 'chisquareinv': chi_square_inv_cdf,
    'chi2invcdf': chi_square_inv_cdf, 'chisquareinvcdf': chi_square_inv_cdf,
    'tpdf': student_t_pdf, 'studenttpdf': student_t_pdf,
    'tcdf': student_t_cdf, 'studenttcdf': student_t_cdf,
    'tsf': student_t_sf, 'studenttsf': student_t_sf,
    'tinv': student_t_inv_cdf, 'studenttinv': student_t_inv_cdf, 'studenttinvcdf': student_t_inv_cdf,
    'exppdf': exponential_pdf, 'exponentialpdf': exponential_pdf,
    'expcdf': exponential_cdf, 'exponentialcdf': exponential_cdf,
    'expsf': exponential_sf, 'exponentialsf': exponential_sf,
    'expinv': exponential_inv_cdf, 'exponentialinv': exponential_inv_cdf,
    'exponentialinvcdf': exponential_inv_cdf,
    'uniformpdf': uniform_pdf, 'uniformcdf': uniform_cdf, 'uniformsf': uniform_sf,
    'uniforminv': uniform_inv_cdf, 'uniforminvcdf': uniform_inv_cdf,
    'lognormalpdf': log_normal_pdf, 'lognormalcdf': log_normal_cdf, 'lognormalsf': log_normal_sf,
    'lognormalinv': log_normal_inv_cdf, 'lognormalinvcdf': log_normal_inv_cdf,
    'betapdf': beta_pdf, 'betacdf': beta_cdf, 'betasf': beta_sf, 'betainv': beta_inv_cdf,
    'betainvcdf': beta_inv_cdf,
    'gammapdf': gamma_pdf, 'gammacdf': gamma_cdf, 'gammasf': gamma_sf,
    'gammainv': gamma_inv_cdf, 'gammainvcdf': gamma_inv_cdf,
    'fpdf': f_pdf, 'fcdf': f_cdf, 'fsf': f_sf, 'finv': f_inv_cdf, 'finvcdf': f_inv_cdf,
    'negbinpdf': negative_binomial_pmf, 'negbinpmf': negative_binomial_pmf,
    'negativebinomialpdf': negative_binomial_pmf, 'negativebinomialpmf': negative_binomial_pmf,
    'negbincdf': negative_binomial_cdf, 'negativebinomialcdf': negative_binomial_cdf,
    'negbinsf': negative_binomial_sf, 'negativebinomialsf': negative_binomial_sf,
    'negbininv': negative_binomial_inv_cdf, 'negativebinomialinv': negative_binomial_inv_cdf,
    'negativebinomialinvcdf': negative_binomial_inv_cdf,
    # Generic accessors
    'pdf': distribution_pdf, 'pmf': distribution_pmf, 'cdf': distribution_cdf,
    'sf': distribution_sf, 'invcdf': distribution_inv_cdf,
}


def evaluate_statistics(name: str, args: Sequence[Any] = ()) -> Any:
    """Evaluate a named statistics function with positional arguments."""
    if isinstance(args, (str, bytes)) or not isinstance(args, Sequence):
        raise StatisticsError('arguments must be a sequence', 'EINVAL')
    key = str(name or '').lower().replace(' ', '').replace('_', '').replace('-', '')
    fn = STAT_FUNCTIONS.get(key)
    if fn is None:
        raise StatisticsError(f'unknown statistics function "{name}"', 'EINVAL')
    return fn(*args)
