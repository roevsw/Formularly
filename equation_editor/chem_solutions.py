"""Formularly chemistry — solutions, concentrations and dilution.

Pure standard-library Python module mirroring solutions.js. Arithmetic uses
exact rational numbers (fractions.Fraction), so decimal inputs are never
disturbed by binary floating-point artefacts; rounding happens only when a
value is formatted for display.

Every public calculation returns a plain JSON-ready dict:

    {"ok": True, "kind": ..., "value": ..., "exact": ..., "unit": ...,
     "formatted": ..., ..., "steps": [...]}

or, for input that cannot be calculated,

    {"ok": False, "error": {"code": ..., "message": ...}}

Atomic weights are the CIAAW Abridged Standard Atomic Weights 2024, loaded
from the canonical data/atomic_weights.json table through
``equation_editor.atomic_weights`` (see THIRD_PARTY_NOTICES.md). Constants are
listed in data/constants.json.
"""

from __future__ import annotations

import functools
import math
import re
from fractions import Fraction
from typing import Any, Dict, List, Optional, Tuple

from .atomic_weights import ELEMENTS as ELEMENT_ROWS

ELEMENT_BY_SYMBOL = {e['symbol']: e for e in ELEMENT_ROWS}
ELEMENTS = ELEMENT_ROWS
ELEMENT_SYMBOLS = [e['symbol'] for e in ELEMENT_ROWS]
ATOMIC_WEIGHTS = {e['symbol']: float(e['weight']) for e in ELEMENT_ROWS}

CONSTANTS = {
    'R_SI': '8.31446261815324',
    'R_L_atm': '0.082057366080960',
    'N_A': '6.02214076e23',
    'Kb_water': '0.512',
    'Kf_water': '1.86',
    'density_water_25C': '0.997',
}


# ---------------------------------------------------------------------------
# Exact rational arithmetic and result envelope
# ---------------------------------------------------------------------------

class SolutionError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def _fail(code: str, message: str):
    raise SolutionError(code, message)


def _api(fn):
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except SolutionError as exc:
            return {'ok': False, 'error': {'code': exc.code, 'message': exc.message}}
    return wrapper


_SNAKE_CAMEL = {
    'volume_l': 'volumeL', 'volume_ml': 'volumeML', 'mass_g': 'massG',
    'molar_mass': 'molarMass', 'solvent_mass_kg': 'solventMassKg',
    'solvent_mass_g': 'solventMassG', 'solvent_mass': 'solventMass',
    'solute_mass_g': 'soluteMassG', 'solute_mass': 'soluteMass',
    'solution_mass_g': 'solutionMassG', 'solution_mass': 'solutionMass',
    'solute_volume_ml': 'soluteVolumeML', 'solute_volume': 'soluteVolume',
    'solution_volume_ml': 'solutionVolumeML', 'solution_volume': 'solutionVolume',
    'moles_a': 'molesA', 'moles_b': 'molesB', 'name_a': 'nameA', 'name_b': 'nameB',
    'mass_percent': 'massPercent', 'mass_fraction': 'massFraction',
    'density_g_per_ml': 'densityGPerML', 'solute_density_g_per_ml': 'soluteDensityGPerML',
    'solute_density': 'soluteDensity', 'c_unit': 'cUnit', 'v_unit': 'vUnit',
    'volume_unit': 'volumeUnit', 'target_volume_unit': 'targetVolumeUnit',
    'target_molarity': 'targetMolarity', 'target_concentration': 'targetConcentration',
    'target_volume_l': 'targetVolumeL', 'target_volume_ml': 'targetVolumeML',
    'target_volume': 'targetVolume', 'stock_molarity': 'stockMolarity',
    'stock_concentration': 'stockConcentration', 'stock_percent': 'stockPercent',
    'stock_mass_percent': 'stockMassPercent', 'stock_density_g_per_ml': 'stockDensityGPerML',
    'stock_density': 'stockDensity', 'stock_volume_unit': 'stockVolumeUnit',
    'solvent_boiling_point_c': 'solventBoilingPointC',
    'solvent_freezing_point_c': 'solventFreezingPointC', 'temperature_k': 'temperatureK',
    'stock_volume_ml': 'stockVolumeML', 'solvent_volume_ml': 'solventVolumeML',
    'final_volume_ml': 'finalVolumeML',
}


def _camel_key(k: Any) -> Any:
    if not isinstance(k, str):
        return k
    if k in _SNAKE_CAMEL:
        return _SNAKE_CAMEL[k]
    if '_' in k:
        parts = k.split('_')
        return parts[0] + ''.join(part[:1].upper() + part[1:] for part in parts[1:])
    return k


