#!/usr/bin/env python3
"""Generate acceptance/formulas.json deterministically.

The generated list exercises the formula parsers in both languages: nested
groups, brackets, hydrates, charges and straightforward formulas. Run from the
pack root:

    python3 scripts/generate_cases.py
"""
from __future__ import annotations

import json
import random
import sys
from pathlib import Path

PACK = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PACK / 'src'))
import oracle  # noqa: E402

CURATED = [
    # Core and everyday compounds
    'H2O', 'CO2', 'NaCl', 'CaCO3', 'NH3', 'CH4', 'O2', 'H2', 'N2', 'Cl2',
    'H2SO4', 'HCl', 'HNO3', 'H3PO4', 'CH3COOH', 'C2H5OH', 'C6H12O6',
    'C3H8', 'C8H18', 'C4H10', 'H2O2', 'NaHCO3', 'Na2CO3', 'KOH', 'NaOH',
    'Ca(OH)2', 'Al(OH)3', 'Mg(OH)2', 'Fe(OH)3', 'Cu(OH)2', 'ZnCl2',
    'Fe2O3', 'Fe3O4', 'Al2O3', 'SiO2', 'MnO2', 'KMnO4', 'K2Cr2O7',
    'KClO3', 'Na2S2O3', 'Na2B4O7', 'Ca3(PO4)2', 'Al2(SO4)3', 'KAl(SO4)2',
    'MgSO4', 'CuSO4', 'BaSO4', 'AgNO3', 'Pb(NO3)2', 'Fe(NO3)3',
    'Na2SO4', 'Na3PO4', 'CaCl2', 'NH4NO3', 'NH4Cl', '(NH4)2SO4',
    '(NH4)2CO3', 'NaCH3COO', 'P2O5', 'P4O10', 'SO3', 'SO2', 'NO2', 'N2O4',
    'SF6', 'PCl3', 'PCl5', 'BF3', 'XeF4', 'K4[Fe(CN)6]', 'K3[Fe(CN)6]',
    'Ca(HCO3)2', 'Mg(NO3)2', 'CaSO4', 'BaCl2', 'AgCl', 'AgBr', 'AgI', 'KI',
    'KBr', 'NaF', 'Li2O', 'BeCl2', 'B2O3', 'CsCl', 'Sr(NO3)2', 'Ba(OH)2',
    # Hydrates
    'CuSO4·5H2O', 'CuSO4.5H2O', 'MgSO4·7H2O', 'BaCl2·2H2O', 'CoCl2·6H2O',
    'CaSO4·2H2O', 'Na2CO3·10H2O', 'Na2B4O7·10H2O', 'Al2(SO4)3·18H2O',
    'FeSO4·7H2O', 'ZnSO4·7H2O', 'MgCl2·6H2O', 'SrCl2·6H2O',
    # Ions and charge notations
    'Fe2+', 'Fe^2+', 'Fe^{2+}', 'Fe3+', 'Fe^{3+}', 'Cu2+', 'Al3+', 'Ca2+',
    'Mg2+', 'Na+', 'K+', 'Ag+', 'Zn2+', 'H+', 'H3O+', 'Cl-', 'Br-', 'I-',
    'OH-', 'CN-', 'SCN-', 'NO3-', 'NO2-', 'HCO3-', 'HSO4-', 'CH3COO-',
    'ClO3-', 'ClO4-', 'MnO4-', 'MnO4^-', 'MnO4^{2-}', 'SO4^2-', 'SO4^{2-}',
    'CO3^2-', 'SO3^2-', 'CrO4^2-', 'Cr2O7^2-', 'C2O4^2-', 'S2O3^2-',
    'PO4^3-', 'N3-', 'O2^-', 'O2-', 'Hg2^2+', '[Fe(CN)6]^3-',
    '[Fe(CN)6]^{3-}', '[Cu(NH3)4]^2+', '[Ag(NH3)2]^+', 'NH4+', 'PH4+',
    # Wrappers, states, isotopes
    '\\ce{H2SO4}', '\\ce{MnO4^-}', 'H2O(l)', 'CO2(g)', 'NaCl(s)',
    'AgCl(s)', 'BaSO4(s)', 'C2H5OH(l)', '^{238}U', '^{14}_{6}C',
    '^{235}UF6', '2H2O', '3CO2',
]

