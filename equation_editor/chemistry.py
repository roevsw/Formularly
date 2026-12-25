"""Chemistry notation parsing and exact chemical-equation balancing.

Pure standard library (fractions.Fraction) implementation used by the MCP
server and document exporter. Supports element counts, nested groups, charges,
isotopes, hydration dots, state symbols, reaction arrows with conditions, and
redox reactions where charge conservation adds a row to the balance matrix.
"""
from __future__ import annotations

import re
from fractions import Fraction
from math import gcd
from typing import Any, Dict, List, Optional, Tuple

try:  # package import
    from .balance_core import align_preferred, choose_balance, species_signature
except ImportError:  # pragma: no cover - direct module import
    from balance_core import align_preferred, choose_balance, species_signature

ELEMENT_SYMBOLS = [
    'H','He','Li','Be','B','C','N','O','F','Ne','Na','Mg','Al','Si','P','S','Cl','Ar','K','Ca',
    'Sc','Ti','V','Cr','Mn','Fe','Co','Ni','Cu','Zn','Ga','Ge','As','Se','Br','Kr','Rb','Sr','Y','Zr',
    'Nb','Mo','Tc','Ru','Rh','Pd','Ag','Cd','In','Sn','Sb','Te','I','Xe','Cs','Ba','La','Ce','Pr','Nd',
    'Pm','Sm','Eu','Gd','Tb','Dy','Ho','Er','Tm','Yb','Lu','Hf','Ta','W','Re','Os','Ir','Pt','Au','Hg',
    'Tl','Pb','Bi','Po','At','Rn','Fr','Ra','Ac','Th','Pa','U','Np','Pu','Am','Cm','Bk','Cf','Es','Fm',
    'Md','No','Lr','Rf','Db','Sg','Bh','Hs','Mt','Ds','Rg','Cn','Nh','Fl','Mc','Lv','Ts','Og',
]
ELEMENTS = set(ELEMENT_SYMBOLS)
ATOMIC_NUMBER = {s: i + 1 for i, s in enumerate(ELEMENT_SYMBOLS)}
ELEMENT_NAMES = {
    'H':'Hydrogen','He':'Helium','Li':'Lithium','Be':'Beryllium','B':'Boron','C':'Carbon','N':'Nitrogen','O':'Oxygen',
    'F':'Fluorine','Ne':'Neon','Na':'Sodium','Mg':'Magnesium','Al':'Aluminum','Si':'Silicon','P':'Phosphorus',
    'S':'Sulfur','Cl':'Chlorine','Ar':'Argon','K':'Potassium','Ca':'Calcium','Mn':'Manganese','Fe':'Iron',
    'Co':'Cobalt','Ni':'Nickel','Cu':'Copper','Zn':'Zinc','Br':'Bromine','Ag':'Silver','Sn':'Tin','I':'Iodine',
    'Ba':'Barium','Pt':'Platinum','Au':'Gold','Hg':'Mercury','Pb':'Lead','U':'Uranium',
}
VALENCE_MAIN = {
    'H':1,'He':2,'Li':1,'Be':2,'B':3,'C':4,'N':5,'O':6,'F':7,'Ne':8,
    'Na':1,'Mg':2,'Al':3,'Si':4,'P':5,'S':6,'Cl':7,'Ar':8,
    'K':1,'Ca':2,'Ga':3,'Ge':4,'As':5,'Se':6,'Br':7,'Kr':8,
    'Rb':1,'Sr':2,'In':3,'Sn':4,'Sb':5,'Te':6,'I':7,'Xe':8,
    'Cs':1,'Ba':2,'Tl':3,'Pb':4,'Bi':5,'Po':6,'At':7,'Rn':8,
}
ARROW_RE = re.compile(r'(<=>|<->|<--|-->|<=|=>|->|<-|⇌|⇄|→|←|↔|⇒|⇐|⟺|⟹)')


SIGN_CHARS = '+-−'


def _sign_value(ch: str) -> int:
    return 1 if ch == '+' else -1


def _read_sign_run(s: str, i: int) -> Optional[Tuple[int, int]]:
    """Read a run of charge signs; repeated identical signs give the magnitude."""
    n = len(s)
    j = i
    while j < n and s[j] in SIGN_CHARS:
        j += 1
    if j == i:
        return None
    run = s[i:j]
    if all(c == '+' for c in run) or all(c != '+' for c in run):
        return _sign_value(run[0]) * len(run), j
    return _sign_value(run[0]), i + 1


