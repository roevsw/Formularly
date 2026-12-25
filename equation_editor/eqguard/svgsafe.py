"""Static safety check for SVG pictures and extraction of embedded payloads.

Formularly draws its own SVG, so the guard can apply a strict policy: no
scripts, event handlers, foreign namespaces, external references, embedded
frames or animation elements, and no CSS that fetches resources.  Internal
``url(#id)`` and ``href="#id"`` references used by gradients, clips and symbol
definitions stay allowed.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import List, Optional, Tuple

from .canonical import PayloadVerdict, classify_bytes
from .errors import SvgError, XMLSecurityError
from .limits import PayloadLimits, SvgLimits, DEFAULT_LIMITS, xml_limits_for_svg
from .xmlsafe import local_name, namespace_of, walk_xml

SVG_NS = "http://www.w3.org/2000/svg"
XLINK_NS = "http://www.w3.org/1999/xlink"
XML_NS = "http://www.w3.org/XML/1998/namespace"
_ALLOWED_ELEMENT_NS = frozenset({SVG_NS, ""})
_ALLOWED_ATTR_NS = frozenset({SVG_NS, XLINK_NS, XML_NS, ""})

_FORBIDDEN_ELEMENTS = frozenset({
    "script", "foreignobject", "iframe", "frame", "frameset", "object", "embed",
    "applet", "audio", "video", "canvas", "handler", "listener", "link",
    "animate", "animatemotion", "animatetransform", "set", "discard",
})
_ACTIVE_ATTRS = frozenset({"src", "srcset", "action", "formaction", "poster",
                           "background", "dynsrc", "lowsrc"})
_URL_RE = re.compile(r"url\(\s*(['\"]?)([^)'\"]*)\1\s*\)", re.IGNORECASE)
_SAFE_FRAGMENT = re.compile(r"^#[A-Za-z_][A-Za-z0-9_.:-]*$")
_CAPTURE_ELEMENTS = frozenset({"style", "metadata", "desc", "title"})
_PAYLOAD_ELEMENTS = frozenset({"metadata", "desc", "title"})


@dataclass
class SvgVerdict:
    ok: bool
    reasons: Tuple[str, ...] = ()
    elements: int = 0
    max_depth: int = 0
    payloads: List[PayloadVerdict] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "ok": self.ok,
            "reasons": list(self.reasons),
            "elements": self.elements,
            "max_depth": self.max_depth,
            "payloads": [v.to_dict() for v in self.payloads],
        }


def _style_problem(css: str) -> Optional[str]:
    low = css.lower()
    if "@import" in low:
        return "svg.unsafe_style"
    if "expression(" in low or "javascript:" in low or "vbscript:" in low:
        return "svg.unsafe_style"
    if "behavior:" in low or "-moz-binding" in low or "data:" in low:
        return "svg.unsafe_style"
    for match in _URL_RE.finditer(css):
        target = match.group(2).strip()
        if not target.startswith("#"):
            return "svg.unsafe_url"
    return None


def _attribute_problem(ns: str, local: str, value: str) -> Optional[str]:
    low_local = local.lower()
    if low_local.startswith("on"):
        return "svg.event_handler"
    if low_local in _ACTIVE_ATTRS:
        return "svg.unsafe_attribute"
    low = value.lower()
    if "javascript:" in low or "vbscript:" in low:
        return "svg.unsafe_href"
    if low_local == "href" or (ns == XLINK_NS and low_local == "href"):
        target = value.strip()
        if not _SAFE_FRAGMENT.match(target):
            return "svg.unsafe_href"
    if low_local == "style" or "url(" in low:
        problem = _style_problem(value)
        if problem:
            return problem
    if "expression(" in low or "@import" in low:
        return "svg.unsafe_style"
    return None


def _walk_svg(data, limits: SvgLimits, want_payloads: bool):
    xlim = xml_limits_for_svg(limits)
    reasons: List[str] = []

    def add(code: str) -> None:
        if code not in reasons:
            reasons.append(code)

    stack: List[str] = []
    captures: List[Tuple[int, str, List[str]]] = []
    payload_texts: List[str] = []
    saw_root = False

    def on_start(tag: str, attrs: dict) -> None:
        nonlocal saw_root
        ns = namespace_of(tag)
        local = local_name(tag)
        low = local.lower()
        depth = len(stack) + 1
        if not saw_root:
            saw_root = True
            stack.append(local)
            if low != "svg" or ns not in _ALLOWED_ELEMENT_NS:
                add("svg.root_invalid")
            if ns == "":
                add("svg.missing_namespace")
        else:
            stack.append(local)
            if ns not in _ALLOWED_ELEMENT_NS:
                add("svg.foreign_namespace")
            if low in _FORBIDDEN_ELEMENTS:
                add("svg.forbidden_element")
        for attr_name, value in attrs.items():
            attr_ns = namespace_of(attr_name)
            attr_local = local_name(attr_name)
            if attr_ns not in _ALLOWED_ATTR_NS:
                add("svg.foreign_namespace")
            problem = _attribute_problem(attr_ns, attr_local, value)
            if problem:
                add(problem)
            if want_payloads and value.lstrip().startswith("{") and len(value) <= 4 * 1024 * 1024:
                payload_texts.append(value)
        if low in _CAPTURE_ELEMENTS:
            captures.append((depth, low, []))

    def on_end(tag: str) -> None:
        depth = len(stack)
        if captures and captures[-1][0] == depth:
            _, kind, parts = captures.pop()
            text = "".join(parts)
            if kind == "style":
                problem = _style_problem(text)
                if problem:
                    add(problem)
            elif want_payloads and kind in _PAYLOAD_ELEMENTS and text.strip():
                payload_texts.append(text.strip())
        if stack:
            stack.pop()

    def on_text(chunk: str) -> None:
        if captures:
            captures[-1][2].append(chunk)

    try:
        stats = walk_xml(data, xlim, start=on_start, end=on_end, text=on_text)
    except XMLSecurityError as exc:
        add(exc.code)
        return reasons, None, []
    if not saw_root:
        add("svg.root_invalid")
    return reasons, stats, payload_texts


def check_svg(data, limits: Optional[SvgLimits] = None) -> SvgVerdict:
    """Check one SVG document against the static SVG policy."""
    lim = limits or DEFAULT_LIMITS.svg
    reasons, stats, _ = _walk_svg(data, lim, False)
    if stats is None:
        return SvgVerdict(False, tuple(reasons), 0, 0)
    return SvgVerdict(not reasons, tuple(reasons), stats.elements, stats.max_depth)


def assert_svg_safe(data, limits: Optional[SvgLimits] = None) -> SvgVerdict:
    verdict = check_svg(data, limits)
    if not verdict.ok:
        raise SvgError(verdict.reasons[0] if verdict.reasons else "svg.unsafe",
                       ", ".join(verdict.reasons))
    return verdict


def extract_svg_payloads(data, limits: Optional[SvgLimits] = None, *,
                         payload_limits: Optional[PayloadLimits] = None
                         ) -> Tuple[SvgVerdict, List[PayloadVerdict]]:
    """Check SVG safety and classify JSON payloads found in metadata, title, desc or attributes."""
    lim = limits or DEFAULT_LIMITS.svg
    plim = payload_limits or DEFAULT_LIMITS.payload
    reasons, stats, texts = _walk_svg(data, lim, True)
    if stats is None:
        return SvgVerdict(False, tuple(reasons), 0, 0), []
    payloads = []
    for text in texts[:256]:
        stripped = text.lstrip("\ufeff \t\r\n")
        if not stripped.startswith("{"):
            continue
        payloads.append(classify_bytes(stripped.encode("utf-8"), limits=plim))
    verdict = SvgVerdict(not reasons, tuple(reasons), stats.elements, stats.max_depth, payloads)
    return verdict, payloads
