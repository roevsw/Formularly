"""ChemCheck reference oracle (Python).

Independent reference calculations used only by the acceptance tests. This
module imports no application code: it mirrors ``src/oracle.js`` so the two
oracles can be cross-checked and so expected values can be derived from first
principles.

Reference data
  - Standard atomic weights: IUPAC/CIAAW "Standard Atomic Weights of the
    Elements 2021" (abridged values; mass numbers for elements without a
    standard atomic weight).
  - R = 0.082057366 L*atm/(mol*K) and 8.314462618 J/(mol*K),
    F = 96485.33212 C/mol: CODATA 2018.
  - Standard reduction potentials at 25 C vs SHE: CRC Handbook of Chemistry
    and Physics (95th ed.) conventional values.
"""
from __future__ import annotations

import json
import math
import re
import sys
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Dict, List, Optional, Sequence, Tuple

ATOMIC_WEIGHTS: Dict[str, float] = {
    'H': 1.008, 'He': 4.0026, 'Li': 6.94, 'Be': 9.0122, 'B': 10.81, 'C': 12.011,
    'N': 14.007, 'O': 15.999, 'F': 18.998, 'Ne': 20.180, 'Na': 22.990,
    'Mg': 24.305, 'Al': 26.982, 'Si': 28.085, 'P': 30.974, 'S': 32.06,
    'Cl': 35.45, 'Ar': 39.95, 'K': 39.098, 'Ca': 40.078, 'Sc': 44.956,
    'Ti': 47.867, 'V': 50.942, 'Cr': 51.996, 'Mn': 54.938, 'Fe': 55.845,
    'Co': 58.933, 'Ni': 58.693, 'Cu': 63.546, 'Zn': 65.38, 'Ga': 69.723,
    'Ge': 72.630, 'As': 74.922, 'Se': 78.971, 'Br': 79.904, 'Kr': 83.798,
    'Rb': 85.468, 'Sr': 87.62, 'Y': 88.906, 'Zr': 91.224, 'Nb': 92.906,
    'Mo': 95.95, 'Tc': 98, 'Ru': 101.07, 'Rh': 102.91, 'Pd': 106.42,
    'Ag': 107.87, 'Cd': 112.41, 'In': 114.82, 'Sn': 118.71, 'Sb': 121.76,
    'Te': 127.60, 'I': 126.90, 'Xe': 131.29, 'Cs': 132.91, 'Ba': 137.33,
    'La': 138.91, 'Ce': 140.12, 'Pr': 140.91, 'Nd': 144.24, 'Pm': 145,
    'Sm': 150.36, 'Eu': 151.96, 'Gd': 157.25, 'Tb': 158.93, 'Dy': 162.50,
    'Ho': 164.93, 'Er': 167.26, 'Tm': 168.93, 'Yb': 173.05, 'Lu': 174.97,
    'Hf': 178.49, 'Ta': 180.95, 'W': 183.84, 'Re': 186.21, 'Os': 190.23,
    'Ir': 192.22, 'Pt': 195.08, 'Au': 196.97, 'Hg': 200.59, 'Tl': 204.38,
    'Pb': 207.2, 'Bi': 208.98, 'Po': 209, 'At': 210, 'Rn': 222, 'Fr': 223,
    'Ra': 226, 'Ac': 227, 'Th': 232.04, 'Pa': 231.04, 'U': 238.03,
    'Np': 237, 'Pu': 244, 'Am': 243, 'Cm': 247, 'Bk': 247, 'Cf': 251,
    'Es': 252, 'Fm': 257, 'Md': 258, 'No': 259, 'Lr': 266, 'Rf': 267,
    'Db': 268, 'Sg': 269, 'Bh': 270, 'Hs': 269, 'Mt': 278, 'Ds': 281,
    'Rg': 282, 'Cn': 285, 'Nh': 286, 'Fl': 289, 'Mc': 290, 'Lv': 293,
    'Ts': 294, 'Og': 294,
}
SYMBOLS = set(ATOMIC_WEIGHTS)

CONSTANTS = {
    'R_L_ATM': 0.082057366,
    'R_SI': 8.314462618,
    'F': 96485.33212,
    'KW': 1.0e-14,
    'T_STD': 273.15,
    'P_STD_ATM': 1.0,
    'WATER': 18.015,
}

VDW_CONSTANTS = {
    'He': {'a': 0.034, 'b': 0.0237},
    'H2': {'a': 0.244, 'b': 0.0266},
    'N2': {'a': 1.39, 'b': 0.0391},
    'O2': {'a': 1.36, 'b': 0.0318},
    'CH4': {'a': 2.25, 'b': 0.0428},
    'CO2': {'a': 3.59, 'b': 0.0427},
    'H2O': {'a': 5.46, 'b': 0.0305},
    'NH3': {'a': 4.17, 'b': 0.0371},
}

STANDARD_POTENTIALS = {
    'Li+/Li': -3.04, 'K+/K': -2.93, 'Ca2+/Ca': -2.87, 'Na+/Na': -2.71,
    'Mg2+/Mg': -2.37, 'Al3+/Al': -1.66, 'Zn2+/Zn': -0.76, 'Cr3+/Cr': -0.74,
    'Fe2+/Fe': -0.44, 'Ni2+/Ni': -0.25, 'Sn2+/Sn': -0.14, 'Pb2+/Pb': -0.13,
    'H+/H2': 0.00, 'Cu2+/Cu': 0.34, 'I2/I-': 0.54, 'Fe3+/Fe2+': 0.77,
    'Ag+/Ag': 0.80, 'Br2/Br-': 1.07, 'O2/H2O': 1.23, 'Cr2O7^2-/Cr3+': 1.33,
    'Cl2/Cl-': 1.36, 'MnO4-/Mn2+': 1.51, 'F2/F-': 2.87,
}


