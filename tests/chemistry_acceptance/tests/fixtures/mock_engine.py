"""Test fixture: a contract-shaped Python engine backed by the reference oracle.

tests/py/test_adapters.py loads this module through FORMULARLY_CHEM_PY to
verify that the adapter layer and comparators accept a complete implementation.
Reaction prediction, net ionic equations and oxidation states are table lookups
because they are not part of the oracle.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Dict, Optional

PACK = Path(__file__).resolve().parents[2]
if str(PACK / 'src') not in sys.path:
    sys.path.insert(0, str(PACK / 'src'))
import oracle as O  # noqa: E402

CASES = json.loads((PACK / 'acceptance' / 'cases.json').read_text(encoding='utf-8'))['cases']


def _by_cap(cap):
    return [c for c in CASES if c['capability'] == cap]


BALANCE = {c['input']['equation']: c['expect']['equation'] for c in _by_cap('balanceEquation')}
NET_IONIC = {c['input']['equation']: c['expect']['equation'] for c in _by_cap('netIonic')}
OXIDATION = {c['input']['formula']: c['expect']['states'] for c in _by_cap('oxidationStates')}
PREDICT = {}
for _c in _by_cap('predictProducts'):
    _key = (_c['input'].get('reactants'), _c['input'].get('condition'))
    PREDICT[_key] = _c['expect']


def parse_formula(formula):
    return O.parse_formula(formula)


def balance_equation(arg):
    equation = arg['equation'] if isinstance(arg, dict) else arg
    if equation not in BALANCE:
        raise ValueError(f'No balance fixture for {equation}')
    return {'equation': BALANCE[equation]}


def molar_mass(formula):
    mm = O.molar_mass(formula)
    return {'value': mm, 'formatted': f'{O.format_sig(mm, 5)} g/mol'}


def percent_composition(formula):
    return {'elements': O.percent_composition(formula)['elements']}


def empirical_formula(inp):
    return {'formula': O.empirical_formula(inp)['formula']}


def molecular_formula(a, molar_mass_value=None):
    if isinstance(a, dict):
        return {'formula': O.molecular_formula(a['empirical'], a['molarMass'])['formula']}
    return {'formula': O.molecular_formula(a, molar_mass_value)['formula']}


def hydrate_formula(inp):
    return {'formula': O.hydrate_from_mass_loss(
        inp['anhydrousFormula'], inp['anhydrousMass'], inp['waterMass'])['formula']}


def predict_products(a, extra=None):
    if isinstance(a, str):
        inp = {'reactants': a}
        if isinstance(extra, dict) and extra.get('condition'):
            inp['condition'] = extra['condition']
    else:
        inp = dict(a)
    key = (inp.get('reactants'), inp.get('condition'))
    if key not in PREDICT:
        raise ValueError(f'No prediction fixture for {inp}')
    return dict(PREDICT[key])


def net_ionic(a):
    equation = a['equation'] if isinstance(a, dict) else a
    if equation not in NET_IONIC:
        raise ValueError(f'No net ionic fixture for {equation}')
    return {'equation': NET_IONIC[equation]}


def oxidation_states(a):
    formula = a['formula'] if isinstance(a, dict) else a
    if formula not in OXIDATION:
        raise ValueError(f'No oxidation fixture for {formula}')
    return {'states': dict(OXIDATION[formula])}


def stoichiometry(a, given=None):
    if isinstance(a, dict):
        return O.stoichiometry(a['equation'], a['given'])
    return O.stoichiometry(a, given)


def percent_yield(a, theoretical=None):
    if isinstance(a, dict):
        a, theoretical = a['actual'], a['theoretical']
    return {'percent': O.percent_yield(a, theoretical)['percent']}


def ideal_gas(P=None, V=None, n=None, T=None):
    if isinstance(P, dict):
        d = P
        P, V, n, T = d.get('P'), d.get('V'), d.get('n'), d.get('T')
    return O.ideal_gas(P=P, V=V, n=n, T=T)


def molar_volume(T=273.15, P=1.0):
    if isinstance(T, dict):
        d = T
        T, P = d.get('T', 273.15), d.get('P', 1.0)
    return {'V': O.molar_volume(T, P)}


def combined_gas_law(P1=None, V1=None, T1=None, P2=None, V2=None, T2=None):
    if isinstance(P1, dict):
        d = P1
        P1, V1, T1, P2, V2, T2 = (d.get('P1'), d.get('V1'), d.get('T1'),
                                  d.get('P2'), d.get('V2'), d.get('T2'))
    return O.combined_gas_law(P1=P1, V1=V1, T1=T1, P2=P2, V2=V2, T2=T2)


def gas_density(molarMass, T=None, P=None):
    if isinstance(molarMass, dict):
        d = molarMass
        molarMass, T, P = d['molarMass'], d['T'], d['P']
    return {'value': O.gas_density(molarMass, T, P)}


def molar_mass_from_density(density, T=None, P=None):
    if isinstance(density, dict):
        d = density
        density, T, P = d['density'], d['T'], d['P']
    return {'value': O.molar_mass_from_density(density, T, P)}


def graham(M1, M2=None):
    if isinstance(M1, dict):
        d = M1
        M1, M2 = d['M1'], d['M2']
    return {'value': O.graham(M1, M2)}


def dalton(totalPressure, moleFractions=None):
    if isinstance(totalPressure, dict):
        d = totalPressure
        totalPressure, moleFractions = d['totalPressure'], d['moleFractions']
    return O.dalton(totalPressure, moleFractions)


def pressure_to_atm(value, unit=None):
    if isinstance(value, dict):
        d = value
        value, unit = d['value'], d['unit']
    return {'value': O.pressure_to_atm(value, unit)}


def volume_to_litre(value, unit=None):
    if isinstance(value, dict):
        d = value
        value, unit = d['value'], d['unit']
    return {'value': O.volume_to_litre(value, unit)}


def temperature_to_kelvin(value, unit=None):
    if isinstance(value, dict):
        d = value
        value, unit = d['value'], d['unit']
    return {'value': O.temperature_to_kelvin(value, unit)}


def dilution(C1=None, V1=None, C2=None, V2=None):
    if isinstance(C1, dict):
        d = C1
        C1, V1, C2, V2 = d.get('C1'), d.get('V1'), d.get('C2'), d.get('V2')
    return O.dilution(C1=C1, V1=V1, C2=C2, V2=V2)


def molarity_from_mass(mass, molarMass=None, volumeL=None):
    if isinstance(mass, dict):
        d = mass
        mass, molarMass, volumeL = d['mass'], d['molarMass'], d['volumeL']
    return {'value': O.molarity_from_mass(mass, molarMass, volumeL)}


def molarity_from_mass_percent(massPercent, density=None, molarMass=None):
    if isinstance(massPercent, dict):
        d = massPercent
        massPercent, density, molarMass = d['massPercent'], d['density'], d['molarMass']
    return {'value': O.molarity_from_mass_percent(massPercent, density, molarMass)}


def mix_solutions(solutions):
    if isinstance(solutions, dict):
        solutions = solutions['solutions']
    return {'value': O.mix_solutions(solutions)['C']}


def molality(massSolute, molarMass=None, massSolventKg=None):
    if isinstance(massSolute, dict):
        d = massSolute
        massSolute, molarMass, massSolventKg = d['massSolute'], d['molarMass'], d['massSolventKg']
    return {'value': O.molality_from_mass(massSolute, molarMass, massSolventKg)}


def mass_percent(massSolute, massSolution=None):
    if isinstance(massSolute, dict):
        d = massSolute
        massSolute, massSolution = d['massSolute'], d['massSolution']
    return {'value': O.mass_percent(massSolute, massSolution)}


def mole_fraction(molesA, molesB=None):
    if isinstance(molesA, dict):
        d = molesA
        molesA, molesB = d['molesA'], d['molesB']
    return {'value': O.mole_fraction(molesA, molesB)}


def ppm(massSolute, massSolution=None):
    if isinstance(massSolute, dict):
        d = massSolute
        massSolute, massSolution = d['massSolute'], d['massSolution']
    return {'value': O.ppm(massSolute, massSolution)}


def strong_acid_ph(C):
    if isinstance(C, dict):
        C = C['C']
    return O.strong_acid_ph(C)


def strong_base_ph(C):
    if isinstance(C, dict):
        C = C['C']
    return O.strong_base_ph(C)


def weak_acid_ph(C, Ka=None):
    if isinstance(C, dict):
        d = C
        C, Ka = d['C'], d['Ka']
    return O.weak_acid_ph(C, Ka)


def weak_base_ph(C, Kb=None):
    if isinstance(C, dict):
        d = C
        C, Kb = d['C'], d['Kb']
    return O.weak_base_ph(C, Kb)


def buffer_ph(acid, base=None, pKa=None):
    if isinstance(acid, dict):
        d = acid
        acid, base, pKa = d['acid'], d['base'], d['pKa']
    return O.buffer_ph(acid, base, pKa)


def titration_strong(Ca, Va=None, Cb=None, Vb=None):
    if isinstance(Ca, dict):
        d = Ca
        Ca, Va, Cb, Vb = d['Ca'], d['Va'], d['Cb'], d['Vb']
    return O.titration_strong(Ca, Va, Cb, Vb)


def e_cell(cathode, anode=None):
    if isinstance(cathode, dict):
        d = cathode
        cathode, anode = d['cathode'], d['anode']
    return {'value': O.e_cell(cathode, anode)}


def nernst(E0, n=None, Q=None, T=298.15):
    if isinstance(E0, dict):
        d = E0
        E0, n, Q, T = d['E0'], d['n'], d['Q'], d.get('T', 298.15)
    return {'value': O.nernst(E0, n, Q, T)}


def faraday(current, time=None, electrons=None, molarMass=None):
    if isinstance(current, dict):
        d = current
        current, time, electrons, molarMass = d['current'], d['time'], d['electrons'], d.get('molarMass')
    res = O.faraday(current, time, electrons, molarMass)
    return {'value': res['mass'], **res}


def hess(products, reactants=None):
    if isinstance(products, dict):
        d = products
        if d.get('equation') and d.get('formation'):
            return {'value': O.reaction_enthalpy_from_formation(d['equation'], d['formation'])}
        products, reactants = d['products'], d['reactants']
    return {'value': O.hess(products, reactants)}


def q_calorimetry(mass, c=None, deltaT=None):
    if isinstance(mass, dict):
        d = mass
        mass, c, deltaT = d['mass'], d['c'], d['deltaT']
    return {'value': O.q_calorimetry(mass, c, deltaT)}


def gibbs(dH, dS=None, T=None):
    if isinstance(dH, dict):
        d = dH
        dH, dS, T = d['dH'], d['dS'], d['T']
    return {'value': O.gibbs(dH, dS, T)}


def equilibrium_from_gibbs(dG, T=None):
    if isinstance(dG, dict):
        d = dG
        dG, T = d['dG'], d['T']
    return {'value': O.equilibrium_from_gibbs(dG, T)}


def gibbs_from_k(K, T=None):
    if isinstance(K, dict):
        d = K
        K, T = d['K'], d['T']
    return {'value': O.gibbs_from_k(K, T)}


def cell_potential_from_gibbs(dG, n=None):
    if isinstance(dG, dict):
        d = dG
        dG, n = d['dG'], d['n']
    return {'value': O.cell_potential_from_gibbs(dG, n)}
