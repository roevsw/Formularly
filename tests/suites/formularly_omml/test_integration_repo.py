"""Integration checks against the repository's eqbridge and ast_bridge code."""
from __future__ import annotations

import io
import re
import sys
import tempfile
import unittest
from pathlib import Path

from support import REPO, ROOT, legacy_example

from equation_editor.formularly_omml.astmodel import (
    ast_equivalent, char_node, create_math, normalize_math, template_node,
)
from equation_editor.formularly_omml.convert import convert_document, omml_to_own_object, own_object_to_omml
from equation_editor.formularly_omml.latex import ast_to_latex
from equation_editor.formularly_omml.legacy import scan_legacy
from equation_editor.formularly_omml.opc import Package
from equation_editor.formularly_omml.omml_emit import validate_omml
from equation_editor.formularly_omml.omml_parse import omml_to_ast

if REPO is not None and str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))


def collect_own_objects_for_test(pkg, eq_id):
    from equation_editor.formularly_omml.store import collect_own_objects
    for obj in collect_own_objects(pkg):
        if obj.id == eq_id:
            return obj
    raise AssertionError(f"missing {eq_id}")


def canonical_json_for_test(value):
    from equation_editor.formularly_omml.astmodel import canonical_json, normalize_math
    return canonical_json(normalize_math(value))


def _chars(s):
    return [char_node(c) for c in s]


CASES = {
    "js": {"version": 1, "type": "math", "style": "display", "children": [
        {"type": "char", "value": "x", "role": "variable"},
        {"type": "char", "value": "=", "role": "relation"},
        {"type": "template", "template": "frac", "slots": [
            [{"type": "char", "value": "1", "role": "number"}],
            [{"type": "char", "value": "2", "role": "number"}]], "props": {"variant": "bar"}}]},
    "frac": create_math([template_node("frac", [_chars("a"), _chars("b")], {"variant": "bar"})]),
    "root": create_math([template_node("root", [_chars("x"), _chars("3")], {"index": True})]),
    "sqrt": create_math([template_node("root", [_chars("x")], {"index": False})]),
    "scripts": create_math([template_node("scripts", [_chars("x"), _chars("i"), _chars("2")],
                                          {"hasSub": True, "hasSup": True})]),
    "sub": create_math([template_node("scripts", [_chars("x"), _chars("i"), []],
                                      {"hasSub": True, "hasSup": False})]),
    "sup": create_math([template_node("scripts", [_chars("x"), [], _chars("2")],
                                      {"hasSub": False, "hasSup": True})]),
    "nary": create_math([template_node("nary", [_chars("x"), _chars("n"), _chars("2")],
                                       {"op": "∑", "limits": "abovebelow", "integral": False})]),
    "fence": create_math([template_node("fence", [[_chars("x")]], {"left": "(", "right": ")"})]),
    "binom": create_math([template_node("binom", [_chars("n"), _chars("k")], {})]),
    "cases": create_math([template_node("cases", [[_chars("1")], [_chars("2")]], {})]),
    "matrix": create_math([{"type": "matrix", "rows": [{"cells": [[char_node("1")], [char_node("2")]]}],
                            "props": {"fence": "paren"}}]),
    "accent": create_math([template_node("accent", [_chars("x")], {"kind": "hat"})]),
    "overbrace": create_math([template_node("overunder", [_chars("a+b"), [_chars("n")]],
                                            {"kind": "overbrace"})]),
    "arrow": create_math([template_node("arrow", [[_chars("a")], [_chars("b")]], {"kind": "rightarrow"})]),
    "pile": create_math([{"type": "pile", "rows": [_chars("a"), _chars("b")], "props": {"align": "c"}}]),
}

LATEX_CASES = ["js", "frac", "root", "sqrt", "scripts", "sub", "sup", "fence", "binom",
               "cases", "matrix", "accent", "overbrace", "arrow", "pile"]


def _repo_modules():
    try:
        from equation_editor import ast_bridge, documents  # type: ignore
        from equation_editor.eqbridge import omml as repo_omml  # type: ignore
    except Exception as exc:  # pragma: no cover - depends on checkout
        return None, None, None, exc
    return ast_bridge, documents, repo_omml, None


