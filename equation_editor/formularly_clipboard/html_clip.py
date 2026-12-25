"""HTML and Windows CF_HTML clipboard flavours for Formularly equations.

The fragment is one carrier element (an ``<img>`` for inline equations or a
centred ``<div>`` for display equations) with the lossless payload in a
``data-formularly-equation`` attribute.  The picture data URI carries the same
payload in its PNG/SVG metadata, so a paste target that keeps only the image
still holds the equation.  ``build_cf_html`` adds the Windows ``HTML Format``
header and ``parse_cf_html`` reads either wrapped or plain HTML.
"""
from __future__ import annotations

import base64
import html as _html
import json
import re
from dataclasses import dataclass, field
from html.parser import HTMLParser
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import unquote_to_bytes

from . import pngmeta, svgmeta
from .payload import b64url_decode, b64url_encode

PAYLOAD_ATTR = "data-formularly-equation"
PAYLOAD_ATTR_ALT = "data-formularly-payload"
META_NAME = "formularly-equation"
COMMENT_PREFIX = "formularly-equation:"
START_MARKER = "<!--StartFragment-->"
END_MARKER = "<!--EndFragment-->"
_CF_HTML_LINE_RE = re.compile(r"^(Version|StartHTML|EndHTML|StartFragment|EndFragment|SourceURL|StartSelection|EndSelection):", re.MULTILINE)
_SVG_BLOCK_RE = re.compile(r"<svg\b[^>]*>.*?</svg\s*>", re.IGNORECASE | re.DOTALL)
_COMMENT_CARRIER_RE = re.compile(r"^\s*" + re.escape(COMMENT_PREFIX) + r"\s*(\S+)\s*$")


def _fmt_num(value: Any) -> str:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return "0"
    if number.is_integer():
        return str(int(number))
    text = ("%.4f" % number).rstrip("0").rstrip(".")
    return text or "0"


def _css_style(payload: Dict[str, Any], *, display: bool = False) -> str:
    size = payload.get("size") if isinstance(payload.get("size"), dict) else None
    parts: List[str] = []
    if size:
        parts.append("width:%spt" % _fmt_num(size.get("width", 0)))
        parts.append("height:%spt" % _fmt_num(size.get("height", 0)))
        if not display:
            baseline = float(size.get("baseline", 0) or 0)
            if baseline:
                parts.append("vertical-align:-%spt" % _fmt_num(baseline))
    return ";".join(parts)


def _alt_text(payload: Dict[str, Any]) -> str:
    metadata = payload.get("metadata") if isinstance(payload.get("metadata"), dict) else {}
    for key in ("description", "title", "alt"):
        value = metadata.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    latex = payload.get("latex")
    if isinstance(latex, str) and latex.strip():
        return latex.strip()
    return "Equation"


def _carrier_attrs(payload: Dict[str, Any], token: str) -> str:
    attrs = [
        '%s="%s"' % (PAYLOAD_ATTR, token),
        'data-formularly-id="%s"' % _html.escape(str(payload.get("id", "")), quote=True),
        'data-formularly-rev="%s"' % _html.escape(str(payload.get("rev", 1)), quote=True),
        'data-formularly-kind="%s"' % _html.escape(str(payload.get("kind", "display")), quote=True),
    ]
    return " ".join(attrs)


def _with_payload_bytes(png_bytes: Optional[bytes], svg_bytes: Optional[bytes],
                        payload_bytes: bytes) -> Tuple[Optional[bytes], Optional[bytes]]:
    if png_bytes is not None and pngmeta.extract_png_payload(png_bytes) is None:
        try:
            png_bytes = pngmeta.attach_png_payload(png_bytes, payload_bytes)
        except pngmeta.PngFormatError:
            pass
    if svg_bytes is not None and svgmeta.extract_svg_payload(svg_bytes) is None:
        try:
            svg_bytes = svgmeta.attach_svg_payload(svg_bytes, payload_bytes)
        except svgmeta.SvgFormatError:
            pass
    return png_bytes, svg_bytes