CATIONS = ['H', 'Li', 'Na', 'K', 'Mg', 'Ca', 'Ba', 'Al', 'Zn', 'Fe', 'Cu', 'Ag', 'NH4']
ANION_GROUPS = ['OH', 'NO3', 'SO4', 'CO3', 'PO4', 'CH3COO', 'ClO3', 'ClO4', 'HCO3', 'CN', 'MnO4']
SIMPLE_ANIONS = ['Cl', 'Br', 'I', 'F', 'O', 'S']
NEUTRALS = [
    'H2O', 'CO2', 'NH3', 'CH4', 'C2H6', 'C3H8', 'C4H10', 'C5H12', 'C6H14',
    'C2H4', 'C2H2', 'C6H6', 'C6H12O6', 'C12H22O11', 'CH3OH', 'C2H5OH',
    'C3H7OH', 'CH3COOH', 'HCOOH', 'H2C2O4', 'H2CO3', 'H2SO3', 'H2SO4',
    'HNO2', 'HNO3', 'H3PO4', 'HClO', 'HClO3', 'HClO4', 'HBr', 'HI', 'HF',
    'H2S', 'H2O2', 'N2O', 'NO', 'NO2', 'N2O3', 'N2O4', 'N2O5', 'SO2', 'SO3',
    'P4O10', 'P2O5', 'SiO2', 'B2O3', 'Al2O3', 'Fe2O3', 'Fe3O4', 'MnO2',
    'MnO', 'Cr2O3', 'V2O5', 'CaO', 'MgO', 'Na2O', 'Na2O2', 'K2O', 'ZnO',
    'CuO', 'Cu2O', 'Ag2O', 'PbO', 'PbO2', 'SnO2', 'TiO2', 'ZrO2',
    'SF6', 'SF4', 'PCl3', 'PCl5', 'PBr3', 'BF3', 'BCl3', 'SiCl4', 'CCl4',
    'CHCl3', 'CH2Cl2', 'CS2', 'COS', 'HCN', 'NH4NO3', 'NH4Cl', 'NaCl',
    'KCl', 'KBr', 'KI', 'NaF', 'CaCl2', 'MgCl2', 'BaCl2', 'AlCl3', 'FeCl3',
    'FeCl2', 'CuCl2', 'ZnCl2', 'AgCl', 'AgBr', 'AgI', 'CaCO3', 'Na2CO3',
    'K2CO3', 'NaHCO3', 'KHCO3', 'MgSO4', 'CuSO4', 'ZnSO4', 'FeSO4',
    'Al2(SO4)3', 'KAl(SO4)2', 'Na2SO4', 'BaSO4', 'PbSO4', 'CaSO4',
    'KMnO4', 'K2Cr2O7', 'K2CrO4', 'Na2S2O3', 'Na2B4O7', 'KClO3', 'KClO4',
    'Na3PO4', 'Ca3(PO4)2', 'NaNO3', 'KNO3', 'AgNO3', 'Pb(NO3)2',
    'Cu(NO3)2', 'Fe(NO3)3', 'Mg(NO3)2', 'Ca(NO3)2', 'NH4NO2',
    '(NH4)2SO4', '(NH4)2CO3', '(NH4)3PO4', 'K4[Fe(CN)6]', 'K3[Fe(CN)6]',
    'Ca(HCO3)2', 'Mg(OH)2', 'Al(OH)3', 'Fe(OH)3', 'Cu(OH)2', 'Zn(OH)2',
]


