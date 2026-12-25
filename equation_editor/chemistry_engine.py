"""Unified chemistry calculation engine.

This module is the single integration surface for the chemistry calculators:
reaction prediction, net ionic equations, oxidation states, stoichiometry and
percentage yield, empirical/molecular/hydrate formulae, acid-base pH,
electrochemistry and thermochemistry.  Each entry point accepts the plain
mapping shapes used by the calculator service and returns JSON-ready results,
delegating the chemistry to the specialised modules so rules and data stay in
one place.

Callers may pass either a mapping (``{"formula": "H2O"}`` / ``{"C": 0.01}``
style) or positional arguments.  CamelCase names are provided as aliases for
callers shared with the browser build.
"""

from __future__ import annotations

import math
import re
from typing import Any, Dict, List, Mapping, Optional, Sequence

from . import acids_bases, empirical, oxidation, reaction_predict, thermo
from . import stoichiometry as _stoichiometry

R_GAS_J_PER_MOL_K = 8.314462618
FARADAY_C_PER_MOL = 96485.33212
T_STD_K = 298.15

_STATE_SUFFIX = re.compile(r"\s*\((?:s|l|g|aq|cr|am)\)\s*$", re.IGNORECASE)
_ELEMENT_SYMBOL = re.compile(r"^[A-Z][a-z]?$")


def _is_mapping(value: Any) -> bool:
    return isinstance(value, Mapping)


def _pick(mapping: Mapping[str, Any], *keys: str, default: Any = None) -> Any:
    for key in keys:
        if key in mapping and mapping[key] is not None:
            return mapping[key]
    return default


def _number(value: Any, name: str) -> float:
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} must be a number.") from exc
    if not math.isfinite(result):
        raise ValueError(f"{name} must be finite.")
    return result


def _clean_formula_key(text: Any) -> str:
    return _STATE_SUFFIX.sub("", str(text).strip()).replace(" ", "")


def _balance_terms(equation: str) -> Dict[str, Any]:
    """Return the balanced reaction with integer coefficients."""
    return thermo.balance_reaction(equation)


def _format_side(species: Sequence[str], coefficients: Sequence[Any], state_marks: Optional[Sequence[Optional[str]]] = None) -> str:
    parts: List[str] = []
    for index, formula in enumerate(species):
        coefficient = float(coefficients[index]) if index < len(coefficients) else 1.0
        prefix = "" if abs(coefficient - 1.0) < 1e-12 else f"{coefficient:g}"
        state = state_marks[index] if state_marks is not None and index < len(state_marks) else None
        suffix = f"({state})" if state else ""
        parts.append(f"{prefix}{formula}{suffix}")
    return " + ".join(parts)


# ---------------------------------------------------------------------------
# Formula composition helpers
# ---------------------------------------------------------------------------

def empirical_formula(input_data: Any = None, options: Optional[Dict[str, Any]] = None, **kwargs: Any) -> Dict[str, Any]:
    """Empirical formula from percentages, masses, moles or combustion data."""
    opts: Dict[str, Any] = dict(options or {})
    opts.update(kwargs)
    data = input_data
    if _is_mapping(data):
        mapping = dict(data)
        combustion = mapping.get("combustion")
        if combustion is not None:
            sample = combustion if _is_mapping(combustion) else mapping
            return empirical.combustion_analysis(sample, opts)
        known = {"percent", "percentage", "percentages", "composition", "masses", "mass", "moles", "entries", "elements"}
        if mapping and not any(key in mapping for key in known) and all(_ELEMENT_SYMBOL.match(str(key)) for key in mapping):
            mapping = {"percent": mapping}
        data = mapping
    return empirical.empirical_formula(data, opts)


def molecular_formula(input_data: Any = None, molar_mass: Any = None, options: Optional[Dict[str, Any]] = None, **kwargs: Any) -> Dict[str, Any]:
    """Molecular formula from an empirical formula and a molar mass."""
    if _is_mapping(input_data):
        mapping = dict(input_data)
        source = _pick(mapping, "empirical", "empiricalFormula", "empirical_formula", "formula")
        mass = _pick(mapping, "molarMass", "molar_mass", "molarMassValue", default=molar_mass)
        if source is None:
            raise ValueError("Include an empirical formula.")
        if mass is None:
            raise ValueError("Include a molar mass.")
        return empirical.molecular_formula(source, mass, options, **kwargs)
    return empirical.molecular_formula(input_data, molar_mass, options, **kwargs)


def hydrate_formula(input_data: Any = None, options: Optional[Dict[str, Any]] = None, **kwargs: Any) -> Dict[str, Any]:
    """Hydrate formula from anhydrous/water masses or a water percentage."""
    opts: Dict[str, Any] = dict(options or {})
    opts.update(kwargs)
    return empirical.hydrate_formula(input_data, opts)


# ---------------------------------------------------------------------------
# Reactions: prediction and net ionic equations
# ---------------------------------------------------------------------------

