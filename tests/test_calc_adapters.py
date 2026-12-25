"""Unit and parity tests for python/calc_adapters.py.

Run from the package directory:

    python3 -m unittest discover -s tests -p 'test_*.py' -v
"""

import json
import pathlib
import random
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from equation_editor import calc_adapters as c  # noqa: E402


def load_fixtures():
    with open(ROOT / "tests" / "fixtures" / "adapter-cases.json", encoding="utf-8") as fh:
        return json.load(fh)


class DecimalCanonicalisationTests(unittest.TestCase):
    def test_exact_decimal_literals(self):
        cases = [
            ("0.10", "0.1"), (".5", "0.5"), ("5.", "5"), ("007", "7"), ("-0", "0"), ("-0.0", "0"),
            ("1.2300e2", "123"), ("1e-3", "0.001"), ("1.2e-3", "0.0012"), ("3e8", "300000000"),
            ("+2.50", "2.5"), ("0.000", "0"), ("123456789012345678901234567890", "123456789012345678901234567890"),
            (0.1, "0.1"), (-2, "-2"),
        ]
        for value, expected in cases:
            self.assertEqual(c.canonicalize_decimal(value), expected, value)

    def test_invalid_literals(self):
        for bad in ("abc", "", "1e99999", "1.2.3", "1/2"):
            with self.assertRaises(c.CalcError):
                c.canonicalize_decimal(bad)
        with self.assertRaises(c.CalcError) as ctx:
            c.canonicalize_decimal("1e99999")
        self.assertEqual(ctx.exception.code, "number_too_large")
        with self.assertRaises(c.CalcError) as ctx:
            c.canonicalize_decimal(float("inf"))
        self.assertEqual(ctx.exception.code, "invalid_number")


class SymbolAndFunctionTests(unittest.TestCase):
    def test_symbol_names(self):
        self.assertEqual(c.canonical_symbol_name("π"), "pi")
        self.assertEqual(c.canonical_symbol_name("PI"), "pi")
        self.assertEqual(c.canonical_symbol_name("θ"), "theta")
        self.assertEqual(c.canonical_symbol_name("Theta"), "Theta")
        self.assertEqual(c.canonical_symbol_name("Ans"), "ans")
        self.assertEqual(c.canonical_symbol_name("infinity"), "inf")
        self.assertEqual(c.canonical_symbol_name("E"), "E")

    def test_constants_and_functions(self):
        self.assertEqual(c.constant_name("e"), "e")
        self.assertIsNone(c.constant_name("E"))
        self.assertEqual(c.constant_name("theta"), "theta")
        self.assertIsNone(c.constant_name("foo"))
        self.assertTrue(c.is_function_name("Sin"))
        self.assertTrue(c.is_function_name("ncr"))
        self.assertEqual(c.function_info("ncr")["name"], "nCr")
        self.assertEqual(c.function_info("arcsin")["name"], "asin")


