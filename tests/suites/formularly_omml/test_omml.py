"""OMML parsing, emitting and validation tests."""
from __future__ import annotations

import unittest
import xml.etree.ElementTree as ET

from support import M_NS, W_NS, mq

from equation_editor.formularly_omml.astmodel import (
    ast_equivalent, char_node, create_math, normalize_math, space_node,
    template_node, text_node, validate_ast,
)
from equation_editor.formularly_omml.omml_emit import (
    ast_to_omml_element, ast_to_omml_para, ast_to_omml_xml, omml_lossy_features,
    validate_omml,
)
from equation_editor.formularly_omml.omml_parse import omml_element_to_ast, omml_to_ast


def chars(s, role=None):
    return [char_node(c, role) for c in s]


def wrap_math(inner: str) -> str:
    return f'<m:oMath xmlns:m="{M_NS}" xmlns:w="{W_NS}">{inner}</m:oMath>'


def run(text: str, rpr: str = "") -> str:
    return f"<m:r>{rpr}<m:t>{text}</m:t></m:r>"


ROUNDTRIP_CASES = {
    "frac": [template_node("frac", [chars("a"), chars("b")], {"variant": "bar"})],
    "frac_slash": [template_node("frac", [chars("a"), chars("b")], {"variant": "slash"})],
    "frac_beveled": [template_node("frac", [chars("a"), chars("b")], {"variant": "beveled"})],
    "frac_nobar": [template_node("frac", [chars("a"), chars("b")], {"variant": "noBar"})],
    "binom": [template_node("binom", [chars("n"), chars("k")], {})],
    "root_index": [template_node("root", [chars("x"), chars("3")], {"index": True})],
    "sqrt": [template_node("root", [chars("x")], {"index": False})],
    "scripts_both": [template_node("scripts", [chars("x"), chars("i"), chars("2")],
                                   {"hasSub": True, "hasSup": True})],
    "scripts_sub": [template_node("scripts", [chars("x"), chars("i"), []],
                                  {"hasSub": True, "hasSup": False})],
    "scripts_sup": [template_node("scripts", [chars("x"), [], chars("2")],
                                  {"hasSub": False, "hasSup": True})],
    "scripts_pre": [template_node("scripts", [chars("X"), chars("a"), chars("b")],
                                  {"pre": True, "hasSub": True, "hasSup": True})],
    "scripts_tensor": [template_node("scripts", [chars("T"), chars("i"), chars("j"), chars("k"), chars("l")],
                                     {"pre": True, "tensor": True, "hasSub": True, "hasSup": True})],
    "nary_sum": [template_node("nary", [chars("x"), chars("n"), chars("2")],
                               {"op": "∑", "limits": "abovebelow", "integral": False})],
    "nary_integral": [template_node("nary", [chars("x"), chars("0"), chars("1")],
                                    {"op": "∫", "limits": "scripts", "integral": True})],
    "nary_operator": [template_node("nary", [chars("f"), chars("x"), chars("y")],
                                    {"op": "lim", "limits": "abovebelow", "operatorText": True})],
    "fence": [template_node("fence", [[chars("x")]], {"left": "(", "right": ")"})],
    "fence_multi": [template_node("fence", [[chars("a")], [chars("b")]],
                                  {"left": "{", "right": "", "middle": "|"})],
    "cases": [template_node("cases", [[chars("1")], [chars("2")]], {})],
    "matrix_fence": [{"type": "matrix",
                      "rows": [{"cells": [[char_node("1")], [char_node("2")]]},
                               {"cells": [[char_node("3")], [char_node("4")]]}],
                      "props": {"align": "c", "colAligns": ["l", "r"], "fence": "bracket"}}],
    "accent_hat": [template_node("accent", [chars("x")], {"kind": "hat"})],
    "accent_vec": [template_node("accent", [chars("x")], {"kind": "vec"})],
    "accent_not": [template_node("accent", [chars("x")], {"kind": "not"})],
    "accent_prime": [template_node("accent", [chars("x")], {"kind": "prime"})],
    "accent_bar": [template_node("accent", [chars("x")], {"kind": "bar"})],
    "accent_overarrow": [template_node("accent", [chars("x")], {"kind": "overarrow"})],
    "overbrace": [template_node("overunder", [chars("a+b"), [chars("n")]], {"kind": "overbrace"})],
    "underbrace": [template_node("overunder", [chars("a+b"), [chars("n")]], {"kind": "underbrace"})],
    "overset": [template_node("overunder", [chars("="), [chars("def")]], {"kind": "overset"})],
    "underset_arrow": [template_node("overunder", [chars("→"), [chars("ign")]], {"kind": "underset"})],
    "overline": [template_node("overunder", [chars("x")], {"kind": "overline"})],
    "underline": [template_node("overunder", [chars("x")], {"kind": "underline"})],
    "arrow": [template_node("arrow", [[chars("a")], [chars("b")]], {"kind": "rightarrow"})],
    "arrow_equilibrium": [template_node("arrow", [[], [chars("cat")]], {"kind": "equilibrium"})],
    "box": [{"type": "box", "slots": [chars("x")], "props": {"shape": "rect"}}],
    "strike_single": [{"type": "strike", "slots": [chars("x")], "props": {"kind": "single"}}],
    "phantom": [template_node("phantom", [chars("x")], {})],
    "pile": [{"type": "pile", "rows": [chars("a"), chars("b")], "props": {"align": "c"}}],
    "pile_align": [{"type": "pile",
                    "rows": [chars("a"),
                             [char_node("&", "symbol", props={"alignMark": True}), *chars("b")]],
                    "props": {"align": "al"}}],
    "styles": [char_node("A", "vector"), char_node("R", "blackboard"),
               char_node("F", "fraktur"), char_node("S", "script"),
               char_node("m", "mono"), char_node("s", "sans"),
               char_node("t", "tensor"), char_node("x", "variable", color="FF0000"),
               char_node("q", "variable", style="bold")],
    "spaces": [text_node("hello world", "text"), space_node("quad"), space_node("thin"),
               space_node("medium"), space_node("thick"), space_node("custom", 0.25)],
    "greek": [char_node("α"), char_node("Ω"), char_node("−"), char_node("≤")],
    "function_name": [template_node("scripts", [chars("sin"), chars("x"), []],
                                    {"hasSub": True, "hasSup": False})],
}