def build_html_fragment(payload: Dict[str, Any], payload_bytes: bytes, *,
                        png_bytes: Optional[bytes] = None,
                        svg_bytes: Optional[bytes] = None,
                        include_script: bool = False) -> str:
    """Return the carrier element (inline ``<img>`` or centred display block)."""
    if not isinstance(payload_bytes, (bytes, bytearray)):
        raise TypeError("payload_bytes must be bytes")
    payload_bytes = bytes(payload_bytes)
    png_bytes, svg_bytes = _with_payload_bytes(png_bytes, svg_bytes, payload_bytes)
    token = b64url_encode(payload_bytes)
    attrs = _carrier_attrs(payload, token)
    alt = _html.escape(_alt_text(payload), quote=True)
    kind = payload.get("kind") if payload.get("kind") in ("inline", "display") else "display"
    display = kind == "display"
    style = _css_style(payload, display=display)

    image_tag = None
    if png_bytes is not None:
        b64 = base64.b64encode(png_bytes).decode("ascii")
        image_tag = '<img src="data:image/png;base64,%s" alt="%s"%s />' % (
            b64, alt, (' style="%s"' % style) if style else "")
    elif svg_bytes is not None:
        b64 = base64.b64encode(svg_bytes).decode("ascii")
        image_tag = '<img src="data:image/svg+xml;base64,%s" alt="%s"%s />' % (
            b64, alt, (' style="%s"' % style) if style else "")

    if display:
        inner = image_tag if image_tag is not None else _html.escape(_alt_text(payload))
        frag = ('<div class="formularly-equation formularly-equation-display" '
                'style="text-align:center" %s>%s</div>' % (attrs, inner))
        if image_tag is not None:
            # Mirror the carrier on the picture as well, for targets that unwrap blocks.
            frag = frag.replace("<img ", "<img " + attrs + " ", 1)
    else:
        if image_tag is not None:
            # Put the carrier attributes on the image itself for inline equations.
            frag = image_tag.replace(" />", " " + attrs + " />", 1)
        else:
            style_attr = (' style="%s"' % style) if style else ""
            frag = '<span class="formularly-equation" %s%s>%s</span>' % (
                attrs, style_attr, _html.escape(_alt_text(payload)))
    if include_script:
        frag += '<script type="application/json" %s="%s"></script>' % (PAYLOAD_ATTR, token)
    return frag


def build_html_document(payload: Dict[str, Any], payload_bytes: bytes, *,
                        png_bytes: Optional[bytes] = None,
                        svg_bytes: Optional[bytes] = None,
                        markers: bool = False,
                        include_script: bool = False) -> str:
    """Full HTML document around the carrier (optional CF_HTML fragment markers)."""
    if not isinstance(payload_bytes, (bytes, bytearray)):
        raise TypeError("payload_bytes must be bytes")
    token = b64url_encode(bytes(payload_bytes))
    fragment = build_html_fragment(payload, payload_bytes, png_bytes=png_bytes,
                                   svg_bytes=svg_bytes, include_script=include_script)
    body = ("%s\n%s\n%s" % (START_MARKER, fragment, END_MARKER)) if markers else fragment
    title = _html.escape(_alt_text(payload))
    return (
        "<!DOCTYPE html>\n"
        "<html>\n"
        "<!--[if gte mso 9]><xml><o:OfficeDocumentSettings xmlns:o=\"urn:schemas-microsoft-com:office:office\">"
        "<o:AllowPNG/></o:OfficeDocumentSettings></xml><![endif]-->\n"
        "<head>\n"
        "<meta http-equiv=\"Content-Type\" content=\"text/html; charset=utf-8\">\n"
        "<meta name=\"%s\" content=\"%s\">\n"
        "<title>%s</title>\n"
        "</head>\n"
        "<body>\n%s\n</body>\n"
        "</html>\n"
    ) % (META_NAME, token, title, body)


# ---------------------------------------------------------------------------
# CF_HTML (Windows "HTML Format")
# ---------------------------------------------------------------------------

def _cf_header(offsets: Tuple[int, int, int, int], source_url: Optional[str]) -> bytes:
    start_html, end_html, start_frag, end_frag = offsets
    lines = [
        "Version:0.9",
        "StartHTML:%010d" % start_html,
        "EndHTML:%010d" % end_html,
        "StartFragment:%010d" % start_frag,
        "EndFragment:%010d" % end_frag,
    ]
    if source_url:
        clean = re.sub(r"[\r\n]+", "", source_url)
        lines.append("SourceURL:" + clean)
    return ("\r\n".join(lines) + "\r\n").encode("utf-8")