class IRTests(unittest.TestCase):
    def test_rewrites(self):
        self.assertEqual(c.canonicalize(c.neg(c.num(3))), {"type": "num", "value": "-3"})
        self.assertEqual(c.canonicalize(c.neg(c.neg(c.sym("x")))), {"type": "sym", "name": "x"})
        self.assertEqual(c.canonicalize(c.call("sqrt", [c.num(4)])),
                         {"type": "root", "index": None, "radicand": {"type": "num", "value": "4"}})
        self.assertEqual(c.canonicalize(c.call("cbrt", [c.sym("x")]))["index"], {"type": "num", "value": "3"})
        self.assertEqual(c.canonicalize(c.call("SIN", [c.sym("x")]))["name"], "sin")
        self.assertEqual(c.canonicalize(c.call("ncr", [c.num(5), c.num(2)]))["name"], "nCr")
        self.assertEqual(c.canonicalize(c.call("mod", [c.num(7), c.num(3)]))["op"], "mod")
        self.assertEqual(c.canonicalize(c.call("fact", [c.num(5)]))["type"], "factorial")
        self.assertEqual(c.canonicalize(c.call("deg", [c.num(30)]))["type"], "degree")
        self.assertEqual(c.canonicalize(c.op("×", c.num(2), c.num(3)))["op"], "*")
        self.assertEqual(c.canonicalize(c.matrix([[c.num(1)]], "bmatrix"))["fence"], "bracket")
        self.assertEqual(c.canonicalize({"type": "chem", "raw": "H2O"})["kind"], "formula")
        self.assertEqual(c.canonicalize({"type": "chem", "raw": "H2 + O2 -> H2O"})["kind"], "equation")

    def test_solution_normalisation(self):
        expected = c.solution("x", [c.num(2), c.num(3)])
        self.assertEqual(c.canonicalize(c.relation("=", c.sym("x"), c.list_([c.num(2), c.num(3)]))), expected)
        self.assertEqual(c.canonicalize(c.list_([c.relation("=", c.sym("x"), c.num(2)), c.num(3)])), expected)
        self.assertEqual(c.canonicalize(c.list_([c.relation("=", c.sym("x"), c.num(2)),
                                                c.relation("=", c.sym("x"), c.num(3))])), expected)
        system = c.list_([c.relation("=", c.sym("x"), c.num(2)), c.relation("=", c.sym("y"), c.num(3))])
        self.assertEqual(c.canonicalize(system)["type"], "list")
        self.assertEqual(c.canonicalize(c.solution("x", [c.num(2)]))["type"], "relation")

    def test_validation_errors(self):
        self.assertTrue(c.validate_ir(c.add(c.num(1), c.num(2)))["ok"])
        bad = c.validate_ir({"type": "mystery"})
        self.assertFalse(bad["ok"])
        self.assertEqual(bad["errors"][0]["code"], "invalid_ir")
        bad_matrix = c.validate_ir(c.matrix([[c.num(1), c.num(2)], [c.num(3)]]))
        self.assertFalse(bad_matrix["ok"])
        self.assertIn("same length", bad_matrix["errors"][0]["message"])
        for node, fragment in [
            ({"type": "op", "op": "+", "args": [c.num(1)]}, "two operands"),
            ({"type": "op", "op": "%%", "args": [c.num(1), c.num(2)]}, "Unknown operator"),
            (c.call("sin", []), "expects 1 argument"),
            (c.call("nCr", [c.num(1)]), "expects 2 arguments"),
            (c.matrix([[]]), "non-empty"),
            (c.matrix([[c.num(1)]], "curly"), "Unknown matrix fence"),
            (c.neg(c.relation("=", c.sym("x"), c.num(1))), "unary minus"),
            (c.root(c.relation("=", c.sym("x"), c.num(1))), "Invalid radicand"),
        ]:
            with self.assertRaises(c.CalcError) as ctx:
                c.canonicalize(node)
            self.assertIn(fragment, ctx.exception.message)

    def test_serialisation_is_stable_and_key_sorted(self):
        node = c.add(c.num(1), c.mul(c.num(2), c.sym("x")))
        text = c.serialize_ir(node)
        self.assertEqual(text, '{"args":[{"type":"num","value":"1"},{"args":[{"type":"num","value":"2"},{"name":"x","type":"sym"}],"op":"*","type":"op"}],"op":"+","type":"op"}')
        self.assertEqual(c.serialize_ir(c.deserialize_ir(text)), text)
        self.assertEqual(c.ir_key(node), text)
        self.assertTrue(c.ir_equals(node, c.add(c.num("1.0"), c.mul(c.num("2.00"), c.sym("x")))))
        self.assertFalse(c.ir_equals(node, c.add(c.num(1), c.mul(c.num(2), c.sym("y")))))
        self.assertEqual(c.canonicalize({"type": "num", "value": "2", "extra": 1}), {"type": "num", "value": "2"})

    def test_canonical_text_precedence(self):
        self.assertEqual(c.to_canonical_text(c.add(c.mul(c.num(2), c.num(3)), c.num(4))), "2 * 3 + 4")
        self.assertEqual(c.to_canonical_text(c.mul(c.add(c.num(2), c.num(3)), c.num(4))), "(2 + 3) * 4")
        self.assertEqual(c.to_canonical_text(c.add(c.num(1), c.add(c.num(2), c.num(3)))), "1 + (2 + 3)")
        self.assertEqual(c.to_canonical_text(c.add(c.add(c.num(1), c.num(2)), c.num(3))), "1 + 2 + 3")
        self.assertEqual(c.to_canonical_text(c.div(c.num(1), c.mul(c.num(2), c.num(3)))), "1 / (2 * 3)")
        self.assertEqual(c.to_canonical_text(c.pow_(c.pow_(c.num(2), c.num(3)), c.num(2))), "(2^3)^2")
        self.assertEqual(c.to_canonical_text(c.pow_(c.num(2), c.pow_(c.num(3), c.num(2)))), "2^3^2")
        self.assertEqual(c.to_canonical_text(c.neg(c.pow_(c.sym("x"), c.num(2)))), "-x^2")
        self.assertEqual(c.to_canonical_text(c.pow_(c.neg(c.sym("x")), c.num(2))), "(-x)^2")
        self.assertEqual(c.to_canonical_text(c.pow_(c.num(2), c.num(-3))), "2^(-3)")
        self.assertEqual(c.to_canonical_text(c.factorial(c.add(c.sym("x"), c.num(1)))), "(x + 1)!")
        self.assertEqual(c.to_canonical_text(c.call("sin", [c.sym("x")])), "sin(x)")
        self.assertEqual(c.to_canonical_text(c.root(c.sym("x"), c.num(3))), "root(x, 3)")
        self.assertEqual(c.to_canonical_text(c.subscript(c.sym("x"), c.num(1))), "sub(x, 1)")
        self.assertEqual(c.to_canonical_text(c.vector([c.num(1), c.num(2), c.num(3)])), "[1, 2, 3]")
        self.assertEqual(c.to_canonical_text(c.matrix([[c.num(1), c.num(2)], [c.num(3), c.num(4)]], "bracket")), "[[1, 2], [3, 4]]")
        self.assertEqual(c.to_canonical_text(c.solution("x", [c.num(2), c.num(3)])), "x = 2, 3")
        self.assertEqual(c.to_canonical_text(c.integral(c.pow_(c.sym("x"), c.num(2)), variable="x", lower=c.num(0), upper=c.num(1))),
                         "\\int_{0}^{1} {x^2} \\, dx")
        self.assertEqual(c.to_canonical_text(c.sum_(c.sym("k"), variable="k", lower=c.num(1), upper=c.sym("n"))),
                         "\\sum_{k=1}^{n} {k}")
        self.assertEqual(c.to_canonical_text(c.derivative(c.mul(c.sym("x"), c.call("sin", [c.sym("x")])), variable="x")),
                         "\\frac{d}{dx} {x * sin(x)}")

    def test_traversal_and_precedence(self):
        tree = c.add(c.mul(c.num(2), c.sym("x")), c.factorial(c.num(3)))
        seen = []
        c.walk_ir(tree, lambda node, parent, path: seen.append(node["type"]))
        self.assertEqual(seen, ["op", "op", "num", "sym", "factorial", "num"])
        self.assertEqual(len(c.ir_children(tree)), 2)
        self.assertEqual(c.precedence_of(c.num("-1")), 4)
        self.assertEqual(c.precedence_of(c.num("1")), 7)
        self.assertEqual(c.precedence_of(c.pow_(c.sym("x"), c.num(2))), 5)


