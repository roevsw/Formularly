"""Validate the generated icon tree and the files in the project that use it.

    python3 scripts/check_icons.py                 # full report, exit 1 on failure
    python3 scripts/check_icons.py --json          # machine readable summary
    python3 scripts/check_icons.py --skip-project  # tree checks only
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))

# iconkit imports numpy and Pillow. Check for them first so a missing module is
# reported with a clear message instead of a Python traceback.
_REQUIRED_MODULES = (("numpy", "numpy"), ("PIL", "Pillow"))
_MISSING_MODULES = [
    label for module, label in _REQUIRED_MODULES if importlib.util.find_spec(module) is None
]
if _MISSING_MODULES:
    print(
        "error: check_icons.py needs numpy and Pillow; missing Python module(s): "
        + ", ".join(_MISSING_MODULES)
        + ". Install the development requirements (pip install -r requirements-dev.txt).",
        file=sys.stderr,
    )
    raise SystemExit(2)

try:
    from iconkit import checks  # noqa: E402
except ImportError as exc:  # pragma: no cover - only when requirements are missing
    missing = getattr(exc, "name", "") or str(exc)
    print(
        f"error: check_icons.py cannot import its dependencies: missing Python module '{missing}'. "
        "Install the development requirements (pip install -r requirements-dev.txt).",
        file=sys.stderr,
    )
    raise SystemExit(2) from None


def find_repo(start: Path) -> Path | None:
    for candidate in [start, *start.parents]:
        if (candidate / "app" / "manifest.webmanifest").exists() and (candidate / "equation_editor").is_dir():
            return candidate
    return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--generated", default=str(ROOT / "assets" / "generated"))
    parser.add_argument("--source", default=str(ROOT / "assets" / "source"))
    parser.add_argument("--repo", default=None, help="project root to check wiring against (found automatically)")
    parser.add_argument("--skip-project", action="store_true", help="only check the generated tree")
    parser.add_argument("--json", action="store_true", help="print a JSON summary instead of a report")
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args(argv)

    out_dir = Path(args.generated)
    source_dir = Path(args.source)
    if not out_dir.is_dir():
        print(f"generated directory not found: {out_dir}", file=sys.stderr)
        return 2

    results = []
    results.extend(checks.check_generated(out_dir))
    results.extend(checks.check_fresh(out_dir, source_dir))
    results.extend(checks.check_contrast())

    repo = Path(args.repo) if args.repo else find_repo(out_dir)
    if repo is not None and not args.skip_project:
        results.extend(checks.check_fidelity(out_dir, repo))
        results.extend(checks.check_project(repo, out_dir))

    failures = [result for result in results if not result.ok]
    if args.json:
        print(json.dumps({
            "passed": len(results) - len(failures),
            "failed": len(failures),
            "checks": [{"name": r.name, "ok": r.ok, "detail": r.detail} for r in results],
        }, indent=2))
        return 1 if failures else 0

    if not args.quiet:
        for result in results:
            mark = "PASS" if result.ok else "FAIL"
            print(f"{mark}  {result.name}" + (f" — {result.detail}" if result.detail else ""))
    print(f"{len(results) - len(failures)} passed, {len(failures)} failed, {len(results)} checks")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
