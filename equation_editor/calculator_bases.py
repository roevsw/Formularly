"""Exact number-base conversion and fixed-width bitwise operations.

Pure-Python companion to ``bases.js`` and ``bitwise.js`` so the browser
calculator and the Python service share one set of rules for:

* parsing integer and fractional literals in bases 2..36 (prefixes, radix#
  notation, Unicode base subscripts, digit separators);
* exact decimal parsing and exact rational representation as
  ``{"numerator": int, "denominator": int}`` in lowest terms;
* formatting integers and rationals with configurable precision, rounding,
  repeating notation, prefixes and grouping;
* fixed-width two's-complement words: and/or/xor/not, shifts, rotations,
  wrapping arithmetic, signed/unsigned views and programmer-calculator
  display in binary, octal, decimal and hexadecimal.

Errors are raised as :class:`BaseError` with a stable ``code`` attribute.
"""

from __future__ import annotations

import math
import re
from typing import Any

MIN_BASE = 2
MAX_BASE = 36
DEFAULT_PRECISION = 20

ROUNDING_MODES = (
    "half-up",
    "half-down",
    "half-even",
    "truncate",
    "away-from-zero",
    "ceil",
    "floor",
)

BASE_PREFIXES = {2: "0b", 8: "0o", 16: "0x"}

_PREFIX_TO_BASE = {"b": 2, "o": 8, "d": 10, "x": 16}
_ROUNDING_ALIASES = {
    "half-up": "half-up",
    "half-away-from-zero": "half-up",
    "half-down": "half-down",
    "half-toward-zero": "half-down",
    "half-even": "half-even",
    "bankers": "half-even",
    "banker": "half-even",
    "truncate": "truncate",
    "trunc": "truncate",
    "toward-zero": "truncate",
    "towards-zero": "truncate",
    "away-from-zero": "away-from-zero",
    "up": "away-from-zero",
    "ceil": "ceil",
    "ceiling": "ceil",
    "floor": "floor",
}

DEFAULT_WIDTH = 32
MAX_WIDTH = 65536
WORD_SIZES = (8, 16, 32, 64)


class BaseError(ValueError):
    """Malformed literal, unsupported base or invalid option.

    ``code`` is stable and machine-readable. Optional attributes such as
    ``position``, ``input``, ``digit`` and ``base`` carry details when known.
    """

    def __init__(self, code: str, message: str, **details: Any) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        for key, value in details.items():
            setattr(self, key, value)

    def __str__(self) -> str:  # pragma: no cover - mirror JS message text
        return self.message


# ---------------------------------------------------------------------------
# Digits and base names
# ---------------------------------------------------------------------------


def digit_value(ch: str) -> int:
    """Value of an ASCII digit character (0-9, A-Z, a-z), or -1."""
    if not isinstance(ch, str) or len(ch) != 1:
        return -1
    code = ord(ch)
    if 48 <= code <= 57:
        return code - 48
    if 65 <= code <= 90:
        return code - 55
    if 97 <= code <= 122:
        return code - 87
    return -1


def digit_char(value: int, uppercase: bool = True) -> str:
    """Character for a digit value 0..35; uppercase selects A-Z or a-z."""
    if isinstance(value, bool) or not isinstance(value, int) or value < 0 or value > 35:
        raise ValueError(f"Digit value must be an integer from 0 to 35, got {value}")
    if value < 10:
        return str(value)
    return chr((65 if uppercase else 97) + value - 10)


def normalize_base(base: Any) -> int:
    """Normalise a base given as an int or a name ('bin', 'hex', 'base16')."""
    if isinstance(base, bool):
        raise BaseError("INVALID_BASE", f"Base must be an integer from {MIN_BASE} to {MAX_BASE}, got {base}")
    if isinstance(base, int):
        if MIN_BASE <= base <= MAX_BASE:
            return base
        raise BaseError("INVALID_BASE", f"Base must be an integer from {MIN_BASE} to {MAX_BASE}, got {base}", base=base)
    if isinstance(base, str):
        raw = base.strip().lower()
        named = {
            "bin": 2, "binary": 2,
            "oct": 8, "octal": 8,
            "dec": 10, "decimal": 10,
            "hex": 16, "hexadecimal": 16,
        }
        if raw in named:
            return named[raw]
        match = re.fullmatch(r"(?:base\s*)?([0-9]{1,2})", raw)
        if match:
            n = int(match.group(1))
            if MIN_BASE <= n <= MAX_BASE:
                return n
        raise BaseError("INVALID_BASE", f'Unknown base "{base}"', base=base)
    raise BaseError("INVALID_BASE", f"Base must be a number or name, got {type(base).__name__}", base=base)


def base_name(base: Any) -> str:
    """Human-readable name for a base: binary, octal, decimal, hexadecimal or base N."""
    n = normalize_base(base)
    if n == 2:
        return "binary"
    if n == 8:
        return "octal"
    if n == 10:
        return "decimal"
    if n == 16:
        return "hexadecimal"
    return f"base {n}"


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------


def _gcd(a: int, b: int) -> int:
    g = math.gcd(abs(a), abs(b))
    return g if g != 0 else 1


def _is_separator(ch: str) -> bool:
    return ch == "_" or ch.isspace()


def _is_ascii_alnum(ch: str) -> bool:
    code = ord(ch)
    return (48 <= code <= 57) or (65 <= code <= 90) or (97 <= code <= 122)


def _is_subscript_digit(ch: str) -> bool:
    return 0x2080 <= ord(ch) <= 0x2089


