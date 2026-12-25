#!/usr/bin/env python3
"""End-to-end checks for the chemistry calculator panel and core.

The runner serves the repository's web app on a local port and drives it with
a headless browser. It checks the calculation engine, every panel section, the
editor round trip, copy actions, keyboard navigation, theming and error states.
"""
from __future__ import annotations

import sys
import functools
import http.server
import threading
from pathlib import Path

_E2E_DIR = Path(__file__).resolve().parent
if str(_E2E_DIR) not in sys.path:
    sys.path.insert(0, str(_E2E_DIR))
from server_support import route_fixtures_async, route_fixtures_sync, running_server, server_summary  # noqa: E402

try:
    from playwright.sync_api import sync_playwright
except Exception as exc:  # pragma: no cover - environment check
    print(f"Playwright is required to run this suite: {exc}")
    raise SystemExit(2)

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]


class QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


ENGINE_SCRIPT = r"""
async () => {
  const m = await import('./js/core/chem-calculator.js');
  const out = {};
  const run = (name, fn) => {
    try { out[name] = fn(); }
    catch (e) { out[name] = { __error: e.message }; }
  };
  const val = (name, fn) => { const r = fn(); return r && typeof r === 'object' && '__error' in r ? r.__error : r; };

  run('parseFe2', () => { const s = m.parseSpecies('Fe2+'); return { charge: s.charge, elements: s.elements }; });
  run('parseFeCaret', () => { const s = m.parseSpecies('Fe^{2+}'); return { charge: s.charge, elements: s.elements }; });
  run('parseFeSpaced', () => { const s = m.parseSpecies('Fe^{2 + }'); return { charge: s.charge, elements: s.elements }; });
  run('parsePermanganate', () => { const s = m.parseSpecies('MnO4^-'); return { charge: s.charge, elements: s.elements }; });
  run('parseSulfate', () => { const s = m.parseSpecies('SO4^{2-}'); return { charge: s.charge, elements: s.elements }; });

  run('molarMassH2O', () => m.molarMass('H2O').value);
  run('molarMassNaCl', () => m.molarMass('NaCl').value);
  run('molarMassCaCO3', () => m.molarMass('CaCO3').value);
  run('molarMassHydrate', () => m.molarMass('CuSO4·5H2O').value);
  run('percentH2O', () => m.percentComposition('H2O').composition.map(c => [c.element, c.percent.toFixed(2)]));
  run('empiricalCH2O', () => m.empiricalFormula({ C: 40.0, H: 6.7, O: 53.3 }).formula);

  run('balanceWater', () => m.balanceReaction('H2 + O2 -> H2O').equation);
  run('balanceCombustion', () => m.predictProducts('CH4 + O2').equation);
  run('balanceNeutralisation', () => m.predictProducts('HCl + NaOH').equation);
  run('balanceZinc', () => m.predictProducts('Zn + CuSO4').equation);
  run('balanceSilver', () => m.predictProducts('AgNO3 + NaCl').equation);
  run('balanceSodiumWater', () => m.predictProducts('Na + H2O').equation);
  run('balanceCalciumCarbonate', () => m.predictProducts('CaCO3').equation);
  run('balancePermanganate', () => m.predictProducts('MnO4^- + Fe2+ + H+').equation);
  run('balancePermanganateCaret', () => m.predictProducts('MnO4^{-} + Fe^{2+} + H^{+}').equation);
  run('noReactionCopper', () => { const r = m.predictProducts('Cu + HCl'); return { noReaction: !!r.noReaction, explanation: r.explanation }; });
  run('netIonicSilver', () => m.netIonicEquation('AgNO3 + NaCl').equation);
  run('netIonicWater', () => m.netIonicEquation('HCl + NaOH').equation);
  run('netIonicZinc', () => m.netIonicEquation(m.predictProducts('Zn + CuSO4')).equation);
  run('netIonicCarbonate', () => m.netIonicEquation(m.predictProducts('CaCO3 (heat)')).equation);
  run('unknownReactionError', () => { try { m.predictProducts('XeF6 + Au'); return 'no-error'; } catch (e) { return e.message; } });

  run('stoichH2', () => {
    const r = m.stoichiometry({ equation: '2H2 + O2 -> 2H2O', amounts: [{ species: 'H2', amount: 4.0, unit: 'g' }], target: 'H2O' });
    return { display: r.target.display, limiting: r.limiting.species };
  });
  run('stoichLimiting', () => {
    const r = m.stoichiometry({ equation: '2H2 + O2 -> 2H2O', amounts: [{ species: 'H2', amount: 10.0, unit: 'g' }, { species: 'O2', amount: 32.0, unit: 'g' }], target: 'H2O' });
    return { display: r.target.display, limiting: r.limiting.species, excess: r.excess.map(e => [e.species, e.excessFormatted]) };
  });
  run('dilution', () => m.dilution({ c1: 2.0, v1: 50, c2: 0.50, v2: '' }).formatted);
  run('phStrong', () => m.ph({ concentration: 0.010, type: 'strong-acid' }).formatted);
  run('phWeak', () => { const r = m.ph({ concentration: 0.10, type: 'weak-acid', ka: 1.8e-5 }); return { formatted: r.formatted, approx: r.approximationPH.toFixed(2) }; });
  run('gasVolume', () => { const r = m.gasLaw({ n: 1.00, T: 273.15, P: 1.0 }); return { formatted: r.formatted, value: r.value }; });
  run('gasSolvePressure', () => { const r = m.gasLaw({ V: 22.4, n: 1.0, T: 273.15 }); return { unknown: r.unknown, value: r.value }; });
  run('oxidationMn', () => m.oxidationStates('KMnO4', 'Mn').formatted);
  run('oxidationCr', () => m.oxidationStates('K2Cr2O7', 'Cr').formatted);
  run('oxidationPeroxide', () => m.oxidationStates('H2O2', 'O').formatted);
  run('oxidationAmmonium', () => m.oxidationStates('NH4+', 'N').formatted);
  run('oxidationPerchlorate', () => m.oxidationStates('KClO4', 'Cl').formatted);
  run('electrochemZnCu', () => { const r = m.electrochemistry({ cell: 'Zn | Zn2+ || Cu2+ | Cu' }); return { formatted: r.formatted, eCell: r.eCell, n: r.electrons }; });
  run('electrochemCuAg', () => { const r = m.electrochemistry({ cell: 'Cu | Cu2+ || Ag+ | Ag' }); return { formatted: r.formatted, eCell: r.eCell }; });
  run('redoxAnalysis', () => m.redoxAnalysis('Zn + CuSO4 -> ZnSO4 + Cu'));
  return out;
}
"""


