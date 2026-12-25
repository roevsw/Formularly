# ChemCheck — chemistry acceptance and conformance pack

An independent verification pack for the chemistry engine: a reference oracle
(machine-readable acceptance cases covering the core chemistry checks plus
extended cases, property and parity suites) and adapters that exercise the
application's modules when they are present. The primary runner
(`scripts/run_acceptance.mjs`) and the test suites need Node only; the Python
oracle and harness under `src/*.py` remain as an optional cross-language
mirror. Nothing here is imported by the application; it is a test-only
package that runs in place inside the repository and works offline.

## Layout

```
acceptance/
  cases.json       177 acceptance cases (30 core, 147 extended)
  formulas.json    314-formula corpus used for parsing, composition and parity checks
  parity-reference.json  recorded Python oracle/balancer output checked by the JS parity tests
src/
  oracle.js        reference oracle (JS) — IUPAC/CIAAW weights, formula parser,
  oracle.py        molar mass, composition, empirical/molecular/hydrate formula,
                   stoichiometry, solutions, gas laws, acid–base, thermo, electrochem
  parity-requests.js  shared request list for the oracle parity checks and the reference generator
  harness.js       comparison rules (canonical chemistry text, tolerances, statuses)
  harness.py
  adapters.js      production-module discovery and normalisation (JS)
  adapters.py      production-module discovery and normalisation (Python mirror)
tests/
  js/              node --test suites (oracle, invariants, parity, conformance,
                   harness, adapters, runner)
  py/              unittest suites mirroring the JS suites (optional mirror)
  fixtures/        mock contract engines used to validate the adapter layer
scripts/
  run_acceptance.mjs  Node runner: unit suite + conformance matrix against the JS engine
  run_acceptance.py   Python mirror of the runner (not used by the Node runner)
  report.mjs          JSON report of the JS conformance cases
  build_parity_reference.mjs  regenerates acceptance/parity-reference.json with a Python interpreter
  generate_cases.py   regenerates acceptance/formulas.json
  build_cases.py      regenerates acceptance/cases.json
package.json
```

## Requirements and commands

- Node.js 20+ (ES modules; no npm packages, no bundler). The runner and the
  suites use Node only; a Python interpreter is not needed.
- Python 3.10+ (standard library only) only for the optional mirror suites and
  for regenerating the recorded parity reference.

```sh
# Everything: JavaScript unit suite + conformance matrix (JavaScript engine)
node scripts/run_acceptance.mjs            # add --strict to fail on pending cases
node scripts/run_acceptance.mjs --json     # one-line machine-readable summary
node scripts/run_acceptance.mjs --out report.json   # full JSON report
node scripts/run_acceptance.mjs --skip-tests --strict   # conformance only

# JavaScript unit suite (explicit list also works in Windows cmd)
node --test tests/js/oracle.test.mjs tests/js/invariants.test.mjs \
  tests/js/parity.test.mjs tests/js/conformance.test.mjs \
  tests/js/harness.test.mjs tests/js/adapters.test.mjs tests/js/runner.test.mjs

# Optional Python mirror
python3 -m unittest discover -s tests/py -p "test_*.py" -v
python3 scripts/run_acceptance.py --strict
```

The runner executes both language selections of the case file against the
JavaScript engine through the JavaScript adapters: the 175 JavaScript cases and
the 165 Python cases, plus the 177 distinct cases after deduplication. It
prints one matrix row per capability and selection and exits non-zero when the
unit suite fails, a case fails, or (with `--strict`) a capability is pending.

The parity tests compare the JavaScript oracle and balancer against the
recorded reference in `acceptance/parity-reference.json` (993 oracle requests
and 20 balancer equations), so they run and pass without Python. Set
`FORMULARLY_LIVE_PYTHON_PARITY=1` to additionally compare against a Python
interpreter when one is installed. Regenerate the reference with
`node scripts/build_parity_reference.mjs` after changing the oracle or the
request list in `src/parity-requests.js`.

## What is verified

