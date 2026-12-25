# Data notes: atomic weights and nuclide masses

The molar-mass module uses two small JSON tables in `data/`. Both are plain
numeric reference data and carry their citation, access date and licence note
inside the file.

## Standard atomic weights — `data/atomic_weights.json`

Primary source: the Commission on Isotopic Abundances and Atomic Weights
(CIAAW) of IUPAC.

- **Standard atomic weights 2021**, including the 2024 revisions for gadolinium,
  lutetium and zirconium: <https://ciaaw.org/atomic-weights.htm> (accessed
  2026-12-21).
- **Abridged standard atomic weights 2024** (quoted to five significant
  figures): <https://ciaaw.org/abridged-atomic-weights.htm> (accessed
  2026-12-21).
- **Conventional atomic weights** for elements whose standard atomic weight is
  an interval, from the IUPAC Technical Report *Atomic weights of the elements
  2021*: Prohaska, T., Irrgeher, J., Benefield, J., Böhlke, J.K., Chesson,
  L.A., Coplen, T.B., Ding, T., Dunn, P.J.H., Gröning, M., Holden, N.E.,
  Meijer, H.A.J., Moossen, H., Possolo, A., Takahashi, Y., Vogl, J., Walczyk,
  T., Wang, J., Wieser, M.E., Yoneda, S., Zhu, X.-K., Meija, J. (2022).
  *Standard atomic weights of the elements 2021 (IUPAC Technical Report).*
  Pure and Applied Chemistry **94**(5), 573–600.
  DOI: <https://doi.org/10.1515/pac-2019-0603>.
- **Elements without a standard atomic weight** (Tc, Pm, Po–Ac, Np–Og): the
  mass number of the longest-lived isotope is used as the molar-mass value,
  following the CIAAW radioactive-elements compilation at
  <https://ciaaw.org/radioactive-elements.htm> (accessed 2026-12-21). That
  table reproduces *The Nubase2026 Evaluation of Fundamental Nuclear Physics
  Properties* (Kondev et al., Chinese Physics C 50 (2026) 120001,
  <https://doi.org/10.1088/1674-1137/aebced>), which lists Tc-97 and Tc-98 as
  comparably long-lived; the commonly tabulated mass number 98 is used for Tc.
  Superheavy elements follow the same compilation (Mc 286, Og 295).

### Values used for calculations

The `weight` field is the value used for every calculation:

| Z | Element | Conventional / abridged value | Standard atomic weight (2024 table) |
|---|---|---|---|
| 1 | H | 1.008 | [1.00784, 1.00811] |
| 6 | C | 12.011 | [12.0096, 12.0116] |
| 8 | O | 15.999 | [15.99903, 15.99977] |
| 11 | Na | 22.990 | 22.98976928(2) |
| 17 | Cl | 35.45 | [35.446, 35.457] |
| 20 | Ca | 40.078 | 40.078(4) |

The conventional single values are used for the fourteen interval elements
(H, Li, B, C, N, O, Mg, Si, S, Cl, Ar, Br, Tl, Pb); all other elements use the
CIAAW abridged value (five significant figures). This keeps the arithmetic
transparent and reproduces the accepted results:

- H₂O = 2 × 1.008 + 15.999 = 18.015 g/mol
- NaCl = 22.990 + 35.45 = 58.44 g/mol
- CaCO₃ = 40.078 + 12.011 + 3 × 15.999 = 100.086 → 100.09 g/mol
- H₂O composition: H = 2.016 / 18.015 = 11.19 %, O = 15.999 / 18.015 = 88.81 %

Each element entry keeps more than the calculation value:

| Field | Meaning |
|---|---|
| `Z`, `symbol`, `name` | atomic number, element symbol, English name (US spelling) |
| `weight` | exact decimal string used for molar-mass arithmetic |
| `standardWeight` | value as published by CIAAW 2021/2024 (interval or `value(uncertainty)`) |
| `interval` | `[low, high]` for the fourteen interval elements, else `null` |
| `uncertainty` | standard uncertainty from the published parentheses, else `null` |
| `abridged` | CIAAW abridged 2024 value (five significant figures) |
| `abridgedUncertainty` | uncertainty printed in the abridged table |
| `radioactive` | `true` when no standard atomic weight exists |

## Nuclide masses — `data/isotope_masses.json`

Source: NIST Physical Measurement Laboratory, *Atomic Weights and Isotopic
Compositions* (Standard Reference Database 144),
<https://physics.nist.gov/cgi-bin/Compositions/stand_alone.pl> (accessed
2026-12-21). Relative atomic masses and representative isotopic compositions
are reproduced as strings.

