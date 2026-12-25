"""Chemical nomenclature engine: formula <-> name conversion.

Pure Python, standard library only. Tables are loaded from the shared
``data/nomenclature.json`` file (same tables the browser ES module uses), so
the server and the offline calculator agree on names, formulae and formatting.

Public functions
----------------
``parse_formula(text)``
    Parse a formula (hydrates, groups, charges, coefficient, state) into a
    JSON-ready dictionary with composition and display strings.
``name_to_formula(name)``
    Convert a chemical name to its formula, with explanations.
``formula_to_name(formula)``
    Convert a formula to its preferred name, reporting isomer ambiguity.
``convert(text)``
    Auto-detect formula versus name.
``format_formula(text, style)``
    Format a formula or name as ``plain``, ``unicode``, ``latex``,
    ``mhchem`` or ``html``.
``element_by_name(name)`` / ``element_by_symbol(symbol)`` / ``list_elements()``
    Element lookups from the same table.

Plain formula grammar
---------------------
- element symbols with integer subscripts: H2O, Ca(OH)2, Fe(CN)6
- hydrate dots: CuSO4·5H2O (also written with '.', '*', '⋅')
- charges: Fe^2+, Fe^{2+}, SO4^2-, MnO4^-, NH4+ (a trailing sign with no
  caret is a unit charge unless the token is a single element symbol, in
  which case trailing digits are the charge: Fe2+ = Fe^2+, O2- = O^2-)
- optional leading coefficient and trailing state: 2 H2O (l)

Unicode subscripts and superscripts (CuSO₄·5H₂O, Fe²⁺) are accepted.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

try:  # package import, or standalone import with equation_editor/ on sys.path
    from .resources import resource_candidates
except ImportError:  # pragma: no cover - source-tree script import
    from resources import resource_candidates

__all__ = [
    "VERSION",
    "FORMAT_STYLES",
    "NomenclatureError",
    "parse_formula",
    "name_to_formula",
    "formula_to_name",
    "convert",
    "format_formula",
    "element_by_name",
    "element_by_symbol",
    "list_elements",
    "data_meta",
    "reload_data",
]

FORMAT_STYLES = ["plain", "unicode", "latex", "mhchem", "html"]

SUB_DIGITS = "₀₁₂₃₄₅₆₇₈₉"
SUP_DIGITS = "⁰¹²³⁴⁵⁶⁷⁸⁹"
SUP_MAP = {
    "⁰": "0", "¹": "1", "²": "2", "³": "3", "⁴": "4",
    "⁵": "5", "⁶": "6", "⁷": "7", "⁸": "8", "⁹": "9",
    "⁺": "+", "⁻": "-",
}
ROMAN_VALUES = {"i": 1, "ii": 2, "iii": 3, "iv": 4, "v": 5, "vi": 6, "vii": 7, "viii": 8}


class NomenclatureError(Exception):
    """Structured error carried through the public API as ``ok: False``."""

    def __init__(self, code: str, message: str, suggestions: Optional[List[str]] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.suggestions = list(suggestions or [])


# ---------------------------------------------------------------------------
# Data loading
# ---------------------------------------------------------------------------

def _candidate_data_paths() -> List[Path]:
    here = Path(__file__).resolve().parent
    out: List[Path] = []
    env = os.environ.get("FORMULARLY_NOMENCLATURE_DATA")
    if env:
        out.append(Path(env))
    out.extend([
        here / "nomenclature.json",
        here.parent / "data" / "nomenclature.json",
        Path.cwd() / "data" / "nomenclature.json",
        Path.cwd() / "nomenclature.json",
    ])
    out.extend(resource_candidates("data/nomenclature.json"))
    return out


def _find_data_path(explicit: Optional[str] = None) -> Path:
    if explicit:
        p = Path(explicit)
        if p.is_file():
            return p
        raise FileNotFoundError(f"Nomenclature data file not found: {explicit}")
    for p in _candidate_data_paths():
        if p.is_file():
            return p
    raise FileNotFoundError(
        "nomenclature.json was not found; pass the path explicitly or set FORMULARLY_NOMENCLATURE_DATA"
    )


_DATA: Optional[Dict[str, Any]] = None
_IDX: Optional[Dict[str, Any]] = None


def _load_data(explicit: Optional[str] = None) -> Dict[str, Any]:
    global _DATA, _IDX
    if _DATA is None or explicit:
        path = _find_data_path(explicit)
        with open(path, "r", encoding="utf-8") as fh:
            _DATA = json.load(fh)
        _IDX = None
    return _DATA


def reload_data() -> None:
    """Drop cached tables (useful after editing the JSON file)."""
    global _DATA, _IDX
    _DATA = None
    _IDX = None


def _idx() -> Dict[str, Any]:
    global _IDX
    if _IDX is None:
        _IDX = _build_indexes(_load_data())
    return _IDX


def __getattr__(name: str) -> Any:
    if name == "VERSION":
        return str(_load_data()["meta"]["version"])
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


# ---------------------------------------------------------------------------
# Normalisation helpers
# ---------------------------------------------------------------------------

def _strip_formula_wrapper(value: Any) -> str:
    t = str("" if value is None else value).strip()
    if len(t) >= 2 and t.startswith("$") and t.endswith("$"):
        t = t[1:-1].strip()
    m = re.match(r"\\(?:ce|mathrm|text)\{([\s\S]*)\}$", t)
    if m:
        t = m.group(1).strip()
    return t


def _normalize_name_key(name: Any) -> str:
    t = str("" if name is None else name).strip().lower()
    if not t:
        return ""
    t = re.sub(r"[−–—]", "-", t)
    t = re.sub(r"[’‘]", "'", t)
    t = re.sub(r"\s+", " ", t)
    t = re.sub(r"\s*\(\s*([ivxlcdm]+|\d+\+?|\+?\d+)\s*\)", r"(\1)", t)
    t = re.sub(r"\)(?=[a-z])", ") ", t)
    t = t.replace("sulph", "sulf").replace("caesium", "cesium").replace("aluminium", "aluminum")
    t = re.sub(r"\.+$", "", t).strip()
    return t


def _normalize_formula_text(value: Any) -> Tuple[str, Optional[str]]:
    s = _strip_formula_wrapper(value)
    for i, ch in enumerate(SUB_DIGITS):
        s = s.replace(ch, str(i))
    s = re.sub(
        r"[⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻]+",
        lambda m: "^" + "".join(SUP_MAP.get(c, "") for c in m.group(0)),
        s,
    )
    s = re.sub(r"\^+", "^", s)
    s = re.sub(r"[−–—]", "-", s)
    s = re.sub(r"[⋅•∙*·.]", "·", s)
    state: Optional[str] = None
    st = re.search(r"\s*\((s|l|g|aq|cr|am)\)\s*$", s, flags=re.IGNORECASE)
    if st:
        state = st.group(1).lower()
        s = s[:st.start()]
    s = re.sub(r"\s+", "", s)
    return s, state


def _sort_counts(counts: Dict[str, int]) -> Dict[str, int]:
    return {k: counts[k] for k in sorted(counts) if counts[k] > 0}


def _counts_signature(counts: Dict[str, int]) -> str:
    return ",".join(f"{k}:{counts[k]}" for k in sorted(counts))


def _ion_signature(counts: Dict[str, int], charge: int) -> str:
    return f"{_counts_signature(counts)}|{charge}"


def _gcd(a: int, b: int) -> int:
    a, b = abs(a), abs(b)
    while b:
        a, b = b, a % b
    return a or 1


def _dedupe_strings(items: List[Any]) -> List[str]:
    seen = set()
    out: List[str] = []
    for item in items:
        if item is None:
            continue
        s = str(item).strip()
        if not s or s in seen:
            continue
        seen.add(s)
        out.append(s)
    return out


def _fmt_signed(n: int) -> str:
    return f"+{n}" if n > 0 else str(n)


def _to_subscript(n: Any) -> str:
    return "".join(SUB_DIGITS[int(d)] for d in str(n))


def _to_superscript(n: Any) -> str:
    return "".join(SUP_DIGITS[int(d)] for d in str(n))


def _is_ascii_digit(ch: str) -> bool:
    return "0" <= ch <= "9"


# ---------------------------------------------------------------------------
# Neutral formula parsing
# ---------------------------------------------------------------------------

def _element_symbols() -> set:
    return {e["symbol"] for e in _load_data()["elements"]}


def _parse_neutral_counts(text: str) -> Dict[str, Any]:
    if not text:
        raise NomenclatureError("invalid_formula", "The formula is empty.")
    symbols = _element_symbols()
    stack: List[Dict[str, Any]] = [{"counts": {}, "order": [], "open": None}]
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch in "([{":
            stack.append({"counts": {}, "order": [], "open": ch})
            i += 1
            continue
        if ch in ")]}":
            if len(stack) == 1:
                raise NomenclatureError("invalid_formula", f"Unmatched closing '{ch}' in formula.")
            frame = stack.pop()
            expected = {"(": ")", "[": "]", "{": "}"}[frame["open"]]
            if ch != expected:
                raise NomenclatureError("invalid_formula", f"Mismatched brackets '{frame['open']}' and '{ch}' in formula.")
            i += 1
            j = i
            while j < n and _is_ascii_digit(text[j]):
                j += 1
            mult = 1
            if j > i:
                mult = int(text[i:j])
                if mult < 1:
                    raise NomenclatureError("invalid_formula", "Subscripts must be positive integers.")
                i = j
            if not frame["order"]:
                raise NomenclatureError("invalid_formula", "Empty parentheses in formula.")
            parent = stack[-1]
            for el in frame["order"]:
                parent["counts"][el] = parent["counts"].get(el, 0) + frame["counts"][el] * mult
                if el not in parent["order"]:
                    parent["order"].append(el)
            continue
        if "A" <= ch <= "Z":
            sym = ch
            i += 1
            if i < n and "a" <= text[i] <= "z":
                sym += text[i]
                i += 1
            if sym not in symbols:
                raise NomenclatureError("invalid_formula", f"Unknown element symbol '{sym}'.")
            j = i
            while j < n and _is_ascii_digit(text[j]):
                j += 1
            count = 1
            if j > i:
                count = int(text[i:j])
                if count < 1:
                    raise NomenclatureError("invalid_formula", "Subscripts must be positive integers.")
                i = j
            frame = stack[-1]
            frame["counts"][sym] = frame["counts"].get(sym, 0) + count
            if sym not in frame["order"]:
                frame["order"].append(sym)
            continue
        if "a" <= ch <= "z":
            raise NomenclatureError("invalid_formula", f"Lowercase letter '{ch}' does not start an element symbol.")
        if _is_ascii_digit(ch):
            raise NomenclatureError("invalid_formula", "Unexpected digit in formula.")
        raise NomenclatureError("invalid_formula", f"Unexpected character '{ch}' in formula.")
    if len(stack) != 1:
        raise NomenclatureError("invalid_formula", f"Unclosed '{stack[-1]['open']}' in formula.")
    base = stack[0]
    if not base["order"]:
        raise NomenclatureError("invalid_formula", "The formula contains no elements.")
    return {"counts": base["counts"], "order": base["order"]}


def _split_top_level_dots(text: str) -> List[str]:
    segments: List[str] = []
    depth = 0
    buf = []
    for ch in text:
        if ch in "([{":
            depth += 1
            buf.append(ch)
            continue
        if ch in ")]}":
            depth -= 1
            if depth < 0:
                raise NomenclatureError("invalid_formula", "Unbalanced brackets in formula.")
            buf.append(ch)
            continue
        if ch == "·" and depth == 0:
            segments.append("".join(buf))
            buf = []
            continue
        buf.append(ch)
    if depth != 0:
        raise NomenclatureError("invalid_formula", "Unbalanced brackets in formula.")
    segments.append("".join(buf))
    if any(len(s) == 0 for s in segments):
        raise NomenclatureError("invalid_formula", "Empty part around a hydrate dot.")
    return segments


def _parse_neutral_formula_parts(body: str) -> Dict[str, Any]:
    segments = _split_top_level_dots(body)
    base_text = segments[0]
    base = _parse_neutral_counts(base_text)
    counts = dict(base["counts"])
    order = list(base["order"])
    hydrate_parts: List[Dict[str, Any]] = []
    other_adducts: List[Dict[str, Any]] = []
    hydrate_count = 0
    canonical_segments = [base_text]
    for seg in segments[1:]:
        m = re.match(r"^(\d+)([\s\S]+)$", seg)
        mult = 1
        rest = seg
        if m:
            mult = int(m.group(1))
            if mult < 1:
                raise NomenclatureError("invalid_formula", "Hydrate multipliers must be positive integers.")
            rest = m.group(2)
        p = _parse_neutral_counts(rest)
        keys = list(p["counts"].keys())
        is_water = len(keys) == 2 and p["counts"].get("H") == 2 and p["counts"].get("O") == 1
        if is_water:
            hydrate_count += mult
            hydrate_parts.append({"multiplier": mult, "formula": "H2O"})
            canonical_segments.append(f"{mult if mult > 1 else ''}H2O")
        else:
            other_adducts.append({"multiplier": mult, "formula": rest})
            canonical_segments.append(f"{mult if mult > 1 else ''}{rest}")
        for el in keys:
            counts[el] = counts.get(el, 0) + p["counts"][el] * mult
            if el not in order:
                order.append(el)
    return {
        "body": "·".join(canonical_segments),
        "baseBody": base_text,
        "baseCounts": base["counts"],
        "baseOrder": base["order"],
        "counts": counts,
        "order": order,
        "hydrateCount": hydrate_count,
        "hydrateParts": hydrate_parts,
        "otherAdducts": other_adducts,
    }


# ---------------------------------------------------------------------------
# Formula rendering
# ---------------------------------------------------------------------------

def _canonical_charge_suffix(charge: int, style: str = "plain") -> str:
    if not charge:
        return ""
    mag = abs(charge)
    sign = "+" if charge > 0 else "-"
    if style == "plain":
        return f"^{mag if mag > 1 else ''}{sign}"
    if style == "unicode":
        return f"{_to_superscript(mag) if mag > 1 else ''}{'⁺' if charge > 0 else '⁻'}"
    if style == "latex":
        return f"^{{{mag if mag > 1 else ''}{sign}}}"
    if style == "mhchem":
        return f"^{mag}{sign}" if mag > 1 else sign
    if style == "html":
        return f"<sup>{mag if mag > 1 else ''}{sign}</sup>"
    return ""


def _render_formula_styles(body: str, charge: int, coefficient: int) -> Dict[str, str]:
    body_plain = ""
    body_unicode = ""
    body_latex = ""
    body_mhchem = ""
    body_html = ""
    sep = {"plain": "·", "unicode": "·", "latex": "\\cdot ", "mhchem": ".", "html": "·"}
    i = 0
    after_dot = False
    while i < len(body):
        ch = body[i]
        if ch == "·":
            body_plain += sep["plain"]
            body_unicode += sep["unicode"]
            body_latex += sep["latex"]
            body_mhchem += sep["mhchem"]
            body_html += sep["html"]
            i += 1
            after_dot = True
            continue
        if after_dot and _is_ascii_digit(ch):
            j = i
            while j < len(body) and _is_ascii_digit(body[j]):
                j += 1
            digits = body[i:j]
            body_plain += digits
            body_unicode += digits
            body_latex += digits
            body_mhchem += digits
            body_html += digits
            i = j
            after_dot = False
            continue
        after_dot = False
        if _is_ascii_digit(ch):
            j = i
            while j < len(body) and _is_ascii_digit(body[j]):
                j += 1
            digits = body[i:j]
            body_plain += digits
            body_unicode += _to_subscript(digits)
            body_latex += f"_{digits}"
            body_mhchem += digits
            body_html += f"<sub>{digits}</sub>"
            i = j
            continue
        body_plain += ch
        body_unicode += ch
        body_latex += "" if ch in "{}" else ch
        body_mhchem += ch
        body_html += ch
        i += 1
    coef = str(coefficient) if coefficient and coefficient != 1 else ""
    plain = f"{coef}{body_plain}{_canonical_charge_suffix(charge, 'plain')}"
    unicode = f"{coef}{body_unicode}{_canonical_charge_suffix(charge, 'unicode')}"
    latex = f"{coef}\\mathrm{{{body_latex}{_canonical_charge_suffix(charge, 'latex')}}}"
    mhchem = f"\\ce{{{coef}{body_mhchem}{_canonical_charge_suffix(charge, 'mhchem')}}}"
    html = f"{coef}{body_html}{_canonical_charge_suffix(charge, 'html')}"
    return {"plain": plain, "unicode": unicode, "latex": latex, "mhchem": mhchem, "html": html}


# ---------------------------------------------------------------------------
# Charge grammar
# ---------------------------------------------------------------------------

def _known_ion_by_signature(body: str, charge: int) -> Optional[Dict[str, Any]]:
    idx = _IDX
    if not idx:
        return None
    try:
        parsed = _parse_neutral_counts(body)
    except NomenclatureError:
        return None
    return idx["ion_by_signature"].get(_ion_signature(parsed["counts"], charge))


def _extract_charge(text: str) -> Tuple[str, int]:
    patterns = [
        r"\^\{(\d*)([+-])\}$",
        r"\^\{([+-])(\d*)\}$",
        r"\^(\d*)([+-])$",
        r"\^([+-])(\d*)$",
    ]
    for index, pat in enumerate(patterns):
        m = re.search(pat, text)
        if m:
            if index in (0, 2):
                digits, sign_char = m.group(1), m.group(2)
            else:
                sign_char, digits = m.group(1), m.group(2)
            body = text[:m.start()]
            if not body:
                raise NomenclatureError("invalid_formula", "A charge needs a formula before it.")
            mag = 1 if digits == "" else int(digits)
            if mag < 1:
                raise NomenclatureError("invalid_formula", "Charge magnitude must be a positive integer.")
            if "^" in body:
                raise NomenclatureError("invalid_formula", "Unexpected caret in formula.")
            return body, (1 if sign_char == "+" else -1) * mag
    if "^" in text:
        raise NomenclatureError("invalid_formula", "Malformed charge notation; use ^2+, ^{2+}, ^+ or ^-.")
    if not (text.endswith("+") or text.endswith("-")):
        return text, 0
    sign = 1 if text.endswith("+") else -1
    stripped = text[:-1]
    if not stripped:
        raise NomenclatureError("invalid_formula", "A charge needs a formula before it.")
    if not _is_ascii_digit(stripped[-1]):
        return stripped, sign
    single = re.fullmatch(r"([A-Z][a-z]?)(\d+)", stripped)
    if single:
        digits = single.group(2)
        if len(digits) == 1:
            mag = int(digits)
            if mag < 1:
                raise NomenclatureError("invalid_formula", "Charge magnitude must be a positive integer.")
            return single.group(1), sign * mag
        mag = int(digits[-1])
        if mag < 1:
            raise NomenclatureError("invalid_formula", "Charge magnitude must be a positive integer.")
        count_str = digits[:-1]
        body = single.group(1) + ("" if count_str == "1" else count_str)
        return body, sign * mag
    last_digit = int(stripped[-1])
    if last_digit >= 1:
        cand_b = stripped[:-1]
        if cand_b and _known_ion_by_signature(cand_b, sign * last_digit):
            return cand_b, sign * last_digit
    if _known_ion_by_signature(stripped, sign):
        return stripped, sign
    return stripped, sign


# ---------------------------------------------------------------------------
# Internal formula parser
# ---------------------------------------------------------------------------

def _parse_formula_internal(value: Any) -> Dict[str, Any]:
    original = str("" if value is None else value)
    if not original.strip():
        raise NomenclatureError("empty_input", "Enter a chemical formula.")
    text, state = _normalize_formula_text(original)
    if not text:
        raise NomenclatureError("invalid_formula", "The formula is empty.")
    coefficient = 1
    cm = re.match(r"^(\d+)(?=[A-Z(\[{])", text)
    if cm:
        coefficient = int(cm.group(1))
        if coefficient < 1:
            raise NomenclatureError("invalid_formula", "A coefficient must be a positive integer.")
        text = text[len(cm.group(1)):]
    body, charge = _extract_charge(text)
    if not body:
        raise NomenclatureError("invalid_formula", "The formula is empty.")
    if charge != 0 and "·" in body:
        raise NomenclatureError("invalid_formula", "A charge cannot be assigned to a hydrate formula.")
    parts = _parse_neutral_formula_parts(body)
    composition = _sort_counts(parts["counts"])
    atom_count = sum(composition.values())
    styles = _render_formula_styles(parts["body"], charge, coefficient)
    unit_plain = _render_formula_styles(parts["body"], charge, 1)["plain"]
    return {
        "input": original,
        "formula": unit_plain,
        "formulaUnicode": styles["unicode"],
        "formulaMhchem": styles["mhchem"],
        "formulaLatex": styles["latex"],
        "formulaHtml": styles["html"],
        "coefficient": coefficient,
        "state": state,
        "charge": charge,
        "composition": composition,
        "atomCount": atom_count,
        "elements": parts["order"],
        "hydrateCount": parts["hydrateCount"],
        "hydrateParts": parts["hydrateParts"],
        "otherAdducts": parts["otherAdducts"],
        "baseFormula": parts["baseBody"] + _canonical_charge_suffix(charge, "plain"),
        "baseBody": parts["baseBody"],
        "baseCounts": parts["baseCounts"],
    }


# ---------------------------------------------------------------------------
# Indexes over the shared tables
# ---------------------------------------------------------------------------

def _build_indexes(data: Dict[str, Any]) -> Dict[str, Any]:
    idx: Dict[str, Any] = {
        "ion_by_signature": {},
        "ion_by_name": {},
        "cation_by_key": {},
        "anion_by_key": {},
        "variable_element_by_name": {},
        "entry_by_name": {},
        "compound_by_exact": {},
        "compound_by_comp": {},
        "acid_by_exact": {},
        "acid_by_comp": {},
        "alias_by_name": {},
        "alias_by_key": {},
        "covalent_second_word": {},
        "prefix_by_value": {},
        "prefix_by_name": {},
        "hydrate_prefix_by_word": {},
        "hydrate_prefix_by_count": {},
        "element_by_norm_name": {},
        "element_by_symbol": {},
        "nonmetal_order": {s: i for i, s in enumerate(data["nonmetalOrder"])},
        "cations": [],
        "anions": [],
    }

    def add_unique(mapping: Dict[str, Any], key: str, value: Any) -> None:
        if not key:
            return
        lst = mapping.setdefault(key, [])
        if value not in lst:
            lst.append(value)

    for el in data["elements"]:
        idx["element_by_symbol"][el["symbol"]] = el
        idx["element_by_norm_name"][_normalize_name_key(el["name"])] = el
        for alias in el.get("aliases", []):
            idx["element_by_norm_name"][_normalize_name_key(alias)] = el

    for p in data["prefixes"]:
        idx["prefix_by_value"][p["value"]] = p
        idx["prefix_by_name"][p["name"]] = p
    for h in data["hydratePrefixes"]:
        idx["hydrate_prefix_by_word"][h["word"]] = h["count"]
        idx["hydrate_prefix_by_count"][h["count"]] = h["word"]
    idx["hydrate_prefix_by_count"][1] = "monohydrate"

    for sym, ide in data["covalentAnionNames"].items():
        for p in data["prefixes"]:
            if sym == "O":
                words = [p["oxideStem"] + "oxide", p["name"] + "oxide"]
            else:
                words = [p["name"] + ide]
            for w in dict.fromkeys(words):
                idx["covalent_second_word"].setdefault(w, {"symbol": sym, "count": p["value"]})

    all_ions = [
        {**ion, "type": "cation"} for ion in data["cations"]
    ] + [
        {**ion, "type": "anion"} for ion in data["anions"]
    ]
    for ion in all_ions:
        if ion["type"] == "cation":
            idx["cations"].append(ion)
        else:
            idx["anions"].append(ion)
        parsed = _parse_neutral_counts(ion["formula"])
        ion["counts"] = parsed["counts"]
        ion["order"] = parsed["order"]
        sig = _ion_signature(ion["counts"], ion["charge"])
        if sig in idx["ion_by_signature"]:
            prev = idx["ion_by_signature"][sig]
            raise RuntimeError(f"Duplicate ion signature for {ion['formula']} ({ion['name']}) and {prev['name']}")
        idx["ion_by_signature"][sig] = ion
        keys = [ion["name"], *ion.get("aliases", [])]
        if ion["type"] == "cation" and ion.get("classical"):
            keys.append(ion["classical"])
        for k in keys:
            nk = _normalize_name_key(k)
            if not nk:
                continue
            existing = idx["ion_by_name"].get(nk)
            if existing is not None and existing is not ion:
                raise RuntimeError(f"Duplicate ion name key '{nk}'")
            idx["ion_by_name"][nk] = ion
        if ion["type"] == "cation":
            base_keys = [ion["name"], *ion.get("aliases", [])]
            if ion.get("classical"):
                base_keys.append(ion["classical"])
            if ion.get("element"):
                base_name = _normalize_name_key(idx["element_by_symbol"][ion["element"]]["name"])
                os_ = ion["oxidationState"]
                base_keys.extend([
                    f"{base_name}({os_})",
                    f"{base_name}({os_}+)",
                    f"{base_name}(+{os_})",
                ])
                roman = next((k for k, v in ROMAN_VALUES.items() if v == os_), None)
                base_keys.append(f"{base_name}({roman if roman else os_})")
                if not ion.get("fixed", True):
                    lst = idx["variable_element_by_name"].setdefault(base_name, [])
                    if ion not in lst:
                        lst.append(ion)
            for k in base_keys:
                nk = _normalize_name_key(k)
                if not nk:
                    continue
                existing = idx["cation_by_key"].get(nk)
                if existing is not None and existing is not ion:
                    raise RuntimeError(f"Duplicate cation name key '{nk}'")
                idx["cation_by_key"][nk] = ion
        else:
            for k in keys:
                nk = _normalize_name_key(k)
                if not nk:
                    continue
                existing = idx["anion_by_key"].get(nk)
                if existing is not None and existing is not ion:
                    raise RuntimeError(f"Duplicate anion name key '{nk}'")
                idx["anion_by_key"][nk] = ion

    def register_entry(entry: Dict[str, Any], table: str) -> None:
        norm_text, norm_state = _normalize_formula_text(entry["formula"])
        if norm_state:
            raise RuntimeError(f"Stored formula has a state suffix: {entry['formula']}")
        parts = _parse_neutral_formula_parts(norm_text)
        exact_key = parts["body"]
        comp_key = _counts_signature(parts["counts"])
        exact_map = idx["acid_by_exact"] if table == "acid" else idx["compound_by_exact"]
        comp_map = idx["acid_by_comp"] if table == "acid" else idx["compound_by_comp"]
        add_unique(exact_map, exact_key, entry)
        for alias_formula in entry.get("formulaAliases", []):
            ap = _parse_neutral_formula_parts(_normalize_formula_text(alias_formula)[0])
            add_unique(exact_map, ap["body"], entry)
        add_unique(comp_map, comp_key, entry)
        name_keys = [entry["name"], entry.get("systematicName"), *entry.get("aliases", [])]
        for nk_raw in name_keys:
            if not nk_raw:
                continue
            nk = _normalize_name_key(nk_raw)
            if not nk:
                continue
            existing = idx["entry_by_name"].get(nk)
            if existing is not None and existing["entry"] is not entry:
                raise RuntimeError(
                    f"Duplicate compound/acid name key '{nk}': {existing['entry']['name']} vs {entry['name']}"
                )
            matched = "name" if nk_raw == entry["name"] else ("systematic" if nk_raw == entry.get("systematicName") else "alias")
            idx["entry_by_name"][nk] = {"entry": entry, "table": table, "matched": matched}

    for acid in data["acids"]:
        register_entry(acid, "acid")
    for comp in data["compounds"]:
        register_entry(comp, "compound")

    for rec in data["commonAliases"]:
        norm_text, _ = _normalize_formula_text(rec["formula"])
        parts = _parse_neutral_formula_parts(norm_text)
        exact_key = parts["body"]
        key = f"{_counts_signature(parts['counts'])}|{parts['hydrateCount']}"
        alias_rec = {
            "name": rec["name"],
            "aliases": list(rec.get("aliases", [])),
            "formula": exact_key,
            "note": rec.get("note"),
        }
        add_unique(idx["alias_by_key"], key, alias_rec)
        for nk_raw in [rec["name"], *rec.get("aliases", [])]:
            nk = _normalize_name_key(nk_raw)
            if not nk:
                continue
            existing = idx["alias_by_name"].get(nk)
            if existing is not None and existing["formula"] != exact_key:
                raise RuntimeError(f"Duplicate common alias name key '{nk}': {existing['formula']} vs {exact_key}")
            if existing is None:
                idx["alias_by_name"][nk] = {"formula": exact_key, "note": rec.get("note"), "matched": nk_raw}
            elif not existing.get("note") and rec.get("note"):
                existing["note"] = rec["note"]
    return idx


# ---------------------------------------------------------------------------
# Result construction
# ---------------------------------------------------------------------------

def _aliases_for_parsed(parsed: Dict[str, Any]) -> List[str]:
    key = f"{_counts_signature(parsed['composition'])}|{parsed['hydrateCount']}"
    recs = _idx()["alias_by_key"].get(key, [])
    out: List[str] = []
    for rec in recs:
        out.append(rec["name"])
        out.extend(rec["aliases"])
    return out


def _build_success(
    direction: str,
    original_input: Any,
    canonical_formula: str,
    fields: Dict[str, Any],
    original_parsed: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    p = _parse_formula_internal(canonical_formula)
    state = original_parsed["state"] if original_parsed is not None else p["state"]
    coefficient = original_parsed["coefficient"] if original_parsed is not None else p["coefficient"]
    name = fields["name"]
    systematic_name = fields.get("systematicName") or name
    aliases = _dedupe_strings([
        *fields.get("aliases", []),
        *([systematic_name] if systematic_name != name else []),
        *_aliases_for_parsed(p),
    ])
    aliases = [a for a in aliases if a != name]
    warnings = _dedupe_strings(list(fields.get("warnings", [])))
    candidates = list(fields.get("candidates", []))
    if len(candidates) > 1:
        query_formula = original_parsed["formula"] if original_parsed is not None else p["formula"]
        note = (
            f"Molecular formula {query_formula} is shared by {len(candidates)} curated species: "
            + ", ".join(c["name"] for c in candidates) + "."
        )
        if note not in warnings:
            warnings.append(note)
    return {
        "ok": True,
        "direction": direction,
        "input": str("" if original_input is None else original_input),
        "formula": p["formula"],
        "formulaUnicode": p["formulaUnicode"],
        "formulaMhchem": p["formulaMhchem"],
        "formulaLatex": p["formulaLatex"],
        "formulaHtml": p["formulaHtml"],
        "name": name,
        "systematicName": systematic_name,
        "aliases": aliases,
        "kind": fields.get("kind"),
        "charge": p["charge"],
        "composition": p["composition"],
        "atomCount": p["atomCount"],
        "coefficient": coefficient,
        "state": state,
        "hydrateCount": p["hydrateCount"],
        "ambiguous": bool(fields.get("ambiguous", False)),
        "candidates": candidates,
        "warnings": warnings,
        "steps": list(fields.get("steps", [])),
    }


def _error_result(direction: str, original_input: Any, err: Exception) -> Dict[str, Any]:
    code = getattr(err, "code", "error")
    message = getattr(err, "message", str(err))
    suggestions = list(getattr(err, "suggestions", []) or [])
    return {
        "ok": False,
        "direction": direction,
        "input": str("" if original_input is None else original_input),
        "error": {"code": code, "message": message},
        "suggestions": suggestions,
    }


def _entry_success(
    direction: str,
    original_input: Any,
    entry: Dict[str, Any],
    original_parsed: Optional[Dict[str, Any]],
    steps: List[str],
    warnings: Optional[List[str]] = None,
) -> Dict[str, Any]:
    return _build_success(
        direction,
        original_input,
        entry["formula"],
        {
            "name": entry["name"],
            "systematicName": entry.get("systematicName") or entry["name"],
            "aliases": entry.get("aliases", []),
            "kind": entry.get("kind"),
            "steps": steps,
            "warnings": warnings or [],
        },
        original_parsed,
    )


def _ion_canonical_formula(ion: Dict[str, Any]) -> str:
    return ion["formula"] + _canonical_charge_suffix(ion["charge"], "plain")


def _ion_success(
    direction: str,
    original_input: Any,
    ion: Dict[str, Any],
    original_parsed: Optional[Dict[str, Any]],
    steps: List[str],
) -> Dict[str, Any]:
    aliases = [f"{a} ion" for a in ion.get("aliases", [])]
    if ion["type"] == "cation" and ion.get("classical"):
        aliases.append(f"{ion['classical']} ion")
    return _build_success(
        direction,
        original_input,
        _ion_canonical_formula(ion),
        {
            "name": f"{ion['name']} ion",
            "systematicName": f"{ion['name']} ion",
            "aliases": aliases,
            "kind": "ion",
            "steps": steps,
        },
        original_parsed,
    )


def _hydrate_word_for(count: int) -> str:
    word = _idx()["hydrate_prefix_by_count"].get(count)
    if not word:
        raise NomenclatureError("unknown_formula", f"No Greek prefix is tabulated for a {count}-fold hydrate.")
    return word


# ---------------------------------------------------------------------------
# Formula -> name
# ---------------------------------------------------------------------------

def _ionic_matches(counts: Dict[str, int]) -> List[Dict[str, Any]]:
    idx = _idx()
    matches: List[Dict[str, Any]] = []
    for c in idx["cations"]:
        c_counts = c["counts"]
        for a in idx["anions"]:
            a_counts = a["counts"]
            cq = c["charge"]
            aq = -a["charge"]
            if cq <= 0 or aq <= 0:
                continue
            g = _gcd(cq, aq)
            x = aq // g
            y = cq // g
            ok = True
            for el in counts:
                expected = x * c_counts.get(el, 0) + y * a_counts.get(el, 0)
                if expected != counts[el]:
                    ok = False
                    break
            if ok:
                for el in c_counts:
                    if el not in counts:
                        ok = False
                        break
            if ok:
                for el in a_counts:
                    if el not in counts:
                        ok = False
                        break
            if ok:
                matches.append({
                    "cation": c,
                    "anion": a,
                    "x": x,
                    "y": y,
                    "score": c.get("priority", 0) + a.get("priority", 0),
                })
    matches.sort(key=lambda m: (-m["score"], f"{m['cation']['name']} {m['anion']['name']}"))
    return matches


def _ion_part_formula(ion: Dict[str, Any], count: int) -> str:
    if count == 1:
        return ion["formula"]
    return f"({ion['formula']}){count}" if ion.get("kind") == "polyatomic" else f"{ion['formula']}{count}"


def _assemble_ionic_formula(cation: Dict[str, Any], anion: Dict[str, Any], x: int, y: int) -> str:
    return _ion_part_formula(cation, x) + _ion_part_formula(anion, y)


def _ionic_name_for(cation: Dict[str, Any], anion: Dict[str, Any]) -> str:
    return f"{cation['name']} {anion['name']}"


def _covalent_name_for(counts: Dict[str, int]) -> Optional[Dict[str, Any]]:
    idx = _idx()
    data = _load_data()
    symbols = list(counts.keys())
    if len(symbols) != 2:
        return None
    if not all(s in idx["nonmetal_order"] for s in symbols):
        return None
    a, b = symbols
    if idx["nonmetal_order"][a] <= idx["nonmetal_order"][b]:
        e1, e2 = a, b
    else:
        e1, e2 = b, a
    c1, c2 = counts[e1], counts[e2]
    if c1 > 12 or c2 > 12:
        return None
    p2 = idx["prefix_by_value"].get(c2)
    if not p2:
        return None
    if e2 == "O":
        second_word = p2["oxideStem"] + "oxide"
    else:
        second_word = p2["name"] + data["covalentAnionNames"].get(e2, "")
    if not second_word or (e2 != "O" and not data["covalentAnionNames"].get(e2)):
        return None
    if c1 > 1 and c1 not in idx["prefix_by_value"]:
        return None
    p1 = idx["prefix_by_value"].get(c1)
    first_prefix = "" if c1 == 1 else p1["name"]
    name1 = idx["element_by_symbol"][e1]["name"].lower()
    name2 = idx["element_by_symbol"][e2]["name"].lower()
    name = f"{first_prefix}{name1} {second_word}"
    formula = f"{e1}{c1 if c1 > 1 else ''}{e2}{c2 if c2 > 1 else ''}"
    return {
        "name": name,
        "formula": formula,
        "e1": e1,
        "e2": e2,
        "c1": c1,
        "c2": c2,
        "firstPrefix": "(none)" if c1 == 1 else first_prefix,
        "secondWord": second_word,
    }


def _formula_to_name_internal(value: Any) -> Dict[str, Any]:
    original = str("" if value is None else value)
    parsed = _parse_formula_internal(original)
    idx = _idx()

    if parsed["charge"] != 0:
        ion = idx["ion_by_signature"].get(_ion_signature(parsed["baseCounts"], parsed["charge"]))
        if not ion:
            raise NomenclatureError("unknown_ion", f"No curated ion matches {parsed['formula']}.", [])
        steps = [f"Ion composition matches {ion['name']} with charge {_fmt_signed(ion['charge'])}."]
        return _ion_success("formulaToName", original, ion, parsed, steps)

    exact_key = parsed["formula"]
    comp_key = _counts_signature(parsed["composition"])

    exact_matches = [*idx["acid_by_exact"].get(exact_key, []), *idx["compound_by_exact"].get(exact_key, [])]
    if exact_matches:
        primary = exact_matches[0]
        candidates = []
        if len(exact_matches) > 1:
            for e in exact_matches:
                candidates.append({"name": e["name"], "formula": _parse_formula_internal(e["formula"])["formula"]})
        steps = [f"Formula matches the curated entry '{primary['name']}' -> {_parse_formula_internal(primary['formula'])['formula']}."]
        if len(exact_matches) > 1:
            steps.append(f"Showing {primary['name']} first; the other candidates are listed separately.")
        return _build_success(
            "formulaToName",
            original,
            primary["formula"],
            {
                "name": primary["name"],
                "systematicName": primary.get("systematicName") or primary["name"],
                "aliases": primary.get("aliases", []),
                "kind": primary.get("kind"),
                "ambiguous": len(exact_matches) > 1,
                "candidates": candidates,
                "steps": steps,
            },
            parsed,
        )

    comp_matches = [*idx["acid_by_comp"].get(comp_key, []), *idx["compound_by_comp"].get(comp_key, [])]
    unique_comp: List[Dict[str, Any]] = []
    seen_ids = set()
    for e in comp_matches:
        if id(e) not in seen_ids:
            seen_ids.add(id(e))
            unique_comp.append(e)
    if unique_comp:
        primary = unique_comp[0]
        candidates = []
        if len(unique_comp) > 1:
            for e in unique_comp:
                candidates.append({"name": e["name"], "formula": _parse_formula_internal(e["formula"])["formula"]})
        steps = [
            f"Composition {parsed['formula']} matches {primary['name']} ({_parse_formula_internal(primary['formula'])['formula']})."
        ]
        if len(unique_comp) > 1:
            steps.append(f"Showing {primary['name']} first; {len(unique_comp) - 1} other curated species share the composition.")
        return _build_success(
            "formulaToName",
            original,
            primary["formula"],
            {
                "name": primary["name"],
                "systematicName": primary.get("systematicName") or primary["name"],
                "aliases": primary.get("aliases", []),
                "kind": primary.get("kind"),
                "ambiguous": len(unique_comp) > 1,
                "candidates": candidates,
                "steps": steps,
            },
            parsed,
        )

    if parsed["hydrateCount"] > 0:
        if parsed["otherAdducts"]:
            raise NomenclatureError("unknown_formula", "Only water hydrates are named by this engine.", [])
        base_formula = parsed["baseFormula"]
        base = _formula_to_name_internal(base_formula)
        word = _hydrate_word_for(parsed["hydrateCount"])
        name = f"{base['name']} {word}"
        systematic_name = (
            f"{base['systematicName']} {word}"
            if base["systematicName"] and base["systematicName"] != base["name"]
            else name
        )
        aliases = [f"{a} {word}" for a in base["aliases"]]
        canonical_formula = f"{base['formula']}·{parsed['hydrateCount'] if parsed['hydrateCount'] > 1 else ''}H2O"
        steps = [
            f"Hydrate notation separates {base['formula']} and {parsed['hydrateCount']} H2O.",
            f"Base compound: {base['name']}.",
            f"Name: {name}.",
        ]
        return _build_success(
            "formulaToName",
            original,
            canonical_formula,
            {
                "name": name,
                "systematicName": systematic_name,
                "aliases": aliases,
                "kind": "hydrate",
                "steps": steps,
            },
            parsed,
        )

    matches = _ionic_matches(parsed["composition"])
    if matches:
        top_score = matches[0]["score"]
        top = [m for m in matches if m["score"] == top_score]
        primary = top[0]
        name = _ionic_name_for(primary["cation"], primary["anion"])
        formula = _assemble_ionic_formula(primary["cation"], primary["anion"], primary["x"], primary["y"])
        aliases = []

        def name_like(s: Any) -> bool:
            return isinstance(s, str) and not re.search(r"[0-9]", s) and not re.fullmatch(r"[A-Z0-9]+", s)

        anion_names = [primary["anion"]["name"], *[a for a in primary["anion"].get("aliases", []) if name_like(a)]]
        for anion_index, an in enumerate(anion_names):
            if anion_index > 0:
                aliases.append(f"{primary['cation']['name']} {an}")
            if primary["cation"].get("classical"):
                aliases.append(f"{primary['cation']['classical']} {an}")
        steps = [
            f"Composition {parsed['formula']} matches {primary['cation']['formula']} (charge {_fmt_signed(primary['cation']['charge'])}) and {primary['anion']['formula']} (charge {_fmt_signed(primary['anion']['charge'])}).",
            f"Charge balance gives {primary['x']} cation(s) per {primary['y']} anion(s).",
            f"Name: {name}.",
        ]
        candidates = []
        if len(top) > 1:
            for m in top:
                candidates.append({
                    "name": _ionic_name_for(m["cation"], m["anion"]),
                    "formula": _assemble_ionic_formula(m["cation"], m["anion"], m["x"], m["y"]),
                })
            steps.append(f"Showing {name} first; {len(top) - 1} other ionic partitions tie on the same charge balance.")
        return _build_success(
            "formulaToName",
            original,
            formula,
            {
                "name": name,
                "systematicName": name,
                "aliases": aliases,
                "kind": "ionic",
                "ambiguous": len(top) > 1,
                "candidates": candidates,
                "steps": steps,
            },
            parsed,
        )

    covalent = _covalent_name_for(parsed["composition"])
    if covalent:
        steps = [
            f"Binary nonmetal formula: {covalent['c1']} {covalent['e1']} and {covalent['c2']} {covalent['e2']}.",
            f"Naming order places {covalent['e1']} before {covalent['e2']} by electronegativity; prefixes give {covalent['name']}.",
        ]
        return _build_success(
            "formulaToName",
            original,
            covalent["formula"],
            {
                "name": covalent["name"],
                "systematicName": covalent["name"],
                "aliases": [],
                "kind": "covalent",
                "steps": steps,
            },
            parsed,
        )

    if len(parsed["composition"]) == 1:
        sym = next(iter(parsed["composition"].keys()))
        el = idx["element_by_symbol"].get(sym)
        if el:
            name = el["name"].lower()
            steps = [f"Formula {sym} is the element {name}."]
            return _build_success(
                "formulaToName",
                original,
                sym,
                {"name": name, "systematicName": name, "aliases": [], "kind": "element", "steps": steps},
                parsed,
            )

    if any(s not in idx["nonmetal_order"] for s in parsed["composition"]):
        raise NomenclatureError(
            "unknown_formula",
            f"No single cation/anion pair matches {parsed['formula']}; it may be a mixed-valence compound or a non-stoichiometric phase.",
            [],
        )
    raise NomenclatureError(
        "unknown_formula",
        f"No nomenclature rule or curated entry matches {parsed['formula']}.",
        [],
    )


# ---------------------------------------------------------------------------
# Name -> formula
# ---------------------------------------------------------------------------

def _parse_covalent_name(key: str) -> Optional[Dict[str, Any]]:
    idx = _idx()
    data = _load_data()
    words = [w for w in key.split(" ") if w]
    if len(words) != 2:
        return None
    w1, w2 = words
    e1 = None
    c1 = 1
    if w1 in idx["element_by_norm_name"]:
        e1 = idx["element_by_norm_name"][w1]
    else:
        prefixes = sorted(data["prefixes"], key=lambda p: -len(p["name"]))
        for p in prefixes:
            if w1.startswith(p["name"]) and len(w1) > len(p["name"]):
                rest = w1[len(p["name"]):]
                if rest in idx["element_by_norm_name"]:
                    e1 = idx["element_by_norm_name"][rest]
                    c1 = p["value"]
                    break
    if not e1 or e1["symbol"] not in idx["nonmetal_order"]:
        return None
    second = idx["covalent_second_word"].get(w2)
    if not second:
        return None
    e2 = idx["element_by_symbol"].get(second["symbol"])
    if not e2 or e2["symbol"] not in idx["nonmetal_order"]:
        return None
    if e1["symbol"] == e2["symbol"]:
        return None
    if c1 > 12 or second["count"] > 12:
        return None
    formula = f"{e1['symbol']}{c1 if c1 > 1 else ''}{e2['symbol']}{second['count'] if second['count'] > 1 else ''}"
    steps = [
        f"Covalent name: {c1} {e1['name'].lower()} and {second['count']} {e2['name'].lower()}.",
        f"Formula: {formula}.",
    ]
    return {"formula": formula, "steps": steps, "e1": e1, "e2": e2, "c1": c1, "c2": second["count"]}


def _name_to_formula_internal(value: Any) -> Dict[str, Any]:
    original = str("" if value is None else value)
    raw = original.strip()
    if not raw:
        raise NomenclatureError("empty_input", "Enter a chemical name.")
    state: Optional[str] = None
    st = re.search(r"\s*\((s|l|g|aq)\)\s*$", raw, flags=re.IGNORECASE)
    if st:
        state = st.group(1).lower()
        raw = raw[:st.start()]
    key = _normalize_name_key(raw)
    if not key:
        raise NomenclatureError("empty_input", "Enter a chemical name.")
    idx = _idx()

    hit = idx["entry_by_name"].get(key)
    if hit:
        entry = hit["entry"]
        parsed = _parse_formula_internal(entry["formula"])
        steps = [f"Recognized name '{key}' -> {parsed['formula']} ({entry['name']})."]
        return _entry_success(
            "nameToFormula",
            original,
            entry,
            {**parsed, "state": state, "coefficient": 1},
            steps,
        )

    ion_key = re.sub(r"\s+(ion|anion|cation)$", "", key)
    ion_hit = (
        idx["ion_by_name"].get(ion_key)
        if (re.search(r"\s+(ion|anion|cation)$", key) or key not in idx["element_by_norm_name"])
        else None
    )
    if ion_hit:
        parsed = _parse_formula_internal(_ion_canonical_formula(ion_hit))
        steps = [f"Ion name '{ion_hit['name']}' -> {ion_hit['formula']} (charge {_fmt_signed(ion_hit['charge'])})."]
        return _ion_success(
            "nameToFormula",
            original,
            ion_hit,
            {**parsed, "state": state, "coefficient": 1},
            steps,
        )

    alias_hit = idx["alias_by_name"].get(key)
    if alias_hit:
        base = _formula_to_name_internal(alias_hit["formula"])
        warnings = [alias_hit["note"]] if alias_hit.get("note") else []
        steps = [f"Recognized common name '{key}' -> {alias_hit['formula']} ({base['name']})."]
        return _build_success(
            "nameToFormula",
            original,
            base["formula"],
            {
                "name": base["name"],
                "systematicName": base["systematicName"],
                "aliases": base["aliases"],
                "kind": base["kind"],
                "steps": steps,
                "warnings": warnings,
            },
            {**_parse_formula_internal(base["formula"]), "state": state, "coefficient": 1},
        )

    words = key.split(" ")
    last_word = words[-1]
    if last_word in ("hemihydrate", "sesquihydrate"):
        raise NomenclatureError(
            "invalid_hydrate",
            "Half-integer hydrates are not supported; write a whole-number hydrate multiplier.",
            [],
        )
    if last_word in idx["hydrate_prefix_by_word"] or last_word == "hydrate":
        hydrate_count = 1 if last_word == "hydrate" else idx["hydrate_prefix_by_word"][last_word]
        base_key = " ".join(words[:-1]).strip()
        if not base_key:
            raise NomenclatureError("invalid_hydrate", "A hydrate name needs a base compound before the hydrate word.")
        base = _name_to_formula_internal(base_key)
        if base["hydrateCount"] > 0 or "·" in base["formula"]:
            raise NomenclatureError(
                "invalid_hydrate",
                "Nested hydrate names are not supported; write one hydrate multiplier.",
                [],
            )
        full_formula = f"{base['formula']}·{hydrate_count if hydrate_count > 1 else ''}H2O"
        res = _formula_to_name_internal(full_formula)
        prefix_word = idx["hydrate_prefix_by_count"].get(hydrate_count) or last_word
        steps = [
            *base["steps"],
            f"Hydrate: {prefix_word} adds {hydrate_count} H2O per formula unit -> {full_formula}.",
        ]
        return _build_success(
            "nameToFormula",
            original,
            res["formula"],
            {
                "name": res["name"],
                "systematicName": res["systematicName"],
                "aliases": res["aliases"],
                "kind": res["kind"],
                "steps": steps,
                "warnings": list(base["warnings"]),
            },
            {**_parse_formula_internal(res["formula"]), "state": state, "coefficient": 1},
        )

    ionic: List[Dict[str, Any]] = []
    for i, ch in enumerate(key):
        if ch != " ":
            continue
        left = key[:i].strip()
        right = key[i + 1:].strip()
        if not left or not right:
            continue
        c = idx["cation_by_key"].get(left)
        a = idx["anion_by_key"].get(right)
        if c and a:
            g = _gcd(c["charge"], -a["charge"])
            x = -a["charge"] // g
            y = c["charge"] // g
            formula = _assemble_ionic_formula(c, a, x, y)
            if not any(m["formula"] == formula and m["cation"] is c and m["anion"] is a for m in ionic):
                ionic.append({"cation": c, "anion": a, "x": x, "y": y, "formula": formula})
    if ionic:
        primary = ionic[0]
        res = _formula_to_name_internal(primary["formula"])
        steps = [
            f"Cation: {primary['cation']['name']} -> {_ion_canonical_formula(primary['cation'])} (charge {_fmt_signed(primary['cation']['charge'])}).",
            f"Anion: {primary['anion']['name']} -> {_ion_canonical_formula(primary['anion'])} (charge {_fmt_signed(primary['anion']['charge'])}).",
            f"Charge balance: {primary['x']} x ({_fmt_signed(primary['cation']['charge'])}) + {primary['y']} x ({_fmt_signed(primary['anion']['charge'])}) = 0, giving {res['formula']}.",
        ]
        candidates = []
        if len(ionic) > 1:
            for m in ionic:
                candidates.append({"name": _ionic_name_for(m["cation"], m["anion"]), "formula": m["formula"]})
        return _build_success(
            "nameToFormula",
            original,
            res["formula"],
            {
                "name": res["name"],
                "systematicName": res["systematicName"],
                "aliases": res["aliases"],
                "kind": res["kind"],
                "steps": steps,
                "ambiguous": len(ionic) > 1,
                "candidates": candidates,
            },
            {**_parse_formula_internal(res["formula"]), "state": state, "coefficient": 1},
        )

    covalent = _parse_covalent_name(key)
    if covalent:
        res = _formula_to_name_internal(covalent["formula"])
        return _build_success(
            "nameToFormula",
            original,
            res["formula"],
            {
                "name": res["name"],
                "systematicName": res["systematicName"],
                "aliases": res["aliases"],
                "kind": res["kind"],
                "steps": covalent["steps"],
            },
            {**_parse_formula_internal(res["formula"]), "state": state, "coefficient": 1},
        )

    element_key = re.sub(r"\s+atom$", "", key)
    el = idx["element_by_norm_name"].get(element_key)
    if el:
        formula = el["symbol"]
        steps = [f"Element name '{element_key}' -> {el['symbol']}."]
        return _build_success(
            "nameToFormula",
            original,
            formula,
            {
                "name": el["name"].lower(),
                "systematicName": el["name"].lower(),
                "aliases": [],
                "kind": "element",
                "steps": steps,
            },
            {**_parse_formula_internal(formula), "state": state, "coefficient": 1},
        )

    if key.endswith(" acid"):
        raise NomenclatureError("unknown_name", f"Unrecognized acid name '{key}'.", [])
    for i, ch in enumerate(key):
        if ch != " ":
            continue
        left = key[:i].strip()
        right = key[i + 1:].strip()
        if not left or not right:
            continue
        if left in idx["variable_element_by_name"] and right in idx["anion_by_key"]:
            a = idx["anion_by_key"][right]
            options = idx["variable_element_by_name"][left]
            suggestions = []
            for c in options:
                suggestions.append(f"{c['name']} {a['name']}")
            raise NomenclatureError(
                "ambiguous_name",
                f"Oxidation state is required for {left}; use a Stock numeral such as '{suggestions[0]}' or a classical name.",
                suggestions,
            )
    for i, ch in enumerate(key):
        if ch != " ":
            continue
        left = key[:i].strip()
        right = key[i + 1:].strip()
        if not left or not right:
            continue
        left_el = idx["element_by_norm_name"].get(left)
        if left_el and left_el["symbol"] in idx["nonmetal_order"] and right in idx["anion_by_key"]:
            raise NomenclatureError(
                "ambiguous_name",
                f"The name '{key}' is ambiguous; binary nonmetal compounds need Greek prefixes such as monoxide, dioxide or tetroxide.",
                [],
            )
    for i, ch in enumerate(key):
        if ch != " ":
            continue
        left = key[:i].strip()
        right = key[i + 1:].strip()
        if not left or not right:
            continue
        if left in idx["cation_by_key"] and right not in idx["anion_by_key"]:
            raise NomenclatureError("unknown_anion", f"Unrecognized anion '{right}'.", [])
        if left not in idx["cation_by_key"] and right in idx["anion_by_key"]:
            raise NomenclatureError("unknown_cation", f"Unrecognized cation '{left}'.", [])
    try:
        _parse_formula_internal(original)
        raise NomenclatureError("looks_like_formula", "This input is a chemical formula; use formulaToName or convert.", [])
    except NomenclatureError as err:
        if err.code == "looks_like_formula":
            raise
    raise NomenclatureError("unknown_name", f"No nomenclature rule or curated entry matches '{key}'.", [])


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def _parse_formula_public(value: Any) -> Dict[str, Any]:
    try:
        p = _parse_formula_internal(value)
        return {
            "ok": True,
            "input": p["input"],
            "formula": p["formula"],
            "formulaUnicode": p["formulaUnicode"],
            "formulaMhchem": p["formulaMhchem"],
            "formulaLatex": p["formulaLatex"],
            "formulaHtml": p["formulaHtml"],
            "coefficient": p["coefficient"],
            "state": p["state"],
            "charge": p["charge"],
            "composition": p["composition"],
            "atomCount": p["atomCount"],
            "elements": p["elements"],
            "hydrateCount": p["hydrateCount"],
            "baseFormula": p["baseFormula"],
        }
    except NomenclatureError as err:
        res = _error_result("parseFormula", value, err)
        del res["direction"]
        return res


def parse_formula(text: Any) -> Dict[str, Any]:
    return _parse_formula_public(text)


def name_to_formula(name: Any, options: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    try:
        return _name_to_formula_internal(name)
    except NomenclatureError as err:
        return _error_result("nameToFormula", name, err)


def formula_to_name(formula: Any, options: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    try:
        return _formula_to_name_internal(formula)
    except NomenclatureError as err:
        if err.code in ("invalid_formula", "empty_input"):
            try:
                _name_to_formula_internal(formula)
                return _error_result(
                    "formulaToName",
                    formula,
                    NomenclatureError("looks_like_name", "This input is a chemical name; use nameToFormula or convert.", []),
                )
            except NomenclatureError:
                pass
        return _error_result("formulaToName", formula, err)


def formula_name(formula: Any) -> Optional[str]:
    """Best-effort common name for a formula; returns ``None`` when it cannot be named."""
    text = "" if formula is None else str(formula).strip()
    if not text:
        return None
    try:
        result = formula_to_name(text)
    except Exception:  # noqa: BLE001 - naming is best effort
        return None
    if isinstance(result, dict) and result.get("ok"):
        name = result.get("name")
        if isinstance(name, str) and name.strip():
            return name.strip()
    return None


def convert(text: Any, options: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    try:
        _parse_formula_internal(text)
    except NomenclatureError:
        return name_to_formula(text, options)
    return formula_to_name(text, options)


def format_formula(text: Any, style: str = "plain") -> Dict[str, Any]:
    if style not in FORMAT_STYLES:
        err = NomenclatureError("unknown_style", f"Unknown formula style '{style}'.", FORMAT_STYLES)
        res = _error_result("formatFormula", text, err)
        res["style"] = style
        return res
    try:
        p = _parse_formula_internal(text)
        if style == "plain":
            rendered = f"{p['coefficient'] if p['coefficient'] != 1 else ''}{p['formula']}"
        else:
            key = {
                "unicode": "formulaUnicode",
                "latex": "formulaLatex",
                "mhchem": "formulaMhchem",
                "html": "formulaHtml",
            }[style]
            rendered = p[key]
        return {"ok": True, "input": str("" if text is None else text), "style": style, "formula": p["formula"], "text": rendered}
    except NomenclatureError as err:
        try:
            res = _name_to_formula_internal(text)
            p = _parse_formula_internal(res["formula"])
            key = {
                "plain": None,
                "unicode": "formulaUnicode",
                "latex": "formulaLatex",
                "mhchem": "formulaMhchem",
                "html": "formulaHtml",
            }[style]
            rendered = p["formula"] if key is None else p[key]
            return {"ok": True, "input": str("" if text is None else text), "style": style, "formula": p["formula"], "text": rendered}
        except NomenclatureError as err2:
            out = _error_result("formatFormula", text, err2)
            out["style"] = style
            return out


def element_by_name(name: Any) -> Optional[Dict[str, Any]]:
    el = _idx()["element_by_norm_name"].get(_normalize_name_key(name))
    if not el:
        return None
    return {"z": el["z"], "symbol": el["symbol"], "name": el["name"], "aliases": list(el.get("aliases", []))}


def element_by_symbol(symbol: Any) -> Optional[Dict[str, Any]]:
    el = _idx()["element_by_symbol"].get(str("" if symbol is None else symbol).strip())
    if not el:
        return None
    return {"z": el["z"], "symbol": el["symbol"], "name": el["name"], "aliases": list(el.get("aliases", []))}


def list_elements() -> List[Dict[str, Any]]:
    return [
        {"z": el["z"], "symbol": el["symbol"], "name": el["name"], "aliases": list(el.get("aliases", []))}
        for el in _load_data()["elements"]
    ]


def data_meta() -> Dict[str, Any]:
    return json.loads(json.dumps(_load_data()["meta"]))