def _condition_flags(condition: Any) -> Dict[str, Any]:
    if condition is None:
        return {}
    if _is_mapping(condition):
        return dict(condition)
    text = str(condition).strip()
    if not text:
        return {}
    parser = getattr(reaction_predict, "parse_conditions", None)
    if callable(parser):
        return parser(text, None, {})
    return {"text": text}


def _prediction_input(input_data: Any, options: Optional[Dict[str, Any]] = None, kwargs: Optional[Dict[str, Any]] = None) -> tuple[Any, Dict[str, Any]]:
    opts: Dict[str, Any] = dict(options or {})
    if kwargs:
        opts.update(kwargs)
    condition = opts.pop("condition", None)
    reactants: Any = input_data
    if _is_mapping(input_data):
        mapping = dict(input_data)
        condition = mapping.pop("condition", mapping.pop("conditions", condition))
        reactants = mapping.get("reactants", mapping.get("reactant"))
        if condition is not None:
            mapping["above"] = condition if isinstance(condition, str) else mapping.get("above")
            if _is_mapping(condition):
                combined = dict(mapping.get("conditions") or {})
                combined.update(condition)
                mapping["conditions"] = combined
        if isinstance(reactants, str):
            flags = _condition_flags(condition)
            opts = {**flags, **opts}
            return reactants, opts
        return mapping, opts
    if condition is not None:
        flags = _condition_flags(condition)
        opts = {**flags, **opts}
    return reactants, opts


def _finalise_prediction(result: Any) -> Dict[str, Any]:
    if not isinstance(result, dict):
        return {"ok": False, "error": {"code": "PREDICTION_FAILED", "message": "Product prediction returned no result."}}
    out = dict(result)
    products = out.get("products") or []
    outcome = str(out.get("outcome") or "")
    reaction_type = out.get("reaction_type")
    if outcome == "no_reaction" or (not out.get("predicted") and isinstance(products, list) and not products and outcome != "cannot_predict"):
        out["noReaction"] = True
    else:
        out.setdefault("noReaction", False)

    equation = out.get("equation")
    states = out.get("states") or {}
    product_states = states.get("products") if isinstance(states, dict) else None
    type_text = str(reaction_type or "").lower()
    if equation and product_states and ("double_replacement" in type_text or "precipitation" in type_text):
        solid_indexes = [i for i, state in enumerate(product_states) if state == "s"]
        if solid_indexes:
            reactants = out.get("reactants") or []
            reactant_coefficients = out.get("reactant_coefficients") or []
            product_coefficients = out.get("product_coefficients") or []
            if reactants and products and len(reactants) == len(reactant_coefficients) and len(products) == len(product_coefficients):
                marks = ["s" if state == "s" else None for state in product_states]
                lhs = _format_side(reactants, reactant_coefficients)
                rhs = _format_side(products, product_coefficients, marks)
                arrow = out.get("arrow") or "→"
                equation = f"{lhs} {arrow} {rhs}"
    out["equation"] = equation
    if reaction_type:
        out["type"] = str(reaction_type).replace("_", " ")
    if outcome == "cannot_predict":
        out["predicted"] = False
        out["noReaction"] = False
        out["cannotPredict"] = True
        out["products"] = []
    else:
        out.setdefault("cannotPredict", False)
    return out


def predict_products(input_data: Any = None, options: Optional[Dict[str, Any]] = None, **kwargs: Any) -> Dict[str, Any]:
    """Predict reaction products from reactants and optional conditions."""
    payload, opts = _prediction_input(input_data, options, kwargs)
    try:
        result = reaction_predict.predict_products(payload, opts)
    except Exception as exc:  # noqa: BLE001 - reported as a structured failure
        return {
            "ok": False,
            "outcome": "error",
            "predicted": False,
            "noReaction": False,
            "error": {"code": "PREDICTION_FAILED", "message": str(exc)},
        }
    return _finalise_prediction(result)


def balance_or_predict(input_data: Any = None, options: Optional[Dict[str, Any]] = None, **kwargs: Any) -> Dict[str, Any]:
    """Balance an equation, predicting the products first when only reactants are given."""
    opts: Dict[str, Any] = dict(options or {})
    if kwargs:
        opts.update(kwargs)
    text = input_data
    if _is_mapping(input_data):
        text = _pick(input_data, "equation", "reaction", "input", "reactants")
    if text is None or not str(text).strip():
        raise ValueError("Include a reaction equation or reactants.")
    raw = str(text).strip()
    try:
        parsed = reaction_predict.parse_equation(raw)
    except Exception as exc:  # noqa: BLE001 - reported as a clear failure
        raise ValueError(f'Could not read the reaction "{raw}": {exc}') from exc
    if parsed.get("hasArrow") and parsed.get("products"):
        result = thermo.balance_reaction(raw)
        out = dict(result)
        out["predictedProducts"] = False
        return out
    if not parsed.get("reactants"):
        raise ValueError("Enter at least one reactant before the arrow.")
    prediction = predict_products(raw, opts)
    outcome = str(prediction.get("outcome") or "")
    if not prediction.get("ok") or outcome in ("cannot_predict", "error") or prediction.get("cannotPredict"):
        error = prediction.get("error")
        reason = error.get("message") if isinstance(error, dict) else error
        reason = reason or prediction.get("explanation") or prediction.get("reason") or "No built-in reaction rule matches these reactants."
        raise ValueError(
            f'Could not predict products for "{raw}". Write the products after the arrow to balance the equation, '
            f'for example "H2 + O2 -> H2O". ({reason})'
        )
    out = dict(prediction)
    out["predictedProducts"] = True
    return out


