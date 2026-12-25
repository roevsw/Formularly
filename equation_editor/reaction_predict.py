"""Reaction product prediction, equation balancing and net ionic equations.

Pure standard-library Python implementation that mirrors the browser ES module
app/js/core/reaction.js. Both read the same reference tables from
data/reaction_rules.json and return the same JSON-ready result structure.

Public entry points:
    parse_formula(text) -> dict
    parse_equation(text) -> dict
    balance_equation(text) -> dict          (string "A + B -> C")
    balance_reaction(reactants, products) -> dict
    balance_or_predict(text, options=None) -> dict  (predicts products when only reactants are given)
    predict_products(input, options=None) -> dict
    net_ionic_equation(input) -> dict
    solubility(formula) -> dict
    decompose_ionic(formula) -> dict | None

Notation follows mhchem: Fe^2+, Fe^{2+} and plain Fe2+ all mean Fe(II);
MnO4^- and SO4^2- use an explicit caret; plain NH4+ and MnO4- carry a unit
charge; hydrates use a middle dot (CuSO4·5H2O); state symbols (s), (l), (g),
(aq), (cr), (am) are kept separately; a leading integer is the coefficient.
"""
from __future__ import annotations

import json
import re
from fractions import Fraction
from math import gcd
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

try:  # package import
    from .balance_core import align_preferred, choose_balance, species_signature
except ImportError:  # pragma: no cover - direct module import
    from balance_core import align_preferred, choose_balance, species_signature


try:  # imported as part of the package
    from . import reaction_names as _reaction_names
except ImportError:  # direct import when equation_editor is on sys.path
    import reaction_names as _reaction_names  # type: ignore

try:  # package import, or standalone import with equation_editor/ on sys.path
    from .resources import resource_candidates
except ImportError:  # pragma: no cover - source-tree script import
    from resources import resource_candidates

__version__ = "0.4.1.0"

def _find_data_path() -> Path:
    here = Path(__file__).resolve().parent
    candidates = [
        here.parent / "data" / "reaction_rules.json",
        here / "data" / "reaction_rules.json",
    ]
    candidates.extend(resource_candidates("data/reaction_rules.json"))
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    raise FileNotFoundError("data/reaction_rules.json was not found")


_DATA_PATH = _find_data_path()
REACTION_DATA: Dict[str, Any] = json.loads(_DATA_PATH.read_text(encoding="utf-8"))

ELEMENTS: List[str] = REACTION_DATA["elements"]
ELEMENT_SET = set(ELEMENTS)
ELEMENT_NAMES: Dict[str, str] = REACTION_DATA["element_names"]
CATIONS: Dict[str, List[int]] = REACTION_DATA["monatomic_cations"]
ANIONS: Dict[str, int] = REACTION_DATA["monatomic_anions"]
PREFERRED: Dict[str, int] = REACTION_DATA["preferred_cation_charge"]


class ChemError(ValueError):
    """Raised for invalid chemical notation or impossible balances."""


def is_element_symbol(sym: str) -> bool:
    return sym in ELEMENT_SET


def element_name(sym: str) -> str:
    return ELEMENT_NAMES.get(sym, sym)


# ---------------------------------------------------------------------------
# Text normalisation
# ---------------------------------------------------------------------------
_SUP_MAP = {"⁰": "0", "¹": "1", "²": "2", "³": "3", "⁴": "4", "⁵": "5", "⁶": "6", "⁷": "7", "⁸": "8", "⁹": "9", "⁺": "+", "⁻": "-"}
_SUB_MAP = {"₀": "0", "₁": "1", "₂": "2", "₃": "3", "₄": "4", "₅": "5", "₆": "6", "₇": "7", "₈": "8", "₉": "9"}
_UNICODE_SUP = ["⁰", "¹", "²", "³", "⁴", "⁵", "⁶", "⁷", "⁸", "⁹"]
_UNICODE_SUB = ["₀", "₁", "₂", "₃", "₄", "₅", "₆", "₇", "₈", "₉"]
_MACRO_RE = re.compile(r"\\(?:ce|pu|mathrm|text|mathbf|mathit|operatorname|textrm|textbf)\s*\{")


def _unwrap_macros_once(s: str) -> str:
    out: List[str] = []
    last = 0
    pos = 0
    while True:
        m = _MACRO_RE.search(s, pos)
        if not m:
            break
        open_idx = m.end() - 1
        depth = 0
        i = open_idx
        while i < len(s):
            if s[i] == "{":
                depth += 1
            elif s[i] == "}":
                depth -= 1
                if depth == 0:
                    break
            i += 1
        if i >= len(s):
            break
        out.append(s[last:m.start()])
        out.append(s[open_idx + 1:i])
        last = i + 1
        pos = last
    out.append(s[last:])
    return "".join(out)


_LATEX_REPL = [
    (re.compile(r"\\rightleftharpoons|\\leftrightharpoons"), "⇌"),
    (re.compile(r"\\longleftrightarrow"), "↔"),
    (re.compile(r"\\longleftarrow"), "←"),
    (re.compile(r"\\longrightarrow"), "→"),
    (re.compile(r"\\leftrightarrow"), "↔"),
    (re.compile(r"\\rightarrow"), "→"),
    (re.compile(r"\\leftarrow"), "←"),
    (re.compile(r"\\Leftrightarrow"), "⇔"),
    (re.compile(r"\\Longleftrightarrow"), "⟺"),
    (re.compile(r"\\Longrightarrow"), "⟹"),
    (re.compile(r"\\Rightarrow"), "⇒"),
    (re.compile(r"\\Leftarrow"), "⇐"),
    (re.compile(r"\\to(?![A-Za-z])"), "→"),
    (re.compile(r"\\gets(?![A-Za-z])"), "←"),
    (re.compile(r"\\uparrow"), "↑"),
    (re.compile(r"\\downarrow"), "↓"),
    (re.compile(r"\\Delta"), "Δ"),
    (re.compile(r"\\delta"), "δ"),
    (re.compile(r"\\alpha"), "α"),
    (re.compile(r"\\beta"), "β"),
    (re.compile(r"\\gamma"), "γ"),
    (re.compile(r"\\degree"), "°"),
    (re.compile(r"\\circ(?![A-Za-z])"), "°"),
    (re.compile(r"\\pm"), "±"),
    (re.compile(r"\\cdotp|\\cdot"), "·"),
    (re.compile(r"\\cdots"), "⋯"),
    (re.compile(r"\\ldots"), "…"),
    (re.compile(r"\\qquad|\\quad"), " "),
    (re.compile(r"\\[,;:! ]"), " "),
    (re.compile(r"\\%"), "%"),
]


def normalize_chem_text(value: Any) -> str:
    s = str(value if value is not None else "").strip()
    if not s:
        return ""
    s = re.sub(r"^\$+|\$+$", "", s).strip()
    for _ in range(8):
        nxt = _unwrap_macros_once(s)
        if nxt == s:
            break
        s = nxt
    for pat, rep in _LATEX_REPL:
        s = pat.sub(rep, s)
    s = s.replace("−", "-").replace("–", "-")
    out: List[str] = []
    i = 0
    while i < len(s):
        ch = s[i]
        if ch in _SUP_MAP:
            run = ""
            while i < len(s) and s[i] in _SUP_MAP:
                run += _SUP_MAP[s[i]]
                i += 1
            out.append("^" + run)
            continue
        if ch in _SUB_MAP:
            while i < len(s) and s[i] in _SUB_MAP:
                out.append(_SUB_MAP[s[i]])
                i += 1
            continue
        out.append(ch)
        i += 1
    s = "".join(out)
    s = s.replace("⋅", "·").replace("∙", "·")
    s = re.sub(r"\s+", " ", s).strip()
    return s


def _extract_charge(text: str) -> Tuple[str, int]:
    t = str(text or "").strip()
    if not t:
        return "", 0
    m = re.search(r"\^(?:\{(\d*)([+-])\}|(\d*)([+-]))$", t)
    if m:
        digits = m.group(1) if m.group(1) is not None else m.group(3)
        sign = m.group(2) if m.group(2) is not None else m.group(4)
        mag = int(digits) if digits else 1
        return t[:m.start()].strip(), (mag if sign == "+" else -mag)
    m = re.match(r"^(.+[)\]])(\d*)([+-])$", t)
    if m and re.match(r"^[A-Z(\[]", t):
        mag = int(m.group(2)) if m.group(2) else 1
        return m.group(1).strip(), (mag if m.group(3) == "+" else -mag)
    m = re.match(r"^([A-Z][a-z]?)(\d*)([+-])$", t)
    if m and m.group(1) in ELEMENT_SET:
        mag = int(m.group(2)) if m.group(2) else 1
        return m.group(1), (mag if m.group(3) == "+" else -mag)
    m = re.match(r"^(.+?)([+-])$", t)
    if m and not re.search(r"[+-]$", re.sub(r"\^.*$", "", m.group(1))):
        if "^" not in m.group(1) and not re.search(r"[+-]$", m.group(1)):
            return m.group(1).strip(), (1 if m.group(2) == "+" else -1)
    return t, 0


def extract_charge(text: str) -> Dict[str, Any]:
    skeleton, charge = _extract_charge(text)
    return {"skeleton": skeleton, "charge": charge}


def charge_suffix(charge: int) -> str:
    if not charge:
        return ""
    sign = "+" if charge > 0 else "-"
    mag = abs(charge)
    return f"^{sign}" if mag == 1 else f"^{mag}{sign}"


def _read_digits(s: str, i: int) -> Tuple[Optional[int], int]:
    j = i
    while j < len(s) and s[j].isdigit():
        j += 1
    if j == i:
        return None, i
    return int(s[i:j]), j


def _parse_skeleton_sequence(s: str) -> Dict[str, int]:
    elements: Dict[str, int] = {}
    i = 0
    n = len(s)

    def add(sym: str, count: int) -> None:
        elements[sym] = elements.get(sym, 0) + count

    while i < n:
        ch = s[i]
        if ch == " ":
            i += 1
            continue
        if ch in "([":
            close = ")" if ch == "(" else "]"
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
                raise ChemError(f"Unclosed '{ch}' in formula \"{s}\"")
            inner = s[i + 1:j]
            if not inner.strip():
                raise ChemError(f"Empty group in formula \"{s}\"")
            inner_els = _parse_skeleton_sequence(inner)
            i = j + 1
            num, i2 = _read_digits(s, i)
            mult = num if num is not None else 1
            i = i2
            for el, cnt in inner_els.items():
                add(el, cnt * mult)
            continue
        if ch in "{}^_":
            raise ChemError(f"Unexpected '{ch}' in formula \"{s}\"")
        if "A" <= ch <= "Z":
            sym = ch
            if i + 1 < n and "a" <= s[i + 1] <= "z":
                two = s[i:i + 2]
                if two in ELEMENT_SET:
                    sym = two
            if sym not in ELEMENT_SET:
                raise ChemError(f"Unknown element symbol '{sym}' in \"{s}\"")
            i += len(sym)
            num, i = _read_digits(s, i)
            count = num if num is not None else 1
            if count <= 0:
                raise ChemError(f"Invalid subscript in \"{s}\"")
            add(sym, count)
            continue
        if "a" <= ch <= "z":
            raise ChemError(f"Unknown element symbol starting with '{ch}' in \"{s}\"")
        raise ChemError(f"Unexpected character '{ch}' in formula \"{s}\"")
    return elements


def _parse_skeleton(skeleton: str) -> Dict[str, int]:
    s = skeleton.strip()
    iso = re.match(r"^\^(?:\{(\d+)\}|(\d+))(?:_(?:\{(\d+)\}|(\d+)))?\s*([A-Z][a-z]?)", s)
    if iso:
        sym = iso.group(5)
        if sym not in ELEMENT_SET:
            raise ChemError(f"Unknown isotope element '{sym}'")
        s = sym + s[iso.end():]
    parts = [p.strip() for p in s.split("·") if p.strip()]
    if not parts:
        raise ChemError("Empty formula")
    elements: Dict[str, int] = {}
    for part in parts:
        mult = 1
        mm = re.match(r"^(\d+)(?=[A-Z(\[])", part)
        if mm:
            mult = int(mm.group(1))
            part = part[mm.end():]
        if not part:
            raise ChemError(f"Missing formula after hydrate multiplier in \"{skeleton}\"")
        els = _parse_skeleton_sequence(part)
        for el, cnt in els.items():
            elements[el] = elements.get(el, 0) + cnt * mult
    return elements


def parse_formula(value: Any) -> Dict[str, Any]:
    raw = str(value if value is not None else "").strip()
    if not raw:
        raise ChemError("Empty formula")
    text = normalize_chem_text(raw)
    if not text:
        raise ChemError("Empty formula")
    phases: List[str] = []
    while True:
        sm = re.search(r"\s*\(\s*(s|l|g|aq|cr|am)\s*\)\s*$", text)
        if not sm:
            break
        phases.insert(0, sm.group(1))
        text = text[:sm.start()].strip()
    if not text:
        raise ChemError(f"Formula \"{raw}\" has no chemical content")
    coefficient = None
    cm = re.match(r"^(\d+(?:\.\d+)?)\s*(?=[A-Z(\[\^])", text)
    if cm:
        coefficient = float(cm.group(1)) if "." in cm.group(1) else int(cm.group(1))
        if not (coefficient > 0):
            raise ChemError(f"Invalid coefficient in \"{raw}\"")
        text = text[cm.end():].strip()
    text = re.sub(r"([A-Za-z0-9)\]])\s*\.\s*(?=\d*[A-Z(\[])", r"\1·", text)
    skeleton, charge = _extract_charge(text)
    if not skeleton:
        raise ChemError(f"Missing formula before charge in \"{raw}\"")
    if skeleton == "e":
        if not charge:
            raise ChemError(f"Electron must carry a charge: \"{raw}\"")
        return {"raw": raw, "formula": "e" + charge_suffix(charge), "skeleton": "e", "elements": {}, "charge": charge, "phases": phases, "coefficient": coefficient, "is_electron": True}
    if skeleton in ("hν", "hv"):
        return {"raw": raw, "formula": "hν", "skeleton": "hν", "elements": {}, "charge": 0, "phases": phases, "coefficient": coefficient, "is_electron": False, "is_photon": True}
    elements = _parse_skeleton(skeleton)
    if not elements:
        raise ChemError(f"No elements found in \"{raw}\"")
    formula = skeleton + charge_suffix(charge)
    return {"raw": raw, "formula": formula, "skeleton": skeleton, "elements": elements, "charge": charge, "phases": phases, "coefficient": coefficient, "is_electron": False}


def try_parse_formula(value: Any) -> Dict[str, Any]:
    try:
        return parse_formula(value)
    except ChemError as exc:
        return {"ok": False, "error": str(exc), "raw": str(value if value is not None else "")}


def with_state(formula: str, state: Optional[str]) -> str:
    if not state:
        return formula
    bare = re.sub(r"\s*\((s|l|g|aq|cr|am)\)\s*$", "", str(formula))
    return f"{bare}({state})"


def _unicode_sup_int(n: int) -> str:
    return "".join(_UNICODE_SUP[int(d)] for d in str(n))


def to_unicode_formula(formula: str) -> str:
    text = str(formula if formula is not None else "").strip()
    if not text:
        return ""
    state = ""
    sm = re.search(r"\s*\((s|l|g|aq|cr|am)\)\s*$", text)
    if sm:
        state = f"({sm.group(1)})"
        text = text[:sm.start()].strip()
    coeff = ""
    cm = re.match(r"^(\d+(?:\.\d+)?)\s*(?=[A-Z(\[\^])", text)
    if cm:
        coeff = cm.group(1)
        text = text[cm.end():]
    charge = ""
    skel, chg = _extract_charge(text)
    if chg != 0:
        sign = "⁺" if chg > 0 else "⁻"
        mag = abs(chg)
        charge = ("" if mag == 1 else _unicode_sup_int(mag)) + sign
        text = skel
    body = "".join(_UNICODE_SUB[int(ch)] if ch.isdigit() else ch for ch in text)
    return coeff + body + charge + state


def to_mhchem_formula(formula: str) -> str:
    text = str(formula if formula is not None else "").strip()
    if not text:
        return ""
    state = ""
    sm = re.search(r"\s*\((s|l|g|aq|cr|am)\)\s*$", text)
    if sm:
        state = f"({sm.group(1)})"
        text = text[:sm.start()].strip()
    coeff = ""
    cm = re.match(r"^(\d+(?:\.\d+)?)\s*(?=[A-Z(\[\^])", text)
    if cm:
        coeff = cm.group(1)
        text = text[cm.end():]
    skel, chg = _extract_charge(text)
    suffix = ""
    if chg != 0:
        sign = "+" if chg > 0 else "-"
        mag = abs(chg)
        suffix = sign if mag == 1 else f"^{mag}{sign}"
    return coeff + skel + suffix + state


def hill_key(elements: Dict[str, int], charge: int = 0) -> str:
    syms = [k for k in elements if elements[k]]
    has_c = "C" in syms
    syms.sort()

    def order_key(a: str) -> Tuple[int, str]:
        if has_c:
            if a == "C":
                return (0, "")
            if a == "H":
                return (1, "")
            return (2, a)
        return (0, a)

    syms.sort(key=order_key)
    out = "".join(s + ("" if elements[s] == 1 else str(elements[s])) for s in syms)
    if charge:
        out += f"|{'+' if charge > 0 else ''}{charge}"
    return out


def formula_key(formula: Any) -> str:
    p = parse_formula(formula) if isinstance(formula, (str, int, float)) else formula
    return hill_key(p["elements"], p["charge"])


def formula_state(formula: str) -> Optional[str]:
    p = parse_formula(formula)
    return p["phases"][0] if p["phases"] else None


# ---------------------------------------------------------------------------
# Equation parsing
# ---------------------------------------------------------------------------
_ARROW_RE = re.compile(r"(<=>|<==>|<-->|<->|<--|-->|<=|=>|->|<-|⇌|⇄|↔|⟷|→|←|⟹|⟺|⇒|⇐)")


def split_species_list(side: str) -> List[str]:
    s = str(side if side is not None else "").strip()
    if not s:
        return []
    parts: List[str] = []
    cur = ""
    depth = 0
    for i, ch in enumerate(s):
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth = max(0, depth - 1)
        if ch == "+" and depth == 0:
            prev = s[i - 1] if i > 0 else ""
            nxt = s[i + 1] if i + 1 < len(s) else ""
            starts_species = bool(re.match(r"[A-Z0-9(\[]", nxt))
            prev_is_space = prev.isspace()
            next_is_space = nxt.isspace()
            is_charge = prev in "^_{"
            separator = (not is_charge) and (
                (prev_is_space and (next_is_space or starts_species))
                or ((not prev_is_space) and (not next_is_space) and starts_species and prev != "^")
            )
            if separator:
                if cur.strip():
                    parts.append(cur.strip())
                cur = ""
                continue
        cur += ch
    if cur.strip():
        parts.append(cur.strip())
    return parts


_CONDITION_PATTERNS = [
    ("heat", re.compile(r"(?:^|[^a-z])(?:Δ|delta|heat|heating|hot|reflux)(?:[^a-z]|$)", re.I)),
    ("hot", re.compile(r"(?:^|[^a-z])(?:hot|high temperature|high temp|strong heat)(?:[^a-z]|$)", re.I)),
    ("cold", re.compile(r"(?:^|[^a-z])(?:cold|ice|ice-cold|0\s*°?c)(?:[^a-z]|$)", re.I)),
    ("electrolysis", re.compile(r"(?:^|[^a-z])(?:electrolysis|electrolytic|electric current|electro)(?:[^a-z]|$)", re.I)),
    ("light", re.compile(r"(?:^|[^a-z])(?:light|hv|hν|sunlight|uv)(?:[^a-z]|$)", re.I)),
    ("ignition", re.compile(r"(?:^|[^a-z])(?:ignition|ignite|burn|burning|combustion|flame)(?:[^a-z]|$)", re.I)),
    ("concentrated", re.compile(r"(?:^|[^a-z])(?:conc\.?|concentrated)(?:[^a-z]|$)", re.I)),
    ("dilute", re.compile(r"(?:^|[^a-z])(?:dil\.?|dilute)(?:[^a-z]|$)", re.I)),
    ("steam", re.compile(r"(?:^|[^a-z])(?:steam|h2o\s*\(g\))(?:[^a-z]|$)", re.I)),
    ("excess", re.compile(r"(?:^|[^a-z])(?:excess|excess of)(?:[^a-z]|$)", re.I)),
    ("limited", re.compile(r"(?:^|[^a-z])(?:limited|incomplete|insufficient|deficient)(?:[^a-z]|$)", re.I)),
    ("acidic", re.compile(r"(?:^|[^a-z])(?:acidic|acid|h\+)(?:[^a-z]|$)", re.I)),
    ("basic", re.compile(r"(?:^|[^a-z])(?:basic|alkaline|base|oh-)(?:[^a-z]|$)", re.I)),
    ("high_pressure", re.compile(r"(?:^|[^a-z])(?:high pressure|high p|pressure|\d+\s*atm)(?:[^a-z]|$)", re.I)),
    ("electric_arc", re.compile(r"(?:^|[^a-z])(?:electric arc|arc|electric discharge|spark)(?:[^a-z]|$)", re.I)),
]
_CATALYST_RE = re.compile(r"\b(MnO2|V2O5|Pt|Pd|Ni|Fe|AlCl3|H2SO4|ZnCl2|Cu|Cr2O3|TiO2|Rh|Pd/C|catalyst)\b", re.I)

_CONDITION_KEYS = [
    "heat", "hot", "cold", "electrolysis", "light", "ignition", "concentrated",
    "dilute", "steam", "excess", "limited", "acidic", "basic", "high_pressure",
    "electric_arc", "catalyst", "raw", "text",
]


def empty_conditions() -> Dict[str, Any]:
    return {
        "heat": False, "hot": False, "cold": False, "electrolysis": False,
        "light": False, "ignition": False, "concentrated": False, "dilute": False,
        "steam": False, "excess": False, "limited": False, "acidic": False,
        "basic": False, "high_pressure": False, "electric_arc": False,
        "catalyst": None, "raw": [], "text": "",
    }


