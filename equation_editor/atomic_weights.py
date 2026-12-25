"""Single source of CIAAW atomic weights for the Python chemistry modules.

The canonical table is ``data/atomic_weights.json``. It records the CIAAW
standard atomic weights (2021 report with the 2024 revisions for Gd, Lu and
Zr), the abridged 2024 values used for molar-mass arithmetic, the interval
and uncertainty metadata, and the mass numbers used for elements without a
standard atomic weight.

Every other representation - the compact JSON views in ``data/``, the element
database weight fields and the browser data modules - is generated from that
file by ``scripts/build_atomic_weight_views.py``. The Python modules import
the tables below instead of embedding their own copies, so a weight is edited
in one place and every runtime agrees.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Union

__all__ = [
    "CANONICAL_DATA",
    "DATA_PATH",
    "load_atomic_weights",
    "compact_elements",
    "ELEMENT_ROWS",
    "ELEMENTS",
    "ATOMIC_WEIGHT_STRINGS",
    "ATOMIC_WEIGHTS",
    "ELEMENT_NAMES",
    "ATOMIC_NUMBERS",
    "RADIOACTIVE_ELEMENTS",
    "ATOMIC_WEIGHT_SOURCE",
    "DATA_SOURCE",
]

try:  # package import, or standalone import with equation_editor/ on sys.path
    from .resources import resource_root
except ImportError:  # pragma: no cover - source-tree script import
    def resource_root() -> Path:
        return Path(__file__).resolve().parent.parent

ROOT = resource_root()
DATA_PATH = ROOT / "data" / "atomic_weights.json"


def load_atomic_weights(path: Optional[Union[str, Path]] = None) -> Dict[str, Any]:
    """Load and validate the canonical atomic-weight table."""
    source = Path(path) if path is not None else DATA_PATH
    with source.open("r", encoding="utf-8") as fh:
        data = json.load(fh)
    elements = data.get("elements")
    if not isinstance(elements, list) or len(elements) != 118:
        raise ValueError(f"{source}: expected 118 elements")
    if [e.get("Z") for e in elements] != list(range(1, 119)):
        raise ValueError(f"{source}: elements must be ordered by atomic number 1..118")
    if len({e.get("symbol") for e in elements}) != 118:
        raise ValueError(f"{source}: element symbols must be unique")
    return data


def compact_elements(data: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Project the canonical table onto the compact view used by data files.

    Each record is ``{z, symbol, name, weight, standard[, note]}``: the weight
    stays an exact decimal string and ``standard`` is False when the value is
    an isotope mass number rather than a standard atomic weight.
    """
    rows: List[Dict[str, Any]] = []
    for element in data["elements"]:
        row: Dict[str, Any] = {
            "z": element["Z"],
            "symbol": element["symbol"],
            "name": element["name"],
            "weight": element["weight"],
            "standard": not element["radioactive"],
        }
        if element.get("note"):
            row["note"] = element["note"]
        rows.append(row)
    return rows


CANONICAL_DATA = load_atomic_weights()
ELEMENTS: List[Dict[str, Any]] = compact_elements(CANONICAL_DATA)
ATOMIC_WEIGHT_STRINGS: Dict[str, str] = {
    element["symbol"]: element["weight"] for element in CANONICAL_DATA["elements"]
}
ATOMIC_WEIGHTS: Dict[str, float] = {
    symbol: float(weight) for symbol, weight in ATOMIC_WEIGHT_STRINGS.items()
}
ELEMENT_NAMES: Dict[str, str] = {
    element["symbol"]: element["name"] for element in CANONICAL_DATA["elements"]
}
ATOMIC_NUMBERS: Dict[str, int] = {
    element["symbol"]: element["Z"] for element in CANONICAL_DATA["elements"]
}
RADIOACTIVE_ELEMENTS: List[str] = [
    element["symbol"] for element in CANONICAL_DATA["elements"] if element["radioactive"]
]
ELEMENT_ROWS: List[Dict[str, Any]] = [
    {
        "z": element["Z"],
        "symbol": element["symbol"],
        "name": element["name"],
        "weight": float(element["weight"]),
        "standard_atomic_weight": not element["radioactive"],
    }
    for element in CANONICAL_DATA["elements"]
]

ATOMIC_WEIGHT_SOURCE: Dict[str, Any] = {
    "title": "Abridged Standard Atomic Weights 2024 (IUPAC CIAAW)",
    "source": CANONICAL_DATA["source"]["abridgedUrl"],
    "radioactive_source": CANONICAL_DATA["source"]["radioactiveUrl"],
    "year": 2024,
    "accessed": CANONICAL_DATA["accessed"],
    "licence": (
        "IUPAC/CIAAW scientific data are freely available for scientific and "
        "educational use; factual values are not subject to copyright. "
        "Attribution to IUPAC CIAAW is requested."
    ),
}

DATA_SOURCE: Dict[str, Any] = {
    "name": "CIAAW Abridged Standard Atomic Weights 2024",
    "basis": "IUPAC Atomic Weights 2021 report, with 2024 revisions for Gd, Lu and Zr",
    "url": CANONICAL_DATA["source"]["abridgedUrl"],
    "radioactive_url": CANONICAL_DATA["source"]["radioactiveUrl"],
    "retrieved": CANONICAL_DATA["accessed"],
    "units": "g/mol",
    "license": "IUPAC/CIAAW recommended scientific reference values; redistribution permitted with attribution to IUPAC/CIAAW.",
    "note": "Conventional abridged values for normal terrestrial materials. Radioactive elements without a standard atomic weight carry a representative mass number of their longest-lived isotope and are flagged radioactive. Hydrogen is quoted as 1.008.",
}