def _finalise_net_ionic(result: Any) -> Dict[str, Any]:
    if not isinstance(result, dict):
        return {"ok": False, "error": {"code": "NET_IONIC_FAILED", "message": "Net ionic derivation returned no result."}}
    out = dict(result)
    net = out.get("net_ionic") if isinstance(out.get("net_ionic"), dict) else None
    equation = (net or {}).get("equation") or out.get("equation")
    if equation:
        out["equation"] = equation
    return out


def net_ionic_equation(input_data: Any = None, **kwargs: Any) -> Dict[str, Any]:
    """Complete-ionic and net-ionic form of a molecular equation."""
    if _is_mapping(input_data):
        mapping = dict(input_data)
        if isinstance(mapping.get("equation"), str):
            payload: Any = mapping["equation"]
        else:
            payload = mapping
    else:
        payload = input_data
    try:
        result = reaction_predict.net_ionic_equation(payload)
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": {"code": "NET_IONIC_FAILED", "message": str(exc)}}
    return _finalise_net_ionic(result)


# ---------------------------------------------------------------------------
# Oxidation states and stoichiometry
# ---------------------------------------------------------------------------

def oxidation_states(input_data: Any = None, **kwargs: Any) -> Dict[str, Any]:
    """Oxidation state assignment for a formula or ion."""
    formula = input_data
    if _is_mapping(input_data):
        formula = _pick(input_data, "formula", "species", "input")
    if formula is None:
        raise ValueError("Include a formula or ion.")
    result = oxidation.assign_oxidation_states(str(formula))
    out = dict(result)
    states = result.get("oxidationStates") if isinstance(result, dict) else None
    if states is None and isinstance(result, dict):
        states = result.get("states")
    if states is not None:
        out["states"] = states
    return out


def _normalise_stoichiometry(result: Dict[str, Any]) -> Dict[str, Any]:
    products: Dict[str, float] = {}
    for entry in result.get("products") or []:
        if not isinstance(entry, Mapping):
            continue
        formula = entry.get("formula") or entry.get("species")
        mass = entry.get("mass")
        if mass is None and isinstance(entry.get("theoretical"), Mapping):
            mass = entry["theoretical"].get("mass")
        if formula is not None and mass is not None:
            products[str(formula)] = float(mass)
    excess: Dict[str, float] = {}
    for entry in result.get("excess") or []:
        if not isinstance(entry, Mapping):
            continue
        formula = entry.get("formula") or entry.get("species")
        mass = entry.get("remaining_mass", entry.get("remainingMass"))
        if formula is not None and mass is not None:
            excess[str(formula)] = float(mass)
    limiting = result.get("limiting_species", result.get("limitingSpecies"))
    if limiting is None:
        raw_limiting = result.get("limiting")
        if isinstance(raw_limiting, (list, tuple)):
            limiting = raw_limiting[0] if raw_limiting else None
        elif isinstance(raw_limiting, str):
            limiting = raw_limiting
    return {
        "ok": True,
        "kind": "stoichiometry",
        "equation": result.get("equation"),
        "limiting": limiting,
        "products": products,
        "excess": excess,
        "details": result,
    }


def _normalise_amounts(amounts: Any) -> Any:
    """Accept a species map, a single species object or a list of entries."""
    def fix_entry(entry: Any) -> Any:
        if not _is_mapping(entry):
            return entry
        mapped = dict(entry)
        if "amount" in mapped and "value" not in mapped:
            mapped["value"] = mapped.pop("amount")
        return mapped

    if _is_mapping(amounts):
        if any(key in amounts for key in ("species", "formula", "substance", "name", "atom", "molecule")):
            return [fix_entry(amounts)]
        return {key: (fix_entry(value) if _is_mapping(value) else value) for key, value in amounts.items()}
    if isinstance(amounts, (list, tuple)):
        return [fix_entry(entry) for entry in amounts]
    return amounts


def stoichiometry(input_data: Any = None, given: Any = None, **kwargs: Any) -> Dict[str, Any]:
    """Limiting reagent, product masses and excess remaining for a reaction."""
    if _is_mapping(input_data):
        mapping = dict(input_data)
        equation = mapping.get("equation")
        amounts = _pick(mapping, "given", "reactants", "amounts")
    else:
        equation = input_data
        amounts = given
    if not equation:
        raise ValueError("Include a reaction equation.")
    if amounts is None:
        raise ValueError("Include at least one reactant amount.")
    amounts = _normalise_amounts(amounts)
    result = _stoichiometry.limiting_reagent({"equation": equation, "reactants": amounts})
    return _normalise_stoichiometry(result)