class InputParserTests(unittest.TestCase):
    def test_acceptance_inputs(self):
        self.assertEqual(c.parse_calculator_input("2+3×4"), c.add(c.num(2), c.mul(c.num(3), c.num(4))))
        self.assertEqual(c.parse_calculator_input("0.1+0.2"), c.add(c.num("0.1"), c.num("0.2")))
        self.assertEqual(c.parse_calculator_input("1/3 + 1/6"), c.add(c.div(c.num(1), c.num(3)), c.div(c.num(1), c.num(6))))
        self.assertEqual(c.parse_calculator_input("sin(30)"), c.call("sin", [c.num(30)]))
        self.assertEqual(c.parse_calculator_input("ln(e^2)"), c.call("ln", [c.pow_(c.sym("e"), c.num(2))]))
        self.assertEqual(c.parse_calculator_input("10!"), c.factorial(c.num(10)))
        self.assertEqual(c.parse_calculator_input("nCr(10,3)"), c.call("nCr", [c.num(10), c.num(3)]))
        self.assertEqual(c.parse_calculator_input("(1+2i)(3−i)"),
                         c.mul(c.add(c.num(1), c.mul(c.num(2), c.sym("i"))), c.sub(c.num(3), c.sym("i"))))
        self.assertEqual(c.parse_calculator_input("√(−4)"), c.root(c.num(-4)))
        self.assertEqual(c.parse_calculator_input("0xFF"), c.num(255))
        self.assertEqual(c.parse_calculator_input("x²−5x+6=0"),
                         c.relation("=", c.add(c.sub(c.pow_(c.sym("x"), c.num(2)), c.mul(c.num(5), c.sym("x"))), c.num(6)), c.num(0)))
        self.assertEqual(c.parse_calculator_input("x = 2, 3"), c.solution("x", [c.num(2), c.num(3)]))
        self.assertEqual(c.parse_calculator_input("x = 2, x = 3"), c.solution("x", [c.num(2), c.num(3)]))
        self.assertEqual(c.parse_calculator_input("∫₀¹ x² dx"),
                         c.integral(c.pow_(c.sym("x"), c.num(2)), variable="x", lower=c.num(0), upper=c.num(1)))
        self.assertEqual(c.parse_calculator_input("d/dx (x·sin x)"),
                         c.derivative(c.mul(c.sym("x"), c.call("sin", [c.sym("x")])), variable="x"))

    def test_try_parse_structure(self):
        ok = c.try_parse_calculator_input("1+2")
        self.assertTrue(ok["ok"])
        self.assertEqual(ok["value"], c.add(c.num(1), c.num(2)))
        bad = c.try_parse_calculator_input("2+")
        self.assertFalse(bad["ok"])
        self.assertEqual(bad["error"]["code"], "unexpected_end")
        self.assertEqual(bad["error"]["position"], 2)
        self.assertEqual(bad["error"]["line"], 1)
        self.assertEqual(bad["error"]["column"], 3)
        self.assertEqual(bad["error"]["name"], "CalcInputError")

    def test_options(self):
        self.assertEqual(c.detect_input_format("2+3*4"), "plain")
        self.assertEqual(c.detect_input_format("\\frac{1}{2}"), "mixed")
        with self.assertRaises(c.CalcError) as ctx:
            c.parse_calculator_input("\\frac{1}{2}", {"format": "plain"})
        self.assertEqual(ctx.exception.code, "unexpected_command")
        self.assertEqual(c.parse_calculator_input("ab", {"variables": ["ab"]}), c.sym("ab"))
        self.assertEqual(c.parse_calculator_input("ab"), c.mul(c.sym("a"), c.sym("b")))
        self.assertEqual(c.parse_calculator_input("g(x)", {"functions": ["g"]}), c.call("g", [c.sym("x")]))
        with self.assertRaises(c.CalcError) as ctx:
            c.parse_calculator_input("1+1", {"maxLength": 2})
        self.assertEqual(ctx.exception.code, "input_too_long")
        with self.assertRaises(c.CalcError) as ctx:
            c.parse_calculator_input("(" * 120 + "1" + ")" * 120)
        self.assertEqual(ctx.exception.code, "nesting_too_deep")

    def test_canonical_text_reparse(self):
        inputs = [
            "2+3×4", "1/3 + 1/6", "(1+2i)(3−i)", "√(−4)", "x = 2, 3", "2x+y=5, x−y=1",
            "∫₀¹ x² dx", "d/dx (x·sin x)", "|x|+1", "[[1,2],[3,4]]", "sin^2(x)+cos^2(x)=1",
            "\\frac{1}{3}+\\frac{1}{6}", "\\sqrt[3]{x}", "\\int_0^1 x^2 \\, dx",
            "\\lim_{x \\to 0} \\frac{\\sin x}{x}", "\\frac{d}{dx} x \\sin x",
            "\\begin{pmatrix}1&2\\\\3&4\\end{pmatrix}", "\\ce{2H2 + O2 -> 2H2O}",
        ]
        for text in inputs:
            ir = c.parse_calculator_input(text)
            canon = c.to_canonical_text(ir)
            self.assertEqual(c.serialize_ir(c.parse_calculator_input(canon)), c.serialize_ir(ir), text)


class FixtureParityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fixtures = load_fixtures()

    def test_input_cases(self):
        cases = self.fixtures["inputCases"]
        self.assertGreaterEqual(len(cases), 100)
        for case in cases:
            with self.subTest(name=case["name"]):
                ir = c.parse_calculator_input(case["input"], case.get("options"))
                self.assertEqual(json.loads(c.serialize_ir(ir)), case["ir"])
                self.assertEqual(c.to_canonical_text(ir), case["text"])
                self.assertEqual(c.normalize_calculator_input(case["input"], case.get("options")), case["text"])

    def test_error_cases(self):
        cases = self.fixtures["errorCases"]
        self.assertGreaterEqual(len(cases), 30)
        for case in cases:
            with self.subTest(name=case["name"]):
                res = c.try_parse_calculator_input(case["input"], case.get("options"))
                self.assertFalse(res["ok"])
                for key in ("code", "position", "line", "column", "message"):
                    self.assertEqual(res["error"].get(key), case[key], key)

    def test_editor_cases(self):
        cases = self.fixtures["editorCases"]
        self.assertGreaterEqual(len(cases), 30)
        for case in cases:
            with self.subTest(name=case["name"]):
                ir = c.from_editor_ast(case["editor"])
                self.assertEqual(json.loads(c.serialize_ir(ir)), case["ir"])
                self.assertEqual(c.to_canonical_text(ir), case["text"])
                doc = c.to_editor_ast(ir)
                self.assertEqual(json.loads(c.serialize_ir(c.from_editor_ast(doc))), case["ir"])

    def test_render_cases(self):
        cases = self.fixtures["renderCases"]
        self.assertGreaterEqual(len(cases), 50)
        for case in cases:
            with self.subTest(name=case["name"]):
                doc = c.to_editor_ast(case["ir"])
                self.assertEqual(doc, case["editor"])
                self.assertEqual(json.loads(c.serialize_ir(c.from_editor_ast(case["editor"]))), case["ir"])