**Core values.** `acceptance/cases.json` contains every core chemistry check
with its hand-checked expectation:

| Case | Expectation |
|---|---|
| `core.molar-mass.H2O` / `NaCl` / `CaCO3` | 18.015 / 58.44 / 100.09 g/mol |
| `core.percent-composition.H2O` | H 11.19 %, O 88.81 % |
| `core.empirical.CH2O` | 40.0 % C, 6.7 % H, 53.3 % O → CH2O |
| `core.stoichiometry.4g-H2` | 4.0 g H₂ → 35.7 g H₂O |
| `core.stoichiometry.limiting` | 10.0 g H₂ + 32.0 g O₂ → O₂ limiting, 36.0 g H₂O |
| `core.pH.HCl` | 0.010 M HCl → pH 2.00 |
| `core.pH.acetic-acid` | 0.10 M acetic acid, Ka = 1.8×10⁻⁵ → pH 2.88 (exact quadratic) |
| `core.gas.STP` | 1.00 mol at 273.15 K, 1 atm → 22.4 L |
| `core.dilution` | 50 mL of 2.0 M to 0.50 M → 200 mL |
| `core.oxidation-state.KMnO4` | Mn = +7 |
| `core.electrochemistry.ZnCu` | Zn \| Zn²⁺ ‖ Cu²⁺ \| Cu → 1.10 V |
| `core.balance.*` | CH₄ combustion, MnO₄⁻/Fe²⁺ redox, HCl + NaOH, Zn + CuSO₄, Na + H₂O, CaCO₃ |
| `core.predict.*` | CH₄ + O₂, HCl + NaOH, Zn + CuSO₄, AgNO₃ + NaCl, Na + H₂O, CaCO₃ (heat), Cu + HCl (no reaction) |
| `core.net-ionic.AgCl` | Ag⁺ + Cl⁻ → AgCl(s) |

**Extended coverage** (same file): nested groups and brackets, hydrate dots,
masses, isotopes, state symbols, electron, charge spellings (`Fe2+`, `Fe^2+`,
`Fe^{2+}`), 12 additional balanced equations, molar masses and compositions for
large/hydrated species, combustion analysis, molecular formulas from molar
mass, hydrate formula from mass loss, limiting-reagent and yield cases,
concentration conversions, gas laws (combined, Dalton, density, Graham,
van der Waals), buffers and titrations, Hess's law, calorimetry, ΔG/K/Nernst,
Faraday electrolysis, 20 oxidation-state assignments, further predictions and
net ionic equations, and notation/rendering checks for known faults
(AST script slots, LaTeX, OMML, and layout geometry relative to the baseline).

**Invariants** (`tests/js/invariants.test.mjs`, `tests/py/test_invariants.py`):
counts are positive integers, mass fractions sum to 100 %, molar mass is
additive across hydrate dots and expanded groups, empirical formula round-trips
every neutral corpus formula from both percent composition and masses,
combustion analysis recovers C/H/O empirical formulas, stoichiometry conserves
mass and scales linearly, acid–base and pH identities hold, gas-law identities
hold, solution dilution/mixing identities hold, and thermo/electrochemistry
identities hold (including `equilibriumFromGibbs ∘ gibbsFromK = identity`).

**Cross-language parity** (`tests/js/parity.test.mjs`,
`tests/py/test_parity.py`): the JS and Python oracles are compared on more than
900 requests generated from the formula corpus and operations (tolerance 1e-9
relative). The existing application balancers
(`app/js/core/chemistry.js` and `equation_editor/chemistry.py`) are also
compared on 20 equations, including redox, hydrate decomposition and
combustion.

**Adapter layer** (`tests/js/adapters.test.mjs`, `tests/py/test_adapters.py`):
a mock engine implementing the contract below is loaded through the adapter
override variables and must satisfy every case, proving the normalisers,
comparators and case data agree. Comparators are additionally tested against
wrong values in `harness.test.mjs` / `test_harness.py`, so an incorrect result
cannot pass.

