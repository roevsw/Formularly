"""Unit tests for the acid-base equilibrium engine (pure standard library)."""
from __future__ import annotations

import json
import math
import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from equation_editor import acids_bases as AB  # noqa: E402

VECTORS = json.loads((ROOT / "tests" / "parity_vectors.json").read_text(encoding="utf-8"))


def project(value):
    if isinstance(value, dict):
        return {k: project(v) for k, v in value.items() if k not in ("steps", "assumptions", "method")}
    if isinstance(value, list):
        return [project(v) for v in value]
    return value


def deep_diff(expected, actual, path=""):
    if isinstance(expected, bool) or isinstance(actual, bool):
        return None if expected == actual else f"{path}: {expected!r} != {actual!r}"
    if isinstance(expected, (int, float)) and isinstance(actual, (int, float)):
        if math.isnan(expected) and math.isnan(actual):
            return None
        scale = max(abs(expected), abs(actual), 1e-12)
        if abs(expected - actual) <= 1e-7 * scale + 1e-15:
            return None
        return f"{path}: {expected!r} != {actual!r}"
    if isinstance(expected, dict) and isinstance(actual, dict):
        if set(expected) != set(actual):
            return f"{path}: keys {sorted(set(expected) ^ set(actual))}"
        for key in expected:
            diff = deep_diff(expected[key], actual[key], f"{path}.{key}")
            if diff:
                return diff
        return None
    if isinstance(expected, list) and isinstance(actual, list):
        if len(expected) != len(actual):
            return f"{path}: length {len(expected)} != {len(actual)}"
        for i, (a, b) in enumerate(zip(expected, actual)):
            diff = deep_diff(a, b, f"{path}[{i}]")
            if diff:
                return diff
        return None
    return None if expected == actual else f"{path}: {expected!r} != {actual!r}"


def assert_close(tc, actual, expected, tol, msg=""):
    tc.assertIsInstance(actual, (int, float), msg or "value")
    tc.assertTrue(math.isfinite(actual), f"{msg}: {actual!r} is not finite")
    tc.assertLessEqual(abs(actual - expected), tol, f"{msg}: |{actual} - {expected}| > {tol}")


class ReferenceDataTests(unittest.TestCase):
    def test_structure_counts_and_provenance(self):
        self.assertGreaterEqual(len(AB.ACIDS), 40)
        self.assertGreaterEqual(len(AB.BASES), 20)
        self.assertGreaterEqual(len(AB.INDICATORS), 15)
        self.assertGreaterEqual(len(AB.DATA_SOURCES), 3)
        for src in AB.DATA_SOURCES:
            self.assertTrue(src["id"] and src["citation"] and src["licence"])
            self.assertGreater(len(src["citation"]), 20)
        allowed_sources = {"crc97", "vogel", "harned-owen", "iupac"}
        for records in (AB.ACIDS, AB.BASES, AB.INDICATORS):
            ids = set()
            for rec in records:
                self.assertTrue(rec["id"] and rec["id"] not in ids)
                ids.add(rec["id"])
                self.assertTrue(rec["name"])
                self.assertIn(rec["source"], allowed_sources)
        for rec in AB.ACIDS + AB.BASES:
            self.assertTrue(rec["formula"])
        for acid in AB.ACIDS:
            self.assertGreaterEqual(len(acid["pKa"]), 1)
            self.assertEqual(acid["protons"], len(acid["pKa"]))
            for p in acid["pKa"]:
                self.assertTrue(p is None or isinstance(p, (int, float)))
            finite = [p for p in acid["pKa"] if p is not None]
            for a, b in zip(finite, finite[1:]):
                self.assertLess(a, b)
        for base in AB.BASES:
            self.assertEqual(len(base["pKb"]), 1)
            self.assertTrue(base["pKb"][0] is None or isinstance(base["pKb"][0], (int, float)))
        for ind in AB.INDICATORS:
            lo, hi = ind["range"]
            self.assertLess(lo, hi)
            assert_close(self, ind["pKa"], (lo + hi) / 2.0, 1e-9, ind["id"])
            for key in ("acidColor", "baseColor"):
                self.assertRegex(ind[key]["hex"], r"^#[0-9A-F]{6}$")
                self.assertEqual(len(ind[key]["rgb"]), 3)
                for channel in ind[key]["rgb"]:
                    self.assertTrue(isinstance(channel, int) and 0 <= channel <= 255)

    def test_generated_js_data_matches_json(self):
        raw = (ROOT / "data" / "acids_bases.json").read_text(encoding="utf-8")
        js_text = (ROOT / "app" / "js" / "core" / "acids_bases_data.js").read_text(encoding="utf-8")
        start = js_text.index("export const ACIDS_BASE_DATA = ") + len("export const ACIDS_BASE_DATA = ")
        end = js_text.index(";\n\nexport default ACIDS_BASE_DATA;")
        embedded = json.loads(js_text[start:end])
        self.assertEqual(embedded, json.loads(raw))
        self.assertEqual(AB.KW_25, 1e-14)
        self.assertEqual(AB.P_KW_25, 14.0)

    def test_lookup_variants(self):
        for query in ("acetic-acid", "Acetic Acid", "CH3COOH", "ethanoic acid", "  HC2H3O2  "):
            self.assertEqual(AB.get_acid(query)["id"], "acetic-acid", query)
        self.assertEqual(AB.get_acid("sulfuric acid")["id"], "sulfuric-acid")
        self.assertEqual(AB.get_acid("H2SO4")["id"], "sulfuric-acid")
        self.assertIsNone(AB.get_acid("not-a-real-acid"))
        self.assertEqual(AB.get_base("NH3")["id"], "ammonia")
        self.assertEqual(AB.get_base("ammonia")["id"], "ammonia")
        self.assertEqual(AB.get_base("sodium hydroxide")["id"], "sodium-hydroxide")
        self.assertIsNone(AB.get_base("not-a-real-base"))
        self.assertEqual(AB.get_indicator("phenolphthalein")["id"], "phenolphthalein")
        self.assertEqual(AB.get_indicator("methyl orange")["id"], "methyl-orange")
        self.assertIsNone(AB.get_indicator("unknown indicator"))
        copy = AB.list_acids()
        copy[0]["pKa"][0] = 123
        self.assertNotEqual(AB.ACIDS[0]["pKa"][0], 123)
        self.assertEqual(len(AB.list_bases()), len(AB.BASES))
        self.assertEqual(len(AB.list_indicators()), len(AB.INDICATORS))

    def test_conjugate_ka_kb_pairs(self):
        pairs = [
            ("ammonium", 9.25, "ammonia", 4.75),
            ("acetic-acid", 4.744727, "acetate", 9.255273),
            ("carbonic-acid", 10.33, "carbonate", 3.67),
            ("carbonic-acid", 6.35, "bicarbonate", 7.65),
            ("phosphoric-acid", 12.35, "phosphate", 1.65),
            ("phosphoric-acid", 7.20, "hydrogen-phosphate", 6.80),
            ("phosphoric-acid", 2.15, "dihydrogen-phosphate", 11.85),
            ("hydrofluoric-acid", 3.17, "fluoride", 10.83),
            ("hydrocyanic-acid", 9.21, "cyanide", 4.79),
            ("hypochlorous-acid", 7.52, "hypochlorite", 6.48),
            ("nitrous-acid", 3.35, "nitrite", 10.65),
            ("formic-acid", 3.745, "formate", 10.25),
            ("benzoic-acid", 4.204, "benzoate", 9.80),
            ("sulfurous-acid", 7.20, "sulfite", 6.80),
            ("oxalic-acid", 4.19, "oxalate", 9.81),
            ("citric-acid", 6.40, "citrate", 7.60),
            ("pyridinium", 5.23, "pyridine", 8.77),
            ("anilinium", 4.60, "aniline", 9.40),
            ("methylammonium", 10.64, "methylamine", 3.36),
            ("ethylammonium", 10.75, "ethylamine", 3.25),
            ("dimethylammonium", 10.73, "dimethylamine", 3.27),
            ("trimethylammonium", 9.81, "trimethylamine", 4.19),
        ]
        for acid_id, pka, base_id, pkb in pairs:
            acid = next(a for a in AB.ACIDS if a["id"] == acid_id)
            base = next(b for b in AB.BASES if b["id"] == base_id)
            self.assertTrue(any(p is not None and abs(p - pka) < 0.002 for p in acid["pKa"]), acid_id)
            assert_close(self, base["pKb"][0], pkb, 0.002, base_id)
            assert_close(self, pka + pkb, 14.0, 0.02, f"{acid_id}/{base_id}")


