"""Empirical and molecular formula calculations for Formularly.

Pure standard-library Python module mirroring app/js/core/empirical.js.
Atomic weights: CIAAW Abridged Standard Atomic Weights 2024, loaded from the
canonical data/atomic_weights.json through equation_editor.atomic_weights so
the Python and browser modules always use the same values.

Public calculation functions return JSON-ready dictionaries with ``ok: True`` on
success, or ``ok: False`` with a stable ``code`` and a readable ``error``.
``molar_mass`` and ``percent_composition`` are convenience accessors that raise
FormulaError on invalid input; ``analyze_formula`` is the result-object form.
"""

from __future__ import annotations

import json
import math
import re
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from .atomic_weights import (
    ATOMIC_WEIGHTS,
    DATA_SOURCE,
    ELEMENT_NAMES,
    RADIOACTIVE_ELEMENTS,
)

WATER_MOLAR_MASS = 2 * ATOMIC_WEIGHTS['H'] + ATOMIC_WEIGHTS['O']
CARBON_DIOXIDE_MOLAR_MASS = ATOMIC_WEIGHTS['C'] + 2 * ATOMIC_WEIGHTS['O']

ELEMENT_ALIASES = {
    'aluminum': 'Al',
    'aluminium': 'Al',
    'cesium': 'Cs',
    'caesium': 'Cs',
    'sulphur': 'S',
    'sulfur': 'S',
}

NAME_TO_SYMBOL: Dict[str, str] = {}
for _symbol, _name in ELEMENT_NAMES.items():
    NAME_TO_SYMBOL[_name.lower()] = _symbol
    NAME_TO_SYMBOL[_symbol.lower()] = _symbol
NAME_TO_SYMBOL.update(ELEMENT_ALIASES)

UNIT_INFO = {
    '%': {'dimension': 'percent', 'factor': 1, 'label': '%'},
    'percent': {'dimension': 'percent', 'factor': 1, 'label': '%'},
    'percentage': {'dimension': 'percent', 'factor': 1, 'label': '%'},
    'pct': {'dimension': 'percent', 'factor': 1, 'label': '%'},
    'g': {'dimension': 'mass', 'factor': 1, 'label': 'g'},
    'gram': {'dimension': 'mass', 'factor': 1, 'label': 'g'},
    'grams': {'dimension': 'mass', 'factor': 1, 'label': 'g'},
    'mg': {'dimension': 'mass', 'factor': 1e-3, 'label': 'mg'},
    'kg': {'dimension': 'mass', 'factor': 1e3, 'label': 'kg'},
    'mol': {'dimension': 'mole', 'factor': 1, 'label': 'mol'},
    'mole': {'dimension': 'mole', 'factor': 1, 'label': 'mol'},
    'moles': {'dimension': 'mole', 'factor': 1, 'label': 'mol'},
    'mmol': {'dimension': 'mole', 'factor': 1e-3, 'label': 'mmol'},
    'umol': {'dimension': 'mole', 'factor': 1e-6, 'label': 'µmol'},
    'µmol': {'dimension': 'mole', 'factor': 1e-6, 'label': 'µmol'},
    'μmol': {'dimension': 'mole', 'factor': 1e-6, 'label': 'µmol'},
}

OPTION_KEYS = {
    'unit', 'defaultUnit', 'default_unit', 'tolerance', 'roundingTolerance', 'rounding_tolerance',
    'maxMultiplier', 'max_multiplier', 'allowApproximate', 'allow_approximate', 'molarMass',
    'molar_mass', 'tolerancePercent', 'tolerance_percent', 'maxDenominator', 'max_denominator',
    'isotopeMasses', 'isotope_masses', 'order',
}

COMMON_ION_FORMULAS = {
    'NH4', 'H3O', 'OH', 'CN', 'SCN', 'OCN', 'HCO3', 'HSO4', 'HSO3', 'H2PO4', 'HPO4',
    'H2PO3', 'HPO3', 'NO2', 'NO3', 'SO3', 'SO4', 'S2O3', 'S2O4', 'S2O6', 'S2O8', 'CO3',
    'C2O4', 'CrO4', 'Cr2O7', 'MnO4', 'MnO2', 'ClO', 'ClO2', 'ClO3', 'ClO4', 'BrO',
    'BrO3', 'IO3', 'IO4', 'PO3', 'PO4', 'P2O7', 'SiO3', 'AsO4', 'BO3', 'B4O7', 'AlO2',
    'Hg2', 'C2', 'N3',
}

SUBSCRIPT_DIGITS = ['₀', '₁', '₂', '₃', '₄', '₅', '₆', '₇', '₈', '₉']
SUPERSCRIPT_DIGITS = ['⁰', '¹', '²', '³', '⁴', '⁵', '⁶', '⁷', '⁸', '⁹']


class FormulaError(Exception):
    """Raised for invalid chemistry input."""

    def __init__(self, message: str, code: str = 'FORMULA_ERROR', details: Optional[Dict[str, Any]] = None):
        super().__init__(message)
        self.code = code
        self.details = details or {}


# ---------------------------------------------------------------------------
# Small utilities
# ---------------------------------------------------------------------------


def _has_own(mapping: Dict[str, Any], key: str) -> bool:
    return key in mapping


def _gcd(a: int, b: int) -> int:
    x = abs(int(round(a)))
    y = abs(int(round(b)))
    while y:
        x, y = y, x % y
    return x or 1


def _js_round(value: float) -> int:
    return int(math.floor(value + 0.5))


def _round9(value: Optional[float]) -> Optional[float]:
    if value is None:
        return None
    if not isinstance(value, (int, float)) or not math.isfinite(float(value)):
        return value
    value = float(value)
    sign = -1.0 if value < 0 else 1.0
    return sign * math.floor(abs(value) * 1e9 + 0.5) / 1e9


def _fmt(value: float, decimals: int = 4) -> str:
    """Fixed-decimal formatting with half-up rounding, trimming trailing zeros."""
    if not isinstance(value, (int, float)) or not math.isfinite(float(value)):
        return str(value)
    value = float(value)
    negative = value < 0
    scale = 10 ** decimals
    n = math.floor(abs(value) * scale + 0.5)
    int_part = n // scale
    frac = n % scale
    text = str(int_part)
    if decimals > 0:
        frac_text = str(frac).rjust(decimals, '0').rstrip('0')
        if frac_text:
            text += '.' + frac_text
    return ('-' if negative else '') + text


