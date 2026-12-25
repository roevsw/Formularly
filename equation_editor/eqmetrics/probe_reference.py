"""Measure equation geometry in the Word/PowerPoint sample documents.

The three sample files written by another equation editor and by Microsoft 365 are read as
ordinary zip packages: the WordprocessingML run properties, the VML shape
style, the DrawingML frame extents, the WMF placeable header and the WMF
comment records that carry the MTEF baseline and frame rectangle.  The
output is a small JSON document used by the test fixtures.

Run with::

    python -m eqmetrics.probe_reference <samples-dir> --out <json>
"""
from __future__ import annotations

import argparse
import json
import math
import posixpath
import re
import struct
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import ooxml
from .display import display_geometry
from .metrics import anchor_from_points
from .units import (
    BASELINE_UNITS_PER_PT,
    EMU_PER_HIMETRIC,
    EMU_PER_PT,
    HIMETRIC_PER_INCH,
    POINTS_PER_INCH,
    halfpoints_to_pt,
    twips_to_pt,
)

PLACEABLE_KEY = 0x9AC6CDD7
META_ESCAPE = 0x0626
MFCOMMENT = 15
WMF_UNITS_PER_PT = 32


# ---------------------------------------------------------------------------
# WMF
# ---------------------------------------------------------------------------
def parse_wmf(data: bytes) -> Dict[str, Any]:
    """Parse a WMF placeable header, META_ESCAPE comments and frame records."""
    out: Dict[str, Any] = {"size_bytes": len(data)}
    offset = 0
    if len(data) >= 22 and struct.unpack_from("<I", data, 0)[0] == PLACEABLE_KEY:
        hmf, left, top, right, bottom, inch, reserved, checksum = struct.unpack_from(
            "<HhhhhHIH", data, 4)
        width_units = right - left
        height_units = bottom - top
        out["placeable"] = {
            "hmf": hmf,
            "bounds_units": {"left": left, "top": top, "right": right, "bottom": bottom},
            "width_units": width_units,
            "height_units": height_units,
            "units_per_inch": inch,
            "reserved": reserved,
            "checksum": checksum,
        }
        out["width_pt"] = width_units / float(WMF_UNITS_PER_PT)
        out["height_pt"] = height_units / float(WMF_UNITS_PER_PT)
        offset = 22
    out["has_placeable_header"] = "placeable" in out

    if len(data) < offset + 18:
        out["error"] = "short WMF header"
        return out
    mt_type, header_size, version, size_words, n_objects, max_record, n_params = struct.unpack_from(
        "<HHHIHIH", data, offset)
    out["wmf_header"] = {
        "type": mt_type, "header_words": header_size, "version": version,
        "size_words": size_words, "objects": n_objects, "max_record_words": max_record,
        "params": n_params,
    }
    pos = offset + header_size * 2
    comments: List[bytes] = []
    records = 0
    while pos + 6 <= len(data):
        record_words, function = struct.unpack_from("<IH", data, pos)
        if record_words == 0:
            break
        record = data[pos:pos + record_words * 2]
        if function == META_ESCAPE and len(record) >= 10:
            escape, length = struct.unpack_from("<HH", record, 6)
            if escape == MFCOMMENT:
                comments.append(record[10:10 + length])
        records += 1
        pos += record_words * 2
    out["record_count"] = records

    baseline_16ths = None
    frame_rect = None
    has_mtef_copy = False
    for payload in comments:
        if payload.startswith(b"\x4d\x61\x74\x68\x54\x79\x70\x65") and len(payload) >= 12:
            zero, value = struct.unpack_from("<HH", payload, 8)
            if zero == 0:
                baseline_16ths = value
        elif len(payload) == 26 and payload[:4] == b"\xff\xff\xff\xff":
            marker, zero, sixteen, zero2, left, top, right, bottom = struct.unpack_from(
                "<Ihhhiiii", payload, 0)
            frame_rect = {
                "marker": marker, "zero": zero, "sixteen": sixteen, "zero2": zero2,
                "left": left, "top": top, "right": right, "bottom": bottom,
                "width_units": right - left, "height_units": bottom - top,
            }
        elif payload.startswith(b"AppsMFCC"):
            has_mtef_copy = True
    out["baseline_16ths"] = baseline_16ths
    out["baseline_pt"] = (baseline_16ths / float(BASELINE_UNITS_PER_PT)
                          if baseline_16ths is not None else None)
    out["frame_rect"] = frame_rect
    out["has_mtef_copy"] = has_mtef_copy
    if frame_rect is not None and "placeable" in out:
        out["frame_rect_matches_bounds"] = (
            frame_rect["width_units"] == out["placeable"]["width_units"]
            and frame_rect["height_units"] == out["placeable"]["height_units"]
        )
    if "width_pt" not in out and frame_rect is not None:
        # PowerPoint stores the metafile without the 22-byte placeable header;
        # the comment record still carries the same frame rectangle.
        out["width_pt"] = frame_rect["width_units"] / float(WMF_UNITS_PER_PT)
        out["height_pt"] = frame_rect["height_units"] / float(WMF_UNITS_PER_PT)
        out["size_source"] = "frame_rect"
    return out


