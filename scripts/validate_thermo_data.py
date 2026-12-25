#!/usr/bin/env python3
"""Validate data/thermo.json for internal consistency.

Checks:
  * required fields and value types;
  * unique (formula, state) entries and exactly one standard state per formula;
  * Delta_f G° = Delta_f H° - T Delta_f S° at 298.15 K for every species and ion
    (aqueous ions use the conventional H+(aq) = 0 scale);
  * every standard half-reaction is atom- and charge-balanced, its electron
    count matches the tabulated n, and its oxidized/reduced labels occur on the
    correct sides;
  * standard potentials agree with formation Gibbs energies for simple couples
    whose two species are both tabulated (advisory, 0.05 V tolerance);
  * the generated ES module app/js/core/thermo-data.js matches data/thermo.json.

Run:  python3 scripts/validate_thermo_data.py
Exit status is non-zero if any error is found.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from equation_editor import thermo as T  # noqa: E402

DATA = ROOT / "data" / "thermo.json"
T_STD = T.T_STD


def main() -> int:
    errors: list[str] = []
    warnings: list[str] = []
    data = json.loads(DATA.read_text(encoding="utf-8"))
    for key in ("meta", "constants", "species", "reductionPotentials", "specificHeats"):
        if key not in data:
            errors.append(f"missing top-level key '{key}'")
    if errors:
        print("\n".join(errors))
        return 1
    if data != T.THERMO_DATA:
        errors.append("data/thermo.json differs from the data loaded by equation_editor.thermo")

    species = data["species"]
    seen = set()
    by_sig = {}
    s_atom = {}
    for sp in species:
        for key in ("formula", "state", "name", "dHf", "dGf", "S"):
            if key not in sp:
                errors.append(f"species entry missing '{key}': {sp}")
        key = (sp["formula"], sp["state"])
        if key in seen:
            errors.append(f"duplicate species {key}")
        seen.add(key)
        for k in ("dHf", "dGf", "S"):
            if not isinstance(sp[k], (int, float)) or sp[k] != sp[k]:
                errors.append(f"non-numeric {k} for {key}")
        p = T.parse_formula(sp["formula"])
        sig = p["signature"]
        by_sig.setdefault(sig, []).append(sp)
        els = p["elements"]
        if sp["dHf"] == 0 and sp["dGf"] == 0 and p["charge"] == 0 and len(els) == 1:
            el, n = next(iter(els.items()))
            s_atom[el] = sp["S"] / n

    for sig, entries in by_sig.items():
        std = [e for e in entries if e.get("standard")]
        if len(std) != 1:
            errors.append(f"signature {sig} has {len(std)} standard states (expected 1)")

    # Formation Gibbs energy consistency
    max_err = 0.0
    max_species = ""
    for sp in species:
        if sp["dHf"] == 0 and sp["dGf"] == 0:
            continue
        p = T.parse_formula(sp["formula"])
        els = p["elements"]
        h = els.get("H", 0)
        z = p["charge"]
        missing = [el for el in els if el != "H" and el not in s_atom]
        if missing:
            errors.append(f"no standard-state entropy for element(s) {missing} in {sp['formula']}")
            continue
        sum_other = sum(n * s_atom[el] for el, n in els.items() if el != "H")
        dSf = sp["S"] + (z - h) * s_atom["H"] - sum_other
        dG_calc = sp["dHf"] - T_STD * dSf / 1000.0
        err = abs(dG_calc - sp["dGf"])
        if err > max_err:
            max_err, max_species = err, f"{sp['formula']}({sp['state']})"
        if err > 2.0:
            errors.append(
                f"Delta_f G inconsistency for {sp['formula']}({sp['state']}): "
                f"table {sp['dGf']} vs from H/S {dG_calc:.2f} kJ/mol"
            )

    # Half-reactions
    pot_ids = set()
    F = data["constants"]["F_C_per_mol"]
    for pot in data["reductionPotentials"]:
        for key in ("id", "half_reaction", "E0_V", "n", "oxidized", "reduced"):
            if key not in pot:
                errors.append(f"potential entry missing '{key}': {pot}")
                continue
        if pot["id"] in pot_ids:
            errors.append(f"duplicate potential id {pot['id']}")
        pot_ids.add(pot["id"])
        try:
            hr = T._parse_half_reaction(pot["half_reaction"])
        except T.ThermoError as exc:
            errors.append(f"half-reaction invalid for {pot['id']}: {exc}")
            continue
        if hr["n_electrons"] != pot["n"]:
            errors.append(f"electron count {hr['n_electrons']} != n {pot['n']} for {pot['id']}")
        left_sigs = {p["signature"] for p, _ in hr["left"]}
        right_sigs = {p["signature"] for p, _ in hr["right"]}
        ox_sig = T.parse_formula(pot["oxidized"])["signature"]
        red_sig = T.parse_formula(pot["reduced"])["signature"]
        if ox_sig not in left_sigs:
            errors.append(f"{pot['id']}: oxidized species '{pot['oxidized']}' not on the reactant side")
        if red_sig not in right_sigs:
            errors.append(f"{pot['id']}: reduced species '{pot['reduced']}' not on the product side")

        # Advisory: compare each half-reaction with formation Gibbs energies
        # where every species is tabulated at 298.15 K.
        by_sig_state = {(e["formula"], e["state"]): e for e in species}
        dG = 0.0
        complete = True
        for side, sign in ((hr["left"], -1.0), (hr["right"], 1.0)):
            for p, coef in side:
                entry = None
                if p["state"] is not None:
                    entry = by_sig_state.get((p["formula"], p["state"]))
                else:
                    std = [e for e in by_sig.get(p["signature"], []) if e.get("standard")]
                    entry = std[0] if len(std) == 1 else None
                if entry is None:
                    complete = False
                    break
                dG += sign * coef * entry["dGf"] * 1000.0
            if not complete:
                break
        if complete:
            e_calc = -dG / (hr["n_electrons"] * F)
            if abs(e_calc - pot["E0_V"]) > 0.05:
                warnings.append(
                    f"{pot['id']}: E° = {pot['E0_V']} V but formation Gibbs energies give {e_calc:.3f} V"
                )

    # Specific heats
    cp_names = set()
    for cp in data["specificHeats"]:
        if cp["substance"] in cp_names:
            errors.append(f"duplicate specific heat '{cp['substance']}'")
        cp_names.add(cp["substance"])
        if not (cp["cp_J_per_g_K"] > 0):
            errors.append(f"non-positive heat capacity for {cp['substance']}")

    # Generated JS module sync
    js_path = ROOT / "app" / "js" / "core" / "thermo-data.js"
    if not js_path.is_file():
        errors.append("app/js/core/thermo-data.js is missing; run scripts/build_data_modules.py")
    else:
        text = js_path.read_text(encoding="utf-8")
        start_marker = "const THERMO_DATA = "
        end_marker = ";\n\nexport default THERMO_DATA;"
        if start_marker not in text or end_marker not in text:
            errors.append("app/js/core/thermo-data.js has an unexpected format")
        else:
            try:
                js_data = json.loads(text[text.index(start_marker) + len(start_marker):text.index(end_marker)])
                if js_data != data:
                    errors.append("app/js/core/thermo-data.js is out of sync with data/thermo.json")
            except json.JSONDecodeError as exc:
                errors.append(f"app/js/core/thermo-data.js is not valid JSON: {exc}")

    print(f"species: {len(species)}; potentials: {len(data['reductionPotentials'])}; specific heats: {len(data['specificHeats'])}")
    print(f"max |Delta_f G(table) - Delta_f G(from H,S)| = {max_err:.2f} kJ/mol ({max_species})")
    for w in warnings:
        print("warning:", w)
    if errors:
        print(f"FAILED with {len(errors)} error(s):")
        for e in errors:
            print(" error:", e)
        return 1
    print("OK: data/thermo.json is internally consistent")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
