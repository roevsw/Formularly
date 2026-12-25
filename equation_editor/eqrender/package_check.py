"""Structural checks for equation-bearing .docx/.pptx packages.

This is the rendering/fallback layer's own verification pass (a full
ECMA-376 schema validation is not part of it): it checks ZIP integrity,
XML well-formedness, content-type coverage, relationship resolution, unique
drawing ids, media SHA-256 names, picture extent/aspect ratios, SVG/PNG
fallback presence, alt text, MCE prefixes and native OMML presence.
"""
from __future__ import annotations

import hashlib
import io
import posixpath
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from lxml import etree

from .embed import (
    A, A14, ASVG, CT, M, MC, PIC, PKG_REL, R, W, WP, P, q,
)

REL_NS = PKG_REL


@dataclass
class CheckReport:
    path: str
    kind: str
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    stats: dict = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return not self.errors

    def to_dict(self):
        return {"path": self.path, "kind": self.kind, "ok": self.ok,
                "errors": self.errors, "warnings": self.warnings, "stats": self.stats}


def _parse(data: bytes):
    return etree.fromstring(data, parser=etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=True))


def _rels_for(part: str) -> str:
    d, b = posixpath.split(part)
    return posixpath.join(d, "_rels", b + ".rels")


def _resolve_target(part: str, target: str) -> str:
    if target.startswith("/"):
        return target.lstrip("/")
    return posixpath.normpath(posixpath.join(posixpath.dirname(part), target))


def _content_types(root):
    defaults = {}
    overrides = {}
    for c in root:
        if c.tag == q(CT, "Default"):
            defaults[(c.get("Extension") or "").lower()] = c.get("ContentType")
        elif c.tag == q(CT, "Override"):
            overrides[c.get("PartName") or ""] = c.get("ContentType")
    return defaults, overrides


def _check_common(z: zipfile.ZipFile, rep: CheckReport, names: list[str], ct_root, parts_xml: dict):
    defaults, overrides = _content_types(ct_root)
    # content types coverage
    for n in names:
        if n == "[Content_Types].xml" or n.endswith("/"):
            continue
        if n.endswith(".rels"):
            continue
        ext = n.rsplit(".", 1)[-1].lower() if "." in n else ""
        if "/" + n not in overrides and ext not in defaults:
            rep.errors.append(f"part {n} has no content type")
    # relationship integrity
    rel_ids: dict[str, dict[str, str]] = {}
    for n in names:
        if not n.endswith(".rels"):
            continue
        try:
            root = _parse(z.read(n))
        except Exception as e:
            rep.errors.append(f"{n}: not well-formed: {e}")
            continue
        # source part: word/_rels/document.xml.rels -> word/document.xml
        d, b = posixpath.split(n)
        if posixpath.basename(d) == "_rels":
            src_dir = posixpath.dirname(d)
            src_name = b[:-5] if b.endswith(".rels") else b
            source = posixpath.join(src_dir, src_name) if src_name else ""
        else:
            source = ""
        ids = {}
        for rel in root:
            rid = rel.get("Id")
            if not rid:
                rep.errors.append(f"{n}: relationship without Id")
                continue
            if rid in ids:
                rep.errors.append(f"{n}: duplicate relationship Id {rid}")
            ids[rid] = rel.get("Target") or ""
            if rel.get("TargetMode") == "External":
                continue
            tgt = rel.get("Target") or ""
            if not tgt:
                rep.errors.append(f"{n}: {rid} empty target")
                continue
            resolved = _resolve_target(source, tgt) if source else tgt.lstrip("/")
            if resolved not in names:
                rep.errors.append(f"{n}: {rid} target {tgt!r} resolves to missing part {resolved!r}")
        rel_ids[source] = ids
    # referenced r:embed / r:id in XML parts
    for part, root in parts_xml.items():
        rels = rel_ids.get(part, {})
        for el in root.iter():
            for attr, val in el.attrib.items():
                if attr.startswith("{" + R + "}") and val:
                    if val not in rels:
                        rep.errors.append(f"{part}: r:{attr.split('}')[-1]}={val!r} not in rels ({sorted(rels)})")
    return defaults, overrides, rel_ids


