"""Periodic-table data access for the Python service layer.

The module reads ``app/data/periodic-table-elements.json``, one of the views
generated from the canonical ``app/data/elements.json`` database by
``scripts/build_periodic_table_data.py``.  The browser components read the same
generated records, so lookup, search, filtering, formatting and grid geometry
agree between the Python and JavaScript layers.

Data sources
------------
Atomic weights: IUPAC/CIAAW Standard Atomic Weights 2024 (abridged; based on
Atomic Weights 2021 with the 2024 revisions for Gd, Lu and Zr).
Electronegativity: Pauling scale (CRC Handbook / IUPAC periodic table).
Electron configurations: NIST Atomic Spectra Database and published
predictions.  Oxidation states: common values from IUPAC and CRC references.

All data was compiled from public reference tables and is distributed under
the project's MIT licence.
"""

from __future__ import annotations

import json
import sys
import unicodedata
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

try:  # package import, or standalone import with equation_editor/ on sys.path
    from .resources import resource_root
except ImportError:  # pragma: no cover - source-tree script import
    from resources import resource_root

ROOT = resource_root()
DATA_PATH = ROOT / "app" / "data" / "periodic-table-elements.json"

GRID_COLUMNS = 18
MAIN_ROWS = 7
LANTHANIDE_ROW = 7
ACTINIDE_ROW = 8
TOTAL_ROWS = 9
F_BLOCK_START_COLUMN = 2

CATEGORIES: tuple[dict[str, str], ...] = (
    {"id": "alkali-metal", "label": "Alkali metals"},
    {"id": "alkaline-earth-metal", "label": "Alkaline earth metals"},
    {"id": "transition-metal", "label": "Transition metals"},
    {"id": "post-transition-metal", "label": "Post-transition metals"},
    {"id": "metalloid", "label": "Metalloids"},
    {"id": "reactive-nonmetal", "label": "Reactive nonmetals"},
    {"id": "halogen", "label": "Halogens"},
    {"id": "noble-gas", "label": "Noble gases"},
    {"id": "lanthanide", "label": "Lanthanides"},
    {"id": "actinide", "label": "Actinides"},
)
CATEGORY_IDS: tuple[str, ...] = tuple(category["id"] for category in CATEGORIES)
CATEGORY_LABELS: dict[str, str] = {category["id"]: category["label"] for category in CATEGORIES}
CATEGORY_ORDER: dict[str, int] = {category_id: index for index, category_id in enumerate(CATEGORY_IDS)}

PLACEHOLDERS: tuple[dict[str, Any], ...] = (
    {"row": 5, "col": 2, "label": "57–71", "area_label": "Lanthanides, atomic numbers 57 to 71"},
    {"row": 6, "col": 2, "label": "89–103", "area_label": "Actinides, atomic numbers 89 to 103"},
)

SUPERSCRIPT_DIGITS = {"0": "⁰", "1": "¹", "2": "²", "3": "³", "4": "⁴", "5": "⁵", "6": "⁶", "7": "⁷", "8": "⁸", "9": "⁹"}

_CATEGORY_SYNONYMS = {
    "alkali": "alkali-metal",
    "alkali-metal": "alkali-metal",
    "alkaline-earth": "alkaline-earth-metal",
    "alkaline-earth-metal": "alkaline-earth-metal",
    "alkaline-earth-metals": "alkaline-earth-metal",
    "transition": "transition-metal",
    "transition-metal": "transition-metal",
    "transition-metals": "transition-metal",
    "post-transition": "post-transition-metal",
    "post-transition-metal": "post-transition-metal",
    "post-transition-metals": "post-transition-metal",
    "poor-metal": "post-transition-metal",
    "metalloid": "metalloid",
    "metalloids": "metalloid",
    "semimetal": "metalloid",
    "nonmetal": "reactive-nonmetal",
    "nonmetals": "reactive-nonmetal",
    "reactive-nonmetal": "reactive-nonmetal",
    "reactive-nonmetals": "reactive-nonmetal",
    "other-nonmetal": "reactive-nonmetal",
    "diatomic-nonmetal": "reactive-nonmetal",
    "polyatomic-nonmetal": "reactive-nonmetal",
    "unknown-chemical-properties": "unknown",
    "halogen": "halogen",
    "halogens": "halogen",
    "noble-gas": "noble-gas",
    "noble-gases": "noble-gas",
    "noble": "noble-gas",
    "lanthanide": "lanthanide",
    "lanthanides": "lanthanide",
    "lanthanoid": "lanthanide",
    "lanthanoids": "lanthanide",
    "actinide": "actinide",
    "actinides": "actinide",
    "actinoid": "actinide",
    "actinoids": "actinide",
    "unknown": "unknown",
}


