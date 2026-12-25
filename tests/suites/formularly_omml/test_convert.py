"""Document conversion tests for legacy OMML to Formularly own objects."""
from __future__ import annotations

import io
import json
import re
import tempfile
import unittest
import zipfile
from pathlib import Path

from support import (
    M_NS, OMML_SIMPLE_DISPLAY, OMML_SIMPLE_INLINE, W_NS, legacy_pptx_shape,
    make_docx, make_pptx, mtef_sample, mq, legacy_example, template_path,
)

from equation_editor.formularly_omml.astmodel import (
    OwnEquationObject, ast_equivalent, canonical_json, char_node, create_math,
    normalize_math, template_node, validate_ast,
)
from equation_editor.formularly_omml.convert import (
    ConversionOptions, auto_convert_on_open, convert_document,
    convert_document_to_report, omml_semantic_hash, omml_to_own_object,
    own_object_to_omml,
)
from equation_editor.formularly_omml.omml_parse import omml_to_ast
from equation_editor.formularly_omml.opc import Package
from equation_editor.formularly_omml.png_meta import extract_png_payload, extract_svg_payload
from equation_editor.formularly_omml.picture import render_equation_picture
from equation_editor.formularly_omml.store import collect_own_objects, parse_store, write_store


def media_payloads(data: bytes):
    out = {}
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        for name in z.namelist():
            if name.endswith(".png"):
                p = extract_png_payload(z.read(name))
            elif name.endswith(".svg"):
                p = extract_svg_payload(z.read(name))
            else:
                continue
            if p:
                out.setdefault(name, p)
    return out


