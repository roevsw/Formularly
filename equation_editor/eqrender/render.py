"""SVG/PNG rendering backends for the layout engine."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional
from xml.sax.saxutils import escape, quoteattr

from . import mathml as _M
from .fonts import FontManager, default_font_manager
from .layout import Box, Ctx, GlyphItem, RuleItem, layout_node


@dataclass
class RenderedEquation:
    svg: bytes
    png: Optional[bytes]
    width_pt: float
    height_pt: float
    depth_pt: float
    width_em: float
    height_em: float
    depth_em: float
    font_size_pt: float
    dpi: int
    alt: str = ""
    title: str = ""
    mathml: str = ""
    display: bool = False

    @property
    def width_emu(self) -> int:
        return int(round(self.width_pt * 12700))

    @property
    def height_emu(self) -> int:
        return int(round(self.height_pt * 12700))

    @property
    def png_width_px(self) -> int:
        return int(round(self.width_pt / 72.0 * self.dpi))

    @property
    def png_height_px(self) -> int:
        return int(round(self.height_pt / 72.0 * self.dpi))

    @property
    def baseline_shift_halfpoints(self) -> int:
        """``w:position`` value (half-points) to baseline-align an inline image.

        Word puts the *bottom edge* of an inline picture on the text baseline.
        The picture includes the equation's depth below the math baseline, so
        the run must be lowered by the depth: w:position is signed, negative
        means lowered.
        """
        return -int(round(self.depth_pt * 2))


def layout_mathml(mathml, font_size_pt: float = 12.0, display: Optional[bool] = None,
                  fm: Optional[FontManager] = None) -> tuple[Box, _M.MNode, bool]:
    fm = fm or default_font_manager()
    root = _M.parse_mathml(mathml)
    if display is None:
        display = root.get("display") == "block"
    ctx = Ctx(font_size=1.0, display=bool(display), level=0)
    box = layout_node(root, ctx, fm)
    if box.width <= 1e-6:
        box.width = 0.001
    if box.height + box.depth <= 1e-6:
        box.height = 0.001
    return box, root, bool(display)


def svg_from_box(box: Box, font_size_pt: float = 12.0, color: str = "#000000",
                 title: str = "", desc: str = "", lang: str = "en",
                 padding_em: float = 0.0, fm: Optional[FontManager] = None,
                 metadata: Optional[dict] = None) -> bytes:
    fm = fm or default_font_manager()
    fs = float(font_size_pt)
    pad = float(padding_em)
    W_em = box.width + 2 * pad
    H_em = box.height + box.depth + 2 * pad
    w_pt = max(W_em * fs, 0.01)
    h_pt = max(H_em * fs, 0.01)
    base_y_em = box.height + pad
    fmt = lambda v: f"{v:.4f}".rstrip("0").rstrip(".") or "0"

    defs: list[str] = []
    body: list[str] = []
    for it in box.items:
        if isinstance(it, GlyphItem):
            d, upem = fm.glyph_path(it.metric)
            if not d:
                continue
            x_pt = (it.x + pad) * fs
            y_pt = (base_y_em - it.y) * fs
            sx = it.size * fs * it.sx / upem
            sy = it.size * fs * it.sy / upem
            body.append(
                f'<path transform="translate({fmt(x_pt)} {fmt(y_pt)}) scale({fmt(sx)} {fmt(-sy)})" d="{d}"/>'
            )
        elif isinstance(it, RuleItem):
            x_pt = (it.x + pad) * fs
            y_pt = (base_y_em - (it.y + it.h)) * fs
            w = it.w * fs
            h = it.h * fs
            if w <= 0 or h <= 0:
                continue
            body.append(
                f'<rect x="{fmt(x_pt)}" y="{fmt(y_pt)}" width="{fmt(w)}" height="{fmt(h)}"/>'
            )
    title_txt = title or desc or "Equation"
    desc_txt = desc or title_txt
    meta = {
        "generator": "eqrender",
        "width_pt": round(w_pt, 4),
        "height_pt": round(h_pt, 4),
        "baseline_pt": round(base_y_em * fs, 4),
        "depth_pt": round(box.depth * fs, 4),
        "font_size_pt": fs,
        "y_axis": "up",
        "fonts": "STIXGeneral (embedded as outlines)",
    }
    if metadata:
        meta.update(metadata)
    meta_json = escape(json.dumps(meta, ensure_ascii=False))
    svg = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{fmt(w_pt)}pt" height="{fmt(h_pt)}pt" '
        f'viewBox="0 0 {fmt(w_pt)} {fmt(h_pt)}" role="img" aria-labelledby="eqtitle eqdesc" '
        f'xml:lang="{escape(lang)}" preserveAspectRatio="xMinYMin meet">\n'
        f'  <title id="eqtitle">{escape(title_txt)}</title>\n'
        f'  <desc id="eqdesc">{escape(desc_txt)}</desc>\n'
        f'  <metadata>{meta_json}</metadata>\n'
        f'  <g fill="{escape(color)}" stroke="none">\n'
        + "".join(f"    {b}\n" for b in body)
        + '  </g>\n</svg>\n'
    )
    return svg.encode("utf-8")


def _find_rsvg() -> Optional[str]:
    return shutil.which("rsvg-convert")


def _rasterize_rsvg(exe: str, svg: bytes, dpi: int = 600,
                    width_px: Optional[int] = None,
                    height_px: Optional[int] = None) -> bytes:
    """Rasterise with ``rsvg-convert`` using a private temporary directory."""
    import tempfile
    from .. import paths

    temp_parent = None
    try:
        temp_parent = str(paths.ensure_dir(paths.temp_dir()))
    except Exception:
        temp_parent = None
    with tempfile.TemporaryDirectory(prefix='formularly-', dir=temp_parent) as td:
        inp = Path(td) / "eq.svg"
        outp = Path(td) / "eq.png"
        inp.write_bytes(svg)
        cmd = [exe, "-f", "png", "-d", str(dpi), "-p", str(dpi)]
        if width_px:
            cmd += ["-w", str(int(width_px))]
        if height_px:
            cmd += ["-h", str(int(height_px))]
        cmd += ["-o", str(outp), str(inp)]
        proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        if proc.returncode != 0 or not outp.exists():
            raise RuntimeError(f"rsvg-convert failed: {proc.stderr.decode(errors='replace')}")
        return outp.read_bytes()


def _rasterize_cairosvg(svg: bytes, dpi: int = 600, width_px: Optional[int] = None,
                        height_px: Optional[int] = None) -> bytes:
    """Rasterise with the optional CairoSVG package when it is installed."""
    import cairosvg
    kwargs = {"bytestring": svg, "dpi": dpi}
    if width_px:
        kwargs["output_width"] = int(width_px)
    if height_px:
        kwargs["output_height"] = int(height_px)
    return cairosvg.svg2png(**kwargs)


def png_backend_name() -> str:
    """Name of the rasteriser used first by ``backend='auto'``."""
    return "rsvg" if _find_rsvg() else "python"


def rasterize_svg(svg: bytes, dpi: int = 600, width_px: Optional[int] = None,
                  height_px: Optional[int] = None, *,
                  backend: str = "auto",
                  background: Optional[str] = None) -> bytes:
    """Rasterise an eqrender SVG document to PNG bytes.

    ``backend='auto'`` uses ``rsvg-convert`` when it is installed and falls
    back to the built-in pure-Python rasteriser otherwise, so PNG export works
    on Windows, macOS and Linux without external tools or native libraries.
    ``'python'``, ``'rsvg'`` and ``'cairosvg'`` force a specific backend.
    The image has a transparent background unless ``background`` (a CSS
    colour such as ``'#ffffff'``) is given.
    """
    modes = ("auto", "rsvg", "python", "cairosvg")
    if backend not in modes:
        raise ValueError(f"unknown PNG backend {backend!r}; expected one of {', '.join(modes)}")
    errors: list[str] = []
    if backend in ("auto", "rsvg"):
        exe = _find_rsvg()
        if exe:
            try:
                return _rasterize_rsvg(exe, svg, dpi=dpi, width_px=width_px, height_px=height_px)
            except Exception as exc:  # noqa: BLE001 - fall back to the built-in renderer
                if backend == "rsvg":
                    raise
                errors.append(f"rsvg-convert: {exc}")
        elif backend == "rsvg":
            raise RuntimeError("rsvg-convert not found on PATH")
    if backend == "cairosvg":
        return _rasterize_cairosvg(svg, dpi=dpi, width_px=width_px, height_px=height_px)
    from .raster import rasterize_svg_python
    try:
        return rasterize_svg_python(svg, dpi=dpi, width_px=width_px, height_px=height_px,
                                    background=background)
    except Exception as exc:  # noqa: BLE001
        detail = "; ".join(errors + [f"built-in rasteriser: {exc}"])
        raise RuntimeError(f"SVG rasterisation failed ({detail})") from exc


def render_mathml(mathml, font_size_pt: float = 12.0, dpi: int = 600,
                  display: Optional[bool] = None, color: str = "#000000",
                  alt: Optional[str] = None, title: Optional[str] = None,
                  lang: str = "en", padding_em: float = 0.0,
                  make_png: bool = True, fm: Optional[FontManager] = None,
                  mathml_string: Optional[str] = None,
                  png_backend: str = "auto") -> RenderedEquation:
    """High-level: MathML -> layout -> SVG (+ PNG) + metrics + alt text."""
    from .alttext import alt_text as _alt_text
    box, root, disp = layout_mathml(mathml, font_size_pt=font_size_pt, display=display, fm=fm)
    mml_str = mathml_string or _M.to_mathml_string(root)
    if alt is None:
        try:
            alt = _alt_text(root, style="spoken")
        except Exception:
            alt = _M.text_content(root)
    ttl = title
    if not ttl:
        try:
            ttl = _alt_text(root, style="linear")
        except Exception:
            ttl = alt
    svg = svg_from_box(box, font_size_pt=font_size_pt, color=color, title=ttl,
                       desc=alt, lang=lang, padding_em=padding_em, fm=fm,
                       metadata={"display": disp, "alt_text": alt})
    w_em = box.width + 2 * padding_em
    h_em = box.height + box.depth + 2 * padding_em
    w_pt, h_pt = w_em * font_size_pt, h_em * font_size_pt
    if make_png:
        px_w = max(1, int(round(w_pt / 72.0 * dpi)))
        px_h = max(1, int(round(h_pt / 72.0 * dpi)))
        png = rasterize_svg(svg, dpi=dpi, width_px=px_w, height_px=px_h,
                            backend=png_backend)
    else:
        png = None
    return RenderedEquation(
        svg=svg, png=png,
        width_pt=w_em * font_size_pt,
        height_pt=h_em * font_size_pt,
        depth_pt=box.depth * font_size_pt,
        width_em=w_em, height_em=h_em, depth_em=box.depth,
        font_size_pt=font_size_pt, dpi=dpi,
        alt=alt, title=ttl, mathml=mml_str, display=disp,
    )


def render_omml(omml, font_size_pt: float = 12.0, dpi: int = 600,
                display: Optional[bool] = None, **kwargs) -> RenderedEquation:
    """High-level: OMML element/string -> MathML -> RenderedEquation."""
    from .omml import omml_to_mathml_node
    node = omml_to_mathml_node(omml, display=display)
    return render_mathml(node, font_size_pt=font_size_pt, dpi=dpi,
                         display=(node.get("display") == "block") if display is None else display,
                         mathml_string=_M.to_mathml_string(node), **kwargs)


def render_svg(mathml, font_size_pt: float = 12.0, **kwargs) -> bytes:
    kwargs.setdefault("make_png", False)
    return render_mathml(mathml, font_size_pt=font_size_pt, **kwargs).svg


def render_png(mathml, font_size_pt: float = 12.0, dpi: int = 600, **kwargs) -> bytes:
    kwargs["make_png"] = True
    return render_mathml(mathml, font_size_pt=font_size_pt, dpi=dpi, **kwargs).png


def omml_to_mathml(omml, display: Optional[bool] = None) -> str:
    from .omml import omml_to_mathml_node
    node = omml_to_mathml_node(omml, display=display)
    return _M.to_mathml_string(node)
