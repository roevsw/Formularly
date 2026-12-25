"""Read Formularly picture payloads back and reconcile them with a package.

Extraction understands standalone PNG/SVG files and whole OOXML packages.  In
a package it looks at every image under a ``media`` folder and at the equation
records stored in ``customXml`` parts, then produces a reconciliation report:
which equations are in step, which picture is newer than the stored record,
which record needs a fresh picture, and which equations exist only on one side.

Comparison is by meaning, not by XML: the canonical AST hash (or the stored
semantic hash when no AST is available) decides whether two copies of an
equation are the same, so a save that rewrites run formatting does not flag an
equation as edited.
"""
from __future__ import annotations

import io
import json
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple
from xml.etree import ElementTree as ET

from . import pngcodec, svg as svg_mod
from .schema import (
    PNG_KEYWORD,
    PNG_METRICS_KEYWORD,
    PayloadError,
    PicturePayload,
    SCHEMA_ID,
    compute_ast_hash,
    payload_to_record,
)

MEQ_NS = "urn:openmath:eq:1"


def payload_from_png(png: bytes, *, verify_hash: bool = True,
                     require_ast: bool = False,
                     verify_image: bool = False) -> PicturePayload:
    """Extract and validate the Formularly payload embedded in a PNG."""
    try:
        info = pngcodec.parse_png(png, verify_image=verify_image)
    except pngcodec.PNGError as exc:
        raise PayloadError(f"invalid PNG: {exc}") from exc
    raw = info.itxt.get(PNG_KEYWORD)
    if raw is None:
        raw = info.text.get(PNG_KEYWORD)
    if raw is None:
        raise PayloadError("PNG carries no Formularly equation payload")
    try:
        payload = PicturePayload.from_json_bytes(
            raw.encode("utf-8"), verify_hash=verify_hash, require_ast=require_ast
        )
    except PayloadError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise PayloadError(f"malformed PNG payload: {exc}") from exc
    # Cross-check the quick-scan metrics chunk when it is present.
    metrics_text = info.text.get(PNG_METRICS_KEYWORD) or info.itxt.get(PNG_METRICS_KEYWORD)
    if metrics_text:
        try:
            stored = json.loads(metrics_text)
        except json.JSONDecodeError as exc:
            raise PayloadError("formularly.metrics chunk is not valid JSON") from exc
        render = payload.render
        for key in ("dpi", "px_width", "px_height", "width_pt", "height_pt",
                    "depth_pt", "baseline_record_16ths", "position_halfpoints",
                    "width_emu", "height_emu", "width_twips", "height_twips"):
            if key in stored and stored[key] != render.get(key):
                raise PayloadError(
                    f"PNG metrics chunk disagrees with payload render.{key}"
                )
    # A picture whose pixel size contradicts its payload is a different render.
    if info.width != payload.render.get("px_width") or info.height != payload.render.get("px_height"):
        raise PayloadError("PNG pixel size disagrees with payload render size")
    return payload


def payload_from_bytes(data: bytes, *, verify_hash: bool = True,
                       require_ast: bool = False) -> PicturePayload:
    """Extract a payload from PNG, SVG or bare payload JSON bytes."""
    if not isinstance(data, (bytes, bytearray)):
        raise PayloadError("picture data must be bytes")
    raw = bytes(data)
    if raw.startswith(pngcodec.PNG_SIGNATURE):
        return payload_from_png(raw, verify_hash=verify_hash, require_ast=require_ast)
    stripped = raw.lstrip()
    if stripped.startswith(b"<?xml") or stripped.startswith(b"<svg") or b"<svg" in stripped[:512]:
        return svg_mod.payload_from_svg(raw, verify_hash=verify_hash, require_ast=require_ast)
    if stripped.startswith(b"{"):
        return PicturePayload.from_json_bytes(raw, verify_hash=verify_hash,
                                              require_ast=require_ast)
    raise PayloadError("unrecognised picture format")


def has_payload(data: bytes) -> bool:
    try:
        payload_from_bytes(data)
        return True
    except PayloadError:
        return False


# ---------------------------------------------------------------------------
# Package scanning
# ---------------------------------------------------------------------------
@dataclass
class FoundPicture:
    part: str
    format: str                # "png" | "svg" | ...
    payload: Optional[PicturePayload] = None
    error: Optional[str] = None

    @property
    def valid(self) -> bool:
        return self.payload is not None

    def to_dict(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {
            "part": self.part, "format": self.format, "valid": self.valid,
        }
        if self.payload is not None:
            out.update({
                "id": self.payload.id, "rev": self.payload.rev,
                "kind": self.payload.kind,
                "sha256": self.payload.sha256,
                "ast_sha256": self.payload.ast_sha256,
            })
        if self.error:
            out["error"] = self.error
        return out


@dataclass
class PackageScan:
    source: str
    pictures: List[FoundPicture] = field(default_factory=list)
    custom_records: List[Dict[str, Any]] = field(default_factory=list)
    customxml_parts: List[str] = field(default_factory=list)
    media_without_payload: List[str] = field(default_factory=list)
    errors: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "source": self.source,
            "pictures": [p.to_dict() for p in self.pictures],
            "custom_records": self.custom_records,
            "customxml_parts": self.customxml_parts,
            "media_without_payload": self.media_without_payload,
            "errors": self.errors,
        }


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""


