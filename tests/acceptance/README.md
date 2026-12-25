# Formularly calculator acceptance pack

A dependency-free conformance suite for Formularly's scientific calculator
engine. One JSON fixture set is executed by a Node runner (`run.mjs`) that
drives the browser-side JavaScript engine through an adapter, runs the
harness self-tests and validates the fixtures. A Python mirror of the
harness under `py/` is kept as an optional cross-language reference; the
Node runner never invokes Python.

The pack contains:

- **407 fixture cases** covering arithmetic, exact decimals and fractions,
  number formatting and rounding, elementary functions, complex numbers, number
  bases and bitwise operations, statistics, seven probability distributions,
  matrices and vectors, calculus, equation solving, symbolic manipulation,
  session variables, LaTeX/Unicode input, round trips and 28 error cases with
  message and position checks.
- **14 core mathematics acceptance checks** mapped by id (`math-01` … `math-14`)
  and tagged `acceptance`, including `0.1+0.2 = 0.3`, `1/3+1/6 = 1/2` with
  decimal `0.5`, `sin(30°) = 1/2`, `(1+2i)(3−i) = 5+5i`, `√(−4) = 2i`, the
  quadratic with steps, the 2×2 linear system, `∫₀¹ x² dx = 1/3` and
  `d/dx (x sin x) = sin x + x cos x`.
- **17 deterministic property checks** driven by a shared xorshift32 generator:
  fraction field laws, exact decimal sums, trigonometric identity, log/exp
  round trips, base round trips, complex norms, matrix inverses, statistics
  shift invariance, line regression, quadratic roots, power integrals,
  polynomial derivatives, distribution inverse round trips, gcd/lcm, binomial
  symmetry and decimal precision bounds.
- **9 performance benchmarks** with result verification and configurable
  budgets: 1000!, 2^100000, 1000-digit √2 and π, a 10 000-term sum, C(200,100),
  a 12×12 determinant, a degree-8 solve and a 200-point regression.
- **Cross-language parity tables** that both harnesses execute, keeping literal
  parsing, text normalisation, expression equivalence and matcher verdicts in
  step.
- **A documented adapter protocol** (`docs/ADAPTER.md`) that maps one `invoke`
  function onto an engine, with a working small adapter in both languages under
  `examples/`. The self-tests include command line checks for validation,
  machine-readable reports and exit codes.

## Layout

```
README.md
package.json                 ESM package marker and scripts
run.mjs                      single Node runner: self-tests, validation, engine adapter, smoke suite, merged JSON report
run.py                       optional Python mirror of the runner (not used by the Node runner)
bin/run-acceptance.mjs       JavaScript conformance runner
bin/run-acceptance.py        Python mirror of the conformance runner
fixtures/                    manifest, 14 case files, properties, benchmarks, parity
docs/ADAPTER.md              adapter protocol, operations, options, error codes, formats
docs/FIXTURES.md             fixture schema, matcher reference, property/benchmark reference
js/
  index.js                   public exports
  rat.js                     BigInt rationals, number/complex literal parsers, formatting helpers
  expr.js                    safe expression parser/evaluator for sampling equivalence
  compare.js                 result matchers, solution sets, steps, errors
  schema.js                  strict fixture/matcher/property/benchmark validation
  fixtures.js                Node fixture loader
  properties.js              deterministic property runners
  runner.js                  case/property/benchmark runner, report format, text summary
  adapter.js                 response validation and adapter invocation
  formularly-adapter.mjs     adapter for the Formularly calculator engine (app/js/core)
  test/*.test.mjs            74 node:test tests
py/
  formularly_acceptance/     optional Python mirror of the harness modules
  tests/test_*.py            optional Python mirror tests
examples/
  smoke/                     small demonstration fixture suite
  smoke-adapter.mjs          working JavaScript adapter for the smoke suite
  smoke_adapter.py           working Python adapter for the smoke suite
```

## Quick start

Run the whole pack against the Formularly calculator engine with Node alone:

```sh
node run.mjs
```

This runs, in order, the harness self-tests (`node --test`), fixture
validation and the complete fixture suite through `js/formularly-adapter.mjs`,
then the small protocol demonstration suite through
`examples/smoke-adapter.mjs`. Each stage prints its exact counts and the
process exit code is non-zero when anything fails.

Useful options of `run.mjs`:

```
--suite <dir>            fixture directory (default: fixtures)
--adapter <file>         calculator adapter (default: js/formularly-adapter.mjs)
--adapter-config <file>  JSON config passed to createAdapter(config)
--self-tests, --no-self-tests
--validate               validate the fixture files and print the JSON summary
--smoke, --no-smoke      run (or skip) the examples/smoke demonstration suite
--strict                 any skip is a failure
--strict-ops             unsupported_operation is a failure
--budget-scale <n>       multiply benchmark budgets (slow machines)
--groups <a,b>           only these fixture groups
--ids <a,b>              only matching case, property or benchmark ids
--no-benchmarks          skip benchmarks
--no-properties          skip properties
--json <file|->          machine-readable report (file, or - for stdout)
--quiet                  suppress the text summary
--verbose                print the adapter report's detailed summary
```

