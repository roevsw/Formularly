"""Clipboard flavour names and platform clipboard mappings.

Canonical flavours are MIME types.  Windows, macOS and X11 each name the same
data differently; the helpers here convert a ``{flavour: bytes}`` map to and
from those platform names so an application can talk to the system clipboard
without handling the naming rules itself.
"""
from __future__ import annotations

from typing import Any, Dict, Mapping

MIME_JSON = "application/x-formularly-equation+json"
MIME_EDITOR_JSON = "application/x-equation-editor+json"
MIME_HTML = "text/html"
MIME_RTF = "text/rtf"
MIME_PNG = "image/png"
MIME_SVG = "image/svg+xml"
MIME_PLAIN = "text/plain"
MIME_LATEX = "application/x-latex"
MIME_DRAG = "application/x-formularly-drag+json"
MIME_MATHML = "application/mathml+xml"
MIME_OMML = "application/x-omml"

# Order in which incoming flavours are tried.  Lossless first, then pictures
# that carry the payload, then text fallbacks.
PRIORITY = (
    MIME_JSON,
    MIME_DRAG,
    MIME_HTML,
    MIME_RTF,
    MIME_SVG,
    MIME_PNG,
    MIME_EDITOR_JSON,
    MIME_OMML,
    MIME_MATHML,
    MIME_LATEX,
    MIME_PLAIN,
)

WINDOWS_FORMAT_NAMES = {
    MIME_JSON: "Formularly Equation",
    MIME_EDITOR_JSON: "application/x-equation-editor+json",
    MIME_HTML: "HTML Format",
    MIME_RTF: "Rich Text Format",
    MIME_PNG: "PNG",
    MIME_SVG: "image/svg+xml",
    MIME_PLAIN: "Unicode Text",
    MIME_LATEX: "application/x-latex",
    MIME_DRAG: "Formularly Drag",
    MIME_MATHML: "application/mathml+xml",
    MIME_OMML: "application/x-omml",
}

MAC_PASTEBOARD_TYPES = {
    MIME_JSON: "org.formularly.equation",
    MIME_EDITOR_JSON: "application/x-equation-editor+json",
    MIME_HTML: "public.html",
    MIME_RTF: "public.rtf",
    MIME_PNG: "public.png",
    MIME_SVG: "public.svg-image",
    MIME_PLAIN: "public.utf8-plain-text",
    MIME_LATEX: "org.formularly.latex",
    MIME_DRAG: "org.formularly.equation-drag",
    MIME_MATHML: "public.mathml",
}

# Aliases accepted from any platform.  Keys are lower-case, parameters already
# stripped; values are canonical MIME flavours.
_ALIASES = {
    "html format": MIME_HTML,
    "toolkit_html": MIME_HTML,
    "public.html": MIME_HTML,
    "rich text format": MIME_RTF,
    "application/rtf": MIME_RTF,
    "public.rtf": MIME_RTF,
    "formularly equation": MIME_JSON,
    "org.formularly.equation": MIME_JSON,
    "application/x-formularly-equation": MIME_JSON,
    "application/x-formularly-equation+json": MIME_JSON,
    "public.png": MIME_PNG,
    "public.svg-image": MIME_SVG,
    "public.svg": MIME_SVG,
    "public.utf8-plain-text": MIME_PLAIN,
    "public.plain-text": MIME_PLAIN,
    "utf8_string": MIME_PLAIN,
    "string": MIME_PLAIN,
    "cf_unicode_text": MIME_PLAIN,
    "unicode text": MIME_PLAIN,
    "formularly drag": MIME_DRAG,
    "org.formularly.equation-drag": MIME_DRAG,
    "public.mathml": MIME_MATHML,
    "org.formularly.latex": MIME_LATEX,
    "application/x-formularly-latex": MIME_LATEX,
}

# Names whose bytes are UTF-16LE text (Windows "Unicode Text").
_UTF16_NAMES = {"unicode text", "cf_unicode_text"}


def normalise_flavour_name(name: str) -> str:
    """Canonical MIME flavour for a platform name, or a cleaned lower-case name."""
    if not isinstance(name, str):
        name = str(name)
    base = name.split(";", 1)[0].strip().lower()
    if not base:
        return ""
    if base in _ALIASES:
        return _ALIASES[base]
    # Windows names are matched case-insensitively through the same table.
    for canonical, platform_name in WINDOWS_FORMAT_NAMES.items():
        if base == platform_name.lower():
            return canonical
    for canonical, platform_name in MAC_PASTEBOARD_TYPES.items():
        if base == platform_name.lower():
            return canonical
    return base


def is_utf16_name(name: str) -> bool:
    return isinstance(name, str) and name.split(";", 1)[0].strip().lower() in _UTF16_NAMES


def flavour_rank(name: str) -> int:
    canonical = normalise_flavour_name(name)
    try:
        return PRIORITY.index(canonical)
    except ValueError:
        return len(PRIORITY)


def sort_flavours(flavours: Mapping[str, Any]) -> Dict[str, Any]:
    return {key: flavours[key] for key in sorted(flavours, key=lambda k: (flavour_rank(k), k))}


# ---------------------------------------------------------------------------
# Windows
# ---------------------------------------------------------------------------

