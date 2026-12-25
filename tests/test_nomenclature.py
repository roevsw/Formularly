"""Unit tests for the pure-Python nomenclature engine and its shared tables."""
from __future__ import annotations

import copy
import json
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from equation_editor import nomenclature as N  # noqa: E402

FIX = json.loads((ROOT / "tests" / "fixtures" / "nomenclature_cases.json").read_text(encoding="utf-8"))


def charge_suffix(n: int) -> str:
    mag = abs(n)
    return f"^{mag if mag > 1 else ''}{'+' if n > 0 else '-'}"


def canonical_formula(text: str) -> str:
    r = N.parse_formula(text)
    assert r["ok"], f"expected a valid formula: {text}"
    return r["formula"]


def assert_json_safe(test: unittest.TestCase, value) -> None:
    test.assertEqual(json.loads(json.dumps(value)), value)


class DataTablesTest(unittest.TestCase):
    def test_elements_table_has_118_unique_entries(self):
        data = N._load_data()
        self.assertEqual(len(data["elements"]), 118)
        self.assertEqual(len({e["z"] for e in data["elements"]}), 118)
        self.assertEqual(len({e["symbol"] for e in data["elements"]}), 118)
        self.assertEqual(len({e["name"] for e in data["elements"]}), 118)
        self.assertEqual(sorted(e["z"] for e in data["elements"]), list(range(1, 119)))
        self.assertEqual(N.element_by_symbol("H")["z"], 1)
        self.assertEqual(N.element_by_symbol("Og")["z"], 118)
        self.assertEqual(len(N.list_elements()), 118)

    def test_metadata_and_version(self):
        meta = N.data_meta()
        self.assertEqual(meta["license"], "MIT")
        self.assertGreaterEqual(len(meta["sources"]), 3)
        for src in meta["sources"]:
            self.assertTrue(src["title"])
            self.assertIn("year", src)
        self.assertEqual(N.VERSION, meta["version"])
        self.assertEqual(meta["version"], "1.0.0")
        from equation_editor.nomenclature import VERSION as imported_version
        self.assertEqual(imported_version, meta["version"])

    def test_element_lookups_and_spelling_variants(self):
        self.assertEqual(N.element_by_name("aluminium")["symbol"], "Al")
        self.assertEqual(N.element_by_name("caesium")["symbol"], "Cs")
        self.assertEqual(N.element_by_name("sulphur")["symbol"], "S")
        self.assertEqual(N.element_by_name("iron")["z"], 26)
        self.assertIsNone(N.element_by_name("not an element"))
        self.assertIsNone(N.element_by_symbol("Xx"))
        self.assertEqual(N.element_by_symbol("Fe")["name"], "Iron")

    def test_data_meta_returns_a_copy(self):
        meta = N.data_meta()
        meta["license"] = "changed"
        self.assertEqual(N.data_meta()["license"], "MIT")
        self.assertEqual(copy.deepcopy(meta)["license"], "changed")


class FixtureTest(unittest.TestCase):
    def test_name_to_formula_fixtures(self):
        for c in FIX["nameToFormula"]:
            r = N.name_to_formula(c["input"])
            self.assertTrue(r["ok"], f"{c['input']}: {r.get('error')}")
            self.assertEqual(r["formula"], c["formula"], c["input"])
            self.assertEqual(r["name"], c["name"], c["input"])
            self.assertEqual(r["kind"], c["kind"], c["input"])
            if "charge" in c:
                self.assertEqual(r["charge"], c["charge"], c["input"])
            for alias in c.get("aliasesInclude", []):
                self.assertIn(alias, r["aliases"], c["input"])
            for warning in c.get("warningsInclude", []):
                self.assertIn(warning, r["warnings"], c["input"])
            self.assertTrue(r["steps"], c["input"])
            assert_json_safe(self, r)

    def test_formula_to_name_fixtures(self):
        for c in FIX["formulaToName"]:
            r = N.formula_to_name(c["input"])
            self.assertTrue(r["ok"], f"{c['input']}: {r.get('error')}")
            self.assertEqual(r["formula"], c["formula"], c["input"])
            self.assertEqual(r["name"], c["name"], c["input"])
            self.assertEqual(r["kind"], c["kind"], c["input"])
            if "charge" in c:
                self.assertEqual(r["charge"], c["charge"], c["input"])
            if "ambiguous" in c:
                self.assertEqual(r["ambiguous"], c["ambiguous"], c["input"])
            if "candidates" in c:
                self.assertEqual([x["name"] for x in r["candidates"]], c["candidates"], c["input"])
            for alias in c.get("aliasesInclude", []):
                self.assertIn(alias, r["aliases"], c["input"])
            for warning in c.get("warningsInclude", []):
                self.assertIn(warning, r["warnings"], c["input"])
            self.assertTrue(r["steps"], c["input"])
            assert_json_safe(self, r)

    def test_format_fixtures(self):
        for c in FIX["formats"]:
            r = N.format_formula(c["input"], c["style"])
            self.assertTrue(r["ok"], f"{c['input']} ({c['style']}): {r.get('error')}")
            self.assertEqual(r["text"], c["text"], f"{c['input']} ({c['style']})")
            assert_json_safe(self, r)

    def test_parse_fixtures(self):
        for c in FIX["parse"]:
            r = N.parse_formula(c["input"])
            self.assertTrue(r["ok"], f"{c['input']}: {r.get('error')}")
            for key in ("formula", "coefficient", "state", "charge", "hydrateCount", "atomCount", "composition"):
                if key in c:
                    self.assertEqual(r[key], c[key], f"{c['input']}.{key}")
            self.assertEqual(sum(r["composition"].values()), r["atomCount"], c["input"])
            assert_json_safe(self, r)

    def test_invalid_names(self):
        for c in FIX["invalidNames"]:
            r = N.name_to_formula(c["input"])
            self.assertFalse(r["ok"], c["input"])
            self.assertEqual(r["direction"], "nameToFormula")
            self.assertEqual(r["error"]["code"], c["code"], f"{c['input']}: {r['error']['message']}")
            self.assertIsInstance(r["error"]["message"], str)
            if "suggestions" in c:
                self.assertEqual(r["suggestions"], c["suggestions"], c["input"])
            assert_json_safe(self, r)

    def test_invalid_formulas(self):
        for c in FIX["invalidFormulas"]:
            r = N.parse_formula(c["input"])
            self.assertFalse(r["ok"], c["input"])
            self.assertEqual(r["error"]["code"], c["code"], f"{c['input']}: {r['error']['message']}")
            self.assertNotIn("direction", r)
            assert_json_safe(self, r)
        for c in FIX["invalidFormulaNames"]:
            r = N.formula_to_name(c["input"])
            self.assertFalse(r["ok"], c["input"])
            self.assertEqual(r["direction"], "formulaToName")
            self.assertEqual(r["error"]["code"], c["code"], f"{c['input']}: {r['error']['message']}")
            assert_json_safe(self, r)