# ---------------------------------------------------------------------------
# Loading and normalisation
# ---------------------------------------------------------------------------

def _read_dataset(path: Path | None = None) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    source = Path(path) if path is not None else DATA_PATH
    with source.open("r", encoding="utf-8") as handle:
        payload = json.load(handle)
    if isinstance(payload, list):
        return payload, {}
    return list(payload.get("elements", [])), dict(payload.get("meta", {}))


def _raw_z(record: Mapping[str, Any]) -> Optional[int]:
    for key in ("z", "Z", "atomicNumber", "atomic_number", "number"):
        value = record.get(key)
        if value is not None:
            try:
                return int(value)
            except (TypeError, ValueError):
                return None
    return None


_RAW_ELEMENTS, META = _read_dataset()
_RAW_BY_Z = {z: record for record in _RAW_ELEMENTS if (z := _raw_z(record)) is not None}
_RAW_BY_SYMBOL = {str(record["symbol"]).lower(): record for record in _RAW_ELEMENTS if record.get("symbol")}


def _pick(source: Mapping[str, Any] | None, keys: Sequence[str]) -> Any:
    if not isinstance(source, Mapping):
        return None
    for key in keys:
        value = source.get(key)
        if value is not None:
            return value
    return None


def _to_integer(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, str) and value.strip().isdigit():
        return int(value.strip())
    return None


def _to_number_or_none(value: Any) -> float | None:
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    try:
        text = str(value).strip().replace("−", "-").replace("–", "-").replace("—", "-")
        number = float(text)
    except ValueError:
        return None
    return number if number == number and abs(number) != float("inf") else None


def normalize_category(value: Any) -> str:
    """Map a category name or identifier to a canonical category id."""
    if value is None:
        return "unknown"
    key = str(value).lower().strip().replace(" ", "-").replace("_", "-")
    key = "".join(character for character in key if character.isalpha() or character == "-")
    if key in _CATEGORY_SYNONYMS:
        return _CATEGORY_SYNONYMS[key]
    return key if key in CATEGORY_LABELS else "unknown"


def category_label(category: Any) -> str:
    """Human-readable label for a category id."""
    identifier = normalize_category(category)
    if identifier in CATEGORY_LABELS:
        return CATEGORY_LABELS[identifier]
    if identifier == "unknown":
        return "Unknown"
    return " ".join(part.capitalize() for part in identifier.split("-"))


def normalize_search_text(value: Any) -> str:
    """Lower-case, accent-stripped search text."""
    text = unicodedata.normalize("NFKD", str(value if value is not None else ""))
    text = "".join(character for character in text if not unicodedata.combining(character))
    text = text.replace("−", "-").replace("–", "-").replace("—", "-")
    return text.lower().strip()


def _normalize_state(value: Any) -> str:
    if value is None:
        return "unknown"
    key = str(value).lower().strip()
    if key in ("s", "solid"):
        return "solid"
    if key in ("l", "liquid"):
        return "liquid"
    if key in ("g", "gas"):
        return "gas"
    if key in ("aq", "aqueous"):
        return "aqueous"
    return "unknown"


def _parse_weight(raw_value: Any, base: Mapping[str, Any] | None) -> dict[str, Any]:
    base = base or {}
    if raw_value is None or raw_value == "":
        result = {
            "atomicWeight": base.get("atomicWeight"),
            "atomicWeightText": base.get("atomicWeightText", ""),
            "atomicWeightKind": base.get("atomicWeightKind", "standard"),
        }
        if "atomicWeightInterval" in base:
            result["atomicWeightInterval"] = list(base["atomicWeightInterval"])
        return result
    if isinstance(raw_value, str):
        trimmed = raw_value.strip()
        if trimmed.startswith("[") or trimmed.endswith("]"):
            text = trimmed.replace("[", "").replace("]", "").strip()
            return {
                "atomicWeight": float(text) if text else None,
                "atomicWeightText": text,
                "atomicWeightKind": "mass-number",
            }
        numeric = _to_number_or_none(trimmed)
        if numeric is not None:
            return {
                "atomicWeight": numeric,
                "atomicWeightText": trimmed,
                "atomicWeightKind": base.get("atomicWeightKind", "standard"),
                **({"atomicWeightInterval": list(base["atomicWeightInterval"])} if "atomicWeightInterval" in base else {}),
            }
    numeric = _to_number_or_none(raw_value)
    if numeric is None:
        return _parse_weight(None, base)
    return {
        "atomicWeight": numeric,
        "atomicWeightText": str(raw_value).strip(),
        "atomicWeightKind": base.get("atomicWeightKind", "standard"),
        **({"atomicWeightInterval": list(base["atomicWeightInterval"])} if "atomicWeightInterval" in base else {}),
    }