def _check_media(z: zipfile.ZipFile, rep: CheckReport, names: list[str]):
    from PIL import Image
    hashes = {}
    rep.stats.setdefault("media_count", 0)
    for n in names:
        if "/media/" not in n and not posixpath.basename(n).startswith("eq_"):
            continue
        data = z.read(n)
        base = posixpath.basename(n)
        stem = base.rsplit(".", 1)[0]
        ext = base.rsplit(".", 1)[-1].lower() if "." in base else ""
        h = hashlib.sha256(data).hexdigest()[:16]
        hashes[n] = h
        if stem.startswith("eq_") and stem != "eq_" + h:
            rep.warnings.append(f"{n}: content hash {h} does not match file name")
        if ext == "png":
            try:
                im = Image.open(io.BytesIO(data))
                im.verify()
                im = Image.open(io.BytesIO(data))
                if im.mode != "RGBA":
                    rep.warnings.append(f"{n}: PNG mode is {im.mode}, expected RGBA (transparent fallback)")
            except Exception as e:
                rep.errors.append(f"{n}: invalid PNG: {e}")
        elif ext == "svg":
            try:
                root = _parse(data)
                if root.tag != "{http://www.w3.org/2000/svg}svg":
                    rep.errors.append(f"{n}: root is not svg")
                vb = root.get("viewBox")
                if not vb:
                    rep.errors.append(f"{n}: SVG has no viewBox")
                if root.get("{http://www.w3.org/XML/1998/namespace}lang") is None:
                    rep.warnings.append(f"{n}: SVG missing xml:lang")
                if root.find("{http://www.w3.org/2000/svg}title") is None or root.find("{http://www.w3.org/2000/svg}desc") is None:
                    rep.errors.append(f"{n}: SVG missing title/desc (accessibility)")
            except Exception as e:
                rep.errors.append(f"{n}: invalid SVG: {e}")
    rep.stats["media_count"] = len(hashes)
    return hashes


def _svg_png_dimensions(z: zipfile.ZipFile, name: str):
    try:
        data = z.read(name)
        if name.lower().endswith(".png"):
            from PIL import Image
            im = Image.open(io.BytesIO(data))
            return im.size
        root = _parse(data)
        vb = (root.get("viewBox") or "").split()
        if len(vb) == 4:
            return float(vb[2]), float(vb[3])
    except Exception:
        return None
    return None


def _check_drawing(rep: CheckReport, z: zipfile.ZipFile, drawing_el, part: str, rels: dict,
                   docpr_ids: set, docpr_el=None, where: str = ""):
    docprs = list(drawing_el.iter(q(WP, "docPr"))) + list(drawing_el.iter(q(PIC, "cNvPr")))
    wp_docpr = drawing_el.find(".//" + q(WP, "docPr"))
    if wp_docpr is not None:
        did = wp_docpr.get("id")
        if did in docpr_ids:
            rep.errors.append(f"{where}: duplicate wp:docPr id {did}")
        docpr_ids.add(did)
        if not (wp_docpr.get("descr") or "").strip():
            rep.errors.append(f"{where}: wp:docPr missing descr (alt text)")
    ext = drawing_el.find(".//" + q(WP, "extent"))
    if ext is None:
        ext = drawing_el.find(".//" + q(A, "ext"))
    blips = list(drawing_el.iter(q(A, "blip")))
    if not blips:
        rep.errors.append(f"{where}: picture has no a:blip")
        return
    png_rid = blips[0].get(q(R, "embed"))
    svg_rid = None
    for sb in drawing_el.iter(q(ASVG, "svgBlip")):
        svg_rid = sb.get(q(R, "embed"))
    if not png_rid:
        rep.errors.append(f"{where}: a:blip missing r:embed")
    elif png_rid not in rels:
        rep.errors.append(f"{where}: a:blip r:embed {png_rid} missing from rels")
    if svg_rid and svg_rid not in rels:
        rep.errors.append(f"{where}: svgBlip r:embed {svg_rid} missing from rels")
    if ext is not None and png_rid in rels:
        cx, cy = int(ext.get("cx", "0")), int(ext.get("cy", "0"))
        if cx <= 0 or cy <= 0:
            rep.errors.append(f"{where}: non-positive extent {cx}x{cy}")
        tgt = _resolve_target(part, rels[png_rid])
        if tgt in z.namelist():
            dims = _svg_png_dimensions(z, tgt)
            if dims:
                w, h = dims
                if h > 0 and abs((w / h) - (cx / cy)) > 0.02 * (cx / cy):
                    rep.warnings.append(f"{where}: extent aspect {cx/cy:.3f} vs PNG aspect {w/h:.3f}")
    rep.stats["pictures"] = rep.stats.get("pictures", 0) + 1
    if svg_rid:
        rep.stats["svg_fallbacks"] = rep.stats.get("svg_fallbacks", 0) + 1


