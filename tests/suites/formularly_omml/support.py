"""Shared helpers for the OMML interop tests."""
from __future__ import annotations

import io
import os
import sys
import zipfile
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def find_repo() -> Optional[Path]:
    cur = HERE
    for _ in range(8):
        if (cur / "examples" / "equation-samples.docx").exists():
            return cur
        cur = cur.parent
    return None


REPO = find_repo()


def repo_path(*parts: str) -> Optional[Path]:
    if REPO is None:
        return None
    p = REPO.joinpath(*parts)
    return p if p.exists() else None


FIXTURES = HERE / "fixtures"


def legacy_example(name: str) -> Optional[Path]:
    """A legacy (OMML) sample document kept for the converter tests."""
    p = FIXTURES / name
    return p if p.exists() else None


def mtef_sample(name: str) -> Optional[Path]:
    candidates = []
    env = os.environ.get("FORMULARLY_SAMPLE_DIR")
    if env:
        candidates.append(Path(env) / name)
    for candidate in candidates:
        if candidate.exists():
            return candidate
    return None


def template_path(kind: str) -> Optional[Path]:
    return repo_path("equation_editor", "eqbridge", "templates", f"blank.{kind}")


M_NS = "http://schemas.openxmlformats.org/officeDocument/2006/math"
W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
P_NS = "http://schemas.openxmlformats.org/presentationml/2006/main"
A_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"
A14_NS = "http://schemas.microsoft.com/office/drawing/2010/main"
MC_NS = "http://schemas.openxmlformats.org/markup-compatibility/2006"
R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"


def clark(ns: str, local: str) -> str:
    return f"{{{ns}}}{local}"


def wq(local: str) -> str:
    return clark(W_NS, local)


def mq(local: str) -> str:
    return clark(M_NS, local)


def pq(local: str) -> str:
    return clark(P_NS, local)


def aq(local: str) -> str:
    return clark(A_NS, local)


OMML_SIMPLE_INLINE = (
    f'<m:oMath xmlns:m="{M_NS}" xmlns:w="{W_NS}">'
    '<m:r><m:t>x</m:t></m:r>'
    '<m:r><m:rPr><m:sty m:val="p"/></m:rPr><m:t>=</m:t></m:r>'
    '<m:sSup><m:e><m:r><m:t>y</m:t></m:r></m:e>'
    '<m:sup><m:r><m:rPr><m:sty m:val="p"/></m:rPr><m:t>2</m:t></m:r></m:sup></m:sSup>'
    '</m:oMath>'
)

OMML_SIMPLE_DISPLAY = (
    f'<m:oMathPara xmlns:m="{M_NS}" xmlns:w="{W_NS}">'
    '<m:oMathParaPr><m:jc m:val="center"/></m:oMathParaPr>'
    '<m:oMath><m:f><m:num><m:r><m:t>a</m:t></m:r></m:num>'
    '<m:den><m:r><m:t>b</m:t></m:r></m:den></m:f></m:oMath>'
    '</m:oMathPara>'
)