Individual suites and tools:

```sh
node --test                                        # harness self-tests, 74 tests
node bin/run-acceptance.mjs --validate             # fixture validation, JSON summary
node bin/run-acceptance.mjs --adapter js/formularly-adapter.mjs
node run.mjs --suite examples/smoke --adapter examples/smoke-adapter.mjs --no-self-tests
```

Run another calculator engine through the protocol by passing its ES module
adapter as `--adapter`:

```sh
node bin/run-acceptance.mjs --adapter ./my-adapter.mjs --json report.json
```

The Python mirror under `py/` is optional and is not used by the Node runner.
It can still be exercised directly (`cd py && python3 -m unittest discover -s
tests -v`, or `python3 run.py`) when a cross-language check of the harness
itself is wanted.

## Verified results

Run with Node 22.14.0 from this directory:

| Suite | Command | Result |
|---|---|---|
| Harness self-tests | `node --test` | 74 tests, 74 passed, 0 failed, 0 skipped |
| Fixture validation | `node run.mjs --validate` | 407 cases, 17 properties, 9 benchmarks, 14 acceptance checks, 0 errors |
| Calculator engine | `node run.mjs --no-self-tests` | 407/407 cases, 17/17 properties, 9/9 benchmarks — 433/433 passed, 0 failed, 0 skipped |
| Smoke suite, JavaScript adapter | `node run.mjs --suite examples/smoke --adapter examples/smoke-adapter.mjs --no-self-tests` | 16/16 cases, 1/1 property, 1/1 benchmark — 18/18 passed |
| Whole pack | `node run.mjs` | 74/74 self-tests, 433/433 engine checks, 18/18 smoke checks — PASS |
| Python mirror harness | `cd py && python3 -m unittest discover -s tests -v` | 60 tests, 60 passed |
| Smoke suite, Python adapter | `python3 run.py --suite examples/smoke --js-adapter examples/smoke-adapter.mjs --py-adapter examples/smoke_adapter.py:adapter` | 16/16 cases, 1/1 property, 1/1 benchmark — PASS |

The self-tests use synthetic adapters to prove the harness detects passing
results, wrong values, protocol violations, thrown exceptions, budget overruns,
unsupported operations and strict-mode skips. They do not claim that any
particular calculator implementation passes the full fixture set; that is what
the adapters are for. `js/formularly-adapter.mjs` is the production adapter
and executes the whole 407-case, 17-property, 9-benchmark suite against the
browser engine in `app/js/core`.

## Integration notes

The pack is designed to drop beside the calculator engine as a test directory.
Nothing in it needs npm, a bundler or third-party Python packages.

1. **Wrap the engine in an adapter.** In JavaScript export a function or an
   object with `invoke(request)`; in Python pass a callable or an object with
   `invoke`. Route each `op` to the engine and translate the engine's result to
   the value object described in `docs/ADAPTER.md`. The fixture manifest
   defaults and the per-case `options` are merged into `request.options`.
2. **Start with `evaluate`.** All arithmetic, function, complex, base, format,
   LaTeX and round-trip fixtures use `evaluate` and `convertBase`; they give the
   quickest signal while the remaining operations are wired.
3. **Adopt strictness deliberately.** By default an operation the adapter does
   not implement is reported as skipped, not passed. Run with `--strict-ops` or
   `--strict` in CI once the full surface is implemented so skipped checks fail
   the build.
4. **Scale benchmarks on slower machines.** Budgets are generous wall-clock
   limits; multiply them with `--budget-scale 2` on a busy or emulated runner.
5. **Use the JSON report.** `node run.mjs --json <file>` writes one merged
   document with `selfTests`, `validation`, `adapters.javascript.report`,
   `smoke`, `summary` and `ok`; `--json -` prints it to stdout. The single
   suite report keeps the protocol schema: `summary.cases`,
   `summary.properties`, `summary.benchmarks`, `summary.totals`, per-entry
   `results`, `properties` and `benchmarks`, plus `summary.ok`.

### JavaScript API

`js/index.js` re-exports:

- `rat.js`: `Rational`, `parseNumberLiteral`, `tryParseNumberLiteral`,
  `parseComplexLiteral`, `tryParseComplexLiteral`, `formatComplex`,
  `formatNumberLiteral`, `parseScientificText`, `isScientificText`,
  `isEngineeringText`, `countSignificantDigits`, `canonicalText`,
  `normalizeUnicodeMath`, `gcdBig`.
- `expr.js`: `ExprError`, `tokenizeExpression`, `parseExpression`,
  `evaluateAst`, `evaluateExpression`, `collectVariables`,
  `equivalentExpressions`.
- `compare.js`: `MATCHER_KEYS`, `ERROR_CODES`, `resultText`,
  `displayTextOf`, `approxComplexOf`, `matchResult`, `matchSteps`, `matchError`,
  `matchExpectation`, `collectText`.