class ConversionTests(unittest.TestCase):
    def test_conversions_and_formatting(self):
        assert_close(self, AB.pka_to_ka(4.7447), 1.8e-5, 1e-8)
        assert_close(self, AB.ka_to_pka(1.8e-5), 4.744727, 1e-5)
        assert_close(self, AB.pkb_to_kb(4.75), 1.778e-5, 1e-8)
        assert_close(self, AB.kb_to_pkb(1.8e-5), 4.744727, 1e-5)
        self.assertIsNone(AB.pka_to_ka(None))
        self.assertIsNone(AB.ka_to_pka(None))
        assert_close(self, AB.ph_from_concentration(0.01), 2.0, 1e-12)
        assert_close(self, AB.concentration_from_ph(2), 0.01, 1e-15)
        assert_close(self, AB.poh_from_ph(2), 12.0, 1e-12)
        assert_close(self, AB.ph_from_poh(3), 11.0, 1e-12)
        assert_close(self, AB.poh_from_ph(2, temperatureC=50), 13.2611 - 2, 0.002)
        self.assertEqual(AB.format_ph(2.875277, 2), "2.88")
        self.assertEqual(AB.format_ph(2.875277, 4), "2.8753")
        self.assertEqual(AB.format_ph(0, 2), "0.00")
        self.assertEqual(AB.format_ph(-0.0001, 2), "0.00")
        self.assertEqual(AB.format_ph(2.625, 2), "2.63")
        self.assertEqual(AB.format_scientific(0.00133267, 3), "1.33e-3")
        self.assertEqual(AB.format_scientific(12345, 3), "1.23e4")

    def test_water_ionization_temperature(self):
        assert_close(self, AB.pkw_at_temperature(0), 14.94, 0.01)
        self.assertEqual(AB.pkw_at_temperature(25), 14.0)
        assert_close(self, AB.pkw_at_temperature(50), 13.26, 0.01)
        assert_close(self, AB.pkw_at_temperature(100), 12.26, 0.01)
        assert_close(self, AB.kw_at_temperature(25), 1e-14, 1e-26)
        assert_close(self, AB.kw_at_temperature(50), 5.5e-14, 3e-15)
        with self.assertRaises(ValueError):
            AB.pkw_at_temperature(-1)
        with self.assertRaises(ValueError):
            AB.pkw_at_temperature(101)
        with self.assertRaises(TypeError):
            AB.pkw_at_temperature("25")


