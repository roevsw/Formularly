# Calculator adapter protocol, version 1

The acceptance pack talks to a calculator engine through a single entry point.
An adapter is either a function or an object with an `invoke` method:

```js
// JavaScript
export default async function invoke(request) { ... }
```

```python
# Python
def adapter(request): ...
```

The request is a plain object; the response is a plain object. The same fixtures
run against every adapter, so a JavaScript engine and a Python engine are judged
by identical expectations.

## Request envelope

```json
{
  "id": "arith.acceptance.exact-fraction",
  "op": "evaluate",
  "input": "1/3 + 1/6",
  "options": { "exact": true }
}
```

| Field | Type | Notes |
|---|---|---|
| `op` | string | One of the operations listed below. |
| `input` | string, array or null | Expression, equation, statement list is not passed here (see `session`), or `null` for operations that carry their data in `options`. |
| `options` | object | Always present; fixtures may omit it and the runner supplies `{}`. Unknown keys should be ignored. |
| `id` | string | Optional fixture identifier for logging; engines should ignore it. |

## Response envelope

A successful response has `ok: true`, a non-empty `result` and optional `steps`:

```json
{
  "ok": true,
  "result": { "kind": "number", "exact": "1/2", "decimal": "0.5", "value": "1/2" },
  "steps": ["Write both fractions with denominator 6", "3/6 + 1/6 = 4/6 = 1/2"]
}
```

An error response has `ok: false` and an `error` object:

```json
{
  "ok": false,
  "error": { "code": "syntax_error", "message": "Unexpected '*'", "position": 2 }
}
```

The harness rejects a response as a protocol error when it is not an object,
when `ok` is not a boolean, when a successful response has no `result`, when a
result is `null`, `undefined`, an empty string or a non-finite number, when
`steps` is present but not an array, or when an error lacks a non-empty
`code`/`message` or has a negative/non-integer `position`. An adapter may throw;
the runner reports that as an error and fails the case.

No case may pass on an empty or placeholder result. Successful results must
contain `[object`, `undefined`, `NaN` or `null` only where the operation
genuinely asks for them (never for scalar or expression results).

## Error codes

| Code | Meaning |
|---|---|
| `syntax_error` | Malformed expression, unexpected token, unclosed delimiter or missing operand. |
| `unknown_function` | Call to a function that is not defined. |
| `unknown_variable` | Identifier that is neither a known constant nor defined. |
| `division_by_zero` | A denominator evaluated to zero. |
| `domain_error` | The function or operator is undefined for that argument (for example `sqrt(-1)` outside complex mode, `ln(0)`, `tan(90°)`). |
| `invalid_argument` | Bad argument counts or values (negative factorial, `nCr(3,5)`, singular matrix inverse, empty data set, base digit out of range). |
| `dimension_error` | Matrix or vector shapes are incompatible. |
| `unsupported_operation` | The adapter does not implement this operation or option. The harness reports it as skipped unless strict mode is on. |
| `no_solution` | An equation or system has no solution in the requested domain. |
| `limit_does_not_exist` | A two-sided limit does not exist. |
| `convergence_error` | A numerical method did not converge. |

### Error positions

`position` is a zero-based index counted in Unicode code points:

- a syntax error points at the first character of the offending token;
- a missing operand at the end of input points at `input.length`;
- an unclosed delimiter points at the opening delimiter;
- an unknown function or variable points at the first character of its name;
- domain and argument errors may omit `position`.

The error fixtures assert these positions for unambiguous ASCII inputs.

## Value objects

Results are plain JSON. A typed result may be written in full or abbreviated to
a primitive; the harness understands both.

### Number

```json
{ "kind": "number", "exact": "1/2", "decimal": "0.5", "value": "1/2", "display": "1/2", "approx": 0.5 }
```

- `value` is the primary text and is the only required field for a number result.
- `exact` is the exact canonical value when one exists (`"1/2"`, `"-3/10"`, `"3628800"`, `"2i"`).
- `decimal` is the decimal value at the requested precision when one is available.
- `display`, `approx` and `latex` are optional.
- In exact mode an engine should populate both `exact` and `decimal` when the
  decimal terminates (for example `1/3 + 1/6` gives `exact: "1/2"` and
  `decimal: "0.5"`). A toggle to decimal mode uses `options.exact: false`.