def _is_state_at(s: str, i: int) -> bool:
    return re.match(r'^\((?:s|l|g|aq|cr|am)\)', s[i:]) is not None


def _is_terminal_after(s: str, i: int) -> bool:
    if i >= len(s):
        return True
    ch = s[i]
    if ch in ' \t\r\n,;)]·.⋅':
        return True
    if ch == '(' and _is_state_at(s, i):
        return True
    return False


def _read_caret_charge(s: str, i: int) -> Optional[Tuple[int, int]]:
    """Read ^2+, ^{2+}, ^-, ^{ + }, ^{++}; returns (charge, next_index)."""
    if i >= len(s) or s[i] != '^':
        return None
    n = len(s)
    j = i + 1

    def skip() -> None:
        nonlocal j
        while j < n and s[j].isspace():
            j += 1

    skip()
    braced = False
    if j < n and s[j] == '{':
        braced = True
        j += 1
        skip()
    ds = j
    while j < n and s[j].isdigit():
        j += 1
    digits = s[ds:j]
    skip()
    ss = j
    while j < n and s[j] in SIGN_CHARS:
        j += 1
    signs = s[ss:j]
    skip()
    if braced:
        if j >= n or s[j] != '}':
            return None
        j += 1
    if not signs:
        return None
    if digits:
        magnitude = int(digits) or 1
    elif all(c == signs[0] for c in signs):
        magnitude = len(signs)
    else:
        magnitude = 1
    return _sign_value(signs[0]) * magnitude, j


def _read_subscript(s: str, i: int) -> Optional[Tuple[int, int]]:
    """Read an explicit subscript: _{2}, _2, _{ 12 }."""
    if i >= len(s) or s[i] != '_':
        return None
    n = len(s)
    j = i + 1

    def skip() -> None:
        nonlocal j
        while j < n and s[j].isspace():
            j += 1

    skip()
    braced = False
    if j < n and s[j] == '{':
        braced = True
        j += 1
        skip()
    ds = j
    while j < n and s[j].isdigit():
        j += 1
    if j == ds:
        return None
    digits = s[ds:j]
    skip()
    if braced:
        if j >= n or s[j] != '}':
            return None
        j += 1
    return int(digits), j


def _read_isotope(s: str, i: int) -> Optional[Tuple[Optional[str], Optional[str], str, int, int]]:
    """Read an isotope prescript: ^{238}_{92}U, ^227_90Th, _{92}^{238}U."""
    n = len(s)
    j = i
    mass: Optional[str] = None
    atomic: Optional[str] = None

    def skip() -> None:
        nonlocal j
        while j < n and s[j].isspace():
            j += 1

    def read_digits() -> Optional[str]:
        nonlocal j
        skip()
        braced = False
        if j < n and s[j] == '{':
            braced = True
            j += 1
            skip()
        ds = j
        while j < n and s[j].isdigit():
            j += 1
        if j == ds:
            return None
        digits = s[ds:j]
        skip()
        if braced:
            if j >= n or s[j] != '}':
                return None
            j += 1
        return digits

    if j < n and s[j] == '^':
        j += 1
        mass = read_digits()
        if mass is None:
            return None
        skip()
        if j < n and s[j] == '_':
            j += 1
            atomic = read_digits()
            if atomic is None:
                return None
    elif j < n and s[j] == '_':
        j += 1
        atomic = read_digits()
        if atomic is None:
            return None
        skip()
        if j < n and s[j] == '^':
            j += 1
            mass = read_digits()
            if mass is None:
                return None
    else:
        return None
    skip()
    m = re.match(r'([A-Z][a-z]?)', s[j:])
    if not m:
        return None
    sym = m.group(1)
    if len(sym) == 2 and sym not in ELEMENTS:
        sym = sym[0]
    j += len(sym)
    k = j
    count = 1
    if k < n and s[k] == '_':
        sb = _read_subscript(s, k)
        if sb:
            count, k = sb
    else:
        while k < n and s[k].isdigit():
            k += 1
        if k > j:
            count = int(s[j:k])
    return mass, atomic, sym, count, k


