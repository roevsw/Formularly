"""Unit tests for equation_editor.statistics_engine (shared reference fixtures)."""

from __future__ import annotations

import json
import math
import unittest
from pathlib import Path

from equation_editor import statistics_engine as S

FIXTURE_PATH = Path(__file__).with_name('statistics-fixtures.json')
FIXTURES = json.loads(FIXTURE_PATH.read_text(encoding='utf-8'))['cases']

FIXTURE_FUNCS = {
    'normal': (S.normal_pdf, S.normal_cdf, S.normal_sf, S.normal_inv_cdf),
    'binomial': (S.binomial_pmf, S.binomial_cdf, S.binomial_sf, S.binomial_inv_cdf),
    'poisson': (S.poisson_pmf, S.poisson_cdf, S.poisson_sf, S.poisson_inv_cdf),
    'geometric': (S.geometric_pmf, S.geometric_cdf, S.geometric_sf, S.geometric_inv_cdf),
    'hypergeometric': (S.hypergeometric_pmf, S.hypergeometric_cdf, S.hypergeometric_sf, S.hypergeometric_inv_cdf),
    'chi2': (S.chi_square_pdf, S.chi_square_cdf, S.chi_square_sf, S.chi_square_inv_cdf),
    't': (S.student_t_pdf, S.student_t_cdf, S.student_t_sf, S.student_t_inv_cdf),
    'exponential': (S.exponential_pdf, S.exponential_cdf, S.exponential_sf, S.exponential_inv_cdf),
    'uniform': (S.uniform_pdf, S.uniform_cdf, S.uniform_sf, S.uniform_inv_cdf),
    'lognormal': (S.log_normal_pdf, S.log_normal_cdf, S.log_normal_sf, S.log_normal_inv_cdf),
    'beta': (S.beta_pdf, S.beta_cdf, S.beta_sf, S.beta_inv_cdf),
    'gamma': (S.gamma_pdf, S.gamma_cdf, S.gamma_sf, S.gamma_inv_cdf),
    'f': (S.f_pdf, S.f_cdf, S.f_sf, S.f_inv_cdf),
    'nbinom': (S.negative_binomial_pmf, S.negative_binomial_cdf, S.negative_binomial_sf, S.negative_binomial_inv_cdf),
}


class StatisticsTestCase(unittest.TestCase):
    def assertClose(self, actual, expected, tol=1e-12, label=''):
        if actual is None or (isinstance(actual, float) and math.isnan(actual)):
            self.assertTrue(expected is None or (isinstance(expected, float) and math.isnan(expected)),
                            f'{label}: expected {expected}, got {actual}')
            return
        if expected is None:
            self.assertTrue(isinstance(actual, float) and math.isnan(actual),
                            f'{label}: expected NaN, got {actual}')
            return
        if expected == 0:
            self.assertLessEqual(abs(actual), tol, f'{label}: expected 0, got {actual}')
            return
        if math.isinf(expected):
            self.assertEqual(actual, expected, f'{label}: expected {expected}, got {actual}')
            return
        error = abs(actual - expected) / abs(expected)
        self.assertLessEqual(error, tol, f'{label}: expected {expected}, got {actual} (relative error {error:.2e})')

    def assertCloseAbs(self, actual, expected, tol=1e-12, label=''):
        self.assertLessEqual(abs(actual - expected), tol, f'{label}: expected {expected}, got {actual}')


