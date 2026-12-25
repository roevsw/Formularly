"""Tests for equation_editor.periodic_table (data, search, formatting, navigation)."""

from __future__ import annotations

import json
import re
import subprocess
import sys
import unittest
from pathlib import Path

from equation_editor import periodic_table as pt

FIXTURE_PATH = Path(__file__).resolve().parent / "fixtures" / "periodic-table-cases.json"
JSON_PATH = pt.ROOT / "app" / "data" / "periodic-table-elements.json"
DATA_MODULE_PATH = pt.ROOT / "app" / "js" / "core" / "periodic-table-records.js"
REEXPORT_PATH = pt.ROOT / "app" / "js" / "ui" / "periodic-table-data.js"

SYMBOLS = (
    "H He Li Be B C N O F Ne Na Mg Al Si P S Cl Ar K Ca Sc Ti V Cr Mn Fe Co Ni Cu Zn "
    "Ga Ge As Se Br Kr Rb Sr Y Zr Nb Mo Tc Ru Rh Pd Ag Cd In Sn Sb Te I Xe Cs Ba La Ce Pr Nd "
    "Pm Sm Eu Gd Tb Dy Ho Er Tm Yb Lu Hf Ta W Re Os Ir Pt Au Hg Tl Pb Bi Po At Rn Fr Ra Ac Th "
    "Pa U Np Pu Am Cm Bk Cf Es Fm Md No Lr Rf Db Sg Bh Hs Mt Ds Rg Cn Nh Fl Mc Lv Ts Og"
).split()


def load_fixture() -> dict:
    with FIXTURE_PATH.open("r", encoding="utf-8") as handle:
        return json.load(handle)