## Current results (repository working tree)

Measured with Node 22.14.0 against the chemistry modules in `app/js/core`
(Python 3.12.14 for the optional mirror):

- JavaScript unit suite: **221 tests, 221 passed, 0 failed, 0 skipped**
  (`node --test tests/js/*.test.mjs`); the suite runs without a Python
  interpreter.
- Conformance matrix through the JavaScript adapters:
  **175/175 JavaScript cases passed**, **165/165 Python cases passed**,
  **177/177 distinct cases passed**, 0 failed, 0 pending, 0 xfail, 0 xpass.
- `node scripts/run_acceptance.mjs --strict`: unit suite OK (221/221), matrix
  all pass, 0 pending, exit status 0.
- Optional Python mirror: 209 unit tests OK; `python3 scripts/run_acceptance.py
  --strict` reports Python 165/165 and JavaScript 175/175, 0 pending.

Capabilities wired to the application modules by the JavaScript adapters:

- `parseFormula` (20 cases) and `balanceEquation` (18) through
  `app/js/core/chemistry.js`.
- `molarMass` (13) and `percentComposition` (8) through
  `app/js/core/chem_molar_mass.js`.
- `solutions` (10) through `app/js/core/chem_solutions.js`.
- `gasLaw` (15) through `app/js/core/gaslaws.js`.
- `empiricalFormula` (6), `molecularFormula` (3), `hydrateFormula` (2),
  `stoichiometry` (5), `percentYield` (2), `pH` (9), `oxidationStates` (21),
  `electrochemistry` (6), `thermochemistry` (6), `predictProducts` (16) and
  `netIonic` (3) through `app/js/core/chemistry-engine.js` (with
  `app/js/core/empirical.js` and `app/js/core/acids_bases.js` where exported).
- `notation` (12 JavaScript cases, 2 Python cases), including AST script
  slots, LaTeX, OMML and layout geometry for `Fe2+`, `SO4^2-`, `MnO4^-`,
  `\ce{MnO4^-}` and `CuSO4·5H2O`, through `app/js/core/chemistry.js` with
  `latex.js`, `ast.js`, `omml.js`, `layout.js` and `metrics.js`.

No capability is pending in the current tree. Adapters still report a missing
export as `pending` and never as a pass, so a capability that is removed or
renamed shows up in the matrix immediately; `--strict` turns pending cases
into a non-zero exit.

The case data also supports `knownFault` / `knownFaultLanguages` flags for
tracking a documented product fault without blocking a suite; the runner
reports those as `xfail` and reports a fixed one as `xpass`. No current case
needs the flag, and the mechanism is exercised by the harness and adapter
tests.

## Conformance contract

Capabilities are discovered by name on the application's modules. A candidate
export may return a direct value or a wrapper object; the adapter normalises
the common shapes listed. If no export is found the case is `pending`.

