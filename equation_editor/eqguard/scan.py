"""Scan a .docx/.pptx package for Formularly equation objects and unsafe content.

The scanner never raises for hostile input: every failure becomes a
:class:`~eqguard.quarantine.Finding` with a stable code and, when a
:class:`~eqguard.quarantine.QuarantineSink` is supplied, the rejected bytes are
copied into quarantine.  Valid own payloads become trusted
:class:`~eqguard.quarantine.EquationCandidate` records; foreign equation
formats (legacy OMML, DSMT OLE, metafiles) are reported but do not block
the package.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .canonical import PayloadVerdict, parse_json_payload, verify_record
from .errors import ArchiveError, ImageError, PayloadError, QuarantineError, SvgError, XMLSecurityError
from .limits import IntakeLimits, XMLLimits, DEFAULT_LIMITS
from .pngsafe import extract_png_payloads
from .quarantine import EquationCandidate, PackageReport, QuarantineSink
from .svgsafe import extract_svg_payloads
from .xmlsafe import check_xml, local_name, namespace_of, parse_xml, walk_xml
from .ziputil import (
    BoundedPackage, open_package, resolve_target, source_from_rels, validate_part_name,
)

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
M_NS = "http://schemas.openxmlformats.org/officeDocument/2006/math"
P_NS = "http://schemas.openxmlformats.org/presentationml/2006/main"
A_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"
R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PR_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
CT_NS = "http://schemas.openxmlformats.org/package/2006/content-types"
MEQ_NS = "urn:openmath:eq:1"
EQE_NS_PREFIX = "urn:eqe:equation:v1:"
TAG_PREFIX = "eqe:v1:"

OLE_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
OLE_CONTENT_TYPE = "application/vnd.openxmlformats-officedocument.oleObject"
_FLOW_PART_RE = re.compile(
    r"^(word/(document|header\d*|footer\d*|footnotes|endnotes|comments)\.xml"
    r"|ppt/(slides/slide\d+|notesSlides/notesSlide\d+|slideLayouts/slideLayout\d+"
    r"|slideMasters/slideMaster\d+|notesMasters/notesMaster\d+)\.xml)$"
)
_CUSTOMXML_RE = re.compile(r"^customxml/item\d+\.xml$", re.IGNORECASE)
_ANCHOR_RE = re.compile(r"eqe:v1:([A-Za-z0-9_.:-]+)")
_MEQ_TAG_RE = re.compile(r"meq:(eq_[A-Za-z0-9]+)")
_EQE_NS_RE = re.compile(r"urn:eqe:equation:v1:([A-Za-z0-9_.:-]+)")
_BOOKMARK_RE = re.compile(r"meq_eq_([0-9A-Za-z]+)")
_MEQNUM_RE = re.compile(r"meqnum_([0-9A-Za-z]+)")
_EQUATION_SCHEME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9+.\-]*:")
_BENIGN_SCHEMES = frozenset({"http", "https", "mailto"})
_UNSAFE_SCHEMES = frozenset({"file", "javascript", "vbscript", "data", "ms-msdt", "search-ms",
                             "shell", "cmd", "powershell"})


def _source_name(source: Any) -> str:
    if isinstance(source, (str, Path)):
        return Path(source).name
    return "package"


def _raw_blob(source: Any, limit: int) -> Optional[bytes]:
    try:
        if isinstance(source, (bytes, bytearray, memoryview)):
            raw = bytes(source)
            return raw if len(raw) <= limit else None
        if isinstance(source, (str, Path)):
            p = Path(source)
            if p.stat().st_size > limit:
                return None
            return p.read_bytes()
    except OSError:
        return None
    return None


def _quarantine(report: PackageReport, sink: Optional[QuarantineSink], name: str,
                data: bytes, reasons) -> None:
    if sink is None:
        return
    try:
        sink.put(name, data, list(reasons))
    except QuarantineError as exc:
        report.add_finding("warning", exc.code, name, str(exc))


def _add_candidate(report: PackageReport, lim: IntakeLimits,
                   candidate: EquationCandidate) -> None:
    if len(report.candidates) >= lim.max_candidates:
        if not any(f.code == "report.truncated" for f in report.findings):
            report.add_finding("warning", "report.truncated", None,
                               "candidate list reached its limit")
        return
    report.candidates.append(candidate)


def _add_anchor(report: PackageReport, lim: IntakeLimits, ident: str) -> None:
    if ident and ident not in report.anchors and len(report.anchors) < lim.max_anchors:
        report.anchors.append(ident)


def _content_type(part: str, defaults: Dict[str, str], overrides: Dict[str, str]) -> Optional[str]:
    key = "/" + part
    if key in overrides:
        return overrides[key]
    ext = part.rsplit(".", 1)[-1].lower() if "." in part else ""
    return defaults.get(ext)


def _parse_content_types(pkg: BoundedPackage, report: PackageReport, lim: IntakeLimits,
                         sink: Optional[QuarantineSink]) -> Tuple[Dict[str, str], Dict[str, str]]:
    defaults: Dict[str, str] = {}
    overrides: Dict[str, str] = {}
    if not pkg.has("[Content_Types].xml"):
        report.add_finding("error", "opc.content_types_missing", "[Content_Types].xml",
                           "package has no [Content_Types].xml")
        return defaults, overrides
    data = pkg.read("[Content_Types].xml")
    try:
        root = parse_xml(data, lim.xml)
    except XMLSecurityError as exc:
        report.add_finding("error", exc.code, "[Content_Types].xml", str(exc))
        _quarantine(report, sink, "[Content_Types].xml", data, [exc.code])
        return defaults, overrides
    for el in root.iter():
        local = local_name(el.tag)
        if local == "Default":
            ext = (el.attrib.get("Extension") or "").strip().lower()
            ctype = (el.attrib.get("ContentType") or "").strip()
            if ext and ctype and ext.isalnum():
                defaults[ext] = ctype
        elif local == "Override":
            partname = (el.attrib.get("PartName") or "").strip()
            ctype = (el.attrib.get("ContentType") or "").strip()
            if partname and ctype:
                ok = False
                if partname.startswith("/"):
                    try:
                        validate_part_name(partname[1:], lim.archive)
                        ok = True
                    except ArchiveError:
                        ok = False
                if ok:
                    overrides[partname] = ctype
                else:
                    report.add_finding("error", "opc.unsafe_override", "[Content_Types].xml",
                                       f"unsafe override part name {partname!r}")
    return defaults, overrides


def _scan_relationships(pkg: BoundedPackage, report: PackageReport, lim: IntakeLimits,
                        sink: Optional[QuarantineSink]) -> None:
    for name in pkg.names():
        if not name.endswith(".rels"):
            continue
        source = source_from_rels(name)
        if source is None:
            report.add_finding("warning", "opc.unusual_rels_name", name,
                               "relationship part name has no source part")
            try:
                check_xml(pkg.read(name), lim.xml)
            except XMLSecurityError as exc:
                report.add_finding("error", exc.code, name, str(exc))
                _quarantine(report, sink, name, pkg.read(name), [exc.code])
            continue
        data = pkg.read(name)
        try:
            root = parse_xml(data, lim.xml)
        except XMLSecurityError as exc:
            report.add_finding("error", exc.code, name, str(exc))
            _quarantine(report, sink, name, data, [exc.code])
            continue
        seen_ids = set()
        rel_count = 0
        for el in root.iter():
            if local_name(el.tag) != "Relationship":
                continue
            rel_count += 1
            if rel_count > lim.archive.max_entries * 4:
                report.add_finding("error", "opc.too_many_relationships", name,
                                   "relationship part is unreasonably large")
                _quarantine(report, sink, name, data, ["opc.too_many_relationships"])
                break
            rid = el.attrib.get("Id") or ""
            if not rid:
                report.add_finding("warning", "opc.relationship_id_missing", name,
                                   "relationship without Id")
            elif rid in seen_ids:
                report.add_finding("error", "opc.duplicate_relationship", name,
                                   f"duplicate relationship id {rid!r}")
            else:
                seen_ids.add(rid)
            target = el.attrib.get("Target") or ""
            mode = el.attrib.get("TargetMode") or ""
            if mode == "External":
                match = _EQUATION_SCHEME_RE.match(target)
                scheme = match.group(0)[:-1].lower() if match else ""
                if scheme in _BENIGN_SCHEMES:
                    if len([f for f in report.findings if f.code == "opc.external_relationship"]) < 256:
                        report.add_finding("info", "opc.external_relationship", name,
                                           f"external {scheme} relationship", target=target[:256])
                elif scheme in _UNSAFE_SCHEMES or not scheme:
                    report.add_finding("error", "opc.external_unsafe_scheme", name,
                                       f"unsafe external relationship scheme {scheme or '(relative)'!r}",
                                       target=target[:256])
                    _quarantine(report, sink, name, data, ["opc.external_unsafe_scheme"])
                else:
                    report.add_finding("warning", "opc.external_relationship_other", name,
                                       f"external relationship scheme {scheme!r}", target=target[:256])
                continue
            try:
                resolved = resolve_target(source, target, limits=lim.archive)
            except ArchiveError as exc:
                report.add_finding("error", exc.code, name, str(exc), target=target[:256])
                _quarantine(report, sink, name, data, [exc.code])
                continue
            if resolved is not None and not pkg.has(resolved):
                report.add_finding("warning", "opc.missing_target", name,
                                   f"relationship target {target!r} is missing",
                                   resolved=resolved)


def _scan_customxml_part(pkg: BoundedPackage, report: PackageReport, name: str,
                         lim: IntakeLimits, sink: Optional[QuarantineSink]) -> None:
    data = pkg.read(name)
    xml_lim = XMLLimits(
        max_bytes=lim.max_customxml_bytes, max_depth=lim.xml.max_depth,
        max_elements=min(lim.xml.max_elements, 500_000),
        max_attributes_per_element=lim.xml.max_attributes_per_element,
        max_attribute_length=lim.xml.max_attribute_length,
        max_text_chunk=lim.xml.max_text_chunk,
        max_total_text=lim.xml.max_total_text,
    )
    try:
        root = parse_xml(data, xml_lim)
    except XMLSecurityError as exc:
        report.add_finding("error", exc.code, name, str(exc))
        _quarantine(report, sink, name, data, [exc.code])
        return
    stack = [root]
    index = 0
    while stack:
        el = stack.pop()
        local = local_name(el.tag)
        ns = namespace_of(el.tag)
        if local == "equation":
            index += 1
            _scan_customxml_equation(el, ns, name, index, report, lim, sink)
        elif local == "registry":
            _scan_registry(el, name, report, lim)
        children = list(el)
        for child in reversed(children):
            stack.append(child)


def _parse_int_attr(value: Optional[str]) -> Any:
    if value is None:
        return None
    try:
        return int(value.strip())
    except (TypeError, ValueError):
        return value


def _customxml_equation_record(el, ns: str, lim: IntakeLimits):
    """Build ``(record, verdict, ast_text)`` for one ``<equation>`` element."""
    attrs = el.attrib
    children_by_local: Dict[str, Any] = {}
    for child in el:
        local = local_name(child.tag)
        children_by_local.setdefault(local, child)
    if "payload" in children_by_local:
        # Canonical store record: the whole JSON payload lives in one child.
        payload_text = children_by_local["payload"].text or ""
        try:
            payload = parse_json_payload(payload_text, lim.payload)
        except PayloadError as exc:
            fallback = {"id": attrs.get("id") or "",
                        "rev": _parse_int_attr(attrs.get("rev", "1")),
                        "kind": attrs.get("kind") or "display", "ast": {}}
            return fallback, PayloadVerdict("damaged", (exc.code,),
                                            bytes_in=len(payload_text.encode("utf-8"))), payload_text
        if not isinstance(payload, dict):
            fallback = {"id": attrs.get("id") or "",
                        "rev": _parse_int_attr(attrs.get("rev", "1")),
                        "kind": attrs.get("kind") or "display", "ast": {}}
            return fallback, PayloadVerdict("damaged", ("payload.schema.not_object",),
                                            bytes_in=len(payload_text.encode("utf-8"))), payload_text
        verdict = verify_record(payload, limits=lim.payload)
        problems: List[str] = []
        for attr_key in ("id", "rev", "kind", "source"):
            if attr_key in attrs and str(payload.get(attr_key)) != str(attrs[attr_key]):
                problems.append("payload.schema.attribute_mismatch")
        hash_attr = attrs.get("hash")
        hashes = payload.get("hashes")
        stored_hash = hashes.get("payload") if isinstance(hashes, dict) else None
        if hash_attr and stored_hash and str(hash_attr).strip().lower() != str(stored_hash).strip().lower():
            problems.append("payload.digest_mismatch")
        if problems:
            reasons = tuple(dict.fromkeys(list(verdict.reasons) + problems))
            status = ("tampered" if verdict.integrity == "mismatch"
                      or "payload.digest_mismatch" in problems else "damaged")
            verdict = PayloadVerdict(status, reasons, verdict.integrity, verdict.digest,
                                     verdict.stored_digest, verdict.id, verdict.rev,
                                     verdict.kind, verdict.bytes_in, verdict.record,
                                     verdict.details)
        return payload, verdict, payload_text
    record: Dict[str, Any] = {"id": attrs.get("id") or "", "kind": attrs.get("kind") or "display",
                              "rev": _parse_int_attr(attrs.get("rev", "1"))}
    for key in ("source", "created", "updated"):
        if key in attrs:
            record[key] = attrs[key]
    ast_text: Optional[str] = None
    json_errors: List[str] = []
    if "ast" in children_by_local:
        ast_text = children_by_local["ast"].text or ""
        try:
            record["ast"] = parse_json_payload(ast_text, lim.payload)
        except PayloadError as exc:
            json_errors.append(exc.code)
            record["ast"] = {}
    else:
        record["ast"] = {}
    for key in ("meta", "metadata", "style", "numbering", "anchor", "assets", "extra"):
        if key in children_by_local:
            text = children_by_local[key].text or ""
            if text.strip():
                try:
                    record[key] = parse_json_payload(text, lim.payload)
                except PayloadError as exc:
                    json_errors.append(exc.code)
    if "latex" in children_by_local:
        record["latex"] = children_by_local["latex"].text or ""
    if "hashes" in children_by_local:
        hashes = children_by_local["hashes"]
        for attr, field in (("semantic", "semantic_hash"), ("format", "format_hash")):
            value = hashes.attrib.get(attr)
            if value:
                record[field] = value
    expected = None
    if "sha256" in children_by_local:
        expected = (children_by_local["sha256"].text or "").strip() or None
    if attrs.get("sha256"):
        expected = attrs["sha256"].strip()
    if expected:
        record["sha256"] = expected
    if ns.startswith(EQE_NS_PREFIX) or attrs.get("schema", "").startswith("eqe."):
        record["format"] = "eqe.equation/1"
        ident = record.get("id") or ""
        if ns.startswith(EQE_NS_PREFIX) and ns[len(EQE_NS_PREFIX):] and ns[len(EQE_NS_PREFIX):] != ident:
            json_errors.append("payload.schema.id_namespace_mismatch")
        if "display" in attrs and "kind" not in attrs:
            record["kind"] = "display" if attrs.get("display", "true").lower() == "true" else "inline"
        if "ommlSha256" in children_by_local:
            record["ommlSha256"] = (children_by_local["ommlSha256"].text or "").strip()
    if json_errors:
        reasons = tuple(dict.fromkeys(json_errors))
        verdict = PayloadVerdict("damaged", reasons, bytes_in=len(ast_text or ""))
    else:
        verdict = verify_record(record, limits=lim.payload)
    return record, verdict, ast_text


def decode_customxml_records(data: Any, limits: Optional[IntakeLimits] = None
                             ) -> List[Tuple[Optional[dict], PayloadVerdict]]:
    """Decode equation records from one customXml part under the guard rules.

    Returns ``(record, verdict)`` pairs; ``record`` is only populated for
    ``own`` verdicts.  Raises :class:`XMLSecurityError` when the part is not
    acceptable XML.
    """
    lim = limits or DEFAULT_LIMITS
    xml_lim = XMLLimits(
        max_bytes=lim.max_customxml_bytes, max_depth=lim.xml.max_depth,
        max_elements=min(lim.xml.max_elements, 500_000),
        max_attributes_per_element=lim.xml.max_attributes_per_element,
        max_attribute_length=lim.xml.max_attribute_length,
        max_text_chunk=lim.xml.max_text_chunk,
        max_total_text=lim.xml.max_total_text,
    )
    root = parse_xml(data, xml_lim)
    out: List[Tuple[Optional[dict], PayloadVerdict]] = []
    stack = [root]
    while stack:
        el = stack.pop()
        if local_name(el.tag) == "equation":
            record, verdict, _ = _customxml_equation_record(el, namespace_of(el.tag), lim)
            out.append((verdict.safe_record, verdict))
        for child in reversed(list(el)):
            stack.append(child)
    return out


def _scan_customxml_equation(el, ns: str, part: str, index: int, report: PackageReport,
                             lim: IntakeLimits, sink: Optional[QuarantineSink]) -> None:
    record, verdict, ast_text = _customxml_equation_record(el, ns, lim)
    ident = verdict.id or (record.get("id") if isinstance(record.get("id"), str) else None)
    locator = f"{part}#equation[{index}]"
    candidate = EquationCandidate(
        part=part, locator=locator, media_kind="customXml", status=verdict.status,
        reasons=verdict.reasons, id=ident, rev=verdict.rev, kind=verdict.kind,
        digest=verdict.digest, stored_digest=verdict.stored_digest,
        bytes=len((ast_text or "").encode("utf-8")), count=1,
    )
    _add_candidate(report, lim, candidate)
    if verdict.status == "tampered":
        report.add_finding("error", "payload.tampered", part,
                           f"equation {ident or locator} digest mismatch",
                           locator=locator, reasons=list(verdict.reasons))
        _quarantine(report, sink, f"{part}.{index}.json",
                    (ast_text or "").encode("utf-8"), verdict.reasons)
    elif verdict.status == "damaged":
        report.add_finding("error", "payload.damaged", part,
                           f"equation {ident or locator} is damaged",
                           locator=locator, reasons=list(verdict.reasons))
        _quarantine(report, sink, f"{part}.{index}.json",
                    (ast_text or "").encode("utf-8"), verdict.reasons)


def _scan_registry(el, part: str, report: PackageReport, lim: IntakeLimits) -> None:
    index = 0
    for child in el:
        if local_name(child.tag) != "eq":
            continue
        index += 1
        ident = child.attrib.get("id") or ""
        if not ident:
            continue
        _add_anchor(report, lim, ident)
        _add_candidate(report, lim, EquationCandidate(
            part=part, locator=f"{part}#registry[{ident}]", media_kind="registry",
            status="reference", reasons=("anchor.registry",), id=ident,
            rev=_parse_int_attr(child.attrib.get("rev")), bytes=0, count=1,
        ))


def _scan_flow_part(pkg: BoundedPackage, report: PackageReport, name: str,
                    lim: IntakeLimits, sink: Optional[QuarantineSink]) -> None:
    data = pkg.read(name)
    omml = 0
    progids: Dict[str, int] = {}
    anchors: List[str] = []

    def on_start(tag: str, attrs: dict) -> None:
        nonlocal omml
        local = local_name(tag)
        ns = namespace_of(tag)
        if ns == M_NS and local == "oMath":
            omml += 1
        for key, value in attrs.items():
            if not isinstance(value, str) or not value:
                continue
            if len(value) <= 256 and len(anchors) < lim.max_anchors:
                for pattern in (_ANCHOR_RE, _MEQ_TAG_RE, _EQE_NS_RE):
                    for match in pattern.finditer(value):
                        anchors.append(match.group(1))
                for pattern in (_BOOKMARK_RE, _MEQNUM_RE):
                    for match in pattern.finditer(value):
                        anchors.append("eq_" + match.group(1))
                del anchors[lim.max_anchors:]
            if local_name(key) in ("ProgID", "progId") or (
                    len(value) <= 64 and value in ("Formularly.Equation", "Equation.DSMT4",
                                                   "DSEquations")):
                if value in ("Formularly.Equation", "Equation.DSMT4", "DSEquations"):
                    progids[value] = progids.get(value, 0) + 1

    try:
        walk_xml(data, lim.xml, start=on_start)
    except XMLSecurityError as exc:
        report.add_finding("error", exc.code, name, str(exc))
        _quarantine(report, sink, name, data, [exc.code])
        return
    for ident in anchors:
        _add_anchor(report, lim, ident)
    if omml:
        _add_candidate(report, lim, EquationCandidate(
            part=name, locator=f"{name}#omml", media_kind="omml", status="foreign",
            reasons=("foreign.omml",), bytes=0, count=omml,
        ))
    for progid, count in sorted(progids.items()):
        code = "foreign.dsmt_progid" if progid != "Formularly.Equation" else "ole.formularly_progid_ref"
        report.add_finding("info", "equation.progid", name,
                           f"{count} reference(s) to {progid}", progid=progid, count=count)


def _scan_png_part(pkg: BoundedPackage, report: PackageReport, name: str,
                   lim: IntakeLimits, sink: Optional[QuarantineSink]) -> None:
    data = pkg.read(name)
    try:
        info, payloads = extract_png_payloads(data, lim.png, payload_limits=lim.payload)
    except ImageError as exc:
        severe = exc.code in ("png.too_large", "png.chunk_too_large", "png.text_too_large",
                              "png.too_many_chunks", "png.zlib", "png.encoding",
                              "png.too_many_text_chunks")
        report.add_finding("error" if severe else "warning", exc.code, name, str(exc))
        if severe:
            _quarantine(report, sink, name, data, [exc.code])
        return
    for text, verdict in payloads:
        if verdict.status not in ("own", "tampered", "damaged"):
            continue
        payload_bytes = text.text.encode("utf-8")
        locator = f"{name}#{text.chunk}:{text.keyword}"
        _add_candidate(report, lim, EquationCandidate(
            part=name, locator=locator, media_kind="png", status=verdict.status,
            reasons=verdict.reasons, id=verdict.id, rev=verdict.rev, kind=verdict.kind,
            digest=verdict.digest, stored_digest=verdict.stored_digest,
            bytes=len(payload_bytes), count=1,
        ))
        if verdict.status == "tampered":
            report.add_finding("error", "payload.tampered", name,
                               f"PNG payload {locator} digest mismatch",
                               locator=locator, reasons=list(verdict.reasons))
            _quarantine(report, sink, f"{name}.{text.keyword}.json", payload_bytes,
                        verdict.reasons)
        elif verdict.status == "damaged":
            report.add_finding("error", "payload.damaged", name,
                               f"PNG payload {locator} is damaged",
                               locator=locator, reasons=list(verdict.reasons))
            _quarantine(report, sink, f"{name}.{text.keyword}.json", payload_bytes,
                        verdict.reasons)


def _scan_svg_part(pkg: BoundedPackage, report: PackageReport, name: str,
                   lim: IntakeLimits, sink: Optional[QuarantineSink]) -> None:
    data = pkg.read(name)
    verdict, payloads = extract_svg_payloads(data, lim.svg, payload_limits=lim.payload)
    if not verdict.ok:
        code = verdict.reasons[0] if verdict.reasons else "svg.unsafe"
        report.add_finding("error", code, name, ", ".join(verdict.reasons))
        _quarantine(report, sink, name, data, verdict.reasons or (code,))
    for idx, payload in enumerate(payloads):
        if payload.status not in ("own", "tampered", "damaged"):
            continue
        locator = f"{name}#metadata[{idx}]"
        _add_candidate(report, lim, EquationCandidate(
            part=name, locator=locator, media_kind="svg", status=payload.status,
            reasons=payload.reasons, id=payload.id, rev=payload.rev, kind=payload.kind,
            digest=payload.digest, stored_digest=payload.stored_digest,
            bytes=payload.bytes_in, count=1,
        ))
        if payload.status in ("tampered", "damaged"):
            report.add_finding("error", f"payload.{payload.status}", name,
                               f"SVG payload {locator} {payload.status}",
                               locator=locator, reasons=list(payload.reasons))
            _quarantine(report, sink, name, data, payload.reasons)


def _find_progids(data: bytes) -> Dict[str, bool]:
    found = {}
    for name, markers in (
        ("Formularly.Equation", [b"Formularly.Equation", "Formularly.Equation".encode("utf-16le"),
                                 "Formularly equation".encode("utf-16le"), b"Formularly equation"]),
        ("DSMT", [b"Equation.DSMT4", "Equation.DSMT4".encode("utf-16le"),
                      b"DSEquations", b"Equation Native", b"\x4d\x61\x74\x68\x54\x79\x70\x65"]),
    ):
        found[name] = any(marker in data for marker in markers)
    return found


def _scan_ole_part(pkg: BoundedPackage, report: PackageReport, name: str,
                   lim: IntakeLimits, sink: Optional[QuarantineSink]) -> None:
    data = pkg.read(name)
    if data.startswith(b"PK\x03\x04"):
        report.add_finding("warning", "media.embedded_archive", name,
                           "embedded object is itself a ZIP archive")
        _quarantine(report, sink, name, data, ["media.embedded_archive"])
        _add_candidate(report, lim, EquationCandidate(
            part=name, locator=name, media_kind="ole", status="unknown",
            reasons=("media.embedded_archive",), bytes=len(data), count=1))
        return
    if data.startswith(OLE_MAGIC):
        progids = _find_progids(data)
        if progids["Formularly.Equation"]:
            _add_candidate(report, lim, EquationCandidate(
                part=name, locator=name, media_kind="ole", status="own-container",
                reasons=("ole.formularly_progid",), bytes=len(data), count=1))
        elif progids["DSMT"]:
            _add_candidate(report, lim, EquationCandidate(
                part=name, locator=name, media_kind="ole", status="foreign",
                reasons=("foreign.dsmt_ole",), bytes=len(data), count=1))
        else:
            _add_candidate(report, lim, EquationCandidate(
                part=name, locator=name, media_kind="ole", status="foreign",
                reasons=("foreign.ole_object",), bytes=len(data), count=1))
        return
    _add_candidate(report, lim, EquationCandidate(
        part=name, locator=name, media_kind="ole", status="unknown",
        reasons=("media.unrecognised_embedding",), bytes=len(data), count=1))


def _image_signature_ok(ext: str, data: bytes) -> bool:
    if ext in (".jpg", ".jpeg"):
        return data.startswith(b"\xff\xd8\xff")
    if ext == ".gif":
        return data.startswith((b"GIF87a", b"GIF89a"))
    if ext == ".bmp":
        return data.startswith(b"BM")
    if ext in (".tif", ".tiff"):
        return data.startswith((b"II*\x00", b"MM\x00*"))
    if ext == ".webp":
        return len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP"
    if ext in (".wmf",):
        return data.startswith((b"\xd7\xcd\xc6\x9a", b"\x01\x00\x09\x00"))
    if ext in (".emf",):
        return len(data) >= 44 and data[:4] == b"\x01\x00\x00\x00" and data[40:44] == b" EMF"
    return True


def scan_package(source: Any, limits: Optional[IntakeLimits] = None, *,
                 name: Optional[str] = None,
                 sink: Optional[QuarantineSink] = None) -> PackageReport:
    """Scan a package from bytes, a path or a binary file object."""
    lim = limits or DEFAULT_LIMITS
    report = PackageReport(name=name or _source_name(source), ok=True)
    try:
        pkg = open_package(source, lim.archive)
    except ArchiveError as exc:
        report.ok = False
        report.add_finding("error", exc.code, None, str(exc))
        report.archive = {"opened": False}
        blob = _raw_blob(source, lim.archive.max_archive_bytes)
        if blob is not None:
            _quarantine(report, sink, report.name or "package.bin", blob, [exc.code])
        return report
    report.archive = dict(pkg.stats.to_dict(), opened=True)
    defaults, overrides = _parse_content_types(pkg, report, lim, sink)
    _scan_relationships(pkg, report, lim, sink)
    for name_ in pkg.names():
        if name_ == "[Content_Types].xml" or name_.endswith(".rels"):
            continue
        ctype = _content_type(name_, defaults, overrides)
        if ctype is None:
            report.add_finding("warning", "opc.missing_content_type", name_,
                               "part has no content type entry")
        lower = name_.lower()
        ext = "." + lower.rsplit(".", 1)[-1] if "." in lower else ""
        if lower.endswith("vbaproject.bin") or (ctype and "macroenabled" in ctype.lower()):
            report.add_finding("warning", "macro.present", name_,
                               "macro-enabled content is present")
        if _CUSTOMXML_RE.match(name_):
            _scan_customxml_part(pkg, report, name_, lim, sink)
            continue
        if _FLOW_PART_RE.match(lower):
            _scan_flow_part(pkg, report, name_, lim, sink)
            continue
        if ext == ".png" or ctype == "image/png":
            _scan_png_part(pkg, report, name_, lim, sink)
            continue
        if ext == ".svg" or ctype == "image/svg+xml":
            _scan_svg_part(pkg, report, name_, lim, sink)
            continue
        if ext == ".xml" or (ctype and (ctype.endswith("+xml") or ctype in ("application/xml", "text/xml"))):
            data = pkg.read(name_)
            try:
                check_xml(data, lim.xml)
            except XMLSecurityError as exc:
                report.add_finding("error", exc.code, name_, str(exc))
                _quarantine(report, sink, name_, data, [exc.code])
            continue
        if ext in (".wmf", ".emf") or ctype in ("image/x-wmf", "image/x-emf",
                                                 "image/wmf", "image/emf"):
            data = pkg.read(name_)
            if not _image_signature_ok(ext, data):
                report.add_finding("warning", "media.signature_mismatch", name_,
                                   "metafile header does not match its extension")
            _add_candidate(report, lim, EquationCandidate(
                part=name_, locator=name_, media_kind="metafile", status="foreign",
                reasons=("foreign.metafile",), bytes=len(data), count=1))
            continue
        if ("/embeddings/" in lower or ctype == OLE_CONTENT_TYPE
                or lower.startswith("embeddings/")):
            _scan_ole_part(pkg, report, name_, lim, sink)
            continue
        if ext in (".jpg", ".jpeg", ".gif", ".bmp", ".tif", ".tiff", ".webp"):
            data = pkg.read(name_)
            if not _image_signature_ok(ext, data):
                report.add_finding("warning", "media.signature_mismatch", name_,
                                   "image header does not match its extension")
            continue
        data = pkg.read(name_)
        if data.startswith(b"PK\x03\x04"):
            report.add_finding("warning", "media.embedded_archive", name_,
                               "part is a nested ZIP archive")
            _quarantine(report, sink, name_, data, ["media.embedded_archive"])
    report.candidates.sort(key=lambda c: (c.part, c.locator))
    seen_ids: Dict[Tuple[str, str], str] = {}
    for cand in report.candidates:
        if cand.status == "own" and cand.id:
            key = (cand.id, cand.media_kind)
            if key in seen_ids:
                report.add_finding("warning", "equation.duplicate_id", cand.part,
                                   f"equation id {cand.id} appears more than once in "
                                   f"{cand.media_kind}",
                                   first=seen_ids[key], locator=cand.locator)
            else:
                seen_ids[key] = cand.locator
    return report


def scan_bytes(data: bytes, limits: Optional[IntakeLimits] = None, *,
               name: str = "package", sink: Optional[QuarantineSink] = None) -> PackageReport:
    return scan_package(data, limits, name=name, sink=sink)


def scan_file(path: Any, limits: Optional[IntakeLimits] = None, *,
              sink: Optional[QuarantineSink] = None) -> PackageReport:
    p = Path(path)
    return scan_package(p, limits, name=p.name, sink=sink)
