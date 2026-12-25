"""Acceptance and unit tests for the Formularly gas-laws engine (Python).

Run with: python3 -m unittest discover -s tests -p 'test_*.py'
"""
from __future__ import annotations

import json
import math
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from equation_editor import gaslaws as G  # noqa: E402

DATA = json.loads((ROOT / "data" / "gas-data.json").read_text(encoding="utf-8"))
FIXTURES = json.loads((ROOT / "data" / "gas-cases.json").read_text(encoding="utf-8"))


def snake(name: str) -> str:
    return re.sub(r"(?<!^)(?=[A-Z])", "_", name).lower()


class GasLawsTest(unittest.TestCase):
    maxDiff = None

    # -- helpers ---------------------------------------------------------
    def assertOk(self, result, label=""):
        self.assertTrue(result.get("ok"), f"{label}: expected ok, got {result.get('error')}")
        self.assertIn("kind", result)
        steps = result.get("steps")
        self.assertIsInstance(steps, list, label)
        self.assertGreater(len(steps), 0, label)
        for step in steps:
            self.assertIsInstance(step["title"], str)
            self.assertIsInstance(step["detail"], str)

    def assertErrorCode(self, result, code, label=""):
        self.assertFalse(result.get("ok"), f"{label}: expected failure {code}")
        self.assertEqual(result["error"]["code"], code, f"{label}: {result['error']}")
        self.assertIsInstance(result["error"]["message"], str)
        self.assertGreater(len(result["error"]["message"]), 5)

    def assertApprox(self, actual, expected, rel=1e-9, abs_=1e-12, label=""):
        self.assertIsInstance(actual, (int, float), f"{label}: expected a number")
        self.assertTrue(
            math.isclose(actual, expected, rel_tol=rel, abs_tol=abs_),
            f"{label}: {actual!r} vs {expected!r}",
        )

    def assertDeepClose(self, actual, expected, rel=1e-12, label=""):
        if isinstance(expected, bool) or expected is None or isinstance(expected, str):
            self.assertEqual(actual, expected, label)
            return
        if isinstance(expected, (int, float)):
            self.assertApprox(actual, expected, rel, 1e-15, label)
            return
        if isinstance(expected, list):
            self.assertIsInstance(actual, list, label)
            self.assertEqual(len(actual), len(expected), label)
            for i, item in enumerate(expected):
                self.assertDeepClose(actual[i], item, rel, f"{label}[{i}]")
            return
        if isinstance(expected, dict):
            self.assertIsInstance(actual, dict, label)
            self.assertEqual(sorted(actual.keys()), sorted(expected.keys()), label)
            for key in expected:
                self.assertDeepClose(actual[key], expected[key], rel, f"{label}.{key}")
            return
        self.assertEqual(actual, expected, label)

    # -- data and constants ---------------------------------------------
    def test_data_file_and_module_constants_agree(self):
        self.assertEqual(G.GAS_CONSTANT, 8.31446261815324)
        self.assertEqual(G.GAS_CONSTANT, DATA["gasConstant"]["J/(mol*K)"])
        self.assertEqual(G.BOLTZMANN_CONSTANT, DATA["boltzmannConstant"]["J/K"])
        self.assertDeepClose(G.GAS_CONSTANTS, DATA["gasConstant"], 1e-15, "gasConstant")
        self.assertDeepClose(G.STANDARD_CONDITIONS, DATA["standardConditions"], 1e-14, "standardConditions")
        for key, value in DATA["unitFactors"].items():
            self.assertDeepClose(G.UNIT_FACTORS[key], value, 1e-14, key)
        self.assertEqual(sorted(G.VAN_DER_WAALS), sorted(DATA["vanDerWaals"]["gases"]))
        for key, entry in DATA["vanDerWaals"]["gases"].items():
            self.assertEqual(G.VAN_DER_WAALS[key]["name"], entry["name"])
            self.assertEqual(G.VAN_DER_WAALS[key]["a"], entry["a"])
            self.assertEqual(G.VAN_DER_WAALS[key]["b"], entry["b"])
            self.assertEqual(sorted(G.VAN_DER_WAALS[key]["aliases"]), sorted(entry["aliases"]))
        self.assertEqual(G.VAN_DER_WAALS_UNITS, DATA["vanDerWaals"]["units"])
        source_names = " ".join(source["name"] for source in DATA["meta"]["sources"])
        self.assertRegex(source_names, "CODATA")
        self.assertRegex(source_names, "CRC Handbook")
        self.assertRegex(source_names, "IUPAC")

    def test_gas_constant_in_common_units(self):
        atm = G.gas_constant("L*atm/(mol*K)")
        self.assertOk(atm)
        self.assertApprox(atm["value"], 0.08205736608095968, 1e-12)
        self.assertApprox(G.gas_constant("L*bar/(mol*K)")["value"], 0.0831446261815324, 1e-12)
        self.assertApprox(G.gas_constant("J/(mol*K)")["value"], 8.31446261815324, 1e-12)
        self.assertApprox(G.gas_constant("cal/(mol*K)")["value"], 1.9872042586408316, 1e-12)
        self.assertApprox(G.gas_constant("L*torr/(mol*K)")["value"], 62.36359822152935, 1e-10)
        self.assertApprox(G.gas_constant("m3*Pa/(mol*K)")["value"], 8.31446261815324, 1e-12)
        self.assertErrorCode(G.gas_constant("furlongs"), "UNKNOWN_UNIT")

    def test_standard_conditions_presets(self):
        stp = G.molar_volume_preset("STP")
        self.assertOk(stp)
        self.assertApprox(stp["value"], 22.413969545014137, 1e-12)
        self.assertEqual(stp["formatted"], "22.41 L/mol")
        self.assertEqual(stp["T"]["value"], 273.15)
        self.assertEqual(stp["P"]["value"], 1)
        iupac = G.molar_volume_preset("STP_IUPAC")
        self.assertApprox(iupac["value"], 22.71095464148557, 1e-12)
        self.assertEqual(iupac["P"]["value"], 100)
        self.assertEqual(iupac["P"]["unit"], "kPa")
        satp = G.molar_volume_preset("SATP")
        self.assertApprox(satp["value"], 24.78957029602388, 1e-12)
        self.assertEqual(satp["T"]["value"], 298.15)
        self.assertApprox(iupac["value"], G.GAS_CONSTANT * 273.15 / 100000 * 1000, 1e-12)
        self.assertErrorCode(G.molar_volume_preset("NTP"), "UNKNOWN_PRESET")
        self.assertErrorCode(G.molar_volume_preset(""), "UNKNOWN_PRESET")

    # -- unit conversions -----------------------------------------------
    def test_pressure_conversions(self):
        self.assertApprox(G.convert_pressure(1, "atm", "Pa")["value"], 101325, 1e-12)
        self.assertApprox(G.convert_pressure(1, "atm", "kPa")["value"], 101.325, 1e-12)
        self.assertApprox(G.convert_pressure(1, "atm", "bar")["value"], 1.01325, 1e-12)
        self.assertApprox(G.convert_pressure(1, "atm", "torr")["value"], 760, 1e-10)
        self.assertApprox(G.convert_pressure(1, "atm", "mmHg")["value"], 760, 1e-10)
        self.assertApprox(G.convert_pressure(1, "atm", "psi")["value"], 14.69594877551345, 1e-9)
        self.assertApprox(G.convert_pressure(760, "torr", "atm")["value"], 1, 1e-12)
        self.assertApprox(G.convert_pressure(101325, "Pa", "atm")["value"], 1, 1e-12)
        self.assertApprox(G.convert_pressure(1, "bar", "kPa")["value"], 100, 1e-12)
        self.assertApprox(G.convert_pressure(1, "MPa", "bar")["value"], 10, 1e-12)
        self.assertApprox(G.convert_pressure(1, "hPa", "Pa")["value"], 100, 1e-12)
        self.assertApprox(G.convert_pressure(1, "mbar", "hPa")["value"], 1, 1e-12)
        self.assertApprox(G.convert_pressure(14.69594877551345, "psi", "atm")["value"], 1, 1e-9)
        self.assertApprox(G.convert_pressure(1, "Atmospheres", "pascals")["value"], 101325, 1e-12)
        self.assertApprox(G.convert_pressure(1, "ATM", "kPa")["value"], 101.325, 1e-12)
        self.assertApprox(G.convert_pressure(760, "mm Hg", "Pa")["value"], 101325, 1e-9)
        self.assertApprox(G.convert_pressure(1, "N/m^2", "Pa")["value"], 1, 1e-12)
        self.assertErrorCode(G.convert_pressure(1, "atm", "furlong"), "UNKNOWN_UNIT")
        self.assertErrorCode(G.convert_pressure(1, "bogus", "atm"), "UNKNOWN_UNIT")
        self.assertEqual(G.convert_pressure(1, "atm", "Pa")["unit"], "Pa")
        self.assertGreaterEqual(len(G.convert_pressure(1, "atm", "Pa")["steps"]), 2)

    def test_volume_mass_amount_molar_mass_density_speed(self):
        self.assertApprox(G.convert_volume(1, "L", "mL")["value"], 1000, 1e-9)
        self.assertApprox(G.convert_volume(1, "L", "cm^3")["value"], 1000, 1e-9)
        self.assertApprox(G.convert_volume(1, "L", "dm^3")["value"], 1, 1e-12)
        self.assertApprox(G.convert_volume(1, "L", "m^3")["value"], 0.001, 1e-12)
        self.assertApprox(G.convert_volume(1, "m^3", "L")["value"], 1000, 1e-9)
        self.assertApprox(G.convert_volume(1, "ft^3", "L")["value"], 28.316846592, 1e-12)
        self.assertApprox(G.convert_volume(1, "gal", "L")["value"], 3.785411784, 1e-12)
        self.assertApprox(G.convert_volume(22.414, "L", "mL")["value"], 22414, 1e-9)
        self.assertApprox(G.convert_volume(500, "liters", "m^3")["value"], 0.5, 1e-12)
        self.assertApprox(G.convert_volume(2, "litres", "cm3")["value"], 2000, 1e-9)

        self.assertApprox(G.convert_mass(1, "kg", "g")["value"], 1000, 1e-12)
        self.assertApprox(G.convert_mass(1, "lb", "g")["value"], 453.59237, 1e-12)
        self.assertApprox(G.convert_mass(1, "oz", "g")["value"], 28.349523125, 1e-12)
        self.assertApprox(G.convert_mass(500, "mg", "g")["value"], 0.5, 1e-12)

        self.assertApprox(G.convert_amount(1, "mol", "mmol")["value"], 1000, 1e-12)
        self.assertApprox(G.convert_amount(1, "mmol", "umol")["value"], 1000, 1e-9)
        self.assertApprox(G.convert_amount(1, "kmol", "mol")["value"], 1000, 1e-12)
        self.assertApprox(G.convert_amount(2.5, "mol", "mmol")["value"], 2500, 1e-12)

        self.assertApprox(G.convert_molar_mass(44.01, "g/mol", "kg/mol")["value"], 0.04401, 1e-12)
        self.assertApprox(G.convert_molar_mass(1, "kg/mol", "g/mol")["value"], 1000, 1e-12)
        self.assertApprox(G.convert_molar_mass(18.015, "g/mol", "Da")["value"], 18.015, 1e-12)
        self.assertApprox(G.convert_molar_mass(18.015, "g/mol", "g mmol^-1")["value"], 0.018015, 1e-12)

        self.assertApprox(G.convert_density(1, "g/L", "kg/m^3")["value"], 1, 1e-12)
        self.assertApprox(G.convert_density(1, "g/cm^3", "g/L")["value"], 1000, 1e-12)
        self.assertApprox(G.convert_density(1, "g/cm^3", "kg/m^3")["value"], 1000, 1e-12)
        self.assertApprox(G.convert_density(1000, "kg/m^3", "g/cm^3")["value"], 1, 1e-12)
        self.assertApprox(G.convert_density(1, "g cm^-3", "kg m^-3")["value"], 1000, 1e-12)
        self.assertApprox(G.convert_density(1, "lb/ft^3", "g/L")["value"], 16.01846337396014, 1e-10)

        self.assertApprox(G.convert_speed(1, "m/s", "km/h")["value"], 3.6, 1e-12)
        self.assertApprox(G.convert_speed(60, "mph", "m/s")["value"], 26.8224, 1e-12)
        self.assertApprox(G.convert_speed(1, "km/h", "m/s")["value"], 1 / 3.6, 1e-12)
        self.assertApprox(G.convert_speed(100, "km/h", "mph")["value"], 62.13711922373339, 1e-9)

    def test_temperature_conversions(self):
        self.assertApprox(G.convert_temperature(0, "°C", "K")["value"], 273.15, 1e-12)
        self.assertApprox(G.convert_temperature(25, "°C", "K")["value"], 298.15, 1e-12)
        self.assertApprox(G.convert_temperature(100, "°C", "°F")["value"], 212, 1e-12)
        self.assertApprox(G.convert_temperature(32, "°F", "°C")["value"], 0, 1e-12)
        self.assertApprox(G.convert_temperature(212, "°F", "K")["value"], 373.15, 1e-12)
        self.assertApprox(G.convert_temperature(-40, "°C", "°F")["value"], -40, 1e-12)
        self.assertApprox(G.convert_temperature(0, "K", "°C")["value"], -273.15, 1e-12)
        self.assertApprox(G.convert_temperature(0, "K", "°F")["value"], -459.67, 1e-12)
        self.assertApprox(G.convert_temperature(0, "°C", "°R")["value"], 491.67, 1e-12)
        self.assertApprox(G.convert_temperature(1, "K", "°R")["value"], 1.8, 1e-12)
        self.assertApprox(G.convert_temperature(300, "K", "°C")["value"], 26.85, 1e-12)
        self.assertApprox(G.convert_temperature(300, "K", "°F")["value"], 80.33, 1e-12)
        self.assertApprox(G.convert_temperature(-273.15, "°C", "K")["value"], 0, 1e-12)
        self.assertApprox(G.convert_temperature(25, "degC", "K")["value"], 298.15, 1e-12)
        self.assertApprox(G.convert_temperature(25, "celsius", "kelvin")["value"], 298.15, 1e-12)
        self.assertApprox(G.convert_temperature(77, "fahrenheit", "K")["value"], 298.15, 1e-12)
        self.assertEqual(G.convert_temperature(25, "C", "K")["unit"], "K")
        self.assertEqual(G.convert_temperature(25, "C", "F")["unit"], "°F")
        self.assertErrorCode(G.convert_temperature(-300, "°C", "K"), "BELOW_ABSOLUTE_ZERO")
        self.assertErrorCode(G.convert_temperature(-1, "K", "°C"), "BELOW_ABSOLUTE_ZERO")
        self.assertErrorCode(G.convert_temperature(1, "X", "K"), "UNKNOWN_UNIT")

    def test_convert_unit_dispatches_and_rejects_mismatch(self):
        self.assertApprox(G.convert_unit(760, "torr", "atm")["value"], 1, 1e-12)
        self.assertApprox(G.convert_unit(1, "atm", "Pa")["value"], 101325, 1e-12)
        self.assertApprox(G.convert_unit(1, "L", "mL")["value"], 1000, 1e-9)
        self.assertApprox(G.convert_unit(1, "kg", "g")["value"], 1000, 1e-12)
        self.assertApprox(G.convert_unit(1, "mol", "mmol")["value"], 1000, 1e-12)
        self.assertApprox(G.convert_unit(44.01, "g/mol", "kg/mol")["value"], 0.04401, 1e-12)
        self.assertApprox(G.convert_unit(1, "g/cm^3", "kg/m^3")["value"], 1000, 1e-12)
        self.assertApprox(G.convert_unit(60, "mph", "km/h")["value"], 96.56064, 1e-9)
        self.assertApprox(G.convert_unit(25, "°C", "°F")["value"], 77, 1e-12)
        self.assertApprox(G.convert_unit(300, "K", "°C")["value"], 26.85, 1e-12)
        self.assertErrorCode(G.convert_unit(1, "atm", "L"), "DIMENSION_MISMATCH")
        self.assertErrorCode(G.convert_unit(1, "K", "mol"), "DIMENSION_MISMATCH")
        self.assertErrorCode(G.convert_unit(1, "atm", "furlongs"), "UNKNOWN_UNIT")
        self.assertErrorCode(G.convert_unit(1, "furlongs", "atm"), "UNKNOWN_UNIT")
        self.assertErrorCode(G.convert_unit(1, "furlongs", "parsecs"), "UNKNOWN_UNIT")

    # -- formatting ------------------------------------------------------
    def test_significant_figure_formatting(self):
        self.assertEqual(G.format_sig_figs(22.413969545014137, 3), "22.4")
        self.assertEqual(G.format_sig_figs(22.413969545014137, 4), "22.41")
        self.assertEqual(G.format_sig_figs(22.413969545014137, 5), "22.414")
        self.assertEqual(G.format_sig_figs(0.0012345, 3), "0.00123")
        self.assertEqual(G.format_sig_figs(1.2345e-5, 3), "1.23e-5")
        self.assertEqual(G.format_sig_figs(12345, 3), "1.23e+4")
        self.assertEqual(G.format_sig_figs(1200, 2), "1.2e+3")
        self.assertEqual(G.format_sig_figs(9.999, 3), "10.0")
        self.assertEqual(G.format_sig_figs(99.95, 2), "1.0e+2")
        self.assertEqual(G.format_sig_figs(-22.4139, 3), "-22.4")
        self.assertEqual(G.format_sig_figs(0, 4), "0")
        self.assertEqual(G.format_sig_figs(1, 1), "1")
        self.assertEqual(G.format_sig_figs(100, 1), "1e+2")
        self.assertEqual(G.round_sig_figs(22.4139695, 3), 22.4)
        self.assertEqual(G.round_sig_figs(22.4139695, 4), 22.41)
        self.assertEqual(G.format_general(760, 10), "760")
        self.assertEqual(G.format_general(101325, 10), "101325")
        self.assertEqual(G.format_general(0.5, 4), "0.5")
        self.assertEqual(G.format_general(1.2300, 4), "1.23")
        self.assertEqual(G.format_general(1.2345e-5, 5), "1.2345e-5")
        self.assertEqual(G.format_general(1.2345e-5, 4), "1.235e-5")
        with self.assertRaises(ValueError):
            G.format_sig_figs(float("nan"), 3)
        with self.assertRaises(ValueError):
            G.format_sig_figs(float("inf"), 3)
        with self.assertRaises(ValueError):
            G.format_sig_figs(1, 0)
        with self.assertRaises(ValueError):
            G.format_sig_figs(1, 16)
        with self.assertRaises(ValueError):
            G.format_sig_figs(1, 2.5)

    # -- ideal gas law ---------------------------------------------------
    def test_ideal_gas_law_stp_anchor(self):
        result = G.ideal_gas_law({
            "n": 1, "T": 273.15, "P": 1, "PUnit": "atm",
            "solveFor": "V", "VUnit": "L", "sigFigs": 3,
        })
        self.assertOk(result)
        self.assertEqual(result["quantity"], "V")
        self.assertEqual(result["unit"], "L")
        self.assertEqual(result["formatted"], "22.4 L")
        self.assertEqual(result["rounded"], 22.4)
        self.assertApprox(result["value"], 22.413969545014137, 1e-12)
        self.assertApprox(result["si"]["V"], 0.022413969545014137, 1e-12)
        self.assertEqual(result["formula"], "P*V = n*R*T")
        self.assertEqual(result["rearranged"], "V = n*R*T / P")
        self.assertEqual(len(result["steps"]), 4)
        self.assertRegex(result["steps"][3]["detail"], r"22\.4 L")
        four = G.ideal_gas_law({"n": 1, "T": 273.15, "P": 1, "PUnit": "atm", "solveFor": "V", "VUnit": "L"})
        self.assertEqual(four["formatted"], "22.41 L")
        wrapped = G.gas_volume({"n": 1, "T": 273.15, "P": 1, "PUnit": "atm", "VUnit": "L", "sigFigs": 3})
        self.assertEqual(wrapped["formatted"], "22.4 L")

    def test_ideal_gas_law_solve_each_unknown(self):
        v = 22.413969545014137
        p = G.ideal_gas_law({"n": 1, "T": 273.15, "V": v, "VUnit": "L", "solveFor": "P", "PUnit": "atm"})
        self.assertOk(p)
        self.assertEqual(p["quantity"], "P")
        self.assertApprox(p["value"], 1, 1e-12)
        self.assertEqual(p["formatted"], "1.000 atm")
        self.assertEqual(p["rearranged"], "P = n*R*T / V")

        n = G.ideal_gas_law({"P": 1, "PUnit": "atm", "V": v, "VUnit": "L", "T": 273.15, "solveFor": "n"})
        self.assertOk(n)
        self.assertApprox(n["value"], 1, 1e-12)
        self.assertEqual(n["formatted"], "1.000 mol")
        self.assertEqual(n["rearranged"], "n = P*V / (R*T)")

        t = G.ideal_gas_law({"P": 1, "PUnit": "atm", "V": v, "VUnit": "L", "n": 1, "solveFor": "T", "TUnit": "°C"})
        self.assertOk(t)
        self.assertApprox(t["value"], 0, 1e-9)
        self.assertEqual(t["unit"], "°C")
        self.assertEqual(t["formatted"], "0 °C")
        self.assertEqual(t["rearranged"], "T = P*V / (n*R)")

        t_k = G.ideal_gas_law({"P": 101325, "V": v, "VUnit": "L", "n": 1, "solveFor": "T", "TUnit": "K"})
        self.assertOk(t_k)
        self.assertApprox(t_k["value"], 273.15, 1e-10)

        partial = G.gas_moles({"P": 1, "PUnit": "atm", "V": v, "VUnit": "L", "T": 273.15, "TUnit": "K"})
        self.assertOk(partial)
        self.assertApprox(partial["value"], 1, 1e-12)

    def test_ideal_gas_law_input_forms_and_celsius(self):
        object_form = G.ideal_gas_law({
            "P": {"value": 1, "unit": "atm"},
            "n": 1,
            "T": {"value": 273.15, "unit": "K"},
            "solveFor": "V",
            "units": {"V": "L"},
        })
        self.assertOk(object_form)
        self.assertEqual(object_form["formatted"], "22.41 L")
        self.assertEqual(object_form["inputs"]["P"], {"value": 1.0, "unit": "atm"})
        self.assertEqual(object_form["inputs"]["T"], {"value": 273.15, "unit": "K"})

        cold = G.ideal_gas_law({"n": 1, "P": 1, "PUnit": "atm", "T": -10, "TUnit": "°C", "solveFor": "V", "VUnit": "L"})
        self.assertOk(cold)
        self.assertApprox(cold["value"], G.GAS_CONSTANT * 263.15 / 101325 * 1000, 1e-12)
        self.assertEqual(cold["formatted"], "21.59 L")
        self.assertErrorCode(
            G.ideal_gas_law({"n": 1, "P": 1, "PUnit": "atm", "T": -300, "TUnit": "°C", "solveFor": "V", "VUnit": "L"}),
            "TEMPERATURE_RANGE",
        )

    def test_ideal_gas_law_consistency_check(self):
        exact = G.ideal_gas_law({"P": 101325, "V": 22.413969545014137, "VUnit": "L", "n": 1, "T": 273.15})
        self.assertOk(exact)
        self.assertEqual(exact["mode"], "check")
        self.assertTrue(exact["consistent"])
        self.assertIsNone(exact["quantity"])
        self.assertLess(abs(exact["residual"]), 1e-12)
        self.assertRegex(exact["formatted"], "^consistent")

        bad = G.ideal_gas_law({"P": 1, "PUnit": "atm", "V": 10, "VUnit": "L", "n": 1, "T": 273.15})
        self.assertErrorCode(bad, "INCONSISTENT")
        self.assertFalse(bad["consistent"])
        self.assertLess(bad["residual"], -0.5)

        loose = G.ideal_gas_law({"P": 1, "PUnit": "atm", "V": 22.4, "VUnit": "L", "n": 1, "T": 273.15, "tolerance": 1e-3})
        self.assertOk(loose)
        self.assertTrue(loose["consistent"])

    def test_ideal_gas_law_errors_and_immutability(self):
        self.assertErrorCode(G.ideal_gas_law({"P": 1, "PUnit": "atm", "T": 273.15}), "MISSING_INPUTS")
        self.assertErrorCode(
            G.ideal_gas_law({"P": 1, "PUnit": "atm", "n": 1, "T": 273.15, "V": 2, "VUnit": "L", "solveFor": "X"}),
            "INVALID_SOLVE_FOR",
        )
        self.assertErrorCode(G.ideal_gas_law({"P": -1, "PUnit": "atm", "n": 1, "T": 273.15, "solveFor": "V", "VUnit": "L"}), "NON_POSITIVE")
        self.assertErrorCode(G.ideal_gas_law({"P": 1, "PUnit": "atm", "n": 1, "T": 0, "TUnit": "K", "solveFor": "V", "VUnit": "L"}), "TEMPERATURE_RANGE")
        self.assertErrorCode(G.ideal_gas_law({"P": 1, "PUnit": "atm", "n": 1, "T": "warm", "solveFor": "V", "VUnit": "L"}), "INVALID_NUMBER")
        self.assertErrorCode(G.ideal_gas_law({"P": 1, "PUnit": "atmosphere-ish", "n": 1, "T": 300, "solveFor": "V", "VUnit": "L"}), "UNKNOWN_UNIT")
        self.assertErrorCode(G.ideal_gas_law({"P": 1, "PUnit": "atm", "n": 1, "T": 300, "solveFor": "V", "VUnit": "L", "sigFigs": 0}), "INVALID_SIG_FIGS")

        args = {"n": 1, "T": 273.15, "P": 1, "PUnit": "atm", "solveFor": "V", "VUnit": "L"}
        copy = json.loads(json.dumps(args))
        self.assertOk(G.ideal_gas_law(args))
        self.assertEqual(args, copy)

    # -- combined gas law and simple laws --------------------------------
    def test_combined_gas_law(self):
        base = {
            "P1": 1, "P1Unit": "atm", "V1": 2, "V1Unit": "L", "T1": 273.15, "T1Unit": "K",
            "P2": 0.5, "P2Unit": "atm", "T2": 298.15, "T2Unit": "K",
        }
        v2 = G.combined_gas_law({**base, "solveFor": "V2", "V2Unit": "L"})
        self.assertOk(v2)
        self.assertEqual(v2["quantity"], "V2")
        self.assertApprox(v2["value"], 1 * 2 * 298.15 / (273.15 * 0.5), 1e-12)
        self.assertEqual(v2["formatted"], "4.366 L")

        p1 = G.combined_gas_law({**base, "P1": None, "V2": v2["value"], "V2Unit": "L", "solveFor": "P1", "P1Unit": "atm"})
        self.assertOk(p1)
        self.assertApprox(p1["value"], 1, 1e-10)

        t2 = G.combined_gas_law({**base, "V2": v2["value"], "V2Unit": "L", "T2": None, "solveFor": "T2", "T2Unit": "°C"})
        self.assertOk(t2)
        self.assertApprox(t2["value"], 25, 1e-9)

        mixed = G.combined_gas_law({
            "P1": 100, "P1Unit": "kPa", "V1": 500, "V1Unit": "mL", "T1": 25, "T1Unit": "°C",
            "V2": 1, "V2Unit": "L", "T2": 300, "T2Unit": "K", "solveFor": "P2", "P2Unit": "atm",
        })
        self.assertOk(mixed)
        self.assertApprox(mixed["value"], 100000 * 0.0005 * 300 / (298.15 * 0.001) / 101325, 1e-12)
        self.assertEqual(mixed["formatted"], "0.4965 atm")

        cold = G.charles_law({"V1": 2, "V1Unit": "L", "T1": -10, "T1Unit": "°C", "T2": 20, "T2Unit": "°C", "solveFor": "V2", "V2Unit": "L"})
        self.assertOk(cold)
        self.assertApprox(cold["value"], 2 * 293.15 / 263.15, 1e-12)

        consistent = G.combined_gas_law({
            "P1": 1, "P1Unit": "atm", "V1": 2, "V1Unit": "L", "T1": 300, "T1Unit": "K",
            "P2": 1, "P2Unit": "atm", "V2": 2, "V2Unit": "L", "T2": 300, "T2Unit": "K",
        })
        self.assertOk(consistent)
        self.assertEqual(consistent["mode"], "check")
        self.assertTrue(consistent["consistent"])
        inconsistent = G.combined_gas_law({
            "P1": 1, "P1Unit": "atm", "V1": 2, "V1Unit": "L", "T1": 300, "T1Unit": "K",
            "P2": 1, "P2Unit": "atm", "V2": 9, "V2Unit": "L", "T2": 300, "T2Unit": "K",
        })
        self.assertErrorCode(inconsistent, "INCONSISTENT")
        self.assertErrorCode(G.combined_gas_law({"P1": 1, "P1Unit": "atm", "V1": 2, "V1Unit": "L"}), "MISSING_INPUTS")

    def test_simple_gas_laws(self):
        boyle = G.boyles_law({"P1": 1, "P1Unit": "atm", "V1": 2, "V1Unit": "L", "P2": 4, "P2Unit": "atm", "solveFor": "V2", "V2Unit": "L"})
        self.assertOk(boyle)
        self.assertEqual(boyle["formatted"], "0.5000 L")
        self.assertApprox(boyle["value"], 0.5, 1e-12)

        charles = G.charles_law({"V1": 2, "V1Unit": "L", "T1": 300, "T1Unit": "K", "T2": 600, "T2Unit": "K", "solveFor": "V2", "V2Unit": "L"})
        self.assertOk(charles)
        self.assertEqual(charles["formatted"], "4.000 L")
        self.assertApprox(charles["value"], 4, 1e-12)

        gay = G.gay_lussac_law({"P1": 1, "P1Unit": "atm", "T1": 300, "T1Unit": "K", "T2": 450, "T2Unit": "K", "solveFor": "P2", "P2Unit": "atm"})
        self.assertOk(gay)
        self.assertEqual(gay["formatted"], "1.500 atm")
        self.assertApprox(gay["value"], 1.5, 1e-12)

        avo = G.avogadro_law({"V1": 10, "V1Unit": "L", "n1": 0.5, "n2": 1, "solveFor": "V2", "V2Unit": "L"})
        self.assertOk(avo)
        self.assertEqual(avo["formatted"], "20.00 L")
        self.assertApprox(avo["value"], 20, 1e-12)

        t1 = G.charles_law({"V1": 2, "V1Unit": "L", "V2": 4, "V2Unit": "L", "T2": 27, "T2Unit": "°C", "solveFor": "T1", "T1Unit": "°C"})
        self.assertOk(t1)
        self.assertApprox(t1["value"], -123.075, 1e-9)

        boyle_check = G.boyles_law({"P1": 2, "P1Unit": "atm", "V1": 3, "V1Unit": "L", "P2": 1, "P2Unit": "atm", "V2": 6, "V2Unit": "L"})
        self.assertOk(boyle_check)
        self.assertEqual(boyle_check["mode"], "check")
        self.assertErrorCode(
            G.boyles_law({"P1": 2, "P1Unit": "atm", "V1": 3, "V1Unit": "L", "P2": 1, "P2Unit": "atm", "V2": 5, "V2Unit": "L"}),
            "INCONSISTENT",
        )

    # -- Dalton's law ----------------------------------------------------
    def test_daltons_law_from_amounts_temperature_volume(self):
        result = G.daltons_law({
            "gases": [{"name": "N2", "n": 0.78}, {"name": "O2", "n": 0.21}, {"name": "Ar", "n": 0.01}],
            "T": 298.15, "V": 10, "VUnit": "L", "PUnit": "atm",
        })
        self.assertOk(result)
        self.assertEqual(result["mode"], "ideal")
        total_expected = G.GAS_CONSTANT * 298.15 / 0.010 / 101325
        self.assertApprox(result["value"], total_expected, 1e-12)
        self.assertApprox(result["totalPressure"]["value"], total_expected, 1e-12)
        self.assertEqual(result["formatted"], "2.447 atm")
        self.assertApprox(result["totalMoles"], 1, 1e-12)
        self.assertEqual([g["name"] for g in result["gases"]], ["N2", "O2", "Ar"])
        self.assertApprox(sum(g["moleFraction"] for g in result["gases"]), 1, 1e-12)
        self.assertApprox(result["gases"][0]["moleFraction"], 0.78, 1e-12)
        self.assertApprox(result["gases"][0]["partialPressure"], 0.78 * total_expected, 1e-12)
        self.assertApprox(result["gases"][1]["partialPressure"], 0.21 * total_expected, 1e-12)
        self.assertApprox(result["gases"][2]["partialPressure"], 0.01 * total_expected, 1e-12)
        for gas in result["gases"]:
            self.assertApprox(gas["partialPressure"] / result["value"], gas["moleFraction"], 1e-12)
            self.assertApprox(gas["percent"], gas["moleFraction"] * 100, 1e-9)
            self.assertIsInstance(gas["formatted"], str)
            self.assertIn("n", gas)

    def test_daltons_law_mole_fractions_and_partial_pressures(self):
        from_amounts = G.daltons_law({"gases": [{"name": "H2", "n": 1}, {"name": "N2", "n": 3}], "Ptotal": 4, "PUnit": "atm"})
        self.assertOk(from_amounts)
        self.assertEqual(from_amounts["mode"], "moleFraction")
        self.assertApprox(from_amounts["value"], 4, 1e-12)
        self.assertApprox(from_amounts["gases"][0]["moleFraction"], 0.25, 1e-12)
        self.assertApprox(from_amounts["gases"][0]["partialPressure"], 1, 1e-12)
        self.assertApprox(from_amounts["gases"][1]["partialPressure"], 3, 1e-12)
        self.assertApprox(from_amounts["totalMoles"], 4, 1e-12)
        self.assertEqual(from_amounts["formatted"], "4.000 atm")

        from_fractions = G.daltons_law({"gases": [{"name": "A", "x": 0.2}, {"name": "B", "x": 0.8}], "Ptotal": 1, "PUnit": "atm"})
        self.assertOk(from_fractions)
        self.assertApprox(from_fractions["gases"][0]["partialPressure"], 0.2, 1e-12)
        self.assertApprox(from_fractions["gases"][1]["partialPressure"], 0.8, 1e-12)
        self.assertNotIn("n", from_fractions["gases"][0])

        missing = G.daltons_law({"gases": [{"name": "A", "P": 0.21}, {"name": "B", "P": None}], "Ptotal": 1, "PUnit": "atm"})
        self.assertOk(missing)
        self.assertEqual(missing["mode"], "partialPressure")
        self.assertApprox(missing["gases"][0]["partialPressure"], 0.21, 1e-12)
        self.assertApprox(missing["gases"][1]["partialPressure"], 0.79, 1e-12)
        self.assertApprox(missing["gases"][1]["moleFraction"], 0.79, 1e-12)
        self.assertApprox(missing["value"], 1, 1e-12)

        sum_only = G.daltons_law({"gases": [{"name": "A", "P": 0.3}, {"name": "B", "P": 0.7}], "PUnit": "atm"})
        self.assertOk(sum_only)
        self.assertApprox(sum_only["value"], 1, 1e-12)
        self.assertApprox(sum_only["gases"][0]["moleFraction"], 0.3, 1e-12)

        mmol = G.daltons_law({
            "gases": [{"name": "H2", "n": 500}, {"name": "N2", "n": 1500}],
            "nUnit": "mmol", "Ptotal": 2, "PUnit": "atm",
        })
        self.assertOk(mmol)
        self.assertApprox(mmol["totalMoles"], 2, 1e-12)
        self.assertApprox(mmol["gases"][0]["partialPressure"], 0.5, 1e-12)
        self.assertApprox(mmol["gases"][1]["partialPressure"], 1.5, 1e-12)

    def test_daltons_law_validation(self):
        self.assertErrorCode(G.daltons_law({"gases": [], "Ptotal": 1, "PUnit": "atm"}), "MISSING_INPUTS")
        self.assertErrorCode(G.daltons_law({"gases": [{"name": "A", "n": 1, "x": 0.5}], "Ptotal": 1, "PUnit": "atm"}), "MIXED_INPUTS")
        self.assertErrorCode(G.daltons_law({"gases": [{"name": "A", "x": 0.2}, {"name": "B", "x": 0.7}], "Ptotal": 1, "PUnit": "atm"}), "MOLE_FRACTIONS_SUM")
        self.assertErrorCode(G.daltons_law({"gases": [{"name": "A", "n": -1}], "Ptotal": 1, "PUnit": "atm"}), "NON_POSITIVE")
        self.assertErrorCode(G.daltons_law({"gases": [{"name": "A", "n": 1}], "PUnit": "atm"}), "MISSING_INPUTS")
        self.assertErrorCode(
            G.daltons_law({"gases": [{"name": "A", "n": 1}, {"name": "B", "n": 1}], "T": 300, "V": 10, "VUnit": "L", "Ptotal": 5, "PUnit": "atm"}),
            "INCONSISTENT",
        )
        self.assertErrorCode(G.daltons_law({"gases": [{"name": "A", "P": 0.6}, {"name": "B", "P": 0.6}], "Ptotal": 1, "PUnit": "atm"}), "INCONSISTENT")
        self.assertErrorCode(G.daltons_law({"gases": [{"name": "A", "P": 0.21}, {"name": "B", "P": None}], "PUnit": "atm"}), "MISSING_INPUTS")

    # -- density and molar mass -----------------------------------------
    def test_gas_density_and_molar_mass_from_density(self):
        co2 = G.gas_density({"P": 1, "PUnit": "atm", "T": 273.15, "TUnit": "K", "molarMass": 44.01})
        self.assertOk(co2)
        self.assertApprox(co2["value"], 44.01 / 22.413969545014137, 1e-12)
        self.assertApprox(co2["value"], 1.9635076201747488, 1e-12)
        self.assertEqual(co2["unit"], "g/L")
        self.assertEqual(co2["formatted"], "1.964 g/L")
        self.assertEqual(co2["formula"], "rho = P*M / (R*T)")

        o2 = G.gas_density({"P": 1, "PUnit": "atm", "T": 298.15, "TUnit": "K", "molarMass": 32.0, "sigFigs": 5})
        self.assertOk(o2)
        self.assertApprox(o2["value"], 32.0 * 101325 / (G.GAS_CONSTANT * 298.15) / 1000, 1e-12)
        self.assertEqual(o2["formatted"], "1.3080 g/L")

        si = G.gas_density({"P": 101325, "T": 298.15, "molarMass": 32.0, "densityUnit": "kg/m^3", "sigFigs": 5})
        self.assertOk(si)
        self.assertApprox(si["value"], o2["value"], 1e-12)
        self.assertEqual(si["unit"], "kg/m^3")
        self.assertEqual(si["formatted"], "1.3080 kg/m^3")

        back = G.molar_mass_from_density({"P": 1, "PUnit": "atm", "T": 273.15, "TUnit": "K", "density": co2["value"], "densityUnit": "g/L"})
        self.assertOk(back)
        self.assertApprox(back["value"], 44.01, 1e-10)
        self.assertEqual(back["formatted"], "44.01 g/mol")
        self.assertEqual(back["formula"], "M = rho*R*T / P")

        in_kg = G.molar_mass_from_density({"P": 101325, "T": 25, "TUnit": "°C", "density": 1.3080, "densityUnit": "kg/m^3", "sigFigs": 5})
        self.assertOk(in_kg)
        self.assertApprox(in_kg["value"], 32.0, 2e-4)

        self.assertErrorCode(G.gas_density({"T": 273.15, "molarMass": 44.01}), "MISSING_INPUTS")
        self.assertErrorCode(G.gas_density({"P": 0, "PUnit": "atm", "T": 273.15, "molarMass": 44.01}), "NON_POSITIVE")
        self.assertErrorCode(G.gas_density({"P": 1, "PUnit": "atm", "T": 0, "TUnit": "K", "molarMass": 44.01}), "TEMPERATURE_RANGE")
        self.assertErrorCode(G.gas_density({"P": 1, "PUnit": "atm", "T": 273.15, "molarMass": 0}), "NON_POSITIVE")
        self.assertErrorCode(G.gas_density({"P": 1, "PUnit": "atm", "T": 273.15, "molarMass": 44.01, "densityUnit": "stone/firkin"}), "UNKNOWN_UNIT")
        self.assertErrorCode(G.molar_mass_from_density({"P": 1, "PUnit": "atm", "T": 273.15, "density": -1, "densityUnit": "g/L"}), "NON_POSITIVE")

    # -- molar volume ----------------------------------------------------
    def test_molar_volume(self):
        default = G.molar_volume()
        self.assertOk(default)
        self.assertApprox(default["value"], 22.413969545014137, 1e-12)
        self.assertEqual(default["unit"], "L/mol")
        self.assertEqual(default["formatted"], "22.41 L/mol")
        self.assertEqual(default["formula"], "V_m = R*T / P")

        std = G.molar_volume({"T": 273.15, "TUnit": "K", "P": 1, "PUnit": "atm", "VUnit": "L", "sigFigs": 3})
        self.assertOk(std)
        self.assertApprox(std["value"], 22.413969545014137, 1e-12)
        self.assertEqual(std["formatted"], "22.4 L/mol")

        warm = G.molar_volume({"T": 25, "TUnit": "°C", "P": 101.325, "PUnit": "kPa", "VUnit": "L"})
        self.assertOk(warm)
        self.assertApprox(warm["value"], G.GAS_CONSTANT * 298.15 / 101325 * 1000, 1e-12)

        cubic = G.molar_volume({"T": 273.15, "P": 1, "PUnit": "atm", "VUnit": "m^3"})
        self.assertOk(cubic)
        self.assertApprox(cubic["value"], 0.022413969545014137, 1e-12)
        self.assertEqual(cubic["unit"], "m^3/mol")

        self.assertErrorCode(G.molar_volume({"T": 0, "TUnit": "K", "P": 1, "PUnit": "atm"}), "TEMPERATURE_RANGE")
        self.assertErrorCode(G.molar_volume({"T": 273.15, "P": 0, "PUnit": "atm"}), "NON_POSITIVE")

    # -- van der Waals ---------------------------------------------------
    def test_van_der_waals_constants(self):
        co2 = G.van_der_waals_constants("CO2")
        self.assertOk(co2)
        self.assertEqual(co2["gas"], "CO2")
        self.assertEqual(co2["name"], "Carbon dioxide")
        self.assertEqual(co2["a"], 3.6)
        self.assertEqual(co2["b"], 0.04267)
        self.assertEqual(co2["aUnit"], "L^2*bar/mol^2")
        self.assertEqual(co2["bUnit"], "L/mol")
        self.assertEqual(co2["formatted"], "a = 3.6 L^2*bar/mol^2, b = 0.04267 L/mol")
        self.assertRegex(co2["source"], "CRC Handbook")
        self.assertEqual(G.van_der_waals_constants("carbon dioxide")["gas"], "CO2")
        self.assertEqual(G.van_der_waals_constants("H2O")["gas"], "H2O")
        self.assertEqual(G.van_der_waals_constants("water")["gas"], "H2O")
        self.assertEqual(G.van_der_waals_constants("n-butane")["gas"], "C4H10")
        self.assertErrorCode(G.van_der_waals_constants("unobtainium"), "UNKNOWN_GAS")
        self.assertErrorCode(G.van_der_waals_constants(""), "MISSING_INPUT")

    def test_van_der_waals_solves_each_unknown(self):
        base = {"gas": "CO2", "n": 1, "V": 24.9434, "VUnit": "L", "T": 300, "TUnit": "K"}
        p = G.van_der_waals({**base, "solveFor": "P", "PUnit": "bar"})
        self.assertOk(p)
        r_bar = G.GAS_CONSTANT / 100
        self.assertApprox(p["value"], r_bar * 300 / (24.9434 - 0.04267) - 3.6 / (24.9434 * 24.9434), 1e-12)
        self.assertEqual(p["formatted"], "0.9959 bar")

        v = G.van_der_waals({"gas": "CO2", "P": 1, "PUnit": "bar", "n": 1, "T": 300, "TUnit": "K", "solveFor": "V", "VUnit": "L"})
        self.assertOk(v)
        self.assertApprox(v["value"], 24.841387339958505, 1e-9)
        self.assertEqual(v["formatted"], "24.84 L")
        residual = (1 + 3.6 / (v["value"] ** 2)) * (v["value"] - 0.04267) - r_bar * 300
        self.assertLess(abs(residual), 1e-10)

        n = G.van_der_waals({"gas": "CO2", "P": 1, "PUnit": "bar", "V": 24.9434, "VUnit": "L", "T": 300, "TUnit": "K", "solveFor": "n"})
        self.assertOk(n)
        self.assertApprox(n["value"], 1.0041065605010475, 1e-8)
        self.assertEqual(n["formatted"], "1.004 mol")

        t = G.van_der_waals({"gas": "CO2", "P": 1, "PUnit": "bar", "V": 24.9434, "VUnit": "L", "n": 1, "solveFor": "T"})
        self.assertOk(t)
        self.assertApprox(t["value"], 301.2198263446983, 1e-8)
        self.assertEqual(t["formatted"], "301.2 K")

        p_pa = G.van_der_waals({**base, "solveFor": "P", "PUnit": "kPa"})
        self.assertOk(p_pa)
        self.assertApprox(p_pa["value"], p["value"] * 100, 1e-9)
        v_ml = G.van_der_waals({"gas": "CO2", "P": 1, "PUnit": "bar", "n": 1, "T": 300, "TUnit": "K", "solveFor": "V", "VUnit": "mL"})
        self.assertOk(v_ml)
        self.assertApprox(v_ml["value"], v["value"] * 1000, 1e-8)

    def test_van_der_waals_round_trips(self):
        gases = ["CO2", "N2", "H2O", "He", "CH4", "NH3"]
        conditions = [
            {"P": 1, "T": 300, "n": 1},
            {"P": 10, "T": 350, "n": 2},
            {"P": 50, "T": 400, "n": 0.5},
            {"P": 5, "T": 280, "n": 1},
            {"P": 20, "T": 300, "n": 1.5},
        ]
        for gas in gases:
            for c in conditions:
                v = G.van_der_waals({"gas": gas, "P": c["P"], "PUnit": "bar", "n": c["n"], "T": c["T"], "TUnit": "K", "solveFor": "V", "VUnit": "L"})
                self.assertOk(v, f"{gas} {c}")
                self.assertGreater(v["value"], c["n"] * G.VAN_DER_WAALS[gas]["b"])
                p_back = G.van_der_waals({"gas": gas, "V": v["value"], "VUnit": "L", "n": c["n"], "T": c["T"], "TUnit": "K", "solveFor": "P", "PUnit": "bar"})
                self.assertOk(p_back)
                self.assertApprox(p_back["value"], c["P"], 1e-8, 1e-10, f"{gas} P reversibility check")
                t_back = G.van_der_waals({"gas": gas, "P": c["P"], "PUnit": "bar", "V": v["value"], "VUnit": "L", "n": c["n"], "solveFor": "T", "TUnit": "K"})
                self.assertOk(t_back)
                self.assertApprox(t_back["value"], c["T"], 1e-8, 1e-9, f"{gas} T reversibility check")
                n_solve = G.van_der_waals({"gas": gas, "P": c["P"], "PUnit": "bar", "V": 30, "VUnit": "L", "T": c["T"], "TUnit": "K", "solveFor": "n"})
                self.assertOk(n_solve, f"{gas} n solve")
                v_back = G.van_der_waals({"gas": gas, "P": c["P"], "PUnit": "bar", "n": n_solve["value"], "T": c["T"], "TUnit": "K", "solveFor": "V", "VUnit": "L"})
                self.assertOk(v_back)
                self.assertApprox(v_back["value"], 30, 1e-8, 1e-9, f"{gas} n reversibility check")

    def test_van_der_waals_limits_and_errors(self):
        ideal = G.ideal_gas_law({"n": 1, "T": 300, "P": 1, "PUnit": "bar", "solveFor": "V", "VUnit": "L"})
        self.assertOk(ideal)
        helium = G.van_der_waals({"gas": "He", "n": 1, "T": 300, "TUnit": "K", "P": 1, "PUnit": "bar", "solveFor": "V", "VUnit": "L"})
        self.assertOk(helium)
        self.assertApprox(helium["value"], ideal["value"], 0.005)

        by_gas = G.van_der_waals({"gas": "CO2", "n": 1, "T": 300, "TUnit": "K", "P": 1, "PUnit": "bar", "solveFor": "V", "VUnit": "L"})
        by_constants = G.van_der_waals({
            "a": 3.6 / 1.01325, "aUnit": "L^2*atm/mol^2", "b": 0.04267, "bUnit": "L/mol",
            "n": 1, "T": 300, "TUnit": "K", "P": 1, "PUnit": "bar", "solveFor": "V", "VUnit": "L",
        })
        self.assertOk(by_constants)
        self.assertApprox(by_constants["value"], by_gas["value"], 1e-12)

        p_solved = G.van_der_waals({"gas": "CO2", "n": 1, "V": 24.841387339958505, "VUnit": "L", "T": 300, "TUnit": "K", "solveFor": "P", "PUnit": "bar"})
        check_ok = G.van_der_waals({"gas": "CO2", "P": p_solved["value"], "PUnit": "bar", "V": 24.841387339958505, "VUnit": "L", "n": 1, "T": 300, "TUnit": "K"})
        self.assertOk(check_ok)
        self.assertEqual(check_ok["mode"], "check")
        self.assertTrue(check_ok["consistent"])
        self.assertLess(abs(check_ok["residual"]), 1e-10)

        self.assertErrorCode(G.van_der_waals({"gas": "CO2", "P": 1, "PUnit": "bar", "V": 0.01, "VUnit": "L", "n": 1, "T": 300, "solveFor": "P"}), "NON_PHYSICAL_STATE")
        self.assertErrorCode(G.van_der_waals({"gas": "unobtainium", "P": 1, "PUnit": "bar", "n": 1, "T": 300, "solveFor": "V", "VUnit": "L"}), "UNKNOWN_GAS")
        self.assertErrorCode(G.van_der_waals({"P": 1, "PUnit": "bar", "n": 1, "T": 300, "solveFor": "V", "VUnit": "L"}), "MISSING_GAS_CONSTANTS")
        self.assertErrorCode(G.van_der_waals({"a": 3.6, "P": 1, "PUnit": "bar", "n": 1, "T": 300, "solveFor": "V", "VUnit": "L"}), "INCOMPLETE_CONSTANTS")
        self.assertErrorCode(G.van_der_waals({"gas": "CO2", "P": 1, "PUnit": "bar", "T": 300, "solveFor": "V", "VUnit": "L"}), "MISSING_INPUTS")
        self.assertErrorCode(G.van_der_waals({"gas": "CO2", "P": 1, "PUnit": "bar", "n": 1, "T": 300, "solveFor": "Q"}), "INVALID_SOLVE_FOR")

    # -- compressibility factor and critical constants -------------------
    def test_compressibility_factor(self):
        ideal = G.compressibility_factor({"P": 1, "PUnit": "atm", "V": 22.413969545014137, "VUnit": "L", "n": 1, "T": 273.15})
        self.assertOk(ideal)
        self.assertApprox(ideal["value"], 1, 1e-12)
        self.assertEqual(ideal["unit"], "1")
        self.assertEqual(ideal["formatted"], "1.000")
        self.assertEqual(ideal["formula"], "Z = P*V / (n*R*T)")
        self.assertEqual(sorted(ideal["si"]), ["P", "T", "V", "n"])

        real = G.compressibility_factor({"P": 1, "PUnit": "bar", "V": 24.841387339958505, "VUnit": "L", "n": 1, "T": 300})
        self.assertOk(real)
        self.assertApprox(real["value"], 0.9959107193017898, 1e-9)
        self.assertEqual(real["formatted"], "0.9959")
        self.assertLess(real["value"], 1)

        with_objects = G.compressibility_factor({
            "P": {"value": 101325, "unit": "Pa"},
            "V": {"value": 22.413969545014137, "unit": "L"},
            "n": 1, "T": 0, "TUnit": "°C",
        })
        self.assertOk(with_objects)
        self.assertApprox(with_objects["value"], 1, 1e-12)

        self.assertErrorCode(G.compressibility_factor({"P": 1, "PUnit": "atm", "V": 22.4, "VUnit": "L", "n": 1}), "MISSING_INPUTS")
        self.assertErrorCode(G.compressibility_factor({"P": 1, "PUnit": "atm", "V": 22.4, "VUnit": "L", "n": 0, "T": 273.15}), "NON_POSITIVE")
        self.assertErrorCode(G.compressibility_factor({"P": 1, "PUnit": "atm", "V": 22.4, "VUnit": "L", "n": 1, "T": -1, "TUnit": "K"}), "TEMPERATURE_RANGE")
        self.assertErrorCode(G.compressibility_factor({"P": 1, "PUnit": "atm", "V": 22.4, "VUnit": "L", "n": 1, "T": 273.15, "sigFigs": 0}), "INVALID_SIG_FIGS")

    def test_van_der_waals_critical_constants(self):
        c = G.van_der_waals_critical({"gas": "CO2"})
        self.assertOk(c)
        r_bar = G.GAS_CONSTANT / 100
        self.assertApprox(c["Tc"]["value"], 8 * 3.6 / (27 * r_bar * 0.04267), 1e-12)
        self.assertApprox(c["Pc"]["value"], 3.6 / (27 * 0.04267 ** 2), 1e-12)
        self.assertApprox(c["Vc"]["value"], 3 * 0.04267, 1e-12)
        self.assertApprox(c["Tc"]["value"], 300.65739874753797, 1e-9)
        self.assertApprox(c["Pc"]["value"], 73.23074474916795, 1e-9)
        self.assertApprox(c["Vc"]["value"], 0.12801, 1e-12)
        self.assertEqual(c["Tc"]["formatted"], "300.7 K")
        self.assertEqual(c["Pc"]["formatted"], "73.23 bar")
        self.assertEqual(c["Vc"]["formatted"], "0.1280 L/mol")
        self.assertEqual(c["formatted"], "300.7 K")
        self.assertEqual(c["value"], c["Tc"]["value"])
        self.assertApprox(c["Pc"]["value"] * c["Vc"]["value"] / (r_bar * c["Tc"]["value"]), 0.375, 1e-12)

        self.assertApprox(G.van_der_waals_critical({"gas": "carbon dioxide"})["Tc"]["value"], c["Tc"]["value"], 1e-12)
        self.assertEqual(G.van_der_waals_critical({"gas": "water"})["constants"]["gas"], "H2O")
        by_constants = G.van_der_waals_critical({"a": 3.6 / 1.01325, "aUnit": "L^2*atm/mol^2", "b": 0.04267, "bUnit": "L/mol"})
        self.assertOk(by_constants)
        self.assertApprox(by_constants["Tc"]["value"], c["Tc"]["value"], 1e-12)
        self.assertErrorCode(G.van_der_waals_critical({}), "MISSING_GAS_CONSTANTS")
        self.assertErrorCode(G.van_der_waals_critical({"gas": "unobtainium"}), "UNKNOWN_GAS")
        self.assertErrorCode(G.van_der_waals_critical({"a": 3.6}), "INCOMPLETE_CONSTANTS")
        self.assertErrorCode(G.van_der_waals_critical({"a": 0, "b": 0.04}), "NON_POSITIVE")

    # -- Graham's law ----------------------------------------------------
    def test_grahams_law(self):
        rate = G.grahams_law({"M1": 2.016, "M2": 32.0, "r2": 1, "solveFor": "r1"})
        self.assertOk(rate)
        self.assertEqual(rate["quantity"], "r1")
        self.assertApprox(rate["value"], math.sqrt(32.0 / 2.016), 1e-12)
        self.assertApprox(rate["value"], 3.984095364447979, 1e-12)
        self.assertEqual(rate["formatted"], "3.984")
        self.assertEqual(rate["formula"], "r1 / r2 = sqrt(M2 / M1)")

        time = G.grahams_law({"mode": "time", "M1": 2.016, "M2": 32.0, "t2": 1, "solveFor": "t1"})
        self.assertOk(time)
        self.assertApprox(time["value"], math.sqrt(2.016 / 32.0), 1e-12)
        self.assertEqual(time["formatted"], "0.2510")
        self.assertEqual(time["formula"], "t1 / t2 = sqrt(M1 / M2)")

        m2 = G.grahams_law({"M1": 2.016, "r1": rate["value"], "r2": 1, "solveFor": "M2"})
        self.assertOk(m2)
        self.assertApprox(m2["value"], 32.0, 1e-9)
        self.assertEqual(m2["unit"], "g/mol")
        self.assertEqual(m2["formatted"], "32.00 g/mol")

        m1 = G.grahams_law({"M2": 32.0, "r1": 4, "r2": 1, "solveFor": "M1"})
        self.assertOk(m1)
        self.assertApprox(m1["value"], 2.0, 1e-12)

        r2 = G.grahams_law({"M1": 2.016, "M2": 32.0, "r1": 4, "solveFor": "r2"})
        self.assertOk(r2)
        self.assertApprox(r2["value"], 4 / math.sqrt(32.0 / 2.016), 1e-12)

        t2 = G.grahams_law({"mode": "time", "M1": 2.016, "M2": 32.0, "t1": 1, "solveFor": "t2"})
        self.assertOk(t2)
        self.assertApprox(t2["value"], math.sqrt(32.0 / 2.016), 1e-12)

        kg = G.grahams_law({"M1": {"value": 0.002016, "unit": "kg/mol"}, "M2": 32.0, "r2": 1, "solveFor": "r1"})
        self.assertOk(kg)
        self.assertApprox(kg["value"], rate["value"], 1e-12)

        consistent = G.grahams_law({"M1": 2.016, "M2": 32.0, "r1": rate["value"], "r2": 1})
        self.assertOk(consistent)
        self.assertEqual(consistent["mode"], "check")
        self.assertTrue(consistent["consistent"])
        self.assertErrorCode(G.grahams_law({"M1": 2.016, "M2": 32.0, "r1": 1, "r2": 1}), "INCONSISTENT")
        self.assertErrorCode(G.grahams_law({"M1": 2.016, "M2": 32.0}), "MISSING_INPUTS")
        self.assertErrorCode(G.grahams_law({"M1": -2, "M2": 32, "r2": 1, "solveFor": "r1"}), "NON_POSITIVE")
        self.assertErrorCode(G.grahams_law({"mode": "sideways", "M1": 2.016, "M2": 32, "r2": 1, "solveFor": "r1"}), "INVALID_MODE")
        self.assertErrorCode(G.grahams_law({"M1": 2.016, "M2": 32, "r2": 1, "solveFor": "r1", "molarMassUnit": "parsecs"}), "UNKNOWN_UNIT")

    # -- kinetic theory --------------------------------------------------
    def test_kinetic_theory(self):
        n2 = 28.0134e-3
        t = 298.15
        rms = G.rms_speed({"T": t, "molarMass": 28.0134})
        self.assertOk(rms)
        self.assertApprox(rms["value"], math.sqrt(3 * G.GAS_CONSTANT * t / n2), 1e-12)
        self.assertApprox(rms["value"], 515.2431366855043, 1e-9)
        self.assertEqual(rms["formatted"], "515.2 m/s")
        self.assertEqual(rms["unit"], "m/s")

        mean = G.mean_speed({"T": t, "molarMass": 28.0134})
        self.assertOk(mean)
        self.assertApprox(mean["value"], math.sqrt(8 * G.GAS_CONSTANT * t / (math.pi * n2)), 1e-12)
        self.assertApprox(mean["value"], 474.70263808027033, 1e-9)
        self.assertEqual(mean["formatted"], "474.7 m/s")

        mp = G.most_probable_speed({"T": t, "molarMass": 28.0134})
        self.assertOk(mp)
        self.assertApprox(mp["value"], math.sqrt(2 * G.GAS_CONSTANT * t / n2), 1e-12)
        self.assertApprox(mp["value"], 420.6942594501913, 1e-9)
        self.assertEqual(mp["formatted"], "420.7 m/s")
        self.assertLess(mp["value"], mean["value"])
        self.assertLess(mean["value"], rms["value"])

        kmh = G.rms_speed({"T": t, "molarMass": 28.0134, "speedUnit": "km/h"})
        self.assertOk(kmh)
        self.assertApprox(kmh["value"], rms["value"] * 3.6, 1e-9)
        self.assertEqual(kmh["unit"], "km/h")

        ke = G.average_kinetic_energy({"T": t})
        self.assertOk(ke)
        self.assertApprox(ke["perMole"]["value"], 1.5 * G.GAS_CONSTANT * t, 1e-12)
        self.assertApprox(ke["perMolecule"]["value"], 1.5 * G.BOLTZMANN_CONSTANT * t, 1e-12)
        self.assertApprox(ke["perMolecule"]["value"], 6.1741054789e-21, 1e-3)
        self.assertEqual(ke["formatted"], "3718 J/mol")
        kj = G.average_kinetic_energy({"T": t, "energyUnit": "kJ/mol"})
        self.assertOk(kj)
        self.assertApprox(kj["value"], ke["perMole"]["value"] / 1000, 1e-12)
        self.assertEqual(kj["formatted"], "3.718 kJ/mol")
        self.assertErrorCode(G.average_kinetic_energy({"T": t, "energyUnit": "erg/mol"}), "UNKNOWN_UNIT")

        bundle = G.kinetic_theory({"T": t, "molarMass": 28.0134})
        self.assertOk(bundle)
        self.assertApprox(bundle["values"]["rmsSpeed"]["value"], rms["value"], 1e-12)
        self.assertApprox(bundle["values"]["meanSpeed"]["value"], mean["value"], 1e-12)
        self.assertApprox(bundle["values"]["mostProbableSpeed"]["value"], mp["value"], 1e-12)
        self.assertApprox(bundle["values"]["averageKineticEnergyPerMole"]["value"], ke["perMole"]["value"], 1e-12)
        self.assertApprox(bundle["values"]["averageKineticEnergyPerMolecule"]["value"], ke["perMolecule"]["value"], 1e-12)
        self.assertApprox(bundle["value"], rms["value"], 1e-12)

        self.assertErrorCode(G.rms_speed({"molarMass": 28.0134}), "MISSING_INPUTS")
        self.assertErrorCode(G.rms_speed({"T": 0, "molarMass": 28.0134}), "TEMPERATURE_RANGE")
        self.assertErrorCode(G.rms_speed({"T": 300, "molarMass": 0}), "NON_POSITIVE")
        self.assertErrorCode(G.rms_speed({"T": 300}), "MISSING_INPUTS")

    # -- shared fixtures and JSON safety --------------------------------
    def test_shared_fixtures_match_python_results(self):
        self.assertGreaterEqual(len(FIXTURES["cases"]), 50)
        for entry in FIXTURES["cases"]:
            fn = getattr(G, snake(entry["fn"]))
            args = entry["args"]
            result = fn(*args) if isinstance(args, list) else fn(args)
            if entry["expect"]["ok"]:
                self.assertTrue(result.get("ok"), f"{entry['id']}: {result.get('error')}")
                for key, expected in entry["expect"].items():
                    if key == "ok":
                        continue
                    if isinstance(expected, (int, float)) and not isinstance(expected, bool):
                        self.assertApprox(result[key], expected, 1e-9, 1e-12, f"{entry['id']}.{key}")
                    else:
                        self.assertEqual(result[key], expected, f"{entry['id']}.{key}")
            else:
                self.assertFalse(result.get("ok"), f"{entry['id']}: expected failure")
                self.assertEqual(result["error"]["code"], entry["expect"]["errorCode"], entry["id"])
            json.dumps(result, allow_nan=False)

    def test_results_are_json_safe_and_inputs_untouched(self):
        calls = [
            lambda: G.ideal_gas_law({"n": 1, "T": 273.15, "P": 1, "PUnit": "atm", "solveFor": "V", "VUnit": "L"}),
            lambda: G.combined_gas_law({"P1": 1, "P1Unit": "atm", "V1": 2, "V1Unit": "L", "T1": 273.15, "T1Unit": "K", "P2": 0.5, "P2Unit": "atm", "T2": 298.15, "T2Unit": "K", "solveFor": "V2", "V2Unit": "L"}),
            lambda: G.daltons_law({"gases": [{"name": "N2", "n": 0.78}, {"name": "O2", "n": 0.21}], "T": 298.15, "V": 10, "VUnit": "L", "PUnit": "atm"}),
            lambda: G.gas_density({"P": 1, "PUnit": "atm", "T": 273.15, "TUnit": "K", "molarMass": 44.01}),
            lambda: G.van_der_waals({"gas": "CO2", "P": 1, "PUnit": "bar", "n": 1, "T": 300, "TUnit": "K", "solveFor": "V", "VUnit": "L"}),
            lambda: G.grahams_law({"M1": 2.016, "M2": 32, "r2": 1, "solveFor": "r1"}),
            lambda: G.kinetic_theory({"T": 298.15, "molarMass": 28.0134}),
            lambda: G.convert_temperature(25, "°C", "K"),
        ]
        for call in calls:
            result = call()
            self.assertOk(result)
            encoded = json.dumps(result, allow_nan=False)
            self.assertNotIn("null", encoded)
            self.assertEqual(json.loads(encoded), result)

        args = {"n": 1, "T": 273.15, "P": 1, "PUnit": "atm", "solveFor": "V", "VUnit": "L"}
        copy = json.loads(json.dumps(args))
        self.assertOk(G.ideal_gas_law(args))
        self.assertEqual(args, copy)


if __name__ == "__main__":
    unittest.main()