Number literals in `exact`, `decimal` and `value` follow a small canonical
grammar: optional sign, integer, fraction (`a/b`), decimal, scientific notation
(`1.25e3`, `1.235×10^4`) or rectangular complex (`5+5i`, `-1/2-3/2i`, `2i`).
Hex, binary and octal literals appear only in input expressions (`0xFF`, `0b1010`, `0o17`).

### Complex

```json
{ "kind": "complex", "exact": "5+5i", "re": "5", "im": "5" }
```

`re` and `im` may be numbers or literal strings. `exact`, `decimal`, `value` and
`display` may carry the same value in `a+bi` form. The imaginary unit is `i`
(`j` is accepted on input).

### Expression

```json
{ "kind": "expression", "value": "sin(x) + x*cos(x)", "latex": "\\sin x + x\\cos x" }
```

`value` must be plain mathematical text that the harness parser understands:
numbers, `x`, `y`, `a`, `b`, `C`, operators `+ - * / ^`, implicit
multiplication, `|...|`, `√`, factorials, and the functions `sin`, `cos`, `tan`,
`asin`, `acos`, `atan`, `sinh`, `cosh`, `tanh`, `exp`, `ln`, `log`, `log10`,
`log2`, `sqrt`, `cbrt`, `root`, `abs`, `floor`, `ceil`, `round`, `factorial`,
`nCr`, `nPr`, `gcd`, `lcm`, `min`, `max`, `pow`, `mod`, `hypot`.
Expressions are compared by sampling at fixed points, so algebraically
equivalent forms pass. `latex` is optional and never replaces `value`.

### Solutions

```json
{ "kind": "solutions", "solutions": [{ "x": "2" }, { "x": "3" }] }
```

A map form is also accepted: `{ "x": ["2", "3"] }`. For systems use one object
per solution: `[{ "x": "2", "y": "1" }]`. Values are number or complex literals
(no general expressions in exact solution fields; use approximate fixtures for
irrational roots). The harness treats the set of assignments as unordered and
compares multiplicities. A single-variable expression may also be returned as a
plain list of literals. Extraneous solutions must be discarded by the solver.

### Matrix and list

```json
{ "kind": "matrix", "value": [[1, 0], [0, 1]] }
{ "kind": "list", "value": ["5", "7", "35"] }
```

Matrix entries are numbers or number literal strings. Lists are used for linear
solve vectors, cross products, eigenvalues, and session results; entries may be
primitives or value objects. A bare array is accepted for both.

### Regression summary

```json
{ "kind": "regression", "model": "linear", "slope": "2", "intercept": "1", "r": "1" }
```

Field names by model:

| Model | Equation | Fields |
|---|---|---|
| `linear` | `y = slope*x + intercept` | `slope`, `intercept`, `r` |
| `quadratic` | `y = a*x^2 + b*x + c` | `a`, `b`, `c` |
| `exponential` | `y = a*b^x` | `a`, `b` |
| `log` | `y = a + b*ln(x)` | `a`, `b` |
| `power` | `y = a*x^b` | `a`, `b` |

## Options

| Option | Values | Default | Used by |
|---|---|---|---|
| `angleMode` | `"rad"`, `"deg"`, `"grad"` | `"rad"` | evaluate, solve, matrix angle, distribution where relevant |
| `exact` | boolean | `true` | evaluate |
| `complex` | boolean | `false` | evaluate |
| `precision` | positive integer significant digits | `12` | evaluate, format |
| `format` | `"normal"`, `"scientific"`, `"engineering"` | `"normal"` | evaluate |
| `rounding` | `"halfAwayFromZero"`, `"halfEven"`, `"truncate"` | `"halfAwayFromZero"` | evaluate formatting, `round` |
| `base` | `"dec"`, `"bin"`, `"oct"`, `"hex"` | `"dec"` | evaluate output base for integers |
| `wordSize` | positive integer bit width | `32` | bitwise operations, two's-complement conversion |
| `variable` | identifier | `"x"` | solve, differentiate, integrate, limit, sum, product, series, substitute |
| `domain` | `"real"`, `"complex"` | `"complex"` for solve, `"real"` where applicable | solve |
| `order` | positive integer | `1` | derivative order; series highest power |
| `at` | expression string | `"0"` | derivative evaluation point; series expansion point |
| `lower`, `upper` | expression strings | none | integrate, sum, product |
| `point`, `direction` | string; `"both"`, `"left"`, `"right"` | `"both"` | limit; `point` may be `"infinity"` or `"-infinity"` |
| `statements` | array of strings | none | session |

