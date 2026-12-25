"""High-level conversion between legacy OMML and Formularly own objects.

Two directions are provided:

* :func:`omml_to_own_object` converts an OMML equation into an
  :class:`~formularly_omml.astmodel.OwnEquationObject` carrying the
  normalised AST, LaTeX, revision, hashes and origin metadata.
* :func:`own_object_to_omml` emits clean, validated OMML for the optional
  "Convert to Word equation" command and reports any feature OMML cannot
  represent.

:func:`convert_document` applies the legacy conversion to a whole .docx or
.pptx package: every legacy OMML equation becomes a Formularly picture
object (SVG + PNG carrying the payload) anchored where the equation was,
with its record written to the customXml store.  The picture renderer and
the document store are replaceable through arguments so the conversion can
be wired into the wider pipeline.
"""
from __future__ import annotations

import copy
import re
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

from . import anchors
from .astmodel import (
    OwnEquationObject, ast_equivalent, create_math, is_equation_id, new_equation_id,
    normalize_math, to_plain_text, validate_ast,
)
from .latex import ast_to_latex
from .legacy import LegacyEquation, document_parts, scan_legacy
from .omml_emit import (
    ast_to_omml_element, ast_to_omml_xml, omml_lossy_features, omml_xml, validate_omml,
)
from .omml_parse import (
    A14, M, M_STRICT, MC, P, W, W_URIS, local_name, ns_uri, omml_element_to_ast,
    omml_to_ast,
)
from .opc import Package, R_NS, clark
from .picture import PictureAsset, normalise_rendered, render_equation_picture
from .store import parse_store, write_store


@dataclass
class ConversionOptions:
    prefer_stored_ast: bool = True
    unwrap_sdt: bool = True
    center_display: bool = True
    font_size_pt: float = 12.0
    pptx_font_size_pt: float = 24.0
    color: str = "#111827"
    dpi: int = 300
    source: str = "omml-import"
    include_deleted: bool = False
    renderer: Optional[Callable[[OwnEquationObject, Dict[str, Any]], Any]] = None

    @classmethod
    def from_dict(cls, data: Optional[Dict[str, Any]]) -> "ConversionOptions":
        if data is None:
            return cls()
        if isinstance(data, cls):
            return data
        known = {k: v for k, v in data.items() if k in cls.__dataclass_fields__}
        return cls(**known)


# ---------------------------------------------------------------------------
# Equation-level conversion
# ---------------------------------------------------------------------------

def omml_to_own_object(omml: Any, *, kind: Optional[str] = None,
                       eq_id: Optional[str] = None, source: str = "omml-import",
                       record: Optional[Dict[str, Any]] = None,
                       prefer_stored_ast: bool = True) -> Tuple[OwnEquationObject, Dict[str, Any]]:
    """Convert one OMML element/document into an own equation object."""
    report: Dict[str, Any] = {"unknown": []}
    if isinstance(omml, str) and "<" in omml and omml.lstrip().startswith("<"):
        el = ET.fromstring(omml)
    else:
        el = omml
    omml_ast = omml_element_to_ast(el, style=kind, report=report)
    root_local = local_name(getattr(el, "tag", ""))
    if kind is None:
        kind = "display" if root_local == "oMathPara" else (
            omml_ast.get("style") or "display")
    ast_used = omml_ast
    ast_source = "omml"
    matches: Optional[bool] = None
    if record and isinstance(record.get("ast"), dict) and (record["ast"].get("children")):
        stored = normalize_math(record["ast"])
        matches, diff = ast_equivalent(stored, omml_ast)
        if prefer_stored_ast:
            ast_used = stored
            ast_source = "stored"
        else:
            ast_used = omml_ast
            ast_source = "omml"
        report["ast_diff"] = diff
    report["matches_omml"] = matches
    report["ast_source"] = ast_source
    if record:
        eq_id = eq_id or record.get("id")
        kind = record.get("kind") or kind
    obj_id = eq_id or new_equation_id()
    latex = None
    if record and record.get("latex"):
        latex = record["latex"]
    if not latex:
        latex = re.sub(r"\s+", " ", ast_to_latex(ast_used)).strip()
    metadata: Dict[str, Any] = {}
    if record:
        for key in ("style", "numbering", "anchor", "assets"):
            if record.get(key) not in (None, {}, ""):
                metadata[key] = copy.deepcopy(record[key])
        extra = record.get("extra") or {}
        for key in ("title", "description"):
            if extra.get(key):
                metadata[key] = extra[key]
    jc = ((ast_used.get("metadata") or {}).get("omml") or {}).get("jc")
    if jc:
        metadata.setdefault("omml", {})["jc"] = jc
    revision = int(record.get("rev", 1)) if record else 1
    created = record.get("created") if record and record.get("created") else None
    updated = record.get("updated") if record and record.get("updated") else None
    origin: Dict[str, Any] = {"converted_from": "omml", "converter": "formularly-omml",
                              "omml_ast_matches": matches}
    if report.get("unknown"):
        origin["unknown_omml"] = list(report["unknown"])
    obj = OwnEquationObject.from_ast(
        ast_used, kind=kind, eq_id=obj_id, source=(record.get("source") if record else source) or source,
        revision=revision, latex=latex, metadata=metadata,
        created=created, updated=updated, origin=origin,
    )
    obj.hashes["omml"] = omml_semantic_hash(el)
    report["object"] = obj
    return obj, report