def percent_yield(input_data: Any = None, theoretical: Any = None, **kwargs: Any) -> Dict[str, Any]:
    """Percentage yield from actual and theoretical amounts."""
    if _is_mapping(input_data):
        mapping = dict(input_data)
        actual_value = _pick(mapping, "actual", "actualYield", "actual_yield", "actualMass")
        theoretical_value = _pick(mapping, "theoretical", "theoreticalYield", "theoretical_yield", "theoreticalMass")
    else:
        actual_value = input_data
        theoretical_value = theoretical
    if actual_value is None or theoretical_value is None:
        raise ValueError("Include both actual and theoretical amounts.")
    result = _stoichiometry.percent_yield({"theoretical": theoretical_value, "actual": actual_value})
    out = dict(result)
    if isinstance(out.get("percent"), (int, float)):
        out["value"] = out["percent"]
    return out


# ---------------------------------------------------------------------------
# Acid-base equilibria
# ---------------------------------------------------------------------------

def _concentration_from(mapping: Mapping[str, Any]) -> Any:
    return _pick(mapping, "C", "c", "concentration", "molarity", "molarConcentration")


def strong_acid_ph(input_data: Any = None, concentration: Any = None, **kwargs: Any) -> Dict[str, Any]:
    mapping = dict(input_data) if _is_mapping(input_data) else {}
    value = _concentration_from(mapping) if _is_mapping(input_data) else concentration
    opts = {key: mapping[key] for key in ("protons", "kw", "decimals", "temperatureC", "temperature_c") if key in mapping}
    opts.update(kwargs)
    opts["concentration"] = value
    return acids_bases.strong_acid_ph(opts)


def strong_base_ph(input_data: Any = None, concentration: Any = None, **kwargs: Any) -> Dict[str, Any]:
    mapping = dict(input_data) if _is_mapping(input_data) else {}
    value = _concentration_from(mapping) if _is_mapping(input_data) else concentration
    opts = {key: mapping[key] for key in ("ohCount", "oh_count", "kw", "decimals", "temperatureC", "temperature_c") if key in mapping}
    opts.update(kwargs)
    opts["concentration"] = value
    return acids_bases.strong_base_ph(opts)


def weak_acid_ph(input_data: Any = None, ka: Any = None, **kwargs: Any) -> Dict[str, Any]:
    if _is_mapping(input_data):
        mapping = dict(input_data)
        opts: Dict[str, Any] = {"concentration": _concentration_from(mapping)}
        mapped = _pick(mapping, "ka", "Ka")
        if mapped is not None:
            opts["ka"] = mapped
        pka = _pick(mapping, "pKa", "pka", "p_ka")
        if pka is not None:
            opts["p_ka"] = pka
        for key in ("kw", "decimals", "temperatureC", "temperature_c", "strong", "formula", "name", "id"):
            if key in mapping:
                opts[key] = mapping[key]
        opts.update(kwargs)
    else:
        opts = {"concentration": input_data}
        if ka is not None:
            opts["ka"] = ka
        opts.update(kwargs)
    return acids_bases.weak_acid_ph(opts)


def weak_base_ph(input_data: Any = None, kb: Any = None, **kwargs: Any) -> Dict[str, Any]:
    if _is_mapping(input_data):
        mapping = dict(input_data)
        opts: Dict[str, Any] = {"concentration": _concentration_from(mapping)}
        mapped = _pick(mapping, "kb", "Kb")
        if mapped is not None:
            opts["kb"] = mapped
        pkb = _pick(mapping, "pKb", "pkb", "p_kb")
        if pkb is not None:
            opts["p_kb"] = pkb
        for key in ("kw", "decimals", "temperatureC", "temperature_c", "formula", "name", "id"):
            if key in mapping:
                opts[key] = mapping[key]
        opts.update(kwargs)
    else:
        opts = {"concentration": input_data}
        if kb is not None:
            opts["kb"] = kb
        opts.update(kwargs)
    return acids_bases.weak_base_ph(opts)


def buffer_ph(input_data: Any = None, base: Any = None, pka: Any = None, **kwargs: Any) -> Dict[str, Any]:
    mapping = dict(input_data) if _is_mapping(input_data) else {}
    if _is_mapping(input_data):
        acid_value = _pick(mapping, "acid", "acidConcentration", "acid_concentration", "HA")
        base_value = _pick(mapping, "base", "conjugateBase", "conjugate_base", "conjugateBaseConcentration", "conjugate_base_concentration", "A-")
        pka_value = _pick(mapping, "pKa", "pka", "p_ka")
        ka_value = _pick(mapping, "ka", "Ka")
    else:
        acid_value = input_data
        base_value = base
        pka_value = pka if pka is not None else kwargs.pop("pKa", kwargs.pop("p_ka", None))
        ka_value = kwargs.pop("ka", None)
    opts: Dict[str, Any] = {}
    if acid_value is not None:
        opts["acid_concentration"] = acid_value
    if base_value is not None:
        opts["conjugate_base_concentration"] = base_value
    if pka_value is not None:
        opts["p_ka"] = pka_value
    if ka_value is not None:
        opts["ka"] = ka_value
    for key in ("kw", "decimals", "temperatureC", "temperature_c", "bufferIndex", "buffer_index"):
        if key in mapping:
            opts[key] = mapping[key]
    opts.update(kwargs)
    return acids_bases.buffer_ph(opts)