class SpecialFunctionTests(StatisticsTestCase):
    def test_log_gamma_and_gamma(self):
        self.assertClose(S.log_gamma(0.5), 0.5723649429247001, 1e-13, 'lgamma(1/2)')
        self.assertClose(S.log_gamma(10), 12.801827480081469, 1e-13, 'lgamma(10)')
        self.assertClose(S.log_gamma(170), 701.437263808737, 1e-13, 'lgamma(170)')
        self.assertClose(S.log_gamma(-0.5), 1.2655121234846454, 1e-13, 'lgamma(-1/2)')
        self.assertEqual(S.log_gamma(0), math.inf)
        self.assertEqual(S.log_gamma(-3), math.inf)
        self.assertClose(S.gamma(0.5), math.sqrt(math.pi), 1e-14, 'gamma(1/2)')
        self.assertClose(S.gamma(0.1), 9.51350769866873, 1e-13, 'gamma(0.1)')
        self.assertEqual(S.gamma(5), 24)
        self.assertEqual(S.gamma(10), 362880)
        self.assertClose(S.gamma(-0.5), -3.544907701811032, 1e-13, 'gamma(-1/2)')
        self.assertEqual(S.gamma(172), math.inf)
        self.assertTrue(math.isnan(S.gamma(-2)))
        self.assertClose(S.log_beta(2, 5), math.log(1 / 30), 1e-13, 'logBeta')
        self.assertClose(S.beta(2, 5), 1 / 30, 1e-14, 'beta')

    def test_error_and_incomplete_functions(self):
        self.assertClose(S.erf(1), 0.8427007929497149, 1e-14, 'erf(1)')
        self.assertClose(S.erf(-2), -0.9953222650189527, 1e-14, 'erf(-2)')
        self.assertClose(S.erfc(3), 2.209049699858544e-5, 1e-12, 'erfc(3)')
        self.assertClose(S.erfc(10), 2.088487583762545e-45, 1e-11, 'erfc(10)')
        self.assertClose(S.erfc(20), 5.395865611607901e-176, 1e-10, 'erfc(20)')
        for x in (-4, -1, -0.3, 0, 0.2, 1.5, 5):
            self.assertCloseAbs(S.erf(x) + S.erfc(x), 1, 1e-14, f'erf+erfc at {x}')
        self.assertClose(S.erf_inv(0.5), 0.4769362762044699, 1e-12, 'erfInv(0.5)')
        self.assertClose(S.erf(S.erf_inv(0.7)), 0.7, 1e-14, 'erfInv roundtrip')
        self.assertEqual(S.erf_inv(1), math.inf)
        with self.assertRaises(S.StatisticsError):
            S.erf_inv(1.1)
        self.assertClose(S.gamma_p(1, 1), 1 - math.exp(-1), 1e-14, 'P(1,1)')
        self.assertClose(S.gamma_p(5, 5), 0.5595067149347879, 1e-12, 'P(5,5)')
        self.assertClose(S.gamma_q(2, 2), 0.40600584970983794, 1e-12, 'Q(2,2)')
        self.assertClose(S.gamma_p(0.5, 1), S.erf(1), 1e-14, 'P(1/2,1)')
        for a, x in ((0.5, 0.1), (2, 5), (10, 10), (50, 50), (3, 40)):
            self.assertCloseAbs(S.gamma_p(a, x) + S.gamma_q(a, x), 1, 1e-12, f'P+Q ({a},{x})')
        self.assertEqual(S.gamma_p(1, 0), 0)
        self.assertEqual(S.gamma_q(1, 0), 1)
        with self.assertRaises(S.StatisticsError):
            S.gamma_p(0, 1)
        self.assertClose(S.beta_i(0.3, 2, 5), 0.579825, 1e-13, 'I_0.3(2,5)')
        self.assertEqual(S.beta_i(0.5, 0.5, 0.5), 0.5)
        self.assertEqual(S.beta_i(0.5, 5, 5), 0.5)
        self.assertClose(S.beta_i(0.25, 0.5, 0.5), 1 / 3, 1e-13, 'I_0.25(1/2,1/2)')
        for x, a, b in ((0.2, 2, 5), (0.7, 0.5, 3), (0.4, 10, 20)):
            self.assertCloseAbs(S.beta_i(x, a, b) + S.beta_i(1 - x, b, a), 1, 1e-12, 'beta symmetry')

    def test_standard_normal(self):
        self.assertClose(S.standard_normal_pdf(0), 1 / math.sqrt(2 * math.pi), 1e-15, 'phi(0)')
        self.assertEqual(S.standard_normal_cdf(0), 0.5)
        self.assertClose(S.standard_normal_cdf(1.96), 0.9750021048517795, 1e-13, 'Phi(1.96)')
        self.assertClose(S.standard_normal_sf(3), 0.0013498980316300933, 1e-13, '1-Phi(3)')
        self.assertClose(S.standard_normal_inv_cdf(0.975), 1.959963984540054, 1e-12, 'probit(0.975)')
        reference = [
            (1e-300, -37.0470962993612),
            (1e-100, -21.27345356096532),
            (1e-20, -9.262340089798405),
            (1e-12, -7.034483825301132),
            (1e-6, -4.753424308822899),
            (0.001, -3.090232306167813),
            (0.999, 3.090232306167813),
            (1 - 1e-12, 7.0344869100478356),
            (1 - 1e-15, 7.941444487415977),
        ]
        for p, z in reference:
            self.assertClose(S.standard_normal_inv_cdf(p), z, 1e-11, f'probit({p})')
        for p in (1e-10, 0.01, 0.25, 0.5, 0.8, 0.99, 1 - 1e-10):
            self.assertCloseAbs(S.standard_normal_cdf(S.standard_normal_inv_cdf(p)), p, 1e-14, f'roundtrip {p}')
        self.assertEqual(S.standard_normal_inv_cdf(0), -math.inf)
        self.assertEqual(S.standard_normal_inv_cdf(1), math.inf)
        with self.assertRaises(S.StatisticsError):
            S.standard_normal_inv_cdf(1.1)


