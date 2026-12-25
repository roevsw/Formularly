#!/usr/bin/env python3
"""Regenerate every atomic-weight view from the canonical data table.

The single source of truth is ``data/atomic_weights.json``: the CIAAW
standard atomic weights (2021 report with the 2024 revisions for Gd, Lu and
Zr), the abridged 2024 values used for molar-mass arithmetic, the interval
and uncertainty metadata, and the mass numbers used for elements without a
standard atomic weight.

Everything else is derived from it here:

* ``data/atomic-weights.json`` and ``data/stoichiometry-atomic-weights.json``
  (compact tables with exact decimal strings);
* ``data/empirical-atomic-weights.json`` (numeric weights for the empirical
  formula module);
* the atomic-weight fields of ``app/data/elements.json`` and
  ``app/data/periodic-table-elements.json``;
* the browser data modules ``app/js/core/atomic-weights-data.js``,
  ``app/js/core/chem_atomic_weights.js``, ``app/js/core/elements-data.js``,
  ``app/js/ui/periodic-table-data.js`` and
  ``app/js/core/element-picker-data.js``.

Run after editing the canonical table:

    python3 scripts/build_atomic_weight_views.py
    python3 scripts/build_atomic_weight_views.py --check
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = Path(__file__).resolve().parent
for entry in (str(ROOT), str(SCRIPTS)):
    if entry not in sys.path:
        sys.path.insert(0, entry)

from equation_editor import atomic_weights as canonical  # noqa: E402
import build_atomic_weights_js  # noqa: E402
import build_elements_data  # noqa: E402
import build_periodic_table_data  # noqa: E402

ATOMIC_WEIGHTS_PATH = ROOT / "data" / "atomic_weights.json"
ELEMENTS_JSON_PATH = ROOT / "app" / "data" / "elements.json"
ELEMENT_PICKER_JS_PATH = ROOT / "app" / "js" / "core" / "element-picker-data.js"
ATOMIC_WEIGHTS_JS_PATH = ROOT / "app" / "js" / "core" / "atomic-weights-data.js"


def _json_text(payload: Any) -> str:
    return json.dumps(payload, indent=2, ensure_ascii=False) + "\n"


def render_compact_view(data: Dict[str, Any], *, with_accessed: bool = False) -> str:
    """Compact table used by the stoichiometry and solutions modules."""
    view: Dict[str, Any] = {
        "schema": data["schema"],
        "title": "Abridged Standard Atomic Weights 2024",
        "source": (
            "IUPAC/CIAAW Abridged Standard Atomic Weights 2024, based on the "
            "Atomic Weights 2021 report; gadolinium, lutetium and zirconium "
            "revised in 2024"
        ),
        "url": data["source"]["abridgedUrl"],
        "radioactiveSource": (
            "CIAAW compilation of the most stable known isotopes (NUBASE2026), "
            + data["source"]["radioactiveUrl"]
        ),
        "licence": (
            "Scientific data published by IUPAC/CIAAW; redistributable with "
            "attribution (see THIRD_PARTY_NOTICES.md)"
        ),
        "year": 2024,
    }
    if with_accessed:
        view["accessed"] = data["accessed"]
    view["elements"] = canonical.compact_elements(data)
    return _json_text(view)


def render_empirical_view(data: Dict[str, Any]) -> str:
    """Numeric weight table read by the empirical-formula modules."""
    rows: List[Dict[str, Any]] = []
    for element in data["elements"]:
        row: Dict[str, Any] = {
            "z": element["Z"],
            "symbol": element["symbol"],
            "name": element["name"],
            "weight": float(element["weight"]),
        }
        if element["radioactive"]:
            row["radioactive"] = True
        rows.append(row)
    payload = {
        "source": (
            "CIAAW Abridged Standard Atomic Weights 2024 (based on the IUPAC "
            "Atomic Weights 2021 report; Gd, Lu and Zr revised in 2024)"
        ),
        "url": data["source"]["abridgedUrl"],
        "radioactive_source": data["source"]["radioactiveUrl"],
        "retrieved": data["accessed"],
        "units": "g/mol",
        "note": (
            "Conventional abridged values for normal terrestrial materials. "
            "Radioactive elements without a standard atomic weight carry a "
            "representative mass number of their longest-lived isotope and are "
            "flagged radioactive. Hydrogen is quoted as 1.008."
        ),
        "license": (
            "IUPAC/CIAAW recommended scientific reference values; redistribution "
            "permitted with attribution to IUPAC/CIAAW."
        ),
        "elements": rows,
    }
    return _json_text(payload)


def apply_elements_view(document: Dict[str, Any], data: Dict[str, Any]) -> Dict[str, Any]:
    """Write the canonical weights into the element database records."""
    by_z = {element["atomicNumber"]: element for element in document["elements"]}
    for entry in data["elements"]:
        element = by_z[entry["Z"]]
        element["atomicWeight"] = float(entry["weight"])
        if entry["radioactive"]:
            element["atomicWeightDisplay"] = f"[{entry['weight']}]"
            element["atomicWeightUncertainty"] = None
            element["atomicWeightKind"] = "bracketed"
            standard: Dict[str, Any] = {
                "kind": "radioactive",
                "massNumber": int(entry["weight"]),
                "display": f"[{entry['weight']}]",
            }
        else:
            element["atomicWeightDisplay"] = (
                f"{entry['abridged']} \u00b1 {entry['abridgedUncertainty']}"
            )
            element["atomicWeightUncertainty"] = entry["abridgedUncertainty"]
            element["atomicWeightKind"] = "standard"
            if entry["interval"] is not None:
                standard = {"kind": "interval", "interval": list(entry["interval"])}
            else:
                value = float(entry["standardWeight"].split("(")[0])
                standard = {
                    "kind": "value",
                    "value": value,
                    "uncertainty": entry["uncertainty"],
                }
            standard["display"] = entry["standardDisplay"]
            if entry.get("standardNotes"):
                standard["notes"] = list(entry["standardNotes"])
        element["standardAtomicWeight"] = standard
    return document


def render_atomic_weights_js(data: Dict[str, Any]) -> str:
    """Browser shared module with the compact rows and lookup maps."""
    rows = canonical.compact_elements(data)
    rows_json = ",\n".join(
        "    " + json.dumps(row, ensure_ascii=False, separators=(", ", ": ")) for row in rows
    )
    return (
        "// Generated from data/atomic_weights.json by scripts/build_atomic_weight_views.py.\n"
        "// Do not edit by hand: edit data/atomic_weights.json and re-run the script.\n"
        "// Source: IUPAC/CIAAW standard atomic weights (2021 report with the 2024\n"
        "// revisions) and abridged 2024 values; CIAAW radioactive-element mass numbers.\n\n"
        "export const ATOMIC_WEIGHT_TABLE = Object.freeze(\n"
        "  [\n"
        f"{rows_json},\n"
        "  ].map((row) => Object.freeze(row)),\n"
        ");\n\n"
        "export const ATOMIC_WEIGHTS = Object.freeze(\n"
        "  Object.fromEntries(ATOMIC_WEIGHT_TABLE.map((row) => [row.symbol, Number(row.weight)])),\n"
        ");\n\n"
        "export const ELEMENT_NAMES = Object.freeze(\n"
        "  Object.fromEntries(ATOMIC_WEIGHT_TABLE.map((row) => [row.symbol, row.name])),\n"
        ");\n\n"
        "export const ATOMIC_NUMBERS = Object.freeze(\n"
        "  Object.fromEntries(ATOMIC_WEIGHT_TABLE.map((row) => [row.symbol, row.z])),\n"
        ");\n\n"
        "export const ELEMENT_RECORDS = Object.freeze(\n"
        "  ATOMIC_WEIGHT_TABLE.map((row) => Object.freeze({\n"
        "    z: row.z,\n"
        "    symbol: row.symbol,\n"
        "    name: row.name,\n"
        "    weight: Number(row.weight),\n"
        "    standardAtomicWeight: row.standard,\n"
        "  })),\n"
        ");\n\n"
        "export const RADIOACTIVE_ELEMENTS = Object.freeze(\n"
        "  ATOMIC_WEIGHT_TABLE.filter((row) => !row.standard).map((row) => row.symbol),\n"
        ");\n\n"
        "export const ATOMIC_WEIGHT_SOURCE = Object.freeze({\n"
        f"  schema: {json.dumps(data['schema'])},\n"
        "  title: 'Abridged Standard Atomic Weights 2024 (IUPAC CIAAW)',\n"
        "  source: 'https://ciaaw.org/abridged-atomic-weights.htm',\n"
        "  url: 'https://ciaaw.org/abridged-atomic-weights.htm',\n"
        f"  radioactiveSource: {json.dumps(data['source']['radioactiveUrl'])},\n"
        "  year: 2024,\n"
        f"  accessed: {json.dumps(data['accessed'])},\n"
        "  licence:\n"
        "    'IUPAC/CIAAW scientific data are freely available for scientific and '\n"
        "    + 'educational use; factual values are not subject to copyright. '\n"
        "    + 'Attribution to IUPAC CIAAW is requested.',\n"
        "});\n"
    )


def _atomic_weight_value(weight_text: str) -> Any:
    """JSON number for an element-picker row: integers stay integers."""
    if "." in weight_text:
        return float(weight_text)
    return int(weight_text)


def render_element_picker_js(source: str, data: Dict[str, Any]) -> str:
    """Sync the periodic-table picker rows with the canonical weights."""
    start_marker = "export const ELEMENTS = [\n"
    end_marker = "\n];"
    start = source.index(start_marker) + len(start_marker)
    end = source.index(end_marker, start)
    by_symbol = {entry["symbol"]: entry for entry in data["elements"]}
    lines: List[str] = []
    for raw in source[start:end].splitlines():
        stripped = raw.strip()
        if not stripped:
            continue
        row = json.loads(stripped.rstrip(","))
        entry = by_symbol[row["symbol"]]
        row["name"] = entry["name"]
        row["weight"] = _atomic_weight_value(entry["weight"])
        row["weightText"] = (
            f"[{entry['weight']}]" if entry["radioactive"] else entry["abridged"]
        )
        row["weightUncertainty"] = (
            None if entry["radioactive"] else entry["abridgedUncertainty"]
        )
        row["massNumberOnly"] = bool(entry["radioactive"])
        lines.append("  " + json.dumps(row, ensure_ascii=False) + ",")
    return source[:start] + "\n".join(lines) + source[end:]


def build_outputs() -> Dict[str, str]:
    """Return the generated content of every view keyed by repo-relative path."""
    data = canonical.load_atomic_weights(ATOMIC_WEIGHTS_PATH)
    outputs: Dict[str, str] = {}

    outputs["data/atomic-weights.json"] = render_compact_view(data)
    outputs["data/stoichiometry-atomic-weights.json"] = render_compact_view(
        data, with_accessed=True
    )
    outputs["data/empirical-atomic-weights.json"] = render_empirical_view(data)

    elements_document = json.loads(ELEMENTS_JSON_PATH.read_text(encoding="utf-8"))
    apply_elements_view(elements_document, data)
    outputs["app/data/elements.json"] = _json_text(elements_document)
    outputs["app/js/core/elements-data.js"] = build_elements_data.render(elements_document)

    outputs.update(build_periodic_table_data.build_outputs())

    isotopes = json.loads(
        (ROOT / "data" / "isotope_masses.json").read_text(encoding="utf-8")
    )
    outputs["app/js/core/chem_atomic_weights.js"] = build_atomic_weights_js.render(
        data, isotopes
    )
    outputs["app/js/core/atomic-weights-data.js"] = render_atomic_weights_js(data)
    return outputs


def main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="exit 1 if any generated view is stale")
    args = parser.parse_args(argv)
    outputs = build_outputs()
    if args.check:
        stale: List[str] = []
        for rel, content in outputs.items():
            path = ROOT / rel
            current = path.read_text(encoding="utf-8") if path.exists() else ""
            if current != content:
                stale.append(rel)
        if stale:
            print("out of date: " + ", ".join(stale), file=sys.stderr)
            print("run scripts/build_atomic_weight_views.py to regenerate", file=sys.stderr)
            return 1
        print(f"atomic-weight views are up to date ({len(outputs)} files, 118 elements)")
        return 0
    for rel, content in outputs.items():
        path = ROOT / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(content, encoding="utf-8", newline="\n")
        tmp.replace(path)
        print(f"wrote {rel} ({len(content)} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