class AcidBaseTests(unittest.TestCase):
    def test_reference_value_hcl_0_010(self):
        r = AB.strong_acid_ph(concentration=0.010, formula="HCl")
        self.assertTrue(r["ok"])
        self.assertEqual(r["pHFormatted"], "2.00")
        assert_close(self, r["pH"], 2.0, 1e-6)
        assert_close(self, r["h"], 0.01, 1e-6)
        assert_close(self, r["pOH"], 12.0, 1e-6)
        assert_close(self, r["h"] * r["oh"], r["kw"], 1e-18)
        self.assertGreaterEqual(len(r["steps"]), 3)
        for step in r["steps"]:
            self.assertTrue(step["title"] and step["detail"])

    def test_strong_acid_edge_cases(self):
        dilute = AB.strong_acid_ph(concentration=1e-8)
        self.assertTrue(dilute["ok"])
        assert_close(self, dilute["pH"], 6.978, 0.005)
        self.assertEqual(dilute["pHFormatted"], "6.98")
        water = AB.strong_acid_ph(concentration=0)
        self.assertEqual(water["pHFormatted"], "7.00")
        self.assertGreaterEqual(len(water["warnings"]), 1)
        custom = AB.strong_acid_ph(concentration=0.01, temperatureC=50)
        self.assertEqual(custom["pHFormatted"], "2.00")
        assert_close(self, custom["pKw"], 13.2611, 0.002)
        assert_close(self, custom["pOH"], 11.2611, 0.002)

    def test_strong_bases(self):
        naoh = AB.strong_base_ph(concentration=0.010)
        self.assertEqual(naoh["pHFormatted"], "12.00")
        assert_close(self, naoh["pH"], 12.0, 1e-6)
        ca = AB.strong_base_ph(concentration=0.010, ohCount=2)
        assert_close(self, ca["pH"], 12.30, 0.01)
        assert_close(self, ca["oh"], 0.02, 1e-5)
        dilute = AB.strong_base_ph(concentration=1e-8)
        assert_close(self, dilute["pH"], 7.02, 0.01)
        self.assertEqual(AB.base_ph(base="NaOH", concentration=0.010)["pHFormatted"], "12.00")
        self.assertEqual(AB.base_ph(base="potassium hydroxide", concentration=0.010)["pHFormatted"], "12.00")
        self.assertEqual(AB.base_ph(base="Ca(OH)2", concentration=0.010)["pHFormatted"], "12.30")
        self.assertEqual(AB.base_ph(base="barium hydroxide", concentration=0.010)["pHFormatted"], "12.30")

    def test_reference_value_acetic_acid(self):
        r = AB.acid_ph(acid="acetic-acid", concentration=0.10)
        self.assertTrue(r["ok"])
        self.assertEqual(r["kind"], "weak-acid")
        self.assertEqual(r["pHFormatted"], "2.88")
        assert_close(self, r["pH"], 2.8753, 0.001)
        self.assertEqual(r["approximations"]["quadratic"]["pHFormatted"], "2.88")
        self.assertEqual(r["approximations"]["squareRoot"]["pHFormatted"], "2.87")
        self.assertTrue(r["approximations"]["squareRoot"]["valid"])
        self.assertIn("approximation", r["approximations"]["squareRoot"]["method"])
        ka = 10.0 ** (-AB.get_acid("acetic-acid")["pKa"][0])
        assert_close(self, ka, 1.8e-5, 1e-9)
        c = 0.10
        x = (-ka + math.sqrt(ka * ka + 4 * ka * c)) / 2.0
        assert_close(self, r["h"], x, x * 1e-6, "equilibrium [H+] matches quadratic")
        assert_close(self, r["pH"], -math.log10(x), 1e-4)
        assert_close(self, r["fractions"][0] + r["fractions"][1], 1.0, 1e-12)
        assert_close(self, r["h"] * r["fractions"][1] / r["fractions"][0], ka, ka * 1e-7, "Ka expression")
        self.assertGreater(r["percentIonized"], 1.0)
        self.assertLess(r["percentIonized"], 2.0)

    def test_weak_acids_and_inline_specs(self):
        cases = [
            ("formic-acid", 0.05, 2.54),
            ("hydrofluoric-acid", 0.10, 2.10),
            ("boric-acid", 0.10, 5.12),
            ("phenol", 0.10, 5.51),
            ("hypochlorous-acid", 0.10, 4.24),
            ("benzoic-acid", 0.01, 3.11),
        ]
        for acid_id, c, expected in cases:
            r = AB.acid_ph(acid=acid_id, concentration=c)
            self.assertTrue(r["ok"], acid_id)
            assert_close(self, r["pH"], expected, 0.03, acid_id)
            self.assertEqual(r["pHFormatted"], AB.format_ph(r["pH"], 2))
            pka = AB.get_acid(acid_id)["pKa"][0]
            ka = 10.0 ** (-pka)
            assert_close(self, r["h"] * r["fractions"][1] / r["fractions"][0], ka, ka * 1e-7, acid_id)
        inline = AB.acid_ph(pKa=AB.get_acid("acetic-acid")["pKa"][0], concentration=0.10)
        self.assertEqual(inline["pHFormatted"], "2.88")
        inline_ka = AB.acid_ph(ka=1.8e-5, concentration=0.10)
        self.assertEqual(inline_ka["pHFormatted"], "2.88")
        strong_inline = AB.acid_ph(pKa=None, concentration=0.010)
        self.assertEqual(strong_inline["kind"], "strong-acid")
        self.assertEqual(strong_inline["pHFormatted"], "2.00")

    def test_weak_bases_and_inline_specs(self):
        nh3 = AB.base_ph(base="ammonia", concentration=0.10)
        self.assertTrue(nh3["ok"])
        self.assertEqual(nh3["kind"], "weak-base")
        assert_close(self, nh3["pH"], 11.122, 0.01)
        self.assertEqual(nh3["pHFormatted"], "11.12")
        assert_close(self, nh3["pOH"], 2.878, 0.01)
        kb = 10.0 ** (-AB.get_base("ammonia")["pKb"][0])
        assert_close(self, nh3["oh"] * nh3["fractions"][0] / nh3["fractions"][1], kb, kb * 1e-7, "Kb expression")
        assert_close(self, AB.base_ph(base="methylamine", concentration=0.05)["pH"], 11.65, 0.02)
        assert_close(self, AB.base_ph(base="pyridine", concentration=0.10)["pH"], 9.115, 0.02)
        self.assertEqual(AB.base_ph(pKb=4.75, concentration=0.10)["pHFormatted"], "11.12")
        self.assertEqual(AB.base_ph(kb=1.8e-5, concentration=0.10)["pHFormatted"], "11.12")
        self.assertEqual(AB.base_ph(pKaConjugate=9.25, concentration=0.10)["pHFormatted"], "11.12")
        strong = AB.base_ph(base="hydroxide", concentration=0.010)
        self.assertEqual(strong["kind"], "strong-base")
        self.assertEqual(strong["pHFormatted"], "12.00")

    def test_polyprotic_acids(self):
        h2so4 = AB.acid_ph(acid="sulfuric-acid", concentration=0.10)
        self.assertEqual(h2so4["kind"], "polyprotic-acid")
        assert_close(self, h2so4["pH"], 0.96, 0.02)
        self.assertTrue(any("strong first proton" in w for w in h2so4["warnings"]))
        h3po4 = AB.acid_ph(acid="phosphoric-acid", concentration=0.10)
        assert_close(self, h3po4["pH"], 1.63, 0.02)
        self.assertEqual(len(h3po4["fractions"]), 4)
        assert_close(self, sum(h3po4["fractions"]), 1.0, 1e-12)
        self.assertEqual(h3po4["dominantIndex"], 0)
        assert_close(self, AB.acid_ph(acid="carbonic-acid", concentration=0.010)["pH"], 4.18, 0.03)
        assert_close(self, AB.acid_ph(acid="oxalic-acid", concentration=0.05)["pH"], 1.49, 0.03)
        assert_close(self, AB.acid_ph(acid="citric-acid", concentration=0.05)["pH"], 2.24, 0.04)

    def test_acid_fractions(self):
        dist = AB.acid_fractions(1e-7, [7.11e-3, 6.32e-8, 4.5e-13])
        self.assertTrue(dist["ok"])
        assert_close(self, sum(dist["fractions"]), 1.0, 1e-12)
        self.assertEqual(dist["dominantIndex"], 1)
        at_pka = AB.acid_fractions(1.8e-5, [1.8e-5])
        assert_close(self, at_pka["fractions"][0], 0.5, 1e-12)
        assert_close(self, at_pka["fractions"][1], 0.5, 1e-12)
        self.assertEqual(at_pka["avgDeprotonation"], 0.5)
        err = AB.acid_fractions(-1, [1e-5])
        self.assertFalse(err["ok"])
        self.assertEqual(err["error"]["code"], "EINVALID_CONCENTRATION")
        via_dict = AB.acid_fractions({"h": 1e-7, "kaList": [7.11e-3, 6.32e-8, 4.5e-13]})
        self.assertTrue(via_dict["ok"])
        self.assertEqual(via_dict["dominantIndex"], 1)

    def test_salts_and_amphiprotic(self):
        naac = AB.salt_ph(acid="acetic-acid", concentration=0.10)
        self.assertTrue(naac["ok"])
        self.assertEqual(naac["kind"], "salt")
        assert_close(self, naac["pH"], 8.872, 0.02)
        nh4cl = AB.salt_ph(base="ammonia", concentration=0.10)
        self.assertEqual(nh4cl["kind"], "salt-of-weak-base")
        assert_close(self, nh4cl["pH"], 5.125, 0.02)
        nahco3 = AB.salt_ph(acid="carbonic-acid", concentration=0.10, protonsRemoved=1)
        self.assertEqual(nahco3["saltType"], "amphiprotic")
        assert_close(self, nahco3["pH"], 8.34, 0.03)
        assert_close(self, nahco3["pH"], 0.5 * (6.35 + 10.33), 0.04)
        na2co3 = AB.salt_ph(acid="carbonic-acid", concentration=0.10, protonsRemoved=2)
        assert_close(self, na2co3["pH"], 11.65, 0.05)
        nah2po4 = AB.salt_ph(acid="phosphoric-acid", concentration=0.05, protonsRemoved=1)
        assert_close(self, nah2po4["pH"], 4.70, 0.04)
        assert_close(self, nah2po4["pH"], 0.5 * (2.15 + 7.20), 0.05)
        na2hpo4 = AB.salt_ph(acid="phosphoric-acid", concentration=0.05, protonsRemoved=2)
        assert_close(self, na2hpo4["pH"], 9.69, 0.06)
        amph = AB.amphiprotic_ph(acid="carbonic-acid", concentration=0.10)
        assert_close(self, amph["pH"], nahco3["pH"], 1e-9)
        inline = AB.salt_ph(pKa=AB.get_acid("acetic-acid")["pKa"][0], concentration=0.10)
        assert_close(self, inline["pH"], naac["pH"], 1e-9)
        no_base = AB.salt_ph(acid="phosphoric-acid", concentration=0.10, protonsRemoved=0)
        assert_close(self, no_base["pH"], AB.acid_ph(acid="phosphoric-acid", concentration=0.10)["pH"], 1e-9)

    def test_buffers(self):
        buf = AB.buffer_ph(acid="acetic-acid", acidConcentration=0.10, conjugateBaseConcentration=0.10)
        self.assertTrue(buf["ok"])
        self.assertEqual(buf["kind"], "buffer")
        self.assertEqual(buf["pHFormatted"], "4.74")
        assert_close(self, buf["pH"], 4.7449, 0.002)
        self.assertTrue(buf["hendersonHasselbalch"])
        self.assertEqual(buf["hendersonHasselbalch"]["pHFormatted"], "4.74")
        assert_close(self, buf["hendersonHasselbalch"]["pH"], 4.7447, 0.002)
        assert_close(
            self,
            buf["hendersonHasselbalch"]["differenceFromExact"],
            buf["pH"] - buf["hendersonHasselbalch"]["pH"],
            1e-9,
        )
        ratio2 = AB.buffer_ph(acid="acetic-acid", acidConcentration=0.10, conjugateBaseConcentration=0.20)
        assert_close(self, ratio2["hendersonHasselbalch"]["pH"], 4.7447 + math.log10(2), 0.002)
        assert_close(self, ratio2["pH"], ratio2["hendersonHasselbalch"]["pH"], 0.01)
        phosphate = AB.buffer_ph(acid="phosphoric-acid", bufferIndex=1, acidConcentration=0.05, conjugateBaseConcentration=0.05)
        assert_close(self, phosphate["pH"], 7.20, 0.03)
        ammonia = AB.buffer_ph(base="ammonia", baseConcentration=0.10, conjugateAcidConcentration=0.10)
        assert_close(self, ammonia["pH"], 9.2495, 0.01)
        assert_close(self, ammonia["hendersonHasselbalch"]["pH"], 9.25, 0.001)
        degenerate = AB.buffer_ph(acid="acetic-acid", acidConcentration=0.10, conjugateBaseConcentration=0)
        self.assertTrue(degenerate["ok"])
        self.assertIsNone(degenerate["hendersonHasselbalch"])
        self.assertGreaterEqual(len(degenerate["warnings"]), 1)
        self.assertEqual(
            AB.henderson_hasselbalch(pKa=4.74, acidConcentration=0.10, conjugateBaseConcentration=0.20)["pHFormatted"],
            "5.04",
        )
        assert_close(self, AB.buffer_ratio(pKa=4.74, pH=5.04)["ratio"], 10 ** 0.3, 1e-9)
        cap_centre = AB.buffer_capacity(acid="acetic-acid", acidConcentration=0.10, conjugateBaseConcentration=0.10)
        cap_edge = AB.buffer_capacity(
            acid="acetic-acid", acidConcentration=0.10, conjugateBaseConcentration=0.10, pH=6.74
        )
        cap_edge2 = AB.buffer_capacity(
            acid="acetic-acid", acidConcentration=0.10, conjugateBaseConcentration=0.10, pH=2.74
        )
        self.assertGreater(cap_centre["beta"], cap_edge["beta"])
        self.assertGreater(cap_centre["beta"], cap_edge2["beta"])
        assert_close(self, cap_centre["beta"], buf["bufferCapacity"], 1e-9)
        assert_close(self, cap_centre["beta"], math.log(10) * 0.2 * 0.25, 0.005)

    def test_prepare_buffer(self):
        prep = AB.prepare_buffer(acid="acetic-acid", targetPH=5.0, totalConcentration=0.10)
        self.assertTrue(prep["ok"])
        self.assertTrue(prep["exactRefined"])
        self.assertEqual(prep["pHFormatted"], "5.00")
        assert_close(self, prep["acidConcentration"] + prep["conjugateBaseConcentration"], 0.10, 1e-9)
        assert_close(self, prep["ratio"], 10 ** (5.0 - 4.744727), 0.02)
        check = AB.buffer_ph(
            acid="acetic-acid",
            acidConcentration=prep["acidConcentration"],
            conjugateBaseConcentration=prep["conjugateBaseConcentration"],
        )
        assert_close(self, check["pH"], 5.0, 0.005)
        base_prep = AB.prepare_buffer(base="ammonia", targetPH=9.0, totalConcentration=0.20)
        self.assertTrue(base_prep["ok"])
        assert_close(self, base_prep["pH"], 9.0, 0.005)
        assert_close(self, base_prep["acidConcentration"] + base_prep["conjugateBaseConcentration"], 0.20, 1e-9)
        phosphate = AB.prepare_buffer(
            acid="phosphoric-acid", bufferIndex=1, targetPH=7.2, totalConcentration=0.05
        )
        self.assertEqual(phosphate["pHFormatted"], "7.20")
        assert_close(self, phosphate["pH"], 7.2, 0.005)

    def test_mixing(self):
        eq = AB.mix_strong_acid_base(
            acidConcentration=0.10, acidVolumeML=50, baseConcentration=0.10, baseVolumeML=50
        )
        self.assertEqual(eq["region"], "equivalence")
        self.assertEqual(eq["pHFormatted"], "7.00")
        assert_close(self, eq["pH"], 7.0, 1e-6)
        excess_base = AB.mix_strong_acid_base(
            acidConcentration=0.10, acidVolumeML=50, baseConcentration=0.10, baseVolumeML=60
        )
        self.assertEqual(excess_base["region"], "base-excess")
        assert_close(self, excess_base["pH"], 11.96, 0.01)
        excess_acid = AB.mix_strong_acid_base(
            acidConcentration=0.10, acidVolumeML=30, baseConcentration=0.10, baseVolumeML=10
        )
        self.assertEqual(excess_acid["region"], "acid-excess")
        assert_close(self, excess_acid["pH"], 1.30, 0.01)
        diprotic = AB.mix_strong_acid_base(
            acidConcentration=0.05,
            acidVolumeML=50,
            acidProtons=2,
            baseConcentration=0.10,
            baseVolumeML=50,
        )
        self.assertEqual(diprotic["region"], "equivalence")
        self.assertEqual(diprotic["pHFormatted"], "7.00")
        half = AB.mix_acid_with_strong_base(
            acid="acetic-acid",
            acidConcentration=0.10,
            acidVolumeML=25,
            baseConcentration=0.10,
            baseVolumeML=12.5,
        )
        self.assertTrue(half["ok"])
        assert_close(self, half["pH"], 4.75, 0.02)
        self.assertEqual(half["region"], "acid-excess")
        eq_weak = AB.mix_acid_with_strong_base(
            acid="acetic-acid",
            acidConcentration=0.10,
            acidVolumeML=25,
            baseConcentration=0.10,
            baseVolumeML=25,
        )
        self.assertEqual(eq_weak["region"], "equivalence")
        assert_close(self, eq_weak["pH"], 8.72, 0.02)
        litres = AB.mix_acid_with_strong_base(
            acid="acetic-acid",
            acidConcentration=0.10,
            acidVolumeML=0.025,
            baseConcentration=0.10,
            baseVolumeML=0.0125,
            volumeUnit="L",
        )
        assert_close(self, litres["pH"], half["pH"], 1e-9)

    def test_mixing_weak_bases(self):
        half = AB.mix_base_with_strong_acid(
            base="ammonia",
            baseConcentration=0.10,
            baseVolumeML=25,
            acidConcentration=0.10,
            acidVolumeML=12.5,
        )
        self.assertTrue(half["ok"])
        assert_close(self, half["pH"], 9.25, 0.02)
        eq = AB.mix_base_with_strong_acid(
            base="ammonia",
            baseConcentration=0.10,
            baseVolumeML=25,
            acidConcentration=0.10,
            acidVolumeML=25,
        )
        self.assertEqual(eq["region"], "equivalence")
        assert_close(self, eq["pH"], 5.28, 0.02)
        strong = AB.mix_base_with_strong_acid(
            base="hydroxide",
            baseConcentration=0.10,
            baseVolumeML=25,
            acidConcentration=0.10,
            acidVolumeML=35,
        )
        self.assertEqual(strong["region"], "acid-excess")
        assert_close(self, strong["pH"], 1.78, 0.02)

    def test_dilution(self):
        strong = AB.dilution_ph(solution={"kind": "strong-acid", "pH": 2.0}, dilutionFactor=10)
        self.assertTrue(strong["ok"])
        self.assertEqual(strong["pHBeforeFormatted"], "2.00")
        self.assertEqual(strong["pHAfterFormatted"], "3.00")
        assert_close(self, strong["deltaPH"], 1.0, 1e-3)
        strong_base = AB.dilution_ph(solution={"kind": "strong-base", "pH": 12.0}, dilutionFactor=10)
        self.assertEqual(strong_base["pHAfterFormatted"], "11.00")
        weak = AB.dilution_ph(solution={"acid": "acetic-acid", "concentration": 0.10}, dilutionFactor=10)
        self.assertEqual(weak["pHBeforeFormatted"], "2.88")
        assert_close(self, weak["pHAfter"], 3.38, 0.03)
        weak_from_ph = AB.dilution_ph(solution={"acid": "acetic-acid", "pH": 2.88}, dilutionFactor=10)
        assert_close(self, weak_from_ph["pHBefore"], 2.88, 0.005)
        assert_close(self, weak_from_ph["pHAfter"], 3.38, 0.03)
        weak_base = AB.dilution_ph(solution={"base": "ammonia", "concentration": 0.10}, dilutionFactor=10)
        assert_close(self, weak_base["pHBefore"], 11.12, 0.01)
        assert_close(self, weak_base["pHAfter"], 10.63, 0.05)
        buffer = AB.dilution_ph(
            solution={"buffer": {"acid": "acetic-acid", "acidConcentration": 0.10, "conjugateBaseConcentration": 0.10}},
            dilutionFactor=10,
        )
        assert_close(self, buffer["before"]["pH"], buffer["after"]["pH"], 0.01)
        salt = AB.dilution_ph(
            solution={"salt": {"acid": "acetic-acid", "concentration": 0.10}}, dilutionFactor=10
        )
        assert_close(self, salt["before"]["pH"], 8.87, 0.02)
        assert_close(self, salt["after"]["pH"], 8.38, 0.05)
        volumes = AB.dilution_ph(
            solution={"kind": "strong-acid", "concentration": 0.010},
            initialVolume=25,
            finalVolume=250,
        )
        assert_close(self, volumes["dilutionFactor"], 10.0, 1e-12)
        assert_close(self, volumes["pHBefore"], 2.0, 1e-5)
        assert_close(self, volumes["pHAfter"], 3.0, 1e-4)
        concentrated = AB.dilution_ph(solution={"kind": "strong-acid", "concentration": 0.001}, dilutionFactor=0.1)
        self.assertTrue(any("concentrated" in w for w in concentrated["warnings"]))
        assert_close(self, concentrated["pHAfter"], 2.0, 1e-4)