class EditorBridgeTests(unittest.TestCase):
    @staticmethod
    def char_doc(text):
        nodes = [{"type": "space", "width": "thin"} if ch == " " else {"type": "char", "value": ch}
                 for ch in text]
        return {"version": 1, "type": "math", "style": "display", "children": nodes}

    def test_plain_character_documents(self):
        self.assertEqual(c.from_editor_ast(self.char_doc("1/3+1/6")),
                         c.add(c.div(c.num(1), c.num(3)), c.div(c.num(1), c.num(6))))
        self.assertEqual(c.from_editor_ast(self.char_doc("x=2,3")), c.solution("x", [c.num(2), c.num(3)]))
        self.assertEqual(c.from_editor_ast(self.char_doc("0xFF")), c.num(255))
        self.assertEqual(c.from_editor_ast(self.char_doc("2π")), c.mul(c.num(2), c.sym("pi")))
        self.assertEqual(c.from_editor_ast(self.char_doc("d/dx x^2")), c.derivative(c.pow_(c.sym("x"), c.num(2)), variable="x"))
        self.assertEqual(c.from_editor_ast(self.char_doc("total+1"), {"variables": ["total"]}), c.add(c.sym("total"), c.num(1)))

    def test_solution_rendering(self):
        sol = c.solution("x", [c.num(2), c.num(3)])
        doc = c.to_editor_ast(sol)
        self.assertEqual([n["value"] for n in doc["children"] if n["type"] == "char"], ["x", "=", "2", ",", "3"])
        self.assertEqual(c.from_editor_ast(doc), sol)
        repeated = c.to_editor_ast(sol, {"repeatVariable": True})
        self.assertEqual([n["value"] for n in repeated["children"] if n["type"] == "char"], ["x", "=", "2", ",", "x", "=", "3"])
        self.assertEqual(c.from_editor_ast(repeated), sol)
        sol2 = c.solution("x", [c.num(-1), c.div(c.num(1), c.num(2))])
        self.assertEqual(c.from_editor_ast(c.to_editor_ast(sol2)), sol2)

    def test_document_shapes(self):
        doc = c.to_editor_ast(c.div(c.num(1), c.num(3)))
        self.assertEqual(doc["type"], "math")
        self.assertEqual(doc["version"], 1)
        frac = doc["children"][0]
        self.assertEqual(frac["template"], "frac")
        self.assertEqual(frac["slots"][0][0]["value"], "1")
        self.assertEqual(frac["slots"][1][0]["value"], "3")
        root_doc = c.to_editor_ast(c.root(c.sym("x"), c.num(3)))
        self.assertEqual(root_doc["children"][0]["template"], "root")
        self.assertTrue(root_doc["children"][0]["props"]["index"])
        script_doc = c.to_editor_ast(c.parse_calculator_input("x_i^2"))
        script = script_doc["children"][0]
        self.assertEqual(script["template"], "scripts")
        self.assertEqual(script["slots"][1][0]["value"], "i")
        self.assertEqual(script["slots"][2][0]["value"], "2")
        mat_doc = c.to_editor_ast(c.matrix([[c.num(1), c.num(2)], [c.num(3), c.num(4)]], "bracket"))
        self.assertEqual(mat_doc["children"][0]["type"], "matrix")
        self.assertEqual(mat_doc["children"][0]["props"]["fence"], "bracket")
        chem_doc = c.to_editor_ast(c.chem("2H2 + O2 -> 2H2O"))
        self.assertEqual(chem_doc["children"][0]["template"], "chem-equation")
        self.assertEqual(chem_doc["children"][0]["props"]["source"], "2H2 + O2 -> 2H2O")

    def test_conversion_errors(self):
        with self.assertRaises(c.CalcAdapterError) as ctx:
            c.from_editor_ast({"version": 1, "type": "math", "children": []})
        self.assertEqual(ctx.exception.code, "empty_input")
        with self.assertRaises(c.CalcAdapterError) as ctx:
            c.from_editor_ast("1+2")
        self.assertEqual(ctx.exception.code, "invalid_editor_ast")
        unknown = {"type": "math", "children": [{"type": "template", "template": "mystery", "slots": [[]], "props": {}}]}
        with self.assertRaises(c.CalcAdapterError) as ctx:
            c.from_editor_ast(unknown)
        self.assertEqual(ctx.exception.code, "unsupported_node")
        self.assertIn("mystery", ctx.exception.message)
        chem_struct = {"type": "math", "children": [{"type": "chem-structure", "props": {"smiles": "CCO"}}]}
        with self.assertRaises(c.CalcAdapterError) as ctx:
            c.from_editor_ast(chem_struct)
        self.assertEqual(ctx.exception.code, "unsupported_node")
        with self.assertRaises(c.CalcAdapterError) as ctx:
            c.from_editor_ast({"type": "math", "children": [{"type": "char", "value": "±"}]})
        self.assertEqual(ctx.exception.code, "unexpected_character")
        with self.assertRaises(c.CalcAdapterError) as ctx:
            c.from_editor_ast({"type": "math", "children": [{"type": "char", "value": "x"},
                                                             {"type": "char", "value": "⋯"},
                                                             {"type": "char", "value": "y"}]})
        self.assertEqual(ctx.exception.code, "unsupported_token")
        with self.assertRaises(c.CalcError) as ctx:
            c.to_editor_ast({"type": "nope"})
        self.assertEqual(ctx.exception.code, "invalid_ir")

    def test_coerce_and_build_insertion(self):
        self.assertEqual(c.coerce_to_ir("1/2"), c.div(c.num(1), c.num(2)))
        self.assertEqual(c.coerce_to_ir("\\frac{1}{4}"), c.div(c.num(1), c.num(4)))
        self.assertEqual(c.coerce_to_ir(14), c.num(14))
        self.assertEqual(c.coerce_to_ir([1, 2, 3]), {"type": "list", "items": [c.num(1), c.num(2), c.num(3)]})
        self.assertEqual(c.coerce_to_ir({"exact": "1/2"}), c.div(c.num(1), c.num(2)))
        self.assertEqual(c.coerce_to_ir({"latex": "\\sqrt{2}"}), c.root(c.num(2)))
        self.assertEqual(c.coerce_to_ir({"value": "x = 2, 3"}), c.solution("x", [c.num(2), c.num(3)]))
        with self.assertRaises(c.CalcAdapterError):
            c.coerce_to_ir(None)
        with self.assertRaises(c.CalcAdapterError):
            c.coerce_to_ir({"nothing": True})

        eq = c.build_insertion("1/3+1/6", "1/2", {"mode": "equation"})
        self.assertEqual(eq["mode"], "equation")
        self.assertEqual(eq["ir"], c.relation("=", c.add(c.div(c.num(1), c.num(3)), c.div(c.num(1), c.num(6))),
                                              c.div(c.num(1), c.num(2))))
        self.assertEqual(c.from_editor_ast(eq["doc"]), eq["ir"])

        auto_solution = c.build_insertion("x^2-5x+6=0", "x = 2, 3")
        self.assertEqual(auto_solution["mode"], "result")
        self.assertEqual(auto_solution["ir"], c.solution("x", [c.num(2), c.num(3)]))

        auto_eq = c.build_insertion("2+3*4", "14")
        self.assertEqual(auto_eq["mode"], "equation")
        self.assertEqual(auto_eq["ir"], c.relation("=", c.add(c.num(2), c.mul(c.num(3), c.num(4))), c.num(14)))

        result_only = c.build_insertion("1/3+1/6", "1/2", {"mode": "result"})
        self.assertEqual(result_only["ir"], c.div(c.num(1), c.num(2)))
        expr_only = c.build_insertion("1/3+1/6", None, {"mode": "expression"})
        self.assertEqual(expr_only["mode"], "expression")

        system = c.build_insertion("2x+y=5, x-y=1", "x = 2, y = 1")
        self.assertEqual(system["mode"], "result")
        self.assertEqual(c.from_editor_ast(system["doc"]), system["ir"])

        with self.assertRaises(c.CalcAdapterError) as ctx:
            c.build_insertion(None, None)
        self.assertEqual(ctx.exception.code, "empty_insertion")
        with self.assertRaises(c.CalcAdapterError) as ctx:
            c.build_insertion("1+1", "2", {"mode": "sideways"})
        self.assertEqual(ctx.exception.code, "invalid_mode")
        with self.assertRaises(c.CalcAdapterError) as ctx:
            c.build_insertion("1, 2", "3, 4", {"mode": "equation"})
        self.assertEqual(ctx.exception.code, "invalid_equation")


    def test_chem_renderer_hook(self):
        doc = c.to_editor_ast(c.chem("2H2 + O2 -> 2H2O"),
                             {"chemRenderer": lambda raw, kind: [{"type": "text", "text": raw, "role": "chem"}]})
        self.assertEqual(doc["children"][0]["template"], "chem-equation")
        self.assertEqual(doc["children"][0]["slots"][0], [{"type": "text", "text": "2H2 + O2 -> 2H2O", "role": "chem"}])
        self.assertEqual(doc["children"][0]["props"]["source"], "2H2 + O2 -> 2H2O")
        self.assertEqual(c.from_editor_ast(doc), c.chem("2H2 + O2 -> 2H2O"))

    def test_result_to_editor_ast(self):
        doc = c.result_to_editor_ast({"latex": "\\frac{9}{2}"})
        self.assertEqual(c.from_editor_ast(doc), c.div(c.num(9), c.num(2)))
        self.assertEqual(c.result_to_editor_ast(c.num(3))["children"][0]["value"], "3")