def make_docx(paragraphs: Iterable[Tuple[str, str]], *, header_xml: Optional[str] = None,
              footnotes_xml: Optional[str] = None) -> bytes:
    """Build a .docx from the blank template with OMML content.

    ``paragraphs`` is a sequence of ``("inline"|"display"|"text", xml_or_text)``.
    """
    from equation_editor.formularly_omml.opc import Package
    import xml.etree.ElementTree as ET

    tpl = template_path("docx")
    if tpl is None:
        raise RuntimeError("blank.docx template not found")
    pkg = Package(str(tpl))
    doc = pkg.xml("word/document.xml")
    body = next(c for c in doc if c.tag == wq("body"))
    for c in list(body):
        if c.tag == wq("p"):
            body.remove(c)
    sect = next((c for c in body if c.tag == wq("sectPr")), None)
    insert_at = list(body).index(sect) if sect is not None else len(body)
    for kind, content in paragraphs:
        if kind == "raw":
            body.insert(insert_at, ET.fromstring(content))
            insert_at += 1
            continue
        p = ET.Element(wq("p"))
        if kind == "text":
            r = ET.SubElement(p, wq("r"))
            t = ET.SubElement(r, wq("t"))
            t.text = content
        else:
            p.append(ET.fromstring(content))
        body.insert(insert_at, p)
        insert_at += 1
    pkg.set_xml("word/document.xml", doc)
    if header_xml is not None:
        root = ET.fromstring(header_xml)
        pkg.create_xml("word/header1.xml", root)
        ct = pkg.content_types()
        ct.ensure_override("word/header1.xml",
                           "application/vnd.openxmlformats-officedocument.wordprocessingml.header+xml")
        ct.flush()
        rels = pkg.rels("word/document.xml")
        rid = rels.ensure("http://schemas.openxmlformats.org/officeDocument/2006/relationships/header",
                          "word/header1.xml")
        # Reference it from sectPr when present.
        if sect is not None:
            href = ET.SubElement(sect, wq("headerReference"))
            href.set(wq("type"), "default")
            href.set(clark(R_NS, "id"), rid)
            pkg.set_xml("word/document.xml", doc)
    if footnotes_xml is not None:
        root = ET.fromstring(footnotes_xml)
        pkg.create_xml("word/footnotes.xml", root)
        ct = pkg.content_types()
        ct.ensure_override("word/footnotes.xml",
                           "application/vnd.openxmlformats-officedocument.wordprocessingml.footnotes+xml")
        ct.flush()
    return pkg.save()


def make_pptx(shape_xmls: Iterable[str]) -> bytes:
    """Build a .pptx from the blank template with legacy equation shapes."""
    from equation_editor.formularly_omml.opc import Package
    import xml.etree.ElementTree as ET

    tpl = template_path("pptx")
    if tpl is None:
        raise RuntimeError("blank.pptx template not found")
    pkg = Package(str(tpl))
    slide = pkg.xml("ppt/slides/slide1.xml")
    sptree = next(e for e in slide.iter() if e.tag == pq("spTree"))
    nsmesh = (f'xmlns:p="{P_NS}" xmlns:a="{A_NS}" xmlns:r="{R_NS}" '
              f'xmlns:m="{M_NS}" xmlns:a14="{A14_NS}" xmlns:mc="{MC_NS}"')
    next_id = 2
    for shape_xml in shape_xmls:
        wrapper = f"<root {nsmesh}>{shape_xml}</root>"
        shape = ET.fromstring(wrapper.encode("utf-8"))[0]
        for el in shape.iter():
            if el.tag == pq("cNvPr"):
                el.set("id", str(next_id))
        next_id += 1
        sptree.append(shape)
    pkg.set_xml("ppt/slides/slide1.xml", slide)
    return pkg.save()


def legacy_pptx_shape(omml: str, *, name: str = "Equation", descr: str = "",
                      trailing_text: str = "", x: int = 914400, y: int = 1600000,
                      cx: int = 5486400, cy: int = 914400) -> str:
    """A PowerPoint text-box shape containing legacy ``a14:m`` OMML."""
    descr_attr = f' descr="{descr}"' if descr else ""
    trailing = (f'<a:r><a:rPr lang="en-US"/><a:t>{trailing_text}</a:t></a:r>'
                if trailing_text else "")
    return (
        f'<p:sp><p:nvSpPr><p:cNvPr id="2" name="{name}"{descr_attr}/>'
        '<p:cNvSpPr txBox="1"/><p:nvPr/></p:nvSpPr>'
        f'<p:spPr><a:xfrm><a:off x="{x}" y="{y}"/><a:ext cx="{cx}" cy="{cy}"/></a:xfrm>'
        '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom><a:noFill/></p:spPr>'
        '<p:txBody><a:bodyPr wrap="square" lIns="0" tIns="0" rIns="0" bIns="0" anchor="ctr"/>'
        '<a:lstStyle/><a:p><a:pPr algn="ctr"/><mc:AlternateContent>'
        '<mc:Choice Requires="a14"><a14:m>'
        f'{omml}'
        '</a14:m></mc:Choice><mc:Fallback><a:r><a:t>legacy</a:t></a:r></mc:Fallback>'
        f'</mc:AlternateContent>{trailing}</a:p></p:txBody></p:sp>'
    )