# ---------------------------------------------------------------------------
# Zip helpers
# ---------------------------------------------------------------------------
def _read_rels(archive: zipfile.ZipFile, rels_name: str) -> Dict[str, str]:
    try:
        root = ET.fromstring(archive.read(rels_name))
    except KeyError:
        return {}
    mapping: Dict[str, str] = {}
    for rel in root:
        if ooxml.local_name(rel.tag) == "Relationship":
            rid = ooxml.attr(rel, "Id")
            target = ooxml.attr(rel, "Target")
            if rid and target:
                mapping[rid] = target
    return mapping


def _resolve_target(base_part: str, target: str) -> str:
    if target.startswith("/"):
        return target.lstrip("/")
    base_dir = posixpath.dirname(base_part)
    return posixpath.normpath(posixpath.join(base_dir, target))


def _walk_with_parent(root: ET.Element):
    for parent in root.iter():
        for child in parent:
            yield parent, child


def _parse_vml_style(style: Optional[str]) -> Dict[str, float]:
    result: Dict[str, float] = {}
    if not style:
        return result
    for name in ("width", "height"):
        match = re.search(name + r"\s*:\s*([0-9.]+)\s*pt", style)
        if match:
            result[name + "_pt"] = float(match.group(1))
    return result


# ---------------------------------------------------------------------------
# DOCX
# ---------------------------------------------------------------------------
def probe_docx(path: Path) -> Dict[str, Any]:
    with zipfile.ZipFile(path) as archive:
        names = archive.namelist()
        document_part = "word/document.xml"
        root = ET.fromstring(archive.read(document_part))
        rels = _read_rels(archive, "word/_rels/document.xml.rels")
        objects: List[Dict[str, Any]] = []
        for run, obj in _walk_with_parent(root):
            if ooxml.local_name(run.tag) != "r" or ooxml.local_name(obj.tag) != "object":
                continue
            position_hp = ooxml.int_attr(ooxml.find_path(run, "rPr", "position"), "val", 0) or 0
            shape = next((e for e in obj.iter() if ooxml.local_name(e.tag) == "shape"), None)
            imagedata = next((e for e in obj.iter() if ooxml.local_name(e.tag) == "imagedata"), None)
            ole = next((e for e in obj.iter() if ooxml.local_name(e.tag) == "OLEObject"), None)
            rid = ooxml.attr(imagedata, "id") or ooxml.attr(ole, "id")
            media_part = _resolve_target(document_part, rels.get(rid or "", "")) if rid else None
            wmf_bytes = archive.read(media_part) if media_part and media_part in names else None
            embedding = None
            if ole is not None:
                ole_rid = ooxml.attr(ole, "id")
                target = rels.get(ole_rid or "")
                if target:
                    embedding = _resolve_target(document_part, target)
            paragraph = next((p for p in root.iter()
                              if ooxml.local_name(p.tag) == "p" and any(
                                  c is run for c in p.iter())), None)
            text = ""
            if paragraph is not None:
                text = "".join(t.text or "" for t in paragraph.iter()
                               if ooxml.local_name(t.tag) == "t")
            entry: Dict[str, Any] = {
                "position_halfpoints": position_hp,
                "position_pt": halfpoints_to_pt(position_hp),
                "dxa_orig": ooxml.int_attr(obj, "dxaOrig"),
                "dya_orig": ooxml.int_attr(obj, "dyaOrig"),
                "vml_style": _parse_vml_style(ooxml.attr(shape, "style")),
                "media_part": media_part,
                "embedding_part": embedding,
                "ole_prog_id": ooxml.attr(ole, "ProgID"),
                "paragraph_text": text,
            }
            if entry["dxa_orig"] is not None:
                entry["dxa_orig_pt"] = twips_to_pt(entry["dxa_orig"])
            if entry["dya_orig"] is not None:
                entry["dya_orig_pt"] = twips_to_pt(entry["dya_orig"])
            if wmf_bytes is not None:
                wmf = parse_wmf(wmf_bytes)
                entry["wmf"] = wmf
                if wmf.get("width_pt") is not None:
                    entry["wmf_anchor"] = anchor_from_points(
                        wmf["width_pt"], wmf["height_pt"] - (wmf.get("baseline_pt") or 0.0),
                        wmf.get("baseline_pt") or 0.0,
                    ).to_dict()
            # identities
            ident: Dict[str, Any] = {}
            baseline_pt = (entry.get("wmf") or {}).get("baseline_pt")
            if baseline_pt is not None:
                ident["position_matches_baseline"] = math.isclose(
                    baseline_pt, -entry["position_pt"], abs_tol=1e-9)
                if entry["wmf"].get("width_pt") is not None:
                    ident["wmf_width_pt"] = entry["wmf"]["width_pt"]
                    ident["wmf_height_pt"] = entry["wmf"]["height_pt"]
                if entry.get("dxa_orig_pt") is not None:
                    ident["dxa_minus_wmf_pt"] = round(
                        entry["dxa_orig_pt"] - entry["wmf"]["width_pt"], 4)
                if entry.get("dya_orig_pt") is not None:
                    ident["dya_minus_wmf_pt"] = round(
                        entry["dya_orig_pt"] - entry["wmf"]["height_pt"], 4)
            entry["identities"] = ident
            objects.append(entry)

        sectpr = ooxml.document_sectpr(root)
        section = ooxml.section_geometry_from_sectpr(sectpr)
        geometry = display_geometry(section)
        return {
            "document_part": document_part,
            "objects": objects,
            "section": {
                "page_width_twips": section.page_width_twips,
                "page_height_twips": section.page_height_twips,
                "margin_left_twips": section.margin_left_twips,
                "margin_right_twips": section.margin_right_twips,
                "gutter_twips": section.gutter_twips,
                "columns": section.columns,
                "column_space_twips": section.column_space_twips,
                "text_width_twips": geometry.content_width_twips,
                "centre_tab_twips": geometry.centre_twips,
                "right_tab_twips": geometry.right_twips,
            },
        }


