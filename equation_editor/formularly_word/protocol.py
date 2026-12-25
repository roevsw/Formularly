"""Wire contract between the Word automation hosts and the Formularly service.

Requests are JSON objects posted to the local Formularly server.  Responses use
a compact ``key=value`` manifest (one ``key=value`` per line, UTF-8, values on
a single line) because that parses identically in Word VBA on Windows and macOS,
in C# and in Python, without an XML or JSON library.  Binary pictures and XML
parts are written to files in a per-request session directory and referenced by
absolute path in the manifest; the same text is also available as JSON from the
Python API.

Actions
-------
``insert-inline``      render, embed and stage files for an inline picture
``insert-display``     the same for a centred display paragraph
``insert-numbered``    the same with centre/right tab stops and a SEQ field
``resolve-selection``  recover the payload of the selected picture
``to-omml``            produce native Word equation XML for an explicit convert
``stage`` / ``take``   hand a payload from the editor panel to the Word host
``health``             service identification
"""
from __future__ import annotations

from typing import Any, Dict, Iterable, Mapping, Optional

from . import payload as P

PROTOCOL = "formularly-word/1"
MANIFEST_HEADER = PROTOCOL

SERVICE_DEFAULT = "http://127.0.0.1:8000"

# Stable link understood by the installed application: it names the equation
# id, revision and opening mode without carrying a one-time token.
EQUATION_LINK_PREFIX = "formularly://equation/"
OPEN_MODES = ("panel", "window")

# Native endpoints used by the macOS hooks. `ole_sessions` creates a private
# editing session from the equation payload; `handoff_session` returns the
# bearer token the session endpoint requires.
OLE_SESSIONS_PATH = "/api/ole/sessions"
HANDOFF_SESSION_PATH = "/api/handoff/session"
AUTOMATION_PREFIX = "/api/automation/"

# macOS folders and generated file names for the Office hooks.
MAC_SCRIPT_FOLDERS: Dict[str, Dict[str, str]] = {
    "word": {"bundle": "com.microsoft.Word", "script": "FormularlyWord.applescript"},
    "powerpoint": {"bundle": "com.microsoft.Powerpoint", "script": "FormularlyPowerPoint.applescript"},
}
CLIPBOARD_HELPER = "FormularlyClipboard.js"
PASTEBOARD_TYPE = "org.formularly.equation"
PASTEBOARD_PNG = "public.png"
PASTEBOARD_SVG = "public.svg-image"


def equation_url(eq_id: str, rev: Optional[int] = None, mode: str = "panel", doc: Optional[str] = None) -> str:
    from urllib.parse import quote
    value = str(eq_id or "").strip()
    if not value:
        raise ProtocolError("an equation id is required")
    query = []
    if doc:
        query.append("doc=" + quote(str(doc), safe=""))
    if rev is not None and int(rev) > 0:
        query.append(f"rev={int(rev)}")
    chosen = str(mode or "panel").strip().lower()
    if chosen not in OPEN_MODES:
        chosen = "panel"
    query.append("mode=" + quote(chosen, safe=""))
    return EQUATION_LINK_PREFIX + quote(value, safe="") + "?" + "&".join(query)

ENDPOINTS: Dict[str, str] = {
    "health": "/api/automation/health",
    "prepare": "/api/automation/prepare",
    "resolve": "/api/automation/resolve-selection",
    "to_omml": "/api/automation/to-omml",
    "stage": "/api/automation/stage",
    "take": "/api/automation/take",
}

PREPARE_ACTIONS = ("insert-inline", "insert-display", "insert-numbered")
ALL_ACTIONS = PREPARE_ACTIONS + ("resolve-selection", "to-omml", "stage", "take", "health")

# Document variables (Word ``Document.Variables``) used by the VBA and VSTO hosts.
DOC_VARIABLES: Dict[str, str] = {
    "service": "Formularly.ServiceUrl",
    "open_mode": "Formularly.OpenMode",       # "panel" | "window"
    "last_id": "Formularly.LastEquationId",
    "font_size": "Formularly.FontSize",
    "color": "Formularly.Color",
}

DEFAULT_OPEN_MODE = "panel"

# Ribbon callback names shared by the generated VBA module and the VSTO source.
VBA_CALLBACKS = (
    "FormularlyInsertInline",
    "FormularlyInsertDisplay",
    "FormularlyInsertNumbered",
    "FormularlyEditSelected",
    "FormularlyReplaceSelected",
    "FormularlyPasteEquation",
    "FormularlyConvertToWordEquation",
    "FormularlyFormatAll",
    "FormularlyRenumber",
    "FormularlyOpenEditor",
)

VSTO_CALLBACKS = (
    "OnInsertInline",
    "OnInsertDisplay",
    "OnInsertNumbered",
    "OnEditSelected",
    "OnReplaceSelected",
    "OnConvertToWordEquation",
    "OnFormatAll",
    "OnRenumber",
    "OnTogglePane",
)

