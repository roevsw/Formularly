"""In-process Word object model used to exercise the automation flows.

The classes mirror the handful of Word object model calls the VBA module and
the VSTO add-in call: ``ActiveDocument.InlineShapes``/``Shapes``,
``Selection.InlineShapes``, ``Range.WordOpenXML``/``InsertXML``,
``InlineShape.AlternativeText``, ``CustomXMLParts`` and document ``Variables``.
Tests drive the same actions through this host that the generated Word code
performs, so the wire contract and the document behaviour stay in step.
"""
from __future__ import annotations

import copy
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional
from xml.etree import ElementTree as ET

from . import flatopc as F
from . import payload as P


def _namespace_of(xml: str) -> str:
    try:
        root = ET.fromstring(xml.encode("utf-8"))
    except ET.ParseError:
        return ""
    if isinstance(root.tag, str) and root.tag.startswith("{"):
        return root.tag[1:].split("}", 1)[0]
    return ""


class MockCustomXmlPart:
    def __init__(self, xml: str):
        self.xml = xml

    @property
    def namespace(self) -> str:
        return _namespace_of(self.xml)


class MockCustomXmlParts:
    def __init__(self) -> None:
        self._parts: List[MockCustomXmlPart] = []

    def add(self, xml: str) -> MockCustomXmlPart:
        part = MockCustomXmlPart(xml)
        self._parts.append(part)
        return part

    def select_by_namespace(self, namespace: str) -> List[MockCustomXmlPart]:
        return [p for p in self._parts if p.namespace == namespace]

    def delete_for_id(self, eq_id: str) -> int:
        ns = P.META_NS_PREFIX + eq_id
        before = len(self._parts)
        self._parts = [
            p for p in self._parts
            if p.namespace != ns and not self._matches_legacy(p, eq_id)
        ]
        return before - len(self._parts)

    @staticmethod
    def _matches_legacy(part: MockCustomXmlPart, eq_id: str) -> bool:
        if part.namespace != P.LEGACY_STORE_NS:
            return False
        try:
            return any(rec.id == eq_id for rec in P.parse_store_xml(part.xml))
        except P.PayloadError:
            return False

    def __iter__(self):
        return iter(self._parts)

    def __len__(self) -> int:
        return len(self._parts)


class MockVariables:
    def __init__(self) -> None:
        self._values: Dict[str, str] = {}

    def add(self, name: str, value: str) -> None:
        self._values[name] = str(value)

    def get(self, name: str, default: Optional[str] = None) -> Optional[str]:
        return self._values.get(name, default)

    def exists(self, name: str) -> bool:
        return name in self._values

    def __contains__(self, name: str) -> bool:
        return name in self._values

    def items(self):
        return self._values.items()


@dataclass
class MockParagraph:
    text: str = ""
    alignment: str = "left"
    numbered: bool = False
    tab_stops: List[Dict[str, Any]] = field(default_factory=list)
    shapes: List["MockInlineShape"] = field(default_factory=list)
    fields: List[str] = field(default_factory=list)
    bookmarks: List[str] = field(default_factory=list)
    seq_value: Optional[int] = None
    native_equations: List[str] = field(default_factory=list)


@dataclass
class MockRange:
    doc: "MockDocument"
    start: int
    end: Optional[int] = None

    def __post_init__(self) -> None:
        if self.end is None:
            self.end = self.start

    @property
    def text(self) -> str:
        para = self.doc.paragraph_at(self.start)
        return para.text if para is not None else ""

    def word_openxml(self) -> str:
        return self.doc.word_openxml_for_range(self.start, self.end or self.start)

    def insert_xml(self, xml: str) -> None:
        self.doc.insert_xml_at(self.start, xml)

    @property
    def font_position(self) -> int:
        return self.doc.font_position

    @font_position.setter
    def font_position(self, value: int) -> None:
        self.doc.font_position = int(value)


