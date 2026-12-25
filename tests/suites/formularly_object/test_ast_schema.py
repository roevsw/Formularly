"""Structural validation of the editor AST stored in a payload."""
from __future__ import annotations

import unittest

import _support as S

from equation_editor.formularly_object import ast_stats, validate_ast


def codes(report):
    return [i.code for i in report.errors], [i.code for i in report.warnings]


class ValidAstTests(unittest.TestCase):
    def test_quadratic_ast_is_valid(self):
        rep = validate_ast(S.quadratic_ast())
        self.assertTrue(rep.ok, rep.to_dict())
        self.assertEqual(rep.warnings, [])

    def test_partition_matrix_and_chemistry_nodes_are_valid(self):
        rep = validate_ast(S.partition_matrix_ast())
        self.assertTrue(rep.ok, rep.to_dict())

    def test_ast_stats(self):
        stats = ast_stats(S.quadratic_ast())
        self.assertEqual(stats["nodes"], 18)
        self.assertGreaterEqual(stats["depth"], 3)
        self.assertGreater(stats["characters"], 5)

    def test_extra_node_fields_are_preserved_not_rejected(self):
        ast = {
            "version": 1, "type": "math", "style": "inline",
            "children": [{"type": "char", "value": "x", "role": "variable",
                          "props": {"custom": [1, 2, 3]}}],
        }
        self.assertTrue(validate_ast(ast).ok)