class TestEquationLevelConversion(unittest.TestCase):
    def test_omml_to_object_without_record(self):
        obj, rep = omml_to_own_object(OMML_SIMPLE_DISPLAY, eq_id="eq_TESTTESTTEST")
        self.assertEqual(obj.id, "eq_TESTTESTTEST")
        self.assertEqual(obj.kind, "display")
        self.assertEqual(obj.revision, 1)
        self.assertEqual(obj.source, "omml-import")
        self.assertEqual(obj.origin.get("converted_from"), "omml")
        self.assertIsNone(rep["matches_omml"])
        self.assertEqual(rep["ast_source"], "omml")
        self.assertEqual(len(obj.hashes["omml"]), 64)
        self.assertTrue(obj.validate()["ok"])
        self.assertIn("\\frac", obj.latex)

    def test_omml_to_object_uses_record_metadata(self):
        record = {
            "id": "eq_OLDMETADATA1", "kind": "display", "rev": 7, "source": "editor",
            "ast": {}, "latex": r"\\frac{a}{b}", "numbering": {"value": 3},
            "style": {"size": 12}, "anchor": {"type": "sdt"},
            "extra": {"title": "Title", "description": "Desc"},
        }
        obj, rep = omml_to_own_object(OMML_SIMPLE_DISPLAY, record=record)
        self.assertEqual(obj.id, "eq_OLDMETADATA1")
        self.assertEqual(obj.revision, 7)
        self.assertEqual(obj.kind, "display")
        self.assertEqual(obj.latex, r"\\frac{a}{b}")
        self.assertEqual(obj.metadata["title"], "Title")
        self.assertEqual(obj.metadata["description"], "Desc")
        self.assertEqual(obj.metadata["numbering"], {"value": 3})
        self.assertEqual(obj.metadata["style"], {"size": 12})
        self.assertEqual(rep["ast_source"], "omml")
        self.assertIsNone(rep["matches_omml"])
        self.assertTrue(obj.ast["children"])

    def test_stored_ast_selection_and_mismatch(self):
        omml_ast = omml_to_ast(OMML_SIMPLE_DISPLAY)
        record = OwnEquationObject.from_ast(omml_ast, eq_id="eq_STOREDAST123").to_record_dict()
        obj, rep = omml_to_own_object(OMML_SIMPLE_DISPLAY, record=record, prefer_stored_ast=True)
        self.assertTrue(rep["matches_omml"])
        self.assertEqual(rep["ast_source"], "stored")
        other = create_math([char_node("x"), char_node("+"), char_node("1")])
        record["ast"] = other
        obj2, rep2 = omml_to_own_object(OMML_SIMPLE_DISPLAY, record=record, prefer_stored_ast=True)
        self.assertFalse(rep2["matches_omml"])
        self.assertEqual(rep2["ast_source"], "stored")
        self.assertTrue(ast_equivalent(obj2.ast, other)[0])
        obj3, rep3 = omml_to_own_object(OMML_SIMPLE_DISPLAY, record=record, prefer_stored_ast=False)
        self.assertFalse(rep3["matches_omml"])
        self.assertEqual(rep3["ast_source"], "omml")
        self.assertTrue(ast_equivalent(obj3.ast, omml_ast)[0])

    def test_omml_semantic_hash_ignores_format_noise(self):
        a = OMML_SIMPLE_INLINE
        b = OMML_SIMPLE_INLINE.replace("<m:t>x</m:t>", "<m:t>x</m:t>")
        # Split the run, add an rsid and an empty ctrlPr: same meaning.
        c = (f'<m:oMath xmlns:m="{M_NS}" xmlns:w="{W_NS}">'
             '<m:r><m:t>x</m:t></m:r>'
             '<m:r><m:rPr><m:sty m:val="p"/></m:rPr><m:t>=</m:t></m:r>'
             '<m:sSup><m:e><m:r><m:t>y</m:t></m:r></m:e><m:sup>'
             '<m:r><m:rPr><m:sty m:val="p"/></m:rPr><m:t>2</m:t></m:r>'
             '</m:sup></m:sSup></m:oMath>')
        self.assertEqual(omml_semantic_hash(a), omml_semantic_hash(b))
        self.assertEqual(omml_semantic_hash(a), omml_semantic_hash(c))
        d = a.replace("2</m:t>", "3</m:t>")
        self.assertNotEqual(omml_semantic_hash(a), omml_semantic_hash(d))

    def test_own_object_to_omml(self):
        ast = create_math([
            char_node("E"), char_node("="), char_node("m"),
            template_node("scripts", [[char_node("c")], [], [char_node("2")]],
                          {"hasSub": False, "hasSup": True}),
        ], style="inline")
        obj = OwnEquationObject.from_ast(ast, kind="inline", eq_id="eq_EMC2EMC2EMC2")
        rep = own_object_to_omml(obj)
        self.assertTrue(rep["ok"], rep["validation"]["errors"])
        self.assertFalse(rep["display"])
        self.assertNotIn("oMathPara", rep["omml"])
        self.assertIn("xmlns:m=", rep["omml"])
        self.assertIn("xmlns:w=", rep["omml"])
        self.assertEqual(rep["lossy"], [])
        self.assertTrue(rep["round_trip_equivalent"])
        disp = own_object_to_omml(obj, display=True)
        self.assertTrue(disp["display"])
        self.assertIn("oMathPara", disp["omml"])
        self.assertTrue(disp["validation"]["ok"])

    def test_own_object_to_omml_reports_losses(self):
        ast = create_math([
            {"type": "chem-structure", "props": {"smiles": "CCO"}},
            template_node("longdiv", [[char_node("x")], [char_node("2")]], {}),
        ])
        obj = OwnEquationObject.from_ast(ast, kind="display", eq_id="eq_LOSSYLOSSLO")
        rep = own_object_to_omml(obj)
        self.assertTrue(rep["ok"])
        self.assertIn("chem-structure", rep["lossy"])
        self.assertIn("longdiv", rep["lossy"])


