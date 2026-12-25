"""Exact rational arithmetic and canonical literal parsing.

Python mirrors the JavaScript helpers in js/rat.js. Fractions come from the
standard library so no third-party package is needed.
"""

from __future__ import annotations

import math
import re
from fractions import Fraction

__all__ = [
    "LiteralError", "normalize_unicode_math", "parse_number_literal",
    "try_parse_number_literal", "parse_complex_literal", "try_parse_complex_literal",
    "format_complex", "parse_scientific_text", "is_scientific_text",
    "is_engineering_text", "count_significant_digits", "canonical_text",
]


class LiteralError(ValueError):
    """Raised when text is not a canonical number or complex literal."""


_UNICODE_MINUS = re.compile(r"[\u2212\u2013\u2014]")
_UNICODE_TIMES = re.compile(r"[\u00d7\u00b7\u2219\u22c5]")


def normalize_unicode_math(text: object) -> str:
    s = str(text)
    s = _UNICODE_MINUS.sub("-", s)
    s = _UNICODE_TIMES.sub("*", s)
    s = s.replace("\u00f7", "/").replace("\u00a0", " ")
    s = re.sub(r"\\times\b", "*", s)
    s = re.sub(r"\\cdot\b", "*", s)
    s = re.sub(r"\\div\b", "/", s)
    return s


def _parse_decimal_mantissa(s: str) -> Fraction:
    sign = 1
    if s.startswith("+"):
        s = s[1:]
    elif s.startswith("-"):
        sign = -1
        s = s[1:]
    if "." in s:
        whole, frac = s.split(".", 1)
        digits = whole + frac
        denominator = 10 ** len(frac)
    else:
        digits = s
        denominator = 1
    digits = digits.lstrip("0") or "0"
    return Fraction(sign * int(digits), denominator)


_FRACTION_RE = re.compile(r"^([+-]?\d+)/([+-]?\d+)$")
_SCI_RE = re.compile(r"^([+-]?(?:\d+(?:\.\d*)?|\.\d+))[eE]([+-]?\d+)$")
_DECIMAL_RE = re.compile(r"^[+-]?(?:\d+(?:\.\d*)?|\.\d+)$")


def parse_number_literal(value: object) -> Fraction:
    if isinstance(value, bool):
        raise LiteralError("not a number literal: boolean")
    if isinstance(value, int):
        return Fraction(value)
    if isinstance(value, float):
        if not math.isfinite(value):
            raise LiteralError("non-finite number")
        return parse_number_literal(str(value))
    if not isinstance(value, str):
        raise LiteralError("expected a number literal")
    s = re.sub(r"\s+", "", normalize_unicode_math(value))
    if not s:
        raise LiteralError("empty number literal")
    m = re.match(r"^([+-]?(?:\d+(?:\.\d*)?|\.\d+))[×xX*]10\^([+-]?\d+)$", s)
    if m:
        s = f"{m.group(1)}e{m.group(2)}"
    m = re.match(r"^([+-]?)10\^([+-]?\d+)$", s)
    if m:
        s = f"{m.group(1)}1e{m.group(2)}"
    m = _FRACTION_RE.match(s)
    if m:
        den = int(m.group(2))
        if den == 0:
            raise LiteralError("zero denominator")
        return Fraction(int(m.group(1)), den)
    m = _SCI_RE.match(s)
    if m:
        exp = int(m.group(2))
        if abs(exp) > 1_000_000:
            raise LiteralError("exponent out of range")
        mant = _parse_decimal_mantissa(m.group(1))
        if exp >= 0:
            return mant * (10 ** exp)
        return mant / (10 ** (-exp))
    if _DECIMAL_RE.match(s):
        return _parse_decimal_mantissa(s)
    raise LiteralError(f"not a number literal: {value}")


def try_parse_number_literal(value: object):
    try:
        return True, parse_number_literal(value)
    except (LiteralError, ValueError, TypeError) as exc:
        return False, str(exc)


