"""Cross-language parity tests for the unified chemistry engine."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from equation_editor import chemistry_engine as engine  # noqa: E402

REQUESTS = [
    ("empiricalFormula", {"percent": {"C": 40.0, "H": 6.7, "O": 53.3}}),
    ("empiricalFormula", {"combustion": {"sampleMass": 0.1, "co2Mass": 0.1466, "h2oMass": 0.06}}),
    ("molecularFormula", {"empirical": "C4H5N2O", "molarMass": 194.19}),
    ("hydrateFormula", {"anhydrousFormula": "MgSO4", "anhydrousMass": 0.48836, "waterMass": 0.51164}),
    ("predictProducts", {"reactants": "CH4 + O2"}),
    ("predictProducts", {"reactants": "AgNO3 + NaCl"}),
    ("predictProducts", {"reactants": "BaCl2 + Na2SO4"}),
    ("predictProducts", {"reactants": "KClO3", "condition": "heat"}),
    ("predictProducts", {"reactants": "Cu + HCl"}),
    ("netIonic", {"equation": "AgNO3 + NaCl -> AgCl + NaNO3"}),
    ("netIonic", {"equation": "HCl + NaOH -> NaCl + H2O"}),
    ("netIonic", {"equation": "Zn + CuSO4 -> ZnSO4 + Cu"}),
    ("oxidationStates", {"formula": "KMnO4"}),
    ("oxidationStates", {"formula": "Cr2O7^2-"}),
    ("oxidationStates", {"formula": "Na2S2O3"}),
    ("stoichiometry", {"equation": "2H2 + O2 -> 2H2O", "given": {"H2": 10.0, "O2": 32.0}}),
    ("stoichiometry", {"equation": "CaCO3 -> CaO + CO2", "given": {"CaCO3": 100.0}}),
    ("percentYield", {"actual": 30.0, "theoretical": 36.0}),
    ("strongAcidPH", {"C": 0.01}),
    ("strongBasePH", {"C": 0.01}),
    ("weakAcidPH", {"C": 0.1, "Ka": 1.8e-5}),
    ("weakBasePH", {"C": 0.1, "Kb": 1.8e-5}),
    ("bufferPH", {"acid": 0.2, "base": 0.1, "pKa": 4.7447}),
    ("titrationStrong", {"Ca": 0.1, "Va": 25.0, "Cb": 0.1, "Vb": 40.0}),
    ("eCell", {"cathode": "Cu2+/Cu", "anode": "Zn2+/Zn"}),
    ("nernst", {"E0": 1.1, "n": 2, "Q": 10.0}),
    ("faraday", {"current": 2.0, "time": 1800.0, "electrons": 2, "molarMass": 63.546}),
    ("hess", {"equation": "CH4 + 2O2 -> CO2 + 2H2O", "formation": {"CH4": -74.81, "O2": 0.0, "CO2": -393.51, "H2O": -285.83}}),
    ("qCalorimetry", {"mass": 100.0, "c": 4.184, "deltaT": 10.0}),
    ("gibbs", {"dH": 100.0, "dS": 200.0, "T": 298.15}),
    ("equilibriumFromGibbs", {"dG": -50.0, "T": 298.15}),
    ("gibbsFromK", {"K": 100000.0, "T": 298.15}),
    ("cellPotentialFromGibbs", {"dG": -212.3, "n": 2}),
]


def find_node() -> str | None:
    env = os.environ.get("NODE")
    if env and Path(env).is_file():
        return env
    found = shutil.which("node")
    if found:
        return found
    candidates = [
        Path.home() / ".local" / "node" / "bin" / "node",
        ROOT.parent / ".local" / "node" / "bin" / "node",
        Path(r"C:\Program Files\nodejs\node.exe"),
    ]
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    return None


def normalise(capability: str, result: object) -> object:
    if not isinstance(result, dict):
        return result
    if capability in ("empiricalFormula", "molecularFormula", "hydrateFormula"):
        return result.get("formula")
    if capability == "predictProducts":
        return {
            "equation": result.get("equation"),
            "type": result.get("type"),
            "noReaction": bool(result.get("noReaction")),
        }
    if capability == "netIonic":
        return result.get("equation")
    if capability == "oxidationStates":
        return result.get("states")
    if capability == "stoichiometry":
        return {
            "limiting": result.get("limiting"),
            "products": result.get("products"),
            "excess": result.get("excess"),
        }
    if capability == "percentYield":
        return result.get("percent")
    if capability in ("strongAcidPH", "strongBasePH", "weakAcidPH", "weakBasePH", "bufferPH", "titrationStrong"):
        return result.get("pH")
    return result.get("value")


def same(left: object, right: object) -> bool:
    if isinstance(left, bool) or isinstance(right, bool):
        return left is right
    if isinstance(left, (int, float)) and isinstance(right, (int, float)):
        return abs(float(left) - float(right)) <= 1e-9 * max(1.0, abs(float(right)))
    if isinstance(left, dict) and isinstance(right, dict):
        return set(left) == set(right) and all(same(left[key], right[key]) for key in left)
    if isinstance(left, (list, tuple)) and isinstance(right, (list, tuple)):
        return len(left) == len(right) and all(same(a, b) for a, b in zip(left, right))
    return left == right


class ParityTests(unittest.TestCase):
    def test_javascript_and_python_engines_agree(self) -> None:
        node = find_node()
        runner = ROOT / "tests" / "js" / "chemistry-engine-parity-runner.mjs"
        if not node:
            self.skipTest("node executable not found")
        if not runner.is_file():
            self.skipTest("parity runner not found")
        payload = [{"capability": capability, "input": data} for capability, data in REQUESTS]
        completed = subprocess.run(
            [node, str(runner)],
            input=json.dumps(payload),
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        results = json.loads(completed.stdout)
        self.assertEqual(len(results), len(REQUESTS))
        for (capability, data), entry in zip(REQUESTS, results):
            with self.subTest(capability=capability, data=data):
                self.assertTrue(entry.get("ok"), entry.get("error"))
                python_result = getattr(engine, capability)(data)
                self.assertTrue(
                    same(normalise(capability, python_result), normalise(capability, entry["result"])),
                    f"{normalise(capability, python_result)!r} != {normalise(capability, entry['result'])!r}",
                )


if __name__ == "__main__":
    unittest.main()