class DatasetTests(unittest.TestCase):
    def test_all_118_elements_in_order(self):
        self.assertEqual(len(pt.ELEMENTS), 118)
        self.assertEqual([element["z"] for element in pt.ELEMENTS], list(range(1, 119)))
        self.assertEqual([element["symbol"] for element in pt.ELEMENTS], SYMBOLS)
        self.assertEqual(len({element["symbol"] for element in pt.ELEMENTS}), 118)
        self.assertEqual(len({element["name"] for element in pt.ELEMENTS}), 118)

    def test_atomic_weights_match_ciaaw_values(self):
        expected = {
            "H": "1.008", "He": "4.0026", "Li": "6.94", "C": "12.011", "N": "14.007", "O": "15.999",
            "F": "18.998", "Na": "22.990", "Mg": "24.305", "Al": "26.982", "Si": "28.085", "P": "30.974",
            "S": "32.06", "Cl": "35.45", "K": "39.098", "Ca": "40.078", "Fe": "55.845", "Cu": "63.546",
            "Zn": "65.38", "Ag": "107.87", "Sn": "118.71", "I": "126.90", "Xe": "131.29", "Ba": "137.33",
            "W": "183.84", "Pt": "195.08", "Au": "196.97", "Hg": "200.59", "Pb": "207.2", "U": "238.03",
            "Zr": "91.222", "Gd": "157.25", "Lu": "174.97",
        }
        for symbol, text in expected.items():
            element = pt.get_element(symbol)
            self.assertEqual(element["atomicWeightText"], text, symbol)
            self.assertEqual(float(text), element["atomicWeight"], symbol)
            self.assertEqual(pt.format_atomic_weight(element), f"{text} g/mol", symbol)

    def test_mass_number_and_interval_elements(self):
        mass_number = [element["symbol"] for element in pt.ELEMENTS if element["atomicWeightKind"] == "mass-number"]
        self.assertEqual(
            mass_number,
            ["Tc", "Pm", "Po", "At", "Rn", "Fr", "Ra", "Ac", "Np", "Pu", "Am", "Cm", "Bk", "Cf", "Es", "Fm",
             "Md", "No", "Lr", "Rf", "Db", "Sg", "Bh", "Hs", "Mt", "Ds", "Rg", "Cn", "Nh", "Fl", "Mc", "Lv",
             "Ts", "Og"],
        )
        for element in pt.ELEMENTS:
            if element["atomicWeightKind"] == "mass-number":
                self.assertEqual(pt.format_atomic_weight(element), f"[{element['atomicWeightText']}] g/mol")
        interval_symbols = [element["symbol"] for element in pt.ELEMENTS if element["atomicWeightKind"] == "interval"]
        self.assertEqual(interval_symbols, ["H", "Li", "B", "C", "N", "O", "Mg", "Si", "S", "Cl", "Ar", "Br", "Tl", "Pb"])
        for element in pt.ELEMENTS:
            if element["atomicWeightKind"] == "interval":
                low, high = element["atomicWeightInterval"]
                self.assertLess(low, high, element["symbol"])
                self.assertLess(high - low, 3, element["symbol"])

    def test_categories_groups_periods_blocks_states(self):
        self.assertEqual(
            pt.category_counts(),
            {
                "alkali-metal": 6, "alkaline-earth-metal": 6, "transition-metal": 38,
                "post-transition-metal": 11, "metalloid": 7, "reactive-nonmetal": 7,
                "halogen": 6, "noble-gas": 7, "lanthanide": 15, "actinide": 15,
            },
        )
        self.assertEqual(sum(pt.category_counts().values()), 118)
        for element in pt.ELEMENTS:
            self.assertIn(element["category"], pt.CATEGORY_IDS, element["symbol"])
            self.assertTrue(1 <= element["group"] <= 18, element["symbol"])
            self.assertTrue(1 <= element["period"] <= 7, element["symbol"])
            self.assertIn(element["block"], ("s", "p", "d", "f"), element["symbol"])
            self.assertIn(element["state"], ("solid", "liquid", "gas", "unknown"), element["symbol"])
            self.assertNotIn("^", element["electronConfiguration"])
        self.assertEqual(pt.get_element("He")["group"], 18)
        self.assertEqual(pt.get_element("He")["block"], "s")
        self.assertEqual(pt.get_element("La")["block"], "f")
        self.assertEqual(pt.get_element("La")["group"], 3)
        self.assertEqual(pt.get_element("Fe")["group"], 8)
        self.assertEqual(pt.get_element("Fe")["period"], 4)
        self.assertEqual(pt.get_element("Fe")["block"], "d")
        self.assertEqual(pt.get_element("Br")["state"], "liquid")
        self.assertEqual(pt.get_element("O")["state"], "gas")
        self.assertEqual(pt.get_element("Og")["state"], "unknown")

    def test_electron_configurations_sum_to_atomic_number(self):
        cores = {"He": 2, "Ne": 10, "Ar": 18, "Kr": 36, "Xe": 54, "Rn": 86}
        for element in pt.ELEMENTS:
            configuration = element["electronConfiguration"]
            match = re.match(r"^\[([A-Z][a-z]?)\]\s*(.*)$", configuration)
            total = 0
            rest = configuration
            if match:
                self.assertIn(match.group(1), cores, element["symbol"])
                total += cores[match.group(1)]
                rest = match.group(2)
            for token in rest.split():
                token_match = re.match(r"^(\d)([spdf])(\d+)$", token)
                self.assertIsNotNone(token_match, f"{element['symbol']} {token}")
                total += int(token_match.group(3))
            self.assertEqual(total, element["z"], element["symbol"])
        self.assertEqual(pt.get_element("Fe")["electronConfiguration"], "[Ar] 3d6 4s2")
        self.assertEqual(pt.get_element("Cr")["electronConfiguration"], "[Ar] 3d5 4s1")
        self.assertEqual(pt.get_element("Cu")["electronConfiguration"], "[Ar] 3d10 4s1")
        self.assertEqual(pt.get_element("Pd")["electronConfiguration"], "[Kr] 4d10")

    def test_electronegativity_and_oxidation_state_ranges(self):
        for element in pt.ELEMENTS:
            en = element["electronegativity"]
            self.assertTrue(en is None or 0.7 <= en <= 4.0, element["symbol"])
            for state in element["oxidationStates"]:
                self.assertIsInstance(state, int, element["symbol"])
                self.assertTrue(-4 <= state <= 9, element["symbol"])
        self.assertEqual(pt.get_element("Fe")["electronegativity"], 1.83)
        self.assertEqual(pt.get_element("Mn")["oxidationStates"], [2, 3, 4, 6, 7])
        self.assertEqual(pt.get_element("Fe")["oxidationStates"], [2, 3])

    def test_metadata_provenance_and_licence(self):
        self.assertEqual(pt.META["elementCount"], 118)
        self.assertIn("CIAAW", pt.META["atomicWeights"]["source"])
        self.assertIn("2024", pt.META["atomicWeights"]["source"])
        self.assertIn("MIT", pt.META["licence"])
        self.assertEqual(pt.META["electronegativity"]["scale"], "Pauling")

    def test_json_and_generated_js_module_are_identical(self):
        payload = json.loads(JSON_PATH.read_text(encoding="utf-8"))
        self.assertEqual(len(payload["elements"]), 118)
        self.assertEqual(pt.META, payload["meta"])
        source = DATA_MODULE_PATH.read_text(encoding="utf-8")
        elements_match = re.search(r"export const PERIODIC_TABLE_ELEMENTS = (\[.*?\]);\n", source, re.S)
        meta_match = re.search(r"export const PERIODIC_TABLE_META = (\{.*?\});\n", source, re.S)
        self.assertIsNotNone(elements_match)
        self.assertIsNotNone(meta_match)
        self.assertEqual(json.loads(elements_match.group(1)), payload["elements"])
        self.assertEqual(json.loads(meta_match.group(1)), payload["meta"])
        reexport = REEXPORT_PATH.read_text(encoding="utf-8")
        self.assertIn("periodic-table-records.js", reexport)
        self.assertNotIn('"symbol": "H"', reexport)
        self.assertEqual([dict(element) for element in pt.ELEMENTS], [pt.normalize_element(element) for element in payload["elements"]])


class FixtureParityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fixture = load_fixture()

    def test_search_rankings_match_fixture(self):
        for entry in self.fixture["search"]:
            results = [element["symbol"] for element in pt.search_elements(entry["query"])]
            if "symbols" in entry:
                self.assertEqual(results, entry["symbols"], entry["query"])
            else:
                self.assertEqual(len(results), entry["count"], entry["query"])
                self.assertEqual(results[0], entry["first"], entry["query"])
                self.assertEqual(results[-1], entry["last"], entry["query"])

    def test_formatting_matches_fixture(self):
        for symbol, expected in self.fixture["atomicWeights"].items():
            self.assertEqual(pt.format_atomic_weight(pt.get_element(symbol)), expected, symbol)
        for source, expected in self.fixture["electronConfigurations"].items():
            actual = pt.format_electron_configuration(source)
            self.assertEqual(actual, expected, source)
            self.assertNotIn("^", actual)
        for entry in self.fixture["oxidationStates"]:
            self.assertEqual(pt.format_oxidation_states(entry["input"]), entry["expected"])
        for symbol, expected in self.fixture["electronegativity"].items():
            self.assertEqual(pt.format_electronegativity(pt.get_element(symbol)["electronegativity"]), expected, symbol)
        for state, expected in self.fixture["states"].items():
            self.assertEqual(pt.format_state(state), expected)
        for category, expected in self.fixture["categoryLabels"].items():
            self.assertEqual(pt.category_label(category), expected)
        for symbol, expected in self.fixture["ariaLabels"].items():
            self.assertEqual(pt.element_aria_label(pt.get_element(symbol)), expected, symbol)

    def test_grid_positions_match_fixture(self):
        seen = set()
        for element in pt.ELEMENTS:
            position = pt.grid_position(element)
            self.assertTrue(0 <= position["row"] < pt.TOTAL_ROWS, element["symbol"])
            self.assertTrue(0 <= position["col"] < pt.GRID_COLUMNS, element["symbol"])
            key = (position["row"], position["col"])
            self.assertNotIn(key, seen, element["symbol"])
            seen.add(key)
        for symbol, expected in self.fixture["grid"].items():
            position = pt.grid_position(pt.get_element(symbol))
            self.assertEqual([position["row"], position["col"]], expected, symbol)
        self.assertEqual([(entry["row"], entry["col"], entry["label"]) for entry in pt.PLACEHOLDERS], [(5, 2, "57–71"), (6, 2, "89–103")])

    def test_navigation_matches_fixture(self):
        for entry in self.fixture["navigation"]:
            matches = entry.get("matches")
            actual = pt.move_focus(entry["from"], entry["key"], matches=matches)
            self.assertEqual(actual, entry["to"], f"{entry['from']} {entry['key']}")
        self.assertEqual(pt.move_focus(1, "Home", ctrl=True), 1)
        self.assertEqual(pt.move_focus(1, "End", meta=True), 118)
        self.assertIsNone(pt.move_focus(26, "ArrowRight", matches=set()))
        self.assertEqual(pt.move_focus(26, "Tab"), 26)

    def test_keyboard_movement_preserves_grid_geometry(self):
        for element in pt.ELEMENTS:
            start = pt.grid_position(element)
            for key in ("ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown", "Home", "End", "PageUp", "PageDown"):
                target_z = pt.move_focus(element["z"], key)
                self.assertTrue(1 <= target_z <= 118, f"{element['symbol']} {key}")
                target = pt.grid_position(target_z)
                if key == "ArrowLeft":
                    self.assertEqual(target["row"], start["row"])
                    self.assertLessEqual(target["col"], start["col"])
                if key == "ArrowRight":
                    self.assertEqual(target["row"], start["row"])
                    self.assertGreaterEqual(target["col"], start["col"])
                if key == "ArrowUp":
                    self.assertEqual(target["col"], start["col"])
                    self.assertLessEqual(target["row"], start["row"])
                if key == "ArrowDown":
                    self.assertEqual(target["col"], start["col"])
                    self.assertGreaterEqual(target["row"], start["row"])
                if key in ("Home", "End"):
                    self.assertEqual(target["row"], start["row"])
                if key == "PageUp":
                    self.assertEqual(target_z, 1)
                if key == "PageDown":
                    self.assertEqual(target_z, 118)

    def test_type_ahead(self):
        self.assertEqual(pt.type_ahead_match("f", 1), 9)
        self.assertEqual(pt.type_ahead_match("f", 9), 26)
        self.assertEqual(pt.type_ahead_match("fe", 1), 26)
        self.assertEqual(pt.type_ahead_match("fe", 26), 26)
        self.assertEqual(pt.type_ahead_match("iron", 1), 26)
        self.assertIsNone(pt.type_ahead_match("zzz", 1))
        self.assertEqual(pt.type_ahead_match("f", 1, matches=[9, 10]), 9)
        self.assertIsNone(pt.type_ahead_match("f", 1, matches=[10]))


