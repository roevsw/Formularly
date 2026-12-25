import io
import tempfile
import unittest
import zipfile
from pathlib import Path

from equation_editor.eqaccess import a11y, ast as A, audit, mathml as M
from . import ooxml_fixtures as fx

ch, tx = A.char, A.text


def sample():
    return A.create_math([ch("x"), ch("="), A.frac([ch("1")], [ch("2")])])


class MathMLAuditTests(unittest.TestCase):
    def test_valid_mathml_passes(self):
        doc = sample()
        report = audit.audit_mathml(M.to_mathml(doc, alttext=a11y.accessible_name(doc)),
                                    require_semantics=True)
        self.assertTrue(report.ok, report.format_text())
        self.assertEqual(report.stats["annotations"], 1)

    def test_ast_input_serialises_accessible_mathml(self):
        report = audit.audit_mathml(sample())
        self.assertTrue(report.ok, report.format_text())
        self.assertGreater(report.stats["alttext_chars"], 0)

    def test_missing_alttext_and_display(self):
        report = audit.audit_mathml('<math xmlns="http://www.w3.org/1998/Math/MathML"><mi>x</mi></math>')
        codes = {f.code for f in report.findings}
        self.assertIn("mathml.missing-alttext", codes)
        self.assertIn("mathml.missing-display", codes)
        self.assertFalse(report.ok)

    def test_duplicate_ids_and_bad_annotation(self):
        bad = ('<math xmlns="http://www.w3.org/1998/Math/MathML" display="block" alttext="x">'
               '<semantics><mrow><mi id="a">x</mi><mi id="a">y</mi></mrow>'
               '<annotation encoding="application/x-equation-editor+json">{not json}</annotation>'
               '</semantics></math>')
        report = audit.audit_mathml(bad, require_semantics=True)
        codes = {f.code for f in report.findings}
        self.assertIn("mathml.duplicate-id", codes)
        self.assertIn("mathml.annotation-json", codes)

    def test_empty_semantics_is_flagged(self):
        bad = ('<math xmlns="http://www.w3.org/1998/Math/MathML" display="block" alttext="x">'
               '<semantics><annotation encoding="text/plain">x</annotation></semantics></math>')
        report = audit.audit_mathml(bad)
        self.assertIn("mathml.empty-semantics", {f.code for f in report.findings})

    def test_invalid_display_and_bad_xml(self):
        report = audit.audit_mathml(
            '<math xmlns="http://www.w3.org/1998/Math/MathML" display="sideways" alttext="x"><mi>x</mi></math>')
        self.assertIn("mathml.invalid-display", {f.code for f in report.findings})
        broken = audit.audit_mathml("<math><mi>x</mi>")
        self.assertFalse(broken.ok)
        self.assertIn("xml.parse", {f.code for f in broken.findings})

    def test_doctype_is_rejected(self):
        report = audit.audit_mathml(
            '<!DOCTYPE math [<!ENTITY x "y">]><math xmlns="http://www.w3.org/1998/Math/MathML"><mi>x</mi></math>')
        self.assertIn("xml.doctype", {f.code for f in report.findings})


class SvgAuditTests(unittest.TestCase):
    def good_svg(self):
        doc = sample()
        attrs = a11y.svg_a11y_attrs(doc)
        attr_text = " ".join(f'{k}="{v}"' for k, v in attrs.items())
        return (f'<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10" {attr_text}>'
                f'{a11y.svg_a11y_markup(doc)}<rect width="10" height="10"/></svg>')

    def test_good_svg_passes(self):
        report = audit.audit_svg(self.good_svg())
        self.assertTrue(report.ok, report.format_text())

    def test_missing_role_name_description(self):
        report = audit.audit_svg('<svg xmlns="http://www.w3.org/2000/svg"><rect width="1" height="1"/></svg>')
        codes = {f.code for f in report.findings}
        self.assertIn("svg.missing-role", codes)
        self.assertIn("svg.missing-name", codes)
        self.assertIn("svg.missing-description", codes)

    def test_dangling_aria_reference(self):
        svg = ('<svg xmlns="http://www.w3.org/2000/svg" role="img" aria-labelledby="nope" aria-describedby="missing">'
               '<desc>description</desc></svg>')
        report = audit.audit_svg(svg)
        self.assertIn("svg.aria-dangling", {f.code for f in report.findings})

    def test_aria_hidden_and_duplicate_ids(self):
        svg = ('<svg xmlns="http://www.w3.org/2000/svg" role="img" aria-hidden="true" aria-label="x">'
               '<title>x</title><desc>d</desc>'
               '<g id="a"/><g id="a"/></svg>')
        report = audit.audit_svg(svg)
        codes = {f.code for f in report.findings}
        self.assertIn("svg.aria-hidden", codes)
        self.assertIn("svg.duplicate-id", codes)

    def test_title_order_warning(self):
        svg = ('<svg xmlns="http://www.w3.org/2000/svg" role="img" aria-label="x">'
               '<rect width="1" height="1"/><rect width="1" height="1"/><title>x</title>'
               '<desc>description</desc></svg>')
        report = audit.audit_svg(svg)
        self.assertIn("svg.title-order", {f.code for f in report.findings})


