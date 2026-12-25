"""Element database, atomic weights and periodic-table helpers.

Pure standard-library module for the Python service, MCP server and tests.
The data is loaded from ``app/data/elements.json`` so that Python and the
browser ES module in ``app/js/core/elements.js`` share one source of truth.

Atomic weights are the CIAAW abridged standard atomic weights (2024 table,
based on the IUPAC "Atomic Weights 2021" report, with the 2024 revisions for
gadolinium, lutetium and zirconium). Elements without a standard atomic
weight return the conventional bracketed mass number. Other properties come
from the PubChem periodic-table compilation of CRC/NIST values; see
``META`` and ``THIRD_PARTY_NOTICES.md`` for the full source notes.

Typical use::

    from equation_editor.elements import atomic_weight, get_element
    atomic_weight('H')              # 1.008
    atomic_weight('Na')             # 22.99
    get_element(26)['symbol']       # 'Fe'
"""
from __future__ import annotations

import json
import math
import os
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Union

try:  # package import, or standalone import with equation_editor/ on sys.path
    from .resources import resource_candidates
except ImportError:  # pragma: no cover - source-tree script import
    from resources import resource_candidates

__all__ = [
    "DATA_META", "META", "DATA_VERSION", "ELEMENTS", "POLYATOMIC_IONS",
    "ELEMENTS_BY_Z", "ELEMENTS_BY_SYMBOL", "ELEMENTS_BY_NAME",
    "ELEMENT_SYMBOLS", "ELEMENT_NAMES", "ATOMIC_NUMBER", "ATOMIC_WEIGHTS",
    "load_elements", "get_element", "require_element", "by_atomic_number",
    "by_symbol", "by_name", "atomic_number", "element_name", "is_element",
    "atomic_weight", "atomic_weight_info", "sum_atomic_weights",
    "elements_in_group", "elements_in_period", "elements_in_block",
    "elements_in_series", "elements_by_category", "search_elements",
    "periodic_table_layout", "common_oxidation_states", "common_ions",
    "polyatomic_ion", "find_polyatomic_ions", "validate_elements",
    "electron_configuration_for_z", "valence_electrons",
]


def _data_candidates() -> List[Path]:
    here = Path(__file__).resolve().parent
    candidates = []
    override = os.environ.get("FORMULARLY_ELEMENTS_JSON")
    if override:
        candidates.append(Path(override))
    candidates.append(here.parent / "app" / "data" / "elements.json")
    candidates.append(here / "data" / "elements.json")
    candidates.extend(resource_candidates("app/data/elements.json", "data/elements.json"))
    return candidates


def load_elements(path: Optional[Union[str, Path]] = None) -> Dict[str, Any]:
    """Load the element JSON document and check its basic structure."""
    if path is not None:
        candidates = [Path(path)]
    else:
        candidates = _data_candidates()
    last_error: Optional[Exception] = None
    for candidate in candidates:
        try:
            with candidate.open("r", encoding="utf-8") as fh:
                data = json.load(fh)
            break
        except FileNotFoundError as exc:
            last_error = exc
    else:
        raise FileNotFoundError(
            "elements.json not found; looked in: " + ", ".join(str(c) for c in candidates)
        ) from last_error
    if not isinstance(data, dict) or not isinstance(data.get("elements"), list):
        raise ValueError("elements.json: missing 'elements' list")
    if len(data["elements"]) != 118:
        raise ValueError(f"elements.json: expected 118 elements, got {len(data['elements'])}")
    return data


_DATA = load_elements()
META: Dict[str, Any] = _DATA["meta"]
DATA_META = META
DATA_VERSION: str = META["version"]
ELEMENTS: List[Dict[str, Any]] = _DATA["elements"]
POLYATOMIC_IONS: List[Dict[str, Any]] = _DATA.get("polyatomicIons", [])

ELEMENTS_BY_Z: Dict[int, Dict[str, Any]] = {e["atomicNumber"]: e for e in ELEMENTS}
ELEMENTS_BY_SYMBOL: Dict[str, Dict[str, Any]] = {e["symbol"]: e for e in ELEMENTS}
ELEMENTS_BY_NAME: Dict[str, Dict[str, Any]] = {}
for _e in ELEMENTS:
    ELEMENTS_BY_NAME[_e["name"].lower()] = _e
    if _e.get("nameIUPAC"):
        ELEMENTS_BY_NAME[_e["nameIUPAC"].lower()] = _e
    for _alias in _e.get("aliases", []):
        ELEMENTS_BY_NAME[_alias.lower()] = _e