Formatting options (`precision`, `format`, `rounding`) apply to `value` and
`display`. Scientific format has one non-zero digit before the decimal point;
engineering format uses exponents that are multiples of three with one to three
digits before the decimal point; `sigFigs` counts the significant digits of
`value`.

## Operations

### `evaluate`

Evaluates a plain, LaTeX or mixed expression. The input may use Unicode
operators (`×`, `·`, `÷`, `−`, `√`, `π`, superscript digits such as `²`, `∠`
for polar complex literals, `°` on angles), LaTeX forms (`\frac{a}{b}`,
`\sqrt{x}`, `^{...}`, `\left(...\right)`, `\times`, `\div`, `\pi`,
`\sin(30^\circ)`), and prefixed integers (`0xFF`, `0b1010`, `0o17`).

Required functions include arithmetic, `abs`, `floor`, `ceil`, `round`, `mod`,
`gcd`, `lcm`, `factorial`/`!`, `nCr`, `nPr`, `exp`, `ln`, `log10`, `log(x,b)`,
`log2`, trigonometry and inverses, hyperbolic functions, `sqrt`, `cbrt`,
`root(x,n)`, `conj`, `re`, `im`, `arg`, and `%` as a postfix percent.
Constants include `pi`/`π` and `e`.

Bitwise operations are written infix in `evaluate`: `a and b`, `a or b`,
`a xor b`, `not a`, `a shl n`, `a shr n`, `a rol n`, `a ror n`. They use
`wordSize` (default 32); right shift is arithmetic, and rotates operate within
the word.

### `solve`

`input` is one equation expression or an array of equations. Comma-separated
equations in one string are also accepted. An expression without `=` is solved
against zero. Options: `variable`, `domain`. Returns a solutions value and may
include `steps`. With `domain: "real"`, complex roots are not returned; if no
root remains the response is `no_solution`. Nonlinear systems return one
assignment object per solution. Solvers must verify candidate roots in the
original equations and drop extraneous ones.

### `differentiate`

Options: `variable`, `order`, optional `at`. Without `at` the result is an
expression; with `at` it is a number. Steps are optional.

### `integrate`

Options: `variable`, optional `lower` and `upper`. With both bounds the result
is a number (exact when a closed form is available, otherwise a decimal within
the requested precision); without bounds it is an expression that includes the
constant of integration as `+ C`.

### `limit`

Options: `variable`, `point`, `direction`. Returns a number or expression.
`point` accepts expressions and the strings `"infinity"`/`"-infinity"`.
A missing two-sided limit must be reported as `limit_does_not_exist`.

### `sum` and `product`

Options: `variable`, `lower`, `upper`, all bounds evaluated as expressions.
Returns a number.

### `series`

Options: `variable`, `at`, `order`. Returns the Taylor polynomial through the
given highest power as an expression.

### `simplify`, `expand`, `factor`, `partialFractions`

Input is an expression; the result is an expression. Steps are optional.

### `substitute`

Options: `variable`, `value`. Replaces the variable in the input expression and
returns a number or a simplified expression.

### `matrix`

`input` is `null`; data travels in `options`. Entries may be numbers or number
literal strings.

| Operation | Options | Result |
|---|---|---|
| `det`, `trace`, `rank` | `a` | number |
| `inverse`, `transpose`, `adjugate`, `rref`, `power` | `a`, `exponent` for power | matrix |
| `add`, `subtract`, `multiply` | `a`, `b` | matrix |
| `scalar` | `a`, `scalar` | matrix |
| `solve` | `a`, `b` | list of unknowns |
| `eigenvalues` | `a` | list or set of number/complex literals |
| `nullspace` | `a` | matrix whose rows are basis vectors |
| `dot`, `norm` | `a`, `b` for dot | number |
| `cross` | `a`, `b` | list |
| `angle` | `a`, `b`, `angleMode` | number in the requested angle unit |

Singular inversion, non-square determinant and empty input are
`invalid_argument`; incompatible shapes are `dimension_error`.

### `stat`

`input` is `null`; data travels in `options`.