class TestAstBridgeCompatibility(unittest.TestCase):
    def setUp(self):
        self.ast_bridge, self.documents, self.repo_omml, err = _repo_modules()
        if self.ast_bridge is None:
            self.skipTest(f"repository package unavailable: {err}")

    def test_latex_serialiser_matches(self):
        for name in LATEX_CASES:
            with self.subTest(name=name):
                ast = normalize_math(CASES[name])
                self.assertEqual(ast_to_latex(ast), self.ast_bridge.js_ast_to_latex(ast), name)

    def test_repo_omml_parses_equivalently(self):
        from lxml import etree
        for name, ast in CASES.items():
            with self.subTest(name=name):
                xml = etree.tostring(self.ast_bridge.js_ast_to_omml(normalize_math(ast)),
                                     encoding="unicode")
                parsed = omml_to_ast(xml)
                ok, diff = ast_equivalent(ast, parsed)
                self.assertTrue(ok, f"{name}: {diff}")
                self.assertTrue(validate_omml(xml)["ok"])

    def test_repo_omml_builders_validate(self):
        O = self.repo_omml
        el = O.o_math(
            O.frac([O.mi("a")], [O.mi("b")]),
            O.rad([O.mi("x")], [O.mn("3")]),
            O.s_sup([O.mi("x")], [O.mn("2")]),
            O.s_sub([O.mi("x")], [O.mi("i")]),
            O.s_sub_sup([O.mi("x")], [O.mi("i")], [O.mn("2")]),
            O.s_pre([O.mi("a")], [O.mi("b")], [O.mi("X")]),
            O.nary("∑", sub=[O.mi("n")], sup=[O.mi("∞")], e=[O.mi("x")]),
            O.d([[O.mi("x")], [O.mi("y")]], beg="(", end=")", sep="|"),
            O.matrix([[[O.mn("1")], [O.mn("2")]]]),
            O.eq_arr([[O.mi("a")], [O.mi("b")]]),
            O.acc("^", [O.mi("x")]),
            O.bar([O.mi("x")], pos="top"),
            O.func([O.mn("sin")], [O.mi("x")]),
            O.lim_low([O.mn("lim")], [O.mi("x")]),
            O.lim_upp([O.mi("x")], [O.mn("2")]),
            O.box([O.mi("x")]),
            O.border_box([O.mi("x")]),
            O.group_chr("⏞", [O.mi("x")]),
            O.phant([O.mi("x")]),
        )
        res = validate_omml(el)
        self.assertTrue(res["ok"], res["errors"])

    def test_legacy_examples_validate(self):
        for name in ("equation-samples.docx", "equation-samples.pptx"):
            p = legacy_example(name)
            if p is None:
                self.skipTest("example unavailable")
            from lxml import etree
            pkg = Package(str(p))
            part = "word/document.xml" if pkg.kind() == "docx" else "ppt/slides/slide1.xml"
            root = pkg.xml(part)
            count = 0
            for el in root.iter():
                tag = getattr(el, "tag", None)
                if isinstance(tag, str) and tag.endswith("}oMathPara"):
                    res = validate_omml(el)
                    self.assertTrue(res["ok"], (name, res["errors"]))
                    count += 1
            self.assertGreater(count, 0)