def _trim_bounds(text: str) -> tuple[int, int]:
    start = 0
    end = len(text)
    while start < end and text[start].isspace():
        start += 1
    while end > start and text[end - 1].isspace():
        end -= 1
    return start, end


def _is_auto_base(base: Any) -> bool:
    if base is None or base is False or base == 0:
        return True
    if isinstance(base, str):
        return base.strip().lower() in ("", "auto")
    return False


def _parse_subscript_spec(text: str, start: int, end: int) -> tuple[int, int, int]:
    j = start
    digits = ""
    while j < end and _is_subscript_digit(text[j]):
        digits += str(ord(text[j]) - 0x2080)
        j += 1
    base = int(digits)
    if base < MIN_BASE or base > MAX_BASE:
        raise BaseError(
            "INVALID_BASE",
            f"Base subscript {digits} is outside {MIN_BASE}..{MAX_BASE}",
            position=start + 1,
            input=text,
            base=base,
        )
    return base, j, start + 1


# ---------------------------------------------------------------------------
# Literal parsing
# ---------------------------------------------------------------------------


def _parse_literal_internal(text: str, options: dict[str, Any]) -> tuple[int, int, int, bool, int]:
    if not isinstance(text, str):
        raise TypeError("Base literal must be a string")
    inp = text
    start, end = _trim_bounds(inp)
    if start >= end:
        raise BaseError("EMPTY", "Expected a number literal", position=0, input=inp)

    explicit_base: int | None = None
    if not _is_auto_base(options.get("base", "auto")):
        explicit_base = normalize_base(options.get("base"))

    i = start
    negative = False
    if inp[i] in "+-\u2212":
        negative = inp[i] != "+"
        i += 1
        if i >= end:
            raise BaseError("INVALID_SYNTAX", f"Missing digits after sign at position {i + 1}", position=i + 1, input=inp)

    syntactic_bases: list[tuple[int, str, int]] = []

    used_prefix = False
    if i + 1 < end and inp[i] == "0":
        prefix_base = _PREFIX_TO_BASE.get(inp[i + 1].lower())
        if prefix_base is not None:
            syntactic_bases.append((prefix_base, "prefix", i + 1))
            i += 2
            used_prefix = True

    if not used_prefix:
        j = i
        while j < end and "0" <= inp[j] <= "9":
            j += 1
        if j > i and j < end and inp[j] == "#":
            radix_text = inp[i:j]
            radix = int(radix_text)
            if radix < MIN_BASE or radix > MAX_BASE:
                raise BaseError(
                    "INVALID_BASE",
                    f"Radix {radix_text} is outside {MIN_BASE}..{MAX_BASE}",
                    position=i + 1,
                    input=inp,
                    base=radix,
                )
            syntactic_bases.append((radix, "radix", i + 1))
            i = j + 1

    int_digits: list[tuple[int, str, int]] = []
    frac_digits: list[tuple[int, str, int]] = []
    saw_digit = False
    prev_was_digit = False
    saw_point = False
    point_pos = -1
    suffix: tuple[int, int, int] | None = None

    while i < end:
        ch = inp[i]
        if ch == ".":
            saw_point = True
            point_pos = i
            prev_was_digit = False
            i += 1
            break
        if _is_subscript_digit(ch):
            suffix = _parse_subscript_spec(inp, i, end)
            i = suffix[1]
            break
        if _is_separator(ch):
            if not prev_was_digit or i + 1 >= end or not _is_ascii_alnum(inp[i + 1]):
                raise BaseError("SEPARATOR", f"Misplaced digit separator at position {i + 1}", position=i + 1, input=inp)
            prev_was_digit = False
            i += 1
            continue
        if not _is_ascii_alnum(ch):
            raise BaseError("INVALID_DIGIT", f'Invalid digit "{ch}" at position {i + 1}', position=i + 1, input=inp, digit=ch)
        int_digits.append((digit_value(ch), ch, i + 1))
        saw_digit = True
        prev_was_digit = True
        i += 1

    if saw_point:
        frac_count = 0
        while i < end:
            ch = inp[i]
            if _is_subscript_digit(ch):
                suffix = _parse_subscript_spec(inp, i, end)
                i = suffix[1]
                break
            if _is_separator(ch):
                if not prev_was_digit or i + 1 >= end or not _is_ascii_alnum(inp[i + 1]):
                    raise BaseError("SEPARATOR", f"Misplaced digit separator at position {i + 1}", position=i + 1, input=inp)
                prev_was_digit = False
                i += 1
                continue
            if not _is_ascii_alnum(ch):
                raise BaseError("INVALID_DIGIT", f'Invalid digit "{ch}" at position {i + 1}', position=i + 1, input=inp, digit=ch)
            frac_digits.append((digit_value(ch), ch, i + 1))
            frac_count += 1
            saw_digit = True
            prev_was_digit = True
            i += 1
        if frac_count == 0:
            raise BaseError(
                "MISSING_DIGITS",
                f"Expected at least one digit after the radix point at position {point_pos + 1}",
                position=point_pos + 1,
                input=inp,
            )

    if not saw_digit:
        pos = min(i + 1, end)
        raise BaseError("MISSING_DIGITS", "Expected at least one digit", position=pos, input=inp)

    if suffix is not None:
        suffix_base, suffix_next, suffix_pos = suffix
        if i < end:
            raise BaseError(
                "INVALID_SYNTAX",
                f'Unexpected character "{inp[i]}" after base suffix at position {i + 1}',
                position=i + 1,
                input=inp,
            )
        if syntactic_bases:
            raise BaseError("BASE_CONFLICT", "A literal may carry only one base specifier", position=suffix_pos, input=inp)
        syntactic_bases.append((suffix_base, "suffix", suffix_pos))

    if len(syntactic_bases) > 1:
        raise BaseError("BASE_CONFLICT", "A literal may carry only one base specifier", position=syntactic_bases[1][2], input=inp)

    if len(syntactic_bases) == 1:
        spec_base, _kind, spec_pos = syntactic_bases[0]
        if explicit_base is not None and explicit_base != spec_base:
            raise BaseError(
                "BASE_CONFLICT",
                f"Literal base {spec_base} does not match the requested base {explicit_base}",
                position=spec_pos,
                input=inp,
                base=explicit_base,
                literal_base=spec_base,
            )
        base = spec_base
    else:
        base = 10 if explicit_base is None else explicit_base

    for digit_list in (int_digits, frac_digits):
        for value, ch, pos in digit_list:
            if value < 0 or value >= base:
                raise BaseError(
                    "INVALID_DIGIT",
                    f'Digit "{ch}" is not valid in base {base} at position {pos}',
                    position=pos,
                    input=inp,
                    digit=ch,
                    base=base,
                )

    int_value = 0
    for value, _ch, _pos in int_digits:
        int_value = int_value * base + value
    frac_value = 0
    for value, _ch, _pos in frac_digits:
        frac_value = frac_value * base + value

    if not frac_digits:
        numerator = int_value
        denominator = 1
    else:
        denominator = base ** len(frac_digits)
        numerator = int_value * denominator + frac_value

    g = _gcd(numerator, denominator)
    numerator //= g
    denominator //= g
    if negative and numerator != 0:
        numerator = -numerator

    return numerator, denominator, base, saw_point, point_pos + 1


