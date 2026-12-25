"""WordprocessingML geometry reader tests (standard-library ElementTree)."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from equation_editor.eqmetrics import anchor_from_points, ooxml  # noqa: E402

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


def doc(body_xml: str) -> "ooxml.ET.Element":
    return ooxml.parse_xml(
        f'<w:document xmlns:w="{W}"><w:body>{body_xml}</w:body></w:document>'
    )


class SectionReaderTests(unittest.TestCase):
    def test_section_geometry_and_tabs(self):
        root = doc(
            '<w:p><w:pPr><w:ind w:left="360" w:right="180"/></w:pPr></w:p>'
            '<w:sectPr><w:pgSz w:w="12240" w:h="15840"/>'
            '<w:pgMar w:top="1440" w:right="1800" w:bottom="1440" w:left="1800" w:gutter="0"/>'
            '<w:cols w:num="1" w:space="720"/></w:sectPr>'
        )
        paragraph = next(ooxml.iter_local(root, "p"))
        geometry = ooxml.display_geometry_from_document(root, paragraph=paragraph)
        self.assertEqual(geometry.column_width_twips, 8640)
        self.assertEqual(geometry.content_width_twips, 8100)
        self.assertEqual(geometry.centre_twips, 360 + 4050)
        self.assertEqual(geometry.right_twips, 360 + 8100)

    def test_defaults_when_properties_missing(self):
        root = doc("<w:sectPr/>")
        section = ooxml.section_geometry_from_sectpr(next(ooxml.iter_local(root, "sectPr")))
        self.assertEqual(section.page_width_twips, 12240)
        self.assertEqual(section.margin_left_twips, 1440)
        self.assertEqual(section.columns, 1)

    def test_columns_and_gutter(self):
        root = doc(
            '<w:sectPr><w:pgSz w:w="12240" w:h="15840"/>'
            '<w:pgMar w:left="1440" w:right="1440" w:gutter="720"/>'
            '<w:cols w:num="2" w:space="720"/></w:sectPr>'
        )
        section = ooxml.section_geometry_from_sectpr(next(ooxml.iter_local(root, "sectPr")))
        self.assertEqual(section.usable_width_twips, 8640)
        self.assertEqual(section.column_width_twips, 3960)
        geometry = ooxml.display_geometry_from_document(root)
        self.assertEqual(geometry.centre_twips, 1980)
        self.assertEqual(geometry.right_twips, 3960)

    def test_start_end_indent_aliases(self):
        root = doc('<w:p><w:pPr><w:ind w:start="240" w:end="120"/></w:pPr></w:p>')
        paragraph = next(ooxml.iter_local(root, "p"))
        self.assertEqual(ooxml.paragraph_indents_twips(paragraph), (240, 120))

    def test_section_break_on_paragraph(self):
        root = doc(
            '<w:p><w:pPr><w:sectPr><w:pgSz w:w="15840" w:h="12240"/>'
            '<w:pgMar w:left="1000" w:right="1000"/></w:sectPr></w:pPr></w:p>'
            '<w:sectPr><w:pgSz w:w="12240" w:h="15840"/></w:sectPr>'
        )
        paragraph = next(ooxml.iter_local(root, "p"))
        geometry = ooxml.display_geometry_from_document(root, paragraph=paragraph)
        self.assertEqual(geometry.content_width_twips, 15840 - 2000)


class FontSizeTests(unittest.TestCase):
    def test_resolve_precedence(self):
        self.assertEqual(ooxml.resolve_font_size_pt(24, 22, 20), 12.0)
        self.assertEqual(ooxml.resolve_font_size_pt(None, 22, 20), 11.0)
        self.assertEqual(ooxml.resolve_font_size_pt(None, None, 20), 10.0)
        self.assertEqual(ooxml.resolve_font_size_pt(None, None, None), 11.0)
        self.assertEqual(ooxml.resolve_font_size_pt(None, None, None, fallback_pt=12.0), 12.0)

    def _styles(self):
        return ooxml.parse_xml(
            f'<w:styles xmlns:w="{W}">'
            '<w:docDefaults><w:rPrDefault><w:rPr><w:sz w:val="20"/></w:rPr></w:rPrDefault></w:docDefaults>'
            '<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:rPr><w:sz w:val="22"/></w:rPr></w:style>'
            '<w:style w:type="paragraph" w:styleId="Quote"><w:basedOn w:val="Normal"/></w:style>'
            '<w:style w:type="paragraph" w:styleId="Heading1"><w:basedOn w:val="Normal"/>'
            '<w:rPr><w:sz w:val="32"/></w:rPr></w:style>'
            '</w:styles>'
        )

    def test_style_cascade(self):
        styles = self._styles()
        root = doc(
            '<w:p><w:r><w:rPr><w:sz w:val="28"/></w:rPr><w:t>x</w:t></w:r></w:p>'
            '<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr></w:p>'
            '<w:p><w:pPr><w:pStyle w:val="Quote"/></w:pPr></w:p>'
            '<w:p/>'
        )
        paragraphs = list(ooxml.iter_local(root, "p"))
        run = next(ooxml.iter_local(paragraphs[0], "r"))
        self.assertEqual(ooxml.run_font_size_pt(run=run, paragraph=paragraphs[0], styles=styles), 14.0)
        self.assertEqual(ooxml.run_font_size_pt(paragraph=paragraphs[1], styles=styles), 16.0)
        self.assertEqual(ooxml.run_font_size_pt(paragraph=paragraphs[2], styles=styles), 11.0)
        self.assertEqual(ooxml.run_font_size_pt(paragraph=paragraphs[3], styles=styles), 11.0)
        self.assertEqual(ooxml.run_font_size_pt(styles=styles), 11.0)

    def test_doc_defaults_when_no_styles(self):
        titles = ooxml.parse_xml(
            f'<w:styles xmlns:w="{W}"><w:docDefaults><w:rPrDefault><w:rPr>'
            '<w:sz w:val="21"/></w:rPr></w:rPrDefault></w:docDefaults></w:styles>'
        )
        self.assertEqual(ooxml.run_font_size_pt(styles=titles), 10.5)


class InlineAnchorTests(unittest.TestCase):
    def test_anchor_uses_run_font_size(self):
        root = doc(
            '<w:p><w:r><w:rPr><w:sz w:val="22"/></w:rPr><w:t>x</w:t></w:r></w:p>'
        )
        paragraph = next(ooxml.iter_local(root, "p"))
        run = next(ooxml.iter_local(paragraph, "r"))
        anchor = ooxml.inline_anchor_from_run(
            {"w": 8.678444444444445, "h": 1.8517000000000001, "d": 0.5670000000000001},
            run=run, paragraph=paragraph)
        self.assertEqual(anchor.font_size_pt, 11.0)
        self.assertEqual(anchor.position_halfpoints, -13)
        self.assertEqual(anchor.width_emu, 1212379)
        padded = ooxml.inline_anchor_from_run(
            {"w": 2.0, "h": 1.0, "d": 0.5}, run=run, paragraph=paragraph,
            fallback_pt=12.0, pad_em=0.2)
        self.assertEqual(padded.font_size_pt, 11.0)
        self.assertEqual(padded.position_halfpoints, -16)


class TableTests(unittest.TestCase):
    def test_cell_width_prefers_dxa(self):
        tc = ooxml.parse_xml(
            f'<w:tc xmlns:w="{W}"><w:tcPr><w:tcW w:w="4320" w:type="dxa"/></w:tcPr></w:tc>'
        )
        self.assertEqual(ooxml.table_cell_width_twips(tc, [2000, 2000, 2000]), 4320)

    def test_cell_width_from_grid_span(self):
        tc = ooxml.parse_xml(
            f'<w:tc xmlns:w="{W}"><w:tcPr><w:gridSpan w:val="2"/></w:tcPr></w:tc>'
        )
        self.assertEqual(ooxml.table_cell_width_twips(tc, [1000, 1200, 1400], start_col=1), 2600)

    def test_percent_width_falls_back_to_grid(self):
        tc = ooxml.parse_xml(
            f'<w:tc xmlns:w="{W}"><w:tcPr><w:tcW w:w="2500" w:type="pct"/></w:tcPr></w:tc>'
        )
        self.assertEqual(ooxml.table_cell_width_twips(tc, [3000, 3000]), 3000)

    def test_cell_margins_cascade(self):
        tbl = ooxml.parse_xml(
            f'<w:tbl xmlns:w="{W}"><w:tblPr><w:tblCellMar>'
            '<w:left w:w="115" w:type="dxa"/><w:right w:w="115" w:type="dxa"/>'
            '</w:tblCellMar></w:tblPr></w:tbl>'
        )
        plain_tc = ooxml.parse_xml(f'<w:tc xmlns:w="{W}"><w:tcPr/></w:tc>')
        self.assertEqual(ooxml.table_cell_margins_twips(plain_tc, tbl), (115, 115))
        override_tc = ooxml.parse_xml(
            f'<w:tc xmlns:w="{W}"><w:tcPr><w:tcMar>'
            '<w:left w:w="90" w:type="dxa"/></w:tcMar></w:tcPr></w:tc>'
        )
        self.assertEqual(ooxml.table_cell_margins_twips(override_tc, tbl), (90, 115))
        self.assertEqual(ooxml.table_cell_margins_twips(), (108, 108))

    def test_cell_geometry_from_xml(self):
        tbl = ooxml.parse_xml(
            f'<w:tbl xmlns:w="{W}"><w:tblGrid>'
            '<w:gridCol w:w="2000"/><w:gridCol w:w="2320"/>'
            '</w:tblGrid></w:tbl>'
        )
        tc = ooxml.parse_xml(
            f'<w:tc xmlns:w="{W}"><w:tcPr><w:tcW w:w="4320" w:type="dxa"/></w:tcPr></w:tc>'
        )
        geometry = ooxml.table_cell_geometry_from_xml(tc, tbl, [2000, 2320])
        self.assertEqual(geometry.content_width_twips, 4320 - 216)
        self.assertEqual(geometry.centre_twips, 2052)


class WriterHelperTests(unittest.TestCase):
    def test_writer_values(self):
        anchor = anchor_from_points(96.0, 23.0, 12.0)
        self.assertEqual(ooxml.w_position_val(anchor), "-24")
        self.assertEqual(ooxml.w_object_attrs(anchor), {"dxaOrig": "1920", "dyaOrig": "700"})
        self.assertEqual(ooxml.drawing_extent_attrs(anchor), {"cx": "1219200", "cy": "444500"})


if __name__ == "__main__":
    unittest.main()