# ---------------------------------------------------------------------------
# Number helpers
# ---------------------------------------------------------------------------

def round_dec(value: float, decimals: int = 0) -> float:
    q = Decimal(1).scaleb(-decimals)
    return float(Decimal(repr(float(value))).quantize(q, rounding=ROUND_HALF_UP))


def format_sig(value: float, digits: int = 5) -> str:
    if not math.isfinite(value):
        return str(value)
    if value == 0:
        return '0'
    s = format(value, f'.{digits}g')
    if 'e' in s or 'E' in s:
        return s
    if '.' in s:
        s = s.rstrip('0').rstrip('.')
    return s


def format_fixed(value: float, decimals: int = 2) -> str:
    return f'{round_dec(value, decimals):.{decimals}f}'


# ---------------------------------------------------------------------------
# Formula parsing
# ---------------------------------------------------------------------------

def _unwrap_braced(s: str, start: int) -> int:
    depth = 0
    for j in range(start, len(s)):
        if s[j] == '{':
            depth += 1
        elif s[j] == '}':
            depth -= 1
            if depth == 0:
                return j
    return -1


def normalize_formula_text(text: Any) -> str:
    s = str('' if text is None else text).strip()
    s = re.sub(r'^\$+|\$+$', '', s).strip()
    for _ in range(3):
        m = re.match(r'\\(?:ce|pu)\s*\{', s)
        if not m:
            break
        open_idx = m.end() - 1
        close = _unwrap_braced(s, open_idx)
        if close != len(s) - 1:
            break
        s = s[open_idx + 1:close].strip()
    s = re.sub(r'\\cdotp|\\cdot', '·', s)
    s = re.sub(r'\\[,;:! ]', '', s)
    s = re.sub(r'\\mathrm\s*\{([^{}]*)\}|\\text\s*\{([^{}]*)\}',
               lambda m: m.group(1) if m.group(1) is not None else (m.group(2) or ''), s)
    s = re.sub(r'[−–—]', '-', s)
    s = re.sub(r'\s+', ' ', s).strip()
    return s


def _split_top_level_dots(s: str) -> List[str]:
    parts: List[str] = []
    cur = ''
    depth = 0
    for ch in s:
        if ch in '([{':
            depth += 1
        elif ch in ')]}':
            depth = max(0, depth - 1)
        if depth == 0 and ch in '·.⋅*':
            parts.append(cur)
            cur = ''
        else:
            cur += ch
    parts.append(cur)
    return [p.strip() for p in parts if p.strip()]