def _charge_tex(charge: int) -> str:
    sign = '+' if charge > 0 else '-'
    mag = abs(charge)
    return f'^{{{sign}}}' if mag == 1 else f'^{{{mag}{sign}}}'


def _unwrap_chem_command(s: str, cmd: str) -> Optional[str]:
    m = re.match(r'^\\' + cmd + r'\s*\{', s)
    if not m:
        return None
    start = m.end() - 1
    depth = 0
    for idx in range(start, len(s)):
        if s[idx] == '{':
            depth += 1
        elif s[idx] == '}':
            depth -= 1
            if depth == 0:
                return s[start + 1:idx] if idx == len(s) - 1 else None
    return None


def normalize_chem_input(text: str) -> str:
    """Normalise LaTeX/plain chemistry notation while preserving meaningful braces.

    Notation rules (shared with the browser parser and layout engine):
      - explicit charges use a caret: Fe^2+, Fe^{2+}, MnO4^-, SO4^{2-}, NH4^{ + }
      - a sign directly after the first element (or a leading bracketed group)
        with no following atom is the charge magnitude: Fe2+, Ca2+, O2-,
        [Fe(CN)6]3-
      - digits after any later element or group are atom counts and a trailing
        sign is a unit charge: NH4+, MnO4-, CH3COO-
      - repeated signs (Fe++, Fe---) give the charge magnitude
      - use the caret form to remove every ambiguity (O2^- is O2 with charge -1,
        O2- is the oxide ion O2-)
    """
    s = str(text or '').strip()
    for _ in range(8):
        inner = _unwrap_chem_command(s, 'ce')
        if inner is None:
            inner = _unwrap_chem_command(s, 'pu')
        if inner is None:
            break
        s = inner.strip()
    repl = [
        (r'\\rightleftharpoons|\\leftrightharpoons', '⇌'),
        (r'\\leftrightarrow', '↔'),
        (r'\\Longleftrightarrow', '⟺'),
        (r'\\Longrightarrow', '⟹'),
        (r'\\longrightarrow', '⟶'),
        (r'\\longleftarrow', '⟵'),
        (r'\\leftarrow', '←'),
        (r'\\rightarrow', '→'),
        (r'\\Rightarrow', '⇒'),
        (r'\\Leftarrow', '⇐'),
        (r'\\to\b', '→'),
        (r'\\gets\b', '←'),
        (r'\\uparrow', '↑'),
        (r'\\downarrow', '↓'),
        (r'\\Delta', 'Δ'),
        (r'\\delta', 'δ'),
        (r'\\alpha', 'α'),
        (r'\\beta', 'β'),
        (r'\\gamma', 'γ'),
        (r'\\degree|\\circ', '°'),
        (r'\\pm', '±'),
        (r'\\cdot', '·'),
        (r'\\cdots', '⋯'),
        (r'\\ldots', '…'),
        (r'\\quad|\\qquad', ' '),
        (r'\\[,;:! ]', ' '),
        (r'\\nu\b', 'ν'),
        (r'\\hbar', 'ℏ'),
    ]
    for pat, rep in repl:
        s = re.sub(pat, rep, s)
    for _ in range(6):
        nxt = re.sub(r'\\(?:mathrm|text|mathbf|mathit|mathsf|mathtt|operatorname|ce|pu)\s*\{([^{}]*)\}', r'\1', s)
        nxt = re.sub(r'\\bar\s*\{([^{}]*)\}', lambda m: m.group(1) + '\u0304', nxt)
        if nxt == s:
            break
        s = nxt
    s = re.sub(r'\s+', ' ', s).strip()
    # Hydration dots written as a period between species (e.g. CuSO4.5H2O)
    s = re.sub(r'(?<=[A-Za-z0-9\)\]])\s*\.\s*(?=\d*[A-Z(\[])', '·', s)
    return s


