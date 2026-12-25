import json
import unittest
from pathlib import Path

from equation_editor.eqaccess import ast as A

FIXTURES = Path(__file__).resolve().parent / "fixtures"


class ClassificationTests(unittest.TestCase):
    def test_roles(self):
        self.assertEqual(A.classify_role("+"), "operator")
        self.assertEqual(A.classify_role("="), "relation")
        self.assertEqual(A.classify_role("("), "open")
        self.assertEqual(A.classify_role(")"), "close")
        self.assertEqual(A.classify_role(","), "punctuation")
        self.assertEqual(A.classify_role("7"), "number")
        self.assertEqual(A.classify_role("x"), "variable")
        self.assertEqual(A.classify_role("∑"), "operator")
        self.assertEqual(A.classify_role(" "), "space")
        self.assertEqual(A.classify_role("?"), "symbol")
        self.assertEqual(A.classify_role(""), "symbol")

    def test_greek_letters_are_variables(self):
        self.assertEqual(A.classify_role("α"), "variable")
        self.assertEqual(A.classify_role("Ω"), "variable")


class NormaliseTests(unittest.TestCase):
    def test_normalize_node_accepts_strings_arrays_and_unknown(self):
        self.assertEqual(A.normalize_node("x")["role"], "variable")
        row = A.normalize_node(["a", "b"])
        self.assertEqual(row["type"], "row")
        self.assertEqual([n["value"] for n in row["children"]], ["a", "b"])
        unknown = A.normalize_node({"type": "mystery", "x": 1})
        self.assertEqual(unknown["type"], "char")
        self.assertEqual(unknown["props"]["unknownNode"], {"type": "mystery", "x": 1})

    def test_normalize_math_shapes(self):
        from_list = A.normalize_math([A.char("x"), A.char("="), A.char("2")])
        self.assertEqual(from_list["type"], "math")
        self.assertEqual(from_list["style"], "display")
        self.assertEqual(len(from_list["children"]), 3)
        inline = A.normalize_math({"type": "math", "style": "inline", "children": []})
        self.assertEqual(inline["style"], "inline")
        wrapped = A.normalize_math(A.char("x"))
        self.assertEqual(wrapped["children"][0]["value"], "x")
        row = A.normalize_math({"type": "row", "children": [A.char("y")]})
        self.assertEqual(row["type"], "math")
        self.assertEqual(row["children"][0]["value"], "y")
        self.assertEqual(A.normalize_math(None)["children"], [])

    def test_canonical_json_is_key_sorted(self):
        text = A.canonical_json({"b": 1, "a": {"d": 2, "c": [3, 4]}})
        self.assertEqual(text, '{"a":{"c":[3,4],"d":2},"b":1}')
        self.assertTrue(A.nodes_equal({"a": 1, "b": 2}, {"b": 2, "a": 1}))

    def test_constructors_are_canonical(self):
        frac = A.frac([A.char("1")], [A.char("2")])
        self.assertEqual(frac["template"], "frac")
        self.assertEqual(frac["props"], {"variant": "bar"})
        self.assertEqual(frac["slots"][0][0]["role"], "number")
        scripts = A.scripts([A.char("x")], None, [A.char("2")], {"hasSup": True})
        self.assertEqual(scripts["slots"][1], [])
        self.assertTrue(scripts["props"]["hasSup"])
        self.assertFalse(scripts["props"]["hasSub"])
        self.assertEqual(A.sqrt([A.char("x")])["props"], {"index": False})
        self.assertEqual(len(A.sqrt([A.char("x")], [A.char("3")])["slots"]), 2)
        self.assertEqual(A.matrix([[[A.char("1")]]])["props"]["fence"], "paren")
        self.assertEqual(A.pile([[A.char("a")]])["props"]["align"], "c")

    def test_text_to_nodes_spaces(self):
        nodes = A.text_to_nodes("a b", "text")
        self.assertEqual(len(nodes), 3)
        self.assertEqual(nodes[1]["value"], "\u00a0")


class PlainTextTests(unittest.TestCase):
    def test_fraction_scripts_matrix_and_fence(self):
        frac = A.template("frac", [[A.char("1")], [A.char("2")]])
        self.assertEqual(A.to_plain_text(frac), "(1)/(2)")
        scripts = A.template("scripts", [[A.char("x")], [A.char("n")], [A.char("2")]])
        self.assertEqual(A.to_plain_text(scripts), "x_n^2")
        matrix = A.matrix([[[A.char("1")], [A.char("2")]], [[A.char("3")], [A.char("4")]]])
        self.assertEqual(A.to_plain_text(matrix), "1, 2; 3, 4")
        fence = A.fence("[", "]", [A.char("a")])
        self.assertEqual(A.to_plain_text(fence), "[a]")
        nary = A.nary("∑", [A.char("k")], [A.char("1")], [A.char("n")])
        self.assertEqual(A.to_plain_text(nary), "∑(k)")

    def test_chem_and_opaque_nodes(self):
        self.assertEqual(A.to_plain_text(A.chem_structure("CCO")), "CCO")
        self.assertEqual(A.to_plain_text(A.orbital("1s2")), "1s2")
        self.assertEqual(A.to_plain_text(A.lewis("O")), "O")


class ValidationTests(unittest.TestCase):
    def test_validate_ast(self):
        self.assertTrue(A.validate_ast(A.create_math([A.char("x")]))["ok"])
        bad = {"type": "math", "version": 1, "style": "display",
               "children": [{"type": "template", "template": "frac"}]}
        result = A.validate_ast(bad)
        self.assertFalse(result["ok"])
        self.assertTrue(any("missing slots" in e for e in result["errors"]))
        self.assertFalse(A.validate_ast({"type": "row"})["ok"])

    def test_node_stats(self):
        doc = A.create_math([A.char("x"), A.frac([A.char("1")], [A.char("2")])])
        stats = A.node_stats(doc)
        self.assertEqual(stats["nodes"], 5)
        self.assertEqual(stats["counts"]["template"], 1)

    def test_quadratic_fixture(self):
        data = json.loads((FIXTURES / "quadratic.eqe").read_text(encoding="utf-8"))
        doc = A.normalize_math(data["ast"])
        self.assertTrue(A.validate_ast(doc)["ok"])
        self.assertEqual(doc["style"], "display")
        self.assertTrue(any(n.get("template") == "frac" for n in A.iter_nodes(doc)))
        self.assertIn("±", A.to_plain_text(doc))


if __name__ == "__main__":
    unittest.main()
