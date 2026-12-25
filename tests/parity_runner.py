#!/usr/bin/env python3
"""Run the shared parity cases through the Python engine and print JSON."""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from equation_editor import thermo  # noqa: E402


def main() -> int:
    cases = json.loads((ROOT / "tests" / "parity_cases.json").read_text(encoding="utf-8"))
    out = {}
    for case in cases:
        fn = getattr(thermo, case["fn"])
        args = case.get("args", [])
        kwargs = case.get("kwargs", {})
        try:
            out[case["id"]] = {"ok": True, "result": fn(*args, **kwargs)}
        except Exception as exc:  # pragma: no cover - surfaced by the parity comparison
            out[case["id"]] = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
    json.dump(out, sys.stdout, ensure_ascii=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
