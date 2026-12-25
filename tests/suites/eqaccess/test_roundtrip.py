import json
import unittest
from pathlib import Path

from equation_editor.eqaccess import a11y, ast as A, audit, mathml as M, speech as S

FIXTURES = Path(__file__).resolve().parent / "fixtures"
ch, tx, tpl = A.char, A.text, A.template


def documents():
    return {
        "quadratic": A.create_math([
            ch("x"), ch("="),
            A.frac([ch("-"), ch("b"), ch("±"),
                    A.sqrt([tpl("scripts", [[ch("b")], [], [ch("2")]], {"hasSup": True}),
                            ch("-"), ch("4"), ch("a"), ch("c")])],
                   [ch("2"), ch("a")])]),
        "sum": A.create_math([A.nary("∑", [ch("k"), tpl("scripts", [[ch("k")], [], [ch("2")]], {"hasSup": True})],
                                     [ch("k"), ch("="), ch("1")], [ch("n")])]),
        "integral": A.create_math([A.nary("∫", [ch("x"), ch("d"), ch("x")], [ch("0")], [ch("1")],
                                          props={"integral": True})]),
        "matrix": A.create_math([A.matrix([[[ch("1")], [ch("2")]], [[ch("3")], [ch("4")]]],
                                          {"fence": "bracket", "align": "l"})]),
        "cases": A.create_math([tpl("cases", [[ch("x"), ch("+"), ch("1")], [ch("-"), ch("x")]])]),
        "pile": A.create_math([A.pile([[ch("a")], [ch("b")]])]),
        "accents": A.create_math([A.accent("hat", [ch("x")]), A.accent("vec", [ch("v")]),
                                  A.accent("dot", [ch("y")]), A.accent("underdot", [ch("z")]),
                                  A.accent("prime", [ch("f")])]),
        "overunder": A.create_math([
            A.overunder("overline", [ch("A")]), A.overunder("underline", [ch("B")]),
            A.overunder("overbrace", [ch("a"), ch("+"), ch("b")], [tx("n")]),
            A.overunder("underbrace", [ch("a"), ch("+"), ch("b")], [tx("n")]),
            A.overunder("overset", [ch("=")], [tx("def")]),
            A.overunder("underset", [ch("=")], [tx("def")])]),
        "arrows": A.create_math([A.arrow("rightarrow", [tx("heat")], []),
                                 A.arrow("equilibrium", [tx("a")], [tx("b")]),
                                 A.arrow("mapsto")]),
        "tensor": A.create_math([tpl("scripts", [[ch("T")], [ch("i")], [ch("j")], [ch("k")], [ch("l")]],
                                     {"pre": True, "tensor": True, "hasSub": True, "hasSup": True})]),
        "prescript": A.create_math([tpl("scripts", [[ch("X")], [ch("a")], [ch("b")]],
                                        {"pre": True, "hasSub": True, "hasSup": True})]),
        "mixed": A.create_math([tpl("mixed", [[ch("2")], [ch("1")], [ch("2")]])]),
        "binom": A.create_math([tpl("binom", [[ch("n")], [ch("k")]])]),
        "longdiv": A.create_math([tpl("longdiv", [[ch("1"), ch("2")], [ch("3")]])]),
        "box": A.create_math([A.box("rect", [ch("E"), ch("="), ch("m"), tpl("scripts", [[ch("c")], [], [ch("2")]], {"hasSup": True})],
                                    {"fill": "#fff8cc", "stroke": "#333333"})]),
        "strike": A.create_math([A.strike("cross", [ch("x")]), A.strike("double", [ch("y")])]),
        "chem_formula": A.create_math([tpl("chem-formula", [[ch("H", "chem"), tpl("scripts", [[], [ch("2")], []]), ch("O", "chem")]]),
                                       tpl("chem-equation", [[tx("2H2 + O2 -> 2H2O", "chem")]])]),
        "opaque": A.create_math([A.chem_structure("CCO"), A.orbital("1s2 2s2"), A.lewis("O")]),
        "space": A.create_math([ch("a"), A.space("quad"), ch("b"), A.space("custom", 0.3)]),
        "styles": A.create_math([A.char("x", "variable", style="bold"), A.char("R", "blackboard"),
                                 A.char("g", "fraktur"), A.char("L", "script"), A.char("v", "vector"),
                                 tx("sin", "function"), tx("code", "mono")]),
        "fence": A.create_math([A.fence("⟨", "⟩", [ch("ψ")], {"middle": "|"})]),
        "fence_open": A.create_math([A.fence("{", "", [ch("x")])]),
        "frac_variants": A.create_math([A.frac([ch("1")], [ch("2")], "slash"),
                                        A.frac([ch("a")], [ch("b")], "beveled"),
                                        A.frac([ch("a")], [ch("b")], "piece")]),
        "colour": A.create_math([A.char("x", color="#ff0000"),
                                 A.frac([ch("1")], [ch("2")]) | {"color": "#00ff00"}]),
    }


class RoundTripTests(unittest.TestCase):
    def test_annotated_round_trip_is_exact_in_both_modes(self):
        for name, doc in documents().items():
            for mode in ("core", "full"):
                with self.subTest(name=name, mode=mode):
                    back = M.parse_mathml(M.to_mathml(doc, mode=mode))
                    self.assertEqual(A.canonical_json(back), A.canonical_json(doc))

    def test_structural_round_trip_preserves_meaning(self):
        for name, doc in documents().items():
            for mode in ("core", "full"):
                with self.subTest(name=name, mode=mode):
                    plain = M.parse_mathml(M.to_mathml(doc, mode=mode, semantics=False))
                    self.assertEqual(S.ast_to_speech(plain), S.ast_to_speech(doc))
                    self.assertEqual(S.linear_text(plain), S.linear_text(doc))

    def test_core_output_is_valid_and_accessible(self):
        for name, doc in documents().items():
            with self.subTest(name=name):
                alt = a11y.accessible_name(doc, max_len=None)
                report = audit.audit_mathml(M.to_mathml(doc, mode="core", alttext=alt))
                self.assertTrue(report.ok, report.format_text())

    def test_quadratic_fixture_round_trips(self):
        data = json.loads((FIXTURES / "quadratic.eqe").read_text(encoding="utf-8"))
        doc = A.normalize_math(data["ast"])
        self.assertEqual(S.linear_text(doc), "x = (-b ± √(b² - 4ac))/(2a)")
        self.assertEqual(S.ast_to_speech(doc).split()[0], "x")
        for mode in ("core", "full"):
            self.assertEqual(A.canonical_json(M.parse_mathml(M.to_mathml(doc, mode=mode))),
                             A.canonical_json(doc))
        report = audit.audit_mathml(doc)
        self.assertTrue(report.ok, report.format_text())


if __name__ == "__main__":
    unittest.main()