def omml_semantic_hash(omml: Any) -> str:
    """Hash of the OMML meaning: its parsed AST in canonical form."""
    from .astmodel import semantic_ast_hash
    if isinstance(omml, str) and omml.lstrip().startswith("<"):
        return semantic_ast_hash(omml_to_ast(omml))
    if isinstance(omml, (bytes, bytearray)):
        return semantic_ast_hash(omml_to_ast(bytes(omml)))
    return semantic_ast_hash(omml_element_to_ast(omml))


def own_object_to_omml(obj: Any, *, display: Optional[bool] = None,
                       validate: bool = True) -> Dict[str, Any]:
    """Emit clean OMML for an own object (the inverse conversion)."""
    if isinstance(obj, OwnEquationObject):
        eq = obj
    elif isinstance(obj, dict) and (obj.get("format") == "formularly.equation" or "revision" in obj):
        eq = OwnEquationObject.from_dict(obj)
    elif isinstance(obj, dict) and "ast" in obj:
        eq = OwnEquationObject.from_dict(obj)
    else:
        eq = OwnEquationObject.from_ast(obj)
    is_display = eq.kind == "display" if display is None else bool(display)
    el = ast_to_omml_element(eq.ast, display=is_display)
    xml = omml_xml(el).replace(" />", "/>")
    report: Dict[str, Any] = {
        "ok": True,
        "id": eq.id,
        "display": is_display,
        "omml": xml,
        "lossy": omml_lossy_features(eq.ast),
        "latex": eq.latex_text(),
    }
    if validate:
        report["validation"] = validate_omml(xml)
        report["ok"] = bool(report["validation"]["ok"])
    try:
        back = omml_to_ast(el)
        same, diff = ast_equivalent(eq.ast, back)
        report["round_trip_equivalent"] = same
        report["round_trip_diff"] = diff
    except Exception as exc:  # pragma: no cover - defensive
        report["round_trip_equivalent"] = False
        report["round_trip_diff"] = str(exc)
    return report


# ---------------------------------------------------------------------------
# Package conversion
# ---------------------------------------------------------------------------

def _ancestor_chain(root: ET.Element, target: ET.Element) -> List[ET.Element]:
    chain: List[ET.Element] = []

    def walk(el: ET.Element) -> bool:
        if el is target:
            chain.append(el)
            return True
        for c in el:
            if not isinstance(c.tag, str):
                continue
            if walk(c):
                chain.append(el)
                return True
        return False

    if walk(root):
        chain.reverse()
    return chain


def _effective_children(el: ET.Element) -> Iterable[ET.Element]:
    from .omml_parse import _effective_children as eff
    return eff(el)


def _collect_outside_math_text(container: ET.Element) -> str:
    parts: List[str] = []

    def walk(el: ET.Element) -> None:
        tag = getattr(el, "tag", None)
        if not isinstance(tag, str):
            return
        uri = ns_uri(tag)
        lname = local_name(tag)
        if uri in (M, M_STRICT) and lname in ("oMath", "oMathPara"):
            return
        if uri == A14 and lname == "m":
            return
        if lname == "t" and uri in ("http://schemas.openxmlformats.org/drawingml/2006/main",
                                    "http://schemas.openxmlformats.org/wordprocessingml/2006/main",
                                    "http://purl.oclc.org/ooxml/wordprocessingml/main"):
            parts.append(el.text or "")
        for c in _effective_children(el):
            walk(c)

    walk(container)
    return "".join(parts).strip()