class TitrationTests(unittest.TestCase):
    def test_strong_acid_strong_base_points(self):
        base = {
            "analyte": {"kind": "strong-acid"},
            "titrant": {"kind": "strong-base"},
            "analyteConcentration": 0.10,
            "analyteVolumeML": 25,
            "titrantConcentration": 0.10,
        }
        initial = AB.titration_point({**base, "titrantVolumeML": 0})
        self.assertEqual(initial["region"], "initial")
        self.assertEqual(initial["pHFormatted"], "1.00")
        pre = AB.titration_point({**base, "titrantVolumeML": 10})
        self.assertEqual(pre["region"], "pre-equivalence")
        assert_close(self, pre["pH"], 1.37, 0.01)
        eq = AB.titration_point({**base, "titrantVolumeML": 25})
        self.assertEqual(eq["region"], "equivalence")
        self.assertEqual(eq["pHFormatted"], "7.00")
        assert_close(self, eq["equivalents"], 1.0, 1e-9)
        assert_close(self, eq["equivalentsPerMole"], 1.0, 1e-9)
        excess = AB.titration_point({**base, "titrantVolumeML": 30})
        self.assertEqual(excess["region"], "excess-titrant")
        assert_close(self, excess["pH"], 11.96, 0.01)
        eq_ph = AB.equivalence_ph(base)
        self.assertTrue(eq_ph["ok"])
        assert_close(self, eq_ph["pH"], eq["pH"], 1e-9)
        assert_close(self, eq_ph["equivalenceVolumeML"], 25.0, 1e-9)

    def test_weak_acid_titration_and_key_points(self):
        base = {
            "analyte": {"acid": "acetic-acid"},
            "titrant": {"kind": "strong-base"},
            "analyteConcentration": 0.10,
            "analyteVolumeML": 25,
            "titrantConcentration": 0.10,
        }
        initial = AB.titration_point({**base, "titrantVolumeML": 0})
        self.assertEqual(initial["region"], "initial")
        self.assertEqual(initial["pHFormatted"], "2.88")
        half = AB.titration_point({**base, "titrantVolumeML": 12.5})
        self.assertEqual(half["region"], "half-equivalence")
        assert_close(self, half["pH"], 4.7447, 0.02)
        eq = AB.titration_point({**base, "titrantVolumeML": 25})
        self.assertEqual(eq["region"], "equivalence")
        self.assertEqual(eq["pHFormatted"], "8.72")
        assert_close(self, eq["pH"], 8.722, 0.02)
        salt = AB.salt_ph(acid="acetic-acid", concentration=0.05)
        assert_close(self, eq["pH"], salt["pH"], 1e-6)
        after = AB.titration_point({**base, "titrantVolumeML": 26})
        self.assertEqual(after["region"], "excess-titrant")
        assert_close(self, after["pH"], 11.29, 0.02)
        key = AB.titration_key_points(base)
        self.assertTrue(key["ok"])
        self.assertEqual([float(f"{v:.6f}") for v in key["equivalenceVolumesML"]], [25.0])
        self.assertEqual([k["label"] for k in key["keyPoints"]], ["initial", "half-equivalence", "equivalence"])
        self.assertEqual([k["volumeML"] for k in key["keyPoints"]], [0.0, 12.5, 25.0])
        assert_close(self, key["keyPoints"][0]["pH"], initial["pH"], 1e-9)
        assert_close(self, key["keyPoints"][2]["pH"], eq["pH"], 1e-9)
        self.assertIn("Equivalence", key["keyPoints"][2]["note"])

    def test_titration_curve(self):
        params = {
            "analyte": {"acid": "acetic-acid"},
            "titrant": {"kind": "strong-base"},
            "analyteConcentration": 0.10,
            "analyteVolumeML": 25,
            "titrantConcentration": 0.10,
        }
        curve = AB.titration_curve(params)
        self.assertTrue(curve["ok"])
        self.assertGreaterEqual(len(curve["points"]), 60)
        assert_close(self, curve["equivalenceVolumeML"], 25.0, 1e-9)
        self.assertEqual(curve["points"][0]["volumeML"], 0)
        for prev, cur in zip(curve["points"], curve["points"][1:]):
            self.assertGreater(cur["volumeML"], prev["volumeML"])
            self.assertGreaterEqual(cur["pH"], prev["pH"] - 1e-9)
        regions = {p["region"] for p in curve["points"]}
        for region in ("initial", "buffer", "equivalence", "excess-titrant"):
            self.assertIn(region, regions)
        at_eq = next(p for p in curve["points"] if abs(p["volumeML"] - 25) < 1e-6)
        self.assertEqual(at_eq["pHFormatted"], "8.72")
        probe = AB.titration_point({**params, "titrantVolumeML": 20})
        curve_probe = next(p for p in curve["points"] if abs(p["volumeML"] - 20) < 1e-6)
        assert_close(self, curve_probe["pH"], probe["pH"], 1e-9)
        self.assertGreaterEqual(len(curve["keyPoints"]), 3)

    def test_weak_base_and_polyprotic_titrations(self):
        nh3 = {
            "analyte": {"base": "ammonia"},
            "titrant": {"kind": "strong-acid"},
            "analyteConcentration": 0.10,
            "analyteVolumeML": 25,
            "titrantConcentration": 0.10,
        }
        eq = AB.titration_point({**nh3, "titrantVolumeML": 25})
        self.assertEqual(eq["region"], "equivalence")
        assert_close(self, eq["pH"], 5.28, 0.02)
        half = AB.titration_point({**nh3, "titrantVolumeML": 12.5})
        self.assertEqual(half["region"], "half-equivalence")
        assert_close(self, half["pH"], 9.25, 0.02)
        curve = AB.titration_curve({**nh3, "points": 30})
        self.assertTrue(curve["ok"])
        self.assertTrue(all(b["pH"] <= a["pH"] + 1e-9 for a, b in zip(curve["points"], curve["points"][1:])))
        h3po4 = {
            "analyte": {"acid": "phosphoric-acid"},
            "titrant": {"kind": "strong-base"},
            "analyteConcentration": 0.10,
            "analyteVolumeML": 25,
            "titrantConcentration": 0.10,
        }
        key = AB.titration_key_points(h3po4)
        self.assertTrue(key["ok"])
        self.assertEqual([float(f"{v:.6f}") for v in key["equivalenceVolumesML"]], [25.0, 50.0, 75.0])
        self.assertEqual(len(key["keyPoints"]), 7)
        self.assertEqual(
            [k["label"] for k in key["keyPoints"]],
            [
                "initial",
                "half-equivalence 1",
                "equivalence 1",
                "half-equivalence 2",
                "equivalence 2",
                "half-equivalence 3",
                "equivalence 3",
            ],
        )
        first = key["keyPoints"][2]
        second = key["keyPoints"][4]
        third = key["keyPoints"][6]
        assert_close(self, first["pH"], 4.70, 0.05)
        assert_close(self, second["pH"], 9.66, 0.08)
        assert_close(self, third["pH"], 12.18, 0.1)
        self.assertEqual(first["region"], "equivalence")
        p1 = AB.titration_point({**h3po4, "titrantVolumeML": 25})
        self.assertEqual(p1["region"], "equivalence")
        self.assertEqual(p1["equivalentsPerMole"], 1.0)
        p2 = AB.titration_point({**h3po4, "titrantVolumeML": 50})
        self.assertEqual(p2["region"], "equivalence")
        assert_close(self, p2["equivalentsPerMole"], 2.0, 1e-9)
        curve_p = AB.titration_curve({**h3po4, "points": 20})
        self.assertEqual([float(f"{v:.6f}") for v in curve_p["equivalenceVolumesML"]], [25.0, 50.0, 75.0])
        self.assertEqual(sum(1 for p in curve_p["points"] if p["region"] == "equivalence"), 3)
        ca = AB.titration_point(
            analyte={"kind": "strong-base", "ohCount": 2},
            titrant={"kind": "strong-acid"},
            analyteConcentration=0.05,
            analyteVolumeML=25,
            titrantConcentration=0.10,
            titrantVolumeML=25,
        )
        self.assertEqual(ca["region"], "equivalence")
        self.assertEqual(ca["pHFormatted"], "7.00")


