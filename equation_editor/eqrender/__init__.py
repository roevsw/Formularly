"""eqrender: lossless-ready equation rendering and OOXML fallback embedding.

Public API (see DESIGN.md for the full architecture):
    render_omml(...) / render_mathml(...) -> RenderedEquation
    omml_to_mathml(...)                   -> MathML string
    render_svg(...), render_png(...)
    alt_text(...)                         -> spoken / short text
    DocxEquationEmbedder / PptxEquationEmbedder
"""
from .render import (  # noqa: F401
    RenderedEquation,
    render_mathml,
    render_omml,
    render_svg,
    render_png,
    omml_to_mathml,
    rasterize_svg,
    png_backend_name,
)
from .raster import decode_png, encode_png, rasterize_svg_python  # noqa: F401
from .alttext import alt_text  # noqa: F401