def _replace_math_with_run(pkg: Package, part: str, unit: ET.Element, parent: ET.Element,
                           run: ET.Element, *, inline: bool, center_display: bool,
                           opts: ConversionOptions) -> bool:
    if parent is None:
        return False
    if local_name(parent.tag) == "r":
        # Equation directly inside a run: swap the math element for the drawing.
        idx = list(parent).index(unit)
        parent.remove(unit)
        for i, c in enumerate(list(run)):
            parent.insert(idx + i, c)
        return True
    idx = list(parent).index(unit)
    parent.remove(unit)
    parent.insert(idx, run)
    if (not inline) and center_display and local_name(parent.tag) == "p" \
            and ns_uri(parent.tag) in W_URIS:
        anchors.ensure_centered_paragraph(parent)
    return True


def _unwrap_sdt(root: ET.Element, unit: ET.Element) -> int:
    chain = _ancestor_chain(root, unit)
    for el in chain:
        if local_name(el.tag) == "sdt" and ns_uri(el.tag) in W_URIS:
            parent = None
            for cur in chain:
                if el in list(cur):
                    parent = cur
                    break
            if parent is None:
                continue
            content = None
            for c in el:
                if local_name(c.tag) == "sdtContent":
                    content = c
                    break
            idx = list(parent).index(el)
            parent.remove(el)
            if content is not None:
                children = [c for c in list(content)]
                for i, c in enumerate(children):
                    content.remove(c)
                    parent.insert(idx + i, c)
            return 1
    return 0


def _word_process_part(pkg: Package, part: str, eqs: List[LegacyEquation],
                       opts: ConversionOptions, renderer: Optional[Callable[..., Any]],
                       report: Dict[str, Any]) -> List[OwnEquationObject]:
    root = pkg.xml(part)
    docpr_alloc = {"next": anchors.next_word_docpr_id(root)}
    objects: List[OwnEquationObject] = []
    for eq in eqs:
        obj, conv_rep = omml_to_own_object(
            eq.unit_el, kind=eq.kind, eq_id=eq.eq_id, source=opts.source,
            record=eq.record, prefer_stored_ast=opts.prefer_stored_ast,
        )
        if eq.record and conv_rep.get("matches_omml") is False:
            report["warnings"].append(
                f"{obj.id}: stored AST differs from OMML at {conv_rep.get('ast_diff')}")
        metadata_anchor = {
            "type": "picture",
            "part": part,
            "placement": eq.kind,
            "legacy_anchor": copy.deepcopy(eq.anchor),
        }
        if eq.record and eq.record.get("anchor"):
            metadata_anchor["legacy_anchor"] = copy.deepcopy(eq.record["anchor"])
        obj.metadata["anchor"] = metadata_anchor
        asset = _render(obj, opts, renderer, word=True)
        inline = eq.kind == "inline"
        run = anchors.word_picture_run(pkg, part, obj, asset, inline=inline,
                                       docpr_alloc=docpr_alloc)
        parent = eq.parent_el
        ok = _replace_math_with_run(pkg, part, eq.unit_el, parent, run, inline=inline,
                                    center_display=opts.center_display, opts=opts)
        if not ok:
            report["warnings"].append(f"{obj.id}: could not replace {part} equation")
            continue
        if opts.unwrap_sdt and eq.anchor.get("type") == "sdt":
            report["unwrapped_sdt"] += _unwrap_sdt(root, run)
        objects.append(obj)
        report["equations"].append(_equation_report(obj, eq, conv_rep, "word"))
    pkg.set_xml(part, root)
    return objects