class _UnitParser:
    def __init__(self, text: str):
        self.text = text
        self.s = re.sub(r'\s+', '', text)
        self.n = len(self.s)
        self.i = 0
        self.elements: Dict[str, int] = {}
        self.charge = 0
        self.saw_token = False
        self.saw_electron = False

    def add_el(self, sym: str, count: int) -> None:
        self.elements[sym] = self.elements.get(sym, 0) + count

    def read_digits(self) -> Optional[int]:
        start = self.i
        while self.i < self.n and self.s[self.i].isdigit():
            self.i += 1
        return int(self.s[start:self.i]) if self.i > start else None

    def read_braced_digits(self) -> Optional[int]:
        if self.i >= self.n or self.s[self.i] != '{':
            return None
        j = self.s.find('}', self.i)
        if j < 0:
            raise ValueError('Unclosed "{" in formula')
        body = self.s[self.i + 1:j].strip()
        if not body.isdigit():
            raise ValueError(f'Expected digits in braces, got "{body}"')
        self.i = j + 1
        return int(body)

    def read_subscript(self) -> Optional[int]:
        if self.i < self.n and self.s[self.i] == '_':
            self.i += 1
            if self.i < self.n and self.s[self.i] == '{':
                v = self.read_braced_digits()
                return 1 if v is None else v
            v = self.read_digits()
            return 1 if v is None else v
        return self.read_digits()

    def parse_caret(self) -> Dict[str, Any]:
        self.i += 1  # consume '^'
        if self.i < self.n and self.s[self.i] == '{':
            j = self.s.find('}', self.i)
            if j < 0:
                raise ValueError('Unclosed "^{" in formula')
            body = self.s[self.i + 1:j]
            self.i = j + 1
        else:
            m = re.match(r'(\d*[+-]|[+-]\d+|\d+)', self.s[self.i:])
            if not m:
                raise ValueError('Invalid "^" notation in formula')
            body = m.group(1)
            self.i += len(body)
        body = re.sub(r'\s+', '', body)
        m = re.match(r'^(\d*)([+-])$', body)
        if m:
            mag = int(m.group(1)) if m.group(1) else 1
            return {'kind': 'charge', 'value': (1 if m.group(2) == '+' else -1) * mag}
        m = re.match(r'^([+-])(\d+)$', body)
        if m:
            return {'kind': 'charge', 'value': (1 if m.group(1) == '+' else -1) * int(m.group(2))}
        if body.isdigit():
            if self.i < self.n and self.s[self.i] == '_':
                self.i += 1
                if self.i < self.n and self.s[self.i] == '{':
                    j = self.s.find('}', self.i)
                    if j < 0:
                        raise ValueError('Unclosed "_{" in formula')
                    self.i = j + 1
                else:
                    while self.i < self.n and self.s[self.i].isdigit():
                        self.i += 1
            return {'kind': 'isotope', 'mass': int(body)}
        raise ValueError(f'Invalid charge or isotope "^{body}"')

    def parse(self) -> Dict[str, Any]:
        s, n = self.s, self.n
        if not s:
            raise ValueError('Empty formula')
        if s[0].isdigit():
            self.read_digits()  # leading coefficient ignored on standalone formula
        while self.i < n:
            ch = s[self.i]
            if ch == '^':
                c = self.parse_caret()
                if c['kind'] == 'charge':
                    self.charge += c['value']
                continue
            if ch in '([':
                stack: List[str] = []
                j = self.i
                while j < n:
                    c = s[j]
                    if c in '([':
                        stack.append(c)
                    elif c in ')]':
                        if not stack:
                            raise ValueError('Mismatched brackets in formula')
                        opened = stack.pop()
                        if (c == ')' and opened != '(') or (c == ']' and opened != '['):
                            raise ValueError('Mismatched brackets in formula')
                        if not stack:
                            break
                    j += 1
                if j >= n:
                    raise ValueError('Unclosed group in formula')
                inner = s[self.i + 1:j]
                self.i = j + 1
                mult = self.read_subscript()
                sub = _UnitParser(inner).parse()
                for el, cnt in sub['elements'].items():
                    self.add_el(el, cnt * (1 if mult is None else mult))
                self.charge += sub['charge']
                self.saw_token = True
                continue
            if ch == 'e':
                nxt = s[self.i + 1] if self.i + 1 < n else None
                if nxt is None or nxt in '^+-':
                    self.saw_electron = True
                    self.i += 1
                    self.saw_token = True
                    if self.i < n and s[self.i] == '^':
                        c = self.parse_caret()
                        if c['kind'] == 'charge':
                            self.charge += c['value']
                    elif self.i < n and s[self.i] in '+-':
                        sign = 1 if s[self.i] == '+' else -1
                        self.i += 1
                        rest = s[self.i:]
                        if rest.isdigit():
                            self.charge += sign * int(rest)
                            self.i = n
                        else:
                            self.charge += sign
                    continue
                raise ValueError(f'Unexpected "e" in formula "{self.text}"')
            if 'A' <= ch <= 'Z':
                two = s[self.i:self.i + 2]
                if len(two) == 2 and re.match(r'^[A-Z][a-z]$', two) and two in SYMBOLS:
                    sym = two
                    self.i += 2
                elif ch in SYMBOLS:
                    sym = ch
                    self.i += 1
                else:
                    bad = two if (len(two) == 2 and re.match(r'^[A-Z][a-z]$', two)) else ch
                    raise ValueError(f'Unknown element symbol "{bad}" in formula "{self.text}"')
                count = 1
                had_digits = False
                if self.i < n and s[self.i] == '_':
                    count = self.read_subscript()
                    had_digits = True
                else:
                    v = self.read_digits()
                    if v is not None:
                        count = v
                        had_digits = True
                first_token = not self.saw_token
                self.saw_token = True
                if self.i < n and s[self.i] == '^':
                    c = self.parse_caret()
                    if c['kind'] == 'charge':
                        self.charge += c['value']
                    self.add_el(sym, count)
                    continue
                if self.i < n and s[self.i] in '+-':
                    sign = 1 if s[self.i] == '+' else -1
                    rest = s[self.i + 1:]
                    if rest == '':
                        self.i += 1
                        if first_token and had_digits:
                            self.charge += sign * count
                            self.add_el(sym, 1)
                        else:
                            self.charge += sign
                            self.add_el(sym, count)
                        continue
                    if rest.isdigit():
                        self.i = n
                        self.charge += sign * int(rest)
                        if first_token and had_digits:
                            self.add_el(sym, 1)
                        else:
                            self.add_el(sym, count)
                        continue
                self.add_el(sym, count)
                continue
            if ch in '+-':
                sign = 1 if ch == '+' else -1
                rest = s[self.i + 1:]
                if rest == '':
                    self.charge += sign
                    self.i += 1
                    continue
                if rest.isdigit():
                    self.charge += sign * int(rest)
                    self.i = n
                    continue
                raise ValueError(f'Unexpected "{ch}" in formula "{self.text}"')
            raise ValueError(f'Unexpected character "{ch}" in formula "{self.text}"')
        if not self.elements and not self.saw_electron:
            raise ValueError(f'No elements found in formula "{self.text}"')
        return {'elements': self.elements, 'charge': self.charge, 'electron': self.saw_electron}


def parse_formula(formula: str) -> Dict[str, Any]:
    raw = str('' if formula is None else formula).strip()
    normalized = re.sub(r'\((s|l|g|aq|cr|am)\)', '', normalize_formula_text(raw)).strip()
    segments = _split_top_level_dots(normalized)
    if not segments:
        raise ValueError(f'Empty formula "{raw}"')
    elements: Dict[str, int] = {}
    charge = 0
    has_electron = False
    for idx, seg in enumerate(segments):
        text = seg
        mult = 1
        m = re.match(r'^(\d+)\s*(.*)$', text)
        if m:
            if idx > 0:
                mult = int(m.group(1))
            text = m.group(2).strip()
        if not text:
            raise ValueError(f'Empty hydrate segment in formula "{raw}"')
        part = _UnitParser(text).parse()
        for el, cnt in part['elements'].items():
            elements[el] = elements.get(el, 0) + cnt * mult
        charge += part['charge']
        if part.get('electron'):
            has_electron = True
    if not elements and not has_electron:
        raise ValueError(f'No elements found in formula "{raw}"')
    return {'formula': raw, 'elements': elements, 'charge': charge}


def hill_order(elements: Dict[str, int]) -> List[str]:
    keys = [k for k, v in elements.items() if v > 0 and k != 'e']
    if 'C' in keys:
        rest = sorted(k for k in keys if k not in ('C', 'H'))
        return ['C'] + (['H'] if 'H' in keys else []) + rest
    return sorted(keys)


def formula_from_counts(counts: Dict[str, int]) -> str:
    out = ''
    for el in hill_order(counts):
        c = counts[el]
        out += el + ('' if c == 1 else str(c))
    return out