def titration_strong_ph(input_data: Any = None, acid_volume_ml: Any = None, base_concentration: Any = None, base_volume_ml: Any = None, **kwargs: Any) -> Dict[str, Any]:
    mapping = dict(input_data) if _is_mapping(input_data) else {}
    if _is_mapping(input_data):
        acid_conc = _pick(mapping, "Ca", "acidConcentration", "acid_concentration", "acid")
        acid_vol = _pick(mapping, "Va", "acidVolumeML", "acid_volume_ml", "acidVolume")
        base_conc = _pick(mapping, "Cb", "baseConcentration", "base_concentration", "base")
        base_vol = _pick(mapping, "Vb", "baseVolumeML", "base_volume_ml", "baseVolume")
    else:
        acid_conc = input_data
        acid_vol = acid_volume_ml
        base_conc = base_concentration
        base_vol = base_volume_ml
    opts: Dict[str, Any] = {
        "acid_concentration": acid_conc,
        "acid_volume_ml": acid_vol,
        "base_concentration": base_conc,
        "base_volume_ml": base_vol,
    }
    for key in ("kw", "decimals", "temperatureC", "temperature_c", "volumeUnit", "volume_unit", "ohCount", "oh_count"):
        if key in mapping:
            opts[key] = mapping[key]
    opts.update(kwargs)
    return acids_bases.mix_strong_acid_base(opts)


# ---------------------------------------------------------------------------
# Electrochemistry
# ---------------------------------------------------------------------------

def e_cell(input_data: Any = None, anode: Any = None, **kwargs: Any) -> Dict[str, Any]:
    """Standard cell potential from cell notation or cathode and anode half-reaction notation."""
    mapping = dict(input_data) if _is_mapping(input_data) else {}
    cell_value = None
    if _is_mapping(input_data):
        cathode_value = _pick(mapping, "cathode", "cathodeHalf", "cathode_half", "reduction")
        anode_value = _pick(mapping, "anode", "anodeHalf", "anode_half", "oxidation")
        cell_value = _pick(mapping, "cell", "cellNotation", "cell_notation", "notation")
        temperature = _pick(mapping, "T", "temperature", "temperatureK", "temperature_k")
        if temperature is not None:
            kwargs = {**kwargs, "T": temperature}
    else:
        cathode_value = input_data
        anode_value = anode
        if isinstance(input_data, str) and anode is None and ("||" in input_data or "‖" in input_data):
            cell_value = input_data
            cathode_value = None
            anode_value = None
    if cell_value is not None and cathode_value is None and anode_value is None:
        notation = str(cell_value).replace("‖", "||")
        t_value = kwargs.get("T")
        result = thermo.cell_from_notation(notation, T=t_value) if t_value is not None else thermo.cell_from_notation(notation)
    else:
        result = thermo.cell_potential(cathode_value, anode_value, **kwargs)
    out = dict(result)
    if isinstance(out.get("E0_cell_V"), (int, float)):
        out["value"] = out["E0_cell_V"]
        out["E"] = out["E0_cell_V"]
    return out


def nernst(input_data: Any = None, n: Any = None, q: Any = None, temperature: Any = None, **kwargs: Any) -> Dict[str, Any]:
    """Nernst equation E = E° - (RT/nF) ln Q."""
    if _is_mapping(input_data):
        mapping = dict(input_data)
        params = {
            "E0": _pick(mapping, "E0", "E0_V", "E0_cell_V", "standardPotential"),
            "n": _pick(mapping, "n", "n_electrons", "electrons"),
            "Q": _pick(mapping, "Q", "q", "reactionQuotient"),
            "T": _pick(mapping, "T", "T_K", "temperature", "temperatureK", default=T_STD_K),
        }
        for key in ("equation", "concentrations"):
            if key in mapping:
                params[key] = mapping[key]
        params.update(kwargs)
    else:
        params = {"E0": input_data, "n": n, "Q": q, "T": temperature if temperature is not None else T_STD_K}
        params.update(kwargs)
    result = thermo.nernst(params)
    out = dict(result)
    if isinstance(out.get("E_V"), (int, float)):
        out["value"] = out["E_V"]
        out["E"] = out["E_V"]
    return out