class AdapterAndLookupTests(unittest.TestCase):
    def test_normalize_elements_sources(self):
        self.assertEqual([element["symbol"] for element in pt.normalize_elements()], SYMBOLS)
        subset = [pt.get_element("Fe"), pt.get_element("H")]
        self.assertEqual([element["symbol"] for element in pt.normalize_elements(subset)], ["H", "Fe"])
        self.assertEqual([element["symbol"] for element in pt.normalize_elements({"elements": subset})], ["H", "Fe"])
        self.assertEqual([element["symbol"] for element in pt.normalize_elements({"ELEMENTS": subset})], ["H", "Fe"])
        keyed = pt.normalize_elements({"Fe": {"name": "Iron", "z": 26, "atomicWeight": 55.845}, "H": {"name": "Hydrogen", "z": 1}})
        self.assertEqual([element["symbol"] for element in keyed], ["H", "Fe"])
        number_keyed = pt.normalize_elements({26: {"name": "Iron"}, 1: {"name": "Hydrogen"}})
        self.assertEqual([element["symbol"] for element in number_keyed], ["H", "Fe"])
        sparse = pt.normalize_elements([{"z": 26}])
        self.assertEqual(sparse[0]["name"], "Iron")
        self.assertEqual(sparse[0]["category"], "transition-metal")
        self.assertEqual(sparse[0]["group"], 8)
        self.assertEqual(sparse[0]["electronConfiguration"], "[Ar] 3d6 4s2")
        self.assertEqual(len(pt.normalize_elements([{"z": 200}, {"name": "Missing"}, {"z": 26}])), 1)
        self.assertEqual(pt.normalize_elements([{"z": 26, "name": "First"}, {"z": 26, "name": "Second"}])[0]["name"], "Second")

    def test_normalize_element_aliases(self):
        record = pt.normalize_element({
            "atomicNumber": "47", "Symbol": "Ag", "atomic_mass": "107.87",
            "electron_configuration": "[Kr] 4d10 5s1", "series": "Transition Metal",
            "oxidation_states": "+1, +2, +3", "phase": "s", "electronegativityPauling": 1.93,
            "groupNumber": 11, "periodNumber": 5, "block": "d",
        })
        self.assertEqual(record["z"], 47)
        self.assertEqual(record["symbol"], "Ag")
        self.assertEqual(record["name"], "Silver")
        self.assertEqual(record["atomicWeight"], 107.87)
        self.assertEqual(record["atomicWeightText"], "107.87")
        self.assertEqual(record["category"], "transition-metal")
        self.assertEqual(record["oxidationStates"], [1, 2, 3])
        self.assertEqual(record["state"], "solid")
        self.assertEqual(record["electronegativity"], 1.93)
        self.assertEqual(record["group"], 11)
        self.assertEqual(record["period"], 5)
        self.assertEqual(record["block"], "d")
        gas = pt.normalize_element({"symbol": "Xe", "phase": "g", "category": "Noble Gas"})
        self.assertEqual(gas["z"], 54)
        self.assertEqual(gas["category"], "noble-gas")
        self.assertEqual(gas["state"], "gas")
        mass_number = pt.normalize_element({"z": 43, "atomicWeight": "[98]"})
        self.assertEqual(mass_number["atomicWeightKind"], "mass-number")
        self.assertEqual(mass_number["atomicWeight"], 98)
        self.assertEqual(pt.normalize_element({"z": 26, "category": "mystery metal"})["category"], "unknown")

    def test_normalize_element_rejects_bad_records(self):
        with self.assertRaises(TypeError):
            pt.normalize_element({"name": "Unobtainium"})
        with self.assertRaises(pt.RangeError):
            pt.normalize_element({"z": 0})
        with self.assertRaises(pt.RangeError):
            pt.normalize_element({"z": 119})
        with self.assertRaises(pt.RangeError):
            pt.normalize_element({"z": "abc"})
        self.assertEqual(pt.normalize_elements([{"z": 26, "name": "First"}, {"z": 26, "name": "Second"}])[0]["name"], "Second")

    def test_get_element_resolves_every_identifier(self):
        self.assertEqual(pt.get_element(26)["symbol"], "Fe")
        self.assertEqual(pt.get_element("26")["symbol"], "Fe")
        self.assertEqual(pt.get_element("Fe")["z"], 26)
        self.assertEqual(pt.get_element("fe")["z"], 26)
        self.assertEqual(pt.get_element("IRON")["z"], 26)
        self.assertEqual(pt.get_element("aluminum")["z"], 13)
        self.assertEqual(pt.get_element("aluminium")["z"], 13)
        self.assertEqual(pt.get_element("cesium")["z"], 55)
        self.assertEqual(pt.get_element("caesium")["z"], 55)
        self.assertEqual(pt.get_element("sulphur")["z"], 16)
        self.assertEqual(pt.get_element("wolfram")["z"], 74)
        self.assertIsNone(pt.get_element("Fe", pt.ELEMENTS[:10]))
        self.assertIsNone(pt.get_element(999))
        self.assertIsNone(pt.get_element(""))
        self.assertIsNone(pt.get_element(None))
        self.assertEqual(pt.get_element({"symbol": "Fe"})["z"], 26)

    def test_filtering_and_counts(self):
        noble = pt.filter_elements(categories=["noble-gas"])
        self.assertEqual([element["symbol"] for element in noble], ["He", "Ne", "Ar", "Kr", "Xe", "Rn", "Og"])
        self.assertTrue(all(element["category"] == "noble-gas" for element in noble))
        noble_n = pt.filter_elements(categories=["noble-gas"], query="n")
        self.assertEqual([element["symbol"] for element in noble_n], ["Ne", "Ar", "Kr", "Xe", "Rn", "Og"])
        self.assertEqual(pt.filter_elements(query="zzz"), [])
        self.assertEqual(len(pt.filter_elements(categories=["halogen", "alkali-metal"])), 12)
        self.assertEqual(len(pt.filter_elements()), 118)
        self.assertTrue(pt.matches_query(pt.get_element("Fe"), "iron"))
        self.assertFalse(pt.matches_query(pt.get_element("Fe"), "gold"))
        self.assertEqual(pt.normalize_categories(["halogen", "alkali-metal"]), ["alkali-metal", "halogen"])
        self.assertEqual(pt.normalize_categories(["nonsense"]), [])
        self.assertEqual(pt.normalize_categories("noble-gas"), ["noble-gas"])


