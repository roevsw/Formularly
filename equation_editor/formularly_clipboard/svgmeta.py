"""SVG metadata carrier for Formularly equation pictures.

The payload lives in one of two places, both harmless to renderers:

* a ``<metadata id="formularly-equation">`` element directly inside the root
  ``<svg>`` whose text is the base64url payload (default), or
* a ``data-formularly-equation`` attribute on the root ``<svg>`` element.

The rest of the SVG source is left untouched, so the picture keeps its exact
markup and only gains one element (or attribute).
"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from typing import Any, Dict, Optional, Tuple

from .payload import b64url_decode, b64url_encode

METADATA_ID = "formularly-equation"
ATTR = "data-formularly-equation"
COMMENT_PREFIX = "formularly-equation:"

_METADATA_RE = re.compile(
    r"<metadata\b[^>]*\bid\s*=\s*([\"'])" + re.escape(METADATA_ID) + r"\1[^>]*>.*?</metadata\s*>",
    re.IGNORECASE | re.DOTALL,
)
_METADATA_EMPTY_RE = re.compile(
    r"<metadata\b[^>]*\bid\s*=\s*([\"'])" + re.escape(METADATA_ID) + r"\1[^>]*/>",
    re.IGNORECASE | re.DOTALL,
)
_ATTR_RE = re.compile(r"\b" + re.escape(ATTR) + r"\s*=\s*([\"'])(.*?)\1", re.IGNORECASE | re.DOTALL)
_COMMENT_RE = re.compile(r"<!--\s*" + re.escape(COMMENT_PREFIX) + r"\s*([A-Za-z0-9_\-=+/]+)\s*-->", re.DOTALL)


class SvgFormatError(ValueError):
    """Raised when a value is not an SVG document."""


def _to_text(svg: Any) -> str:
    if isinstance(svg, (bytes, bytearray, memoryview)):
        raw = bytes(svg)
        if raw.startswith(b"\xef\xbb\xbf"):
            raw = raw[3:]
        return raw.decode("utf-8")
    if isinstance(svg, str):
        return svg
    raise SvgFormatError("SVG data must be text or bytes")


def _localname(tag: str) -> str:
    if "}" in tag:
        return tag.rsplit("}", 1)[1]
    return tag


def _root_tag_span(text: str) -> Tuple[int, int, str]:
    """Find the root element's start tag; return ``(start, end, name)``."""
    i = 0
    n = len(text)
    if text.startswith("\ufeff"):
        i = 1
    while i < n:
        while i < n and text[i].isspace():
            i += 1
        if i >= n:
            break
        if text.startswith("<?", i):
            j = text.find("?>", i + 2)
            if j < 0:
                raise SvgFormatError("unterminated XML declaration")
            i = j + 2
            continue
        if text.startswith("<!--", i):
            j = text.find("-->", i + 4)
            if j < 0:
                raise SvgFormatError("unterminated XML comment")
            i = j + 3
            continue
        if text.startswith("<!", i):
            # DOCTYPE, possibly with an internal subset in square brackets.
            j = i + 2
            bracket = 0
            quote = ""
            while j < n:
                ch = text[j]
                if quote:
                    if ch == quote:
                        quote = ""
                elif ch in ("'", '"'):
                    quote = ch
                elif ch == "[":
                    bracket += 1
                elif ch == "]":
                    bracket = max(0, bracket - 1)
                elif ch == ">" and bracket == 0:
                    break
                j += 1
            if j >= n:
                raise SvgFormatError("unterminated XML declaration")
            i = j + 1
            continue
        if text.startswith("<", i):
            m = re.match(r"<([A-Za-z_][\w.:-]*)", text[i:])
            if not m:
                raise SvgFormatError("not an XML element")
            name = m.group(1)
            j = i + m.end()
            quote = ""
            while j < n:
                ch = text[j]
                if quote:
                    if ch == quote:
                        quote = ""
                elif ch in ("'", '"'):
                    quote = ch
                elif ch == ">":
                    break
                j += 1
            if j >= n:
                raise SvgFormatError("unterminated root element")
            return i, j + 1, name
        raise SvgFormatError("not an SVG document")
    raise SvgFormatError("empty SVG document")


