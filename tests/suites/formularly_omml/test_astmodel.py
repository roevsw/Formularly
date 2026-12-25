"""AST representation, canonical payload and LaTeX serialiser tests."""
from __future__ import annotations

import json
import unittest

from support import ROOT  # noqa: F401  (sets sys.path)

from equation_editor.formularly_omml.astmodel import (
    OwnEquationObject, ast_equivalent, ast_stats, canonical_json, char_node,
    classify_role, create_math, normalize_math, normalize_node, semantic_ast_hash,
    space_node, template_node, text_node, to_plain_text, validate_ast,
)
from equation_editor.formularly_omml.latex import ast_to_latex


class TestAstModel(unittest.TestCase):
    def test_classify_roles(self):
        self.assertEqual(classify_role("x"), "variable")
        self.assertEqual(classify_role("7"), "number")
        self.assertEqual(classify_role("+"), "operator")
        self.assertEqual(classify_role("="), "relation")
        self.assertEqual(classify_role("("), "open")
        self.assertEqual(classify_role(")"), "close")
        self.assertEqual(classify_role(","), "punctuation")
        self.assertEqual(classify_role("α"), "variable")
        self.assertEqual(classify_role("∞"), "symbol")
        self.assertEqual(classify_role(" "), "space")

    def test_normalize_math_shapes(self):
        bare = normalize_math({"type": "row", "children": ["a", "b"]})
        self.assertEqual(bare["type"], "math")
        self.assertEqual(bare["style"], "display")
        self.assertEqual([n["value"] for n in bare["children"]], ["a", "b"])
        inline = normalize_math(create_math([char_node("x")], style="inline"))
        self.assertEqual(inline["style"], "inline")
        meta = normalize_math(create_math([], style="display", metadata={"omml": {"jc": "center"}}))
        self.assertEqual(meta["metadata"]["omml"]["jc"], "center")
        weird = normalize_node({"type": "unknown-widget", "foo": 1})
        self.assertEqual(weird["type"], "char")
        self.assertEqual(weird["value"], "?")
        self.assertIn("unknownNode", weird["props"])

    def test_normalize_preserves_props_and_color(self):
        node = normalize_node({"type": "template", "template": "frac",
                               "slots": [[{"type": "char", "value": "a", "color": "FF0000"}],
                                         [{"type": "char", "value": "b"}]],
                               "props": {"variant": "slash"}})
        self.assertEqual(node["slots"][0][0]["color"], "FF0000")
        self.assertEqual(node["props"]["variant"], "slash")
        self.assertEqual(node["slots"][1][0]["role"], "variable")
        mat = normalize_node({"type": "matrix", "rows": [[[{"type": "char", "value": "1"}]]],
                              "props": {"fence": "bracket"}})
        self.assertEqual(mat["rows"][0]["cells"][0][0]["value"], "1")
        self.assertEqual(mat["props"]["fence"], "bracket")

    def test_canonical_json_and_hashes(self):
        a = {"b": 1, "a": [2, {"z": None, "y": True}]}
        b = {"a": [2, {"y": True, "z": None}], "b": 1}
        self.assertEqual(canonical_json(a), canonical_json(b))
        self.assertEqual(canonical_json(a), '{"a":[2,{"y":true,"z":null}],"b":1}')
        self.assertIn("π", canonical_json({"v": "π"}))
        self.assertEqual(canonical_json(1.0), "1")
        ast1 = create_math([char_node("x"), char_node("+"), char_node("1")])
        ast2 = normalize_math(json.loads(json.dumps(ast1)))
        self.assertEqual(semantic_ast_hash(ast1), semantic_ast_hash(ast2))
        ast3 = create_math([char_node("x"), char_node("-"), char_node("1")])
        self.assertNotEqual(semantic_ast_hash(ast1), semantic_ast_hash(ast3))

    def test_validate_ast(self):
        good = create_math([char_node("x"), template_node("frac", [[char_node("1")], [char_node("2")]])])
        self.assertTrue(validate_ast(good)["ok"])
        self.assertFalse(validate_ast({"type": "row", "children": []})["ok"])
        bad = {"version": 1, "type": "math", "style": "display",
               "children": [{"type": "template", "template": "frac", "slots": "nope"}]}
        res = validate_ast(bad)
        self.assertFalse(res["ok"])
        self.assertTrue(any("slots" in e for e in res["errors"]))
        bad_char = {"version": 1, "type": "math", "style": "display",
                    "children": [{"type": "char", "value": 3, "role": "variable"}]}
        self.assertFalse(validate_ast(bad_char)["ok"])
        unknown = {"version": 1, "type": "math", "children": [{"type": "mystery"}]}
        self.assertFalse(validate_ast(unknown)["ok"])
        preserved = create_math([{"type": "mystery", "x": 1}])
        self.assertEqual(preserved["children"][0]["value"], "?")
        self.assertEqual(preserved["children"][0]["props"]["unknownNode"]["x"], 1)
        warn = {"version": 1, "type": "math", "style": "display",
                "children": [{"type": "char", "value": "x", "role": "weird"}]}
        self.assertTrue(validate_ast(warn)["ok"])
        self.assertTrue(validate_ast(warn)["warnings"])

    def test_ast_equivalent_ignores_format_noise(self):
        a = create_math([char_node("x", color="FF0000"), char_node("+"), char_node("1")])
        b = create_math([
            {"type": "row", "children": [{"type": "char", "value": "x", "role": "variable"},
                                          {"type": "char", "value": " + 1", "role": "operator"}]},
        ])
        # Multi-char split is expanded; "+ 1" becomes operator/space/number chars.
        c = create_math([char_node("x"), char_node("+"), char_node("1")])
        ok, diff = ast_equivalent(a, c)
        self.assertTrue(ok, diff)
        ok2, diff2 = ast_equivalent(a, b)
        self.assertFalse(ok2)
        self.assertIsNotNone(diff2)
        frac_bar = create_math([template_node("frac", [[char_node("a")], [char_node("b")]], {"variant": "bar"})])
        frac_plain = create_math([template_node("frac", [[char_node("a")], [char_node("b")]])])
        self.assertTrue(ast_equivalent(frac_bar, frac_plain)[0])
        nary_auto = create_math([template_node("nary", [[char_node("x")], [], []], {"op": "∑"})])
        nary_lim = create_math([template_node("nary", [[char_node("x")], [], []], {"op": "∑", "limits": "auto"})])
        self.assertTrue(ast_equivalent(nary_auto, nary_lim)[0])

    def test_plain_text_and_stats(self):
        ast = create_math([
            template_node("frac", [[char_node("a")], [char_node("b")]]),
            template_node("scripts", [[char_node("x")], [char_node("1")], [char_node("2")]]),
            template_node("root", [[char_node("y")]]),
        ])
        self.assertIn("(a)/(b)", to_plain_text(ast))
        self.assertIn("x_1^2", to_plain_text(ast))
        self.assertIn("√(y)", to_plain_text(ast))
        stats = ast_stats(ast)
        self.assertGreater(stats["nodes"], 5)
        self.assertIn("template", stats["counts"])

    def test_latex_serialiser(self):
        ast = create_math([
            char_node("x"), char_node("="),
            template_node("frac", [[char_node("a")], [char_node("b")]]),
        ])
        self.assertEqual(ast_to_latex(ast), r"x=\frac{a}{b}")
        self.assertEqual(ast_to_latex(create_math([template_node("root", [[char_node("x")], [char_node("3")]], {"index": True})])),
                         r"\sqrt[3]{x}")
        self.assertEqual(ast_to_latex(create_math([template_node("root", [[char_node("x")]], {"index": False})])),
                         r"\sqrt{x}")
        mat = {"type": "matrix", "rows": [{"cells": [[char_node("1")], [char_node("2")]]}],
               "props": {"fence": "bracket"}}
        self.assertIn(r"\begin{bmatrix}", ast_to_latex(create_math([mat])))
        alpha = create_math([char_node("α")])
        self.assertEqual(ast_to_latex(alpha), r"\alpha")