class HtmlAuditTests(unittest.TestCase):
    def test_good_html_equation_passes(self):
        html = a11y.html_equation(sample())
        report = audit.audit_html(html)
        self.assertTrue(report.ok, report.format_text())

    def test_img_svg_and_controls(self):
        html = ('<div><img src="x.png"><svg><rect/></svg>'
                '<span role="math"></span><button></button></div>')
        report = audit.audit_html(html)
        codes = {f.code for f in report.findings}
        self.assertIn("html.img-missing-alt", codes)
        self.assertIn("html.svg-missing-name", codes)
        self.assertIn("html.svg-missing-description", codes)
        self.assertIn("html.math-missing-name", codes)
        self.assertIn("html.control-missing-name", codes)

    def test_decorative_image_is_allowed(self):
        report = audit.audit_html('<img src="dot.png" alt="" role="presentation">')
        self.assertTrue(report.ok, report.format_text())

    def test_img_attrs_helper_passes(self):
        attrs = a11y.html_img_attrs(sample(), src="data:image/png;base64,AAA")
        attr_text = " ".join(f'{k}="{v}"' for k, v in attrs.items())
        report = audit.audit_html(f"<img {attr_text}>")
        self.assertTrue(report.ok, report.format_text())


class DocxAuditTests(unittest.TestCase):
    def test_good_drawing_passes(self):
        body = fx.drawing_run()
        data = fx.make_docx(body, rels=fx.docx_rels())
        report = audit.audit_ooxml(data, name="good.docx")
        self.assertTrue(report.ok, report.format_text())
        self.assertEqual(report.stats["equations"], 1)

    def test_missing_descr_is_error(self):
        body = fx.drawing_run(descr="")
        data = fx.make_docx(body, rels=fx.docx_rels())
        report = audit.audit_ooxml(data)
        self.assertFalse(report.ok)
        self.assertIn("ooxml.missing-alt-text", {f.code for f in report.findings})

    def test_missing_name_is_error(self):
        body = fx.drawing_run(name="")
        data = fx.make_docx(body, rels=fx.docx_rels())
        report = audit.audit_ooxml(data)
        self.assertIn("ooxml.missing-name", {f.code for f in report.findings})

    def test_cnvpr_descr_fallback(self):
        body = fx.drawing_run(descr="", cnvpr_descr="x equals 1 over 2.")
        data = fx.make_docx(body, rels=fx.docx_rels())
        report = audit.audit_ooxml(data)
        self.assertTrue(report.ok, report.format_text())

    def test_vml_object(self):
        good = fx.make_docx(fx.vml_run(), rels=fx.docx_rels())
        report = audit.audit_ooxml(good)
        self.assertTrue(report.ok, report.format_text())
        self.assertEqual(report.stats["equations"], 1)
        bad = fx.make_docx(fx.vml_run(alt=""), rels=fx.docx_rels())
        report = audit.audit_ooxml(bad)
        self.assertIn("ooxml.missing-alt-text", {f.code for f in report.findings})

    def test_duplicate_docpr_ids(self):
        body = fx.drawing_run(docpr_id="1") + fx.drawing_run(docpr_id="1", name="Formularly Equation 2")
        data = fx.make_docx(body, rels=fx.docx_rels())
        report = audit.audit_ooxml(data)
        self.assertIn("ooxml.duplicate-docpr-id", {f.code for f in report.findings})

    def test_dangling_relationship(self):
        body = fx.drawing_run(rel_id="rId9")
        data = fx.make_docx(body, rels=fx.docx_rels())
        report = audit.audit_ooxml(data)
        self.assertIn("ooxml.missing-relationship", {f.code for f in report.findings})
        data = fx.make_docx(fx.drawing_run(), rels=fx.docx_rels(image="media/missing.png"))
        report = audit.audit_ooxml(data)
        self.assertIn("ooxml.dangling-relationship", {f.code for f in report.findings})

    def test_eqprefixed_media_is_recognised_as_equation(self):
        body = fx.drawing_run(name="Quadratic formula", descr="x equals 1 over 2.",
                              cnvpr_descr="x equals 1 over 2.")
        data = fx.make_docx(body, rels=fx.docx_rels(image="media/eq_abc123.png"),
                            media_names=("media/eq_abc123.png",))
        report = audit.audit_ooxml(data)
        self.assertEqual(report.stats["equations"], 1)
        self.assertTrue(report.ok, report.format_text())

    def test_plain_picture_ignored_unless_all_pictures(self):
        body = fx.drawing_run(name="Picture 1", descr="", cnvpr_descr="")
        data = fx.make_docx(body, rels=fx.docx_rels(image="media/image1.png"),
                            media_names=("media/image1.png",))
        report = audit.audit_ooxml(data)
        self.assertTrue(report.ok, report.format_text())
        self.assertEqual(report.stats.get("equations", 0), 0)
        report = audit.audit_ooxml(data, all_pictures=True)
        self.assertIn("ooxml.missing-alt-text", {f.code for f in report.findings})

    def test_long_alt_text_warns(self):
        body = fx.drawing_run(descr="x" * 300)
        data = fx.make_docx(body, rels=fx.docx_rels())
        report = audit.audit_ooxml(data)
        self.assertTrue(report.ok)
        self.assertIn("ooxml.alt-text-long", {f.code for f in report.findings})

    def test_header_part_is_scanned(self):
        parts = fx._docx_parts(fx.drawing_run(), rels=fx.docx_rels())
        parts["word/header1.xml"] = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<w:hdr xmlns:w="{fx.W_NS}" xmlns:wp="{fx.WP_NS}" xmlns:pic="{fx.PIC_NS}" '
            f'xmlns:a="{fx.A_NS}" xmlns:r="{fx.R_NS}">'
            + fx.drawing_run(descr="") + "</w:hdr>")
        parts["word/_rels/header1.xml.rels"] = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            f'<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="media/formularly-eq-1.png"/>'
            '</Relationships>')
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
            for name, data in parts.items():
                zf.writestr(name, data)
        report = audit.audit_ooxml(buf.getvalue())
        self.assertIn("ooxml.missing-alt-text", {f.code for f in report.findings})
        self.assertTrue(any(f.part == "word/header1.xml" for f in report.findings))

    def test_unsafe_zip_entry_and_bad_zip(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("../evil.xml", "<x/>")
            zf.writestr("word/document.xml", f'<w:document xmlns:w="{fx.W_NS}"><w:body/></w:document>')
        report = audit.audit_ooxml(buf.getvalue())
        self.assertIn("ooxml.unsafe-path", {f.code for f in report.findings})
        report = audit.audit_ooxml(b"not a zip")
        self.assertIn("ooxml.zip", {f.code for f in report.findings})


class PptxAuditTests(unittest.TestCase):
    def test_good_slide_picture_passes(self):
        data = fx.make_pptx(fx.slide_with_picture(), rels=fx.pptx_rels())
        report = audit.audit_ooxml(data, name="good.pptx")
        self.assertTrue(report.ok, report.format_text())
        self.assertEqual(report.stats["equations"], 1)

    def test_missing_alt_text_and_name(self):
        data = fx.make_pptx(fx.slide_with_picture(descr=""), rels=fx.pptx_rels())
        report = audit.audit_ooxml(data)
        self.assertIn("ooxml.missing-alt-text", {f.code for f in report.findings})
        data = fx.make_pptx(fx.slide_with_picture(name=""), rels=fx.pptx_rels())
        report = audit.audit_ooxml(data)
        self.assertIn("ooxml.missing-name", {f.code for f in report.findings})

    def test_duplicate_shape_ids_and_dangling_blip(self):
        slide = fx.slide_with_picture()
        slide = slide.replace("</p:spTree>", fx.slide_with_picture().split("<p:spTree>")[1].split("</p:spTree>")[0] + "</p:spTree>")
        data = fx.make_pptx(slide, rels=fx.pptx_rels())
        report = audit.audit_ooxml(data)
        self.assertIn("ooxml.duplicate-shape-id", {f.code for f in report.findings})
        data = fx.make_pptx(fx.slide_with_picture(rel_id="rId7"), rels=fx.pptx_rels())
        report = audit.audit_ooxml(data)
        self.assertIn("ooxml.missing-relationship", {f.code for f in report.findings})


class AuditFileTests(unittest.TestCase):
    def test_audit_file_by_extension(self):
        doc = sample()
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            svg = base / "eq.svg"
            svg.write_text(
                f'<svg xmlns="http://www.w3.org/2000/svg" role="img" aria-label="x">'
                f'<title>x = 1/2</title><desc>x equals 1 over 2.</desc></svg>', encoding="utf-8")
            self.assertTrue(audit.audit_file(svg).ok)
            html = base / "eq.html"
            html.write_text(a11y.html_equation(doc), encoding="utf-8")
            self.assertTrue(audit.audit_file(html).ok)
            eqe = base / "eq.eqe"
            eqe.write_text('{"ast": ' + A.canonical_json(doc) + '}', encoding="utf-8")
            self.assertTrue(audit.audit_file(eqe).ok)
            docx = base / "eq.docx"
            docx.write_bytes(fx.make_docx(fx.drawing_run(), rels=fx.docx_rels()))
            self.assertTrue(audit.audit_file(docx).ok)
            broken = base / "bad.svg"
            broken.write_text("<svg xmlns='http://www.w3.org/2000/svg'/>", encoding="utf-8")
            self.assertFalse(audit.audit_file(broken).ok)

    def test_report_dict_is_deterministic(self):
        report = audit.audit_mathml('<math xmlns="http://www.w3.org/1998/Math/MathML"><mi>x</mi></math>')
        first = report.to_dict()
        second = report.to_dict()
        self.assertEqual(first, second)
        self.assertIn("summary", first)
        self.assertFalse(first["ok"])
        self.assertGreaterEqual(first["summary"]["errors"], 1)


if __name__ == "__main__":
    unittest.main()