# ---------------------------------------------------------------------------
# Molar mass and composition
# ---------------------------------------------------------------------------

def molar_mass(formula: str) -> float:
    parsed = parse_formula(formula)
    total = 0.0
    for el, count in parsed['elements'].items():
        if el == 'e':
            continue
        if el not in ATOMIC_WEIGHTS:
            raise ValueError(f'No atomic weight for {el}')
        total += ATOMIC_WEIGHTS[el] * count
    return total


def percent_composition(formula: str) -> Dict[str, Any]:
    parsed = parse_formula(formula)
    total = molar_mass(formula)
    out = {}
    for el in hill_order(parsed['elements']):
        out[el] = ATOMIC_WEIGHTS[el] * parsed['elements'][el] / total * 100
    return {'molarMass': total, 'elements': out}


# ---------------------------------------------------------------------------
# Empirical / molecular / hydrate formulas
# ---------------------------------------------------------------------------

def integer_ratio_search(ratios: Sequence[float], max_multiplier: int = 20,
                         tolerance: float = 0.08) -> Dict[str, Any]:
    base = min(ratios)
    if not base > 0:
        raise ValueError('Mole ratios must be positive')
    normalized = [r / base for r in ratios]
    best = None
    for k in range(1, max_multiplier + 1):
        scaled = [r * k for r in normalized]
        max_err = max(abs(v - round(v)) for v in scaled)
        candidate = {'multiplier': k, 'maxErr': max_err, 'counts': [int(round(v)) for v in scaled]}
        if max_err <= tolerance:
            candidate['exact'] = True
            return candidate
        if best is None or max_err < best['maxErr']:
            best = candidate
    best['exact'] = False
    return best


def empirical_formula(inp: Dict[str, Any]) -> Dict[str, Any]:
    tol = inp.get('tolerance', 0.08)
    if inp.get('percent'):
        masses = dict(inp['percent'])
    elif inp.get('masses'):
        masses = dict(inp['masses'])
    elif inp.get('combustion'):
        c = inp['combustion']
        sample_mass = c['sampleMass']
        co2_mass = c['co2Mass']
        h2o_mass = c['h2oMass']
        if not sample_mass > 0:
            raise ValueError('sampleMass must be positive')
        m_co2 = ATOMIC_WEIGHTS['C'] + 2 * ATOMIC_WEIGHTS['O']
        m_h2o = 2 * ATOMIC_WEIGHTS['H'] + ATOMIC_WEIGHTS['O']
        c_mass = co2_mass * (ATOMIC_WEIGHTS['C'] / m_co2)
        h_mass = h2o_mass * ((2 * ATOMIC_WEIGHTS['H']) / m_h2o)
        o_mass = sample_mass - c_mass - h_mass
        if o_mass < -1e-9:
            raise ValueError('Combustion masses exceed the sample mass')
        masses = {'C': c_mass, 'H': h_mass}
        if o_mass > 1e-9:
            masses['O'] = o_mass
    else:
        raise ValueError('empiricalFormula needs percent, masses or combustion input')
    moles = {}
    for el, mass in masses.items():
        if el not in ATOMIC_WEIGHTS:
            raise ValueError(f'No atomic weight for {el}')
        if mass < 0:
            raise ValueError('Mass cannot be negative')
        moles[el] = mass / ATOMIC_WEIGHTS[el]
    entries = [(el, v) for el, v in moles.items() if v > 0]
    if not entries:
        raise ValueError('No positive element amounts')
    elements = [el for el, _ in entries]
    ratios = [v for _, v in entries]
    result = integer_ratio_search(ratios, 20, tol)
    counts = {el: result['counts'][idx] for idx, el in enumerate(elements)}
    return {
        'formula': formula_from_counts(counts),
        'multiplier': result['multiplier'],
        'exact': result['exact'],
        'maxError': result['maxErr'],
    }


def molecular_formula(empirical: str, molar_mass_value: float) -> Dict[str, Any]:
    parsed = parse_formula(empirical)
    emp_mass = molar_mass(empirical)
    ratio = molar_mass_value / emp_mass
    n = int(round(ratio))
    if n < 1:
        raise ValueError('Molar mass is smaller than the empirical formula mass')
    counts = {el: cnt * n for el, cnt in parsed['elements'].items()}
    return {'formula': formula_from_counts(counts), 'multiplier': n, 'residual': abs(ratio - n)}


def hydrate_from_mass_loss(anhydrous_formula: str, anhydrous_mass: float,
                           water_mass: float) -> Dict[str, Any]:
    if not anhydrous_mass > 0 or not water_mass > 0:
        raise ValueError('Masses must be positive')
    m_anh = molar_mass(anhydrous_formula)
    n_anhydrous = anhydrous_mass / m_anh
    n_water = water_mass / CONSTANTS['WATER']
    ratio = n_water / n_anhydrous
    n = int(round(ratio))
    if n < 1:
        raise ValueError('Hydration number is below 1')
    suffix = 'H2O' if n == 1 else f'{n}H2O'
    return {
        'formula': f'{anhydrous_formula}·{suffix}',
        'waters': n,
        'ratio': ratio,
        'residual': abs(ratio - n),
    }


# ---------------------------------------------------------------------------
# Equations and stoichiometry
# ---------------------------------------------------------------------------

def _split_species(side: str) -> List[str]:
    s = side.strip()
    if not s:
        return []
    if re.search(r'\s+\+\s+', s):
        return [t.strip() for t in re.split(r'\s+\+\s+', s) if t.strip()]
    out = []
    cur = ''
    for i, ch in enumerate(s):
        if ch == '+':
            prev = s[i - 1] if i > 0 else ''
            nxt = s[i + 1] if i + 1 < len(s) else ''
            separator = prev != '^' and nxt != '' and re.match(r'[A-Z0-9(\[]', nxt)
            if separator and cur.strip():
                out.append(cur.strip())
                cur = ''
                continue
        cur += ch
    if cur.strip():
        out.append(cur.strip())
    return out


