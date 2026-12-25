import json
import subprocess
import sys
import unittest
from pathlib import Path

PACK = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PACK / 'src'))
import oracle as O  # noqa: E402


class OracleCoreTests(unittest.TestCase):
    def test_molar_masses_and_formatting(self):
        self.assertAlmostEqual(O.molar_mass('H2O'), 18.015, places=12)
        self.assertAlmostEqual(O.molar_mass('NaCl'), 58.44, places=12)
        self.assertAlmostEqual(O.molar_mass('CaCO3'), 100.086, places=12)
        self.assertEqual(O.format_sig(O.molar_mass('H2O')), '18.015')
        self.assertEqual(O.format_sig(O.molar_mass('NaCl')), '58.44')
        self.assertEqual(O.format_sig(O.molar_mass('CaCO3')), '100.09')

    def test_percent_composition_of_water(self):
        comp = O.percent_composition('H2O')
        self.assertAlmostEqual(comp['molarMass'], 18.015, places=12)
        self.assertEqual(O.format_fixed(comp['elements']['H'], 2), '11.19')
        self.assertEqual(O.format_fixed(comp['elements']['O'], 2), '88.81')
        self.assertAlmostEqual(sum(comp['elements'].values()), 100.0, places=9)

    def test_empirical_molecular_and_hydrate(self):
        self.assertEqual(O.empirical_formula({'percent': {'C': 40.0, 'H': 6.7, 'O': 53.3}})['formula'], 'CH2O')
        combustion = O.empirical_formula({'combustion': {'sampleMass': 0.1000, 'co2Mass': 0.1466, 'h2oMass': 0.0600}})
        self.assertEqual(combustion['formula'], 'CH2O')
        self.assertEqual(O.molecular_formula('CH2O', 180.16)['formula'], 'C6H12O6')
        hydrate = O.hydrate_from_mass_loss('MgSO4', 0.48836, 0.51164)
        self.assertEqual(hydrate['formula'], 'MgSO4·7H2O')
        self.assertEqual(hydrate['waters'], 7)

    def test_stoichiometry(self):
        r1 = O.stoichiometry('2H2 + O2 -> 2H2O', {'H2': 4.0})
        self.assertEqual(r1['limiting'], 'H2')
        self.assertAlmostEqual(r1['products'][0]['mass'], 35.744047619, places=6)
        self.assertEqual(O.format_sig(r1['products'][0]['mass'], 3), '35.7')
        r2 = O.stoichiometry('2H2 + O2 -> 2H2O', {'H2': 10.0, 'O2': 32.0})
        self.assertEqual(r2['limiting'], 'O2')
        self.assertAlmostEqual(r2['products'][0]['mass'], 36.03225, places=4)
        self.assertEqual(O.format_sig(r2['products'][0]['mass'], 3), '36')
        self.assertAlmostEqual(r2['excess'][0]['mass'], 5.96775, places=4)
        self.assertEqual(r2['excess'][0]['formula'], 'H2')
        self.assertAlmostEqual(O.percent_yield(30, 36)['percent'], 83.333333333, places=6)

    def test_acid_base(self):
        self.assertEqual(f"{O.strong_acid_ph(0.010)['pH']:.2f}", '2.00')
        weak = O.weak_acid_ph(0.10, 1.8e-5)
        self.assertEqual(f"{weak['pH']:.2f}", '2.88')
        self.assertAlmostEqual(weak['pH'], 2.8752770615, places=8)
        self.assertNotEqual(f"{weak['approximatePH']:.2f}", '2.88')
        self.assertEqual(f"{O.strong_base_ph(0.010)['pH']:.2f}", '12.00')
        self.assertEqual(f"{O.weak_base_ph(0.10, 1.8e-5)['pH']:.2f}", '11.12')
        buf = O.buffer_ph(0.10, 0.10, O.pka_from_ka(1.8e-5))
        self.assertEqual(f"{buf['pH']:.2f}", '4.74')
        self.assertEqual(f"{O.titration_strong(0.100, 25.0, 0.100, 10.0)['pH']:.2f}", '1.37')
        self.assertEqual(O.titration_strong(0.100, 25.0, 0.100, 25.0)['pH'], 7.0)

    def test_gas_and_dilution(self):
        gas = O.ideal_gas(n=1.00, T=273.15, P=1.0)
        self.assertEqual(O.format_sig(gas['V'], 3), '22.4')
        self.assertAlmostEqual(gas['V'], 22.4139695229, places=9)
        self.assertAlmostEqual(O.molar_volume(273.15, 1.0), gas['V'], places=12)
        self.assertEqual(O.dilution(C1=2.0, V1=50, C2=0.50)['V2'], 200.0)
        self.assertEqual(O.dilution(V1=50, C2=0.50, V2=200)['C1'], 2.0)

    def test_electrochemistry_thermochemistry(self):
        self.assertEqual(O.e_cell('Cu2+/Cu', 'Zn2+/Zn'), 1.1)
        self.assertAlmostEqual(O.nernst(1.10, 2, 10), 1.070420325, places=8)
        far = O.faraday(2.0, 1800, 2, 63.546)
        self.assertAlmostEqual(far['charge'], 3600.0, places=9)
        self.assertAlmostEqual(far['mass'], 1.185494183, places=8)
        self.assertAlmostEqual(O.hess([[1, -393.51], [2, -285.83]], [[1, -74.81], [2, 0]]), -890.36, places=9)
        self.assertEqual(O.q_calorimetry(100, 4.184, 10), 4184.0)
        self.assertAlmostEqual(O.gibbs(100, 200, 298.15), 40.37, places=9)
        self.assertAlmostEqual(O.equilibrium_from_gibbs(-50, 298.15), 574938003.485542, places=2)
        self.assertAlmostEqual(O.cell_potential_from_gibbs(-212.3, 2), 1.100167, places=5)


