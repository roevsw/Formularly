"""Accessibility representations for Formularly equation objects.

Each function turns one equation AST into the attributes or markup expected
by a host: OOXML picture alt text (``wp:docPr``/``pic:cNvPr``/``p:cNvPr``),
SVG ``<title>``/``<desc>`` with ARIA, or an HTML ``role="math"`` wrapper
around MathML Core.
"""
from __future__ import annotations

from typing import Any, Dict, Optional

from . import ast as A
from . import mathml as M
from . import speech as S

OOXML_ALT_TEXT_LIMIT = 255
FALLBACK_ALT = "Formularly equation"


def _fit(value: str, limit: Optional[int]) -> str:
    text = S.collapse(value)
    if limit is not None and limit > 0 and len(text) > limit:
        text = text[: limit - 1].rstrip() + "\u2026"
    return text


def accessible_name(input_value: Any, *, style: str = "spoken",
                    max_len: Optional[int] = OOXML_ALT_TEXT_LIMIT,
                    period: bool = True) -> str:
    """Non-empty description suitable for an alt-text field."""
    text = S.alt_text(input_value, style=style, max_len=None, period=period)
    text = _fit(text, max_len)
    if not text:
        text = _fit(FALLBACK_ALT + ("." if period else ""), max_len)
    return text


def ooxml_picture_attrs(input_value: Any, *, index: Optional[int] = None,
                        equation_id: Optional[str] = None,
                        max_len: int = OOXML_ALT_TEXT_LIMIT,
                        lang: Optional[str] = None) -> Dict[str, str]:
    """Attributes for ``wp:docPr``, ``pic:cNvPr`` or ``p:cNvPr``.

    ``descr`` is the spoken description read by screen readers; ``title`` is
    the compact linear form shown as a tooltip.  ``name`` is unique when an
    ``index`` or ``equation_id`` is supplied.  ``lang`` is accepted for call
    symmetry but is not written as an attribute because OOXML picture
    properties have no language field; use :func:`picture_metadata` when the
    language belongs in the picture payload.
    """
    descr = accessible_name(input_value, style="spoken", max_len=max_len, period=True)
    linear = S.alt_text(input_value, style="linear", max_len=None, period=False)
    title = _fit(linear, max_len) or FALLBACK_ALT
    if equation_id:
        name = f"Formularly Equation {equation_id}"
    elif index is not None:
        name = f"Formularly Equation {index}"
    else:
        name = "Formularly Equation"
    return {"name": _fit(name, 255), "descr": descr, "title": title}


def ooxml_name(input_value: Any, *, index: Optional[int] = None,
               equation_id: Optional[str] = None) -> str:
    return ooxml_picture_attrs(input_value, index=index, equation_id=equation_id)["name"]


def ooxml_alt(input_value: Any, *, style: str = "spoken",
              max_len: int = OOXML_ALT_TEXT_LIMIT) -> str:
    return accessible_name(input_value, style=style, max_len=max_len, period=True)


def picture_metadata(input_value: Any, *, lang: Optional[str] = None,
                     max_len: int = OOXML_ALT_TEXT_LIMIT) -> Dict[str, str]:
    """Metadata block for a picture record: ``alt``, ``title`` and ``lang``.

    The values match the OOXML picture attributes so the picture payload, the
    SVG ``<title>``/``<desc>`` and the Office alt-text fields stay in sync.
    """
    texts = svg_title_desc(input_value)
    return {
        "alt": accessible_name(input_value, style="spoken", max_len=max_len, period=True),
        "title": _fit(texts["title"], max_len) or FALLBACK_ALT,
        "lang": lang or "en",
    }


def svg_title_desc(input_value: Any, *, period_linear: bool = False) -> Dict[str, str]:
    """Text for SVG ``<title>`` (short) and ``<desc>`` (spoken)."""
    title = S.alt_text(input_value, style="linear", period=period_linear) or FALLBACK_ALT
    desc = accessible_name(input_value, style="spoken", max_len=None, period=True)
    return {"title": title, "desc": desc}


