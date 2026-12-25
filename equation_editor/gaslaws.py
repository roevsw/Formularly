"""Gas-laws engine for Formularly (Python parity module).

Pure standard-library implementation mirroring gaslaws.js. Every public
calculation returns a JSON-ready dict:

    {"ok": True, "kind": ..., ..., "steps": [{"title": ..., "detail": ...}]}
    {"ok": False, "kind": ..., "error": {"code": ..., "message": ...}}

Quantities are given in SI units unless a unit is named, either through a
``{"value": ..., "unit": ...}`` mapping, a ``<name>Unit`` field, or a
``units`` map:

    ideal_gas_law({"n": 1, "T": 273.15, "P": 1, "PUnit": "atm",
                   "solveFor": "V", "VUnit": "L"})

Default units: P Pa, V m^3, n mol, T K; molar mass g/mol; density g/L.
Constants are loaded from data/gas-data.json, which the JavaScript module
mirrors; both test suites verify agreement.
"""
from __future__ import annotations

import json
import math
import os
import re
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

try:  # package import, or standalone import with equation_editor/ on sys.path
    from .resources import resource_candidates
except ImportError:  # pragma: no cover - source-tree script import
    from resources import resource_candidates


# ---------------------------------------------------------------------------
# Constants and tabulated data
# ---------------------------------------------------------------------------

def _find_data_file() -> Path:
    candidates: List[Path] = []
    env_path = os.environ.get("GASLAWS_DATA")
    if env_path:
        candidates.append(Path(env_path))
    here = Path(__file__).resolve().parent
    candidates.extend([
        here / "data" / "gas-data.json",
        here / "gas-data.json",
        here.parent / "data" / "gas-data.json",
    ])
    candidates.extend(resource_candidates("data/gas-data.json"))
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    tried = ", ".join(str(path) for path in candidates)
    raise RuntimeError(f"gas-data.json was not found (looked in: {tried}).")


def _load_data() -> Dict[str, Any]:
    with _find_data_file().open("r", encoding="utf-8") as handle:
        return json.load(handle)


_DATA: Dict[str, Any] = _load_data()

GAS_CONSTANT: float = float(_DATA["gasConstant"]["J/(mol*K)"])
BOLTZMANN_CONSTANT: float = float(_DATA["boltzmannConstant"]["J/K"])
GAS_CONSTANTS: Dict[str, float] = dict(_DATA["gasConstant"])
STANDARD_CONDITIONS: Dict[str, Dict[str, Any]] = {
    key: dict(value) for key, value in _DATA["standardConditions"].items()
}
UNIT_FACTORS: Dict[str, Dict[str, float]] = {
    key: dict(value) for key, value in _DATA["unitFactors"].items()
}
VAN_DER_WAALS_UNITS: Dict[str, str] = dict(_DATA["vanDerWaals"]["units"])
VAN_DER_WAALS: Dict[str, Dict[str, Any]] = {
    key: dict(value) for key, value in _DATA["vanDerWaals"]["gases"].items()
}


def _normalize_name(text: Any) -> str:
    return re.sub(r"[\s_-]+", "", str(text).strip().lower())


_VDW_NAMES: Dict[str, str] = {}
for _key, _entry in VAN_DER_WAALS.items():
    _VDW_NAMES[_normalize_name(_key)] = _key
    _VDW_NAMES[_normalize_name(_entry["name"])] = _key
    for _alias in _entry.get("aliases", []):
        _VDW_NAMES[_normalize_name(_alias)] = _key


# ---------------------------------------------------------------------------
# Errors and result plumbing
# ---------------------------------------------------------------------------

