"""Scan and validate ``.docx`` / ``.pptx`` packages that hold Formularly objects.

The validator reads a package as a zip archive, locates every owned part and
anchor, extracts each payload from its picture / OLE / customXml carrier and
checks the rules that make the format survive Word and PowerPoint:

* OPC structure: content types, relationship targets, referenced r:ids;
* payload integrity: schema, AST, hashes, derived render numbers;
* carrier agreement: PNG, SVG, OLE and customXml copies must be identical;
* anchors: identity tags and bookmarks, baseline lowering, sizes, display
  tabs and SEQ fields, PowerPoint shape names, tags and extents;
* housekeeping: orphan media/records, duplicate identities, locked content
  controls, legacy ``meq:`` tags, native OMML inside owned anchors.

Only the standard library is used so the validator runs anywhere Python runs,
including a bare Windows install.
"""
from __future__ import annotations

import io
import posixpath
import re
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple
import xml.etree.ElementTree as ET

from . import constants as C
from .anchors import (cell_text_width_twips, parse_bookmark, parse_shape_name,
                      parse_tag, tab_positions, text_width_twips)
from .canonical import canonical_json
from .containers import (PayloadError, blob_has_progid, find_payload_blobs,
                         inspect_png, inspect_svg, parse_store_xml, svg_size_pt)
from .model import is_valid_id, render_derivations, validate_payload
from .report import Issue, ValidationReport


# ===========================================================================
# Report records
# ===========================================================================

_KIND_PRIORITY = (
    "word.ole", "word.drawing", "word.anchor", "word.vml_picture",
    "ppt.ole", "ppt.picture",
    "word.sdt", "word.bookmark_number", "word.bookmark",
    "ppt.tags", "ppt.shape_name",
)


