import json
import math
import sys
import unittest
from pathlib import Path

PACK = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PACK / 'src'))
import oracle as O  # noqa: E402

FORMULAS = json.loads((PACK / 'acceptance' / 'formulas.json').read_text(encoding='utf-8'))['formulas']
CASES = json.loads((PACK / 'acceptance' / 'cases.json').read_text(encoding='utf-8'))['cases']


def reduced_hill(formula):
    parsed = O.parse_formula(formula)
    keys = O.hill_order(parsed['elements'])
    g = 0
    for k in keys:
        g = math.gcd(g, parsed['elements'][k])
    counts = {k: parsed['elements'][k] // (g or 1) for k in keys}
    return O.formula_from_counts(counts)


class CorpusInvariantTests(unittest.TestCase):
    def test_formula_corpus(self):
        self.assertGreaterEqual(len(FORMULAS), 200)
        for f in FORMULAS:
            p = O.parse_formula(f)
            for el, cnt in p['elements'].items():
                self.assertIsInstance(cnt, int, f)
                self.assertGreater(cnt, 0, f)
            self.assertIsInstance(p['charge'], int, f)
            self.assertLessEqual(abs(p['charge']), 8, f)
            mm = O.molar_mass(f)
            self.assertGreater(mm, 0, f)
            comp = O.percent_composition(f)['elements']
            self.assertAlmostEqual(sum(comp.values()), 100.0, places=9, msg=f)
            for el, pct in comp.items():
                self.assertGreater(pct, 0, f + el)
                if len(comp) > 1:
                    self.assertLess(pct, 100, f + el)

    def test_molar_mass_additivity(self):
        pairs = [
            ('Ca(OH)2', 'CaO2H2'), ('Al2(SO4)3', 'Al2S3O12'),
            ('K4[Fe(CN)6]', 'K4FeC6N6'), ('CuSO4·5H2O', 'CuSO4H10O5'),
            ('(NH4)2SO4', 'N2H8SO4'), ('Ca3(PO4)2', 'Ca3P2O8'),
            ('Al2(SO4)3·18H2O', 'Al2S3O12H36O18'),
        ]
        for a, b in pairs:
            self.assertAlmostEqual(O.molar_mass(a), O.molar_mass(b), places=9, msg=f'{a} vs {b}')
        self.assertAlmostEqual(
            O.molar_mass('CuSO4·5H2O'),
            O.molar_mass('CuSO4') + 5 * O.molar_mass('H2O'), places=9,
        )

    def test_hydrate_equivalence(self):
        for base in ['CuSO4', 'MgSO4', 'CaSO4', 'Na2CO3', 'BaCl2', 'CoCl2', 'FeSO4']:
            for n in (1, 2, 3, 5, 6, 7, 10):
                hydrate = f'{base}·H2O' if n == 1 else f'{base}·{n}H2O'
                expected = O.molar_mass(base) + n * O.molar_mass('H2O')
                self.assertAlmostEqual(O.molar_mass(hydrate), expected, places=9, msg=hydrate)
                parsed = O.parse_formula(hydrate)
                base_parsed = O.parse_formula(base)
                for el in set(base_parsed['elements']) | {'H', 'O'}:
                    expected = (base_parsed['elements'].get(el, 0)
                                + (2 * n if el == 'H' else n if el == 'O' else 0))
                    self.assertEqual(parsed['elements'].get(el, 0), expected, f'{hydrate}:{el}')
                self.assertEqual(parsed['charge'], 0)

    def test_empirical_round_trip(self):
        checked = 0
        for f in FORMULAS:
            p = O.parse_formula(f)
            if p['charge'] != 0 or 'e' in p['elements']:
                continue
            if len(p['elements']) == 1 and next(iter(p['elements'].values())) == 1:
                continue
            reduced = reduced_hill(f)
            comp = O.percent_composition(f)['elements']
            total = sum(comp.values())
            percent = {el: v / total * 100 for el, v in comp.items()}
            self.assertEqual(O.empirical_formula({'percent': percent})['formula'], reduced, f)
            masses = {el: cnt * O.ATOMIC_WEIGHTS[el] for el, cnt in p['elements'].items()}
            self.assertEqual(O.empirical_formula({'masses': masses})['formula'], reduced, f)
            checked += 1
        self.assertGreaterEqual(checked, 150)

    def test_combustion_round_trip(self):
        compounds = ['CH4', 'C2H6', 'C3H8', 'C4H10', 'C2H4', 'C2H2', 'C6H6',
                     'C2H5OH', 'CH3COOH', 'C6H12O6', 'C12H22O11', 'CH3OH',
                     'HCOOH', 'H2CO3']
        m_co2 = O.ATOMIC_WEIGHTS['C'] + 2 * O.ATOMIC_WEIGHTS['O']
        m_h2o = 2 * O.ATOMIC_WEIGHTS['H'] + O.ATOMIC_WEIGHTS['O']
        for f in compounds:
            elements = O.parse_formula(f)['elements']
            n = 0.1000 / O.molar_mass(f)
            co2 = n * elements['C'] * m_co2
            h2o = n * (elements['H'] / 2) * m_h2o
            emp = O.empirical_formula({'combustion': {'sampleMass': 0.1000, 'co2Mass': co2, 'h2oMass': h2o}})
            self.assertEqual(emp['formula'], reduced_hill(f), f)
            self.assertTrue(emp['exact'], f)

    def test_stoichiometry_conservation_and_scaling(self):
        r = O.stoichiometry('2H2 + O2 -> 2H2O', {'H2': 10.0, 'O2': 32.0})
        consumed = sum(sp['massUsed'] for sp in r['reactants'])
        produced = sum(sp['mass'] for sp in r['products'])
        self.assertAlmostEqual(consumed, produced, places=9)
        self.assertTrue(all(e['mass'] >= 0 for e in r['excess']))
        self.assertEqual(r['limiting'], 'O2')
        d = O.stoichiometry('2H2 + O2 -> 2H2O', {'H2': 20.0, 'O2': 64.0})
        self.assertAlmostEqual(d['products'][0]['mass'], 2 * r['products'][0]['mass'], places=9)
        self.assertAlmostEqual(d['excess'][0]['mass'], 2 * r['excess'][0]['mass'], places=9)
        for c in CASES:
            if c['capability'] != 'balanceEquation':
                continue
            res = O.check_conservation(c['expect']['equation'])
            self.assertTrue(res['balanced'], f"{c['id']}: {res}")

    def test_acid_base_invariants(self):
        for C in (0.1, 0.01, 0.001, 0.25):
            acid = O.strong_acid_ph(C)
            base = O.strong_base_ph(C)
            self.assertAlmostEqual(acid['pH'] + base['pH'], 14.0, places=9)
            self.assertAlmostEqual(acid['H'] * acid['OH'], 1e-14, places=22)
        Ka = 1.8e-5
        weak = O.weak_acid_ph(0.10, Ka)
        self.assertGreater(weak['pH'], O.strong_acid_ph(0.10)['pH'])
        self.assertGreater(weak['degree'], 0)
        self.assertLess(weak['degree'], 1)
        self.assertLess(weak['pH'], O.weak_acid_ph(0.10, Ka / 10)['pH'])
        self.assertGreater(O.weak_acid_ph(0.010, Ka)['pH'], O.weak_acid_ph(0.10, Ka)['pH'])
        x = weak['H']
        self.assertAlmostEqual(x * x + Ka * x - Ka * 0.10, 0.0, places=15)
        self.assertAlmostEqual(O.buffer_ph(1, 1, 4.76)['pH'], 4.76, places=12)
        self.assertGreater(O.buffer_ph(1, 10, 4.76)['pH'], 4.76)
        self.assertEqual(O.titration_strong(0.1, 20, 0.1, 20)['pH'], 7.0)
        self.assertLess(O.titration_strong(0.1, 20, 0.1, 10)['pH'], 7.0)
        self.assertGreater(O.titration_strong(0.1, 20, 0.1, 30)['pH'], 7.0)

    def test_gas_invariants(self):
        R = O.CONSTANTS['R_L_ATM']
        for n, T, P in ((1, 273.15, 1.0), (2, 300, 1.5), (0.5, 350, 2.0), (3, 250, 0.75)):
            V = O.ideal_gas(n=n, T=T, P=P)['V']
            self.assertAlmostEqual(P * V / (n * T), R, places=12)
            self.assertAlmostEqual(O.ideal_gas(V=V, T=T, P=P)['n'], n, places=9)
            self.assertAlmostEqual(O.ideal_gas(n=n, V=V, P=P)['T'], T, places=9)
            self.assertAlmostEqual(O.ideal_gas(n=n, V=V, T=T)['P'], P, places=12)
        combined = O.combined_gas_law(P1=1.2, V1=3.0, T1=300, P2=0.8, T2=350)
        self.assertAlmostEqual(1.2 * 3.0 / 300, 0.8 * combined['V2'] / 350, places=12)
        self.assertAlmostEqual(O.graham(2, 8) * O.graham(8, 2), 1.0, places=12)
        for M in (2.016, 28.014, 44.009):
            rho = O.gas_density(M, 298.15, 1.0)
            self.assertAlmostEqual(O.molar_mass_from_density(rho, 298.15, 1.0), M, places=9)
        self.assertAlmostEqual(O.temperature_to_kelvin(0, 'C'), 273.15, places=12)
        self.assertAlmostEqual(O.pressure_to_atm(760, 'mmHg'), 1.0, places=12)
        self.assertAlmostEqual(O.volume_to_litre(1, 'm3'), 1000.0, places=12)
        real = O.vdw_pressure(1, 22.414, 273.15, 3.59, 0.0427)
        ideal = O.ideal_gas(n=1, V=22.414, T=273.15)['P']
        self.assertLess(real, ideal)

    def test_solution_invariants(self):
        for C1, V1, C2 in ((2.0, 50, 0.5), (6.0, 25, 0.25), (1.0, 100, 0.1), (0.5, 10, 0.05)):
            d = O.dilution(C1=C1, V1=V1, C2=C2)
            self.assertAlmostEqual(d['C1'] * d['V1'], d['C2'] * d['V2'], places=9)
            self.assertGreater(d['V2'], V1)
        mixed = O.mix_solutions([{'C': 0.5, 'V': 100}, {'C': 2.5, 'V': 300}])
        self.assertGreaterEqual(mixed['C'], 0.5)
        self.assertLessEqual(mixed['C'], 2.5)
        self.assertAlmostEqual(mixed['totalMoles'], 0.5 * 100 + 2.5 * 300, places=9)
        self.assertAlmostEqual(O.molarity_from_mass(10, 100, 0.25) * 0.25 * 100, 10.0, places=12)
        self.assertAlmostEqual(O.mass_percent(5, 20), 25.0, places=12)
        self.assertAlmostEqual(O.mole_fraction(1, 3), 0.25, places=12)
        self.assertAlmostEqual(O.ppm(0.001, 1), 1000.0, places=9)
        self.assertAlmostEqual(O.molarity_from_mass_percent(10, 1.0, 100), 1.0, places=12)

    def test_thermo_electrochem_invariants(self):
        R = O.CONSTANTS['R_SI']
        F = O.CONSTANTS['F']
        self.assertAlmostEqual(O.gibbs(50, 100, 0), 50.0, places=12)
        self.assertLess(O.gibbs(50, 100, 1000), 0)
        for K in (0.01, 1.0, 1e5, 1e10):
            dG = O.gibbs_from_k(K, 298.15)
            self.assertLess(abs(O.equilibrium_from_gibbs(dG, 298.15) - K) / K, 1e-9)
        for T in (200, 298.15, 500):
            for Q in (0.1, 1.0, 10.0, 100.0):
                E = O.nernst(1.10, 2, Q, T)
                self.assertAlmostEqual(E, 1.10 - (R * T / (2 * F)) * math.log(Q), places=12)
                if Q == 1:
                    self.assertAlmostEqual(E, 1.10, places=12)
        self.assertAlmostEqual(
            O.e_cell('Zn2+/Zn', 'Cu2+/Cu') + O.e_cell('Cu2+/Cu', 'Zn2+/Zn'), 0.0, places=12,
        )
        f1 = O.faraday(1, 1000, 2, 63.546)
        f2 = O.faraday(2, 1000, 2, 63.546)
        self.assertAlmostEqual(f2['mass'], 2 * f1['mass'], places=12)
        self.assertAlmostEqual(f1['charge'], 1000.0, places=12)
        self.assertAlmostEqual(f1['molesElectrons'] * F, 1000.0, places=9)
        dG = O.gibbs_from_k(1e5, 298.15)
        self.assertAlmostEqual(O.cell_potential_from_gibbs(dG, 2), -dG * 1000 / (2 * F), places=12)


if __name__ == '__main__':
    unittest.main()
