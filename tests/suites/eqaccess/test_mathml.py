import json
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

from equation_editor.eqaccess import a11y, ast as A, audit, mathml as M

FIXTURES = Path(__file__).resolve().parent / "fixtures"
ch, tx, tpl = A.char, A.text, A.template


def sample_doc():
    return A.create_math([
        ch("x"), ch("="),
        A.frac([ch("-"), ch("b"), ch("±"),
                A.sqrt([tpl("scripts", [[ch("b")], [], [ch("2")]], {"hasSup": True}),
                        ch("-"), ch("4"), ch("a"), ch("c")])],
               [ch("2"), ch("a")]),
    ])


def local(tag):
    return tag.rsplit("}", 1)[-1]


class SerialisationTests(unittest.TestCase):
    def test_root_attributes_and_annotation(self):
        doc = sample_doc()
        mml = M.to_mathml(doc)
        root = ET.fromstring(mml)
        self.assertEqual(local(root.tag), "math")
        self.assertEqual(root.tag, "{" + M.MATHML_NS + "}math")
        self.assertEqual(root.attrib["display"], "block")
        self.assertIn("application/x-equation-editor+json", mml)
        annotation = next(el for el in root.iter() if local(el.tag) == "annotation")
        payload = json.loads("".join(annotation.itertext()))
        self.assertEqual(A.canonical_json(payload), A.canonical_json(doc))

    def test_inline_style_and_semantics_off(self):
        doc = A.create_math([ch("x")], style="inline")
        mml = M.to_mathml(doc, semantics=False)
        self.assertIn('display="inline"', mml)
        self.assertNotIn("annotation", mml)
        self.assertNotIn("semantics", mml)

    def test_alttext_and_latex_annotation_are_escaped(self):
        doc = A.create_math([ch("x")])
        mml = M.to_mathml(doc, alttext='x < "y" & z', latex="x < y")
        root = ET.fromstring(mml)
        self.assertEqual(root.attrib["alttext"], 'x < "y" & z')
        self.assertIn('encoding="application/x-tex"', mml)
        self.assertIn("x &lt; y", mml)

    def test_document_has_declaration(self):
        text = M.to_mathml_document(A.create_math([ch("x")]))
        self.assertTrue(text.startswith('<?xml version="1.0" encoding="UTF-8"?>\n'))
        self.assertTrue(text.endswith("\n"))

    def test_basic_structure(self):
        doc = sample_doc()
        mml = M.to_mathml(doc, semantics=False)
        self.assertIn("<mfrac>", mml)
        self.assertIn("<msqrt>", mml)
        self.assertIn("<msup>", mml)
        self.assertIn("<mi>x</mi>", mml)
        self.assertIn("<mo>=</mo>", mml)
        self.assertIn("<mn>2</mn>", mml)
        self.assertIn("±", mml)

    def test_root_with_index_uses_mroot(self):
        doc = A.create_math([A.sqrt([ch("x")], [ch("3")])])
        mml = M.to_mathml(doc, semantics=False)
        self.assertIn("<mroot>", mml)
        self.assertNotIn("<msqrt>", mml)

    def test_nary_limits_above_below_and_scripts(self):
        sigma = A.nary("∑", [ch("k")], [ch("k"), ch("="), ch("1")], [ch("n")])
        self.assertIn("<munderover>", M.to_mathml(A.create_math([sigma]), semantics=False))
        integral = A.nary("∫", [ch("x")], [ch("0")], [ch("1")], props={"integral": True})
        text = M.to_mathml(A.create_math([integral]), semantics=False)
        self.assertIn("<msubsup>", text)
        self.assertIn('largeop="true"', text)

    def test_matrix_fences_and_alignment(self):
        matrix = A.matrix([[[ch("1")], [ch("2")]], [[ch("3")], [ch("4")]]],
                          {"fence": "bracket", "align": "l"})
        core = M.to_mathml(A.create_math([matrix]), mode="core", semantics=False)
        self.assertIn("<mtable>", core)
        self.assertIn('style="text-align:left"', core)
        self.assertIn('<mo stretchy="true" fence="true" form="prefix">[</mo>', core)
        self.assertNotIn("columnalign", core)
        full = M.to_mathml(A.create_math([matrix]), mode="full", semantics=False)
        self.assertIn('columnalign="left left"', full)

    def test_matrix_partition_lines(self):
        matrix = A.matrix([[[ch("1")], [ch("2")]], [[ch("3")], [ch("4")]]],
                          {"fence": None, "colLines": [{"after": 0}], "rowLines": [{"after": 0}]})
        full = M.to_mathml(A.create_math([matrix]), mode="full", semantics=False)
        self.assertIn('columnlines="solid"', full)
        self.assertIn('rowlines="solid"', full)

    def test_scripts_prescripts_and_tensor_order(self):
        tensor = tpl("scripts", [[ch("T")], [ch("i")], [ch("j")], [ch("k")], [ch("l")]],
                     {"pre": True, "tensor": True, "hasSub": True, "hasSup": True})
        text = M.to_mathml(A.create_math([tensor]), semantics=False)
        self.assertIn("<mmultiscripts>", text)
        # post scripts precede <mprescripts/>, prescripts follow it
        before, after = text.split("<mprescripts/>")
        self.assertIn("<mi>k</mi>", before)
        self.assertIn("<mi>l</mi>", before)
        self.assertIn("<mi>i</mi>", after)
        self.assertIn("<mi>j</mi>", after)

    def test_cases_uses_brace_and_table(self):
        cases = tpl("cases", [[ch("x"), ch("≥"), ch("0")], [ch("-"), ch("x")]])
        core = M.to_mathml(A.create_math([cases]), mode="core", semantics=False)
        self.assertIn(">{</mo>", core)
        self.assertIn("<mtable>", core)
        self.assertEqual(core.count("<mtr>"), 2)

    def test_accent_overunder_arrow(self):
        doc = A.create_math([
            A.accent("hat", [ch("x")]), A.accent("vec", [ch("v")]),
            A.accent("underdot", [ch("z")]), A.accent("prime", [ch("f")]),
            A.overunder("overline", [ch("A")]), A.overunder("overbrace", [ch("a")], [tx("n")]),
            A.arrow("equilibrium", [tx("a")], [tx("b")]),
        ])
        mml = M.to_mathml(doc, semantics=False)
        self.assertIn('<mover accent="true">', mml)
        self.assertIn("<munder accentunder=\"true\">", mml)
        self.assertIn("<msup>", mml)  # prime
        self.assertIn("\u23de", mml)  # overbrace
        self.assertIn("<munderover>", mml)  # labelled arrow

    def test_box_and_strike_core_and_full(self):
        box = A.box("rounded", [ch("x")], {"fill": "#fff8cc", "stroke": "#333333"})
        core = M.to_mathml(A.create_math([box]), mode="core", semantics=False)
        self.assertIn('data-formularly="box"', core)
        self.assertIn('data-shape="rounded"', core)
        self.assertIn("border-radius", core)
        self.assertNotIn("menclose", core)
        full = M.to_mathml(A.create_math([box]), mode="full", semantics=False)
        self.assertIn('notation="roundedbox"', full)
        strike = A.strike("cross", [ch("x")])
        self.assertIn('data-kind="cross"', M.to_mathml(A.create_math([strike]), semantics=False))
        self.assertIn("updiagonalstrike downdiagonalstrike",
                      M.to_mathml(A.create_math([strike]), mode="full", semantics=False))

    def test_chem_nodes_keep_markers(self):
        doc = A.create_math([tpl("chem-formula", [[ch("H", "chem"), ch("O", "chem")]]),
                             A.chem_structure("CCO")])
        core = M.to_mathml(doc, semantics=False)
        self.assertIn('data-formularly="chem-formula"', core)
        self.assertIn('data-formularly="chem-structure"', core)

    def test_space_widths(self):
        doc = A.create_math([A.space("quad"), A.space("custom", 0.3), A.space("thin")])
        text = M.to_mathml(doc, semantics=False)
        self.assertIn('width="1em"', text)
        self.assertIn('width="0.3em"', text)
        self.assertIn('width="0.1667em"', text)

    def test_colour_uses_global_mathcolor(self):
        doc = A.create_math([A.char("x", color="#ff0000"),
                             A.frac([ch("1")], [ch("2")]) | {"color": "#00ff00"}])
        text = M.to_mathml(doc, mode="core", semantics=False)
        self.assertIn('mathcolor="#ff0000"', text)
        self.assertIn('mathcolor="#00ff00"', text)


