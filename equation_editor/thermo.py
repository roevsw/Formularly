"""Chemical thermodynamics, equilibrium and electrochemistry calculations.

Pure standard-library implementation for the Formularly calculator, MCP server
and document tools.  The module is self-contained: formula and reaction parsing,
exact integer balancing, equilibrium (Kc/Kp, reaction quotient, ICE tables,
van't Hoff), thermochemistry (formation data, Hess's law, calorimetry, Gibbs
energy), and electrochemistry (standard potentials, cell notation, Nernst
equation, Faraday electrolysis).

Data live in ``data/thermo.json`` and are shared with the browser module
``app/js/core/thermo.js``.  Every public function returns a JSON-serialisable
dictionary with ``ok``, ``tool``, ``steps`` (worked steps) and ``summary``;
invalid input raises :class:`ThermoError` (a ``ValueError`` subclass).

Conventions
-----------
* Standard state: 298.15 K, 1 bar; aqueous ions at unit activity with
  Delta_f H°, Delta_f G° and S° of H+(aq) defined as zero.
* ``dHf``/``dGf`` are in kJ/mol and ``S`` in J/(mol*K).
* Thermodynamic ``K`` from standard Gibbs energy uses activities (Kp for
  gases with pressures in bar).  ``Kp = Kc (RT)^delta_n`` uses
  R = 0.082057366080960 L*atm/(mol*K) by default, so Kp is expressed in atm.
* ICE calculations use concentrations in mol/L (Kc).
"""
from __future__ import annotations

import json
import math
import re
from fractions import Fraction
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

try:  # package import, or standalone import with equation_editor/ on sys.path
    from .resources import resource_candidates
except ImportError:  # pragma: no cover - source-tree script import
    from resources import resource_candidates

try:  # package import
    from .balance_core import align_preferred, choose_balance, species_signature
except ImportError:  # pragma: no cover - direct module import
    from balance_core import align_preferred, choose_balance, species_signature

__all__ = [
    "ThermoError", "THERMO_DATA", "CONSTANTS", "ELEMENT_SYMBOLS",
    "parse_formula", "parse_reaction", "balance_reaction", "species_data",
    "equilibrium_expression", "kp_from_kc", "kc_from_kp", "reaction_quotient",
    "equilibrium_direction", "solve_ice", "solve_coupled_equilibria", "van_t_hoff",
    "reaction_enthalpy", "reaction_entropy", "reaction_gibbs",
    "gibbs_from_delta_h_delta_s", "equilibrium_constant_from_thermo",
    "delta_g_from_k", "hess_law", "calorimetry", "reaction_calorimetry",
    "standard_potential", "cell_potential", "cell_from_notation", "nernst",
    "delta_g_from_e", "faraday", "electrolysis", "reaction_latex",
]

T_STD = 298.15

ELEMENT_SYMBOLS = [
    'H', 'He', 'Li', 'Be', 'B', 'C', 'N', 'O', 'F', 'Ne', 'Na', 'Mg', 'Al', 'Si', 'P', 'S', 'Cl', 'Ar', 'K', 'Ca',
    'Sc', 'Ti', 'V', 'Cr', 'Mn', 'Fe', 'Co', 'Ni', 'Cu', 'Zn', 'Ga', 'Ge', 'As', 'Se', 'Br', 'Kr', 'Rb', 'Sr', 'Y', 'Zr',
    'Nb', 'Mo', 'Tc', 'Ru', 'Rh', 'Pd', 'Ag', 'Cd', 'In', 'Sn', 'Sb', 'Te', 'I', 'Xe', 'Cs', 'Ba', 'La', 'Ce', 'Pr', 'Nd',
    'Pm', 'Sm', 'Eu', 'Gd', 'Tb', 'Dy', 'Ho', 'Er', 'Tm', 'Yb', 'Lu', 'Hf', 'Ta', 'W', 'Re', 'Os', 'Ir', 'Pt', 'Au', 'Hg',
    'Tl', 'Pb', 'Bi', 'Po', 'At', 'Rn', 'Fr', 'Ra', 'Ac', 'Th', 'Pa', 'U', 'Np', 'Pu', 'Am', 'Cm', 'Bk', 'Cf', 'Es', 'Fm',
    'Md', 'No', 'Lr', 'Rf', 'Db', 'Sg', 'Bh', 'Hs', 'Mt', 'Ds', 'Rg', 'Cn', 'Nh', 'Fl', 'Mc', 'Lv', 'Ts', 'Og',
]
ELEMENTS = set(ELEMENT_SYMBOLS)


class ThermoError(ValueError):
    """Raised when a chemistry input cannot be parsed or evaluated."""


# ---------------------------------------------------------------------------
# Data loading
# ---------------------------------------------------------------------------

def _data_file() -> Path:
    here = Path(__file__).resolve().parent
    candidates = [here.parent / "data" / "thermo.json", here / "thermo.json"]
    candidates.extend(resource_candidates("data/thermo.json"))
    for path in candidates:
        if path.is_file():
            return path
    raise ThermoError("Thermodynamic data file data/thermo.json was not found.")


with open(_data_file(), "r", encoding="utf-8") as _fh:
    THERMO_DATA: Dict[str, Any] = json.load(_fh)

CONSTANTS: Dict[str, float] = THERMO_DATA["constants"]
R_GAS = float(CONSTANTS["R_J_per_mol_K"])
R_ATM = float(CONSTANTS["R_L_atm_per_mol_K"])
R_BAR = float(CONSTANTS["R_L_bar_per_mol_K"])
FARADAY = float(CONSTANTS["F_C_per_mol"])
T_STD = float(CONSTANTS["T_standard_K"])

_SPECIES: List[Dict[str, Any]] = list(THERMO_DATA["species"])
_BY_SIG: Dict[Tuple[Any, ...], List[Dict[str, Any]]] = {}
_BY_NAME: Dict[str, List[Dict[str, Any]]] = {}
_POTENTIALS: List[Dict[str, Any]] = list(THERMO_DATA["reductionPotentials"])
_CP_TABLE: List[Dict[str, Any]] = list(THERMO_DATA["specificHeats"])


def _sig_of_elements(elements: Dict[str, int], charge: int) -> Tuple[Any, ...]:
    return (tuple(sorted((k, int(v)) for k, v in elements.items() if v)), int(charge))


# ---------------------------------------------------------------------------
# Input normalisation and formula parsing
# ---------------------------------------------------------------------------

_SUPERSCRIPT = {"⁰": "0", "¹": "1", "²": "2", "³": "3", "⁴": "4", "⁵": "5",
                "⁶": "6", "⁷": "7", "⁸": "8", "⁹": "9", "⁺": "+", "⁻": "-"}
_SUBSCRIPT = {"₀": "0", "₁": "1", "₂": "2", "₃": "3", "₄": "4", "₅": "5",
              "₆": "6", "₇": "7", "₈": "8", "₉": "9"}

_ARROW_TOKENS = ["<=>", "<->", "<--", "-->", "<=>", "<=", "=>", "->", "<-",
                 "⇌", "⇄", "→", "←", "↔", "⇒", "⇐", "⟺", "⟹", "⟶", "⟵"]


def _normalize_unicode_scripts(text: str) -> str:
    out: List[str] = []
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch in _SUPERSCRIPT:
            j = i
            buf = []
            while j < n and text[j] in _SUPERSCRIPT:
                buf.append(_SUPERSCRIPT[text[j]])
                j += 1
            out.append("^" + "".join(buf))
            i = j
            continue
        if ch in _SUBSCRIPT:
            j = i
            while j < n and text[j] in _SUBSCRIPT:
                out.append(_SUBSCRIPT[text[j]])
                j += 1
            i = j
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def normalize_chem_input(text: str) -> str:
    """Normalise LaTeX / Unicode chemistry notation to a plain string."""
    s = str(text if text is not None else "").strip()
    s = s.strip("$").strip()
    s = re.sub(r"^\\ce\s*\{([\s\S]*)\}$", r"\1", s)
    s = re.sub(r"^\\pu\s*\{([\s\S]*)\}$", r"\1", s)
    repl = [
        (r"\\rightleftharpoons|\\leftrightharpoons", "⇌"),
        (r"\\longleftrightarrow", "↔"),
        (r"\\longrightarrow", "→"),
        (r"\\longleftarrow", "←"),
        (r"\\leftrightarrow", "↔"),
        (r"\\leftarrow", "←"),
        (r"\\rightarrow", "→"),
        (r"\\Longrightarrow", "⇒"),
        (r"\\Longleftarrow", "⇐"),
        (r"\\Longleftrightarrow", "⇔"),
        (r"\\Rightarrow", "⇒"),
        (r"\\Leftarrow", "⇐"),
        (r"\\Leftrightarrow", "⇔"),
        (r"\\to\b", "→"),
        (r"\\gets\b", "←"),
        (r"\\uparrow", "↑"),
        (r"\\downarrow", "↓"),
        (r"\\Delta", "Δ"),
        (r"\\delta", "δ"),
        (r"\\alpha", "α"),
        (r"\\beta", "β"),
        (r"\\gamma", "γ"),
        (r"\\degree|\\circ", "°"),
        (r"\\pm", "±"),
        (r"\\cdot|\\cdots|\\ldots", "·"),
        (r"\\mathrm\{([^{}]*)\}", r"\1"),
        (r"\\text\{([^{}]*)\}", r"\1"),
        (r"\\mathbf\{([^{}]*)\}", r"\1"),
        (r"\\mathit\{([^{}]*)\}", r"\1"),
        (r"\\quad|\\qquad", " "),
        (r"\\[,;:! ]", " "),
    ]
    for pat, rep in repl:
        s = re.sub(pat, rep, s)
    s = s.replace("−", "-")  # U+2212 minus sign
    s = s.replace("–", "-")
    s = _normalize_unicode_scripts(s)
    s = re.sub(r"\s+", " ", s).strip()
    s = re.sub(r"\\ce\s*\{([^{}]*)\}", r"\1", s)
    s = re.sub(r"\\pu\s*\{([^{}]*)\}", r"\1", s)
    s = s.replace("{", "").replace("}", "") if "^" not in s else s
    # Normalise hydrate dots written as periods between formula parts.
    s = re.sub(r"(?<=[A-Za-z0-9\)\]])\s*\.\s*(?=\d*[A-Z(\[])", "·", s)
    return s


_STATE_RE = re.compile(r"\((s|l|g|aq|cr|am)(?:,[^)]*)?\)\s*$")


def _extract_state(text: str) -> Tuple[str, Optional[str]]:
    m = _STATE_RE.search(text)
    if not m:
        return text.strip(), None
    return text[:m.start()].strip(), m.group(1)


def _parse_elements(s: str, pos: int = 0, closer: Optional[str] = None) -> Tuple[Dict[str, int], int]:
    """Recursive parser for element counts (no charges, no dots)."""
    out: Dict[str, int] = {}
    n = len(s)
    i = pos
    while i < n:
        ch = s[i]
        if ch == closer:
            return out, i + 1
        if ch.isspace():
            i += 1
            continue
        if ch in "([":
            close = ")" if ch == "(" else "]"
            inner, i = _parse_elements(s, i + 1, close)
            j = i
            while j < n and s[j].isdigit():
                j += 1
            mult = int(s[i:j]) if j > i else 1
            for el, cnt in inner.items():
                out[el] = out.get(el, 0) + cnt * mult
            i = j
            continue
        if ch == closer:
            return out, i + 1
        if ch.isupper():
            # isotope prefix like ^238_92U is stripped before this parser runs
            j = i + 1
            if j < n and s[j].islower():
                j += 1
            sym = s[i:j]
            if sym not in ELEMENTS:
                if s[i] in ELEMENTS:
                    sym = s[i]
                    j = i + 1
                else:
                    raise ThermoError(f"Unknown element symbol '{sym}' in formula '{s}'.")
            i = j
            while i < n and s[i].isdigit():
                i += 1
            cnt = int(s[j:i]) if i > j else 1
            out[sym] = out.get(sym, 0) + cnt
            continue
        if ch in ")]":
            raise ThermoError(f"Unbalanced brackets in formula '{s}'.")
        raise ThermoError(f"Unexpected character '{ch}' in formula '{s}'.")
    if closer is not None:
        raise ThermoError(f"Unbalanced brackets in formula '{s}'.")
    return out, i


def _parse_formula_no_state(text: str) -> Tuple[Dict[str, int], int, bool]:
    """Parse a species string without state symbol.

    Returns ``(elements, charge, is_electron)``.
    """
    s = text.strip()
    if not s:
        raise ThermoError("Empty chemical formula.")
    if re.fullmatch(r"e\s*\^?\s*[-−]", s) or s in ("e-", "e−"):
        return {}, -1, True
    # Isotope prefix: ^{238}_{92}U or ^238_92U
    s = re.sub(r"^\^(?:\{\d+\}|\d+)(?:_(?:\{\d+\}|\d+))?", "", s)

    charge = 0
    # Explicit caret charge: ^2-, ^{2-}, ^+, ^-, ^{+}
    m = re.search(r"\^\s*\{?\s*(\d*)\s*([+\-])\s*\}?\s*$", s)
    if m:
        mag = int(m.group(1)) if m.group(1) else 1
        charge = mag if m.group(2) == "+" else -mag
        s = s[:m.start()].strip()
    else:
        # Sign followed by magnitude: SO4-2, Fe+3
        m = re.search(r"([+\-])(\d+)\s*$", s)
        if m:
            mag = int(m.group(2))
            charge = mag if m.group(1) == "+" else -mag
            s = s[:m.start()].strip()
        else:
            # Repeated sign: SO4--, Ca++
            m = re.search(r"([+\-])\1\s*$", s)
            if m:
                charge = 2 if m.group(1) == "+" else -2
                s = s[:m.start()].strip()
            else:
                m = re.search(r"([+\-])\s*$", s)
                if m:
                    sign = 1 if m.group(1) == "+" else -1
                    body = s[:m.start()].rstrip()
                    m2 = re.fullmatch(r"([A-Z][a-z]?)(\d+)", body)
                    if m2:
                        charge = int(m2.group(2)) * sign
                        s = m2.group(1)
                    else:
                        m3 = re.search(r"([\]\)])(\d+)$", body)
                        if m3:
                            charge = int(m3.group(2)) * sign
                            s = body[:m3.start() + 1]
                        else:
                            charge = sign
                            s = body

    # Hydrates: CuSO4·5H2O
    if re.search(r"[·⋅.]", s):
        parts = [p for p in re.split(r"[·⋅.]", s) if p.strip()]
        total: Dict[str, int] = {}
        total_charge = 0
        for idx, part in enumerate(parts):
            part = part.strip()
            mult = 1
            if idx > 0:
                m = re.match(r"^(\d+)\s*(?=[A-Z(\[])", part)
                if m:
                    mult = int(m.group(1))
                    part = part[m.end():]
            sub_el, sub_q, sub_e = _parse_formula_no_state(part)
            if sub_e:
                raise ThermoError(f"Unexpected electron in hydrate formula '{text}'.")
            for el, cnt in sub_el.items():
                total[el] = total.get(el, 0) + cnt * mult
            total_charge += sub_q * mult
        return total, total_charge + charge, False

    els, _ = _parse_elements(s)
    if not els:
        raise ThermoError(f"Could not read a chemical formula from '{text}'.")
    return els, charge, False


def parse_formula(formula: str) -> Dict[str, Any]:
    """Parse a chemical species into elements, charge and state symbol.

    Handles nested groups, hydrate dots, isotopes, electron tokens and charge
    notations such as ``Fe2+``, ``Fe^2+``, ``Fe^{2+}``, ``SO4^2-``, ``NH4+``,
    ``MnO4-`` and ``[Fe(CN)6]3-``.
    """
    raw = normalize_chem_input(formula)
    if not raw:
        raise ThermoError("Empty chemical formula.")
    body, state = _extract_state(raw)
    elements, charge, is_electron = _parse_formula_no_state(body)
    formula_text = body
    # Rebuild a clean formula text without isotope prefix for display
    formula_text = re.sub(r"^\^(?:\{\d+\}|\d+)(?:_(?:\{\d+\}|\d+))?", "", formula_text)
    return {
        "raw": raw,
        "formula": formula_text,
        "elements": dict(sorted(elements.items())),
        "charge": int(charge),
        "state": state,
        "is_electron": bool(is_electron),
        "signature": _sig_of_elements(elements, charge),
        "display": formula_text + (f"({state})" if state else ""),
    }


def _signature(text: str) -> Tuple[Any, ...]:
    return parse_formula(text)["signature"]


# ---------------------------------------------------------------------------
# Species database index
# ---------------------------------------------------------------------------

def _build_index() -> None:
    _BY_SIG.clear()
    _BY_NAME.clear()
    for entry in _SPECIES:
        p = parse_formula(entry["formula"])
        sig = p["signature"]
        item = dict(entry)
        item["_sig"] = sig
        item["_display"] = p["formula"] + (f"({entry['state']})" if entry.get("state") else "")
        _BY_SIG.setdefault(sig, []).append(item)
        _BY_NAME.setdefault(str(entry.get("name", "")).lower(), []).append(item)
        _BY_NAME.setdefault(item["_display"].lower(), []).append(item)


