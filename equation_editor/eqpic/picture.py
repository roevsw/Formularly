"""High-level rendering of Formularly equation pictures.

``render_picture`` turns an editor AST (or LaTeX / OMML / MathML for legacy
imports) into a :class:`EquationPicture`: a self-contained SVG with glyph
outlines and an embedded payload, plus a deterministic high-DPI PNG fallback
whose ``iTXt`` metadata carries the same payload and whose ``formularly.metrics``
chunk carries the baseline record Word and PowerPoint need.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Optional

from . import svg as svg_mod
from .paint import render_box_png
from .schema import (
    PNG_KEYWORD,
    PNG_METRICS_KEYWORD,
    PNG_SOFTWARE_KEYWORD,
    PicturePayload,
    RenderMetrics,
    payload_to_record,
    record_to_payload_dict,
)

FORMULARLY_VERSION = "0.4.1.0"


@dataclass
class EquationPicture:
    """A rendered equation picture (SVG and/or PNG) with its payload."""

    payload: PicturePayload
    svg: bytes = b""
    png: bytes = b""

    @property
    def metrics(self) -> RenderMetrics:
        return self.payload.metrics

    @property
    def width_pt(self) -> float:
        return self.metrics.width_pt

    @property
    def height_pt(self) -> float:
        return self.metrics.height_pt

    @property
    def depth_pt(self) -> float:
        return self.metrics.depth_pt

    @property
    def baseline_from_top_pt(self) -> float:
        return self.metrics.baseline_from_top_pt

    @property
    def position_halfpoints(self) -> int:
        return self.metrics.position_halfpoints

    @property
    def baseline_record_16ths(self) -> int:
        return self.metrics.baseline_record_16ths

    @property
    def width_emu(self) -> int:
        return self.metrics.width_emu

    @property
    def height_emu(self) -> int:
        return self.metrics.height_emu

    @property
    def width_twips(self) -> int:
        return self.metrics.width_twips

    @property
    def height_twips(self) -> int:
        return self.metrics.height_twips

    @property
    def px_width(self) -> int:
        return self.metrics.px_width

    @property
    def px_height(self) -> int:
        return self.metrics.px_height

    # Aliases matching the existing eqrender result object and OOXML names.
    @property
    def baseline_shift_halfpoints(self) -> int:
        return self.position_halfpoints

    @property
    def width_em(self) -> float:
        return float(self.payload.render.get("width_em", 0.0))

    @property
    def height_em(self) -> float:
        return float(self.payload.render.get("height_em", 0.0))

    @property
    def depth_em(self) -> float:
        return float(self.payload.render.get("depth_em", 0.0))

    @property
    def font_size_pt(self) -> float:
        return float(self.payload.render.get("font_size_pt", 12.0))

    @property
    def dpi(self) -> int:
        return int(self.payload.render.get("dpi", 600))

    @property
    def display(self) -> bool:
        return self.payload.kind == "display"

    @property
    def alt(self) -> str:
        meta = self.payload.metadata
        return str(meta.get("alt") or meta.get("description") or meta.get("title") or "")

    @property
    def title(self) -> str:
        return str(self.payload.metadata.get("title") or self.alt)

    @property
    def dxa_orig(self) -> int:
        """Word ``w:dxaOrig`` value (twips)."""
        return self.width_twips

    @property
    def dya_orig(self) -> int:
        """Word ``w:dyaOrig`` value (twips)."""
        return self.height_twips

    @property
    def vml_style(self) -> str:
        """VML shape ``style`` attribute for the picture size in points."""
        from .svg import fmt_number
        return f"width:{fmt_number(self.width_pt, 3)}pt;height:{fmt_number(self.height_pt, 3)}pt"

    def summary(self) -> Dict[str, Any]:
        return {
            "id": self.payload.id,
            "rev": self.payload.rev,
            "kind": self.payload.kind,
            "width_pt": self.width_pt,
            "height_pt": self.height_pt,
            "depth_pt": self.depth_pt,
            "baseline_from_top_pt": self.baseline_from_top_pt,
            "baseline_record_16ths": self.baseline_record_16ths,
            "position_halfpoints": self.position_halfpoints,
            "width_emu": self.width_emu,
            "height_emu": self.height_emu,
            "width_twips": self.width_twips,
            "height_twips": self.height_twips,
            "px_width": self.px_width,
            "px_height": self.px_height,
            "dpi": self.metrics.dpi,
            "svg_bytes": len(self.svg),
            "png_bytes": len(self.png),
        }


def _mathml_node(*, ast=None, latex=None, mathml=None, omml=None, display: bool = True):
    """Resolve the requested source into an eqrender MathML node."""
    from ._eqrender import load, load_editor
    mathml_mod = load("mathml")
    if mathml is not None:
        return mathml_mod.parse_mathml(mathml)
    if omml is not None:
        omml_mod = load("omml")
        return omml_mod.omml_to_mathml_node(omml, display=display)
    if ast is not None and isinstance(ast, dict) and ast:
        try:
            ast_bridge = load_editor("ast_bridge")
            om = ast_bridge.js_ast_to_omml(ast)
            omml_mod = load("omml")
            return omml_mod.omml_to_mathml_node(om, display=display)
        except Exception:  # noqa: BLE001 - fall back to LaTeX when possible
            if not latex:
                raise
    if latex:
        from ._eqrender import load_eqbridge
        latex_simple = load_eqbridge("latex_simple")
        om = latex_simple.latex_to_omml(latex, display=display)
        omml_mod = load("omml")
        return omml_mod.omml_to_mathml_node(om, display=display)
    raise ValueError("render_picture needs an AST, LaTeX, OMML or MathML source")


def _metadata_from(record: Optional[Dict[str, Any]], metadata: Optional[Dict[str, Any]],
                   title: Optional[str], alt: Optional[str], description: Optional[str],
                   lang: Optional[str]) -> Dict[str, Any]:
    meta: Dict[str, Any] = dict((record or {}).get("metadata") or {})
    meta.update(metadata or {})
    extra = (record or {}).get("extra") or {}
    if title is not None:
        meta["title"] = title
    elif "title" not in meta and isinstance(extra, dict) and extra.get("title"):
        meta["title"] = extra["title"]
    if alt is not None:
        meta["alt"] = alt
    elif "alt" not in meta and isinstance(extra, dict):
        candidate = extra.get("alt") or extra.get("description") or extra.get("title")
        if candidate:
            meta["alt"] = candidate
    if description is not None:
        meta["description"] = description
    elif "description" not in meta and isinstance(extra, dict) and extra.get("description"):
        meta["description"] = extra["description"]
    if lang is not None:
        meta["lang"] = lang
    meta.setdefault("lang", "en")
    return meta


def render_picture(*, ast: Optional[Dict[str, Any]] = None,
                   latex: Optional[str] = None,
                   mathml: Any = None,
                   omml: Any = None,
                   record: Optional[Dict[str, Any]] = None,
                   id: Optional[str] = None,
                   rev: Optional[int] = None,
                   kind: Optional[str] = None,
                   source: Optional[str] = None,
                   style: Optional[Dict[str, Any]] = None,
                   numbering: Optional[Dict[str, Any]] = None,
                   anchor: Optional[Dict[str, Any]] = None,
                   assets: Optional[Dict[str, Any]] = None,
                   extra: Optional[Dict[str, Any]] = None,
                   metadata: Optional[Dict[str, Any]] = None,
                   title: Optional[str] = None,
                   alt: Optional[str] = None,
                   description: Optional[str] = None,
                   lang: Optional[str] = None,
                   font_size_pt: float = 12.0,
                   dpi: int = 600,
                   color: str = "#000000",
                   padding_em: float = 0.0,
                   background: Optional[str] = None,
                   make_png: bool = True,
                   make_svg: bool = True,
                   supersample: int = 4,
                   curve_tolerance: float = 0.12,
                   fm: Any = None,
                   require_ast: bool = False) -> EquationPicture:
    """Render an equation to SVG + PNG with a sealed Formularly payload."""
    rec: Dict[str, Any] = dict(record or {})
    if ast is None:
        ast = rec.get("ast") if isinstance(rec.get("ast"), dict) and rec.get("ast") else None
    if latex is None:
        latex = rec.get("latex")
    if kind is None:
        if record is not None and rec.get("kind") in ("inline", "display"):
            kind = rec["kind"]
        elif isinstance(ast, dict) and ast.get("style") in ("inline", "display"):
            kind = ast["style"]
        else:
            kind = rec.get("kind") or "display"
    display = kind == "display"

    node = _mathml_node(ast=ast, latex=latex, mathml=mathml, omml=omml, display=display)
    from ._eqrender import load
    fonts_mod = load("fonts")
    layout_mod = load("layout")
    render_mod = load("render")
    if fm is None:
        fm = fonts_mod.default_font_manager()
    box, root, _disp = render_mod.layout_mathml(node, font_size_pt=font_size_pt,
                                                display=display, fm=fm)
    metrics = RenderMetrics.from_box(
        box.width, box.height, box.depth,
        font_size_pt=font_size_pt, dpi=dpi, padding_em=padding_em, color=color,
    )

    record_fields: Dict[str, Any] = {
        "id": id if id is not None else (rec.get("id") or None),
        "rev": rev if rev is not None else rec.get("rev", 1),
        "kind": kind,
        "source": source if source is not None else (rec.get("source") or "editor"),
        "created": rec.get("created", "") or "",
        "updated": rec.get("updated", "") or "",
        "latex": latex,
        "ast": ast,
        "style": style if style is not None else (rec.get("style") or {}),
        "numbering": numbering if numbering is not None else rec.get("numbering"),
        "semantic_hash": rec.get("semantic_hash", "") or "",
        "format_hash": rec.get("format_hash", "") or "",
        "anchor": anchor if anchor is not None else (rec.get("anchor") or {}),
        "assets": assets if assets is not None else (rec.get("assets") or {}),
        "extra": extra if extra is not None else (rec.get("extra") or {}),
    }
    if not record_fields["id"]:
        from .schema import new_equation_id
        record_fields["id"] = new_equation_id()
    meta = _metadata_from(record_fields, metadata, title, alt, description, lang)
    if not meta.get("alt") or not meta.get("title"):
        derived_alt = ""
        derived_title = ""
        try:
            alt_mod = load("alttext")
            if not meta.get("alt"):
                derived_alt = alt_mod.alt_text(root, style="spoken")
            if not meta.get("title"):
                derived_title = alt_mod.alt_text(root, style="linear") or derived_alt
        except Exception:  # noqa: BLE001 - accessible text is best effort
            fallback = (latex or "").strip()
            derived_alt = derived_alt or fallback
            derived_title = derived_title or derived_alt
        if not meta.get("alt"):
            meta["alt"] = derived_alt or "Equation"
        if not meta.get("title"):
            meta["title"] = derived_title or meta["alt"] or "Equation"
    sealed = record_to_payload_dict(record_fields, metrics.to_dict(), metadata=meta)
    payload = PicturePayload.from_dict(sealed, verify_hash=True, require_ast=require_ast)

    svg_bytes = b""
    if make_svg:
        svg_bytes = svg_mod.svg_from_box(box, payload, fm=fm,
                                         lang=str(meta.get("lang") or "en"))
    png_bytes = b""
    if make_png:
        text_chunks = [
            (PNG_SOFTWARE_KEYWORD, f"Formularly {FORMULARLY_VERSION}"),
            (PNG_METRICS_KEYWORD, metrics.metrics_chunk_text()),
        ]
        itxt_chunks = [(PNG_KEYWORD, payload.to_json())]
        png_bytes = render_box_png(
            box, metrics, fm=fm, background=background, supersample=supersample,
            curve_tolerance=curve_tolerance, text=text_chunks, itxt=itxt_chunks,
        )
    return EquationPicture(payload=payload, svg=svg_bytes, png=png_bytes)


def picture_from_record(record: Dict[str, Any], **kwargs: Any) -> EquationPicture:
    """Render an ``EquationRecord``-shaped mapping to an :class:`EquationPicture`."""
    return render_picture(record=record, **kwargs)


def rerender_picture(payload: PicturePayload | Dict[str, Any], *,
                     bump_revision: bool = False, **kwargs: Any) -> EquationPicture:
    """Re-render an existing payload, preserving its identity and metadata."""
    if isinstance(payload, PicturePayload):
        data = payload.to_dict()
    else:
        data = dict(payload)
    rec = payload_to_record(data)
    if bump_revision:
        rec["rev"] = int(rec.get("rev", 1)) + 1
    kwargs.setdefault("metadata", dict(data.get("metadata") or {}))
    kwargs.setdefault("record", rec)
    return render_picture(**kwargs)


# Convenience entry points ---------------------------------------------------
def render_ast_picture(ast: Dict[str, Any], **kwargs: Any) -> EquationPicture:
    return render_picture(ast=ast, **kwargs)


def render_latex_picture(latex: str, **kwargs: Any) -> EquationPicture:
    return render_picture(latex=latex, **kwargs)


def render_omml_picture(omml: Any, **kwargs: Any) -> EquationPicture:
    return render_picture(omml=omml, **kwargs)


def render_mathml_picture(mathml: Any, **kwargs: Any) -> EquationPicture:
    return render_picture(mathml=mathml, **kwargs)