class MathMLCoreTests(unittest.TestCase):
    def test_core_encodes_variants_with_unicode(self):
        doc = A.create_math([
            A.char("x", "variable", style="bold"), A.char("R", "blackboard"),
            A.char("g", "fraktur"), A.char("L", "script"), A.char("v", "vector"),
            tx("code", "mono"),
        ])
        core = M.to_mathml(doc, mode="core", semantics=False)
        self.assertIn("<mi>𝐱</mi>", core)
        self.assertIn("<mi>ℝ</mi>", core)
        self.assertIn("<mi>𝔤</mi>", core)
        self.assertIn("<mi>ℒ</mi>", core)
        self.assertIn("<mi>𝐯</mi>", core)
        self.assertNotIn('mathvariant="bold"', core)
        self.assertNotIn('mathvariant="blackboard"', core)
        full = M.to_mathml(doc, mode="full", semantics=False)
        self.assertIn('mathvariant="bold"', full)
        self.assertIn('mathvariant="double-struck"', full)

    def test_core_uses_normal_mathvariant_only_for_upright_identifiers(self):
        doc = A.create_math([A.char("d", "function"), A.char("x", "variable")])
        core = M.to_mathml(doc, mode="core", semantics=False)
        self.assertIn('<mi mathvariant="normal">d</mi>', core)
        self.assertIn("<mi>x</mi>", core)

    def test_core_output_passes_audit(self):
        for doc in (sample_doc(), A.create_math([A.matrix([[[ch("1")], [ch("2")]]], {"fence": "paren"}),
                                                   A.cases if False else A.fence("(", ")", [ch("x")])])):
            alt = a11y.accessible_name(doc, max_len=None)
            report = audit.audit_mathml(M.to_mathml(doc, mode="core", alttext=alt))
            self.assertTrue(report.ok, report.format_text())
            self.assertNotIn("menclose", M.to_mathml(doc, mode="core"))
            self.assertNotIn("mfenced", M.to_mathml(doc, mode="core"))

    def test_audit_rejects_non_core_markup(self):
        bad = ('<math xmlns="http://www.w3.org/1998/Math/MathML" display="block" alttext="x">'
               '<mrow><menclose notation="box"><mi>x</mi></menclose>'
               '<mi mathvariant="bold">y</mi>'
               '<mtable columnalign="left"><mtr><mtd><mn>1</mn></mtd></mtr></mtable></mrow></math>')
        report = audit.audit_mathml(bad)
        codes = {f.code for f in report.findings}
        self.assertFalse(report.ok)
        self.assertIn("mathml.unknown-element", codes)
        self.assertIn("mathml.legacy-mathvariant", codes)
        self.assertIn("mathml.unknown-attribute", codes)