def faraday(input_data: Any = None, time_s: Any = None, electrons: Any = None, molar_mass: Any = None, **kwargs: Any) -> Dict[str, Any]:
    """Electrolysis mass from current, time, electrons per formula unit and molar mass."""
    if _is_mapping(input_data):
        mapping = dict(input_data)
        params: Dict[str, Any] = {
            "current_A": _pick(mapping, "current", "current_A", "currentA", "I"),
            "n": _pick(mapping, "electrons", "n", "electronCount"),
            "molarMass_g_per_mol": _pick(mapping, "molarMass", "molar_mass", "molarMass_g_per_mol", "M"),
        }
        if _pick(mapping, "time_s", "timeS") is not None:
            params["time_s"] = _pick(mapping, "time_s", "timeS")
        elif _pick(mapping, "time") is not None:
            params["time"] = mapping["time"]
            params["time_unit"] = _pick(mapping, "timeUnit", "time_unit", default="s")
        elif _pick(mapping, "minutes", "time_min") is not None:
            params["time_min"] = _pick(mapping, "minutes", "time_min")
        elif _pick(mapping, "hours", "time_h") is not None:
            params["time_h"] = _pick(mapping, "hours", "time_h")
        for key in ("charge_C", "charge", "moles", "moles_electrons", "mass_g", "mass"):
            if key in mapping:
                params[key] = mapping[key]
        params.update(kwargs)
    else:
        params = {"current_A": input_data, "time_s": time_s, "n": electrons, "molarMass_g_per_mol": molar_mass}
        params.update(kwargs)
    result = thermo.faraday(params)
    out = dict(result)
    if isinstance(out.get("mass_g"), (int, float)):
        out["value"] = out["mass_g"]
        out["mass"] = out["mass_g"]
    return out


# ---------------------------------------------------------------------------
# Thermochemistry
# ---------------------------------------------------------------------------

def _formation_lookup(formation: Mapping[str, Any]) -> Dict[str, float]:
    table: Dict[str, float] = {}
    for key, value in formation.items():
        try:
            table[_clean_formula_key(key)] = float(value)
        except (TypeError, ValueError):
            continue
    return table


def hess(input_data: Any = None, formation: Any = None, **kwargs: Any) -> Dict[str, Any]:
    """Hess's law enthalpy from standard formation enthalpies or thermochemical terms."""
    if _is_mapping(input_data):
        mapping = dict(input_data)
        equation = _pick(mapping, "equation", "reaction")
        terms = _pick(mapping, "terms")
        target = _pick(mapping, "target")
        formation_values = _pick(mapping, "formation", "enthalpies", "formationEnthalpies") if formation is None else formation
    else:
        equation = input_data
        terms = kwargs.pop("terms", None)
        target = kwargs.pop("target", None)
        formation_values = formation
    if terms is not None:
        result = thermo.hess_law(terms, target)
        out = dict(result)
        if isinstance(out.get("dH_kJ"), (int, float)):
            out["value"] = out["dH_kJ"]
        return out
    if not equation:
        raise ValueError("Include a reaction equation or a list of thermochemical terms.")
    if not _is_mapping(formation_values):
        raise ValueError("Include standard enthalpies of formation keyed by formula.")
    table = _formation_lookup(formation_values)
    balanced = _balance_terms(str(equation))
    reactants = list(balanced.get("reactants") or [])
    products = list(balanced.get("products") or [])
    coefficients = [float(c) for c in (balanced.get("coefficients") or [])]
    if not reactants or not products or len(coefficients) != len(reactants) + len(products):
        raise ValueError("The reaction could not be balanced for Hess's law.")
    sum_reactants = 0.0
    for index, formula in enumerate(reactants):
        key = _clean_formula_key(formula)
        if key not in table:
            raise ValueError(f"Missing standard enthalpy of formation for {formula}.")
        sum_reactants += coefficients[index] * table[key]
    sum_products = 0.0
    offset = len(reactants)
    for index, formula in enumerate(products):
        key = _clean_formula_key(formula)
        if key not in table:
            raise ValueError(f"Missing standard enthalpy of formation for {formula}.")
        sum_products += coefficients[offset + index] * table[key]
    delta_h = round(sum_products - sum_reactants, 10)
    equation_text = balanced.get("equation") or str(equation)
    return {
        "ok": True,
        "tool": "hess",
        "equation": equation_text,
        "value": delta_h,
        "dH_kJ": delta_h,
        "steps": [
            {"rule": "Balance the reaction", "detail": equation_text},
            {"rule": "Hess's law from formation enthalpies", "detail": "ΔH° = Σ ν ΔHf°(products) − Σ ν ΔHf°(reactants)"},
            {"rule": "Substitute", "detail": f"ΔH° = ({sum_products:g}) − ({sum_reactants:g}) = {delta_h:g} kJ/mol"},
        ],
        "summary": f"ΔH° = {delta_h:g} kJ/mol",
    }


