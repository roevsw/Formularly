#!/usr/bin/env python3
"""Generate app/js/core/elements-data.js from app/data/elements.json.

The JSON file is the single source of truth for the element database. The
browser app imports the generated ES module so that element lookups stay
synchronous and work offline; this script keeps the two in sync.

Usage:
    python3 scripts/build_elements_data.py          # regenerate
    python3 scripts/build_elements_data.py --check  # verify up to date
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
JSON_PATH = ROOT / "app" / "data" / "elements.json"
JS_PATH = ROOT / "app" / "js" / "core" / "elements-data.js"

HEADER = """/**
 * Generated from app/data/elements.json by scripts/build_elements_data.py.
 * Do not edit by hand: edit app/data/elements.json and regenerate.
 */
export const ELEMENTS_DATA = """


def render(data: dict) -> str:
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    # U+2028/U+2029 are valid JSON but line terminators in older JavaScript.
    payload = payload.replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")
    return HEADER + payload + ";\n"


def load_json() -> dict:
    with JSON_PATH.open("r", encoding="utf-8") as fh:
        data = json.load(fh)
    if not isinstance(data.get("elements"), list) or len(data["elements"]) != 118:
        raise SystemExit("app/data/elements.json must contain 118 elements")
    return data


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="exit 1 if elements-data.js is stale")
    args = parser.parse_args(argv)
    data = load_json()
    content = render(data)
    if args.check:
        current = JS_PATH.read_text(encoding="utf-8") if JS_PATH.exists() else ""
        if current != content:
            print(f"{JS_PATH} is out of date; run scripts/build_elements_data.py", file=sys.stderr)
            return 1
        print(f"{JS_PATH} is up to date ({len(data['elements'])} elements, {len(data.get('polyatomicIons', []))} ions)")
        return 0
    JS_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = JS_PATH.with_name(JS_PATH.name + ".tmp")
    tmp.write_text(content, encoding="utf-8", newline="\n")
    tmp.replace(JS_PATH)
    print(f"wrote {JS_PATH} ({JS_PATH.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
