"""Renderer bridge for the Word automation service.

The service asks the project's own layout/render engine for the vector picture
and raster fallback; nothing is redrawn here.  When the editor package is not
importable (for example in a standalone test run) callers can inject a
renderer callable instead, and an explicit ``RenderUnavailable`` error is
reported rather than silently substituting a simplified picture.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Optional

from . import payload as P


class RenderUnavailable(RuntimeError):
    """Raised when the equation renderer cannot be reached or fails."""


@dataclass
class RenderedAsset:
    svg: bytes
    png: Optional[bytes]
    width_pt: float
    height_pt: float
    baseline_pt: float
    font_size_pt: float = 12.0
    dpi: int = 600
    alt: str = ""
    title: str = ""


def render_with_eqrender(
    payload: P.EquationPayload,
    *,
    display: Optional[bool] = None,
    font_size_pt: float = 12.0,
    dpi: int = 600,
    color: str = "#000000",
) -> RenderedAsset:
    """Render ``payload`` through the project's picture/layout renderer.

    When the sealed picture renderer (``equation_editor.eqpic``) is importable
    it is preferred, because its pictures already carry the sealed picture
    payload and the exact measured geometry.  Otherwise the layout engine in
    ``equation_editor.eqrender`` is used through its OMML entry point.
    """
    want_display = bool(payload.display if display is None else display)
    pic_asset = _render_with_eqpic(
        payload, display=want_display, font_size_pt=font_size_pt, dpi=dpi, color=color
    )
    if pic_asset is not None:
        return pic_asset
    latex = (payload.latex or "").strip()
    if not latex:
        raise RenderUnavailable("payload has no latex source to render")
    try:
        from equation_editor.eqbridge.latex_simple import latex_to_omml  # type: ignore
        from equation_editor.eqrender.render import render_omml  # type: ignore
    except Exception as exc:  # noqa: BLE001 - optional dependency at runtime
        raise RenderUnavailable(
            "the Formularly renderer (equation_editor.eqrender) is not importable: " + str(exc)
        ) from exc
    try:
        omml = latex_to_omml(latex, display=want_display)
        rendered = render_omml(
            omml,
            font_size_pt=float(font_size_pt),
            dpi=int(dpi),
            display=want_display,
            color=color,
        )
    except Exception as exc:  # noqa: BLE001 - surface renderer failures
        raise RenderUnavailable(f"rendering failed: {exc}") from exc
    svg = bytes(rendered.svg or b"")
    png = bytes(rendered.png) if rendered.png else None
    if not svg:
        raise RenderUnavailable("renderer returned no SVG picture")
    baseline = float(getattr(rendered, "depth_pt", 0.0) or 0.0)
    if baseline <= 0.0:
        baseline = float(getattr(rendered, "baseline_pt", 0.0) or 0.0)
    return RenderedAsset(
        svg=svg,
        png=png,
        width_pt=float(rendered.width_pt),
        height_pt=float(rendered.height_pt),
        baseline_pt=baseline,
        font_size_pt=float(font_size_pt),
        dpi=int(dpi),
        alt=str(getattr(rendered, "alt", "") or ""),
        title=str(getattr(rendered, "title", "") or ""),
    )


def _render_with_eqpic(
    payload: P.EquationPayload,
    *,
    display: bool,
    font_size_pt: float,
    dpi: int,
    color: str,
) -> Optional[RenderedAsset]:
    """Render through ``equation_editor.eqpic`` when that module is present."""
    render_picture = None
    for module_name in ("equation_editor.eqpic.picture", "equation_editor.eqrender.eqpic.picture"):
        try:
            module = __import__(module_name, fromlist=["render_picture"])
            render_picture = getattr(module, "render_picture")
            break
        except Exception:  # noqa: BLE001 - optional module
            continue
    if render_picture is None:
        return None
    try:
        picture = render_picture(
            ast=payload.ast,
            latex=payload.latex or None,
            id=payload.id,
            rev=payload.rev,
            kind="display" if display else "inline",
            source=payload.source or "editor",
            alt=payload.language or None,
            font_size_pt=float(font_size_pt),
            dpi=int(dpi),
            color=color,
            make_png=True,
            make_svg=True,
        )
    except Exception as exc:  # noqa: BLE001 - surface renderer failures
        raise RenderUnavailable(f"picture rendering failed: {exc}") from exc
    svg = bytes(picture.svg or b"")
    png = bytes(picture.png) if picture.png else None
    if not svg:
        raise RenderUnavailable("renderer returned no SVG picture")
    return RenderedAsset(
        svg=svg,
        png=png,
        width_pt=float(picture.width_pt),
        height_pt=float(picture.height_pt),
        baseline_pt=float(picture.depth_pt),
        font_size_pt=float(picture.font_size_pt),
        dpi=int(picture.dpi),
        alt=str(getattr(picture, "alt", "") or ""),
        title=str(getattr(picture, "title", "") or ""),
    )


Renderer = Callable[..., RenderedAsset]
