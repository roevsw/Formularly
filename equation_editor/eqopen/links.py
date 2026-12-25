"""Formularly equation links: ``formularly://`` URLs, web deep links and markers.

Every place a document can carry a clickable reference to an equation uses the
forms parsed here:

* ``formularly://open?token=<token>`` — signed one-time hand-off to the app;
* ``formularly://equation/<id>?doc=...&rev=...&mode=...`` — stable marker that
  the app resolves on the machine that holds the document;
* ``http(s)://<host>/<path>#open=<token>`` — browser fallback for Word and
  PowerPoint for the web, where custom URL schemes are not available;
* ``formularly:eq:<id>`` — compact marker stored in alt text or shape tags.

Parsing is deliberately strict: unknown query keys, duplicate parameters,
user-info in URLs, control characters and oversized links are rejected so a
malformed link can never be interpreted as a file path or script URL.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Dict, List, Optional
from urllib.parse import parse_qs, quote, unquote, urlsplit

from .tokens import (
    MAX_DOCUMENT_LENGTH,
    MODES,
    TOKEN_VERSION,
    TokenError,
    _validate_document,
    _validate_mode,
    _validate_rev,
    validate_equation_id,
)

SCHEME = "formularly"
MAX_URL_LENGTH = 4096
_LOOPBACK_HOSTS = {"localhost", "127.0.0.1", "::1", "0:0:0:0:0:0:0:1"}
_TOKEN_SYNTAX_RE = re.compile(r"^fq1\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+$")
_MARKER_RE = re.compile(r"formularly:(?:eq:|(?://)?equation/)([A-Za-z0-9][A-Za-z0-9_.:-]{0,63})")
_PROTOCOL_LINK_RE = re.compile(r"formularly:(?://)?[^\s\"'<>]+", re.IGNORECASE)
_WEB_LINK_RE = re.compile(r"https?://[^\s\"'<>]+[#?](?:open|token)=fq1\.[A-Za-z0-9_.-]+", re.IGNORECASE)
ALT_TEXT_PREFIX = "Formularly equation "
MARKER_PREFIX = "formularly:eq:"


@dataclass(frozen=True)
class OpenLink:
    kind: str                      # "protocol" | "web" | "id"
    action: str                    # "open" | "equation"
    url: str
    token: Optional[str] = None
    equation_id: Optional[str] = None
    document: Optional[str] = None
    rev: Optional[int] = None
    mode: Optional[str] = None
    web_base: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "kind": self.kind, "action": self.action, "url": self.url,
            "token": self.token, "equationId": self.equation_id,
            "document": self.document, "rev": self.rev, "mode": self.mode,
            "webBase": self.web_base,
        }


def build_protocol_url(token: str, *, action: str = "open") -> str:
    if action != "open":
        raise TokenError("invalid_field", "Only the 'open' protocol action is supported")
    compact = _check_token_syntax(token)
    return f"{SCHEME}://{action}?token={quote(compact, safe='')}"


def build_web_url(token: str, base: str = "http://127.0.0.1:8000") -> str:
    compact = _check_token_syntax(token)
    root = normalize_base(base)
    return f"{root}/#open={quote(compact, safe='')}"


def build_id_link(equation_id: str, *, document: Optional[str] = None,
                  rev: Optional[int] = None, mode: Optional[str] = None) -> str:
    eq_id = validate_equation_id(equation_id)
    doc = _validate_document(document)
    rev_v = _validate_rev(rev)
    mode_v = _validate_mode(mode) if mode is not None else None
    query = []
    if doc is not None:
        query.append("doc=" + quote(doc, safe=""))
    if rev_v is not None:
        query.append(f"rev={rev_v}")
    if mode_v is not None:
        query.append("mode=" + quote(mode_v, safe=""))
    suffix = ("?" + "&".join(query)) if query else ""
    return f"{SCHEME}://equation/{quote(eq_id, safe='')}{suffix}"


def normalize_base(base: str) -> str:
    if not isinstance(base, str):
        raise TokenError("invalid_field", "Base URL must be a string")
    raw = base.strip()
    if not raw:
        raise TokenError("invalid_field", "Base URL is empty")
    parts = urlsplit(raw)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        raise TokenError("invalid_field", "Base URL must be an absolute http(s) URL")
    if "@" in parts.netloc:
        raise TokenError("invalid_field", "Base URL must not contain credentials")
    if parts.query or parts.fragment:
        raise TokenError("invalid_field", "Base URL must not contain a query or fragment")
    return raw.rstrip("/")


def is_loopback_host(host: Optional[str]) -> bool:
    if not host:
        return False
    h = host.strip("[]").lower()
    return h in _LOOPBACK_HOSTS or h.endswith(".localhost")


def alt_text(equation_id: str) -> str:
    return ALT_TEXT_PREFIX + validate_equation_id(equation_id)


def marker(equation_id: str) -> str:
    return MARKER_PREFIX + validate_equation_id(equation_id)


def extract_equation_ids(text: str) -> List[str]:
    if not isinstance(text, str) or not text:
        return []
    seen: List[str] = []
    for match in _MARKER_RE.finditer(text):
        eq_id = match.group(1)
        try:
            validate_equation_id(eq_id)
        except TokenError:
            continue
        if eq_id not in seen:
            seen.append(eq_id)
    return seen


def extract_links(text: str) -> List[str]:
    """Return Formularly protocol links and web deep links found in ``text``."""
    if not isinstance(text, str) or not text:
        return []
    found: List[str] = []
    for match in _PROTOCOL_LINK_RE.finditer(text):
        link = match.group(0).rstrip(".,;:)]}")
        if link not in found:
            found.append(link)
    for match in _WEB_LINK_RE.finditer(text):
        link = match.group(0).rstrip(".,;:)]}")
        if link not in found:
            found.append(link)
    return found


def _check_token_syntax(token: Any) -> str:
    if not isinstance(token, str) or not _TOKEN_SYNTAX_RE.match(token):
        raise TokenError("malformed", "Token is not in the fq1.<payload>.<signature> form")
    return token


def _single_params(query: str, allowed: set[str]) -> Dict[str, str]:
    if not query:
        return {}
    parsed = parse_qs(query, keep_blank_values=True, strict_parsing=False)
    out: Dict[str, str] = {}
    for key, values in parsed.items():
        if key not in allowed:
            raise TokenError("invalid_field", f"Unexpected link parameter '{key}'")
        if len(values) != 1:
            raise TokenError("invalid_field", f"Duplicate link parameter '{key}'")
        out[key] = values[0]
    return out


def _parse_protocol(raw: str) -> OpenLink:
    rest = raw[len(SCHEME) + 1:]
    if rest.startswith("//"):
        rest = rest[2:]
    # Action is the first path segment, taken from the authority or the path
    # depending on whether the platform kept the double slash.
    if "/" in rest:
        head, tail = rest.split("/", 1)
    else:
        head, tail = rest, ""
    if "?" in head:
        head, query = head.split("?", 1)
    else:
        query = ""
    if "?" in tail:
        tail, extra_query = tail.split("?", 1)
        query = (query + "&" if query else "") + extra_query
    action = head.lower()
    if not action:
        raise TokenError("malformed", "Formularly link has no action")
    if action == "open":
        params = _single_params(query, {"token", "id", "doc", "rev", "mode"})
        if "token" in params:
            if any(k in params for k in ("id", "doc", "rev", "mode")):
                raise TokenError("invalid_field", "A token link must not carry id/doc/rev/mode")
            token = _check_token_syntax(unquote(params["token"]))
            return OpenLink(kind="protocol", action="open", url=raw, token=token)
        if "id" not in params:
            raise TokenError("malformed", "Formularly link needs a token or an id")
        eq_id = validate_equation_id(unquote(params["id"]))
        doc = _validate_document(unquote(params["doc"])) if "doc" in params else None
        rev = _parse_rev_param(params.get("rev"))
        mode = _parse_mode_param(params.get("mode"))
        return OpenLink(kind="id", action="open", url=raw, equation_id=eq_id,
                        document=doc, rev=rev, mode=mode)
    if action == "equation":
        segments = [seg for seg in tail.split("/") if seg]
        if len(segments) != 1:
            raise TokenError("malformed", "Equation link must name exactly one equation")
        eq_id = validate_equation_id(unquote(segments[0]))
        params = _single_params(query, {"doc", "rev", "mode"})
        doc = _validate_document(unquote(params["doc"])) if "doc" in params else None
        rev = _parse_rev_param(params.get("rev"))
        mode = _parse_mode_param(params.get("mode"))
        return OpenLink(kind="id", action="equation", url=raw, equation_id=eq_id,
                        document=doc, rev=rev, mode=mode)
    raise TokenError("invalid_field", f"Unknown formularly action '{action}'")


def _parse_rev_param(value: Optional[str]) -> Optional[int]:
    if value is None or value == "":
        return None
    try:
        rev = int(value, 10)
    except ValueError as exc:
        raise TokenError("invalid_field", "Revision must be an integer") from exc
    return _validate_rev(rev)


def _parse_mode_param(value: Optional[str]) -> Optional[str]:
    if value is None or value == "":
        return None
    return _validate_mode(value)


def _parse_web(raw: str, *, local_web: bool) -> OpenLink:
    parts = urlsplit(raw)
    if parts.scheme.lower() not in ("http", "https") or not parts.netloc:
        raise TokenError("unsupported_scheme", "Web link must be an absolute http(s) URL")
    if "@" in parts.netloc:
        raise TokenError("invalid_field", "Web link must not contain credentials")
    host = parts.hostname
    if local_web and not is_loopback_host(host):
        raise TokenError("invalid_field", "Deep link must point at the local Formularly service")
    token: Optional[str] = None
    if parts.fragment:
        frag = parts.fragment
        if frag.startswith("open=") or frag.startswith("token="):
            key, _, value = frag.partition("=")
            token = unquote(value)
        elif "open=" in frag or "token=" in frag:
            frag_params = parse_qs(frag, keep_blank_values=True)
            values = frag_params.get("open") or frag_params.get("token")
            if values:
                token = values[0]
    if token is None and parts.query:
        params = parse_qs(parts.query, keep_blank_values=True)
        values = params.get("open") or params.get("token")
        if values:
            if len(values) != 1:
                raise TokenError("invalid_field", "Duplicate open token in link")
            token = values[0]
    if token is None:
        raise TokenError("malformed", "Web link does not contain an open token")
    compact = _check_token_syntax(token)
    base = f"{parts.scheme}://{parts.netloc}{parts.path}".rstrip("/")
    return OpenLink(kind="web", action="open", url=raw, token=compact, web_base=base)


def parse_link(url: str, *, local_web: bool = False) -> OpenLink:
    """Parse a ``formularly://`` or web deep link. Does not verify the signature."""
    if not isinstance(url, str):
        raise TokenError("malformed", "Link must be a string")
    raw = url.strip()
    if not raw:
        raise TokenError("malformed", "Link is empty")
    if len(raw) > MAX_URL_LENGTH:
        raise TokenError("too_long", "Link is too long")
    if any(ord(ch) < 32 or ch == "\x7f" for ch in raw):
        raise TokenError("malformed", "Link contains control characters")
    lower = raw.lower()
    if lower.startswith(SCHEME + ":"):
        return _parse_protocol(raw)
    if lower.startswith("http://") or lower.startswith("https://"):
        return _parse_web(raw, local_web=local_web)
    raise TokenError("unsupported_scheme", "Only formularly:// and http(s) links are accepted")


def parse_token_or_link(value: str, *, local_web: bool = False) -> tuple[Optional[str], Optional[OpenLink]]:
    """Accept a bare compact token or a link; return ``(token, link)``."""
    if not isinstance(value, str):
        raise TokenError("malformed", "Expected a token or link string")
    raw = value.strip()
    if not raw:
        raise TokenError("malformed", "Empty token or link")
    if raw.startswith(TOKEN_VERSION + "."):
        return _check_token_syntax(raw), None
    link = parse_link(raw, local_web=local_web)
    return link.token, link
