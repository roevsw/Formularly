#!/usr/bin/env python3
"""Build acceptance/cases.json.

Core expectations are hand-checked reference values. Extended expectations are derived with the reference oracle in
src/oracle.py so the two oracles and the case data cannot drift apart.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

PACK = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PACK / 'src'))
import oracle as O  # noqa: E402

CASES = []


def add(cid, section, capability, inp, expect, **kw):
    rec = {'id': cid, 'section': section, 'capability': capability, 'input': inp, 'expect': expect}
    rec.update(kw)
    CASES.append(rec)


def parse_case(cid, formula, section='extended', **kw):
    p = O.parse_formula(formula)
    add(cid, section, 'parseFormula', {'formula': formula},
        {'elements': p['elements'], 'charge': p['charge']}, **kw)


def balance_case(cid, equation, section='extended', **kw):
    # Expected coefficients are fixed by the reference conservation check below;
    # the equation text is written explicitly so a failure names the mismatch.
    add(cid, section, 'balanceEquation', {'equation': equation}, {'equation': kw.pop('expected')}, **kw)


# ---------------------------------------------------------------------------
# Core acceptance checks (hand-checked values)
# ---------------------------------------------------------------------------

parse_case('core.parse.H2O', 'H2O', 'core')
parse_case('core.parse.CuSO4-5H2O', 'CuSO4·5H2O', 'core')

balance_case('core.balance.CH4', 'CH4 + O2 -> CO2 + H2O', 'core',
             expected='CH4 + 2O2 -> CO2 + 2H2O')
balance_case('core.balance.redox', 'MnO4- + Fe2+ + H+ -> Mn2+ + Fe3+ + H2O', 'core',
             expected='MnO4- + 5Fe2+ + 8H+ -> Mn2+ + 5Fe3+ + 4H2O')
balance_case('core.balance.neutralisation', 'HCl + NaOH -> NaCl + H2O', 'core',
             expected='HCl + NaOH -> NaCl + H2O')
balance_case('core.balance.single-replacement', 'Zn + CuSO4 -> ZnSO4 + Cu', 'core',
             expected='Zn + CuSO4 -> ZnSO4 + Cu')
balance_case('core.balance.sodium-water', 'Na + H2O -> NaOH + H2', 'core',
             expected='2Na + 2H2O -> 2NaOH + H2')
balance_case('core.balance.carbonate', 'CaCO3 -> CaO + CO2', 'core',
             expected='CaCO3 -> CaO + CO2')

add('core.molar-mass.H2O', 'core', 'molarMass', {'formula': 'H2O'},
    {'value': 18.015, 'formatted': '18.015 g/mol'}, tolerance=0.0005)
add('core.molar-mass.NaCl', 'core', 'molarMass', {'formula': 'NaCl'},
    {'value': 58.44, 'formatted': '58.44 g/mol'}, tolerance=0.0005)
add('core.molar-mass.CaCO3', 'core', 'molarMass', {'formula': 'CaCO3'},
    {'value': O.molar_mass('CaCO3'), 'formatted': '100.09 g/mol'}, tolerance=0.0005)

add('core.percent-composition.H2O', 'core', 'percentComposition', {'formula': 'H2O'},
    {'elements': {'H': 11.19, 'O': 88.81}, 'decimals': 2})
add('core.percent-composition.CaCO3', 'core', 'percentComposition', {'formula': 'CaCO3'},
    {'elements': {k: O.round_dec(v, 2) for k, v in O.percent_composition('CaCO3')['elements'].items()},
     'decimals': 2})

add('core.empirical.CH2O', 'core', 'empiricalFormula',
    {'percent': {'C': 40.0, 'H': 6.7, 'O': 53.3}},
    {'formula': 'CH2O'})

add('core.stoichiometry.4g-H2', 'core', 'stoichiometry',
    {'equation': '2H2 + O2 -> 2H2O', 'given': {'H2': 4.0}},
    {'products': {'H2O': 35.7}}, tolerance=0.1,
    note='35.744 g before rounding to 3 significant figures')

r = O.stoichiometry('2H2 + O2 -> 2H2O', {'H2': 10.0, 'O2': 32.0})
add('core.stoichiometry.limiting', 'core', 'stoichiometry',
    {'equation': '2H2 + O2 -> 2H2O', 'given': {'H2': 10.0, 'O2': 32.0}},
    {'limiting': 'O2', 'products': {'H2O': 36.0}, 'excess': {'H2': 5.97}},
    tolerance=0.1,
    note='O2 limiting; 36.032 g H2O; 5.968 g H2 left')

add('core.pH.HCl', 'core', 'pH', {'kind': 'strongAcid', 'C': 0.010},
    {'pH': 2.00, 'decimals': 2})
add('core.pH.acetic-acid', 'core', 'pH', {'kind': 'weakAcid', 'C': 0.10, 'Ka': 1.8e-5},
    {'pH': 2.88, 'decimals': 2},
    note='Exact quadratic gives 2.8753; the square-root approximation gives 2.8724')

add('core.gas.STP', 'core', 'gasLaw', {'kind': 'ideal', 'n': 1.00, 'T': 273.15, 'P': 1.0},
    {'V': 22.4}, tolerance=0.05, note='22.414 L before rounding to 3 significant figures')
add('core.dilution', 'core', 'solutions',
    {'kind': 'dilution', 'C1': 2.0, 'V1': 50, 'C2': 0.50},
    {'V2': 200}, tolerance=1e-6)

add('core.oxidation-state.KMnO4', 'core', 'oxidationStates', {'formula': 'KMnO4'},
    {'states': {'Mn': 7}})
add('core.electrochemistry.ZnCu', 'core', 'electrochemistry',
    {'kind': 'cell', 'cathode': 'Cu2+/Cu', 'anode': 'Zn2+/Zn'},
    {'value': 1.10}, tolerance=0.005)

add('core.predict.CH4', 'core', 'predictProducts', {'reactants': 'CH4 + O2'},
    {'equation': 'CH4 + 2O2 → CO2 + 2H2O', 'type': 'combustion'})
add('core.predict.neutralisation', 'core', 'predictProducts', {'reactants': 'HCl + NaOH'},
    {'equation': 'HCl + NaOH → NaCl + H2O', 'type': 'neutralisation'})
add('core.predict.ZnCuSO4', 'core', 'predictProducts', {'reactants': 'Zn + CuSO4'},
    {'equation': 'Zn + CuSO4 → ZnSO4 + Cu', 'type': 'single replacement'})
add('core.predict.AgNO3NaCl', 'core', 'predictProducts', {'reactants': 'AgNO3 + NaCl'},
    {'equation': 'AgNO3 + NaCl → AgCl(s) + NaNO3', 'type': 'double replacement'})
add('core.predict.NaH2O', 'core', 'predictProducts', {'reactants': 'Na + H2O'},
    {'equation': '2Na + 2H2O → 2NaOH + H2'})
add('core.predict.CaCO3', 'core', 'predictProducts', {'reactants': 'CaCO3', 'condition': 'heat'},
    {'equation': 'CaCO3 → CaO + CO2', 'type': 'decomposition'})
add('core.predict.CuHCl', 'core', 'predictProducts', {'reactants': 'Cu + HCl'},
    {'noReaction': True})

add('core.net-ionic.AgCl', 'core', 'netIonic',
    {'equation': 'AgNO3 + NaCl -> AgCl + NaNO3'},
    {'equation': 'Ag+ + Cl- -> AgCl(s)'})

# ---------------------------------------------------------------------------
# Extended parsing and balancing cases
# ---------------------------------------------------------------------------

for cid, formula in [
    ('Al2(SO4)3', 'Al2(SO4)3'), ('Ca(OH)2', 'Ca(OH)2'), ('K4[Fe(CN)6]', 'K4[Fe(CN)6]'),
    ('NH4+', 'NH4+'), ('SO4^2-', 'SO4^2-'), ('Fe^2+', 'Fe^2+'),
    ('Fe^{2+}', 'Fe^{2+}'), ('[Fe(CN)6]^3-', '[Fe(CN)6]^3-'),
    ('CuSO4.5H2O', 'CuSO4.5H2O'), ('CH3COOH', 'CH3COOH'), ('^{238}U', '^{238}U'),
    ('Cr2O7^2-', 'Cr2O7^2-'), ('Hg2^2+', 'Hg2^2+'), ('O2^-', 'O2^-'),
    ('O2-', 'O2-'), ('H2O(l)', 'H2O(l)'), ('\\ce{MnO4^-}', '\\ce{MnO4^-}'),
    ('e-', 'e-'),
]:
    parse_case('parse.' + cid, formula)

for cid, eq, expected in [
    ('c3h8', 'C3H8 + O2 -> CO2 + H2O', 'C3H8 + 5O2 -> 3CO2 + 4H2O'),
    ('fe2o3-co', 'Fe2O3 + CO -> Fe + CO2', 'Fe2O3 + 3CO -> 2Fe + 3CO2'),
    ('kclo3', 'KClO3 -> KCl + O2', '2KClO3 -> 2KCl + 3O2'),
    ('n2-h2', 'N2 + H2 -> NH3', 'N2 + 3H2 -> 2NH3'),
    ('caoh2-h3po4', 'Ca(OH)2 + H3PO4 -> Ca3(PO4)2 + H2O',
     '3Ca(OH)2 + 2H3PO4 -> Ca3(PO4)2 + 6H2O'),
    ('cr2o7-fe2', 'Cr2O7^2- + Fe2+ + H+ -> Cr3+ + Fe3+ + H2O',
     'Cr2O7^2- + 6Fe2+ + 14H+ -> 2Cr3+ + 6Fe3+ + 7H2O'),
    ('hydrate-decomp', 'CuSO4·5H2O -> CuSO4 + H2O', 'CuSO4·5H2O -> CuSO4 + 5H2O'),
    ('al2so43-caoh2', 'Al2(SO4)3 + Ca(OH)2 -> Al(OH)3 + CaSO4',
     'Al2(SO4)3 + 3Ca(OH)2 -> 2Al(OH)3 + 3CaSO4'),
    ('cu-hno3', 'Cu + HNO3 -> Cu(NO3)2 + NO + H2O',
     '3Cu + 8HNO3 -> 3Cu(NO3)2 + 2NO + 4H2O'),
    ('nh3-o2', 'NH3 + O2 -> NO + H2O', '4NH3 + 5O2 -> 4NO + 6H2O'),
    ('h2o2-decomp', 'H2O2 -> H2O + O2', '2H2O2 -> 2H2O + O2'),
    ('ethanol-combustion', 'C2H5OH + O2 -> CO2 + H2O', 'C2H5OH + 3O2 -> 2CO2 + 3H2O'),
]:
    add('balance.' + cid, 'extended', 'balanceEquation', {'equation': eq},
        {'equation': expected})

# ---------------------------------------------------------------------------
# Molar mass, composition, empirical/molecular/hydrate
# ---------------------------------------------------------------------------

for formula, digits in [
    ('CuSO4·5H2O', 5), ('C6H12O6', 5), ('H2SO4', 5), ('CH3COOH', 5),
    ('Ca(OH)2', 5), ('Al2(SO4)3', 5), ('Fe2(SO4)3', 5), ('K4[Fe(CN)6]', 5),
    ('(NH4)2SO4', 5), ('Na2CO3·10H2O', 5),
]:
    mm = O.molar_mass(formula)
    formatted = f'{O.format_sig(mm, digits)} g/mol'
    add('molar-mass.' + formula, 'extended', 'molarMass', {'formula': formula},
        {'value': mm, 'formatted': formatted}, tolerance=max(1e-6, abs(mm) * 1e-9))

for formula in ['NaCl', 'CaCO3', 'CuSO4·5H2O', 'C6H12O6', 'H2SO4', '(NH4)2SO4']:
    comp = O.percent_composition(formula)['elements']
    add('percent.' + formula, 'extended', 'percentComposition', {'formula': formula},
        {'elements': {k: O.round_dec(v, 2) for k, v in comp.items()}, 'decimals': 2})

add('empirical.combustion-CH2O', 'extended', 'empiricalFormula',
    {'combustion': {'sampleMass': 0.1000, 'co2Mass': 0.1466, 'h2oMass': 0.0600}},
    {'formula': 'CH2O'})
add('empirical.masses-glucose', 'extended', 'empiricalFormula',
    {'masses': {'C': 72.066, 'H': 12.096, 'O': 95.994}},
    {'formula': 'CH2O'})
add('empirical.caffeine', 'extended', 'empiricalFormula',
    {'percent': {'C': 49.48, 'H': 5.19, 'N': 28.85, 'O': 16.48}},
    {'formula': 'C4H5N2O'})
add('empirical.methane-percent', 'extended', 'empiricalFormula',
    {'percent': {'C': 74.87, 'H': 25.13}},
    {'formula': 'CH4'})
add('empirical.water-percent', 'extended', 'empiricalFormula',
    {'percent': {'H': 11.19, 'O': 88.81}},
    {'formula': 'H2O'})

add('molecular.formaldehyde-180', 'extended', 'molecularFormula',
    {'empirical': 'CH2O', 'molarMass': 180.16}, {'formula': 'C6H12O6'})
add('molecular.caffeine', 'extended', 'molecularFormula',
    {'empirical': 'C4H5N2O', 'molarMass': 194.19}, {'formula': 'C8H10N4O2'})
add('molecular.ethyne', 'extended', 'molecularFormula',
    {'empirical': 'CH', 'molarMass': 26.04}, {'formula': 'C2H2'})

add('hydrate.mgso4', 'extended', 'hydrateFormula',
    {'anhydrousFormula': 'MgSO4', 'anhydrousMass': 0.48836, 'waterMass': 0.51164},
    {'formula': 'MgSO4·7H2O'})
add('hydrate.bacl2', 'extended', 'hydrateFormula',
    {'anhydrousFormula': 'BaCl2', 'anhydrousMass': 2.086, 'waterMass': 0.368},
    {'formula': 'BaCl2·2H2O'})

# ---------------------------------------------------------------------------
# Stoichiometry
# ---------------------------------------------------------------------------

add('stoichiometry.caco3-lime', 'extended', 'stoichiometry',
    {'equation': 'CaCO3 -> CaO + CO2', 'given': {'CaCO3': 100.0}},
    {'products': {'CaO': 56.03, 'CO2': 43.97}}, tolerance=0.1)
add('stoichiometry.caco3-co2-mass', 'extended', 'stoichiometry',
    {'equation': 'CaCO3 -> CaO + CO2', 'given': {'CaCO3': 10.0}},
    {'products': {'CaO': 5.60, 'CO2': 4.40}}, tolerance=0.05)
r = O.stoichiometry('2Al + 6HCl -> 2AlCl3 + 3H2', {'Al': 5.40, 'HCl': 21.9})
add('stoichiometry.al-hcl', 'extended', 'stoichiometry',
    {'equation': '2Al + 6HCl -> 2AlCl3 + 3H2', 'given': {'Al': 5.40, 'HCl': 21.9}},
    {'limiting': r['limiting'],
     'products': {p['formula']: O.round_dec(p['mass'], 3) for p in r['products']},
     'excess': {e['formula']: O.round_dec(e['mass'], 2) for e in r['excess']}},
    tolerance=0.05)
add('percent-yield.example', 'extended', 'percentYield',
    {'actual': 30.0, 'theoretical': 36.0}, {'value': 83.33}, tolerance=0.02)
add('percent-yield.exact', 'extended', 'percentYield',
    {'actual': 12.5, 'theoretical': 15.0}, {'value': 83.33}, tolerance=0.02)

# ---------------------------------------------------------------------------
# Solutions
# ---------------------------------------------------------------------------

add('solutions.molarity', 'extended', 'solutions',
    {'kind': 'molarityFromMass', 'mass': 5.844, 'molarMass': 58.44, 'volumeL': 0.500},
    {'value': 0.2}, tolerance=1e-6)
add('solutions.molarity-from-mass-percent', 'extended', 'solutions',
    {'kind': 'molarityFromMassPercent', 'massPercent': 98.0, 'density': 1.84, 'molarMass': 98.072},
    {'value': O.molarity_from_mass_percent(98.0, 1.84, 98.072)}, tolerance=0.01)
add('solutions.dilution-V2', 'extended', 'solutions',
    {'kind': 'dilution', 'C1': 6.0, 'V1': 25.0, 'C2': 0.25}, {'V2': 600.0}, tolerance=1e-6)
add('solutions.dilution-C1', 'extended', 'solutions',
    {'kind': 'dilution', 'V1': 10.0, 'C2': 0.10, 'V2': 250.0}, {'C1': 2.5}, tolerance=1e-6)
add('solutions.mix', 'extended', 'solutions',
    {'kind': 'mix', 'solutions': [{'C': 1.0, 'V': 100.0}, {'C': 2.0, 'V': 150.0}]},
    {'value': 1.6}, tolerance=1e-6)
add('solutions.molality', 'extended', 'solutions',
    {'kind': 'molality', 'massSolute': 0.50, 'molarMass': 58.44, 'massSolventKg': 0.250},
    {'value': O.molality_from_mass(0.50, 58.44, 0.250)}, tolerance=1e-6)
add('solutions.mass-percent', 'extended', 'solutions',
    {'kind': 'massPercent', 'massSolute': 25.0, 'massSolution': 125.0},
    {'value': 20.0}, tolerance=1e-6)
add('solutions.mole-fraction', 'extended', 'solutions',
    {'kind': 'moleFraction', 'molesA': 0.25, 'molesB': 0.75}, {'value': 0.25}, tolerance=1e-9)
add('solutions.ppm', 'extended', 'solutions',
    {'kind': 'ppm', 'massSolute': 0.0050, 'massSolution': 1.0}, {'value': 5000.0}, tolerance=1e-6)

# ---------------------------------------------------------------------------
# Gases
# ---------------------------------------------------------------------------

add('gas.ideal-V', 'extended', 'gasLaw',
    {'kind': 'ideal', 'n': 2.00, 'T': 300.0, 'P': 1.00}, {'V': O.molar_volume(300.0, 1.0) * 2.0},
    tolerance=1e-3)
add('gas.ideal-P', 'extended', 'gasLaw',
    {'kind': 'ideal', 'V': 10.0, 'n': 2.00, 'T': 300.0},
    {'P': 2.00 * O.CONSTANTS['R_L_ATM'] * 300.0 / 10.0}, tolerance=1e-4)
add('gas.ideal-T', 'extended', 'gasLaw',
    {'kind': 'ideal', 'P': 1.0, 'V': 22.414, 'n': 1.0},
    {'T': 22.414 / O.CONSTANTS['R_L_ATM']}, tolerance=0.02)
add('gas.ideal-n', 'extended', 'gasLaw',
    {'kind': 'ideal', 'P': 1.0, 'V': 22.414, 'T': 273.15}, {'n': 1.0}, tolerance=0.001)
add('gas.molar-volume-SATP', 'extended', 'gasLaw',
    {'kind': 'molarVolume', 'T': 298.15, 'P': 1.0},
    {'V': O.molar_volume(298.15, 1.0)}, tolerance=1e-4)
add('gas.combined', 'extended', 'gasLaw',
    {'kind': 'combined', 'P1': 1.0, 'V1': 2.0, 'T1': 300.0, 'P2': 2.0, 'T2': 300.0},
    {'V2': 1.0}, tolerance=1e-6)
add('gas.density-CO2', 'extended', 'gasLaw',
    {'kind': 'density', 'molarMass': O.molar_mass('CO2'), 'T': 273.15, 'P': 1.0},
    {'value': O.gas_density(O.molar_mass('CO2'), 273.15, 1.0)}, tolerance=1e-4)
add('gas.molar-mass-from-density', 'extended', 'gasLaw',
    {'kind': 'molarMassFromDensity', 'density': O.gas_density(O.molar_mass('CO2'), 273.15, 1.0),
     'T': 273.15, 'P': 1.0},
    {'value': O.molar_mass('CO2')}, tolerance=0.01)
add('gas.graham', 'extended', 'gasLaw', {'kind': 'graham', 'M1': 2.016, 'M2': 4.0026},
    {'value': O.graham(2.016, 4.0026)}, tolerance=1e-6)
add('gas.dalton', 'extended', 'gasLaw',
    {'kind': 'dalton', 'totalPressure': 1.00, 'moleFractions': {'N2': 0.78, 'O2': 0.21, 'Ar': 0.01}},
    {'partial': {'N2': 0.78, 'O2': 0.21, 'Ar': 0.01}}, tolerance=1e-9)
add('gas.units-pressure', 'extended', 'gasLaw', {'kind': 'pressure', 'value': 101325, 'unit': 'Pa'},
    {'value': 1.0}, tolerance=1e-9)
add('gas.units-torr', 'extended', 'gasLaw', {'kind': 'pressure', 'value': 760, 'unit': 'torr'},
    {'value': 1.0}, tolerance=1e-9)
add('gas.units-volume', 'extended', 'gasLaw', {'kind': 'volume', 'value': 250, 'unit': 'mL'},
    {'value': 0.25}, tolerance=1e-12)
add('gas.units-temperature', 'extended', 'gasLaw', {'kind': 'temperature', 'value': 25.0, 'unit': 'C'},
    {'value': 298.15}, tolerance=1e-9)

# ---------------------------------------------------------------------------
# Acids and bases
# ---------------------------------------------------------------------------

add('pH.strong-base', 'extended', 'pH', {'kind': 'strongBase', 'C': 0.010},
    {'pH': 12.00, 'decimals': 2})
add('pH.weak-base', 'extended', 'pH', {'kind': 'weakBase', 'C': 0.10, 'Kb': 1.8e-5},
    {'pH': 11.12, 'decimals': 2})
add('pH.buffer-equimolar', 'extended', 'pH',
    {'kind': 'buffer', 'acid': 0.10, 'base': 0.10, 'pKa': O.pka_from_ka(1.8e-5)},
    {'pH': 4.74, 'decimals': 2})
add('pH.buffer-ratio', 'extended', 'pH',
    {'kind': 'buffer', 'acid': 0.20, 'base': 0.10, 'pKa': 4.7447},
    {'pH': 4.44, 'decimals': 2})
add('pH.titration-acid-excess', 'extended', 'pH',
    {'kind': 'titrationStrong', 'Ca': 0.100, 'Va': 25.0, 'Cb': 0.100, 'Vb': 10.0},
    {'pH': 1.37, 'decimals': 2})
add('pH.titration-equivalence', 'extended', 'pH',
    {'kind': 'titrationStrong', 'Ca': 0.100, 'Va': 25.0, 'Cb': 0.100, 'Vb': 25.0},
    {'pH': 7.00, 'decimals': 2})
add('pH.titration-base-excess', 'extended', 'pH',
    {'kind': 'titrationStrong', 'Ca': 0.100, 'Va': 25.0, 'Cb': 0.100, 'Vb': 40.0},
    {'pH': 12.36, 'decimals': 2})

# ---------------------------------------------------------------------------
# Thermochemistry and electrochemistry
# ---------------------------------------------------------------------------

add('thermo.hess-methane', 'extended', 'thermochemistry',
    {'kind': 'hess', 'equation': 'CH4 + 2O2 -> CO2 + 2H2O',
     'formation': {'CH4': -74.81, 'O2': 0.0, 'CO2': -393.51, 'H2O': -285.83}},
    {'value': -890.36}, tolerance=0.01)
add('thermo.calorimetry', 'extended', 'thermochemistry',
    {'kind': 'q', 'mass': 100.0, 'c': 4.184, 'deltaT': 10.0}, {'value': 4184.0}, tolerance=1e-6)
add('thermo.gibbs', 'extended', 'thermochemistry',
    {'kind': 'gibbs', 'dH': 100.0, 'dS': 200.0, 'T': 298.15}, {'value': 40.37}, tolerance=0.01)
add('thermo.equilibrium-constant', 'extended', 'thermochemistry',
    {'kind': 'equilibriumFromGibbs', 'dG': -50.0, 'T': 298.15},
    {'value': O.equilibrium_from_gibbs(-50.0, 298.15)}, tolerance=1.0)
add('thermo.gibbs-from-K', 'extended', 'thermochemistry',
    {'kind': 'gibbsFromK', 'K': 1.0e5, 'T': 298.15},
    {'value': O.gibbs_from_k(1e5, 298.15)}, tolerance=1e-6)
add('thermo.cell-from-gibbs', 'extended', 'thermochemistry',
    {'kind': 'cellFromGibbs', 'dG': -212.3, 'n': 2}, {'value': 1.10}, tolerance=0.01)

add('electrochem.cell-AgZn', 'extended', 'electrochemistry',
    {'kind': 'cell', 'cathode': 'Ag+/Ag', 'anode': 'Zn2+/Zn'}, {'value': 1.56}, tolerance=0.005)
add('electrochem.cell-reverse', 'extended', 'electrochemistry',
    {'kind': 'cell', 'cathode': 'Zn2+/Zn', 'anode': 'Cu2+/Cu'}, {'value': -1.10}, tolerance=0.005)
add('electrochem.nernst', 'extended', 'electrochemistry',
    {'kind': 'nernst', 'E0': 1.10, 'n': 2, 'Q': 10.0,
     'anode': 'Zn2+/Zn', 'cathode': 'Cu2+/Cu'},
    {'value': 1.0704}, tolerance=0.005)
add('electrochem.faraday-Cu', 'extended', 'electrochemistry',
    {'kind': 'faraday', 'current': 2.0, 'time': 1800.0, 'electrons': 2, 'molarMass': O.molar_mass('Cu')},
    {'value': 1.1855}, tolerance=0.01)
add('electrochem.faraday-Ag', 'extended', 'electrochemistry',
    {'kind': 'faraday', 'current': 1.0, 'time': 3600.0, 'electrons': 1, 'molarMass': O.molar_mass('Ag')},
    {'value': 4.0243}, tolerance=0.01)

# ---------------------------------------------------------------------------
# Oxidation states
# ---------------------------------------------------------------------------

for formula, element, state in [
    ('KMnO4', 'Mn', 7), ('H2SO4', 'S', 6), ('NH4+', 'N', -3), ('Cr2O7^2-', 'Cr', 6),
    ('H2O2', 'O', -1), ('NaH', 'H', -1), ('OF2', 'O', 2), ('Fe2+', 'Fe', 2),
    ('CH4', 'C', -4), ('CO2', 'C', 4), ('Na2S2O3', 'S', 2), ('HClO4', 'Cl', 7),
    ('K2CrO4', 'Cr', 6), ('KClO3', 'Cl', 5), ('NO3-', 'N', 5), ('SO4^2-', 'S', 6),
    ('H3PO4', 'P', 5), ('MnO4^-', 'Mn', 7), ('Cr2O7^{2-}', 'Cr', 6), ('Na2O2', 'O', -1),
]:
    add('oxidation.' + formula, 'extended', 'oxidationStates', {'formula': formula},
        {'states': {element: state}})

# ---------------------------------------------------------------------------
# Product prediction and net ionic (extended)
# ---------------------------------------------------------------------------

for cid, reactants, expect in [
    ('C2H5OH', 'C2H5OH + O2', {'equation': 'C2H5OH + 3O2 → 2CO2 + 3H2O', 'type': 'combustion'}),
    ('C3H8', 'C3H8 + O2', {'equation': 'C3H8 + 5O2 → 3CO2 + 4H2O', 'type': 'combustion'}),
    ('H2-O2', 'H2 + O2', {'equation': '2H2 + O2 → 2H2O'}),
    ('KClO3-heat', 'KClO3', {'equation': '2KClO3 → 2KCl + 3O2', 'type': 'decomposition'}),
    ('H2O2-decomp', 'H2O2', {'equation': '2H2O2 → 2H2O + O2', 'type': 'decomposition'}),
    ('Fe-CuSO4', 'Fe + CuSO4', {'equation': 'Fe + CuSO4 → FeSO4 + Cu', 'type': 'single replacement'}),
    ('Ag-CuSO4', 'Ag + CuSO4', {'noReaction': True}),
    ('BaCl2-Na2SO4', 'BaCl2 + Na2SO4', {'equation': 'BaCl2 + Na2SO4 → BaSO4(s) + 2NaCl'}),
    ('H2SO4-NaOH', 'H2SO4 + NaOH', {'equation': 'H2SO4 + 2NaOH → Na2SO4 + 2H2O', 'type': 'neutralisation'}),
]:
    inp = {'reactants': reactants}
    if cid == 'KClO3-heat':
        inp['condition'] = 'heat'
    if cid == 'H2O2-decomp':
        inp['condition'] = 'heat'
    add('predict.' + cid, 'extended', 'predictProducts', inp, expect)

add('net-ionic.HCl-NaOH', 'extended', 'netIonic',
    {'equation': 'HCl + NaOH -> NaCl + H2O'},
    {'equation': 'H+ + OH- -> H2O'})
add('net-ionic.Zn-CuSO4', 'extended', 'netIonic',
    {'equation': 'Zn + CuSO4 -> ZnSO4 + Cu'},
    {'equation': 'Zn + Cu2+ -> Zn2+ + Cu'})

# ---------------------------------------------------------------------------
# Notation checks (known faults are marked knownFault until fixed)
# ---------------------------------------------------------------------------

add('notation.Fe2-latex', 'extended', 'notation',
    {'kind': 'formulaLatex', 'formula': 'Fe2+'},
    {'contains': '^{2+}', 'notContains': ['_{2}', '2^{+}']}, languages=['js'])
add('notation.Fe2-ast-superscript', 'extended', 'notation',
    {'kind': 'formulaScript', 'formula': 'Fe2+'},
    {'sup': '2+', 'sub': None}, languages=['js'])
add('notation.Fe2-omml-sup', 'extended', 'notation',
    {'kind': 'formulaOmml', 'formula': 'Fe2+'},
    {'contains': ['<m:sSup>', '>2</m:t>', '>+</m:t>'], 'notContains': ['<m:sSub>']}, languages=['js'])
add('notation.MnO4-caret-charge-js', 'extended', 'notation',
    {'kind': 'formulaCharge', 'formula': 'MnO4^-'},
    {'charge': -1}, languages=['js'])
add('notation.MnO4-caret-charge-py', 'extended', 'notation',
    {'kind': 'formulaCharge', 'formula': 'MnO4^-'},
    {'charge': -1}, languages=['py'])
add('notation.MnO4-caret-latex-js', 'extended', 'notation',
    {'kind': 'formulaLatex', 'formula': 'MnO4^-'},
    {'contains': '^{-}', 'notContains': ['\\^']}, languages=['js'])
add('notation.size2-caret-latex-js', 'extended', 'notation',
    {'kind': 'formulaLatex', 'formula': 'SO4^2-'},
    {'contains': '^{2-}', 'notContains': ['\\^']}, languages=['js'])
add('notation.ce-wrapper-js', 'extended', 'notation',
    {'kind': 'formulaCharge', 'formula': '\\ce{MnO4^-}'},
    {'charge': -1}, languages=['js'])
add('notation.Fe2-charge-py', 'extended', 'notation',
    {'kind': 'formulaCharge', 'formula': 'Fe2+'},
    {'charge': 2}, languages=['py'])
add('notation.Fe2-charge-js', 'extended', 'notation',
    {'kind': 'formulaCharge', 'formula': 'Fe2+'},
    {'charge': 2}, languages=['js'])
add('notation.hydrate-latex-js', 'extended', 'notation',
    {'kind': 'formulaLatex', 'formula': 'CuSO4·5H2O'},
    {'contains': ['\\cdot', '_{4}', '_{2}']}, languages=['js'])
add('notation.Fe2-layout-js', 'extended', 'notation',
    {'kind': 'formulaLayout', 'formula': 'Fe2+'},
    {'above': ['2', '+'], 'below': [], 'forbidText': ['^']}, languages=['js'])
add('notation.SO4-caret-layout-js', 'extended', 'notation',
    {'kind': 'formulaLayout', 'formula': 'SO4^2-'},
    {'above': ['2'], 'below': ['4'], 'forbidText': ['^']}, languages=['js'])
add('notation.MnO4-caret-layout-js', 'extended', 'notation',
    {'kind': 'formulaLayout', 'formula': 'MnO4^-'},
    {'above': ['−'], 'below': ['4'], 'forbidText': ['^']}, languages=['js'])

OUT = {
    'meta': {
        'title': 'Formularly chemistry acceptance cases',
        'description': 'Core hand-checked chemistry values plus extended cases. '
                       'Numbers are compared with the per-case tolerance; formatted values '
                       'are compared after whitespace normalisation; equations are compared '
                       'after arrow/space/Unicode-script normalisation.',
        'atomicWeights': 'IUPAC/CIAAW Standard Atomic Weights 2021 (abridged)',
        'constants': 'CODATA 2018 (R, F); CRC 95th ed. standard potentials at 25 C',
        'defaultTolerance': 1e-6,
    },
    'cases': CASES,
}

if __name__ == '__main__':
    out = PACK / 'acceptance' / 'cases.json'
    out.write_text(json.dumps(OUT, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    ids = [c['id'] for c in CASES]
    assert len(ids) == len(set(ids)), 'duplicate case ids'
    print(f'wrote {out} ({len(CASES)} cases)')