def _pptx_process_part(pkg: Package, part: str, eqs: List[LegacyEquation],
                       opts: ConversionOptions, renderer: Optional[Callable[..., Any]],
                       report: Dict[str, Any]) -> List[OwnEquationObject]:
    root = pkg.xml(part)
    # Group equations by their enclosing shape; multiple equations in one
    # text box stay untouched and are reported.
    shape_of: Dict[int, ET.Element] = {}
    groups: Dict[int, List[LegacyEquation]] = {}
    for eq in eqs:
        chain = _ancestor_chain(root, eq.unit_el)
        shape = None
        for el in reversed(chain[:-1]):
            if ns_uri(el.tag) == P and local_name(el.tag) in ("sp", "pic", "graphicFrame"):
                shape = el
                break
        if shape is None:
            report["warnings"].append(f"{eq.eq_id or 'equation'}: no enclosing PowerPoint shape in {part}")
            continue
        shape_of[id(eq)] = shape
        groups.setdefault(id(shape), []).append(eq)
    shape_alloc = {"next": anchors.next_pptx_shape_id(root)}
    objects: List[OwnEquationObject] = []
    skipped_shapes = set()
    for sid, group in groups.items():
        shape = shape_of[id(group[0])]
        if len(group) > 1:
            report["warnings"].append(
                f"skipped shape with {len(group)} equations in {part}: split the text box first")
            skipped_shapes.add(sid)
            continue
        eq = group[0]
        obj, conv_rep = omml_to_own_object(
            eq.unit_el, kind=eq.kind, eq_id=eq.eq_id, source=opts.source,
            record=eq.record, prefer_stored_ast=opts.prefer_stored_ast,
        )
        if eq.record and conv_rep.get("matches_omml") is False:
            report["warnings"].append(
                f"{obj.id}: stored AST differs from OMML at {conv_rep.get('ast_diff')}")
        obj.metadata["anchor"] = {
            "type": "picture",
            "part": part,
            "placement": eq.kind,
            "legacy_anchor": copy.deepcopy(eq.anchor),
        }
        asset = _render(obj, opts, renderer, word=False)
        txbody = None
        for c in shape:
            if ns_uri(c.tag) == P and local_name(c.tag) == "txBody":
                txbody = c
                break
        extra = _collect_outside_math_text(txbody) if txbody is not None else ""
        frame = anchors._shape_xfrm(shape)
        new_el = anchors.pptx_picture_shape(
            pkg, part, obj, asset, frame=frame, shape_alloc=shape_alloc,
            extra_text=extra,
        )
        parent = None
        target = shape
        chain = _ancestor_chain(root, shape)
        if len(chain) >= 2:
            parent = chain[-2]
        # A legacy equation may sit inside an mc:Choice (with a picture
        # fallback in mc:Fallback); replace the whole alternate-content block
        # so the fallback does not linger beside the new object picture.
        if parent is not None and ns_uri(parent.tag) == MC and local_name(parent.tag) == "Choice" and len(chain) >= 3:
            grand = chain[-3]
            if ns_uri(grand.tag) == MC and local_name(grand.tag) == "AlternateContent":
                target = grand
                parent = chain[-4] if len(chain) >= 4 else None
        if parent is None:
            report["warnings"].append(f"{obj.id}: shape has no parent in {part}")
            continue
        idx = list(parent).index(target)
        parent.remove(target)
        parent.insert(idx, new_el)
        objects.append(obj)
        report["equations"].append(_equation_report(obj, eq, conv_rep, "powerpoint"))
    pkg.set_xml(part, root)
    return objects


def _equation_report(obj: OwnEquationObject, eq: LegacyEquation, conv_rep: Dict[str, Any],
                     host: str) -> Dict[str, Any]:
    return {
        "id": obj.id,
        "kind": obj.kind,
        "host": host,
        "part": eq.part,
        "anchor_type": eq.anchor.get("type"),
        "ast_source": conv_rep.get("ast_source"),
        "matches_omml": conv_rep.get("matches_omml"),
        "revision": obj.revision,
        "latex": obj.latex,
        "linear": obj.linear_text(),
        "rendered": obj.rendered,
    }


