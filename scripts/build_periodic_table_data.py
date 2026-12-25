#!/usr/bin/env python3
"""Build the periodic-table data views from the canonical element database.

``app/data/elements.json`` is the single source of truth for the 118 element
records.  Two consumers need different projections of that data:

* the element picker and periodic-table component (``app/js/core/periodic-table-records.js``);
* the Python service layer (``app/data/periodic-table-elements.json``).

This script reads the canonical JSON and writes both views plus the legacy
``app/js/ui/periodic-table-data.js`` re-export.  Re-run it after editing the
element database::

    python3 scripts/build_periodic_table_data.py
    python3 scripts/build_periodic_table_data.py --check
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCE_PATH = ROOT / "app" / "data" / "elements.json"
RECORDS_JS = ROOT / "app" / "js" / "core" / "periodic-table-records.js"
PERIODIC_JS = ROOT / "app" / "js" / "ui" / "periodic-table-data.js"
PERIODIC_JSON = ROOT / "app" / "data" / "periodic-table-elements.json"

# Canonical category labels in app/data/elements.json mapped to the picker's
# kebab-case identifiers.  The periodic-table view renames nonmetals to
# "reactive-nonmetal" so its ten categories keep their published labels.
PICKER_CATEGORIES = {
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

PERIODIC_CATEGORIES = {
    "nonmetal": "reactive-nonmetal",
}

# Common names accepted by lookup in addition to the canonical name/aliases.
EXTRA_ALIASES = {
    "W": ["Wolfram"],
}

# Elements without measured chemistry use the neutral display state.
UNKNOWN_STATE_FROM = 104

NOBLE_CORES = {"He": 2, "Ne": 10, "Ar": 18, "Kr": 36, "Xe": 54, "Rn": 86}


def _display_weight_text(record: dict) -> str:
    display = str(record["atomicWeightDisplay"])
    if record["atomicWeightKind"] == "bracketed":
        return display.strip("[]")
    return display.split("±", 1)[0].strip()


def _picker_category(record: dict) -> str:
    label = str(record["category"])
    if label not in PICKER_CATEGORIES:
        raise ValueError(f"unknown element category {label!r} for {record['symbol']}")
    return PICKER_CATEGORIES[label]


def _periodic_category(record: dict) -> str:
    category = _picker_category(record)
    return PERIODIC_CATEGORIES.get(category, category)


def _layout(record: dict) -> tuple[str, int, int]:
    z = int(record["atomicNumber"])
    period = int(record["period"])
    block = str(record["block"])
    if 57 <= z <= 71:
        return "lanthanide", 8, 3 + (z - 57)
    if 89 <= z <= 103:
        return "actinide", 9, 3 + (z - 89)
    group = record.get("group")
    if group is None:
        raise ValueError(f"main-grid element {record['symbol']} has no group")
    return "main", period, int(group)


def _aliases(record: dict) -> list[str]:
    aliases = [str(alias) for alias in record.get("aliases") or []]
    for extra in [record.get("name"), *EXTRA_ALIASES.get(record["symbol"], [])]:
        if extra and extra not in aliases and extra != record.get("nameIUPAC"):
            aliases.append(extra)
    return aliases


def build_picker_records(elements: list[dict]) -> list[dict]:
    records = []
    for record in elements:
        table, row, col = _layout(record)
        records.append({
            "z": int(record["atomicNumber"]),
            "symbol": record["symbol"],
            "name": record["name"],
            "weight": record["atomicWeight"],
            "weightText": record["atomicWeightDisplay"].strip()
            if record["atomicWeightKind"] == "bracketed"
            else record["atomicWeightDisplay"].split("±", 1)[0].strip(),
            "weightUncertainty": record.get("atomicWeightUncertainty"),
            "massNumberOnly": record["atomicWeightKind"] == "bracketed",
            "category": _picker_category(record),
            "group": record.get("group"),
            "period": int(record["period"]),
            "block": str(record["block"]),
            "table": table,
            "row": row,
            "col": col,
            "electronConfiguration": record["electronConfiguration"],
            "configPredicted": bool(record.get("electronConfigurationPredicted")),
            "electronegativity": record.get("electronegativity"),
            "oxidationStates": list(record.get("oxidationStates") or []),
            "state": record["stateAtSTP"],
            "statePredicted": bool(record.get("statePredicted")),
            "meltingPoint": record.get("meltingPointK"),
            "boilingPoint": record.get("boilingPointK"),
            "density": record.get("densityGcm3"),
            "discovered": str(record["discoveryYear"]) if record.get("discoveryYear") is not None else None,
        })
    return records


def build_periodic_records(elements: list[dict]) -> list[dict]:
    records = []
    for record in elements:
        z = int(record["atomicNumber"])
        symbol = record["symbol"]
        kind = "mass-number" if record["atomicWeightKind"] == "bracketed" else "standard"
        weight_text = _display_weight_text(record)
        standard = record.get("standardAtomicWeight") or {}
        interval = None
        if record["atomicWeightKind"] != "bracketed" and standard.get("kind") == "interval":
            kind = "interval"
            interval = [float(value) for value in standard["interval"]]
        if symbol == "H":
            weight_text = "1.008"
        output = {
            "z": z,
            "symbol": symbol,
            "name": record["name"],
            "atomicWeight": record["atomicWeight"],
            "atomicWeightText": weight_text,
            "atomicWeightKind": kind,
            "category": _periodic_category(record),
            "group": record.get("group") if record.get("group") is not None else 3,
            "period": int(record["period"]),
            "block": str(record["block"]),
            "electronConfiguration": record["electronConfiguration"],
            "electronegativity": record.get("electronegativity"),
            "oxidationStates": list(record.get("oxidationStates") or []),
            "state": "unknown" if z >= UNKNOWN_STATE_FROM else record["stateAtSTP"],
        }
        if interval is not None:
            output["atomicWeightInterval"] = interval
        aliases = _aliases(record)
        if aliases:
            output["aliases"] = aliases
        records.append(output)
    return records


def build_meta(source_meta: dict, elements: list[dict]) -> dict:
    return {
        "title": "Periodic table element data",
        "elementCount": len(elements),
        "atomicWeights": {
            "source": "IUPAC/CIAAW Standard Atomic Weights 2024 (abridged; based on Atomic Weights 2021, including the 2024 revisions for Gd, Lu and Zr)",
            "year": 2024,
            "url": "https://ciaaw.org/abridged-atomic-weights.htm",
            "fullTableUrl": "https://ciaaw.org/atomic-weights.htm",
            "note": "Values are conventional abridged standard atomic weights in g/mol. atomicWeightInterval records the CIAAW interval for elements whose normal terrestrial isotopic composition varies. Square-bracketed mass numbers are the mass number of the longest-lived known isotope of elements that have no standard atomic weight.",
        },
        "electronegativity": {
            "scale": "Pauling",
            "source": "CRC Handbook of Chemistry and Physics; IUPAC periodic table",
            "note": "Null where no accepted value is tabulated; values for the heaviest elements are estimates.",
        },
        "electronConfigurations": {
            "source": "NIST Atomic Spectra Database; IUPAC periodic table",
            "note": "Ground-state configurations with a noble-gas core in brackets. Configurations for elements without measured values follow published predictions.",
        },
        "oxidationStates": {
            "source": "IUPAC periodic table and CRC Handbook common oxidation states",
            "note": "Frequently observed states; not an exhaustive list. Empty arrays mark elements whose chemistry is not characterised.",
        },
        "licence": "MIT (Formularly project). Numeric data compiled from public IUPAC/CIAAW, NIST and CRC sources.",
        "canonicalSource": "app/data/elements.json",
    }


def render_records_js(picker_records: list[dict], periodic_records: list[dict], meta: dict) -> str:
    picker_lines = ",\n".join("  " + json.dumps(record, ensure_ascii=False) for record in picker_records)
    periodic_json = json.dumps(periodic_records, indent=2, ensure_ascii=False)
    meta_json = json.dumps(meta, indent=2, ensure_ascii=False)
    return (
        "/**\n"
        " * Generated from app/data/elements.json by scripts/build_periodic_table_data.py.\n"
        " * Do not edit by hand: edit app/data/elements.json and regenerate.\n"
        " *\n"
        " * ELEMENTS is the element-picker projection (layout, display strings and\n"
        " * physical properties); PERIODIC_TABLE_ELEMENTS is the compact projection\n"
        " * used by the accessible grid and the Python service.  Both come from the\n"
        " * same 118 canonical records.\n"
        " */\n"
        f"export const ELEMENTS = [\n{picker_lines}\n];\n\n"
        f"export const PERIODIC_TABLE_ELEMENTS = {periodic_json};\n\n"
        f"export const PERIODIC_TABLE_META = {meta_json};\n\n"
        "export default ELEMENTS;\n"
    )


def render_periodic_data_js() -> str:
    return (
        "/**\n"
        " * Periodic table dataset for the browser components.\n"
        " *\n"
        " * Generated from app/data/elements.json by scripts/build_periodic_table_data.py.\n"
        " * This module only re-exports the records generated from the canonical\n"
        " * element database; edit app/data/elements.json and regenerate instead.\n"
        " */\n"
        "import { PERIODIC_TABLE_ELEMENTS, PERIODIC_TABLE_META } from '../core/periodic-table-records.js';\n\n"
        "export { PERIODIC_TABLE_ELEMENTS, PERIODIC_TABLE_META };\n"
        "export default PERIODIC_TABLE_ELEMENTS;\n"
    )


def build_outputs() -> dict[str, str]:
    """Return the generated content of every periodic-table view."""
    picker_records, periodic_records, meta = build()
    return {
        "app/js/core/periodic-table-records.js": render_records_js(picker_records, periodic_records, meta),
        "app/js/ui/periodic-table-data.js": render_periodic_data_js(),
        "app/data/periodic-table-elements.json": json.dumps(
            {"meta": meta, "elements": periodic_records}, indent=2, ensure_ascii=False
        ) + "\n",
    }


def build() -> tuple[list[dict], list[dict], dict]:
    payload = json.loads(SOURCE_PATH.read_text(encoding="utf-8"))
    elements = payload["elements"]
    if len(elements) != 118:
        raise SystemExit("app/data/elements.json must contain 118 elements")
    picker_records = build_picker_records(elements)
    periodic_records = build_periodic_records(elements)
    meta = build_meta(payload.get("meta", {}), periodic_records)
    return picker_records, periodic_records, meta


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="exit 1 when a generated file is stale")
    args = parser.parse_args(argv)

    picker_records, periodic_records, meta = build()
    records_js = render_records_js(picker_records, periodic_records, meta)
    periodic_js = render_periodic_data_js()
    periodic_json = json.dumps({"meta": meta, "elements": periodic_records}, indent=2, ensure_ascii=False) + "\n"

    outputs = {
        RECORDS_JS: records_js,
        PERIODIC_JS: periodic_js,
        PERIODIC_JSON: periodic_json,
    }
    stale = []
    for path, content in outputs.items():
        if args.check:
            current = path.read_text(encoding="utf-8") if path.exists() else ""
            if current != content:
                stale.append(path.relative_to(ROOT).as_posix())
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_name(path.name + ".tmp")
            tmp.write_text(content, encoding="utf-8", newline="\n")
            tmp.replace(path)
    if args.check:
        if stale:
            print("Out of date: " + ", ".join(stale), file=sys.stderr)
            return 1
        print(f"Generated periodic-table views are up to date ({len(periodic_records)} elements)")
        return 0
    print(f"Wrote {RECORDS_JS.relative_to(ROOT)}, {PERIODIC_JS.relative_to(ROOT)} and "
          f"{PERIODIC_JSON.relative_to(ROOT)} ({len(periodic_records)} elements)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