def _json_text(el: Optional[ET.Element], default: Any) -> Any:
    if el is None:
        return default
    text = (el.text or "").strip()
    if not text:
        return default
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return default


def parse_customxml_equations(data: bytes) -> List[Dict[str, Any]]:
    """Read equation records stored in a ``meq:equations`` customXml part."""
    try:
        root = ET.fromstring(data)
    except ET.ParseError:
        return []
    if _local(root.tag) != "equations":
        return []
    records: List[Dict[str, Any]] = []
    for eq in root:
        if _local(eq.tag) != "equation":
            continue
        rec: Dict[str, Any] = {
            "id": eq.get("id") or "",
            "kind": eq.get("kind", "display"),
            "rev": int(eq.get("rev", "1") or "1"),
            "source": eq.get("source", "editor"),
            "created": eq.get("created", ""),
            "updated": eq.get("updated", ""),
            "ast": {},
            "latex": None,
            "style": {},
            "numbering": None,
            "semantic_hash": "",
            "format_hash": "",
            "anchor": {},
            "assets": {},
            "extra": {},
        }
        for child in eq:
            name = _local(child.tag)
            if name == "hashes":
                rec["semantic_hash"] = child.get("semantic", "") or ""
                rec["format_hash"] = child.get("format", "") or ""
            elif name == "ast":
                rec["ast"] = _json_text(child, {})
            elif name == "latex":
                rec["latex"] = child.text or ""
            elif name == "style":
                rec["style"] = _json_text(child, {})
            elif name == "numbering":
                rec["numbering"] = _json_text(child, None)
            elif name == "anchor":
                rec["anchor"] = _json_text(child, {})
            elif name == "assets":
                rec["assets"] = _json_text(child, {})
            elif name == "extra":
                rec["extra"] = _json_text(child, {})
            elif name == "payload":
                # The current writer stores the complete canonical payload as
                # JSON text in <feq:payload>; older packages had the separate
                # child elements handled above.
                try:
                    payload = json.loads((child.text or "").strip())
                except Exception:
                    payload = None
                if isinstance(payload, dict):
                    if isinstance(payload.get("ast"), dict):
                        rec["ast"] = payload["ast"]
                    if isinstance(payload.get("latex"), str):
                        rec["latex"] = payload["latex"]
                    if isinstance(payload.get("style"), dict):
                        rec["style"] = payload["style"]
                    if payload.get("numbering") is not None:
                        rec["numbering"] = payload["numbering"]
                    hashes = payload.get("hashes")
                    if isinstance(hashes, dict):
                        rec["semantic_hash"] = hashes.get("semantic", rec["semantic_hash"]) or rec["semantic_hash"]
                        rec["format_hash"] = hashes.get("format", rec["format_hash"]) or rec["format_hash"]
                    for key in ("anchor", "assets", "extra"):
                        if isinstance(payload.get(key), dict):
                            rec[key] = payload[key]
                    for key in ("created", "updated"):
                        if isinstance(payload.get(key), str) and payload[key]:
                            rec[key] = payload[key]
        records.append(rec)
    return records


def _is_media_part(name: str) -> bool:
    lower = name.lower()
    return "/media/" in lower and lower.endswith((".png", ".svg"))