class BidirectionalTest(unittest.TestCase):
    def test_names_and_formulas_agree(self):
        for name in FIX["reversibleNames"]:
            a = N.name_to_formula(name)
            self.assertTrue(a["ok"], name)
            b = N.formula_to_name(a["formula"])
            self.assertTrue(b["ok"], f"{name} -> {a['formula']}")
            self.assertEqual(b["formula"], a["formula"], name)
            self.assertEqual(b["name"], a["name"], name)
            c = N.name_to_formula(b["name"])
            self.assertTrue(c["ok"], b["name"])
            self.assertEqual(c["formula"], a["formula"], name)
            self.assertEqual(c["composition"], a["composition"], name)
        for formula in FIX["reversibleFormulas"]:
            a = N.formula_to_name(formula)
            self.assertTrue(a["ok"], formula)
            b = N.name_to_formula(a["name"])
            self.assertTrue(b["ok"], f"{formula} -> {a['name']}")
            self.assertEqual(b["formula"], a["formula"], formula)
            self.assertEqual(b["composition"], a["composition"], formula)
            self.assertEqual(b["charge"], a["charge"], formula)

    def test_isomer_ambiguity_is_reported(self):
        cases = [
            ("C2H6O", "ethanol", ["ethanol", "dimethyl ether"]),
            ("C2H4O2", "acetic acid", ["acetic acid", "methyl formate"]),
            ("C3H6O", "acetone", ["acetone", "propanal"]),
            ("C2H4O", "acetaldehyde", ["acetaldehyde", "ethylene oxide"]),
            ("C4H8O2", "butyric acid", ["butyric acid", "ethyl acetate"]),
            ("C4H10", "butane", ["butane", "isobutane"]),
            ("C5H12", "pentane", ["pentane", "isopentane", "neopentane"]),
            ("C3H6", "propene", ["propene", "cyclopropane"]),
            ("C3H8O", "1-propanol", ["1-propanol", "2-propanol"]),
            ("C6H12O6", "glucose", ["glucose", "fructose"]),
            ("C12H22O11", "sucrose", ["sucrose", "lactose", "maltose"]),
            ("CH4N2O", "urea", ["urea", "ammonium cyanate"]),
        ]
        for formula, primary, names in cases:
            r = N.formula_to_name(formula)
            self.assertTrue(r["ok"], formula)
            self.assertTrue(r["ambiguous"], formula)
            self.assertEqual(r["name"], primary, formula)
            self.assertEqual([c["name"] for c in r["candidates"]], names, formula)
            self.assertTrue(all(c["formula"] and c["name"] for c in r["candidates"]), formula)
            self.assertTrue(any("shared by" in w for w in r["warnings"]), formula)

    def test_exact_condensed_formulas_are_specific(self):
        exact = [
            ("CH3CH2OH", "ethanol"), ("C2H5OH", "ethanol"), ("CH3OCH3", "dimethyl ether"),
            ("CH3COOH", "acetic acid"), ("HCOOCH3", "methyl formate"),
            ("CH3COCH3", "acetone"), ("CH3CH2CHO", "propanal"), ("CH3CHO", "acetaldehyde"),
            ("(CH2)2O", "ethylene oxide"), ("CH3CH2CH2OH", "1-propanol"),
            ("CH3CH(OH)CH3", "2-propanol"), ("CO(NH2)2", "urea"), ("NH4OCN", "ammonium cyanate"),
            ("CH3COOCH2CH3", "ethyl acetate"), ("CH3CH2CH2COOH", "butyric acid"),
        ]
        for formula, name in exact:
            r = N.formula_to_name(formula)
            self.assertTrue(r["ok"], f"{formula}: {r.get('error')}")
            self.assertEqual(r["name"], name, formula)
            self.assertFalse(r["ambiguous"], formula)
            self.assertEqual(r["candidates"], [], formula)
        fru = N.name_to_formula("fructose")
        self.assertTrue(fru["ok"])
        self.assertEqual(fru["name"], "fructose")
        self.assertFalse(fru["ambiguous"])