def _parse_oxidation_states(raw_value: Any, base: Mapping[str, Any] | None) -> list[int]:
    if raw_value is None:
        return list((base or {}).get("oxidationStates", []))
    if isinstance(raw_value, (list, tuple)):
        values = [_to_number_or_none(item) for item in raw_value]
        return [int(value) if value is not None and value.is_integer() else value for value in values if value is not None]
    if isinstance(raw_value, str):
        values = []
        for part in raw_value.replace(";", ",").replace("/", ",").split(","):
            number = _to_number_or_none(part)
            if number is not None:
                values.append(int(number) if number.is_integer() else number)
        return values
    return []


def _parse_aliases(raw_value: Any, base: Mapping[str, Any] | None) -> list[str]:
    if raw_value is None:
        return list((base or {}).get("aliases", []))
    values = raw_value if isinstance(raw_value, (list, tuple)) else [raw_value]
    return [str(alias).strip() for alias in values if str(alias).strip()]


def normalize_element(raw: Mapping[str, Any]) -> dict[str, Any]:
    """Coerce one element record into the canonical shape.

    Accepted aliases match the JavaScript adapter: atomicNumber/Z,
    atomic_weight/atomicMass, electron_configuration, oxidation_states,
    phase/stateAtSTP and electronegativityPauling.  Missing properties are
    filled from the built-in table by atomic number.
    """
    if not isinstance(raw, Mapping):
        raise TypeError("Element record must be a mapping")
    z = _to_integer(_pick(raw, ("z", "Z", "atomicNumber", "atomic_number", "number")))
    symbol = _pick(raw, ("symbol", "Symbol", "code"))
    if isinstance(symbol, str):
        symbol = symbol.strip()
    if z is None and isinstance(symbol, str):
        found = _RAW_BY_SYMBOL.get(symbol.lower())
        if found:
            z = _raw_z(found)
    if not symbol and z is not None:
        found = _RAW_BY_Z.get(z)
        if found:
            symbol = found["symbol"]
    if z is None:
        raw_z = _pick(raw, ("z", "Z", "atomicNumber", "atomic_number", "number"))
        if raw_z is None:
            raise TypeError("Element record needs an atomic number or symbol")
        raise RangeError(f"Element atomic number must be an integer from 1 to 118 (got {raw_z!r})")
    if not (1 <= z <= 118):
        raise RangeError(f"Element atomic number must be an integer from 1 to 118 (got {z!r})")
    if not symbol:
        symbol = f"E{z}"
    base = _RAW_BY_Z.get(z, {})
    raw_weight_value = _pick(raw, ("atomicWeight", "atomic_weight", "atomicMass", "atomic_mass", "weight", "mass"))
    raw_weight_text = raw.get("atomicWeightText")
    if raw_weight_text not in (None, "") and (
        raw_weight_value is None
        or _to_number_or_none(str(raw_weight_value).replace("[", "").replace("]", "").strip()) == _to_number_or_none(raw_weight_text)
    ):
        weight = {
            "atomicWeight": _to_number_or_none(raw_weight_value) if _to_number_or_none(raw_weight_value) is not None else _to_number_or_none(raw_weight_text),
            "atomicWeightText": str(raw_weight_text),
            "atomicWeightKind": raw.get("atomicWeightKind") or base.get("atomicWeightKind", "standard"),
        }
        interval = raw.get("atomicWeightInterval") or base.get("atomicWeightInterval")
        if interval:
            weight["atomicWeightInterval"] = list(interval)
    else:
        weight = _parse_weight(raw_weight_value, base)
    raw_category = _pick(raw, ("category", "series", "classification", "chemicalSeries", "chemical_series", "groupClass"))
    category = normalize_category(raw_category) if raw_category is not None else normalize_category(base.get("category"))
    group_value = _pick(raw, ("group", "groupNumber", "group_number"))
    period_value = _pick(raw, ("period", "periodNumber", "period_number"))
    group = _to_integer(group_value) if group_value is not None else base.get("group")
    period = _to_integer(period_value) if period_value is not None else base.get("period")
    block_raw = _pick(raw, ("block", "orbitalBlock", "orbital_block"))
    block = str(block_raw).lower() if block_raw is not None else base.get("block", "")
    config = _pick(raw, ("electronConfiguration", "electron_configuration", "configuration", "electronicConfiguration", "electronic_configuration", "config"))
    electronegativity = _pick(raw, ("electronegativity", "electronegativityPauling", "electronegativity_pauling", "paulingElectronegativity", "en"))
    oxidation_raw = _pick(raw, ("oxidationStates", "oxidation_states", "commonOxidationStates", "common_oxidation_states", "oxStates"))
    state_raw = _pick(raw, ("state", "phase", "stateAtSTP", "state_at_stp", "standardState", "standard_state"))
    name_raw = _pick(raw, ("name", "elementName", "element_name", "englishName"))
    record: dict[str, Any] = {
        "z": z,
        "symbol": str(symbol),
        "name": str(name_raw) if name_raw is not None else str(base.get("name", symbol)),
        "atomicWeight": weight["atomicWeight"],
        "atomicWeightText": weight["atomicWeightText"],
        "atomicWeightKind": weight["atomicWeightKind"],
        "category": category,
        "group": group,
        "period": period,
        "block": block,
        "electronConfiguration": str(config) if config is not None else str(base.get("electronConfiguration", "")),
        "electronegativity": _to_number_or_none(electronegativity) if electronegativity is not None else base.get("electronegativity"),
        "oxidationStates": _parse_oxidation_states(oxidation_raw, base),
        "state": _normalize_state(state_raw) if state_raw is not None else _normalize_state(base.get("state")),
        "aliases": _parse_aliases(_pick(raw, ("aliases", "alias", "alternativeNames")), base),
    }
    if "atomicWeightInterval" in weight and weight["atomicWeightInterval"]:
        record["atomicWeightInterval"] = list(weight["atomicWeightInterval"])
    elif raw.get("atomicWeightInterval") is not None:
        interval = raw["atomicWeightInterval"]
        if isinstance(interval, (list, tuple)) and len(interval) == 2:
            record["atomicWeightInterval"] = [float(interval[0]), float(interval[1])]
    for key in ("density", "densityUnit", "meltingPoint", "boilingPoint", "temperatureUnit", "discovered", "discoverer", "namedBy", "description", "massNumber"):
        if key in raw:
            record[key] = raw[key]
    return record


