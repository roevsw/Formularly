"""Open generated packages with independent OOXML readers when installed."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import _support
from equation_editor.formularly_ole import embed
from equation_editor.formularly_ole import oleobject as oo

try:
    from equation_editor.eqbridge.opc import Package
except Exception:  # pragma: no cover
    Package = None


def _build_docx() -> bytes:
    from lxml import etree
    package = Package()
    package.load_bytes(_support.make_minimal_docx())
    obj = oo.build_equation_object(
        _support.sample_record(), preview=_support.tiny_png(),
        render={"width_pt": 96.3, "height_pt": 34.6, "baseline_pt": 12.0})
    ref = embed.add_embedded_equation(package, "docx", obj)
    anchor = embed.word_inline_run_xml(ref, 96.3, 34.6, 12.0)
    root = package.root("word/document.xml")
    paragraph = root.find(".//{http://schemas.openxmlformats.org/wordprocessingml/2006/main}p")
    paragraph.insert(len(paragraph) - 1, etree.fromstring(anchor))
    package.set_root("word/document.xml", root)
    return package.save()


def _build_pptx() -> bytes:
    from lxml import etree
    package = Package()
    package.load_bytes(_support.make_minimal_pptx())
    obj = oo.build_equation_object(
        _support.sample_record(kind="display"), preview=_support.tiny_png(),
        render={"width_pt": 96.3, "height_pt": 34.6, "baseline_pt": 12.0})
    ref = embed.add_embedded_equation(package, "pptx", obj,
                                      source_part="ppt/slides/slide1.xml")
    frame = embed.pptx_graphic_frame_xml(ref, x_emu=2387600, y_emu=1782763,
                                         cx_emu=1223010, cy_emu=439420)
    slide = package.root("ppt/slides/slide1.xml")
    tree = slide.find(".//{http://schemas.openxmlformats.org/presentationml/2006/main}spTree")
    tree.append(etree.fromstring(frame))
    package.set_root("ppt/slides/slide1.xml", slide)
    return package.save()


@unittest.skipIf(Package is None, "equation_editor.eqbridge is not importable")
class IndependentReaderTests(unittest.TestCase):
    def test_python_docx_opens_generated_docx(self):
        try:
            import docx
        except ImportError:
            self.skipTest("python-docx is not installed")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "equation.docx"
            path.write_bytes(_build_docx())
            document = docx.Document(str(path))
            self.assertEqual(len(document.paragraphs), 1)
            xml = document.paragraphs[0]._p.xml
            self.assertIn("Formularly.Equation", xml)
            self.assertIn("OLEObject", xml)
            self.assertIn("w:position", xml)

    def test_python_pptx_opens_generated_pptx(self):
        try:
            import pptx
            from pptx.enum.shapes import MSO_SHAPE_TYPE
        except ImportError:
            self.skipTest("python-pptx is not installed")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "equation.pptx"
            path.write_bytes(_build_pptx())
            presentation = pptx.Presentation(str(path))
            self.assertEqual(len(presentation.slides), 1)
            shapes = list(presentation.slides[0].shapes)
            self.assertEqual(len(shapes), 1)
            shape = shapes[0]
            self.assertEqual(shape.shape_type, MSO_SHAPE_TYPE.EMBEDDED_OLE_OBJECT)
            self.assertEqual(shape.name, "Formularly Equation")
            self.assertEqual((shape.left, shape.top, shape.width, shape.height),
                             (2387600, 1782763, 1223010, 439420))

    def test_package_roundtrip_through_zip(self):
        import zipfile
        import io
        data = _build_docx()
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            names = set(archive.namelist())
            self.assertIn("word/embeddings/formularlyObject1.bin", names)
            self.assertIn("word/media/formularlyEq1.png", names)
            self.assertEqual(archive.testzip(), None)


if __name__ == "__main__":
    unittest.main()