ELEMENT_SYMBOLS: List[str] = [e["symbol"] for e in ELEMENTS]
ELEMENT_NAMES: Dict[str, str] = {e["symbol"]: e["name"] for e in ELEMENTS}
ATOMIC_NUMBER: Dict[str, int] = {e["symbol"]: e["atomicNumber"] for e in ELEMENTS}
ATOMIC_WEIGHTS: Dict[str, float] = {e["symbol"]: e["atomicWeight"] for e in ELEMENTS}

_SUB_SUP_TO_ASCII = {
    "\u2080": "0", "\u2081": "1", "\u2082": "2", "\u2083": "3", "\u2084": "4",
    "\u2085": "5", "\u2086": "6", "\u2087": "7", "\u2088": "8", "\u2089": "9",
    "\u2070": "0", "\u00b9": "1", "\u00b2": "2", "\u00b3": "3", "\u2074": "4",
    "\u2075": "5", "\u2076": "6", "\u2077": "7", "\u2078": "8", "\u2079": "9",
    "\u207a": "+", "\u207b": "-", "^": "", "{": "", "}": "", " ": "",
}


def _ion_key(text: Any) -> str:
    return "".join(_SUB_SUP_TO_ASCII.get(ch, ch) for ch in str(text or "").strip()).lower()


_POLY_BY_KEY: Dict[str, Dict[str, Any]] = {}
for _p in POLYATOMIC_IONS:
    for _key in [_p["formula"], _p["display"], _p["name"], *_p.get("aliases", [])]:
        _k = _ion_key(_key)
        if _k and _k not in _POLY_BY_KEY:
            _POLY_BY_KEY[_k] = _p


def get_element(key: Union[int, str]) -> Optional[Dict[str, Any]]:
    """Look up an element by atomic number, symbol, name or alias.

    Case-insensitive for symbols and names; numeric strings are treated as Z.
    Returns ``None`` when nothing matches.
    """
    if isinstance(key, bool):
        return None
    if isinstance(key, int):
        return ELEMENTS_BY_Z.get(key)
    text = str(key if key is not None else "").strip()
    if not text:
        return None
    if text.isdigit():
        return ELEMENTS_BY_Z.get(int(text))
    el = ELEMENTS_BY_SYMBOL.get(text)
    if el is not None:
        return el
    el = ELEMENTS_BY_SYMBOL.get(text[0].upper() + text[1:].lower())
    if el is not None:
        return el
    return ELEMENTS_BY_NAME.get(text.lower())


def require_element(key: Union[int, str]) -> Dict[str, Any]:
    """Like :func:`get_element`, but raises ``KeyError`` for unknown input."""
    el = get_element(key)
    if el is None:
        raise KeyError(f"Unknown element: {key!r}")
    return el


def by_atomic_number(z: int) -> Optional[Dict[str, Any]]:
    """Look up by atomic number (1..118); ``None`` outside the range."""
    if isinstance(z, bool) or not isinstance(z, int):
        return None
    return ELEMENTS_BY_Z.get(z)


def by_symbol(symbol: str) -> Optional[Dict[str, Any]]:
    """Look up by element symbol, e.g. ``Fe``; ``None`` when unknown."""
    text = str(symbol or "").strip()
    if not text:
        return None
    el = ELEMENTS_BY_SYMBOL.get(text)
    if el is not None:
        return el
    return ELEMENTS_BY_SYMBOL.get(text[0].upper() + text[1:].lower())


def by_name(name: str) -> Optional[Dict[str, Any]]:
    """Look up by English name or alias, e.g. ``iron``, ``aluminium``."""
    return ELEMENTS_BY_NAME.get(str(name or "").strip().lower())


def atomic_number(symbol: Union[int, str]) -> int:
    """Atomic number for a symbol or name, or 0 for unknown input."""
    el = by_symbol(symbol) if isinstance(symbol, str) else None
    if el is None:
        el = get_element(symbol)
    return el["atomicNumber"] if el else 0