class RangeError(ValueError):
    """Raised when an atomic number is outside 1..118."""


def normalize_elements(source: Any = None) -> list[dict[str, Any]]:
    """Normalize a dataset: list, ``{"elements": [...]}``, symbol map or None."""
    if source is None:
        source = _RAW_ELEMENTS
    if isinstance(source, Mapping):
        if isinstance(source.get("elements"), list):
            items: Iterable[Any] = source["elements"]
        elif isinstance(source.get("ELEMENTS"), list):
            items: Iterable[Any] = source["ELEMENTS"]
        else:
            items = []
            for key, value in source.items():
                if not isinstance(value, Mapping):
                    continue
                has_identity = any(name in value for name in ("symbol", "z", "Z", "atomicNumber", "atomic_number"))
                if not has_identity and str(key).isdigit():
                    value = {**value, "z": int(key)}
                elif not has_identity and len(key) <= 2 and key[:1].isupper():
                    value = {**value, "symbol": key}
                items.append(value)
    elif isinstance(source, (list, tuple)):
        items = source
    else:
        raise TypeError("Element data must be a list, a mapping with an elements list, or a mapping keyed by symbol")
    by_z: dict[int, dict[str, Any]] = {}
    for raw in items:
        try:
            record = normalize_element(raw)
        except (TypeError, RangeError, ValueError):
            continue
        by_z[record["z"]] = record
    if not by_z:
        raise TypeError("Element data contains no valid element records")
    return [by_z[z] for z in sorted(by_z)]


