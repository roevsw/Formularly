# Calculator tools data notes

`equation_editor/calculator_tools.py` embeds small factual tables so the
calculator and chemistry API works offline. This note records where the values
come from and how they are rounded.

## Atomic weights

- **Source:** IUPAC / CIAAW, *Abridged Standard Atomic Weights 2024*, based on
  the *Atomic Weights 2021* report (Prohaska et al., *Pure Appl. Chem.* 94
  (2022) 573–600) and the 2024 revisions for Gd, Lu and Zr.
  <https://ciaaw.org/abridged-atomic-weights.htm>
- **Convention:** five-significant-figure abridged values; H = 1.008,
  C = 12.011, N = 14.007, O = 15.999, Na = 22.98976928, Cl = 35.45,
  Ca = 40.078. Elements without a standard atomic weight (Tc, Pm, Po–Ac,
  Np–Og) use the mass number of a long-lived isotope. Values are facts and are
  redistributed with attribution to IUPAC/CIAAW.
- **Reproduces:** H₂O = 18.015 g/mol, NaCl = 58.44 g/mol, CaCO₃ = 100.086 →
  100.09 g/mol, H₂O composition H 11.19 % / O 88.81 %.

## Physical constants

- **Source:** CODATA 2018 (Tiesinga et al., *Rev. Mod. Phys.* 93, 025010
  (2021)) and the 2019 SI defining constants: c = 299 792 458 m/s,
  h = 6.626 070 15 × 10⁻³⁴ J·s, e = 1.602 176 634 × 10⁻¹⁹ C,
  k_B = 1.380 649 × 10⁻²³ J/K, N_A = 6.022 140 76 × 10²³ mol⁻¹,
  R = 8.314 462 618 153 24 J·mol⁻¹·K⁻¹, R = 0.082 057 366 080 960
  L·atm·mol⁻¹·K⁻¹, F = 96 485.332 12 C·mol⁻¹.
- Standard atmosphere 101 325 Pa and standard molar volume 22.413 969 5 L/mol
  at 273.15 K and 1 atm follow from these definitions.

## Acid–base constants

- Ka/Kb values are common 25 °C textbook values (acetic acid 1.8 × 10⁻⁵,
  HF 6.8 × 10⁻⁴, HNO₂ 4.5 × 10⁻⁴, HCN 6.2 × 10⁻¹⁰, formic acid 1.8 × 10⁻⁴,
  benzoic acid 6.5 × 10⁻⁵, HOCl 3.0 × 10⁻⁸, H₂CO₃ 4.3 × 10⁻⁷,
  H₂S 9.1 × 10⁻⁸, H₃PO₄ 7.1 × 10⁻³, H₂SO₃ 1.5 × 10⁻², oxalic acid
  5.9 × 10⁻²; NH₃ 1.8 × 10⁻⁵, methylamine 4.4 × 10⁻⁴,
  ethylamine 5.6 × 10⁻⁴, pyridine 1.7 × 10⁻⁹, aniline 4.3 × 10⁻¹⁰).
  Callers can override every value with `ka`/`kb`/`pka`/`pkb`.
- Weak-acid and weak-base pH results use the exact quadratic
  x² + Kx − KC = 0. The √(KC) approximation is reported separately as
  `approximation_ph` with `approximation_valid`.

## Standard electrode potentials

- Reduction potentials at 298.15 K vs SHE in volts, common textbook values
  (CRC Handbook of Chemistry and Physics, 97th ed., section 5): Li⁺/Li −3.04,
  K⁺/K −2.93, Ca²⁺/Ca −2.87, Na⁺/Na −2.71, Mg²⁺/Mg −2.37, Al³⁺/Al −1.66,
  Zn²⁺/Zn −0.76, Cr³⁺/Cr −0.74, Fe²⁺/Fe −0.44, Ni²⁺/Ni −0.25,
  Sn²⁺/Sn −0.14, Pb²⁺/Pb −0.13, H⁺/H₂ 0.00, Cu²⁺/Cu +0.34, I₂/I⁻ +0.54,
  Fe³⁺/Fe²⁺ +0.77, Ag⁺/Ag +0.80, Hg²⁺/Hg +0.85, Br₂/Br⁻ +1.07,
  O₂/H₂O +1.23, Cr₂O₇²⁻/Cr³⁺ +1.33, Cl₂/Cl⁻ +1.36, Au³⁺/Au +1.50,
  MnO₄⁻/Mn²⁺ +1.51, S₂O₈²⁻/SO₄²⁻ +2.01, F₂/F⁻ +2.87.

## Standard formation enthalpies

- ΔH°f at 298.15 K in kJ/mol (CRC Handbook / NIST Chemistry WebBook common
  values): H₂O(l) −285.83, H₂O(g) −241.82, H₂O₂(l) −187.78, CO₂(g) −393.51,
  CO(g) −110.53, CH₄(g) −74.81, C₂H₆(g) −84.68, C₂H₄(g) +52.4,
  C₂H₂(g) +226.73, C₃H₈(g) −103.85, C₂H₅OH(l) −277.69, CH₃OH(l) −238.66,
  C₆H₁₂O₆(s) −1273.3, NH₃(g) −45.90, NH₄Cl(s) −314.43, NO(g) +90.25,
  NO₂(g) +33.18, N₂O₄(g) +9.16, HNO₃(l) −174.10, HCl(g) −92.31,
  HBr(g) −36.40, HI(g) +26.48, HF(g) −273.3, SO₂(g) −296.83,
  SO₃(g) −395.72, H₂S(g) −20.63, H₂SO₄(l) −814.0, NaCl(s) −411.15,
  KCl(s) −436.68, NaOH(s) −425.61, KOH(s) −424.76, CaCO₃(s) −1206.9,
  CaO(s) −635.09, Ca(OH)₂(s) −986.09, MgO(s) −601.60, MgCO₃(s) −1095.8,
  Al₂O₃(s) −1675.7, Fe₂O₃(s) −824.2, Fe₃O₄(s) −1118.4, CuO(s) −157.3,
  Cu₂O(s) −168.6, ZnO(s) −350.46, PbO(s) −217.3, PbO₂(s) −277.4,
  KClO₃(s) −397.7, KMnO₄(s) −813.4, Na₂CO₃(s) −1130.7,
  NaHCO₃(s) −950.8, AgCl(s) −127.01, AgNO₃(s) −124.39; elements in their
  standard states 0. Missing compounds return `missing_data`; callers can
  supply `formation_enthalpies`.

## Oxidation-state and solubility rules

- Oxidation states follow the usual electronegativity and charge rules:
  F = −1, O = −2 (peroxides −1, OF₂ +2), H = +1 (metal hydrides −1),
  group 1/2/3 and common transition-metal states, then the remaining element
  is solved so the sum equals the species charge. Fractional averages are
  reported for mixed-valence solids such as Fe₃O₄.
- Solubility rules: group 1 and ammonium salts soluble; nitrates, acetates,
  chlorates and perchlorates soluble; chlorides/bromides/iodides soluble except
  Ag, Pb and Hg(I); sulfates soluble except Ba, Pb, Ag, Ca and Sr;
  carbonates, phosphates, sulfites, sulfides, chromates and most hydroxides
  insoluble except with group 1 or ammonium (Ca(OH)₂, Sr(OH)₂ and Ba(OH)₂ are
  treated as soluble bases). These are standard textbook rules; borderline
  compounds are labelled with medium certainty where relevant.