class IndicatorTests(unittest.TestCase):
    def test_indicator_colour_and_selection(self):
        at_pka = AB.indicator_color("phenolphthalein", 9.15)
        self.assertTrue(at_pka["ok"])
        assert_close(self, at_pka["fractionBase"], 0.5, 1e-12)
        assert_close(self, at_pka["fractionAcid"], 0.5, 1e-12)
        self.assertTrue(at_pka["inRange"])
        self.assertEqual(at_pka["color"]["hex"], "#F993C7")
        self.assertEqual(at_pka["color"]["rgb"][0], 249)
        acid = AB.indicator_color("phenolphthalein", 2.0)
        self.assertLess(acid["fractionBase"], 1e-5)
        self.assertEqual(acid["color"]["hex"], "#FFFFFF")
        self.assertFalse(acid["inRange"])
        base = AB.indicator_color("phenolphthalein", 12.0)
        self.assertGreater(base["fractionBase"], 0.995)
        self.assertEqual(base["color"]["hex"], "#F2278E")
        orange = AB.indicator_color("methyl orange", 3.0)
        self.assertEqual(orange["acidColor"]["name"], "red")
        self.assertLess(orange["fractionBase"], 0.2)
        yellow = AB.indicator_color("methyl orange", 5.0)
        self.assertGreater(yellow["fractionBase"], 0.9)
        fully = AB.indicator_color("methyl orange", 8.0)
        self.assertGreater(fully["fractionBase"], 0.999)
        self.assertEqual(fully["color"]["hex"], "#FFC000")
        object_form = AB.indicator_color({"indicator": "bromothymol blue", "pH": 7.0})
        self.assertTrue(object_form["ok"])
        self.assertTrue(object_form["inRange"])
        self.assertEqual(AB.select_indicator(pH=7.0)["recommended"]["id"], "bromothymol-blue")
        self.assertEqual(AB.select_indicator(pH=8.7)["recommended"]["id"], "phenolphthalein")
        self.assertEqual(AB.select_indicator(pH=5.1)["recommended"]["id"], "methyl-red")
        self.assertEqual(AB.select_indicator(pH=3.5)["recommended"]["id"], "methyl-orange")
        near_edge = AB.select_indicator(pH=14.5)
        self.assertTrue(near_edge["ok"])
        self.assertGreaterEqual(len(near_edge["warnings"]), 1)
        self.assertTrue(near_edge["recommended"])
        from_titration = AB.select_indicator(
            analyte={"acid": "acetic-acid"},
            titrant={"kind": "strong-base"},
            analyteConcentration=0.10,
            analyteVolumeML=25,
            titrantConcentration=0.10,
        )
        self.assertEqual(from_titration["recommended"]["id"], "phenolphthalein")
        assert_close(self, from_titration["pH"], 8.722, 0.02)
        self.assertTrue(from_titration["equivalence"])
        self.assertEqual(from_titration["equivalence"]["equivalenceVolumeML"], 25.0)


