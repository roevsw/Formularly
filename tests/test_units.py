"""Unit tests for units.py (run with python3 -m unittest -v)."""
from __future__ import annotations

import json
import math
import os
import unittest
from fractions import Fraction

from equation_editor import units
from equation_editor.units import (
    Quantity, Unit, UnitError, constant_quantity, constant_value, constants_by_category,
    convert, convert_exact, convert_units_tool, convert_value, dimension_label,
    format_constant, format_number, format_rational, format_unit, get_constant,
    has_constant, list_constants, list_units, lookup_unit, parse_query,
    parse_quantity, parse_unit, quantity, search_constants, to_fraction,
)

HERE = os.path.dirname(os.path.abspath(__file__))
_FIXTURE_CANDIDATES = [
    os.path.join(HERE, 'parity-fixtures.json'),
    os.path.join(HERE, '..', 'parity-fixtures.json'),
    os.path.join(HERE, '..', '..', 'parity-fixtures.json'),
    os.path.join(HERE, '..', 'tests', 'parity-fixtures.json'),
    os.path.join(HERE, '..', '..', 'tests', 'parity-fixtures.json'),
]
_FIXTURE_PATH = next((path for path in _FIXTURE_CANDIDATES if os.path.isfile(path)), None)
if _FIXTURE_PATH is None:
    raise FileNotFoundError('parity-fixtures.json not found next to the test suite')
with open(_FIXTURE_PATH, encoding='utf-8') as fh:
    FIXTURES = json.load(fh)


def approx(actual: float, expected: float, eps: float = 1e-12) -> None:
    scale = max(1.0, abs(expected))
    if abs(actual - expected) > eps * scale:
        raise AssertionError(f'{actual!r} != {expected!r}')


class TestFormatting(unittest.TestCase):
    def test_shared_format_fixtures(self):
        for case in FIXTURES['formats']:
            with self.subTest(value=case['value'], options=case['options']):
                self.assertEqual(format_number(case['value'], **case['options']), case['expected'])

    def test_number_parsing_is_decimal_exact(self):
        self.assertEqual(to_fraction('0.1') + to_fraction('0.2'), Fraction(3, 10))
        self.assertEqual(str(to_fraction('0.1') + to_fraction('0.2')), '3/10')
        self.assertEqual(format_number(to_fraction('0.1') + to_fraction('0.2')), '0.3')
        self.assertEqual(format_number(to_fraction('1/3') + to_fraction('1/6')), '0.5')
        self.assertEqual(to_fraction(0.1) + to_fraction(0.2), Fraction(3, 10))
        self.assertEqual(to_fraction('.5'), Fraction(1, 2))
        self.assertEqual(to_fraction('1.602176634e-19'), Fraction('1.602176634e-19'))
        self.assertEqual(format_rational('3/4'), '3/4')
        with self.assertRaises(UnitError):
            to_fraction('abc')
        with self.assertRaises(UnitError):
            format_number(1, sigfigs=0)

    def test_notation_and_rounding_options(self):
        self.assertEqual(format_number('1/3', sigfigs=3, format='scientific', notation='E'), '3.33E-1')
        self.assertEqual(format_number('1234', sigfigs=4, format='scientific', notation='×10^'), '1.234×10³')
        self.assertEqual(format_number('1/3', sigfigs=4, rounding='floor'), '0.3333')
        self.assertEqual(format_number('-1/3', sigfigs=4, rounding='floor'), '-0.3334')
        self.assertEqual(format_number('-1/3', sigfigs=4, rounding='ceiling'), '-0.3333')
        self.assertEqual(format_number('4/3', mixed=True), '1 1/3')