class TestExampleConversion(unittest.TestCase):
    def test_quadratic_docx_conversion(self):
        p = legacy_example("quadratic-formula.docx")
        if p is None:
            self.skipTest("example unavailable")
        res = convert_document(str(p))
        self.assertTrue(res["ok"], res["warnings"])
        self.assertEqual(res["converted"], 1)
        self.assertEqual(res["remaining_omml"], [])
        self.assertEqual(res["unwrapped_sdt"], 1)
        data = res["data"]
        pkg = Package(data)
        doc = pkg.read("word/document.xml").decode("utf-8")
        self.assertNotIn("sdtLocked", doc)
        self.assertNotIn("m:oMath", doc)
        self.assertIn("SEQ Equation", doc)
        self.assertIn("meqnum_58TZT64EJSJ5", doc)
        positions = re.findall(r'<w:position w:val="(-?\d+)"\s*/>', doc)
        self.assertEqual(len(positions), 1)
        self.assertLess(int(positions[0]), 0)
        self.assertIn("Formularly Equation eq_58TZT64EJSJ5", doc)
        rec = parse_store(pkg)["records"]["eq_58TZT64EJSJ5"]
        self.assertEqual(rec["rev"], 3)
        self.assertTrue(rec["ast"].get("children"))
        self.assertEqual(rec["extra"].get("title"), "Quadratic formula")
        self.assertEqual(rec["numbering"]["value"], 1)
        self.assertEqual(rec["anchor"]["type"], "picture")
        payloads = media_payloads(data)
        self.assertTrue(payloads)
        for name, payload in payloads.items():
            self.assertEqual(payload["id"], "eq_58TZT64EJSJ5")
            self.assertEqual(payload.get("revision", payload.get("rev")), 3)
            self.assertEqual(canonical_json(normalize_math(payload["ast"])),
                             canonical_json(normalize_math(rec["ast"])))
        # Every relationship target in the package exists.
        for name in pkg.names():
            if name.endswith(".rels"):
                src = ("" if name == "_rels/.rels" else
                       name.replace("/_rels/", "/")[:-5] if "/_rels/" in name else "")
                for el in pkg.xml(name):
                    if el.get("TargetMode") == "External":
                        continue
                    from equation_editor.formularly_omml.opc import resolve_target
                    target = resolve_target(src, el.get("Target") or "")
                    self.assertTrue(pkg.has(target), f"{name}: missing {target}")
        if template_path("docx") is not None:
            try:
                import docx  # type: ignore
                with tempfile.TemporaryDirectory() as td:
                    out = Path(td) / "out.docx"
                    out.write_bytes(data)
                    d = docx.Document(str(out))
                    self.assertEqual(len(d.inline_shapes), 1)
            except ImportError:
                pass

    def test_equation_samples_docx_conversion(self):
        p = legacy_example("equation-samples.docx")
        if p is None:
            self.skipTest("example unavailable")
        res = convert_document(str(p))
        self.assertTrue(res["ok"])
        self.assertEqual(res["converted"], 5)
        self.assertEqual(res["remaining_omml"], [])
        self.assertEqual(res["unwrapped_sdt"], 5)
        pkg = Package(res["data"])
        own = collect_own_objects(pkg)
        self.assertEqual(len(own), 5)
        ids = {o.id for o in own}
        self.assertEqual(ids, {"eq_S9YAXP4K3B23", "eq_NFVEZ9KG1D22", "eq_REJY7PG2YEYB",
                               "eq_MPAVWF2SZ3CW", "eq_231E2P3MQE12"})
        records = parse_store(pkg)["records"]
        for obj in own:
            self.assertTrue(obj.validate()["ok"])
            self.assertTrue(obj.ast["children"])
            rec = records[obj.id]
            self.assertEqual(canonical_json(normalize_math(rec["ast"])),
                             canonical_json(normalize_math(obj.ast)))
            rev_expected = 3 if obj.id == "eq_S9YAXP4K3B23" else 1
            self.assertEqual(obj.revision, rev_expected)
        doc = pkg.read("word/document.xml").decode("utf-8")
        self.assertNotIn("m:oMath", doc)
        self.assertNotIn("sdtLocked", doc)
        self.assertEqual(doc.count("<w:drawing>"), 5)
        ct = pkg.read("[Content_Types].xml").decode("utf-8")
        self.assertIn('Extension="png"', ct)
        self.assertIn('Extension="svg"', ct)

    def test_equation_samples_pptx_conversion(self):
        p = legacy_example("equation-samples.pptx")
        if p is None:
            self.skipTest("example unavailable")
        res = convert_document(str(p))
        self.assertTrue(res["ok"], res["warnings"])
        self.assertEqual(res["converted"], 3)
        self.assertEqual(res["remaining_omml"], [])
        cleanup = res["cleanup"]["ppt/slides/slide1.xml"]
        self.assertGreaterEqual(cleanup["removed_rels"], 6)
        self.assertTrue(any("myeq_" in part for part in cleanup["removed_parts"]))
        self.assertTrue(any("ppt/tags/" in part for part in cleanup["removed_parts"]))
        data = res["data"]
        pkg = Package(data)
        slide = pkg.read("ppt/slides/slide1.xml").decode("utf-8")
        self.assertNotIn("oMath", slide)
        self.assertIn("Formularly Equation eq_5Q207Y2DRGHS", slide)
        self.assertIn("(1)", slide)  # number kept in the group beside the picture
        self.assertGreaterEqual(slide.count("<p:pic>"), 3)
        names = pkg.names()
        self.assertFalse(any("myeq_" in n for n in names))
        self.assertFalse(any(n.startswith("ppt/tags/") for n in names))
        self.assertEqual(len([n for n in names if "formularly_eq_" in n and n.endswith(".png")]), 3)
        pres = pkg.read("ppt/presentation.xml").decode("utf-8")
        self.assertIn("<p:custDataLst>", pres)
        payloads = media_payloads(data)
        self.assertEqual({p["id"] for p in payloads.values()},
                         {"eq_5Q207Y2DRGHS", "eq_038ZCY3HQCCV", "eq_CNC1BG9255WW"})
        own = collect_own_objects(pkg)
        self.assertEqual(len(own), 3)
        try:
            import pptx  # type: ignore
            with tempfile.TemporaryDirectory() as td:
                out = Path(td) / "out.pptx"
                out.write_bytes(data)
                prs = pptx.Presentation(str(out))
                self.assertEqual(len(prs.slides), 1)
                self.assertEqual(len(prs.slides[0].shapes), 3)
                self.assertEqual(type(prs.slides[0].shapes[0]).__name__, "GroupShape")
        except ImportError:
            pass

    def test_conversion_is_idempotent(self):
        p = legacy_example("equation-samples.docx")
        if p is None:
            self.skipTest("example unavailable")
        first = convert_document(str(p))
        second = convert_document(first["data"])
        self.assertTrue(second["ok"])
        self.assertEqual(second["converted"], 0)
        self.assertEqual(second["remaining_omml"], [])
        self.assertEqual(len(collect_own_objects(Package(second["data"]))), 5)

    def test_mtef_samples_untouched(self):
        for name in ("blank-equation.docx", "quadratic-inline.docx", "quadratic-slide.pptx"):
            p = mtef_sample(name)
            if p is None:
                self.skipTest("sample unavailable")
            res = convert_document(str(p))
            self.assertTrue(res["ok"], name)
            self.assertEqual(res["converted"], 0, name)
            with zipfile.ZipFile(p) as z0, zipfile.ZipFile(io.BytesIO(res["data"])) as z1:
                self.assertEqual(z0.namelist(), z1.namelist(), name)
                for n in z0.namelist():
                    self.assertEqual(z0.read(n), z1.read(n), f"{name}:{n}")