@dataclass
class PayloadHit:
    part: str
    carrier: str
    payload: Optional[Dict[str, Any]]
    id: Optional[str] = None
    rev: Optional[int] = None
    kind: Optional[str] = None
    legacy: bool = False
    error: Optional[str] = None

    def summary(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {"part": self.part, "carrier": self.carrier}
        if self.id:
            out["id"] = self.id
        if self.rev is not None:
            out["rev"] = self.rev
        if self.kind:
            out["kind"] = self.kind
        if self.legacy:
            out["legacy"] = True
        if self.error:
            out["error"] = self.error
        return out


@dataclass
class AnchorInfo:
    part: str
    kinds: Set[str] = field(default_factory=set)
    id: Optional[str] = None
    legacy_tag: bool = False
    locked: bool = False
    has_omml: bool = False
    has_picture: bool = False
    position_half_points: Optional[int] = None
    dxa_orig: Optional[int] = None
    dya_orig: Optional[int] = None
    vml_width_pt: Optional[float] = None
    vml_height_pt: Optional[float] = None
    extent_cx: Optional[int] = None
    extent_cy: Optional[int] = None
    media_parts: List[str] = field(default_factory=list)
    rel_ids: List[str] = field(default_factory=list)
    tabs: List[Tuple[str, int]] = field(default_factory=list)
    jc: Optional[str] = None
    instr_text: str = ""
    cell_width: Optional[int] = None
    descr: Optional[str] = None
    shape_name: Optional[str] = None
    tags: Dict[str, str] = field(default_factory=dict)
    grouped: bool = False
    para_key: Optional[int] = None
    alt_key: Optional[int] = None

    @property
    def anchor_kind(self) -> str:
        for kind in _KIND_PRIORITY:
            if kind in self.kinds:
                return kind
        return sorted(self.kinds)[0] if self.kinds else "unknown"

    def summary(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {"part": self.part, "anchor": self.anchor_kind,
                               "kinds": sorted(self.kinds)}
        if self.id:
            out["id"] = self.id
        for key in ("position_half_points", "dxa_orig", "dya_orig", "extent_cx", "extent_cy"):
            value = getattr(self, key)
            if value is not None:
                out[key] = value
        if self.media_parts:
            out["media"] = list(self.media_parts)
        if self.locked:
            out["locked"] = True
        if self.has_omml:
            out["contains_omml"] = True
        if self.legacy_tag:
            out["legacy_tag"] = True
        if self.tabs:
            out["tabs"] = [list(t) for t in self.tabs]
        if self.instr_text:
            out["fields"] = self.instr_text.strip()
        return out


@dataclass
class PackageReport:
    name: str = ""
    kind: str = "unknown"
    validation: ValidationReport = field(default_factory=ValidationReport)
    payloads: List[PayloadHit] = field(default_factory=list)
    anchors: List[AnchorInfo] = field(default_factory=list)
    stats: Dict[str, Any] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return self.validation.ok

    @property
    def errors(self) -> List[Issue]:
        return self.validation.errors

    @property
    def warnings(self) -> List[Issue]:
        return self.validation.warnings

    def error(self, code: str, message: str, path: str = "") -> Issue:
        return self.validation.error(code, message, path)

    def warn(self, code: str, message: str, path: str = "") -> Issue:
        return self.validation.warn(code, message, path)

    def payloads_by_id(self) -> Dict[str, List[PayloadHit]]:
        out: Dict[str, List[PayloadHit]] = {}
        for hit in self.payloads:
            if isinstance(hit.payload, dict) and is_valid_id(hit.payload.get("id")):
                out.setdefault(hit.payload["id"], []).append(hit)
        return out

    def get_payload(self, eq_id: str) -> Optional[Dict[str, Any]]:
        """The payload for ``eq_id``, preferring the picture/embedded copy over the store."""
        group = self.payloads_by_id().get(eq_id) or []
        for hit in group:
            if not hit.legacy and hit.carrier in ("png", "svg", "ole", "emf"):
                return hit.payload
        return group[0].payload if group else None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "kind": self.kind,
            "ok": self.ok,
            "errors": [i.to_dict() for i in self.validation.errors],
            "warnings": [i.to_dict() for i in self.validation.warnings],
            "info": [i.to_dict() for i in self.validation.info],
            "stats": dict(self.stats),
            "payloads": [h.summary() for h in self.payloads],
            "anchors": [a.summary() for a in self.anchors],
        }


# ===========================================================================
# XML / zip helpers
# ===========================================================================

def _split_tag(tag: Any) -> Tuple[str, str]:
    if isinstance(tag, str) and tag.startswith("{"):
        ns, local = tag[1:].split("}", 1)
        return ns, local
    return "", str(tag)


def _q(ns: str, local: str) -> str:
    return "{%s}%s" % (ns, local)


def _parent_map(root: ET.Element) -> Dict[ET.Element, ET.Element]:
    parents: Dict[ET.Element, ET.Element] = {}
    for parent in root.iter():
        for child in parent:
            parents[child] = parent
    return parents


def _ancestor(el: Optional[ET.Element], parents: Dict[ET.Element, ET.Element],
              local: str, ns: Optional[str] = None) -> Optional[ET.Element]:
    if el is None:
        return None
    cur = parents.get(el)
    while cur is not None:
        cns, cl = _split_tag(cur.tag)
        if cl == local and (ns is None or cns == ns):
            return cur
        cur = parents.get(cur)
    return None


def _int_or_none(value: Any) -> Optional[int]:
    if value is None:
        return None
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return None


_VML_PT_RE = re.compile(r"width\s*:\s*([0-9]+(?:\.[0-9]+)?)pt", re.IGNORECASE)
_VML_HT_RE = re.compile(r"height\s*:\s*([0-9]+(?:\.[0-9]+)?)pt", re.IGNORECASE)


def _parse_vml_style(style: Optional[str]) -> Tuple[Optional[float], Optional[float]]:
    if not style:
        return None, None
    mw = _VML_PT_RE.search(style)
    mh = _VML_HT_RE.search(style)
    return (float(mw.group(1)) if mw else None, float(mh.group(1)) if mh else None)


def _read_source(source: Any) -> Tuple[bytes, str]:
    if isinstance(source, (bytes, bytearray)):
        return bytes(source), ""
    if hasattr(source, "read"):
        data = source.read()
        if isinstance(data, str):
            data = data.encode("utf-8")
        return bytes(data), str(getattr(source, "name", ""))
    path = Path(source)
    return path.read_bytes(), str(path)


# ===========================================================================
# OPC parsing
# ===========================================================================

@dataclass
class Rel:
    id: str
    type: str
    target: str
    external: bool
    resolved: Optional[str]


def _source_of_rels(name: str) -> str:
    if name == "_rels/.rels":
        return ""
    directory, base = posixpath.split(name)
    if posixpath.basename(directory) == "_rels":
        src_dir = posixpath.dirname(directory)
        src_name = base[:-5] if base.endswith(".rels") else base
        return posixpath.join(src_dir, src_name) if src_dir else src_name
    return ""


def _parse_content_types(parts: Dict[str, bytes], rep: PackageReport):
    raw = parts.get("[Content_Types].xml")
    if raw is None:
        rep.error("opc.content_types_missing", "[Content_Types].xml is missing")
        return {}, {}
    try:
        root = ET.fromstring(raw)
    except ET.ParseError as exc:
        rep.error("opc.content_types_malformed", f"[Content_Types].xml is not well-formed: {exc}")
        return {}, {}
    defaults: Dict[str, str] = {}
    overrides: Dict[str, str] = {}
    for el in root:
        _, local = _split_tag(el.tag)
        if local == "Default":
            defaults[(el.get("Extension") or "").lower()] = el.get("ContentType") or ""
        elif local == "Override":
            overrides[el.get("PartName") or ""] = el.get("ContentType") or ""
    return defaults, overrides


def _content_type_of(part: str, defaults: Dict[str, str], overrides: Dict[str, str]) -> Optional[str]:
    override = overrides.get("/" + part)
    if override:
        return override
    ext = part.rsplit(".", 1)[-1].lower() if "." in part else ""
    return defaults.get(ext)


def _parse_rels(name: str, data: bytes, names: Set[str], rep: PackageReport) -> Dict[str, Rel]:
    try:
        root = ET.fromstring(data)
    except ET.ParseError as exc:
        rep.error("opc.rels_malformed", f"{name} is not well-formed: {exc}", name)
        return {}
    source = _source_of_rels(name)
    base = posixpath.dirname(source)
    out: Dict[str, Rel] = {}
    for el in root:
        _, local = _split_tag(el.tag)
        if local != "Relationship":
            continue
        rid = el.get("Id") or ""
        rtype = el.get("Type") or ""
        target = el.get("Target") or ""
        external = (el.get("TargetMode") or "") == "External"
        if not rid:
            rep.error("opc.rel_id_missing", "relationship without Id", name)
            continue
        if rid in out:
            rep.error("opc.rel_duplicate_id", f"duplicate relationship Id {rid}", name)
        resolved = None
        if not external:
            if target.startswith("/"):
                resolved = target.lstrip("/")
            elif base:
                resolved = posixpath.normpath(posixpath.join(base, target))
            else:
                resolved = posixpath.normpath(target)
            if resolved not in names:
                rep.error("opc.rel_target_missing",
                          f"relationship {rid} targets missing part {resolved!r}", name)
        out[rid] = Rel(rid, rtype, target, external, resolved)
    return out


_R_ATTRS = tuple(_q(C.R, name) for name in ("embed", "id", "link", "pict", "dm", "lo", "blip"))


def _check_r_attributes(parsed: Dict[str, ET.Element], rels_by_source: Dict[str, Dict[str, Rel]],
                        rep: PackageReport) -> None:
    for part, root in parsed.items():
        rels = rels_by_source.get(part, {})
        for el in root.iter():
            for attr in _R_ATTRS:
                value = el.get(attr)
                if value and value not in rels:
                    rep.error("opc.rel_id_dangling",
                              f"{attr.rsplit('}', 1)[-1]}={value!r} has no matching relationship", part)


# ===========================================================================
# Payload extraction
# ===========================================================================

def _hit(part: str, carrier: str, payload: Optional[Dict[str, Any]], *, legacy: bool = False,
         error: Optional[str] = None) -> PayloadHit:
    hit = PayloadHit(part=part, carrier=carrier, payload=payload, legacy=legacy, error=error)
    if isinstance(payload, dict):
        hit.id = payload.get("id") if isinstance(payload.get("id"), str) else None
        hit.rev = payload.get("rev") if isinstance(payload.get("rev"), int) else None
        hit.kind = payload.get("kind") if isinstance(payload.get("kind"), str) else None
    return hit


def _check_part_name_identity(hit: PayloadHit, rep: PackageReport) -> None:
    if not isinstance(hit.payload, dict):
        return
    match = C.MEDIA_PART_RE.match(hit.part) or C.EMBEDDING_PART_RE.match(hit.part)
    if match and hit.payload.get("id") != match.group("id"):
        rep.error("identity.part_name_mismatch",
                  f"part name carries {match.group('id')} but the payload id is {hit.payload.get('id')!r}",
                  hit.part)


def _check_png_mirrors(info: Dict[str, Any], payload: Dict[str, Any], part: str,
                       rep: PackageReport) -> None:
    eq_id = payload.get("id")
    rev = payload.get("rev")
    render = payload.get("render") if isinstance(payload.get("render"), dict) else {}
    hashes = payload.get("hashes") if isinstance(payload.get("hashes"), dict) else {}
    pairs = (
        ("id", info.get("id_mirror"), eq_id, "png.id_mirror"),
        ("rev", info.get("rev_mirror"), str(rev) if rev is not None else None, "png.rev_mirror"),
        ("baseline", info.get("baseline_mirror"),
         str(render.get("baseline_half_points")) if render.get("baseline_half_points") is not None else None,
         "png.baseline_mirror"),
        ("hash", info.get("hash_mirror"), hashes.get("payload"), "png.hash_mirror"),
    )
    for label, have, want, code in pairs:
        if want is None:
            continue
        if have is None:
            rep.warn(code + "_missing", f"PNG has no {label} text mirror", part)
        elif str(have) != str(want):
            rep.error(code + "_mismatch", f"PNG {label} mirror is {have!r}, payload says {want!r}", part)


def _extract_payloads(parts: Dict[str, bytes], rep: PackageReport) -> List[PayloadHit]:
    hits: List[PayloadHit] = []
    for name in sorted(parts):
        data = parts[name]
        media = C.MEDIA_PART_RE.match(name)
        if media:
            ext = media.group("ext")
            if ext == "png":
                try:
                    info = inspect_png(data)
                except PayloadError as exc:
                    rep.error("png.malformed", str(exc), name)
                    hits.append(_hit(name, "png", None, error=str(exc)))
                    continue
                if info["bad_crc"]:
                    rep.error("png.crc_invalid",
                              "PNG chunks with a bad CRC: " + ", ".join(info["bad_crc"]), name)
                payload = info["payload"]
                if payload is None:
                    rep.error("png.payload_missing",
                              "PNG is named as an equation picture but carries no Formularly payload", name)
                    hits.append(_hit(name, "png", None, error="payload missing"))
                    continue
                hits.append(_hit(name, "png", payload))
                _check_png_mirrors(info, payload, name, rep)
                render = payload.get("render") if isinstance(payload.get("render"), dict) else {}
                pw, ph = render.get("pixel_width"), render.get("pixel_height")
                if isinstance(pw, int) and isinstance(ph, int):
                    if abs(info["width_px"] - pw) > 1 or abs(info["height_px"] - ph) > 1:
                        rep.error("png.size_mismatch",
                                  f"PNG is {info['width_px']}x{info['height_px']} px, payload says {pw}x{ph}", name)
            elif ext == "svg":
                try:
                    info = inspect_svg(data)
                except PayloadError as exc:
                    rep.error("svg.malformed", str(exc), name)
                    hits.append(_hit(name, "svg", None, error=str(exc)))
                    continue
                payload = info["payload"]
                if payload is None:
                    rep.error("svg.payload_missing",
                              "SVG is named as an equation picture but carries no Formularly payload", name)
                    hits.append(_hit(name, "svg", None, error="payload missing"))
                    continue
                hits.append(_hit(name, "svg", payload))
                render = payload.get("render") if isinstance(payload.get("render"), dict) else {}
                w_pt, h_pt = svg_size_pt(data)
                for label, have, want in (("width", w_pt, render.get("width_pt")),
                                          ("height", h_pt, render.get("height_pt"))):
                    if have is not None and isinstance(want, (int, float)) and abs(have - float(want)) > 0.1:
                        rep.error("svg.size_mismatch",
                                  f"SVG {label} is {have:.2f}pt, payload says {want}pt", name)
                if not info.get("desc"):
                    rep.warn("svg.desc_missing", "SVG has no <desc> accessible text", name)
            elif ext == "emf":
                blobs = find_payload_blobs(data)
                if blobs:
                    hits.append(_hit(name, "emf", blobs[0]))
                else:
                    rep.warn("emf.payload_missing", "EMF carrier has no readable payload", name)
        embed = C.EMBEDDING_PART_RE.match(name)
        if embed:
            if not blob_has_progid(data):
                rep.warn("ole.progid_missing",
                         "embedded object does not contain the Formularly.Equation ProgID", name)
            blobs = find_payload_blobs(data)
            if not blobs:
                rep.error("ole.payload_missing", "embedded object carries no Formularly payload", name)
                hits.append(_hit(name, "ole", None, error="payload missing"))
            else:
                if len(blobs) > 1:
                    rep.warn("ole.multiple_payloads", "embedded object contains more than one payload", name)
                hits.append(_hit(name, "ole", blobs[0]))

    for name in sorted(parts):
        if not re.match(r"^customXml/item\d+\.xml$", name):
            continue
        data = parts[name]
        try:
            root = ET.fromstring(data)
        except ET.ParseError:
            continue
        ns, local = _split_tag(root.tag)
        if local != "equations" or ns not in (C.FEO_NS, C.LEGACY_MEQ_NS):
            continue
        try:
            store = parse_store_xml(data)
        except PayloadError as exc:
            rep.error("store.malformed", str(exc), name)
            continue
        for issue in store.issues:
            rep.validation.add(Issue(issue.code, issue.message,
                                     f"{name}:{issue.path}" if issue.path else name, issue.severity))
        for payload in store.equations:
            hits.append(_hit(name, "customXml", payload, legacy=store.legacy))
    return hits


# ===========================================================================
# Anchor scanning
# ===========================================================================

def _apply_word_paragraph(anchor: AnchorInfo, para: Optional[ET.Element],
                          parents: Dict[ET.Element, ET.Element]) -> None:
    if para is None:
        return
    if anchor.para_key is None:
        anchor.para_key = id(para)
    ppr = next((c for c in para if _split_tag(c.tag) == (C.W, "pPr")), None)
    if ppr is not None:
        tabs_el = next((c for c in ppr if _split_tag(c.tag) == (C.W, "tabs")), None)
        if tabs_el is not None:
            for tab in tabs_el:
                if _split_tag(tab.tag) != (C.W, "tab"):
                    continue
                val = tab.get(_q(C.W, "val"))
                pos = _int_or_none(tab.get(_q(C.W, "pos")))
                if val is not None and pos is not None and (val, pos) not in anchor.tabs:
                    anchor.tabs.append((val, pos))
        jc_el = next((c for c in ppr if _split_tag(c.tag) == (C.W, "jc")), None)
        if jc_el is not None:
            anchor.jc = jc_el.get(_q(C.W, "val"))
    instr: List[str] = []
    for sub in para.iter():
        sns, sl = _split_tag(sub.tag)
        if sns == C.W and sl == "instrText" and sub.text:
            instr.append(sub.text)
        elif sns == C.W and sl == "fldSimple":
            instr.append(sub.get(_q(C.W, "instr")) or "")
    if instr:
        anchor.instr_text = (anchor.instr_text + " " + " ".join(instr)).strip()
    if anchor.cell_width is None:
        tc = _ancestor(para, parents, "tc", C.W)
        if tc is not None:
            tcpr = next((c for c in tc if _split_tag(c.tag) == (C.W, "tcPr")), None)
            if tcpr is not None:
                tcw = next((c for c in tcpr if _split_tag(c.tag) == (C.W, "tcW")), None)
                if tcw is not None and tcw.get(_q(C.W, "type")) in (None, "dxa"):
                    anchor.cell_width = _int_or_none(tcw.get(_q(C.W, "w")))


def _word_run_position(run: ET.Element) -> Optional[int]:
    rpr = next((c for c in run if _split_tag(c.tag) == (C.W, "rPr")), None)
    if rpr is None:
        return None
    pos = next((c for c in rpr if _split_tag(c.tag) == (C.W, "position")), None)
    if pos is None:
        return None
    return _int_or_none(pos.get(_q(C.W, "val")))


def _new_anchor(part: str, kind: str, **fields: Any) -> AnchorInfo:
    anchor = AnchorInfo(part=part, kinds={kind})
    for key, value in fields.items():
        if value is not None:
            setattr(anchor, key, value)
    return anchor


def _scan_word_part(part: str, root: ET.Element, rels: Dict[str, Rel],
                    media_payload_by_part: Dict[str, Dict[str, Any]],
                    rep: PackageReport) -> List[AnchorInfo]:
    anchors: List[AnchorInfo] = []
    parents = _parent_map(root)
    for el in root.iter():
        ns, local = _split_tag(el.tag)
        if ns == C.W and local == "sdt":
            sdtpr = next((c for c in el if _split_tag(c.tag) == (C.W, "sdtPr")), None)
            if sdtpr is None:
                continue
            tag_el = next((c for c in sdtpr if _split_tag(c.tag) == (C.W, "tag")), None)
            if tag_el is None:
                continue
            parsed = parse_tag(tag_el.get(_q(C.W, "val")))
            if not parsed:
                continue
            eq_id, legacy = parsed
            locked = any(_split_tag(c.tag) == (C.W, "lock") for c in sdtpr)
            content = next((c for c in el if _split_tag(c.tag) == (C.W, "sdtContent")), None)
            has_omml = False
            has_picture = False
            if content is not None:
                for sub in content.iter():
                    sns, sl = _split_tag(sub.tag)
                    if sns == C.M and sl in ("oMath", "oMathPara"):
                        has_omml = True
                    if sns == C.W and sl in ("object", "drawing", "pict"):
                        has_picture = True
            anchor = _new_anchor(part, "word.sdt", id=eq_id, legacy_tag=legacy,
                                 locked=locked, has_omml=has_omml, has_picture=has_picture)
            if content is not None:
                para = next((sub for sub in content.iter() if _split_tag(sub.tag) == (C.W, "p")), None)
                _apply_word_paragraph(anchor, para, parents)
            anchors.append(anchor)
        elif ns == C.W and local == "bookmarkStart":
            parsed = parse_bookmark(el.get(_q(C.W, "name")))
            if parsed:
                eq_id, numbered = parsed
                anchor = _new_anchor(part, "word.bookmark_number" if numbered else "word.bookmark", id=eq_id)
                _apply_word_paragraph(anchor, _ancestor(el, parents, "p", C.W), parents)
                anchors.append(anchor)
        elif ns == C.O and local == "OLEObject":
            progid = el.get("ProgID") or el.get("progid") or ""
            if progid in C.PROGID_ALIASES:
                rid = el.get(_q(C.R, "id"))
                rel = rels.get(rid) if rid else None
                target = rel.resolved if rel is not None else None
                payload = media_payload_by_part.get(target) if target else None
                eq_id = payload.get("id") if isinstance(payload, dict) else None
                anchor = _new_anchor(part, "word.ole", id=eq_id)
                if rid:
                    anchor.rel_ids.append(rid)
                if target:
                    anchor.media_parts.append(target)
                anchor.has_picture = True
                run = _ancestor(el, parents, "r", C.W)
                if run is not None:
                    anchor.position_half_points = _word_run_position(run)
                obj = _ancestor(el, parents, "object", C.W)
                if obj is not None:
                    anchor.dxa_orig = _int_or_none(obj.get(_q(C.W, "dxaOrig")))
                    anchor.dya_orig = _int_or_none(obj.get(_q(C.W, "dyaOrig")))
                    shape = next((sub for sub in obj.iter() if _split_tag(sub.tag) == (C.V, "shape")), None)
                    if shape is not None:
                        anchor.vml_width_pt, anchor.vml_height_pt = _parse_vml_style(shape.get("style"))
                _apply_word_paragraph(anchor, _ancestor(el, parents, "p", C.W), parents)
                anchors.append(anchor)
            elif progid.startswith("Equation.") or progid == "DSEquations":
                rep.stats["foreign_ole"] = rep.stats.get("foreign_ole", 0) + 1
        elif ns == C.W and local == "drawing":
            inline = next((sub for sub in el.iter() if _split_tag(sub.tag) == (C.WP, "inline")), None)
            floating = None if inline is not None else next(
                (sub for sub in el.iter() if _split_tag(sub.tag) == (C.WP, "anchor")), None)
            box = inline if inline is not None else floating
            rel_ids: List[str] = []
            for sub in el.iter():
                sns, sl = _split_tag(sub.tag)
                if sns == C.A and sl == "blip":
                    rid = sub.get(_q(C.R, "embed"))
                    if rid:
                        rel_ids.append(rid)
                elif sns == C.ASVG and sl == "svgBlip":
                    rid = sub.get(_q(C.R, "embed"))
                    if rid:
                        rel_ids.append(rid)
            all_targets = [rels[r].resolved for r in rel_ids if r in rels and rels[r].resolved]
            targets = [t for t in all_targets if t in media_payload_by_part]
            if not targets and not any(C.MEDIA_PART_RE.match(t or "") for t in all_targets):
                continue
            ids = [media_payload_by_part[t]["id"] for t in targets
                   if isinstance(media_payload_by_part[t].get("id"), str)]
            if len(set(ids)) > 1:
                rep.error("anchor.payload_conflict",
                          f"drawing references pictures with different ids: {sorted(set(ids))}", part)
            anchor = _new_anchor(part, "word.anchor" if floating is not None else "word.drawing",
                                 id=ids[0] if ids else None)
            anchor.rel_ids.extend(rel_ids)
            anchor.media_parts.extend(all_targets)
            anchor.has_picture = True
            if box is not None:
                ext = next((sub for sub in box.iter() if _split_tag(sub.tag) == (C.WP, "extent")), None)
                if ext is not None:
                    anchor.extent_cx = _int_or_none(ext.get("cx"))
                    anchor.extent_cy = _int_or_none(ext.get("cy"))
                docpr = next((sub for sub in box.iter() if _split_tag(sub.tag) == (C.WP, "docPr")), None)
                if docpr is not None:
                    anchor.descr = docpr.get("descr") or docpr.get("title")
                    anchor.shape_name = docpr.get("name")
            run = _ancestor(el, parents, "r", C.W)
            if run is not None:
                anchor.position_half_points = _word_run_position(run)
            _apply_word_paragraph(anchor, _ancestor(el, parents, "p", C.W), parents)
            alt = _ancestor(el, parents, "AlternateContent", C.MC)
            if alt is not None:
                anchor.alt_key = id(alt)
            anchors.append(anchor)
        elif ns == C.W and local == "pict":
            if _ancestor(el, parents, "object", C.W) is not None:
                continue
            rids = [sub.get(_q(C.R, "id")) for sub in el.iter()
                    if _split_tag(sub.tag) == (C.V, "imagedata") and sub.get(_q(C.R, "id"))]
            targets = [rels[r].resolved for r in rids if r in rels and rels[r].resolved]
            ids = [media_payload_by_part[t]["id"] for t in targets
                   if isinstance(media_payload_by_part.get(t), dict)
                   and isinstance(media_payload_by_part[t].get("id"), str)]
            if not ids and not any(C.MEDIA_PART_RE.match(t or "") for t in targets):
                continue
            anchor = _new_anchor(part, "word.vml_picture", id=ids[0] if ids else None)
            anchor.rel_ids.extend(r for r in rids if r)
            anchor.media_parts.extend(targets)
            anchor.has_picture = True
            run = _ancestor(el, parents, "r", C.W)
            if run is not None:
                anchor.position_half_points = _word_run_position(run)
            _apply_word_paragraph(anchor, _ancestor(el, parents, "p", C.W), parents)
            alt = _ancestor(el, parents, "AlternateContent", C.MC)
            if alt is not None:
                anchor.alt_key = id(alt)
            anchors.append(anchor)
    return anchors


def _ppt_tags(part: str, parts: Dict[str, bytes], cache: Dict[str, Dict[str, str]],
              rep: PackageReport) -> Dict[str, str]:
    if part in cache:
        return cache[part]
    out: Dict[str, str] = {}
    try:
        root = ET.fromstring(parts[part])
    except (ET.ParseError, KeyError):
        rep.error("ppt.tags_malformed", "tags part is not well-formed XML", part)
        cache[part] = out
        return out
    for el in root.iter():
        if _split_tag(el.tag) == (C.P, "tag"):
            name = el.get("name")
            if name:
                out[name] = el.get("val") or ""
    cache[part] = out
    return out


def _scan_ppt_part(part: str, root: ET.Element, rels: Dict[str, Rel],
                   parts: Dict[str, bytes], media_payload_by_part: Dict[str, Dict[str, Any]],
                   rep: PackageReport, tags_cache: Dict[str, Dict[str, str]]) -> List[AnchorInfo]:
    anchors: List[AnchorInfo] = []
    parents = _parent_map(root)
    for el in root.iter():
        ns, local = _split_tag(el.tag)
        if ns != C.P or local not in ("pic", "graphicFrame", "sp"):
            continue
        cur = parents.get(el)
        nested = False
        grouped = False
        while cur is not None:
            cns, cl = _split_tag(cur.tag)
            if cns == C.P and cl in ("pic", "graphicFrame", "oleObj"):
                nested = True
                break
            if cns == C.P and cl == "grpSp":
                grouped = True
            if cns == C.P and cl == "spTree":
                break
            cur = parents.get(cur)
        if nested:
            continue

        cnv = next((sub for sub in el.iter() if _split_tag(sub.tag) == (C.P, "cNvPr")), None)
        name = cnv.get("name") if cnv is not None else None
        descr = cnv.get("descr") if cnv is not None else None

        tags: Dict[str, str] = {}
        tags_rid = None
        tags_el = next((sub for sub in el.iter() if _split_tag(sub.tag) == (C.P, "tags")), None)
        if tags_el is not None:
            tags_rid = tags_el.get(_q(C.R, "id"))
            rel = rels.get(tags_rid) if tags_rid else None
            if rel is not None and rel.resolved and rel.resolved in parts:
                tags = _ppt_tags(rel.resolved, parts, tags_cache, rep)

        rel_ids: List[Tuple[str, str]] = []
        progids: List[str] = []
        has_omml = False
        for sub in el.iter():
            sns, sl = _split_tag(sub.tag)
            if sns == C.A and sl == "blip":
                rid = sub.get(_q(C.R, "embed"))
                if rid:
                    rel_ids.append(("blip", rid))
            elif sns == C.ASVG and sl == "svgBlip":
                rid = sub.get(_q(C.R, "embed"))
                if rid:
                    rel_ids.append(("svg", rid))
            elif sns == C.P and sl == "oleObj":
                rid = sub.get(_q(C.R, "id"))
                if rid:
                    rel_ids.append(("ole", rid))
                pid = sub.get("progId") or sub.get("ProgID")
                if pid:
                    progids.append(pid)
            elif sns == C.A14 and sl == "m":
                has_omml = True
            elif sns == C.M and sl in ("oMath", "oMathPara"):
                has_omml = True

        targets = [rels[rid].resolved for _, rid in rel_ids
                   if rid in rels and rels[rid].resolved]
        name_id = parse_shape_name(name)
        tag_id = tags.get(C.PPT_TAG_ID) or next((tags[k] for k in C.LEGACY_PPT_TAG_IDS if k in tags), None)
        if tag_id is not None and not is_valid_id(tag_id):
            tag_id = None
        payload_ids = [media_payload_by_part[t]["id"] for t in targets
                       if isinstance(media_payload_by_part.get(t), dict)
                       and isinstance(media_payload_by_part[t].get("id"), str)]
        own_ole = any(pid in C.PROGID_ALIASES for pid in progids)
        if not (name_id or tag_id or payload_ids or own_ole):
            for pid in progids:
                if pid.startswith("Equation.") or pid == "DSEquations":
                    rep.stats["foreign_ole"] = rep.stats.get("foreign_ole", 0) + 1
            continue

        ids = {x for x in [name_id, tag_id, *payload_ids] if x}
        if len(ids) > 1:
            rep.error("ppt.identity_conflict",
                      f"shape identity disagrees: name={name_id!r} tag={tag_id!r} media={sorted(set(payload_ids))}",
                      part)
        eq_id = name_id or tag_id or (payload_ids[0] if payload_ids else None)
        if own_ole:
            kind = "ppt.ole"
        elif targets:
            kind = "ppt.picture"
        elif tag_id:
            kind = "ppt.tags"
        else:
            kind = "ppt.shape_name"
        anchor = _new_anchor(part, kind, id=eq_id, descr=descr, shape_name=name, grouped=grouped)
        anchor.tags = dict(tags)
        anchor.media_parts = targets
        anchor.rel_ids = [rid for _, rid in rel_ids]
        if tags_rid:
            anchor.rel_ids.append(tags_rid)
        anchor.has_picture = bool(targets)
        anchor.has_omml = has_omml
        alt = _ancestor(el, parents, "AlternateContent", C.MC)
        if alt is not None:
            anchor.alt_key = id(alt)

        xfrm = next((sub for sub in el.iter()
                     if _split_tag(sub.tag) in ((C.P, "xfrm"), (C.A, "xfrm"))), None)
        if xfrm is not None:
            ext = next((sub for sub in xfrm if _split_tag(sub.tag) == (C.A, "ext")), None)
            if ext is not None:
                anchor.extent_cx = _int_or_none(ext.get("cx"))
                anchor.extent_cy = _int_or_none(ext.get("cy"))
        anchors.append(anchor)
    return anchors


_OBJECT_KINDS = frozenset({
    "word.ole", "word.drawing", "word.anchor", "word.vml_picture",
    "ppt.ole", "ppt.picture",
})


def _merge_into(target: AnchorInfo, other: AnchorInfo) -> None:
    target.kinds |= other.kinds
    target.legacy_tag = target.legacy_tag or other.legacy_tag
    target.locked = target.locked or other.locked
    target.has_omml = target.has_omml or other.has_omml
    target.has_picture = target.has_picture or other.has_picture
    target.grouped = target.grouped or other.grouped
    for name in ("position_half_points", "dxa_orig", "dya_orig", "vml_width_pt",
                 "vml_height_pt", "extent_cx", "extent_cy", "jc", "cell_width",
                 "descr", "shape_name", "para_key", "alt_key"):
        if getattr(target, name) is None and getattr(other, name) is not None:
            setattr(target, name, getattr(other, name))
    for item in other.media_parts:
        if item not in target.media_parts:
            target.media_parts.append(item)
    for item in other.rel_ids:
        if item not in target.rel_ids:
            target.rel_ids.append(item)
    if not target.tabs and other.tabs:
        target.tabs = list(other.tabs)
    if not target.instr_text and other.instr_text:
        target.instr_text = other.instr_text
    for key, value in other.tags.items():
        target.tags.setdefault(key, value)


def _merge_anchors(raw: Iterable[AnchorInfo]) -> List[AnchorInfo]:
    """Attach identity wrappers to the object anchor they describe.

    A picture/embedded object is one anchor; a surrounding content control, a
    bookmark or a PowerPoint tag describes the same object and merges into it
    by part and id (and paragraph when there is a choice).  Two separate
    objects carrying the same id stay separate so the duplicate check sees
    them.
    """
    objects: List[AnchorInfo] = []
    wrappers: List[AnchorInfo] = []
    for anchor in raw:
        if anchor.id and (anchor.kinds & _OBJECT_KINDS):
            anchor.media_parts = list(dict.fromkeys(anchor.media_parts))
            twin = None
            if anchor.alt_key is not None:
                twin = next((o for o in objects
                             if o.id == anchor.id and o.part == anchor.part
                             and o.alt_key == anchor.alt_key), None)
            if twin is not None:
                _merge_into(twin, anchor)
            else:
                objects.append(anchor)
        elif anchor.id:
            wrappers.append(anchor)
        else:
            objects.append(anchor)
    leftovers: List[AnchorInfo] = []
    for wrapper in wrappers:
        candidates = [o for o in objects if o.id == wrapper.id and o.part == wrapper.part]
        if not candidates:
            leftovers.append(wrapper)
            continue
        target = next((o for o in candidates
                       if wrapper.para_key is not None and o.para_key == wrapper.para_key),
                      candidates[0])
        _merge_into(target, wrapper)
    by_key: Dict[Tuple[str, str], AnchorInfo] = {}
    for wrapper in leftovers:
        key = (wrapper.part, wrapper.id or "")
        if key in by_key:
            _merge_into(by_key[key], wrapper)
        else:
            by_key[key] = wrapper
    out = objects + list(by_key.values())
    out.sort(key=lambda a: (a.part, a.id or ""))
    return out


# ===========================================================================
# Cross checks
# ===========================================================================

def _document_text_width(parsed: Dict[str, ET.Element]) -> int:
    root = parsed.get("word/document.xml")
    if root is None:
        return text_width_twips()
    sects = [el for el in root.iter() if _split_tag(el.tag) == (C.W, "sectPr")]
    if not sects:
        return text_width_twips()
    sect = sects[-1]
    pg_sz = next((c for c in sect if _split_tag(c.tag) == (C.W, "pgSz")), None)
    pg_mar = next((c for c in sect if _split_tag(c.tag) == (C.W, "pgMar")), None)
    width = _int_or_none(pg_sz.get(_q(C.W, "w"))) if pg_sz is not None else None
    left = _int_or_none(pg_mar.get(_q(C.W, "left"))) if pg_mar is not None else None
    right = _int_or_none(pg_mar.get(_q(C.W, "right"))) if pg_mar is not None else None
    return text_width_twips(width, left, right)


def _word_compatibility_mode(parts: Dict[str, bytes], parsed: Dict[str, ET.Element]) -> Optional[str]:
    root = parsed.get("word/settings.xml")
    if root is None:
        raw = parts.get("word/settings.xml")
        if raw is None:
            return None
        try:
            root = ET.fromstring(raw)
        except ET.ParseError:
            return None
    for el in root.iter():
        if _split_tag(el.tag) == (C.W, "compatSetting") and el.get(_q(C.W, "name")) == "compatibilityMode":
            return el.get(_q(C.W, "val"))
    return None


def _check_anchor(anchor: AnchorInfo, payload: Dict[str, Any], rep: PackageReport,
                  word_text_width: int) -> None:
    eq_id = payload.get("id")
    render = payload.get("render") if isinstance(payload.get("render"), dict) else {}
    numbers = render_derivations(render)
    hashes = payload.get("hashes") if isinstance(payload.get("hashes"), dict) else {}
    kind = payload.get("kind")

    if anchor.has_omml:
        rep.error("anchor.contains_omml",
                  "an owned anchor contains native OMML; Word/PowerPoint would open their own editor", anchor.part)
    if anchor.locked:
        rep.error("anchor.locked_control",
                  "an owned anchor sits in a locked content control", anchor.part)
    if anchor.legacy_tag:
        rep.warn("anchor.legacy_tag",
                 "legacy meq: content-control tag; rewrite as eqe:v1:<id> on save", anchor.part)
    if anchor.part.startswith("word/") and not anchor.has_picture and not (anchor.kinds & _OBJECT_KINDS):
        rep.warn("anchor.no_picture", "identity wrapper contains no Formularly picture", anchor.part)

    if anchor.part.startswith("word/"):
        if anchor.position_half_points is not None or anchor.kinds & {
                "word.ole", "word.drawing", "word.anchor", "word.vml_picture"}:
            want_pos = numbers.get("baseline_half_points")
            if kind == "inline":
                if anchor.position_half_points is None:
                    if want_pos not in (None, 0):
                        rep.error("anchor.baseline_missing",
                                  f"inline equation is not lowered by w:position {want_pos}", anchor.part)
                elif want_pos is not None and anchor.position_half_points != want_pos:
                    rep.error("anchor.baseline_mismatch",
                              f"w:position is {anchor.position_half_points}, expected {want_pos}", anchor.part)
            elif kind == "display" and anchor.position_half_points not in (None, 0):
                rep.warn("anchor.display_lowered",
                         f"display equation run carries w:position {anchor.position_half_points}", anchor.part)
        if anchor.dxa_orig is not None and "width_twips" in numbers and anchor.dxa_orig != numbers["width_twips"]:
            rep.error("anchor.orig_size_mismatch",
                      f"w:dxaOrig is {anchor.dxa_orig}, expected {numbers['width_twips']}", anchor.part)
        if anchor.dya_orig is not None and "height_twips" in numbers and anchor.dya_orig != numbers["height_twips"]:
            rep.error("anchor.orig_size_mismatch",
                      f"w:dyaOrig is {anchor.dya_orig}, expected {numbers['height_twips']}", anchor.part)
        for label, have, want in (("width", anchor.vml_width_pt, render.get("width_pt")),
                                  ("height", anchor.vml_height_pt, render.get("height_pt"))):
            if have is not None and isinstance(want, (int, float)) and abs(have - float(want)) > 0.05:
                rep.error("anchor.vml_size_mismatch",
                          f"VML {label} is {have}pt, payload says {want}pt", anchor.part)
        if anchor.extent_cx is not None and "width_emu" in numbers and anchor.extent_cx != numbers["width_emu"]:
            rep.error("anchor.extent_mismatch",
                      f"wp:extent cx is {anchor.extent_cx}, expected {numbers['width_emu']}", anchor.part)
        if anchor.extent_cy is not None and "height_emu" in numbers and anchor.extent_cy != numbers["height_emu"]:
            rep.error("anchor.extent_mismatch",
                      f"wp:extent cy is {anchor.extent_cy}, expected {numbers['height_emu']}", anchor.part)

        if kind == "display" and (anchor.instr_text or anchor.tabs or anchor.jc):
            numbering = payload.get("numbering") if isinstance(payload.get("numbering"), dict) else {}
            numbered = bool(numbering.get("enabled") or numbering.get("bookmark") or numbering.get("template"))
            content = None
            if anchor.cell_width is not None:
                content = cell_text_width_twips(anchor.cell_width)
            else:
                content = word_text_width
            if numbered and content:
                centre, right = tab_positions(content)
                has_centre = any(val == "center" and abs(pos - centre) <= 2 for val, pos in anchor.tabs)
                has_right = any(val == "right" and abs(pos - right) <= 2 for val, pos in anchor.tabs)
                if not (has_centre and has_right):
                    rep.error("anchor.display_tabs_missing",
                              f"numbered display equation needs centre tab {centre} and right tab {right}", anchor.part)
                seq = numbering.get("seq_name") or numbering.get("seq") or "Equation"
                if not re.search(r"\bSEQ\s+%s\b" % re.escape(seq), anchor.instr_text):
                    rep.error("anchor.seq_field_missing",
                              f"numbered display equation has no SEQ {seq} field", anchor.part)
                if "word.bookmark_number" not in anchor.kinds:
                    rep.error("anchor.number_bookmark_missing",
                              "numbered display equation has no number bookmark", anchor.part)
            elif not numbered:
                centred = anchor.jc == "center" or any(val == "center" for val, _ in anchor.tabs)
                if not centred:
                    rep.warn("anchor.display_not_centred",
                             "display equation paragraph is neither centred nor centre-tabbed", anchor.part)
    elif anchor.part.startswith("ppt/"):
        if not anchor.grouped:
            if anchor.extent_cx is not None and "width_emu" in numbers and anchor.extent_cx != numbers["width_emu"]:
                rep.error("anchor.extent_mismatch",
                          f"a:ext cx is {anchor.extent_cx}, expected {numbers['width_emu']}", anchor.part)
            if anchor.extent_cy is not None and "height_emu" in numbers and anchor.extent_cy != numbers["height_emu"]:
                rep.error("anchor.extent_mismatch",
                          f"a:ext cy is {anchor.extent_cy}, expected {numbers['height_emu']}", anchor.part)
            if anchor.extent_cx is None or anchor.extent_cy is None:
                rep.warn("anchor.extent_missing", "equation shape has no extent", anchor.part)
        if not anchor.descr:
            rep.warn("ppt.alt_text_missing", "equation shape has no alt text (descr)", anchor.part)
        if isinstance(anchor.shape_name, str) and anchor.shape_name.startswith(C.SHAPE_NAME_PREFIX):
            if anchor.shape_name != C.SHAPE_NAME_PREFIX + str(eq_id):
                rep.error("ppt.shape_name_mismatch",
                          f"shape name is {anchor.shape_name!r}", anchor.part)
        if anchor.tags:
            if C.PPT_TAG_REV in anchor.tags and str(payload.get("rev")) != anchor.tags[C.PPT_TAG_REV]:
                rep.error("ppt.tag_rev_mismatch",
                          f"FEQ_REV tag is {anchor.tags[C.PPT_TAG_REV]!r}, payload rev is {payload.get('rev')!r}",
                          anchor.part)
            if C.PPT_TAG_HASH in anchor.tags and hashes.get("payload") != anchor.tags[C.PPT_TAG_HASH]:
                rep.error("ppt.tag_hash_mismatch", "FEQ_HASH tag disagrees with the payload hash", anchor.part)
            if C.PPT_TAG_ID not in anchor.tags and not any(k in anchor.tags for k in C.LEGACY_PPT_TAG_IDS):
                rep.warn("ppt.tag_missing", "shape tags exist but carry no equation id", anchor.part)


def _check_content_types(parts: Dict[str, bytes], defaults: Dict[str, str], overrides: Dict[str, str],
                         rep: PackageReport) -> None:
    for name in sorted(parts):
        if name == "[Content_Types].xml":
            continue
        ct = _content_type_of(name, defaults, overrides)
        if ct is None:
            rep.error("opc.content_type_missing", f"part {name} has no content type", name)
            continue
        media = C.MEDIA_PART_RE.match(name)
        if media:
            want = {"png": C.CT_PNG, "svg": C.CT_SVG}.get(media.group("ext"))
            if want and ct != want:
                rep.error("opc.content_type_wrong",
                          f"{name} has content type {ct!r}, expected {want!r}", name)
        if C.EMBEDDING_PART_RE.match(name) and ct != C.CT_OLE:
            rep.error("opc.content_type_wrong", f"{name} has content type {ct!r}, expected {C.CT_OLE!r}", name)
        if re.match(r"^ppt/tags/tag\d+\.xml$", name) and ct != C.CT_TAGS:
            rep.error("opc.content_type_wrong", f"{name} has content type {ct!r}, expected {C.CT_TAGS!r}", name)
        if re.match(r"^customXml/itemProps\d+\.xml$", name) and ct != C.CT_CUSTOM_XML_PROPS:
            rep.error("opc.content_type_wrong",
                      f"{name} has content type {ct!r}, expected {C.CT_CUSTOM_XML_PROPS!r}", name)


def _check_store_links(parts: Dict[str, bytes], rels_by_source: Dict[str, Dict[str, Rel]],
                       rep: PackageReport, kind: str,
                       defaults: Optional[Dict[str, str]] = None,
                       overrides: Optional[Dict[str, str]] = None) -> None:
    store_parts = []
    for name in parts:
        if not re.match(r"^customXml/item\d+\.xml$", name):
            continue
        try:
            root = ET.fromstring(parts[name])
        except ET.ParseError:
            continue
        ns, local = _split_tag(root.tag)
        if local == "equations" and ns in (C.FEO_NS, C.LEGACY_MEQ_NS):
            store_parts.append(name)
            if defaults is not None and overrides is not None:
                ct = _content_type_of(name, defaults, overrides)
                if ct not in ("application/xml", "text/xml"):
                    rep.error("opc.content_type_wrong",
                              f"{name} has content type {ct!r}, expected 'application/xml'", name)
    host_part = "word/document.xml" if kind == "docx" else "ppt/presentation.xml" if kind == "pptx" else None
    for store in store_parts:
        index = re.match(r"^customXml/item(\d+)\.xml$", store).group(1)
        props = f"customXml/itemProps{index}.xml"
        rels = rels_by_source.get(store, {})
        if props in parts:
            if not any(rel.type == C.RT_CUSTOM_XML_PROPS and rel.resolved == props for rel in rels.values()):
                rep.warn("store.item_props_relationship_missing",
                         f"{store} has no relationship to {props}", store)
        else:
            rep.warn("store.item_props_missing", f"{store} has no itemProps part", store)
        if host_part is not None:
            host_rels = rels_by_source.get(host_part, {})
            if not any(rel.resolved == store for rel in host_rels.values()):
                rep.warn("store.unlinked", f"{store} is not related from {host_part}", store)


# ===========================================================================
# Entry point
# ===========================================================================

def scan_package(source: Any, *, name: str = "") -> PackageReport:
    """Scan and validate one package (path, bytes or binary file object)."""
    data, source_name = _read_source(source)
    rep = PackageReport(name=name or source_name)
    if not data.startswith(b"PK"):
        rep.error("package.not_zip", "file is not a zip archive")
        return rep
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            parts = {info.filename: zf.read(info.filename)
                     for info in zf.infolist() if not info.filename.endswith("/")}
    except (zipfile.BadZipFile, OSError, RuntimeError) as exc:
        rep.error("package.not_zip", f"cannot open zip archive: {exc}")
        return rep

    names = set(parts)
    if "word/document.xml" in names:
        rep.kind = "docx"
    elif "ppt/presentation.xml" in names:
        rep.kind = "pptx"
    else:
        rep.kind = "unknown"
        rep.error("package.kind", "neither word/document.xml nor ppt/presentation.xml is present")
    rep.stats["parts"] = len(parts)

    defaults, overrides = _parse_content_types(parts, rep)
    _check_content_types(parts, defaults, overrides, rep)

    rels_by_source: Dict[str, Dict[str, Rel]] = {}
    for part_name in sorted(parts):
        if part_name.endswith(".rels"):
            rels_by_source[_source_of_rels(part_name)] = _parse_rels(
                part_name, parts[part_name], names, rep)

    parsed: Dict[str, ET.Element] = {}
    for part_name in sorted(parts):
        if not part_name.endswith(".xml") or part_name == "[Content_Types].xml":
            continue
        if not part_name.startswith(("word/", "ppt/", "customXml/")):
            continue
        try:
            parsed[part_name] = ET.fromstring(parts[part_name])
        except ET.ParseError as exc:
            rep.error("xml.malformed", f"part is not well-formed XML: {exc}", part_name)
    _check_r_attributes(parsed, rels_by_source, rep)

    # --- payloads ---------------------------------------------------------
    hits = _extract_payloads(parts, rep)
    rep.payloads = hits
    media_payload_by_part: Dict[str, Dict[str, Any]] = {}
    for hit in hits:
        if hit.carrier in ("png", "svg", "ole", "emf") and isinstance(hit.payload, dict):
            media_payload_by_part[hit.part] = hit.payload
        _check_part_name_identity(hit, rep)

    media_parts = set(parts)
    for hit in hits:
        if not isinstance(hit.payload, dict):
            continue
        host = "word" if hit.part.startswith("word/") else "powerpoint" if hit.part.startswith("ppt/") else None
        context = {
            "host": host,
            "carrier_part": hit.part if hit.carrier in ("png", "svg", "ole", "emf") else None,
            "media_parts": media_parts,
        }
        vr = validate_payload(hit.payload, strict=not hit.legacy, context=context)
        for issue in vr.errors + vr.warnings + vr.info:
            where = f"{hit.part}:{issue.path}" if issue.path else hit.part
            rep.validation.add(Issue(issue.code, issue.message, where, issue.severity))

    # carrier agreement
    by_id = rep.payloads_by_id()
    for eq_id, group in by_id.items():
        forms: Dict[str, List[str]] = {}
        for hit in group:
            if hit.legacy:
                continue
            try:
                key = canonical_json(hit.payload)
            except Exception:  # noqa: BLE001 - validation already reported serialisation problems
                continue
            forms.setdefault(key, []).append(hit.part)
        if len(forms) > 1:
            detail = " | ".join("+".join(parts_) for parts_ in forms.values())
            rep.error("payload.carrier_mismatch", f"carriers disagree for {eq_id}: {detail}", eq_id)
        if any(hit.carrier == "customXml" for hit in group) and not any(
                hit.carrier in ("png", "svg", "ole", "emf") for hit in group):
            rep.warn("store.orphan_record",
                     f"{eq_id} exists only in customXml; no picture or embedded object carries it", eq_id)

    # --- anchors ----------------------------------------------------------
    raw_anchors: List[AnchorInfo] = []
    tags_cache: Dict[str, Dict[str, str]] = {}
    for part_name in sorted(parsed):
        root = parsed[part_name]
        rels = rels_by_source.get(part_name, {})
        if rep.kind == "docx" and part_name.startswith("word/") and part_name not in (
                "word/styles.xml", "word/settings.xml", "word/webSettings.xml",
                "word/fontTable.xml", "word/numbering.xml") and not part_name.startswith("word/theme/"):
            raw_anchors.extend(_scan_word_part(part_name, root, rels, media_payload_by_part, rep))
        elif rep.kind == "pptx" and part_name.startswith("ppt/") and (
                part_name.startswith(("ppt/slides/", "ppt/slideLayouts/", "ppt/slideMasters/",
                                      "ppt/notesSlides/", "ppt/notesMasters/", "ppt/handoutMasters/"))):
            raw_anchors.extend(_scan_ppt_part(part_name, root, rels, parts,
                                              media_payload_by_part, rep, tags_cache))
    anchors = _merge_anchors(raw_anchors)
    rep.anchors = anchors

    word_text_width = _document_text_width(parsed)
    anchors_per_id: Dict[str, List[AnchorInfo]] = {}
    for anchor in anchors:
        if not anchor.id:
            if anchor.kinds & {"word.ole", "ppt.ole"}:
                rep.error("anchor.payload_missing",
                          "embedded Formularly object has no readable payload", anchor.part)
            continue
        anchors_per_id.setdefault(anchor.id, []).append(anchor)
        group = by_id.get(anchor.id)
        payload = None
        if group:
            for hit in group:
                if not hit.legacy and hit.carrier in ("png", "svg", "ole", "emf"):
                    payload = hit.payload
                    break
            if payload is None:
                payload = group[0].payload
        if not isinstance(payload, dict):
            rep.error("anchor.missing_payload", f"anchor references {anchor.id} but no carrier holds it", anchor.part)
            continue
        _check_anchor(anchor, payload, rep, word_text_width)

    for eq_id, group in anchors_per_id.items():
        unique_parts = sorted({a.part for a in group})
        if len(group) > 1:
            rep.error("identity.duplicate_anchor",
                      f"{eq_id} is anchored {len(group)} times: " + ", ".join(unique_parts), eq_id)
    for eq_id in by_id:
        if eq_id not in anchors_per_id:
            rep.warn("identity.orphan_payload",
                     f"{eq_id} has a stored payload but no anchor references it", eq_id)

    _check_store_links(parts, rels_by_source, rep, rep.kind, defaults, overrides)

    # --- statistics -------------------------------------------------------
    compat = _word_compatibility_mode(parts, parsed) if rep.kind == "docx" else None
    rep.stats["compatibility_mode"] = compat
    if rep.kind == "docx" and by_id and compat != "15":
        rep.warn("word.compatibility_mode",
                 f"word/settings.xml compatibilityMode is {compat!r}; generated files use 15", "word/settings.xml")

    legacy_omml = 0
    for part_name, root in parsed.items():
        if not part_name.startswith(("word/", "ppt/")):
            continue
        parents = _parent_map(root)
        for el in root.iter():
            ns, local = _split_tag(el.tag)
            if ns == C.M and local == "oMathPara":
                legacy_omml += 1
            elif ns == C.M and local == "oMath":
                parent = parents.get(el)
                if parent is None or _split_tag(parent.tag) != (C.M, "oMathPara"):
                    legacy_omml += 1
    rep.stats["legacy_omml"] = legacy_omml
    rep.stats["equations"] = len(by_id)
    rep.stats["anchors"] = len([a for a in anchors if a.id])
    rep.stats["png_carriers"] = sum(1 for h in hits if h.carrier == "png" and h.payload)
    rep.stats["svg_carriers"] = sum(1 for h in hits if h.carrier == "svg" and h.payload)
    rep.stats["ole_carriers"] = sum(1 for h in hits if h.carrier == "ole" and h.payload)
    rep.stats["store_records"] = sum(1 for h in hits if h.carrier == "customXml")
    rep.stats["legacy_tags"] = sum(1 for a in anchors if a.legacy_tag)
    rep.stats["locked_controls"] = sum(1 for a in anchors if a.locked)
    rep.stats.setdefault("foreign_ole", 0)
    return rep


def validate_package(source: Any, *, name: str = "") -> PackageReport:
    """Alias with a verb that reads naturally at call sites."""
    return scan_package(source, name=name)


def payloads_in_package(source: Any) -> List[Dict[str, Any]]:
    """Every distinct payload dictionary found in the package, in part order."""
    report = scan_package(source)
    seen: Set[str] = set()
    out: List[Dict[str, Any]] = []
    for hit in report.payloads:
        if not isinstance(hit.payload, dict):
            continue
        key = canonical_json(hit.payload)
        if key not in seen:
            seen.add(key)
            out.append(hit.payload)
    return out
