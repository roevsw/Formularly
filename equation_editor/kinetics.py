"""Chemical kinetics and rate-law engine.

Pure standard-library Python twin of ``app/js/core/kinetics.js``. Both modules
accept the same option dictionaries and return the same JSON-ready result
objects (camelCase keys, ``ok`` flag, ``error`` and ``code`` on failure), so
the browser calculator and the Python service produce identical answers.

Covers rate laws, reaction orders from initial-rate data, integrated rate laws
for zero, first, second and general order, half-lives, Arrhenius calculations,
rate-constant unit conversions and pre-equilibrium mechanism analysis with
rate-determining steps.

Physical constants are CODATA 2018 / SI 2019 exact values and are mirrored in
``data/kinetics_constants.json``.
"""
from __future__ import annotations

import math
import re
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

KINETICS_VERSION = "0.4.1.0"

KINETICS_CONSTANTS: Dict[str, Any] = {
    "schema": "formularly.kinetics.constants/1",
    "source": "CODATA 2018 recommended values of the fundamental physical constants (SI 2019 exact definitions): Boltzmann constant k_B = 1.380649e-23 J/K, Avogadro constant N_A = 6.02214076e23 mol^-1, elementary charge e = 1.602176634e-19 C; gas constant R = N_A * k_B = 8.31446261815324 J/(mol*K).",
    "licence": "Factual physical constants are public-domain data suitable for redistribution; cite CODATA 2018 (E. Tiesinga et al., Rev. Mod. Phys. 93, 025010, 2021). Code that consumes this file is MIT-licensed.",
    "gasConstant": {
        "J_per_mol_K": 8.31446261815324,
        "kJ_per_mol_K": 0.00831446261815324,
        "cal_per_mol_K": 1.9872042586408316,
        "L_bar_per_mol_K": 0.0831446261815324,
        "L_atm_per_mol_K": 0.08205736608095968,
    },
    "constants": {
        "boltzmann_J_per_K": 1.380649e-23,
        "boltzmann_eV_per_K": 8.617333262145179e-05,
        "avogadro_per_mol": 6.02214076e23,
        "elementaryCharge_C": 1.602176634e-19,
    },
    "conversions": {
        "calorie_J": 4.184,
        "electronVolt_J": 1.602176634e-19,
        "electronVolt_kJ_per_mol": 96.48533212331002,
        "atmosphere_Pa": 101325,
        "bar_Pa": 100000,
        "celsiusOffset_K": 273.15,
    },
    "units": {
        "timeSeconds": {"s": 1, "ms": 0.001, "min": 60, "h": 3600, "d": 86400},
        "concentrationMolar": {"M": 1, "mM": 0.001, "uM": 1e-06, "nM": 1e-09},
        "energyJPerMol": {"J/mol": 1, "kJ/mol": 1000, "cal/mol": 4.184, "kcal/mol": 4184, "eV": 96485.33212331002},
    },
}

R_J_PER_MOL_K = KINETICS_CONSTANTS["gasConstant"]["J_per_mol_K"]

TIME_UNITS_SECONDS = KINETICS_CONSTANTS["units"]["timeSeconds"]
CONCENTRATION_UNITS_MOLAR = KINETICS_CONSTANTS["units"]["concentrationMolar"]
ENERGY_UNITS_J_PER_MOL = KINETICS_CONSTANTS["units"]["energyJPerMol"]
CELSIUS_OFFSET_K = KINETICS_CONSTANTS["conversions"]["celsiusOffset_K"]

RATE_LAW_FORMS: List[Dict[str, Any]] = [
    {
        "order": 0,
        "name": "Zero order",
        "rateLaw": "rate = k",
        "integrated": "[A] = [A]0 - k t",
        "linearForm": "[A] = -k t + [A]0",
        "plot": "[A] versus t",
        "slope": "-k",
        "halfLife": "t1/2 = [A]0 / (2k)",
        "unitsOfK": "M s^-1",
    },
    {
        "order": 1,
        "name": "First order",
        "rateLaw": "rate = k[A]",
        "integrated": "[A] = [A]0 exp(-k t)",
        "linearForm": "ln[A] = -k t + ln[A]0",
        "plot": "ln[A] versus t",
        "slope": "-k",
        "halfLife": "t1/2 = ln 2 / k",
        "unitsOfK": "s^-1",
    },
    {
        "order": 2,
        "name": "Second order",
        "rateLaw": "rate = k[A]^2",
        "integrated": "1/[A] = 1/[A]0 + k t",
        "linearForm": "1/[A] = k t + 1/[A]0",
        "plot": "1/[A] versus t",
        "slope": "k",
        "halfLife": "t1/2 = 1 / (k [A]0)",
        "unitsOfK": "M^-1 s^-1",
    },
]


# ---------------------------------------------------------------------------
# Small helpers: errors, numbers, formatting
# ---------------------------------------------------------------------------

def _failure(code: str, error: str, **extra: Any) -> Dict[str, Any]:
    out: Dict[str, Any] = {"ok": False, "code": code, "error": error}
    out.update(extra)
    return out