class CommandLineTests(unittest.TestCase):
    def test_console_output_is_ascii_safe(self):
        result = subprocess.run(
            [sys.executable, "-m", "equation_editor.periodic_table", "Fe", "26", "aluminum"],
            cwd=pt.ROOT, capture_output=True, check=True,
        )
        text = result.stdout.decode("ascii")
        lines = text.strip().splitlines()
        self.assertEqual(len(lines), 3)
        for line in lines[:2]:
            self.assertIn("Fe (Z=26) Iron", line)
            self.assertIn("atomic weight 55.845", line)
        self.assertIn("Al (Z=13) Aluminum", lines[2])
        self.assertIn("atomic weight 26.982", lines[2])
        empty = subprocess.run(
            [sys.executable, "-m", "equation_editor.periodic_table"],
            cwd=pt.ROOT, capture_output=True, check=True,
        )
        self.assertEqual(empty.stdout.decode("ascii").strip(), "118 elements; atomic weights: CIAAW 2024 abridged")
        missing = subprocess.run(
            [sys.executable, "-m", "equation_editor.periodic_table", "qqq"],
            cwd=pt.ROOT, capture_output=True,
        )
        self.assertEqual(missing.returncode, 1)
        self.assertIn("No element matches", missing.stdout.decode("ascii"))


if __name__ == "__main__":
    unittest.main()