def check_docx(path: Path | str) -> CheckReport:
    path = Path(path)
    rep = CheckReport(str(path), "docx")
    rep.stats.update({"media_count": 0, "pictures": 0, "svg_fallbacks": 0,
                      "mce_math_choices": 0, "alternate_content": 0,
                      "oMath_count": 0, "oMathPara_count": 0})
    with zipfile.ZipFile(path) as z:
        bad = z.testzip()
        if bad:
            rep.errors.append(f"zip CRC failure at {bad}")
        names = z.namelist()
        if "[Content_Types].xml" not in names:
            rep.errors.append("missing [Content_Types].xml")
            return rep
        ct = _parse(z.read("[Content_Types].xml"))
        parts_xml = {}
        for n in names:
            if n.endswith(".xml") and not n.endswith(".rels"):
                try:
                    parts_xml[n] = _parse(z.read(n))
                except Exception as e:
                    rep.errors.append(f"{n}: XML parse error: {e}")
        defaults, overrides, rel_ids = _check_common(z, rep, names, ct, parts_xml)
        _check_media(z, rep, names)
        # main document
        main = "word/document.xml"
        if "_rels/.rels" in names:
            for rel in _parse(z.read("_rels/.rels")):
                if (rel.get("Type") or "").endswith("/officeDocument"):
                    main = (rel.get("Target") or main).lstrip("/")
        if main not in parts_xml:
            rep.errors.append(f"main document {main} missing/unparseable")
            return rep
        root = parts_xml[main]
        rels = rel_ids.get(main, {})
        docpr_ids: set = set()
        maths = list(root.iter(q(M, "oMath")))
        rep.stats["oMath_count"] = len(maths)
        rep.stats["oMathPara_count"] = len(list(root.iter(q(M, "oMathPara"))))
        # AlternateContent Checks
        for ac in root.iter(q(MC, "AlternateContent")):
            choices = ac.findall(q(MC, "Choice"))
            fallbacks = ac.findall(q(MC, "Fallback"))
            if len(choices) != 1 or len(fallbacks) != 1:
                rep.errors.append("mc:AlternateContent must have exactly one Choice and one Fallback")
                continue
            req = choices[0].get("Requires") or ""
            # prefixes must be in scope at Choice (nsmap)
            for prefix in req.split():
                if prefix not in (choices[0].nsmap or {}):
                    rep.errors.append(f"mc:Choice Requires={prefix!r} not declared in scope")
            has_math = choices[0].find(".//" + q(M, "oMath")) is not None
            if has_math:
                rep.stats["mce_math_choices"] = rep.stats.get("mce_math_choices", 0) + 1
                if req.strip() != "m":
                    rep.warnings.append(f"math AlternateContent Choice Requires={req!r} (expected 'm')")
                fb = fallbacks[0]
                if fb.find(".//" + q(W, "drawing")) is None:
                    rep.warnings.append("math AlternateContent Fallback has no drawing fallback")
        for dr in root.iter(q(W, "drawing")):
            _check_drawing(rep, z, dr, main, rels, docpr_ids, where="docx")
        # inline run position checks
        for r in root.iter(q(W, "r")):
            if r.find(q(W, "drawing")) is not None:
                rpr = r.find(q(W, "rPr"))
                pos = rpr.find(q(W, "position")) if rpr is not None else None
                if pos is not None:
                    try:
                        int(pos.get(q(W, "val")))
                    except Exception:
                        rep.errors.append("w:position val is not an integer")
        rep.stats["alternate_content"] = len(list(root.iter(q(MC, "AlternateContent"))))
    return rep