def _is_num(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(float(v))


def _clean_number(x: float) -> float:
    x = float(x)
    if not math.isfinite(x):
        return x
    if x == 0:
        return 0.0
    return float(f"{x:.12g}")


def _clean_order(x: float) -> float:
    x = float(x)
    if not math.isfinite(x):
        return x
    rounded = round(x)
    if abs(x - rounded) < 1e-9:
        return float(rounded)
    for d in (2, 3, 4, 5, 6, 8, 10):
        n = round(x * d)
        if abs(x - n / d) < 1e-9:
            return _clean_number(n / d)
    return _clean_number(x)


def format_number(x: Any, sig: int = 4) -> str:
    """Compact significant-figure formatting shared by text results."""
    if not isinstance(x, (int, float)) or isinstance(x, bool) or not math.isfinite(float(x)):
        return str(x)
    x = float(x)
    if x == 0:
        return "0"
    negative = x < 0
    a = abs(x)
    exp = math.floor(math.log10(a))
    if -4 <= exp < sig:
        decimals = max(0, sig - 1 - exp)
        body = f"{a:.{decimals}f}"
        if "." in body:
            body = body.rstrip("0").rstrip(".")
    else:
        s = f"{a:.{sig - 1}e}"
        mantissa, exponent = s.split("e")
        body = f"{mantissa}e{int(exponent)}"
    return ("-" if negative else "") + body


def format_exponent(x: Any) -> str:
    """Formats an order or unit exponent, preferring exact simple fractions."""
    if not _is_num(x):
        return str(x)
    x = float(x)
    rounded = round(x)
    if abs(x - rounded) < 1e-9:
        return str(int(rounded))
    for d in (2, 3, 4, 5, 6):
        n = round(x * d)
        if abs(x - n / d) < 1e-9:
            return f"{int(n)}/{d}"
    return format_number(x, 4)


def _exp_text(x: Any) -> str:
    s = format_exponent(x)
    return f"({s})" if "/" in s else s


def _format_coefficient(c: float) -> str:
    if abs(c - round(c)) < 1e-12:
        return str(int(round(c)))
    return format_number(c, 6)


def species_to_latex(species: Any) -> str:
    """Converts a species formula to upright LaTeX with subscripts and charges."""
    s = re.sub(r"\s+", "", str(species if species is not None else "").strip())
    base = s
    charge = ""
    explicit = re.match(r"^(.*?)\^\{?(\d*)([+-])\}?$", s)
    if explicit:
        base = explicit.group(1)
        magnitude = explicit.group(2) or ""
        sign = explicit.group(3)
        charge = sign if magnitude in ("", "1") else f"{magnitude}{sign}"
    else:
        tail = re.match(r"^(.*?)(\d*)([+-])$", s)
        if tail:
            pre, digits, sign = tail.group(1), tail.group(2), tail.group(3)
            if digits and (re.match(r"^[A-Z][a-z]?$", pre) or re.search(r"[\])]$", pre)):
                base = pre
                charge = sign if digits == "1" else f"{digits}{sign}"
            else:
                base = pre + digits
                charge = sign
    out = ""
    i = 0
    while i < len(base):
        ch = base[i]
        if "A" <= ch <= "Z":
            sym = ch
            i += 1
            if i < len(base) and "a" <= base[i] <= "z":
                sym += base[i]
                i += 1
            out += sym
        elif "0" <= ch <= "9":
            j = i
            while j < len(base) and "0" <= base[j] <= "9":
                j += 1
            digits = base[i:j]
            out += f"_{digits}" if len(digits) == 1 else f"_{{{digits}}}"
            i = j
        elif ch in ("·", ".", "⋅"):
            out += "\\cdot "
            i += 1
        else:
            out += ch
            i += 1
    if charge:
        return f"\\mathrm{{{out}^{{{charge}}}}}"
    return f"\\mathrm{{{out}}}"


# ---------------------------------------------------------------------------
# Units
# ---------------------------------------------------------------------------

def _resolve_time_unit(unit: Any) -> Dict[str, Any]:
    u = "s" if unit is None else str(unit)
    if u not in TIME_UNITS_SECONDS:
        return _failure("UNKNOWN_UNIT", f'Unknown time unit "{u}". Supported: {", ".join(TIME_UNITS_SECONDS.keys())}.')
    return {"ok": True, "unit": u, "seconds": TIME_UNITS_SECONDS[u]}


def _resolve_concentration_unit(unit: Any) -> Dict[str, Any]:
    u = "M" if unit is None else str(unit)
    if u == "µM":
        u = "uM"
    if u == "mol/L":
        u = "M"
    if u not in CONCENTRATION_UNITS_MOLAR:
        return _failure("UNKNOWN_UNIT", f'Unknown concentration unit "{u}". Supported: {", ".join(CONCENTRATION_UNITS_MOLAR.keys())}.')
    return {"ok": True, "unit": u, "molar": CONCENTRATION_UNITS_MOLAR[u]}


def _resolve_energy_unit(unit: Any) -> Dict[str, Any]:
    u = "kJ/mol" if unit is None else str(unit).strip()
    aliases = {"J": "J/mol", "kJ": "kJ/mol", "cal": "cal/mol", "kcal": "kcal/mol"}
    u = aliases.get(u, u)
    if u not in ENERGY_UNITS_J_PER_MOL:
        return _failure("UNKNOWN_UNIT", f'Unknown energy unit "{u}". Supported: J/mol, kJ/mol, cal/mol, kcal/mol, eV.')
    return {"ok": True, "unit": u, "joulesPerMol": ENERGY_UNITS_J_PER_MOL[u]}


def _resolve_temperature_unit(unit: Any) -> Dict[str, Any]:
    u = "K" if unit is None else str(unit).strip()
    if u in ("°C", "C", "celsius", "Celsius"):
        u = "C"
    if u not in ("K", "C"):
        return _failure("UNKNOWN_UNIT", f'Unknown temperature unit "{u}". Supported: K, C.')
    return {"ok": True, "unit": u}


def _to_kelvin(value: Any, unit: str) -> Dict[str, Any]:
    if not _is_num(value):
        return _failure("INVALID_INPUT", "Temperature must be a finite number.")
    t = float(value) + CELSIUS_OFFSET_K if unit == "C" else float(value)
    if not (t > 0):
        return _failure("INVALID_INPUT", "Temperature must be above absolute zero (0 K).")
    return {"ok": True, "kelvin": t}


def _from_kelvin(kelvin: float, unit: str) -> float:
    return kelvin - CELSIUS_OFFSET_K if unit == "C" else kelvin


def k_unit_for_order(order: Any, opts: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Unit of a rate constant for an overall order."""
    opts = opts or {}
    if not _is_num(order):
        return _failure("INVALID_INPUT", "Order must be a finite number.")
    t = _resolve_time_unit(opts.get("timeUnit"))
    if not t["ok"]:
        return t
    c = _resolve_concentration_unit(opts.get("concentrationUnit"))
    if not c["ok"]:
        return c
    exponent = _clean_number(1 - float(order))
    exp_text = format_exponent(exponent)
    exp_latex = format_exponent(exponent)
    if abs(exponent) < 1e-12:
        symbol = f"{t['unit']}^-1"
        latex = f"\\mathrm{{{t['unit']}^{{-1}}}}"
    elif abs(exponent - 1) < 1e-12:
        symbol = f"{c['unit']}·{t['unit']}^-1"
        latex = f"\\mathrm{{{c['unit']}\\,{t['unit']}^{{-1}}}}"
    elif float(exponent).is_integer():
        symbol = f"{c['unit']}^{exp_text}·{t['unit']}^-1"
        latex = f"\\mathrm{{{c['unit']}^{{{exp_latex}}}\\,{t['unit']}^{{-1}}}}"
    else:
        symbol = f"{c['unit']}^({exp_text})·{t['unit']}^-1"
        latex = f"\\mathrm{{{c['unit']}^{{{exp_latex}}}\\,{t['unit']}^{{-1}}}}"
    return {
        "ok": True,
        "order": _clean_number(float(order)),
        "timeUnit": t["unit"],
        "concentrationUnit": c["unit"],
        "exponent": exponent,
        "symbol": symbol,
        "latex": latex,
        "description": f"Rate constant units for overall order {format_exponent(order)}: {symbol}",
    }


def _rate_unit_info(opts: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    opts = opts or {}
    t = _resolve_time_unit(opts.get("timeUnit"))
    if not t["ok"]:
        return t
    c = _resolve_concentration_unit(opts.get("concentrationUnit"))
    if not c["ok"]:
        return c
    return {
        "ok": True,
        "symbol": f"{c['unit']}/{t['unit']}",
        "latex": f"\\mathrm{{{c['unit']}\\,{t['unit']}^{{-1}}}}",
        "timeUnit": t["unit"],
        "concentrationUnit": c["unit"],
    }


def convert_k(input: Any) -> Dict[str, Any]:
    """Converts a rate constant between concentration/time unit systems."""
    if not isinstance(input, dict):
        return _failure("INVALID_INPUT", "Expected an options object.")
    k = input.get("k")
    order = input.get("order")
    frm = input.get("from")
    to = input.get("to")
    if not _is_num(k) or k <= 0:
        return _failure("INVALID_INPUT", "Rate constant k must be a positive finite number.")
    if not _is_num(order):
        return _failure("INVALID_INPUT", "Order must be a finite number.")
    if not isinstance(frm, dict) or not isinstance(to, dict):
        return _failure("INVALID_INPUT", 'Both "from" and "to" unit sets are required.')
    f_t = _resolve_time_unit(frm.get("timeUnit"))
    if not f_t["ok"]:
        return f_t
    f_c = _resolve_concentration_unit(frm.get("concentrationUnit"))
    if not f_c["ok"]:
        return f_c
    t_t = _resolve_time_unit(to.get("timeUnit"))
    if not t_t["ok"]:
        return t_t
    t_c = _resolve_concentration_unit(to.get("concentrationUnit"))
    if not t_c["ok"]:
        return t_c
    conc_factor = (t_c["molar"] / f_c["molar"]) ** (float(order) - 1)
    time_factor = t_t["seconds"] / f_t["seconds"]
    factor = _clean_number(conc_factor * time_factor)
    value = _clean_number(float(k) * factor)
    from_unit = k_unit_for_order(order, {"timeUnit": f_t["unit"], "concentrationUnit": f_c["unit"]})
    to_unit = k_unit_for_order(order, {"timeUnit": t_t["unit"], "concentrationUnit": t_c["unit"]})
    return {
        "ok": True,
        "value": value,
        "factor": factor,
        "order": _clean_number(float(order)),
        "fromUnit": from_unit["symbol"],
        "toUnit": to_unit["symbol"],
        "k": k,
        "steps": [
            {"title": "Units of a rate constant", "detail": f"k has units (concentration)^(1 - n) (time)^-1 with n = {format_exponent(order)}."},
            {"title": "Concentration conversion", "detail": f"({t_c['unit']} / {f_c['unit']})^(n - 1) = {format_number(conc_factor, 6)}"},
            {"title": "Time conversion", "detail": f"({t_t['unit']} / {f_t['unit']})^-1 = {format_number(time_factor, 6)}"},
            {"title": "Result", "detail": f"{format_number(k, 6)} {from_unit['symbol']} = {format_number(value, 6)} {to_unit['symbol']}"},
        ],
        "summary": f"{format_number(k, 6)} {from_unit['symbol']} = {format_number(value, 6)} {to_unit['symbol']}",
    }


def convert_rate(input: Any) -> Dict[str, Any]:
    """Converts a reaction rate between concentration/time unit systems."""
    if not isinstance(input, dict):
        return _failure("INVALID_INPUT", "Expected an options object.")
    rate = input.get("rate")
    frm = input.get("from")
    to = input.get("to")
    if not _is_num(rate) or rate < 0:
        return _failure("INVALID_INPUT", "Rate must be a non-negative finite number.")
    if not isinstance(frm, dict) or not isinstance(to, dict):
        return _failure("INVALID_INPUT", 'Both "from" and "to" unit sets are required.')
    f_t = _resolve_time_unit(frm.get("timeUnit"))
    if not f_t["ok"]:
        return f_t
    f_c = _resolve_concentration_unit(frm.get("concentrationUnit"))
    if not f_c["ok"]:
        return f_c
    t_t = _resolve_time_unit(to.get("timeUnit"))
    if not t_t["ok"]:
        return t_t
    t_c = _resolve_concentration_unit(to.get("concentrationUnit"))
    if not t_c["ok"]:
        return t_c
    factor = (f_c["molar"] / t_c["molar"]) * (t_t["seconds"] / f_t["seconds"])
    value = _clean_number(float(rate) * factor)
    from_unit = _rate_unit_info({"timeUnit": f_t["unit"], "concentrationUnit": f_c["unit"]})
    to_unit = _rate_unit_info({"timeUnit": t_t["unit"], "concentrationUnit": t_c["unit"]})
    return {
        "ok": True,
        "value": value,
        "factor": _clean_number(factor),
        "fromUnit": from_unit["symbol"],
        "toUnit": to_unit["symbol"],
        "rate": rate,
        "steps": [
            {"title": "Rate units", "detail": f"A rate is an amount of concentration per unit time: {from_unit['symbol']}."},
            {"title": "Convert", "detail": f"{format_number(rate, 6)} {from_unit['symbol']} × {format_number(factor, 6)} = {format_number(value, 6)} {to_unit['symbol']}"},
        ],
        "summary": f"{format_number(rate, 6)} {from_unit['symbol']} = {format_number(value, 6)} {to_unit['symbol']}",
    }


# ---------------------------------------------------------------------------
# Reaction equations (stoichiometric coefficients, species, states)
# ---------------------------------------------------------------------------

def _split_reaction_side(text: Any) -> List[str]:
    s = str(text if text is not None else "").strip()
    if not s:
        return []
    if re.search(r"\s\+\s", s):
        return [x.strip() for x in re.split(r"\s+\+\s+", s) if x.strip()]
    out: List[str] = []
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
            if prev != "^" and re.match(r"[A-Za-z0-9([]", nxt or ""):
                if cur.strip():
                    out.append(cur.strip())
                cur = ""
                continue
        cur += ch
    if cur.strip():
        out.append(cur.strip())
    return out


def _parse_species_token(token: str) -> Dict[str, Any]:
    s = str(token).strip()
    state = None
    m_state = re.search(r"\((s|l|g|aq|cr|am)\)$", s)
    if m_state:
        state = m_state.group(1)
        s = s[: len(s) - len(m_state.group(0))].strip()
    coefficient = 1.0
    m_coef = re.match(r"^(\d+(?:\.\d+)?)\s*", s)
    if m_coef:
        coefficient = float(m_coef.group(1))
        s = s[len(m_coef.group(0)):].strip()
    s = re.sub(r"\s+", "", s)
    if not s:
        return _failure("PARSE_ERROR", f'Could not read a species from "{token}".')
    if not (coefficient > 0):
        return _failure("PARSE_ERROR", f'Coefficient must be positive in "{token}".')
    return {"ok": True, "coefficient": coefficient, "species": s, "state": state}


def _format_species_token(part: Dict[str, Any]) -> str:
    coef = "" if abs(part["coefficient"] - 1) < 1e-12 else _format_coefficient(part["coefficient"])
    state = f"({part['state']})" if part.get("state") else ""
    return f"{coef}{part['species']}{state}"


def parse_equation(input: Any) -> Dict[str, Any]:
    """Parses a reaction equation into reactants, products, states and arrow type."""
    if not isinstance(input, str) or not input.strip():
        return _failure("PARSE_ERROR", "Equation must be a non-empty string.")
    text = input.strip()
    ce = re.match(r"^\\ce\s*\{([\s\S]*)\}$", text)
    if ce:
        text = ce.group(1).strip()
    text = re.sub(r"\\longrightarrow|\\rightarrow|\\to\b", "→", text)
    text = re.sub(r"\\rightleftharpoons|\\leftrightharpoons|\\leftrightarrow", "⇌", text)
    text = re.sub(r"\\leftarrow|\\gets\b", "←", text)
    arrow_match = re.search(r"(<=>|<->|<--|-->|⟶|⇌|⇄|→|←|->|<-|=>)", text)
    if not arrow_match:
        return _failure("PARSE_ERROR", 'No reaction arrow found. Use e.g. "2NO + O2 -> 2NO2".')
    raw_arrow = arrow_match.group(0)
    if raw_arrow in ("<--", "<-", "←"):
        return _failure("PARSE_ERROR", "Left-pointing arrows are not supported; write the reaction in the forward direction.")
    left_text = text[: arrow_match.start()].strip()
    right_text = text[arrow_match.end():].strip()
    right_text = re.sub(r"^(?:\[[^\]]*\]\s*)+", "", right_text).strip()
    if not left_text or not right_text:
        return _failure("PARSE_ERROR", "Both sides of the equation must contain at least one species.")
    reversible = raw_arrow in ("<=>", "<->", "⇌", "⇄")
    arrow = "⇌" if reversible else "→"

    def parse_side(side_text: str) -> Dict[str, Any]:
        tokens = _split_reaction_side(side_text)
        if not tokens:
            return _failure("PARSE_ERROR", f'Empty side in "{side_text}".')
        out = []
        for tok in tokens:
            parsed = _parse_species_token(tok)
            if not parsed["ok"]:
                return parsed
            out.append({"coefficient": parsed["coefficient"], "species": parsed["species"], "state": parsed["state"]})
        return {"ok": True, "parts": out}

    left = parse_side(left_text)
    if not left["ok"]:
        return left
    right = parse_side(right_text)
    if not right["ok"]:
        return right
    lhs = " + ".join(_format_species_token(p) for p in left["parts"])
    rhs = " + ".join(_format_species_token(p) for p in right["parts"])
    equation = f"{lhs} {arrow} {rhs}"
    return {
        "ok": True,
        "reactants": left["parts"],
        "products": right["parts"],
        "arrow": arrow,
        "reversible": reversible,
        "text": equation,
        "latex": f"\\ce{{{equation}}}",
    }


def _reaction_species_order(parsed: Dict[str, Any]) -> List[str]:
    seen = set()
    order: List[str] = []
    for part in parsed["reactants"]:
        if part["species"] not in seen:
            seen.add(part["species"])
            order.append(part["species"])
    return order


# ---------------------------------------------------------------------------
# Rate-law expressions
# ---------------------------------------------------------------------------

def _parse_orders(orders: Any) -> Dict[str, Any]:
    if orders is None:
        return _failure("INVALID_INPUT", "Rate-law orders are required.")
    terms: List[Dict[str, Any]] = []
    if isinstance(orders, list):
        for item in orders:
            if not isinstance(item, dict) or not isinstance(item.get("species"), str):
                return _failure("INVALID_INPUT", "Each order entry must look like { species, order }.")
            terms.append({"species": item["species"].strip(), "order": item.get("order")})
    elif isinstance(orders, dict):
        for species, order in orders.items():
            terms.append({"species": str(species).strip(), "order": order})
    else:
        return _failure("INVALID_INPUT", "Orders must be an object mapping species to order or an array of { species, order }.")
    if not terms:
        return _failure("INVALID_INPUT", "At least one rate-law term is required.")
    seen = set()
    for term in terms:
        if not term["species"]:
            return _failure("INVALID_INPUT", "Species names in a rate law cannot be empty.")
        if term["species"] in seen:
            return _failure("INVALID_INPUT", f'Duplicate order for species "{term["species"]}".')
        seen.add(term["species"])
        if not _is_num(term["order"]):
            return _failure("INVALID_INPUT", f'Order for "{term["species"]}" must be a finite number.')
        term["order"] = _clean_order(float(term["order"]))
    return {"ok": True, "terms": terms}


def _constant_latex(symbol: str) -> str:
    if symbol == "k":
        return "k"
    idx = symbol.find("_")
    if idx > 0:
        return f"{symbol[:idx]}_{{\\mathrm{{{symbol[idx + 1:]}}}}}"
    return f"\\mathrm{{{symbol}}}"


def _rate_law_expression(terms: Sequence[Dict[str, Any]], constant_symbol: str = "k") -> Dict[str, str]:
    positive = [t for t in terms if t["order"] > 0]
    negative = [t for t in terms if t["order"] < 0]

    def term_text(t: Dict[str, Any]) -> str:
        exp = abs(t["order"])
        return f"[{t['species']}]" if exp == 1 else f"[{t['species']}]^{_exp_text(exp)}"

    def term_latex(t: Dict[str, Any]) -> str:
        exp = abs(t["order"])
        if exp == 1:
            return f"[{species_to_latex(t['species'])}]"
        return f"[{species_to_latex(t['species'])}]^{{{format_exponent(exp)}}}"

    num_text = "".join(term_text(t) for t in positive)
    den_text = "".join(term_text(t) for t in negative)
    num_latex = "".join(term_latex(t) for t in positive)
    den_latex = "".join(term_latex(t) for t in negative)
    expression = f"rate = {constant_symbol}{num_text}"
    if den_text:
        den_wrapped = f"({den_text})" if len(negative) > 1 else den_text
        expression += "/" + den_wrapped
    latex = f"\\mathrm{{rate}} = {_constant_latex(constant_symbol)}{num_latex}"
    if den_latex:
        latex = f"\\mathrm{{rate}} = \\dfrac{{{_constant_latex(constant_symbol)}{num_latex}}}{{{den_latex}}}"
    return {"expression": expression, "latex": latex}


def rate_law(input: Any) -> Dict[str, Any]:
    """Builds the rate-law expression and units from a reaction and empirical orders."""
    if not isinstance(input, dict):
        return _failure("INVALID_INPUT", "Expected an options object.")
    parsed_orders = _parse_orders(input.get("orders"))
    if not parsed_orders["ok"]:
        return parsed_orders
    reaction = None
    reactant_order: List[str] = []
    if input.get("reaction") is not None:
        reaction = parse_equation(input["reaction"])
        if not reaction["ok"]:
            return reaction
        reactant_order = _reaction_species_order(reaction)
        provided = {t["species"]: t for t in parsed_orders["terms"]}
        missing = [sp for sp in reactant_order if sp not in provided]
        if missing:
            return _failure("INVALID_INPUT", f"Missing rate-law order for reactant{'s' if len(missing) > 1 else ''}: {', '.join(missing)}.")
        sorted_terms = [provided[sp] for sp in reactant_order]
        extras = sorted((t for t in parsed_orders["terms"] if t["species"] not in reactant_order), key=lambda t: t["species"])
        parsed_orders["terms"] = sorted_terms + extras
    else:
        parsed_orders["terms"].sort(key=lambda t: t["species"])
    terms = []
    for t in parsed_orders["terms"]:
        coef = None
        if reaction:
            for r in reaction["reactants"]:
                if r["species"] == t["species"]:
                    coef = r["coefficient"]
                    break
        terms.append({"species": t["species"], "order": t["order"], "reactantCoefficient": coef})
    overall_order = _clean_order(sum(t["order"] for t in terms))
    units = k_unit_for_order(overall_order, input)
    if not units["ok"]:
        return units
    rendered = _rate_law_expression(terms, input.get("constantSymbol") or "k")
    orders = {t["species"]: t["order"] for t in terms}
    steps = [
        {"title": "Rate law", "detail": rendered["expression"]},
        {"title": "Overall order", "detail": f"Sum the exponents: {' + '.join(format_exponent(t['order']) for t in terms)} = {format_exponent(overall_order)}."},
        {"title": "Units of k", "detail": f"For overall order {format_exponent(overall_order)}, k has units {units['symbol']}."},
    ]
    return {
        "ok": True,
        "reaction": reaction["text"] if reaction else None,
        "terms": terms,
        "orders": orders,
        "overallOrder": overall_order,
        "expression": rendered["expression"],
        "latex": rendered["latex"],
        "kUnit": {"symbol": units["symbol"], "latex": units["latex"], "timeUnit": units["timeUnit"], "concentrationUnit": units["concentrationUnit"]},
        "steps": steps,
        "summary": f"{rendered['expression']} (overall order {format_exponent(overall_order)})",
    }


def evaluate_rate_law(input: Any) -> Dict[str, Any]:
    """Evaluates a rate law at given concentrations."""
    if not isinstance(input, dict):
        return _failure("INVALID_INPUT", "Expected an options object.")
    k = input.get("k")
    concentrations = input.get("concentrations")
    if not _is_num(k) or k < 0:
        return _failure("INVALID_INPUT", "Rate constant k must be a non-negative finite number.")
    if not isinstance(concentrations, dict):
        return _failure("INVALID_INPUT", "concentrations must be an object mapping species to concentration.")
    parsed_orders = _parse_orders(input.get("orders"))
    if not parsed_orders["ok"]:
        return parsed_orders
    terms = parsed_orders["terms"]
    for t in terms:
        if t["species"] not in concentrations:
            return _failure("INVALID_INPUT", f'Concentration missing for species "{t["species"]}".')
        c = concentrations[t["species"]]
        if not _is_num(c) or c < 0:
            return _failure("INVALID_INPUT", f'Concentration for "{t["species"]}" must be a non-negative finite number.')
        if c == 0 and t["order"] < 0:
            return _failure("NO_SOLUTION", f'Zero concentration for "{t["species"]}" with negative order {format_exponent(t["order"])} is undefined.')
    rate = float(k)
    factor_parts = []
    terms_out = []
    for t in terms:
        c = float(concentrations[t["species"]])
        contribution = c ** t["order"]
        rate *= contribution
        factor_parts.append(format_number(c, 6) if t["order"] == 1 else f"{format_number(c, 6)}^{_exp_text(t['order'])}")
        terms_out.append({"species": t["species"], "order": t["order"], "concentration": c, "contribution": _clean_number(contribution)})
    rate = _clean_number(rate)
    overall_order = _clean_order(sum(t["order"] for t in terms))
    units = _rate_unit_info(input)
    if not units["ok"]:
        return units
    k_units = k_unit_for_order(overall_order, input)
    if terms_out:
        substitution = (
            f"rate = {format_number(k, 6)} × "
            + " × ".join(f"[{t['species']}]" if t["order"] == 1 else f"[{t['species']}]^{_exp_text(t['order'])}" for t in terms_out)
            + f" = {format_number(k, 6)} × " + " × ".join(factor_parts) + f" = {format_number(rate, 6)} {units['symbol']}"
        )
    else:
        substitution = f"rate = {format_number(rate, 6)} {units['symbol']}"
    return {
        "ok": True,
        "rate": rate,
        "units": units["symbol"],
        "latexUnits": units["latex"],
        "k": k,
        "orders": {t["species"]: t["order"] for t in terms},
        "overallOrder": overall_order,
        "terms": terms_out,
        "kUnit": k_units["symbol"] if k_units["ok"] else None,
        "substitution": substitution,
        "steps": [
            {"title": "Substitute concentrations", "detail": substitution},
            {"title": "Result", "detail": f"rate = {format_number(rate, 6)} {units['symbol']}"},
        ],
        "summary": f"rate = {format_number(rate, 6)} {units['symbol']}",
    }


def rate_change_factor(input: Any) -> Dict[str, Any]:
    """Multiplicative change in rate when concentrations are scaled."""
    if not isinstance(input, dict):
        return _failure("INVALID_INPUT", "Expected an options object.")
    parsed_orders = _parse_orders(input.get("orders"))
    if not parsed_orders["ok"]:
        return parsed_orders
    changes = input.get("changes")
    if not isinstance(changes, dict):
        return _failure("INVALID_INPUT", "changes must be an object mapping species to concentration factors.")
    factor = 1.0
    parts = []
    for t in parsed_orders["terms"]:
        f = 1.0
        if t["species"] in changes:
            f = changes[t["species"]]
            if not _is_num(f) or f < 0:
                return _failure("INVALID_INPUT", f'Change factor for "{t["species"]}" must be a non-negative finite number.')
            if f == 0 and t["order"] < 0:
                return _failure("NO_SOLUTION", f'A zero factor for "{t["species"]}" with negative order {format_exponent(t["order"])} is undefined.')
        contribution = float(f) ** t["order"]
        factor *= contribution
        if f != 1:
            parts.append(f"{format_number(f, 6)}^{_exp_text(t['order'])}")
    factor = _clean_number(factor)
    extra: Dict[str, Any] = {}
    if input.get("rate") is not None:
        if not _is_num(input["rate"]) or input["rate"] < 0:
            return _failure("INVALID_INPUT", "rate must be a non-negative finite number.")
        extra["originalRate"] = input["rate"]
        extra["newRate"] = _clean_number(float(input["rate"]) * factor)
    steps = []
    if parts:
        steps.append({"title": "Scale each concentration term", "detail": f"The rate is multiplied by {' × '.join(parts)}."})
    else:
        steps.append({"title": "No concentration changes", "detail": "All concentration factors are 1, so the rate is unchanged."})
    new_rate_suffix = ""
    new_rate_summary = ""
    if "newRate" in extra:
        new_rate_suffix = f"; new rate = {format_number(extra['newRate'], 6)}"
        new_rate_summary = f" (new rate {format_number(extra['newRate'], 6)})"
    steps.append({"title": "Result", "detail": f"Rate factor = {format_number(factor, 6)}{new_rate_suffix}."})
    return {
        "ok": True,
        "factor": factor,
        **extra,
        "steps": steps,
        "summary": f"The rate changes by a factor of {format_number(factor, 6)}{new_rate_summary}.",
    }


def average_rate(input: Any) -> Dict[str, Any]:
    """Average rate over a time interval from two concentration readings."""
    if not isinstance(input, dict):
        return _failure("INVALID_INPUT", "Expected an options object.")
    frm = input.get("from")
    to = input.get("to")
    if not isinstance(frm, dict) or not isinstance(to, dict):
        return _failure("INVALID_INPUT", "from and to must look like { t, c } (time and concentration).")
    if not all(_is_num(v) for v in (frm.get("t"), frm.get("c"), to.get("t"), to.get("c"))):
        return _failure("INVALID_INPUT", "Times and concentrations must be finite numbers.")
    if not (to["t"] > frm["t"]):
        return _failure("INVALID_INPUT", "The final time must be greater than the initial time.")
    coefficient = 1 if input.get("coefficient") is None else input.get("coefficient")
    if not _is_num(coefficient) or coefficient <= 0:
        return _failure("INVALID_INPUT", "coefficient must be a positive finite number.")
    role = "reactant" if input.get("role") is None else str(input.get("role")).lower()
    if role not in ("reactant", "product"):
        return _failure("INVALID_INPUT", 'role must be "reactant" or "product".')
    if input.get("timeUnit") or input.get("concentrationUnit"):
        units = _rate_unit_info(input)
    else:
        units = {"ok": True, "symbol": "M/s", "latex": "\\mathrm{M\\,s^{-1}}", "timeUnit": "s", "concentrationUnit": "M"}
    if not units["ok"]:
        return units
    delta_t = float(to["t"]) - float(frm["t"])
    delta_c = float(to["c"]) - float(frm["c"])
    change_rate = _clean_number(delta_c / delta_t)
    species_rate = _clean_number(-change_rate if role == "reactant" else change_rate)
    reaction_rate = _clean_number(species_rate / float(coefficient))
    warnings = []
    if species_rate < 0:
        warnings.append(f"The concentration moved in the direction opposite to a {role}; check the data or the role.")
    return {
        "ok": True,
        "role": role,
        "coefficient": coefficient,
        "deltaT": _clean_number(delta_t),
        "deltaC": _clean_number(delta_c),
        "changeRate": change_rate,
        "speciesRate": species_rate,
        "reactionRate": reaction_rate,
        "units": units["symbol"],
        "warnings": warnings,
        "steps": [
            {"title": "Interval", "detail": f"Δt = {format_number(to['t'], 6)} - {format_number(frm['t'], 6)} = {format_number(delta_t, 6)} {units['timeUnit']}; Δc = {format_number(to['c'], 6)} - {format_number(frm['c'], 6)} = {format_number(delta_c, 6)} {units['concentrationUnit']}."},
            {"title": "Rate of change of the species", "detail": f"Δc/Δt = {format_number(change_rate, 6)} {units['symbol']}; for a {role}, the rate of {'disappearance' if role == 'reactant' else 'formation'} is {format_number(species_rate, 6)} {units['symbol']}."},
            {"title": "Reaction rate", "detail": f"Divide by the stoichiometric coefficient {_format_coefficient(coefficient)}: reaction rate = {format_number(reaction_rate, 6)} {units['symbol']}."},
        ],
        "summary": f"Average reaction rate = {format_number(reaction_rate, 6)} {units['symbol']} over {format_number(delta_t, 6)} {units['timeUnit']}.",
    }


def stoichiometric_rates(input: Any) -> Dict[str, Any]:
    """Signed rates of change of every species from one species' rate."""
    if not isinstance(input, dict):
        return _failure("INVALID_INPUT", "Expected an options object.")
    parsed = parse_equation(input.get("reaction"))
    if not parsed["ok"]:
        return parsed
    given = input.get("given")
    if not isinstance(given, dict) or not isinstance(given.get("species"), str):
        return _failure("INVALID_INPUT", "given must look like { species, rate } or { species, rate, direction }.")
    if not _is_num(given.get("rate")) or given["rate"] < 0:
        return _failure("INVALID_INPUT", "given.rate must be a non-negative finite number.")
    signed_given = float(given["rate"])
    if given.get("direction") is not None:
        direction = str(given["direction"]).lower()
        if direction not in ("consumed", "formation", "formed", "produced", "reactant", "product"):
            return _failure("INVALID_INPUT", 'given.direction must be "consumed" or "formed".')
        signed_given = -signed_given if direction in ("consumed", "reactant") else signed_given
    net: Dict[str, float] = {}
    order: List[str] = []

    def add(parts: Iterable[Dict[str, Any]], sign: int) -> None:
        for part in parts:
            sp = part["species"]
            if sp not in net:
                net[sp] = 0.0
                order.append(sp)
            net[sp] += sign * part["coefficient"]

    add(parsed["reactants"], -1)
    add(parsed["products"], 1)
    if given["species"] not in net:
        return _failure("INVALID_INPUT", f'Species "{given["species"]}" is not present in the reaction.')
    nu = net[given["species"]]
    if not nu:
        return _failure("INVALID_INPUT", f'Species "{given["species"]}" cancels from the net reaction.')
    reaction_rate = _clean_number(signed_given / nu)
    rates = {sp: _clean_number(net[sp] * reaction_rate) for sp in order if net[sp] != 0}
    if input.get("timeUnit") or input.get("concentrationUnit"):
        units = _rate_unit_info(input)
    else:
        units = {"ok": True, "symbol": "M/s", "latex": "\\mathrm{M\\,s^{-1}}", "timeUnit": "s", "concentrationUnit": "M"}
    if not units["ok"]:
        return units
    return {
        "ok": True,
        "reaction": parsed["text"],
        "given": {"species": given["species"], "signedRate": _clean_number(signed_given), "coefficient": nu},
        "reactionRate": reaction_rate,
        "rates": rates,
        "units": units["symbol"],
        "steps": [
            {"title": "Relate species rates", "detail": "For aA + bB -> cC + dD, -(1/a)d[A]/dt = -(1/b)d[B]/dt = (1/c)d[C]/dt = (1/d)d[D]/dt = reaction rate."},
            {"title": "Divide by the stoichiometric coefficient", "detail": f"Reaction rate = ({format_number(signed_given, 6)}) / ({_format_coefficient(nu)}) = {format_number(reaction_rate, 6)} {units['symbol']}."},
            {"title": "Scale by each coefficient", "detail": ", ".join(f"{sp}: {format_number(net[sp] * reaction_rate, 6)}" for sp in order if net[sp] != 0)},
        ],
        "summary": f"Reaction rate = {format_number(reaction_rate, 6)} {units['symbol']}; " + ", ".join(f"{sp} {format_number(r, 6)}" for sp, r in rates.items()),
    }

# ---------------------------------------------------------------------------
# Linear regression and least squares
# ---------------------------------------------------------------------------

def _linear_regression(xs: Sequence[float], ys: Sequence[float]) -> Dict[str, Any]:
    n = len(xs)
    if n < 2:
        return _failure("INVALID_INPUT", "At least two data points are required for a linear fit.")
    if len(ys) != n:
        return _failure("INVALID_INPUT", "x and y arrays must have the same length.")
    for x, y in zip(xs, ys):
        if not _is_num(x) or not _is_num(y):
            return _failure("INVALID_INPUT", "Fit data must be finite numbers.")
    mean_x = sum(float(x) for x in xs) / n
    mean_y = sum(float(y) for y in ys) / n
    sxx = 0.0
    sxy = 0.0
    syy = 0.0
    for x, y in zip(xs, ys):
        dx = float(x) - mean_x
        dy = float(y) - mean_y
        sxx += dx * dx
        sxy += dx * dy
        syy += dy * dy
    if sxx == 0:
        return _failure("NO_SOLUTION", "The x values must not all be equal.")
    slope = sxy / sxx
    intercept = mean_y - slope * mean_x
    ss_res = 0.0
    for x, y in zip(xs, ys):
        pred = slope * float(x) + intercept
        r = float(y) - pred
        ss_res += r * r
    r2 = 1.0 if syy == 0 else 1.0 - ss_res / syy
    return {"ok": True, "slope": slope, "intercept": intercept, "r2": r2, "n": n, "meanX": mean_x, "meanY": mean_y, "sxx": sxx, "sxy": sxy, "syy": syy, "ssRes": ss_res}


def _solve_linear_system(matrix: List[List[float]], rhs: List[float]) -> Optional[List[float]]:
    n = len(rhs)
    a = [list(map(float, row)) + [float(rhs[i])] for i, row in enumerate(matrix)]
    for col in range(n):
        pivot = col
        for r in range(col + 1, n):
            if abs(a[r][col]) > abs(a[pivot][col]):
                pivot = r
        if abs(a[pivot][col]) < 1e-14:
            return None
        a[col], a[pivot] = a[pivot], a[col]
        for r in range(n):
            if r == col:
                continue
            factor = a[r][col] / a[col][col]
            if factor == 0:
                continue
            for c in range(col, n + 1):
                a[r][c] -= factor * a[col][c]
    x = [0.0] * n
    for i in range(n):
        x[i] = a[i][n] / a[i][i]
    return x


def _normalize_experiments(input: Any) -> Dict[str, Any]:
    if not isinstance(input, dict):
        return _failure("INVALID_INPUT", "Expected an options object.")
    raw = input.get("experiments")
    if not isinstance(raw, list) or len(raw) < 2:
        return _failure("INVALID_INPUT", "At least two experiments are required.")
    reserved = {"concentrations", "rate", "initialRate", "name", "run", "id", "note", "units"}
    runs = []
    for i, ex in enumerate(raw):
        if not isinstance(ex, dict):
            return _failure("INVALID_INPUT", f"Experiment {i + 1} must be an object.")
        rate = ex["rate"] if "rate" in ex else ex.get("initialRate")
        if not _is_num(rate) or rate <= 0:
            return _failure("INVALID_INPUT", f'Experiment {i + 1} needs a positive finite rate (use "rate" or "initialRate").')
        if isinstance(ex.get("concentrations"), dict):
            concentrations = dict(ex["concentrations"])
        else:
            concentrations = {key: value for key, value in ex.items() if key not in reserved}
        keys = list(concentrations.keys())
        if not keys:
            return _failure("INVALID_INPUT", f"Experiment {i + 1} has no concentrations.")
        for key in keys:
            c = concentrations[key]
            if not _is_num(c) or c < 0:
                return _failure("INVALID_INPUT", f'Concentration of "{key}" in experiment {i + 1} must be a non-negative finite number.')
        runs.append({"index": i + 1, "concentrations": concentrations, "rate": float(rate)})
    reactants_input = input.get("reactants")
    if reactants_input is not None:
        if not isinstance(reactants_input, list) or not reactants_input:
            return _failure("INVALID_INPUT", "reactants must be a non-empty array of species names.")
        reactants = [str(r).strip() for r in reactants_input]
    else:
        seen = set()
        reactants = []
        for run in runs:
            for key in run["concentrations"].keys():
                if key not in seen:
                    seen.add(key)
                    reactants.append(key)
    for run in runs:
        for r in reactants:
            if r not in run["concentrations"]:
                return _failure("INVALID_INPUT", f'Experiment {run["index"]} is missing a concentration for "{r}".')
    return {"ok": True, "runs": runs, "reactants": reactants}


def _default_units(input: Any) -> Dict[str, Any]:
    input = input if isinstance(input, dict) else {}
    t = _resolve_time_unit(input.get("timeUnit"))
    if not t["ok"]:
        return t
    c = _resolve_concentration_unit(input.get("concentrationUnit"))
    if not c["ok"]:
        return c
    return {"ok": True, "timeUnit": t["unit"], "concentrationUnit": c["unit"]}


# ---------------------------------------------------------------------------
# Method of initial rates
# ---------------------------------------------------------------------------

def orders_from_initial_rates(input: Any) -> Dict[str, Any]:
    """Determines reaction orders and k from a table of initial-rate experiments."""
    normalized = _normalize_experiments(input)
    if not normalized["ok"]:
        return normalized
    units = _default_units(input or {})
    if not units["ok"]:
        return units
    runs = normalized["runs"]
    reactants = normalized["reactants"]

    def same_concentration(a: float, b: float) -> bool:
        return abs(a - b) <= 1e-9 * max(1.0, abs(a), abs(b))

    orders: Dict[str, float] = {}
    pair_steps: List[Dict[str, str]] = []
    warnings: List[str] = []
    method = "ratios"
    fallback_needed = False
    pair_data: Dict[str, List[Dict[str, Any]]] = {}
    for r in reactants:
        pairs = []
        for i in range(len(runs)):
            for j in range(i + 1, len(runs)):
                same_others = True
                for other in reactants:
                    if other == r:
                        continue
                    a = runs[i]["concentrations"][other]
                    b = runs[j]["concentrations"][other]
                    if not same_concentration(a, b):
                        same_others = False
                        break
                if not same_others:
                    continue
                ci = runs[i]["concentrations"][r]
                cj = runs[j]["concentrations"][r]
                if ci == cj or not (ci > 0) or not (cj > 0):
                    continue
                if not (runs[i]["rate"] > 0) or not (runs[j]["rate"] > 0):
                    continue
                order = math.log(runs[j]["rate"] / runs[i]["rate"]) / math.log(cj / ci)
                pairs.append({"i": i, "j": j, "order": order})
        pair_data[r] = pairs
        if not pairs:
            fallback_needed = True
    if not fallback_needed:
        for r in reactants:
            pairs = pair_data[r]
            values = [p["order"] for p in pairs]
            mean = sum(values) / len(values)
            orders[r] = _clean_order(mean)
            spread = max(values) - min(values)
            if spread > 1e-6:
                warnings.append(f'Orders for "{r}" differ between run pairs by {format_number(spread, 3)}; using their average.')
            for p in pairs:
                held_text = []
                for other in reactants:
                    if other == r:
                        continue
                    held_text.append(f"{other} = {format_number(runs[p['i']]['concentrations'][other], 6)} {units['concentrationUnit']}")
                held_prefix = (" ".join(held_text) + " held constant. ") if held_text else ""
                pair_steps.append({
                    "title": f"Order in {r}: compare runs {p['i'] + 1} and {p['j'] + 1}",
                    "detail": f"{held_prefix}rate ratio = {format_number(runs[p['j']]['rate'] / runs[p['i']]['rate'], 6)}, concentration ratio = {format_number(runs[p['j']]['concentrations'][r] / runs[p['i']]['concentrations'][r], 6)}; order = ln(rate ratio) / ln(concentration ratio) = {format_number(p['order'], 6)}.",
                })
    else:
        method = "least_squares"
        valid_runs = [run for run in runs if all(run["concentrations"][r] > 0 for r in reactants)]
        p = len(reactants) + 1
        if len(valid_runs) < p:
            missing = [r for r in reactants if not pair_data[r]]
            return _failure(
                "INVALID_INPUT",
                f"Cannot isolate the order in {', '.join(missing)}: no pair of runs holds the other reactants constant, and there are not enough runs with positive concentrations for a least-squares fit.",
            )
        xtx = [[0.0] * p for _ in range(p)]
        xty = [0.0] * p
        for run in valid_runs:
            row = [1.0] + [math.log(run["concentrations"][r]) for r in reactants]
            y = math.log(run["rate"])
            for a in range(p):
                xty[a] += row[a] * y
                for b in range(p):
                    xtx[a][b] += row[a] * row[b]
        beta = _solve_linear_system(xtx, xty)
        if beta is None:
            return _failure("NO_SOLUTION", "The initial-rate experiments do not vary the concentrations independently enough to determine every order.")
        for k, r in enumerate(reactants):
            orders[r] = _clean_order(beta[k + 1])
        fit_terms = " + ".join(f"{format_exponent(beta[idx + 1])} ln[{r}]" for idx, r in enumerate(reactants))
        pair_steps.append({
            "title": "Least-squares fit of ln(rate) versus ln(concentration)",
            "detail": f"The orders are not isolated by any single-factor pair of runs, so ln(rate) = ln(k) + {fit_terms} was fitted over {len(valid_runs)} runs.",
        })
    k_values = []
    for run in runs:
        denom = 1.0
        for r in reactants:
            c = run["concentrations"][r]
            if c == 0 and orders[r] < 0:
                return _failure("NO_SOLUTION", f'Run {run["index"]} has zero concentration of "{r}" with negative order; k is undefined.')
            denom *= float(c) ** orders[r]
        if not (denom > 0):
            return _failure("NO_SOLUTION", f'Run {run["index"]} gives a zero concentration product; k is undefined.')
        k_values.append({"run": run["index"], "k": _clean_number(run["rate"] / denom)})
    k_list = [v["k"] for v in k_values]
    k_mean = _clean_number(sum(k_list) / len(k_list))
    min_k = min(k_list)
    max_k = max(k_list)
    relative_spread = _clean_number((max_k - min_k) / k_mean) if k_mean > 0 else 0.0
    if relative_spread > 1e-3:
        warnings.append(f"The rate constant varies between runs (relative spread {format_number(relative_spread, 3)}); check the data.")
    overall_order = _clean_order(sum(orders[r] for r in reactants))
    terms = [{"species": r, "order": orders[r]} for r in reactants]
    rendered = _rate_law_expression(terms, input.get("constantSymbol") or "k")
    k_units = k_unit_for_order(overall_order, units)
    for v in k_values:
        unit_text = k_units["symbol"] if k_units["ok"] else ""
        pair_steps.append({"title": f"Rate constant from run {v['run']}", "detail": f"k = rate / Π[species]^order = {format_number(v['k'], 6)} {unit_text}".strip() + "."})
    steps = [
        {"title": "Method of initial rates", "detail": "Compare runs in which one reactant changes concentration while the others are held constant; the ratio of rates gives the order in that reactant."},
        *pair_steps,
        {"title": "Write the rate law", "detail": rendered["expression"]},
        {"title": "Overall order", "detail": f"Sum the individual orders: {' + '.join(format_exponent(orders[r]) for r in reactants)} = {format_exponent(overall_order)}."},
        {"title": "Rate constant", "detail": f"Mean k = {format_number(k_mean, 6)} {k_units['symbol'] if k_units['ok'] else ''} (relative spread {format_number(relative_spread, 3)}).".strip()},
    ]
    return {
        "ok": True,
        "reactants": reactants,
        "orders": orders,
        "overallOrder": overall_order,
        "k": k_mean,
        "kUnit": {"symbol": k_units["symbol"], "latex": k_units["latex"]} if k_units["ok"] else None,
        "expression": rendered["expression"],
        "latex": rendered["latex"],
        "method": method,
        "runs": len(runs),
        "kValues": k_values,
        "consistency": {"minK": _clean_number(min_k), "maxK": _clean_number(max_k), "relativeSpread": relative_spread},
        "warnings": warnings,
        "steps": steps,
        "summary": f"{rendered['expression']}; k = {format_number(k_mean, 6)} {k_units['symbol'] if k_units['ok'] else ''} (overall order {format_exponent(overall_order)}).".strip(),
    }


# ---------------------------------------------------------------------------
# Integrated rate laws and half-life
# ---------------------------------------------------------------------------

def _concentration_at_time(order: float, c0: float, k: float, t: float) -> Dict[str, Any]:
    is_first = abs(order - 1) < 1e-12
    if is_first:
        return {"c": c0 * math.exp(-k * t), "depleted": False, "depletionTime": None}
    base = c0 ** (1 - order) + (order - 1) * k * t
    if base <= 0:
        depletion_time = _clean_number(c0 ** (1 - order) / ((1 - order) * k)) if order < 1 else None
        return {"c": 0.0, "depleted": True, "depletionTime": depletion_time}
    return {"c": base ** (1 / (1 - order)), "depleted": False, "depletionTime": None}


def _half_life_value(order: float, k: float, c0: float) -> float:
    if abs(order - 1) < 1e-12:
        return math.log(2.0) / k
    return (2 ** (order - 1) - 1) / ((order - 1) * k * c0 ** (order - 1))


def _formula_for_order(order: float) -> str:
    if abs(order) < 1e-12:
        return "[A] = [A]0 - k t"
    if abs(order - 1) < 1e-12:
        return "[A] = [A]0 exp(-k t)"
    return f"[A]^({format_exponent(1 - order)}) = [A]0^({format_exponent(1 - order)}) + ({format_exponent(order - 1)}) k t"


def half_life(input: Any) -> Dict[str, Any]:
    """Half-life of a reaction of order n."""
    if not isinstance(input, dict):
        return _failure("INVALID_INPUT", "Expected an options object.")
    order = 1.0 if input.get("order") is None else input.get("order")
    if not _is_num(order) or order < 0:
        return _failure("INVALID_INPUT", "Order must be a non-negative finite number.")
    order = float(order)
    units = _default_units(input)
    if not units["ok"]:
        return units
    k = input.get("k")
    if not _is_num(k) or k <= 0:
        return _failure("INVALID_INPUT", "Rate constant k must be a positive finite number.")
    k = float(k)
    c0 = input.get("c0")
    if abs(order - 1) >= 1e-12:
        if not _is_num(c0) or c0 <= 0:
            return _failure("INVALID_INPUT", "Initial concentration c0 must be positive for this order.")
    elif c0 is not None and (not _is_num(c0) or c0 <= 0):
        return _failure("INVALID_INPUT", "Initial concentration c0 must be positive when supplied.")
    value = _clean_number(_half_life_value(order, k, float(c0) if c0 is not None else 1.0))
    if abs(order) < 1e-12:
        formula = "t1/2 = [A]0 / (2k)"
        detail = f"t1/2 = {format_number(c0, 6)} / (2 × {format_number(k, 6)}) = {format_number(value, 6)} {units['timeUnit']}"
    elif abs(order - 1) < 1e-12:
        formula = "t1/2 = ln 2 / k"
        detail = f"t1/2 = ln 2 / {format_number(k, 6)} = {format_number(value, 6)} {units['timeUnit']}"
    else:
        formula = "t1/2 = (2^(n-1) - 1) / ((n-1) k [A]0^(n-1))"
        detail = f"t1/2 = (2^({format_exponent(order - 1)}) - 1) / (({format_exponent(order - 1)}) × {format_number(k, 6)} × {format_number(c0, 6)}^({format_exponent(order - 1)})) = {format_number(value, 6)} {units['timeUnit']}"
    k_units = k_unit_for_order(order, units)
    return {
        "ok": True,
        "order": _clean_order(order),
        "halfLife": value,
        "unit": units["timeUnit"],
        "k": k,
        "c0": None if c0 is None else c0,
        "kUnit": k_units["symbol"] if k_units["ok"] else None,
        "formula": formula,
        "steps": [
            {"title": "Integrated rate law for this order", "detail": _formula_for_order(order)},
            {"title": "Half-life relation", "detail": formula},
            {"title": "Substitute", "detail": detail},
        ],
        "summary": f"t1/2 = {format_number(value, 6)} {units['timeUnit']} for order {format_exponent(order)}.",
    }


def integrated_rate_law(input: Any) -> Dict[str, Any]:
    """Solves the integrated rate law for any one of k, c0, c or t."""
    if not isinstance(input, dict):
        return _failure("INVALID_INPUT", "Expected an options object.")
    order = 1.0 if input.get("order") is None else input.get("order")
    if not _is_num(order) or order < 0:
        return _failure("INVALID_INPUT", "Order must be a non-negative finite number.")
    order = float(order)
    units = _default_units(input)
    if not units["ok"]:
        return units
    fields = ["k", "c0", "c", "t"]
    values = {f: (None if input.get(f) is None else input.get(f)) for f in fields}
    for f in fields:
        if values[f] is not None and not _is_num(values[f]):
            return _failure("INVALID_INPUT", f"{f} must be a finite number.")
    if values["k"] is not None and values["k"] <= 0:
        return _failure("INVALID_INPUT", "Rate constant k must be positive.")
    if values["c0"] is not None and values["c0"] <= 0:
        return _failure("INVALID_INPUT", "Initial concentration c0 must be positive.")
    if values["c"] is not None and values["c"] < 0:
        return _failure("INVALID_INPUT", "Concentration c must be non-negative.")
    if values["t"] is not None and values["t"] < 0:
        return _failure("INVALID_INPUT", "Time t must be non-negative.")
    missing = [f for f in fields if values[f] is None]
    if len(missing) > 1:
        return _failure("INVALID_INPUT", f"Provide all but one of k, c0, c and t (missing: {', '.join(missing)}).")
    is_first = abs(order - 1) < 1e-12
    k = None if values["k"] is None else float(values["k"])
    c0 = None if values["c0"] is None else float(values["c0"])
    c = None if values["c"] is None else float(values["c"])
    t = None if values["t"] is None else float(values["t"])
    unknown = missing[0] if missing else None
    depleted = False
    depletion_time = None
    if unknown is None:
        predicted = _concentration_at_time(order, c0, k, t)
        tol = 1e-6 * max(1.0, c0)
        if abs(predicted["c"] - c) > tol:
            return _failure(
                "INCONSISTENT_INPUT",
                f"The supplied values are inconsistent: c0 = {format_number(c0, 6)}, k = {format_number(k, 6)}, t = {format_number(t, 6)} predict c = {format_number(predicted['c'], 6)}.",
                predictedConcentration=_clean_number(predicted["c"]),
            )
    elif unknown == "c":
        result = _concentration_at_time(order, c0, k, t)
        c = result["c"]
        depleted = result["depleted"]
        depletion_time = result["depletionTime"]
    elif unknown == "c0":
        if c == 0 and order >= 1:
            return _failure("NO_SOLUTION", "For order >= 1 a zero concentration is reached only as t -> infinity.")
        if is_first:
            c0 = c * math.exp(k * t)
        else:
            base = c ** (1 - order) - (order - 1) * k * t
            if not (base > 0):
                return _failure("NO_SOLUTION", "The supplied values imply a non-positive initial concentration.")
            c0 = base ** (1 / (1 - order))
    elif unknown == "k":
        if not (t > 0):
            return _failure("INVALID_INPUT", "Time t must be positive to solve for k.")
        if is_first:
            if not (c > 0):
                return _failure("NO_SOLUTION", "Concentration c must be positive to solve for k (first order never reaches zero in finite time).")
            if c > c0:
                return _failure("NO_SOLUTION", "Concentration increased; the implied rate constant would be negative.")
            k = math.log(c0 / c) / t
        else:
            k = (c ** (1 - order) - c0 ** (1 - order)) / ((order - 1) * t)
        if not (k > 0):
            return _failure("NO_SOLUTION", "The supplied values imply a non-positive rate constant.")
    elif unknown == "t":
        if is_first:
            if not (c > 0):
                return _failure("NO_SOLUTION", "For first order the concentration approaches zero only as t -> infinity.")
            if c > c0:
                return _failure("NO_SOLUTION", "Concentration increased; the implied time would be negative.")
            t = math.log(c0 / c) / k
        else:
            if order > 1 and c == 0:
                return _failure("NO_SOLUTION", "For order > 1 the concentration approaches zero only as t -> infinity.")
            t = (c ** (1 - order) - c0 ** (1 - order)) / ((order - 1) * k)
            if t < 0:
                return _failure("NO_SOLUTION", "Concentration increased; the implied time would be negative.")
    k = _clean_number(k)
    c0 = _clean_number(c0)
    c = _clean_number(c)
    t = _clean_number(t)
    if (abs(order) < 1e-12 or (0 < order < 1)) and unknown == "c":
        result = _concentration_at_time(order, c0, k, t)
        depleted = result["depleted"]
        depletion_time = result["depletionTime"]
    fraction_remaining = _clean_number(c / c0) if c0 > 0 else None
    hl = _clean_number(_half_life_value(order, k, c0))
    k_units = k_unit_for_order(order, units)
    rate_units = _rate_unit_info(units)
    value = None
    unit = None
    if unknown == "k":
        value = k
        unit = k_units["symbol"] if k_units["ok"] else None
    elif unknown in ("c", "c0"):
        value = c if unknown == "c" else c0
        unit = units["concentrationUnit"]
    elif unknown == "t":
        value = t
        unit = units["timeUnit"]
    known_detail = (
        f"order = {format_exponent(order)}, k = {format_number(k, 6)} {k_units['symbol'] if k_units['ok'] else ''}, "
        f"[A]0 = {format_number(c0, 6)} {units['concentrationUnit']}, [A] = {format_number(c, 6)} {units['concentrationUnit']}, t = {format_number(t, 6)} {units['timeUnit']}"
    )
    known_detail = re.sub(r" {2,}", " ", known_detail)
    steps = [
        {"title": "Integrated rate law", "detail": _formula_for_order(order)},
        {"title": "Known values", "detail": known_detail},
        {"title": "Solve", "detail": (f"{unknown} = {format_number(value, 6)} {unit or ''}".strip() if unknown else f"The supplied values are consistent (c = {format_number(c, 6)} {units['concentrationUnit']}).")},
        {"title": "Half-life", "detail": f"t1/2 = {format_number(hl, 6)} {units['timeUnit']} (order {format_exponent(order)})."},
    ]
    if depleted:
        steps.append({"title": "Complete conversion", "detail": f"The limiting reactant is consumed at t = {format_number(depletion_time, 6)} {units['timeUnit']}; the concentration is zero thereafter."})
    summary = (
        f"{unknown} = {format_number(value, 6)} {unit or ''}".strip() + f" (order {format_exponent(order)}; t1/2 = {format_number(hl, 6)} {units['timeUnit']})."
        if unknown
        else f"[A] = {format_number(c, 6)} {units['concentrationUnit']} after {format_number(t, 6)} {units['timeUnit']}; t1/2 = {format_number(hl, 6)} {units['timeUnit']}."
    )
    return {
        "ok": True,
        "order": _clean_order(order),
        "unknown": unknown,
        "value": value,
        "unit": unit,
        "k": k,
        "c0": c0,
        "c": c,
        "t": t,
        "fractionRemaining": fraction_remaining,
        "percentRemaining": None if fraction_remaining is None else _clean_number(fraction_remaining * 100),
        "halfLife": hl,
        "depleted": depleted,
        "depletionTime": depletion_time,
        "kUnit": k_units["symbol"] if k_units["ok"] else None,
        "rateUnit": rate_units["symbol"] if rate_units["ok"] else None,
        "formula": _formula_for_order(order),
        "steps": steps,
        "summary": summary,
    }


def time_to_fraction(input: Any) -> Dict[str, Any]:
    """Time required for the concentration to fall to a given fraction of its initial value."""
    if not isinstance(input, dict):
        return _failure("INVALID_INPUT", "Expected an options object.")
    order = input.get("order")
    k = input.get("k")
    c0 = input.get("c0")
    fraction = input.get("fraction")
    if not _is_num(fraction) or fraction <= 0 or fraction > 1:
        return _failure("INVALID_INPUT", "fraction must be in the range (0, 1].")
    if not _is_num(c0) or c0 <= 0:
        return _failure("INVALID_INPUT", "Initial concentration c0 must be a positive finite number.")
    if not _is_num(k) or k <= 0:
        return _failure("INVALID_INPUT", "Rate constant k must be a positive finite number.")
    target = float(c0) * float(fraction)
    res = integrated_rate_law({
        "order": order,
        "k": k,
        "c0": c0,
        "c": target,
        "t": None,
        "timeUnit": input.get("timeUnit"),
        "concentrationUnit": input.get("concentrationUnit"),
    })
    if not res["ok"]:
        return res
    hl = res["halfLife"]
    conc_unit = res["rateUnit"].split("/")[0] if res.get("rateUnit") else "M"
    return {
        **res,
        "fraction": fraction,
        "halfLives": _clean_number(res["t"] / hl) if hl > 0 else None,
        "steps": [
            *res["steps"],
            {"title": "Fraction remaining", "detail": f"[A] = {format_number(fraction, 6)} × [A]0 = {format_number(target, 6)} {conc_unit}; this is {format_number(res['t'] / hl if hl > 0 else 0, 4)} half-lives."},
        ],
        "summary": f"Time to reach {format_number(float(fraction) * 100, 4)}% of [A]0: t = {format_number(res['t'], 6)} {input.get('timeUnit') or 's'}.",
    }


# ---------------------------------------------------------------------------
# Order determination from concentration-time or rate-concentration data
# ---------------------------------------------------------------------------

def _normalize_pairs(data: Any, first_keys: Optional[Sequence[str]] = None, second_keys: Optional[Sequence[str]] = None) -> Dict[str, Any]:
    if not isinstance(data, list) or len(data) < 2:
        return _failure("INVALID_INPUT", "At least two data points are required.")
    pairs: List[List[Any]] = []
    for item in data:
        if isinstance(item, (list, tuple)):
            if len(item) < 2:
                return _failure("INVALID_INPUT", "Each data point must have two values.")
            pairs.append([item[0], item[1]])
        elif isinstance(item, dict):
            if first_keys is not None or second_keys is not None:
                x = next((item[key] for key in (first_keys or []) if key in item), None)
                y = next((item[key] for key in (second_keys or []) if key in item), None)
            else:
                keys = list(item.keys())
                if len(keys) < 2:
                    return _failure("INVALID_INPUT", "Each data point must have two values.")
                x, y = item[keys[0]], item[keys[1]]
            pairs.append([x, y])
        else:
            return _failure("INVALID_INPUT", "Data points must be [x, y] pairs or objects.")
    for x, y in pairs:
        if not _is_num(x) or not _is_num(y):
            return _failure("INVALID_INPUT", "Data points must be finite numbers.")
    return {"ok": True, "pairs": pairs}


def _normalize_time_concentration_data(data: Any) -> Dict[str, Any]:
    if not isinstance(data, list) or len(data) < 3:
        return _failure("INVALID_INPUT", "At least three (time, concentration) data points are required.")
    points = []
    for item in data:
        t = None
        c = None
        if isinstance(item, (list, tuple)):
            if len(item) >= 2:
                t, c = item[0], item[1]
        elif isinstance(item, dict):
            if "t" in item:
                t = item["t"]
            elif "time" in item:
                t = item["time"]
            else:
                keys = list(item.keys())
                t = item[keys[0]] if keys else None
            if "c" in item:
                c = item["c"]
            elif "concentration" in item:
                c = item["concentration"]
            else:
                keys = list(item.keys())
                c = item[keys[1]] if len(keys) > 1 else None
        if not _is_num(t) or not _is_num(c):
            return _failure("INVALID_INPUT", "Each data point needs finite time and concentration values.")
        if not (c > 0):
            return _failure("INVALID_INPUT", "Concentrations must be positive for order analysis.")
        points.append({"t": float(t), "c": float(c)})
    if len({p["t"] for p in points}) < 2:
        return _failure("INVALID_INPUT", "At least two distinct times are required.")
    return {"ok": True, "points": points}


def _fit_integrated_data(points: List[Dict[str, float]], order: float) -> Dict[str, Any]:
    is_first = abs(order - 1) < 1e-12
    is_zero = abs(order) < 1e-12
    xs = [p["t"] for p in points]
    ys = [math.log(p["c"]) if is_first else (p["c"] if is_zero else p["c"] ** (1 - order)) for p in points]
    reg = _linear_regression(xs, ys)
    if not reg["ok"]:
        return reg
    if is_first:
        k = -reg["slope"]
        c0 = math.exp(reg["intercept"])
    else:
        k = reg["slope"] / (order - 1)
        c0 = reg["intercept"] ** (1 / (1 - order)) if reg["intercept"] > 0 else None
    return {
        "ok": True,
        "order": _clean_order(order),
        "k": _clean_number(k),
        "c0": None if c0 is None else _clean_number(c0),
        "r2": _clean_number(reg["r2"]),
        "slope": _clean_number(reg["slope"]),
        "intercept": _clean_number(reg["intercept"]),
        "points": len(points),
        "linearised": [[p["t"], _clean_number(ys[idx])] for idx, p in enumerate(points)],
    }


def fit_integrated_rate_law(input: Any) -> Dict[str, Any]:
    """Fits a single integrated rate law (order 0, 1, 2 or general) to time-concentration data."""
    if not isinstance(input, dict):
        return _failure("INVALID_INPUT", "Expected an options object.")
    order = 1.0 if input.get("order") is None else input.get("order")
    if not _is_num(order) or order < 0:
        return _failure("INVALID_INPUT", "Order must be a non-negative finite number.")
    order = float(order)
    units = _default_units(input)
    if not units["ok"]:
        return units
    data = _normalize_time_concentration_data(input.get("data"))
    if not data["ok"]:
        return data
    fit = _fit_integrated_data(data["points"], order)
    if not fit["ok"]:
        return fit
    k_units = k_unit_for_order(order, units)
    hl = _clean_number(_half_life_value(order, fit["k"], fit["c0"])) if fit["k"] > 0 and fit["c0"] is not None and fit["c0"] > 0 else None
    if abs(order) < 1e-12:
        plot = "[A] versus t (slope -k)"
    elif abs(order - 1) < 1e-12:
        plot = "ln[A] versus t (slope -k)"
    elif abs(order - 2) < 1e-12:
        plot = "1/[A] versus t (slope k)"
    else:
        plot = f"[A]^({format_exponent(1 - order)}) versus t (slope (n-1)k)"
    unit_symbol = k_units["symbol"] if k_units["ok"] else ""
    return {
        "ok": True,
        "order": fit["order"],
        "k": fit["k"],
        "c0": fit["c0"],
        "r2": fit["r2"],
        "slope": fit["slope"],
        "intercept": fit["intercept"],
        "points": fit["points"],
        "halfLife": hl,
        "plot": plot,
        "linearisedData": fit["linearised"],
        "kUnit": unit_symbol or None,
        "steps": [
            {"title": "Linearise the integrated rate law", "detail": f"Plot {plot}."},
            {"title": "Least-squares fit", "detail": f"slope = {format_number(fit['slope'], 6)}, intercept = {format_number(fit['intercept'], 6)}, R^2 = {format_number(fit['r2'], 6)}."},
            {"title": "Extract constants", "detail": re.sub(r" {2,}", " ", f"k = {format_number(fit['k'], 6)} {unit_symbol}, [A]0 = {format_number(fit['c0'], 6) if fit['c0'] is not None else 'n/a'} {units['concentrationUnit']}.")},
        ],
        "summary": re.sub(r" {2,}", " ", f"Order {format_exponent(fit['order'])} fit: k = {format_number(fit['k'], 6)} {unit_symbol}, R^2 = {format_number(fit['r2'], 6)}."),
    }


def determine_order(input: Any) -> Dict[str, Any]:
    """Chooses the reaction order whose linearised plot fits time-concentration data best."""
    if not isinstance(input, dict):
        return _failure("INVALID_INPUT", "Expected an options object.")
    units = _default_units(input)
    if not units["ok"]:
        return units
    data = _normalize_time_concentration_data(input.get("data"))
    if not data["ok"]:
        return data
    orders_to_test = input.get("ordersToTest")
    if orders_to_test is None:
        orders_to_test = [0, 1, 2]
    if not isinstance(orders_to_test, list) or not orders_to_test:
        return _failure("INVALID_INPUT", "ordersToTest must be a non-empty array of orders.")
    for o in orders_to_test:
        if not _is_num(o) or o < 0:
            return _failure("INVALID_INPUT", "Every candidate order must be a non-negative finite number.")
    fits = []
    for o in orders_to_test:
        fit = _fit_integrated_data(data["points"], float(o))
        if not fit["ok"]:
            return fit
        fits.append(fit)
    best = fits[0]
    for fit in fits:
        if fit["r2"] > best["r2"] + 1e-12:
            best = fit
    k_units = k_unit_for_order(best["order"], units)
    unit_symbol = k_units["symbol"] if k_units["ok"] else ""
    hl = _clean_number(_half_life_value(best["order"], best["k"], best["c0"])) if best["k"] > 0 and best["c0"] is not None and best["c0"] > 0 else None

    def plot_for(o: float) -> str:
        if abs(o) < 1e-12:
            return "[A] versus t"
        if abs(o - 1) < 1e-12:
            return "ln[A] versus t"
        if abs(o - 2) < 1e-12:
            return "1/[A] versus t"
        return f"[A]^({format_exponent(1 - o)}) versus t"

    fits_out = [{"order": f["order"], "k": f["k"], "c0": f["c0"], "r2": f["r2"], "slope": f["slope"], "intercept": f["intercept"], "points": f["points"], "plot": plot_for(f["order"]), "linearisedData": f["linearised"]} for f in fits]
    steps = [
        {"title": "Test each order", "detail": "; ".join(f"order {format_exponent(f['order'])}: {plot_for(f['order'])} gives R^2 = {format_number(f['r2'], 6)}, k = {format_number(f['k'], 6)}" for f in fits) + "."},
        {"title": "Choose the best linear fit", "detail": re.sub(r" {2,}", " ", f"Order {format_exponent(best['order'])} has the highest R^2 ({format_number(best['r2'], 6)}) and gives k = {format_number(best['k'], 6)} {unit_symbol}.")},
    ]
    return {
        "ok": True,
        "order": best["order"],
        "k": best["k"],
        "c0": best["c0"],
        "r2": best["r2"],
        "fits": fits_out,
        "halfLife": hl,
        "kUnit": unit_symbol or None,
        "units": {"timeUnit": units["timeUnit"], "concentrationUnit": units["concentrationUnit"]},
        "steps": steps,
        "summary": re.sub(r" {2,}", " ", f"Best fit: order {format_exponent(best['order'])}, k = {format_number(best['k'], 6)} {unit_symbol}, R^2 = {format_number(best['r2'], 6)}."),
    }


def order_from_rate_data(input: Any) -> Dict[str, Any]:
    """Single-reactant order from rate versus concentration data (log-log method)."""
    if not isinstance(input, dict):
        return _failure("INVALID_INPUT", "Expected an options object.")
    units = _default_units(input)
    if not units["ok"]:
        return units
    normalized = _normalize_pairs(input.get("data"), ["c", "concentration", "[A]", "x"], ["rate", "initialRate", "v", "y"])
    if not normalized["ok"]:
        return normalized
    if len(normalized["pairs"]) < 2:
        return _failure("INVALID_INPUT", "At least two (concentration, rate) points are required.")
    for c, rate in normalized["pairs"]:
        if not (c > 0) or not (rate > 0):
            return _failure("INVALID_INPUT", "Concentrations and rates must be positive for a log-log fit.")
    xs = [math.log(float(c)) for c, _ in normalized["pairs"]]
    ys = [math.log(float(rate)) for _, rate in normalized["pairs"]]
    reg = _linear_regression(xs, ys)
    if not reg["ok"]:
        return reg
    order = _clean_order(reg["slope"])
    k = math.exp(reg["intercept"])
    species = input.get("species").strip() if isinstance(input.get("species"), str) and input.get("species").strip() else "A"
    terms = [{"species": species, "order": order}]
    rendered = _rate_law_expression(terms, input.get("constantSymbol") or "k")
    k_units = k_unit_for_order(order, units)
    unit_symbol = k_units["symbol"] if k_units["ok"] else ""
    return {
        "ok": True,
        "species": species,
        "order": order,
        "overallOrder": order,
        "k": _clean_number(k),
        "r2": _clean_number(reg["r2"]),
        "slope": _clean_number(reg["slope"]),
        "intercept": _clean_number(reg["intercept"]),
        "expression": rendered["expression"],
        "latex": rendered["latex"],
        "kUnit": unit_symbol or None,
        "steps": [
            {"title": "Log-log form", "detail": "For rate = k[A]^n, ln(rate) = ln(k) + n ln[A]; the slope is the order and the intercept is ln k."},
            {"title": "Least-squares fit", "detail": re.sub(r" {2,}", " ", f"slope = {format_number(reg['slope'], 6)} = order; intercept = {format_number(reg['intercept'], 6)}; k = exp(intercept) = {format_number(k, 6)} {unit_symbol}.")},
            {"title": "Rate law", "detail": rendered["expression"]},
        ],
        "summary": re.sub(r" {2,}", " ", f"{rendered['expression']}; k = {format_number(k, 6)} {unit_symbol} (R^2 = {format_number(reg['r2'], 6)})."),
    }


def order_from_half_lives(input: Any) -> Dict[str, Any]:
    """Reaction order from how half-life varies with initial concentration."""
    if not isinstance(input, dict):
        return _failure("INVALID_INPUT", "Expected an options object.")
    units = _default_units(input)
    if not units["ok"]:
        return units
    normalized = _normalize_pairs(input.get("data"), ["c0", "initialConcentration", "concentration", "c"], ["tHalf", "halfLife", "half-life", "t1/2"])
    if not normalized["ok"]:
        return normalized
    if len(normalized["pairs"]) < 2:
        return _failure("INVALID_INPUT", "At least two (initial concentration, half-life) points are required.")
    for c0, th in normalized["pairs"]:
        if not (c0 > 0) or not (th > 0):
            return _failure("INVALID_INPUT", "Concentrations and half-lives must be positive.")
    xs = [math.log(float(c0)) for c0, _ in normalized["pairs"]]
    ys = [math.log(float(th)) for _, th in normalized["pairs"]]
    reg = _linear_regression(xs, ys)
    if not reg["ok"]:
        return reg
    order = _clean_order(1 - reg["slope"])
    k_values = []
    for c0, th in normalized["pairs"]:
        c0 = float(c0)
        th = float(th)
        if abs(order - 1) < 1e-12:
            kval = math.log(2.0) / th
        else:
            kval = (2 ** (order - 1) - 1) / ((order - 1) * th * c0 ** (order - 1))
        k_values.append(_clean_number(kval))
    k = _clean_number(sum(k_values) / len(k_values))
    k_units = k_unit_for_order(order, units)
    unit_symbol = k_units["symbol"] if k_units["ok"] else ""
    return {
        "ok": True,
        "order": order,
        "k": k,
        "kValues": k_values,
        "r2": _clean_number(reg["r2"]),
        "slope": _clean_number(reg["slope"]),
        "kUnit": unit_symbol or None,
        "steps": [
            {"title": "Half-life scaling", "detail": "For order n, t1/2 is proportional to [A]0^(1 - n); a log-log plot of t1/2 versus [A]0 has slope 1 - n."},
            {"title": "Fit", "detail": f"slope = {format_number(reg['slope'], 6)}, so n = 1 - slope = {format_exponent(order)} (R^2 = {format_number(reg['r2'], 6)})."},
            {"title": "Rate constant", "detail": re.sub(r" {2,}", " ", f"k = {format_number(k, 6)} {unit_symbol} from the mean of {len(k_values)} points.")},
        ],
        "summary": re.sub(r" {2,}", " ", f"Order {format_exponent(order)} from half-life data; k = {format_number(k, 6)} {unit_symbol}."),
    }

# ---------------------------------------------------------------------------
# Arrhenius equation
# ---------------------------------------------------------------------------

def _arrhenius_steps(formula: str, detail: str, result_text: str) -> List[Dict[str, str]]:
    return [
        {"title": "Arrhenius equation", "detail": "k = A exp(-Ea / (R T)), equivalently ln k = ln A - Ea / (R T), with R = 8.31446261815324 J/(mol·K)."},
        {"title": "Rearrange for the unknown", "detail": formula},
        {"title": "Substitute", "detail": detail},
        {"title": "Result", "detail": result_text},
    ]


def arrhenius_solve(input: Any) -> Dict[str, Any]:
    """Solves the Arrhenius equation for any one of k, A, Ea or T."""
    if not isinstance(input, dict):
        return _failure("INVALID_INPUT", "Expected an options object.")
    e_unit = _resolve_energy_unit(input.get("energyUnit"))
    if not e_unit["ok"]:
        return e_unit
    t_unit = _resolve_temperature_unit(input.get("temperatureUnit"))
    if not t_unit["ok"]:
        return t_unit
    fields = ["k", "A", "Ea", "T"]
    supplied = {f: input.get(f) for f in fields}
    for f in ("k", "A"):
        if supplied[f] is not None and (not _is_num(supplied[f]) or supplied[f] <= 0):
            return _failure("INVALID_INPUT", f"{f} must be a positive finite number.")
    if supplied["Ea"] is not None and not _is_num(supplied["Ea"]):
        return _failure("INVALID_INPUT", "Ea must be a finite number.")
    tk = None
    if supplied["T"] is not None:
        tk_res = _to_kelvin(supplied["T"], t_unit["unit"])
        if not tk_res["ok"]:
            return tk_res
        tk = tk_res["kelvin"]
    missing = [f for f in fields if supplied[f] is None]
    if len(missing) > 1:
        return _failure("INVALID_INPUT", f"Provide all but one of k, A, Ea and T (missing: {', '.join(missing)}).")
    R = R_J_PER_MOL_K
    k = None if supplied["k"] is None else float(supplied["k"])
    A = None if supplied["A"] is None else float(supplied["A"])
    EaJ = None if supplied["Ea"] is None else float(supplied["Ea"]) * e_unit["joulesPerMol"]
    unknown = missing[0] if missing else None
    formula = ""
    value = None
    if unknown == "k":
        formula = "k = A exp(-Ea / (R T))"
        k = A * math.exp(-EaJ / (R * tk))
        value = _clean_number(k)
    elif unknown == "A":
        formula = "A = k exp(Ea / (R T))"
        A = k * math.exp(EaJ / (R * tk))
        value = _clean_number(A)
    elif unknown == "Ea":
        formula = "Ea = R T ln(A / k)"
        EaJ = R * tk * math.log(A / k)
        value = _clean_number(EaJ / e_unit["joulesPerMol"])
    elif unknown == "T":
        formula = "T = Ea / (R ln(A / k))"
        if not (EaJ > 0):
            return _failure("NO_SOLUTION", "Ea must be positive to solve for T.")
        denom = R * math.log(A / k)
        if not (denom > 0):
            return _failure("NO_SOLUTION", "A must be greater than k for a positive activation energy and a finite temperature.")
        tk = EaJ / denom
        if not (tk > 0):
            return _failure("NO_SOLUTION", "The supplied values give a non-positive temperature.")
        value = _clean_number(_from_kelvin(tk, t_unit["unit"]))
    else:
        formula = "k = A exp(-Ea / (R T))"
        k_pred = A * math.exp(-EaJ / (R * tk))
        tol = 1e-6 * max(1.0, abs(k_pred))
        if abs(k_pred - k) > tol:
            return _failure("INCONSISTENT_INPUT", f"The supplied values are inconsistent: they predict k = {format_number(k_pred, 6)}.", predictedK=_clean_number(k_pred))
    if unknown == "k":
        k = value
    if unknown == "A":
        A = value
    k_out = _clean_number(k)
    A_out = _clean_number(A)
    EaJ_out = _clean_number(EaJ)
    Ea_out = _clean_number(EaJ / e_unit["joulesPerMol"])
    TK_out = _clean_number(tk)
    T_out = _clean_number(_from_kelvin(tk, t_unit["unit"]))
    warnings = []
    if EaJ < 0:
        warnings.append("The activation energy is negative; check the data (for Ea > 0 the rate constant increases with temperature).")
    unit = e_unit["unit"] if unknown == "Ea" else (t_unit["unit"] if unknown == "T" else ("k units" if unknown else None))
    detail = f"Ea = {format_number(EaJ, 6)} J/mol, T = {format_number(tk, 6)} K, R = 8.31446261815324 J/(mol·K)."
    if unknown == "k":
        result_text = f"k = {format_number(k_out, 6)}"
    elif unknown == "A":
        result_text = f"A = {format_number(A_out, 6)}"
    elif unknown == "Ea":
        result_text = f"Ea = {format_number(Ea_out, 6)} {e_unit['unit']} ({format_number(EaJ, 6)} J/mol)"
    elif unknown == "T":
        result_text = f"T = {format_number(T_out, 6)} {t_unit['unit']} ({format_number(tk, 6)} K)"
    else:
        result_text = f"The supplied values satisfy the Arrhenius equation (k = {format_number(k_out, 6)})."
    return {
        "ok": True,
        "unknown": unknown,
        "value": value if unknown else None,
        "unit": unit,
        "k": k_out,
        "A": A_out,
        "Ea": Ea_out,
        "EaJPerMol": EaJ_out,
        "EaKJPerMol": _clean_number(EaJ / 1000),
        "T": T_out,
        "T_K": TK_out,
        "energyUnit": e_unit["unit"],
        "temperatureUnit": t_unit["unit"],
        "formula": formula,
        "warnings": warnings,
        "steps": _arrhenius_steps(formula, detail, result_text),
        "summary": result_text,
    }


def arrhenius_two_point(input: Any) -> Dict[str, Any]:
    """Two-point Arrhenius relation; solves for any one of k1, k2, Ea, T1 or T2."""
    if not isinstance(input, dict):
        return _failure("INVALID_INPUT", "Expected an options object.")
    e_unit = _resolve_energy_unit(input.get("energyUnit"))
    if not e_unit["ok"]:
        return e_unit
    t_unit = _resolve_temperature_unit(input.get("temperatureUnit"))
    if not t_unit["ok"]:
        return t_unit
    fields = ["k1", "k2", "Ea", "T1", "T2"]
    supplied = {f: input.get(f) for f in fields}
    for f in ("k1", "k2"):
        if supplied[f] is not None and (not _is_num(supplied[f]) or supplied[f] <= 0):
            return _failure("INVALID_INPUT", f"{f} must be a positive finite number.")
    if supplied["Ea"] is not None and not _is_num(supplied["Ea"]):
        return _failure("INVALID_INPUT", "Ea must be a finite number.")
    t1_res = _to_kelvin(supplied["T1"], t_unit["unit"]) if supplied["T1"] is not None else None
    if t1_res is not None and not t1_res["ok"]:
        return t1_res
    t2_res = _to_kelvin(supplied["T2"], t_unit["unit"]) if supplied["T2"] is not None else None
    if t2_res is not None and not t2_res["ok"]:
        return t2_res
    missing = [f for f in fields if supplied[f] is None]
    if len(missing) > 1:
        return _failure("INVALID_INPUT", f"Provide all but one of k1, k2, Ea, T1 and T2 (missing: {', '.join(missing)}).")
    unknown = missing[0] if missing else None
    R = R_J_PER_MOL_K
    k1 = None if supplied["k1"] is None else float(supplied["k1"])
    k2 = None if supplied["k2"] is None else float(supplied["k2"])
    EaJ = None if supplied["Ea"] is None else float(supplied["Ea"]) * e_unit["joulesPerMol"]
    t1 = t1_res["kelvin"] if t1_res is not None else None
    t2 = t2_res["kelvin"] if t2_res is not None else None
    formula = ""
    value = None
    if unknown == "Ea":
        formula = "Ea = R ln(k2 / k1) / (1/T1 - 1/T2)"
        denom = 1 / t1 - 1 / t2
        if abs(denom) < 1e-15:
            return _failure("NO_SOLUTION", "T1 and T2 must be different to determine Ea.")
        EaJ = R * math.log(k2 / k1) / denom
        value = _clean_number(EaJ / e_unit["joulesPerMol"])
    elif unknown == "k2":
        formula = "k2 = k1 exp(-(Ea / R)(1/T2 - 1/T1))"
        k2 = k1 * math.exp(-(EaJ / R) * (1 / t2 - 1 / t1))
        value = _clean_number(k2)
    elif unknown == "k1":
        formula = "k1 = k2 exp((Ea / R)(1/T2 - 1/T1))"
        k1 = k2 * math.exp((EaJ / R) * (1 / t2 - 1 / t1))
        value = _clean_number(k1)
    elif unknown == "T2":
        formula = "1/T2 = 1/T1 - (R / Ea) ln(k2 / k1)"
        if EaJ == 0:
            return _failure("NO_SOLUTION", "Ea must be non-zero to solve for a temperature.")
        denom = 1 / t1 - (R / EaJ) * math.log(k2 / k1)
        if not (denom > 0):
            return _failure("NO_SOLUTION", "The supplied values give a non-positive reciprocal temperature.")
        t2 = 1 / denom
        value = _clean_number(_from_kelvin(t2, t_unit["unit"]))
    elif unknown == "T1":
        formula = "1/T1 = 1/T2 + (R / Ea) ln(k2 / k1)"
        if EaJ == 0:
            return _failure("NO_SOLUTION", "Ea must be non-zero to solve for a temperature.")
        denom = 1 / t2 + (R / EaJ) * math.log(k2 / k1)
        if not (denom > 0):
            return _failure("NO_SOLUTION", "The supplied values give a non-positive reciprocal temperature.")
        t1 = 1 / denom
        value = _clean_number(_from_kelvin(t1, t_unit["unit"]))
    else:
        formula = "ln(k2 / k1) = -(Ea / R)(1/T2 - 1/T1)"
        pred = k1 * math.exp(-(EaJ / R) * (1 / t2 - 1 / t1))
        tol = 1e-6 * max(1.0, abs(pred))
        if abs(pred - k2) > tol:
            return _failure("INCONSISTENT_INPUT", f"The supplied values are inconsistent: they predict k2 = {format_number(pred, 6)}.", predictedK2=_clean_number(pred))
    k1_out = _clean_number(k1)
    k2_out = _clean_number(k2)
    EaJ_out = _clean_number(EaJ)
    Ea_out = _clean_number(EaJ / e_unit["joulesPerMol"])
    t1k_out = _clean_number(t1)
    t2k_out = _clean_number(t2)
    T1_out = _clean_number(_from_kelvin(t1, t_unit["unit"]))
    T2_out = _clean_number(_from_kelvin(t2, t_unit["unit"]))
    warnings = []
    if EaJ < 0:
        warnings.append("The activation energy is negative; check the data (for Ea > 0 the rate constant increases with temperature).")
    unit = e_unit["unit"] if unknown == "Ea" else (t_unit["unit"] if unknown in ("T1", "T2") else ("k units" if unknown else None))
    detail = f"k1 = {format_number(k1_out, 6)}, T1 = {format_number(t1, 6)} K; k2 = {format_number(k2_out, 6)}, T2 = {format_number(t2, 6)} K; Ea = {format_number(EaJ, 6)} J/mol."
    if unknown == "Ea":
        result_text = f"Ea = {format_number(Ea_out, 6)} {e_unit['unit']} ({format_number(EaJ, 6)} J/mol)"
    elif unknown == "k2":
        result_text = f"k2 = {format_number(k2_out, 6)}"
    elif unknown == "k1":
        result_text = f"k1 = {format_number(k1_out, 6)}"
    elif unknown == "T2":
        result_text = f"T2 = {format_number(T2_out, 6)} {t_unit['unit']} ({format_number(t2, 6)} K)"
    elif unknown == "T1":
        result_text = f"T1 = {format_number(T1_out, 6)} {t_unit['unit']} ({format_number(t1, 6)} K)"
    else:
        result_text = f"The supplied values satisfy the two-point Arrhenius relation (k2 = {format_number(k2_out, 6)})."
    return {
        "ok": True,
        "unknown": unknown,
        "value": value,
        "unit": unit,
        "k1": k1_out,
        "k2": k2_out,
        "Ea": Ea_out,
        "EaJPerMol": EaJ_out,
        "EaKJPerMol": _clean_number(EaJ / 1000),
        "T1": T1_out,
        "T2": T2_out,
        "T1_K": t1k_out,
        "T2_K": t2k_out,
        "energyUnit": e_unit["unit"],
        "temperatureUnit": t_unit["unit"],
        "formula": formula,
        "warnings": warnings,
        "steps": [
            {"title": "Two-point Arrhenius equation", "detail": "ln(k2 / k1) = -(Ea / R)(1/T2 - 1/T1), with R = 8.31446261815324 J/(mol·K)."},
            {"title": "Rearrange for the unknown", "detail": formula},
            {"title": "Substitute", "detail": detail},
            {"title": "Result", "detail": result_text},
        ],
        "summary": result_text,
    }


def _normalize_arrhenius_data(data: Any) -> Dict[str, Any]:
    if not isinstance(data, list) or len(data) < 2:
        return _failure("INVALID_INPUT", "At least two (temperature, rate constant) data points are required.")
    points = []
    for item in data:
        temp = None
        kval = None
        if isinstance(item, (list, tuple)):
            if len(item) >= 2:
                temp, kval = item[0], item[1]
        elif isinstance(item, dict):
            if "T" in item:
                temp = item["T"]
            elif "temperature" in item:
                temp = item["temperature"]
            elif "t" in item:
                temp = item["t"]
            if "k" in item:
                kval = item["k"]
            elif "rateConstant" in item:
                kval = item["rateConstant"]
            elif "rate" in item:
                kval = item["rate"]
        if not _is_num(temp) or not _is_num(kval):
            return _failure("INVALID_INPUT", "Each data point needs a finite temperature and rate constant.")
        if not (kval > 0):
            return _failure("INVALID_INPUT", "Rate constants must be positive for an Arrhenius fit.")
        points.append({"T": float(temp), "k": float(kval)})
    return {"ok": True, "points": points}


def arrhenius_fit(input: Any) -> Dict[str, Any]:
    """Linear fit of ln k versus 1/T giving Ea and A."""
    if not isinstance(input, dict):
        return _failure("INVALID_INPUT", "Expected an options object.")
    e_unit = _resolve_energy_unit(input.get("energyUnit"))
    if not e_unit["ok"]:
        return e_unit
    t_unit = _resolve_temperature_unit(input.get("temperatureUnit"))
    if not t_unit["ok"]:
        return t_unit
    normalized = _normalize_arrhenius_data(input.get("data"))
    if not normalized["ok"]:
        return normalized
    R = R_J_PER_MOL_K
    points = []
    for p in normalized["points"]:
        tk_res = _to_kelvin(p["T"], t_unit["unit"])
        if not tk_res["ok"]:
            return tk_res
        points.append({"T": _clean_number(p["T"]), "T_K": _clean_number(tk_res["kelvin"]), "invT": 1 / tk_res["kelvin"], "k": _clean_number(p["k"]), "lnK": math.log(p["k"])})
    xs = [p["invT"] for p in points]
    ys = [p["lnK"] for p in points]
    reg = _linear_regression(xs, ys)
    if not reg["ok"]:
        return reg
    EaJ = -reg["slope"] * R
    A = math.exp(reg["intercept"])
    warnings = []
    if EaJ < 0:
        warnings.append("The fit gives a non-positive activation energy; check the data.")
    Ea_out = _clean_number(EaJ / e_unit["joulesPerMol"])
    A_out = _clean_number(A)
    points_out = [{"T": p["T"], "T_K": p["T_K"], "invT": _clean_number(p["invT"]), "k": p["k"], "lnK": _clean_number(p["lnK"])} for p in points]
    detail = f"slope = {format_number(-reg['slope'], 6)} K, intercept = {format_number(reg['intercept'], 6)}, R^2 = {format_number(reg['r2'], 6)}."
    result_text = f"Ea = {format_number(Ea_out, 6)} {e_unit['unit']} ({format_number(EaJ, 6)} J/mol), A = {format_number(A_out, 6)}."
    return {
        "ok": True,
        "Ea": Ea_out,
        "EaJPerMol": _clean_number(EaJ),
        "EaKJPerMol": _clean_number(EaJ / 1000),
        "A": A_out,
        "slope": _clean_number(reg["slope"]),
        "intercept": _clean_number(reg["intercept"]),
        "r2": _clean_number(reg["r2"]),
        "energyUnit": e_unit["unit"],
        "temperatureUnit": t_unit["unit"],
        "points": points_out,
        "warnings": warnings,
        "steps": [
            {"title": "Linearise the Arrhenius equation", "detail": "ln k = ln A - (Ea / R)(1/T); plot ln k against 1/T."},
            {"title": "Least-squares fit", "detail": detail},
            {"title": "Extract Ea and A", "detail": f"Ea = -slope × R = {format_number(EaJ, 6)} J/mol; A = exp(intercept) = {format_number(A_out, 6)}."},
            {"title": "Result", "detail": result_text},
        ],
        "summary": result_text,
    }


def catalyst_factor(input: Any) -> Dict[str, Any]:
    """Rate enhancement expected when a catalyst lowers the activation energy."""
    if not isinstance(input, dict):
        return _failure("INVALID_INPUT", "Expected an options object.")
    e_unit = _resolve_energy_unit(input.get("energyUnit"))
    if not e_unit["ok"]:
        return e_unit
    t_unit = _resolve_temperature_unit(input.get("temperatureUnit"))
    if not t_unit["ok"]:
        return t_unit
    ea_uncat = input.get("EaUncatalyzed")
    ea_cat = input.get("EaCatalyzed")
    if not _is_num(ea_uncat) or not _is_num(ea_cat):
        return _failure("INVALID_INPUT", "EaUncatalyzed and EaCatalyzed must be finite numbers.")
    t_input = _from_kelvin(298.15, t_unit["unit"]) if input.get("T") is None else input.get("T")
    tk_res = _to_kelvin(t_input, t_unit["unit"])
    if not tk_res["ok"]:
        return tk_res
    delta_j = (float(ea_uncat) - float(ea_cat)) * e_unit["joulesPerMol"]
    if delta_j < 0:
        return _failure("INVALID_INPUT", "The catalyzed activation energy must not exceed the uncatalyzed activation energy.")
    factor = math.exp(delta_j / (R_J_PER_MOL_K * tk_res["kelvin"]))
    factor_out = _clean_number(factor)
    delta_out = _clean_number(float(ea_uncat) - float(ea_cat))
    return {
        "ok": True,
        "factor": factor_out,
        "deltaEa": delta_out,
        "energyUnit": e_unit["unit"],
        "T": _clean_number(t_input),
        "T_K": _clean_number(tk_res["kelvin"]),
        "temperatureUnit": t_unit["unit"],
        "steps": [
            {"title": "Catalyst effect", "detail": "A catalyst provides a lower-energy pathway; assuming the same pre-exponential factor A, the rate is multiplied by exp((Ea(uncatalyzed) - Ea(catalyzed)) / (R T))."},
            {"title": "Activation energy difference", "detail": f"ΔEa = {format_number(ea_uncat, 6)} - {format_number(ea_cat, 6)} = {format_number(delta_out, 6)} {e_unit['unit']} = {format_number(delta_j, 6)} J/mol."},
            {"title": "Result", "detail": f"Rate factor = exp({format_number(delta_j, 6)} / (8.31446261815324 × {format_number(tk_res['kelvin'], 6)})) = {format_number(factor_out, 6)}."},
        ],
        "summary": f"The catalyzed reaction is {format_number(factor_out, 6)} times faster at {format_number(t_input, 6)} {t_unit['unit']}.",
    }


# ---------------------------------------------------------------------------
# Mechanisms and rate-determining steps
# ---------------------------------------------------------------------------

def _molecularity_name(n: int) -> str:
    if n == 1:
        return "unimolecular"
    if n == 2:
        return "bimolecular"
    if n == 3:
        return "termolecular"
    return f"{n}-molecular"


def _parse_mechanism_step(step: Any, index: int) -> Dict[str, Any]:
    eq_text = None
    slow_flag = False
    if isinstance(step, str):
        eq_text = step
    elif isinstance(step, dict):
        eq_text = step.get("equation")
        slow_flag = step.get("slow") is True
    if not isinstance(eq_text, str) or not eq_text.strip():
        return _failure("PARSE_ERROR", f"Step {index + 1} needs an equation string.")
    parsed = parse_equation(eq_text)
    if not parsed["ok"]:
        return _failure(parsed["code"], f"Step {index + 1}: {parsed['error']}")
    for part in [*parsed["reactants"], *parsed["products"]]:
        if abs(part["coefficient"] - round(part["coefficient"])) > 1e-9 or part["coefficient"] < 1:
            return _failure("PARSE_ERROR", f'Step {index + 1}: elementary-step coefficients must be positive integers ("{part["species"]}").')
        part["coefficient"] = int(round(part["coefficient"]))
    molecularity = sum(r["coefficient"] for r in parsed["reactants"])
    return {
        "ok": True,
        "equation": eq_text.strip(),
        "text": parsed["text"],
        "reactants": parsed["reactants"],
        "products": parsed["products"],
        "reversible": parsed["reversible"],
        "molecularity": molecularity,
        "molecularityName": _molecularity_name(molecularity),
        "slowFlag": slow_flag,
    }


def elementary_rate_law(input: Any) -> Dict[str, Any]:
    """Rate law of a single elementary step."""
    if not isinstance(input, dict):
        return _failure("INVALID_INPUT", "Expected an options object.")
    parsed = _parse_mechanism_step(input.get("equation"), 0)
    if not parsed["ok"]:
        return parsed
    units = _default_units(input)
    if not units["ok"]:
        return units
    orders: Dict[str, float] = {}
    for r in parsed["reactants"]:
        orders[r["species"]] = orders.get(r["species"], 0) + r["coefficient"]
    terms = []
    seen = set()
    for r in parsed["reactants"]:
        if r["species"] in seen:
            continue
        seen.add(r["species"])
        terms.append({"species": r["species"], "order": _clean_order(orders[r["species"]])})
    overall_order = _clean_order(sum(t["order"] for t in terms))
    rendered = _rate_law_expression(terms, input.get("constantSymbol") or "k")
    k_units = k_unit_for_order(overall_order, units)
    warnings = []
    if parsed["molecularity"] > 3:
        warnings.append(f"Molecularity {parsed['molecularity']} is unusual for a single elementary step.")
    return {
        "ok": True,
        "equation": parsed["text"],
        "reactants": parsed["reactants"],
        "products": parsed["products"],
        "reversible": parsed["reversible"],
        "molecularity": parsed["molecularity"],
        "molecularityName": parsed["molecularityName"],
        "orders": orders,
        "overallOrder": overall_order,
        "expression": rendered["expression"],
        "latex": rendered["latex"],
        "kUnit": k_units["symbol"] if k_units["ok"] else None,
        "warnings": warnings,
        "steps": [
            {"title": "Elementary step", "detail": f"{parsed['text']} is {parsed['molecularityName']} (molecularity {parsed['molecularity']})."},
            {"title": "Rate law", "detail": "For an elementary step the orders are the reactant coefficients: " + rendered["expression"] + "."},
        ],
        "summary": f"{parsed['text']}: {rendered['expression']} ({parsed['molecularityName']}).",
    }


def _mono_clean(mono: Dict[str, Dict[str, float]]) -> Dict[str, Dict[str, float]]:
    powers = {k: _clean_number(v) for k, v in (mono.get("powers") or {}).items() if abs(v) > 1e-12}
    k_powers = {k: _clean_number(v) for k, v in (mono.get("kPowers") or {}).items() if abs(v) > 1e-12}
    return {"powers": powers, "kPowers": k_powers}


def _mono_mul(a: Dict[str, Dict[str, float]], b: Dict[str, Dict[str, float]]) -> Dict[str, Dict[str, float]]:
    out = {"powers": dict(a.get("powers") or {}), "kPowers": dict(a.get("kPowers") or {})}
    for k, v in (b.get("powers") or {}).items():
        out["powers"][k] = out["powers"].get(k, 0.0) + v
    for k, v in (b.get("kPowers") or {}).items():
        out["kPowers"][k] = out["kPowers"].get(k, 0.0) + v
    return _mono_clean(out)


def _mono_pow(a: Dict[str, Dict[str, float]], exponent: float) -> Dict[str, Dict[str, float]]:
    return _mono_clean({
        "powers": {k: v * exponent for k, v in (a.get("powers") or {}).items()},
        "kPowers": {k: v * exponent for k, v in (a.get("kPowers") or {}).items()},
    })


def _mono_from_species(species: str, exponent: float = 1.0) -> Dict[str, Dict[str, float]]:
    return _mono_clean({"powers": {species: exponent}, "kPowers": {}})


def _cyclic_derived_set(derived: Dict[str, Dict[str, Dict[str, float]]], allowed: Iterable[str]) -> set:
    allowed_set = set(allowed)
    cyclic: set = set()
    state: Dict[str, int] = {}

    def visit(sp: str) -> bool:
        st = state.get(sp, 0)
        if st == 1:
            cyclic.add(sp)
            return True
        if st == 2:
            return sp in cyclic
        state[sp] = 1
        found = False
        expr = derived.get(sp)
        if expr:
            for dep in expr["powers"].keys():
                if dep == sp:
                    cyclic.add(sp)
                    found = True
                    continue
                if dep in allowed_set and dep in derived:
                    if visit(dep):
                        cyclic.add(sp)
                        found = True
        state[sp] = 2
        return found

    for sp in allowed_set:
        if sp in derived:
            visit(sp)
    return cyclic


def _mono_expand(mono: Dict[str, Dict[str, float]], derived: Dict[str, Dict[str, Dict[str, float]]], allowed_species: Optional[Iterable[str]] = None, max_iterations: int = 24) -> Dict[str, Dict[str, float]]:
    allowed = set(allowed_species) if allowed_species is not None else set(derived.keys())
    cyclic = _cyclic_derived_set(derived, allowed)
    cur = _mono_clean(mono)
    for _ in range(max_iterations):
        changed = False
        nxt = {"powers": {}, "kPowers": dict(cur["kPowers"])}
        for species, exponent in cur["powers"].items():
            can_substitute = species in derived and species not in cyclic and species in allowed and abs(exponent) > 1e-12
            if can_substitute:
                changed = True
                nxt = _mono_mul(nxt, _mono_pow(derived[species], exponent))
            else:
                nxt["powers"][species] = nxt["powers"].get(species, 0.0) + exponent
        cur = _mono_clean(nxt)
        if not changed:
            break
    return cur


def _mono_text(mono: Dict[str, Dict[str, float]]) -> str:
    parts = []
    for species, exp in sorted(mono["powers"].items(), key=lambda kv: kv[0]):
        parts.append(f"[{species}]" if exp == 1 else f"[{species}]^{_exp_text(exp)}")
    k_parts = []
    for sym, exp in sorted(mono["kPowers"].items(), key=lambda kv: kv[0]):
        k_parts.append(sym if exp == 1 else f"{sym}^{_exp_text(exp)}")
    all_parts = k_parts + parts
    return "·".join(all_parts) if all_parts else "1"


def _find_overall_multipliers(net_maps: List[Dict[str, float]], probed_species: List[str], max_multiplier: int) -> Optional[Dict[str, Any]]:
    n = len(net_maps)
    m = [1] * n
    best: Optional[List[int]] = None
    best_sum = float("inf")

    def lex_less(a: List[int], b: Optional[List[int]]) -> bool:
        if b is None:
            return True
        for x, y in zip(a, b):
            if x != y:
                return x < y
        return False

    def rec(idx: int, total: int) -> None:
        nonlocal best, best_sum
        if total + (n - idx) > best_sum:
            return
        if idx == n:
            for sp in probed_species:
                s = 0
                for i in range(n):
                    s += m[i] * net_maps[i].get(sp, 0)
                if s != 0:
                    return
            if total < best_sum or (total == best_sum and lex_less(m, best)):
                best_sum = total
                best = list(m)
            return
        for v in range(1, max_multiplier + 1):
            m[idx] = v
            rec(idx + 1, total + v)

    rec(0, 0)
    if best is None:
        return None
    return {"multipliers": best, "sum": best_sum}


def analyze_mechanism(input: Any) -> Dict[str, Any]:
    """Combines elementary steps, classifies intermediates/catalysts and derives the rate law."""
    if not isinstance(input, dict):
        return _failure("INVALID_INPUT", "Expected an options object.")
    raw_steps = input.get("steps")
    if not isinstance(raw_steps, list) or not raw_steps:
        return _failure("INVALID_INPUT", "steps must be a non-empty array of elementary steps.")
    if len(raw_steps) > 7:
        return _failure("INVALID_INPUT", "At most seven elementary steps are supported for combination into an overall reaction.")
    max_multiplier = 6 if input.get("maxMultiplier") is None else input.get("maxMultiplier")
    if not _is_num(max_multiplier) or float(max_multiplier) != int(max_multiplier) or max_multiplier < 1 or max_multiplier > 12:
        return _failure("INVALID_INPUT", "maxMultiplier must be an integer from 1 to 12.")
    max_multiplier = int(max_multiplier)
    units = _default_units(input)
    if not units["ok"]:
        return units
    parsed_steps = []
    for i, raw in enumerate(raw_steps):
        parsed = _parse_mechanism_step(raw, i)
        if not parsed["ok"]:
            return parsed
        parsed_steps.append(parsed)
    flagged_slow = [i for i, st in enumerate(parsed_steps) if st["slowFlag"]]
    if input.get("slowStep") is not None:
        slow_step_input = input.get("slowStep")
        if not _is_num(slow_step_input) or float(slow_step_input) != int(slow_step_input) or slow_step_input < 1 or slow_step_input > len(parsed_steps):
            return _failure("INVALID_INPUT", f"slowStep must be an integer from 1 to {len(parsed_steps)}.")
        slow_index = int(slow_step_input) - 1
        if flagged_slow and (len(flagged_slow) > 1 or flagged_slow[0] != slow_index):
            return _failure("INVALID_INPUT", "slowStep conflicts with the step marked slow: true.")
    elif len(flagged_slow) == 1:
        slow_index = flagged_slow[0]
    elif len(flagged_slow) > 1:
        return _failure("INVALID_INPUT", "Only one step can be marked slow: true.")
    else:
        return _failure("INVALID_INPUT", "Identify the rate-determining step with slowStep (1-based index) or slow: true on one step.")
    warnings: List[str] = []
    for st in parsed_steps:
        if st["molecularity"] > 3:
            warnings.append(f'Step "{st["text"]}" has molecularity {st["molecularity"]}; elementary steps above third order are rare.')
    net_maps: List[Dict[str, float]] = []
    for st in parsed_steps:
        mp: Dict[str, float] = {}
        for r in st["reactants"]:
            mp[r["species"]] = mp.get(r["species"], 0) - r["coefficient"]
        for p in st["products"]:
            mp[p["species"]] = mp.get(p["species"], 0) + p["coefficient"]
        net_maps.append(mp)
    first_seen: List[str] = []
    seen = set()
    appears_reactant = set()
    appears_product = set()
    first_role: Dict[str, str] = {}
    for st in parsed_steps:
        for r in st["reactants"]:
            sp = r["species"]
            if sp not in seen:
                seen.add(sp)
                first_seen.append(sp)
            appears_reactant.add(sp)
            if sp not in first_role:
                first_role[sp] = "reactant"
        for p in st["products"]:
            sp = p["species"]
            if sp not in seen:
                seen.add(sp)
                first_seen.append(sp)
            appears_product.add(sp)
            if sp not in first_role:
                first_role[sp] = "product"
    probed_species = [sp for sp in first_seen if sp in appears_reactant and sp in appears_product]
    combo = _find_overall_multipliers(net_maps, probed_species, max_multiplier)
    if combo is None:
        return _failure("NO_SOLUTION", f"No integer combination of the steps (multipliers 1..{max_multiplier}) cancels every intermediate to give an overall reaction.")
    multipliers = combo["multipliers"]
    net_overall: Dict[str, float] = {}
    for i, st in enumerate(parsed_steps):
        for sp, coeff in net_maps[i].items():
            net_overall[sp] = net_overall.get(sp, 0) + multipliers[i] * coeff
    overall_reactants = [{"species": sp, "coefficient": -net_overall.get(sp, 0)} for sp in first_seen if net_overall.get(sp, 0) < 0]
    overall_products = [{"species": sp, "coefficient": net_overall.get(sp, 0)} for sp in first_seen if net_overall.get(sp, 0) > 0]
    for part in [*overall_reactants, *overall_products]:
        if abs(part["coefficient"] - round(part["coefficient"])) < 1e-12:
            part["coefficient"] = int(round(part["coefficient"]))
    if not overall_reactants or not overall_products:
        return _failure("NO_SOLUTION", "The combined steps do not give a reaction with both reactants and products.")
    all_reversible = all(st["reversible"] for st in parsed_steps)
    arrow = "⇌" if all_reversible else "→"

    def side_text(parts: List[Dict[str, Any]]) -> str:
        return " + ".join(f"{'' if p['coefficient'] == 1 else p['coefficient']}{p['species']}" for p in parts)

    overall_equation = f"{side_text(overall_reactants)} {arrow} {side_text(overall_products)}"
    overall = {
        "equation": overall_equation,
        "latex": f"\\ce{{{overall_equation}}}",
        "reactants": overall_reactants,
        "products": overall_products,
        "multipliers": multipliers,
        "arrow": arrow,
    }
    intermediates = [sp for sp in probed_species if first_role.get(sp) == "product"]
    catalysts = [sp for sp in probed_species if first_role.get(sp) != "product"]
    intermediate_set = set(intermediates)
    derived: Dict[str, Dict[str, Dict[str, float]]] = {}
    equilibrium_steps = []
    for j in range(slow_index):
        st = parsed_steps[j]
        if not st["reversible"]:
            continue
        k_name = f"K{j + 1}"
        product_text = " ".join(f"[{p['species']}]^{p['coefficient']}" for p in st["products"])
        reactant_text = " ".join(f"[{r['species']}]^{r['coefficient']}" for r in st["reactants"])
        equilibrium_steps.append({
            "step": j + 1,
            "K": k_name,
            "expression": f"{k_name} = ({product_text} ) / ({reactant_text})".replace("( ", "(", 1),
        })
        derived_before = dict(derived)
        produced_here: Dict[str, Dict[str, Dict[str, float]]] = {}
        for prod in st["products"]:
            pp = prod["coefficient"]
            mono: Dict[str, Dict[str, float]] = {"powers": {}, "kPowers": {k_name: 1.0 / pp}}
            for rt in st["reactants"]:
                if rt["species"] in intermediate_set and rt["species"] in derived_before:
                    base = derived_before[rt["species"]]
                else:
                    base = _mono_from_species(rt["species"], 1.0)
                mono = _mono_mul(mono, _mono_pow(base, rt["coefficient"] / pp))
            for other in st["products"]:
                if other["species"] == prod["species"]:
                    continue
                if other["species"] in intermediate_set and other["species"] in derived_before:
                    base = derived_before[other["species"]]
                else:
                    base = _mono_from_species(other["species"], 1.0)
                mono = _mono_mul(mono, _mono_pow(base, -other["coefficient"] / pp))
            produced_here[prod["species"]] = _mono_clean(_mono_expand(mono, derived_before, intermediate_set))
        derived.update(produced_here)
    slow_step = parsed_steps[slow_index]
    rate_mono: Dict[str, Dict[str, float]] = {"powers": {}, "kPowers": {f"k{slow_index + 1}": 1.0}}
    for rt in slow_step["reactants"]:
        if rt["species"] in intermediate_set and rt["species"] in derived:
            base = derived[rt["species"]]
        else:
            base = _mono_from_species(rt["species"], 1.0)
        rate_mono = _mono_mul(rate_mono, _mono_pow(base, rt["coefficient"]))
    rate_mono = _mono_clean(_mono_expand(rate_mono, derived, intermediate_set))
    leftover = [sp for sp in rate_mono["powers"] if sp in intermediate_set and abs(rate_mono["powers"][sp]) > 1e-12]
    rate_law_derived = True
    note = None
    if leftover:
        rate_law_derived = False
        note = (
            "The rate law cannot be written in terms of the overall reactants by the pre-equilibrium approximation because intermediate concentration(s) remain: "
            + ", ".join(leftover)
            + ". A steady-state treatment or additional information is needed."
        )
        warnings.append(note)
    rate_law_result = None
    if rate_law_derived:
        orders: Dict[str, float] = {}
        for sp, exp in rate_mono["powers"].items():
            cleaned = _clean_order(exp)
            if abs(cleaned) > 1e-12:
                orders[sp] = cleaned
        order_keys = list(orders.keys())
        overall_reactant_order = [r["species"] for r in overall_reactants if r["species"] in order_keys]
        extras = sorted(sp for sp in order_keys if sp not in overall_reactant_order)
        terms = [{"species": sp, "order": orders[sp]} for sp in [*overall_reactant_order, *extras]]
        overall_order = _clean_order(sum(t["order"] for t in terms))
        rendered = _rate_law_expression(terms, "k_obs")
        k_units = k_unit_for_order(overall_order, units)
        factor_entries = [
            {"symbol": sym, "exponent": _clean_order(exp)}
            for sym, exp in rate_mono["kPowers"].items()
            if abs(exp) > 1e-12
        ]
        factor_entries.sort(key=lambda f: (0 if f["symbol"].startswith("k") else 1, f["symbol"]))

        def factor_text(f: Dict[str, Any]) -> str:
            return f["symbol"] if abs(f["exponent"] - 1) < 1e-12 else f"{f['symbol']}^{_exp_text(f['exponent'])}"

        def factor_latex(f: Dict[str, Any]) -> str:
            sym = f"k_{{{f['symbol'][1:]}}}" if f["symbol"].startswith("k") else f"K_{{{f['symbol'][1:]}}}"
            return sym if abs(f["exponent"] - 1) < 1e-12 else f"{sym}^{{{format_exponent(f['exponent'])}}}"

        constant_factor = {
            "text": "k_obs = " + "·".join(factor_text(f) for f in factor_entries),
            "latex": "k_{\\mathrm{obs}} = " + "\\,".join(factor_latex(f) for f in factor_entries),
            "factors": factor_entries,
        }
        rate_law_result = {
            "orders": orders,
            "overallOrder": overall_order,
            "expression": rendered["expression"],
            "latex": rendered["latex"],
            "constantFactor": constant_factor,
            "kUnit": k_units["symbol"] if k_units["ok"] else None,
        }
    elementary_steps = [
        {
            "index": i + 1,
            "equation": st["text"],
            "reactants": st["reactants"],
            "products": st["products"],
            "reversible": st["reversible"],
            "molecularity": st["molecularity"],
            "molecularityName": st["molecularityName"],
            "role": "slow" if i == slow_index else ("fast equilibrium" if st["reversible"] else "fast"),
        }
        for i, st in enumerate(parsed_steps)
    ]
    worked = []
    worked.append({"title": "Elementary steps", "detail": "; ".join(f"({s['index']}) {s['equation']} [{s['role']}]" for s in elementary_steps) + "."})
    worked.append({"title": "Rate-determining step", "detail": f"Step {slow_index + 1} is slow: {slow_step['text']}."})
    worked.append({"title": "Combine the steps", "detail": f"Multipliers ({', '.join(str(x) for x in multipliers)}) cancel the intermediates and give {overall_equation}."})
    worked.append({"title": "Classify species", "detail": f"Intermediates: {', '.join(intermediates) if intermediates else 'none'}. Catalysts: {', '.join(catalysts) if catalysts else 'none'}."})
    for eqs in equilibrium_steps:
        worked.append({"title": f"Pre-equilibrium for step {eqs['step']}", "detail": eqs["expression"]})
    if rate_law_derived:
        slow_rate_lhs = _mono_text({"powers": {}, "kPowers": {f"k{slow_index + 1}": 1.0}})
        slow_terms = " × ".join(f"[{r['species']}]^{r['coefficient']}" for r in slow_step["reactants"])
        worked.append({"title": "Slow-step rate law", "detail": f"rate = {slow_rate_lhs} × {slow_terms} (elementary step)."})
        worked.append({"title": "Substitute intermediate concentrations", "detail": f"rate = {rate_law_result['expression']}"})
        worked.append({"title": "Collect constants", "detail": f"{rate_law_result['constantFactor']['text']}; k_obs is the observed rate constant."})
        worked.append({"title": "Final rate law", "detail": f"{rate_law_result['expression']} (overall order {format_exponent(rate_law_result['overallOrder'])})."})
    else:
        worked.append({"title": "Rate law", "detail": note})
    summary = (
        f"Overall: {overall_equation}. Slow step {slow_index + 1}: {slow_step['text']}. Rate law: {rate_law_result['expression']}, where {rate_law_result['constantFactor']['text']}."
        if rate_law_derived
        else f"Overall: {overall_equation}. Slow step {slow_index + 1}: {slow_step['text']}. Rate law not derived by pre-equilibrium: {note}"
    )
    return {
        "ok": True,
        "slowStep": slow_index + 1,
        "elementarySteps": elementary_steps,
        "overall": overall,
        "intermediates": intermediates,
        "catalysts": catalysts,
        "rateLawDerived": rate_law_derived,
        "rateLaw": rate_law_result,
        "note": note,
        "warnings": warnings,
        "steps": worked,
        "summary": summary,
    }


__all__ = [
    "KINETICS_VERSION",
    "KINETICS_CONSTANTS",
    "R_J_PER_MOL_K",
    "RATE_LAW_FORMS",
    "format_number",
    "format_exponent",
    "species_to_latex",
    "k_unit_for_order",
    "convert_k",
    "convert_rate",
    "parse_equation",
    "rate_law",
    "evaluate_rate_law",
    "rate_change_factor",
    "average_rate",
    "stoichiometric_rates",
    "orders_from_initial_rates",
    "half_life",
    "integrated_rate_law",
    "time_to_fraction",
    "fit_integrated_rate_law",
    "determine_order",
    "order_from_rate_data",
    "order_from_half_lives",
    "arrhenius_solve",
    "arrhenius_two_point",
    "arrhenius_fit",
    "catalyst_factor",
    "elementary_rate_law",
    "analyze_mechanism",
]