def _normalize_keys(value: Any) -> Any:
    if isinstance(value, dict):
        return {_camel_key(k): _normalize_keys(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_normalize_keys(v) for v in value]
    return value


def _merge(data: Any, kwargs: Dict[str, Any]) -> Dict[str, Any]:
    if data is None:
        out: Dict[str, Any] = {}
    elif isinstance(data, dict):
        out = _normalize_keys(dict(data))
    else:
        _fail('INVALID_INPUT', 'Input must be an object')
    out.update(_normalize_keys(dict(kwargs)))
    return out


def _parse_decimal_string(s: str, label: str) -> Fraction:
    m = re.fullmatch(r'([+-]?)(\d*)(?:\.(\d*))?(?:[eE]([+-]?\d+))?', s)
    if not m or (not m.group(2) and not m.group(3)):
        _fail('INVALID_INPUT', f"{label} is not a valid number: '{s}'")
    sign = -1 if m.group(1) == '-' else 1
    int_part = m.group(2) or '0'
    frac_part = m.group(3) or ''
    num = int(int_part + frac_part)
    den = 10 ** len(frac_part)
    exp = int(m.group(4)) if m.group(4) else 0
    if exp > 0:
        num *= 10 ** exp
    elif exp < 0:
        den *= 10 ** (-exp)
    return Fraction(sign * num, den)


def _q_from(value: Any, label: str = 'value') -> Fraction:
    if isinstance(value, Fraction):
        return value
    if isinstance(value, bool):
        _fail('INVALID_INPUT', f'{label} must be a number')
    if isinstance(value, int):
        return Fraction(value, 1)
    if isinstance(value, float):
        if not math.isfinite(value):
            _fail('INVALID_INPUT', f'{label} must be a finite number')
        return _parse_decimal_string(str(value), label)
    if isinstance(value, str):
        s = value.strip().replace('\u2212', '-')
        if not s:
            _fail('INVALID_INPUT', f'{label} is required')
        return _parse_decimal_string(s, label)
    _fail('INVALID_INPUT', f'{label} must be a number')


def _non_neg_q(value: Any, label: str) -> Fraction:
    q = _q_from(value, label)
    if q < 0:
        _fail('INVALID_INPUT', f'{label} must be non-negative')
    return q


def _positive_q(value: Any, label: str) -> Fraction:
    q = _q_from(value, label)
    if q <= 0:
        _fail('INVALID_INPUT', f'{label} must be greater than zero')
    return q


def _is_missing(v: Any) -> bool:
    return v is None or (isinstance(v, str) and v.strip() == '')


def _pick_field(obj: Dict[str, Any], keys: List[str], label: str) -> Any:
    for k in keys:
        if k in obj and not _is_missing(obj[k]):
            return obj[k]
    _fail('INVALID_INPUT', f'{label} is required')


# ---------------------------------------------------------------------------
# Number formatting
# ---------------------------------------------------------------------------

def _cmp_pow10(a: Fraction, e: int) -> int:
    n, d = a.numerator, a.denominator
    if e >= 0:
        lhs, rhs = n, d * 10 ** e
    else:
        lhs, rhs = n * 10 ** (-e), d
    return -1 if lhs < rhs else (1 if lhs > rhs else 0)


def _floor_log10(a: Fraction) -> int:
    e = len(str(a.numerator)) - len(str(a.denominator))
    while _cmp_pow10(a, e) < 0:
        e -= 1
    while _cmp_pow10(a, e + 1) >= 0:
        e += 1
    return e


def _validate_sig_figs(sig: int) -> int:
    if not isinstance(sig, int) or isinstance(sig, bool) or sig < 1 or sig > 15:
        _fail('INVALID_INPUT', 'sigFigs must be an integer between 1 and 15')
    return sig


def _round_sig(a: Fraction, sig: int) -> Tuple[str, int, bool]:
    _validate_sig_figs(sig)
    if a == 0:
        return '0', 0, False
    neg = a < 0
    x = -a if neg else a
    e = _floor_log10(x)
    scale = sig - 1 - e
    num, den = x.numerator, x.denominator
    if scale >= 0:
        num *= 10 ** scale
    else:
        den *= 10 ** (-scale)
    m = (2 * num + den) // (2 * den)
    if m >= 10 ** sig:
        m //= 10
        e += 1
    digits = str(m)
    if len(digits) < sig:
        digits = digits.zfill(sig)
    return digits, e, neg


_SUPERSCRIPT = {
    '0': '⁰', '1': '¹', '2': '²', '3': '³', '4': '⁴',
    '5': '⁵', '6': '⁶', '7': '⁷', '8': '⁸', '9': '⁹', '-': '⁻', '+': '',
}


def _superscript(n: int) -> str:
    return ''.join(_SUPERSCRIPT.get(c, c) for c in str(n))


def _fixed_from_digits(digits: str, exp: int, trim: bool) -> str:
    if exp >= 0:
        if len(digits) <= exp + 1:
            int_part = digits + '0' * (exp + 1 - len(digits))
            frac_part = ''
        else:
            int_part = digits[:exp + 1]
            frac_part = digits[exp + 1:]
    else:
        int_part = '0'
        frac_part = '0' * (-exp - 1) + digits
    if trim:
        frac_part = frac_part.rstrip('0')
    return f'{int_part}.{frac_part}' if frac_part else int_part


def _format_q(q: Fraction, sig: int = 5, scientific: Any = 'auto', trim: bool = True) -> str:
    if isinstance(sig, bool) or not isinstance(sig, int):
        _fail('INVALID_INPUT', 'sigFigs must be an integer between 1 and 15')
    _validate_sig_figs(sig)
    if q == 0:
        return '0'
    digits, exp, neg = _round_sig(q, sig)
    # Trailing zeros are only dropped when the rounded value equals the exact
    # value; a rounded result keeps its significant zeros (for example 12.00%).
    abs_q = -q if neg else q
    dec_shift = sig - 1 - exp
    if dec_shift >= 0:
        rounded_abs = Fraction(int(digits), 10 ** dec_shift)
    else:
        rounded_abs = Fraction(int(digits) * 10 ** (-dec_shift), 1)
    trim_now = trim and rounded_abs == abs_q
    use_sci = scientific is True or (scientific == 'auto' and (exp < -4 or exp >= 7))
    if use_sci:
        mant = digits[0]
        rest = digits[1:]
        if trim_now:
            rest = rest.rstrip('0')
        if rest:
            mant += '.' + rest
        body = f'{mant}×10{_superscript(exp)}'
    else:
        body = _fixed_from_digits(digits, exp, trim_now)
    return '-' + body if neg else body


def _fmt(q: Fraction, sig: int = 5, scientific: Any = 'auto', trim: bool = True) -> str:
    return _format_q(q, sig=sig, scientific=scientific, trim=trim)


@_api
def format_number(value: Any, sig_figs: int = 5) -> str:
    """Format a number (or numeric string) with significant figures."""
    return _format_q(_q_from(value, 'value'), sig=sig_figs)


def _exact_decimal(q: Fraction) -> Optional[str]:
    if q == 0:
        return '0'
    n, d = q.numerator, q.denominator
    c2 = 0
    c5 = 0
    while d % 2 == 0:
        d //= 2
        c2 += 1
    while d % 5 == 0:
        d //= 5
        c5 += 1
    if d != 1:
        return None
    k = max(c2, c5)
    scaled = n * (10 ** k) // q.denominator
    neg = scaled < 0
    digits = str(-scaled if neg else scaled)
    if k == 0:
        out = digits
    else:
        digits = digits.zfill(k + 1)
        int_part = digits[:len(digits) - k]
        frac = digits[len(digits) - k:].rstrip('0')
        out = f'{int_part}.{frac}' if frac else int_part
    return '-' + out if neg and out != '0' else out


def _num(q: Fraction) -> Any:
    if q.denominator == 1:
        return int(q.numerator)
    return float(q)


def _with_unit(text: str, unit: Optional[str]) -> str:
    if not unit:
        return text
    if unit == '%':
        return text + '%'
    return text + ' ' + unit


def _scalar_result(kind: str, q: Fraction, unit: str, sig_figs: int = 5,
                   fields: Optional[Dict[str, Any]] = None,
                   steps: Optional[List[str]] = None) -> Dict[str, Any]:
    res: Dict[str, Any] = {
        'ok': True,
        'kind': kind,
        'value': _num(q),
        'exact': _exact_decimal(q),
        'unit': unit,
        'formatted': _with_unit(_format_q(q, sig=sig_figs), unit),
    }
    if fields:
        res.update(fields)
    res['steps'] = list(steps or [])
    return res


# ---------------------------------------------------------------------------
# Formula parser
# ---------------------------------------------------------------------------

_SUBSCRIPT_DIGITS = {
    '₀': '0', '₁': '1', '₂': '2', '₃': '3', '₄': '4',
    '₅': '5', '₆': '6', '₇': '7', '₈': '8', '₉': '9',
}
_SUPERSCRIPT_ASCII = {
    '⁰': '0', '¹': '1', '²': '2', '³': '3', '⁴': '4',
    '⁵': '5', '⁶': '6', '⁷': '7', '⁸': '8', '⁹': '9', '⁺': '+', '⁻': '-',
}


def _extract_charge(s: str) -> Tuple[str, int]:
    core = s
    m = re.search(r'\^\{?(\d*)([+-])\}?$', core)
    if m:
        mag = int(m.group(1)) if m.group(1) else 1
        return core[:m.start()], (1 if m.group(2) == '+' else -1) * mag
    m = re.search(r'([+-]+)$', core)
    if not m:
        return core, 0
    signs = m.group(1)
    if '+' in signs and '-' in signs:
        _fail('INVALID_INPUT', f"Invalid charge in formula '{s}'")
    sign = 1 if signs[0] == '+' else -1
    sign_count = len(signs)
    core = core[:m.start()]
    dm = re.match(r'^(.*?)(\d+)$', core)
    if dm:
        base, digits = dm.group(1), dm.group(2)
        if sign_count > 1:
            return core, sign * sign_count
        if re.fullmatch(r'[A-Z][a-z]?', base):
            return base, sign * int(digits)
        if len(digits) >= 2:
            return base + digits[:-1], sign * int(digits[-1])
        return core, sign
    return core, sign * sign_count


def _parse_core_atoms(s: str, context: str) -> Dict[str, int]:
    atoms: Dict[str, int] = {}
    i = 0
    n = len(s)
    while i < n:
        ch = s[i]
        if ch in '([{':
            close = {'(': ')', '[': ']', '{': '}'}[ch]
            depth = 0
            j = i
            while j < n:
                if s[j] == ch:
                    depth += 1
                elif s[j] == close:
                    depth -= 1
                    if depth == 0:
                        break
                j += 1
            if j >= n:
                _fail('INVALID_INPUT', f"Unbalanced '{ch}' in formula '{context}'")
            inner = s[i + 1:j]
            if not inner:
                _fail('INVALID_INPUT', f"Empty group in formula '{context}'")
            k = j + 1
            d_start = k
            while k < n and s[k].isdigit():
                k += 1
            mult = int(s[d_start:k]) if k > d_start else 1
            if mult <= 0:
                _fail('INVALID_INPUT', f"Subscript must be positive in formula '{context}'")
            inner_atoms = _parse_core_atoms(inner, context)
            for sym, count in inner_atoms.items():
                atoms[sym] = atoms.get(sym, 0) + count * mult
            i = k
            continue
        if 'A' <= ch <= 'Z':
            sym = ch
            if i + 1 < n and 'a' <= s[i + 1] <= 'z':
                sym += s[i + 1]
            if sym not in ELEMENT_BY_SYMBOL and len(sym) == 2 and sym[0] in ELEMENT_BY_SYMBOL:
                sym = sym[0]
            if sym not in ELEMENT_BY_SYMBOL:
                _fail('UNKNOWN_ELEMENT', f"Unknown element '{sym}' in formula '{context}'")
            i += len(sym)
            j = i
            while j < n and s[j].isdigit():
                j += 1
            count = int(s[i:j]) if j > i else 1
            if count <= 0:
                _fail('INVALID_INPUT', f"Subscript must be positive in formula '{context}'")
            atoms[sym] = atoms.get(sym, 0) + count
            i = j
            continue
        _fail('INVALID_INPUT', f"Unexpected character '{ch}' in formula '{context}'")
    return atoms


def _parse_formula_internal(inp: Any) -> Dict[str, Any]:
    raw = str(inp if inp is not None else '').strip()
    if not raw:
        _fail('INVALID_INPUT', 'Formula is required')
    s = re.sub(r'^\\ce\s*\{([\s\S]*)\}$', r'\1', raw)
    s = ''.join(_SUBSCRIPT_DIGITS.get(ch, ch) for ch in s)
    s = re.sub(r'[−–]', '-', s)
    s = re.sub(r'([⁰¹²³⁴⁵⁶⁷⁸⁹]+[⁺⁻]|[⁺⁻])$',
               lambda m: '^' + ''.join(_SUPERSCRIPT_ASCII[c] for c in m.group(0)), s)
    s = re.sub(r'\s+', '', s)
    state = None
    while True:
        sm = re.search(r'\((aq|s|l|g|cr|am)\)$', s)
        if not sm:
            break
        if state is None:
            state = sm.group(1)
        s = s[:sm.start()]
    if not s:
        _fail('INVALID_INPUT', 'Formula is required')
    parts: List[str] = []
    depth = 0
    cur = ''
    for ch in s:
        if ch in '([{':
            depth += 1
        elif ch in ')]}':
            depth = max(0, depth - 1)
        if depth == 0 and ch in '·⋅•.*':
            parts.append(cur)
            cur = ''
        else:
            cur += ch
    parts.append(cur)
    if any(p == '' for p in parts):
        _fail('INVALID_INPUT', f"Invalid hydrate notation in formula '{raw}'")
    atoms: Dict[str, int] = {}
    charge = 0
    coefficient = 1
    for idx, part in enumerate(parts):
        mult = 1
        mm = re.match(r'^(\d+)(.+)$', part)
        if mm:
            mult = int(mm.group(1))
            if mult <= 0:
                _fail('INVALID_INPUT', f"Multiplier must be positive in formula '{raw}'")
            part = mm.group(2)
            if idx == 0 and len(parts) == 1:
                coefficient = mult
        core, c = _extract_charge(part)
        if not core:
            _fail('INVALID_INPUT', f"Missing formula before charge in '{raw}'")
        comp_atoms = _parse_core_atoms(core, raw)
        for sym, count in comp_atoms.items():
            atoms[sym] = atoms.get(sym, 0) + count * mult
        charge += c * mult
    if not atoms:
        _fail('INVALID_INPUT', f"No elements found in formula '{raw}'")
    return {'formula': raw, 'atoms': atoms, 'charge': charge, 'state': state, 'coefficient': coefficient}


@_api
def parse_formula(formula: Any) -> Dict[str, Any]:
    """Parse a chemical formula into element counts and net charge."""
    p = _parse_formula_internal(formula)
    return {
        'ok': True,
        'kind': 'formula',
        'formula': p['formula'],
        'atoms': p['atoms'],
        'charge': p['charge'],
        'state': p['state'],
        'coefficient': p['coefficient'],
    }


def _molar_mass_q_from_parsed(parsed: Dict[str, Any]) -> Fraction:
    total = Fraction(0)
    for sym, count in parsed['atoms'].items():
        el = ELEMENT_BY_SYMBOL[sym]
        total += _q_from(el['weight'], f'atomic weight of {sym}') * count
    return total


def _option_sig(options: Any, default: int) -> int:
    if not options:
        return default
    if 'sigFigs' in options and options['sigFigs'] is not None:
        return options['sigFigs']
    if 'sig_figs' in options and options['sig_figs'] is not None:
        return options['sig_figs']
    return default


@_api
def molar_mass(formula: Any, options: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Molar mass of a formula in g/mol."""
    sig = _option_sig(options, 5)
    p = _parse_formula_internal(formula)
    total = _molar_mass_q_from_parsed(p)
    terms = []
    for sym, count in p['atoms'].items():
        w = ELEMENT_BY_SYMBOL[sym]['weight']
        terms.append(w if count == 1 else f'{count} × {w}')
    steps = [
        f"M({p['formula']}) = {' + '.join(terms)} g/mol",
        f"M({p['formula']}) = {_format_q(total, sig=sig)} g/mol",
    ]
    return _scalar_result('molar-mass', total, 'g/mol', sig_figs=sig, fields={
        'formula': p['formula'],
        'atoms': p['atoms'],
        'charge': p['charge'],
    }, steps=steps)


@_api
def percent_composition(formula: Any, options: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Percent composition by mass for a formula."""
    sig = _option_sig(options, 4)
    _validate_sig_figs(sig)
    p = _parse_formula_internal(formula)
    total = _molar_mass_q_from_parsed(p)
    composition = []
    formatted_lines = []
    steps = [f"M({p['formula']}) = {_format_q(total, sig=5)} g/mol"]
    for sym, count in p['atoms'].items():
        el = ELEMENT_BY_SYMBOL[sym]
        w = _q_from(el['weight'], f'atomic weight of {sym}')
        mass = w * count
        fraction = mass / total
        pct = fraction * 100
        pct_str = _format_q(pct, sig=sig)
        composition.append({
            'element': sym,
            'count': count,
            'massGPerMol': _num(mass),
            'massGPerMolFormatted': _with_unit(_format_q(mass, sig=5), 'g/mol'),
            'massFraction': _num(fraction),
            'massFractionFormatted': _format_q(fraction, sig=5),
            'percent': _num(pct),
            'percentExact': _exact_decimal(pct),
            'formatted': pct_str + '%',
        })
        formatted_lines.append(f'{sym} {pct_str}%')
        steps.append(f"{sym}: ({count} × {el['weight']} / {_format_q(total, sig=5)}) × 100% = {pct_str}%")
    return {
        'ok': True,
        'kind': 'percent-composition',
        'formula': p['formula'],
        'molarMass': _num(total),
        'molarMassExact': _exact_decimal(total),
        'molarMassFormatted': _with_unit(_format_q(total, sig=5), 'g/mol'),
        'composition': composition,
        'formattedLines': formatted_lines,
        'sumPercent': 100,
        'steps': steps,
    }


# ---------------------------------------------------------------------------
# Units and quantities
# ---------------------------------------------------------------------------

def _unit_key(u: Any) -> str:
    s = str(u if u is not None else '').strip()
    s = re.sub(r'[μµ]', 'u', s)
    s = s.replace('³', '^3').replace('²', '^2').replace('·', '/')
    s = re.sub(r'\s+', '', s)
    return s


def _build_unit_table(rows):
    table: Dict[str, Tuple[Fraction, str]] = {}
    for aliases, factor, canonical in rows:
        for alias in aliases:
            table[_unit_key(alias)] = (_q_from(factor), canonical)
    return table


VOLUME_UNITS = _build_unit_table([
    (['L', 'l', 'liter', 'liters', 'litre', 'litres', 'dm^3', 'dm3', 'dm³'], '1', 'L'),
    (['mL', 'ml', 'milliliter', 'milliliters', 'millilitre', 'millilitres', 'cm^3', 'cm3', 'cm³', 'cc'], '0.001', 'mL'),
    (['uL', 'ul', 'microliter', 'microliters', 'microlitre', 'microlitres', 'mm^3', 'mm3', 'mm³'], '0.000001', 'µL'),
    (['m^3', 'm3', 'm³', 'cubicmeter', 'cubicmetre'], '1000', 'm³'),
])

MASS_UNITS = _build_unit_table([
    (['kg', 'kilogram', 'kilograms'], '1000', 'kg'),
    (['g', 'gram', 'grams'], '1', 'g'),
    (['mg', 'milligram', 'milligrams'], '0.001', 'mg'),
    (['ug', 'µg', 'microgram', 'micrograms'], '0.000001', 'µg'),
    (['ng', 'nanogram', 'nanograms'], '0.000000001', 'ng'),
])

MOLARITY_UNITS = _build_unit_table([
    (['M', 'mol/L', 'mol/dm^3', 'mol/dm3', 'molar'], '1', 'M'),
    (['mM', 'mmol/L', 'millimolar'], '0.001', 'mM'),
    (['uM', 'umol/L', 'micromolar'], '0.000001', 'µM'),
    (['nM', 'nmol/L', 'nanomolar'], '0.000000001', 'nM'),
    (['pM', 'pmol/L', 'picomolar'], '0.000000000001', 'pM'),
    (['mol/m^3', 'mol/m3'], '0.001', 'mol/m³'),
    (['mmol/mL'], '1', 'mmol/mL'),
    (['umol/mL', 'µmol/mL'], '0.001', 'µmol/mL'),
])

MASS_CONCENTRATION_UNITS = _build_unit_table([
    (['g/L', 'g/dm^3', 'g/dm3'], '1', 'g/L'),
    (['mg/L', 'mg/dm^3', 'mg/dm3'], '0.001', 'mg/L'),
    (['ug/L', 'µg/L'], '0.000001', 'µg/L'),
    (['ng/L'], '0.000000001', 'ng/L'),
    (['g/mL', 'g/cm^3', 'g/cm3'], '1000', 'g/mL'),
    (['mg/mL'], '1', 'mg/mL'),
    (['ug/mL', 'µg/mL'], '0.001', 'µg/mL'),
    (['ng/mL'], '0.000001', 'ng/mL'),
    (['kg/m^3', 'kg/m3'], '1', 'kg/m³'),
    (['g/m^3', 'g/m3'], '0.001', 'g/m³'),
    (['mg/m^3', 'mg/m3'], '0.000001', 'mg/m³'),
    (['%w/v', 'g/100mL', 'g/dL'], '10', '% w/v'),
    (['mg/dL'], '0.01', 'mg/dL'),
])

MOLALITY_UNITS = _build_unit_table([
    (['mol/kg', 'molal'], '1', 'mol/kg'),
    (['mmol/kg', 'millimolal'], '0.001', 'mmol/kg'),
    (['umol/kg', 'µmol/kg'], '0.000001', 'µmol/kg'),
])

MASS_FRACTION_UNITS = _build_unit_table([
    (['1', 'fraction', 'massfraction'], '1', ''),
    (['%', 'percent', '%w/w', 'wt%', 'mass%'], '0.01', '%'),
    (['ppm', 'ppmw', 'mg/kg'], '0.000001', 'ppm'),
    (['ppb', 'ppbw', 'ug/kg', 'µg/kg'], '0.000000001', 'ppb'),
    (['ppt', 'ng/kg'], '0.000000000001', 'ppt'),
    (['ppq', 'pg/kg'], '0.000000000000001', 'ppq'),
    (['g/kg'], '0.001', 'g/kg'),
])

VOLUME_FRACTION_UNITS = _build_unit_table([
    (['1', 'fraction'], '1', ''),
    (['%v/v', 'v/v', 'vol%', 'mL/mL', 'L/L'], '0.01', '% v/v'),
])

DENSITY_UNITS = _build_unit_table([
    (['g/mL', 'g/cm^3', 'g/cm3', 'kg/L', 'kg/dm^3', 'kg/dm3'], '1', 'g/mL'),
    (['kg/m^3', 'kg/m3', 'g/L'], '0.001', 'g/mL'),
    (['g/m^3', 'g/m3'], '0.000001', 'g/mL'),
    (['mg/mL', 'mg/cm^3', 'mg/cm3'], '0.001', 'g/mL'),
])


def _lookup_unit(table, unit, label):
    key = _unit_key(unit)
    info = table.get(key)
    if info is None:
        _fail('UNKNOWN_UNIT', f"Unit '{unit}' is not supported for {label}")
    return info


def _read_quantity(value: Any, default_unit: Optional[str] = None, label: str = 'value') -> Tuple[Fraction, Optional[str]]:
    if isinstance(value, dict):
        raw = value.get('value') if 'value' in value else value.get('amount')
        if raw is None and 'value' not in value and 'amount' not in value:
            _fail('INVALID_INPUT', f'{label} is not a valid quantity')
        unit = value.get('unit')
        if unit is None or str(unit).strip() == '':
            unit = default_unit
        else:
            unit = str(unit)
        return _q_from(raw, label), unit
    if isinstance(value, str):
        m = re.match(r'^([+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)\s*(.*)$', value.strip())
        if not m:
            _fail('INVALID_INPUT', f"{label} is not a valid number: '{value}'")
        unit = m.group(2).strip() or default_unit
        return _q_from(m.group(1), label), unit
    return _q_from(value, label), default_unit


def _read_mass_g_from(value: Any, default_unit: str = 'g', label: str = 'mass') -> Dict[str, Any]:
    q, unit = _read_quantity(value, default_unit, label)
    factor, canonical = _lookup_unit(MASS_UNITS, unit, 'mass')
    grams = q * factor
    if grams < 0:
        _fail('INVALID_INPUT', f'{label} must be non-negative')
    return {'q': grams, 'value': q, 'unit': canonical}


def _read_volume_l_from(value: Any, default_unit: str = 'L', label: str = 'volume') -> Dict[str, Any]:
    q, unit = _read_quantity(value, default_unit, label)
    factor, canonical = _lookup_unit(VOLUME_UNITS, unit, 'volume')
    litres = q * factor
    if litres < 0:
        _fail('INVALID_INPUT', f'{label} must be non-negative')
    return {'q': litres, 'value': q, 'unit': canonical}


def _read_concentration_m_from(value: Any, default_unit: str = 'M', label: str = 'concentration') -> Dict[str, Any]:
    q, unit = _read_quantity(value, default_unit, label)
    factor, canonical = _lookup_unit(MOLARITY_UNITS, unit, 'concentration')
    molarity = q * factor
    if molarity < 0:
        _fail('INVALID_INPUT', f'{label} must be non-negative')
    return {'q': molarity, 'value': q, 'unit': canonical}


def _read_any_volume_l(obj: Dict[str, Any], default_unit: str = 'L', label: str = 'volume') -> Dict[str, Any]:
    found = None
    count = 0
    if 'volumeL' in obj and not _is_missing(obj['volumeL']):
        count += 1
        q, unit = _read_quantity(obj['volumeL'], 'L', 'volumeL')
        factor, _ = _lookup_unit(VOLUME_UNITS, unit, 'volume')
        litres = q * factor
        if litres < 0:
            _fail('INVALID_INPUT', 'volumeL must be non-negative')
        found = {'q': litres, 'value': q, 'unit': 'L'}
    if 'volumeML' in obj and not _is_missing(obj['volumeML']):
        count += 1
        q, unit = _read_quantity(obj['volumeML'], 'mL', 'volumeML')
        factor, _ = _lookup_unit(VOLUME_UNITS, unit, 'volume')
        litres = q * factor
        if litres < 0:
            _fail('INVALID_INPUT', 'volumeML must be non-negative')
        found = {'q': litres, 'value': q, 'unit': 'mL'}
    if 'volume' in obj and not _is_missing(obj['volume']):
        count += 1
        found = _read_volume_l_from(obj['volume'], default_unit, label)
    if count == 0:
        _fail('INVALID_INPUT', 'A volume is required (volumeL, volumeML or volume)')
    if count > 1:
        _fail('INVALID_INPUT', 'Provide only one of volumeL, volumeML or volume')
    return found


def _read_density_g_per_ml(obj: Dict[str, Any], required: bool = True) -> Optional[Fraction]:
    if 'densityGPerML' in obj and not _is_missing(obj['densityGPerML']):
        raw = obj['densityGPerML']
    elif 'density' in obj and not _is_missing(obj['density']):
        raw = obj['density']
    else:
        if required:
            _fail('MISSING_DATA', 'Density is required (densityGPerML or density)')
        return None
    q, unit = _read_quantity(raw, 'g/mL', 'density')
    factor, _ = _lookup_unit(DENSITY_UNITS, unit, 'density')
    rho = q * factor
    if rho <= 0:
        _fail('INVALID_INPUT', 'density must be greater than zero')
    return rho


def _read_solute_density_g_per_ml(obj: Dict[str, Any]) -> Fraction:
    if 'soluteDensityGPerML' in obj and not _is_missing(obj['soluteDensityGPerML']):
        raw = obj['soluteDensityGPerML']
    elif 'soluteDensity' in obj and not _is_missing(obj['soluteDensity']):
        raw = obj['soluteDensity']
    else:
        _fail('MISSING_DATA', 'Solute density is required (soluteDensityGPerML or soluteDensity)')
    q, unit = _read_quantity(raw, 'g/mL', 'soluteDensity')
    factor, _ = _lookup_unit(DENSITY_UNITS, unit, 'density')
    rho = q * factor
    if rho <= 0:
        _fail('INVALID_INPUT', 'soluteDensity must be greater than zero')
    return rho


def _read_percent_value(value: Any, label: str = 'percent') -> Fraction:
    q, unit = _read_quantity(value, '%', label)
    key = _unit_key(unit)
    if key in ('%', 'percent', ''):
        return q
    if key in ('1', 'fraction'):
        return q * 100
    _fail('UNKNOWN_UNIT', f"Unit '{unit}' is not supported for {label}")


def _resolve_molar_mass(obj: Dict[str, Any]) -> Fraction:
    if 'molarMass' in obj and not _is_missing(obj['molarMass']):
        q, unit = _read_quantity(obj['molarMass'], 'g/mol', 'molarMass')
        key = _unit_key(unit)
        if key in ('g/mol', 'gmol'):
            pass
        elif key == 'kg/mol':
            q *= 1000
        else:
            _fail('UNKNOWN_UNIT', f"Unit '{unit}' is not supported for molarMass")
        if q <= 0:
            _fail('INVALID_INPUT', 'molarMass must be greater than zero')
        return q
    if 'formula' in obj and not _is_missing(obj['formula']):
        p = _parse_formula_internal(obj['formula'])
        q = _molar_mass_q_from_parsed(p)
        if q <= 0:
            _fail('INVALID_INPUT', 'molarMass must be greater than zero')
        return q
    _fail('MISSING_DATA', 'A formula or molarMass is required')


def _read_solvent_mass_kg(obj: Dict[str, Any]) -> Dict[str, Any]:
    if 'solventMassKg' in obj and not _is_missing(obj['solventMassKg']):
        q = _q_from(obj['solventMassKg'], 'solventMassKg')
        if q < 0:
            _fail('INVALID_INPUT', 'solventMassKg must be non-negative')
        return {'kg': q, 'value': q, 'unit': 'kg'}
    if 'solventMassG' in obj and not _is_missing(obj['solventMassG']):
        q = _q_from(obj['solventMassG'], 'solventMassG')
        if q < 0:
            _fail('INVALID_INPUT', 'solventMassG must be non-negative')
        return {'kg': q * _q_from('0.001'), 'value': q, 'unit': 'g'}
    if 'solventMass' in obj and not _is_missing(obj['solventMass']):
        r = _read_mass_g_from(obj['solventMass'], 'g', 'solventMass')
        return {'kg': r['q'] * _q_from('0.001'), 'value': r['value'], 'unit': r['unit']}
    _fail('INVALID_INPUT', 'A solvent mass is required (solventMassKg, solventMassG or solventMass)')


# ---------------------------------------------------------------------------
# Moles, molarity, molality and mass
# ---------------------------------------------------------------------------

@_api
def moles_from_mass(data: Any = None, **kwargs) -> Dict[str, Any]:
    """Convert a mass in grams to moles."""
    obj = _merge(data, kwargs)
    mass = _read_mass_g_from(_pick_field(obj, ['massG', 'mass'], 'mass'), 'g', 'mass')
    mm = _resolve_molar_mass(obj)
    n = mass['q'] / mm
    steps = [
        'n = m / M',
        f"n = {_format_q(mass['q'])} g / {_format_q(mm)} g/mol = {_format_q(n)} mol",
    ]
    return _scalar_result('moles-from-mass', n, 'mol', fields={
        'massG': _num(mass['q']),
        'molarMass': _num(mm),
    }, steps=steps)


@_api
def mass_from_moles(data: Any = None, **kwargs) -> Dict[str, Any]:
    """Convert moles to a mass in grams."""
    obj = _merge(data, kwargs)
    n = _non_neg_q(_pick_field(obj, ['moles'], 'moles'), 'moles')
    mm = _resolve_molar_mass(obj)
    mass = n * mm
    steps = [
        'm = n × M',
        f"m = {_format_q(n)} mol × {_format_q(mm)} g/mol = {_format_q(mass)} g",
    ]
    return _scalar_result('mass-from-moles', mass, 'g', fields={
        'moles': _num(n),
        'molarMass': _num(mm),
    }, steps=steps)


@_api
def molarity(data: Any = None, **kwargs) -> Dict[str, Any]:
    """Molarity from moles and solution volume."""
    obj = _merge(data, kwargs)
    n = _non_neg_q(_pick_field(obj, ['moles'], 'moles'), 'moles')
    vol = _read_any_volume_l(obj, 'L', 'volume')
    if vol['q'] == 0:
        _fail('DIVIDE_BY_ZERO', 'Volume must be greater than zero')
    M = n / vol['q']
    steps = [
        'C = n / V',
        f"C = {_format_q(n)} mol / {_format_q(vol['q'])} L = {_format_q(M)} mol/L",
    ]
    return _scalar_result('molarity', M, 'M', fields={
        'moles': _num(n),
        'volumeL': _num(vol['q']),
    }, steps=steps)


@_api
def moles_from_molarity(data: Any = None, **kwargs) -> Dict[str, Any]:
    """Moles of solute from molarity and solution volume."""
    obj = _merge(data, kwargs)
    conc = _read_concentration_m_from(_pick_field(obj, ['molarity', 'concentration'], 'molarity'), 'M', 'molarity')
    vol = _read_any_volume_l(obj, 'L', 'volume')
    n = conc['q'] * vol['q']
    steps = [
        'n = C × V',
        f"n = {_format_q(conc['q'])} mol/L × {_format_q(vol['q'])} L = {_format_q(n)} mol",
    ]
    return _scalar_result('moles-from-molarity', n, 'mol', fields={
        'molarity': _num(conc['q']),
        'volumeL': _num(vol['q']),
    }, steps=steps)


@_api
def molarity_from_mass(data: Any = None, **kwargs) -> Dict[str, Any]:
    """Molarity from solute mass, molar mass and solution volume."""
    obj = _merge(data, kwargs)
    mass = _read_mass_g_from(_pick_field(obj, ['massG', 'mass'], 'mass'), 'g', 'mass')
    mm = _resolve_molar_mass(obj)
    vol = _read_any_volume_l(obj, 'L', 'volume')
    if vol['q'] == 0:
        _fail('DIVIDE_BY_ZERO', 'Volume must be greater than zero')
    n = mass['q'] / mm
    M = n / vol['q']
    steps = [
        f"n = m / M = {_format_q(mass['q'])} g / {_format_q(mm)} g/mol = {_format_q(n)} mol",
        f"C = n / V = {_format_q(n)} mol / {_format_q(vol['q'])} L = {_format_q(M)} mol/L",
    ]
    return _scalar_result('molarity-from-mass', M, 'M', fields={
        'massG': _num(mass['q']),
        'molarMass': _num(mm),
        'moles': _num(n),
        'volumeL': _num(vol['q']),
    }, steps=steps)


@_api
def mass_of_solute(data: Any = None, **kwargs) -> Dict[str, Any]:
    """Mass of solute needed to prepare a solution of given molarity and volume."""
    obj = _merge(data, kwargs)
    conc = _read_concentration_m_from(_pick_field(obj, ['molarity', 'concentration'], 'molarity'), 'M', 'molarity')
    vol = _read_any_volume_l(obj, 'L', 'volume')
    mm = _resolve_molar_mass(obj)
    n = conc['q'] * vol['q']
    mass = n * mm
    steps = [
        f"n = C × V = {_format_q(conc['q'])} mol/L × {_format_q(vol['q'])} L = {_format_q(n)} mol",
        f"m = n × M = {_format_q(n)} mol × {_format_q(mm)} g/mol = {_format_q(mass)} g",
    ]
    return _scalar_result('mass-of-solute', mass, 'g', fields={
        'molarity': _num(conc['q']),
        'volumeL': _num(vol['q']),
        'moles': _num(n),
        'molarMass': _num(mm),
    }, steps=steps)


@_api
def volume_for_solution(data: Any = None, **kwargs) -> Dict[str, Any]:
    """Volume of solution that contains a given amount of solute."""
    obj = _merge(data, kwargs)
    if 'moles' in obj and not _is_missing(obj['moles']):
        n = _non_neg_q(obj['moles'], 'moles')
    else:
        mass = _read_mass_g_from(_pick_field(obj, ['massG', 'mass'], 'mass'), 'g', 'mass')
        mm = _resolve_molar_mass(obj)
        n = mass['q'] / mm
    conc = _read_concentration_m_from(_pick_field(obj, ['molarity', 'concentration'], 'molarity'), 'M', 'molarity')
    if conc['q'] == 0:
        _fail('DIVIDE_BY_ZERO', 'Concentration must be greater than zero')
    volume_l = n / conc['q']
    out_unit = obj.get('unit') if not _is_missing(obj.get('unit')) else 'mL'
    factor, canonical = _lookup_unit(VOLUME_UNITS, out_unit, 'volume')
    value_q = volume_l / factor
    steps = [
        'V = n / C',
        f"V = {_format_q(n)} mol / {_format_q(conc['q'])} mol/L = {_format_q(volume_l)} L",
    ]
    if canonical != 'L':
        steps.append(f"V = {_format_q(volume_l)} L = {_format_q(value_q)} {canonical}")
    return _scalar_result('volume-for-solution', value_q, canonical, fields={
        'moles': _num(n),
        'molarity': _num(conc['q']),
        'volumeL': _num(volume_l),
    }, steps=steps)


@_api
def molality(data: Any = None, **kwargs) -> Dict[str, Any]:
    """Molality from moles of solute and mass of solvent."""
    obj = _merge(data, kwargs)
    n = _non_neg_q(_pick_field(obj, ['moles'], 'moles'), 'moles')
    solv = _read_solvent_mass_kg(obj)
    if solv['kg'] == 0:
        _fail('DIVIDE_BY_ZERO', 'Solvent mass must be greater than zero')
    m = n / solv['kg']
    steps = [
        'm = n_solute / kg_solvent',
        f"m = {_format_q(n)} mol / {_format_q(solv['kg'])} kg = {_format_q(m)} mol/kg",
    ]
    return _scalar_result('molality', m, 'mol/kg', fields={
        'moles': _num(n),
        'solventMassKg': _num(solv['kg']),
    }, steps=steps)


@_api
def moles_from_molality(data: Any = None, **kwargs) -> Dict[str, Any]:
    """Moles of solute from molality and mass of solvent."""
    obj = _merge(data, kwargs)
    q, unit = _read_quantity(_pick_field(obj, ['molality'], 'molality'), 'mol/kg', 'molality')
    factor, _ = _lookup_unit(MOLALITY_UNITS, unit, 'molality')
    m = q * factor
    if m < 0:
        _fail('INVALID_INPUT', 'molality must be non-negative')
    solv = _read_solvent_mass_kg(obj)
    n = m * solv['kg']
    steps = [
        'n = m × kg_solvent',
        f"n = {_format_q(m)} mol/kg × {_format_q(solv['kg'])} kg = {_format_q(n)} mol",
    ]
    return _scalar_result('moles-from-molality', n, 'mol', fields={
        'molality': _num(m),
        'solventMassKg': _num(solv['kg']),
    }, steps=steps)


@_api
def solvent_mass_for_molality(data: Any = None, **kwargs) -> Dict[str, Any]:
    """Mass of solvent needed for a given moles of solute and molality."""
    obj = _merge(data, kwargs)
    q, unit = _read_quantity(_pick_field(obj, ['molality'], 'molality'), 'mol/kg', 'molality')
    factor, _ = _lookup_unit(MOLALITY_UNITS, unit, 'molality')
    m = q * factor
    if m <= 0:
        _fail('INVALID_INPUT', 'molality must be greater than zero')
    n = _non_neg_q(_pick_field(obj, ['moles'], 'moles'), 'moles')
    kg = n / m
    out_unit = obj.get('unit') if not _is_missing(obj.get('unit')) else 'kg'
    ufactor, ucanonical = _lookup_unit(MASS_UNITS, out_unit, 'mass')
    value_q = kg * 1000 / ufactor
    steps = [
        'kg_solvent = n_solute / m',
        f"kg_solvent = {_format_q(n)} mol / {_format_q(m)} mol/kg = {_format_q(kg)} kg",
    ]
    return _scalar_result('solvent-mass', value_q, ucanonical, fields={
        'moles': _num(n),
        'molality': _num(m),
        'solventMassKg': _num(kg),
    }, steps=steps)


# ---------------------------------------------------------------------------
# Percent, mole fraction, ppm/ppb and density
# ---------------------------------------------------------------------------

@_api
def mass_percent(data: Any = None, **kwargs) -> Dict[str, Any]:
    """Mass percent (w/w) of a solution."""
    obj = _merge(data, kwargs)
    solute = _read_mass_g_from(_pick_field(obj, ['soluteMassG', 'soluteMass'], 'soluteMass'), 'g', 'soluteMass')
    solution = _read_mass_g_from(_pick_field(obj, ['solutionMassG', 'solutionMass'], 'solutionMass'), 'g', 'solutionMass')
    if solution['q'] == 0:
        _fail('DIVIDE_BY_ZERO', 'Solution mass must be greater than zero')
    if solute['q'] > solution['q']:
        _fail('INVALID_INPUT', 'Solute mass cannot exceed solution mass')
    fraction = solute['q'] / solution['q']
    pct = fraction * 100
    steps = [
        'w/w % = (m_solute / m_solution) × 100%',
        f"w/w % = ({_format_q(solute['q'])} g / {_format_q(solution['q'])} g) × 100% = {_format_q(pct)}%",
    ]
    return _scalar_result('mass-percent', pct, '%', fields={
        'soluteMassG': _num(solute['q']),
        'solutionMassG': _num(solution['q']),
        'massFraction': _num(fraction),
    }, steps=steps)


@_api
def solute_mass_from_percent(data: Any = None, **kwargs) -> Dict[str, Any]:
    """Mass of solute in a solution of given mass percent."""
    obj = _merge(data, kwargs)
    pct = _non_neg_q(_read_percent_value(_pick_field(obj, ['massPercent', 'percent'], 'massPercent'), 'massPercent'), 'massPercent')
    if pct > 100:
        _fail('INVALID_INPUT', 'Mass percent cannot exceed 100%')
    solution = _read_mass_g_from(_pick_field(obj, ['solutionMassG', 'solutionMass'], 'solutionMass'), 'g', 'solutionMass')
    mass = solution['q'] * pct / 100
    steps = [
        'm_solute = (w/w % / 100) × m_solution',
        f"m_solute = ({_format_q(pct)} / 100) × {_format_q(solution['q'])} g = {_format_q(mass)} g",
    ]
    return _scalar_result('solute-mass-from-percent', mass, 'g', fields={
        'massPercent': _num(pct),
        'solutionMassG': _num(solution['q']),
    }, steps=steps)


@_api
def solution_mass_from_percent(data: Any = None, **kwargs) -> Dict[str, Any]:
    """Total mass of solution that contains a given mass of solute at a given mass percent."""
    obj = _merge(data, kwargs)
    pct = _positive_q(_read_percent_value(_pick_field(obj, ['massPercent', 'percent'], 'massPercent'), 'massPercent'), 'massPercent')
    if pct > 100:
        _fail('INVALID_INPUT', 'Mass percent cannot exceed 100%')
    solute = _read_mass_g_from(_pick_field(obj, ['soluteMassG', 'soluteMass'], 'soluteMass'), 'g', 'soluteMass')
    solution = solute['q'] * 100 / pct
    steps = [
        'm_solution = m_solute / (w/w % / 100)',
        f"m_solution = {_format_q(solute['q'])} g / ({_format_q(pct)} / 100) = {_format_q(solution)} g",
    ]
    return _scalar_result('solution-mass-from-percent', solution, 'g', fields={
        'massPercent': _num(pct),
        'soluteMassG': _num(solute['q']),
    }, steps=steps)


@_api
def volume_percent(data: Any = None, **kwargs) -> Dict[str, Any]:
    """Volume percent (v/v) of a solution."""
    obj = _merge(data, kwargs)
    solute = _read_volume_l_from(_pick_field(obj, ['soluteVolumeML', 'soluteVolume'], 'soluteVolume'), 'mL', 'soluteVolume')
    solution = _read_volume_l_from(_pick_field(obj, ['solutionVolumeML', 'solutionVolume'], 'solutionVolume'), 'mL', 'solutionVolume')
    if solution['q'] == 0:
        _fail('DIVIDE_BY_ZERO', 'Solution volume must be greater than zero')
    if solute['q'] > solution['q']:
        _fail('INVALID_INPUT', 'Solute volume cannot exceed solution volume')
    pct = solute['q'] / solution['q'] * 100
    steps = [
        'v/v % = (V_solute / V_solution) × 100%',
        f"v/v % = ({_format_q(solute['q'])} L / {_format_q(solution['q'])} L) × 100% = {_format_q(pct)}%",
    ]
    return _scalar_result('volume-percent', pct, '%', fields={
        'soluteVolumeL': _num(solute['q']),
        'solutionVolumeL': _num(solution['q']),
    }, steps=steps)


@_api
def mass_volume_percent(data: Any = None, **kwargs) -> Dict[str, Any]:
    """Mass/volume percent (% w/v, grams of solute per 100 mL of solution)."""
    obj = _merge(data, kwargs)
    solute = _read_mass_g_from(_pick_field(obj, ['soluteMassG', 'soluteMass'], 'soluteMass'), 'g', 'soluteMass')
    solution = _read_volume_l_from(_pick_field(obj, ['solutionVolumeML', 'solutionVolume'], 'solutionVolume'), 'mL', 'solutionVolume')
    if solution['q'] == 0:
        _fail('DIVIDE_BY_ZERO', 'Solution volume must be greater than zero')
    volume_ml = solution['q'] * 1000
    pct = solute['q'] / volume_ml * 100
    grams_per_l = solute['q'] / solution['q']
    steps = [
        '% w/v = (g_solute / mL_solution) × 100%',
        f"% w/v = ({_format_q(solute['q'])} g / {_format_q(volume_ml)} mL) × 100% = {_format_q(pct)}%",
    ]
    return _scalar_result('mass-volume-percent', pct, '%', fields={
        'soluteMassG': _num(solute['q']),
        'solutionVolumeL': _num(solution['q']),
        'gramsPerL': _num(grams_per_l),
    }, steps=steps)


@_api
def mole_fraction(data: Any = None, **kwargs) -> Dict[str, Any]:
    """Mole fractions of a mixture from component moles."""
    obj = _merge(data, kwargs)
    comps: List[Dict[str, Any]]
    if isinstance(obj.get('components'), list):
        if len(obj['components']) == 0:
            _fail('INVALID_INPUT', 'components must not be empty')
        comps = []
        for idx, c in enumerate(obj['components']):
            item = c or {}
            if _is_missing(item.get('moles')):
                _fail('INVALID_INPUT', f'components[{idx}].moles is required')
            if item.get('name') is not None:
                name = str(item['name'])
            elif item.get('formula') is not None:
                name = str(item['formula'])
            else:
                name = f'component {idx + 1}'
            comps.append({'name': name, 'moles': _non_neg_q(item['moles'], f'components[{idx}].moles')})
    elif not _is_missing(obj.get('molesA')) or not _is_missing(obj.get('molesB')):
        if _is_missing(obj.get('molesA')) or _is_missing(obj.get('molesB')):
            _fail('INVALID_INPUT', 'Provide both molesA and molesB')
        comps = [
            {'name': str(obj['nameA']) if obj.get('nameA') is not None else 'A', 'moles': _non_neg_q(obj['molesA'], 'molesA')},
            {'name': str(obj['nameB']) if obj.get('nameB') is not None else 'B', 'moles': _non_neg_q(obj['molesB'], 'molesB')},
        ]
    else:
        _fail('INVALID_INPUT', 'Provide components or molesA and molesB')
    total = Fraction(0)
    for c in comps:
        total += c['moles']
    if total == 0:
        _fail('DIVIDE_BY_ZERO', 'Total moles must be greater than zero')
    xs = [c['moles'] / total for c in comps]
    fractions = []
    for c, x in zip(comps, xs):
        fractions.append({
            'name': c['name'],
            'moles': _num(c['moles']),
            'moleFraction': _num(x),
            'moleFractionFormatted': _format_q(x, sig=4),
            'percent': _num(x * 100),
            'formatted': _format_q(x, sig=4),
        })
    first = xs[0]
    steps = ['x_i = n_i / n_total', f'n_total = {_format_q(total)} mol']
    for c, x in zip(comps, xs):
        steps.append(f"x_{c['name']} = {_format_q(c['moles'])} mol / {_format_q(total)} mol = {_format_q(x, sig=4)}")
    return _scalar_result('mole-fraction', first, '', sig_figs=4, fields={
        'totalMoles': _num(total),
        'fractions': fractions,
    }, steps=steps)


def _mass_ratio_parts(obj: Dict[str, Any]):
    solute = _read_mass_g_from(_pick_field(obj, ['soluteMassG', 'soluteMass'], 'soluteMass'), 'g', 'soluteMass')
    solution = _read_mass_g_from(_pick_field(obj, ['solutionMassG', 'solutionMass'], 'solutionMass'), 'g', 'solutionMass')
    if solution['q'] == 0:
        _fail('DIVIDE_BY_ZERO', 'Solution mass must be greater than zero')
    if solute['q'] > solution['q']:
        _fail('INVALID_INPUT', 'Solute mass cannot exceed solution mass')
    return solute, solution, solute['q'] / solution['q']


@_api
def ppm(data: Any = None, **kwargs) -> Dict[str, Any]:
    """Concentration in parts per million by mass."""
    obj = _merge(data, kwargs)
    solute, solution, fraction = _mass_ratio_parts(obj)
    value = fraction * 1000000
    steps = [
        'ppm = (m_solute / m_solution) × 10⁶',
        f"ppm = ({_format_q(solute['q'])} g / {_format_q(solution['q'])} g) × 10⁶ = {_format_q(value)} ppm",
    ]
    return _scalar_result('ppm', value, 'ppm', fields={
        'soluteMassG': _num(solute['q']),
        'solutionMassG': _num(solution['q']),
        'massFraction': _num(fraction),
    }, steps=steps)


@_api
def ppb(data: Any = None, **kwargs) -> Dict[str, Any]:
    """Concentration in parts per billion by mass."""
    obj = _merge(data, kwargs)
    solute, solution, fraction = _mass_ratio_parts(obj)
    value = fraction * 1000000000
    steps = [
        'ppb = (m_solute / m_solution) × 10⁹',
        f"ppb = ({_format_q(solute['q'])} g / {_format_q(solution['q'])} g) × 10⁹ = {_format_q(value)} ppb",
    ]
    return _scalar_result('ppb', value, 'ppb', fields={
        'soluteMassG': _num(solute['q']),
        'solutionMassG': _num(solution['q']),
        'massFraction': _num(fraction),
    }, steps=steps)


@_api
def density(data: Any = None, **kwargs) -> Dict[str, Any]:
    """Density of a sample from its mass and volume."""
    obj = _merge(data, kwargs)
    mass = _read_mass_g_from(_pick_field(obj, ['massG', 'mass'], 'mass'), 'g', 'mass')
    vol = _read_any_volume_l(obj, 'mL', 'volume')
    if vol['q'] == 0:
        _fail('DIVIDE_BY_ZERO', 'Volume must be greater than zero')
    volume_ml = vol['q'] * 1000
    rho = mass['q'] / volume_ml
    kg_per_m3 = rho * 1000
    steps = [
        'ρ = m / V',
        f"ρ = {_format_q(mass['q'])} g / {_format_q(volume_ml)} mL = {_format_q(rho)} g/mL",
    ]
    return _scalar_result('density', rho, 'g/mL', fields={
        'massG': _num(mass['q']),
        'volumeML': _num(volume_ml),
        'kgPerM3': _num(kg_per_m3),
    }, steps=steps)


# ---------------------------------------------------------------------------
# Interconversion of concentration scales
# ---------------------------------------------------------------------------

@_api
def molarity_from_mass_percent(data: Any = None, **kwargs) -> Dict[str, Any]:
    """Molarity from mass percent, density and molar mass."""
    obj = _merge(data, kwargs)
    pct = _non_neg_q(_read_percent_value(_pick_field(obj, ['massPercent', 'percent'], 'massPercent'), 'massPercent'), 'massPercent')
    if pct > 100:
        _fail('INVALID_INPUT', 'Mass percent cannot exceed 100%')
    rho = _read_density_g_per_ml(obj, True)
    mm = _resolve_molar_mass(obj)
    w = pct / 100
    M = 1000 * rho * w / mm
    steps = [
        f'w = {_format_q(pct)}% / 100 = {_format_q(w)}',
        f'ρ = {_format_q(rho)} g/mL = {_format_q(rho * 1000)} g/L',
        'M = (1000 × ρ × w) / M_solute',
        f'M = (1000 × {_format_q(rho)} × {_format_q(w)}) / {_format_q(mm)} = {_format_q(M)} mol/L',
    ]
    return _scalar_result('molarity-from-mass-percent', M, 'M', fields={
        'massPercent': _num(pct),
        'massFraction': _num(w),
        'densityGPerML': _num(rho),
        'molarMass': _num(mm),
    }, steps=steps)


@_api
def mass_percent_from_molarity(data: Any = None, **kwargs) -> Dict[str, Any]:
    """Mass percent from molarity, density and molar mass."""
    obj = _merge(data, kwargs)
    conc = _read_concentration_m_from(_pick_field(obj, ['molarity', 'concentration'], 'molarity'), 'M', 'molarity')
    rho = _read_density_g_per_ml(obj, True)
    mm = _resolve_molar_mass(obj)
    w = conc['q'] * mm / (1000 * rho)
    pct = w * 100
    steps = [
        'w = (M × M_solute) / (1000 × ρ)',
        f"w = ({_format_q(conc['q'])} × {_format_q(mm)}) / (1000 × {_format_q(rho)}) = {_format_q(w)}",
        f'w/w % = {_format_q(w)} × 100% = {_format_q(pct)}%',
    ]
    return _scalar_result('mass-percent-from-molarity', pct, '%', fields={
        'molarity': _num(conc['q']),
        'massFraction': _num(w),
        'densityGPerML': _num(rho),
        'molarMass': _num(mm),
    }, steps=steps)


@_api
def molality_from_molarity(data: Any = None, **kwargs) -> Dict[str, Any]:
    """Molality from molarity, density and molar mass."""
    obj = _merge(data, kwargs)
    conc = _read_concentration_m_from(_pick_field(obj, ['molarity', 'concentration'], 'molarity'), 'M', 'molarity')
    rho = _read_density_g_per_ml(obj, True)
    mm = _resolve_molar_mass(obj)
    den = 1000 * rho - conc['q'] * mm
    if den <= 0:
        _fail('INVALID_INPUT', 'Solution density is too low for this molarity (solvent mass would be non-positive)')
    m = 1000 * conc['q'] / den
    steps = [
        'm = 1000 × M / (1000 × ρ − M × M_solute)',
        f"m = (1000 × {_format_q(conc['q'])}) / (1000 × {_format_q(rho)} − {_format_q(conc['q'])} × {_format_q(mm)}) = {_format_q(m)} mol/kg",
    ]
    return _scalar_result('molality-from-molarity', m, 'mol/kg', fields={
        'molarity': _num(conc['q']),
        'densityGPerML': _num(rho),
        'molarMass': _num(mm),
    }, steps=steps)


@_api
def molarity_from_molality(data: Any = None, **kwargs) -> Dict[str, Any]:
    """Molarity from molality, density and molar mass."""
    obj = _merge(data, kwargs)
    q, unit = _read_quantity(_pick_field(obj, ['molality'], 'molality'), 'mol/kg', 'molality')
    factor, _ = _lookup_unit(MOLALITY_UNITS, unit, 'molality')
    m = q * factor
    if m < 0:
        _fail('INVALID_INPUT', 'molality must be non-negative')
    rho = _read_density_g_per_ml(obj, True)
    mm = _resolve_molar_mass(obj)
    den = 1000 + m * mm
    M = 1000 * rho * m / den
    steps = [
        'M = (1000 × ρ × m) / (1000 + m × M_solute)',
        f'M = (1000 × {_format_q(rho)} × {_format_q(m)}) / (1000 + {_format_q(m)} × {_format_q(mm)}) = {_format_q(M)} mol/L',
    ]
    return _scalar_result('molarity-from-molality', M, 'M', fields={
        'molality': _num(m),
        'densityGPerML': _num(rho),
        'molarMass': _num(mm),
    }, steps=steps)


@_api
def molality_from_mass_percent(data: Any = None, **kwargs) -> Dict[str, Any]:
    """Molality from mass percent and molar mass."""
    obj = _merge(data, kwargs)
    pct = _non_neg_q(_read_percent_value(_pick_field(obj, ['massPercent', 'percent'], 'massPercent'), 'massPercent'), 'massPercent')
    if pct >= 100:
        _fail('INVALID_INPUT', 'Mass percent must be less than 100%')
    mm = _resolve_molar_mass(obj)
    w = pct / 100
    den = mm * (1 - w)
    m = 1000 * w / den
    steps = [
        'm = (1000 × w) / (M_solute × (1 − w))',
        f'm = (1000 × {_format_q(w)}) / ({_format_q(mm)} × (1 − {_format_q(w)})) = {_format_q(m)} mol/kg',
    ]
    return _scalar_result('molality-from-mass-percent', m, 'mol/kg', fields={
        'massPercent': _num(pct),
        'massFraction': _num(w),
        'molarMass': _num(mm),
    }, steps=steps)


@_api
def mass_percent_from_molality(data: Any = None, **kwargs) -> Dict[str, Any]:
    """Mass percent from molality and molar mass."""
    obj = _merge(data, kwargs)
    q, unit = _read_quantity(_pick_field(obj, ['molality'], 'molality'), 'mol/kg', 'molality')
    factor, _ = _lookup_unit(MOLALITY_UNITS, unit, 'molality')
    m = q * factor
    if m < 0:
        _fail('INVALID_INPUT', 'molality must be non-negative')
    mm = _resolve_molar_mass(obj)
    den = 1000 + m * mm
    w = m * mm / den
    pct = w * 100
    steps = [
        'w = (m × M_solute) / (1000 + m × M_solute)',
        f'w = ({_format_q(m)} × {_format_q(mm)}) / (1000 + {_format_q(m)} × {_format_q(mm)}) = {_format_q(w)}',
        f'w/w % = {_format_q(w)} × 100% = {_format_q(pct)}%',
    ]
    return _scalar_result('mass-percent-from-molality', pct, '%', fields={
        'molality': _num(m),
        'massFraction': _num(w),
        'molarMass': _num(mm),
    }, steps=steps)


def _concentration_unit_info(unit: Any, preferred_family: Optional[str] = None):
    key = _unit_key(unit)
    if preferred_family == 'volumeFraction' and key in ('1', 'fraction'):
        factor, canonical = VOLUME_FRACTION_UNITS[key]
        return {'family': 'volumeFraction', 'factor': factor, 'canonical': canonical, 'key': key}
    tables = [
        ('molarity', MOLARITY_UNITS),
        ('massConcentration', MASS_CONCENTRATION_UNITS),
        ('molality', MOLALITY_UNITS),
        ('massFraction', MASS_FRACTION_UNITS),
        ('volumeFraction', VOLUME_FRACTION_UNITS),
    ]
    for family, table in tables:
        if key in table:
            factor, canonical = table[key]
            return {'family': family, 'factor': factor, 'canonical': canonical, 'key': key}
    _fail('UNKNOWN_UNIT', f"Unit '{unit}' is not supported for concentration")


def _convert_base_value(value: Fraction, from_fam: str, to_fam: str, mm_fn, rho_fn, rho_s_fn) -> Fraction:
    if from_fam == to_fam:
        return value
    if from_fam == 'massConcentration' and to_fam == 'massFraction':
        return value / (1000 * rho_fn())
    if from_fam == 'massFraction' and to_fam == 'massConcentration':
        return value * (1000 * rho_fn())
    if from_fam == 'molality' and to_fam == 'massFraction':
        mm = mm_fn()
        return value * mm / (1000 + value * mm)
    if from_fam == 'massFraction' and to_fam == 'molality':
        mm = mm_fn()
        one_minus = 1 - value
        if one_minus <= 0:
            _fail('INVALID_INPUT', 'Mass fraction must be less than 1')
        return 1000 * value / (mm * one_minus)
    if from_fam == 'massConcentration' and to_fam == 'molality':
        mm = mm_fn()
        rho = rho_fn()
        den = 1000 * rho - value
        if den <= 0:
            _fail('INVALID_INPUT', 'Solute concentration exceeds solution mass')
        return 1000 * value / (mm * den)
    if from_fam == 'molality' and to_fam == 'massConcentration':
        mm = mm_fn()
        rho = rho_fn()
        den = 1000 + value * mm
        return 1000 * rho * value * mm / den
    if from_fam == 'volumeFraction' and to_fam == 'massConcentration':
        return 1000 * rho_s_fn() * value
    if from_fam == 'massConcentration' and to_fam == 'volumeFraction':
        return value / (1000 * rho_s_fn())
    if from_fam == 'molarity':
        M = value
    elif from_fam == 'massConcentration':
        mm = mm_fn()
        M = value / mm
    elif from_fam == 'molality':
        mm = mm_fn()
        rho = rho_fn()
        M = 1000 * rho * value / (1000 + value * mm)
    elif from_fam == 'massFraction':
        mm = mm_fn()
        rho = rho_fn()
        M = 1000 * rho * value / mm
    elif from_fam == 'volumeFraction':
        mm = mm_fn()
        rho_s = rho_s_fn()
        M = 1000 * rho_s * value / mm
    else:
        _fail('NOT_SUPPORTED', f'Conversion from {from_fam} is not supported')
    if to_fam == 'molarity':
        return M
    if to_fam == 'massConcentration':
        return M * mm_fn()
    if to_fam == 'molality':
        mm = mm_fn()
        rho = rho_fn()
        den = 1000 * rho - M * mm
        if den <= 0:
            _fail('INVALID_INPUT', 'Solution density is too low for this concentration')
        return 1000 * M / den
    if to_fam == 'massFraction':
        mm = mm_fn()
        rho = rho_fn()
        return M * mm / (1000 * rho)
    if to_fam == 'volumeFraction':
        mm = mm_fn()
        rho_s = rho_s_fn()
        return M * mm / (1000 * rho_s)
    _fail('NOT_SUPPORTED', f'Conversion to {to_fam} is not supported')


@_api
def convert_concentration(data: Any = None, **kwargs) -> Dict[str, Any]:
    """Convert a concentration between any supported units."""
    obj = _merge(data, kwargs)
    default_from = obj.get('from') if not _is_missing(obj.get('from')) else None
    q, from_unit = _read_quantity(obj.get('value'), default_from, 'value')
    to_unit = obj.get('to')
    if _is_missing(from_unit):
        _fail('INVALID_INPUT', 'from unit is required')
    if _is_missing(to_unit):
        _fail('INVALID_INPUT', 'to unit is required')
    from_info = _concentration_unit_info(from_unit)
    to_info = _concentration_unit_info(to_unit, from_info['family'])
    if from_info['family'] == 'massFraction' and _unit_key(from_unit) in ('1', 'fraction') and to_info['family'] == 'volumeFraction':
        from_info = _concentration_unit_info(from_unit, 'volumeFraction')
    if q < 0:
        _fail('INVALID_INPUT', 'value must be non-negative')
    source_base = q * from_info['factor']
    cache = {'mm': None, 'rho': None, 'rhoS': None}

    def mm_fn():
        if cache['mm'] is None:
            cache['mm'] = _resolve_molar_mass(obj)
        return cache['mm']

    def rho_fn():
        if cache['rho'] is None:
            cache['rho'] = _read_density_g_per_ml(obj, True)
        return cache['rho']

    def rho_s_fn():
        if cache['rhoS'] is None:
            cache['rhoS'] = _read_solute_density_g_per_ml(obj)
        return cache['rhoS']

    target_base = _convert_base_value(source_base, from_info['family'], to_info['family'], mm_fn, rho_fn, rho_s_fn)
    result_q = target_base / to_info['factor']
    steps = [
        f"{_with_unit(_format_q(q), from_info['canonical'])} = {_with_unit(_format_q(result_q), to_info['canonical'])}",
    ]
    if cache['mm'] is not None:
        steps.append(f"M_solute = {_format_q(cache['mm'])} g/mol")
    if cache['rho'] is not None:
        steps.append(f"ρ_solution = {_format_q(cache['rho'])} g/mL")
    if cache['rhoS'] is not None:
        steps.append(f"ρ_solute = {_format_q(cache['rhoS'])} g/mL")
    return _scalar_result('concentration-conversion', result_q, to_info['canonical'], fields={
        'from': from_info['canonical'],
        'to': to_info['canonical'],
        'inputValue': _num(q),
        'fromFamily': from_info['family'],
        'toFamily': to_info['family'],
    }, steps=steps)


@_api
def convert_volume(data: Any = None, **kwargs) -> Dict[str, Any]:
    """Convert a volume between supported units."""
    obj = _merge(data, kwargs)
    default_from = obj.get('from') if not _is_missing(obj.get('from')) else None
    q, from_unit = _read_quantity(obj.get('value'), default_from, 'value')
    to_unit = obj.get('to')
    if _is_missing(from_unit):
        _fail('INVALID_INPUT', 'from unit is required')
    if _is_missing(to_unit):
        _fail('INVALID_INPUT', 'to unit is required')
    if q < 0:
        _fail('INVALID_INPUT', 'value must be non-negative')
    from_factor, from_canonical = _lookup_unit(VOLUME_UNITS, from_unit, 'volume')
    to_factor, to_canonical = _lookup_unit(VOLUME_UNITS, to_unit, 'volume')
    result_q = q * from_factor / to_factor
    steps = [
        f"{_with_unit(_format_q(q), from_canonical)} = {_with_unit(_format_q(result_q), to_canonical)}",
    ]
    return _scalar_result('volume-conversion', result_q, to_canonical, fields={
        'from': from_canonical,
        'to': to_canonical,
        'inputValue': _num(q),
    }, steps=steps)


@_api
def convert_mass(data: Any = None, **kwargs) -> Dict[str, Any]:
    """Convert a mass between supported units."""
    obj = _merge(data, kwargs)
    default_from = obj.get('from') if not _is_missing(obj.get('from')) else None
    q, from_unit = _read_quantity(obj.get('value'), default_from, 'value')
    to_unit = obj.get('to')
    if _is_missing(from_unit):
        _fail('INVALID_INPUT', 'from unit is required')
    if _is_missing(to_unit):
        _fail('INVALID_INPUT', 'to unit is required')
    if q < 0:
        _fail('INVALID_INPUT', 'value must be non-negative')
    from_factor, from_canonical = _lookup_unit(MASS_UNITS, from_unit, 'mass')
    to_factor, to_canonical = _lookup_unit(MASS_UNITS, to_unit, 'mass')
    result_q = q * from_factor / to_factor
    steps = [
        f"{_with_unit(_format_q(q), from_canonical)} = {_with_unit(_format_q(result_q), to_canonical)}",
    ]
    return _scalar_result('mass-conversion', result_q, to_canonical, fields={
        'from': from_canonical,
        'to': to_canonical,
        'inputValue': _num(q),
    }, steps=steps)


# ---------------------------------------------------------------------------
# Dilution and mixing
# ---------------------------------------------------------------------------

@_api
def dilution(data: Any = None, **kwargs) -> Dict[str, Any]:
    """Solve C1V1 = C2V2 for any one missing quantity."""
    obj = _merge(data, kwargs)
    c_default = 'M' if _is_missing(obj.get('cUnit')) else obj['cUnit']
    v_default = 'mL' if _is_missing(obj.get('vUnit')) else obj['vUnit']
    c_factor_out, c_unit_out = _lookup_unit(MOLARITY_UNITS, c_default, 'concentration')
    v_factor_out, v_unit_out = _lookup_unit(VOLUME_UNITS, v_default, 'volume')
    keys = ['c1', 'v1', 'c2', 'v2']
    missing = [k for k in keys if _is_missing(obj.get(k))]
    if len(missing) == 0:
        _fail('INVALID_INPUT', 'Leave exactly one of c1, v1, c2 and v2 empty to solve for it')
    if len(missing) > 1:
        _fail('INVALID_INPUT', 'Provide exactly three of c1, v1, c2 and v2')
    C1 = V1 = C2 = V2 = None
    if not _is_missing(obj.get('c1')):
        C1 = _read_concentration_m_from(obj['c1'], c_default, 'c1')['q']
    if not _is_missing(obj.get('c2')):
        C2 = _read_concentration_m_from(obj['c2'], c_default, 'c2')['q']
    if not _is_missing(obj.get('v1')):
        V1 = _read_volume_l_from(obj['v1'], v_default, 'v1')['q']
    if not _is_missing(obj.get('v2')):
        V2 = _read_volume_l_from(obj['v2'], v_default, 'v2')['q']
    target = missing[0]
    steps = ['C1V1 = C2V2']
    if target == 'v2':
        if C2 == 0:
            _fail('DIVIDE_BY_ZERO', 'c2 must be greater than zero')
        n = C1 * V1
        base_value = n / C2
        V2 = base_value
        out_unit = v_unit_out
        out_value = base_value / v_factor_out
        steps.append(f'n = C1 × V1 = {_format_q(C1)} mol/L × {_format_q(V1)} L = {_format_q(n)} mol')
        steps.append(f'V2 = n / C2 = {_format_q(n)} mol / {_format_q(C2)} mol/L = {_format_q(base_value)} L')
        steps.append(f'V2 = {_format_q(base_value)} L = {_format_q(out_value)} {out_unit}')
    elif target == 'c2':
        if V2 == 0:
            _fail('DIVIDE_BY_ZERO', 'v2 must be greater than zero')
        n = C1 * V1
        base_value = n / V2
        C2 = base_value
        out_unit = c_unit_out
        out_value = base_value / c_factor_out
        steps.append(f'n = C1 × V1 = {_format_q(C1)} mol/L × {_format_q(V1)} L = {_format_q(n)} mol')
        steps.append(f'C2 = n / V2 = {_format_q(n)} mol / {_format_q(V2)} L = {_format_q(base_value)} mol/L')
        steps.append(f'C2 = {_format_q(base_value)} mol/L = {_format_q(out_value)} {out_unit}')
    elif target == 'v1':
        if C1 == 0:
            _fail('DIVIDE_BY_ZERO', 'c1 must be greater than zero')
        n = C2 * V2
        base_value = n / C1
        V1 = base_value
        out_unit = v_unit_out
        out_value = base_value / v_factor_out
        steps.append(f'n = C2 × V2 = {_format_q(C2)} mol/L × {_format_q(V2)} L = {_format_q(n)} mol')
        steps.append(f'V1 = n / C1 = {_format_q(n)} mol / {_format_q(C1)} mol/L = {_format_q(base_value)} L')
        steps.append(f'V1 = {_format_q(base_value)} L = {_format_q(out_value)} {out_unit}')
    else:
        if V1 == 0:
            _fail('DIVIDE_BY_ZERO', 'v1 must be greater than zero')
        n = C2 * V2
        base_value = n / V1
        C1 = base_value
        out_unit = c_unit_out
        out_value = base_value / c_factor_out
        steps.append(f'n = C2 × V2 = {_format_q(C2)} mol/L × {_format_q(V2)} L = {_format_q(n)} mol')
        steps.append(f'C1 = n / V1 = {_format_q(n)} mol / {_format_q(V1)} L = {_format_q(base_value)} mol/L')
        steps.append(f'C1 = {_format_q(base_value)} mol/L = {_format_q(out_value)} {out_unit}')

    def qty(base, factor, unit):
        v = base / factor
        return {'value': _num(v), 'unit': unit, 'formatted': _with_unit(_format_q(v), unit)}

    quantities = {
        'c1': qty(C1, c_factor_out, c_unit_out),
        'v1': qty(V1, v_factor_out, v_unit_out),
        'c2': qty(C2, c_factor_out, c_unit_out),
        'v2': qty(V2, v_factor_out, v_unit_out),
    }
    return _scalar_result('dilution', out_value, out_unit, fields={'quantities': quantities}, steps=steps)


@_api
def mix_solutions(solutions_input: Any = None, options: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Mix solutions of the same solute: C_final = Σ(C_i V_i) / ΣV_i."""
    if isinstance(solutions_input, list):
        arr = _normalize_keys(solutions_input)
        opts = _normalize_keys(options or {})
    else:
        obj = _normalize_keys(solutions_input or {})
        if options:
            obj = {**obj, **_normalize_keys(options)}
        arr = obj.get('solutions')
        opts = obj
    if not isinstance(arr, list) or len(arr) == 0:
        _fail('INVALID_INPUT', 'solutions must be a non-empty array')
    c_default = 'M' if _is_missing(opts.get('cUnit')) else opts['cUnit']
    v_default = 'mL' if _is_missing(opts.get('vUnit')) else opts['vUnit']
    c_factor_out, c_unit_out = _lookup_unit(MOLARITY_UNITS, c_default, 'concentration')
    v_factor_out, v_unit_out = _lookup_unit(VOLUME_UNITS, v_default, 'volume')
    total_n = Fraction(0)
    total_v = Fraction(0)
    terms = []
    for idx, s in enumerate(arr):
        item = s or {}
        c_raw = item['concentration'] if not _is_missing(item.get('concentration')) else item.get('c')
        v_raw = item['volume'] if not _is_missing(item.get('volume')) else item.get('v')
        if _is_missing(c_raw):
            _fail('INVALID_INPUT', f'solutions[{idx}] requires a concentration')
        if _is_missing(v_raw):
            _fail('INVALID_INPUT', f'solutions[{idx}] requires a volume')
        c = _read_concentration_m_from(c_raw, c_default, f'solutions[{idx}].concentration')['q']
        v = _read_volume_l_from(v_raw, v_default, f'solutions[{idx}].volume')['q']
        if v == 0:
            _fail('DIVIDE_BY_ZERO', 'Each solution volume must be greater than zero')
        total_n += c * v
        total_v += v
        terms.append(f'{_format_q(c)} mol/L × {_format_q(v)} L')
    c_final = total_n / total_v
    out_value = c_final / c_factor_out
    final_volume = total_v / v_factor_out
    steps = [
        'C_final = (C1V1 + C2V2 + ...) / (V1 + V2 + ...)',
        f"Σ(CV) = {' + '.join(terms)} = {_format_q(total_n)} mol",
        f'V_total = {_format_q(total_v)} L',
        f'C_final = {_format_q(total_n)} mol / {_format_q(total_v)} L = {_format_q(c_final)} mol/L',
    ]
    return _scalar_result('mix-solutions', out_value, c_unit_out, fields={
        'totalMoles': _num(total_n),
        'totalVolumeL': _num(total_v),
        'finalVolume': {
            'value': _num(final_volume),
            'unit': v_unit_out,
            'formatted': _with_unit(_format_q(final_volume), v_unit_out),
        },
    }, steps=steps)


@_api
def mix_mass_percent(data: Any = None, **kwargs) -> Dict[str, Any]:
    """Mix solutions of the same solute given their mass percents and masses."""
    obj = _merge(data, kwargs)
    arr = obj.get('parts') if isinstance(obj.get('parts'), list) else (obj.get('solutions') if isinstance(obj.get('solutions'), list) else None)
    if not arr or len(arr) == 0:
        _fail('INVALID_INPUT', 'parts must be a non-empty array')
    total_mass = Fraction(0)
    weighted = Fraction(0)
    terms = []
    for idx, p in enumerate(arr):
        item = p or {}
        pct_raw = item.get('massPercent') if not _is_missing(item.get('massPercent')) else (item.get('percent') if not _is_missing(item.get('percent')) else item.get('massFraction'))
        if _is_missing(pct_raw):
            _fail('INVALID_INPUT', f'parts[{idx}] requires a massPercent')
        if not _is_missing(item.get('massFraction')):
            w = _non_neg_q(item['massFraction'], f'parts[{idx}].massFraction')
            pct = w * 100
        else:
            pct = _non_neg_q(_read_percent_value(pct_raw, f'parts[{idx}].massPercent'), f'parts[{idx}].massPercent')
        if pct > 100:
            _fail('INVALID_INPUT', 'Mass percent cannot exceed 100%')
        mass_raw = item.get('massG') if not _is_missing(item.get('massG')) else item.get('mass')
        if _is_missing(mass_raw):
            _fail('INVALID_INPUT', f'parts[{idx}] requires a mass')
        mass = _read_mass_g_from(mass_raw, 'g', f'parts[{idx}].mass')['q']
        if mass == 0:
            _fail('INVALID_INPUT', 'Part mass must be greater than zero')
        total_mass += mass
        weighted += mass * pct
        terms.append(f'{_format_q(pct)}% × {_format_q(mass)} g')
    pct_final = weighted / total_mass
    steps = [
        'w_final = Σ(w_i × m_i) / Σm_i',
        f"Σ(w × m) = {' + '.join(terms)} = {_format_q(weighted)} g·%",
        f'w_final = {_format_q(weighted)} g·% / {_format_q(total_mass)} g = {_format_q(pct_final)}%',
    ]
    return _scalar_result('mix-mass-percent', pct_final, '%', fields={
        'totalMassG': _num(total_mass),
    }, steps=steps)


@_api
def prepare_dilution(data: Any = None, **kwargs) -> Dict[str, Any]:
    """Volume of concentrated stock and solvent needed to prepare a diluted solution."""
    obj = _merge(data, kwargs)
    v_obj = {
        'volumeL': obj.get('targetVolumeL'),
        'volumeML': obj.get('targetVolumeML'),
        'volume': obj.get('targetVolume'),
    }
    default_v_unit = obj.get('targetVolumeUnit') if not _is_missing(obj.get('targetVolumeUnit')) else 'mL'
    target_vol = _read_any_volume_l(v_obj, default_v_unit, 'targetVolume')
    target_conc_raw = obj['targetMolarity'] if not _is_missing(obj.get('targetMolarity')) else obj.get('targetConcentration')
    if _is_missing(target_conc_raw):
        _fail('INVALID_INPUT', 'targetMolarity is required')
    target_molarity = _read_concentration_m_from(target_conc_raw, 'M', 'targetMolarity')['q']
    if target_vol['q'] == 0:
        _fail('DIVIDE_BY_ZERO', 'Target volume must be greater than zero')
    steps: List[str] = []
    if not _is_missing(obj.get('stockMolarity')):
        stock_molarity = _read_concentration_m_from(obj['stockMolarity'], 'M', 'stockMolarity')['q']
    elif not _is_missing(obj.get('stockConcentration')):
        stock_molarity = _read_concentration_m_from(obj['stockConcentration'], 'M', 'stockConcentration')['q']
    elif not _is_missing(obj.get('stockPercent')) or not _is_missing(obj.get('stockMassPercent')) or not _is_missing(obj.get('percent')):
        pct_raw = obj['stockPercent'] if not _is_missing(obj.get('stockPercent')) else (obj['stockMassPercent'] if not _is_missing(obj.get('stockMassPercent')) else obj.get('percent'))
        pct = _non_neg_q(_read_percent_value(pct_raw, 'stockPercent'), 'stockPercent')
        if pct > 100:
            _fail('INVALID_INPUT', 'Mass percent cannot exceed 100%')
        rho = _read_density_g_per_ml({
            'densityGPerML': obj.get('stockDensityGPerML'),
            'density': obj.get('stockDensity') if not _is_missing(obj.get('stockDensity')) else obj.get('density'),
        }, True)
        mm = _resolve_molar_mass(obj)
        w = pct / 100
        stock_molarity = 1000 * rho * w / mm
        steps.append(f'M_stock = (1000 × ρ × w) / M_solute = (1000 × {_format_q(rho)} × {_format_q(w)}) / {_format_q(mm)} = {_format_q(stock_molarity)} mol/L')
    else:
        _fail('INVALID_INPUT', 'Provide stockMolarity or a stock mass percent with density and formula')
    if stock_molarity == 0:
        _fail('DIVIDE_BY_ZERO', 'Stock concentration must be greater than zero')
    if target_molarity > stock_molarity:
        _fail('INVALID_INPUT', 'Target concentration cannot exceed the stock concentration without adding solute')
    stock_vol_l = target_molarity * target_vol['q'] / stock_molarity
    solvent_vol_l = target_vol['q'] - stock_vol_l
    stock_vol_ml = stock_vol_l * 1000
    solvent_vol_ml = solvent_vol_l * 1000
    target_vol_ml = target_vol['q'] * 1000
    stock_unit = obj.get('stockVolumeUnit') if not _is_missing(obj.get('stockVolumeUnit')) else 'mL'
    v_factor, v_canonical = _lookup_unit(VOLUME_UNITS, stock_unit, 'volume')
    out_value = stock_vol_l / v_factor
    steps.append(f'V_stock = (C_target × V_target) / C_stock = ({_format_q(target_molarity)} × {_format_q(target_vol["q"])}) / {_format_q(stock_molarity)} = {_format_q(stock_vol_l)} L')
    steps.append(f'V_solvent = V_final − V_stock = {_format_q(target_vol["q"])} L − {_format_q(stock_vol_l)} L = {_format_q(solvent_vol_l)} L')
    return _scalar_result('prepare-dilution', out_value, v_canonical, fields={
        'stockMolarity': _num(stock_molarity),
        'stockVolumeML': _num(stock_vol_ml),
        'solventVolumeML': _num(solvent_vol_ml),
        'finalVolumeML': _num(target_vol_ml),
        'targetMolarity': _num(target_molarity),
    }, steps=steps)


# ---------------------------------------------------------------------------
# Solution stoichiometry and titration
# ---------------------------------------------------------------------------

def _species_key_from_atoms(atoms: Dict[str, int], charge: int) -> str:
    keys = sorted(atoms.keys())
    return ''.join(f'{k}{atoms[k]}' for k in keys) + f'|{charge}'


def _parse_species_for_equation(text: Any) -> Dict[str, Any]:
    t = str(text if text is not None else '').strip()
    if not t:
        _fail('INVALID_INPUT', 'Empty species in equation')
    if re.fullmatch(r'(e-|e\^-|e−|e\^−)', t):
        return {'formula': 'e-', 'atoms': {}, 'charge': -1, 'key': _species_key_from_atoms({}, -1)}
    p = _parse_formula_internal(t)
    return {'formula': p['formula'], 'atoms': p['atoms'], 'charge': p['charge'],
            'key': _species_key_from_atoms(p['atoms'], p['charge'])}


def _split_side_terms(side: str) -> List[str]:
    terms: List[str] = []
    depth = 0
    cur = ''
    for i, ch in enumerate(side):
        if ch in '([{':
            depth += 1
        elif ch in ')]}':
            depth = max(0, depth - 1)
        if ch == '+' and depth == 0:
            prev = side[:i].rstrip()[-1:]
            rest = side[i + 1:].lstrip()
            next_non = rest[0] if rest else ''
            is_separator = prev != '^' and bool(re.match(r'[A-Z0-9([]', next_non or ' '))
            if is_separator:
                terms.append(cur)
                cur = ''
                continue
        cur += ch
    terms.append(cur)
    return [t.strip() for t in terms if t.strip()]


def _parse_term(term: str) -> Dict[str, Any]:
    t = term.strip()
    m = re.match(r'^(\d+)\s*(.+)$', t)
    coefficient = 1
    if m:
        coefficient = int(m.group(1))
        t = m.group(2)
    if coefficient <= 0:
        _fail('INVALID_INPUT', f"Invalid coefficient in term '{term}'")
    sp = _parse_species_for_equation(t)
    sp['coefficient'] = coefficient
    return sp


def _parse_balanced_equation_internal(eq_raw: Any) -> Dict[str, Any]:
    if _is_missing(eq_raw):
        _fail('INVALID_INPUT', 'equation is required')
    eq = str(eq_raw).strip()
    eq = re.sub(r'^\\ce\s*\{([\s\S]*)\}$', r'\1', eq)
    eq = re.sub(r'\\ce\s*\{([^{}]*)\}', r'\1', eq)
    eq = re.sub(r'\\longrightarrow|\\rightarrow|\\to\b', '→', eq)
    eq = re.sub(r'\\rightleftharpoons|\\leftrightharpoons', '⇌', eq)
    eq = re.sub(r'\((aq|s|l|g|cr|am)\)', '', eq)
    arrow = re.search(r'(<=>|<->|-->|->|⇌|⇄|→|⟶|↔|=)', eq)
    if not arrow:
        _fail('INVALID_INPUT', 'equation must contain a reaction arrow')
    left_raw = eq[:arrow.start()]
    right_raw = eq[arrow.end():]
    left_terms = _split_side_terms(left_raw)
    right_terms = _split_side_terms(right_raw)
    if not left_terms or not right_terms:
        _fail('INVALID_INPUT', 'equation must have species on both sides')
    left = [_parse_term(t) for t in left_terms]
    right = [_parse_term(t) for t in right_terms]
    element_order: List[str] = []
    seen = set()
    for sp in left + right:
        for el in sp['atoms'].keys():
            if el not in seen:
                seen.add(el)
                element_order.append(el)
    charge_left = sum(sp['coefficient'] * sp['charge'] for sp in left)
    charge_right = sum(sp['coefficient'] * sp['charge'] for sp in right)
    for el in element_order:
        l = sum(sp['coefficient'] * sp['atoms'].get(el, 0) for sp in left)
        r = sum(sp['coefficient'] * sp['atoms'].get(el, 0) for sp in right)
        if l != r:
            _fail('UNBALANCED_EQUATION', f'Equation is not balanced: {el} has {l} on the left and {r} on the right')
    if charge_left != charge_right:
        _fail('UNBALANCED_EQUATION', f'Equation is not balanced: charge is {charge_left} on the left and {charge_right} on the right')
    return {'equation': eq, 'left': left, 'right': right}


def _find_equation_species(parsed_eq: Dict[str, Any], species_raw: Any, side_pref: Any, label: str) -> Dict[str, Any]:
    if _is_missing(species_raw):
        _fail('INVALID_INPUT', f'{label}.species is required')
    sp = _parse_species_for_equation(species_raw)
    matches = []
    for side_name in ['left', 'right']:
        if side_pref and side_pref != side_name:
            continue
        for term in parsed_eq[side_name]:
            if term['key'] == sp['key']:
                item = dict(term)
                item['side'] = side_name
                matches.append(item)
    if len(matches) == 0:
        _fail('UNKNOWN_SPECIES', f"{label} species '{species_raw}' is not in the equation")
    if len(matches) > 1:
        _fail('INVALID_INPUT', f"{label} species '{species_raw}' appears more than once in the equation; add {label}.side ('left' or 'right')")
    return matches[0]


def _solution_stoichiometry_internal(obj: Dict[str, Any]) -> Dict[str, Any]:
    parsed_eq = _parse_balanced_equation_internal(obj.get('equation'))
    given = obj.get('given') or {}
    target = obj.get('target') or {}
    g_sp = _find_equation_species(parsed_eq, given.get('species'), given.get('side'), 'given')
    t_sp = _find_equation_species(parsed_eq, target.get('species'), target.get('side'), 'target')
    ratio = Fraction(t_sp['coefficient'], g_sp['coefficient'])
    steps = [f"Balanced ratio: {t_sp['coefficient']}/{g_sp['coefficient']} = {_format_q(ratio)} mol {t_sp['formula']} per mol {g_sp['formula']}"]
    if not _is_missing(given.get('moles')):
        n_given = _non_neg_q(given['moles'], 'given.moles')
    elif not _is_missing(given.get('massG')) or not _is_missing(given.get('mass')):
        mass = _read_mass_g_from(_pick_field(given, ['massG', 'mass'], 'given.mass'), 'g', 'given.mass')
        mm_given = _resolve_molar_mass({'formula': g_sp['formula']})
        n_given = mass['q'] / mm_given
        steps.append(f"n({g_sp['formula']}) = m / M = {_format_q(mass['q'])} g / {_format_q(mm_given)} g/mol = {_format_q(n_given)} mol")
    elif not _is_missing(given.get('concentration')) or not _is_missing(given.get('molarity')):
        c_raw = given['molarity'] if not _is_missing(given.get('molarity')) else given.get('concentration')
        conc = _read_concentration_m_from(c_raw, 'M', 'given.concentration')['q']
        g_vol_obj = {'volumeL': given.get('volumeL'), 'volumeML': given.get('volumeML'), 'volume': given.get('volume')}
        default_gv = given.get('volumeUnit') if not _is_missing(given.get('volumeUnit')) else 'mL'
        vol = _read_any_volume_l(g_vol_obj, default_gv, 'given.volume')
        n_given = conc * vol['q']
        steps.append(f"n({g_sp['formula']}) = C × V = {_format_q(conc)} mol/L × {_format_q(vol['q'])} L = {_format_q(n_given)} mol")
    else:
        _fail('INVALID_INPUT', 'given requires moles, massG or mass, or concentration/molarity with volume')
    n_target = n_given * t_sp['coefficient'] / g_sp['coefficient']
    steps.append(f"n({t_sp['formula']}) = n({g_sp['formula']}) × {t_sp['coefficient']}/{g_sp['coefficient']} = {_format_q(n_given)} mol × {t_sp['coefficient']}/{g_sp['coefficient']} = {_format_q(n_target)} mol")
    mm_target = _resolve_molar_mass({'formula': t_sp['formula']})
    mass_target = n_target * mm_target
    has_target_conc = not _is_missing(target.get('concentration')) or not _is_missing(target.get('molarity'))
    target_conc = None
    volume_target_l = None
    if has_target_conc:
        c_raw = target['molarity'] if not _is_missing(target.get('molarity')) else target.get('concentration')
        target_conc = _read_concentration_m_from(c_raw, 'M', 'target.concentration')['q']
        if target_conc == 0:
            _fail('DIVIDE_BY_ZERO', 'Target concentration must be greater than zero')
        volume_target_l = n_target / target_conc
    unit_opt = target.get('unit')
    if not _is_missing(unit_opt):
        key = _unit_key(unit_opt)
        if key in MASS_UNITS:
            mode = 'mass'
        elif key in VOLUME_UNITS:
            mode = 'volume'
        elif key in ('mol', 'mmol', 'umol'):
            mode = 'moles'
        else:
            _fail('UNKNOWN_UNIT', f"Unit '{unit_opt}' is not supported for the target amount")
    else:
        mode = 'volume' if has_target_conc else 'mass'
    if mode == 'volume':
        if volume_target_l is None:
            _fail('MISSING_DATA', 'Target concentration is required to compute a volume')
        v_unit = 'mL' if _is_missing(unit_opt) else unit_opt
        v_factor, out_unit = _lookup_unit(VOLUME_UNITS, v_unit, 'volume')
        out_value = volume_target_l / v_factor
        steps.append(f"V({t_sp['formula']}) = n / C = {_format_q(n_target)} mol / {_format_q(target_conc)} mol/L = {_format_q(volume_target_l)} L")
        if out_unit != 'L':
            steps.append(f"V({t_sp['formula']}) = {_format_q(volume_target_l)} L = {_format_q(out_value)} {out_unit}")
    elif mode == 'moles':
        m_unit = 'mol' if _is_missing(unit_opt) else unit_opt
        key = _unit_key(m_unit)
        if key == 'mmol':
            out_unit = 'mmol'
            out_value = n_target * 1000
        elif key == 'umol':
            out_unit = 'µmol'
            out_value = n_target * 1000000
        else:
            out_unit = 'mol'
            out_value = n_target
        steps.append(f"n({t_sp['formula']}) = {_format_q(out_value)} {out_unit}")
    else:
        m_unit = 'g' if _is_missing(unit_opt) else unit_opt
        m_factor, out_unit = _lookup_unit(MASS_UNITS, m_unit, 'mass')
        out_value = mass_target / m_factor
        steps.append(f"m({t_sp['formula']}) = n × M = {_format_q(n_target)} mol × {_format_q(mm_target)} g/mol = {_format_q(mass_target)} g")
        if out_unit != 'g':
            steps.append(f"m({t_sp['formula']}) = {_format_q(mass_target)} g = {_format_q(out_value)} {out_unit}")
    return _scalar_result('solution-stoichiometry', out_value, out_unit, fields={
        'equation': parsed_eq['equation'],
        'givenSpecies': g_sp['formula'],
        'targetSpecies': t_sp['formula'],
        'coefficientRatio': _num(ratio),
        'molesGiven': _num(n_given),
        'molesTarget': _num(n_target),
        'massTargetG': _num(mass_target),
        'targetMolarity': None if target_conc is None else _num(target_conc),
        'volumeTargetL': None if volume_target_l is None else _num(volume_target_l),
    }, steps=steps)


@_api
def solution_stoichiometry(data: Any = None, **kwargs) -> Dict[str, Any]:
    """Solve a solution reaction from a balanced equation: moles, mass or volume of a target species."""
    obj = _merge(data, kwargs)
    return _solution_stoichiometry_internal(obj)


@_api
def titration(data: Any = None, **kwargs) -> Dict[str, Any]:
    """Titration volume from a balanced equation, analyte amount and titrant concentration."""
    obj = _merge(data, kwargs)
    if not obj.get('analyte') or not obj.get('titrant'):
        _fail('INVALID_INPUT', 'analyte and titrant are required')
    target = dict(obj['titrant'])
    if _is_missing(target.get('unit')):
        target['unit'] = obj.get('unit') if not _is_missing(obj.get('unit')) else 'mL'
    res = _solution_stoichiometry_internal({'equation': obj.get('equation'), 'given': obj['analyte'], 'target': target})
    res['kind'] = 'titration'
    return res


# ---------------------------------------------------------------------------
# Colligative properties
# ---------------------------------------------------------------------------

_VAN_T_HOFF_FORMULAS = {
    'NaCl': 2, 'KCl': 2, 'LiCl': 2, 'KBr': 2, 'NaBr': 2, 'KI': 2, 'NaI': 2, 'CsCl': 2, 'RbCl': 2,
    'HCl': 2, 'HBr': 2, 'HI': 2, 'HNO3': 2, 'HClO4': 2, 'NaOH': 2, 'KOH': 2, 'LiOH': 2, 'RbOH': 2, 'CsOH': 2,
    'NH4Cl': 2, 'NH4NO3': 2, 'NH4Br': 2, 'NaNO3': 2, 'KNO3': 2, 'AgNO3': 2, 'NaHCO3': 2, 'KHCO3': 2, 'NaHSO4': 2,
    'NaF': 2, 'KF': 2, 'NaClO3': 2, 'KClO3': 2, 'NaIO3': 2,
    'CaCl2': 3, 'MgCl2': 3, 'BaCl2': 3, 'SrCl2': 3, 'CaBr2': 3, 'MgBr2': 3, 'CaI2': 3, 'MgI2': 3,
    'Ca(OH)2': 3, 'Ba(OH)2': 3, 'Sr(OH)2': 3, 'Mg(OH)2': 3,
    'Na2SO4': 3, 'K2SO4': 3, '(NH4)2SO4': 3, 'Na2CO3': 3, 'K2CO3': 3, 'Na2SO3': 3, 'K2SO3': 3, 'Na2S': 3, 'K2S': 3,
    'H2SO4': 3, 'H2CO3': 3, 'H2SO3': 3,
    'AlCl3': 4, 'AlBr3': 4, 'AlI3': 4, 'FeCl3': 4, 'FeBr3': 4, 'FeCl2': 3, 'CoCl2': 3, 'NiCl2': 3, 'CuCl2': 3, 'ZnCl2': 3,
    'MnCl2': 3, 'SnCl2': 3, 'Pb(NO3)2': 3,
    'Na3PO4': 4, 'K3PO4': 4, 'Na3PO3': 4,
    'Al2(SO4)3': 5, 'Fe2(SO4)3': 5, 'Cr2(SO4)3': 5,
    'Ca3(PO4)2': 5, 'Mg3(PO4)2': 5,
    'CH3COOH': 1, 'C2H4O2': 1, 'NH3': 1, 'C2H5OH': 1, 'C2H6O': 1, 'CH3OH': 1, 'CH4O': 1,
    'C6H12O6': 1, 'C12H22O11': 1, 'C3H8O3': 1, 'CO(NH2)2': 1, 'CH4N2O': 1,
}
_VAN_T_HOFF = None


def _van_t_hoff_table():
    global _VAN_T_HOFF
    if _VAN_T_HOFF is None:
        _VAN_T_HOFF = {}
        for formula, i in _VAN_T_HOFF_FORMULAS.items():
            p = _parse_formula_internal(formula)
            _VAN_T_HOFF[_species_key_from_atoms(p['atoms'], p['charge'])] = i
    return _VAN_T_HOFF


def _read_van_hoff(obj: Dict[str, Any]) -> Fraction:
    if not _is_missing(obj.get('i')):
        return _positive_q(obj['i'], 'i')
    if not _is_missing(obj.get('formula')):
        p = _parse_formula_internal(obj['formula'])
        key = _species_key_from_atoms(p['atoms'], p['charge'])
        i = _van_t_hoff_table().get(key)
        if i is None:
            _fail('UNKNOWN_SPECIES', f"No ideal van't Hoff factor is tabulated for '{obj['formula']}'; supply i explicitly")
        return Fraction(i)
    _fail('MISSING_DATA', 'Supply i or a formula for the solute')


def _read_molality_q(obj: Dict[str, Any]) -> Fraction:
    q, unit = _read_quantity(_pick_field(obj, ['molality'], 'molality'), 'mol/kg', 'molality')
    factor, _ = _lookup_unit(MOLALITY_UNITS, unit, 'molality')
    m = q * factor
    if m < 0:
        _fail('INVALID_INPUT', 'molality must be non-negative')
    return m


@_api
def van_hoff_factor(input: Any = None, **kwargs) -> Dict[str, Any]:
    """Ideal van't Hoff factor for a tabulated solute, or an explicit i."""
    if isinstance(input, str):
        obj = {'formula': input}
        obj.update(_normalize_keys(dict(kwargs)))
    elif input is None:
        obj = _normalize_keys(dict(kwargs))
    elif isinstance(input, dict):
        obj = _normalize_keys(dict(input))
        obj.update(_normalize_keys(dict(kwargs)))
    else:
        _fail('INVALID_INPUT', 'Input must be a formula or an object')
    name = None
    if not _is_missing(obj.get('i')):
        i = _positive_q(obj['i'], 'i')
        name = str(obj['formula']) if obj.get('formula') is not None else None
    else:
        if _is_missing(obj.get('formula')):
            _fail('INVALID_INPUT', 'A formula or i is required')
        name = str(obj['formula'])
        p = _parse_formula_internal(obj['formula'])
        key = _species_key_from_atoms(p['atoms'], p['charge'])
        tabulated = _van_t_hoff_table().get(key)
        if tabulated is None:
            _fail('UNKNOWN_SPECIES', f"No ideal van't Hoff factor is tabulated for '{obj['formula']}'; supply i explicitly")
        i = Fraction(tabulated)
    return _scalar_result('van-t-hoff-factor', i, '', fields={'formula': name}, steps=[f'i = {_format_q(i)}'])


@_api
def boiling_point_elevation(data: Any = None, **kwargs) -> Dict[str, Any]:
    """Boiling-point elevation ΔTb = i·Kb·m."""
    obj = _merge(data, kwargs)
    m = _read_molality_q(obj)
    i = _read_van_hoff(obj)
    if _is_missing(obj.get('kb')):
        kb = _q_from(CONSTANTS['Kb_water'])
    else:
        q, _u = _read_quantity(obj['kb'], '°C·kg/mol', 'kb')
        kb = q
    if kb <= 0:
        _fail('INVALID_INPUT', 'kb must be greater than zero')
    delta_t = i * kb * m
    t0 = Fraction(100) if _is_missing(obj.get('solventBoilingPointC')) else _q_from(obj['solventBoilingPointC'], 'solventBoilingPointC')
    bp = t0 + delta_t
    steps = [
        'ΔTb = i × Kb × m',
        f'ΔTb = {_format_q(i)} × {_format_q(kb)} °C·kg/mol × {_format_q(m)} mol/kg = {_format_q(delta_t)} °C',
        f'Tb = Tb° + ΔTb = {_format_q(t0)} °C + {_format_q(delta_t)} °C = {_format_q(bp)} °C',
    ]
    return _scalar_result('boiling-point-elevation', delta_t, '°C', fields={
        'molality': _num(m),
        'i': _num(i),
        'kb': _num(kb),
        'boilingPointC': _num(bp),
    }, steps=steps)


@_api
def freezing_point_depression(data: Any = None, **kwargs) -> Dict[str, Any]:
    """Freezing-point depression ΔTf = i·Kf·m."""
    obj = _merge(data, kwargs)
    m = _read_molality_q(obj)
    i = _read_van_hoff(obj)
    if _is_missing(obj.get('kf')):
        kf = _q_from(CONSTANTS['Kf_water'])
    else:
        q, _u = _read_quantity(obj['kf'], '°C·kg/mol', 'kf')
        kf = q
    if kf <= 0:
        _fail('INVALID_INPUT', 'kf must be greater than zero')
    delta_t = i * kf * m
    t0 = Fraction(0) if _is_missing(obj.get('solventFreezingPointC')) else _q_from(obj['solventFreezingPointC'], 'solventFreezingPointC')
    fp = t0 - delta_t
    steps = [
        'ΔTf = i × Kf × m',
        f'ΔTf = {_format_q(i)} × {_format_q(kf)} °C·kg/mol × {_format_q(m)} mol/kg = {_format_q(delta_t)} °C',
        f'Tf = Tf° − ΔTf = {_format_q(t0)} °C − {_format_q(delta_t)} °C = {_format_q(fp)} °C',
    ]
    return _scalar_result('freezing-point-depression', delta_t, '°C', fields={
        'molality': _num(m),
        'i': _num(i),
        'kf': _num(kf),
        'freezingPointC': _num(fp),
    }, steps=steps)


@_api
def osmotic_pressure(data: Any = None, **kwargs) -> Dict[str, Any]:
    """Osmotic pressure π = i·M·R·T (atm)."""
    obj = _merge(data, kwargs)
    conc = _read_concentration_m_from(_pick_field(obj, ['molarity', 'concentration'], 'molarity'), 'M', 'molarity')
    i = _read_van_hoff(obj)
    T = _q_from('298.15') if _is_missing(obj.get('temperatureK')) else _positive_q(obj['temperatureK'], 'temperatureK')
    R = _q_from(CONSTANTS['R_L_atm'])
    atm = i * conc['q'] * R * T
    kpa = atm * _q_from('101.325')
    steps = [
        'π = i × M × R × T',
        f"π = {_format_q(i)} × {_format_q(conc['q'])} mol/L × {_format_q(R)} L·atm/(mol·K) × {_format_q(T)} K = {_format_q(atm)} atm",
        f'π = {_format_q(atm)} atm × 101.325 kPa/atm = {_format_q(kpa)} kPa',
    ]
    return _scalar_result('osmotic-pressure', atm, 'atm', fields={
        'molarity': _num(conc['q']),
        'i': _num(i),
        'temperatureK': _num(T),
        'kPa': _num(kpa),
    }, steps=steps)


# ---------------------------------------------------------------------------
# camelCase aliases for parity with solutions.js
# ---------------------------------------------------------------------------

formatNumber = format_number
parseFormula = parse_formula
molarMass = molar_mass
percentComposition = percent_composition
molesFromMass = moles_from_mass
massFromMoles = mass_from_moles
molesFromMolarity = moles_from_molarity
molarityFromMass = molarity_from_mass
massOfSolute = mass_of_solute
volumeForSolution = volume_for_solution
molesFromMolality = moles_from_molality
solventMassForMolality = solvent_mass_for_molality
massPercent = mass_percent
soluteMassFromPercent = solute_mass_from_percent
solutionMassFromPercent = solution_mass_from_percent
volumePercent = volume_percent
massVolumePercent = mass_volume_percent
moleFraction = mole_fraction
molarityFromMassPercent = molarity_from_mass_percent
massPercentFromMolarity = mass_percent_from_molarity
molalityFromMolarity = molality_from_molarity
molarityFromMolality = molarity_from_molality
molalityFromMassPercent = molality_from_mass_percent
massPercentFromMolality = mass_percent_from_molality
convertConcentration = convert_concentration
convertVolume = convert_volume
convertMass = convert_mass
mixSolutions = mix_solutions
mixMassPercent = mix_mass_percent
prepareDilution = prepare_dilution
solutionStoichiometry = solution_stoichiometry
vanHoffFactor = van_hoff_factor
boilingPointElevation = boiling_point_elevation
freezingPointDepression = freezing_point_depression
osmoticPressure = osmotic_pressure