class TestUnitParsing(unittest.TestCase):
    def test_symbols_prefixes_and_compounds(self):
        cases = [
            ('m', 'm', '1', {'L': 1}),
            ('km', 'km', '1000', {'L': 1}),
            ('kilometers', 'km', '1000', {'L': 1}),
            ('µm', 'µm', '1/1000000', {'L': 1}),
            ('um', 'um', '1/1000000', {'L': 1}),
            ('mm', 'mm', '1/1000', {'L': 1}),
            ('Mm', 'Mm', '1000000', {'L': 1}),
            ('mg', 'mg', '1/1000000', {'M': 1}),
            ('km/h', 'km/h', '5/18', {'L': 1, 'T': -1}),
            ('m/s^2', 'm/s²', '1', {'L': 1, 'T': -2}),
            ('m s^-2', 'm/s²', '1', {'L': 1, 'T': -2}),
            ('kg·m/s²', 'kg·m/s²', '1', {'L': 1, 'M': 1, 'T': -2}),
            ('N·m', 'N·m', '1', {'L': 2, 'M': 1, 'T': -2}),
            ('J mol^-1 K^-1', 'J/(mol·K)', '1', {'L': 2, 'M': 1, 'N': -1, 'T': -2, 'Θ': -1}),
            ('m^(1/2)', 'm^(1/2)', '1', {'L': '1/2'}),
            ('m^0.5', 'm^(1/2)', '1', {'L': '1/2'}),
            ('cm²', 'cm²', '1/10000', {'L': 2}),
            ('square meter', 'm²', '1', {'L': 2}),
            ('cubic centimeter', 'cm³', '1/1000000', {'L': 3}),
            ('1/s', '1/s', '1', {'T': -1}),
            ('nautical mile per hour', 'nmi/h', '463/900', {'L': 1, 'T': -1}),
            ('kWh', 'kWh', '3600000', {'L': 2, 'M': 1, 'T': -2}),
            ('MWh', 'MWh', '3600000000', {'L': 2, 'M': 1, 'T': -2}),
            ('mM', 'mM', '1', {'L': -3, 'N': 1}),
            ('µM', 'µM', '1/1000', {'L': -3, 'N': 1}),
            ('MiB', 'MiB', '8388608', {'B': 1}),
            ('GiB', 'GiB', '8589934592', {'B': 1}),
            ('kB', 'kB', '8000', {'B': 1}),
            ('°C', '°C', '1', {'Θ': 1}),
            ('C', 'C', '1', {'I': 1, 'T': 1}),
            ('F', 'F', '1', {'I': 2, 'L': -2, 'M': -1, 'T': 4}),
            ('°F', '°F', '5/9', {'Θ': 1}),
            ('deg', '°', str(Fraction('3.141592653589793238462643383279502884197169399375105820974944') / 180), {'A': 1}),
            ("'", 'ft', '381/1250', {'L': 1}),
        ]
        for text, display, factor, dims in cases:
            with self.subTest(unit=text):
                u = parse_unit(text)
                self.assertEqual(str(u.factor), factor)
                self.assertEqual(format_unit(u), display)
                self.assertEqual(u.dims, dims)
        self.assertFalse(parse_unit('arcmin').exact_factor)
        approx(parse_unit('arcmin').factor.__float__(), math.pi / 10800, 1e-15)
        self.assertEqual(format_unit(parse_unit('J mol^-1 K^-1'), unicode=False), 'J/(mol*K)')
        self.assertEqual(parse_unit('kg m^2 / (s^3 A)').dims['I'], -1)
        self.assertEqual(parse_unit('m^2/s^2').dims['L'], 2)
        self.assertEqual(format_unit(parse_unit('m^2/s^2')), 'm²/s²')
        self.assertEqual(parse_unit('PiB').symbol, 'PiB')
        self.assertEqual(parse_unit('kb').symbol, 'kb')
        self.assertEqual(str(parse_unit('EiB').factor), '9223372036854775808')
        self.assertEqual(str(parse_unit('YiB').factor), str(8 * 1024 ** 8))
        self.assertEqual(parse_unit('R').symbol, '°R')
        self.assertTrue(parse_unit('').is_dimensionless())
        self.assertEqual(parse_unit('°C').offset, Fraction(5463, 20))
        self.assertEqual(parse_unit('°C').kind, 'temp')
        self.assertEqual(parse_unit('Δ°C').kind, 'tempDiff')

    def test_invalid_units_raise_value_error(self):
        with self.assertRaises(ValueError) as ctx:
            parse_unit('furlongs')
        self.assertEqual(ctx.exception.code, 'UNKNOWN_UNIT')
        for bad in ('m//s', '(m', 'm^', '2 m', 'm @ s'):
            with self.subTest(bad=bad), self.assertRaises(UnitError):
                parse_unit(bad)
        with self.assertRaises(UnitError) as ctx:
            parse_unit('°C/s')
        self.assertEqual(ctx.exception.code, 'AFFINE_TEMPERATURE')
        self.assertIsNone(lookup_unit('nope'))
        self.assertEqual(lookup_unit('km').symbol, 'km')