class ValidationAndInvariantTests(unittest.TestCase):
    def test_errors_are_structured(self):
        errors = [
            AB.acid_ph(acid="not-an-acid", concentration=0.1),
            AB.acid_ph(acid="acetic-acid", concentration=-0.1),
            AB.acid_ph(acid="acetic-acid", concentration=float("nan")),
            AB.acid_ph(pKa=[], concentration=0.1),
            AB.acid_ph(pKa=["nope"], concentration=0.1),
            AB.base_ph(base="not-a-base", concentration=0.1),
            AB.base_ph(base="ammonia", concentration=-0.1),
            AB.strong_acid_ph(concentration=0.1, temperatureC=150),
            AB.strong_acid_ph(),
            AB.buffer_ph(acid="acetic-acid", acidConcentration=0.1),
            AB.buffer_ph(acid="acetic-acid", bufferIndex=1, acidConcentration=0.1, conjugateBaseConcentration=0.1),
            AB.buffer_ph(base="hydroxide", baseConcentration=0.1, conjugateAcidConcentration=0.1),
            AB.salt_ph(base="hydroxide", concentration=0.1),
            AB.salt_ph(acid="carbonic-acid", concentration=0.1, protonsRemoved=3),
            AB.titration_point(
                analyte={"acid": "acetic-acid"},
                titrant={"kind": "strong-acid"},
                analyteConcentration=0.1,
                analyteVolumeML=25,
                titrantConcentration=0.1,
                titrantVolumeML=10,
            ),
            AB.titration_point(
                analyte={"acid": "acetic-acid"},
                titrant={"base": "ammonia"},
                analyteConcentration=0.1,
                analyteVolumeML=25,
                titrantConcentration=0.1,
                titrantVolumeML=10,
            ),
            AB.titration_curve(
                analyte="not-a-compound",
                titrant={"kind": "strong-base"},
                analyteConcentration=0.1,
                analyteVolumeML=25,
                titrantConcentration=0.1,
            ),
            AB.titration_curve(
                analyte="acetate",
                titrant={"kind": "strong-base"},
                analyteConcentration=0.1,
                analyteVolumeML=25,
                titrantConcentration=0.1,
            ),
            AB.dilution_ph(solution={"kind": "strong-acid", "pH": 9}, dilutionFactor=10),
            AB.dilution_ph(solution={"kind": "strong-acid", "concentration": 0.1}, dilutionFactor=0),
            AB.dilution_ph(
                solution={"kind": "strong-acid", "concentration": 0.1},
                dilutionFactor=10,
                initialVolume=10,
                finalVolume=100,
                volumeUnit="gallons",
            ),
            AB.mix_acid_with_strong_base(
                acid="acetic-acid",
                acidConcentration=0.1,
                acidVolumeML=25,
                baseConcentration=0.1,
                baseVolumeML=12.5,
                volumeUnit="gallons",
            ),
            AB.indicator_color("not-an-indicator", 7),
            AB.indicator_color("phenolphthalein", float("nan")),
            AB.select_indicator(pH=float("nan")),
        ]
        for r in errors:
            self.assertFalse(r["ok"], json.dumps(r))
            self.assertIsInstance(r["error"]["code"], str)
            self.assertGreaterEqual(len(r["error"]["code"]), 3)
            self.assertIsInstance(r["error"]["message"], str)
            self.assertGreater(len(r["error"]["message"]), 3)
            self.assertIsInstance(r["warnings"], list)
        self.assertEqual(AB.acid_ph(acid="not-an-acid", concentration=0.1)["error"]["code"], "EUNKNOWN_ACID")
        self.assertEqual(AB.base_ph(base="not-a-base", concentration=0.1)["error"]["code"], "EUNKNOWN_BASE")
        self.assertEqual(AB.indicator_color("nope", 7)["error"]["code"], "EUNKNOWN_INDICATOR")
        weak_titrant = AB.titration_point(
            analyte={"acid": "acetic-acid"},
            titrant={"base": "ammonia"},
            analyteConcentration=0.1,
            analyteVolumeML=25,
            titrantConcentration=0.1,
            titrantVolumeML=10,
        )
        self.assertEqual(weak_titrant["error"]["code"], "EUNSUPPORTED_TITRANT")

    def test_steps_and_json_serialisation(self):
        results = [
            AB.strong_acid_ph(concentration=0.01),
            AB.strong_base_ph(concentration=0.01),
            AB.acid_ph(acid="acetic-acid", concentration=0.1),
            AB.acid_ph(acid="phosphoric-acid", concentration=0.1),
            AB.base_ph(base="ammonia", concentration=0.1),
            AB.salt_ph(acid="acetic-acid", concentration=0.1),
            AB.buffer_ph(acid="acetic-acid", acidConcentration=0.1, conjugateBaseConcentration=0.1),
            AB.prepare_buffer(acid="acetic-acid", targetPH=5.0, totalConcentration=0.1),
            AB.mix_strong_acid_base(acidConcentration=0.1, acidVolumeML=50, baseConcentration=0.1, baseVolumeML=50),
            AB.dilution_ph(solution={"kind": "strong-acid", "pH": 2}, dilutionFactor=10),
            AB.titration_point(
                analyte={"acid": "acetic-acid"},
                titrant={"kind": "strong-base"},
                analyteConcentration=0.1,
                analyteVolumeML=25,
                titrantConcentration=0.1,
                titrantVolumeML=12.5,
            ),
            AB.indicator_color("phenolphthalein", 9.15),
            AB.select_indicator(pH=8.7),
        ]
        for r in results:
            self.assertTrue(r["ok"])
            self.assertIsInstance(r["steps"], list)
            self.assertGreaterEqual(len(r["steps"]), 2)
            for step in r["steps"]:
                self.assertIsInstance(step["title"], str)
                self.assertGreater(len(step["title"]), 3)
                self.assertIsInstance(step["detail"], str)
                self.assertGreater(len(step["detail"]), 10)
                if "latex" in step:
                    self.assertIsInstance(step["latex"], str)
            text = json.dumps(r, allow_nan=False)
            self.assertNotIn("NaN", text)
            self.assertNotIn("Infinity", text)
            round_trip = json.loads(text)
            self.assertTrue(round_trip["ok"])
            self.assertEqual(round_trip.get("pHFormatted"), r.get("pHFormatted"))

    def test_invariants(self):
        acid_ids = ["acetic-acid", "formic-acid", "hydrofluoric-acid", "phosphoric-acid", "sulfuric-acid", "carbonic-acid"]
        concentrations = [1e-4, 1e-3, 0.01, 0.1]
        for acid_id in acid_ids:
            previous = float("inf")
            for c in concentrations:
                r = AB.acid_ph(acid=acid_id, concentration=c)
                assert_close(self, r["pH"] + r["pOH"], r["pKw"], 1e-8, acid_id)
                assert_close(self, r["h"] * r["oh"], r["kw"], r["kw"] * 1e-8, acid_id)
                assert_close(self, sum(r["fractions"]), 1.0, 1e-12, acid_id)
                self.assertLessEqual(r["pH"], previous + 1e-9)
                previous = r["pH"]
                avg = sum(i * f for i, f in enumerate(r["fractions"]))
                residual = r["h"] - r["oh"] - c * avg
                assert_close(self, residual, 0.0, max(1e-12, r["h"] * 1e-8), acid_id)
        for base_id in ["ammonia", "methylamine", "pyridine", "aniline"]:
            previous = float("-inf")
            for c in concentrations:
                r = AB.base_ph(base=base_id, concentration=c)
                assert_close(self, r["pH"] + r["pOH"], r["pKw"], 1e-8, base_id)
                assert_close(self, r["h"] * r["oh"], r["kw"], r["kw"] * 1e-8, base_id)
                self.assertGreaterEqual(r["pH"], previous - 1e-9)
                previous = r["pH"]
                residual = r["h"] + c * r["fractions"][0] - r["oh"]
                assert_close(self, residual, 0.0, max(1e-12, r["oh"] * 1e-8), base_id)
        diluted = AB.dilution_ph(solution={"kind": "strong-acid", "concentration": 0.1}, dilutionFactor=10)
        assert_close(self, diluted["pHAfter"] - diluted["pHBefore"], 1.0, 1e-3)
        weak = AB.dilution_ph(solution={"acid": "acetic-acid", "concentration": 0.1}, dilutionFactor=10)
        assert_close(self, weak["pHAfter"] - weak["pHBefore"], 0.5, 0.05)
        cap1 = AB.buffer_capacity(
            acid="acetic-acid", acidConcentration=0.1, conjugateBaseConcentration=0.1, pH=4.7447 - 0.5
        )
        cap2 = AB.buffer_capacity(
            acid="acetic-acid", acidConcentration=0.1, conjugateBaseConcentration=0.1, pH=4.7447 + 0.5
        )
        assert_close(self, cap1["beta"], cap2["beta"], 2e-3)