class TestOmmlRoundtrip(unittest.TestCase):
    def test_all_constructs_roundtrip(self):
        for name, nodes in ROUNDTRIP_CASES.items():
            with self.subTest(name=name):
                ast = normalize_math(create_math(nodes, style="inline"))
                self.assertTrue(validate_ast(ast)["ok"], name)
                xml = ast_to_omml_xml(ast)
                self.assertIn("<m:oMath", xml)
                v = validate_omml(xml)
                self.assertTrue(v["ok"], f"{name}: {v['errors']}")
                back = omml_to_ast(xml)
                ok, diff = ast_equivalent(ast, back)
                self.assertTrue(ok, f"{name}: diff at {diff}")

    def test_display_wrapper_and_jc(self):
        ast = create_math([template_node("frac", [[char_node("a")], [char_node("b")]])],
                          style="display", metadata={"omml": {"jc": "center"}})
        el = ast_to_omml_element(ast)
        self.assertEqual(el.tag, mq("oMathPara"))
        xml = ast_to_omml_xml(ast)
        self.assertIn('<m:jc m:val="center"/>', xml.replace(" />", "/>"))
        self.assertTrue(validate_omml(xml)["ok"])
        back = omml_to_ast(xml)
        self.assertEqual(back["style"], "display")
        self.assertEqual(back["metadata"]["omml"]["jc"], "center")
        para = ast_to_omml_para(ast, jc="right")
        self.assertIn('m:val="right"', ET.tostring(para, encoding="unicode"))
        inline = ast_to_omml_xml(ast, display=False)
        self.assertNotIn("oMathPara", inline)

    def test_prefixes_and_xml_space(self):
        ast = create_math([text_node("two  words", "text"), char_node("x")], style="inline")
        xml = ast_to_omml_xml(ast)
        self.assertIn("xmlns:m=", xml)
        self.assertIn("xmlns:w=", xml)
        self.assertRegex(xml, r"<m:(oMath|r|t)\b")
        self.assertNotRegex(xml, r"<ns\d+:")
        self.assertIn('xml:space="preserve"', xml)
        parsed = ET.fromstring(xml)
        self.assertEqual(parsed.tag, mq("oMath"))

    def test_roundtrip_is_stable(self):
        for name, nodes in list(ROUNDTRIP_CASES.items())[:12]:
            xml1 = ast_to_omml_xml(create_math(nodes, style="inline"))
            xml2 = ast_to_omml_xml(omml_to_ast(xml1))
            self.assertEqual(validate_omml(xml2)["ok"], True, name)
            self.assertTrue(ast_equivalent(omml_to_ast(xml1), omml_to_ast(xml2))[0], name)