def assert_eq(actual, expected, label):
    if actual != expected:
        raise AssertionError(f"{label}: expected {expected!r}, got {actual!r}")


def assert_in(needle, haystack, label):
    if needle not in haystack:
        raise AssertionError(f"{label}: {needle!r} not found in {haystack!r}")


def run() -> None:
    passed = 0

    def check(fn, label):
        nonlocal passed
        fn()
        passed += 1
        print(f"  ok  {label}")

    with running_server(REPO, label="chem_calculator") as srv:
        print(server_summary(srv))
        base = srv.base
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            context = browser.new_context(service_workers="block", viewport={"width": 1400, "height": 900})
            context.grant_permissions(["clipboard-read", "clipboard-write"])
            page = context.new_page()
            page_errors = []
            page.on("pageerror", lambda err: page_errors.append(str(err)))
            page.goto(f"{base}/app/index.html")
            page.wait_for_selector("#chem-calc-root [data-chem-tab]", state="attached", timeout=15000)
            page.wait_for_timeout(1200)

            # ----------------------------------------------------------------
            # Core calculation checks
            # ----------------------------------------------------------------
            res = page.evaluate(ENGINE_SCRIPT)

            def engine_checks():
                assert_eq(res["parseFe2"], {"charge": 2, "elements": {"Fe": 1}}, "Fe2+ charge")
                assert_eq(res["parseFeCaret"]["charge"], 2, "Fe^{2+} charge")
                assert_eq(res["parseFeSpaced"]["charge"], 2, "Fe^{2 + } charge")
                assert_eq(res["parsePermanganate"], {"charge": -1, "elements": {"Mn": 1, "O": 4}}, "MnO4^- charge")
                assert_eq(res["parseSulfate"], {"charge": -2, "elements": {"S": 1, "O": 4}}, "SO4^2- charge")
                assert_eq(res["molarMassH2O"], "18.015", "molar mass H2O")
                assert_eq(res["molarMassNaCl"], "58.44", "molar mass NaCl")
                assert_eq(res["molarMassCaCO3"], "100.09", "molar mass CaCO3")
                assert_eq(res["molarMassHydrate"], "249.68", "molar mass hydrate")
                assert_eq(res["percentH2O"], [["H", "11.19"], ["O", "88.81"]], "percent composition H2O")
                assert_eq(res["empiricalCH2O"], "CH2O", "empirical formula")
                assert_eq(res["balanceWater"], "2H2 + O2 → 2H2O", "balance water")
                assert_eq(res["balanceCombustion"], "CH4 + 2O2 → CO2 + 2H2O", "combustion")
                assert_eq(res["balanceNeutralisation"], "HCl + NaOH → NaCl + H2O", "neutralisation")
                assert_eq(res["balanceZinc"], "Zn + CuSO4 → ZnSO4 + Cu", "zinc replacement")
                assert_eq(res["balanceSilver"], "AgNO3 + NaCl → AgCl(s) + NaNO3", "silver chloride precipitation")
                assert_eq(res["balanceSodiumWater"], "2Na + 2H2O → 2NaOH + H2", "sodium + water")
                assert_eq(res["balanceCalciumCarbonate"], "CaCO3 → CaO + CO2", "carbonate decomposition")
                assert_in("MnO4^- + 5Fe2+ + 8H+", res["balancePermanganate"], "permanganate redox")
                assert_eq(res["balancePermanganateCaret"], res["balancePermanganate"], "caret form redox")
                assert res["noReactionCopper"]["noReaction"] is True, "copper + HCl no reaction"
                assert_in("below hydrogen", res["noReactionCopper"]["explanation"], "no reaction explanation")
                assert_eq(res["netIonicSilver"], "Ag⁺ + Cl⁻ → AgCl(s)", "net ionic silver chloride")
                assert_eq(res["netIonicWater"], "H⁺ + OH⁻ → H2O", "net ionic neutralisation")
                assert_eq(res["netIonicZinc"], "Zn + Cu²⁺ → Zn²⁺ + Cu", "net ionic zinc displacement")
                assert_eq(res["netIonicCarbonate"], "CaCO3 → CaO + CO2", "net ionic calcium carbonate decomposition")
                assert_in("Cannot predict", res["unknownReactionError"], "unknown reaction error")
                assert_eq(res["stoichH2"], {"display": "35.7 g H₂O", "limiting": "H2"}, "stoichiometry mass")
                assert_eq(res["stoichLimiting"]["display"], "36.0 g H₂O", "limiting yield")
                assert_eq(res["stoichLimiting"]["limiting"], "O2", "limiting reagent")
                assert_in("H2", [x[0] for x in res["stoichLimiting"]["excess"]], "excess H2 reported")
                assert_eq(res["dilution"], "200 mL", "dilution")
                assert_eq(res["phStrong"], "pH = 2.00", "strong acid pH")
                assert_eq(res["phWeak"], {"formatted": "pH = 2.88", "approx": "2.87"}, "weak acid pH")
                assert_eq(res["gasVolume"]["formatted"], "V = 22.4 L", "gas law volume")
                assert abs(res["gasVolume"]["value"] - 22.414) < 0.01, "gas law numeric volume"
                assert_eq(res["gasSolvePressure"]["unknown"], "P", "gas law missing unknown")
                assert_eq(res["oxidationMn"], "Mn: +7", "Mn oxidation state")
                assert_eq(res["oxidationCr"], "Cr: +6", "Cr oxidation state")
                assert_eq(res["oxidationPeroxide"], "O: -1", "peroxide oxidation state")
                assert_eq(res["oxidationAmmonium"], "N: -3", "ammonium oxidation state")
                assert_eq(res["oxidationPerchlorate"], "Cl: +7", "perchlorate oxidation state")
                assert_eq(res["electrochemZnCu"], {"formatted": "E°cell = 1.10 V", "eCell": 1.1, "n": 2}, "E°cell Zn/Cu")
                assert abs(res["electrochemCuAg"]["eCell"] - 0.46) < 1e-9, "E°cell Cu/Ag"
                assert_eq(res["redoxAnalysis"]["oxidised"], ["Zn"], "redox oxidised")
                assert_eq(res["redoxAnalysis"]["reduced"], ["Cu"], "redox reduced")

            check(engine_checks, "calculation engine acceptance values")

            # ----------------------------------------------------------------
            # Panel structure, accessibility and keyboard navigation
            # ----------------------------------------------------------------
            page.click('.mode-tab[data-panel="chemistry"]')
            page.wait_for_selector("#chem-calc-root .chem-calc-result, #chem-calc-root [data-chem-output]")

            def structure_checks():
                tabs = page.locator(".chem-calc-tab")
                assert tabs.count() == 9, f"expected 9 tabs, got {tabs.count()}"
                for i in range(tabs.count()):
                    assert tabs.nth(i).inner_text().strip(), "tab must have a text label"
                assert page.get_attribute(".chem-calc-tabs", "role") == "tablist"
                assert page.get_attribute("[data-chem-output]", "aria-live") == "polite"
                # Every form control has an associated label.
                unlabeled = page.evaluate(
                    """() => [...document.querySelectorAll('.chem-calc input, .chem-calc select, .chem-calc textarea')]
                        .filter(el => !(el.id && document.querySelector(`label[for="${el.id}"]`)) && !el.getAttribute('aria-label'))
                        .map(el => el.dataset.field || el.id || el.tagName)"""
                )
                assert unlabeled == [], f"unlabeled controls: {unlabeled}"
                # Every tab controls an existing panel.
                controls = page.evaluate(
                    "() => [...document.querySelectorAll('.chem-calc-tab')].map(b => [b.getAttribute('aria-controls'), !!document.getElementById(b.getAttribute('aria-controls'))])"
                )
                assert all(ok for _, ok in controls), f"missing tab panels: {controls}"
                # All buttons have visible text.
                empty_buttons = page.evaluate(
                    "() => [...document.querySelectorAll('.chem-calc button')].filter(b => !b.textContent.trim()).map(b => b.outerHTML)"
                )
                assert empty_buttons == [], f"buttons without text: {empty_buttons}"

            check(structure_checks, "panel markup, labels and ARIA wiring")

            def keyboard_checks():
                page.focus('[data-chem-tab="reaction"]')
                page.keyboard.press("ArrowRight")
                assert_eq(page.locator(".chem-calc-tab.active").inner_text(), "Molar mass", "ArrowRight tab")
                assert page.evaluate("document.activeElement?.dataset?.chemTab") == "molar-mass", "focus follows ArrowRight"
                page.keyboard.press("End")
                assert_eq(page.locator(".chem-calc-tab.active").inner_text(), "Structure", "End tab")
                page.keyboard.press("Home")
                assert_eq(page.locator(".chem-calc-tab.active").inner_text(), "Reaction", "Home tab")

            check(keyboard_checks, "keyboard navigation across tabs")

            # ----------------------------------------------------------------
            # Panel section checks
            # ----------------------------------------------------------------
            def output_text():
                page.wait_for_timeout(120)
                return page.locator("[data-chem-output]").inner_text()

            def reaction_checks():
                page.click('[data-chem-tab="reaction"]')
                page.fill('[data-field="reaction"]', "CH4 + O2")
                page.click('[data-chem-calc-action="predict"]')
                text = output_text()
                assert_in("CH₄ + 2O₂ → CO₂ + 2H₂O", text, "combustion UI result")
                assert_in("Combustion", text, "reaction type")
                assert page.locator("[data-chem-output] svg.eqe-svg").count() >= 1, "reaction preview SVG"
                assert page.locator("[data-chem-extra]").count() == 0, "molecular combustion has no net ionic extra"

                page.fill('[data-field="reaction"]', "AgNO3 + NaCl")
                page.click('[data-chem-calc-action="predict"]')
                text = output_text()
                assert_in("AgNO₃ + NaCl → AgCl(s) + NaNO₃", text, "precipitation UI result")
                assert_in("Ag⁺ + Cl⁻ → AgCl(s)", text, "net ionic extra shown")
                assert page.locator("[data-chem-extra]").count() == 1, "net ionic extra card"
                assert page.locator("[data-chem-output] svg.eqe-svg").count() >= 1, "net ionic typeset"

                page.fill('[data-field="reaction"]', "CaCO3 (heat)")
                page.click('[data-chem-calc-action="net-ionic"]')
                text = output_text()
                assert_in("CaCO₃ → CaO + CO₂", text, "carbonate decomposition net ionic UI")
                assert_in("No ions", text, "no-ions status")
                assert "O²⁻" not in text and "O^2-" not in text, "solid oxide is not split into ions"

                page.fill('[data-field="reaction"]', "Cu + HCl")
                page.click('[data-chem-calc-action="predict"]')
                text = output_text()
                assert_in("No reaction", text, "no reaction UI")
                assert_in("below hydrogen", text, "no reaction explanation")
                assert page.locator('[data-chem-calc-action="insert"]').count() == 0, "no insertion for no reaction"

                page.fill('[data-field="reaction"]', "")
                page.click('[data-chem-calc-action="predict"]')
                assert page.locator(".chem-calc-error[role=alert]").count() == 1, "error alert rendered"
                assert_in("Enter a reaction", page.locator(".chem-calc-error").inner_text(), "clear error message")
                page.click('[data-chem-calc-action="balance"]')
                assert page.locator(".chem-calc-error[role=alert]").count() == 1, "balance error remains explicit"

            check(reaction_checks, "reaction prediction, no-reaction and error states")

            def notation_checks():
                page.click('[data-chem-tab="reaction"]')
                page.fill('[data-field="reaction"]', "MnO4^- + Fe2+ + H+ ->")
                page.click('[data-chem-calc-action="predict"]')
                page.wait_for_timeout(150)
                preview_text = page.evaluate(
                    "() => [...document.querySelectorAll('[data-chem-output] svg.eqe-svg text')].map(t => t.textContent).join('')"
                )
                assert "^" not in preview_text, f"caret leaked into preview: {preview_text}"
                assert "MnO4−" in preview_text, f"permanganate charge not typeset as superscript: {preview_text}"
                page.click('[data-chem-tab="molar-mass"]')
                page.fill('[data-field="mm-formula"]', "MnO4^-")
                page.click('[data-chem-calc-action="molar-mass"]')
                page.wait_for_timeout(150)
                preview_text = page.evaluate(
                    "() => [...document.querySelectorAll('[data-chem-output] svg.eqe-svg text')].map(t => t.textContent).join('')"
                )
                assert "^" not in preview_text, f"caret leaked into molar-mass preview: {preview_text}"
                assert "MnO4−" in preview_text, f"permanganate preview wrong: {preview_text}"
                assert "118.93" in preview_text, f"molar mass preview missing value: {preview_text}"

            check(notation_checks, "typeset charges without literal carets in previews")

            def molar_mass_checks():
                page.click('[data-chem-tab="molar-mass"]')
                for formula, expected in [("H2O", "18.015 g/mol"), ("NaCl", "58.44 g/mol"), ("CaCO3", "100.09 g/mol")]:
                    page.fill('[data-field="mm-formula"]', formula)
                    page.click('[data-chem-calc-action="molar-mass"]')
                    assert_in(expected, output_text(), f"molar mass {formula}")
                    assert page.locator("[data-chem-output] svg.eqe-svg").count() >= 1, f"molar mass preview {formula}"
                page.fill('[data-field="mm-formula"]', "H2O")
                page.click('[data-chem-calc-action="percent-composition"]')
                text = output_text()
                assert_in("11.19", text, "percent H")
                assert_in("88.81", text, "percent O")
                page.fill('[data-field="empirical-input"]', "C:40.0, H:6.7, O:53.3")
                page.click('[data-chem-calc-action="empirical-formula"]')
                assert_in("CH2O", output_text(), "empirical formula UI")

            check(molar_mass_checks, "molar mass, percent composition and empirical formula")

            def stoichiometry_checks():
                page.click('[data-chem-tab="stoichiometry"]')
                page.fill('[data-field="stoich-equation"]', "2H2 + O2 -> 2H2O")
                page.fill('[data-field="stoich-species-1"]', "H2")
                page.fill('[data-field="stoich-amount-1"]', "4.0")
                page.fill('[data-field="stoich-species-2"]', "")
                page.fill('[data-field="stoich-amount-2"]', "")
                page.fill('[data-field="stoich-target"]', "H2O")
                page.fill('[data-field="stoich-yield"]', "")
                page.click('[data-chem-calc-action="stoichiometry"]')
                text = output_text()
                assert_in("35.7 g H₂O", text, "stoichiometry 4 g H2")
                assert_in("Limiting reagent: H2", text, "limiting H2")
                assert page.locator("[data-chem-extra]").count() == 1, "calculated mass extra"

                page.fill('[data-field="stoich-amount-1"]', "10.0")
                page.fill('[data-field="stoich-species-2"]', "O2")
                page.fill('[data-field="stoich-amount-2"]', "32.0")
                page.click('[data-chem-calc-action="stoichiometry"]')
                text = output_text()
                assert_in("36.0 g H₂O", text, "limiting reagent yield")
                assert_in("Limiting reagent: O2", text, "limiting O2")
                assert_in("Excess H2", text, "excess reactant")

            check(stoichiometry_checks, "stoichiometry and limiting reagent")

            def solution_checks():
                page.click('[data-chem-tab="solutions"]')
                page.fill('[data-field="sol-c1"]', "2.0")
                page.fill('[data-field="sol-v1"]', "50")
                page.fill('[data-field="sol-c2"]', "0.50")
                page.fill('[data-field="sol-v2"]', "")
                page.click('[data-chem-calc-action="dilution"]')
                assert_in("200 mL", output_text(), "dilution result")
                assert page.locator("[data-chem-output] svg.eqe-svg").count() >= 1, "dilution typeset preview"

            check(solution_checks, "dilution solver")

            def acid_checks():
                page.click('[data-chem-tab="acids"]')
                page.select_option('[data-field="ph-type"]', "strong-acid")
                page.fill('[data-field="ph-conc"]', "0.010")
                page.click('[data-chem-calc-action="ph"]')
                assert_in("pH = 2.00", output_text(), "strong acid pH UI")
                page.select_option('[data-field="ph-type"]', "weak-acid")
                page.fill('[data-field="ph-conc"]', "0.10")
                page.fill('[data-field="ph-ka"]', "1.8e-5")
                page.click('[data-chem-calc-action="ph"]')
                text = output_text()
                assert_in("pH = 2.88", text, "weak acid exact quadratic")
                assert_in("2.87", text, "approximation labelled")
                assert page.locator("[data-chem-output] svg.eqe-svg").count() >= 1, "pH preview"

            check(acid_checks, "acid/base pH solver")

            def gas_checks():
                page.click('[data-chem-tab="gases"]')
                page.select_option('[data-field="gas-unknown"]', "V")
                page.fill('[data-field="gas-p"]', "1.0")
                page.fill('[data-field="gas-v"]', "")
                page.fill('[data-field="gas-n"]', "1.00")
                page.fill('[data-field="gas-t"]', "273.15")
                page.click('[data-chem-calc-action="gas"]')
                assert_in("V = 22.4 L", output_text(), "gas law UI")
                assert page.locator("[data-chem-output] svg.eqe-svg").count() >= 1, "gas law preview"

            check(gas_checks, "ideal gas law")

            def oxidation_checks():
                page.click('[data-chem-tab="oxidation"]')
                page.fill('[data-field="ox-formula"]', "KMnO4")
                page.fill('[data-field="ox-target"]', "Mn")
                page.click('[data-chem-calc-action="oxidation"]')
                text = output_text()
                assert_in("Mn: +7", text, "Mn oxidation UI")
                assert_in("K: +1", text, "K oxidation chip")
                assert page.locator("[data-chem-output] svg.eqe-svg").count() >= 1, "oxidation preview"

            check(oxidation_checks, "oxidation state solver")

            def electrochem_checks():
                page.click('[data-chem-tab="electrochemistry"]')
                page.fill('[data-field="cell-notation"]', "Zn | Zn2+ || Cu2+ | Cu")
                page.fill('[data-field="cell-q"]', "")
                page.fill('[data-field="cell-n"]', "")
                page.click('[data-chem-calc-action="electrochemistry"]')
                text = output_text()
                assert_in("E°cell = 1.10 V", text, "electrochemistry UI")
                assert_in("Anode: Zn", text, "anode chip")
                assert_in("Cathode: Cu", text, "cathode chip")
                assert page.locator("[data-chem-output] svg.eqe-svg").count() >= 1, "electrochemistry preview"

            check(electrochem_checks, "electrochemistry solver")

            def structure_checks():
                page.click('[data-chem-tab="structure"]')
                for action, value, expected in [
                    ("parse", "H2SO4", "H2SO4"),
                    ("parse", "2H2 + O2 -> 2H2O", "Reaction equation"),
                    ("orbital", "1s2 2s2 2p3", "7 electrons"),
                    ("lewis", "O", "6 valence electrons"),
                    ("structure-smiles", "C1=CC=CC=C1", "6 atoms"),
                ]:
                    page.fill('[data-field="structure-input"]', value)
                    page.click(f'[data-chem-calc-action="{action}"]')
                    text = output_text()
                    assert_in(expected, text, f"structure {action} {value}")
                    assert page.locator("[data-chem-output] svg.eqe-svg").count() >= 1, f"structure preview {action}"

            check(structure_checks, "formula, orbital, Lewis and SMILES structure tools")

            # ----------------------------------------------------------------
            # Editor round trips
            # ----------------------------------------------------------------
            def clear_editor():
                page.click(".mode-tab[data-panel='equation']")
                page.click("#btn-clear")
                page.wait_for_timeout(80)
                page.click(".mode-tab[data-panel='chemistry']")

            def editor_latex():
                page.wait_for_timeout(180)
                return page.locator("#latex-input").input_value()

            def insert_checks():
                page.click('[data-chem-tab="reaction"]')
                page.fill('[data-field="reaction"]', "CH4 + O2")
                page.click('[data-chem-calc-action="predict"]')
                page.wait_for_timeout(120)
                clear_editor()
                page.click('[data-chem-calc-action="insert"]')
                latex = editor_latex()
                assert_in("\\ce{", latex, "reaction inserted as chemistry")
                assert_in("CH_{4}", latex, "reaction inserted carbon")
                assert_in("CO_{2}", latex, "reaction inserted carbon dioxide")

                # Net ionic extra insertion
                page.fill('[data-field="reaction"]', "AgNO3 + NaCl")
                page.click('[data-chem-calc-action="predict"]')
                page.wait_for_timeout(120)
                clear_editor()
                page.click('[data-chem-calc-action="insert-extra"]')
                latex = editor_latex()
                assert_in("AgCl(s)", latex, "net ionic inserted as chemistry")
                assert_in("\\ce{", latex, "net ionic is a chem AST")

                # Molar mass result insertion
                page.click('[data-chem-tab="molar-mass"]')
                page.fill('[data-field="mm-formula"]', "H2O")
                page.click('[data-chem-calc-action="molar-mass"]')
                page.wait_for_timeout(120)
                clear_editor()
                page.click('[data-chem-calc-action="insert"]')
                latex = editor_latex()
                assert_in("18.015", latex, "molar mass inserted")
                assert_in("\\ce{", latex, "molar mass keeps chemistry formula")

                # Stoichiometry calculated mass extra insertion
                page.click('[data-chem-tab="stoichiometry"]')
                page.fill('[data-field="stoich-equation"]', "2H2 + O2 -> 2H2O")
                page.fill('[data-field="stoich-species-1"]', "H2")
                page.fill('[data-field="stoich-amount-1"]', "4.0")
                page.fill('[data-field="stoich-species-2"]', "")
                page.fill('[data-field="stoich-amount-2"]', "")
                page.fill('[data-field="stoich-target"]', "H2O")
                page.click('[data-chem-calc-action="stoichiometry"]')
                page.wait_for_timeout(120)
                clear_editor()
                page.click('[data-chem-calc-action="insert-extra"]')
                latex = editor_latex()
                assert_in("35.7", latex, "stoichiometry mass inserted")

                # Orbital insertion
                page.click('[data-chem-tab="structure"]')
                page.fill('[data-field="structure-input"]', "1s2 2s2 2p3")
                page.click('[data-chem-calc-action="orbital"]')
                page.wait_for_timeout(120)
                clear_editor()
                page.click('[data-chem-calc-action="insert"]')
                assert_in("\\orbital{1s2 2s2 2p3}", editor_latex(), "orbital inserted as AST")

            check(insert_checks, "calculator-to-editor insertion as real AST")

            def editor_to_calculator_checks():
                clear_editor()
                page.click(".mode-tab[data-panel='equation']")
                page.evaluate(
                    """() => {
                        const ta = document.querySelector('#latex-input');
                        ta.value = '\\\\ce{CH4 + O2 ->}';
                        ta.dispatchEvent(new Event('input', { bubbles: true }));
                        document.querySelector('#btn-apply-latex').click();
                    }"""
                )
                page.wait_for_timeout(200)
                page.click(".mode-tab[data-panel='chemistry']")
                page.click('[data-chem-calc-action="from-editor"]')
                page.wait_for_timeout(300)
                assert_eq(page.locator(".chem-calc-tab.active").inner_text(), "Reaction", "editor reaction switches tab")
                text = output_text()
                assert_in("CH₄ + 2O₂ → CO₂ + 2H₂O", text, "editor reaction predicted")
                clear_editor()
                page.click('[data-chem-calc-action="insert"]')
                assert_in("CO_{2}", editor_latex(), "round trip returns to editor")

                clear_editor()
                page.click(".mode-tab[data-panel='equation']")
                page.evaluate(
                    """() => {
                        const ta = document.querySelector('#latex-input');
                        ta.value = '\\\\ce{H2O}';
                        ta.dispatchEvent(new Event('input', { bubbles: true }));
                        document.querySelector('#btn-apply-latex').click();
                    }"""
                )
                page.wait_for_timeout(200)
                page.click(".mode-tab[data-panel='chemistry']")
                page.click('[data-chem-calc-action="from-editor"]')
                page.wait_for_timeout(300)
                assert_eq(page.locator(".chem-calc-tab.active").inner_text(), "Molar mass", "editor formula switches tab")
                assert_in("18.015", output_text(), "editor formula molar mass")

                clear_editor()
                page.click(".mode-tab[data-panel='equation']")
                page.evaluate(
                    """() => {
                        const ta = document.querySelector('#latex-input');
                        ta.value = '\\\\ce{Fe^{2 + }}';
                        ta.dispatchEvent(new Event('input', { bubbles: true }));
                        document.querySelector('#btn-apply-latex').click();
                    }"""
                )
                page.wait_for_timeout(200)
                page.click(".mode-tab[data-panel='chemistry']")
                page.click('[data-chem-calc-action="from-editor"]')
                page.wait_for_timeout(300)
                assert_in("55.845", output_text(), "spaced charge notation from editor")

            check(editor_to_calculator_checks, "editor-to-calculator detection and round trip")

            def copy_checks():
                page.click('[data-chem-tab="reaction"]')
                page.fill('[data-field="reaction"]', "HCl + NaOH")
                page.click('[data-chem-calc-action="predict"]')
                page.wait_for_timeout(120)
                page.click('[data-chem-calc-action="copy-latex"]')
                page.wait_for_timeout(250)
                clip = page.evaluate("navigator.clipboard.readText()")
                assert_eq(clip, "\\ce{HCl + NaOH -> NaCl + H2O}", "copy LaTeX")
                page.click('[data-chem-calc-action="copy-text"]')
                page.wait_for_timeout(250)
                clip = page.evaluate("navigator.clipboard.readText()")
                assert_eq(clip, "HCl + NaOH → NaCl + H₂O", "copy text")

            check(copy_checks, "copy LaTeX and copy text")

            # ----------------------------------------------------------------
            # Themes and responsive layout
            # ----------------------------------------------------------------
            def theme_checks():
                page.click('[data-chem-tab="reaction"]')
                page.fill('[data-field="reaction"]', "CH4 + O2")
                page.click('[data-chem-calc-action="predict"]')
                page.wait_for_timeout(120)
                page.evaluate("document.documentElement.setAttribute('data-theme', 'dark')")
                page.wait_for_timeout(120)
                dark = page.evaluate(
                    """() => {
                        const p = document.querySelector('.chem-calc-preview');
                        const cs = getComputedStyle(p);
                        const g = p.querySelector('svg g');
                        return { color: cs.color, bg: cs.backgroundColor, fill: g ? g.getAttribute('fill') : null, svgFill: g ? getComputedStyle(g).fill : null };
                    }"""
                )
                assert dark["fill"] == "currentColor", f"preview uses currentColor: {dark}"
                rgb = [int(x) for x in dark["svgFill"].replace("rgb(", "").replace(")", "").split(",")[:3]]
                assert min(rgb) > 150, f"dark preview text must be light: {dark}"
                page.evaluate("document.documentElement.setAttribute('data-contrast', 'high'); document.documentElement.setAttribute('data-theme', 'light')")
                page.wait_for_timeout(120)
                high = page.evaluate(
                    """() => {
                        const p = document.querySelector('.chem-calc-preview');
                        const cs = getComputedStyle(p);
                        return { color: cs.color, bg: cs.backgroundColor, border: cs.borderTopWidth };
                    }"""
                )
                assert high["color"] == "rgb(0, 0, 0)", f"high-contrast text: {high}"
                assert high["bg"] == "rgb(255, 255, 255)", f"high-contrast background: {high}"
                assert high["border"] == "2px", f"high-contrast border: {high}"
                page.evaluate("document.documentElement.removeAttribute('data-contrast'); document.documentElement.setAttribute('data-theme', 'light')")

            check(theme_checks, "light/dark/high-contrast preview colours")

            def responsive_checks():
                page.set_viewport_size({"width": 390, "height": 844})
                page.wait_for_timeout(200)
                fits = page.evaluate(
                    """() => {
                        const root = document.querySelector('.chem-calc');
                        const rect = root.getBoundingClientRect();
                        return { scroll: root.scrollWidth, client: root.clientWidth, width: rect.width, viewport: window.innerWidth };
                    }"""
                )
                assert fits["width"] <= fits["viewport"] + 1, f"panel wider than viewport: {fits}"
                assert fits["scroll"] <= fits["client"] + 2, f"panel overflows horizontally: {fits}"
                page.set_viewport_size({"width": 1400, "height": 900})
                page.wait_for_timeout(150)

            check(responsive_checks, "responsive narrow layout")

            def no_page_errors():
                assert page_errors == [], f"unhandled page errors: {page_errors}"

            check(no_page_errors, "no unhandled page errors")

            browser.close()
    print(f"\n{passed} checks passed.")


if __name__ == "__main__":
    run()