def _lookup_species_parsed(parsed: Dict[str, Any], context: str = "") -> Dict[str, Any]:
    sig = parsed["signature"]
    state = parsed.get("state")
    candidates = _BY_SIG.get(sig, [])
    if not candidates:
        where = f" in {context}" if context else ""
        raise ThermoError(
            f"No thermodynamic data for '{parsed.get('display', parsed.get('formula'))}'{where}."
        )
    if state:
        for item in candidates:
            if item["state"] == state:
                return item
        states = ", ".join(sorted({c["state"] for c in candidates}))
        raise ThermoError(
            f"No data for '{parsed.get('formula')}({state})'; available phases: {states}."
        )
    # Prefer the standard state at 298.15 K
    for item in candidates:
        if item.get("standard"):
            return item
    return candidates[0]


def species_data(name: Any) -> Dict[str, Any]:
    """Look up standard thermodynamic data for a species.

    Accepts formula with optional phase (``H2O(l)``), a species name
    (``water``) or an already-resolved data dictionary.
    """
    if isinstance(name, dict) and "dHf" in name:
        return name
    text = str(name if name is not None else "").strip()
    if not text:
        raise ThermoError("Empty species name.")
    # Name lookup first (e.g. "water", "water(l)", "methane")
    body, state = _extract_state(normalize_chem_input(text))
    hits = _BY_NAME.get(text.lower()) or _BY_NAME.get(body.lower())
    if hits:
        def _clean(item: Dict[str, Any]) -> Dict[str, Any]:
            out = dict(item)
            out.pop("_sig", None)
            out.pop("_display", None)
            return out
        if state:
            for item in hits:
                if item["state"] == state:
                    return _clean(item)
            states = ", ".join(sorted({c["state"] for c in hits}))
            raise ThermoError(f"No data for '{body}({state})'; available phases: {states}.")
        for item in hits:
            if item.get("standard"):
                return _clean(item)
        return _clean(hits[0])
    try:
        parsed = parse_formula(text)
    except ThermoError:
        raise ThermoError(f"Unknown species '{text}': not a formula or known name.")
    item = _lookup_species_parsed(parsed, context=f"species '{text}'")
    out = dict(item)
    out.pop("_sig", None)
    out.pop("_display", None)
    return out


_build_index()


# ---------------------------------------------------------------------------
# Equation parsing and exact balancing
# ---------------------------------------------------------------------------

_ARROW_RE = re.compile(
    r"(<=>|<->|<--|-->|<=|=>|->|<-|⇌|⇄|→|←|↔|⇒|⇐|⟺|⟹|⟶|⟵)"
)
_COEF_RE = re.compile(r"^\s*(?:(\d+)\s*/\s*(\d+)|(\d+(?:\.\d+)?)|([½¼¾]))\s*")
_UNICODE_FRACTIONS = {"½": Fraction(1, 2), "¼": Fraction(1, 4), "¾": Fraction(3, 4)}


def _split_side(side: str) -> List[str]:
    side = side.strip()
    if not side:
        return []
    if re.search(r"\s+\+\s+", side):
        return [p.strip() for p in re.split(r"\s+\+\s+", side) if p.strip()]
    out: List[str] = []
    cur = ""
    for idx, ch in enumerate(side):
        if ch == "+":
            prev = side[idx - 1] if idx > 0 else ""
            nxt = side[idx + 1] if idx + 1 < len(side) else ""
            is_charge = prev in "^−-" or nxt in " )](" or nxt == ""
            starts = bool(re.match(r"[A-Z0-9(\[·]", nxt))
            if not is_charge and starts and cur.strip():
                out.append(cur.strip())
                cur = ""
                continue
        cur += ch
    if cur.strip():
        out.append(cur.strip())
    return out


def _parse_term(token: str) -> Dict[str, Any]:
    token = token.strip()
    if not token:
        raise ThermoError("Empty species in equation.")
    coef = Fraction(1)
    rest = token
    m = _COEF_RE.match(token)
    if m:
        if m.group(1) is not None:
            coef = Fraction(int(m.group(1)), int(m.group(2)))
            rest = token[m.end():]
        elif m.group(3) is not None:
            coef = Fraction(m.group(3))
            rest = token[m.end():]
        elif m.group(4) is not None:
            coef = _UNICODE_FRACTIONS[m.group(4)]
            rest = token[m.end():]
        rest = rest.strip()
    parsed = parse_formula(rest)
    return {"coef": coef, "parsed": parsed, "raw": token}


def _format_coef(coef: Fraction) -> str:
    if coef.denominator == 1:
        return str(coef.numerator)
    return f"{coef.numerator}/{coef.denominator}"


def _format_side(terms: Sequence[Dict[str, Any]], coefs: Sequence[Fraction]) -> str:
    parts = []
    for term, c in zip(terms, coefs):
        if c == 1:
            prefix = ""
        elif c.denominator == 1:
            prefix = str(c.numerator)
        else:
            prefix = _format_coef(c) + " "
        parts.append(prefix + term["parsed"]["display"])
    return " + ".join(parts)


def _rref(matrix: List[List[Fraction]]) -> Tuple[List[List[Fraction]], List[int]]:
    if not matrix:
        return [], []
    rows, cols = len(matrix), len(matrix[0])
    R = [row[:] for row in matrix]
    pivots: List[int] = []
    row = 0
    for col in range(cols):
        if row >= rows:
            break
        sel = next((r for r in range(row, rows) if R[r][col] != 0), None)
        if sel is None:
            continue
        R[row], R[sel] = R[sel], R[row]
        pv = R[row][col]
        R[row] = [v / pv for v in R[row]]
        for r in range(rows):
            if r != row and R[r][col] != 0:
                f = R[r][col]
                R[r] = [a - f * b for a, b in zip(R[r], R[row])]
        pivots.append(col)
        row += 1
    return R, pivots


def _lcm(a: int, b: int) -> int:
    return abs(a * b) // math.gcd(a, b) if a and b else 0


def _balanced_totals(terms: Sequence[Dict[str, Any]], coefs: Sequence[Fraction], n_reactants: int) -> Tuple[Dict[str, Fraction], Fraction]:
    totals: Dict[str, Fraction] = {}
    charge = Fraction(0)
    for idx, (term, c) in enumerate(zip(terms, coefs)):
        sign = -1 if idx < n_reactants else 1
        p = term["parsed"]
        for el, cnt in p["elements"].items():
            totals[el] = totals.get(el, Fraction(0)) + sign * c * cnt
        charge += sign * c * p["charge"]
    return totals, charge


def _solve_integer_balance(
    terms: Sequence[Dict[str, Any]],
    n_reactants: int,
    preferred: Optional[List[List[Fraction]]] = None,
) -> Dict[str, Any]:
    elements = sorted({el for t in terms for el in t["parsed"]["elements"]})
    charged = any(t["parsed"]["charge"] for t in terms)
    keys = elements + (["charge"] if charged else [])
    if not keys:
        raise ThermoError("Could not read any elements from the reaction.")
    matrix: List[List[Fraction]] = []
    for el in keys:
        row = []
        for idx, t in enumerate(terms):
            sign = -1 if idx < n_reactants else 1
            value = t["parsed"]["charge"] if el == "charge" else t["parsed"]["elements"].get(el, 0)
            row.append(Fraction(sign * value))
        matrix.append(row)
    chosen = choose_balance(matrix, max_alternatives=4, preferred=preferred or [])
    if not chosen.get("ok"):
        if chosen.get("code") == "no_nullspace":
            raise ThermoError("This reaction has no non-trivial balanced solution.")
        raise ThermoError("No strictly positive coefficients balance this reaction.")
    return chosen

def parse_reaction(equation: str) -> Dict[str, Any]:
    """Parse a chemical equation, keeping coefficients as written when balanced.

    The returned dictionary includes both the coefficients as written and the
    smallest-integer balance (``integer_coefficients``), which the equilibrium
    tools use.
    """
    s = normalize_chem_input(equation)
    m = _ARROW_RE.search(s)
    if not m:
        raise ThermoError('No reaction arrow found. Use e.g. "H2 + O2 -> H2O".')
    left, arrow, right = s[:m.start()], m.group(1), s[m.end():]
    # Optional condition tags [heat] directly after the arrow
    conds: List[str] = []
    while True:
        mc = re.match(r"\s*\[([^\]]*)\]", right)
        if not mc:
            break
        conds.append(mc.group(1).strip())
        right = right[mc.end():]
    left_tokens = _split_side(left)
    right_tokens = _split_side(right)
    if not left_tokens or not right_tokens:
        raise ThermoError("Both sides of the reaction must contain at least one species.")
    reactants = [_parse_term(t) for t in left_tokens]
    products = [_parse_term(t) for t in right_tokens]
    terms = reactants + products
    n_r = len(reactants)
    given = [t["coef"] for t in terms]
    totals, charge = _balanced_totals(terms, given, n_r)
    as_written = all(v == 0 for v in totals.values()) and charge == 0

    preferred: List[List[Fraction]] = []
    try:
        try:
            from . import oxidation as _oxidation
        except ImportError:  # pragma: no cover - direct module import
            import oxidation as _oxidation  # type: ignore
        candidate = _oxidation.half_reaction_candidate(equation) if isinstance(equation, str) else None
        if candidate:
            targets = [
                ("left" if idx < n_r else "right",
                 species_signature(t["parsed"]["elements"], t["parsed"]["charge"]))
                for idx, t in enumerate(terms)
            ]
            aligned = align_preferred(candidate, targets)
            if aligned is not None:
                preferred.append(aligned)
    except Exception:  # noqa: BLE001
        preferred = []
    chosen = _solve_integer_balance(terms, n_r, preferred)
    integer_coefs = [int(v) for v in chosen["coefficients"]]
    if as_written:
        coefs = list(given)
    else:
        coefs = [Fraction(v) for v in integer_coefs]

    # Verify
    totals2, charge2 = _balanced_totals(terms, coefs, n_r)
    verified = all(v == 0 for v in totals2.values()) and charge2 == 0

    tag = "".join(f"[{c}]" for c in conds)

    def format_balanced(values: Sequence[int]) -> str:
        text = _format_side(reactants, [Fraction(v) for v in values[:n_r]]) + f" {arrow} " + \
            _format_side(products, [Fraction(v) for v in values[n_r:]])
        if conds:
            text = text.replace(f" {arrow} ", f" {arrow}{tag} ", 1)
        return text

    eq_text = _format_side(reactants, coefs[:n_r]) + f" {arrow} " + _format_side(products, coefs[n_r:])
    balanced_text = format_balanced(integer_coefs)
    if conds:
        eq_text = eq_text.replace(f" {arrow} ", f" {arrow}{tag} ", 1)
    alternative_coefficients = [list(int(v) for v in c) for c in chosen["alternatives"]]
    alternative_equations = [format_balanced(c) for c in alternative_coefficients]

    return {
        "input": str(equation),
        "arrow": arrow,
        "conditions": conds,
        "reactants": reactants,
        "products": products,
        "terms": terms,
        "n_reactants": n_r,
        "coefficients": [float(c) for c in coefs],
        "coefficient_fractions": [str(c) for c in coefs],
        "integer_coefficients": integer_coefs,
        "as_written_balanced": bool(as_written),
        "balanced_by_solver": not as_written,
        "equation": eq_text,
        "balanced_equation": balanced_text,
        "underdetermined": chosen["underdetermined"],
        "degrees_of_freedom": chosen["degrees_of_freedom"],
        "alternatives": alternative_equations,
        "alternative_coefficients": alternative_coefficients,
        "selection_rule": chosen["selection_rule"],
        "latex": "\\ce{" + balanced_text + "}",
        "verified": bool(verified),
    }


def balance_reaction(equation: str) -> Dict[str, Any]:
    """Balance a chemical equation and return coefficients and a step trace."""
    parsed = parse_reaction(equation)
    steps = [
        {"rule": "Write the unbalanced equation", "detail": parsed["equation"]},
        {"rule": "Set up conservation equations",
         "detail": "Equate atoms of each element"
                   + (" and total charge" if any(t["parsed"]["charge"] for t in parsed["terms"]) else "")
                   + " on both sides using unknown coefficients."},
        {"rule": "Solve and reduce", "detail": "Row-reduce the composition matrix and divide by the greatest common divisor."},
    ]
    if parsed["underdetermined"]:
        if parsed["selection_rule"] == "half-reaction-preference":
            detail = (
                f"The reaction is underdetermined ({parsed['degrees_of_freedom']} independent balances); "
                "the balance from the paired half-reactions was selected."
            )
        else:
            detail = (
                f"The reaction is underdetermined ({parsed['degrees_of_freedom']} independent balances); "
                "the preferred stoichiometry has the smallest total number of formula units."
            )
        steps.append({"rule": "Underdetermined system", "detail": detail})
        if parsed["alternatives"]:
            steps.append({"rule": "Alternative balances", "detail": "; ".join(parsed["alternatives"])})
    steps.append({"rule": "Balanced equation", "detail": parsed["balanced_equation"]})
    return {
        "ok": True,
        "tool": "balance_reaction",
        "input": str(equation),
        "equation": parsed["balanced_equation"],
        "as_written": parsed["equation"],
        "coefficients": parsed["integer_coefficients"],
        "reactants": [t["parsed"]["display"] for t in parsed["reactants"]],
        "products": [t["parsed"]["display"] for t in parsed["products"]],
        "verified": parsed["verified"],
        "underdetermined": parsed["underdetermined"],
        "degrees_of_freedom": parsed["degrees_of_freedom"],
        "alternatives": parsed["alternatives"],
        "alternative_coefficients": parsed["alternative_coefficients"],
        "selection_rule": parsed["selection_rule"],
        "latex": parsed["latex"],
        "steps": steps,
        "summary": f"Balanced equation: {parsed['balanced_equation']}",
    }


def reaction_latex(equation: str) -> str:
    """Return a LaTeX ``\\ce{...}`` string for a reaction."""
    return parse_reaction(equation)["latex"]


# ---------------------------------------------------------------------------
# Small formatting helpers
# ---------------------------------------------------------------------------

def _fmt(x: Optional[float], sig: int = 5) -> str:
    if x is None:
        return "n/a"
    if isinstance(x, (int,)) and not isinstance(x, bool):
        return str(x)
    x = float(x)
    if math.isnan(x):
        return "NaN"
    if math.isinf(x):
        return "inf" if x > 0 else "-inf"
    if x == 0:
        return "0"
    ax = abs(x)
    if ax >= 1e6 or ax < 1e-3:
        s = f"{x:.{sig - 1}e}"
        mant, exp = s.split("e")
        mant = mant.rstrip("0").rstrip(".")
        exp_i = int(exp)
        return f"{mant}e{exp_i:+d}"
    s = f"{x:.{sig}g}"
    if "e" in s:
        mant, exp = s.split("e")
        return f"{mant}e{int(exp):+d}"
    return s


def _round_sig(x: float, sig: int = 4) -> float:
    if x == 0 or not math.isfinite(x):
        return x
    from math import floor, log10
    digits = sig - int(floor(log10(abs(x)))) - 1
    return round(x, digits)


def _sig_text(parsed: Dict[str, Any]) -> str:
    return parsed["display"]


# ---------------------------------------------------------------------------
# Thermochemistry
# ---------------------------------------------------------------------------

def _resolve_terms(parsed_eq: Dict[str, Any], use_integer: bool = False) -> List[Dict[str, Any]]:
    coefs = parsed_eq["integer_coefficients"] if use_integer else parsed_eq["coefficients"]
    out = []
    n_r = parsed_eq["n_reactants"]
    for idx, (term, c) in enumerate(zip(parsed_eq["terms"], coefs)):
        sp = _lookup_species_parsed(term["parsed"], context=parsed_eq["equation"])
        out.append({
            "index": idx,
            "side": "reactant" if idx < n_r else "product",
            "sign": -1.0 if idx < n_r else 1.0,
            "coefficient": float(c),
            "coefficient_text": _format_coef(Fraction(str(c)).limit_denominator(1000000)),
            "display": term["parsed"]["display"],
            "formula": sp["formula"],
            "state": sp["state"],
            "name": sp.get("name", sp["formula"]),
            "dHf": float(sp["dHf"]),
            "dGf": float(sp["dGf"]),
            "S": float(sp["S"]),
        })
    return out