class TableIntegrityTest(unittest.TestCase):
    def test_all_acids_resolve_both_ways(self):
        data = N._load_data()
        for acid in data["acids"]:
            canonical = canonical_formula(acid["formula"])
            n = N.name_to_formula(acid["name"])
            self.assertTrue(n["ok"], acid["name"])
            self.assertEqual(n["formula"], canonical, acid["name"])
            f = N.formula_to_name(acid["formula"])
            self.assertTrue(f["ok"], acid["formula"])
            self.assertEqual(f["name"], acid["name"], acid["formula"])

    def test_all_compounds_resolve_both_ways(self):
        data = N._load_data()
        for comp in data["compounds"]:
            canonical = canonical_formula(comp["formula"])
            n = N.name_to_formula(comp["name"])
            self.assertTrue(n["ok"], comp["name"])
            self.assertEqual(n["formula"], canonical, comp["name"])
            f = N.formula_to_name(comp["formula"])
            self.assertTrue(f["ok"], comp["formula"])
            names = [f["name"]] + [c["name"] for c in f["candidates"]]
            self.assertIn(comp["name"], names, comp["formula"])

    def test_all_common_aliases_resolve(self):
        data = N._load_data()
        for alias in data["commonAliases"]:
            canonical = canonical_formula(alias["formula"])
            n = N.name_to_formula(alias["name"])
            self.assertTrue(n["ok"], alias["name"])
            self.assertEqual(n["formula"], canonical, alias["name"])
            f = N.formula_to_name(alias["formula"])
            self.assertTrue(f["ok"], alias["formula"])
            self.assertTrue(f["name"] == alias["name"] or alias["name"] in f["aliases"], alias["name"])

    def test_all_ions_resolve_both_ways(self):
        data = N._load_data()
        for ion in data["cations"] + data["anions"]:
            formula = ion["formula"] + charge_suffix(ion["charge"])
            canonical = canonical_formula(formula)
            f = N.formula_to_name(formula)
            self.assertTrue(f["ok"], formula)
            self.assertEqual(f["name"], ion["name"] + " ion", formula)
            self.assertEqual(f["kind"], "ion", formula)
            self.assertEqual(f["formula"], canonical, formula)
            n = N.name_to_formula(ion["name"] + " ion")
            self.assertTrue(n["ok"], ion["name"])
            self.assertEqual(n["formula"], canonical, ion["name"])
            self.assertNotIn("^", f["formulaUnicode"], formula)
            self.assertTrue(f["formulaMhchem"].startswith("\\ce{"), formula)
            self.assertTrue(f["formulaMhchem"].endswith("}"), formula)

    def test_all_results_are_json_safe(self):
        for c in FIX["formats"]:
            assert_json_safe(self, N.format_formula(c["input"], c["style"]))
        for c in FIX["parse"]:
            assert_json_safe(self, N.parse_formula(c["input"]))
        for c in FIX["invalidNames"]:
            assert_json_safe(self, N.name_to_formula(c["input"]))
        for c in FIX["invalidFormulas"]:
            assert_json_safe(self, N.parse_formula(c["input"]))
        for c in FIX["invalidFormulaNames"]:
            assert_json_safe(self, N.formula_to_name(c["input"]))