def parse_conditions(above: Optional[str], below: Optional[str], options: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    c = empty_conditions()
    tokens: List[str] = []
    for part in (above, below):
        if part is None:
            continue
        t = normalize_chem_text(str(part)).strip()
        if not t:
            continue
        tokens.append(t)
        for key, pat in _CONDITION_PATTERNS:
            if pat.search(t):
                c[key] = True
        cat = _CATALYST_RE.search(t)
        if cat:
            c["catalyst"] = cat.group(1)
    opts = options or {}
    for key in _CONDITION_KEYS:
        if key in ("catalyst", "raw", "text"):
            continue
        if opts.get(key):
            c[key] = True
    if opts.get("catalyst") and not c["catalyst"]:
        c["catalyst"] = str(opts["catalyst"])
    if isinstance(opts.get("conditions"), str) and opts["conditions"].strip():
        extra = parse_conditions(str(opts["conditions"]), None, {})
        for key in _CONDITION_KEYS:
            if key in ("catalyst", "raw", "text"):
                continue
            if extra[key]:
                c[key] = True
        if extra["catalyst"] and not c["catalyst"]:
            c["catalyst"] = extra["catalyst"]
        tokens.append(str(opts["conditions"]).strip())
    c["raw"] = tokens
    c["text"] = "; ".join(tokens)
    return c


def describe_conditions(c: Optional[Dict[str, Any]]) -> str:
    if not c:
        return ""
    labels: List[str] = []
    for key, label in [
        ("heat", "heat"), ("hot", "hot"), ("cold", "cold"), ("electrolysis", "electrolysis"),
        ("light", "light"), ("ignition", "ignition"), ("concentrated", "concentrated"),
        ("dilute", "dilute"), ("steam", "steam"), ("excess", "excess"), ("limited", "limited"),
        ("acidic", "acidic"), ("basic", "basic"), ("high_pressure", "high pressure"),
        ("electric_arc", "electric arc"),
    ]:
        if c.get(key):
            labels.append(label)
    if c.get("catalyst"):
        labels.append(f"catalyst: {c['catalyst']}")
    if not labels and c.get("text"):
        return c["text"]
    return ", ".join(labels)


def parse_equation(value: Any) -> Dict[str, Any]:
    raw = str(value if value is not None else "").strip()
    text = normalize_chem_text(raw)
    if not text:
        raise ChemError("Empty equation")
    m = _ARROW_RE.search(text)
    left_text = text
    right_text = ""
    arrow_raw = None
    above = None
    below = None
    if m:
        left_text = text[:m.start()]
        arrow_raw = m.group(0)
        k = m.end()

        def read_bracket() -> Optional[str]:
            nonlocal k
            while k < len(text) and text[k].isspace():
                k += 1
            if k >= len(text) or text[k] != "[":
                return None
            depth = 0
            j = k
            while j < len(text):
                if text[j] == "[":
                    depth += 1
                elif text[j] == "]":
                    depth -= 1
                    if depth == 0:
                        break
                j += 1
            if j >= len(text):
                return None
            val = text[k + 1:j]
            k = j + 1
            return val

        above = read_bracket()
        if above is not None:
            below = read_bracket()
        right_text = text[k:]
    else:
        cm = re.search(
            r"\s*\((heat|Δ|delta|electrolysis|electric current|catalyst|conc|concentrated|dilute|steam|hot|cold|light|hy|hν|ignition|excess|limited|incomplete|acidic|basic|alkaline)(?:\s*[,;]\s*([^()]*))?\)\s*$",
            left_text, re.I)
        if cm:
            above = cm.group(0).strip().strip("()")
            left_text = left_text[:cm.start()]
    reactants = [parse_formula(sp) for sp in split_species_list(left_text)]
    products = [parse_formula(sp) for sp in split_species_list(right_text)]
    arrow = "→"
    arrow_kind = "rightarrow"
    if arrow_raw:
        if re.match(r"^(<=>|<==>|⇌|⇄)$", arrow_raw):
            arrow, arrow_kind = "⇌", "equilibrium"
        elif re.match(r"^(<->|↔|⟷|<=)$", arrow_raw):
            arrow, arrow_kind = "↔", "leftrightarrow"
        elif re.match(r"^(<-|<--|←|⇐)$", arrow_raw):
            arrow, arrow_kind = "←", "leftarrow"
    conditions = parse_conditions(above, below)
    return {
        "raw": raw, "left": left_text.strip(), "right": right_text.strip(),
        "reactants": reactants, "products": products,
        "hasArrow": bool(arrow_raw), "arrow": arrow, "arrow_kind": arrow_kind,
        "arrow_raw": arrow_raw, "above": above, "below": below,
        "conditions": conditions,
    }


# ---------------------------------------------------------------------------
# Exact balancing over the rationals
# ---------------------------------------------------------------------------
def _gcd_int(a: int, b: int) -> int:
    return gcd(abs(a), abs(b)) or 1


def _species_label(parsed: Dict[str, Any]) -> str:
    state = f"({parsed['phases'][0]})" if parsed.get("phases") else ""
    return parsed["skeleton"] + charge_suffix(parsed["charge"]) + state


def _format_side(labels: List[str], coefs: List[int], latex: bool = False) -> str:
    parts = []
    for label, c in zip(labels, coefs):
        cs = "" if c == 1 else str(c)
        parts.append(cs + (to_mhchem_formula(label) if latex else label))
    return " + ".join(parts)


def balance_reaction(reactants: Sequence[Any], products: Sequence[Any], options: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    options = options or {}
    reactant_list = [parse_formula(s) if isinstance(s, str) else s for s in reactants]
    product_list = [parse_formula(s) if isinstance(s, str) else s for s in products]
    if not reactant_list or not product_list:
        raise ChemError("Both sides of the reaction must contain at least one species.")
    parsed = reactant_list + product_list
    n_r = len(reactant_list)
    labels = [_species_label(s) for s in parsed]
    element_set = set()
    for p in parsed:
        element_set.update(p["elements"].keys())
    elements = sorted(element_set)
    charged = any(p["charge"] != 0 for p in parsed)
    rows = len(elements) + (1 if charged else 0)
    if not rows:
        raise ChemError("Could not parse any elements from the reaction.")
    cols = len(parsed)
    matrix = [[0 for _ in range(cols)] for _ in range(rows)]
    for r, el in enumerate(elements):
        for c, p in enumerate(parsed):
            sign = -1 if c < n_r else 1
            matrix[r][c] = sign * int(p["elements"].get(el, 0))
    if charged:
        r = rows - 1
        for c, p in enumerate(parsed):
            sign = -1 if c < n_r else 1
            matrix[r][c] = sign * int(p["charge"])
    targets = [
        ("left" if idx < n_r else "right", species_signature(p["elements"], p["charge"]))
        for idx, p in enumerate(parsed)
    ]
    preferred = []
    try:
        try:
            from . import oxidation as _oxidation
        except ImportError:  # pragma: no cover - direct module import
            import oxidation as _oxidation  # type: ignore
        candidate = _oxidation.half_reaction_candidate(
            f"{' + '.join(labels[:n_r])} -> {' + '.join(labels[n_r:])}"
        )
        if candidate:
            aligned = align_preferred(candidate, targets)
            if aligned is not None:
                preferred.append(aligned)
    except Exception:  # noqa: BLE001
        preferred = []
    chosen = choose_balance(matrix, max_alternatives=4, preferred=preferred)
    if not chosen.get("ok"):
        if chosen.get("code") == "no_nullspace":
            raise ChemError("This reaction has no non-trivial balanced solution: the species cannot conserve every element and charge.")
        raise ChemError("No positive integer coefficients satisfy atom and charge conservation for these species.")
    ints = [int(v) for v in chosen["coefficients"]]
    atom_totals = {el: 0 for el in elements}
    charge_total = 0
    for i, p in enumerate(parsed):
        sign = -1 if i < n_r else 1
        for el, cnt in p["elements"].items():
            atom_totals[el] += sign * ints[i] * cnt
        charge_total += sign * ints[i] * p["charge"]
    verified = all(v == 0 for v in atom_totals.values()) and charge_total == 0
    if not verified:
        raise ChemError("Internal error: balanced coefficients failed verification.")
    r_coefs = ints[:n_r]
    p_coefs = ints[n_r:]
    arrow = options.get("arrow", "→")
    lhs = _format_side(labels[:n_r], r_coefs)
    rhs = _format_side(labels[n_r:], p_coefs)
    lhs_latex = _format_side(labels[:n_r], r_coefs, latex=True)
    rhs_latex = _format_side(labels[n_r:], p_coefs, latex=True)
    latex_arrow = options.get("latexArrow", "->")
    equation = f"{lhs} {arrow} {rhs}"
    ascii_eq = f"{lhs} -> {rhs}"
    latex = f"\\ce{{{lhs_latex} {latex_arrow} {rhs_latex}}}"

    def equation_for(values: List[int]) -> str:
        left = _format_side(labels[:n_r], values[:n_r])
        right = _format_side(labels[n_r:], values[n_r:])
        return f"{left} {arrow} {right}"

    alternative_coefficients = [list(int(v) for v in c) for c in chosen["alternatives"]]
    alternative_equations = [equation_for(c) for c in alternative_coefficients]
    steps = [
        {"step": "Assign coefficients", "detail": "Give each species an unknown positive coefficient: " + ", ".join(f"x{i + 1}·{labels[i]}" for i in range(len(parsed))) + "."},
        {"step": "Conservation equations", "detail": f"Equate the count of each element ({', '.join(elements)})" + (" and the total charge" if charged else "") + " on both sides."},
        {"step": "Solve the linear system", "detail": "Row-reduce the composition matrix and choose the smallest positive integer nullspace vector."},
    ]
    if chosen["underdetermined"]:
        if chosen["selection_rule"] == "half-reaction-preference":
            detail = (
                f"The reaction is underdetermined ({chosen['degrees_of_freedom']} independent balances); "
                "the balance from the paired half-reactions was selected."
            )
        else:
            detail = (
                f"The reaction is underdetermined ({chosen['degrees_of_freedom']} independent balances); "
                "the preferred stoichiometry has the smallest total number of formula units."
            )
        steps.append({"step": "Underdetermined system", "detail": detail})
        if alternative_equations:
            steps.append({"step": "Alternative balances", "detail": "; ".join(alternative_equations)})
    steps.append({"step": "Check", "detail": "Coefficients: " + ", ".join(f"{labels[i]} = {ints[i]}" for i in range(len(parsed))) + "."})
    return {
        "ok": True,
        "reactants": labels[:n_r],
        "products": labels[n_r:],
        "reactant_coefficients": r_coefs,
        "product_coefficients": p_coefs,
        "coefficients": list(ints),
        "equation": equation,
        "ascii": ascii_eq,
        "latex": latex,
        "arrow": arrow,
        "elements": elements,
        "charged": charged,
        "verified": verified,
        "underdetermined": chosen["underdetermined"],
        "degrees_of_freedom": chosen["degrees_of_freedom"],
        "alternatives": alternative_equations,
        "alternative_coefficients": alternative_coefficients,
        "selection_rule": chosen["selection_rule"],
        "atom_totals": atom_totals,
        "charge_total": charge_total,
        "matrix": matrix,
        "solution": [str(v) for v in ints],
        "steps": steps,
    }


def balance_equation(input_eq: str) -> Dict[str, Any]:
    parsed = parse_equation(input_eq)
    if not parsed["hasArrow"]:
        raise ChemError('No reaction arrow found. Use e.g. "H2 + O2 -> H2O".')
    if not parsed["reactants"] or not parsed["products"]:
        raise ChemError("Both sides of the reaction must contain at least one species.")
    arrow = "⇌" if parsed["arrow_kind"] == "equilibrium" else parsed["arrow"]
    latex_arrow = "<=>" if parsed["arrow_kind"] == "equilibrium" else ("<-" if parsed["arrow_kind"] == "leftarrow" else "->")
    res = balance_reaction(parsed["reactants"], parsed["products"], {"arrow": arrow, "latexArrow": latex_arrow})
    res["conditions"] = parsed["conditions"]
    res["conditions_text"] = parsed["conditions"]["text"] if parsed["conditions"] else ""
    if res["conditions_text"]:
        res["equation_with_conditions"] = res["equation"].replace(f" {arrow} ", f" --[{res['conditions_text']}]--> ")
    return res


def try_balance_equation(input_eq: str) -> Dict[str, Any]:
    try:
        return balance_equation(input_eq)
    except ChemError as exc:
        return {"ok": False, "error": str(exc), "input": input_eq}


def try_balance_reaction(reactants: Sequence[Any], products: Sequence[Any], options: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    try:
        return balance_reaction(reactants, products, options)
    except ChemError as exc:
        return {"ok": False, "error": str(exc)}


def balance_or_predict(input_eq: Any, options: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Balance an equation, predicting the products first when only reactants are given.

    A complete equation with products after the arrow is balanced as written.
    Reactants with or without a trailing arrow are predicted and balanced in
    one go. When the products cannot be predicted, the error asks for them to
    be written after the arrow.
    """
    raw = str(input_eq if input_eq is not None else "").strip()
    if not raw:
        raise ChemError("Enter a reaction or reactants first.")
    try:
        parsed = parse_equation(raw)
    except ChemError as exc:
        raise ChemError(f'Could not read the reaction "{raw}": {exc}') from exc
    if parsed.get("hasArrow") and parsed.get("products"):
        result = balance_equation(raw)
        out = dict(result)
        out["predictedProducts"] = False
        return out
    if not parsed.get("reactants"):
        raise ChemError("Enter at least one reactant before the arrow.")
    prediction = predict_products(raw, options)
    outcome = str(prediction.get("outcome") or "")
    if not prediction.get("ok") or outcome in ("cannot_predict", "error") or prediction.get("cannotPredict"):
        reason = prediction.get("error") or prediction.get("explanation") or prediction.get("reason") or "No built-in reaction rule matches these reactants."
        raise ChemError(
            f'Could not predict products for "{raw}". Write the products after the arrow to balance the equation, '
            'for example "H2 + O2 -> H2O". ' + f"({reason})"
        )
    out = dict(prediction)
    out["predictedProducts"] = True
    return out


def try_balance_or_predict(input_eq: Any, options: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    try:
        return balance_or_predict(input_eq, options)
    except ChemError as exc:
        return {"ok": False, "error": str(exc), "input": input_eq if isinstance(input_eq, str) else str(input_eq)}


# ---------------------------------------------------------------------------
# Ions, acids/bases, activity series, solubility
# ---------------------------------------------------------------------------
POLY_IONS: List[Dict[str, Any]] = []
for _ion in REACTION_DATA["polyatomic_ions"]:
    _p = parse_formula(_ion["formula"])
    POLY_IONS.append({
        "formula": _ion["formula"], "charge": _ion["charge"], "name": _ion["name"],
        "kind": _ion["kind"], "elements": _p["elements"], "vector": _p["elements"],
    })

ACID_LIST: List[Dict[str, Any]] = []
for _a in REACTION_DATA["acids"]:
    _p = parse_formula(_a["formula"])
    _entry = dict(_a)
    _entry["elements"] = _p["elements"]
    _entry["key"] = hill_key(_p["elements"], 0)
    ACID_LIST.append(_entry)
ACID_BY_KEY: Dict[str, Dict[str, Any]] = {}
for _a in ACID_LIST:
    ACID_BY_KEY[_a["key"]] = _a
    for _alias in _a.get("aliases", []) or []:
        ACID_BY_KEY[formula_key(_alias)] = _a

SOL_OVERRIDES: Dict[str, Dict[str, Any]] = {formula_key(o["formula"]): o for o in REACTION_DATA["solubility"].get("overrides", [])}
STATE_BY_KEY: Dict[str, str] = {formula_key(s["formula"]): s["state"] for s in REACTION_DATA.get("states", [])}

METAL_SERIES: List[str] = REACTION_DATA["activity_series"]["metals"]
HALOGEN_SERIES: List[str] = REACTION_DATA["activity_series"]["halogens"]


def activity_rank(symbol: str) -> int:
    try:
        return METAL_SERIES.index(symbol)
    except ValueError:
        return -1


def is_metal_above(a: str, b: str) -> Optional[bool]:
    ra, rb = activity_rank(a), activity_rank(b)
    if ra < 0 or rb < 0:
        return None
    return ra < rb


def halogen_rank(formula: str) -> int:
    m = re.match(r"^([A-Z][a-z]?)(\d*)$", str(formula))
    if not m:
        return -1
    try:
        return HALOGEN_SERIES.index(m.group(1) + "2")
    except ValueError:
        return -1


def is_halogen_above(a: str, b: str) -> Optional[bool]:
    ra, rb = halogen_rank(a), halogen_rank(b)
    if ra < 0 or rb < 0:
        return None
    return ra < rb


def halogen_symbol(formula: str) -> Optional[str]:
    m = re.match(r"^([A-Z][a-z]?)(\d*)$", str(formula))
    return m.group(1) if m else None


_ELEMENT_GASES = {"H2", "N2", "O2", "F2", "Cl2", "He", "Ne", "Ar", "Kr", "Xe", "Rn"}
_ELEMENT_LIQUIDS = {"Br2", "Hg"}


def _ambient_state(p: Dict[str, Any]) -> Optional[str]:
    """Room-temperature state for substances missing from the reference table."""
    els = p.get("elements") or {}
    syms = list(els)
    if not syms:
        return None
    if "·" in (p.get("skeleton") or ""):
        return "s"
    if len(syms) == 1:
        sym = syms[0]
        formula = sym + ("" if els[sym] == 1 else str(els[sym]))
        if formula in _ELEMENT_LIQUIDS:
            return "l"
        if formula in _ELEMENT_GASES:
            return "g"
        return "s"
    if find_acid(p):
        return None
    if decompose_ionic(p):
        return "s"
    return None


def state_for(formula: Any, fallback: Optional[str] = None) -> Optional[str]:
    try:
        p = parse_formula(formula) if isinstance(formula, str) else formula
        if p["charge"] != 0:
            return fallback
        known = STATE_BY_KEY.get(hill_key(p["elements"], 0))
        if known is not None:
            return known
        ambient = _ambient_state(p)
        return ambient if ambient is not None else fallback
    except ChemError:
        return fallback


def top_level_units(skeleton: str) -> Optional[List[Dict[str, Any]]]:
    if not skeleton or "·" in skeleton:
        return None
    units: List[Dict[str, Any]] = []
    i = 0
    n = len(skeleton)
    while i < n:
        ch = skeleton[i]
        if ch == " ":
            i += 1
            continue
        if ch in "([":
            closers: List[str] = []
            j = i
            while j < n:
                if skeleton[j] == "(":
                    closers.append(")")
                elif skeleton[j] == "[":
                    closers.append("]")
                elif skeleton[j] in ")]":
                    if not closers or closers[-1] != skeleton[j]:
                        return None
                    closers.pop()
                    if not closers:
                        break
                j += 1
            if j >= n:
                return None
            inner = skeleton[i + 1:j]
            k = j + 1
            digits = ""
            while k < n and skeleton[k].isdigit():
                digits += skeleton[k]
                k += 1
            count = int(digits) if digits else 1
            try:
                inner_parsed = parse_formula(inner)
            except ChemError:
                return None
            if inner_parsed["charge"] != 0:
                return None
            units.append({"kind": "group", "text": inner, "count": count, "elements": inner_parsed["elements"]})
            i = k
            continue
        if "A" <= ch <= "Z":
            sym = ch
            if i + 1 < n and "a" <= skeleton[i + 1] <= "z":
                two = skeleton[i:i + 2]
                if two in ELEMENT_SET:
                    sym = two
            if sym not in ELEMENT_SET:
                return None
            k = i + len(sym)
            digits = ""
            while k < n and skeleton[k].isdigit():
                digits += skeleton[k]
                k += 1
            count = int(digits) if digits else 1
            units.append({"kind": "element", "symbol": sym, "count": count})
            i = k
            continue
        return None
    return units


def _unit_elements(unit: Dict[str, Any]) -> Dict[str, int]:
    if unit["kind"] == "element":
        return {unit["symbol"]: unit["count"]}
    return {el: cnt * unit["count"] for el, cnt in unit["elements"].items()}


def _slice_vector(units: List[Dict[str, Any]], start: int, end: int) -> Dict[str, int]:
    vec: Dict[str, int] = {}
    for i in range(start, end):
        for el, cnt in _unit_elements(units[i]).items():
            vec[el] = vec.get(el, 0) + cnt
    return vec


def _match_vector_to_ion(vec: Dict[str, int], ion: Dict[str, Any]) -> Optional[int]:
    n: Optional[int] = None
    keys = set(vec.keys()) | set(ion["elements"].keys())
    for k in keys:
        a = vec.get(k, 0)
        b = ion["elements"].get(k, 0)
        if b == 0:
            if a != 0:
                return None
            continue
        if a == 0 or a % b != 0:
            return None
        q = a // b
        if n is None:
            n = q
        elif n != q:
            return None
    return n if n and n > 0 else None


def _poly_candidates(vec: Dict[str, int], kind: str) -> List[Tuple[Dict[str, Any], int]]:
    out = []
    for ion in POLY_IONS:
        if ion["kind"] != kind:
            continue
        n = _match_vector_to_ion(vec, ion)
        if n:
            out.append((ion, n))
    return out


def _match_anion_candidates(units: List[Dict[str, Any]], start: int, end: int) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    syms = set()
    total = 0
    mono_ok = True
    for i in range(start, end):
        u = units[i]
        if u["kind"] != "element":
            mono_ok = False
            break
        syms.add(u["symbol"])
        total += u["count"]
    if mono_ok and len(syms) == 1:
        sym = next(iter(syms))
        q = ANIONS.get(sym)
        if q:
            out.append({
                "anion": {"formula": sym, "charge": -q, "polyatomic": False, "element": sym, "name": element_name(sym)},
                "count": total,
            })
    vec = _slice_vector(units, start, end)
    for ion, count in _poly_candidates(vec, "anion"):
        out.append({
            "anion": {"formula": ion["formula"], "charge": ion["charge"], "polyatomic": True, "name": ion["name"]},
            "count": count,
        })
    return out


def _match_cation_candidates(units: List[Dict[str, Any]], start: int, end: int) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    vec = _slice_vector(units, start, end)
    for ion, count in _poly_candidates(vec, "cation"):
        out.append({
            "cation": {"formula": ion["formula"], "charge": ion["charge"], "polyatomic": True, "name": ion["name"]},
            "count": count,
        })
    if end - start == 1 and units[start]["kind"] == "element":
        u = units[start]
        allowed = CATIONS.get(u["symbol"])
        if allowed:
            for q in allowed:
                out.append({
                    "cation": {"formula": u["symbol"], "charge": q, "polyatomic": False, "element": u["symbol"], "name": element_name(u["symbol"])},
                    "count": u["count"],
                })
    return out


_MOLECULAR_KEYS = {hill_key(parse_formula(f)["elements"], 0) for f in ["H2O", "H2O2", "NH3", "CH4", "CO2", "CO", "SO2", "SO3", "NO", "NO2", "N2O", "N2O4", "O2", "O3", "H2", "N2", "F2", "Cl2", "Br2", "I2"]}


def decompose_ionic(formula: Any) -> Optional[Dict[str, Any]]:
    try:
        p = parse_formula(formula) if isinstance(formula, str) else formula
    except ChemError:
        return None
    if p["charge"] != 0:
        return None
    if hill_key(p["elements"], 0) in _MOLECULAR_KEYS:
        return None
    units = top_level_units(p["skeleton"])
    if not units or len(units) < 2:
        return None
    n = len(units)

    def try_split(cat_range: Tuple[int, int], an_range: Tuple[int, int]) -> Optional[Dict[str, Any]]:
        cations = _match_cation_candidates(units, cat_range[0], cat_range[1])
        if not cations:
            return None
        anions = _match_anion_candidates(units, an_range[0], an_range[1])
        if not anions:
            return None
        for an in anions:
            for cat in cations:
                if cat["cation"]["charge"] * cat["count"] + an["anion"]["charge"] * an["count"] != 0:
                    continue
                return {
                    "formula": p["formula"], "skeleton": p["skeleton"],
                    "cation": cat["cation"], "anion": an["anion"],
                    "cation_count": cat["count"], "anion_count": an["count"],
                }
        return None

    for k in range(1, n):
        res = try_split((0, k), (k, n))
        if res:
            return res
    for k in range(1, n):
        res = try_split((k, n), (0, k))
        if res:
            return res
    return None


def cation_from_element(symbol: str, charge: Optional[int] = None) -> Optional[Dict[str, Any]]:
    allowed = CATIONS.get(symbol)
    if not allowed:
        return None
    q = charge if charge is not None else PREFERRED.get(symbol)
    if q is None or q not in allowed:
        return None
    return {"formula": symbol, "charge": q, "polyatomic": False, "element": symbol, "name": element_name(symbol)}


def anion_from_element(symbol: str, charge: Optional[int] = None) -> Optional[Dict[str, Any]]:
    q = ANIONS.get(symbol)
    if not q:
        return None
    c = charge if charge is not None else -q
    return {"formula": symbol, "charge": c, "polyatomic": False, "element": symbol, "name": element_name(symbol)}


def preferred_charge(symbol: str) -> Optional[int]:
    if symbol in PREFERRED:
        return PREFERRED[symbol]
    return CATIONS[symbol][0] if symbol in CATIONS else None


def find_acid(formula: Any) -> Optional[Dict[str, Any]]:
    try:
        p = parse_formula(formula) if isinstance(formula, str) else formula
    except ChemError:
        return None
    if p["charge"] != 0:
        return None
    return ACID_BY_KEY.get(hill_key(p["elements"], 0))


def is_acid(formula: Any) -> bool:
    return find_acid(formula) is not None


def is_strong_base(cation_formula: str) -> bool:
    return cation_formula in ("Li", "Na", "K", "Rb", "Cs", "Ba", "Sr")


def is_strong_acid(formula: Any) -> bool:
    a = find_acid(formula)
    return bool(a and a.get("strong"))


def find_base(formula: Any) -> Optional[Dict[str, Any]]:
    try:
        p = parse_formula(formula) if isinstance(formula, str) else formula
    except ChemError:
        return None
    if p["charge"] != 0:
        return None
    key = hill_key(p["elements"], 0)
    if key == formula_key("NH3"):
        return {
            "formula": p["formula"], "name": "ammonia", "molecular": True,
            "cation": {"formula": "NH4", "charge": 1, "polyatomic": True, "name": "ammonium"},
            "anion": {"formula": "OH", "charge": -1, "polyatomic": True, "name": "hydroxide"},
            "strength": "weak",
        }
    ionic = decompose_ionic(p)
    if ionic and ionic["anion"]["formula"] == "OH" and ionic["anion"]["charge"] == -1:
        return {
            "formula": p["formula"],
            "name": f"{ionic['cation']['name']} hydroxide",
            "molecular": False,
            "cation": ionic["cation"],
            "anion": ionic["anion"],
            "cation_count": ionic["cation_count"],
            "anion_count": ionic["anion_count"],
            "strength": "strong" if is_strong_base(ionic["cation"]["formula"]) else "weak",
        }
    return None


def is_base(formula: Any) -> bool:
    return find_base(formula) is not None


_METAL_OXIDE_EXCLUDE = {"H", "C", "N", "P", "S", "Se", "Te", "Cl", "Br", "I", "F", "Si", "B", "As"}


def metal_oxide_info(formula: Any) -> Optional[Dict[str, Any]]:
    try:
        p = parse_formula(formula) if isinstance(formula, str) else formula
    except ChemError:
        return None
    if p["charge"] != 0:
        return None
    if find_acid(p):
        return None
    ionic = decompose_ionic(p)
    if not ionic:
        return None
    if not ionic["anion"] or ionic["anion"]["formula"] != "O" or ionic["anion"]["charge"] != -2:
        return None
    if ionic["cation"]["polyatomic"]:
        return None
    sym = ionic["cation"]["formula"]
    if sym not in ELEMENT_SET or sym in _METAL_OXIDE_EXCLUDE:
        return None
    return ionic


_NONMETAL_OXIDES = {
    formula_key("CO2"): {"acid": "H2CO3", "anion": {"formula": "CO3", "charge": -2, "polyatomic": True}, "waterReaction": True, "name": "carbon dioxide"},
    formula_key("SO2"): {"acid": "H2SO3", "anion": {"formula": "SO3", "charge": -2, "polyatomic": True}, "waterReaction": True, "name": "sulfur dioxide"},
    formula_key("SO3"): {"acid": "H2SO4", "anion": {"formula": "SO4", "charge": -2, "polyatomic": True}, "waterReaction": True, "name": "sulfur trioxide"},
    formula_key("N2O5"): {"acid": "HNO3", "anion": {"formula": "NO3", "charge": -1, "polyatomic": True}, "waterReaction": True, "name": "dinitrogen pentoxide"},
    formula_key("N2O3"): {"acid": "HNO2", "anion": {"formula": "NO2", "charge": -1, "polyatomic": True}, "waterReaction": True, "name": "dinitrogen trioxide"},
    formula_key("P2O5"): {"acid": "H3PO4", "anion": {"formula": "PO4", "charge": -3, "polyatomic": True}, "waterReaction": True, "name": "phosphorus pentoxide"},
    formula_key("P4O10"): {"acid": "H3PO4", "anion": {"formula": "PO4", "charge": -3, "polyatomic": True}, "waterReaction": True, "name": "phosphorus pentoxide"},
    formula_key("Cl2O7"): {"acid": "HClO4", "anion": {"formula": "ClO4", "charge": -1, "polyatomic": True}, "waterReaction": True, "name": "dichlorine heptoxide"},
    formula_key("Cl2O"): {"acid": "HClO", "anion": {"formula": "ClO", "charge": -1, "polyatomic": True}, "waterReaction": True, "name": "dichlorine monoxide"},
    formula_key("NO2"): {"acid": "HNO3", "anion": {"formula": "NO3", "charge": -1, "polyatomic": True}, "waterReaction": True, "mixed": True, "name": "nitrogen dioxide"},
    formula_key("CO"): {"acid": None, "anion": None, "waterReaction": False, "name": "carbon monoxide"},
    formula_key("NO"): {"acid": None, "anion": None, "waterReaction": False, "name": "nitric oxide"},
    formula_key("SiO2"): {"acid": None, "anion": None, "waterReaction": False, "name": "silicon dioxide"},
}


def nonmetal_oxide_info(formula: Any) -> Optional[Dict[str, Any]]:
    try:
        p = parse_formula(formula) if isinstance(formula, str) else formula
    except ChemError:
        return None
    if p["charge"] != 0:
        return None
    els = list(p["elements"].keys())
    if "O" not in els:
        return None
    nonmetals = ["C", "N", "S", "P", "Cl", "Br", "I", "Si", "B", "As", "Se"]
    if not all(e == "O" or e in nonmetals for e in els):
        return None
    if len(els) == 1:
        return None
    key = hill_key(p["elements"], 0)
    info = _NONMETAL_OXIDES.get(key)
    if not info:
        return None
    out = dict(info)
    out["formula"] = p["formula"]
    out["key"] = key
    return out


def ionic_counts(cation_charge: int, anion_charge: int) -> Dict[str, int]:
    a = abs(cation_charge)
    b = abs(anion_charge)
    g = _gcd_int(a, b)
    return {"cation_count": b // g, "anion_count": a // g}


def _is_polyatomic_formula(formula: str) -> bool:
    return (not is_element_symbol(formula)) and len(formula) > 1


def format_ionic(cation: Dict[str, Any], anion: Dict[str, Any], options: Optional[Dict[str, Any]] = None) -> str:
    if not cation or not anion:
        raise ChemError("format_ionic requires a cation and an anion")
    if cation["charge"] <= 0:
        raise ChemError("Cation charge must be positive")
    if anion["charge"] >= 0:
        raise ChemError("Anion charge must be negative")
    counts = ionic_counts(cation["charge"], anion["charge"])
    n_cat, n_an = counts["cation_count"], counts["anion_count"]
    cat_formula = cation if isinstance(cation, str) else cation["formula"]
    an_formula = anion if isinstance(anion, str) else anion["formula"]
    if cat_formula == "H":
        match = next((a for a in ACID_LIST if a["anion"] == an_formula and a["anion_charge"] == anion["charge"]), None)
        if match:
            return match["formula"]
        return f"H{n_cat if n_cat > 1 else ''}{an_formula}{n_an if n_an > 1 else ''}"
    if cat_formula == "NH4" and an_formula == "OH":
        return "NH4OH"
    cat_poly = cation.get("polyatomic", _is_polyatomic_formula(cat_formula)) if isinstance(cation, dict) else _is_polyatomic_formula(cat_formula)
    an_poly = anion.get("polyatomic", _is_polyatomic_formula(an_formula)) if isinstance(anion, dict) else _is_polyatomic_formula(an_formula)
    cat_text = f"({cat_formula}){n_cat}" if (cat_poly and n_cat > 1) else f"{cat_formula}{n_cat if n_cat > 1 else ''}"
    an_text = f"({an_formula}){n_an}" if (an_poly and n_an > 1) else f"{an_formula}{n_an if n_an > 1 else ''}"
    return an_text + cat_text if (options or {}).get("reverse") else cat_text + an_text


def format_ionic_anion_first(cation: Dict[str, Any], anion: Dict[str, Any]) -> str:
    return format_ionic(cation, anion, {"reverse": True})


_UNSTABLE_PRODUCTS = {
    formula_key("H2CO3"): ["H2O", "CO2"],
    formula_key("H2SO3"): ["H2O", "SO2"],
    formula_key("H2S2O3"): ["H2O", "SO2", "S"],
    formula_key("NH4OH"): ["H2O", "NH3"],
    formula_key("AgOH"): ["Ag2O", "H2O"],
    formula_key("H2CrO4"): ["H2O", "CrO3"],
}


def decompose_unstable(formula: Any) -> Optional[List[str]]:
    try:
        p = parse_formula(formula) if isinstance(formula, str) else formula
    except ChemError:
        return None
    return _UNSTABLE_PRODUCTS.get(hill_key(p["elements"], 0))


def solubility(formula: Any) -> Dict[str, Any]:
    try:
        p = parse_formula(formula) if isinstance(formula, str) else formula
    except ChemError:
        return {"category": "unknown", "soluble": None, "precipitates": False, "reason": "unparseable formula"}
    if p["charge"] != 0:
        return {"category": "soluble", "soluble": True, "precipitates": False, "ion": True, "reason": "ions are mobile in solution"}
    acid = find_acid(p)
    if acid:
        return {"category": "soluble", "soluble": True, "precipitates": False, "acid": True, "reason": "common acids are soluble in water"}
    key = hill_key(p["elements"], 0)
    ionic = decompose_ionic(p)
    if not ionic:
        ox = nonmetal_oxide_info(p)
        if ox:
            return {
                "category": "reacts" if ox["waterReaction"] else "insoluble",
                "soluble": False, "precipitates": False, "oxide": True,
                "reason": f"{ox['name']} reacts with water to form {ox['acid']}" if ox["waterReaction"] else f"{ox['name']} is not appreciably soluble in water",
            }
        mo = metal_oxide_info(p)
        if mo:
            return {"category": "insoluble", "soluble": False, "precipitates": False, "oxide": True, "reason": "metal oxides are generally insoluble in water"}
        return {"category": "unknown", "soluble": None, "precipitates": False, "reason": "not a recognised simple ionic compound"}
    over = SOL_OVERRIDES.get(key)
    base = {"cation": ionic["cation"], "anion": ionic["anion"]}
    if over:
        cat = over["category"]
        return {
            **base, "category": cat, "soluble": cat == "soluble",
            "precipitates": cat in ("insoluble", "slightly_soluble"),
            "reason": over.get("note") or f"specific rule for {p['formula']}",
        }
    cat_sym = ionic["cation"]["formula"]
    an_sym = ionic["anion"]["formula"]
    sol = REACTION_DATA["solubility"]

    def out(category: str, reason: str) -> Dict[str, Any]:
        return {
            **base, "category": category, "soluble": category == "soluble",
            "precipitates": category in ("insoluble", "slightly_soluble"), "reason": reason,
        }

    # Oxides, peroxides, nitrides, phosphides, carbides and hydrides react with
    # water instead of dissolving into separate ions; keep them molecular.
    if an_sym in ("O", "O2", "N", "P", "C", "H"):
        return out("insoluble", "oxides, peroxides, nitrides, phosphides, carbides and hydrides do not dissolve as separate ions in water")
    if cat_sym in sol["always_soluble_cations"]:
        return out("soluble", f"{ionic['cation']['name']} salts are soluble (alkali metal / ammonium rule)")
    if an_sym in sol["always_soluble_anions"]:
        return out("soluble", f"{ionic['anion']['name']} salts are soluble (nitrate/acetate/chlorate/perchlorate rule)")
    if an_sym == "OH":
        if cat_sym in sol["hydroxide_soluble_cations"]:
            return out("soluble", "hydroxides of Group 1 metals, Ba, Sr and NH4+ are soluble")
        if cat_sym in sol["hydroxide_slightly_soluble_cations"]:
            return out("slightly_soluble", f"{ionic['cation']['name']} hydroxide is only slightly soluble")
        return out("insoluble", f"most metal hydroxides are insoluble ({ionic['cation']['name']} hydroxide is insoluble)")
    if an_sym in ("Cl", "Br", "I"):
        if cat_sym in sol["halide_insoluble_cations"]:
            return out("insoluble", f"halides of Ag, Pb, Hg and Tl are insoluble ({ionic['cation']['name']} halide precipitates)")
        return out("soluble", "most chloride, bromide and iodide salts are soluble")
    if an_sym == "SO4":
        if cat_sym in sol["sulfate_insoluble_cations"]:
            return out("insoluble", "sulfates of Ba, Sr, Pb, Ag and Hg(I) are insoluble")
        return out("soluble", "most sulfate salts are soluble")
    if an_sym in sol["insoluble_anions"]:
        if cat_sym in sol["insoluble_exception_cations"]:
            return out("soluble", "salts of alkali metals and NH4+ are soluble")
        return out("insoluble", f"most {ionic['anion']['name']} salts are insoluble")
    return out("unknown", f"no solubility rule matches {p['formula']}")


def is_soluble_salt(formula: Any) -> bool:
    return solubility(formula)["category"] == "soluble"


# ---------------------------------------------------------------------------
# Net ionic equations
# ---------------------------------------------------------------------------
def ion_formula(base: str, charge: int) -> str:
    return base + charge_suffix(charge)


def dissociate_species(parsed: Dict[str, Any]) -> Optional[List[Dict[str, Any]]]:
    if parsed["charge"] != 0:
        return [{"base": parsed["skeleton"], "formula": parsed["formula"], "charge": parsed["charge"], "count": 1}]
    if parsed.get("is_electron"):
        return None
    phases = parsed.get("phases") or []
    if any(p in ("s", "g", "l", "cr") for p in phases):
        return None
    key = hill_key(parsed["elements"], 0)
    molecular_keys = {hill_key(parse_formula(f)["elements"], 0) for f in ["H2O", "H2O2", "NH3", "CH4", "CO2", "CO", "SO2", "SO3", "NO", "NO2", "N2O", "O2", "O3", "H2", "N2", "F2", "Cl2", "Br2", "I2"]}
    if key in molecular_keys:
        return None
    acid = find_acid(parsed)
    if acid:
        if not acid.get("strong"):
            return None
        terms = []
        if acid["h_count"] > 0:
            terms.append({"base": "H", "formula": ion_formula("H", 1), "charge": 1, "count": acid["h_count"]})
        terms.append({"base": acid["anion"], "formula": ion_formula(acid["anion"], acid["anion_charge"]), "charge": acid["anion_charge"], "count": 1})
        return terms
    base = find_base(parsed)
    if base:
        if base.get("molecular"):
            return None
        if not is_strong_base(base["cation"]["formula"]):
            return None
        return [
            {"base": base["cation"]["formula"], "formula": ion_formula(base["cation"]["formula"], base["cation"]["charge"]), "charge": base["cation"]["charge"], "count": base.get("cation_count", 1)},
            {"base": "OH", "formula": ion_formula("OH", -1), "charge": -1, "count": base.get("anion_count", 1)},
        ]
    ionic = decompose_ionic(parsed)
    if not ionic:
        return None
    sol = solubility(parsed)
    force_aq = "aq" in phases
    can_dissociate = sol["category"] == "soluble" or (force_aq and sol["category"] not in ("insoluble", "slightly_soluble"))
    if not can_dissociate:
        return None
    return [
        {"base": ionic["cation"]["formula"], "formula": ion_formula(ionic["cation"]["formula"], ionic["cation"]["charge"]), "charge": ionic["cation"]["charge"], "count": ionic["cation_count"]},
        {"base": ionic["anion"]["formula"], "formula": ion_formula(ionic["anion"]["formula"], ionic["anion"]["charge"]), "charge": ionic["anion"]["charge"], "count": ionic["anion_count"]},
    ]


def _state_suffix(parsed: Dict[str, Any]) -> Optional[str]:
    if parsed.get("phases"):
        return parsed["phases"][0]
    st = state_for(parsed["formula"])
    if st:
        return st
    sol = solubility(parsed)
    if sol["category"] in ("insoluble", "slightly_soluble"):
        return "s"
    return None


def _build_terms(species_list: Sequence[Any], coefficients: Optional[Sequence[Any]]) -> List[Dict[str, Any]]:
    terms: List[Dict[str, Any]] = []
    for idx, sp in enumerate(species_list):
        parsed = parse_formula(sp) if isinstance(sp, str) else sp
        if coefficients is not None and idx < len(coefficients) and coefficients[idx] is not None:
            coef = int(coefficients[idx])
        else:
            coef = int(parsed["coefficient"]) if parsed.get("coefficient") is not None else 1
        ions = dissociate_species(parsed)
        if ions:
            for ion in ions:
                terms.append({
                    "formula": ion["formula"], "base": ion["base"], "charge": ion["charge"],
                    "coeff": coef * ion["count"], "ion": True, "state": None,
                    "key": f"{ion['formula']}|{ion['charge']}",
                })
        else:
            st = _state_suffix(parsed)
            formula = parsed["formula"] + (f"({st})" if st else "")
            terms.append({
                "formula": formula, "base": parsed["skeleton"], "charge": parsed["charge"],
                "coeff": coef, "ion": False, "state": st,
                "key": f"{parsed['formula']}|{parsed['charge']}|mol",
            })
    return terms


def _format_terms(terms: List[Dict[str, Any]], mode: str) -> str:
    parts = []
    for t in terms:
        if mode == "display":
            f = to_unicode_formula(t["formula"])
        elif mode == "latex":
            f = to_mhchem_formula(t["formula"])
        else:
            f = t["formula"]
        parts.append(f"{t['coeff'] if t['coeff'] > 1 else ''}{f}")
    return " + ".join(parts)


def _equation_bundle(left_terms: List[Dict[str, Any]], right_terms: List[Dict[str, Any]], arrow: str = "→", latex_arrow: str = "->") -> Dict[str, str]:
    eq = f"{_format_terms(left_terms, 'equation')} {arrow} {_format_terms(right_terms, 'equation')}"
    display = f"{_format_terms(left_terms, 'display')} {arrow} {_format_terms(right_terms, 'display')}"
    latex = f"\\ce{{{_format_terms(left_terms, 'latex')} {latex_arrow} {_format_terms(right_terms, 'latex')}}}"
    return {"equation": eq, "display": display, "latex": latex}


def _normalise_net_input(inp: Any) -> Dict[str, Any]:
    if isinstance(inp, str):
        parsed = parse_equation(inp)
        if not parsed["hasArrow"] or not parsed["reactants"] or not parsed["products"]:
            raise ChemError("Both sides of the equation are required for a net ionic equation.")
        return {
            "reactants": parsed["reactants"], "products": parsed["products"],
            "reactantCoefficients": None, "productCoefficients": None,
            "arrow": parsed["arrow"], "arrow_kind": parsed["arrow_kind"],
        }
    if isinstance(inp, dict):
        reactants = inp.get("reactants") or inp.get("left") or []
        products = inp.get("products") or inp.get("right") or []
        rc = inp.get("reactant_coefficients", inp.get("reactantCoefficients"))
        pc = inp.get("product_coefficients", inp.get("productCoefficients"))

        def norm(lst):
            out = []
            for x in lst:
                if isinstance(x, str):
                    out.append(x)
                elif isinstance(x, dict):
                    out.append(x.get("formula") or x.get("raw") or str(x))
                else:
                    out.append(str(x))
            return out

        reactants, products = norm(reactants), norm(products)
        if not reactants or not products:
            raise ChemError("Both reactant and product lists are required.")
        return {
            "reactants": reactants, "products": products,
            "reactantCoefficients": rc, "productCoefficients": pc,
            "arrow": inp.get("arrow", "→"), "arrow_kind": inp.get("arrow_kind", "rightarrow"),
        }
    raise ChemError("net_ionic_equation expects an equation string or a reaction object.")


def net_ionic_equation(inp: Any) -> Dict[str, Any]:
    norm = _normalise_net_input(inp)
    left_terms = _build_terms(norm["reactants"], norm["reactantCoefficients"])
    right_terms = _build_terms(norm["products"], norm["productCoefficients"])
    arrow = "⇌" if norm["arrow_kind"] == "equilibrium" else "→"
    latex_arrow = "<=>" if norm["arrow_kind"] == "equilibrium" else "->"
    any_ions = any(t["ion"] for t in left_terms) or any(t["ion"] for t in right_terms)
    complete = _equation_bundle(left_terms, right_terms, arrow, latex_arrow)
    if not any_ions:
        return {
            "ok": True, "ionic": False, "outcome": "not_ionic",
            "equation": complete["equation"], "display": complete["display"], "latex": complete["latex"],
            "complete_ionic": complete, "net_ionic": complete,
            "spectators": [], "spectator_display": [], "spectator_names": [],
            "note": "No strong electrolyte is present; the molecular equation is already the net equation.",
        }

    def aggregate(terms: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        order: List[str] = []
        table: Dict[str, Dict[str, Any]] = {}
        for t in terms:
            if t["key"] not in table:
                table[t["key"]] = dict(t)
                table[t["key"]]["coeff"] = 0
                order.append(t["key"])
            table[t["key"]]["coeff"] += t["coeff"]
        return [table[k] for k in order]

    agg_left = aggregate(left_terms)
    agg_right = aggregate(right_terms)
    right_map = {t["key"]: t for t in agg_right}
    cancelled: Dict[str, Dict[str, Any]] = {}
    net_left: List[Dict[str, Any]] = []
    for t in agg_left:
        other = right_map.get(t["key"])
        matched = min(t["coeff"], other["coeff"]) if other else 0
        if matched > 0:
            cancelled[t["key"]] = {**t, "coeff": matched}
        rest = t["coeff"] - matched
        if rest > 0:
            net_left.append({**t, "coeff": rest})
    left_map = {t["key"]: t for t in agg_left}
    net_right: List[Dict[str, Any]] = []
    for t in agg_right:
        other = left_map.get(t["key"])
        matched = min(t["coeff"], other["coeff"]) if other else 0
        rest = t["coeff"] - matched
        if rest > 0:
            net_right.append({**t, "coeff": rest})
    spectators = list(cancelled.values())
    spect_display = [to_unicode_formula(t["formula"]) for t in spectators]
    if not net_left and not net_right:
        return {
            "ok": True, "ionic": True, "outcome": "no_reaction",
            "equation": None, "display": None, "latex": None,
            "complete_ionic": complete, "net_ionic": None,
            "spectators": [t["formula"] for t in spectators],
            "spectator_display": spect_display,
            "spectator_names": _reaction_names.names_for([t["formula"] for t in spectators]),
            "note": "All ions appear unchanged on both sides; there is no net ionic reaction.",
        }
    g = 0
    for t in net_left + net_right:
        g = gcd(g, t["coeff"])
    rl = [{**t, "coeff": t["coeff"] // g if g > 1 else t["coeff"]} for t in net_left]
    rr = [{**t, "coeff": t["coeff"] // g if g > 1 else t["coeff"]} for t in net_right]
    net = _equation_bundle(rl, rr, arrow, latex_arrow)

    def ion_record(t: Dict[str, Any]) -> Dict[str, Any]:
        known = _reaction_names.name_for_formula(t["formula"])
        return {
            "formula": t["formula"], "charge": t["charge"], "coeff": t["coeff"],
            "display": f"{t['coeff'] if t['coeff'] > 1 else ''}{to_unicode_formula(t['formula'])}",
            "name": known or t["formula"], "name_known": bool(known),
        }

    return {
        "ok": True, "ionic": True, "outcome": "reaction",
        "equation": net["equation"], "display": net["display"], "latex": net["latex"],
        "complete_ionic": complete, "net_ionic": net,
        "spectators": [t["formula"] for t in spectators],
        "spectator_display": spect_display,
        "spectator_names": _reaction_names.names_for([t["formula"] for t in spectators]),
        "net_left": [ion_record(t) for t in rl],
        "net_right": [ion_record(t) for t in rr],
    }


def try_net_ionic_equation(inp: Any) -> Dict[str, Any]:
    try:
        return net_ionic_equation(inp)
    except ChemError as exc:
        return {"ok": False, "error": str(exc)}


# ---------------------------------------------------------------------------
# Formatting: canonical text, Unicode display, mhchem LaTeX and editor AST
# ---------------------------------------------------------------------------
def _ast_char(value: str, role: str) -> Dict[str, Any]:
    return {"type": "char", "value": value, "role": role}


def _ast_text(text: str, role: str) -> Dict[str, Any]:
    return {"type": "text", "text": str(text), "role": role}


def _number_nodes(s: Any) -> List[Dict[str, Any]]:
    return [_ast_char(ch, "number") for ch in str(s)]


def _scripts_node(base: List[Dict[str, Any]], sub: Optional[List[Dict[str, Any]]], sup: Optional[List[Dict[str, Any]]]) -> Dict[str, Any]:
    sub = sub or []
    sup = sup or []
    return {
        "type": "template", "template": "scripts",
        "slots": [base, sub, sup],
        "props": {"hasSub": bool(sub), "hasSup": bool(sup)},
    }


def _charge_ast_nodes(charge: int) -> List[Dict[str, Any]]:
    if not charge:
        return []
    sign = "+" if charge > 0 else "−"
    mag = abs(charge)
    return [_ast_char(sign, "chem")] if mag == 1 else _number_nodes(mag) + [_ast_char(sign, "chem")]


def _skeleton_to_ast(skeleton: str) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    i = 0
    n = len(skeleton)
    while i < n:
        ch = skeleton[i]
        if ch == " ":
            i += 1
            continue
        if ch in "·⋅*":
            out.append(_ast_char("·", "symbol"))
            i += 1
            j = i
            while j < n and skeleton[j].isdigit():
                j += 1
            if j > i:
                out.extend(_number_nodes(skeleton[i:j]))
                i = j
            continue
        if ch in "([":
            close = ")" if ch == "(" else "]"
            depth = 0
            j = i
            while j < n:
                if skeleton[j] == ch:
                    depth += 1
                elif skeleton[j] == close:
                    depth -= 1
                    if depth == 0:
                        break
                j += 1
            if j >= n:
                out.append(_ast_char(ch, "chem"))
                i += 1
                continue
            inner = _skeleton_to_ast(skeleton[i + 1:j])
            i = j + 1
            digits = ""
            while i < n and skeleton[i].isdigit():
                digits += skeleton[i]
                i += 1
            group_nodes = [_ast_char(ch, "open"), *inner, _ast_char(close, "close")]
            if digits:
                out.append(_scripts_node(group_nodes, _number_nodes(digits), []))
            else:
                out.extend(group_nodes)
            continue
        if "A" <= ch <= "Z":
            sym = ch
            if i + 1 < n and "a" <= skeleton[i + 1] <= "z":
                sym += skeleton[i + 1]
            i += len(sym)
            digits = ""
            while i < n and skeleton[i].isdigit():
                digits += skeleton[i]
                i += 1
            base = [_ast_char(c, "chem") for c in sym]
            if digits:
                out.append(_scripts_node(base, _number_nodes(digits), []))
            else:
                out.extend(base)
            continue
        out.append(_ast_char(ch, "chem"))
        i += 1
    return out


def formula_to_ast_nodes(value: Any) -> List[Dict[str, Any]]:
    text = normalize_chem_text(str(value if value is not None else "").strip())
    if not text:
        return []
    nodes: List[Dict[str, Any]] = []
    sm = re.search(r"\s*\(\s*(s|l|g|aq|cr|am)\s*\)\s*$", text)
    state = None
    if sm:
        state = sm.group(1)
        text = text[:sm.start()].strip()
    cm = re.match(r"^(\d+(?:\.\d+)?)\s*(?=[A-Z(\[\^])", text)
    if cm:
        nodes.extend(_number_nodes(cm.group(1)))
        text = text[cm.end():].strip()
    text = re.sub(r"([A-Za-z0-9)\]])\s*\.\s*(?=\d*[A-Z(\[])", r"\1·", text)
    skel, chg = _extract_charge(text)
    base = _skeleton_to_ast(skel)
    if chg:
        nodes.append(_scripts_node(base, [], _charge_ast_nodes(chg)))
    else:
        nodes.extend(base)
    if state:
        nodes.append(_ast_text(f"({state})", "chem-state"))
    return nodes


def equation_to_ast(inp: str) -> Dict[str, Any]:
    parsed = parse_equation(inp)
    children: List[Dict[str, Any]] = []

    def push_side(species_list: List[Dict[str, Any]]) -> None:
        for idx, sp in enumerate(species_list):
            if idx > 0:
                children.append(_ast_char("+", "operator"))
            state = sp["phases"][0] if sp.get("phases") else None
            nodes: List[Dict[str, Any]] = []
            if sp.get("coefficient") is not None and sp["coefficient"] != 1:
                nodes.extend(_number_nodes(sp["coefficient"]))
            base = _skeleton_to_ast(sp["skeleton"])
            if sp["charge"]:
                nodes.append(_scripts_node(base, [], _charge_ast_nodes(sp["charge"])))
            else:
                nodes.extend(base)
            if state:
                nodes.append(_ast_text(f"({state})", "chem-state"))
            children.extend(nodes)

    above_nodes = [_ast_text(normalize_chem_text(parsed["above"]), "chem")] if parsed["above"] else []
    below_nodes = [_ast_text(normalize_chem_text(parsed["below"]), "chem")] if parsed["below"] else []
    if parsed["hasArrow"]:
        push_side(parsed["reactants"])
        children.append({"type": "template", "template": "arrow", "slots": [above_nodes, below_nodes], "props": {"kind": parsed["arrow_kind"] or "rightarrow"}})
        push_side(parsed["products"])
    else:
        push_side(parsed["reactants"])
    return {"version": 1, "type": "math", "style": "display", "children": children}


def _fmt_species_label(formula: str, state: Optional[str]) -> str:
    if not state:
        return str(formula)
    base = re.sub(r"\s*\((s|l|g|aq|cr|am)\)\s*$", "", str(formula))
    return f"{base}({state})"


def _render_side(species: Sequence[str], coefficients: Optional[Sequence[int]], states: Optional[Sequence[Optional[str]]], mode: str) -> str:
    parts = []
    for i, sp in enumerate(species):
        coef = coefficients[i] if coefficients else 1
        label = _fmt_species_label(sp, states[i] if states else None)
        if mode == "display":
            f = to_unicode_formula(label)
        elif mode == "latex":
            f = to_mhchem_formula(label)
        else:
            f = label
        parts.append(f"{coef if coef and coef != 1 else ''}{f}")
    return " + ".join(parts)


def _latex_arrow(arrow_kind: str, conditions_text: str) -> str:
    base = "<=>" if arrow_kind == "equilibrium" else ("<-" if arrow_kind == "leftarrow" else "->")
    if not conditions_text:
        return base
    cond = conditions_text.replace("Δ", "\\Delta")
    cond = re.sub(r"\s+", " ", cond).strip()
    if cond == "heat":
        cond = "\\Delta"
    return f"{base}[{cond}]"


def build_reaction_ast(reactants: Sequence[str], products: Sequence[str], rc: Optional[Sequence[int]], pc: Optional[Sequence[int]], rs: Optional[Sequence[Optional[str]]], ps: Optional[Sequence[Optional[str]]], arrow_kind: str, conditions_text: str) -> Dict[str, Any]:
    children: List[Dict[str, Any]] = []

    def push_side(lst: Sequence[str], coefs: Optional[Sequence[int]], states: Optional[Sequence[Optional[str]]]) -> None:
        for i, sp in enumerate(lst):
            if i > 0:
                children.append(_ast_char("+", "operator"))
            coef = coefs[i] if coefs and i < len(coefs) and coefs[i] else 1
            if coef != 1:
                children.extend(_number_nodes(coef))
            text = re.sub(r"\s*\((s|l|g|aq|cr|am)\)\s*$", "", str(sp))
            m_state = re.search(r"\((s|l|g|aq|cr|am)\)\s*$", str(sp))
            state = (states[i] if states and i < len(states) and states[i] else None) or (m_state.group(1) if m_state else None)
            skel, chg = _extract_charge(text)
            base = _skeleton_to_ast(skel)
            if chg:
                children.append(_scripts_node(base, [], _charge_ast_nodes(chg)))
            else:
                children.extend(base)
            if state:
                children.append(_ast_text(f"({state})", "chem-state"))

    push_side(reactants, rc, rs)
    above_nodes = [_ast_text(conditions_text, "chem")] if conditions_text else []
    children.append({"type": "template", "template": "arrow", "slots": [above_nodes, []], "props": {"kind": arrow_kind or "rightarrow"}})
    push_side(products, pc, ps)
    return {"version": 1, "type": "math", "style": "display", "children": children}


def format_reaction(spec: Dict[str, Any]) -> Dict[str, Any]:
    reactants = spec["reactants"]
    products = spec["products"]
    rc = spec.get("reactant_coefficients") or [1] * len(reactants)
    pc = spec.get("product_coefficients") or [1] * len(products)
    states = spec.get("states")
    rs = states["reactants"] if states else None
    ps = states["products"] if states else None
    arrow = spec.get("arrow", "→")
    arrow_kind = spec.get("arrow_kind", "rightarrow")
    conditions_text = spec.get("conditions_text", "")
    lhs = _render_side(reactants, rc, None, "equation")
    rhs = _render_side(products, pc, None, "equation")
    lhs_d = _render_side(reactants, rc, None, "display")
    rhs_d = _render_side(products, pc, None, "display")
    lhs_l = _render_side(reactants, rc, None, "latex")
    rhs_l = _render_side(products, pc, None, "latex")
    lhs_s = _render_side(reactants, rc, rs, "equation")
    rhs_s = _render_side(products, pc, ps, "equation")
    lhs_ds = _render_side(reactants, rc, rs, "display")
    rhs_ds = _render_side(products, pc, ps, "display")
    lhs_ls = _render_side(reactants, rc, rs, "latex")
    rhs_ls = _render_side(products, pc, ps, "latex")
    eq_arrow = "⇌" if arrow_kind == "equilibrium" else ("←" if arrow_kind == "leftarrow" else "→")
    ascii_arrow = "<=>" if arrow_kind == "equilibrium" else ("<-" if arrow_kind == "leftarrow" else "->")
    l_arrow = _latex_arrow(arrow_kind, conditions_text)
    equation = f"{lhs} {eq_arrow} {rhs}"
    equation_with_states = f"{lhs_s} {eq_arrow} {rhs_s}"
    display = f"{lhs_d} {eq_arrow} {rhs_d}"
    display_with_states = f"{lhs_ds} {eq_arrow} {rhs_ds}"
    latex = f"\\ce{{{lhs_l} {l_arrow} {rhs_l}}}"
    latex_with_states = f"\\ce{{{lhs_ls} {l_arrow} {rhs_ls}}}"
    ascii_eq = f"{lhs} {ascii_arrow} {rhs}"
    ast = build_reaction_ast(reactants, products, rc, pc, rs, ps, arrow_kind, conditions_text)
    return {
        "equation": equation, "equation_with_states": equation_with_states,
        "display": display, "display_with_states": display_with_states,
        "latex": latex, "latex_with_states": latex_with_states,
        "ascii": ascii_eq, "arrow": eq_arrow, "ast": ast,
    }


def equation_to_latex(equation_string: str) -> str:
    return "\\ce{" + normalize_chem_text(equation_string).replace("→", "->") + "}"


# ---------------------------------------------------------------------------
# Reaction product prediction
# ---------------------------------------------------------------------------
NONMETALS = {"H", "He", "C", "N", "O", "F", "Ne", "P", "S", "Cl", "Ar", "Se", "Br", "Kr", "I", "Xe", "Si", "B", "As", "Te", "At", "Rn"}
METAL_SET = {s for s in CATIONS if s not in NONMETALS}


def _key_of(formula: str) -> str:
    return formula_key(formula)


_K_FORMULAS = [
    "H2O", "H2O2", "O2", "O3", "H2", "N2", "F2", "Cl2", "Br2", "I2", "CO2", "CO", "SO2", "SO3",
    "NO", "NO2", "N2O", "N2O5", "NH3", "CH4", "HCl", "H2SO4", "HNO3", "H2SO3", "H2CO3", "NaOH", "KOH",
    "Ca(OH)2", "CaCO3", "CaO", "Na2O", "Na2O2", "K2O2", "CaO2", "BaO2", "H2S", "SiO2", "C2H2", "CH3OH",
    "C2H5OH", "C6H12O6", "P4", "P2O5", "P4O10", "S", "C", "CaC2", "Al4C3", "Mg3N2", "AlN", "Li3N",
    "NaH", "CaH2", "LiH", "NaCl", "KCl", "Na2SO4", "K2SO4", "Fe2O3", "Fe3O4", "FeO", "CuO", "ZnO",
    "PbO", "Ag2O", "HgO", "MnO2", "KMnO4", "K2Cr2O7", "Na2Cr2O7", "Na2C2O4", "H2C2O4", "FeSO4",
    "FeCl2", "FeCl3", "KI", "NaBr", "NaI", "NaHSO4", "NaHCO3", "Na2CO3",
]
K: Dict[str, str] = {f: _key_of(f) for f in _K_FORMULAS}


def _formula_from_elements(els: Dict[str, int]) -> str:
    syms = list(els.keys())
    if len(syms) != 1:
        return ""
    s = syms[0]
    return s + ("" if els[s] == 1 else str(els[s]))


def make_info(parsed: Dict[str, Any]) -> Dict[str, Any]:
    els = parsed.get("elements") or {}
    syms = list(els.keys())
    total_atoms = sum(els[s] for s in syms)
    key = hill_key(els, parsed["charge"])
    single_element = parsed["charge"] == 0 and len(syms) == 1
    element_symbol = syms[0] if single_element else None
    acid = find_acid(parsed)
    base = find_base(parsed)
    ionic = decompose_ionic(parsed)
    metal_oxide = metal_oxide_info(parsed)
    nonmetal_oxide = nonmetal_oxide_info(parsed)
    sol = solubility(parsed)
    is_permanganate = parsed["charge"] == -1 and len(syms) == 2 and els.get("Mn") == 1 and els.get("O") == 4
    is_dichromate = parsed["charge"] == -2 and len(syms) == 2 and els.get("Cr") == 2 and els.get("O") == 7
    is_oxalate = parsed["charge"] == -2 and len(syms) == 2 and els.get("C") == 2 and els.get("O") == 4
    is_sulfite = parsed["charge"] == -2 and len(syms) == 2 and els.get("S") == 1 and els.get("O") == 3
    is_hydrogen_sulfite = parsed["charge"] == -1 and els.get("H") == 1 and els.get("S") == 1 and els.get("O") == 3
    is_sulfide = (parsed["charge"] == -2 and len(syms) == 1 and els.get("S") == 1) or (parsed["charge"] == -1 and els.get("H") == 1 and els.get("S") == 1)
    return {
        "parsed": parsed, "formula": parsed["formula"], "skeleton": parsed["skeleton"], "key": key,
        "elements": els, "syms": syms, "charge": parsed["charge"], "totalAtoms": total_atoms,
        "phases": parsed.get("phases") or [],
        "singleElement": single_element, "elementSymbol": element_symbol,
        "atom": single_element and total_atoms == 1,
        "isMetalAtom": single_element and total_atoms == 1 and element_symbol in METAL_SET,
        "isMetalElement": single_element and element_symbol in METAL_SET,
        "isNonmetalAtom": single_element and total_atoms == 1 and element_symbol in NONMETALS,
        "acid": acid, "base": base, "ionic": ionic, "metalOxide": metal_oxide,
        "nonmetalOxide": nonmetal_oxide, "sol": sol,
        "isWater": key == K["H2O"], "isO2": key == K["O2"], "isH2": key == K["H2"],
        "isO3": key == K["O3"], "isN2": key == K["N2"], "isCO2": key == K["CO2"],
        "isCO": key == K["CO"], "isSO2": key == K["SO2"], "isSO3": key == K["SO3"],
        "isNO2": key == K["NO2"], "isNO": key == K["NO"], "isNH3": key == K["NH3"],
        "isH2O2": key == K["H2O2"],
        "isHalogen2": (parsed["charge"] == 0 and _formula_from_elements(els) in ("F2", "Cl2", "Br2", "I2")),
        "isHydrocarbon": parsed["charge"] == 0 and "C" in syms and "H" in syms and all(s in ("C", "H") for s in syms),
        "isCHO": parsed["charge"] == 0 and "C" in syms and "H" in syms and all(s in ("C", "H", "O") for s in syms) and key != K["H2CO3"] and key != K["H2O2"],
        "isCarbonate": parsed["charge"] == -2 and len(syms) == 2 and els.get("C") == 1 and els.get("O") == 3,
        "isBicarbonate": parsed["charge"] == -1 and els.get("H") == 1 and els.get("C") == 1 and els.get("O") == 3,
        "isSulfite": is_sulfite, "isHydrogenSulfite": is_hydrogen_sulfite, "isSulfide": is_sulfide,
        "isSulfate": parsed["charge"] == -2 and len(syms) == 2 and els.get("S") == 1 and els.get("O") == 4,
        "isNitrate": parsed["charge"] == -1 and len(syms) == 2 and els.get("N") == 1 and els.get("O") == 3,
        "isChlorate": parsed["charge"] == -1 and len(syms) == 2 and els.get("Cl") == 1 and els.get("O") == 3,
        "isPerchlorate": parsed["charge"] == -1 and len(syms) == 2 and els.get("Cl") == 1 and els.get("O") == 4,
        "isPermanganate": is_permanganate, "isDichromate": is_dichromate, "isOxalate": is_oxalate,
        "isNitrite": parsed["charge"] == -1 and len(syms) == 2 and els.get("N") == 1 and els.get("O") == 2,
        "isBromate": parsed["charge"] == -1 and len(syms) == 2 and els.get("Br") == 1 and els.get("O") == 3,
        "isIodate": parsed["charge"] == -1 and len(syms) == 2 and els.get("I") == 1 and els.get("O") == 3,
        "isHypochlorite": parsed["charge"] == -1 and len(syms) == 2 and els.get("Cl") == 1 and els.get("O") == 1,
        "isThiosulfate": parsed["charge"] == -2 and len(syms) == 2 and els.get("S") == 2 and els.get("O") == 3,
        "isCyanide": parsed["charge"] == -1 and els.get("C") == 1 and els.get("N") == 1,
        "isThiocyanate": parsed["charge"] == -1 and els.get("S") == 1 and els.get("C") == 1 and els.get("N") == 1,
        "isPeroxide": parsed["charge"] == -2 and len(syms) == 1 and els.get("O") == 2,
        "isAmmonium": parsed["charge"] == 1 and els.get("N") == 1 and els.get("H") == 4,
        "isIron2": parsed["charge"] == 2 and len(syms) == 1 and els.get("Fe") == 1,
        "isIron3": parsed["charge"] == 3 and len(syms) == 1 and els.get("Fe") == 1,
        "isIodide": parsed["charge"] == -1 and len(syms) == 1 and els.get("I") == 1,
        "isBromide": parsed["charge"] == -1 and len(syms) == 1 and els.get("Br") == 1,
        "isChloride": parsed["charge"] == -1 and len(syms) == 1 and els.get("Cl") == 1,
        "isTin2": parsed["charge"] == 2 and len(syms) == 1 and els.get("Sn") == 1,
        "isHydrogenIon": parsed["charge"] == 1 and len(syms) == 1 and els.get("H") == 1,
        "isHydroxideIon": parsed["charge"] == -1 and els.get("O") == 1 and els.get("H") == 1,
    }


H_ION = {"formula": "H", "charge": 1, "polyatomic": False, "element": "H", "name": "Hydrogen"}
OH_ION = {"formula": "OH", "charge": -1, "polyatomic": True, "name": "hydroxide"}
O_ION = {"formula": "O", "charge": -2, "polyatomic": False, "element": "O", "name": "Oxygen"}


def _ion_obj(formula: str, charge: int, polyatomic: Optional[bool] = None) -> Dict[str, Any]:
    return {"formula": formula, "charge": charge, "polyatomic": (not is_element_symbol(formula)) if polyatomic is None else polyatomic}


def salt_formula(cation: Dict[str, Any], anion_formula: str, anion_charge: int) -> str:
    return format_ionic(cation, {"formula": anion_formula, "charge": anion_charge, "polyatomic": not is_element_symbol(anion_formula)})


def oxide_of(cation_element: str, charge: Optional[int] = None) -> Optional[str]:
    q = charge if charge is not None else preferred_charge(cation_element)
    cat = cation_from_element(cation_element, q)
    if not cat:
        return None
    return format_ionic(cat, O_ION)


def hydroxide_of(cation_element: str, charge: Optional[int] = None) -> Optional[str]:
    q = charge if charge is not None else preferred_charge(cation_element)
    cat = cation_from_element(cation_element, q)
    if not cat:
        return None
    return format_ionic(cat, OH_ION)


def participant_of(info: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    if info["acid"]:
        return {"kind": "acid", "info": info, "cation": H_ION, "anion": _ion_obj(info["acid"]["anion"], info["acid"]["anion_charge"])}
    if info["base"] and not info["base"].get("molecular"):
        return {"kind": "base", "info": info, "cation": info["base"]["cation"], "anion": OH_ION}
    if info["metalOxide"]:
        return {"kind": "metal_oxide", "info": info, "cation": info["metalOxide"]["cation"], "anion": O_ION}
    if info["ionic"] and not info["acid"] and not info["base"] and not info["metalOxide"]:
        return {"kind": "salt", "info": info, "cation": info["ionic"]["cation"], "anion": info["ionic"]["anion"]}
    return None


H_WITH_ANION = {
    "OH": {"formula": "H2O", "kind": "water"},
    "CO3": {"formula": "H2CO3", "kind": "unstable"},
    "HCO3": {"formula": "H2CO3", "kind": "unstable"},
    "SO3": {"formula": "H2SO3", "kind": "unstable"},
    "HSO3": {"formula": "H2SO3", "kind": "unstable"},
    "S": {"formula": "H2S", "kind": "gas"},
    "HS": {"formula": "H2S", "kind": "gas"},
    "HSO4": {"formula": "H2SO4", "kind": "strong_acid"},
    "HPO4": {"formula": "H3PO4", "kind": "weak_acid"},
    "H2PO4": {"formula": "H3PO4", "kind": "weak_acid"},
    "SiO3": {"formula": "H2SiO3", "kind": "weak_acid"},
}


def combine_ions(cation: Dict[str, Any], anion: Dict[str, Any]) -> Dict[str, Any]:
    cat_f = cation["formula"]
    an_f = anion["formula"]
    if cat_f == "H":
        special = H_WITH_ANION.get(an_f)
        if special:
            if special["kind"] == "water":
                return {"products": ["H2O"], "drivers": ["water"], "state": "l"}
            if special["kind"] == "unstable":
                dec = decompose_unstable(special["formula"]) or [special["formula"]]
                return {"products": dec, "drivers": ["gas"], "gas": "CO2" if special["formula"] == "H2CO3" else "SO2"}
            if special["kind"] == "gas":
                return {"products": ["H2S"], "drivers": ["gas"], "gas": "H2S"}
            if special["kind"] == "strong_acid":
                return {"products": ["H2SO4"], "drivers": []}
            return {"products": [special["formula"]], "drivers": ["weak_acid"]}
        formula = format_ionic(cation, anion)
        acid = find_acid(formula)
        if acid:
            if acid.get("unstable"):
                dec = decompose_unstable(formula) or [formula]
                return {"products": dec, "drivers": ["gas"], "gas": acid["unstable"]}
            return {"products": [formula], "drivers": [] if acid.get("strong") else ["weak_acid"]}
        return {"products": [formula], "drivers": ["weak_acid"]}
    if cat_f == "NH4" and an_f == "OH":
        return {"products": ["H2O", "NH3"], "drivers": ["gas", "water"], "gas": "NH3"}
    formula = format_ionic(cation, anion)
    unstable = decompose_unstable(formula)
    if unstable:
        return {"products": unstable, "drivers": ["water"] if "H2O" in unstable else [], "decomposed_from": formula}
    return {"products": [formula], "drivers": []}


RULES: List[Tuple[str, Any]] = []


def rule(rule_id: str):
    def deco(fn):
        RULES.append((rule_id, fn))
        return fn
    return deco


def pred(spec: Dict[str, Any]) -> Dict[str, Any]:
    out = dict(spec)
    out["__prediction"] = True
    return out


def no_reaction(spec: Dict[str, Any]) -> Dict[str, Any]:
    out = dict(spec)
    out["__no_reaction"] = True
    return out


def cannot(spec: Dict[str, Any]) -> Dict[str, Any]:
    out = dict(spec)
    out["__cannot"] = True
    return out


# ===========================================================================
# Single-reactant decomposition rules
# ===========================================================================
@rule("decomposition_hydrate")
def rule_decomposition_hydrate(ctx):
    reactants, conditions = ctx["reactants"], ctx["conditions"]
    if len(reactants) != 1:
        return None
    r = reactants[0]
    if "·" not in r["skeleton"]:
        return None
    anhydrous = r["skeleton"].split("·")[0]
    try:
        p = parse_formula(anhydrous)
    except ChemError:
        return None
    if not p["elements"]:
        return None
    return pred({
        "products": [anhydrous, "H2O"],
        "reaction_type": "decomposition",
        "reaction_types": ["decomposition"],
        "confidence": "high",
        "explanation": "Heating a hydrate drives off the water of crystallisation, leaving the anhydrous salt.",
        "rules": ["decomposition_hydrate"],
        "conditions_text": conditions["text"] or "heat",
        "aqueous": False,
        "product_states": {"H2O": "g"},
    })


@rule("decomposition_unstable_acid")
def rule_decomposition_unstable_acid(ctx):
    reactants = ctx["reactants"]
    if len(reactants) != 1:
        return None
    r = reactants[0]
    if not r["acid"] or not r["acid"].get("unstable"):
        return None
    gas = r["acid"]["unstable"]
    return pred({
        "products": [gas, "H2O"],
        "reaction_type": "decomposition",
        "reaction_types": ["decomposition"],
        "confidence": "high",
        "explanation": f"{r['acid']['name']} is unstable and decomposes into {'carbon dioxide' if gas == 'CO2' else 'sulfur dioxide'} and water.",
        "rules": ["decomposition_unstable_acid"],
    })


@rule("decomposition_carbonate")
def rule_decomposition_carbonate(ctx):
    reactants = ctx["reactants"]
    if len(reactants) != 1:
        return None
    r = reactants[0]
    if not r["ionic"] or not r["ionic"]["anion"] or r["ionic"]["anion"]["formula"] != "CO3":
        return None
    cat = r["ionic"]["cation"]
    if cat["formula"] == "NH4":
        return None
    if cat["formula"] in ("Na", "K", "Rb", "Cs"):
        return cannot({
            "reason_code": "stable_alkali_carbonate",
            "reason": f"{cat['name']} carbonate is stable to heat and does not decompose to the oxide on ordinary heating.",
            "reaction_type": "decomposition",
            "rules": ["decomposition_carbonate"],
        })
    oxide = oxide_of(cat["formula"], cat["charge"])
    if not oxide:
        return None
    high_conf = cat["formula"] in ("Ca", "Mg", "Ba", "Sr", "Li", "Cu", "Zn", "Fe", "Pb", "Mn", "Co", "Ni")
    return pred({
        "products": [oxide, "CO2"],
        "reaction_type": "decomposition",
        "reaction_types": ["decomposition"],
        "confidence": "high" if high_conf else "medium",
        "explanation": f"Metal carbonates decompose on heating to the metal oxide and carbon dioxide ({cat['name']} carbonate → {cat['name'].lower()} oxide + CO2).",
        "rules": ["decomposition_carbonate"],
        "conditions_text": "heat",
        "aqueous": False,
    })


@rule("decomposition_bicarbonate")
def rule_decomposition_bicarbonate(ctx):
    reactants = ctx["reactants"]
    if len(reactants) != 1:
        return None
    r = reactants[0]
    if not r["ionic"] or not r["ionic"]["anion"] or r["ionic"]["anion"]["formula"] != "HCO3":
        return None
    cat = r["ionic"]["cation"]
    if cat["formula"] == "NH4":
        return pred({
            "products": ["NH3", "CO2", "H2O"],
            "reaction_type": "decomposition",
            "reaction_types": ["decomposition"],
            "confidence": "high",
            "explanation": "Ammonium hydrogen carbonate decomposes on warming to ammonia, carbon dioxide and water.",
            "rules": ["decomposition_bicarbonate"],
            "conditions_text": "heat",
        })
    if cat["formula"] in ("Na", "K"):
        carbon = salt_formula(cat, "CO3", -2)
        return pred({
            "products": [carbon, "CO2", "H2O"],
            "reaction_type": "decomposition",
            "reaction_types": ["decomposition"],
            "confidence": "high",
            "explanation": "Bicarbonates decompose on heating to the carbonate, carbon dioxide and water.",
            "rules": ["decomposition_bicarbonate"],
            "conditions_text": "heat",
        })
    if cat["charge"] == 2:
        return pred({
            "products": [cat["formula"] + "CO3", "CO2", "H2O"],
            "reaction_type": "decomposition",
            "reaction_types": ["decomposition"],
            "confidence": "high",
            "explanation": "Metal hydrogen carbonates decompose on heating to the metal carbonate, carbon dioxide and water.",
            "rules": ["decomposition_bicarbonate"],
            "conditions_text": "heat",
        })
    return None


@rule("decomposition_hydroxide")
def rule_decomposition_hydroxide(ctx):
    reactants = ctx["reactants"]
    if len(reactants) != 1:
        return None
    r = reactants[0]
    if not r["base"] or r["base"].get("molecular"):
        return None
    cat = r["base"]["cation"]
    if cat["formula"] in ("Na", "K", "Rb", "Cs"):
        return cannot({
            "reason_code": "stable_alkali_hydroxide",
            "reason": f"{cat['name']} hydroxide is thermally stable and does not decompose to the oxide on heating.",
            "reaction_type": "decomposition",
            "rules": ["decomposition_hydroxide"],
        })
    oxide = oxide_of(cat["formula"], cat["charge"])
    if not oxide:
        return None
    return pred({
        "products": [oxide, "H2O"],
        "reaction_type": "decomposition",
        "reaction_types": ["decomposition"],
        "confidence": "high",
        "explanation": "Most metal hydroxides decompose on heating to the metal oxide and water (except alkali metal hydroxides).",
        "rules": ["decomposition_hydroxide"],
        "conditions_text": "heat",
    })


@rule("decomposition_chlorate")
def rule_decomposition_chlorate(ctx):
    reactants, conditions = ctx["reactants"], ctx["conditions"]
    if len(reactants) != 1:
        return None
    r = reactants[0]
    if not r["ionic"] or not r["ionic"]["anion"]:
        return None
    an = r["ionic"]["anion"]
    if an["formula"] not in ("ClO3", "ClO4"):
        return None
    cat = r["ionic"]["cation"]
    chloride = format_ionic(cat, {"formula": "Cl", "charge": -1, "polyatomic": False})
    extra = " (MnO2 is commonly used as a catalyst)" if an["formula"] == "ClO3" else ""
    return pred({
        "products": [chloride, "O2"],
        "reaction_type": "decomposition",
        "reaction_types": ["decomposition", "redox"],
        "confidence": "high",
        "explanation": f"{an['name']} salts decompose on heating to the chloride and oxygen{extra}.",
        "rules": ["decomposition_chlorate"],
        "conditions_text": f"heat, catalyst {conditions['catalyst']}" if conditions.get("catalyst") else "heat",
    })


@rule("decomposition_peroxide")
def rule_decomposition_peroxide(ctx):
    reactants, conditions = ctx["reactants"], ctx["conditions"]
    if len(reactants) != 1:
        return None
    r = reactants[0]
    if r["key"] == K["H2O2"]:
        cond_text = f"catalyst {conditions['catalyst']}" if conditions.get("catalyst") else (conditions.get("text") or "")
        return pred({
            "products": ["H2O", "O2"],
            "reaction_type": "decomposition",
            "reaction_types": ["decomposition", "redox"],
            "confidence": "high",
            "explanation": "Hydrogen peroxide decomposes slowly at room temperature and rapidly with a catalyst (MnO2, catalase or light) into water and oxygen.",
            "rules": ["decomposition_peroxide"],
            "conditions_text": cond_text,
            "product_states": {"H2O": "l", "O2": "g"},
        })
    if r["ionic"] and r["ionic"]["anion"] and r["ionic"]["anion"]["formula"] == "O2" and r["ionic"]["anion"]["charge"] == -2:
        cat = r["ionic"]["cation"]
        if cat["formula"] in ("Na", "K", "Li", "Ca", "Ba", "Sr", "Mg"):
            oxide = oxide_of(cat["formula"], cat["charge"])
            return pred({
                "products": [oxide, "O2"],
                "reaction_type": "decomposition",
                "reaction_types": ["decomposition", "redox"],
                "confidence": "high",
                "explanation": "Peroxides decompose on heating to the metal oxide and oxygen.",
                "rules": ["decomposition_peroxide"],
                "conditions_text": "heat",
            })
    return None


@rule("decomposition_oxide")
def rule_decomposition_oxide(ctx):
    reactants, conditions = ctx["reactants"], ctx["conditions"]
    if len(reactants) != 1:
        return None
    r = reactants[0]
    table = {
        formula_key("HgO"): "Hg",
        formula_key("Ag2O"): "Ag",
        formula_key("PtO2"): "Pt",
        formula_key("Au2O3"): "Au",
    }
    if r["key"] in table:
        metal = table[r["key"]]
        return pred({
            "products": [metal, "O2"],
            "reaction_type": "decomposition",
            "reaction_types": ["decomposition", "redox"],
            "confidence": "high",
            "explanation": "Some heavy-metal oxides (HgO, Ag2O) decompose on heating to the metal and oxygen.",
            "rules": ["decomposition_oxide"],
            "conditions_text": conditions.get("text") or "heat",
        })
    return None


@rule("decomposition_electrolysis")
def rule_decomposition_electrolysis(ctx):
    reactants, conditions = ctx["reactants"], ctx["conditions"]
    if len(reactants) != 1:
        return None
    r = reactants[0]
    if not conditions.get("electrolysis"):
        if r["isWater"]:
            return cannot({
                "reason_code": "needs_electrolysis",
                "reason": "Water does not decompose on heating; electrolysis is needed to split it into hydrogen and oxygen.",
                "reaction_type": "decomposition",
                "rules": ["decomposition_electrolysis"],
            })
        if (r["ionic"] and r["ionic"]["cation"] and not r["ionic"]["cation"]["polyatomic"] and r["ionic"]["anion"] and r["ionic"]["anion"]["formula"] in ("Cl", "O")):
            if r["ionic"]["cation"]["formula"] in ("Na", "K", "Li", "Mg", "Ca", "Al"):
                return cannot({
                    "reason_code": "needs_molten_electrolysis",
                    "reason": f"{r['formula']} is stable to heat; it decomposes only by electrolysis of the molten salt (or, for Al2O3, in molten cryolite).",
                    "reaction_type": "decomposition",
                    "rules": ["decomposition_electrolysis"],
                })
        return None
    if r["isWater"]:
        return pred({
            "products": ["H2", "O2"],
            "reaction_type": "decomposition",
            "reaction_types": ["decomposition", "redox"],
            "confidence": "high",
            "explanation": "Electrolysis of water produces hydrogen at the cathode and oxygen at the anode.",
            "rules": ["decomposition_electrolysis"],
            "conditions_text": conditions.get("text") or "electrolysis",
            "product_states": {"H2": "g", "O2": "g"},
        })
    if r["ionic"] and r["ionic"]["anion"] and r["ionic"]["cation"] and not r["ionic"]["cation"]["polyatomic"]:
        cat = r["ionic"]["cation"]
        an = r["ionic"]["anion"]
        if an["formula"] == "Cl" and an["charge"] == -1:
            return pred({
                "products": [cat["formula"], "Cl2"],
                "reaction_type": "decomposition",
                "reaction_types": ["decomposition", "redox"],
                "confidence": "high",
                "explanation": "Electrolysis of the molten chloride gives the metal and chlorine gas.",
                "rules": ["decomposition_electrolysis"],
                "conditions_text": conditions.get("text") or "electrolysis (molten)",
            })
        if cat["formula"] == "Al" and an["formula"] == "O":
            return pred({
                "products": ["Al", "O2"],
                "reaction_type": "decomposition",
                "reaction_types": ["decomposition", "redox"],
                "confidence": "high",
                "explanation": "Electrolysis of alumina dissolved in molten cryolite gives aluminium and oxygen.",
                "rules": ["decomposition_electrolysis"],
                "conditions_text": conditions.get("text") or "electrolysis (molten, cryolite)",
            })
        if cat["formula"] == "Mg" and an["formula"] == "Cl":
            return pred({
                "products": ["Mg", "Cl2"],
                "reaction_type": "decomposition",
                "reaction_types": ["decomposition", "redox"],
                "confidence": "high",
                "explanation": "Electrolysis of molten magnesium chloride gives magnesium and chlorine.",
                "rules": ["decomposition_electrolysis"],
                "conditions_text": conditions.get("text") or "electrolysis (molten)",
            })
    return None


@rule("decomposition_permanganate")
def rule_decomposition_permanganate(ctx):
    reactants, conditions = ctx["reactants"], ctx["conditions"]
    if len(reactants) != 1:
        return None
    r = reactants[0]
    if not r["ionic"] or not r["ionic"]["anion"] or r["ionic"]["anion"]["formula"] != "MnO4" or r["ionic"]["anion"]["charge"] != -1:
        return None
    cat = r["ionic"]["cation"]
    if cat["formula"] not in ("K", "Na"):
        return None
    manganate = format_ionic(cat, {"formula": "MnO4", "charge": -2, "polyatomic": True})
    return pred({
        "products": [manganate, "MnO2", "O2"],
        "reaction_type": "decomposition",
        "reaction_types": ["decomposition", "redox"],
        "confidence": "high",
        "explanation": "Heating a permanganate gives the manganate, manganese(IV) oxide and oxygen.",
        "rules": ["decomposition_permanganate"],
        "conditions_text": conditions.get("text") or "heat",
        "product_states": {"MnO2": "s", "O2": "g"},
    })


@rule("decomposition_nitrate")
def rule_decomposition_nitrate(ctx):
    reactants, conditions = ctx["reactants"], ctx["conditions"]
    if len(reactants) != 1:
        return None
    r = reactants[0]
    if not r["ionic"] or not r["ionic"]["anion"] or r["ionic"]["anion"]["formula"] != "NO3" or r["ionic"]["anion"]["charge"] != -1:
        return None
    cat = r["ionic"]["cation"]
    if cat["formula"] in ("Li", "Na", "K", "Rb", "Cs"):
        nitrite = format_ionic(cat, {"formula": "NO2", "charge": -1, "polyatomic": True})
        return pred({
            "products": [nitrite, "O2"],
            "reaction_type": "decomposition",
            "reaction_types": ["decomposition", "redox"],
            "confidence": "high",
            "explanation": "Alkali metal nitrates decompose on heating to the nitrite and oxygen.",
            "rules": ["decomposition_nitrate"],
            "conditions_text": conditions.get("text") or "heat",
        })
    if cat["formula"] == "Ag":
        return pred({
            "products": ["Ag", "NO2", "O2"],
            "reaction_type": "decomposition",
            "reaction_types": ["decomposition", "redox"],
            "confidence": "high",
            "explanation": "Silver nitrate decomposes on heating to silver, nitrogen dioxide and oxygen.",
            "rules": ["decomposition_nitrate"],
            "conditions_text": conditions.get("text") or "heat",
        })
    if not cat["polyatomic"]:
        oxide = oxide_of(cat["formula"], cat["charge"])
        if not oxide:
            return None
        return pred({
            "products": [oxide, "NO2", "O2"],
            "reaction_type": "decomposition",
            "reaction_types": ["decomposition", "redox"],
            "confidence": "high",
            "explanation": "Most metal nitrates decompose on heating to the metal oxide, nitrogen dioxide and oxygen.",
            "rules": ["decomposition_nitrate"],
            "conditions_text": conditions.get("text") or "heat",
        })
    return None


@rule("decomposition_ammonium")
def rule_decomposition_ammonium(ctx):
    reactants, conditions = ctx["reactants"], ctx["conditions"]
    if len(reactants) != 1:
        return None
    r = reactants[0]
    if r["key"] == formula_key("NH4HCO3"):
        return pred({"products": ["NH3", "CO2", "H2O"], "reaction_type": "decomposition", "reaction_types": ["decomposition"], "confidence": "high", "explanation": "Ammonium hydrogen carbonate decomposes on warming into ammonia, carbon dioxide and water.", "rules": ["decomposition_ammonium"], "conditions_text": conditions.get("text") or "heat"})
    if r["key"] == formula_key("(NH4)2CO3"):
        return pred({"products": ["NH3", "CO2", "H2O"], "reaction_type": "decomposition", "reaction_types": ["decomposition"], "confidence": "high", "explanation": "Ammonium carbonate decomposes on warming into ammonia, carbon dioxide and water.", "rules": ["decomposition_ammonium"], "conditions_text": conditions.get("text") or "heat"})
    if r["key"] == formula_key("NH4NO2"):
        return pred({"products": ["N2", "H2O"], "reaction_type": "decomposition", "reaction_types": ["decomposition", "redox"], "confidence": "high", "explanation": "Ammonium nitrite decomposes on heating to nitrogen and water.", "rules": ["decomposition_ammonium"], "conditions_text": conditions.get("text") or "heat"})
    if r["key"] == formula_key("NH4NO3"):
        return pred({"products": ["N2O", "H2O"], "reaction_type": "decomposition", "reaction_types": ["decomposition", "redox"], "confidence": "high", "explanation": "Ammonium nitrate decomposes on careful heating to dinitrogen oxide (nitrous oxide) and water.", "rules": ["decomposition_ammonium"], "conditions_text": conditions.get("text") or "heat"})
    if r["key"] == formula_key("NH4Cl"):
        return pred({"products": ["NH3", "HCl"], "reaction_type": "decomposition", "reaction_types": ["decomposition"], "confidence": "high", "explanation": "Ammonium chloride sublimes/decomposes on heating to ammonia and hydrogen chloride (which recombine on cooling).", "rules": ["decomposition_ammonium"], "conditions_text": conditions.get("text") or "heat"})
    if r["key"] == formula_key("NH4OH"):
        return pred({"products": ["NH3", "H2O"], "reaction_type": "decomposition", "reaction_types": ["decomposition"], "confidence": "high", "explanation": "Ammonium hydroxide is unstable and breaks down into ammonia and water.", "rules": ["decomposition_ammonium"]})
    return None


@rule("decomposition_ozone")
def rule_decomposition_ozone(ctx):
    reactants = ctx["reactants"]
    if len(reactants) != 1:
        return None
    if reactants[0]["key"] != K["O3"]:
        return None
    return pred({"products": ["O2"], "reaction_type": "decomposition", "reaction_types": ["decomposition", "redox"], "confidence": "high", "explanation": "Ozone decomposes to dioxygen.", "rules": ["decomposition_ozone"]})


@rule("decomposition_nitric_acid")
def rule_decomposition_nitric_acid(ctx):
    reactants, conditions = ctx["reactants"], ctx["conditions"]
    if len(reactants) != 1:
        return None
    r = reactants[0]
    if r["key"] != formula_key("HNO3"):
        return None
    if not (conditions.get("light") or conditions.get("heat")):
        return None
    return pred({
        "products": ["NO2", "O2", "H2O"],
        "reaction_type": "decomposition",
        "reaction_types": ["decomposition", "redox"],
        "confidence": "medium",
        "explanation": "Nitric acid decomposes slowly in light or on heating into nitrogen dioxide, oxygen and water.",
        "rules": ["decomposition_nitric_acid"],
        "conditions_text": conditions.get("text") or "light or heat",
    })


@rule("decomposition_silver_halide")
def rule_decomposition_silver_halide(ctx):
    reactants, conditions = ctx["reactants"], ctx["conditions"]
    if len(reactants) != 1:
        return None
    r = reactants[0]
    if not conditions.get("light"):
        return None
    if not r["ionic"] or r["ionic"]["cation"]["formula"] != "Ag":
        return None
    an = r["ionic"]["anion"]
    if an["formula"] not in ("Cl", "Br", "I"):
        return None
    return pred({
        "products": ["Ag", f"{an['formula']}2"],
        "reaction_type": "decomposition",
        "reaction_types": ["decomposition", "redox"],
        "confidence": "medium",
        "explanation": "Silver halides decompose in light to silver and the halogen.",
        "rules": ["decomposition_silver_halide"],
        "conditions_text": conditions.get("text") or "light",
    })


# ===========================================================================
# Combustion and oxidation in oxygen
# ===========================================================================
@rule("combustion_oxygen")
def rule_combustion_oxygen(ctx):
    reactants, conditions = ctx["reactants"], ctx["conditions"]
    oxy = [r for r in reactants if r["isO2"]]
    if not oxy:
        return None
    fuels = [r for r in reactants if not r["isO2"]]
    if len(fuels) != 1:
        return None
    f = fuels[0]
    if f["singleElement"] and f["totalAtoms"] == 1:
        sym = f["elementSymbol"]
        if sym == "C":
            if conditions.get("limited"):
                return pred({"products": ["CO"], "reaction_type": "combustion", "reaction_types": ["combustion", "redox"], "confidence": "medium", "explanation": "Limited oxygen gives incomplete combustion of carbon to carbon monoxide.", "rules": ["combustion_oxygen"], "conditions_text": conditions.get("text") or "limited O2"})
            return pred({"products": ["CO2"], "reaction_type": "combustion", "reaction_types": ["combustion", "redox"], "confidence": "high", "explanation": "Carbon burns in excess oxygen to carbon dioxide.", "rules": ["combustion_oxygen"], "conditions_text": conditions.get("text") or "ignition"})
        if sym == "S":
            return pred({"products": ["SO2"], "reaction_type": "combustion", "reaction_types": ["combustion", "redox"], "confidence": "high", "explanation": "Sulfur burns in oxygen to sulfur dioxide.", "rules": ["combustion_oxygen"], "conditions_text": conditions.get("text") or "ignition"})
        if sym == "H":
            return None
        if sym == "P":
            return pred({"products": ["P2O5"], "reaction_type": "combustion", "reaction_types": ["combustion", "redox"], "confidence": "high", "explanation": "Phosphorus burns in excess oxygen to phosphorus(V) oxide (P4O10 / P2O5).", "rules": ["combustion_oxygen"], "conditions_text": conditions.get("text") or "ignition"})
        if sym in ("Au", "Pt", "Ag", "Pd", "Rh", "Ir"):
            return no_reaction({"reaction_type": "oxidation", "reaction_types": ["oxidation"], "confidence": "high", "explanation": f"{element_name(sym)} is too unreactive to combine directly with oxygen under ordinary conditions.", "rules": ["combustion_oxygen"], "reason_code": "noble_metal_oxygen"})
        if sym in METAL_SET:
            if sym == "Fe":
                return pred({"products": ["Fe3O4"], "reaction_type": "synthesis", "reaction_types": ["synthesis", "oxidation", "redox"], "confidence": "high", "explanation": "Iron burns in oxygen to form iron(II,III) oxide (Fe3O4). Rusting in moist air gives hydrated iron(III) oxide instead.", "rules": ["combustion_oxygen"], "conditions_text": conditions.get("text") or "ignition"})
            q = preferred_charge(sym)
            oxide = oxide_of(sym, q)
            if not oxide:
                return None
            conf = "high"
            note = ""
            if sym == "Na":
                conf = "medium"
                note = "Sodium normally forms Na2O at room temperature and Na2O2 with excess oxygen."
            if sym == "K":
                conf = "medium"
                note = "Potassium can also form the superoxide KO2 in excess oxygen."
            return pred({
                "products": [oxide], "reaction_type": "synthesis",
                "reaction_types": ["synthesis", "oxidation", "redox"],
                "confidence": conf,
                "explanation": f"{element_name(sym)} combines with oxygen to form {oxide}." + (f" {note}" if note else ""),
                "rules": ["combustion_oxygen"], "conditions_text": conditions.get("text") or "ignition",
            })
        if sym == "Si":
            return pred({"products": ["SiO2"], "reaction_type": "synthesis", "reaction_types": ["synthesis", "oxidation", "redox"], "confidence": "high", "explanation": "Silicon burns in oxygen to silicon dioxide.", "rules": ["combustion_oxygen"], "conditions_text": conditions.get("text") or "ignition"})
    if f["key"] == K["H2"]:
        return pred({"products": ["H2O"], "reaction_type": "combustion", "reaction_types": ["combustion", "synthesis", "redox"], "confidence": "high", "explanation": "Hydrogen burns in oxygen (or air) to form water.", "rules": ["combustion_oxygen"], "conditions_text": conditions.get("text") or "ignition", "product_states": {"H2O": "l"}})
    if f["key"] == K["CO"]:
        return pred({"products": ["CO2"], "reaction_type": "combustion", "reaction_types": ["combustion", "oxidation", "redox"], "confidence": "high", "explanation": "Carbon monoxide burns in oxygen to carbon dioxide.", "rules": ["combustion_oxygen"], "conditions_text": conditions.get("text") or "ignition"})
    if f["key"] == formula_key("H2S"):
        return pred({"products": ["SO2", "H2O"], "reaction_type": "combustion", "reaction_types": ["combustion", "redox"], "confidence": "high", "explanation": "Hydrogen sulfide burns in excess oxygen to sulfur dioxide and water.", "rules": ["combustion_oxygen"], "conditions_text": conditions.get("text") or "ignition"})
    if f["isNH3"]:
        if conditions.get("catalyst") in ("Pt", "Rh"):
            return pred({"products": ["NO", "H2O"], "reaction_type": "oxidation", "reaction_types": ["oxidation", "redox"], "confidence": "high", "explanation": "Catalytic oxidation of ammonia over hot platinum/rhodium gauze gives nitrogen monoxide and water (Ostwald process).", "rules": ["combustion_oxygen"], "conditions_text": f"catalyst {conditions['catalyst']}, heat", "product_states": {"NO": "g", "H2O": "g"}})
        return pred({"products": ["N2", "H2O"], "reaction_type": "combustion", "reaction_types": ["combustion", "redox"], "confidence": "high", "explanation": "Ammonia burns in oxygen to nitrogen and water (without a catalyst).", "rules": ["combustion_oxygen"], "conditions_text": conditions.get("text") or "ignition"})
    if f["isHydrocarbon"] or f["isCHO"]:
        if conditions.get("limited"):
            return pred({
                "products": ["CO", "H2O"], "reaction_type": "combustion",
                "reaction_types": ["combustion", "incomplete_combustion", "redox"],
                "confidence": "medium",
                "explanation": "With limited oxygen, a hydrocarbon or oxygenate undergoes incomplete combustion to carbon monoxide and water.",
                "rules": ["combustion_oxygen"], "conditions_text": conditions.get("text") or "limited O2",
            })
        kind = "hydrocarbon" if f["isHydrocarbon"] else "oxygen-containing organic compound"
        return pred({
            "products": ["CO2", "H2O"], "reaction_type": "combustion",
            "reaction_types": ["combustion", "redox"],
            "confidence": "high",
            "explanation": f"Complete combustion of a {kind} in excess oxygen gives carbon dioxide and water.",
            "rules": ["combustion_oxygen"], "conditions_text": conditions.get("text") or "ignition",
            "product_states": {"CO2": "g", "H2O": "l"},
        })
    return None


# ===========================================================================
# Synthesis (combination) rules
# ===========================================================================
DIRECT_COMBINATION = {
    "ClFe": "FeCl3",
    "FeS": "FeS",
    "CuS": "CuS",
    "ClCu": "CuCl2",
    "CuO": "CuO",
    "FeO": "Fe3O4",
    "OFe": "Fe3O4",
    "CCa": "CaC2",
    "CAl": "Al4C3",
    "HNa": "NaH",
    "CaH": "CaH2",
    "HLi": "LiH",
    "ClSn": "SnCl4",
    "MgN": "Mg3N2",
    "AlN": "AlN",
    "LiN": "Li3N",
}


def _pair_key(a: str, b: str) -> str:
    return "".join(sorted([a, b]))


@rule("synthesis_elements")
def rule_synthesis_elements(ctx):
    reactants, conditions = ctx["reactants"], ctx["conditions"]
    if len(reactants) != 2:
        return None
    a, b = reactants
    if not a["singleElement"] or not b["singleElement"]:
        return None
    sa, sb = a["elementSymbol"], b["elementSymbol"]
    if sa == sb:
        return None
    pk = _pair_key(sa, sb)
    metal = a if (sa in METAL_SET and sb not in METAL_SET) else (b if (sb in METAL_SET and sa not in METAL_SET) else None)
    nonmetal = b if metal is a else (a if metal is b else None)
    if metal and nonmetal:
        ms, ns = metal["elementSymbol"], nonmetal["elementSymbol"]
        if ns == "O" and ms in ("Au", "Pt", "Ag", "Pd", "Rh", "Ir"):
            return None
        product = DIRECT_COMBINATION.get(pk)
        if not product:
            anion_charge = ANIONS.get(ns)
            q = preferred_charge(ms)
            if anion_charge is None or q is None:
                return None
            cat = cation_from_element(ms, q)
            an = {"formula": ns, "charge": -anion_charge, "polyatomic": False, "element": ns, "name": element_name(ns)}
            product = format_ionic(cat, an)
        notes = []
        if pk == "ClFe":
            notes.append("Chlorine oxidises iron to Fe(III); with sulfur the product is FeS.")
        if pk == "FeO":
            notes.append("Iron burns in oxygen to Fe3O4; Fe2O3 is the usual rust-related oxide.")
        cond_text = conditions.get("text") or ("ignition" if pk in ("FeO", "ClFe") else "")
        return pred({
            "products": [product], "reaction_type": "synthesis",
            "reaction_types": ["synthesis", "redox"], "confidence": "high",
            "explanation": f"{element_name(ms)} combines directly with {element_name(ns)} to form {product}.",
            "rules": ["synthesis_elements"], "conditions_text": cond_text, "notes": notes,
        })
    pair = "-".join(sorted([sa, sb]))

    def mk(product, explanation, **extra):
        spec = {
            "products": [product], "reaction_type": "synthesis",
            "reaction_types": ["synthesis", "redox"], "confidence": "high",
            "explanation": explanation, "rules": ["synthesis_elements"],
        }
        spec.update(extra)
        return pred(spec)

    if pair == "Cl-H":
        return mk("HCl", "Hydrogen and chlorine combine on heating or in light to form hydrogen chloride.", conditions_text=conditions.get("text") or "heat or light")
    if pair == "F-H":
        return mk("HF", "Hydrogen and fluorine combine explosively to form hydrogen fluoride.", conditions_text=conditions.get("text") or "")
    if pair == "Br-H":
        return mk("HBr", "Hydrogen and bromine combine on heating to form hydrogen bromide.", conditions_text=conditions.get("text") or "heat")
    if pair == "H-I":
        return mk("HI", "Hydrogen and iodine combine reversibly (equilibrium) to form hydrogen iodide.", confidence="medium", reaction_types=["synthesis", "equilibrium"])
    if pair == "H-N":
        conf = "high" if (conditions.get("catalyst") or conditions.get("high_pressure") or conditions.get("heat")) else "medium"
        return pred({
            "products": ["NH3"], "reaction_type": "synthesis",
            "reaction_types": ["synthesis", "equilibrium", "redox"], "confidence": conf,
            "explanation": "Nitrogen and hydrogen combine reversibly to ammonia (Haber process: high temperature, high pressure, iron catalyst).",
            "rules": ["synthesis_elements"], "conditions_text": conditions.get("text") or "high temperature, high pressure, iron catalyst",
            "arrow_kind": "equilibrium",
        })
    if pair == "N-O":
        return pred({
            "products": ["NO"], "reaction_type": "synthesis",
            "reaction_types": ["synthesis", "redox"], "confidence": "medium",
            "explanation": "Nitrogen and oxygen combine only at very high temperature (electric arc or lightning) to form nitrogen monoxide.",
            "rules": ["synthesis_elements"], "conditions_text": conditions.get("text") or "electric arc, high temperature",
        })
    if pair == "O-S":
        return None
    if pair == "C-H":
        return pred({"products": ["CH4"], "reaction_type": "synthesis", "reaction_types": ["synthesis", "redox"], "confidence": "medium", "explanation": "Carbon and hydrogen can combine at high temperature over a catalyst to form methane.", "rules": ["synthesis_elements"], "conditions_text": conditions.get("text") or "high temperature, catalyst"})
    return None


@rule("synthesis_oxide_oxygen")
def rule_synthesis_oxide_oxygen(ctx):
    reactants, conditions = ctx["reactants"], ctx["conditions"]
    if len(reactants) != 2:
        return None
    others = [r for r in reactants if not r["isO2"]]
    if len(others) != 1 or len([r for r in reactants if r["isO2"]]) != 1:
        return None
    other = others[0]
    if other["key"] == K["SO2"]:
        return pred({"products": ["SO3"], "reaction_type": "synthesis", "reaction_types": ["synthesis", "oxidation", "redox", "equilibrium"], "confidence": "high" if conditions.get("catalyst") else "medium", "explanation": "Sulfur dioxide is oxidised to sulfur trioxide over a vanadium(V) oxide catalyst (contact process); the reaction is reversible.", "rules": ["synthesis_oxide_oxygen"], "conditions_text": conditions.get("text") or "V2O5 catalyst, heat", "arrow_kind": "equilibrium"})
    if other["key"] == K["NO"]:
        return pred({"products": ["NO2"], "reaction_type": "synthesis", "reaction_types": ["synthesis", "oxidation", "redox"], "confidence": "high", "explanation": "Nitrogen monoxide reacts rapidly with oxygen in air to form nitrogen dioxide.", "rules": ["synthesis_oxide_oxygen"], "conditions_text": conditions.get("text") or ""})
    return None


@rule("synthesis_oxides_water")
def rule_synthesis_oxides_water(ctx):
    reactants, conditions = ctx["reactants"], ctx["conditions"]
    if len(reactants) != 2:
        return None
    waters = [r for r in reactants if r["isWater"]]
    if not waters:
        return None
    others = [r for r in reactants if not r["isWater"]]
    if not others:
        return None
    other = others[0]
    if other["metalOxide"]:
        cat = other["metalOxide"]["cation"]
        if cat["formula"] in ("Li", "Na", "K", "Rb", "Cs", "Ca", "Sr", "Ba"):
            hyd = hydroxide_of(cat["formula"], cat["charge"])
            return pred({"products": [hyd], "reaction_type": "synthesis", "reaction_types": ["synthesis", "acid_base"], "confidence": "high", "explanation": f"A soluble basic oxide reacts with water to form the metal hydroxide ({hyd}).", "rules": ["synthesis_oxides_water"], "conditions_text": conditions.get("text") or "", "aqueous": True})
        if cat["formula"] == "Mg":
            return pred({"products": ["Mg(OH)2"], "reaction_type": "synthesis", "reaction_types": ["synthesis", "acid_base"], "confidence": "medium", "explanation": "Magnesium oxide reacts only slowly with water to form magnesium hydroxide.", "rules": ["synthesis_oxides_water"], "conditions_text": conditions.get("text") or ""})
        return no_reaction({"reaction_type": "synthesis", "confidence": "high", "explanation": f"{other['formula']} is insoluble and does not react with water under ordinary conditions.", "rules": ["synthesis_oxides_water"], "reason_code": "insoluble_oxide_water"})
    if other["nonmetalOxide"]:
        nmo = other["nonmetalOxide"]
        if not nmo.get("waterReaction"):
            return no_reaction({"reaction_type": "synthesis", "confidence": "high", "explanation": f"{nmo['name']} does not react with water under ordinary conditions.", "rules": ["synthesis_oxides_water"], "reason_code": "oxide_no_water_reaction"})
        if nmo.get("mixed"):
            return pred({"products": ["HNO3", "HNO2"], "reaction_type": "synthesis", "reaction_types": ["synthesis", "acid_base", "redox"], "confidence": "high", "explanation": "Nitrogen dioxide disproportionate in water to give nitric acid and nitrous acid.", "rules": ["synthesis_oxides_water"], "conditions_text": conditions.get("text") or ""})
        notes = []
        conf = "high"
        if nmo["acid"] == "H2CO3":
            conf = "medium"
            notes.append("The hydration of CO2 is reversible and carbonic acid decomposes readily; the equilibrium strongly favours CO2(aq).")
        if nmo["acid"] == "H2SO3":
            conf = "medium"
            notes.append("Sulfurous acid is unstable and exists mainly in equilibrium with SO2 and water.")
        return pred({"products": [nmo["acid"]], "reaction_type": "synthesis", "reaction_types": ["synthesis", "acid_base"], "confidence": conf, "explanation": f"The acidic oxide {nmo['name']} reacts with water to form {nmo['acid']}.", "rules": ["synthesis_oxides_water"], "conditions_text": conditions.get("text") or "", "notes": notes})
    return None


@rule("synthesis_oxides_salt")
def rule_synthesis_oxides_salt(ctx):
    reactants, conditions = ctx["reactants"], ctx["conditions"]
    if len(reactants) != 2:
        return None
    mos = [r for r in reactants if r["metalOxide"]]
    nmos = [r for r in reactants if r["nonmetalOxide"]]
    if not mos or not nmos:
        return None
    mo, nmo_info = mos[0], nmos[0]
    info = nmo_info["nonmetalOxide"]
    if not info or not info.get("anion") or info.get("mixed"):
        return None
    cat = mo["metalOxide"]["cation"]
    anion = {"formula": info["anion"]["formula"], "charge": info["anion"]["charge"], "polyatomic": True}
    product = format_ionic(cat, anion)
    high = cat["formula"] in ("Ca", "Na", "K", "Ba") and info["key"] in (K["CO2"], K["SO2"], K["SO3"])
    return pred({
        "products": [product], "reaction_type": "synthesis", "reaction_types": ["synthesis", "acid_base"],
        "confidence": "high" if high else "medium",
        "explanation": f"A basic metal oxide and an acidic non-metal oxide combine to form the salt {product}.",
        "rules": ["synthesis_oxides_salt"], "conditions_text": conditions.get("text") or "",
    })


@rule("synthesis_ammonia_acid")
def rule_synthesis_ammonia_acid(ctx):
    reactants, conditions = ctx["reactants"], ctx["conditions"]
    if len(reactants) != 2:
        return None
    ammonia = next((r for r in reactants if r["isNH3"]), None)
    acid = next((r for r in reactants if r["acid"]), None)
    if not ammonia or not acid:
        return None
    a = acid["acid"]
    nh4 = {"formula": "NH4", "charge": 1, "polyatomic": True, "name": "ammonium"}
    anion = {"formula": a["anion"], "charge": a["anion_charge"], "polyatomic": not is_element_symbol(a["anion"])}
    salt = format_ionic(nh4, anion)
    return pred({
        "products": [salt], "reaction_type": "neutralisation",
        "reaction_types": ["neutralisation", "acid_base", "synthesis"],
        "confidence": "high",
        "explanation": f"Ammonia acts as a base and accepts a proton from {a['name']} to form the ammonium salt {salt}.",
        "rules": ["synthesis_ammonia_acid"], "conditions_text": conditions.get("text") or "",
    })


@rule("synthesis_hydrate")
def rule_synthesis_hydrate(ctx):
    reactants, conditions = ctx["reactants"], ctx["conditions"]
    if len(reactants) != 2:
        return None
    water = next((r for r in reactants if r["isWater"]), None)
    salt = next((r for r in reactants if not r["isWater"] and r["ionic"]), None)
    if not water or not salt:
        return None
    h = next((x for x in REACTION_DATA.get("hydrates", []) if formula_key(x["anhydrous"]) == salt["key"]), None)
    if not h:
        return None
    return pred({
        "products": [h["hydrate"]], "reaction_type": "hydration",
        "reaction_types": ["hydration", "synthesis"], "confidence": "high",
        "explanation": f"The anhydrous salt hydrates in water to form {h['hydrate']}.",
        "rules": ["synthesis_hydrate"], "conditions_text": conditions.get("text") or "",
    })


@rule("synthesis_limestone")
def rule_synthesis_limestone(ctx):
    reactants, conditions = ctx["reactants"], ctx["conditions"]
    if len(reactants) != 3:
        return None
    water = next((r for r in reactants if r["isWater"]), None)
    co2 = next((r for r in reactants if r["key"] == K["CO2"]), None)
    carb = next((r for r in reactants if r["ionic"] and r["ionic"]["anion"] and r["ionic"]["anion"]["formula"] == "CO3"), None)
    if not water or not co2 or not carb:
        return None
    cat = carb["ionic"]["cation"]
    bicarb = format_ionic(cat, {"formula": "HCO3", "charge": -1, "polyatomic": True})
    return pred({
        "products": [bicarb], "reaction_type": "synthesis",
        "reaction_types": ["synthesis", "acid_base"], "confidence": "high",
        "explanation": "Carbon dioxide and water convert the carbonate into the soluble hydrogen carbonate (bicarbonate).",
        "rules": ["synthesis_limestone"], "conditions_text": conditions.get("text") or "",
        "aqueous": True, "product_states": {bicarb: "aq"},
    })


@rule("synthesis_carbide_nitride_hydride")
def rule_synthesis_carbide_nitride_hydride(ctx):
    reactants, conditions = ctx["reactants"], ctx["conditions"]
    if len(reactants) != 2:
        return None
    water = next((r for r in reactants if r["isWater"]), None)
    other = next((r for r in reactants if not r["isWater"]), None)
    if not water or not other:
        return None
    table = {
        formula_key("CaC2"): ["Ca(OH)2", "C2H2"],
        formula_key("Al4C3"): ["Al(OH)3", "CH4"],
        formula_key("Mg3N2"): ["Mg(OH)2", "NH3"],
        formula_key("AlN"): ["Al(OH)3", "NH3"],
        formula_key("Li3N"): ["LiOH", "NH3"],
        formula_key("NaH"): ["NaOH", "H2"],
        formula_key("CaH2"): ["Ca(OH)2", "H2"],
        formula_key("LiH"): ["LiOH", "H2"],
    }
    if other["key"] not in table:
        return None
    products = table[other["key"]]
    product_sol = solubility(products[0])
    product_states = {}
    if product_sol["category"] == "soluble":
        product_states[products[0]] = "aq"
    elif product_sol["precipitates"]:
        product_states[products[0]] = "s"
    return pred({
        "products": products, "reaction_type": "hydrolysis",
        "reaction_types": ["hydrolysis", "decomposition"], "confidence": "high",
        "explanation": f"Water hydrolyses {other['formula']}, releasing {products[1]}.",
        "rules": ["synthesis_carbide_nitride_hydride"], "conditions_text": conditions.get("text") or "",
        "product_states": product_states,
    })


# ===========================================================================
# Single replacement rules
# ===========================================================================
@rule("single_replacement_metal_water")
def rule_single_replacement_metal_water(ctx):
    reactants, conditions = ctx["reactants"], ctx["conditions"]
    if len(reactants) != 2:
        return None
    water = next((r for r in reactants if r["isWater"]), None)
    metal = next((r for r in reactants if r["isMetalAtom"]), None)
    if not water or not metal:
        return None
    sym = metal["elementSymbol"]
    if sym in ("Li", "Na", "K", "Rb", "Cs", "Ca", "Sr", "Ba"):
        hyd = hydroxide_of(sym, preferred_charge(sym))
        return pred({
            "products": [hyd, "H2"], "reaction_type": "single_replacement",
            "reaction_types": ["single_replacement", "redox"], "confidence": "high",
            "explanation": f"{element_name(sym)} is high in the activity series and displaces hydrogen from cold water, forming {hyd} and hydrogen gas.",
            "rules": ["single_replacement_metal_water"], "conditions_text": conditions.get("text") or "",
            "product_states": {"H2": "g"}, "aqueous": True,
        })
    if sym == "Mg":
        if conditions.get("steam") or conditions.get("heat") or conditions.get("hot"):
            return pred({"products": ["MgO", "H2"], "reaction_type": "single_replacement", "reaction_types": ["single_replacement", "redox"], "confidence": "high", "explanation": "Magnesium reacts with steam at high temperature to form magnesium oxide and hydrogen.", "rules": ["single_replacement_metal_water"], "conditions_text": conditions.get("text") or "steam, heat", "product_states": {"H2": "g"}})
        return pred({"products": ["Mg(OH)2", "H2"], "reaction_type": "single_replacement", "reaction_types": ["single_replacement", "redox"], "confidence": "medium", "explanation": "Magnesium reacts slowly with hot water to form magnesium hydroxide and hydrogen; with steam the product is MgO.", "rules": ["single_replacement_metal_water"], "conditions_text": conditions.get("text") or "hot water", "product_states": {"H2": "g"}})
    if conditions.get("steam") or conditions.get("hot") or conditions.get("heat"):
        if sym == "Fe":
            return pred({"products": ["Fe3O4", "H2"], "reaction_type": "single_replacement", "reaction_types": ["single_replacement", "redox"], "confidence": "high", "explanation": "Red-hot iron reacts with steam to give iron(II,III) oxide and hydrogen.", "rules": ["single_replacement_metal_water"], "conditions_text": conditions.get("text") or "steam, heat", "product_states": {"H2": "g"}})
        if sym == "Zn":
            return pred({"products": ["ZnO", "H2"], "reaction_type": "single_replacement", "reaction_types": ["single_replacement", "redox"], "confidence": "high", "explanation": "Zinc reacts with steam at high temperature to form zinc oxide and hydrogen.", "rules": ["single_replacement_metal_water"], "conditions_text": conditions.get("text") or "steam, heat", "product_states": {"H2": "g"}})
        if sym == "Al":
            return pred({"products": ["Al2O3", "H2"], "reaction_type": "single_replacement", "reaction_types": ["single_replacement", "redox"], "confidence": "medium", "explanation": "Aluminium can react with steam at high temperature to give aluminium oxide and hydrogen.", "rules": ["single_replacement_metal_water"], "conditions_text": conditions.get("text") or "steam, heat", "product_states": {"H2": "g"}})
    rank = activity_rank(sym)
    if rank >= 0 and rank > activity_rank("H"):
        return no_reaction({
            "reaction_type": "single_replacement", "confidence": "high",
            "explanation": f"{element_name(sym)} lies below hydrogen in the activity series and does not react with water (or steam under ordinary conditions).",
            "rules": ["single_replacement_metal_water"], "reason_code": "metal_below_hydrogen",
        })
    return None


@rule("redox_metal_nitric_acid")
def rule_redox_metal_nitric_acid(ctx):
    reactants, conditions = ctx["reactants"], ctx["conditions"]
    if len(reactants) != 2:
        return None
    metal = next((r for r in reactants if r["isMetalAtom"]), None)
    acid = next((r for r in reactants if r["acid"] and r["acid"]["formula"] == "HNO3"), None)
    if not metal or not acid:
        return None
    sym = metal["elementSymbol"]
    rank = activity_rank(sym)
    if rank < 0:
        return None
    q = preferred_charge(sym)
    cat = cation_from_element(sym, q)
    if not cat:
        return None
    nitrate = format_ionic(cat, {"formula": "NO3", "charge": -1, "polyatomic": True})

    def make(reduced, conf, explain, cond):
        return pred({
            "products": [nitrate, reduced, "H2O"], "reaction_type": "redox",
            "reaction_types": ["redox", "single_replacement", "oxidation_reduction"],
            "confidence": conf, "explanation": explain, "rules": ["redox_metal_nitric_acid"],
            "conditions_text": cond, "aqueous": True,
        })

    if conditions.get("concentrated"):
        if sym in ("Fe", "Al") and conditions.get("cold"):
            return no_reaction({"reaction_type": "redox", "confidence": "medium", "explanation": f"{element_name(sym)} is passivated by cold concentrated nitric acid and does not react appreciably.", "rules": ["redox_metal_nitric_acid"], "reason_code": "passivation"})
        return make("NO2", "high", f"With concentrated nitric acid, {element_name(sym)} is oxidised to {nitrate} and nitric acid is reduced to nitrogen dioxide.", conditions.get("text") or "concentrated")
    if conditions.get("dilute"):
        return make("NO", "high", f"With dilute nitric acid, {element_name(sym)} is oxidised to {nitrate} and nitric acid is reduced to nitrogen monoxide.", conditions.get("text") or "dilute")
    return pred({
        "products": [nitrate, "NO", "H2O"], "reaction_type": "redox",
        "reaction_types": ["redox", "single_replacement", "oxidation_reduction"],
        "confidence": "medium",
        "explanation": f"Nitric acid is reduced to NO with dilute acid (and to NO2 with concentrated acid); assuming dilute nitric acid gives {nitrate} and nitrogen monoxide.",
        "rules": ["redox_metal_nitric_acid"], "conditions_text": conditions.get("text") or "dilute (assumed)",
        "alternatives": [{
            "products": [nitrate, "NO2", "H2O"],
            "conditions_text": "concentrated",
            "explanation": f"With concentrated nitric acid the reduction product is nitrogen dioxide and the same salt {nitrate} is formed.",
        }],
        "aqueous": True,
    })


@rule("redox_metal_conc_sulfuric")
def rule_redox_metal_conc_sulfuric(ctx):
    reactants, conditions = ctx["reactants"], ctx["conditions"]
    if len(reactants) != 2:
        return None
    metal = next((r for r in reactants if r["isMetalAtom"]), None)
    acid = next((r for r in reactants if r["acid"] and r["acid"]["formula"] == "H2SO4"), None)
    if not metal or not acid:
        return None
    if not conditions.get("concentrated") and not conditions.get("hot"):
        return None
    sym = metal["elementSymbol"]
    if sym in ("Au", "Pt"):
        return no_reaction({"reaction_type": "redox", "confidence": "high", "explanation": f"{element_name(sym)} does not react with concentrated sulfuric acid.", "rules": ["redox_metal_conc_sulfuric"], "reason_code": "noble_metal"})
    q = preferred_charge(sym)
    cat = cation_from_element(sym, q)
    if not cat:
        return None
    sulfate = format_ionic(cat, {"formula": "SO4", "charge": -2, "polyatomic": True})
    return pred({
        "products": [sulfate, "SO2", "H2O"], "reaction_type": "redox",
        "reaction_types": ["redox", "single_replacement", "oxidation_reduction"], "confidence": "high",
        "explanation": f"Hot concentrated sulfuric acid oxidises {element_name(sym)} to {sulfate} and is itself reduced to sulfur dioxide.",
        "rules": ["redox_metal_conc_sulfuric"], "conditions_text": conditions.get("text") or "concentrated, heat",
        "product_states": {"SO2": "g"},
    })


@rule("single_replacement_metal_acid")
def rule_single_replacement_metal_acid(ctx):
    reactants, conditions = ctx["reactants"], ctx["conditions"]
    if len(reactants) != 2:
        return None
    metal = next((r for r in reactants if r["isMetalAtom"]), None)
    acid = next((r for r in reactants if r["acid"]), None)
    if not metal or not acid:
        return None
    a = acid["acid"]
    if a["formula"] == "HNO3":
        return None
    if a["formula"] == "H2SO4" and (conditions.get("concentrated") or conditions.get("hot")):
        return None
    sym = metal["elementSymbol"]
    rank = activity_rank(sym)
    if rank < 0:
        return None
    q = preferred_charge(sym)
    cat = cation_from_element(sym, q)
    if not cat:
        return None
    salt = format_ionic(cat, {"formula": a["anion"], "charge": a["anion_charge"], "polyatomic": not is_element_symbol(a["anion"])})
    if rank < activity_rank("H"):
        if a.get("strong"):
            return pred({
                "products": [salt, "H2"], "reaction_type": "single_replacement",
                "reaction_types": ["single_replacement", "redox"], "confidence": "high",
                "explanation": f"{element_name(sym)} is above hydrogen in the activity series, so it displaces hydrogen from {a['name']}, giving {salt} and H2.",
                "rules": ["single_replacement_metal_acid"], "conditions_text": conditions.get("text") or "",
                "product_states": {"H2": "g"}, "aqueous": True,
            })
        return pred({
            "products": [salt, "H2"], "reaction_type": "single_replacement",
            "reaction_types": ["single_replacement", "redox"], "confidence": "medium",
            "explanation": f"{element_name(sym)} is above hydrogen in the activity series and reacts with {a['name']} (a weak acid) to give {salt} and H2; the reaction is slower than with a strong acid.",
            "rules": ["single_replacement_metal_acid"], "conditions_text": conditions.get("text") or "",
            "product_states": {"H2": "g"}, "aqueous": True,
        })
    return no_reaction({
        "reaction_type": "single_replacement", "confidence": "high",
        "explanation": f"{element_name(sym)} lies below hydrogen in the activity series and cannot displace H+ from {a['name']}; no reaction occurs.",
        "rules": ["single_replacement_metal_acid"], "reason_code": "metal_below_hydrogen",
    })


@rule("single_replacement_metal_salt")
def rule_single_replacement_metal_salt(ctx):
    reactants, conditions = ctx["reactants"], ctx["conditions"]
    if len(reactants) != 2:
        return None
    metal = next((r for r in reactants if r["isMetalAtom"]), None)
    salt = next((r for r in reactants if r["ionic"] and not r["acid"] and not r["base"] and not r["metalOxide"]
                 and r["ionic"]["cation"] and not r["ionic"]["cation"]["polyatomic"]
                 and r["ionic"]["cation"].get("element") != "H"), None)
    if not metal or not salt:
        return None
    m1 = metal["elementSymbol"]
    cat2 = salt["ionic"]["cation"]
    m2 = cat2["formula"]
    if m2 not in METAL_SET:
        return None
    if m1 == m2:
        return no_reaction({"reaction_type": "single_replacement", "confidence": "high", "explanation": f"Both the metal and the salt contain {element_name(m1)}; no displacement occurs.", "rules": ["single_replacement_metal_salt"], "reason_code": "same_metal"})
    if salt["sol"]["category"] in ("insoluble", "slightly_soluble"):
        return no_reaction({"reaction_type": "single_replacement", "confidence": "medium", "explanation": f"{salt['formula']} is insoluble in water, so no aqueous displacement reaction occurs with {element_name(m1)}.", "rules": ["single_replacement_metal_salt"], "reason_code": "insoluble_salt"})
    r1 = activity_rank(m1)
    r2 = activity_rank(m2)
    if r1 < 0 or r2 < 0:
        return None
    q1 = preferred_charge(m1)
    cat1 = cation_from_element(m1, q1)
    if not cat1:
        return None
    an = salt["ionic"]["anion"]
    if r1 < r2:
        new_salt = format_ionic(cat1, an)
        very_active = m1 in ("Li", "Na", "K", "Rb", "Cs", "Ca", "Sr", "Ba")
        notes = [f"{element_name(m1)} also reacts vigorously with the water solvent; the displacement shown is the idealised single-replacement reaction."] if very_active else []
        return pred({
            "products": [new_salt, m2], "reaction_type": "single_replacement",
            "reaction_types": ["single_replacement", "redox"],
            "confidence": "medium" if very_active else "high",
            "explanation": f"{element_name(m1)} is above {element_name(m2)} in the activity series, so {element_name(m1)} displaces {element_name(m2)} from {salt['formula']}, forming {new_salt} and {element_name(m2)}.",
            "rules": ["single_replacement_metal_salt"], "conditions_text": conditions.get("text") or "",
            "product_states": {m2: "s"}, "aqueous": True, "notes": notes,
        })
    return no_reaction({
        "reaction_type": "single_replacement", "confidence": "high",
        "explanation": f"{element_name(m1)} is below {element_name(m2)} in the activity series and cannot displace {element_name(m2)} from {salt['formula']}; no reaction occurs.",
        "rules": ["single_replacement_metal_salt"], "reason_code": "metal_less_reactive",
    })


@rule("single_replacement_halogen_salt")
def rule_single_replacement_halogen_salt(ctx):
    reactants, conditions = ctx["reactants"], ctx["conditions"]
    if len(reactants) != 2:
        return None
    halogen = next((r for r in reactants if r["isHalogen2"]), None)
    salt = next((r for r in reactants if r["ionic"] and not r["acid"] and not r["base"]
                 and r["ionic"]["anion"] and r["ionic"]["anion"]["formula"] in ("Cl", "Br", "I")
                 and r["ionic"]["anion"]["charge"] == -1), None)
    if not halogen or not salt:
        return None
    x2 = _formula_from_elements(halogen["elements"])
    y = salt["ionic"]["anion"]["formula"]
    y2 = f"{y}2"
    rx = halogen_rank(x2)
    ry = halogen_rank(y2)
    if rx < 0 or ry < 0:
        return None
    x_sym = halogen_symbol(x2)
    cat = salt["ionic"]["cation"]
    if rx < ry:
        new_salt = format_ionic(cat, {"formula": x_sym, "charge": -1, "polyatomic": False})
        return pred({
            "products": [new_salt, y2], "reaction_type": "single_replacement",
            "reaction_types": ["single_replacement", "redox"], "confidence": "high",
            "explanation": f"{x2} is above {y2} in the halogen activity series and displaces {y} from {salt['formula']}, forming {new_salt} and {y2}.",
            "rules": ["single_replacement_halogen_salt"], "conditions_text": conditions.get("text") or "",
            "aqueous": True,
        })
    return no_reaction({
        "reaction_type": "single_replacement", "confidence": "high",
        "explanation": f"{x2} is below {y2} in the halogen activity series and cannot displace {y} from {salt['formula']}; no reaction occurs.",
        "rules": ["single_replacement_halogen_salt"], "reason_code": "halogen_less_reactive",
    })


@rule("single_replacement_thermite")
def rule_single_replacement_thermite(ctx):
    reactants, conditions = ctx["reactants"], ctx["conditions"]
    if len(reactants) != 2:
        return None
    metal = next((r for r in reactants if r["isMetalAtom"]), None)
    oxide = next((r for r in reactants if r["metalOxide"]), None)
    if not metal or not oxide:
        return None
    m1 = metal["elementSymbol"]
    m2 = oxide["metalOxide"]["cation"]["formula"]
    if m1 == m2:
        return None
    r1 = activity_rank(m1)
    r2 = activity_rank(m2)
    if r1 < 0 or r2 < 0:
        return None
    if r1 < r2:
        ox1 = oxide_of(m1, preferred_charge(m1))
        if not ox1:
            return None
        high_conf = m1 in ("Al", "Mg")
        return pred({
            "products": [ox1, m2], "reaction_type": "single_replacement",
            "reaction_types": ["single_replacement", "redox"],
            "confidence": "high" if high_conf else "medium",
            "explanation": f"{element_name(m1)} is above {element_name(m2)} in the activity series and reduces {oxide['formula']} to {element_name(m2)}, forming {ox1} (thermite-type reaction).",
            "rules": ["single_replacement_thermite"], "conditions_text": conditions.get("text") or "ignition",
            "product_states": {m2: "s"}, "notes": ["Highly exothermic; the mixture must be ignited."],
        })
    return no_reaction({
        "reaction_type": "single_replacement", "confidence": "high",
        "explanation": f"{element_name(m1)} is below {element_name(m2)} in the activity series and cannot reduce {oxide['formula']}.",
        "rules": ["single_replacement_thermite"], "reason_code": "metal_less_reactive",
    })


def _register_reduction_oxide_rule(rule_id, reducer_test, products_fn, explanation_fn, confidence):
    @rule(rule_id)
    def _impl(ctx):
        reactants, conditions = ctx["reactants"], ctx["conditions"]
        if len(reactants) != 2:
            return None
        reducer = next((r for r in reactants if reducer_test(r)), None)
        oxide = next((r for r in reactants if r["metalOxide"]), None)
        if not reducer or not oxide:
            return None
        cat = oxide["metalOxide"]["cation"]
        if cat["formula"] in ("Li", "Na", "K", "Rb", "Cs", "Ca", "Sr", "Ba", "Mg", "Al"):
            return no_reaction({
                "reaction_type": "redox", "confidence": "high",
                "explanation": f"{oxide['formula']} is too stable to be reduced by this reagent (the metal is too high in the activity series).",
                "rules": [rule_id], "reason_code": "oxide_too_stable",
            })
        return pred({
            "products": products_fn(oxide, cat),
            "reaction_type": "redox", "reaction_types": ["redox", "reduction"],
            "confidence": confidence,
            "explanation": explanation_fn(oxide, cat),
            "rules": [rule_id], "conditions_text": conditions.get("text") or "heat",
            "product_states": {cat["formula"]: "s"},
        })


_register_reduction_oxide_rule(
    "reduction_metal_oxide_h2",
    lambda r: r["isH2"],
    lambda oxide, cat: [cat["formula"], "H2O"],
    lambda oxide, cat: f"Hydrogen reduces {oxide['formula']} on heating to {element_name(cat['formula'])} and water.",
    "high",
)
_register_reduction_oxide_rule(
    "reduction_metal_oxide_c",
    lambda r: r["key"] == K["C"],
    lambda oxide, cat: [cat["formula"], "CO2"],
    lambda oxide, cat: f"Carbon reduces {oxide['formula']} at high temperature (smelting) to {element_name(cat['formula'])} and carbon dioxide.",
    "high",
)
_register_reduction_oxide_rule(
    "reduction_metal_oxide_co",
    lambda r: r["key"] == K["CO"],
    lambda oxide, cat: [cat["formula"], "CO2"],
    lambda oxide, cat: f"Carbon monoxide reduces {oxide['formula']} on heating (blast furnace) to {element_name(cat['formula'])} and carbon dioxide.",
    "high",
)


# ===========================================================================
# Extended redox and coordination rules
# ===========================================================================
STRONG_BASE_CATIONS = ["Li", "Na", "K", "Rb", "Cs"]
ACID_ANIONS = {
    "H2SO4": {"formula": "SO4", "charge": -2, "polyatomic": True},
    "HNO3": {"formula": "NO3", "charge": -1, "polyatomic": True},
    "HCl": {"formula": "Cl", "charge": -1, "polyatomic": False},
    "HBr": {"formula": "Br", "charge": -1, "polyatomic": False},
    "HI": {"formula": "I", "charge": -1, "polyatomic": False},
}
HALATE_ANIONS = {
    "ClO3": {"halogen": "Cl", "name": "chlorate"},
    "BrO3": {"halogen": "Br", "name": "bromate"},
    "IO3": {"halogen": "I", "name": "iodate"},
}
HALIDE_NAMES = {"Cl": "chloride", "Br": "bromide", "I": "iodide"}
HALOGEN_ELEMENT_NAMES = {"Cl": "chlorine", "Br": "bromine", "I": "iodine"}
HALOGEN_STATES = {"Cl2": "g", "Br2": "l", "I2": "s"}


def _is_ion_of(info: Dict[str, Any], formula: str, charge: int) -> bool:
    if not info or info.get("charge") != charge:
        return False
    p = parse_formula(formula)
    return info.get("key") == hill_key(p["elements"], charge)


def _ion_text(formula: str, charge: int) -> str:
    return formula + charge_suffix(charge)


def _exact_elements(info: Dict[str, Any], counts: Dict[str, int]) -> bool:
    return bool(info) and info.get("elements") == counts


def _neutral_key(info: Dict[str, Any], formula: str) -> bool:
    return bool(info) and info.get("charge") == 0 and info.get("key") == formula_key(formula)


def _salt_with_ion(info: Dict[str, Any], formula: str, charge: int) -> Optional[Dict[str, Any]]:
    if not info or not info.get("ionic"):
        return None
    ionic = info["ionic"]
    if charge > 0:
        if ionic["cation"]["formula"] == formula and ionic["cation"]["charge"] == charge:
            return {"ion": ionic["cation"], "counter": ionic["anion"]}
    elif ionic["anion"]["formula"] == formula and ionic["anion"]["charge"] == charge:
        return {"ion": ionic["anion"], "counter": ionic["cation"]}
    return None


def _halate_of(info: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    for f, entry in HALATE_ANIONS.items():
        if _is_ion_of(info, f, -1):
            return {"formula": f, "halogen": entry["halogen"], "name": entry["name"], "isSalt": False, "cation": None}
    if info and info.get("ionic") and info["ionic"]["anion"]["charge"] == -1 and info["ionic"]["anion"]["formula"] in HALATE_ANIONS:
        f = info["ionic"]["anion"]["formula"]
        return {"formula": f, "halogen": HALATE_ANIONS[f]["halogen"], "name": HALATE_ANIONS[f]["name"], "isSalt": True, "cation": info["ionic"]["cation"]}
    return None


def _halide_of(info: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    for f in ("Cl", "Br", "I"):
        if _is_ion_of(info, f, -1):
            return {"formula": f, "isBare": True, "cation": None, "isAcid": False}
    if info and info.get("ionic") and info["ionic"]["anion"]["charge"] == -1 and info["ionic"]["anion"]["formula"] in ("Cl", "Br", "I"):
        f = info["ionic"]["anion"]["formula"]
        acid = info.get("acid")
        return {"formula": f, "isBare": False, "cation": info["ionic"]["cation"], "isAcid": bool(acid and acid.get("formula") == f"H{f}")}
    return None


def _acid_of(info: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    if not info:
        return None
    if info.get("isHydrogenIon"):
        return {"formula": "H^+", "isProton": True, "anion": None, "isHalideAcid": False, "halogen": None}
    acid = info.get("acid")
    if acid and acid.get("formula") in ACID_ANIONS:
        a = ACID_ANIONS[acid["formula"]]
        halide_acid = acid["formula"] in ("HCl", "HBr", "HI")
        return {
            "formula": acid["formula"], "isProton": False,
            "anion": {"formula": a["formula"], "charge": a["charge"], "polyatomic": a["polyatomic"]},
            "isHalideAcid": halide_acid,
            "halogen": acid["formula"][1:] if halide_acid else None,
        }
    return None


def _halate_halide_ionic(X: str, Y: str, conditions: Dict[str, Any]) -> Dict[str, Any]:
    x_name = HALATE_ANIONS[f"{X}O3"]["name"]
    ox_half = {"react": [[f"{X}O3^-", 2], ["H^+", 12]], "prod": [[f"{X}2", 1], ["H2O", 6]], "e": 10}
    red_half = {"react": [[f"{Y}^-", 2]], "prod": [[f"{Y}2", 1]], "e": 2}
    terms = combine_halves(ox_half, red_half)
    products = [t["formula"] for t in terms["products"]]
    product_states: Dict[str, str] = {}
    for p in products:
        if p in HALOGEN_STATES:
            product_states[p] = HALOGEN_STATES[p]
        if p == "H2O":
            product_states[p] = "l"
    same = X == Y
    if same:
        explanation = f"In acidic solution {x_name} and {HALIDE_NAMES[Y]} comproportionate: the halate is reduced and the halide oxidised, both forming {X}2, while H+ and H2O balance oxygen and hydrogen."
    else:
        explanation = f"In acidic solution {x_name} oxidises {HALIDE_NAMES[Y]} to {Y}2 while being reduced to {X}2; the half-reactions are combined by equalising electrons, with H+ and H2O balancing oxygen and hydrogen."
    return pred({
        "products": products,
        "terms": {"reactants": terms["reactants"], "products": terms["products"]},
        "reaction_type": "redox",
        "reaction_types": ["redox", "oxidation_reduction", "comproportionation"] if same else ["redox", "oxidation_reduction"],
        "confidence": "high",
        "explanation": explanation,
        "rules": ["redox_halate_halide"],
        "conditions_text": conditions.get("text") or "acidic",
        "product_states": product_states,
        "already_ionic": True,
        "half_reactions": [f"2{X}O3^- + 12H^+ + 10e^- → {X}2 + 6H2O", f"2{Y}^- → {Y}2 + 2e^-"],
    })


@rule("redox_halate_halide")
def rule_redox_halate_halide(ctx):
    reactants, conditions = ctx["reactants"], ctx["conditions"]
    if len(reactants) < 2 or len(reactants) > 3:
        return None
    halates = [r for r in reactants if _halate_of(r)]
    if len(halates) != 1:
        return None
    halate = halates[0]
    h_info = _halate_of(halate)
    others = [r for r in reactants if r is not halate]
    halides = [r for r in others if _halide_of(r)]
    acids = [r for r in others if _acid_of(r)]
    has_oh = any(r["isHydroxideIon"] or r["base"] for r in reactants)
    if conditions.get("basic") or has_oh:
        if halides:
            first_halide = _halide_of(halides[0])
            return cannot({
                "reason_code": "halate_basic_unsupported",
                "reason": f"{h_info['name']} is stable in basic solution; acidify the mixture so that it can oxidise {HALIDE_NAMES[first_halide['formula']] if first_halide else 'I'}, otherwise products cannot be predicted reliably.",
                "reaction_type": "redox", "rules": ["redox_halate_halide"],
            })
        return None
    if any((not _halide_of(r)) and (not _acid_of(r)) for r in others):
        return None
    if not h_info["isSalt"]:
        h_plus = next((r for r in others if r["isHydrogenIon"]), None)
        halide_ion = next((r for r in others if _halide_of(r) and _halide_of(r)["isBare"]), None)
        if len(others) == 2 and h_plus and halide_ion:
            y = _halide_of(halide_ion)["formula"]
            return _halate_halide_ionic(h_info["halogen"], y, conditions)
        if len(others) == 1 and halide_ion:
            return cannot({
                "reason_code": "halate_needs_acidic_medium",
                "reason": f"{h_info['name']} oxidises {HALIDE_NAMES[_halide_of(halide_ion)['formula']]} only in acidic solution; add an acid such as H2SO4 or HCl, otherwise products cannot be predicted reliably.",
                "reaction_type": "redox", "rules": ["redox_halate_halide"],
            })
        return None
    # Halate salt
    non_acid = [r for r in others if not _acid_of(r)]
    acid_entries = [a for a in (_acid_of(r) for r in others) if a]
    if not others:
        return None
    if len(others) == 1 and len(non_acid) == 0:
        if len(acid_entries) != 1:
            return None
        ac = acid_entries[0]
        if not ac["isHalideAcid"] or ac["halogen"] != h_info["halogen"]:
            return None
        X = h_info["halogen"]
        salt = format_ionic(h_info["cation"], {"formula": X, "charge": -1, "polyatomic": False})
        products = [salt, f"{X}2", "H2O"]
        return pred({
            "products": products,
            "reaction_type": "redox", "reaction_types": ["redox", "oxidation_reduction", "comproportionation"],
            "confidence": "high",
            "explanation": f"Concentrated {ac['formula']} comproportionates with {h_info['name']}: {h_info['name']} is reduced and the halide oxidised, both forming {HALOGEN_ELEMENT_NAMES[X]} ({X}2), while H+ and H2O balance oxygen and hydrogen.",
            "rules": ["redox_halate_halide"], "conditions_text": conditions.get("text") or "acidic",
            "product_states": {f"{X}2": HALOGEN_STATES[f"{X}2"], "H2O": "l"},
            "aqueous": True, "no_net_ionic": True,
        })
    if len(others) == 2 and len(non_acid) == 1 and len(acid_entries) == 1:
        halide_src = non_acid[0]
        hd = _halide_of(halide_src)
        if not hd or hd["isBare"] or hd["isAcid"]:
            return None
        ac = acid_entries[0]
        if ac["isProton"]:
            return None
        X = h_info["halogen"]
        Y = hd["formula"]
        products: List[str] = []
        if X == Y:
            products.append(f"{X}2")
        else:
            products.append(f"{X}2")
            products.append(f"{Y}2")
        cations = [c for c in (h_info["cation"], hd["cation"]) if c]
        seen = set()
        for cat in cations:
            salt = format_ionic(cat, ac["anion"])
            if salt in seen:
                continue
            seen.add(salt)
            products.append(salt)
        products.append("H2O")
        product_states: Dict[str, str] = {}
        for p in products:
            if p in HALOGEN_STATES:
                product_states[p] = HALOGEN_STATES[p]
            if p == "H2O":
                product_states[p] = "l"
        same = X == Y
        if same:
            explanation = f"In acidic solution {h_info['name']} and {HALIDE_NAMES[Y]} comproportionate in the presence of {ac['formula']} to {X}2; the spectator cations form their salts with the acid anion and water is formed."
        else:
            explanation = f"In acidic solution {h_info['name']} oxidises {HALIDE_NAMES[Y]} to {Y}2 while being reduced to {X}2, in the presence of {ac['formula']}."
        return pred({
            "products": products,
            "reaction_type": "redox",
            "reaction_types": ["redox", "oxidation_reduction", "comproportionation"] if same else ["redox", "oxidation_reduction"],
            "confidence": "high",
            "explanation": explanation,
            "rules": ["redox_halate_halide"], "conditions_text": conditions.get("text") or "acidic",
            "product_states": product_states, "aqueous": True, "no_net_ionic": True,
        })
    if len(others) == 1 and len(non_acid) == 1 and len(acid_entries) == 0:
        hd = _halide_of(non_acid[0])
        if not hd or hd["isBare"] or hd["isAcid"]:
            return None
        return cannot({
            "reason_code": "halate_needs_acidic_medium",
            "reason": f"{h_info['name']} oxidises {HALIDE_NAMES[hd['formula']]} only in acidic solution; add an acid such as H2SO4 or HCl, otherwise products cannot be predicted reliably.",
            "reaction_type": "redox", "rules": ["redox_halate_halide"],
        })
    return None


# Hypochlorite (ClO-) as an oxidiser
def _hypochlorite_of(info: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    if _is_ion_of(info, "ClO", -1):
        return {"isBare": True, "cation": None}
    if info and info.get("ionic") and info["ionic"]["anion"]["formula"] == "ClO" and info["ionic"]["anion"]["charge"] == -1:
        if info["ionic"]["cation"]["formula"] in STRONG_BASE_CATIONS:
            return {"isBare": False, "cation": info["ionic"]["cation"]}
    return None


def _alkali_salt_of(info: Dict[str, Any], formula: str, charge: int) -> Optional[Dict[str, Any]]:
    found = _salt_with_ion(info, formula, charge)
    if not found:
        return None
    return found if found["counter"]["formula"] in STRONG_BASE_CATIONS else None


@rule("redox_hypochlorite_iodide")
def rule_redox_hypochlorite_iodide(ctx):
    reactants, conditions = ctx["reactants"], ctx["conditions"]
    if len(reactants) < 2 or len(reactants) > 3:
        return None
    hypo = next((r for r in reactants if _hypochlorite_of(r)), None)
    if not hypo:
        return None
    iod = next((r for r in reactants if r is not hypo and (_is_ion_of(r, "I", -1) or _alkali_salt_of(r, "I", -1) or (r.get("acid") and r["acid"].get("formula") == "HI"))), None)
    if not iod:
        return None
    extras = [r for r in reactants if r is not hypo and r is not iod]
    if len(extras) > 1:
        return None
    extra = extras[0] if extras else None
    h_plus = bool(extra and extra["isHydrogenIon"])
    acid = _acid_of(extra) if extra else None
    water = bool(extra and extra["isWater"])
    if extra and not h_plus and not acid and not water:
        return None
    hs = _hypochlorite_of(hypo)
    is_ion = _is_ion_of(iod, "I", -1)
    iod_salt = _alkali_salt_of(iod, "I", -1)
    iod_acid = bool(iod.get("acid") and iod["acid"].get("formula") == "HI")
    if hs["isBare"]:
        if is_ion:
            if h_plus or conditions.get("acidic"):
                spec = {
                    "products": ["Cl^-", "I2", "H2O"],
                    "reaction_type": "redox", "reaction_types": ["redox", "oxidation_reduction"],
                    "confidence": "high",
                    "explanation": "In acidic solution hypochlorite oxidises iodide to iodine while being reduced to chloride.",
                    "rules": ["redox_hypochlorite_iodide"], "conditions_text": conditions.get("text") or "acidic",
                    "product_states": {"I2": "s", "H2O": "l"}, "already_ionic": True,
                }
                if not h_plus:
                    spec["reactants_override"] = ["ClO^-", "I^-", "H^+"]
                return pred(spec)
            if extra and not water and not conditions.get("acidic"):
                return None
            return pred({
                "products": ["Cl^-", "I2", "OH^-"],
                "reactants_override": ["ClO^-", "I^-", "H2O"],
                "reaction_type": "redox", "reaction_types": ["redox", "oxidation_reduction"],
                "confidence": "high",
                "explanation": "Hypochlorite oxidises iodide to iodine in water; in neutral or basic solution the reaction produces hydroxide ions.",
                "rules": ["redox_hypochlorite_iodide"], "conditions_text": conditions.get("text") or "",
                "product_states": {"I2": "s"}, "already_ionic": True,
            })
        return None
    # Hypochlorite salt
    if not iod_salt and not iod_acid:
        return None
    cat0 = hs["cation"]
    if acid and not acid["isProton"]:
        if iod_acid:
            salt = format_ionic(cat0, {"formula": "Cl", "charge": -1, "polyatomic": False})
            return pred({
                "products": [salt, "I2", "H2O"],
                "reaction_type": "redox", "reaction_types": ["redox", "oxidation_reduction"],
                "confidence": "high",
                "explanation": f"Hypochlorite oxidises iodide (from {acid['formula']}) to iodine in acidic solution while being reduced to chloride.",
                "rules": ["redox_hypochlorite_iodide"], "conditions_text": conditions.get("text") or "acidic",
                "product_states": {salt: "aq", "I2": "s", "H2O": "l"}, "aqueous": True, "no_net_ionic": True,
            })
        if not iod_salt:
            return None
        cat1 = iod_salt["counter"]
        p0 = format_ionic(cat0, {"formula": "Cl", "charge": -1, "polyatomic": False})
        p1 = format_ionic(cat1, acid["anion"])
        products = ["I2"]
        if p0 == p1:
            products.append(p0)
        else:
            products.append(p0)
            products.append(p1)
        products.append("H2O")
        product_states = {"I2": "s", "H2O": "l"}
        for p in (p0, p1):
            product_states[p] = "aq"
        return pred({
            "products": products,
            "reaction_type": "redox", "reaction_types": ["redox", "oxidation_reduction"],
            "confidence": "high",
            "explanation": f"In acidic solution hypochlorite oxidises {HALIDE_NAMES['I']} to iodine while being reduced to chloride; {acid['formula']} supplies the acid.",
            "rules": ["redox_hypochlorite_iodide"], "conditions_text": conditions.get("text") or "acidic",
            "product_states": product_states, "aqueous": True, "no_net_ionic": True,
        })
    if conditions.get("acidic"):
        return None
    if iod_acid:
        salt = format_ionic(cat0, {"formula": "Cl", "charge": -1, "polyatomic": False})
        return pred({
            "products": [salt, "I2", "H2O"],
            "reaction_type": "redox", "reaction_types": ["redox", "oxidation_reduction"],
            "confidence": "high",
            "explanation": "Hypochlorite oxidises iodide (from HI) to iodine in acidic solution while being reduced to chloride.",
            "rules": ["redox_hypochlorite_iodide"], "conditions_text": conditions.get("text") or "acidic",
            "product_states": {salt: "aq", "I2": "s", "H2O": "l"}, "aqueous": True, "no_net_ionic": True,
        })
    if not iod_salt:
        return None
    cat1 = iod_salt["counter"]
    p0 = format_ionic(cat0, {"formula": "Cl", "charge": -1, "polyatomic": False})
    p1 = format_ionic(cat1, {"formula": "OH", "charge": -1, "polyatomic": True})
    products = ["I2"]
    if p0 == p1:
        products.append(p0)
    else:
        products.append(p0)
        products.append(p1)
    override = [hypo["formula"], iod["formula"], "H2O"]
    product_states = {"I2": "s"}
    for p in (p0, p1):
        product_states[p] = "aq"
    return pred({
        "products": products,
        "reactants_override": override,
        "reaction_type": "redox", "reaction_types": ["redox", "oxidation_reduction"],
        "confidence": "high",
        "explanation": "Hypochlorite oxidises iodide to iodine in neutral or basic solution, forming the chloride and hydroxide of the spectator cations.",
        "rules": ["redox_hypochlorite_iodide"], "conditions_text": conditions.get("text") or "",
        "product_states": product_states, "aqueous": True, "no_net_ionic": True,
    })


@rule("redox_hypochlorite_sulfite")
def rule_redox_hypochlorite_sulfite(ctx):
    reactants, conditions = ctx["reactants"], ctx["conditions"]
    if len(reactants) != 2:
        return None
    hypo = next((r for r in reactants if _hypochlorite_of(r)), None)
    if not hypo:
        return None
    other = next(r for r in reactants if r is not hypo)
    hs = _hypochlorite_of(hypo)
    sulfite_ion = _is_ion_of(other, "SO3", -2)
    sulfite_salt = _alkali_salt_of(other, "SO3", -2)
    if not sulfite_ion and not sulfite_salt:
        return None
    if hs["isBare"] and sulfite_ion:
        return pred({
            "products": ["Cl^-", "SO4^2-"],
            "reaction_type": "redox", "reaction_types": ["redox", "oxidation_reduction"],
            "confidence": "high",
            "explanation": "Hypochlorite oxidises sulfite to sulfate while being reduced to chloride; no H+ or H2O is needed because the oxygen transfer balances directly.",
            "rules": ["redox_hypochlorite_sulfite"], "conditions_text": conditions.get("text") or "",
            "product_states": {"Cl^-": "aq", "SO4^2-": "aq"}, "already_ionic": True,
        })
    if hs["isBare"] or not sulfite_salt:
        return None
    p0 = format_ionic(hs["cation"], {"formula": "Cl", "charge": -1, "polyatomic": False})
    p1 = format_ionic(sulfite_salt["counter"], {"formula": "SO4", "charge": -2, "polyatomic": True})
    products = [p0] if p0 == p1 else [p0, p1]
    product_states = {p: "aq" for p in products}
    return pred({
        "products": products,
        "reaction_type": "redox", "reaction_types": ["redox", "oxidation_reduction"],
        "confidence": "high",
        "explanation": "Hypochlorite oxidises sulfite to sulfate while being reduced to chloride.",
        "rules": ["redox_hypochlorite_sulfite"], "conditions_text": conditions.get("text") or "",
        "product_states": product_states, "aqueous": True, "no_net_ionic": True,
    })


@rule("redox_hypochlorite_nitrite")
def rule_redox_hypochlorite_nitrite(ctx):
    reactants, conditions = ctx["reactants"], ctx["conditions"]
    if len(reactants) != 2:
        return None
    hypo = next((r for r in reactants if _hypochlorite_of(r)), None)
    if not hypo:
        return None
    other = next(r for r in reactants if r is not hypo)
    hs = _hypochlorite_of(hypo)
    nitrite_ion = _is_ion_of(other, "NO2", -1)
    nitrite_salt = _alkali_salt_of(other, "NO2", -1)
    if not nitrite_ion and not nitrite_salt:
        return None
    if hs["isBare"] and nitrite_ion:
        return pred({
            "products": ["Cl^-", "NO3^-"],
            "reaction_type": "redox", "reaction_types": ["redox", "oxidation_reduction"],
            "confidence": "high",
            "explanation": "Hypochlorite oxidises nitrite to nitrate while being reduced to chloride.",
            "rules": ["redox_hypochlorite_nitrite"], "conditions_text": conditions.get("text") or "",
            "product_states": {"Cl^-": "aq", "NO3^-": "aq"}, "already_ionic": True,
        })
    if hs["isBare"] or not nitrite_salt:
        return None
    p0 = format_ionic(hs["cation"], {"formula": "Cl", "charge": -1, "polyatomic": False})
    p1 = format_ionic(nitrite_salt["counter"], {"formula": "NO3", "charge": -1, "polyatomic": True})
    products = [p0] if p0 == p1 else [p0, p1]
    product_states = {p: "aq" for p in products}
    return pred({
        "products": products,
        "reaction_type": "redox", "reaction_types": ["redox", "oxidation_reduction"],
        "confidence": "high",
        "explanation": "Hypochlorite oxidises nitrite to nitrate while being reduced to chloride.",
        "rules": ["redox_hypochlorite_nitrite"], "conditions_text": conditions.get("text") or "",
        "product_states": product_states, "aqueous": True, "no_net_ionic": True,
    })


@rule("redox_hypochlorite_sulfide")
def rule_redox_hypochlorite_sulfide(ctx):
    reactants, conditions = ctx["reactants"], ctx["conditions"]
    if len(reactants) < 2 or len(reactants) > 3:
        return None
    hypo = next((r for r in reactants if _hypochlorite_of(r)), None)
    if not hypo:
        return None
    others = [r for r in reactants if r is not hypo]
    sulfide = next((r for r in others if _is_ion_of(r, "S", -2) or _alkali_salt_of(r, "S", -2) or r["key"] == K["H2S"]), None)
    if not sulfide:
        return None
    medium = [r for r in others if r is not sulfide]
    if len(medium) > 1:
        return None
    med = medium[0] if medium else None
    h_plus = bool(med and med["isHydrogenIon"])
    acid = _acid_of(med) if med else None
    if med and not h_plus and not acid and not med["isWater"]:
        return None
    hs = _hypochlorite_of(hypo)
    is_h2s = sulfide["key"] == K["H2S"]
    if is_h2s:
        if hs["isBare"]:
            return pred({
                "products": ["S", "Cl^-", "H2O"],
                "reaction_type": "redox", "reaction_types": ["redox", "oxidation_reduction"],
                "confidence": "high",
                "explanation": "Hypochlorite oxidises hydrogen sulfide to sulfur while being reduced to chloride.",
                "rules": ["redox_hypochlorite_sulfide"], "conditions_text": conditions.get("text") or "",
                "product_states": {"S": "s", "H2O": "l"}, "already_ionic": True,
            })
        salt = format_ionic(hs["cation"], {"formula": "Cl", "charge": -1, "polyatomic": False})
        return pred({
            "products": ["S", salt, "H2O"],
            "reaction_type": "redox", "reaction_types": ["redox", "oxidation_reduction"],
            "confidence": "high",
            "explanation": "Hypochlorite oxidises hydrogen sulfide to sulfur while being reduced to chloride; the spectator cation forms its chloride and water is formed.",
            "rules": ["redox_hypochlorite_sulfide"], "conditions_text": conditions.get("text") or "",
            "product_states": {"S": "s", salt: "aq", "H2O": "l"}, "aqueous": True, "no_net_ionic": True,
        })
    sulfide_ion = _is_ion_of(sulfide, "S", -2)
    sulfide_salt = _alkali_salt_of(sulfide, "S", -2)
    if hs["isBare"] and sulfide_ion:
        if h_plus or conditions.get("acidic"):
            return pred({
                "products": ["S", "Cl^-", "H2O"],
                "reaction_type": "redox", "reaction_types": ["redox", "oxidation_reduction"],
                "confidence": "high",
                "explanation": "In acidic solution hypochlorite oxidises sulfide to sulfur while being reduced to chloride.",
                "rules": ["redox_hypochlorite_sulfide"], "conditions_text": conditions.get("text") or "acidic",
                "product_states": {"S": "s", "H2O": "l"}, "already_ionic": True,
            })
        return pred({
            "products": ["S", "Cl^-", "OH^-"],
            "reactants_override": ["ClO^-", "S^2-", "H2O"],
            "reaction_type": "redox", "reaction_types": ["redox", "oxidation_reduction"],
            "confidence": "high",
            "explanation": "Hypochlorite oxidises sulfide to sulfur in neutral or basic solution, producing chloride and hydroxide.",
            "rules": ["redox_hypochlorite_sulfide"], "conditions_text": conditions.get("text") or "",
            "product_states": {"S": "s"}, "already_ionic": True,
        })
    if hs["isBare"] or not sulfide_salt:
        return None
    cat0 = hs["cation"]
    cat1 = sulfide_salt["counter"]
    if acid and not acid["isProton"]:
        p0 = format_ionic(cat0, {"formula": "Cl", "charge": -1, "polyatomic": False})
        p1 = format_ionic(cat1, acid["anion"])
        products = ["S"]
        if p0 == p1:
            products.append(p0)
        else:
            products.append(p0)
            products.append(p1)
        products.append("H2O")
        product_states = {"S": "s", "H2O": "l"}
        for p in (p0, p1):
            product_states[p] = "aq"
        return pred({
            "products": products,
            "reaction_type": "redox", "reaction_types": ["redox", "oxidation_reduction"],
            "confidence": "high",
            "explanation": f"In acidic solution hypochlorite oxidises sulfide to sulfur while being reduced to chloride; {acid['formula']} supplies the acid.",
            "rules": ["redox_hypochlorite_sulfide"], "conditions_text": conditions.get("text") or "acidic",
            "product_states": product_states, "aqueous": True, "no_net_ionic": True,
        })
    if conditions.get("acidic"):
        return None
    p0 = format_ionic(cat0, {"formula": "Cl", "charge": -1, "polyatomic": False})
    p1 = format_ionic(cat1, {"formula": "OH", "charge": -1, "polyatomic": True})
    products = ["S"]
    if p0 == p1:
        products.append(p0)
    else:
        products.append(p0)
        products.append(p1)
    override = [hypo["formula"], sulfide["formula"], "H2O"]
    product_states = {"S": "s"}
    for p in (p0, p1):
        product_states[p] = "aq"
    return pred({
        "products": products,
        "reactants_override": override,
        "reaction_type": "redox", "reaction_types": ["redox", "oxidation_reduction"],
        "confidence": "high",
        "explanation": "Hypochlorite oxidises sulfide to sulfur in neutral or basic solution, forming the chloride and hydroxide of the spectator cations.",
        "rules": ["redox_hypochlorite_sulfide"], "conditions_text": conditions.get("text") or "",
        "product_states": product_states, "aqueous": True, "no_net_ionic": True,
    })


@rule("redox_hypochlorite_iron2")
def rule_redox_hypochlorite_iron2(ctx):
    reactants, conditions = ctx["reactants"], ctx["conditions"]
    if len(reactants) < 2 or len(reactants) > 3:
        return None
    hypo = next((r for r in reactants if _is_ion_of(r, "ClO", -1)), None)
    if not hypo:
        return None
    fe = next((r for r in reactants if r is not hypo and _is_ion_of(r, "Fe", 2)), None)
    if not fe:
        return None
    others = [r for r in reactants if r is not hypo and r is not fe]
    if len(others) > 1:
        return None
    extra = others[0] if others else None
    if extra and not extra["isHydrogenIon"] and not extra["isWater"]:
        return None
    acidic = bool(extra and extra["isHydrogenIon"]) or bool(conditions.get("acidic"))
    if acidic:
        spec = {
            "products": ["Fe^3+", "Cl^-", "H2O"],
            "reaction_type": "redox", "reaction_types": ["redox", "oxidation_reduction"],
            "confidence": "high",
            "explanation": "In acidic solution hypochlorite oxidises iron(II) to iron(III) while being reduced to chloride.",
            "rules": ["redox_hypochlorite_iron2"], "conditions_text": conditions.get("text") or "acidic",
            "product_states": {"H2O": "l"}, "already_ionic": True,
            "notes": [] if (extra and extra["isHydrogenIon"]) else ["No H+ was supplied; an acidic medium is assumed and H+ is added on the left."],
        }
        if not (extra and extra["isHydrogenIon"]):
            spec["reactants_override"] = ["ClO^-", "Fe^2+", "H^+"]
        return pred(spec)
    return pred({
        "products": ["Fe^3+", "Cl^-", "OH^-"],
        "reactants_override": ["ClO^-", "Fe^2+", "H2O"],
        "reaction_type": "redox", "reaction_types": ["redox", "oxidation_reduction"],
        "confidence": "high",
        "explanation": "In neutral or basic solution hypochlorite oxidises iron(II) to iron(III), forming chloride and hydroxide.",
        "rules": ["redox_hypochlorite_iron2"], "conditions_text": conditions.get("text") or "",
        "already_ionic": True,
    })


@rule("redox_aluminium_alkali")
def rule_redox_aluminium_alkali(ctx):
    reactants, conditions = ctx["reactants"], ctx["conditions"]
    if len(reactants) < 2 or len(reactants) > 3:
        return None
    aluminium = next((r for r in reactants if r["singleElement"] and r["elementSymbol"] == "Al"), None)
    if not aluminium:
        return None
    base = next((r for r in reactants if r is not aluminium and r["base"] and not r["base"].get("molecular") and r["base"]["cation"]["formula"] in STRONG_BASE_CATIONS), None)
    if not base:
        return None
    others = [r for r in reactants if r is not aluminium and r is not base]
    if any(not r["isWater"] for r in others):
        return None
    cat = base["base"]["cation"]
    aluminate = format_ionic(cat, {"formula": "[Al(OH)4]", "charge": -1, "polyatomic": True})
    return pred({
        "products": [aluminate, "H2"],
        "reactants_override": [aluminium["formula"], base["formula"], "H2O"],
        "reaction_type": "redox", "reaction_types": ["redox", "oxidation_reduction"],
        "confidence": "high",
        "explanation": f"Aluminium dissolves in aqueous {base['formula']} to give the tetrahydroxoaluminate {aluminate} and hydrogen gas.",
        "rules": ["redox_aluminium_alkali"], "conditions_text": conditions.get("text") or "",
        "product_states": {aluminate: "aq", "H2": "g"}, "aqueous": True, "no_net_ionic": True,
    })


# Thiosulfate and iodine (iodometry)
@rule("redox_iodine_thiosulfate")
def rule_redox_iodine_thiosulfate(ctx):
    reactants, conditions = ctx["reactants"], ctx["conditions"]
    if len(reactants) != 2:
        return None
    iodine = next((r for r in reactants if r["isHalogen2"] and _formula_from_elements(r["elements"]) == "I2"), None)
    if not iodine:
        return None
    thio = next((r for r in reactants if r is not iodine and (_is_ion_of(r, "S2O3", -2) or _salt_with_ion(r, "S2O3", -2))), None)
    if not thio:
        return None
    if _is_ion_of(thio, "S2O3", -2):
        return pred({
            "products": ["I^-", "S4O6^2-"],
            "reaction_type": "redox", "reaction_types": ["redox", "oxidation_reduction"],
            "confidence": "high",
            "explanation": "Iodine oxidises thiosulfate to tetrathionate and is reduced to iodide; this is the reaction used in iodometric titrations.",
            "rules": ["redox_iodine_thiosulfate"], "conditions_text": conditions.get("text") or "",
            "product_states": {"I^-": "aq", "S4O6^2-": "aq"}, "already_ionic": True,
        })
    cat = thio["ionic"]["cation"]
    iodide = format_ionic(cat, {"formula": "I", "charge": -1, "polyatomic": False})
    tetrathionate = format_ionic(cat, {"formula": "S4O6", "charge": -2, "polyatomic": True})
    return pred({
        "products": [iodide, tetrathionate],
        "reaction_type": "redox", "reaction_types": ["redox", "oxidation_reduction"],
        "confidence": "high",
        "explanation": "Iodine oxidises thiosulfate to tetrathionate and is reduced to iodide; this is the reaction used in iodometric titrations.",
        "rules": ["redox_iodine_thiosulfate"], "conditions_text": conditions.get("text") or "",
        "product_states": {iodide: "aq", tetrathionate: "aq"}, "aqueous": True, "no_net_ionic": True,
    })


@rule("redox_thiosulfate_acid")
def rule_redox_thiosulfate_acid(ctx):
    reactants, conditions = ctx["reactants"], ctx["conditions"]
    if len(reactants) != 2:
        return None
    thio = next((r for r in reactants if _is_ion_of(r, "S2O3", -2) or _salt_with_ion(r, "S2O3", -2)), None)
    if not thio:
        return None
    other = next(r for r in reactants if r is not thio)
    if _is_ion_of(thio, "S2O3", -2):
        if other["isHydrogenIon"]:
            return pred({
                "products": ["S", "SO2", "H2O"],
                "reaction_type": "redox", "reaction_types": ["redox", "disproportionation"],
                "confidence": "high",
                "explanation": "Thiosulfate disproportionates in acid to sulfur, sulfur dioxide and water.",
                "rules": ["redox_thiosulfate_acid"], "conditions_text": conditions.get("text") or "acidic",
                "product_states": {"S": "s", "SO2": "g", "H2O": "l"}, "already_ionic": True,
            })
        return None
    ac = _acid_of(other)
    if not ac or ac["isProton"]:
        return None
    cat = thio["ionic"]["cation"]
    salt = format_ionic(cat, ac["anion"])
    return pred({
        "products": [salt, "S", "SO2", "H2O"],
        "reaction_type": "redox", "reaction_types": ["redox", "disproportionation", "gas_evolution"],
        "confidence": "high",
        "explanation": "Thiosulfuric acid is unstable: thiosulfate disproportionates in acid to sulfur, sulfur dioxide and water, leaving the spectator salt in solution.",
        "rules": ["redox_thiosulfate_acid"], "conditions_text": conditions.get("text") or "",
        "product_states": {salt: "aq", "S": "s", "SO2": "g", "H2O": "l"}, "aqueous": True, "no_net_ionic": True,
    })


@rule("redox_fe3_iodide")
def rule_redox_fe3_iodide(ctx):
    reactants, conditions = ctx["reactants"], ctx["conditions"]
    if len(reactants) != 2:
        return None
    fe3 = next((r for r in reactants if _is_ion_of(r, "Fe", 3) or _salt_with_ion(r, "Fe", 3)), None)
    if not fe3:
        return None
    iod = next((r for r in reactants if r is not fe3 and (_is_ion_of(r, "I", -1) or _salt_with_ion(r, "I", -1) or (r.get("acid") and r["acid"].get("formula") == "HI"))), None)
    if not iod:
        return None
    fe_ion = _is_ion_of(fe3, "Fe", 3)
    iod_ion = _is_ion_of(iod, "I", -1)
    base = {
        "reaction_type": "redox", "reaction_types": ["redox", "oxidation_reduction"],
        "confidence": "high",
        "explanation": "Iron(III) oxidises iodide to iodine and is reduced to iron(II); the reaction is used for the iodometric determination of iron(III).",
        "rules": ["redox_fe3_iodide"], "conditions_text": conditions.get("text") or "",
        "product_states": {"I2": "s"},
    }
    if fe_ion and iod_ion:
        return pred({**base, "products": ["Fe^2+", "I2"], "already_ionic": True})
    if fe_ion:
        iod_salt = _salt_with_ion(iod, "I", -1)
        if not iod_salt:
            return None
        return pred({**base, "products": ["Fe^2+", _ion_text(iod_salt["counter"]["formula"], iod_salt["counter"]["charge"]), "I2"], "already_ionic": True})
    fe_salt = _salt_with_ion(fe3, "Fe", 3)
    if not fe_salt:
        return None
    an = fe_salt["counter"]
    fe2 = format_ionic({"formula": "Fe", "charge": 2, "polyatomic": False}, an)
    if iod_ion:
        return pred({**base, "products": [fe2, _ion_text(an["formula"], an["charge"]), "I2"], "already_ionic": True})
    if iod.get("acid") and iod["acid"].get("formula") == "HI":
        h_salt = format_ionic(H_ION, an)
        return pred({**base, "products": [fe2, h_salt, "I2"], "aqueous": True, "no_net_ionic": True, "product_states": {"I2": "s", fe2: "aq", h_salt: "aq"}})
    iod_salt = _salt_with_ion(iod, "I", -1)
    if not iod_salt:
        return None
    cat_salt = format_ionic(iod_salt["counter"], an)
    return pred({**base, "products": [fe2, cat_salt, "I2"], "aqueous": True, "no_net_ionic": True, "product_states": {"I2": "s", fe2: "aq", cat_salt: "aq"}})


@rule("redox_fe3_copper")
def rule_redox_fe3_copper(ctx):
    reactants, conditions = ctx["reactants"], ctx["conditions"]
    if len(reactants) != 2:
        return None
    fe3 = next((r for r in reactants if _is_ion_of(r, "Fe", 3) or _salt_with_ion(r, "Fe", 3)), None)
    if not fe3:
        return None
    cu = next((r for r in reactants if r is not fe3 and r["singleElement"] and r["elementSymbol"] == "Cu" and r["totalAtoms"] == 1), None)
    if not cu:
        return None
    base = {
        "reaction_type": "redox", "reaction_types": ["redox", "oxidation_reduction"],
        "confidence": "high",
        "explanation": "Iron(III) oxidises copper metal to copper(II) while being reduced to iron(II); this is the basis of copper etching with iron(III) chloride.",
        "rules": ["redox_fe3_copper"], "conditions_text": conditions.get("text") or "",
    }
    if _is_ion_of(fe3, "Fe", 3):
        return pred({**base, "products": ["Fe^2+", "Cu^2+"], "already_ionic": True, "product_states": {"Cu^2+": "aq", "Fe^2+": "aq"}})
    fe_salt = _salt_with_ion(fe3, "Fe", 3)
    if not fe_salt:
        return None
    an = fe_salt["counter"]
    fe2 = format_ionic({"formula": "Fe", "charge": 2, "polyatomic": False}, an)
    cu2 = format_ionic({"formula": "Cu", "charge": 2, "polyatomic": False}, an)
    return pred({**base, "products": [fe2, cu2], "aqueous": True, "no_net_ionic": True, "product_states": {fe2: "aq", cu2: "aq"}})


@rule("redox_cu2_iodide")
def rule_redox_cu2_iodide(ctx):
    reactants, conditions = ctx["reactants"], ctx["conditions"]
    if len(reactants) != 2:
        return None
    cu2 = next((r for r in reactants if _is_ion_of(r, "Cu", 2) or _salt_with_ion(r, "Cu", 2)), None)
    if not cu2:
        return None
    iod = next((r for r in reactants if r is not cu2 and (_is_ion_of(r, "I", -1) or _salt_with_ion(r, "I", -1) or (r.get("acid") and r["acid"].get("formula") == "HI"))), None)
    if not iod:
        return None
    base = {
        "reaction_type": "redox", "reaction_types": ["redox", "oxidation_reduction", "precipitation"],
        "confidence": "high",
        "explanation": "Copper(II) oxidises iodide to iodine and is reduced to insoluble copper(I) iodide; this reaction is used for the iodometric determination of copper.",
        "rules": ["redox_cu2_iodide"], "conditions_text": conditions.get("text") or "",
        "product_states": {"CuI": "s", "I2": "s"},
    }
    cu_ion = _is_ion_of(cu2, "Cu", 2)
    iod_ion = _is_ion_of(iod, "I", -1)
    if cu_ion and iod_ion:
        return pred({**base, "products": ["CuI", "I2"], "already_ionic": True})
    if cu_ion:
        iod_salt = _salt_with_ion(iod, "I", -1)
        if not iod_salt:
            return None
        return pred({**base, "products": ["CuI", "I2", _ion_text(iod_salt["counter"]["formula"], iod_salt["counter"]["charge"])], "already_ionic": True})
    cu_salt = _salt_with_ion(cu2, "Cu", 2)
    if not cu_salt:
        return None
    an = cu_salt["counter"]
    if iod_ion:
        return pred({**base, "products": ["CuI", "I2", _ion_text(an["formula"], an["charge"])], "already_ionic": True})
    if iod.get("acid") and iod["acid"].get("formula") == "HI":
        h_salt = format_ionic(H_ION, an)
        return pred({**base, "products": ["CuI", "I2", h_salt], "aqueous": True, "no_net_ionic": True, "product_states": {"CuI": "s", "I2": "s", h_salt: "aq"}})
    iod_salt = _salt_with_ion(iod, "I", -1)
    if not iod_salt:
        return None
    cat_salt = format_ionic(iod_salt["counter"], an)
    return pred({**base, "products": ["CuI", "I2", cat_salt], "aqueous": True, "no_net_ionic": True, "product_states": {"CuI": "s", "I2": "s", cat_salt: "aq"}})


@rule("redox_fe3_h2s")
def rule_redox_fe3_h2s(ctx):
    reactants, conditions = ctx["reactants"], ctx["conditions"]
    if len(reactants) != 2:
        return None
    fe3 = next((r for r in reactants if _is_ion_of(r, "Fe", 3) or _salt_with_ion(r, "Fe", 3)), None)
    if not fe3:
        return None
    h2s = next((r for r in reactants if r is not fe3 and r["key"] == K["H2S"]), None)
    if not h2s:
        return None
    base = {
        "reaction_type": "redox", "reaction_types": ["redox", "oxidation_reduction"],
        "confidence": "high",
        "explanation": "Iron(III) oxidises hydrogen sulfide to sulfur and is reduced to iron(II).",
        "rules": ["redox_fe3_h2s"], "conditions_text": conditions.get("text") or "",
        "product_states": {"S": "s"},
    }
    if _is_ion_of(fe3, "Fe", 3):
        return pred({**base, "products": ["Fe^2+", "S", "H^+"], "already_ionic": True})
    fe_salt = _salt_with_ion(fe3, "Fe", 3)
    if not fe_salt:
        return None
    an = fe_salt["counter"]
    fe2 = format_ionic({"formula": "Fe", "charge": 2, "polyatomic": False}, an)
    acid = format_ionic(H_ION, an)
    return pred({**base, "products": [fe2, "S", acid], "aqueous": True, "no_net_ionic": True, "product_states": {"S": "s", fe2: "aq", acid: "aq"}})


@rule("redox_halogen_sulfide")
def rule_redox_halogen_sulfide(ctx):
    reactants, conditions = ctx["reactants"], ctx["conditions"]
    if len(reactants) != 2:
        return None
    halogen = next((r for r in reactants if r["isHalogen2"] and _formula_from_elements(r["elements"]) in ("Cl2", "Br2", "I2")), None)
    if not halogen:
        return None
    other = next(r for r in reactants if r is not halogen)
    X = _formula_from_elements(halogen["elements"])
    symbol = X.rstrip("0123456789")
    halogen_name = HALOGEN_ELEMENT_NAMES[symbol]
    confidence = "medium" if X == "I2" else "high"
    if other["key"] == K["H2S"]:
        hx = "HCl" if symbol == "Cl" else ("HBr" if symbol == "Br" else "HI")
        return pred({
            "products": ["S", hx],
            "reaction_type": "redox", "reaction_types": ["redox", "oxidation_reduction"],
            "confidence": confidence,
            "explanation": f"{halogen_name.capitalize()} oxidises hydrogen sulfide to sulfur and forms the hydrogen halide {hx}.",
            "rules": ["redox_halogen_sulfide"], "conditions_text": conditions.get("text") or "",
            "product_states": {"S": "s", hx: "g"}, "aqueous": True, "no_net_ionic": True,
        })
    sulfide_ion = _is_ion_of(other, "S", -2)
    sulfide_salt = _salt_with_ion(other, "S", -2)
    if sulfide_ion:
        return pred({
            "products": ["S", _ion_text(symbol, -1)],
            "reaction_type": "redox", "reaction_types": ["redox", "oxidation_reduction"],
            "confidence": confidence,
            "explanation": f"{halogen_name.capitalize()} oxidises sulfide to sulfur and forms the halide ion.",
            "rules": ["redox_halogen_sulfide"], "conditions_text": conditions.get("text") or "",
            "product_states": {"S": "s"}, "already_ionic": True,
        })
    if not sulfide_salt:
        return None
    salt = format_ionic(sulfide_salt["counter"], {"formula": symbol, "charge": -1, "polyatomic": False})
    return pred({
        "products": ["S", salt],
        "reaction_type": "redox", "reaction_types": ["redox", "oxidation_reduction"],
        "confidence": confidence,
        "explanation": f"{halogen_name.capitalize()} oxidises the sulfide to sulfur and forms {salt}.",
        "rules": ["redox_halogen_sulfide"], "conditions_text": conditions.get("text") or "",
        "product_states": {"S": "s", salt: "aq"}, "aqueous": True, "no_net_ionic": True,
    })


@rule("redox_chlorine_h2o2")
def rule_redox_chlorine_h2o2(ctx):
    reactants, conditions = ctx["reactants"], ctx["conditions"]
    if len(reactants) != 2:
        return None
    halogen = next((r for r in reactants if r["isHalogen2"] and _formula_from_elements(r["elements"]) in ("Cl2", "Br2")), None)
    if not halogen:
        return None
    peroxide = next((r for r in reactants if r is not halogen and r["isH2O2"]), None)
    if not peroxide:
        return None
    X = _formula_from_elements(halogen["elements"])
    symbol = X.rstrip("0123456789")
    hx = "HCl" if symbol == "Cl" else "HBr"
    return pred({
        "products": [hx, "O2"],
        "reaction_type": "redox", "reaction_types": ["redox", "oxidation_reduction"],
        "confidence": "high",
        "explanation": f"Hydrogen peroxide is oxidised to oxygen while {HALOGEN_ELEMENT_NAMES[symbol]} is reduced to the hydrogen halide {hx}.",
        "rules": ["redox_chlorine_h2o2"], "conditions_text": conditions.get("text") or "",
        "product_states": {"O2": "g", hx: "aq"}, "aqueous": True, "no_net_ionic": True,
    })


@rule("redox_so2_halogen_water")
def rule_redox_so2_halogen_water(ctx):
    reactants, conditions = ctx["reactants"], ctx["conditions"]
    if len(reactants) != 3:
        return None
    so2 = next((r for r in reactants if r["isSO2"]), None)
    halogen = next((r for r in reactants if r["isHalogen2"] and _formula_from_elements(r["elements"]) in ("Cl2", "Br2")), None)
    water = next((r for r in reactants if r["isWater"]), None)
    if not so2 or not halogen or not water:
        return None
    symbol = _formula_from_elements(halogen["elements"]).rstrip("0123456789")
    hx = "HCl" if symbol == "Cl" else "HBr"
    return pred({
        "products": ["H2SO4", hx],
        "reaction_type": "redox", "reaction_types": ["redox", "oxidation_reduction"],
        "confidence": "high",
        "explanation": f"Sulfur dioxide is oxidised by {HALOGEN_ELEMENT_NAMES[symbol]} water to sulfuric acid and {hx}.",
        "rules": ["redox_so2_halogen_water"], "conditions_text": conditions.get("text") or "",
        "product_states": {"H2SO4": "aq", hx: "aq"}, "aqueous": True, "no_net_ionic": True,
    })


@rule("redox_mno2_hx")
def rule_redox_mno2_hx(ctx):
    reactants, conditions = ctx["reactants"], ctx["conditions"]
    if len(reactants) != 2:
        return None
    mno2 = next((r for r in reactants if _neutral_key(r, "MnO2")), None)
    if not mno2:
        return None
    sulfuric = next((r for r in reactants if r is not mno2 and r.get("acid") and r["acid"].get("formula") == "H2SO4"), None)
    if sulfuric:
        mnso4 = format_ionic({"formula": "Mn", "charge": 2, "polyatomic": False, "element": "Mn", "name": "Manganese"}, {"formula": "SO4", "charge": -2, "polyatomic": True})
        return pred({
            "products": [mnso4, "O2", "H2O"],
            "reaction_type": "redox", "reaction_types": ["redox", "oxidation_reduction", "gas_evolution"],
            "confidence": "high",
            "explanation": "Concentrated sulfuric acid oxidises manganese(IV) oxide to oxygen while manganese is reduced to manganese(II) sulfate.",
            "rules": ["redox_mno2_hx"], "conditions_text": conditions.get("text") or "concentrated H2SO4, heat",
            "product_states": {"O2": "g", "H2O": "l"}, "aqueous": True, "no_net_ionic": True,
        })
    acid_info = next((r for r in reactants if r is not mno2 and r.get("acid") and r["acid"].get("formula") in ("HCl", "HBr", "HI")), None)
    if not acid_info:
        return None
    ac = _acid_of(acid_info)
    symbol = ac["halogen"]
    mn = {"formula": "Mn", "charge": 2, "polyatomic": False, "element": "Mn", "name": "Manganese"}
    mnx2 = format_ionic(mn, {"formula": symbol, "charge": -1, "polyatomic": False})
    x2 = f"{symbol}2"
    halogen_name = HALOGEN_ELEMENT_NAMES[symbol]
    return pred({
        "products": [mnx2, x2, "H2O"],
        "reaction_type": "redox", "reaction_types": ["redox", "oxidation_reduction", "gas_evolution"],
        "confidence": "high",
        "explanation": f"Manganese(IV) oxide oxidises concentrated {ac['formula']} to {halogen_name} and is reduced to manganese(II) {HALIDE_NAMES[symbol]}; this is the laboratory preparation of {halogen_name}.",
        "rules": ["redox_mno2_hx"], "conditions_text": conditions.get("text") or "concentrated acid, heat",
        "product_states": {x2: HALOGEN_STATES[x2], "H2O": "l"}, "aqueous": True, "no_net_ionic": True,
    })


@rule("redox_sulfur_alkali")
def rule_redox_sulfur_alkali(ctx):
    reactants, conditions = ctx["reactants"], ctx["conditions"]
    if len(reactants) != 2:
        return None
    sulfur = next((r for r in reactants if r["singleElement"] and r["elementSymbol"] == "S" and r["totalAtoms"] == 1), None)
    if not sulfur:
        return None
    base = next((r for r in reactants if r is not sulfur and r["base"] and not r["base"].get("molecular") and r["base"]["cation"]["formula"] in STRONG_BASE_CATIONS), None)
    if not base:
        return None
    cat = base["base"]["cation"]
    sulfide = format_ionic(cat, {"formula": "S", "charge": -2, "polyatomic": False})
    sulfite = format_ionic(cat, {"formula": "SO3", "charge": -2, "polyatomic": True})
    hot = bool(conditions.get("hot") or conditions.get("concentrated"))
    return pred({
        "products": [sulfide, sulfite, "H2O"],
        "reaction_type": "redox", "reaction_types": ["redox", "disproportionation"],
        "confidence": "high" if hot else "medium",
        "explanation": "Sulfur disproportionates in hot concentrated alkali to the sulfide and the sulfite.",
        "rules": ["redox_sulfur_alkali"], "conditions_text": conditions.get("text") or "hot, concentrated",
        "product_states": {sulfide: "aq", sulfite: "aq", "H2O": "l"}, "aqueous": True, "no_net_ionic": True,
    })


@rule("redox_phosphorus_alkali")
def rule_redox_phosphorus_alkali(ctx):
    reactants, conditions = ctx["reactants"], ctx["conditions"]
    if len(reactants) < 2 or len(reactants) > 3:
        return None
    phosphorus = next((r for r in reactants if r["singleElement"] and r["elementSymbol"] == "P"), None)
    if not phosphorus:
        return None
    base = next((r for r in reactants if r is not phosphorus and r["base"] and not r["base"].get("molecular") and r["base"]["cation"]["formula"] in STRONG_BASE_CATIONS), None)
    if not base:
        return None
    others = [r for r in reactants if r is not phosphorus and r is not base]
    if any(not r["isWater"] for r in others):
        return None
    if len(others) > 1:
        return None
    cat = base["base"]["cation"]
    hypophosphite = format_ionic(cat, {"formula": "H2PO2", "charge": -1, "polyatomic": True})
    return pred({
        "products": ["PH3", hypophosphite],
        "reactants_override": [phosphorus["formula"], base["formula"], "H2O"],
        "reaction_type": "redox", "reaction_types": ["redox", "disproportionation"],
        "confidence": "high",
        "explanation": "White phosphorus disproportionates in hot alkali to phosphine and the hypophosphite.",
        "rules": ["redox_phosphorus_alkali"], "conditions_text": conditions.get("text") or "heat",
        "product_states": {"PH3": "g", hypophosphite: "aq"}, "aqueous": True, "no_net_ionic": True,
    })


@rule("redox_h2s_so2")
def rule_redox_h2s_so2(ctx):
    reactants, conditions = ctx["reactants"], ctx["conditions"]
    if len(reactants) != 2:
        return None
    h2s = next((r for r in reactants if r["key"] == K["H2S"]), None)
    so2 = next((r for r in reactants if r is not h2s and r["isSO2"]), None)
    if not h2s or not so2:
        return None
    return pred({
        "products": ["S", "H2O"],
        "reaction_type": "redox", "reaction_types": ["redox", "comproportionation"],
        "confidence": "high",
        "explanation": "Hydrogen sulfide reduces sulfur dioxide to elemental sulfur and water (Claus reaction); two sulfur atoms at -2 and +4 meet at elemental sulfur.",
        "rules": ["redox_h2s_so2"], "conditions_text": conditions.get("text") or "",
        "product_states": {"S": "s", "H2O": "l"},
    })


@rule("redox_chromate_dichromate")
def rule_redox_chromate_dichromate(ctx):
    reactants, conditions = ctx["reactants"], ctx["conditions"]
    if len(reactants) != 2:
        return None
    chromate_ion = next((r for r in reactants if _is_ion_of(r, "CrO4", -2)), None)
    dichromate_ion = next((r for r in reactants if _is_ion_of(r, "Cr2O7", -2)), None)
    chromate_salt = next((r for r in reactants if _salt_with_ion(r, "CrO4", -2)), None)
    dichromate_salt = next((r for r in reactants if _salt_with_ion(r, "Cr2O7", -2)), None)
    acid_info = next((r for r in reactants if _acid_of(r) and not _acid_of(r)["isProton"]), None)
    h_plus = next((r for r in reactants if r["isHydrogenIon"]), None)
    base_info = next((r for r in reactants if r["base"] and not r["base"].get("molecular") and r["base"]["cation"]["formula"] in STRONG_BASE_CATIONS), None)
    if chromate_ion and h_plus and len(reactants) == 2:
        return pred({
            "products": ["Cr2O7^2-", "H2O"],
            "reaction_type": "acid_base", "reaction_types": ["acid_base", "equilibrium"],
            "confidence": "high",
            "explanation": "Acid converts yellow chromate (CrO4^2-) to orange dichromate (Cr2O7^2-); the equilibrium reverses when base is added.",
            "rules": ["redox_chromate_dichromate"], "conditions_text": conditions.get("text") or "",
            "product_states": {"H2O": "l"}, "already_ionic": True, "arrow_kind": "equilibrium",
        })
    if dichromate_ion and any(r["isHydroxideIon"] for r in reactants) and len(reactants) == 2:
        return pred({
            "products": ["CrO4^2-", "H2O"],
            "reaction_type": "acid_base", "reaction_types": ["acid_base"],
            "confidence": "high",
            "explanation": "Base converts orange dichromate (Cr2O7^2-) back to yellow chromate (CrO4^2-).",
            "rules": ["redox_chromate_dichromate"], "conditions_text": conditions.get("text") or "",
            "product_states": {"H2O": "l"}, "already_ionic": True,
        })
    if chromate_salt and acid_info and len(reactants) == 2:
        sol = _salt_with_ion(chromate_salt, "CrO4", -2)
        ac = _acid_of(acid_info)
        dichromate = format_ionic(sol["counter"], {"formula": "Cr2O7", "charge": -2, "polyatomic": True})
        by_salt = format_ionic(sol["counter"], ac["anion"])
        return pred({
            "products": [dichromate, by_salt, "H2O"],
            "reaction_type": "acid_base", "reaction_types": ["acid_base", "equilibrium"],
            "confidence": "high",
            "explanation": "Acid converts yellow chromate (CrO4^2-) to orange dichromate (Cr2O7^2-); the equilibrium reverses when base is added.",
            "rules": ["redox_chromate_dichromate"], "conditions_text": conditions.get("text") or "",
            "product_states": {dichromate: "aq", by_salt: "aq", "H2O": "l"},
            "aqueous": True, "no_net_ionic": True, "arrow_kind": "equilibrium",
        })
    if dichromate_salt and base_info and len(reactants) == 2:
        sol = _salt_with_ion(dichromate_salt, "Cr2O7", -2)
        cat0 = sol["counter"]
        cat1 = base_info["base"]["cation"]
        c0 = format_ionic(cat0, {"formula": "CrO4", "charge": -2, "polyatomic": True})
        c1 = format_ionic(cat1, {"formula": "CrO4", "charge": -2, "polyatomic": True})
        products = [c0, "H2O"] if c0 == c1 else [c0, c1, "H2O"]
        product_states = {"H2O": "l"}
        for p in products:
            if p != "H2O":
                product_states[p] = "aq"
        return pred({
            "products": products,
            "reaction_type": "acid_base", "reaction_types": ["acid_base"],
            "confidence": "high",
            "explanation": "Base converts orange dichromate (Cr2O7^2-) back to yellow chromate (CrO4^2-).",
            "rules": ["redox_chromate_dichromate"], "conditions_text": conditions.get("text") or "",
            "product_states": product_states, "aqueous": True, "no_net_ionic": True,
        })
    return None


# ===========================================================================
# Coordination (complex-ion) rules
# ===========================================================================
AMMINE_METALS = [
    {"element": "Cu", "charge": 2, "ligands": 4, "complex": "[Cu(NH3)4]", "label": "copper(II)", "ionName": "tetraamminecopper(II)", "color": "deep-blue"},
    {"element": "Zn", "charge": 2, "ligands": 4, "complex": "[Zn(NH3)4]", "label": "zinc(II)", "ionName": "tetraamminezinc(II)", "color": "colourless"},
    {"element": "Ni", "charge": 2, "ligands": 6, "complex": "[Ni(NH3)6]", "label": "nickel(II)", "ionName": "hexaamminenickel(II)", "color": "blue-violet"},
    {"element": "Ag", "charge": 1, "ligands": 2, "complex": "[Ag(NH3)2]", "label": "silver(I)", "ionName": "diamminesilver(I)", "color": "colourless"},
]


@rule("complex_ammine")
def rule_complex_ammine(ctx):
    reactants, conditions = ctx["reactants"], ctx["conditions"]
    if len(reactants) != 2:
        return None
    nh3 = next((r for r in reactants if r["isNH3"]), None)
    if not nh3:
        return None
    metal = next((r for r in reactants if r is not nh3), None)
    definition = None
    salt_anion = None
    bare = False
    for cand in AMMINE_METALS:
        if _is_ion_of(metal, cand["element"], cand["charge"]):
            definition = cand
            bare = True
            break
        found = _salt_with_ion(metal, cand["element"], cand["charge"])
        if found:
            definition = cand
            salt_anion = found["counter"]
            break
    if not definition:
        return None
    if salt_anion and definition["element"] == "Ag" and salt_anion["formula"] in ("I", "S", "CN", "SCN"):
        return None
    confidence = "high"
    if bare:
        products = [_ion_text(definition["complex"], definition["charge"])]
        explanation = f"In excess aqueous ammonia {definition['label']} ions are complexed by {definition['ligands']} ammonia ligands to form the {definition['color']} {definition['ionName']} ion {products[0]}."
        product_states = {products[0]: "aq"}
        spec = {
            "products": products,
            "reaction_type": "complexation", "reaction_types": ["complexation", "coordination"],
            "confidence": confidence, "explanation": explanation,
            "rules": ["complex_ammine"], "conditions_text": conditions.get("text") or "excess NH3",
            "product_states": product_states, "notes": [],
            "already_ionic": True, "no_net_ionic": True,
        }
    else:
        products = [format_ionic({"formula": definition["complex"], "charge": definition["charge"], "polyatomic": True}, salt_anion)]
        if definition["element"] == "Ag" and salt_anion["formula"] == "Br":
            confidence = "medium"
        explanation = f"In excess aqueous ammonia {definition['label']} salts form the {definition['color']} {definition['ionName']} complex; {metal['formula']} dissolves to give {products[0]}."
        product_states = {products[0]: "aq"}
        spec = {
            "products": products,
            "reaction_type": "complexation", "reaction_types": ["complexation", "coordination"],
            "confidence": confidence, "explanation": explanation,
            "rules": ["complex_ammine"], "conditions_text": conditions.get("text") or "excess NH3",
            "product_states": product_states, "notes": [],
            "aqueous": True, "no_net_ionic": True,
        }
    notes = []
    if definition["element"] == "Cu":
        notes.append("With a small amount of ammonia, copper(II) hydroxide precipitates first; the tetraammine complex forms in excess ammonia.")
    if definition["element"] == "Ag" and salt_anion and salt_anion["formula"] == "Br":
        notes.append("Silver bromide dissolves only in concentrated ammonia; silver iodide is insoluble in ammonia.")
    if definition["element"] == "Ag" and salt_anion and salt_anion["formula"] == "Cl":
        notes.append("Silver chloride dissolves readily in dilute aqueous ammonia.")
    spec["notes"] = notes
    return pred(spec)


@rule("complex_amphoteric_hydroxide")
def rule_complex_amphoteric_hydroxide(ctx):
    reactants, conditions = ctx["reactants"], ctx["conditions"]
    if len(reactants) != 2:
        return None
    base = next((r for r in reactants if r["base"] and not r["base"].get("molecular") and r["base"]["cation"]["formula"] in STRONG_BASE_CATIONS), None)
    if not base:
        return None
    other = next((r for r in reactants if r is not base), None)
    complex_formula = None
    ion_name = None
    charge = 0
    label = None
    if _exact_elements(other, {"Al": 1, "O": 3, "H": 3}) and other["charge"] == 0:
        complex_formula = "[Al(OH)4]"; ion_name = "tetrahydroxoaluminate"; charge = -1; label = "Aluminium hydroxide"
    elif _exact_elements(other, {"Zn": 1, "O": 2, "H": 2}) and other["charge"] == 0:
        complex_formula = "[Zn(OH)4]"; ion_name = "tetrahydroxozincate"; charge = -2; label = "Zinc hydroxide"
    elif _exact_elements(other, {"Pb": 1, "O": 2, "H": 2}) and other["charge"] == 0:
        complex_formula = "[Pb(OH)4]"; ion_name = "tetrahydroxoplumbate(II)"; charge = -2; label = "Lead(II) hydroxide"
    if not complex_formula:
        return None
    cat = base["base"]["cation"]
    product = format_ionic(cat, {"formula": complex_formula, "charge": charge, "polyatomic": True})
    return pred({
        "products": [product],
        "reaction_type": "complexation", "reaction_types": ["complexation", "coordination", "acid_base"],
        "confidence": "high",
        "explanation": f"{label} is amphoteric: it dissolves in {base['formula']} to form the {ion_name} complex as {product}.",
        "rules": ["complex_amphoteric_hydroxide"], "conditions_text": conditions.get("text") or "",
        "product_states": {product: "aq"}, "aqueous": True, "no_net_ionic": True,
    })


@rule("complex_thiocyanate_iron")
def rule_complex_thiocyanate_iron(ctx):
    reactants, conditions = ctx["reactants"], ctx["conditions"]
    if len(reactants) != 2:
        return None
    fe3 = next((r for r in reactants if _is_ion_of(r, "Fe", 3) or _salt_with_ion(r, "Fe", 3)), None)
    if not fe3:
        return None
    scn = next((r for r in reactants if r is not fe3 and (_is_ion_of(r, "SCN", -1) or _salt_with_ion(r, "SCN", -1))), None)
    if not scn:
        return None
    fe_ion = _is_ion_of(fe3, "Fe", 3)
    scn_ion = _is_ion_of(scn, "SCN", -1)
    fe_salt = None if fe_ion else _salt_with_ion(fe3, "Fe", 3)
    scn_salt = None if scn_ion else _salt_with_ion(scn, "SCN", -1)
    base = {
        "reaction_type": "complexation", "reaction_types": ["complexation", "coordination"],
        "confidence": "high",
        "explanation": "Thiocyanate is a ligand for iron(III): the blood-red thiocyanatoiron(III) complex forms; the ionic equation is Fe^3+ + SCN^- → [Fe(SCN)]^2+ and the molecular form is Fe(SCN)3.",
        "rules": ["complex_thiocyanate_iron"], "conditions_text": conditions.get("text") or "",
    }
    if fe_ion and scn_ion:
        return pred({**base, "products": ["[Fe(SCN)]^2+"], "already_ionic": True, "no_net_ionic": True, "product_states": {"[Fe(SCN)]^2+": "aq"}})
    if fe_salt:
        an = fe_salt["counter"]
        if scn_ion:
            return pred({**base, "products": ["Fe(SCN)3", _ion_text(an["formula"], an["charge"])], "already_ionic": True, "no_net_ionic": True, "product_states": {"Fe(SCN)3": "aq"}})
        by_salt = format_ionic(scn_salt["counter"], an)
        return pred({**base, "products": ["Fe(SCN)3", by_salt], "aqueous": True, "no_net_ionic": True, "product_states": {"Fe(SCN)3": "aq", by_salt: "aq"}})
    if fe_ion and scn_salt:
        cat = scn_salt["counter"]
        return pred({**base, "products": ["Fe(SCN)3", _ion_text(cat["formula"], cat["charge"])], "already_ionic": True, "no_net_ionic": True, "product_states": {"Fe(SCN)3": "aq"}})
    return None


@rule("complex_cyanide_silver")
def rule_complex_cyanide_silver(ctx):
    reactants, conditions = ctx["reactants"], ctx["conditions"]
    if len(reactants) != 2:
        return None
    silver = next((r for r in reactants if _is_ion_of(r, "Ag", 1) or _salt_with_ion(r, "Ag", 1)), None)
    if not silver:
        return None
    cyan = next((r for r in reactants if r is not silver and (_is_ion_of(r, "CN", -1) or _salt_with_ion(r, "CN", -1))), None)
    if not cyan:
        return None
    base = {
        "reaction_type": "complexation", "reaction_types": ["complexation", "coordination"],
        "confidence": "high",
        "explanation": "Silver(I) dissolves in excess cyanide as the stable linear dicyanoargentate(I) complex [Ag(CN)2]^- (the basis of cyanide leaching of silver and gold).",
        "rules": ["complex_cyanide_silver"], "conditions_text": conditions.get("text") or "excess CN-",
    }
    if _is_ion_of(silver, "Ag", 1) and _is_ion_of(cyan, "CN", -1):
        return pred({**base, "products": ["[Ag(CN)2]^-"], "already_ionic": True, "no_net_ionic": True, "product_states": {"[Ag(CN)2]^-": "aq"}})
    if not conditions.get("excess"):
        return None
    silver_salt = None if _is_ion_of(silver, "Ag", 1) else _salt_with_ion(silver, "Ag", 1)
    cyan_salt = None if _is_ion_of(cyan, "CN", -1) else _salt_with_ion(cyan, "CN", -1)
    if not silver_salt or not cyan_salt:
        return None
    cat = cyan_salt["counter"]
    complex_salt = format_ionic(cat, {"formula": "[Ag(CN)2]", "charge": -1, "polyatomic": True})
    by_salt = format_ionic(cat, silver_salt["counter"])
    return pred({
        **base,
        "products": [complex_salt, by_salt], "aqueous": True, "no_net_ionic": True,
        "product_states": {complex_salt: "aq", by_salt: "aq"},
        "confidence": "high",
    })


FERROCYANIDE_FORMULAS = ["K4[Fe(CN)6]", "Na4[Fe(CN)6]"]
FERRICYANIDE_FORMULAS = ["K3[Fe(CN)6]", "Na3[Fe(CN)6]"]


def _ferrocyanide_of(info: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    for f in FERROCYANIDE_FORMULAS:
        if _neutral_key(info, f):
            return {"cation": "K" if f.startswith("K") else "Na", "formula": f}
    return None


def _ferricyanide_of(info: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    for f in FERRICYANIDE_FORMULAS:
        if _neutral_key(info, f):
            return {"cation": "K" if f.startswith("K") else "Na", "formula": f}
    return None


@rule("complex_hexacyanoferrate")
def rule_complex_hexacyanoferrate(ctx):
    reactants, conditions = ctx["reactants"], ctx["conditions"]
    if len(reactants) != 2:
        return None
    ferro = next((r for r in reactants if _ferrocyanide_of(r)), None)
    ferri = None if ferro else next((r for r in reactants if _ferricyanide_of(r)), None)
    if not ferro and not ferri:
        return None
    source = ferro if ferro else ferri
    partner = next(r for r in reactants if r is not source)
    source_info = _ferrocyanide_of(source) if ferro else _ferricyanide_of(source)
    partner_fe3 = _salt_with_ion(partner, "Fe", 3)
    partner_fe2 = _salt_with_ion(partner, "Fe", 2)
    partner_cu2 = _salt_with_ion(partner, "Cu", 2)
    cation_ion = {"formula": "K", "charge": 1, "polyatomic": False} if source_info["cation"] == "K" else {"formula": "Na", "charge": 1, "polyatomic": False}
    if ferro and partner_fe3:
        prussian_blue = f"{source_info['cation']}Fe[Fe(CN)6]"
        by_salt = format_ionic(cation_ion, partner_fe3["counter"])
        return pred({
            "products": [prussian_blue, by_salt],
            "reaction_type": "complexation", "reaction_types": ["complexation", "coordination", "precipitation"],
            "confidence": "high",
            "explanation": "Iron(III) and hexacyanoferrate(II) form the insoluble deep-blue Prussian blue complex " + prussian_blue + ".",
            "rules": ["complex_hexacyanoferrate"], "conditions_text": conditions.get("text") or "",
            "product_states": {prussian_blue: "s", by_salt: "aq"}, "aqueous": True, "no_net_ionic": True,
        })
    if ferri and partner_fe2:
        turnbull = f"{source_info['cation']}Fe[Fe(CN)6]"
        by_salt = format_ionic(cation_ion, partner_fe2["counter"])
        return pred({
            "products": [turnbull, by_salt],
            "reaction_type": "complexation", "reaction_types": ["complexation", "coordination", "precipitation"],
            "confidence": "high",
            "explanation": "Iron(II) and hexacyanoferrate(III) form the insoluble deep-blue Turnbull's blue complex " + turnbull + " (the same mixed-valence solid as Prussian blue).",
            "rules": ["complex_hexacyanoferrate"], "conditions_text": conditions.get("text") or "",
            "product_states": {turnbull: "s", by_salt: "aq"}, "aqueous": True, "no_net_ionic": True,
        })
    if ferro and partner_cu2:
        copper_salt = format_ionic(cation_ion, partner_cu2["counter"])
        precipitate = "Cu2[Fe(CN)6]"
        return pred({
            "products": [precipitate, copper_salt],
            "reaction_type": "complexation", "reaction_types": ["complexation", "coordination", "precipitation"],
            "confidence": "high",
            "explanation": "Copper(II) and hexacyanoferrate(II) form the reddish-brown insoluble copper(II) hexacyanoferrate(II) " + precipitate + ".",
            "rules": ["complex_hexacyanoferrate"], "conditions_text": conditions.get("text") or "",
            "product_states": {precipitate: "s", copper_salt: "aq"}, "aqueous": True, "no_net_ionic": True,
        })
    return None


def _silver_halide_of(info: Dict[str, Any]) -> Optional[Dict[str, str]]:
    if _neutral_key(info, "AgCl"):
        return {"formula": "AgCl", "halide": "Cl", "symbol": "Cl"}
    if _neutral_key(info, "AgBr"):
        return {"formula": "AgBr", "halide": "Br", "symbol": "Br"}
    if _neutral_key(info, "AgI"):
        return {"formula": "AgI", "halide": "I", "symbol": "I"}
    return None


@rule("complex_silver_thiosulfate")
def rule_complex_silver_thiosulfate(ctx):
    reactants, conditions = ctx["reactants"], ctx["conditions"]
    if len(reactants) != 2:
        return None
    agx = next((r for r in reactants if _silver_halide_of(r)), None)
    if not agx:
        return None
    ag = _silver_halide_of(agx)
    if ag["symbol"] == "I":
        return None
    other = next(r for r in reactants if r is not agx)
    thio_ion = _is_ion_of(other, "S2O3", -2)
    thio_salt = _salt_with_ion(other, "S2O3", -2)
    if not thio_ion and not thio_salt:
        return None
    base = {
        "reaction_type": "complexation", "reaction_types": ["complexation", "coordination"],
        "confidence": "high",
        "explanation": f"Thiosulfate dissolves {ag['formula']} by forming the stable dithiosulfatoargentate(I) complex [Ag(S2O3)2]^3- (photographic fixing).",
        "rules": ["complex_silver_thiosulfate"], "conditions_text": conditions.get("text") or "",
    }
    if thio_ion:
        return pred({
            **base,
            "products": ["[Ag(S2O3)2]^3-", _ion_text(ag["symbol"], -1)],
            "already_ionic": True, "no_net_ionic": True,
            "product_states": {"[Ag(S2O3)2]^3-": "aq"},
        })
    cat = thio_salt["counter"]
    complex_salt = format_ionic(cat, {"formula": "[Ag(S2O3)2]", "charge": -3, "polyatomic": True})
    halide_salt = format_ionic(cat, {"formula": ag["symbol"], "charge": -1, "polyatomic": False})
    return pred({
        **base,
        "products": [complex_salt, halide_salt], "aqueous": True, "no_net_ionic": True,
        "product_states": {complex_salt: "aq", halide_salt: "aq"},
    })


@rule("no_reaction_silver_iodide")
def rule_no_reaction_silver_iodide(ctx):
    reactants, conditions = ctx["reactants"], ctx["conditions"]
    if len(reactants) != 2:
        return None
    agi = next((r for r in reactants if _neutral_key(r, "AgI")), None)
    if not agi:
        return None
    other = next(r for r in reactants if r is not agi)
    if other["isNH3"]:
        return no_reaction({
            "reaction_type": "complexation", "reaction_types": ["complexation", "coordination"],
            "confidence": "high",
            "explanation": "Silver iodide is insoluble in aqueous ammonia: its lattice energy is too high for ammonia to dissolve it as the diamminesilver(I) complex.",
            "rules": ["no_reaction_silver_iodide"], "reason_code": "silver_iodide_insoluble_in_ammonia",
        })
    if other["ionic"] and other["ionic"]["anion"]["formula"] == "S2O3" and other["ionic"]["anion"]["charge"] == -2:
        return no_reaction({
            "reaction_type": "complexation", "reaction_types": ["complexation", "coordination"],
            "confidence": "high",
            "explanation": "Silver iodide is too insoluble to dissolve in thiosulfate solution, unlike silver chloride and silver bromide.",
            "rules": ["no_reaction_silver_iodide"], "reason_code": "silver_iodide_insoluble_in_thiosulfate",
        })
    return None




# ===========================================================================
# Double replacement and acid–base rules
# ===========================================================================
GAS_PRODUCTS = {"CO2", "SO2", "H2S", "NH3", "Cl2", "O2", "NO2", "NO", "H2"}


@rule("double_replacement")
def rule_double_replacement(ctx):
    reactants, conditions = ctx["reactants"], ctx["conditions"]
    if len(reactants) != 2:
        return None
    a, b = reactants
    # Halate + halide mixtures react in acid; leave them to the halate rule.
    if any(_halate_of(r) for r in reactants) and any(_halide_of(r) for r in reactants):
        return None
    if any(_hypochlorite_of(r) for r in reactants) and any((_halide_of(r) or {}).get("formula") == "Br" for r in reactants):
        return cannot({
            "reason_code": "hypochlorite_bromide_conditions",
            "reason": "Hypochlorite oxidises bromide, but the product (hypobromite in alkali, bromine in acid) depends on the pH; specify acidic or basic conditions, otherwise products cannot be predicted reliably.",
            "reaction_type": "redox", "rules": ["double_replacement", "redox_hypochlorite_iodide"],
        })

    def is_reductant_species(r):
        if r["isIron2"] or r["isIodide"] or r["isOxalate"] or r["isSulfite"] or r["isH2O2"] or r["isTin2"] or r["isChloride"] or r["isBromide"]:
            return True
        if r["ionic"]:
            if r["ionic"]["cation"]["formula"] == "Fe" and r["ionic"]["cation"]["charge"] == 2:
                return True
            if r["ionic"]["anion"]["formula"] in ("I", "C2O4", "SO3", "Br"):
                return True
        return False

    has_oxidizer = any(
        r["isPermanganate"] or r["isDichromate"] or (r["ionic"] and r["ionic"]["anion"] and (
            (r["ionic"]["anion"]["formula"] == "MnO4" and r["ionic"]["anion"]["charge"] == -1) or
            (r["ionic"]["anion"]["formula"] == "Cr2O7" and r["ionic"]["anion"]["charge"] == -2)))
        for r in reactants)
    if has_oxidizer and not conditions.get("acidic") and not conditions.get("basic"):
        if any(is_reductant_species(r) for r in reactants):
            return cannot({
                "reason_code": "redox_needs_medium",
                "reason": "A permanganate/dichromate oxidises this reductant, but the reduction product (Mn2+/MnO2, Cr3+) depends on whether the medium is acidic or basic; specify the medium.",
                "reaction_type": "redox",
                "rules": ["double_replacement"],
            })
    pa = participant_of(a)
    pb = participant_of(b)
    if not pa or not pb:
        return None
    kinds = "+".join(sorted([pa["kind"], pb["kind"]]))
    if kinds in ("acid+acid", "base+base", "metal_oxide+metal_oxide"):
        return no_reaction({"reaction_type": "double_replacement", "confidence": "high", "explanation": "Two reactants of the same acid/base class do not undergo a double replacement reaction.", "rules": ["double_replacement"], "reason_code": "same_class"})
    if kinds == "base+metal_oxide":
        return no_reaction({"reaction_type": "double_replacement", "confidence": "high", "explanation": "Both a metal hydroxide and a metal oxide are basic; no double replacement occurs.", "rules": ["double_replacement"], "reason_code": "both_basic"})
    if kinds in ("acid+base", "acid+metal_oxide", "acid+salt", "base+salt", "salt+salt"):
        if kinds == "salt+salt":
            if a["sol"]["category"] in ("insoluble", "slightly_soluble") or b["sol"]["category"] in ("insoluble", "slightly_soluble"):
                return no_reaction({
                    "reaction_type": "double_replacement", "confidence": "medium",
                    "explanation": "At least one reactant salt is insoluble in water, so no aqueous double replacement reaction occurs.",
                    "rules": ["double_replacement"], "reason_code": "insoluble_reactant",
                })
        if kinds == "base+salt":
            if (a["base"] and not a["base"].get("molecular") and a["sol"]["category"] != "soluble") or (b["base"] and not b["base"].get("molecular") and b["sol"]["category"] != "soluble"):
                return no_reaction({
                    "reaction_type": "double_replacement", "confidence": "medium",
                    "explanation": "The metal hydroxide reactant is insoluble in water, so no aqueous double replacement reaction occurs.",
                    "rules": ["double_replacement"], "reason_code": "insoluble_reactant",
                })
        c1 = combine_ions(pa["cation"], pb["anion"])
        c2 = combine_ions(pb["cation"], pa["anion"])
        raw_products = list(c1["products"]) + list(c2["products"])

        def is_gas_formula(f):
            return f in ("CO2", "SO2", "H2S", "NH3")

        products = (
            [f for f in raw_products if f != "H2O" and not is_gas_formula(f)]
            + [f for f in raw_products if is_gas_formula(f)]
            + [f for f in raw_products if f == "H2O"]
        )
        drivers = list(c1.get("drivers") or []) + list(c2.get("drivers") or [])
        precipitates: List[str] = []
        slightly: List[str] = []
        salts: List[str] = []
        for f in products:
            if f in ("H2O", "CO2", "SO2", "H2S", "NH3", "Ag2O", "CrO3"):
                continue
            try:
                p = parse_formula(f)
            except ChemError:
                continue
            if p["charge"] != 0:
                continue
            sol = solubility(p)
            if sol["category"] == "insoluble":
                precipitates.append(f)
                drivers.append("precipitate")
            elif sol["category"] == "slightly_soluble":
                slightly.append(f)
                drivers.append("precipitate_slight")
            else:
                salts.append(f)
            acid_info = find_acid(f)
            if acid_info and not acid_info.get("strong"):
                drivers.append("weak_acid")
        unique_drivers = list(dict.fromkeys(drivers))
        if not unique_drivers:
            return no_reaction({
                "reaction_type": "double_replacement", "confidence": "high",
                "explanation": "All possible products are soluble strong electrolytes; the ions remain in solution as spectator ions, so no reaction occurs.",
                "rules": ["double_replacement"], "reason_code": "all_products_soluble",
            })
        reaction_type = "double_replacement"
        types = ["double_replacement"]
        if kinds in ("acid+base", "acid+metal_oxide"):
            reaction_type = "neutralisation"
            types.extend(["neutralisation", "acid_base"])
        elif kinds == "acid+salt" and "gas" in unique_drivers:
            reaction_type = "double_replacement"
            types.extend(["gas_evolution", "acid_base"])
        elif kinds == "base+salt":
            types.append("precipitation")
        elif kinds == "salt+salt":
            types.append("precipitation")
        elif "precipitate" in unique_drivers:
            types.append("precipitation")
        bits: List[str] = []
        if "water" in unique_drivers:
            bits.append("water is formed")
        if "gas" in unique_drivers:
            gas_names = []
            name_map = {"CO2": "carbon dioxide", "SO2": "sulfur dioxide", "H2S": "hydrogen sulfide", "NH3": "ammonia", "Cl2": "chlorine", "O2": "oxygen"}
            for f in products:
                if f in GAS_PRODUCTS and f in name_map:
                    gas_names.append(name_map[f])
            if gas_names:
                bits.append(f"{' and '.join(gas_names)} gas is evolved")
        if precipitates:
            bits.append(f"{' and '.join(precipitates)} precipitates")
        if slightly:
            bits.append(f"{' and '.join(slightly)} is/are only slightly soluble and may precipitate at higher concentration")
        if "weak_acid" in unique_drivers and not bits:
            bits.append("a weak acid (or weak electrolyte) is formed")
        if kinds == "acid+base" and not bits:
            bits.append("a salt and water are formed")
        if kinds == "acid+base":
            explanation = f"Acid–base neutralisation: H+ from the acid and OH− from the base form water, and the remaining ions form the salt" + (f" ({', '.join(precipitates)} is insoluble)" if precipitates else "") + "."
        elif kinds == "acid+metal_oxide":
            explanation = "An acid reacts with a basic metal oxide to form a salt and water."
        elif kinds == "base+salt":
            explanation = f"Hydroxide ions from the base combine with the metal cation of the salt; {'; '.join(bits)}."
        elif kinds == "acid+salt":
            explanation = f"An acid reacts with the salt; {'; '.join(bits)}."
        elif precipitates:
            explanation = f"Two soluble salts exchange ions; {' and '.join(precipitates)} is insoluble and precipitates, while the other ions remain in solution."
        else:
            explanation = f"Double replacement: {'; '.join(bits)}."
        confidence = "high"
        if slightly and not precipitates:
            confidence = "medium"
        if kinds == "acid+salt" and "weak_acid" in unique_drivers and not precipitates and "gas" not in unique_drivers:
            confidence = "medium"
        product_states: Dict[str, str] = {}
        for f in products:
            if f == "H2O":
                product_states[f] = "l"
            elif f in GAS_PRODUCTS:
                product_states[f] = "g"
            elif f in precipitates or f in slightly:
                product_states[f] = "s"
        return pred({
            "products": products, "reaction_type": reaction_type,
            "reaction_types": list(dict.fromkeys(types)),
            "confidence": confidence, "explanation": explanation, "rules": ["double_replacement"],
            "conditions_text": conditions.get("text") or "", "aqueous": True,
            "product_states": product_states,
            "notes": [f"{', '.join(slightly)} is sparingly soluble; it precipitates from concentrated solutions."] if slightly else [],
        })
    return None


# Acidic oxide + base → salt + water
@rule("acidic_oxide_base")
def rule_acidic_oxide_base(ctx):
    reactants, conditions = ctx["reactants"], ctx["conditions"]
    if len(reactants) != 2:
        return None
    oxide = next((r for r in reactants if r["nonmetalOxide"]), None)
    base = next((r for r in reactants if r["base"] and not r["base"].get("molecular")), None)
    if not oxide or not base:
        return None
    info = oxide["nonmetalOxide"]
    if not info or not info.get("anion"):
        return None
    if info.get("mixed"):
        return None
    cat = base["base"]["cation"]
    anion = {"formula": info["anion"]["formula"], "charge": info["anion"]["charge"], "polyatomic": True}
    note = ""
    if conditions.get("excess") and info["acid"] == "H2CO3" and cat["formula"] in ("Li", "Na", "K"):
        products = [format_ionic(cat, {"formula": "HCO3", "charge": -1, "polyatomic": True})]
        note = "With excess carbon dioxide the hydrogen carbonate (bicarbonate) is formed."
    else:
        products = [format_ionic(cat, anion), "H2O"]
    return pred({
        "products": products, "reaction_type": "neutralisation",
        "reaction_types": ["neutralisation", "acid_base", "double_replacement"],
        "confidence": "high",
        "explanation": f"The acidic oxide {info['name']} reacts with the base to form the salt {products[0]} and water." + (f" {note}" if note else ""),
        "rules": ["acidic_oxide_base"], "conditions_text": conditions.get("text") or "", "aqueous": True,
        "product_states": {"H2O": "l"},
    })


# Preparation of volatile acids from a non-volatile acid and a salt
@rule("prep_volatile_acid")
def rule_prep_volatile_acid(ctx):
    reactants, conditions = ctx["reactants"], ctx["conditions"]
    if len(reactants) != 2:
        return None
    acid = next((r for r in reactants if r["acid"] and r["acid"]["formula"] == "H2SO4"), None)
    salt = next((r for r in reactants if r["ionic"] and not r["acid"] and not r["base"] and r["ionic"]["anion"] and r["ionic"]["anion"]["formula"] in ("Cl", "NO3")), None)
    if not acid or not salt:
        return None
    if not (conditions.get("heat") or conditions.get("concentrated")):
        return None
    cat = salt["ionic"]["cation"]
    an = salt["ionic"]["anion"]
    bisulfate = format_ionic(cat, {"formula": "HSO4", "charge": -1, "polyatomic": True})
    volatile_acid = "HCl" if an["formula"] == "Cl" else "HNO3"
    return pred({
        "products": [bisulfate, volatile_acid], "reaction_type": "double_replacement",
        "reaction_types": ["double_replacement", "acid_base", "gas_evolution"],
        "confidence": "medium",
        "explanation": f"Non-volatile concentrated sulfuric acid displaces the volatile acid {volatile_acid} from {salt['formula']} on heating.",
        "rules": ["prep_volatile_acid"], "conditions_text": conditions.get("text") or "concentrated H2SO4, heat",
        "product_states": {volatile_acid: "g"},
    })


# ===========================================================================
# Redox rules
# ===========================================================================
OXIDIZER_HALVES = {
    "permanganate": {
        "id": "permanganate", "name": "MnO4^-", "color": "purple", "reducedElement": "Mn", "reducedCharge": 2,
        "acid": {"react": [["MnO4^-", 1], ["H^+", 8]], "prod": [["Mn^2+", 1], ["H2O", 4]], "e": 5},
        "base": {"react": [["MnO4^-", 1], ["H2O", 2]], "prod": [["MnO2", 1], ["OH^-", 4]], "e": 3},
        "acidHalf": "MnO4^- + 8H^+ + 5e^- → Mn^2+ + 4H2O",
        "baseHalf": "MnO4^- + 2H2O + 3e^- → MnO2 + 4OH^-",
    },
    "dichromate": {
        "id": "dichromate", "name": "Cr2O7^2-", "color": "orange", "reducedElement": "Cr", "reducedCharge": 3,
        "acid": {"react": [["Cr2O7^2-", 1], ["H^+", 14]], "prod": [["Cr^3+", 2], ["H2O", 7]], "e": 6},
        "base": None,
        "acidHalf": "Cr2O7^2- + 14H^+ + 6e^- → 2Cr^3+ + 7H2O",
        "baseHalf": None,
    },
}

REDUCTANT_HALVES = [
    {"id": "Fe2+", "test": lambda r: r["isIron2"], "name": "Fe^2+",
     "acid": {"react": [["Fe^2+", 1]], "prod": [["Fe^3+", 1]], "e": 1},
     "base": {"react": [["Fe^2+", 1]], "prod": [["Fe^3+", 1]], "e": 1},
     "halfAcid": "Fe^2+ → Fe^3+ + e^-", "halfBase": "Fe^2+ → Fe^3+ + e^-"},
    {"id": "C2O4^2-", "test": lambda r: r["isOxalate"] or r["key"] == formula_key("H2C2O4"), "name": "C2O4^2-",
     "acid": {"react": [["C2O4^2-", 1]], "prod": [["CO2", 2]], "e": 2},
     "base": {"react": [["C2O4^2-", 1]], "prod": [["CO2", 2]], "e": 2},
     "halfAcid": "C2O4^2- → 2CO2 + 2e^-", "halfBase": "C2O4^2- → 2CO2 + 2e^-",
     "acidAlt": {"test": lambda r: r["key"] == formula_key("H2C2O4"), "half": {"react": [["H2C2O4", 1]], "prod": [["CO2", 2], ["H^+", 2]], "e": 2}, "halfLabel": "H2C2O4 → 2CO2 + 2H^+ + 2e^-"}},
    {"id": "H2O2", "test": lambda r: r["isH2O2"], "name": "H2O2",
     "acid": {"react": [["H2O2", 1]], "prod": [["O2", 1], ["H^+", 2]], "e": 2},
     "base": {"react": [["H2O2", 1], ["OH^-", 2]], "prod": [["O2", 1], ["H2O", 2]], "e": 2},
     "halfAcid": "H2O2 → O2 + 2H^+ + 2e^-", "halfBase": "H2O2 + 2OH^- → O2 + 2H2O + 2e^-"},
    {"id": "I^-", "test": lambda r: r["isIodide"], "name": "I^-",
     "acid": {"react": [["I^-", 2]], "prod": [["I2", 1]], "e": 2},
     "base": {"react": [["I^-", 2]], "prod": [["I2", 1]], "e": 2},
     "halfAcid": "2I^- → I2 + 2e^-", "halfBase": "2I^- → I2 + 2e^-"},
    {"id": "SO3^2-", "test": lambda r: r["isSulfite"] or r["isHydrogenSulfite"], "name": "SO3^2-",
     "acid": {"react": [["SO3^2-", 1], ["H2O", 1]], "prod": [["SO4^2-", 1], ["H^+", 2]], "e": 2},
     "base": {"react": [["SO3^2-", 1], ["OH^-", 2]], "prod": [["SO4^2-", 1], ["H2O", 1]], "e": 2},
     "halfAcid": "SO3^2- + H2O → SO4^2- + 2H^+ + 2e^-", "halfBase": "SO3^2- + 2OH^- → SO4^2- + H2O + 2e^-"},
    {"id": "Sn2+", "test": lambda r: r["isTin2"], "name": "Sn^2+",
     "acid": {"react": [["Sn^2+", 1]], "prod": [["Sn^4+", 1]], "e": 2},
     "base": {"react": [["Sn^2+", 1]], "prod": [["Sn^4+", 1]], "e": 2},
     "halfAcid": "Sn^2+ → Sn^4+ + 2e^-", "halfBase": "Sn^2+ → Sn^4+ + 2e^-"},
    {"id": "Cl^-", "test": lambda r: r["isChloride"], "name": "Cl^-",
     "acid": {"react": [["Cl^-", 2]], "prod": [["Cl2", 1]], "e": 2},
     "base": None, "halfAcid": "2Cl^- → Cl2 + 2e^-", "halfBase": None},
    {"id": "Br^-", "test": lambda r: r["isBromide"], "name": "Br^-",
     "acid": {"react": [["Br^-", 2]], "prod": [["Br2", 1]], "e": 2},
     "base": None, "halfAcid": "2Br^- → Br2 + 2e^-", "halfBase": None},
]

OXIDIZER_TESTS = [
    {"id": "permanganate", "test": lambda r: r["isPermanganate"], "info": OXIDIZER_HALVES["permanganate"]},
    {"id": "dichromate", "test": lambda r: r["isDichromate"], "info": OXIDIZER_HALVES["dichromate"]},
]


def _add_term(table: Dict[str, int], formula: str, n: int) -> None:
    table[formula] = table.get(formula, 0) + n


def combine_halves(ox_half: Dict[str, Any], red_half: Dict[str, Any]) -> Dict[str, Any]:
    g = gcd(ox_half["e"], red_half["e"])
    m_ox = red_half["e"] // g
    m_red = ox_half["e"] // g
    left: Dict[str, int] = {}
    right: Dict[str, int] = {}
    for f, n in ox_half["react"]:
        _add_term(left, f, n * m_ox)
    for f, n in ox_half["prod"]:
        _add_term(right, f, n * m_ox)
    for f, n in red_half["react"]:
        _add_term(left, f, n * m_red)
    for f, n in red_half["prod"]:
        _add_term(right, f, n * m_red)
    for f in list(left.keys()):
        if f in right:
            c = min(left[f], right[f])
            left[f] -= c
            right[f] -= c
    gg = 0
    for v in list(left.values()) + list(right.values()):
        gg = gcd(gg, v)
    divide = (lambda x: x // gg if gg > 1 else x)

    def clean(m: Dict[str, int]) -> List[Dict[str, Any]]:
        return [{"formula": f, "coeff": divide(n)} for f, n in m.items() if n > 0]

    product_list = clean(right)
    ordered_products = [t for t in product_list if t["formula"] != "H2O"] + [t for t in product_list if t["formula"] == "H2O"]
    return {"reactants": clean(left), "products": ordered_products}


@rule("redox_ionic_permanganate_dichromate")
def rule_redox_ionic_permanganate_dichromate(ctx):
    reactants, conditions = ctx["reactants"], ctx["conditions"]
    oxidizer = next((r for r in reactants if any(o["test"](r) for o in OXIDIZER_TESTS)), None)
    if not oxidizer:
        return None
    ox_def = next(o for o in OXIDIZER_TESTS if o["test"](oxidizer))
    ox_info = ox_def["info"]
    reductant_infos = [r for r in reactants if any(x["test"](r) for x in REDUCTANT_HALVES)]
    if not reductant_infos:
        return None
    if len(reductant_infos) > 1:
        return cannot({
            "reason_code": "competing_reductants",
            "reason": f"More than one reductant ({', '.join(r['formula'] for r in reductant_infos)}) is present; the product distribution depends on relative rates and concentrations, so it cannot be predicted reliably.",
            "reaction_type": "redox", "rules": ["redox_ionic_permanganate_dichromate"],
        })
    red_info = reductant_infos[0]
    red_def = next(x for x in REDUCTANT_HALVES if x["test"](red_info))
    has_h = any(r["isHydrogenIon"] for r in reactants)
    has_oh = any(r["isHydroxideIon"] for r in reactants)
    if has_h and has_oh:
        return cannot({"reason_code": "mixed_medium", "reason": "Both H+ and OH- are present; the medium is ambiguous, so the redox products cannot be predicted reliably.", "reaction_type": "redox", "rules": ["redox_ionic_permanganate_dichromate"]})
    basic = (not has_h) and (has_oh or conditions.get("basic"))
    if basic and not ox_info["base"]:
        return cannot({"reason_code": "basic_dichromate_unsupported", "reason": "Dichromate reductions in basic solution are not covered by the built-in rules; specify an acidic medium or write the half-reactions explicitly.", "reaction_type": "redox", "rules": ["redox_ionic_permanganate_dichromate"]})
    for r in reactants:
        if r is oxidizer or r is red_info:
            continue
        if r["isHydrogenIon"] or r["isHydroxideIon"] or r["isWater"]:
            continue
        return None
    ox_half = ox_info["base"] if basic else ox_info["acid"]
    red_half = red_def["base"] if basic else red_def["acid"]
    if not red_half:
        return cannot({"reason_code": "basic_halide_unsupported", "reason": f"Oxidation of {red_def['name']} by {ox_info['name']} in basic solution is not covered by the built-in rules; specify an acidic medium.", "reaction_type": "redox", "rules": ["redox_ionic_permanganate_dichromate"]})
    using_acid_alt = (not basic) and red_def.get("acidAlt") and red_def["acidAlt"]["test"](red_info)
    if using_acid_alt:
        red_half = red_def["acidAlt"]["half"]
    terms = combine_halves(ox_half, red_half)
    confidence = "high" if (has_h or has_oh or conditions.get("acidic") or conditions.get("basic")) else "medium"
    notes = []
    if not has_h and not basic:
        notes.append("No H+ was supplied; an acidic medium is assumed and H+ is added on the left.")
    if basic and not has_oh:
        notes.append("A basic medium is assumed; OH- is added where needed.")
    product_states: Dict[str, str] = {}
    for t in terms["products"]:
        if t["formula"] == "MnO2":
            product_states["MnO2"] = "s"
        if t["formula"] == "I2":
            product_states["I2"] = "s"
        if t["formula"] == "Cl2":
            product_states["Cl2"] = "g"
        if t["formula"] == "Br2":
            product_states["Br2"] = "l"
        if t["formula"] == "CO2":
            product_states["CO2"] = "g"
        if t["formula"] == "O2":
            product_states["O2"] = "g"
    red_half_label = red_def["halfBase"] if basic else (red_def["acidAlt"]["halfLabel"] if using_acid_alt else red_def["halfAcid"])
    half_reactions = [h for h in [ox_info["baseHalf"] if basic else ox_info["acidHalf"], red_half_label] if h]
    reduced_label = "MnO2" if basic else ("Mn^2+" if ox_def["id"] == "permanganate" else "Cr^3+")
    return pred({
        "products": [t["formula"] for t in terms["products"]],
        "terms": {"reactants": terms["reactants"], "products": terms["products"]},
        "reaction_type": "redox", "reaction_types": ["redox", "oxidation_reduction"],
        "confidence": confidence,
        "explanation": f"{ox_info['name']} ({ox_info['color']} in solution) is reduced to {reduced_label} while {red_def['name']} is oxidised in {'basic' if basic else 'acidic'} solution; the half-reactions are combined by equalising electrons, with H+/OH- and H2O balancing oxygen and hydrogen.",
        "rules": ["redox_ionic_permanganate_dichromate"],
        "conditions_text": conditions.get("text") or ("basic" if basic else "acidic"),
        "product_states": product_states,
        "already_ionic": True,
        "half_reactions": half_reactions,
        "notes": notes,
    })


H2O2_OX_HALF = {
    "name": "H2O2", "color": "colourless",
    "acid": {"react": [["H2O2", 1], ["H^+", 2]], "prod": [["H2O", 2]], "e": 2},
    "base": {"react": [["H2O2", 1]], "prod": [["OH^-", 2]], "e": 2},
    "acidHalf": "H2O2 + 2H^+ + 2e^- → 2H2O",
    "baseHalf": "H2O2 + 2e^- → 2OH^-",
}


@rule("redox_ionic_peroxide")
def rule_redox_ionic_peroxide(ctx):
    reactants, conditions = ctx["reactants"], ctx["conditions"]
    h2o2 = next((r for r in reactants if r["isH2O2"]), None)
    if not h2o2:
        return None
    red_infos = [r for r in reactants if r["isIron2"] or r["isIodide"]]
    if not red_infos:
        return None
    if len(red_infos) > 1:
        return cannot({"reason_code": "competing_reductants", "reason": "More than one reductant is present with hydrogen peroxide; the product distribution cannot be predicted reliably.", "reaction_type": "redox", "rules": ["redox_ionic_peroxide"]})
    red_info = red_infos[0]
    red_def = next(x for x in REDUCTANT_HALVES if x["test"](red_info))
    has_h = any(r["isHydrogenIon"] for r in reactants)
    has_oh = any(r["isHydroxideIon"] for r in reactants)
    basic = (not has_h) and (has_oh or conditions.get("basic"))
    ox_half = H2O2_OX_HALF["base"] if basic else H2O2_OX_HALF["acid"]
    red_half = red_def["base"] if basic else red_def["acid"]
    if not red_half:
        return cannot({"reason_code": "basic_halide_unsupported", "reason": f"Oxidation of {red_def['name']} by hydrogen peroxide in basic solution is not covered by the built-in rules.", "reaction_type": "redox", "rules": ["redox_ionic_peroxide"]})
    terms = combine_halves(ox_half, red_half)
    for r in reactants:
        if r is h2o2 or r is red_info:
            continue
        if r["isHydrogenIon"] or r["isHydroxideIon"] or r["isWater"]:
            continue
        return None
    product_states: Dict[str, str] = {}
    for t in terms["products"]:
        if t["formula"] == "I2":
            product_states["I2"] = "s"
    notes = []
    if not has_h and not basic:
        notes.append("No H+ was supplied; an acidic medium is assumed and H+ is added on the left.")
    return pred({
        "products": [t["formula"] for t in terms["products"]],
        "terms": {"reactants": terms["reactants"], "products": terms["products"]},
        "reaction_type": "redox", "reaction_types": ["redox", "oxidation_reduction"],
        "confidence": "high" if (has_h or has_oh or conditions.get("acidic") or conditions.get("basic")) else "medium",
        "explanation": f"Hydrogen peroxide is reduced to water (or OH- in base) while {red_def['name']} is oxidised.",
        "rules": ["redox_ionic_peroxide"], "conditions_text": conditions.get("text") or ("basic" if basic else "acidic"),
        "product_states": product_states, "already_ionic": True, "notes": notes,
    })


def _molecular_redox(ctx: Dict[str, Any], cfg: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    reactants, conditions = ctx["reactants"], ctx["conditions"]
    acid = next((r for r in reactants if r["acid"]), None)
    if not acid:
        return None
    if acid["acid"]["formula"] not in cfg["acidFormulas"]:
        return None
    oxidizer = next((r for r in reactants if r["key"] in cfg["oxidizerFormulas"]), None)
    if not oxidizer or not oxidizer["ionic"]:
        return None
    partner_anion = {"formula": acid["acid"]["anion"], "charge": acid["acid"]["anion_charge"], "polyatomic": not is_element_symbol(acid["acid"]["anion"])}
    red_candidates: List[Dict[str, Any]] = []
    for r in reactants:
        if r is acid or r is oxidizer:
            continue
        if r["isH2O2"]:
            red_candidates.append({"kind": "H2O2", "info": r})
            continue
        if r["ionic"]:
            cat = r["ionic"]["cation"]
            an = r["ionic"]["anion"]
            if cat["formula"] == "Fe" and cat["charge"] == 2:
                red_candidates.append({"kind": "Fe2+", "info": r})
                continue
            if an["formula"] == "I" and an["charge"] == -1:
                red_candidates.append({"kind": "I-", "info": r})
                continue
            if an["formula"] == "C2O4" and an["charge"] == -2:
                red_candidates.append({"kind": "C2O4", "info": r})
                continue
            if an["formula"] == "SO3" and an["charge"] == -2:
                red_candidates.append({"kind": "SO3", "info": r})
                continue
            if an["formula"] == "Br" and an["charge"] == -1:
                red_candidates.append({"kind": "Br-", "info": r})
                continue
            return None
        return None
    acid_as_reductant = None
    if not red_candidates:
        if acid["acid"]["formula"] == "HCl":
            acid_as_reductant = "Cl-"
        elif acid["acid"]["formula"] == "HBr":
            acid_as_reductant = "Br-"
        else:
            return None
    elif len(red_candidates) > 1:
        return cannot({"reason_code": "competing_reductants", "reason": "More than one reductant is present; the product distribution cannot be predicted reliably.", "reaction_type": "redox", "rules": [cfg["ruleId"]]})
    ox_info = OXIDIZER_HALVES[cfg["oxidizerHalf"]]
    if acid_as_reductant:
        want = "Cl^-" if acid_as_reductant == "Cl-" else "Br^-"
        red_def = next(x for x in REDUCTANT_HALVES if x["id"] == want)
    else:
        want = {"Fe2+": "Fe2+", "H2O2": "H2O2", "I-": "I^-", "C2O4": "C2O4^2-", "SO3": "SO3^2-", "Br-": "Br^-"}[red_candidates[0]["kind"]]
        red_def = next(x for x in REDUCTANT_HALVES if x["id"] == want)
    terms = combine_halves(ox_info["acid"], red_def["acid"])
    ion_left = {t["formula"]: Fraction(t["coeff"]) for t in terms["reactants"]}
    ion_right = {t["formula"]: Fraction(t["coeff"]) for t in terms["products"]}
    react_coef: Dict[str, Fraction] = {}
    prod_coef: Dict[str, Fraction] = {}

    def add_coeff(table: Dict[str, Fraction], formula: str, frac: Fraction) -> None:
        if not frac or frac == 0:
            return
        table[formula] = table.get(formula, Fraction(0)) + frac

    ox_coeff = ion_left.get(cfg["oxidizerIon"], Fraction(0))
    if ox_coeff == 0:
        return None
    add_coeff(react_coef, oxidizer["formula"], ox_coeff)
    h_coeff = ion_left.get("H^+", Fraction(0))
    if h_coeff != 0:
        add_coeff(react_coef, acid["formula"], h_coeff / Fraction(acid["acid"]["h_count"]))
    if not acid_as_reductant:
        rc = red_candidates[0]
        red_reactant_formula = rc["info"]["formula"]
        ion_f = {"Fe2+": "Fe^2+", "H2O2": "H2O2", "I-": "I^-", "C2O4": "C2O4^2-", "SO3": "SO3^2-", "Br-": "Br^-"}[rc["kind"]]
        c = ion_left.get(ion_f, Fraction(0))
        if c == 0:
            return None
        add_coeff(react_coef, red_reactant_formula, c)

    def salt_from_cation(cation: Dict[str, Any], ion_coeff: Fraction) -> None:
        salt = format_ionic(cation, partner_anion)
        n_cat = ionic_counts(cation["charge"], partner_anion["charge"])["cation_count"]
        add_coeff(prod_coef, salt, ion_coeff / Fraction(n_cat))

    red_ion_coeff = ion_right.get(cfg["reducedIonLabel"], Fraction(0))
    if red_ion_coeff == 0:
        return None
    salt_from_cation({"formula": cfg["reducedIon"]["element"], "charge": cfg["reducedIon"]["charge"], "polyatomic": False, "element": cfg["reducedIon"]["element"]}, red_ion_coeff)
    if not acid_as_reductant and red_candidates[0]["kind"] == "Fe2+":
        fe3 = ion_right.get("Fe^3+", Fraction(0))
        if fe3 == 0:
            return None
        salt_from_cation({"formula": "Fe", "charge": 3, "polyatomic": False, "element": "Fe"}, fe3)
    ox_cation = oxidizer["ionic"]["cation"]
    ox_cat_total = ox_coeff * Fraction(oxidizer["ionic"]["cation_count"])
    salt_from_cation(ox_cation, ox_cat_total)
    if not acid_as_reductant:
        rc = red_candidates[0]
        if rc["kind"] in ("I-", "C2O4", "SO3", "Br-"):
            cat = rc["info"]["ionic"]["cation"]
            cat_count = rc["info"]["ionic"]["cation_count"]
            ion_f = {"I-": "I^-", "C2O4": "C2O4^2-", "SO3": "SO3^2-", "Br-": "Br^-"}[rc["kind"]]
            salt_from_cation(cat, ion_left[ion_f] * Fraction(cat_count))
    for f in ["CO2", "I2", "Cl2", "Br2", "O2", "H2O"]:
        c = ion_right.get(f)
        if c:
            add_coeff(prod_coef, f, c)
    L = 1
    for v in list(react_coef.values()) + list(prod_coef.values()):
        L = L // gcd(L, v.denominator) * v.denominator
    r_int = {f: int(v * L) for f, v in react_coef.items()}
    p_int = {f: int(v * L) for f, v in prod_coef.items()}
    g = 0
    for v in list(r_int.values()) + list(p_int.values()):
        g = gcd(g, abs(v))
    if g > 1:
        r_int = {k: v // g for k, v in r_int.items()}
        p_int = {k: v // g for k, v in p_int.items()}
    r_terms = [{"formula": f, "coeff": c} for f, c in r_int.items() if c > 0]
    p_terms = [{"formula": f, "coeff": c} for f, c in p_int.items() if c > 0]
    totals: Dict[str, int] = {}
    charge_total = 0
    all_terms = [dict(t, sign=-1) for t in r_terms] + [dict(t, sign=1) for t in p_terms]
    for t in all_terms:
        p = parse_formula(t["formula"])
        for el, cnt in p["elements"].items():
            totals[el] = totals.get(el, 0) + t["sign"] * t["coeff"] * cnt
        charge_total += t["sign"] * t["coeff"] * p["charge"]
    if not all(v == 0 for v in totals.values()) or charge_total != 0:
        return None
    products = [t["formula"] for t in p_terms]
    product_states: Dict[str, str] = {}
    for p in products:
        if p == "I2":
            product_states["I2"] = "s"
        if p == "Br2":
            product_states["Br2"] = "l"
        if p == "Cl2":
            product_states["Cl2"] = "g"
        if p == "CO2":
            product_states["CO2"] = "g"
        if p == "O2":
            product_states["O2"] = "g"
        if p == "H2O":
            product_states["H2O"] = "l"
    return pred({
        "products": products,
        "terms": {"reactants": r_terms, "products": p_terms},
        "reaction_type": "redox", "reaction_types": ["redox", "oxidation_reduction"],
        "confidence": "high",
        "explanation": f"In acidic solution {oxidizer['formula']} is reduced and the reductant is oxidised; {acid['acid']['name']} supplies H+ and the spectator anion pairs with the product cations to give {', '.join(p for p in products if p != 'H2O')} and water.",
        "rules": [cfg["ruleId"]],
        "conditions_text": conditions.get("text") or "acidic",
        "product_states": product_states,
        "aqueous": True,
    })


@rule("redox_molecular_permanganate")
def rule_redox_molecular_permanganate(ctx):
    return _molecular_redox(ctx, {
        "ruleId": "redox_molecular_permanganate",
        "oxidizerFormulas": [formula_key("KMnO4"), formula_key("NaMnO4")],
        "oxidizerHalf": "permanganate",
        "oxidizerIon": "MnO4^-",
        "reducedIon": {"element": "Mn", "charge": 2},
        "reducedIonLabel": "Mn^2+",
        "acidFormulas": ["H2SO4", "HCl", "HNO3"],
    })


@rule("redox_molecular_dichromate")
def rule_redox_molecular_dichromate(ctx):
    return _molecular_redox(ctx, {
        "ruleId": "redox_molecular_dichromate",
        "oxidizerFormulas": [formula_key("K2Cr2O7"), formula_key("Na2Cr2O7")],
        "oxidizerHalf": "dichromate",
        "oxidizerIon": "Cr2O7^2-",
        "reducedIon": {"element": "Cr", "charge": 3},
        "reducedIonLabel": "Cr^3+",
        "acidFormulas": ["H2SO4", "HCl", "HNO3"],
    })


# Halogen + iron(II) chloride/other Fe(II) → Fe(III)
@rule("redox_halogen_iron2")
def rule_redox_halogen_iron2(ctx):
    reactants, conditions = ctx["reactants"], ctx["conditions"]
    if len(reactants) != 2:
        return None
    halogen = next((r for r in reactants if r["isHalogen2"]), None)
    fe = next((r for r in reactants if r["key"] in (formula_key("FeCl2"), formula_key("FeSO4"), formula_key("FeBr2"), formula_key("FeI2"))), None)
    if not halogen or not fe:
        return None
    if _formula_from_elements(halogen["elements"]) not in ("Cl2", "Br2"):
        return None
    x_sym = halogen_symbol(_formula_from_elements(halogen["elements"]))
    if fe["ionic"]["anion"]["formula"] == x_sym:
        ic = fe["ionic"]
        fe3 = {"formula": "Fe", "charge": 3, "polyatomic": False}
        product = format_ionic(fe3, {"formula": ic["anion"]["formula"], "charge": ic["anion"]["charge"], "polyatomic": False})
        return pred({"products": [product], "reaction_type": "redox", "reaction_types": ["redox", "synthesis"], "confidence": "high", "explanation": f"{_formula_from_elements(halogen['elements'])} oxidises Fe(II) to Fe(III), forming {product}.", "rules": ["redox_halogen_iron2"], "conditions_text": conditions.get("text") or ""})
    return None


@rule("redox_halogen_alkali")
def rule_redox_halogen_alkali(ctx):
    reactants, conditions = ctx["reactants"], ctx["conditions"]
    if len(reactants) != 2:
        return None
    halogen = next((r for r in reactants if r["isHalogen2"] and _formula_from_elements(r["elements"]) in ("Cl2", "Br2")), None)
    base = next((r for r in reactants if r["base"] and not r["base"].get("molecular") and r["base"]["cation"]["formula"] in ("Li", "Na", "K")), None)
    if not halogen or not base:
        return None
    x = halogen_symbol(_formula_from_elements(halogen["elements"]))
    cat = base["base"]["cation"]
    halide = format_ionic(cat, {"formula": x, "charge": -1, "polyatomic": False})
    hypohalite = format_ionic(cat, {"formula": f"{x}O", "charge": -1, "polyatomic": True})
    halate = format_ionic(cat, {"formula": f"{x}O3", "charge": -1, "polyatomic": True})
    if conditions.get("hot") or conditions.get("concentrated"):
        return pred({"products": [halide, halate, "H2O"], "reaction_type": "redox", "reaction_types": ["redox", "disproportionation"], "confidence": "high", "explanation": f"Hot concentrated alkali disproportionates {x}2 into {halide} and {halate}.", "rules": ["redox_halogen_alkali"], "conditions_text": conditions.get("text") or "hot, concentrated", "aqueous": True})
    return pred({"products": [halide, hypohalite, "H2O"], "reaction_type": "redox", "reaction_types": ["redox", "disproportionation"], "confidence": "high", "explanation": f"Cold dilute alkali disproportionates {x}2 into {halide} and the hypohalite {hypohalite}.", "rules": ["redox_halogen_alkali"], "conditions_text": conditions.get("text") or "cold, dilute", "aqueous": True})


@rule("redox_no2_alkali")
def rule_redox_no2_alkali(ctx):
    reactants, conditions = ctx["reactants"], ctx["conditions"]
    if len(reactants) != 2:
        return None
    no2 = next((r for r in reactants if r["isNO2"]), None)
    base = next((r for r in reactants if r["base"] and not r["base"].get("molecular") and r["base"]["cation"]["formula"] in ("Li", "Na", "K")), None)
    if not no2 or not base:
        return None
    cat = base["base"]["cation"]
    nitrate = format_ionic(cat, {"formula": "NO3", "charge": -1, "polyatomic": True})
    nitrite = format_ionic(cat, {"formula": "NO2", "charge": -1, "polyatomic": True})
    return pred({"products": [nitrate, nitrite, "H2O"], "reaction_type": "redox", "reaction_types": ["redox", "disproportionation"], "confidence": "high", "explanation": "Nitrogen dioxide disproportionates in alkali to the nitrate and nitrite.", "rules": ["redox_no2_alkali"], "conditions_text": conditions.get("text") or "", "aqueous": True})


@rule("redox_chlorine_water")
def rule_redox_chlorine_water(ctx):
    reactants, conditions = ctx["reactants"], ctx["conditions"]
    if len(reactants) != 2:
        return None
    cl2 = next((r for r in reactants if r["key"] == K["Cl2"]), None)
    water = next((r for r in reactants if r["isWater"]), None)
    if not cl2 or not water:
        return None
    return pred({"products": ["HCl", "HClO"], "reaction_type": "redox", "reaction_types": ["redox", "disproportionation"], "confidence": "medium", "explanation": "Chlorine dissolves in water and disproportionates partly to hydrochloric acid and hypochlorous acid (chlorine water); the equilibrium strongly favours Cl2.", "rules": ["redox_chlorine_water"], "conditions_text": conditions.get("text") or "", "arrow_kind": "equilibrium"})


@rule("redox_so2_h2o2")
def rule_redox_so2_h2o2(ctx):
    reactants, conditions = ctx["reactants"], ctx["conditions"]
    if len(reactants) != 2:
        return None
    so2 = next((r for r in reactants if r["isSO2"]), None)
    h2o2 = next((r for r in reactants if r["isH2O2"]), None)
    if not so2 or not h2o2:
        return None
    return pred({"products": ["H2SO4"], "reaction_type": "redox", "reaction_types": ["redox", "oxidation", "synthesis"], "confidence": "high", "explanation": "Hydrogen peroxide oxidises sulfur dioxide to sulfuric acid.", "rules": ["redox_so2_h2o2"], "conditions_text": conditions.get("text") or ""})


@rule("redox_peroxide_water_co2")
def rule_redox_peroxide_water_co2(ctx):
    reactants, conditions = ctx["reactants"], ctx["conditions"]
    if len(reactants) != 2:
        return None
    peroxide = next((r for r in reactants if r["ionic"] and r["ionic"]["anion"] and r["ionic"]["anion"]["formula"] == "O2" and r["ionic"]["anion"]["charge"] == -2 and r["ionic"]["cation"]["formula"] in ("Na", "K", "Li")), None)
    if not peroxide:
        return None
    water = next((r for r in reactants if r["isWater"]), None)
    co2 = next((r for r in reactants if r["key"] == K["CO2"]), None)
    cat = peroxide["ionic"]["cation"]
    if water:
        hyd = hydroxide_of(cat["formula"], cat["charge"])
        return pred({"products": [hyd, "O2"], "reaction_type": "redox", "reaction_types": ["redox", "hydrolysis"], "confidence": "high", "explanation": "Sodium/potassium peroxide reacts with water to form the hydroxide and oxygen.", "rules": ["redox_peroxide_water_co2"], "conditions_text": conditions.get("text") or "", "aqueous": True})
    if co2:
        carb = format_ionic(cat, {"formula": "CO3", "charge": -2, "polyatomic": True})
        return pred({"products": [carb, "O2"], "reaction_type": "redox", "reaction_types": ["redox"], "confidence": "high", "explanation": "Alkali metal peroxides react with carbon dioxide to form the carbonate and oxygen (used in self-contained breathing apparatus).", "rules": ["redox_peroxide_water_co2"], "conditions_text": conditions.get("text") or ""})
    return None


@rule("redox_mg_co2")
def rule_redox_mg_co2(ctx):
    reactants, conditions = ctx["reactants"], ctx["conditions"]
    if len(reactants) != 2:
        return None
    mg = next((r for r in reactants if r["key"] == formula_key("Mg") and r["atom"]), None)
    co2 = next((r for r in reactants if r["key"] == K["CO2"]), None)
    if not mg or not co2:
        return None
    return pred({"products": ["MgO", "C"], "reaction_type": "redox", "reaction_types": ["redox", "single_replacement"], "confidence": "high", "explanation": "Burning magnesium continues to burn in carbon dioxide, reducing it to carbon and forming magnesium oxide.", "rules": ["redox_mg_co2"], "conditions_text": conditions.get("text") or "ignition"})


@rule("redox_halogen_metal_halide_iron")
def rule_redox_halogen_metal_halide_iron(ctx):
    reactants, conditions = ctx["reactants"], ctx["conditions"]
    if len(reactants) != 2:
        return None
    cl2 = next((r for r in reactants if r["key"] == K["Cl2"]), None)
    fe = next((r for r in reactants if r["key"] == K["FeCl2"]), None)
    if not cl2 or not fe:
        return None
    return pred({"products": ["FeCl3"], "reaction_type": "redox", "reaction_types": ["redox", "synthesis"], "confidence": "high", "explanation": "Chlorine oxidises iron(II) chloride to iron(III) chloride.", "rules": ["redox_halogen_metal_halide_iron"], "conditions_text": conditions.get("text") or ""})


@rule("redox_co2_carbon")
def rule_redox_co2_carbon(ctx):
    reactants, conditions = ctx["reactants"], ctx["conditions"]
    if len(reactants) != 2:
        return None
    co2 = next((r for r in reactants if r["key"] == K["CO2"]), None)
    c = next((r for r in reactants if r["key"] == K["C"]), None)
    if not co2 or not c:
        return None
    return pred({"products": ["CO"], "reaction_type": "redox", "reaction_types": ["redox"], "confidence": "high", "explanation": "Carbon dioxide is reduced by carbon at high temperature to carbon monoxide (Boudouard equilibrium).", "rules": ["redox_co2_carbon"], "conditions_text": conditions.get("text") or "heat", "arrow_kind": "equilibrium"})


# ===========================================================================
# Explicit cannot-predict classification
# ===========================================================================
def _is_organic_species(info: Dict[str, Any]) -> bool:
    if not info or info.get("charge") != 0:
        return False
    els = info.get("elements") or {}
    if not els.get("C"):
        return False
    if not els.get("H") and not els.get("Cl") and not els.get("Br"):
        return False
    key = formula_key(info.get("formula"))
    inorganic = ["H2CO3", "HCN"]
    return not any(formula_key(f) == key for f in inorganic)


def _is_ligand_species(info: Dict[str, Any]) -> bool:
    if not info:
        return False
    if info.get("isNH3"):
        return True
    if _is_ion_of(info, "CN", -1) or _is_ion_of(info, "SCN", -1):
        return True
    if info.get("ionic") and info["ionic"]["anion"]["formula"] in ("CN", "SCN") and info["ionic"]["anion"]["charge"] == -1:
        return True
    if info.get("key") == formula_key("C10H16N2O8"):
        return True
    return False


def _is_oxidizer_species(info: Dict[str, Any]) -> bool:
    if not info:
        return False
    if info.get("isPermanganate") or info.get("isDichromate") or info.get("isH2O2") or info.get("isNO2"):
        return True
    if _is_ion_of(info, "ClO", -1) or _is_ion_of(info, "ClO3", -1) or _is_ion_of(info, "BrO3", -1) or _is_ion_of(info, "IO3", -1) or _is_ion_of(info, "Cr2O7", -2):
        return True
    if info.get("ionic") and info["ionic"].get("anion"):
        a = info["ionic"]["anion"]
        if a["charge"] == -1 and a["formula"] in ("ClO", "ClO3", "BrO3", "IO3", "MnO4"):
            return True
        if a["charge"] == -2 and a["formula"] in ("Cr2O7", "CrO4"):
            return True
    if info.get("isHalogen2"):
        return True
    return False


def _is_reductant_species(info: Dict[str, Any]) -> bool:
    if not info:
        return False
    if info.get("isIron2") or info.get("isIodide") or info.get("isBromide") or info.get("isChloride") or info.get("isOxalate") or info.get("isSulfite") or info.get("isHydrogenSulfite") or info.get("isSulfide") or info.get("isH2O2") or info.get("isTin2"):
        return True
    if _is_ion_of(info, "I", -1) or _is_ion_of(info, "Br", -1) or _is_ion_of(info, "Cl", -1) or _is_ion_of(info, "S", -2) or _is_ion_of(info, "SO3", -2) or _is_ion_of(info, "S2O3", -2) or _is_ion_of(info, "NO2", -1) or _is_ion_of(info, "C2O4", -2) or _is_ion_of(info, "Fe", 2) or _is_ion_of(info, "Sn", 2):
        return True
    if info.get("ionic") and info["ionic"].get("anion"):
        a = info["ionic"]["anion"]
        if a["charge"] == -1 and a["formula"] in ("I", "Br", "Cl", "NO2"):
            return True
        if a["charge"] == -2 and a["formula"] in ("S", "SO3", "S2O3", "C2O4"):
            return True
    if info.get("ionic") and info["ionic"].get("cation") and info["ionic"]["cation"]["formula"] == "Fe" and info["ionic"]["cation"]["charge"] == 2:
        return True
    if info.get("acid") and info["acid"].get("formula") in ("H2S", "H2SO3", "HI", "HBr"):
        return True
    if info.get("key") == K["H2S"]:
        return True
    return False


@rule("cannot_classify")
def rule_cannot_classify(ctx):
    reactants, conditions = ctx["reactants"], ctx["conditions"]
    if len(reactants) > 3:
        return cannot({
            "reason_code": "too_many_reactants",
            "reason": f"{len(reactants)} reactants were supplied; the built-in rules combine at most three species at a time, so products cannot be predicted reliably.",
            "rules": [],
        })
    if len(reactants) == 3:
        return cannot({
            "reason_code": "no_matching_rule",
            "reason": f"No built-in reaction rule matches the three-component mixture {' + '.join(r['formula'] for r in reactants)}. Products cannot be predicted reliably; write the products explicitly to balance the equation.",
            "rules": [],
        })
    if len(reactants) == 1:
        r = reactants[0]
        if r["isWater"]:
            return None
        return cannot({
            "reason_code": "no_decomposition_rule",
            "reason": f"No decomposition rule matches {r['formula']} under these conditions; products cannot be predicted reliably. Add a second reactant (for combustion or synthesis) or specify heat, electrolysis or a catalyst.",
            "rules": [],
        })
    organic = [r for r in reactants if _is_organic_species(r)]
    if organic:
        return cannot({
            "reason_code": "organic_reaction_unsupported",
            "reason": f"Reactions of organic compounds ({', '.join(r['formula'] for r in organic)}) other than complete or limited combustion are not covered by the built-in rules; products cannot be predicted reliably.",
            "rules": [],
        })
    ligands = [r for r in reactants if _is_ligand_species(r)]
    if ligands:
        metal = next((r for r in reactants if not _is_ligand_species(r)), None)
        if metal:
            return cannot({
                "reason_code": "coordination_unsupported",
                "reason": f"Coordination chemistry of {metal['formula']} with the ligand {ligands[0]['formula']} is not covered by the built-in rules; products cannot be predicted reliably.",
                "rules": [],
            })
    if any(r["isWater"] for r in reactants) and any(r["ionic"] and r["ionic"].get("cation") and r["ionic"]["cation"]["formula"] in STRONG_BASE_CATIONS and r["sol"]["category"] == "soluble" for r in reactants):
        salt = next(r for r in reactants if r["ionic"] and r["ionic"].get("cation") and r["ionic"]["cation"]["formula"] in STRONG_BASE_CATIONS and r["sol"]["category"] == "soluble")
        return cannot({
            "reason_code": "dissolution_only",
            "reason": f"Dissolving {salt['formula']} in water is a physical dissolution rather than a chemical reaction, so reaction products cannot be predicted from the built-in rules.",
            "rules": [],
        })
    if any(r["isNonmetalAtom"] and r["elementSymbol"] in ("He", "Ne", "Ar", "Kr", "Xe", "Rn") for r in reactants):
        noble = next(r for r in reactants if r["isNonmetalAtom"] and r["elementSymbol"] in ("He", "Ne", "Ar", "Kr", "Xe", "Rn"))
        other = next((r for r in reactants if r is not noble), None)
        return cannot({
            "reason_code": "noble_gas_chemistry",
            "reason": f"Noble-gas chemistry ({noble['elementSymbol']} with {other['formula'] if other else 'other species'}) needs special conditions and is not covered by the built-in rules; products cannot be predicted reliably.",
            "rules": [],
        })
    if any(_is_oxidizer_species(r) for r in reactants) and any(_is_reductant_species(r) for r in reactants):
        ox = next((r for r in reactants if _is_oxidizer_species(r)), None)
        red = next((r for r in reactants if _is_reductant_species(r)), None)
        if ox and red and ox is not red:
            return cannot({
                "reason_code": "redox_pair_unsupported",
                "reason": f"A redox reaction between {ox['formula']} and {red['formula']} is possible, but this oxidiser/reductant combination is not covered by the built-in rules; products cannot be predicted reliably. Specify the medium or write the products explicitly.",
                "rules": [],
            })
    return cannot({
        "reason_code": "no_matching_rule",
        "reason": f"No built-in reaction rule matches {' + '.join(r['formula'] for r in reactants)}. Products cannot be predicted reliably; write the products explicitly to balance the equation.",
        "rules": [],
    })


# ===========================================================================
# Prediction pipeline
# ===========================================================================
def _format_input_string(inp: Any) -> str:
    if isinstance(inp, str):
        return inp.strip()
    if isinstance(inp, (list, tuple)):
        return " + ".join(str(x) for x in inp)
    if isinstance(inp, dict) and isinstance(inp.get("reactants"), list):
        return " + ".join(str(x) for x in inp["reactants"])
    return str(inp if inp is not None else "")


def _parse_input(inp: Any, options: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    if isinstance(inp, (list, tuple)):
        return {
            "reactParsed": [parse_formula(s) for s in inp],
            "prodParsed": [],
            "conditions": parse_conditions(None, None, options or {}),
            "rawInput": " + ".join(str(x) for x in inp),
            "productsGiven": False,
        }
    if isinstance(inp, dict) and isinstance(inp.get("reactants"), list):
        cond = parse_conditions(inp.get("above"), inp.get("below"), options or {})
        if isinstance(inp.get("conditions"), dict):
            for k in list(cond.keys()):
                if k in ("catalyst", "raw", "text"):
                    continue
                if inp["conditions"].get(k):
                    cond[k] = True
            if inp["conditions"].get("catalyst"):
                cond["catalyst"] = inp["conditions"]["catalyst"]
            if inp["conditions"].get("text"):
                cond["text"] = inp["conditions"]["text"]
                cond["raw"].append(inp["conditions"]["text"])
        prods = inp.get("products") or []
        return {
            "reactParsed": [parse_formula(s) for s in inp["reactants"]],
            "prodParsed": [parse_formula(s) for s in prods],
            "conditions": cond,
            "rawInput": " + ".join(str(x) for x in inp["reactants"]),
            "productsGiven": bool(prods),
        }
    eq = parse_equation(str(inp if inp is not None else ""))
    cond = parse_conditions(eq["above"], eq["below"], options or {})
    return {
        "reactParsed": eq["reactants"],
        "prodParsed": eq["products"],
        "conditions": cond,
        "rawInput": str(inp if inp is not None else "").strip(),
        "productsGiven": len(eq["products"]) > 0,
    }


def _product_state_map(spec: Dict[str, Any], products: Sequence[str], conditions: Dict[str, Any]) -> List[Optional[str]]:
    out: List[Optional[str]] = []
    ps = spec.get("product_states") or {}
    for f in products:
        st = None
        bare = re.sub(r"\s*\((s|l|g|aq|cr|am)\)\s*$", "", f)
        if bare in ps:
            st = ps[bare]
        elif f in ps:
            st = ps[f]
        else:
            p = parse_formula(bare)
            if spec.get("aqueous"):
                if bare == "H2O":
                    st = "l"
                elif bare in GAS_PRODUCTS:
                    st = "g"
                else:
                    sol = solubility(p)
                    if sol["precipitates"]:
                        st = "s"
                    elif sol["category"] == "soluble":
                        st = "aq"
                    else:
                        st = state_for(bare)
            else:
                st = state_for(bare)
        out.append(st)
    return out


def _reactant_state_map(spec: Dict[str, Any], react_parsed: Sequence[Dict[str, Any]], conditions: Dict[str, Any]) -> List[Optional[str]]:
    out: List[Optional[str]] = []
    for r in react_parsed:
        if r.get("phases"):
            out.append(r["phases"][0])
            continue
        if spec.get("aqueous"):
            sol = solubility(r)
            if sol["precipitates"]:
                out.append("s")
                continue
            if sol["category"] == "soluble":
                out.append("aq")
                continue
        out.append(state_for(r["formula"]))
    return out


def _cannot_result(base: Dict[str, Any], spec: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "ok": True,
        "outcome": "cannot_predict",
        "predicted": False,
        "input": base["rawInput"],
        "reactants": base["reactants"],
        "products": [],
        "reactant_names": _reaction_names.names_for(base["reactants"]),
        "product_names": [],
        "reactant_records": [],
        "product_records": [],
        "reactants_with_states": [],
        "products_with_states": [],
        "product_coefficients": [],
        "reactant_coefficients": [],
        "coefficients": [],
        "equation": None,
        "equation_with_states": None,
        "display": None,
        "latex": None,
        "ast": None,
        "reaction_type": spec.get("reaction_type") or None,
        "reaction_types": [spec["reaction_type"]] if spec.get("reaction_type") else [],
        "confidence": None,
        "explanation": spec.get("reason") or spec.get("explanation") or "No built-in reaction rule matches these reactants.",
        "reason_code": spec.get("reason_code") or "no_matching_rule",
        "reason": spec.get("reason") or spec.get("explanation") or "No built-in reaction rule matches these reactants.",
        "rules": spec.get("rules") or [],
        "conditions_text": base["conditions"]["text"] if base.get("conditions") else "",
        "states": {"reactants": [], "products": []},
        "net_ionic": None,
        "notes": spec.get("notes") or [],
        "alternatives": [],
    }


def _no_reaction_result(base: Dict[str, Any], spec: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "ok": True,
        "outcome": "no_reaction",
        "predicted": False,
        "input": base["rawInput"],
        "reactants": base["reactants"],
        "products": [],
        "reactant_names": _reaction_names.names_for(base["reactants"]),
        "product_names": [],
        "reactant_records": [],
        "product_records": [],
        "reactants_with_states": [],
        "products_with_states": [],
        "product_coefficients": [],
        "reactant_coefficients": [],
        "coefficients": [],
        "equation": None,
        "equation_with_states": None,
        "display": "No reaction",
        "latex": None,
        "ast": None,
        "reaction_type": spec.get("reaction_type") or None,
        "reaction_types": spec.get("reaction_types") or ([spec["reaction_type"]] if spec.get("reaction_type") else []),
        "confidence": spec.get("confidence") or "high",
        "explanation": spec.get("explanation"),
        "reason_code": spec.get("reason_code") or "no_reaction",
        "reason": spec.get("explanation"),
        "rules": spec.get("rules") or [],
        "conditions_text": base["conditions"]["text"] if base.get("conditions") else "",
        "states": {"reactants": [], "products": []},
        "net_ionic": None,
        "notes": spec.get("notes") or [],
        "alternatives": spec.get("alternatives") or [],
    }


def _finalize_prediction(base: Dict[str, Any], spec: Dict[str, Any], react_parsed: List[Dict[str, Any]], conditions: Dict[str, Any]) -> Dict[str, Any]:
    if spec.get("reactants_override"):
        r_labels = list(spec["reactants_override"])
    else:
        r_labels = [r["formula"] for r in react_parsed]
    p_labels = list(spec["products"])
    if spec.get("terms"):
        r_terms = spec["terms"]["reactants"]
        p_terms = spec["terms"]["products"]
        rL = [t["formula"] for t in r_terms]
        pL = [t["formula"] for t in p_terms]
        rC = [t["coeff"] for t in r_terms]
        pC = [t["coeff"] for t in p_terms]
        parsed_all = [parse_formula(f) for f in (rL + pL)]
        totals: Dict[str, int] = {}
        charge_total = 0
        for i, p in enumerate(parsed_all):
            sign = -1 if i < len(rL) else 1
            coef = rC[i] if i < len(rL) else pC[i - len(rL)]
            for el, cnt in p["elements"].items():
                totals[el] = totals.get(el, 0) + sign * coef * cnt
            charge_total += sign * coef * p["charge"]
        ok = all(v == 0 for v in totals.values()) and charge_total == 0
        if not ok:
            return _cannot_result(base, {"reason_code": "balance_failed", "reason": "Half-reaction combination failed atom/charge verification.", "reaction_type": spec.get("reaction_type"), "rules": spec.get("rules") or []})
        arrow = "⇌" if spec.get("arrow_kind") == "equilibrium" else "→"
        lhs = " + ".join(f"{'' if rC[i] == 1 else rC[i]}{f}" for i, f in enumerate(rL))
        rhs = " + ".join(f"{'' if pC[i] == 1 else pC[i]}{f}" for i, f in enumerate(pL))
        bal = {
            "ok": True, "reactants": rL, "products": pL,
            "reactant_coefficients": rC, "product_coefficients": pC,
            "coefficients": list(rC) + list(pC),
            "equation": f"{lhs} {arrow} {rhs}",
            "ascii": f"{lhs} -> {rhs}",
            "latex": f"\\ce{{{lhs} -> {rhs}}}",
            "arrow": arrow, "verified": True, "atom_totals": {k: v for k, v in totals.items()},
            "charge_total": charge_total, "steps": [],
        }
        input_order = {f: i for i, f in enumerate(base["reactants"])}
        paired = sorted([{"f": rL[i], "c": rC[i]} for i in range(len(rL))], key=lambda x: input_order.get(x["f"], 1000))
        r_labels = [x["f"] for x in paired]
        bal["reactants"] = [x["f"] for x in paired]
        bal["reactant_coefficients"] = [x["c"] for x in paired]
        bal["coefficients"] = list(bal["reactant_coefficients"]) + list(bal["product_coefficients"])
        lhs2 = " + ".join(f"{'' if bal['reactant_coefficients'][i] == 1 else bal['reactant_coefficients'][i]}{f}" for i, f in enumerate(bal["reactants"]))
        rhs2 = " + ".join(f"{'' if bal['product_coefficients'][i] == 1 else bal['product_coefficients'][i]}{f}" for i, f in enumerate(bal["products"]))
        bal["equation"] = f"{lhs2} {bal['arrow']} {rhs2}"
        bal["ascii"] = f"{lhs2} -> {rhs2}"
        bal["latex"] = f"\\ce{{{lhs2} -> {rhs2}}}"
    else:
        try:
            bal = balance_reaction(r_labels, p_labels, {
                "arrow": "⇌" if spec.get("arrow_kind") == "equilibrium" else "→",
                "latexArrow": "<=>" if spec.get("arrow_kind") == "equilibrium" else "->",
            })
        except ChemError as exc:
            return _cannot_result(base, {
                "reason_code": "balance_failed",
                "reason": f"Predicted products could not be balanced atom/charge-conservation-wise: {exc}",
                "reaction_type": spec.get("reaction_type"),
                "rules": spec.get("rules") or [],
            })
    r_parsed_labels = [parse_formula(s) for s in r_labels]
    if spec.get("reactants_override"):
        r_states = []
        for p in r_parsed_labels:
            st = state_for(p["formula"])
            if not st and spec.get("aqueous") and solubility(p)["category"] == "soluble":
                st = "aq"
            r_states.append(st)
    else:
        r_states = _reactant_state_map(spec, r_parsed_labels, conditions)
    p_states = _product_state_map(spec, p_labels, conditions)
    fmt = format_reaction({
        "reactants": r_labels,
        "products": p_labels,
        "reactant_coefficients": bal["reactant_coefficients"],
        "product_coefficients": bal["product_coefficients"],
        "states": {"reactants": r_states, "products": p_states},
        "arrow": bal["arrow"],
        "arrow_kind": spec.get("arrow_kind", "rightarrow"),
        "conditions_text": spec.get("conditions_text", ""),
    })
    products_with_states = [with_state(p, p_states[i]) for i, p in enumerate(p_labels)]
    reactants_with_states = [with_state(p, r_states[i]) for i, p in enumerate(r_labels)]
    net_ionic = None
    if spec.get("already_ionic"):
        net_ionic = {
            "ok": True, "ionic": True, "outcome": "reaction",
            "equation": bal["equation"], "display": fmt["display"], "latex": fmt["latex"],
            "complete_ionic": {"equation": bal["equation"], "display": fmt["display"], "latex": fmt["latex"]},
            "net_ionic": {"equation": bal["equation"], "display": fmt["display"], "latex": fmt["latex"]},
            "spectators": [], "spectator_display": [], "spectator_names": [],
        }
    elif not spec.get("no_net_ionic") and spec.get("aqueous"):
        try:
            ni = net_ionic_equation({
                "reactants": r_labels, "products": p_labels,
                "reactant_coefficients": bal["reactant_coefficients"],
                "product_coefficients": bal["product_coefficients"],
            })
            if ni.get("ok") and ni.get("ionic"):
                net_ionic = ni
        except ChemError:
            net_ionic = None
    result = {
        "ok": True,
        "outcome": "reaction",
        "predicted": True,
        "input": base["rawInput"],
        "reactants": r_labels,
        "products": p_labels,
        "reactants_with_states": reactants_with_states,
        "products_with_states": products_with_states,
        "reactant_coefficients": bal["reactant_coefficients"],
        "product_coefficients": bal["product_coefficients"],
        "coefficients": bal["coefficients"],
        "equation": bal["equation"],
        "equation_with_states": fmt["equation_with_states"],
        "display": fmt["display"],
        "display_with_states": fmt["display_with_states"],
        "latex": fmt["latex"],
        "latex_with_states": fmt["latex_with_states"],
        "ascii": bal["ascii"],
        "ast": fmt["ast"],
        "arrow": bal["arrow"],
        "reaction_type": spec.get("reaction_type") or "unknown",
        "reaction_types": spec.get("reaction_types") or ([spec["reaction_type"]] if spec.get("reaction_type") else []),
        "confidence": spec.get("confidence") or "medium",
        "explanation": spec.get("explanation") or "",
        "rules": spec.get("rules") or [],
        "conditions_text": spec.get("conditions_text") or "",
        "states": {"reactants": r_states, "products": p_states},
        "net_ionic": net_ionic,
        "notes": spec.get("notes") or [],
        "alternatives": spec.get("alternatives") or [],
        "half_reactions": spec.get("half_reactions") or [],
        "verified": bal["verified"],
        "atom_totals": bal["atom_totals"],
        "charge_total": bal["charge_total"],
        "steps": bal["steps"],
    }
    _reaction_names.annotate_reaction_names(result, states={"reactants": r_states, "products": p_states})
    return result


def predict_products(inp: Any, options: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    options = options or {}
    try:
        parsed_input = _parse_input(inp, options)
    except ChemError as exc:
        return {
            "ok": False, "outcome": "error", "predicted": False, "error": str(exc),
            "input": _format_input_string(inp), "reactants": [], "products": [],
            "reactant_names": [], "product_names": [], "reactant_records": [], "product_records": [],
            "reaction_type": None, "confidence": None, "explanation": str(exc),
            "rules": [], "notes": [],
        }
    react_parsed = parsed_input["reactParsed"]
    prod_parsed = parsed_input["prodParsed"]
    conditions = parsed_input["conditions"]
    base = {
        "rawInput": parsed_input["rawInput"],
        "reactants": [r["formula"] for r in react_parsed],
        "conditions": conditions,
    }
    if not react_parsed:
        return _cannot_result(base, {"reason_code": "no_reactants", "reason": "No reactants were supplied."})
    if parsed_input["productsGiven"]:
        try:
            bal = balance_reaction([r["formula"] for r in react_parsed], [p["formula"] for p in prod_parsed], {"arrow": "→"})
            fmt = format_reaction({
                "reactants": [r["formula"] for r in react_parsed],
                "products": [p["formula"] for p in prod_parsed],
                "reactant_coefficients": bal["reactant_coefficients"],
                "product_coefficients": bal["product_coefficients"],
            })
            result = {
                "ok": True, "outcome": "reaction", "predicted": False, "given_products": True,
                "input": parsed_input["rawInput"],
                "reactants": bal["reactants"], "products": bal["products"],
                "reactant_coefficients": bal["reactant_coefficients"],
                "product_coefficients": bal["product_coefficients"],
                "coefficients": bal["coefficients"],
                "equation": bal["equation"], "equation_with_states": fmt["equation_with_states"],
                "display": fmt["display"], "latex": fmt["latex"], "ascii": bal["ascii"], "ast": fmt["ast"],
                "reaction_type": "balanced_equation",
                "reaction_types": ["balanced_equation"],
                "confidence": "high",
                "explanation": "Products were supplied; the equation has been balanced by exact atom and charge conservation.",
                "rules": [], "conditions_text": conditions.get("text") or "",
                "states": {"reactants": [], "products": []},
                "net_ionic": None, "notes": [], "alternatives": [], "verified": bal["verified"],
                "atom_totals": bal["atom_totals"], "charge_total": bal["charge_total"], "steps": bal["steps"],
            }
            _reaction_names.annotate_reaction_names(result)
            return result
        except ChemError as exc:
            return _cannot_result(base, {"reason_code": "balance_failed", "reason": f"The supplied equation could not be balanced: {exc}"})
    infos = [make_info(p) for p in react_parsed]
    ctx = {"reactants": infos, "conditions": conditions, "raw": parsed_input["rawInput"]}
    candidates: List[Dict[str, Any]] = []
    rule_errors: List[Dict[str, str]] = []
    for rule_id, fn in RULES:
        try:
            out = fn(ctx)
        except Exception as exc:  # noqa: BLE001 - mirror the JS tolerant rule loop
            rule_errors.append({"rule": rule_id, "error": str(exc)})
            out = None
        if not out:
            continue
        out["rule_order"] = len(candidates)
        out["__rule_id"] = rule_id
        candidates.append(out)
    if options.get("debug") and rule_errors:
        print("rule errors:", json.dumps(rule_errors))
    if not candidates:
        return _cannot_result(base, {
            "reason_code": "no_matching_rule",
            "reason": f"No built-in reaction rule matches {' + '.join(base['reactants'])}. Products cannot be predicted reliably; write the products explicitly to balance the equation.",
            "rules": [],
        })
    predictions = [c for c in candidates if c.get("__prediction")]
    no_reacts = [c for c in candidates if c.get("__no_reaction")]
    cannots = [c for c in candidates if c.get("__cannot")]
    conf_rank = {"high": 3, "medium": 2, "low": 1}
    if predictions:
        predictions.sort(key=lambda c: (-conf_rank.get(c.get("confidence") or "medium", 2), c["rule_order"]))
        return _finalize_prediction(base, predictions[0], react_parsed, conditions)
    if no_reacts:
        no_reacts.sort(key=lambda c: (-conf_rank.get(c.get("confidence") or "high", 3), c["rule_order"]))
        return _no_reaction_result(base, no_reacts[0])
    return _cannot_result(base, cannots[0])


def try_predict_products(inp: Any, options: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    try:
        return predict_products(inp, options)
    except ChemError as exc:
        return {
            "ok": False, "outcome": "error", "predicted": False, "error": str(exc),
            "input": _format_input_string(inp), "reactants": [], "products": [],
            "reactant_names": [], "product_names": [], "reactant_records": [], "product_records": [],
        }


__all__ = [
    "REACTION_DATA", "ChemError", "parse_formula", "parse_equation", "parse_conditions",
    "balance_equation", "balance_reaction", "balance_or_predict", "try_balance_or_predict",
    "predict_products", "net_ionic_equation",
    "solubility", "decompose_ionic", "format_ionic", "format_reaction",
    "formula_to_ast_nodes", "equation_to_ast", "to_unicode_formula", "to_mhchem_formula",
    "hill_key", "formula_key", "activity_rank", "is_metal_above", "halogen_rank",
    "is_halogen_above", "find_acid", "find_base", "state_for", "dissociate_species",
]
