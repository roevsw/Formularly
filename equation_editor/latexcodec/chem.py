r"""Structured parser for mhchem-style ``\\ce{...}`` chemistry notation.

This module is deliberately scoped to *syntax*: it turns a chemistry string
into a JSON-ready tree (species, coefficients, nested groups, hydrates,
charges and phase labels) that downstream balancer/compute tools can consume.
It does not balance equations (that belongs to the chemistry compute engine).

Supported syntax examples::

    \ce{H2O}
    \ce{2H2 + O2 -> 2H2O}
    \ce{SO4^2- + Ba^2+ -> BaSO4(s)}
    \ce{CuSO4.5H2O}
    \ce{Fe^{3+} + 3OH^- -> Fe(OH)3 v}
    \ce{N2 + 3H2 <=>[Fe][400 K] 2NH3}
    \ce{2 H2 + O2 ->[heat] 2 H2O}
    \ce{^{14}_{6}C}   (isotopes are preserved in the element token)

The parser is total: malformed input yields a best-effort tree with warnings.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

ARROW_PATTERNS = [
    "<=>", "<->", "<=>>", "<<=>", "\\rightleftharpoons", "\\leftrightharpoons",
    "\\leftrightarrows", "\\rightleftarrows", "\\longrightarrow",
    "\\longleftarrow", "\\rightarrow", "\\leftarrow", "\\leftrightarrow",
    "\\to", "\\gets", "->", "<-", "=", "⇌", "⇄", "⇆", "⟶", "⟵", "→", "←", "↔",
]
_ARROW_RE = re.compile("|".join(re.escape(a) for a in sorted(ARROW_PATTERNS, key=len, reverse=True)))

STATES = {"s", "l", "g", "aq", "cr", "am", "solid", "liquid", "gas", "aqueous", "m", "sm"}

_PHASE_RE = re.compile(r"\((s|l|g|aq|cr|am|solid|liquid|gas|aqueous|m|sm)\)\s*$", re.IGNORECASE)
_CHARGE_CARET_RE = re.compile(r"\^\s*\{?\s*(\d*)\s*([+-])\s*\}?\s*$")
_CHARGE_PLAIN_RE = re.compile(r"(?<![A-Za-z0-9)])(\d*)([+-])\s*$")


def _warn(warnings: List[str], msg: str) -> None:
    if msg not in warnings:
        warnings.append(msg)


try:  # element table lives in the shared chemistry engine
    from ..chemistry import ELEMENTS as _ELEMENTS
except Exception:  # pragma: no cover - standalone import fallback
    _ELEMENTS = set()


def _is_single_element(prefix: str) -> bool:
    if not re.fullmatch(r"[A-Z][a-z]?", prefix):
        return False
    return not _ELEMENTS or prefix in _ELEMENTS


def _is_balanced_group(prefix: str) -> bool:
    if not prefix or prefix[0] not in "([":
        return False
    pairs = {"(": ")", "[": "]"}
    stack: List[str] = []
    for ch in prefix:
        if ch in pairs:
            stack.append(pairs[ch])
        elif ch in ")]":
            if not stack or stack.pop() != ch:
                return False
    return not stack


def _parse_charge_suffix(s: str, warnings: List[str]) -> Tuple[str, int]:
    """Strip a trailing charge from a formula; return (formula, charge).

    The rules match the browser layout engine and the balancing engine:
      - caret forms are explicit: Fe^2+, Fe^{2+}, MnO4^-, SO4^{2-}, NH4^{ + }
      - a terminal sign after the leading element or bracketed group carries
        its magnitude in the preceding digits: Fe2+, Ca2+, O2-, [Fe(CN)6]3-
      - digits after any later element or group are subscripts and a trailing
        sign is a unit charge: NH4+, MnO4-, CH3COO-
      - repeated signs (Fe++, Fe---) carry the charge magnitude
    """
    s = s.rstrip()
    m = re.search(r"\^\s*(?:\{\s*(?:(\d+)\s*)?([+\-−]+)\s*\}|(\d*)\s*([+\-−]+))\s*$", s)
    if m:
        digits = m.group(1) or m.group(3) or ""
        signs = m.group(2) or m.group(4) or ""
        sign = 1 if signs[0] == "+" else -1
        if digits:
            mag = int(digits) or 1
        elif all(c == signs[0] for c in signs):
            mag = len(signs)
        else:
            mag = 1
        return s[:m.start()].rstrip(), sign * mag
    m = re.search(r"([+\-−]+)\s*$", s)
    if not m:
        return s, 0
    signs = m.group(1)
    sign = 1 if signs[0] == "+" else -1
    run_mag = len(signs) if all(c == signs[0] for c in signs) else 1
    body = s[:m.start()].rstrip()
    dm = re.search(r"(\d+)$", body)
    if dm:
        prefix = body[:dm.start()]
        n = int(dm.group(1))
        if _is_single_element(prefix) or _is_balanced_group(prefix):
            return prefix, sign * n
        return body, sign * run_mag
    return body, sign * run_mag


def _parse_group(s: str, i: int, warnings: List[str], closer: Optional[str] = None) -> Tuple[List[Dict[str, Any]], int]:
    """Parse formula parts until ``closer`` or end; returns (parts, next_index)."""
    parts: List[Dict[str, Any]] = []
    n = len(s)
    while i < n:
        ch = s[i]
        if closer and ch == closer:
            return parts, i + 1
        if ch in "([{":
            close = {"(": ")", "[": "]", "{": "}"}[ch]
            inner, j = _parse_group(s, i + 1, warnings, close)
            if j > n or j == 0 or (j - 1 >= n) or (j - 1 < n and s[j - 1] != close):
                _warn(warnings, f"unclosed group in formula {s!r}")
            # multiplicity: 2, _2 or _{2}
            m = re.match(r"(?:_\s*\{?\s*(\d+)\s*\}?|(\d+))", s[j:])
            count = int(m.group(1) or m.group(2)) if m else 1
            if m:
                j += len(m.group(0))
            parts.append({"group": inner, "count": count, "open": ch, "close": close})
            i = j
            continue
        if ch in "·•." and ch != "" and not (i == 0):
            # hydrate / adduct separator; a leading dot is an error
            m = re.match(r"(\d*)", s[i + 1:])
            coeff = int(m.group(1)) if (m and m.group(1)) else 1
            j = i + 1 + (len(m.group(1)) if m else 0)
            inner, k = _parse_group(s, j, warnings, closer)
            parts.append({"hydrate": inner, "count": coeff})
            i = k
            continue
        if ch.isupper() or (ch.isalpha() and ch not in "·•."):
            # element symbol: uppercase followed by optional lowercase letters
            m = re.match(r"[A-Z][a-z]?", s[i:])
            if m:
                symbol = m.group(0)
                i += len(symbol)
            else:
                # Lowercase lone token (e.g. electron "e")
                symbol = ch
                i += 1
            # isotope prescripts like ^{14}_{6}C are handled by caller stripping
            m2 = re.match(r"(?:_\s*\{?\s*(\d+)\s*\}?|(\d+))", s[i:])
            count = int(m2.group(1) or m2.group(2)) if m2 else 1
            if m2:
                i += len(m2.group(0))
            parts.append({"element": symbol, "count": count})
            continue
        if ch.isspace():
            i += 1
            continue
        if ch in "+-^":
            # stray charge-like character inside formula; stop so caller can parse
            break
        _warn(warnings, f"unexpected character {ch!r} in formula {s!r}")
        i += 1
    if closer:
        _warn(warnings, f"missing closing {closer!r} in formula {s!r}")
    return parts, i


def _count_elements(parts: List[Dict[str, Any]]) -> Dict[str, int]:
    counts: Dict[str, int] = {}
    for p in parts:
        if "element" in p:
            counts[p["element"]] = counts.get(p["element"], 0) + p["count"]
        elif "group" in p:
            sub = _count_elements(p["group"])
            for k, v in sub.items():
                counts[k] = counts.get(k, 0) + v * p["count"]
        elif "hydrate" in p:
            sub = _count_elements(p["hydrate"])
            for k, v in sub.items():
                counts[k] = counts.get(k, 0) + v * p["count"]
    return counts


_ISOTOPE_RE = re.compile(
    r"^\s*(\^\s*\{?\s*\d+\s*\}?(?:\s*_\s*\{?\s*\d+\s*\}?)?"
    r"|_\s*\{?\s*\d+\s*\}?\s*\^\s*\{?\s*\d+\s*\}?)"
)


def _strip_isotopes(s: str, warnings: List[str]) -> Tuple[str, List[str]]:
    """Pull leading isotope prescripts like ^{14}_{6} or _6^{14} off a species."""
    isotopes: List[str] = []
    while True:
        m = _ISOTOPE_RE.match(s)
        if not m:
            break
        isotopes.append(m.group(1).strip())
        s = s[m.end():]
    return s, isotopes


def _normalize_isotope(tok: str) -> str:
    """Canonicalise an isotope prescript to ^{mass}_{atomic}."""
    t = tok.strip()

    def read_num(pos: int) -> Tuple[str, int]:
        n = len(t)
        while pos < n and t[pos].isspace():
            pos += 1
        braced = False
        if pos < n and t[pos] == "{":
            braced = True
            pos += 1
        while pos < n and t[pos].isspace():
            pos += 1
        ds = pos
        while pos < n and t[pos].isdigit():
            pos += 1
        digits = t[ds:pos]
        while pos < n and t[pos].isspace():
            pos += 1
        if braced and pos < n and t[pos] == "}":
            pos += 1
        return digits, pos

    mass = atomic = ""
    if t.startswith("_"):
        atomic, pos = read_num(1)
        caret = t.find("^", pos)
        if caret != -1:
            mass, _ = read_num(caret + 1)
    else:
        caret = t.find("^")
        if caret != -1:
            mass, pos = read_num(caret + 1)
            under = t.find("_", pos)
            if under != -1:
                atomic, _ = read_num(under + 1)
    out = ""
    if mass:
        out += f"^{{{mass}}}"
    if atomic:
        out += f"_{{{atomic}}}"
    return out or t


def parse_species(raw: str, warnings: Optional[List[str]] = None) -> Dict[str, Any]:
    """Parse one chemical species (formula, optional coefficient/charge/state)."""
    warnings = warnings if warnings is not None else []
    original = raw
    s = raw.strip()
    # trailing phase label
    state = None
    m = _PHASE_RE.search(s)
    if m:
        state = m.group(1).lower()
        s = s[:m.start()].strip()
    # trailing "v" / "↑" / "↓" gas/precipitate markers
    marker = None
    m = re.search(r"\s*(↑|↓|\\uparrow|\\downarrow)$", s)
    if m:
        marker = m.group(1)
        s = s[:m.start()].strip()
        marker = "↑" if marker in ("↑", "\\uparrow") else "↓"
    m = re.search(r"\s(\^|v)$", s)
    if m:
        marker = "↑" if m.group(1) == "^" else "↓"
        s = s[:m.start()].strip()
    # coefficient (leading integer, optionally separated by space)
    coeff = 1
    m = re.match(r"^(\d+)\s*(?=[A-Z(\[\]^e])", s)
    if m:
        coeff = int(m.group(1))
        s = s[m.end():].strip()
    # isotope prescripts
    s, isotopes = _strip_isotopes(s, warnings)
    # charge suffix
    body, charge = _parse_charge_suffix(s, warnings)
    # electron special case
    if body in ("e", "e-") or (body == "" and charge != 0):
        if body == "e":
            elements = {}
            parts = []
            charge = -1 if charge == 0 else charge
        else:
            elements = {}
            parts = []
    elif body in ("hν", "hv"):
        elements = {}
        parts = []
    else:
        parts, consumed = _parse_group(body, 0, warnings)
        # leftover characters indicate malformed charge placement; report
        if consumed < len(body):
            rest = body[consumed:]
            if rest.strip():
                _warn(warnings, f"unparsed tail {rest!r} in species {original!r}")
        elements = _count_elements(parts)
    return {
        "kind": "species",
        "raw": original,
        "coefficient": coeff,
        "formula": body,
        "parts": parts,
        "elements": elements,
        "charge": charge,
        "state": state,
        "marker": marker,
        "isotopes": isotopes,
    }


def _starts_species(side: str, j: int) -> bool:
    rest = side[j:]
    if not rest:
        return False
    if re.match(r"^\((?:s|l|g|aq|cr|am|solid|liquid|gas|aqueous|m|sm)\)", rest, re.IGNORECASE):
        return False
    return bool(
        re.match(r"[A-Z0-9(\[·⋅.{^_]", rest)
        or re.match(r"e[-+−^]", rest)
        or re.match(r"h[νv]", rest)
    )


def _split_side(side: str, warnings: List[str]) -> List[str]:
    """Split a reaction side on '+' separators, keeping ionic charges intact.

    A plus is a separator when the next non-space character starts a species
    (compact ``H2+O2`` and spaced ``H2 + O2`` both work; ``Fe2+ + Cl-`` keeps
    Fe2+ intact and ``Fe3+ + e-`` keeps the electron separate).
    """
    side = str(side or "")
    species: List[str] = []
    buf = ""
    depth = 0
    n = len(side)
    i = 0
    while i < n:
        ch = side[i]
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth = max(0, depth - 1)
        if ch == "+" and depth == 0:
            j = i + 1
            while j < n and side[j] in " \t":
                j += 1
            nxt = side[j] if j < n else ""
            prev = side[i - 1] if i > 0 else ""
            starts = _starts_species(side, j)
            if (starts and prev != "^") or (nxt == "" and prev in " \t"):
                if buf.strip():
                    species.append(buf.strip())
                buf = ""
                i += 1
                continue
        buf += ch
        i += 1
    if buf.strip():
        species.append(buf.strip())
    return species


def _strip_condition(text: str) -> str:
    t = text.strip()
    m = re.match(r"^\\text\{(.*)\}$", t, re.DOTALL)
    if m:
        t = m.group(1)
    for cmd, sym in (("\\Delta", "Δ"), ("\\delta", "δ"), ("\\degree", "°"), ("\\circ", "°"), ("\\pm", "±")):
        t = t.replace(cmd, sym)
    return t.strip()


def _read_bracket(s: str, i: int) -> Tuple[Optional[str], int]:
    """Read a ``[...]`` condition starting at i; returns (content, next_i)."""
    if i >= len(s) or s[i] != "[":
        return None, i
    depth = 0
    j = i + 1
    out = []
    while j < len(s):
        if s[j] == "[":
            depth += 1
        elif s[j] == "]":
            if depth == 0:
                return "".join(out), j + 1
            depth -= 1
        out.append(s[j])
        j += 1
    return "".join(out), j


def parse_chem(raw: str) -> Dict[str, Any]:
    """Parse a ``\\ce{...}`` payload into a structured JSON tree."""
    warnings: List[str] = []
    s = raw.strip()
    m_wrap = re.fullmatch(r"\\(?:ce|pu)\s*\{(.*)\}", s, re.DOTALL)
    if m_wrap:
        s = m_wrap.group(1).strip()
    arrows = list(_ARROW_RE.finditer(s))
    if not arrows:
        # no arrow: single species or a mixture
        parts = _split_side(s, warnings)
        if len(parts) <= 1:
            sp = parse_species(s, warnings)
            sp["kind"] = "species"
            sp["warnings"] = warnings
            return {"kind": "chem", "raw": raw, "type": "species", "species": [sp], "warnings": warnings}
        species = [parse_species(p, warnings) for p in parts]
        return {"kind": "chem", "raw": raw, "type": "mixture", "species": species, "warnings": warnings}

    sides_raw: List[str] = []
    arrow_list: List[Dict[str, Any]] = []
    pos = 0
    for m in arrows:
        sides_raw.append(s[pos:m.start()].strip())
        op = m.group(0)
        j = m.end()
        above = below = None
        # optional conditions: ->[above] or ->[above][below]
        k = j
        conds: List[str] = []
        while True:
            while k < len(s) and s[k] in " \t":
                k += 1
            content, k2 = _read_bracket(s, k)
            if content is None:
                break
            conds.append(_strip_condition(content))
            k = k2
            if len(conds) >= 2:
                break
        if conds:
            above = conds[0]
            if len(conds) > 1:
                below = conds[1]
            j = k
        arrow_list.append({"op": op, "above": above, "below": below})
        pos = j
    sides_raw.append(s[pos:].strip())
    sides = [[parse_species(sp, warnings) for sp in _split_side(side, warnings)]
             for side in sides_raw]
    if len(arrow_list) == 1:
        reactants, products = sides[0], sides[1]
        return {
            "kind": "chem", "raw": raw, "type": "equation",
            "reactants": reactants, "products": products,
            "arrow": arrow_list[0], "arrows": arrow_list,
            "sides": sides, "warnings": warnings,
        }
    return {
        "kind": "chem", "raw": raw, "type": "equation_chain",
        "sides": sides, "arrows": arrow_list, "warnings": warnings,
    }


# ---------------------------------------------------------------------------
# Canonical serialisation back to mhchem syntax
# ---------------------------------------------------------------------------


def _format_parts(parts: List[Dict[str, Any]]) -> str:
    out = []
    for p in parts:
        if "element" in p:
            cnt = p.get("count", 1)
            out.append(p["element"] + (f"_{{{cnt}}}" if cnt != 1 else ""))
        elif "group" in p:
            inner = _format_parts(p["group"])
            o = p.get("open", "(")
            c = p.get("close", ")")
            cnt = p.get("count", 1)
            out.append(o + inner + c + (f"_{{{cnt}}}" if cnt != 1 else ""))
        elif "hydrate" in p:
            inner = _format_parts(p["hydrate"])
            coeff = p.get("count", 1)
            out.append("·" + (str(coeff) if coeff != 1 else "") + inner)
    return "".join(out)


def format_species(sp: Dict[str, Any]) -> str:
    out = ""
    if sp.get("coefficient", 1) != 1:
        out += str(sp["coefficient"])
    for iso in sp.get("isotopes", []) or []:
        out += _normalize_isotope(iso)
    out += _format_parts(sp.get("parts", [])) or sp.get("formula", "")
    ch = sp.get("charge", 0)
    if ch:
        mag = abs(ch)
        sign = "+" if ch > 0 else "-"
        out += f"^{{{sign}}}" if mag == 1 else f"^{{{mag}{sign}}}"
    if sp.get("state"):
        out += "(" + sp["state"] + ")"
    if sp.get("marker"):
        out += sp["marker"]
    return out


def format_chem(parsed: Dict[str, Any]) -> str:
    t = parsed.get("type")
    if t == "species":
        sps = parsed.get("species", [])
        return format_species(sps[0]) if sps else parsed.get("raw", "")
    if t == "mixture":
        return " + ".join(format_species(s) for s in parsed.get("species", []))
    if t in ("equation", "equation_chain"):
        sides = parsed.get("sides", [])
        arrows = parsed.get("arrows", [])
        out = ""
        for i, side in enumerate(sides):
            out += " + ".join(format_species(sp) for sp in side)
            if i < len(arrows):
                a = arrows[i]
                out += " " + a.get("op", "->")
                if a.get("above") is not None:
                    out += "[" + str(a["above"]) + "]"
                if a.get("below") is not None:
                    out += "[" + str(a["below"]) + "]"
                out += " "
        return out
    return parsed.get("raw", "")


def chem_formula_key(sp: Dict[str, Any]) -> Dict[str, Any]:
    """Composition-only key (ignores coefficient/state/ordering) for tests."""
    return {"elements": dict(sorted(sp.get("elements", {}).items())), "charge": sp.get("charge", 0)}