# ---------------------------------------------------------------------------
# PPTX
# ---------------------------------------------------------------------------
def probe_pptx(path: Path) -> Dict[str, Any]:
    with zipfile.ZipFile(path) as archive:
        names = archive.namelist()
        slide_parts = sorted(n for n in names if re.fullmatch(r"ppt/slides/slide\d+\.xml", n))
        slide_part = slide_parts[0]
        root = ET.fromstring(archive.read(slide_part))
        rels = _read_rels(archive, posixpath.join(
            posixpath.dirname(slide_part), "_rels", posixpath.basename(slide_part) + ".rels"))
        frames: List[Dict[str, Any]] = []
        for element in root.iter():
            if ooxml.local_name(element.tag) != "graphicFrame":
                continue
            xfrm = ooxml.child(element, "xfrm")
            off = ooxml.child(xfrm, "off")
            ext = ooxml.child(xfrm, "ext")
            ole = next((e for e in element.iter() if ooxml.local_name(e.tag) == "oleObj"), None)
            pic = next((e for e in element.iter() if ooxml.local_name(e.tag) == "pic"), None)
            blip = next((e for e in element.iter() if ooxml.local_name(e.tag) == "blip"), None)
            rid = ooxml.attr(blip, "embed")
            media_part = _resolve_target(slide_part, rels.get(rid or "", "")) if rid else None
            wmf_bytes = archive.read(media_part) if media_part and media_part in names else None
            pic_xfrm = ooxml.child(pic, "spPr")
            pic_ext = ooxml.child(ooxml.child(pic_xfrm, "xfrm"), "ext")
            entry: Dict[str, Any] = {
                "off_emu": {"x": ooxml.int_attr(off, "x"), "y": ooxml.int_attr(off, "y")},
                "ext_emu": {"cx": ooxml.int_attr(ext, "cx"), "cy": ooxml.int_attr(ext, "cy")},
                "ext_pt": {
                    "cx": (ooxml.int_attr(ext, "cx") or 0) / float(EMU_PER_PT),
                    "cy": (ooxml.int_attr(ext, "cy") or 0) / float(EMU_PER_PT),
                },
                "ole_img_w": ooxml.int_attr(ole, "imgW"),
                "ole_img_h": ooxml.int_attr(ole, "imgH"),
                "ole_prog_id": ooxml.attr(ole, "progId"),
                "pic_ext_emu": {"cx": ooxml.int_attr(pic_ext, "cx"),
                                "cy": ooxml.int_attr(pic_ext, "cy")},
                "media_part": media_part,
            }
            if wmf_bytes is not None:
                entry["wmf"] = parse_wmf(wmf_bytes)
            ident: Dict[str, Any] = {}
            wmf = entry.get("wmf") or {}
            if wmf.get("width_pt") is not None:
                ident["ext_matches_wmf"] = math.isclose(
                    entry["ext_pt"]["cx"], wmf["width_pt"], abs_tol=1e-9) and math.isclose(
                    entry["ext_pt"]["cy"], wmf["height_pt"], abs_tol=1e-9)
                himetric_w = math.floor(wmf["width_pt"] * HIMETRIC_PER_INCH / POINTS_PER_INCH)
                himetric_h = math.floor(wmf["height_pt"] * HIMETRIC_PER_INCH / POINTS_PER_INCH)
                ident["img_from_himetric_floor"] = {
                    "w": himetric_w * EMU_PER_HIMETRIC,
                    "h": himetric_h * EMU_PER_HIMETRIC,
                }
                ident["img_matches_himetric_floor"] = (
                    entry["ole_img_w"] == himetric_w * EMU_PER_HIMETRIC
                    and entry["ole_img_h"] == himetric_h * EMU_PER_HIMETRIC
                )
            entry["identities"] = ident
            frames.append(entry)
        return {"slide_part": slide_part, "frames": frames}


# ---------------------------------------------------------------------------
# Report
# ---------------------------------------------------------------------------
def probe_directory(directory: Path) -> Dict[str, Any]:
    directory = Path(directory)
    report: Dict[str, Any] = {"source": directory.name, "files": {}}
    for name, handler in (("blank-equation.docx", probe_docx),
                          ("quadratic-inline.docx", probe_docx),
                          ("quadratic-slide.pptx", probe_pptx)):
        path = directory / name
        if path.exists():
            report["files"][name] = handler(path)
    return report


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Measure equation geometry in the sample packages")
    parser.add_argument("samples", type=Path, help="directory holding the reference .docx/.pptx files")
    parser.add_argument("--out", type=Path, default=None, help="write the report as JSON")
    args = parser.parse_args(argv)
    report = probe_directory(args.samples)
    text = json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True)
    if args.out is not None:
        args.out.write_text(text + "\n", encoding="utf-8")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