def q_calorimetry(input_data: Any = None, c: Any = None, delta_t: Any = None, **kwargs: Any) -> Dict[str, Any]:
    """Heat exchanged q = m c ΔT."""
    if _is_mapping(input_data):
        mapping = dict(input_data)
        params = {
            "mass_g": _pick(mapping, "mass", "mass_g", "m"),
            "cp_J_per_g_K": _pick(mapping, "c", "cp", "cp_J_per_g_K", "specificHeat"),
            "delta_T_K": _pick(mapping, "deltaT", "delta_T", "delta_T_K", "deltaT_K", "dT"),
            "q_J": _pick(mapping, "q", "q_J", "heat"),
            "heat_capacity_J_per_K": _pick(mapping, "heatCapacity", "heat_capacity", "heat_capacity_J_per_K", "C"),
        }
        params = {k: v for k, v in params.items() if v is not None}
        params.update(kwargs)
    else:
        params = {"mass_g": input_data, "cp_J_per_g_K": c, "delta_T_K": delta_t}
        params = {k: v for k, v in params.items() if v is not None}
        params.update(kwargs)
    result = thermo.calorimetry(params)
    out = dict(result)
    if isinstance(out.get("q_J"), (int, float)):
        out["value"] = out["q_J"]
    return out


def gibbs(input_data: Any = None, d_s: Any = None, temperature: Any = None, **kwargs: Any) -> Dict[str, Any]:
    """Gibbs energy from ΔH, ΔS and temperature."""
    if _is_mapping(input_data):
        mapping = dict(input_data)
        d_h = _pick(mapping, "dH", "dH_kJ", "deltaH", "delta_h")
        d_s_value = _pick(mapping, "dS", "dS_J_per_mol_K", "dS_J_per_K", "deltaS")
        t_value = _pick(mapping, "T", "T_K", "temperature", default=T_STD_K)
    else:
        d_h = input_data
        d_s_value = d_s
        t_value = temperature if temperature is not None else T_STD_K
    result = thermo.gibbs_from_delta_h_delta_s(d_h, d_s_value, t_value, **kwargs)
    out = dict(result)
    if isinstance(out.get("dG_kJ"), (int, float)):
        out["value"] = out["dG_kJ"]
    return out


def equilibrium_from_gibbs(input_data: Any = None, temperature: Any = None, **kwargs: Any) -> Dict[str, Any]:
    """Equilibrium constant K = exp(-ΔG° / (RT))."""
    if _is_mapping(input_data):
        mapping = dict(input_data)
        d_g = _pick(mapping, "dG", "dG_kJ", "deltaG", "delta_g")
        t_value = _pick(mapping, "T", "T_K", "temperature", default=T_STD_K)
    else:
        d_g = input_data
        t_value = temperature if temperature is not None else T_STD_K
    d_g_value = _number(d_g, "dG")
    t_value_k = _number(t_value, "T")
    if t_value_k <= 0:
        raise ValueError("Temperature must be positive (in kelvin).")
    ln_k = -d_g_value * 1000.0 / (R_GAS_J_PER_MOL_K * t_value_k)
    k_value = math.exp(ln_k)
    return {
        "ok": True,
        "tool": "equilibrium_from_gibbs",
        "value": k_value,
        "K": k_value,
        "lnK": ln_k,
        "dG_kJ": d_g_value,
        "T_K": t_value_k,
        "steps": [
            {"rule": "Gibbs energy and equilibrium", "detail": "ΔG° = −RT ln K"},
            {"rule": "Solve for K", "detail": "K = exp(−ΔG° / (RT))"},
            {"rule": "Substitute", "detail": f"K = exp(−({d_g_value:g}×1000)/({R_GAS_J_PER_MOL_K}×{t_value_k:g})) = {k_value:.6g}"},
        ],
        "summary": f"K = {k_value:.6g} at {t_value_k:g} K",
    }


def gibbs_from_k(input_data: Any = None, temperature: Any = None, **kwargs: Any) -> Dict[str, Any]:
    """Standard Gibbs energy change ΔG° = -RT ln K."""
    if _is_mapping(input_data):
        mapping = dict(input_data)
        k_value = _pick(mapping, "K", "k", "equilibriumConstant")
        t_value = _pick(mapping, "T", "T_K", "temperature", default=T_STD_K)
    else:
        k_value = input_data
        t_value = temperature if temperature is not None else T_STD_K
    k_number = _number(k_value, "K")
    t_number = _number(t_value, "T")
    if k_number <= 0:
        raise ValueError("Equilibrium constant K must be positive.")
    if t_number <= 0:
        raise ValueError("Temperature must be positive (in kelvin).")
    delta_g = -R_GAS_J_PER_MOL_K * t_number * math.log(k_number) / 1000.0
    return {
        "ok": True,
        "tool": "gibbs_from_k",
        "value": delta_g,
        "dG_kJ": delta_g,
        "K": k_number,
        "T_K": t_number,
        "steps": [
            {"rule": "Relation between ΔG° and K", "detail": "ΔG° = −RT ln K"},
            {"rule": "Substitute", "detail": f"ΔG° = −({R_GAS_J_PER_MOL_K})({t_number:g}) ln({k_number:g}) = {delta_g:.6g} kJ/mol"},
        ],
        "summary": f"ΔG° = {delta_g:.6g} kJ/mol",
    }


