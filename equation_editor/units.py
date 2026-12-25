"""Physical units, dimensional analysis, quantities and CODATA constants.

Pure standard-library implementation. Unit factors and quantity values are
exact ``fractions.Fraction`` values, so conversions such as 1 in = 2.54 cm and
0.1 m + 0.2 m = 0.3 m are exact; decimal display rounds only at the end.
Irrational unit definitions (degree, revolution) use a 60-digit value of pi.

The public API mirrors ``units.js``: ``parse_unit``, ``convert``,
``parse_query``, ``convert_units_tool``, ``Quantity``, ``format_number``,
``get_constant``, ``constant_quantity`` and friends.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from fractions import Fraction
from typing import Any, Dict, Iterable, List, Optional, Tuple

Rational = Fraction

MAX_DECIMAL_EXPONENT = 100000
ROUNDING_MODES = ('half-up', 'half-even', 'truncate', 'floor', 'ceiling')
NUMBER_FORMATS = ('auto', 'normal', 'scientific', 'engineering')


class UnitError(ValueError):
    """Raised for unit, quantity, conversion or constant lookup errors."""

    def __init__(self, message: str, code: str = 'UNIT_ERROR', details: Optional[Dict[str, Any]] = None):
        super().__init__(message)
        self.code = code
        self.details = details or {}


def to_fraction(value: Any) -> Fraction:
    """Convert numbers and numeric strings to an exact Fraction.

    Floats are interpreted through their shortest decimal representation so
    that 0.1 becomes 1/10 rather than the binary approximation.
    """
    if isinstance(value, Fraction):
        return value
    if isinstance(value, bool):
        raise UnitError(f'Cannot interpret {value!r} as a number', 'INVALID_NUMBER')
    if isinstance(value, int):
        return Fraction(value)
    if isinstance(value, float):
        if not math.isfinite(value):
            raise UnitError(f'Not a finite number: {value}', 'INVALID_NUMBER')
        return Fraction(str(value))
    if isinstance(value, str):
        text = value.strip().replace('\u2212', '-').replace('\u2013', '-').replace('\u2014', '-')
        if not text:
            raise UnitError('Empty number', 'INVALID_NUMBER')
        try:
            return Fraction(text)
        except (ValueError, ZeroDivisionError) as exc:
            raise UnitError(f'Cannot parse number: {value!r}', 'INVALID_NUMBER') from exc
    if isinstance(value, (tuple, list)) and len(value) == 2:
        return Fraction(int(value[0]), int(value[1]))
    raise UnitError(f'Cannot interpret {value!r} as a number', 'INVALID_NUMBER')


def _round_nonnegative(num: int, den: int, mode: str) -> int:
    q, r = divmod(num, den)
    if r == 0:
        return q
    if mode == 'truncate' or mode == 'floor':
        return q
    if mode == 'ceiling':
        return q + 1
    if mode == 'half-up':
        return q + 1 if 2 * r >= den else q
    if mode == 'half-even':
        twice = 2 * r
        if twice > den:
            return q + 1
        if twice < den:
            return q
        return q if q % 2 == 0 else q + 1
    raise UnitError(f'Unknown rounding mode: {mode}', 'ROUNDING_MODE')


def _round_signed(num: int, den: int, mode: str) -> int:
    if mode in ('floor', 'ceiling'):
        if num >= 0:
            return _round_nonnegative(num, den, mode)
        a = -num
        if mode == 'floor':
            return -_round_nonnegative(a, den, 'ceiling')
        return -_round_nonnegative(a, den, 'floor')
    if num >= 0:
        return _round_nonnegative(num, den, mode)
    return -_round_nonnegative(-num, den, mode)


_SUPERSCRIPT = str.maketrans('0123456789-', '⁰¹²³⁴⁵⁶⁷⁸⁹⁻')


def _superscript_int(value: int) -> str:
    return str(value).translate(_SUPERSCRIPT)


def _trim_fraction(text: str) -> str:
    if '.' not in text:
        return text
    return text.rstrip('0').rstrip('.')


def format_number(value: Any, sigfigs: int = 12, format: str = 'normal',
                  rounding: str = 'half-up', notation: str = 'e',
                  exponent_sign: bool = True, scientific_below: int = -9,
                  scientific_above: int = 15, fraction: bool = False,
                  mixed: bool = False) -> str:
    """Format a number (or exact rational) as a decimal string.

    format is 'normal', 'scientific', 'engineering' or 'auto' (normal inside
    [10^scientific_below, 10^scientific_above), scientific outside).
    rounding is 'half-up', 'half-even', 'truncate', 'floor' or 'ceiling'.
    """
    r = to_fraction(value)
    if fraction or mixed:
        if r.denominator == 1:
            return str(r.numerator)
        sign = '-' if r.numerator < 0 else ''
        a = abs(r.numerator)
        if mixed:
            whole, rem = divmod(a, r.denominator)
            if whole == 0:
                return f'{sign}{rem}/{r.denominator}'
            return f'{sign}{whole} {rem}/{r.denominator}'
        return f'{sign}{a}/{r.denominator}'
    if not isinstance(sigfigs, int) or sigfigs < 1 or sigfigs > 10000:
        raise UnitError(f'Invalid number of significant digits: {sigfigs}', 'FORMAT_OPTIONS')
    if rounding not in ROUNDING_MODES:
        raise UnitError(f'Unknown rounding mode: {rounding}', 'ROUNDING_MODE')
    if format not in NUMBER_FORMATS:
        raise UnitError(f'Unknown number format: {format}', 'NUMBER_FORMAT')
    if notation not in ('e', 'E', '×10^'):
        raise UnitError(f'Unknown exponent notation: {notation}', 'FORMAT_OPTIONS')
    if r.numerator == 0:
        return '0'

    a = abs(r.numerator)
    b = r.denominator
    e = len(str(a)) - len(str(b))

    def cmp_pow10(exp: int) -> int:
        if exp >= 0:
            rhs = b * 10 ** exp
            return -1 if a < rhs else (1 if a > rhs else 0)
        lhs = a * 10 ** (-exp)
        return -1 if lhs < b else (1 if lhs > b else 0)

    while cmp_pow10(e) < 0:
        e -= 1
    while cmp_pow10(e + 1) >= 0:
        e += 1

    if format == 'auto':
        format = 'scientific' if (e < scientific_below or e >= scientific_above) else 'normal'

    step = e - sigfigs + 1
    num = r.numerator
    den = r.denominator
    if step >= 0:
        den *= 10 ** step
    else:
        num *= 10 ** (-step)
    q_signed = _round_signed(num, den, rounding)
    if q_signed == 0:
        return '0'
    negative = q_signed < 0
    q_abs = -q_signed if negative else q_signed
    sign = '-' if negative else ''
    digits = str(q_abs)
    sci_exp = step + len(digits) - 1

    def render_power(exp: int) -> str:
        if notation == '×10^':
            return f'×10{_superscript_int(exp)}'
        sign_char = '-' if exp < 0 else ('' if not exponent_sign else '+')
        sep = 'E' if notation == 'E' else 'e'
        return f'{sep}{sign_char}{abs(exp)}'

    if format == 'scientific':
        first = digits[0]
        rest = digits[1:].rstrip('0')
        mantissa = f'{first}.{rest}' if rest else first
        return f'{sign}{mantissa}{render_power(sci_exp)}'

    if format == 'engineering':
        big_e = (e // 3) * 3
        shift = step - big_e
        if shift >= 0:
            mantissa = digits + '0' * shift
        else:
            point = len(digits) + shift
            if point > 0:
                mantissa = f'{digits[:point]}.{digits[point:]}'
            else:
                mantissa = f"0.{'0' * (-point)}{digits}"
            mantissa = _trim_fraction(mantissa)
        return f'{sign}{mantissa}{render_power(big_e)}'

    if step >= 0:
        out = digits + '0' * step
    else:
        point = len(digits) + step
        if point > 0:
            out = f'{digits[:point]}.{digits[point:]}'
        else:
            out = f"0.{'0' * (-point)}{digits}"
        out = _trim_fraction(out)
    return sign + out


def format_rational(value: Any, **options: Any) -> str:
    return format_number(value, **{**options, 'fraction': True})


# ---------------------------------------------------------------------------
# Dimensions
# ---------------------------------------------------------------------------

DIMS_NAMES = {
    'L': 'length', 'M': 'mass', 'T': 'time', 'I': 'electric current',
    'Θ': 'temperature', 'N': 'amount', 'J': 'luminous intensity',
    'B': 'information', 'A': 'angle',
}

_BASE_SYMBOLS = {
    'L': 'm', 'M': 'kg', 'T': 's', 'I': 'A', 'Θ': 'K', 'N': 'mol',
    'J': 'cd', 'B': 'bit', 'A': 'rad',
}


def _dims_to_map(dims: Dict[str, Any]) -> Dict[str, Fraction]:
    out: Dict[str, Fraction] = {}
    for key, value in (dims or {}).items():
        r = to_fraction(value)
        if r != 0:
            out[key] = r
    return out


def normalize_dims(dims: Dict[str, Any]) -> Dict[str, Any]:
    mapped = _dims_to_map(dims)
    out: Dict[str, Any] = {}
    for key in sorted(mapped):
        r = mapped[key]
        out[key] = int(r.numerator) if r.denominator == 1 else f'{r.numerator}/{r.denominator}'
    return out


def _dims_add(a: Dict[str, Fraction], b: Dict[str, Fraction], sign: int = 1) -> Dict[str, Fraction]:
    out = dict(a)
    for key, value in b.items():
        nxt = out.get(key, Fraction(0)) + sign * value
        if nxt == 0:
            out.pop(key, None)
        else:
            out[key] = nxt
    return out


def _dims_scale(a: Dict[str, Fraction], factor: Fraction) -> Dict[str, Fraction]:
    out: Dict[str, Fraction] = {}
    for key, value in a.items():
        nxt = value * factor
        if nxt != 0:
            out[key] = nxt
    return out


def dims_key(dims: Dict[str, Any]) -> Tuple[Tuple[str, str], ...]:
    return tuple(sorted((k, str(v)) for k, v in normalize_dims(dims).items()))


def dims_equal(a: Dict[str, Any], b: Dict[str, Any]) -> bool:
    return dims_key(a) == dims_key(b)


def dimension_label(dims: Dict[str, Any]) -> str:
    normalized = normalize_dims(dims)
    if not normalized:
        return 'dimensionless'
    parts = []
    for key in sorted(normalized):
        exp = normalized[key]
        name = DIMS_NAMES.get(key, key)
        parts.append(name if exp == 1 else f'{name}^{exp}')
    return ' · '.join(parts)


def _format_exponent(exp: Fraction, unicode: bool) -> str:
    if exp.denominator == 1:
        if exp.numerator == 1:
            return ''
        return _superscript_int(exp.numerator) if unicode else f'^{exp.numerator}'
    return f'^({exp.numerator}/{exp.denominator})'


# ---------------------------------------------------------------------------
# Units
# ---------------------------------------------------------------------------

PI_DIGITS = '3.141592653589793238462643383279502884197169399375105820974944'
PI_RATIONAL = Fraction(PI_DIGITS)
DEGREE_FACTOR = PI_RATIONAL / 180


@dataclass(frozen=True)
class Unit:
    parts: Dict[str, Fraction] = field(default_factory=dict)
    factor: Fraction = Fraction(1)
    offset: Fraction = Fraction(0)
    dims: Dict[str, Any] = field(default_factory=dict)
    kind: str = 'linear'
    exact_factor: bool = True
    symbol: Optional[str] = None
    name: Optional[str] = None
    id: Optional[str] = None
    prefixable: bool = False
    short_symbol: Optional[str] = None

    def __post_init__(self) -> None:
        parts = {k: to_fraction(v) for k, v in self.parts.items() if to_fraction(v) != 0}
        object.__setattr__(self, 'parts', parts)
        object.__setattr__(self, 'factor', to_fraction(self.factor))
        object.__setattr__(self, 'offset', to_fraction(self.offset))
        object.__setattr__(self, 'dims', normalize_dims(self.dims))

    def is_dimensionless(self) -> bool:
        return not self.dims

    def is_temperature_scale(self) -> bool:
        return self.kind == 'temp'

    def is_affine(self) -> bool:
        return self.kind == 'temp' and self.offset != 0

    def compatible(self, other: 'Unit') -> bool:
        return dims_equal(self.dims, other.dims)

    def pow(self, exponent: Any) -> 'Unit':
        return _power_unit(self, to_fraction(exponent))

    def root(self, index: int) -> 'Unit':
        return _power_unit(self, Fraction(1, int(index)))

    def mul(self, other: 'Unit') -> 'Unit':
        return _multiply_units(self, other)

    def div(self, other: 'Unit') -> 'Unit':
        return _divide_units(self, other)

    def format(self, **options: Any) -> str:
        return format_unit(self, **options)

    def __str__(self) -> str:
        return format_unit(self)


def _unit_parts_map(unit: Unit) -> Dict[str, Fraction]:
    return {k: to_fraction(v) for k, v in unit.parts.items()}


def _merge_parts(a: Dict[str, Fraction], b: Dict[str, Fraction], sign: int = 1) -> Dict[str, Fraction]:
    out = dict(a)
    for key, value in b.items():
        nxt = out.get(key, Fraction(0)) + sign * value
        if nxt == 0:
            out.pop(key, None)
        else:
            out[key] = nxt
    return out


def format_unit(unit: Any, unicode: bool = True, **_: Any) -> str:
    u = unit if isinstance(unit, Unit) else parse_unit(unit)
    entries = [(sym, to_fraction(exp)) for sym, exp in u.parts.items()]
    if not entries:
        return ''
    numerator: List[str] = []
    denominator: List[str] = []
    for sym, exp in entries:
        if exp > 0:
            numerator.append(f'{sym}{_format_exponent(exp, unicode)}')
        elif exp < 0:
            denominator.append(f'{sym}{_format_exponent(-exp, unicode)}')
    join = '·' if unicode else '*'
    if not denominator:
        return join.join(numerator)
    top = join.join(numerator) if numerator else '1'
    bottom = f'({join.join(denominator)})' if len(denominator) > 1 else denominator[0]
    return f'{top}/{bottom}'


def _assert_composable(unit: Unit, operation: str) -> None:
    if unit.kind == 'temp' and unit.offset != 0:
        raise UnitError(
            f'Temperature unit "{format_unit(unit)}" has an offset and cannot be used in {operation}; '
            'convert it to K or use a temperature difference (Δ°C or Δ°F)',
            'AFFINE_TEMPERATURE',
        )


def _make_composite(parts: Dict[str, Fraction], factor: Fraction,
                    dims: Dict[str, Fraction], exact_factor: bool) -> Unit:
    return Unit(parts=parts, factor=factor, offset=Fraction(0),
                dims={k: (int(v.numerator) if v.denominator == 1 else f'{v.numerator}/{v.denominator}')
                      for k, v in dims.items()},
                kind='linear', exact_factor=exact_factor)


def _multiply_units(a: Unit, b: Unit) -> Unit:
    _assert_composable(a, 'a product')
    _assert_composable(b, 'a product')
    dims = _dims_add(_dims_to_map(a.dims), _dims_to_map(b.dims))
    parts = _merge_parts(_unit_parts_map(a), _unit_parts_map(b))
    return _make_composite(parts, a.factor * b.factor, dims, a.exact_factor and b.exact_factor)


def _divide_units(a: Unit, b: Unit) -> Unit:
    _assert_composable(a, 'a quotient')
    _assert_composable(b, 'a quotient')
    dims = _dims_add(_dims_to_map(a.dims), _dims_to_map(b.dims), -1)
    parts = _merge_parts(_unit_parts_map(a), _unit_parts_map(b), -1)
    return _make_composite(parts, a.factor / b.factor, dims, a.exact_factor and b.exact_factor)


def _iroot_floor(n: int, k: int) -> int:
    if n < 0:
        raise UnitError('Even root of a negative integer', 'DOMAIN')
    if k <= 0:
        raise UnitError('Root index must be positive', 'DOMAIN')
    if k == 1 or n < 2:
        return n
    lo, hi = 0, 1 << ((n.bit_length() + k - 1) // k + 1)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if mid ** k <= n:
            lo = mid
        else:
            hi = mid - 1
    return lo


def _nth_root_exact(r: Fraction, k: int) -> Optional[Fraction]:
    if k <= 0:
        raise UnitError('Root index must be positive', 'DOMAIN')
    if k == 1:
        return r
    if r.numerator < 0 and k % 2 == 0:
        return None
    negative = r.numerator < 0
    a = abs(r.numerator)
    ra = _iroot_floor(a, k)
    if ra ** k != a:
        return None
    rb = _iroot_floor(r.denominator, k)
    if rb ** k != r.denominator:
        return None
    out = Fraction(ra, rb)
    return -out if negative else out


def rational_power(base: Any, exponent: Any) -> Tuple[Fraction, bool]:
    """Raise a rational to a rational power; returns (value, exact)."""
    r = to_fraction(base)
    exp = to_fraction(exponent)
    if exp.denominator == 1:
        return r ** int(exp.numerator), True
    root = _nth_root_exact(r, exp.denominator)
    if root is not None:
        return root ** int(exp.numerator), True
    decimals = 40
    negative = r.numerator < 0
    if negative and exp.denominator % 2 == 0:
        raise UnitError('Even root of a negative number is not real', 'DOMAIN')
    scaled = abs(r.numerator) * 10 ** (decimals * exp.denominator) // r.denominator
    root_int = _iroot_floor(scaled, exp.denominator)
    approx = Fraction(-root_int if negative else root_int, 10 ** decimals)
    approx = approx ** int(exp.numerator)
    return approx, False


def _power_unit(unit: Unit, exp: Fraction) -> Unit:
    if exp == 1:
        return unit
    if exp == 0:
        return DIMENSIONLESS
    _assert_composable(unit, 'a power')
    value, exact = rational_power(unit.factor, exp)
    dims = _dims_scale(_dims_to_map(unit.dims), exp)
    parts: Dict[str, Fraction] = {}
    for key, power in _unit_parts_map(unit).items():
        nxt = power * exp
        if nxt != 0:
            parts[key] = nxt
    return Unit(parts=parts, factor=value, offset=Fraction(0),
                dims={k: (int(v.numerator) if v.denominator == 1 else f'{v.numerator}/{v.denominator}')
                      for k, v in dims.items()},
                kind='linear', exact_factor=unit.exact_factor and exact)


DIMENSIONLESS = Unit(parts={}, factor=Fraction(1), offset=Fraction(0), dims={}, kind='linear', exact_factor=True)


# ---------------------------------------------------------------------------
# Unit registry
# ---------------------------------------------------------------------------

UNITS: Dict[str, Unit] = {}
_PREFIXED_CACHE: Dict[str, Unit] = {}
_UNIT_DEFINITIONS: List[Dict[str, Any]] = []


def _define_unit(symbol: str, aliases: Iterable[str], factor: Any, dims: Dict[str, Any],
                 *, name: Optional[str] = None, offset: Any = 0, kind: Optional[str] = None,
                 prefixable: bool = False, exact_factor: bool = True, unit_id: Optional[str] = None,
                 short_symbol: Optional[str] = None) -> Unit:
    fac = to_fraction(factor)
    off = to_fraction(offset)
    unit_kind = kind if kind is not None else ('temp' if off != 0 else 'linear')
    unit = Unit(
        parts={symbol: Fraction(1)}, factor=fac, offset=off, dims=dims, kind=unit_kind,
        exact_factor=exact_factor, symbol=symbol, name=name or symbol,
        id=unit_id or symbol, prefixable=prefixable, short_symbol=short_symbol,
    )
    all_aliases = [symbol] + [a for a in aliases if a]
    for alias in all_aliases:
        UNITS[alias] = unit
    _UNIT_DEFINITIONS.append({'unit': unit, 'aliases': all_aliases, 'symbol': symbol})
    return unit


for _alias in ('1', 'one', 'ratio'):
    UNITS[_alias] = DIMENSIONLESS

# Ratios and dimensionless counts
_define_unit('%', ['percent', 'pct'], '0.01', {})
_define_unit('‰', ['permille'], '0.001', {})
_define_unit('ppm', [], '1e-6', {})
_define_unit('ppb', [], '1e-9', {})
_define_unit('sr', ['steradian', 'steradians'], 1, {})

# Length
_define_unit('m', ['meter', 'meters', 'metre', 'metres'], 1, {'L': 1}, name='meter', prefixable=True)
_define_unit('in', ['inch', 'inches', '"'], '0.0254', {'L': 1}, name='inch')
_define_unit('ft', ['foot', 'feet', "'"], '0.3048', {'L': 1}, name='foot')
_define_unit('yd', ['yard', 'yards'], '0.9144', {'L': 1}, name='yard')
_define_unit('mi', ['mile', 'miles'], '1609.344', {'L': 1}, name='mile')
_define_unit('nmi', ['nauticalmile', 'nautical mile', 'nautical miles'], 1852, {'L': 1}, name='nautical mile')
_define_unit('Å', ['angstrom', 'angstroms', 'A_ang'], '1e-10', {'L': 1}, name='angstrom')
_define_unit('au', ['astronomicalunit', 'astronomical unit', 'astronomical units', 'AU'], '149597870700', {'L': 1}, name='astronomical unit')
_define_unit('ly', ['lightyear', 'light year', 'light years'], '9460730472580800', {'L': 1}, name='light year')
_define_unit('pc', ['parsec', 'parsecs'], '3.0856775814913673e16', {'L': 1}, name='parsec')
_define_unit('fm', ['fermi', 'fermis'], '1e-15', {'L': 1}, name='fermi')
_define_unit('mil', ['mils', 'thou'], '2.54e-5', {'L': 1}, name='mil')

# Mass (SI base kilogram)
_define_unit('kg', ['kilogram', 'kilograms'], 1, {'M': 1}, name='kilogram')
_define_unit('g', ['gram', 'grams'], '1e-3', {'M': 1}, name='gram', prefixable=True)
_define_unit('lb', ['lbs', 'pound', 'pounds'], '0.45359237', {'M': 1}, name='pound')
_define_unit('oz', ['ounce', 'ounces'], '0.028349523125', {'M': 1}, name='ounce')
_define_unit('st', ['stone', 'stones'], '6.35029318', {'M': 1}, name='stone')
_define_unit('t', ['tonne', 'tonnes', 'metric ton', 'metric tons'], 1000, {'M': 1}, name='tonne')
_define_unit('ton', ['short ton', 'short tons'], '907.18474', {'M': 1}, name='short ton')
_define_unit('longton', ['long ton', 'long tons'], '1016.0469088', {'M': 1}, name='long ton')
_define_unit('ct', ['carat', 'carats'], '0.0002', {'M': 1}, name='carat')
_define_unit('u', ['amu', 'dalton', 'daltons', 'Da', 'atomic mass unit', 'atomic mass units'], '1.66053906892e-27', {'M': 1}, name='atomic mass unit')
_define_unit('slug', ['slugs'], '14.593902937206364', {'M': 1}, name='slug')
_define_unit('gr', ['grain', 'grains'], '6.479891e-5', {'M': 1}, name='grain')

# Time
_define_unit('s', ['sec', 'second', 'seconds'], 1, {'T': 1}, name='second', prefixable=True)
_define_unit('min', ['minute', 'minutes'], 60, {'T': 1}, name='minute')
_define_unit('h', ['hr', 'hour', 'hours'], 3600, {'T': 1}, name='hour')
_define_unit('d', ['day', 'days'], 86400, {'T': 1}, name='day')
_define_unit('week', ['weeks', 'wk'], 604800, {'T': 1}, name='week')
_define_unit('year', ['years', 'yr'], 31557600, {'T': 1}, name='Julian year')
_define_unit('month', ['months', 'mo'], 2629800, {'T': 1}, name='month (1/12 Julian year)')

# Electricity and magnetism
_define_unit('A', ['amp', 'amps', 'ampere', 'amperes'], 1, {'I': 1}, name='ampere', prefixable=True)
_define_unit('C', ['coulomb', 'coulombs'], 1, {'I': 1, 'T': 1}, name='coulomb', prefixable=True)
_define_unit('Ah', ['amp hour', 'amp-hour', 'amp hours'], 3600, {'I': 1, 'T': 1}, name='ampere hour', prefixable=True)
_define_unit('mAh', [], 3.6, {'I': 1, 'T': 1}, name='milliampere hour')
_define_unit('V', ['volt', 'volts'], 1, {'M': 1, 'L': 2, 'T': -3, 'I': -1}, name='volt', prefixable=True)
_define_unit('Ω', ['ohm', 'ohms', 'Ohm', 'Ohms'], 1, {'M': 1, 'L': 2, 'T': -3, 'I': -2}, name='ohm', prefixable=True)
_define_unit('S', ['siemens'], 1, {'M': -1, 'L': -2, 'T': 3, 'I': 2}, name='siemens', prefixable=True)
_define_unit('F', ['farad', 'farads'], 1, {'M': -1, 'L': -2, 'T': 4, 'I': 2}, name='farad', prefixable=True)
_define_unit('H', ['henry', 'henries'], 1, {'M': 1, 'L': 2, 'T': -2, 'I': -2}, name='henry', prefixable=True)
_define_unit('Wb', ['weber', 'webers'], 1, {'M': 1, 'L': 2, 'T': -2, 'I': -1}, name='weber', prefixable=True)
_define_unit('T', ['tesla', 'teslas'], 1, {'M': 1, 'T': -2, 'I': -1}, name='tesla', prefixable=True)
_define_unit('G', ['gauss'], '1e-4', {'M': 1, 'T': -2, 'I': -1}, name='gauss')

# Temperature scales and differences
_define_unit('K', ['kelvin', 'kelvins'], 1, {'Θ': 1}, name='kelvin', kind='temp', prefixable=True)
_define_unit('°C', ['℃', 'celsius', 'degree celsius', 'degrees celsius', 'degC', 'Celsius'], 1, {'Θ': 1},
             name='degree Celsius', kind='temp', offset=Fraction(5463, 20))
_define_unit('°F', ['℉', 'fahrenheit', 'degree fahrenheit', 'degrees fahrenheit', 'degF', 'Fahrenheit'],
             Fraction(5, 9), {'Θ': 1}, name='degree Fahrenheit', kind='temp', offset=Fraction(45967, 180))
_define_unit('°R', ['R', 'rankine', 'degree rankine', 'degrees rankine', 'degR', 'Rankine'],
             Fraction(5, 9), {'Θ': 1}, name='degree Rankine', kind='temp')
_define_unit('Δ°C', ['delta°C', 'deltaC', 'ΔC', 'degC_delta'], 1, {'Θ': 1}, name='degree Celsius difference', kind='tempDiff')
_define_unit('Δ°F', ['delta°F', 'deltaF', 'ΔF', 'degF_delta'], Fraction(5, 9), {'Θ': 1}, name='degree Fahrenheit difference', kind='tempDiff')
_define_unit('ΔK', ['deltaK', 'K_delta'], 1, {'Θ': 1}, name='kelvin difference', kind='tempDiff')

# Amount, luminous intensity, angle, information
_define_unit('mol', ['mole', 'moles'], 1, {'N': 1}, name='mole', prefixable=True)
_define_unit('kmol', [], 1000, {'N': 1}, name='kilomole')
_define_unit('cd', ['candela', 'candelas'], 1, {'J': 1}, name='candela', prefixable=True)
_define_unit('rad', ['radian', 'radians'], 1, {'A': 1}, name='radian', prefixable=True)
_define_unit('°', ['deg', 'degree', 'degrees'], DEGREE_FACTOR, {'A': 1}, name='degree', exact_factor=False)
_define_unit('arcmin', ['arcminute', 'arcminutes', '′'], PI_RATIONAL / 10800, {'A': 1}, name='arcminute', exact_factor=False)
_define_unit('arcsec', ['arcsecond', 'arcseconds', '″'], PI_RATIONAL / 648000, {'A': 1}, name='arcsecond', exact_factor=False)
_define_unit('rev', ['revolution', 'revolutions', 'turn', 'turns'], PI_RATIONAL * 2, {'A': 1}, name='revolution', exact_factor=False)
_define_unit('grad', ['gradian', 'gradians', 'gon'], PI_RATIONAL / 200, {'A': 1}, name='gradian', exact_factor=False)
_define_unit('bit', ['bits', 'b'], 1, {'B': 1}, name='bit', prefixable=True, short_symbol='b')
_define_unit('byte', ['bytes', 'B'], 8, {'B': 1}, name='byte', prefixable=True, short_symbol='B')
_define_unit('kB', ['KB', 'kilobyte', 'kilobytes'], 8000, {'B': 1}, name='kilobyte')
_define_unit('MB', ['megabyte', 'megabytes'], 8000000, {'B': 1}, name='megabyte')
_define_unit('GB', ['gigabyte', 'gigabytes'], 8000000000, {'B': 1}, name='gigabyte')
_define_unit('TB', ['terabyte', 'terabytes'], 8000000000000, {'B': 1}, name='terabyte')
_define_unit('KiB', ['kibibyte', 'kibibytes'], 8 * 1024, {'B': 1}, name='kibibyte')
_define_unit('MiB', ['mebibyte', 'mebibytes'], 8 * 1024 ** 2, {'B': 1}, name='mebibyte')
_define_unit('GiB', ['gibibyte', 'gibibytes'], 8 * 1024 ** 3, {'B': 1}, name='gibibyte')
_define_unit('TiB', ['tebibyte', 'tebibytes'], 8 * 1024 ** 4, {'B': 1}, name='tebibyte')

# Area and volume
_define_unit('ha', ['hectare', 'hectares'], 10000, {'L': 2}, name='hectare')
_define_unit('acre', ['acres'], '4046.8564224', {'L': 2}, name='acre')
_define_unit('sqm', ['sq m'], 1, {'L': 2}, name='square meter')
_define_unit('sqft', [], '0.09290304', {'L': 2}, name='square foot')
_define_unit('sqin', [], '0.00064516', {'L': 2}, name='square inch')
_define_unit('sqmi', [], '2589988.110336', {'L': 2}, name='square mile')
_define_unit('L', ['l', 'liter', 'liters', 'litre', 'litres'], '1e-3', {'L': 3}, name='liter', prefixable=True)
_define_unit('cbm', [], 1, {'L': 3}, name='cubic meter')
_define_unit('cc', [], '1e-6', {'L': 3}, name='cubic centimeter')
_define_unit('cuft', ['ft3', 'cu ft'], '0.028316846592', {'L': 3}, name='cubic foot')
_define_unit('cuin', ['in3', 'cu in'], '1.6387064e-5', {'L': 3}, name='cubic inch')
_define_unit('gal', ['gallon', 'gallons', 'US gallon', 'US gallons', 'usgal'], '0.003785411784', {'L': 3}, name='US gallon')
_define_unit('qt', ['quart', 'quarts'], '0.000946352946', {'L': 3}, name='US quart')
_define_unit('pt', ['pint', 'pints'], '0.000473176473', {'L': 3}, name='US pint')
_define_unit('cup', ['cups'], '0.0002365882365', {'L': 3}, name='US cup')
_define_unit('floz', ['fl oz', 'fl. oz.', 'fluid ounce', 'fluid ounces'], '2.95735295625e-5', {'L': 3}, name='US fluid ounce')
_define_unit('tbsp', ['tablespoon', 'tablespoons'], '1.478676478125e-5', {'L': 3}, name='tablespoon')
_define_unit('tsp', ['teaspoon', 'teaspoons'], '4.92892159375e-6', {'L': 3}, name='teaspoon')
_define_unit('impgal', ['imperial gallon', 'imperial gallons'], '0.00454609', {'L': 3}, name='imperial gallon')

# Force, energy, power, pressure, frequency
_define_unit('N', ['newton', 'newtons'], 1, {'M': 1, 'L': 1, 'T': -2}, name='newton', prefixable=True)
_define_unit('J', ['joule', 'joules'], 1, {'M': 1, 'L': 2, 'T': -2}, name='joule', prefixable=True)
_define_unit('erg', ['ergs'], '1e-7', {'M': 1, 'L': 2, 'T': -2}, name='erg')
_define_unit('cal', ['calorie', 'calories'], '4.184', {'M': 1, 'L': 2, 'T': -2}, name='calorie', prefixable=True)
_define_unit('kcal', ['Cal', 'kilocalorie', 'kilocalories'], '4184', {'M': 1, 'L': 2, 'T': -2}, name='kilocalorie')
_define_unit('eV', ['electronvolt', 'electronvolts'], '1.602176634e-19', {'M': 1, 'L': 2, 'T': -2}, name='electronvolt', prefixable=True)
_define_unit('Wh', ['watt hour', 'watt-hour', 'watt hours'], 3600, {'M': 1, 'L': 2, 'T': -2}, name='watt hour', prefixable=True)
_define_unit('BTU', ['btu'], '1055.05585262', {'M': 1, 'L': 2, 'T': -2}, name='British thermal unit')
_define_unit('W', ['watt', 'watts'], 1, {'M': 1, 'L': 2, 'T': -3}, name='watt', prefixable=True)
_define_unit('hp', ['horsepower'], '745.6998715822702', {'M': 1, 'L': 2, 'T': -3}, name='horsepower')
_define_unit('Pa', ['pascal', 'pascals'], 1, {'M': 1, 'L': -1, 'T': -2}, name='pascal', prefixable=True)
_define_unit('bar', ['bars'], 100000, {'M': 1, 'L': -1, 'T': -2}, name='bar', prefixable=True)
_define_unit('atm', ['atmosphere', 'atmospheres'], 101325, {'M': 1, 'L': -1, 'T': -2}, name='standard atmosphere')
_define_unit('torr', ['Torr', 'mmHg'], Fraction(101325, 760), {'M': 1, 'L': -1, 'T': -2}, name='torr')
_define_unit('psi', [], '6894.757293168', {'M': 1, 'L': -1, 'T': -2}, name='pound per square inch')
_define_unit('dyn', ['dyne', 'dynes'], '1e-5', {'M': 1, 'L': 1, 'T': -2}, name='dyne')
_define_unit('lbf', ['pound-force', 'pound force'], '4.4482216152605', {'M': 1, 'L': 1, 'T': -2}, name='pound-force')
_define_unit('kgf', ['kilogram-force'], '9.80665', {'M': 1, 'L': 1, 'T': -2}, name='kilogram-force')
_define_unit('Hz', ['hertz'], 1, {'T': -1}, name='hertz', prefixable=True)
_define_unit('rpm', ['revolutions per minute'], PI_RATIONAL * 2 / 60, {'T': -1, 'A': 1}, name='revolution per minute', exact_factor=False)

# Speed
_define_unit('mph', ['mi/h', 'miles per hour'], Fraction(1609344, 3600000), {'L': 1, 'T': -1}, name='mile per hour')
_define_unit('km/h', ['kph', 'kmh', 'kilometers per hour', 'kilometres per hour'], Fraction(1000, 3600), {'L': 1, 'T': -1}, name='kilometer per hour')
_define_unit('knot', ['knots', 'kn', 'kt'], Fraction(1852, 3600), {'L': 1, 'T': -1}, name='knot')
_define_unit('fps', ['ft/s'], '0.3048', {'L': 1, 'T': -1}, name='foot per second')

# Radiation, photometry, chemistry, viscosity
_define_unit('Bq', ['becquerel', 'becquerels'], 1, {'T': -1}, name='becquerel', prefixable=True)
_define_unit('Gy', ['gray', 'grays'], 1, {'L': 2, 'T': -2}, name='gray', prefixable=True)
_define_unit('Sv', ['sievert', 'sieverts'], 1, {'L': 2, 'T': -2}, name='sievert', prefixable=True)
_define_unit('Ci', ['curie', 'curies'], '3.7e10', {'T': -1}, name='curie')
_define_unit('kat', ['katal', 'katals'], 1, {'N': 1, 'T': -1}, name='katal', prefixable=True)
_define_unit('lm', ['lumen', 'lumens'], 1, {'J': 1}, name='lumen', prefixable=True)
_define_unit('lx', ['lux'], 1, {'J': 1, 'L': -2}, name='lux', prefixable=True)
_define_unit('M', ['molar', 'molarity'], 1000, {'N': 1, 'L': -3}, name='molar', prefixable=True)
_define_unit('P', ['poise'], '0.1', {'M': 1, 'L': -1, 'T': -1}, name='poise')
_define_unit('St', ['stokes'], '1e-4', {'L': 2, 'T': -1}, name='stokes')


# ---------------------------------------------------------------------------
# Prefixes
# ---------------------------------------------------------------------------

_PREFIX_DEFS = [
    ('Q', 'quetta', '1e30'), ('R', 'ronna', '1e27'), ('Y', 'yotta', '1e24'), ('Z', 'zetta', '1e21'),
    ('E', 'exa', '1e18'), ('P', 'peta', '1e15'), ('T', 'tera', '1e12'), ('G', 'giga', '1e9'),
    ('M', 'mega', '1e6'), ('k', 'kilo', '1e3'), ('h', 'hecto', '1e2'), ('da', 'deca', '1e1'),
    ('d', 'deci', '1e-1'), ('c', 'centi', '1e-2'), ('m', 'milli', '1e-3'),
    ('µ', 'micro', '1e-6'), ('u', None, '1e-6'), ('μ', None, '1e-6'),
    ('n', 'nano', '1e-9'), ('p', 'pico', '1e-12'), ('f', 'femto', '1e-15'), ('a', 'atto', '1e-18'),
    ('z', 'zepto', '1e-21'), ('y', 'yocto', '1e-24'), ('r', 'ronto', '1e-27'), ('q', 'quecto', '1e-30'),
    ('Ki', 'kibi', 1024), ('Mi', 'mebi', 1024 ** 2), ('Gi', 'gibi', 1024 ** 3),
    ('Ti', 'tebi', 1024 ** 4), ('Pi', 'pebi', 1024 ** 5), ('Ei', 'exbi', 1024 ** 6),
    ('Zi', 'zebi', 1024 ** 7), ('Yi', 'yobi', 1024 ** 8),
]

PREFIXES = tuple({'symbol': s, 'name': n, 'factor': to_fraction(f)} for s, n, f in _PREFIX_DEFS)
_PREFIX_BY_SYMBOL = sorted(PREFIXES, key=lambda p: len(p['symbol']), reverse=True)
_PREFIX_BY_NAME = sorted([p for p in PREFIXES if p['name']], key=lambda p: len(p['name']), reverse=True)


def _make_prefixed(prefix: Dict[str, Any], base: Unit) -> Unit:
    key = f"{prefix['symbol']}|{base.id}"
    cached = _PREFIXED_CACHE.get(key)
    if cached is not None:
        return cached
    symbol = prefix['symbol'] + (base.short_symbol or base.symbol or '')
    name = (prefix['name'] + base.name) if prefix['name'] else symbol
    unit = Unit(
        parts={symbol: Fraction(1)}, factor=prefix['factor'] * base.factor,
        offset=Fraction(0), dims=base.dims,
        kind='temp' if base.kind == 'temp' else 'linear',
        exact_factor=base.exact_factor, symbol=symbol, name=name, id=key, prefixable=False,
    )
    _PREFIXED_CACHE[key] = unit
    return unit


_WORD_RE = re.compile(r'^[^\W\d_]+$', re.UNICODE)


def _lookup_direct_or_plural(token: str) -> Optional[Unit]:
    if not token:
        return None
    direct = UNITS.get(token)
    if direct is not None:
        return direct
    if len(token) >= 2 and _WORD_RE.match(token):
        lower = token.lower()
        by_lower = UNITS.get(lower)
        if by_lower is not None:
            return by_lower
        if len(token) > 3:
            candidates = []
            if lower.endswith('ies'):
                candidates.append(lower[:-3] + 'y')
            if lower.endswith('es'):
                candidates.append(lower[:-2])
            if lower.endswith('s'):
                candidates.append(lower[:-1])
            for candidate in candidates:
                unit = UNITS.get(candidate)
                if unit is not None:
                    return unit
    return None


def lookup_unit(token: str) -> Optional[Unit]:
    """Resolve a single unit token (symbol, name, plural or prefixed form)."""
    text = str(token or '').strip()
    if not text:
        return None
    direct = _lookup_direct_or_plural(text)
    if direct is not None:
        return direct
    for prefix in _PREFIX_BY_SYMBOL:
        sym = prefix['symbol']
        if len(text) > len(sym) and text.startswith(sym):
            base = _lookup_direct_or_plural(text[len(sym):])
            if base is not None and base.prefixable and base.offset == 0:
                return _make_prefixed(prefix, base)
    lower = text.lower()
    for prefix in _PREFIX_BY_NAME:
        name = prefix['name']
        if len(lower) > len(name) and lower.startswith(name):
            base = _lookup_direct_or_plural(text[len(name):])
            if base is not None and base.prefixable and base.offset == 0:
                return _make_prefixed(prefix, base)
    return None


def list_units() -> List[Dict[str, Any]]:
    return [
        {
            'symbol': d['symbol'],
            'aliases': [a for a in d['aliases'] if a != d['symbol']],
            'name': d['unit'].name,
            'dims': d['unit'].dims,
            'factor': str(d['unit'].factor),
            'offset': str(d['unit'].offset),
            'kind': d['unit'].kind,
            'prefixable': d['unit'].prefixable,
        }
        for d in _UNIT_DEFINITIONS
    ]


_MULTIWORD_ALIASES = sorted(
    [(alias, unit.symbol or '') for alias, unit in UNITS.items() if re.search(r'\s', alias)],
    key=lambda item: len(item[0]), reverse=True,
)
_SUPERSCRIPT_MAP = {'⁰': '0', '¹': '1', '²': '2', '³': '3', '⁴': '4', '⁵': '5', '⁶': '6', '⁷': '7', '⁸': '8', '⁹': '9', '⁻': '-', '⁺': '+'}
_SUPERSCRIPT_RE = re.compile('[⁻⁺⁰¹²³⁴⁵⁶⁷⁸⁹]+')


def _normalize_unit_text(text: str) -> str:
    s = str(text or '')
    s = _SUPERSCRIPT_RE.sub(lambda m: '^' + ''.join(_SUPERSCRIPT_MAP.get(ch, ch) for ch in m.group(0)), s)
    s = s.replace('−', '-').replace('–', '-').replace('—', '-')
    for ch in '·⋅×∙':
        s = s.replace(ch, '*')
    s = s.replace('÷', '/').replace('⁄', '/')
    s = re.sub(r'([^\W\d_])-([^\W\d_])', r'\1 \2', s)
    s = re.sub(r'\bsquare\s+([^\W\d_°µμΩÅ]+)', r'\1^2', s, flags=re.IGNORECASE)
    s = re.sub(r'\bcubic\s+([^\W\d_°µμΩÅ]+)', r'\1^3', s, flags=re.IGNORECASE)
    for phrase, symbol in _MULTIWORD_ALIASES:
        if not symbol:
            continue
        pattern = re.compile(r'(?<![^\W\d_])' + re.escape(phrase) + r'(?![^\W\d_])', re.IGNORECASE)
        s = pattern.sub(f' {symbol} ', s)
    s = re.sub(r'\bper\b', '/', s, flags=re.IGNORECASE)
    s = re.sub(r'\s+', ' ', s).strip()
    return s


_IDENT_RE = re.compile(r'(?:[^\W\d_]|[%‰′″"\'_°℃℉])+', re.UNICODE)
_NUMBER_TOKEN_RE = re.compile(r'[+-]?\d+(?:\.\d+)?')


def _tokenize_unit(text: str, original: str) -> List[Dict[str, Any]]:
    tokens: List[Dict[str, Any]] = []
    i = 0
    while i < len(text):
        ch = text[i]
        if ch.isspace():
            i += 1
            continue
        if ch in '()*/^':
            tokens.append({'type': 'op', 'value': ch, 'start': i, 'end': i + 1})
            i += 1
            continue
        num = _NUMBER_TOKEN_RE.match(text, i)
        if num:
            tokens.append({'type': 'number', 'value': num.group(0), 'start': i, 'end': num.end()})
            i = num.end()
            continue
        ident = _IDENT_RE.match(text, i)
        if ident:
            tokens.append({'type': 'ident', 'value': ident.group(0), 'start': i, 'end': ident.end()})
            i = ident.end()
            continue
        raise UnitError(
            f'Unrecognized unit syntax near "{original[i:i + 12]}" (position {i})',
            'UNIT_SYNTAX', {'position': i, 'expression': original},
        )
    return tokens


def parse_unit(expression: Any) -> Unit:
    """Parse a unit expression into a Unit (see units.js for the grammar)."""
    if isinstance(expression, Unit):
        return expression
    if expression is None:
        return DIMENSIONLESS
    original = str(expression)
    normalized = _normalize_unit_text(original)
    if not normalized:
        return DIMENSIONLESS
    direct = lookup_unit(normalized)
    if direct is not None:
        return direct

    tokens = _tokenize_unit(normalized, original)
    if not tokens:
        return DIMENSIONLESS
    state = {'index': 0}

    def peek(offset: int = 0) -> Optional[Dict[str, Any]]:
        idx = state['index'] + offset
        return tokens[idx] if idx < len(tokens) else None

    def take() -> Optional[Dict[str, Any]]:
        token = peek()
        state['index'] += 1
        return token

    def syntax(message: str, token: Optional[Dict[str, Any]] = None) -> UnitError:
        tok = token if token is not None else peek()
        if tok:
            return UnitError(f'{message} at position {tok["start"]} in "{original}"', 'UNIT_SYNTAX',
                             {'position': tok['start'], 'expression': original})
        return UnitError(f'{message} at end of "{original}"', 'UNIT_SYNTAX',
                         {'position': len(original), 'expression': original})

    def parse_exponent() -> Fraction:
        open_tok = peek()
        if open_tok and open_tok['type'] == 'op' and open_tok['value'] == '(':
            take()
            first = take()
            if not first or first['type'] != 'number':
                raise syntax('Expected an exponent number', first)
            exp = to_fraction(first['value'])
            nxt = peek()
            if nxt and nxt['type'] == 'op' and nxt['value'] == '/':
                take()
                second = take()
                if not second or second['type'] != 'number':
                    raise syntax('Expected an exponent denominator', second)
                exp = exp / to_fraction(second['value'])
            close = take()
            if not close or close['type'] != 'op' or close['value'] != ')':
                raise syntax('Missing ")" after exponent', close)
            return exp
        first = take()
        if not first or first['type'] != 'number':
            raise syntax('Expected an exponent after "^"', first)
        exp = to_fraction(first['value'])
        slash = peek()
        denominator = peek(1)
        if (slash and slash['type'] == 'op' and slash['value'] == '/' and denominator
                and denominator['type'] == 'number' and slash['start'] == first['end']
                and denominator['start'] == slash['end']):
            take()
            take()
            exp = exp / to_fraction(denominator['value'])
        return exp

    def maybe_exponent(unit: Unit, previous_end: int) -> Unit:
        nxt = peek()
        if nxt and nxt['type'] == 'op' and nxt['value'] == '^':
            take()
            return _power_unit(unit, parse_exponent())
        if nxt and nxt['type'] == 'number' and nxt['start'] == previous_end:
            take()
            return _power_unit(unit, to_fraction(nxt['value']))
        return unit

    def parse_factor() -> Unit:
        token = peek()
        if not token:
            raise syntax('Unexpected end of unit expression')
        if token['type'] == 'op' and token['value'] == '(':
            take()
            inner = parse_expression()
            close = take()
            if not close or close['type'] != 'op' or close['value'] != ')':
                raise syntax('Missing closing parenthesis', close)
            return maybe_exponent(inner, close['end'])
        if token['type'] == 'ident':
            take()
            unit = lookup_unit(token['value'])
            if unit is None:
                raise UnitError(
                    f'Unknown unit: "{token["value"]}" in "{original}" (position {token["start"]})',
                    'UNKNOWN_UNIT', {'unit': token['value'], 'position': token['start'], 'expression': original},
                )
            return maybe_exponent(unit, token['end'])
        if token['type'] == 'number':
            take()
            value = to_fraction(token['value'])
            if value != 1:
                raise syntax(f'Unexpected number "{token["value"]}" in unit expression', token)
            return DIMENSIONLESS
        raise syntax(f'Unexpected token "{token["value"]}"', token)

    def parse_term() -> Unit:
        unit = parse_factor()
        while True:
            nxt = peek()
            if not nxt:
                break
            if nxt['type'] == 'op' and nxt['value'] == '*':
                take()
                unit = _multiply_units(unit, parse_factor())
            elif nxt['type'] == 'ident' or (nxt['type'] == 'op' and nxt['value'] == '('):
                unit = _multiply_units(unit, parse_factor())
            elif nxt['type'] == 'number':
                unit = _multiply_units(unit, parse_factor())
            else:
                break
        return unit

    def parse_expression() -> Unit:
        first = peek()
        if first and first['type'] == 'op' and first['value'] == '/':
            unit = DIMENSIONLESS
        else:
            unit = parse_term()
        while True:
            nxt = peek()
            if nxt and nxt['type'] == 'op' and nxt['value'] == '/':
                take()
                unit = _divide_units(unit, parse_term())
            else:
                break
        return unit

    result = parse_expression()
    if state['index'] < len(tokens):
        raise syntax(f'Unexpected token "{tokens[state["index"]]["value"]}"', tokens[state['index']])
    return result


# ---------------------------------------------------------------------------
# Quantities
# ---------------------------------------------------------------------------

_DERIVED_SI = [
    ('Hz', {'T': -1}), ('N', {'M': 1, 'L': 1, 'T': -2}), ('Pa', {'M': 1, 'L': -1, 'T': -2}),
    ('J', {'M': 1, 'L': 2, 'T': -2}), ('W', {'M': 1, 'L': 2, 'T': -3}), ('C', {'I': 1, 'T': 1}),
    ('V', {'M': 1, 'L': 2, 'T': -3, 'I': -1}), ('F', {'M': -1, 'L': -2, 'T': 4, 'I': 2}),
    ('Ω', {'M': 1, 'L': 2, 'T': -3, 'I': -2}), ('S', {'M': -1, 'L': -2, 'T': 3, 'I': 2}),
    ('Wb', {'M': 1, 'L': 2, 'T': -2, 'I': -1}), ('T', {'M': 1, 'T': -2, 'I': -1}),
    ('H', {'M': 1, 'L': 2, 'T': -2, 'I': -2}), ('lx', {'J': 1, 'L': -2}), ('lm', {'J': 1}),
    ('Bq', {'T': -1}), ('Gy', {'L': 2, 'T': -2}), ('Sv', {'L': 2, 'T': -2}), ('kat', {'N': 1, 'T': -1}),
]
_DERIVED_BY_DIMS: Dict[Tuple[Tuple[str, str], ...], Unit] = {}
for _sym, _dims in _DERIVED_SI:
    _DERIVED_BY_DIMS.setdefault(dims_key(_dims), UNITS[_sym])


def _coerce_quantity(value: Any) -> 'Quantity':
    return value if isinstance(value, Quantity) else Quantity(value)


def _describe_quantity(quantity: 'Quantity') -> str:
    return quantity.format()


def _fold_dimensionless(value: Fraction, unit: Unit) -> 'Quantity':
    if not unit.dims:
        return Quantity(value * unit.factor, DIMENSIONLESS)
    return Quantity(value, unit)


def _base_unit_for_dims(dims: Dict[str, Any]) -> Unit:
    normalized = normalize_dims(dims)
    entries = list(normalized.items())
    if not entries:
        return DIMENSIONLESS
    if len(entries) == 1 and entries[0][0] == 'Θ' and entries[0][1] == 1:
        return UNITS['K']
    parts: Dict[str, Fraction] = {}
    for key, exp in entries:
        symbol = _BASE_SYMBOLS.get(key)
        if not symbol:
            raise UnitError(f'Unknown dimension: {key}', 'DIMENSION')
        parts[symbol] = to_fraction(exp)
    return Unit(parts=parts, factor=Fraction(1), offset=Fraction(0), dims=normalized,
                kind='linear', exact_factor=True)


def _convert_quantity(quantity: 'Quantity', to_unit: Unit) -> 'Quantity':
    from_unit = quantity.unit
    if not from_unit.compatible(to_unit):
        raise UnitError(
            f'Incompatible dimensions: {format_unit(from_unit) or "1"} is {dimension_label(from_unit.dims)}, '
            f'while {format_unit(to_unit) or "1"} is {dimension_label(to_unit.dims)}',
            'INCOMPATIBLE_DIMENSIONS', {'from': from_unit.dims, 'to': to_unit.dims},
        )
    if from_unit.kind == 'temp' and to_unit.kind == 'temp':
        kelvin = quantity.value * from_unit.factor + from_unit.offset
        result = Quantity((kelvin - to_unit.offset) / to_unit.factor, to_unit)
        result.approximate = quantity.approximate or not to_unit.exact_factor
        return result
    if from_unit.kind == 'tempDiff' or to_unit.kind == 'tempDiff':
        if (from_unit.kind == 'temp' and from_unit.offset != 0) or (to_unit.kind == 'temp' and to_unit.offset != 0):
            raise UnitError(
                'Cannot convert between an absolute temperature scale (°C/°F) and a temperature difference; '
                'use Δ°C or Δ°F for differences',
                'TEMPERATURE_KIND',
            )
        result = Quantity(quantity.value * from_unit.factor / to_unit.factor, to_unit)
        result.approximate = quantity.approximate or not to_unit.exact_factor
        return result
    result = Quantity(quantity.value * from_unit.factor / to_unit.factor, to_unit)
    result.approximate = quantity.approximate or not to_unit.exact_factor
    return result


class Quantity:
    """An exact rational value together with a unit."""

    def __init__(self, value: Any, unit: Any = None):
        if isinstance(value, Quantity):
            self.value = value.value
            self.unit = value.unit
            self.approximate = value.approximate
            return
        if isinstance(value, str) and unit in (None, ''):
            parsed = parse_quantity(value)
            self.value = parsed.value
            self.unit = parsed.unit
            self.approximate = parsed.approximate
            return
        self.value = to_fraction(value)
        if unit is None or unit == '':
            self.unit = DIMENSIONLESS
        elif isinstance(unit, Unit):
            self.unit = unit
        else:
            self.unit = parse_unit(unit)
        self.approximate = not self.unit.exact_factor

    @property
    def dimensions(self) -> Dict[str, Any]:
        return self.unit.dims

    @property
    def dimension_label(self) -> str:
        return dimension_label(self.unit.dims)

    @property
    def is_dimensionless(self) -> bool:
        return not self.unit.dims

    @property
    def is_approximate(self) -> bool:
        return self.approximate or not self.unit.exact_factor

    def clone(self) -> 'Quantity':
        q = Quantity(self.value, self.unit)
        q.approximate = self.approximate
        return q

    def to(self, target_unit: Any) -> 'Quantity':
        unit = target_unit if isinstance(target_unit, Unit) else parse_unit(target_unit)
        return _convert_quantity(self, unit)

    def to_base(self) -> 'Quantity':
        from_unit = self.unit
        base_unit = _base_unit_for_dims(from_unit.dims)
        if from_unit.kind == 'temp':
            return Quantity(self.value * from_unit.factor + from_unit.offset, base_unit)
        if from_unit.kind == 'tempDiff':
            return Quantity(self.value * from_unit.factor, UNITS['ΔK'])
        return _fold_dimensionless(self.value * from_unit.factor, base_unit)

    def add(self, other: Any) -> 'Quantity':
        b = _coerce_quantity(other)
        if not self.unit.compatible(b.unit):
            raise UnitError(
                f'Cannot add {_describe_quantity(self)} and {_describe_quantity(b)}: incompatible dimensions '
                f'({self.dimension_label} vs {b.dimension_label})',
                'INCOMPATIBLE_DIMENSIONS',
            )
        a_kind, b_kind = self.unit.kind, b.unit.kind
        a_affine = a_kind == 'temp' and self.unit.offset != 0
        b_affine = b_kind == 'temp' and b.unit.offset != 0
        if a_affine and b_affine:
            raise UnitError(
                'Cannot add two absolute temperatures; subtract them to get a temperature difference or add a difference in Δ°C/Δ°F',
                'AFFINE_TEMPERATURE',
            )
        if a_kind == 'temp' and b_kind == 'temp':
            if a_affine or b_affine:
                kelvin = (self.value * self.unit.factor + self.unit.offset
                          + b.value * b.unit.factor + b.unit.offset)
                value = (kelvin - self.unit.offset) / self.unit.factor
                return Quantity(value, self.unit)
            converted = b.value * b.unit.factor / self.unit.factor
            return Quantity(self.value + converted, self.unit)
        if a_kind in ('temp', 'tempDiff') and b_kind in ('temp', 'tempDiff'):
            if a_kind == 'temp':
                delta_k = b.value * b.unit.factor
                kelvin = self.value * self.unit.factor + self.unit.offset + delta_k
                return Quantity((kelvin - self.unit.offset) / self.unit.factor, self.unit)
            if b_kind == 'temp':
                delta_k = self.value * self.unit.factor
                kelvin = b.value * b.unit.factor + b.unit.offset + delta_k
                return Quantity((kelvin - b.unit.offset) / b.unit.factor, b.unit)
        converted = b.value * b.unit.factor / self.unit.factor
        return Quantity(self.value + converted, self.unit)

    def sub(self, other: Any) -> 'Quantity':
        b = _coerce_quantity(other)
        if not self.unit.compatible(b.unit):
            raise UnitError(
                f'Cannot subtract {_describe_quantity(b)} from {_describe_quantity(self)}: incompatible dimensions '
                f'({self.dimension_label} vs {b.dimension_label})',
                'INCOMPATIBLE_DIMENSIONS',
            )
        a_kind, b_kind = self.unit.kind, b.unit.kind
        if a_kind == 'temp' and b_kind == 'temp':
            a_affine = self.unit.offset != 0
            b_affine = b.unit.offset != 0
            if a_affine and b_affine:
                kelvin = (self.value * self.unit.factor + self.unit.offset
                          - b.value * b.unit.factor - b.unit.offset)
                return Quantity(kelvin, UNITS['ΔK'])
            if a_affine and not b_affine:
                kelvin = (self.value * self.unit.factor + self.unit.offset
                          - b.value * b.unit.factor)
                return Quantity((kelvin - self.unit.offset) / self.unit.factor, self.unit)
            if not a_affine and b_affine:
                kelvin = (self.value * self.unit.factor
                          - (b.value * b.unit.factor + b.unit.offset))
                return Quantity(kelvin, UNITS['ΔK'])
            converted = b.value * b.unit.factor / self.unit.factor
            return Quantity(self.value - converted, self.unit)
        if a_kind == 'temp' and b_kind == 'tempDiff':
            delta_k = b.value * b.unit.factor
            kelvin = self.value * self.unit.factor + self.unit.offset - delta_k
            return Quantity((kelvin - self.unit.offset) / self.unit.factor, self.unit)
        if a_kind == 'tempDiff' and b_kind == 'temp':
            delta_k = self.value * self.unit.factor - (b.value * b.unit.factor + b.unit.offset)
            return Quantity(delta_k, UNITS['ΔK'])
        if a_kind == 'tempDiff' and b_kind == 'tempDiff':
            converted = b.value * b.unit.factor / self.unit.factor
            return Quantity(self.value - converted, self.unit)
        converted = b.value * b.unit.factor / self.unit.factor
        return Quantity(self.value - converted, self.unit)

    def mul(self, other: Any) -> 'Quantity':
        b = _coerce_quantity(other)
        _assert_composable(self.unit, 'multiplication')
        _assert_composable(b.unit, 'multiplication')
        unit = _multiply_units(self.unit, b.unit)
        value = self.value * b.value
        if not unit.dims:
            value *= unit.factor
            q = Quantity(value, DIMENSIONLESS)
            q.approximate = self.is_approximate or b.is_approximate
            return q
        q = Quantity(value, unit)
        q.approximate = self.is_approximate or b.is_approximate
        return q

    def div(self, other: Any) -> 'Quantity':
        b = _coerce_quantity(other)
        if b.value == 0:
            raise UnitError('Division by zero', 'DIV_ZERO')
        _assert_composable(self.unit, 'division')
        _assert_composable(b.unit, 'division')
        unit = _divide_units(self.unit, b.unit)
        value = self.value / b.value
        if not unit.dims:
            value *= unit.factor
            q = Quantity(value, DIMENSIONLESS)
            q.approximate = self.is_approximate or b.is_approximate
            return q
        q = Quantity(value, unit)
        q.approximate = self.is_approximate or b.is_approximate
        return q

    def pow(self, exponent: Any) -> 'Quantity':
        if isinstance(exponent, Quantity):
            if not exponent.is_dimensionless:
                raise UnitError('Exponent must be dimensionless', 'DIMENSION')
            exp = exponent.to_base().value
        else:
            exp = to_fraction(exponent)
        _assert_composable(self.unit, 'a power')
        unit_power = _power_unit(self.unit, exp)
        value_power, value_exact = rational_power(self.value, exp)
        if not unit_power.dims:
            q = Quantity(value_power * unit_power.factor, DIMENSIONLESS)
        else:
            q = Quantity(value_power, unit_power)
        q.approximate = self.is_approximate or not value_exact or not unit_power.exact_factor
        return q

    def root(self, index: int) -> 'Quantity':
        n = int(index)
        if n <= 0:
            raise UnitError('Root index must be positive', 'DOMAIN')
        return self.pow(Fraction(1, n))

    def sqrt(self) -> 'Quantity':
        return self.root(2)

    def cbrt(self) -> 'Quantity':
        return self.root(3)

    def neg(self) -> 'Quantity':
        q = Quantity(-self.value, self.unit)
        q.approximate = self.approximate
        return q

    def abs(self) -> 'Quantity':
        q = Quantity(abs(self.value), self.unit)
        q.approximate = self.approximate
        return q

    def compare(self, other: Any) -> int:
        b = _coerce_quantity(other)
        if not self.unit.compatible(b.unit):
            raise UnitError(
                f'Cannot compare {_describe_quantity(self)} and {_describe_quantity(b)}: incompatible dimensions '
                f'({self.dimension_label} vs {b.dimension_label})',
                'INCOMPATIBLE_DIMENSIONS',
            )
        av = self.to_base().value
        bv = b.to_base().value
        return -1 if av < bv else (1 if av > bv else 0)

    def equals(self, other: Any) -> bool:
        try:
            return self.compare(other) == 0
        except UnitError:
            return False

    def approx_equals(self, other: Any, tolerance: float = 1e-12) -> bool:
        b = _coerce_quantity(other)
        if not self.unit.compatible(b.unit):
            return False
        av = float(self.to_base().value)
        bv = float(b.to_base().value)
        scale = max(1.0, abs(av), abs(bv))
        return abs(av - bv) <= abs(tolerance) * scale

    def simplify(self) -> 'Quantity':
        if self.is_dimensionless:
            return Quantity(self.value * self.unit.factor, DIMENSIONLESS)
        if (self.unit.kind not in ('temp', 'tempDiff') and self.unit.factor == 1
                and self.unit.exact_factor):
            derived = _DERIVED_BY_DIMS.get(dims_key(self.unit.dims))
            if derived is not None:
                q = Quantity(self.value, derived)
                q.approximate = self.approximate
                return q
        return self.clone()

    def format(self, sigfigs: int = 12, format: str = 'auto', rounding: str = 'half-up',
               notation: str = 'e', fraction: bool = False, mixed: bool = False,
               unit: bool = True, space: Optional[bool] = None, unicode: bool = True,
               approx_prefix: bool = False, exponent_sign: bool = True,
               scientific_below: int = -9, scientific_above: int = 15) -> str:
        number_text = format_number(
            self.value, sigfigs=sigfigs, format=format, rounding=rounding,
            notation=notation, fraction=fraction, mixed=mixed,
            exponent_sign=exponent_sign, scientific_below=scientific_below,
            scientific_above=scientific_above,
        )
        if approx_prefix and self.is_approximate:
            number_text = '≈ ' + number_text
        if not unit:
            return number_text
        unit_text = format_unit(self.unit, unicode=unicode)
        if not unit_text:
            return number_text
        no_space = unit_text in ('%', '‰', '°', '′', '″')
        use_space = (not no_space) if space is None else space
        return f'{number_text} {unit_text}' if use_space else f'{number_text}{unit_text}'

    def to_json(self) -> Dict[str, str]:
        return {'value': str(self.value), 'unit': format_unit(self.unit, unicode=False)}

    @classmethod
    def from_json(cls, data: Dict[str, Any]) -> 'Quantity':
        return cls(to_fraction(data['value']), parse_unit(data.get('unit', '')))

    def __str__(self) -> str:
        return self.format()

    def __repr__(self) -> str:
        return f'Quantity({self.value!r}, {format_unit(self.unit)!r})'

    def __add__(self, other: Any) -> 'Quantity':
        return self.add(other)

    def __sub__(self, other: Any) -> 'Quantity':
        return self.sub(other)

    def __mul__(self, other: Any) -> 'Quantity':
        return self.mul(other)

    def __truediv__(self, other: Any) -> 'Quantity':
        return self.div(other)

    def __pow__(self, exponent: Any) -> 'Quantity':
        return self.pow(exponent)

    def __neg__(self) -> 'Quantity':
        return self.neg()

    def __abs__(self) -> 'Quantity':
        return self.abs()


_QUANTITY_MIXED_RE = re.compile(r'^([+-]?\d+)\s+(\d+)\s*/\s*(\d+)\s*(.*)$')
_QUANTITY_FRACTION_RE = re.compile(r'^([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)\s*/\s*([+-]?(?:\d+(?:\.\d*)?|\.\d+))\s*(.*)$')
_QUANTITY_NUMBER_RE = re.compile(r'^([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)\s*(.*)$')


def parse_quantity(text: Any) -> Quantity:
    """Parse text such as "9.81 m/s^2", "-40 °C", "1/2 in" or "3 1/2 ft"."""
    if isinstance(text, Quantity):
        return text
    original = str(text if text is not None else '').strip().replace('−', '-').replace('–', '-').replace('—', '-')
    if not original:
        raise UnitError('Empty quantity', 'QUANTITY_SYNTAX')
    m = _QUANTITY_MIXED_RE.match(original)
    if m:
        value = to_fraction(m.group(1)) + to_fraction(m.group(2)) / to_fraction(m.group(3))
        rest = m.group(4)
    else:
        m = _QUANTITY_FRACTION_RE.match(original)
        if m:
            value = to_fraction(m.group(1)) / to_fraction(m.group(2))
            rest = m.group(3)
        else:
            m = _QUANTITY_NUMBER_RE.match(original)
            if not m:
                raise UnitError(f'Expected a number at the start of "{original}"', 'QUANTITY_SYNTAX',
                                {'expression': original})
            value = to_fraction(m.group(1))
            rest = m.group(2)
    rest = rest.strip()
    unit = parse_unit(rest) if rest else DIMENSIONLESS
    q = Quantity(value, unit)
    q.approximate = not unit.exact_factor
    return q


def quantity(value: Any, unit: Any = None) -> Quantity:
    return Quantity(value, unit)


def format_quantity(value: Any, **options: Any) -> str:
    q = value if isinstance(value, Quantity) else parse_quantity(value)
    return q.format(**options)


# ---------------------------------------------------------------------------
# Conversion helpers and natural-language queries
# ---------------------------------------------------------------------------

def convert(value: Any, from_unit: Any, to_unit: Any) -> Dict[str, Any]:
    """Convert a value between two units and return a detailed result dict."""
    from_u = from_unit if isinstance(from_unit, Unit) else parse_unit(from_unit)
    to_u = to_unit if isinstance(to_unit, Unit) else parse_unit(to_unit)
    if not from_u.compatible(to_u):
        raise UnitError(
            f'Incompatible dimensions: {from_unit} is {dimension_label(from_u.dims)}, '
            f'while {to_unit} is {dimension_label(to_u.dims)}',
            'INCOMPATIBLE_DIMENSIONS', {'from': from_u.dims, 'to': to_u.dims},
        )
    input_value = to_fraction(value)
    converted = _convert_quantity(Quantity(input_value, from_u), to_u)
    numeric = float(converted.value)
    from_text = from_unit.strip() if isinstance(from_unit, str) else format_unit(from_u)
    to_text = to_unit.strip() if isinstance(to_unit, str) else format_unit(to_u)
    formatted_number = format_number(converted.value, sigfigs=10, format='auto')
    formatted = f'{formatted_number} {to_text}'
    temperature = from_u.kind == 'temp' or to_u.kind == 'temp'
    steps = [
        f'Identify dimensions: {dimension_label(from_u.dims)} = {dimension_label(to_u.dims)}',
        ('Convert via kelvin using the affine temperature scales.' if temperature else
         f'Multiply by {format_number(from_u.factor, sigfigs=10, format="auto")} to SI base, '
         f'then divide by {format_number(to_u.factor, sigfigs=10, format="auto")}.'),
        f'{format_number(input_value, sigfigs=10, format="auto")} {from_text} = {formatted}',
    ]
    return {
        'ok': True,
        'input_value': float(input_value),
        'from_unit': from_text,
        'to_unit': to_text,
        'result': numeric,
        'value': numeric,
        'exact': str(converted.value),
        'exact_decimal': format_number(converted.value, sigfigs=15, format='auto'),
        'formatted': formatted,
        'expression': formatted,
        'dimensions': from_u.dims,
        'dimension_label': dimension_label(from_u.dims),
        'factor_from': float(from_u.factor),
        'factor_to': float(to_u.factor),
        'steps': steps,
    }


def convert_value(value: Any, from_unit: Any, to_unit: Any) -> float:
    return convert(value, from_unit, to_unit)['result']


def convert_exact(value: Any, from_unit: Any, to_unit: Any) -> Fraction:
    from_u = from_unit if isinstance(from_unit, Unit) else parse_unit(from_unit)
    to_u = to_unit if isinstance(to_unit, Unit) else parse_unit(to_unit)
    return _convert_quantity(Quantity(value, from_u), to_u).value


_QUERY_SEPARATOR_RE = re.compile(r'\s*(?:->|→|⟶|\binto\b|\bto\b|\bin\b|\bas\b|=)\s*', re.IGNORECASE)
_QUERY_SIDE_RE = re.compile(r'^([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?(?:\s*/\s*\d+(?:\.\d*)?)?)\s*(.*)$')


def _parse_query_side(text: str, fallback: Any) -> Optional[Tuple[Fraction, str]]:
    s = text.strip()
    if not s:
        return None
    m = _QUERY_SIDE_RE.match(s)
    if m:
        raw = m.group(1)
        if '/' in raw:
            left, right = raw.split('/', 1)
            value = to_fraction(left.strip()) / to_fraction(right.strip())
        else:
            value = to_fraction(raw)
        return value, m.group(2).strip()
    if fallback is not None:
        return to_fraction(fallback), s
    return None


def parse_query(query: str, default_value: Any = None) -> Dict[str, Any]:
    """Parse a conversion query such as "60 mph to m/s" or "72 °F in °C"."""
    raw = str(query or '').strip().replace(',', '').replace('−', '-').replace('–', '-').replace('—', '-')
    if not raw:
        raise UnitError('Empty conversion query', 'QUERY_SYNTAX')

    reverse = re.match(
        r'^how many\s+(.+?)\s+(?:in|are in)\s+([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)\s*(.+)$',
        raw, re.IGNORECASE,
    )
    if reverse:
        return convert(to_fraction(reverse.group(2)), reverse.group(3).strip(), reverse.group(1).strip())

    s = re.sub(r'^\s*(?:convert|how many|what is)\s+', '', raw, flags=re.IGNORECASE).strip()
    deferred_error: Optional[UnitError] = None
    deferred_unknown: Optional[UnitError] = None
    for match in _QUERY_SEPARATOR_RE.finditer(s):
        left = s[:match.start()].strip()
        right = s[match.end():].strip()
        if not left or not right:
            continue
        parsed = _parse_query_side(left, default_value)
        if parsed is None:
            continue
        value, left_unit = parsed
        try:
            from_u = parse_unit(left_unit)
            to_u = parse_unit(right)
            return convert(value, from_u, to_u)
        except UnitError as error:
            if deferred_error is None and error.code in ('INCOMPATIBLE_DIMENSIONS', 'TEMPERATURE_KIND'):
                deferred_error = error
            if deferred_unknown is None and error.code == 'UNKNOWN_UNIT':
                deferred_unknown = error
    if deferred_error is not None:
        raise deferred_error
    if deferred_unknown is not None:
        raise deferred_unknown
    raise UnitError('Could not parse conversion query. Try "10 km to miles" or "72 °F in °C".', 'QUERY_SYNTAX')


def convert_units_tool(args: Dict[str, Any]) -> Dict[str, Any]:
    """Conversion entry point: accepts a query or value + from_unit + to_unit."""
    query = args.get('query') or args.get('input') or args.get('expression') or args.get('text')
    value = args.get('value')
    from_unit = args.get('from_unit') or args.get('from') or args.get('source_unit')
    to_unit = args.get('to_unit') or args.get('to') or args.get('target_unit')
    if query and not (from_unit and to_unit):
        result = parse_query(str(query), default_value=value)
    elif from_unit and to_unit and value is not None:
        result = convert(value, str(from_unit), str(to_unit))
    else:
        raise UnitError('Provide a unit query or value + from_unit + to_unit.', 'QUERY_SYNTAX')
    if query is not None:
        result['query'] = query
    return result


# ---------------------------------------------------------------------------
# CODATA recommended values (NIST Standard Reference Database 121)
# ---------------------------------------------------------------------------

CODATA_SOURCE = {
    'name': 'CODATA Recommended Values of the Fundamental Physical Constants',
    'publisher': 'NIST',
    'url': 'https://physics.nist.gov/cuu/Constants/',
    'editions': ('2018', '2022'),
}
CODATA_EDITIONS = ('2018', '2022')
DEFAULT_EDITION = '2022'

CODATA_ROWS = [{'id': 'alpha_particle_mass', 'symbol': 'm_α', 'name': 'alpha particle mass', 'category': 'atomic', 'unit': 'kg', 'aliases': ['alpha particle'], 'values': {'2018': {'value': '6.6446573357e-27', 'uncertainty': '0.0000000020e-27'}, '2022': {'value': '6.6446573450e-27', 'uncertainty': '0.0000000021e-27'}}}, {'id': 'atomic_mass_constant', 'symbol': 'm_u', 'name': 'atomic mass constant', 'category': 'atomic', 'unit': 'kg', 'aliases': ['atomic mass unit', 'dalton mass'], 'values': {'2018': {'value': '1.66053906660e-27', 'uncertainty': '0.00000000050e-27'}, '2022': {'value': '1.66053906892e-27', 'uncertainty': '0.00000000052e-27'}}}, {'id': 'atomic_mass_energy_mev', 'symbol': 'm_u c²', 'name': 'atomic mass constant energy equivalent in MeV', 'category': 'atomic', 'unit': 'MeV', 'aliases': ['atomic mass unit energy equivalent in MeV'], 'values': {'2018': {'value': '931.49410242', 'uncertainty': '0.00000028'}, '2022': {'value': '931.49410372', 'uncertainty': '0.00000029'}}}, {'id': 'avogadro_constant', 'symbol': 'N_A', 'name': 'Avogadro constant', 'category': 'physico-chemical', 'unit': 'mol^-1', 'aliases': ['Avogadro', 'N_A'], 'values': {'2018': {'value': '6.02214076e23', 'uncertainty': None}, '2022': {'value': '6.02214076e23', 'uncertainty': None}}}, {'id': 'bohr_magneton', 'symbol': 'μ_B', 'name': 'Bohr magneton', 'category': 'atomic', 'unit': 'J T^-1', 'aliases': ['Bohr magneton'], 'values': {'2018': {'value': '9.2740100783e-24', 'uncertainty': '0.0000000028e-24'}, '2022': {'value': '9.2740100657e-24', 'uncertainty': '0.0000000029e-24'}}}, {'id': 'bohr_radius', 'symbol': 'a₀', 'name': 'Bohr radius', 'category': 'atomic', 'unit': 'm', 'aliases': ['Bohr'], 'values': {'2018': {'value': '5.29177210903e-11', 'uncertainty': '0.00000000080e-11'}, '2022': {'value': '5.29177210544e-11', 'uncertainty': '0.00000000082e-11'}}}, {'id': 'boltzmann_constant', 'symbol': 'k_B', 'name': 'Boltzmann constant', 'category': 'physico-chemical', 'unit': 'J K^-1', 'aliases': ['Boltzmann', 'kB'], 'values': {'2018': {'value': '1.380649e-23', 'uncertainty': None}, '2022': {'value': '1.380649e-23', 'uncertainty': None}}}, {'id': 'boltzmann_ev', 'symbol': 'k_B/eV', 'name': 'Boltzmann constant in eV/K', 'category': 'physico-chemical', 'unit': 'eV K^-1', 'aliases': ['Boltzmann constant in eV per K'], 'values': {'2018': {'value': '8.617333262145177433663659334080639201233e-5', 'uncertainty': None}, '2022': {'value': '8.617333262145177433663659334080639201233e-5', 'uncertainty': None}}}, {'id': 'classical_electron_radius', 'symbol': 'r_e', 'name': 'classical electron radius', 'category': 'atomic', 'unit': 'm', 'aliases': ['electron radius'], 'values': {'2018': {'value': '2.8179403262e-15', 'uncertainty': '0.0000000013e-15'}, '2022': {'value': '2.8179403205e-15', 'uncertainty': '0.0000000013e-15'}}}, {'id': 'compton_wavelength', 'symbol': 'λ_C', 'name': 'Compton wavelength', 'category': 'atomic', 'unit': 'm', 'aliases': ['Compton'], 'values': {'2018': {'value': '2.42631023867e-12', 'uncertainty': '0.00000000073e-12'}, '2022': {'value': '2.42631023538e-12', 'uncertainty': '0.00000000076e-12'}}}, {'id': 'conductance_quantum', 'symbol': 'G₀', 'name': 'conductance quantum', 'category': 'electromagnetic', 'unit': 'S', 'aliases': ['conductance quantum'], 'values': {'2018': {'value': '7.748091729863650646680823323308763943587e-5', 'uncertainty': None}, '2022': {'value': '7.748091729863650646680823323308763943587e-5', 'uncertainty': None}}}, {'id': 'coulomb_constant', 'symbol': 'k_e', 'name': 'Coulomb constant', 'category': 'electromagnetic', 'unit': 'N m^2 C^-2', 'aliases': ['Coulomb constant', 'electrostatic constant', 'Coulomb force constant'], 'values': {'2018': {'value': '8.98755179226117215895272495255e+9', 'uncertainty': '1.32'}, '2022': {'value': '8.98755178617079867048120062251e+9', 'uncertainty': '1.42'}}}, {'id': 'cs_hyperfine_frequency', 'symbol': 'Δν_Cs', 'name': 'hyperfine transition frequency of Cs-133', 'category': 'atomic', 'unit': 'Hz', 'aliases': ['caesium frequency', 'cesium frequency'], 'values': {'2018': {'value': '9192631770', 'uncertainty': None}, '2022': {'value': '9192631770', 'uncertainty': None}}}, {'id': 'deuteron_mass', 'symbol': 'm_d', 'name': 'deuteron mass', 'category': 'atomic', 'unit': 'kg', 'aliases': ['deuteron'], 'values': {'2018': {'value': '3.3435837724e-27', 'uncertainty': '0.0000000010e-27'}, '2022': {'value': '3.3435837768e-27', 'uncertainty': '0.0000000010e-27'}}}, {'id': 'electron_charge_mass_ratio', 'symbol': '-e/m_e', 'name': 'electron charge to mass quotient', 'category': 'atomic', 'unit': 'C kg^-1', 'aliases': ['electron charge to mass'], 'values': {'2018': {'value': '-1.75882001076e11', 'uncertainty': '0.00000000053e11'}, '2022': {'value': '-1.75882000838e11', 'uncertainty': '0.00000000055e11'}}}, {'id': 'electron_energy_mev', 'symbol': 'm_e c²', 'name': 'electron mass energy equivalent in MeV', 'category': 'atomic', 'unit': 'MeV', 'aliases': ['electron mass energy equivalent in MeV'], 'values': {'2018': {'value': '0.51099895000', 'uncertainty': '0.00000000015'}, '2022': {'value': '0.51099895069', 'uncertainty': '0.00000000016'}}}, {'id': 'electron_g_factor', 'symbol': 'g_e', 'name': 'electron g factor', 'category': 'atomic', 'unit': '', 'aliases': ['electron g-factor'], 'values': {'2018': {'value': '-2.00231930436256', 'uncertainty': '0.00000000000035'}, '2022': {'value': '-2.00231930436092', 'uncertainty': '0.00000000000036'}}}, {'id': 'electron_magnetic_moment', 'symbol': 'μ_e', 'name': 'electron mag. mom.', 'category': 'atomic', 'unit': 'J T^-1', 'aliases': ['electron magnetic moment'], 'values': {'2018': {'value': '-9.2847647043e-24', 'uncertainty': '0.0000000028e-24'}, '2022': {'value': '-9.2847646917e-24', 'uncertainty': '0.0000000029e-24'}}}, {'id': 'electron_mass', 'symbol': 'm_e', 'name': 'electron mass', 'category': 'atomic', 'unit': 'kg', 'aliases': ['electron'], 'values': {'2018': {'value': '9.1093837015e-31', 'uncertainty': '0.0000000028e-31'}, '2022': {'value': '9.1093837139e-31', 'uncertainty': '0.0000000028e-31'}}}, {'id': 'electron_mass_in_u', 'symbol': None, 'name': 'electron mass in u', 'category': 'atomic', 'unit': 'u', 'aliases': ['electron mass in atomic mass units'], 'values': {'2018': {'value': '5.48579909065e-4', 'uncertainty': '0.00000000016e-4'}, '2022': {'value': '5.485799090441e-4', 'uncertainty': '0.000000000097e-4'}}}, {'id': 'electron_molar_mass', 'symbol': 'M_e', 'name': 'electron molar mass', 'category': 'physico-chemical', 'unit': 'kg mol^-1', 'aliases': ['electron molar mass'], 'values': {'2018': {'value': '5.4857990888e-7', 'uncertainty': '0.0000000017e-7'}, '2022': {'value': '5.4857990962e-7', 'uncertainty': '0.0000000017e-7'}}}, {'id': 'electron_volt', 'symbol': 'eV', 'name': 'electron volt', 'category': 'atomic', 'unit': 'J', 'aliases': ['electronvolt'], 'values': {'2018': {'value': '1.602176634e-19', 'uncertainty': None}, '2022': {'value': '1.602176634e-19', 'uncertainty': None}}}, {'id': 'elementary_charge', 'symbol': 'e', 'name': 'elementary charge', 'category': 'electromagnetic', 'unit': 'C', 'aliases': ['electron charge', 'charge quantum'], 'values': {'2018': {'value': '1.602176634e-19', 'uncertainty': None}, '2022': {'value': '1.602176634e-19', 'uncertainty': None}}}, {'id': 'ev_hertz', 'symbol': None, 'name': 'electron volt-hertz relationship', 'category': 'atomic', 'unit': 'Hz', 'aliases': ['eV to Hz'], 'values': {'2018': {'value': '2.417989242084918162238291425272640676767e+14', 'uncertainty': None}, '2022': {'value': '2.417989242084918162238291425272640676767e+14', 'uncertainty': None}}}, {'id': 'ev_inverse_meter', 'symbol': None, 'name': 'electron volt-inverse meter relationship', 'category': 'atomic', 'unit': 'm^-1', 'aliases': ['eV to inverse meter'], 'values': {'2018': {'value': '8.065543937349211641069007230570959449443e+5', 'uncertainty': None}, '2022': {'value': '8.065543937349211641069007230570959449443e+5', 'uncertainty': None}}}, {'id': 'ev_kelvin', 'symbol': None, 'name': 'electron volt-kelvin relationship', 'category': 'atomic', 'unit': 'K', 'aliases': ['eV to K'], 'values': {'2018': {'value': '1.160451812155008260607873543529166355823e+4', 'uncertainty': None}, '2022': {'value': '1.160451812155008260607873543529166355823e+4', 'uncertainty': None}}}, {'id': 'faraday_constant', 'symbol': 'F', 'name': 'Faraday constant', 'category': 'electromagnetic', 'unit': 'C mol^-1', 'aliases': ['Faraday'], 'values': {'2018': {'value': '96485.3321233100184', 'uncertainty': None}, '2022': {'value': '96485.3321233100184', 'uncertainty': None}}}, {'id': 'fine_structure_constant', 'symbol': 'α', 'name': 'fine-structure constant', 'category': 'atomic', 'unit': '', 'aliases': ['fine structure', 'alpha'], 'values': {'2018': {'value': '7.2973525693e-3', 'uncertainty': '0.0000000011e-3'}, '2022': {'value': '7.2973525643e-3', 'uncertainty': '0.0000000011e-3'}}}, {'id': 'first_radiation_constant', 'symbol': 'c₁', 'name': 'first radiation constant', 'category': 'universal', 'unit': 'W m^2', 'aliases': ['first radiation constant'], 'values': {'2018': {'value': '3.741771852192758011367155555929985138220e-16', 'uncertainty': None}, '2022': {'value': '3.741771852192758011367155555929985138220e-16', 'uncertainty': None}}}, {'id': 'first_radiation_constant_spectral', 'symbol': 'c₁L', 'name': 'first radiation constant for spectral radiance', 'category': 'universal', 'unit': 'W m^2 sr^-1', 'aliases': ['spectral radiance constant'], 'values': {'2018': {'value': '1.191042972397188414079489200000000000000e-16', 'uncertainty': None}, '2022': {'value': '1.191042972397188414079489200000000000000e-16', 'uncertainty': None}}}, {'id': 'gravitational_constant', 'symbol': 'G', 'name': 'Newtonian constant of gravitation', 'category': 'universal', 'unit': 'm^3 kg^-1 s^-2', 'aliases': ['gravitational constant', 'Newtonian constant'], 'values': {'2018': {'value': '6.67430e-11', 'uncertainty': '0.00015e-11'}, '2022': {'value': '6.67430e-11', 'uncertainty': '0.00015e-11'}}}, {'id': 'hartree_energy', 'symbol': 'E_h', 'name': 'Hartree energy', 'category': 'atomic', 'unit': 'J', 'aliases': ['Hartree'], 'values': {'2018': {'value': '4.3597447222071e-18', 'uncertainty': '0.0000000000085e-18'}, '2022': {'value': '4.3597447222060e-18', 'uncertainty': '0.0000000000048e-18'}}}, {'id': 'hartree_energy_ev', 'symbol': None, 'name': 'Hartree energy in eV', 'category': 'atomic', 'unit': 'eV', 'aliases': ['Hartree energy in eV'], 'values': {'2018': {'value': '27.211386245988', 'uncertainty': '0.000000000053'}, '2022': {'value': '27.211386245981', 'uncertainty': '0.000000000030'}}}, {'id': 'inverse_fine_structure_constant', 'symbol': 'α⁻¹', 'name': 'inverse fine-structure constant', 'category': 'atomic', 'unit': '', 'aliases': ['inverse fine structure', '1/alpha'], 'values': {'2018': {'value': '137.035999084', 'uncertainty': '0.000000021'}, '2022': {'value': '137.035999177', 'uncertainty': '0.000000021'}}}, {'id': 'josephson_constant', 'symbol': 'K_J', 'name': 'Josephson constant', 'category': 'electromagnetic', 'unit': 'Hz V^-1', 'aliases': ['Josephson'], 'values': {'2018': {'value': '4.835978484169836324476582850545281353534e+14', 'uncertainty': None}, '2022': {'value': '4.835978484169836324476582850545281353534e+14', 'uncertainty': None}}}, {'id': 'loschmidt_100kpa', 'symbol': None, 'name': 'Loschmidt constant (273.15 K, 100 kPa)', 'category': 'physico-chemical', 'unit': 'm^-3', 'aliases': ['Loschmidt at 100 kPa'], 'values': {'2018': {'value': '2.651645804883734342411204695235497772990e+25', 'uncertainty': None}, '2022': {'value': '2.651645804883734342411204695235497772990e+25', 'uncertainty': None}}}, {'id': 'loschmidt_constant', 'symbol': 'n_0', 'name': 'Loschmidt constant (273.15 K, 101.325 kPa)', 'category': 'physico-chemical', 'unit': 'm^-3', 'aliases': ['Loschmidt'], 'values': {'2018': {'value': '2.686780111798443822448153157447368118482e+25', 'uncertainty': None}, '2022': {'value': '2.686780111798443822448153157447368118482e+25', 'uncertainty': None}}}, {'id': 'luminous_efficacy', 'symbol': 'K_cd', 'name': 'luminous efficacy', 'category': 'photometric', 'unit': 'lm W^-1', 'aliases': ['luminous efficacy of monochromatic radiation'], 'values': {'2018': {'value': '683', 'uncertainty': None}, '2022': {'value': '683', 'uncertainty': None}}}, {'id': 'magnetic_flux_quantum', 'symbol': 'Φ₀', 'name': 'mag. flux quantum', 'category': 'electromagnetic', 'unit': 'Wb', 'aliases': ['flux quantum', 'magnetic flux quantum'], 'values': {'2018': {'value': '2.067833848461929323081115412147497340172e-15', 'uncertainty': None}, '2022': {'value': '2.067833848461929323081115412147497340172e-15', 'uncertainty': None}}}, {'id': 'molar_gas_constant', 'symbol': 'R', 'name': 'molar gas constant', 'category': 'physico-chemical', 'unit': 'J mol^-1 K^-1', 'aliases': ['gas constant', 'universal gas constant'], 'values': {'2018': {'value': '8.31446261815324', 'uncertainty': None}, '2022': {'value': '8.31446261815324', 'uncertainty': None}}}, {'id': 'molar_mass_carbon12', 'symbol': 'M_12C', 'name': 'molar mass of carbon-12', 'category': 'physico-chemical', 'unit': 'kg mol^-1', 'aliases': ['molar mass carbon-12'], 'values': {'2018': {'value': '11.9999999958e-3', 'uncertainty': '0.0000000036e-3'}, '2022': {'value': '12.0000000126e-3', 'uncertainty': '0.0000000037e-3'}}}, {'id': 'molar_mass_constant', 'symbol': 'M_u', 'name': 'molar mass constant', 'category': 'physico-chemical', 'unit': 'kg mol^-1', 'aliases': ['molar mass unit'], 'values': {'2018': {'value': '0.99999999965e-3', 'uncertainty': '0.00000000030e-3'}, '2022': {'value': '1.00000000105e-3', 'uncertainty': '0.00000000031e-3'}}}, {'id': 'molar_planck_constant', 'symbol': 'N_A h', 'name': 'molar Planck constant', 'category': 'physico-chemical', 'unit': 'J Hz^-1 mol^-1', 'aliases': ['molar Planck constant'], 'values': {'2018': {'value': '3.9903127128934314e-10', 'uncertainty': None}, '2022': {'value': '3.9903127128934314e-10', 'uncertainty': None}}}, {'id': 'molar_volume_100kpa', 'symbol': None, 'name': 'molar volume of ideal gas (273.15 K, 100 kPa)', 'category': 'physico-chemical', 'unit': 'm^3 mol^-1', 'aliases': ['molar volume at 100 kPa'], 'values': {'2018': {'value': '2.271095464148557506000000000000000000000e-2', 'uncertainty': None}, '2022': {'value': '2.271095464148557506000000000000000000000e-2', 'uncertainty': None}}}, {'id': 'molar_volume_stp', 'symbol': 'V_m', 'name': 'molar volume of ideal gas (273.15 K, 101.325 kPa)', 'category': 'physico-chemical', 'unit': 'm^3 mol^-1', 'aliases': ['molar volume STP', 'molar volume at STP'], 'values': {'2018': {'value': '2.241396954501413773501110288675055514434e-2', 'uncertainty': None}, '2022': {'value': '2.241396954501413773501110288675055514434e-2', 'uncertainty': None}}}, {'id': 'muon_mass', 'symbol': 'm_μ', 'name': 'muon mass', 'category': 'atomic', 'unit': 'kg', 'aliases': ['muon'], 'values': {'2018': {'value': '1.883531627e-28', 'uncertainty': '0.000000042e-28'}, '2022': {'value': '1.883531627e-28', 'uncertainty': '0.000000042e-28'}}}, {'id': 'neutron_energy_mev', 'symbol': 'm_n c²', 'name': 'neutron mass energy equivalent in MeV', 'category': 'atomic', 'unit': 'MeV', 'aliases': ['neutron mass energy equivalent in MeV'], 'values': {'2018': {'value': '939.56542052', 'uncertainty': '0.00000054'}, '2022': {'value': '939.56542194', 'uncertainty': '0.00000048'}}}, {'id': 'neutron_magnetic_moment', 'symbol': 'μ_n', 'name': 'neutron mag. mom.', 'category': 'atomic', 'unit': 'J T^-1', 'aliases': ['neutron magnetic moment'], 'values': {'2018': {'value': '-9.6623651e-27', 'uncertainty': '0.0000023e-27'}, '2022': {'value': '-9.6623653e-27', 'uncertainty': '0.0000023e-27'}}}, {'id': 'neutron_mass', 'symbol': 'm_n', 'name': 'neutron mass', 'category': 'atomic', 'unit': 'kg', 'aliases': ['neutron'], 'values': {'2018': {'value': '1.67492749804e-27', 'uncertainty': '0.00000000095e-27'}, '2022': {'value': '1.67492750056e-27', 'uncertainty': '0.00000000085e-27'}}}, {'id': 'neutron_mass_in_u', 'symbol': None, 'name': 'neutron mass in u', 'category': 'atomic', 'unit': 'u', 'aliases': ['neutron mass in atomic mass units'], 'values': {'2018': {'value': '1.00866491595', 'uncertainty': '0.00000000049'}, '2022': {'value': '1.00866491606', 'uncertainty': '0.00000000040'}}}, {'id': 'neutron_molar_mass', 'symbol': 'M_n', 'name': 'neutron molar mass', 'category': 'physico-chemical', 'unit': 'kg mol^-1', 'aliases': ['neutron molar mass'], 'values': {'2018': {'value': '1.00866491560e-3', 'uncertainty': '0.00000000057e-3'}, '2022': {'value': '1.00866491712e-3', 'uncertainty': '0.00000000051e-3'}}}, {'id': 'nuclear_magneton', 'symbol': 'μ_N', 'name': 'nuclear magneton', 'category': 'atomic', 'unit': 'J T^-1', 'aliases': ['nuclear magneton'], 'values': {'2018': {'value': '5.0507837461e-27', 'uncertainty': '0.0000000015e-27'}, '2022': {'value': '5.0507837393e-27', 'uncertainty': '0.0000000016e-27'}}}, {'id': 'planck_constant', 'symbol': 'h', 'name': 'Planck constant', 'category': 'universal', 'unit': 'J Hz^-1', 'aliases': ['Planck'], 'values': {'2018': {'value': '6.62607015e-34', 'uncertainty': None}, '2022': {'value': '6.62607015e-34', 'uncertainty': None}}}, {'id': 'planck_length', 'symbol': 'l_P', 'name': 'Planck length', 'category': 'universal', 'unit': 'm', 'aliases': ['Planck length'], 'values': {'2018': {'value': '1.616255e-35', 'uncertainty': '0.000018e-35'}, '2022': {'value': '1.616255e-35', 'uncertainty': '0.000018e-35'}}}, {'id': 'planck_mass', 'symbol': 'm_P', 'name': 'Planck mass', 'category': 'universal', 'unit': 'kg', 'aliases': ['Planck mass'], 'values': {'2018': {'value': '2.176434e-8', 'uncertainty': '0.000024e-8'}, '2022': {'value': '2.176434e-8', 'uncertainty': '0.000024e-8'}}}, {'id': 'planck_temperature', 'symbol': 'T_P', 'name': 'Planck temperature', 'category': 'universal', 'unit': 'K', 'aliases': ['Planck temperature'], 'values': {'2018': {'value': '1.416784e32', 'uncertainty': '0.000016e32'}, '2022': {'value': '1.416784e32', 'uncertainty': '0.000016e32'}}}, {'id': 'planck_time', 'symbol': 't_P', 'name': 'Planck time', 'category': 'universal', 'unit': 's', 'aliases': ['Planck time'], 'values': {'2018': {'value': '5.391247e-44', 'uncertainty': '0.000060e-44'}, '2022': {'value': '5.391247e-44', 'uncertainty': '0.000060e-44'}}}, {'id': 'proton_electron_mass_ratio', 'symbol': 'm_p/m_e', 'name': 'proton-electron mass ratio', 'category': 'atomic', 'unit': '', 'aliases': ['proton electron mass ratio'], 'values': {'2018': {'value': '1836.15267343', 'uncertainty': '0.00000011'}, '2022': {'value': '1836.152673426', 'uncertainty': '0.000000032'}}}, {'id': 'proton_energy_mev', 'symbol': 'm_p c²', 'name': 'proton mass energy equivalent in MeV', 'category': 'atomic', 'unit': 'MeV', 'aliases': ['proton mass energy equivalent in MeV'], 'values': {'2018': {'value': '938.27208816', 'uncertainty': '0.00000029'}, '2022': {'value': '938.27208943', 'uncertainty': '0.00000029'}}}, {'id': 'proton_g_factor', 'symbol': 'g_p', 'name': 'proton g factor', 'category': 'atomic', 'unit': '', 'aliases': ['proton g-factor'], 'values': {'2018': {'value': '5.5856946893', 'uncertainty': '0.0000000016'}, '2022': {'value': '5.5856946893', 'uncertainty': '0.0000000016'}}}, {'id': 'proton_magnetic_moment', 'symbol': 'μ_p', 'name': 'proton mag. mom.', 'category': 'atomic', 'unit': 'J T^-1', 'aliases': ['proton magnetic moment'], 'values': {'2018': {'value': '1.41060679736e-26', 'uncertainty': '0.00000000060e-26'}, '2022': {'value': '1.41060679545e-26', 'uncertainty': '0.00000000060e-26'}}}, {'id': 'proton_mass', 'symbol': 'm_p', 'name': 'proton mass', 'category': 'atomic', 'unit': 'kg', 'aliases': ['proton'], 'values': {'2018': {'value': '1.67262192369e-27', 'uncertainty': '0.00000000051e-27'}, '2022': {'value': '1.67262192595e-27', 'uncertainty': '0.00000000052e-27'}}}, {'id': 'proton_mass_in_u', 'symbol': None, 'name': 'proton mass in u', 'category': 'atomic', 'unit': 'u', 'aliases': ['proton mass in atomic mass units'], 'values': {'2018': {'value': '1.007276466621', 'uncertainty': '0.000000000053'}, '2022': {'value': '1.0072764665789', 'uncertainty': '0.0000000000083'}}}, {'id': 'proton_molar_mass', 'symbol': 'M_p', 'name': 'proton molar mass', 'category': 'physico-chemical', 'unit': 'kg mol^-1', 'aliases': ['proton molar mass'], 'values': {'2018': {'value': '1.00727646627e-3', 'uncertainty': '0.00000000031e-3'}, '2022': {'value': '1.00727646764e-3', 'uncertainty': '0.00000000031e-3'}}}, {'id': 'reduced_planck_constant', 'symbol': 'ħ', 'name': 'reduced Planck constant', 'category': 'universal', 'unit': 'J s', 'aliases': ['h-bar', 'hbar', 'Dirac constant'], 'values': {'2018': {'value': '1.054571817646156391262428003302280744723e-34', 'uncertainty': None}, '2022': {'value': '1.054571817646156391262428003302280744723e-34', 'uncertainty': None}}}, {'id': 'rydberg_constant', 'symbol': 'R∞', 'name': 'Rydberg constant', 'category': 'atomic', 'unit': 'm^-1', 'aliases': ['Rydberg'], 'values': {'2018': {'value': '10973731.568160', 'uncertainty': '0.000021'}, '2022': {'value': '10973731.568157', 'uncertainty': '0.000012'}}}, {'id': 'rydberg_energy_ev', 'symbol': 'R∞ hc', 'name': 'Rydberg constant times hc in eV', 'category': 'atomic', 'unit': 'eV', 'aliases': ['Rydberg energy in eV'], 'values': {'2018': {'value': '13.605693122994', 'uncertainty': '0.000000000026'}, '2022': {'value': '13.605693122990', 'uncertainty': '0.000000000015'}}}, {'id': 'rydberg_energy_j', 'symbol': 'R∞ hc (J)', 'name': 'Rydberg constant times hc in J', 'category': 'atomic', 'unit': 'J', 'aliases': ['Rydberg energy in joules'], 'values': {'2018': {'value': '2.1798723611035e-18', 'uncertainty': '0.0000000000042e-18'}, '2022': {'value': '2.1798723611030e-18', 'uncertainty': '0.0000000000024e-18'}}}, {'id': 'second_radiation_constant', 'symbol': 'c₂', 'name': 'second radiation constant', 'category': 'universal', 'unit': 'm K', 'aliases': ['second radiation constant'], 'values': {'2018': {'value': '1.438776877503933802146671601543911595199e-2', 'uncertainty': None}, '2022': {'value': '1.438776877503933802146671601543911595199e-2', 'uncertainty': None}}}, {'id': 'speed_of_light', 'symbol': 'c', 'name': 'speed of light in vacuum', 'category': 'universal', 'unit': 'm s^-1', 'aliases': ['speed of light', 'lightspeed', 'light speed'], 'values': {'2018': {'value': '299792458', 'uncertainty': None}, '2022': {'value': '299792458', 'uncertainty': None}}}, {'id': 'standard_atmosphere', 'symbol': 'atm', 'name': 'standard atmosphere', 'category': 'adopted', 'unit': 'Pa', 'aliases': ['atmosphere'], 'values': {'2018': {'value': '101325', 'uncertainty': None}, '2022': {'value': '101325', 'uncertainty': None}}}, {'id': 'standard_gravity', 'symbol': 'g_n', 'name': 'standard acceleration of gravity', 'category': 'adopted', 'unit': 'm s^-2', 'aliases': ['standard gravity', 'gravity'], 'values': {'2018': {'value': '9.80665', 'uncertainty': None}, '2022': {'value': '9.80665', 'uncertainty': None}}}, {'id': 'standard_state_pressure', 'symbol': 'p°', 'name': 'standard-state pressure', 'category': 'adopted', 'unit': 'Pa', 'aliases': ['standard pressure'], 'values': {'2018': {'value': '100000', 'uncertainty': None}, '2022': {'value': '100000', 'uncertainty': None}}}, {'id': 'stefan_boltzmann_constant', 'symbol': 'σ', 'name': 'Stefan-Boltzmann constant', 'category': 'universal', 'unit': 'W m^-2 K^-4', 'aliases': ['Stefan Boltzmann'], 'values': {'2018': {'value': '5.670374419184429453970996731889230875840e-8', 'uncertainty': None}, '2022': {'value': '5.670374419184429453970996731889230875840e-8', 'uncertainty': None}}}, {'id': 'vacuum_impedance', 'symbol': 'Z₀', 'name': 'characteristic impedance of vacuum', 'category': 'electromagnetic', 'unit': 'ohm', 'aliases': ['impedance of vacuum', 'Z0'], 'values': {'2018': {'value': '376.730313668', 'uncertainty': '0.000000057'}, '2022': {'value': '376.730313412', 'uncertainty': '0.000000059'}}}, {'id': 'vacuum_permeability', 'symbol': 'μ₀', 'name': 'vacuum mag. permeability', 'category': 'electromagnetic', 'unit': 'N A^-2', 'aliases': ['magnetic constant', 'mu0', 'mu_0'], 'values': {'2018': {'value': '1.25663706212e-6', 'uncertainty': '0.00000000019e-6'}, '2022': {'value': '1.25663706127e-6', 'uncertainty': '0.00000000020e-6'}}}, {'id': 'vacuum_permittivity', 'symbol': 'ε₀', 'name': 'vacuum electric permittivity', 'category': 'electromagnetic', 'unit': 'F m^-1', 'aliases': ['electric constant', 'epsilon0', 'epsilon_0'], 'values': {'2018': {'value': '8.8541878128e-12', 'uncertainty': '0.0000000013e-12'}, '2022': {'value': '8.8541878188e-12', 'uncertainty': '0.0000000014e-12'}}}, {'id': 'von_klitzing_constant', 'symbol': 'R_K', 'name': 'von Klitzing constant', 'category': 'electromagnetic', 'unit': 'ohm', 'aliases': ['von Klitzing'], 'values': {'2018': {'value': '2.581280745930450666004551670608744304246e+4', 'uncertainty': None}, '2022': {'value': '2.581280745930450666004551670608744304246e+4', 'uncertainty': None}}}, {'id': 'wien_constant', 'symbol': 'b', 'name': 'Wien wavelength displacement law constant', 'category': 'universal', 'unit': 'm K', 'aliases': ['Wien constant', 'Wien displacement'], 'values': {'2018': {'value': '2.897771955185172661478605448092884726802e-3', 'uncertainty': None}, '2022': {'value': '2.897771955185172661478605448092884726802e-3', 'uncertainty': None}}}, {'id': 'zero_celsius', 'symbol': 'T_0', 'name': 'zero of the Celsius scale', 'category': 'adopted', 'unit': 'K', 'aliases': ['zero Celsius', 'ice point', 'melting point of ice'], 'values': {'2018': {'value': '273.15', 'uncertainty': None}, '2022': {'value': '273.15', 'uncertainty': None}}}]



# ---------------------------------------------------------------------------
# Physical constants API
# ---------------------------------------------------------------------------

_GREEK_AND_SCRIPT = {
    'α': 'alpha', 'β': 'beta', 'γ': 'gamma', 'δ': 'delta', 'ε': 'epsilon', 'ζ': 'zeta',
    'η': 'eta', 'θ': 'theta', 'ι': 'iota', 'κ': 'kappa', 'λ': 'lambda', 'μ': 'mu',
    'ν': 'nu', 'ξ': 'xi', 'ο': 'omicron', 'π': 'pi', 'ρ': 'rho', 'σ': 'sigma',
    'τ': 'tau', 'υ': 'upsilon', 'φ': 'phi', 'χ': 'chi', 'ψ': 'psi', 'ω': 'omega',
    'Α': 'alpha', 'Β': 'beta', 'Γ': 'gamma', 'Δ': 'delta', 'Ε': 'epsilon', 'Ζ': 'zeta',
    'Η': 'eta', 'Θ': 'theta', 'Ι': 'iota', 'Κ': 'kappa', 'Λ': 'lambda', 'Μ': 'mu',
    'Ν': 'nu', 'Ξ': 'xi', 'Ο': 'omicron', 'Π': 'pi', 'Ρ': 'rho', 'Σ': 'sigma',
    'Τ': 'tau', 'Υ': 'upsilon', 'Φ': 'phi', 'Χ': 'chi', 'Ψ': 'psi', 'Ω': 'omega',
    '₀': '0', '₁': '1', '₂': '2', '₃': '3', '₄': '4', '₅': '5', '₆': '6',
    '₇': '7', '₈': '8', '₉': '9', 'ₑ': 'e', 'ₙ': 'n', 'ₚ': 'p', 'ₘ': 'm',
    '⁰': '0', '¹': '1', '²': '2', '³': '3', '⁴': '4', '⁵': '5', '⁶': '6',
    '⁷': '7', '⁸': '8', '⁹': '9', '⁻': '-', '⁺': '+', '∞': 'infinity',
    'ħ': 'hbar', 'ℏ': 'hbar', '°': 'degree', '·': ' ', '×': ' ', '−': '-',
}


def _loose_key(text: Any) -> str:
    out = ''.join(_GREEK_AND_SCRIPT.get(ch, ch) for ch in str(text))
    return re.sub(r'\s+', ' ', out).strip().lower()


def _compact_key(text: Any) -> str:
    return re.sub(r'[\s_\-*^/()]+', '', _loose_key(text))


def _normalize_edition(edition: Any) -> str:
    if isinstance(edition, dict):
        edition = edition.get('edition', DEFAULT_EDITION)
    text = str(edition if edition is not None else DEFAULT_EDITION)
    if text not in CODATA_EDITIONS:
        raise UnitError(f'Unknown CODATA edition "{edition}"; available editions: {", ".join(CODATA_EDITIONS)}',
                        'CODATA_EDITION')
    return text


_ROWS_BY_ID: Dict[str, Dict[str, Any]] = {}
_BY_ID: Dict[str, str] = {}
_BY_SYMBOL: Dict[str, set] = {}
_BY_NAME: Dict[str, set] = {}
_BY_LOOSE: Dict[str, set] = {}


def _add_index(index: Dict[str, set], key: Optional[str], const_id: str) -> None:
    if not key:
        return
    index.setdefault(key, set()).add(const_id)


for _row in CODATA_ROWS:
    _ROWS_BY_ID[_row['id']] = _row
    _BY_ID[_row['id'].lower()] = _row['id']
    if _row.get('symbol'):
        _add_index(_BY_SYMBOL, _row['symbol'], _row['id'])
    _add_index(_BY_NAME, _row['name'].lower(), _row['id'])
    _add_index(_BY_NAME, _row['id'].lower(), _row['id'])
    for _alias in _row.get('aliases', []):
        _add_index(_BY_NAME, _alias.lower(), _row['id'])
    if _row.get('symbol'):
        _add_index(_BY_LOOSE, _compact_key(_row['symbol']), _row['id'])
    _add_index(_BY_LOOSE, _compact_key(_row['name']), _row['id'])
    _add_index(_BY_LOOSE, _compact_key(_row['id']), _row['id'])
    for _alias in _row.get('aliases', []):
        _add_index(_BY_LOOSE, _compact_key(_alias), _row['id'])


def _resolve_constant_id(query: Any) -> str:
    if query is None:
        raise UnitError('A constant name or symbol is required', 'CONSTANT_LOOKUP')
    text = str(query).strip()
    if not text:
        raise UnitError('A constant name or symbol is required', 'CONSTANT_LOOKUP')
    low = text.lower()
    if low in _BY_ID:
        return _BY_ID[low]
    exact_symbols = _BY_SYMBOL.get(text)
    if exact_symbols:
        if len(exact_symbols) == 1:
            return next(iter(exact_symbols))
        raise UnitError(f'Ambiguous constant symbol "{query}": {", ".join(sorted(exact_symbols))}', 'CONSTANT_AMBIGUOUS')
    by_name = _BY_NAME.get(low)
    if by_name:
        if len(by_name) == 1:
            return next(iter(by_name))
        raise UnitError(f'Ambiguous constant name "{query}": {", ".join(sorted(by_name))}', 'CONSTANT_AMBIGUOUS')
    lower_symbols = set()
    for symbol, ids in _BY_SYMBOL.items():
        if symbol.lower() == low:
            lower_symbols.update(ids)
    if len(lower_symbols) == 1:
        return next(iter(lower_symbols))
    if len(lower_symbols) > 1:
        raise UnitError(f'Ambiguous constant symbol "{query}": {", ".join(sorted(lower_symbols))}', 'CONSTANT_AMBIGUOUS')
    loose = _BY_LOOSE.get(_compact_key(text))
    if loose:
        if len(loose) == 1:
            return next(iter(loose))
        raise UnitError(f'Ambiguous constant name "{query}": {", ".join(sorted(loose))}', 'CONSTANT_AMBIGUOUS')
    raise UnitError(f'Unknown physical constant: "{query}"', 'UNKNOWN_CONSTANT', {'query': text})


def _build_constant_result(row: Dict[str, Any], edition: str) -> Dict[str, Any]:
    entry = row['values'].get(edition)
    if entry is None:
        raise UnitError(f'Constant "{row["id"]}" has no value for edition {edition}', 'CODATA_EDITION')
    value = to_fraction(entry['value'])
    unc_raw = entry.get('uncertainty')
    uncertainty = None if unc_raw is None else to_fraction(unc_raw)
    unit_object = parse_unit(row['unit'])
    q = Quantity(value, unit_object)
    q.approximate = uncertainty is not None and uncertainty != 0
    return {
        'id': row['id'],
        'symbol': row.get('symbol'),
        'name': row['name'],
        'category': row['category'],
        'aliases': tuple(row.get('aliases', [])),
        'edition': edition,
        'unit': row['unit'],
        'unit_object': unit_object,
        'value': value,
        'value_string': entry['value'],
        'value_number': float(value),
        'uncertainty': uncertainty,
        'uncertainty_string': unc_raw,
        'exact': uncertainty is None,
        'relative_uncertainty': 0.0 if uncertainty is None else float(abs(uncertainty / value)),
        'quantity': q,
        'source': f'CODATA {edition}',
    }


def get_constant(query: Any, edition: Any = DEFAULT_EDITION) -> Dict[str, Any]:
    """Look up a physical constant by id, symbol, name or alias."""
    ed = _normalize_edition(edition)
    const_id = _resolve_constant_id(query)
    return _build_constant_result(_ROWS_BY_ID[const_id], ed)


def has_constant(query: Any) -> bool:
    try:
        _resolve_constant_id(query)
        return True
    except UnitError:
        return False


def constant_quantity(query: Any, edition: Any = DEFAULT_EDITION) -> Quantity:
    return get_constant(query, edition)['quantity']


def constant_value(query: Any, edition: Any = DEFAULT_EDITION) -> float:
    return get_constant(query, edition)['value_number']


def list_constants(edition: Any = DEFAULT_EDITION, category: Optional[str] = None) -> List[Dict[str, Any]]:
    ed = _normalize_edition(edition)
    return [_build_constant_result(row, ed) for row in CODATA_ROWS
            if category is None or row['category'] == category]


def constants_by_category(category: str, edition: Any = DEFAULT_EDITION) -> List[Dict[str, Any]]:
    return list_constants(edition, category=category)


def search_constants(query: str, edition: Any = DEFAULT_EDITION) -> List[Dict[str, Any]]:
    ed = _normalize_edition(edition)
    needle = _loose_key(query)
    if not needle:
        return list_constants(ed)
    needle_compact = _compact_key(query)
    matches = []
    for row in CODATA_ROWS:
        haystacks = [row['id'], row['name'], row.get('symbol') or ''] + list(row.get('aliases', []))
        if any(needle in _loose_key(text) or needle_compact in _compact_key(text) for text in haystacks):
            matches.append(_build_constant_result(row, ed))
    return matches


def format_constant(query: Any, edition: Any = DEFAULT_EDITION, sigfigs: int = 12,
                    uncertainty: bool = False, format: str = 'auto',
                    rounding: str = 'half-up', notation: str = 'e') -> str:
    result = get_constant(query, edition)
    value_text = format_number(result['value'], sigfigs=sigfigs, format=format,
                               rounding=rounding, notation=notation)
    if uncertainty and result['uncertainty'] is not None:
        unc_text = format_number(result['uncertainty'], sigfigs=min(sigfigs, 4),
                                 format=format, notation=notation, rounding='half-up')
        text = f'{value_text} ± {unc_text}'
    else:
        text = value_text
    return f'{text} {result["unit"]}' if result['unit'] else text



# ---------------------------------------------------------------------------
# Dimensional consistency checking for equations
# ---------------------------------------------------------------------------

_CHECK_SUPERSCRIPT_DIGITS = str.maketrans('⁰¹²³⁴⁵⁶⁷⁸⁹', '0123456789')
_CHECK_GREEK_COMMANDS = {
    'alpha': 'α', 'beta': 'β', 'gamma': 'γ', 'delta': 'δ', 'epsilon': 'ε', 'varepsilon': 'ε',
    'zeta': 'ζ', 'eta': 'η', 'theta': 'θ', 'vartheta': 'ϑ', 'iota': 'ι', 'kappa': 'κ',
    'lambda': 'λ', 'mu': 'μ', 'nu': 'ν', 'xi': 'ξ', 'pi': 'π', 'rho': 'ρ', 'sigma': 'σ',
    'tau': 'τ', 'upsilon': 'υ', 'phi': 'φ', 'varphi': 'φ', 'chi': 'χ', 'psi': 'ψ', 'omega': 'ω',
    'Gamma': 'Γ', 'Delta': 'Δ', 'Theta': 'Θ', 'Lambda': 'Λ', 'Xi': 'Ξ', 'Pi': 'Π',
    'Sigma': 'Σ', 'Phi': 'Φ', 'Psi': 'Ψ', 'Omega': 'Ω',
}
_CHECK_FUNCTIONS = {
    'sqrt', 'abs', 'sin', 'cos', 'tan', 'cot', 'sec', 'csc', 'arcsin', 'arccos', 'arctan',
    'sinh', 'cosh', 'tanh', 'ln', 'log', 'exp',
}


def _check_brace_group(text: str, index: int) -> Tuple[str, int]:
    while index < len(text) and text[index].isspace():
        index += 1
    if index >= len(text) or text[index] != '{':
        raise UnitError(f'Expected "{{" at position {index} in "{text}"', 'CHECK_SYNTAX')
    depth = 0
    start = index + 1
    i = index
    while i < len(text):
        if text[i] == '{':
            depth += 1
        elif text[i] == '}':
            depth -= 1
            if depth == 0:
                return text[start:i], i + 1
        i += 1
    raise UnitError(f'Unbalanced braces in "{text}"', 'CHECK_SYNTAX')


def _check_superscripts(text: str) -> str:
    out: List[str] = []
    i = 0
    while i < len(text):
        ch = text[i]
        if ch in '⁰¹²³⁴⁵⁶⁷⁸⁹⁻⁺':
            run: List[str] = []
            while i < len(text) and text[i] in '⁰¹²³⁴⁵⁶⁷⁸⁹⁻⁺':
                run.append(text[i])
                i += 1
            mapped = ''.join(run).translate(_CHECK_SUPERSCRIPT_DIGITS).replace('⁻', '-').replace('⁺', '+')
            out.append('^' + mapped)
        else:
            out.append(ch)
            i += 1
    return ''.join(out)


def _normalize_check_text(text: str, units_out: List[Dict[str, str]]) -> str:
    s = str(text or '').strip()
    if s.startswith('$$') and s.endswith('$$') and len(s) >= 4:
        s = s[2:-2]
    elif s.startswith('$') and s.endswith('$') and len(s) >= 2:
        s = s[1:-1]
    s = s.replace('\\[', ' ').replace('\\]', ' ').replace('\\(', ' ').replace('\\)', ' ')
    s = s.replace('−', '-').replace('–', '-').replace('—', '-')
    s = s.replace('×', '*').replace('·', '*').replace('⋅', '*').replace('∙', '*').replace('÷', '/')
    s = s.replace('**', '^')
    s = _check_superscripts(s)
    s = s.replace('½', '((1)/(2))').replace('¼', '((1)/(4))').replace('¾', '((3)/(4))')
    s = s.replace('\\,', ' ').replace('\\;', ' ').replace('\\:', ' ').replace('\\!', ' ')
    s = s.replace('\\quad', ' ').replace('\\qquad', ' ').replace('\\ ', ' ')
    s = re.sub(r'\\(?:left|right|big|Big|bigg|Bigg|bigl|bigr|Bigl|Bigr)\b', '', s)
    s = re.sub(r'\^\s*\{?\s*\\circ\s*\}?', '°', s)
    s = s.replace('\\circ', '°').replace('\\degree', '°')
    s = re.sub(r'\\cdot\b|\\times\b', '*', s)
    s = re.sub(r'\\div\b', '/', s)
    s = re.sub(r'\\leq\b|\\le\b', '<=', s)
    s = re.sub(r'\\geq\b|\\ge\b', '>=', s)
    s = re.sub(r'\\neq\b|\\ne\b', '!=', s)
    s = re.sub(r'\\approx\b', '≈', s)
    s = re.sub(r'\\equiv\b', '≡', s)
    s = re.sub(r'\\%', '%', s)
    s = re.sub(r'(?<=\d),(?=\d{3}\b)', '', s)
    # Numeric fractions such as 3/2 m are coefficients of the following unit,
    # not division by a unit-bearing denominator.
    for _ in range(3):
        s = re.sub(r'(?<![\d.])(\d+(?:\.\d+)?)\s*/\s*(\d+(?:\.\d+)?)(?![\d.])',
                   r'((\1)/(\2))', s)

    # Expand \frac, \sqrt and explicit unit markup in one pass so nested
    # commands and stored unit placeholders stay aligned.
    out: List[str] = []
    i = 0
    while i < len(s):
        if s.startswith('\\frac', i) and (i + 5 == len(s) or not s[i + 5].isalpha()):
            num, j = _check_brace_group(s, i + 5)
            den, k = _check_brace_group(s, j)
            out.append('((' + _normalize_check_text(num, units_out) + ')/(' +
                       _normalize_check_text(den, units_out) + '))')
            i = k
            continue
        if s.startswith('\\sqrt', i) and (i + 5 == len(s) or not s[i + 5].isalpha()):
            j = i + 5
            while j < len(s) and s[j].isspace():
                j += 1
            index_text: Optional[str] = None
            if j < len(s) and s[j] == '[':
                end = s.find(']', j)
                if end == -1:
                    raise UnitError(f'Unbalanced root index in "{s}"', 'CHECK_SYNTAX')
                index_text = s[j + 1:end]
                j = end + 1
            body, k = _check_brace_group(s, j)
            body_tex = _normalize_check_text(body, units_out)
            if index_text is None:
                out.append(f'sqrt({body_tex})')
            else:
                out.append(f'(({body_tex})^(1/({_normalize_check_text(index_text, units_out)})))')
            i = k
            continue
        matched_markup = False
        for command in ('mathrm', 'text', 'operatorname'):
            if s.startswith('\\' + command, i) and (i + len(command) + 1 == len(s) or not s[i + len(command) + 1].isalpha()):
                content, j = _check_brace_group(s, i + len(command) + 1)
                inner = re.sub(r'\\([A-Za-z]+)',
                               lambda m: _CHECK_GREEK_COMMANDS.get(m.group(1), m.group(1)),
                               content.strip())
                inner = re.sub(r'([µμ])\s+(?=[A-Za-z])', r'\1', inner)
                inner = re.sub(r'°\s+([CFR])', r'°\1', inner).replace('Δ °', 'Δ°')
                # A lone \mathrm{d} is the differential, not the day unit.
                nxt = s[j:j + 2].lstrip()
                if inner.lower() == 'd' and nxt[:1].isalpha():
                    out.append(' d ')
                else:
                    units_out.append({'markup': inner})
                    out.append(f'\x00U{len(units_out) - 1}\x00')
                i = j
                matched_markup = True
                break
        if matched_markup:
            continue
        out.append(s[i])
        i += 1
    s = ''.join(out)

    def command_repl(match: re.Match) -> str:
        name = match.group(1)
        if name in _CHECK_GREEK_COMMANDS:
            return _CHECK_GREEK_COMMANDS[name]
        return name

    s = re.sub(r'\\([A-Za-z]+)', command_repl, s)
    s = re.sub(r'\s+', ' ', s).strip()
    return s


def _check_ident_start(ch: str) -> bool:
    return ch.isalpha() or ch in "%‰°′″µμΩÅΔ_'"


def _check_ident_continue(ch: str) -> bool:
    return ch.isalnum() or ch in '_°′″'


def _check_tokenize(text: str) -> List[Dict[str, Any]]:
    tokens: List[Dict[str, Any]] = []
    i = 0
    while i < len(text):
        ch = text[i]
        if ch.isspace():
            i += 1
            continue
        if ch == '\x00':
            m = re.match(r'\x00U(\d+)\x00', text[i:])
            if not m:
                raise UnitError(f'Invalid unit marker in "{text}"', 'CHECK_SYNTAX')
            tokens.append({'type': 'unit', 'value': int(m.group(1)), 'text': m.group(0),
                           'start': i, 'end': i + len(m.group(0))})
            i += len(m.group(0))
            continue
        if ch.isdigit() or (ch == '.' and i + 1 < len(text) and text[i + 1].isdigit()):
            m = re.match(r'(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?', text[i:])
            if not m:
                raise UnitError(f'Invalid number in "{text}"', 'CHECK_SYNTAX')
            tokens.append({'type': 'num', 'value': m.group(0), 'text': m.group(0),
                           'start': i, 'end': i + len(m.group(0))})
            i += len(m.group(0))
            continue
        if ch in '+-*/^(),':
            tokens.append({'type': 'op', 'value': ch, 'text': ch, 'start': i, 'end': i + 1})
            i += 1
            continue
        two = text[i:i + 2]
        if two in ('<=', '>=', '!=', '=='):
            tokens.append({'type': 'rel', 'value': '=' if two == '==' else two, 'text': two,
                           'start': i, 'end': i + 2})
            i += 2
            continue
        if ch in '=<>≈≡':
            tokens.append({'type': 'rel', 'value': ch, 'text': ch, 'start': i, 'end': i + 1})
            i += 1
            continue
        if _check_ident_start(ch):
            j = i + 1
            while j < len(text) and _check_ident_continue(text[j]):
                j += 1
            tokens.append({'type': 'ident', 'value': text[i:j], 'text': text[i:j], 'start': i, 'end': j})
            i = j
            continue
        raise UnitError(f'Unexpected character "{ch}" in "{text}"', 'CHECK_SYNTAX')
    return tokens


def _dims_plain(dims: Optional[Dict[str, Fraction]]) -> Optional[Dict[str, Any]]:
    if dims is None:
        return None
    return {k: (int(v.numerator) if v.denominator == 1 else f'{v.numerator}/{v.denominator}')
            for k, v in dims.items() if v != 0}


def _dims_text(dims: Optional[Dict[str, Fraction]]) -> str:
    if dims is None:
        return 'unknown'
    return dimension_label(_dims_plain(dims) or {})


class _CheckValue:
    __slots__ = ('q', 'dims')

    def __init__(self, q: Optional[Quantity] = None, dims: Optional[Dict[str, Fraction]] = None):
        self.q = q
        self.dims = _dims_to_map(q.unit.dims) if q is not None else dims

    @property
    def label(self) -> str:
        return _dims_text(self.dims)


class _CheckParser:
    def __init__(self, tokens: List[Dict[str, Any]], units_markup: List[Dict[str, str]],
                 used_units: List[str], source: str):
        self.tokens = tokens
        self.pos = 0
        self.units_markup = units_markup
        self.used_units = used_units
        self.source = source
        self.unknown_names: List[str] = []

    def peek(self, offset: int = 0) -> Optional[Dict[str, Any]]:
        idx = self.pos + offset
        return self.tokens[idx] if 0 <= idx < len(self.tokens) else None

    def take(self) -> Dict[str, Any]:
        tok = self.peek()
        if tok is None:
            raise UnitError(f'Unexpected end of expression in "{self.source}"', 'CHECK_SYNTAX')
        self.pos += 1
        return tok

    def parse(self) -> _CheckValue:
        value = self.parse_expr()
        if self.pos != len(self.tokens):
            tok = self.peek()
            raise UnitError(f'Unexpected "{tok["text"]}" in "{self.source}"', 'CHECK_SYNTAX')
        return value

    def parse_expr(self) -> _CheckValue:
        value = self.parse_term()
        while True:
            tok = self.peek()
            if tok is None or tok['type'] != 'op' or tok['value'] not in ('+', '-'):
                break
            self.take()
            rhs = self.parse_term()
            value = self.combine_add(value, rhs, tok['value'] == '-')
        return value

    def parse_term(self) -> _CheckValue:
        value = self.parse_unary()
        while True:
            tok = self.peek()
            if tok is None:
                break
            if tok['type'] == 'op' and tok['value'] in ('*', '/'):
                self.take()
                rhs = self.parse_unary()
                value = self.combine_mul(value, rhs, tok['value'] == '/')
                continue
            if self.starts_primary(tok):
                # Implicit multiplication, including the unit after a
                # parenthesised or fractional numeric factor.
                if (tok['type'] == 'ident' and lookup_unit(tok['value']) is not None
                        and value.dims is not None and not value.dims):
                    self.take()
                    unit = lookup_unit(tok['value'])
                    assert unit is not None
                    self.note_unit(unit)
                    rhs = _CheckValue(Quantity(1, unit))
                else:
                    rhs = self.parse_unary()
                value = self.combine_mul(value, rhs, False)
                continue
            break
        return value

    def parse_unary(self) -> _CheckValue:
        tok = self.peek()
        if tok is not None and tok['type'] == 'op' and tok['value'] in ('+', '-'):
            self.take()
            value = self.parse_unary()
            if tok['value'] == '-' and value.q is not None:
                return _CheckValue(value.q.neg())
            return value
        return self.parse_power()

    def parse_power(self) -> _CheckValue:
        base = self.parse_primary()
        tok = self.peek()
        if tok is not None and tok['type'] == 'op' and tok['value'] == '^':
            self.take()
            exp = self.parse_unary()
            return self.combine_power(base, exp)
        return base

    def starts_primary(self, tok: Dict[str, Any]) -> bool:
        if tok['type'] in ('num', 'ident', 'unit'):
            return True
        return tok['type'] == 'op' and tok['value'] == '('

    def note_unit(self, unit: Unit) -> None:
        text = format_unit(unit)
        if text and text not in self.used_units:
            self.used_units.append(text)

    def _unit_candidate(self, start: int) -> Optional[Tuple[Unit, int]]:
        limit = min(len(self.tokens), start + 14)
        for end in range(limit, start, -1):
            chunk = self.tokens[start:end]
            allowed = True
            parts: List[str] = []
            for tok in chunk:
                if tok['type'] == 'rel':
                    allowed = False
                    break
                if tok['type'] == 'unit':
                    parts.append(self.units_markup[tok['value']]['markup'])
                elif tok['type'] in ('ident', 'op', 'num'):
                    parts.append(str(tok['value']))
                else:
                    allowed = False
                    break
            if not allowed:
                continue
            candidate = ' '.join(parts).strip()
            candidate = re.sub(r'([µμ])\s+(?=[A-Za-z])', r'\1', candidate)
            candidate = re.sub(r'°\s+([CFR])', r'°\1', candidate).replace('Δ °', 'Δ°')
            if not candidate:
                continue
            try:
                unit = parse_unit(candidate)
            except UnitError:
                continue
            if format_unit(unit) == '' and not any(lookup_unit(p) is not None for p in parts if p):
                # A dimensionless candidate without unit symbols is just a
                # number or variable, not a unit to attach.
                continue
            return unit, end
        return None

    def parse_primary(self) -> _CheckValue:
        tok = self.take()
        if tok['type'] == 'num':
            value = to_fraction(tok['value'])
            attached = self._unit_candidate(self.pos)
            if attached is not None:
                unit, end = attached
                self.pos = end
                self.note_unit(unit)
                return _CheckValue(Quantity(value, unit))
            return _CheckValue(Quantity(value, DIMENSIONLESS))
        if tok['type'] == 'unit':
            inner = self.units_markup[tok['value']]['markup']
            unit = parse_unit(inner)
            self.note_unit(unit)
            return _CheckValue(Quantity(1, unit))
        if tok['type'] == 'ident':
            name = tok['value']
            lower = name.lower()
            nxt = self.peek()
            if lower in _CHECK_FUNCTIONS and nxt is not None and (
                    (nxt['type'] == 'op' and nxt['value'] == '(') or self.starts_primary(nxt)):
                if nxt['type'] == 'op' and nxt['value'] == '(':
                    self.take()
                    arg = self.parse_expr()
                    close = self.take()
                    if close['type'] != 'op' or close['value'] != ')':
                        raise UnitError(f'Expected ")" in "{self.source}"', 'CHECK_SYNTAX')
                else:
                    arg = self.parse_unary()
                return self.apply_function(lower, arg)
            self.unknown_names.append(name)
            return _CheckValue(None, None)
        if tok['type'] == 'op' and tok['value'] == '(':
            value = self.parse_expr()
            close = self.take()
            if close['type'] != 'op' or close['value'] != ')':
                raise UnitError(f'Expected ")" in "{self.source}"', 'CHECK_SYNTAX')
            return value
        raise UnitError(f'Unexpected "{tok["text"]}" in "{self.source}"', 'CHECK_SYNTAX')

    def apply_function(self, name: str, arg: _CheckValue) -> _CheckValue:
        if name == 'abs':
            if arg.q is not None:
                return _CheckValue(arg.q.abs())
            return _CheckValue(None, arg.dims)
        if name == 'sqrt':
            if arg.q is not None:
                return _CheckValue(arg.q.sqrt())
            if arg.dims is not None:
                return _CheckValue(None, _dims_scale(arg.dims, Fraction(1, 2)))
            return _CheckValue(None, None)
        if arg.dims is not None and arg.dims:
            raise UnitError(
                f'{name}() needs a dimensionless argument, got {arg.label}',
                'NON_DIMENSIONLESS_ARGUMENT',
            )
        return _CheckValue(None, {})

    def combine_add(self, a: _CheckValue, b: _CheckValue, subtract: bool) -> _CheckValue:
        if a.q is not None and b.q is not None:
            q = a.q.sub(b.q) if subtract else a.q.add(b.q)
            return _CheckValue(q)
        if a.dims is not None and b.dims is not None and not dims_equal(_dims_plain(a.dims) or {},
                                                                        _dims_plain(b.dims) or {}):
            verb = 'subtract' if subtract else 'add'
            raise UnitError(
                f'Cannot {verb} a {a.label} term and a {b.label} term: incompatible dimensions',
                'INCOMPATIBLE_DIMENSIONS',
                {'left': _dims_plain(a.dims), 'right': _dims_plain(b.dims)},
            )
        dims = a.dims if a.dims is not None else b.dims
        return _CheckValue(None, dims)

    def combine_mul(self, a: _CheckValue, b: _CheckValue, divide: bool) -> _CheckValue:
        if a.q is not None and b.q is not None:
            q = a.q.div(b.q) if divide else a.q.mul(b.q)
            return _CheckValue(q)
        if a.dims is None or b.dims is None:
            return _CheckValue(None, None)
        dims = _dims_add(a.dims, b.dims, -1 if divide else 1)
        return _CheckValue(None, dims)

    def combine_power(self, base: _CheckValue, exp: _CheckValue) -> _CheckValue:
        if exp.dims is not None and exp.dims:
            raise UnitError(f'Exponent must be dimensionless, got {exp.label}', 'DIMENSION')
        exp_fraction: Optional[Fraction] = None
        if exp.q is not None:
            exp_fraction = exp.q.to_base().value
        if exp_fraction is not None and exp_fraction == 0:
            return _CheckValue(Quantity(1, DIMENSIONLESS))
        if exp_fraction is None:
            return _CheckValue(None, None)
        if base.q is not None:
            return _CheckValue(base.q.pow(exp_fraction))
        if base.dims is not None:
            return _CheckValue(None, _dims_scale(base.dims, exp_fraction))
        return _CheckValue(None, None)


def _check_value_equal(left: Quantity, right: Quantity, operator: str) -> Optional[bool]:
    try:
        lv = left.to_base().value
        rv = right.to_base().value
    except UnitError:
        return None
    if operator in ('≈',):
        lf, rf = float(lv), float(rv)
        scale = max(1.0, abs(lf), abs(rf))
        return abs(lf - rf) <= 1e-9 * scale
    if operator in ('=', '≡'):
        return lv == rv
    if operator == '<':
        return lv < rv
    if operator == '>':
        return lv > rv
    if operator == '<=':
        return lv <= rv
    if operator == '>=':
        return lv >= rv
    return None


def check_units(equation: Any) -> Dict[str, Any]:
    """Check dimensional consistency of quantities inside an equation.

    Quantities are written with numbers followed by units (``5 m + 30 cm``),
    unit markup (``\\mathrm{kg}`` / ``\\text{m/s}``) or LaTeX fractions of
    quantities.  Unknown symbols are treated as unconstrained dimensions so
    purely symbolic equations are reported as having no units to check.
    """
    original = str(equation if equation is not None else '').strip()
    if not original:
        raise UnitError('Empty equation', 'QUANTITY_SYNTAX')
    units_markup: List[Dict[str, str]] = []
    normalized = _normalize_check_text(original, units_markup)
    tokens = _check_tokenize(normalized)
    if not tokens:
        raise UnitError('Empty equation', 'QUANTITY_SYNTAX')

    # Split at top-level relation tokens.
    operands: List[List[Dict[str, Any]]] = [[]]
    operators: List[str] = []
    for tok in tokens:
        if tok['type'] == 'rel':
            if not operands[-1]:
                raise UnitError(f'Missing left side before "{tok["text"]}"', 'CHECK_SYNTAX')
            operators.append(tok['value'])
            operands.append([])
        else:
            operands[-1].append(tok)
    if not operands[-1]:
        raise UnitError(f'Missing right side after "{operators[-1] if operators else "="}"', 'CHECK_SYNTAX')

    used_units: List[str] = []
    diagnostics: List[Dict[str, Any]] = []
    warnings: List[str] = []
    evaluated: List[Optional[_CheckValue]] = []
    side_texts: List[str] = []
    for operand_tokens in operands:
        first_tok = operand_tokens[0]
        last_tok = operand_tokens[-1]
        side = normalized[first_tok['start']:last_tok['end']].strip()
        side = re.sub(r'\x00U(\d+)\x00',
                      lambda m: units_markup[int(m.group(1))]['markup'], side)
        side_texts.append(side)
        parser = _CheckParser(operand_tokens, units_markup, used_units, original)
        try:
            evaluated.append(parser.parse())
        except UnitError as exc:
            if exc.code == 'CHECK_SYNTAX':
                raise
            diagnostics.append({
                'code': exc.code,
                'severity': 'error',
                'message': str(exc),
                'side': len(evaluated),
                'side_text': side_texts[-1],
                'expression': original,
            })
            evaluated.append(None)

    has_units = bool(used_units) or bool(units_markup)
    relations: List[Dict[str, Any]] = []
    steps: List[Dict[str, str]] = []
    consistent = True
    value_results: List[Optional[bool]] = []

    if operators:
        for idx, op in enumerate(operators):
            left = evaluated[idx] if idx < len(evaluated) else None
            right = evaluated[idx + 1] if idx + 1 < len(evaluated) else None
            left_label = left.label if left is not None else 'invalid'
            right_label = right.label if right is not None else 'invalid'
            relation_ok = True
            value_ok: Optional[bool] = None
            message = ''
            if left is None or right is None:
                relation_ok = False
                message = 'One side could not be evaluated because of a unit error.'
            elif left.dims is not None and right.dims is not None and not dims_equal(
                    _dims_plain(left.dims) or {}, _dims_plain(right.dims) or {}):
                relation_ok = False
                message = (f'Left side is {left_label}, right side is {right_label}: '
                           'the dimensions do not match.')
                diagnostics.append({
                    'code': 'INCOMPATIBLE_DIMENSIONS',
                    'severity': 'error',
                    'message': message,
                    'side': 'relation',
                    'relation': idx,
                    'expected': _dims_plain(left.dims),
                    'got': _dims_plain(right.dims),
                })
            elif left.dims is None or right.dims is None:
                unknown_side = 'left' if left.dims is None else 'right'
                warnings.append(f'The {unknown_side} side has no units to determine its dimension.')
                message = f'Dimensions are compatible; the {unknown_side} side is symbolic.'
            else:
                message = f'Both sides are {left_label}.'
            if relation_ok and left is not None and right is not None and left.q is not None and right.q is not None:
                value_ok = _check_value_equal(left.q, right.q, op)
                if value_ok is False:
                    relation_ok = True
                    message += ' The values are not equal.'
                elif value_ok is True:
                    message += ' The values are equal.'
            if not relation_ok:
                consistent = False
            value_results.append(value_ok)
            relations.append({
                'index': idx,
                'operator': op,
                'left': side_texts[idx] if idx < len(side_texts) else original,
                'left_dimension': _dims_plain(left.dims) if left is not None else None,
                'left_label': left_label,
                'right': side_texts[idx + 1] if idx + 1 < len(side_texts) else original,
                'right_dimension': _dims_plain(right.dims) if right is not None else None,
                'right_label': right_label,
                'consistent': relation_ok,
                'value_ok': value_ok,
                'message': message,
            })
            steps.append({'rule': 'Compare dimensions', 'detail': message})
    else:
        value = evaluated[0] if evaluated else None
        if value is None:
            consistent = False
            message = diagnostics[0]['message'] if diagnostics else 'The expression could not be evaluated.'
        elif value.dims is None:
            message = 'The expression is symbolic and has no units to check.'
            warnings.append(message)
        else:
            label = value.label
            message = f'The expression has dimension {label}.' if label != 'dimensionless' else 'The expression is dimensionless.'
        steps.append({'rule': 'Evaluate dimensions', 'detail': message})

    if not has_units:
        verdict = 'no_units'
        if consistent:
            message = 'No units to check: the expression is symbolic or dimensionless.'
            warnings.append(message)
    elif not consistent:
        verdict = 'inconsistent'
        message = diagnostics[0]['message'] if diagnostics else 'The dimensions are not consistent.'
    elif any(v is False for v in value_results):
        verdict = 'value_mismatch'
        message = 'The dimensions are consistent, but at least one numerical value does not match.'
    elif any(v is True for v in value_results) and all(v is not None for v in value_results):
        verdict = 'true'
        message = 'The equation is dimensionally consistent and the numerical values match.'
    else:
        verdict = 'consistent'
        message = 'The equation is dimensionally consistent.'

    verified: Optional[bool]
    if not operators:
        verified = None
    elif any(v is False for v in value_results):
        verified = False
    elif value_results and all(v is True for v in value_results):
        verified = True
    else:
        verified = None

    return {
        'ok': True,
        'equation': original,
        'has_units': has_units,
        'consistent': consistent,
        'verified': verified,
        'is_true': verified,
        'verdict': verdict,
        'summary': message,
        'explanation': message,
        'units': used_units,
        'relations': relations,
        'diagnostics': diagnostics,
        'warnings': warnings,
        'steps': steps,
    }


def check_units_tool(args: Dict[str, Any]) -> Dict[str, Any]:
    """Tool wrapper accepting ``equation``/``latex``/``expression``/``text``."""
    text = ''
    for key in ('equation', 'latex', 'expression', 'input', 'text', 'query'):
        value = (args or {}).get(key)
        if isinstance(value, str) and value.strip():
            text = value.strip()
            break
    if not text:
        raise UnitError("Missing required 'equation'", 'QUANTITY_SYNTAX')
    result = check_units(text)
    result['tool'] = 'check_units'
    return result


PHYSICAL_CONSTANTS = {row['id']: row for row in CODATA_ROWS}

__all__ = [
    'UnitError', 'Rational', 'Fraction', 'Unit', 'Quantity', 'DIMS_NAMES', 'UNITS', 'PREFIXES',
    'CODATA_SOURCE', 'CODATA_EDITIONS', 'DEFAULT_EDITION', 'CODATA_ROWS', 'PHYSICAL_CONSTANTS',
    'to_fraction', 'format_number', 'format_rational', 'normalize_dims', 'dims_key', 'dims_equal',
    'dimension_label', 'parse_unit', 'format_unit', 'lookup_unit', 'list_units',
    'parse_quantity', 'quantity', 'format_quantity', 'convert', 'convert_value', 'convert_exact',
    'parse_query', 'convert_units_tool', 'rational_power', 'check_units', 'check_units_tool',
    'get_constant', 'has_constant', 'constant_quantity', 'constant_value',
    'list_constants', 'constants_by_category', 'search_constants', 'format_constant',
]