def parse_integer(text: str, *, base: Any = "auto") -> int:
    """Parse an integer literal in any base 2..36 to an unbounded int."""
    numerator, denominator, _base, has_fraction, point_position = _parse_literal_internal(text, {"base": base})
    if denominator != 1:
        raise BaseError(
            "NOT_INTEGER",
            f'"{text}" is not an integer literal',
            input=text,
            position=point_position if has_fraction else 1,
        )
    return numerator


def parse_rational(text: str, *, base: Any = "auto") -> dict[str, int]:
    """Parse an integer or fractional base literal to an exact reduced rational."""
    numerator, denominator, resolved_base, _has_fraction, _point = _parse_literal_internal(text, {"base": base})
    return {"numerator": numerator, "denominator": denominator, "base": resolved_base}


def parse_decimal(text: str, *, max_exponent: int = 100000) -> dict[str, int]:
    """Parse a decimal number string, including scientific notation, exactly."""
    if not isinstance(text, str):
        raise TypeError("Decimal literal must be a string")
    inp = text
    start, end = _trim_bounds(inp)
    if start >= end:
        raise BaseError("EMPTY", "Expected a decimal number", position=0, input=inp)
    i = start
    negative = False
    if inp[i] in "+-\u2212":
        negative = inp[i] != "+"
        i += 1
        if i >= end:
            raise BaseError("INVALID_SYNTAX", f"Missing digits after sign at position {i + 1}", position=i + 1, input=inp)

    digits: list[tuple[int, int, bool]] = []
    saw_point = False
    point_pos = -1
    saw_digit = False
    prev_was_digit = False
    j = i

    while j < end:
        ch = inp[j]
        if ch in "eE":
            break
        if ch == ".":
            if saw_point:
                raise BaseError("INVALID_SYNTAX", f"Unexpected second decimal point at position {j + 1}", position=j + 1, input=inp)
            saw_point = True
            point_pos = j
            prev_was_digit = False
            j += 1
            continue
        if _is_separator(ch):
            if not prev_was_digit or j + 1 >= end or not ("0" <= inp[j + 1] <= "9"):
                raise BaseError("SEPARATOR", f"Misplaced digit separator at position {j + 1}", position=j + 1, input=inp)
            prev_was_digit = False
            j += 1
            continue
        if "0" <= ch <= "9":
            digits.append((ord(ch) - 48, j + 1, saw_point))
            saw_digit = True
            prev_was_digit = True
            j += 1
            continue
        raise BaseError("INVALID_DIGIT", f'Invalid decimal digit "{ch}" at position {j + 1}', position=j + 1, input=inp, digit=ch)

    if not saw_digit:
        raise BaseError("MISSING_DIGITS", "Expected at least one digit", position=min(j + 1, end), input=inp)
    if saw_point and not any(after for _v, _p, after in digits):
        raise BaseError(
            "MISSING_DIGITS",
            f"Expected at least one digit after the decimal point at position {point_pos + 1}",
            position=point_pos + 1,
            input=inp,
        )

    exponent = 0
    if j < end and inp[j] in "eE":
        exp_pos = j
        j += 1
        exp_negative = False
        if j < end and inp[j] in "+-\u2212":
            exp_negative = inp[j] != "+"
            j += 1
        exp_digits = ""
        while j < end and "0" <= inp[j] <= "9":
            exp_digits += inp[j]
            j += 1
        if not exp_digits:
            raise BaseError("MISSING_DIGITS", f"Expected exponent digits at position {j + 1}", position=j + 1, input=inp)
        if j < end:
            raise BaseError(
                "INVALID_SYNTAX",
                f'Unexpected character "{inp[j]}" after exponent at position {j + 1}',
                position=j + 1,
                input=inp,
            )
        if len(exp_digits.lstrip("0")) > 7:
            raise BaseError("EXPONENT_RANGE", "Exponent is too large", position=exp_pos + 1, input=inp)
        exponent = int(exp_digits) * (-1 if exp_negative else 1)
        if isinstance(max_exponent, bool) or not isinstance(max_exponent, int) or max_exponent < 0:
            raise ValueError("max_exponent must be a non-negative integer")
        if abs(exponent) > max_exponent:
            raise BaseError(
                "EXPONENT_RANGE",
                f"Exponent {exponent} is outside the supported range ±{max_exponent}",
                position=exp_pos + 1,
                input=inp,
            )

    if j < end:
        raise BaseError("INVALID_SYNTAX", f'Unexpected character "{inp[j]}" at position {j + 1}', position=j + 1, input=inp)

    int_value = 0
    frac_value = 0
    frac_length = 0
    for value, _pos, after_point in digits:
        if after_point:
            frac_value = frac_value * 10 + value
            frac_length += 1
        else:
            int_value = int_value * 10 + value

    numerator = int_value * (10 ** frac_length) + frac_value
    scale = frac_length - exponent
    if scale >= 0:
        denominator = 10 ** scale
    else:
        numerator *= 10 ** (-scale)
        denominator = 1
    g = _gcd(numerator, denominator)
    numerator //= g
    denominator //= g
    if negative and numerator != 0:
        numerator = -numerator
    return {"numerator": numerator, "denominator": denominator}