def element_name(symbol: Union[int, str]) -> str:
    """Element name for a symbol or atomic number, falling back to the input."""
    el = by_symbol(symbol) if isinstance(symbol, str) else None
    if el is None:
        el = get_element(symbol)
    return el["name"] if el else str(symbol if symbol is not None else "")


def is_element(symbol: Any) -> bool:
    """True when ``symbol`` is exactly a known element symbol (case-sensitive)."""
    return isinstance(symbol, str) and symbol in ELEMENTS_BY_SYMBOL


def atomic_weight(key: Union[int, str]) -> float:
    """Atomic weight in g/mol (numerically equal to u).

    Radioactive elements without a standard atomic weight return their
    bracketed mass number. Raises ``KeyError`` for unknown elements.
    """
    return float(require_element(key)["atomicWeight"])


def atomic_weight_info(key: Union[int, str]) -> Dict[str, Any]:
    """Atomic-weight details for display and provenance."""
    el = require_element(key)
    return {
        "value": el["atomicWeight"],
        "uncertainty": el["atomicWeightUncertainty"],
        "kind": el["atomicWeightKind"],
        "display": el["atomicWeightDisplay"],
        "standard": el["standardAtomicWeight"],
    }


def sum_atomic_weights(counts: Mapping[str, Union[int, float]]) -> float:
    """Sum atomic weights for a composition map, e.g. ``{'H': 2, 'O': 1}``."""
    if not isinstance(counts, Mapping):
        raise TypeError("counts must be a mapping")
    total = 0.0
    for symbol, count in counts.items():
        weight = atomic_weight(symbol)
        if isinstance(count, bool) or not isinstance(count, (int, float)) or not math.isfinite(count) or count < 0:
            raise ValueError(f"Invalid count for {symbol}: {count!r}")
        total += weight * float(count)
    return total


def elements_in_group(group: int) -> List[Dict[str, Any]]:
    """Elements in an IUPAC group (1..18). f-block elements have group None."""
    if isinstance(group, bool) or not isinstance(group, int) or not 1 <= group <= 18:
        raise ValueError(f"Group must be an integer 1..18, got {group!r}")
    return [e for e in ELEMENTS if e["group"] == group]


def elements_in_period(period: int) -> List[Dict[str, Any]]:
    """Elements in a period (1..7)."""
    if isinstance(period, bool) or not isinstance(period, int) or not 1 <= period <= 7:
        raise ValueError(f"Period must be an integer 1..7, got {period!r}")
    return [e for e in ELEMENTS if e["period"] == period]


def elements_in_block(block: str) -> List[Dict[str, Any]]:
    """Elements in a block (``s``, ``p``, ``d`` or ``f``)."""
    b = str(block or "").lower()
    if b not in ("s", "p", "d", "f"):
        raise ValueError(f"Block must be one of s, p, d, f, got {block!r}")
    return [e for e in ELEMENTS if e["block"] == b]


def elements_in_series(series: str) -> List[Dict[str, Any]]:
    """Lanthanide or actinide series; empty for other names."""
    s = str(series or "").strip().lower()
    return [e for e in ELEMENTS if e.get("series") == s]


def elements_by_category(category: str) -> List[Dict[str, Any]]:
    """Elements with a given category, e.g. ``transition metal`` or ``halogen``."""
    c = str(category or "").strip().lower()
    return [e for e in ELEMENTS if e["category"] == c]


def search_elements(query: str, limit: Optional[int] = None) -> List[Dict[str, Any]]:
    """Ranked element search on symbol, name, IUPAC alias and atomic number.

    Exact matches come first, then symbol/name prefix matches, then substring
    matches. Results are ordered by atomic number within each tier.
    """
    text = str(query if query is not None else "").strip()
    if not text:
        return []
    lower = text.lower()
    seen = set()
    out: List[Dict[str, Any]] = []

    def push(el: Optional[Dict[str, Any]]) -> None:
        if el is not None and el["atomicNumber"] not in seen:
            seen.add(el["atomicNumber"])
            out.append(el)

    if text.isdigit():
        z = int(text)
        if 1 <= z <= 118:
            push(ELEMENTS_BY_Z.get(z))
    exact = by_symbol(text) or by_name(text)
    push(exact)
    for e in ELEMENTS:
        if e["symbol"].lower().startswith(lower):
            push(e)
    for e in ELEMENTS:
        names = [e["name"], e.get("nameIUPAC"), *e.get("aliases", [])]
        if any(n and n.lower().startswith(lower) for n in names):
            push(e)
    for e in ELEMENTS:
        names = [e["name"], e.get("nameIUPAC"), *e.get("aliases", [])]
        if any(n and lower in n.lower() for n in names):
            push(e)
    if limit is not None:
        return out[:limit] if limit > 0 else []
    return out


