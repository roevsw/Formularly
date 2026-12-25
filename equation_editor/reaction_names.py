"""Common names for reaction species.

Every name comes from the nomenclature engine (``nomenclature.py``); this
module only adapts reaction results to name records and keeps a single lookup
path for the Python reaction and calculator services.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence

try:  # imported as part of the package
    from . import nomenclature as _nomenclature
except ImportError:  # direct import when equation_editor is on sys.path
    import nomenclature as _nomenclature  # type: ignore


def name_for_formula(formula: Any) -> Optional[str]:
    """Return the common name of a formula, or ``None`` when it cannot be named."""
    text = "" if formula is None else str(formula).strip()
    if not text:
        return None
    try:
        name = _nomenclature.formula_name(text)
    except Exception:  # noqa: BLE001 - naming is best effort
        return None
    if isinstance(name, str) and name.strip():
        return name.strip()
    return None


def names_for(species_list: Sequence[Any]) -> List[str]:
    """Names aligned with a list of formulas or species dictionaries."""
    out: List[str] = []
    for item in species_list or []:
        formula = item if isinstance(item, str) else (item or {}).get("formula") or (item or {}).get("raw") or ""
        out.append(name_for_formula(formula) or str(formula or ""))
    return out


def records_for(species_list: Sequence[Any], coefficients: Sequence[Any] = (),
                states: Sequence[Any] = ()) -> List[Dict[str, Any]]:
    """Product/reactant records with formula, name, coefficient and state."""
    out: List[Dict[str, Any]] = []
    for index, item in enumerate(species_list or []):
        formula = item if isinstance(item, str) else (item or {}).get("formula") or (item or {}).get("raw") or ""
        formula = str(formula or "")
        known = name_for_formula(formula)
        coef = coefficients[index] if index < len(coefficients) and coefficients[index] is not None else 1
        state = states[index] if index < len(states) and states[index] is not None else None
        out.append({
            "formula": formula,
            "name": known or formula,
            "name_known": bool(known),
            "coefficient": int(coef),
            "state": state,
        })
    return out


def annotate_reaction_names(result: Dict[str, Any], *, reactants: Optional[Sequence[Any]] = None,
                            products: Optional[Sequence[Any]] = None,
                            reactant_coefficients: Optional[Sequence[Any]] = None,
                            product_coefficients: Optional[Sequence[Any]] = None,
                            states: Optional[Dict[str, Sequence[Any]]] = None) -> Dict[str, Any]:
    """Attach name arrays and records to a reaction result in place."""
    if not isinstance(result, dict):
        return result
    r_list = list(reactants if reactants is not None else result.get("reactants") or [])
    p_list = list(products if products is not None else result.get("products") or [])
    r_coef = list(reactant_coefficients if reactant_coefficients is not None
                  else result.get("reactant_coefficients") or result.get("reactantCoefficients") or [])
    p_coef = list(product_coefficients if product_coefficients is not None
                  else result.get("product_coefficients") or result.get("productCoefficients") or [])
    state_map = states if states is not None else (result.get("states") or {})
    r_states = list(state_map.get("reactants") or [])
    p_states = list(state_map.get("products") or [])
    result["reactant_names"] = names_for(r_list)
    result["product_names"] = names_for(p_list)
    result["reactant_records"] = records_for(r_list, r_coef, r_states)
    result["product_records"] = records_for(p_list, p_coef, p_states)
    return result


__all__ = ["name_for_formula", "names_for", "records_for", "annotate_reaction_names"]
