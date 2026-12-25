"""Scientific and chemistry calculator tools for Formularly.

This module implements the calculator surface used by the MCP server and the
local HTTP API (``POST /api/tools/call``).  Every handler is a pure function of
its JSON arguments and returns a JSON-ready dictionary.  The implementations
are offline-first: arithmetic, formula parsing and every chemistry calculation
run in-process with the Python standard library; SymPy is used when available
for exact symbolic evaluation and simplifies the result, with clear errors when
it is missing.

Integration
-----------
``equation_editor.tools`` imports this module and calls ``install()`` once
after it has defined ``TOOLS`` and ``HANDLERS``.  ``install()`` appends the
schemas and wraps the handlers so their errors use the same ``{code, message}``
contract as the other tools.

Public tools
------------
``calculate``, ``base_convert``, ``physical_constants``, ``molar_mass``,
``percent_composition``, ``empirical_formula``, ``predict_products``,
``stoichiometry``, ``ph``, ``gas_law``, ``oxidation_states``, ``solution``,
``net_ionic_equation``, ``electrochemistry``, ``element_info``,
``thermochemistry`` and ``equilibrium``.
"""
from __future__ import annotations

import json
import math
import re
import time
from decimal import Decimal, InvalidOperation, localcontext
from fractions import Fraction
from functools import lru_cache
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

try:
    from . import chemistry as chem
except ImportError:  # pragma: no cover - allows direct import in isolation
    import chemistry as chem  # type: ignore

try:
    from . import thermo as thermo_engine
except ImportError:  # pragma: no cover - allows direct import in isolation
    import thermo as thermo_engine  # type: ignore

try:
    from . import reaction_names as _reaction_names
except ImportError:  # pragma: no cover - allows direct import in isolation
    import reaction_names as _reaction_names  # type: ignore

try:
    import sympy as sp
except Exception:  # pragma: no cover - SymPy is a listed dependency
    sp = None


MAX_INPUT_CHARS = 12000
AVOGADRO = 6.02214076e23
R_L_ATM = 0.082057366080960  # L·atm·mol⁻¹·K⁻¹ (CODATA 2018)
R_J = 8.31446261815324       # J·mol⁻¹·K⁻¹
FARADAY = 96485.33212        # C·mol⁻¹
STP_TEMPERATURE_K = 273.15
STP_PRESSURE_ATM = 1.0
STP_MOLAR_VOLUME_L = R_L_ATM * STP_TEMPERATURE_K / STP_PRESSURE_ATM  # 22.413969...


# ---------------------------------------------------------------------------
# Error contract
# ---------------------------------------------------------------------------

class CalculatorError(Exception):
    """Expected tool failure with a stable machine-readable code."""

    def __init__(self, message: str, code: str = 'calculator_error', details: Optional[Dict[str, Any]] = None):
        super().__init__(message)
        self.message = str(message)
        self.code = code
        self.details = details or {}


def _fail(message: str, code: str = 'invalid_arguments', **details: Any) -> None:
    raise CalculatorError(message, code, details or None)


def _arg(args: Dict[str, Any], *keys: str, default: Any = None) -> Any:
    for key in keys:
        if key in args and args[key] is not None and args[key] != '':
            return args[key]
    return default


def _text(args: Dict[str, Any], *keys: str, field: str = '', allow_empty: bool = False) -> str:
    value = _arg(args, *keys)
    if value is None:
        if allow_empty:
            return ''
        _fail(f"Missing required '{field or keys[0]}'", 'invalid_arguments')
    if isinstance(value, (list, tuple)):
        raise CalculatorError(f"'{field or keys[0]}' must be a string", 'invalid_arguments')
    text = str(value).strip()
    if not text and not allow_empty:
        _fail(f"Missing required '{field or keys[0]}'", 'invalid_arguments')
    if len(text) > MAX_INPUT_CHARS:
        _fail(f"Input too long ({len(text)} > {MAX_INPUT_CHARS} characters)", 'input_too_long')
    return text


def _number(args: Dict[str, Any], *keys: str, default: Optional[float] = None, field: str = '') -> Optional[float]:
    value = _arg(args, *keys)
    if value is None:
        return default
    if isinstance(value, bool):
        _fail(f"'{field or keys[0]}' must be a number", 'invalid_arguments')
    try:
        if isinstance(value, (int, float)):
            out = float(value)
        else:
            out = float(str(value).strip().replace('−', '-'))
    except Exception:
        _fail(f"'{field or keys[0]}' must be a number", 'invalid_arguments')
    if not math.isfinite(out):
        _fail(f"'{field or keys[0]}' must be finite", 'invalid_arguments')
    return out


def _fmt_sig_keep(value: float, digits: int = 3) -> str:
    """Format to significant digits, keeping trailing zeros (36.03 -> '36.0')."""
    if value == 0:
        return '0'
    rounded = _round_sig(value, digits)
    exp = int(math.floor(math.log10(abs(rounded))))
    if -2 <= exp < 6:
        decimals = max(0, digits - 1 - exp)
        return f'{rounded:.{decimals}f}'
    mantissa = rounded / (10 ** exp)
    return f'{mantissa:.{digits - 1}f}e{exp:+d}'


def _round_sig(value: float, digits: int = 3) -> float:
    if value == 0 or not math.isfinite(value):
        return value
    return round(value, digits - 1 - int(math.floor(math.log10(abs(value)))))


def _fmt_sig(value: float, digits: int = 3) -> str:
    if value == 0:
        return '0'
    rounded = _round_sig(value, digits)
    exp = int(math.floor(math.log10(abs(rounded))))
    if -2 <= exp < 4:
        decimals = max(0, digits - 1 - exp)
        text = f'{rounded:.{decimals}f}'
        if '.' in text:
            text = text.rstrip('0').rstrip('.')
        return text
    mantissa = rounded / (10 ** exp)
    return f'{mantissa:.{digits - 1}f}e{exp:+d}'


# ---------------------------------------------------------------------------
# Atomic data (canonical CIAAW table, shared with the other chemistry modules)
# ---------------------------------------------------------------------------

try:
    from .atomic_weights import (
        ATOMIC_WEIGHT_STRINGS as _ATOMIC_WEIGHT_STRINGS,
        ELEMENT_NAMES as ELEMENT_NAMES_ALL,
    )
except ImportError:  # pragma: no cover - allows direct import in isolation
    from atomic_weights import (  # type: ignore
        ATOMIC_WEIGHT_STRINGS as _ATOMIC_WEIGHT_STRINGS,
        ELEMENT_NAMES as ELEMENT_NAMES_ALL,
    )

ATOMIC_WEIGHTS: Dict[str, Decimal] = {k: Decimal(v) for k, v in _ATOMIC_WEIGHT_STRINGS.items()}

# Pauling electronegativities (common textbook values); None means not well established.
ELECTRONEGATIVITY: Dict[str, Optional[float]] = {
    'H': 2.20, 'He': None, 'Li': 0.98, 'Be': 1.57, 'B': 2.04, 'C': 2.55, 'N': 3.04, 'O': 3.44, 'F': 3.98, 'Ne': None,
    'Na': 0.93, 'Mg': 1.31, 'Al': 1.61, 'Si': 1.90, 'P': 2.19, 'S': 2.58, 'Cl': 3.16, 'Ar': None,
    'K': 0.82, 'Ca': 1.00, 'Sc': 1.36, 'Ti': 1.54, 'V': 1.63, 'Cr': 1.66, 'Mn': 1.55, 'Fe': 1.83,
    'Co': 1.88, 'Ni': 1.91, 'Cu': 1.90, 'Zn': 1.65, 'Ga': 1.81, 'Ge': 2.01, 'As': 2.18, 'Se': 2.55,
    'Br': 2.96, 'Kr': 3.00, 'Rb': 0.82, 'Sr': 0.95, 'Y': 1.22, 'Zr': 1.33, 'Nb': 1.6, 'Mo': 2.16,
    'Tc': 1.9, 'Ru': 2.2, 'Rh': 2.28, 'Pd': 2.20, 'Ag': 1.93, 'Cd': 1.69, 'In': 1.78, 'Sn': 1.96,
    'Sb': 2.05, 'Te': 2.1, 'I': 2.66, 'Xe': 2.6, 'Cs': 0.79, 'Ba': 0.89, 'La': 1.10, 'Ce': 1.12,
    'Pr': 1.13, 'Nd': 1.14, 'Pm': 1.13, 'Sm': 1.17, 'Eu': 1.2, 'Gd': 1.20, 'Tb': 1.1, 'Dy': 1.22,
    'Ho': 1.23, 'Er': 1.24, 'Tm': 1.25, 'Yb': 1.1, 'Lu': 1.27, 'Hf': 1.3, 'Ta': 1.5, 'W': 2.36,
    'Re': 1.9, 'Os': 2.2, 'Ir': 2.20, 'Pt': 2.28, 'Au': 2.54, 'Hg': 2.00, 'Tl': 1.62, 'Pb': 2.33,
    'Bi': 2.02, 'Po': 2.0, 'At': 2.2, 'Rn': 2.2, 'Fr': 0.7, 'Ra': 0.9, 'Ac': 1.1, 'Th': 1.3,
    'Pa': 1.5, 'U': 1.38, 'Np': 1.36, 'Pu': 1.28, 'Am': 1.3, 'Cm': 1.3,
}

_COMMON_OXIDATION_STATES: Dict[str, List[int]] = {
    'H': [-1, 1], 'Li': [1], 'Be': [2], 'B': [3], 'C': [-4, -2, 2, 4], 'N': [-3, 2, 3, 4, 5],
    'O': [-2, -1], 'F': [-1], 'Na': [1], 'Mg': [2], 'Al': [3], 'Si': [-4, 4], 'P': [-3, 3, 5],
    'S': [-2, 2, 4, 6], 'Cl': [-1, 1, 3, 5, 7], 'K': [1], 'Ca': [2], 'Sc': [3], 'Ti': [3, 4],
    'V': [2, 3, 4, 5], 'Cr': [2, 3, 6], 'Mn': [2, 3, 4, 6, 7], 'Fe': [2, 3], 'Co': [2, 3],
    'Ni': [2, 3], 'Cu': [1, 2], 'Zn': [2], 'Ga': [3], 'Ge': [-4, 2, 4], 'As': [-3, 3, 5],
    'Se': [-2, 4, 6], 'Br': [-1, 1, 3, 5, 7], 'Rb': [1], 'Sr': [2], 'Y': [3], 'Zr': [4],
    'Nb': [5], 'Mo': [4, 6], 'Tc': [4, 7], 'Ru': [2, 3, 4, 8], 'Rh': [3], 'Pd': [2, 4],
    'Ag': [1], 'Cd': [2], 'In': [3], 'Sn': [2, 4], 'Sb': [-3, 3, 5], 'Te': [-2, 4, 6],
    'I': [-1, 1, 3, 5, 7], 'Xe': [2, 4, 6, 8], 'Cs': [1], 'Ba': [2], 'La': [3], 'Ce': [3, 4],
    'Pr': [3], 'Nd': [3], 'Pm': [3], 'Sm': [2, 3], 'Eu': [2, 3], 'Gd': [3], 'Tb': [3], 'Dy': [3],
    'Ho': [3], 'Er': [3], 'Tm': [3], 'Yb': [2, 3], 'Lu': [3], 'Hf': [4], 'Ta': [5], 'W': [4, 6],
    'Re': [4, 6, 7], 'Os': [4, 8], 'Ir': [3, 4], 'Pt': [2, 4], 'Au': [1, 3], 'Hg': [1, 2],
    'Tl': [1, 3], 'Pb': [2, 4], 'Bi': [3, 5], 'Po': [2, 4], 'At': [-1, 1], 'Rn': [2],
    'Fr': [1], 'Ra': [2], 'Ac': [3], 'Th': [4], 'Pa': [5], 'U': [4, 6], 'Np': [5], 'Pu': [4],
    'Am': [3], 'Cm': [3],
}

# Standard reduction potentials at 298.15 K, in volts vs SHE.
STANDARD_POTENTIALS: List[Dict[str, Any]] = [
    {'id': 'Li+/Li', 'ox': 'Li+', 'red': 'Li', 'electrons': 1, 'e0': -3.04},
    {'id': 'K+/K', 'ox': 'K+', 'red': 'K', 'electrons': 1, 'e0': -2.93},
    {'id': 'Ca2+/Ca', 'ox': 'Ca2+', 'red': 'Ca', 'electrons': 2, 'e0': -2.87},
    {'id': 'Na+/Na', 'ox': 'Na+', 'red': 'Na', 'electrons': 1, 'e0': -2.71},
    {'id': 'Mg2+/Mg', 'ox': 'Mg2+', 'red': 'Mg', 'electrons': 2, 'e0': -2.37},
    {'id': 'Al3+/Al', 'ox': 'Al3+', 'red': 'Al', 'electrons': 3, 'e0': -1.66},
    {'id': 'Zn2+/Zn', 'ox': 'Zn2+', 'red': 'Zn', 'electrons': 2, 'e0': -0.76},
    {'id': 'Cr3+/Cr', 'ox': 'Cr3+', 'red': 'Cr', 'electrons': 3, 'e0': -0.74},
    {'id': 'Fe2+/Fe', 'ox': 'Fe2+', 'red': 'Fe', 'electrons': 2, 'e0': -0.44},
    {'id': 'Ni2+/Ni', 'ox': 'Ni2+', 'red': 'Ni', 'electrons': 2, 'e0': -0.25},
    {'id': 'Sn2+/Sn', 'ox': 'Sn2+', 'red': 'Sn', 'electrons': 2, 'e0': -0.14},
    {'id': 'Pb2+/Pb', 'ox': 'Pb2+', 'red': 'Pb', 'electrons': 2, 'e0': -0.13},
    {'id': 'H+/H2', 'ox': 'H+', 'red': 'H2', 'electrons': 2, 'e0': 0.00},
    {'id': 'Cu2+/Cu', 'ox': 'Cu2+', 'red': 'Cu', 'electrons': 2, 'e0': 0.34},
    {'id': 'I2/I-', 'ox': 'I2', 'red': 'I-', 'electrons': 2, 'e0': 0.54},
    {'id': 'Fe3+/Fe2+', 'ox': 'Fe3+', 'red': 'Fe2+', 'electrons': 1, 'e0': 0.77},
    {'id': 'Ag+/Ag', 'ox': 'Ag+', 'red': 'Ag', 'electrons': 1, 'e0': 0.80},
    {'id': 'Hg2+/Hg', 'ox': 'Hg2+', 'red': 'Hg', 'electrons': 2, 'e0': 0.85},
    {'id': 'Br2/Br-', 'ox': 'Br2', 'red': 'Br-', 'electrons': 2, 'e0': 1.07},
    {'id': 'O2/H2O', 'ox': 'O2', 'red': 'H2O', 'electrons': 4, 'e0': 1.23},
    {'id': 'Cr2O7^2-/Cr3+', 'ox': 'Cr2O7^2-', 'red': 'Cr3+', 'electrons': 6, 'e0': 1.33},
    {'id': 'Cl2/Cl-', 'ox': 'Cl2', 'red': 'Cl-', 'electrons': 2, 'e0': 1.36},
    {'id': 'Au3+/Au', 'ox': 'Au3+', 'red': 'Au', 'electrons': 3, 'e0': 1.50},
    {'id': 'MnO4-/Mn2+', 'ox': 'MnO4-', 'red': 'Mn2+', 'electrons': 5, 'e0': 1.51},
    {'id': 'S2O8^2-/SO4^2-', 'ox': 'S2O8^2-', 'red': 'SO4^2-', 'electrons': 2, 'e0': 2.01},
    {'id': 'F2/F-', 'ox': 'F2', 'red': 'F-', 'electrons': 2, 'e0': 2.87},
]

ACTIVITY_SERIES: List[str] = [
    'Li', 'K', 'Ba', 'Ca', 'Na', 'Mg', 'Al', 'Zn', 'Fe', 'Ni', 'Sn', 'Pb',
    'H', 'Cu', 'Ag', 'Hg', 'Pt', 'Au',
]
HALOGEN_ACTIVITY: List[str] = ['F', 'Cl', 'Br', 'I']


# ---------------------------------------------------------------------------
# Formula parsing helpers
# ---------------------------------------------------------------------------

_SUBSCRIPTS = '₀₁₂₃₄₅₆₇₈₉'
_SUPERSCRIPTS = '⁰¹²³⁴⁵⁶⁷⁸⁹'
_SUP_TO_ASCII = {c: str(i) for i, c in enumerate(_SUPERSCRIPTS)}
_SUB_TO_ASCII = {c: str(i) for i, c in enumerate(_SUBSCRIPTS)}


def normalize_formula_unicode(text: str) -> str:
    """Convert Unicode subscripts/superscripts and charge glyphs to plain form."""
    s = str(text or '').strip()
    s = s.replace('−', '-').replace('–', '-').replace('—', '-')
    # Superscript charge runs such as ²⁺ or ⁻ become ^2+ / ^-.
    def sup_run(m: re.Match) -> str:
        body = ''.join(_SUP_TO_ASCII.get(c, c) for c in m.group(0))
        body = body.replace('+', '+').replace('-', '-')
        return '^' + body
    s = re.sub(r'[⁰¹²³⁴⁵⁶⁷⁸⁹]+[⁺⁻]?|[⁺⁻]', sup_run, s)
    s = ''.join(_SUB_TO_ASCII.get(c, c) for c in s)
    # Mhchem-style ^{2+} / ^2+ are understood by the parser already; ensure
    # braces survive normalize_chem_input's brace stripping.
    s = re.sub(r'\^\{([^{}]*)\}', r'^\1', s)
    return s


def _normalize_formula(formula: str) -> str:
    s = str(formula or '').strip()
    if not s:
        _fail('Missing chemical formula', 'invalid_arguments')
    if len(s) > 500:
        _fail('Chemical formula is too long', 'input_too_long')
    s = normalize_formula_unicode(s)
    s = chem.normalize_chem_input(s)
    s = normalize_formula_unicode(s)
    return s.strip()


def _check_formula_brackets(text: str, formula: str) -> None:
    cleaned = re.sub(r'\((?:s|l|g|aq|cr|am)\)', '', str(text or ''))
    stack: List[str] = []
    pairs = {')': '(', ']': '['}
    for ch in cleaned:
        if ch in '([':
            stack.append(ch)
        elif ch in ')]':
            if not stack or stack[-1] != pairs[ch]:
                _fail(f"Unbalanced brackets in chemical formula {formula!r}", 'formula_error')
            stack.pop()
    if stack:
        _fail(f"Unbalanced brackets in chemical formula {formula!r}", 'formula_error')


def parse_chemical_formula(formula: str) -> Dict[str, Any]:
    """Parse a formula into element counts, charge and phase; validates symbols."""
    text = _normalize_formula(formula)
    if not text:
        _fail('Empty chemical formula', 'invalid_arguments')
    _check_formula_brackets(text, formula)
    try:
        parsed = chem.parse_formula(text)
    except Exception as exc:
        raise CalculatorError(f'Could not parse chemical formula {formula!r}: {exc}', 'formula_error')
    elements = {k: int(v) for k, v in parsed.get('elements', {}).items() if v}
    if not elements:
        _fail(f'No chemical elements found in {formula!r}', 'formula_error')
    unknown = sorted(k for k in elements if k not in chem.ELEMENTS)
    if unknown:
        _fail(f"Unknown element symbol(s): {', '.join(unknown)}", 'unknown_element', symbols=unknown)
    # Guard against silently eating stray characters that are not element symbols.
    leftovers = re.sub(r'[A-Z][a-z]?|\d+|[\(\)\[\]·⋅.\s^+\-{}]|e[+-]|hν|hv', '', text)
    if leftovers and re.search(r'[A-Za-z]', leftovers):
        _fail(f"Could not parse chemical formula {formula!r}", 'formula_error')
    return {
        'formula': text,
        'elements': elements,
        'charge': int(parsed.get('charge', 0) or 0),
        'phases': list(parsed.get('phases', []) or []),
    }


def _molar_mass_decimal(elements: Dict[str, int]) -> Decimal:
    total = Decimal('0')
    for sym, count in elements.items():
        if sym not in ATOMIC_WEIGHTS:
            _fail(f"No atomic weight data for element '{sym}'", 'unknown_element', symbol=sym)
        total += ATOMIC_WEIGHTS[sym] * Decimal(int(count))
    return total


def molar_mass_value(formula: str) -> float:
    parsed = parse_chemical_formula(formula)
    return float(_molar_mass_decimal(parsed['elements']))


def _split_formula_charge(s: str) -> Tuple[str, str, str]:
    """Split a formula into (core, charge magnitude digits, sign).

    A trailing sign is always a charge.  A number before it is a charge
    magnitude only for a monatomic ion (Fe2+ -> Fe²⁺) or when written with an
    explicit caret (SO4^2-); for polyatomic ions such as NO3- or NH4+ the
    number belongs to the formula and the charge magnitude is 1.
    """
    m_charge = re.search(r'(\^?)\{?(\d*)([+\-])\}?\s*$', s)
    if not m_charge:
        return s, '', ''
    core = s[:m_charge.start()]
    explicit_caret = m_charge.group(1) == '^'
    digits = m_charge.group(2) or ''
    sign = m_charge.group(3)
    if not digits:
        return core, '', sign
    if explicit_caret:
        return core, digits, sign
    element_tokens = re.findall(r'[A-Z][a-z]?', core)
    has_brackets = any(ch in core for ch in '()[]')
    has_other_digits = bool(re.search(r'\d', core))
    if len(element_tokens) == 1 and not has_brackets and not has_other_digits:
        return core, digits, sign
    return core + digits, '', sign


def format_formula_unicode(formula: str) -> str:
    """Format a formula with subscript counts and superscript charges."""
    s = _normalize_formula(formula)
    state = ''
    m_state = re.search(r'\((s|l|g|aq|cr|am)\)\s*$', s)
    if m_state:
        state = f'({m_state.group(1)})'
        s = s[:m_state.start()].strip()
    s, charge_mag, charge_sign = _split_formula_charge(s)
    out = []
    i = 0
    while i < len(s):
        ch = s[i]
        if ch.isdigit():
            j = i
            while j < len(s) and s[j].isdigit():
                j += 1
            prev = s[i - 1] if i > 0 else ''
            if prev and (prev.isalpha() or prev in ')]'):
                out.append(''.join(_SUBSCRIPTS[int(d)] for d in s[i:j]))
            else:
                out.append(s[i:j])
            i = j
            continue
        out.append(ch)
        i += 1
    core = ''.join(out)
    if charge_sign:
        mag = '' if charge_mag in ('', '1') else ''.join(_SUP_TO_ASCII_INV[d] for d in charge_mag)
        sup_sign = '⁺' if charge_sign == '+' else '⁻'
        core += mag + sup_sign
    return core + state


_SUP_TO_ASCII_INV = {str(i): c for i, c in enumerate(_SUPERSCRIPTS)}


def format_formula_latex(formula: str) -> str:
    """A simple mhchem/LaTeX representation of a formula for UI fallbacks."""
    s = _normalize_formula(formula)
    state = ''
    m_state = re.search(r'\((s|l|g|aq|cr|am)\)\s*$', s)
    if m_state:
        state = f'({m_state.group(1)})'
        s = s[:m_state.start()].strip()
    s, mag, sign = _split_formula_charge(s)
    charge = f'^{{{mag}{sign}}}' if mag not in ('', '1') else (f'^{{{sign}}}' if sign else '')
    s = re.sub(r'(?<=[A-Za-z\)\]])(\d+)', r'_{\1}', s)
    if state:
        s += f'\\text{{({state[1:-1]})}}'
    return s + charge


def tool_molar_mass(args: Dict[str, Any]) -> Dict[str, Any]:
    formulas = args.get('formulas')
    if isinstance(formulas, list):
        if not formulas:
            _fail("'formulas' must contain at least one formula", 'invalid_arguments')
        results = [tool_molar_mass({'formula': f}) for f in formulas]
        return {'ok': True, 'tool': 'molar_mass', 'results': results,
                'summary': '; '.join(r['summary'] for r in results)}
    formula = _text(args, 'formula', 'input', 'species', 'text', 'query', field='formula')
    parsed = parse_chemical_formula(formula)
    elements = parsed['elements']
    total = _molar_mass_decimal(elements)
    with localcontext() as ctx:
        ctx.prec = 28
        percent = {}
        for sym, count in elements.items():
            part = ATOMIC_WEIGHTS[sym] * Decimal(count)
            percent[sym] = float(part / total * Decimal(100)) if total else 0.0
    mm = float(total)
    verified_elements = {sym: {'count': count, 'atomic_weight': float(ATOMIC_WEIGHTS[sym]),
                               'subtotal': float(ATOMIC_WEIGHTS[sym] * Decimal(count)),
                               'percent': round(percent[sym], 4)}
                         for sym, count in elements.items()}
    display = format_formula_unicode(formula)
    return {
        'ok': True,
        'tool': 'molar_mass',
        'formula': parsed['formula'],
        'display_formula': display,
        'elements': elements,
        'charge': parsed['charge'],
        'molar_mass': round(mm, 6),
        'molar_mass_g_per_mol': round(mm, 6),
        'unit': 'g/mol',
        'formatted': f'{_fmt_sig(mm, 5)} g/mol',
        'percent_composition': {k: round(v, 4) for k, v in percent.items()},
        'percent_composition_display': {k: f'{v:.2f}%' for k, v in percent.items()},
        'element_breakdown': verified_elements,
        'latex': f'M(\\mathrm{{{format_formula_latex(formula).replace("\\text", "")}}}) = {_fmt_sig(mm, 5)}\\ \\mathrm{{g/mol}}',
        'data_source': 'IUPAC/CIAAW 2021 abridged standard atomic weights',
        'summary': f'Molar mass of {display} = {_fmt_sig(mm, 5)} g/mol',
    }


def tool_percent_composition(args: Dict[str, Any]) -> Dict[str, Any]:
    formula = _text(args, 'formula', 'species', 'input', 'text', field='formula')
    res = tool_molar_mass({'formula': formula})
    elements = res['elements']
    total = _molar_mass_decimal(elements)
    with localcontext() as ctx:
        ctx.prec = 28
        rows = []
        for sym, count in elements.items():
            mass = ATOMIC_WEIGHTS[sym] * Decimal(count)
            pct = float(mass / total * Decimal(100))
            rows.append({'element': sym, 'name': ELEMENT_NAMES_ALL.get(sym, sym), 'count': count,
                         'mass': float(mass), 'percent': round(pct, 4),
                         'percent_display': f'{pct:.2f}%'})
    rows.sort(key=lambda r: (-r['percent'], r['element']))
    return {
        'ok': True, 'tool': 'percent_composition', 'formula': res['formula'],
        'display_formula': res['display_formula'], 'molar_mass': res['molar_mass'],
        'percent_composition': {r['element']: r['percent'] for r in rows},
        'percent_composition_display': {r['element']: r['percent_display'] for r in rows},
        'composition': rows,
        'summary': f"Percent composition of {res['display_formula']}: " +
                   ', '.join(f"{r['element']} {r['percent_display']}" for r in rows),
    }