def convert_own_document_to_omml_for_test(data):
    from equation_editor.formularly_omml.to_word import convert_own_document_to_omml
    return convert_own_document_to_omml(data)["data"]


class TestSyntheticConversions(unittest.TestCase):
    def test_native_docx_creates_store_and_centres_display(self):
        if template_path("docx") is None:
            self.skipTest("template unavailable")
        para_inline = (
            f'<w:p xmlns:w="{W_NS}" xmlns:m="{M_NS}">'
            f'<w:r><w:t xml:space="preserve">Let </w:t></w:r>{OMML_SIMPLE_INLINE}'
            '<w:r><w:t xml:space="preserve"> hold.</w:t></w:r></w:p>'
        )
        para_display = (
            f'<w:p xmlns:w="{W_NS}" xmlns:m="{M_NS}">{OMML_SIMPLE_DISPLAY}</w:p>'
        )
        data = make_docx([("raw", para_inline), ("raw", para_display)])
        res = convert_document(data)
        self.assertTrue(res["ok"])
        self.assertEqual(res["converted"], 2)
        self.assertTrue(res["store_created"])
        pkg = Package(res["data"])
        records = parse_store(pkg)["records"]
        self.assertEqual(len(records), 2)
        kinds = sorted(r["kind"] for r in records.values())
        self.assertEqual(kinds, ["display", "inline"])
        for rec in records.values():
            self.assertEqual(rec["source"], "omml-import")
            self.assertEqual(rec["rev"], 1)
            self.assertTrue(rec["ast"]["children"])
        doc = pkg.read("word/document.xml").decode("utf-8")
        self.assertIn('<w:jc w:val="center"', doc)
        self.assertNotIn("oMath", doc)
        ct = pkg.read("[Content_Types].xml").decode("utf-8")
        self.assertIn("/customXml/item", ct)
        self.assertIn("customXmlProperties+xml", ct)
        self.assertIn("customXml/item", pkg.read("word/_rels/document.xml.rels").decode("utf-8"))
        if template_path("docx") is not None:
            try:
                import docx  # type: ignore
                with tempfile.TemporaryDirectory() as td:
                    out = Path(td) / "native.docx"
                    out.write_bytes(res["data"])
                    d = docx.Document(str(out))
                    self.assertEqual(len(d.inline_shapes), 2)
            except ImportError:
                pass

    def test_headers_footnotes_and_textboxes_convert(self):
        if template_path("docx") is None:
            self.skipTest("template unavailable")
        header = f'<w:hdr xmlns:w="{W_NS}" xmlns:m="{M_NS}"><w:p>{OMML_SIMPLE_INLINE}</w:p></w:hdr>'
        footnotes = (f'<w:footnotes xmlns:w="{W_NS}" xmlns:m="{M_NS}"><w:footnote w:id="1">'
                     f'<w:p>{OMML_SIMPLE_DISPLAY}</w:p></w:footnote></w:footnotes>')
        textbox = (
            f'<w:p xmlns:w="{W_NS}" xmlns:m="{M_NS}" xmlns:v="urn:schemas-microsoft-com:vml">'
            '<w:r><w:pict><v:shape style="width:100pt;height:20pt"><v:textbox><w:txbxContent>'
            f'<w:p>{OMML_SIMPLE_INLINE}</w:p>'
            '</w:txbxContent></v:textbox></v:shape></w:pict></w:r></w:p>'
        )
        data = make_docx([("text", "Body"), ("raw", textbox)], header_xml=header,
                         footnotes_xml=footnotes)
        res = convert_document(data)
        self.assertTrue(res["ok"], res["warnings"])
        self.assertEqual(res["converted"], 3)
        self.assertEqual(set(res["parts"]), {"word/document.xml", "word/header1.xml",
                                             "word/footnotes.xml"})
        pkg = Package(res["data"])
        for part in res["parts"]:
            self.assertNotIn("oMath", pkg.read(part).decode("utf-8"), part)
        self.assertIn("media/formularly_", pkg.read("word/_rels/header1.xml.rels").decode("utf-8"))
        self.assertTrue(any(n.startswith("word/media/formularly_") for n in pkg.names()))
        self.assertEqual(len(parse_store(pkg)["records"]), 3)

    def test_tracked_insertions_convert_and_deletions_stay_hidden(self):
        if template_path("docx") is None:
            self.skipTest("template unavailable")
        para = (
            f'<w:p xmlns:w="{W_NS}" xmlns:m="{M_NS}">'
            '<w:ins w:id="1" w:author="A"><w:r><w:t>new </w:t></w:r>'
            f'{OMML_SIMPLE_INLINE}</w:ins>'
            '<w:del w:id="2" w:author="A"><w:r><w:delText>old</w:delText></w:r>'
            f'{OMML_SIMPLE_INLINE}</w:del></w:p>'
        )
        res = convert_document(make_docx([("raw", para)]))
        self.assertTrue(res["ok"], res["warnings"])
        self.assertEqual(res["converted"], 1)
        self.assertEqual(res["remaining_omml"], [])
        doc = Package(res["data"]).read("word/document.xml").decode("utf-8")
        self.assertIn("<w:del ", doc)
        # The deleted OMML is still there (hidden by Word), outside the live count.
        self.assertEqual(doc.count("<m:oMath>"), 1)

    def test_pptx_native_shape_and_trailing_number(self):
        if template_path("pptx") is None:
            self.skipTest("template unavailable")
        shape = legacy_pptx_shape(OMML_SIMPLE_DISPLAY, name="Equation", trailing_text="  (7)")
        data = make_pptx([shape])
        res = convert_document(data)
        self.assertTrue(res["ok"], res["warnings"])
        self.assertEqual(res["converted"], 1)
        self.assertTrue(res["store_created"])
        pkg = Package(res["data"])
        slide = pkg.read("ppt/slides/slide1.xml").decode("utf-8")
        self.assertNotIn("oMath", slide)
        self.assertIn("<p:grpSp>", slide)
        self.assertIn("(7)", slide)
        self.assertIn("<p:custDataLst>", pkg.read("ppt/presentation.xml").decode("utf-8"))
        self.assertIn("customXml/item1.xml",
                      pkg.read("ppt/_rels/presentation.xml.rels").decode("utf-8"))
        try:
            import pptx  # type: ignore
            with tempfile.TemporaryDirectory() as td:
                out = Path(td) / "native.pptx"
                out.write_bytes(res["data"])
                prs = pptx.Presentation(str(out))
                self.assertEqual(len(prs.slides[0].shapes), 1)
        except ImportError:
            pass

    def test_pptx_multiple_equations_in_one_shape_skipped(self):
        if template_path("pptx") is None:
            self.skipTest("template unavailable")
        shape = legacy_pptx_shape(OMML_SIMPLE_DISPLAY + OMML_SIMPLE_DISPLAY, name="Many")
        data = make_pptx([shape])
        res = convert_document(data)
        self.assertEqual(res["converted"], 0)
        self.assertFalse(res["ok"])
        self.assertEqual(len(res["remaining_omml"]), 2)
        self.assertTrue(any("skipped shape" in w for w in res["warnings"]))

    def test_custom_renderer_and_options(self):
        if template_path("docx") is None:
            self.skipTest("template unavailable")
        data = make_docx([("inline", OMML_SIMPLE_INLINE)])
        calls = []

        def renderer(obj, opts):
            calls.append((obj.id, opts["font_size_pt"]))
            asset = render_equation_picture(obj, font_size_pt=opts["font_size_pt"])
            return {"svg": asset.svg, "png": asset.png, "width_pt": 100.0,
                    "height_pt": 40.0, "baseline_pt": 10.0, "renderer": "fixed-test"}

        res = convert_document(data, options=ConversionOptions(font_size_pt=15.0), renderer=renderer)
        self.assertTrue(res["ok"])
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][1], 15.0)
        pkg = Package(res["data"])
        doc = pkg.read("word/document.xml").decode("utf-8")
        self.assertIn('cx="1270000"', doc)  # 100 pt in EMU
        self.assertIn('cy="508000"', doc)
        self.assertIn('<w:position w:val="-20"', doc)
        obj = collect_own_objects(pkg)[0]
        self.assertEqual(obj.rendered["renderer"], "fixed-test")
        self.assertEqual(obj.rendered["width_pt"], 100.0)

        def one_arg(obj):
            asset = render_equation_picture(obj)
            return asset

        res2 = convert_document(data, renderer=one_arg)
        self.assertTrue(res2["ok"])

    def test_options_keep_sdt_and_prefer_omml(self):
        p = legacy_example("quadratic-formula.docx")
        if p is None:
            self.skipTest("example unavailable")
        res = convert_document(str(p), options={"unwrap_sdt": False})
        doc = Package(res["data"]).read("word/document.xml").decode("utf-8")
        self.assertIn("<w:sdt>", doc)
        self.assertEqual(res["unwrapped_sdt"], 0)
        # Stored empty AST falls back to OMML; force OMML preference as well.
        res2 = convert_document(str(p), options={"prefer_stored_ast": False})
        self.assertTrue(res2["ok"])
        self.assertEqual(res2["equations"][0]["ast_source"], "omml")

    def test_existing_store_record_preserved(self):
        p = legacy_example("quadratic-formula.docx")
        if p is None:
            self.skipTest("example unavailable")
        pkg = Package(str(p))
        extra = OwnEquationObject.from_ast(
            create_math([char_node("y")]), eq_id="eq_UNRELATED123", revision=9)
        write_store(pkg, "docx", [extra])
        data = pkg.save()
        res = convert_document(data)
        self.assertTrue(res["ok"])
        records = parse_store(Package(res["data"]))["records"]
        self.assertIn("eq_UNRELATED123", records)
        self.assertEqual(records["eq_UNRELATED123"]["rev"], 9)
        self.assertIn("eq_58TZT64EJSJ5", records)

    def test_legacy_eqe_store_record_is_carried_over(self):
        if template_path("docx") is None:
            self.skipTest("template unavailable")
        import xml.etree.ElementTree as ET
        from equation_editor.formularly_omml.astmodel import create_math as cm, char_node as cn
        ast = cm([cn("z")], style="inline")
        data = make_docx([("inline", OMML_SIMPLE_INLINE)])
        pkg = Package(data)
        root = ET.Element("{urn:eqe:equation:v1:eq_ORPHANORPHAN}equation")
        root.set("id", "eq_ORPHANORPHAN")
        root.set("rev", "4")
        ast_el = ET.SubElement(root, "{urn:eqe:equation:v1:eq_ORPHANORPHAN}ast")
        ast_el.text = json.dumps(ast)
        pkg.create_xml("customXml/item9.xml", root)
        ct = pkg.content_types()
        ct.ensure_override("customXml/item9.xml", "application/xml")
        ct.flush()
        res = convert_document(pkg.save())
        self.assertTrue(res["ok"], res["warnings"])
        records = parse_store(Package(res["data"]))["records"]
        self.assertIn("eq_ORPHANORPHAN", records)
        self.assertEqual(records["eq_ORPHANORPHAN"]["rev"], 4)
        self.assertEqual(records["eq_ORPHANORPHAN"]["ast"]["children"][0]["value"], "z")

    def test_rejects_non_package(self):
        with self.assertRaises(ValueError):
            convert_document(b"not a zip")
        with self.assertRaises(Exception):
            convert_document(io.BytesIO(b"plain"))

    def test_auto_convert_on_open_hook(self):
        p = legacy_example("quadratic-formula.docx")
        if p is None:
            self.skipTest("example unavailable")
        raw = Path(p).read_bytes()
        res = auto_convert_on_open(raw)
        self.assertTrue(res["changed"])
        self.assertEqual(res["converted"], 1)
        self.assertTrue(res["ok"])
        # Already converted documents are returned untouched.
        res2 = auto_convert_on_open(res["data"])
        self.assertFalse(res2["changed"])
        self.assertEqual(res2["data"], res["data"])
        # Plain Word equations (converted on request) are left alone.
        back = convert_own_document_to_omml_for_test(res["data"])
        res3 = auto_convert_on_open(back)
        self.assertFalse(res3["changed"])
        self.assertEqual(res3["preserved_word_equations"], 1)
        self.assertEqual(res3["data"], back)
        # Documents with no maths at all are returned byte-identical.
        mt = mtef_sample("blank-equation.docx")
        if mt is not None:
            mt_bytes = mt.read_bytes()
            res4 = auto_convert_on_open(mt_bytes)
            self.assertFalse(res4["changed"])
            self.assertEqual(res4["data"], mt_bytes)

    def test_report_without_bytes(self):
        p = legacy_example("quadratic-formula.docx")
        if p is None:
            self.skipTest("example unavailable")
        rep = convert_document_to_report(str(p))
        self.assertNotIn("data", rep)
        self.assertTrue(rep["ok"])
        self.assertEqual(rep["equations"][0]["id"], "eq_58TZT64EJSJ5")


if __name__ == "__main__":
    unittest.main()
