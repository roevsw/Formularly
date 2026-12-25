"""Checks that both periodic-table views come from one generated data source.

The canonical element database is ``app/data/elements.json``.  The picker
records, the periodic-table records and the JSON copy read by the Python
service are written by ``scripts/build_periodic_table_data.py``; these checks
confirm the generated files are current and that every field in each view
matches the canonical record it came from.
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CANONICAL_JSON = ROOT / "app" / "data" / "elements.json"
RECORDS_JS = ROOT / "app" / "js" / "core" / "periodic-table-records.js"
PICKER_DATA_JS = ROOT / "app" / "js" / "core" / "element-picker-data.js"
PERIODIC_DATA_JS = ROOT / "app" / "js" / "ui" / "periodic-table-data.js"
PERIODIC_JSON = ROOT / "app" / "data" / "periodic-table-elements.json"
PERIODIC_COMPONENT_JS = ROOT / "app" / "js" / "ui" / "periodic-table.js"
PICKER_COMPONENT_JS = ROOT / "app" / "js" / "ui" / "element-picker.js"
PICKER_PANEL_JS = ROOT / "app" / "js" / "ui" / "element-picker-panel.js"
APP_JS = ROOT / "app" / "js" / "app.js"
INDEX_HTML = ROOT / "app" / "index.html"
BUILD_SCRIPT = ROOT / "scripts" / "build_periodic_table_data.py"

PICKER_CATEGORY = {
    "alkali metal": "alkali-metal",
    "alkaline earth metal": "alkaline-earth-metal",
    "transition metal": "transition-metal",
    "post-transition metal": "post-transition-metal",
    "metalloid": "metalloid",
    "nonmetal": "nonmetal",
    "halogen": "halogen",
    "noble gas": "noble-gas",
    "lanthanide": "lanthanide",
    "actinide": "actinide",
}
PERIODIC_CATEGORY = {"nonmetal": "reactive-nonmetal"}


def parse_json_export(source: str, name: str):
    pattern = rf"export const {name} = (\[.*?\]|\{{.*?\}});\n"
    match = re.search(pattern, source, re.S)
    if not match:
        raise AssertionError(f"{name} export not found")
    return json.loads(match.group(1))


def load_records() -> dict:
    source = RECORDS_JS.read_text(encoding="utf-8")
    block = re.search(r"export const ELEMENTS = \[(.*?)\n\];", source, re.S)
    if not block:
        raise AssertionError("ELEMENTS array not found")
    picker = [json.loads(line.strip().rstrip(",")) for line in block.group(1).splitlines() if line.strip()]
    periodic = parse_json_export(source, "PERIODIC_TABLE_ELEMENTS")
    meta = parse_json_export(source, "PERIODIC_TABLE_META")
    return {"picker": picker, "periodic": periodic, "meta": meta}


def canonical() -> dict[int, dict]:
    payload = json.loads(CANONICAL_JSON.read_text(encoding="utf-8"))
    return {int(item["atomicNumber"]): item for item in payload["elements"]}


class GeneratedDataTests(unittest.TestCase):
    def test_generated_files_are_current(self):
        result = subprocess.run(
            [sys.executable, str(BUILD_SCRIPT), "--check"],
            cwd=ROOT, capture_output=True, text=True, encoding="utf-8",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("up to date", result.stdout)

    def test_picker_view_matches_canonical_database(self):
        records = load_records()["picker"]
        source = canonical()
        self.assertEqual(len(records), 118)
        self.assertEqual([record["z"] for record in records], list(range(1, 119)))
        for record in records:
            raw = source[record["z"]]
            symbol = raw["symbol"]
            self.assertEqual(record["symbol"], symbol)
            self.assertEqual(record["name"], raw["name"])
            self.assertEqual(record["weight"], raw["atomicWeight"], symbol)
            if raw["atomicWeightKind"] == "bracketed":
                self.assertEqual(record["weightText"], raw["atomicWeightDisplay"], symbol)
                self.assertTrue(record["massNumberOnly"], symbol)
            else:
                expected_text = raw["atomicWeightDisplay"].split("±", 1)[0].strip()
                self.assertEqual(record["weightText"], expected_text, symbol)
                self.assertFalse(record["massNumberOnly"], symbol)
            self.assertEqual(record["weightUncertainty"], raw["atomicWeightUncertainty"], symbol)
            self.assertEqual(record["category"], PICKER_CATEGORY[raw["category"]], symbol)
            self.assertEqual(record["group"], raw["group"], symbol)
            self.assertEqual(record["period"], raw["period"], symbol)
            self.assertEqual(record["block"], raw["block"], symbol)
            z = raw["atomicNumber"]
            if 57 <= z <= 71:
                self.assertEqual((record["table"], record["row"], record["col"]), ("lanthanide", 8, 3 + z - 57), symbol)
            elif 89 <= z <= 103:
                self.assertEqual((record["table"], record["row"], record["col"]), ("actinide", 9, 3 + z - 89), symbol)
            else:
                self.assertEqual((record["table"], record["row"], record["col"]), ("main", raw["period"], raw["group"]), symbol)
            self.assertEqual(record["electronConfiguration"], raw["electronConfiguration"], symbol)
            self.assertEqual(record["configPredicted"], bool(raw["electronConfigurationPredicted"]), symbol)
            self.assertEqual(record["electronegativity"], raw["electronegativity"], symbol)
            self.assertEqual(record["oxidationStates"], raw["oxidationStates"], symbol)
            self.assertEqual(record["state"], raw["stateAtSTP"], symbol)
            self.assertEqual(record["statePredicted"], bool(raw["statePredicted"]), symbol)
            self.assertEqual(record["meltingPoint"], raw["meltingPointK"], symbol)
            self.assertEqual(record["boilingPoint"], raw["boilingPointK"], symbol)
            self.assertEqual(record["density"], raw["densityGcm3"], symbol)
            expected_discovery = str(raw["discoveryYear"]) if raw["discoveryYear"] is not None else None
            self.assertEqual(record["discovered"], expected_discovery, symbol)

    def test_periodic_view_matches_canonical_database(self):
        records = load_records()["periodic"]
        source = canonical()
        payload = json.loads(PERIODIC_JSON.read_text(encoding="utf-8"))
        self.assertEqual(payload["elements"], records)
        self.assertEqual(len(records), 118)
        for record in records:
            raw = source[record["z"]]
            symbol = raw["symbol"]
            self.assertEqual(record["symbol"], symbol)
            self.assertEqual(record["name"], raw["name"], symbol)
            self.assertEqual(record["atomicWeight"], raw["atomicWeight"], symbol)
            if raw["atomicWeightKind"] == "bracketed":
                self.assertEqual(record["atomicWeightKind"], "mass-number", symbol)
                self.assertEqual(record["atomicWeightText"], raw["atomicWeightDisplay"].strip("[]"), symbol)
            else:
                expected = "1.008" if symbol == "H" else raw["atomicWeightDisplay"].split("±", 1)[0].strip()
                self.assertEqual(record["atomicWeightText"], expected, symbol)
                interval = raw.get("standardAtomicWeight") or {}
                if interval.get("kind") == "interval":
                    self.assertEqual(record["atomicWeightKind"], "interval", symbol)
                    self.assertEqual(record["atomicWeightInterval"], interval["interval"], symbol)
                else:
                    self.assertEqual(record["atomicWeightKind"], "standard", symbol)
            category = PICKER_CATEGORY[raw["category"]]
            self.assertEqual(record["category"], PERIODIC_CATEGORY.get(category, category), symbol)
            expected_group = raw["group"] if raw["group"] is not None else 3
            self.assertEqual(record["group"], expected_group, symbol)
            self.assertEqual(record["period"], raw["period"], symbol)
            self.assertEqual(record["block"], raw["block"], symbol)
            self.assertEqual(record["electronConfiguration"], raw["electronConfiguration"], symbol)
            self.assertEqual(record["electronegativity"], raw["electronegativity"], symbol)
            self.assertEqual(record["oxidationStates"], raw["oxidationStates"], symbol)
            expected_state = "unknown" if record["z"] >= 104 else raw["stateAtSTP"]
            self.assertEqual(record["state"], expected_state, symbol)
            self.assertIn("atomicWeightText", record)
            self.assertNotIn("^", record["electronConfiguration"])
            if symbol in ("Al", "Cs", "S", "W"):
                aliases = [alias.lower() for alias in record.get("aliases", [])]
                self.assertTrue(aliases, symbol)
        self.assertEqual(load_records()["meta"], payload["meta"])
        self.assertEqual(payload["meta"]["elementCount"], 118)
        self.assertEqual(payload["meta"]["canonicalSource"], "app/data/elements.json")

    def test_both_table_modules_import_the_generated_records(self):
        picker_data = PICKER_DATA_JS.read_text(encoding="utf-8")
        periodic_data = PERIODIC_DATA_JS.read_text(encoding="utf-8")
        self.assertIn("from './periodic-table-records.js'", picker_data)
        self.assertIn("from '../core/periodic-table-records.js'", periodic_data)
        self.assertNotIn('"symbol": "H"', picker_data)
        self.assertNotIn('"symbol": "H"', periodic_data)

    def test_one_component_serves_workspace_and_modal(self):
        component = PERIODIC_COMPONENT_JS.read_text(encoding="utf-8")
        picker = PICKER_COMPONENT_JS.read_text(encoding="utf-8")
        panel = PICKER_PANEL_JS.read_text(encoding="utf-8")
        app = APP_JS.read_text(encoding="utf-8")
        html = INDEX_HTML.read_text(encoding="utf-8")
        self.assertIn("import { createElementPicker } from './element-picker.js'", component)
        self.assertIn("new PeriodicTableController", component)
        self.assertIn("export function mountPeriodicTable", component)
        self.assertNotIn("renderGridHTML", component)
        self.assertNotIn("renderLegendHTML", component)
        self.assertNotIn("renderDetailHTML", component)
        self.assertNotIn("PERIODIC_TABLE_STYLES", component)
        self.assertNotIn("attachShadow", component)
        self.assertIn("export class ElementPicker", picker)
        self.assertIn("createElementPicker", panel)
        self.assertIn("mountPeriodicTable(host", app)
        self.assertIn("element-picker.css", html)
        self.assertIn("element-picker-mount", html)

    def test_python_module_reads_generated_json(self):
        from equation_editor import periodic_table as pt
        self.assertEqual(pt.DATA_PATH, PERIODIC_JSON)
        self.assertEqual(len(pt.ELEMENTS), 118)
        self.assertEqual(pt.get_element("Al")["name"], "Aluminum")
        self.assertEqual(pt.get_element("Fe")["atomicWeightText"], "55.845")
        self.assertEqual(pt.get_element("Tc")["atomicWeightText"], "98")


if __name__ == "__main__":
    unittest.main()
