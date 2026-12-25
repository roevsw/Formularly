"""What a writer must add to a package for one equation object.

``plan_package_parts`` turns a payload into the exact list of parts, content
types and relationships a Word or PowerPoint package needs.  The validator in
:mod:`formularly_object.package` checks the same rules from the other side, so
a writer built on this plan produces packages that validate cleanly.
"""
from __future__ import annotations

import posixpath
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from . import constants as C
from .model import is_valid_id


@dataclass(frozen=True)
class PartRequirement:
    part: str
    content_type: str
    role: str
    override: bool = True

    def to_dict(self) -> Dict[str, Any]:
        out = {"part": self.part, "content_type": self.content_type, "role": self.role}
        if self.override:
            out["content_type_override"] = True
        return out


@dataclass(frozen=True)
class RelationshipRequirement:
    source: str
    type: str
    target: str

    def to_dict(self) -> Dict[str, str]:
        return {"source": self.source, "type": self.type, "target": self.target}


@dataclass
class PackagePlan:
    host: str
    parts: List[PartRequirement] = field(default_factory=list)
    relationships: List[RelationshipRequirement] = field(default_factory=list)
    defaults: Dict[str, str] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "host": self.host,
            "parts": [p.to_dict() for p in self.parts],
            "relationships": [r.to_dict() for r in self.relationships],
            "defaults": dict(self.defaults),
        }


def plan_package_parts(payload: Dict[str, Any], host: str, *,
                       include_svg: bool = True, include_ole: bool = True,
                       store_index: int = 1, tags_index: Optional[int] = None,
                       slide_part: str = "ppt/slides/slide1.xml") -> PackagePlan:
    """Return the parts, content types and relationships for ``payload`` in ``host``.

    ``host`` is ``"word"`` or ``"powerpoint"``.  ``store_index`` selects the
    ``customXml/itemN.xml`` slot; ``tags_index`` adds a PowerPoint tags part
    (``ppt/tags/tagN.xml``).  The equation id in the payload determines every
    media and embedding part name, so the plan is deterministic.
    """
    if host not in ("word", "powerpoint"):
        raise ValueError(f"unknown host {host!r}; expected 'word' or 'powerpoint'")
    if not isinstance(payload, dict) or not is_valid_id(payload.get("id")):
        raise ValueError("payload needs a valid id")
    eq_id = payload["id"]
    plan = PackagePlan(host=host)
    plan.defaults.update({
        "rels": C.CT_RELS,
        "xml": C.CT_XML,
        "png": C.CT_PNG,
        "svg": C.CT_SVG,
    })

    document_part = "word/document.xml" if host == "word" else slide_part

    def relative(source: str, part: str) -> str:
        return posixpath.relpath(part, posixpath.dirname(source) or ".")

    png_part = C.media_part_name(host, eq_id, "png")
    plan.parts.append(PartRequirement(png_part, C.CT_PNG, "picture", override=False))
    plan.relationships.append(RelationshipRequirement(
        document_part, C.RT_IMAGE, relative(document_part, png_part)))
    if include_svg:
        svg_part = C.media_part_name(host, eq_id, "svg")
        plan.parts.append(PartRequirement(svg_part, C.CT_SVG, "vector", override=False))
        plan.relationships.append(RelationshipRequirement(
            document_part, C.RT_IMAGE, relative(document_part, svg_part)))
    if include_ole:
        ole_part = C.embedding_part_name(host, eq_id)
        plan.parts.append(PartRequirement(ole_part, C.CT_OLE, "embedded", override=True))
        plan.relationships.append(RelationshipRequirement(
            document_part, C.RT_OLE_OBJECT, relative(document_part, ole_part)))
    if tags_index is not None and host == "powerpoint":
        tags_part = f"ppt/tags/tag{int(tags_index)}.xml"
        plan.parts.append(PartRequirement(tags_part, C.CT_TAGS, "tags", override=True))
        plan.relationships.append(RelationshipRequirement(
            slide_part, C.RT_TAGS, relative(slide_part, tags_part)))

    store_part = f"customXml/item{int(store_index)}.xml"
    props_part = f"customXml/itemProps{int(store_index)}.xml"
    plan.parts.append(PartRequirement(store_part, C.CT_XML, "store", override=True))
    plan.parts.append(PartRequirement(props_part, C.CT_CUSTOM_XML_PROPS, "storeProps", override=True))
    store_host = "word/document.xml" if host == "word" else "ppt/presentation.xml"
    plan.relationships.append(RelationshipRequirement(
        store_host, C.RT_CUSTOM_XML, relative(store_host, store_part)))
    plan.relationships.append(RelationshipRequirement(
        store_part, C.RT_CUSTOM_XML_PROPS, f"itemProps{int(store_index)}.xml"))
    return plan