ELEMENTS: tuple[dict[str, Any], ...] = tuple(normalize_elements(_RAW_ELEMENTS))


def _as_list(elements: Sequence[Mapping[str, Any]] | None) -> list[dict[str, Any]]:
    if elements is None:
        return list(ELEMENTS)
    return list(elements)


# ---------------------------------------------------------------------------
# Lookup, search and filtering
# ---------------------------------------------------------------------------

def get_element(key: Any, elements: Sequence[Mapping[str, Any]] | None = None) -> dict[str, Any] | None:
    """Find an element by atomic number, symbol, name or alias."""
    if key is None:
        return None
    items = _as_list(elements)
    if isinstance(key, Mapping):
        return get_element(key.get("z", key.get("symbol", key.get("name"))), items)
    if isinstance(key, bool):
        return None
    if isinstance(key, (int, float)) or (isinstance(key, str) and key.strip().isdigit()):
        z = int(key)
        for element in items:
            if element["z"] == z:
                return element
        return None
    needle = normalize_search_text(key)
    if not needle:
        return None
    for element in items:
        if normalize_search_text(element["symbol"]) == needle:
            return element
    for element in items:
        if normalize_search_text(element["name"]) == needle:
            return element
        if any(normalize_search_text(alias) == needle for alias in element.get("aliases", [])):
            return element
    return None


def _match_score(element: Mapping[str, Any], query: str) -> int:
    if not query:
        return 0
    symbol = str(element.get("symbol", "")).lower()
    name = normalize_search_text(element.get("name"))
    aliases = [normalize_search_text(alias) for alias in element.get("aliases", [])]
    z_text = str(element.get("z", ""))
    if symbol == query or name == query or z_text == query or query in aliases:
        return 0
    if symbol.startswith(query):
        return 1
    if name.startswith(query) or any(alias.startswith(query) for alias in aliases):
        return 2
    if query in name or any(query in alias for alias in aliases):
        return 3
    if z_text.startswith(query):
        return 4
    category_id = str(element.get("category", "")).lower()
    category_text = category_label(element.get("category")).lower()
    if len(query) >= 3:
        category_words = category_text.split()
        if any(word == query or word == f"{query}s" for word in category_words):
            return 5
    if any(character.isspace() for character in query) or (
        any(character.isalpha() for character in query) and any(character.isdigit() for character in query)
    ):
        tokens = [token for token in query.split() if token]
        haystack = " ".join(
            [
                z_text,
                symbol,
                name,
                *aliases,
                category_id,
                category_text,
                str(element.get("group", "")),
                str(element.get("period", "")),
                str(element.get("block", "")).lower(),
                normalize_search_text(element.get("electronConfiguration", "")),
            ]
        )
        words = [word for word in haystack.split() if word]

        def token_matches(token: str) -> bool:
            return any(word == token or word == f"{token}s" or (token == "gas" and word == "gases") for word in words)

        if all(token_matches(token) for token in tokens):
            return 6
    return -1


def matches_query(element: Mapping[str, Any], query: str) -> bool:
    """True when an element satisfies a free-text query."""
    return _match_score(element, normalize_search_text(query)) >= 0


def search_elements(query: str, elements: Sequence[Mapping[str, Any]] | None = None) -> list[dict[str, Any]]:
    """Rank elements against a free-text query (same ordering as the browser API)."""
    items = _as_list(elements)
    needle = normalize_search_text(query)
    if not needle:
        return sorted(items, key=lambda element: element["z"])
    scored = []
    for element in items:
        score = _match_score(element, needle)
        if score >= 0:
            scored.append((score, element["z"], element))
    scored.sort(key=lambda entry: (entry[0], entry[1]))
    return [entry[2] for entry in scored]


def normalize_categories(values: Any) -> list[str]:
    if values is None:
        return []
    if isinstance(values, str):
        values = [values]
    active = set()
    for value in values:
        identifier = normalize_category(value)
        if identifier in CATEGORY_ORDER:
            active.add(identifier)
    return sorted(active, key=lambda identifier: CATEGORY_ORDER[identifier])


