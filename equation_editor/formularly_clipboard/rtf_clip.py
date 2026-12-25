"""RTF clipboard flavour for Formularly equations.

The equation travels twice: as a picture (``\\pict\\pngblip`` whose PNG carries
the payload in its text metadata) and in an ignorable RTF destination
``{\\*\\formularly <base64url>}``.  RTF readers that do not know the destination
show the picture; Formularly reads the destination first and falls back to the
picture metadata.  Picture goals are in twips (1 pt = 20 twips).
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

from . import pngmeta
from .payload import b64url_decode, b64url_encode

DESTINATION = "formularly"
_TWIPS_PER_PT = 20.0
_CONTROL_WORD_RE = re.compile(r"\\([a-zA-Z]+)(-?\d+)? ?")
_HEX_RE = re.compile(r"[0-9a-fA-F]+")


def rtf_escape_text(text: str) -> str:
    """Escape plain text for an RTF document (Unicode through ``\\uN?``)."""
    out: List[str] = []
    for ch in str(text):
        code = ord(ch)
        if ch in "\\{}":
            out.append("\\" + ch)
        elif ch == "\n":
            out.append("\\line ")
        elif ch == "\r":
            continue
        elif ch == "\t":
            out.append("\\tab ")
        elif 32 <= code < 127:
            out.append(ch)
        elif code <= 0xFFFF:
            out.append("\\u%d?" % (code if code < 32768 else code - 65536))
        else:
            cp = code - 0x10000
            hi = 0xD800 + (cp >> 10)
            lo = 0xDC00 + (cp & 0x3FF)
            out.append("\\u%d?" % (hi - 65536))
            out.append("\\u%d?" % (lo - 65536))
    return "".join(out)


def _wrap_token(token: str, width: int = 120) -> str:
    lines = [token[i:i + width] for i in range(0, len(token), width)] or [""]
    return "\r\n".join(lines)


def _ensure_png_payload(png_bytes: Optional[bytes], payload_bytes: bytes) -> Optional[bytes]:
    if png_bytes is None:
        return None
    if pngmeta.extract_png_payload(png_bytes) is None:
        try:
            return pngmeta.attach_png_payload(png_bytes, payload_bytes)
        except pngmeta.PngFormatError:
            return None
    return png_bytes


def build_rtf(payload: Dict[str, Any], payload_bytes: bytes, *,
              png_bytes: Optional[bytes] = None) -> bytes:
    """Build an RTF document showing the equation and carrying its payload."""
    if not isinstance(payload_bytes, (bytes, bytearray)):
        raise TypeError("payload_bytes must be bytes")
    payload_bytes = bytes(payload_bytes)
    token = b64url_encode(payload_bytes)
    kind = payload.get("kind") if payload.get("kind") in ("inline", "display") else "display"
    size = payload.get("size") if isinstance(payload.get("size"), dict) else None
    metadata = payload.get("metadata") if isinstance(payload.get("metadata"), dict) else {}
    alt = metadata.get("description") or metadata.get("title") or payload.get("latex") or "Equation"

    png_bytes = _ensure_png_payload(png_bytes, payload_bytes)
    parts = [
        r"{\rtf1\ansi\ansicpg1252\deff0\uc1",
        r"{\fonttbl{\f0\fnil\fcharset0 Cambria Math;}}",
        "{\\*\\%s %s}" % (DESTINATION, _wrap_token(token)),
    ]
    para = r"\pard\plain" + (r"\qc" if kind == "display" else "")
    if png_bytes is not None:
        try:
            png_w, png_h = pngmeta.png_dimensions(png_bytes)
        except pngmeta.PngFormatError:
            png_w, png_h = 0, 0
        if size:
            goal_w = int(round(float(size.get("width", 0)) * _TWIPS_PER_PT))
            goal_h = int(round(float(size.get("height", 0)) * _TWIPS_PER_PT))
        else:
            goal_w = int(round(png_w * 15))  # 96 dpi -> twips
            goal_h = int(round(png_h * 15))
        hexs = png_bytes.hex()
        lines = [hexs[i:i + 120] for i in range(0, len(hexs), 120)]
        pict_head = r"{\pict\pngblip\picw%d\pich%d\picwgoal%d\pichgoal%d" % (
            png_w, png_h, goal_w, goal_h)
        parts.append(para + " " + pict_head + "\r\n" + "\r\n".join(lines) + "}")
    else:
        parts.append(para + " " + rtf_escape_text(str(alt)))
    parts.append("}")
    return ("\r\n".join(parts) + "\r\n").encode("ascii")


# ---------------------------------------------------------------------------
# Parsing
# ---------------------------------------------------------------------------

def _decode_rtf_bytes(data: Any) -> str:
    if isinstance(data, str):
        return data
    if isinstance(data, (bytes, bytearray, memoryview)):
        raw = bytes(data)
        if raw.startswith(b"\xff\xfe") or raw.startswith(b"\xfe\xff"):
            return raw.decode("utf-16", "replace")
        try:
            return raw.decode("utf-8")
        except UnicodeDecodeError:
            return raw.decode("latin-1")
    raise TypeError("RTF data must be text or bytes")


def _skip_control(text: str, i: int) -> int:
    """Advance past a backslash escape/control word starting at ``i``."""
    n = len(text)
    if i + 1 >= n:
        return n
    nxt = text[i + 1]
    if nxt in "\\{}":
        return i + 2
    if nxt == "'":
        return min(n, i + 4)
    if nxt in "\r\n":
        j = i + 2
        if nxt == "\r" and j < n and text[j] == "\n":
            j += 1
        return j
    if nxt.isalpha():
        j = i + 2
        while j < n and text[j].isalpha():
            j += 1
        if j < n and text[j] == "-":
            j += 1
        while j < n and text[j].isdigit():
            j += 1
        if j < n and text[j] == " ":
            j += 1
        return j
    return i + 2


def _group_end(text: str, start: int) -> int:
    """Index of the ``}`` closing the group that opens at ``start`` (or -1)."""
    depth = 0
    i = start
    n = len(text)
    while i < n:
        ch = text[i]
        if ch == "\\":
            i = _skip_control(text, i)
            continue
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return i
        i += 1
    return -1


def _group_spans(text: str) -> List[Tuple[int, int]]:
    """All ``{...}`` spans, innermost last, using escape-aware scanning."""
    spans: List[Tuple[int, int]] = []
    stack: List[int] = []
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch == "\\":
            i = _skip_control(text, i)
            continue
        if ch == "{":
            stack.append(i)
        elif ch == "}":
            if stack:
                start = stack.pop()
                spans.append((start, i))
        i += 1
    return spans


def _destination_groups(text: str, name: str) -> List[str]:
    """Contents (after the control word) of every ``{\\*\\name ...}`` group."""
    out: List[str] = []
    pattern = re.compile(r"\{\\\*?\\" + re.escape(name) + r"(?![a-zA-Z])\s*")
    for match in pattern.finditer(text):
        end = _group_end(text, match.start())
        if end < 0:
            continue
        out.append(text[match.end():end])
    return out


def _decode_token_text(content: str) -> Optional[bytes]:
    token = "".join(content.split())
    if not token:
        return None
    try:
        raw = b64url_decode(token)
    except ValueError:
        return None
    return raw if raw.lstrip().startswith(b"{") else None


def _pict_bytes(rtf: str) -> Optional[bytes]:
    """Extract the first ``\\pict`` payload (PNG only) from an RTF stream."""
    for match in re.finditer(r"\\pict(?![a-zA-Z])", rtf):
        pos = match.start()
        enclosing = None
        for start, end in _group_spans(rtf):
            if start < pos < end and (enclosing is None or start > enclosing[0]):
                enclosing = (start, end)
        if enclosing is None:
            continue
        body = rtf[enclosing[0] + 1:enclosing[1]]
        if not re.search(r"\\pngblip(?![a-zA-Z])", body):
            continue
        # Remove nested destination groups (for example \blipuid) before hex.
        cleaned = re.sub(r"\{\\\*[^{}]*\}", " ", body)
        cleaned = re.sub(r"\\[a-zA-Z]+(-?\d+)? ?", " ", cleaned)
        cleaned = cleaned.replace("\\", " ")
        hexs = "".join(_HEX_RE.findall(cleaned))
        if len(hexs) % 2:
            hexs = hexs[:-1]
        if not hexs:
            continue
        try:
            return bytes.fromhex(hexs)
        except ValueError:
            continue
    return None


@dataclass
class RtfExtraction:
    payload_bytes: Optional[bytes] = None
    source: Optional[str] = None
    pict_png: Optional[bytes] = None
    text: str = ""


def extract_rtf(rtf: Any) -> RtfExtraction:
    """Recover an equation payload from the destination or the picture."""
    text = _decode_rtf_bytes(rtf)
    result = RtfExtraction()
    for content in _destination_groups(text, DESTINATION):
        data = _decode_token_text(content)
        if data is not None:
            result.payload_bytes = data
            result.source = "rtf-destination"
            break
    png = _pict_bytes(text)
    if png is not None:
        result.pict_png = png
        if result.payload_bytes is None:
            data = pngmeta.extract_png_payload(png)
            if data is not None:
                result.payload_bytes = data
                result.source = "rtf-png"
    return result


def extract_rtf_payload(rtf: Any) -> Optional[bytes]:
    return extract_rtf(rtf).payload_bytes


def rtf_to_text(rtf: Any) -> str:
    """Plain text of an RTF stream, skipping destinations and pictures."""
    text = _decode_rtf_bytes(rtf)
    skip_names = {
        "fonttbl", "colortbl", "stylesheet", "info", "pict", "formularly", "listtable",
        "listoverridetable", "rsidtbl", "generator", "xmlnstbl", "themedata",
        "colorschememapping", "latentstyles", "datastoreitem", "object", "objdata",
    }
    out: List[str] = []
    stack: List[bool] = []
    ignorable = False
    uc = 1
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch == "{":
            stack.append(ignorable)
            j = i + 1
            if j < n and text[j] == "\\":
                if j + 1 < n and text[j + 1] == "*":
                    ignorable = True
                else:
                    m = re.match(r"\\([a-zA-Z]+)", text[j:])
                    if m and m.group(1).lower() in skip_names:
                        ignorable = True
            i += 1
            continue
        if ch == "}":
            if stack:
                ignorable = stack.pop()
            i += 1
            continue
        if ch == "\\":
            if i + 1 >= n:
                break
            nxt = text[i + 1]
            if nxt in "\\{}":
                if not ignorable:
                    out.append(nxt)
                i += 2
                continue
            if nxt == "'":
                hex2 = text[i + 2:i + 4]
                try:
                    byte = int(hex2, 16)
                except ValueError:
                    i += 2
                    continue
                if not ignorable:
                    out.append(bytes([byte]).decode("cp1252", "replace"))
                i += 4
                continue
            if nxt in "\r\n":
                i += 2
                if nxt == "\r" and i < n and text[i] == "\n":
                    i += 1
                continue
            m = _CONTROL_WORD_RE.match(text, i)
            if m:
                name = m.group(1)
                param = m.group(2)
                i = m.end()
                if name == "u" and param is not None:
                    code = int(param) & 0xFFFF
                    if 0xD800 <= code <= 0xDFFF and i < n:
                        pass
                    if not ignorable:
                        out.append(chr(code))
                    skipped = 0
                    while skipped < uc and i < n:
                        if text[i] == "\\":
                            i = _skip_control(text, i)
                        elif text[i] in "{}":
                            break
                        else:
                            i += 1
                        skipped += 1
                    continue
                if name in ("par", "line"):
                    if not ignorable:
                        out.append("\n")
                elif name == "tab":
                    if not ignorable:
                        out.append("\t")
                elif name == "uc":
                    try:
                        uc = int(param or "1")
                    except ValueError:
                        pass
                continue
            i += 2
            continue
        if ch not in "\r\n" and not ignorable:
            out.append(ch)
        i += 1
    text_out = "".join(out)
    try:
        return text_out.encode("utf-16", "surrogatepass").decode("utf-16")
    except UnicodeError:
        return text_out