class TestOmmlParseDetails(unittest.TestCase):
    def test_run_styles_and_color(self):
        xml = wrap_math(
            '<m:r><m:rPr><m:sty m:val="p"/></m:rPr><m:t>sin</m:t></m:r>'
            '<m:r><m:rPr><m:sty m:val="b"/></m:rPr><m:t>A</m:t></m:r>'
            '<m:r><m:rPr><m:sty m:val="bi"/></m:rPr><m:t>T</m:t></m:r>'
            '<m:r><m:rPr><m:scr m:val="double-struck"/></m:rPr><m:t>R</m:t></m:r>'
            '<m:r><m:rPr><m:nor/></m:rPr><m:t>if </m:t></m:r>'
            f'<m:r><w:rPr><w:color w:val="FF0000"/></w:rPr><m:t>x</m:t></m:r>'
        )
        ast = omml_to_ast(xml)
        kids = ast["children"]
        self.assertEqual([k["role"] for k in kids[:3]], ["function", "function", "function"])
        self.assertEqual(kids[3]["role"], "vector")
        self.assertEqual(kids[4]["role"], "tensor")
        self.assertEqual(kids[5]["role"], "blackboard")
        self.assertEqual(kids[6], {"type": "text", "text": "if ", "role": "text"})
        self.assertEqual(kids[7]["value"], "x")
        self.assertEqual(kids[7]["color"], "FF0000")

    def test_math_alphanumeric_decoding(self):
        xml = wrap_math(
            '<m:r><m:t>\U0001D465</m:t></m:r>'
            '<m:r><m:t>\U0001D400</m:t></m:r>'
            '<m:r><m:t>\u211D</m:t></m:r>'
            '<m:r><m:t>\U0001D482</m:t></m:r>'
        )
        ast = omml_to_ast(xml)
        self.assertEqual([(n["value"], n["role"]) for n in ast["children"]],
                         [("x", "variable"), ("A", "vector"), ("R", "blackboard"), ("a", "tensor")])

    def test_spaces_map_to_widths(self):
        xml = wrap_math('<m:r><m:t xml:space="preserve">a\u2003b\u2009c d</m:t></m:r>')
        kids = omml_to_ast(xml)["children"]
        self.assertEqual(kids[1], {"type": "space", "width": "quad"})
        self.assertEqual(kids[3], {"type": "space", "width": "thin"})
        self.assertEqual(kids[5], {"type": "space", "width": "custom", "em": 0.25})
        back = ast_to_omml_xml(create_math(kids, style="inline"))
        self.assertTrue(ast_equivalent(create_math(kids, style="inline"), omml_to_ast(back))[0])

    def test_alignment_markers(self):
        xml = wrap_math(
            f'<m:r><m:aln/></m:r>'
        )
        ast = omml_to_ast(xml)
        self.assertTrue(ast["children"][0]["props"]["alignMark"])
        arr = f'<m:eqArr xmlns:m="{M_NS}"><m:e>{run("a")}{run("&amp;")}{run("b")}</m:e></m:eqArr>'
        ast2 = omml_to_ast(arr)
        pile = ast2["children"][0]
        self.assertEqual(pile["type"], "pile")
        self.assertEqual(pile["props"]["align"], "al")
        self.assertTrue(any((n.get("props") or {}).get("alignMark")
                            for n in pile["rows"][0]))

    def test_delimiters_and_cases(self):
        d = wrap_math(
            f'<m:d><m:dPr><m:begChr m:val="{{"/><m:sepChr m:val="|"/>'
            '<m:endChr m:val=""/></m:dPr>'
            f'<m:e>{run("x")}</m:e><m:e>{run("y")}</m:e></m:d>'
        )
        fence = omml_to_ast(d)["children"][0]
        self.assertEqual(fence["template"], "fence")
        self.assertEqual(fence["props"]["left"], "{")
        self.assertEqual(fence["props"]["right"], "")
        self.assertEqual(fence["props"]["middle"], "|")
        self.assertEqual(len(fence["slots"]), 2)
        cases = wrap_math(
            f'<m:d><m:dPr><m:begChr m:val="{{"/><m:endChr m:val=""/></m:dPr>'
            f'<m:e><m:eqArr><m:e>{run("1")}</m:e><m:e>{run("2")}</m:e></m:eqArr></m:e></m:d>'
        )
        node = omml_to_ast(cases)["children"][0]
        self.assertEqual(node["template"], "cases")
        self.assertEqual(len(node["slots"]), 2)
        binom = wrap_math(
            f'<m:d><m:dPr><m:begChr m:val="("/><m:endChr m:val=")"/></m:dPr>'
            f'<m:e><m:f><m:fPr><m:type m:val="noBar"/></m:fPr>'
            f'<m:num>{run("n")}</m:num><m:den>{run("k")}</m:den></m:f></m:e></m:d>'
        )
        b = omml_to_ast(binom)["children"][0]
        self.assertEqual(b["template"], "binom")

    def test_matrix_alignment_folding(self):
        xml = wrap_math(
            '<m:d><m:dPr><m:begChr m:val="["/><m:endChr m:val="]"/></m:dPr><m:e>'
            '<m:m><m:mPr><m:mcs>'
            '<m:mc><m:mcPr><m:count m:val="2"/><m:mcJc m:val="left"/></m:mcPr></m:mc>'
            '<m:mc><m:mcPr><m:count m:val="1"/><m:mcJc m:val="right"/></m:mcPr></m:mc>'
            '</m:mcs></m:mPr>'
            f'<m:mr><m:e>{run("1")}</m:e><m:e>{run("2")}</m:e><m:e>{run("3")}</m:e></m:mr>'
            '</m:m></m:e></m:d>'
        )
        node = omml_to_ast(xml)["children"][0]
        self.assertEqual(node["type"], "matrix")
        self.assertEqual(node["props"]["fence"], "bracket")
        self.assertEqual(node["props"]["colAligns"], ["l", "l", "r"])
        self.assertEqual(len(node["rows"][0]["cells"]), 3)

    def test_limits_functions_and_arrows(self):
        lim = wrap_math(
            f'<m:limLow><m:e>{run("lim")}</m:e><m:lim>{run("x→0")}</m:lim></m:limLow>'
        )
        node = omml_to_ast(lim)["children"][0]
        self.assertEqual(node["template"], "nary")
        self.assertTrue(node["props"]["operatorText"])
        self.assertEqual(node["props"]["op"], "lim")
        fn = wrap_math(
            f'<m:func><m:fName><m:limLow><m:e>{run("lim")}</m:e>'
            f'<m:lim>{run("x→0")}</m:lim></m:limLow></m:fName>'
            f'<m:e>{run("f(x)")}</m:e></m:func>'
        )
        f = omml_to_ast(fn)["children"][0]
        self.assertEqual(f["template"], "nary")
        self.assertEqual(len(f["slots"]), 5)
        self.assertTrue(f["slots"][0])
        arrow = wrap_math(
            f'<m:limUpp><m:e>{run("→", "<m:rPr><m:sty m:val=\"p\"/></m:rPr>")}</m:e>'
            f'<m:lim>{run("heat")}</m:lim></m:limUpp>'
        )
        a = omml_to_ast(arrow)["children"][0]
        self.assertEqual(a["template"], "arrow")
        self.assertEqual(a["props"]["kind"], "rightarrow")
        over = wrap_math(
            f'<m:limUpp><m:e><m:groupChr><m:groupChrPr><m:chr m:val="⏞"/>'
            f'<m:pos m:val="top"/></m:groupChrPr><m:e>{run("a+b")}</m:e></m:groupChr></m:e>'
            f'<m:lim>{run("n")}</m:lim></m:limUpp>'
        )
        ob = omml_to_ast(over)["children"][0]
        self.assertEqual(ob["template"], "overunder")
        self.assertEqual(ob["props"]["kind"], "overbrace")
        self.assertEqual(len(ob["slots"]), 2)

    def test_boxes_strikes_phantoms(self):
        strike = wrap_math(
            f'<m:borderBox><m:borderBoxPr><m:strikeH m:val="1"/></m:borderBoxPr>'
            f'<m:e>{run("x")}</m:e></m:borderBox>'
        )
        s = omml_to_ast(strike)["children"][0]
        self.assertEqual(s["type"], "strike")
        self.assertEqual(s["props"]["kind"], "single")
        box = wrap_math(f'<m:box><m:boxPr><m:noBreak m:val="1"/></m:boxPr><m:e>{run("y")}</m:e></m:box>')
        b = omml_to_ast(box)["children"][0]
        self.assertEqual(b["type"], "box")
        self.assertIn("noBreak", b["props"]["ommlBoxFlags"])
        ph = wrap_math(
            f'<m:phant><m:phantPr><m:show m:val="0"/></m:phantPr><m:e>{run("z")}</m:e></m:phant>'
        )
        p = omml_to_ast(ph)["children"][0]
        self.assertEqual(p["template"], "phantom")
        visible = wrap_math(
            f'<m:phant><m:phantPr><m:show m:val="1"/></m:phantPr><m:e>{run("z")}</m:e></m:phant>'
        )
        self.assertEqual(omml_to_ast(visible)["children"][0]["value"], "z")

    def test_unknown_container_keeps_children_and_reports(self):
        xml = wrap_math(f'<m:futureThing><m:r><m:t>z</m:t></m:r></m:futureThing>')
        report = {"unknown": []}
        ast = omml_element_to_ast(ET.fromstring(xml), report=report)
        self.assertEqual(ast["children"][0]["value"], "z")
        self.assertIn("futureThing", report["unknown"])

    def test_paragraph_wrapper_finds_nested_math(self):
        xml = (f'<w:p xmlns:w="{W_NS}" xmlns:m="{M_NS}"><w:r><w:t>Let </w:t></w:r>'
               f'{wrap_math(run("x"))[len("<m:oMath"):] if False else "<m:oMath>" + run("x") + "</m:oMath>"}'
               '</w:p>')
        ast = omml_to_ast(xml)
        self.assertEqual(ast["children"][0]["value"], "x")

    def test_a14_wrapper(self):
        xml = (
            f'<a14:m xmlns:a14="http://schemas.microsoft.com/office/drawing/2010/main" '
            f'xmlns:m="{M_NS}" xmlns:w="{W_NS}"><m:oMathPara><m:oMath>{run("x")}</m:oMath>'
            '</m:oMathPara></a14:m>'
        )
        ast = omml_to_ast(xml)
        self.assertEqual(ast["style"], "display")
        self.assertEqual(ast["children"][0]["value"], "x")