def _parse_sequence(s: str) -> Dict[str, Any]:
    elements: Dict[str, int] = {}
    charge = 0
    phases: List[str] = []
    frags: List[str] = []
    n = len(s)
    i = 0
    atoms_seen = 0
    prev_space = False

    def add(sym: str, count: int) -> None:
        elements[sym] = elements.get(sym, 0) + count

    while i < n:
        ch = s[i]
        if ch.isspace():
            i += 1
            prev_space = True
            continue
        had_space = prev_space
        prev_space = False
        # State symbol
        m_state = re.match(r'^\((s|l|g|aq|cr|am)\)', s[i:])
        if m_state:
            phases.append(m_state.group(1))
            frags.append(m_state.group(0))
            i += len(m_state.group(0))
            continue
        # Hydrate / adduct dot
        if ch in '·⋅.':
            i += 1
            j = i
            while j < n and s[j].isdigit():
                j += 1
            mult = int(s[i:j]) if j > i else 1
            i = j
            k = i
            depth = 0
            while k < n:
                cch = s[k]
                if cch in '([{':
                    depth += 1
                elif cch in ')]}':
                    depth = max(0, depth - 1)
                elif depth == 0 and cch in '·⋅.':
                    break
                k += 1
            comp = s[i:k]
            if comp:
                sub = _parse_sequence(comp)
                for el, cnt in sub['elements'].items():
                    add(el, cnt * mult)
                charge += sub['charge'] * mult
                phases.extend(sub.get('phases', []))
                atoms_seen += 1
                frags.append('·' + (str(mult) if mult != 1 else '') + sub['latex'])
            i = k
            continue
        # Leading coefficient / standalone charge
        if ch.isdigit():
            j = i
            while j < n and s[j].isdigit():
                j += 1
            value = int(s[i:j])
            sr = _read_sign_run(s, j)
            if sr:
                val, end = sr
                charge += value * (1 if val > 0 else -1)
                frags.append(str(value) + ('+' if val > 0 else '-'))
                i = end
                continue
            frags.append(str(value))
            i = j
            continue
        # Isotope prescripts and stray carets
        if ch in '^_':
            iso = _read_isotope(s, i)
            if iso:
                mass, atomic, sym, count, k = iso
                add(sym, count)
                atoms_seen += 1
                c = 0
                if k < n and s[k] == '^':
                    cc = _read_caret_charge(s, k)
                    if cc:
                        c, k = cc
                if not c:
                    sr = _read_sign_run(s, k)
                    if sr and _is_terminal_after(s, sr[1]):
                        c, k = sr
                if c:
                    charge += c
                base = sym + (f'_{{{count}}}' if count != 1 else '')
                frag = ''
                if mass is not None:
                    frag += f'^{{{mass}}}'
                if atomic is not None:
                    frag += f'_{{{atomic}}}'
                frag += base
                if c:
                    frag += _charge_tex(c)
                frags.append(frag)
                i = k
                continue
            if ch == '^':
                cc = _read_caret_charge(s, i)
                if cc:
                    c, k = cc
                    charge += c
                    i = k
                    continue
                # mhchem gas-evolution marker: a space followed by ^
                if had_space and (i + 1 >= n or s[i + 1] in ' \t\r\n)],;}'):
                    frags.append('↑')
                i += 1
                continue
            i += 1
            continue
        # Groups () [] {}
        if ch in '([{':
            close = ')' if ch == '(' else ']' if ch == '[' else '}'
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
            if j < n:
                inner = s[i + 1:j]
                k = j + 1
                ds = k
                while k < n and s[k].isdigit():
                    k += 1
                count = int(s[ds:k]) if k > ds else None
                explicit_sub = False
                if count is None and k < n and s[k] == '_':
                    sb = _read_subscript(s, k)
                    if sb:
                        count, k = sb
                        explicit_sub = True
                c = 0
                if k < n and s[k] == '^':
                    cc = _read_caret_charge(s, k)
                    if cc:
                        c, k = cc
                if not c:
                    sr = _read_sign_run(s, k)
                    if sr and _is_terminal_after(s, sr[1]):
                        val, k2 = sr
                        if count is not None and atoms_seen == 0 and not explicit_sub:
                            c = count * (1 if val > 0 else -1)
                            count = None
                        else:
                            c = val
                        k = k2
                sub = _parse_sequence(inner)
                mult = count if count is not None else 1
                for el, cnt in sub['elements'].items():
                    add(el, cnt * mult)
                charge += sub['charge'] * mult + c
                phases.extend(sub.get('phases', []))
                atoms_seen += 1
                frag = ch + sub['latex'] + close
                if count is not None and count != 1:
                    frag += f'_{{{count}}}'
                if c:
                    frag += _charge_tex(c)
                frags.append(frag)
                i = k
                continue
        # Electron / photon tokens
        if s.startswith(('e-', 'e−'), i):
            charge -= 1
            atoms_seen += 1
            frags.append('e^{-}')
            i += 2
            continue
        if s.startswith('e+', i) and (i + 2 >= n or not s[i + 2].isalpha()):
            charge += 1
            atoms_seen += 1
            frags.append('e^{+}')
            i += 2
            continue
        if s[i] == 'e' and i + 1 < n and s[i + 1] == '^':
            cc = _read_caret_charge(s, i + 1)
            if cc:
                c, k = cc
                charge += c
                atoms_seen += 1
                frags.append('e' + _charge_tex(c))
                i = k
                continue
        if s.startswith(('hν', 'hv'), i):
            frags.append('hν')
            i += 2
            continue
        # Element symbol
        m_el = re.match(r'([A-Z][a-z]?)', s[i:])
        if m_el:
            sym = m_el.group(1)
            if len(sym) == 2 and sym not in ELEMENTS:
                sym = sym[0]
            k = i + len(sym)
            count = None
            explicit_sub = False
            c = 0
            if k < n and s[k] == '^':
                cc = _read_caret_charge(s, k)
                if cc:
                    c, k = cc
            if not c:
                ds = k
                while k < n and s[k].isdigit():
                    k += 1
                if k > ds:
                    count = int(s[ds:k])
                if count is None and k < n and s[k] == '_':
                    sb = _read_subscript(s, k)
                    if sb:
                        count, k = sb
                        explicit_sub = True
                if k < n and s[k] == '^':
                    cc = _read_caret_charge(s, k)
                    if cc:
                        c, k = cc
                if not c:
                    sr = _read_sign_run(s, k)
                    if sr and _is_terminal_after(s, sr[1]):
                        val, k2 = sr
                        if count is not None and atoms_seen == 0 and not explicit_sub:
                            c = count * (1 if val > 0 else -1)
                            count = None
                        else:
                            c = val
                        k = k2
            mult = count if count is not None else 1
            add(sym, mult)
            atoms_seen += 1
            if c:
                charge += c
            frag = sym
            if count is not None and count != 1:
                frag += f'_{{{count}}}'
            if c:
                frag += _charge_tex(c)
            frags.append(frag)
            i = k
            continue
        # mhchem precipitate marker: a space followed by v
        if ch == 'v' and had_space and (i + 1 >= n or s[i + 1] in ' \t\r\n)],;}'):
            frags.append('↓')
            i += 1
            continue
        # Other symbol (Greek, condition text, etc.); a top-level plus separates
        # mixture components.
        frags.append(' + ' if ch == '+' else ('-' if ch == '−' else ch))
        i += 1
    return {'elements': elements, 'charge': charge, 'phases': phases, 'latex': ''.join(frags)}