def _failure(tool: str, code: str, error: str, extra: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    result: Dict[str, Any] = {'ok': False, 'tool': tool, 'code': code, 'error': error}
    if extra:
        result.update(extra)
    return result


def _json_safe(value: Any) -> Any:
    if value is None:
        return None
    try:
        return json.loads(json.dumps(value, ensure_ascii=False))
    except (TypeError, ValueError):
        return str(value)


def _to_finite_number(value: Any, label: str, code: str = 'INVALID_VALUE') -> float:
    if isinstance(value, bool):
        raise FormulaError(f'{label} must be a finite number.', code)
    if isinstance(value, (int, float)) and math.isfinite(float(value)):
        return float(value)
    if isinstance(value, str) and value.strip() != '':
        try:
            number = float(value.strip())
            if math.isfinite(number):
                return number
        except ValueError:
            pass
    raise FormulaError(f'{label} must be a finite number.', code)


def _pick(mapping: Dict[str, Any], *keys: str) -> Any:
    for key in keys:
        if key in mapping and mapping[key] is not None:
            return mapping[key]
    return None


def _normalize_options(options: Optional[Dict[str, Any]] = None, input_data: Any = None) -> Dict[str, Any]:
    merged: Dict[str, Any] = {}
    if isinstance(options, dict):
        merged.update(options)
    if isinstance(input_data, dict):
        for key, value in input_data.items():
            if key in OPTION_KEYS and key not in merged:
                merged[key] = value
    elif input_data is not None and not isinstance(input_data, (str, list, tuple)):
        # Named tuple or similar object with attributes is not used by callers.
        pass
    raw_unit = _pick(merged, 'unit', 'defaultUnit', 'default_unit')
    unit = None if raw_unit in (None, '') else str(raw_unit)

    def number_or(value: Any, fallback: float) -> float:
        if value in (None, ''):
            return fallback
        try:
            number = float(value)
        except (TypeError, ValueError):
            return fallback
        return number if math.isfinite(number) else fallback

    def integer_or(value: Any, fallback: int) -> int:
        return max(1, _js_round(number_or(value, float(fallback))))

    def bool_or(value: Any, fallback: bool) -> bool:
        if value is None:
            return fallback
        if isinstance(value, bool):
            return value
        if isinstance(value, str):
            return value.lower() not in {'false', '0', 'no', 'off'}
        return bool(value)

    raw_molar = _pick(merged, 'molarMass', 'molar_mass')
    if raw_molar in (None, ''):
        molar_mass = None
    else:
        try:
            molar_mass = float(raw_molar)
        except (TypeError, ValueError):
            molar_mass = None
    return {
        'unit': unit,
        'tolerance': max(0.0, number_or(_pick(merged, 'tolerance', 'roundingTolerance', 'rounding_tolerance'), 0.05)),
        'maxMultiplier': integer_or(_pick(merged, 'maxMultiplier', 'max_multiplier'), 20),
        'allowApproximate': bool_or(_pick(merged, 'allowApproximate', 'allow_approximate'), False),
        'molarMass': molar_mass,
        'tolerancePercent': max(0.0, number_or(_pick(merged, 'tolerancePercent', 'tolerance_percent'), 2.0)),
        'maxDenominator': integer_or(_pick(merged, 'maxDenominator', 'max_denominator'), 4),
        'isotopeMasses': _pick(merged, 'isotopeMasses', 'isotope_masses'),
        'order': _pick(merged, 'order'),
    }


# ---------------------------------------------------------------------------
# Formula parsing
# ---------------------------------------------------------------------------


def _strip_latex_wrapper(text: str) -> str:
    out = str(text if text is not None else '').strip()
    if out.startswith('$') and out.endswith('$'):
        out = out[1:-1].strip()
    changed = True
    while changed:
        changed = False
        match = re.match(r'^\\(?:ce|pu|mathrm|text|mathbf|mathit)\{([\s\S]*)\}$', out)
        if match:
            out = match.group(1).strip()
            changed = True
    out = re.sub(r'\\cdot\b', '·', out)
    out = re.sub(r'\\cdots\b', '·', out)
    return out


def _resolve_element_symbol(token: Any) -> str:
    raw = str(token if token is not None else '').strip()
    if not raw:
        raise FormulaError('Element symbol is empty.', 'EMPTY_ELEMENT')
    if raw in ATOMIC_WEIGHTS:
        return raw
    lower = raw.lower()
    if lower in NAME_TO_SYMBOL:
        return NAME_TO_SYMBOL[lower]
    capped = raw[0].upper() + raw[1:].lower()
    if capped in ATOMIC_WEIGHTS:
        return capped
    raise FormulaError(f'Unknown element "{raw}".', 'UNKNOWN_ELEMENT', {'element': raw})


def _is_single_element_prefix(prefix: str) -> bool:
    stripped = re.sub(r'^\d+', '', str(prefix))
    return bool(re.fullmatch(r'[A-Z][a-z]?', stripped)) and stripped in ATOMIC_WEIGHTS


def _extract_charge(text: str) -> Tuple[str, int, bool]:
    s = text
    match = re.search(r'\^(?:\{(\d*)([+\-−])\}|(\d*)([+\-−]))$', s)
    if match:
        digits = match.group(1) if match.group(1) is not None else (match.group(3) or '')
        sign = 1 if (match.group(2) or match.group(4)) == '+' else -1
        charge = sign * (int(digits) if digits else 1)
        return s[:match.start()], charge, True
    match = re.search(r'\^\{\s*([+\-−])\s*(\d+)\s*\}$', s) or re.search(r'\^([+\-−])(\d+)$', s)
    if match:
        sign = 1 if match.group(1) == '+' else -1
        return s[:match.start()], sign * int(match.group(2)), True
    match = re.search(r'([+\-−])(\d+)$', s)
    if match:
        sign = 1 if match.group(1) == '+' else -1
        return s[:match.start()], sign * int(match.group(2)), True
    match = re.search(r'([+\-−])$', s)
    if match:
        sign = 1 if match.group(1) == '+' else -1
        body = s[:match.start()]
        magnitude = 1
        digits = re.match(r'^(.*?)(\d+)$', body)
        if digits and digits.group(1):
            prefix = digits.group(1)
            count = digits.group(2)
            full_known = (prefix + count) in COMMON_ION_FORMULAS or _is_single_element_prefix(prefix + count)
            charge_digits = False
            if not full_known:
                try_one = count[-1:]
                prefix_one = prefix + count[:-1]
                if prefix_one.endswith(')') or prefix_one.endswith(']'):
                    charge_digits = True
                    body = prefix_one
                    magnitude = int(try_one)
                elif _is_single_element_prefix(prefix_one) and try_one != '0':
                    charge_digits = True
                    body = prefix_one
                    magnitude = int(try_one)
                elif re.sub(r'^\d+', '', prefix_one) in COMMON_ION_FORMULAS and try_one != '0':
                    charge_digits = True
                    body = prefix_one
                    magnitude = int(try_one)
                elif len(count) >= 2:
                    last_two = count[-2:]
                    prefix_two = prefix + count[:-2]
                    if prefix_two.endswith(')') or prefix_two.endswith(']'):
                        charge_digits = True
                        body = prefix_two
                        magnitude = int(last_two)
                    elif _is_single_element_prefix(prefix_two) and last_two[0] != '0':
                        charge_digits = True
                        body = prefix_two
                        magnitude = int(last_two)
                    elif re.sub(r'^\d+', '', prefix_two) in COMMON_ION_FORMULAS and last_two[0] != '0':
                        charge_digits = True
                        body = prefix_two
                        magnitude = int(last_two)
            if not charge_digits:
                body = prefix + count
                magnitude = 1
        return body, sign * magnitude, True
    return s, 0, False


def _split_hydrate_components(body: str) -> List[str]:
    parts: List[str] = []
    depth = 0
    start = 0
    for index, ch in enumerate(body):
        if ch in '([':
            depth += 1
        elif ch in ')]':
            depth = max(0, depth - 1)
        elif depth == 0 and ch in '·⋅.*':
            parts.append(body[start:index])
            start = index + 1
    parts.append(body[start:])
    return parts


def _parse_group_string(text: str, options: Dict[str, Any], ctx: Dict[str, Any]) -> Dict[str, Any]:
    index = 0
    length = len(text)

    def read_number() -> Optional[int]:
        nonlocal index
        end = index
        while end < length and '0' <= text[end] <= '9':
            end += 1
        if end == index:
            return None
        value = int(text[index:end])
        index = end
        return value

    def parse_sequence(closing: Optional[str]) -> Dict[str, Any]:
        nonlocal index
        counts: Dict[str, Any] = {}

        def add(symbol: str, count: float) -> None:
            counts[symbol] = counts.get(symbol, 0) + count

        while index < length:
            ch = text[index]
            if closing:
                if ch == closing:
                    index += 1
                    return counts
                if ch in ')]':
                    raise FormulaError(f'Mismatched bracket "{ch}" in formula "{text}".', 'BRACKET_MISMATCH')
            elif ch in ')]':
                raise FormulaError(f'Unexpected "{ch}" in formula "{text}".', 'BRACKET_MISMATCH')

            if ch in '([':
                close = ')' if ch == '(' else ']'
                index += 1
                inner = parse_sequence(close)
                mult = read_number()
                m = 1 if mult is None else mult
                if m <= 0:
                    raise FormulaError('Group multiplier must be a positive integer.', 'INVALID_COUNT')
                for symbol, count in inner.items():
                    add(symbol, count * m)
                continue

            if ch == '^':
                rest = text[index:]
                iso = re.match(
                    r'\^\s*(?:\{\s*(\d+)\s*\}|(\d+))(?:\s*_\s*(?:\{\s*(\d+)\s*\}|(\d+)))?\s*([A-Z][a-z]?)',
                    rest,
                )
                if not iso:
                    raise FormulaError(f'Invalid isotope prefix in formula "{text}".', 'INVALID_ISOTOPE')
                mass_number = int(iso.group(1) or iso.group(2))
                symbol = iso.group(5)
                if symbol not in ATOMIC_WEIGHTS:
                    if len(symbol) == 2 and symbol[0] in ATOMIC_WEIGHTS:
                        symbol = symbol[0]
                    else:
                        raise FormulaError(f'Unknown element "{symbol}".', 'UNKNOWN_ELEMENT', {'element': symbol})
                index += iso.end()
                mult = read_number()
                m = 1 if mult is None else mult
                if m <= 0:
                    raise FormulaError('Isotope count must be a positive integer.', 'INVALID_COUNT')
                add(symbol, m)
                ctx['isotopes'].append({'element': symbol, 'mass_number': mass_number, 'count': m})
                source = options.get('isotopeMasses') or options.get('isotope_masses') or None
                custom = None
                if isinstance(source, dict):
                    custom = source.get(mass_number, source.get(str(mass_number)))
                if custom is not None:
                    try:
                        custom_value = float(custom)
                    except (TypeError, ValueError):
                        custom_value = None
                else:
                    custom_value = None
                if custom_value is not None and math.isfinite(custom_value):
                    ctx['customWeights'][symbol] = custom_value
                else:
                    ctx['warnings'].append(f'Isotope {mass_number}{symbol}: no isotope mass supplied; standard atomic weight used.')
                continue

            element_match = re.match(r'([A-Z][a-z]?)', text[index:])
            if element_match:
                symbol = element_match.group(1)
                if symbol not in ATOMIC_WEIGHTS:
                    if len(symbol) == 2 and symbol[0] in ATOMIC_WEIGHTS:
                        symbol = symbol[0]
                    else:
                        raise FormulaError(
                            f'Unknown element symbol "{symbol}" in formula "{text}".',
                            'UNKNOWN_ELEMENT',
                            {'element': symbol, 'position': index},
                        )
                index += len(symbol)
                mult = read_number()
                m = 1 if mult is None else mult
                if m <= 0:
                    raise FormulaError(f'Subscript for {symbol} must be a positive integer.', 'INVALID_COUNT')
                add(symbol, m)
                continue

            if ch.islower() and 'a' <= ch <= 'z':
                raise FormulaError(
                    f'Unexpected lowercase "{ch}" in formula "{text}".',
                    'INVALID_CHARACTER',
                    {'character': ch, 'position': index},
                )
            raise FormulaError(
                f'Unexpected character "{ch}" in formula "{text}".',
                'INVALID_CHARACTER',
                {'character': ch, 'position': index},
            )
        if closing:
            raise FormulaError(f'Missing closing "{closing}" in formula "{text}".', 'BRACKET_MISMATCH')
        return counts

    return parse_sequence(None)


def _weight_for(symbol: str, custom_weights: Optional[Dict[str, float]] = None) -> float:
    if custom_weights and symbol in custom_weights:
        return custom_weights[symbol]
    return ATOMIC_WEIGHTS[symbol]


def _mass_of_counts(counts: Dict[str, Any], custom_weights: Optional[Dict[str, float]] = None) -> float:
    total = 0.0
    for symbol, count in counts.items():
        total += count * _weight_for(symbol, custom_weights)
    return total


def _format_charge(charge: int) -> str:
    if not charge:
        return ''
    sign = '+' if charge > 0 else '-'
    magnitude = abs(charge)
    return f'^{sign}' if magnitude == 1 else f'^{magnitude}{sign}'


def _order_symbols(symbols: Sequence[str], mode: str = 'preserve') -> List[str]:
    unique: List[str] = []
    for symbol in symbols:
        if symbol not in unique:
            unique.append(symbol)
    if mode == 'hill':
        if 'C' in unique:
            rest = sorted(s for s in unique if s not in ('C', 'H'))
            return ['C'] + (['H'] if 'H' in unique else []) + rest
        return sorted(unique)
    if mode == 'empirical':
        if 'C' in unique and 'H' in unique:
            rest = sorted(s for s in unique if s not in ('C', 'H'))
            return ['C', 'H'] + rest
        return unique
    return unique


def format_formula(counts: Any, options: Optional[Dict[str, Any]] = None, order: Optional[str] = None) -> str:
    """Format a symbol -> count mapping as a molecular formula."""
    if not isinstance(counts, dict):
        raise FormulaError('format_formula expects a symbol-to-count dictionary.', 'INVALID_INPUT')
    clean: List[Tuple[str, Any]] = [(symbol, value) for symbol, value in counts.items() if value != 0]
    for symbol, value in clean:
        if symbol not in ATOMIC_WEIGHTS:
            raise FormulaError(f'Unknown element "{symbol}".', 'UNKNOWN_ELEMENT')
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)) or value < 0:
            raise FormulaError(f'Invalid count for {symbol}.', 'INVALID_COUNT')
        if abs(float(value) - round(float(value))) > 1e-9:
            raise FormulaError(f'Count for {symbol} must be a whole number.', 'INVALID_COUNT')
    count_map = {symbol: int(round(float(value))) for symbol, value in clean}
    mode = order or (options or {}).get('order') or 'preserve'
    ordered = _order_symbols(list(count_map.keys()), mode)
    return ''.join(symbol if count_map[symbol] == 1 else f'{symbol}{count_map[symbol]}' for symbol in ordered)


def format_formula_unicode(formula_or_counts: Any) -> str:
    """Typeset a formula with Unicode subscripts and superscript charges."""
    if isinstance(formula_or_counts, str):
        text = formula_or_counts
    else:
        text = format_formula(formula_or_counts)
    out: List[str] = []
    in_charge = False
    at_component_start = True
    for ch in text:
        if ch == '^':
            in_charge = True
            continue
        if in_charge:
            if '0' <= ch <= '9':
                out.append(SUPERSCRIPT_DIGITS[int(ch)])
                continue
            if ch == '+':
                out.append('⁺')
                continue
            if ch in '-−':
                out.append('⁻')
                continue
            in_charge = False
        if '0' <= ch <= '9':
            out.append(ch if at_component_start else SUBSCRIPT_DIGITS[int(ch)])
            continue
        out.append(ch)
        at_component_start = ch in '·⋅*'
    return ''.join(out)


def to_latex(formula: Any) -> str:
    return '\\ce{' + str(formula if formula is not None else '').strip() + '}'


def _percent_composition_from_counts(counts: Dict[str, Any], custom_weights: Optional[Dict[str, float]] = None) -> List[Dict[str, Any]]:
    total = _mass_of_counts(counts, custom_weights)
    if not (total > 0):
        return []
    result: List[Dict[str, Any]] = []
    for symbol, count in counts.items():
        mass = count * _weight_for(symbol, custom_weights)
        result.append({
            'symbol': symbol,
            'count': count,
            'mass': _round9(mass),
            'percent': _round9((mass / total) * 100),
        })
    return result