def parse_equation(equation: str) -> Dict[str, Any]:
    s = re.sub(r'\\ce\s*\{([\s\S]*)\}', r'\1', str('' if equation is None else equation)).strip()
    arrow = re.search(r'<=>|⇌|⇄|<->|↔|-->|⟶|->|→|=>|⇒|←|<-', s)
    if not arrow:
        raise ValueError(f'No reaction arrow in "{equation}"')
    left = s[:arrow.start()].strip()
    right = s[arrow.end():].strip()

    def parse_side(side: str, role: str) -> List[Dict[str, Any]]:
        out = []
        for tok in _split_species(side):
            m = re.match(r'^(\d+)\s*(.*)$', tok)
            coef = int(m.group(1)) if m else 1
            formula = (m.group(2) if m else tok).strip()
            parsed = parse_formula(formula)
            clean_formula = re.sub(r'\((s|l|g|aq|cr|am)\)', '', formula).strip()
            out.append({
                'role': role, 'coef': coef, 'formula': clean_formula,
                'elements': parsed['elements'], 'charge': parsed['charge'],
            })
        return out

    return {'reactants': parse_side(left, 'reactant'), 'products': parse_side(right, 'product'), 'arrow': arrow.group(0)}


def _formula_key(formula: str):
    p = parse_formula(formula)
    return (tuple((e, p['elements'][e]) for e in hill_order(p['elements'])), p['charge'])


def check_conservation(equation: str) -> Dict[str, Any]:
    eq = parse_equation(equation)
    totals: Dict[str, int] = {}
    charge = 0
    for sp in eq['reactants'] + eq['products']:
        sign = -1 if sp['role'] == 'reactant' else 1
        for el, cnt in sp['elements'].items():
            totals[el] = totals.get(el, 0) + sign * sp['coef'] * cnt
        charge += sign * sp['coef'] * sp['charge']
    return {'balanced': all(v == 0 for v in totals.values()) and charge == 0,
            'atoms': totals, 'charge': charge}


def stoichiometry(equation: str, given: Dict[str, float]) -> Dict[str, Any]:
    eq = parse_equation(equation)
    all_species = eq['reactants'] + eq['products']
    if not given:
        raise ValueError('No given amounts supplied')
    rows = []
    for formula, mass in given.items():
        key = _formula_key(formula)
        sp = next((x for x in all_species if _formula_key(x['formula']) == key), None)
        if sp is None:
            raise ValueError(f'Species "{formula}" is not in the equation')
        if sp['role'] != 'reactant':
            raise ValueError(f'Given species "{formula}" is not a reactant')
        mm = molar_mass(sp['formula'])
        moles = mass / mm
        rows.append({'formula': sp['formula'], 'coef': sp['coef'], 'mass': mass,
                     'molarMass': mm, 'moles': moles, 'extent': moles / sp['coef']})
    limiting = min(rows, key=lambda r: r['extent'])
    extent = limiting['extent']
    products = []
    for sp in eq['products']:
        mm = molar_mass(sp['formula'])
        moles = sp['coef'] * extent
        products.append({'formula': sp['formula'], 'coef': sp['coef'], 'moles': moles,
                         'mass': moles * mm, 'molarMass': mm})
    reactants = []
    for sp in eq['reactants']:
        mm = molar_mass(sp['formula'])
        moles_used = sp['coef'] * extent
        supplied = next((r for r in rows if r['formula'] == sp['formula']), None)
        moles_initial = supplied['moles'] if supplied else None
        moles_remaining = None if moles_initial is None else moles_initial - moles_used
        reactants.append({
            'formula': sp['formula'], 'coef': sp['coef'], 'molarMass': mm,
            'molesUsed': moles_used, 'massUsed': moles_used * mm,
            'molesInitial': moles_initial,
            'massInitial': None if moles_initial is None else moles_initial * mm,
            'molesRemaining': moles_remaining,
            'massRemaining': None if moles_remaining is None else moles_remaining * mm,
        })
    excess = [{'formula': r['formula'], 'moles': r['molesRemaining'], 'mass': r['massRemaining']}
              for r in reactants if r['molesRemaining'] is not None and r['formula'] != limiting['formula']]
    return {'limiting': limiting['formula'], 'extent': extent, 'reactants': reactants,
            'products': products, 'excess': excess}


def percent_yield(actual: float, theoretical: float) -> Dict[str, Any]:
    if not theoretical > 0:
        raise ValueError('Theoretical yield must be positive')
    return {'percent': actual / theoretical * 100, 'actual': actual, 'theoretical': theoretical}


# ---------------------------------------------------------------------------
# Solutions
# ---------------------------------------------------------------------------

def dilution(C1=None, V1=None, C2=None, V2=None) -> Dict[str, float]:
    vars_ = {'C1': C1, 'V1': V1, 'C2': C2, 'V2': V2}
    missing = [k for k, v in vars_.items() if v is None]
    if len(missing) != 1:
        raise ValueError('Provide exactly three of C1, V1, C2, V2')
    k = missing[0]
    if k == 'C1':
        vars_['C1'] = C2 * V2 / V1
    elif k == 'V1':
        vars_['V1'] = C2 * V2 / C1
    elif k == 'C2':
        vars_['C2'] = C1 * V1 / V2
    else:
        vars_['V2'] = C1 * V1 / C2
    return vars_


def molarity_from_mass(mass: float, molar_mass_value: float, volumeL: float) -> float:
    return (mass / molar_mass_value) / volumeL


