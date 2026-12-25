import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[3]
PACKAGE_DIR = REPO
for p in (str(HERE), str(PACKAGE_DIR), str(REPO)):
    if p not in sys.path:
        sys.path.insert(0, p)
