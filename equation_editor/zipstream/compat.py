"""eqbridge-compatible package facade backed by :mod:`zipstream`.

``StreamingPackage`` exposes the same raw API as
``equation_editor.eqbridge.opc.Package`` (raw bytes, lazy lxml trees,
content types, relationships, validation) while saving incrementally:
parts whose XML tree did not change are copied verbatim from the source
archive instead of being recompressed.
"""
from __future__ import annotations

import io
from pathlib import Path
from typing import Dict, List, Optional, Union

from .errors import EntryNotFoundError
from .format import METHOD_DEFLATED
from .ooxml import CT_NAME, OoxmlPackage, rels_part_name

try:  # lxml is optional for the core package layer
    from lxml import etree  # type: ignore
except ImportError:  # pragma: no cover - exercised only without lxml
    etree = None  # type: ignore

_PARSER = None


def _require_lxml():
    if etree is None:
        raise ImportError("lxml is required to edit XML parts with StreamingPackage")


def _get_parser():
    global _PARSER
    _require_lxml()
    if _PARSER is None:
        _PARSER = etree.XMLParser(
            remove_blank_text=False,
            resolve_entities=False,
            huge_tree=True,
            strip_cdata=False,
            remove_comments=False,
        )
    return _PARSER


def _serialize(root, pretty: bool = False) -> bytes:
    _require_lxml()
    return etree.tostring(
        root,
        pretty_print=pretty,
        xml_declaration=True,
        encoding="UTF-8",
        standalone=True,
    )


class XmlPart:
    """Handle to one XML part inside a :class:`StreamingPackage`."""

    def __init__(self, package: "StreamingPackage", name: str):
        self.package = package
        self.name = name

    @property
    def root(self):
        return self.package.root(self.name)

    def replace_root(self, root) -> None:
        self.package.set_root(self.name, root)

    def tostring(self, pretty: bool = False) -> bytes:
        return _serialize(self.root, pretty=pretty)


class StreamingPackage(OoxmlPackage):
    """Package facade with lazy lxml trees and incremental saves."""

    def __init__(self, source=None, **kwargs):
        self._kwargs = dict(kwargs)
        self._roots: Dict[str, object] = {}
        self._baselines: Dict[str, bytes] = {}
        super().__init__(source, **kwargs)

    # -- loading -----------------------------------------------------------
    def load(self, path) -> "StreamingPackage":
        self.close()
        self._roots.clear()
        self._baselines.clear()
        super().__init__(path, **self._kwargs)
        return self

    def load_bytes(self, data: bytes) -> "StreamingPackage":
        self.close()
        self._roots.clear()
        self._baselines.clear()
        super().__init__(io.BytesIO(bytes(data)), **self._kwargs)
        return self

    # -- XML tree cache ----------------------------------------------------
    def root(self, name: str):
        _require_lxml()
        if name in self._roots:
            return self._roots[name]
        if not self.has(name):
            raise EntryNotFoundError(name)
        data = super().read_bytes(name)
        root = etree.fromstring(data, parser=_get_parser())
        self._roots[name] = root
        self._baselines[name] = _serialize(root)
        return root

    def set_root(self, name: str, root) -> None:
        self._roots[name] = root
        data = _serialize(root)
        super().write_bytes(name, data, compress_type=METHOD_DEFLATED)
        self._baselines[name] = data

    def create_xml(self, name: str, root) -> XmlPart:
        self.set_root(name, root)
        return XmlPart(self, name)

    def xml(self, name: str) -> XmlPart:
        return XmlPart(self, name)

    # -- byte access -------------------------------------------------------
    def read_bytes(self, name: str, **kwargs) -> bytes:
        if name in self._roots:
            return _serialize(self._roots[name])
        return super().read_bytes(name, **kwargs)

    def write_bytes(self, name: str, data, **kwargs) -> bool:
        self._roots.pop(name, None)
        self._baselines.pop(name, None)
        return super().write_bytes(name, data, **kwargs)

    def delete(self, name: str) -> bool:
        self._roots.pop(name, None)
        self._baselines.pop(name, None)
        return super().delete(name)

    remove = delete

    # -- content types and relationships -----------------------------------
    def content_types(self):
        self._roots.pop(CT_NAME, None)
        self._baselines.pop(CT_NAME, None)
        return super().content_types()

    def rels(self, source_part: str):
        rels_name = rels_part_name(source_part)
        self._roots.pop(rels_name, None)
        self._baselines.pop(rels_name, None)
        return super().rels(source_part)

    # -- saving ------------------------------------------------------------
    def flush(self) -> List[str]:
        """Push changed XML trees into the staged part map."""
        changed: List[str] = []
        for name, root in list(self._roots.items()):
            data = _serialize(root)
            if self._baselines.get(name) == data:
                continue
            super().write_bytes(name, data, compress_type=METHOD_DEFLATED)
            self._baselines[name] = data
            changed.append(name)
        return changed

    def save(self, path: Optional[Union[str, Path]] = None) -> bytes:
        self.flush()
        target = super().commit(path)
        self._baselines = {name: _serialize(root) for name, root in self._roots.items()}
        with open(target, "rb") as fh:
            return fh.read()

    # -- lifecycle ---------------------------------------------------------
    def close(self) -> None:
        self._roots.clear()
        self._baselines.clear()
        super().close()


# Convenience alias mirroring equation_editor.eqbridge.opc.Package
Package = StreamingPackage