def _render(obj: OwnEquationObject, opts: ConversionOptions,
            renderer: Optional[Callable[..., Any]], *, word: bool) -> PictureAsset:
    font_size = opts.font_size_pt if word else opts.pptx_font_size_pt
    auto = False
    if renderer is None:
        try:
            from .integrate import eqpic_available, eqpic_renderer
            if eqpic_available():
                renderer = eqpic_renderer
                auto = True
        except Exception:
            renderer = None
    if renderer is not None:
        try:
            try:
                result = renderer(obj, {"font_size_pt": font_size, "color": opts.color,
                                        "dpi": opts.dpi})
            except TypeError:
                result = renderer(obj)
            asset = normalise_rendered(result)
            obj.rendered = {**obj.rendered, **asset.metrics(), "dpi": opts.dpi,
                            "renderer": asset.renderer}
            return asset
        except Exception:
            if not auto:
                raise
    return render_equation_picture(obj, font_size_pt=font_size, color=opts.color,
                                   dpi=opts.dpi)


def cleanup_unused_relationships(pkg: Package, part: str) -> Dict[str, Any]:
    """Drop image/tags relationships the edited part no longer references."""
    rels = pkg.part_rels(part)
    if rels is None:
        return {"removed_rels": 0, "removed_parts": []}
    root = pkg.xml(part)
    used = set()
    for el in root.iter():
        for k, v in el.attrib.items():
            if local_name(k) == "id" or local_name(k) == "embed" or local_name(k) == "link":
                if ns_uri(k) == R_NS or local_name(k) in ("embed", "link"):
                    used.add(v)
    removable_types = (
        "http://schemas.openxmlformats.org/officeDocument/2006/relationships/image",
        "http://schemas.openxmlformats.org/officeDocument/2006/relationships/tags",
        "http://schemas.openxmlformats.org/officeDocument/2006/relationships/oleObject",
    )
    removed_rels = 0
    targets: List[str] = []
    for item in rels.items():
        if item["id"] in used:
            continue
        if item["type"] not in removable_types:
            continue
        rels.remove_by_id(item["id"])
        removed_rels += 1
        targets.append(item["part"])
    if removed_rels:
        rels.flush()
    # Delete parts that are no longer referenced from anywhere in the package.
    from .opc import resolve_target
    still_used = set()
    for name in pkg.names():
        if not name.endswith(".rels"):
            continue
        if name == "_rels/.rels":
            src_part = ""
        elif "/_rels/" in name:
            d, b = name.split("/_rels/", 1)
            src_part = d + "/" + b[:-5]
        else:
            continue
        try:
            rr = pkg.xml(name)
        except Exception:
            continue
        for el in rr:
            if local_name(el.tag) == "Relationship" and el.get("TargetMode") != "External":
                still_used.add(resolve_target(src_part, el.get("Target") or ""))
    removed_parts: List[str] = []
    ct = pkg.content_types()
    for target in targets:
        if target in still_used or not pkg.has(target):
            continue
        if not re.search(r"/(media|tags|embeddings)/", target):
            continue
        pkg.delete(target)
        ct.remove_override(target)
        removed_parts.append(target)
    if removed_parts:
        ct.flush()
    return {"removed_rels": removed_rels, "removed_parts": removed_parts}


def _is_plain_word_equation(eq: LegacyEquation) -> bool:
    rec = eq.record
    if not rec:
        return False
    extra = rec.get("extra") or {}
    return bool(extra.get("plainWordEquation"))