The table covers 20 common elements (52 nuclides): H, He, Li, B, C, N, O, F,
Na, Mg, P, S, Cl, K, Ca, Fe, Cu, Br, I and U. A nuclide outside this table
still parses (for example `^99Tc`) and its mass number is used as an
approximate molar mass; the result then sets `approximateIsotopes: true` and
adds a warning instead of silently treating the value as exact.

## Electron molar mass

Only a literal `e-` term uses the electron molar mass, 0.000548579909065 g/mol,
derived from the CODATA 2018 recommended electron mass (9.1093837015 × 10⁻³¹
kg) and the exact SI Avogadro constant (6.02214076 × 10²³ mol⁻¹). As is
conventional in chemistry, ionic charge alone does not change a species' molar
mass (for example Fe³⁺ and Fe have the same computed molar mass).

## Licence and attribution

- **CIAAW / IUPAC**: numerical atomic-weight data are published for free use;
  redistribute with attribution to CIAAW and the IUPAC Technical Report above.
  The CIAAW site requests that the Commission be acknowledged.
- **NIST**: data produced by the U.S. Government are in the public domain
  (17 U.S.C. §105) and may be redistributed; attribution is given here.
- **CODATA**: recommended physical constants are freely available for use with
  attribution.

Suggested text for `THIRD_PARTY_NOTICES.md`:

> **Atomic weights** — Standard atomic weights and conventional atomic weights
> from the IUPAC Commission on Isotopic Abundances and Atomic Weights (CIAAW),
> *Standard atomic weights of the elements 2021* (Prohaska et al., Pure Appl.
> Chem. 94(5), 573–600, 2022, DOI 10.1515/pac-2019-0603), including the 2024
> revisions and the Abridged Standard Atomic Weights 2024
> (<https://ciaaw.org/atomic-weights.htm>, <https://ciaaw.org/abridged-atomic-weights.htm>).
> **Nuclide masses** — NIST Physical Measurement Laboratory, *Atomic Weights
> and Isotopic Compositions*, Standard Reference Database 144
> (<https://physics.nist.gov/cgi-bin/Compositions/stand_alone.pl>), public
> domain. **Electron molar mass** — CODATA 2018 recommended values.

## Agreement with the application element table

The application ships its own element database in `app/data/elements.json`
(loaded by `app/js/core/elements.js` and `equation_editor/elements.py`). Its
atomic-weight fields are generated from `data/atomic_weights.json`, so molar
masses computed from either table are identical. The canonical table also
holds the CIAAW publication details (intervals, standard uncertainties,
abridged values, display strings and footnote markers) that the general
element table references.

The canonical values for the elements without a standard atomic weight are
Tc 98, Mc 286 and Og 295, matching the CIAAW radioactive-elements
compilation described above. Every view uses those values.

## Maintenance

`data/atomic_weights.json` is the single source of truth for atomic weights.
The other atomic-weight files are generated from it; edit the canonical table
and re-run:

```sh
python3 scripts/build_atomic_weight_views.py
python3 scripts/build_atomic_weight_views.py --check
```

Generated views:

- `data/atomic-weights.json` and `data/stoichiometry-atomic-weights.json`
  (compact tables with exact decimal strings);
- `data/empirical-atomic-weights.json` (numeric weights for the empirical
  formula module);
- the atomic-weight fields of `app/data/elements.json` and
  `app/data/periodic-table-elements.json`;
- `app/js/core/atomic-weights-data.js` (shared browser table, imported by
  `chem-calculator.js`, `empirical.js`, `stoichiometry/atomic-weights.js` and
  `chem_solutions.js`);
- `app/js/core/chem_atomic_weights.js`, `app/js/core/elements-data.js`,
  `app/js/ui/periodic-table-data.js` and `app/js/core/element-picker-data.js`.

The Python chemistry modules (`equation_editor/atomic_weights.py`) load the
canonical JSON directly and share it with `calculator_tools.py`,
`empirical.py`, `stoichiometry.py` and `chem_solutions.py`. The individual
builder scripts (`build_elements_data.py`, `build_periodic_table_data.py`,
`build_atomic_weights_js.py`) remain usable on their own and are called by
`build_atomic_weight_views.py`; each accepts `--check`.

`tests/test_atomic_weights.py` and `tests/js/atomic-weights.test.mjs` check
that every view and consumer agrees with the canonical table and that the
generated files are current, so the two runtimes always share identical
numbers.