def parse_formula(formula: str) -> Dict[str, Any]:
    raw = normalize_chem_input(formula)
    res = _parse_sequence(raw)
    return {
        'raw': raw, 'formula': raw, 'elements': res['elements'], 'charge': res['charge'],
        'phases': res['phases'], 'latex': res['latex'],
    }


def strip_coefficient(species: str) -> str:
    return re.sub(r'^\s*\d+(?:\.\d+)?\s*', '', species).strip()


def _starts_species(side: str, j: int) -> bool:
    rest = side[j:]
    if not rest:
        return False
    if _is_state_at(side, j):
        return False
    return bool(
        re.match(r'[A-Z0-9(\[·⋅.{^_]', rest)
        or re.match(r'e[-+−^]', rest)
        or re.match(r'h[νv]', rest)
    )


def split_side(side: str) -> List[str]:
    """Split one side of a reaction on '+' separators without splitting charges.

    A plus is a separator when the next non-space character starts a species
    (compact ``H2+O2`` and spaced ``H2 + O2`` both work; ``Fe2+ + Cl-`` keeps
    Fe2+ intact, and ``Fe3+ + e-`` keeps the electron as its own species).
    """
    side = str(side or '')
    out: List[str] = []
    buf = ''
    depth = 0
    n = len(side)
    i = 0
    while i < n:
        ch = side[i]
        if ch in '([{':
            depth += 1
        elif ch in ')]}':
            depth = max(0, depth - 1)
        if ch == '+' and depth == 0:
            j = i + 1
            while j < n and side[j].isspace():
                j += 1
            nxt = side[j] if j < n else ''
            prev = side[i - 1] if i > 0 else ''
            starts = _starts_species(side, j)
            if (starts and prev != '^') or (nxt == '' and prev.isspace()):
                if buf.strip():
                    out.append(buf.strip())
                buf = ''
                i += 1
                continue
        buf += ch
        i += 1
    if buf.strip():
        out.append(buf.strip())
    return out