class OracleParserTests(unittest.TestCase):
    def test_parser_cases(self):
        cases = [
            ('H2O', {'H': 2, 'O': 1}, 0),
            ('CuSO4·5H2O', {'Cu': 1, 'S': 1, 'O': 9, 'H': 10}, 0),
            ('CuSO4.5H2O', {'Cu': 1, 'S': 1, 'O': 9, 'H': 10}, 0),
            ('Al2(SO4)3', {'Al': 2, 'S': 3, 'O': 12}, 0),
            ('Ca(OH)2', {'Ca': 1, 'O': 2, 'H': 2}, 0),
            ('K4[Fe(CN)6]', {'K': 4, 'Fe': 1, 'C': 6, 'N': 6}, 0),
            ('Fe2+', {'Fe': 1}, 2),
            ('Fe^2+', {'Fe': 1}, 2),
            ('Fe^{2+}', {'Fe': 1}, 2),
            ('Fe+2', {'Fe': 1}, 2),
            ('MnO4^-', {'Mn': 1, 'O': 4}, -1),
            ('MnO4-', {'Mn': 1, 'O': 4}, -1),
            ('SO4^2-', {'S': 1, 'O': 4}, -2),
            ('SO4^{2-}', {'S': 1, 'O': 4}, -2),
            ('Cr2O7^2-', {'Cr': 2, 'O': 7}, -2),
            ('NH4+', {'N': 1, 'H': 4}, 1),
            ('OH-', {'O': 1, 'H': 1}, -1),
            ('[Fe(CN)6]^3-', {'Fe': 1, 'C': 6, 'N': 6}, -3),
            ('Hg2^2+', {'Hg': 2}, 2),
            ('O2^-', {'O': 2}, -1),
            ('O2-', {'O': 1}, -2),
            ('^{238}U', {'U': 1}, 0),
            ('^{14}_{6}C', {'C': 1}, 0),
            ('\\ce{MnO4^-}', {'Mn': 1, 'O': 4}, -1),
            ('H2O(l)', {'H': 2, 'O': 1}, 0),
            ('e-', {}, -1),
        ]
        for formula, elements, charge in cases:
            parsed = O.parse_formula(formula)
            self.assertEqual(parsed['elements'], elements, formula)
            self.assertEqual(parsed['charge'], charge, formula)

    def test_parser_errors(self):
        with self.assertRaises(ValueError):
            O.parse_formula('Xx2O')
        with self.assertRaises(ValueError):
            O.parse_formula('Ca(OH2')
        with self.assertRaises(ValueError):
            O.parse_formula('')

    def test_additional_values(self):
        self.assertEqual(O.format_sig(O.molar_mass('CuSO4·5H2O')), '249.68')
        self.assertEqual(O.format_sig(O.molar_mass('C6H12O6')), '180.16')
        comp = O.percent_composition('H2SO4')['elements']
        self.assertAlmostEqual(sum(comp.values()), 100.0, places=9)
        self.assertAlmostEqual(O.molarity_from_mass(5.844, 58.44, 0.5), 0.2, places=12)
        self.assertAlmostEqual(O.molarity_from_mass_percent(98.0, 1.84, 98.072), 18.38649156, places=6)
        self.assertAlmostEqual(O.mix_solutions([{'C': 1.0, 'V': 100.0}, {'C': 2.0, 'V': 150.0}])['C'], 1.6, places=12)
        self.assertAlmostEqual(O.molality_from_mass(0.50, 58.44, 0.250), 0.03422313, places=8)
        self.assertEqual(O.mass_percent(25, 125), 20.0)
        self.assertEqual(O.mole_fraction(0.25, 0.75), 0.25)
        self.assertEqual(O.ppm(0.005, 1.0), 5000.0)
        self.assertAlmostEqual(O.combined_gas_law(P1=1, V1=2, T1=300, P2=2, T2=300)['V2'], 1.0, places=12)
        self.assertAlmostEqual(O.gas_density(44.009, 273.15, 1.0), 1.9635, places=3)
        self.assertAlmostEqual(O.molar_mass_from_density(1.9635, 273.15, 1.0), 44.009, places=2)
        self.assertAlmostEqual(O.graham(2.016, 4.0026), 1.409048, places=5)
        self.assertAlmostEqual(O.dalton(1.0, {'N2': 0.78, 'O2': 0.21, 'Ar': 0.01})['partial']['N2'], 0.78, places=12)
        self.assertAlmostEqual(O.pressure_to_atm(101325, 'Pa'), 1.0, places=12)
        self.assertEqual(O.volume_to_litre(250, 'mL'), 0.25)
        self.assertEqual(O.temperature_to_kelvin(25, 'C'), 298.15)
        self.assertLess(O.vdw_pressure(1, 22.414, 273.15, 3.59, 0.0427), O.ideal_gas(n=1, V=22.414, T=273.15)['P'])
        v = O.vdw_volume(1, 273.15, 1, 3.59, 0.0427)
        self.assertAlmostEqual(O.vdw_pressure(1, v, 273.15, 3.59, 0.0427), 1.0, places=9)

    def test_format_helpers(self):
        self.assertEqual(O.format_sig(18.015, 5), '18.015')
        self.assertEqual(O.format_sig(58.44, 5), '58.44')
        self.assertEqual(O.format_sig(100.086, 5), '100.09')
        self.assertEqual(O.format_sig(35.744, 3), '35.7')
        self.assertEqual(O.format_sig(36.032, 3), '36')
        self.assertEqual(O.format_sig(22.4139695229, 3), '22.4')
        self.assertEqual(O.format_fixed(11.19067, 2), '11.19')
        self.assertEqual(O.format_fixed(88.80932, 2), '88.81')
        self.assertEqual(O.format_sig(0), '0')

    def test_batch_cli(self):
        requests = [
            {'op': 'molarMass', 'formula': 'H2O'},
            {'op': 'weakAcidPH', 'C': 0.10, 'Ka': 1.8e-5},
            {'op': 'dilution', 'C1': 2.0, 'V1': 50, 'C2': 0.50},
            {'op': 'molarMass', 'formula': 'Xx2O'},
        ]
        proc = subprocess.run(
            [sys.executable, str(PACK / 'src' / 'oracle.py'), '--batch'],
            input=json.dumps(requests), text=True, encoding="utf-8", capture_output=True, check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        out = json.loads(proc.stdout)
        self.assertEqual(len(out), 4)
        self.assertTrue(out[0]['ok'])
        self.assertEqual(out[0]['value'], 18.015)
        self.assertAlmostEqual(out[1]['value']['pH'], 2.875277, places=5)
        self.assertEqual(out[2]['value']['V2'], 200.0)
        self.assertFalse(out[3]['ok'])
        self.assertIn('Unknown element', out[3]['error'])


if __name__ == '__main__':
    unittest.main()
