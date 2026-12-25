"""Molar mass and percent composition for chemical formulas.

Pure standard-library Python companion of ``app/js/core/chem_molar_mass.js``.
Both modules read the same data files (``data/atomic_weights.json`` and
``data/isotope_masses.json``) and implement the same exact-decimal arithmetic,
so they return identical formatted values.

The formula parser understands elements, nested ``()`` and ``[]`` groups,
hydrates (``CuSO4·5H2O``), charges (``Fe2+``, ``Fe^2+``, ``Fe^{2+}``,
``SO4^2-``, ``[Fe(CN)6]3-``, ``MnO4^-``), isotopes (``^238U``,
``^{238}_{92}U``, ``[13C]``, ``D2O``), coefficients (``2H2O``), state symbols
(``(s)``, ``(l)``, ``(g)``, ``(aq)``) and Unicode or simple LaTeX input
(``H₂O``, ``SO₄²⁻``, ``\\ce{...}``, ``H_2O``).

Atomic weights: CIAAW/IUPAC standard atomic weights (2021, 2024 revisions),
see ``data/atomic_weights.json`` and ``docs/DATA-NOTES.md``.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Tuple

try:  # package import, or standalone import with equation_editor/ on sys.path
    from .resources import resource_path
except ImportError:  # pragma: no cover - source-tree script import
    from resources import resource_path

# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------


class FormulaParseError(ValueError):
    """Raised when a formula cannot be parsed."""

    def __init__(self, message: str, input_text: str = "", index: int = -1) -> None:
        super().__init__(message)
        self.input = input_text
        self.index = index


# ---------------------------------------------------------------------------
# Data
# ---------------------------------------------------------------------------

def _load_json(name: str) -> Dict[str, Any]:
    path = resource_path("data", name)
    try:
        with path.open(encoding="utf-8") as fh:
            return json.load(fh)
    except FileNotFoundError as exc:  # pragma: no cover - packaging error
        raise FileNotFoundError(
            f"Required chemistry data file not found: {path}. "
            "Reinstall Formularly or set FORMULARLY_RESOURCE_ROOT."
        ) from exc


ATOMIC_WEIGHTS = _load_json("atomic_weights.json")
ISOTOPE_MASSES = _load_json("isotope_masses.json")

ELEMENT_DATA: List[Dict[str, Any]] = ATOMIC_WEIGHTS["elements"]
ISOTOPE_DATA: List[Dict[str, Any]] = ISOTOPE_MASSES["isotopes"]
DATA_SOURCE: Dict[str, Any] = ATOMIC_WEIGHTS["source"]

ELEMENTS_BY_SYMBOL: Dict[str, Dict[str, Any]] = {el["symbol"]: el for el in ELEMENT_DATA}
ELEMENTS_BY_Z: Dict[int, Dict[str, Any]] = {int(el["Z"]): el for el in ELEMENT_DATA}
ISOTOPES_BY_KEY: Dict[str, Dict[str, Any]] = {
    f"{iso['element']}-{iso['massNumber']}": iso for iso in ISOTOPE_DATA
}

SCALE_DIGITS = 15
SCALE = 10 ** SCALE_DIGITS

# CODATA 2018 electron molar mass, g/mol (used only for a literal e- term).
ELECTRON_MOLAR_MASS = "0.000548579909065"
ELECTRON_SCALED = int("000548579909065")

# ---------------------------------------------------------------------------
# Exact-decimal helpers (integers scaled by 10^15)
# ---------------------------------------------------------------------------

_DECIMAL_RE = re.compile(r"^([+-]?)(\d+)(?:\.(\d*))?(?:[eE]([+-]?\d+))?$")


def decimal_to_scaled(value: Any, input_for_error: str = "") -> int:
    """Parse a decimal string (optionally with exponent) into a scaled integer."""
    s = str(value).strip()
    m = _DECIMAL_RE.match(s)
    if not m:
        suffix = f' in "{input_for_error}"' if input_for_error else ""
        raise ValueError(f'Not a decimal number: "{value}"{suffix}')
    sign = -1 if m.group(1) == "-" else 1
    frac = m.group(3) or ""
    exp = int(m.group(4)) if m.group(4) else 0
    digits = m.group(2) + frac
    point_pos = len(m.group(2)) + exp
    if point_pos <= 0:
        int_part = "0"
        frac_part = "0" * (-point_pos) + digits
    elif point_pos >= len(digits):
        int_part = digits + "0" * (point_pos - len(digits))
        frac_part = ""
    else:
        int_part = digits[:point_pos]
        frac_part = digits[point_pos:]
    if len(frac_part) > SCALE_DIGITS:
        keep = frac_part[:SCALE_DIGITS]
        rest = frac_part[SCALE_DIGITS:]
        scaled = int((int_part + keep).lstrip("0") or "0")
        if rest and rest[0] >= "5":
            scaled += 1
        return sign * scaled
    padded = (int_part + frac_part.ljust(SCALE_DIGITS, "0")).lstrip("0") or "0"
    return sign * int(padded)


def canonical_decimal(scaled: int, scale_digits: int = SCALE_DIGITS) -> str:
    """Exact decimal string for a scaled integer, trailing fractional zeros removed."""
    neg = scaled < 0
    s = str(abs(scaled)).rjust(scale_digits + 1, "0")
    int_part = s[:-scale_digits] or "0"
    frac = s[-scale_digits:].rstrip("0")
    return ("-" if neg else "") + int_part + ("." + frac if frac else "")


def _significant_digit_count(canonical: str) -> int:
    abs_s = canonical.lstrip("-")
    ip, _, fp = abs_s.partition(".")
    digits = ip.lstrip("0") + fp
    if not digits:
        return 0
    return len(digits.rstrip("0")) or len(digits)


def _decimal_exponent(canonical: str) -> int:
    abs_s = canonical.lstrip("-")
    ip, _, fp = abs_s.partition(".")
    int_trim = ip.lstrip("0")
    if int_trim:
        return len(int_trim) - 1
    m = re.search(r"[1-9]", fp)
    return -(m.start() + 1) if m else 0


def _round_to_significant(scaled: int, sig_figs: int) -> int:
    if scaled == 0:
        return 0
    canon = canonical_decimal(scaled)
    if _significant_digit_count(canon) <= sig_figs:
        return scaled
    exp = _decimal_exponent(canon)
    g_exp = SCALE_DIGITS + exp - sig_figs + 1
    if g_exp <= 0:
        return scaled
    g = 10 ** g_exp
    neg = scaled < 0
    a = -scaled if neg else scaled
    q, r = divmod(a, g)
    if 2 * r >= g:
        q += 1
    out = q * g
    return -out if neg else out


def format_scaled(scaled: int, sig_figs: int = 5, decimals: Optional[int] = None) -> str:
    """Format a scaled integer with significant figures or fixed decimals."""
    if decimals is not None:
        d = max(0, int(decimals))
        neg = scaled < 0
        a = -scaled if neg else scaled
        if d == 0:
            q, r = divmod(a, SCALE)
            if 2 * r >= SCALE:
                q += 1
            return ("-" if neg else "") + str(q)
        factor = 10 ** d
        q, r = divmod(a * factor, SCALE)
        if 2 * r >= SCALE:
            q += 1
        s = str(q).rjust(d + 1, "0")
        return ("-" if neg else "") + s[:-d] + "." + s[-d:]
    sf = max(1, int(sig_figs or 5))
    return canonical_decimal(_round_to_significant(scaled, sf))


def format_fixed_ratio(num: int, den: int, decimals: int) -> str:
    """Round num/den to ``decimals`` decimal places (half-up) and format it."""
    if den == 0:
        raise ZeroDivisionError("Division by zero")
    d = max(0, int(decimals))
    if d == 0:
        q, r = divmod(num, den)
        if 2 * r >= den:
            q += 1
        return str(q)
    factor = 10 ** d
    q, r = divmod(num * factor, den)
    if 2 * r >= den:
        q += 1
    s = str(q).rjust(d + 1, "0")
    return s[:-d] + "." + s[-d:]


def format_fixed_units(units: int, decimals: int) -> str:
    d = max(0, int(decimals))
    neg = units < 0
    s = str(abs(units)).rjust(d + 1, "0")
    body = s if d == 0 else s[:-d] + "." + s[-d:]
    return ("-" if neg else "") + body


# ---------------------------------------------------------------------------
# Public element lookups
# ---------------------------------------------------------------------------


def all_elements() -> List[Dict[str, Any]]:
    return [dict(el) for el in ELEMENT_DATA]


def element_by_symbol(symbol: str) -> Optional[Dict[str, Any]]:
    return ELEMENTS_BY_SYMBOL.get(str(symbol))


def element_by_z(z: int) -> Optional[Dict[str, Any]]:
    try:
        return ELEMENTS_BY_Z.get(int(z))
    except (TypeError, ValueError):
        return None


def is_element_symbol(symbol: str) -> bool:
    return str(symbol) in ELEMENTS_BY_SYMBOL


def atomic_number(symbol: str) -> int:
    el = ELEMENTS_BY_SYMBOL.get(str(symbol))
    return int(el["Z"]) if el else 0


def element_name(symbol: str) -> str:
    el = ELEMENTS_BY_SYMBOL.get(str(symbol))
    return el["name"] if el else str(symbol)


def atomic_weight(symbol: str) -> Optional[float]:
    el = ELEMENTS_BY_SYMBOL.get(str(symbol))
    return float(el["weight"]) if el else None


def atomic_weight_string(symbol: str) -> Optional[str]:
    el = ELEMENTS_BY_SYMBOL.get(str(symbol))
    return el["weight"] if el else None


def isotope_mass(element: str, mass_number: int) -> Optional[float]:
    iso = ISOTOPES_BY_KEY.get(f"{element}-{int(mass_number)}")
    return float(iso["mass"]) if iso else None


def atomic_weight_range(symbol: str) -> Optional[Dict[str, Any]]:
    el = ELEMENTS_BY_SYMBOL.get(str(symbol))
    if not el:
        return None
    if el.get("interval"):
        lo, hi = el["interval"]
        return {"low": float(lo), "high": float(hi), "kind": "interval"}
    unc = el.get("uncertainty")
    if unc is not None:
        w = decimal_to_scaled(el["weight"])
        u = decimal_to_scaled(str(unc))
        return {
            "low": float(canonical_decimal(w - u)),
            "high": float(canonical_decimal(w + u)),
            "kind": "uncertainty",
        }
    w = float(el["weight"])
    return {"low": w, "high": w, "kind": "mass-number"}


# ---------------------------------------------------------------------------
# Formula normalisation
# ---------------------------------------------------------------------------

SUBSCRIPT_DIGITS = {
    "₀": "0", "₁": "1", "₂": "2", "₃": "3", "₄": "4",
    "₅": "5", "₆": "6", "₇": "7", "₈": "8", "₉": "9",
}
SUPERSCRIPT_CHARS = {
    "⁰": "0", "¹": "1", "²": "2", "³": "3", "⁴": "4",
    "⁵": "5", "⁶": "6", "⁷": "7", "⁸": "8", "⁹": "9",
    "⁺": "+", "⁻": "-",
}


def normalize_formula(value: Any) -> str:
    """Normalise plain-text, Unicode-script or simple LaTeX chemistry input."""
    s = str(value if value is not None else "").strip()
    if not s:
        return ""
    s = re.sub(r"^\$+", "", s)
    s = re.sub(r"\$+$", "", s).strip()
    s = re.sub(r"^\\\(", "", s)
    s = re.sub(r"\\\)$", "", s).strip()
    for _ in range(8):
        m = re.match(r"\\(?:ce|pu|mathrm|text|mathbf|mathit|operatorname|cee)\s*\{([\s\S]*)\}$", s)
        if not m:
            break
        s = m.group(1).strip()
    s = s.replace("\\left", "").replace("\\right", "")
    s = re.sub(r"\\[,;:!]", " ", s)
    s = re.sub(r"\\(?:quad|qquad|space)\b", " ", s)
    s = re.sub(r"\\(?:cdot|cdotp|bullet|ast)\b", "·", s)
    for _ in range(8):
        nxt = re.sub(r"\\(?:mathrm|text|mathbf|mathit|operatorname)\s*\{([^{}]*)\}", r"\1", s)
        if nxt == s:
            break
        s = nxt
    s = re.sub(
        r"[⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻]+",
        lambda m: "^" + "".join(SUPERSCRIPT_CHARS[c] for c in m.group(0)),
        s,
    )
    s = re.sub(r"[₀₁₂₃₄₅₆₇₈₉]", lambda m: SUBSCRIPT_DIGITS[m.group(0)], s)
    s = s.replace("−", "-").replace("–", "-")
    s = re.sub(r"[•∙⋅●]", "·", s)
    s = re.sub(r"[↑↓]", lambda m: " ↑ " if m.group(0) == "↑" else " ↓ ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


# ---------------------------------------------------------------------------
# Formula parser
# ---------------------------------------------------------------------------


def _read_sign_run(src: str, i: int) -> Optional[Tuple[int, int]]:
    ch = src[i] if i < len(src) else ""
    if not ch or ch not in "+-−":
        return None
    sign = 1 if ch == "+" else -1
    j = i
    while j < len(src) and src[j] in "+-−":
        s = 1 if src[j] == "+" else -1
        if s != sign:
            break
        j += 1
    return sign, j - i


def _is_terminal_position(src: str, i: int) -> bool:
    j = i
    while j < len(src) and src[j] in " \t":
        j += 1
    if j >= len(src):
        return True
    return src[j] in ")]·.*,;"


def _read_caret_charge(src: str, i: int, input_for_error: str) -> Tuple[int, int]:
    # src[i] == '^'
    j = i + 1
    braced = False
    if j < len(src) and src[j] == "{":
        braced = True
        j += 1
    d1 = ""
    while j < len(src) and src[j].isdigit():
        d1 += src[j]
        j += 1
    sign = ""
    if j < len(src) and src[j] in "+-−":
        sign = "+" if src[j] == "+" else "-"
        j += 1
    d2 = ""
    while j < len(src) and src[j].isdigit():
        d2 += src[j]
        j += 1
    if braced:
        if j >= len(src) or src[j] != "}":
            raise FormulaParseError(f'Unclosed charge group in "{src}"', input_for_error, i)
        j += 1
    if not sign:
        raise FormulaParseError(f'Expected a charge sign after "^" in "{src}"', input_for_error, i)
    if d1 and d2:
        raise FormulaParseError(f'Ambiguous charge after "^" in "{src}"', input_for_error, i)
    digits = d1 or d2
    magnitude = int(digits) if digits else 1
    if magnitude < 1:
        raise FormulaParseError(f'Invalid charge magnitude in "{src}"', input_for_error, i)
    return (1 if sign == "+" else -1) * magnitude, j


def _read_count_and_charge(
    src: str, i: int, atoms_seen_before: int, input_for_error: str
) -> Tuple[int, int, int]:
    count_str = ""
    if i < len(src) and src[i] == "_":
        i += 1
        if i < len(src) and src[i] == "{":
            j = src.find("}", i)
            if j < 0:
                raise FormulaParseError(f'Unclosed subscript in "{src}"', input_for_error, i)
            count_str = src[i + 1:j]
            i = j + 1
        else:
            m = re.match(r"\d+", src[i:])
            if not m:
                raise FormulaParseError(
                    f'Expected subscript digits after "_" in "{src}"', input_for_error, i
                )
            count_str = m.group(0)
            i += len(count_str)
        if not count_str.isdigit():
            raise FormulaParseError(f'Invalid subscript "{count_str}" in "{src}"', input_for_error, i)
    elif i < len(src) and src[i].isdigit():
        m = re.match(r"\d+", src[i:])
        assert m is not None
        count_str = m.group(0)
        i += len(count_str)
    count = int(count_str) if count_str else 1
    # Caret: either a charge or the next isotope prefix (^{13}C^{18}O2).
    if i < len(src) and src[i] == "^":
        if _try_parse_caret_isotope(src, i):
            return count, 0, i
        charge, nxt = _read_caret_charge(src, i, input_for_error)
        return count, charge, nxt
    # Sign-then-digits charge
    m = re.match(r"([+-])(\d+)", src[i:])
    if m and _is_terminal_position(src, i + len(m.group(0))):
        sign = 1 if m.group(1) == "+" else -1
        return count, sign * int(m.group(2)), i + len(m.group(0))
    # Trailing sign(s)
    run = _read_sign_run(src, i)
    if run is not None:
        sign, run_len = run
        terminal = _is_terminal_position(src, i + run_len)
        if not terminal:
            return count, sign * run_len, i + run_len
        if run_len > 1:
            magnitude = run_len
        elif count_str:
            last_digit = count_str[-1]
            if len(count_str) == 1:
                if atoms_seen_before == 0:
                    magnitude = int(count_str)
                    count = 1
                else:
                    magnitude = 1
            elif len(count_str) == 2 and last_digit != "0":
                count = int(count_str[0])
                magnitude = int(count_str[1])
            else:
                magnitude = 1
        else:
            magnitude = 1
        if magnitude < 1:
            raise FormulaParseError(f'Invalid charge magnitude in "{src}"', input_for_error, i)
        return count, sign * magnitude, i + run_len
    return count, 0, i


def _find_closing_bracket(src: str, i: int, input_for_error: str) -> int:
    stack: List[str] = []
    for j in range(i, len(src)):
        c = src[j]
        if c == "(":
            stack.append(")")
        elif c == "[":
            stack.append("]")
        elif c in ")]":
            if not stack or stack[-1] != c:
                raise FormulaParseError(f'Mismatched bracket "{c}" in "{src}"', input_for_error, j)
            stack.pop()
            if not stack:
                return j
    raise FormulaParseError(f'Unclosed bracket in "{src}"', input_for_error, i)


def _read_group_suffix(src: str, i: int, input_for_error: str) -> Tuple[int, int, int]:
    mult = 1
    suffix_charge = 0
    if i < len(src) and src[i] == "^":
        charge, nxt = _read_caret_charge(src, i, input_for_error)
        return mult, charge, nxt
    mult_str = ""
    if i < len(src) and src[i] == "_":
        i += 1
        if i < len(src) and src[i] == "{":
            j = src.find("}", i)
            if j < 0:
                raise FormulaParseError(f'Unclosed subscript in "{src}"', input_for_error, i)
            mult_str = src[i + 1:j]
            i = j + 1
        else:
            m = re.match(r"\d+", src[i:])
            if not m:
                raise FormulaParseError(
                    f'Expected subscript digits after "_" in "{src}"', input_for_error, i
                )
            mult_str = m.group(0)
            i += len(mult_str)
        if not mult_str.isdigit():
            raise FormulaParseError(f'Invalid subscript "{mult_str}" in "{src}"', input_for_error, i)
    elif i < len(src) and src[i].isdigit():
        m = re.match(r"\d+", src[i:])
        assert m is not None
        mult_str = m.group(0)
        i += len(mult_str)
    if mult_str and i < len(src) and src[i] == "^":
        charge, nxt = _read_caret_charge(src, i, input_for_error)
        return int(mult_str), charge, nxt
    if mult_str:
        run = _read_sign_run(src, i)
        if run is not None and _is_terminal_position(src, i + run[1]):
            sign, run_len = run
            magnitude = run_len if run_len > 1 else int(mult_str)
            return 1, sign * magnitude, i + run_len
        mult = int(mult_str)
    if i < len(src) and src[i] == "^":
        charge, nxt = _read_caret_charge(src, i, input_for_error)
        return mult, charge, nxt
    m = re.match(r"([+-])(\d+)", src[i:])
    if m and _is_terminal_position(src, i + len(m.group(0))):
        sign = 1 if m.group(1) == "+" else -1
        return mult, sign * int(m.group(2)), i + len(m.group(0))
    run = _read_sign_run(src, i)
    if run is not None:
        sign, run_len = run
        return mult, sign * run_len, i + run_len
    return mult, suffix_charge, i


def _valid_symbol_from(candidate: str) -> Optional[str]:
    if candidate in ELEMENTS_BY_SYMBOL:
        return candidate
    if len(candidate) == 2 and candidate[0] in ELEMENTS_BY_SYMBOL:
        return candidate[0]
    return None


def _try_parse_caret_isotope(src: str, i: int) -> Optional[Dict[str, Any]]:
    m = re.match(r"\^(?:\{(\d+)\}|(\d+))(?:_{?(\d+)\}?)?([A-Z][a-z]?)", src[i:])
    if not m:
        return None
    mass_number = int(m.group(1) or m.group(2))
    atomic = int(m.group(3)) if m.group(3) else None
    raw_sym = m.group(4)
    sym = _valid_symbol_from(raw_sym)
    if not sym:
        return None
    consumed = len(m.group(0)) - (len(raw_sym) - len(sym))
    return {"element": sym, "massNumber": mass_number, "atomicNumber": atomic, "next": i + consumed}


def _try_parse_underscore_isotope(src: str, i: int) -> Optional[Dict[str, Any]]:
    m = re.match(r"_(?:\{(\d+)\}|(\d+))\^(?:\{(\d+)\}|(\d+))([A-Z][a-z]?)", src[i:])
    if not m:
        return None
    atomic = int(m.group(1) or m.group(2))
    mass_number = int(m.group(3) or m.group(4))
    raw_sym = m.group(5)
    sym = _valid_symbol_from(raw_sym)
    if not sym:
        return None
    consumed = len(m.group(0)) - (len(raw_sym) - len(sym))
    return {"element": sym, "massNumber": mass_number, "atomicNumber": atomic, "next": i + consumed}


def _try_parse_bracket_isotope(src: str, i: int) -> Optional[Dict[str, Any]]:
    m = re.match(r"\[(\d+)([A-Z][a-z]?)\]", src[i:])
    if not m:
        return None
    raw_sym = m.group(2)
    sym = _valid_symbol_from(raw_sym)
    if not sym or len(sym) != len(raw_sym):
        return None
    return {"element": sym, "massNumber": int(m.group(1)), "next": i + len(m.group(0))}


def _parse_sequence(src: str, input_for_error: str) -> Dict[str, Any]:
    counts: Dict[str, int] = {}
    order: List[str] = []
    isotopes: Dict[str, Dict[str, Any]] = {}
    charge = 0
    atoms_seen = 0
    free_electrons = 0
    i = 0
    n = len(src)

    def add_count(key: str, sym: str, count: int, iso_meta: Optional[Dict[str, Any]] = None) -> None:
        nonlocal atoms_seen
        if not isinstance(count, int) or count <= 0:
            raise FormulaParseError(f'Invalid atom count {count} in "{src}"', input_for_error, i)
        counts[key] = counts.get(key, 0) + count
        if sym not in order:
            order.append(sym)
        atoms_seen += count
        if iso_meta:
            if key in isotopes:
                isotopes[key]["count"] += count
            else:
                isotopes[key] = {
                    "element": sym,
                    "massNumber": iso_meta["massNumber"],
                    "count": count,
                    "label": iso_meta.get("label"),
                }

    while i < n:
        ch = src[i]
        if ch in " \t":
            i += 1
            continue

        if ch == "[":
            iso = _try_parse_bracket_isotope(src, i)
            if iso:
                i = iso["next"]
                cnt, q, i = _read_count_and_charge(src, i, atoms_seen, input_for_error)
                add_count(f'{iso["element"]}-{iso["massNumber"]}', iso["element"], cnt,
                          {"massNumber": iso["massNumber"]})
                charge += q
                continue

        if ch in "([":
            close_index = _find_closing_bracket(src, i, input_for_error)
            inner = src[i + 1:close_index]
            inner_res = _parse_sequence(inner, input_for_error)
            i = close_index + 1
            mult, suffix_charge, i = _read_group_suffix(src, i, input_for_error)
            for key, cnt in inner_res["counts"].items():
                counts[key] = counts.get(key, 0) + cnt * mult
            for sym in inner_res["order"]:
                if sym not in order:
                    order.append(sym)
            for key, meta in inner_res["isotopes"].items():
                if key in isotopes:
                    isotopes[key]["count"] += meta["count"] * mult
                else:
                    isotopes[key] = dict(meta, count=meta["count"] * mult)
            atoms_seen += inner_res["atomsSeen"] * mult
            charge += inner_res["charge"] * mult + suffix_charge
            free_electrons += inner_res["freeElectrons"] * mult
            continue

        if ch == "^":
            iso = _try_parse_caret_isotope(src, i)
            if not iso:
                raise FormulaParseError(f'Unexpected "^" in "{src}"', input_for_error, i)
            i = iso["next"]
            cnt, q, i = _read_count_and_charge(src, i, atoms_seen, input_for_error)
            add_count(f'{iso["element"]}-{iso["massNumber"]}', iso["element"], cnt,
                      {"massNumber": iso["massNumber"]})
            charge += q
            continue

        if ch == "_":
            iso = _try_parse_underscore_isotope(src, i)
            if not iso:
                raise FormulaParseError(f'Unexpected "_" in "{src}"', input_for_error, i)
            i = iso["next"]
            cnt, q, i = _read_count_and_charge(src, i, atoms_seen, input_for_error)
            add_count(f'{iso["element"]}-{iso["massNumber"]}', iso["element"], cnt,
                      {"massNumber": iso["massNumber"]})
            charge += q
            continue

        if ch == "e":
            m = re.match(r"e(?:\^)?\{?([+-])\}?", src[i:])
            if m:
                sign = 1 if m.group(1) == "+" else -1
                charge += sign
                free_electrons += 1
                atoms_seen += 1
                i += len(m.group(0))
                continue

        em = re.match(r"[A-Z][a-z]?", src[i:])
        if em:
            candidate = em.group(0)
            sym = None
            iso_mass = None
            iso_label = None
            if candidate in ELEMENTS_BY_SYMBOL:
                sym = candidate
            elif len(candidate) == 2 and candidate[0] in ELEMENTS_BY_SYMBOL:
                candidate = candidate[0]
                sym = candidate
            elif candidate == "D":
                candidate = "D"
                sym = "H"
                iso_mass = 2
                iso_label = "D"
            elif candidate == "T":
                candidate = "T"
                sym = "H"
                iso_mass = 3
                iso_label = "T"
            else:
                raise FormulaParseError(
                    f'Unknown element symbol "{candidate}" in "{src}"', input_for_error, i
                )
            i += len(candidate)
            cnt, q, i = _read_count_and_charge(src, i, atoms_seen, input_for_error)
            if iso_mass is not None:
                add_count(f"{sym}-{iso_mass}", sym, cnt,
                          {"massNumber": iso_mass, "label": iso_label})
            else:
                add_count(sym, sym, cnt)
            charge += q
            continue

        raise FormulaParseError(
            f'Unexpected character "{ch}" in formula "{src}"', input_for_error, i
        )

    return {
        "counts": counts,
        "charge": charge,
        "order": order,
        "atomsSeen": atoms_seen,
        "isotopes": isotopes,
        "freeElectrons": free_electrons,
    }


def _split_hydrate_parts(text: str) -> List[str]:
    parts: List[str] = []
    depth = 0
    cur = ""
    for ch in text:
        if ch in "([":
            depth += 1
        elif ch in ")]":
            depth = max(0, depth - 1)
        if depth == 0 and ch in "·.*⋅":
            parts.append(cur)
            cur = ""
        else:
            cur += ch
    parts.append(cur)
    return [p.strip() for p in parts if p.strip()]


def _is_water_composition(elements: Mapping[str, int], charge: int) -> bool:
    if charge != 0:
        return False
    keys = list(elements.keys())
    return len(keys) == 2 and "H" in elements and "O" in elements and elements["H"] == 2 * elements["O"] and elements["O"] > 0


def parse_formula(value: str) -> Dict[str, Any]:
    """Parse a single chemical species into elements, counts, charge and components."""
    if not isinstance(value, str):
        raise TypeError("Formula must be a string")
    original = value
    if not value.strip():
        raise FormulaParseError("Empty formula", original, 0)
    normalized = normalize_formula(value)
    if not normalized:
        raise FormulaParseError("Empty formula", original, 0)
    if re.search(r"->|<-|→|←|⇌|⇄|=>|⟶|⟹|⟺|=", normalized):
        raise FormulaParseError(
            f'"{value}" looks like an equation; parse a single species at a time', original, 0
        )

    states: List[str] = []
    work = re.sub(
        r"\(\s*(s|l|g|aq|cr|am)\s*\)",
        lambda m: (states.append(m.group(1)), " ")[1],
        normalized,
    )
    work = re.sub(r"↑", lambda _m: (states.append("g"), " ")[1], work)
    work = re.sub(r"↓", lambda _m: (states.append("s"), " ")[1], work)
    work = re.sub(r"\s+", " ", work).strip()
    if not work:
        raise FormulaParseError(f'No chemical formula in "{value}"', original, 0)

    dash_iso = re.match(r"^([A-Z][a-z]?)-(\d+)$", work)
    if dash_iso:
        sym = _valid_symbol_from(dash_iso.group(1))
        mass_number = int(dash_iso.group(2))
        if sym and mass_number >= atomic_number(sym):
            elements = {sym: 1}
            return {
                "input": original,
                "formula": work,
                "coefficient": 1,
                "elements": elements,
                "element_order": [sym],
                "counts": {f"{sym}-{mass_number}": 1},
                "charge": 0,
                "state": states[0] if states else None,
                "states": states,
                "components": [{
                    "formula": work,
                    "coefficient": 1,
                    "elements": dict(elements),
                    "countMap": {f"{sym}-{mass_number}": 1},
                    "charge": 0,
                    "water": False,
                }],
                "water_of_crystallization": 0,
                "isotopes": [{"element": sym, "massNumber": mass_number, "count": 1, "label": None}],
                "has_isotopes": True,
                "free_electrons": 0,
            }

    coefficient = 1
    lead = re.match(r"^(\d+(?:\.\d+)?)\s*", work)
    if lead:
        rest = work[len(lead.group(0)):].strip()
        if not rest:
            raise FormulaParseError("A coefficient must be followed by a formula", original, 0)
        coefficient = float(lead.group(1))
        if not (coefficient > 0):
            raise FormulaParseError(f'Invalid coefficient "{lead.group(1)}"', original, 0)
        if coefficient == int(coefficient):
            coefficient = int(coefficient)
        work = rest

    raw_parts = _split_hydrate_parts(work)
    if not raw_parts:
        raise FormulaParseError(f'No chemical formula in "{value}"', original, 0)

    total_counts: Dict[str, int] = {}
    total_isotopes: Dict[str, Dict[str, Any]] = {}
    element_order: List[str] = []
    components: List[Dict[str, Any]] = []
    total_charge = 0
    free_electrons = 0
    water_of_crystallization = 0

    for idx, raw_part in enumerate(raw_parts):
        part_body = raw_part
        part_coeff: Any = 1
        pm = re.match(r"^(\d+(?:\.\d+)?)\s*", part_body)
        if pm:
            rest = part_body[len(pm.group(0)):].strip()
            if not rest:
                raise FormulaParseError(f'Hydrate multiplier "{pm.group(1)}" has no formula', original, 0)
            part_coeff = float(pm.group(1))
            if not (part_coeff > 0):
                raise FormulaParseError(f'Invalid hydrate multiplier "{pm.group(1)}"', original, 0)
            if part_coeff == int(part_coeff):
                part_coeff = int(part_coeff)
            part_body = rest
        if idx == 0:
            part_coeff = 1

        res = _parse_sequence(part_body, original)
        part_elements: Dict[str, int] = {sym: 0 for sym in res["order"]}
        for key, cnt in res["counts"].items():
            sym = key[:key.rfind("-")] if "-" in key else key
            part_elements[sym] = part_elements.get(sym, 0) + cnt
            total_counts[key] = total_counts.get(key, 0) + cnt * part_coeff
            if sym not in element_order:
                element_order.append(sym)
        for key, meta in res["isotopes"].items():
            if key in total_isotopes:
                total_isotopes[key]["count"] += meta["count"] * part_coeff
            else:
                total_isotopes[key] = dict(meta, count=meta["count"] * part_coeff)
        total_charge += res["charge"] * part_coeff
        free_electrons += res["freeElectrons"] * part_coeff
        water = _is_water_composition(part_elements, res["charge"])
        if idx > 0 and water:
            water_of_crystallization += part_elements.get("O", 0) * part_coeff
        components.append({
            "formula": part_body,
            "coefficient": 1 if idx == 0 else part_coeff,
            "elements": part_elements,
            "countMap": dict(res["counts"]),
            "charge": res["charge"],
            "water": water,
        })

    elements: Dict[str, int] = {sym: 0 for sym in element_order}
    counts: Dict[str, int] = {}
    for key, cnt in total_counts.items():
        counts[key] = cnt
        sym = key[:key.rfind("-")] if "-" in key else key
        elements[sym] += cnt

    return {
        "input": original,
        "formula": work,
        "coefficient": coefficient,
        "elements": elements,
        "element_order": element_order,
        "counts": counts,
        "charge": total_charge,
        "state": states[0] if states else None,
        "states": states,
        "components": components,
        "water_of_crystallization": water_of_crystallization,
        "isotopes": list(total_isotopes.values()),
        "has_isotopes": bool(total_isotopes),
        "free_electrons": free_electrons,
    }


# ---------------------------------------------------------------------------
# Species normalisation for mappings and count objects
# ---------------------------------------------------------------------------


def _normalise_counts_object(counts: Mapping[str, Any], input_label: str) -> Dict[str, int]:
    out: Dict[str, int] = {}
    for raw_key, raw_count in counts.items():
        key = str(raw_key)
        try:
            count = float(raw_count)
        except (TypeError, ValueError):
            raise ValueError(f'Invalid count for "{key}" in {input_label}') from None
        if count < 0 or count != count or count == float("inf"):
            raise ValueError(f'Invalid count for "{key}" in {input_label}')
        if count == 0:
            continue
        if count != int(count):
            raise ValueError(f'Count for "{key}" in {input_label} must be a whole number')
        n = int(count)
        if key == "D":
            key = "H-2"
        elif key == "T":
            key = "H-3"
        if "-" in key:
            idx = key.rfind("-")
            sym = key[:idx]
            try:
                mn = int(key[idx + 1:])
            except ValueError:
                raise ValueError(f'Unknown nuclide "{key}" in {input_label}') from None
            if sym not in ELEMENTS_BY_SYMBOL or mn <= 0:
                raise ValueError(f'Unknown nuclide "{key}" in {input_label}')
        elif key not in ELEMENTS_BY_SYMBOL:
            raise ValueError(f'Unknown element "{key}" in {input_label}')
        out[key] = out.get(key, 0) + n
    return out


def _formula_from_counts_internal(elements: Mapping[str, int], order: List[str]) -> str:
    return formula_from_counts(elements, order=order)


def _species_from_counts(count_map: Mapping[str, int], extra: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    extra = dict(extra or {})
    counts: Dict[str, int] = {}
    elements: Dict[str, int] = {}
    element_order: List[str] = []
    isotopes: List[Dict[str, Any]] = []
    for key, cnt in count_map.items():
        counts[key] = cnt
        sym = key[:key.rfind("-")] if "-" in key else key
        if sym not in elements:
            elements[sym] = 0
            element_order.append(sym)
        elements[sym] += cnt
        if "-" in key:
            isotopes.append({
                "element": sym,
                "massNumber": int(key[key.rfind("-") + 1:]),
                "count": cnt,
                "label": None,
            })
    formula = extra.get("formula") or formula_from_counts(elements, order=element_order)
    components = extra.get("components") or [{
        "formula": formula,
        "coefficient": 1,
        "elements": dict(elements),
        "countMap": dict(counts),
        "charge": extra.get("charge", 0) or 0,
        "water": False,
    }]
    return {
        "input": extra.get("input"),
        "formula": formula,
        "coefficient": extra.get("coefficient", 1),
        "elements": elements,
        "element_order": element_order,
        "counts": counts,
        "charge": extra.get("charge", 0) or 0,
        "state": extra.get("state"),
        "states": extra.get("states", []) or [],
        "components": components,
        "water_of_crystallization": extra.get("water_of_crystallization", 0) or 0,
        "isotopes": isotopes,
        "has_isotopes": bool(isotopes),
        "free_electrons": extra.get("free_electrons", 0) or 0,
    }


def _to_species(value: Any) -> Dict[str, Any]:
    if isinstance(value, str):
        return parse_formula(value)
    if isinstance(value, Mapping):
        if "counts" in value and isinstance(value["counts"], Mapping):
            map_ = _normalise_counts_object(value["counts"], "parsed formula")
            return _species_from_counts(map_, {
                "formula": value.get("formula"),
                "coefficient": value.get("coefficient"),
                "charge": value.get("charge"),
                "state": value.get("state"),
                "states": value.get("states"),
                "components": value.get("components"),
                "water_of_crystallization": value.get("water_of_crystallization"),
                "free_electrons": value.get("free_electrons"),
                "input": value.get("input"),
            })
        if "elements" in value and isinstance(value["elements"], Mapping):
            map_ = _normalise_counts_object(value["elements"], "element counts")
            return _species_from_counts(map_, {
                "formula": value.get("raw") or value.get("formula"),
                "charge": value.get("charge", 0),
                "state": value.get("state"),
                "states": value.get("states"),
                "free_electrons": value.get("free_electrons", 0),
                "input": value.get("input"),
            })
        map_ = _normalise_counts_object(value, "count map")
        return _species_from_counts(map_)
    if isinstance(value, (list, tuple)):
        map_ = _normalise_counts_object(dict(value), "count map")
        return _species_from_counts(map_)
    raise TypeError("Expected a formula string, element-count mapping or parsed formula")


# ---------------------------------------------------------------------------
# Mass and composition
# ---------------------------------------------------------------------------


def _scaled_weight_for_key(key: str, weights: Optional[Mapping[str, Any]], warnings: List[str]) -> int:
    if weights and weights.get(key) is not None:
        return decimal_to_scaled(str(weights[key]), key)
    if "-" in key:
        idx = key.rfind("-")
        sym = key[:idx]
        mass_number = int(key[idx + 1:])
        if weights and weights.get(sym) is not None:
            return decimal_to_scaled(str(weights[sym]), key)
        iso = ISOTOPES_BY_KEY.get(key)
        if iso:
            return decimal_to_scaled(iso["mass"], key)
        warnings.append(
            f"Nuclide {key} is not in the isotope mass table; mass number {mass_number} was used."
        )
        return mass_number * SCALE
    if weights and weights.get(key) is not None:
        return decimal_to_scaled(str(weights[key]), key)
    el = ELEMENTS_BY_SYMBOL.get(key)
    if not el:
        raise ValueError(f'Unknown element "{key}"')
    return decimal_to_scaled(el["weight"], key)


def _element_of_key(key: str) -> str:
    return key[:key.rfind("-")] if "-" in key else key


def _compute_mass(species: Dict[str, Any], weights: Optional[Mapping[str, Any]]) -> Dict[str, Any]:
    warnings: List[str] = []
    per_element: Dict[str, int] = {}
    per_element_count: Dict[str, int] = {}
    total = 0
    for key, cnt in species["counts"].items():
        w = _scaled_weight_for_key(key, weights, warnings)
        subtotal = w * cnt
        total += subtotal
        sym = _element_of_key(key)
        per_element[sym] = per_element.get(sym, 0) + subtotal
        per_element_count[sym] = per_element_count.get(sym, 0) + cnt
    if species.get("free_electrons"):
        total += ELECTRON_SCALED * species["free_electrons"]
    return {"total": total, "per_element": per_element,
            "per_element_count": per_element_count, "warnings": warnings}


def _composition_entries(
    species: Dict[str, Any], mass_info: Dict[str, Any], percent_decimals: int, adjust_to_100: bool
) -> Dict[str, Any]:
    total = mass_info["total"]
    entries: List[Dict[str, Any]] = []
    percent_sum_units = 0
    unit_factor = 10 ** max(0, int(percent_decimals))
    for sym in species["element_order"]:
        mass_scaled = mass_info["per_element"].get(sym, 0)
        count = mass_info["per_element_count"].get(sym, 0)
        el = ELEMENTS_BY_SYMBOL.get(sym)
        if total == 0:
            percent_text = "0"
            percent_units = 0
        else:
            percent_text = format_fixed_ratio(mass_scaled * 100, total, percent_decimals)
            q, r = divmod(mass_scaled * 100 * unit_factor, total)
            if 2 * r >= total:
                q += 1
            percent_units = q
        percent_sum_units += percent_units
        mass_fraction = 0.0 if total == 0 else mass_scaled / total
        entries.append({
            "element": sym,
            "name": el["name"] if el else sym,
            "count": count,
            "atomic_weight": float(el["weight"]) if el else None,
            "atomic_weight_text": el["weight"] if el else None,
            "mass": float(canonical_decimal(mass_scaled)),
            "mass_text": canonical_decimal(mass_scaled),
            "mass_fraction": mass_fraction,
            "percent_value": mass_fraction * 100.0,
            "percent": float(percent_text),
            "percent_text": percent_text,
        })
    percent_sum_text = format_fixed_units(percent_sum_units, percent_decimals)
    percent_sum = float(percent_sum_text)
    residual_units = 0
    if percent_sum_units != 100 * unit_factor:
        residual_units = 100 * unit_factor - percent_sum_units
    if adjust_to_100 and residual_units != 0 and entries:
        best = 0
        for i in range(1, len(entries)):
            if entries[i]["percent"] > entries[best]["percent"]:
                best = i
        e = entries[best]
        scaled = int(round(e["percent"] * unit_factor)) + residual_units
        text = format_fixed_units(scaled, percent_decimals)
        e["percent_text"] = text
        e["percent"] = float(text)
        percent_sum_units = 100 * unit_factor
        percent_sum_text = format_fixed_units(percent_sum_units, percent_decimals)
        percent_sum = float(percent_sum_text)
    percent_residual = float(format_fixed_units(residual_units, percent_decimals))
    return {
        "entries": entries,
        "percent_sum": percent_sum,
        "percent_sum_text": percent_sum_text,
        "percent_residual": percent_residual,
    }


def analyze_formula(
    formula: Any,
    *,
    sig_figs: int = 5,
    decimals: Optional[int] = None,
    percent_decimals: int = 2,
    adjust_to_100: bool = False,
    weights: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    """Full molar-mass and percent-composition report for a formula."""
    species = _to_species(formula)
    mass_info = _compute_mass(species, weights)
    exact = canonical_decimal(mass_info["total"])
    formatted = format_scaled(mass_info["total"], sig_figs=sig_figs, decimals=decimals)
    comp = _composition_entries(species, mass_info, percent_decimals, adjust_to_100)
    value = float(exact)
    components: List[Dict[str, Any]] = []
    for c in species.get("components", []):
        count_map = c.get("countMap") or c.get("elements") or {}
        map_ = _normalise_counts_object(count_map, "component")
        subtotal = 0
        for key, cnt in map_.items():
            subtotal += _scaled_weight_for_key(key, weights, []) * cnt
        subtotal *= int(c.get("coefficient", 1) or 1)
        components.append({
            "formula": c.get("formula"),
            "coefficient": c.get("coefficient", 1),
            "elements": dict(c.get("elements", {})),
            "charge": c.get("charge", 0),
            "water": bool(c.get("water")),
            "mass": float(canonical_decimal(subtotal)),
            "mass_text": canonical_decimal(subtotal),
        })
    return {
        "input": species.get("input"),
        "formula": species["formula"],
        "coefficient": species.get("coefficient", 1),
        "charge": species.get("charge", 0),
        "state": species.get("state"),
        "states": list(species.get("states", [])),
        "elements": dict(species["elements"]),
        "element_order": list(species["element_order"]),
        "counts": dict(species["counts"]),
        "isotopes": [dict(x) for x in species.get("isotopes", [])],
        "has_isotopes": bool(species.get("has_isotopes")),
        "free_electrons": species.get("free_electrons", 0),
        "water_of_crystallization": species.get("water_of_crystallization", 0),
        "components": components,
        "molar_mass": value,
        "value": value,
        "rounded": float(formatted),
        "exact": exact,
        "formatted": formatted,
        "unit": "g/mol",
        "display": f"{formatted} g/mol",
        "sig_figs": sig_figs,
        "decimals": decimals,
        "composition": comp["entries"],
        "percent_composition": comp["entries"],
        "percent_sum": comp["percent_sum"],
        "percent_sum_text": comp["percent_sum_text"],
        "percent_residual": comp["percent_residual"],
        "warnings": mass_info["warnings"],
        "approximate_isotopes": bool(mass_info["warnings"]),
    }


def molar_mass(formula: Any, **options: Any) -> float:
    return analyze_formula(formula, **options)["molar_mass"]


def molar_mass_string(formula: Any, **options: Any) -> str:
    return analyze_formula(formula, **options)["formatted"]


def format_molar_mass(formula: Any, **options: Any) -> str:
    return analyze_formula(formula, **options)["display"]


def molar_mass_details(formula: Any, **options: Any) -> Dict[str, Any]:
    return analyze_formula(formula, **options)


def composition_report(formula: Any, **options: Any) -> Dict[str, Any]:
    return analyze_formula(formula, **options)


def percent_composition(formula: Any, **options: Any) -> List[Dict[str, Any]]:
    return analyze_formula(formula, **options)["composition"]


def format_percent_composition(formula: Any, **options: Any) -> str:
    report = analyze_formula(formula, **options)
    return ", ".join(f'{e["element"]} {e["percent_text"]}%' for e in report["composition"])


def percent_composition_map(formula: Any, **options: Any) -> Dict[str, float]:
    """Percent composition as a plain dict, e.g. {'H': 11.19, 'O': 88.81}."""
    return {e["element"]: e["percent"] for e in percent_composition(formula, **options)}


def mass_fraction_map(formula: Any, **options: Any) -> Dict[str, float]:
    """Mass fractions as a plain dict."""
    return {e["element"]: e["mass_fraction"] for e in percent_composition(formula, **options)}


def mass_fraction(formula: Any, element: str, **options: Any) -> float:
    report = analyze_formula(formula, **options)
    sym = str(element)
    for entry in report["composition"]:
        if entry["element"] == sym:
            return entry["mass_fraction"]
    raise ValueError(f'Element "{sym}" is not present in "{report["formula"]}"')


def mass_of_element(formula: Any, element: str, sample_mass: float = 100.0, **options: Any) -> float:
    fraction = mass_fraction(formula, element, **options)
    return float(sample_mass) * fraction


def molar_mass_from_counts(elements: Mapping[str, Any], **options: Any) -> float:
    return molar_mass(elements, **options)


def formula_from_counts(counts: Mapping[str, Any], order: Optional[Iterable[str]] = None) -> str:
    map_: Dict[str, int] = {}
    for raw_key, raw_count in counts.items():
        key = "H-2" if raw_key == "D" else ("H-3" if raw_key == "T" else str(raw_key))
        try:
            n = float(raw_count)
        except (TypeError, ValueError):
            continue
        if not (n > 0) or n != int(n):
            continue
        map_[key] = map_.get(key, 0) + int(n)
    keys: List[str] = []
    if order is not None:
        for k in order:
            if k in map_ and k not in keys:
                keys.append(k)
    for k in map_.keys():
        if k not in keys:
            keys.append(k)
    out = ""
    for key in keys:
        n = map_[key]
        out += key
        if n != 1:
            out += str(n)
    return out


def hill_formula(counts: Mapping[str, Any]) -> str:
    map_: Dict[str, int] = {}
    for raw_key, raw_count in counts.items():
        key = "H-2" if raw_key == "D" else ("H-3" if raw_key == "T" else str(raw_key))
        try:
            n = float(raw_count)
        except (TypeError, ValueError):
            continue
        if not (n > 0) or n != int(n):
            continue
        map_[key] = map_.get(key, 0) + int(n)
    keys = list(map_.keys())
    if "C" in map_:
        order = ["C"] + (["H"] if "H" in map_ else [])
        order += [k for k in sorted(keys) if k not in ("C", "H")]
    else:
        order = sorted(keys)
    out = ""
    for key in order:
        n = map_[key]
        out += key
        if n != 1:
            out += str(n)
    return out


def moles_from_mass(formula: Any, grams: float, **options: Any) -> float:
    m = molar_mass(formula, **options)
    if not (m > 0):
        raise ValueError("Molar mass must be positive")
    return float(grams) / m


def mass_from_moles(formula: Any, moles: float, **options: Any) -> float:
    return float(moles) * molar_mass(formula, **options)


def hydrate_report(formula: Any, **options: Any) -> Dict[str, Any]:
    """Hydrate breakdown: anhydrous part and water of crystallisation by mass."""
    report = analyze_formula(formula, **options)
    percent_decimals = options.get("percent_decimals", 2)
    total_scaled = decimal_to_scaled(report["exact"])
    components: List[Dict[str, Any]] = []
    for c in report["components"]:
        scaled = decimal_to_scaled(c["mass_text"])
        percent_text = "0" if report["molar_mass"] == 0 else format_fixed_ratio(
            scaled * 100, total_scaled, percent_decimals)
        components.append(dict(c, percent=float(percent_text), percent_text=percent_text))
    if report["water_of_crystallization"] == 0:
        raise ValueError(f'"{report["formula"]}" does not contain water of crystallisation')
    water_mass_scaled = sum(decimal_to_scaled(c["mass_text"]) for c in components if c["water"])
    anhydrous_scaled = total_scaled - water_mass_scaled
    water_percent_text = format_fixed_ratio(water_mass_scaled * 100, total_scaled, percent_decimals)
    return {
        "input": report["input"],
        "formula": report["formula"],
        "molar_mass": report["molar_mass"],
        "exact": report["exact"],
        "formatted": report["formatted"],
        "display": report["display"],
        "water_of_crystallization": report["water_of_crystallization"],
        "components": components,
        "anhydrous_mass": float(canonical_decimal(anhydrous_scaled)),
        "anhydrous_mass_text": canonical_decimal(anhydrous_scaled),
        "water_mass": float(canonical_decimal(water_mass_scaled)),
        "water_mass_text": canonical_decimal(water_mass_scaled),
        "water_percent": float(water_percent_text),
        "water_percent_text": water_percent_text,
    }


def molar_mass_interval(formula: Any) -> Dict[str, Any]:
    """Bounds implied by CIAAW intervals / standard uncertainties."""
    species = _to_species(formula)
    low = 0
    high = 0
    approximate = False
    for key, cnt in species["counts"].items():
        if "-" in key:
            iso = ISOTOPES_BY_KEY.get(key)
            if iso:
                m = decimal_to_scaled(iso["mass"])
            else:
                approximate = True
                m = int(key[key.rfind("-") + 1:]) * SCALE
            low += m * cnt
            high += m * cnt
        else:
            el = ELEMENTS_BY_SYMBOL[key]
            if el.get("interval"):
                lo, hi = el["interval"]
                low += decimal_to_scaled(str(lo)) * cnt
                high += decimal_to_scaled(str(hi)) * cnt
            elif el.get("uncertainty") is not None:
                w = decimal_to_scaled(el["weight"])
                u = decimal_to_scaled(str(el["uncertainty"]))
                low += (w - u) * cnt
                high += (w + u) * cnt
            else:
                w = decimal_to_scaled(el["weight"])
                low += w * cnt
                high += w * cnt
    if species.get("free_electrons"):
        low += ELECTRON_SCALED * species["free_electrons"]
        high += ELECTRON_SCALED * species["free_electrons"]
    return {
        "low": float(canonical_decimal(low)),
        "high": float(canonical_decimal(high)),
        "low_text": format_scaled(low, sig_figs=5),
        "high_text": format_scaled(high, sig_figs=5),
        "approximate_isotopes": approximate,
    }


__all__ = [
    "FormulaParseError",
    "ATOMIC_WEIGHTS",
    "ISOTOPE_MASSES",
    "ELEMENT_DATA",
    "ISOTOPE_DATA",
    "DATA_SOURCE",
    "ELECTRON_MOLAR_MASS",
    "normalize_formula",
    "parse_formula",
    "analyze_formula",
    "molar_mass",
    "molar_mass_string",
    "format_molar_mass",
    "molar_mass_details",
    "composition_report",
    "percent_composition",
    "percent_composition_map",
    "mass_fraction_map",
    "format_percent_composition",
    "mass_fraction",
    "mass_of_element",
    "molar_mass_from_counts",
    "formula_from_counts",
    "hill_formula",
    "moles_from_mass",
    "mass_from_moles",
    "hydrate_report",
    "molar_mass_interval",
    "atomic_weight",
    "atomic_weight_string",
    "atomic_weight_range",
    "atomic_number",
    "element_name",
    "element_by_symbol",
    "element_by_z",
    "isotope_mass",
    "all_elements",
    "is_element_symbol",
]