def scan_package(source: str | Path | bytes) -> PackageScan:
    """Scan a .docx/.pptx package (or a standalone picture) for payloads."""
    if isinstance(source, (bytes, bytearray)):
        label = "<bytes>"
        raw = bytes(source)
    else:
        path = Path(source)
        label = str(path)
        raw = path.read_bytes()
    scan = PackageScan(source=label)
    if not raw.startswith(b"PK\x03\x04"):
        # Standalone image or payload file.
        fmt = "png" if raw.startswith(pngcodec.PNG_SIGNATURE) else (
            "svg" if b"<svg" in raw[:1024] else "json")
        try:
            payload = payload_from_bytes(raw)
            scan.pictures.append(FoundPicture(part=label, format=fmt, payload=payload))
        except PayloadError:
            scan.media_without_payload.append(label)
        return scan
    try:
        zf = zipfile.ZipFile(io.BytesIO(raw))
    except zipfile.BadZipFile as exc:
        scan.errors.append(f"invalid package: {exc}")
        return scan
    with zf:
        for info in zf.infolist():
            name = info.filename
            if name.endswith("/"):
                continue
            lower = name.lower()
            if lower.startswith("customxml/") and lower.endswith(".xml") and "/_rels/" not in lower:
                try:
                    data = zf.read(name)
                except Exception as exc:  # noqa: BLE001
                    scan.errors.append(f"{name}: {exc}")
                    continue
                records = parse_customxml_equations(data)
                if records:
                    scan.customxml_parts.append(name)
                    scan.custom_records.extend(records)
            elif _is_media_part(name):
                try:
                    data = zf.read(name)
                except Exception as exc:  # noqa: BLE001
                    scan.errors.append(f"{name}: {exc}")
                    continue
                fmt = "png" if lower.endswith(".png") else "svg"
                try:
                    payload = payload_from_bytes(data)
                    scan.pictures.append(FoundPicture(part=name, format=fmt, payload=payload))
                except PayloadError:
                    scan.media_without_payload.append(name)
    return scan


