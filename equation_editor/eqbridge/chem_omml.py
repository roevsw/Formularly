"""Chemistry notation (mhchem-style ``\\ce{...}``) to OMML.

Python counterpart of the browser pipeline
``app/js/core/latex.js`` -> ``app/js/core/chemistry.js`` ->
``app/js/core/omml.js``.  The same mhchem subset is parsed into the same
JSON node shapes and serialised to the same OMML structures, so Word and
PowerPoint packages produced by the Python service carry real typeset
chemistry: subscripts, superscript charges, reaction arrows with
conditions above/below, state labels and hydrate dots.

Notation conventions (matching the editor's chemistry parser):

* ``H2O``                      -> H with subscript 2
* ``Fe^2+`` / ``Fe^{2+}``      -> Fe with superscript 2+
* ``Fe2+``                     -> Fe with superscript 2+ (first atom, terminal sign)
* ``NH4+``                     -> N, H with subscript 4 and superscript +
* ``MnO4^-`` / ``MnO4-``       -> Mn, O with subscript 4 and superscript -
* ``SO4^2-`` / ``SO4^{2-}``    -> S, O with subscript 4 and superscript 2-
* ``2H2 + O2 -> 2H2O``         -> coefficient runs, upright symbols, arrow
* ``A ->[heat][400 K] B``      -> conditions above/below the arrow
* ``Ca(OH)2``                  -> group with subscript 2
* ``CuSO4·5H2O``               -> hydrate dot and multiplier
* ``BaSO4(s)``                 -> state label as normal text

The public entry points are :func:`chem_to_omml_nodes`,
:func:`chem_to_omml` and :func:`chem_nodes`.  ``latex_simple.py`` calls the
first one for ``\\ce``/``\\pu``; ``ast_bridge.py`` calls it when a chemistry
node arrives as plain text.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

from lxml import etree

from . import omml as O

# ---------------------------------------------------------------------------
# Element symbols (Z = 1..118), same table as app/js/core/chemistry.js
# ---------------------------------------------------------------------------
ELEMENT_SYMBOLS = [
    'H', 'He', 'Li', 'Be', 'B', 'C', 'N', 'O', 'F', 'Ne', 'Na', 'Mg', 'Al', 'Si', 'P', 'S', 'Cl', 'Ar', 'K', 'Ca',
    'Sc', 'Ti', 'V', 'Cr', 'Mn', 'Fe', 'Co', 'Ni', 'Cu', 'Zn', 'Ga', 'Ge', 'As', 'Se', 'Br', 'Kr', 'Rb', 'Sr', 'Y', 'Zr',
    'Nb', 'Mo', 'Tc', 'Ru', 'Rh', 'Pd', 'Ag', 'Cd', 'In', 'Sn', 'Sb', 'Te', 'I', 'Xe', 'Cs', 'Ba', 'La', 'Ce', 'Pr', 'Nd',
    'Pm', 'Sm', 'Eu', 'Gd', 'Tb', 'Dy', 'Ho', 'Er', 'Tm', 'Yb', 'Lu', 'Hf', 'Ta', 'W', 'Re', 'Os', 'Ir', 'Pt', 'Au', 'Hg',
    'Tl', 'Pb', 'Bi', 'Po', 'At', 'Rn', 'Fr', 'Ra', 'Ac', 'Th', 'Pa', 'U', 'Np', 'Pu', 'Am', 'Cm', 'Bk', 'Cf', 'Es', 'Fm',
    'Md', 'No', 'Lr', 'Rf', 'Db', 'Sg', 'Bh', 'Hs', 'Mt', 'Ds', 'Rg', 'Cn', 'Nh', 'Fl', 'Mc', 'Lv', 'Ts', 'Og',
]
ELEMENT_SET = frozenset(ELEMENT_SYMBOLS)

# ---------------------------------------------------------------------------
# Normalisation (mirrors normalizeChemInput in app/js/core/chemistry.js)
# ---------------------------------------------------------------------------
_SUBSCRIPT_MAP = {ord(c): d for c, d in zip('₀₁₂₃₄₅₆₇₈₉₊₋', '0123456789+-')}
_SUPERSCRIPT_MAP = {ord(c): d for c, d in zip('⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻', '0123456789+−')}
_SUP_RUN_RE = re.compile('[⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻]+')
_SUB_RUN_RE = re.compile('[₀₁₂₃₄₅₆₇₈₉₊₋]+')

_NORMALIZE_REPLACEMENTS = [
    (r'\\leftarrow', '←'),
    (r'\\rightarrow', '→'),
    (r'\\leftrightarrow', '↔'),
    (r'\\rightleftharpoons', '⇌'),
    (r'\\leftrightharpoons', '⇌'),
    (r'\\Longleftrightarrow', '⟺'),
    (r'\\Longrightarrow', '⟹'),
    (r'\\Rightarrow', '⇒'),
    (r'\\Leftarrow', '⇐'),
    (r'\\longrightarrow', '⟶'),
    (r'\\longleftarrow', '⟵'),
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
    (r'\\mathrm\{([^{}]*)\}', r'\1'),
    (r'\\text\{([^{}]*)\}', r'\1'),
    (r'\\mathbf\{([^{}]*)\}', r'\1'),
    (r'\\mathit\{([^{}]*)\}', r'\1'),
    (r'\\bar\{([^{}]*)\}', '\\1\u0304'),
    (r'\\nu\b', 'ν'),
    (r'\\hbar', 'ℏ'),
    (r'\\quad|\\qquad', ' '),
    (r'\\[,;:! ]', ' '),
    (r'\\ce\s*\{([^{}]*)\}', r'\1'),
    (r'\\pu\s*\{([^{}]*)\}', r'\1'),
]

ARROW_PATTERN = r'(<=>|<->|<--|-->|<=|=>|->|<-|⟶|⟵|⇌|⇄|→|←|↔|⇒|⇐|⟺|⟹)'
ARROW_RE = re.compile(ARROW_PATTERN)

ARROW_KINDS = {
    '<=>': 'equilibrium', '⇌': 'equilibrium', '⇄': 'equilibrium',
    '<->': 'leftrightarrow', '↔': 'leftrightarrow',
    '<--': 'leftarrow', '<-': 'leftarrow', '←': 'leftarrow',
    '=>': 'Rightarrow', '⇒': 'Rightarrow',
    '<=': 'Leftarrow', '⇐': 'Leftarrow',
    '-->': 'longrightarrow', '⟶': 'longrightarrow',
    '⟵': 'longleftarrow',
    '⟺': 'Leftrightarrow',
    '⟹': 'Longrightarrow',
}

ARROW_CHARS = {
    'rightarrow': '→', 'leftarrow': '←', 'leftrightarrow': '↔',
    'Rightarrow': '⇒', 'Leftarrow': '⇐', 'Leftrightarrow': '⇔',
    'mapsto': '↦', 'rightharpoonup': '⇀', 'leftharpoonup': '↼',
    'equilibrium': '⇌', 'longrightarrow': '⟶', 'longleftarrow': '⟵',
    'longleftrightarrow': '⟷', 'longequal': '=',
}

_STATE_RE = re.compile(r'\((s|l|g|aq|cr|am)\)')
_CARET_CHARGE_PATTERNS = (
    re.compile(r'\^\{\s*(\d*)\s*([+\-−])\s*\}'),        # ^{2+}, ^{-}
    re.compile(r'\^\s*\{?\s*(\d+)\s*\}?\s*([+\-−])'),    # ^2+, ^{2}+
    re.compile(r'\^\s*([+\-−])'),                         # ^+, ^-
)


def fold_unicode_scripts(text: str) -> str:
    """Turn Unicode sub/superscript runs into mhchem-compatible notation."""
    s = str(text or '')

    def sup(m: re.Match) -> str:
        inner = ''.join(_SUPERSCRIPT_MAP[ord(c)] for c in m.group(0))
        return '^{' + inner + '}'

    def sub(m: re.Match) -> str:
        return m.group(0).translate(_SUBSCRIPT_MAP)
    s = _SUP_RUN_RE.sub(sup, s)
    s = _SUB_RUN_RE.sub(sub, s)
    return s


def normalize_chem_input(text: str) -> str:
    """Normalise a ``\\ce{...}`` payload the way the editor does."""
    s = str(text or '').strip()
    s = re.sub(r'^\\ce\s*\{([\s\S]*)\}$', lambda m: m.group(1), s)
    s = re.sub(r'^\\pu\s*\{([\s\S]*)\}$', lambda m: m.group(1), s)
    s = fold_unicode_scripts(s)
    for pat, rep in _NORMALIZE_REPLACEMENTS:
        s = re.sub(pat, rep, s)
    s = s.replace('{', '').replace('}', '')
    s = re.sub(r'\s+', ' ', s).strip()
    return s


# ---------------------------------------------------------------------------
# AST node constructors (same shapes as app/js/core/ast.js)
# ---------------------------------------------------------------------------
def _char(value: str, role: str = 'chem') -> Dict[str, Any]:
    return {'type': 'char', 'value': value, 'role': role}


def _text(value: str, role: str = 'chem-state') -> Dict[str, Any]:
    return {'type': 'text', 'text': value, 'role': role}


def _number_nodes(value: Any) -> List[Dict[str, Any]]:
    return [_char(c, 'number') for c in str(value)]


def _element_chars(sym: str) -> List[Dict[str, Any]]:
    return [_char(c, 'chem') for c in sym]


def _scripts(base: List[Dict[str, Any]], sub: Optional[List[Dict[str, Any]]] = None,
             sup: Optional[List[Dict[str, Any]]] = None, **props: Any) -> Dict[str, Any]:
    p: Dict[str, Any] = {}
    if sub:
        p['hasSub'] = True
    if sup:
        p['hasSup'] = True
    p.update({k: v for k, v in props.items() if v is not None})
    return {'type': 'template', 'template': 'scripts',
            'slots': [list(base or []), list(sub or []), list(sup or [])],
            'props': p}


def charge_nodes(charge: int) -> List[Dict[str, Any]]:
    sign = '+' if charge > 0 else '−'
    mag = abs(charge)
    if mag <= 1:
        return [_char(sign, 'chem')]
    return _number_nodes(mag) + [_char(sign, 'chem')]


def _attach_superscript(nodes: List[Dict[str, Any]], sup_nodes: List[Dict[str, Any]]) -> None:
    """Attach a superscript to the last node, flattening ``sSub`` into ``sSubSup``."""
    if not nodes:
        nodes.extend(sup_nodes)
        return
    last = nodes[-1]
    if (isinstance(last, dict) and last.get('type') == 'template' and last.get('template') == 'scripts'
            and not (last.get('props') or {}).get('pre')):
        slots = last.get('slots') or [[], [], []]
        existing_sup = slots[2] if len(slots) > 2 else []
        if not existing_sup:
            base = slots[0] if len(slots) > 0 else []
            sub = slots[1] if len(slots) > 1 else []
            props = {k: v for k, v in (last.get('props') or {}).items() if k not in ('hasSub', 'hasSup')}
            nodes[-1] = _scripts(base, sub, sup_nodes, **props)
            return
    nodes[-1] = _scripts([last], None, sup_nodes)


# ---------------------------------------------------------------------------
# Formula / equation parsing
# ---------------------------------------------------------------------------
def _read_digits(s: str, i: int) -> Tuple[Optional[int], int]:
    j = i
    while j < len(s) and s[j].isdigit():
        j += 1
    if j == i:
        return None, i
    return int(s[i:j]), j


def _read_caret_charge(s: str, i: int) -> Optional[Tuple[int, int]]:
    """Read ``^2+`` / ``^{2+}`` / ``^-`` at ``i``; returns ``(charge, next_i)``."""
    if i >= len(s) or s[i] != '^':
        return None
    for pat in _CARET_CHARGE_PATTERNS:
        m = pat.match(s, i)
        if not m:
            continue
        groups = m.groups()
        if len(groups) == 1:
            sign_ch = groups[0]
            mag = 1
        else:
            digits, sign_ch = groups[0], groups[1]
            mag = int(digits) if digits else 1
        return (mag if sign_ch == '+' else -mag), m.end()
    return None


def _read_bracket(s: str, i: int) -> Tuple[Optional[str], int]:
    """Read a ``[...]`` arrow condition at ``i`` (nested brackets allowed)."""
    if i >= len(s) or s[i] != '[':
        return None, i
    depth = 0
    j = i + 1
    out: List[str] = []
    while j < len(s):
        c = s[j]
        if c == '[':
            depth += 1
        elif c == ']':
            if depth == 0:
                return ''.join(out), j + 1
            depth -= 1
        out.append(c)
        j += 1
    return ''.join(out), j


class _FormulaParser:
    """One chemical species (or mixture) -> display nodes + composition."""

    def __init__(self, source: str):
        self.s = normalize_chem_input(source)
        self.i = 0
        self.nodes: List[Dict[str, Any]] = []
        self.elements: Dict[str, int] = {}
        self.charge = 0

    def parse(self) -> Dict[str, Any]:
        s = self.s
        n = len(s)
        nodes = self.nodes
        elements = self.elements
        while self.i < n:
            i = self.i
            ch = s[i]
            if ch.isspace():
                self.i = i + 1
                continue
            # State labels: (s), (l), (g), (aq), (cr), (am)
            m = _STATE_RE.match(s, i)
            if m:
                nodes.append(_text(m.group(0), 'chem-state'))
                self.i = m.end()
                continue
            # Hydrate / adduct dot: CuSO4·5H2O
            if ch in '·.⋅':
                nodes.append(_char('·', 'symbol'))
                i += 1
                mult, j = _read_digits(s, i)
                mult = mult if mult is not None else 1
                i = j
                k = i
                depth = 0
                while k < n:
                    cc = s[k]
                    if cc in '([':
                        depth += 1
                    elif cc in ')]':
                        depth = max(0, depth - 1)
                    elif depth == 0 and cc in '·.⋅':
                        break
                    k += 1
                comp = s[i:k]
                if comp:
                    sub = parse_formula_nodes(comp)
                    for el, cnt in sub['elements'].items():
                        elements[el] = elements.get(el, 0) + cnt * mult
                    self.charge += sub['charge'] * mult
                    if mult != 1:
                        nodes.extend(_number_nodes(mult))
                    nodes.extend(sub['nodes'])
                self.i = k
                continue
            # Leading coefficient or standalone signed number
            if ch.isdigit():
                num, j = _read_digits(s, i)
                if j < n and s[j] in '+-−':
                    sign = 1 if s[j] == '+' else -1
                    self.charge += num * sign
                    if num != 1:
                        nodes.extend(_number_nodes(num))
                    nodes.append(_char('+' if sign > 0 else '−', 'chem'))
                    self.i = j + 1
                    continue
                nodes.extend(_number_nodes(num))
                self.i = j
                continue
            # Explicit charge on the previous atom/group, or isotope prescript
            if ch == '^':
                handled = False
                if nodes:
                    c = _read_caret_charge(s, i)
                    if c is not None:
                        val, j = c
                        self.charge += val
                        _attach_superscript(nodes, charge_nodes(val))
                        self.i = j
                        handled = True
                if handled:
                    continue
                m = re.match(r'\^\{?(\d+)\}?', s[i:])
                if m:
                    mass = m.group(1)
                    j = i + m.end()
                    atomic = None
                    if j < n and s[j] == '_':
                        j += 1
                        m2 = re.match(r'\{?(\d+)\}?', s[j:])
                        if m2:
                            atomic = m2.group(1)
                            j += m2.end()
                    em = re.match(r'[A-Z][a-z]?', s[j:])
                    if em:
                        sym = em.group(0)
                        if len(sym) == 2 and sym not in ELEMENT_SET:
                            sym = sym[0]
                        j += len(sym)
                        elements[sym] = elements.get(sym, 0) + 1
                        nodes.append(_scripts(_element_chars(sym),
                                              _number_nodes(atomic) if atomic else [],
                                              _number_nodes(mass),
                                              pre=True, hasSub=bool(atomic), hasSup=True))
                        self.i = j
                        continue
                c = _read_caret_charge(s, i)
                if c is not None:
                    val, j = c
                    self.charge += val
                    if nodes:
                        _attach_superscript(nodes, charge_nodes(val))
                    else:
                        nodes.extend(charge_nodes(val))
                    self.i = j
                    continue
                # mhchem gas-evolution marker: a caret that is not a charge/isotope.
                nodes.append(_char('↑', 'symbol'))
                self.i = i + 1
                continue
            # Parenthesised / bracketed group
            if ch in '([':
                close = ')' if ch == '(' else ']'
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
                    j += 1
                    mult = 1
                    sup_charge: Optional[int] = None
                    c = _read_caret_charge(s, j)
                    if c is not None:
                        sup_charge, j = c
                    else:
                        num, j2 = _read_digits(s, j)
                        if num is not None:
                            j = j2
                            mult = num if num != 0 else 1
                        if j < n and s[j] in '+-−':
                            sup_charge = 1 if s[j] == '+' else -1
                            j += 1
                    sub_res = parse_formula_nodes(inner)
                    for el, cnt in sub_res['elements'].items():
                        elements[el] = elements.get(el, 0) + cnt * mult
                    self.charge += sub_res['charge'] * mult
                    if sup_charge is not None:
                        self.charge += sup_charge
                    base = [_char(ch, 'open')] + sub_res['nodes'] + [_char(close, 'close')]
                    if sup_charge is not None:
                        nodes.append(_scripts(base, _number_nodes(mult) if mult != 1 else None,
                                              charge_nodes(sup_charge)))
                    elif mult != 1:
                        nodes.append(_scripts(base, _number_nodes(mult), None))
                    else:
                        nodes.extend(base)
                    self.i = j
                    continue
            # Element symbol
            em = re.match(r'[A-Z][a-z]?', s[i:])
            if em:
                sym = em.group(0)
                if len(sym) == 2 and sym not in ELEMENT_SET:
                    sym = sym[0]
                j = i + len(sym)
                c = _read_caret_charge(s, j)
                if c is not None:
                    val, j = c
                    self.charge += val
                    elements[sym] = elements.get(sym, 0) + 1
                    nodes.append(_scripts(_element_chars(sym), None, charge_nodes(val)))
                    self.i = j
                    continue
                num, j2 = _read_digits(s, j)
                follow = j2 < n and s[j2] in '+-−'
                terminal = follow and (j2 + 1 >= n or s[j2 + 1] in ' \t,;)]·.' or bool(_STATE_RE.match(s, j2 + 1)))
                if num is not None:
                    if not nodes and terminal:
                        # First atom followed by a terminal sign: Fe2+ -> Fe^2+
                        sign = 1 if s[j2] == '+' else -1
                        self.charge += num * sign
                        elements[sym] = elements.get(sym, 0) + 1
                        nodes.append(_scripts(_element_chars(sym), None, charge_nodes(num * sign)))
                        self.i = j2 + 1
                        continue
                    count = 1 if num == 0 else num
                    elements[sym] = elements.get(sym, 0) + count
                    if count != 1:
                        nodes.append(_scripts(_element_chars(sym), _number_nodes(count)))
                    else:
                        nodes.extend(_element_chars(sym))
                    self.i = j2
                    if follow and terminal:
                        sign = 1 if s[j2] == '+' else -1
                        self.charge += sign
                        _attach_superscript(nodes, charge_nodes(sign))
                        self.i = j2 + 1
                    continue
                elements[sym] = elements.get(sym, 0) + 1
                nodes.extend(_element_chars(sym))
                self.i = j2
                if terminal:
                    # Terminal sign after an unnumbered atom is a charge (Na+, Cl-);
                    # a sign between atoms is a bond dash or a separator (HOOC-COOH).
                    sign = 1 if s[j2] == '+' else -1
                    self.charge += sign
                    _attach_superscript(nodes, charge_nodes(sign))
                    self.i = j2 + 1
                continue
            # mhchem precipitate marker: a standalone "v"
            if ch == 'v' and (i == 0 or s[i - 1].isspace()) and (i + 1 >= n or s[i + 1].isspace()):
                nodes.append(_char('↓', 'symbol'))
                self.i = i + 1
                continue
            # Electron and photon tokens
            if s.startswith(('e-', 'e−'), i):
                self.charge -= 1
                nodes.append(_scripts([_char('e', 'chem')], None, [_char('−', 'chem')]))
                self.i = i + 2
                continue
            if s.startswith('e+', i):
                self.charge += 1
                nodes.append(_scripts([_char('e', 'chem')], None, [_char('+', 'chem')]))
                self.i = i + 2
                continue
            if s.startswith(('hν', 'hv'), i):
                nodes.append(_char('h', 'chem'))
                nodes.append(_char('ν', 'chem'))
                self.i = i + 2
                continue
            nodes.append(_char(ch, 'symbol'))
            self.i = i + 1
        return {'nodes': self.nodes, 'elements': self.elements, 'charge': self.charge,
                'raw': self.s, 'formula': self.s}


def parse_formula_nodes(raw: str) -> Dict[str, Any]:
    """Parse one formula/mixture into ``{nodes, elements, charge}``."""
    return _FormulaParser(raw).parse()


def split_plus(text: str) -> List[str]:
    """Split a reaction side on ``+`` separators, keeping ionic charges intact."""
    parts: List[str] = []
    cur: List[str] = []
    depth = 0
    for i, ch in enumerate(text):
        if ch in '([{':
            depth += 1
        elif ch in ')]}':
            depth = max(0, depth - 1)
        if ch == '+' and depth == 0:
            prev = text[i - 1] if i > 0 else ''
            nxt = text[i + 1] if i + 1 < len(text) else ''
            if prev and not prev.isspace():
                # A sign right after a caret, or directly before a state label, is a charge: Ag^+(aq), Ag+(aq).
                if prev == '^' or _STATE_RE.match(text, i + 1):
                    cur.append(ch)
                    continue
                if nxt == '' or nxt.isspace() or nxt in ')]},;':
                    cur.append(ch)      # charge plus: Fe2+, NH4+, Cl-
                    continue
                if nxt in '+-−':
                    cur.append(ch)
                    continue
                if nxt in '([·' or nxt.isupper() or nxt.isdigit():
                    if ''.join(cur).strip():
                        parts.append(''.join(cur).strip())
                    cur = []
                    continue
                # e.g. H2+e- compact electron term
                if ''.join(cur).strip():
                    parts.append(''.join(cur).strip())
                cur = []
                continue
            if ''.join(cur).strip():
                parts.append(''.join(cur).strip())
            cur = []
            continue
        cur.append(ch)
    if ''.join(cur).strip():
        parts.append(''.join(cur).strip())
    return parts


def _append_side(nodes: List[Dict[str, Any]], text: str) -> None:
    t = text.strip()
    if not t:
        return
    for idx, part in enumerate(split_plus(t)):
        if idx > 0:
            nodes.append(_char('+', 'operator'))
        res = parse_formula_nodes(part)
        nodes.extend(res['nodes'])


def arrow_kind(token: str) -> str:
    return ARROW_KINDS.get(token, 'rightarrow')


def parse_equation_nodes(raw: str) -> Dict[str, Any]:
    """Parse a reaction equation into ``{type, children, raw}`` (browser node shapes)."""
    s = str(raw or '').strip()
    s = re.sub(r'^\\ce\{([\s\S]*)\}$', lambda m: m.group(1), s)
    s = re.sub(r'^\\pu\{([\s\S]*)\}$', lambda m: m.group(1), s)
    s = normalize_chem_input(s)
    nodes: List[Dict[str, Any]] = []
    pos = 0
    search_from = 0
    while True:
        m = ARROW_RE.search(s, search_from)
        if not m:
            break
        _append_side(nodes, s[pos:m.start()])
        j = m.end()
        above = below = None
        content, j2 = _read_bracket(s, j)
        if content is not None:
            above = content
            j = j2
            content2, j3 = _read_bracket(s, j)
            if content2 is not None:
                below = content2
                j = j3
        above_nodes = parse_formula_nodes(above)['nodes'] if above is not None else []
        below_nodes = parse_formula_nodes(below)['nodes'] if below is not None else []
        nodes.append({'type': 'template', 'template': 'arrow',
                      'slots': [above_nodes, below_nodes],
                      'props': {'kind': arrow_kind(m.group(0))}})
        pos = j
        search_from = j
    _append_side(nodes, s[pos:])
    return {'type': 'row', 'children': nodes, 'raw': s}


def has_arrow(raw: str) -> bool:
    s = str(raw or '').strip()
    s = re.sub(r'^\\(?:ce|pu)\s*\{([\s\S]*)\}$', lambda m: m.group(1), s)
    return bool(ARROW_RE.search(normalize_chem_input(s)))


def chem_nodes(payload: str) -> List[Dict[str, Any]]:
    """Return display nodes for a chemistry payload (``\\ce``/``\\pu`` content)."""
    if has_arrow(payload):
        return parse_equation_nodes(payload)['children']
    return parse_formula_nodes(payload)['nodes']


# ---------------------------------------------------------------------------
# Nodes -> OMML (mirrors serialisation in app/js/core/omml.js)
# ---------------------------------------------------------------------------
def _slot(nodes: Any) -> List[Dict[str, Any]]:
    return list(nodes or []) if isinstance(nodes, list) else []


def _arrow_to_omml(node: Dict[str, Any]) -> List[etree._Element]:
    slots = node.get('slots') or []
    above = nodes_to_omml(_slot(slots[0] if len(slots) > 0 else []))
    below = nodes_to_omml(_slot(slots[1] if len(slots) > 1 else []))
    kind = (node.get('props') or {}).get('kind') or 'rightarrow'
    chr_ = ARROW_CHARS.get(kind, '→')
    core: List[etree._Element] = [O.mr(chr_, sty='p')]
    if below:
        core = [O.lim_low(core, below)]
    if above:
        core = [O.lim_upp(core, above)]
    return core


def node_to_omml(node: Optional[Dict[str, Any]]) -> List[etree._Element]:
    """Convert one chemistry display node to OMML elements."""
    if not isinstance(node, dict):
        return []
    t = node.get('type')
    if t == 'char':
        value = node.get('value') or ''
        if not value:
            return []
        return [O.mr(value, sty='p')]
    if t == 'text':
        return [O.mtext(node.get('text') or '')]
    if t == 'row':
        return nodes_to_omml(node.get('children') or [])
    if t == 'arrow':
        return _arrow_to_omml(node)
    if t == 'template':
        name = node.get('template')
        if name == 'arrow':
            return _arrow_to_omml(node)
        if name == 'scripts':
            slots = node.get('slots') or []
            base = nodes_to_omml(_slot(slots[0] if len(slots) > 0 else []))
            sub = nodes_to_omml(_slot(slots[1] if len(slots) > 1 else []))
            sup = nodes_to_omml(_slot(slots[2] if len(slots) > 2 else []))
            props = node.get('props') or {}
            if props.get('pre'):
                return [O.s_pre(sub, sup, base)]
            if sub and sup:
                return [O.s_sub_sup(base, sub, sup)]
            if sub:
                return [O.s_sub(base, sub)]
            if sup:
                return [O.s_sup(base, sup)]
            return base
        if name in ('chem-formula', 'chem-equation'):
            slots = node.get('slots') or [[]]
            return nodes_to_omml(_slot(slots[0] if slots else []))
        # Unknown template: flatten its slots in order.
        out: List[etree._Element] = []
        for s in node.get('slots') or []:
            out.extend(nodes_to_omml(_slot(s)))
        return out
    return []


def nodes_to_omml(nodes: Any) -> List[etree._Element]:
    out: List[etree._Element] = []
    for n in nodes or []:
        out.extend(node_to_omml(n))
    return out


def chem_to_omml_nodes(payload: str) -> List[etree._Element]:
    """OMML elements for a ``\\ce{...}`` / ``\\pu{...}`` payload."""
    return nodes_to_omml(chem_nodes(payload))


def chem_to_omml(payload: str, *, display: bool = False) -> etree._Element:
    """An ``m:oMath`` (or ``m:oMathPara`` when ``display``) for a payload."""
    om = O.o_math(*chem_to_omml_nodes(payload))
    if display:
        return O.o_math_para(om, jc='center')
    return om


def plain_text_to_chem_nodes(text: str) -> List[Dict[str, Any]]:
    """Parse a flat text chemistry string (Unicode subscripts allowed)."""
    return chem_nodes(fold_unicode_scripts(str(text or '')))


__all__ = [
    'chem_nodes', 'chem_to_omml', 'chem_to_omml_nodes', 'nodes_to_omml',
    'node_to_omml', 'parse_formula_nodes', 'parse_equation_nodes',
    'normalize_chem_input', 'fold_unicode_scripts', 'split_plus',
    'has_arrow', 'arrow_kind', 'charge_nodes', 'plain_text_to_chem_nodes',
    'ARROW_RE', 'ARROW_CHARS', 'ELEMENT_SYMBOLS',
]