def split_reaction(eq: str) -> Tuple[List[str], List[str], str, str]:
    s = normalize_chem_input(eq)
    m = re.match(r'^(.*?)\s*(<=>|<->|<--|-->|<=|=>|->|<-|⇌|⇄|→|←|↔|⇒|⇐|⟺|⟹)\s*(?:\[([^\]]*)\])?\s*(?:\[([^\]]*)\])?\s*(.*)$', s)
    if not m:
        raise ValueError('No reaction arrow found. Use e.g. "H2 + O2 -> H2O".')
    left, arrow, above, below, right = m.groups()
    reactants = [strip_coefficient(x) for x in split_side(left)]
    products = [strip_coefficient(x) for x in split_side(right)]
    if not reactants or not products:
        raise ValueError('Both sides of the reaction must contain at least one species.')
    return reactants, products, arrow, (above or '', below or '')


def _preferred_redox_balance(input_eq: str, parsed: List[Dict[str, Any]], n_r: int) -> List[List[Fraction]]:
    try:
        try:
            from . import oxidation as _oxidation
        except ImportError:  # pragma: no cover - direct module import
            import oxidation as _oxidation  # type: ignore
        candidate = _oxidation.half_reaction_candidate(input_eq)
        if not candidate:
            return []
        targets = [
            ('left' if idx < n_r else 'right', species_signature(p['elements'], p['charge']))
            for idx, p in enumerate(parsed)
        ]
        aligned = align_preferred(candidate, targets)
        return [aligned] if aligned is not None else []
    except Exception:  # noqa: BLE001
        return []