class DescriptiveTests(StatisticsTestCase):
    SAMPLE = [2, 4, 4, 4, 5, 5, 7, 9]

    def test_known_sample(self):
        a = self.SAMPLE
        self.assertEqual(S.total(a), 40)
        self.assertEqual(S.sum_squares(a), 232)
        self.assertEqual(S.count(a), 8)
        self.assertEqual(S.mean(a), 5)
        self.assertEqual(S.median(a), 4.5)
        self.assertEqual(S.mode(a), [4])
        self.assertEqual(S.minimum(a), 2)
        self.assertEqual(S.maximum(a), 9)
        self.assertEqual(S.data_range(a), 7)
        self.assertClose(S.variance_sample(a), 32 / 7, 1e-15, 'sample variance')
        self.assertEqual(S.variance_population(a), 4)
        self.assertClose(S.variance(a), 32 / 7, 1e-15, 'default variance is sample')
        self.assertEqual(S.variance(a, sample=False), 4)
        self.assertClose(S.std_sample(a), 2.138089935299395, 1e-15, 'sample std')
        self.assertEqual(S.std_population(a), 2)
        self.assertClose(S.standard_error(a), 2.138089935299395 / math.sqrt(8), 1e-15, 'standard error')
        self.assertClose(S.mean_absolute_deviation(a), 1.5, 1e-15, 'mean absolute deviation')
        self.assertClose(S.median_absolute_deviation(a), 0.5, 1e-15, 'median absolute deviation')
        self.assertClose(S.median_absolute_deviation(a, scaled=True), 0.5 * 1.4826, 1e-15, 'scaled MAD')
        self.assertClose(S.skewness(a), 0.65625, 1e-14, 'moment skewness')
        self.assertClose(S.skewness(a, sample=True), 0.8184875533567996, 1e-13, 'sample skewness')
        self.assertClose(S.kurtosis(a), -0.21875, 1e-14, 'moment kurtosis')
        self.assertClose(S.kurtosis(a, sample=True), 0.940625, 1e-13, 'sample kurtosis')
        self.assertClose(S.coefficient_of_variation(a), 2.138089935299395 / 5, 1e-15, 'CV')
        z = S.z_scores(a)
        self.assertCloseAbs(sum(z), 0, 1e-12, 'z-scores sum to zero')
        self.assertEqual(S.z_scores([1, 2, 3]), [-1.0, 0.0, 1.0])
        summary = S.describe(a)
        self.assertEqual(summary['n'], 8)
        self.assertEqual(summary['q1'], 4)
        self.assertEqual(summary['q3'], 5.5)
        self.assertEqual(summary['iqr'], 1.5)

    def test_quantiles_and_secondary_means(self):
        a = self.SAMPLE
        self.assertEqual(S.quantile(a, 0), 2)
        self.assertEqual(S.quantile(a, 1), 9)
        self.assertEqual(S.quantile(a, 0.25), 4)
        self.assertEqual(S.quantile(a, 0.5), 4.5)
        self.assertEqual(S.quantile(a, 0.75), 5.5)
        self.assertClose(S.quantile(a, 0.1), 3.4, 1e-14, 'q0.1')
        self.assertClose(S.quantile(a, 0.9), 7.6, 1e-14, 'q0.9')
        ten = list(range(1, 11))
        self.assertClose(S.quantile(ten, 0.1), 1.9, 1e-14, 'ten q0.1')
        self.assertClose(S.quantile(ten, 0.25), 3.25, 1e-14, 'ten q0.25')
        self.assertClose(S.quantile(ten, 0.75), 7.75, 1e-14, 'ten q0.75')
        self.assertClose(S.quantile(ten, 0.9), 9.1, 1e-14, 'ten q0.9')
        self.assertEqual(S.percentile(ten, 25), S.quantile(ten, 0.25))
        self.assertEqual(S.percentile(ten, 50), S.median(ten))
        self.assertEqual(S.quartiles(a), {'q1': 4.0, 'q2': 4.5, 'q3': 5.5, 'iqr': 1.5})
        self.assertEqual(
            S.five_number_summary(a),
            {'min': 2.0, 'q1': 4.0, 'median': 4.5, 'q3': 5.5, 'max': 9.0, 'iqr': 1.5, 'n': 8},
        )
        self.assertClose(S.weighted_mean([1, 2, 3], [1, 1, 2]), 2.25, 1e-15, 'weighted mean')
        self.assertClose(S.geometric_mean([1, 4, 16]), 4, 1e-14, 'geometric mean')
        self.assertClose(S.harmonic_mean([1, 2, 4]), 12 / 7, 1e-15, 'harmonic mean')
        self.assertClose(S.rms([3, 4]), math.sqrt(12.5), 1e-15, 'RMS')
        self.assertClose(S.trimmed_mean(ten, 0.2), 5.5, 1e-15, 'trimmed mean')
        self.assertEqual(S.mode([1, 1, 2, 2, 3]), [1.0, 2.0])
        self.assertEqual(S.mode([3, 1, 2]), [1.0, 2.0, 3.0])
        table = S.frequency_table([1, 2, 2, 3])
        self.assertEqual([row['count'] for row in table], [1, 2, 1])
        self.assertEqual([row['relative_frequency'] for row in table], [0.25, 0.5, 0.25])
        self.assertEqual([row['cumulative_count'] for row in table], [1, 3, 4])
        self.assertEqual(S.rank_values([10, 20, 20, 30]), [1.0, 2.5, 2.5, 4.0])
        self.assertEqual(S.sum_products([1, 2, 3], [4, 5, 6]), 32)

    def test_validation(self):
        with self.assertRaises(S.StatisticsError):
            S.mean([])
        with self.assertRaises(S.StatisticsError):
            S.mean([1, float('nan')])
        with self.assertRaises(S.StatisticsError):
            S.mean(['2'])
        with self.assertRaises(S.StatisticsError):
            S.variance_sample([1])
        with self.assertRaises(S.StatisticsError):
            S.quantile([1, 2], 1.5)
        with self.assertRaises(S.StatisticsError):
            S.percentile([1, 2], 101)
        with self.assertRaises(S.StatisticsError):
            S.weighted_mean([1, 2], [1, -1])
        with self.assertRaises(S.StatisticsError):
            S.geometric_mean([1, 0])
        with self.assertRaises(S.StatisticsError):
            S.trimmed_mean(self.SAMPLE, 0.5)
        with self.assertRaises(S.StatisticsError):
            S.z_scores([4, 4, 4])
        with self.assertRaises(S.StatisticsError):
            S.skewness([1, 2], sample=True)
        self.assertTrue(math.isnan(S.kurtosis([2, 2, 2])))