class ExtremeCaseTests(unittest.TestCase):
    def test_extreme_cases_stay_finite_and_warn(self):
        strong = AB.strong_acid_ph(concentration=200)
        self.assertTrue(strong["ok"])
        assert_close(self, strong["pH"], -math.log10(200), 1e-6)
        self.assertGreaterEqual(len(strong["warnings"]), 1)
        ultra_dilute = AB.acid_ph(acid="acetic-acid", concentration=1e-10)
        self.assertTrue(ultra_dilute["ok"])
        assert_close(self, ultra_dilute["pH"], 7.0, 0.05)
        buffer_ultra_dilute = AB.buffer_ph(
            acid="acetic-acid", acidConcentration=1e-8, conjugateBaseConcentration=1e-8
        )
        self.assertTrue(buffer_ultra_dilute["ok"])
        self.assertGreaterEqual(len(buffer_ultra_dilute["warnings"]), 1)
        short_curve = AB.titration_curve(
            analyte={"acid": "acetic-acid"},
            titrant={"kind": "strong-base"},
            analyteConcentration=0.1,
            analyteVolumeML=25,
            titrantConcentration=0.1,
            maxVolumeML=5,
        )
        self.assertTrue(short_curve["ok"])
        self.assertTrue(any("maxVolumeML" in w for w in short_curve["warnings"]))
        huge = AB.titration_point(
            analyte={"acid": "acetic-acid"},
            titrant={"kind": "strong-base"},
            analyteConcentration=0.1,
            analyteVolumeML=25,
            titrantConcentration=0.1,
            titrantVolumeML=1e9,
        )
        self.assertTrue(huge["ok"])
        self.assertEqual(huge["region"], "excess-titrant")
        unreachable = AB.prepare_buffer(acid="acetic-acid", targetPH=0.5, totalConcentration=0.1)
        self.assertTrue(unreachable["ok"])
        self.assertGreaterEqual(len(unreachable["warnings"]), 1)
        self.assertTrue(math.isfinite(unreachable["pH"]))
        strong_base_only = AB.mix_acid_with_strong_base(
            acid="acetic-acid",
            acidConcentration=0.1,
            acidVolumeML=0,
            baseConcentration=0.05,
            baseVolumeML=25,
        )
        self.assertTrue(strong_base_only["ok"])
        assert_close(self, strong_base_only["pH"], 12.70, 0.02)
        h3po4_first = AB.mix_acid_with_strong_base(
            acid="phosphoric-acid",
            acidConcentration=0.05,
            acidVolumeML=40,
            baseConcentration=0.10,
            baseVolumeML=20,
        )
        self.assertEqual(h3po4_first["region"], "equivalence")
        assert_close(self, h3po4_first["equivalentsPerMole"], 1.0, 1e-9)