class TestRepoDocumentConversion(unittest.TestCase):
    def setUp(self):
        self.ast_bridge, self.documents, self.repo_omml, err = _repo_modules()
        if self.documents is None:
            self.skipTest(f"repository package unavailable: {err}")

    def test_docx_export_converts(self):
        js_ast = CASES["js"]
        res = self.documents.build_docx(
            "Legacy", [{"latex": r"x = \frac{1}{2}", "ast": js_ast, "numbered": True},
                       {"latex": "E = mc^2", "ast": js_ast}],
            {"numbered": True})
        self.assertTrue(res["ok"])
        conv = convert_document(res["bytes"])
        self.assertTrue(conv["ok"], conv["warnings"])
        self.assertEqual(conv["converted"], 2)
        self.assertEqual(conv["remaining_omml"], [])
        self.assertEqual(conv["unwrapped_sdt"], 2)
        pkg = Package(conv["data"])
        doc = pkg.read("word/document.xml").decode("utf-8")
        self.assertNotIn("oMath", doc)
        self.assertNotIn("sdtLocked", doc)
        recs = {e["id"]: e for e in conv["equations"]}
        for eq_id, rep in recs.items():
            self.assertTrue(rep["matches_omml"])
            self.assertEqual(rep["ast_source"], "stored")
        try:
            import docx  # type: ignore
            with tempfile.TemporaryDirectory() as td:
                out = Path(td) / "conv.docx"
                out.write_bytes(conv["data"])
                d = docx.Document(str(out))
                self.assertEqual(len(d.inline_shapes), 2)
                self.assertEqual(len(d.paragraphs), 3)
        except ImportError:
            pass

    def test_pptx_export_converts(self):
        js_ast = CASES["js"]
        res = self.documents.build_pptx("Deck", [{"latex": "E = mc^2", "ast": js_ast}], {})
        self.assertTrue(res["ok"])
        conv = convert_document(res["bytes"])
        self.assertTrue(conv["ok"], conv["warnings"])
        self.assertEqual(conv["converted"], 1)
        self.assertEqual(conv["remaining_omml"], [])
        pkg = Package(conv["data"])
        slide = pkg.read("ppt/slides/slide1.xml").decode("utf-8")
        self.assertNotIn("oMath", slide)
        self.assertIn("Formularly Equation", slide)
        try:
            import pptx  # type: ignore
            with tempfile.TemporaryDirectory() as td:
                out = Path(td) / "conv.pptx"
                out.write_bytes(conv["data"])
                prs = pptx.Presentation(str(out))
                self.assertEqual(len(prs.slides), 1)
                self.assertEqual(len(prs.slides[0].shapes), 1)
        except ImportError:
            pass

    def test_eqpic_renderer_roundtrip(self):
        try:
            from equation_editor import eqpic  # type: ignore
        except Exception:
            self.skipTest("eqpic not available")
        from equation_editor.formularly_omml.integrate import (
            eqpic_renderer, from_eqbridge_record, picture_payload_from_bytes,
            to_eqbridge_record,
        )
        from equation_editor.formularly_omml.png_meta import extract_png_payload, extract_svg_payload
        p = legacy_example("quadratic-formula.docx")
        if p is None:
            self.skipTest("example unavailable")
        conv = convert_document(str(p), renderer=eqpic_renderer)
        self.assertTrue(conv["ok"], conv["warnings"])
        self.assertEqual(conv["converted"], 1)
        pkg = Package(conv["data"])
        png_parts = [n for n in pkg.names() if n.endswith(".png")]
        svg_parts = [n for n in pkg.names() if n.endswith(".svg")]
        self.assertEqual(len(png_parts), 1)
        self.assertEqual(len(svg_parts), 1)
        png = pkg.read(png_parts[0])
        svg = pkg.read(svg_parts[0])
        payload = eqpic.payload_from_png(png)
        if hasattr(payload, "to_dict"):
            payload = payload.to_dict()
        self.assertEqual(payload["id"], "eq_58TZT64EJSJ5")
        self.assertTrue(payload["ast"]["children"])
        self.assertEqual(extract_png_payload(png)["id"], "eq_58TZT64EJSJ5")
        self.assertEqual(extract_svg_payload(svg)["id"], "eq_58TZT64EJSJ5")
        obj = picture_payload_from_bytes(png)
        self.assertEqual(obj.id, "eq_58TZT64EJSJ5")
        self.assertTrue(obj.ast["children"])
        store_obj = collect_own_objects_for_test(pkg, "eq_58TZT64EJSJ5")
        ok, diff = ast_equivalent(obj.ast, store_obj.ast)
        self.assertTrue(ok, diff)
        # The inline lowering agrees with the renderer's measured baseline.
        doc = pkg.read("word/document.xml").decode("utf-8")
        pos = int(re.search(r'<w:position w:val="(-?\d+)"', doc).group(1))
        self.assertEqual(pos, payload["render"]["position_halfpoints"])
        rec = to_eqbridge_record(store_obj)
        back = from_eqbridge_record(rec)
        self.assertEqual(back.id, store_obj.id)
        self.assertEqual(canonical_json_for_test(back.ast), canonical_json_for_test(store_obj.ast))
        self.assertIn(b"<svg", svg)

    def test_default_renderer_uses_eqpic_when_available(self):
        try:
            from equation_editor import eqpic  # type: ignore
        except Exception:
            self.skipTest("eqpic not available")
        from equation_editor.formularly_omml.png_meta import extract_png_payload
        p = legacy_example("quadratic-formula.docx")
        if p is None:
            self.skipTest("example unavailable")
        conv = convert_document(str(p))
        self.assertTrue(conv["ok"], conv["warnings"])
        pkg = Package(conv["data"])
        png_names = [n for n in pkg.names() if n.endswith(".png")]
        self.assertEqual(len(png_names), 1)
        payload = extract_png_payload(pkg.read(png_names[0]))
        self.assertEqual(payload.get("schema"), "formularly.equation.picture/1")
        self.assertEqual(payload.get("id"), "eq_58TZT64EJSJ5")
        self.assertTrue(payload.get("ast", {}).get("children"))

    def test_scanned_equations_emit_valid_omml(self):
        p = legacy_example("equation-samples.docx")
        if p is None:
            self.skipTest("example unavailable")
        for eq in scan_legacy(str(p)):
            obj, _rep = omml_to_own_object(eq.unit_el, kind=eq.kind, eq_id=eq.eq_id)
            out = own_object_to_omml(obj)
            self.assertTrue(out["ok"], out["validation"]["errors"])
            self.assertTrue(out["round_trip_equivalent"], out["round_trip_diff"])


if __name__ == "__main__":
    unittest.main()