# ---------------------------------------------------------------------------
# Reconciliation
# ---------------------------------------------------------------------------
@dataclass
class ReconciliationEntry:
    id: str
    status: str
    action: str
    package_rev: Optional[int] = None
    picture_rev: Optional[int] = None
    comparison: Optional[str] = None
    parts: List[str] = field(default_factory=list)
    stale_parts: List[str] = field(default_factory=list)
    detail: str = ""
    record_update: Optional[Dict[str, Any]] = None
    candidates: List[Dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {
            "id": self.id, "status": self.status, "action": self.action,
            "package_rev": self.package_rev, "picture_rev": self.picture_rev,
            "comparison": self.comparison, "parts": list(self.parts),
            "stale_parts": list(self.stale_parts), "detail": self.detail,
        }
        if self.record_update is not None:
            out["record_update"] = self.record_update
        if self.candidates:
            out["candidates"] = self.candidates
        return out


@dataclass
class Reconciliation:
    source: str
    entries: List[ReconciliationEntry] = field(default_factory=list)
    errors: List[str] = field(default_factory=list)
    media_without_payload: List[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not any(e.status in ("conflict", "duplicate_conflict") for e in self.entries) \
            and not self.errors

    def by_id(self) -> Dict[str, ReconciliationEntry]:
        return {e.id: e for e in self.entries}

    def updates(self) -> Dict[str, Dict[str, Any]]:
        return {e.id: e.record_update for e in self.entries
                if e.record_update is not None}

    def render_ids(self) -> List[str]:
        return [e.id for e in self.entries
                if e.action in ("regenerate_picture", "render_picture")]

    def summary(self) -> Dict[str, int]:
        counts: Dict[str, int] = {}
        for e in self.entries:
            counts[e.status] = counts.get(e.status, 0) + 1
        return counts

    def to_dict(self) -> Dict[str, Any]:
        return {
            "source": self.source,
            "ok": self.ok,
            "summary": self.summary(),
            "entries": [e.to_dict() for e in self.entries],
            "updates": self.updates(),
            "render_ids": self.render_ids(),
            "errors": list(self.errors),
            "media_without_payload": list(self.media_without_payload),
        }


def _payload_semantic_key(payload: PicturePayload) -> str:
    """Identity of an equation's content, independent of rendering details."""
    if isinstance(payload.ast, dict) and payload.ast:
        return "ast:" + compute_ast_hash(payload.ast)
    if payload.latex is not None:
        return "latex:" + " ".join(str(payload.latex).split())
    if payload.semantic_hash:
        return "semantic:" + str(payload.semantic_hash)
    return "sha:" + str(payload.sha256)


def _semantic_compare(rec: Dict[str, Any], payload: PicturePayload) -> Tuple[str, bool]:
    """Compare a stored record with a picture payload by meaning."""
    ast_a = rec.get("ast") if isinstance(rec.get("ast"), dict) else None
    ast_b = payload.ast if isinstance(payload.ast, dict) else None
    if ast_a and ast_b:
        return "ast", compute_ast_hash(ast_a) == compute_ast_hash(ast_b)
    sem_a = str(rec.get("semantic_hash") or "")
    sem_b = str(payload.semantic_hash or "")
    if sem_a and sem_b:
        return "semantic_hash", sem_a == sem_b
    latex_a = rec.get("latex")
    latex_b = payload.latex
    if latex_a is not None and latex_b is not None:
        return "latex", " ".join(str(latex_a).split()) == " ".join(str(latex_b).split())
    return "none", False


def reconcile_scan(scan: PackageScan) -> Reconciliation:
    """Reconcile picture payloads with stored customXml records."""
    report = Reconciliation(source=scan.source, errors=list(scan.errors),
                            media_without_payload=list(scan.media_without_payload))
    pictures_by_id: Dict[str, List[FoundPicture]] = {}
    for pic in scan.pictures:
        if pic.payload is not None:
            pictures_by_id.setdefault(pic.payload.id, []).append(pic)
    records_by_id: Dict[str, Dict[str, Any]] = {}
    for rec in scan.custom_records:
        eq_id = rec.get("id")
        if eq_id:
            records_by_id[eq_id] = rec

    all_ids = sorted(set(pictures_by_id) | set(records_by_id))
    for eq_id in all_ids:
        pics = pictures_by_id.get(eq_id, [])
        rec = records_by_id.get(eq_id)
        pkg_rev = int(rec.get("rev", 1)) if rec else None

        # Collapse copies that describe the same equation revision (for
        # example an SVG and a PNG rendered at different resolutions).
        variants: Dict[Tuple[int, str], PicturePayload] = {}
        parts_by_variant: Dict[Tuple[int, str], List[str]] = {}
        for pic in pics:
            assert pic.payload is not None
            key = (pic.payload.rev, _payload_semantic_key(pic.payload))
            existing = variants.get(key)
            if existing is None:
                variants[key] = pic.payload
                parts_by_variant[key] = []
            else:
                # Prefer the higher-resolution copy as the representative.
                if (pic.payload.render.get("dpi", 0), pic.payload.render.get("px_width", 0)) > \
                        (existing.render.get("dpi", 0), existing.render.get("px_width", 0)):
                    variants[key] = pic.payload
            parts_by_variant[key].append(pic.part)
        variant_list = list(variants.values())
        variant_keys = list(variants.keys())
        if not variant_list:
            assert rec is not None
            report.entries.append(ReconciliationEntry(
                id=eq_id, status="package_only", action="render_picture",
                package_rev=pkg_rev, picture_rev=None,
                detail="stored record has no picture carrying its payload",
                record_update=None,
            ))
            continue

        newest_rev = max(p.rev for p in variant_list)
        top_keys = [k for k in variant_keys if k[0] == newest_rev]
        # Distinct equations at the same newest revision cannot be resolved
        # without asking; a different revision is a stale duplicate.
        if len(top_keys) > 1:
            report.entries.append(ReconciliationEntry(
                id=eq_id, status="duplicate_conflict", action="manual_review",
                package_rev=pkg_rev, picture_rev=newest_rev,
                parts=sorted(part for key in top_keys for part in parts_by_variant[key]),
                detail="several different pictures claim the same equation id and revision",
                candidates=[
                    {"part": sorted(parts_by_variant[key]), "rev": variants[key].rev,
                     "sha256": variants[key].sha256}
                    for key in top_keys
                ],
            ))
            continue
        top_key = top_keys[0]
        pic = variants[top_key]
        pic_parts = sorted(parts_by_variant[top_key])
        stale_parts = sorted(
            part for key in variant_keys if key != top_key
            for part in parts_by_variant[key]
        )
        if rec is None:
            report.entries.append(ReconciliationEntry(
                id=eq_id, status="picture_only", action="adopt_picture",
                package_rev=None, picture_rev=pic.rev, comparison=None,
                parts=pic_parts, stale_parts=stale_parts,
                detail="picture carries a payload that is not in the stored records",
                record_update=payload_to_record(pic),
            ))
            continue

        comparison, same = _semantic_compare(rec, pic)
        if same:
            if pkg_rev is not None and pic.rev > pkg_rev:
                status, action = "picture_newer", "use_picture"
                detail = "picture revision is newer; update the stored record"
                update = payload_to_record(pic)
            elif pkg_rev is not None and pkg_rev > pic.rev:
                status, action = "package_newer", "regenerate_picture"
                detail = "stored record is newer; regenerate the picture"
                update = None
            else:
                status, action = "in_sync", "none"
                detail = "picture and stored record agree"
                update = None
        else:
            if pkg_rev is not None and pic.rev > pkg_rev:
                status, action = "picture_newer", "use_picture"
                detail = "picture content is newer; update the stored record"
                update = payload_to_record(pic)
            elif pkg_rev is not None and pkg_rev > pic.rev:
                status, action = "package_newer", "regenerate_picture"
                detail = "stored record is newer; regenerate the picture"
                update = None
            else:
                status, action = "conflict", "conflict"
                detail = "picture and stored record have the same revision but different content"
                update = None
        report.entries.append(ReconciliationEntry(
            id=eq_id, status=status, action=action, package_rev=pkg_rev,
            picture_rev=pic.rev, comparison=comparison, parts=pic_parts,
            stale_parts=stale_parts, detail=detail, record_update=update,
        ))
    return report


def reconcile_package(source: str | Path | bytes) -> Reconciliation:
    """Scan and reconcile a package in one call."""
    return reconcile_scan(scan_package(source))