def build_formulas() -> dict:
    rng = random.Random(20240601)
    formulas = list(CURATED)
    seen = set(formulas)

    def add(text: str) -> None:
        if text not in seen:
            seen.add(text)
            formulas.append(text)

    # Formula for a cation c with charge zc and anion a with charge za: c_{za/g} a_{zc/g}
    from math import gcd

    def combine(cat: str, zc: int, an: str, za: int) -> str:
        g = gcd(zc, za)
        nc, na = za // g, zc // g
        if nc == 1:
            cpart = cat
        else:
            cpart = f'({cat}){nc}' if len(cat) > 1 else f'{cat}{nc}'
        if na == 1:
            apart = an
        else:
            apart = f'({an}){na}' if len(an) > 1 else f'{an}{na}'
        return cpart + apart

    cation_charges = {'H': 1, 'Li': 1, 'Na': 1, 'K': 1, 'Ag': 1, 'NH4': 1,
                      'Mg': 2, 'Ca': 2, 'Ba': 2, 'Zn': 2, 'Fe': 2, 'Cu': 2,
                      'Al': 3, 'Fe': 3}
    anion_charges = {'Cl': 1, 'Br': 1, 'I': 1, 'F': 1, 'OH': 1, 'NO3': 1,
                     'CH3COO': 1, 'ClO3': 1, 'ClO4': 1, 'HCO3': 1, 'CN': 1,
                     'MnO4': 1, 'SO4': 2, 'CO3': 2, 'CrO4': 2, 'Cr2O7': 2,
                     'S2O3': 2, 'PO4': 3}
    # Systematic salt grid (covers nested groups).
    for _ in range(70):
        cat = rng.choice(CATIONS)
        zc = cation_charges.get(cat, 1)
        if cat == 'Fe' and rng.random() < 0.5:
            zc = 3
        an = rng.choice(ANION_GROUPS + SIMPLE_ANIONS)
        za = anion_charges.get(an, 1)
        f = combine(cat, zc, an, za)
        add(f)

    # Hydrates from a handful of anhydrous salts with 1..10 waters.
    for base in ['CuSO4', 'MgSO4', 'CaSO4', 'Na2CO3', 'BaCl2', 'CoCl2', 'FeSO4',
                 'ZnSO4', 'MgCl2', 'SrCl2', 'Na2B4O7', 'Al2(SO4)3', 'CaCl2']:
        n = rng.choice([1, 2, 3, 5, 6, 7, 10])
        add(f'{base}·{n}H2O' if n > 1 else f'{base}·H2O')

    # Random nested neutral formulas assembled from two groups.
    for _ in range(40):
        a = rng.choice(NEUTRALS)
        b = rng.choice(['H2O', 'H2O', 'H2O', 'CO2', 'NH3'])
        n = rng.choice([1, 2, 3])
        if n == 1:
            add(f'{a}·{b}')
        else:
            add(f'{a}·{n}{b}')

    # Ion notations in multiple spellings.
    ion_forms = [
        ('Fe', 2, '+'), ('Fe', 3, '+'), ('Cu', 2, '+'), ('Al', 3, '+'),
        ('Ca', 2, '+'), ('Mg', 2, '+'), ('Na', 1, '+'), ('K', 1, '+'),
        ('Ag', 1, '+'), ('Zn', 2, '+'), ('Cl', 1, '-'), ('Br', 1, '-'),
        ('I', 1, '-'), ('O', 2, '-'), ('S', 2, '-'), ('N', 3, '-'),
    ]
    for sym, z, sign in ion_forms:
        add(f'{sym}{z}{sign}' if z > 1 else f'{sym}{sign}')
        add(f'{sym}^{z}{sign}' if z > 1 else f'{sym}^{sign}')
        add(f'{sym}^{{{z}{sign}}}' if z > 1 else f'{sym}^{{{sign}}}')
    for group, z, sign in [('SO4', 2, '-'), ('CO3', 2, '-'), ('NO3', 1, '-'),
                           ('OH', 1, '-'), ('PO4', 3, '-'), ('NH4', 1, '+'),
                           ('MnO4', 1, '-'), ('Cr2O7', 2, '-'), ('HCO3', 1, '-'),
                           ('ClO4', 1, '-'), ('CH3COO', 1, '-')]:
        add(f'{group}^{z}{sign}' if z > 1 else f'{group}^{sign}')
        add(f'{group}^{{{z}{sign}}}' if z > 1 else f'{group}^{{{sign}}}')

    # Deduplicate, preserving order, then verify every formula parses.
    unique = []
    seen = set()
    for f in formulas:
        if f not in seen:
            seen.add(f)
            unique.append(f)
    for f in unique:
        oracle.parse_formula(f)
    return {
        'note': 'Deterministic formula corpus for parser, molar-mass and composition checks.',
        'atomicWeights': 'IUPAC/CIAAW 2021 abridged; see src/oracle.js',
        'count': len(unique),
        'formulas': unique,
    }


if __name__ == '__main__':
    data = build_formulas()
    out = PACK / 'acceptance' / 'formulas.json'
    out.write_text(json.dumps(data, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    print(f'wrote {out} ({data["count"]} formulas)')
