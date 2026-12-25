"""Bounded XML parsing on top of expat from the standard library.

The parser refuses DTDs, entity declarations, external entities and
processing instructions, enforces element/depth/attribute/text limits while
the document is read, and never resolves anything outside the input bytes.
Two entry points are provided:

``parse_xml(data, limits)``
    Returns a read-only :class:`xml.etree.ElementTree.Element` tree using Clark
    notation names, convenient for inspecting a bounded part.
``walk_xml(data, limits, start=..., end=..., text=...)``
    Streams element events without building a tree, for large document parts.

Both raise :class:`~eqguard.errors.XMLSecurityError` with a stable ``code``.
"""
from __future__ import annotations

import xml.etree.ElementTree as ET
import xml.parsers.expat as expat
from dataclasses import dataclass
from typing import Any, Callable, Optional

from .errors import XMLSecurityError
from .limits import XMLLimits, DEFAULT_LIMITS

_ALLOWED_ENCODINGS = frozenset({
    "utf-8", "utf8", "utf-16", "utf16", "utf-16le", "utf-16be",
    "utf-16-le", "utf-16-be", "utf16le", "utf16be", "us-ascii", "ascii",
})


@dataclass
class XmlStats:
    bytes_in: int = 0
    elements: int = 0
    max_depth: int = 0
    attributes: int = 0
    text_bytes: int = 0
    comments: int = 0
    comment_bytes: int = 0

    def to_dict(self) -> dict:
        return {
            "bytes": self.bytes_in,
            "elements": self.elements,
            "max_depth": self.max_depth,
            "attributes": self.attributes,
            "text_bytes": self.text_bytes,
            "comments": self.comments,
        }


def _as_bytes(data: Any) -> bytes:
    if isinstance(data, bytes):
        return data
    if isinstance(data, (bytearray, memoryview)):
        return bytes(data)
    if isinstance(data, str):
        return data.encode("utf-8")
    raise XMLSecurityError("xml.invalid_input", "XML input must be bytes or text")


def _clark(name: str) -> str:
    if "}" in name:
        uri, local = name.split("}", 1)
        if uri:
            return "{" + uri + "}" + local
    return name