class RegressionTests(StatisticsTestCase):
    XS = [1, 2, 3, 4, 5, 6, 7, 8]
    YS_LINEAR = [2.1, 3.9, 6.2, 8.1, 9.8, 12.1, 13.9, 16.2]

    def test_linear_regression(self):
        exact = S.linear_regression([1, 2, 3, 4], [5, 7, 9, 11])
        self.assertEqual(exact['slope'], 2)
        self.assertEqual(exact['intercept'], 3)
        self.assertEqual(exact['r'], 1)
        self.assertEqual(exact['r2'], 1)
        self.assertEqual(exact['sse'], 0)
        self.assertEqual(exact['equation'], 'y = 2x + 3')
        self.assertEqual(exact['predict'](10), 23)
        self.assertEqual(exact['coefficients'], [3.0, 2.0])
        negative = S.linear_regression([1, 2, 3], [3, 2, 1])
        self.assertEqual(negative['equation'], 'y = -x + 4')
        self.assertEqual(negative['r'], -1)
        fit = S.linear_regression(self.XS, self.YS_LINEAR)
        self.assertClose(fit['slope'], 2.001190476190476, 1e-13, 'slope')
        self.assertClose(fit['intercept'], 0.032142857142856585, 1e-12, 'intercept')
        self.assertClose(fit['r'], 0.9995286022016112, 1e-13, 'r')
        self.assertClose(fit['r2'], 0.9990574266191068, 1e-13, 'r2')
        self.assertClose(fit['residual_standard_error'], 0.16262967963570715, 1e-12, 'residual SE')
        self.assertClose(fit['slope_standard_error'], 0.025094304371049668, 1e-12, 'slope SE')
        self.assertClose(fit['intercept_standard_error'], 0.1267200254600886, 1e-11, 'intercept SE')
        self.assertCloseAbs(sum(fit['residuals']), 0, 1e-12, 'residuals sum to zero')
        self.assertClose(S.covariance([1, 2, 3], [2, 4, 5]), 1.5, 1e-15, 'sample covariance')
        self.assertEqual(S.covariance([1, 2, 3], [2, 4, 5], sample=False), 1)
        self.assertClose(S.correlation([1, 2, 3], [2, 4, 5]), 3 / math.sqrt(2 * 14 / 3), 1e-14, 'Pearson r')
        rank_y = [3, 1, 4, 1, 5, 9, 2, 6]
        self.assertClose(S.rank_correlation(self.XS, rank_y), 0.5030030300035688, 1e-12, 'Spearman')
        self.assertClose(S.correlation(self.XS, rank_y), 0.4774552605594227, 1e-12, 'Pearson with ties')

    def test_polynomial_and_nonlinear_models(self):
        quad = S.quadratic_regression([-2, -1, 0, 1, 2, 3], [15, 6, 1, 0, 3, 10])
        self.assertClose(quad['a'], 2, 1e-12, 'a')
        self.assertClose(quad['b'], -3, 1e-12, 'b')
        self.assertClose(quad['c'], 1, 1e-12, 'c')
        self.assertEqual(quad['equation'], 'y = 2x^2 - 3x + 1')
        self.assertClose(quad['vertex']['x'], 0.75, 1e-12, 'vertex x')
        self.assertClose(quad['vertex']['y'], -0.125, 1e-12, 'vertex y')
        self.assertEqual(quad['model'], 'quadratic')
        cubic = S.polynomial_regression([-2, -1, 0, 1, 2, 3], [-8 + 4 + 4, -1 + 2 + 4, 4, 1 - 2 + 4, 8 - 4 + 4, 27 - 6 + 4], 3)
        self.assertClose(cubic['coefficients'][3], 1, 1e-9, 'cubic x^3')
        self.assertClose(cubic['predict'](5), 119, 1e-9, 'cubic predict')
        exp_y = [2 * math.exp(0.5 * x) for x in self.XS]
        exp_fit = S.exponential_regression(self.XS, exp_y)
        self.assertClose(exp_fit['a'], 2, 1e-12, 'exponential a')
        self.assertClose(exp_fit['b'], 0.5, 1e-12, 'exponential b')
        self.assertClose(exp_fit['r2'], 1, 1e-12, 'exponential r2')
        log_y = [3 + 2.5 * math.log(x) for x in self.XS]
        log_fit = S.logarithmic_regression(self.XS, log_y)
        self.assertClose(log_fit['a'], 3, 1e-12, 'logarithmic a')
        self.assertClose(log_fit['b'], 2.5, 1e-12, 'logarithmic b')
        pow_y = [1.7 * (x ** 1.4) for x in self.XS]
        pow_fit = S.power_regression(self.XS, pow_y)
        self.assertClose(pow_fit['a'], 1.7, 1e-12, 'power a')
        self.assertClose(pow_fit['b'], 1.4, 1e-12, 'power b')
        poor = S.exponential_regression([1, 2, 3, 4, 5, 6, 7, 8, 9, 10], [10, 1, 10, 1, 10, 1, 10, 1, 10, 1])
        self.assertTrue(-1 < poor['r2'] < 0, 'poor nonlinear fit keeps a negative r2')
        self.assertTrue(0 < poor['r2_log'] < 0.1, 'linearized r2 is reported separately')
        self.assertEqual(S.regress('linear', [1, 2, 3], [2, 4, 6])['slope'], 2)
        self.assertEqual(S.regress('exp', self.XS, exp_y)['model'], 'exponential')
        with self.assertRaises(S.StatisticsError):
            S.regress('spline', self.XS, log_y)
        with self.assertRaises(S.StatisticsError):
            S.linear_regression([2, 2, 2], [1, 2, 3])
        with self.assertRaises(S.StatisticsError):
            S.exponential_regression([1, 2, 3], [2, -1, 4])
        with self.assertRaises(S.StatisticsError):
            S.polynomial_regression([1, 1, 2, 2], [1, 2, 3, 4], 2)

    def test_multiple_regression(self):
        rows = [[0, 0], [1, 0], [0, 1], [1, 1], [2, 3], [3, 1]]
        y = [1 + 2 * x1 - 3 * x2 for x1, x2 in rows]
        fit = S.multiple_linear_regression(rows, y)
        for index, expected in enumerate((1, 2, -3)):
            self.assertClose(fit['coefficients'][index], expected, 1e-10, f'coefficient {index}')
        self.assertClose(fit['r2'], 1, 1e-12, 'r2')
        self.assertClose(fit['predict']([4, 5]), -6, 1e-10, 'prediction')
        self.assertEqual(fit['p'], 2)
        self.assertEqual(fit['intercept'], True)
        no_intercept = S.multiple_linear_regression(rows, [2 * x1 + 3 * x2 for x1, x2 in rows], intercept=False)
        self.assertClose(no_intercept['coefficients'][0], 2, 1e-10, 'no-intercept x1')
        self.assertClose(no_intercept['coefficients'][1], 3, 1e-10, 'no-intercept x2')
        with self.assertRaises(S.StatisticsError):
            S.multiple_linear_regression([[1, 2], [2, 4], [3, 6]], [1, 2, 3])
        with self.assertRaises(S.StatisticsError):
            S.multiple_linear_regression([[1, 2], [3]], [1, 2])