class TestConversions(unittest.TestCase):
    def test_shared_conversion_fixtures(self):
        for case in FIXTURES['conversions']:
            with self.subTest(query=case['query']):
                r = parse_query(case['query'])
                self.assertEqual(r['exact'], case['exact'])
                approx(r['result'], case['result'])
                self.assertEqual(r['formatted'], case['formatted'])
                self.assertTrue(r['ok'])
                self.assertEqual(len(r['steps']), 3)
                self.assertTrue(r['dimension_label'])

    def test_shared_exact_conversion_fixtures(self):
        for case in FIXTURES['exact_conversions']:
            with self.subTest(case=case):
                r = convert(case['value'], case['from'], case['to'])
                self.assertEqual(r['exact'], case['exact'])
                approx(r['result'], case['result'])
        self.assertEqual(convert_exact('1', 'in', 'cm'), Fraction(127, 50))
        self.assertEqual(convert_value('1', 'kWh', 'J'), 3600000.0)

    def test_existing_units_api_contract(self):
        cases = [
            ('10 km to miles', 6.213711922),
            ('3 ft in m', 0.9144),
            ('1 in to cm', 2.54),
            ('60 mph to m/s', 26.8224),
            ('1 kWh -> J', 3600000.0),
            ('1 GiB to MB', 1073.741824),
            ('1 day to s', 86400.0),
            ('5 kg m/s^2 to N', 5.0),
        ]
        for query, expected in cases:
            with self.subTest(query=query):
                r = parse_query(query)
                self.assertAlmostEqual(r['result'], expected, places=6)
                for key in ('ok', 'input_value', 'from_unit', 'to_unit', 'result', 'value',
                            'formatted', 'expression', 'dimensions', 'dimension_label', 'steps'):
                    self.assertIn(key, r)
        self.assertAlmostEqual(convert(100, '°C', 'K')['result'], 373.15, places=6)
        self.assertAlmostEqual(convert(32, '°F', '°C')['result'], 0.0, places=6)
        self.assertAlmostEqual(convert(0, '°C', '°F')['result'], 32.0, places=6)
        with self.assertRaises(ValueError):
            convert(1, 'm', 's')
        self.assertAlmostEqual(parse_query('1 eV to J')['result'], 1.602176634e-19, places=25)
        result = convert_units_tool({'query': '72 °F in °C'})
        self.assertTrue(result['ok'])
        self.assertAlmostEqual(result['result'], 22.2222222, places=5)
        self.assertEqual(result['query'], '72 °F in °C')
        result2 = convert_units_tool({'value': 100, 'from_unit': '°C', 'to_unit': '°F'})
        self.assertEqual(result2['result'], 212.0)
        with self.assertRaises(ValueError):
            convert_units_tool({})

    def test_query_phrasings_and_errors(self):
        self.assertEqual(parse_query('convert 5 kg to lb')['exact'], '500000000/45359237')
        self.assertEqual(parse_query('what is 1 day in hours')['result'], 24.0)
        self.assertEqual(parse_query('5 m/s = km/h')['result'], 18.0)
        self.assertEqual(parse_query('1 in in cm')['result'], 2.54)
        self.assertEqual(parse_query('how many cm in 5 m')['result'], 500.0)
        self.assertEqual(parse_query('km to m', 5)['result'], 5000.0)
        with self.assertRaises(UnitError) as ctx:
            parse_query('1 m to s')
        self.assertEqual(ctx.exception.code, 'INCOMPATIBLE_DIMENSIONS')
        with self.assertRaises(UnitError) as ctx:
            parse_query('hello world')
        self.assertEqual(ctx.exception.code, 'QUERY_SYNTAX')
        with self.assertRaises(UnitError):
            parse_query('')