def molality_from_mass(mass_solute: float, molar_mass_value: float, mass_solvent_kg: float) -> float:
    return (mass_solute / molar_mass_value) / mass_solvent_kg


def mass_percent(mass_solute: float, mass_solution: float) -> float:
    return mass_solute / mass_solution * 100


def mole_fraction(moles_a: float, moles_b: float) -> float:
    return moles_a / (moles_a + moles_b)


def ppm(mass_solute: float, mass_solution: float) -> float:
    return mass_solute / mass_solution * 1e6


def molarity_from_mass_percent(mass_percent_value: float, density: float, molar_mass_value: float) -> float:
    return (mass_percent_value / 100) * density * 1000 / molar_mass_value


def mix_solutions(solutions: Sequence[Dict[str, float]]) -> Dict[str, float]:
    total_moles = sum(s['C'] * s['V'] for s in solutions)
    total_volume = sum(s['V'] for s in solutions)
    if not total_volume > 0:
        raise ValueError('Total volume must be positive')
    return {'C': total_moles / total_volume, 'totalVolume': total_volume, 'totalMoles': total_moles}


# ---------------------------------------------------------------------------
# Gas laws
# ---------------------------------------------------------------------------

PRESSURE_TO_ATM = {
    'Pa': 1 / 101325, 'kPa': 1000 / 101325, 'MPa': 1e6 / 101325, 'bar': 1e5 / 101325,
    'mbar': 100 / 101325, 'atm': 1, 'torr': 1 / 760, 'mmHg': 1 / 760, 'psi': 1 / 14.6959488,
}
VOLUME_TO_L = {'L': 1, 'mL': 0.001, 'cm3': 0.001, 'm3': 1000, 'dm3': 1}


def pressure_to_atm(value: float, unit: str) -> float:
    if unit not in PRESSURE_TO_ATM:
        raise ValueError(f'Unknown pressure unit "{unit}"')
    return value * PRESSURE_TO_ATM[unit]


def volume_to_litre(value: float, unit: str) -> float:
    if unit not in VOLUME_TO_L:
        raise ValueError(f'Unknown volume unit "{unit}"')
    return value * VOLUME_TO_L[unit]


def temperature_to_kelvin(value: float, unit: str) -> float:
    if unit == 'K':
        return value
    if unit in ('C', '°C'):
        return value + 273.15
    if unit in ('F', '°F'):
        return (value - 32) * 5 / 9 + 273.15
    raise ValueError(f'Unknown temperature unit "{unit}"')


def ideal_gas(P=None, V=None, n=None, T=None) -> Dict[str, float]:
    vars_ = {'P': P, 'V': V, 'n': n, 'T': T}
    missing = [k for k, v in vars_.items() if v is None]
    if len(missing) != 1:
        raise ValueError('Provide exactly three of P, V, n, T')
    R = CONSTANTS['R_L_ATM']
    k = missing[0]
    if k == 'P':
        vars_['P'] = vars_['n'] * R * vars_['T'] / vars_['V']
    elif k == 'V':
        vars_['V'] = vars_['n'] * R * vars_['T'] / vars_['P']
    elif k == 'n':
        vars_['n'] = vars_['P'] * vars_['V'] / (R * vars_['T'])
    else:
        vars_['T'] = vars_['P'] * vars_['V'] / (R * vars_['n'])
    return vars_


def molar_volume(T: float = 273.15, P: float = 1) -> float:
    return CONSTANTS['R_L_ATM'] * T / P


def combined_gas_law(P1=None, V1=None, T1=None, P2=None, V2=None, T2=None) -> Dict[str, float]:
    vars_ = {'P1': P1, 'V1': V1, 'T1': T1, 'P2': P2, 'V2': V2, 'T2': T2}
    missing = [k for k, v in vars_.items() if v is None]
    if len(missing) != 1:
        raise ValueError('Provide exactly five of P1, V1, T1, P2, V2, T2')
    k = missing[0]
    if k == 'P1':
        vars_['P1'] = P2 * V2 * T1 / (T2 * V1)
    elif k == 'V1':
        vars_['V1'] = P2 * V2 * T1 / (T2 * P1)
    elif k == 'T1':
        vars_['T1'] = P1 * V1 * T2 / (P2 * V2)
    elif k == 'P2':
        vars_['P2'] = P1 * V1 * T2 / (T1 * V2)
    elif k == 'V2':
        vars_['V2'] = P1 * V1 * T2 / (T1 * P2)
    else:
        vars_['T2'] = P2 * V2 * T1 / (P1 * V1)
    return vars_


def dalton(total_pressure: float, mole_fractions: Dict[str, float]) -> Dict[str, Any]:
    s = sum(mole_fractions.values())
    if abs(s - 1) > 1e-6:
        raise ValueError('Mole fractions must sum to 1')
    return {'totalPressure': total_pressure,
            'partial': {gas: x * total_pressure for gas, x in mole_fractions.items()}}


def gas_density(molar_mass_value: float, T: float, P: float) -> float:
    return molar_mass_value * P / (CONSTANTS['R_L_ATM'] * T)


def molar_mass_from_density(density: float, T: float, P: float) -> float:
    return density * CONSTANTS['R_L_ATM'] * T / P


def graham(M1: float, M2: float) -> float:
    return math.sqrt(M2 / M1)


def vdw_pressure(n: float, V: float, T: float, a: float, b: float) -> float:
    return n * CONSTANTS['R_L_ATM'] * T / (V - n * b) - a * n * n / (V * V)


def vdw_volume(n: float, T: float, P: float, a: float, b: float) -> float:
    R = CONSTANTS['R_L_ATM']
    V = n * R * T / P + n * b
    for _ in range(100):
        f = (P + a * n * n / (V * V)) * (V - n * b) - n * R * T
        df = P + a * n * n / (V * V) - (2 * a * n * n / (V ** 3)) * (V - n * b)
        step = f / df
        V -= step
        if abs(step) < 1e-13 * max(1, V):
            break
    return V


