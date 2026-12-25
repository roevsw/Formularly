"""Acid-base equilibrium engine with results matching the JavaScript module.

Pure standard library implementation. It reads the shared reference data from
data/acids_bases.json and returns JSON-ready dictionaries whose keys match the
ES module (pH, pHFormatted, pOH, steps, warnings, ...).

Functions accept either a single options dictionary or keyword arguments.
Input keys may be written in snake_case or camelCase, for example:

    acid_ph(acid="acetic-acid", concentration=0.10)
    weak_acid_ph({"acid": "acetic-acid", "concentration": 0.10})
    strong_acid_ph(concentration=0.010, decimals=2)

Conventions: concentrations in mol/L; volumes in millilitres unless
volume_unit is "L"; pKa and pKb values at 25 C; a pKa/pKb entry of None means
complete dissociation. Failures return {"ok": False, "error": {...}}.
"""
from __future__ import annotations

import json
import math
import re
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Any, Dict, List, Optional

try:  # package import, or standalone import with equation_editor/ on sys.path
    from .resources import resource_candidates
except ImportError:  # pragma: no cover - source-tree script import
    from resources import resource_candidates

_HERE = Path(__file__).resolve().parent


def _load_data() -> Dict[str, Any]:
    candidates = [
        _HERE / "data" / "acids_bases.json",
        _HERE / "acids_bases.json",
        _HERE / "acids_bases_data.json",
        _HERE.parent / "data" / "acids_bases.json",
    ]
    candidates.extend(resource_candidates("data/acids_bases.json"))
    for path in candidates:
        if path.is_file():
            with path.open(encoding="utf-8") as fh:
                return json.load(fh)
    raise FileNotFoundError(
        "acids_bases.json was not found next to acids_bases.py or in its data/ directory"
    )


ACIDS_BASE_DATA = _load_data()

META = ACIDS_BASE_DATA["meta"]
DATA_SOURCES = META["sources"]
ACIDS = ACIDS_BASE_DATA["acids"]
BASES = ACIDS_BASE_DATA["bases"]
INDICATORS = ACIDS_BASE_DATA["indicators"]
KW_25 = float(ACIDS_BASE_DATA["constants"]["kw25"])
P_KW_25 = float(ACIDS_BASE_DATA["constants"]["pKw25"])
STRONG_KA = float(ACIDS_BASE_DATA["constants"]["strongKa"])
P_KW_FIT = ACIDS_BASE_DATA["constants"]["pKwFit"]
LN10 = math.log(10.0)


class RangeError(ValueError):
    """Raised when a numeric argument lies outside its supported range."""


# ---------------------------------------------------------------------------
# Option handling and small helpers
# ---------------------------------------------------------------------------

def _snake_key(key: str) -> str:
    s = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", key)
    s = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1_\2", s)
    s = re.sub(r"_+", "_", s.lower())
    return s