class GasLawError(Exception):
    """Structured error raised inside the engine and returned as a result."""

    def __init__(self, code: str, message: str, details: Optional[Dict[str, Any]] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details or {}


def _fail(code: str, message: str, details: Optional[Dict[str, Any]] = None) -> None:
    raise GasLawError(code, message, details)


def _run(kind: str, fn: Callable[[], Dict[str, Any]]) -> Dict[str, Any]:
    try:
        payload = fn()
        result: Dict[str, Any] = {"ok": True, "kind": kind}
        result.update(payload)
        return result
    except GasLawError as error:
        result = {
            "ok": False,
            "kind": kind,
            "error": {"code": error.code, "message": error.message},
        }
        result.update(error.details)
        return result
    except Exception as error:  # pragma: no cover - defensive boundary
        return {
            "ok": False,
            "kind": kind,
            "error": {"code": "INTERNAL_ERROR", "message": str(error)},
        }


def _is_missing(value: Any) -> bool:
    if value is None or value == "":
        return True
    if isinstance(value, float) and math.isnan(value):
        return True
    return False


def _to_number(value: Any, field: str) -> float:
    if isinstance(value, bool):
        _fail("INVALID_NUMBER", f"{field} must be a finite number.")
    if isinstance(value, (int, float)):
        number = float(value)
        if not math.isfinite(number):
            _fail("INVALID_NUMBER", f"{field} must be a finite number.")
        return number
    if isinstance(value, str) and value.strip() != "":
        try:
            number = float(value.strip())
        except ValueError:
            _fail("INVALID_NUMBER", f"{field} must be a finite number.")
        if not math.isfinite(number):
            _fail("INVALID_NUMBER", f"{field} must be a finite number.")
        return number
    _fail("INVALID_NUMBER", f"{field} must be a finite number.")


def _normalize_unit_text(unit: Any) -> str:
    text = str(unit).strip()
    text = re.sub(r"[·⋅]", "*", text)
    text = re.sub(r"[µμ]", "u", text)
    text = re.sub(r"\s+", "", text)
    return text.lower()


# ---------------------------------------------------------------------------
# Number formatting
# ---------------------------------------------------------------------------

def format_sig_figs(value: Any, sig_figs: int = 4) -> str:
    """Format a finite number with exactly ``sig_figs`` significant figures."""
    try:
        x = float(value)
    except (TypeError, ValueError):
        raise ValueError("format_sig_figs needs a finite number.")
    if not math.isfinite(x):
        raise ValueError("format_sig_figs needs a finite number.")
    if isinstance(sig_figs, bool) or not isinstance(sig_figs, int) or sig_figs < 1 or sig_figs > 15:
        raise ValueError("sig_figs must be an integer from 1 to 15.")
    if x == 0:
        return "0"
    sign = "-" if x < 0 else ""
    ax = abs(x)
    exp = int(math.floor(math.log10(ax)))
    scaled = ax / (10.0 ** exp)
    if scaled >= 10:
        scaled /= 10.0
        exp += 1
    if scaled < 1:
        scaled *= 10.0
        exp -= 1
    digits = str(int(math.floor(scaled * (10 ** (sig_figs - 1)) + 0.5)))
    if len(digits) > sig_figs:
        digits = digits[:sig_figs]
        exp += 1
    while len(digits) < sig_figs:
        digits = "0" + digits
    if exp >= sig_figs or exp < -4:
        mantissa = digits[0] + "." + digits[1:] if len(digits) > 1 else digits
        exponent = ("+" if exp >= 0 else "") + str(exp)
        return f"{sign}{mantissa}e{exponent}"
    if exp >= 0:
        if exp + 1 >= len(digits):
            return sign + digits + "0" * (exp + 1 - len(digits))
        return f"{sign}{digits[:exp + 1]}.{digits[exp + 1:]}"
    return f"{sign}0.{'0' * (-exp - 1)}{digits}"


def round_sig_figs(value: Any, sig_figs: int = 4) -> float:
    """Return a finite number formatted to ``sig_figs`` significant figures."""
    return float(format_sig_figs(value, sig_figs))


def format_general(value: Any, sig_figs: int = 10) -> str:
    """Like format_sig_figs but trailing fractional zeros are removed."""
    text = format_sig_figs(value, sig_figs)
    match = re.match(r"^(-?)(\d+)(?:\.(\d+))?(e[+-]\d+)?$", text)
    if not match:
        return text
    sign, int_part, frac_part, exp_part = match.groups()
    if frac_part is None:
        return text
    frac = frac_part.rstrip("0")
    if exp_part:
        return f"{sign}{int_part}.{frac}{exp_part}" if frac else f"{sign}{int_part}{exp_part}"
    return f"{sign}{int_part}.{frac}" if frac else f"{sign}{int_part}"


def _display(value: float, unit: str, sig_figs: int, general: bool = False) -> Dict[str, Any]:
    text = format_general(value, sig_figs) if general else format_sig_figs(value, sig_figs)
    label = f"{text} {unit}" if unit else text
    rounded = round_sig_figs(value, sig_figs)
    return {"rounded": rounded, "formatted": label, "display": text}


# ---------------------------------------------------------------------------
# Unit resolution and conversion
# ---------------------------------------------------------------------------

DIMENSION_META: Dict[str, Dict[str, str]] = {
    "pressure": {"baseUnit": "Pa", "defaultUnit": "Pa"},
    "volume": {"baseUnit": "m^3", "defaultUnit": "m^3"},
    "mass": {"baseUnit": "kg", "defaultUnit": "kg"},
    "amount": {"baseUnit": "mol", "defaultUnit": "mol"},
    "molarMass": {"baseUnit": "g/mol", "defaultUnit": "g/mol"},
    "density": {"baseUnit": "g/L", "defaultUnit": "g/L"},
    "speed": {"baseUnit": "m/s", "defaultUnit": "m/s"},
}

_NORMALIZED_ALIASES: Dict[str, Dict[str, str]] = {}
for _dimension in DIMENSION_META:
    _alias_map: Dict[str, str] = {}
    for _alias, _target in UNIT_FACTORS[f"{_dimension}Aliases"].items():
        _alias_map[_normalize_unit_text(_alias)] = _target
    _NORMALIZED_ALIASES[_dimension] = _alias_map


def _resolve_unit(unit: Any, dimension: str) -> Tuple[str, float]:
    if dimension not in DIMENSION_META:
        _fail("UNKNOWN_DIMENSION", f"Unknown unit dimension: {dimension}.")
    if _is_missing(unit):
        _fail("UNKNOWN_UNIT", f"A {dimension} unit is required.")
    factors = UNIT_FACTORS[dimension]
    raw = str(unit).strip()
    if raw in factors:
        return raw, float(factors[raw])
    normalized = _normalize_unit_text(raw)
    alias = _NORMALIZED_ALIASES[dimension].get(normalized)
    if alias is not None and alias in factors:
        return alias, float(factors[alias])
    for key, factor in factors.items():
        if _normalize_unit_text(key) == normalized:
            return key, float(factor)
    _fail("UNKNOWN_UNIT", f"Unknown {dimension} unit: {unit}.")


_TEMPERATURE_UNITS = {
    "k": "K", "kelvin": "K", "kelvins": "K",
    "c": "°C", "degc": "°C", "celsius": "°C",
    "f": "°F", "degf": "°F", "fahrenheit": "°F",
    "r": "°R", "degr": "°R", "rankine": "°R",
}


def _normalize_temperature_unit(unit: Any) -> str:
    if _is_missing(unit):
        _fail("UNKNOWN_UNIT", "A temperature unit is required.")
    text = str(unit).strip().lower()
    text = re.sub(r"[µμ]", "u", text)
    text = re.sub(r"[°º]", "", text)
    text = re.sub(r"\s+", "", text)
    text = re.sub(r"^degrees?", "deg", text)
    canonical = _TEMPERATURE_UNITS.get(text)
    if canonical is None:
        _fail("UNKNOWN_UNIT", f"Unknown temperature unit: {unit}.")
    return canonical


def to_kelvin(value: Any, from_unit: Any) -> float:
    unit = _normalize_temperature_unit(from_unit)
    v = _to_number(value, "temperature")
    if unit == "K":
        return v
    if unit == "°C":
        return v + 273.15
    if unit == "°F":
        return (v - 32.0) * 5.0 / 9.0 + 273.15
    return v * 5.0 / 9.0


def from_kelvin(value: Any, to_unit: Any) -> float:
    unit = _normalize_temperature_unit(to_unit)
    v = _to_number(value, "temperature")
    if unit == "K":
        return v
    if unit == "°C":
        return v - 273.15
    if unit == "°F":
        return (v - 273.15) * 9.0 / 5.0 + 32.0
    return v * 9.0 / 5.0


def _convert_dimension(value: Any, from_unit: Any, to_unit: Any, dimension: str,
                       options: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    options = options or {}
    v = _to_number(value, "value")
    from_name, from_factor = _resolve_unit(from_unit, dimension)
    to_name, to_factor = _resolve_unit(to_unit, dimension)
    base = v * from_factor
    result = base / to_factor
    if not math.isfinite(base) or not math.isfinite(result):
        _fail("NON_PHYSICAL_RESULT", "The converted value is not a finite number.")
    sig_figs = options.get("sigFigs")
    text = format_general(result, 10) if sig_figs is None else format_sig_figs(result, sig_figs)
    base_unit = DIMENSION_META[dimension]["baseUnit"]
    return {
        "value": result,
        "unit": to_name,
        "formatted": f"{text} {to_name}",
        "dimension": dimension,
        "si": {"value": base, "unit": base_unit},
        "factorFrom": from_factor,
        "factorTo": to_factor,
        "steps": [
            {"title": "Convert to base unit",
             "detail": f"{format_general(v, 10)} {from_name} = {format_general(base, 10)} {base_unit}"},
            {"title": "Convert to target unit",
             "detail": f"{format_general(base, 10)} {base_unit} = {text} {to_name}"},
        ],
    }


def convert_pressure(value: Any, from_unit: Any, to_unit: Any, options: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    return _run("convertPressure", lambda: _convert_dimension(value, from_unit, to_unit, "pressure", options))


def convert_volume(value: Any, from_unit: Any, to_unit: Any, options: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    return _run("convertVolume", lambda: _convert_dimension(value, from_unit, to_unit, "volume", options))


def convert_mass(value: Any, from_unit: Any, to_unit: Any, options: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    return _run("convertMass", lambda: _convert_dimension(value, from_unit, to_unit, "mass", options))


def convert_amount(value: Any, from_unit: Any, to_unit: Any, options: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    return _run("convertAmount", lambda: _convert_dimension(value, from_unit, to_unit, "amount", options))


def convert_molar_mass(value: Any, from_unit: Any, to_unit: Any, options: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    return _run("convertMolarMass", lambda: _convert_dimension(value, from_unit, to_unit, "molarMass", options))


def convert_density(value: Any, from_unit: Any, to_unit: Any, options: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    return _run("convertDensity", lambda: _convert_dimension(value, from_unit, to_unit, "density", options))


def convert_speed(value: Any, from_unit: Any, to_unit: Any, options: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    return _run("convertSpeed", lambda: _convert_dimension(value, from_unit, to_unit, "speed", options))


def convert_temperature(value: Any, from_unit: Any, to_unit: Any, options: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    def calculate() -> Dict[str, Any]:
        options_local = options or {}
        v = _to_number(value, "value")
        from_name = _normalize_temperature_unit(from_unit)
        to_name = _normalize_temperature_unit(to_unit)
        kelvin = to_kelvin(v, from_name)
        if kelvin < -1e-12:
            _fail("BELOW_ABSOLUTE_ZERO",
                  f"Temperature {format_general(v, 10)} {from_name} is below absolute zero.")
        result = from_kelvin(kelvin, to_name)
        sig_figs = options_local.get("sigFigs")
        text = format_general(result, 10) if sig_figs is None else format_sig_figs(result, sig_figs)
        return {
            "value": result,
            "unit": to_name,
            "formatted": f"{text} {to_name}",
            "dimension": "temperature",
            "si": {"value": kelvin, "unit": "K"},
            "steps": [
                {"title": "Convert to kelvin",
                 "detail": f"{format_general(v, 10)} {from_name} = {format_general(kelvin, 10)} K"},
                {"title": "Convert to target unit",
                 "detail": f"{format_general(kelvin, 10)} K = {text} {to_name}"},
            ],
        }
    return _run("convertTemperature", calculate)


def _normalize_temperature_unit_safe(unit: Any) -> Optional[str]:
    try:
        return _normalize_temperature_unit(unit)
    except GasLawError:
        return None


def _resolve_any_dimension(unit_text: Any) -> Optional[Tuple[str, str, float]]:
    for dimension in DIMENSION_META:
        try:
            name, factor = _resolve_unit(unit_text, dimension)
            return dimension, name, factor
        except GasLawError:
            continue
    return None


def convert_unit(value: Any, from_unit: Any, to_unit: Any, options: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    def calculate() -> Dict[str, Any]:
        options_local = options or {}
        from_text = str(from_unit).strip() if from_unit is not None else ""
        to_text = str(to_unit).strip() if to_unit is not None else ""
        from_norm = _normalize_temperature_unit_safe(from_text)
        to_norm = _normalize_temperature_unit_safe(to_text)
        if from_norm and to_norm:
            return convert_temperature(value, from_text, to_text, options_local)
        if from_norm or to_norm:
            other_text = to_text if from_norm else from_text
            other = _resolve_any_dimension(other_text)
            if other:
                _fail("DIMENSION_MISMATCH",
                      f"Cannot convert temperature ({from_text if from_norm else to_text}) to {other[0]} ({other_text}).")
            _fail("UNKNOWN_UNIT", f"Unknown unit: {other_text}.")
        from_resolved = _resolve_any_dimension(from_text)
        to_resolved = _resolve_any_dimension(to_text)
        if not from_resolved and not to_resolved:
            _fail("UNKNOWN_UNIT", f"Unknown unit: {from_text} or {to_text}.")
        if not from_resolved:
            _fail("UNKNOWN_UNIT", f"Unknown unit: {from_text}.")
        if not to_resolved:
            _fail("UNKNOWN_UNIT", f"Unknown unit: {to_text}.")
        if from_resolved[0] != to_resolved[0]:
            _fail("DIMENSION_MISMATCH",
                  f"Cannot convert {from_resolved[0]} ({from_text}) to {to_resolved[0]} ({to_text}).")
        return _convert_dimension(value, from_text, to_text, from_resolved[0], options_local)
    return _run("convertUnit", calculate)


def gas_constant(unit: str = "J/(mol*K)") -> Dict[str, Any]:
    def calculate() -> Dict[str, Any]:
        raw = str(unit).strip()
        key = next((candidate for candidate in GAS_CONSTANTS if candidate == raw), None)
        if key is None:
            normalized = _normalize_unit_text(raw)
            key = next((candidate for candidate in GAS_CONSTANTS
                        if _normalize_unit_text(candidate) == normalized), None)
        if key is None:
            known = ", ".join(GAS_CONSTANTS.keys())
            _fail("UNKNOWN_UNIT", f"Unknown gas-constant unit: {unit}. Known units: {known}.")
        value = float(GAS_CONSTANTS[key])
        return {
            "value": value,
            "unit": key,
            "formatted": f"{format_general(value, 12)} {key}",
            "steps": [
                {"title": "Molar gas constant",
                 "detail": "R = N_A * k_B = 8.31446261815324 J/(mol*K) (CODATA 2022, exact)"},
                {"title": "Convert", "detail": f"R = {format_general(value, 12)} {key}"},
            ],
        }
    return _run("gasConstant", calculate)


# ---------------------------------------------------------------------------
# Input helpers
# ---------------------------------------------------------------------------

def _read_quantity(args: Dict[str, Any], key: str, default_unit: str) -> Optional[Dict[str, Any]]:
    raw = args.get(key)
    if _is_missing(raw):
        return None
    units_map = args.get("units") if isinstance(args.get("units"), dict) else {}
    unit_from_args = args.get(f"{key}Unit")
    if unit_from_args is None:
        unit_from_args = units_map.get(key)
    if isinstance(raw, dict):
        if _is_missing(raw.get("value")):
            _fail("MISSING_INPUT", f"Quantity {key} needs a value.")
        value = _to_number(raw.get("value"), key)
        unit = raw.get("unit")
        if unit is None:
            unit = unit_from_args if unit_from_args is not None else default_unit
        return {"value": value, "unit": str(unit)}
    value = _to_number(raw, key)
    unit = unit_from_args if unit_from_args is not None else default_unit
    return {"value": value, "unit": str(unit)}


def _unit_for(args: Dict[str, Any], key: str, default_unit: str) -> str:
    units_map = args.get("units") if isinstance(args.get("units"), dict) else {}
    unit = args.get(f"{key}Unit")
    if unit is None:
        unit = units_map.get(key)
    if unit is None:
        unit = default_unit
    return str(unit)


def _require_quantity(quantity: Optional[Dict[str, Any]], field: str) -> Dict[str, Any]:
    if quantity is None:
        _fail("MISSING_INPUTS", f"Missing required quantity: {field}.")
    return quantity


def _require_positive(quantity: Optional[Dict[str, Any]], field: str) -> Dict[str, Any]:
    _require_quantity(quantity, field)
    if not (quantity["value"] > 0):
        _fail("NON_POSITIVE", f"{field} must be greater than zero.")
    return quantity


def _read_temperature(args: Dict[str, Any], key: str = "T") -> float:
    quantity = _require_quantity(_read_quantity(args, key, "K"), key)
    return _si_quantity(quantity, "temperature", key)


def _si_quantity(quantity: Dict[str, Any], dimension: str, field: str) -> float:
    if dimension == "temperature":
        kelvin = to_kelvin(quantity["value"], quantity["unit"])
        if kelvin <= 0:
            _fail("TEMPERATURE_RANGE", f"{field} must be above absolute zero (0 K).")
        return kelvin
    _, factor = _resolve_unit(quantity["unit"], dimension)
    return quantity["value"] * factor


def _make_steps(items: List[Dict[str, Any]]) -> List[Dict[str, str]]:
    return [
        {"title": item["title"], "detail": str(item["detail"])}
        for item in items
        if item and item.get("detail") is not None
    ]


def _parse_sig_figs(args: Dict[str, Any]) -> int:
    sig_figs = args.get("sigFigs", 4)
    if isinstance(sig_figs, bool) or not isinstance(sig_figs, int) or sig_figs < 1 or sig_figs > 15:
        _fail("INVALID_SIG_FIGS", "sigFigs must be an integer from 1 to 15.")
    return sig_figs


def _tolerance_of(args: Dict[str, Any]) -> float:
    tolerance = args.get("tolerance", 1e-6)
    tolerance = _to_number(tolerance, "tolerance")
    if not (tolerance > 0):
        _fail("INVALID_TOLERANCE", "tolerance must be greater than zero.")
    return tolerance


# ---------------------------------------------------------------------------
# Ideal gas law
# ---------------------------------------------------------------------------

_IDEAL_DEFAULT_UNITS = {"P": "Pa", "V": "m^3", "n": "mol", "T": "K"}
_IDEAL_SI_UNITS = {"P": "Pa", "V": "m^3", "n": "mol", "T": "K"}
_IDEAL_DIMENSIONS = {"P": "pressure", "V": "volume", "n": "amount", "T": "temperature"}


def ideal_gas_law(args: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    def calculate() -> Dict[str, Any]:
        input_args = args if isinstance(args, dict) else {}
        sig_figs = _parse_sig_figs(input_args)
        tolerance = _tolerance_of(input_args)
        quantities: Dict[str, Dict[str, Any]] = {}
        missing: List[str] = []
        for key in ("P", "V", "n", "T"):
            quantity = _read_quantity(input_args, key, _IDEAL_DEFAULT_UNITS[key])
            if quantity is None:
                missing.append(key)
            else:
                quantities[key] = quantity
        unknown = input_args.get("solveFor")
        unknown = None if unknown is None else str(unknown)
        if unknown is not None:
            if unknown not in ("P", "V", "n", "T"):
                _fail("INVALID_SOLVE_FOR", f"solveFor must be one of P, V, n, T (got {unknown}).")
            if len(missing) > 1 or (len(missing) == 1 and missing[0] != unknown):
                _fail("MISSING_INPUTS", f"Provide the three known quantities when solving for {unknown}.")
            quantities.pop(unknown, None)
        elif len(missing) == 1:
            unknown = missing[0]
        elif len(missing) > 1:
            _fail("MISSING_INPUTS",
                  f"Missing quantities: {', '.join(missing)}. Provide all but one of P, V, n, T.")

        si: Dict[str, float] = {}
        for key, quantity in quantities.items():
            value = quantity["value"]
            if key == "T":
                si[key] = _si_quantity(quantity, _IDEAL_DIMENSIONS[key], key)
                continue
            if key == "n":
                if value < 0:
                    _fail("NON_POSITIVE", "n must not be negative.")
            elif not (value > 0):
                _fail("NON_POSITIVE", f"{key} must be greater than zero.")
            si[key] = _si_quantity(quantity, _IDEAL_DIMENSIONS[key], key)

        R = GAS_CONSTANT
        formula_text = "P*V = n*R*T"
        rearranged = {
            "P": "P = n*R*T / V",
            "V": "V = n*R*T / P",
            "n": "n = P*V / (R*T)",
            "T": "T = P*V / (n*R)",
        }
        output_unit = _unit_for(input_args, unknown, _IDEAL_DEFAULT_UNITS[unknown]) if unknown else ""

        if unknown is None:
            implied_p = si["n"] * R * si["T"] / si["V"]
            residual = (si["P"] - implied_p) / implied_p
            consistent = abs(residual) <= tolerance
            details: Dict[str, Any] = {
                "mode": "check",
                "consistent": consistent,
                "residual": residual,
                "implied": {"P": implied_p, "unit": "Pa"},
                "si": si,
                "tolerance": tolerance,
            }
            if not consistent:
                _fail("INCONSISTENT",
                      f"The four quantities do not satisfy PV = nRT (relative residual {format_general(residual, 6)}).",
                      details)
            return {
                **details,
                "quantity": None,
                "value": residual,
                "unit": "1",
                "formatted": f"consistent (relative residual {format_general(residual, 3)})",
                "display": format_general(residual, 3),
                "sigFigs": sig_figs,
                "formula": formula_text,
                "rearranged": "P*V = n*R*T",
                "inputs": dict(quantities),
                "steps": _make_steps([
                    {"title": "Ideal gas law", "detail": formula_text},
                    {"title": "Check", "detail": f"P_ideal = n*R*T / V = {format_general(implied_p, 12)} Pa"},
                    {"title": "Compare",
                     "detail": f"Relative residual = (P - P_ideal) / P_ideal = {format_general(residual, 6)} (tolerance {format_general(tolerance, 3)})"},
                    {"title": "Result", "detail": "The supplied values satisfy PV = nRT."},
                ]),
            }

        si.pop(unknown, None)
        if unknown == "P":
            si["P"] = si["n"] * R * si["T"] / si["V"]
        elif unknown == "V":
            si["V"] = si["n"] * R * si["T"] / si["P"]
        elif unknown == "n":
            si["n"] = si["P"] * si["V"] / (R * si["T"])
        else:
            si["T"] = si["P"] * si["V"] / (si["n"] * R)
        if not math.isfinite(si[unknown]) or not (si[unknown] > 0):
            _fail("NON_PHYSICAL_RESULT", f"The solved {unknown} is not a positive finite number.")

        si_value = si[unknown]
        if unknown == "T":
            unit_label = _normalize_temperature_unit(output_unit)
            value = from_kelvin(si_value, output_unit)
        else:
            unit_label, factor = _resolve_unit(output_unit, _IDEAL_DIMENSIONS[unknown])
            value = si_value / factor
        disp = _display(value, unit_label, sig_figs)

        substitution = {
            "P": f"P = ({format_general(si['n'], 9)} mol) * ({format_general(R, 10)} J/(mol*K)) * ({format_general(si['T'], 9)} K) / ({format_general(si['V'], 9)} m^3)",
            "V": f"V = ({format_general(si['n'], 9)} mol) * ({format_general(R, 10)} J/(mol*K)) * ({format_general(si['T'], 9)} K) / ({format_general(si['P'], 9)} Pa)",
            "n": f"n = ({format_general(si['P'], 9)} Pa) * ({format_general(si['V'], 9)} m^3) / (({format_general(R, 10)} J/(mol*K)) * ({format_general(si['T'], 9)} K))",
            "T": f"T = ({format_general(si['P'], 9)} Pa) * ({format_general(si['V'], 9)} m^3) / (({format_general(si['n'], 9)} mol) * ({format_general(R, 10)} J/(mol*K)))",
        }[unknown]
        si_label = _IDEAL_SI_UNITS[unknown]
        result_text = f"{format_general(si_value, 9)} {si_label}"
        converted_text = "" if unit_label == si_label else f" = {format_general(value, 9)} {unit_label}"

        return {
            "mode": "solve",
            "quantity": unknown,
            "value": value,
            "unit": unit_label,
            "rounded": disp["rounded"],
            "formatted": disp["formatted"],
            "display": disp["display"],
            "sigFigs": sig_figs,
            "formula": formula_text,
            "rearranged": rearranged[unknown],
            "si": si,
            "inputs": dict(quantities),
            "steps": _make_steps([
                {"title": "Ideal gas law", "detail": formula_text},
                {"title": f"Solve for {unknown}", "detail": rearranged[unknown]},
                {"title": "Substitute SI values", "detail": substitution},
                {"title": "Result", "detail": f"{unknown} = {result_text}{converted_text} = {disp['formatted']}"},
            ]),
        }
    return _run("idealGasLaw", calculate)


# ---------------------------------------------------------------------------
# Combined gas law and the simple gas laws
# ---------------------------------------------------------------------------

_COMBINED_KEYS = ["P1", "V1", "T1", "P2", "V2", "T2"]
_COMBINED_BASE = {"P": "Pa", "V": "m^3", "T": "K"}


def _combined_key_info(key: str) -> Tuple[str, str]:
    base = key[0]
    if base == "P":
        return "pressure", "Pa"
    if base == "V":
        return "volume", "m^3"
    return "temperature", "K"


def combined_gas_law(args: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    def calculate() -> Dict[str, Any]:
        input_args = args if isinstance(args, dict) else {}
        sig_figs = _parse_sig_figs(input_args)
        tolerance = _tolerance_of(input_args)
        quantities: Dict[str, Dict[str, Any]] = {}
        missing: List[str] = []
        for key in _COMBINED_KEYS:
            quantity = _read_quantity(input_args, key, _COMBINED_BASE[key[0]])
            if quantity is None:
                missing.append(key)
            else:
                quantities[key] = quantity
        unknown = input_args.get("solveFor")
        unknown = None if unknown is None else str(unknown)
        if unknown is not None:
            if unknown not in _COMBINED_KEYS:
                _fail("INVALID_SOLVE_FOR",
                      f"solveFor must be one of {', '.join(_COMBINED_KEYS)} (got {unknown}).")
            if len(missing) > 1 or (len(missing) == 1 and missing[0] != unknown):
                _fail("MISSING_INPUTS", f"Provide the five known quantities when solving for {unknown}.")
            quantities.pop(unknown, None)
        elif len(missing) == 1:
            unknown = missing[0]
        elif len(missing) > 1:
            _fail("MISSING_INPUTS",
                  f"Missing quantities: {', '.join(missing)}. Provide all but one of {', '.join(_COMBINED_KEYS)}.")

        si: Dict[str, float] = {}
        for key, quantity in quantities.items():
            dimension, _ = _combined_key_info(key)
            if dimension != "temperature" and not (quantity["value"] > 0):
                _fail("NON_POSITIVE", f"{key} must be greater than zero.")
            si[key] = _si_quantity(quantity, dimension, key)

        if unknown is None:
            lhs = si["P1"] * si["V1"] / si["T1"]
            rhs = si["P2"] * si["V2"] / si["T2"]
            residual = (lhs - rhs) / rhs
            consistent = abs(residual) <= tolerance
            details: Dict[str, Any] = {
                "mode": "check",
                "consistent": consistent,
                "residual": residual,
                "si": si,
                "tolerance": tolerance,
            }
            if not consistent:
                _fail("INCONSISTENT",
                      f"The two states do not satisfy P1*V1/T1 = P2*V2/T2 (relative residual {format_general(residual, 6)}).",
                      details)
            return {
                **details,
                "quantity": None,
                "value": residual,
                "unit": "1",
                "formatted": f"consistent (relative residual {format_general(residual, 3)})",
                "display": format_general(residual, 3),
                "sigFigs": sig_figs,
                "formula": "P1*V1/T1 = P2*V2/T2",
                "rearranged": "P1*V1/T1 = P2*V2/T2",
                "inputs": dict(quantities),
                "steps": _make_steps([
                    {"title": "Combined gas law", "detail": "P1*V1/T1 = P2*V2/T2"},
                    {"title": "Compare states",
                     "detail": f"P1*V1/T1 = {format_general(lhs, 12)} J/K and P2*V2/T2 = {format_general(rhs, 12)} J/K"},
                    {"title": "Result", "detail": "The supplied values satisfy the combined gas law."},
                ]),
            }

        si.pop(unknown, None)
        rearranged = {
            "P1": "P1 = P2*V2*T1 / (V1*T2)",
            "V1": "V1 = P2*V2*T1 / (P1*T2)",
            "T1": "T1 = P1*V1*T2 / (P2*V2)",
            "P2": "P2 = P1*V1*T2 / (T1*V2)",
            "V2": "V2 = P1*V1*T2 / (T1*P2)",
            "T2": "T2 = P2*V2*T1 / (P1*V1)",
        }
        if unknown == "P1":
            si["P1"] = si["P2"] * si["V2"] * si["T1"] / (si["V1"] * si["T2"])
        elif unknown == "V1":
            si["V1"] = si["P2"] * si["V2"] * si["T1"] / (si["P1"] * si["T2"])
        elif unknown == "T1":
            si["T1"] = si["P1"] * si["V1"] * si["T2"] / (si["P2"] * si["V2"])
        elif unknown == "P2":
            si["P2"] = si["P1"] * si["V1"] * si["T2"] / (si["T1"] * si["V2"])
        elif unknown == "V2":
            si["V2"] = si["P1"] * si["V1"] * si["T2"] / (si["T1"] * si["P2"])
        else:
            si["T2"] = si["P2"] * si["V2"] * si["T1"] / (si["P1"] * si["V1"])
        if not math.isfinite(si[unknown]) or not (si[unknown] > 0):
            _fail("NON_PHYSICAL_RESULT", f"The solved {unknown} is not a positive finite number.")

        dimension, default_unit = _combined_key_info(unknown)
        output_unit = _unit_for(input_args, unknown, default_unit)
        si_value = si[unknown]
        if dimension == "temperature":
            unit_label = _normalize_temperature_unit(output_unit)
            value = from_kelvin(si_value, unit_label)
        else:
            unit_label, factor = _resolve_unit(output_unit, dimension)
            value = si_value / factor
        disp = _display(value, unit_label, sig_figs)
        si_label = _COMBINED_BASE[unknown[0]]
        converted_text = "" if unit_label == si_label else f" = {format_general(value, 9)} {unit_label}"
        return {
            "mode": "solve",
            "quantity": unknown,
            "value": value,
            "unit": unit_label,
            "rounded": disp["rounded"],
            "formatted": disp["formatted"],
            "display": disp["display"],
            "sigFigs": sig_figs,
            "formula": "P1*V1/T1 = P2*V2/T2",
            "rearranged": rearranged[unknown],
            "si": si,
            "inputs": dict(quantities),
            "steps": _make_steps([
                {"title": "Combined gas law", "detail": "P1*V1/T1 = P2*V2/T2 (amount fixed)"},
                {"title": f"Solve for {unknown}", "detail": rearranged[unknown]},
                {"title": "Substitute SI values", "detail": f"{unknown} = {format_general(si_value, 9)} {si_label}"},
                {"title": "Result", "detail": f"{unknown} = {format_general(si_value, 9)} {si_label}{converted_text} = {disp['formatted']}"},
            ]),
        }
    return _run("combinedGasLaw", calculate)


def _ratio_law(kind: str, args: Optional[Dict[str, Any]], config: Dict[str, Any]) -> Dict[str, Any]:
    def calculate() -> Dict[str, Any]:
        input_args = args if isinstance(args, dict) else {}
        sig_figs = _parse_sig_figs(input_args)
        tolerance = _tolerance_of(input_args)
        x_key = config["xKey"]
        y_key = config["yKey"]
        x_dimension = config["xDimension"]
        y_dimension = config["yDimension"]
        defaults = {x_key: config["xDefault"], y_key: config["yDefault"]}
        dims = {x_key: x_dimension, y_key: y_dimension}
        keys = [f"{x_key}1", f"{y_key}1", f"{x_key}2", f"{y_key}2"]
        quantities: Dict[str, Dict[str, Any]] = {}
        missing: List[str] = []
        for key in keys:
            quantity = _read_quantity(input_args, key, defaults[key[0]])
            if quantity is None:
                missing.append(key)
            else:
                quantities[key] = quantity
        unknown = input_args.get("solveFor")
        unknown = None if unknown is None else str(unknown)
        if unknown is not None:
            if unknown not in keys:
                _fail("INVALID_SOLVE_FOR", f"solveFor must be one of {', '.join(keys)} (got {unknown}).")
            if len(missing) > 1 or (len(missing) == 1 and missing[0] != unknown):
                _fail("MISSING_INPUTS", f"Provide the three known quantities when solving for {unknown}.")
            quantities.pop(unknown, None)
        elif len(missing) == 1:
            unknown = missing[0]
        elif len(missing) > 1:
            _fail("MISSING_INPUTS",
                  f"Missing quantities: {', '.join(missing)}. Provide all but one of {', '.join(keys)}.")

        si: Dict[str, float] = {}
        for key, quantity in quantities.items():
            base = key[0]
            if dims[base] != "temperature" and not (quantity["value"] > 0):
                _fail("NON_POSITIVE", f"{key} must be greater than zero.")
            si[key] = _si_quantity(quantity, dims[base], key)

        x1, x2 = f"{x_key}1", f"{x_key}2"
        y1, y2 = f"{y_key}1", f"{y_key}2"
        exponent = config["exponent"]
        equation = config["equation"]
        name = config["name"]

        if unknown is None:
            lhs = si[x1] * (si[y1] ** exponent)
            rhs = si[x2] * (si[y2] ** exponent)
            residual = (lhs - rhs) / rhs
            consistent = abs(residual) <= tolerance
            details: Dict[str, Any] = {"mode": "check", "consistent": consistent,
                                       "residual": residual, "si": si, "tolerance": tolerance}
            if not consistent:
                _fail("INCONSISTENT",
                      f"The two states do not satisfy {equation} (relative residual {format_general(residual, 6)}).",
                      details)
            return {
                **details,
                "quantity": None,
                "value": residual,
                "unit": "1",
                "formatted": f"consistent (relative residual {format_general(residual, 3)})",
                "display": format_general(residual, 3),
                "sigFigs": sig_figs,
                "formula": equation,
                "rearranged": equation,
                "inputs": dict(quantities),
                "steps": _make_steps([
                    {"title": name, "detail": equation},
                    {"title": "Compare states", "detail": f"Relative residual = {format_general(residual, 6)}"},
                    {"title": "Result", "detail": f"The supplied values satisfy {name}."},
                ]),
            }

        si.pop(unknown, None)
        if exponent == 1:
            rearranged_map = {
                x2: f"{x2} = {x1}*{y1}/{y2}",
                x1: f"{x1} = {x2}*{y2}/{y1}",
                y2: f"{y2} = {y1}*{x1}/{x2}",
                y1: f"{y1} = {y2}*{x2}/{x1}",
            }
        else:
            rearranged_map = {
                x2: f"{x2} = {x1}*{y2}/{y1}",
                x1: f"{x1} = {x2}*{y1}/{y2}",
                y2: f"{y2} = {y1}*{x2}/{x1}",
                y1: f"{y1} = {y2}*{x1}/{x2}",
            }
        if unknown == x2:
            si[x2] = si[x1] * (si[y1] / si[y2]) ** exponent
        elif unknown == x1:
            si[x1] = si[x2] * (si[y2] / si[y1]) ** exponent
        elif unknown == y2:
            si[y2] = si[y1] * (si[x1] / si[x2]) ** (1.0 / exponent)
        else:
            si[y1] = si[y2] * (si[x2] / si[x1]) ** (1.0 / exponent)
        if not math.isfinite(si[unknown]) or not (si[unknown] > 0):
            _fail("NON_PHYSICAL_RESULT", f"The solved {unknown} is not a positive finite number.")

        base = unknown[0]
        output_unit = _unit_for(input_args, unknown, defaults[base])
        if dims[base] == "temperature":
            unit_label = _normalize_temperature_unit(output_unit)
            value = from_kelvin(si[unknown], unit_label)
            si_unit = "K"
        else:
            unit_label, factor = _resolve_unit(output_unit, dims[base])
            value = si[unknown] / factor
            si_unit = DIMENSION_META[dims[base]]["baseUnit"]
        disp = _display(value, unit_label, sig_figs)
        converted_text = "" if unit_label == si_unit else f" = {format_general(value, 9)} {unit_label}"
        return {
            "mode": "solve",
            "quantity": unknown,
            "value": value,
            "unit": unit_label,
            "rounded": disp["rounded"],
            "formatted": disp["formatted"],
            "display": disp["display"],
            "sigFigs": sig_figs,
            "formula": equation,
            "rearranged": rearranged_map[unknown],
            "si": si,
            "inputs": dict(quantities),
            "steps": _make_steps([
                {"title": name, "detail": equation},
                {"title": f"Solve for {unknown}", "detail": rearranged_map[unknown]},
                {"title": "Substitute SI values", "detail": f"{unknown} = {format_general(si[unknown], 9)} {si_unit}"},
                {"title": "Result", "detail": f"{unknown} = {format_general(si[unknown], 9)} {si_unit}{converted_text} = {disp['formatted']}"},
            ]),
        }
    return _run(kind, calculate)


def boyles_law(args: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    return _ratio_law("boylesLaw", args, {
        "xKey": "P", "yKey": "V", "xDimension": "pressure", "yDimension": "volume",
        "xDefault": "Pa", "yDefault": "m^3", "exponent": 1,
        "equation": "P1*V1 = P2*V2", "name": "Boyle's law (constant T and n)",
    })


def charles_law(args: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    return _ratio_law("charlesLaw", args, {
        "xKey": "V", "yKey": "T", "xDimension": "volume", "yDimension": "temperature",
        "xDefault": "m^3", "yDefault": "K", "exponent": -1,
        "equation": "V1/T1 = V2/T2", "name": "Charles's law (constant P and n)",
    })


def gay_lussac_law(args: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    return _ratio_law("gayLussacLaw", args, {
        "xKey": "P", "yKey": "T", "xDimension": "pressure", "yDimension": "temperature",
        "xDefault": "Pa", "yDefault": "K", "exponent": -1,
        "equation": "P1/T1 = P2/T2", "name": "Gay-Lussac's law (constant V and n)",
    })


def avogadro_law(args: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    return _ratio_law("avogadroLaw", args, {
        "xKey": "V", "yKey": "n", "xDimension": "volume", "yDimension": "amount",
        "xDefault": "m^3", "yDefault": "mol", "exponent": -1,
        "equation": "V1/n1 = V2/n2", "name": "Avogadro's law (constant P and T)",
    })


# ---------------------------------------------------------------------------
# Dalton's law of partial pressures
# ---------------------------------------------------------------------------

def daltons_law(args: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    def calculate() -> Dict[str, Any]:
        input_args = args if isinstance(args, dict) else {}
        sig_figs = _parse_sig_figs(input_args)
        tolerance = _tolerance_of(input_args)
        gases = input_args.get("gases")
        if not isinstance(gases, list) or len(gases) == 0:
            _fail("MISSING_INPUTS", "gases must be a non-empty array of gas entries.")
        units_map = input_args.get("units") if isinstance(input_args.get("units"), dict) else {}
        p_unit_input = input_args.get("PUnit", input_args.get("PtotalUnit", units_map.get("P", "Pa")))
        p_unit_name, p_unit_factor = _resolve_unit(p_unit_input, "pressure")
        entries: List[Dict[str, Any]] = []
        for index, gas in enumerate(gases):
            if not isinstance(gas, dict):
                _fail("INVALID_INPUT", f"gases[{index}] must be an object.")
            entries.append({
                "name": gas.get("name", gas.get("formula", f"Gas {index + 1}")),
                "n": None if _is_missing(gas.get("n")) else _to_number(gas.get("n"), f"gases[{index}].n"),
                "x": None if _is_missing(gas.get("x")) else _to_number(gas.get("x"), f"gases[{index}].x"),
                "P": None if _is_missing(gas.get("P")) else _to_number(gas.get("P"), f"gases[{index}].P"),
            })

        has_n = any(g["n"] is not None for g in entries)
        has_x = any(g["x"] is not None for g in entries)
        has_p = any(g["P"] is not None for g in entries)
        modes = sum(1 for flag in (has_n, has_x, has_p) if flag)
        if modes == 0:
            _fail("MISSING_INPUTS", "Each gas needs an amount n, a mole fraction x, or a partial pressure P.")
        if modes > 1:
            _fail("MIXED_INPUTS", "Use only one of n, x, or P across the gas entries.")

        t_quantity = _read_quantity(input_args, "T", "K")
        v_quantity = _read_quantity(input_args, "V", "m^3")

        def read_p_total() -> Optional[Dict[str, Any]]:
            raw = input_args.get("Ptotal")
            if _is_missing(raw):
                return None
            unit_from_args = input_args.get("PtotalUnit")
            if unit_from_args is None:
                unit_from_args = input_args.get("PUnit")
            if unit_from_args is None:
                unit_from_args = units_map.get("Ptotal", units_map.get("P", "Pa"))
            if isinstance(raw, dict):
                if _is_missing(raw.get("value")):
                    _fail("MISSING_INPUT", "Quantity Ptotal needs a value.")
                unit = raw.get("unit")
                if unit is None:
                    unit = unit_from_args
                return {"value": _to_number(raw.get("value"), "Ptotal"), "unit": str(unit)}
            return {"value": _to_number(raw, "Ptotal"), "unit": str(unit_from_args)}

        p_total_quantity = read_p_total()
        n_unit = input_args.get("nUnit", units_map.get("n", "mol"))
        _, amount_factor = _resolve_unit(n_unit, "amount")

        total_moles: Optional[float] = None
        total_pressure_pa: Optional[float] = None
        partial_pa: List[float] = []
        fractions: List[float] = []
        mode: str

        if has_n:
            if any(g["n"] is None for g in entries):
                _fail("MIXED_INPUTS", "All gas entries must provide n when amounts are used.")
            if any(not (g["n"] >= 0) for g in entries):
                _fail("NON_POSITIVE", "Gas amounts n must not be negative.")
            moles = [g["n"] * amount_factor for g in entries]
            total_moles = sum(moles)
            if not (total_moles > 0):
                _fail("NON_POSITIVE", "The total amount of gas must be greater than zero.")
            fractions = [m / total_moles for m in moles]
            if t_quantity is not None and v_quantity is not None:
                t_kelvin = _si_quantity(t_quantity, "temperature", "T")
                v_si = _si_quantity(v_quantity, "volume", "V")
                if not (v_si > 0):
                    _fail("NON_POSITIVE", "V must be greater than zero.")
                partial_pa = [m * GAS_CONSTANT * t_kelvin / v_si for m in moles]
                total_pressure_pa = sum(partial_pa)
                if p_total_quantity is not None:
                    given = _si_quantity(p_total_quantity, "pressure", "Ptotal")
                    residual = (given - total_pressure_pa) / total_pressure_pa
                    if abs(residual) > tolerance:
                        _fail("INCONSISTENT",
                              f"Ptotal disagrees with the amounts, T and V (relative residual {format_general(residual, 6)}).")
                mode = "ideal"
            elif p_total_quantity is not None:
                total_pressure_pa = _si_quantity(p_total_quantity, "pressure", "Ptotal")
                if not (total_pressure_pa > 0):
                    _fail("NON_POSITIVE", "Ptotal must be greater than zero.")
                partial_pa = [x * total_pressure_pa for x in fractions]
                mode = "moleFraction"
            else:
                _fail("MISSING_INPUTS", "Provide T and V, or Ptotal, together with the gas amounts n.")
        elif has_x:
            if any(g["x"] is None for g in entries):
                _fail("MIXED_INPUTS", "All gas entries must provide x when mole fractions are used.")
            if any(not (g["x"] >= 0) for g in entries):
                _fail("NON_POSITIVE", "Mole fractions must not be negative.")
            fractions = [g["x"] for g in entries]
            total_fraction = sum(fractions)
            if abs(total_fraction - 1.0) > 1e-6:
                _fail("MOLE_FRACTIONS_SUM",
                      f"Mole fractions must sum to 1 (got {format_general(total_fraction, 9)}).")
            if p_total_quantity is None:
                _fail("MISSING_INPUTS", "Ptotal is required when mole fractions x are supplied.")
            total_pressure_pa = _si_quantity(p_total_quantity, "pressure", "Ptotal")
            if not (total_pressure_pa > 0):
                _fail("NON_POSITIVE", "Ptotal must be greater than zero.")
            partial_pa = [x * total_pressure_pa for x in fractions]
            mode = "moleFraction"
        else:
            missing_p = sum(1 for g in entries if g["P"] is None)
            if missing_p > 1:
                _fail("MISSING_INPUTS", "At most one gas may omit its partial pressure P.")
            if missing_p == 1 and p_total_quantity is None:
                _fail("MISSING_INPUTS", "Ptotal is required to find the missing partial pressure.")
            if p_total_quantity is not None:
                total_pressure_pa = _si_quantity(p_total_quantity, "pressure", "Ptotal")
            partial_pa = [None if g["P"] is None else g["P"] * p_unit_factor for g in entries]  # type: ignore[list-item]
            known_sum = sum(p for p in partial_pa if p is not None)
            if missing_p == 1:
                missing_index = partial_pa.index(None)
                remainder = total_pressure_pa - known_sum  # type: ignore[operator]
                if not (remainder > 0):
                    _fail("NON_PHYSICAL_RESULT",
                          "The missing partial pressure is not positive; check Ptotal and the known partial pressures.")
                partial_pa[missing_index] = remainder
            elif total_pressure_pa is None:
                total_pressure_pa = known_sum
                if not (total_pressure_pa > 0):
                    _fail("NON_POSITIVE", "The total pressure must be greater than zero.")
            else:
                residual = (known_sum - total_pressure_pa) / total_pressure_pa
                if abs(residual) > tolerance:
                    _fail("INCONSISTENT",
                          f"The partial pressures sum to {format_general(known_sum / p_unit_factor, 9)} {p_unit_name}, not {format_general(total_pressure_pa / p_unit_factor, 9)} {p_unit_name}.")
                total_pressure_pa = known_sum
            fractions = [p / total_pressure_pa for p in partial_pa]  # type: ignore[operator]
            mode = "partialPressure"

        out_gases: List[Dict[str, Any]] = []
        for index, gas in enumerate(entries):
            p_pa = partial_pa[index]
            p_out = p_pa / p_unit_factor
            p_display = _display(p_out, p_unit_name, sig_figs)
            item: Dict[str, Any] = {
                "name": gas["name"],
                "moleFraction": fractions[index],
                "percent": fractions[index] * 100,
                "partialPressure": p_out,
                "unit": p_unit_name,
                "formatted": p_display["formatted"],
            }
            if total_moles is not None:
                item["n"] = gas["n"]
            out_gases.append(item)
        total_out = total_pressure_pa / p_unit_factor  # type: ignore[operator]
        total_display = _display(total_out, p_unit_name, sig_figs)
        steps: List[Dict[str, Any]] = [
            {"title": "Dalton's law", "detail": "P_total = sum(P_i) and P_i = x_i * P_total"},
        ]
        if mode == "ideal":
            steps.append({"title": "Partial pressures", "detail": "P_i = n_i * R * T / V"})
            steps.append({
                "title": "Values",
                "detail": "; ".join(
                    f"P({gas['name']}) = {format_general(partial_pa[index] / p_unit_factor, 9)} {p_unit_name}"
                    for index, gas in enumerate(entries)
                ),
            })
        elif mode == "moleFraction":
            steps.append({
                "title": "Mole fractions",
                "detail": "; ".join(f"x({gas['name']}) = {format_general(fractions[index], 9)}" for index, gas in enumerate(entries)),
            })
            steps.append({"title": "Partial pressures", "detail": "P_i = x_i * P_total"})
        else:
            steps.append({"title": "Mole fractions", "detail": "x_i = P_i / P_total"})
        steps.append({"title": "Result", "detail": f"P_total = {total_display['formatted']}"})

        return {
            "mode": mode,
            "totalPressure": {"value": total_out, "unit": p_unit_name, "formatted": total_display["formatted"]},
            "value": total_out,
            "unit": p_unit_name,
            "rounded": total_display["rounded"],
            "formatted": total_display["formatted"],
            "display": total_display["display"],
            "sigFigs": sig_figs,
            "totalMoles": total_moles,
            "gases": out_gases,
            "moleFractions": fractions,
            "steps": _make_steps(steps),
        }
    return _run("daltonsLaw", calculate)


# ---------------------------------------------------------------------------
# Density and molar mass
# ---------------------------------------------------------------------------

def gas_density(args: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    def calculate() -> Dict[str, Any]:
        input_args = args if isinstance(args, dict) else {}
        sig_figs = _parse_sig_figs(input_args)
        p_quantity = _require_positive(_read_quantity(input_args, "P", "Pa"), "P")
        m_quantity = _require_positive(_read_quantity(input_args, "molarMass", "g/mol"), "molarMass")
        p_si = _si_quantity(p_quantity, "pressure", "P")
        t_kelvin = _read_temperature(input_args)
        _, m_factor = _resolve_unit(m_quantity["unit"], "molarMass")
        m_gmol = m_quantity["value"] * m_factor
        if not (m_gmol > 0):
            _fail("NON_POSITIVE", "molarMass must be greater than zero.")
        units_map = input_args.get("units") if isinstance(input_args.get("units"), dict) else {}
        density_unit = input_args.get("densityUnit", units_map.get("density", "g/L"))
        out_name, out_factor = _resolve_unit(density_unit, "density")
        rho_kg_m3 = p_si * (m_gmol / 1000.0) / (GAS_CONSTANT * t_kelvin)
        if not math.isfinite(rho_kg_m3):
            _fail("NON_PHYSICAL_RESULT", "The density is not a finite number.")
        rho_gl = rho_kg_m3
        value = rho_gl / out_factor
        disp = _display(value, out_name, sig_figs)
        return {
            "value": value,
            "unit": out_name,
            "rounded": disp["rounded"],
            "formatted": disp["formatted"],
            "display": disp["display"],
            "sigFigs": sig_figs,
            "density": {"value": value, "unit": out_name, "formatted": disp["formatted"]},
            "molarMass": {"value": m_gmol, "unit": "g/mol"},
            "si": {"densityKgM3": rho_kg_m3, "P": p_si, "T": t_kelvin, "molarMassKgMol": m_gmol / 1000.0},
            "formula": "rho = P*M / (R*T)",
            "steps": _make_steps([
                {"title": "Ideal gas density", "detail": "rho = P*M / (R*T)"},
                {"title": "Substitute SI values",
                 "detail": f"rho = ({format_general(p_si, 9)} Pa) * ({format_general(m_gmol / 1000.0, 9)} kg/mol) / (({format_general(GAS_CONSTANT, 10)} J/(mol*K)) * ({format_general(t_kelvin, 9)} K))"},
                {"title": "Result",
                 "detail": f"rho = {format_general(rho_kg_m3, 9)} kg/m^3 = {disp['formatted']}"},
            ]),
        }
    return _run("gasDensity", calculate)


def molar_mass_from_density(args: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    def calculate() -> Dict[str, Any]:
        input_args = args if isinstance(args, dict) else {}
        sig_figs = _parse_sig_figs(input_args)
        p_quantity = _require_positive(_read_quantity(input_args, "P", "Pa"), "P")
        rho_quantity = _require_positive(_read_quantity(input_args, "density", "g/L"), "density")
        p_si = _si_quantity(p_quantity, "pressure", "P")
        t_kelvin = _read_temperature(input_args)
        _, rho_factor = _resolve_unit(rho_quantity["unit"], "density")
        rho_gl = rho_quantity["value"] * rho_factor
        # rho (g/L = kg/m^3) * R * T / P gives kg/mol; multiply by 1000 for g/mol.
        m_gmol = rho_gl * GAS_CONSTANT * t_kelvin / p_si * 1000.0
        if not math.isfinite(m_gmol):
            _fail("NON_PHYSICAL_RESULT", "The molar mass is not a finite number.")
        units_map = input_args.get("units") if isinstance(input_args.get("units"), dict) else {}
        output_unit = input_args.get("molarMassUnit", units_map.get("molarMass", "g/mol"))
        out_name, out_factor = _resolve_unit(output_unit, "molarMass")
        value = m_gmol / out_factor
        disp = _display(value, out_name, sig_figs)
        return {
            "value": value,
            "unit": out_name,
            "rounded": disp["rounded"],
            "formatted": disp["formatted"],
            "display": disp["display"],
            "sigFigs": sig_figs,
            "molarMass": {"value": m_gmol, "unit": "g/mol"},
            "si": {"molarMassKgMol": m_gmol / 1000.0, "P": p_si, "T": t_kelvin, "densityKgM3": rho_gl},
            "formula": "M = rho*R*T / P",
            "steps": _make_steps([
                {"title": "Molar mass from density", "detail": "M = rho*R*T / P"},
                {"title": "Substitute SI values",
                 "detail": f"M = ({format_general(rho_gl, 9)} kg/m^3) * ({format_general(GAS_CONSTANT, 10)} J/(mol*K)) * ({format_general(t_kelvin, 9)} K) / ({format_general(p_si, 9)} Pa)"},
                {"title": "Result", "detail": f"M = {format_general(m_gmol, 9)} g/mol = {disp['formatted']}"},
            ]),
        }
    return _run("molarMassFromDensity", calculate)


# ---------------------------------------------------------------------------
# Molar volume
# ---------------------------------------------------------------------------

def molar_volume(args: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    def calculate() -> Dict[str, Any]:
        input_args = args if isinstance(args, dict) else {}
        sig_figs = _parse_sig_figs(input_args)
        t_quantity = _read_quantity(input_args, "T", "K") or {"value": 273.15, "unit": "K"}
        p_quantity = _read_quantity(input_args, "P", "Pa") or {"value": 1.0, "unit": "atm"}
        t_kelvin = _si_quantity(_require_quantity(t_quantity, "T"), "temperature", "T")
        p_si = _si_quantity(_require_positive(p_quantity, "P"), "pressure", "P")
        units_map = input_args.get("units") if isinstance(input_args.get("units"), dict) else {}
        v_unit_input = input_args.get("VUnit", units_map.get("V", "L"))
        v_unit_name, v_unit_factor = _resolve_unit(v_unit_input, "volume")
        vm_m3 = GAS_CONSTANT * t_kelvin / p_si
        value = vm_m3 / v_unit_factor
        unit_label = f"{v_unit_name}/mol"
        disp = _display(value, unit_label, sig_figs)
        return {
            "value": value,
            "unit": unit_label,
            "rounded": disp["rounded"],
            "formatted": disp["formatted"],
            "display": disp["display"],
            "sigFigs": sig_figs,
            "molarVolume": {"value": value, "unit": unit_label, "formatted": disp["formatted"]},
            "si": {"molarVolumeM3": vm_m3, "T": t_kelvin, "P": p_si},
            "formula": "V_m = R*T / P",
            "steps": _make_steps([
                {"title": "Molar volume", "detail": "V_m = R*T / P"},
                {"title": "Substitute SI values",
                 "detail": f"V_m = ({format_general(GAS_CONSTANT, 10)} J/(mol*K)) * ({format_general(t_kelvin, 9)} K) / ({format_general(p_si, 9)} Pa)"},
                {"title": "Result", "detail": f"V_m = {format_general(vm_m3 * 1000.0, 9)} L/mol = {disp['formatted']}"},
            ]),
        }
    return _run("molarVolume", calculate)


def molar_volume_preset(name: str = "STP_ATM") -> Dict[str, Any]:
    def calculate() -> Dict[str, Any]:
        raw = re.sub(r"[\s-]+", "_", str(name).strip().upper())
        aliases = {
            "STP": "STP_ATM",
            "STP_ATM": "STP_ATM",
            "NIST": "STP_ATM",
            "TRADITIONAL_STP": "STP_ATM",
            "STP_IUPAC": "STP_IUPAC",
            "STP_BAR": "STP_IUPAC",
            "IUPAC": "STP_IUPAC",
            "IUPAC_STP": "STP_IUPAC",
            "SATP": "SATP",
            "IUPAC_SATP": "SATP",
        }
        key = aliases.get(raw)
        if key is None or key not in STANDARD_CONDITIONS:
            _fail("UNKNOWN_PRESET",
                  f"Unknown standard-condition preset: {name}. Use STP_ATM, STP_IUPAC or SATP.")
        preset = STANDARD_CONDITIONS[key]
        value = float(preset["molarVolumeL"])
        text = format_sig_figs(value, 4)
        return {
            "preset": key,
            "label": preset["label"],
            "T": {"value": preset["T"], "unit": preset["TUnit"]},
            "P": {"value": preset["P"], "unit": preset["PUnit"]},
            "value": value,
            "unit": "L/mol",
            "formatted": f"{text} L/mol",
            "display": text,
            "molarVolume": {"value": value, "unit": "L/mol", "formatted": f"{text} L/mol"},
            "definition": preset["label"],
            "steps": _make_steps([
                {"title": "Standard conditions", "detail": preset["label"]},
                {"title": "Molar volume", "detail": "V_m = R*T / P"},
                {"title": "Result", "detail": f"V_m = {format_general(value, 9)} L/mol"},
            ]),
        }
    return _run("molarVolumePreset", calculate)


# ---------------------------------------------------------------------------
# Van der Waals equation
# ---------------------------------------------------------------------------

_VDW_R = GAS_CONSTANT / 100.0  # L*bar/(mol*K)

_VDW_A_FACTORS = {
    "L^2*bar/mol^2": 1.0,
    "L2*bar/mol2": 1.0,
    "L^2*atm/mol^2": 1.01325,
    "L2*atm/mol2": 1.01325,
    "Pa*m^6/mol^2": 10.0,
    "Pa*m6/mol2": 10.0,
}

_VDW_B_FACTORS = {
    "L/mol": 1.0,
    "mL/mol": 0.001,
    "cm^3/mol": 0.001,
    "cm3/mol": 0.001,
    "m^3/mol": 1000.0,
    "m3/mol": 1000.0,
}


def _lookup_vdw_factor(table: Dict[str, float], unit: Any, field: str) -> float:
    raw = str(unit).strip() if unit is not None else ""
    if raw in table:
        return table[raw]
    normalized = _normalize_unit_text(raw)
    for key, factor in table.items():
        if _normalize_unit_text(key) == normalized:
            return factor
    _fail("UNKNOWN_UNIT", f"Unknown {field} unit: {unit}.")


def _cbrt(x: float) -> float:
    if x == 0:
        return 0.0
    return math.copysign(abs(x) ** (1.0 / 3.0), x)


def van_der_waals_constants(gas: Any) -> Dict[str, Any]:
    def calculate() -> Dict[str, Any]:
        if _is_missing(gas):
            _fail("MISSING_INPUT", "A gas name or formula is required.")
        key = _VDW_NAMES.get(_normalize_name(gas))
        if key is None:
            _fail("UNKNOWN_GAS",
                  f"No van der Waals constants are tabulated for {gas}. Known gases: {', '.join(VAN_DER_WAALS.keys())}.")
        entry = VAN_DER_WAALS[key]
        return {
            "gas": key,
            "name": entry["name"],
            "a": entry["a"],
            "b": entry["b"],
            "aUnit": VAN_DER_WAALS_UNITS["a"],
            "bUnit": VAN_DER_WAALS_UNITS["b"],
            "source": "CRC Handbook of Chemistry and Physics, 53rd ed. (1972-1973)",
            "formatted": f"a = {format_general(entry['a'], 9)} L^2*bar/mol^2, b = {format_general(entry['b'], 9)} L/mol",
            "steps": _make_steps([
                {"title": "Van der Waals constants", "detail": f"{entry['name']} ({key})"},
                {"title": "Values",
                 "detail": f"a = {format_general(entry['a'], 9)} L^2*bar/mol^2; b = {format_general(entry['b'], 9)} L/mol"},
            ]),
        }
    return _run("vanDerWaalsConstants", calculate)


def _real_roots_cubic(A: float, B: float, C: float, D: float) -> List[float]:
    """Real roots of A*x^3 + B*x^2 + C*x + D = 0, sorted ascending."""
    scale_a = max(abs(B), abs(C), abs(D), 1.0)
    if abs(A) <= 1e-300 * scale_a:
        if abs(B) <= 1e-300:
            if abs(C) <= 1e-300:
                return []
            return [-D / C]
        disc = C * C - 4.0 * B * D
        if disc > 0:
            sq = math.sqrt(disc)
            return sorted([(-C - sq) / (2.0 * B), (-C + sq) / (2.0 * B)])
        if disc == 0:
            return [-C / (2.0 * B)]
        return []
    b = B / A
    c = C / A
    d = D / A
    p = c - b * b / 3.0
    q = 2.0 * b * b * b / 27.0 - b * c / 3.0 + d
    disc = q * q / 4.0 + p * p * p / 27.0
    tol = 1e-12 * (abs(q * q / 4.0) + abs(p * p * p / 27.0) + 1e-300)
    if disc > tol:
        sd = math.sqrt(disc)
        u = _cbrt(-q / 2.0 + sd)
        v = _cbrt(-q / 2.0 - sd)
        roots = [u + v - b / 3.0]
    elif disc < -tol:
        m = 2.0 * math.sqrt(-p / 3.0)
        denom = math.sqrt(-(p * p * p) / 27.0)
        arg = 0.0 if denom == 0 else (-q / 2.0) / denom
        arg = max(-1.0, min(1.0, arg))
        phi = math.acos(arg)
        roots = [m * math.cos((phi + 2.0 * math.pi * k) / 3.0) - b / 3.0 for k in range(3)]
    elif abs(p) < 1e-300 and abs(q) < 1e-300:
        roots = [-b / 3.0]
    else:
        u = _cbrt(-q / 2.0)
        roots = [2.0 * u - b / 3.0, -u - b / 3.0]
    refined: List[float] = []
    for x in roots:
        for _ in range(6):
            fx = ((A * x + B) * x + C) * x + D
            dfx = (3.0 * A * x + 2.0 * B) * x + C
            if abs(dfx) < 1e-300:
                break
            step = fx / dfx
            if not math.isfinite(step):
                break
            x -= step
            if abs(step) <= 1e-14 * max(1.0, abs(x)):
                break
        refined.append(x)
    refined.sort()
    unique: List[float] = []
    for root in refined:
        if not unique:
            unique.append(root)
        else:
            last = unique[-1]
            if abs(root - last) > 1e-9 * max(1.0, abs(last)):
                unique.append(root)
    return unique


def van_der_waals(args: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    def calculate() -> Dict[str, Any]:
        input_args = args if isinstance(args, dict) else {}
        sig_figs = _parse_sig_figs(input_args)
        tolerance = _tolerance_of(input_args)

        has_a = not _is_missing(input_args.get("a"))
        has_b = not _is_missing(input_args.get("b"))
        gas_key: Optional[str] = None
        if has_a != has_b:
            _fail("INCOMPLETE_CONSTANTS", "Provide both a and b, or a gas name.")
        if has_a and has_b:
            a_factor = _lookup_vdw_factor(_VDW_A_FACTORS, input_args.get("aUnit", VAN_DER_WAALS_UNITS["a"]), "a")
            b_factor = _lookup_vdw_factor(_VDW_B_FACTORS, input_args.get("bUnit", VAN_DER_WAALS_UNITS["b"]), "b")
            a = _to_number(input_args.get("a"), "a") * a_factor
            b = _to_number(input_args.get("b"), "b") * b_factor
            if a < 0:
                _fail("NON_POSITIVE", "a must not be negative.")
            if not (b > 0):
                _fail("NON_POSITIVE", "b must be greater than zero.")
        else:
            if _is_missing(input_args.get("gas")):
                _fail("MISSING_GAS_CONSTANTS", "Provide a gas name or both van der Waals constants a and b.")
            gas_key = _VDW_NAMES.get(_normalize_name(input_args.get("gas")))
            if gas_key is None:
                _fail("UNKNOWN_GAS",
                      f"No van der Waals constants are tabulated for {input_args.get('gas')}. Known gases: {', '.join(VAN_DER_WAALS.keys())}.")
            a = float(VAN_DER_WAALS[gas_key]["a"])
            b = float(VAN_DER_WAALS[gas_key]["b"])

        keys = ["P", "V", "n", "T"]
        defaults = {"P": "Pa", "V": "m^3", "n": "mol", "T": "K"}
        quantities: Dict[str, Dict[str, Any]] = {}
        missing: List[str] = []
        for key in keys:
            quantity = _read_quantity(input_args, key, defaults[key])
            if quantity is None:
                missing.append(key)
            else:
                quantities[key] = quantity
        unknown = input_args.get("solveFor")
        unknown = None if unknown is None else str(unknown)
        if unknown is not None:
            if unknown not in keys:
                _fail("INVALID_SOLVE_FOR", f"solveFor must be one of P, V, n, T (got {unknown}).")
            if len(missing) > 1 or (len(missing) == 1 and missing[0] != unknown):
                _fail("MISSING_INPUTS", f"Provide the three known quantities when solving for {unknown}.")
            quantities.pop(unknown, None)
        elif len(missing) == 1:
            unknown = missing[0]
        elif len(missing) > 1:
            _fail("MISSING_INPUTS",
                  f"Missing quantities: {', '.join(missing)}. Provide all but one of P, V, n, T.")

        # Internal units: bar, L, mol, K.
        internal: Dict[str, float] = {}
        for key, quantity in quantities.items():
            value = quantity["value"]
            if key == "P":
                _, factor = _resolve_unit(quantity["unit"], "pressure")
                internal["P"] = value * factor / 1e5
            elif key == "V":
                _, factor = _resolve_unit(quantity["unit"], "volume")
                internal["V"] = value * factor * 1000.0
            elif key == "n":
                _, factor = _resolve_unit(quantity["unit"], "amount")
                internal["n"] = value * factor
            else:
                internal["T"] = to_kelvin(value, quantity["unit"])
            if key == "T":
                if not (internal["T"] > 0):
                    _fail("TEMPERATURE_RANGE", "T must be above absolute zero (0 K).")
            elif not (internal[key] > 0):
                _fail("NON_POSITIVE", f"{key} must be greater than zero.")

        if unknown is None:
            lhs = (internal["P"] + a * internal["n"] * internal["n"] / (internal["V"] * internal["V"])) * (internal["V"] - internal["n"] * b)
            rhs = internal["n"] * _VDW_R * internal["T"]
            residual = (lhs - rhs) / rhs
            consistent = abs(residual) <= tolerance
            details: Dict[str, Any] = {
                "mode": "check", "consistent": consistent, "residual": residual,
                "internal": internal, "tolerance": tolerance,
            }
            if not consistent:
                _fail("INCONSISTENT",
                      f"The supplied values do not satisfy the van der Waals equation (relative residual {format_general(residual, 6)}).",
                      details)
            return {
                **details,
                "quantity": None,
                "value": residual,
                "unit": "1",
                "formatted": f"consistent (relative residual {format_general(residual, 3)})",
                "display": format_general(residual, 3),
                "sigFigs": sig_figs,
                "formula": "(P + a*n^2/V^2)*(V - n*b) = n*R*T",
                "rearranged": "(P + a*n^2/V^2)*(V - n*b) = n*R*T",
                "constants": {"gas": gas_key, "a": a, "b": b,
                              "aUnit": VAN_DER_WAALS_UNITS["a"], "bUnit": VAN_DER_WAALS_UNITS["b"]},
                "inputs": dict(quantities),
                "steps": _make_steps([
                    {"title": "Van der Waals equation", "detail": "(P + a*n^2/V^2)*(V - n*b) = n*R*T"},
                    {"title": "Result", "detail": f"Relative residual = {format_general(residual, 6)}"},
                ]),
            }

        R = _VDW_R
        roots: Optional[List[float]] = None
        if unknown == "P":
            if not (internal["V"] > internal["n"] * b):
                _fail("NON_PHYSICAL_STATE", "V must be greater than n*b.")
            internal["P"] = internal["n"] * R * internal["T"] / (internal["V"] - internal["n"] * b) - a * internal["n"] * internal["n"] / (internal["V"] * internal["V"])
        elif unknown == "T":
            if not (internal["V"] > internal["n"] * b):
                _fail("NON_PHYSICAL_STATE", "V must be greater than n*b.")
            internal["T"] = (internal["P"] + a * internal["n"] * internal["n"] / (internal["V"] * internal["V"])) * (internal["V"] - internal["n"] * b) / (internal["n"] * R)
        elif unknown == "V":
            a3 = internal["P"]
            a2 = -(internal["P"] * internal["n"] * b + internal["n"] * R * internal["T"])
            a1 = a * internal["n"] * internal["n"]
            a0 = -a * internal["n"] * internal["n"] * internal["n"] * b
            all_roots = _real_roots_cubic(a3, a2, a1, a0)
            roots = [root for root in all_roots if root > internal["n"] * b + 1e-12 * max(1.0, internal["n"] * b)]
            if not roots:
                _fail("NO_PHYSICAL_ROOT", "No gas-phase volume root exists for these conditions.")
            internal["V"] = max(roots)
        else:
            a3 = a * b
            a2 = -a * internal["V"]
            a1 = internal["P"] * b * internal["V"] * internal["V"] + R * internal["T"] * internal["V"] * internal["V"]
            a0 = -internal["P"] * internal["V"] * internal["V"] * internal["V"]
            all_roots = _real_roots_cubic(a3, a2, a1, a0)
            limit = internal["V"] / b
            roots = [root for root in all_roots if 0 < root < limit]
            if not roots:
                _fail("NO_PHYSICAL_ROOT", "No gas-phase amount root exists for these conditions.")
            internal["n"] = min(roots)
        if not math.isfinite(internal[unknown]) or not (internal[unknown] > 0):
            _fail("NON_PHYSICAL_RESULT", f"The solved {unknown} is not a positive finite number.")

        output_unit = _unit_for(input_args, unknown, defaults[unknown])
        if unknown == "P":
            unit_label, factor = _resolve_unit(output_unit, "pressure")
            value = internal["P"] * 1e5 / factor
        elif unknown == "V":
            unit_label, factor = _resolve_unit(output_unit, "volume")
            value = internal["V"] / 1000.0 / factor
        elif unknown == "n":
            unit_label, factor = _resolve_unit(output_unit, "amount")
            value = internal["n"] / factor
        else:
            unit_label = _normalize_temperature_unit(output_unit)
            value = from_kelvin(internal["T"], unit_label)
        disp = _display(value, unit_label, sig_figs)
        rearranged = {
            "P": "P = n*R*T / (V - n*b) - a*n^2 / V^2",
            "T": "T = (P + a*n^2 / V^2) * (V - n*b) / (n*R)",
            "V": "Solve the cubic in V: P*V^3 - (P*n*b + n*R*T)*V^2 + a*n*V - a*n^2*b = 0 (largest root above n*b)",
            "n": "Solve the cubic in n: a*b*n^3 - a*V*n^2 + (P*b*V^2 + R*T*V^2)*n - P*V^3 = 0 (smallest positive root)",
        }
        steps: List[Dict[str, Any]] = [
            {"title": "Van der Waals equation", "detail": "(P + a*n^2/V^2)*(V - n*b) = n*R*T"},
            {"title": f"Solve for {unknown}", "detail": rearranged[unknown]},
            {"title": "Constants",
             "detail": f"a = {format_general(a, 9)} L^2*bar/mol^2; b = {format_general(b, 9)} L/mol"},
            {"title": "Substitute (bar, L, mol, K)",
             "detail": f"P = {format_general(internal['P'], 9)} bar; V = {format_general(internal['V'], 9)} L; n = {format_general(internal['n'], 9)} mol; T = {format_general(internal['T'], 9)} K"},
            {"title": "Result", "detail": f"{unknown} = {disp['formatted']}"},
        ]
        if roots is not None:
            steps.append({"title": "Physical roots",
                          "detail": ", ".join(format_general(root, 9) for root in roots)})
        return {
            "mode": "solve",
            "quantity": unknown,
            "value": value,
            "unit": unit_label,
            "rounded": disp["rounded"],
            "formatted": disp["formatted"],
            "display": disp["display"],
            "sigFigs": sig_figs,
            "formula": "(P + a*n^2/V^2)*(V - n*b) = n*R*T",
            "rearranged": rearranged[unknown],
            "constants": {"gas": gas_key, "a": a, "b": b,
                          "aUnit": VAN_DER_WAALS_UNITS["a"], "bUnit": VAN_DER_WAALS_UNITS["b"]},
            "internal": internal,
            "si": {"P": internal["P"] * 1e5, "V": internal["V"] / 1000.0,
                   "n": internal["n"], "T": internal["T"]},
            "inputs": dict(quantities),
            "steps": _make_steps(steps),
        }
    return _run("vanDerWaals", calculate)


# ---------------------------------------------------------------------------
# Compressibility factor and van der Waals critical constants
# ---------------------------------------------------------------------------

def compressibility_factor(args: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Compressibility factor Z = P*V / (n*R*T); Z = 1 for an ideal gas."""
    def calculate() -> Dict[str, Any]:
        input_args = args if isinstance(args, dict) else {}
        sig_figs = _parse_sig_figs(input_args)
        p_quantity = _require_positive(_read_quantity(input_args, "P", "Pa"), "P")
        v_quantity = _require_positive(_read_quantity(input_args, "V", "m^3"), "V")
        n_quantity = _require_positive(_read_quantity(input_args, "n", "mol"), "n")
        p_si = _si_quantity(p_quantity, "pressure", "P")
        v_si = _si_quantity(v_quantity, "volume", "V")
        _, n_factor = _resolve_unit(n_quantity["unit"], "amount")
        n_mol = n_quantity["value"] * n_factor
        t_kelvin = _read_temperature(input_args)
        z_value = p_si * v_si / (n_mol * GAS_CONSTANT * t_kelvin)
        if not math.isfinite(z_value):
            _fail("NON_PHYSICAL_RESULT", "The compressibility factor is not a finite number.")
        disp = _display(z_value, "", sig_figs)
        suffix = " (ideal gas)" if abs(z_value - 1.0) < 1e-9 else ""
        return {
            "value": z_value,
            "unit": "1",
            "rounded": disp["rounded"],
            "formatted": disp["formatted"],
            "display": disp["display"],
            "sigFigs": sig_figs,
            "formula": "Z = P*V / (n*R*T)",
            "si": {"P": p_si, "V": v_si, "n": n_mol, "T": t_kelvin},
            "steps": _make_steps([
                {"title": "Compressibility factor", "detail": "Z = P*V / (n*R*T)"},
                {"title": "Substitute SI values",
                 "detail": f"Z = ({format_general(p_si, 9)} Pa) * ({format_general(v_si, 9)} m^3) / (({format_general(n_mol, 9)} mol) * ({format_general(GAS_CONSTANT, 10)} J/(mol*K)) * ({format_general(t_kelvin, 9)} K))"},
                {"title": "Result", "detail": f"Z = {disp['formatted']}{suffix}"},
            ]),
        }
    return _run("compressibilityFactor", calculate)


def van_der_waals_critical(args: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Critical constants predicted by the van der Waals equation."""
    def calculate() -> Dict[str, Any]:
        input_args = args if isinstance(args, dict) else {}
        sig_figs = _parse_sig_figs(input_args)
        has_a = not _is_missing(input_args.get("a"))
        has_b = not _is_missing(input_args.get("b"))
        gas_key: Optional[str] = None
        if has_a != has_b:
            _fail("INCOMPLETE_CONSTANTS", "Provide both a and b, or a gas name.")
        if has_a and has_b:
            a_factor = _lookup_vdw_factor(_VDW_A_FACTORS, input_args.get("aUnit", VAN_DER_WAALS_UNITS["a"]), "a")
            b_factor = _lookup_vdw_factor(_VDW_B_FACTORS, input_args.get("bUnit", VAN_DER_WAALS_UNITS["b"]), "b")
            a = _to_number(input_args.get("a"), "a") * a_factor
            b = _to_number(input_args.get("b"), "b") * b_factor
            if not (a > 0):
                _fail("NON_POSITIVE", "a must be greater than zero.")
            if not (b > 0):
                _fail("NON_POSITIVE", "b must be greater than zero.")
        else:
            if _is_missing(input_args.get("gas")):
                _fail("MISSING_GAS_CONSTANTS", "Provide a gas name or both van der Waals constants a and b.")
            gas_key = _VDW_NAMES.get(_normalize_name(input_args.get("gas")))
            if gas_key is None:
                _fail("UNKNOWN_GAS",
                      f"No van der Waals constants are tabulated for {input_args.get('gas')}. Known gases: {', '.join(VAN_DER_WAALS.keys())}.")
            a = float(VAN_DER_WAALS[gas_key]["a"])
            b = float(VAN_DER_WAALS[gas_key]["b"])
        tc = 8.0 * a / (27.0 * _VDW_R * b)
        pc = a / (27.0 * b * b)
        vc = 3.0 * b
        tc_disp = _display(tc, "K", sig_figs)
        pc_disp = _display(pc, "bar", sig_figs)
        vc_disp = _display(vc, "L/mol", sig_figs)
        return {
            "constants": {"gas": gas_key, "a": a, "b": b,
                          "aUnit": VAN_DER_WAALS_UNITS["a"], "bUnit": VAN_DER_WAALS_UNITS["b"]},
            "Tc": {"value": tc, "unit": "K", "formatted": tc_disp["formatted"]},
            "Pc": {"value": pc, "unit": "bar", "formatted": pc_disp["formatted"]},
            "Vc": {"value": vc, "unit": "L/mol", "formatted": vc_disp["formatted"]},
            "value": tc,
            "unit": "K",
            "rounded": tc_disp["rounded"],
            "formatted": tc_disp["formatted"],
            "display": tc_disp["display"],
            "sigFigs": sig_figs,
            "formula": "Tc = 8*a/(27*R*b); Pc = a/(27*b^2); Vc = 3*b",
            "steps": _make_steps([
                {"title": "Van der Waals critical constants", "detail": "Tc = 8*a/(27*R*b); Pc = a/(27*b^2); Vc = 3*b"},
                {"title": "Constants", "detail": f"a = {format_general(a, 9)} L^2*bar/mol^2; b = {format_general(b, 9)} L/mol"},
                {"title": "Result", "detail": f"Tc = {tc_disp['formatted']}; Pc = {pc_disp['formatted']}; Vc = {vc_disp['formatted']}"},
            ]),
        }
    return _run("vanDerWaalsCritical", calculate)


# ---------------------------------------------------------------------------
# Graham's law of effusion
# ---------------------------------------------------------------------------

def grahams_law(args: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    def calculate() -> Dict[str, Any]:
        input_args = args if isinstance(args, dict) else {}
        sig_figs = _parse_sig_figs(input_args)
        tolerance = _tolerance_of(input_args)
        raw_mode = str(input_args.get("mode", "rate")).strip().lower()
        if raw_mode in ("rate", "rates", "effusion", "diffusion", "effusionrate"):
            mode = "rate"
        elif raw_mode in ("time", "times", "effusiontime"):
            mode = "time"
        else:
            _fail("INVALID_MODE", f'mode must be "rate" or "time" (got {input_args.get("mode")}).')

        keys = ["M1", "M2", "r1", "r2"] if mode == "rate" else ["M1", "M2", "t1", "t2"]
        units_map = input_args.get("units") if isinstance(input_args.get("units"), dict) else {}
        molar_mass_unit_input = input_args.get("molarMassUnit", units_map.get("molarMass", "g/mol"))
        molar_mass_unit, molar_mass_factor = _resolve_unit(molar_mass_unit_input, "molarMass")
        values: Dict[str, float] = {}
        units: Dict[str, str] = {}
        mass_factors: Dict[str, float] = {}
        for key in keys:
            raw = input_args.get(key)
            if _is_missing(raw):
                continue
            if isinstance(raw, dict):
                if _is_missing(raw.get("value")):
                    _fail("MISSING_INPUT", f"Quantity {key} needs a value.")
                values[key] = _to_number(raw.get("value"), key)
                default_unit = molar_mass_unit if key.startswith("M") else ""
                units[key] = str(raw.get("unit", default_unit))
            else:
                values[key] = _to_number(raw, key)
                units[key] = molar_mass_unit if key.startswith("M") else str(input_args.get(f"{key}Unit", ""))
            if not (values[key] > 0):
                _fail("NON_POSITIVE", f"{key} must be greater than zero.")
            if key.startswith("M"):
                unit_name, factor = _resolve_unit(units[key], "molarMass")
                units[key] = unit_name
                mass_factors[key] = factor
            else:
                mass_factors[key] = 1.0
        missing = [key for key in keys if key not in values]
        unknown = input_args.get("solveFor")
        unknown = None if unknown is None else str(unknown)
        if unknown is not None:
            if unknown not in keys:
                _fail("INVALID_SOLVE_FOR", f"solveFor must be one of {', '.join(keys)} (got {unknown}).")
            if len(missing) > 1 or (len(missing) == 1 and missing[0] != unknown):
                _fail("MISSING_INPUTS", f"Provide the three known quantities when solving for {unknown}.")
            values.pop(unknown, None)
        elif len(missing) == 1:
            unknown = missing[0]
        elif len(missing) > 1:
            _fail("MISSING_INPUTS",
                  f"Missing quantities: {', '.join(missing)}. Provide all but one of {', '.join(keys)}.")

        m1 = None if "M1" not in values else values["M1"] * mass_factors["M1"]
        m2 = None if "M2" not in values else values["M2"] * mass_factors["M2"]
        equation = "r1 / r2 = sqrt(M2 / M1)" if mode == "rate" else "t1 / t2 = sqrt(M1 / M2)"
        if mode == "rate":
            rearranged_map = {
                "M1": "M1 = M2 * (r2 / r1)^2",
                "M2": "M2 = M1 * (r1 / r2)^2",
                "r1": "r1 = r2 * sqrt(M2 / M1)",
                "r2": "r2 = r1 * sqrt(M1 / M2)",
            }
        else:
            rearranged_map = {
                "M1": "M1 = M2 * (t1 / t2)^2",
                "M2": "M2 = M1 * (t2 / t1)^2",
                "t1": "t1 = t2 * sqrt(M1 / M2)",
                "t2": "t2 = t1 * sqrt(M2 / M1)",
            }

        if unknown is None:
            if mode == "rate":
                lhs = values["r1"] / values["r2"]
                rhs = math.sqrt(m2 / m1)  # type: ignore[operator]
            else:
                lhs = values["t1"] / values["t2"]
                rhs = math.sqrt(m1 / m2)  # type: ignore[operator]
            residual = (lhs - rhs) / rhs
            consistent = abs(residual) <= tolerance
            details: Dict[str, Any] = {"mode": "check", "consistent": consistent,
                                       "residual": residual, "tolerance": tolerance}
            if not consistent:
                _fail("INCONSISTENT",
                      f"The supplied values do not satisfy {equation} (relative residual {format_general(residual, 6)}).",
                      details)
            return {
                **details,
                "transport": mode,
                "quantity": None,
                "value": residual,
                "unit": "1",
                "formatted": f"consistent (relative residual {format_general(residual, 3)})",
                "display": format_general(residual, 3),
                "sigFigs": sig_figs,
                "formula": equation,
                "rearranged": equation,
                "inputs": dict(values),
                "steps": _make_steps([
                    {"title": "Graham's law", "detail": equation},
                    {"title": "Compare", "detail": f"Relative residual = {format_general(residual, 6)}"},
                    {"title": "Result", "detail": "The supplied values satisfy Graham's law."},
                ]),
            }

        if unknown == "M1":
            result = m2 * (values["r2"] / values["r1"]) ** 2 if mode == "rate" else m2 * (values["t1"] / values["t2"]) ** 2  # type: ignore[operator]
            unit_label = molar_mass_unit
        elif unknown == "M2":
            result = m1 * (values["r1"] / values["r2"]) ** 2 if mode == "rate" else m1 * (values["t2"] / values["t1"]) ** 2  # type: ignore[operator]
            unit_label = molar_mass_unit
        elif unknown == "r1":
            result = values["r2"] * math.sqrt(m2 / m1)  # type: ignore[operator]
            unit_label = units.get("r1", "")
        elif unknown == "r2":
            result = values["r1"] * math.sqrt(m1 / m2)  # type: ignore[operator]
            unit_label = units.get("r2", "")
        elif unknown == "t1":
            result = values["t2"] * math.sqrt(m1 / m2)  # type: ignore[operator]
            unit_label = units.get("t1", "")
        else:
            result = values["t1"] * math.sqrt(m2 / m1)  # type: ignore[operator]
            unit_label = units.get("t2", "")
        if not math.isfinite(result) or not (result > 0):
            _fail("NON_PHYSICAL_RESULT", f"The solved {unknown} is not a positive finite number.")
        output_value = result / molar_mass_factor if unknown in ("M1", "M2") else result
        disp = _display(output_value, unit_label, sig_figs)
        return {
            "mode": "solve",
            "transport": mode,
            "quantity": unknown,
            "value": output_value,
            "unit": unit_label,
            "rounded": disp["rounded"],
            "formatted": disp["formatted"],
            "display": disp["display"],
            "sigFigs": sig_figs,
            "formula": equation,
            "rearranged": rearranged_map[unknown],
            "inputs": dict(values),
            "steps": _make_steps([
                {"title": "Graham's law", "detail": equation},
                {"title": f"Solve for {unknown}", "detail": rearranged_map[unknown]},
                {"title": "Result", "detail": f"{unknown} = {disp['formatted']}"},
            ]),
        }
    return _run("grahamsLaw", calculate)


# ---------------------------------------------------------------------------
# Kinetic theory of gases
# ---------------------------------------------------------------------------

def _kinetic_speed(args: Optional[Dict[str, Any]], mode: str) -> Dict[str, Any]:
    def calculate() -> Dict[str, Any]:
        input_args = args if isinstance(args, dict) else {}
        sig_figs = _parse_sig_figs(input_args)
        t_kelvin = _read_temperature(input_args)
        m_quantity = _require_positive(_read_quantity(input_args, "molarMass", "g/mol"), "molarMass")
        _, m_factor = _resolve_unit(m_quantity["unit"], "molarMass")
        m_gmol = m_quantity["value"] * m_factor
        m_kgmol = m_gmol / 1000.0
        if not (m_kgmol > 0):
            _fail("NON_POSITIVE", "molarMass must be greater than zero.")
        if mode == "rmsSpeed":
            speed = math.sqrt(3.0 * GAS_CONSTANT * t_kelvin / m_kgmol)
            formula = "v_rms = sqrt(3*R*T / M)"
        elif mode == "meanSpeed":
            speed = math.sqrt(8.0 * GAS_CONSTANT * t_kelvin / (math.pi * m_kgmol))
            formula = "v_mean = sqrt(8*R*T / (pi*M))"
        else:
            speed = math.sqrt(2.0 * GAS_CONSTANT * t_kelvin / m_kgmol)
            formula = "v_mp = sqrt(2*R*T / M)"
        units_map = input_args.get("units") if isinstance(input_args.get("units"), dict) else {}
        output_unit = input_args.get("speedUnit", units_map.get("speed", "m/s"))
        unit_name, unit_factor = _resolve_unit(output_unit, "speed")
        value = speed / unit_factor
        disp = _display(value, unit_name, sig_figs)
        return {
            "mode": mode,
            "value": value,
            "unit": unit_name,
            "rounded": disp["rounded"],
            "formatted": disp["formatted"],
            "display": disp["display"],
            "sigFigs": sig_figs,
            "si": {"speed": speed, "T": t_kelvin, "molarMassKgMol": m_kgmol},
            "formula": formula,
            "steps": _make_steps([
                {"title": "Kinetic theory", "detail": formula},
                {"title": "Substitute SI values",
                 "detail": f"v = {format_general(speed, 9)} m/s (T = {format_general(t_kelvin, 9)} K, M = {format_general(m_kgmol, 9)} kg/mol)"},
                {"title": "Result", "detail": f"v = {disp['formatted']}"},
            ]),
        }
    return _run(mode, calculate)


def rms_speed(args: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    return _kinetic_speed(args, "rmsSpeed")


def mean_speed(args: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    return _kinetic_speed(args, "meanSpeed")


def most_probable_speed(args: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    return _kinetic_speed(args, "mostProbableSpeed")


def average_kinetic_energy(args: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    def calculate() -> Dict[str, Any]:
        input_args = args if isinstance(args, dict) else {}
        sig_figs = _parse_sig_figs(input_args)
        t_kelvin = _read_temperature(input_args)
        per_mole_j = 1.5 * GAS_CONSTANT * t_kelvin
        per_molecule_j = 1.5 * BOLTZMANN_CONSTANT * t_kelvin
        energy_unit_raw = input_args.get("energyUnit", "J/mol")
        energy_factors = {"J/mol": 1.0, "kJ/mol": 1000.0, "cal/mol": 4.184}
        energy_unit = next((key for key in energy_factors if key == energy_unit_raw), None)
        if energy_unit is None:
            normalized = _normalize_unit_text(energy_unit_raw)
            energy_unit = next((key for key in energy_factors if _normalize_unit_text(key) == normalized), None)
        if energy_unit is None:
            _fail("UNKNOWN_UNIT", f"Unknown energy unit: {energy_unit_raw}. Use J/mol, kJ/mol or cal/mol.")
        per_mole_value = per_mole_j / energy_factors[energy_unit]
        per_mole_disp = _display(per_mole_value, energy_unit, sig_figs)
        per_molecule_disp = _display(per_molecule_j, "J", sig_figs)
        return {
            "value": per_mole_value,
            "unit": energy_unit,
            "rounded": per_mole_disp["rounded"],
            "formatted": per_mole_disp["formatted"],
            "display": per_mole_disp["display"],
            "sigFigs": sig_figs,
            "perMole": {"value": per_mole_value, "unit": energy_unit, "formatted": per_mole_disp["formatted"]},
            "perMolecule": {"value": per_molecule_j, "unit": "J", "formatted": per_molecule_disp["formatted"]},
            "si": {"perMoleJ": per_mole_j, "perMoleculeJ": per_molecule_j, "T": t_kelvin},
            "formula": "E = (3/2)*R*T per mole; E = (3/2)*k_B*T per molecule",
            "steps": _make_steps([
                {"title": "Average kinetic energy", "detail": "E = (3/2)*R*T per mole; E = (3/2)*k_B*T per molecule"},
                {"title": "Per mole",
                 "detail": f"E = 1.5 * ({format_general(GAS_CONSTANT, 10)} J/(mol*K)) * ({format_general(t_kelvin, 9)} K) = {per_mole_disp['formatted']}"},
                {"title": "Per molecule",
                 "detail": f"E = 1.5 * ({format_general(BOLTZMANN_CONSTANT, 7)} J/K) * ({format_general(t_kelvin, 9)} K) = {per_molecule_disp['formatted']}"},
            ]),
        }
    return _run("averageKineticEnergy", calculate)


def kinetic_theory(args: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    def calculate() -> Dict[str, Any]:
        input_args = args if isinstance(args, dict) else {}
        sig_figs = _parse_sig_figs(input_args)
        t_kelvin = _read_temperature(input_args)
        m_quantity = _require_positive(_read_quantity(input_args, "molarMass", "g/mol"), "molarMass")
        _, m_factor = _resolve_unit(m_quantity["unit"], "molarMass")
        m_gmol = m_quantity["value"] * m_factor
        m_kgmol = m_gmol / 1000.0
        units_map = input_args.get("units") if isinstance(input_args.get("units"), dict) else {}
        speed_unit_raw = input_args.get("speedUnit", units_map.get("speed", "m/s"))
        speed_unit_name, speed_unit_factor = _resolve_unit(speed_unit_raw, "speed")
        rms = math.sqrt(3.0 * GAS_CONSTANT * t_kelvin / m_kgmol)
        mean = math.sqrt(8.0 * GAS_CONSTANT * t_kelvin / (math.pi * m_kgmol))
        mp = math.sqrt(2.0 * GAS_CONSTANT * t_kelvin / m_kgmol)

        def make(value: float) -> Dict[str, Any]:
            converted = value / speed_unit_factor
            disp = _display(converted, speed_unit_name, sig_figs)
            return {"value": converted, "unit": speed_unit_name,
                    "formatted": disp["formatted"], "display": disp["display"]}

        per_mole_j = 1.5 * GAS_CONSTANT * t_kelvin
        per_molecule_j = 1.5 * BOLTZMANN_CONSTANT * t_kelvin
        ke_mole = _display(per_mole_j, "J/mol", sig_figs)
        ke_molecule = _display(per_molecule_j, "J", sig_figs)
        rms_info = make(rms)
        return {
            "T": {"value": t_kelvin, "unit": "K"},
            "molarMass": {"value": m_gmol, "unit": "g/mol"},
            "speedUnit": speed_unit_name,
            "sigFigs": sig_figs,
            "values": {
                "rmsSpeed": rms_info,
                "meanSpeed": make(mean),
                "mostProbableSpeed": make(mp),
                "averageKineticEnergyPerMole": {"value": per_mole_j, "unit": "J/mol", "formatted": ke_mole["formatted"]},
                "averageKineticEnergyPerMolecule": {"value": per_molecule_j, "unit": "J", "formatted": ke_molecule["formatted"]},
            },
            "value": rms / speed_unit_factor,
            "unit": speed_unit_name,
            "formatted": rms_info["formatted"],
            "steps": _make_steps([
                {"title": "Kinetic theory of gases",
                 "detail": "v_rms = sqrt(3*R*T/M); v_mean = sqrt(8*R*T/(pi*M)); v_mp = sqrt(2*R*T/M)"},
                {"title": "Substitute SI values",
                 "detail": f"T = {format_general(t_kelvin, 9)} K, M = {format_general(m_kgmol, 9)} kg/mol"},
                {"title": "Result",
                 "detail": f"v_rms = {rms_info['formatted']}; v_mean = {make(mean)['formatted']}; v_mp = {make(mp)['formatted']}"},
            ]),
        }
    return _run("kineticTheory", calculate)


# ---------------------------------------------------------------------------
# Convenience wrappers
# ---------------------------------------------------------------------------

def gas_volume(args: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Volume occupied by ``n`` moles at temperature T and pressure P."""
    input_args = dict(args) if isinstance(args, dict) else {}
    input_args["solveFor"] = "V"
    return ideal_gas_law(input_args)


def gas_moles(args: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Amount of gas in a volume V at temperature T and pressure P."""
    input_args = dict(args) if isinstance(args, dict) else {}
    input_args["solveFor"] = "n"
    return ideal_gas_law(input_args)


__all__ = [
    "GAS_CONSTANT", "BOLTZMANN_CONSTANT", "GAS_CONSTANTS", "STANDARD_CONDITIONS",
    "UNIT_FACTORS", "VAN_DER_WAALS", "VAN_DER_WAALS_UNITS", "GasLawError",
    "format_sig_figs", "round_sig_figs", "format_general",
    "to_kelvin", "from_kelvin",
    "convert_temperature", "convert_pressure", "convert_volume", "convert_mass",
    "convert_amount", "convert_molar_mass", "convert_density", "convert_speed",
    "convert_unit", "gas_constant",
    "ideal_gas_law", "combined_gas_law", "boyles_law", "charles_law",
    "gay_lussac_law", "avogadro_law", "daltons_law", "gas_density",
    "molar_mass_from_density", "molar_volume", "molar_volume_preset",
    "van_der_waals_constants", "van_der_waals", "van_der_waals_critical",
    "compressibility_factor", "grahams_law",
    "rms_speed", "mean_speed", "most_probable_speed",
    "average_kinetic_energy", "kinetic_theory", "gas_volume", "gas_moles",
]
