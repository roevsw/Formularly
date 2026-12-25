# Fixture and matcher reference

All expectations live in JSON under `fixtures/`. The manifest lists the case
files, the property specs, the benchmark specs, the parity tables and the
fourteen core acceptance checks.

## Suite layout

```
fixtures/
  manifest.json          suite name, defaults, file list, acceptance check map
  arithmetic.json        precedence, decimals, exact fractions, formats, rounding, big integers, combinatorics
  functions.json         trigonometry, hyperbolic, logarithms, roots, rounding functions, combinatorics
  complex.json           rectangular arithmetic, powers, roots, conjugates, polar form, arguments
  bases.json             prefixed literals, base conversion, fractional bases, two's complement, bitwise
  statistics.json        descriptive statistics, correlation, five regression models
  distributions.json     normal, binomial, Poisson, geometric, hypergeometric, chi-square, Student t
  matrices.json          determinants, inverses, adjugates, rank, RREF, powers, solves, eigenvalues, nullspace, vectors
  calculus.json          derivatives, definite and indefinite integrals, limits, sums, products, series
  solving.json           linear, quadratic, cubic, quartic, systems, nonlinear systems, extraneous roots, numeric roots
  cas.json               simplify, expand, factor, partial fractions, substitute
  session.json           variables, user functions, Ans and reassignment
  input-formats.json     LaTeX, Unicode, superscripts, degree signs and mixed input
  roundtrip.json         base, angle, complex, decimal/exact and notation round trips
  errors.json            syntax, domain, argument, matrix, solve and limit errors with positions
  properties.json        deterministic property checks
  benchmarks.json        performance cases with budgets and result verification
  parity.json            shared tables that both harness languages must agree on
```

## Case format

```json
{
  "id": "arith.acceptance.precedence",
  "description": "Multiplication binds tighter than addition in 2+3×4.",
  "op": "evaluate",
  "input": "2+3×4",
  "options": { "exact": true },
  "expect": { "result": { "exact": "14", "decimal": "14" } }
}
```

- `id` matches `^[a-z][a-z0-9-]*(\.[a-z0-9-]+)+$` and is unique across cases,
  properties and benchmarks.
- `description` is required and written for a reader of test reports.
- `op` is one of the operations in `docs/ADAPTER.md`.
- `input` is always present (`null` when the operation carries data in
  `options`).
- Exactly one of `expect` or `expectError` is present.
- `options` is merged over the manifest defaults.
- `acceptance` marks one of the fourteen core mathematics checks; `tags` is a
  free-form list and the core checks carry the tag `acceptance`.

### Success expectations

| Key | Meaning |
|---|---|
| `result` | Matcher applied to `response.result`. |
| `steps` | Step checks: `required` (default true), `minCount`, `noRawLatex`, `contains` (array of substrings that must appear in the readable step text). |
| `contains` | Substrings that must appear anywhere in the result or steps text. |
| `notContains` | Substrings that must not appear anywhere in the result or steps text. |
| `notContainsResult` | Substrings that must not appear in the result itself (steps may mention the original form). |

### Error expectations

| Key | Meaning |
|---|---|
| `code` | Expected error code or array of accepted codes. |
| `position` | Expected zero-based code point index. |
| `messageIncludes` | Substrings that must appear in the error message. |
| `messagePattern` | Regular expression the message must match. |
| `allowEmptyMessage` | Set to true to waive the non-empty message rule. |

## Matchers

A matcher is an object; every key present must pass. `tolerance`, `variable`
and `aspect` are modifiers and do not count as conditions on their own.

| Key | Checks |
|---|---|
| `exact` | The `exact` aspect equals the literal as an exact rational or complex number. |
| `decimal` | The `decimal` aspect equals the literal as an exact rational or complex number. |
| `value` | The `value` aspect equals the text after Unicode/whitespace normalisation. |
| `string` | The raw `value` text equals the string exactly. |
| `approx` | The numeric value is within `tolerance * max(1, |expected|)` of the number. Default tolerance `1e-9`. |
| `approxComplex` | `{re, im}` compared component-wise with the same tolerance rule. |
| `solutions` | Solution sets are equal as unordered assignment multisets; values are exact literals. |
| `solutionsApprox` | Solution sets match as unordered assignments within tolerance; values may be numbers or `{re, im}`. |
| `expression` | The expression equals the expected expression by sampling at fixed points. |
| `expressionUpToConstant` | Like `expression`, but the difference between the two sampled functions must be constant (antiderivatives). |
| `matrix` | Matrix dimensions and entries match. Without `tolerance`, entries are compared as exact literals; with `tolerance`, numerically. |
| `set` | Unordered list of exact literals. |
| `list` | Ordered list; entries may be literals or nested matchers. |
| `fields` | Object whose keys are result fields, each mapped to a matcher (used for regression summaries). |
| `anyOf`, `allOf`, `not` | Logical combinators over nested matchers. |
| `equals` | Deep JSON equality with the result. |
| `empty` | Whether the result is empty (empty string, array, object, null). |
| `intDigits`, `intPrefix`, `intSuffix` | Properties of the canonical integer text (used for very large numbers). |
| `scientific` | Whether the `value` text is in scientific notation. |
| `engineering` | Whether the `value` text is in engineering notation (exponent multiple of three, one to three integer digits). |
| `sigFigs` | Number of significant digits in the `value` text. |
| `prefix`, `suffix`, `minLength`, `regex` | Text checks on an aspect (default `value`). |
| `aspect` | Modifier selecting `exact`, `decimal`, `value`, `display` or `latex` for text matchers. |
| `tolerance` | Modifier for approximate comparisons. |
| `variable` | Modifier for expression sampling (defaults to `x` when present). |