def parse_complex_literal(value: object):
    """Return (real, imaginary) as Fractions."""
    if isinstance(value, bool):
        raise LiteralError("not a complex literal: boolean")
    if isinstance(value, int):
        return Fraction(value), Fraction(0)
    if isinstance(value, float):
        if not math.isfinite(value):
            raise LiteralError("non-finite number")
        return Fraction(str(value)), Fraction(0)
    if not isinstance(value, str):
        raise LiteralError("expected a complex literal")
    s = re.sub(r"\s+", "", normalize_unicode_math(value))
    s = s.replace("j", "i").replace("J", "i")
    if not s:
        raise LiteralError("empty complex literal")
    if "i" not in s:
        return parse_number_literal(s), Fraction(0)
    if s.endswith("*i"):
        s = s[:-2] + "i"
    if not s.endswith("i"):
        raise LiteralError(f"not a complex literal: {value}")
    if s.count("i") != 1:
        raise LiteralError(f"not a complex literal: {value}")
    body = s[:-1]
    split = -1
    for k in range(1, len(s) - 1):
        ch = s[k]
        if ch in "+-" and s[k - 1] not in "eE^":
            split = k
    if split == -1:
        if body in ("", "+"):
            return Fraction(0), Fraction(1)
        if body == "-":
            return Fraction(0), Fraction(-1)
        return Fraction(0), parse_number_literal(body)
    real = parse_number_literal(s[:split])
    imag_part = s[split:-1]
    sign = -1 if imag_part[0] == "-" else 1
    rest = imag_part[1:]
    if rest.startswith("+") or rest.startswith("-"):
        raise LiteralError(f"not a complex literal: {value}")
    if rest in ("", "*"):
        imag = Fraction(1)
    else:
        imag = parse_number_literal(rest)
    if sign < 0:
        imag = -imag
    return real, imag


def try_parse_complex_literal(value: object):
    try:
        return True, parse_complex_literal(value)
    except (LiteralError, ValueError, TypeError) as exc:
        return False, str(exc)


def _frac_text(value: Fraction) -> str:
    value = Fraction(value)
    return str(value.numerator) if value.denominator == 1 else f"{value.numerator}/{value.denominator}"


def format_complex(re: Fraction, im: Fraction) -> str:
    re = Fraction(re)
    im = Fraction(im)
    if im == 0:
        return _frac_text(re)
    if im == 1:
        im_text = "i"
    elif im == -1:
        im_text = "-i"
    else:
        im_text = f"{_frac_text(im)}i"
    if re == 0:
        return im_text
    if im > 0:
        return f"{_frac_text(re)}+{im_text}"
    return f"{_frac_text(re)}{im_text}"


def parse_scientific_text(text: object):
    s = re.sub(r"\s+", "", normalize_unicode_math(text))
    s = re.sub(r"([×xX*])10\^", "e", s)
    m = re.match(r"^([+-]?(?:\d+(?:\.\d*)?|\.\d+))[eE]([+-]?\d+)$", s)
    if not m:
        return None
    return {"mantissa": m.group(1), "exponent": int(m.group(2))}


def is_scientific_text(text: object) -> bool:
    sci = parse_scientific_text(text)
    if not sci:
        return False
    mant = re.sub(r"^[+-]", "", sci["mantissa"])
    return bool(re.match(r"^[1-9](\.\d*)?$", mant))


def is_engineering_text(text: object) -> bool:
    sci = parse_scientific_text(text)
    if not sci:
        return False
    if sci["exponent"] % 3 != 0:
        return False
    mant = re.sub(r"^[+-]", "", sci["mantissa"])
    return bool(re.match(r"^[1-9]\d{0,2}(\.\d*)?$", mant))


def count_significant_digits(text: object) -> int:
    raw = str(text).strip()
    sci = parse_scientific_text(raw)
    s = sci["mantissa"] if sci else re.sub(r"\s+", "", normalize_unicode_math(raw))
    s = re.sub(r"^[+-]", "", s)
    s = re.split(r"[eE]", s)[0]
    s = s.replace(".", "")
    s = re.sub(r"^0+", "", s)
    s = re.sub(r"[^0-9]", "", s)
    return len(s)


def canonical_text(text: object) -> str:
    s = normalize_unicode_math(text)
    s = re.sub(r"\s+", "", s)
    s = s.replace("**", "^")
    s = s.replace("\u03c0", "pi")
    s = s.replace("j", "i").replace("J", "i")
    return s