class TestOwnEquationObject(unittest.TestCase):
    def _sample(self):
        ast = create_math([char_node("E"), char_node("="), char_node("m"), char_node("c"),
                           template_node("scripts", [[char_node("c")], [], [char_node("2")]],
                                         {"hasSub": False, "hasSup": True})])
        return OwnEquationObject.from_ast(
            ast, kind="inline", eq_id="eq_ABCDEFGHJKLM", source="editor", revision=4,
            latex=r"E = mc^2", metadata={"title": "Mass energy", "numbering": {"value": 2}},
            rendered={"width_pt": 42.0, "height_pt": 15.0, "baseline_pt": 3.0},
        )

    def test_canonical_payload_roundtrip(self):
        obj = self._sample()
        d = obj.to_dict()
        self.assertEqual(d["format"], "formularly.equation")
        self.assertEqual(d["version"], 1)
        self.assertEqual(d["id"], "eq_ABCDEFGHJKLM")
        self.assertEqual(d["revision"], 4)
        self.assertEqual(d["kind"], "inline")
        self.assertEqual(d["ast"]["style"], "inline")
        self.assertIn("hashes", d)
        self.assertEqual(len(d["hashes"]["ast"]), 64)
        self.assertEqual(len(d["hashes"]["payload"]), 64)
        text = obj.to_json()
        self.assertEqual(text, canonical_json(d))
        again = OwnEquationObject.from_json(text)
        self.assertEqual(again.to_json(), text)
        self.assertTrue(again.validate()["ok"])

    def test_tamper_detection(self):
        obj = self._sample()
        d = obj.to_dict()
        d["ast"]["children"][0]["value"] = "F"
        tampered = OwnEquationObject.from_dict(d)
        res = tampered.validate()
        self.assertTrue(res["ok"])
        self.assertTrue(any("hash" in w for w in res["warnings"]))

    def test_record_conversion_roundtrip(self):
        obj = self._sample()
        rec = obj.to_record_dict()
        for key in ("id", "kind", "ast", "latex", "rev", "source", "semantic_hash",
                    "format_hash", "created", "updated", "extra"):
            self.assertIn(key, rec)
        self.assertEqual(rec["rev"], 4)
        back = OwnEquationObject.from_dict(rec)
        self.assertEqual(back.id, obj.id)
        self.assertEqual(back.revision, 4)
        self.assertEqual(back.kind, "inline")
        self.assertEqual(back.metadata.get("title"), "Mass energy")
        self.assertEqual(back.metadata.get("numbering"), {"value": 2})
        self.assertEqual(canonical_json(back.ast), canonical_json(obj.ast))

    def test_from_dict_accepts_bare_ast_and_rejects_junk(self):
        obj = OwnEquationObject.from_dict({"type": "math", "style": "inline",
                                           "children": [{"type": "char", "value": "x"}]})
        self.assertTrue(obj.validate()["ok"])
        with self.assertRaises(ValueError):
            OwnEquationObject.from_dict([])  # type: ignore[arg-type]

    def test_revision_helpers(self):
        obj = self._sample()
        bumped = obj.with_revision(5, source="word")
        self.assertEqual(bumped.revision, 5)
        self.assertEqual(bumped.source, "word")
        self.assertEqual(obj.revision, 4)


if __name__ == "__main__":
    unittest.main()