@dataclass
class MockInlineShape:
    doc: "MockDocument"
    payload: Optional[P.EquationPayload]
    png: Optional[bytes] = None
    svg: Optional[bytes] = None
    alternative_text: str = ""
    title: str = ""
    width_pt: float = 0.0
    height_pt: float = 0.0
    baseline_pt: float = 0.0
    position_half_points: int = 0
    paragraph: Optional[MockParagraph] = None
    range_start: int = 0

    @property
    def range(self) -> MockRange:
        return MockRange(self.doc, self.range_start)

    @property
    def range_word_openxml(self) -> str:
        return self.docx_openxml

    @property
    def docx_openxml(self) -> str:
        """Flat OPC for this picture, mirroring ``InlineShape.Range.WordOpenXML``."""
        metrics = P.Metrics(
            width_pt=self.width_pt if self.width_pt > 0 else 96.0,
            height_pt=self.height_pt if self.height_pt > 0 else 28.0,
            baseline_pt=min(self.height_pt or 28.0, max(0.0, self.baseline_pt)),
        )
        payload = self.payload
        if payload is None:
            payload = P.EquationPayload.new({"type": "math", "children": []}, metrics=metrics)
        embed = self.payload is not None
        return F.build_flat_opc(
            payload,
            png=self.png or b"",
            svg=self.svg or None,
            inline=True,
            embed_payload=embed,
        )

    def delete(self) -> None:
        if self.paragraph is not None and self in self.paragraph.shapes:
            self.paragraph.shapes.remove(self)
        if self in self.doc.inline_shapes:
            self.doc.inline_shapes.remove(self)


@dataclass
class MockShape:
    doc: "MockDocument"
    payload: Optional[P.EquationPayload]
    png: Optional[bytes] = None
    svg: Optional[bytes] = None
    alternative_text: str = ""
    title: str = ""
    width_pt: float = 0.0
    height_pt: float = 0.0
    baseline_pt: float = 0.0
    position_half_points: int = 0
    left: float = 0.0
    top: float = 0.0
    relative_horizontal_position: str = "column"
    relative_vertical_position: str = "paragraph"
    wrap_format: str = "inline"
    anchor_start: int = 0

    @property
    def range(self) -> MockRange:
        return MockRange(self.doc, self.anchor_start)

    def delete(self) -> None:
        if self in self.doc.shapes:
            self.doc.shapes.remove(self)


class MockSelection:
    def __init__(self, doc: "MockDocument", start: int = 0, end: Optional[int] = None):
        self.doc = doc
        self.start = start
        self.end = start if end is None else end

    @property
    def range(self) -> MockRange:
        return MockRange(self.doc, self.start, self.end)

    def collapse_end(self) -> None:
        self.start = self.end
        self.end = self.start

    def type_paragraph(self) -> None:
        self.doc.add_paragraph(after=self.start)
        self.start += 1
        self.end = self.start

    @property
    def inline_shapes(self) -> List[MockInlineShape]:
        return [
            shp for shp in self.doc.inline_shapes
            if self.start <= shp.range_start <= max(self.start, self.end)
        ]

    @property
    def shapes(self) -> List[MockShape]:
        return [
            shp for shp in self.doc.shapes
            if self.start <= shp.anchor_start <= max(self.start, self.end)
        ]