- `adapter.js`: `PROTOCOL_VERSION`, `validateResponse`, `pickAdapter`,
  `invokeAdapter`.
- `schema.js`: `OPS`, `PROPERTY_KINDS`, `validateMatcher`, `validateExpect`,
  `validateErrorExpect`, `validateCase`, `validatePropertySpec`,
  `validateBenchmarkSpec`, `validateManifest`, `validateSuiteData`, step helpers.
- `fixtures.js`: `PACKAGE_ROOT`, `DEFAULT_SUITE_DIR`, `loadSuite`.
- `properties.js`: `xorshift32`, `randInt`, `randNonZero`, `runProperty`,
  `PROPERTIES`.
- `runner.js`: `runCase`, `runBenchmark`, `runSuite`, `formatSummary`.

`rat.js`, `expr.js` and `compare.js` use no Node APIs and can be imported in a
browser if a page wants to show conformance results itself. `fixtures.js` uses
`node:fs` and is meant for Node.

### Node runner API

`run.mjs` exports the pieces the command line uses, so tests and scripts can
drive the pack without spawning a process:

- `parseArgs(argv)` — parsed options with the defaults above.
- `parseTapSummary(output)` — totals from TAP (`# tests N`) or spec
  (`ℹ tests N`) output, CRLF safe.
- `collectTestFiles()` — sorted `js/test/*.test.mjs` list.
- `runSelfTests(options)` — runs `node --test --test-reporter=tap` and returns
  `{ ok, tests, passed, failed, skipped, command, files, durationMs }`.
- `validationReport(suite)` — fixture counts and validation errors.
- `loadAdapter(file, configPath)` — ES module adapter loader.
- `runAdapter(adapter, suite, options, label)` — one suite report.
- `summarizeReports(reports)` — combined summary across suites.
- `main(argv)` — the command line entry point (exit code 0, 1 or 2).
- `VERSION`, `TOOL` — runner identity written into the JSON report.

### Python API (optional mirror)

The package `formularly_acceptance` (add `py/` to `sys.path` or run from `py/`)
exports the mirror functions:

- `rat.py`: `LiteralError`, `parse_number_literal`, `try_parse_number_literal`,
  `parse_complex_literal`, `try_parse_complex_literal`, `format_complex`,
  `parse_scientific_text`, `is_scientific_text`, `is_engineering_text`,
  `count_significant_digits`, `canonical_text`, `normalize_unicode_math`.
- `expr.py`: `ExprError`, `tokenize_expression`, `parse_expression`,
  `evaluate_ast`, `evaluate_expression`, `collect_variables`,
  `equivalent_expressions`.
- `compare.py`: `MATCHER_KEYS`, `ERROR_CODES`, `result_text`,
  `display_text_of`, `approx_complex_of`, `match_result`, `match_steps`,
  `match_error`, `match_expectation`, `collect_text`.
- `adapter.py`: `PROTOCOL_VERSION`, `validate_response`, `pick_adapter`,
  `invoke_adapter`.
- `schema.py`: `OPS`, `PROPERTY_KINDS`, `validate_matcher`, `validate_expect`,
  `validate_error_expect`, `validate_case`, `validate_property_spec`,
  `validate_benchmark_spec`, `validate_manifest`, `validate_suite_data`.
- `fixtures.py`: `PACKAGE_ROOT`, `DEFAULT_SUITE_DIR`, `load_suite`.
- `properties.py`: `xorshift32`, `rand_int`, `rand_non_zero`, `run_property`,
  `PROPERTIES`.
- `runner.py`: `run_case`, `run_benchmark`, `run_suite`, `format_summary`.

### Windows notes

- Node 20 or newer is all the runner needs; `node --test` with no arguments
  discovers `js/test/*.test.mjs` on every platform and `node run.mjs` expands
  the self-test file list itself, so no shell globbing is involved.
- The command lines above use forward slashes, which Node accepts on Windows.
- Reports are written as UTF-8 JSON with `\n` line endings; fixture and error
  text is ASCII except for the deliberate Unicode operator cases.
- `node run.mjs --node <path>` selects the Node executable for the self-test
  subprocess when the default is not the one wanted.
- The optional Python mirror uses Python 3.12 and the standard library only;
  `cd py && python3 -m unittest discover -s tests -v` works in `cmd.exe`
  (substitute `python` for `python3` if that is the launcher name).

## Limits

- Expression expectations use deterministic numerical sampling, not symbolic
  proof. They catch wrong formulas and accept algebraically equivalent forms;
  they are not a replacement for the engine's own unit tests.
- Solution sets are compared as unordered assignment multisets; multiplicity is
  compared only when the adapter reports repeated assignments.
- Benchmarks measure wall-clock time of the adapter call in the current
  process. Use `--budget-scale` on slow or shared machines.
- The example adapters cover the smoke suite only; the full 407-case suite
  expects a complete engine behind the adapter.