class TestQuantities(unittest.TestCase):
    def test_exact_arithmetic_and_dimensions(self):
        add = quantity('0.1 m').add(quantity('0.2 m'))
        self.assertEqual(str(add.value), '3/10')
        self.assertEqual(add.format(), '0.3 m')
        self.assertEqual(quantity('1/3 m').add(quantity('1/6 m')).format(fraction=True), '1/2 m')
        self.assertEqual(quantity('2 m').add(quantity('30 cm')).format(), '2.3 m')
        self.assertEqual(quantity('1 km').add(quantity('500 m')).format(), '1.5 km')
        self.assertEqual(quantity('500 m').add(quantity('1 km')).format(), '1500 m')
        self.assertEqual(quantity('5 m').sub(quantity('200 cm')).format(), '3 m')
        self.assertEqual(quantity(2, 'm').mul(quantity(3, 'm')).format(), '6 m²')
        self.assertEqual(quantity(2, 'm').mul(quantity(3, 'm')).format(unicode=False), '6 m^2')
        self.assertEqual(quantity(5, 'm').div(quantity(2, 's')).format(), '2.5 m/s')
        self.assertEqual(quantity(5, 'm').div(quantity(2, 's')).format(fraction=True), '5/2 m/s')
        self.assertEqual(quantity(2, 'm').pow(3).format(), '8 m³')
        self.assertEqual(quantity(9, 'm^2').sqrt().format(), '3 m')
        self.assertEqual(quantity(27, 'm^3').cbrt().format(), '3 m')
        self.assertEqual(quantity(1, 'km').div(quantity(500, 'm')).format(), '2')
        self.assertEqual(quantity(50, '%').mul(200).format(), '100')
        self.assertEqual(quantity(1, 'N').mul(quantity(1, 'm')).to('J').format(), '1 J')
        self.assertEqual(quantity(5, 'kg m/s^2').simplify().format(), '5 N')
        self.assertEqual(quantity(1, 'J').div(quantity(1, 's')).simplify().format(), '1 W')
        self.assertEqual(quantity(2, 'km').mul(quantity(3, 'm')).to('m^2').format(), '6000 m²')
        self.assertEqual(quantity('60 mph').to_base().format(), '26.8224 m/s')
        self.assertEqual(quantity('50 %').to_base().format(), '0.5')
        self.assertEqual(quantity('3/2 m').format(fraction=True), '3/2 m')
        self.assertEqual(quantity('3/2 m').format(mixed=True), '1 1/2 m')
        self.assertEqual(quantity('5 m').to('cm').format(), '500 cm')
        self.assertEqual(quantity('5 m').to('ft').format(), '16.4041994751 ft')
        self.assertTrue(quantity(2, 'm').sqrt().is_approximate)
        self.assertFalse(quantity(9, 'm^2').sqrt().is_approximate)
        self.assertTrue(quantity('1 m').equals(quantity('100 cm')))
        self.assertEqual(quantity('1 m').compare(quantity('100 cm')), 0)
        self.assertFalse(quantity('1 m').equals(quantity('1 s')))
        with self.assertRaises(UnitError):
            quantity('1 m').add(quantity('1 s'))
        with self.assertRaises(UnitError):
            quantity('1 m').sub(quantity('1 s'))
        with self.assertRaises(UnitError):
            quantity('1 m').compare(quantity('1 s'))
        with self.assertRaises(UnitError):
            quantity('1 m').div(quantity('0 s'))
        with self.assertRaises(UnitError):
            quantity('-4 m^2').sqrt()

    def test_temperatures(self):
        self.assertEqual(quantity(100, '°C').to('°F').format(), '212 °F')
        self.assertEqual(quantity(-40, '°C').to('°F').format(), '-40 °F')
        self.assertEqual(quantity(0, 'K').to('°C').format(), '-273.15 °C')
        self.assertEqual(quantity(32, '°F').to('K').format(), '273.15 K')
        self.assertEqual(quantity(300, 'K').to('°C').format(), '26.85 °C')
        self.assertEqual(quantity(100, '°C').sub(quantity(20, '°C')).format(), '80 ΔK')
        self.assertEqual(quantity(100, '°C').sub(quantity(20, '°C')).to('Δ°F').format(), '144 Δ°F')
        self.assertEqual(quantity(100, '°C').add(quantity(10, 'Δ°C')).format(), '110 °C')
        self.assertEqual(quantity(100, '°C').add(quantity(18, 'Δ°F')).format(), '110 °C')
        self.assertEqual(quantity(100, '°C').add(quantity(10, 'K')).format(), '110 °C')
        self.assertEqual(quantity(100, '°C').sub(quantity(10, 'Δ°C')).format(), '90 °C')
        self.assertEqual(quantity(100, '°C').sub(quantity(10, 'K')).format(), '90 °C')
        self.assertEqual(quantity(100, '°C').add(quantity(10, 'K')).sub(quantity(10, 'K')).format(), '100 °C')
        self.assertEqual(quantity(300, 'K').sub(quantity(20, '°C')).format(), '6.85 ΔK')
        self.assertEqual(quantity(300, 'K').add(quantity(10, 'K')).format(), '310 K')
        self.assertEqual(quantity(300, 'K').sub(quantity(10, 'K')).format(), '290 K')
        self.assertEqual(quantity(212, '°F').sub(quantity(100, '°C')).format(), '0 ΔK')
        self.assertEqual(quantity(10, 'Δ°C').to('K').format(), '10 K')
        self.assertEqual(quantity(18, 'Δ°F').to('Δ°C').format(), '10 Δ°C')
        self.assertEqual(quantity(100, '°C').to_base().format(), '373.15 K')
        with self.assertRaises(UnitError) as ctx:
            quantity(100, '°C').add(quantity(20, '°C'))
        self.assertEqual(ctx.exception.code, 'AFFINE_TEMPERATURE')
        with self.assertRaises(UnitError):
            quantity(20, '°C').mul(2)
        with self.assertRaises(UnitError) as ctx:
            quantity(100, '°C').to('Δ°C')
        self.assertEqual(ctx.exception.code, 'TEMPERATURE_KIND')
        with self.assertRaises(UnitError):
            quantity(10, 'Δ°C').to('°C')
        with self.assertRaises(UnitError):
            quantity(100, '°C').to('m')

    def test_parsing_formatting_and_json(self):
        self.assertEqual(parse_quantity('9.81 m/s^2').format(), '9.81 m/s²')
        self.assertEqual(parse_quantity('-40 °C').format(), '-40 °C')
        self.assertEqual(parse_quantity('−40 °C').format(), '-40 °C')
        self.assertEqual(parse_query('−40 °C to °F')['result'], -40.0)
        self.assertEqual(parse_quantity('1/2 in').to('mm').format(), '12.7 mm')
        self.assertEqual(parse_quantity('3 1/2 ft').to('in').format(), '42 in')
        self.assertEqual(parse_quantity('5').format(), '5')
        self.assertEqual(parse_quantity('1e3 m').format(), '1000 m')
        self.assertEqual(quantity(50, '%').format(), '50%')
        self.assertEqual(quantity(30, '°').format(), '30°')
        self.assertEqual(quantity(30, '°C').format(space=False), '30°C')
        self.assertEqual(quantity(1, 'm').format(unit=False), '1')
        q = quantity('5/2 m/s')
        round_trip = Quantity.from_json(json.loads(json.dumps(q.to_json())))
        self.assertEqual(round_trip.format(fraction=True), '5/2 m/s')
        self.assertEqual(round_trip.value, q.value)
        with self.assertRaises(UnitError):
            parse_quantity('m/s')
        with self.assertRaises(UnitError):
            parse_quantity('')
        self.assertEqual(Quantity('3/2 m').format(fraction=True), '3/2 m')
        self.assertEqual(dimension_label({'L': 1, 'T': -1}), 'length · time^-1')
        self.assertEqual(dimension_label({}), 'dimensionless')