def filter_elements(
    elements: Sequence[Mapping[str, Any]] | None = None,
    *,
    query: str = "",
    categories: Any = None,
) -> list[dict[str, Any]]:
    """Filter elements by categories and/or query; ordered by atomic number."""
    items = _as_list(elements)
    active = set(normalize_categories(categories))
    needle = normalize_search_text(query)
    return sorted(
        (
            element
            for element in items
            if (not active or element["category"] in active) and _match_score(element, needle) >= 0
        ),
        key=lambda element: element["z"],
    )


def category_counts(elements: Sequence[Mapping[str, Any]] | None = None) -> dict[str, int]:
    """Count elements in each known category."""
    counts = {category_id: 0 for category_id in CATEGORY_IDS}
    for element in _as_list(elements):
        identifier = normalize_category(element.get("category"))
        if identifier in counts:
            counts[identifier] += 1
    return counts


# ---------------------------------------------------------------------------
# Formatting
# ---------------------------------------------------------------------------

def format_atomic_weight(element: Mapping[str, Any] | None, unit: bool = True) -> str:
    """Format an atomic weight, for example ``55.845 g/mol`` or ``[98] g/mol``."""
    if not element:
        return "—"
    suffix = " g/mol" if unit else ""
    if element.get("atomicWeightKind") == "mass-number":
        text = str(element.get("atomicWeightText") or element.get("atomicWeight") or "")
        return f"[{text}]{suffix}"
    text = element.get("atomicWeightText")
    if text is None or text == "":
        weight = element.get("atomicWeight")
        text = "—" if weight is None else str(weight)
    return f"{text}{suffix}"


def format_electron_configuration(configuration: Any) -> str:
    """Convert ``3d6 4s2`` into Unicode superscripts: ``3d⁶ 4s²``."""
    text = str(configuration if configuration is not None else "")
    text = text.replace("^", "")
    result = []
    index = 0
    while index < len(text):
        character = text[index]
        if character in "spdf" and index + 1 < len(text) and text[index + 1].isdigit():
            result.append(character)
            index += 1
            while index < len(text) and text[index].isdigit():
                result.append(SUPERSCRIPT_DIGITS.get(text[index], text[index]))
                index += 1
        else:
            result.append(character)
            index += 1
    return "".join(result)


def format_oxidation_states(states: Any) -> str:
    """Format oxidation states with a typographic minus: ``−2, −1, +1``."""
    if not states:
        return "—"
    parts = []
    for value in states:
        number = _to_number_or_none(value)
        if number is None:
            parts.append(str(value))
            continue
        if number > 0:
            parts.append(f"+{int(number) if number.is_integer() else number}")
        elif number < 0:
            parts.append(f"−{int(abs(number)) if number.is_integer() else abs(number)}")
        else:
            parts.append("0")
    return ", ".join(parts)


def format_electronegativity(value: Any) -> str:
    number = _to_number_or_none(value)
    return "—" if number is None else f"{number:.2f}"


def format_state(state: Any) -> str:
    return {"solid": "Solid", "liquid": "Liquid", "gas": "Gas", "aqueous": "Aqueous"}.get(_normalize_state(state), "Unknown")


def element_aria_label(element: Mapping[str, Any] | None) -> str:
    """Accessible name for a periodic-table cell."""
    if not element:
        return ""
    return (
        f"{element['name']}, {element['symbol']}, atomic number {element['z']}, "
        f"atomic weight {format_atomic_weight(element, unit=False)}"
    )


# ---------------------------------------------------------------------------
# Grid geometry and navigation
# ---------------------------------------------------------------------------

def grid_position(element: Mapping[str, Any] | int | None) -> dict[str, Any]:
    """Row and column (both 0-based) of an element in the 18-column grid."""
    if isinstance(element, Mapping):
        z = int(element["z"])
        record = element
    else:
        z = int(element)  # type: ignore[arg-type]
        record = _RAW_BY_Z.get(z, {})
    if 57 <= z <= 71:
        return {"row": LANTHANIDE_ROW, "col": F_BLOCK_START_COLUMN + (z - 57), "area": "f"}
    if 89 <= z <= 103:
        return {"row": ACTINIDE_ROW, "col": F_BLOCK_START_COLUMN + (z - 89), "area": "f"}
    if not record:
        return {"row": 0, "col": 0, "area": "main"}
    return {"row": int(record.get("period", 1)) - 1, "col": int(record.get("group", 1)) - 1, "area": "main"}