# ---------------------------------------------------------------------------
# Acids and bases
# ---------------------------------------------------------------------------

def strong_acid_ph(C: float) -> Dict[str, float]:
    if not C > 0:
        raise ValueError('Concentration must be positive')
    pH = -math.log10(C)
    return {'pH': pH, 'pOH': 14 - pH, 'H': C, 'OH': CONSTANTS['KW'] / C}


def strong_base_ph(C: float) -> Dict[str, float]:
    if not C > 0:
        raise ValueError('Concentration must be positive')
    H = CONSTANTS['KW'] / C
    pH = -math.log10(H)
    return {'pH': pH, 'pOH': 14 - pH, 'H': H, 'OH': C}


def weak_acid_ph(C: float, Ka: float) -> Dict[str, float]:
    if not C > 0 or not Ka > 0:
        raise ValueError('C and Ka must be positive')
    x = (-Ka + math.sqrt(Ka * Ka + 4 * Ka * C)) / 2
    pH = -math.log10(x)
    return {'pH': pH, 'pOH': 14 - pH, 'H': x, 'OH': CONSTANTS['KW'] / x,
            'degree': x / C, 'approximatePH': -math.log10(math.sqrt(Ka * C))}


def weak_base_ph(C: float, Kb: float) -> Dict[str, float]:
    if not C > 0 or not Kb > 0:
        raise ValueError('C and Kb must be positive')
    x = (-Kb + math.sqrt(Kb * Kb + 4 * Kb * C)) / 2
    pOH = -math.log10(x)
    return {'pH': 14 - pOH, 'pOH': pOH, 'OH': x, 'H': CONSTANTS['KW'] / x,
            'degree': x / C, 'approximatePOH': -math.log10(math.sqrt(Kb * C))}


def buffer_ph(acid: float, base: float, pKa: float) -> Dict[str, float]:
    if not acid > 0 or not base > 0:
        raise ValueError('Acid and base concentrations must be positive')
    pH = pKa + math.log10(base / acid)
    return {'pH': pH, 'pOH': 14 - pH, 'ratio': base / acid}


def pka_from_ka(Ka: float) -> float:
    if not Ka > 0:
        raise ValueError('Ka must be positive')
    return -math.log10(Ka)


def titration_strong(Ca: float, Va: float, Cb: float, Vb: float) -> Dict[str, Any]:
    acid = Ca * Va / 1000
    base = Cb * Vb / 1000
    total_l = (Va + Vb) / 1000
    if abs(acid - base) < 1e-12:
        return {'pH': 7.0, 'pOH': 7.0, 'H': 1e-7, 'OH': 1e-7, 'equivalence': True}
    if acid > base:
        H = (acid - base) / total_l
        pH = -math.log10(H)
        return {'pH': pH, 'pOH': 14 - pH, 'H': H, 'OH': CONSTANTS['KW'] / H, 'equivalence': False}
    OH = (base - acid) / total_l
    pOH = -math.log10(OH)
    pH = 14 - pOH
    return {'pH': pH, 'pOH': pOH, 'H': CONSTANTS['KW'] / OH, 'OH': OH, 'equivalence': False}


# ---------------------------------------------------------------------------
# Thermochemistry and electrochemistry
# ---------------------------------------------------------------------------

def hess(products: Sequence[Sequence[float]], reactants: Sequence[Sequence[float]]) -> float:
    return sum(c * dh for c, dh in products) - sum(c * dh for c, dh in reactants)


def reaction_enthalpy_from_formation(equation: str, formation: Dict[str, float]) -> float:
    eq = parse_equation(equation)
    state_re = re.compile(r'\((?:s|l|g|aq|cr|am)\)')

    def lookup(formula: str) -> float:
        if formula in formation:
            return float(formation[formula])
        stripped = state_re.sub('', formula).strip()
        if stripped in formation:
            return float(formation[stripped])
        for key, value in formation.items():
            if state_re.sub('', key).strip() == stripped:
                return float(value)
        raise ValueError(f'No formation enthalpy for {formula}')

    total = 0.0
    for sp in eq['products']:
        total += sp['coef'] * lookup(sp['formula'])
    for sp in eq['reactants']:
        total -= sp['coef'] * lookup(sp['formula'])
    return total


def q_calorimetry(mass: float, c: float, delta_t: float) -> float:
    return mass * c * delta_t


def gibbs(dH: float, dS: float, T: float) -> float:
    return dH - T * dS / 1000


def equilibrium_from_gibbs(dG: float, T: float) -> float:
    return math.exp(-dG * 1000 / (CONSTANTS['R_SI'] * T))


def gibbs_from_k(K: float, T: float) -> float:
    return -CONSTANTS['R_SI'] * T * math.log(K) / 1000


def e_cell(cathode: str, anode: str) -> float:
    if cathode not in STANDARD_POTENTIALS:
        raise ValueError(f'Unknown half-cell "{cathode}"')
    if anode not in STANDARD_POTENTIALS:
        raise ValueError(f'Unknown half-cell "{anode}"')
    return STANDARD_POTENTIALS[cathode] - STANDARD_POTENTIALS[anode]


def nernst(E0: float, n: int, Q: float, T: float = 298.15) -> float:
    if not n > 0 or not Q > 0:
        raise ValueError('n and Q must be positive')
    return E0 - (CONSTANTS['R_SI'] * T / (n * CONSTANTS['F'])) * math.log(Q)