class TestConstants(unittest.TestCase):
    def test_shared_constant_fixtures(self):
        self.assertEqual(list_constants('2022').__len__(), 80)
        self.assertEqual(list_constants('2018').__len__(), 80)
        for case in FIXTURES['constants']:
            for edition in ('2018', '2022'):
                with self.subTest(constant=case['id'], edition=edition):
                    r = get_constant(case['id'], edition)
                    self.assertEqual(r['value_string'], case['value' + edition])
                    self.assertEqual(r['uncertainty_string'], case['uncertainty' + edition])
                    self.assertEqual(r['exact'], case['exact' + edition])
                    self.assertEqual(r['unit'], case['unit'])
                    self.assertEqual(r['source'], f'CODATA {edition}')
        for edition in ('2018', '2022'):
            for r in list_constants(edition):
                self.assertIsInstance(r['unit_object'], Unit, r['id'])
                self.assertEqual(r['quantity'].value, r['value'], r['id'])

    def test_lookup_search_and_formatting(self):
        self.assertEqual(get_constant('c')['id'], 'speed_of_light')
        self.assertEqual(get_constant('speed of light')['id'], 'speed_of_light')
        self.assertEqual(get_constant('h')['id'], 'planck_constant')
        self.assertEqual(get_constant('ħ')['id'], 'reduced_planck_constant')
        self.assertEqual(get_constant('hbar')['id'], 'reduced_planck_constant')
        self.assertEqual(get_constant('N_A')['id'], 'avogadro_constant')
        self.assertEqual(get_constant('NA')['id'], 'avogadro_constant')
        self.assertEqual(get_constant('k_B')['id'], 'boltzmann_constant')
        self.assertEqual(get_constant('kB')['id'], 'boltzmann_constant')
        self.assertEqual(get_constant('epsilon0')['id'], 'vacuum_permittivity')
        self.assertEqual(get_constant('ε₀')['id'], 'vacuum_permittivity')
        self.assertEqual(get_constant('mu0')['id'], 'vacuum_permeability')
        self.assertEqual(get_constant('m_e')['id'], 'electron_mass')
        self.assertEqual(get_constant('M_e')['id'], 'electron_molar_mass')
        self.assertEqual(get_constant('planck')['id'], 'planck_constant')
        self.assertEqual(get_constant('alpha', '2018')['value_string'], '7.2973525693e-3')
        self.assertEqual(get_constant('alpha', '2022')['value_string'], '7.2973525643e-3')
        self.assertTrue(has_constant('c'))
        self.assertFalse(has_constant('nonsense_constant'))
        with self.assertRaises(UnitError) as ctx:
            get_constant('nonsense_constant')
        self.assertEqual(ctx.exception.code, 'UNKNOWN_CONSTANT')
        with self.assertRaises(UnitError) as ctx:
            get_constant('c', '1998')
        self.assertEqual(ctx.exception.code, 'CODATA_EDITION')
        hits = [r['id'] for r in search_constants('planck')]
        self.assertIn('planck_constant', hits)
        self.assertIn('planck_length', hits)
        self.assertIn('reduced_planck_constant', hits)
        self.assertEqual(len(search_constants('')), 80)
        atomic = constants_by_category('atomic')
        self.assertGreater(len(atomic), 10)
        self.assertTrue(all(r['category'] == 'atomic' for r in atomic))
        self.assertEqual(format_constant('c'), '299792458 m s^-1')
        self.assertEqual(format_constant('G', uncertainty=True), '6.6743e-11 ± 1.5e-15 m^3 kg^-1 s^-2')
        self.assertEqual(format_constant('e'), '1.602176634e-19 C')
        self.assertFalse(get_constant('G')['exact'])
        self.assertAlmostEqual(float(get_constant('G')['uncertainty']), 1.5e-15, places=27)
        self.assertEqual(get_constant('zero_celsius')['value'], Fraction(5463, 20))
        self.assertEqual(constant_value('c'), 299792458.0)

    def test_defining_relations(self):
        c = get_constant('speed_of_light')['value']
        h = get_constant('planck_constant')['value']
        e = get_constant('elementary_charge')['value']
        kB = get_constant('boltzmann_constant')['value']
        NA = get_constant('avogadro_constant')['value']
        self.assertEqual(NA * kB, get_constant('molar_gas_constant')['value'])
        self.assertEqual(NA * e, get_constant('faraday_constant')['value'])
        self.assertEqual(e, get_constant('electron_volt')['value'])
        pi = Fraction('3.141592653589793238462643383279502884197169399375105820974944')
        hbar = get_constant('reduced_planck_constant')['value']
        approx(float(hbar / (h / (2 * pi))), 1.0, 1e-35)
        approx(float(h * c / kB / get_constant('second_radiation_constant')['value']), 1.0, 1e-35)
        approx(float((2 * e * e / h) / get_constant('conductance_quantum')['value']), 1.0, 1e-35)
        sigma = 2 * pi ** 5 * kB ** 4 / (15 * h ** 3 * c ** 2)
        approx(float(sigma / get_constant('stefan_boltzmann_constant')['value']), 1.0, 1e-35)
        self.assertEqual(constant_quantity('h').to('eV s').format(sigfigs=12), '4.13566769692e-15 eV·s')
        self.assertEqual(constant_quantity('electron_mass').to('u').format(sigfigs=10), '0.000548579909 u')
        self.assertEqual(constant_quantity('zero_celsius').to('°C').format(), '0 °C')

    def test_registry_integrity(self):
        defs = list_units()
        self.assertGreaterEqual(len(defs), 120)
        for d in defs:
            self.assertIn(d['symbol'], units.UNITS)
            self.assertIn(d['kind'], ('linear', 'temp', 'tempDiff'))
        for file in ('units.py',):
            with open(os.path.join(HERE, '..', 'equation_editor', file), encoding='utf-8') as fh:
                source = fh.read()
            self.assertNotRegex(source, r'\beval\s*\(|\bexec\s*\(')


if __name__ == '__main__':
    unittest.main()