def _allowed_elements(elements: Sequence[Mapping[str, Any]] | None, matches: Iterable[int] | None) -> list[dict[str, Any]]:
    items = sorted(_as_list(elements), key=lambda element: element["z"])
    if matches is None:
        return items
    allowed = set(matches)
    return [element for element in items if element["z"] in allowed]


def move_focus(
    from_z: int | None,
    key: str,
    elements: Sequence[Mapping[str, Any]] | None = None,
    *,
    matches: Iterable[int] | None = None,
    ctrl: bool = False,
    meta: bool = False,
) -> int | None:
    """Move roving focus with arrow keys, Home/End and PageUp/PageDown."""
    items = _allowed_elements(elements, matches)
    if not items:
        return None
    if key is None:
        return items[0]["z"]
    if key == "PageUp" or (key == "Home" and (ctrl or meta)):
        return items[0]["z"]
    if key == "PageDown" or (key == "End" and (ctrl or meta)):
        return items[-1]["z"]
    positioned = []
    for element in items:
        position = grid_position(element)
        positioned.append({"element": element, "row": position["row"], "col": position["col"]})
    by_z = {entry["element"]["z"]: entry for entry in positioned}
    current = by_z.get(from_z) or positioned[0]
    row_cells = sorted((entry for entry in positioned if entry["row"] == current["row"]), key=lambda entry: entry["col"])
    col_cells = sorted((entry for entry in positioned if entry["col"] == current["col"]), key=lambda entry: entry["row"])
    if key == "ArrowLeft":
        index = row_cells.index(current)
        return (row_cells[index - 1] if index > 0 else current)["element"]["z"]
    if key == "ArrowRight":
        index = row_cells.index(current)
        return (row_cells[index + 1] if index + 1 < len(row_cells) else current)["element"]["z"]
    if key == "ArrowUp":
        index = col_cells.index(current)
        return (col_cells[index - 1] if index > 0 else current)["element"]["z"]
    if key == "ArrowDown":
        index = col_cells.index(current)
        return (col_cells[index + 1] if index + 1 < len(col_cells) else current)["element"]["z"]
    if key == "Home":
        return row_cells[0]["element"]["z"]
    if key == "End":
        return row_cells[-1]["element"]["z"]
    return current["element"]["z"]


def type_ahead_match(
    buffer: str,
    from_z: int | None = None,
    elements: Sequence[Mapping[str, Any]] | None = None,
    *,
    matches: Iterable[int] | None = None,
) -> int | None:
    """Find the element selected by a typed letter sequence."""
    items = _allowed_elements(elements, matches)
    needle = normalize_search_text(buffer)
    if not items or not needle:
        return None
    candidates = [element for element in items if element["symbol"].lower().startswith(needle)]
    if not candidates:
        candidates = [element for element in items if normalize_search_text(element["name"]).startswith(needle)]
    if not candidates:
        return None
    z_list = [element["z"] for element in items]
    if from_z not in z_list:
        return candidates[0]["z"]
    current_index = z_list.index(from_z)
    after = [element for element in candidates if z_list.index(element["z"]) > current_index]
    return (after[0] if after else candidates[0])["z"]


def _main() -> int:
    """Print matching elements using ASCII-safe output (safe on any console)."""
    arguments = sys.argv[1:]
    if not arguments:
        print(f"{len(ELEMENTS)} elements; atomic weights: CIAAW 2024 abridged")
        return 0
    exit_code = 0
    for argument in arguments:
        element = get_element(argument)
        if element is None:
            matches = search_elements(argument)
            if not matches:
                print(f"No element matches {argument!r}")
                exit_code = 1
                continue
            element = matches[0]
        config = str(element["electronConfiguration"])
        print(
            f"{element['symbol']} (Z={element['z']}) {element['name']}; "
            f"atomic weight {format_atomic_weight(element, unit=False)}; "
            f"category {category_label(element['category'])}; "
            f"group {element['group']}, period {element['period']}, block {element['block']}; "
            f"configuration {config}; "
            f"electronegativity {format_electronegativity(element['electronegativity'])}; "
            f"oxidation states {', '.join(str(value) for value in element['oxidationStates']) or 'unknown'}; "
            f"state {format_state(element['state'])}"
        )
    return exit_code


if __name__ == "__main__":
    raise SystemExit(_main())
