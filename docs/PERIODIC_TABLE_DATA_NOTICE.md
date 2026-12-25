## Periodic table data

`app/data/elements.json` is the canonical element database.  The browser
components and the Python service read views generated from it by
`scripts/build_periodic_table_data.py`: `app/js/core/periodic-table-records.js`
(picker records plus the compact periodic-table projection),
`app/js/ui/periodic-table-data.js` (re-export of the generated records) and
`app/data/periodic-table-elements.json` (the Python service view).  The
workspace element picker and the calculator's periodic-table modal both mount
the same `ElementPicker` component from `app/js/ui/element-picker.js`.

- **Standard atomic weights** — IUPAC/CIAAW *Standard Atomic Weights 2024*
  (abridged; based on the Atomic Weights 2021 report, including the 2024
  revisions for gadolinium, lutetium and zirconium),
  <https://ciaaw.org/abridged-atomic-weights.htm> and
  <https://ciaaw.org/atomic-weights.htm>. © IUPAC/CIAAW; public reference
  values, used with attribution. Hydrogen is written `1.008` to match the
  calculator's reference values; interval values and mass numbers of
  longest-lived isotopes are recorded as described in the dataset metadata.
- **Electronegativity** — Pauling scale values as compiled in the *CRC
  Handbook of Chemistry and Physics* and the IUPAC periodic table; `null`
  where no value is tabulated.
- **Electron configurations** — NIST Atomic Spectra Database ground-state
  configurations (public data) and published predictions for elements without
  measured values (Z ≥ 104 and lawrencium).
- **Oxidation states** — frequently observed states as tabulated by IUPAC and
  the CRC Handbook.
- **Arrangement** — categories, periods, groups, blocks and states follow the
  standard IUPAC periodic table.

The compiled dataset, the JavaScript and Python modules, and the surrounding
code are distributed under Formularly's MIT licence. The numerical values are
facts compiled from public reference tables; no third-party code or assets
are bundled.