def cell_potential_from_gibbs(input_data: Any = None, n: Any = None, **kwargs: Any) -> Dict[str, Any]:
    """Cell potential E° = -ΔG° / (nF)."""
    if _is_mapping(input_data):
        mapping = dict(input_data)
        d_g = _pick(mapping, "dG", "dG_kJ", "deltaG", "delta_g")
        electrons = _pick(mapping, "n", "electrons", "nElectrons")
    else:
        d_g = input_data
        electrons = n
    d_g_value = _number(d_g, "dG")
    n_value = _number(electrons, "n")
    if n_value <= 0:
        raise ValueError("n (electrons) must be positive.")
    potential = -d_g_value * 1000.0 / (n_value * FARADAY_C_PER_MOL)
    return {
        "ok": True,
        "tool": "cell_potential_from_gibbs",
        "value": potential,
        "E": potential,
        "E_V": potential,
        "dG_kJ": d_g_value,
        "n": n_value,
        "steps": [
            {"rule": "Gibbs energy and cell potential", "detail": "ΔG° = −nFE°"},
            {"rule": "Solve for E°", "detail": "E° = −ΔG° / (nF)"},
            {"rule": "Substitute", "detail": f"E° = −({d_g_value:g}×1000)/({n_value:g}×{FARADAY_C_PER_MOL}) = {potential:.6g} V"},
        ],
        "summary": f"E° = {potential:.6g} V",
    }


# ---------------------------------------------------------------------------
# Contract aliases shared with the browser module
# ---------------------------------------------------------------------------

empiricalFormula = empirical_formula
molecularFormula = molecular_formula
hydrateFormula = hydrate_formula
predictProducts = predict_products
predict_products = predict_products
balanceOrPredict = balance_or_predict
balanceReactionOrPredict = balance_or_predict
balance_or_predict = balance_or_predict
balance_reaction_or_predict = balance_or_predict
netIonic = net_ionic_equation
netIonicEquation = net_ionic_equation
net_ionic = net_ionic_equation
oxidationStates = oxidation_states
assignOxidationStates = oxidation_states
oxidation_state_of = oxidation_states
percentYield = percent_yield
strongAcidPH = strong_acid_ph
strong_acids_ph = strong_acid_ph
phStrongAcid = strong_acid_ph
strongBasePH = strong_base_ph
phStrongBase = strong_base_ph
weakAcidPH = weak_acid_ph
phWeakAcid = weak_acid_ph
weakBasePH = weak_base_ph
phWeakBase = weak_base_ph
bufferPH = buffer_ph
bufferPh = buffer_ph
titrationStrong = titration_strong_ph
titration_strong = titration_strong_ph
titration_ph = titration_strong_ph
eCell = e_cell
e_cell = e_cell
cellPotential = e_cell
standard_cell_potential = e_cell
nernstEquation = nernst
nernst_equation = nernst
faradayLaw = faraday
faraday_law = faraday
electrolysis_mass = faraday
hessLaw = hess
hess_law = hess
reaction_enthalpy = hess
qCalorimetry = q_calorimetry
q_calorimetry = q_calorimetry
calorimetry = q_calorimetry
gibbsFreeEnergy = gibbs
gibbs_free_energy = gibbs
delta_g = gibbs
equilibriumFromGibbs = equilibrium_from_gibbs
equilibrium_from_gibbs = equilibrium_from_gibbs
gibbsFromK = gibbs_from_k
gibbs_from_k = gibbs_from_k
cellPotentialFromGibbs = cell_potential_from_gibbs
cell_potential_from_gibbs = cell_potential_from_gibbs

__all__ = [
    "R_GAS_J_PER_MOL_K",
    "FARADAY_C_PER_MOL",
    "T_STD_K",
    "empirical_formula",
    "molecular_formula",
    "hydrate_formula",
    "empiricalFormula",
    "molecularFormula",
    "hydrateFormula",
    "predict_products",
    "predictProducts",
    "balance_or_predict",
    "balanceOrPredict",
    "balance_reaction_or_predict",
    "balanceReactionOrPredict",
    "net_ionic_equation",
    "netIonic",
    "netIonicEquation",
    "oxidation_states",
    "oxidationStates",
    "stoichiometry",
    "percent_yield",
    "percentYield",
    "strong_acid_ph",
    "strong_base_ph",
    "weak_acid_ph",
    "weak_base_ph",
    "buffer_ph",
    "titration_strong_ph",
    "strongAcidPH",
    "strongBasePH",
    "weakAcidPH",
    "weakBasePH",
    "bufferPH",
    "titrationStrong",
    "e_cell",
    "eCell",
    "nernst",
    "faraday",
    "hess",
    "hessLaw",
    "q_calorimetry",
    "qCalorimetry",
    "gibbs",
    "equilibrium_from_gibbs",
    "equilibriumFromGibbs",
    "gibbs_from_k",
    "gibbsFromK",
    "cell_potential_from_gibbs",
    "cellPotentialFromGibbs",
]