class PropertyRoundTripTests(unittest.TestCase):
    def test_random_ir_round_trips(self):
        rng = random.Random(0x5EED)
        syms = ["x", "y", "z", "a", "b", "n", "theta", "pi", "e", "i", "ans"]
        fns = ["sin", "cos", "tan", "ln", "exp", "abs", "sqrt", "floor", "ceil", "sign", "asin", "log10"]
        ops = ["+", "-", "*", "/", "^", "mod"]

        def gen(depth=0):
            r = rng.random()
            if depth > 3 or r < 0.3:
                t = rng.random()
                if t < 0.45:
                    return {"type": "num", "value": rng.choice(["0", "1", "2", "3", "10", "0.5", "1.25", "-2", "100", "0.001"])}
                if t < 0.8:
                    return {"type": "sym", "name": rng.choice(syms)}
                if t < 0.9:
                    return {"type": "call", "name": "abs", "args": [gen(depth + 1)]}
                return {"type": "root", "index": {"type": "num", "value": "3"} if rng.random() < 0.3 else None,
                        "radicand": gen(depth + 1)}
            k = rng.random()
            if k < 0.34:
                return {"type": "op", "op": rng.choice(ops), "args": [gen(depth + 1), gen(depth + 1)]}
            if k < 0.44:
                return {"type": "neg", "arg": gen(depth + 1)}
            if k < 0.52:
                return {"type": "call", "name": rng.choice(fns), "args": [gen(depth + 1)]}
            if k < 0.58:
                return {"type": "factorial", "arg": gen(depth + 1)}
            if k < 0.62:
                return {"type": "percent", "arg": gen(depth + 1)}
            if k < 0.66:
                return {"type": "degree", "arg": gen(depth + 1)}
            if k < 0.72:
                return {"type": "sub", "base": {"type": "sym", "name": rng.choice(["x", "a", "v"])},
                        "sub": rng.choice([{"type": "num", "value": "1"}, {"type": "sym", "name": "i"}])}
            if k < 0.77:
                return {"type": "call", "name": "nCr", "args": [gen(depth + 1), gen(depth + 1)]}
            if k < 0.82:
                return {"type": "vector", "items": [gen(depth + 1), gen(depth + 1)]}
            if k < 0.88:
                return {"type": "matrix", "fence": rng.choice(["paren", "bracket"]),
                        "rows": [[gen(depth + 1), gen(depth + 1)], [gen(depth + 1), gen(depth + 1)]]}
            if k < 0.93:
                return {"type": "relation", "op": rng.choice(["=", "<", "<=", "!=", "≈"]),
                        "left": gen(depth + 1), "right": gen(depth + 1)}
            if k < 0.97:
                return {"type": "integral", "lower": gen(depth + 1) if rng.random() < 0.5 else None,
                        "upper": gen(depth + 1) if rng.random() < 0.5 else None,
                        "variable": "x" if rng.random() < 0.7 else None, "integrand": gen(depth + 1)}
            return {"type": "solution", "variable": rng.choice(["x", "y"]),
                    "values": [gen(depth + 1), gen(depth + 1)]}

        checked = 0
        attempts = 0
        while checked < 150 and attempts < 600:
            attempts += 1
            try:
                ir = c.canonicalize(gen())
                key = c.serialize_ir(ir)
            except c.CalcError:
                continue
            text = c.to_canonical_text(ir)
            self.assertEqual(c.serialize_ir(c.parse_calculator_input(text)), key, text)
            doc = c.to_editor_ast(ir)
            self.assertEqual(c.serialize_ir(c.from_editor_ast(doc)), key, text)
            checked += 1
        self.assertEqual(checked, 150)


if __name__ == "__main__":
    unittest.main()