class NotationTest(unittest.TestCase):
    def test_charge_notation_variants(self):
        for f in ["Fe2+", "Fe^2+", "Fe^{2+}", "Fe\u00b2\u207a"]:
            p = N.parse_formula(f)
            self.assertTrue(p["ok"], f)
            self.assertEqual(p["formula"], "Fe^2+", f)
            self.assertEqual(p["charge"], 2, f)
            self.assertEqual(p["composition"], {"Fe": 1}, f)
            self.assertEqual(p["formulaUnicode"], "Fe\u00b2\u207a", f)
            self.assertEqual(p["formulaMhchem"], "\\ce{Fe^2+}", f)
            self.assertEqual(p["formulaLatex"], "\\mathrm{Fe^{2+}}", f)
            self.assertEqual(p["formulaHtml"], "Fe<sup>2+</sup>", f)
            self.assertNotIn("^", p["formulaUnicode"], f)
        ion = N.formula_to_name("Fe2+")
        self.assertTrue(ion["ok"])
        self.assertEqual(ion["formula"], "Fe^2+")
        self.assertEqual(ion["name"], "iron(II) ion")
        self.assertEqual(ion["kind"], "ion")
        self.assertEqual(ion["charge"], 2)
        self.assertIn("ferrous ion", ion["aliases"])
        self.assertEqual(N.formula_to_name("Fe3+")["name"], "iron(III) ion")
        self.assertEqual(N.formula_to_name("Cu+")["name"], "copper(I) ion")
        self.assertEqual(N.formula_to_name("Cu2+")["name"], "copper(II) ion")

    def test_mhchem_and_latex_charge_forms(self):
        cases = [
            ("MnO4^-", "MnO4^-", -1, "MnO\u2084\u207b", "\\ce{MnO4-}", "\\mathrm{MnO_4^{-}}"),
            ("SO4^2-", "SO4^2-", -2, "SO\u2084\u00b2\u207b", "\\ce{SO4^2-}", "\\mathrm{SO_4^{2-}}"),
            ("NH4+", "NH4^+", 1, "NH\u2084\u207a", "\\ce{NH4+}", "\\mathrm{NH_4^{+}}"),
            ("Fe^{2+}", "Fe^2+", 2, "Fe\u00b2\u207a", "\\ce{Fe^2+}", "\\mathrm{Fe^{2+}}"),
            ("O2^-", "O2^-", -1, "O\u2082\u207b", "\\ce{O2-}", "\\mathrm{O_2^{-}}"),
        ]
        for inp, formula, charge, unicode, mhchem, latex in cases:
            p = N.parse_formula(inp)
            self.assertTrue(p["ok"], inp)
            self.assertEqual(p["formula"], formula, inp)
            self.assertEqual(p["charge"], charge, inp)
            self.assertEqual(p["formulaUnicode"], unicode, inp)
            self.assertEqual(p["formulaMhchem"], mhchem, inp)
            self.assertEqual(p["formulaLatex"], latex, inp)
            self.assertNotIn("^", p["formulaUnicode"], inp)
        perm = N.formula_to_name("MnO4^-")
        self.assertEqual(perm["name"], "permanganate ion")
        self.assertEqual(perm["formula"], "MnO4^-")

    def test_plain_formula_charge_rules(self):
        oxide = N.parse_formula("O2-")
        self.assertEqual(oxide["charge"], -2)
        self.assertEqual(oxide["formula"], "O^2-")
        superoxide = N.parse_formula("O2^-")
        self.assertEqual(superoxide["charge"], -1)
        self.assertEqual(superoxide["formula"], "O2^-")
        self.assertEqual(N.formula_to_name("O2-")["name"], "oxide ion")
        self.assertEqual(N.formula_to_name("O2^-")["name"], "superoxide ion")
        self.assertEqual(N.parse_formula("SO42-")["formula"], "SO4^2-")
        self.assertEqual(N.parse_formula("CH3COO-")["formula"], "CH3COO^-")
        self.assertEqual(N.parse_formula("C2H3O2-")["formula"], "C2H3O2^-")
        self.assertEqual(N.parse_formula("Cr2O72-")["formula"], "Cr2O7^2-")
        self.assertEqual(N.parse_formula("Fe(CN)63-")["formula"], "Fe(CN)6^3-")
        self.assertEqual(N.parse_formula("Hg22+")["formula"], "Hg2^2+")
        self.assertEqual(N.formula_to_name("CH3COO-")["formula"], "C2H3O2^-")
        self.assertEqual(N.formula_to_name("CH3COO-")["name"], "acetate ion")

    def test_hydrates(self):
        for f in ["CuSO4\u00b75H2O", "CuSO4.5H2O", "CuSO4*5H2O", "CuSO4\u22c55H2O", "CuSO\u2084\u00b75H\u2082O"]:
            p = N.parse_formula(f)
            self.assertTrue(p["ok"], f)
            self.assertEqual(p["formula"], "CuSO4\u00b75H2O", f)
            self.assertEqual(p["hydrateCount"], 5, f)
            self.assertEqual(p["composition"], {"Cu": 1, "H": 10, "O": 9, "S": 1}, f)
            self.assertEqual(p["atomCount"], 21, f)
            self.assertEqual(N.formula_to_name(f)["name"], "copper(II) sulfate pentahydrate", f)
        mono = N.parse_formula("CuSO4\u00b7H2O")
        self.assertEqual(mono["hydrateCount"], 1)
        self.assertEqual(mono["formula"], "CuSO4\u00b7H2O")
        self.assertEqual(N.formula_to_name("CuSO4\u00b7H2O")["name"], "copper(II) sulfate monohydrate")
        self.assertEqual(N.name_to_formula("copper(II) sulfate monohydrate")["formula"], "CuSO4\u00b7H2O")
        self.assertEqual(N.name_to_formula("epsom salt")["formula"], "MgSO4\u00b77H2O")
        self.assertEqual(N.name_to_formula("epsom salts")["name"], "magnesium sulfate heptahydrate")
        h = N.name_to_formula("copper(II) sulfate pentahydrate")
        self.assertEqual(h["hydrateCount"], 5)
        self.assertIn("blue vitriol", h["aliases"])
        self.assertTrue(any("5 H2O" in s for s in h["steps"]))

    def test_nested_groups_and_brackets(self):
        self.assertEqual(N.parse_formula("Ca(OH)2")["composition"], {"Ca": 1, "H": 2, "O": 2})
        al = N.parse_formula("Al2(SO4)3")
        self.assertEqual(al["composition"], {"Al": 2, "O": 12, "S": 3})
        self.assertEqual(al["atomCount"], 17)
        ferro = N.parse_formula("K4[Fe(CN)6]")
        self.assertEqual(ferro["composition"], {"C": 6, "Fe": 1, "K": 4, "N": 6})
        self.assertEqual(ferro["atomCount"], 17)
        cu = N.parse_formula("[Cu(H2O)6]^2+")
        self.assertEqual(cu["charge"], 2)
        self.assertEqual(cu["composition"], {"Cu": 1, "H": 12, "O": 6})
        self.assertEqual(cu["formulaUnicode"], "[Cu(H\u2082O)\u2086]\u00b2\u207a")
        deep = N.parse_formula("[Co(NH3)6]Cl3")
        self.assertEqual(deep["composition"], {"Cl": 3, "Co": 1, "H": 18, "N": 6})
        bad = N.parse_formula("Ca(OH]2")
        self.assertFalse(bad["ok"])
        self.assertEqual(bad["error"]["code"], "invalid_formula")

    def test_coefficients_states_and_wrappers(self):
        p = N.parse_formula("2 H2O (l)")
        self.assertTrue(p["ok"])
        self.assertEqual(p["coefficient"], 2)
        self.assertEqual(p["state"], "l")
        self.assertEqual(p["formula"], "H2O")
        self.assertEqual(p["formulaUnicode"], "2H\u2082O")
        self.assertEqual(p["formulaMhchem"], "\\ce{2H2O}")
        self.assertEqual(p["formulaLatex"], "2\\mathrm{H_2O}")
        self.assertEqual(p["formulaHtml"], "2H<sub>2</sub>O")
        self.assertEqual(N.parse_formula("H2O(g)")["state"], "g")
        self.assertEqual(N.parse_formula("NaCl (s)")["state"], "s")
        self.assertEqual(N.parse_formula("CuSO4 (aq)")["state"], "aq")
        self.assertEqual(N.parse_formula("$H2O$")["formula"], "H2O")
        self.assertEqual(N.parse_formula("\\ce{Fe^2+}")["formula"], "Fe^2+")
        self.assertEqual(N.parse_formula("\\mathrm{SO4^{2-}}")["formula"], "SO4^2-")
        self.assertEqual(N.format_formula("2H2O (l)", "unicode")["text"], "2H\u2082O")

    def test_stock_and_classical_names(self):
        cases = [
            ("iron(II) chloride", "FeCl2"), ("iron(III) chloride", "FeCl3"),
            ("iron(3) chloride", "FeCl3"), ("iron (III) chloride", "FeCl3"),
            ("ferrous chloride", "FeCl2"), ("ferric chloride", "FeCl3"),
            ("copper(I) oxide", "Cu2O"), ("copper(II) oxide", "CuO"),
            ("cuprous oxide", "Cu2O"), ("cupric oxide", "CuO"),
            ("tin(II) chloride", "SnCl2"), ("tin(IV) chloride", "SnCl4"),
            ("stannous chloride", "SnCl2"), ("stannic chloride", "SnCl4"),
            ("lead(II) oxide", "PbO"), ("lead(IV) oxide", "PbO2"),
            ("plumbous oxide", "PbO"), ("plumbic oxide", "PbO2"),
            ("mercury(I) chloride", "Hg2Cl2"), ("mercury(II) chloride", "HgCl2"),
            ("mercurous chloride", "Hg2Cl2"), ("mercuric chloride", "HgCl2"),
            ("gold(I) chloride", "AuCl"), ("gold(III) chloride", "AuCl3"),
            ("aurous chloride", "AuCl"), ("auric chloride", "AuCl3"),
            ("chromium(II) chloride", "CrCl2"), ("chromium(III) chloride", "CrCl3"),
            ("chromous chloride", "CrCl2"), ("chromic chloride", "CrCl3"),
            ("manganese(II) chloride", "MnCl2"), ("manganese(IV) oxide", "MnO2"),
            ("cobalt(II) chloride", "CoCl2"), ("cobalt(III) fluoride", "CoF3"),
            ("nickel(II) sulfate", "NiSO4"), ("zinc(II) chloride", "ZnCl2"),
            ("SODIUM CHLORIDE", "NaCl"), ("sodium  chloride", "NaCl"),
            ("iron(iii)oxide", "Fe2O3"),
        ]
        for name, formula in cases:
            r = N.name_to_formula(name)
            self.assertTrue(r["ok"], f"{name}: {r.get('error')}")
            self.assertEqual(r["formula"], formula, name)
        self.assertEqual(N.name_to_formula("iron(iii)oxide")["name"], "iron(III) oxide")
        self.assertEqual(N.formula_to_name("FeCl2")["name"], "iron(II) chloride")
        self.assertEqual(N.formula_to_name("FeCl3")["name"], "iron(III) chloride")
        self.assertEqual(N.formula_to_name("Cu2O")["name"], "copper(I) oxide")
        self.assertEqual(N.formula_to_name("CuO")["name"], "copper(II) oxide")
        self.assertEqual(N.formula_to_name("PbO2")["name"], "lead(IV) oxide")
        self.assertEqual(N.formula_to_name("MnO2")["name"], "manganese(IV) oxide")
        self.assertEqual(N.formula_to_name("Mn2O7")["name"], "manganese(VII) oxide")
        self.assertEqual(N.formula_to_name("RuO4")["name"], "ruthenium(VIII) oxide")
        self.assertEqual(N.formula_to_name("Hg2Cl2")["name"], "mercury(I) chloride")
        self.assertEqual(N.formula_to_name("HgCl2")["name"], "mercury(II) chloride")

    def test_missing_oxidation_state_suggestions(self):
        for name in ["iron chloride", "copper oxide", "lead oxide", "chromium chloride"]:
            r = N.name_to_formula(name)
            self.assertFalse(r["ok"], name)
            self.assertEqual(r["error"]["code"], "ambiguous_name", name)
            self.assertGreaterEqual(len(r["suggestions"]), 2, name)
        self.assertEqual(
            N.name_to_formula("iron chloride")["suggestions"],
            ["iron(II) chloride", "iron(III) chloride"],
        )

    def test_polyatomic_assembly_and_formula_names(self):
        cases = [
            ("ammonium sulfate", "(NH4)2SO4"), ("ammonium phosphate", "(NH4)3PO4"),
            ("ammonium carbonate", "(NH4)2CO3"), ("calcium hydroxide", "Ca(OH)2"),
            ("aluminum sulfate", "Al2(SO4)3"), ("aluminum oxide", "Al2O3"),
            ("calcium phosphate", "Ca3(PO4)2"), ("calcium hydrogen carbonate", "Ca(HCO3)2"),
            ("iron(III) sulfate", "Fe2(SO4)3"), ("iron(II) sulfate", "FeSO4"),
            ("potassium permanganate", "KMnO4"), ("potassium dichromate", "K2Cr2O7"),
            ("potassium chromate", "K2CrO4"), ("sodium thiosulfate", "Na2S2O3"),
            ("sodium hypochlorite", "NaClO"), ("calcium hypochlorite", "Ca(ClO)2"),
            ("potassium chlorate", "KClO3"), ("potassium perchlorate", "KClO4"),
            ("sodium peroxide", "Na2O2"), ("barium peroxide", "BaO2"),
            ("sodium oxide", "Na2O"), ("iron(II) disulfide", "FeS2"),
            ("potassium superoxide", "KO2"), ("sodium azide", "NaN3"),
            ("calcium acetylide", "CaC2"), ("aluminum carbide", "Al4C3"),
            ("sodium amide", "NaNH2"), ("sodium hydride", "NaH"),
            ("potassium ferricyanide", "K3Fe(CN)6"), ("potassium ferrocyanide", "K4Fe(CN)6"),
            ("potassium ferrate", "K2FeO4"), ("sodium bismuthate", "NaBiO3"),
            ("sodium tetraborate decahydrate", "Na2B4O7\u00b710H2O"),
            ("disodium hydrogen phosphate", "Na2HPO4"), ("monosodium phosphate", "NaH2PO4"),
            ("diammonium hydrogen phosphate", "(NH4)2HPO4"),
            ("potassium hydrogen phthalate", "KHC8H4O4"),
            ("sodium borohydride", "NaBH4"), ("lithium aluminum hydride", "LiAlH4"),
            ("sodium bicarbonate", "NaHCO3"), ("sodium bisulfate", "NaHSO4"),
            ("sodium bisulfite", "NaHSO3"),
        ]
        for name, formula in cases:
            r = N.name_to_formula(name)
            self.assertTrue(r["ok"], f"{name}: {r.get('error')}")
            self.assertEqual(r["formula"], formula, name)
            p = N.parse_formula(r["formula"])
            self.assertTrue(p["ok"], r["formula"])
            self.assertEqual(p["charge"], 0, name)
            self.assertTrue(N.formula_to_name(r["formula"])["ok"], r["formula"])
        al = N.name_to_formula("aluminum sulfate")
        self.assertTrue(any(s.startswith("Cation:") for s in al["steps"]))
        self.assertTrue(any(s.startswith("Anion:") for s in al["steps"]))
        self.assertTrue(any("Charge balance:" in s for s in al["steps"]))
        self.assertEqual(N.formula_to_name("Ca(ClO)2")["name"], "calcium hypochlorite")
        self.assertEqual(N.formula_to_name("K2MnO4")["name"], "potassium manganate")
        self.assertEqual(N.formula_to_name("BaO2")["name"], "barium peroxide")
        self.assertEqual(N.formula_to_name("Na2O")["name"], "sodium oxide")
        self.assertEqual(N.formula_to_name("FeS2")["name"], "iron(II) disulfide")

    def test_covalent_names_and_ambiguity(self):
        cases = [
            ("carbon dioxide", "CO2"), ("carbon monoxide", "CO"), ("sulfur dioxide", "SO2"),
            ("sulfur trioxide", "SO3"), ("nitrogen monoxide", "NO"), ("nitrogen dioxide", "NO2"),
            ("dinitrogen monoxide", "N2O"), ("dinitrogen trioxide", "N2O3"),
            ("dinitrogen tetroxide", "N2O4"), ("dinitrogen pentoxide", "N2O5"),
            ("dichlorine monoxide", "Cl2O"), ("dichlorine heptoxide", "Cl2O7"),
            ("oxygen difluoride", "OF2"), ("disulfur dichloride", "S2Cl2"),
            ("phosphorus trichloride", "PCl3"), ("phosphorus pentachloride", "PCl5"),
            ("phosphorus pentafluoride", "PF5"), ("sulfur hexafluoride", "SF6"),
            ("sulfur tetrafluoride", "SF4"), ("silicon tetrachloride", "SiCl4"),
            ("silicon tetrafluoride", "SiF4"), ("boron trifluoride", "BF3"),
            ("nitrogen trifluoride", "NF3"), ("bromine pentafluoride", "BrF5"),
            ("iodine monochloride", "ICl"), ("xenon tetrafluoride", "XeF4"),
            ("xenon difluoride", "XeF2"), ("krypton difluoride", "KrF2"),
            ("tetraphosphorus decoxide", "P4O10"), ("tetraphosphorus hexoxide", "P4O6"),
            ("dihydrogen monoxide", "H2O"), ("diphosphorus pentoxide", "P2O5"),
        ]
        for name, formula in cases:
            r = N.name_to_formula(name)
            self.assertTrue(r["ok"], f"{name}: {r.get('error')}")
            self.assertEqual(r["formula"], formula, name)
        fallback = [
            ("Cl2O", "dichlorine monoxide"), ("Cl2O7", "dichlorine heptoxide"),
            ("OF2", "oxygen difluoride"), ("S2Cl2", "disulfur dichloride"),
            ("PBr3", "phosphorus tribromide"), ("NCl3", "nitrogen trichloride"),
            ("BrF5", "bromine pentafluoride"), ("ICl", "iodine monochloride"),
            ("XeO4", "xenon tetroxide"), ("XeF2", "xenon difluoride"),
            ("SiS2", "silicon disulfide"), ("P4S3", "tetraphosphorus trisulfide"),
            ("B2O3", "diboron trioxide"),
        ]
        for formula, name in fallback:
            r = N.formula_to_name(formula)
            self.assertTrue(r["ok"], f"{formula}: {r.get('error')}")
            self.assertEqual(r["name"], name, formula)
            self.assertEqual(r["kind"], "covalent", formula)
        for ambiguous in ["nitrogen oxide", "sulfur oxide", "carbon oxide", "phosphorus oxide"]:
            r = N.name_to_formula(ambiguous)
            self.assertFalse(r["ok"], ambiguous)
            self.assertEqual(r["error"]["code"], "ambiguous_name", ambiguous)
            self.assertIn("Greek prefixes", r["error"]["message"], ambiguous)
        self.assertEqual(N.name_to_formula("nitrogen tetroxide")["formula"], "N2O4")
        self.assertEqual(N.name_to_formula("phosphorus pentoxide")["formula"], "P4O10")
        self.assertEqual(N.formula_to_name("N2O")["name"], "dinitrogen monoxide")
        self.assertEqual(N.formula_to_name("NO")["name"], "nitrogen monoxide")
        self.assertEqual(N.formula_to_name("P4O10")["name"], "tetraphosphorus decoxide")
        self.assertEqual(N.formula_to_name("CS2")["name"], "carbon disulfide")

    def test_acids_and_organic_acids(self):
        cases = [
            ("hydrochloric acid", "HCl"), ("hydrobromic acid", "HBr"), ("hydroiodic acid", "HI"),
            ("hydrofluoric acid", "HF"), ("hydrosulfuric acid", "H2S"), ("hydrocyanic acid", "HCN"),
            ("hydrazoic acid", "HN3"), ("sulfuric acid", "H2SO4"), ("sulfurous acid", "H2SO3"),
            ("nitric acid", "HNO3"), ("nitrous acid", "HNO2"), ("phosphoric acid", "H3PO4"),
            ("phosphorous acid", "H3PO3"), ("hypophosphorous acid", "H3PO2"), ("carbonic acid", "H2CO3"),
            ("perchloric acid", "HClO4"), ("chloric acid", "HClO3"), ("chlorous acid", "HClO2"),
            ("hypochlorous acid", "HClO"), ("perbromic acid", "HBrO4"), ("periodic acid", "HIO4"),
            ("chromic acid", "H2CrO4"), ("dichromic acid", "H2Cr2O7"), ("permanganic acid", "HMnO4"),
            ("boric acid", "H3BO3"), ("silicic acid", "H4SiO4"),
            ("acetic acid", "CH3COOH"), ("ethanoic acid", "CH3COOH"), ("formic acid", "HCOOH"),
            ("propionic acid", "CH3CH2COOH"), ("butyric acid", "CH3CH2CH2COOH"),
            ("benzoic acid", "C6H5COOH"), ("oxalic acid", "H2C2O4"), ("lactic acid", "C3H6O3"),
            ("citric acid", "C6H8O7"), ("tartaric acid", "C4H6O6"), ("ascorbic acid", "C6H8O6"),
            ("salicylic acid", "C7H6O3"), ("acetylsalicylic acid", "C9H8O4"),
            ("trifluoroacetic acid", "C2HF3O2"), ("trichloroacetic acid", "C2HCl3O2"),
            ("phenol", "C6H6O"),
        ]
        for name, formula in cases:
            r = N.name_to_formula(name)
            self.assertTrue(r["ok"], f"{name}: {r.get('error')}")
            self.assertEqual(r["formula"], formula, name)
            self.assertEqual(r["kind"], "acid", name)
        hcl = N.formula_to_name("HCl")
        self.assertEqual(hcl["name"], "hydrogen chloride")
        self.assertEqual(hcl["kind"], "acid")
        self.assertIn("hydrochloric acid", hcl["aliases"])
        self.assertIn("muriatic acid", hcl["aliases"])
        acetic = N.formula_to_name("CH3COOH")
        self.assertIn("ethanoic acid", acetic["aliases"])
        self.assertIn("vinegar", acetic["aliases"])

    def test_common_names_and_notes(self):
        cases = [
            ("table salt", "NaCl"), ("rock salt", "NaCl"), ("baking soda", "NaHCO3"),
            ("washing soda", "Na2CO3\u00b710H2O"), ("soda ash", "Na2CO3"), ("caustic soda", "NaOH"),
            ("lye", "NaOH"), ("quicklime", "CaO"), ("slaked lime", "Ca(OH)2"),
            ("limestone", "CaCO3"), ("gypsum", "CaSO4\u00b72H2O"), ("blue vitriol", "CuSO4\u00b75H2O"),
            ("bluestone", "CuSO4\u00b75H2O"), ("green vitriol", "FeSO4\u00b77H2O"),
            ("copperas", "FeSO4\u00b77H2O"), ("borax", "Na2B4O7\u00b710H2O"), ("saltpeter", "KNO3"),
            ("Chile saltpeter", "NaNO3"), ("sal ammoniac", "NH4Cl"), ("baking ammonia", "NH4HCO3"),
            ("cream of tartar", "KHC4H4O6"), ("milk of magnesia", "Mg(OH)2"),
            ("alumina", "Al2O3"), ("hypo", "Na2S2O3\u00b75H2O"), ("Glauber's salt", "Na2SO4\u00b710H2O"),
            ("litharge", "PbO"), ("calomel", "Hg2Cl2"), ("corrosive sublimate", "HgCl2"),
            ("galena", "PbS"), ("cinnabar", "HgS"), ("hematite", "Fe2O3"),
            ("pyrite", "FeS2"), ("rutile", "TiO2"), ("magnetite", "Fe3O4"),
            ("red lead", "Pb3O4"), ("Rochelle salt", "KNaC4H4O6\u00b74H2O"),
            ("alum", "KAl(SO4)2\u00b712H2O"), ("copper sulfate", "CuSO4"),
            ("manganese dioxide", "MnO2"), ("titanium dioxide", "TiO2"),
        ]
        for name, formula in cases:
            r = N.name_to_formula(name)
            self.assertTrue(r["ok"], f"{name}: {r.get('error')}")
            self.assertEqual(r["formula"], formula, name)
        self.assertTrue(any("copper(II)" in w for w in N.name_to_formula("copper sulfate")["warnings"]))
        self.assertTrue(any("manganese(IV)" in w for w in N.name_to_formula("manganese dioxide")["warnings"]))
        self.assertTrue(any("titanium(IV)" in w for w in N.name_to_formula("titanium dioxide")["warnings"]))
        self.assertIn("table salt", N.formula_to_name("NaCl")["aliases"])
        self.assertIn("epsom salts", N.formula_to_name("MgSO4\u00b77H2O")["aliases"])
        self.assertIn("magnetite", N.formula_to_name("Fe3O4")["aliases"])
        self.assertIn("gypsum", N.formula_to_name("CaSO4\u00b72H2O")["aliases"])
        self.assertIn("alum", N.formula_to_name("KAl(SO4)2\u00b712H2O")["aliases"])

    def test_elements_and_molecular_forms(self):
        cases = [
            ("iron", "Fe", "iron"), ("sodium", "Na", "sodium"), ("gold", "Au", "gold"),
            ("oxygen", "O2", "oxygen"), ("oxygen atom", "O", "oxygen"), ("nitrogen", "N2", "nitrogen"),
            ("hydrogen", "H2", "hydrogen"), ("chlorine", "Cl2", "chlorine"),
            ("fluorine", "F2", "fluorine"), ("bromine", "Br2", "bromine"),
            ("iodine", "I2", "iodine"), ("sulfur", "S8", "sulfur"), ("phosphorus", "P4", "phosphorus"),
            ("carbon", "C", "carbon"), ("tungsten", "W", "tungsten"),
        ]
        for name, formula, canonical_name in cases:
            r = N.name_to_formula(name)
            self.assertTrue(r["ok"], name)
            self.assertEqual(r["formula"], formula, name)
            self.assertEqual(r["name"], canonical_name, name)
            self.assertEqual(r["kind"], "element", name)
        for formula, name in [("Fe", "iron"), ("O", "oxygen"), ("O2", "oxygen"), ("S8", "sulfur"), ("P4", "phosphorus")]:
            r = N.formula_to_name(formula)
            self.assertTrue(r["ok"], formula)
            self.assertEqual(r["name"], name, formula)
            self.assertEqual(r["kind"], "element", formula)

    def test_formatting(self):
        self.assertEqual(N.format_formula("CuSO4\u00b75H2O", "unicode")["text"], "CuSO\u2084\u00b75H\u2082O")
        self.assertNotIn("^", N.format_formula("CuSO4\u00b75H2O", "unicode")["text"])
        self.assertEqual(N.format_formula("Fe^{2+}", "unicode")["text"], "Fe\u00b2\u207a")
        self.assertEqual(N.format_formula("MnO4^-", "mhchem")["text"], "\\ce{MnO4-}")
        self.assertEqual(N.format_formula("SO4^2-", "latex")["text"], "\\mathrm{SO_4^{2-}}")
        self.assertEqual(N.format_formula("Ca(OH)2", "html")["text"], "Ca(OH)<sub>2</sub>")
        self.assertEqual(N.format_formula("copper(II) sulfate pentahydrate", "mhchem")["text"], "\\ce{CuSO4.5H2O}")
        self.assertEqual(N.format_formula("permanganate ion", "unicode")["text"], "MnO\u2084\u207b")
        self.assertEqual(N.format_formula("2H2O (l)", "unicode")["text"], "2H\u2082O")
        bad = N.format_formula("H2O", "bogus")
        self.assertFalse(bad["ok"])
        self.assertEqual(bad["error"]["code"], "unknown_style")
        self.assertEqual(bad["suggestions"], ["plain", "unicode", "latex", "mhchem", "html"])
        missing = N.format_formula("not a thing", "unicode")
        self.assertFalse(missing["ok"])
        self.assertEqual(missing["style"], "unicode")
        for style in ["plain", "unicode", "latex", "mhchem", "html"]:
            for sample in ["H2O", "Fe^2+", "SO4^2-", "CuSO4\u00b75H2O", "Ca(OH)2", "CH3COOH"]:
                r = N.format_formula(sample, style)
                self.assertTrue(r["ok"], f"{sample}/{style}")
                self.assertIsInstance(r["text"], str)
                self.assertTrue(r["text"])
                assert_json_safe(self, r)

    def test_convert_detects_formulas_and_names(self):
        f = N.convert("NaCl")
        self.assertTrue(f["ok"])
        self.assertEqual(f["direction"], "formulaToName")
        self.assertEqual(f["name"], "sodium chloride")
        n = N.convert("sodium chloride")
        self.assertTrue(n["ok"])
        self.assertEqual(n["direction"], "nameToFormula")
        self.assertEqual(n["formula"], "NaCl")
        h = N.convert("HCl")
        self.assertEqual(h["direction"], "formulaToName")
        self.assertEqual(h["name"], "hydrogen chloride")
        a = N.convert("hydrochloric acid")
        self.assertEqual(a["direction"], "nameToFormula")
        self.assertEqual(a["formula"], "HCl")
        bad = N.convert("not a chemical")
        self.assertFalse(bad["ok"])
        self.assertIsInstance(bad["error"]["code"], str)

    def test_errors_are_structured(self):
        inputs = ["", "   ", "Xy2O", "Na(Cl", "H2O)", "Na2O\u00b7", "C0H4", "fe2o3", "Na+Cl-",
                  "CuSO4\u00b75H2O^2-", "Fe^{2+", "Fe^0+", "2", "H2O (x)", "unobtainium chloride",
                  "iron chloride", "nitrogen oxide", "NaCl", "sodium chloride", "not a thing",
                  "calcium sulfate hemihydrate", None]
        for inp in inputs:
            for r in (N.name_to_formula(inp), N.formula_to_name(inp), N.parse_formula(inp)):
                self.assertIsInstance(r["ok"], bool)
                assert_json_safe(self, r)
                if not r["ok"]:
                    self.assertIsInstance(r["error"]["code"], str)
                    self.assertIsInstance(r["error"]["message"], str)
                    self.assertIsInstance(r["suggestions"], list)
        parse_err = N.parse_formula("Xy2O")
        self.assertEqual(parse_err["error"]["code"], "invalid_formula")
        self.assertIn("Xy", parse_err["error"]["message"])
        name_err = N.name_to_formula("iron chloride")
        self.assertEqual(name_err["error"]["code"], "ambiguous_name")
        self.assertEqual(name_err["suggestions"], ["iron(II) chloride", "iron(III) chloride"])
        self.assertEqual(N.name_to_formula("NaCl")["error"]["code"], "looks_like_formula")
        self.assertEqual(N.formula_to_name("sodium chloride")["error"]["code"], "looks_like_name")

    def test_determinism_and_conservation(self):
        for c in FIX["nameToFormula"]:
            a = N.name_to_formula(c["input"])
            b = N.name_to_formula(c["input"])
            self.assertEqual(a, b, c["input"])
            parsed = N.parse_formula(a["formula"])
            self.assertTrue(parsed["ok"], a["formula"])
            self.assertEqual(parsed["composition"], a["composition"], c["input"])
            self.assertEqual(parsed["atomCount"], a["atomCount"], c["input"])
            self.assertEqual(parsed["charge"], a["charge"], c["input"])
            back = N.formula_to_name(a["formula"])
            if back["ok"]:
                self.assertEqual(back["composition"], a["composition"], c["input"])
                self.assertEqual(back["charge"], a["charge"], c["input"])
        for c in FIX["formulaToName"]:
            a = N.formula_to_name(c["input"])
            b = N.formula_to_name(c["input"])
            self.assertEqual(a, b, c["input"])
            parsed = N.parse_formula(a["formula"])
            self.assertTrue(parsed["ok"], a["formula"])
            self.assertEqual(parsed["composition"], a["composition"], c["input"])
            self.assertEqual(parsed["atomCount"], a["atomCount"], c["input"])
            self.assertEqual(parsed["charge"], a["charge"], c["input"])
            if a["ambiguous"]:
                self.assertGreater(len(a["candidates"]), 1, c["input"])
                self.assertTrue(a["warnings"], c["input"])
            else:
                self.assertEqual(a["candidates"], [], c["input"])