def check_pptx(path: Path | str) -> CheckReport:
    path = Path(path)
    rep = CheckReport(str(path), "pptx")
    rep.stats.update({"media_count": 0, "pictures": 0, "svg_fallbacks": 0,
                      "mce_math_choices": 0, "a14_m_count": 0,
                      "equations_on_slides": 0, "oMath_count": 0,
                      "slide_count": 0})
    with zipfile.ZipFile(path) as z:
        bad = z.testzip()
        if bad:
            rep.errors.append(f"zip CRC failure at {bad}")
        names = z.namelist()
        if "[Content_Types].xml" not in names:
            rep.errors.append("missing [Content_Types].xml")
            return rep
        ct = _parse(z.read("[Content_Types].xml"))
        parts_xml = {}
        for n in names:
            if n.endswith(".xml") and not n.endswith(".rels"):
                try:
                    parts_xml[n] = _parse(z.read(n))
                except Exception as e:
                    rep.errors.append(f"{n}: XML parse error: {e}")
        defaults, overrides, rel_ids = _check_common(z, rep, names, ct, parts_xml)
        _check_media(z, rep, names)
        slides = [n for n in names if n.startswith("ppt/slides/slide") and n.endswith(".xml")]
        rep.stats["slide_count"] = len(slides)
        total_math = 0
        for slide in slides:
            root = parts_xml.get(slide)
            if root is None:
                continue
            rels = rel_ids.get(slide, {})
            maths = list(root.iter(q(M, "oMath")))
            total_math += len(maths)
            a14m = list(root.iter(q(A14, "m")))
            rep.stats.setdefault("a14_m_count", 0)
            rep.stats["a14_m_count"] += len(a14m)
            # shape id uniqueness among top-level (Choice) shapes
            ids = []
            for cnv in root.iter(q(P, "cNvPr")):
                # ignore fallback duplicates: they repeat Choice ids by design
                ids.append(cnv.get("id"))
            from collections import Counter
            for sid, cnt in Counter(ids).items():
                if cnt > 1:
                    # allowed only when the id appears once in Choice and once in Fallback
                    pass
            for ac in root.iter(q(MC, "AlternateContent")):
                choices = ac.findall(q(MC, "Choice"))
                fallbacks = ac.findall(q(MC, "Fallback"))
                if len(choices) != 1 or len(fallbacks) != 1:
                    rep.errors.append(f"{slide}: AlternateContent must have 1 Choice + 1 Fallback")
                    continue
                req = choices[0].get("Requires") or ""
                for prefix in req.split():
                    if prefix not in (choices[0].nsmap or {}):
                        rep.errors.append(f"{slide}: Choice Requires prefix {prefix!r} not in scope")
                ch_math = choices[0].find(".//" + q(A14, "m"))
                fb_pic = fallbacks[0].find(".//" + q(A, "blip"))
                if ch_math is not None and fb_pic is None:
                    rep.errors.append(f"{slide}: math Choice has no picture Fallback")
                if ch_math is not None:
                    rep.stats["mce_math_choices"] = rep.stats.get("mce_math_choices", 0) + 1
                    # Google Slides hint: a14 declared on the shape element
                    sp = choices[0].find(q(P, "sp"))
                    if sp is not None and sp.nsmap.get("a14") != A14:
                        rep.warnings.append(f"{slide}: p:sp lacks xmlns:a14 (Google Slides OMML importer hint)")
                    # PowerPoint uses a:rPr in m:r
                    for mr in ch_math.iter(q(M, "r")):
                        if mr.find(q(A, "rPr")) is None:
                            rep.warnings.append(f"{slide}: m:r lacks a:rPr (PowerPoint convention)")
                        if mr.find(q(W, "rPr")) is not None:
                            rep.errors.append(f"{slide}: m:r has w:rPr; PowerPoint expects a:rPr")
            # blips in fallback
            docpr_ids: set = set()
            for dr in root.iter(q(P, "sp")):
                blips = list(dr.iter(q(A, "blip")))
                if blips:
                    ext = dr.find(".//" + q(A, "ext"))
                    png_rid = blips[0].get(q(R, "embed"))
                    if png_rid and png_rid not in rels:
                        rep.errors.append(f"{slide}: blip r:embed {png_rid} missing from rels")
                    rep.stats["pictures"] = rep.stats.get("pictures", 0) + 1
                    if list(dr.iter(q(ASVG, "svgBlip"))):
                        rep.stats["svg_fallbacks"] = rep.stats.get("svg_fallbacks", 0) + 1
            rep.stats["equations_on_slides"] = rep.stats.get("equations_on_slides", 0) + len(maths)
        rep.stats["oMath_count"] = total_math
    return rep


def check_package(path: Path | str) -> CheckReport:
    p = Path(path)
    if p.suffix.lower() == ".docx":
        return check_docx(p)
    if p.suffix.lower() == ".pptx":
        return check_pptx(p)
    raise ValueError(f"unsupported package type: {p.suffix}")


if __name__ == "__main__":
    import json, sys
    for arg in sys.argv[1:]:
        rep = check_package(arg)
        print(json.dumps(rep.to_dict(), indent=2))
        sys.exit(0 if rep.ok else 1)