class ParityVectorTests(unittest.TestCase):
    def test_vectors_match(self):
        api = AB.ACIDS_BASES_API
        checked = 0
        for case in VECTORS["cases"]:
            fn = api[case["api"]]
            actual = project(fn(case["options"]))
            diff = deep_diff(case["expect"], actual, f"{case['api']} ({case['name']})")
            self.assertIsNone(diff, diff or "")
            checked += 1
        scalar = {
            "pKwAtTemperature": AB.pkw_at_temperature,
            "kwAtTemperature": AB.kw_at_temperature,
            "pKaToKa": AB.pka_to_ka,
            "kaToPKa": AB.ka_to_pka,
            "formatPH": AB.format_ph,
            "formatScientific": AB.format_scientific,
        }
        for case in VECTORS["scalarCases"]:
            actual = project(scalar[case["api"]](*case["args"]))
            diff = deep_diff(case["expect"], actual, f"{case['api']} ({case['name']})")
            self.assertIsNone(diff, diff or "")
            checked += 1
        self.assertGreaterEqual(checked, 140)
        self.assertTrue(any("acetic acid 0.10 M" in c["name"] for c in VECTORS["cases"]))
        self.assertTrue(any("HCl 0.010 M" in c["name"] for c in VECTORS["cases"]))

    def test_cross_runtime_js_matches_vectors(self):
        candidates = []
        if os.environ.get("NODE_BIN"):
            candidates.append(os.environ["NODE_BIN"])
        for name in ("node", "nodejs"):
            found = shutil.which(name)
            if found:
                candidates.append(found)
        node = None
        for candidate in candidates:
            try:
                probe = subprocess.run([candidate, "--version"], capture_output=True, text=True, encoding="utf-8", timeout=20)
            except Exception:
                continue
            if probe.returncode == 0:
                node = candidate
                break
        if not node:
            self.skipTest("Node.js is not available on PATH")
        script = """
import fs from 'node:fs';
import * as AB from './app/js/core/acids_bases.js';
const project = (v) => {
  if (Array.isArray(v)) return v.map(project);
  if (v && typeof v === 'object') {
    const out = {};
    for (const k of Object.keys(v).sort()) {
      if (k === 'steps' || k === 'assumptions' || k === 'method') continue;
      if (v[k] === undefined) continue;
      out[k] = project(v[k]);
    }
    return out;
  }
  return v;
};
const same = (a, b) => {
  if (typeof a === 'boolean' || typeof b === 'boolean') return a === b;
  if (typeof a === 'number' && typeof b === 'number') {
    if (Number.isNaN(a) && Number.isNaN(b)) return true;
    return Math.abs(a - b) <= 1e-7 * Math.max(Math.abs(a), Math.abs(b), 1e-12) + 1e-15;
  }
  if (a && b && typeof a === 'object' && typeof b === 'object') {
    if (Array.isArray(a) !== Array.isArray(b)) return false;
    if (Array.isArray(a)) return a.length === b.length && a.every((x, i) => same(x, b[i]));
    const ka = Object.keys(a), kb = Object.keys(b);
    return ka.length === kb.length && ka.every((k) => k in b && same(a[k], b[k]));
  }
  return a === b;
};
const vectors = JSON.parse(fs.readFileSync('./tests/parity_vectors.json', 'utf8'));
for (const c of vectors.cases) {
  if (!same(c.expect, project(AB[c.api](c.options)))) {
    console.error('MISMATCH', c.api, c.name);
    process.exit(1);
  }
}
for (const c of vectors.scalarCases) {
  if (!same(c.expect, project(AB[c.api](...c.args)))) {
    console.error('SCALAR MISMATCH', c.api, c.name);
    process.exit(1);
  }
}
console.log('PARITY_OK', vectors.cases.length + vectors.scalarCases.length);
"""
        res = subprocess.run([node, "--input-type=module", "-e", script], cwd=ROOT, capture_output=True, text=True, encoding="utf-8", timeout=120)
        self.assertEqual(res.returncode, 0, res.stderr or res.stdout)
        self.assertIn("PARITY_OK", res.stdout)


if __name__ == "__main__":
    unittest.main()