def parse_numeric_literal(text: str, *, base: Any = "auto", max_exponent: int = 100000) -> dict[str, int]:
    """Parse any calculator numeric literal into a reduced rational.

    Literals with an explicit base (0b/0o/0d/0x prefix, radix# form or Unicode
    subscript) or an explicit ``base`` argument go through :func:`parse_rational`;
    all others go through :func:`parse_decimal`, which accepts scientific
    notation such as ``1.5e-3``.
    """
    if not isinstance(text, str):
        raise TypeError("Numeric literal must be a string")
    start, end = _trim_bounds(text)
    i = start
    if i < end and text[i] in "+-\u2212":
        i += 1
    rest = text[i:end]
    explicit_base = (
        not _is_auto_base(base)
        or re.match(r"^0[xXbBoOdD]", rest) is not None
        or re.match(r"^[0-9]+#", rest) is not None
        or re.search(r"[\u2080-\u2089]", rest) is not None
    )
    if explicit_base:
        return parse_rational(text, base=base)
    parsed = parse_decimal(text, max_exponent=max_exponent)
    return {"numerator": parsed["numerator"], "denominator": parsed["denominator"], "base": 10}


# ---------------------------------------------------------------------------
# Value coercion
# ---------------------------------------------------------------------------


def to_big_int(value: Any, *, base: Any = "auto") -> int:
    """Coerce an int, integral float or integer literal string to int."""
    if isinstance(value, bool):
        raise TypeError("Expected an integer")
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise BaseError("INVALID_NUMBER", "Expected a finite integer", input=str(value))
        if not value.is_integer():
            raise BaseError("NOT_INTEGER", f"{value} is not an integer", input=str(value))
        return int(value)
    if isinstance(value, str):
        return parse_integer(value, base=base)
    raise TypeError("Expected an int, integral float or integer literal string")


def to_rational(value: Any, *, from_base: Any = "auto") -> dict[str, int]:
    """Coerce a rational input to {'numerator': int, 'denominator': int}."""
    if isinstance(value, bool):
        raise TypeError("Unsupported rational value")
    if isinstance(value, int):
        return {"numerator": value, "denominator": 1}
    if isinstance(value, float):
        if not math.isfinite(value):
            raise BaseError("INVALID_NUMBER", "Expected a finite number", input=str(value))
        if value.is_integer():
            return {"numerator": int(value), "denominator": 1}
        parsed = parse_decimal(repr(value))
        return parsed
    if isinstance(value, str):
        parsed = parse_rational(value, base=from_base)
        return {"numerator": parsed["numerator"], "denominator": parsed["denominator"]}
    if isinstance(value, dict):
        num_raw = value.get("numerator", value.get("n"))
        den_raw = value.get("denominator", value.get("d"))
        if num_raw is None or den_raw is None:
            raise TypeError("Rational value requires numerator and denominator")
        return _normalise_rational_parts(num_raw, den_raw)
    if hasattr(value, "numerator") and hasattr(value, "denominator"):
        return _normalise_rational_parts(value.numerator, value.denominator)
    raise TypeError("Unsupported rational value")


