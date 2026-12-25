#!/usr/bin/env python3
"""Regenerate app/js/core/chem_atomic_weights.js from the canonical JSON data.

The canonical table is data/atomic_weights.json, which the Python molar-mass
module reads directly. The browser has no module loader for JSON, so this
script writes the same objects into a plain ES module. Run it after editing
the canonical table:

    python3 scripts/build_atomic_weights_js.py
    python3 scripts/build_atomic_weights_js.py --check

The unit tests check that the generated module and the canonical file agree.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ATOMIC_PATH = ROOT / "data" / "atomic_weights.json"
ISOTOPE_PATH = ROOT / "data" / "isotope_masses.json"
TARGET_PATH = ROOT / "app" / "js" / "core" / "chem_atomic_weights.js"


def render(atomic: dict, isotopes: dict) -> str:
    header = (
        "// Generated from data/atomic_weights.json and data/isotope_masses.json by\n"
        "// scripts/build_atomic_weights_js.py; edit the JSON files and re-run the script.\n"
        "// Sources: CIAAW/IUPAC standard atomic weights (2021, 2024 revisions) and\n"
        "// NIST Atomic Weights and Isotopic Compositions (public domain).\n"
        "// See docs/DATA-NOTES.md for citations and licence notes.\n\n"
    )
    return (
        header
        + "export const ATOMIC_WEIGHTS = "
        + json.dumps(atomic, ensure_ascii=False, separators=(",", ":"))
        + ";\n\n"
        + "export const ISOTOPE_MASSES = "
        + json.dumps(isotopes, ensure_ascii=False, separators=(",", ":"))
        + ";\n"
    )


def build_outputs() -> dict[str, str]:
    atomic = json.loads(ATOMIC_PATH.read_text(encoding="utf-8"))
    isotopes = json.loads(ISOTOPE_PATH.read_text(encoding="utf-8"))
    return {"app/js/core/chem_atomic_weights.js": render(atomic, isotopes)}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="exit 1 if the generated module is stale")
    args = parser.parse_args(argv)
    content = build_outputs()["app/js/core/chem_atomic_weights.js"]
    if args.check:
        current = TARGET_PATH.read_text(encoding="utf-8") if TARGET_PATH.exists() else ""
        if current != content:
            print(f"{TARGET_PATH.relative_to(ROOT)} is out of date; run scripts/build_atomic_weights_js.py", file=sys.stderr)
            return 1
        atomic = json.loads(ATOMIC_PATH.read_text(encoding="utf-8"))
        isotopes = json.loads(ISOTOPE_PATH.read_text(encoding="utf-8"))
        print(f"{TARGET_PATH.relative_to(ROOT)} is up to date: {len(atomic['elements'])} elements, "
              f"{len(isotopes['isotopes'])} nuclides")
        return 0
    atomic = json.loads(ATOMIC_PATH.read_text(encoding="utf-8"))
    isotopes = json.loads(ISOTOPE_PATH.read_text(encoding="utf-8"))
    TARGET_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = TARGET_PATH.with_name(TARGET_PATH.name + ".tmp")
    tmp.write_text(content, encoding="utf-8", newline="\n")
    tmp.replace(TARGET_PATH)
    print(f"wrote {TARGET_PATH.relative_to(ROOT)}: {len(atomic['elements'])} elements, "
          f"{len(isotopes['isotopes'])} nuclides")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