def periodic_table_layout() -> List[Dict[str, Any]]:
    """Standard 18-column periodic-table coordinates.

    Main table occupies rows 1..7 and columns 1..18 (H at (1,1), He at
    (18,1)). The f-block is laid out on rows 9 and 10 starting at column 3:
    La..Lu on row 9 and Ac..Lr on row 10 (columns 3..17). Row 8 is empty.
    """
    out: List[Dict[str, Any]] = []
    for e in ELEMENTS:
        if e.get("series") == "lanthanide":
            row, column = 9, 3 + (e["atomicNumber"] - 57)
        elif e.get("series") == "actinide":
            row, column = 10, 3 + (e["atomicNumber"] - 89)
        else:
            row, column = e["period"], e["group"]
        out.append({
            "atomicNumber": e["atomicNumber"],
            "symbol": e["symbol"],
            "column": column,
            "row": row,
            "block": e["block"],
            "series": e.get("series"),
        })
    return out


def electron_configuration_for_z(z: int) -> str:
    """Full ground-state electron configuration for Z, or ``""`` outside 1..118."""
    el = by_atomic_number(z)
    return el["electronConfigurationFull"] if el else ""


def valence_electrons(symbol: Union[int, str]) -> int:
    """Main-group valence electron count; 2 for d/f block; 0 when unknown."""
    el = get_element(symbol)
    if el is None:
        return 0
    if el["block"] == "s":
        return 2 if el["atomicNumber"] == 2 else int(el["group"])
    if el["block"] == "p":
        return int(el["group"]) - 10
    return 2


def common_oxidation_states(key: Union[int, str]) -> List[int]:
    """Common oxidation states for an element as a fresh list of integers."""
    return list(require_element(key)["oxidationStates"])


def common_ions(key: Union[int, str]) -> List[Dict[str, Any]]:
    """Common monatomic ions for an element as fresh dicts."""
    return [dict(ion) for ion in require_element(key)["commonIons"]]


def polyatomic_ion(query: str) -> Optional[Dict[str, Any]]:
    """Look up a polyatomic ion by formula, Unicode display, name or alias."""
    return _POLY_BY_KEY.get(_ion_key(query))


def find_polyatomic_ions(query: str) -> List[Dict[str, Any]]:
    """Search polyatomic ions by name, alias, formula or body."""
    text = str(query if query is not None else "").strip().lower()
    if not text:
        return []
    out = []
    for p in POLYATOMIC_IONS:
        hay = [p["formula"], p.get("body", ""), p["name"], p["display"], *p.get("aliases", [])]
        if any(text in str(s).lower() for s in hay):
            out.append(p)
    return out


# --- validation ------------------------------------------------------------
_CORES = {
    "He": ["1s2"],
    "Ne": ["1s2", "2s2", "2p6"],
    "Ar": ["1s2", "2s2", "2p6", "3s2", "3p6"],
    "Kr": ["1s2", "2s2", "2p6", "3s2", "3p6", "3d10", "4s2", "4p6"],
    "Xe": ["1s2", "2s2", "2p6", "3s2", "3p6", "3d10", "4s2", "4p6", "4d10", "5s2", "5p6"],
    "Rn": ["1s2", "2s2", "2p6", "3s2", "3p6", "3d10", "4s2", "4p6", "4d10", "5s2", "5p6", "4f14", "5d10", "6s2", "6p6"],
}


