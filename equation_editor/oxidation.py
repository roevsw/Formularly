"""Oxidation states, redox analysis and half-reaction balancing.

Pure standard-library Python (fractions.Fraction) companion to oxidation.js.
The reference tables are read from data/oxidation_reference.json, the single
source shared with the JavaScript ES module.

Conventions (matching mhchem / IUPAC recommendations):
  - Fe^2+, Fe^{2+} and Fe2+ all mean the iron(II) ion (+2).
  - MnO4^- is the permanganate ion (-1); SO4^2- is sulfate (-2).
  - CuSO4·5H2O is copper(II) sulfate pentahydrate.
  - Charges are exact rationals: KO2 has O = -1/2, Fe3O4 has Fe = +8/3
    (sites Fe(II) and Fe(III)).
"""
from __future__ import annotations

import json
import re
from fractions import Fraction
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

try:  # package import
    from .balance_core import align_preferred, choose_balance, species_signature
except ImportError:  # pragma: no cover - direct module import
    from balance_core import align_preferred, choose_balance, species_signature


try:  # package import, or standalone import with equation_editor/ on sys.path
    from .resources import resource_candidates
except ImportError:  # pragma: no cover - source-tree script import
    from resources import resource_candidates

__version__ = "0.4.1.0"


def _load_reference() -> Dict[str, Any]:
    here = Path(__file__).resolve().parent
    candidates = [
        here / "data" / "oxidation_reference.json",
        here / "oxidation_reference.json",
        here.parent / "data" / "oxidation_reference.json",
    ]
    candidates.extend(resource_candidates("data/oxidation_reference.json"))
    for path in candidates:
        if path.is_file():
            return json.loads(path.read_text(encoding="utf-8"))
    raise FileNotFoundError(
        "oxidation_reference.json not found next to oxidation.py or in data/"
    )


REFERENCE = _load_reference()


def to_frac(value: Any) -> Fraction:
    """Convert int/str/Fraction to an exact Fraction."""
    if isinstance(value, Fraction):
        return value
    if isinstance(value, bool):
        return Fraction(int(value))
    if isinstance(value, int):
        return Fraction(value)
    if isinstance(value, float):
        return Fraction(str(value))
    s = str(value).strip().replace("\u2212", "-")
    if s.startswith("+"):
        s = s[1:]
    return Fraction(s)


def frac_json(value: Fraction) -> Any:
    """JSON-friendly number: int when exact, float otherwise."""
    value = to_frac(value)
    return int(value) if value.denominator == 1 else float(value)