def to_windows_clipboard(flavours: Mapping[str, Any], *, ensure_cf_html: bool = True) -> Dict[str, bytes]:
    """Rename canonical flavours to Windows clipboard format names.

    ``text/plain`` becomes UTF-16LE ``Unicode Text``; ``text/html`` becomes
    ``HTML Format`` wrapped in the CF_HTML header when needed.
    """
    from . import html_clip  # local import keeps module load order simple

    out: Dict[str, bytes] = {}
    for name, value in flavours.items():
        canonical = normalise_flavour_name(name)
        data = value.encode("utf-8") if isinstance(value, str) else bytes(value)
        win_name = WINDOWS_FORMAT_NAMES.get(canonical, name)
        if canonical == MIME_PLAIN:
            text = data.decode("utf-8", "replace")
            data = text.encode("utf-16-le") + b"\x00\x00"
        elif canonical == MIME_HTML and ensure_cf_html:
            if not data.lstrip().startswith(b"Version:"):
                data = html_clip.build_cf_html(data.decode("utf-8", "replace"))
        out[win_name] = data
    return out


def from_windows_clipboard(formats: Mapping[str, Any]) -> Dict[str, bytes]:
    """Convert Windows clipboard format names back to canonical MIME flavours."""
    out: Dict[str, bytes] = {}
    for name, value in formats.items():
        data = value.encode("utf-8") if isinstance(value, str) else bytes(value)
        if is_utf16_name(name):
            if isinstance(value, str):
                data = value.encode("utf-8")
            else:
                raw = data
                if raw.startswith(b"\xff\xfe"):
                    raw = raw[2:]
                if len(raw) % 2:
                    raw = raw[:-1]
                text = raw.decode("utf-16-le", "replace").rstrip("\x00")
                data = text.encode("utf-8")
            canonical = MIME_PLAIN
        else:
            canonical = normalise_flavour_name(name)
        out.setdefault(canonical, data)
    return out


# ---------------------------------------------------------------------------
# macOS
# ---------------------------------------------------------------------------

def to_macos_pasteboard(flavours: Mapping[str, Any]) -> Dict[str, bytes]:
    out: Dict[str, bytes] = {}
    for name, value in flavours.items():
        canonical = normalise_flavour_name(name)
        data = value.encode("utf-8") if isinstance(value, str) else bytes(value)
        out[MAC_PASTEBOARD_TYPES.get(canonical, name)] = data
    return out


def from_macos_pasteboard(types: Mapping[str, Any]) -> Dict[str, bytes]:
    out: Dict[str, bytes] = {}
    for name, value in types.items():
        canonical = normalise_flavour_name(name)
        data = value.encode("utf-8") if isinstance(value, str) else bytes(value)
        out.setdefault(canonical, data)
    return out


# ---------------------------------------------------------------------------
# Linux / X11 and the web
# ---------------------------------------------------------------------------

def to_linux_targets(flavours: Mapping[str, Any], *, legacy_text: bool = True) -> Dict[str, bytes]:
    out: Dict[str, bytes] = {}
    for name, value in flavours.items():
        canonical = normalise_flavour_name(name)
        data = value.encode("utf-8") if isinstance(value, str) else bytes(value)
        out[canonical] = data
    if legacy_text and MIME_PLAIN in out and "UTF8_STRING" not in out:
        out["UTF8_STRING"] = out[MIME_PLAIN]
    return out


def from_linux_targets(targets: Mapping[str, Any]) -> Dict[str, bytes]:
    out: Dict[str, bytes] = {}
    for name, value in targets.items():
        canonical = normalise_flavour_name(name)
        data = value.encode("utf-8") if isinstance(value, str) else bytes(value)
        out.setdefault(canonical, data)
    return out


def to_web_datatransfer(flavours: Mapping[str, Any]) -> Dict[str, bytes]:
    from . import html_clip

    out: Dict[str, bytes] = {}
    for name, value in flavours.items():
        canonical = normalise_flavour_name(name)
        data = value.encode("utf-8") if isinstance(value, str) else bytes(value)
        if canonical == MIME_HTML and data.lstrip().startswith(b"Version:"):
            data = html_clip.parse_cf_html(data, fragment=False).encode("utf-8")
        out[canonical] = data
    return out


def to_platform(flavours: Mapping[str, Any], system: str = "web", **kwargs: Any) -> Dict[str, bytes]:
    """Dispatch on ``system``: windows, macos, linux/x11 or web/browser."""
    system = (system or "web").lower()
    if system == "windows" or system == "win32":
        return to_windows_clipboard(flavours, **kwargs)
    if system == "macos" or system == "darwin" or system == "mac":
        return to_macos_pasteboard(flavours)
    if system in ("linux", "x11", "wayland"):
        return to_linux_targets(flavours, **kwargs)
    if system in ("web", "browser", "html5"):
        return to_web_datatransfer(flavours)
    raise ValueError("unknown clipboard system %r" % (system,))


def from_platform(formats: Mapping[str, Any], system: str = "web") -> Dict[str, bytes]:
    system = (system or "web").lower()
    if system == "windows" or system == "win32":
        return from_windows_clipboard(formats)
    if system == "macos" or system == "darwin" or system == "mac":
        return from_macos_pasteboard(formats)
    if system in ("linux", "x11", "wayland"):
        return from_linux_targets(formats)
    if system in ("web", "browser", "html5"):
        out: Dict[str, bytes] = {}
        for name, value in formats.items():
            canonical = normalise_flavour_name(name)
            data = value.encode("utf-8") if isinstance(value, str) else bytes(value)
            out.setdefault(canonical, data)
        return out
    raise ValueError("unknown clipboard system %r" % (system,))