class TestOmmlValidation(unittest.TestCase):
    def test_valid_document(self):
        xml = wrap_math(f"<m:f><m:num>{run('a')}</m:num><m:den>{run('b')}</m:den></m:f>")
        res = validate_omml(xml)
        self.assertTrue(res["ok"], res["errors"])
        self.assertEqual(res["stats"]["counts"]["f"], 1)

    def test_rejects_bad_roots_and_namespaces(self):
        self.assertFalse(validate_omml("<w:document xmlns:w='%s'/>" % W_NS)["ok"])
        self.assertFalse(validate_omml("<oMath/>")["ok"])
        self.assertFalse(validate_omml("<m:oMath")["ok"])
        other = '<m:oMath xmlns:m="urn:wrong"><m:r><m:t>x</m:t></m:r></m:oMath>'
        self.assertFalse(validate_omml(other)["ok"])

    def test_structural_errors(self):
        no_den = wrap_math(f"<m:f><m:num>{run('a')}</m:num></m:f>")
        res = validate_omml(no_den)
        self.assertFalse(res["ok"])
        self.assertTrue(any("den" in e for e in res["errors"]))
        wrong_order = wrap_math(f"<m:f><m:den>{run('b')}</m:den><m:num>{run('a')}</m:num></m:f>")
        self.assertFalse(validate_omml(wrong_order)["ok"])
        empty_para = f'<m:oMathPara xmlns:m="{M_NS}"/>'
        self.assertFalse(validate_omml(empty_para)["ok"])
        bad_pre = wrap_math(f"<m:sPre><m:e>{run('x')}</m:e><m:sub>{run('a')}</m:sub>"
                            f"<m:sup>{run('b')}</m:sup></m:sPre>")
        self.assertFalse(validate_omml(bad_pre)["ok"])
        empty_r = wrap_math("<m:r/>")
        self.assertFalse(validate_omml(empty_r)["ok"])

    def test_property_value_errors(self):
        bad_jc = (f'<m:oMathPara xmlns:m="{M_NS}"><m:oMathParaPr><m:jc m:val="diagonal"/>'
                  f'</m:oMathParaPr><m:oMath>{run("x")}</m:oMath></m:oMathPara>')
        self.assertFalse(validate_omml(bad_jc)["ok"])
        bad_sty = wrap_math(f'<m:r><m:rPr><m:sty m:val="z"/></m:rPr><m:t>x</m:t></m:r>')
        self.assertFalse(validate_omml(bad_sty)["ok"])
        bad_type = wrap_math(f"<m:f><m:fPr><m:type m:val='weird'/></m:fPr>"
                             f"<m:num>{run('a')}</m:num><m:den>{run('b')}</m:den></m:f>")
        self.assertFalse(validate_omml(bad_type)["ok"])
        bad_bool = wrap_math(f"<m:nary><m:naryPr><m:subHide m:val='maybe'/></m:naryPr>"
                             f"<m:sub/><m:sup/><m:e>{run('x')}</m:e></m:nary>")
        self.assertFalse(validate_omml(bad_bool)["ok"])
        bad_count = wrap_math(
            "<m:m><m:mPr><m:mcs><m:mc><m:mcPr><m:count m:val='0'/>"
            "<m:mcJc m:val='center'/></m:mcPr></m:mc></m:mcs></m:mPr>"
            f"<m:mr><m:e>{run('1')}</m:e></m:mr></m:m>"
        )
        self.assertFalse(validate_omml(bad_count)["ok"])

    def test_unknown_element_strict(self):
        xml = wrap_math(f"<m:futureThing>{run('z')}</m:futureThing>")
        lenient = validate_omml(xml, strict=False)
        self.assertTrue(lenient["ok"])
        self.assertTrue(any("futureThing" in w for w in lenient["warnings"]))
        strict = validate_omml(xml, strict=True)
        self.assertFalse(strict["ok"])

    def test_lxml_element_input(self):
        el = ast_to_omml_element(create_math([char_node("x")], style="inline"))
        self.assertTrue(validate_omml(el)["ok"])

    def test_lossy_features(self):
        ast = create_math([
            template_node("longdiv", [chars("x"), chars("2")], {}),
            {"type": "chem-structure", "props": {"smiles": "CCO"}},
            {"type": "orbital", "props": {"config": "1s2"}},
            {"type": "lewis", "props": {"element": "O"}},
            {"type": "box", "slots": [chars("x")], "props": {"shape": "circle"}},
            {"type": "strike", "slots": [chars("x")], "props": {"kind": "double"}},
            {"type": "matrix", "rows": [{"cells": [[char_node("1")]]}],
             "props": {"colLines": [{"after": 0, "style": "solid"}]}},
        ])
        lossy = omml_lossy_features(ast)
        for expected in ("longdiv", "chem-structure", "orbital", "lewis",
                         "box-circle", "strike-double", "matrix-partition-lines"):
            self.assertIn(expected, lossy)
        clean = create_math([template_node("frac", [chars("a"), chars("b")])])
        self.assertEqual(omml_lossy_features(clean), [])


if __name__ == "__main__":
    unittest.main()