def svg_a11y_attrs(input_value: Any, *, title_id: str = "eq-title",
                   desc_id: str = "eq-desc", role: str = "img",
                   focusable: Optional[str] = "false",
                   lang: Optional[str] = None,
                   interactive: bool = False) -> Dict[str, str]:
    """Attributes for the root ``<svg>`` element of an equation picture."""
    attrs: Dict[str, str] = {"role": role}
    if interactive:
        attrs["tabindex"] = "0"
    ids = " ".join(part for part in (title_id, desc_id) if part)
    if ids:
        attrs["aria-labelledby"] = ids
    else:
        attrs["aria-label"] = accessible_name(input_value, style="spoken", max_len=None)
    if focusable is not None:
        attrs["focusable"] = "false" if focusable is False else str(focusable)
    if lang:
        attrs["lang"] = lang
    return attrs


def _esc(value: Any) -> str:
    return (str(value).replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;").replace('"', "&quot;"))


def svg_a11y_markup(input_value: Any, *, title_id: str = "eq-title",
                    desc_id: str = "eq-desc", lang: Optional[str] = None) -> str:
    """``<title>`` and ``<desc>`` children for an equation ``<svg>``."""
    texts = svg_title_desc(input_value)
    lang_attr = f' lang="{_esc(lang)}"' if lang else ""
    return (f'<title id="{_esc(title_id)}"{lang_attr}>{_esc(texts["title"])}</title>'
            f'<desc id="{_esc(desc_id)}"{lang_attr}>{_esc(texts["desc"])}</desc>')


def html_attrs(input_value: Any, *, lang: Optional[str] = None,
               interactive: bool = False) -> Dict[str, str]:
    """ARIA attributes for an HTML wrapper element around MathML."""
    attrs = {"role": "math", "aria-label": accessible_name(input_value, style="spoken", max_len=None)}
    if interactive:
        attrs["tabindex"] = "0"
    if lang:
        attrs["lang"] = lang
    return attrs


def html_img_attrs(input_value: Any, *, src: str, lang: Optional[str] = None) -> Dict[str, str]:
    """Attributes for an ``<img>`` fallback of an equation picture."""
    attrs = {"src": src, "alt": accessible_name(input_value, style="spoken", max_len=None),
             "title": S.alt_text(input_value, style="linear", period=False) or FALLBACK_ALT}
    if lang:
        attrs["lang"] = lang
    return attrs


def _html_attr_string(attrs: Dict[str, str]) -> str:
    return "".join(f' {key}="{_esc(value)}"' for key, value in attrs.items())


def html_equation(input_value: Any, *, mode: str = "core", semantics: bool = True,
                  class_name: str = "formularly-equation", lang: Optional[str] = None,
                  interactive: bool = False, block: Optional[bool] = None) -> str:
    """Return an HTML fragment with MathML Core and ARIA labelling.

    ``display`` equations default to a ``<div>`` wrapper and inline equations
    to a ``<span>``; pass ``block`` to override.
    """
    doc = A.normalize_math(input_value) if isinstance(input_value, (dict, list)) else A.create_math([])
    is_block = (doc.get("style") != "inline") if block is None else block
    tag = "div" if is_block else "span"
    spoken = accessible_name(doc, style="spoken", max_len=None)
    mathml = M.to_mathml(doc, mode=mode, semantics=semantics, alttext=spoken)
    attrs = html_attrs(doc, lang=lang, interactive=interactive)
    attrs["class"] = class_name
    attrs["data-equation-style"] = "display" if is_block else "inline"
    return f"<{tag}{_html_attr_string(attrs)}>{mathml}</{tag}>"


__all__ = [
    "OOXML_ALT_TEXT_LIMIT", "FALLBACK_ALT", "accessible_name", "ooxml_picture_attrs",
    "ooxml_name", "ooxml_alt", "picture_metadata", "svg_title_desc", "svg_a11y_attrs", "svg_a11y_markup",
    "html_attrs", "html_img_attrs", "html_equation",
]