| Capability | Exports tried (JS / Python) | Input | Accepted result |
|---|---|---|---|
| `parseFormula` | `parseFormula`, `parseChemFormula` / `parse_formula` | `{formula}` | `{elements, charge}` |
| `balanceEquation` | `balanceEquation`, `balanceChemicalEquation` / `balance_equation` | `{equation}` | string or `{equation}` |
| `molarMass` | `molarMass`, `molar_mass` / `molar_mass` | `{formula}` | number or `{value, formatted}` |
| `percentComposition` | `percentComposition`, `percent_composition` | `{formula}` | `{elements: {El: percent}}`, flat map, or `[{element, percent}]` |
| `empiricalFormula` | `empiricalFormula` / `empirical_formula` | `{percent}` or `{masses}` or `{combustion}` | string or `{formula}` |
| `molecularFormula` | `molecularFormula` / `molecular_formula` | `{empirical, molarMass}` | string or `{formula}` |
| `hydrateFormula` | `hydrateFormula`, `hydrateFromMassLoss` / `hydrate_formula` | `{anhydrousFormula, anhydrousMass, waterMass}` | string or `{formula}` |
| `predictProducts` | `predictProducts`, `predictReaction` / `predict_products` | `{reactants, condition?}` | `{equation, type}` or `{noReaction: true}` or string |
| `netIonic` | `netIonic`, `netIonicEquation` / `net_ionic` | `{equation}` | string or `{equation}` |
| `oxidationStates` | `oxidationStates`, `assignOxidationStates` / `oxidation_states` | `{formula}` | `{El: state}`, `{states: …}`, or `[{element, oxidationState}]` |
| `stoichiometry` | `stoichiometry` | `{equation, given}` | `{limiting, products, excess}` (products/excess array or map) |
| `percentYield` | `percentYield` / `percent_yield` | `{actual, theoretical}` | number or `{percent}` |
| `gasLaw` | `idealGas`, `molarVolume`, `combinedGasLaw`, `gasDensity`, `molarMassFromDensity`, `graham`, `dalton`, `convertPressure`, `convertVolume`, `convertTemperature` | `{kind, …}` | solved-variable object, `{value}`, or number |
| `solutions` | `dilution`, `molarityFromMass`, `molarityFromMassPercent`, `mixSolutions`, `molality`, `massPercent`, `moleFraction`, `ppm` | `{kind, …}` | `{C1,V1,C2,V2}` for dilution, otherwise `{value}` or number |
| `pH` | `strongAcidPH`, `strongBasePH`, `weakAcidPH`, `weakBasePH`, `bufferPH`, `titrationStrong` | `{kind, …}` | `{pH}` or number |
| `electrochemistry` | `eCell`, `nernst`, `faraday` | `{kind, …}` | `{value}` or number |
| `thermochemistry` | `hess`, `qCalorimetry`, `gibbs`, `equilibriumFromGibbs`, `gibbsFromK`, `cellPotentialFromGibbs` | `{kind, …}` | `{value}` or number |
| `notation` | `formulaCharge`, `formulaLatex`, `formulaScript`, `formulaOmml`, `formulaLayout` (fallback: `app/js/core/{chemistry,latex,ast,omml,layout,metrics}.js`) | `{kind, formula}` | `{charge}`, `{latex}`, `{sup, sub}`, `{omml}`, `{ops: [{text, y}]}` |

Snake_case aliases (e.g. `molar_mass`, `strong_acid_ph`, `gas_density`) are
accepted for every capability as well; the adapter tables list the exact names
tried. Adapters call the export with the input object first and fall back to
positional arguments, so both object-style and classic positional engines work.
`parseFormula`, `molarMass` and `percentComposition` receive the formula string
(from `input.formula`); the other capabilities receive the case input object.
A module that fails to import is named in the pending reason instead of being
hidden.

### Wiring an integrated engine

1. **Auto-discovery.** The adapters load the existing chemistry modules
   (`app/js/core/chemistry.js`, `latex.js`, `ast.js`, `omml.js`, `layout.js`,
   `metrics.js`; `equation_editor/chemistry.py`) and the integrated engines
   (`app/js/core/chem_molar_mass.js`, `chem_solutions.js`, `gaslaws.js`;
   `equation_editor/chem_molar_mass.py`, `chem_solutions.py`, `gaslaws.py`).
   Additional candidates (`app/js/core/chemistry-engine.js`, `chemistry_calc.js`,
   `chemistry-calc.js`, `chem-engine.js`, `chemcalc.js`,
   `chemistry-calc-core.js`; `equation_editor/chemistry_calc.py`,
   `chemistry_engine.py`, `chem_engine.py`, `chemistry_advanced.py`) are loaded
   when present. Set `FORMULARLY_CHEM_JS` / `FORMULARLY_CHEM_PY` to a
   comma-separated list of modules or `.py`/`.js` file paths to override; an
   explicit override wins for names it exports.
2. **Or edit the alias tables.** `src/adapters.js` and `src/adapters.py` keep
   the candidate export names in one place per capability. Add the integrated
   engine's names there if they differ.