class ParserTests(unittest.TestCase):
    def test_annotated_round_trip_is_lossless(self):
        doc = sample_doc()
        back = M.parse_mathml(M.to_mathml(doc))
        self.assertEqual(A.canonical_json(back), A.canonical_json(doc))

    def test_annotation_encoding_alias(self):
        payload = A.canonical_json(sample_doc()).replace("]]>", "]]]]><![CDATA[>")
        mml = ('<math xmlns="http://www.w3.org/1998/Math/MathML">'
               '<semantics><mi>x</mi>'
               '<annotation encoding="application/x-formularly-ast+json"><![CDATA['
               + payload + ']]></annotation></semantics></math>')
        self.assertEqual(A.canonical_json(M.parse_mathml(mml)), A.canonical_json(sample_doc()))

    def test_plain_mathml_sample(self):
        doc = M.parse_mathml((FIXTURES / "plain.mathml").read_text(encoding="utf-8"))
        self.assertEqual(doc["style"], "inline")
        # Same layout the editor uses for plain text.
        self.assertEqual(A.to_plain_text(doc), "(1)/(2)+x^2")

    def test_bare_fragment_is_wrapped(self):
        doc = M.parse_mathml("<mfrac><mn>1</mn><mn>2</mn></mfrac>")
        self.assertEqual(A.to_plain_text(doc), "(1)/(2)")

    def test_mfenced_and_table(self):
        fenced = M.parse_mathml('<math xmlns="http://www.w3.org/1998/Math/MathML">'
                                '<mfenced open="[" close="]"><mi>a</mi><mi>b</mi></mfenced></math>')
        node = fenced["children"][0]
        self.assertEqual(node["template"], "fence")
        self.assertEqual(node["props"], {"left": "[", "right": "]"})
        table = M.parse_mathml(
            '<math xmlns="http://www.w3.org/1998/Math/MathML"><mtable>'
            '<mtr><mtd><mn>1</mn></mtd><mtd><mn>2</mn></mtd></mtr>'
            '<mtr><mtd><mn>3</mn></mtd><mtd><mn>4</mn></mtd></mtr></mtable></math>')
        matrix = table["children"][0]
        self.assertEqual(matrix["type"], "matrix")
        self.assertEqual(len(matrix["rows"]), 2)
        self.assertEqual(len(matrix["rows"][0]["cells"]), 2)

    def test_menclose_box_and_longdiv(self):
        boxed = M.parse_mathml('<math xmlns="http://www.w3.org/1998/Math/MathML">'
                               '<menclose notation="box"><mi>x</mi></menclose></math>')
        self.assertEqual(boxed["children"][0]["type"], "box")
        longdiv = M.parse_mathml(
            '<math xmlns="http://www.w3.org/1998/Math/MathML">'
            '<menclose notation="longdiv"><mn>12</mn><mspace width="0.3em"/><mn>3</mn></menclose></math>')
        node = longdiv["children"][0]
        self.assertEqual(node["template"], "longdiv")
        self.assertEqual(len(node["slots"]), 2)

    def test_mmultiscripts(self):
        doc = M.parse_mathml(
            '<math xmlns="http://www.w3.org/1998/Math/MathML"><mmultiscripts>'
            '<mi>T</mi><mi>k</mi><mi>l</mi><mprescripts/><mi>i</mi><mi>j</mi>'
            '</mmultiscripts></math>')
        node = doc["children"][0]
        self.assertEqual(node["template"], "scripts")
        self.assertTrue(node["props"]["tensor"])
        self.assertEqual([A.to_plain_text(s) for s in node["slots"]], ["T", "i", "j", "k", "l"])

    def test_munderover_big_operator(self):
        doc = M.parse_mathml(
            '<math xmlns="http://www.w3.org/1998/Math/MathML"><mrow>'
            '<munderover><mo>∑</mo><mrow><mi>k</mi><mo>=</mo><mn>1</mn></mrow><mi>n</mi></munderover>'
            '<msup><mi>k</mi><mn>2</mn></msup></mrow></math>')
        node = doc["children"][0]
        self.assertEqual(node["template"], "nary")
        self.assertEqual(node["props"]["op"], "∑")
        self.assertEqual(A.to_plain_text(node["slots"][0]), "k^2")

    def test_mathvariant_and_mathcolor(self):
        doc = M.parse_mathml(
            '<math xmlns="http://www.w3.org/1998/Math/MathML"><mstyle mathcolor="red">'
            '<mi mathvariant="bold">x</mi><mi mathvariant="double-struck">R</mi></mstyle></math>')
        x, r = doc["children"]
        self.assertEqual(x["role"], "vector")
        self.assertEqual(x["color"], "red")
        self.assertEqual(r["role"], "blackboard")

    def test_doctype_and_invalid_xml_are_rejected(self):
        with self.assertRaises(ValueError):
            M.parse_mathml('<!DOCTYPE math [<!ENTITY x "y">]><math xmlns="http://www.w3.org/1998/Math/MathML"><mi>x</mi></math>')
        with self.assertRaises(ValueError):
            M.parse_mathml("<math><mfrac></math>")

    def test_style_override(self):
        doc = M.parse_mathml((FIXTURES / "plain.mathml").read_text(encoding="utf-8"), style="display")
        self.assertEqual(doc["style"], "display")


if __name__ == "__main__":
    unittest.main()