class DistributionTests(StatisticsTestCase):
    def test_reference_fixtures(self):
        checked = 0
        for case in FIXTURES:
            pdf, cdf, sf, inv = FIXTURE_FUNCS[case['name']]
            params = case['params']
            label = f"{case['name']}({', '.join(map(str, params))})"
            for index, x in enumerate(case['xs']):
                self.assertClose(pdf(x, *params), case['pdf'][index], 1e-9, f'{label} pdf({x})')
                self.assertClose(cdf(x, *params), case['cdf'][index], 1e-9, f'{label} cdf({x})')
                self.assertClose(sf(x, *params), case['sf'][index], 1e-9, f'{label} sf({x})')
                checked += 3
            for index, p in enumerate(case['ps']):
                self.assertClose(inv(p, *params), case['ppf'][index], 1e-8, f'{label} inv({p})')
                checked += 1
        self.assertGreater(checked, 500)

    def test_moments_and_degenerate_cases(self):
        table = [
            ('normal', (0, 1), 0, 1, 1, 0, 0),
            ('binomial', (10, 0.3), 3, 2.1, 1.449137674618944, 0.27602622373694163, -0.12380952380952381),
            ('poisson', (25,), 25, 25, 5, 0.2, 0.04),
            ('geometric', (0.3,), 3.3333333333333335, 7.777777777777779, 2.7888667551135855, 2.031888635868469, 6.128571428571429),
            ('hypergeometric', (20, 7, 5), 1.75, 0.8980263157894737, 0.9476425042121495, 0.1758750435167848, -0.25296272355095883),
            ('chiSquare', (10,), 10, 20, 4.47213595499958, 0.8944271909999159, 1.2),
            ('studentT', (10,), 0, 1.25, 1.118033988749895, 0, 1),
            ('exponential', (2.5,), 0.4, 0.16000000000000003, 0.4, 2, 6),
            ('uniform', (2, 7), 4.5, 2.083333333333333, 1.4433756729740643, 0, -1.2),
            ('logNormal', (0, 1), 1.6487212707001282, 4.670774270471604, 2.1611974158950877, 6.184877138632554, 110.9363921763115),
            ('beta', (2, 5), 0.2857142857142857, 0.025510204081632654, 0.15971914124998499, 0.5962847939999439, -0.12),
            ('gamma', (9, 2), 4.5, 2.25, 1.5, 0.6666666666666666, 0.6666666666666666),
            ('f', (5, 10), 1.25, 1.3541666666666667, 1.1636866703140785, 3.867020319812938, 50.86153846153847),
            ('negativeBinomial', (5, 0.5), 5, 10, 3.1622776601683795, 0.9486832980505138, 1.3),
        ]
        for name, params, mean, variance, sd, skew, kurt in table:
            dist = S.DISTRIBUTIONS[name]
            self.assertClose(dist.mean(*params), mean, 1e-10, f'{name} mean')
            self.assertClose(dist.variance(*params), variance, 1e-10, f'{name} variance')
            self.assertClose(dist.sd(*params), sd, 1e-10, f'{name} sd')
            self.assertClose(dist.skewness(*params), skew, 1e-9, f'{name} skewness')
            self.assertClose(dist.kurtosis(*params), kurt, 1e-9, f'{name} kurtosis')
        self.assertTrue(math.isnan(S.DISTRIBUTIONS['studentT'].mean(1)))
        self.assertEqual(S.DISTRIBUTIONS['studentT'].variance(2), math.inf)
        self.assertEqual(S.DISTRIBUTIONS['f'].mean(1, 2), math.inf)
        self.assertTrue(math.isnan(S.DISTRIBUTIONS['f'].variance(1, 1)))
        self.assertTrue(math.isnan(S.DISTRIBUTIONS['geometric'].skewness(1)))
        self.assertTrue(math.isnan(S.DISTRIBUTIONS['beta'].mode(0.5, 0.5)))
        # Boundary and degeneracy behaviour.
        self.assertEqual(S.binomial_pmf(0, 10, 0), 1)
        self.assertEqual(S.binomial_inv_cdf(0.999, 10, 0), 0)
        self.assertEqual(S.binomial_inv_cdf(0.5, 10, 1), 10)
        self.assertEqual(S.binomial_cdf(0, 0, 0.5), 1)
        self.assertEqual(S.poisson_pmf(0, 0), 1)
        self.assertEqual(S.poisson_inv_cdf(0.99, 0), 0)
        self.assertEqual(S.geometric_pmf(0, 0.3), 0)
        self.assertEqual(S.geometric_cdf(2, 0.3), 0.51)
        self.assertEqual(S.geometric_inv_cdf(0.3, 0.3), 1)
        self.assertEqual(S.geometric_inv_cdf(0.3000000001, 0.3), 2)
        self.assertEqual(S.geometric_inv_cdf(1, 0.3), math.inf)
        self.assertEqual(S.hypergeometric_inv_cdf(0.99, 20, 0, 5), 0)
        self.assertEqual(S.hypergeometric_inv_cdf(0.01, 20, 20, 5), 5)
        self.assertEqual(S.hypergeometric_pmf(2.5, 20, 7, 5), 0)
        self.assertEqual(S.negative_binomial_pmf(3, 5, 0.5), 35 / 256)
        self.assertEqual(S.chi_square_pdf(0, 2), 0.5)
        self.assertEqual(S.chi_square_pdf(0, 1), math.inf)
        self.assertClose(S.chi_square_inv_cdf(0.95, 2), -2 * math.log(0.05), 1e-12, 'chi2(2) quantile')
        self.assertClose(S.student_t_cdf(1, 1), 0.75, 1e-14, 'Cauchy cdf(1)')
        self.assertClose(S.student_t_inv_cdf(0.75, 1), 1, 1e-12, 'Cauchy quantile')
        self.assertClose(S.f_cdf(1, 1, 1), 0.5, 1e-14, 'F(1,1) median')
        for p in (0.01, 0.05, 0.25, 0.5):
            self.assertClose(S.f_inv_cdf(p, 5, 10) * S.f_inv_cdf(1 - p, 10, 5), 1, 1e-9, f'F symmetry {p}')
        self.assertEqual(S.normal_inv_cdf(0), -math.inf)
        self.assertEqual(S.normal_inv_cdf(1), math.inf)
        self.assertEqual(S.beta_inv_cdf(0, 2, 3), 0)
        self.assertClose(S.log_normal_cdf(math.exp(0.7), 0.7, 0.4), 0.5, 1e-14, 'log-normal median')

    def test_validation(self):
        for call in (
            lambda: S.normal_pdf(0, 0, 0),
            lambda: S.normal_inv_cdf(1.2),
            lambda: S.binomial_pmf(1, -1, 0.5),
            lambda: S.binomial_pmf(1, 10, 1.5),
            lambda: S.poisson_pmf(1, -2),
            lambda: S.geometric_pmf(1, 0),
            lambda: S.hypergeometric_pmf(1, 10, 11, 5),
            lambda: S.chi_square_pdf(1, 0),
            lambda: S.student_t_pdf(0, 0),
            lambda: S.exponential_pdf(1, 0),
            lambda: S.uniform_pdf(1, 5, 5),
            lambda: S.log_normal_pdf(1, 0, 0),
            lambda: S.beta_pdf(0.5, 0, 2),
            lambda: S.gamma_pdf(1, 0, 2),
            lambda: S.f_pdf(1, 0, 2),
            lambda: S.negative_binomial_pmf(1, 0, 0.5),
        ):
            with self.assertRaises(S.StatisticsError):
                call()

    def test_registry_and_sampling(self):
        self.assertEqual(len(S.DISTRIBUTIONS), 14)
        self.assertEqual(S.get_distribution('norm').name, 'normal')
        self.assertEqual(S.get_distribution('chi2').name, 'chiSquare')
        self.assertEqual(S.get_distribution('student t').name, 'studentT')
        with self.assertRaises(S.StatisticsError):
            S.get_distribution('unknown')
        self.assertClose(S.distribution_pdf('normal', 0, 0, 1), 0.3989422804014327, 1e-12, 'distribution pdf')
        self.assertClose(S.distribution_pmf('binomial', 2, 5, 0.5), 0.3125, 1e-12, 'distribution pmf')
        with self.assertRaises(S.StatisticsError):
            S.distribution_pmf('normal', 0, 0, 1)
        draws = S.sample_distribution('normal', [10, 2], size=4000, rng=S.create_rng(12345))
        self.assertEqual(len(draws), 4000)
        self.assertCloseAbs(S.mean(draws), 10, 0.15, 'sampled normal mean')
        self.assertCloseAbs(S.std_sample(draws), 2, 0.12, 'sampled normal sd')
        uniform_draws = S.sample_distribution(S.DISTRIBUTIONS['uniform'], [2, 5], size=1200, rng=S.create_rng(99))
        self.assertTrue(all(2 <= v < 5 for v in uniform_draws))
        self.assertCloseAbs(S.mean(uniform_draws), 3.5, 0.12, 'sampled uniform mean')
        with self.assertRaises(S.StatisticsError):
            S.sample_distribution('normal', [0, 1], size=1, rng=lambda: 2)