def faraday(current: float, time: float, electrons: float, molar_mass_value: Optional[float] = None) -> Dict[str, Any]:
    if not electrons > 0:
        raise ValueError('electrons must be positive')
    charge = current * time
    moles_electrons = charge / CONSTANTS['F']
    moles = moles_electrons / electrons
    return {'charge': charge, 'molesElectrons': moles_electrons, 'moles': moles,
            'mass': None if molar_mass_value is None else moles * molar_mass_value}


def cell_potential_from_gibbs(dG: float, n: float) -> float:
    return -dG * 1000 / (n * CONSTANTS['F'])


# ---------------------------------------------------------------------------
# Batch CLI (used by the parity tests and the report script)
# ---------------------------------------------------------------------------

def run_op(req: Dict[str, Any]) -> Any:
    op = req.get('op')
    if op == 'parseFormula':
        return parse_formula(req['formula'])
    if op == 'molarMass':
        return molar_mass(req['formula'])
    if op == 'percentComposition':
        return percent_composition(req['formula'])
    if op == 'formatSig':
        return format_sig(req['value'], req.get('digits', 5))
    if op == 'formatFixed':
        return format_fixed(req['value'], req.get('decimals', 2))
    if op == 'empirical':
        return empirical_formula(req['input'])
    if op == 'molecular':
        return molecular_formula(req['empirical'], req['molarMass'])
    if op == 'hydrate':
        return hydrate_from_mass_loss(req['anhydrousFormula'], req['anhydrousMass'], req['waterMass'])
    if op == 'stoichiometry':
        return stoichiometry(req['equation'], req['given'])
    if op == 'percentYield':
        return percent_yield(req['actual'], req['theoretical'])
    if op == 'dilution':
        return dilution(req.get('C1'), req.get('V1'), req.get('C2'), req.get('V2'))
    if op == 'molarityFromMass':
        return molarity_from_mass(req['mass'], req['molarMass'], req['volumeL'])
    if op == 'molarityFromMassPercent':
        return molarity_from_mass_percent(req['massPercent'], req['density'], req['molarMass'])
    if op == 'mixSolutions':
        return mix_solutions(req['solutions'])
    if op == 'idealGas':
        return ideal_gas(req.get('P'), req.get('V'), req.get('n'), req.get('T'))
    if op == 'molarVolume':
        return molar_volume(req.get('T', 273.15), req.get('P', 1))
    if op == 'combinedGasLaw':
        return combined_gas_law(req.get('P1'), req.get('V1'), req.get('T1'),
                                req.get('P2'), req.get('V2'), req.get('T2'))
    if op == 'dalton':
        return dalton(req['totalPressure'], req['moleFractions'])
    if op == 'gasDensity':
        return gas_density(req['molarMass'], req['T'], req['P'])
    if op == 'molarMassFromDensity':
        return molar_mass_from_density(req['density'], req['T'], req['P'])
    if op == 'graham':
        return graham(req['M1'], req['M2'])
    if op == 'vdwPressure':
        return vdw_pressure(req['n'], req['V'], req['T'], req['a'], req['b'])
    if op == 'vdwVolume':
        return vdw_volume(req['n'], req['T'], req['P'], req['a'], req['b'])
    if op == 'convertPressure':
        return pressure_to_atm(req['value'], req['unit'])
    if op == 'convertVolume':
        return volume_to_litre(req['value'], req['unit'])
    if op == 'convertTemperature':
        return temperature_to_kelvin(req['value'], req['unit'])
    if op == 'strongAcidPH':
        return strong_acid_ph(req['C'])
    if op == 'strongBasePH':
        return strong_base_ph(req['C'])
    if op == 'weakAcidPH':
        return weak_acid_ph(req['C'], req['Ka'])
    if op == 'weakBasePH':
        return weak_base_ph(req['C'], req['Kb'])
    if op == 'bufferPH':
        return buffer_ph(req['acid'], req['base'], req['pKa'])
    if op == 'pKaFromKa':
        return pka_from_ka(req['Ka'])
    if op == 'titrationStrong':
        return titration_strong(req['Ca'], req['Va'], req['Cb'], req['Vb'])
    if op == 'hess':
        return hess(req['products'], req['reactants'])
    if op == 'hessFormation':
        return reaction_enthalpy_from_formation(req['equation'], req['formation'])
    if op == 'qCalorimetry':
        return q_calorimetry(req['mass'], req['c'], req['deltaT'])
    if op == 'gibbs':
        return gibbs(req['dH'], req['dS'], req['T'])
    if op == 'equilibriumFromGibbs':
        return equilibrium_from_gibbs(req['dG'], req['T'])
    if op == 'gibbsFromK':
        return gibbs_from_k(req['K'], req['T'])
    if op == 'eCell':
        return e_cell(req['cathode'], req['anode'])
    if op == 'nernst':
        return nernst(req['E0'], req['n'], req['Q'], req.get('T', 298.15))
    if op == 'faraday':
        return faraday(req['current'], req['time'], req['electrons'], req.get('molarMass'))
    if op == 'cellPotentialFromGibbs':
        return cell_potential_from_gibbs(req['dG'], req['n'])
    raise ValueError(f'Unknown op "{op}"')


def run_batch(text: str) -> List[Dict[str, Any]]:
    requests = json.loads(text)
    if not isinstance(requests, list):
        raise ValueError('Batch input must be a JSON array')
    out: List[Dict[str, Any]] = []
    for req in requests:
        try:
            out.append({'ok': True, 'value': run_op(req)})
        except Exception as exc:  # noqa: BLE001 - parity harness reports the message
            out.append({'ok': False, 'error': str(exc)})
    return out


if __name__ == '__main__':
    if '--batch' in sys.argv:
        data = sys.stdin.read()
        sys.stdout.write(json.dumps(run_batch(data), ensure_ascii=False))
    else:
        sys.stderr.write('Usage: python3 oracle.py --batch < requests.json\n')
        sys.exit(2)