def _parse_formula_detailed(formula: Any, options: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    options = options or {}
    original = str(formula if formula is not None else '').strip()
    if not original:
        raise FormulaError('Enter a chemical formula.', 'EMPTY_FORMULA')
    cleaned = re.sub(r'\s+', '', _strip_latex_wrapper(original))
    if not cleaned:
        raise FormulaError('Enter a chemical formula.', 'EMPTY_FORMULA')

    phases: List[str] = []

    def strip_phase(match: re.Match) -> str:
        phases.append(match.group(1))
        return ''

    cleaned = re.sub(r'\((s|l|g|aq|cr|am)\)', strip_phase, cleaned)
    if not cleaned:
        raise FormulaError('Enter a chemical formula.', 'EMPTY_FORMULA')

    body, charge, _explicit = _extract_charge(cleaned)
    if not body:
        raise FormulaError('Enter a chemical formula.', 'EMPTY_FORMULA')

    parts = _split_hydrate_components(body)
    ctx: Dict[str, Any] = {'isotopes': [], 'warnings': [], 'customWeights': {}}
    totals: Dict[str, Any] = {}
    components: List[Dict[str, Any]] = []

    for raw_part in parts:
        if not raw_part:
            raise FormulaError(f'Empty component in formula "{original}".', 'INVALID_FORMULA')
        part = raw_part
        multiplier = 1
        mult_match = re.match(r'^(\d+)(?=[A-Z(\[^])', part)
        if mult_match:
            multiplier = int(mult_match.group(1))
            part = part[mult_match.end():]
        if not part:
            raise FormulaError(f'Empty component in formula "{original}".', 'INVALID_FORMULA')
        counts = _parse_group_string(part, options, ctx)
        if not counts:
            raise FormulaError(f'No elements found in component "{part}".', 'INVALID_FORMULA')
        for symbol, count in counts.items():
            totals[symbol] = totals.get(symbol, 0) + count * multiplier
        base_mass = _mass_of_counts(counts, ctx['customWeights'])
        components.append({
            'formula': part,
            'multiplier': multiplier,
            'counts': counts,
            'mass': base_mass * multiplier,
        })

    molar_mass_value = _mass_of_counts(totals, ctx['customWeights'])
    canonical = re.sub(r'[.⋅*]', '·', body) + _format_charge(charge)

    hydrate = None
    if len(components) > 1:
        def is_water(component: Dict[str, Any]) -> bool:
            keys = list(component['counts'].keys())
            return len(keys) == 2 and component['counts'].get('H') == 2 and component['counts'].get('O') == 1

        water_components = [c for c in components if is_water(c)]
        salt_components = [c for c in components if not is_water(c)]
        water_mass = sum(c['mass'] for c in water_components)
        hydrate = {
            'components': [
                {'formula': c['formula'], 'multiplier': c['multiplier'], 'molar_mass': _round9(c['mass'])}
                for c in components
            ],
            'anhydrous_formula': format_formula(salt_components[0]['counts'], order='preserve') if salt_components else None,
            'salt_coefficient': salt_components[0]['multiplier'] if salt_components else None,
            'water_coefficient': sum(c['multiplier'] for c in water_components),
            'water_mass': _round9(water_mass),
            'water_percent': _round9((water_mass / molar_mass_value) * 100),
        }

    return {
        'input': original,
        'formula': cleaned,
        'formula_canonical': canonical,
        'counts': totals,
        'charge': charge,
        'phases': phases,
        'molar_mass': molar_mass_value,
        'components': components,
        'hydrate': hydrate,
        'isotopes': ctx['isotopes'],
        'warnings': ctx['warnings'],
        'customWeights': ctx['customWeights'],
    }


def analyze_formula(formula: Any, options: Optional[Dict[str, Any]] = None, **kwargs: Any) -> Dict[str, Any]:
    """Full formula analysis as a JSON-ready result dictionary."""
    try:
        opts = _normalize_options({**(options or {}), **kwargs}, formula)
        info = _parse_formula_detailed(formula, opts)
        count_text = ' '.join(f'{symbol}{count}' for symbol, count in info['counts'].items())
        mass_terms = ' + '.join(
            (f'{symbol} {_fmt(_weight_for(symbol, info["customWeights"]), 5)}'
             if count == 1 else
             f'{count} × {symbol} {_fmt(_weight_for(symbol, info["customWeights"]), 5)}')
            for symbol, count in info['counts'].items()
        )
        steps = [
            {
                'rule': 'Parse formula',
                'detail': f"{info['formula_canonical']} → {count_text}" + (
                    f" (charge {'+' if info['charge'] > 0 else ''}{info['charge']})" if info['charge'] else ''
                ),
            },
            {'rule': 'Atomic weights', 'detail': mass_terms},
            {'rule': 'Molar mass', 'detail': f"Total = {_fmt(info['molar_mass'], 4)} g/mol"},
        ]
        return {
            'ok': True,
            'tool': 'analyze_formula',
            'input': formula,
            'formula': info['formula_canonical'],
            'input_formula': info['formula'],
            'formula_canonical': info['formula_canonical'],
            'formula_unicode': format_formula_unicode(info['formula_canonical']),
            'counts': dict(info['counts']),
            'elements': dict(info['counts']),
            'charge': info['charge'],
            'phases': list(info['phases']),
            'molar_mass': _round9(info['molar_mass']),
            'percent_composition': _percent_composition_from_counts(info['counts'], info['customWeights']),
            'hydrate': info['hydrate'],
            'isotopes': info['isotopes'],
            'warnings': list(info['warnings']),
            'steps': steps,
            'summary': f"Molar mass of {info['formula_canonical']} is {_fmt(info['molar_mass'], 4)} g/mol.",
            'latex': f"\\ce{{{info['formula_canonical']}}}",
        }
    except FormulaError as error:
        return _failure('analyze_formula', error.code, str(error), error.details)
    except Exception as error:  # pragma: no cover - defensive
        return _failure('analyze_formula', 'FORMULA_ERROR', str(error))


def parse_formula(formula: Any, options: Optional[Dict[str, Any]] = None, **kwargs: Any) -> Dict[str, Any]:
    """Alias of analyze_formula for callers that used the older chemistry naming."""
    return analyze_formula(formula, options, **kwargs)


def molar_mass(formula: Any, options: Optional[Dict[str, Any]] = None, **kwargs: Any) -> float:
    """Molar mass in g/mol; raises FormulaError on invalid input."""
    opts = _normalize_options({**(options or {}), **kwargs}, formula)
    info = _parse_formula_detailed(formula, opts)
    return _round9(info['molar_mass'])


def percent_composition(formula: Any, options: Optional[Dict[str, Any]] = None, **kwargs: Any) -> List[Dict[str, Any]]:
    """Percent composition by mass; raises FormulaError on invalid input."""
    opts = _normalize_options({**(options or {}), **kwargs}, formula)
    info = _parse_formula_detailed(formula, opts)
    return _percent_composition_from_counts(info['counts'], info['customWeights'])


# ---------------------------------------------------------------------------
# Composition input normalisation
# ---------------------------------------------------------------------------


def _normalize_unit_token(unit: Any) -> Optional[str]:
    if unit is None or unit == '':
        return None
    raw = str(unit).strip()
    key = '%' if raw == '%' else raw.lower()
    return key if key in UNIT_INFO else None


def _parse_quantity_text(text: Any) -> Tuple[float, Optional[str]]:
    raw = str(text if text is not None else '').strip()
    match = re.fullmatch(r'([+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)\s*([A-Za-z%µμ]*)', raw)
    if not match:
        raise FormulaError(f'Could not read the quantity "{raw}".', 'INVALID_INPUT')
    try:
        value = float(match.group(1))
    except ValueError:
        raise FormulaError(f'Could not read the quantity "{raw}".', 'INVALID_INPUT')
    if not math.isfinite(value):
        raise FormulaError(f'Could not read the quantity "{raw}".', 'INVALID_INPUT')
    raw_unit = match.group(2) or ''
    unit = _normalize_unit_token(raw_unit) if raw_unit else None
    if raw_unit and unit is None:
        raise FormulaError(
            f'Unknown unit "{raw_unit}". Use %, g, mg, kg, mol, mmol or µmol.',
            'UNKNOWN_UNIT',
            {'unit': raw_unit},
        )
    return value, unit


def _parse_composition_token(token: Any) -> Dict[str, Any]:
    s = str(token if token is not None else '').strip().replace('−', '-')
    if not s:
        return {}
    match = re.match(r'^([A-Za-z][A-Za-z]*)\s*[:=]\s*(.+)$', s)
    if match:
        symbol = _resolve_element_symbol(match.group(1))
        value, unit = _parse_quantity_text(match.group(2))
        return {'symbol': symbol, 'value': value, 'unit': unit}
    match = re.match(r'^([A-Za-z][A-Za-z]*)\s+([+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?.*)$', s)
    if match:
        symbol = _resolve_element_symbol(match.group(1))
        value, unit = _parse_quantity_text(match.group(2))
        return {'symbol': symbol, 'value': value, 'unit': unit}
    match = re.match(
        r'^([+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)\s*([A-Za-z%µμ]*)\s*(?:of\s+)?([A-Za-z][A-Za-z]*)$',
        s,
    )
    if match:
        value, unit = _parse_quantity_text(f'{match.group(1)} {match.group(2)}'.strip())
        symbol = _resolve_element_symbol(match.group(3))
        return {'symbol': symbol, 'value': value, 'unit': unit}
    raise FormulaError(
        f'Could not read the composition entry "{s}". Use forms like "C 40.0%" or "40.0% C".',
        'INVALID_INPUT',
    )


def _parse_composition_text(text: Any) -> List[Dict[str, Any]]:
    raw = str(text if text is not None else '').strip()
    if not raw:
        raise FormulaError('Enter a composition.', 'EMPTY_INPUT')
    chunks = [chunk.strip() for chunk in re.split(r'[,;\n]+', raw) if chunk.strip()]
    if len(chunks) > 1:
        return [_parse_composition_token(chunk) for chunk in chunks]
    cleaned = raw.replace('−', '-')
    pattern = re.compile(
        r'([A-Za-z][A-Za-z]*)\s*[:=]?\s*([+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)\s*([A-Za-z%µμ]*)'
    )
    entries: List[Dict[str, Any]] = []
    consumed = 0
    for match in pattern.finditer(cleaned):
        gap = cleaned[consumed:match.start()].strip()
        if gap and not re.fullmatch(r'[,;\s]+', gap):
            break
        symbol = _resolve_element_symbol(match.group(1))
        unit_raw = match.group(3) or ''
        unit = _normalize_unit_token(unit_raw) if unit_raw else None
        if unit_raw and unit is None:
            raise FormulaError(
                f'Unknown unit "{unit_raw}". Use %, g, mg, kg, mol, mmol or µmol.',
                'UNKNOWN_UNIT',
                {'unit': unit_raw},
            )
        entries.append({'symbol': symbol, 'value': float(match.group(2)), 'unit': unit})
        consumed = match.end()
    if len(entries) > 1 and cleaned[consumed:].strip() == '':
        return entries
    return [_parse_composition_token(raw)]


def _entries_from_array(array: Sequence[Any]) -> List[Dict[str, Any]]:
    entries: List[Dict[str, Any]] = []
    for item in array:
        if isinstance(item, (list, tuple)):
            if len(item) < 2:
                raise FormulaError('Each composition row needs an element and a value.', 'INVALID_INPUT')
            symbol = _resolve_element_symbol(item[0])
            value = _to_finite_number(item[1], f'Value for {symbol}')
            unit = _normalize_unit_token(item[2]) if len(item) > 2 else None
            if len(item) > 2 and item[2] not in (None, '') and unit is None:
                raise FormulaError(f'Unknown unit "{item[2]}".', 'UNKNOWN_UNIT', {'unit': item[2]})
            entries.append({'symbol': symbol, 'value': value, 'unit': unit})
        elif isinstance(item, dict):
            name = item.get('element', item.get('symbol', item.get('name')))
            if name is None:
                raise FormulaError('Each composition row needs an element.', 'INVALID_INPUT')
            symbol = _resolve_element_symbol(name)
            unit = _normalize_unit_token(item.get('unit'))
            if 'value' in item:
                value = _to_finite_number(item['value'], f'Value for {symbol}')
            elif 'amount' in item:
                value = _to_finite_number(item['amount'], f'Value for {symbol}')
            elif 'mass' in item:
                value = _to_finite_number(item['mass'], f'Mass for {symbol}')
                unit = unit or 'g'
            elif 'percent' in item or 'percentage' in item:
                value = _to_finite_number(item.get('percent', item.get('percentage')), f'Percent for {symbol}')
                unit = unit or '%'
            elif 'moles' in item:
                value = _to_finite_number(item['moles'], f'Moles for {symbol}')
                unit = unit or 'mol'
            else:
                raise FormulaError(f'No value supplied for {symbol}.', 'INVALID_INPUT')
            if 'unit' in item and item['unit'] is not None and _normalize_unit_token(item['unit']) is None:
                raise FormulaError(f'Unknown unit "{item["unit"]}".', 'UNKNOWN_UNIT', {'unit': item['unit']})
            entries.append({'symbol': symbol, 'value': value, 'unit': unit})
        else:
            raise FormulaError('Composition rows must be pairs or objects.', 'INVALID_INPUT')
    return entries


def _entries_from_object(obj: Dict[str, Any], default_unit: Optional[str] = None) -> List[Dict[str, Any]]:
    entries: List[Dict[str, Any]] = []
    for key, raw_value in obj.items():
        if key in OPTION_KEYS:
            continue
        symbol = _resolve_element_symbol(key)
        if isinstance(raw_value, dict):
            unit = _normalize_unit_token(raw_value.get('unit', default_unit))
            if 'value' in raw_value:
                value = _to_finite_number(raw_value['value'], f'Value for {symbol}')
            elif 'percent' in raw_value:
                value = _to_finite_number(raw_value['percent'], f'Percent for {symbol}')
                unit = unit or '%'
            elif 'mass' in raw_value:
                value = _to_finite_number(raw_value['mass'], f'Mass for {symbol}')
                unit = unit or 'g'
            elif 'moles' in raw_value:
                value = _to_finite_number(raw_value['moles'], f'Moles for {symbol}')
                unit = unit or 'mol'
            else:
                raise FormulaError(f'No value supplied for {symbol}.', 'INVALID_INPUT')
            entries.append({'symbol': symbol, 'value': value, 'unit': unit})
        else:
            entries.append({
                'symbol': symbol,
                'value': _to_finite_number(raw_value, f'Value for {symbol}'),
                'unit': _normalize_unit_token(default_unit),
            })
    return entries


def _normalize_composition_input(input_data: Any, options: Dict[str, Any], depth: int = 0) -> Dict[str, Any]:
    if depth > 4:
        raise FormulaError('Composition input is nested too deeply.', 'INVALID_INPUT')
    raw_entries: List[Dict[str, Any]] = []
    default_unit = options.get('unit') or None
    echo = input_data

    if isinstance(input_data, str):
        trimmed = input_data.strip()
        if not trimmed:
            raise FormulaError('Enter a composition.', 'EMPTY_INPUT')
        if trimmed.startswith('{') or trimmed.startswith('['):
            try:
                parsed = json.loads(trimmed)
            except ValueError:
                raise FormulaError('Could not parse the JSON composition input.', 'INVALID_INPUT')
            return _normalize_composition_input(parsed, options, depth + 1)
        raw_entries = _parse_composition_text(trimmed)
    elif isinstance(input_data, (list, tuple)):
        raw_entries = _entries_from_array(input_data)
    elif isinstance(input_data, dict):
        embedded_unit = _normalize_unit_token(input_data.get('unit'))
        if embedded_unit and not default_unit:
            default_unit = embedded_unit
        if 'composition' in input_data:
            child_options = {**options, 'unit': default_unit}
            return _normalize_composition_input(input_data['composition'], child_options, depth + 1)
        if 'elements' in input_data and 'elements' not in ATOMIC_WEIGHTS:
            child_options = {**options, 'unit': default_unit}
            return _normalize_composition_input(input_data['elements'], child_options, depth + 1)
        if isinstance(input_data.get('percent'), dict):
            raw_entries = _entries_from_object(input_data['percent'], '%')
        elif isinstance(input_data.get('mass_percent'), dict):
            raw_entries = _entries_from_object(input_data['mass_percent'], '%')
        elif isinstance(input_data.get('masses'), dict):
            raw_entries = _entries_from_object(input_data['masses'], default_unit or 'g')
        elif isinstance(input_data.get('moles'), dict):
            raw_entries = _entries_from_object(input_data['moles'], default_unit or 'mol')
        else:
            raw_entries = _entries_from_object(input_data, default_unit)
    else:
        raise FormulaError('Supply a composition object, array or text.', 'INVALID_INPUT')

    if not raw_entries:
        raise FormulaError('No elements were supplied.', 'EMPTY_INPUT')

    explicit_units = [entry['unit'] for entry in raw_entries if entry.get('unit') is not None]
    explicit_dims = {UNIT_INFO[unit]['dimension'] for unit in explicit_units}
    if len(explicit_dims) > 1:
        raise FormulaError('Composition entries mix incompatible units. Use one of percent, mass or moles.', 'MIXED_UNITS')

    chosen_dimension: Optional[str] = None
    chosen_unit: Optional[str] = None
    if default_unit:
        if default_unit not in UNIT_INFO:
            raise FormulaError(f'Unknown unit "{default_unit}".', 'UNKNOWN_UNIT', {'unit': default_unit})
        chosen_dimension = UNIT_INFO[default_unit]['dimension']
        chosen_unit = default_unit
        if len(explicit_dims) == 1 and chosen_dimension not in explicit_dims:
            raise FormulaError('The default unit conflicts with the units written in the composition.', 'MIXED_UNITS')
    elif explicit_units:
        chosen_unit = explicit_units[0]
        chosen_dimension = UNIT_INFO[chosen_unit]['dimension']
    else:
        total = sum(float(entry['value']) for entry in raw_entries)
        chosen_dimension = 'percent' if 95 <= total <= 105 else 'mass'
        chosen_unit = '%' if chosen_dimension == 'percent' else 'g'

    entries: List[Dict[str, Any]] = []
    for entry in raw_entries:
        unit = entry.get('unit') or chosen_unit
        info = UNIT_INFO[unit]
        if info['dimension'] != chosen_dimension:
            raise FormulaError('Composition entries mix incompatible units. Use one of percent, mass or moles.', 'MIXED_UNITS')
        entries.append({
            'symbol': entry['symbol'],
            'value': entry['value'],
            'unit': unit,
            'dimension': info['dimension'],
            'factor': info['factor'],
        })

    warnings: List[str] = []
    if chosen_dimension == 'percent':
        total = sum(float(entry['value']) for entry in entries)
        if abs(total - 100) > 0.5:
            warnings.append(f'Percentages sum to {_fmt(total, 2)}%, not 100%; the ratio between elements is unchanged.')

    return {'entries': entries, 'dimension': chosen_dimension, 'unit': chosen_unit, 'warnings': warnings, 'echo': echo}


# ---------------------------------------------------------------------------
# Ratio to formula
# ---------------------------------------------------------------------------


def _find_multiplier(ratios: Sequence[float], tolerance: float, max_multiplier: int) -> Dict[str, Any]:
    best: Optional[Dict[str, Any]] = None
    for k in range(1, max_multiplier + 1):
        scaled = [r * k for r in ratios]
        rounded = [_js_round(v) for v in scaled]
        if any(v < 1 for v in rounded):
            continue
        max_deviation = max(abs(value - rounded[index]) for index, value in enumerate(scaled)) if scaled else 0.0
        if best is None or max_deviation < best['maxDeviation']:
            best = {'k': k, 'scaled': scaled, 'rounded': rounded, 'maxDeviation': max_deviation}
        if max_deviation <= tolerance + 1e-9:
            return {'ok': True, 'k': k, 'scaled': scaled, 'rounded': rounded, 'maxDeviation': max_deviation}
    if best is None:
        return {'ok': False, 'k': 1, 'scaled': [], 'rounded': [], 'maxDeviation': float('inf')}
    return {'ok': False, 'k': best['k'], 'scaled': best['scaled'], 'rounded': best['rounded'], 'maxDeviation': best['maxDeviation']}


def _build_empirical_result(
    entries: List[Dict[str, Any]],
    dimension: str,
    tolerance: float,
    max_multiplier: int,
    allow_approximate: bool,
    options: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    options = options or {}
    aggregated: Dict[str, Dict[str, Any]] = {}
    for entry in entries:
        base_value = entry['value'] * entry['factor'] if entry['dimension'] in ('mole', 'mass') else entry['value']
        if not (base_value > 0) or not math.isfinite(base_value):
            raise FormulaError(
                f"Amount for {entry['symbol']} must be a positive number.",
                'INVALID_VALUE',
                {'element': entry['symbol']},
            )
        if entry['symbol'] not in aggregated:
            aggregated[entry['symbol']] = {
                'symbol': entry['symbol'],
                'value': base_value,
                'unit': '%' if entry['dimension'] == 'percent' else ('g' if entry['dimension'] == 'mass' else 'mol'),
                'dimension': entry['dimension'],
            }
        else:
            aggregated[entry['symbol']]['value'] += base_value
    data = list(aggregated.values())
    symbols = [d['symbol'] for d in data]
    moles = [d['value'] if d['dimension'] == 'mole' else d['value'] / ATOMIC_WEIGHTS[d['symbol']] for d in data]
    if any(not (n > 0) for n in moles):
        raise FormulaError('Every amount must be positive.', 'INVALID_VALUE')
    min_moles = min(moles)
    raw_ratios = [n / min_moles for n in moles]
    ratio_result = _find_multiplier(raw_ratios, tolerance, max_multiplier)

    if not ratio_result['ok'] and not allow_approximate:
        nearest_counts: Dict[str, Any] = {}
        rounded = ratio_result['rounded']
        if symbols and len(rounded) == len(symbols):
            g = 0
            for value in rounded:
                g = _gcd(g, value)
            for index, symbol in enumerate(symbols):
                nearest_counts[symbol] = rounded[index] / (g or 1)
        nearest_formula = format_formula(nearest_counts, order='empirical') if nearest_counts else None
        g_round = 0
        for value in rounded:
            g_round = _gcd(g_round, value)
        nearest_multiplier = ratio_result['k'] / (g_round or 1)
        nearest_multiplier = int(nearest_multiplier) if abs(nearest_multiplier - round(nearest_multiplier)) < 1e-9 else nearest_multiplier
        return _failure(
            'empirical_formula',
            'NO_INTEGER_RATIO',
            f'No whole-number ratio is within ±{_fmt(tolerance, 3)} up to a multiplier of {max_multiplier}. Increase the tolerance or check the data.',
            {
                'mode': dimension,
                'ratios': {symbol: _round9(raw_ratios[i]) for i, symbol in enumerate(symbols)},
                'nearest_multiplier': nearest_multiplier,
                'nearest_formula': nearest_formula,
                'rounding_max_deviation': _round9(ratio_result['maxDeviation']),
                'tolerance': tolerance,
                'max_multiplier': max_multiplier,
            },
        )

    if not ratio_result['ok'] and allow_approximate and not ratio_result['rounded']:
        raise FormulaError('No candidate formula could be approximated.', 'NO_INTEGER_RATIO')
    g = 0
    for value in ratio_result['rounded']:
        g = _gcd(g, value)
    reduced = [int(round(value / g)) for value in ratio_result['rounded']]
    scale_factor = ratio_result['k'] / (g or 1)
    count_map = {symbol: reduced[index] for index, symbol in enumerate(symbols)}
    ordered_symbols = _order_symbols(symbols, 'empirical')
    ordered_counts = {symbol: count_map[symbol] for symbol in ordered_symbols}
    formula = format_formula(ordered_counts, order='preserve')
    empirical_mass = _mass_of_counts(ordered_counts)

    element_data: List[Dict[str, Any]] = []
    for symbol in ordered_symbols:
        index = symbols.index(symbol)
        element_data.append({
            'symbol': symbol,
            'input_value': _round9(data[index]['value']),
            'input_unit': data[index]['unit'],
            'moles': _round9(moles[index]),
            'ratio': _round9(raw_ratios[index]),
            'count': count_map[symbol],
        })

    steps: List[Dict[str, str]] = []
    amount_details: List[str] = []
    for d in data:
        n = d['value'] if d['dimension'] == 'mole' else d['value'] / ATOMIC_WEIGHTS[d['symbol']]
        weight = ATOMIC_WEIGHTS[d['symbol']]
        if d['dimension'] == 'percent':
            amount_details.append(f"{d['symbol']}: {_fmt(d['value'], 4)}% ÷ {weight} g/mol = {_fmt(n, 4)} mol (per 100 g)")
        elif d['dimension'] == 'mass':
            amount_details.append(f"{d['symbol']}: {_fmt(d['value'], 4)} g ÷ {weight} g/mol = {_fmt(n, 4)} mol")
        else:
            amount_details.append(f"{d['symbol']}: {_fmt(d['value'], 4)} mol")
    steps.append({'rule': 'Convert to amount', 'detail': '; '.join(amount_details)})
    steps.append({
        'rule': 'Divide by the smallest amount',
        'detail': ' : '.join(f'{symbol} {_fmt(raw_ratios[index], 4)}' for index, symbol in enumerate(symbols)),
    })
    scaled_detail = ' '.join(f'{symbol}{ratio_result["rounded"][index]}' for index, symbol in enumerate(symbols))
    steps.append({
        'rule': 'Clear fractions',
        'detail': f'Multiply by {ratio_result["k"]} → {scaled_detail} (largest deviation {_fmt(ratio_result["maxDeviation"], 4)} ≤ {_fmt(tolerance, 3)})',
    })
    if g > 1:
        steps.append({'rule': 'Reduce by common factor', 'detail': f'Divide all counts by {g}.'})
    steps.append({
        'rule': 'Empirical formula',
        'detail': f'{formula} (formula mass {_fmt(empirical_mass, 3)} g/mol)',
    })

    warnings: List[str] = []
    if ratio_result['maxDeviation'] > 1e-6:
        warnings.append(f'Rounded mole ratios to whole numbers (largest deviation {_fmt(ratio_result["maxDeviation"], 4)}).')
    if not ratio_result['ok']:
        warnings.append('Approximate formula returned because allowApproximate is enabled.')

    return {
        'ok': True,
        'tool': 'empirical_formula',
        'input': options.get('echo'),
        'mode': dimension,
        'empirical_formula': formula,
        'formula': formula,
        'formula_unicode': format_formula_unicode(formula),
        'counts': ordered_counts,
        'elements': dict(ordered_counts),
        'element_data': element_data,
        'empirical_mass': _round9(empirical_mass),
        'molar_mass': _round9(empirical_mass),
        'percent_composition': _percent_composition_from_counts(ordered_counts),
        'multiplier': _round9(scale_factor),
        'approximate': not ratio_result['ok'],
        'rounding': {
            'tolerance': tolerance,
            'max_multiplier': max_multiplier,
            'scale': ratio_result['k'],
            'max_deviation': _round9(ratio_result['maxDeviation']),
            'reduced_by': g,
        },
        'steps': steps,
        'warnings': warnings,
        'summary': f'Empirical formula: {formula}',
        'latex': f'\\ce{{{formula}}}',
    }


def empirical_formula(input_data: Any = None, options: Optional[Dict[str, Any]] = None, **kwargs: Any) -> Dict[str, Any]:
    """Determine an empirical formula from percent composition, masses or moles.

    Composition data may be passed positionally or as keyword arguments, for
    example ``empirical_formula(C=40.0, H=6.7, O=53.3, unit='%')``.
    """
    try:
        if input_data is None and kwargs:
            input_data = dict(kwargs)
        opts = _normalize_options({**(options or {}), **kwargs}, input_data)
        normalized = _normalize_composition_input(input_data, opts)
        result = _build_empirical_result(
            normalized['entries'],
            normalized['dimension'],
            opts['tolerance'],
            opts['maxMultiplier'],
            opts['allowApproximate'],
            {'echo': _json_safe(input_data)},
        )
        if result.get('ok'):
            result['warnings'] = list(normalized['warnings']) + list(result.get('warnings') or [])
        return result
    except FormulaError as error:
        return _failure('empirical_formula', error.code, str(error), error.details)
    except Exception as error:  # pragma: no cover - defensive
        return _failure('empirical_formula', 'EMPIRICAL_ERROR', str(error))


# ---------------------------------------------------------------------------
# Molecular formula
# ---------------------------------------------------------------------------


def _reduce_counts(counts: Dict[str, Any]) -> Dict[str, Any]:
    g = 0
    for value in counts.values():
        g = _gcd(g, value)
    if not g:
        g = 1
    return {symbol: int(round(count / g)) for symbol, count in counts.items()}


def molecular_formula(
    input_data: Any = None,
    molar_mass: Any = None,
    options: Optional[Dict[str, Any]] = None,
    **kwargs: Any,
) -> Dict[str, Any]:
    """Molecular formula from an empirical formula (or composition) and molar mass."""
    try:
        if input_data is None and kwargs:
            input_data = dict(kwargs)
        supplied_options: Dict[str, Any] = {}
        if options:
            supplied_options.update(options)
        supplied_options.update(kwargs)
        if isinstance(molar_mass, dict) and options is None:
            supplied_options = {**molar_mass, **supplied_options}
            molar_mass = None
        if molar_mass is None:
            molar_mass = _pick(supplied_options, 'molarMass', 'molar_mass')
        opts = _normalize_options(supplied_options, input_data)
        molar_mass_value: Optional[float] = None
        if molar_mass is not None:
            try:
                molar_mass_value = float(molar_mass)
            except (TypeError, ValueError):
                molar_mass_value = None
        if molar_mass_value is None and isinstance(input_data, dict):
            raw = input_data.get('molarMass', input_data.get('molar_mass'))
            if raw not in (None, ''):
                molar_mass_value = float(raw)

        source = input_data
        if isinstance(source, dict):
            empirical_text = source.get('empirical_formula', source.get('empiricalFormula'))
            if empirical_text is not None:
                source = empirical_text

        empirical_counts: Dict[str, Any]
        empirical_formula_text: str
        empirical_mass: float
        empirical_charge = 0
        is_hydrate = False
        composition_steps: List[Dict[str, str]] = []
        composition_warnings: List[str] = []
        mode = 'formula'

        if isinstance(source, str):
            text = source.strip()
            if not text:
                raise FormulaError('Enter an empirical formula or a composition.', 'EMPTY_FORMULA')
            if molar_mass_value is None:
                embedded = re.match(
                    r'^(.+?)[,;\s]\s*([0-9]+(?:\.[0-9]+)?)\s*(?:g\s*/\s*mol|g\s*mol\s*\^?\s*[-−]?\s*1?)?$',
                    text,
                )
                if embedded and re.search(r'[A-Za-z]', embedded.group(1)):
                    text = embedded.group(1).strip()
                    molar_mass_value = float(embedded.group(2))
            info = _parse_formula_detailed(text, opts)
            if info['hydrate']:
                is_hydrate = True
                empirical_counts = dict(info['counts'])
                empirical_formula_text = info['formula_canonical']
            else:
                empirical_counts = _reduce_counts(info['counts'])
                empirical_formula_text = format_formula(empirical_counts, order='empirical')
            empirical_charge = info['charge']
            empirical_mass = _mass_of_counts(empirical_counts, info['customWeights'])
            mode = 'formula'
            composition_warnings = list(info['warnings'])
        elif isinstance(source, (dict, list, tuple)):
            emp = empirical_formula(source, opts)
            if not emp.get('ok'):
                return _failure('molecular_formula', emp.get('code', 'EMPIRICAL_ERROR'), emp.get('error', ''), emp)
            empirical_counts = dict(emp['counts'])
            empirical_formula_text = emp['empirical_formula']
            empirical_mass = emp['empirical_mass']
            composition_steps = list(emp.get('steps') or [])
            composition_warnings = list(emp.get('warnings') or [])
            mode = emp['mode']
        else:
            raise FormulaError('Supply an empirical formula string or a composition.', 'INVALID_INPUT')

        if molar_mass_value is None:
            return _failure(
                'molecular_formula',
                'MOLAR_MASS_REQUIRED',
                'A molar mass in g/mol is required to find the molecular formula.',
                {'empirical_formula': empirical_formula_text, 'empirical_mass': _round9(empirical_mass)},
            )
        if not (molar_mass_value > 0) or not math.isfinite(molar_mass_value):
            raise FormulaError('Molar mass must be a positive number.', 'INVALID_MOLAR_MASS')
        if not (empirical_mass > 0):
            raise FormulaError('Empirical formula mass is zero.', 'INVALID_FORMULA')
        if is_hydrate and _js_round(molar_mass_value / empirical_mass) != 1:
            return _failure(
                'molecular_formula',
                'HYDRATE_SCALING_UNSUPPORTED',
                'Scaling a hydrate to a larger molecular formula is not supported; supply the hydrate formula with its molar mass.',
                {
                    'empirical_formula': empirical_formula_text,
                    'empirical_mass': _round9(empirical_mass),
                    'molar_mass': molar_mass_value,
                },
            )

        ratio = molar_mass_value / empirical_mass
        multiplier = _js_round(ratio)
        if multiplier < 1:
            return _failure(
                'molecular_formula',
                'MOLAR_MASS_TOO_SMALL',
                f'The molar mass {_fmt(molar_mass_value, 3)} g/mol is smaller than the empirical formula mass {_fmt(empirical_mass, 3)} g/mol.',
                {
                    'empirical_formula': empirical_formula_text,
                    'empirical_mass': _round9(empirical_mass),
                    'molar_mass': molar_mass_value,
                },
            )
        formula_mass = multiplier * empirical_mass
        deviation = abs(molar_mass_value - formula_mass)
        deviation_percent = (deviation / molar_mass_value) * 100
        tolerance_percent = opts['tolerancePercent']

        molecular_counts = {symbol: count * multiplier for symbol, count in empirical_counts.items()}
        molecular_formula_text = (
            empirical_formula_text if is_hydrate else format_formula(molecular_counts, order='empirical')
        )

        if empirical_charge != 0:
            if multiplier != 1:
                return _failure(
                    'molecular_formula',
                    'CHARGE_SCALING_UNSUPPORTED',
                    'Scaling a charged empirical formula is ambiguous; supply a neutral formula or multiplier 1.',
                    {
                        'empirical_formula': empirical_formula_text,
                        'empirical_mass': _round9(empirical_mass),
                        'molar_mass': molar_mass_value,
                    },
                )
            molecular_formula_text += _format_charge(empirical_charge)

        if deviation_percent > tolerance_percent and not opts['allowApproximate']:
            return _failure(
                'molecular_formula',
                'MOLAR_MASS_MISMATCH',
                f'The molar mass {_fmt(molar_mass_value, 3)} g/mol is not close to a whole-number multiple of {empirical_formula_text} ({_fmt(empirical_mass, 3)} g/mol). Nearest is {multiplier} × ({_fmt(formula_mass, 3)} g/mol, {_fmt(deviation_percent, 2)}% away).',
                {
                    'empirical_formula': empirical_formula_text,
                    'empirical_mass': _round9(empirical_mass),
                    'molar_mass': molar_mass_value,
                    'nearest_multiplier': multiplier,
                    'nearest_formula': format_formula(molecular_counts, order='preserve' if is_hydrate else 'empirical'),
                    'nearest_mass': _round9(formula_mass),
                    'deviation': _round9(deviation),
                    'deviation_percent': _round9(deviation_percent),
                    'tolerance_percent': tolerance_percent,
                },
            )

        steps = list(composition_steps)
        steps.append({
            'rule': 'Empirical formula mass',
            'detail': f'{empirical_formula_text}: {_fmt(empirical_mass, 4)} g/mol',
        })
        steps.append({
            'rule': 'Find the multiplier',
            'detail': f'{_fmt(molar_mass_value, 4)} g/mol ÷ {_fmt(empirical_mass, 4)} g/mol = {_fmt(ratio, 4)} → multiplier {multiplier}',
        })
        steps.append({
            'rule': 'Multiply the subscripts',
            'detail': f'{multiplier} × {empirical_formula_text} = {molecular_formula_text}',
        })

        warnings = list(composition_warnings)
        if deviation_percent > 0.05:
            warnings.append(f'Molar mass differs from the formula mass by {_fmt(deviation_percent, 2)}%.')
        if deviation_percent > tolerance_percent and opts['allowApproximate']:
            warnings.append('Approximate molecular formula returned because allowApproximate is enabled.')

        return {
            'ok': True,
            'tool': 'molecular_formula',
            'input': _json_safe(input_data),
            'mode': mode,
            'empirical_formula': empirical_formula_text,
            'molecular_formula': molecular_formula_text,
            'formula': molecular_formula_text,
            'formula_unicode': format_formula_unicode(molecular_formula_text),
            'counts': molecular_counts,
            'elements': dict(molecular_counts),
            'multiplier': multiplier,
            'empirical_mass': _round9(empirical_mass),
            'formula_mass': _round9(formula_mass),
            'molar_mass': _round9(molar_mass_value),
            'deviation': _round9(deviation),
            'deviation_percent': _round9(deviation_percent),
            'tolerance_percent': tolerance_percent,
            'percent_composition': _percent_composition_from_counts(molecular_counts),
            'steps': steps,
            'warnings': warnings,
            'summary': f'Molecular formula: {molecular_formula_text} ({multiplier} × {empirical_formula_text})',
            'latex': f'\\ce{{{molecular_formula_text}}}',
        }
    except FormulaError as error:
        return _failure('molecular_formula', error.code, str(error), error.details)
    except Exception as error:  # pragma: no cover - defensive
        return _failure('molecular_formula', 'MOLECULAR_ERROR', str(error))


# ---------------------------------------------------------------------------
# Combustion analysis
# ---------------------------------------------------------------------------


def _unit_mass_to_grams(value: float, unit: Any, fallback_unit: str = 'g') -> Tuple[float, str]:
    chosen = _normalize_unit_token(unit if unit is not None else fallback_unit)
    if not chosen or UNIT_INFO[chosen]['dimension'] != 'mass':
        raw = unit if unit is not None else fallback_unit
        raise FormulaError(f'Unknown mass unit "{raw}". Use g, mg or kg.', 'UNKNOWN_UNIT', {'unit': raw})
    return value * UNIT_INFO[chosen]['factor'], UNIT_INFO[chosen]['label']


def _read_mass_field(value: Any, fallback_unit: str) -> Optional[float]:
    if value is None:
        return None
    if isinstance(value, dict):
        number = _to_finite_number(value.get('value'), 'Mass')
        grams, _ = _unit_mass_to_grams(number, value.get('unit', fallback_unit), fallback_unit)
        return grams
    number = _to_finite_number(value, 'Mass')
    grams, _ = _unit_mass_to_grams(number, fallback_unit, fallback_unit)
    return grams


def _parse_combustion_text(text: Any) -> Dict[str, Any]:
    s = str(text if text is not None else '').strip().lower()
    if not s:
        raise FormulaError('Enter the combustion data.', 'EMPTY_INPUT')
    s = s.replace('₂', '2').replace('−', '-')
    unit_factor = {'g': 1.0, 'mg': 1e-3, 'kg': 1e3}

    def find_mass(patterns: Sequence[str]) -> Optional[float]:
        for pattern in patterns:
            match = re.search(pattern, s)
            if match:
                value = float(match.group(1))
                unit = (match.group(2) or 'g').lower()
                if unit not in unit_factor:
                    raise FormulaError(f'Unknown mass unit "{unit}".', 'UNKNOWN_UNIT', {'unit': unit})
                return value * unit_factor[unit]
        return None

    sample = find_mass([
        r'(?:sample(?:\s+mass)?)\s*(?:of|:|=)?\s*([0-9]*\.?[0-9]+)\s*(mg|g|kg)?',
        r'([0-9]*\.?[0-9]+)\s*(mg|g|kg)\s*(?:of\s+)?sample',
    ])
    co2 = find_mass([
        r'(?:co2|carbon\s+dioxide)\s*(?:mass)?\s*(?:of|:|=)?\s*([0-9]*\.?[0-9]+)\s*(mg|g|kg)?',
        r'([0-9]*\.?[0-9]+)\s*(mg|g|kg)\s*(?:of\s+)?(?:co2|carbon\s+dioxide)',
    ])
    h2o = find_mass([
        r'(?:h2o|water)\s*(?:mass)?\s*(?:of|:|=)?\s*([0-9]*\.?[0-9]+)\s*(mg|g|kg)?',
        r'([0-9]*\.?[0-9]+)\s*(mg|g|kg)\s*(?:of\s+)?(?:h2o|water)',
    ])
    o2 = find_mass([
        r'(?:o2|oxygen(?:\s+gas)?)\s*(?:mass)?\s*(?:of|:|=)?\s*([0-9]*\.?[0-9]+)\s*(mg|g|kg)?',
        r'([0-9]*\.?[0-9]+)\s*(mg|g|kg)\s*(?:of\s+)?(?:o2|oxygen)',
    ])
    molar = None
    mm = re.search(r'(?:molar\s+mass|molar_mass)\s*(?:of|:|=)?\s*([0-9]*\.?[0-9]+)', s)
    if not mm:
        mm = re.search(r'([0-9]*\.?[0-9]+)\s*g\s*/\s*mol', s)
    if mm:
        molar = float(mm.group(1))
    return {'sample_g': sample, 'co2_g': co2, 'h2o_g': h2o, 'o2_g': o2, 'molar_mass': molar}


def _normalize_combustion_input(input_data: Any, options: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    opts = _normalize_options(options, input_data)
    unit_default = opts.get('unit') or 'g'
    if isinstance(input_data, str):
        trimmed = input_data.strip()
        if not trimmed:
            raise FormulaError('Enter the combustion data.', 'EMPTY_INPUT')
        if trimmed.startswith('{'):
            try:
                parsed = json.loads(trimmed)
            except ValueError:
                raise FormulaError('Could not parse the JSON combustion input.', 'INVALID_INPUT')
            return _normalize_combustion_input(parsed, options)
        data = _parse_combustion_text(trimmed)
    elif isinstance(input_data, dict):
        def pick(*keys: str) -> Any:
            for key in keys:
                if key in input_data and input_data[key] is not None:
                    return input_data[key]
            return None

        unit = input_data.get('unit', unit_default)
        data = {
            'sample_g': _read_mass_field(pick('sample', 'sample_mass', 'sampleMass', 'mass_sample'), unit),
            'co2_g': _read_mass_field(pick('co2', 'co2_mass', 'co2Mass', 'carbon_dioxide', 'carbonDioxide'), unit),
            'h2o_g': _read_mass_field(pick('h2o', 'h2o_mass', 'h2oMass', 'water', 'water_mass', 'waterMass'), unit),
            'o2_g': _read_mass_field(pick('o2', 'o2_mass', 'o2Mass', 'oxygen_gas', 'oxygenGas'), unit),
            'o_mass_g': _read_mass_field(pick('o_mass', 'oxygen_mass', 'oxygenMass', 'oxygen_in_sample'), unit),
            'molar_mass': None if pick('molar_mass', 'molarMass') is None else _to_finite_number(pick('molar_mass', 'molarMass'), 'Molar mass'),
        }
    else:
        raise FormulaError('Supply combustion masses as an object or text.', 'INVALID_INPUT')
    data['options'] = opts
    return data


def combustion_analysis(input_data: Any = None, options: Optional[Dict[str, Any]] = None, **kwargs: Any) -> Dict[str, Any]:
    """Empirical/molecular formula from combustion analysis (C, H, O by difference)."""
    try:
        if input_data is None and kwargs:
            input_data = dict(kwargs)
        merged_options = {**(options or {}), **kwargs}
        data = _normalize_combustion_input(input_data, merged_options)
        opts = data.get('options') or _normalize_options(merged_options, input_data)
        if data.get('sample_g') is None:
            raise FormulaError('Sample mass is required.', 'MISSING_SAMPLE_MASS')
        if data.get('co2_g') is None or data.get('h2o_g') is None:
            raise FormulaError('Both CO2 mass and H2O mass are required.', 'MISSING_PRODUCT_MASS')
        if not (data['sample_g'] > 0):
            raise FormulaError('Sample mass must be positive.', 'INVALID_VALUE')
        if data['co2_g'] < 0 or data['h2o_g'] < 0:
            raise FormulaError('Product masses cannot be negative.', 'INVALID_VALUE')
        if data['co2_g'] == 0 and data['h2o_g'] == 0:
            raise FormulaError('At least one of CO2 or H2O must have a positive mass.', 'INVALID_VALUE')

        m_c = ATOMIC_WEIGHTS['C']
        m_h = ATOMIC_WEIGHTS['H']
        m_o = ATOMIC_WEIGHTS['O']
        m_co2 = CARBON_DIOXIDE_MOLAR_MASS
        m_h2o = WATER_MOLAR_MASS

        mass_c = data['co2_g'] * (m_c / m_co2)
        mass_h = data['h2o_g'] * ((2 * m_h) / m_h2o)
        warnings: List[str] = []

        oxygen_by_difference = data.get('o_mass_g') is None
        if not oxygen_by_difference:
            mass_o = float(data['o_mass_g'])
        else:
            mass_o = data['sample_g'] - mass_c - mass_h
            noise_tolerance = max(1e-9, data['sample_g'] * 1e-3)
            if mass_o < -noise_tolerance:
                return _failure(
                    'combustion_analysis',
                    'INCONSISTENT_MASSES',
                    f"The CO2 and H2O masses account for {_fmt(mass_c + mass_h, 4)} g, more than the {_fmt(data['sample_g'], 4)} g sample. Check the data.",
                    {
                        'sample_mass': _round9(data['sample_g']),
                        'carbon_mass': _round9(mass_c),
                        'hydrogen_mass': _round9(mass_h),
                        'oxygen_mass': _round9(mass_o),
                    },
                )
            if mass_o < noise_tolerance:
                mass_o = 0.0
        if mass_o < 0:
            raise FormulaError('Oxygen mass cannot be negative.', 'INVALID_VALUE')
        if mass_o == 0 and oxygen_by_difference:
            warnings.append('No oxygen was found by difference; the formula contains only carbon and hydrogen (or oxygen was reported separately).')

        other_mass = max(0.0, data['sample_g'] - mass_c - mass_h - mass_o)
        if not oxygen_by_difference and other_mass > data['sample_g'] * 0.005:
            warnings.append(f'{_fmt((other_mass / data["sample_g"]) * 100, 2)}% of the sample mass is not C, H or O; the formula covers only C, H and O.')

        o2_check = None
        if data.get('o2_g') is not None:
            expected_o2 = data['co2_g'] + data['h2o_g'] - data['sample_g']
            mismatch = abs(expected_o2 - data['o2_g'])
            percent = (mismatch / data['o2_g']) * 100 if data['o2_g'] > 0 else 0.0
            o2_check = {
                'given_o2_mass': _round9(data['o2_g']),
                'expected_o2_mass': _round9(expected_o2),
                'deviation_percent': _round9(percent),
                'consistent': percent <= 2.0,
            }
            if percent > 2.0:
                warnings.append(f'O2 mass differs from mass balance by {_fmt(percent, 2)}%.')

        moles: Dict[str, float] = {}
        if mass_c > 0:
            moles['C'] = mass_c / m_c
        if mass_h > 0:
            moles['H'] = mass_h / m_h
        if mass_o > 0:
            moles['O'] = mass_o / m_o
        if not moles:
            raise FormulaError('No carbon, hydrogen or oxygen could be derived from the data.', 'INVALID_VALUE')

        symbols = [symbol for symbol in ('C', 'H', 'O') if symbol in moles]
        entries = [{'symbol': symbol, 'value': moles[symbol], 'unit': 'mol', 'dimension': 'mole', 'factor': 1} for symbol in symbols]
        empirical = _build_empirical_result(
            entries,
            'mole',
            opts['tolerance'],
            opts['maxMultiplier'],
            opts['allowApproximate'],
            {'echo': _json_safe(input_data)},
        )
        if not empirical.get('ok'):
            return {**empirical, 'tool': 'combustion_analysis'}

        empirical_formula_text = empirical['empirical_formula']
        empirical_mass = empirical['empirical_mass']
        molecular_formula_text = None
        molecular_result = None
        if data.get('molar_mass') is not None:
            molecular_result = molecular_formula(
                empirical_formula_text,
                data['molar_mass'],
                tolerancePercent=opts['tolerancePercent'],
                allowApproximate=opts['allowApproximate'],
            )
            if not molecular_result.get('ok'):
                return {**molecular_result, 'tool': 'combustion_analysis'}
            molecular_formula_text = molecular_result['molecular_formula']

        equation_result = combustion_equation(empirical_formula_text)
        molecular_equation = combustion_equation(molecular_formula_text) if molecular_formula_text else None

        steps = [
            {
                'rule': 'Mass of carbon',
                'detail': f"{_fmt(data['co2_g'], 5)} g CO2 × ({m_c} g C / {_fmt(m_co2, 3)} g CO2) = {_fmt(mass_c, 5)} g C",
            },
            {
                'rule': 'Mass of hydrogen',
                'detail': f"{_fmt(data['h2o_g'], 5)} g H2O × ({_fmt(2 * m_h, 3)} g H / {_fmt(m_h2o, 3)} g H2O) = {_fmt(mass_h, 5)} g H",
            },
            {
                'rule': 'Mass of oxygen',
                'detail': (
                    f"{_fmt(data['sample_g'], 5)} g sample − {_fmt(mass_c, 5)} g C − {_fmt(mass_h, 5)} g H = {_fmt(mass_o, 5)} g O"
                    if oxygen_by_difference
                    else f'Given directly: {_fmt(mass_o, 5)} g O'
                ),
            },
            {
                'rule': 'Moles of each element',
                'detail': '; '.join(f'{symbol}: {_fmt(moles[symbol], 5)} mol' for symbol in symbols),
            },
            *empirical['steps'][1:],
        ]
        if molecular_result:
            steps.extend(molecular_result['steps'][1:])

        combined_counts = molecular_result['counts'] if molecular_result else empirical['counts']
        formula = molecular_formula_text or empirical_formula_text
        formula_mass = molecular_result['formula_mass'] if molecular_result else empirical_mass
        element_masses = {'C': _round9(mass_c), 'H': _round9(mass_h), 'O': _round9(mass_o)}
        ratios = {}
        for symbol in symbols:
            for item in empirical['element_data']:
                if item['symbol'] == symbol:
                    ratios[symbol] = item['ratio']
                    break

        all_warnings = list(warnings) + list(empirical.get('warnings') or [])
        if molecular_result:
            all_warnings.extend(molecular_result.get('warnings') or [])

        given_molar = data.get('molar_mass')
        return {
            'ok': True,
            'tool': 'combustion_analysis',
            'input': _json_safe(input_data),
            'mode': 'combustion',
            'formula': formula,
            'empirical_formula': empirical_formula_text,
            'molecular_formula': molecular_formula_text,
            'formula_unicode': format_formula_unicode(formula),
            'counts': combined_counts,
            'elements': dict(combined_counts),
            'empirical_counts': empirical['counts'],
            'molar_mass': _round9(given_molar if given_molar is not None else empirical_mass),
            'given_molar_mass': _round9(given_molar) if given_molar is not None else None,
            'empirical_mass': _round9(empirical_mass),
            'formula_mass': _round9(formula_mass),
            'multiplier': molecular_result['multiplier'] if molecular_result else 1,
            'sample_mass': _round9(data['sample_g']),
            'co2_mass': _round9(data['co2_g']),
            'h2o_mass': _round9(data['h2o_g']),
            'oxygen_by_difference': oxygen_by_difference,
            'oxygen_mass': _round9(mass_o),
            'element_masses': element_masses,
            'other_mass': _round9(other_mass),
            'moles': {symbol: _round9(moles[symbol]) for symbol in symbols},
            'ratios': ratios,
            'o2_check': o2_check,
            'combustion_equation': equation_result['equation'] if equation_result.get('ok') else None,
            'molecular_combustion_equation': molecular_equation['equation'] if molecular_equation and molecular_equation.get('ok') else None,
            'percent_composition': _percent_composition_from_counts(combined_counts),
            'steps': steps,
            'warnings': all_warnings,
            'summary': (
                f'Combustion analysis gives {empirical_formula_text}; molar mass {_fmt(data["molar_mass"], 3)} g/mol gives {molecular_formula_text}.'
                if molecular_formula_text
                else f'Combustion analysis gives the empirical formula {empirical_formula_text}.'
            ),
            'latex': f'\\ce{{{formula}}}',
        }
    except FormulaError as error:
        return _failure('combustion_analysis', error.code, str(error), error.details)
    except Exception as error:  # pragma: no cover - defensive
        return _failure('combustion_analysis', 'COMBUSTION_ERROR', str(error))


# ---------------------------------------------------------------------------
# Combustion equation
# ---------------------------------------------------------------------------


def combustion_equation(formula: Any) -> Dict[str, Any]:
    """Balance CxHyOz + O2 -> CO2 + H2O for a formula."""
    try:
        info = _parse_formula_detailed(formula)
        x = info['counts'].get('C', 0)
        y = info['counts'].get('H', 0)
        z = info['counts'].get('O', 0)
        other = [symbol for symbol in info['counts'] if symbol not in ('C', 'H', 'O')]
        if other:
            raise FormulaError(f"Combustion balancing supports only C, H and O; found {', '.join(other)}.", 'UNSUPPORTED_ELEMENT')
        if x == 0 and y == 0:
            raise FormulaError('The formula must contain carbon or hydrogen.', 'INVALID_FORMULA')
        if info['charge'] != 0:
            raise FormulaError('Combustion equations require a neutral formula.', 'CHARGED_SPECIES')
        coefficients = [4, 4 * x + y - 2 * z, 4 * x, 2 * y]
        if coefficients[1] <= 0:
            raise FormulaError('This formula does not consume oxygen in a combustion reaction.', 'NO_OXYGEN_CONSUMPTION')
        g = 0
        for value in coefficients:
            g = _gcd(g, value)
        coefficients = [int(value / g) for value in coefficients]
        fuel = info['formula']

        def term(count: int, species: str) -> str:
            return f'{species}' if count == 1 else f'{count}{species}'

        left = [term(coefficients[0], fuel), term(coefficients[1], 'O2')]
        right = []
        if coefficients[2] > 0:
            right.append(term(coefficients[2], 'CO2'))
        if coefficients[3] > 0:
            right.append(term(coefficients[3], 'H2O'))
        equation = f"{' + '.join(left)} → {' + '.join(right)}"
        raw = [4, 4 * x + y - 2 * z, 4 * x, 2 * y]
        steps = [
            {'rule': 'Write unbalanced equation', 'detail': f'{fuel} + O2 → CO2 + H2O'},
            {'rule': 'Balance C, H and O', 'detail': f"C {x}, H {y}, O {z}: raw integer coefficients [{', '.join(str(v) for v in raw)}] divided by {g} → [{', '.join(str(v) for v in coefficients)}]"},
            {'rule': 'Balanced combustion equation', 'detail': equation},
        ]
        return {
            'ok': True,
            'tool': 'combustion_equation',
            'formula': fuel,
            'inputs': {'fuel': fuel, 'oxygen': 'O2', 'carbon_dioxide': 'CO2', 'water': 'H2O'},
            'coefficients': {
                'fuel': coefficients[0],
                'oxygen': coefficients[1],
                'carbon_dioxide': coefficients[2],
                'water': coefficients[3],
            },
            'equation': equation,
            'latex': '\\ce{' + equation.replace('→', '->') + '}',
            'steps': steps,
            'summary': f'Combustion equation: {equation}',
        }
    except FormulaError as error:
        return _failure('combustion_equation', error.code, str(error), error.details)
    except Exception as error:  # pragma: no cover - defensive
        return _failure('combustion_equation', 'COMBUSTION_EQUATION_ERROR', str(error))


# ---------------------------------------------------------------------------
# Hydrates
# ---------------------------------------------------------------------------


def _find_hydrate_ratio(ratio: float, tolerance: float, max_denominator: int) -> Dict[str, Any]:
    best: Optional[Dict[str, Any]] = None
    for denominator in range(1, max_denominator + 1):
        scaled = ratio * denominator
        numerator = _js_round(scaled)
        if numerator < 1:
            continue
        deviation = abs(scaled - numerator)
        if best is None or deviation < best['deviation']:
            best = {'salt_coefficient': denominator, 'water_coefficient': numerator, 'deviation': deviation}
        if deviation <= tolerance + 1e-9:
            return {'ok': True, 'salt_coefficient': denominator, 'water_coefficient': numerator, 'deviation': deviation}
    return {'ok': False, 'nearest': best}


def _parse_hydrate_text(text: Any, default_unit: str = 'g') -> Dict[str, Any]:
    s = str(text if text is not None else '').strip()
    if not s:
        raise FormulaError('Enter the hydrate data.', 'EMPTY_INPUT')
    unit_factor = {'g': 1.0, 'mg': 1e-3, 'kg': 1e3}

    def to_g(value: float, unit: Any) -> float:
        u = str(unit if unit is not None else (default_unit or 'g')).lower()
        if u not in unit_factor:
            raise FormulaError(f'Unknown mass unit "{u}".', 'UNKNOWN_UNIT', {'unit': u})
        return value * unit_factor[u]

    formula = None
    formula_match = re.search(r'(?:^|[\s,;:])(\d*[A-Z][A-Za-z0-9()\[\]·⋅.]*)', s)
    if formula_match:
        formula = formula_match.group(1)
    explicit_formula = re.search(r'(?:anhydrous|salt)\s*(?:formula)?\s*[:=]?\s*([A-Z][A-Za-z0-9()\[\]]*)', s, re.IGNORECASE)
    if explicit_formula:
        formula = explicit_formula.group(1)
    if not formula:
        raise FormulaError('Include the anhydrous formula, for example "CuSO4, 36.08% water".', 'MISSING_FORMULA')
    formula = re.sub(r'[.,;:]+$', '', formula)

    percent = None
    pm = re.search(r'([0-9]*\.?[0-9]+)\s*%\s*(?:water|h2o)?', s, re.IGNORECASE)
    if pm:
        percent = float(pm.group(1))
    if percent is None:
        pm = re.search(r'(?:water|h2o)\s*(?:percent|percentage|%)?\s*[:=]?\s*([0-9]*\.?[0-9]+)\s*%', s, re.IGNORECASE)
        if pm:
            percent = float(pm.group(1))

    anhydrous_mass = None
    water_mass = None
    hydrate_mass = None
    match = re.search(r'([0-9]*\.?[0-9]+)\s*(mg|g|kg)\s*(?:of\s+)?anhydrous', s, re.IGNORECASE)
    if match:
        anhydrous_mass = to_g(float(match.group(1)), match.group(2))
    if anhydrous_mass is None:
        match = re.search(r'anhydrous(?:\s+mass)?\s*[:=]?\s*([0-9]*\.?[0-9]+)\s*(mg|g|kg)?', s, re.IGNORECASE)
        if match:
            anhydrous_mass = to_g(float(match.group(1)), match.group(2))
    match = re.search(r'([0-9]*\.?[0-9]+)\s*(mg|g|kg)\s*(?:of\s+)?water', s, re.IGNORECASE)
    if match:
        water_mass = to_g(float(match.group(1)), match.group(2))
    if water_mass is None:
        match = re.search(r'(?:water|h2o)(?:\s+mass)?\s*[:=]?\s*([0-9]*\.?[0-9]+)\s*(mg|g|kg)?', s, re.IGNORECASE)
        if match and percent is None:
            water_mass = to_g(float(match.group(1)), match.group(2))
    match = re.search(r'([0-9]*\.?[0-9]+)\s*(mg|g|kg)\s*(?:of\s+)?hydrate', s, re.IGNORECASE)
    if match:
        hydrate_mass = to_g(float(match.group(1)), match.group(2))
    if hydrate_mass is None:
        match = re.search(r'hydrate(?:\s+mass)?\s*[:=]?\s*([0-9]*\.?[0-9]+)\s*(mg|g|kg)?', s, re.IGNORECASE)
        if match:
            hydrate_mass = to_g(float(match.group(1)), match.group(2))

    if percent is None and anhydrous_mass is None and water_mass is None and hydrate_mass is None:
        raise FormulaError('Supply water percentage, or anhydrous/water/hydrate masses.', 'MISSING_DATA')
    return {
        'anhydrous': formula,
        'anhydrous_mass_g': anhydrous_mass,
        'water_mass_g': water_mass,
        'hydrate_mass_g': hydrate_mass,
        'water_percent': percent,
    }


def _normalize_hydrate_input(input_data: Any, options: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    opts = _normalize_options(options, input_data)
    unit_default = opts.get('unit') or 'g'
    if isinstance(input_data, str):
        trimmed = input_data.strip()
        if not trimmed:
            raise FormulaError('Enter the hydrate data.', 'EMPTY_INPUT')
        if trimmed.startswith('{'):
            try:
                parsed = json.loads(trimmed)
            except ValueError:
                raise FormulaError('Could not parse the JSON hydrate input.', 'INVALID_INPUT')
            return _normalize_hydrate_input(parsed, options)
        data = _parse_hydrate_text(trimmed, unit_default)
    elif isinstance(input_data, dict):
        def pick(*keys: str) -> Any:
            for key in keys:
                if key in input_data and input_data[key] is not None:
                    return input_data[key]
            return None

        unit = input_data.get('unit', unit_default)
        anhydrous = pick('anhydrous', 'anhydrous_formula', 'anhydrousFormula', 'salt', 'formula')
        if anhydrous is None:
            raise FormulaError('Include the anhydrous formula, for example { anhydrous: "CuSO4", water_percent: 36.08 }.', 'MISSING_FORMULA')
        percent_raw = pick('water_percent', 'waterPercent', 'percent_water', 'percentWater', 'water_pct')
        data = {
            'anhydrous': anhydrous,
            'anhydrous_mass_g': _read_mass_field(pick('anhydrous_mass', 'anhydrousMass', 'salt_mass', 'saltMass'), unit),
            'water_mass_g': _read_mass_field(pick('water_mass', 'waterMass', 'h2o_mass', 'h2oMass'), unit),
            'hydrate_mass_g': _read_mass_field(pick('hydrate_mass', 'hydrateMass', 'total_mass', 'totalMass'), unit),
            'water_percent': None if percent_raw is None else _to_finite_number(percent_raw, 'Water percentage'),
        }
    else:
        raise FormulaError('Supply hydrate data as an object or text.', 'INVALID_INPUT')
    data['options'] = opts
    return data


def hydrate_formula(input_data: Any = None, options: Optional[Dict[str, Any]] = None, **kwargs: Any) -> Dict[str, Any]:
    """Formula of a hydrate from mass or percentage data."""
    try:
        if input_data is None and kwargs:
            input_data = dict(kwargs)
        merged_options = {**(options or {}), **kwargs}
        data = _normalize_hydrate_input(input_data, merged_options)
        opts = data.get('options') or _normalize_options(merged_options, input_data)
        anhydrous = data.get('anhydrous')
        if not isinstance(anhydrous, str) or not anhydrous.strip():
            raise FormulaError('Include the anhydrous formula.', 'MISSING_FORMULA')
        if any(ch in anhydrous for ch in '·⋅.'):
            raise FormulaError('Supply the anhydrous formula without water of crystallisation.', 'ANHYDROUS_FORMULA_REQUIRED')
        salt_info = _parse_formula_detailed(anhydrous, opts)
        if salt_info['charge'] != 0:
            raise FormulaError('The anhydrous salt must be neutral.', 'CHARGED_SPECIES')
        salt_formula = format_formula(salt_info['counts'], order='preserve')
        salt_mass = salt_info['molar_mass']

        anhydrous_g = data.get('anhydrous_mass_g')
        water_g = data.get('water_mass_g')
        hydrate_g = data.get('hydrate_mass_g')
        has_percent = data.get('water_percent') is not None
        has_masses = anhydrous_g is not None or water_g is not None or hydrate_g is not None
        if has_percent and has_masses:
            raise FormulaError('Supply either a water percentage or masses, not both.', 'AMBIGUOUS_INPUT')
        if has_percent:
            percent = float(data['water_percent'])
            if not (0 < percent < 100):
                raise FormulaError('Water percentage must be between 0 and 100.', 'INVALID_VALUE')
            water_g = percent
            anhydrous_g = 100 - percent
            hydrate_g = 100.0
        elif hydrate_g is not None and anhydrous_g is not None:
            if not (hydrate_g > 0) or not (anhydrous_g > 0) or not (hydrate_g > anhydrous_g):
                raise FormulaError('Hydrate mass must be larger than the anhydrous mass, and both must be positive.', 'INVALID_VALUE')
            water_g = hydrate_g - anhydrous_g
        elif hydrate_g is not None and water_g is not None:
            if not (hydrate_g > 0) or not (water_g > 0) or not (hydrate_g > water_g):
                raise FormulaError('Hydrate mass must be larger than the water mass, and both must be positive.', 'INVALID_VALUE')
            anhydrous_g = hydrate_g - water_g
        elif anhydrous_g is not None and water_g is not None:
            if not (anhydrous_g > 0) or not (water_g > 0):
                raise FormulaError('Masses must be positive.', 'INVALID_VALUE')
            hydrate_g = anhydrous_g + water_g
        else:
            raise FormulaError('Supply anhydrous and water masses, hydrate and anhydrous masses, or a water percentage.', 'MISSING_DATA')

        n_salt = anhydrous_g / salt_mass
        n_water = water_g / WATER_MOLAR_MASS
        ratio = n_water / n_salt
        ratio_result = _find_hydrate_ratio(ratio, opts['tolerance'], opts['maxDenominator'])
        if not ratio_result['ok']:
            nearest = ratio_result.get('nearest')
            nearest_formula = None
            if nearest:
                d_n = nearest['salt_coefficient']
                m_n = nearest['water_coefficient']
                nearest_formula = f"{d_n if d_n > 1 else ''}{salt_formula}·{m_n if m_n > 1 else ''}H2O"
            return _failure(
                'hydrate_formula',
                'NON_INTEGER_HYDRATE',
                f'Water-to-salt ratio {_fmt(ratio, 3)} is not close to a small whole-number ratio within ±{_fmt(opts["tolerance"], 3)}.',
                {
                    'anhydrous_formula': salt_formula,
                    'ratio': _round9(ratio),
                    'nearest_salt_coefficient': nearest['salt_coefficient'] if nearest else None,
                    'nearest_water_coefficient': nearest['water_coefficient'] if nearest else None,
                    'nearest_formula': nearest_formula,
                    'deviation': _round9(nearest['deviation']) if nearest else None,
                    'tolerance': opts['tolerance'],
                },
            )

        d = ratio_result['salt_coefficient']
        m = ratio_result['water_coefficient']
        common = _gcd(d, m)
        if common > 1:
            d = int(d / common)
            m = int(m / common)
        hydrate_formula_text = f"{d if d > 1 else ''}{salt_formula}·{m if m > 1 else ''}H2O"
        counts: Dict[str, Any] = {}
        for symbol, count in salt_info['counts'].items():
            counts[symbol] = counts.get(symbol, 0) + count * d
        counts['H'] = counts.get('H', 0) + 2 * m
        counts['O'] = counts.get('O', 0) + m
        ordered_counts = {symbol: counts[symbol] for symbol in counts}
        molar_mass_value = d * salt_mass + m * WATER_MOLAR_MASS
        water_percent = (m * WATER_MOLAR_MASS / molar_mass_value) * 100

        steps = [
            {'rule': 'Moles of anhydrous salt', 'detail': f'{_fmt(anhydrous_g, 5)} g ÷ {_fmt(salt_mass, 4)} g/mol = {_fmt(n_salt, 5)} mol {salt_formula}'},
            {'rule': 'Moles of water', 'detail': f'{_fmt(water_g, 5)} g ÷ {_fmt(WATER_MOLAR_MASS, 4)} g/mol = {_fmt(n_water, 5)} mol H2O'},
            {'rule': 'Water-to-salt ratio', 'detail': f'{_fmt(n_water, 5)} ÷ {_fmt(n_salt, 5)} = {_fmt(ratio, 4)}'},
            {'rule': 'Whole-number ratio', 'detail': f'{_fmt(ratio, 4)} → {m} H2O per {d if d != 1 else ""}{salt_formula} (deviation {_fmt(ratio_result["deviation"], 4)})'},
            {'rule': 'Hydrate formula', 'detail': f'{hydrate_formula_text} (molar mass {_fmt(molar_mass_value, 3)} g/mol, {_fmt(water_percent, 2)}% water)'},
        ]
        warnings: List[str] = []
        if ratio_result['deviation'] > 1e-6:
            warnings.append(f'Rounded the water-to-salt ratio to {m}/{d} (deviation {_fmt(ratio_result["deviation"], 4)}).')
        if has_percent:
            warnings.append('Calculations use a 100 g basis from the water percentage.')

        return {
            'ok': True,
            'tool': 'hydrate_formula',
            'input': _json_safe(input_data),
            'formula': hydrate_formula_text,
            'hydrate_formula': hydrate_formula_text,
            'formula_unicode': format_formula_unicode(hydrate_formula_text),
            'anhydrous_formula': salt_formula,
            'salt_coefficient': d,
            'water_coefficient': m,
            'water_per_salt': _round9(m / d),
            'ratio': _round9(ratio),
            'deviation': _round9(ratio_result['deviation']),
            'counts': ordered_counts,
            'elements': dict(ordered_counts),
            'molar_mass': _round9(molar_mass_value),
            'anhydrous_mass': _round9(d * salt_mass),
            'water_mass': _round9(m * WATER_MOLAR_MASS),
            'water_percent': _round9(water_percent),
            'anhydrous_percent': _round9(100 - water_percent),
            'masses': {
                'anhydrous_g': _round9(anhydrous_g),
                'water_g': _round9(water_g),
                'hydrate_g': _round9(hydrate_g),
            },
            'percent_composition': _percent_composition_from_counts(ordered_counts),
            'steps': steps,
            'warnings': warnings,
            'summary': f'Hydrate formula: {hydrate_formula_text} ({_fmt(water_percent, 2)}% water)',
            'latex': f'\\ce{{{hydrate_formula_text}}}',
        }
    except FormulaError as error:
        return _failure('hydrate_formula', error.code, str(error), error.details)
    except Exception as error:  # pragma: no cover - defensive
        return _failure('hydrate_formula', 'HYDRATE_ERROR', str(error))


def hydrate_water_percent(formula: Any, options: Optional[Dict[str, Any]] = None, **kwargs: Any) -> Dict[str, Any]:
    """Water percentage of a hydrate written with a dot, e.g. CuSO4·5H2O."""
    try:
        opts = _normalize_options({**(options or {}), **kwargs}, formula)
        info = _parse_formula_detailed(formula, opts)
        if not info['hydrate']:
            return _failure('hydrate_water_percent', 'NOT_A_HYDRATE', f'"{info["formula"]}" has no water-of-crystallisation component.')

        def is_water(component: Dict[str, Any]) -> bool:
            keys = list(component['counts'].keys())
            return len(keys) == 2 and component['counts'].get('H') == 2 and component['counts'].get('O') == 1

        water_components = [c for c in info['components'] if is_water(c)]
        salt_components = [c for c in info['components'] if not is_water(c)]
        water_mass = sum(c['multiplier'] * WATER_MOLAR_MASS for c in water_components)
        water_coefficient = sum(c['multiplier'] for c in water_components)
        salt_coefficient = salt_components[0]['multiplier'] if salt_components else 1
        total = info['molar_mass']
        water_percent = (water_mass / total) * 100
        anhydrous_mass = total - water_mass
        anhydrous_formula_text = format_formula(salt_components[0]['counts'], order='preserve') if salt_components else None
        display = info['formula_canonical']
        steps = [
            {
                'rule': 'Parse hydrate',
                'detail': f"{display} → {f'{salt_coefficient} ' if salt_coefficient > 1 else ''}{anhydrous_formula_text or 'salt'} + {water_coefficient} H2O",
            },
            {
                'rule': 'Water mass per formula unit',
                'detail': f'{water_coefficient} × {_fmt(WATER_MOLAR_MASS, 4)} g/mol = {_fmt(water_mass, 4)} g/mol',
            },
            {
                'rule': 'Water percentage',
                'detail': f'{_fmt(water_mass, 4)} ÷ {_fmt(total, 4)} × 100 = {_fmt(water_percent, 2)}%',
            },
        ]
        return {
            'ok': True,
            'tool': 'hydrate_water_percent',
            'input': formula,
            'formula': display,
            'input_formula': info['formula'],
            'formula_canonical': display,
            'formula_unicode': format_formula_unicode(display),
            'anhydrous_formula': anhydrous_formula_text,
            'salt_coefficient': salt_coefficient,
            'water_coefficient': water_coefficient,
            'water_per_salt': _round9(water_coefficient / salt_coefficient),
            'molar_mass': _round9(total),
            'water_mass': _round9(water_mass),
            'anhydrous_mass': _round9(anhydrous_mass),
            'water_percent': _round9(water_percent),
            'anhydrous_percent': _round9(100 - water_percent),
            'percent_composition': _percent_composition_from_counts(info['counts'], info['customWeights']),
            'warnings': list(info['warnings']),
            'steps': steps,
            'summary': f'{display} contains {_fmt(water_percent, 2)}% water by mass.',
            'latex': f'\\ce{{{display}}}',
        }
    except FormulaError as error:
        return _failure('hydrate_water_percent', error.code, str(error), error.details)
    except Exception as error:  # pragma: no cover - defensive
        return _failure('hydrate_water_percent', 'HYDRATE_ERROR', str(error))


__all__ = [
    'ATOMIC_WEIGHTS',
    'ELEMENT_NAMES',
    'RADIOACTIVE_ELEMENTS',
    'DATA_SOURCE',
    'WATER_MOLAR_MASS',
    'CARBON_DIOXIDE_MOLAR_MASS',
    'FormulaError',
    'analyze_formula',
    'parse_formula',
    'molar_mass',
    'percent_composition',
    'format_formula',
    'format_formula_unicode',
    'to_latex',
    'empirical_formula',
    'molecular_formula',
    'combustion_analysis',
    'combustion_equation',
    'hydrate_formula',
    'hydrate_water_percent',
]