def tool_empirical_formula(args: Dict[str, Any]) -> Dict[str, Any]:
    composition = _arg(args, 'composition', 'percent_composition', 'percents', 'elements', 'input', 'text')
    masses_flag = bool(args.get('masses') or args.get('by_mass'))
    parsed: Dict[str, float] = {}
    if isinstance(composition, dict):
        for k, v in composition.items():
            try:
                parsed[str(k)] = float(v)
            except Exception:
                _fail(f"Invalid percentage for {k!r}", 'invalid_arguments')
    elif isinstance(composition, list):
        for item in composition:
            if not isinstance(item, dict):
                _fail("Each composition item must be an object like {'element': 'C', 'percent': 40.0}", 'invalid_arguments')
            sym = item.get('element') or item.get('symbol')
            val = item.get('percent', item.get('percentage', item.get('mass', item.get('grams'))))
            if not sym or val is None:
                _fail("Each composition item needs 'element' and 'percent' or 'mass'", 'invalid_arguments')
            parsed[str(sym)] = float(val)
    elif isinstance(composition, str):
        text = composition.strip()
        pat = re.compile(r'([A-Z][a-z]?)\s*[:=]?\s*(\d+(?:\.\d+)?)\s*(%|g|mg)?')
        for m in pat.finditer(text):
            sym, val = m.group(1), float(m.group(2))
            if sym not in ATOMIC_WEIGHTS:
                _fail(f"Unknown element symbol '{sym}'", 'unknown_element', symbol=sym)
            parsed[sym] = val
        if not parsed:
            _fail("Could not read composition. Use e.g. 'C 40.0%, H 6.7%, O 53.3%'.", 'invalid_arguments')
    else:
        _fail("Missing 'composition' (object, list or text)", 'invalid_arguments')
    if not parsed:
        _fail('Composition is empty', 'invalid_arguments')
    for sym in parsed:
        if sym not in ATOMIC_WEIGHTS:
            _fail(f"Unknown element symbol '{sym}'", 'unknown_element', symbol=sym)
        if parsed[sym] <= 0:
            _fail(f"Amount for '{sym}' must be positive", 'invalid_arguments')
    total = sum(parsed.values())
    moles = {sym: val / float(ATOMIC_WEIGHTS[sym]) for sym, val in parsed.items()}
    min_moles = min(moles.values())
    ratios = {sym: val / min_moles for sym, val in moles.items()}
    # Find the smallest multiplier that makes all ratios within tolerance of integers.
    best_mult = 1
    best_err = float('inf')
    for mult in range(1, 21):
        err = sum(abs(ratios[s] * mult - round(ratios[s] * mult)) for s in ratios)
        if err < best_err - 1e-12:
            best_err = err
            best_mult = mult
        if err < 0.08:
            best_mult = mult
            break
    counts = {s: max(1, int(round(ratios[s] * best_mult))) for s in ratios}
    g = 0
    for v in counts.values():
        g = math.gcd(g, v)
    if g > 1:
        counts = {s: v // g for s, v in counts.items()}
    order = sorted(counts, key=lambda s: (s != 'C', s != 'H', s))
    emp = ''.join(f"{s}{'' if counts[s] == 1 else counts[s]}" for s in order)
    out: Dict[str, Any] = {
        'ok': True, 'tool': 'empirical_formula', 'composition': parsed,
        'percentages': {s: round(parsed[s] / total * 100, 2) for s in parsed} if not masses_flag else None,
        'mole_ratios': {s: round(moles[s] / min_moles, 4) for s in moles},
        'ratios': {s: counts[s] for s in order},
        'empirical_formula': emp,
        'display_formula': format_formula_unicode(emp),
    }
    molar_mass = _number(args, 'molar_mass', 'molecular_mass', 'molar_mass_g_per_mol')
    if molar_mass is not None and not bool(args.get('percent_only')):
        if molar_mass <= 0:
            _fail('molar_mass must be positive', 'invalid_arguments')
        emp_mass = molar_mass_value(emp)
        n = int(round(molar_mass / emp_mass)) if emp_mass else 1
        n = max(1, n)
        mol_counts = {s: counts[s] * n for s in order}
        molecular = ''.join(f"{s}{'' if mol_counts[s] == 1 else mol_counts[s]}" for s in order)
        out.update({'empirical_formula_mass': round(emp_mass, 4), 'multiplier': n,
                    'molecular_formula': molecular, 'molecular_formula_display': format_formula_unicode(molecular)})
    elif not masses_flag:
        out['note'] = 'Percentages were normalised to 100% for the ratio calculation.'
    summary = f"Empirical formula: {out['display_formula']}"
    if out.get('molecular_formula'):
        summary += f" (molecular formula {out['molecular_formula_display']})"
    out['summary'] = summary
    return out


# ---------------------------------------------------------------------------
# Calculator expression evaluator
# ---------------------------------------------------------------------------

_CALC_TOKEN_RE = re.compile(
    r"""
      (?P<WS>\s+)
    | (?P<HEX>0[xX][0-9a-fA-F]+)
    | (?P<BIN>0[bB][01]+)
    | (?P<OCT>0[oO][0-7]+)
    | (?P<NUM>(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)
    | (?P<IDENT>[A-Za-z_][A-Za-z0-9_]*|π|τ|∞)
    | (?P<OP>\*\*|[+\-*/^(),!%|\[\]])
    | (?P<BAD>.)
    """,
    re.VERBOSE,
)

_FUNC_NAMES = {
    'sin', 'cos', 'tan', 'cot', 'sec', 'csc',
    'asin', 'arcsin', 'acos', 'arccos', 'atan', 'arctan', 'acot', 'arccot',
    'asec', 'arcsec', 'acsc', 'arccsc', 'atan2',
    'sinh', 'cosh', 'tanh', 'coth', 'sech', 'csch',
    'asinh', 'arcsinh', 'acosh', 'arccosh', 'atanh', 'arctanh',
    'exp', 'ln', 'log', 'log10', 'log2', 'sqrt', 'cbrt', 'root4', 'root', 'nthroot',
    'abs', 'floor', 'ceil', 'ceiling', 'round', 'sign', 'trunc', 'frac',
    'factorial', 'gamma', 'erf', 'erfc',
    'ncr', 'npr', 'binomial', 'permutations', 'combinations',
    'gcd', 'lcm', 'mod', 'min', 'max', 'sum',
    'mean', 'median', 'mode', 'stdev', 'stdevp', 'stddev', 'variance', 'varp',
    'normalpdf', 'normpdf', 'normalcdf', 'normcdf', 'binompdf', 'binomcdf',
    'poissonpdf', 'poissoncdf',
    're', 'im', 'arg', 'conj', 'conjugate',
    'to_degrees', 'to_deg', 'to_radians', 'to_rad', 'to_gradians', 'to_grad',
    'rand', 'random', 'randint',
}
_FUNC_ALIASES = {
    'arcsin': 'asin', 'arccos': 'acos', 'arctan': 'atan', 'arccot': 'acot',
    'arcsec': 'asec', 'arccsc': 'acsc', 'arcsinh': 'asinh', 'arccosh': 'acosh',
    'arctanh': 'atanh', 'ceiling': 'ceil', 'nthroot': 'root',
    'binomial': 'ncr', 'combinations': 'ncr', 'permutations': 'npr',
    'stddev': 'stdev', 'normpdf': 'normalpdf', 'normcdf': 'normalcdf',
    'conjugate': 'conj', 'to_deg': 'to_degrees', 'to_rad': 'to_radians',
    'to_grad': 'to_gradians', 'random': 'rand',
}
_CONSTANT_NAMES = {'pi', 'tau', 'inf', 'infinity', 'oo', 'e', 'i'}
_TRIG_DIRECT = {'sin', 'cos', 'tan', 'cot', 'sec', 'csc'}
_TRIG_INVERSE = {'asin', 'acos', 'atan', 'acot', 'asec', 'acsc', 'atan2'}
_TRIG_HYPER = {'sinh', 'cosh', 'tanh', 'coth', 'sech', 'csch'}
_TRIG_INV_HYPER = {'asinh', 'acosh', 'atanh'}


def _normalize_angle_mode(value: Any) -> str:
    s = str(value or 'rad').strip().lower()
    if s in ('deg', 'degree', 'degrees', 'd'):
        return 'deg'
    if s in ('rad', 'radian', 'radians', 'r'):
        return 'rad'
    if s in ('grad', 'gradian', 'gradians', 'gon', 'g'):
        return 'grad'
    _fail(f"Unknown angle mode {value!r}; use 'deg', 'rad' or 'grad'", 'invalid_arguments')


def _normalize_number_format(value: Any) -> str:
    s = str(value or 'auto').strip().lower()
    if s in ('auto', 'normal', 'decimal', 'standard', ''):
        return 'auto'
    if s in ('sci', 'scientific', 'exponent', 'exponential'):
        return 'scientific'
    if s in ('eng', 'engineering'):
        return 'engineering'
    _fail(f"Unknown number format {value!r}; use 'auto', 'scientific' or 'engineering'", 'invalid_arguments')


def _preprocess_calc(text: str) -> str:
    s = str(text or '').strip()
    if len(s) > MAX_INPUT_CHARS:
        _fail(f'Input too long ({len(s)} > {MAX_INPUT_CHARS} characters)', 'input_too_long')
    if s.startswith('$$') and s.endswith('$$') and len(s) >= 4:
        s = s[2:-2]
    elif s.startswith('$') and s.endswith('$') and len(s) >= 2:
        s = s[1:-1]
    s = s.strip()
    if not s:
        _fail('Empty expression', 'invalid_arguments')
    # Unicode superscript runs -> ^(...)
    sup_map = {c: str(i) for i, c in enumerate('⁰¹²³⁴⁵⁶⁷⁸⁹')}
    sup_map['⁻'] = '-'
    sup_map['⁺'] = '+'
    def _sup_repl(m: re.Match) -> str:
        body = ''.join(sup_map.get(c, c) for c in m.group(0))
        return '^(' + body + ')'
    s = re.sub(r'[⁰¹²³⁴⁵⁶⁷⁸⁹⁻⁺]+', _sup_repl, s)
    repl = [
        ('×', '*'), ('·', '*'), ('⋅', '*'), ('∙', '*'), ('÷', '/'),
        ('−', '-'), ('–', '-'), ('—', '-'), ('π', 'pi'), ('τ', 'tau'),
        ('∞', 'inf'), ('√', 'sqrt '), ('∛', 'cbrt '), ('∜', 'root4 '),
        ('°', '*(pi/180)'), ('\u00a0', ' '), ('\u2009', ' '), ('\u200b', ''),
    ]
    for a, b in repl:
        s = s.replace(a, b)
    # A bare leading sign next to a root function still works because sqrt is parsed
    # as a prefix function whose argument is a unary expression.
    return s.strip()


class _CalcTokenizer:
    def __init__(self, text: str):
        self.text = text
        self.tokens: List[Tuple[str, str, int]] = []
        for m in _CALC_TOKEN_RE.finditer(text):
            kind = m.lastgroup or 'BAD'
            if kind == 'WS':
                continue
            if kind == 'BAD':
                _fail(f"Unexpected character {m.group()!r} at position {m.start() + 1}", 'parse_error',
                      position=m.start(), character=m.group())
            self.tokens.append((kind, m.group(), m.start()))


class _CalcParser:
    def __init__(self, text: str, ctx: Dict[str, Any]):
        self.text = text
        self.tokens = _CalcTokenizer(text).tokens
        self.i = 0
        self.ctx = ctx
        self.depth = 0

    def peek(self, offset: int = 0) -> Optional[Tuple[str, str, int]]:
        j = self.i + offset
        return self.tokens[j] if j < len(self.tokens) else None

    def advance(self) -> Tuple[str, str, int]:
        tok = self.tokens[self.i]
        self.i += 1
        return tok

    def expect(self, value: str) -> Tuple[str, str, int]:
        tok = self.peek()
        if tok is None or tok[1] != value:
            found = 'end of input' if tok is None else repr(tok[1])
            pos = len(self.text) if tok is None else tok[2]
            _fail(f"Expected {value!r} but found {found} at position {pos + 1}", 'parse_error', position=pos)
        return self.advance()

    def parse(self):
        if not self.tokens:
            _fail('Empty expression', 'parse_error')
        expr = self.parse_add()
        tok = self.peek()
        if tok is not None:
            _fail(f"Unexpected token {tok[1]!r} at position {tok[2] + 1}", 'parse_error', position=tok[2])
        return expr

    def parse_add(self):
        left = self.parse_mul()
        while True:
            tok = self.peek()
            if tok and tok[0] == 'OP' and tok[1] in ('+', '-'):
                self.advance()
                right = self.parse_mul()
                left = left + right if tok[1] == '+' else left - right
            else:
                break
        return left

    def _starts_atom(self, tok: Optional[Tuple[str, str, int]]) -> bool:
        if tok is None:
            return False
        if tok[0] in ('NUM', 'HEX', 'BIN', 'OCT', 'IDENT'):
            return True
        return tok[0] == 'OP' and tok[1] in ('(', '[', '|')

    def parse_mul(self):
        left = self.parse_unary()
        while True:
            tok = self.peek()
            if tok is None:
                break
            if tok[0] == 'OP' and tok[1] in ('*', '/'):
                self.advance()
                right = self.parse_unary()
                if tok[1] == '*':
                    left = left * right
                else:
                    if _sympy_is_zero(right):
                        _fail('Division by zero', 'division_by_zero')
                    left = left / right
            elif tok[0] == 'IDENT' and tok[1].lower() == 'mod':
                self.advance()
                right = self.parse_unary()
                left = self._mod(left, right)
            elif self._starts_atom(tok):
                # Implicit multiplication: 2x, 2(3+4), 2sin(30)
                right = self.parse_unary()
                left = left * right
            else:
                break
        return left

    def parse_unary(self):
        tok = self.peek()
        if tok and tok[0] == 'OP' and tok[1] in ('+', '-'):
            self.advance()
            val = self.parse_unary()
            return val if tok[1] == '+' else -val
        return self.parse_power()

    def parse_power(self):
        base = self.parse_postfix()
        tok = self.peek()
        if tok and tok[0] == 'OP' and tok[1] in ('^', '**'):
            self.advance()
            exponent = self.parse_unary()  # right associative, allows 2^-3
            if base.is_Integer and exponent.is_Integer:
                exp_i = int(exponent)
                if abs(exp_i) > 10000:
                    _fail('Exponent is too large to evaluate exactly', 'result_too_large')
                if base != 0 and base != 1 and base != -1 and exp_i > 0:
                    digits = exp_i * math.log10(abs(int(base)))
                    if digits > 4000:
                        _fail('Result would have too many digits to display (limit 4000)', 'result_too_large')
            return base ** exponent
        return base

    def parse_postfix(self):
        value = self.parse_atom()
        while True:
            tok = self.peek()
            if tok and tok[0] == 'OP' and tok[1] == '!':
                self.advance()
                if not value.is_Integer:
                    _fail('Factorial requires a non-negative integer', 'invalid_arguments')
                n = int(value)
                if n < 0:
                    _fail('Factorial requires a non-negative integer', 'invalid_arguments')
                if n > 1000:
                    _fail('Factorial argument is too large (maximum 1000)', 'result_too_large')
                value = sp.factorial(value)
            elif tok and tok[0] == 'OP' and tok[1] == '%':
                self.advance()
                value = value / sp.Integer(100)
            else:
                break
        return value

    def parse_atom(self):
        tok = self.peek()
        if tok is None:
            _fail('Unexpected end of expression', 'parse_error')
        kind, value, pos = tok
        if kind == 'NUM':
            self.advance()
            try:
                frac = Fraction(Decimal(value))
            except (InvalidOperation, ValueError):
                _fail(f'Invalid number {value!r} at position {pos + 1}', 'parse_error', position=pos)
            return sp.Rational(frac.numerator, frac.denominator)
        if kind == 'HEX':
            self.advance()
            return sp.Integer(int(value, 16))
        if kind == 'BIN':
            self.advance()
            return sp.Integer(int(value, 2))
        if kind == 'OCT':
            self.advance()
            return sp.Integer(int(value, 8))
        if kind == 'IDENT':
            self.advance()
            name = value
            low = name.lower()
            nxt = self.peek()
            if nxt and nxt[0] == 'OP' and nxt[1] == '(':
                args = self._parse_arg_list()
                return self._call(name, args, pos)
            if low in _FUNC_NAMES:
                arg = self.parse_unary()
                return self._call(name, [arg], pos)
            if low in _CONSTANT_NAMES:
                return self._constant(low, name)
            variables = self.ctx.get('variables') or {}
            if name in variables:
                return variables[name]
            if low in variables:
                return variables[low]
            return sp.Symbol(name)
        if kind == 'OP' and value == '(':
            self.advance()
            self.depth += 1
            if self.depth > 100:
                _fail('Expression nesting is too deep', 'parse_error', position=pos)
            inner = self.parse_add()
            self.depth -= 1
            self.expect(')')
            return inner
        if kind == 'OP' and value == '[':
            self.advance()
            self.depth += 1
            inner = self.parse_add()
            self.depth -= 1
            self.expect(']')
            return inner
        if kind == 'OP' and value == '|':
            self.advance()
            inner = self.parse_add()
            self.expect('|')
            return sp.Abs(inner)
        _fail(f"Unexpected token {value!r} at position {pos + 1}", 'parse_error', position=pos)

    def _parse_arg_list(self) -> List[Any]:
        self.expect('(')
        args: List[Any] = []
        if self.peek() and self.peek()[1] == ')':
            self.advance()
            return args
        while True:
            args.append(self.parse_add())
            tok = self.peek()
            if tok and tok[0] == 'OP' and tok[1] == ',':
                self.advance()
                continue
            self.expect(')')
            break
        return args

    def _constant(self, low: str, original: str):
        if low == 'pi':
            return sp.pi
        if low == 'tau':
            return 2 * sp.pi
        if low in ('inf', 'infinity', 'oo'):
            return sp.oo
        if low == 'e':
            return sp.E
        if low == 'i':
            return sp.I
        return sp.Symbol(original)

    def _mod(self, a, b):
        if _sympy_is_zero(b):
            _fail('Modulo by zero', 'division_by_zero')
        if a.is_Number and b.is_Number:
            try:
                return a - b * sp.floor(a / b)
            except Exception:
                pass
        return sp.Mod(a, b)

    def _call(self, name: str, args: List[Any], pos: int):
        low = name.lower()
        canonical = _FUNC_ALIASES.get(low, low)
        if canonical not in _FUNC_NAMES and low not in _FUNC_NAMES:
            _fail(f"Unknown function '{name}'", 'unknown_function', function=name)
        try:
            return _apply_calc_function(canonical, args, self.ctx)
        except CalculatorError:
            raise
        except Exception as exc:
            raise CalculatorError(f"Could not evaluate {name}(...): {exc}", 'math_error')


def _sympy_is_zero(expr: Any) -> bool:
    try:
        return bool(expr == 0 or expr.is_zero is True)
    except Exception:
        return False


def _require_arity(name: str, args: List[Any], counts: Iterable[int]) -> None:
    allowed = tuple(counts)
    if len(args) not in allowed:
        expected = ' or '.join(str(c) for c in allowed)
        _fail(f'{name} expects {expected} argument(s), got {len(args)}', 'invalid_arguments')


def _as_int_node(expr: Any, name: str, index: int = 1) -> int:
    try:
        if not expr.is_Integer:
            raise ValueError
        return int(expr)
    except Exception:
        _fail(f'{name}: argument {index} must be an integer', 'invalid_arguments')


def _angle_arg(arg: Any, ctx: Dict[str, Any]):
    mode = ctx.get('angle_mode', 'rad')
    if mode == 'deg':
        return arg * sp.pi / 180
    if mode == 'grad':
        return arg * sp.pi / 200
    return arg


def _angle_result(value: Any, ctx: Dict[str, Any]):
    mode = ctx.get('angle_mode', 'rad')
    if mode == 'deg':
        return value * 180 / sp.pi
    if mode == 'grad':
        return value * 200 / sp.pi
    return value


def _nth_root(n: Any, x: Any):
    if not n.is_Integer:
        _fail('root: the index must be an integer', 'invalid_arguments')
    k = int(n)
    if k == 0:
        _fail('root: the index cannot be zero', 'invalid_arguments')
    if k == 2:
        return sp.sqrt(x)
    if k % 2 == 1 and x.is_number and x.is_real is False:
        return x ** sp.Rational(1, k)
    if k % 2 == 1 and x.is_negative:
        return -((-x) ** sp.Rational(1, k))
    return x ** sp.Rational(1, k)


def _round_node(x: Any, ndigits: Any = None):
    n = 0 if ndigits is None else _as_int_node(ndigits, 'round', 2)
    n = max(-12, min(12, n))
    scale = sp.Integer(10) ** n
    sign = sp.Integer(1)
    if x.is_negative:
        sign = sp.Integer(-1)
        x = -x
    rounded = sp.floor(x * scale + sp.Rational(1, 2)) / scale
    return sign * rounded


def _stats_values(args: List[Any], name: str) -> List[Any]:
    if not args:
        _fail(f'{name} expects at least one value', 'invalid_arguments')
    return list(args)


def _apply_calc_function(name: str, args: List[Any], ctx: Dict[str, Any]):
    if name in _TRIG_DIRECT:
        _require_arity(name, args, (1,))
        fn = {'sin': sp.sin, 'cos': sp.cos, 'tan': sp.tan, 'cot': sp.cot,
              'sec': sp.sec, 'csc': sp.csc}[name]
        return fn(_angle_arg(args[0], ctx))
    if name in _TRIG_INVERSE:
        if name == 'atan2':
            _require_arity(name, args, (2,))
            return _angle_result(sp.atan2(args[0], args[1]), ctx)
        _require_arity(name, args, (1,))
        fn = {'asin': sp.asin, 'acos': sp.acos, 'atan': sp.atan, 'acot': sp.acot,
              'asec': sp.asec, 'acsc': sp.acsc}[name]
        return _angle_result(fn(args[0]), ctx)
    if name in _TRIG_HYPER:
        _require_arity(name, args, (1,))
        fn = {'sinh': sp.sinh, 'cosh': sp.cosh, 'tanh': sp.tanh, 'coth': sp.coth,
              'sech': sp.sech, 'csch': sp.csch}[name]
        return fn(args[0])
    if name in _TRIG_INV_HYPER:
        _require_arity(name, args, (1,))
        fn = {'asinh': sp.asinh, 'acosh': sp.acosh, 'atanh': sp.atanh}[name]
        return fn(args[0])
    if name == 'exp':
        _require_arity(name, args, (1,))
        return sp.exp(args[0])
    if name == 'ln':
        _require_arity(name, args, (1,))
        if _sympy_is_zero(args[0]):
            _fail('ln(0) is undefined', 'math_error')
        return sp.log(args[0])
    if name == 'log':
        if len(args) == 1:
            if _sympy_is_zero(args[0]):
                _fail('log(0) is undefined', 'math_error')
            return sp.log(args[0], 10)
        _require_arity(name, args, (2,))
        return sp.log(args[0], args[1])
    if name == 'log10':
        _require_arity(name, args, (1,))
        return sp.log(args[0], 10)
    if name == 'log2':
        _require_arity(name, args, (1,))
        return sp.log(args[0], 2)
    if name == 'sqrt':
        _require_arity(name, args, (1,))
        return sp.sqrt(args[0])
    if name == 'cbrt':
        _require_arity(name, args, (1,))
        return _nth_root(sp.Integer(3), args[0])
    if name == 'root4':
        _require_arity(name, args, (1,))
        return _nth_root(sp.Integer(4), args[0])
    if name == 'root':
        _require_arity(name, args, (2,))
        return _nth_root(args[0], args[1])
    if name == 'abs':
        _require_arity(name, args, (1,))
        return sp.Abs(args[0])
    if name == 'floor':
        _require_arity(name, args, (1,))
        return sp.floor(args[0])
    if name == 'ceil':
        _require_arity(name, args, (1,))
        return sp.ceiling(args[0])
    if name == 'round':
        _require_arity(name, args, (1, 2))
        return _round_node(args[0], args[1] if len(args) == 2 else None)
    if name == 'sign':
        _require_arity(name, args, (1,))
        return sp.sign(args[0])
    if name == 'trunc':
        _require_arity(name, args, (1,))
        return sp.floor(args[0]) if args[0].is_negative is not True else sp.ceiling(args[0])
    if name == 'frac':
        _require_arity(name, args, (1,))
        return args[0] - sp.floor(args[0])
    if name == 'factorial':
        _require_arity(name, args, (1,))
        n = _as_int_node(args[0], 'factorial')
        if n < 0:
            _fail('factorial expects a non-negative integer', 'invalid_arguments')
        if n > 1000:
            _fail('Factorial argument is too large (maximum 1000)', 'result_too_large')
        return sp.factorial(n)
    if name == 'gamma':
        _require_arity(name, args, (1,))
        return sp.gamma(args[0])
    if name == 'erf':
        _require_arity(name, args, (1,))
        return sp.erf(args[0])
    if name == 'erfc':
        _require_arity(name, args, (1,))
        return sp.erfc(args[0])
    if name in ('ncr', 'npr'):
        _require_arity(name, args, (2,))
        n = _as_int_node(args[0], name)
        r = _as_int_node(args[1], name, 2)
        if n < 0 or r < 0:
            _fail(f'{name} expects non-negative integers', 'invalid_arguments')
        if r > n:
            return sp.Integer(0)
        c = sp.binomial(n, r)
        return c if name == 'ncr' else c * sp.factorial(r)
    if name in ('gcd', 'lcm'):
        if len(args) < 2:
            _fail(f'{name} expects at least two arguments', 'invalid_arguments')
        vals = [_as_int_node(a, name, i + 1) for i, a in enumerate(args)]
        out = vals[0]
        for v in vals[1:]:
            out = sp.gcd(out, v) if name == 'gcd' else sp.lcm(out, v)
        return sp.Integer(out)
    if name == 'mod':
        _require_arity(name, args, (2,))
        if _sympy_is_zero(args[1]):
            _fail('Modulo by zero', 'division_by_zero')
        return args[0] - args[1] * sp.floor(args[0] / args[1])
    if name in ('min', 'max'):
        if not args:
            _fail(f'{name} expects at least one argument', 'invalid_arguments')
        return sp.Min(*args) if name == 'min' else sp.Max(*args)
    if name == 'sum':
        if not args:
            _fail('sum expects at least one argument', 'invalid_arguments')
        return sum(args)
    if name in ('mean', 'median', 'mode', 'stdev', 'stdevp', 'variance', 'varp'):
        vals = _stats_values(args, name)
        n = len(vals)
        if name == 'mean':
            return sum(vals) / sp.Integer(n)
        if name == 'median':
            ordered = sorted(vals, key=lambda v: float(sp.N(v, 20)))
            mid = n // 2
            if n % 2:
                return ordered[mid]
            return (ordered[mid - 1] + ordered[mid]) / sp.Integer(2)
        if name == 'mode':
            counts: Dict[str, Tuple[Any, int]] = {}
            for v in vals:
                key = str(v)
                prev = counts.get(key)
                counts[key] = (v, (prev[1] if prev else 0) + 1)
            best = max(c[1] for c in counts.values())
            modes = [c[0] for c in counts.values() if c[1] == best]
            if len(modes) == 1:
                return modes[0]
            _fail(f'No unique mode; modes are {", ".join(str(m) for m in modes)}', 'no_unique_mode',
                  modes=[str(m) for m in modes])
        mean = sum(vals) / sp.Integer(n)
        if name in ('variance', 'varp'):
            denom = n - 1 if name == 'variance' else n
            if denom <= 0:
                _fail(f'{name} requires at least two values', 'invalid_arguments')
            return sum((v - mean) ** 2 for v in vals) / sp.Integer(denom)
        denom = n - 1 if name == 'stdev' else n
        if denom <= 0:
            _fail(f'{name} requires at least two values', 'invalid_arguments')
        var = sum((v - mean) ** 2 for v in vals) / sp.Integer(denom)
        return sp.sqrt(var)
    if name in ('normalpdf', 'normalcdf'):
        if name == 'normalpdf':
            _require_arity(name, args, (1, 3))
            x = args[0]
            mu = args[1] if len(args) >= 2 else sp.Integer(0)
            sigma = args[2] if len(args) >= 3 else sp.Integer(1)
            if _sympy_is_zero(sigma):
                _fail('normalpdf: sigma must be non-zero', 'invalid_arguments')
            return sp.exp(-((x - mu) ** 2) / (2 * sigma ** 2)) / (sigma * sp.sqrt(2 * sp.pi))
        _require_arity(name, args, (1, 3, 4))
        if len(args) == 4:
            lo, hi, mu, sigma = args
            if _sympy_is_zero(sigma):
                _fail('normalcdf: sigma must be non-zero', 'invalid_arguments')
            return (sp.erf((hi - mu) / (sigma * sp.sqrt(2))) - sp.erf((lo - mu) / (sigma * sp.sqrt(2)))) / 2
        x = args[0]
        mu = args[1] if len(args) >= 2 else sp.Integer(0)
        sigma = args[2] if len(args) >= 3 else sp.Integer(1)
        if _sympy_is_zero(sigma):
            _fail('normalcdf: sigma must be non-zero', 'invalid_arguments')
        return (1 + sp.erf((x - mu) / (sigma * sp.sqrt(2)))) / 2
    if name in ('binompdf', 'binomcdf'):
        _require_arity(name, args, (3,))
        n = _as_int_node(args[0], name)
        p = args[1]
        k = _as_int_node(args[2], name, 3)
        if n < 0 or k < 0:
            _fail(f'{name}: n and k must be non-negative integers', 'invalid_arguments')
        def pmf(j: int):
            if j < 0 or j > n:
                return sp.Integer(0)
            return sp.binomial(n, j) * p ** j * (1 - p) ** (n - j)
        if name == 'binompdf':
            return pmf(k)
        return sum(pmf(j) for j in range(0, min(k, n) + 1))
    if name in ('poissonpdf', 'poissoncdf'):
        _require_arity(name, args, (2,))
        lam = args[0]
        k = _as_int_node(args[1], name, 2)
        if k < 0:
            _fail(f'{name}: k must be a non-negative integer', 'invalid_arguments')
        def pmf(j: int):
            return sp.exp(-lam) * lam ** j / sp.factorial(j)
        if name == 'poissonpdf':
            return pmf(k)
        return sum(pmf(j) for j in range(0, k + 1))
    if name == 're':
        _require_arity(name, args, (1,))
        return sp.re(args[0])
    if name == 'im':
        _require_arity(name, args, (1,))
        return sp.im(args[0])
    if name == 'arg':
        _require_arity(name, args, (1,))
        return _angle_result(sp.arg(args[0]), ctx)
    if name == 'conj':
        _require_arity(name, args, (1,))
        return sp.conjugate(args[0])
    if name == 'to_degrees':
        _require_arity(name, args, (1,))
        return args[0] * 180 / sp.pi
    if name == 'to_radians':
        _require_arity(name, args, (1,))
        return args[0] * sp.pi / 180
    if name == 'to_gradians':
        _require_arity(name, args, (1,))
        return args[0] * 200 / sp.pi
    if name in ('rand', 'randint'):
        import random
        seed = ctx.get('seed')
        rng = random.Random(seed) if seed is not None else random.Random()
        if name == 'rand':
            _require_arity(name, args, (0, 2))
            if len(args) == 2:
                lo = float(sp.N(args[0], 20))
                hi = float(sp.N(args[1], 20))
                return sp.Float(rng.uniform(lo, hi), 20)
            return sp.Float(rng.random(), 20)
        _require_arity(name, args, (2,))
        lo = _as_int_node(args[0], name)
        hi = _as_int_node(args[1], name, 2)
        if hi < lo:
            _fail('randint: upper bound must be >= lower bound', 'invalid_arguments')
        return sp.Integer(rng.randint(lo, hi))
    _fail(f"Unknown function '{name}'", 'unknown_function', function=name)


def _format_exact(expr: Any) -> Tuple[str, bool]:
    """Return (text, is_exact_number)."""
    if expr == sp.oo:
        return '∞', False
    if expr == -sp.oo:
        return '-∞', False
    if expr.is_Integer:
        return str(int(expr)), True
    if expr.is_Rational:
        return f'{int(expr.p)}/{int(expr.q)}', True
    if expr.is_number and expr.has(sp.I):
        try:
            re_part, im_part = sp.expand(expr).as_real_imag()
            if re_part.is_Rational and im_part.is_Rational:
                return _format_complex_rationals(re_part, im_part), True
        except Exception:
            pass
    try:
        text = sp.sstr(expr)
    except Exception:
        text = str(expr)
    text = text.replace('**', '^').replace('*I', 'i').replace(' I', ' i')
    if text == 'I':
        text = 'i'
    return text, False


def _format_rational(q) -> str:
    if q.is_Integer:
        return str(int(q))
    return f'{int(q.p)}/{int(q.q)}'


def _format_complex_rationals(re_part, im_part) -> str:
    re_zero = re_part == 0
    im_zero = im_part == 0
    if im_zero:
        return _format_rational(re_part)
    mag = abs(im_part)
    if mag == 1:
        im_text = 'i'
    else:
        im_text = _format_rational(mag) + 'i'
    if re_zero:
        return ('-' if im_part < 0 else '') + im_text
    sign = '+' if im_part > 0 else '-'
    return _format_rational(re_part) + sign + im_text


def _terminating_decimal(q) -> Optional[str]:
    """Exact fixed decimal string for a rational whose denominator is 2^a 5^b."""
    den = int(q.q)
    num = int(q.p)
    d = den
    twos = fives = 0
    while d % 2 == 0:
        d //= 2
        twos += 1
    while d % 5 == 0:
        d //= 5
        fives += 1
    if d != 1:
        return None
    places = max(twos, fives)
    with localcontext() as ctx:
        ctx.prec = max(60, len(str(abs(num))) + places + 10)
        value = Decimal(num) / Decimal(den)
        text = format(value, 'f')
    if '.' in text:
        text = text.rstrip('0').rstrip('.')
    if text in ('', '-0'):
        text = '0'
    return text


def _mpf_of(expr: Any, mpmath_mod):
    if expr.is_Integer:
        return mpmath_mod.mpf(int(expr))
    if expr.is_Rational:
        return mpmath_mod.mpf(int(expr.p)) / mpmath_mod.mpf(int(expr.q))
    approx = sp.N(expr, mpmath_mod.mp.dps + 10)
    return mpmath_mod.mpf(str(approx))


def _format_mpf(value, precision: int, number_format: str, mpmath_mod) -> str:
    if not mpmath_mod.isfinite(value):
        return '∞' if value > 0 else ('-∞' if value < 0 else 'NaN')
    if value == 0:
        return '0'
    if number_format == 'scientific':
        exp = int(mpmath_mod.floor(mpmath_mod.log10(abs(value))))
        mant = value / mpmath_mod.power(10, exp)
        ms = mpmath_mod.nstr(mant, precision, strip_zeros=True)
        if 'e' in ms or 'E' in ms:
            ms = ms.split('e')[0].split('E')[0]
        return f'{ms}e{exp:+03d}'
    if number_format == 'engineering':
        exp = int(mpmath_mod.floor(mpmath_mod.log10(abs(value))))
        exp3 = (exp // 3) * 3
        mant = value / mpmath_mod.power(10, exp3)
        ms = mpmath_mod.nstr(mant, precision, strip_zeros=True)
        if 'e' in ms or 'E' in ms:
            ms = ms.split('e')[0].split('E')[0]
        return f'{ms}e{exp3:+03d}'
    text = mpmath_mod.nstr(value, precision, strip_zeros=True)
    text = re.sub(r'^([+-]?\d+)\.0+$', r'\1', text)
    text = re.sub(r'([0-9])e([+-]?)0*(\d)', lambda m: f'{m.group(1)}e{m.group(2)}{m.group(3)}', text)
    return text


def _format_decimal(expr: Any, precision: int, number_format: str) -> Tuple[Optional[str], Optional[Any]]:
    """Return (decimal string, numeric float/complex/dict) for a numeric expression."""
    try:
        import mpmath as mpmath_mod
    except Exception:  # pragma: no cover
        mpmath_mod = None
    if expr.free_symbols or expr in (sp.oo, -sp.oo, sp.zoo, sp.nan):
        return None, None
    if mpmath_mod is not None:
        mpmath_mod.mp.dps = max(30, precision + 20)
        try:
            re_part, im_part = sp.expand(expr).as_real_imag()
        except Exception:
            re_part, im_part = expr, sp.Integer(0)
        has_imag = not _sympy_is_zero(im_part)
        # Exact shortcut for real rationals / terminating decimals in normal format.
        if not has_imag and number_format == 'auto' and re_part.is_Rational:
            exact_dec = _terminating_decimal(re_part)
            if exact_dec is not None:
                sig = re.sub(r'[-.]', '', exact_dec).lstrip('0')
                if len(sig) <= max(precision, 1) or (re_part.is_Integer and abs(int(re_part)) < 10 ** max(precision, 15)):
                    num = float(re_part.p) / float(re_part.q) if re_part.is_Rational else float(re_part)
                    return exact_dec, (int(re_part) if re_part.is_Integer else num)
        try:
            re_val = _mpf_of(re_part, mpmath_mod)
            im_val = _mpf_of(im_part, mpmath_mod) if has_imag else mpmath_mod.mpf(0)
        except Exception:
            return None, None
        tol = mpmath_mod.power(10, -(precision + 5))
        if has_imag and abs(im_val) < tol:
            has_imag = False
        re_text = _format_mpf(re_val, precision, number_format, mpmath_mod)
        if not has_imag:
            try:
                numeric: Any = float(re_val)
            except Exception:
                numeric = None
            return re_text, numeric
        im_text = _format_mpf(abs(im_val), precision, number_format, mpmath_mod)
        if abs(abs(im_val) - 1) < tol:
            im_body = 'i'
        else:
            im_body = im_text + 'i'
        sign = '+' if im_val > 0 else '-'
        if abs(re_val) < tol:
            dec_text = ('-' if im_val < 0 else '') + im_body
        else:
            dec_text = re_text + sign + im_body
        try:
            numeric = {'real': float(re_val), 'imag': float(im_val)}
        except Exception:
            numeric = None
        return dec_text, numeric
    # Fallback without mpmath
    try:
        val = complex(sp.N(expr, precision + 5))
    except Exception:
        return None, None
    if abs(val.imag) < 1e-12:
        return f'{val.real:.{precision}g}', val.real
    return f'{val.real:.{precision}g}{"+" if val.imag >= 0 else "-"}{abs(val.imag):.{precision}g}i', {'real': val.real, 'imag': val.imag}


def _latex_decimal(text: Optional[str]) -> Optional[str]:
    if not text:
        return None
    m = re.match(r'^([+-]?[0-9.]+)e([+-]?\d+)$', text)
    if m:
        return f'{m.group(1)}\\times 10^{{{int(m.group(2))}}}'
    return text


def _parse_calc_value(value: Any, angle_mode: str, variables: Dict[str, Any], seed: Any):
    if isinstance(value, bool):
        _fail('Variables must be numbers or expressions', 'invalid_arguments')
    if isinstance(value, (int, float)):
        return sp.Rational(str(value))
    text = str(value).strip()
    return _parse_calc_text(_preprocess_calc(text), angle_mode, variables, seed, complex_mode=True)


def _parse_calc_text(pre: str, angle_mode: str, variables: Dict[str, Any], seed: Any,
                     complex_mode: bool = True):
    ctx = {'angle_mode': angle_mode, 'complex_mode': bool(complex_mode), 'variables': variables, 'seed': seed}
    try:
        return _CalcParser(pre, ctx).parse()
    except CalculatorError:
        raise
    except RecursionError:
        _fail('Expression nesting is too deep', 'parse_error')
    except Exception as exc:
        _fail(f'Could not parse expression: {exc}', 'parse_error')


def evaluate_expression(text: str, args: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Evaluate a calculator expression exactly and decimally."""
    args = args or {}
    if sp is None:
        raise CalculatorError('SymPy is not installed; exact evaluation is unavailable', 'dependency_missing')
    raw = _text(args, 'expression', 'input', 'text', 'query', 'latex', field='expression') if text is None else str(text)
    if not raw.strip():
        _fail('Empty expression', 'invalid_arguments')
    if len(raw) > MAX_INPUT_CHARS:
        _fail(f'Input too long ({len(raw)} > {MAX_INPUT_CHARS} characters)', 'input_too_long')
    angle_mode = _normalize_angle_mode(_arg(args, 'angle_mode', 'angle', 'mode', default='rad'))
    number_format = _normalize_number_format(_arg(args, 'number_format', 'format', 'output_format', default='auto'))
    precision = _number(args, 'precision', 'digits', 'significant_digits', default=10)
    precision_i = int(precision) if precision is not None else 10
    if precision_i < 1 or precision_i > 50:
        _fail('precision must be between 1 and 50 digits', 'invalid_arguments')
    complex_mode = args.get('complex_mode', args.get('complex', True))
    if isinstance(complex_mode, str):
        complex_mode = complex_mode.strip().lower() not in ('false', '0', 'no', 'off')
    variables: Dict[str, Any] = {}
    raw_vars = args.get('variables')
    if isinstance(raw_vars, dict):
        for key, value in raw_vars.items():
            variables[str(key)] = _parse_calc_value(value, angle_mode, {}, args.get('seed'))
    if 'ans' in args and args['ans'] is not None:
        ans_val = _parse_calc_value(args['ans'], angle_mode, {}, args.get('seed'))
        variables['ans'] = ans_val
        variables['Ans'] = ans_val
    pre = _preprocess_calc(raw)
    if re.search(r'(?<![<>=!])=(?!=)', pre):
        _fail("'=' is not valid inside calculate; use solve_equation for equations or '==' for a comparison", 'invalid_expression')
    normalized = pre
    expr = _parse_calc_text(pre, angle_mode, variables, args.get('seed'), complex_mode=bool(complex_mode))
    # Light simplification; guard against pathological expressions.
    try:
        ops = sp.count_ops(expr)
        if ops < 5000:
            target = sp.expand(expr) if expr.is_number else expr
            simplified = sp.simplify(target)
            if sp.count_ops(simplified) <= max(20000, ops * 4):
                expr = simplified
    except Exception:
        pass
    if expr in (sp.zoo, sp.nan) or expr.has(sp.zoo, sp.nan):
        _fail('Result is undefined (division by zero or invalid operation)', 'math_error')
    free = sorted({str(s) for s in expr.free_symbols})
    if free:
        exact_text, is_exact = _format_exact(expr)
        try:
            latex_text = sp.latex(expr)
        except Exception:
            latex_text = exact_text
        return {
            'ok': True, 'tool': 'calculate', 'input': raw, 'expression': normalized,
            'result': exact_text, 'exact': exact_text, 'decimal': None,
            'result_latex': latex_text, 'decimal_latex': None,
            'numeric': None, 'is_numeric': False, 'is_exact': is_exact,
            'symbols': free, 'angle_mode': angle_mode, 'precision': precision_i,
            'number_format': number_format,
            'steps': [
                {'rule': 'Parse expression', 'detail': normalized, 'latex': latex_text},
                {'rule': 'Simplify', 'detail': exact_text, 'latex': latex_text},
            ],
            'summary': f'{raw} = {exact_text}',
        }
    is_complex = False
    try:
        is_complex = not _sympy_is_zero(sp.im(expr))
    except Exception:
        is_complex = False
    if is_complex and not complex_mode:
        _fail('The result is complex; enable complex mode to display it', 'complex_result')
    exact_text, is_exact = _format_exact(expr)
    decimal_text, numeric = _format_decimal(expr, precision_i, number_format)
    input_has_decimal = bool(re.search(r'\d\.|\.\d|\d[eE][+-]?\d', raw))
    if input_has_decimal and decimal_text is not None:
        result_text = decimal_text
    else:
        result_text = exact_text
    try:
        latex_text = sp.latex(expr)
    except Exception:
        latex_text = exact_text
    return {
        'ok': True, 'tool': 'calculate', 'input': raw, 'expression': normalized,
        'result': result_text, 'exact': exact_text, 'decimal': decimal_text,
        'result_latex': latex_text, 'decimal_latex': _latex_decimal(decimal_text),
        'numeric': numeric, 'is_numeric': True, 'is_exact': is_exact,
        'complex': is_complex, 'angle_mode': angle_mode, 'precision': precision_i,
        'number_format': number_format,
        'steps': [
            {'rule': 'Parse expression', 'detail': normalized, 'latex': latex_text},
            {'rule': 'Evaluate exactly', 'detail': exact_text, 'latex': latex_text},
            {'rule': 'Decimal value', 'detail': decimal_text or exact_text, 'latex': _latex_decimal(decimal_text) or latex_text},
        ],
        'summary': f'{raw} = {result_text}',
    }


def tool_calculate(args: Dict[str, Any]) -> Dict[str, Any]:
    expressions = args.get('expressions')
    if isinstance(expressions, list):
        if not expressions:
            _fail("'expressions' must contain at least one expression", 'invalid_arguments')
        results = []
        for item in expressions:
            item_args = dict(args)
            item_args.pop('expressions', None)
            try:
                results.append(evaluate_expression(str(item), item_args))
            except CalculatorError as exc:
                results.append({'ok': False, 'tool': 'calculate', 'input': str(item),
                                'error': {'code': exc.code, 'message': exc.message},
                                'error_message': exc.message})
        ok = all(r.get('ok') for r in results)
        return {'ok': ok, 'tool': 'calculate', 'results': results,
                'summary': f'Evaluated {len(results)} expression(s)'}
    text = _text(args, 'expression', 'input', 'text', 'query', 'latex', field='expression')
    return evaluate_expression(text, args)


# ---------------------------------------------------------------------------
# Number bases and physical constants
# ---------------------------------------------------------------------------

_BASE_DIGITS = '0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ'


def _base_convert_value(raw: Any, from_base: int) -> int:
    if isinstance(raw, bool):
        _fail('value must be a number or string', 'invalid_arguments')
    if isinstance(raw, int):
        return raw
    text = str(raw).strip().replace('_', '').replace(' ', '')
    if not text:
        _fail('Missing value to convert', 'invalid_arguments')
    sign = -1 if text.startswith('-') else 1
    if text[:1] in '+-':
        text = text[1:]
    low = text.lower()
    if low.startswith('0x'):
        return sign * int(low[2:], 16)
    if low.startswith('0b'):
        return sign * int(low[2:], 2)
    if low.startswith('0o'):
        return sign * int(low[2:], 8)
    if from_base == 10:
        # Accept a decimal string with an optional fractional part.
        if '.' in text:
            frac = Fraction(Decimal(text)) * sign
            if frac.denominator != 1:
                _fail('Base conversion requires an integer value', 'invalid_arguments')
            return int(frac)
        try:
            return sign * int(text, 10)
        except ValueError:
            _fail(f'Invalid base-10 value {raw!r}', 'invalid_arguments')
    try:
        return sign * int(text, from_base)
    except ValueError:
        _fail(f'Invalid base-{from_base} value {raw!r}', 'invalid_arguments')


def _to_base_string(value: int, base: int) -> str:
    if base < 2 or base > 36:
        _fail('base must be between 2 and 36', 'invalid_arguments')
    if value == 0:
        return '0'
    sign = '-' if value < 0 else ''
    n = abs(value)
    digits = []
    while n:
        n, r = divmod(n, base)
        digits.append(_BASE_DIGITS[r])
    return sign + ''.join(reversed(digits))


def tool_base_convert(args: Dict[str, Any]) -> Dict[str, Any]:
    raw = _arg(args, 'value', 'number', 'input', 'x')
    if raw is None:
        _fail("Missing required 'value'", 'invalid_arguments')
    from_base = int(_number(args, 'from_base', 'input_base', default=None) or 10)
    to_base = int(_number(args, 'to_base', 'output_base', 'base', default=None) or 10)
    if from_base == 0:
        # Auto-detect prefixes like 0x / 0b / 0o.
        s = str(raw).strip().lower()
        from_base = 16 if s.startswith('0x') else 2 if s.startswith('0b') else 8 if s.startswith('0o') else 10
    if not (2 <= from_base <= 36) or not (2 <= to_base <= 36):
        _fail('Bases must be between 2 and 36', 'invalid_arguments')
    value = _base_convert_value(raw, from_base)
    text = _to_base_string(value, to_base)
    prefix = {2: '0b', 8: '0o', 16: '0x'}.get(to_base, '')
    return {
        'ok': True, 'tool': 'base_convert', 'value': value,
        'from_base': from_base, 'to_base': to_base,
        'result': text, 'prefixed': (prefix + text.upper()) if prefix and value >= 0 else text,
        'binary': _to_base_string(value, 2), 'octal': _to_base_string(value, 8),
        'decimal': str(value), 'hexadecimal': _to_base_string(value, 16),
        'summary': f'{raw} (base {from_base}) = {text} (base {to_base})',
    }


# CODATA 2018 / SI-defining constants with units.
PHYSICAL_CONSTANTS: List[Dict[str, Any]] = [
    {'name': 'speed of light in vacuum', 'symbol': 'c', 'value': 299792458.0, 'unit': 'm/s', 'exact': True},
    {'name': 'Planck constant', 'symbol': 'h', 'value': 6.62607015e-34, 'unit': 'J s', 'exact': True},
    {'name': 'reduced Planck constant', 'symbol': 'hbar', 'value': 1.0545718176461565e-34, 'unit': 'J s', 'exact': False},
    {'name': 'elementary charge', 'symbol': 'e', 'value': 1.602176634e-19, 'unit': 'C', 'exact': True},
    {'name': 'Boltzmann constant', 'symbol': 'k_B', 'value': 1.380649e-23, 'unit': 'J/K', 'exact': True},
    {'name': 'Avogadro constant', 'symbol': 'N_A', 'value': 6.02214076e23, 'unit': '1/mol', 'exact': True},
    {'name': 'molar gas constant', 'symbol': 'R', 'value': 8.31446261815324, 'unit': 'J/(mol K)', 'exact': False},
    {'name': 'molar gas constant (L atm)', 'symbol': 'R_Latm', 'value': 0.082057366080960, 'unit': 'L atm/(mol K)', 'exact': False},
    {'name': 'Newtonian constant of gravitation', 'symbol': 'G', 'value': 6.67430e-11, 'unit': 'm^3/(kg s^2)', 'exact': False},
    {'name': 'standard acceleration of gravity', 'symbol': 'g', 'value': 9.80665, 'unit': 'm/s^2', 'exact': True},
    {'name': 'electron mass', 'symbol': 'm_e', 'value': 9.1093837015e-31, 'unit': 'kg', 'exact': False},
    {'name': 'proton mass', 'symbol': 'm_p', 'value': 1.67262192369e-27, 'unit': 'kg', 'exact': False},
    {'name': 'neutron mass', 'symbol': 'm_n', 'value': 1.67492749804e-27, 'unit': 'kg', 'exact': False},
    {'name': 'atomic mass constant', 'symbol': 'u', 'value': 1.66053906660e-27, 'unit': 'kg', 'exact': False},
    {'name': 'Faraday constant', 'symbol': 'F', 'value': 96485.33212, 'unit': 'C/mol', 'exact': False},
    {'name': 'vacuum electric permittivity', 'symbol': 'epsilon_0', 'value': 8.8541878128e-12, 'unit': 'F/m', 'exact': False},
    {'name': 'vacuum magnetic permeability', 'symbol': 'mu_0', 'value': 1.25663706212e-6, 'unit': 'N/A^2', 'exact': False},
    {'name': 'Stefan-Boltzmann constant', 'symbol': 'sigma', 'value': 5.670374419e-8, 'unit': 'W/(m^2 K^4)', 'exact': False},
    {'name': 'Rydberg constant', 'symbol': 'R_inf', 'value': 10973731.568160, 'unit': '1/m', 'exact': False},
    {'name': 'Bohr radius', 'symbol': 'a_0', 'value': 5.29177210903e-11, 'unit': 'm', 'exact': False},
    {'name': 'Bohr magneton', 'symbol': 'mu_B', 'value': 9.2740100783e-24, 'unit': 'J/T', 'exact': False},
    {'name': 'standard atmosphere', 'symbol': 'atm', 'value': 101325.0, 'unit': 'Pa', 'exact': True},
    {'name': 'electron volt', 'symbol': 'eV', 'value': 1.602176634e-19, 'unit': 'J', 'exact': True},
    {'name': 'molar volume of ideal gas (273.15 K, 101.325 kPa)', 'symbol': 'V_m', 'value': 0.022413969545014144, 'unit': 'm^3/mol', 'exact': False},
]


def tool_physical_constants(args: Dict[str, Any]) -> Dict[str, Any]:
    query = str(_arg(args, 'query', 'q', 'name', 'search', default='') or '').strip().lower()
    if query:
        hits = [c for c in PHYSICAL_CONSTANTS
                if query in c['name'].lower() or query == c['symbol'].lower() or query in c['symbol'].lower()]
    else:
        hits = list(PHYSICAL_CONSTANTS)
    if not hits:
        _fail(f"No physical constant matches {query!r}", 'not_found')
    return {
        'ok': True, 'tool': 'physical_constants', 'query': query,
        'constants': hits, 'count': len(hits),
        'source': 'CODATA 2018 / SI defining constants',
        'summary': f"{len(hits)} constant(s)" + (f" matching {query!r}" if query else ''),
    }


# ---------------------------------------------------------------------------
# Ionic chemistry helpers: ion tables, solubility, dissociation, net ionic
# ---------------------------------------------------------------------------

_CATIONS: List[Tuple[str, str, int]] = [
    ('H', 'H+', 1), ('Li', 'Li+', 1), ('Na', 'Na+', 1), ('K', 'K+', 1), ('Rb', 'Rb+', 1),
    ('Cs', 'Cs+', 1), ('NH4', 'NH4+', 1), ('Ag', 'Ag+', 1),
    ('Mg', 'Mg2+', 2), ('Ca', 'Ca2+', 2), ('Sr', 'Sr2+', 2), ('Ba', 'Ba2+', 2),
    ('Zn', 'Zn2+', 2), ('Fe', 'Fe2+', 2), ('Co', 'Co2+', 2), ('Ni', 'Ni2+', 2),
    ('Cu', 'Cu2+', 2), ('Mn', 'Mn2+', 2), ('Sn', 'Sn2+', 2), ('Pb', 'Pb2+', 2),
    ('Hg', 'Hg2+', 2), ('Cd', 'Cd2+', 2), ('Cr', 'Cr2+', 2),
    ('Al', 'Al3+', 3), ('Cr', 'Cr3+', 3), ('Fe', 'Fe3+', 3), ('Ga', 'Ga3+', 3),
    ('In', 'In3+', 3), ('Bi', 'Bi3+', 3), ('Au', 'Au3+', 3),
    ('Sn', 'Sn4+', 4), ('Pb', 'Pb4+', 4), ('Mn', 'Mn4+', 4), ('Ti', 'Ti4+', 4),
    ('Cr', 'Cr6+', 6), ('Mn', 'Mn7+', 7),
]

_ANIONS: List[Tuple[str, str, int]] = [
    ('F', 'F-', -1), ('Cl', 'Cl-', -1), ('Br', 'Br-', -1), ('I', 'I-', -1),
    ('OH', 'OH-', -1), ('NO3', 'NO3-', -1), ('NO2', 'NO2-', -1), ('HCO3', 'HCO3-', -1),
    ('HSO4', 'HSO4-', -1), ('HSO3', 'HSO3-', -1), ('CH3COO', 'CH3COO-', -1),
    ('C2H3O2', 'C2H3O2-', -1), ('CN', 'CN-', -1), ('SCN', 'SCN-', -1),
    ('ClO3', 'ClO3-', -1), ('ClO4', 'ClO4-', -1), ('MnO4', 'MnO4-', -1),
    ('H2PO4', 'H2PO4-', -1), ('HCO2', 'HCO2-', -1), ('C2O4', 'C2O4^2-', -2),
    ('CO3', 'CO3^2-', -2), ('SO4', 'SO4^2-', -2), ('SO3', 'SO3^2-', -2),
    ('S', 'S^2-', -2), ('S2O3', 'S2O3^2-', -2), ('CrO4', 'CrO4^2-', -2),
    ('Cr2O7', 'Cr2O7^2-', -2), ('HPO4', 'HPO4^2-', -2), ('O', 'O^2-', -2),
    ('PO4', 'PO4^3-', -3), ('N', 'N^3-', -3),
]

_ION_CACHE: Dict[str, Dict[str, Any]] = {}


def _ion_info(formula: str) -> Dict[str, Any]:
    key = normalize_formula_unicode(str(formula)).strip()
    if key in _ION_CACHE:
        return _ION_CACHE[key]
    parsed = parse_chemical_formula(key)
    f = parsed['formula']
    body = _split_formula_charge(f)[0] or f
    info = {
        'formula': f,
        'body': body,
        'elements': parsed['elements'],
        'charge': parsed['charge'],
        'count': sum(parsed['elements'].values()),
        'polyatomic': len(parsed['elements']) > 1 or sum(parsed['elements'].values()) > 2,
    }
    _ION_CACHE[key] = info
    return info


_CATION_INDEX = None
_ANION_INDEX = None


def _ion_tables():
    global _CATION_INDEX, _ANION_INDEX
    if _CATION_INDEX is None:
        _CATION_INDEX = [(sym, f, ch, _ion_info(f)) for sym, f, ch in _CATIONS]
    if _ANION_INDEX is None:
        _ANION_INDEX = [(sym, f, ch, _ion_info(f)) for sym, f, ch in _ANIONS]
    return _CATION_INDEX, _ANION_INDEX


@lru_cache(maxsize=None)
def _decompose_salt(formula: str) -> Optional[Dict[str, Any]]:
    """Split a neutral ionic compound into its cation and anion, if possible."""
    try:
        parsed = parse_chemical_formula(formula)
    except CalculatorError:
        return None
    if parsed['charge'] != 0:
        return None
    elements = parsed['elements']
    if elements in ({'H': 2, 'O': 1}, {'H': 2, 'O': 2}):
        return None
    cations, anions = _ion_tables()
    matches: List[Dict[str, Any]] = []
    for _, cform, ccharge, cinfo in cations:
        for _, aform, acharge, ainfo in anions:
            g = math.gcd(abs(ccharge), abs(acharge))
            ccount = abs(acharge) // g
            acount = abs(ccharge) // g
            combined: Dict[str, int] = {}
            for el, n in cinfo['elements'].items():
                combined[el] = combined.get(el, 0) + n * ccount
            for el, n in ainfo['elements'].items():
                combined[el] = combined.get(el, 0) + n * acount
            if combined == elements:
                matches.append({
                    'cation': cinfo, 'anion': ainfo,
                    'cation_count': ccount, 'anion_count': acount,
                    'cation_charge': ccharge, 'anion_charge': acharge,
                })
    if not matches:
        return None
    # Prefer the match with the simplest cation (single element when possible).
    matches.sort(key=lambda m: (m['cation']['count'], m['anion']['count'], m['cation']['formula']))
    return matches[0]


def _compose_formula(cation_formula: str, cation_charge: int, anion_formula: str, anion_charge: int) -> str:
    cinfo = _ion_info(cation_formula)
    ainfo = _ion_info(anion_formula)
    ccharge = int(cation_charge or cinfo['charge'])
    acharge = int(anion_charge or ainfo['charge'])
    g = math.gcd(abs(ccharge), abs(acharge))
    ccount = abs(acharge) // g
    acount = abs(ccharge) // g
    cbody = cinfo.get('body') or cation_formula
    abody = ainfo.get('body') or anion_formula
    cpart = f'({cbody}){ccount}' if ccount > 1 and cinfo['polyatomic'] else f'{cbody}{ccount if ccount > 1 else ""}'
    apart = f'({abody}){acount}' if acount > 1 and ainfo['polyatomic'] else f'{abody}{acount if acount > 1 else ""}'
    return cpart + apart


_STRONG_ACIDS = {'HCl', 'HBr', 'HI', 'HNO3', 'H2SO4', 'HClO4', 'HClO3', 'HBrO3', 'HMnO4', 'H2Cr2O7'}
_WEAK_ACIDS = {'CH3COOH', 'C2H3O2H', 'HF', 'HCN', 'HNO2', 'H2CO3', 'H2SO3', 'H2S', 'H3PO4',
               'HClO', 'HBrO', 'HCOOH', 'HCO2H', 'H2C2O4', 'H2SiO3', 'H3BO3', 'C6H5COOH'}
_WEAK_BASES = {'NH3', 'NH4OH', 'NH3·H2O'}
_STRONG_BASES = {'LiOH', 'NaOH', 'KOH', 'RbOH', 'CsOH', 'Ca(OH)2', 'Sr(OH)2', 'Ba(OH)2'}
_KNOWN_GASES = {'H2', 'O2', 'N2', 'F2', 'Cl2', 'CO2', 'CO', 'SO2', 'SO3', 'NH3', 'CH4',
                'NO', 'NO2', 'N2O', 'H2S', 'HCl', 'HF', 'HBr', 'HI', 'O3', 'He', 'Ne', 'Ar',
                'Kr', 'Xe', 'Rn', 'C2H2', 'C2H4', 'C2H6', 'C3H8', 'C4H10'}
_MOLECULAR_LIQUIDS = {'H2O', 'H2O2', 'Br2', 'Hg', 'CH3OH', 'C2H5OH', 'C6H6',
                      'CH3COOH', 'HCOOH', 'H2SO4', 'HNO3', 'H3PO4'}


def _clean_species(formula: str) -> str:
    s = normalize_formula_unicode(str(formula or '').strip())
    s = chem.normalize_chem_input(s)
    s = re.sub(r'^\s*\d+(?:\.\d+)?\s*', '', s)
    s = re.sub(r'\s*\((?:s|l|g|aq|cr|am)\)\s*$', '', s).strip()
    return s


def _species_phase(formula: str) -> str:
    m = re.search(r'\((s|l|g|aq|cr|am)\)\s*$', normalize_formula_unicode(str(formula or '')).strip())
    return m.group(1) if m else ''


def _is_element_formula(formula: str) -> Optional[str]:
    try:
        parsed = parse_chemical_formula(formula)
    except CalculatorError:
        return None
    if parsed['charge'] == 0 and len(parsed['elements']) == 1:
        return next(iter(parsed['elements']))
    return None


def _is_binary_solid(formula: str) -> bool:
    """True for binary metal compounds such as peroxides, carbides and hydrides."""
    try:
        parsed = parse_chemical_formula(formula)
    except CalculatorError:
        return False
    if parsed['charge'] != 0 or len(parsed['elements']) != 2:
        return False
    symbols = list(parsed['elements'])
    nonmetals = {'H', 'C', 'N', 'O', 'P', 'S', 'Se', 'Te', 'F', 'Cl', 'Br', 'I', 'Si', 'B', 'As', 'At'}
    return any(s not in nonmetals for s in symbols) and any(s in ('O', 'H', 'C', 'N', 'P') for s in symbols)


def _solubility_state(formula: str) -> str:
    """Return 'aq' for soluble salts/acids/bases, 's' for insoluble, 'g'/'l' for known molecules."""
    plain = _clean_species(formula)
    if plain == 'H2O':
        return 'l'
    if _is_element_formula(plain):
        return 'g' if plain in _KNOWN_GASES else ('l' if plain in ('Hg', 'Br') else 's')
    decomp = _decompose_salt(plain)
    if not decomp:
        if plain in _KNOWN_GASES:
            return 'g'
        # Peroxides, carbides, hydrides and similar binary solids are kept
        # molecular instead of being written as dissolved ions.
        if _is_binary_solid(plain):
            return 's'
        return 'aq'
    cat_el = next(iter(decomp['cation']['elements']))
    cform = decomp['cation']['formula']
    an_key = decomp['anion'].get('body') or decomp['anion']['formula']
    # Oxides, nitrides and phosphides react with water instead of dissolving
    # into separate ions; keep them molecular.
    if an_key in ('O', 'N', 'P'):
        return 's'
    # Group 1 and ammonium salts are soluble.
    if cat_el in ('Li', 'Na', 'K', 'Rb', 'Cs') or cform == 'NH4+':
        return 'aq'
    if an_key in ('NO3', 'NO2', 'CH3COO', 'C2H3O2', 'ClO3', 'ClO4', 'HCO3', 'HSO4', 'H2PO4', 'MnO4'):
        return 'aq'
    if an_key in ('Cl', 'Br', 'I'):
        return 's' if cat_el in ('Ag', 'Pb', 'Hg') else 'aq'
    if an_key == 'SO4':
        return 's' if cat_el in ('Ba', 'Pb', 'Ag', 'Ca', 'Sr') else 'aq'
    if an_key == 'OH':
        return 'aq' if cat_el in ('Ba', 'Sr', 'Ca') else 's'
    if an_key in ('CO3', 'PO4', 'SO3', 'S', 'CrO4', 'Cr2O7', 'C2O4', 'HPO4', 'S2O3'):
        return 's'
    return 'aq'


def _is_soluble_salt(formula: str) -> bool:
    return _solubility_state(formula) == 'aq'


def _is_strong_electrolyte(formula: str) -> bool:
    plain = _clean_species(formula)
    if plain in _WEAK_ACIDS or plain in _WEAK_BASES:
        return False
    if plain in _STRONG_ACIDS or plain in _STRONG_BASES:
        return True
    if plain in _KNOWN_GASES or plain == 'H2O':
        return False
    if _is_element_formula(plain):
        return False
    decomp = _decompose_salt(plain)
    if not decomp:
        return False
    if _solubility_state(plain) != 'aq':
        return False
    return True


def _ion_display(formula: str) -> str:
    return format_formula_unicode(formula)


def _coeff_prefix(coeff: int) -> str:
    return '' if coeff == 1 else str(coeff)


def _format_ionic_side(items: List[Tuple[str, int]], states: bool = False, omit_aq: bool = False) -> str:
    parts = []
    for formula, coeff in items:
        text = _ion_display(formula)
        if coeff != 1:
            # Keep polyatomic ions parenthesised when multiplied: 2(SO4)2- style is
            # clearer as 2 SO4^2-; the unicode display stays readable either way.
            text = f'{coeff}{text}'
        if states:
            st = _solubility_state(formula)
            if st == 'g' and formula in _KNOWN_GASES:
                text += '(g)'
            elif st == 's':
                text += '(s)'
            elif formula == 'H2O':
                text += '(l)'
            elif not omit_aq and st == 'aq' and formula not in ('H2O',):
                text += '(aq)'
        parts.append(text)
    return ' + '.join(parts) if parts else ''


def _ionic_items_from_species(species_coeffs: List[Tuple[str, int]]) -> List[Tuple[str, int]]:
    items: List[Tuple[str, int]] = []
    for species, coeff in species_coeffs:
        plain = _clean_species(species)
        if _is_strong_electrolyte(plain):
            decomp = _decompose_salt(plain)
            if decomp:
                items.append((decomp['cation']['formula'], decomp['cation_count'] * coeff))
                items.append((decomp['anion']['formula'], decomp['anion_count'] * coeff))
                continue
        items.append((plain, coeff))
    # Merge identical ions.
    merged: Dict[str, int] = {}
    order: List[str] = []
    for formula, coeff in items:
        if formula not in merged:
            order.append(formula)
        merged[formula] = merged.get(formula, 0) + coeff
    return [(f, merged[f]) for f in order if merged[f] != 0]


def build_net_ionic(reactant_coeffs: List[Tuple[str, int]], product_coeffs: List[Tuple[str, int]],
                    arrow: str = '→') -> Dict[str, Any]:
    """Build complete-ionic and net-ionic equations from a balanced molecular equation."""
    left = _ionic_items_from_species(reactant_coeffs)
    right = _ionic_items_from_species(product_coeffs)
    complete_left = _format_ionic_side(left, states=True)
    complete_right = _format_ionic_side(right, states=True)
    # Cancel spectators (same species on both sides).
    left_map = {f: c for f, c in left}
    right_map = {f: c for f, c in right}
    spectators: List[Tuple[str, int]] = []
    for formula in list(left_map):
        if formula in right_map:
            cancelled = min(left_map[formula], right_map[formula])
            if cancelled > 0:
                spectators.append((formula, cancelled))
                left_map[formula] -= cancelled
                right_map[formula] -= cancelled
    left_net = [(f, c) for f, c in left if left_map.get(f, 0) > 0 for c in [left_map[f]]]
    right_net = [(f, c) for f, c in right if right_map.get(f, 0) > 0 for c in [right_map[f]]]

    def name_record(formula: str, coeff: int, side: str) -> Dict[str, Any]:
        known = _reaction_names.name_for_formula(formula)
        return {
            'formula': formula, 'name': known or formula, 'name_known': bool(known),
            'coefficient': coeff, 'side': side,
        }

    spectator_records = [name_record(f, c, 'spectator') for f, c in spectators]
    if not left_net or not right_net:
        return {
            'complete_ionic': f'{complete_left} {arrow} {complete_right}',
            'net_ionic': None, 'net_ionic_ascii': None, 'net_ionic_latex': None,
            'spectator_ions': [_ion_display(f) for f, _ in spectators],
            'spectator_names': [r['name'] for r in spectator_records],
            'spectator_records': spectator_records,
            'net_ionic_records': [],
            'net_ionic_names': [],
            'no_net_reaction': True,
        }
    # In net ionic equations soluble ions omit (aq); precipitates/gases/water keep states.
    net_left = _format_ionic_side(left_net, states=True, omit_aq=True)
    net_right = _format_ionic_side(right_net, states=True, omit_aq=True)
    net_unicode = f'{net_left} {arrow} {net_right}'
    net_ascii_left = _format_ionic_side_ascii(left_net)
    net_ascii_right = _format_ionic_side_ascii(right_net)
    net_ascii = f'{net_ascii_left} -> {net_ascii_right}'
    net_records = [name_record(f, c, 'left') for f, c in left_net] + [name_record(f, c, 'right') for f, c in right_net]
    return {
        'complete_ionic': f'{complete_left} {arrow} {complete_right}',
        'net_ionic': net_unicode,
        'net_ionic_ascii': net_ascii,
        'net_ionic_latex': f'\\ce{{{net_ascii}}}',
        'spectator_ions': [_ion_display(f) for f, _ in spectators],
        'spectator_names': [r['name'] for r in spectator_records],
        'spectator_records': spectator_records,
        'net_ionic_records': net_records,
        'net_ionic_names': [r['name'] for r in net_records],
        'no_net_reaction': False,
    }


def _format_ionic_side_ascii(items: List[Tuple[str, int]]) -> str:
    parts = []
    for formula, coeff in items:
        text = formula if coeff == 1 else f'{coeff}{formula}' if not any(ch.isdigit() or ch in '+-' for ch in formula) else f'{coeff} {formula}'
        st = _solubility_state(formula)
        if _is_strong_electrolyte(formula):
            pass
        elif st == 's' and formula != 'H2O' and not formula.endswith(('+', '-')):
            text += '(s)'
        elif st == 'g' and formula in _KNOWN_GASES:
            text += '(g)'
        elif formula == 'H2O':
            text += '(l)'
        parts.append(text)
    return ' + '.join(parts)


# ---------------------------------------------------------------------------
# Product prediction
# ---------------------------------------------------------------------------

_METAL_ION_CHARGE: Dict[str, int] = {
    'Li': 1, 'Na': 1, 'K': 1, 'Rb': 1, 'Cs': 1, 'Ag': 1,
    'Be': 2, 'Mg': 2, 'Ca': 2, 'Sr': 2, 'Ba': 2, 'Zn': 2, 'Cd': 2, 'Hg': 2,
    'Fe': 2, 'Co': 2, 'Ni': 2, 'Cu': 2, 'Mn': 2, 'Sn': 2, 'Pb': 2, 'Cr': 2,
    'Al': 3, 'Ga': 3, 'In': 3, 'Bi': 3, 'Cr3': 3, 'Fe3': 3, 'Au': 3,
}


def _metal_charge(symbol: str, anion: str = '') -> int:
    if symbol == 'Fe':
        return 2
    if symbol == 'Au':
        return 3
    if symbol == 'Sn' and anion in ('Cl', 'Br', 'I'):
        return 2
    if symbol == 'Pb' and anion in ('O',):
        return 4
    return _METAL_ION_CHARGE.get(symbol, 2)


def _activity_index(symbol: str) -> Optional[int]:
    try:
        return ACTIVITY_SERIES.index(symbol)
    except ValueError:
        return None


def _strip_math_wrappers(text: str) -> str:
    """Remove $...$, \\(...\\), \\[...\\] and \\ce{...} wrappers around an expression."""
    s = str(text or '').strip()
    changed = True
    while changed:
        changed = False
        if len(s) >= 4 and s.startswith('$$') and s.endswith('$$'):
            s = s[2:-2].strip(); changed = True
        elif len(s) >= 2 and s.startswith('$') and s.endswith('$') and s.count('$') == 2:
            s = s[1:-1].strip(); changed = True
        elif s.startswith('\\(') and s.endswith('\\)'):
            s = s[2:-2].strip(); changed = True
        elif s.startswith('\\[') and s.endswith('\\]'):
            s = s[2:-2].strip(); changed = True
        elif s.startswith('\\ce{') and s.endswith('}'):
            depth = 0
            balanced = True
            for i, ch in enumerate(s[3:], start=3):
                if ch == '{':
                    depth += 1
                elif ch == '}':
                    depth -= 1
                    if depth == 0 and i != len(s) - 1:
                        balanced = False
                        break
            if balanced and depth == 0:
                s = s[4:-1].strip(); changed = True
    return s


def _parse_reaction_input(args: Dict[str, Any]) -> Dict[str, Any]:
    raw = _arg(args, 'reactants', 'reaction', 'equation', 'input', 'text', 'query')
    if raw is None:
        _fail("Missing required 'reactants' or 'equation'", 'invalid_arguments')
    conditions_parts: List[str] = []
    cond_arg = _arg(args, 'conditions', 'condition', 'condition_text')
    if cond_arg:
        if isinstance(cond_arg, list):
            conditions_parts.extend(str(c) for c in cond_arg)
        elif isinstance(cond_arg, dict):
            for key, value in cond_arg.items():
                if not value:
                    continue
                if key == 'catalyst':
                    conditions_parts.append(f'catalyst {value}')
                elif isinstance(value, str):
                    low = value.strip().lower()
                    conditions_parts.append(str(key) if low in ('true', 'yes', '1', 'on') else value)
                else:
                    conditions_parts.append(str(key))
        else:
            conditions_parts.append(str(cond_arg))
    for flag in ('heat', 'delta', 'electrolysis', 'light', 'concentrated', 'dilute',
                 'steam', 'excess', 'acidic', 'basic', 'ignition', 'cold', 'hot'):
        if args.get(flag):
            conditions_parts.append(flag)
    if args.get('catalyst'):
        conditions_parts.append(f"catalyst {args['catalyst']}")
    given_products: List[str] = []
    if isinstance(raw, list):
        reactants = [str(x) for x in raw if str(x).strip()]
    else:
        text = _strip_math_wrappers(str(raw).strip())
        text = normalize_formula_unicode(text)
        if len(text) > MAX_INPUT_CHARS:
            _fail(f'Input too long ({len(text)} > {MAX_INPUT_CHARS} characters)', 'input_too_long')
        m_tail = re.search(r'\s*[\[(](heat|delta|Δ|electrolysis|electric current|catalyst|high temperature)[\])]\s*$', text, flags=re.I)
        if m_tail:
            conditions_parts.append(m_tail.group(1))
            text = text[:m_tail.start()].strip()
        # Find a reaction arrow, allowing conditions in brackets after it.
        arrow_match = re.search(r'(<=>|<->|<--|-->|<=|=>|->|<-|⇌|⇄|→|←|↔|⇒|⇐|⟺|⟹)', text)
        if arrow_match:
            left = text[:arrow_match.start()]
            rest = text[arrow_match.end():]
            m_cond = re.match(r'\s*\[([^\]]*)\]\s*(?:\[([^\]]*)\])?', rest)
            above = below = ''
            if m_cond:
                above = m_cond.group(1) or ''
                below = m_cond.group(2) or ''
                rest = rest[m_cond.end():]
                if above:
                    conditions_parts.append(above)
                if below:
                    conditions_parts.append(below)
            if above.lower() in ('heat', 'δ', 'delta', 'high temperature'):
                conditions_parts.append('heat')
            if above.lower() in ('electrolysis', 'electric current'):
                conditions_parts.append('electrolysis')
            if rest.strip():
                given_products = [_clean_species(x) for x in chem.split_side(rest.strip()) if _clean_species(x)]
        else:
            left = text
        left = re.sub(r'\\ce\s*\{([\s\S]*)\}', r'\1', left)
        reactants = [_clean_species(x) for x in chem.split_side(left.strip()) if _clean_species(x)]
    reactants = [re.sub(r'^\d+(?:\.\d+)?\s*', '', r) for r in reactants if r]
    if not reactants:
        _fail('No reactants found in input', 'invalid_arguments')
    conditions_text = ' '.join(conditions_parts).lower()
    return {
        'raw': raw if isinstance(raw, str) else ' + '.join(reactants),
        'reactants': reactants,
        'given_products': given_products,
        'conditions': ' '.join(conditions_parts),
        'conditions_lower': conditions_text,
        'heat': any(k in conditions_text for k in ('heat', 'δ', 'delta', 'high temp', 'therm', 'burn', 'combust')),
        'electrolysis': 'electrolysis' in conditions_text or 'electric' in conditions_text,
    }


def _has_heat_hint(args: Dict[str, Any], parsed: Dict[str, Any]) -> bool:
    if parsed.get('heat') or parsed.get('electrolysis'):
        return True
    if args.get('heat') or args.get('delta') or args.get('electrolysis'):
        return True
    return False


def _product_name(formula: str) -> str:
    """Return the nomenclature name of a species, or its formula when unknown."""
    clean = _clean_species(formula)
    return _reaction_names.name_for_formula(clean) or clean


def _name_known(formula: str) -> bool:
    return bool(_reaction_names.name_for_formula(_clean_species(formula)))


_AQUEOUS_ACID_FORMULAS = {'HCl', 'HBr', 'HI', 'HF', 'HNO3', 'H2SO4', 'HClO4', 'CH3COOH'}


def _ambient_state(plain: str) -> Optional[str]:
    """Physical state of the pure substance at room temperature."""
    if not plain:
        return None
    if plain == 'H2O':
        return 'l'
    if '\u00b7' in plain or '*' in plain:
        return 's'  # crystalline hydrates
    if plain in _KNOWN_GASES:
        return 'g'
    if plain in _MOLECULAR_LIQUIDS:
        return 'l'
    el = _is_element_formula(plain)
    if el:
        if el in ('Hg', 'Br'):
            return 'l'
        return 's'
    if _is_acid(plain):
        return 'l'
    if _decompose_salt(plain):
        return 's'
    # Peroxides (O2^2-) and manganates (MnO4^2-) are ionic solids as well.
    if plain.endswith(('O2', 'MnO4')):
        try:
            parsed = parse_chemical_formula(plain)
        except CalculatorError:
            return None
        if parsed['charge'] == 0 and len(parsed['elements']) >= 2 and \
                any(sym in _METAL_ION_CHARGE for sym in parsed['elements']):
            return 's'
    return None


def _reaction_is_aqueous(reactants: Sequence[str], reaction_type: str = '',
                         conditions_text: str = '') -> bool:
    """Whether the reaction takes place in water rather than in the solid or gas phase."""
    rtype = str(reaction_type or '').lower()
    cond = str(conditions_text or '').lower()
    if any(_species_phase(r) == 'aq' for r in reactants):
        return True
    if any(word in cond for word in ('aqueous', 'solution', 'dilute')):
        return True
    if 'steam' in cond or 'dry' in cond:
        return False
    if any(word in rtype for word in ('double replacement', 'neutralis', 'neutraliz', 'redox',
                                      'precipitation', 'gas formation')):
        return True
    if 'single replacement' in rtype:
        if any(_clean_species(r) == 'H2O' for r in reactants) and ('heat' in cond or 'steam' in cond):
            return False
        return True
    if 'combustion' in rtype:
        return False
    if 'synthesis' in rtype:
        return any(_clean_species(r) == 'H2O' for r in reactants)
    if any(_clean_species(r) == 'H2O' for r in reactants):
        return True
    if any(_is_acid(_clean_species(r)) for r in reactants):
        return not ('heat' in cond or 'concentrated' in cond)
    return False


def _state_for(formula: str, reaction_type: str = '', is_product: bool = False,
               aqueous: Optional[bool] = None) -> Optional[str]:
    raw = normalize_formula_unicode(str(formula or '').strip())
    phase = _species_phase(raw)
    if phase:
        return phase
    plain = _clean_species(raw)
    if not plain:
        return None
    if aqueous is None:
        aqueous = _reaction_is_aqueous([plain], reaction_type, '')
    if plain == 'H2O':
        return 'l'
    if aqueous:
        if plain in _AQUEOUS_ACID_FORMULAS:
            return 'aq'
        if plain in _KNOWN_GASES:
            return 'g'
        if _is_acid(plain):
            return 'aq'
        if _is_base(plain) or _decompose_salt(plain):
            st = _solubility_state(plain)
            return st if st in ('aq', 's') else 'aq'
        return _ambient_state(plain) or 'aq'
    return _ambient_state(plain)


def _balance_prediction(reactants: List[str], products: List[str], precipitates: Sequence[str] = (),
                        unicode_arrow: str = '→', reaction_type: str = '',
                        conditions_text: str = '') -> Dict[str, Any]:
    aqueous = _reaction_is_aqueous(reactants, reaction_type, conditions_text)
    lhs = ' + '.join(reactants)
    rhs = ' + '.join(products)
    try:
        bal = chem.balance_equation(f'{lhs} -> {rhs}')
    except Exception as exc:
        raise CalculatorError(f'Could not balance predicted reaction {lhs} -> {rhs}: {exc}', 'balance_error')
    if not bal.get('verified'):
        raise CalculatorError(f'Predicted reaction did not pass conservation check: {lhs} -> {rhs}', 'balance_error')
    coef = bal['coefficients']
    n_r = len(reactants)
    r_coeffs = list(zip(reactants, coef[:n_r]))
    p_coeffs = list(zip(products, coef[n_r:]))
    precip_set = {_clean_species(p) for p in precipitates}

    def side_text(items: List[Tuple[str, int]], annotate_all: bool, only_precip: bool = False,
                  typeset: bool = False) -> str:
        parts = []
        for species, c in items:
            base = _clean_species(species)
            text = format_formula_unicode(species) if typeset else base
            if c != 1:
                text = f'{c}{text}'
            if annotate_all:
                st = _state_for(species, reaction_type, is_product=True, aqueous=aqueous)
                if st:
                    text += f'({st})'
            elif only_precip and base in precip_set:
                text += '(s)'
            parts.append(text)
        return ' + '.join(parts)

    plain_left = side_text(r_coeffs, annotate_all=False)
    plain_right = side_text(p_coeffs, annotate_all=False)
    equation_plain = f'{plain_left} {unicode_arrow} {plain_right}'
    equation_precip = f"{plain_left} {unicode_arrow} {side_text(p_coeffs, annotate_all=False, only_precip=True)}"
    display_left = side_text(r_coeffs, annotate_all=False, typeset=True)
    display_right = side_text(p_coeffs, annotate_all=False, typeset=True)
    equation_display = f'{display_left} {unicode_arrow} {display_right}'
    equation_states = f"{side_text(r_coeffs, annotate_all=True)} {unicode_arrow} {side_text(p_coeffs, annotate_all=True)}"
    equation_states_display = f"{side_text(r_coeffs, annotate_all=True, typeset=True)} {unicode_arrow} {side_text(p_coeffs, annotate_all=True, typeset=True)}"
    equation = equation_precip if precip_set else equation_plain
    product_records = []
    for species, c in p_coeffs:
        clean = _clean_species(species)
        product_name = _product_name(clean)
        product_records.append({
            'formula': clean,
            'display': format_formula_unicode(species),
            'coefficient': c,
            'state': _state_for(species, reaction_type, is_product=True, aqueous=aqueous),
            'name': product_name,
            'name_known': bool(_reaction_names.name_for_formula(clean)),
            'precipitate': clean in precip_set,
        })
    reactant_records = []
    for species, c in r_coeffs:
        clean = _clean_species(species)
        reactant_records.append({
            'formula': clean, 'display': format_formula_unicode(species),
            'coefficient': c, 'state': _state_for(species, reaction_type, is_product=False, aqueous=aqueous),
            'name': _product_name(clean),
            'name_known': bool(_reaction_names.name_for_formula(clean)),
        })
    return {
        'balanced_object': bal,
        'coefficients': coef,
        'reactant_coefficients': coef[:n_r],
        'product_coefficients': coef[n_r:],
        'reactants_out': reactant_records,
        'products_out': product_records,
        'reactant_names': [r['name'] for r in reactant_records],
        'product_names': [p['name'] for p in product_records],
        'equation': equation,
        'equation_plain': equation_plain,
        'equation_unicode': equation_display,
        'equation_display': equation_display,
        'equation_with_states': equation_states,
        'equation_with_states_display': equation_states_display,
        'latex': '\\ce{' + ' + '.join((f'{c} {s}' if c != 1 else s) for s, c in r_coeffs) + ' -> ' +
                 ' + '.join((f'{c} {s}' if c != 1 else s) for s, c in p_coeffs) + '}',
        'verified': bool(bal.get('verified')),
    }


def _no_reaction(reactants: List[str], reason: str, rules: List[str]) -> Dict[str, Any]:
    text = ' + '.join(format_formula_unicode(r) for r in reactants)
    return {
        'ok': True, 'tool': 'predict_products', 'input': ' + '.join(reactants),
        'reactants': reactants, 'products': [],
        'reactant_names': [_product_name(r) for r in reactants],
        'product_names': [], 'reactant_records': [], 'product_records': [],
        'reaction_type': 'no reaction',
        'certainty': 'high', 'predicted': False, 'no_reaction': True,
        'equation': 'No reaction', 'equation_unicode': 'No reaction',
        'equation_with_states': 'No reaction', 'latex': None, 'verified': True,
        'explanation': reason, 'rules': rules, 'cannot_predict': False,
        'steps': [{'rule': 'Check the activity series', 'detail': reason, 'latex': ''}],
        'summary': f'No reaction: {text} — {reason}',
    }


def _cannot_predict(reactants: List[str], reason: str, rules: Optional[List[str]] = None) -> Dict[str, Any]:
    text = ' + '.join(format_formula_unicode(r) for r in reactants)
    return {
        'ok': True, 'tool': 'predict_products', 'input': ' + '.join(reactants),
        'reactants': reactants, 'products': [],
        'reactant_names': [_product_name(r) for r in reactants],
        'product_names': [], 'reactant_records': [], 'product_records': [],
        'reaction_type': 'unknown',
        'certainty': 'none', 'predicted': False, 'no_reaction': False,
        'cannot_predict': True, 'equation': None, 'latex': None, 'verified': False,
        'explanation': reason, 'rules': rules or [],
        'steps': [{'rule': 'Apply prediction rules', 'detail': reason, 'latex': ''}],
        'summary': f'Cannot predict the products of {text}: {reason}',
    }


def _finish_prediction(reactants: List[str], products: List[str], reaction_type: str, certainty: str,
                       explanation: str, rules: List[str], precipitates: Sequence[str] = (),
                       conditions: str = '', include_ionic: bool = True,
                       extra: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    bal = _balance_prediction(reactants, products, precipitates,
                              reaction_type=reaction_type, conditions_text=conditions)
    out: Dict[str, Any] = {
        'ok': True, 'tool': 'predict_products', 'input': ' + '.join(reactants),
        'reactants': reactants, 'products': bal['products_out'],
        'reactant_names': bal['reactant_names'], 'product_names': bal['product_names'],
        'reactant_records': bal['reactants_out'], 'product_records': bal['products_out'],
        'reaction_type': reaction_type, 'certainty': certainty, 'predicted': True,
        'no_reaction': False, 'cannot_predict': False,
        'equation': bal['equation'], 'equation_plain': bal['equation_plain'],
        'equation_unicode': bal['equation_unicode'], 'equation_display': bal['equation_display'],
        'equation_with_states': bal['equation_with_states'],
        'equation_with_states_display': bal['equation_with_states_display'],
        'latex': bal['latex'], 'coefficients': bal['coefficients'],
        'verified': bal['verified'], 'explanation': explanation,
        'rules': rules, 'conditions': conditions,
    }
    if include_ionic:
        try:
            n_r = len(reactants)
            coef = bal['coefficients']
            ionic = build_net_ionic(list(zip(reactants, coef[:n_r])), list(zip(products, coef[n_r:])),
                                    arrow='→')
            if not ionic.get('no_net_reaction'):
                out.update({
                    'complete_ionic': ionic['complete_ionic'],
                    'net_ionic': ionic['net_ionic'],
                    'net_ionic_ascii': ionic['net_ionic_ascii'],
                    'net_ionic_latex': ionic['net_ionic_latex'],
                    'net_ionic_names': ionic.get('net_ionic_names') or [],
                    'net_ionic_records': ionic.get('net_ionic_records') or [],
                    'spectator_ions': ionic['spectator_ions'],
                    'spectator_names': ionic.get('spectator_names') or [],
                    'spectator_records': ionic.get('spectator_records') or [],
                })
        except Exception:
            pass
    if extra:
        out.update(extra)
    out['summary'] = f"{reaction_type.capitalize()}: {bal['equation_unicode']}"
    if out.get('net_ionic'):
        out['summary'] += f" (net ionic: {out['net_ionic']})"
    return out


def _predict_decomposition(reactants: List[str], parsed: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    formula = _clean_species(reactants[0])
    el = _is_element_formula(formula)
    if el:
        return None
    rules: List[str] = []
    if formula == 'H2CO3':
        rules.append('Carbonic acid is unstable and decomposes to water and carbon dioxide.')
        return _finish_prediction([formula], ['H2O', 'CO2'], 'decomposition', 'high',
                                  'Carbonic acid decomposes spontaneously to water and carbon dioxide.', rules, include_ionic=False)
    if formula == 'H2SO3':
        rules.append('Sulfurous acid decomposes to water and sulfur dioxide.')
        return _finish_prediction([formula], ['H2O', 'SO2'], 'decomposition', 'high',
                                  'Sulfurous acid decomposes to water and sulfur dioxide.', rules, include_ionic=False)
    if formula in ('H2O2',):
        rules.append('Hydrogen peroxide decomposes to water and oxygen (slowly unless catalysed).')
        return _finish_prediction([formula], ['H2O', 'O2'], 'decomposition', 'high',
                                  'Hydrogen peroxide decomposes to water and oxygen.', rules, include_ionic=False)
    if formula in ('H2O',) and parsed.get('electrolysis'):
        rules.append('Electrolysis of water produces hydrogen and oxygen.')
        return _finish_prediction([formula], ['H2', 'O2'], 'decomposition', 'high',
                                  'Electrolysis of water produces hydrogen and oxygen.', rules, include_ionic=False)
    decomp = _decompose_salt(formula)
    if not decomp:
        return None
    cat = decomp['cation']['formula']
    cat_el = next(iter(decomp['cation']['elements']))
    an = decomp['anion']['formula']
    an_key = decomp['anion'].get('body') or an
    rules: List[str] = []
    if an_key == 'CO3' and cat_el not in ('Li', 'Na', 'K', 'Rb', 'Cs'):
        oxide = _compose_formula(cat, decomp['cation']['charge'], 'O^2-', -2)
        rules.append('Metal carbonates (except alkali metal carbonates) decompose on heating to the oxide and carbon dioxide.')
        return _finish_prediction([formula], [oxide, 'CO2'], 'decomposition', 'high',
                                  f'{format_formula_unicode(formula)} decomposes thermally to {format_formula_unicode(oxide)} and carbon dioxide.',
                                  rules, include_ionic=False)
    if an_key == 'HCO3':
        if decomp['cation_count'] * decomp['cation']['charge'] == 1:
            carbonate = _compose_formula(cat, decomp['cation']['charge'], 'CO3^2-', -2)
        else:
            carbonate = _compose_formula(cat, decomp['cation']['charge'], 'CO3^2-', -2)
        rules.append('Hydrogen carbonates decompose on heating to a carbonate, water and carbon dioxide.')
        return _finish_prediction([formula], [carbonate, 'H2O', 'CO2'], 'decomposition', 'high',
                                  f'{format_formula_unicode(formula)} decomposes to {format_formula_unicode(carbonate)}, water and carbon dioxide.',
                                  rules, include_ionic=False)
    if an_key == 'ClO3':
        chloride = _compose_formula(cat, decomp['cation']['charge'], 'Cl-', -1)
        rules.append('Metal chlorates decompose on heating to the chloride and oxygen.')
        return _finish_prediction([formula], [chloride, 'O2'], 'decomposition', 'high',
                                  f'{format_formula_unicode(formula)} decomposes to {format_formula_unicode(chloride)} and oxygen.',
                                  rules, include_ionic=False)
    if an_key == 'OH' and _has_heat_hint(parsed, parsed):
        oxide = _compose_formula(cat, decomp['cation']['charge'], 'O^2-', -2)
        rules.append('Many metal hydroxides decompose on heating to the oxide and water.')
        return _finish_prediction([formula], [oxide, 'H2O'], 'decomposition', 'medium',
                                  f'{format_formula_unicode(formula)} decomposes on heating to {format_formula_unicode(oxide)} and water.',
                                  rules, include_ionic=False)
    if formula in ('HgO', 'Ag2O'):
        metal = formula[:-1] if formula == 'HgO' else 'Ag'
        rules.append('Some metal oxides decompose on heating to the metal and oxygen.')
        return _finish_prediction([formula], [metal, 'O2'], 'decomposition', 'high',
                                  f'{format_formula_unicode(formula)} decomposes on heating to {metal} and oxygen.', rules, include_ionic=False)
    if formula == 'KMnO4' and _has_heat_hint(parsed, parsed):
        rules.append('Potassium permanganate decomposes on strong heating to potassium manganate, manganese dioxide and oxygen.')
        return _finish_prediction([formula], ['K2MnO4', 'MnO2', 'O2'], 'decomposition', 'medium',
                                  'Potassium permanganate decomposes on strong heating.', rules, include_ionic=False)
    if formula == 'NaHCO3':
        rules.append('Sodium hydrogen carbonate decomposes on heating to sodium carbonate, water and carbon dioxide.')
        return _finish_prediction([formula], ['Na2CO3', 'H2O', 'CO2'], 'decomposition', 'high',
                                  'Sodium hydrogen carbonate decomposes on heating.', rules, include_ionic=False)
    return None


def _is_acid(formula: str) -> Optional[Dict[str, Any]]:
    plain = _clean_species(formula)
    if plain in _STRONG_ACIDS or plain in _WEAK_ACIDS:
        decomp = _decompose_salt(plain)
        if decomp and decomp['cation']['formula'] == 'H+':
            return decomp
    decomp = _decompose_salt(plain)
    if decomp and decomp['cation']['formula'] == 'H+':
        return decomp
    return None


def _is_base(formula: str) -> Optional[Dict[str, Any]]:
    plain = _clean_species(formula)
    if plain in ('NH3',):
        return {'cation': _ion_info('NH4+'), 'anion': _ion_info('OH-'), 'cation_count': 1,
                'anion_count': 1, 'cation_charge': 1, 'anion_charge': -1, 'special': 'ammonia'}
    if _is_acid(plain):
        return None
    decomp = _decompose_salt(plain)
    if decomp and decomp['anion']['formula'] == 'OH-':
        return decomp
    return None


def _predict_acid_base(reactants: List[str]) -> Optional[Dict[str, Any]]:
    acids = [(i, _is_acid(r)) for i, r in enumerate(reactants)]
    bases = [(i, _is_base(r)) for i, r in enumerate(reactants)]
    acid_hits = [(i, d) for i, d in acids if d]
    base_hits = [(i, d) for i, d in bases if d]
    if len(reactants) != 2 or not acid_hits or not base_hits:
        return None
    acid_idx, acid = acid_hits[0]
    base_idx, base = base_hits[0]
    if acid_idx == base_idx:
        return None
    acid_f = _clean_species(reactants[acid_idx])
    base_f = _clean_species(reactants[base_idx])
    if base.get('special') == 'ammonia':
        salt = _compose_formula('NH4+', 1, acid['anion']['formula'], acid['anion_charge'])
        return _finish_prediction(reactants, [salt], 'neutralisation', 'high',
                                  f'{format_formula_unicode(acid_f)} protonates ammonia to form {format_formula_unicode(salt)}.',
                                  ['Acid–base proton transfer: NH₃ + H⁺ → NH₄⁺.'], include_ionic=True)
    if acid['anion']['formula'] == 'OH-':
        return None
    salt = _compose_formula(base['cation']['formula'], base['cation_charge'],
                            acid['anion']['formula'], acid['anion_charge'])
    # Carbonate / bicarbonate / sulfite / sulfide acids release gases instead of water only.
    an_key = acid['anion'].get('body') or acid['anion']['formula']
    if an_key in ('CO3', 'HCO3'):
        return _finish_prediction(reactants, [salt, 'H2O', 'CO2'], 'neutralisation', 'high',
                                  f'{format_formula_unicode(acid_f)} reacts with {format_formula_unicode(base_f)} to give {format_formula_unicode(salt)}, water and carbon dioxide.',
                                  ['Acid + carbonate/bicarbonate → salt + water + carbon dioxide.'])
    if an_key == 'SO3':
        return _finish_prediction(reactants, [salt, 'H2O', 'SO2'], 'neutralisation', 'high',
                                  'Acid + sulfite → salt + water + sulfur dioxide.',
                                  ['Acid + sulfite → salt + water + sulfur dioxide.'])
    if an_key == 'S':
        return _finish_prediction(reactants, [salt, 'H2S'], 'neutralisation', 'medium',
                                  'Acid + sulfide → salt + hydrogen sulfide.',
                                  ['Acid + sulfide → salt + hydrogen sulfide.'])
    weak = acid_f in _WEAK_ACIDS
    return _finish_prediction(reactants, [salt, 'H2O'], 'neutralisation', 'high',
                              f'Acid–base neutralisation: {format_formula_unicode(acid_f)} + {format_formula_unicode(base_f)} → {format_formula_unicode(salt)} + water.',
                              ['H⁺ from the acid and OH⁻ from the base form water; the remaining ions form the salt.'],
                              extra={'weak_acid': weak})


def _predict_acid_plus_salt(reactants: List[str]) -> Optional[Dict[str, Any]]:
    """Acid + carbonate/bicarbonate/sulfide/sulfite (not a hydroxide base)."""
    acid_hits = [(i, _is_acid(r)) for i, r in enumerate(reactants)]
    acid_hits = [(i, d) for i, d in acid_hits if d]
    if len(reactants) != 2 or len(acid_hits) != 1:
        return None
    acid_idx, acid = acid_hits[0]
    other_idx = 1 - acid_idx
    other = _clean_species(reactants[other_idx])
    decomp = _decompose_salt(other)
    if not decomp:
        return None
    salt_decomp = decomp
    an = salt_decomp['anion']['formula']
    an_key = decomp['anion'].get('body') or an
    if an_key not in ('CO3', 'HCO3', 'SO3', 'HSO3', 'S'):
        return None
    # Carbonate/bicarbonate with acid: H2CO3 → H2O + CO2
    if an_key in ('CO3', 'HCO3'):
        salt = _compose_formula(salt_decomp['cation']['formula'], salt_decomp['cation_charge'],
                                acid['anion']['formula'], acid['anion_charge'])
        return _finish_prediction(reactants, [salt, 'H2O', 'CO2'],
                                  'double replacement (gas formation)', 'high',
                                  f'Acid + carbonate/bicarbonate → {format_formula_unicode(salt)} + water + carbon dioxide.',
                                  ['Carbonic acid is unstable and decomposes to H₂O and CO₂.'])
    if an_key in ('SO3', 'HSO3'):
        salt = _compose_formula(salt_decomp['cation']['formula'], salt_decomp['cation_charge'],
                                acid['anion']['formula'], acid['anion_charge'])
        return _finish_prediction(reactants, [salt, 'H2O', 'SO2'],
                                  'double replacement (gas formation)', 'high',
                                  'Acid + sulfite → salt + water + sulfur dioxide.',
                                  ['Sulfurous acid decomposes to H₂O and SO₂.'])
    if an_key == 'S':
        salt = _compose_formula(salt_decomp['cation']['formula'], salt_decomp['cation_charge'],
                                acid['anion']['formula'], acid['anion_charge'])
        return _finish_prediction(reactants, [salt, 'H2S'],
                                  'double replacement (gas formation)', 'high',
                                  'Acid + sulfide → salt + hydrogen sulfide.',
                                  ['Sulfide ion is protonated to H₂S gas.'])
    return None


def _predict_metal_acid(reactants: List[str]) -> Optional[Dict[str, Any]]:
    acid_hits = [(i, _is_acid(r)) for i, r in enumerate(reactants)]
    acid_hits = [(i, d) for i, d in acid_hits if d]
    if len(reactants) != 2 or len(acid_hits) != 1:
        return None
    acid_idx, acid = acid_hits[0]
    metal_idx_local = 1 - acid_idx
    metal = _is_element_formula(_clean_species(reactants[metal_idx_local]))
    if not metal or metal == 'H' or metal not in _METAL_ION_CHARGE:
        return None
    acid_f = _clean_species(reactants[acid_idx])
    an_key = acid['anion'].get('body') or acid['anion']['formula']
    if acid_f == 'HNO3' or an_key in ('NO3', 'MnO4', 'Cr2O7'):
        return _cannot_predict(reactants, 'Nitric acid and other oxidising acids do not simply give hydrogen; the products depend on concentration and temperature.')
    idx_metal = _activity_index(metal)
    idx_h = _activity_index('H')
    if idx_metal is None or idx_h is None or idx_metal > idx_h:
        return _no_reaction(reactants, f'{ELEMENT_NAMES_ALL.get(metal, metal)} is below hydrogen in the activity series, so it does not displace hydrogen from {format_formula_unicode(acid_f)}.',
                            ['Activity series of metals'])
    charge = _metal_charge(metal, an_key)
    cation = f'{metal}{charge if charge > 1 else ""}+'
    salt = _compose_formula(cation, charge, acid['anion']['formula'], acid['anion_charge'])
    return _finish_prediction(reactants, [salt, 'H2'],
                              'single replacement', 'high',
                              f'{ELEMENT_NAMES_ALL.get(metal, metal)} is above hydrogen in the activity series and displaces H⁺ from {format_formula_unicode(acid_f)}.',
                              ['Activity series: metals above H displace hydrogen from dilute acids.'])


def _predict_metal_water(reactants: List[str], parsed: Optional[Dict[str, Any]] = None) -> Optional[Dict[str, Any]]:
    if len(reactants) != 2:
        return None
    metal = None
    water_idx = None
    for i, r in enumerate(reactants):
        if _clean_species(r) == 'H2O':
            water_idx = i
        el = _is_element_formula(_clean_species(r))
        if el and el in _METAL_ION_CHARGE and el != 'H':
            metal = el
            metal_idx = i
    if metal is None or water_idx is None:
        return None
    if metal in ('Li', 'Na', 'K', 'Rb', 'Cs', 'Ca', 'Sr', 'Ba'):
        charge = _METAL_ION_CHARGE[metal]
        cation = f'{metal}{charge if charge > 1 else ""}+'
        hydroxide = _compose_formula(cation, charge, 'OH-', -1)
        return _finish_prediction(reactants, [hydroxide, 'H2'],
                                  'single replacement', 'high',
                                  f'{ELEMENT_NAMES_ALL.get(metal, metal)} reacts with cold water to form {format_formula_unicode(hydroxide)} and hydrogen gas.',
                                  ['Alkali and alkaline-earth metals react with water to give a hydroxide and H₂.'])
    if metal == 'Cu':
        return _no_reaction(reactants, 'Copper is below hydrogen in the activity series and does not react with water.', ['Activity series of metals'])
    return None


def _predict_single_replacement(reactants: List[str], parsed: Optional[Dict[str, Any]] = None) -> Optional[Dict[str, Any]]:
    if len(reactants) != 2:
        return None
    elems = {}
    for i, r in enumerate(reactants):
        plain = _clean_species(r)
        el = _is_element_formula(plain)
        elems[i] = el
    if sum(1 for v in elems.values() if v) != 1:
        return None
    ei = next(i for i, v in elems.items() if v)
    si = 1 - ei
    element = elems[ei]
    salt_f = _clean_species(reactants[si])
    decomp = _decompose_salt(salt_f)
    if not decomp:
        return None
    # Halogen displacement: Cl2 + NaBr -> NaCl + Br2
    if element in HALOGEN_ACTIVITY:
        an_el = next(iter(decomp['anion']['elements'])) if len(decomp['anion']['elements']) == 1 else None
        if an_el in HALOGEN_ACTIVITY and decomp['anion']['charge'] == -1 and decomp['cation']['formula'] != 'H+':
            if HALOGEN_ACTIVITY.index(element) < HALOGEN_ACTIVITY.index(an_el):
                salt = _compose_formula(decomp['cation']['formula'], decomp['cation_charge'],
                                        f'{element}-', -1)
                return _finish_prediction(reactants, [salt, f'{an_el}2'],
                                          'single replacement', 'high',
                                          f'{element} is above {an_el} in the halogen activity series and displaces it from {format_formula_unicode(salt_f)}.',
                                          ['Halogen activity: F₂ > Cl₂ > Br₂ > I₂.'])
            return _no_reaction(reactants, f'{element} is below {an_el} in the halogen activity series and cannot displace it.',
                                ['Halogen activity: F₂ > Cl₂ > Br₂ > I₂.'])
    # Metal + salt: only if the element is a metal and salt cation is a metal.
    if element not in _METAL_ION_CHARGE:
        return None
    cat_el = next(iter(decomp['cation']['elements']))
    if decomp['cation']['formula'] == 'H+':
        return None
    if len(decomp['cation']['elements']) != 1:
        return None
    idx_new = _activity_index(element)
    idx_old = _activity_index(cat_el)
    if idx_new is None or idx_old is None:
        return None
    if idx_new > idx_old:
        return _no_reaction(reactants, f'{ELEMENT_NAMES_ALL.get(element, element)} is less reactive than {ELEMENT_NAMES_ALL.get(cat_el, cat_el)} in the activity series, so no displacement occurs.',
                            ['Activity series of metals'])
    new_charge = _metal_charge(element, decomp['anion'].get('body') or decomp['anion']['formula'])
    new_cation = f'{element}{new_charge if new_charge > 1 else ""}+'
    new_salt = _compose_formula(new_cation, new_charge, decomp['anion']['formula'], decomp['anion_charge'])
    old_metal = cat_el
    return _finish_prediction(reactants, [new_salt, old_metal],
                              'single replacement', 'high',
                              f'{ELEMENT_NAMES_ALL.get(element, element)} is above {ELEMENT_NAMES_ALL.get(cat_el, cat_el)} in the activity series and displaces it from {format_formula_unicode(salt_f)}.',
                              ['Activity series of metals'])


def _predict_combustion(reactants: List[str]) -> Optional[Dict[str, Any]]:
    if len(reactants) != 2:
        return None
    o2_idx = None
    fuel_idx = None
    for i, r in enumerate(reactants):
        plain = _clean_species(r)
        if plain == 'O2':
            o2_idx = i
        else:
            fuel_idx = i
    if o2_idx is None or fuel_idx is None:
        return None
    fuel = _clean_species(reactants[fuel_idx])
    try:
        parsed = parse_chemical_formula(fuel)
    except CalculatorError:
        return None
    els = parsed['elements']
    if parsed['charge'] != 0:
        return None
    if set(els) <= {'C', 'H', 'O'} and 'C' in els and 'H' in els:
        kind = 'hydrocarbon' if 'O' not in els else 'oxygenated organic compound'
        return _finish_prediction(reactants, ['CO2', 'H2O'], 'combustion', 'high',
                                  f'Complete combustion of the {kind} {format_formula_unicode(fuel)} in excess oxygen gives carbon dioxide and water.',
                                  ['Complete combustion: CₓHᵧ(O₂) + O₂ → CO₂ + H₂O.'],
                                  include_ionic=False)
    if fuel == 'C':
        return _finish_prediction([fuel, 'O2'], ['CO2'], 'combustion', 'high',
                                  'Carbon burns in excess oxygen to carbon dioxide.',
                                  ['Complete combustion of carbon: C + O₂ → CO₂.'], include_ionic=False)
    if fuel == 'S':
        return _finish_prediction([fuel, 'O2'], ['SO2'], 'combustion', 'high',
                                  'Sulfur burns in oxygen to sulfur dioxide.',
                                  ['S + O₂ → SO₂.'], include_ionic=False)
    if fuel == 'H2':
        return _finish_prediction([fuel, 'O2'], ['H2O'], 'combustion', 'high',
                                  'Hydrogen burns in oxygen to water.',
                                  ['2H₂ + O₂ → 2H₂O.'], include_ionic=False)
    if set(els) <= {'C', 'O'} and 'C' in els and fuel != 'CO':
        return None
    if fuel == 'CO':
        return _finish_prediction(['CO', 'O2'], ['CO2'], 'combustion', 'high',
                                  'Carbon monoxide burns in oxygen to carbon dioxide.',
                                  ['2CO + O₂ → 2CO₂.'], include_ionic=False)
    # Metal + O2 -> metal oxide
    el = _is_element_formula(fuel)
    if el and el not in ('F', 'Cl', 'Br', 'I', 'N', 'O', 'C', 'S', 'H', 'P', 'Si', 'B', 'Se'):
        if el == 'Fe':
            return _finish_prediction(reactants, ['Fe2O3'], 'synthesis', 'high',
                                      'Iron burns in oxygen to form iron(III) oxide.',
                                      ['4Fe + 3O₂ → 2Fe₂O₃.'], include_ionic=False)
        charge = _metal_charge(el, 'O')
        oxide = _compose_formula(f'{el}{charge if charge > 1 else ""}+', charge, 'O^2-', -2)
        return _finish_prediction([fuel, 'O2'], [oxide], 'synthesis', 'high',
                                  f'{ELEMENT_NAMES_ALL.get(el, el)} reacts with oxygen to form {format_formula_unicode(oxide)}.',
                                  ['Metal + oxygen → metal oxide.'], include_ionic=False)
    if el == 'P':
        return _finish_prediction([fuel, 'O2'], ['P4O10'], 'combustion', 'high',
                                  'Phosphorus burns in excess oxygen to phosphorus(V) oxide.',
                                  ['P₄ + 5O₂ → P₄O₁₀.'], include_ionic=False)
    return None


def _predict_oxide_water(reactants: List[str]) -> Optional[Dict[str, Any]]:
    if len(reactants) != 2:
        return None
    if 'H2O' not in [_clean_species(r) for r in reactants]:
        return None
    other = next(_clean_species(r) for r in reactants if _clean_species(r) != 'H2O')
    if other in ('CO2',):
        return _finish_prediction([other, 'H2O'], ['H2CO3'], 'synthesis', 'medium',
                                  'Carbon dioxide dissolves in water to form carbonic acid.',
                                  ['CO₂ + H₂O ⇌ H₂CO₃.'], include_ionic=False)
    if other == 'SO2':
        return _finish_prediction([other, 'H2O'], ['H2SO3'], 'synthesis', 'high',
                                  'Sulfur dioxide with water forms sulfurous acid.',
                                  ['SO₂ + H₂O → H₂SO₃.'], include_ionic=False)
    if other == 'SO3':
        return _finish_prediction([other, 'H2O'], ['H2SO4'], 'synthesis', 'high',
                                  'Sulfur trioxide with water forms sulfuric acid.',
                                  ['SO₃ + H₂O → H₂SO₄.'], include_ionic=False)
    if other in ('P4O10', 'P2O5'):
        return _finish_prediction([other, 'H2O'], ['H3PO4'], 'synthesis', 'high',
                                  'Phosphorus(V) oxide with water forms phosphoric acid.',
                                  ['P₄O₁₀ + 6H₂O → 4H₃PO₄.'], include_ionic=False)
    decomp = _decompose_salt(other)
    if decomp and decomp['anion']['formula'] == 'O^2-':
        cat = decomp['cation']['formula']
        charge = decomp['cation_charge']
        hydroxide = _compose_formula(cat, charge, 'OH-', -1)
        if next(iter(decomp['cation']['elements'])) in ('Li', 'Na', 'K', 'Rb', 'Cs', 'Ca', 'Sr', 'Ba', 'Mg'):
            certainty = 'high' if next(iter(decomp['cation']['elements'])) in ('Li', 'Na', 'K', 'Rb', 'Cs', 'Ca', 'Sr', 'Ba') else 'medium'
            return _finish_prediction([other, 'H2O'], [hydroxide], 'synthesis', certainty,
                                      f'{format_formula_unicode(other)} reacts with water to form {format_formula_unicode(hydroxide)}.',
                                      ['Metal oxide + water → metal hydroxide.'], include_ionic=False)
    return None


def _predict_synthesis(reactants: List[str], parsed: Optional[Dict[str, Any]] = None) -> Optional[Dict[str, Any]]:
    if len(reactants) != 2:
        return None
    a, b = _clean_species(reactants[0]), _clean_species(reactants[1])
    els = [_is_element_formula(x) for x in (a, b)]
    # Two elements
    if els[0] and els[1]:
        e1, e2 = els
        pair = {e1, e2}
        if pair == {'H', 'N'}:
            return _finish_prediction([a, b], ['NH3'], 'synthesis', 'medium',
                                      'Hydrogen and nitrogen combine (Haber process, catalyst and pressure) to form ammonia.',
                                      ['N₂ + 3H₂ ⇌ 2NH₃ (iron catalyst, high pressure).'], include_ionic=False)
        if pair == {'H', 'O'}:
            return _finish_prediction([a, b], ['H2O'], 'synthesis', 'high', 'Hydrogen and oxygen form water.',
                                      ['2H₂ + O₂ → 2H₂O.'], include_ionic=False)
        if 'H' in pair:
            other = e2 if e1 == 'H' else e1
            if other in ('Cl', 'Br', 'I', 'F'):
                return _finish_prediction([a, b], [f'H{other}'], 'synthesis', 'high',
                                          f'Hydrogen and {other} form hydrogen {other.lower()}ide.',
                                          ['H₂ + X₂ → 2HX.'], include_ionic=False)
            if other == 'S':
                return _finish_prediction([a, b], ['H2S'], 'synthesis', 'high', 'Hydrogen and sulfur form hydrogen sulfide.',
                                          ['H₂ + S → H₂S.'], include_ionic=False)
        if 'O' in pair:
            other = e2 if e1 == 'O' else e1
            if other == 'Fe':
                return _finish_prediction([a, b], ['Fe2O3'], 'synthesis', 'high',
                                          'Iron burns in oxygen to form iron(III) oxide.',
                                          ['4Fe + 3O₂ → 2Fe₂O₃.'], include_ionic=False)
            if other == 'C':
                return _finish_prediction([a, b], ['CO2'], 'synthesis', 'high', 'Carbon and oxygen form carbon dioxide.',
                                          ['C + O₂ → CO₂.'], include_ionic=False)
            if other == 'S':
                return _finish_prediction([a, b], ['SO2'], 'synthesis', 'high', 'Sulfur and oxygen form sulfur dioxide.',
                                          ['S + O₂ → SO₂.'], include_ionic=False)
            if other in _METAL_ION_CHARGE:
                charge = _metal_charge(other, 'O')
                oxide = _compose_formula(f'{other}{charge if charge > 1 else ""}+', charge, 'O^2-', -2)
                return _finish_prediction([a, b], [oxide], 'synthesis', 'high',
                                          f'{ELEMENT_NAMES_ALL.get(other, other)} and oxygen form {format_formula_unicode(oxide)}.',
                                          ['Metal + oxygen → metal oxide.'], include_ionic=False)
        if 'Cl' in pair or 'Br' in pair or 'I' in pair or 'F' in pair:
            halogen = next(x for x in (e1, e2) if x in ('Cl', 'Br', 'I', 'F'))
            other = e2 if e1 == halogen else e1
            if other in _METAL_ION_CHARGE:
                charge = 3 if other == 'Fe' and halogen in ('Cl', 'Br', 'I') else _metal_charge(other, halogen)
                halide = _compose_formula(f'{other}{charge if charge > 1 else ""}+', charge, f'{halogen}-', -1)
                return _finish_prediction([a, b], [halide], 'synthesis', 'high',
                                          f'{ELEMENT_NAMES_ALL.get(other, other)} reacts with {halogen} to form {format_formula_unicode(halide)}.',
                                          ['Metal + halogen → metal halide.'], include_ionic=False)
        if 'S' in pair:
            other = e2 if e1 == 'S' else e1
            if other in _METAL_ION_CHARGE:
                charge = _metal_charge(other, 'S')
                if other == 'Cu':
                    charge = 2
                sulfide = _compose_formula(f'{other}{charge if charge > 1 else ""}+', charge, 'S^2-', -2)
                return _finish_prediction([a, b], [sulfide], 'synthesis', 'high',
                                          f'{ELEMENT_NAMES_ALL.get(other, other)} and sulfur form {format_formula_unicode(sulfide)}.',
                                          ['Metal + sulfur → metal sulfide.'], include_ionic=False)
        if 'N' in pair:
            other = e2 if e1 == 'N' else e1
            if other in ('Mg', 'Ca', 'Al', 'Li'):
                charge = _METAL_ION_CHARGE[other]
                nitride = _compose_formula(f'{other}{charge if charge > 1 else ""}+', charge, 'N^3-', -3)
                return _finish_prediction([a, b], [nitride], 'synthesis', 'medium',
                                          f'{ELEMENT_NAMES_ALL.get(other, other)} reacts with nitrogen at high temperature to form {format_formula_unicode(nitride)}.',
                                          ['Metal + nitrogen → metal nitride.'], include_ionic=False)
        return None
    # Non-metal oxide + O2
    pairs = {a, b}
    if 'O2' in pairs:
        other = b if a == 'O2' else a
        mapping = {'SO2': ('SO3', 'Sulfur dioxide is oxidised to sulfur trioxide (catalyst, heat).'),
                   'CO': ('CO2', 'Carbon monoxide is oxidised to carbon dioxide.'),
                   'NO': ('NO2', 'Nitric oxide is oxidised to nitrogen dioxide.'),
                   'P4': ('P4O10', 'Phosphorus burns to phosphorus(V) oxide.')}
        if other in mapping:
            prod, text = mapping[other]
            return _finish_prediction([a, b], [prod], 'synthesis', 'high', text,
                                      ['Oxide + oxygen → higher oxide.'], include_ionic=False)
    # Ammonia + acid (gas-phase)
    if 'NH3' in pairs:
        other = b if a == 'NH3' else a
        acid = _is_acid(other)
        if acid:
            salt = _compose_formula('NH4+', 1, acid['anion']['formula'], acid['anion_charge'])
            return _finish_prediction([a, b], [salt], 'synthesis', 'high',
                                      f'Ammonia and {format_formula_unicode(other)} form {format_formula_unicode(salt)}.',
                                      ['NH₃ + H⁺ → NH₄⁺.'], include_ionic=False)
    return None


def _predict_double_replacement(reactants: List[str]) -> Optional[Dict[str, Any]]:
    if len(reactants) != 2:
        return None
    d1, d2 = _decompose_salt(_clean_species(reactants[0])), _decompose_salt(_clean_species(reactants[1]))
    if not d1 or not d2:
        return None
    # Acid/base pairs are handled earlier.
    c1, a1 = d1['cation'], d1['anion']
    c2, a2 = d2['cation'], d2['anion']
    # Swap partners: c1+a2 and c2+a1.
    salt1 = _compose_formula(c1['formula'], d1['cation_charge'], a2['formula'], d2['anion_charge'])
    salt2 = _compose_formula(c2['formula'], d2['cation_charge'], a1['formula'], d1['anion_charge'])
    sol1 = _solubility_state(salt1)
    sol2 = _solubility_state(salt2)
    precip = [s for s, st in ((salt1, sol1), (salt2, sol2)) if st == 's']
    if not precip:
        # Special: NH4+ + OH- -> NH3 + H2O
        forms = {c1['formula'], c2['formula']}
        anions = {a1['formula'], a2['formula']}
        if 'NH4+' in forms and 'OH-' in anions:
            other_cation = c2['formula'] if c1['formula'] == 'NH4+' else c1['formula']
            other_cation_charge = d2['cation_charge'] if c1['formula'] == 'NH4+' else d1['cation_charge']
            other_anion_formula = a2['formula'] if a1['formula'] == 'OH-' else a1['formula']
            other_anion_charge = d2['anion_charge'] if a1['formula'] == 'OH-' else d1['anion_charge']
            salt = _compose_formula(other_cation, other_cation_charge, other_anion_formula, other_anion_charge)
            return _finish_prediction(reactants, [salt, 'NH3', 'H2O'], 'double replacement (gas formation)', 'high',
                                      'Ammonium salts react with strong bases on warming to release ammonia gas.',
                                      ['NH₄⁺ + OH⁻ → NH₃(g) + H₂O.'])
        return _no_reaction(reactants, 'Both possible products are soluble, so all ions remain spectators in solution.',
                            ['Solubility rules: no precipitate, gas or weak electrolyte is formed.'])
    # Order products: precipitate first, then soluble salt (matches conventional writing).
    if sol2 == 's' and sol1 != 's':
        products = [salt2, salt1]
        precip = [salt2]
    else:
        products = [salt1, salt2]
    return _finish_prediction(reactants, products, 'double replacement (precipitation)', 'high',
                              f'Exchange of ions forms the insoluble precipitate {format_formula_unicode(precip[0])}.',
                              ['Solubility rules: a combination of ions gives an insoluble solid.'], precipitates=precip)


def _ion_keys_from_reactants(reactants: List[str]) -> List[str]:
    keys: List[str] = []
    for r in reactants:
        plain = _clean_species(r)
        decomp = _decompose_salt(plain)
        if decomp:
            for _ in range(decomp['cation_count']):
                keys.append(decomp['cation']['formula'])
            for _ in range(decomp['anion_count']):
                keys.append(decomp['anion']['formula'])
        else:
            keys.append(plain)
    return keys


def _canonical_ion(formula: str) -> str:
    info = _ion_info(formula)
    return json.dumps([sorted(info['elements'].items()), info['charge']])


def _predict_redox(reactants: List[str]) -> Optional[Dict[str, Any]]:
    plain_list = [_clean_species(r) for r in reactants]
    # Direct ionic/template inputs (ions written explicitly).
    keys = list(plain_list)
    ion_keys = _ion_keys_from_reactants(reactants)
    canon = {_canonical_ion(f) for f in keys + ion_keys}
    def has(formula: str) -> bool:
        return _canonical_ion(formula) in canon
    # Permanganate + iron(II) in acid
    if has('MnO4-') and has('Fe2+') and has('H+'):
        react = [f for f in keys if f]
        # Keep only the listed reactants (ionic form) unless molecular spectators exist.
        products = ['Mn2+', 'Fe3+', 'H2O']
        try:
            return _finish_prediction(keys, products, 'redox (permanganate)', 'high',
                                      'In acidic solution permanganate oxidises Fe²⁺ to Fe³⁺ while Mn(VII) is reduced to Mn²⁺.',
                                      ['MnO₄⁻ + 5Fe²⁺ + 8H⁺ → Mn²⁺ + 5Fe³⁺ + 4H₂O'])
        except CalculatorError:
            pass
    if has('MnO4-') and has('C2O4^2-') and has('H+'):
        try:
            return _finish_prediction(keys, ['Mn2+', 'CO2', 'H2O'], 'redox (permanganate)', 'high',
                                      'Permanganate oxidises oxalate to carbon dioxide in acidic solution.',
                                      ['2MnO₄⁻ + 5C₂O₄²⁻ + 16H⁺ → 2Mn²⁺ + 10CO₂ + 8H₂O'])
        except CalculatorError:
            pass
    if has('MnO4-') and has('H2O2') and has('H+'):
        try:
            return _finish_prediction(keys, ['Mn2+', 'O2', 'H2O'], 'redox (permanganate)', 'high',
                                      'Permanganate oxidises hydrogen peroxide to oxygen in acidic solution.',
                                      ['2MnO₄⁻ + 5H₂O₂ + 6H⁺ → 2Mn²⁺ + 5O₂ + 8H₂O'])
        except CalculatorError:
            pass
    if has('Cr2O7^2-') and has('Fe2+') and has('H+'):
        try:
            return _finish_prediction(keys, ['Cr3+', 'Fe3+', 'H2O'], 'redox (dichromate)', 'high',
                                      'Dichromate oxidises Fe²⁺ to Fe³⁺ in acidic solution and is reduced to Cr³⁺.',
                                      ['Cr₂O₇²⁻ + 6Fe²⁺ + 14H⁺ → 2Cr³⁺ + 6Fe³⁺ + 7H₂O'])
        except CalculatorError:
            pass
    # Molecular KMnO4 + HCl -> KCl + MnCl2 + Cl2 + H2O
    if any(f in ('KMnO4', 'NaMnO4') for f in plain_list) and 'HCl' in plain_list:
        m = next(f for f in plain_list if f in ('KMnO4', 'NaMnO4'))
        alkali = 'K' if m == 'KMnO4' else 'Na'
        try:
            return _finish_prediction([m, 'HCl'], [f'{alkali}Cl', 'MnCl2', 'Cl2', 'H2O'], 'redox (permanganate)', 'medium',
                                      'Permanganate oxidises chloride to chlorine in concentrated hydrochloric acid.',
                                      ['2KMnO₄ + 16HCl → 2KCl + 2MnCl₂ + 5Cl₂ + 8H₂O'])
        except CalculatorError:
            pass
    # Molecular permanganate + FeSO4 + H2SO4
    if 'KMnO4' in plain_list and 'FeSO4' in plain_list and 'H2SO4' in plain_list:
        try:
            return _finish_prediction(['KMnO4', 'FeSO4', 'H2SO4'], ['K2SO4', 'MnSO4', 'Fe2(SO4)3', 'H2O'],
                                      'redox (permanganate)', 'medium',
                                      'Acidic permanganate oxidises Fe²⁺ (from FeSO₄) to Fe³⁺.',
                                      ['2KMnO₄ + 10FeSO₄ + 8H₂SO₄ → K₂SO₄ + 2MnSO₄ + 5Fe₂(SO₄)₃ + 8H₂O'])
        except CalculatorError:
            pass
    return None


def tool_predict_products(args: Dict[str, Any]) -> Dict[str, Any]:
    parsed = _parse_reaction_input(args)
    reactants = parsed['reactants']
    # If the caller wrote both sides, balance what they wrote and classify it.
    if parsed['given_products']:
        products = parsed['given_products']
        precip = [p for p in products if _solubility_state(p) == 's']
        rtype = 'balanced reaction'
        if len(reactants) == 1:
            rtype = 'decomposition'
        elif any(_clean_species(r) == 'O2' for r in reactants):
            rtype = 'combustion'
        elif any(_is_acid(r) for r in reactants) and any(_is_base(r) for r in reactants):
            rtype = 'neutralisation'
        elif precip:
            rtype = 'double replacement (precipitation)'
        elif sum(1 for r in reactants if _is_element_formula(_clean_species(r))) == 1:
            rtype = 'single replacement'
        bal = _balance_prediction(reactants, products, precip, reaction_type=rtype,
                                  conditions_text=parsed['conditions'])
        return {
            'ok': True, 'tool': 'predict_products', 'input': parsed['raw'],
            'reactants': reactants, 'products': bal['products_out'],
            'reactant_names': bal['reactant_names'], 'product_names': bal['product_names'],
            'reactant_records': bal['reactants_out'], 'product_records': bal['products_out'],
            'reaction_type': rtype, 'certainty': 'high', 'predicted': True,
            'given_products': True, 'equation': bal['equation'],
            'equation_unicode': bal['equation_unicode'], 'equation_display': bal['equation_display'],
            'equation_with_states': bal['equation_with_states'],
            'equation_with_states_display': bal['equation_with_states_display'],
            'equation_plain': bal['equation_plain'], 'latex': bal['latex'],
            'coefficients': bal['coefficients'], 'verified': bal['verified'],
            'explanation': 'The equation was balanced as written.', 'rules': ['Conservation of atoms and charge.'],
            'steps': [{'rule': 'Balance the given equation', 'detail': bal['equation_unicode'], 'latex': bal['latex']}],
            'summary': f'Balanced: {bal["equation_unicode"]}',
        }
    # Validate all reactant formulas up front.
    for r in reactants:
        parse_chemical_formula(r)
    if len(reactants) == 1:
        outcome = _predict_decomposition(reactants, parsed)
        if outcome is not None:
            return outcome
        return _cannot_predict(reactants, 'No decomposition rule matches this single reactant. Specify heat or electrolysis if appropriate, or provide the products.')
    # Redox templates first (they may involve 3 species).
    outcome = _predict_redox(reactants)
    if outcome is not None:
        return outcome
    if len(reactants) == 2:
        for rule in (_predict_combustion, _predict_acid_base, _predict_metal_water,
                     _predict_metal_acid, _predict_acid_plus_salt, _predict_single_replacement,
                     _predict_oxide_water, _predict_synthesis, _predict_double_replacement):
            outcome = rule(reactants)
            if outcome is not None:
                return outcome
    return _cannot_predict(reactants, 'No prediction rule matches these reactants; products cannot be predicted reliably from the built-in rules.')


# ---------------------------------------------------------------------------
# Stoichiometry
# ---------------------------------------------------------------------------

def _formula_key(formula: str) -> str:
    parsed = parse_chemical_formula(formula)
    return json.dumps([sorted(parsed['elements'].items()), parsed['charge']])


def _match_species(name: str, species: List[str]) -> Optional[str]:
    plain = _clean_species(name)
    try:
        key = _formula_key(plain)
    except CalculatorError:
        return None
    for sp in species:
        if _clean_species(sp) == plain:
            return sp
        try:
            if _formula_key(sp) == key:
                return sp
        except CalculatorError:
            continue
    return None


def _amount_to_moles(entry: Dict[str, Any], species: str, molar_mass: float) -> Tuple[float, str]:
    # Explicit amount types in priority order.
    for key in ('moles', 'mol', 'amount_mol'):
        if key in entry and entry[key] is not None:
            return _number(entry, key, field=key), 'mol'
    for key in ('grams', 'mass_g', 'mass', 'g'):
        if key in entry and entry[key] is not None:
            return _number(entry, key, field=key) / molar_mass, 'g'
    for key in ('milligrams', 'mass_mg'):
        if key in entry and entry[key] is not None:
            return _number(entry, key, field=key) / 1000.0 / molar_mass, 'g'
    for key in ('particles', 'molecules', 'formula_units'):
        if key in entry and entry[key] is not None:
            return _number(entry, key, field=key) / AVOGADRO, 'particles'
    conc = _number(entry, 'concentration_m', 'molarity', 'c')
    vol_ml = _number(entry, 'volume_ml')
    vol_l = _number(entry, 'volume_l', 'volume')
    if conc is not None and (vol_ml is not None or vol_l is not None):
        litres = vol_ml / 1000.0 if vol_ml is not None else float(vol_l)
        return conc * litres, 'solution'
    for key in ('volume_l', 'volume_litres', 'volume'):
        if key in entry and entry[key] is not None:
            temp = _number(entry, 'temperature_k', default=STP_TEMPERATURE_K)
            press = _number(entry, 'pressure_atm', default=STP_PRESSURE_ATM)
            return _number(entry, key, field=key) * press / (R_L_ATM * temp), 'gas'
    raise CalculatorError(
        f"No amount supplied for {species}; provide one of grams, mass_g, moles, particles, volume_l or concentration_m with volume",
        'invalid_arguments')


def _parse_given_amounts(args: Dict[str, Any], species: List[str], molar_masses: Dict[str, float]) -> List[Dict[str, Any]]:
    raw = _arg(args, 'given', 'amounts', 'inputs', 'quantities')
    entries: List[Dict[str, Any]] = []
    if isinstance(raw, list):
        for item in raw:
            if not isinstance(item, dict):
                _fail("Each 'given' item must be an object such as {'species': 'H2', 'grams': 4.0}", 'invalid_arguments')
            entries.append(dict(item))
    elif isinstance(raw, dict):
        for name, value in raw.items():
            if isinstance(value, dict):
                item = dict(value)
                item.setdefault('species', name)
            else:
                item = {'species': name, 'grams': value}
            entries.append(item)
    elif raw is not None:
        _fail("'given' must be an object or list of objects", 'invalid_arguments')
    else:
        # Top-level shorthand: species/formula + grams/moles/...
        species_arg = _arg(args, 'species', 'formula', 'reactant', 'substance')
        if species_arg:
            item = {'species': species_arg}
            for key in ('grams', 'mass_g', 'mass', 'moles', 'mol', 'particles', 'volume_l',
                        'concentration_m', 'volume_ml'):
                if key in args and args[key] is not None:
                    item[key] = args[key]
            if len(item) == 1:
                _fail("Provide an amount for the given species (grams, mass_g, moles, particles or volume_l)", 'invalid_arguments')
            entries.append(item)
    if not entries:
        _fail("Missing 'given' amount (species and grams/moles/...) or 'species' plus an amount", 'invalid_arguments')
    out: List[Dict[str, Any]] = []
    for item in entries:
        name = _arg(item, 'species', 'formula', 'name', 'substance')
        if not name:
            _fail("Each given amount needs a 'species'", 'invalid_arguments')
        matched = _match_species(str(name), species)
        if not matched:
            _fail(f"Species '{name}' is not in the reaction (species: {', '.join(species)})", 'species_not_in_equation')
        moles, source = _amount_to_moles(item, matched, molar_masses[matched])
        out.append({'species': matched, 'moles': moles, 'source': source, 'input': item})
    return out


def tool_stoichiometry(args: Dict[str, Any]) -> Dict[str, Any]:
    equation = _text(args, 'equation', 'reaction', 'input', 'text', field='equation')
    equation = normalize_formula_unicode(equation)
    try:
        bal = chem.balance_equation(equation)
    except Exception as exc:
        raise CalculatorError(f'Could not balance the reaction: {exc}', 'balance_error')
    if not bal.get('verified'):
        raise CalculatorError('The reaction did not pass the atom/charge balance check', 'balance_error')
    reactants = [_clean_species(s) for s in bal['reactants']]
    products = [_clean_species(s) for s in bal['products']]
    species = reactants + products
    coeffs = bal['coefficients']
    n_r = len(reactants)
    if any(c <= 0 for c in coeffs):
        raise CalculatorError('Balanced coefficients must be positive', 'balance_error')
    mol_masses = {sp: molar_mass_value(sp) for sp in species}
    given = _parse_given_amounts(args, species, mol_masses)
    coeff_of = {sp: coeffs[i] for i, sp in enumerate(species)}
    extent_candidates = []
    for g in given:
        c = coeff_of[g['species']]
        extent_candidates.append((g['moles'] / c, g['species']))
    extent, limiting_species = min(extent_candidates, key=lambda x: x[0])
    target_name = _arg(args, 'target', 'product', 'target_species', 'product_species', 'to', 'find')
    if target_name is None:
        target_species = products[0]
    else:
        matched = _match_species(str(target_name), species)
        if not matched:
            _fail(f"Target '{target_name}' is not in the reaction (species: {', '.join(species)})", 'species_not_in_equation')
        target_species = matched
    target_coeff = coeff_of[target_species]
    target_moles = extent * target_coeff
    target_mass = target_moles * mol_masses[target_species]
    target_particles = target_moles * AVOGADRO
    temperature_k = _number(args, 'temperature_k', 'temperature', default=STP_TEMPERATURE_K)
    pressure_atm = _number(args, 'pressure_atm', 'pressure', default=STP_PRESSURE_ATM)
    molar_volume = R_L_ATM * float(temperature_k) / float(pressure_atm)
    target_volume_l = target_moles * molar_volume
    target_state = _state_for(target_species, '', is_product=target_species in products)
    is_gas = target_state == 'g'
    given_records = []
    excess: Dict[str, Any] = {}
    for g in given:
        sp = g['species']
        c = coeff_of[sp]
        consumed = extent * c
        left = g['moles'] - consumed
        rec = {
            'species': sp, 'display': format_formula_unicode(sp), 'moles': round(g['moles'], 8),
            'grams': round(g['moles'] * mol_masses[sp], 8), 'coefficient': c,
            'limiting': sp == limiting_species and len(given) > 1,
            'consumed_moles': round(consumed, 8),
            'remaining_moles': round(max(0.0, left), 8),
            'remaining_grams': round(max(0.0, left) * mol_masses[sp], 8),
        }
        given_records.append(rec)
        if sp != limiting_species or len(given) == 1:
            if len(given) > 1:
                excess[sp] = {'moles_left': round(max(0.0, left), 8),
                              'grams_left': round(max(0.0, left) * mol_masses[sp], 8),
                              'display': format_formula_unicode(sp)}
    percent_yield = None
    actual = _number(args, 'actual_yield_g', 'actual_yield', 'actual_mass_g')
    if actual is not None and target_mass > 0:
        percent_yield = actual / target_mass * 100.0
    answer = f'{_fmt_sig_keep(target_mass, 3)} g'
    result: Dict[str, Any] = {
        'ok': True, 'tool': 'stoichiometry', 'equation': bal['equation'].replace('->', '→').replace('<=>', '⇌'),
        'balanced_equation': bal['equation'], 'latex': bal['latex'],
        'reactants': reactants, 'products': products, 'coefficients': coeffs,
        'given': given_records,
        'limiting_reagent': limiting_species if len(given) > 1 else (limiting_species if args.get('limiting') else None),
        'limiting_reagent_species': limiting_species,
        'excess': excess,
        'target': {
            'species': target_species, 'display': format_formula_unicode(target_species),
            'coefficient': target_coeff, 'moles': round(target_moles, 8),
            'grams': round(target_mass, 8), 'mass_g': round(target_mass, 6),
            'particles': target_particles,
            'volume_l': round(target_volume_l, 6) if is_gas else None,
            'volume_l_stp': round(target_moles * STP_MOLAR_VOLUME_L, 6) if is_gas else None,
            'state': target_state, 'molar_mass': round(mol_masses[target_species], 6),
        },
        'theoretical_yield_g': round(target_mass, 6),
        'answer': answer,
        'formatted': f'{format_formula_unicode(target_species)}: {answer}',
        'molar_masses': {sp: round(mol_masses[sp], 6) for sp in species},
        'steps': [
            {'rule': 'Balance the equation', 'detail': bal['equation'].replace('->', '→'), 'latex': bal['latex']},
            {'rule': 'Convert the given amount to moles',
             'detail': '; '.join(f"{format_formula_unicode(g['species'])}: {g['moles']:.6g} mol" for g in given),
             'latex': ''},
            {'rule': 'Find the limiting reagent',
             'detail': f'Smallest mole ratio: {format_formula_unicode(limiting_species)} (extent {extent:.6g} mol)',
             'latex': ''},
            {'rule': 'Use the mole ratio',
             'detail': f"{target_coeff} mol {format_formula_unicode(target_species)} per {coeff_of[limiting_species]} mol {format_formula_unicode(limiting_species)}",
             'latex': ''},
            {'rule': 'Convert to the requested quantity',
             'detail': f"{format_formula_unicode(target_species)}: {target_moles:.6g} mol = {answer}",
             'latex': ''},
        ],
        'summary': f"{format_formula_unicode(target_species)} from {format_formula_unicode(limiting_species)}: {answer}",
    }
    if percent_yield is not None:
        result['percent_yield'] = round(percent_yield, 4)
        result['actual_yield_g'] = actual
        result['summary'] += f' (percent yield {percent_yield:.2f}%)'
    if len(given) > 1:
        result['summary'] = f"Limiting reagent: {format_formula_unicode(limiting_species)}; " + result['summary']
    return result


# ---------------------------------------------------------------------------
# Acids, bases and pH
# ---------------------------------------------------------------------------

_ACID_KA: Dict[str, float] = {
    'CH3COOH': 1.8e-5, 'C2H3O2H': 1.8e-5, 'HF': 6.8e-4, 'HNO2': 4.5e-4, 'HCN': 6.2e-10,
    'HCOOH': 1.8e-4, 'HCO2H': 1.8e-4, 'C6H5COOH': 6.5e-5, 'HClO': 3.0e-8, 'HBrO': 2.0e-9,
    'H2CO3': 4.3e-7, 'H2S': 9.1e-8, 'H3PO4': 7.1e-3, 'H2SO3': 1.5e-2, 'H2C2O4': 5.9e-2,
    'H2SiO3': 2.0e-10, 'H3BO3': 5.8e-10,
}
_BASE_KB: Dict[str, float] = {
    'NH3': 1.8e-5, 'CH3NH2': 4.4e-4, 'C2H5NH2': 5.6e-4, 'C5H5N': 1.7e-9, 'C6H5NH2': 4.3e-10,
}
_SUBSTANCE_ALIASES: Dict[str, str] = {
    'hydrochloric acid': 'HCl', 'nitric acid': 'HNO3', 'sulfuric acid': 'H2SO4',
    'hydrobromic acid': 'HBr', 'hydroiodic acid': 'HI', 'perchloric acid': 'HClO4',
    'chloric acid': 'HClO3', 'acetic acid': 'CH3COOH', 'ethanoic acid': 'CH3COOH',
    'hydrofluoric acid': 'HF', 'formic acid': 'HCOOH', 'methanoic acid': 'HCOOH',
    'carbonic acid': 'H2CO3', 'phosphoric acid': 'H3PO4', 'sulfurous acid': 'H2SO3',
    'benzoic acid': 'C6H5COOH', 'hypochlorous acid': 'HClO', 'nitrous acid': 'HNO2',
    'hydrocyanic acid': 'HCN', 'oxalic acid': 'H2C2O4',
    'sodium hydroxide': 'NaOH', 'potassium hydroxide': 'KOH', 'lithium hydroxide': 'LiOH',
    'calcium hydroxide': 'Ca(OH)2', 'barium hydroxide': 'Ba(OH)2', 'ammonia': 'NH3',
    'ammonium hydroxide': 'NH4OH', 'methylamine': 'CH3NH2', 'pyridine': 'C5H5N',
}


def _normalize_substance(name: str) -> str:
    s = _clean_species(str(name or ''))
    low = s.lower().strip()
    if low in _SUBSTANCE_ALIASES:
        return _SUBSTANCE_ALIASES[low]
    return s


def _acid_proton_count(formula: str) -> int:
    decomp = _decompose_salt(formula)
    if decomp and decomp['cation']['formula'] == 'H+':
        return decomp['cation_count']
    if formula.startswith('H'):
        m = re.match(r'^H(\d*)', formula)
        if m:
            return int(m.group(1)) if m.group(1) else 1
    return 1


def _base_oh_count(formula: str) -> int:
    decomp = _decompose_salt(formula)
    if decomp and decomp['anion']['formula'] == 'OH-':
        return decomp['anion_count']
    return formula.count('OH') or 1


def _solve_weak_equilibrium(k: float, c: float) -> float:
    # x^2 + k x - k c = 0 for HA ⇌ H+ + A-
    if k <= 0 or c <= 0:
        return 0.0
    disc = k * k + 4.0 * k * c
    return (-k + math.sqrt(disc)) / 2.0


def tool_ph(args: Dict[str, Any]) -> Dict[str, Any]:
    ph_given = _number(args, 'ph')
    if ph_given is not None and _arg(args, 'concentration_m', 'concentration', 'molarity', 'c', 'substance', 'formula') is None:
        h = 10.0 ** (-ph_given)
        oh = 1e-14 / h
        res = {
            'ok': True, 'tool': 'ph', 'mode': 'from_ph', 'ph': round(ph_given, 4),
            'ph_display': f'{ph_given:.2f}', 'poh': round(14.0 - ph_given, 4),
            'hydrogen_ion_concentration': h, 'hydroxide_ion_concentration': oh,
            'summary': f'pH {ph_given:.2f}: [H⁺] = {h:.3e} M, [OH⁻] = {oh:.3e} M',
        }
        return res
    substance_raw = _arg(args, 'substance', 'formula', 'solute', 'acid', 'base', 'name', 'species')
    substance = _normalize_substance(str(substance_raw)) if substance_raw else ''
    concentration = _number(args, 'concentration_m', 'concentration', 'molarity', 'c', 'initial_concentration_m')
    ka = _number(args, 'ka', 'Ka')
    kb = _number(args, 'kb', 'Kb')
    pka = _number(args, 'pka', 'pKa')
    pkb = _number(args, 'pkb', 'pKb')
    if pka is not None:
        ka = 10.0 ** (-pka)
    if pkb is not None:
        kb = 10.0 ** (-pkb)
    acid_conc = _number(args, 'acid_concentration_m', 'acid_concentration', 'ha_concentration', 'ha')
    base_conc = _number(args, 'base_concentration_m', 'base_concentration', 'conjugate_base_concentration', 'a_minus')
    ratio = _number(args, 'ratio')
    is_buffer = ((acid_conc is not None and base_conc is not None) or ratio is not None
                 or (args.get('buffer') and acid_conc is not None))
    if concentration is None and substance and not is_buffer and not args.get('buffer'):
        _fail("Missing concentration (concentration_m, in mol/L)", 'invalid_arguments')
    if concentration is not None and concentration < 0:
        _fail('Concentration must be non-negative', 'invalid_arguments')
    # Buffer / Henderson–Hasselbalch
    if is_buffer:
        if ratio is None:
            if acid_conc is None or base_conc is None or acid_conc <= 0 or base_conc <= 0:
                _fail('Buffer calculations need positive acid and conjugate-base concentrations', 'invalid_arguments')
            ratio = base_conc / acid_conc
        if ratio <= 0:
            _fail('Buffer ratio must be positive', 'invalid_arguments')
        if ka is None and substance:
            ka = _ACID_KA.get(substance)
            if ka is None and substance in _STRONG_ACIDS:
                _fail(f'{substance} is a strong acid; use its concentration directly rather than a buffer expression', 'invalid_arguments')
        if ka is None and kb is not None:
            ka = 1e-14 / kb
        if ka is None and substance:
            kb_val = _BASE_KB.get(substance)
            if kb_val is not None:
                ka = 1e-14 / kb_val
        if ka is None:
            _fail("Missing acid dissociation constant (ka or pka) for the buffer", 'missing_data')
        ph = -math.log10(ka) + math.log10(ratio)
        h = 10.0 ** (-ph)
        oh = 1e-14 / h
        return {
            'ok': True, 'tool': 'ph', 'mode': 'buffer', 'substance': substance or None,
            'ka': ka, 'pka': round(-math.log10(ka), 4), 'ratio': round(ratio, 6),
            'ph': round(ph, 4), 'ph_display': f'{ph:.2f}', 'poh': round(14.0 - ph, 4),
            'hydrogen_ion_concentration': h, 'hydroxide_ion_concentration': oh,
            'formula_used': 'pH = pKa + log10([A⁻]/[HA])',
            'steps': [
                {'rule': 'Henderson–Hasselbalch', 'detail': f'pH = pKa + log10([A⁻]/[HA]) = {(-math.log10(ka)):.4f} + log10({ratio:.4g})', 'latex': ''},
                {'rule': 'Result', 'detail': f'pH = {ph:.2f}', 'latex': ''},
            ],
            'summary': f'Buffer pH = {ph:.2f}',
        }
    kind = str(_arg(args, 'type', 'kind', 'mode', default='') or '').strip().lower()
    if not substance and not (ka or kb) and not kind:
        _fail("Missing 'substance' or acid/base dissociation constant", 'invalid_arguments')
    # Determine strong/weak acid/base.
    is_strong_acid = substance in _STRONG_ACIDS or kind in ('strong_acid', 'strong acid')
    is_strong_base = substance in _STRONG_BASES or kind in ('strong_base', 'strong base')
    if not (is_strong_acid or is_strong_base) and not ka and not kb:
        if substance in _ACID_KA or substance in _WEAK_ACIDS:
            ka = _ACID_KA.get(substance)
            if ka is None:
                _fail(f"No Ka value is bundled for {substance}; supply 'ka' (or 'pka')", 'missing_data')
        elif substance in _BASE_KB or substance in _WEAK_BASES:
            kb = _BASE_KB.get(substance)
            if kb is None:
                _fail(f"No Kb value is bundled for {substance}; supply 'kb' (or 'pkb')", 'missing_data')
        elif substance in ('NH4OH',):
            kb = 1.8e-5
        elif kind in ('weak_acid', 'weak acid'):
            _fail("Missing acid dissociation constant (ka or pka)", 'missing_data')
        elif kind in ('weak_base', 'weak base'):
            _fail("Missing base dissociation constant (kb or pkb)", 'missing_data')
        else:
            _fail(f"Unrecognised acid/base '{substance}'. Supply ka/kb or type='strong_acid'/'strong_base'.", 'missing_data')
    warnings: List[str] = []
    if is_strong_acid:
        n_h = _acid_proton_count(substance) if substance else 1
        if substance == 'H2SO4':
            ka2 = 1.2e-2
            c = float(concentration)
            x = (-(c + ka2) + math.sqrt((c + ka2) ** 2 + 4 * ka2 * c)) / 2.0
            h = c + x
            warnings.append('Sulfuric acid: first proton complete; second proton treated with Ka2 = 1.2×10⁻².')
            method = 'strong acid (two steps)'
        else:
            h = float(concentration) * n_h
            method = 'strong acid'
        if h <= 0:
            _fail('Concentration must be positive', 'invalid_arguments')
        ph = -math.log10(h)
        oh = 1e-14 / h
        return {
            'ok': True, 'tool': 'ph', 'mode': 'strong_acid', 'substance': substance or None,
            'concentration_m': float(concentration), 'protons': n_h,
            'ph': round(ph, 4), 'ph_display': f'{ph:.2f}', 'poh': round(14.0 - ph, 4),
            'hydrogen_ion_concentration': h, 'hydroxide_ion_concentration': oh,
            'method': method, 'approximation': False, 'warnings': warnings,
            'formula_used': '[H⁺] = n·C; pH = −log10[H⁺]',
            'steps': [
                {'rule': 'Dissociate completely', 'detail': f'[H⁺] = {n_h} × {concentration:g} M = {h:.6g} M', 'latex': ''},
                {'rule': 'Take the negative logarithm', 'detail': f'pH = −log10({h:.6g}) = {ph:.2f}', 'latex': ''},
            ],
            'summary': f'pH of {concentration:g} M {substance or "strong acid"} = {ph:.2f}',
        }
    if is_strong_base:
        n_oh = _base_oh_count(substance) if substance else 1
        oh = float(concentration) * n_oh
        if oh <= 0:
            _fail('Concentration must be positive', 'invalid_arguments')
        pOH = -math.log10(oh)
        ph = 14.0 - pOH
        h = 10.0 ** (-ph)
        return {
            'ok': True, 'tool': 'ph', 'mode': 'strong_base', 'substance': substance or None,
            'concentration_m': float(concentration), 'hydroxide_count': n_oh,
            'ph': round(ph, 4), 'ph_display': f'{ph:.2f}', 'poh': round(pOH, 4),
            'hydrogen_ion_concentration': h, 'hydroxide_ion_concentration': oh,
            'method': 'strong base', 'approximation': False, 'warnings': warnings,
            'formula_used': '[OH⁻] = n·C; pOH = −log10[OH⁻]; pH = 14 − pOH',
            'steps': [
                {'rule': 'Dissociate completely', 'detail': f'[OH⁻] = {n_oh} × {concentration:g} M = {oh:.6g} M', 'latex': ''},
                {'rule': 'Compute pOH and pH', 'detail': f'pOH = {pOH:.2f}; pH = 14 − pOH = {ph:.2f}', 'latex': ''},
            ],
            'summary': f'pH of {concentration:g} M {substance or "strong base"} = {ph:.2f}',
        }
    if ka is not None:
        if ka <= 0:
            _fail('Ka must be positive', 'invalid_arguments')
        c = float(concentration)
        x = _solve_weak_equilibrium(float(ka), c)
        h = x
        ph = -math.log10(h) if h > 0 else 7.0
        oh = 1e-14 / h if h > 0 else 0.0
        approx_h = math.sqrt(float(ka) * c)
        approx_ph = -math.log10(approx_h) if approx_h > 0 else 7.0
        approx_valid = (x / c) <= 0.05 if c > 0 else False
        if not approx_valid:
            warnings.append('The √(Ka·C) approximation is not valid (dissociation exceeds 5%); the exact quadratic result is reported.')
        return {
            'ok': True, 'tool': 'ph', 'mode': 'weak_acid', 'substance': substance or None,
            'concentration_m': c, 'ka': float(ka), 'pka': round(-math.log10(float(ka)), 4),
            'ph': round(ph, 4), 'ph_display': f'{ph:.2f}', 'poh': round(14.0 - ph, 4),
            'hydrogen_ion_concentration': h, 'hydroxide_ion_concentration': oh,
            'percent_dissociation': round(x / c * 100.0, 4) if c > 0 else 0.0,
            'method': 'weak acid (exact quadratic)', 'approximation': False,
            'approximation_ph': round(approx_ph, 2), 'approximation_valid': approx_valid,
            'warnings': warnings,
            'formula_used': 'Ka = x²/(C − x); x = (−Ka + √(Ka² + 4KaC))/2',
            'steps': [
                {'rule': 'Write the equilibrium', 'detail': 'HA ⇌ H⁺ + A⁻; Ka = x²/(C − x)', 'latex': ''},
                {'rule': 'Solve the quadratic', 'detail': f'x = {x:.6g} M (C = {c:g} M, Ka = {float(ka):.4g})', 'latex': ''},
                {'rule': 'Compute pH', 'detail': f'pH = −log10({x:.6g}) = {ph:.2f}', 'latex': ''},
            ],
            'summary': f'pH of {c:g} M {substance or "weak acid"} = {ph:.2f} (exact quadratic)',
        }
    if kb is not None:
        if kb <= 0:
            _fail('Kb must be positive', 'invalid_arguments')
        c = float(concentration)
        x = _solve_weak_equilibrium(float(kb), c)
        oh = x
        pOH = -math.log10(oh) if oh > 0 else 7.0
        ph = 14.0 - pOH
        h = 10.0 ** (-ph)
        approx_oh = math.sqrt(float(kb) * c)
        approx_ph = 14.0 + math.log10(approx_oh) if approx_oh > 0 else 7.0
        approx_valid = (x / c) <= 0.05 if c > 0 else False
        if not approx_valid:
            warnings.append('The √(Kb·C) approximation is not valid (dissociation exceeds 5%); the exact quadratic result is reported.')
        return {
            'ok': True, 'tool': 'ph', 'mode': 'weak_base', 'substance': substance or None,
            'concentration_m': c, 'kb': float(kb), 'pkb': round(-math.log10(float(kb)), 4),
            'ph': round(ph, 4), 'ph_display': f'{ph:.2f}', 'poh': round(pOH, 4),
            'hydrogen_ion_concentration': h, 'hydroxide_ion_concentration': oh,
            'percent_dissociation': round(x / c * 100.0, 4) if c > 0 else 0.0,
            'method': 'weak base (exact quadratic)', 'approximation': False,
            'approximation_ph': round(approx_ph, 2), 'approximation_valid': approx_valid,
            'warnings': warnings,
            'formula_used': 'Kb = x²/(C − x); x = (−Kb + √(Kb² + 4KbC))/2; pH = 14 + log10[OH⁻]',
            'steps': [
                {'rule': 'Write the equilibrium', 'detail': 'B + H₂O ⇌ BH⁺ + OH⁻; Kb = x²/(C − x)', 'latex': ''},
                {'rule': 'Solve the quadratic', 'detail': f'[OH⁻] = {x:.6g} M', 'latex': ''},
                {'rule': 'Compute pH', 'detail': f'pOH = {pOH:.2f}; pH = 14 − pOH = {ph:.2f}', 'latex': ''},
            ],
            'summary': f'pH of {c:g} M {substance or "weak base"} = {ph:.2f} (exact quadratic)',
        }
    _fail("Could not determine acid/base parameters; supply substance, ka/kb or type", 'missing_data')


# ---------------------------------------------------------------------------
# Gas laws
# ---------------------------------------------------------------------------

_PRESSURE_UNITS = {
    'atm': 1.0, 'atmosphere': 1.0, 'atmospheres': 1.0,
    'pa': 1.0 / 101325.0, 'kpa': 1000.0 / 101325.0, 'mpa': 1e6 / 101325.0,
    'mmhg': 1.0 / 760.0, 'torr': 1.0 / 760.0, 'bar': 100000.0 / 101325.0,
    'psi': 1.0 / 14.6959487755,
}
_VOLUME_UNITS = {'l': 1.0, 'liter': 1.0, 'litre': 1.0, 'liters': 1.0, 'litres': 1.0,
                 'ml': 1e-3, 'milliliter': 1e-3, 'cm3': 1e-3, 'dm3': 1.0, 'm3': 1000.0}


def _read_quantity(args: Dict[str, Any], names: Sequence[str], default_unit: str,
                   suffix_units: Dict[str, str], unit_key: str) -> Optional[Tuple[float, str]]:
    # Explicit suffixed keys such as pressure_kpa / temperature_c / volume_ml.
    for name in names:
        for suffix, unit in suffix_units.items():
            key = f'{name}_{suffix}'
            if key in args and args[key] is not None:
                return float(_number(args, key, field=key)), unit
    for name in names:
        if name in args and args[name] is not None:
            unit = str(args.get(unit_key) or default_unit).strip().lower()
            return float(_number(args, name, field=name)), unit
    return None


def _temperature_k(args: Dict[str, Any], names: Sequence[str], unit_key: str = 'temperature_unit') -> Optional[Tuple[float, str]]:
    for name in names:
        for suffix, conv in (('c', 'C'), ('k', 'K'), ('f', 'F')):
            key = f'{name}_{suffix}'
            if key in args and args[key] is not None:
                val = float(_number(args, key, field=key))
                if conv == 'C':
                    return val + 273.15, 'K'
                if conv == 'F':
                    return (val - 32.0) * 5.0 / 9.0 + 273.15, 'K'
                return val, 'K'
    for name in names:
        if name in args and args[name] is not None:
            val = float(_number(args, name, field=name))
            unit = str(args.get(unit_key) or 'K').strip().upper()
            if unit in ('C', 'CELSIUS', '°C'):
                return val + 273.15, 'K'
            if unit in ('F', 'FAHRENHEIT', '°F'):
                return (val - 32.0) * 5.0 / 9.0 + 273.15, 'K'
            return val, 'K'
    return None


def _gas_law_combined(args: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    keys = ('p1', 'v1', 't1', 'p2', 'v2', 't2')
    present = [k for k in keys if any(f'{k}{s}' in args for s in ('', '_c', '_k', '_ml', '_l', '_kpa', '_pa', '_atm', '_mmhg', '_torr', '_bar'))]
    if len(present) < 3:
        return None
    def read_p(name):
        q = _read_quantity(args, [name], 'atm', {'atm': 'atm', 'kpa': 'kpa', 'pa': 'pa', 'mmhg': 'mmhg', 'torr': 'torr', 'bar': 'bar'}, f'{name}_unit')
        return (q[0] * _PRESSURE_UNITS.get(q[1], 1.0), q[1]) if q else None
    def read_v(name):
        q = _read_quantity(args, [name], 'L', {'ml': 'ml', 'l': 'l', 'cm3': 'cm3', 'm3': 'm3'}, f'{name}_unit')
        return (q[0] * _VOLUME_UNITS.get(q[1], 1.0), q[1]) if q else None
    vals = {
        'p1': read_p('p1'), 'v1': read_v('v1'), 't1': _temperature_k(args, ['t1']),
        'p2': read_p('p2'), 'v2': read_v('v2'), 't2': _temperature_k(args, ['t2']),
    }
    missing = [k for k in keys if vals[k] is None]
    if len(missing) != 1:
        if len(present) == 6 and not missing:
            _fail('All six combined-gas-law variables are given; omit the one to solve for', 'invalid_arguments')
        _fail(f'Combined gas law needs five of six variables (missing: {", ".join(missing)})', 'missing_variable')
    solve = missing[0]
    p1, v1, t1 = vals['p1'][0] if vals['p1'] else None, vals['v1'][0] if vals['v1'] else None, vals['t1'][0] if vals['t1'] else None
    p2, v2, t2 = vals['p2'][0] if vals['p2'] else None, vals['v2'][0] if vals['v2'] else None, vals['t2'][0] if vals['t2'] else None
    for name, t in (('T1', t1), ('T2', t2)):
        if t is not None and t <= 0:
            _fail(f'{name} must be above absolute zero', 'invalid_arguments')
    if solve == 'p2':
        value, unit = p1 * v1 * t2 / (t1 * v2), 'atm'
    elif solve == 'v2':
        value, unit = v1 * p1 * t2 / (t1 * p2), 'L'
    elif solve == 't2':
        value, unit = t1 * p2 * v2 / (p1 * v1), 'K'
    elif solve == 'p1':
        value, unit = p2 * v2 * t1 / (t2 * v1), 'atm'
    elif solve == 'v1':
        value, unit = v2 * p2 * t1 / (t2 * p1), 'L'
    else:  # t1
        value, unit = t2 * p1 * v1 / (p2 * v2), 'K'
    return {
        'ok': True, 'tool': 'gas_law', 'mode': 'combined', 'solved_for': solve.upper(),
        'value': round(value, 6), 'unit': unit, 'formatted': f'{_fmt_sig_keep(value, 3)} {unit}',
        'answer': f'{_fmt_sig_keep(value, 3)} {unit}',
        'variables': {'p1_atm': p1, 'v1_l': v1, 't1_k': t1, 'p2_atm': p2, 'v2_l': v2, 't2_k': t2},
        'formula_used': 'P₁V₁/T₁ = P₂V₂/T₂',
        'steps': [
            {'rule': 'Combined gas law', 'detail': 'P₁V₁/T₁ = P₂V₂/T₂', 'latex': r'\\frac{P_1V_1}{T_1}=\\frac{P_2V_2}{T_2}'},
            {'rule': f'Solve for {solve.upper()}', 'detail': f'{solve.upper()} = {_fmt_sig(value, 3)} {unit}', 'latex': ''},
        ],
        'summary': f'{solve.upper()} = {_fmt_sig_keep(value, 3)} {unit}',
    }


def tool_gas_law(args: Dict[str, Any]) -> Dict[str, Any]:
    mode = str(_arg(args, 'mode', 'type', 'kind', default='') or '').strip().lower()
    if mode in ('combined', 'combined_gas_law') or any(k in args for k in ('p1', 'v1', 't1', 'p2', 'v2', 't2')):
        combined = _gas_law_combined(args)
        if combined is not None:
            return combined
    # Partial pressures
    total_p = _read_quantity(args, ['total_pressure', 'ptotal', 'p_total'], 'atm',
                             {'atm': 'atm', 'kpa': 'kpa', 'pa': 'pa', 'mmhg': 'mmhg', 'torr': 'torr', 'bar': 'bar'}, 'pressure_unit')
    fractions = _arg(args, 'mole_fractions', 'fractions')
    moles_map = _arg(args, 'moles_map', 'gas_moles', 'components')
    if total_p is not None and (isinstance(fractions, dict) or isinstance(moles_map, dict)):
        p_atm = total_p[0] * _PRESSURE_UNITS.get(total_p[1], 1.0)
        if isinstance(fractions, dict):
            fr = {str(k): float(v) for k, v in fractions.items()}
        else:
            vals = {str(k): float(v) for k, v in moles_map.items()}
            tot = sum(vals.values())
            if tot <= 0:
                _fail('Mole amounts must sum to a positive value', 'invalid_arguments')
            fr = {k: v / tot for k, v in vals.items()}
        if abs(sum(fr.values()) - 1.0) > 0.02:
            _fail('Mole fractions must sum to 1', 'invalid_arguments')
        partial = {k: round(p_atm * v, 6) for k, v in fr.items()}
        return {
            'ok': True, 'tool': 'gas_law', 'mode': 'partial_pressures',
            'total_pressure_atm': round(p_atm, 6), 'mole_fractions': fr,
            'partial_pressures_atm': partial,
            'formatted': ', '.join(f'{k}: {_fmt_sig(v, 3)} atm' for k, v in partial.items()),
            'formula_used': 'P_i = x_i · P_total',
            'summary': 'Partial pressures: ' + ', '.join(f'{k} = {_fmt_sig(v, 3)} atm' for k, v in partial.items()),
        }
    # Density / molar mass mode
    density = _read_quantity(args, ['density', 'density_g_l'], 'g/L', {'g_l': 'g/L'}, 'density_unit')
    molar_mass = _number(args, 'molar_mass', 'molar_mass_g_per_mol', 'M')
    temp = _temperature_k(args, ['temperature', 'temp', 't', 'T'])
    press = _read_quantity(args, ['pressure', 'p', 'P'], 'atm',
                           {'atm': 'atm', 'kpa': 'kpa', 'pa': 'pa', 'mmhg': 'mmhg', 'torr': 'torr', 'bar': 'bar'}, 'pressure_unit')
    if mode in ('density', 'molar_mass') or (density is not None and temp is not None and press is not None):
        if temp is None or press is None:
            _fail('Density/molar-mass calculations need temperature and pressure', 'missing_variable')
        t_k = temp[0]
        if t_k <= 0:
            _fail('Temperature must be above absolute zero', 'invalid_arguments')
        p_atm = press[0] * _PRESSURE_UNITS.get(press[1], 1.0)
        if density is not None and mode != 'density':
            d = density[0]
            if d <= 0:
                _fail('Density must be positive', 'invalid_arguments')
            M = d * R_L_ATM * t_k / p_atm
            return {
                'ok': True, 'tool': 'gas_law', 'mode': 'molar_mass_from_density',
                'molar_mass': round(M, 6), 'molar_mass_g_per_mol': round(M, 6),
                'formatted': f'{_fmt_sig(M, 3)} g/mol', 'answer': f'{_fmt_sig(M, 3)} g/mol',
                'temperature_k': t_k, 'pressure_atm': p_atm, 'density_g_l': density[0],
                'formula_used': 'M = dRT/P',
                'steps': [{'rule': 'Ideal gas law in terms of density', 'detail': 'M = dRT/P', 'latex': r'M=\\frac{dRT}{P}'},
                          {'rule': 'Substitute', 'detail': f'M = ({density[0]:g} × 0.082057 × {t_k:g}) / {p_atm:g} = {M:.4g} g/mol', 'latex': ''}],
                'summary': f'Molar mass = {_fmt_sig(M, 3)} g/mol',
            }
        if molar_mass is not None:
            if molar_mass <= 0:
                _fail('Molar mass must be positive', 'invalid_arguments')
            d = p_atm * molar_mass / (R_L_ATM * t_k)
            return {
                'ok': True, 'tool': 'gas_law', 'mode': 'density_from_molar_mass',
                'density_g_l': round(d, 6), 'formatted': f'{_fmt_sig(d, 3)} g/L',
                'molar_mass': molar_mass, 'temperature_k': t_k, 'pressure_atm': p_atm,
                'formula_used': 'd = PM/RT',
                'summary': f'Gas density = {_fmt_sig(d, 3)} g/L',
            }
    # Ideal gas law PV = nRT
    press = _read_quantity(args, ['pressure', 'p', 'P'], 'atm',
                           {'atm': 'atm', 'kpa': 'kpa', 'pa': 'pa', 'mpa': 'mpa', 'mmhg': 'mmhg', 'torr': 'torr', 'bar': 'bar', 'psi': 'psi'}, 'pressure_unit')
    vol = _read_quantity(args, ['volume', 'v', 'V'], 'L',
                         {'l': 'l', 'ml': 'ml', 'cm3': 'cm3', 'm3': 'm3'}, 'volume_unit')
    moles = _number(args, 'moles', 'n', 'amount', 'amount_mol')
    if moles is None:
        mass = _number(args, 'mass_g', 'mass', 'grams')
        mm = _number(args, 'molar_mass', 'molar_mass_g_per_mol', 'M')
        if mass is not None and mm is not None and mm > 0:
            moles = mass / mm
    temp = _temperature_k(args, ['temperature', 'temp', 't', 'T'])
    solve_for = str(_arg(args, 'solve_for', 'unknown', 'variable', 'find', default='') or '').strip().upper()
    known = {'P': press, 'V': vol, 'N': moles, 'T': temp}
    if solve_for in ('N', 'MOL', 'MOLES'):
        solve_for = 'N'
    missing = [k for k in ('P', 'V', 'N', 'T') if known[k] is None]
    if solve_for and solve_for not in known:
        _fail("solve_for must be one of 'P', 'V', 'n' or 'T'", 'invalid_arguments')
    if not solve_for:
        if len(missing) != 1:
            _fail(f"Ideal gas law needs three of P, V, n, T (missing: {', '.join(missing) or 'none'})", 'missing_variable')
        solve_for = missing[0]
    elif known[solve_for] is not None:
        _fail(f"'{solve_for}' is already provided; omit it to solve for it", 'invalid_arguments')
    p_atm = press[0] * _PRESSURE_UNITS.get(press[1], 1.0) if press else None
    v_l = vol[0] * _VOLUME_UNITS.get(vol[1], 1.0) if vol else None
    t_k = temp[0] if temp else None
    if t_k is not None and t_k <= 0:
        _fail('Temperature must be above absolute zero', 'invalid_arguments')
    if solve_for == 'V':
        if p_atm <= 0 or moles is None or t_k is None:
            _fail('Volume needs positive pressure, moles and temperature', 'invalid_arguments')
        value, unit = moles * R_L_ATM * t_k / p_atm, 'L'
    elif solve_for == 'P':
        if v_l <= 0 or moles is None or t_k is None:
            _fail('Pressure needs positive volume, moles and temperature', 'invalid_arguments')
        value, unit = moles * R_L_ATM * t_k / v_l, 'atm'
    elif solve_for == 'N':
        if p_atm is None or v_l is None or t_k is None or p_atm <= 0 or v_l <= 0:
            _fail('Moles needs pressure, volume and temperature', 'invalid_arguments')
        value, unit = p_atm * v_l / (R_L_ATM * t_k), 'mol'
    else:
        if p_atm is None or v_l is None or moles is None or p_atm <= 0 or v_l <= 0 or moles <= 0:
            _fail('Temperature needs pressure, volume and moles', 'invalid_arguments')
        value, unit = p_atm * v_l / (moles * R_L_ATM), 'K'
    formatted = f'{_fmt_sig_keep(value, 3)} {unit}'
    result: Dict[str, Any] = {
        'ok': True, 'tool': 'gas_law', 'mode': 'ideal', 'solved_for': solve_for,
        'value': round(value, 6), 'unit': unit, 'formatted': formatted, 'answer': formatted,
        'pressure_atm': round(p_atm, 6) if p_atm is not None else None,
        'volume_l': round(v_l, 6) if v_l is not None else None,
        'moles': round(moles, 8) if moles is not None else None,
        'temperature_k': round(t_k, 4) if t_k is not None else None,
        'temperature_c': round(t_k - 273.15, 4) if t_k is not None else None,
        'gas_constant': {'R': R_L_ATM, 'unit': 'L·atm/(mol·K)'},
        'formula_used': 'PV = nRT',
        'steps': [
            {'rule': 'Ideal gas law', 'detail': 'PV = nRT', 'latex': 'PV = nRT'},
            {'rule': f'Solve for {solve_for}', 'detail': f'{formatted}', 'latex': ''},
        ],
        'summary': f'{solve_for} = {formatted}',
    }
    if solve_for == 'V':
        result['volume_l'] = round(value, 6)
    if solve_for == 'P':
        result['pressure_atm'] = round(value, 6)
    if solve_for == 'N':
        result['moles'] = round(value, 8)
    if solve_for == 'T':
        result['temperature_k'] = round(value, 4)
        result['temperature_c'] = round(value - 273.15, 4)
    return result


# ---------------------------------------------------------------------------
# Oxidation states
# ---------------------------------------------------------------------------

_GROUP1 = {'Li', 'Na', 'K', 'Rb', 'Cs', 'Fr'}
_GROUP2 = {'Be', 'Mg', 'Ca', 'Sr', 'Ba', 'Ra'}


def _ox_number(frac: Fraction) -> Any:
    if frac.denominator == 1:
        return int(frac)
    return round(float(frac), 4)


def _ox_display(frac: Fraction) -> str:
    if frac == 0:
        return '0'
    if frac.denominator == 1:
        return f'{int(frac):+d}'
    return f'{frac.numerator}/{frac.denominator}'


def assign_oxidation_states(formula: str) -> Dict[str, Any]:
    parsed = parse_chemical_formula(formula)
    elements = dict(parsed['elements'])
    charge = parsed['charge']
    states: Dict[str, Fraction] = {}
    notes: List[str] = []
    unresolved: List[str] = []
    # Free element
    if len(elements) == 1 and charge == 0:
        sym = next(iter(elements))
        states[sym] = Fraction(0)
        return {'formula': parsed['formula'], 'elements': elements, 'charge': charge,
                'states': states, 'notes': ['Uncombined element: oxidation state 0.'], 'unresolved': [],
                'sum_check': True}
    # Fluorine
    if 'F' in elements and not (len(elements) == 1):
        states['F'] = Fraction(-1)
    # Oxygen
    if 'O' in elements:
        others = set(elements) - {'O'}
        is_peroxide = False
        if elements['O'] == 2 and (others <= {'H', 'Li', 'Na', 'K', 'Rb', 'Cs', 'Mg', 'Ca', 'Sr', 'Ba', 'Zn', 'Ag', 'Cu'} or not others):
            # H2O2, Na2O2, BaO2, etc.
            is_peroxide = True
        if elements.get('F') == 2 and elements.get('O') == 1:
            states['O'] = Fraction(2)
            notes.append('In OF₂, oxygen is +2 because fluorine is more electronegative.')
        elif is_peroxide and elements['O'] == 2 and len(elements) >= 1 and (others != set() or charge == -2):
            states['O'] = Fraction(-1)
            notes.append('Peroxide: oxygen has oxidation state −1.')
        elif is_peroxide and elements.get('O') == 2 and len(elements) >= 2:
            states['O'] = Fraction(-1)
            notes.append('Peroxide: oxygen has oxidation state −1.')
        else:
            states['O'] = Fraction(-2)
    # Hydrogen
    if 'H' in elements:
        metals_present = any(el in (_GROUP1 | _GROUP2 | {'Al'}) for el in elements)
        nonmetals_present = any(el not in (_GROUP1 | _GROUP2 | {'Al'}) for el in elements if el != 'H')
        if metals_present and not nonmetals_present:
            states['H'] = Fraction(-1)
            notes.append('Metal hydride: hydrogen has oxidation state −1.')
        else:
            states['H'] = Fraction(1)
    # Fixed main-group / common metals
    fixed = {'Li': 1, 'Na': 1, 'K': 1, 'Rb': 1, 'Cs': 1, 'Fr': 1,
             'Be': 2, 'Mg': 2, 'Ca': 2, 'Sr': 2, 'Ba': 2, 'Ra': 2,
             'Al': 3, 'Zn': 2, 'Ag': 1, 'Cd': 2, 'Ga': 3, 'In': 3, 'Sc': 3, 'Y': 3, 'La': 3}
    for el, val in fixed.items():
        if el in elements and el not in states:
            states[el] = Fraction(val)
    # Unknown elements
    unknown = [el for el in elements if el not in states]
    # Fill least electronegative unknowns first with a common state, leave the last to solve.
    def en(el: str) -> float:
        val = ELECTRONEGATIVITY.get(el)
        return float(val) if val is not None else 99.0
    unknown_sorted = sorted(unknown, key=lambda el: (en(el), el))
    while len(unknown_sorted) > 1:
        el = unknown_sorted.pop(0)
        common = _COMMON_OXIDATION_STATES.get(el)
        if common:
            # Choose the positive state matching the periodic group when possible.
            pos = [v for v in common if v > 0]
            chosen = pos[0] if pos else common[0]
            if el in ('Mn', 'Cr', 'Fe', 'Cu', 'Sn', 'Pb', 'N', 'S', 'Cl', 'Br', 'I'):
                # These are usually the last species; assigning here only happens
                # for compounds with two unknown elements, so pick the common
                # lower state and let the electronegativity ordering decide.
                chosen = pos[0] if pos else common[0]
            states[el] = Fraction(chosen)
            notes.append(f'{el} was assigned its most common oxidation state (+{chosen}) to resolve {formula}.')
    if len(unknown_sorted) == 1:
        el = unknown_sorted[0]
        known_total = sum(Fraction(n) * states.get(sym, Fraction(0)) for sym, n in elements.items() if sym != el)
        count = elements[el]
        states[el] = (Fraction(charge) - known_total) / Fraction(count)
    elif len(unknown_sorted) > 1:
        unresolved = unknown_sorted
    # Verify the sum equals the overall charge
    total = sum(Fraction(n) * states.get(sym, Fraction(0)) for sym, n in elements.items())
    ok = (total == Fraction(charge)) and not unresolved
    for sym, st in list(states.items()):
        if st.denominator != 1:
            notes.append(f'{sym} has a fractional average oxidation state ({st.numerator}/{st.denominator}); the substance is mixed-valence.')
    return {'formula': parsed['formula'], 'elements': elements, 'charge': charge,
            'states': states, 'notes': notes, 'unresolved': unresolved, 'sum_check': ok}


def tool_oxidation_states(args: Dict[str, Any]) -> Dict[str, Any]:
    equation_raw = _arg(args, 'equation', 'reaction')
    formula_raw = _arg(args, 'formula', 'species', 'compound', 'input', 'text', 'query')
    query_element = _arg(args, 'element', 'for_element', 'atom')
    if equation_raw or (isinstance(formula_raw, str) and re.search(r'(->|→|⇌|<=>|<->)', formula_raw)):
        parsed = _parse_reaction_input({'equation': equation_raw or formula_raw, **{k: v for k, v in args.items() if k not in ('equation', 'reaction', 'formula', 'input', 'text')}})
        reactants = parsed['reactants']
        if parsed['given_products']:
            products = parsed['given_products']
        else:
            # Try to complete the reaction with the product predictor.
            pred = tool_predict_products(args if equation_raw else {'equation': formula_raw})
            if not pred.get('predicted'):
                _fail('Cannot analyse oxidation states without products; write both sides of the equation', 'missing_products')
            products = [p['formula'] for p in pred['products']]
        r_states = []
        p_states = []
        for sp in reactants:
            info = assign_oxidation_states(sp)
            r_states.append({'formula': info['formula'], 'display': format_formula_unicode(sp),
                             'oxidation_states': {k: _ox_number(v) for k, v in info['states'].items()},
                             'display_states': {k: _ox_display(v) for k, v in info['states'].items()},
                             'notes': info['notes']})
        for sp in products:
            info = assign_oxidation_states(sp)
            p_states.append({'formula': info['formula'], 'display': format_formula_unicode(sp),
                             'oxidation_states': {k: _ox_number(v) for k, v in info['states'].items()},
                             'display_states': {k: _ox_display(v) for k, v in info['states'].items()},
                             'notes': info['notes']})
        # Compare element oxidation states between sides.
        r_by_el: Dict[str, List[Fraction]] = {}
        p_by_el: Dict[str, List[Fraction]] = {}
        for rec, sp in zip(r_states, reactants):
            info = assign_oxidation_states(sp)
            for el, st in info['states'].items():
                r_by_el.setdefault(el, []).append(st)
        for rec, sp in zip(p_states, products):
            info = assign_oxidation_states(sp)
            for el, st in info['states'].items():
                p_by_el.setdefault(el, []).append(st)
        changes = []
        oxidized: List[str] = []
        reduced: List[str] = []
        for el in sorted(set(r_by_el) & set(p_by_el)):
            r_vals = r_by_el[el]
            p_vals = p_by_el[el]
            r_min, r_max = min(r_vals), max(r_vals)
            p_min, p_max = min(p_vals), max(p_vals)
            if r_min != p_min or r_max != p_max:
                direction = 'oxidised' if (sum(p_vals) / len(p_vals)) > (sum(r_vals) / len(r_vals)) else 'reduced'
                changes.append({
                    'element': el,
                    'from': [_ox_number(v) for v in sorted(set(r_vals))],
                    'to': [_ox_number(v) for v in sorted(set(p_vals))],
                    'direction': direction,
                })
                if direction == 'oxidised':
                    oxidized.append(el)
                else:
                    reduced.append(el)
        return {
            'ok': True, 'tool': 'oxidation_states', 'mode': 'reaction',
            'reactants': r_states, 'products': p_states,
            'changes': changes, 'oxidized': oxidized, 'reduced': reduced,
            'is_redox': bool(changes),
            'summary': ('Redox reaction: ' + ', '.join(f'{el} oxidised' for el in oxidized) +
                        (', ' if oxidized and reduced else '') +
                        ', '.join(f'{el} reduced' for el in reduced))
                       if changes else 'No element changes oxidation state; not a redox reaction.',
            'steps': [{'rule': 'Assign oxidation states on both sides', 'detail': 'Apply electronegativity and charge rules to each species.', 'latex': ''},
                      {'rule': 'Identify changes', 'detail': 'An increase in oxidation state is oxidation; a decrease is reduction.', 'latex': ''}],
        }
    formula = _text(args, 'formula', 'species', 'compound', 'input', 'text', 'query', field='formula')
    info = assign_oxidation_states(formula)
    display = format_formula_unicode(formula)
    states_out = {k: _ox_number(v) for k, v in info['states'].items()}
    display_out = {k: _ox_display(v) for k, v in info['states'].items()}
    result: Dict[str, Any] = {
        'ok': True, 'tool': 'oxidation_states', 'mode': 'species',
        'formula': info['formula'], 'display_formula': display,
        'charge': info['charge'], 'elements': info['elements'],
        'oxidation_states': states_out,
        'oxidation_states_display': display_out,
        'notes': info['notes'], 'unresolved': info['unresolved'],
        'sum_check': info['sum_check'],
        'steps': [{'rule': 'Apply oxidation-state rules', 'detail': 'Assign F = −1, O = −2 (peroxides −1), H = +1 (hydrides −1), group 1/2/3 metals their usual states, then solve for the remaining element so the sum equals the ion charge.', 'latex': ''}],
        'summary': f"Oxidation states in {display}: " + ', '.join(f'{k} {v}' for k, v in display_out.items()),
    }
    if query_element:
        el = str(query_element).strip()
        if el not in states_out:
            _fail(f"Element '{el}' is not present in {formula}", 'invalid_arguments')
        result['element'] = el
        result['oxidation_state'] = states_out[el]
        result['oxidation_state_display'] = display_out[el]
        result['value'] = states_out[el]
        result['summary'] = f"Oxidation state of {el} in {display} is {display_out[el]}"
    return result


# ---------------------------------------------------------------------------
# Solutions: dilution, molarity, molality, mass percent, ppm
# ---------------------------------------------------------------------------

def _solution_volume_l(args: Dict[str, Any], names: Sequence[str], default_unit: str = 'mL') -> Optional[float]:
    for name in names:
        key_ml = f'{name}_ml'
        if key_ml in args and args[key_ml] is not None:
            return float(_number(args, key_ml, field=key_ml)) / 1000.0
        key_l = f'{name}_l'
        if key_l in args and args[key_l] is not None:
            return float(_number(args, key_l, field=key_l))
        if name in args and args[name] is not None:
            unit = str(args.get(f'{name}_unit') or args.get('volume_unit') or default_unit).strip().lower()
            val = float(_number(args, name, field=name))
            if unit in ('ml', 'milliliter', 'millilitre', 'cm3'):
                return val / 1000.0
            return val
    return None


def _solution_conc_m(args: Dict[str, Any], names: Sequence[str]) -> Optional[float]:
    for name in names:
        for suffix in ('_m', ''):
            key = f'{name}{suffix}'
            if key in args and args[key] is not None:
                return float(_number(args, key, field=key))
    return None


def tool_solution(args: Dict[str, Any]) -> Dict[str, Any]:
    mode = str(_arg(args, 'mode', 'type', 'kind', default='') or '').strip().lower()
    c1 = _solution_conc_m(args, ['c1', 'initial_concentration', 'stock_concentration', 'c_initial'])
    c2 = _solution_conc_m(args, ['c2', 'final_concentration', 'diluted_concentration', 'c_final'])
    v1 = _solution_volume_l(args, ['v1', 'initial_volume', 'stock_volume', 'v_initial'])
    v2 = _solution_volume_l(args, ['v2', 'final_volume', 'diluted_volume', 'v_final'])
    if mode in ('dilution', 'dilute') or any(x is not None for x in (c1, c2, v1, v2)):
        supplied = sum(x is not None for x in (c1, c2, v1, v2))
        if supplied == 4:
            lhs, rhs = c1 * v1, c2 * v2
            consistent = abs(lhs - rhs) <= 1e-9 * max(1.0, abs(lhs), abs(rhs))
            if not consistent:
                _fail(f'C₁V₁ ({lhs:g}) does not equal C₂V₂ ({rhs:g}); the four values are inconsistent', 'inconsistent_values')
            return {
                'ok': True, 'tool': 'solution', 'mode': 'dilution', 'solved_for': 'check',
                'consistent': True, 'c1_m': round(c1, 8), 'v1_ml': round(v1 * 1000.0, 6),
                'c2_m': round(c2, 8), 'v2_ml': round(v2 * 1000.0, 6),
                'v2_l': round(v2, 8), 'value': round(v2 * 1000.0, 6), 'unit': 'mL',
                'formatted': f'{_fmt_sig_keep(v2 * 1000.0, 3)} mL', 'answer': f'{_fmt_sig_keep(v2 * 1000.0, 3)} mL',
                'formula_used': 'C₁V₁ = C₂V₂',
                'summary': f'Dilution check: C₁V₁ = C₂V₂ = {lhs:g}',
            }
        if supplied != 3:
            _fail('Dilution needs three of c1, v1, c2, v2 (C₁V₁ = C₂V₂)', 'missing_variable')
        if c1 is None:
            if c2 <= 0 or v1 <= 0:
                _fail('Concentrations and volumes must be positive', 'invalid_arguments')
            c1 = c2 * v2 / v1
            solved = 'c1'
        elif c2 is None:
            if v2 <= 0:
                _fail('Volume must be positive', 'invalid_arguments')
            c2 = c1 * v1 / v2
            solved = 'c2'
        elif v1 is None:
            if c1 <= 0:
                _fail('Concentration must be positive', 'invalid_arguments')
            v1 = c2 * v2 / c1
            solved = 'v1'
        else:
            if c2 <= 0:
                _fail('Concentration must be positive', 'invalid_arguments')
            v2 = c1 * v1 / c2
            solved = 'v2'
        values = {'c1': c1, 'v1': v1, 'c2': c2, 'v2': v2}
        value = values[solved]
        unit = 'M' if solved in ('c1', 'c2') else 'mL'
        display_value = value * 1000.0 if solved.startswith('v') else value
        fmt = f'{_fmt_sig(display_value, 3)} {unit}'
        return {
            'ok': True, 'tool': 'solution', 'mode': 'dilution', 'solved_for': solved,
            'c1_m': round(c1, 8), 'v1_ml': round(v1 * 1000.0, 6),
            'c2_m': round(c2, 8), 'v2_ml': round(v2 * 1000.0, 6),
            'v2_l': round(v2, 8), 'value': round(display_value, 6), 'unit': unit,
            'formatted': fmt, 'answer': fmt,
            'formula_used': 'C₁V₁ = C₂V₂',
            'steps': [
                {'rule': 'Dilution equation', 'detail': 'C₁V₁ = C₂V₂', 'latex': 'C_1V_1 = C_2V_2'},
                {'rule': f'Solve for {solved}', 'detail': f'{solved} = {fmt}', 'latex': ''},
            ],
            'summary': f'Dilution: {fmt}',
        }
    # Molarity: mass/moles + volume -> concentration; solve whichever is missing
    mass = _number(args, 'mass_g', 'mass', 'solute_mass_g', 'grams')
    mm = _number(args, 'molar_mass', 'molar_mass_g_per_mol', 'M')
    moles = _number(args, 'moles', 'n', 'moles_solute', 'amount_mol')
    if moles is None and mass is not None and mm is not None:
        if mm <= 0:
            _fail('Molar mass must be positive', 'invalid_arguments')
        moles = mass / mm
    volume = _solution_volume_l(args, ['volume', 'v', 'solution_volume'], 'mL')
    concentration = _solution_conc_m(args, ['concentration', 'molarity', 'c'])
    if mode in ('molarity', 'concentration') or (moles is not None and volume is not None) or (concentration is not None and volume is not None):
        if concentration is not None and volume is not None and moles is None:
            moles = concentration * volume
            solved = 'moles'
            out_val, unit = moles, 'mol'
        elif moles is not None and volume is not None and concentration is None:
            if volume <= 0:
                _fail('Volume must be positive', 'invalid_arguments')
            concentration = moles / volume
            solved = 'concentration'
            out_val, unit = concentration, 'M'
        elif moles is not None and concentration is not None and volume is None:
            if concentration <= 0:
                _fail('Concentration must be positive', 'invalid_arguments')
            volume = moles / concentration
            solved = 'volume'
            out_val, unit = volume * 1000.0, 'mL'
        elif mass is not None and mm is not None and volume is not None:
            if volume <= 0:
                _fail('Volume must be positive', 'invalid_arguments')
            moles = mass / mm
            concentration = moles / volume
            solved = 'concentration'
            out_val, unit = concentration, 'M'
        else:
            _fail('Molarity needs two of: mass (with molar mass), moles, volume, concentration', 'missing_variable')
        return {
            'ok': True, 'tool': 'solution', 'mode': 'molarity', 'solved_for': solved,
            'moles': round(moles, 8), 'volume_l': round(volume, 8) if volume is not None else None,
            'volume_ml': round(volume * 1000.0, 6) if volume is not None else None,
            'concentration_m': round(concentration, 8) if concentration is not None else None,
            'value': round(out_val, 8), 'unit': unit,
            'formatted': f'{_fmt_sig(out_val, 3)} {unit}', 'answer': f'{_fmt_sig(out_val, 3)} {unit}',
            'formula_used': 'c = n / V',
            'steps': [
                {'rule': 'Molarity definition', 'detail': 'c = n / V (V in litres)', 'latex': 'c = \\frac{n}{V}'},
                {'rule': f'Solve for {solved}', 'detail': f'{solved} = {_fmt_sig(out_val, 3)} {unit}', 'latex': ''},
            ],
            'summary': f'Molarity calculation: {solved} = {_fmt_sig(out_val, 3)} {unit}',
        }
    # Molality
    solvent_mass_kg = _number(args, 'solvent_mass_kg')
    solvent_mass_g = _number(args, 'solvent_mass_g', 'solvent_mass')
    if solvent_mass_kg is None and solvent_mass_g is not None:
        solvent_mass_kg = solvent_mass_g / 1000.0
    if mode in ('molality',) or (mode == '' and moles is not None and solvent_mass_kg is not None):
        if moles is None or solvent_mass_kg is None or solvent_mass_kg <= 0:
            _fail('Molality needs moles of solute and positive solvent mass', 'missing_variable')
        molality = moles / solvent_mass_kg
        return {
            'ok': True, 'tool': 'solution', 'mode': 'molality',
            'molality': round(molality, 8), 'moles_solute': round(moles, 8),
            'solvent_mass_kg': round(solvent_mass_kg, 8),
            'formatted': f'{_fmt_sig(molality, 3)} mol/kg', 'answer': f'{_fmt_sig(molality, 3)} mol/kg',
            'formula_used': 'm = n_solute / kg_solvent',
            'summary': f'Molality = {_fmt_sig(molality, 3)} mol/kg',
        }
    # Mass percent and ppm
    solute_mass = _number(args, 'solute_mass_g', 'solute_mass', 'mass_solute_g')
    solution_mass = _number(args, 'solution_mass_g', 'solution_mass')
    if solution_mass is None and solute_mass is not None:
        solvent_mass_g2 = _number(args, 'solvent_mass_g', 'solvent_mass')
        if solvent_mass_g2 is not None:
            solution_mass = solute_mass + solvent_mass_g2
    if mode in ('mass_percent', 'percent', 'ppm') or (solute_mass is not None and solution_mass is not None and volume is None):
        if solute_mass is None or solution_mass is None or solution_mass <= 0:
            _fail('Mass percent/ppm needs solute mass and solution mass', 'missing_variable')
        percent = solute_mass / solution_mass * 100.0
        ppm = solute_mass / solution_mass * 1e6
        return {
            'ok': True, 'tool': 'solution', 'mode': 'mass_percent',
            'mass_percent': round(percent, 6), 'ppm': round(ppm, 4),
            'solute_mass_g': solute_mass, 'solution_mass_g': solution_mass,
            'formatted': f'{_fmt_sig(percent, 3)}% ({_fmt_sig(ppm, 3)} ppm)',
            'answer': f'{_fmt_sig(percent, 3)}%',
            'formula_used': 'mass % = (m_solute / m_solution) × 100%; ppm = (m_solute / m_solution) × 10⁶',
            'summary': f'Mass percent = {_fmt_sig(percent, 3)}% ({_fmt_sig(ppm, 3)} ppm)',
        }
    _fail("Unrecognised solution calculation; provide dilution (c1,v1,c2,v2), molarity, molality, mass percent or ppm inputs", 'invalid_arguments')


# ---------------------------------------------------------------------------
# Net ionic equations
# ---------------------------------------------------------------------------

def tool_net_ionic_equation(args: Dict[str, Any]) -> Dict[str, Any]:
    equation = _text(args, 'equation', 'reaction', 'input', 'text', field='equation')
    equation = normalize_formula_unicode(equation)
    if not re.search(r'(->|→|⇌|<=>|<->|=>)', equation):
        _fail("Missing reaction arrow; write the full equation e.g. 'AgNO3 + NaCl -> AgCl + NaNO3'", 'invalid_arguments')
    parsed = _parse_reaction_input({'equation': equation})
    reactants = [_clean_species(r) for r in parsed['reactants']]
    products = parsed['given_products']
    if not products:
        _fail('Both sides of the equation are required for a net ionic equation', 'invalid_arguments')
    try:
        bal = chem.balance_equation(f"{' + '.join(reactants)} -> {' + '.join(products)}")
    except Exception as exc:
        raise CalculatorError(f'Could not balance the equation: {exc}', 'balance_error')
    if not bal.get('verified'):
        raise CalculatorError('The equation did not pass the atom/charge balance check', 'balance_error')
    r_coeffs = list(zip(reactants, bal['coefficients'][:len(reactants)]))
    p_coeffs = list(zip(products, bal['coefficients'][len(reactants):]))
    ionic = build_net_ionic(r_coeffs, p_coeffs, arrow='→')
    balanced_unicode = bal['equation'].replace('->', '→').replace('<=>', '⇌')
    if ionic.get('no_net_reaction'):
        return {
            'ok': True, 'tool': 'net_ionic_equation', 'molecular': balanced_unicode,
            'complete_ionic': ionic['complete_ionic'], 'net_ionic': None,
            'net_ionic_ascii': None, 'net_ionic_latex': None,
            'net_ionic_names': [], 'net_ionic_records': [],
            'spectator_ions': ionic['spectator_ions'],
            'spectator_names': ionic.get('spectator_names') or [],
            'spectator_records': ionic.get('spectator_records') or [],
            'no_net_reaction': True,
            'latex': bal['latex'], 'verified': True,
            'summary': f'No net ionic reaction: all ions are spectators ({balanced_unicode})',
        }
    return {
        'ok': True, 'tool': 'net_ionic_equation', 'molecular': balanced_unicode,
        'balanced_equation': bal['equation'], 'latex': bal['latex'],
        'complete_ionic': ionic['complete_ionic'],
        'net_ionic': ionic['net_ionic'],
        'net_ionic_ascii': ionic['net_ionic_ascii'],
        'net_ionic_latex': ionic['net_ionic_latex'],
        'net_ionic_plain': ionic['net_ionic'],
        'net_ionic_names': ionic.get('net_ionic_names') or [],
        'net_ionic_records': ionic.get('net_ionic_records') or [],
        'spectator_ions': ionic['spectator_ions'],
        'spectator_names': ionic.get('spectator_names') or [],
        'spectator_records': ionic.get('spectator_records') or [],
        'no_net_reaction': False, 'verified': True,
        'steps': [
            {'rule': 'Balance the molecular equation', 'detail': balanced_unicode, 'latex': bal['latex']},
            {'rule': 'Dissociate soluble strong electrolytes', 'detail': ionic['complete_ionic'], 'latex': ''},
            {'rule': 'Cancel spectator ions', 'detail': ionic['net_ionic'], 'latex': ionic['net_ionic_latex']},
        ],
        'summary': f'Net ionic equation: {ionic["net_ionic"]}',
    }


# ---------------------------------------------------------------------------
# Electrochemistry
# ---------------------------------------------------------------------------

def _cell_species(half: str) -> List[str]:
    species: List[str] = []
    for token in re.split(r'\|', half):
        for part in re.split(r'\s*,\s*|\s{2,}|/', token.strip()):
            part = part.strip()
            if not part:
                continue
            phase = _species_phase(part)
            clean = _clean_species(part)
            if not clean or clean in ('Pt', 'C', 'graphite', 'e-', 'e^-'):
                continue
            species.append(clean)
    return species


def _match_potential(species: List[str]) -> Optional[Dict[str, Any]]:
    keys = set()
    for sp in species:
        try:
            keys.add(_formula_key(sp))
        except CalculatorError:
            pass
    best = None
    best_score = -1
    for entry in STANDARD_POTENTIALS:
        try:
            ox_key = _formula_key(entry['ox'])
            red_key = _formula_key(entry['red'])
        except CalculatorError:
            continue
        score = 0
        if ox_key in keys:
            score += 2
        if red_key in keys:
            score += 2
        if score == 0:
            # Fall back to matching the element symbol in the species list.
            els = set()
            for sp in species:
                try:
                    els |= set(parse_chemical_formula(sp)['elements'])
                except CalculatorError:
                    pass
            e_el = set(_ion_info(entry['ox'])['elements']) | set(_ion_info(entry['red'])['elements'])
            if e_el and e_el <= els:
                score = 1
        if score > best_score:
            best_score = score
            best = entry
    if best is None or best_score <= 0:
        return None
    return best


def _parse_cell_notation(cell: str) -> Tuple[List[str], List[str]]:
    s = normalize_formula_unicode(str(cell or '').strip())
    s = s.replace('‖', '||').replace('∥', '||').replace('¦¦', '||').replace('│', '|').replace('¦', '|')
    if '||' not in s:
        _fail("Cell notation must contain '||' between the anode and cathode halves, e.g. 'Zn | Zn2+ || Cu2+ | Cu'", 'invalid_arguments')
    left, right = s.split('||', 1)
    anode_species = _cell_species(left)
    cathode_species = _cell_species(right)
    if not anode_species or not cathode_species:
        _fail("Could not read species from the cell notation; use e.g. 'Zn | Zn2+ || Cu2+ | Cu'", 'invalid_arguments')
    return anode_species, cathode_species


def _nernst_q(anode_entry: Dict[str, Any], cathode_entry: Dict[str, Any], n: int,
              concentrations: Dict[str, float]) -> Tuple[float, Dict[str, Any]]:
    def lookup(formula: str) -> float:
        try:
            key = _formula_key(formula)
        except CalculatorError:
            return 1.0
        for name, conc in concentrations.items():
            try:
                if _formula_key(_clean_species(name)) == key:
                    return float(conc)
            except CalculatorError:
                continue
        return 1.0
    def is_activity_one(formula: str) -> bool:
        el = _is_element_formula(formula)
        if el and formula not in _KNOWN_GASES:
            return True  # solid metal / electrode
        if formula == 'H2O':
            return True
        return False
    # Anode oxidation: red -> ox + e, multiplied by n / e_a
    m_a = n // int(anode_entry['electrons'])
    m_c = n // int(cathode_entry['electrons'])
    q = 1.0
    details: Dict[str, Any] = {}
    for formula, coeff, side in ((anode_entry['ox'], m_a, 'product'),
                                 (anode_entry['red'], m_a, 'reactant'),
                                 (cathode_entry['ox'], m_c, 'reactant'),
                                 (cathode_entry['red'], m_c, 'product')):
        if is_activity_one(formula):
            continue
        c = lookup(formula)
        details[formula] = c
        if side == 'product':
            q *= c ** coeff
        else:
            if c == 0:
                _fail(f'Concentration of {formula} cannot be zero in the reaction quotient', 'invalid_arguments')
            q /= c ** coeff
    return q, details


def _parse_half_reaction_text(text: str) -> Optional[Dict[str, Any]]:
    """Parse a half-reaction written with a plain arrow into terms and electrons."""
    match = re.search(r'->|→', str(text or ''))
    if not match:
        return None

    def side_terms(side: str) -> List[Tuple[int, str]]:
        terms: List[Tuple[int, str]] = []
        for raw in re.split(r'\s+\+\s+', side.strip()):
            raw = raw.strip()
            if not raw:
                continue
            m = re.match(r'^(\d+)\s*(.+)$', raw)
            coef = int(m.group(1)) if m else 1
            formula = (m.group(2) if m else raw).strip()
            formula = re.sub(r'\s*\((?:s|l|g|aq|cr|am)\)\s*$', '', formula).strip()
            terms.append((coef, formula))
        return terms

    full = str(text)
    left = side_terms(full[:match.start()])
    right = side_terms(full[match.end():])

    def is_electron(formula: str) -> bool:
        return formula in ('e-', 'e^-', 'e⁻')

    n_e = sum(c for c, f in left if is_electron(f)) or sum(c for c, f in right if is_electron(f))
    if not n_e:
        return None
    return {'left': left, 'right': right, 'n': int(n_e)}


def _simple_half_reaction(entry: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Build a reduction half-reaction from a couple whose species balance directly."""
    try:
        ox = chem.parse_formula(normalize_formula_unicode(str(entry['ox'])))
        red = chem.parse_formula(normalize_formula_unicode(str(entry['red'])))
    except Exception:
        return None
    n = int(entry['electrons'])
    ox_elements = {k: int(v) for k, v in ox.get('elements', {}).items() if v}
    red_elements = {k: int(v) for k, v in red.get('elements', {}).items() if v}
    q_ox = int(ox.get('charge') or 0)
    q_red = int(red.get('charge') or 0)
    for total in range(2, 25):
        for a in range(1, total):
            b = total - a
            if a * q_ox - b * q_red != n:
                continue
            if all(a * ox_elements.get(el, 0) == b * red_elements.get(el, 0)
                   for el in set(ox_elements) | set(red_elements)):
                return {
                    'left': [(a, str(entry['ox'])), (n, 'e-')],
                    'right': [(b, str(entry['red']))],
                    'n': n,
                }
    return None


def _couple_half_terms(entry: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Reduction half-reaction terms for a standard potential entry."""
    try:
        pot = thermo_engine.standard_potential(entry['id'])
        parsed = _parse_half_reaction_text(pot.get('half_reaction', ''))
        if parsed and parsed['n'] == int(entry['electrons']):
            return parsed
    except Exception:
        pass
    return _simple_half_reaction(entry)


def _scale_half_terms(terms: List[Tuple[int, str]], multiplier: int) -> List[Tuple[int, str]]:
    return [(coef * multiplier, formula) for coef, formula in terms]


def _format_half_terms(terms: List[Tuple[int, str]], unicode: bool = True) -> str:
    fmt = format_formula_unicode if unicode else (lambda formula: formula)
    return ' + '.join(('' if coef == 1 else str(coef)) + fmt(formula) for coef, formula in terms)


def _combine_cell_terms(oxidation: Dict[str, Any], reduction: Dict[str, Any]) -> Tuple[List[Tuple[int, str]], List[Tuple[int, str]]]:
    net: Dict[str, int] = {}
    order: List[str] = []

    def add(terms: List[Tuple[int, str]], sign: int) -> None:
        for coef, formula in terms:
            if formula in ('e-', 'e^-', 'e⁻'):
                continue
            if formula not in net:
                net[formula] = 0
                order.append(formula)
            net[formula] += sign * coef

    add(oxidation['left'], 1)
    add(oxidation['right'], -1)
    add(reduction['left'], 1)
    add(reduction['right'], -1)
    divisor = 0
    for value in net.values():
        if value:
            divisor = math.gcd(divisor, abs(value))
    divisor = divisor or 1
    reactants: List[Tuple[int, str]] = []
    products: List[Tuple[int, str]] = []
    for formula in order:
        value = net[formula]
        if value > 0:
            reactants.append((value // divisor, formula))
        elif value < 0:
            products.append(((-value) // divisor, formula))
    return reactants, products


def _cell_reaction_strings(anode_entry: Dict[str, Any], cathode_entry: Dict[str, Any]) -> Dict[str, Any]:
    """Balanced half-reactions and overall equation for a cell."""
    anode_red = _couple_half_terms(anode_entry) or {
        'left': [(1, str(anode_entry['ox'])), (1, 'e-')],
        'right': [(1, str(anode_entry['red']))],
        'n': int(anode_entry['electrons']),
    }
    cathode_red = _couple_half_terms(cathode_entry) or {
        'left': [(1, str(cathode_entry['ox'])), (1, 'e-')],
        'right': [(1, str(cathode_entry['red']))],
        'n': int(cathode_entry['electrons']),
    }
    n_anode = max(1, int(anode_red['n']))
    n_cathode = max(1, int(cathode_red['n']))
    n_e = math.lcm(n_anode, n_cathode)
    anode_mult = n_e // n_anode
    cathode_mult = n_e // n_cathode
    oxidation = {
        'left': _scale_half_terms(anode_red['right'], anode_mult),
        'right': _scale_half_terms(anode_red['left'], anode_mult),
        'n': n_e,
    }
    reduction = {
        'left': _scale_half_terms(cathode_red['left'], cathode_mult),
        'right': _scale_half_terms(cathode_red['right'], cathode_mult),
        'n': n_e,
    }
    overall_left, overall_right = _combine_cell_terms(oxidation, reduction)
    ox_unicode = f"{_format_half_terms(oxidation['left'])} → {_format_half_terms(oxidation['right'])}"
    red_unicode = f"{_format_half_terms(reduction['left'])} → {_format_half_terms(reduction['right'])}"
    ox_ascii = f"{_format_half_terms(oxidation['left'], unicode=False)} -> {_format_half_terms(oxidation['right'], unicode=False)}"
    red_ascii = f"{_format_half_terms(reduction['left'], unicode=False)} -> {_format_half_terms(reduction['right'], unicode=False)}"
    overall_unicode = f"{_format_half_terms(overall_left)} → {_format_half_terms(overall_right)}"
    overall_ascii = f"{_format_half_terms(overall_left, unicode=False)} -> {_format_half_terms(overall_right, unicode=False)}"
    return {
        'electrons': n_e,
        'oxidation': ox_unicode,
        'reduction': red_unicode,
        'oxidation_ascii': ox_ascii,
        'reduction_ascii': red_ascii,
        'overall': overall_unicode,
        'overall_ascii': overall_ascii,
        'overall_latex': f'\\ce{{{overall_ascii}}}',
        'oxidation_latex': f'\\ce{{{ox_ascii}}}',
        'reduction_latex': f'\\ce{{{red_ascii}}}',
    }


def tool_electrochemistry(args: Dict[str, Any]) -> Dict[str, Any]:
    current = _number(args, 'current_a', 'current', 'i')
    time_s = _number(args, 'time_s', 'time', 'seconds', 't')
    charge_c = _number(args, 'charge_c', 'charge')
    mode = str(_arg(args, 'mode', 'type', 'kind', default='') or '').strip().lower()
    molar_mass = _number(args, 'molar_mass', 'molar_mass_g_per_mol', 'M')
    electrons_arg = _number(args, 'electrons', 'n_electrons', 'z')
    if mode in ('faraday', 'electrolysis') or (current is not None and time_s is not None) or (charge_c is not None and molar_mass is not None):
        if charge_c is None:
            if current is None or time_s is None:
                _fail('Faraday calculation needs current (A) and time (s), or charge_c', 'missing_variable')
            charge_c = current * time_s
        n_e = electrons_arg if electrons_arg is not None else 1.0
        if n_e <= 0:
            _fail('electrons must be positive', 'invalid_arguments')
        moles_e = charge_c / FARADAY
        moles_substance = moles_e / n_e
        out: Dict[str, Any] = {
            'ok': True, 'tool': 'electrochemistry', 'mode': 'faraday',
            'charge_c': round(charge_c, 6), 'moles_electrons': moles_e,
            'electrons_per_ion': n_e, 'moles_substance': moles_substance,
            'formula_used': 'n(e⁻) = It/F; n(substance) = n(e⁻)/z',
            'steps': [
                {'rule': 'Charge passed', 'detail': f'Q = I·t = {charge_c:.6g} C', 'latex': 'Q = It'},
                {'rule': 'Moles of electrons', 'detail': f'n(e⁻) = Q/F = {moles_e:.6g} mol', 'latex': 'n = \\frac{Q}{F}'},
                {'rule': 'Moles of substance', 'detail': f'n = n(e⁻)/{n_e:g} = {moles_substance:.6g} mol', 'latex': ''},
            ],
        }
        if molar_mass is not None:
            mass = moles_substance * molar_mass
            out.update({'molar_mass': molar_mass, 'mass_g': round(mass, 6),
                        'formatted': f'{_fmt_sig(mass, 3)} g', 'answer': f'{_fmt_sig(mass, 3)} g',
                        'summary': f'Mass deposited/produced = {_fmt_sig(mass, 3)} g'})
        else:
            out.update({'formatted': f'{_fmt_sig(moles_substance, 3)} mol',
                        'answer': f'{_fmt_sig(moles_substance, 3)} mol',
                        'summary': f'Moles of substance = {_fmt_sig(moles_substance, 3)} mol'})
        return out
    # Half-cell query
    half_query = _arg(args, 'half_reaction', 'electrode', 'half_cell')
    if half_query and not _arg(args, 'cell', 'anode', 'cathode'):
        species = _cell_species(str(half_query))
        entry = _match_potential(species) if species else None
        if not entry:
            _fail(f"No standard potential matches {half_query!r}", 'not_found')
        return {
            'ok': True, 'tool': 'electrochemistry', 'mode': 'half_cell',
            'half_reaction': entry['id'], 'e0': entry['e0'], 'electrons': entry['electrons'],
            'value': entry['e0'], 'unit': 'V', 'formatted': f'{entry["e0"]:+.2f} V',
            'summary': f'E°({entry["id"]}) = {entry["e0"]:+.2f} V',
        }
    cell = _arg(args, 'cell', 'cell_notation', 'notation')
    anode_entry = cathode_entry = None
    if cell:
        anode_species, cathode_species = _parse_cell_notation(str(cell))
        anode_entry = _match_potential(anode_species)
        cathode_entry = _match_potential(cathode_species)
        if not anode_entry or not cathode_entry:
            missing = 'anode' if not anode_entry else 'cathode'
            _fail(f"Could not match the {missing} half-cell to the standard potential table", 'not_found')
    else:
        anode_arg = _arg(args, 'anode', 'anode_half', 'oxidation')
        cathode_arg = _arg(args, 'cathode', 'cathode_half', 'reduction')
        if anode_arg and cathode_arg:
            anode_entry = _match_potential(_cell_species(str(anode_arg)))
            cathode_entry = _match_potential(_cell_species(str(cathode_arg)))
            if not anode_entry or not cathode_entry:
                _fail('Could not match the anode/cathode half-cells to the standard potential table', 'not_found')
        elif isinstance(args.get('half_reactions'), list) and len(args['half_reactions']) == 2:
            e1 = _match_potential(_cell_species(str(args['half_reactions'][0])))
            e2 = _match_potential(_cell_species(str(args['half_reactions'][1])))
            if not e1 or not e2:
                _fail('Could not match the half-reactions to the standard potential table', 'not_found')
            if e1['e0'] <= e2['e0']:
                anode_entry, cathode_entry = e1, e2
            else:
                anode_entry, cathode_entry = e2, e1
    if not anode_entry or not cathode_entry:
        _fail("Missing cell description: provide 'cell' (e.g. 'Zn | Zn2+ || Cu2+ | Cu'), anode/cathode half-cells, or current and time for a Faraday calculation", 'invalid_arguments')
    e_anode = float(anode_entry['e0'])
    e_cathode = float(cathode_entry['e0'])
    e0_cell = round(e_cathode - e_anode, 6)
    reactions = _cell_reaction_strings(anode_entry, cathode_entry)
    n_e = int(reactions['electrons'])
    delta_g_j = -n_e * FARADAY * e0_cell
    delta_g_kj = delta_g_j / 1000.0
    result: Dict[str, Any] = {
        'ok': True, 'tool': 'electrochemistry', 'mode': 'cell',
        'cell': str(cell) if cell else None,
        'anode': {
            'half_reaction': anode_entry['id'], 'e0': e_anode,
            'oxidation': reactions['oxidation'],
            'oxidation_ascii': reactions['oxidation_ascii'],
            'oxidation_latex': reactions['oxidation_latex'],
        },
        'cathode': {
            'half_reaction': cathode_entry['id'], 'e0': e_cathode,
            'reduction': reactions['reduction'],
            'reduction_ascii': reactions['reduction_ascii'],
            'reduction_latex': reactions['reduction_latex'],
        },
        'half_reactions': {
            'oxidation': reactions['oxidation'],
            'reduction': reactions['reduction'],
            'oxidation_ascii': reactions['oxidation_ascii'],
            'reduction_ascii': reactions['reduction_ascii'],
        },
        'overall_equation': reactions['overall'],
        'overall_reaction': reactions['overall'],
        'overall_ascii': reactions['overall_ascii'],
        'overall_latex': reactions['overall_latex'],
        'e0_anode': e_anode, 'e0_cathode': e_cathode,
        'e0_cell': e0_cell, 'e_cell': e0_cell, 'unit': 'V',
        'electrons': n_e, 'delta_g_kj_per_mol': round(delta_g_kj, 4),
        'spontaneous': e0_cell > 0,
        'formatted': f'{e0_cell:.2f} V', 'answer': f'{e0_cell:.2f} V',
        'formula_used': 'E°cell = E°cathode − E°anode; ΔG° = −nFE°cell',
        'steps': [
            {'rule': 'Identify anode and cathode', 'detail': f'Anode (oxidation): {anode_entry["id"]} ({e_anode:+.2f} V); cathode (reduction): {cathode_entry["id"]} ({e_cathode:+.2f} V)', 'latex': ''},
            {'rule': 'Oxidation half-reaction', 'detail': reactions['oxidation'], 'latex': reactions['oxidation_latex']},
            {'rule': 'Reduction half-reaction', 'detail': reactions['reduction'], 'latex': reactions['reduction_latex']},
            {'rule': 'Overall cell reaction', 'detail': reactions['overall'], 'latex': reactions['overall_latex']},
            {'rule': 'Standard cell potential', 'detail': f'E°cell = {e_cathode:.2f} − ({e_anode:.2f}) = {e0_cell:.2f} V', 'latex': 'E^\\circ_{cell} = E^\\circ_{cathode} - E^\\circ_{anode}'},
            {'rule': 'Gibbs free energy', 'detail': f'ΔG° = −nFE° = −({n_e})(96485.33212)({e0_cell:.4f}) = {delta_g_j:.2f} J/mol = {delta_g_kj:.3f} kJ/mol', 'latex': '\\Delta G^\\circ = -nFE^\\circ_{cell}'},
        ],
        'summary': f'E°cell = {e0_cell:.2f} V' + ('' if e0_cell > 0 else ' (non-spontaneous under standard conditions)'),
    }
    concentrations = args.get('concentrations') or args.get('ion_concentrations')
    q_arg = _number(args, 'q', 'reaction_quotient')
    if isinstance(concentrations, dict) or q_arg is not None:
        if q_arg is not None:
            q = float(q_arg)
            conc_details = {}
        else:
            q, conc_details = _nernst_q(anode_entry, cathode_entry, n_e,
                                        {str(k): float(v) for k, v in concentrations.items()})
        if q <= 0:
            _fail('Reaction quotient Q must be positive', 'invalid_arguments')
        temperature = _number(args, 'temperature_k', 'temperature', default=298.15)
        if temperature <= 0:
            _fail('Temperature must be above absolute zero', 'invalid_arguments')
        e_cell = e0_cell - (R_J * float(temperature) / (n_e * FARADAY)) * math.log(q)
        result.update({
            'nernst': True, 'reaction_quotient': q, 'temperature_k': float(temperature),
            'e_cell': round(e_cell, 6), 'value': round(e_cell, 6),
            'formatted': f'{e_cell:.3f} V', 'answer': f'{e_cell:.3f} V',
            'concentrations_used': conc_details,
            'summary': f'Ecell = {e_cell:.3f} V (Nernst, Q = {q:.4g}, T = {temperature:g} K)',
        })
        result['steps'].append({'rule': 'Nernst equation',
                                'detail': f'E = E° − (RT/nF) ln Q = {e0_cell:.2f} − (8.314×{temperature:g}/({n_e}×96485)) ln({q:.4g}) = {e_cell:.3f} V',
                                'latex': 'E = E^\\circ - \\frac{RT}{nF}\\ln Q'})
    return result


# ---------------------------------------------------------------------------
# Periodic table element information
# ---------------------------------------------------------------------------

_ELECTRON_CONFIG_EXCEPTIONS: Dict[int, str] = {
    24: '[Ar] 3d5 4s1', 29: '[Ar] 3d10 4s1', 41: '[Kr] 4d4 5s1', 42: '[Kr] 4d5 5s1',
    44: '[Kr] 4d7 5s1', 45: '[Kr] 4d8 5s1', 46: '[Kr] 4d10', 47: '[Kr] 4d10 5s1',
    57: '[Xe] 5d1 6s2', 58: '[Xe] 4f1 5d1 6s2', 64: '[Xe] 4f7 5d1 6s2',
    78: '[Xe] 4f14 5d9 6s1', 79: '[Xe] 4f14 5d10 6s1',
    89: '[Rn] 6d1 7s2', 90: '[Rn] 6d2 7s2', 91: '[Rn] 5f2 6d1 7s2', 92: '[Rn] 5f3 6d1 7s2',
    93: '[Rn] 5f4 6d1 7s2', 96: '[Rn] 5f7 6d1 7s2', 103: '[Rn] 5f14 7s2 7p1',
}
_NOBLE_CORES = [(86, 'Rn'), (54, 'Xe'), (36, 'Kr'), (18, 'Ar'), (10, 'Ne'), (2, 'He')]
_ORBITAL_ORDER = [('1s', 2), ('2s', 2), ('2p', 6), ('3s', 2), ('3p', 6), ('4s', 2), ('3d', 10),
                  ('4p', 6), ('5s', 2), ('4d', 10), ('5p', 6), ('6s', 2), ('4f', 14), ('5d', 10),
                  ('6p', 6), ('7s', 2), ('5f', 14), ('6d', 10), ('7p', 6)]


def _electron_configuration(z: int) -> str:
    if z in _ELECTRON_CONFIG_EXCEPTIONS:
        return _ELECTRON_CONFIG_EXCEPTIONS[z]
    rem = z
    filled: Dict[str, int] = {}
    for label, cap in _ORBITAL_ORDER:
        if rem <= 0:
            break
        n = min(cap, rem)
        filled[label] = n
        rem -= n
    core_z, core_sym = 0, ''
    for cz, sym in _NOBLE_CORES:
        if z > cz:
            core_z, core_sym = cz, sym
            break
    # Remove the core electrons from the filling.
    core_rem = core_z
    for label, cap in _ORBITAL_ORDER:
        if core_rem <= 0:
            break
        take = min(cap, core_rem)
        if label in filled:
            filled[label] -= take
            if filled[label] <= 0:
                del filled[label]
        core_rem -= take
    parts = []
    display_order = sorted(filled, key=lambda label: (int(label[0]), 'spdf'.index(label[1])))
    for label in display_order:
        if filled[label] > 0:
            parts.append(f'{label}{filled[label] if filled[label] > 1 else ""}')
    body = ' '.join(parts)
    return (f'[{core_sym}] ' + body).strip() if core_sym else body


def _element_group_period(z: int) -> Tuple[Optional[int], int, str]:
    if z == 1:
        return 1, 1, 's'
    if z == 2:
        return 18, 1, 's'
    if 3 <= z <= 10:
        return (1 if z == 3 else 2 if z == 4 else z - 4), 2, ('s' if z <= 4 else 'p')
    if 11 <= z <= 18:
        return (1 if z == 11 else 2 if z == 12 else z - 10), 3, ('s' if z <= 12 else 'p')
    if 19 <= z <= 36:
        return z - 18, 4, ('s' if z <= 20 else 'd' if z <= 30 else 'p')
    if 37 <= z <= 54:
        return z - 36, 5, ('s' if z <= 38 else 'd' if z <= 48 else 'p')
    if 55 <= z <= 86:
        if z <= 56:
            return z - 54, 6, 's'
        if z <= 71:
            return 3, 6, 'f'
        if z <= 80:
            return z - 68, 6, 'd'
        return z - 86 + 18 if False else z - 68, 6, 'p'
    if 87 <= z <= 118:
        if z <= 88:
            return z - 86, 7, 's'
        if z <= 103:
            return 3, 7, 'f'
        if z <= 112:
            return z - 100, 7, 'd'
        return z - 100, 7, 'p'
    return None, 0, '?'


def _group_oxidation_states(symbol: str, z: int) -> List[int]:
    if symbol in _COMMON_OXIDATION_STATES:
        return list(_COMMON_OXIDATION_STATES[symbol])
    group, period, _ = _element_group_period(z)
    defaults = {1: [1], 2: [2], 13: [3], 14: [-4, 4], 15: [-3, 3, 5], 16: [-2, 4, 6], 17: [-1, 1, 3, 5, 7], 18: [0]}
    return defaults.get(group or 0, [])


def element_record(query: Any) -> Optional[Dict[str, Any]]:
    text = str(query if query is not None else '').strip()
    if not text:
        return None
    z = None
    if isinstance(query, int) or text.isdigit():
        try:
            z = int(text)
        except Exception:
            z = None
    symbol = None
    if z is not None:
        if 1 <= z <= 118:
            symbol = chem.ELEMENT_SYMBOLS[z - 1]
    else:
        for i, sym in enumerate(chem.ELEMENT_SYMBOLS, start=1):
            if text.lower() == sym.lower() or text.lower() == ELEMENT_NAMES_ALL[sym].lower():
                symbol, z = sym, i
                break
    if symbol is None or z is None:
        return None
    group, period, block = _element_group_period(z)
    return {
        'symbol': symbol,
        'name': ELEMENT_NAMES_ALL[symbol],
        'atomic_number': z,
        'atomic_weight': float(ATOMIC_WEIGHTS[symbol]),
        'group': group,
        'period': period,
        'block': block,
        'electron_configuration': _electron_configuration(z),
        'electronegativity': ELECTRONEGATIVITY.get(symbol),
        'oxidation_states': _group_oxidation_states(symbol, z),
        'phase_at_stp': ('gas' if symbol in ('H', 'He', 'N', 'O', 'F', 'Ne', 'Cl', 'Ar', 'Kr', 'Xe', 'Rn')
                         else 'liquid' if symbol in ('Br', 'Hg') else 'solid'),
        'radioactive': z >= 84 or symbol in ('Tc', 'Pm'),
        'data_source': 'IUPAC/CIAAW 2021 atomic weights; common textbook electronegativity and oxidation states',
    }


def tool_element_info(args: Dict[str, Any]) -> Dict[str, Any]:
    query = _arg(args, 'query', 'element', 'symbol', 'name', 'atomic_number', 'z')
    if args.get('all') or str(_arg(args, 'query', 'element', default='') or '').strip().lower() in ('all', '*', 'periodic_table'):
        elements = [element_record(i) for i in range(1, 119)]
        return {'ok': True, 'tool': 'element_info', 'elements': elements, 'count': len(elements),
                'summary': f'All {len(elements)} elements'}
    if query is None:
        _fail("Missing 'query' (symbol, name or atomic number) or all=true", 'invalid_arguments')
    rec = element_record(query)
    if rec is None:
        _fail(f"No element matches {query!r}", 'not_found')
    return {'ok': True, 'tool': 'element_info', 'element': rec,
            'symbol': rec['symbol'], 'name': rec['name'], 'atomic_number': rec['atomic_number'],
            'atomic_weight': rec['atomic_weight'],
            'summary': f"{rec['name']} ({rec['symbol']}), Z = {rec['atomic_number']}, atomic weight {rec['atomic_weight']}"}


# ---------------------------------------------------------------------------
# Thermochemistry
# ---------------------------------------------------------------------------

# Standard formation enthalpies at 298.15 K in kJ/mol (common textbook values).
FORMATION_ENTHALPIES: Dict[str, float] = {
    'H2O(l)': -285.83, 'H2O(g)': -241.82, 'H2O2(l)': -187.78, 'CO2(g)': -393.51,
    'CO(g)': -110.53, 'CH4(g)': -74.81, 'C2H6(g)': -84.68, 'C2H4(g)': 52.4,
    'C2H2(g)': 226.73, 'C3H8(g)': -103.85, 'C2H5OH(l)': -277.69, 'CH3OH(l)': -238.66,
    'C6H12O6(s)': -1273.3, 'NH3(g)': -45.90, 'NH4Cl(s)': -314.43, 'NO(g)': 90.25,
    'NO2(g)': 33.18, 'N2O4(g)': 9.16, 'HNO3(l)': -174.10, 'HCl(g)': -92.31,
    'HBr(g)': -36.40, 'HI(g)': 26.48, 'HF(g)': -273.3, 'SO2(g)': -296.83, 'SO3(g)': -395.72,
    'H2S(g)': -20.63, 'H2SO4(l)': -814.0, 'NaCl(s)': -411.15, 'KCl(s)': -436.68,
    'NaOH(s)': -425.61, 'KOH(s)': -424.76, 'CaCO3(s)': -1206.9, 'CaO(s)': -635.09,
    'Ca(OH)2(s)': -986.09, 'MgO(s)': -601.60, 'MgCO3(s)': -1095.8, 'Al2O3(s)': -1675.7,
    'Fe2O3(s)': -824.2, 'Fe3O4(s)': -1118.4, 'CuO(s)': -157.3, 'Cu2O(s)': -168.6,
    'ZnO(s)': -350.46, 'PbO(s)': -217.3, 'PbO2(s)': -277.4, 'KClO3(s)': -397.7,
    'KMnO4(s)': -813.4, 'Na2CO3(s)': -1130.7, 'NaHCO3(s)': -950.8, 'AgCl(s)': -127.01,
    'AgNO3(s)': -124.39, 'C(s)': 0.0, 'O2(g)': 0.0, 'H2(g)': 0.0, 'N2(g)': 0.0,
    'Cl2(g)': 0.0, 'S(s)': 0.0, 'Al(s)': 0.0, 'Fe(s)': 0.0, 'Cu(s)': 0.0, 'Zn(s)': 0.0,
    'Na(s)': 0.0, 'K(s)': 0.0, 'Ca(s)': 0.0, 'Mg(s)': 0.0, 'C(gra)': 0.0,
}


def _formation_enthalpy(species: str, overrides: Dict[str, Any]) -> Tuple[float, str]:
    plain = _clean_species(species)
    for key in (species, plain):
        if key in overrides:
            return float(overrides[key]), key
    if plain in FORMATION_ENTHALPIES:
        return FORMATION_ENTHALPIES[plain], plain
    # Try common phase variants.
    for phase in ('(g)', '(l)', '(s)'):
        if plain + phase in FORMATION_ENTHALPIES:
            return FORMATION_ENTHALPIES[plain + phase], plain + phase
    for key in FORMATION_ENTHALPIES:
        if _clean_species(key) == plain:
            return FORMATION_ENTHALPIES[key], key
    raise CalculatorError(f"No standard formation enthalpy is bundled for {plain}; pass it in 'formation_enthalpies'", 'missing_data')


def tool_thermochemistry(args: Dict[str, Any]) -> Dict[str, Any]:
    mode = str(_arg(args, 'mode', 'type', 'kind', default='') or '').strip().lower()
    equation = _arg(args, 'equation', 'reaction')
    if equation or mode in ('reaction', 'enthalpy', 'hess'):
        if not equation:
            _fail("Missing 'equation' for a reaction enthalpy calculation", 'invalid_arguments')
        eq = normalize_formula_unicode(str(equation))
        if not re.search(r'(->|→|⇌|<=>|<->|=>)', eq):
            _fail("Reaction enthalpy needs a complete equation with reactants and products", 'invalid_arguments')
        parsed = _parse_reaction_input({'equation': eq})
        reactants, products = parsed['reactants'], parsed['given_products']
        if not products:
            _fail('Both reactants and products are required', 'invalid_arguments')
        try:
            bal = chem.balance_equation(f"{' + '.join(reactants)} -> {' + '.join(products)}")
        except Exception as exc:
            raise CalculatorError(f'Could not balance the equation: {exc}', 'balance_error')
        overrides = args.get('formation_enthalpies') or {}
        if not isinstance(overrides, dict):
            _fail("'formation_enthalpies' must be an object mapping species to kJ/mol", 'invalid_arguments')
        n_r = len(reactants)
        r_terms, p_terms = [], []
        for sp, coeff in zip(reactants, bal['coefficients'][:n_r]):
            h, key = _formation_enthalpy(sp, overrides)
            r_terms.append({'species': sp, 'coefficient': coeff, 'delta_h_f': h, 'contribution': coeff * h})
        for sp, coeff in zip(products, bal['coefficients'][n_r:]):
            h, key = _formation_enthalpy(sp, overrides)
            p_terms.append({'species': sp, 'coefficient': coeff, 'delta_h_f': h, 'contribution': coeff * h})
        delta_h = sum(t['contribution'] for t in p_terms) - sum(t['contribution'] for t in r_terms)
        exo = delta_h < 0
        return {
            'ok': True, 'tool': 'thermochemistry', 'mode': 'reaction',
            'equation': bal['equation'].replace('->', '→'), 'latex': bal['latex'],
            'delta_h_kj_per_mol': round(delta_h, 4), 'delta_h_kj': round(delta_h, 4),
            'exothermic': exo, 'endothermic': not exo,
            'reactant_terms': r_terms, 'product_terms': p_terms,
            'formula_used': 'ΔH°rxn = Σ n·ΔH°f(products) − Σ n·ΔH°f(reactants)',
            'steps': [
                {'rule': 'Balance the equation', 'detail': bal['equation'].replace('->', '→'), 'latex': bal['latex']},
                {'rule': 'Sum formation enthalpies', 'detail': f"Products: {sum(t['contribution'] for t in p_terms):.2f} kJ/mol; reactants: {sum(t['contribution'] for t in r_terms):.2f} kJ/mol", 'latex': ''},
                {'rule': 'Subtract', 'detail': f'ΔH°rxn = {delta_h:.2f} kJ/mol ({("exothermic" if exo else "endothermic")})', 'latex': '\\Delta H^\\circ_{rxn} = \\sum n\\Delta H^\\circ_f(products) - \\sum n\\Delta H^\\circ_f(reactants)'},
            ],
            'data_source': 'Standard formation enthalpies at 298.15 K (common textbook values)',
            'summary': f'ΔH°rxn = {delta_h:.2f} kJ/mol ({("exothermic" if exo else "endothermic")})',
        }
    # Gibbs energy and equilibrium from ΔH, ΔS
    delta_h = _number(args, 'delta_h', 'delta_h_kj', 'delta_h_kj_per_mol', 'dh')
    delta_s = _number(args, 'delta_s', 'delta_s_j', 'delta_s_j_per_mol_k', 'ds')
    delta_g = _number(args, 'delta_g', 'delta_g_kj', 'delta_g_kj_per_mol', 'dg')
    temperature = _number(args, 'temperature_k', 'temperature', 't', 'T')
    if mode in ('gibbs', 'delta_g') or (delta_g is None and delta_h is not None and delta_s is not None and temperature is not None):
        if temperature is None:
            _fail("Missing 'temperature_k' for a Gibbs energy calculation", 'invalid_arguments')
        if temperature <= 0:
            _fail('Temperature must be above absolute zero', 'invalid_arguments')
        if delta_g is None:
            if delta_h is None or delta_s is None:
                _fail("Gibbs energy needs delta_h (kJ/mol) and delta_s (J/(mol·K)), or delta_g", 'missing_variable')
            delta_g = delta_h - temperature * delta_s / 1000.0
        ln_k = -delta_g * 1000.0 / (R_J * temperature)
        k = math.exp(max(-700.0, min(700.0, ln_k)))
        return {
            'ok': True, 'tool': 'thermochemistry', 'mode': 'gibbs',
            'delta_h_kj_per_mol': delta_h, 'delta_s_j_per_mol_k': delta_s,
            'temperature_k': temperature, 'delta_g_kj_per_mol': round(delta_g, 4),
            'spontaneous': delta_g < 0, 'equilibrium_constant': k,
            'formula_used': 'ΔG = ΔH − TΔS; ΔG° = −RT ln K',
            'steps': [
                {'rule': 'Gibbs energy', 'detail': f'ΔG = ΔH − TΔS = {delta_h} − {temperature}×({delta_s}/1000) = {delta_g:.2f} kJ/mol', 'latex': '\\Delta G = \\Delta H - T\\Delta S'},
                {'rule': 'Equilibrium constant', 'detail': f'K = exp(−ΔG/RT) = {k:.4g}', 'latex': '\\Delta G^\\circ = -RT\\ln K'},
            ],
            'summary': f'ΔG = {delta_g:.2f} kJ/mol; K = {k:.4g}',
        }
    # Calorimetry q = mcΔT
    mass = _number(args, 'mass_g', 'mass', 'm')
    c = _number(args, 'specific_heat', 'specific_heat_capacity', 'c', default=None)
    delta_t = _number(args, 'delta_t', 'delta_temperature', 'dt')
    t_initial = _number(args, 't_initial_c', 'initial_temperature_c', 't_initial')
    t_final = _number(args, 't_final_c', 'final_temperature_c', 't_final')
    if delta_t is None and t_initial is not None and t_final is not None:
        delta_t = t_final - t_initial
    if mode in ('calorimetry', 'heat') or (mass is not None and delta_t is not None and (c is not None or mode)):
        if mass is None or delta_t is None:
            _fail("Calorimetry needs 'mass_g' and 'delta_t' (or t_initial_c/t_final_c)", 'missing_variable')
        if c is None:
            c = 4.184  # water
        q = mass * c * delta_t
        return {
            'ok': True, 'tool': 'thermochemistry', 'mode': 'calorimetry',
            'mass_g': mass, 'specific_heat_j_per_g_c': c, 'delta_t_c': delta_t,
            'heat_j': round(q, 4), 'heat_kj': round(q / 1000.0, 6),
            'endothermic': q > 0, 'exothermic': q < 0,
            'formula_used': 'q = m c ΔT',
            'steps': [
                {'rule': 'Heat equation', 'detail': 'q = m c ΔT', 'latex': 'q = mc\\Delta T'},
                {'rule': 'Substitute', 'detail': f'q = {mass} × {c} × {delta_t} = {q:.2f} J', 'latex': ''},
            ],
            'summary': f'q = {q:.2f} J ({q/1000:.4f} kJ)',
        }
    _fail("Unrecognised thermochemistry calculation; provide a reaction, ΔH/ΔS/T, or mass/specific heat/ΔT", 'invalid_arguments')


# ---------------------------------------------------------------------------
# Equilibrium constants
# ---------------------------------------------------------------------------

def tool_equilibrium(args: Dict[str, Any]) -> Dict[str, Any]:
    kc = _number(args, 'kc', 'Kc')
    kp = _number(args, 'kp', 'Kp')
    delta_n = _number(args, 'delta_n', 'dn')
    temperature = _number(args, 'temperature_k', 'temperature', 't', 'T', default=298.15)
    equilibria = _arg(args, 'equilibria', 'coupled', 'reactions')
    initial = _arg(args, 'initial', 'initial_concentrations')
    if equilibria is not None:
        try:
            result = thermo_engine.solve_coupled_equilibria(equilibria, initial)
        except thermo_engine.ThermoError as exc:
            _fail(str(exc), 'invalid_arguments')
        result['tool'] = 'equilibrium'
        result['mode'] = 'coupled'
        return result
    equation = _arg(args, 'equation', 'reaction')
    if equation and initial is not None:
        k_value = _number(args, 'K', 'Kc', 'kc')
        if k_value is not None:
            try:
                result = thermo_engine.solve_ice(str(equation), k_value, initial)
            except thermo_engine.ThermoError as exc:
                _fail(str(exc), 'invalid_arguments')
            result['tool'] = 'equilibrium'
            result['mode'] = 'ice'
            return result
    if equation or args.get('mode') in ('k_expression', 'expression'):
        if not equation:
            _fail("Missing 'equation'", 'invalid_arguments')
        eq = normalize_formula_unicode(str(equation))
        if not re.search(r'(⇌|<=>|<->|->|→|=>)', eq):
            _fail("Equilibrium expression needs a reaction arrow (e.g. 'N2 + 3H2 <=> 2NH3')", 'invalid_arguments')
        parsed = _parse_reaction_input({'equation': eq})
        reactants = parsed['reactants']
        products = parsed['given_products']
        if not products:
            _fail('Both sides of the equilibrium are required', 'invalid_arguments')
        try:
            bal = chem.balance_equation(f"{' + '.join(reactants)} -> {' + '.join(products)}")
        except Exception as exc:
            raise CalculatorError(f'Could not balance the equilibrium: {exc}', 'balance_error')
        n_r = len(reactants)
        r_coeffs = list(zip(reactants, bal['coefficients'][:n_r]))
        p_coeffs = list(zip(products, bal['coefficients'][n_r:]))
        def side_expr(items):
            parts = []
            for sp, coeff in items:
                state = _solubility_state(sp)
                if _is_element_formula(sp) and state != 'g':
                    continue  # pure solid
                if state in ('l',) and _clean_species(sp) == 'H2O':
                    continue
                exp = '' if coeff == 1 else f'^{coeff}'
                parts.append(f'[{_clean_species(sp)}]{exp}')
            return ' * '.join(parts) if parts else '1'
        numerator = side_expr(p_coeffs)
        denominator = side_expr(r_coeffs)
        k_expr = f'{numerator} / ({denominator})' if denominator != '1' else numerator
        k_expr_latex = f'\\frac{{{numerator}}}{{{denominator}}}'
        total_r = sum(c for _, c in r_coeffs)
        total_p = sum(c for _, c in p_coeffs)
        calc_dn = total_p - total_r
        result: Dict[str, Any] = {
            'ok': True, 'tool': 'equilibrium', 'mode': 'k_expression',
            'equation': bal['equation'].replace('->', '⇌'),
            'k_expression': k_expr, 'k_expression_latex': k_expr_latex,
            'delta_n_gas': calc_dn,
            'formula_used': 'K = (products)^coeff / (reactants)^coeff (pure solids and liquids omitted)',
            'summary': f'K = {k_expr}',
        }
        concentrations = args.get('concentrations') or args.get('partial_pressures')
        if isinstance(concentrations, dict):
            def conc_of(sp: str) -> Optional[float]:
                for key, val in concentrations.items():
                    try:
                        if _formula_key(_clean_species(str(key))) == _formula_key(sp):
                            return float(val)
                    except Exception:
                        continue
                return None
            q = 1.0
            missing = []
            for sp, coeff in p_coeffs:
                val = conc_of(sp)
                if val is None:
                    missing.append(sp)
                    continue
                q *= val ** coeff
            for sp, coeff in r_coeffs:
                val = conc_of(sp)
                if val is None:
                    missing.append(sp)
                    continue
                if val == 0:
                    _fail(f'Concentration of {sp} cannot be zero', 'invalid_arguments')
                q /= val ** coeff
            if missing:
                _fail(f"Missing concentrations for: {', '.join(dict.fromkeys(missing))}", 'missing_data')
            result['reaction_quotient'] = q
            k_value = kc if kc is not None else kp
            if k_value is not None:
                if abs(q - k_value) < 1e-12 * max(1.0, abs(k_value)):
                    direction = 'at equilibrium'
                elif q < k_value:
                    direction = 'forward (towards products)'
                else:
                    direction = 'reverse (towards reactants)'
                result['direction'] = direction
                result['comparison'] = {'Q': q, 'K': k_value}
                result['summary'] += f'; Q = {q:.4g}, reaction shifts {direction}'
        return result
    # Kp <-> Kc
    if kc is not None or kp is not None:
        if temperature <= 0:
            _fail('Temperature must be above absolute zero', 'invalid_arguments')
        if delta_n is None:
            _fail("Missing 'delta_n' (change in moles of gas) for the Kp/Kc conversion", 'missing_variable')
        rt = R_L_ATM * float(temperature)
        if kc is not None and kp is None:
            if kc < 0:
                _fail('Kc must be non-negative', 'invalid_arguments')
            kp = kc * (rt ** delta_n)
            solved = 'kp'
        elif kp is not None and kc is None:
            if kp < 0:
                _fail('Kp must be non-negative', 'invalid_arguments')
            kc = kp / (rt ** delta_n)
            solved = 'kc'
        else:
            # Both given: report consistency check using Kp = Kc (RT)^dn
            if kc is None or kc <= 0:
                _fail('Kc must be positive when both constants are given', 'invalid_arguments')
            predicted = kc * (rt ** delta_n)
            return {'ok': True, 'tool': 'equilibrium', 'mode': 'kp_kc_check',
                    'kc': kc, 'kp': kp, 'predicted_kp': predicted,
                    'consistent': abs(predicted - kp) <= 1e-6 * max(1.0, abs(kp)),
                    'summary': f'Kp = {predicted:.4g} from Kc; given Kp = {kp:.4g}'}
        return {
            'ok': True, 'tool': 'equilibrium', 'mode': 'kp_kc',
            'kc': round(kc, 10) if kc is not None else None,
            'kp': round(kp, 10) if kp is not None else None,
            'delta_n': delta_n, 'temperature_k': float(temperature),
            'solved_for': solved,
            'formula_used': 'Kp = Kc (RT)^Δn with R = 0.082057 L·atm/(mol·K)',
            'steps': [
                {'rule': 'Relate Kp and Kc', 'detail': 'Kp = Kc (RT)^Δn', 'latex': 'K_p = K_c (RT)^{\\Delta n}'},
                {'rule': 'Substitute', 'detail': f'RT = {rt:.4f}; Δn = {delta_n:g}; {solved} = {kp if solved == "kp" else kc:.6g}', 'latex': ''},
            ],
            'summary': f'{solved.upper()} = {kp if solved == "kp" else kc:.6g}',
        }
    _fail("Equilibrium tool needs an equation (for K expression), or Kc/Kp with delta_n", 'invalid_arguments')


# ---------------------------------------------------------------------------
# Tool schemas (MCP JSON Schema, draft-07 compatible)
# ---------------------------------------------------------------------------

def _schema(props: Dict[str, Any], required: Optional[List[str]] = None,
            description: str = '') -> Dict[str, Any]:
    out: Dict[str, Any] = {
        'type': 'object',
        'properties': props,
        'required': list(required or []),
        'additionalProperties': True,
    }
    if description:
        out['description'] = description
    return out


_STR = {'type': 'string'}
_NUM = {'type': 'number'}
_BOOL = {'type': 'boolean'}
_INT = {'type': 'integer'}

TOOLS: List[Dict[str, Any]] = [
    {
        'name': 'calculate',
        'description': 'Evaluate a scientific calculator expression exactly and in decimal: arithmetic with exact rationals (0.1 + 0.2 = 0.3), powers/roots, factorials, nCr/nPr, trig/inverse/hyperbolic with an angle mode, logs, complex numbers, number-base literals, statistics, distributions and random numbers. Offline; returns result, exact and decimal forms, LaTeX and steps.',
        'inputSchema': _schema({
            'expression': {**_STR, 'description': 'Expression to evaluate, e.g. "1/3 + 1/6", "sin(30)", "0xFF", "(1+2i)(3-i)".'},
            'expressions': {'type': 'array', 'items': _STR, 'description': 'Evaluate several expressions in one call.'},
            'angle_mode': {'type': 'string', 'enum': ['rad', 'deg', 'grad'], 'default': 'rad'},
            'complex_mode': {**_BOOL, 'default': True, 'description': 'Allow complex results such as √(−4) = 2i.'},
            'precision': {**_INT, 'minimum': 1, 'maximum': 50, 'default': 10, 'description': 'Significant digits for the decimal result.'},
            'number_format': {'type': 'string', 'enum': ['auto', 'scientific', 'engineering'], 'default': 'auto'},
            'variables': {'type': 'object', 'description': 'Named values/expressions substituted into the input.'},
            'ans': {'description': 'Previous answer, addressable as "ans" or "Ans".'},
            'seed': {**_INT, 'description': 'Deterministic seed for rand()/randint().'},
        }, ['expression']),
    },
    {
        'name': 'base_convert',
        'description': 'Convert an integer between bases 2–36 (binary, octal, decimal, hexadecimal and arbitrary bases), accepting 0x/0b/0o prefixes.',
        'inputSchema': _schema({
            'value': {**_STR, 'description': 'Value to convert, e.g. "FF" or "0xFF" or 255.'},
            'from_base': {**_INT, 'minimum': 0, 'maximum': 36, 'default': 10, 'description': 'Input base; 0 auto-detects 0x/0b/0o prefixes.'},
            'to_base': {**_INT, 'minimum': 2, 'maximum': 36, 'default': 10},
        }, ['value']),
    },
    {
        'name': 'physical_constants',
        'description': 'Look up CODATA 2018 / SI physical constants (speed of light, Planck constant, Avogadro constant, gas constant, Faraday constant, …) with symbols, values and units.',
        'inputSchema': _schema({
            'query': {**_STR, 'description': 'Name, symbol or substring to search for; omit to list all constants.'},
        }, []),
    },
    {
        'name': 'molar_mass',
        'description': 'Compute the molar mass and percent composition of any chemical formula, including parentheses, polyatomic ions, charges and hydrates such as CuSO4·5H2O, using IUPAC/CIAAW 2021 standard atomic weights.',
        'inputSchema': _schema({
            'formula': {**_STR, 'description': 'Chemical formula, e.g. "H2O", "Ca(OH)2", "CuSO4·5H2O", "Fe^2+".'},
            'formulas': {'type': 'array', 'items': _STR, 'description': 'Several formulas in one call.'},
        }, ['formula']),
    },
    {
        'name': 'percent_composition',
        'description': 'Return the percent by mass of each element in a chemical formula, sorted by percentage.',
        'inputSchema': _schema({
            'formula': {**_STR, 'description': 'Chemical formula, e.g. "H2O".'},
        }, ['formula']),
    },
    {
        'name': 'empirical_formula',
        'description': 'Determine the empirical formula from percent composition or masses, and the molecular formula when a molar mass is supplied (e.g. 40.0% C, 6.7% H, 53.3% O → CH2O).',
        'inputSchema': _schema({
            'composition': {'description': "Object like {'C': 40.0, 'H': 6.7, 'O': 53.3}, a list of {element, percent|mass}, or text 'C 40%, H 6.7%, O 53.3%'."},
            'molar_mass': {**_NUM, 'description': 'Optional molecular molar mass to select the molecular formula.'},
            'masses': {**_BOOL, 'default': False, 'description': 'Treat composition values as masses rather than percentages.'},
        }, ['composition']),
    },
    {
        'name': 'predict_products',
        'description': 'Predict and balance the products of a reaction from its reactants using offline chemical rules: combustion, synthesis, decomposition, single replacement (activity series, including no reaction), double replacement (precipitation, gas formation, solubility rules), acid–base neutralisation, and common redox reactions (permanganate, dichromate, metals with acids). Reports reaction type, states, certainty and net ionic equation; refuses to invent products outside the rules.',
        'inputSchema': _schema({
            'reactants': {**_STR, 'description': "Reactants or incomplete reaction, e.g. 'CH4 + O2', 'CH4 + O2 ->' or '\\ce{CaCO3}'."},
            'equation': {**_STR, 'description': 'Alias for reactants; can also be a full equation to balance.'},
            'conditions': {**_STR, 'description': "Optional conditions such as 'heat', 'electrolysis', 'catalyst'."},
        }, []),
    },
    {
        'name': 'stoichiometry',
        'description': 'Stoichiometry for any balanced or unbalanced reaction: converts grams, moles, particles or gas volume; identifies the limiting reagent, excess left over, theoretical yield and percent yield.',
        'inputSchema': _schema({
            'equation': {**_STR, 'description': "Reaction equation, e.g. '2H2 + O2 -> 2H2O' or 'H2 + O2 -> H2O'."},
            'given': {'description': "Amounts: {'H2': {'grams': 4.0}} or [{'species': 'H2', 'grams': 10.0}, {'species': 'O2', 'grams': 32.0}]."},
            'species': {**_STR, 'description': "Shorthand species with a top-level amount (grams/mass_g/moles/particles/volume_l)."},
            'target': {**_STR, 'description': 'Species to compute the amount of, e.g. "H2O".'},
            'actual_yield_g': {**_NUM, 'description': 'Actual yield in grams to compute percent yield.'},
            'temperature_k': {**_NUM, 'description': 'Gas temperature for volume conversion (default 273.15 K).'},
            'pressure_atm': {**_NUM, 'description': 'Gas pressure in atm for volume conversion (default 1 atm).'},
        }, ['equation']),
    },
    {
        'name': 'ph',
        'description': 'Acid–base pH calculations: strong and weak acids/bases (exact quadratic for weak equilibria, with the √(KaC) approximation labelled when valid), buffers via Henderson–Hasselbalch, and pH → [H⁺]/[OH⁻]. Reports pH, pOH, concentrations, percent dissociation and steps.',
        'inputSchema': _schema({
            'substance': {**_STR, 'description': "Formula or name, e.g. 'HCl', 'CH3COOH', 'NH3', 'NaOH'."},
            'concentration_m': {**_NUM, 'description': 'Analytical concentration in mol/L.'},
            'ka': {**_NUM, 'description': 'Acid dissociation constant (overrides built-in table).'},
            'kb': {**_NUM, 'description': 'Base dissociation constant (overrides built-in table).'},
            'pka': {**_NUM}, 'pkb': {**_NUM},
            'ph': {**_NUM, 'description': 'Given pH to convert to [H⁺], [OH⁻] and pOH.'},
            'type': {'type': 'string', 'enum': ['strong_acid', 'weak_acid', 'strong_base', 'weak_base', 'buffer']},
            'acid_concentration_m': {**_NUM}, 'base_concentration_m': {**_NUM},
            'ratio': {**_NUM, 'description': 'Conjugate base / acid ratio for a buffer.'},
        }, []),
    },
    {
        'name': 'gas_law',
        'description': 'Gas calculations offline: ideal gas law PV = nRT for any unknown, combined gas law, partial pressures from mole fractions, gas density and molar mass; accepts atm/Pa/kPa/bar/mmHg, L/mL/m³, °C/K.',
        'inputSchema': _schema({
            'pressure': {**_NUM}, 'volume': {**_NUM}, 'moles': {**_NUM}, 'temperature': {**_NUM},
            'pressure_unit': {**_STR}, 'volume_unit': {**_STR}, 'temperature_unit': {**_STR},
            'solve_for': {'type': 'string', 'enum': ['P', 'V', 'n', 'T']},
            'p1': {**_NUM}, 'v1': {**_NUM}, 't1': {**_NUM}, 'p2': {**_NUM}, 'v2': {**_NUM}, 't2': {**_NUM},
            'total_pressure': {**_NUM}, 'mole_fractions': {'type': 'object'},
            'density': {**_NUM}, 'molar_mass': {**_NUM},
        }, []),
    },
    {
        'name': 'oxidation_states',
        'description': 'Assign oxidation states to every element in a formula or ion using electronegativity and charge rules (e.g. Mn in KMnO4 is +7, Cr in Cr2O7^2− is +6), and analyse reactions to identify what is oxidised and reduced.',
        'inputSchema': _schema({
            'formula': {**_STR, 'description': 'Formula or ion, e.g. "KMnO4", "MnO4^-", "Fe^2+".'},
            'element': {**_STR, 'description': 'Optional element to report as a single value, e.g. "Mn".'},
            'equation': {**_STR, 'description': 'Reaction equation for redox analysis.'},
        }, []),
    },
    {
        'name': 'solution',
        'description': 'Solution calculations: dilution (C₁V₁ = C₂V₂), molarity (c = n/V), molality, mass percent and ppm.',
        'inputSchema': _schema({
            'mode': {'type': 'string', 'enum': ['dilution', 'molarity', 'molality', 'mass_percent', 'ppm']},
            'c1': {**_NUM}, 'v1': {**_NUM}, 'c2': {**_NUM}, 'v2': {**_NUM},
            'volume_unit': {'type': 'string', 'enum': ['mL', 'L'], 'default': 'mL'},
            'mass_g': {**_NUM}, 'molar_mass': {**_NUM}, 'moles': {**_NUM}, 'volume': {**_NUM},
            'solvent_mass_kg': {**_NUM}, 'solute_mass_g': {**_NUM}, 'solution_mass_g': {**_NUM},
        }, []),
    },
    {
        'name': 'net_ionic_equation',
        'description': 'Split a balanced molecular equation into its complete ionic and net ionic equations and list the spectator ions (e.g. AgNO3 + NaCl → AgCl(s) + NaNO3 gives Ag⁺ + Cl⁻ → AgCl(s)).',
        'inputSchema': _schema({
            'equation': {**_STR, 'description': "Complete equation with arrow, e.g. 'AgNO3 + NaCl -> AgNO3 + NaCl'."},
        }, ['equation']),
    },
    {
        'name': 'electrochemistry',
        'description': 'Electrochemistry offline: standard cell potential from cell notation (e.g. Zn | Zn²⁺ ‖ Cu²⁺ | Cu → 1.10 V), half-cell potentials, Nernst equation with concentrations or Q, ΔG° = −nFE°, and Faraday electrolysis calculations.',
        'inputSchema': _schema({
            'cell': {**_STR, 'description': "Cell notation, e.g. 'Zn | Zn2+ || Cu2+ | Cu'."},
            'anode': {**_STR}, 'cathode': {**_STR},
            'half_reaction': {**_STR, 'description': 'Single half-cell to look up its standard potential.'},
            'concentrations': {'type': 'object', 'description': 'Ion concentrations in mol/L for the Nernst equation.'},
            'q': {**_NUM, 'description': 'Reaction quotient Q for the Nernst equation.'},
            'temperature_k': {**_NUM, 'default': 298.15},
            'current_a': {**_NUM}, 'time_s': {**_NUM}, 'charge_c': {**_NUM},
            'electrons': {**_NUM}, 'molar_mass': {**_NUM},
        }, []),
    },
    {
        'name': 'element_info',
        'description': 'Periodic-table data for an element: symbol, name, atomic number, atomic weight, group, period, block, electron configuration, electronegativity, common oxidation states and phase at STP; all=true returns the full table.',
        'inputSchema': _schema({
            'query': {**_STR, 'description': 'Element symbol, name or atomic number.'},
            'all': {**_BOOL, 'description': 'Return all 118 elements.'},
        }, []),
    },
    {
        'name': 'thermochemistry',
        'description': 'Thermochemistry offline: reaction enthalpy from standard formation enthalpies (Hess’s law), Gibbs energy and equilibrium constant from ΔH/ΔS/T or ΔG/T, and calorimetry q = mcΔT.',
        'inputSchema': _schema({
            'equation': {**_STR, 'description': 'Complete reaction for a standard enthalpy of reaction.'},
            'formation_enthalpies': {'type': 'object', 'description': 'Overrides for ΔH°f values in kJ/mol.'},
            'delta_h': {**_NUM}, 'delta_s': {**_NUM}, 'delta_g': {**_NUM}, 'temperature_k': {**_NUM},
            'mass_g': {**_NUM}, 'specific_heat': {**_NUM}, 'delta_t': {**_NUM},
            't_initial_c': {**_NUM}, 't_final_c': {**_NUM},
        }, []),
    },
    {
        'name': 'equilibrium',
        'description': 'Chemical equilibrium: build the equilibrium constant expression from a balanced reaction, evaluate the reaction quotient Q and predict the shift against K, convert between Kp and Kc via Kp = Kc(RT)^Δn, solve an ICE table from initial concentrations, and solve several coupled equilibria simultaneously (for example solubility with complexation and acid-base equilibria).',
        'inputSchema': _schema({
            'equation': {**_STR, 'description': "Reversible reaction, e.g. 'N2 + 3H2 <=> 2NH3'."},
            'concentrations': {'type': 'object', 'description': 'Species concentrations (or partial pressures) for Q.'},
            'kc': {**_NUM}, 'kp': {**_NUM}, 'delta_n': {**_NUM}, 'temperature_k': {**_NUM, 'default': 298.15},
            'initial': {'type': 'object', 'description': "Initial concentrations in mol/L for an ICE solve, e.g. {'H2': 1.0, 'I2': 1.0}."},
            'equilibria': {
                'type': 'array',
                'description': "Coupled equilibria solved together: [{'equation': 'AgCl(s) <=> Ag+(aq) + Cl-(aq)', 'K': 1.8e-10}, ...].",
                'items': {'type': 'object', 'properties': {'equation': _STR, 'K': _NUM}, 'required': ['equation', 'K']},
            },
        }, []),
    },
]


CALCULATOR_HANDLERS = {
    'calculate': tool_calculate,
    'base_convert': tool_base_convert,
    'physical_constants': tool_physical_constants,
    'molar_mass': tool_molar_mass,
    'percent_composition': tool_percent_composition,
    'empirical_formula': tool_empirical_formula,
    'predict_products': tool_predict_products,
    'stoichiometry': tool_stoichiometry,
    'ph': tool_ph,
    'gas_law': tool_gas_law,
    'oxidation_states': tool_oxidation_states,
    'solution': tool_solution,
    'net_ionic_equation': tool_net_ionic_equation,
    'electrochemistry': tool_electrochemistry,
    'element_info': tool_element_info,
    'thermochemistry': tool_thermochemistry,
    'equilibrium': tool_equilibrium,
}


def install(tools_module=None):
    """Register the calculator tools into ``equation_editor.tools``.

    Idempotent: existing tool names are left untouched.  Must be called after
    ``tools.py`` has defined ``HANDLERS`` and ``TOOLS``.
    """
    if tools_module is None:
        from . import tools as tools_module  # type: ignore
    for name, handler in CALCULATOR_HANDLERS.items():
        if name in tools_module.HANDLERS:
            continue

        def make_wrapper(fn=handler):
            def wrapper(args):
                try:
                    return fn(args if isinstance(args, dict) else {})
                except CalculatorError as exc:
                    raise tools_module.ToolError(exc.message, exc.code)
            return wrapper

        tools_module.HANDLERS[name] = make_wrapper()
    existing = {t.get('name') for t in tools_module.TOOLS}
    for schema in TOOLS:
        if schema['name'] not in existing:
            tools_module.TOOLS.append(schema)
    return tools_module


__all__ = ['TOOLS', 'CALCULATOR_HANDLERS', 'install', 'CalculatorError', 'evaluate_expression',
           'parse_chemical_formula', 'molar_mass_value', 'assign_oxidation_states',
           'build_net_ionic', 'FORMULATION_ENTHALPIES' if False else 'FORMATION_ENTHALPIES']