def _normalise_keys(value: Any) -> Any:
    if isinstance(value, dict):
        return {_snake_key(k) if isinstance(k, str) else k: _normalise_keys(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_normalise_keys(v) for v in value]
    return value


def _options(options: Any, kwargs: Dict[str, Any]) -> Dict[str, Any]:
    if options is None:
        merged: Dict[str, Any] = {}
    elif isinstance(options, dict):
        merged = dict(options)
    else:
        raise TypeError("options must be a dictionary or None")
    merged.update(kwargs)
    return _normalise_keys(merged)


def _err(code: str, message: str) -> Dict[str, Any]:
    return {"ok": False, "error": {"code": code, "message": message}, "warnings": []}


def _is_number(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(float(v))


def _is_positive(v: Any) -> bool:
    return _is_number(v) and float(v) > 0


def _is_non_negative(v: Any) -> bool:
    return _is_number(v) and float(v) >= 0


def _check_concentration(name: str, value: Any, allow_zero: bool = True) -> Optional[Dict[str, Any]]:
    if not _is_number(value):
        return _err("EINVALID_CONCENTRATION", f"{name} must be a finite number in mol/L.")
    if (float(value) < 0) if allow_zero else (float(value) <= 0):
        return _err(
            "EINVALID_CONCENTRATION",
            f"{name} must not be negative." if allow_zero else f"{name} must be greater than zero.",
        )
    return None


def _check_volume(name: str, value: Any, allow_zero: bool = True) -> Optional[Dict[str, Any]]:
    if not _is_number(value):
        return _err("EINVALID_VOLUME", f"{name} must be a finite number.")
    if (float(value) < 0) if allow_zero else (float(value) <= 0):
        return _err(
            "EINVALID_VOLUME",
            f"{name} must not be negative." if allow_zero else f"{name} must be greater than zero.",
        )
    return None


def _fmt_ph(value: float, decimals: int = 2) -> str:
    if not _is_number(value):
        return "NaN"
    d = max(0, min(12, int(decimals)))
    quant = Decimal(1).scaleb(-d)
    try:
        s = str(Decimal(float(value)).quantize(quant, rounding=ROUND_HALF_UP))
    except Exception:
        s = f"{float(value):.{d}f}"
    if re.fullmatch(r"-0(\.0+)?", s):
        s = s[1:]
    return s


def _fmt_sci(value: float, sig_figs: int = 3) -> str:
    if not _is_number(value):
        return "NaN"
    value = float(value)
    if value == 0:
        return "0"
    sf = max(1, min(12, int(sig_figs)))
    exp = int(math.floor(math.log10(abs(value))))
    mant = value / (10.0 ** exp)
    if -2 <= exp < 4:
        digits = max(0, sf - 1 - exp)
        return f"{value:.{min(12, digits)}f}"
    rounded = float(f"{mant:.{sf - 1}f}")
    if abs(rounded) >= 10:
        return f"{rounded / 10:.{sf - 1}f}e{exp + 1}"
    return f"{rounded:.{sf - 1}f}e{exp}"


def _num(v: float) -> float:
    if not _is_number(v):
        return v  # type: ignore[return-value]
    return float(f"{float(v):.12g}")


def _decimals(opts: Dict[str, Any], default: int = 2) -> int:
    value = opts.get("decimals")
    return default if value is None else value


def _step(title: str, detail: str, latex: Optional[str] = None) -> Dict[str, Any]:
    s: Dict[str, Any] = {"title": title, "detail": detail}
    if latex:
        s["latex"] = latex
    return s


# ---------------------------------------------------------------------------
# Data lookup
# ---------------------------------------------------------------------------

def _norm_keys(value: Any) -> List[str]:
    raw = str(value if value is not None else "").strip().lower()
    if not raw:
        return []
    spaced = re.sub(r"[\s_\-]+", " ", raw).strip()
    compact = re.sub(r"\s+", "", spaced)
    hyphen = re.sub(r"\s+", "-", spaced)
    out: List[str] = []
    for k in (raw, spaced, compact, hyphen):
        if k not in out:
            out.append(k)
    return out


def _build_index(records: List[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    index: Dict[str, Dict[str, Any]] = {}
    for rec in records:
        keys = [rec.get("id"), rec.get("name"), rec.get("formula")] + list(rec.get("aliases") or [])
        for key in keys:
            if not key:
                continue
            for nk in _norm_keys(key):
                if nk not in index:
                    index[nk] = rec
    return index


_ACID_INDEX = _build_index(ACIDS)
_BASE_INDEX = _build_index(BASES)
_INDICATOR_INDEX = _build_index(INDICATORS)


def get_acid(spec: Any) -> Optional[Dict[str, Any]]:
    if spec is None:
        return None
    if isinstance(spec, dict):
        for key in (spec.get("id"), spec.get("formula"), spec.get("name")):
            rec = get_acid(key)
            if rec:
                return rec
        return None
    for nk in _norm_keys(spec):
        if nk in _ACID_INDEX:
            return _ACID_INDEX[nk]
    return None


def get_base(spec: Any) -> Optional[Dict[str, Any]]:
    if spec is None:
        return None
    if isinstance(spec, dict):
        for key in (spec.get("id"), spec.get("formula"), spec.get("name")):
            rec = get_base(key)
            if rec:
                return rec
        return None
    for nk in _norm_keys(spec):
        if nk in _BASE_INDEX:
            return _BASE_INDEX[nk]
    return None


def get_indicator(spec: Any) -> Optional[Dict[str, Any]]:
    if spec is None:
        return None
    if isinstance(spec, dict):
        if spec.get("range") and spec.get("acidColor") and spec.get("baseColor"):
            return spec
        for key in (spec.get("id"), spec.get("name")):
            rec = get_indicator(key)
            if rec:
                return rec
        return None
    for nk in _norm_keys(spec):
        if nk in _INDICATOR_INDEX:
            return _INDICATOR_INDEX[nk]
    return None


def list_acids() -> List[Dict[str, Any]]:
    return [{**rec, "pKa": list(rec["pKa"])} for rec in ACIDS]


def list_bases() -> List[Dict[str, Any]]:
    return [{**rec, "pKb": list(rec["pKb"])} for rec in BASES]


def list_indicators() -> List[Dict[str, Any]]:
    out = []
    for rec in INDICATORS:
        r = dict(rec)
        r["range"] = list(rec["range"])
        r["acidColor"] = {**rec["acidColor"], "rgb": list(rec["acidColor"]["rgb"])}
        r["baseColor"] = {**rec["baseColor"], "rgb": list(rec["baseColor"]["rgb"])}
        out.append(r)
    return out


# ---------------------------------------------------------------------------
# Constants and unit conversions
# ---------------------------------------------------------------------------

def pka_to_ka(pka: Any) -> Optional[float]:
    if pka is None or pka in ("strong", "Strong"):
        return None
    if not _is_number(pka):
        return float("nan")
    return 10.0 ** (-float(pka))


def ka_to_pka(ka: Any) -> Optional[float]:
    if ka is None or ka in ("strong", "Strong"):
        return None
    if not _is_positive(ka):
        return float("nan")
    return -math.log10(float(ka))


def pkb_to_kb(pkb: Any) -> Optional[float]:
    return pka_to_ka(pkb)


def kb_to_pkb(kb: Any) -> Optional[float]:
    return ka_to_pka(kb)


def pkw_at_temperature(celsius: float) -> float:
    if not _is_number(celsius):
        raise TypeError("Temperature must be a finite number in degrees Celsius.")
    celsius = float(celsius)
    if celsius < 0 or celsius > 100:
        raise RangeError("Temperature must lie between 0 and 100 degrees Celsius.")
    if abs(celsius - 25.0) < 1e-12:
        return P_KW_25
    t = celsius + 273.15
    return float(P_KW_FIT["a"]) / t + float(P_KW_FIT["b"]) * t + float(P_KW_FIT["c"])


def kw_at_temperature(celsius: float) -> float:
    return 10.0 ** (-pkw_at_temperature(celsius))


def _resolve_kw_options(opts: Dict[str, Any]) -> Dict[str, Any]:
    kw: float
    temperature_c = 25.0
    if opts.get("kw") is not None:
        if not _is_positive(opts.get("kw")):
            return _err("EINVALID_KW", "kw must be a positive number.")
        kw = float(opts["kw"])
        if _is_number(opts.get("temperature_c")):
            temperature_c = float(opts["temperature_c"])
    elif opts.get("temperature_c") is not None:
        t = opts.get("temperature_c")
        if not _is_number(t) or float(t) < 0 or float(t) > 100:
            return _err("EINVALID_TEMPERATURE", "temperatureC must be between 0 and 100 degrees Celsius.")
        temperature_c = float(t)
        kw = kw_at_temperature(temperature_c)
    elif opts.get("temperature_k") is not None:
        tk = opts.get("temperature_k")
        if not _is_number(tk) or float(tk) < 273.15 or float(tk) > 373.15:
            return _err("EINVALID_TEMPERATURE", "temperatureK must be between 273.15 and 373.15 K.")
        temperature_c = float(tk) - 273.15
        kw = kw_at_temperature(temperature_c)
    else:
        kw = KW_25
    return {"ok": True, "kw": kw, "pKw": -math.log10(kw), "temperatureC": temperature_c}


def ph_from_concentration(concentration: float) -> float:
    if not _is_positive(concentration):
        return float("nan")
    return -math.log10(float(concentration))


def concentration_from_ph(ph: float) -> float:
    if not _is_number(ph):
        return float("nan")
    return 10.0 ** (-float(ph))


def poh_from_ph(ph: float, options: Any = None, **kwargs: Any) -> float:
    if not _is_number(ph):
        return float("nan")
    res = _resolve_kw_options(_options(options, kwargs))
    if not res["ok"]:
        return float("nan")
    return res["pKw"] - float(ph)


def ph_from_poh(poh: float, options: Any = None, **kwargs: Any) -> float:
    return poh_from_ph(poh, options, **kwargs)


def format_ph(value: float, decimals: int = 2) -> str:
    return _fmt_ph(value, decimals)


def format_scientific(value: float, sig_figs: int = 3) -> str:
    return _fmt_sci(value, sig_figs)


# ---------------------------------------------------------------------------
# Equilibrium core
# ---------------------------------------------------------------------------

def _normalise_pka_array(pka: Any) -> Dict[str, Any]:
    if not isinstance(pka, list) or len(pka) == 0:
        return _err("EINVALID_PKA", "pKa must be a non-empty array of numbers or null (strong).")
    out: List[Optional[float]] = []
    for v in pka:
        if v is None or v in ("strong", "Strong"):
            out.append(None)
        elif _is_number(v):
            out.append(float(v))
        else:
            return _err("EINVALID_PKA", "Every pKa entry must be a finite number or null for a strong proton.")
    return {"ok": True, "pKa": out}


def _pka_to_ka_list(pka: List[Optional[float]]) -> List[float]:
    return [STRONG_KA if p is None else 10.0 ** (-float(p)) for p in pka]


def _acid_fractions_from_log_h(log_h: float, log_ka_list: List[float]) -> Dict[str, Any]:
    n = len(log_ka_list)
    logs = [0.0] * (n + 1)
    for i in range(n):
        logs[i + 1] = logs[i] + log_ka_list[i] - log_h
    mx = max(logs)
    fractions = [10.0 ** (v - mx) for v in logs]
    total = sum(fractions)
    fractions = [v / total for v in fractions]
    avg = sum(i * f for i, f in enumerate(fractions))
    second = sum(i * i * f for i, f in enumerate(fractions))
    return {"fractions": fractions, "avgDeprotonation": avg, "secondMoment": second}


def acid_fractions(h: Any = None, ka_list: Any = None, **kwargs: Any) -> Dict[str, Any]:
    if isinstance(h, dict):
        opts = _options(h, kwargs)
        ka_list = opts.get("ka_list", opts.get("ka"))
        h = opts.get("h", opts.get("concentration"))
    if not _is_positive(h):
        return _err("EINVALID_CONCENTRATION", "h must be a positive concentration.")
    if not isinstance(ka_list, list) or len(ka_list) == 0:
        return _err("EINVALID_PKA", "kaList must be a non-empty array.")
    ka: List[float] = []
    for k in ka_list:
        if k is None or k == "strong":
            ka.append(STRONG_KA)
        elif _is_positive(k):
            ka.append(float(k))
        else:
            return _err("EINVALID_PKA", "Every Ka value must be positive or null for a strong proton.")
    res = _acid_fractions_from_log_h(math.log10(float(h)), [math.log10(k) for k in ka])
    return {
        "ok": True,
        "h": float(h),
        "fractions": res["fractions"],
        "avgDeprotonation": res["avgDeprotonation"],
        "dominantIndex": res["fractions"].index(max(res["fractions"])),
    }


def _solve_system_core(total: float, ka_list: List[float], z_ref: float = 0.0,
                       strong_base: float = 0.0, strong_acid: float = 0.0, kw: float = KW_25) -> Dict[str, Any]:
    log_ka = [math.log10(k) for k in ka_list]
    spectator_positive = strong_base + total * z_ref

    def f_log(log_h: float) -> float:
        h = 10.0 ** log_h
        fr = _acid_fractions_from_log_h(log_h, log_ka)
        return h + spectator_positive - strong_acid - kw / h - total * fr["avgDeprotonation"]

    lo = -16.0
    hi = 2.0
    guard = 0
    while f_log(lo) > 0 and guard < 120:
        lo -= 2.0
        guard += 1
    guard = 0
    while f_log(hi) < 0 and guard < 120:
        hi += 2.0
        guard += 1
    iterations = 0
    for _ in range(220):
        mid = 0.5 * (lo + hi)
        if mid == lo or mid == hi:
            break
        v = f_log(mid)
        if v < 0:
            lo = mid
        else:
            hi = mid
        iterations += 1
        if hi - lo < 1e-14:
            break
    log_h = 0.5 * (lo + hi)
    h = 10.0 ** log_h
    fr = _acid_fractions_from_log_h(log_h, log_ka)
    oh = kw / h
    return {
        "h": h,
        "oh": oh,
        "pH": -log_h,
        "pOH": -math.log10(oh),
        "fractions": fr["fractions"],
        "avgDeprotonation": fr["avgDeprotonation"],
        "secondMoment": fr["secondMoment"],
        "iterations": iterations,
    }


def solve_acid_system(options: Any = None, **kwargs: Any) -> Dict[str, Any]:
    opts = _options(options, kwargs)
    total = opts.get("total")
    e_c = _check_concentration("total", total)
    if e_c:
        return e_c
    if "p_ka" in opts:
        pka = opts["p_ka"]
        if not isinstance(pka, list):
            pka = [pka]
    elif "ka" in opts:
        arr = opts["ka"] if isinstance(opts["ka"], list) else [opts["ka"]]
        pka = [None if (k is None or k == "strong") else ka_to_pka(k) for k in arr]
    else:
        pka = None
    pka_res = _normalise_pka_array(pka)
    if not pka_res["ok"]:
        return pka_res
    z_ref = opts.get("z_ref", 0)
    if not _is_number(z_ref):
        return _err("EINVALID_ZREF", "zRef must be a finite number.")
    strong_base = opts.get("strong_base", 0.0)
    strong_acid = opts.get("strong_acid", 0.0)
    if not _is_non_negative(strong_base):
        return _err("EINVALID_CONCENTRATION", "strongBase must be a non-negative concentration.")
    if not _is_non_negative(strong_acid):
        return _err("EINVALID_CONCENTRATION", "strongAcid must be a non-negative concentration.")
    kw_res = _resolve_kw_options(opts)
    if not kw_res["ok"]:
        return kw_res
    ka_list = _pka_to_ka_list(pka_res["pKa"])
    core = _solve_system_core(float(total), ka_list, float(z_ref), float(strong_base), float(strong_acid), kw_res["kw"])
    decimals = _decimals(opts)
    dominant = core["fractions"].index(max(core["fractions"]))
    return {
        "ok": True,
        "kind": "equilibrium",
        "pH": _num(core["pH"]),
        "pHFormatted": _fmt_ph(core["pH"], decimals),
        "pOH": _num(core["pOH"]),
        "pOHFormatted": _fmt_ph(core["pOH"], decimals),
        "h": _num(core["h"]),
        "oh": _num(core["oh"]),
        "pKw": kw_res["pKw"],
        "kw": kw_res["kw"],
        "total": float(total),
        "pKa": pka_res["pKa"],
        "fractions": core["fractions"],
        "avgDeprotonation": core["avgDeprotonation"],
        "dominantIndex": dominant,
        "iterations": core["iterations"],
        "method": "Exact mass and charge balance including water autoionization",
        "assumptions": [
            "Ideal dilute solution: activities are approximated by concentrations.",
            "pKa values apply at the stated temperature and ionic strength.",
        ],
        "warnings": [],
    }


# ---------------------------------------------------------------------------
# Strong and weak acids and bases
# ---------------------------------------------------------------------------

def _resolve_acid_spec(spec: Any) -> Dict[str, Any]:
    if spec is None:
        return _err("EUNKNOWN_ACID", "No acid was specified.")
    if isinstance(spec, str):
        rec = get_acid(spec)
        if not rec:
            return _err("EUNKNOWN_ACID", f"Unknown acid: {spec}")
        return {
            "ok": True,
            "acid": {
                "id": rec["id"],
                "name": rec["name"],
                "formula": rec["formula"],
                "pKa": list(rec["pKa"]),
                "protons": len(rec["pKa"]),
                "conjugateBase": rec.get("conjugateBase"),
                "source": rec.get("source"),
                "note": rec.get("note"),
            },
        }
    if isinstance(spec, dict):
        spec = _normalise_keys(spec)
        if spec.get("acid") is not None and "p_ka" not in spec and "ka" not in spec:
            return _resolve_acid_spec(spec["acid"])
        inline = "p_ka" in spec or "ka" in spec or spec.get("strong") is True
        if inline:
            if "p_ka" in spec:
                pka = spec.get("p_ka")
                pka = list(pka) if isinstance(pka, list) else [pka]
            elif "ka" in spec:
                arr = spec["ka"] if isinstance(spec["ka"], list) else [spec["ka"]]
                pka = [None if (k is None or k == "strong") else ka_to_pka(k) for k in arr]
            else:
                pka = [None]
            norm = _normalise_pka_array(pka)
            if not norm["ok"]:
                return norm
            return {
                "ok": True,
                "acid": {
                    "id": spec.get("id"),
                    "name": spec.get("name") or "custom acid",
                    "formula": spec.get("formula"),
                    "pKa": norm["pKa"],
                    "protons": len(norm["pKa"]),
                    "conjugateBase": spec.get("conjugate_base"),
                    "source": "inline",
                    "note": None,
                },
            }
        rec = get_acid(spec.get("id")) or get_acid(spec.get("formula")) or get_acid(spec.get("name"))
        if rec:
            return _resolve_acid_spec(rec["id"])
    return _err("EUNKNOWN_ACID", "The acid specification was not recognised.")


def _resolve_base_spec(spec: Any) -> Dict[str, Any]:
    if spec is None:
        return _err("EUNKNOWN_BASE", "No base was specified.")
    if isinstance(spec, str):
        rec = get_base(spec)
        if not rec:
            return _err("EUNKNOWN_BASE", f"Unknown base: {spec}")
        pkb = list(rec["pKb"])
        strong = all(p is None for p in pkb)
        pka_conj = [None if p is None else P_KW_25 - float(p) for p in pkb]
        return {
            "ok": True,
            "base": {
                "id": rec["id"],
                "name": rec["name"],
                "formula": rec["formula"],
                "pKb": pkb,
                "kb": [pka_to_ka(p) for p in pkb],
                "pKaConjugate": pka_conj,
                "strong": strong,
                "basicSites": rec.get("basicSites", len(pkb)),
                "conjugateAcid": rec.get("conjugateAcid"),
                "source": rec.get("source"),
                "note": rec.get("note"),
            },
        }
    if isinstance(spec, dict):
        spec = _normalise_keys(spec)
        if spec.get("base") is not None and "p_kb" not in spec and "kb" not in spec:
            return _resolve_base_spec(spec["base"])
        inline = (
            "p_kb" in spec
            or "kb" in spec
            or "p_ka_conjugate" in spec
            or spec.get("strong") is True
        )
        if inline:
            if "p_kb" in spec:
                pkb = spec.get("p_kb")
                pkb = list(pkb) if isinstance(pkb, list) else [pkb]
            elif "kb" in spec:
                arr = spec["kb"] if isinstance(spec["kb"], list) else [spec["kb"]]
                pkb = [None if (k is None or k == "strong") else kb_to_pkb(k) for k in arr]
            elif "p_ka_conjugate" in spec:
                arr = spec["p_ka_conjugate"] if isinstance(spec["p_ka_conjugate"], list) else [spec["p_ka_conjugate"]]
                pkb = [None if p is None else P_KW_25 - float(p) for p in arr]
            else:
                pkb = [None]
            norm = _normalise_pka_array(pkb)
            if not norm["ok"]:
                return norm
            strong = all(p is None for p in norm["pKa"])
            return {
                "ok": True,
                "base": {
                    "id": spec.get("id"),
                    "name": spec.get("name") or "custom base",
                    "formula": spec.get("formula"),
                    "pKb": norm["pKa"],
                    "kb": [pka_to_ka(p) for p in norm["pKa"]],
                    "pKaConjugate": [None if p is None else P_KW_25 - float(p) for p in norm["pKa"]],
                    "strong": strong,
                    "basicSites": spec.get("basic_sites") or len(norm["pKa"]),
                    "conjugateAcid": spec.get("conjugate_acid"),
                    "source": "inline",
                    "note": None,
                },
            }
        rec = get_base(spec.get("id")) or get_base(spec.get("formula")) or get_base(spec.get("name"))
        if rec:
            return _resolve_base_spec(rec["id"])
    return _err("EUNKNOWN_BASE", "The base specification was not recognised.")


def strong_acid_ph(options: Any = None, **kwargs: Any) -> Dict[str, Any]:
    opts = _options(options, kwargs)
    concentration = opts.get("concentration")
    e_c = _check_concentration("concentration", concentration)
    if e_c:
        return e_c
    protons = opts.get("protons", 1)
    if not _is_positive(protons):
        return _err("EINVALID_STOICHIOMETRY", "protons must be a positive number.")
    kw_res = _resolve_kw_options(opts)
    if not kw_res["ok"]:
        return kw_res
    decimals = _decimals(opts)
    kw = kw_res["kw"]
    c = float(concentration) * float(protons)
    h = (c + math.sqrt(c * c + 4.0 * kw)) / 2.0
    oh = kw / h
    ph = -math.log10(h)
    poh = -math.log10(oh)
    warnings: List[str] = []
    if concentration > 1:
        warnings.append("Concentration exceeds 1 M; the ideal-solution approximation is less reliable at high ionic strength.")
    if concentration == 0:
        warnings.append("Zero concentration: the result is pure water at the stated temperature.")
    steps = [
        _step(
            "Identify the acid and its dissociation",
            f"{opts.get('formula') or 'The strong acid'} is a strong acid; it dissociates completely, giving {protons} mol H+ per mol of acid.",
            "\\ce{HA -> H+ + A-}",
        ),
        _step(
            "Set up the proton balance including water",
            f"[H+] = {_fmt_sci(c, 3)} + [OH-] with [OH-] = Kw/[H+], so [H+]^2 - ({_fmt_sci(c, 3)})[H+] - Kw = 0.",
            "[\\ce{H+}]^2 - C_{\\mathrm{H^+}}[\\ce{H+}] - K_w = 0",
        ),
        _step(
            "Solve the quadratic",
            f"[H+] = ({_fmt_sci(c, 3)} + sqrt(({_fmt_sci(c, 3)})^2 + 4Kw))/2 = {_fmt_sci(h, 4)} M.",
            f"[\\ce{{H+}}] = \\frac{{C + \\sqrt{{C^2 + 4K_w}}}}{{2}} = {_fmt_sci(h, 4)}\\ \\mathrm{{M}}",
        ),
        _step(
            "Compute pH and pOH",
            f"pH = -log10({_fmt_sci(h, 4)}) = {_fmt_ph(ph, decimals)}; pOH = {_fmt_ph(poh, decimals)}.",
            f"\\mathrm{{pH}} = -\\log_{{10}}[\\ce{{H+}}] = {_fmt_ph(ph, decimals)}",
        ),
    ]
    return {
        "ok": True,
        "kind": "strong-acid",
        "concentration": float(concentration),
        "protons": protons,
        "h": _num(h),
        "oh": _num(oh),
        "pH": _num(ph),
        "pHFormatted": _fmt_ph(ph, decimals),
        "pOH": _num(poh),
        "pOHFormatted": _fmt_ph(poh, decimals),
        "pKw": kw_res["pKw"],
        "kw": kw,
        "method": "Exact strong-acid quadratic including water autoionization",
        "assumptions": ["Strong acid is completely dissociated.", "Ideal dilute solution."],
        "warnings": warnings,
        "steps": steps,
    }


def strong_base_ph(options: Any = None, **kwargs: Any) -> Dict[str, Any]:
    opts = _options(options, kwargs)
    concentration = opts.get("concentration")
    e_c = _check_concentration("concentration", concentration)
    if e_c:
        return e_c
    oh_count = opts.get("oh_count", 1)
    if not _is_positive(oh_count):
        return _err("EINVALID_STOICHIOMETRY", "ohCount must be a positive number.")
    kw_res = _resolve_kw_options(opts)
    if not kw_res["ok"]:
        return kw_res
    decimals = _decimals(opts)
    kw = kw_res["kw"]
    c = float(concentration) * float(oh_count)
    oh = (c + math.sqrt(c * c + 4.0 * kw)) / 2.0
    h = kw / oh
    ph = -math.log10(h)
    poh = -math.log10(oh)
    warnings: List[str] = []
    if concentration > 1:
        warnings.append("Concentration exceeds 1 M; the ideal-solution approximation is less reliable at high ionic strength.")
    if concentration == 0:
        warnings.append("Zero concentration: the result is pure water at the stated temperature.")
    steps = [
        _step(
            "Identify the base and its dissociation",
            f"{opts.get('formula') or 'The strong base'} is a strong base; each formula unit gives {oh_count} mol OH-.",
            "\\ce{BOH -> B+ + OH-}",
        ),
        _step(
            "Set up the hydroxide balance including water",
            f"[OH-] = {_fmt_sci(c, 3)} + [H+] with [H+] = Kw/[OH-], so [OH-]^2 - ({_fmt_sci(c, 3)})[OH-] - Kw = 0.",
            "[\\ce{OH-}]^2 - C_{\\mathrm{OH^-}}[\\ce{OH-}] - K_w = 0",
        ),
        _step(
            "Solve the quadratic",
            f"[OH-] = ({_fmt_sci(c, 3)} + sqrt(({_fmt_sci(c, 3)})^2 + 4Kw))/2 = {_fmt_sci(oh, 4)} M.",
            f"[\\ce{{OH-}}] = \\frac{{C + \\sqrt{{C^2 + 4K_w}}}}{{2}} = {_fmt_sci(oh, 4)}\\ \\mathrm{{M}}",
        ),
        _step(
            "Compute pOH and pH",
            f"pOH = -log10({_fmt_sci(oh, 4)}) = {_fmt_ph(poh, decimals)}; pH = pKw - pOH = {_fmt_ph(ph, decimals)}.",
            f"\\mathrm{{pH}} = {_fmt_ph(ph, decimals)},\\quad \\mathrm{{pOH}} = {_fmt_ph(poh, decimals)}",
        ),
    ]
    return {
        "ok": True,
        "kind": "strong-base",
        "concentration": float(concentration),
        "ohCount": oh_count,
        "h": _num(h),
        "oh": _num(oh),
        "pH": _num(ph),
        "pHFormatted": _fmt_ph(ph, decimals),
        "pOH": _num(poh),
        "pOHFormatted": _fmt_ph(poh, decimals),
        "pKw": kw_res["pKw"],
        "kw": kw,
        "method": "Exact strong-base quadratic including water autoionization",
        "assumptions": ["Strong base is completely dissociated.", "Ideal dilute solution."],
        "warnings": warnings,
        "steps": steps,
    }


def _build_acid_steps(acid: Dict[str, Any], c: float, core: Dict[str, Any], decimals: int,
                      ka_list: List[float], approximations: Optional[Dict[str, Any]]) -> List[Dict[str, Any]]:
    name = acid.get("name") or "The acid"
    formula = acid.get("formula") or "HA"
    strong = all(p is None for p in acid["pKa"])
    steps: List[Dict[str, Any]] = []
    if strong and len(acid["pKa"]) == 1:
        steps.append(_step(
            "Identify the acid and its dissociation",
            f"{name} ({formula}) is a strong monoprotic acid and dissociates completely.",
            f"\\ce{{{formula} -> H+ + A-}}",
        ))
    elif len(acid["pKa"]) == 1:
        steps.append(_step(
            "Write the dissociation equation and Ka expression",
            f"{name} ({formula}) is a weak monoprotic acid: HA <=> H+ + A-, with Ka = [H+][A-]/[HA] = {_fmt_sci(ka_list[0], 3)}.",
            f"\\ce{{HA <=> H+ + A-}},\\quad K_a=\\frac{{[\\ce{{H+}}][\\ce{{A-}}]}}{{[\\ce{{HA}}]}}={_fmt_sci(ka_list[0], 3)}",
        ))
    else:
        pka_text = ", ".join("strong" if p is None else str(p) for p in acid["pKa"])
        steps.append(_step(
            "Write the stepwise dissociation constants",
            f"{name} ({formula}) has {len(acid['pKa'])} ionizable protons with pKa values {pka_text}.",
            "\\ce{H_nA <=> H+ + H_{n-1}A- <=> \\dots}",
        ))
    if len(acid["pKa"]) == 1 and not strong:
        ka = ka_list[0]
        x = core["h"]
        steps.append(_step(
            "Set up the equilibrium table",
            f"Initial [HA] = {_fmt_sci(c, 3)} M. Change: -x, +x, +x. Equilibrium: {_fmt_sci(c, 3)} - x, x, x.",
            "K_a=\\frac{x^2}{C-x}",
        ))
        steps.append(_step(
            "Solve the equilibrium quadratic",
            f"x^2 + Ka*x - Ka*C = 0 with Ka = {_fmt_sci(ka, 3)} and C = {_fmt_sci(c, 3)} M gives x = {_fmt_sci(x, 4)} M.",
            f"x=\\frac{{-K_a+\\sqrt{{K_a^2+4K_aC}}}}{{2}}={_fmt_sci(x, 4)}\\ \\mathrm{{M}}",
        ))
    elif strong and len(acid["pKa"]) == 1:
        steps.append(_step(
            "Find the hydrogen-ion concentration",
            f"[H+] = C = {_fmt_sci(c, 3)} M (water autoionization is included in the exact charge balance).",
            f"[\\ce{{H+}}] = C = {_fmt_sci(c, 3)}\\ \\mathrm{{M}}",
        ))
    else:
        steps.append(_step(
            "Solve the full mass and charge balance",
            f"With C = {_fmt_sci(c, 3)} M and the stepwise Ka values, the charge balance [H+] + spectators = [OH-] + C*(average deprotonation) gives [H+] = {_fmt_sci(core['h'], 4)} M.",
            f"[\\ce{{H+}}] = {_fmt_sci(core['h'], 4)}\\ \\mathrm{{M}}",
        ))
    steps.append(_step(
        "Compute pH and pOH",
        f"pH = -log10({_fmt_sci(core['h'], 4)}) = {_fmt_ph(core['pH'], decimals)}; pOH = {_fmt_ph(core['pOH'], decimals)}.",
        f"\\mathrm{{pH}} = -\\log_{{10}}[\\ce{{H+}}] = {_fmt_ph(core['pH'], decimals)}",
    ))
    if approximations:
        steps.append(_step(
            "Check the quadratic result",
            f"The exact charge-balance pH is {_fmt_ph(core['pH'], decimals)}; the weak-acid quadratic gives {_fmt_ph(approximations['quadratic']['pH'], decimals)} and the square-root approximation gives {_fmt_ph(approximations['squareRoot']['pH'], decimals)}.",
            f"\\mathrm{{pH}}_{{\\text{{quad}}}} = {_fmt_ph(approximations['quadratic']['pH'], decimals)}",
        ))
    return steps


def acid_ph(options: Any = None, **kwargs: Any) -> Dict[str, Any]:
    opts = _options(options, kwargs)
    spec = opts.get("acid")
    if spec is None and ("p_ka" in opts or "ka" in opts or "strong" in opts):
        spec = {}
        for src, dst in (("id", "id"), ("name", "name"), ("formula", "formula"), ("conjugate_base", "conjugateBase")):
            if src in opts:
                spec[dst] = opts[src]
        if "p_ka" in opts:
            spec["pKa"] = opts["p_ka"]
        if "ka" in opts:
            spec["ka"] = opts["ka"]
        if "strong" in opts:
            spec["strong"] = opts["strong"]
    res = _resolve_acid_spec(spec)
    if not res["ok"]:
        return res
    acid = res["acid"]
    concentration = opts.get("concentration")
    e_c = _check_concentration("concentration", concentration)
    if e_c:
        return e_c
    kw_res = _resolve_kw_options(opts)
    if not kw_res["ok"]:
        return kw_res
    decimals = _decimals(opts)
    ka_list = _pka_to_ka_list(acid["pKa"])
    core = _solve_system_core(
        float(concentration),
        ka_list,
        float(opts.get("z_ref", 0)),
        float(opts.get("strong_base", 0.0)),
        float(opts.get("strong_acid", 0.0)),
        kw_res["kw"],
    )
    strong = all(p is None for p in acid["pKa"])
    if strong and len(acid["pKa"]) == 1:
        kind = "strong-acid"
    elif strong:
        kind = "strong-polyprotic-acid"
    elif len(acid["pKa"]) == 1:
        kind = "weak-acid"
    else:
        kind = "polyprotic-acid"
    warnings: List[str] = []
    if concentration > 1:
        warnings.append("Concentration exceeds 1 M; the ideal-solution approximation is less reliable at high ionic strength.")
    if core["pH"] < 0 or core["pH"] > 14:
        warnings.append("pH lies outside the usual 0-14 range at 25 C; this is expected for concentrated or non-ambient solutions.")
    approximations = None
    if len(acid["pKa"]) == 1 and acid["pKa"][0] is not None and concentration > 0:
        ka = ka_list[0]
        x_quad = (-ka + math.sqrt(ka * ka + 4.0 * ka * float(concentration))) / 2.0
        ph_quad = -math.log10(x_quad)
        x_sqrt = math.sqrt(ka * float(concentration))
        ph_sqrt = -math.log10(x_sqrt)
        approximations = {
            "quadratic": {
                "x": _num(x_quad),
                "pH": _num(ph_quad),
                "pHFormatted": _fmt_ph(ph_quad, decimals),
                "method": "Weak-acid quadratic neglecting water autoionization",
            },
            "squareRoot": {
                "x": _num(x_sqrt),
                "pH": _num(ph_sqrt),
                "pHFormatted": _fmt_ph(ph_sqrt, decimals),
                "valid": x_sqrt / float(concentration) < 0.05,
                "method": "Square-root approximation pH = 0.5(pKa - log10 C); valid only when x << C",
            },
        }
        diff = abs(ph_quad - core["pH"])
        if diff > 0.01:
            warnings.append(
                f"The quadratic neglecting water differs from the exact charge balance by {diff:.3f} pH units; the exact value is reported."
            )
    if len(acid["pKa"]) > 1 and any(p is None for p in acid["pKa"]) and any(p is not None for p in acid["pKa"]):
        warnings.append("The strong first proton is treated as completely dissociated; later protons use their tabulated Ka values.")
    dominant = core["fractions"].index(max(core["fractions"]))
    steps = _build_acid_steps(acid, float(concentration), core, decimals, ka_list, approximations if len(acid["pKa"]) == 1 else None)
    return {
        "ok": True,
        "kind": kind,
        "acid": {
            "id": acid.get("id"),
            "name": acid.get("name"),
            "formula": acid.get("formula"),
            "pKa": acid["pKa"],
            "ka": [None if acid["pKa"][i] is None else k for i, k in enumerate(ka_list)],
        },
        "concentration": float(concentration),
        "h": _num(core["h"]),
        "oh": _num(core["oh"]),
        "pH": _num(core["pH"]),
        "pHFormatted": _fmt_ph(core["pH"], decimals),
        "pOH": _num(core["pOH"]),
        "pOHFormatted": _fmt_ph(core["pOH"], decimals),
        "pKw": kw_res["pKw"],
        "kw": kw_res["kw"],
        "fractions": core["fractions"],
        "dominantIndex": dominant,
        "percentIonized": _num((1.0 - core["fractions"][0]) * 100.0),
        "approximations": approximations,
        "method": "Exact mass and charge balance including water autoionization",
        "assumptions": [
            "Ideal dilute solution: activities are approximated by concentrations.",
            "Tabulated pKa values apply at 25 C unless supplied inline.",
        ],
        "warnings": warnings,
        "steps": steps,
    }


def weak_acid_ph(options: Any = None, **kwargs: Any) -> Dict[str, Any]:
    return acid_ph(options, **kwargs)


def polyprotic_ph(options: Any = None, **kwargs: Any) -> Dict[str, Any]:
    return acid_ph(options, **kwargs)


def _build_base_steps(base: Dict[str, Any], c: float, core: Dict[str, Any], decimals: int, kb: float) -> List[Dict[str, Any]]:
    name = base.get("name") or "The base"
    formula = base.get("formula") or "B"
    return [
        _step(
            "Write the base hydrolysis equation and Kb expression",
            f"{name} ({formula}) is a weak base: B + H2O <=> BH+ + OH-, with Kb = [BH+][OH-]/[B] = {_fmt_sci(kb, 3)}.",
            f"\\ce{{B + H2O <=> BH+ + OH-}},\\quad K_b=\\frac{{[\\ce{{BH+}}][\\ce{{OH-}}]}}{{[\\ce{{B}}]}}={_fmt_sci(kb, 3)}",
        ),
        _step(
            "Set up the equilibrium table",
            f"Initial [B] = {_fmt_sci(c, 3)} M. Change: -x, +x, +x. Equilibrium: {_fmt_sci(c, 3)} - x, x, x.",
            "K_b=\\frac{x^2}{C-x}",
        ),
        _step(
            "Solve the equilibrium quadratic",
            f"x^2 + Kb*x - Kb*C = 0 with Kb = {_fmt_sci(kb, 3)} and C = {_fmt_sci(c, 3)} M gives x = [OH-] = {_fmt_sci(core['oh'], 4)} M.",
            f"x=\\frac{{-K_b+\\sqrt{{K_b^2+4K_bC}}}}{{2}}={_fmt_sci(core['oh'], 4)}\\ \\mathrm{{M}}",
        ),
        _step(
            "Compute pOH and pH",
            f"pOH = -log10({_fmt_sci(core['oh'], 4)}) = {_fmt_ph(core['pOH'], decimals)}; pH = pKw - pOH = {_fmt_ph(core['pH'], decimals)}.",
            f"\\mathrm{{pH}} = {_fmt_ph(core['pH'], decimals)},\\quad \\mathrm{{pOH}} = {_fmt_ph(core['pOH'], decimals)}",
        ),
    ]


def base_ph(options: Any = None, **kwargs: Any) -> Dict[str, Any]:
    opts = _options(options, kwargs)
    spec = opts.get("base")
    if spec is None and (
        "p_kb" in opts
        or "kb" in opts
        or "p_ka_conjugate" in opts
        or "strong" in opts
    ):
        spec = {}
        for src, dst in (("id", "id"), ("name", "name"), ("formula", "formula"), ("conjugate_acid", "conjugateAcid"), ("basic_sites", "basicSites")):
            if src in opts:
                spec[dst] = opts[src]
        if "p_kb" in opts:
            spec["pKb"] = opts["p_kb"]
        if "kb" in opts:
            spec["kb"] = opts["kb"]
        if "p_ka_conjugate" in opts:
            spec["pKaConjugate"] = opts["p_ka_conjugate"]
        if "strong" in opts:
            spec["strong"] = opts["strong"]
    res = _resolve_base_spec(spec)
    if not res["ok"]:
        return res
    base = res["base"]
    concentration = opts.get("concentration")
    e_c = _check_concentration("concentration", concentration)
    if e_c:
        return e_c
    kw_res = _resolve_kw_options(opts)
    if not kw_res["ok"]:
        return kw_res
    decimals = _decimals(opts)
    if base["strong"]:
        oh_count = opts.get("oh_count", base.get("basicSites") or 1)
        r = strong_base_ph(
            concentration=concentration,
            oh_count=oh_count,
            kw=opts.get("kw"),
            temperature_c=opts.get("temperature_c"),
            temperature_k=opts.get("temperature_k"),
            decimals=decimals,
            formula=base.get("formula"),
        )
        if not r["ok"]:
            return r
        r = dict(r)
        r["base"] = {
            "id": base.get("id"),
            "name": base.get("name"),
            "formula": base.get("formula"),
            "pKb": base["pKb"],
            "strong": True,
        }
        r["percentIonized"] = 100.0
        return r
    if len(base["pKb"]) != 1 or base["pKb"][0] is None:
        return _err("EUNSUPPORTED_BASE", "Only monoprotic weak bases or strong bases are supported by basePH.")
    pkb = float(base["pKb"][0])
    kb = 10.0 ** (-pkb)
    pka_conj = float(base["pKaConjugate"][0])
    ka_list = [10.0 ** (-pka_conj)]
    core = _solve_system_core(float(concentration), ka_list, 1.0, 0.0, 0.0, kw_res["kw"])
    warnings: List[str] = []
    if concentration > 1:
        warnings.append("Concentration exceeds 1 M; the ideal-solution approximation is less reliable at high ionic strength.")
    if core["pH"] < 0 or core["pH"] > 14:
        warnings.append("pH lies outside the usual 0-14 range at 25 C; this is expected for concentrated or non-ambient solutions.")
    approximations = None
    if concentration > 0:
        x_quad = (-kb + math.sqrt(kb * kb + 4.0 * kb * float(concentration))) / 2.0
        poh_quad = -math.log10(x_quad)
        ph_quad = kw_res["pKw"] - poh_quad
        x_sqrt = math.sqrt(kb * float(concentration))
        ph_sqrt = kw_res["pKw"] + math.log10(x_sqrt)
        approximations = {
            "quadratic": {
                "x": _num(x_quad),
                "pOH": _num(poh_quad),
                "pH": _num(ph_quad),
                "pHFormatted": _fmt_ph(ph_quad, decimals),
                "method": "Weak-base quadratic neglecting water autoionization",
            },
            "squareRoot": {
                "x": _num(x_sqrt),
                "pOH": _num(poh_quad),
                "pH": _num(ph_sqrt),
                "pHFormatted": _fmt_ph(ph_sqrt, decimals),
                "valid": x_sqrt / float(concentration) < 0.05,
                "method": "Square-root approximation pOH = 0.5(pKb - log10 C); valid only when x << C",
            },
        }
        diff = abs(ph_quad - core["pH"])
        if diff > 0.01:
            warnings.append(
                f"The quadratic neglecting water differs from the exact charge balance by {diff:.3f} pH units; the exact value is reported."
            )
    dominant = core["fractions"].index(max(core["fractions"]))
    return {
        "ok": True,
        "kind": "weak-base",
        "base": {
            "id": base.get("id"),
            "name": base.get("name"),
            "formula": base.get("formula"),
            "pKb": base["pKb"],
            "kb": [kb],
            "pKaConjugate": base["pKaConjugate"],
        },
        "concentration": float(concentration),
        "h": _num(core["h"]),
        "oh": _num(core["oh"]),
        "pH": _num(core["pH"]),
        "pHFormatted": _fmt_ph(core["pH"], decimals),
        "pOH": _num(core["pOH"]),
        "pOHFormatted": _fmt_ph(core["pOH"], decimals),
        "pKw": kw_res["pKw"],
        "kw": kw_res["kw"],
        "fractions": core["fractions"],
        "dominantIndex": dominant,
        "percentIonized": _num((1.0 - core["fractions"][0]) * 100.0),
        "approximations": approximations,
        "method": "Exact mass and charge balance including water autoionization",
        "assumptions": [
            "Ideal dilute solution: activities are approximated by concentrations.",
            "Ka(conjugate acid) * Kb = Kw at the tabulated temperature (25 C).",
        ],
        "warnings": warnings,
        "steps": _build_base_steps(base, float(concentration), core, decimals, kb),
    }


def weak_base_ph(options: Any = None, **kwargs: Any) -> Dict[str, Any]:
    return base_ph(options, **kwargs)


def salt_ph(options: Any = None, **kwargs: Any) -> Dict[str, Any]:
    opts = _options(options, kwargs)
    decimals = _decimals(opts)
    kw_res = _resolve_kw_options(opts)
    if not kw_res["ok"]:
        return kw_res
    concentration = opts.get("concentration")
    e_c = _check_concentration("concentration", concentration, allow_zero=False)
    if e_c:
        return e_c
    if opts.get("acid") is not None or "p_ka" in opts or "ka" in opts:
        spec = opts.get("acid")
        if spec is None:
            spec = {}
            for src, dst in (("id", "id"), ("name", "name"), ("formula", "formula")):
                if src in opts:
                    spec[dst] = opts[src]
            if "p_ka" in opts:
                spec["pKa"] = opts["p_ka"]
            if "ka" in opts:
                spec["ka"] = opts["ka"]
        res = _resolve_acid_spec(spec)
        if not res["ok"]:
            return res
        acid = res["acid"]
        n = len(acid["pKa"])
        protons_removed = opts.get("protons_removed", n)
        if not isinstance(protons_removed, int) or protons_removed < 0 or protons_removed > n:
            return _err("EINVALID_STOICHIOMETRY", f"protonsRemoved must be an integer from 0 to {n}.")
        ka_list = _pka_to_ka_list(acid["pKa"])
        p_charge = protons_removed * float(concentration)
        core = _solve_system_core(float(concentration), ka_list, 0.0, p_charge, 0.0, kw_res["kw"])
        amphiprotic = 0 < protons_removed < n
        warnings: List[str] = []
        if amphiprotic:
            warnings.append("Amphiprotic ion: both acid and base hydrolysis are included in the exact charge balance.")
        steps = [
            _step(
                "Identify the salt and its source acid",
                f"{acid.get('name') or 'The acid'} has {n} ionizable proton(s); {protons_removed} proton(s) are neutralised by the counter-ions, giving a formal salt concentration of {_fmt_sci(concentration, 3)} M.",
                f"\\ce{{H_nA + {protons_removed} OH- -> H_{{{n - protons_removed}}}A^{{{protons_removed}-}} + {protons_removed} H2O}}",
            ),
            _step(
                "Set up the charge balance",
                f"The spectator cations contribute {_fmt_sci(p_charge, 3)} M of positive charge; solving the acid-family mass balance and charge balance gives [H+] = {_fmt_sci(core['h'], 4)} M.",
                f"[\\ce{{H+}}] + {_fmt_sci(p_charge, 3)} = [\\ce{{OH-}}] + C\\,\\bar z([\\ce{{H+}}])",
            ),
            _step(
                "Compute pH",
                f"pH = -log10({_fmt_sci(core['h'], 4)}) = {_fmt_ph(core['pH'], decimals)}; pOH = {_fmt_ph(core['pOH'], decimals)}.",
                f"\\mathrm{{pH}} = {_fmt_ph(core['pH'], decimals)}",
            ),
        ]
        return {
            "ok": True,
            "kind": "salt",
            "saltType": "amphiprotic" if amphiprotic else ("conjugate-base" if protons_removed == n else "partial-salt"),
            "acid": {"id": acid.get("id"), "name": acid.get("name"), "formula": acid.get("formula"), "pKa": acid["pKa"]},
            "concentration": float(concentration),
            "protonsRemoved": protons_removed,
            "h": _num(core["h"]),
            "oh": _num(core["oh"]),
            "pH": _num(core["pH"]),
            "pHFormatted": _fmt_ph(core["pH"], decimals),
            "pOH": _num(core["pOH"]),
            "pOHFormatted": _fmt_ph(core["pOH"], decimals),
            "pKw": kw_res["pKw"],
            "kw": kw_res["kw"],
            "fractions": core["fractions"],
            "dominantIndex": core["fractions"].index(max(core["fractions"])),
            "method": "Exact mass and charge balance including water autoionization",
            "assumptions": ["Ideal dilute solution.", "Counter-ions are spectators."],
            "warnings": warnings,
            "steps": steps,
        }
    if (
        opts.get("base") is not None
        or "p_kb" in opts
        or "kb" in opts
        or "p_ka_conjugate" in opts
    ):
        spec = opts.get("base")
        if spec is None:
            spec = {}
            for src, dst in (("id", "id"), ("name", "name"), ("formula", "formula")):
                if src in opts:
                    spec[dst] = opts[src]
            if "p_kb" in opts:
                spec["pKb"] = opts["p_kb"]
            if "kb" in opts:
                spec["kb"] = opts["kb"]
            if "p_ka_conjugate" in opts:
                spec["pKaConjugate"] = opts["p_ka_conjugate"]
        res = _resolve_base_spec(spec)
        if not res["ok"]:
            return res
        base = res["base"]
        if base["strong"]:
            return _err(
                "EINVALID_SALT",
                "A salt of a strong base needs the parent acid to determine the pH; supply the acid instead, or note that a strong-acid/strong-base salt is neutral.",
            )
        if len(base["pKb"]) != 1:
            return _err("EUNSUPPORTED_BASE", "Only monoprotic weak bases are supported by saltPH.")
        pka_conj = float(base["pKaConjugate"][0])
        ka_list = [10.0 ** (-pka_conj)]
        core = _solve_system_core(float(concentration), ka_list, 1.0, 0.0, float(concentration), kw_res["kw"])
        steps = [
            _step(
                "Identify the salt of the weak base",
                f"{base.get('name') or 'The weak base'} is protonated in the salt; its conjugate acid has pKa = {_fmt_sci(pka_conj, 3)}.",
                "\\ce{BH+ <=> B + H+}",
            ),
            _step(
                "Set up the charge balance",
                f"The counter-anion contributes {_fmt_sci(concentration, 3)} M of negative charge; solving the mass and charge balance gives [H+] = {_fmt_sci(core['h'], 4)} M.",
                "[\\ce{BH+}] + [\\ce{H+}] = [\\ce{X-}] + [\\ce{OH-}]",
            ),
            _step(
                "Compute pH",
                f"pH = -log10({_fmt_sci(core['h'], 4)}) = {_fmt_ph(core['pH'], decimals)}.",
                f"\\mathrm{{pH}} = {_fmt_ph(core['pH'], decimals)}",
            ),
        ]
        return {
            "ok": True,
            "kind": "salt-of-weak-base",
            "saltType": "conjugate-acid",
            "base": {
                "id": base.get("id"),
                "name": base.get("name"),
                "formula": base.get("formula"),
                "pKb": base["pKb"],
                "pKaConjugate": base["pKaConjugate"],
            },
            "concentration": float(concentration),
            "h": _num(core["h"]),
            "oh": _num(core["oh"]),
            "pH": _num(core["pH"]),
            "pHFormatted": _fmt_ph(core["pH"], decimals),
            "pOH": _num(core["pOH"]),
            "pOHFormatted": _fmt_ph(core["pOH"], decimals),
            "pKw": kw_res["pKw"],
            "kw": kw_res["kw"],
            "fractions": core["fractions"],
            "dominantIndex": core["fractions"].index(max(core["fractions"])),
            "method": "Exact mass and charge balance including water autoionization",
            "assumptions": ["Ideal dilute solution.", "The counter-anion is a spectator."],
            "warnings": [],
            "steps": steps,
        }
    return _err("EINVALID_SALT", "saltPH requires an acid (or pKa) or a weak base (or pKb).")


def amphiprotic_ph(options: Any = None, **kwargs: Any) -> Dict[str, Any]:
    opts = _options(options, kwargs)
    if opts.get("protons_removed") is None:
        opts["protons_removed"] = 1
    return salt_ph(opts)


# ---------------------------------------------------------------------------
# Buffers
# ---------------------------------------------------------------------------

def _resolve_buffer_model(opts: Dict[str, Any], require_concentrations: bool = True) -> Dict[str, Any]:
    if opts.get("base") is not None or opts.get("p_kb") is not None or opts.get("kb") is not None:
        spec = opts.get("base")
        if spec is None:
            spec = {}
            for src, dst in (("name", "name"), ("formula", "formula"), ("id", "id")):
                if src in opts:
                    spec[dst] = opts[src]
            if "p_kb" in opts:
                spec["pKb"] = opts["p_kb"]
            if "kb" in opts:
                spec["kb"] = opts["kb"]
        res = _resolve_base_spec(spec)
        if not res["ok"]:
            return res
        base = res["base"]
        if base["strong"]:
            return _err("EINVALID_BUFFER", "A strong base does not form a buffer; choose a weak base and its conjugate acid.")
        if len(base["pKb"]) != 1:
            return _err("EUNSUPPORTED_BASE", "Only monoprotic weak bases are supported for buffers.")
        cb = opts.get("base_concentration", opts.get("conjugate_base_concentration"))
        ca = opts.get("conjugate_acid_concentration", opts.get("acid_concentration"))
        if require_concentrations:
            e_a = _check_concentration("conjugateAcidConcentration", ca)
            if e_a:
                return e_a
            e_b = _check_concentration("baseConcentration", cb)
            if e_b:
                return e_b
            if float(ca) + float(cb) <= 0:
                return _err("EINVALID_CONCENTRATION", "At least one buffer component must have a positive concentration.")
        else:
            if ca is not None and not _is_non_negative(ca):
                return _err("EINVALID_CONCENTRATION", "conjugateAcidConcentration must not be negative.")
            if cb is not None and not _is_non_negative(cb):
                return _err("EINVALID_CONCENTRATION", "baseConcentration must not be negative.")
        safe_ca = float(ca) if _is_number(ca) else 0.0
        safe_cb = float(cb) if _is_number(cb) else 0.0
        return {
            "ok": True,
            "mode": "base-buffer",
            "pKa": base["pKaConjugate"],
            "pKaIndex": 0,
            "Ka": 10.0 ** (-float(base["pKaConjugate"][0])),
            "zRef": 1.0,
            "total": safe_ca + safe_cb,
            "strongBase": 0.0,
            "strongAcid": safe_ca,
            "acidConcentration": ca,
            "conjugateBaseConcentration": cb,
            "acid": base,
            "component": {
                "acidForm": base.get("conjugateAcid") or f"{base.get('name')} conjugate acid",
                "baseForm": base.get("name"),
            },
        }
    spec = opts.get("acid")
    if spec is None:
        spec = {}
        for src, dst in (("id", "id"), ("name", "name"), ("formula", "formula")):
            if src in opts:
                spec[dst] = opts[src]
        if "p_ka" in opts:
            spec["pKa"] = opts["p_ka"]
        if "ka" in opts:
            spec["ka"] = opts["ka"]
    res = _resolve_acid_spec(spec)
    if not res["ok"]:
        return res
    acid = res["acid"]
    n = len(acid["pKa"])
    k = opts.get("buffer_index", 0)
    if not isinstance(k, int) or k < 0 or k >= n:
        return _err("EINVALID_BUFFER_INDEX", f"bufferIndex must be an integer from 0 to {n - 1}.")
    ca = opts.get("acid_concentration")
    cb = opts.get("conjugate_base_concentration")
    if require_concentrations:
        e_a = _check_concentration("acidConcentration", ca)
        if e_a:
            return e_a
        e_b = _check_concentration("conjugateBaseConcentration", cb)
        if e_b:
            return e_b
        if float(ca) + float(cb) <= 0:
            return _err("EINVALID_CONCENTRATION", "At least one buffer component must have a positive concentration.")
    else:
        if ca is not None and not _is_non_negative(ca):
            return _err("EINVALID_CONCENTRATION", "acidConcentration must not be negative.")
        if cb is not None and not _is_non_negative(cb):
            return _err("EINVALID_CONCENTRATION", "conjugateBaseConcentration must not be negative.")
    safe_ca = float(ca) if _is_number(ca) else 0.0
    safe_cb = float(cb) if _is_number(cb) else 0.0
    ka_list = _pka_to_ka_list(acid["pKa"])
    return {
        "ok": True,
        "mode": "acid-buffer",
        "pKa": acid["pKa"],
        "pKaIndex": k,
        "Ka": None if acid["pKa"][k] is None else ka_list[k],
        "zRef": 0.0,
        "total": safe_ca + safe_cb,
        "strongBase": k * safe_ca + (k + 1) * safe_cb,
        "strongAcid": 0.0,
        "acidConcentration": ca,
        "conjugateBaseConcentration": cb,
        "acid": acid,
        "component": {
            "acidForm": acid.get("name") or "acid",
            "baseForm": acid.get("conjugateBase") or "conjugate base",
        },
    }


def henderson_hasselbalch(options: Any = None, **kwargs: Any) -> Dict[str, Any]:
    opts = _options(options, kwargs)
    pka = opts.get("p_ka")
    ca = opts.get("acid_concentration")
    cb = opts.get("conjugate_base_concentration")
    if not _is_number(pka):
        return _err("EINVALID_PKA", "pKa must be a finite number.")
    e_a = _check_concentration("acidConcentration", ca, allow_zero=False)
    if e_a:
        return e_a
    e_b = _check_concentration("conjugateBaseConcentration", cb, allow_zero=False)
    if e_b:
        return e_b
    decimals = _decimals(opts)
    ratio = float(cb) / float(ca)
    ph = float(pka) + math.log10(ratio)
    steps = [
        _step(
            "Write the Henderson-Hasselbalch equation",
            "pH = pKa + log10([A-]/[HA]).",
            "\\mathrm{pH} = \\mathrm{p}K_a + \\log_{10}\\frac{[\\ce{A-}]}{[\\ce{HA}]}",
        ),
        _step(
            "Insert the buffer ratio",
            f"[A-]/[HA] = {_fmt_sci(cb, 3)}/{_fmt_sci(ca, 3)} = {_fmt_sci(ratio, 4)}; pH = {_fmt_sci(pka, 4)} + log10({_fmt_sci(ratio, 4)}) = {_fmt_ph(ph, decimals)}.",
            f"\\mathrm{{pH}} = {_fmt_sci(pka, 4)} + \\log_{{10}}({_fmt_sci(ratio, 4)}) = {_fmt_ph(ph, decimals)}",
        ),
    ]
    return {
        "ok": True,
        "kind": "henderson-hasselbalch",
        "pH": _num(ph),
        "pHFormatted": _fmt_ph(ph, decimals),
        "pKa": float(pka),
        "ratio": _num(ratio),
        "acidConcentration": float(ca),
        "conjugateBaseConcentration": float(cb),
        "method": "Henderson-Hasselbalch approximation",
        "assumptions": [
            "Approximation: ignores water autoionization and changes in dissociation of the buffer components.",
            "Most accurate when 0.1 <= [A-]/[HA] <= 10 and concentrations are well above Ka and Kw.",
        ],
        "warnings": [],
        "steps": steps,
    }


def buffer_ratio(options: Any = None, **kwargs: Any) -> Dict[str, Any]:
    opts = _options(options, kwargs)
    pka = opts.get("p_ka")
    ph = opts.get("p_h")
    if not _is_number(pka):
        return _err("EINVALID_PKA", "pKa must be a finite number.")
    if not _is_number(ph):
        return _err("EINVALID_PH", "pH must be a finite number.")
    decimals = _decimals(opts)
    ratio = 10.0 ** (float(ph) - float(pka))
    return {
        "ok": True,
        "kind": "buffer-ratio",
        "pH": _num(ph),
        "pHFormatted": _fmt_ph(ph, decimals),
        "pKa": float(pka),
        "ratio": _num(ratio),
        "ratioFormatted": _fmt_sci(ratio, 4),
        "method": "Henderson-Hasselbalch ratio [A-]/[HA] = 10^(pH - pKa)",
        "assumptions": ["Henderson-Hasselbalch approximation."],
        "warnings": [],
        "steps": [
            _step(
                "Rearrange Henderson-Hasselbalch for the concentration ratio",
                f"[A-]/[HA] = 10^(pH - pKa) = 10^({_fmt_sci(ph, 4)} - {_fmt_sci(pka, 4)}) = {_fmt_sci(ratio, 4)}.",
                f"\\frac{{[\\ce{{A-}}]}}{{[\\ce{{HA}}]}} = 10^{{\\mathrm{{pH}}-\\mathrm{{p}}K_a}} = {_fmt_sci(ratio, 4)}",
            ),
        ],
    }


def buffer_ph(options: Any = None, **kwargs: Any) -> Dict[str, Any]:
    opts = _options(options, kwargs)
    model = _resolve_buffer_model(opts)
    if not model["ok"]:
        return model
    kw_res = _resolve_kw_options(opts)
    if not kw_res["ok"]:
        return kw_res
    decimals = _decimals(opts)
    ca = float(model["acidConcentration"])
    cb = float(model["conjugateBaseConcentration"])
    pka = model["pKa"][model["pKaIndex"]]
    if pka is None:
        return _err(
            "INVALID_BUFFER",
            "The selected acid form is a strong acid; choose a buffer pair with a finite pKa (for example bufferIndex 1 for HSO4-/SO4^2-).",
        )
    ka_list = _pka_to_ka_list(model["pKa"])
    core = _solve_system_core(model["total"], ka_list, model["zRef"], model["strongBase"], model["strongAcid"], kw_res["kw"])
    warnings: List[str] = []
    hh = None
    if ca > 0 and cb > 0:
        ratio = cb / ca
        ph_hh = float(pka) + math.log10(ratio)
        hh = {
            "pH": _num(ph_hh),
            "pHFormatted": _fmt_ph(ph_hh, decimals),
            "ratio": _num(ratio),
            "differenceFromExact": _num(core["pH"] - ph_hh),
            "method": "Henderson-Hasselbalch approximation",
        }
        if abs(core["pH"] - ph_hh) > 0.05:
            warnings.append(
                f"Henderson-Hasselbalch differs from the exact charge balance by {abs(core['pH'] - ph_hh):.3f} pH units; the exact value is reported."
            )
        if ratio > 10 or ratio < 0.1:
            warnings.append("Buffer ratio lies outside 0.1-10; buffer capacity is low near this composition.")
    else:
        warnings.append("One buffer component is zero; the solution is not a buffer and Henderson-Hasselbalch is undefined.")
    if ca + cb < 1e-5:
        warnings.append("Total buffer concentration is very low; water autoionization affects the pH.")
    variance = max(0.0, core["secondMoment"] - core["avgDeprotonation"] * core["avgDeprotonation"])
    beta = LN10 * (core["h"] + kw_res["kw"] / core["h"] + model["total"] * variance)
    steps = [
        _step(
            "Identify the buffer pair",
            f"{model['component']['acidForm']} / {model['component']['baseForm']} with pKa = {_fmt_sci(pka, 4)} and concentrations {_fmt_sci(ca, 3)} M and {_fmt_sci(cb, 3)} M.",
            f"\\mathrm{{p}}K_a = {_fmt_sci(pka, 4)}",
        ),
        _step(
            "Henderson-Hasselbalch estimate",
            f"pH = pKa + log10([A-]/[HA]) = {_fmt_sci(pka, 4)} + log10({_fmt_sci(cb, 3)}/{_fmt_sci(ca, 3)}) = {_fmt_ph(hh['pH'], decimals)}." if hh else "Henderson-Hasselbalch is undefined because one buffer component is absent.",
            f"\\mathrm{{pH}} = {_fmt_ph(hh['pH'], decimals)}" if hh else None,
        ),
        _step(
            "Exact mass and charge balance",
            f"Solving all acid-base equilibria with water autoionization gives [H+] = {_fmt_sci(core['h'], 4)} M and pH = {_fmt_ph(core['pH'], decimals)}.",
            f"\\mathrm{{pH}}_{{\\text{{exact}}}} = {_fmt_ph(core['pH'], decimals)}",
        ),
        _step(
            "Buffer capacity",
            f"beta = ln(10)([H+] + Kw/[H+] + C_total*Var(i)) = {_fmt_sci(beta, 3)} mol/(L pH).",
            f"\\beta = {_fmt_sci(beta, 3)}\\ \\mathrm{{mol\\,L^{{-1}}\\,pH^{{-1}}}}",
        ),
    ]
    return {
        "ok": True,
        "kind": "buffer",
        "mode": model["mode"],
        "pH": _num(core["pH"]),
        "pHFormatted": _fmt_ph(core["pH"], decimals),
        "pOH": _num(core["pOH"]),
        "pOHFormatted": _fmt_ph(core["pOH"], decimals),
        "h": _num(core["h"]),
        "oh": _num(core["oh"]),
        "pKw": kw_res["pKw"],
        "kw": kw_res["kw"],
        "pKa": pka,
        "pKaIndex": model["pKaIndex"],
        "acidConcentration": ca,
        "conjugateBaseConcentration": cb,
        "totalConcentration": model["total"],
        "components": model["component"],
        "hendersonHasselbalch": hh,
        "bufferCapacity": _num(beta),
        "fractions": core["fractions"],
        "dominantIndex": core["fractions"].index(max(core["fractions"])),
        "method": "Exact mass and charge balance including water autoionization",
        "assumptions": ["Ideal dilute solution.", "Tabulated pKa values apply at the stated temperature."],
        "warnings": warnings,
        "steps": steps,
    }


def buffer_capacity(options: Any = None, **kwargs: Any) -> Dict[str, Any]:
    opts = _options(options, kwargs)
    model = _resolve_buffer_model(opts)
    if not model["ok"]:
        return model
    kw_res = _resolve_kw_options(opts)
    if not kw_res["ok"]:
        return kw_res
    decimals = _decimals(opts)
    ka_list = _pka_to_ka_list(model["pKa"])
    if opts.get("p_h") is not None:
        if not _is_number(opts.get("p_h")):
            return _err("EINVALID_PH", "pH must be a finite number.")
        ph = float(opts["p_h"])
        h = 10.0 ** (-ph)
    else:
        core = _solve_system_core(model["total"], ka_list, model["zRef"], model["strongBase"], model["strongAcid"], kw_res["kw"])
        h = core["h"]
        ph = core["pH"]
    fr = _acid_fractions_from_log_h(math.log10(h), [math.log10(k) for k in ka_list])
    variance = max(0.0, fr["secondMoment"] - fr["avgDeprotonation"] * fr["avgDeprotonation"])
    beta = LN10 * (h + kw_res["kw"] / h + model["total"] * variance)
    return {
        "ok": True,
        "kind": "buffer-capacity",
        "beta": _num(beta),
        "betaFormatted": _fmt_sci(beta, 3),
        "pH": _num(ph),
        "pHFormatted": _fmt_ph(ph, decimals),
        "totalConcentration": model["total"],
        "pKa": model["pKa"],
        "pKaIndex": model["pKaIndex"],
        "method": "beta = ln(10)([H+] + Kw/[H+] + C_total*Var(i))",
        "assumptions": ["Ideal dilute solution.", "Buffer capacity in mol/(L pH unit)."],
        "warnings": [],
        "steps": [
            _step(
                "Compute the buffer capacity",
                f"At pH {_fmt_ph(ph, decimals)}, beta = ln(10)*([H+] + Kw/[H+] + C_total*Var(i)) = {_fmt_sci(beta, 3)} mol/(L pH).",
                f"\\beta = {_fmt_sci(beta, 3)}\\ \\mathrm{{mol\\,L^{{-1}}\\,pH^{{-1}}}}",
            ),
        ],
    }


def prepare_buffer(options: Any = None, **kwargs: Any) -> Dict[str, Any]:
    opts = _options(options, kwargs)
    model = _resolve_buffer_model(opts, require_concentrations=False)
    if not model["ok"]:
        return model
    kw_res = _resolve_kw_options(opts)
    if not kw_res["ok"]:
        return kw_res
    decimals = _decimals(opts)
    target_ph = opts.get("target_ph")
    total_concentration = opts.get("total_concentration")
    if not _is_number(target_ph):
        return _err("EINVALID_PH", "targetPH must be a finite number.")
    e_t = _check_concentration("totalConcentration", total_concentration, allow_zero=False)
    if e_t:
        return e_t
    pka = model["pKa"][model["pKaIndex"]]
    if pka is None:
        return _err("INVALID_BUFFER", "Cannot prepare a buffer from a strong acid form; choose a finite pKa.")
    ka_list = _pka_to_ka_list(model["pKa"])
    total = float(total_concentration)
    target_ph = float(target_ph)
    ratio = 10.0 ** (target_ph - float(pka))
    f_hh = ratio / (1.0 + ratio)
    warnings: List[str] = []
    if abs(target_ph - float(pka)) > 2:
        warnings.append("Target pH is more than 2 units from pKa; the buffer capacity is low and small errors change the pH strongly.")
    exact_desired = opts.get("exact", True) is not False

    def ph_for_fraction(f: float) -> float:
        cb = total * f
        ca = total * (1.0 - f)
        strong_base = 0.0
        strong_acid = 0.0
        if model["mode"] == "base-buffer":
            strong_acid = ca
        else:
            strong_base = model["pKaIndex"] * ca + (model["pKaIndex"] + 1) * cb
        core = _solve_system_core(total, ka_list, model["zRef"], strong_base, strong_acid, kw_res["kw"])
        return core["pH"]

    f = f_hh
    exact_converged = False
    if exact_desired:
        lo = 1e-12
        hi = 1.0 - 1e-12
        ph_lo = ph_for_fraction(lo)
        ph_hi = ph_for_fraction(hi)
        if ph_lo < target_ph < ph_hi:
            for _ in range(160):
                mid = 0.5 * (lo + hi)
                if mid == lo or mid == hi:
                    break
                if ph_for_fraction(mid) < target_ph:
                    lo = mid
                else:
                    hi = mid
                if hi - lo < 1e-14:
                    break
            f = 0.5 * (lo + hi)
            exact_converged = True
        else:
            warnings.append(
                "Target pH is outside the range reachable by this buffer pair at the stated concentration; the Henderson-Hasselbalch composition is returned."
            )
    cb = total * f
    ca = total * (1.0 - f)
    achieved_ph = ph_for_fraction(f)
    if exact_desired and abs(achieved_ph - target_ph) > 0.01:
        warnings.append(f"Exact refinement reached pH {_fmt_ph(achieved_ph, decimals)} instead of {_fmt_ph(target_ph, decimals)}.")
    steps = [
        _step(
            "Calculate the Henderson-Hasselbalch ratio",
            f"[A-]/[HA] = 10^(pH - pKa) = 10^({_fmt_sci(target_ph, 4)} - {_fmt_sci(pka, 4)}) = {_fmt_sci(ratio, 4)}.",
            f"\\frac{{[\\ce{{A-}}]}}{{[\\ce{{HA}}]}} = 10^{{\\mathrm{{pH}}-\\mathrm{{p}}K_a}} = {_fmt_sci(ratio, 4)}",
        ),
        _step(
            "Split the total buffer concentration",
            f"With C_total = {_fmt_sci(total, 4)} M, [HA] = C_total/(1 + ratio) = {_fmt_sci(total / (1.0 + ratio), 4)} M and [A-] = C_total*ratio/(1 + ratio) = {_fmt_sci((total * ratio) / (1.0 + ratio), 4)} M.",
            "C_{\\ce{HA}} = \\frac{C_{\\text{tot}}}{1+r},\\quad C_{\\ce{A-}} = \\frac{C_{\\text{tot}}\\,r}{1+r}",
        ),
    ]
    if exact_desired:
        steps.append(_step(
            "Refine with the exact charge balance",
            f"Adjusting the ratio to include water autoionization and dissociation gives [HA] = {_fmt_sci(ca, 4)} M, [A-] = {_fmt_sci(cb, 4)} M and pH = {_fmt_ph(achieved_ph, decimals)}."
            if exact_converged
            else f"Exact refinement was not reachable; the Henderson-Hasselbalch composition gives pH = {_fmt_ph(achieved_ph, decimals)}.",
            f"\\mathrm{{pH}} = {_fmt_ph(achieved_ph, decimals)}",
        ))
    result: Dict[str, Any] = {
        "ok": True,
        "kind": "prepare-buffer",
        "mode": model["mode"],
        "targetPH": _num(target_ph),
        "targetPHFormatted": _fmt_ph(target_ph, decimals),
        "pH": _num(achieved_ph),
        "pHFormatted": _fmt_ph(achieved_ph, decimals),
        "pKa": pka,
        "pKaIndex": model["pKaIndex"],
        "totalConcentration": total,
        "acidConcentration": _num(ca),
        "conjugateBaseConcentration": _num(cb),
        "ratio": _num(cb / ca),
        "fractionBase": _num(f),
        "exactRefined": exact_converged,
        "components": model["component"],
        "method": "Exact charge-balance refinement of Henderson-Hasselbalch composition" if exact_converged else "Henderson-Hasselbalch composition",
        "assumptions": ["Ideal dilute solution.", "Total buffer concentration held fixed during refinement."],
        "warnings": warnings,
        "steps": steps,
    }
    if model["mode"] == "base-buffer":
        result["baseConcentration"] = _num(cb)
        result["conjugateAcidConcentration"] = _num(ca)
    return result


# ---------------------------------------------------------------------------
# Mixing and dilution
# ---------------------------------------------------------------------------

def _volume_factor(unit: Any) -> Dict[str, Any]:
    if unit is None:
        return {"ok": True, "factor": 1e-3}
    u = str(unit).strip().lower()
    if u in ("ml", "millilitre", "milliliter", "cm3"):
        return {"ok": True, "factor": 1e-3}
    if u in ("l", "litre", "liter", "dm3"):
        return {"ok": True, "factor": 1.0}
    return _err("EINVALID_UNIT", f"Unsupported volume unit: {unit}. Use mL or L.")


def _strong_neutralization_ph(acid_conc: float, base_conc: float, kw: float) -> Dict[str, Any]:
    net = acid_conc - base_conc
    scale = max(acid_conc, base_conc, 1e-12)
    if abs(net) <= 1e-15 * scale:
        h = math.sqrt(kw)
        oh = math.sqrt(kw)
        return {"h": h, "oh": oh, "pH": -math.log10(h), "pOH": -math.log10(oh), "neutral": True}
    if net > 0:
        h = (net + math.sqrt(net * net + 4.0 * kw)) / 2.0
        oh = kw / h
        return {"h": h, "oh": oh, "pH": -math.log10(h), "pOH": -math.log10(oh), "neutral": False}
    c = -net
    oh = (c + math.sqrt(c * c + 4.0 * kw)) / 2.0
    h = kw / oh
    return {"h": h, "oh": oh, "pH": -math.log10(h), "pOH": -math.log10(oh), "neutral": False}


def mix_acid_with_strong_base(options: Any = None, **kwargs: Any) -> Dict[str, Any]:
    opts = _options(options, kwargs)
    res = _resolve_acid_spec(opts.get("acid"))
    if not res["ok"]:
        return res
    acid = res["acid"]
    e_ac = _check_concentration("acidConcentration", opts.get("acid_concentration"))
    if e_ac:
        return e_ac
    e_bc = _check_concentration("baseConcentration", opts.get("base_concentration"))
    if e_bc:
        return e_bc
    e_av = _check_volume("acidVolumeML", opts.get("acid_volume_ml"))
    if e_av:
        return e_av
    e_bv = _check_volume("baseVolumeML", opts.get("base_volume_ml"))
    if e_bv:
        return e_bv
    vf = _volume_factor(opts.get("volume_unit"))
    if not vf["ok"]:
        return vf
    oh_count = opts.get("oh_count", 1)
    if not _is_positive(oh_count):
        return _err("EINVALID_STOICHIOMETRY", "ohCount must be a positive number.")
    kw_res = _resolve_kw_options(opts)
    if not kw_res["ok"]:
        return kw_res
    decimals = _decimals(opts)
    va = float(opts["acid_volume_ml"]) * vf["factor"]
    vb = float(opts["base_volume_ml"]) * vf["factor"]
    vtot = va + vb
    if vtot <= 0:
        return _err("EINVALID_VOLUME", "The total volume must be positive.")
    n_acid = float(opts["acid_concentration"]) * va
    n_oh = float(opts["base_concentration"]) * vb * float(oh_count)
    c_t = n_acid / vtot
    p = n_oh / vtot
    ka_list = _pka_to_ka_list(acid["pKa"])
    core = _solve_system_core(c_t, ka_list, 0.0, p, 0.0, kw_res["kw"])
    protons = len(acid["pKa"])
    eq_per_mole = n_oh / n_acid if n_acid > 0 else float("inf")
    r = eq_per_mole / protons
    near_eq = any(abs(eq_per_mole - k) < 1e-7 for k in range(1, protons + 1))
    region = "initial" if n_oh == 0 else ("equivalence" if near_eq else ("acid-excess" if eq_per_mole < protons else "base-excess"))
    steps = [
        _step(
            "Calculate the amount of acid and base",
            f"n(acid) = {_fmt_sci(opts['acid_concentration'], 3)} M x {_fmt_sci(opts['acid_volume_ml'], 4)} {opts.get('volume_unit') or 'mL'} = {_fmt_sci(n_acid, 4)} mol; n(OH-) = {_fmt_sci(opts['base_concentration'], 3)} M x {_fmt_sci(opts['base_volume_ml'], 4)} {opts.get('volume_unit') or 'mL'} x {oh_count} = {_fmt_sci(n_oh, 4)} mol.",
            f"n_{{\\text{{acid}}}}={_fmt_sci(n_acid, 4)}\\ \\mathrm{{mol}},\\quad n_{{\\ce{{OH-}}}}={_fmt_sci(n_oh, 4)}\\ \\mathrm{{mol}}",
        ),
        _step(
            "Find the concentrations after mixing",
            f"Total volume = {_fmt_sci(vtot * 1000, 5)} mL. Analytical acid = {_fmt_sci(c_t, 4)} M; strong-base equivalents = {_fmt_sci(p, 4)} M.",
            f"C_{{\\text{{acid}}}}={_fmt_sci(c_t, 4)}\\ \\mathrm{{M}},\\quad C_{{\\ce{{OH-}}}}={_fmt_sci(p, 4)}\\ \\mathrm{{M}}",
        ),
        _step(
            "Solve the equilibrium",
            f"The exact mass and charge balance gives [H+] = {_fmt_sci(core['h'], 4)} M and pH = {_fmt_ph(core['pH'], decimals)}.",
            f"\\mathrm{{pH}} = {_fmt_ph(core['pH'], decimals)}",
        ),
    ]
    return {
        "ok": True,
        "kind": "mixture-acid-base",
        "region": region,
        "acid": {"id": acid.get("id"), "name": acid.get("name"), "formula": acid.get("formula"), "pKa": acid["pKa"]},
        "base": {"ohCount": oh_count},
        "molesAcid": _num(n_acid),
        "molesOH": _num(n_oh),
        "totalVolumeML": _num(vtot * 1000),
        "totalVolumeL": _num(vtot),
        "analyticalAcid": _num(c_t),
        "analyticalBase": _num(p),
        "equivalents": _num(r),
        "equivalentsPerMole": _num(eq_per_mole),
        "h": _num(core["h"]),
        "oh": _num(core["oh"]),
        "pH": _num(core["pH"]),
        "pHFormatted": _fmt_ph(core["pH"], decimals),
        "pOH": _num(core["pOH"]),
        "pOHFormatted": _fmt_ph(core["pOH"], decimals),
        "pKw": kw_res["pKw"],
        "kw": kw_res["kw"],
        "fractions": core["fractions"],
        "method": "Exact mass and charge balance after mixing",
        "assumptions": ["Ideal dilute solution.", "Volumes are additive."],
        "warnings": [],
        "steps": steps,
    }


def mix_strong_acid_base(options: Any = None, **kwargs: Any) -> Dict[str, Any]:
    opts = _options(options, kwargs)
    acid_protons = opts.get("acid_protons", 1)
    if not _is_positive(acid_protons):
        return _err("EINVALID_STOICHIOMETRY", "acidProtons must be a positive number.")
    if float(acid_protons) != 1.0:
        return _mix_strong_acid_base_raw(opts, float(acid_protons))
    r = mix_acid_with_strong_base(
        acid={"pKa": [None], "name": "strong acid", "formula": opts.get("formula")},
        acid_concentration=opts.get("acid_concentration"),
        acid_volume_ml=opts.get("acid_volume_ml"),
        base_concentration=opts.get("base_concentration"),
        base_volume_ml=opts.get("base_volume_ml"),
        oh_count=opts.get("base_oh_count", 1),
        volume_unit=opts.get("volume_unit"),
        kw=opts.get("kw"),
        temperature_c=opts.get("temperature_c"),
        temperature_k=opts.get("temperature_k"),
        decimals=opts.get("decimals"),
    )
    if not r["ok"]:
        return r
    r = dict(r)
    r["kind"] = "mixture-strong-acid-base"
    return r


def _mix_strong_acid_base_raw(opts: Dict[str, Any], acid_protons: float) -> Dict[str, Any]:
    e_ac = _check_concentration("acidConcentration", opts.get("acid_concentration"))
    if e_ac:
        return e_ac
    e_bc = _check_concentration("baseConcentration", opts.get("base_concentration"))
    if e_bc:
        return e_bc
    e_av = _check_volume("acidVolumeML", opts.get("acid_volume_ml"))
    if e_av:
        return e_av
    e_bv = _check_volume("baseVolumeML", opts.get("base_volume_ml"))
    if e_bv:
        return e_bv
    vf = _volume_factor(opts.get("volume_unit"))
    if not vf["ok"]:
        return vf
    oh_count = opts.get("base_oh_count", 1)
    if not _is_positive(oh_count):
        return _err("EINVALID_STOICHIOMETRY", "baseOhCount must be a positive number.")
    kw_res = _resolve_kw_options(opts)
    if not kw_res["ok"]:
        return kw_res
    decimals = _decimals(opts)
    va = float(opts["acid_volume_ml"]) * vf["factor"]
    vb = float(opts["base_volume_ml"]) * vf["factor"]
    vtot = va + vb
    if vtot <= 0:
        return _err("EINVALID_VOLUME", "The total volume must be positive.")
    n_h = float(opts["acid_concentration"]) * va * acid_protons
    n_oh = float(opts["base_concentration"]) * vb * float(oh_count)
    s = _strong_neutralization_ph(n_h / vtot, n_oh / vtot, kw_res["kw"])
    r = n_oh / n_h if n_h > 0 else float("inf")
    region = "initial" if n_oh == 0 else ("equivalence" if abs(r - 1.0) < 1e-7 else ("acid-excess" if r < 1 else "base-excess"))
    return {
        "ok": True,
        "kind": "mixture-strong-acid-base",
        "region": region,
        "molesH": _num(n_h),
        "molesOH": _num(n_oh),
        "totalVolumeML": _num(vtot * 1000),
        "totalVolumeL": _num(vtot),
        "equivalents": _num(r),
        "h": _num(s["h"]),
        "oh": _num(s["oh"]),
        "pH": _num(s["pH"]),
        "pHFormatted": _fmt_ph(s["pH"], decimals),
        "pOH": _num(s["pOH"]),
        "pOHFormatted": _fmt_ph(s["pOH"], decimals),
        "pKw": kw_res["pKw"],
        "kw": kw_res["kw"],
        "method": "Exact strong acid-strong base neutralisation including water autoionization",
        "assumptions": ["Strong acid and strong base are completely dissociated.", "Volumes are additive."],
        "warnings": [],
        "steps": [
            _step(
                "Calculate the neutralising equivalents",
                f"n(H+) = {_fmt_sci(n_h, 4)} mol; n(OH-) = {_fmt_sci(n_oh, 4)} mol.",
                f"n_{{\\ce{{H+}}}}={_fmt_sci(n_h, 4)}\\ \\mathrm{{mol}},\\quad n_{{\\ce{{OH-}}}}={_fmt_sci(n_oh, 4)}\\ \\mathrm{{mol}}",
            ),
            _step(
                "Find the excess concentration",
                f"After mixing in {_fmt_sci(vtot, 5)} L, the net excess is {_fmt_sci(abs(n_h - n_oh), 4)} mol, giving [H+] = {_fmt_sci(s['h'], 4)} M and [OH-] = {_fmt_sci(s['oh'], 4)} M.",
                f"[\\ce{{H+}}]={_fmt_sci(s['h'], 4)}\\ \\mathrm{{M}}",
            ),
            _step(
                "Compute pH",
                f"pH = {_fmt_ph(s['pH'], decimals)}; pOH = {_fmt_ph(s['pOH'], decimals)}.",
                f"\\mathrm{{pH}} = {_fmt_ph(s['pH'], decimals)}",
            ),
        ],
    }


def mix_base_with_strong_acid(options: Any = None, **kwargs: Any) -> Dict[str, Any]:
    opts = _options(options, kwargs)
    res = _resolve_base_spec(opts.get("base"))
    if not res["ok"]:
        return res
    base = res["base"]
    e_bc = _check_concentration("baseConcentration", opts.get("base_concentration"))
    if e_bc:
        return e_bc
    e_ac = _check_concentration("acidConcentration", opts.get("acid_concentration"))
    if e_ac:
        return e_ac
    e_bv = _check_volume("baseVolumeML", opts.get("base_volume_ml"))
    if e_bv:
        return e_bv
    e_av = _check_volume("acidVolumeML", opts.get("acid_volume_ml"))
    if e_av:
        return e_av
    vf = _volume_factor(opts.get("volume_unit"))
    if not vf["ok"]:
        return vf
    protons = opts.get("protons", 1)
    if not _is_positive(protons):
        return _err("EINVALID_STOICHIOMETRY", "protons must be a positive number.")
    kw_res = _resolve_kw_options(opts)
    if not kw_res["ok"]:
        return kw_res
    decimals = _decimals(opts)
    va = float(opts["acid_volume_ml"]) * vf["factor"]
    vb = float(opts["base_volume_ml"]) * vf["factor"]
    vtot = va + vb
    if vtot <= 0:
        return _err("EINVALID_VOLUME", "The total volume must be positive.")
    n_base = float(opts["base_concentration"]) * vb
    n_h = float(opts["acid_concentration"]) * va * float(protons)

    if base["strong"]:
        oh_count = opts.get("oh_count", base.get("basicSites") or 1)
        n_oh = n_base * float(oh_count)
        s = _strong_neutralization_ph(n_h / vtot, n_oh / vtot, kw_res["kw"])
        r = n_h / n_oh if n_oh > 0 else float("inf")
        region = "initial" if n_h == 0 else ("equivalence" if abs(r - 1.0) < 1e-7 else ("base-excess" if r < 1 else "acid-excess"))
        return {
            "ok": True,
            "kind": "mixture-base-strong-acid",
            "region": region,
            "base": {"id": base.get("id"), "name": base.get("name"), "formula": base.get("formula"), "pKb": base["pKb"], "strong": True},
            "molesOH": _num(n_oh),
            "molesH": _num(n_h),
            "totalVolumeML": _num(vtot * 1000),
            "equivalents": _num(r),
            "h": _num(s["h"]),
            "oh": _num(s["oh"]),
            "pH": _num(s["pH"]),
            "pHFormatted": _fmt_ph(s["pH"], decimals),
            "pOH": _num(s["pOH"]),
            "pOHFormatted": _fmt_ph(s["pOH"], decimals),
            "pKw": kw_res["pKw"],
            "kw": kw_res["kw"],
            "method": "Exact strong acid-strong base neutralisation including water autoionization",
            "assumptions": ["Strong base is completely dissociated.", "Volumes are additive."],
            "warnings": [],
            "steps": [
                _step("Calculate the neutralising equivalents", f"n(OH-) = {_fmt_sci(n_oh, 4)} mol; n(H+) = {_fmt_sci(n_h, 4)} mol."),
                _step("Compute pH", f"pH = {_fmt_ph(s['pH'], decimals)}; pOH = {_fmt_ph(s['pOH'], decimals)}.", f"\\mathrm{{pH}} = {_fmt_ph(s['pH'], decimals)}"),
            ],
        }
    if len(base["pKb"]) != 1:
        return _err("EUNSUPPORTED_BASE", "Only monoprotic weak bases are supported by mixBaseWithStrongAcid.")
    pka_conj = float(base["pKaConjugate"][0])
    ka_list = [10.0 ** (-pka_conj)]
    c_t = n_base / vtot
    n_conc = n_h / vtot
    core = _solve_system_core(c_t, ka_list, 1.0, 0.0, n_conc, kw_res["kw"])
    sites = base.get("basicSites") or 1
    eq_per_mole = n_h / n_base if n_base > 0 else float("inf")
    r = eq_per_mole / sites
    near_eq = any(abs(eq_per_mole - k) < 1e-7 for k in range(1, sites + 1))
    region = "initial" if n_h == 0 else ("equivalence" if near_eq else ("base-excess" if eq_per_mole < sites else "acid-excess"))
    steps = [
        _step(
            "Calculate the amount of base and acid",
            f"n(base) = {_fmt_sci(opts['base_concentration'], 3)} M x {_fmt_sci(opts['base_volume_ml'], 4)} = {_fmt_sci(n_base, 4)} mol; n(H+) = {_fmt_sci(n_h, 4)} mol.",
            f"n_{{\\text{{base}}}}={_fmt_sci(n_base, 4)}\\ \\mathrm{{mol}},\\quad n_{{\\ce{{H+}}}}={_fmt_sci(n_h, 4)}\\ \\mathrm{{mol}}",
        ),
        _step(
            "Find the analytical concentrations after mixing",
            f"Total volume = {_fmt_sci(vtot * 1000, 5)} mL. Analytical base = {_fmt_sci(c_t, 4)} M; strong acid = {_fmt_sci(n_conc, 4)} M.",
            f"C_{{\\text{{base}}}}={_fmt_sci(c_t, 4)}\\ \\mathrm{{M}},\\quad C_{{\\ce{{H+}}}}={_fmt_sci(n_conc, 4)}\\ \\mathrm{{M}}",
        ),
        _step(
            "Solve the equilibrium",
            f"The conjugate acid has pKa = {_fmt_sci(pka_conj, 4)}; exact mass and charge balance gives [H+] = {_fmt_sci(core['h'], 4)} M and pH = {_fmt_ph(core['pH'], decimals)}.",
            f"\\mathrm{{pH}} = {_fmt_ph(core['pH'], decimals)}",
        ),
    ]
    return {
        "ok": True,
        "kind": "mixture-base-strong-acid",
        "region": region,
        "base": {
            "id": base.get("id"),
            "name": base.get("name"),
            "formula": base.get("formula"),
            "pKb": base["pKb"],
            "pKaConjugate": base["pKaConjugate"],
        },
        "molesBase": _num(n_base),
        "molesH": _num(n_h),
        "totalVolumeML": _num(vtot * 1000),
        "totalVolumeL": _num(vtot),
        "analyticalBase": _num(c_t),
        "analyticalAcid": _num(n_conc),
        "equivalents": _num(r),
        "equivalentsPerMole": _num(eq_per_mole),
        "h": _num(core["h"]),
        "oh": _num(core["oh"]),
        "pH": _num(core["pH"]),
        "pHFormatted": _fmt_ph(core["pH"], decimals),
        "pOH": _num(core["pOH"]),
        "pOHFormatted": _fmt_ph(core["pOH"], decimals),
        "pKw": kw_res["pKw"],
        "kw": kw_res["kw"],
        "fractions": core["fractions"],
        "method": "Exact mass and charge balance after mixing",
        "assumptions": ["Ideal dilute solution.", "Volumes are additive."],
        "warnings": [],
        "steps": steps,
    }


def _solve_solution_spec(solution: Any, kw: float, opts: Dict[str, Any]) -> Dict[str, Any]:
    if not isinstance(solution, dict):
        return _err("INVALID_SOLUTION", "solution must be an object describing the solution.")
    sol = _normalise_keys(solution)
    decimals = _decimals(opts)
    if sol.get("kind") == "strong-acid":
        if sol.get("p_h") is not None:
            if not _is_number(sol.get("p_h")):
                return _err("EINVALID_PH", "pH must be a finite number.")
            h = 10.0 ** (-float(sol["p_h"]))
            protons = sol.get("protons", 1)
            c = (h - kw / h) / float(protons)
            if not (c > 0):
                return _err("EINVALID_PH", "The stated pH is at or above neutral and cannot describe a strong-acid solution.")
            r = dict(strong_acid_ph(concentration=c, protons=protons, kw=kw, decimals=decimals))
            r["inferredConcentration"] = _num(c)
            return r
        return strong_acid_ph(concentration=sol.get("concentration"), protons=sol.get("protons", 1), kw=kw, decimals=decimals)
    if sol.get("kind") == "strong-base":
        if sol.get("p_h") is not None:
            if not _is_number(sol.get("p_h")):
                return _err("EINVALID_PH", "pH must be a finite number.")
            pkw = -math.log10(kw)
            oh = 10.0 ** (-(pkw - float(sol["p_h"])))
            oh_count = sol.get("oh_count", 1)
            c = (oh - kw / oh) / float(oh_count)
            if not (c > 0):
                return _err("EINVALID_PH", "The stated pH is at or below neutral and cannot describe a strong-base solution.")
            r = dict(strong_base_ph(concentration=c, oh_count=oh_count, kw=kw, decimals=decimals))
            r["inferredConcentration"] = _num(c)
            return r
        return strong_base_ph(concentration=sol.get("concentration"), oh_count=sol.get("oh_count", 1), kw=kw, decimals=decimals)
    if sol.get("acid") is not None or "p_ka" in sol or "ka" in sol:
        if sol.get("p_h") is not None:
            if not _is_number(sol.get("p_h")):
                return _err("EINVALID_PH", "pH must be a finite number.")
            if sol.get("acid") is not None:
                spec = sol["acid"]
            else:
                spec = {}
                if "p_ka" in sol:
                    spec["pKa"] = sol["p_ka"]
                if "ka" in sol:
                    spec["ka"] = sol["ka"]
            res = _resolve_acid_spec(spec)
            if not res["ok"]:
                return res
            acid = res["acid"]
            ka_list = _pka_to_ka_list(acid["pKa"])
            target = float(sol["p_h"])

            def ph_at(c: float) -> float:
                return _solve_system_core(c, ka_list, 0.0, 0.0, 0.0, kw)["pH"]

            lo, hi = -16.0, 5.0
            flo, fhi = ph_at(10.0 ** lo), ph_at(10.0 ** hi)
            if not (fhi <= target <= flo):
                return _err("EINVALID_PH", "The target pH is outside the range reachable by this acid up to 1e5 M.")
            for _ in range(160):
                mid = 0.5 * (lo + hi)
                if mid == lo or mid == hi:
                    break
                if ph_at(10.0 ** mid) > target:
                    lo = mid
                else:
                    hi = mid
                if hi - lo < 1e-14:
                    break
            c = 10.0 ** (0.5 * (lo + hi))
            r = dict(acid_ph(acid=acid, concentration=c, kw=kw, decimals=decimals))
            r["inferredConcentration"] = _num(c)
            return r
        if sol.get("acid") is not None:
            spec = sol["acid"]
        else:
            spec = {}
            if "p_ka" in sol:
                spec["pKa"] = sol["p_ka"]
            if "ka" in sol:
                spec["ka"] = sol["ka"]
        return acid_ph(acid=spec, concentration=sol.get("concentration"), z_ref=sol.get("z_ref", 0), kw=kw, decimals=decimals)
    if sol.get("base") is not None or "p_kb" in sol or "kb" in sol:
        if sol.get("p_h") is not None:
            if not _is_number(sol.get("p_h")):
                return _err("EINVALID_PH", "pH must be a finite number.")
            if sol.get("base") is not None:
                spec = sol["base"]
            else:
                spec = {}
                if "p_kb" in sol:
                    spec["pKb"] = sol["p_kb"]
                if "kb" in sol:
                    spec["kb"] = sol["kb"]
            res = _resolve_base_spec(spec)
            if not res["ok"]:
                return res
            base = res["base"]
            if base["strong"]:
                return _solve_solution_spec({"kind": "strong-base", "pH": sol["p_h"], "ohCount": base.get("basicSites") or 1}, kw, opts)
            pka_conj = float(base["pKaConjugate"][0])
            ka_list = [10.0 ** (-pka_conj)]
            target = float(sol["p_h"])

            def ph_at_base(c: float) -> float:
                return _solve_system_core(c, ka_list, 1.0, 0.0, 0.0, kw)["pH"]

            lo, hi = -16.0, 5.0
            flo, fhi = ph_at_base(10.0 ** lo), ph_at_base(10.0 ** hi)
            if not (fhi <= target <= flo):
                return _err("EINVALID_PH", "The target pH is outside the range reachable by this base up to 1e5 M.")
            for _ in range(160):
                mid = 0.5 * (lo + hi)
                if mid == lo or mid == hi:
                    break
                if ph_at_base(10.0 ** mid) > target:
                    lo = mid
                else:
                    hi = mid
                if hi - lo < 1e-14:
                    break
            c = 10.0 ** (0.5 * (lo + hi))
            r = dict(base_ph(base=base, concentration=c, kw=kw, decimals=decimals))
            r["inferredConcentration"] = _num(c)
            return r
        if sol.get("base") is not None:
            spec = sol["base"]
        else:
            spec = {}
            if "p_kb" in sol:
                spec["pKb"] = sol["p_kb"]
            if "kb" in sol:
                spec["kb"] = sol["kb"]
        return base_ph(base=spec, concentration=sol.get("concentration"), kw=kw, decimals=decimals)
    if sol.get("buffer") is not None:
        merged = dict(sol["buffer"])
        merged["kw"] = kw
        merged["decimals"] = decimals
        return buffer_ph(merged)
    if sol.get("salt") is not None:
        merged = dict(sol["salt"])
        merged["kw"] = kw
        merged["decimals"] = decimals
        return salt_ph(merged)
    return _err("INVALID_SOLUTION", "Unrecognised solution description.")


def _scale_solution(solution: Dict[str, Any], factor: float) -> Dict[str, Any]:
    s = dict(solution)
    if "concentration" in s and s["concentration"] is not None:
        s["concentration"] = s["concentration"] / factor
    if "acid_concentration" in s and s["acid_concentration"] is not None:
        s["acid_concentration"] = s["acid_concentration"] / factor
    if "conjugate_base_concentration" in s and s["conjugate_base_concentration"] is not None:
        s["conjugate_base_concentration"] = s["conjugate_base_concentration"] / factor
    if isinstance(s.get("buffer"), dict):
        b = dict(s["buffer"])
        for key in ("acid_concentration", "conjugate_base_concentration", "base_concentration", "conjugate_acid_concentration"):
            if b.get(key) is not None:
                b[key] = b[key] / factor
        s["buffer"] = b
    if isinstance(s.get("salt"), dict):
        sa = dict(s["salt"])
        if sa.get("concentration") is not None:
            sa["concentration"] = sa["concentration"] / factor
        s["salt"] = sa
    return s


def dilution_ph(options: Any = None, **kwargs: Any) -> Dict[str, Any]:
    opts = _options(options, kwargs)
    solution = opts.get("solution")
    if not isinstance(solution, dict):
        return _err("INVALID_SOLUTION", "solution must describe the solution being diluted.")
    if opts.get("volume_unit") is not None:
        vf_check = _volume_factor(opts.get("volume_unit"))
        if not vf_check["ok"]:
            return vf_check
    factor = opts.get("dilution_factor")
    if factor is None and opts.get("initial_volume") is not None and opts.get("final_volume") is not None:
        e1 = _check_volume("initialVolume", opts.get("initial_volume"), allow_zero=False)
        if e1:
            return e1
        e2 = _check_volume("finalVolume", opts.get("final_volume"), allow_zero=False)
        if e2:
            return e2
        factor = float(opts["final_volume"]) / float(opts["initial_volume"])
    if not _is_positive(factor):
        return _err("EINVALID_DILUTION", "dilutionFactor must be a positive number (final volume / initial volume).")
    factor = float(factor)
    kw_res = _resolve_kw_options(opts)
    if not kw_res["ok"]:
        return kw_res
    decimals = _decimals(opts)
    before = _solve_solution_spec(solution, kw_res["kw"], {"decimals": decimals})
    if not before["ok"]:
        return before
    sol_norm = _normalise_keys(solution)
    scaled = _scale_solution(sol_norm, factor)
    if sol_norm.get("p_h") is not None and before.get("inferredConcentration") is not None:
        scaled.pop("p_h", None)
        scaled["concentration"] = before["inferredConcentration"] / factor
    after = _solve_solution_spec(scaled, kw_res["kw"], {"decimals": decimals})
    if not after["ok"]:
        return after
    delta_ph = after["pH"] - before["pH"]
    before_conc = before.get("inferredConcentration", sol_norm.get("concentration"))
    after_conc = after.get("inferredConcentration", scaled.get("concentration"))
    warnings: List[str] = []
    if factor < 1:
        warnings.append("dilutionFactor is less than 1; the solution was concentrated rather than diluted.")
    if abs(factor - 1.0) < 1e-12:
        warnings.append("dilutionFactor is 1; the pH is unchanged.")
    steps = [
        _step(
            "Calculate the dilution factor",
            f"Dilution factor = {_fmt_sci(factor, 4)} (final volume / initial volume). Each analytical concentration is divided by {_fmt_sci(factor, 4)}.",
            f"C_2 = \\frac{{C_1}}{{{_fmt_sci(factor, 4)}}}",
        ),
        _step(
            "Compute the initial pH",
            f"Initial pH = {_fmt_ph(before['pH'], decimals)}.",
            f"\\mathrm{{pH}}_1 = {_fmt_ph(before['pH'], decimals)}",
        ),
        _step(
            "Compute the pH after dilution",
            f"After dilution the analytical concentration is {_fmt_sci(after_conc, 4)} M and the exact equilibrium pH is {_fmt_ph(after['pH'], decimals)}."
            if after_conc is not None
            else f"After dilution the exact equilibrium pH is {_fmt_ph(after['pH'], decimals)}.",
            f"\\mathrm{{pH}}_2 = {_fmt_ph(after['pH'], decimals)}",
        ),
    ]
    return {
        "ok": True,
        "kind": "dilution",
        "dilutionFactor": _num(factor),
        "before": {
            "pH": before["pH"],
            "pHFormatted": before.get("pHFormatted", _fmt_ph(before["pH"], decimals)),
            "pOH": before.get("pOH"),
            "h": before.get("h"),
            "oh": before.get("oh"),
            "concentration": None if before_conc is None else _num(before_conc),
        },
        "after": {
            "pH": after["pH"],
            "pHFormatted": after.get("pHFormatted", _fmt_ph(after["pH"], decimals)),
            "pOH": after.get("pOH"),
            "h": after.get("h"),
            "oh": after.get("oh"),
            "concentration": None if after_conc is None else _num(after_conc),
        },
        "pHBefore": before["pH"],
        "pHAfter": after["pH"],
        "pHBeforeFormatted": _fmt_ph(before["pH"], decimals),
        "pHAfterFormatted": _fmt_ph(after["pH"], decimals),
        "deltaPH": _num(delta_ph),
        "pKw": kw_res["pKw"],
        "method": "Re-equilibration of the diluted analytical concentrations",
        "assumptions": ["Ideal dilute solution.", "Volumes are additive."],
        "warnings": warnings,
        "steps": steps,
    }


# ---------------------------------------------------------------------------
# Titration
# ---------------------------------------------------------------------------

def _parse_titration_options(options: Any = None, **kwargs: Any) -> Dict[str, Any]:
    opts = _options(options, kwargs)
    analyte_raw = opts.get("analyte")
    analyte_concentration = opts.get("analyte_concentration")
    analyte_volume_ml = opts.get("analyte_volume_ml")
    titrant_raw = opts.get("titrant")
    titrant_concentration = opts.get("titrant_concentration")
    titrant_volume_ml = opts.get("titrant_volume_ml")

    if isinstance(analyte_raw, str):
        as_acid = get_acid(analyte_raw)
        as_base = get_base(analyte_raw)
        if as_acid and as_base:
            return _err("EINVALID_ANALYTE", f'"{analyte_raw}" matches both an acid and a base; specify {{ acid: ... }} or {{ base: ... }}.')
        if as_acid:
            analyte_raw = {"acid": analyte_raw}
        elif as_base:
            analyte_raw = {"base": analyte_raw}
        else:
            return _err("EUNKNOWN_SPECIES", f"Unknown analyte: {analyte_raw}")
    if isinstance(analyte_raw, dict):
        analyte_raw = _normalise_keys(analyte_raw)
        if analyte_concentration is None:
            analyte_concentration = analyte_raw.get("concentration")
        if analyte_volume_ml is None:
            analyte_volume_ml = analyte_raw.get("volume_ml", analyte_raw.get("volume"))
    if isinstance(titrant_raw, str):
        titrant_raw = {"species": titrant_raw}
    if isinstance(titrant_raw, dict):
        titrant_raw = _normalise_keys(titrant_raw)
        if titrant_concentration is None:
            titrant_concentration = titrant_raw.get("concentration")
        if titrant_volume_ml is None:
            titrant_volume_ml = titrant_raw.get("volume_ml", titrant_raw.get("volume"))
    e_ac = _check_concentration("analyteConcentration", analyte_concentration, allow_zero=False)
    if e_ac:
        return e_ac
    e_tc = _check_concentration("titrantConcentration", titrant_concentration, allow_zero=False)
    if e_tc:
        return e_tc
    e_av = _check_volume("analyteVolumeML", analyte_volume_ml, allow_zero=False)
    if e_av:
        return e_av
    if titrant_volume_ml is None:
        titrant_volume_ml = 0
    e_tv = _check_volume("titrantVolumeML", titrant_volume_ml)
    if e_tv:
        return e_tv
    vf = _volume_factor(opts.get("volume_unit"))
    if not vf["ok"]:
        return vf
    kw_res = _resolve_kw_options(opts)
    if not kw_res["ok"]:
        return kw_res
    decimals = _decimals(opts)

    if not isinstance(analyte_raw, dict):
        return _err("EINVALID_ANALYTE", "analyte must identify an acid or a base.")
    kind = analyte_raw.get("kind")
    direction = None
    if kind == "strong-acid" or analyte_raw.get("acid") is not None or "p_ka" in analyte_raw or "ka" in analyte_raw:
        direction = "acid-analyte"
    elif kind == "strong-base" or analyte_raw.get("base") is not None or "p_kb" in analyte_raw or "kb" in analyte_raw:
        direction = "base-analyte"
    if direction is None:
        return _err("EINVALID_ANALYTE", "analyte must specify acid, base, or kind.")

    parsed: Dict[str, Any] = {
        "direction": direction,
        "analyteConcentration": float(analyte_concentration),
        "analyteVolumeML": float(analyte_volume_ml),
        "titrantConcentration": float(titrant_concentration),
        "titrantVolumeML": float(titrant_volume_ml),
        "volumeFactor": vf["factor"],
        "volumeUnit": opts.get("volume_unit") or "mL",
        "kw": kw_res["kw"],
        "pKw": kw_res["pKw"],
        "decimals": decimals,
        "temperatureC": kw_res["temperatureC"],
    }

    if direction == "acid-analyte":
        spec = analyte_raw.get("acid")
        if spec is None:
            if kind == "strong-acid":
                spec = {"pKa": [None], "name": "strong acid"}
            elif "p_ka" in analyte_raw or "ka" in analyte_raw:
                spec = {k: analyte_raw[k] for k in ("name", "formula") if k in analyte_raw}
                if "p_ka" in analyte_raw:
                    spec["pKa"] = analyte_raw["p_ka"]
                if "ka" in analyte_raw:
                    spec["ka"] = analyte_raw["ka"]
        a_res = _resolve_acid_spec(spec)
        if not a_res["ok"]:
            return a_res
        acid = a_res["acid"]
        parsed["acid"] = acid
        parsed["analyteProtons"] = len(acid["pKa"])
        parsed["analyteStrong"] = all(p is None for p in acid["pKa"])
        parsed["kaList"] = _pka_to_ka_list(acid["pKa"])
        parsed["analyteLabel"] = acid.get("name") or acid.get("formula") or "acid"
        t = titrant_raw
        if t is None:
            t = {"kind": "strong-base"}
        if isinstance(t, str):
            t = {"species": t}
        if t.get("kind") == "strong-base":
            parsed["titrantIonCount"] = t.get("oh_count", opts.get("oh_count", 1))
            parsed["titrantLabel"] = t.get("name") or "strong base"
        elif t.get("kind") == "strong-acid":
            return _err("EINVALID_TITRANT", "An acid analyte requires a strong-base titrant.")
        elif t.get("species") is not None:
            b = get_base(t["species"])
            if b:
                if not all(p is None for p in b["pKb"]):
                    return _err("EUNSUPPORTED_TITRANT", "The titrant must be a strong base; weak bases are not supported as titrants.")
                parsed["titrantIonCount"] = t.get("oh_count", b.get("basicSites") or 1)
                parsed["titrantLabel"] = b["name"]
            else:
                a = get_acid(t["species"])
                if a:
                    return _err("EINVALID_TITRANT", "An acid analyte requires a strong-base titrant.")
                return _err("EUNKNOWN_SPECIES", f"Unknown titrant: {t['species']}")
        elif t.get("base") is not None:
            b = get_base(t["base"])
            if not b:
                return _err("EUNKNOWN_BASE", f"Unknown titrant base: {t['base']}")
            if not all(p is None for p in b["pKb"]):
                return _err("EUNSUPPORTED_TITRANT", "The titrant must be a strong base; weak bases are not supported as titrants.")
            parsed["titrantIonCount"] = t.get("oh_count", b.get("basicSites") or 1)
            parsed["titrantLabel"] = b["name"]
        elif t.get("acid") is not None:
            return _err("EINVALID_TITRANT", "An acid analyte requires a strong-base titrant.")
        else:
            return _err("EINVALID_TITRANT", "The titrant could not be interpreted.")
    else:
        spec = analyte_raw.get("base")
        if spec is None:
            if kind == "strong-base":
                spec = {"pKb": [None], "name": "strong base"}
            elif "p_kb" in analyte_raw or "kb" in analyte_raw:
                spec = {k: analyte_raw[k] for k in ("name", "formula", "basic_sites") if k in analyte_raw}
                if "p_kb" in analyte_raw:
                    spec["pKb"] = analyte_raw["p_kb"]
                if "kb" in analyte_raw:
                    spec["kb"] = analyte_raw["kb"]
        b_res = _resolve_base_spec(spec)
        if not b_res["ok"]:
            return b_res
        base = b_res["base"]
        parsed["base"] = base
        parsed["analyteStrong"] = base["strong"]
        if base["strong"]:
            parsed["analyteSites"] = analyte_raw.get("oh_count", opts.get("oh_count", base.get("basicSites") or 1))
            parsed["kaList"] = None
        else:
            if len(base["pKb"]) != 1:
                return _err("EUNSUPPORTED_BASE", "Only monoprotic weak bases are supported as analytes.")
            parsed["analyteSites"] = base.get("basicSites") or 1
            pka_conj = float(base["pKaConjugate"][0])
            parsed["kaList"] = [10.0 ** (-pka_conj)]
        parsed["analyteLabel"] = base.get("name") or base.get("formula") or "base"
        t = titrant_raw
        if t is None:
            t = {"kind": "strong-acid"}
        if isinstance(t, str):
            t = {"species": t}
        if t.get("kind") == "strong-acid":
            parsed["titrantIonCount"] = t.get("protons", opts.get("protons", 1))
            parsed["titrantLabel"] = t.get("name") or "strong acid"
        elif t.get("kind") == "strong-base":
            return _err("EINVALID_TITRANT", "A base analyte requires a strong-acid titrant.")
        elif t.get("species") is not None:
            a = get_acid(t["species"])
            if a:
                if not all(p is None for p in a["pKa"]):
                    return _err("EUNSUPPORTED_TITRANT", "The titrant must be a strong acid; weak acids are not supported as titrants.")
                parsed["titrantIonCount"] = t.get("protons", len(a["pKa"])) or 1
                parsed["titrantLabel"] = a["name"]
            else:
                b = get_base(t["species"])
                if b:
                    return _err("EINVALID_TITRANT", "A base analyte requires a strong-acid titrant.")
                return _err("EUNKNOWN_SPECIES", f"Unknown titrant: {t['species']}")
        elif t.get("acid") is not None:
            a = get_acid(t["acid"])
            if not a:
                return _err("EUNKNOWN_ACID", f"Unknown titrant acid: {t['acid']}")
            if not all(p is None for p in a["pKa"]):
                return _err("EUNSUPPORTED_TITRANT", "The titrant must be a strong acid; weak acids are not supported as titrants.")
            parsed["titrantIonCount"] = t.get("protons", len(a["pKa"]) or 1)
            parsed["titrantLabel"] = a["name"]
        elif t.get("base") is not None:
            return _err("EINVALID_TITRANT", "A base analyte requires a strong-acid titrant.")
        else:
            return _err("EINVALID_TITRANT", "The titrant could not be interpreted.")
    if not _is_positive(parsed["titrantIonCount"]):
        return _err("EINVALID_STOICHIOMETRY", "The titrant ion count must be positive.")
    return {"ok": True, "parsed": parsed}


def _classify_region(parsed: Dict[str, Any], eq_per_mole: float, titrant_volume_ml: float) -> str:
    if titrant_volume_ml == 0 or eq_per_mole == 0:
        return "initial"
    n_eq = parsed["analyteProtons"] if parsed["direction"] == "acid-analyte" else parsed["analyteSites"]
    tol = 1e-7
    for k in range(1, int(n_eq) + 1):
        if abs(eq_per_mole - k) <= tol * max(1, k):
            return "equivalence"
    for k in range(1, int(n_eq) + 1):
        if abs(eq_per_mole - (k - 0.5)) <= tol:
            return "half-equivalence"
    if eq_per_mole < n_eq:
        return "pre-equivalence" if parsed["analyteStrong"] else "buffer"
    return "excess-titrant"


def _compute_titration_point(parsed: Dict[str, Any], titrant_volume_ml: float,
                             include_fractions: bool = False) -> Dict[str, Any]:
    va_l = parsed["analyteVolumeML"] * parsed["volumeFactor"]
    vt_l = titrant_volume_ml * parsed["volumeFactor"]
    vtot = va_l + vt_l
    if vtot <= 0:
        return _err("EINVALID_VOLUME", "The total volume must be positive.")
    n_analyte = parsed["analyteConcentration"] * va_l
    n_titrant_eq = parsed["titrantConcentration"] * vt_l * float(parsed["titrantIonCount"])
    n_eq = parsed["analyteProtons"] if parsed["direction"] == "acid-analyte" else parsed["analyteSites"]
    eq_per_mole = n_titrant_eq / n_analyte if n_analyte > 0 else float("inf")
    r = eq_per_mole / n_eq
    if parsed["direction"] == "acid-analyte":
        c_t = n_analyte / vtot
        p = n_titrant_eq / vtot
        core = _solve_system_core(c_t, parsed["kaList"], 0.0, p, 0.0, parsed["kw"])
    else:
        n_oh = n_analyte * parsed["analyteSites"]
        if parsed["analyteStrong"]:
            c_base = n_oh / vtot
            c_acid = n_titrant_eq / vtot
            s = _strong_neutralization_ph(c_acid, c_base, parsed["kw"])
            core = {"h": s["h"], "oh": s["oh"], "pH": s["pH"], "pOH": s["pOH"], "fractions": [], "avgDeprotonation": 0.0, "secondMoment": 0.0}
        else:
            c_t = n_analyte / vtot
            n_conc = n_titrant_eq / vtot
            core = _solve_system_core(c_t, parsed["kaList"], 1.0, 0.0, n_conc, parsed["kw"])
    region = _classify_region(parsed, eq_per_mole, titrant_volume_ml)
    point = {
        "volumeML": _num(titrant_volume_ml),
        "totalVolumeML": _num(vtot * 1000),
        "h": _num(core["h"]),
        "oh": _num(core["oh"]),
        "pH": _num(core["pH"]),
        "pHFormatted": _fmt_ph(core["pH"], parsed["decimals"]),
        "pOH": _num(core["pOH"]),
        "pOHFormatted": _fmt_ph(core["pOH"], parsed["decimals"]),
        "equivalents": _num(r),
        "equivalentsPerMole": _num(eq_per_mole),
        "region": region,
    }
    if include_fractions and core["fractions"]:
        point["fractions"] = core["fractions"]
        point["dominantIndex"] = core["fractions"].index(max(core["fractions"]))
    return {"ok": True, "point": point, "core": core}


def _equivalence_volumes_ml(parsed: Dict[str, Any]) -> List[float]:
    va_l = parsed["analyteVolumeML"] * parsed["volumeFactor"]
    n_analyte = parsed["analyteConcentration"] * va_l
    n_eq = parsed["analyteProtons"] if parsed["direction"] == "acid-analyte" else parsed["analyteSites"]
    denom = parsed["titrantConcentration"] * float(parsed["titrantIonCount"])
    unit_ml = n_analyte / denom * 1000.0
    return [unit_ml * k for k in range(1, int(n_eq) + 1)]


def _titration_summary(parsed: Dict[str, Any]) -> Dict[str, Any]:
    if parsed["direction"] == "acid-analyte":
        analyte = {
            "name": parsed["acid"].get("name"),
            "formula": parsed["acid"].get("formula"),
            "pKa": parsed["acid"]["pKa"],
            "protons": parsed["analyteProtons"],
            "strong": parsed["analyteStrong"],
        }
    else:
        analyte = {
            "name": parsed["base"].get("name"),
            "formula": parsed["base"].get("formula"),
            "pKb": parsed["base"]["pKb"],
            "basicSites": parsed["analyteSites"],
            "strong": parsed["analyteStrong"],
        }
    return {
        "direction": parsed["direction"],
        "analyte": analyte,
        "titrant": {
            "kind": "strong-base" if parsed["direction"] == "acid-analyte" else "strong-acid",
            "ionCount": parsed["titrantIonCount"],
            "concentration": parsed["titrantConcentration"],
        },
        "analyteConcentration": parsed["analyteConcentration"],
        "analyteVolumeML": parsed["analyteVolumeML"],
    }


def _build_key_points(parsed: Dict[str, Any], veqs: List[float]) -> List[Dict[str, Any]]:
    keys: List[Dict[str, Any]] = []
    unit = veqs[0]

    def point_at(volume_ml: float, label: str, note: Optional[str]) -> None:
        r = _compute_titration_point(parsed, volume_ml, True)
        if not r["ok"]:
            return
        entry = {"label": label, "volumeML": _num(volume_ml), **r["point"], "note": note}
        keys.append(entry)

    point_at(0.0, "initial", "Starting solution before any titrant is added.")
    n_eq = len(veqs)
    for k in range(1, n_eq + 1):
        half = (k - 0.5) * unit
        if half > 0:
            note = "Half-equivalence point."
            if parsed["direction"] == "acid-analyte" and not parsed["analyteStrong"]:
                pka = parsed["acid"]["pKa"][k - 1]
                if pka is not None:
                    note = f"Half-equivalence point: pKa = {_fmt_sci(pka, 3)} for this step; the exact value accounts for dissociation and dilution."
            elif parsed["direction"] == "base-analyte" and not parsed["analyteStrong"]:
                pka_conj = parsed["base"]["pKaConjugate"][0]
                note = f"Half-equivalence point: pKa(conjugate acid) = {_fmt_sci(pka_conj, 3)}; the exact value accounts for dissociation and dilution."
            point_at(half, f"half-equivalence {k}" if n_eq > 1 else "half-equivalence", note)
        note = "Equivalence point."
        if parsed["direction"] == "acid-analyte" and not parsed["analyteStrong"]:
            pka = parsed["acid"]["pKa"][k - 1]
            if pka is not None:
                vtot_l = (parsed["analyteVolumeML"] + k * unit) * parsed["volumeFactor"]
                n_salt = parsed["analyteConcentration"] * parsed["analyteVolumeML"] * parsed["volumeFactor"]
                c_salt = n_salt / vtot_l if vtot_l > 0 else 0.0
                if c_salt > 0:
                    approx = 0.5 * (pka + parsed["pKw"] + math.log10(c_salt))
                    note = (
                        "Equivalence point of the weak-acid titration; pH is approximately "
                        f"0.5(pKa + pKw + log10 C_salt) = {_fmt_ph(approx, parsed['decimals'])}. Exact value computed."
                    )
        elif parsed["direction"] == "acid-analyte" and parsed["analyteStrong"]:
            note = f"Strong acid-strong base equivalence point: pH = 0.5 pKw = {_fmt_ph(0.5 * parsed['pKw'], parsed['decimals'])}."
        elif parsed["direction"] == "base-analyte" and not parsed["analyteStrong"]:
            note = "Equivalence point of the weak-base titration; the conjugate acid determines the acidic pH."
        elif parsed["direction"] == "base-analyte" and parsed["analyteStrong"]:
            note = f"Strong base-strong acid equivalence point: pH = 0.5 pKw = {_fmt_ph(0.5 * parsed['pKw'], parsed['decimals'])}."
        point_at(k * unit, f"equivalence {k}" if n_eq > 1 else "equivalence", note)
    return keys


def titration_point(options: Any = None, **kwargs: Any) -> Dict[str, Any]:
    p_res = _parse_titration_options(options, **kwargs)
    if not p_res["ok"]:
        return p_res
    parsed = p_res["parsed"]
    res = _compute_titration_point(parsed, parsed["titrantVolumeML"], True)
    if not res["ok"]:
        return res
    point = res["point"]
    warnings: List[str] = []
    if parsed["titrantConcentration"] > 1 or parsed["analyteConcentration"] > 1:
        warnings.append("Concentrations exceed 1 M; the ideal-solution approximation is less reliable.")
    n_analyte = parsed["analyteConcentration"] * parsed["analyteVolumeML"] * parsed["volumeFactor"]
    n_titrant = parsed["titrantConcentration"] * parsed["titrantVolumeML"] * parsed["volumeFactor"] * parsed["titrantIonCount"]
    steps = [
        _step(
            "Calculate the amount of analyte",
            f"n(analyte) = {_fmt_sci(parsed['analyteConcentration'], 4)} M x {_fmt_sci(parsed['analyteVolumeML'], 5)} {parsed['volumeUnit']} = {_fmt_sci(n_analyte, 4)} mol.",
            f"n_{{\\text{{analyte}}}} = {_fmt_sci(n_analyte, 4)}\\ \\mathrm{{mol}}",
        ),
        _step(
            "Calculate the amount of titrant added",
            f"n(titrant equivalents) = {_fmt_sci(parsed['titrantConcentration'], 4)} M x {_fmt_sci(parsed['titrantVolumeML'], 5)} {parsed['volumeUnit']} x {parsed['titrantIonCount']} = {_fmt_sci(n_titrant, 4)} mol.",
            f"n_{{\\text{{titrant}}}} = {_fmt_sci(n_titrant, 4)}\\ \\mathrm{{mol}}",
        ),
        _step(
            "Identify the titration region",
            f"The titrant-to-analyte equivalent ratio is {_fmt_sci(point['equivalents'], 5)}; region: {point['region']}.",
            f"r = {_fmt_sci(point['equivalents'], 5)}",
        ),
        _step(
            "Solve the equilibrium",
            f"Total volume = {_fmt_sci(point['totalVolumeML'], 5)} mL; exact mass and charge balance gives [H+] = {_fmt_sci(point['h'], 4)} M, pH = {_fmt_ph(point['pH'], parsed['decimals'])}.",
            f"\\mathrm{{pH}} = {_fmt_ph(point['pH'], parsed['decimals'])}",
        ),
    ]
    result = {"ok": True, "kind": "titration-point", **point, **_titration_summary(parsed)}
    result.update({
        "pKw": parsed["pKw"],
        "kw": parsed["kw"],
        "method": "Exact mass and charge balance after titrant addition",
        "assumptions": ["Ideal dilute solution.", "Volumes are additive.", "Titrant is a strong acid or strong base."],
        "warnings": warnings,
        "steps": steps,
    })
    return result


def titration_curve(options: Any = None, **kwargs: Any) -> Dict[str, Any]:
    p_res = _parse_titration_options(options, **kwargs)
    if not p_res["ok"]:
        return p_res
    parsed = p_res["parsed"]
    opts = _options(options, kwargs)
    veqs = _equivalence_volumes_ml(parsed)
    unit = veqs[0]
    if not (unit > 0):
        return _err("INVALID_TITRATION", "The equivalence volume is zero; check the analyte and titrant concentrations.")
    max_volume_ml = opts.get("max_volume_ml")
    if max_volume_ml is None:
        max_volume_ml = unit * len(veqs) * 2.0
    if not _is_positive(max_volume_ml):
        return _err("EINVALID_VOLUME", "maxVolumeML must be positive.")
    max_volume_ml = float(max_volume_ml)
    n_grid = max(10, int(opts.get("points", 80)))
    volumes = [(max_volume_ml * i) / n_grid for i in range(n_grid + 1)]

    def add(v: float) -> None:
        if v > 0 and v <= max_volume_ml + 1e-9:
            volumes.append(min(v, max_volume_ml))

    for k in range(1, len(veqs) + 1):
        veq = k * unit
        add(veq)
        add((k - 0.5) * unit)
        for frac in (0.0005, 0.001, 0.002, 0.005, 0.01, 0.02, 0.05, 0.1, 0.2, 0.5):
            add(veq * (1 - frac))
            add(veq * (1 + frac))
            add((k - 0.5) * unit * (1 + frac))
            add((k - 0.5) * unit * (1 - frac))
    add(max_volume_ml)
    volumes.sort()
    tol = 1e-6 * max(1.0, max_volume_ml)
    unique: List[float] = []
    for v in volumes:
        if not unique or abs(v - unique[-1]) > tol:
            unique.append(v)
    points = []
    for v in unique:
        r = _compute_titration_point(parsed, v, False)
        if not r["ok"]:
            return r
        p = r["point"]
        points.append({
            "volumeML": _num(v),
            "pH": p["pH"],
            "pHFormatted": p["pHFormatted"],
            "pOH": p["pOH"],
            "totalVolumeML": p["totalVolumeML"],
            "equivalents": p["equivalents"],
            "region": p["region"],
        })
    key_points = _build_key_points(parsed, veqs)
    warnings: List[str] = []
    if opts.get("max_volume_ml") is not None and float(opts["max_volume_ml"]) < veqs[-1]:
        warnings.append("maxVolumeML stops before the final equivalence point.")
    eq_text = f"{_fmt_sci(veqs[0], 5)} mL"
    if len(veqs) > 1:
        eq_text += f" ({len(veqs)} equivalence points at {', '.join(_fmt_sci(v, 5) for v in veqs)} mL)."
    else:
        eq_text += "."
    return {
        "ok": True,
        "kind": "titration-curve",
        "points": points,
        "keyPoints": key_points,
        "equivalenceVolumesML": [_num(v) for v in veqs],
        "equivalenceVolumeML": _num(veqs[0]),
        "maxVolumeML": _num(max_volume_ml),
        **_titration_summary(parsed),
        "pKw": parsed["pKw"],
        "kw": parsed["kw"],
        "method": "Exact mass and charge balance at each titrant volume",
        "assumptions": ["Ideal dilute solution.", "Volumes are additive.", "Titrant is a strong acid or strong base."],
        "warnings": warnings,
        "steps": [
            _step(
                "Find the equivalence volume",
                f"V_eq = n(analyte) x equivalents / (C_titrant x ion count) = {eq_text}",
                f"V_{{\\text{{eq}}}} = {_fmt_sci(veqs[0], 5)}\\ \\mathrm{{mL}}",
            ),
            _step(
                "Sample volumes across the titration",
                f"The curve contains {len(points)} points from 0 to {_fmt_sci(max_volume_ml, 5)} mL, with denser sampling around each equivalence point.",
            ),
        ],
    }


def titration_key_points(options: Any = None, **kwargs: Any) -> Dict[str, Any]:
    p_res = _parse_titration_options(options, **kwargs)
    if not p_res["ok"]:
        return p_res
    parsed = p_res["parsed"]
    veqs = _equivalence_volumes_ml(parsed)
    key_points = _build_key_points(parsed, veqs)
    return {
        "ok": True,
        "kind": "titration-key-points",
        "keyPoints": key_points,
        "equivalenceVolumesML": [_num(v) for v in veqs],
        "equivalenceVolumeML": _num(veqs[0]),
        **_titration_summary(parsed),
        "pKw": parsed["pKw"],
        "kw": parsed["kw"],
        "method": "Exact mass and charge balance at each key point",
        "assumptions": ["Ideal dilute solution.", "Volumes are additive.", "Titrant is a strong acid or strong base."],
        "warnings": [],
        "steps": [
            _step(
                "Identify the equivalence volumes",
                f"Equivalence volume(s): {', '.join(_fmt_sci(v, 5) for v in veqs)} mL.",
                f"V_{{\\text{{eq}}}} = {_fmt_sci(veqs[0], 5)}\\ \\mathrm{{mL}}",
            ),
        ],
    }


def equivalence_ph(options: Any = None, **kwargs: Any) -> Dict[str, Any]:
    p_res = _parse_titration_options(options, **kwargs)
    if not p_res["ok"]:
        return p_res
    parsed = p_res["parsed"]
    veqs = _equivalence_volumes_ml(parsed)
    unit = veqs[0]
    if not (unit > 0):
        return _err("INVALID_TITRATION", "The equivalence volume is zero; check the concentrations.")
    res = _compute_titration_point(parsed, unit, True)
    if not res["ok"]:
        return res
    return {
        "ok": True,
        "kind": "equivalence-point",
        **res["point"],
        "equivalenceVolumeML": _num(unit),
        "equivalenceVolumesML": [_num(v) for v in veqs],
        **_titration_summary(parsed),
        "pKw": parsed["pKw"],
        "kw": parsed["kw"],
        "method": "Exact mass and charge balance at the first equivalence point",
        "assumptions": ["Ideal dilute solution.", "Volumes are additive.", "Titrant is a strong acid or strong base."],
        "warnings": [],
        "steps": [
            _step(
                "Calculate the equivalence volume",
                f"V_eq = {_fmt_sci(unit, 5)} mL of titrant delivers exactly one equivalent per analyte formula unit.",
                f"V_{{\\text{{eq}}}} = {_fmt_sci(unit, 5)}\\ \\mathrm{{mL}}",
            ),
            _step(
                "Compute the equivalence pH",
                f"At the equivalence point the exact charge balance gives pH = {_fmt_ph(res['point']['pH'], parsed['decimals'])}.",
                f"\\mathrm{{pH}}_{{\\text{{eq}}}} = {_fmt_ph(res['point']['pH'], parsed['decimals'])}",
            ),
        ],
    }


# ---------------------------------------------------------------------------
# Indicators
# ---------------------------------------------------------------------------

def _round_channel(v: float) -> int:
    return max(0, min(255, int(math.floor(float(v) + 0.5))))


def _hex_from_rgb(rgb: List[float]) -> str:
    return "#" + "".join(f"{_round_channel(v):02x}" for v in rgb).upper()


def indicator_color(indicator: Any, ph: Any = None, options: Any = None, **kwargs: Any) -> Dict[str, Any]:
    if isinstance(indicator, dict) and ph is None:
        opts = _options(indicator, kwargs)
        ph = opts.get("p_h")
        indicator = opts.get("indicator", opts.get("id", opts.get("name", opts)))
    ind = get_indicator(indicator)
    if not ind:
        return _err("EUNKNOWN_INDICATOR", "Unknown acid-base indicator.")
    if not _is_number(ph):
        return _err("EINVALID_PH", "pH must be a finite number.")
    ph = float(ph)
    pka = float(ind["pKa"]) if _is_number(ind.get("pKa")) else (ind["range"][0] + ind["range"][1]) / 2.0
    fraction_base = 1.0 / (1.0 + 10.0 ** (pka - ph))
    fraction_acid = 1.0 - fraction_base
    acid_rgb = ind["acidColor"]["rgb"]
    base_rgb = ind["baseColor"]["rgb"]
    rgb = [acid_rgb[i] * fraction_acid + base_rgb[i] * fraction_base for i in range(3)]
    in_range = ind["range"][0] - 1e-9 <= ph <= ind["range"][1] + 1e-9
    if fraction_base < 0.05:
        name = ind["acidColor"]["name"]
    elif fraction_base > 0.95:
        name = ind["baseColor"]["name"]
    else:
        name = f"transition between {ind['acidColor']['name']} and {ind['baseColor']['name']}"
    steps = [
        _step(
            "Calculate the indicator ratio",
            f"pH - pKa = {_fmt_sci(ph - pka, 4)}; [Ind-]/[HInd] = 10^({_fmt_sci(ph - pka, 4)}) = {_fmt_sci(10.0 ** (ph - pka), 4)}.",
            "\\frac{[\\ce{Ind-}]}{[\\ce{HInd}]} = 10^{\\mathrm{pH}-\\mathrm{p}K_a}",
        ),
        _step(
            "Find the base fraction and blend the colours",
            f"fraction base = 1/(1 + 10^(pKa - pH)) = {_fmt_sci(fraction_base, 4)}; colour = {_hex_from_rgb(rgb)} ({name}).",
            f"f_{{\\text{{base}}}} = {_fmt_sci(fraction_base, 4)}",
        ),
    ]
    return {
        "ok": True,
        "kind": "indicator-color",
        "indicator": {"id": ind["id"], "name": ind["name"], "range": list(ind["range"]), "pKa": pka},
        "pH": _num(ph),
        "pHFormatted": _fmt_ph(ph, 2),
        "fractionBase": _num(fraction_base),
        "fractionAcid": _num(fraction_acid),
        "inRange": in_range,
        "color": {"hex": _hex_from_rgb(rgb), "rgb": [_round_channel(v) for v in rgb], "name": name},
        "acidColor": {**ind["acidColor"], "rgb": list(ind["acidColor"]["rgb"])},
        "baseColor": {**ind["baseColor"], "rgb": list(ind["baseColor"]["rgb"])},
        "method": "Henderson-Hasselbalch indicator ratio with linear RGB blending",
        "assumptions": ["Indicator concentration is negligible relative to the analyte.", "Colour blending is an approximation for display."],
        "warnings": [],
        "steps": steps,
    }


def select_indicator(options: Any = None, **kwargs: Any) -> Dict[str, Any]:
    opts = _options(options, kwargs)
    ph = opts.get("p_h")
    eq = None
    if ph is None:
        eq = equivalence_ph(opts)
        if not eq["ok"]:
            return eq
        ph = eq["pH"]
    if not _is_number(ph):
        return _err("EINVALID_PH", "pH must be a finite number.")
    ph = float(ph)
    decimals = _decimals(opts)
    candidates = []
    for ind in INDICATORS:
        lo, hi = ind["range"][0], ind["range"][1]
        mid = (lo + hi) / 2.0
        brackets = lo - 1e-9 <= ph <= hi + 1e-9
        distance = lo - ph if ph < lo else (ph - hi if ph > hi else 0.0)
        candidates.append({
            "id": ind["id"],
            "name": ind["name"],
            "range": [lo, hi],
            "pKa": ind["pKa"],
            "brackets": brackets,
            "common": ind.get("common") is True,
            "distanceToRange": _num(distance),
            "distanceToMidpoint": _num(abs(ph - mid)),
            "acidColor": ind["acidColor"]["name"],
            "baseColor": ind["baseColor"]["name"],
            "midpoint": mid,
        })
    bracketing = sorted(
        [c for c in candidates if c["brackets"]],
        key=lambda c: (-int(c["common"]), c["distanceToMidpoint"], c["range"][1] - c["range"][0]),
    )
    warnings: List[str] = []
    if not bracketing:
        warnings.append("No tabulated indicator transitions across this pH; the closest indicators are listed.")
        ranked = sorted(candidates, key=lambda c: (c["distanceToRange"], c["distanceToMidpoint"]))
    else:
        ranked = bracketing
    recommended = ranked[0] if ranked else None
    steps = [
        _step(
            "Compare the equivalence pH with indicator ranges",
            f"Target pH = {_fmt_ph(ph, decimals)}. "
            + (
                f"Indicators whose transition range contains this pH: {', '.join(c['name'] for c in bracketing)}."
                if bracketing
                else "No indicator range contains this pH; the nearest indicators are ranked."
            ),
            f"\\mathrm{{pH}} = {_fmt_ph(ph, decimals)}",
        ),
    ]
    if recommended:
        steps.append(_step(
            "Choose the indicator closest to its transition midpoint",
            f"Recommended: {recommended['name']} (range {recommended['range'][0]}-{recommended['range'][1]}, pKa {recommended['pKa']}), {recommended['acidColor']} to {recommended['baseColor']}.",
            recommended["name"],
        ))
    return {
        "ok": True,
        "kind": "indicator-selection",
        "pH": _num(ph),
        "pHFormatted": _fmt_ph(ph, decimals),
        "recommended": recommended,
        "candidates": ranked[:6],
        "equivalence": (
            {
                "pH": eq["pH"],
                "pHFormatted": eq["pHFormatted"],
                "equivalenceVolumeML": eq["equivalenceVolumeML"],
                "region": eq["region"],
            }
            if eq
            else None
        ),
        "method": "Rank indicators whose transition range brackets the equivalence pH",
        "assumptions": ["A sharp equivalence break is assumed; very dilute or weak titrations may need a wider-range indicator."],
        "warnings": warnings,
        "steps": steps,
    }


ACIDS_BASES_API = {
    "META": META,
    "DATA_SOURCES": DATA_SOURCES,
    "ACIDS": ACIDS,
    "BASES": BASES,
    "INDICATORS": INDICATORS,
    "KW_25": KW_25,
    "P_KW_25": P_KW_25,
    "getAcid": get_acid,
    "getBase": get_base,
    "getIndicator": get_indicator,
    "listAcids": list_acids,
    "listBases": list_bases,
    "listIndicators": list_indicators,
    "pKaToKa": pka_to_ka,
    "kaToPKa": ka_to_pka,
    "pKbToKb": pkb_to_kb,
    "kbToPKb": kb_to_pkb,
    "pKwAtTemperature": pkw_at_temperature,
    "kwAtTemperature": kw_at_temperature,
    "phFromConcentration": ph_from_concentration,
    "concentrationFromPH": concentration_from_ph,
    "pohFromPH": poh_from_ph,
    "phFromPOH": ph_from_poh,
    "formatPH": format_ph,
    "formatScientific": format_scientific,
    "acidFractions": acid_fractions,
    "solveAcidSystem": solve_acid_system,
    "strongAcidPH": strong_acid_ph,
    "strongBasePH": strong_base_ph,
    "acidPH": acid_ph,
    "weakAcidPH": weak_acid_ph,
    "polyproticPH": polyprotic_ph,
    "basePH": base_ph,
    "weakBasePH": weak_base_ph,
    "saltPH": salt_ph,
    "amphiproticPH": amphiprotic_ph,
    "hendersonHasselbalch": henderson_hasselbalch,
    "bufferRatio": buffer_ratio,
    "bufferPH": buffer_ph,
    "bufferCapacity": buffer_capacity,
    "prepareBuffer": prepare_buffer,
    "mixAcidWithStrongBase": mix_acid_with_strong_base,
    "mixBaseWithStrongAcid": mix_base_with_strong_acid,
    "mixStrongAcidBase": mix_strong_acid_base,
    "dilutionPH": dilution_ph,
    "titrationPoint": titration_point,
    "titrationCurve": titration_curve,
    "titrationKeyPoints": titration_key_points,
    "equivalencePH": equivalence_ph,
    "indicatorColor": indicator_color,
    "selectIndicator": select_indicator,
}