def convert_document(source: Any, output: Optional[str] = None, *,
                     options: Any = None,
                     renderer: Optional[Callable[..., Any]] = None) -> Dict[str, Any]:
    """Convert every legacy OMML equation in a .docx/.pptx package.

    ``source`` may be a path, bytes or :class:`Package`.  Returns a report
    whose ``data`` key holds the converted package bytes when ``output`` is
    omitted (and also when it is given).
    """
    opts = ConversionOptions.from_dict(options) if options is not None else ConversionOptions()
    if renderer is None:
        renderer = opts.renderer
    pkg = source if isinstance(source, Package) else Package(source)
    kind = pkg.kind()
    if kind not in ("docx", "pptx"):
        raise ValueError("source is neither a .docx nor a .pptx package")
    store_info = parse_store(pkg)
    store_records = store_info["records"]
    report: Dict[str, Any] = {
        "ok": True, "format": kind, "converted": 0, "equations": [],
        "unwrapped_sdt": 0, "warnings": [], "parts": {},
        "preserved_word_equations": 0,
    }
    all_objects: List[OwnEquationObject] = []
    parts = document_parts(pkg)
    for part in parts:
        eqs = scan_legacy_part_records(pkg, part, store_records, opts.include_deleted)
        preserved = [e for e in eqs if _is_plain_word_equation(e)]
        if preserved:
            report["preserved_word_equations"] += len(preserved)
        eqs = [e for e in eqs if not _is_plain_word_equation(e)]
        if not eqs:
            continue
        report["parts"][part] = len(eqs)
        if kind == "docx":
            objs = _word_process_part(pkg, part, eqs, opts, renderer, report)
        else:
            objs = _pptx_process_part(pkg, part, eqs, opts, renderer, report)
        all_objects.extend(objs)
    report["cleanup"] = {}
    for part in report["parts"]:
        report["cleanup"][part] = cleanup_unused_relationships(pkg, part)
    report["converted"] = len(all_objects)
    if all_objects:
        store_res = write_store(pkg, kind, all_objects, config=store_info.get("config") or None)
        report["store_part"] = store_res["part"]
        report["store_created"] = store_res["created"]
    else:
        report["store_part"] = store_info.get("part")
        report["store_created"] = False
    data = pkg.save()
    # Verification pass on the produced package.
    verify_pkg = Package(data)
    remaining = []
    for part in document_parts(verify_pkg):
        remaining.extend(_count_math(verify_pkg.xml(part)))
    report["remaining_omml"] = remaining
    report["ok"] = (report["ok"] and len(all_objects) == report["converted"]
                    and len(remaining) == report.get("preserved_word_equations", 0))
    report["data"] = data
    report["bytes"] = len(data)
    if output:
        with open(str(output), "wb") as fh:
            fh.write(data)
        report["output"] = str(output)
    return report


def scan_legacy_part_records(pkg: Package, part: str, records: Dict[str, Dict[str, Any]],
                             include_deleted: bool = False) -> List[LegacyEquation]:
    from .legacy import scan_part
    return scan_part(pkg, part, records, include_deleted=include_deleted)


def _count_math(root: ET.Element) -> List[str]:
    out: List[str] = []

    def walk(el: ET.Element) -> None:
        tag = getattr(el, "tag", None)
        if not isinstance(tag, str):
            return
        uri = ns_uri(tag)
        lname = local_name(tag)
        if uri in W_URIS and lname in ("del", "moveFrom"):
            return
        if uri in (M, M_STRICT) and lname in ("oMath", "oMathPara"):
            out.append(lname)
            return
        for c in _effective_children(el):
            walk(c)

    walk(root)
    return out


def auto_convert_on_open(source: Any, *, options: Any = None,
                         renderer: Optional[Callable[..., Any]] = None) -> Dict[str, Any]:
    """Document-open hook: convert legacy OMML only when one is present.

    Documents that contain no legacy equations (including documents whose
    equations were deliberately converted back to Word equations) are
    returned byte-for-byte unchanged with ``changed`` false.
    """
    opts = ConversionOptions.from_dict(options) if options is not None else ConversionOptions()
    pkg = source if isinstance(source, Package) else Package(source)
    store_records = parse_store(pkg)["records"]
    pending = []
    preserved = 0
    for part in document_parts(pkg):
        for eq in scan_legacy_part_records(pkg, part, store_records, opts.include_deleted):
            if _is_plain_word_equation(eq):
                preserved += 1
            else:
                pending.append(eq)
    if not pending:
        if isinstance(source, (bytes, bytearray)):
            data = bytes(source)
        elif isinstance(source, Package):
            data = pkg.save()
        else:
            with open(str(source), "rb") as fh:
                data = fh.read()
        return {"ok": True, "changed": False, "converted": 0,
                "preserved_word_equations": preserved, "equations": [],
                "warnings": [], "data": data, "bytes": len(data)}
    res = convert_document(pkg, options=opts, renderer=renderer)
    res["changed"] = res["converted"] > 0
    return res


def convert_document_to_report(source: Any, **kwargs: Any) -> Dict[str, Any]:
    res = convert_document(source, **kwargs)
    res = dict(res)
    res.pop("data", None)
    return res


__all__ = [
    "ConversionOptions", "omml_to_own_object", "own_object_to_omml",
    "omml_semantic_hash", "convert_document", "convert_document_to_report",
    "auto_convert_on_open", "cleanup_unused_relationships",
]