def build_cf_html(html_doc: str, *, source_url: Optional[str] = None) -> bytes:
    """Wrap an HTML document in the Windows ``HTML Format`` header.

    Offsets are byte offsets into the UTF-8 stream and point at the
    ``StartFragment``/``EndFragment`` markers when present, otherwise at the
    whole document.
    """
    if not isinstance(html_doc, str):
        raise TypeError("html_doc must be text")
    body = html_doc.encode("utf-8")
    si = body.find(START_MARKER.encode("ascii"))
    ei = body.find(END_MARKER.encode("ascii"))
    if si >= 0 and ei > si:
        frag_start = si + len(START_MARKER)
        frag_end = ei
    else:
        frag_start = 0
        frag_end = len(body)
    html_start = body.find(b"<html")
    if html_start < 0:
        html_start = 0
    html_end = body.rfind(b"</html>")
    if html_end < 0:
        html_end = len(body)
    else:
        html_end = html_end + len(b"</html>")
    base = len(_cf_header((0, 0, 0, 0), source_url))
    header = _cf_header((base + html_start, base + html_end,
                         base + frag_start, base + frag_end), source_url)
    if len(header) != base:  # guards against a variable-width offset
        base = len(header)
        header = _cf_header((base + html_start, base + html_end,
                             base + frag_start, base + frag_end), source_url)
    return header + body


def _maybe_decode_utf16(raw: bytes) -> Optional[bytes]:
    if raw.startswith(b"\xff\xfe") or raw.startswith(b"\xfe\xff"):
        try:
            return raw.decode("utf-16").encode("utf-8")
        except UnicodeDecodeError:
            return None
    return None


def parse_cf_html(data: Any, *, fragment: bool = True) -> str:
    """Read the HTML out of a CF_HTML payload; plain HTML passes through."""
    if isinstance(data, (bytes, bytearray, memoryview)):
        raw = bytes(data)
    elif isinstance(data, str):
        raw = data.encode("utf-8")
    else:
        raise TypeError("CF_HTML data must be text or bytes")
    converted = _maybe_decode_utf16(raw)
    if converted is not None:
        raw = converted
    if raw.startswith(b"\xef\xbb\xbf"):
        raw = raw[3:]
    text = raw.decode("utf-8", "replace")
    if not text.lstrip().startswith("Version:") or "StartHTML:" not in text[:512]:
        return text
    fields: Dict[str, str] = {}
    pos = 0
    while pos < len(raw):
        newline = raw.find(b"\n", pos)
        if newline < 0:
            break
        line = raw[pos:newline].rstrip(b"\r")
        if b":" not in line:
            break
        name_b, _, value_b = line.partition(b":")
        name = name_b.decode("ascii", "replace").strip()
        value = value_b.decode("ascii", "replace").strip()
        if name not in ("Version", "StartHTML", "EndHTML", "StartFragment", "EndFragment",
                        "SourceURL", "StartSelection", "EndSelection"):
            break
        fields[name] = value
        pos = newline + 1
        if len(fields) > 12:
            break

    def _num(name: str) -> Optional[int]:
        try:
            return int(fields[name])
        except (KeyError, ValueError):
            return None

    start_frag, end_frag = _num("StartFragment"), _num("EndFragment")
    start_html, end_html = _num("StartHTML"), _num("EndHTML")
    chunk: Optional[bytes] = None
    if fragment and start_frag is not None and end_frag is not None \
            and 0 <= start_frag <= end_frag <= len(raw):
        chunk = raw[start_frag:end_frag]
    elif start_html is not None and end_html is not None \
            and 0 <= start_html <= end_html <= len(raw):
        chunk = raw[start_html:end_html]
    if chunk is None:
        chunk = raw[pos:]
    out = chunk.decode("utf-8-sig", "replace")
    if fragment:
        out = out.replace(START_MARKER, "").replace(END_MARKER, "")
    return out


# ---------------------------------------------------------------------------
# HTML extraction
# ---------------------------------------------------------------------------

@dataclass
class HtmlExtraction:
    payload_bytes: Optional[bytes] = None
    source: Optional[str] = None
    candidates: List[str] = field(default_factory=list)
    legacy: Optional[str] = None


def _looks_like_payload(raw: bytes) -> bool:
    stripped = raw.lstrip()
    if not stripped.startswith(b"{"):
        return False
    try:
        obj = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return False
    if not isinstance(obj, dict):
        return False
    return "ast" in obj or obj.get("type") == "math" \
        or obj.get("format") in ("equation-editor", "formularly-equation")


def _decode_text_token(value: str) -> Optional[bytes]:
    text = (value or "").strip()
    if not text:
        return None
    if text.startswith("{"):
        raw = text.encode("utf-8")
        return raw if _looks_like_payload(raw) else None
    try:
        raw = b64url_decode(text)
    except ValueError:
        return None
    return raw if _looks_like_payload(raw) else None


