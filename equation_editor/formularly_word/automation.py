"""Reference behaviour of the Word add-in actions over the object model.

The generated VBA module and VSTO add-in follow the same sequence of calls:
prepare files through the local service, insert or replace a picture with
``AddPicture``, set alternative text, size and baseline position, store the
``customXml`` part, and read a selection back through ``customXml`` or
``Range.WordOpenXML``.  Keeping that behaviour here lets the flows run against
:mod:`formularly_word.mockhost` with real file and HTTP boundaries.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import quote

from . import payload as P
from . import protocol as PR
from .mockhost import MockDocument, MockInlineShape, MockShape, MockWordApplication
from .service import AutomationService


class AutomationError(RuntimeError):
    """The requested document action could not be completed."""


@dataclass
class EditorOpen:
    eq_id: str
    rev: Optional[int]
    mode: str
    url: str


def editor_url(eq_id: str, rev: Optional[int], mode: str) -> str:
    """Stable equation link understood by the installed Formularly app."""
    return PR.equation_url(eq_id, rev=rev, mode=mode)


class WordAutomation:
    """Actions the Word hosts expose, expressed against Word object model calls."""

    def __init__(
        self,
        service: AutomationService,
        app: Optional[MockWordApplication] = None,
        *,
        host: str = "word",
    ) -> None:
        self.service = service
        self.app = app or MockWordApplication()
        self.host = host
        self.last_open: Optional[EditorOpen] = None
        self.app.before_double_click_handlers.append(self._on_before_double_click)

    # -- document helpers ---------------------------------------------------
    @property
    def doc(self) -> MockDocument:
        return self.app.active_document

    def _read_text(self, path: str) -> str:
        return Path(path).read_text(encoding="utf-8")

    def _read_bytes(self, path: str) -> bytes:
        return Path(path).read_bytes()

    @staticmethod
    def _require(result: Dict[str, Any]) -> Dict[str, Any]:
        if not str(result.get("ok")).lower() in ("1", "true", "yes"):
            raise AutomationError(str(result.get("error") or "the local service reported an error"))
        return result

    def service_url(self) -> str:
        return self.doc.variables.get(PR.DOC_VARIABLES["service"]) or PR.SERVICE_DEFAULT

    def open_mode(self) -> str:
        mode = (self.doc.variables.get(PR.DOC_VARIABLES["open_mode"]) or PR.DEFAULT_OPEN_MODE).strip().lower()
        return mode if mode in PR.OPEN_MODES else PR.DEFAULT_OPEN_MODE

    def set_open_mode(self, mode: str) -> None:
        mode = str(mode).strip().lower()
        if mode not in PR.OPEN_MODES:
            raise AutomationError(f"unknown open mode: {mode!r}")
        self.doc.variables.add(PR.DOC_VARIABLES["open_mode"], mode)

    def _prepare(
        self,
        action: str,
        payload: P.EquationPayload,
        *,
        numbered: Optional[bool] = None,
        font_size_pt: Optional[float] = None,
        color: Optional[str] = None,
    ) -> Dict[str, Any]:
        body = PR.prepare_request(
            action,
            payload,
            numbered=numbered,
            host=self.host,
            font_size_pt=font_size_pt,
            color=color,
            response_format="json",
        )
        return self._require(self.service.dispatch("prepare", body))

    def _store_metadata(self, meta_xml_path: Optional[str], payload: P.EquationPayload) -> None:
        if not meta_xml_path:
            return
        self.doc.custom_xml_parts.delete_for_id(payload.id)
        self.doc.custom_xml_parts.add(self._read_text(meta_xml_path))

    def _apply_manifest(
        self,
        shape: Any,
        payload: P.EquationPayload,
        manifest: Dict[str, Any],
        *,
        preserve_geometry: bool = False,
    ) -> Any:
        png = self._read_bytes(manifest["png"]) if manifest.get("png") else None
        svg = self._read_bytes(manifest["svg"]) if manifest.get("svg") else None
        shape.payload = payload
        shape.png = png
        shape.svg = svg
        shape.alternative_text = str(manifest.get("alt_text") or P.build_alt_text(payload))
        shape.title = "Formularly equation"
        if not preserve_geometry:
            shape.width_pt = float(manifest.get("width_pt") or 0.0)
            shape.height_pt = float(manifest.get("height_pt") or 0.0)
            shape.baseline_pt = float(manifest.get("baseline_pt") or 0.0)
            shape.position_half_points = int(manifest.get("position_half_points") or 0)
        self._store_metadata(manifest.get("meta_xml"), payload)
        self.doc.variables.add(PR.DOC_VARIABLES["last_id"], payload.id)
        return shape

    # -- insertion ----------------------------------------------------------
    def insert_inline(
        self,
        payload: P.EquationPayload,
        *,
        font_size_pt: Optional[float] = None,
        color: Optional[str] = None,
        floating: bool = False,
    ) -> Any:
        payload = P.payload_from_any(payload)
        manifest = self._prepare("insert-inline", payload, font_size_pt=font_size_pt, color=color)
        stored = P.EquationPayload.from_json(self._read_text(manifest["payload_json"]))
        png = self._read_bytes(manifest["png"]) if manifest.get("png") else None
        svg = self._read_bytes(manifest["svg"]) if manifest.get("svg") else None
        alt = str(manifest.get("alt_text") or P.build_alt_text(stored))
        width = float(manifest.get("width_pt") or 0.0)
        height = float(manifest.get("height_pt") or 0.0)
        baseline = float(manifest.get("baseline_pt") or 0.0)
        position = int(manifest.get("position_half_points") or 0)
        if floating:
            shape = self.doc.add_floating_picture(
                stored, png, svg, alternative_text=alt,
                width_pt=width, height_pt=height, baseline_pt=baseline,
            )
            shape.position_half_points = position
        else:
            shape = self.doc.add_inline_picture(
                stored, png, svg, alternative_text=alt,
                width_pt=width, height_pt=height, baseline_pt=baseline,
                position_half_points=position,
            )
            # The picture run carries the baseline shift in its run properties.
            self.doc.font_position = position
        shape.title = "Formularly equation"
        self._store_metadata(manifest.get("meta_xml"), stored)
        self.doc.variables.add(PR.DOC_VARIABLES["last_id"], stored.id)
        self.doc.selection.start += 1
        self.doc.selection.end = self.doc.selection.start
        return shape

    def insert_display(
        self,
        payload: P.EquationPayload,
        *,
        numbered: bool = False,
        font_size_pt: Optional[float] = None,
        color: Optional[str] = None,
    ) -> MockInlineShape:
        payload = P.payload_from_any(payload)
        action = "insert-numbered" if numbered else "insert-display"
        manifest = self._prepare(
            action, payload, numbered=numbered,
            font_size_pt=font_size_pt, color=color,
        )
        stored = P.EquationPayload.from_json(self._read_text(manifest["payload_json"]))
        png = self._read_bytes(manifest["png"]) if manifest.get("png") else None
        svg = self._read_bytes(manifest["svg"]) if manifest.get("svg") else None
        alt = str(manifest.get("alt_text") or P.build_alt_text(stored))
        current = self.doc.current_paragraph()
        index = self.doc.paragraphs.index(current)
        para = current if not current.text and not current.shapes else self.doc.add_paragraph(after=index)
        if numbered:
            para.numbered = True
            para.tab_stops = [
                {"val": "center", "pos": 4680},
                {"val": "right", "pos": 9360},
            ]
            para.fields.append(" SEQ Equation \\* ARABIC ")
            para.bookmarks.append(P.bookmark_name(stored.id, number=True))
            para.seq_value = 1
        else:
            para.alignment = "center"
        shape = self.doc.add_inline_picture(
            stored, png, svg, alternative_text=alt,
            width_pt=float(manifest.get("width_pt") or 0.0),
            height_pt=float(manifest.get("height_pt") or 0.0),
            baseline_pt=float(manifest.get("baseline_pt") or 0.0),
            position_half_points=0,
            paragraph=para,
            range_start=self.doc.paragraphs.index(para),
        )
        shape.title = "Formularly equation"
        self._store_metadata(manifest.get("meta_xml"), stored)
        self.doc.variables.add(PR.DOC_VARIABLES["last_id"], stored.id)
        return shape

    # -- selection ----------------------------------------------------------
    def _selected_shape(self) -> Optional[Any]:
        selection = self.app.selection
        shapes: List[Any] = list(selection.inline_shapes)
        if not shapes:
            shapes = list(selection.shapes)
        if len(shapes) == 1:
            return shapes[0]
        return shapes[0] if shapes else None

    def selected_equation_id(self) -> Optional[str]:
        shape = self._selected_shape()
        if shape is None:
            return None
        ref = P.parse_alt_text(shape.alternative_text)
        return ref.id if ref else None

    def _custom_xml_for(self, eq_id: Optional[str]) -> str:
        if not eq_id:
            return ""
        for part in self.doc.custom_xml_parts.select_by_namespace(P.META_NS_PREFIX + eq_id):
            return part.xml
        for part in self.doc.custom_xml_parts.select_by_namespace(P.LEGACY_STORE_NS):
            try:
                records = P.parse_store_xml(part.xml)
            except P.PayloadError:
                continue
            for rec in records:
                if rec.id == eq_id:
                    return P.build_meta_xml(rec)
        return ""

    def read_selection_payload(self) -> P.EquationPayload:
        shape = self._selected_shape()
        if shape is None:
            raise AutomationError("select a Formularly equation first")
        ref = P.parse_alt_text(shape.alternative_text)
        eq_id = ref.id if ref else None
        openxml = ""
        try:
            openxml = shape.docx_openxml if hasattr(shape, "docx_openxml") else shape.range_word_openxml
        except Exception:  # noqa: BLE001 - the object model may not expose it
            openxml = ""
        body = PR.resolve_request(
            alt_text=shape.alternative_text,
            custom_xml=self._custom_xml_for(eq_id),
            word_openxml=openxml,
            eq_id=eq_id,
        )
        result = self._require(self.service.dispatch("resolve", body))
        return P.EquationPayload.from_json(self._read_text(result["payload_json"]))

    def update_selected(
        self,
        payload: P.EquationPayload,
        *,
        font_size_pt: Optional[float] = None,
        color: Optional[str] = None,
        keep_size: bool = False,
    ) -> Any:
        shape = self._selected_shape()
        if shape is None:
            raise AutomationError("select a Formularly equation first")
        new_payload = P.payload_from_any(payload)
        previous = shape.payload
        previous_id = previous.id if previous is not None else self.selected_equation_id()
        base_rev = previous.rev if previous is not None else 0
        new_payload = new_payload.with_revision(
            rev=max(new_payload.rev, base_rev + 1),
            display=bool(previous.display) if previous is not None else new_payload.display,
        )
        is_display = bool(getattr(getattr(shape, "paragraph", None), "numbered", False))
        if new_payload.display:
            action = "insert-numbered" if is_display else "insert-display"
        else:
            action = "insert-inline"
        manifest = self._prepare(
            action, new_payload,
            numbered=is_display if new_payload.display else None,
            font_size_pt=font_size_pt, color=color,
        )
        stored = P.EquationPayload.from_json(self._read_text(manifest["payload_json"]))
        if previous_id and previous_id != stored.id:
            self.doc.custom_xml_parts.delete_for_id(previous_id)
        self._apply_manifest(shape, stored, manifest, preserve_geometry=keep_size)
        return shape

    # -- opening ------------------------------------------------------------
    def _on_before_double_click(self, selection: Any) -> bool:
        shapes: List[Any] = list(selection.inline_shapes) or list(selection.shapes)
        for shape in shapes:
            ref = P.parse_alt_text(shape.alternative_text)
            if ref is None:
                continue
            mode = self.open_mode()
            self.last_open = EditorOpen(
                eq_id=ref.id,
                rev=ref.rev,
                mode=mode,
                url=editor_url(ref.id, ref.rev, mode),
            )
            return True
        return False

    def double_click(self) -> Optional[EditorOpen]:
        result = self.app.window_before_double_click()
        if not result.get("cancelled"):
            return None
        return self.last_open

    # -- conversion ---------------------------------------------------------
    def convert_selected_to_word(self) -> str:
        """Explicit Convert to Word equation: replace the picture with native OMML."""
        shape = self._selected_shape()
        if shape is None:
            raise AutomationError("select a Formularly equation first")
        payload = self.read_selection_payload()
        body = PR.to_omml_request(payload, display=payload.display)
        result = self._require(self.service.dispatch("to_omml", body))
        omml_xml = self._read_text(result["omml"])
        position = getattr(shape, "range_start", 0)
        eq_id = payload.id
        shape.delete()
        self.doc.insert_xml_at(position, omml_xml)
        self.doc.custom_xml_parts.delete_for_id(eq_id)
        return omml_xml

    # -- document-wide actions ---------------------------------------------
    def all_formularly_shapes(self) -> List[Any]:
        out: List[Any] = []
        for shape in list(self.doc.inline_shapes) + list(self.doc.shapes):
            if P.parse_alt_text(shape.alternative_text) is not None:
                out.append(shape)
        return out

    def format_all(self, *, font_size_pt: Optional[float] = None, color: Optional[str] = None) -> int:
        count = 0
        for shape in self.all_formularly_shapes():
            payload = shape.payload
            if payload is None:
                try:
                    payload = self.read_selection_payload_for(shape)
                except AutomationError:
                    continue
            is_display = bool(getattr(getattr(shape, "paragraph", None), "numbered", False))
            if payload.display:
                action = "insert-numbered" if is_display else "insert-display"
            else:
                action = "insert-inline"
            manifest = self._prepare(
                action, payload,
                numbered=is_display if payload.display else None,
                font_size_pt=font_size_pt, color=color,
            )
            stored = P.EquationPayload.from_json(self._read_text(manifest["payload_json"]))
            self._apply_manifest(shape, stored, manifest)
            count += 1
        return count

    def read_selection_payload_for(self, shape: Any) -> P.EquationPayload:
        ref = P.parse_alt_text(shape.alternative_text)
        eq_id = ref.id if ref else None
        openxml = shape.docx_openxml if hasattr(shape, "docx_openxml") else ""
        body = PR.resolve_request(
            alt_text=shape.alternative_text,
            custom_xml=self._custom_xml_for(eq_id),
            word_openxml=openxml,
            eq_id=eq_id,
        )
        result = self._require(self.service.dispatch("resolve", body))
        return P.EquationPayload.from_json(self._read_text(result["payload_json"]))

    def renumber(self, start: int = 1) -> List[Dict[str, Any]]:
        counter = int(start)
        numbered: List[Dict[str, Any]] = []
        for para in self.doc.paragraphs:
            formularly = [s for s in para.shapes if P.parse_alt_text(s.alternative_text)]
            if not formularly or not para.numbered:
                continue
            para.seq_value = counter
            entry = {
                "id": P.parse_alt_text(formularly[0].alternative_text).id,
                "number": counter,
                "bookmark": para.bookmarks[0] if para.bookmarks else "",
            }
            numbered.append(entry)
            counter += 1
        return numbered

    def list_equations(self) -> List[P.EquationPayload]:
        out: List[P.EquationPayload] = []
        for shape in self.all_formularly_shapes():
            if shape.payload is not None:
                out.append(shape.payload)
                continue
            try:
                out.append(self.read_selection_payload_for(shape))
            except AutomationError:
                continue
        return out


# -- HTTP client used by the desktop panel when it stages an equation ------

def stage_via_http(base_url: str, payload: P.EquationPayload, *, host: str = "word",
                   slot: str = "default", timeout: float = 10.0) -> Dict[str, Any]:
    """POST a payload to the staging endpoint and parse the manifest response."""
    import json
    import urllib.request

    url = PR.endpoint_url(base_url, "stage")
    data = json.dumps(PR.stage_request(payload, host=host, slot=slot)).encode("utf-8")
    request = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json", "X-Formularly-Client": "local"})
    with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310 - local service
        text = response.read().decode("utf-8")
    manifest = PR.parse_manifest(text)
    if not PR.manifest_bool(manifest, "ok"):
        raise AutomationError(manifest.get("error") or "staging failed")
    return manifest