class InvalidAstTests(unittest.TestCase):
    def test_bad_root(self):
        errs, _ = codes(validate_ast([]))
        self.assertIn("ast.root_not_object", errs)
        errs, _ = codes(validate_ast({"type": "row", "children": []}))
        self.assertIn("ast.root_type", errs)
        errs, _ = codes(validate_ast({"version": 2, "type": "math", "style": "display", "children": []}))
        self.assertIn("ast.root_version", errs)
        errs, _ = codes(validate_ast({"version": 1, "type": "math", "style": "block", "children": []}))
        self.assertIn("ast.root_style", errs)
        errs, _ = codes(validate_ast({"version": 1, "type": "math", "style": "display"}))
        self.assertIn("ast.root_children", errs)

    def test_char_requires_string_value_and_known_role(self):
        ast = {"version": 1, "type": "math", "style": "display",
               "children": [{"type": "char", "value": 5, "role": "variable"}]}
        errs, _ = codes(validate_ast(ast))
        self.assertIn("ast.char_value", errs)
        ast = {"version": 1, "type": "math", "style": "display",
               "children": [{"type": "char", "value": "x", "role": "purple"}]}
        errs, warns = codes(validate_ast(ast))
        self.assertIn("ast.role_unknown", errs)
        errs2, warns2 = codes(validate_ast(ast, strict=False))
        self.assertEqual(errs2, [])
        self.assertIn("ast.role_unknown", warns2)
        ast = {"version": 1, "type": "math", "style": "display",
               "children": [{"type": "char", "value": "x"}]}
        rep = validate_ast(ast)
        self.assertTrue(rep.ok)
        self.assertIn("ast.role_missing", rep.warning_codes())

    def test_text_node(self):
        ast = {"version": 1, "type": "math", "style": "display",
               "children": [{"type": "text", "text": 3, "role": "text"}]}
        errs, _ = codes(validate_ast(ast))
        self.assertIn("ast.text_value", errs)
        ast["children"][0]["text"] = "hello"
        self.assertTrue(validate_ast(ast).ok)

    def test_space_width_and_em(self):
        ast = {"version": 1, "type": "math", "style": "display",
               "children": [{"type": "space", "width": "huge", "em": -1}]}
        errs, _ = codes(validate_ast(ast))
        self.assertIn("ast.space_width_unknown", errs)
        self.assertIn("ast.space_em_invalid", errs)
        ast["children"][0] = {"type": "space", "width": "custom", "em": 0.5}
        self.assertTrue(validate_ast(ast).ok)

    def test_template_slots(self):
        ast = {"version": 1, "type": "math", "style": "display",
               "children": [{"type": "template", "template": "frac"}]}
        errs, _ = codes(validate_ast(ast))
        self.assertIn("ast.slots_missing", errs)
        ast["children"][0]["template"] = "mystery"
        ast["children"][0]["slots"] = [[], []]
        errs, _ = codes(validate_ast(ast))
        self.assertIn("ast.template_unknown", errs)
        errs, warns = codes(validate_ast(ast, strict=False))
        self.assertEqual(errs, [])
        self.assertIn("ast.template_unknown", warns)
        ast["children"][0]["slots"] = [[], "not-a-list"]
        errs, _ = codes(validate_ast(ast))
        self.assertIn("ast.slot_not_list", errs)

    def test_matrix_rows_and_cells(self):
        ast = {"version": 1, "type": "math", "style": "display",
               "children": [{"type": "matrix", "rows": [{"cells": [["bad"]]}]}]}
        errs, _ = codes(validate_ast(ast))
        self.assertIn("ast.node_not_object", errs)
        ast = {"version": 1, "type": "math", "style": "display",
               "children": [{"type": "matrix", "rows": [[[{"type": "char", "value": "a", "role": "variable"}]]]}]}
        errs, _ = codes(validate_ast(ast))
        self.assertIn("ast.matrix_row_invalid", errs)
        errs, warns = codes(validate_ast(ast, strict=False))
        self.assertEqual(errs, [])
        self.assertIn("ast.matrix_row_legacy", warns)
        ast = {"version": 1, "type": "math", "style": "display",
               "children": [{"type": "matrix"}]}
        errs, _ = codes(validate_ast(ast))
        self.assertIn("ast.matrix_rows_missing", errs)

    def test_pile_rows(self):
        ast = {"version": 1, "type": "math", "style": "display",
               "children": [{"type": "pile", "rows": [[{"type": "char", "value": "1", "role": "number"}]]}]}
        self.assertTrue(validate_ast(ast).ok)
        ast["children"][0]["rows"] = ["oops"]
        errs, _ = codes(validate_ast(ast))
        self.assertIn("ast.pile_row_not_list", errs)

    def test_slot_nodes_and_chemistry(self):
        ast = {"version": 1, "type": "math", "style": "display",
               "children": [{"type": "accent", "kind": "hat",
                             "slots": [[{"type": "char", "value": "x", "role": "variable"}]]}]}
        self.assertTrue(validate_ast(ast).ok)
        ast = {"version": 1, "type": "math", "style": "display",
               "children": [{"type": "chem-structure", "props": {}}]}
        errs, _ = codes(validate_ast(ast))
        self.assertIn("ast.smiles_missing", errs)
        ast = {"version": 1, "type": "math", "style": "display",
               "children": [{"type": "orbital", "props": {"config": "[Ne] 3s2"}}]}
        self.assertTrue(validate_ast(ast).ok)

    def test_unknown_node_type_and_bad_props(self):
        ast = {"version": 1, "type": "math", "style": "display",
               "children": [{"type": "widget", "props": {"fn": object()}}]}
        rep = validate_ast(ast)
        self.assertIn("ast.unknown_node_type", rep.codes())
        self.assertIn("ast.non_json_value", rep.codes())
        # a non-JSON value is never storable; unknown types are tolerated in lenient mode
        ast2 = {"version": 1, "type": "math", "style": "display",
                "children": [{"type": "widget", "props": {"x": 1}}]}
        rep = validate_ast(ast2, strict=False)
        self.assertTrue(rep.ok)
        self.assertIn("ast.unknown_node_type", rep.warning_codes())

    def test_nul_characters_and_non_finite_numbers(self):
        ast = {"version": 1, "type": "math", "style": "display",
               "children": [{"type": "char", "value": "x\x00", "role": "variable",
                             "props": {"size": float("nan")}}]}
        errs, _ = codes(validate_ast(ast))
        self.assertIn("ast.nul_string", errs)
        self.assertIn("ast.non_finite_number", errs)

    def test_depth_limit(self):
        node = {"type": "char", "value": "x", "role": "variable"}
        for _ in range(140):
            node = {"type": "fence", "slots": [[node]], "props": {"left": "(", "right": ")"}}
        ast = {"version": 1, "type": "math", "style": "display", "children": [node]}
        errs, _ = codes(validate_ast(ast))
        self.assertIn("ast.too_deep", errs)


if __name__ == "__main__":
    unittest.main()