def _count_config_electrons(config: str) -> int:
    import re
    text = str(config or "").strip()
    total = 0
    m = re.match(r"^\[(He|Ne|Ar|Kr|Xe|Rn)\]\s*", text)
    if m:
        for part in _CORES[m.group(1)]:
            total += int(re.search(r"\d+$", part).group(0))
        text = text[m.end():]
    for n, letter, count in re.findall(r"(\d)([spdf])(\d+)", text):
        total += int(count)
    return total


def validate_elements() -> Dict[str, Any]:
    """Self-check the embedded database. Returns ``{'ok': bool, 'errors': [...]}``."""
    errors: List[str] = []
    if len(ELEMENTS) != 118:
        errors.append(f"expected 118 elements, got {len(ELEMENTS)}")
    symbols = set()
    names = set()
    for i, e in enumerate(ELEMENTS):
        z = i + 1
        if e.get("atomicNumber") != z:
            errors.append(f"element {i}: atomicNumber {e.get('atomicNumber')} != {z}")
        sym = e.get("symbol", "")
        if not (isinstance(sym, str) and 1 <= len(sym) <= 2 and sym[0].isupper() and (len(sym) == 1 or sym[1].islower())):
            errors.append(f"Z={z}: bad symbol {sym!r}")
        if sym in symbols:
            errors.append(f"duplicate symbol {sym}")
        symbols.add(sym)
        name = e.get("name")
        if name in names:
            errors.append(f"duplicate name {name}")
        names.add(name)
        w = e.get("atomicWeight")
        if not (isinstance(w, (int, float)) and 0 < w < 400):
            errors.append(f"Z={z}: bad atomicWeight {w!r}")
        if not (isinstance(e.get("period"), int) and 1 <= e["period"] <= 7):
            errors.append(f"Z={z}: bad period {e.get('period')!r}")
        if e.get("block") not in ("s", "p", "d", "f"):
            errors.append(f"Z={z}: bad block {e.get('block')!r}")
        g = e.get("group")
        if g is not None and not (isinstance(g, int) and 1 <= g <= 18):
            errors.append(f"Z={z}: bad group {g!r}")
        if e.get("block") == "f" and g is not None:
            errors.append(f"Z={z}: f-block element must have null group")
        if e.get("stateAtSTP") not in ("gas", "liquid", "solid", "unknown"):
            errors.append(f"Z={z}: bad state {e.get('stateAtSTP')!r}")
        ox = e.get("oxidationStates")
        if not isinstance(ox, list) or any(not isinstance(v, int) or isinstance(v, bool) for v in ox):
            errors.append(f"Z={z}: bad oxidationStates")
        elif any(ox[k - 1] >= ox[k] for k in range(1, len(ox))):
            errors.append(f"Z={z}: oxidationStates not strictly increasing")
        if _count_config_electrons(e.get("electronConfigurationFull", "")) != z:
            errors.append(f"Z={z}: electronConfigurationFull electron count mismatch")
        if e.get("electronConfiguration") is not None and _count_config_electrons(e["electronConfiguration"]) != z:
            errors.append(f"Z={z}: electronConfiguration electron count mismatch")
        for ion in e.get("commonIons", []):
            if not ion.get("formula") or not isinstance(ion.get("charge"), int) or ion.get("charge") == 0:
                errors.append(f"Z={z}: bad common ion {ion!r}")
            elif not ion["formula"].startswith(sym):
                errors.append(f"Z={z}: ion {ion['formula']} does not start with {sym}")
        for field in ("electronegativity", "meltingPointK", "boilingPointK", "densityGcm3"):
            v = e.get(field)
            if v is not None and not (isinstance(v, (int, float)) and not isinstance(v, bool) and v == v):
                errors.append(f"Z={z}: bad {field} {v!r}")
    poly_formulas = set()
    for p in POLYATOMIC_IONS:
        f = p.get("formula")
        if f in poly_formulas:
            errors.append(f"duplicate polyatomic ion {f}")
        poly_formulas.add(f)
        if not isinstance(p.get("charge"), int) or p.get("charge") == 0:
            errors.append(f"bad charge for {f}")
        comp = p.get("composition") or {}
        if not comp or sum(comp.values()) <= 0:
            errors.append(f"empty composition for {f}")
        for sym in comp:
            if sym not in symbols:
                errors.append(f"unknown element {sym} in {f}")
    return {"ok": not errors, "errors": errors}