def _normalise_rational_parts(num_raw: Any, den_raw: Any) -> dict[str, int]:
    def part(raw: Any) -> int:
        if isinstance(raw, bool):
            raise TypeError("Rational numerator and denominator must be int, float or string")
        if isinstance(raw, int):
            return raw
        if isinstance(raw, float):
            return to_big_int(raw)
        if isinstance(raw, str):
            return parse_integer(raw, base=10)
        raise TypeError("Rational numerator and denominator must be int, float or string")

    n = part(num_raw)
    d = part(den_raw)
    if d == 0:
        raise BaseError("ZERO_DENOMINATOR", "Denominator must not be zero")
    if d < 0:
        n = -n
        d = -d
    g = _gcd(n, d)
    return {"numerator": n // g, "denominator": d // g}


# ---------------------------------------------------------------------------
# Formatting
# ---------------------------------------------------------------------------


def _group_digits(digits: str, size: int, separator: str) -> str:
    if size <= 0 or len(digits) <= size:
        return digits
    out = []
    for i, ch in enumerate(digits):
        if i > 0 and (len(digits) - i) % size == 0:
            out.append(separator)
        out.append(ch)
    return "".join(out)


def _normalize_rounding(mode: Any) -> str:
    if not isinstance(mode, str):
        raise BaseError("INVALID_ROUNDING_MODE", "Rounding mode must be a string")
    key = mode.strip().lower().replace("_", "-")
    canonical = _ROUNDING_ALIASES.get(key)
    if canonical is None:
        raise BaseError(
            "INVALID_ROUNDING_MODE",
            f'Unknown rounding mode "{mode}"; expected one of {", ".join(ROUNDING_MODES)}',
            mode=mode,
        )
    return canonical


def _digits_of_nonneg(value: int, radix: int) -> str:
    if value == 0:
        return "0"
    chars: list[str] = []
    while value > 0:
        value, digit = divmod(value, radix)
        chars.append(chr(48 + digit) if digit < 10 else chr(55 + digit))
    return "".join(reversed(chars))


def format_integer(
    value: Any,
    base: Any = 10,
    *,
    uppercase: bool = True,
    prefix: bool = False,
    min_digits: int = 0,
    group: int = 0,
    group_separator: str = " ",
    show_plus: bool = False,
    input_base: Any = "auto",
) -> str:
    """Format an integer in any base 2..36."""
    radix = normalize_base(10 if base is None else base)
    if isinstance(min_digits, bool) or not isinstance(min_digits, int) or min_digits < 0:
        raise ValueError("min_digits must be a non-negative integer")
    if isinstance(group, bool) or not isinstance(group, int) or group < 0:
        raise ValueError("group must be a non-negative integer")
    if not isinstance(group_separator, str):
        raise TypeError("group_separator must be a string")

    v = to_big_int(value, base=input_base)
    negative = v < 0
    magnitude = -v if negative else v
    digits = _digits_of_nonneg(magnitude, radix)
    if not uppercase:
        digits = digits.lower()
    if len(digits) < min_digits:
        digits = "0" * (min_digits - len(digits)) + digits
    if group > 0:
        digits = _group_digits(digits, group, group_separator)
    sign = "-" if negative else ("+" if show_plus and v > 0 else "")
    pre = BASE_PREFIXES.get(radix, "") if prefix else ""
    return sign + pre + digits


def _should_round_up(remainder: int, denominator: int, mode: str, negative: bool, last_digit: int) -> bool:
    twice = remainder * 2
    if mode == "truncate":
        return False
    if mode == "away-from-zero":
        return True
    if mode == "ceil":
        return not negative
    if mode == "floor":
        return negative
    if mode == "half-up":
        return twice >= denominator
    if mode == "half-down":
        return twice > denominator
    if mode == "half-even":
        if twice > denominator:
            return True
        if twice < denominator:
            return False
        return last_digit % 2 == 1
    raise BaseError("INVALID_ROUNDING_MODE", f'Unknown rounding mode "{mode}"')


def format_rational(
    value: Any,
    base: Any = 10,
    *,
    precision: int = DEFAULT_PRECISION,
    rounding: str = "half-up",
    trim: bool = True,
    repeat: bool = False,
    max_cycle: int = 10000,
    radix_point: str = ".",
    uppercase: bool = True,
    prefix: bool = False,
    group: int = 0,
    group_separator: str = " ",
    from_base: Any = "auto",
) -> str:
    """Format a rational number in any base 2..36 with exact or rounded digits."""
    radix = normalize_base(10 if base is None else base)
    if isinstance(precision, bool) or not isinstance(precision, int) or precision < 0:
        raise ValueError("precision must be a non-negative integer")
    if isinstance(max_cycle, bool) or not isinstance(max_cycle, int) or max_cycle < 1:
        raise ValueError("max_cycle must be a positive integer")
    if not isinstance(radix_point, str) or not radix_point:
        raise TypeError("radix_point must be a non-empty string")
    if not isinstance(group_separator, str):
        raise TypeError("group_separator must be a string")
    if isinstance(group, bool) or not isinstance(group, int) or group < 0:
        raise ValueError("group must be a non-negative integer")
    mode = _normalize_rounding(rounding)

    rational = to_rational(value, from_base=from_base)
    numerator = rational["numerator"]
    denominator = rational["denominator"]
    negative = numerator < 0
    abs_numerator = -numerator if negative else numerator
    int_part, remainder = divmod(abs_numerator, denominator)

    def render(int_value: int, fraction_text: str, is_zero: bool) -> str:
        int_digits = _digits_of_nonneg(int_value, radix)
        if not uppercase:
            int_digits = int_digits.lower()
        if group > 0:
            int_digits = _group_digits(int_digits, group, group_separator)
        sign = "-" if negative and not is_zero else ""
        pre = BASE_PREFIXES.get(radix, "") if prefix else ""
        return sign + pre + int_digits + (radix_point + fraction_text if fraction_text else "")

    if repeat:
        digits: list[int] = []
        seen: dict[int, int] = {}
        r = remainder
        cycle_start = -1
        while r != 0:
            prior = seen.get(r)
            if prior is not None:
                cycle_start = prior
                break
            if len(digits) >= max_cycle:
                raise BaseError(
                    "CYCLE_LIMIT",
                    f"No repetend found within {max_cycle} fraction digits in base {radix}",
                    base=radix,
                    max_cycle=max_cycle,
                )
            seen[r] = len(digits)
            q, r = divmod(r * radix, denominator)
            digits.append(q)
        frac_text = ""
        if digits:
            if cycle_start >= 0:
                prefix_digits = "".join(digit_char(d, uppercase) for d in digits[:cycle_start])
                cycle_digits = "".join(digit_char(d, uppercase) for d in digits[cycle_start:])
                frac_text = prefix_digits + "(" + cycle_digits + ")"
            else:
                frac_text = "".join(digit_char(d, uppercase) for d in digits)
        is_zero = int_part == 0 and not digits
        return render(int_part, frac_text, is_zero)

    digits = []
    r = remainder
    for _ in range(precision):
        if r == 0:
            break
        q, r = divmod(r * radix, denominator)
        digits.append(q)

    rounded_up = False
    if r != 0:
        last_digit = digits[-1] if digits else int_part % radix
        rounded_up = _should_round_up(r, denominator, mode, negative, last_digit)

    final_int = int_part
    if rounded_up:
        carry = True
        for i in range(len(digits) - 1, -1, -1):
            if not carry:
                break
            digits[i] += 1
            if digits[i] >= radix:
                digits[i] = 0
            else:
                carry = False
        if carry:
            final_int += 1

    if not trim:
        while len(digits) < precision:
            digits.append(0)
    else:
        while digits and digits[-1] == 0:
            digits.pop()

    is_zero = final_int == 0 and all(d == 0 for d in digits)
    frac_text = "".join(digit_char(d, uppercase) for d in digits)
    return render(final_int, frac_text, is_zero)


def convert_base(text: str, from_base: Any, to_base: Any, **options: Any) -> str:
    """Convert a base literal from one base to another."""
    parsed = parse_rational(text, base=from_base)
    return format_rational(
        {"numerator": parsed["numerator"], "denominator": parsed["denominator"]},
        to_base,
        **options,
    )


def is_terminating(value: Any, base: Any = 10, *, from_base: Any = "auto") -> bool:
    """True when the rational's expansion in the given base terminates."""
    radix = normalize_base(10 if base is None else base)
    rational = to_rational(value, from_base=from_base)
    d = rational["denominator"]
    while True:
        g = math.gcd(d, radix)
        if g == 1:
            break
        d //= g
    return d == 1


# ---------------------------------------------------------------------------
# Fixed-width words
# ---------------------------------------------------------------------------


def validate_width(width: Any = None) -> int:
    """Validate a word width; None selects DEFAULT_WIDTH."""
    if width is None:
        return DEFAULT_WIDTH
    if isinstance(width, bool) or not isinstance(width, int) or width < 1 or width > MAX_WIDTH:
        raise ValueError(f"Word width must be an integer from 1 to {MAX_WIDTH}")
    return width


def mask_of(width: Any = None) -> int:
    """Bit mask with the low ``width`` bits set."""
    return (1 << validate_width(width)) - 1


def modulus_of(width: Any = None) -> int:
    """Modulus 2^width."""
    return 1 << validate_width(width)


def word_info(width: Any = None) -> dict[str, int]:
    """Range and mask information for a word width."""
    w = validate_width(width)
    modulus = 1 << w
    half = modulus >> 1
    return {
        "width": w,
        "modulus": modulus,
        "mask": modulus - 1,
        "minSigned": -half,
        "maxSigned": half - 1,
        "maxUnsigned": modulus - 1,
    }


def coerce_word(value: Any, width: Any = None, *, base: Any = "auto") -> int:
    """Coerce a value to the canonical unsigned width-bit pattern."""
    w = validate_width(width)
    if isinstance(value, str):
        v = parse_integer(value, base=base)
    else:
        v = to_big_int(value)
    return v & ((1 << w) - 1)


def to_unsigned(value: Any, width: Any = None, *, base: Any = "auto") -> int:
    """Alias for coerce_word: interpret a value as an unsigned width-bit word."""
    return coerce_word(value, width, base=base)


def to_signed(value: Any, width: Any = None, *, base: Any = "auto") -> int:
    """Interpret a value as a signed two's-complement integer of the given width."""
    w = validate_width(width)
    u = coerce_word(value, w, base=base)
    half = 1 << (w - 1)
    return u - (1 << w) if u >= half else u


def is_negative(value: Any, width: Any = None, *, base: Any = "auto") -> bool:
    """True when the value's sign bit is set for the given width."""
    return to_signed(value, width, base=base) < 0


def fits_signed(value: Any, width: Any = None, *, base: Any = "auto") -> bool:
    """True when a mathematical integer fits in a signed word of this width."""
    w = validate_width(width)
    v = parse_integer(value, base=base) if isinstance(value, str) else to_big_int(value)
    half = 1 << (w - 1)
    return -half <= v < half


def fits_unsigned(value: Any, width: Any = None, *, base: Any = "auto") -> bool:
    """True when a mathematical integer fits in an unsigned word of this width."""
    w = validate_width(width)
    v = parse_integer(value, base=base) if isinstance(value, str) else to_big_int(value)
    return 0 <= v < (1 << w)


def bit_and(a: Any, b: Any, width: Any = None) -> int:
    """Bitwise AND of two width-bit words."""
    w = validate_width(width)
    return (coerce_word(a, w) & coerce_word(b, w)) & mask_of(w)


def bit_or(a: Any, b: Any, width: Any = None) -> int:
    """Bitwise OR of two width-bit words."""
    w = validate_width(width)
    return (coerce_word(a, w) | coerce_word(b, w)) & mask_of(w)


def bit_xor(a: Any, b: Any, width: Any = None) -> int:
    """Bitwise XOR of two width-bit words."""
    w = validate_width(width)
    return (coerce_word(a, w) ^ coerce_word(b, w)) & mask_of(w)


def bit_not(a: Any, width: Any = None) -> int:
    """Bitwise NOT (one's complement) within the given width."""
    w = validate_width(width)
    return (~coerce_word(a, w)) & mask_of(w)


def bit_nand(a: Any, b: Any, width: Any = None) -> int:
    """Bitwise NAND: NOT (a AND b)."""
    w = validate_width(width)
    return (~(coerce_word(a, w) & coerce_word(b, w))) & mask_of(w)


def bit_nor(a: Any, b: Any, width: Any = None) -> int:
    """Bitwise NOR: NOT (a OR b)."""
    w = validate_width(width)
    return (~(coerce_word(a, w) | coerce_word(b, w))) & mask_of(w)


def bit_xnor(a: Any, b: Any, width: Any = None) -> int:
    """Bitwise XNOR: NOT (a XOR b)."""
    w = validate_width(width)
    return (~(coerce_word(a, w) ^ coerce_word(b, w))) & mask_of(w)


def _to_shift_count(count: Any) -> int:
    if isinstance(count, bool):
        raise TypeError("Shift count must be an integer")
    if isinstance(count, int):
        n = count
    elif isinstance(count, float):
        if not math.isfinite(count) or not count.is_integer():
            raise ValueError("Shift count must be an integer")
        n = int(count)
    else:
        raise TypeError("Shift count must be an integer")
    if n < 0:
        raise ValueError("Shift count must not be negative")
    return n


def shift_left(a: Any, count: Any, width: Any = None) -> int:
    """Left shift within the width; bits shifted out are discarded."""
    w = validate_width(width)
    u = coerce_word(a, w)
    n = _to_shift_count(count)
    if n >= w:
        return 0
    return (u << n) & mask_of(w)


def shift_right_logical(a: Any, count: Any, width: Any = None) -> int:
    """Logical (zero-filling) right shift."""
    w = validate_width(width)
    u = coerce_word(a, w)
    n = _to_shift_count(count)
    if n >= w:
        return 0
    return u >> n


def shift_right_arithmetic(a: Any, count: Any, width: Any = None) -> int:
    """Arithmetic (sign-extending) right shift; returns the unsigned pattern."""
    w = validate_width(width)
    u = coerce_word(a, w)
    n = _to_shift_count(count)
    signed = to_signed(u, w)
    if n >= w:
        return mask_of(w) if signed < 0 else 0
    return (signed >> n) & mask_of(w)


def rotate_left(a: Any, count: Any, width: Any = None) -> int:
    """Rotate left by ``count`` bits; count is reduced modulo the width."""
    w = validate_width(width)
    u = coerce_word(a, w)
    n = _to_shift_count(count) % w
    if n == 0:
        return u
    mask = mask_of(w)
    return ((u << n) | (u >> (w - n))) & mask


def rotate_right(a: Any, count: Any, width: Any = None) -> int:
    """Rotate right by ``count`` bits; count is reduced modulo the width."""
    w = validate_width(width)
    u = coerce_word(a, w)
    n = _to_shift_count(count) % w
    if n == 0:
        return u
    mask = mask_of(w)
    return ((u >> n) | (u << (w - n))) & mask


def _validate_bit_index(index: Any, width: int) -> int:
    if isinstance(index, bool) or not isinstance(index, int) or index < 0 or index >= width:
        raise ValueError(f"Bit index must be from 0 to {width - 1}")
    return index


def bit_at(a: Any, index: Any, width: Any = None) -> int:
    """Bit at position index (0 = least significant): 0 or 1."""
    w = validate_width(width)
    idx = _validate_bit_index(index, w)
    return (coerce_word(a, w) >> idx) & 1


def test_bit(a: Any, index: Any, width: Any = None) -> bool:
    """Bit at position index as a boolean."""
    return bit_at(a, index, width) == 1


def set_bit(a: Any, index: Any, width: Any = None) -> int:
    """Return a copy with bit index set."""
    w = validate_width(width)
    idx = _validate_bit_index(index, w)
    return (coerce_word(a, w) | (1 << idx)) & mask_of(w)


def clear_bit(a: Any, index: Any, width: Any = None) -> int:
    """Return a copy with bit index cleared."""
    w = validate_width(width)
    idx = _validate_bit_index(index, w)
    return (coerce_word(a, w) & ~(1 << idx)) & mask_of(w)


def toggle_bit(a: Any, index: Any, width: Any = None) -> int:
    """Return a copy with bit index inverted."""
    w = validate_width(width)
    idx = _validate_bit_index(index, w)
    return (coerce_word(a, w) ^ (1 << idx)) & mask_of(w)


def popcount(a: Any, width: Any = None) -> int:
    """Number of set bits in the unsigned word pattern."""
    w = validate_width(width)
    return coerce_word(a, w).bit_count()


def bit_length(a: Any, width: Any = None) -> int:
    """Number of significant bits in the unsigned word pattern (0 for zero)."""
    w = validate_width(width)
    return coerce_word(a, w).bit_length()


def leading_zeros(a: Any, width: Any = None) -> int:
    """Number of leading zero bits in the width-bit pattern."""
    w = validate_width(width)
    return w - bit_length(a, w)


def trailing_zeros(a: Any, width: Any = None) -> int:
    """Number of trailing zero bits in the width-bit pattern (width for zero)."""
    w = validate_width(width)
    u = coerce_word(a, w)
    if u == 0:
        return w
    return (u & -u).bit_length() - 1


def add_wrap(a: Any, b: Any, width: Any = None) -> int:
    """Addition modulo 2^width."""
    w = validate_width(width)
    return (coerce_word(a, w) + coerce_word(b, w)) & mask_of(w)


def sub_wrap(a: Any, b: Any, width: Any = None) -> int:
    """Subtraction modulo 2^width."""
    w = validate_width(width)
    return (coerce_word(a, w) - coerce_word(b, w)) & mask_of(w)


def mul_wrap(a: Any, b: Any, width: Any = None) -> int:
    """Multiplication modulo 2^width."""
    w = validate_width(width)
    return (coerce_word(a, w) * coerce_word(b, w)) & mask_of(w)


def neg_wrap(a: Any, width: Any = None) -> int:
    """Two's-complement negation modulo 2^width."""
    w = validate_width(width)
    return (-coerce_word(a, w)) & mask_of(w)


def parse_word(text: Any, width: Any = None, *, base: Any = "auto", signed: bool = True, wrap: bool = True) -> int:
    """Parse a literal into a width-bit word."""
    w = validate_width(width)
    v = parse_integer(text, base=base) if isinstance(text, str) else to_big_int(text)
    if not wrap:
        if signed:
            if not fits_signed(v, w):
                raise ValueError(f"Value {v} does not fit in a signed {w}-bit word")
        elif not fits_unsigned(v, w):
            raise ValueError(f"Value {v} does not fit in an unsigned {w}-bit word")
    u = v & ((1 << w) - 1)
    return to_signed(u, w) if signed else u


def _digits_for_width(bits: int, radix: int) -> int:
    if bits <= 0:
        return 0
    target = 1 << bits
    capacity = 1
    digits = 0
    while capacity < target:
        capacity *= radix
        digits += 1
    return digits


def format_word(
    value: Any,
    width: Any = None,
    *,
    base: Any = 10,
    signed: bool = True,
    pattern: str = "twos-complement",
    uppercase: bool = True,
    prefix: bool = False,
    pad: bool = False,
    min_digits: int | None = None,
    group: int = 0,
    group_separator: str = " ",
    input_base: Any = "auto",
) -> str:
    """Format a width-bit word for display."""
    w = validate_width(width)
    radix = normalize_base(10 if base is None else base)
    if pattern not in ("twos-complement", "sign-magnitude"):
        raise BaseError(
            "INVALID_PATTERN",
            f'Unknown word display pattern "{pattern}"; expected twos-complement or sign-magnitude',
            pattern=pattern,
        )
    if min_digits is not None and (isinstance(min_digits, bool) or not isinstance(min_digits, int) or min_digits < 0):
        raise ValueError("min_digits must be a non-negative integer")
    u = coerce_word(value, w, base=input_base)

    if radix == 10:
        v = to_signed(u, w) if signed else u
        return format_integer(
            v,
            10,
            uppercase=uppercase,
            prefix=prefix,
            min_digits=min_digits if min_digits is not None else 0,
            group=group,
            group_separator=group_separator,
        )

    if signed and pattern == "twos-complement":
        full = _digits_for_width(w, radix)
        md = min_digits if min_digits is not None else (full if pad else 0)
        return format_integer(
            u,
            radix,
            uppercase=uppercase,
            prefix=prefix,
            min_digits=md,
            group=group,
            group_separator=group_separator,
        )

    if not signed:
        full = _digits_for_width(w, radix)
        md = min_digits if min_digits is not None else (full if pad else 0)
        return format_integer(
            u,
            radix,
            uppercase=uppercase,
            prefix=prefix,
            min_digits=md,
            group=group,
            group_separator=group_separator,
        )

    s = to_signed(u, w)
    full = _digits_for_width(w - 1, radix)
    md = min_digits if min_digits is not None else (full if pad else 0)
    return format_integer(
        s,
        radix,
        uppercase=uppercase,
        prefix=prefix,
        min_digits=md,
        group=group,
        group_separator=group_separator,
    )


def format_word_all(
    value: Any,
    width: Any = None,
    *,
    signed: bool = True,
    uppercase: bool = True,
    pad: bool = False,
    group: int = 0,
    group_separator: str = " ",
    input_base: Any = "auto",
) -> dict[str, str]:
    """Format one word in all four programmer-calculator bases at once."""
    w = validate_width(width)
    u = coerce_word(value, w, base=input_base)
    return {
        "bin": format_word(u, w, base=2, signed=signed, uppercase=uppercase, pad=pad, group=group, group_separator=group_separator),
        "oct": format_word(u, w, base=8, signed=signed, uppercase=uppercase, pad=pad, group=group, group_separator=group_separator),
        "dec": format_word(u, w, base=10, signed=signed, uppercase=uppercase, pad=pad, group=group, group_separator=group_separator),
        "hex": format_word(u, w, base=16, signed=signed, uppercase=uppercase, pad=pad, group=group, group_separator=group_separator),
    }


# Short aliases for assembly-style call sites.
band = bit_and
bor = bit_or
bxor = bit_xor
bnot = bit_not
shl = shift_left
shr = shift_right_logical
sar = shift_right_arithmetic
rol = rotate_left
ror = rotate_right