def _parse_data_uri(uri: str) -> Optional[Tuple[str, bytes]]:
    text = (uri or "").strip()
    if not text.lower().startswith("data:"):
        return None
    body = text[5:]
    comma = body.find(",")
    if comma < 0:
        return None
    meta = body[:comma].lower()
    data = body[comma + 1:]
    mime = meta.split(";", 1)[0] or "text/plain"
    try:
        if ";base64" in meta:
            raw = base64.b64decode("".join(data.split()), validate=False)
        else:
            raw = unquote_to_bytes(data)
    except Exception:  # noqa: BLE001 - malformed data URI
        return None
    return mime, raw


class _CarrierParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.items: List[Tuple[str, str]] = []
        self._capture: Optional[str] = None
        self._capture_kind: Optional[str] = None
        self._capture_attrs: Dict[str, str] = {}
        self._buffer: List[str] = []

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        amap = {str(k).lower(): (v or "") for k, v in attrs}
        for name in (PAYLOAD_ATTR, PAYLOAD_ATTR_ALT):
            if amap.get(name):
                self.items.append(("html-attr", amap[name]))
        if tag == "meta" and amap.get("name", "").lower() == META_NAME and amap.get("content"):
            self.items.append(("html-meta", amap["content"]))
        for attr_name in ("src", "href", "xlink:href", "data"):
            value = amap.get(attr_name)
            if value and value.lower().startswith("data:image/"):
                self.items.append(("data-uri", value))
        if tag == "script":
            looks_like_carrier = bool(amap.get(PAYLOAD_ATTR)) or (
                "json" in amap.get("type", "").lower()
                and "formularly" in (amap.get("id", "") + " " + amap.get("class", "")).lower()
            )
            if looks_like_carrier:
                self._capture = "script"
                self._capture_kind = "html-script"
                self._buffer = []
        if tag == "annotation" and "formularly-equation" in amap.get("encoding", "").lower():
            self._capture = "annotation"
            self._capture_kind = "html-annotation"
            self._buffer = []

    def handle_data(self, data: str) -> None:
        if self._capture:
            self._buffer.append(data)

    def handle_endtag(self, tag: str) -> None:
        if self._capture == "script" and tag == "script":
            self.items.append((self._capture_kind or "html-script", "".join(self._buffer)))
            self._capture = None
            self._buffer = []
        elif self._capture == "annotation" and tag == "annotation":
            self.items.append((self._capture_kind or "html-annotation", "".join(self._buffer)))
            self._capture = None
            self._buffer = []

    def handle_comment(self, data: str) -> None:
        m = _COMMENT_CARRIER_RE.match(data or "")
        if m:
            self.items.append(("html-comment", m.group(1)))


def extract_html(html_text: Any) -> HtmlExtraction:
    """Find a Formularly payload in HTML attributes, scripts, metadata or pictures."""
    if isinstance(html_text, (bytes, bytearray, memoryview)):
        html_text = parse_cf_html(bytes(html_text))
    if not isinstance(html_text, str):
        raise TypeError("HTML must be text or bytes")
    text = parse_cf_html(html_text) if "StartHTML:" in html_text[:512] else html_text
    parser = _CarrierParser()
    try:
        parser.feed(text)
        parser.close()
    except Exception:  # noqa: BLE001 - malformed HTML still yields what was parsed
        pass
    result = HtmlExtraction()
    candidates: List[Tuple[str, bytes]] = []
    for kind, value in parser.items:
        if kind == "data-uri":
            parsed = _parse_data_uri(value)
            if parsed is None:
                continue
            mime, raw = parsed
            if mime == "image/png":
                data = pngmeta.extract_png_payload(raw)
                if data is not None:
                    candidates.append(("html-png", data))
            elif mime == "image/svg+xml":
                try:
                    data = svgmeta.extract_svg_payload(raw)
                except svgmeta.SvgFormatError:
                    data = None
                if data is not None:
                    candidates.append(("html-svg", data))
            continue
        data = _decode_text_token(value)
        if data is not None:
            candidates.append((kind, data))
    for match in _SVG_BLOCK_RE.finditer(text):
        try:
            data = svgmeta.extract_svg_payload(match.group(0))
        except svgmeta.SvgFormatError:
            data = None
        if data is not None:
            candidates.append(("html-inline-svg", data))
    result.candidates = [kind for kind, _ in candidates]
    if candidates:
        result.source, result.payload_bytes = candidates[0]
    lower = text.lower()
    if re.search(r"<\s*math[\s>]", lower):
        result.legacy = "mathml"
    elif "msequation" in lower or "omath" in lower or "urn:schemas-microsoft-com:office:math" in lower:
        result.legacy = "omml"
    return result


def extract_html_payload(html_text: Any) -> Optional[bytes]:
    return extract_html(html_text).payload_bytes
