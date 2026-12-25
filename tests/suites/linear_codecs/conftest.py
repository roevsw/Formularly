import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
for entry in (REPO_ROOT, REPO_ROOT / "equation_editor" / "eqbridge"):
    if str(entry) not in sys.path:
        sys.path.insert(0, str(entry))