class PythonApiTest(unittest.TestCase):
    def test_public_names(self):
        for name in ["parse_formula", "name_to_formula", "formula_to_name", "convert", "format_formula",
                     "element_by_name", "element_by_symbol", "list_elements", "data_meta", "reload_data"]:
            self.assertTrue(callable(getattr(N, name)), name)
        self.assertEqual(N.FORMAT_STYLES, ["plain", "unicode", "latex", "mhchem", "html"])

    def test_options_arguments_are_accepted(self):
        self.assertTrue(N.name_to_formula("water", {})["ok"])
        self.assertTrue(N.formula_to_name("H2O", {})["ok"])
        self.assertTrue(N.convert("H2O", {})["ok"])

    def test_reload_data_keeps_working(self):
        before = N.name_to_formula("sodium chloride")
        N.reload_data()
        after = N.name_to_formula("sodium chloride")
        self.assertEqual(before, after)
        self.assertEqual(N.parse_formula("Fe2+")["formula"], "Fe^2+")

    def test_json_round_trip_of_public_results(self):
        for r in [
            N.parse_formula("CuSO4\u00b75H2O"),
            N.name_to_formula("copper(II) sulfate pentahydrate"),
            N.formula_to_name("Fe2+"),
            N.format_formula("SO42-", "unicode"),
            N.name_to_formula("iron chloride"),
            N.formula_to_name("NaCl2"),
        ]:
            self.assertEqual(json.loads(json.dumps(r)), r)


if __name__ == "__main__":
    unittest.main()