3. **Expected shapes.** The normalised shapes above are what the comparators
   expect. For example, molar mass should return `{value, formatted}` where
   `formatted` uses 5 significant figures and ` g/mol` (18.015, 58.44,
   100.09); equation strings may use `->` or `→` and ASCII or Unicode charges,
   because comparison canonicalises arrows, superscripts/subscripts, spaces and
   braces. Solver-style results `{ok: true, value, ...}` are unwrapped and
   `{ok: false, error}` is reported as a failure; the gas-law adapter passes
   `{value, unit}` quantities and requests atm/L/K outputs from the unit-aware
   gas engine.
4. **Running from the repository.** Run
   `node tests/chemistry_acceptance/scripts/run_acceptance.mjs --strict` from
   the repository root. The adapters find the repository root by walking up to
   `app/js/core/chemistry.js` (override with `FORMULARLY_ROOT`). The individual
   suites also work from the repository root:
   `node --test tests/chemistry_acceptance/tests/js/*.test.mjs` and
   `node tests/chemistry_acceptance/scripts/report.mjs`. The `npm test` script
   in `tests/chemistry_acceptance/package.json` runs the seven JavaScript unit
   suites. The Python mirror suites run with
   `python3 -m unittest discover -s tests/chemistry_acceptance/tests/py -p "test_*.py"`.

## Reference data, sources and licences

The oracle data is compiled from public scientific reference values; facts are
not copyrightable and the values are redistributable. The pack itself is
released under the project's MIT licence.

- **Standard atomic weights** — IUPAC/CIAAW, *Standard Atomic Weights of the
  Elements 2021* (abridged values), <https://ciaaw.org/atomic-weights.htm>.
  Examples: H 1.008, C 12.011, N 14.007, O 15.999, Na 22.990, Cl 35.45,
  Ca 40.078, Cu 63.546. Elements without a standard atomic weight (Tc, Pm and
  the transuranic elements) use their conventional mass number.
- **Physical constants** — CODATA 2018: R = 8.314462618 J·mol⁻¹·K⁻¹,
  R = 0.082057366 L·atm·mol⁻¹·K⁻¹, F = 96485.33212 C·mol⁻¹.
- **Standard reduction potentials** — CRC Handbook of Chemistry and Physics
  (95th ed.), conventional E° values vs SHE at 25 °C (e.g. Cu²⁺/Cu +0.34 V,
  Zn²⁺/Zn −0.76 V, Ag⁺/Ag +0.80 V).
- **Acid dissociation constants** — common CRC/NIST Chemistry WebBook values at
  25 °C: acetic acid Ka = 1.8×10⁻⁵, NH₃ Kb = 1.8×10⁻⁵.
- **van der Waals constants** — CRC Handbook conventional values for He, H₂,
  N₂, O₂, CH₄, CO₂, H₂O and NH₃.

## Scope notes

- The comparison rules intentionally accept equivalent notation: `→`/`->`,
  `Fe²⁺`/`Fe^{2+}`/`Fe2+`, `CuSO4·5H2O`/`CuSO4.5H2O`, spacing differences,
  and reaction-type synonyms such as neutralisation/neutralization and
  single replacement/single displacement. Coefficient, state-symbol and charge
  differences are still failures.
- Known faults are explicit (`xfail`) rather than skips, and pending
  capabilities are reported per language, so an unwired capability can never
  look like a pass. `--strict` turns pending cases into a non-zero exit.
- Out of scope for this pack: the mathematics acceptance checks, browser
  interaction/accessibility checks (keyboard, drag-and-drop, dark mode), and
  the docx/pptx export pipeline; those belong to the end-to-end browser and
  document tests. The `\ce` reason string for Word/PowerPoint is a document
  export concern and is not exercised here. Regenerate the data files with
  `python3 scripts/generate_cases.py` and `python3 scripts/build_cases.py`
  after editing their source lists.

Regenerate data after editing `scripts/generate_cases.py` or
`scripts/build_cases.py`; both are deterministic and verified by checksum.