| Operation | Options | Result |
|---|---|---|
| `mean`, `median`, `sum`, `min`, `max`, `range` | `data` | number |
| `mode` | `data` | number when unique, list when tied |
| `variance`, `std` | `data`, `sample` (boolean, default false) | number |
| `correlation` | `xs`, `ys` | number |
| `regression` | `model`, `xs`, `ys` | regression summary |

Empty data is `invalid_argument`; sample variance and standard deviation need
at least two values.

### `distribution`

`input` is `null`; options are `distribution`, `operation`, `parameters`, and
`x` or `p`.

| Distribution | Parameters | Support |
|---|---|---|
| `normal` | `mean`, `sd` (`sd > 0`) | real |
| `binomial` | `n`, `p` | `0..n` |
| `poisson` | `lambda` | `0,1,2,...` |
| `geometric` | `p` | `1,2,...` (trials until first success) |
| `hypergeometric` | `N`, `K`, `n` | integers |
| `chiSquare` | `df` | `x >= 0` |
| `studentT` | `df` | real |

Operations: `pdf` (also accepted as `pmf` for discrete distributions), `cdf`,
`inverseCdf` (lower quantile: the smallest support value whose CDF is at least
`p` for discrete distributions; the usual quantile for continuous ones),
`mean`, `variance`. Invalid parameters are `invalid_argument`.

### `convertBase`

Options: `from` (`"auto"`, `"bin"`, `"oct"`, `"dec"`, `"hex"`), `to`
(`"bin"`, `"oct"`, `"dec"`, `"hex"`), optional `wordSize`. `auto` recognises
`0x`, `0b` and `0o` prefixes and otherwise treats the input as decimal.
Fractional values with finite expansions are supported (`0.5` in binary is
`0.1`). Negative values convert through two's complement when `wordSize` is
given (`-1` in 8-bit hexadecimal is `FF`). Output is canonical text: uppercase
hexadecimal, no prefix, no leading zeroes except a single `0`. Invalid digits or
bases are `invalid_argument`.

### `bitwise`

Optional alternative to infix bitwise syntax: `options.operation` is one of
`and`, `or`, `xor`, `not`, `shl`, `shr`, `rol`, `ror`; `a`, optional `b`, and
`width` (or `wordSize`). Returns a number.

### `session`

`input` is `null`; `options.statements` is a non-empty array of statements
evaluated in order in a fresh session. Assignments (`a=5`), function definitions
(`f(x)=x^2+1`), expressions, `Ans` and memory-style reuse work as in the
calculator. The result is a list with one entry per statement: the value of an
assignment or expression, and a text entry containing the canonical definition
for a function definition (for example `f(x)=x^2+1`).

## Steps

Steps may be returned at the top level (`response.steps`) or inside the result
(`result.steps`). Each step is a string or an object. Plain-text fields such as
`title`, `text`, `description` and `plain` must be readable prose or plain
mathematics; a `latex` field may hold typeset source. Acceptance fixtures for
solving check that at least two readable steps are present and that plain-text
fields do not contain raw LaTeX commands such as `\frac` or `\Delta`.

## Adapter wiring

JavaScript (Node ESM):

```js
// my-adapter.mjs
export default function invoke(request) { ... }
```

```sh
node bin/run-acceptance.mjs --adapter ./my-adapter.mjs
node bin/run-acceptance.mjs --adapter ./my-adapter.mjs --json report.json
```

A module may export the adapter as its default export, as `adapter`, as a
`createAdapter(config)` factory, or as a module with an `invoke` function.

Python:

```python
# my_adapter.py
def adapter(request):
    ...
```

```sh
python3 bin/run-acceptance.py --adapter my_adapter:adapter
python3 bin/run-acceptance.py --adapter ./my_adapter.py
python3 bin/run-acceptance.py --adapter ./my_adapter.py:adapter --json report.json
```

Both command line tools accept `--suite`, `--groups`, `--ids`, `--strict`,
`--strict-ops`, `--budget-scale`, `--no-benchmarks`, `--no-properties`,
`--validate` and `--json -`. `--strict` turns every skip into a failure;
`--strict-ops` turns `unsupported_operation` into a failure. Benchmarks have a
budget in milliseconds; `--budget-scale 2` doubles all budgets on slow
machines.

A minimal working adapter for both languages lives in `examples/smoke-adapter.mjs`
and `examples/smoke_adapter.py`; `examples/smoke/` is the small suite they
implement.