def reaction_enthalpy(equation: str) -> Dict[str, Any]:
    """Standard reaction enthalpy from standard enthalpies of formation.

    Delta_r H° = sum n Delta_f H°(products) - sum n Delta_f H°(reactants),
    for the equation as written (fractional coefficients are honoured).
    """
    parsed = parse_reaction(equation)
    terms = _resolve_terms(parsed)
    total = 0.0
    for t in terms:
        total += t["sign"] * t["coefficient"] * t["dHf"]
    dH = _round_sig(total, 6)
    kind = "exothermic" if dH < 0 else ("endothermic" if dH > 0 else "thermoneutral")
    detail_terms = "; ".join(
        f"{t['display']}: {t['dHf']:g} kJ/mol" for t in terms
    )
    arithmetic = (
        "[" + " + ".join(f"{t['coefficient']:g}×({t['dHf']:g})" for t in terms if t["side"] == "product") + "]" +
        " − [" + " + ".join(f"{t['coefficient']:g}×({t['dHf']:g})" for t in terms if t["side"] == "reactant") + "]"
    )
    steps = [
        {"rule": "Standard enthalpies of formation", "detail": detail_terms},
        {"rule": "Products minus reactants", "detail": f"ΔH° = {arithmetic} = {dH:g} kJ/mol"},
        {"rule": "Sign", "detail": f"ΔH° < 0 ({kind})" if dH < 0 else (f"ΔH° > 0 ({kind})" if dH > 0 else "ΔH° = 0")},
    ]
    return {
        "ok": True,
        "tool": "reaction_enthalpy",
        "equation": parsed["equation"],
        "balanced_equation": parsed["balanced_equation"],
        "dH_kJ": dH,
        "units": "kJ/mol",
        "exothermic": dH < 0,
        "terms": terms,
        "latex": parsed["latex"],
        "steps": steps,
        "summary": f"ΔH° = {dH:g} kJ/mol ({kind}) for {parsed['equation']}",
    }


def reaction_entropy(equation: str) -> Dict[str, Any]:
    """Standard reaction entropy from standard molar entropies (J/(mol*K))."""
    parsed = parse_reaction(equation)
    terms = _resolve_terms(parsed)
    total = 0.0
    for t in terms:
        total += t["sign"] * t["coefficient"] * t["S"]
    dS = _round_sig(total, 6)
    detail_terms = "; ".join(f"{t['display']}: {t['S']:g} J/(mol·K)" for t in terms)
    arithmetic = (
        "[" + " + ".join(f"{t['coefficient']:g}×({t['S']:g})" for t in terms if t["side"] == "product") + "]" +
        " − [" + " + ".join(f"{t['coefficient']:g}×({t['S']:g})" for t in terms if t["side"] == "reactant") + "]"
    )
    steps = [
        {"rule": "Standard molar entropies", "detail": detail_terms},
        {"rule": "Products minus reactants", "detail": f"ΔS° = {arithmetic} = {dS:g} J/(mol·K)"},
    ]
    return {
        "ok": True,
        "tool": "reaction_entropy",
        "equation": parsed["equation"],
        "balanced_equation": parsed["balanced_equation"],
        "dS_J_per_mol_K": dS,
        "units": "J/(mol*K)",
        "terms": terms,
        "latex": parsed["latex"],
        "steps": steps,
        "summary": f"ΔS° = {dS:g} J/(mol·K) for {parsed['equation']}",
    }


def _spontaneity(dG_kJ: float, dH_kJ: Optional[float] = None, dS_J_per_K: Optional[float] = None,
                 T: float = T_STD) -> Dict[str, Any]:
    tol = 1e-9
    if dG_kJ < -tol:
        label = "spontaneous"
        spont = True
        note = "ΔG° < 0: the forward reaction is spontaneous under standard conditions."
    elif dG_kJ > tol:
        label = "nonspontaneous"
        spont = False
        note = "ΔG° > 0: the forward reaction is nonspontaneous under standard conditions."
    else:
        label = "equilibrium"
        spont = None
        note = "ΔG° = 0: the reaction is at equilibrium under standard conditions."
    out: Dict[str, Any] = {
        "spontaneous": spont,
        "classification": label,
        "explanation": note,
    }
    if dH_kJ is not None and dS_J_per_K is not None and abs(dS_J_per_K) > 1e-15:
        if (dH_kJ > 0 and dS_J_per_K > 0) or (dH_kJ < 0 and dS_J_per_K < 0):
            t_cross = dH_kJ * 1000.0 / dS_J_per_K
            out["T_crossover_K"] = _round_sig(t_cross, 6)
        if dH_kJ < 0 and dS_J_per_K > 0:
            out["dominant_factor"] = "enthalpy (ΔH < 0) and entropy (ΔS > 0) both favour the reaction at every temperature"
        elif dH_kJ > 0 and dS_J_per_K < 0:
            out["dominant_factor"] = "enthalpy (ΔH > 0) and entropy (ΔS < 0) both oppose the reaction at every temperature"
        elif dH_kJ > 0 and dS_J_per_K > 0:
            out["dominant_factor"] = "entropy-driven: spontaneous above the crossover temperature"
        elif dH_kJ < 0 and dS_J_per_K < 0:
            out["dominant_factor"] = "enthalpy-driven: spontaneous below the crossover temperature"
    return out


def gibbs_from_delta_h_delta_s(dH_kJ: float, dS_J_per_K: float, T: float = T_STD) -> Dict[str, Any]:
    """Delta G = Delta H - T Delta S (constant Delta H, Delta S approximation)."""
    dH_kJ = float(dH_kJ)
    dS_J_per_K = float(dS_J_per_K)
    T = float(T)
    if T <= 0:
        raise ThermoError("Temperature must be positive (in kelvin).")
    dG = dH_kJ - T * dS_J_per_K / 1000.0
    dG = _round_sig(dG, 8)
    sp = _spontaneity(dG, dH_kJ, dS_J_per_K, T)
    steps = [
        {"rule": "Gibbs energy relation", "detail": "ΔG = ΔH − TΔS"},
        {"rule": "Substitute", "detail": f"ΔG = ({dH_kJ:g} kJ/mol) − ({T:g} K)({dS_J_per_K:g} J/(mol·K))/1000 = {dG:g} kJ/mol"},
        {"rule": "Spontaneity", "detail": sp["explanation"]},
    ]
    if "T_crossover_K" in sp:
        steps.append({"rule": "Crossover temperature",
                      "detail": f"T = ΔH/ΔS = {sp['T_crossover_K']:g} K ({sp['dominant_factor']})"})
    return {
        "ok": True,
        "tool": "gibbs_from_delta_h_delta_s",
        "dH_kJ": dH_kJ,
        "dS_J_per_mol_K": dS_J_per_K,
        "T_K": T,
        "dG_kJ": dG,
        **sp,
        "steps": steps,
        "summary": f"ΔG = {dG:g} kJ/mol at {T:g} K ({sp['classification']})",
    }


def reaction_gibbs(equation: str, T: float = T_STD) -> Dict[str, Any]:
    """Standard reaction Gibbs energy from formation data and from ΔH° − TΔS°."""
    T = float(T)
    if T <= 0:
        raise ThermoError("Temperature must be positive (in kelvin).")
    parsed = parse_reaction(equation)
    terms = _resolve_terms(parsed)
    dH = _round_sig(sum(t["sign"] * t["coefficient"] * t["dHf"] for t in terms), 6)
    dS = _round_sig(sum(t["sign"] * t["coefficient"] * t["S"] for t in terms), 6)
    dG_from_form = _round_sig(sum(t["sign"] * t["coefficient"] * t["dGf"] for t in terms), 6)
    dG_T = _round_sig(dH - T * dS / 1000.0, 6)
    sp = _spontaneity(dG_T, dH, dS, T)
    detail_terms = "; ".join(
        f"{t['display']}: ΔHf = {t['dHf']:g} kJ/mol, S = {t['S']:g} J/(mol·K), ΔGf = {t['dGf']:g} kJ/mol"
        for t in terms
    )
    steps = [
        {"rule": "Thermochemical data", "detail": detail_terms},
        {"rule": "Reaction enthalpy", "detail": f"ΔH° = {dH:g} kJ/mol"},
        {"rule": "Reaction entropy", "detail": f"ΔS° = {dS:g} J/(mol·K)"},
        {"rule": "Gibbs energy at temperature", "detail": f"ΔG°({T:g} K) = ΔH° − TΔS° = {dG_T:g} kJ/mol"},
        {"rule": "Formation Gibbs energies (298.15 K)", "detail": f"ΔG°f sum = {dG_from_form:g} kJ/mol"},
        {"rule": "Spontaneity", "detail": sp["explanation"]},
    ]
    if "T_crossover_K" in sp:
        steps.append({"rule": "Crossover temperature",
                      "detail": f"T = ΔH/ΔS = {sp['T_crossover_K']:g} K ({sp['dominant_factor']})"})
    out = {
        "ok": True,
        "tool": "reaction_gibbs",
        "equation": parsed["equation"],
        "balanced_equation": parsed["balanced_equation"],
        "T_K": T,
        "dH_kJ": dH,
        "dS_J_per_mol_K": dS,
        "dG_kJ": dG_T,
        "dG_from_formation_kJ": dG_from_form,
        "assumptions": "ΔH° and ΔS° are taken at 298.15 K and assumed constant with temperature (ΔCp ≈ 0).",
        "terms": terms,
        "latex": parsed["latex"],
        "steps": steps,
        "summary": f"ΔG°({T:g} K) = {dG_T:g} kJ/mol ({sp['classification']}) for {parsed['equation']}",
    }
    out.update(sp)
    return out


def delta_g_from_k(K: float, T: float = T_STD) -> Dict[str, Any]:
    """Delta_r G° = -RT ln K."""
    K = float(K)
    T = float(T)
    if K <= 0:
        raise ThermoError("Equilibrium constant K must be positive.")
    if T <= 0:
        raise ThermoError("Temperature must be positive (in kelvin).")
    dG = -R_GAS * T * math.log(K) / 1000.0
    dG = _round_sig(dG, 7)
    steps = [
        {"rule": "Relation between ΔG° and K", "detail": "ΔG° = −RT ln K"},
        {"rule": "Substitute", "detail": f"ΔG° = −(8.314462618)({T:g}) ln({K:g}) = {dG:g} kJ/mol"},
    ]
    return {
        "ok": True, "tool": "delta_g_from_k", "K": K, "T_K": T, "dG_kJ": dG,
        "steps": steps, "summary": f"ΔG° = {dG:g} kJ/mol for K = {K:g} at {T:g} K",
    }


def equilibrium_constant_from_thermo(equation: str, T: float = T_STD) -> Dict[str, Any]:
    """Equilibrium constant from standard Gibbs energy: K = exp(-Delta_r G° / RT).

    For gas-phase reactions this is the thermodynamic Kp (activities relative
    to 1 bar); convert to Kc with :func:`kp_from_kc` when needed.
    """
    T = float(T)
    g = reaction_gibbs(equation, T)
    dG = g["dG_kJ"]
    lnK = -dG * 1000.0 / (R_GAS * T)
    try:
        K = math.exp(lnK)
    except OverflowError:
        K = float("inf")
    steps = list(g["steps"]) + [
        {"rule": "Equilibrium constant", "detail": "K = exp(−ΔG°/(RT))"},
        {"rule": "Substitute", "detail": f"ln K = −({dG:g}×1000)/(8.314462618×{T:g}) = {lnK:.6g}; K = {_fmt(K)}"},
    ]
    return {
        "ok": True,
        "tool": "equilibrium_constant_from_thermo",
        "equation": g["equation"],
        "T_K": T,
        "dG_kJ": dG,
        "lnK": lnK,
        "K": K,
        "spontaneous": g["spontaneous"],
        "steps": steps,
        "summary": f"K = {_fmt(K)} at {T:g} K (ΔG° = {dG:g} kJ/mol)",
    }