# Keyboard shortcuts installed by the Word template; the macOS hook sends the
# same combinations through System Events after staging a payload.
SHORTCUTS: Dict[str, Dict[str, Any]] = {
    "insert_inline": {"label": "Option+Command+I", "vba_keys": ("wdKeyOption", "wdKeyCommand", "wdKeyI"), "key": "i", "modifiers": ("option down", "command down")},
    "insert_display": {"label": "Option+Command+D", "vba_keys": ("wdKeyOption", "wdKeyCommand", "wdKeyD"), "key": "d", "modifiers": ("option down", "command down")},
    "insert_numbered": {"label": "Option+Command+N", "vba_keys": ("wdKeyOption", "wdKeyCommand", "wdKeyN"), "key": "n", "modifiers": ("option down", "command down")},
    "edit_selected": {"label": "Option+Command+E", "vba_keys": ("wdKeyOption", "wdKeyCommand", "wdKeyE"), "key": "e", "modifiers": ("option down", "command down")},
    "replace_selected": {"label": "Option+Command+R", "vba_keys": ("wdKeyOption", "wdKeyCommand", "wdKeyR"), "key": "r", "modifiers": ("option down", "command down")},
}

MANIFEST_FIELDS = (
    "protocol", "ok", "action", "id", "rev", "inline", "display", "numbered",
    "alt_text", "meta_xml", "svg", "png", "payload_json", "flatopc",
    "omml", "session_dir", "width_pt", "height_pt", "baseline_pt",
    "position_half_points", "width_emu", "height_emu", "error",
)


class ProtocolError(ValueError):
    """Raised for malformed manifests or requests."""


def one_line(value: Any) -> str:
    """Flatten a value to one line without disturbing spaces in file paths."""
    text = "" if value is None else str(value)
    return text.replace("\r\n", " ").replace("\r", " ").replace("\n", " ").strip()


def encode_manifest(fields: Mapping[str, Any]) -> str:
    lines = [MANIFEST_HEADER]
    ordered: Iterable[str] = [k for k in MANIFEST_FIELDS if k in fields]
    extra = sorted(k for k in fields if k not in MANIFEST_FIELDS)
    for key in list(ordered) + extra:
        value = fields[key]
        if value is None:
            continue
        if isinstance(value, bool):
            value = "1" if value else "0"
        lines.append(f"{key}={one_line(value)}")
    return "\n".join(lines) + "\n"


def parse_manifest(text: Any) -> Dict[str, str]:
    if isinstance(text, (bytes, bytearray)):
        text = bytes(text).decode("utf-8", "replace")
    if not isinstance(text, str):
        raise ProtocolError("manifest must be text")
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    if not lines or lines[0].strip() != MANIFEST_HEADER:
        raise ProtocolError("manifest header is missing or has the wrong version")
    out: Dict[str, str] = {"protocol": MANIFEST_HEADER}
    for line in lines[1:]:
        if not line.strip():
            continue
        if "=" not in line:
            raise ProtocolError(f"manifest line is not key=value: {line[:60]!r}")
        key, _, value = line.partition("=")
        out[key.strip()] = value.strip()
    return out


def manifest_bool(fields: Mapping[str, Any], key: str, default: bool = False) -> bool:
    value = fields.get(key)
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in ("1", "true", "yes")


def endpoint_url(base: str, name: str) -> str:
    if name not in ENDPOINTS:
        raise ProtocolError(f"unknown endpoint {name!r}")
    return str(base).rstrip("/") + ENDPOINTS[name]


def prepare_request(
    action: str,
    payload: P.EquationPayload,
    *,
    numbered: Optional[bool] = None,
    host: str = "word",
    font_size_pt: Optional[float] = None,
    color: Optional[str] = None,
    dpi: Optional[int] = None,
    alt_text: Optional[str] = None,
    include_flatopc: bool = True,
    response_format: str = "manifest",
) -> Dict[str, Any]:
    if action not in PREPARE_ACTIONS:
        raise ProtocolError(f"not a prepare action: {action!r}")
    options: Dict[str, Any] = {"host": host, "response_format": response_format}
    if numbered is not None:
        options["numbered"] = bool(numbered)
    if font_size_pt is not None:
        options["font_size_pt"] = float(font_size_pt)
    if color is not None:
        options["color"] = str(color)
    if dpi is not None:
        options["dpi"] = int(dpi)
    if alt_text is not None:
        options["alt_text"] = str(alt_text)
    return {
        "protocol": PROTOCOL,
        "action": action,
        "payload": payload.to_dict(),
        "options": options,
        "include_flatopc": bool(include_flatopc),
    }


def resolve_request(
    *,
    alt_text: Optional[str] = None,
    custom_xml: Optional[str] = None,
    word_openxml: Optional[str] = None,
    eq_id: Optional[str] = None,
) -> Dict[str, Any]:
    return {
        "protocol": PROTOCOL,
        "action": "resolve-selection",
        "alt_text": alt_text or "",
        "custom_xml": custom_xml or "",
        "word_openxml": word_openxml or "",
        "eq_id": eq_id or "",
    }


def to_omml_request(payload: P.EquationPayload, *, display: Optional[bool] = None) -> Dict[str, Any]:
    return {
        "protocol": PROTOCOL,
        "action": "to-omml",
        "payload": payload.to_dict(),
        "display": payload.display if display is None else bool(display),
    }


def stage_request(payload: P.EquationPayload, *, host: str = "word", slot: str = "default") -> Dict[str, Any]:
    return {"protocol": PROTOCOL, "action": "stage", "host": host, "slot": slot, "payload": payload.to_dict()}


def take_request(*, host: str = "word", slot: str = "default") -> Dict[str, Any]:
    return {"protocol": PROTOCOL, "action": "take", "host": host, "slot": slot}


def request_action(body: Mapping[str, Any]) -> str:
    action = str(body.get("action") or "")
    if action not in ALL_ACTIONS:
        raise ProtocolError(f"unknown action {action!r}")
    return action