class MockDocument:
    def __init__(self) -> None:
        self.paragraphs: List[MockParagraph] = [MockParagraph()]
        self.inline_shapes: List[MockInlineShape] = []
        self.shapes: List[MockShape] = []
        self.custom_xml_parts = MockCustomXmlParts()
        self.variables = MockVariables()
        self.font_position: int = 0
        self.native_equations: List[Dict[str, Any]] = []
        self.selection = MockSelection(self, 0)
        self.name = "Document1"

    # -- paragraphs ---------------------------------------------------------
    def paragraph_at(self, index: int) -> Optional[MockParagraph]:
        if 0 <= index < len(self.paragraphs):
            return self.paragraphs[index]
        return None

    def current_paragraph(self) -> MockParagraph:
        idx = min(max(self.selection.start, 0), len(self.paragraphs) - 1)
        return self.paragraphs[idx]

    def add_paragraph(self, after: Optional[int] = None) -> MockParagraph:
        para = MockParagraph()
        idx = len(self.paragraphs) if after is None else min(after + 1, len(self.paragraphs))
        self.paragraphs.insert(idx, para)
        return para

    def add_inline_picture(
        self,
        payload: Optional[P.EquationPayload],
        png: Optional[bytes] = None,
        svg: Optional[bytes] = None,
        *,
        alternative_text: str = "",
        width_pt: float = 0.0,
        height_pt: float = 0.0,
        baseline_pt: float = 0.0,
        position_half_points: int = 0,
        paragraph: Optional[MockParagraph] = None,
        range_start: Optional[int] = None,
    ) -> MockInlineShape:
        para = paragraph or self.current_paragraph()
        shp = MockInlineShape(
            doc=self,
            payload=payload,
            png=png,
            svg=svg,
            alternative_text=alternative_text,
            width_pt=width_pt,
            height_pt=height_pt,
            baseline_pt=baseline_pt,
            position_half_points=position_half_points,
            paragraph=para,
            range_start=self.selection.start if range_start is None else range_start,
        )
        para.shapes.append(shp)
        self.inline_shapes.append(shp)
        return shp

    def add_floating_picture(
        self,
        payload: Optional[P.EquationPayload],
        png: Optional[bytes] = None,
        svg: Optional[bytes] = None,
        *,
        alternative_text: str = "",
        width_pt: float = 0.0,
        height_pt: float = 0.0,
        baseline_pt: float = 0.0,
        left: float = 0.0,
        top: float = 0.0,
        anchor_start: Optional[int] = None,
    ) -> MockShape:
        shp = MockShape(
            doc=self,
            payload=payload,
            png=png,
            svg=svg,
            alternative_text=alternative_text,
            width_pt=width_pt,
            height_pt=height_pt,
            baseline_pt=baseline_pt,
            left=left,
            top=top,
            anchor_start=self.selection.start if anchor_start is None else anchor_start,
        )
        self.shapes.append(shp)
        return shp

    # -- WordOpenXML --------------------------------------------------------
    def word_openxml_for_range(self, start: int, end: int) -> str:
        candidates: List[Any] = []
        for shp in self.inline_shapes:
            if start <= shp.range_start <= max(start, end):
                candidates.append(shp)
        for shp in self.shapes:
            if start <= shp.anchor_start <= max(start, end):
                candidates.append(shp)
        if not candidates:
            raise ValueError("the selection holds no picture")
        shp = candidates[0]
        if isinstance(shp, MockInlineShape):
            return shp.docx_openxml
        payload = shp.payload or P.EquationPayload.new({"type": "math", "children": []})
        metrics = P.Metrics(
            width_pt=shp.width_pt or 96.0,
            height_pt=shp.height_pt or 28.0,
            baseline_pt=min(shp.height_pt or 28.0, max(0.0, shp.baseline_pt)),
        )
        payload.metrics = metrics
        return F.build_flat_opc(payload, png=shp.png or b"", svg=shp.svg, inline=True, embed_payload=False)

    def insert_xml_at(self, position: int, xml: str) -> None:
        """Minimal ``Range.InsertXML``: keep OMML equations recognised as native."""
        if "oMath" in xml:
            para = self.paragraph_at(position) or self.current_paragraph()
            self.native_equations.append({"paragraph": para, "xml": xml})
            para.native_equations.append(xml)
            return
        raise ValueError("mock InsertXML accepts native equation XML only")


class MockWordApplication:
    def __init__(self, document: Optional[MockDocument] = None) -> None:
        self.documents: List[MockDocument] = [document or MockDocument()]
        self.before_double_click_handlers: List[Any] = []
        self.selection_change_handlers: List[Any] = []
        self.last_dialog: Optional[str] = None

    @property
    def active_document(self) -> MockDocument:
        return self.documents[0]

    @property
    def selection(self) -> MockSelection:
        return self.active_document.selection

    def window_before_double_click(self) -> Dict[str, Any]:
        """Fire ``Application.WindowBeforeDoubleClick``; handlers may cancel."""
        cancel = False
        for handler in list(self.before_double_click_handlers):
            result = handler(self.selection)
            if result:
                cancel = True
        return {"cancelled": cancel}

    def show_message(self, text: str) -> None:
        self.last_dialog = text