def _big_lcm(a: int, b: int) -> int:
    if a == 0 or b == 0:
        return 0
    from math import gcd

    return abs(a // gcd(a, b) * b)


def _elements_key(elements: Dict[str, Any]) -> str:
    return "".join(f"{k}{elements[k]}" for k in sorted(elements) if elements[k] != 0)


def _clone_counts(counts: Dict[str, int]) -> Dict[str, int]:
    return dict(counts)


def _add_counts(target: Dict[str, int], source: Dict[str, int], mult: int = 1) -> Dict[str, int]:
    for el, n in source.items():
        target[el] = target.get(el, 0) + n * mult
    return target


# ---------------------------------------------------------------------------
# Reference tables
# ---------------------------------------------------------------------------

ELEMENT_SET = set(REFERENCE["elements"])
EN = REFERENCE["electronegativity"]
ALKALI = set(REFERENCE["alkali"])
ALKALINE_EARTH = set(REFERENCE["alkalineEarth"])
NONMETALS_H = set(REFERENCE["nonmetalsForHydrogen"])
METALLOIDS = set(REFERENCE["metalloids"])
NONMETAL_OR_METALLOID = set(
    ["H"] + list(REFERENCE["nonmetalsForHydrogen"]) + list(REFERENCE["metalloids"])
    + ["He", "Ne", "Ar", "Kr", "Xe", "Rn", "Og"]
)
FIXED_CATIONS: Dict[str, Fraction] = {
    k: to_frac(v) for k, v in (REFERENCE.get("fixedCations") or {}).items()
}
FIXED_CATIONS.setdefault("Zn", Fraction(2))
FIXED_CATIONS.setdefault("Cd", Fraction(2))

TEMPLATES_BY_KEY: Dict[str, List[Dict[str, Any]]] = {}
TEMPLATE_LIST: List[Dict[str, Any]] = []
_seen_templates = set()
for _t in REFERENCE["ions"]:
    _states = {el: to_frac(v) for el, v in _t["states"].items()}
    if _t.get("sites"):
        _sites = [
            {
                "element": s["element"],
                "os": to_frac(s["oxidationState"]),
                "count": s["count"],
                "label": s.get("label"),
            }
            for s in _t["sites"]
        ]
    else:
        _sites = [
            {"element": el, "os": os_, "count": _t["elements"][el], "label": None}
            for el, os_ in _states.items()
        ]
    _key = _elements_key(_t["elements"])
    # Homonuclear ions (O2^2-, O2^-, N3^-, I3^-, C2^2-, S2^2-, Hg2^2+ ...) are
    # handled as whole species by solve_homonuclear() and by the peroxide /
    # superoxide / ozonide heuristics; matching them as arbitrary slices would
    # misread CO2 as C +1 / O -1/2.
    if len(_t["elements"]) == 1:
        continue
    _signature = (
        f"{_key}|{_t['charge']}|"
        + ",".join(f"{s['element']}:{s['os']}x{s['count']}" for s in _sites)
    )
    if _signature in _seen_templates:
        continue
    _seen_templates.add(_signature)
    _entry = {
        "formula": _t["formula"],
        "charge": _t["charge"],
        "name": _t.get("name") or _t["formula"],
        "elements": _t["elements"],
        "key": _key,
        "states": _states,
        "sites": _sites,
        "note": _t.get("note"),
    }
    TEMPLATE_LIST.append(_entry)
    TEMPLATES_BY_KEY.setdefault(_key, []).append(_entry)

SPECIAL_BY_KEY: Dict[str, Dict[str, Any]] = {}
for _s in REFERENCE["specialSpecies"]:
    SPECIAL_BY_KEY[_elements_key(_s["elements"])] = {
        "formula": _s["formula"],
        "name": _s["name"],
        "elements": _s["elements"],
        "sites": [
            {
                "element": x["element"],
                "os": to_frac(x["oxidationState"]),
                "count": x["count"],
                "label": x.get("label"),
            }
            for x in _s["sites"]
        ],
        "note": _s.get("note"),
    }

ORGANIC_FIXED_BY_KEY: Dict[str, Dict[str, Any]] = {}
for _s in REFERENCE["organicFixed"]:
    ORGANIC_FIXED_BY_KEY[re.sub(r"[\s-]", "", _s["formula"])] = {
        "formula": _s["formula"],
        "name": _s["name"],
        "elements": _s["elements"],
        "sites": [
            {
                "element": x["element"],
                "os": to_frac(x["oxidationState"]),
                "count": x["count"],
                "label": x.get("label"),
            }
            for x in _s["sites"]
        ],
    }

ORGANIC_ALIASES = dict(REFERENCE.get("organicAliases") or {})

# ---------------------------------------------------------------------------
# Unicode / LaTeX normalisation and formula parsing
# ---------------------------------------------------------------------------

SUB_DIGITS = {"₀": "0", "₁": "1", "₂": "2", "₃": "3", "₄": "4", "₅": "5", "₆": "6", "₇": "7", "₈": "8", "₉": "9"}
SUP_CHARS = {"⁰": "0", "¹": "1", "²": "2", "³": "3", "⁴": "4", "⁵": "5", "⁶": "6", "⁷": "7", "⁸": "8", "⁹": "9", "⁺": "+", "⁻": "-"}


def normalize_unicode_scripts(s: str) -> str:
    out: List[str] = []
    i = 0
    while i < len(s):
        ch = s[i]
        if ch in SUP_CHARS:
            run = ""
            while i < len(s) and s[i] in SUP_CHARS:
                run += SUP_CHARS[s[i]]
                i += 1
            out.append("^" + run)
            continue
        if ch in SUB_DIGITS:
            run = ""
            while i < len(s) and s[i] in SUB_DIGITS:
                run += SUB_DIGITS[s[i]]
                i += 1
            out.append(run)
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def normalize_chem_text(value: Any) -> str:
    s = str(value if value is not None else "").strip()
    s = re.sub(r"^\$+|\$+$", "", s).strip()
    s = re.sub(r"^\\ce\s*\{([\s\S]*)\}$", r"\1", s)
    s = re.sub(r"^\\pu\s*\{([\s\S]*)\}$", r"\1", s)
    s = re.sub(r"\\ce\s*\{([^{}]*)\}", r"\1", s)
    s = re.sub(r"\\pu\s*\{([^{}]*)\}", r"\1", s)
    for pat, rep in [
        (r"\\mathrm\s*\{([^{}]*)\}", r"\1"),
        (r"\\text\s*\{([^{}]*)\}", r"\1"),
        (r"\\mathbf\s*\{([^{}]*)\}", r"\1"),
        (r"\\mathit\s*\{([^{}]*)\}", r"\1"),
        (r"\\longrightarrow", "→"),
        (r"\\longleftarrow", "←"),
        (r"\\rightleftharpoons|\\leftrightharpoons", "⇌"),
        (r"\\leftrightarrow", "↔"),
        (r"\\rightarrow", "→"),
        (r"\\leftarrow", "←"),
        (r"\\Rightarrow", "⇒"),
        (r"\\Leftarrow", "⇐"),
        (r"\\Longleftrightarrow", "⟺"),
        (r"\\Longrightarrow", "⟹"),
        (r"\\to\b", "→"),
        (r"\\gets\b", "←"),
        (r"\\uparrow", "↑"),
        (r"\\downarrow", "↓"),
        (r"\\Delta", "Δ"),
        (r"\\delta", "δ"),
        (r"\\alpha", "α"),
        (r"\\beta", "β"),
        (r"\\gamma", "γ"),
        (r"\\degree|\\circ", "°"),
        (r"\\pm", "±"),
        (r"\\cdot", "·"),
        (r"\\cdots", "·"),
        (r"\\ldots", "…"),
        (r"\\quad|\\qquad", " "),
        (r"\\[,;:! ]", " "),
    ]:
        s = re.sub(pat, rep, s)
    s = re.sub(r"[\u2212\u2013\u2014]", "-", s)
    s = normalize_unicode_scripts(s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


STATE_RE = re.compile(r"\s*\((s|l|g|aq|cr|am)\)\s*$")


def _parse_charge_digits(digits: str, sign_char: str) -> Fraction:
    mag = int(digits) if digits else 1
    return Fraction(mag if sign_char == "+" else -mag, 1)


def _parse_sequence_items(seq_text: str) -> List[Dict[str, Any]]:
    items: List[Dict[str, Any]] = []
    i = 0
    n = len(seq_text)
    while i < n:
        ch = seq_text[i]
        if ch.isspace():
            i += 1
            continue
        # isotope bracket [238U]
        if ch == "[":
            m_iso = re.match(r"^\[(\d+)([A-Z][a-z]?)\]", seq_text[i:])
            if m_iso:
                sym = m_iso.group(2)
                if sym not in ELEMENT_SET:
                    one = sym[0]
                    if one not in ELEMENT_SET:
                        raise ValueError(f"Unknown element: {sym}")
                    sym = one
                i += len(m_iso.group(0))
                digits = ""
                while i < n and seq_text[i].isdigit():
                    digits += seq_text[i]
                    i += 1
                items.append({
                    "type": "element",
                    "symbol": sym,
                    "count": int(digits) if digits else 1,
                    "isotope": int(m_iso.group(1)),
                })
                continue
        # isotope prefix ^{238}_{92}U / ^238_92U
        if ch == "^":
            m_iso = re.match(r"^\^(?:\{(\d+)\}|(\d+))(?:_\{(\d+)\}|_(\d+))?", seq_text[i:])
            if m_iso:
                i += len(m_iso.group(0))
                continue
            raise ValueError(f"Unexpected '^' in formula near {seq_text[i:]!r}")
        if ch in "([":
            close = ")" if ch == "(" else "]"
            depth = 0
            j = i
            while j < n:
                if seq_text[j] == ch:
                    depth += 1
                elif seq_text[j] == close:
                    depth -= 1
                    if depth == 0:
                        break
                j += 1
            if j >= n:
                raise ValueError(f"Unclosed '{ch}' in formula")
            inner = seq_text[i + 1:j]
            i = j + 1
            digits = ""
            while i < n and seq_text[i].isdigit():
                digits += seq_text[i]
                i += 1
            count = int(digits) if digits else 1
            if count <= 0:
                raise ValueError("Group multiplier must be positive")
            items.append({
                "type": "group",
                "open": ch,
                "close": close,
                "items": _parse_sequence_items(inner),
                "count": count,
            })
            continue
        if "A" <= ch <= "Z":
            two = seq_text[i:i + 2]
            if len(two) == 2 and two in ELEMENT_SET:
                sym = two
            elif ch in ELEMENT_SET:
                sym = ch
            else:
                raise ValueError(f'Unknown element symbol near "{seq_text[i:]}"')
            i += len(sym)
            digits = ""
            while i < n and seq_text[i].isdigit():
                digits += seq_text[i]
                i += 1
            count = int(digits) if digits else 1
            if count <= 0:
                raise ValueError("Atom count must be positive")
            items.append({"type": "element", "symbol": sym, "count": count})
            continue
        if "a" <= ch <= "z":
            raise ValueError(f'Unexpected lowercase letter \'{ch}\' in formula "{seq_text}"')
        raise ValueError(f'Unexpected character \'{ch}\' in formula "{seq_text}"')
    return items


def _count_items(items: List[Dict[str, Any]]) -> Dict[str, int]:
    counts: Dict[str, int] = {}
    for item in items:
        if item["type"] == "element":
            counts[item["symbol"]] = counts.get(item["symbol"], 0) + item["count"]
        elif item["type"] == "group":
            _add_counts(counts, _count_items(item["items"]), item["count"])
    return counts


def _scale_items(items: List[Dict[str, Any]], mult: int) -> List[Dict[str, Any]]:
    out = []
    for item in items:
        if item["type"] == "element":
            out.append({**item, "count": item["count"] * mult})
        elif item["type"] == "group":
            out.append({**item, "count": item["count"] * mult})
        else:
            out.append(item)
    return out


def parse_formula_strict(input_value: Any) -> Dict[str, Any]:
    original = str(input_value if input_value is not None else "").strip()
    text = normalize_chem_text(original)
    if not text:
        raise ValueError("Empty formula")
    state = None
    st = STATE_RE.search(text)
    if st:
        state = st.group(1)
        text = text[:st.start()].strip()
    coefficient = 1
    cm = re.match(r"^(\d+(?:\.\d+)?)\s*(?=[A-Za-z(\[])", text)
    if cm:
        coefficient = float(cm.group(1)) if "." in cm.group(1) else int(cm.group(1))
        text = text[len(cm.group(0)):].strip()
    if not text:
        raise ValueError("Empty formula")
    em = re.match(r"^e(?:\^)?([+-])$", text, re.IGNORECASE)
    if em:
        return {
            "ok": True,
            "raw": original,
            "formula": text,
            "body": "e",
            "charge": 1 if em.group(1) == "+" else -1,
            "charge_fraction": Fraction(1 if em.group(1) == "+" else -1),
            "elements": {},
            "components": [],
            "coefficient": coefficient,
            "state": state,
            "isElectron": True,
            "isPhoton": False,
        }
    if re.match(r"^h(?:\u03bd|v)$", text):
        return {
            "ok": True,
            "raw": original,
            "formula": text,
            "body": text,
            "charge": 0,
            "charge_fraction": Fraction(0),
            "elements": {},
            "components": [],
            "coefficient": coefficient,
            "state": state,
            "isElectron": False,
            "isPhoton": True,
        }

    body = text
    charge = Fraction(0)
    charge_parsed = False

    # 1. Explicit caret charge at the end: Fe^2+, MnO4^-, SO4^{2-}
    caret = re.search(r"\^(?:\{(\d*[+-])\}|(\d*[+-]))$", body)
    if caret:
        content = caret.group(1) if caret.group(1) is not None else caret.group(2)
        sign_char = content[-1]
        digits = content[:-1]
        charge = _parse_charge_digits(digits, sign_char)
        body = body[:caret.start()].strip()
        charge_parsed = True

    # 2. Space-separated terminal charge: "SO4 2-" or "Fe 2+"
    if not charge_parsed:
        spaced = re.search(r"\s+(\d*)([+-])\s*$", body)
        if spaced:
            charge = _parse_charge_digits(spaced.group(1), spaced.group(2))
            body = body[:spaced.start()].strip()
            charge_parsed = True

    # 3. Attached terminal sign: Fe2+, NH4+, MnO4-, [Fe(CN)6]3-
    if not charge_parsed:
        tail = re.search(r"(\d*)([+-])$", body)
        if tail:
            digits = tail.group(1)
            sign_char = tail.group(2)
            prefix = body[:tail.start()]
            if digits == "":
                charge = _parse_charge_digits("", sign_char)
                body = prefix
            else:
                single_element = bool(re.fullmatch(r"[A-Z][a-z]?", prefix)) and prefix in ELEMENT_SET
                bracket_end = bool(re.search(r"[)\]]$", prefix))
                diatomic_cation = (
                    sign_char == "+"
                    and digits == "2"
                    and prefix in {"H", "N", "O", "F", "Cl", "Br", "I"}
                    and prefix in ELEMENT_SET
                )
                trihalide_anion = sign_char == "-" and digits == "3" and prefix in {"I", "Br"}
                if (single_element and not diatomic_cation and not trihalide_anion) or bracket_end:
                    charge = _parse_charge_digits(digits, sign_char)
                    body = prefix
                else:
                    charge = _parse_charge_digits("", sign_char)
                    body = body[:tail.start() + len(digits)]
            charge_parsed = True
    if not body:
        raise ValueError("Missing formula before charge")

    # Split hydrate components at top level.
    raw_parts: List[str] = []
    depth_paren = 0
    depth_bracket = 0
    start = 0
    for i, ch in enumerate(body):
        if ch == "(":
            depth_paren += 1
        elif ch == ")":
            depth_paren = max(0, depth_paren - 1)
        elif ch == "[":
            depth_bracket += 1
        elif ch == "]":
            depth_bracket = max(0, depth_bracket - 1)
        elif depth_paren == 0 and depth_bracket == 0 and ch in "·⋅.*":
            raw_parts.append(body[start:i])
            start = i + 1
    raw_parts.append(body[start:])
    components: List[Dict[str, Any]] = []
    for pi, raw_part in enumerate(raw_parts):
        part = raw_part.strip()
        if not part:
            raise ValueError("Empty hydrate component")
        multiplier = 1
        if pi > 0:
            mm = re.match(r"^(\d+)\s*(.*)$", part)
            if mm:
                multiplier = int(mm.group(1))
                part = mm.group(2).strip()
                if not part:
                    raise ValueError("Empty hydrate component")
        if not part:
            raise ValueError("Empty hydrate component")
        components.append({
            "multiplier": multiplier,
            "text": part,
            "items": _parse_sequence_items(part),
        })

    elements: Dict[str, int] = {}
    for c in components:
        _add_counts(elements, _count_items(c["items"]), c["multiplier"])
    charge_num = frac_json(charge)
    return {
        "ok": True,
        "raw": original,
        "formula": text,
        "body": body,
        "charge": charge_num,
        "charge_fraction": charge,
        "elements": elements,
        "components": components,
        "coefficient": coefficient,
        "state": state,
        "isElectron": False,
        "isPhoton": False,
    }


def parse_formula(input_value: Any) -> Dict[str, Any]:
    try:
        parsed = parse_formula_strict(input_value)
        public = dict(parsed)
        public.pop("charge_fraction", None)
        public["charge"] = frac_json(parsed["charge_fraction"])
        public["chargeFraction"] = public["charge"]
        return public
    except Exception as exc:  # noqa: BLE001 - result-object API
        return {"ok": False, "raw": str(input_value if input_value is not None else ""), "error": str(exc)}


# ---------------------------------------------------------------------------
# Oxidation-state assignment
# ---------------------------------------------------------------------------

def _sorted_sites(sites: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    agg: Dict[Tuple[str, str, str], Dict[str, Any]] = {}
    for s in sites:
        label = s.get("label") or ""
        key = (s["element"], str(s["os"]), label)
        if key not in agg:
            agg[key] = {"element": s["element"], "os": s["os"], "count": 0, "label": s.get("label")}
        agg[key]["count"] += s["count"]
    out = list(agg.values())
    out.sort(key=lambda s: (s["element"], -s["os"], s.get("label") or ""))
    return out


def _sites_to_result(sites: List[Dict[str, Any]], total_elements: Dict[str, int], charge: Fraction, extra: Dict[str, Any]) -> Dict[str, Any]:
    agg = _sorted_sites(sites)
    oxidation_states: Dict[str, Any] = {}
    oxidation_states_exact: Dict[str, str] = {}
    for el in sorted(total_elements):
        total_os = Fraction(0)
        count = 0
        for s in agg:
            if s["element"] != el:
                continue
            total_os += s["os"] * s["count"]
            count += s["count"]
        if count > 0:
            avg = total_os / count
            oxidation_states[el] = frac_json(avg)
            oxidation_states_exact[el] = str(avg)
    computed = sum((s["os"] * s["count"] for s in agg), Fraction(0))
    result: Dict[str, Any] = {
        "ok": True,
        "sites": [
            {
                "element": s["element"],
                "oxidationState": frac_json(s["os"]),
                "exact": str(s["os"]),
                "count": s["count"],
                **({"label": s["label"]} if s.get("label") else {}),
            }
            for s in agg
        ],
        "oxidationStates": oxidation_states,
        "oxidationStatesExact": oxidation_states_exact,
        "sum": {
            "computed": frac_json(computed),
            "exact": str(computed),
            "charge": frac_json(charge),
            "ok": computed == charge,
        },
    }
    result.update(extra)
    return result


def _is_simple_metal_for_peroxide(el: str) -> bool:
    return el in ALKALI or el in ALKALINE_EARTH or el in FIXED_CATIONS


def _raw_oxygen_state(full_elements: Dict[str, int], raw_counts: Dict[str, int]) -> Optional[Fraction]:
    keys = list(full_elements.keys())
    if "F" in keys and all(k in ("O", "F") for k in keys):
        return None  # OF2, O2F2: O positive
    has_non_metal = any(k not in ("O", "H") and not _is_simple_metal_for_peroxide(k) for k in keys)
    if has_non_metal:
        return Fraction(-2)
    n_o = full_elements.get("O", 0)
    if n_o == 0:
        return Fraction(-2)
    pos = 0
    for k in keys:
        if k == "O":
            continue
        if k == "H":
            pos += full_elements["H"]
        elif k in ALKALI:
            pos += full_elements[k]
        elif k in ALKALINE_EARTH:
            pos += 2 * full_elements[k]
        elif k in FIXED_CATIONS:
            v = FIXED_CATIONS[k]
            pos += int(v) * full_elements[k]
    if pos == 0:
        return Fraction(-2)
    if pos == 2 * n_o:
        return Fraction(-2)
    if pos == n_o:
        return Fraction(-1)
    if 2 * pos == n_o:
        return Fraction(-1, 2)
    if 3 * pos == n_o:
        return Fraction(-1, 3)
    return Fraction(-2)


PREFERRED_NEGATIVE = {
    "Cl": -1, "Br": -1, "I": -1, "At": -1, "Ts": -1,
    "S": -2, "Se": -2, "Te": -2, "Po": -2,
    "N": -3, "P": -3, "As": -3, "Sb": -3,
    "C": -4, "Si": -4, "Ge": -4,
    "B": -3,
}

PREFERRED_POSITIVE = {
    "Ti": 4, "V": 5, "Cr": 3, "Mn": 2, "Fe": 3, "Co": 2, "Ni": 2, "Cu": 2, "Zn": 2,
    "Zr": 4, "Nb": 5, "Mo": 6, "Tc": 7, "Ru": 3, "Rh": 3, "Pd": 2, "Ag": 1,
    "Hf": 4, "Ta": 5, "W": 6, "Re": 7, "Os": 4, "Ir": 3, "Pt": 2, "Au": 3, "Hg": 2,
    "Sn": 2, "Pb": 2, "Bi": 3,
}


def _solve_raw_candidate(candidate: Dict[str, Any], charge: Fraction, component_elements: Dict[str, int]) -> Optional[Dict[str, Any]]:
    raw = _clone_counts(candidate["raw"])
    fixed_sites = [dict(s) for s in candidate["fixed"]]
    raw_states: Dict[str, Fraction] = {}
    unresolved: List[Tuple[str, int]] = []
    steps: List[str] = []
    rules: List[str] = []
    warnings: List[str] = []

    for el, count in raw.items():
        if count == 0:
            continue
        st: Optional[Fraction] = None
        if el == "F":
            st = Fraction(-1)
            rules.append("F is -1 in compounds")
        elif el == "O":
            st = _raw_oxygen_state(component_elements, raw)
            if st is None:
                rules.append("O is positive when bonded only to F")
            elif st == Fraction(-2):
                rules.append("O is -2 (oxide)")
            elif st == Fraction(-1):
                rules.append("O is -1 (peroxide)")
            elif st == Fraction(-1, 2):
                rules.append("O is -1/2 (superoxide)")
            elif st == Fraction(-1, 3):
                rules.append("O is -1/3 (ozonide)")
        elif el == "H":
            with_nonmetal = any(k in NONMETALS_H for k in component_elements)
            st = Fraction(1 if with_nonmetal else -1)
            rules.append("H is +1 with nonmetals" if with_nonmetal else "H is -1 in metal/boron/silicon hydrides")
        elif el in ALKALI:
            st = Fraction(1)
            rules.append(f"{el} (alkali metal) is +1")
        elif el in ALKALINE_EARTH:
            st = Fraction(2)
            rules.append(f"{el} (alkaline earth) is +2")
        elif el in FIXED_CATIONS:
            st = FIXED_CATIONS[el]
            rules.append(f"{el} is +{st} in its ordinary compounds")
        if st is not None:
            raw_states[el] = st
            fixed_sites.append({"element": el, "os": st, "count": count, "label": None})
            steps.append(f"{el} ({count} atom{'s' if count != 1 else ''}): {st}")
        else:
            unresolved.append((el, count))
            steps.append(f"{el} ({count} atom{'s' if count != 1 else ''}): to be determined from the residual")

    fixed_sum = sum((s["os"] * s["count"] for s in fixed_sites), Fraction(0))
    residual = charge - fixed_sum
    if not unresolved:
        if residual != 0:
            return None
    else:
        def _en_key(item: Tuple[str, int]):
            el = item[0]
            return (-(EN.get(el) if EN.get(el) is not None else 1.0), el)

        ordered = sorted(unresolved, key=_en_key)
        for i, (element, count) in enumerate(ordered):
            if i == len(ordered) - 1:
                st = residual / count
                residual = Fraction(0)
            else:
                if element in PREFERRED_NEGATIVE:
                    pref = Fraction(PREFERRED_NEGATIVE[element])
                elif element in PREFERRED_POSITIVE:
                    pref = Fraction(PREFERRED_POSITIVE[element])
                else:
                    pref = Fraction(0)
                st = pref
                residual = residual - st * count
            fixed_sites.append({"element": element, "os": st, "count": count, "label": None})
            steps.append(f"{element}: assigned {st} (residual {residual} remaining)")
            if st.denominator != 1:
                warnings.append(f"Average oxidation state of {element} is {st}; the atoms are not all equivalent.")

    total = sum((s["os"] * s["count"] for s in fixed_sites), Fraction(0))
    if total != charge:
        return None
    check_parts = [
        f"{'' if s['count'] == 1 else s['count']}({s['os']})"
        for s in sorted(fixed_sites, key=lambda s: s["element"])
    ]
    steps.append(f"Check: {' + '.join(check_parts)} = {total} (species charge {charge})")
    return {
        "sites": fixed_sites,
        "steps": steps,
        "rules": list(dict.fromkeys(rules)),
        "warnings": warnings,
    }


def _template_sites_scaled(template: Dict[str, Any], multiplier: int) -> List[Dict[str, Any]]:
    return [
        {"element": s["element"], "os": s["os"], "count": s["count"] * multiplier, "label": s.get("label")}
        for s in template["sites"]
    ]


def _sequence_candidates(items: List[Dict[str, Any]], mult: int = 1, limit: int = 300) -> List[Dict[str, Any]]:
    results: List[Dict[str, Any]] = []

    def rec(idx: int, fixed: List[Dict[str, Any]], raw: Dict[str, int]) -> None:
        if len(results) >= limit:
            return
        if idx >= len(items):
            results.append({"fixed": list(fixed), "raw": _clone_counts(raw)})
            return
        item = items[idx]
        if item["type"] == "group":
            inner_counts = _count_items(item["items"])
            key = _elements_key(inner_counts)
            for t in TEMPLATES_BY_KEY.get(key, []):
                sites = _template_sites_scaled(t, item["count"] * mult)
                rec(idx + 1, fixed + sites, raw)
            flat = _sequence_candidates(item["items"], mult * item["count"], limit - len(results))
            for c in flat:
                rec(idx + 1, fixed + c["fixed"], _add_counts(_clone_counts(raw), c["raw"]))
            return
        slices = []
        counts: Dict[str, int] = {}
        j = idx
        while j < len(items) and items[j]["type"] == "element":
            el = items[j]["symbol"]
            counts = {**counts, el: counts.get(el, 0) + items[j]["count"]}
            key = _elements_key(counts)
            if key in TEMPLATES_BY_KEY:
                slices.append((j + 1, key))
            j += 1
        slices.sort(key=lambda x: -x[0])
        for end, key in slices:
            for t in TEMPLATES_BY_KEY[key]:
                sites = _template_sites_scaled(t, mult)
                rec(end, fixed + sites, raw)
        new_raw = _clone_counts(raw)
        sym = item["symbol"]
        new_raw[sym] = new_raw.get(sym, 0) + item["count"] * mult
        rec(idx + 1, fixed, new_raw)

    rec(0, [], {})
    return results


# ---------------------------------------------------------------------------
# Organic condensed-formula tokenizer
# ---------------------------------------------------------------------------

ORGANIC_TOKEN_SPECS: Dict[str, Dict[str, Any]] = {
    "COOH": {"atoms": [("C", 1), ("O", 2), ("H", 1)], "slots": 1, "left": "C", "right": "C"},
    "COO": {"atoms": [("C", 1), ("O", 2)], "slots": 2, "left": "C", "right": "O"},
    "CHO": {"atoms": [("C", 1), ("O", 1), ("H", 1)], "slots": 1, "left": "C", "right": "C"},
    "SO3H": {"atoms": [("S", 1), ("O", 3), ("H", 1)], "slots": 1, "left": "S", "right": "S"},
    "NO2": {"atoms": [("N", 1), ("O", 2)], "slots": 1, "left": "N", "right": "N"},
    "CH4": {"atoms": [("C", 1), ("H", 4)], "slots": 0, "left": "C", "right": "C"},
    "CH3": {"atoms": [("C", 1), ("H", 3)], "slots": 1, "left": "C", "right": "C"},
    "CH2": {"atoms": [("C", 1), ("H", 2)], "slots": 2, "left": "C", "right": "C"},
    "CH": {"atoms": [("C", 1), ("H", 1)], "slots": 3, "left": "C", "right": "C"},
    "NH3": {"atoms": [("N", 1), ("H", 3)], "slots": 1, "left": "N", "right": "N"},
    "NH2": {"atoms": [("N", 1), ("H", 2)], "slots": 1, "left": "N", "right": "N"},
    "NH": {"atoms": [("N", 1), ("H", 1)], "slots": 2, "left": "N", "right": "N"},
    "CN": {"atoms": [("C", 1), ("N", 1)], "slots": 1, "left": "C", "right": "C"},
    "CO": {"atoms": [("C", 1), ("O", 1)], "slots": 2, "left": "C", "right": "C"},
    "OH": {"atoms": [("O", 1), ("H", 1)], "slots": 1, "left": "O", "right": "O"},
    "SH": {"atoms": [("S", 1), ("H", 1)], "slots": 1, "left": "S", "right": "S"},
    "Cl": {"atoms": [("Cl", 1)], "slots": 1, "left": "Cl", "right": "Cl"},
    "Br": {"atoms": [("Br", 1)], "slots": 1, "left": "Br", "right": "Br"},
    "O": {"atoms": [("O", 1)], "slots": 2, "left": "O", "right": "O"},
    "N": {"atoms": [("N", 1)], "slots": 3, "left": "N", "right": "N"},
    "S": {"atoms": [("S", 1)], "slots": 2, "left": "S", "right": "S"},
    "I": {"atoms": [("I", 1)], "slots": 1, "left": "I", "right": "I"},
    "F": {"atoms": [("F", 1)], "slots": 1, "left": "F", "right": "F"},
    "C": {"atoms": [("C", 1)], "slots": 4, "left": "C", "right": "C"},
    "H": {"atoms": [("H", 1)], "slots": 1, "left": "H", "right": "H"},
}
ORGANIC_TOKEN_NAMES = sorted(ORGANIC_TOKEN_SPECS, key=lambda x: (-len(x), x))
ORGANIC_TOKEN_RE = re.compile("^(?:" + "|".join(re.escape(x) for x in ORGANIC_TOKEN_NAMES) + ")")


def _contrib_to_carbon(el: Optional[str]) -> int:
    if el is None:
        return 0
    if el == "H":
        return -1
    if el == "C":
        return 0
    if el in ("O", "N", "S", "F", "Cl", "Br", "I"):
        return 1
    return 0


def _organic_atom_states(token: str, left_el: Optional[str], right_el: Optional[str]) -> Optional[List[Dict[str, Any]]]:
    out: List[Dict[str, Any]] = []

    def push(element: str, os_: Any, count: int = 1, label: Optional[str] = None) -> None:
        out.append({"element": element, "os": to_frac(os_), "count": count, "label": label})

    if token == "CH3":
        push("C", -3 + _contrib_to_carbon(left_el) + _contrib_to_carbon(right_el), 1, "CH3")
        push("H", 1, 3)
    elif token == "CH2":
        push("C", -2 + _contrib_to_carbon(left_el) + _contrib_to_carbon(right_el), 1, "CH2")
        push("H", 1, 2)
    elif token == "CH":
        push("C", -1 + _contrib_to_carbon(left_el) + _contrib_to_carbon(right_el), 1, "CH")
        push("H", 1, 1)
    elif token == "CH4":
        if left_el or right_el:
            return None
        push("C", -4, 1, "CH4")
        push("H", 1, 4)
    elif token == "C":
        push("C", _contrib_to_carbon(left_el) + _contrib_to_carbon(right_el), 1, "C")
    elif token == "COOH":
        push("C", 3 + _contrib_to_carbon(left_el) + _contrib_to_carbon(right_el), 1, "COOH")
        push("O", -2, 1)
        push("O", -2, 1, "O-H")
        push("H", 1, 1)
    elif token == "CHO":
        push("C", 1 + _contrib_to_carbon(left_el) + _contrib_to_carbon(right_el), 1, "CHO")
        push("O", -2, 1)
        push("H", 1, 1)
    elif token == "CO":
        push("C", 2 + _contrib_to_carbon(left_el) + _contrib_to_carbon(right_el), 1, "CO")
        push("O", -2, 1)
    elif token == "COO":
        push("C", 3 + _contrib_to_carbon(left_el), 1, "COO")
        push("O", -2, 1)
        push("O", -2, 1, "O-C")
    elif token == "CN":
        push("C", 3 + _contrib_to_carbon(left_el) + _contrib_to_carbon(right_el), 1, "CN")
        push("N", -3, 1)
    elif token == "NO2":
        push("N", 3, 1, "NO2")
        push("O", -2, 2)
    elif token == "SO3H":
        push("S", 4, 1, "SO3H")
        push("O", -2, 3)
        push("H", 1, 1)
    elif token == "OH":
        push("O", -2, 1)
        push("H", 1, 1)
    elif token == "O":
        peroxide = left_el == "O" or right_el == "O"
        push("O", -1 if peroxide else -2, 1, "peroxide O" if peroxide else None)
    elif token == "NH3":
        push("N", -3, 1)
        push("H", 1, 3)
    elif token == "NH2":
        push("N", -3, 1)
        push("H", 1, 2)
    elif token == "NH":
        push("N", -3, 1)
        push("H", 1, 1)
    elif token == "N":
        push("N", -3, 1)
    elif token == "SH":
        push("S", -2, 1)
        push("H", 1, 1)
    elif token == "S":
        push("S", -2, 1)
    elif token == "Cl":
        push("Cl", -1, 1)
    elif token == "Br":
        push("Br", -1, 1)
    elif token == "I":
        push("I", -1, 1)
    elif token == "F":
        push("F", -1, 1)
    elif token == "H":
        push("H", 1, 1)
    else:
        return None
    return out


def _try_organic_tokenizer(text: str, elements: Dict[str, int], charge: Fraction) -> Optional[Dict[str, Any]]:
    key = re.sub(r"[\s-]", "", text)
    if key in ORGANIC_ALIASES:
        key = ORGANIC_ALIASES[key]
    allowed = {"C", "H", "O", "N", "S", "F", "Cl", "Br", "I"}
    if not all(k in allowed for k in elements):
        return None
    if "C" not in elements:
        return None
    tokens: List[str] = []
    i = 0
    while i < len(key):
        m = ORGANIC_TOKEN_RE.match(key[i:])
        if not m:
            return None
        tokens.append(m.group(0))
        i += len(m.group(0))
    if not tokens:
        return None
    check_counts: Dict[str, int] = {}
    for t in tokens:
        for el, n in ORGANIC_TOKEN_SPECS[t]["atoms"]:
            check_counts[el] = check_counts.get(el, 0) + n
    if _elements_key(check_counts) != _elements_key(elements):
        return None
    sites: List[Dict[str, Any]] = []
    for idx, t in enumerate(tokens):
        spec = ORGANIC_TOKEN_SPECS[t]
        n_left = 1 if idx > 0 else 0
        n_right = 1 if idx < len(tokens) - 1 else 0
        if n_left + n_right > spec["slots"]:
            return None
        left_el = ORGANIC_TOKEN_SPECS[tokens[idx - 1]]["right"] if idx > 0 else None
        right_el = ORGANIC_TOKEN_SPECS[tokens[idx + 1]]["left"] if idx < len(tokens) - 1 else None
        atoms = _organic_atom_states(t, left_el, right_el)
        if atoms is None:
            return None
        sites.extend(atoms)
    total = sum((s["os"] * s["count"] for s in sites), Fraction(0))
    if total != charge:
        return None
    return {"sites": sites, "tokens": tokens, "expanded": key}


def _solve_homonuclear(elements: Dict[str, int], charge: Fraction) -> Optional[Dict[str, Any]]:
    keys = list(elements.keys())
    if len(keys) != 1:
        return None
    el = keys[0]
    count = elements[el]
    os_ = charge / count
    return {
        "sites": [{"element": el, "os": os_, "count": count, "label": None}],
        "steps": [
            f"Only one element ({el}); oxidation state = charge / atoms = {charge} / {count} = {os_}."
        ],
        "rules": ["homonuclear species: oxidation state = total charge / atom count"],
        "warnings": [] if os_.denominator == 1 else [f"Fractional average oxidation state for {el} ({os_})."],
    }


def _solve_special_sites(sites: List[Dict[str, Any]], charge: Fraction, label: str) -> Optional[Dict[str, Any]]:
    total = sum((s["os"] * s["count"] for s in sites), Fraction(0))
    if total != charge:
        return None
    return {
        "sites": [dict(s) for s in sites],
        "steps": [f"Assigned using {label}.", f"Check: sum = {total} (species charge {charge})."],
        "rules": [label],
        "warnings": [],
    }


def _solve_component(comp_items: List[Dict[str, Any]], charge: Fraction, comp_text: str) -> Dict[str, Any]:
    elements = _count_items(comp_items)
    keys = list(elements.keys())
    if not keys:
        raise ValueError("No atoms in formula")
    homo = _solve_homonuclear(elements, charge)
    if homo:
        return {**homo, "elements": elements}
    if all(k not in NONMETAL_OR_METALLOID for k in keys):
        sites = [{"element": el, "os": Fraction(0), "count": elements[el], "label": "alloy"} for el in keys]
        return {
            "sites": sites,
            "steps": ["All elements are metals: treated as a metallic alloy with formal oxidation state 0."],
            "rules": ["intermetallic alloy: formal oxidation state 0"],
            "warnings": ["Alloy/intermetallic compound: oxidation states are formal and not chemically well-defined."],
            "elements": elements,
        }
    key = _elements_key(elements)
    if key in SPECIAL_BY_KEY:
        sp = SPECIAL_BY_KEY[key]
        solved = _solve_special_sites([dict(s) for s in sp["sites"]], charge, f"special species table: {sp['name']}")
        if solved:
            if sp.get("note"):
                solved["warnings"].append(sp["note"])
            return {**solved, "elements": elements}
    organic_key = re.sub(r"[\s-]", "", str(comp_text or ""))
    if organic_key in ORGANIC_FIXED_BY_KEY:
        sp = ORGANIC_FIXED_BY_KEY[organic_key]
        solved = _solve_special_sites([dict(s) for s in sp["sites"]], charge, f"organic structure: {sp['name']}")
        if solved:
            return {**solved, "elements": elements}
    org = _try_organic_tokenizer(str(comp_text or ""), elements, charge)
    if org:
        return {
            "sites": org["sites"],
            "steps": [
                f"Parsed condensed organic structure {org['expanded']}.",
                "Carbon oxidation states follow bond polarity (C-H -1, C-heteroatom +1).",
            ],
            "rules": ["organic condensed structure"],
            "warnings": [],
            "elements": elements,
        }
    candidates = _sequence_candidates(comp_items, 1)
    for cand in candidates:
        solved = _solve_raw_candidate(cand, charge, elements)
        if solved:
            if cand["fixed"]:
                solved["steps"].insert(
                    0,
                    f"Applied {len(cand['fixed'])} polyatomic-ion/ligand oxidation-state assignment{'s' if len(cand['fixed']) != 1 else ''}.",
                )
            return {**solved, "elements": elements}
    raw_only = {"fixed": [], "raw": _clone_counts(elements)}
    solved_raw = _solve_raw_candidate(raw_only, charge, elements)
    if solved_raw:
        return {**solved_raw, "elements": elements}
    raise ValueError(
        f"Cannot assign oxidation states for {comp_text} (charge {charge}): the formula and charge are inconsistent."
    )


def assign_oxidation_states(input_value: Any, options: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Assign oxidation states to every atom of a formula or ion."""
    parsed = parse_formula(input_value)
    if not parsed.get("ok"):
        return {"ok": False, "input": str(input_value if input_value is not None else ""), "error": parsed.get("error", "Invalid formula")}
    if parsed.get("isElectron"):
        return {
            "ok": True,
            "input": str(input_value if input_value is not None else ""),
            "formula": parsed["formula"],
            "charge": parsed["charge"],
            "elements": {},
            "oxidationStates": {},
            "oxidationStatesExact": {},
            "sites": [],
            "sum": {"computed": 0, "exact": "0", "charge": parsed["charge"], "ok": True},
            "steps": ["Electron: no atoms; charge -1."],
            "rules": ["electron"],
            "warnings": [],
        }
    # Re-parse strictly to keep the exact Fraction charge.
    try:
        strict = parse_formula_strict(input_value)
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "input": str(input_value if input_value is not None else ""), "error": str(exc)}
    try:
        all_sites: List[Dict[str, Any]] = []
        all_steps: List[str] = []
        all_rules: List[str] = []
        all_warnings: List[str] = []
        elements: Dict[str, int] = {}
        total_charge = strict["charge_fraction"]
        comps = strict["components"]
        for idx, comp in enumerate(comps):
            items = _scale_items(comp["items"], comp["multiplier"])
            charge_for_comp = total_charge if idx == 0 else Fraction(0)
            solved = _solve_component(items, charge_for_comp, comp["text"])
            _add_counts(elements, solved["elements"], 1)
            all_sites.extend(solved["sites"])
            all_steps.extend(solved["steps"])
            all_rules.extend(solved["rules"])
            all_warnings.extend(solved["warnings"])
        result = _sites_to_result(
            all_sites,
            elements,
            total_charge,
            {
                "input": str(input_value if input_value is not None else ""),
                "formula": strict["formula"],
                "body": strict["body"],
                "charge": strict["charge"],
                "elements": elements,
                "steps": all_steps,
                "rules": list(dict.fromkeys(all_rules)),
                "warnings": list(dict.fromkeys(all_warnings)),
                "dataVersion": REFERENCE["version"],
            },
        )
        if not result["sum"]["ok"]:
            return {"ok": False, "input": str(input_value if input_value is not None else ""), "error": "Internal oxidation-state sum check failed."}
        return result
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "input": str(input_value if input_value is not None else ""), "error": str(exc)}


# ---------------------------------------------------------------------------
# Equation parsing and exact linear balancing
# ---------------------------------------------------------------------------

ARROW_RE = re.compile(r"(<=>|<->|<--|-->|<=|=>|->|<-|⇌|⇄|→|←|↔|⇒|⇐|⟺|⟹|=)")


def _split_side_text(side: Any) -> List[str]:
    s = str(side if side is not None else "").strip()
    if not s:
        return []
    sep_re = re.compile(r"\s+\+\s+|\s*\+\s*(?=[A-Z0-9(\[·])(?!(?:\((?:s|l|g|aq|cr|am)\)))")
    parts: List[str] = []
    last = 0
    for m in sep_re.finditer(s):
        piece = s[last:m.start()].strip()
        if piece:
            parts.append(piece)
        last = m.end()
    tail = s[last:].strip()
    if tail:
        parts.append(tail)
    return parts


def _parse_species_list(side_text: str) -> List[Dict[str, Any]]:
    species = []
    for part in _split_side_text(side_text):
        parsed = parse_formula_strict(part)
        formula = parsed["formula"] + (f"({parsed['state']})" if parsed.get("state") else "")
        species.append({
            "raw": part,
            "formula": formula,
            "parsed": parsed,
            "coeff": to_frac(parsed["coefficient"]),
        })
    return species


def parse_equation_strict(input_value: Any) -> Dict[str, Any]:
    original = str(input_value if input_value is not None else "").strip()
    text = normalize_chem_text(original)
    if not text:
        raise ValueError("Empty equation")
    m = ARROW_RE.search(text)
    if not m:
        raise ValueError('No reaction arrow found. Use e.g. "H2 + O2 -> H2O".')
    arrow = m.group(1)
    left_text = text[:m.start()].strip()
    right_text = text[m.end():].strip()
    above = None
    below = None

    def read_bracket() -> Optional[str]:
        nonlocal right_text
        if not right_text.startswith("["):
            return None
        depth = 0
        for j, ch in enumerate(right_text):
            if ch == "[":
                depth += 1
            elif ch == "]":
                depth -= 1
                if depth == 0:
                    val = right_text[1:j]
                    right_text = right_text[j + 1:].strip()
                    return val
        return None

    above = read_bracket()
    if above is not None:
        below = read_bracket()
    if not left_text or not right_text:
        raise ValueError("Both sides of the reaction must contain at least one species.")
    left = _parse_species_list(left_text)
    right = _parse_species_list(right_text)
    if not left or not right:
        raise ValueError("Both sides of the reaction must contain at least one species.")
    return {
        "ok": True,
        "raw": original,
        "text": text,
        "arrow": arrow,
        "above": above,
        "below": below,
        "leftText": left_text,
        "rightText": right_text,
        "left": left,
        "right": right,
    }


def parse_equation(input_value: Any) -> Dict[str, Any]:
    try:
        return parse_equation_strict(input_value)
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "raw": str(input_value if input_value is not None else ""), "error": str(exc)}


def _rref(matrix: List[List[Fraction]], cols: int) -> Tuple[List[List[Fraction]], List[int]]:
    R = [[to_frac(v) for v in row] for row in matrix]
    rows = len(R)
    pivots: List[int] = []
    row = 0
    for col in range(cols):
        if row >= rows:
            break
        sel = -1
        for r in range(row, rows):
            if R[r][col] != 0:
                sel = r
                break
        if sel == -1:
            continue
        R[row], R[sel] = R[sel], R[row]
        pv = R[row][col]
        R[row] = [v / pv for v in R[row]]
        for r in range(rows):
            if r != row and R[r][col] != 0:
                f = R[r][col]
                R[r] = [a - f * b for a, b in zip(R[r], R[row])]
        pivots.append(col)
        row += 1
    return R, pivots


def _nullspace_basis(matrix: List[List[Fraction]], cols: int) -> Tuple[List[List[Fraction]], List[int]]:
    R, pivots = _rref(matrix, cols)
    pivot_set = set(pivots)
    free = [c for c in range(cols) if c not in pivot_set]
    basis = []
    for fc in free:
        vec = [Fraction(0) for _ in range(cols)]
        vec[fc] = Fraction(1)
        for pi, pc in enumerate(pivots):
            vec[pc] = -R[pi][fc]
        basis.append(vec)
    return basis, free


def _integer_vector(vec: List[Fraction]) -> List[int]:
    L = 1
    for x in vec:
        L = _big_lcm(L, x.denominator)
    ints = [int(x * L) for x in vec]
    if all(v < 0 for v in ints):
        ints = [-v for v in ints]
    g = 0
    for v in ints:
        from math import gcd

        g = gcd(g, abs(v))
    if g == 0:
        g = 1
    return [v // g for v in ints]


def _species_display_order(items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    def rank(f: str) -> int:
        if f == "H2O":
            return 1
        if f in ("H^+", "OH^-"):
            return 2
        if f == "e^-":
            return 3
        return 0

    return sorted(enumerate(items), key=lambda pair: (rank(pair[1]["formula"]), pair[0]))  # type: ignore[return-value]


def _format_side_list(items: List[Dict[str, Any]]) -> str:
    ordered = [s for _, s in _species_display_order(items)]
    out = []
    for s in ordered:
        c = s["coeff"]
        c_str = "" if c == 1 else str(c)
        out.append(f"{c_str}{s['formula']}")
    return " + ".join(out)


def _format_equation_sides(left: List[Dict[str, Any]], right: List[Dict[str, Any]], arrow: str = "->") -> str:
    return f"{_format_side_list(left)} {arrow} {_format_side_list(right)}"


def _balance_atoms_and_charge(species_left: List[Dict[str, Any]], species_right: List[Dict[str, Any]]) -> Dict[str, Any]:
    atoms: Dict[str, Dict[str, Fraction]] = {}
    left_charge = Fraction(0)
    right_charge = Fraction(0)
    for s in species_left:
        for el, n in s["parsed"]["elements"].items():
            atoms.setdefault(el, {"left": Fraction(0), "right": Fraction(0)})
            atoms[el]["left"] += n * s["coeff"]
        left_charge += s["parsed"]["charge_fraction"] * s["coeff"]
    for s in species_right:
        for el, n in s["parsed"]["elements"].items():
            atoms.setdefault(el, {"left": Fraction(0), "right": Fraction(0)})
            atoms[el]["right"] += n * s["coeff"]
        right_charge += s["parsed"]["charge_fraction"] * s["coeff"]
    atoms_ok = True
    report: Dict[str, Dict[str, Any]] = {}
    for el in sorted(atoms):
        a = atoms[el]
        ok = a["left"] == a["right"]
        if not ok:
            atoms_ok = False
        report[el] = {"left": frac_json(a["left"]), "right": frac_json(a["right"]), "ok": ok}
    return {
        "atoms": report,
        "atomsOk": atoms_ok,
        "charge": {
            "left": frac_json(left_charge),
            "right": frac_json(right_charge),
            "leftExact": str(left_charge),
            "rightExact": str(right_charge),
            "ok": left_charge == right_charge,
        },
        "ok": atoms_ok and left_charge == right_charge,
    }


def half_reaction_candidate(input_value: Any, medium: Optional[str] = None) -> Optional[List[Tuple[str, str, Fraction]]]:
    """Species-level coefficients from the paired half-reaction balance of an equation.

    Returns ``(side, signature, coefficient)`` triples for the oxidation and
    reduction half-reactions combined in the smallest electron ratio, or
    ``None`` when the equation cannot be split into one such pair.
    """
    try:
        norm_text = normalize_chem_text(input_value)
        chosen_medium = str(medium or "").lower()
        if chosen_medium not in ("acidic", "basic"):
            chosen_medium = (
                "basic"
                if re.search(r"(?:^|[^A-Za-z])OH\^?-", norm_text)
                and not re.search(r"(?:^|[^A-Za-z])H\^?\+", norm_text)
                else "acidic"
            )
        result = _try_half_reaction_balance(input_value, chosen_medium)
        if not result.get("ok"):
            return None
        parsed = parse_equation_strict(result["equation"])
        out: List[Tuple[str, str, Fraction]] = []
        for side, species in (("left", parsed["left"]), ("right", parsed["right"])):
            for s in species:
                out.append((
                    side,
                    species_signature(s["parsed"]["elements"], s["parsed"]["charge_fraction"]),
                    s["coeff"],
                ))
        return out
    except Exception:  # noqa: BLE001
        return None


def balance_chemical_equation(input_value: Any) -> Dict[str, Any]:
    """Balance a complete chemical equation exactly (atoms and charge)."""
    parsed = parse_equation(input_value)
    if not parsed.get("ok"):
        return {"ok": False, "input": str(input_value if input_value is not None else ""), "error": parsed.get("error", "Invalid equation")}
    try:
        reactants = parsed["left"]
        products = parsed["right"]
        species = reactants + products
        columns = len(species)
        parsed_formulas = [s["parsed"] for s in species]
        element_set = set()
        for p in parsed_formulas:
            element_set.update(p["elements"].keys())
        elements = sorted(element_set)
        charged = any(p["charge_fraction"] != 0 for p in parsed_formulas)
        rows = len(elements) + (1 if charged else 0)
        if rows == 0:
            raise ValueError("Could not parse any elements from the reaction.")
        matrix = [[Fraction(0) for _ in range(columns)] for _ in range(rows)]
        for r, el in enumerate(elements):
            for c, p in enumerate(parsed_formulas):
                sign = -1 if c < len(reactants) else 1
                matrix[r][c] = Fraction((p["elements"].get(el, 0) or 0) * sign)
        if charged:
            for c, p in enumerate(parsed_formulas):
                sign = -1 if c < len(reactants) else 1
                matrix[rows - 1][c] = p["charge_fraction"] * sign
        targets = [
            ("left" if c < len(reactants) else "right",
             species_signature(parsed_formulas[c]["elements"], parsed_formulas[c]["charge_fraction"]))
            for c in range(columns)
        ]
        preferred = []
        candidate = half_reaction_candidate(input_value)
        if candidate:
            aligned = align_preferred(candidate, targets)
            if aligned is not None:
                preferred.append(aligned)
        chosen = choose_balance(matrix, max_alternatives=4, preferred=preferred)
        if not chosen.get("ok"):
            if chosen.get("code") == "no_nullspace":
                raise ValueError("This reaction has no non-trivial balanced solution (no nullspace).")
            raise ValueError("No strictly positive integer coefficients found for this reaction.")
        coeffs = [int(v) for v in chosen["coefficients"]]
        left_out = [
            {"formula": s["formula"], "parsed": s["parsed"], "coeff": to_frac(coeffs[i])}
            for i, s in enumerate(reactants)
        ]
        right_out = [
            {"formula": s["formula"], "parsed": s["parsed"], "coeff": to_frac(coeffs[len(reactants) + i])}
            for i, s in enumerate(products)
        ]
        arrow_conditions = parsed["arrow"]
        if parsed.get("above") is not None:
            arrow_conditions += f"[{parsed['above']}]"
        if parsed.get("below") is not None:
            arrow_conditions += f"[{parsed['below']}]"

        def equation_for(coeff_values: List[int]) -> str:
            left_items = [
                {"formula": s["formula"], "parsed": s["parsed"], "coeff": to_frac(coeff_values[i])}
                for i, s in enumerate(reactants)
            ]
            right_items = [
                {"formula": s["formula"], "parsed": s["parsed"], "coeff": to_frac(coeff_values[len(reactants) + i])}
                for i, s in enumerate(products)
            ]
            return _format_equation_sides(left_items, right_items, arrow_conditions)

        equation = equation_for(coeffs)
        alternative_coefficients = [list(c) for c in chosen["alternatives"]]
        alternative_equations = [equation_for(c) for c in alternative_coefficients]
        check = _balance_atoms_and_charge(left_out, right_out)
        if not check["ok"]:
            raise ValueError("Internal balance verification failed.")
        steps = [
            "Assign unknown coefficients to each species.",
            "Write one atom-conservation equation per element, plus charge conservation if ionic.",
            "Row-reduce the composition matrix and choose the smallest positive integer nullspace vector.",
        ]
        if chosen["underdetermined"]:
            if chosen["selection_rule"] == "half-reaction-preference":
                steps.append(
                    f"The reaction is underdetermined ({chosen['degrees_of_freedom']} independent balances); "
                    "the balance from the paired half-reactions was selected."
                )
            else:
                steps.append(
                    f"The reaction is underdetermined ({chosen['degrees_of_freedom']} independent balances); "
                    "the preferred stoichiometry has the smallest total number of formula units."
                )
            if alternative_equations:
                steps.append("Other valid balances: " + "; ".join(alternative_equations))
        steps.append("Coefficients: " + ", ".join(f"{s['formula']}: {coeffs[i]}" for i, s in enumerate(species)))
        steps.append("Verify atom and charge conservation.")
        return {
            "ok": True,
            "input": str(input_value if input_value is not None else ""),
            "reactants": [s["formula"] for s in reactants],
            "products": [s["formula"] for s in products],
            "coefficients": coeffs,
            "reactantCoefficients": coeffs[:len(reactants)],
            "productCoefficients": coeffs[len(reactants):],
            "equation": equation,
            "balanced": equation,
            "latex": "\\ce{" + equation + "}",
            "elements": elements,
            "charged": charged,
            "verified": check["ok"],
            "atoms": check["atoms"],
            "charge": check["charge"],
            "underdetermined": chosen["underdetermined"],
            "degreesOfFreedom": chosen["degrees_of_freedom"],
            "alternatives": alternative_equations,
            "alternativeCoefficients": alternative_coefficients,
            "selectionRule": chosen["selection_rule"],
            "steps": steps,
        }
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "input": str(input_value if input_value is not None else ""), "error": str(exc)}


def _pair_element_transitions(element: str, left_entries: List[Dict[str, Any]], right_entries: List[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], Fraction, Fraction]:
    def prep(entries: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        out = []
        for e in entries:
            if e["count"] > 0:
                out.append({**e, "rem": e["count"]})
        out.sort(key=lambda e: (e["os"], e["species"]))
        return out

    L = prep(left_entries)
    R = prep(right_entries)
    transitions: List[Dict[str, Any]] = []
    i = 0
    j = 0
    while i < len(L) and j < len(R):
        q = L[i]["rem"] if L[i]["rem"] <= R[j]["rem"] else R[j]["rem"]
        if q > 0:
            diff = R[j]["os"] - L[i]["os"]
            if diff != 0:
                transitions.append({
                    "element": element,
                    "from": L[i]["os"],
                    "to": R[j]["os"],
                    "count": q,
                    "deltaPerAtom": diff,
                    "electrons": q * abs(diff),
                    "type": "oxidation" if diff > 0 else "reduction",
                    "reactantSpecies": L[i]["species"],
                    "productSpecies": R[j]["species"],
                })
            L[i]["rem"] -= q
            R[j]["rem"] -= q
        if L[i]["rem"] == 0:
            i += 1
        if R[j]["rem"] == 0:
            j += 1
    unmatched_left = sum((e["rem"] for e in L[i:]), Fraction(0))
    unmatched_right = sum((e["rem"] for e in R[j:]), Fraction(0))
    return transitions, unmatched_left, unmatched_right


def _aggregate_transitions(transitions: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    agg: Dict[Tuple[str, str, str, str, str, str], Dict[str, Any]] = {}
    for t in transitions:
        key = (t["element"], str(t["from"]), str(t["to"]), t["type"], t["reactantSpecies"], t["productSpecies"])
        if key not in agg:
            agg[key] = {**t, "count": Fraction(0), "electrons": Fraction(0)}
        e = agg[key]
        e["count"] += t["count"]
        e["electrons"] += t["electrons"]
    out = list(agg.values())
    out.sort(key=lambda t: (t["element"], t["from"]))
    return out


def analyze_redox(input_value: Any) -> Dict[str, Any]:
    """Analyse a balanced (or as-written) reaction for oxidation/reduction."""
    parsed = parse_equation(input_value)
    if not parsed.get("ok"):
        return {"ok": False, "input": str(input_value if input_value is not None else ""), "error": parsed.get("error", "Invalid equation")}
    try:
        cache: Dict[str, Dict[str, Any]] = {}

        def ox_state(formula: str) -> Dict[str, Any]:
            if formula not in cache:
                cache[formula] = assign_oxidation_states(formula)
            return cache[formula]

        def describe(s: Dict[str, Any]) -> Dict[str, Any]:
            ox = ox_state(s["formula"])
            if not ox.get("ok"):
                raise ValueError(f"Cannot assign oxidation states for {s['formula']}: {ox.get('error')}")
            return {
                "formula": s["formula"],
                "coefficient": frac_json(s["coeff"]),
                "coefficientExact": str(s["coeff"]),
                "charge": s["parsed"]["charge"],
                "elements": s["parsed"]["elements"],
                "oxidationStates": ox["oxidationStates"],
                "oxidationStatesExact": ox["oxidationStatesExact"],
                "sites": ox["sites"],
                "_ox": ox,
                "_parsed": s["parsed"],
                "_coeff": s["coeff"],
            }

        reactants = [describe(s) for s in parsed["left"]]
        products = [describe(s) for s in parsed["right"]]
        check = _balance_atoms_and_charge(
            [{"formula": r["formula"], "parsed": r["_parsed"], "coeff": r["_coeff"]} for r in reactants],
            [{"formula": r["formula"], "parsed": r["_parsed"], "coeff": r["_coeff"]} for r in products],
        )
        left_by_el: Dict[str, List[Dict[str, Any]]] = {}
        right_by_el: Dict[str, List[Dict[str, Any]]] = {}
        for sp in reactants:
            for site in sp["_ox"]["sites"]:
                left_by_el.setdefault(site["element"], []).append({
                    "os": to_frac(site["exact"]),
                    "count": to_frac(site["count"]) * sp["_coeff"],
                    "species": sp["formula"],
                })
        for sp in products:
            for site in sp["_ox"]["sites"]:
                right_by_el.setdefault(site["element"], []).append({
                    "os": to_frac(site["exact"]),
                    "count": to_frac(site["count"]) * sp["_coeff"],
                    "species": sp["formula"],
                })
        elements = sorted(set(left_by_el) | set(right_by_el))
        all_transitions: List[Dict[str, Any]] = []
        unmatched: Dict[str, Dict[str, str]] = {}
        for el in elements:
            trs, ul, ur = _pair_element_transitions(el, left_by_el.get(el, []), right_by_el.get(el, []))
            all_transitions.extend(trs)
            if ul != 0 or ur != 0:
                unmatched[el] = {"left": str(ul), "right": str(ur)}
        transitions = _aggregate_transitions(all_transitions)
        lost = sum((t["electrons"] for t in transitions if t["type"] == "oxidation"), Fraction(0))
        gained = sum((t["electrons"] for t in transitions if t["type"] == "reduction"), Fraction(0))
        element_map: Dict[str, Dict[str, Any]] = {}
        for t in transitions:
            if t["element"] not in element_map:
                element_map[t["element"]] = {
                    "element": t["element"],
                    "oxidisedAtoms": Fraction(0),
                    "reducedAtoms": Fraction(0),
                    "electronsLost": Fraction(0),
                    "electronsGained": Fraction(0),
                    "transitions": [],
                }
            e = element_map[t["element"]]
            e["transitions"].append(t)
            if t["type"] == "oxidation":
                e["oxidisedAtoms"] += t["count"]
                e["electronsLost"] += t["electrons"]
            else:
                e["reducedAtoms"] += t["count"]
                e["electronsGained"] += t["electrons"]
        element_changes = []
        for e in element_map.values():
            both = e["oxidisedAtoms"] > 0 and e["reducedAtoms"] > 0
            element_changes.append({
                "element": e["element"],
                "type": "both" if both else ("oxidation" if e["oxidisedAtoms"] > 0 else "reduction"),
                "oxidisedAtoms": frac_json(e["oxidisedAtoms"]),
                "reducedAtoms": frac_json(e["reducedAtoms"]),
                "electronsLost": frac_json(e["electronsLost"]),
                "electronsGained": frac_json(e["electronsGained"]),
                "transitions": [
                    {
                        "from": frac_json(t["from"]),
                        "to": frac_json(t["to"]),
                        "exactFrom": str(t["from"]),
                        "exactTo": str(t["to"]),
                        "atoms": frac_json(t["count"]),
                        "atomsExact": str(t["count"]),
                        "electrons": frac_json(t["electrons"]),
                        "electronsExact": str(t["electrons"]),
                        "type": t["type"],
                        "reactantSpecies": t["reactantSpecies"],
                        "productSpecies": t["productSpecies"],
                    }
                    for t in e["transitions"]
                ],
            })
        oxidised_elements = sorted(e["element"] for e in element_changes if e["type"] in ("oxidation", "both"))
        reduced_elements = sorted(e["element"] for e in element_changes if e["type"] in ("reduction", "both"))

        def agent_map(types: List[str]) -> List[Dict[str, Any]]:
            m: Dict[str, set] = {}
            for t in transitions:
                if t["type"] not in types:
                    continue
                m.setdefault(t["reactantSpecies"], set()).add(t["element"])
            return [
                {"formula": formula, "elements": sorted(els)}
                for formula, els in sorted(m.items(), key=lambda kv: kv[0])
            ]

        oxidising_agents = agent_map(["reduction"])
        reducing_agents = agent_map(["oxidation"])
        steps: List[str] = []
        for t in transitions:
            verb = "oxidation (loses electrons)" if t["type"] == "oxidation" else "reduction (gains electrons)"
            steps.append(
                f"{t['element']}: {t['from']} → {t['to']} ({verb}); "
                f"{t['count']} atom{'s' if t['count'] != 1 else ''}, {t['electrons']} e^-; "
                f"{t['reactantSpecies']} → {t['productSpecies']}"
            )
        if not transitions:
            steps.append("No element changes oxidation state: this is not a redox reaction.")
        else:
            steps.append(
                f"Electrons lost = {lost}; electrons gained = {gained}{' (balanced)' if lost == gained else ' (equation is not balanced)'}."
            )
            if reducing_agents:
                steps.append(f"Reducing agent{'s' if len(reducing_agents) != 1 else ''}: " + ", ".join(a["formula"] for a in reducing_agents))
            if oxidising_agents:
                steps.append(f"Oxidising agent{'s' if len(oxidising_agents) != 1 else ''}: " + ", ".join(a["formula"] for a in oxidising_agents))

        def public_species(sp: Dict[str, Any]) -> Dict[str, Any]:
            return {
                "formula": sp["formula"],
                "coefficient": sp["coefficient"],
                "coefficientExact": sp["coefficientExact"],
                "charge": sp["charge"],
                "elements": sp["elements"],
                "oxidationStates": sp["oxidationStates"],
                "oxidationStatesExact": sp["oxidationStatesExact"],
                "sites": sp["sites"],
            }

        return {
            "ok": True,
            "input": str(input_value if input_value is not None else ""),
            "equation": parsed["text"],
            "proof": {"atoms": check["atoms"], "charge": check["charge"]},
            "balanced": check["ok"],
            "isRedox": len(transitions) > 0,
            "reactants": [public_species(sp) for sp in reactants],
            "products": [public_species(sp) for sp in products],
            "transitions": [
                {
                    "element": t["element"],
                    "from": frac_json(t["from"]),
                    "to": frac_json(t["to"]),
                    "exactFrom": str(t["from"]),
                    "exactTo": str(t["to"]),
                    "atoms": frac_json(t["count"]),
                    "atomsExact": str(t["count"]),
                    "electrons": frac_json(t["electrons"]),
                    "electronsExact": str(t["electrons"]),
                    "type": t["type"],
                    "reactantSpecies": t["reactantSpecies"],
                    "productSpecies": t["productSpecies"],
                }
                for t in transitions
            ],
            "elementChanges": element_changes,
            "oxidisedElements": oxidised_elements,
            "reducedElements": reduced_elements,
            "oxidizedElements": oxidised_elements,
            "oxidisingAgents": oxidising_agents,
            "reducingAgents": reducing_agents,
            "oxidizingAgents": oxidising_agents,
            "electronsTransferred": frac_json(lost),
            "electronsTransferredExact": str(lost),
            "electronBalance": {
                "lost": frac_json(lost),
                "gained": frac_json(gained),
                "lostExact": str(lost),
                "gainedExact": str(gained),
                "balanced": lost == gained,
            },
            "unmatched": unmatched,
            "steps": steps,
        }
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "input": str(input_value if input_value is not None else ""), "error": str(exc)}


# ---------------------------------------------------------------------------
# Half-reactions and redox equation assembly
# ---------------------------------------------------------------------------

def _species_key_parsed(parsed: Dict[str, Any]) -> str:
    return f"{_elements_key(parsed['elements'])}|{parsed['charge_fraction']}"


def _is_electron_parsed(parsed: Dict[str, Any]) -> bool:
    return bool(parsed.get("isElectron"))


def _is_water_parsed(parsed: Dict[str, Any]) -> bool:
    return _elements_key(parsed["elements"]) == "H2O1" and parsed["charge_fraction"] == 0


def _is_proton_parsed(parsed: Dict[str, Any]) -> bool:
    return _elements_key(parsed["elements"]) == "H1" and parsed["charge_fraction"] == 1


def _is_hydroxide_parsed(parsed: Dict[str, Any]) -> bool:
    return _elements_key(parsed["elements"]) == "H1O1" and parsed["charge_fraction"] == -1


def _is_medium_species(parsed: Dict[str, Any]) -> bool:
    return (_is_electron_parsed(parsed) or _is_water_parsed(parsed)
            or _is_proton_parsed(parsed) or _is_hydroxide_parsed(parsed))


class _SpeciesList:
    def __init__(self) -> None:
        self.items: List[Dict[str, Any]] = []

    def add(self, formula: str, parsed: Dict[str, Any], coeff: Any) -> None:
        f = to_frac(coeff)
        if f == 0:
            return
        key = _species_key_parsed(parsed)
        for s in self.items:
            if _species_key_parsed(s["parsed"]) == key:
                s["coeff"] = s["coeff"] + f
                if s["coeff"] == 0:
                    self.items.remove(s)
                return
        self.items.append({"formula": formula, "parsed": parsed, "coeff": f})

    def clone(self) -> "_SpeciesList":
        out = _SpeciesList()
        for s in self.items:
            out.add(s["formula"], s["parsed"], s["coeff"])
        return out

    def find(self, parsed: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        key = _species_key_parsed(parsed)
        for s in self.items:
            if _species_key_parsed(s["parsed"]) == key:
                return s
        return None

    def remove(self, parsed: Dict[str, Any]) -> None:
        key = _species_key_parsed(parsed)
        self.items = [s for s in self.items if _species_key_parsed(s["parsed"]) != key]

    def total(self, element: str) -> Fraction:
        tot = Fraction(0)
        for s in self.items:
            n = s["parsed"]["elements"].get(element)
            if n:
                tot += s["coeff"] * n
        return tot

    def charge(self) -> Fraction:
        tot = Fraction(0)
        for s in self.items:
            tot += s["parsed"]["charge_fraction"] * s["coeff"]
        return tot

    def cancel_common(self, other: "_SpeciesList") -> None:
        for s in list(self.items):
            o = other.find(s["parsed"])
            if o:
                m = s["coeff"] if s["coeff"] <= o["coeff"] else o["coeff"]
                s["coeff"] = s["coeff"] - m
                o["coeff"] = o["coeff"] - m
        self.items = [s for s in self.items if s["coeff"] != 0]
        other.items = [s for s in other.items if s["coeff"] != 0]


def _simplify_lists(left: _SpeciesList, right: _SpeciesList) -> int:
    L = 1
    for s in left.items + right.items:
        L = _big_lcm(L, s["coeff"].denominator)
    from math import gcd

    g = 0
    for s in left.items + right.items:
        v = int(s["coeff"] * L)
        g = gcd(g, abs(v))
    if g == 0:
        g = 1
    for s in left.items + right.items:
        s["coeff"] = Fraction(int(s["coeff"] * L), g)
    return g


def _list_to_public(items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    ordered = [s for _, s in _species_display_order(items)]
    return [
        {
            "formula": s["formula"],
            "coefficient": frac_json(s["coeff"]),
            "coefficientExact": str(s["coeff"]),
        }
        for s in ordered
    ]


def _half_form_from_lists(left: _SpeciesList, right: _SpeciesList, arrow: str = "->") -> Dict[str, Any]:
    eq = _format_equation_sides(left.items, right.items, arrow)
    check = _balance_atoms_and_charge(left.items, right.items)
    return {
        "left": _list_to_public(left.items),
        "right": _list_to_public(right.items),
        "equation": eq,
        "latex": "\\ce{" + eq + "}",
        "atoms": check["atoms"],
        "charge": check["charge"],
        "verified": check["ok"],
    }


def _split_core_and_medium(side_species: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return [s for s in side_species if not _is_medium_species(s["parsed"])]


def balance_half_reaction(input_value: Any, options: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Balance a single half-reaction in acidic or basic medium."""
    options = options or {}
    try:
        text = input_value
        input_medium = None
        if isinstance(input_value, dict):
            if isinstance(input_value.get("equation"), str):
                text = input_value["equation"]
            elif isinstance(input_value.get("input"), str):
                text = input_value["input"]
            input_medium = input_value.get("medium")
        parsed = parse_equation_strict(text)
        medium_raw = str(options.get("medium") or input_medium or "").lower()
        if medium_raw:
            medium = medium_raw
        else:
            medium = (
                "basic"
                if re.search(r"(?:^|[^A-Za-z])OH\^?-", parsed["text"])
                and not re.search(r"(?:^|[^A-Za-z])H\^?\+", parsed["text"])
                else "acidic"
            )
        if medium not in ("acidic", "basic"):
            raise ValueError(f'Unknown medium: {options.get("medium")} (use "acidic" or "basic")')
        arrow = options.get("arrow") or "->"

        core_left = _split_core_and_medium(parsed["left"])
        core_right = _split_core_and_medium(parsed["right"])
        core = core_left + core_right
        if not core:
            raise ValueError("No redox-active species found in half-reaction.")
        element_set = set()
        for s in core:
            for el in s["parsed"]["elements"]:
                if el not in ("H", "O"):
                    element_set.add(el)
        elements = sorted(element_set)
        cols = len(core)
        matrix = [
            [Fraction((s["parsed"]["elements"].get(el, 0) or 0) * (-1 if idx < len(core_left) else 1)) for idx, s in enumerate(core)]
            for el in elements
        ]
        if not elements:
            if len(core_left) <= 1 and len(core_right) <= 1:
                coeff_vec = [Fraction(1) for _ in core]
            else:
                raise ValueError("Half-reaction is underdetermined (multiple independent redox species).")
        else:
            basis, _free = _nullspace_basis(matrix, cols)
            if not basis:
                raise ValueError("Half-reaction has no non-trivial balanced solution.")
            if len(basis) > 1:
                raise ValueError("Input is not a single half-reaction (more than one independent balance).")
            vec = basis[0]
            if all(x == 0 for x in vec):
                raise ValueError("Half-reaction has zero coefficients.")
            if all(x < 0 for x in vec):
                coeff_vec = [-x for x in vec]
            elif all(x > 0 for x in vec):
                coeff_vec = vec
            elif all(x <= 0 for x in vec):
                coeff_vec = [-x for x in vec]
            else:
                raise ValueError("Half-reaction requires mixed-sign coefficients; check the input sides.")
        L = 1
        for x in coeff_vec:
            L = _big_lcm(L, x.denominator)
        int_vec = [int(x * L) for x in coeff_vec]
        from math import gcd

        g = 0
        for v in int_vec:
            g = gcd(g, abs(v))
        if g == 0:
            g = 1
        int_vec = [v // g for v in int_vec]
        if all(v < 0 for v in int_vec):
            int_vec = [-v for v in int_vec]

        left = _SpeciesList()
        right = _SpeciesList()
        for idx, s in enumerate(core):
            target = left if idx < len(core_left) else right
            target.add(s["formula"], s["parsed"], Fraction(int_vec[idx]))

        water = parse_formula_strict("H2O")
        proton = parse_formula_strict("H^+")
        hydroxide = parse_formula_strict("OH^-")
        electron = parse_formula_strict("e^-")
        steps: List[str] = []

        left_o = left.total("O")
        right_o = right.total("O")
        if left_o > right_o:
            n = left_o - right_o
            right.add("H2O", water, n)
            steps.append(f"Balance O: add {n} H2O to the product side.")
        elif right_o > left_o:
            n = right_o - left_o
            left.add("H2O", water, n)
            steps.append(f"Balance O: add {n} H2O to the reactant side.")
        left_h = left.total("H")
        right_h = right.total("H")
        if left_h > right_h:
            n = left_h - right_h
            right.add("H^+", proton, n)
            steps.append(f"Balance H: add {n} H^+ to the product side.")
        elif right_h > left_h:
            n = right_h - left_h
            left.add("H^+", proton, n)
            steps.append(f"Balance H: add {n} H^+ to the reactant side.")
        left_q = left.charge()
        right_q = right.charge()
        if left_q > right_q:
            n = left_q - right_q
            left.add("e^-", electron, n)
            steps.append(f"Balance charge: add {n} e^- to the reactant side.")
        elif right_q > left_q:
            n = right_q - left_q
            right.add("e^-", electron, n)
            steps.append(f"Balance charge: add {n} e^- to the product side.")
        _simplify_lists(left, right)

        acidic_left = left.clone()
        acidic_right = right.clone()
        acidic_form = _half_form_from_lists(acidic_left, acidic_right, arrow)
        if not acidic_form["verified"]:
            raise ValueError(f"Internal acidic half-reaction verification failed: {acidic_form['equation']}")

        basic_left = acidic_left.clone()
        basic_right = acidic_right.clone()
        for side_list, other_list in ((basic_left, basic_right), (basic_right, basic_left)):
            p_entry = side_list.find(proton)
            if p_entry:
                c = p_entry["coeff"]
                side_list.remove(proton)
                side_list.add("H2O", water, c)
                other_list.add("OH^-", hydroxide, c)
                steps.append(f"Convert to basic medium: {c} H^+ + {c} OH^- -> {c} H2O.")
        basic_left.cancel_common(basic_right)
        _simplify_lists(basic_left, basic_right)
        basic_form = _half_form_from_lists(basic_left, basic_right, arrow)
        if not basic_form["verified"]:
            raise ValueError(f"Internal basic half-reaction verification failed: {basic_form['equation']}")

        chosen_left = basic_left if medium == "basic" else acidic_left
        chosen_right = basic_right if medium == "basic" else acidic_right
        chosen = basic_form if medium == "basic" else acidic_form
        electron_entry = chosen_left.find(electron) or chosen_right.find(electron)
        if not electron_entry:
            raise ValueError("Half-reaction does not transfer electrons.")
        electrons = electron_entry["coeff"]
        electron_side = "reactant" if chosen_left.find(electron) else "product"
        htype = "reduction" if electron_side == "reactant" else "oxidation"
        return {
            "ok": True,
            "input": str(text if text is not None else ""),
            "medium": medium,
            "type": htype,
            "electrons": frac_json(electrons),
            "electronsExact": str(electrons),
            "electronSide": electron_side,
            "equation": chosen["equation"],
            "latex": chosen["latex"],
            "left": chosen["left"],
            "right": chosen["right"],
            "acidic": acidic_form,
            "basic": basic_form,
            "atoms": chosen["atoms"],
            "charge": chosen["charge"],
            "verified": chosen["verified"],
            "steps": steps + [
                f"Medium: {medium}.",
                f"Half-reaction type: {htype}; {electrons} electron{'s' if electrons != 1 else ''} on the {electron_side} side.",
                "Verify atom and charge balance.",
            ],
            "dataVersion": REFERENCE["version"],
        }
    except Exception as exc:  # noqa: BLE001
        inp = ""
        if isinstance(input_value, dict):
            inp = str(input_value.get("equation") or input_value.get("input") or "")
        elif input_value is not None:
            inp = str(input_value)
        return {"ok": False, "input": inp, "error": str(exc)}


def _half_lists_from_form(form: Dict[str, Any]) -> Tuple[_SpeciesList, _SpeciesList]:
    def to_list(entries: List[Dict[str, Any]]) -> _SpeciesList:
        lst = _SpeciesList()
        for e in entries:
            parsed = parse_formula_strict(e["formula"])
            lst.add(e["formula"], parsed, to_frac(e["coefficient"]))
        return lst

    return to_list(form["left"]), to_list(form["right"])


def combine_half_reactions(oxidation_input: Any, reduction_input: Any, options: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Combine an oxidation and a reduction half-reaction."""
    options = options or {}
    try:
        medium_opt = options.get("medium") or "acidic"
        medium = str(medium_opt).lower()
        if medium not in ("acidic", "basic"):
            raise ValueError(f"Unknown medium: {medium_opt}")

        def run_half(x: Any) -> Dict[str, Any]:
            if isinstance(x, str):
                return balance_half_reaction(x, {"medium": medium})
            if isinstance(x, dict):
                if x.get("ok") and x.get("acidic") and x.get("basic"):
                    src = x.get("input") or x.get("equation")
                    return balance_half_reaction(src, {"medium": medium})
                if isinstance(x.get("equation"), str):
                    return balance_half_reaction(x["equation"], {"medium": medium})
            raise ValueError("Each half-reaction must be a string or a balance_half_reaction() result.")

        ox_half = run_half(oxidation_input)
        if not ox_half.get("ok"):
            raise ValueError(f"Oxidation half-reaction: {ox_half.get('error')}")
        red_half = run_half(reduction_input)
        if not red_half.get("ok"):
            raise ValueError(f"Reduction half-reaction: {red_half.get('error')}")
        if ox_half["type"] == "reduction" and red_half["type"] == "oxidation":
            ox_half, red_half = red_half, ox_half
        if ox_half["type"] != "oxidation" or red_half["type"] != "reduction":
            raise ValueError(f"Need one oxidation and one reduction half-reaction; got {ox_half['type']} and {red_half['type']}.")
        e_ox = to_frac(ox_half["electronsExact"])
        e_red = to_frac(red_half["electronsExact"])
        if e_ox.denominator != 1 or e_red.denominator != 1:
            raise ValueError("Half-reaction electron counts must be integers.")
        lcm = _big_lcm(int(e_ox), int(e_red))
        m_ox = lcm // int(e_ox)
        m_red = lcm // int(e_red)
        ox_form = ox_half["basic"] if medium == "basic" else ox_half["acidic"]
        red_form = red_half["basic"] if medium == "basic" else red_half["acidic"]
        ox_left, ox_right = _half_lists_from_form(ox_form)
        red_left, red_right = _half_lists_from_form(red_form)
        left = _SpeciesList()
        right = _SpeciesList()
        for s in ox_left.items:
            left.add(s["formula"], s["parsed"], s["coeff"] * m_ox)
        for s in ox_right.items:
            right.add(s["formula"], s["parsed"], s["coeff"] * m_ox)
        for s in red_left.items:
            left.add(s["formula"], s["parsed"], s["coeff"] * m_red)
        for s in red_right.items:
            right.add(s["formula"], s["parsed"], s["coeff"] * m_red)
        electron = parse_formula_strict("e^-")
        left.remove(electron)
        right.remove(electron)
        left.cancel_common(right)
        divisor = _simplify_lists(left, right)
        net_electrons = lcm // divisor
        check = _balance_atoms_and_charge(left.items, right.items)
        if not check["ok"]:
            raise ValueError("Combined half-reactions failed atom/charge verification.")
        equation = _format_equation_sides(left.items, right.items, "->")
        steps = [
            f"Oxidation: {ox_half['equation']} ({ox_half['electronsExact']} e^-)",
            f"Reduction: {red_half['equation']} ({red_half['electronsExact']} e^-)",
            f"LCM of electrons = {lcm}: multiply oxidation by {m_ox}, reduction by {m_red}.",
            "Add the half-reactions, cancel electrons and common H2O/H+/OH- species.",
        ]
        if divisor != 1:
            steps.append(f"Divide all coefficients by {divisor}.")
        steps += [
            f"Balanced redox equation: {equation}",
            "Verify atom and charge balance.",
        ]
        return {
            "ok": True,
            "medium": medium,
            "equation": equation,
            "latex": "\\ce{" + equation + "}",
            "left": _list_to_public(left.items),
            "right": _list_to_public(right.items),
            "coefficients": [frac_json(s["coeff"]) for s in left.items + right.items],
            "electronsTransferred": int(net_electrons),
            "electronsTransferredExact": str(net_electrons),
            "oxidation": {
                "input": ox_half["input"],
                "equation": ox_half["equation"],
                "electronsExact": ox_half["electronsExact"],
                "multiplier": int(m_ox),
            },
            "reduction": {
                "input": red_half["input"],
                "equation": red_half["equation"],
                "electronsExact": red_half["electronsExact"],
                "multiplier": int(m_red),
            },
            "atoms": check["atoms"],
            "charge": check["charge"],
            "verified": check["ok"],
            "steps": steps,
            "dataVersion": REFERENCE["version"],
        }
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": str(exc)}


def _equation_species_maps(equation: Any) -> Dict[str, Dict[str, Fraction]]:
    parsed = parse_equation_strict(equation)

    def map_side(species: List[Dict[str, Any]]) -> Dict[str, Fraction]:
        m: Dict[str, Fraction] = {}
        for s in species:
            key = _species_key_parsed(s["parsed"])
            m[key] = m.get(key, Fraction(0)) + s["coeff"]
        return {k: v for k, v in m.items() if v != 0}

    return {"left": map_side(parsed["left"]), "right": map_side(parsed["right"])}


def _maps_equal(a: Dict[str, Fraction], b: Dict[str, Fraction]) -> bool:
    return len(a) == len(b) and all(k in b and b[k] == v for k, v in a.items())


def _equations_match(eq_a: Any, eq_b: Any) -> bool:
    try:
        a = _equation_species_maps(eq_a)
        b = _equation_species_maps(eq_b)
        return _maps_equal(a["left"], b["left"]) and _maps_equal(a["right"], b["right"])
    except Exception:  # noqa: BLE001
        return False


def _same_species_sets(eq_a: Any, eq_b: Any) -> bool:
    try:
        a = _equation_species_maps(eq_a)
        b = _equation_species_maps(eq_b)
        return set(a["left"]) == set(b["left"]) and set(a["right"]) == set(b["right"])
    except Exception:  # noqa: BLE001
        return False


def derive_half_reactions(equation: Any, medium: str = "acidic") -> Dict[str, Any]:
    """Try to derive the oxidation and reduction half-reactions from a balanced redox equation."""
    analysis = analyze_redox(equation)
    if not analysis.get("ok"):
        return {"ok": False, "error": analysis.get("error")}
    if not analysis["isRedox"]:
        return {"ok": False, "error": "Equation is not a redox reaction."}

    def pairs_of(htype: str) -> List[Dict[str, str]]:
        seen = set()
        out = []
        for t in analysis["transitions"]:
            if t["type"] != htype:
                continue
            key = f"{t['reactantSpecies']}->{t['productSpecies']}"
            if key in seen:
                continue
            seen.add(key)
            out.append({"reactant": t["reactantSpecies"], "product": t["productSpecies"]})
        return out

    def try_pairs(pairs: List[Dict[str, str]], wanted_type: str) -> List[Dict[str, Any]]:
        out = []
        for p in pairs:
            res = balance_half_reaction(f"{p['reactant']} -> {p['product']}", {"medium": medium})
            if res.get("ok") and res["type"] == wanted_type:
                out.append({**res, "pair": p})
        return out

    ox_candidates = try_pairs(pairs_of("oxidation"), "oxidation")
    red_candidates = try_pairs(pairs_of("reduction"), "reduction")
    if not ox_candidates or not red_candidates:
        return {"ok": False, "error": "Could not balance a half-reaction for every changed species; write the reaction as a net ionic equation."}
    first_combined = None
    for ox in ox_candidates:
        for red in red_candidates:
            combined = combine_half_reactions(ox, red, {"medium": medium})
            if not combined.get("ok"):
                continue
            if first_combined is None:
                first_combined = combined
            if _equations_match(combined["equation"], analysis["equation"]):
                return {
                    **combined,
                    "matchesInput": True,
                    "oxidationPair": ox["pair"],
                    "reductionPair": red["pair"],
                }
    if first_combined is not None:
        return {
            "ok": False,
            "error": "Derived half-reactions do not reproduce the complete equation (spectator species are present); write the net ionic equation.",
            "combined": first_combined,
        }
    return {"ok": False, "error": "Could not combine half-reactions for this redox equation."}


def _try_half_reaction_balance(input_value: Any, medium: str) -> Dict[str, Any]:
    try:
        parsed = parse_equation_strict(input_value)
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": str(exc)}
    left_core = [s for s in parsed["left"] if not _is_electron_parsed(s["parsed"])]
    right_core = [s for s in parsed["right"] if not _is_electron_parsed(s["parsed"])]
    cache: Dict[str, Dict[str, Any]] = {}

    def ox(s: Dict[str, Any]) -> Dict[str, Any]:
        if s["formula"] not in cache:
            cache[s["formula"]] = assign_oxidation_states(s["formula"])
        return cache[s["formula"]]

    candidates: Dict[str, Dict[str, str]] = {}
    for r in left_core:
        ro = ox(r)
        if not ro.get("ok"):
            continue
        for p in right_core:
            po = ox(p)
            if not po.get("ok"):
                continue
            for rs in ro["sites"]:
                for ps in po["sites"]:
                    if rs["element"] != ps["element"]:
                        continue
                    frm = to_frac(rs["exact"])
                    to = to_frac(ps["exact"])
                    if to == frm:
                        continue
                    htype = "oxidation" if to > frm else "reduction"
                    key = f"{r['formula']}->{p['formula']}|{htype}"
                    if key not in candidates:
                        candidates[key] = {"reactant": r["formula"], "product": p["formula"], "type": htype}
    ox_halves = []
    red_halves = []
    for c in candidates.values():
        h = balance_half_reaction(f"{c['reactant']} -> {c['product']}", {"medium": medium})
        if not h.get("ok"):
            continue
        if h["type"] == "oxidation":
            ox_halves.append(h)
        else:
            red_halves.append(h)
    if not ox_halves or not red_halves:
        return {"ok": False, "error": "No half-reaction pair available."}
    for o in ox_halves:
        for r in red_halves:
            combined = combine_half_reactions(o, r, {"medium": medium})
            if not combined.get("ok"):
                continue
            if _same_species_sets(combined["equation"], parsed["text"]):
                return {**combined, "matchesInput": True}
    return {"ok": False, "error": "No half-reaction pair reproduces the species set of the equation."}


def balance_redox_equation(input_value: Any, options: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Balance a complete redox equation and attach oxidation-state analysis and half-reactions."""
    options = options or {}
    norm_text = normalize_chem_text(input_value)
    auto_medium = (
        "basic"
        if re.search(r"(?:^|[^A-Za-z])OH\^?-", norm_text)
        and not re.search(r"(?:^|[^A-Za-z])H\^?\+", norm_text)
        else "acidic"
    )
    medium = str(options.get("medium") or auto_medium).lower()
    if medium not in ("acidic", "basic"):
        return {"ok": False, "input": str(input_value if input_value is not None else ""), "error": f"Unknown medium: {options.get('medium')}"}
    half_bal = _try_half_reaction_balance(input_value, medium)
    if half_bal.get("ok"):
        equation = half_bal["equation"]
        method = "half-reactions"
        p = parse_equation_strict(equation)
        coeffs = [frac_json(s["coeff"]) for s in p["left"] + p["right"]]
        check = _balance_atoms_and_charge(p["left"], p["right"])
        base_summary = {
            "reactants": [s["formula"] for s in p["left"]],
            "products": [s["formula"] for s in p["right"]],
            "coefficients": coeffs,
            "reactantCoefficients": coeffs[:len(p["left"])],
            "productCoefficients": coeffs[len(p["left"]):],
            "verified": check["ok"],
            "atoms": check["atoms"],
            "charge": check["charge"],
        }
        meta = balance_chemical_equation(input_value)
        if meta.get("ok"):
            for key in ("underdetermined", "degreesOfFreedom", "selectionRule"):
                base_summary[key] = meta[key]
            for key in ("alternatives", "alternativeCoefficients"):
                base_summary[key] = meta[key]
        else:
            base_summary.update({
                "underdetermined": False,
                "degreesOfFreedom": 1,
                "selectionRule": "smallest-total-coefficients",
                "alternatives": [],
                "alternativeCoefficients": [],
            })
    else:
        bal = balance_chemical_equation(input_value)
        if not bal.get("ok"):
            return bal
        equation = bal["equation"]
        method = "linear-system"
        base_summary = bal
    analysis = analyze_redox(equation)
    if not analysis.get("ok"):
        return {"ok": False, "input": str(input_value if input_value is not None else ""), "error": analysis.get("error")}
    derived = derive_half_reactions(equation, medium)
    steps = [
        "Balanced by the half-reaction method (electrons equalised between oxidation and reduction)."
        if method == "half-reactions"
        else "Balanced by exact atom/charge conservation (linear system)."
    ]
    steps.extend(analysis["steps"])
    if base_summary.get("underdetermined"):
        steps.append(
            f"The reaction is underdetermined ({base_summary.get('degreesOfFreedom', 0)} independent balances); "
            "the preferred balance is shown above."
        )
        if base_summary.get("alternatives"):
            steps.append("Other valid balances: " + "; ".join(base_summary["alternatives"]))
    if derived.get("ok"):
        steps.extend(derived["steps"])
    else:
        steps.append(f"Half-reaction split: {derived.get('error')}")
    return {
        "ok": True,
        "input": str(input_value if input_value is not None else ""),
        "equation": equation,
        "balanced": equation,
        "latex": "\\ce{" + equation + "}",
        "reactants": base_summary["reactants"],
        "products": base_summary["products"],
        "coefficients": base_summary["coefficients"],
        "reactantCoefficients": base_summary["reactantCoefficients"],
        "productCoefficients": base_summary["productCoefficients"],
        "verified": base_summary["verified"],
        "atoms": base_summary["atoms"],
        "charge": base_summary["charge"],
        "underdetermined": base_summary.get("underdetermined", False),
        "degreesOfFreedom": base_summary.get("degreesOfFreedom", 0),
        "alternatives": base_summary.get("alternatives", []),
        "alternativeCoefficients": base_summary.get("alternativeCoefficients", []),
        "selectionRule": base_summary.get("selectionRule", "smallest-total-coefficients"),
        "method": method,
        "medium": medium,
        "analysis": analysis,
        "halfReactions": derived if derived.get("ok") else None,
        "halfReactionsError": None if derived.get("ok") else derived.get("error"),
        "steps": steps,
        "dataVersion": REFERENCE["version"],
    }


# ---------------------------------------------------------------------------
# Formatting helpers
# ---------------------------------------------------------------------------

def format_oxidation_states(input_value: Any) -> str:
    result = assign_oxidation_states(input_value) if isinstance(input_value, str) else input_value
    if not isinstance(result, dict) or not result.get("ok"):
        return f"Error: {result.get('error') if isinstance(result, dict) else 'invalid input'}"
    parts = []

    def signed(v: str) -> str:
        return v if v.startswith("-") or v == "0" else "+" + v

    for el in sorted(result["oxidationStatesExact"]):
        sites = [s for s in result.get("sites", []) if s["element"] == el]
        distinct = {s["exact"] for s in sites}
        if len(distinct) > 1:
            detail = ", ".join(
                f"{signed(s['exact'])}{' (' + s['label'] + ')' if s.get('label') else ''}" for s in sites
            )
            parts.append(f"{el}: {detail}")
        else:
            parts.append(f"{el}: {signed(result['oxidationStatesExact'][el])}")
    return ", ".join(parts)


def oxidation_states_to_latex(input_value: Any) -> str:
    result = assign_oxidation_states(input_value) if isinstance(input_value, str) else input_value
    if not isinstance(result, dict) or not result.get("ok"):
        return ""
    parts = []
    for el in sorted(result["oxidationStatesExact"]):
        v = result["oxidationStatesExact"][el]
        sup = "0" if v == "0" else (v if v.startswith("-") else "+" + v)
        parts.append(f"\\mathrm{{{el}}}^{{{sup}}}")
    return ", ".join(parts)


def to_latex(equation_or_species: Any) -> str:
    raw = str(equation_or_species if equation_or_species is not None else "").strip()
    if raw.startswith("\\ce{"):
        return raw
    return "\\ce{" + raw + "}"


def format_redox_analysis(input_value: Any) -> str:
    a = analyze_redox(input_value) if isinstance(input_value, str) else input_value
    if not isinstance(a, dict) or not a.get("ok"):
        return f"Error: {a.get('error') if isinstance(a, dict) else 'invalid input'}"
    if not a["isRedox"]:
        return "Not a redox reaction (no element changes oxidation state)."
    lines = []
    for t in a["transitions"]:
        lines.append(
            f"{t['element']}: {t['exactFrom']} → {t['exactTo']} ({t['type']}); "
            f"{t['atomsExact']} atom(s), {t['electronsExact']} e^-; {t['reactantSpecies']} → {t['productSpecies']}"
        )
    lines.append(f"Electrons transferred: {a['electronsTransferredExact']}")
    if a["reducingAgents"]:
        lines.append("Reducing agent(s): " + ", ".join(x["formula"] for x in a["reducingAgents"]))
    if a["oxidisingAgents"]:
        lines.append("Oxidising agent(s): " + ", ".join(x["formula"] for x in a["oxidisingAgents"]))
    return "\n".join(lines)


__all__ = [
    "REFERENCE",
    "assign_oxidation_states",
    "parse_formula",
    "parse_formula_strict",
    "parse_equation",
    "parse_equation_strict",
    "balance_chemical_equation",
    "analyze_redox",
    "balance_half_reaction",
    "combine_half_reactions",
    "derive_half_reactions",
    "balance_redox_equation",
    "format_oxidation_states",
    "oxidation_states_to_latex",
    "format_redox_analysis",
    "to_latex",
]
