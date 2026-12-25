"""Electrochemistry cell notation tests: balanced half-reactions and overall equation."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from equation_editor import calculator_tools as ct, chemistry_engine, thermo, tools  # noqa: E402

ct.install()


def call(name: str, args: dict) -> dict:
    return tools.invoke_tool(name, args)


class CellNotationTests(unittest.TestCase):
    def test_copper_silver_cell_balances_half_reactions_and_overall(self) -> None:
        for cell in [
            "Cu | Cu²⁺ ‖ Ag⁺ | Ag",
            "Cu | Cu2+ || Ag+ | Ag",
            "Cu | Cu²⁺ ∥ Ag⁺ | Ag",
            "Cu | Cu²⁺ ¦¦ Ag⁺ | Ag",
        ]:
            with self.subTest(cell=cell):
                result = call("electrochemistry", {"cell": cell})
                self.assertTrue(result["ok"])
                self.assertEqual(result["anode"]["oxidation"], "Cu → Cu²⁺ + 2e⁻")
                self.assertEqual(result["cathode"]["reduction"], "2Ag⁺ + 2e⁻ → 2Ag")
                self.assertEqual(result["overall_equation"], "Cu + 2Ag⁺ → Cu²⁺ + 2Ag")
                self.assertEqual(result["overall_ascii"], "Cu + 2Ag+ -> Cu2+ + 2Ag")
                self.assertEqual(result["overall_latex"], "\\ce{Cu + 2Ag+ -> Cu2+ + 2Ag}")
                self.assertEqual(result["half_reactions"]["oxidation"], "Cu → Cu²⁺ + 2e⁻")
                self.assertEqual(result["half_reactions"]["reduction"], "2Ag⁺ + 2e⁻ → 2Ag")
                self.assertEqual(result["electrons"], 2)
                self.assertAlmostEqual(result["e0_cell"], 0.46, places=6)
                self.assertAlmostEqual(result["delta_g_kj_per_mol"], -88.7665, places=3)
                detail = result["steps"][-1]["detail"]
                self.assertIn("-88766.51 J/mol", detail)
                self.assertIn("-88.767 kJ/mol", detail)
                details = " | ".join(step["detail"] for step in result["steps"])
                self.assertIn("Cu → Cu²⁺ + 2e⁻", details)
                self.assertIn("2Ag⁺ + 2e⁻ → 2Ag", details)
                self.assertIn("Cu + 2Ag⁺ → Cu²⁺ + 2Ag", details)

    def test_unequal_electron_counts_scale_to_common_multiple(self) -> None:
        aluminium = call("electrochemistry", {"cell": "Al | Al3+ || Cu2+ | Cu"})
        self.assertEqual(aluminium["electrons"], 6)
        self.assertEqual(aluminium["anode"]["oxidation"], "2Al → 2Al³⁺ + 6e⁻")
        self.assertEqual(aluminium["cathode"]["reduction"], "3Cu²⁺ + 6e⁻ → 3Cu")
        self.assertEqual(aluminium["overall_equation"], "2Al + 3Cu²⁺ → 2Al³⁺ + 3Cu")
        self.assertAlmostEqual(aluminium["e0_cell"], 2.0, places=6)

        zinc_silver = call("electrochemistry", {"cell": "Zn | Zn²⁺ ‖ Ag⁺ | Ag"})
        self.assertEqual(zinc_silver["electrons"], 2)
        self.assertEqual(zinc_silver["cathode"]["reduction"], "2Ag⁺ + 2e⁻ → 2Ag")
        self.assertEqual(zinc_silver["overall_equation"], "Zn + 2Ag⁺ → Zn²⁺ + 2Ag")
        self.assertAlmostEqual(zinc_silver["e0_cell"], 1.56, places=6)

    def test_couple_arguments_match_the_right_standard_potential(self) -> None:
        copper_silver = call("electrochemistry", {"cathode": "Ag+/Ag", "anode": "Cu2+/Cu"})
        self.assertEqual(copper_silver["overall_equation"], "Cu + 2Ag⁺ → Cu²⁺ + 2Ag")
        self.assertAlmostEqual(copper_silver["e0_cell"], 0.46, places=6)

        iron_zinc = call("electrochemistry", {"cathode": "Fe3+/Fe2+", "anode": "Zn2+/Zn"})
        self.assertAlmostEqual(iron_zinc["e0_cell"], 0.77 - (-0.76), places=6)
        self.assertEqual(iron_zinc["cathode"]["reduction"], "2Fe³⁺ + 2e⁻ → 2Fe²⁺")
        self.assertEqual(iron_zinc["anode"]["oxidation"], "Zn → Zn²⁺ + 2e⁻")
        self.assertEqual(iron_zinc["overall_equation"], "Zn + 2Fe³⁺ → Zn²⁺ + 2Fe²⁺")

        dichromate_iron = call("electrochemistry", {"cathode": "Cr2O7^2-/Cr3+", "anode": "Fe3+/Fe2+"})
        self.assertAlmostEqual(dichromate_iron["e0_cell"], 1.33 - 0.77, places=6)
        self.assertEqual(dichromate_iron["electrons"], 6)
        self.assertEqual(dichromate_iron["cathode"]["reduction"], "Cr₂O₇²⁻ + 14H⁺ + 6e⁻ → 2Cr³⁺ + 7H₂O")
        self.assertEqual(dichromate_iron["anode"]["oxidation"], "6Fe²⁺ → 6Fe³⁺ + 6e⁻")
        self.assertEqual(
            dichromate_iron["overall_equation"],
            "6Fe²⁺ + Cr₂O₇²⁻ + 14H⁺ → 6Fe³⁺ + 2Cr³⁺ + 7H₂O",
        )

        hydrogen_copper = call("electrochemistry", {"cathode": "Cu2+/Cu", "anode": "H+/H2"})
        self.assertEqual(hydrogen_copper["electrons"], 2)
        self.assertEqual(hydrogen_copper["anode"]["oxidation"], "H₂ → 2H⁺ + 2e⁻")
        self.assertEqual(hydrogen_copper["overall_equation"], "H₂ + Cu²⁺ → 2H⁺ + Cu")
        self.assertAlmostEqual(hydrogen_copper["e0_cell"], 0.34, places=6)

    def test_thermo_and_engine_accept_cell_notation(self) -> None:
        for notation in ["Cu | Cu2+ || Ag+ | Ag", "Cu | Cu²⁺ ‖ Ag⁺ | Ag", "Cu | Cu²⁺ ∥ Ag⁺ | Ag"]:
            with self.subTest(notation=notation):
                result = thermo.cell_from_notation(notation)
                self.assertEqual(result["n_electrons"], 2)
                self.assertEqual(result["equation"], "2Ag+ + Cu(s) -> 2Ag(s) + Cu2+")
                self.assertEqual(result["half_reactions"]["oxidation"], "Cu(s) -> Cu2+ + 2e-")
                self.assertEqual(result["half_reactions"]["reduction"], "2Ag+ + 2e- -> 2Ag(s)")
                self.assertAlmostEqual(result["E0_cell_V"], 0.4577, places=4)
                steps = " | ".join(step["detail"] for step in result["steps"])
                self.assertIn("2Ag+ + 2e- -> 2Ag(s)", steps)
                self.assertIn("Cu(s) -> Cu2+ + 2e-", steps)

                engine_result = chemistry_engine.e_cell({"cell": notation})
                self.assertAlmostEqual(engine_result["value"], 0.4577, places=4)
                self.assertEqual(engine_result["half_reactions"]["reduction"], "2Ag+ + 2e- -> 2Ag(s)")
                self.assertEqual(engine_result["half_reactions"]["oxidation"], "Cu(s) -> Cu2+ + 2e-")

        positional = chemistry_engine.e_cell("Cu | Cu²⁺ ‖ Ag⁺ | Ag")
        self.assertAlmostEqual(positional["value"], 0.4577, places=4)
        couple = chemistry_engine.e_cell({"cathode": "Ag+/Ag", "anode": "Cu2+/Cu"})
        self.assertEqual(couple["equation"], "2Ag+ + Cu(s) -> 2Ag(s) + Cu2+")


if __name__ == "__main__":
    unittest.main()