class _Runner:
    def __init__(self, limits: XMLLimits, *, build: bool,
                 start_cb: Optional[Callable[[str, dict], None]] = None,
                 end_cb: Optional[Callable[[str], None]] = None,
                 text_cb: Optional[Callable[[str], None]] = None):
        self.limits = limits
        self.build = build
        self.start_cb = start_cb
        self.end_cb = end_cb
        self.text_cb = text_cb
        self.stats = XmlStats()
        self.depth = 0
        self.builder = ET.TreeBuilder() if build else None

    def make_parser(self):
        lim = self.limits
        parser = expat.ParserCreate(namespace_separator="}")
        parser.buffer_text = True
        parser.ordered_attributes = True
        parser.specified_attributes = True

        def on_xml_decl(version, encoding, standalone):
            if version not in (None, "1.0"):
                raise XMLSecurityError("xml.version", f"XML version {version!r} is not accepted")
            if encoding is not None:
                enc = encoding.strip().lower()
                if enc not in _ALLOWED_ENCODINGS:
                    raise XMLSecurityError("xml.encoding", f"encoding {encoding!r} is not accepted")

        def refuse(code, what):
            def handler(*_args):
                raise XMLSecurityError(code, what)
            return handler

        def on_start(name, attrs):
            self.depth += 1
            self.stats.elements += 1
            if self.depth > lim.max_depth:
                raise XMLSecurityError("xml.too_deep", f"nesting deeper than {lim.max_depth}")
            if self.stats.elements > lim.max_elements:
                raise XMLSecurityError("xml.too_many_elements",
                                       f"more than {lim.max_elements} elements")
            if self.depth > self.stats.max_depth:
                self.stats.max_depth = self.depth
            count = len(attrs) // 2
            if count > lim.max_attributes_per_element:
                raise XMLSecurityError("xml.too_many_attributes",
                                       f"more than {lim.max_attributes_per_element} attributes")
            self.stats.attributes += count
            mapping = {}
            for i in range(0, len(attrs), 2):
                attr_name = attrs[i]
                attr_value = attrs[i + 1]
                if len(attr_name) > lim.max_attribute_length:
                    raise XMLSecurityError("xml.attribute_too_long", "attribute name exceeds limit")
                if len(attr_value) > lim.max_attribute_length:
                    raise XMLSecurityError("xml.attribute_too_long", "attribute value exceeds limit")
                mapping[_clark(attr_name)] = attr_value
            tag = _clark(name)
            if self.start_cb is not None:
                self.start_cb(tag, mapping)
            if self.builder is not None:
                self.builder.start(tag, mapping)

        def on_end(name):
            tag = _clark(name)
            if self.end_cb is not None:
                self.end_cb(tag)
            if self.builder is not None:
                self.builder.end(tag)
            self.depth -= 1

        def on_text(data):
            size = len(data)
            if size > lim.max_text_chunk:
                raise XMLSecurityError("xml.text_too_large", "text node exceeds limit")
            self.stats.text_bytes += size
            if self.stats.text_bytes > lim.max_total_text:
                raise XMLSecurityError("xml.text_too_large", "total text exceeds limit")
            if self.text_cb is not None:
                self.text_cb(data)
            if self.builder is not None:
                self.builder.data(data)

        def on_comment(data):
            self.stats.comments += 1
            self.stats.comment_bytes += len(data)
            if self.stats.comments > lim.max_comments:
                raise XMLSecurityError("xml.too_many_comments", "too many comments")
            if self.stats.comment_bytes > lim.max_comment_bytes:
                raise XMLSecurityError("xml.comment_too_large", "comment exceeds limit")

        parser.XmlDeclHandler = on_xml_decl
        parser.StartElementHandler = on_start
        parser.EndElementHandler = on_end
        parser.CharacterDataHandler = on_text
        parser.CommentHandler = on_comment
        parser.StartDoctypeDeclHandler = refuse("xml.doctype", "DOCTYPE declarations are not accepted")
        parser.EntityDeclHandler = refuse("xml.entity_declaration", "entity declarations are not accepted")
        parser.UnparsedEntityDeclHandler = refuse("xml.entity_declaration",
                                                  "entity declarations are not accepted")
        parser.NotationDeclHandler = refuse("xml.entity_declaration",
                                            "notation declarations are not accepted")
        parser.ElementDeclHandler = refuse("xml.doctype", "DTD element declarations are not accepted")
        parser.AttlistDeclHandler = refuse("xml.doctype", "DTD attribute declarations are not accepted")
        parser.ExternalEntityRefHandler = refuse("xml.external_entity",
                                                 "external entities are not accepted")
        parser.ProcessingInstructionHandler = refuse("xml.processing_instruction",
                                                     "processing instructions are not accepted")
        return parser

    def run(self, data: Any):
        raw = _as_bytes(data)
        if len(raw) > self.limits.max_bytes:
            raise XMLSecurityError("xml.too_large",
                                   f"XML part exceeds {self.limits.max_bytes} bytes")
        self.stats.bytes_in = len(raw)
        parser = self.make_parser()
        try:
            parser.Parse(raw, True)
        except XMLSecurityError:
            raise
        except expat.ExpatError as exc:
            raise XMLSecurityError("xml.malformed", str(exc)) from exc
        except RecursionError as exc:
            raise XMLSecurityError("xml.too_deep", "parser recursion limit reached") from exc
        if self.builder is not None:
            self.root = self.builder.close()
        return self.root if self.builder is not None else self.stats


def parse_xml(data: Any, limits: Optional[XMLLimits] = None) -> ET.Element:
    """Parse bounded XML bytes into a read-only ElementTree element."""
    lim = limits or DEFAULT_LIMITS.xml
    return _Runner(lim, build=True).run(data)


def walk_xml(data: Any, limits: Optional[XMLLimits] = None, *,
             start: Optional[Callable[[str, dict], None]] = None,
             end: Optional[Callable[[str], None]] = None,
             text: Optional[Callable[[str], None]] = None) -> XmlStats:
    """Stream XML element events under the same limits as :func:`parse_xml`."""
    lim = limits or DEFAULT_LIMITS.xml
    return _Runner(lim, build=False, start_cb=start, end_cb=end, text_cb=text).run(data)


def check_xml(data: Any, limits: Optional[XMLLimits] = None) -> XmlStats:
    """Validate XML bytes without keeping a tree."""
    return walk_xml(data, limits)


def local_name(tag: str) -> str:
    """Local part of a Clark-notation or plain tag name."""
    if tag.startswith("{"):
        return tag.split("}", 1)[1]
    return tag


def namespace_of(tag: str) -> str:
    """Namespace URI of a Clark-notation tag, or an empty string."""
    if tag.startswith("{"):
        return tag[1:].split("}", 1)[0]
    return ""