def attach_svg_payload(svg: Any, payload_json: bytes, *, mode: str = "metadata") -> bytes:
    """Return UTF-8 SVG bytes carrying ``payload_json``.

    ``mode='metadata'`` adds or replaces the ``<metadata>`` element;
    ``mode='attr'`` adds or replaces the root attribute instead.
    """
    if not isinstance(payload_json, (bytes, bytearray)):
        raise TypeError("payload_json must be bytes")
    text = _to_text(svg)
    start, end, name = _root_tag_span(text)
    if _localname(name).lower() != "svg":
        raise SvgFormatError("root element is <%s>, not <svg>" % name)
    token = b64url_encode(bytes(payload_json))
    if mode == "attr":
        root_tag = text[start:end]
        if root_tag.endswith("/>"):
            body = root_tag[:-2]
            closing = "/>"
        else:
            body = root_tag[:-1]
            closing = ">"
        if _ATTR_RE.search(body):
            body = _ATTR_RE.sub('%s="%s"' % (ATTR, token), body, count=1)
        else:
            body = body.rstrip() + ' %s="%s"' % (ATTR, token)
        return (text[:start] + body + closing + text[end:]).encode("utf-8")
    if mode != "metadata":
        raise ValueError("mode must be 'metadata' or 'attr'")
    element = '<metadata id="%s">%s</metadata>' % (METADATA_ID, token)
    root_tag = text[start:end]
    if root_tag.rstrip().endswith("/>"):
        head = root_tag.rstrip()[:-2].rstrip() + ">"
        return (text[:start] + head + element + "</%s>" % name + text[end:]).encode("utf-8")
    # Replace an existing carrier element when it is a direct child of <svg>.
    tail = text[end:]
    replaced = _METADATA_RE.search(tail)
    if replaced:
        tail = tail[:replaced.start()] + element + tail[replaced.end():]
        return (text[:end] + tail).encode("utf-8")
    empty = _METADATA_EMPTY_RE.search(tail)
    if empty and tail[:empty.start()].count("<") == 0:
        tail = tail[:empty.start()] + element + tail[empty.end():]
        return (text[:end] + tail).encode("utf-8")
    return (text[:end] + element + tail).encode("utf-8")


def _decode_token(text: str) -> Optional[bytes]:
    token = text.strip()
    if not token:
        return None
    if token.startswith("{"):
        return token.encode("utf-8")
    try:
        return b64url_decode(token)
    except ValueError:
        return None


def extract_svg_payload(svg: Any, *, mode: str = "any") -> Optional[bytes]:
    """Recover payload JSON bytes from SVG metadata, root attribute or comment."""
    text = _to_text(svg)
    try:
        root = ET.fromstring(text)
    except ET.ParseError:
        root = None
    if root is not None:
        if mode in ("any", "metadata"):
            for element in root.iter():
                if _localname(str(element.tag)).lower() != "metadata":
                    continue
                if element.attrib.get("id") == METADATA_ID:
                    data = _decode_token(element.text or "")
                    if data is not None:
                        return data
        if mode in ("any", "attr"):
            candidate = root.attrib.get(ATTR)
            if candidate:
                data = _decode_token(candidate)
                if data is not None:
                    return data
        if mode in ("any", "comment"):
            for element in root.iter():
                if _localname(str(element.tag)).lower() != "svg":
                    continue
                before = text[:text.find("<svg")]
                m = _COMMENT_RE.search(before)
                if m:
                    data = _decode_token(m.group(1))
                    if data is not None:
                        return data
    # Lenient fallback for SVG fragments that are not strict XML.
    if mode in ("any", "metadata"):
        m = _METADATA_RE.search(text)
        if m:
            inner = re.sub(r"^<metadata\b[^>]*>|</metadata\s*>$", "", m.group(0), flags=re.IGNORECASE | re.DOTALL)
            data = _decode_token(inner)
            if data is not None:
                return data
    if mode in ("any", "attr"):
        m = _ATTR_RE.search(text)
        if m:
            data = _decode_token(m.group(2))
            if data is not None:
                return data
    if mode in ("any", "comment"):
        m = _COMMENT_RE.search(text)
        if m:
            data = _decode_token(m.group(1))
            if data is not None:
                return data
    return None


def svg_dimensions(svg: Any) -> Dict[str, Any]:
    """Read width/height (number + unit) and viewBox from the root element."""
    text = _to_text(svg)
    start, end, _ = _root_tag_span(text)
    root_tag = text[start:end]
    out: Dict[str, Any] = {}
    for key in ("width", "height"):
        m = re.search(r"\b%s\s*=\s*([\"'])\s*([0-9.]+)\s*([a-z%%]*)\s*\1" % key, root_tag, re.IGNORECASE)
        if m:
            value = float(m.group(2))
            if value.is_integer():
                value = int(value)
            out[key] = value
            if m.group(3):
                out[key + "_unit"] = m.group(3).lower()
    vb = re.search(r"\bviewBox\s*=\s*([\"'])([^\"']*)\1", root_tag, re.IGNORECASE)
    if vb:
        parts = [p for p in re.split(r"[\s,]+", vb.group(2).strip()) if p]
        try:
            out["viewBox"] = [float(p) for p in parts]
        except ValueError:
            pass
    return out


def strip_svg_payload(svg: Any) -> bytes:
    """Remove the carrier metadata/attribute/comment from an SVG."""
    text = _to_text(svg)
    text = _METADATA_RE.sub("", text)
    text = _METADATA_EMPTY_RE.sub("", text)
    text = re.sub(r"\s*" + _ATTR_RE.pattern, "", text)
    text = _COMMENT_RE.sub("", text)
    return text.encode("utf-8")