def hess_law(terms: Sequence[Dict[str, Any]], target: Optional[str] = None) -> Dict[str, Any]:
    """Combine thermochemical equations by Hess's law.

    Each term is ``{"equation": ..., "dH_kJ": ..., "factor": 1, "reverse": False}``.
    Equations may use fractional coefficients (e.g. ``1/2 O2``).  When
    ``target`` is given, the summed equation is checked against it and the
    enthalpy is scaled to the target equation.
    """
    if not isinstance(terms, Sequence) or not terms:
        raise ThermoError("Provide at least one thermochemical equation.")
    net: Dict[Tuple[Any, ...], Dict[str, Any]] = {}
    total_dH = 0.0
    term_steps = []
    for idx, term in enumerate(terms):
        if isinstance(term, str):
            raise ThermoError("Each Hess's law term must include an equation and dH_kJ.")
        eq = term.get("equation") or term.get("reaction") or term.get("input")
        if not eq:
            raise ThermoError(f"Term {idx + 1} has no equation.")
        dH = term.get("dH_kJ", term.get("dH", term.get("deltaH_kJ")))
        if dH is None:
            raise ThermoError(f"Term {idx + 1} has no dH_kJ value.")
        dH = float(dH)
        factor = float(term.get("factor", 1.0))
        if term.get("reverse"):
            factor = -factor
        parsed = parse_reaction(eq)
        coefs = [float(c) for c in parsed["coefficients"]]
        n_r = parsed["n_reactants"]
        for j, t in enumerate(parsed["terms"]):
            sign = -1.0 if j < n_r else 1.0
            p = t["parsed"]
            key = p["signature"]
            entry = net.setdefault(key, {"display": p["display"], "formula": p["formula"], "net": 0.0})
            entry["net"] += factor * sign * coefs[j]
        contrib = factor * dH
        total_dH += contrib
        term_steps.append({
            "rule": f"Term {idx + 1}",
            "detail": f"{factor:g} × [{parsed['equation']}], ΔH = {factor:g} × ({dH:g}) = {contrib:g} kJ",
        })
    # Build resulting equation
    products: List[Tuple[Dict[str, Any], float]] = []
    reactants: List[Tuple[Dict[str, Any], float]] = []
    eps = 1e-9
    for entry in net.values():
        v = entry["net"]
        if v > eps:
            products.append((entry, v))
        elif v < -eps:
            reactants.append((entry, -v))
        else:
            entry["net"] = 0.0
    if not products or not reactants:
        raise ThermoError("The combined equations do not form a reaction (species cancel completely or only one side remains).")
    # Scale to smallest integers when possible
    all_vals = [v for _, v in reactants] + [v for _, v in products]
    fracs = [Fraction(v).limit_denominator(1000000) for v in all_vals]
    L = 1
    for f in fracs:
        L = _lcm(L, f.denominator)
    ints = [int(f * L) for f in fracs]
    g = 0
    for v in ints:
        g = math.gcd(g, v)
    if g > 1:
        ints = [v // g for v in ints]
    scale = Fraction(ints[0], 1) / fracs[0] if fracs[0] != 0 else Fraction(1)
    # scale = factor by which the raw net coefficients were multiplied
    dH_result = total_dH / float(scale)
    coefs_all = [Fraction(v) for v in ints]

    def _fmt_terms(items, cs):
        parts = []
        for (item, _), c in zip(items, cs):
            if c == 1:
                prefix = ""
            elif c.denominator == 1:
                prefix = str(c.numerator)
            else:
                prefix = _format_coef(c) + " "
            parts.append(prefix + item["display"])
        return " + ".join(parts)

    result_eq = _fmt_terms(reactants, coefs_all[:len(reactants)]) + " -> " + _fmt_terms(products, coefs_all[len(reactants):])
    steps = list(term_steps) + [
        {"rule": "Add the equations", "detail": "Species appearing on both sides are cancelled."},
        {"rule": "Sum the enthalpies", "detail": f"ΔH = {total_dH:g} kJ for the unscaled sum; scaled by {float(scale):g} → ΔH = {dH_result:g} kJ"},
        {"rule": "Resulting equation", "detail": result_eq},
    ]
    out: Dict[str, Any] = {
        "ok": True,
        "tool": "hess_law",
        "equation": result_eq,
        "dH_kJ": _round_sig(dH_result, 6),
        "terms": term_steps,
        "steps": steps,
    }
    if target:
        tgt = parse_reaction(target)
        tgt_coefs = [float(c) for c in tgt["coefficients"]]
        tgt_net: Dict[Tuple[Any, ...], float] = {}
        for j, t in enumerate(tgt["terms"]):
            sign = -1.0 if j < tgt["n_reactants"] else 1.0
            tgt_net[t["parsed"]["signature"]] = tgt_net.get(t["parsed"]["signature"], 0.0) + sign * tgt_coefs[j]
        # Find proportional factor between result net coefficients and target
        ratios = []
        keys = set(tgt_net) | {k for k, v in net.items() if abs(v["net"]) > eps}
        for k in keys:
            a = net.get(k, {}).get("net", 0.0)
            b = tgt_net.get(k, 0.0)
            if abs(b) < eps and abs(a) < eps:
                continue
            if abs(b) < eps or abs(a) < eps:
                raise ThermoError("The summed equations do not match the target reaction (species mismatch).")
            ratios.append(b / a)
        if not ratios or max(ratios) - min(ratios) > 1e-6 * max(1.0, max(abs(r) for r in ratios)):
            raise ThermoError("The summed equations are not proportional to the target reaction.")
        k_scale = sum(ratios) / len(ratios)
        dH_target = _round_sig(dH_result * k_scale, 6)
        steps.append({"rule": "Scale to target", "detail": f"Target is {k_scale:g} × the summed equation → ΔH° = {dH_target:g} kJ"})
        out["target_equation"] = tgt["equation"]
        out["target_scale"] = k_scale
        out["dH_target_kJ"] = dH_target
        out["matches_target"] = True
        out["summary"] = f"ΔH° = {dH_target:g} kJ/mol for {tgt['equation']}"
    else:
        out["summary"] = f"ΔH° = {out['dH_kJ']:g} kJ/mol for {result_eq}"
    return out


def calorimetry(data: Optional[Dict[str, Any]] = None, **kwargs: Any) -> Dict[str, Any]:
    """Solve q = m c ΔT (or q = C ΔT) for the missing quantity.

    Provide any three of ``mass_g``, ``cp_J_per_g_K``, ``delta_T_K`` and
    ``q_J``; alternatively ``heat_capacity_J_per_K`` with ``delta_T_K`` and one
    other quantity.  Positive q means heat absorbed by the sample.
    """
    d = dict(data or {})
    d.update(kwargs)
    mass = d.get("mass_g", d.get("mass"))
    cp = d.get("cp_J_per_g_K", d.get("cp"))
    dT = d.get("delta_T_K", d.get("deltaT_K", d.get("deltaT", d.get("delta_T"))))
    q = d.get("q_J", d.get("q"))
    C = d.get("heat_capacity_J_per_K", d.get("heat_capacity"))
    mass = float(mass) if mass is not None else None
    cp = float(cp) if cp is not None else None
    dT = float(dT) if dT is not None else None
    q = float(q) if q is not None else None
    C = float(C) if C is not None else None
    solved_for: Optional[str] = None
    if C is not None and mass is None and cp is None:
        if q is None and dT is not None:
            q = C * dT
            solved_for = "q_J"
        elif dT is None and q is not None:
            if C == 0:
                raise ThermoError("Heat capacity cannot be zero.")
            dT = q / C
            solved_for = "delta_T_K"
        elif q is not None and dT is not None:
            if abs(C * dT - q) > 1e-6 * max(abs(q), abs(C * dT), 1e-12):
                raise ThermoError("Inconsistent calorimetry inputs: q does not equal C × ΔT.")
        else:
            raise ThermoError("calorimetry needs two of q_J, delta_T_K and heat_capacity_J_per_K.")
    else:
        if q is None:
            if mass is None or cp is None or dT is None:
                raise ThermoError("calorimetry needs q_J or all of mass_g, cp_J_per_g_K and delta_T_K.")
            q = mass * cp * dT
            solved_for = "q_J"
        elif mass is None:
            if cp is None or dT is None or dT == 0:
                raise ThermoError("Cannot solve for mass_g without cp_J_per_g_K and a non-zero delta_T_K.")
            mass = q / (cp * dT)
            solved_for = "mass_g"
        elif cp is None:
            if mass == 0 or dT is None or dT == 0:
                raise ThermoError("Cannot solve for cp_J_per_g_K without mass_g and a non-zero delta_T_K.")
            cp = q / (mass * dT)
            solved_for = "cp_J_per_g_K"
        elif dT is None:
            if mass == 0 or cp == 0:
                raise ThermoError("Cannot solve for delta_T_K without non-zero mass_g and cp_J_per_g_K.")
            dT = q / (mass * cp)
            solved_for = "delta_T_K"
        else:
            if abs(mass * cp * dT - q) > 1e-6 * max(abs(q), abs(mass * cp * dT), 1e-12):
                raise ThermoError("Inconsistent calorimetry inputs: q does not equal m × c × ΔT.")
    q_kJ = q / 1000.0
    steps = [{"rule": "Heat equation", "detail": "q = m c ΔT"}]
    if solved_for == "q_J":
        if mass is not None and cp is not None:
            steps.append({"rule": "Substitute", "detail": f"q = ({mass:g} g)({cp:g} J/(g·K))({dT:g} K) = {q:g} J = {q_kJ:g} kJ"})
        else:
            steps.append({"rule": "Substitute", "detail": f"q = CΔT = ({C:g} J/K)({dT:g} K) = {q:g} J = {q_kJ:g} kJ"})
    elif solved_for == "mass_g":
        steps.append({"rule": "Rearrange", "detail": f"m = q/(cΔT) = {q:g}/(({cp:g})({dT:g})) = {mass:g} g"})
    elif solved_for == "cp_J_per_g_K":
        steps.append({"rule": "Rearrange", "detail": f"c = q/(mΔT) = {q:g}/(({mass:g})({dT:g})) = {cp:g} J/(g·K)"})
    elif solved_for == "delta_T_K":
        if mass is not None and cp is not None:
            steps.append({"rule": "Rearrange", "detail": f"ΔT = q/(mc) = {q:g}/(({mass:g})({cp:g})) = {dT:g} K"})
        else:
            steps.append({"rule": "Rearrange", "detail": f"ΔT = q/C = {q:g}/{C:g} = {dT:g} K"})
    elif solved_for == "heat_capacity_J_per_K":
        steps.append({"rule": "Rearrange", "detail": f"C = q/ΔT = {q:g}/{dT:g} = {C:g} J/K"})
    else:
        steps.append({"rule": "Result", "detail": f"q = {q:g} J = {q_kJ:g} kJ"})
    return {
        "ok": True,
        "tool": "calorimetry",
        "q_J": q,
        "q_kJ": q_kJ,
        "mass_g": mass,
        "cp_J_per_g_K": cp,
        "delta_T_K": dT,
        "heat_capacity_J_per_K": C,
        "solved_for": solved_for,
        "steps": steps,
        "summary": f"q = {q_kJ:g} kJ" + (f" ({solved_for} solved)" if solved_for else ""),
    }


def reaction_calorimetry(data: Optional[Dict[str, Any]] = None, **kwargs: Any) -> Dict[str, Any]:
    """Coffee-cup calorimetry: q_reaction = -m c ΔT and ΔH = q_reaction / n."""
    d = dict(data or {})
    d.update(kwargs)
    mass = d.get("mass_g", d.get("mass"))
    cp = d.get("cp_J_per_g_K", d.get("cp", 4.184))
    dT = d.get("delta_T_K", d.get("deltaT_K", d.get("deltaT")))
    moles = d.get("moles")
    if mass is None or dT is None or moles is None:
        raise ThermoError("reaction_calorimetry needs mass_g, delta_T_K and moles of the limiting reactant.")
    mass = float(mass)
    cp = float(cp)
    dT = float(dT)
    moles = float(moles)
    if moles <= 0:
        raise ThermoError("moles must be positive.")
    q_surr = mass * cp * dT
    q_rxn = -q_surr
    dH_kJ_per_mol = q_rxn / moles / 1000.0
    steps = [
        {"rule": "Heat absorbed by the solution", "detail": f"q_solution = m c ΔT = ({mass:g})({cp:g})({dT:g}) = {q_surr:g} J"},
        {"rule": "Heat released by the reaction", "detail": f"q_reaction = −q_solution = {q_rxn:g} J = {q_rxn / 1000.0:g} kJ"},
        {"rule": "Enthalpy per mole", "detail": f"ΔH = q_reaction / n = {q_rxn:g} J / {moles:g} mol = {dH_kJ_per_mol:g} kJ/mol"},
    ]
    return {
        "ok": True,
        "tool": "reaction_calorimetry",
        "mass_g": mass,
        "cp_J_per_g_K": cp,
        "delta_T_K": dT,
        "moles": moles,
        "q_surroundings_J": q_surr,
        "q_reaction_J": q_rxn,
        "q_reaction_kJ": q_rxn / 1000.0,
        "dH_kJ_per_mol": _round_sig(dH_kJ_per_mol, 6),
        "steps": steps,
        "summary": f"ΔH = {_round_sig(dH_kJ_per_mol, 6):g} kJ/mol",
    }


# ---------------------------------------------------------------------------
# Equilibrium: K expressions, Kp/Kc, Q, direction, ICE, van't Hoff
# ---------------------------------------------------------------------------

def _is_omitted(state: Optional[str]) -> bool:
    return state in ("s", "l", "cr")


def _activity_symbol(parsed: Dict[str, Any], kind: str) -> str:
    formula = parsed["formula"]
    if kind == "Kp":
        return f"P({formula})"
    return f"[{formula}]"


def _expression_text(species_terms: Sequence[Tuple[Dict[str, Any], float]], kind: str) -> str:
    if not species_terms:
        return "1"
    parts = []
    for parsed, coef in species_terms:
        sym = _activity_symbol(parsed, kind)
        c = int(round(coef))
        parts.append(sym if c == 1 else f"{sym}^{c}")
    if len(parts) == 1:
        return parts[0]
    return "".join(parts)


def equilibrium_expression(equation: str) -> Dict[str, Any]:
    """Build Kc and Kp expressions from a balanced reaction equation.

    Pure solids and liquids (phases ``s``, ``l``, ``cr``) are omitted from the
    equilibrium expression.  Species without a phase symbol are treated as
    dissolved or gaseous (included in the expression); they count as gases for
    ``delta_n_gas`` unless an aqueous species appears in the same equation.
    """
    parsed = parse_reaction(equation)
    coefs = parsed["integer_coefficients"]
    n_r = parsed["n_reactants"]
    terms = parsed["terms"]
    any_aq = any(t["parsed"]["state"] == "aq" for t in terms)
    products_active: List[Tuple[Dict[str, Any], float]] = []
    reactants_active: List[Tuple[Dict[str, Any], float]] = []
    included: List[Dict[str, Any]] = []
    omitted: List[Dict[str, Any]] = []
    delta_n_gas = 0
    for idx, (term, c) in enumerate(zip(terms, coefs)):
        p = term["parsed"]
        state = p["state"]
        is_product = idx >= n_r
        if _is_omitted(state):
            omitted.append({"species": p["display"], "reason": "pure solid or liquid (unit activity)"})
            continue
        # Gas accounting
        is_gas = state == "g" or (state is None and not any_aq)
        if is_gas:
            delta_n_gas += (c if is_product else -c)
        included.append({"species": p["display"], "side": "product" if is_product else "reactant",
                         "coefficient": c, "phase": state or ("g" if is_gas else "aq")})
        if is_product:
            products_active.append((p, float(c)))
        else:
            reactants_active.append((p, float(c)))

    def build(kind: str) -> str:
        num = _expression_text(products_active, kind)
        den = _expression_text(reactants_active, kind)
        if not reactants_active:
            return num
        if not products_active:
            return f"1 / {den}"
        if len(reactants_active) > 1 or (len(reactants_active) == 1 and reactants_active[0][1] != 1):
            den = f"({den})"
        return f"{num} / {den}"

    def term_latex(parsed_sp: Dict[str, Any], coef: float, kind: str) -> str:
        formula = parsed_sp["formula"]
        c = int(round(coef))
        if kind == "Kc":
            base = f"[\\ce{{{formula}}}]"
        else:
            base = f"P_{{\\ce{{{formula}}}}}"
        return base if c == 1 else f"{base}^{{{c}}}"

    def frac_latex(num_terms, den_terms, kind: str) -> str:
        num = "".join(term_latex(p, c, kind) for p, c in num_terms) or "1"
        den = "".join(term_latex(p, c, kind) for p, c in den_terms) or "1"
        if not den_terms:
            return num
        if not num_terms:
            return f"\\frac{{1}}{{{den}}}"
        return f"\\frac{{{num}}}{{{den}}}"

    kc = build("Kc")
    kp = build("Kp")
    kc_latex = "K_c = " + frac_latex(products_active, reactants_active, "Kc")
    kp_latex = "K_p = " + frac_latex(products_active, reactants_active, "Kp")
    steps = [
        {"rule": "Balanced equation", "detail": parsed["balanced_equation"]},
        {"rule": "Products over reactants",
         "detail": "Raise each activity to its stoichiometric coefficient; omit pure solids and liquids."},
    ]
    if omitted:
        steps.append({"rule": "Omitted species", "detail": ", ".join(o["species"] for o in omitted)})
    steps.append({"rule": "Kc expression", "detail": f"Kc = {kc}"})
    steps.append({"rule": "Kp expression", "detail": f"Kp = {kp}"})
    if delta_n_gas != 0:
        steps.append({"rule": "Change in gas moles",
                      "detail": f"Δn_gas = {delta_n_gas:+d}; Kp = Kc(RT)^{delta_n_gas}"})
    return {
        "ok": True,
        "tool": "equilibrium_expression",
        "equation": parsed["balanced_equation"],
        "kc_expression": kc,
        "kp_expression": kp,
        "kc_latex": kc_latex,
        "kp_latex": kp_latex,
        "Kc": kc,
        "Kp": kp,
        "delta_n_gas": delta_n_gas,
        "included": included,
        "omitted": omitted,
        "latex": parsed["latex"],
        "steps": steps,
        "summary": f"Kc = {kc}" + (f"; Kp = {kp}" if kp != kc else ""),
    }


def kp_from_kc(Kc: float, delta_n: float, T: float = T_STD, pressure_unit: str = "atm") -> Dict[str, Any]:
    """Convert Kc to Kp: Kp = Kc (RT)^delta_n with R in L*atm/(mol*K) or L*bar/(mol*K)."""
    Kc = float(Kc)
    delta_n = float(delta_n)
    T = float(T)
    if T <= 0:
        raise ThermoError("Temperature must be positive (in kelvin).")
    if Kc < 0:
        raise ThermoError("Kc must be non-negative.")
    unit = str(pressure_unit or "atm").lower()
    if unit.startswith("bar"):
        R = R_BAR
    elif unit.startswith("atm"):
        R = R_ATM
    else:
        raise ThermoError("pressure_unit must be 'atm' or 'bar'.")
    RT = R * T
    Kp = Kc * (RT ** delta_n)
    steps = [
        {"rule": "Relation", "detail": "Kp = Kc (RT)^Δn"},
        {"rule": "Substitute", "detail": f"RT = ({R:g} L·{unit}/(mol·K))({T:g} K) = {RT:.6g} L·{unit}/mol"},
        {"rule": "Result", "detail": f"Kp = ({Kc:g})({RT:.6g})^{delta_n:g} = {_fmt(Kp)}"},
    ]
    return {
        "ok": True, "tool": "kp_from_kc", "Kc": Kc, "Kp": Kp, "delta_n": delta_n,
        "T_K": T, "RT": RT, "pressure_unit": unit, "steps": steps,
        "summary": f"Kp = {_fmt(Kp)} from Kc = {Kc:g}, Δn = {delta_n:g} at {T:g} K",
    }


def kc_from_kp(Kp: float, delta_n: float, T: float = T_STD, pressure_unit: str = "atm") -> Dict[str, Any]:
    """Convert Kp to Kc: Kc = Kp / (RT)^delta_n."""
    Kp = float(Kp)
    delta_n = float(delta_n)
    T = float(T)
    if T <= 0:
        raise ThermoError("Temperature must be positive (in kelvin).")
    unit = str(pressure_unit or "atm").lower()
    R = R_BAR if unit.startswith("bar") else R_ATM
    RT = R * T
    try:
        Kc = Kp / (RT ** delta_n)
    except ZeroDivisionError:
        raise ThermoError("RT^delta_n is zero; cannot convert.")
    steps = [
        {"rule": "Relation", "detail": "Kc = Kp / (RT)^Δn"},
        {"rule": "Substitute", "detail": f"RT = {RT:.6g} L·{unit}/mol; Δn = {delta_n:g}"},
        {"rule": "Result", "detail": f"Kc = {_fmt(Kc)}"},
    ]
    return {
        "ok": True, "tool": "kc_from_kp", "Kc": Kc, "Kp": Kp, "delta_n": delta_n,
        "T_K": T, "RT": RT, "pressure_unit": unit, "steps": steps,
        "summary": f"Kc = {_fmt(Kc)} from Kp = {Kp:g}, Δn = {delta_n:g} at {T:g} K",
    }


def _match_concentration_keys(parsed_eq: Dict[str, Any], values: Dict[str, Any]) -> Dict[int, float]:
    """Map an input dict (formula or formula(state) keys) onto equation term indices."""
    if not isinstance(values, dict):
        raise ThermoError("Concentrations must be provided as an object mapping species to numbers.")
    # Build lookup of parsed input keys
    parsed_inputs: List[Tuple[str, Tuple[Any, ...], Optional[str], float]] = []
    for k, v in values.items():
        try:
            p = parse_formula(k)
        except ThermoError:
            continue
        parsed_inputs.append((k, p["signature"], p["state"], float(v)))
    out: Dict[int, float] = {}
    unmatched = []
    for idx, term in enumerate(parsed_eq["terms"]):
        p = term["parsed"]
        if _is_omitted(p["state"]):
            continue
        sig = p["signature"]
        state = p["state"]
        # exact state match first, then signature match, then name match
        found = None
        for k, isig, istate, val in parsed_inputs:
            if isig == sig and (state is None or istate == state):
                found = val
                break
        if found is None:
            for k, isig, istate, val in parsed_inputs:
                if isig == sig:
                    found = val
                    break
        if found is None:
            unmatched.append(p["display"])
        else:
            out[idx] = found
    if unmatched:
        raise ThermoError("Missing concentration values for: " + ", ".join(unmatched))
    return out


def reaction_quotient(equation: str, concentrations: Dict[str, Any], kind: str = "Kc") -> Dict[str, Any]:
    """Reaction quotient Q for a reaction at given concentrations (or pressures)."""
    parsed = parse_reaction(equation)
    coefs = parsed["integer_coefficients"]
    n_r = parsed["n_reactants"]
    values = _match_concentration_keys(parsed, concentrations)
    num = 1.0
    den = 1.0
    terms_out = []
    infinite = False
    zero_reactant = False
    for idx, (term, c) in enumerate(zip(parsed["terms"], coefs)):
        p = term["parsed"]
        if _is_omitted(p["state"]):
            continue
        val = values.get(idx, 1.0)
        is_product = idx >= n_r
        terms_out.append({"species": p["display"], "value": val, "coefficient": c, "side": "product" if is_product else "reactant"})
        if is_product:
            num *= val ** c
        else:
            if val == 0:
                zero_reactant = True
            den *= val ** c
    if zero_reactant or den == 0:
        Q = None
        infinite = True
    else:
        Q = num / den
    steps = [
        {"rule": "Balanced equation", "detail": parsed["balanced_equation"]},
        {"rule": "Reaction quotient", "detail": "Q = (products)^coeff / (reactants)^coeff"},
        {"rule": "Substitute", "detail": "; ".join(f"{t['species']} = {t['value']:g}" for t in terms_out)},
    ]
    if infinite:
        steps.append({"rule": "Result", "detail": "Q is unbounded (a reactant is zero) → reaction proceeds forward"})
        summary = "Q → ∞ (reactant concentration is zero); reaction proceeds forward"
    else:
        steps.append({"rule": "Result", "detail": f"Q = {_fmt(Q)}"})
        summary = f"Q = {_fmt(Q)}"
    return {
        "ok": True,
        "tool": "reaction_quotient",
        "equation": parsed["balanced_equation"],
        "Q": Q,
        "infinite": infinite,
        "kind": kind,
        "values": terms_out,
        "steps": steps,
        "summary": summary,
    }


def equilibrium_direction(Q: Optional[float], K: float, rtol: float = 1e-6) -> Dict[str, Any]:
    """Compare Q with K to predict the direction of net reaction."""
    K = float(K)
    if K <= 0:
        raise ThermoError("Equilibrium constant K must be positive.")
    if Q is None or (isinstance(Q, float) and math.isinf(Q)):
        return {
            "ok": True, "tool": "equilibrium_direction", "Q": Q, "K": K,
            "direction": "forward", "ratio": None,
            "comparison": "Q > K",
            "explanation": "A reactant is exhausted, so Q is unbounded and the reaction shifts toward products.",
            "steps": [{"rule": "Compare Q and K", "detail": "Q → ∞ > K → net reaction proceeds forward (toward products)"}],
            "summary": "Reaction proceeds forward (Q → ∞ > K)",
        }
    Q = float(Q)
    if abs(Q - K) <= rtol * max(abs(K), 1e-300):
        direction = "equilibrium"
        comparison = "Q = K"
        explanation = "Q equals K within tolerance; the system is at equilibrium."
    elif Q < K:
        direction = "forward"
        comparison = "Q < K"
        explanation = "Q < K, so the forward reaction is favoured until Q reaches K."
    else:
        direction = "reverse"
        comparison = "Q > K"
        explanation = "Q > K, so the reverse reaction is favoured until Q reaches K."
    ratio = Q / K if K != 0 else float("inf")
    steps = [
        {"rule": "Compare Q and K", "detail": f"Q = {_fmt(Q)}, K = {_fmt(K)}, Q/K = {_fmt(ratio)}"},
        {"rule": "Direction", "detail": f"{comparison}: {explanation}"},
    ]
    return {
        "ok": True,
        "tool": "equilibrium_direction",
        "Q": Q,
        "K": K,
        "ratio": ratio,
        "direction": direction,
        "comparison": comparison,
        "explanation": explanation,
        "steps": steps,
        "summary": f"Net reaction proceeds {direction} ({comparison})",
    }


def _poly_mul(a: List[float], b: List[float]) -> List[float]:
    out = [0.0] * (len(a) + len(b) - 1)
    for i, x in enumerate(a):
        for j, y in enumerate(b):
            out[i + j] += x * y
    return out


def _poly_pow_linear(c0: float, slope: float, exponent: int) -> List[float]:
    poly = [1.0]
    for _ in range(exponent):
        poly = _poly_mul(poly, [c0, slope])
    return poly


def _poly_eval(coeffs: Sequence[float], x: float) -> float:
    acc = 0.0
    for c in reversed(coeffs):
        acc = acc * x + c
    return acc


def _poly_trim(coeffs: List[float]) -> List[float]:
    out = list(coeffs)
    scale = max((abs(c) for c in out), default=0.0)
    tol = 1e-14 * max(1.0, scale)
    while len(out) > 1 and abs(out[-1]) <= tol:
        out.pop()
    return out


def _solve_quadratic(a: float, b: float, c: float) -> Tuple[List[float], str]:
    """Return real roots of a x^2 + b x + c = 0 using a stable formula."""
    if abs(a) < 1e-300:
        if abs(b) < 1e-300:
            return [], "none"
        return [-c / b], "linear"
    disc = b * b - 4 * a * c
    if disc < 0:
        if disc > -1e-12 * max(1.0, b * b, abs(4 * a * c)):
            disc = 0.0
        else:
            return [], "complex"
    sq = math.sqrt(disc)
    if sq == 0:
        return [-b / (2 * a)], "double"
    q = -0.5 * (b + math.copysign(sq, b))
    roots = []
    if q != 0:
        roots.append(q / a)
        roots.append(c / q)
    else:
        roots.append((-b + sq) / (2 * a))
        roots.append((-b - sq) / (2 * a))
    return sorted(roots), "two"


def solve_ice(equation: str, K: float, initial: Optional[Dict[str, Any]] = None,
              rtol: float = 1e-12) -> Dict[str, Any]:
    """Solve an equilibrium (ICE) problem for the extent of reaction x.

    ``K`` is Kc (concentrations in mol/L).  ``initial`` maps species formulae
    (optionally with phase) to initial concentrations; missing species start at
    zero.  The method is analytic (linear/quadratic) when the mass-action
    equation is at most quadratic in x and bracketed bisection otherwise.
    Pure solids and liquids are omitted from the equilibrium expression, so a
    reaction such as ``CaCO3(s) <=> CaO(s) + CO2(g)`` is solved for [CO2].
    """
    K = float(K)
    if K <= 0:
        raise ThermoError("Equilibrium constant K must be positive.")
    parsed = parse_reaction(equation)
    coefs = parsed["integer_coefficients"]
    n_r = parsed["n_reactants"]
    active: List[Dict[str, Any]] = []
    all_sigs = set()
    for idx, (term, c) in enumerate(zip(parsed["terms"], coefs)):
        p = term["parsed"]
        all_sigs.add(p["signature"])
        if _is_omitted(p["state"]):
            continue
        active.append({
            "idx": idx,
            "parsed": p,
            "display": p["display"],
            "nu": float(c) if idx >= n_r else -float(c),
            "is_product": idx >= n_r,
            "coefficient": c,
        })
    if not active:
        raise ThermoError("No dissolved or gaseous species participate in this equilibrium.")
    products = [a for a in active if a["is_product"]]
    reactants = [a for a in active if not a["is_product"]]
    init_values: Dict[int, float] = {a["idx"]: 0.0 for a in active}
    if initial:
        if not isinstance(initial, dict):
            raise ThermoError("initial must be an object mapping species to concentrations.")
        parsed_inputs = []
        for k, v in initial.items():
            try:
                p = parse_formula(k)
            except ThermoError:
                raise ThermoError(f"Could not parse species '{k}' in initial concentrations.")
            if p["signature"] not in all_sigs:
                raise ThermoError(f"Species '{k}' in initial concentrations is not part of the equilibrium.")
            parsed_inputs.append((k, p["signature"], p["state"], float(v)))
        for a in active:
            sig = a["parsed"]["signature"]
            val = None
            for k, isig, istate, v in parsed_inputs:
                if isig == sig and (a["parsed"]["state"] is None or istate == a["parsed"]["state"]):
                    val = v
                    break
            if val is None:
                for k, isig, istate, v in parsed_inputs:
                    if isig == sig:
                        val = v
                        break
            if val is not None:
                init_values[a["idx"]] = float(val)
    for a in active:
        a["c0"] = init_values[a["idx"]]
        if a["c0"] < 0:
            raise ThermoError(f"Initial concentration for {a['display']} cannot be negative.")

    x_lo = -float("inf")
    x_hi = float("inf")
    for a in active:
        if a["nu"] > 0:
            bound = -a["c0"] / a["nu"]
            if bound > x_lo:
                x_lo = bound
        else:
            bound = a["c0"] / (-a["nu"])
            if bound < x_hi:
                x_hi = bound
    has_lo = x_lo != -float("inf")
    has_hi = x_hi != float("inf")
    eps = 1e-12

    def Q_of(x: float) -> float:
        num = 1.0
        den = 1.0
        for a in active:
            c = a["c0"] + a["nu"] * x
            if c < 0 and c > -1e-12:
                c = 0.0
            if a["is_product"]:
                num *= c ** a["coefficient"]
            else:
                den *= c ** a["coefficient"]
        if den == 0:
            return float("inf")
        return num / den

    def logQ_minus_logK(x: float) -> float:
        total = 0.0
        for a in active:
            c = a["c0"] + a["nu"] * x
            if c <= 0:
                c = 1e-300
            total += a["nu"] * math.log(c)
        return total - math.log(K)

    Q0 = Q_of(0.0)
    if math.isinf(Q0):
        direction = "reverse"
    elif Q0 == 0.0:
        direction = "forward"
    elif abs(Q0 - K) <= rtol * max(K, 1e-300):
        direction = "equilibrium"
    elif Q0 < K:
        direction = "forward"
    else:
        direction = "reverse"
    x: Optional[float] = 0.0 if direction == "equilibrium" else None

    # Polynomial N(x) - K D(x) = 0
    N_poly = [1.0]
    for a in products:
        N_poly = _poly_mul(N_poly, _poly_pow_linear(a["c0"], a["nu"], a["coefficient"]))
    D_poly = [1.0]
    for a in reactants:
        D_poly = _poly_mul(D_poly, _poly_pow_linear(a["c0"], -abs(a["nu"]), a["coefficient"]))
    deg = max(len(N_poly), len(D_poly)) - 1
    P_poly = [0.0] * (deg + 1)
    for i, c in enumerate(N_poly):
        P_poly[i] += c
    for i, c in enumerate(D_poly):
        P_poly[i] -= K * c
    P_poly = _poly_trim(P_poly)
    degree = len(P_poly) - 1

    method = "bisection"
    poly_info: Optional[Dict[str, Any]] = None
    if x is None:
        if direction == "forward" and has_hi and x_hi <= eps:
            raise ThermoError("A reactant is initially zero, so the reaction cannot proceed forward.")
        if direction == "reverse" and has_lo and x_lo >= -eps:
            raise ThermoError("No products are present initially, so the reverse reaction cannot proceed.")
        roots: List[float] = []
        if degree == 1:
            a1, a0 = P_poly[1], P_poly[0]
            if abs(a1) > 0:
                roots = [-a0 / a1]
            method = "linear"
        elif degree == 2:
            a2, a1, a0 = P_poly[2], P_poly[1], P_poly[0]
            roots, _ = _solve_quadratic(a2, a1, a0)
            method = "quadratic"
            poly_info = {"a": a2, "b": a1, "c": a0}
        if degree in (1, 2):
            valid = []
            for r in roots:
                if has_lo and r < x_lo - 1e-9:
                    continue
                if has_hi and r > x_hi + 1e-9:
                    continue
                ok = True
                for a in active:
                    if a["c0"] + a["nu"] * r < -1e-9:
                        ok = False
                        break
                if ok:
                    if has_lo:
                        r = max(r, x_lo)
                    if has_hi:
                        r = min(r, x_hi)
                    valid.append(r)
            if valid:
                valid.sort(key=lambda r: abs(logQ_minus_logK(r)))
                x = valid[0]
            else:
                method = "bisection"
        if x is None:
            if direction == "forward":
                a_bound = 0.0
                b_bound = x_hi if has_hi else 1.0
                if not has_hi:
                    guard = 0
                    while logQ_minus_logK(b_bound) < 0:
                        b_bound *= 2.0
                        guard += 1
                        if guard > 200:
                            raise ThermoError("Could not bracket the equilibrium root; check K and initial concentrations.")
            else:
                a_bound = x_lo if has_lo else -1.0
                b_bound = 0.0
                if not has_lo:
                    guard = 0
                    while logQ_minus_logK(a_bound) > 0:
                        a_bound *= 2.0
                        guard += 1
                        if guard > 200:
                            raise ThermoError("Could not bracket the equilibrium root; check K and initial concentrations.")
            fa = logQ_minus_logK(a_bound)
            for _ in range(250):
                mid = 0.5 * (a_bound + b_bound)
                fm = logQ_minus_logK(mid)
                if fm == 0 or abs(b_bound - a_bound) <= 1e-14 * max(1.0, abs(mid)):
                    a_bound = b_bound = mid
                    break
                if (fa < 0 and fm < 0) or (fa > 0 and fm > 0):
                    a_bound, fa = mid, fm
                else:
                    b_bound = mid
            x = 0.5 * (a_bound + b_bound)
            method = "bisection"
    x = float(x)
    if abs(x) < 1e-15:
        x = 0.0
    equilibrium: Dict[str, float] = {}
    ice_rows = []
    for a in active:
        c_eq = a["c0"] + a["nu"] * x
        if c_eq < 0 and c_eq > -1e-9:
            c_eq = 0.0
        equilibrium[a["display"]] = c_eq
        nu = a["nu"]
        _sign = "+" if nu > 0 else "−"
        _mag = abs(nu)
        change = _sign + ("x" if _mag == 1 else f"{_mag:g}x")
        ice_rows.append({
            "species": a["display"],
            "initial": a["c0"],
            "change_coefficient": nu,
            "change": change,
            "equilibrium": c_eq,
        })
    Q_eq = Q_of(x)
    residual = abs(Q_eq - K) / K if K else 0.0
    poly_text = None
    if degree >= 1:
        terms_poly = []
        for power in range(degree, -1, -1):
            c = P_poly[power]
            if abs(c) < 1e-300:
                continue
            label = f"x^{power}" if power > 1 else ("x" if power == 1 else "")
            terms_poly.append(f"{c:+.6g}{label}")
        poly_text = " ".join(terms_poly) + " = 0" if terms_poly else "0 = 0"
    steps = [
        {"rule": "Balanced equation", "detail": parsed["balanced_equation"]},
        {"rule": "Equilibrium expression", "detail": f"K = {equilibrium_expression(equation)['kc_expression']}"},
        {"rule": "ICE table",
         "detail": "; ".join(f"{r['species']}: initial {_fmt(r['initial'])}, change {r['change']}, equilibrium {_fmt(r['equilibrium'])}" for r in ice_rows)},
    ]
    if poly_text:
        steps.append({"rule": "Substitute into K", "detail": f"{poly_text} (degree {degree} in x)"})
    steps.extend([
        {"rule": "Solve for x", "detail": f"x = {_fmt(x)} mol/L ({method}); Q(0) = {_fmt(Q0) if math.isfinite(Q0) else '∞'}, K = {_fmt(K)} → {direction}"},
        {"rule": "Equilibrium concentrations", "detail": ", ".join(f"{k} = {_fmt(v)} M" for k, v in equilibrium.items())},
        {"rule": "Check", "detail": f"Q at equilibrium = {_fmt(Q_eq)} (residual {residual:.2e})"},
    ])
    return {
        "ok": True,
        "tool": "solve_ice",
        "equation": parsed["balanced_equation"],
        "K": K,
        "x": x,
        "direction": direction,
        "method": method,
        "polynomial_degree": degree,
        "polynomial": poly_text,
        "quadratic": poly_info,
        "initial": {a["display"]: a["c0"] for a in active},
        "change": {a["display"]: a["nu"] for a in active},
        "equilibrium": equilibrium,
        "Q0": Q0 if math.isfinite(Q0) else None,
        "Q0_infinite": bool(math.isinf(Q0)),
        "Q_equilibrium": Q_eq,
        "residual": residual,
        "ice": ice_rows,
        "steps": steps,
        "summary": f"x = {_fmt(x)} mol/L; " + ", ".join(f"[{k}] = {_fmt(v)} M" for k, v in equilibrium.items()),
    }


def _solve_linear_system(matrix: Sequence[Sequence[float]], rhs: Sequence[float]) -> List[float]:
    """Solve a square linear system by Gauss-Jordan elimination with partial pivoting."""
    n = len(rhs)
    if n == 0:
        return []
    aug = [[float(matrix[i][j]) for j in range(n)] + [float(rhs[i])] for i in range(n)]
    for col in range(n):
        pivot = col
        best = abs(aug[col][col])
        for r in range(col + 1, n):
            value = abs(aug[r][col])
            if value > best:
                best = value
                pivot = r
        if best < 1e-300:
            raise ThermoError("Singular linear system while solving coupled equilibria.")
        if pivot != col:
            aug[col], aug[pivot] = aug[pivot], aug[col]
        pv = aug[col][col]
        for j in range(col, n + 1):
            aug[col][j] /= pv
        for r in range(n):
            if r != col and aug[r][col] != 0.0:
                factor = aug[r][col]
                for j in range(col, n + 1):
                    aug[r][j] -= factor * aug[col][j]
    return [aug[i][n] for i in range(n)]


def _conservation_basis(nu: Sequence[Sequence[float]]) -> Tuple[List[List[float]], int]:
    """Basis of left null space of the species-by-reaction stoichiometry matrix.

    ``nu`` is an ``ns`` by ``m`` matrix whose column ``j`` holds the
    stoichiometric coefficients of reaction ``j`` (positive for products,
    negative for reactants).  The returned vectors ``a`` satisfy ``a^T nu = 0``
    so that ``a^T c`` is conserved by every reaction in the system.
    """
    ns = len(nu)
    m = len(nu[0]) if ns else 0
    # Reduced row echelon form of nu^T (m rows, ns columns).
    rows = [[float(nu[i][j]) for i in range(ns)] for j in range(m)]
    pivots: List[int] = []
    row = 0
    for col in range(ns):
        if row >= m:
            break
        pivot = -1
        best = 1e-12
        for r in range(row, m):
            value = abs(rows[r][col])
            if value > best:
                best = value
                pivot = r
        if pivot < 0:
            continue
        if pivot != row:
            rows[row], rows[pivot] = rows[pivot], rows[row]
        pv = rows[row][col]
        rows[row] = [v / pv for v in rows[row]]
        for r in range(m):
            if r != row and rows[r][col] != 0.0:
                factor = rows[r][col]
                rows[r] = [rows[r][j] - factor * rows[row][j] for j in range(ns)]
        pivots.append(col)
        row += 1
    rank = row
    pivot_set = set(pivots)
    basis: List[List[float]] = []
    for free in range(ns):
        if free in pivot_set:
            continue
        a = [0.0] * ns
        a[free] = 1.0
        for r, p in enumerate(pivots):
            a[p] = -rows[r][free]
        basis.append(a)
    return basis, rank


def _normalize_coupled_equilibria(equilibria: Any) -> List[Tuple[str, str, float]]:
    """Accept lists, mappings and option objects of equilibria entries."""
    if isinstance(equilibria, dict) and isinstance(
        equilibria.get("equilibria", equilibria.get("reactions")), (list, tuple)
    ):
        equilibria = equilibria.get("equilibria", equilibria.get("reactions"))
    items: List[Tuple[str, str, float]] = []
    if isinstance(equilibria, dict):
        for name, entry in equilibria.items():
            label = str(name)
            if isinstance(entry, dict):
                eq = entry.get("equation", entry.get("reaction"))
                kval = entry.get("K", entry.get("Kc"))
            elif isinstance(entry, (list, tuple)) and len(entry) == 2:
                eq, kval = entry
            else:
                raise ThermoError(
                    f"Equilibrium '{label}' must be an equation with its K value "
                    "({'equation': ..., 'K': ...} or [equation, K])."
                )
            items.append((label, eq, kval))
    elif isinstance(equilibria, (list, tuple)):
        for idx, entry in enumerate(equilibria):
            default_label = f"R{idx + 1}"
            if isinstance(entry, dict):
                eq = entry.get("equation", entry.get("reaction"))
                kval = entry.get("K", entry.get("Kc"))
                label = str(entry.get("label") or entry.get("name") or default_label)
            elif isinstance(entry, (list, tuple)) and len(entry) == 2:
                eq, kval = entry
                label = default_label
            else:
                raise ThermoError(
                    "Each equilibrium must be an equation with its K value "
                    "({'equation': ..., 'K': ...} or [equation, K])."
                )
            items.append((label, eq, kval))
    else:
        raise ThermoError("equilibria must be a list of {equation, K} entries or a mapping of names to entries.")
    if not items:
        raise ThermoError("At least one equilibrium equation is required.")
    seen = set()
    out: List[Tuple[str, str, float]] = []
    for label, eq, kval in items:
        if not isinstance(eq, str) or not eq.strip():
            raise ThermoError(f"Equilibrium '{label}' needs an equation string.")
        if label in seen:
            raise ThermoError(f"Duplicate equilibrium label '{label}'.")
        seen.add(label)
        try:
            kf = float(kval)
        except (TypeError, ValueError):
            raise ThermoError(f"Equilibrium constant K for '{label}' must be a number.")
        if not math.isfinite(kf) or kf <= 0:
            raise ThermoError("Equilibrium constant K must be positive and finite.")
        out.append((label, eq, kf))
    return out


def solve_coupled_equilibria(equilibria: Any, initial: Optional[Dict[str, Any]] = None,
                             rtol: float = 1e-12, max_iterations: int = 200) -> Dict[str, Any]:
    """Solve several coupled chemical equilibria simultaneously.

    Each entry carries a balanced reversible equation and its equilibrium
    constant ``K`` (in mol/L for Kc), supplied as
    ``[{"equation": "AgCl(s) <=> Ag+(aq) + Cl-(aq)", "K": 1.8e-10}, ...]``,
    ``[(equation, K), ...]`` or a mapping of names to those entries.
    ``initial`` maps species formulae (optionally with phase) to initial
    concentrations; missing species start at zero and pure solids or liquids
    are omitted from the mass-action laws as in :func:`solve_ice`.

    The solver works in reaction extents ``x_j`` and species concentrations
    ``c_i = c0_i + sum_j nu_ij x_j``.  Species that cannot be reached from the
    initial charges are set aside, then the mass-action equations and the
    independent conservation laws of the stoichiometric matrix are solved
    together by damped Newton-Raphson in ``ln(c_i)``.  Unlike the single
    extent ICE solver this handles any number of coupled equilibria at once,
    for example solubility together with complexation and acid-base
    equilibria.

    Returns a JSON-serialisable dictionary with ``equilibrium``,
    ``initial``, ``change``, ``extents``, per-reaction ``reactions`` detail,
    ``residual``, ``iterations``, worked ``steps`` and a ``summary``.
    """
    if isinstance(equilibria, dict) and isinstance(
        equilibria.get("equilibria", equilibria.get("reactions")), (list, tuple)
    ):
        options = equilibria
        if initial is None:
            initial = options.get("initial")
        rtol = float(options.get("rtol", rtol))
        max_iterations = int(options.get("max_iterations", max_iterations))
    entries = _normalize_coupled_equilibria(equilibria)

    # Parse reactions and collect distinct active species.
    parsed_entries: List[Dict[str, Any]] = []
    all_sigs = set()
    raw_terms: List[Dict[str, Any]] = []
    for label, eq, kf in entries:
        parsed = parse_reaction(eq)
        raw_terms.append({"label": label, "parsed": parsed, "K": kf})
        for term in parsed["terms"]:
            all_sigs.add(term["parsed"]["signature"])

    # Resolve the phase convention for each chemical signature.
    sig_states: Dict[Any, set] = {}
    for item in raw_terms:
        for term in item["parsed"]["terms"]:
            p = term["parsed"]
            sig_states.setdefault(p["signature"], set()).add(p["state"])
    canonical_state: Dict[Tuple[Any, Optional[str]], Optional[str]] = {}
    for sig, states in sig_states.items():
        explicit_active = sorted(s for s in states if s is not None and not _is_omitted(s))
        if None in states and len(explicit_active) == 1:
            canonical_state[(sig, None)] = explicit_active[0]
        elif None in states and len(explicit_active) > 1:
            raise ThermoError(
                "A species is written both with and without a phase symbol while several "
                "phases are used; write the phase in every equilibrium."
            )
        else:
            canonical_state[(sig, None)] = None
        for s in explicit_active:
            canonical_state[(sig, s)] = s

    species_keys: List[Tuple[Any, Optional[str]]] = []
    species_display: List[str] = []
    species_explicit: List[bool] = []
    index_of: Dict[Tuple[Any, Optional[str]], int] = {}

    def species_index(p: Dict[str, Any]) -> int:
        canon = canonical_state.get((p["signature"], p["state"]), p["state"])
        key = (p["signature"], canon)
        if key not in index_of:
            index_of[key] = len(species_keys)
            species_keys.append(key)
            species_display.append(p["display"])
            species_explicit.append(p["state"] is not None)
        elif p["state"] is not None and not species_explicit[index_of[key]]:
            species_display[index_of[key]] = p["display"]
            species_explicit[index_of[key]] = True
        return index_of[key]

    reactions: List[Dict[str, Any]] = []
    for item in raw_terms:
        parsed = item["parsed"]
        coefs = parsed["integer_coefficients"]
        n_r = parsed["n_reactants"]
        net: Dict[int, float] = {}
        for idx, (term, c) in enumerate(zip(parsed["terms"], coefs)):
            p = term["parsed"]
            if _is_omitted(p["state"]):
                continue
            si = species_index(p)
            nu = float(c) if idx >= n_r else -float(c)
            net[si] = net.get(si, 0.0) + nu
        active_terms = [(si, nu) for si, nu in net.items() if nu != 0.0]
        if not active_terms:
            raise ThermoError("No dissolved or gaseous species participate in this equilibrium.")
        reactions.append({
            "label": item["label"],
            "equation": parsed["balanced_equation"],
            "K": item["K"],
            "active": active_terms,
            "parsed": parsed,
        })
    n_species = len(species_keys)

    # Initial concentrations.
    c0 = [0.0] * n_species
    if initial is not None:
        if not isinstance(initial, dict):
            raise ThermoError("initial must be an object mapping species to concentrations.")
        for key, value in initial.items():
            try:
                p = parse_formula(key)
            except ThermoError:
                raise ThermoError(f"Could not parse species '{key}' in initial concentrations.")
            if p["signature"] not in all_sigs:
                raise ThermoError(f"Species '{key}' in initial concentrations is not part of the equilibrium.")
            try:
                val = float(value)
            except (TypeError, ValueError):
                raise ThermoError(f"Initial concentration for '{key}' must be a number.")
            if not math.isfinite(val):
                raise ThermoError(f"Initial concentration for '{key}' must be a number.")
            if val < 0:
                raise ThermoError(f"Initial concentration for '{key}' cannot be negative.")
            matches = [i for i, (sig, _st) in enumerate(species_keys) if sig == p["signature"]]
            if p["state"] is not None:
                exact = [i for i in matches if species_keys[i][1] == p["state"]]
                matches = exact
            elif len(matches) > 1:
                raise ThermoError(
                    f"Species '{key}' in initial concentrations needs a phase symbol because "
                    "several phases are present."
                )
            for i in matches:
                c0[i] = val

    # Species reachable from the initial charges (reaction closure).
    available = {i for i in range(n_species) if c0[i] > 0.0}
    changed = True
    while changed:
        changed = False
        for rxn in reactions:
            reactants = {si for si, nu in rxn["active"] if nu < 0.0}
            products = {si for si, nu in rxn["active"] if nu > 0.0}
            if reactants <= available and not products <= available:
                available |= products
                changed = True
            if products <= available and not reactants <= available:
                available |= reactants
                changed = True
    keep = []
    inactive_labels: List[str] = []
    for j, rxn in enumerate(reactions):
        species_set = {si for si, _nu in rxn["active"]}
        if species_set <= available:
            keep.append(j)
        else:
            inactive_labels.append(rxn["label"])
    closure = [i for i in range(n_species) if i in available]
    ns = len(closure)
    pos = {si: k for k, si in enumerate(closure)}
    m = len(keep)
    c0s = [c0[i] for i in closure]

    extents = [0.0] * len(reactions)
    equilibrium = list(c0)
    iterations = 0
    max_log_residual = 0.0
    max_relative_residual = 0.0
    reaction_details: List[Dict[str, Any]] = []
    final_y: Optional[List[float]] = None
    reaction_logs: List[Optional[float]] = [None] * len(reactions)

    if m > 0:
        N = [[0.0] * m for _ in range(ns)]
        logs = []
        for jj, j in enumerate(keep):
            rxn = reactions[j]
            logs.append(math.log(rxn["K"]))
            reaction_logs[j] = logs[-1]
            for si, nu in rxn["active"]:
                N[pos[si]][jj] += nu
        basis, rank = _conservation_basis(N)
        if rank < m:
            raise ThermoError(
                f"The {m} equilibrium reactions are linearly dependent (rank {rank}); "
                "remove redundant equilibria before solving."
            )
        bcons = [sum(a[i] * c0s[i] for i in range(ns)) for a in basis]
        c_est = sum(v for v in c0s if v > 0.0)
        for jj, j in enumerate(keep):
            rxn = reactions[j]
            reacts = [nu for _si, nu in rxn["active"] if nu < 0.0]
            prods = [nu for _si, nu in rxn["active"] if nu > 0.0]
            if not reacts and prods:
                c_est = max(c_est, math.exp(min(700.0, math.log(rxn["K"]) / sum(prods))))
            elif not prods and reacts:
                c_est = max(c_est, math.exp(min(700.0, -math.log(rxn["K"]) / sum(-v for v in reacts))))
        c_est = max(c_est, 1e-12)
        cons_scale = [
            max(abs(bcons[k]), sum(abs(basis[k][i]) * c0s[i] for i in range(ns)), c_est)
            for k in range(len(basis))
        ]

        # Start from ln(c0) (or a small positive floor) projected onto the mass-action laws.
        floor_c = max(c_est * 1e-6, 1e-12)
        y0 = [math.log(c0s[i]) if c0s[i] > 0.0 else math.log(floor_c) for i in range(ns)]
        ntn = [[sum(N[i][a] * N[i][b] for i in range(ns)) for b in range(m)] for a in range(m)]
        rhs = [logs[j] - sum(N[i][j] * y0[i] for i in range(ns)) for j in range(m)]
        lam = _solve_linear_system(ntn, rhs)
        y = [min(700.0, max(-700.0, y0[i] + sum(N[i][j] * lam[j] for j in range(m)))) for i in range(ns)]

        def raw_residual(yv: Sequence[float]) -> Tuple[List[float], List[float]]:
            c = [math.exp(v) for v in yv]
            r = [0.0] * ns
            for j in range(m):
                r[j] = sum(N[i][j] * yv[i] for i in range(ns)) - logs[j]
            for k, a in enumerate(basis):
                r[m + k] = sum(a[i] * c[i] for i in range(ns)) - bcons[k]
            return r, c

        def merit_of(r: Sequence[float]) -> float:
            total = 0.0
            for j in range(m):
                total += r[j] * r[j]
            for k in range(len(basis)):
                v = r[m + k] / cons_scale[k]
                total += v * v
            return total

        def is_converged(r: Sequence[float], c: Sequence[float]) -> bool:
            for j in range(m):
                if abs(r[j]) > rtol:
                    return False
            for k, a in enumerate(basis):
                denom = max(abs(bcons[k]), sum(abs(a[i]) * c[i] for i in range(ns)), 1e-300)
                if abs(r[m + k]) > rtol * denom:
                    return False
            return True

        converged = False
        for it in range(max_iterations):
            r, c = raw_residual(y)
            if is_converged(r, c):
                iterations = it
                converged = True
                break
            merit = merit_of(r)
            J = [[0.0] * ns for _ in range(ns)]
            for j in range(m):
                for i in range(ns):
                    J[j][i] = N[i][j]
            for k, a in enumerate(basis):
                for i in range(ns):
                    J[m + k][i] = a[i] * c[i]
            d = _solve_linear_system(J, [-v for v in r])
            md = max(abs(v) for v in d)
            alpha = min(1.0, 30.0 / md) if md > 30.0 else 1.0
            accepted = False
            for _ in range(80):
                yn = [y[i] + alpha * d[i] for i in range(ns)]
                if all(-700.0 < v < 700.0 for v in yn):
                    rn, _cn = raw_residual(yn)
                    if merit_of(rn) <= (1.0 - 1e-4 * alpha) * merit:
                        y = yn
                        accepted = True
                        break
                alpha *= 0.5
            if not accepted:
                y = [min(700.0, max(-700.0, y[i] + alpha * d[i])) for i in range(ns)]
        if not converged:
            r, c = raw_residual(y)
            worst = max((abs(v) for v in r), default=0.0)
            raise ThermoError(
                f"Coupled equilibrium did not converge within {max_iterations} iterations "
                f"(largest residual {worst:.3e})."
            )
        final_y = list(y)
        c_eq = [math.exp(v) for v in y]
        for k, si in enumerate(closure):
            equilibrium[si] = c_eq[k]
        # Reaction extents from c - c0 = N x (least squares on full-rank N).
        ntn = [[sum(N[i][a] * N[i][b] for i in range(ns)) for b in range(m)] for a in range(m)]
        rhs_x = [sum(N[i][j] * (c_eq[i] - c0s[i]) for i in range(ns)) for j in range(m)]
        x_vals = _solve_linear_system(ntn, rhs_x)
        for jj, j in enumerate(keep):
            extents[j] = x_vals[jj]
        max_log_residual = 0.0
        max_relative_residual = 0.0
        for jj, j in enumerate(keep):
            log_q = sum(nu * y[pos[si]] for si, nu in reactions[j]["active"])
            delta_log = log_q - logs[jj]
            max_relative_residual = max(max_relative_residual, abs(math.expm1(delta_log)))
            max_log_residual = max(max_log_residual, abs(delta_log))

    # Per-reaction report in input order.
    for j, rxn in enumerate(reactions):
        kf = rxn["K"]
        num = 1.0
        den = 1.0
        for si, nu in rxn["active"]:
            if nu > 0:
                num *= c0[si] ** nu
            else:
                den *= c0[si] ** (-nu)
        q0_infinite = den == 0.0
        q0 = None if q0_infinite else num / den
        is_active = j in keep
        if not is_active:
            direction = "inactive"
            q_val = None
            resid = None
        else:
            log_q = sum(nu * final_y[pos[si]] for si, nu in rxn["active"])
            delta_log = log_q - reaction_logs[j]
            q_val = kf * math.exp(delta_log)
            if not math.isfinite(q_val):
                q_val = kf
            resid = abs(math.expm1(delta_log))
            if q0_infinite:
                direction = "reverse"
            elif q0 == 0.0:
                direction = "forward"
            elif abs(q0 - kf) <= rtol * max(kf, 1e-300):
                direction = "equilibrium"
            elif q0 < kf:
                direction = "forward"
            else:
                direction = "reverse"
        reaction_details.append({
            "label": rxn["label"],
            "equation": rxn["equation"],
            "K": kf,
            "status": "active" if is_active else "inactive",
            "direction": direction,
            "extent": extents[j],
            "Q0": q0,
            "Q0_infinite": bool(q0_infinite),
            "Q": q_val,
            "residual": resid,
        })

    def _clean(v: float) -> float:
        return 0.0 if abs(v) < 1e-300 else v

    equilibrium_map = {species_display[i]: _clean(equilibrium[i]) for i in range(n_species)}
    initial_map = {species_display[i]: _clean(c0[i]) for i in range(n_species)}
    change_map = {species_display[i]: _clean(equilibrium[i] - c0[i]) for i in range(n_species)}
    extent_map = {rxn["label"]: _clean(extents[j]) for j, rxn in enumerate(reactions)}

    steps: List[Dict[str, str]] = [
        {"rule": "Balanced equations", "detail": "; ".join(rxn["equation"] for rxn in reactions)},
    ]
    if m > 0:
        cons_text = []
        for k, a in enumerate(basis):
            terms_txt = []
            for i in range(ns):
                if abs(a[i]) < 1e-15:
                    continue
                coef = a[i]
                mag = abs(coef)
                prefix = "" if abs(mag - 1.0) < 1e-12 else f"{_fmt(mag)} "
                sign = "+" if coef > 0 else "−"
                terms_txt.append((sign, prefix, species_display[closure[i]]))
            if terms_txt:
                first_sign, first_prefix, first_sp = terms_txt[0]
                head = ("−" if first_sign == "−" else "") + first_prefix + f"[{first_sp}]"
                tail = "".join(f" {sign} {prefix}[{sp}]" for sign, prefix, sp in terms_txt[1:])
                cons_text.append(f"{head}{tail} = {_fmt(bcons[k])}")
        steps.append({
            "rule": "Simultaneous equilibria",
            "detail": f"{m} coupled equilibria in {ns} dissolved or gaseous species; "
                      "solve all mass-action equations together.",
        })
        if cons_text:
            steps.append({"rule": "Conservation laws", "detail": "; ".join(cons_text)})
        steps.append({
            "rule": "Solve the coupled system",
            "detail": f"Newton-Raphson in ln(concentration) converged in {iterations} iterations "
                      f"(max |ln(Q/K)| = {_fmt(max_log_residual)}).",
        })
        steps.append({
            "rule": "Equilibrium concentrations",
            "detail": ", ".join(f"[{species_display[i]}] = {_fmt(_clean(equilibrium[i]))} M" for i in range(n_species)),
        })
        steps.append({
            "rule": "Check",
            "detail": f"Q_j = K_j for {m} active equilibria (max relative residual {_fmt(max_relative_residual)}).",
        })
    else:
        steps.append({
            "rule": "No equilibrium can proceed",
            "detail": "Every equilibrium is missing a reactant or product with zero initial concentration.",
        })
        steps.append({
            "rule": "Equilibrium concentrations",
            "detail": ", ".join(f"[{species_display[i]}] = {_fmt(_clean(equilibrium[i]))} M" for i in range(n_species)),
        })
    if inactive_labels:
        steps.append({"rule": "Inactive equilibria", "detail": ", ".join(inactive_labels)})

    summary = "; ".join(
        f"[{species_display[i]}] = {_fmt(_clean(equilibrium[i]))} M" for i in range(n_species)
    )
    return {
        "ok": True,
        "tool": "solve_coupled_equilibria",
        "equations": [rxn["equation"] for rxn in reactions],
        "equilibrium": equilibrium_map,
        "initial": initial_map,
        "change": change_map,
        "extents": extent_map,
        "reactions": reaction_details,
        "inactive_reactions": inactive_labels,
        "residual": max_relative_residual,
        "max_log_residual": max_log_residual,
        "iterations": iterations,
        "converged": True,
        "method": "Newton-Raphson in log-concentrations with conservation laws",
        "steps": steps,
        "summary": summary,
    }


def van_t_hoff(K1: Optional[float] = None, T1: Optional[float] = None,
               K2: Optional[float] = None, T2: Optional[float] = None,
               dH_kJ: Optional[float] = None) -> Dict[str, Any]:
    """van't Hoff equation: ln(K2/K1) = -(Delta H/R)(1/T2 - 1/T1).

    Supply both temperatures and one K, or both K values and one temperature,
    together with ``dH_kJ`` (assumed constant over the interval).
    """
    if dH_kJ is None:
        raise ThermoError("van_t_hoff needs dH_kJ (reaction enthalpy in kJ/mol).")
    dH = float(dH_kJ)
    vals = {"K1": K1, "T1": T1, "K2": K2, "T2": T2}
    missing = [k for k, v in vals.items() if v is None]
    if len(missing) != 1:
        raise ThermoError("van_t_hoff needs exactly three of K1, T1, K2, T2.")
    target = missing[0]
    solved = None
    if target == "K2":
        K1f, T1f, T2f = float(K1), float(T1), float(T2)
        if K1f <= 0 or T1f <= 0 or T2f <= 0:
            raise ThermoError("K1, T1 and T2 must be positive.")
        ln_ratio = -(dH * 1000.0 / R_GAS) * (1.0 / T2f - 1.0 / T1f)
        K2 = K1f * math.exp(ln_ratio)
        solved = {"K1": K1f, "T1": T1f, "T2": T2f, "K2": K2, "ln_ratio": ln_ratio}
    elif target == "K1":
        K2f, T1f, T2f = float(K2), float(T1), float(T2)
        if K2f <= 0 or T1f <= 0 or T2f <= 0:
            raise ThermoError("K2, T1 and T2 must be positive.")
        ln_ratio = -(dH * 1000.0 / R_GAS) * (1.0 / T2f - 1.0 / T1f)
        K1 = K2f * math.exp(-ln_ratio)
        solved = {"K1": K1, "T1": T1f, "T2": T2f, "K2": K2f, "ln_ratio": ln_ratio}
    elif target == "T2":
        K1f, K2f, T1f = float(K1), float(K2), float(T1)
        if K1f <= 0 or K2f <= 0 or T1f <= 0:
            raise ThermoError("K1, K2 and T1 must be positive.")
        if abs(dH) < 1e-15:
            if abs(K2f - K1f) > 1e-12 * K1f:
                raise ThermoError("With ΔH = 0, K2 must equal K1 at every temperature.")
            T2 = T1f
            ln_ratio = 0.0
        else:
            ln_ratio = math.log(K2f / K1f)
            inv_T2 = 1.0 / T1f - (R_GAS / (dH * 1000.0)) * ln_ratio
            if inv_T2 <= 0:
                raise ThermoError("The van't Hoff equation has no positive solution for T2 with these data.")
            T2 = 1.0 / inv_T2
        solved = {"K1": K1f, "T1": T1f, "T2": T2, "K2": K2f, "ln_ratio": ln_ratio}
    else:  # T1
        K1f, K2f, T2f = float(K1), float(K2), float(T2)
        if K1f <= 0 or K2f <= 0 or T2f <= 0:
            raise ThermoError("K1, K2 and T2 must be positive.")
        if abs(dH) < 1e-15:
            T1 = T2f
            ln_ratio = 0.0
        else:
            ln_ratio = math.log(K2f / K1f)
            inv_T1 = 1.0 / T2f + (R_GAS / (dH * 1000.0)) * ln_ratio
            if inv_T1 <= 0:
                raise ThermoError("The van't Hoff equation has no positive solution for T1 with these data.")
            T1 = 1.0 / inv_T1
        solved = {"K1": K1f, "T1": T1, "T2": T2f, "K2": K2f, "ln_ratio": ln_ratio}
    ln_ratio = solved["ln_ratio"]
    steps = [
        {"rule": "van't Hoff equation", "detail": "ln(K2/K1) = −(ΔH/R)(1/T2 − 1/T1)"},
        {"rule": "Substitute", "detail": f"ΔH = {dH:g} kJ/mol; T1 = {solved['T1']:g} K; T2 = {solved['T2']:g} K; ln(K2/K1) = {ln_ratio:.6g}"},
        {"rule": "Solve", "detail": f"K1 = {_fmt(solved['K1'])}, K2 = {_fmt(solved['K2'])}" + (f"; {target} = {_fmt(solved[target])}" if target in ("K1", "K2", "T1", "T2") else "")},
    ]
    return {
        "ok": True,
        "tool": "van_t_hoff",
        "solved_for": target,
        "K1": solved["K1"],
        "T1_K": solved["T1"],
        "K2": solved["K2"],
        "T2_K": solved["T2"],
        "dH_kJ": dH,
        "ln_K_ratio": ln_ratio,
        "steps": steps,
        "summary": f"{target} = {_fmt(solved[target])}" + ("" if target.startswith("T") else "") +
                   f" (K1 = {_fmt(solved['K1'])}, K2 = {_fmt(solved['K2'])})",
    }


# ---------------------------------------------------------------------------
# Electrochemistry
# ---------------------------------------------------------------------------

def _parse_half_reaction(text: str) -> Dict[str, Any]:
    """Parse a half-reaction string into species terms and electron count."""
    parsed = parse_reaction(text)
    # Electron terms are not in the species database; split them out
    left = []
    right = []
    n_e = 0
    for idx, term in enumerate(parsed["terms"]):
        p = term["parsed"]
        coef = float(parsed["coefficients"][idx])
        if p.get("is_electron") or p["formula"] in ("e", ""):
            n_e += coef
            continue
        (right if idx >= parsed["n_reactants"] else left).append((p, coef))
    if n_e != int(n_e) or n_e <= 0:
        raise ThermoError(f"Half-reaction '{text}' must contain a positive whole number of electrons.")
    n_e = int(n_e)
    # Verify atom and charge balance including electrons
    totals: Dict[str, float] = {}
    charge = 0.0
    for idx, term in enumerate(parsed["terms"]):
        p = term["parsed"]
        c = float(parsed["coefficients"][idx])
        sign = -1.0 if idx < parsed["n_reactants"] else 1.0
        for el, cnt in p["elements"].items():
            totals[el] = totals.get(el, 0.0) + sign * c * cnt
        charge += sign * c * p["charge"]
    if any(abs(v) > 1e-9 for v in totals.values()) or abs(charge) > 1e-9:
        raise ThermoError(f"Half-reaction '{text}' is not balanced.")
    return {"left": left, "right": right, "n_electrons": n_e, "parsed": parsed}


def _pot_parse(pot: Dict[str, Any]) -> Dict[str, Any]:
    if "_parsed" not in pot:
        item = dict(pot)
        item["_parsed"] = _parse_half_reaction(pot["half_reaction"])
        item["_ox_sig"] = _signature(pot["oxidized"])
        item["_red_sig"] = _signature(pot["reduced"])
        pot.clear()
        pot.update(item)
    return pot


def _find_potential_by_species(a: Tuple[Any, ...], b: Tuple[Any, ...]) -> Optional[Dict[str, Any]]:
    for raw in _POTENTIALS:
        p = _pot_parse(dict(raw))
        if {p["_ox_sig"], p["_red_sig"]} == {a, b}:
            return p
    return None


def standard_potential(spec: Any) -> Dict[str, Any]:
    """Look up a standard reduction potential by id, couple or half-reaction."""
    if isinstance(spec, dict):
        if "E0_V" in spec or "E0" in spec:
            return spec
        if "id" in spec:
            spec = spec["id"]
    text = str(spec).strip()
    if not text:
        raise ThermoError("Empty standard potential reference.")
    clean = normalize_chem_input(text)
    # Direct id match (case-insensitive, spaces removed)
    key = clean.replace(" ", "").lower()
    for raw in _POTENTIALS:
        p = _pot_parse(dict(raw))
        if p["id"].lower() == key:
            return p
        if p["id"].replace(" ", "").lower() == key:
            return p
    # Couple notation "Ox/Red" or "Ox | Red"
    sep = "/" if "/" in clean else ("|" if "|" in clean else None)
    if sep:
        parts = [x.strip() for x in clean.split(sep)]
        if len(parts) == 2 and parts[0] and parts[1]:
            try:
                s1 = _signature(parts[0])
                s2 = _signature(parts[1])
            except ThermoError:
                s1 = s2 = None
            if s1 is not None and s2 is not None:
                p = _find_potential_by_species(s1, s2)
                if p is not None:
                    return p
    # Half-reaction string
    if _ARROW_RE.search(clean):
        hr = _parse_half_reaction(clean)
        left_sigs = [sig for sig, _ in ((t[0]["signature"], t[1]) for t in hr["left"]) if sig not in (_signature("H+"), _signature("H2O"), _signature("OH-"))]
        right_sigs = [sig for sig, _ in ((t[0]["signature"], t[1]) for t in hr["right"]) if sig not in (_signature("H+"), _signature("H2O"), _signature("OH-"))]
        if left_sigs and right_sigs:
            p = _find_potential_by_species(left_sigs[0], right_sigs[0])
            if p is not None:
                return p
    raise ThermoError(f"Unknown standard potential '{text}'. Use an id such as 'Cu2+/Cu' or a couple like 'Zn2+/Zn'.")


def _combine_half_reactions(cathode: Dict[str, Any], anode: Dict[str, Any]) -> Dict[str, Any]:
    """Combine cathode reduction and anode oxidation into the overall cell reaction."""
    cp = _pot_parse(dict(cathode))
    ap = _pot_parse(dict(anode))
    nc = cp["_parsed"]["n_electrons"]
    na = ap["_parsed"]["n_electrons"]
    g = math.gcd(nc, na)
    kc = na // g   # multiplier for cathode half-reaction
    ka = nc // g   # multiplier for anode half-reaction (reversed)
    net: Dict[Tuple[Any, ...], Dict[str, Any]] = {}

    def add_side(terms, mult, sign):
        for p, coef in terms:
            key = p["signature"]
            entry = net.setdefault(key, {"display": p["display"], "formula": p["formula"], "net": 0.0, "state": p["state"]})
            entry["net"] += sign * mult * coef

    # Cathode as written: left -> right
    add_side(cp["_parsed"]["left"], kc, -1.0)
    add_side(cp["_parsed"]["right"], kc, 1.0)
    # Anode reversed: right -> left
    add_side(ap["_parsed"]["right"], ka, -1.0)
    add_side(ap["_parsed"]["left"], ka, 1.0)
    products = []
    reactants = []
    for key, entry in net.items():
        v = entry["net"]
        if abs(v) < 1e-9:
            continue
        frac = Fraction(v).limit_denominator(1000000)
        if frac > 0:
            products.append((entry, frac))
        else:
            reactants.append((entry, -frac))
    if not products or not reactants:
        raise ThermoError("The two half-reactions do not combine into a reaction.")
    # Scale to smallest integers
    all_fracs = [f for _, f in reactants] + [f for _, f in products]
    L = 1
    for f in all_fracs:
        L = _lcm(L, f.denominator)
    ints = [int(f * L) for f in all_fracs]
    gg = 0
    for v in ints:
        gg = math.gcd(gg, v)
    if gg > 1:
        ints = [v // gg for v in ints]

    def fmt(items, cs):
        return " + ".join(("" if c == 1 else str(c)) + item["display"]
                          for (item, _), c in zip(items, cs))

    lhs = fmt(reactants, ints[:len(reactants)])
    rhs = fmt(products, ints[len(reactants):])
    equation = f"{lhs} -> {rhs}"
    n_total = kc * nc

    def fmt_half(items, mult):
        return " + ".join(
            ("" if int(mult * coef) == 1 else str(int(mult * coef))) + item["display"]
            for item, coef in items
        )

    electrons_text = "e-" if n_total == 1 else f"{n_total}e-"
    oxidation_half = f"{fmt_half(ap['_parsed']['right'], ka)} -> {fmt_half(ap['_parsed']['left'], ka)} + {electrons_text}"
    reduction_half = f"{fmt_half(cp['_parsed']['left'], kc)} + {electrons_text} -> {fmt_half(cp['_parsed']['right'], kc)}"
    # Verify atom/charge balance using the balanced equation parser
    try:
        check = parse_reaction(equation)
        verified = check["verified"]
    except ThermoError:
        verified = False
    return {
        "equation": equation,
        "reactants": [item["display"] for item, _ in reactants],
        "products": [item["display"] for item, _ in products],
        "n_electrons": n_total,
        "cathode_multiplier": kc,
        "anode_multiplier": ka,
        "verified": verified,
        "oxidation_half_reaction": oxidation_half,
        "reduction_half_reaction": reduction_half,
    }


def cell_potential(cathode: Any = None, anode: Any = None, T: float = T_STD,
                   data: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Standard cell potential, overall reaction, Delta G° and K for a galvanic cell."""
    if isinstance(cathode, dict) and data is None:
        data = cathode
    if data is not None:
        if isinstance(data, dict):
            cathode = data.get("cathode", cathode)
            anode = data.get("anode", anode)
            T = data.get("T", data.get("T_K", T))
    if cathode is None or anode is None:
        raise ThermoError("cell_potential needs both cathode and anode half-reactions.")
    T = float(T)
    cat = standard_potential(cathode)
    an = standard_potential(anode)
    E0 = float(cat["E0_V"]) - float(an["E0_V"])
    combo = _combine_half_reactions(cat, an)
    n = combo["n_electrons"]
    dG_J = -n * FARADAY * E0
    dG_kJ = dG_J / 1000.0
    lnK = n * FARADAY * E0 / (R_GAS * T)
    try:
        K = math.exp(lnK)
    except OverflowError:
        K = float("inf")
    spontaneous = E0 > 0
    display = f"{E0:.2f} V"
    steps = [
        {"rule": "Cathode (reduction)", "detail": f"{cat['id']}: {combo['reduction_half_reaction']}  E° = {cat['E0_V']:+.4f} V"},
        {"rule": "Anode (oxidation)", "detail": f"{an['id']}: {combo['oxidation_half_reaction']}  E° = {an['E0_V']:+.4f} V"},
        {"rule": "Standard cell potential", "detail": f"E°cell = E°cathode − E°anode = {cat['E0_V']:g} − ({an['E0_V']:g}) = {E0:.4f} V"},
        {"rule": "Electrons transferred", "detail": f"n = {n} (LCM of {cat['n']} and {an['n']})"},
        {"rule": "Overall cell reaction", "detail": combo["equation"]},
        {"rule": "Standard Gibbs energy", "detail": f"ΔG° = −nFE° = −({n})(96485.33212)({E0:.4f}) = {dG_J:.2f} J/mol = {dG_kJ:.3f} kJ/mol"},
        {"rule": "Equilibrium constant", "detail": f"ln K = nFE°/(RT) = {lnK:.4g}; K = {_fmt(K)}"},
    ]
    return {
        "ok": True,
        "tool": "cell_potential",
        "cathode": cat["id"],
        "anode": an["id"],
        "E0_cathode_V": float(cat["E0_V"]),
        "E0_anode_V": float(an["E0_V"]),
        "E0_cell_V": E0,
        "E0_cell_display": display,
        "n_electrons": n,
        "equation": combo["equation"],
        "half_reactions": {
            "oxidation": combo["oxidation_half_reaction"],
            "reduction": combo["reduction_half_reaction"],
        },
        "oxidation_half_reaction": combo["oxidation_half_reaction"],
        "reduction_half_reaction": combo["reduction_half_reaction"],
        "latex": "\\ce{" + combo["equation"] + "}",
        "dG_kJ_per_mol": _round_sig(dG_kJ, 6),
        "K": K,
        "lnK": lnK,
        "spontaneous": spontaneous,
        "verified": combo["verified"],
        "T_K": T,
        "steps": steps,
        "summary": f"E°cell = {display}; {combo['equation']}; ΔG° = {dG_kJ:.1f} kJ/mol; K = {_fmt(K)}",
    }


def cell_from_notation(notation: str, T: float = T_STD) -> Dict[str, Any]:
    """Parse standard cell notation such as ``Zn | Zn2+ || Cu2+ | Cu``."""
    s = normalize_chem_input(notation)
    s = s.replace("‖", "||").replace("∥", "||").replace("¦¦", "||").replace("│", "|").replace("¦", "|")
    if "||" not in s:
        raise ThermoError("Cell notation needs a salt bridge '||' between the two half-cells.")
    left, right = s.split("||", 1)
    inert = {"pt", "c", "graphite", "au", "pd"}
    def tokens(side: str) -> List[str]:
        out = []
        # strip concentration annotations like (aq, 1 M) -> (aq) before splitting
        cleaned = re.sub(r"\(([^)]*?)\s*,\s*[^)]*\)", r"(\1)", side)
        cleaned = re.sub(r"\(\s*[0-9.]+\s*M\s*\)", "", cleaned)
        for tok in re.split(r"[|,]", cleaned):
            tok = tok.strip()
            if tok:
                out.append(tok)
        return out
    left_tokens = tokens(left)
    right_tokens = tokens(right)
    if not left_tokens or not right_tokens:
        raise ThermoError("Could not read the half-cells in the cell notation.")
    def match_half(tok_list: List[str], side_name: str) -> Dict[str, Any]:
        sigs = []
        for tok in tok_list:
            body, _state = _extract_state(tok)
            if body.lower() in inert:
                continue
            candidates = [body]
            if "/" in body:
                candidates.extend(x.strip() for x in body.split("/") if x.strip())
            for cand in candidates:
                try:
                    sigs.append(_signature(cand))
                except ThermoError:
                    continue
        for raw in _POTENTIALS:
            p = _pot_parse(dict(raw))
            pair = {p["_ox_sig"], p["_red_sig"]}
            if pair.issubset(set(sigs)):
                return p
        raise ThermoError(f"Could not identify the {side_name} half-reaction from {tok_list}.")
    anode = match_half(left_tokens, "left (anode)")
    cathode = match_half(right_tokens, "right (cathode)")
    res = cell_potential(cathode, anode, T=T)
    res["notation"] = str(notation)
    res["tool"] = "cell_from_notation"
    res["steps"] = [{"rule": "Cell notation", "detail": f"{notation}: left half-cell = anode (oxidation), right half-cell = cathode (reduction)"}] + res["steps"]
    return res


def nernst(data: Optional[Dict[str, Any]] = None, **kwargs: Any) -> Dict[str, Any]:
    """Nernst equation E = E° - (RT/nF) ln Q (or E° - 0.05916/n log10 Q at 298.15 K)."""
    d = dict(data or {})
    d.update(kwargs)
    E0 = d.get("E0", d.get("E0_V", d.get("E0_cell_V")))
    n = d.get("n", d.get("n_electrons"))
    T = float(d.get("T", d.get("T_K", T_STD)))
    Q = d.get("Q")
    if Q is None and d.get("equation") is not None and d.get("concentrations") is not None:
        Q = reaction_quotient(d["equation"], d["concentrations"])["Q"]
    if E0 is None or n is None or Q is None:
        raise ThermoError("nernst needs E0 (V), n (electrons) and Q (or reaction + concentrations).")
    E0 = float(E0)
    n = float(n)
    Q = float(Q)
    if n <= 0:
        raise ThermoError("n must be positive.")
    if Q <= 0:
        raise ThermoError("Reaction quotient Q must be positive for the Nernst equation.")
    if T <= 0:
        raise ThermoError("Temperature must be positive (in kelvin).")
    factor = R_GAS * T / (n * FARADAY)
    lnQ = math.log(Q)
    E = E0 - factor * lnQ
    slope_10 = 2.302585092994046 * R_GAS * T / (n * FARADAY)
    steps = [
        {"rule": "Nernst equation", "detail": "E = E° − (RT/nF) ln Q"},
        {"rule": "Substitute", "detail": f"E = {E0:g} − (8.314462618×{T:g}/({n:g}×96485.33212)) ln({_fmt(Q)})"},
        {"rule": "Evaluate", "detail": f"RT/(nF) = {factor:.6g} V; ln Q = {lnQ:.6g}; E = {E:.6g} V"},
    ]
    if abs(T - T_STD) < 1e-9:
        steps.append({"rule": "298.15 K form", "detail": f"E = E° − (0.05916 V/n) log₁₀ Q = {E0:g} − ({slope_10:.4f}) log₁₀({_fmt(Q)}) = {E:.6g} V"})
    return {
        "ok": True,
        "tool": "nernst",
        "E_V": E,
        "E0_V": E0,
        "n": n,
        "Q": Q,
        "T_K": T,
        "lnQ": lnQ,
        "nernst_factor_V": factor,
        "slope_V_per_decade": slope_10,
        "steps": steps,
        "summary": f"E = {E:.4g} V (E° = {E0:g} V, n = {n:g}, Q = {_fmt(Q)}, T = {T:g} K)",
    }


def delta_g_from_e(data: Any = None, n: Optional[float] = None, E: Optional[float] = None,
                   T: float = T_STD) -> Dict[str, Any]:
    """Delta G° = -nFE° and K = exp(nFE°/RT)."""
    if isinstance(data, dict):
        n = data.get("n", n)
        E = data.get("E", data.get("E_V", data.get("E0", E)))
        T = data.get("T", data.get("T_K", T))
    if n is None or E is None:
        raise ThermoError("delta_g_from_e needs n (electrons) and E (volts).")
    n = float(n)
    E = float(E)
    T = float(T)
    if T <= 0:
        raise ThermoError("Temperature must be positive (in kelvin).")
    dG_J = -n * FARADAY * E
    lnK = n * FARADAY * E / (R_GAS * T)
    try:
        K = math.exp(lnK)
    except OverflowError:
        K = float("inf")
    steps = [
        {"rule": "Gibbs energy from cell potential", "detail": "ΔG° = −nFE°"},
        {"rule": "Substitute", "detail": f"ΔG° = −({n:g})(96485.33212)({E:g}) = {dG_J:.2f} J/mol = {dG_J / 1000.0:.4g} kJ/mol"},
        {"rule": "Equilibrium constant", "detail": f"K = exp(nFE°/(RT)) = exp({lnK:.6g}) = {_fmt(K)}"},
    ]
    return {
        "ok": True,
        "tool": "delta_g_from_e",
        "n": n,
        "E_V": E,
        "T_K": T,
        "dG_J_per_mol": dG_J,
        "dG_kJ_per_mol": _round_sig(dG_J / 1000.0, 7),
        "lnK": lnK,
        "K": K,
        "steps": steps,
        "summary": f"ΔG° = {dG_J / 1000.0:.3f} kJ/mol; K = {_fmt(K)}",
    }


def faraday(data: Optional[Dict[str, Any]] = None, **kwargs: Any) -> Dict[str, Any]:
    """Faraday electrolysis relations: Q = I t, n(e⁻) = Q/F, m = (Q/(nF)) M.

    Provide ``n`` (electrons per formula unit) and any one of ``current_A`` with
    a time (``time_s``, ``time_min`` or ``time_h``), ``charge_C``, ``moles``,
    ``moles_electrons``, or ``mass_g`` with ``molarMass_g_per_mol``.  All
    remaining quantities are derived.
    """
    d = dict(data or {})
    d.update(kwargs)
    n = d.get("n", d.get("electrons"))
    if n is None:
        raise ThermoError("faraday needs n, the number of electrons per formula unit.")
    n = float(n)
    if n <= 0:
        raise ThermoError("n must be positive.")
    current = d.get("current_A", d.get("current"))
    time_s = d.get("time_s")
    if time_s is None and d.get("time") is not None:
        unit = str(d.get("time_unit", "s")).lower()
        mult = {"s": 1.0, "sec": 1.0, "min": 60.0, "h": 3600.0, "hr": 3600.0}.get(unit)
        if mult is None:
            raise ThermoError("time_unit must be 's', 'min' or 'h'.")
        time_s = float(d["time"]) * mult
    elif time_s is None and d.get("time_min") is not None:
        time_s = float(d["time_min"]) * 60.0
    elif time_s is None and d.get("time_h") is not None:
        time_s = float(d["time_h"]) * 3600.0
    current = float(current) if current is not None else None
    time_s = float(time_s) if time_s is not None else None
    charge = d.get("charge_C", d.get("charge"))
    charge = float(charge) if charge is not None else None
    moles = d.get("moles")
    moles = float(moles) if moles is not None else None
    moles_e = d.get("moles_electrons")
    moles_e = float(moles_e) if moles_e is not None else None
    mass = d.get("mass_g", d.get("mass"))
    mass = float(mass) if mass is not None else None
    M = d.get("molarMass_g_per_mol", d.get("molar_mass"))
    M = float(M) if M is not None else None

    estimates: List[Tuple[str, float]] = []
    if current is not None and time_s is not None:
        estimates.append(("current × time", current * time_s))
    if charge is not None:
        estimates.append(("charge_C", charge))
    if moles is not None:
        estimates.append(("moles", moles * n * FARADAY))
    if moles_e is not None:
        estimates.append(("moles_electrons", moles_e * FARADAY))
    if mass is not None and M is not None and M > 0:
        estimates.append(("mass", (mass / M) * n * FARADAY))
    if not estimates:
        raise ThermoError("faraday needs current and time, charge_C, moles, moles_electrons, or mass_g with molarMass_g_per_mol.")
    Q = estimates[0][1]
    for label, val in estimates[1:]:
        if Q == 0:
            if abs(val) > 1e-9:
                raise ThermoError(f"Inconsistent electrolysis inputs: {estimates[0][0]} gives 0 C but {label} gives {val:g} C.")
        elif abs(val - Q) > 1e-6 * max(abs(Q), abs(val)):
            raise ThermoError(f"Inconsistent electrolysis inputs: {estimates[0][0]} gives {Q:g} C but {label} gives {val:g} C.")
    moles_e = Q / FARADAY
    moles_sub = moles_e / n
    if M is not None:
        mass = moles_sub * M
    if current is not None and current != 0:
        time_s = Q / current
    if time_s is not None and time_s != 0 and current is None:
        current = Q / time_s
    steps = [
        {"rule": "Charge passed", "detail": f"Q = I t = {_fmt(Q)} C" if (current is not None and time_s is not None) else f"Q = {_fmt(Q)} C"},
        {"rule": "Moles of electrons", "detail": f"n(e⁻) = Q/F = {_fmt(Q)}/96485.33212 = {_fmt(moles_e)} mol"},
        {"rule": "Moles of substance", "detail": f"n(substance) = n(e⁻)/{n:g} = {_fmt(moles_sub)} mol"},
    ]
    if mass is not None:
        steps.append({"rule": "Mass", "detail": f"m = n(substance) × M = {_fmt(moles_sub)} × {M:g} = {_fmt(mass)} g"})
    if time_s is not None:
        steps.append({"rule": "Time", "detail": f"t = Q/I = {_fmt(Q)}/{current:g} = {_fmt(time_s)} s ({_fmt(time_s / 60.0)} min, {_fmt(time_s / 3600.0)} h)"})
    return {
        "ok": True,
        "tool": "faraday",
        "n": n,
        "charge_C": Q,
        "moles_electrons": moles_e,
        "moles_substance": moles_sub,
        "mass_g": mass,
        "molarMass_g_per_mol": M,
        "current_A": current,
        "time_s": time_s,
        "time_min": time_s / 60.0 if time_s is not None else None,
        "time_h": time_s / 3600.0 if time_s is not None else None,
        "steps": steps,
        "summary": f"Q = {_fmt(Q)} C; n(e⁻) = {_fmt(moles_e)} mol; n = {_fmt(moles_sub)} mol" +
                   (f"; m = {_fmt(mass)} g" if mass is not None else "") +
                   (f"; t = {_fmt(time_s)} s" if time_s is not None else ""),
    }


def electrolysis(data: Optional[Dict[str, Any]] = None, **kwargs: Any) -> Dict[str, Any]:
    """Alias for :func:`faraday` (Faraday electrolysis calculations)."""
    res = faraday(data, **kwargs)
    res["tool"] = "electrolysis"
    return res