def balance_equation(input_eq: str) -> Dict[str, Any]:
    reactants, products, arrow, conditions = split_reaction(input_eq)
    species = reactants + products
    parsed = [parse_formula(x) for x in species]
    n_r = len(reactants)
    elements = sorted({k for p in parsed for k in p['elements']})
    charged = any(p['charge'] for p in parsed)
    keys = elements + (['charge'] if charged else [])
    if not keys:
        raise ValueError('Could not parse any elements from the reaction.')
    cols = len(species)
    matrix_int: List[List[int]] = []
    for el in elements:
        row = []
        for idx, p in enumerate(parsed):
            sign = -1 if idx < n_r else 1
            row.append(sign * int(p['elements'].get(el, 0)))
        matrix_int.append(row)
    if charged:
        matrix_int.append([(-1 if idx < n_r else 1) * int(p['charge']) for idx, p in enumerate(parsed)])
    preferred = _preferred_redox_balance(input_eq, parsed, n_r)
    chosen = choose_balance(matrix_int, max_alternatives=4, preferred=preferred)
    if not chosen.get('ok'):
        if chosen.get('code') == 'no_nullspace':
            raise ValueError('This reaction has no non-trivial balanced solution (no nullspace).')
        raise ValueError('No strictly positive integer coefficients found for this reaction.')
    ints = [int(v) for v in chosen['coefficients']]
    coefs = [str(v) for v in ints]

    def fmt(side_species, side_coefs):
        return ' + '.join((('' if str(c) == '1' else str(c)) + sp) for sp, c in zip(side_species, side_coefs))

    arrow_text = arrow + (f'[{conditions[0]}]' if (conditions[0] or conditions[1]) else '') + (f'[{conditions[1]}]' if conditions[1] else '')
    lhs = fmt(reactants, ints[:n_r])
    rhs = fmt(products, ints[n_r:])
    balanced = f'{lhs} {arrow_text} {rhs}'

    def equation_for(values: List[int]) -> str:
        return f"{fmt(reactants, values[:n_r])} {arrow_text} {fmt(products, values[n_r:])}"

    alternative_coefficients = [list(c) for c in chosen['alternatives']]
    alternative_equations = [equation_for(c) for c in alternative_coefficients]
    # Verification
    totals: Dict[str, int] = {}
    total_charge = 0
    for idx, (p, c) in enumerate(zip(parsed, ints)):
        sign = -1 if idx < n_r else 1
        for el, cnt in p['elements'].items():
            totals[el] = totals.get(el, 0) + sign * c * cnt
        total_charge += sign * c * p['charge']
    verified = all(v == 0 for v in totals.values()) and total_charge == 0
    # Canonical mhchem with explicit subscripts and caret charges, matching the
    # browser serialiser so every parser reads the same formula back.
    canon = [p['latex'] for p in parsed]

    def fmt_canon(side_coefs, offset):
        parts = []
        for j, c in enumerate(side_coefs):
            parts.append(('' if c == 1 else str(c)) + canon[offset + j])
        return ' + '.join(parts)

    latex = r'\ce{' + balanced + '}'
    canonical_latex = r'\ce{' + f'{fmt_canon(ints[:n_r], 0)} {arrow_text} {fmt_canon(ints[n_r:], n_r)}' + '}'
    steps = [
        {'rule': 'Assign coefficients', 'detail': 'Assign unknown coefficients x₁…xₙ to each species: ' + ', '.join(f'x{i+1}·{sp}' for i, sp in enumerate(species))},
        {'rule': 'Conservation equations', 'detail': 'Equate atoms of each element (and charge if ionic) on both sides.'},
        {'rule': 'Solve linear system', 'detail': 'Row-reduce the composition matrix and choose the smallest positive integer nullspace vector.'},
    ]
    if chosen['underdetermined']:
        if chosen['selection_rule'] == 'half-reaction-preference':
            detail = (
                f"The reaction is underdetermined ({chosen['degrees_of_freedom']} independent balances); "
                'the balance from the paired half-reactions was selected.'
            )
        else:
            detail = (
                f"The reaction is underdetermined ({chosen['degrees_of_freedom']} independent balances); "
                'the preferred stoichiometry has the smallest total number of formula units.'
            )
        steps.append({'rule': 'Underdetermined system', 'detail': detail})
        if alternative_equations:
            steps.append({'rule': 'Alternative balances', 'detail': '; '.join(alternative_equations)})
    steps.append({'rule': 'Divide by GCD', 'detail': 'Coefficients: ' + ', '.join(f'{sp}: {c}' for sp, c in zip(species, coefs))})
    return {
        'ok': True, 'tool': 'balance_chemical_equation', 'input': input_eq,
        'reactants': reactants, 'products': products, 'arrow': arrow, 'conditions': {'above': conditions[0], 'below': conditions[1]},
        'coefficients': ints, 'reactant_coefficients': ints[:n_r], 'product_coefficients': ints[n_r:],
        'equation': balanced, 'balanced': balanced, 'latex': latex, 'canonical_latex': canonical_latex,
        'elements': elements, 'charged': charged,
        'underdetermined': chosen['underdetermined'], 'degrees_of_freedom': chosen['degrees_of_freedom'],
        'alternatives': alternative_equations, 'alternative_coefficients': alternative_coefficients,
        'selection_rule': chosen['selection_rule'],
        'matrix': matrix_int, 'solution': coefs, 'verified': verified, 'steps': steps,
        'summary': f'Balanced equation: {balanced}',
    }

def electron_configuration(z: int) -> str:
    orbitals = [('1s',2),('2s',2),('2p',6),('3s',2),('3p',6),('4s',2),('3d',10),('4p',6),('5s',2),('4d',10),('5p',6),('6s',2),('4f',14),('5d',10),('6p',6),('7s',2),('5f',14),('6d',10),('7p',6)]
    rem = z
    parts = []
    for label, cap in orbitals:
        if rem <= 0:
            break
        n = min(cap, rem)
        parts.append(f'{label}{n if n > 1 else ""}')
        rem -= n
    return ' '.join(parts)


def lewis_dots(symbol: str) -> int:
    return VALENCE_MAIN.get(symbol, 0)


__all__ = ['parse_formula', 'parse_equation', 'balance_equation', 'normalize_chem_input', 'split_reaction',
           'ELEMENT_SYMBOLS', 'ATOMIC_NUMBER', 'ELEMENT_NAMES', 'electron_configuration', 'lewis_dots']