class ParityAndHelperTests(StatisticsTestCase):
    def test_combinatorics(self):
        self.assertEqual(S.factorial(0), 1)
        self.assertEqual(S.factorial(10), 3628800)
        self.assertClose(S.factorial(170), 7.257415615307999e306, 1e-13, '170!')
        self.assertEqual(S.factorial(171), math.inf)
        self.assertEqual(S.n_cr(10, 3), 120)
        self.assertEqual(S.n_cr(52, 5), 2598960)
        self.assertEqual(S.n_cr(5, 6), 0)
        self.assertEqual(S.n_cr(100000, 3), 166661666700000)
        self.assertEqual(S.n_pr(10, 3), 720)
        self.assertEqual(S.n_pr(52, 5), 311875200)
        self.assertEqual(S.n_pr(5, 0), 1)
        self.assertClose(S.n_cr(100, 50), 1.0089134454556419e29, 1e-13, 'C(100,50)')
        self.assertClose(math.exp(S.log_choose(10, 3)), 120, 1e-13, 'exp(logChoose)')
        with self.assertRaises(S.StatisticsError):
            S.factorial(-1)
        with self.assertRaises(S.StatisticsError):
            S.n_cr(5.5, 2)

    def test_rng_matches_javascript_sequence(self):
        # Sequence shared with the JavaScript engine for the same seeds.
        rng = S.create_rng(42)
        self.assertEqual(
            [rng() for _ in range(5)],
            [0.6011037519201636, 0.44829055899754167, 0.8524657934904099, 0.6697340414393693, 0.17481389874592423],
        )
        text_rng = S.create_rng('formularly')
        self.assertEqual(
            [text_rng() for _ in range(5)],
            [0.9525788794271648, 0.10923119774088264, 0.762959401588887, 0.42343363887630403, 0.7794919696170837],
        )
        die_rng = S.create_rng(42)
        self.assertEqual([die_rng.int(1, 6) for _ in range(8)], [4, 3, 6, 5, 2, 4, 2, 4])
        self.assertEqual((die_rng.uint32(), die_rng.uint32()), (3717185310, 2028586305))
        with self.assertRaises(S.StatisticsError):
            S.create_rng(1).int(5, 2)

    def test_dispatcher(self):
        self.assertEqual(S.evaluate_statistics('mean', ([1, 2, 3, 4],)), 2.5)
        self.assertEqual(S.evaluate_statistics('NormalCDF', (0, 0, 1)), 0.5)
        self.assertClose(S.evaluate_statistics('normal_cdf', (1.96, 0, 1)), 0.9750021048517795, 1e-13, 'dispatch')
        self.assertClose(S.evaluate_statistics('normalInvCdf', (0.975, 0, 1)), 1.959963984540054, 1e-12, 'dispatch inv')
        self.assertEqual(S.evaluate_statistics('nCr', (10, 3)), 120)
        fit = S.evaluate_statistics('linreg', ([1, 2, 3, 4], [3, 5, 7, 9]))
        self.assertEqual(fit['slope'], 2)
        self.assertEqual(fit['intercept'], 1)
        self.assertIn('normalcdf', S.STAT_FUNCTIONS)
        self.assertIn('linreg', S.STAT_FUNCTIONS)
        with self.assertRaises(S.StatisticsError):
            S.evaluate_statistics('doesNotExist', (1,))

    def test_discrete_sums(self):
        cases = (
            (S.binomial_pmf, (10, 0.3), 0, 10),
            (S.binomial_pmf, (40, 0.85), 0, 40),
            (S.poisson_pmf, (2.5,), 0, 40),
            (S.geometric_pmf, (0.2,), 1, 160),
            (S.hypergeometric_pmf, (20, 7, 5), 0, 5),
            (S.negative_binomial_pmf, (4, 0.4), 0, 80),
        )
        for fn, params, lo, hi in cases:
            total_probability = sum(fn(k, *params) for k in range(lo, hi + 1))
            self.assertCloseAbs(total_probability, 1, 1e-9, f'{fn.__name__}{params} sum')

    def test_module_is_stdlib_only(self):
        source = Path(S.__file__).read_text(encoding='utf-8')
        for forbidden in ('numpy', 'scipy', 'pandas', 'import requests', 'eval(', 'exec('):
            self.assertNotIn(forbidden, source)
        self.assertIn('import math', source)


if __name__ == '__main__':
    unittest.main()