Matcher validation rejects unknown keys, empty matchers, empty `anyOf`/`allOf`
lists, invalid literals, invalid regular expressions and malformed matrices, so
a typo cannot silently pass.

## Properties

Each property generates deterministic inputs from a 32-bit xorshift seed and
drives the adapter through the same protocol. Failures report the offending
request context; an adapter that answers `unsupported_operation` produces a
skip which strict mode turns into a failure.

| Kind | What it checks |
|---|---|
| `rational_add_commutes` | Exact fraction addition is commutative. |
| `rational_field_laws` | Associativity of addition and distributivity of multiplication on fractions. |
| `decimal_sum_exact` | Generated finite decimals add exactly. |
| `trig_pythagorean` | `sin²θ + cos²θ = 1` in degree mode. |
| `log_exp_roundtrip` | `exp(ln x) = x` and `ln(exp y) = y`. |
| `base_roundtrip` | Decimal ↔ hexadecimal and decimal → binary conversions. |
| `complex_norm` | `(a+bi)(a−bi) = a²+b²` and `|a+bi| = √(a²+b²)`. |
| `matrix_inverse_identity` | `A·A⁻¹ = I` for generated invertible 2×2 matrices. |
| `statistics_shift` | Shift invariance of standard deviation and shift of the mean. |
| `regression_line_exact` | Linear regression recovers generated exact lines. |
| `quadratic_roots` | Solving `(x−r₁)(x−r₂)=0` recovers generated roots. |
| `integral_power` | `∫₀¹ xⁿ dx = 1/(n+1)` for n = 0..6. |
| `derivative_polynomial` | Symbolic derivatives of generated cubics match the power rule at sample points. |
| `distribution_inverse_roundtrip` | `CDF(inverseCDF(p)) = p` for normal, chi-square and Student t. |
| `number_theory_gcd_lcm` | `gcd(a,b)·lcm(a,b) = a·b`. |
| `combinatorics_symmetry` | `nCr(n,k) = nCr(n,n−k)`. |
| `decimal_precision_bound` | `1/3` rounded to p significant digits is within half a unit in the last place. |

## Benchmarks

```json
{
  "id": "bench.factorial.1000",
  "description": "Exact factorial of 1000 (2568 digits).",
  "op": "evaluate",
  "input": "1000!",
  "options": { "exact": true },
  "warmup": 1,
  "runs": 3,
  "budgetMs": 2000,
  "verify": { "result": { "exact": "..." } }
}
```

Every run is verified against `verify` before timing is accepted. The report
contains per-run durations, median, minimum and maximum. A benchmark fails when
verification fails or when the median exceeds `budgetMs * budgetScale`. The
nine benchmarks cover exact factorial and power, 1000-digit square root and pi,
large summation, a 59-digit binomial coefficient, a 12×12 determinant, a
degree-8 solve and a 200-point regression.

## Core mathematics acceptance checks

The manifest maps fourteen checks to fixtures. All are run by both harnesses.

| Id | Input | Expected | Fixture |
|---|---|---|---|
| `math-01` | `2+3×4` | `14` | `arith.acceptance.precedence` |
| `math-02` | `0.1+0.2` | `0.3` | `arith.acceptance.decimal-sum` |
| `math-03` | `1/3 + 1/6` | `1/2` exact, `0.5` decimal | `arith.acceptance.exact-fraction` |
| `math-04` | `sin(30)` in degrees | `1/2` | `functions.acceptance.sin-30-deg` |
| `math-05` | `ln(e^2)` | `2` | `functions.acceptance.ln-e-squared` |
| `math-06` | `10!` | `3628800` | `arith.acceptance.factorial-10` |
| `math-07` | `nCr(10,3)` | `120` | `functions.acceptance.ncr-10-3` |
| `math-08` | `(1+2i)(3−i)` | `5+5i` | `complex.acceptance.product` |
| `math-09` | `√(−4)` in complex mode | `2i` | `complex.acceptance.sqrt-negative-four` |
| `math-10` | `0xFF` to decimal | `255` | `bases.acceptance.hex-ff` |
| `math-11` | solve `x²−5x+6=0` | `x = 2, 3` with steps | `solving.acceptance.quadratic` |
| `math-12` | solve `2x+y=5, x−y=1` | `x = 2, y = 1` | `solving.acceptance.linear-system` |
| `math-13` | `∫₀¹ x² dx` | `1/3` | `calculus.acceptance.integral-x2` |
| `math-14` | `d/dx (x·sin x)` | `sin x + x cos x` | `calculus.acceptance.derivative-product` |

## Parity tables

`fixtures/parity.json` holds cross-language cases that both the JavaScript and
Python test suites execute: number and complex literal parsing, text
normalisation, expression evaluation, expression equivalence verdicts, matcher
verdicts and the first eight outputs of the shared xorshift32 generator. If the
two harness implementations ever disagree, one of these tests fails on both
sides.
