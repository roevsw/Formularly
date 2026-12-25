"""Clipboard payload builders and parsers for equations.

Produces the multi-flavour payload an editor should put on the system
clipboard so every paste target gets the best representation it understands:

======================  =====================================================
flavour                 consumer
======================  =====================================================
text/html               Word/OneNote/PowerPoint (OMML in an
                        ``<!--[if gte msEquation 12]>`` conditional comment,
                        MathML for browsers, CF_HTML wrapper on Windows)
image/png, image/svg+xml  anything that takes pictures
application/mathml+xml  LibreOffice, browsers, Google Docs
application/x-omml      our add-in / Word (OMML 2006 namespace)
application/x-latex     LaTeX editors
application/x-eqbridge-json  lossless internal paste (AST + metadata)
text/rtf                WordPad/Word fallback with embedded PNG
text/plain              terminal / plain editors
======================  =====================================================
"""
from __future__ import annotations

import base64
import copy
import html as _html
import json
import re
from typing import Dict, Optional, Tuple

from lxml import etree

from . import omml as O
from .namespaces import M, M2004, W, XML
from .xmlutil import clark, localname

MATHML = "http://www.w3.org/1998/Math/MathML"


# ---------------------------------------------------------------------------
# OMML -> MathML (presentation subset, enough for clipboard)
# ---------------------------------------------------------------------------

def _mtag(name: str) -> str:
    return clark(MATHML, name)


def _mrow(children) -> etree._Element:
    row = etree.Element(_mtag("mrow"))
    for c in children:
        if c is not None:
            row.append(c)
    return row


def _wrap_row(children) -> etree._Element:
    kids = [c for c in children if c is not None]
    if len(kids) == 1:
        return kids[0]
    return _mrow(kids)


def _children(el) -> list:
    return [omml_to_mathml(c) for c in el if isinstance(c.tag, str)]


def _slot(el, name: str):
    s = el.find(clark(M, name))
    if s is None:
        return _mrow([])
    return _wrap_row([omml_to_mathml(c) for c in s if isinstance(c.tag, str)])


def omml_to_mathml(el: etree._Element) -> etree._Element:
    """Convert an OMML element to a Presentation MathML element."""
    tag = localname(el.tag)
    if tag in ("oMathPara", "oMath"):
        kids = [omml_to_mathml(c) for c in el if isinstance(c.tag, str)
                and localname(c.tag) not in ("oMathParaPr", "ctrlPr", "oMathParaPr")]
        if tag == "oMathPara":
            maths = [c for c in el if isinstance(c.tag, str) and localname(c.tag) == "oMath"]
            row = _mrow([omml_to_mathml(c) for c in maths])
            row.set("display", "block")
            return row
        return _mrow(kids)
    if tag == "r":
        t = el.find(clark(M, "t"))
        txt = (t.text or "") if t is not None else ""
        rpr = el.find(clark(M, "rPr"))
        nor = rpr is not None and rpr.find(clark(M, "nor")) is not None
        scr = rpr.find(clark(M, "scr")) if rpr is not None else None
        sty = rpr.find(clark(M, "sty")) if rpr is not None else None
        if nor:
            node = etree.Element(_mtag("mtext"))
            node.text = txt
            return node
        # classify
        letters = txt.isalpha()
        node = etree.Element(_mtag("mi" if letters else "mo"))
        node.text = txt
        if letters and sty is not None and sty.get(clark(M, "val")) == "p":
            node.set("mathvariant", "normal")
        if letters and len(txt) > 1:
            node.set("mathvariant", "normal")
        if scr is not None:
            v = scr.get(clark(M, "val"))
            node.set("mathvariant", {"double-struck": "double-struck",
                                     "fraktur": "fraktur", "script": "script",
                                     "sans-serif": "sans-serif",
                                     "monospace": "monospace"}.get(v, "normal"))
        return node
    if tag == "f":
        typ = "normal"
        pr = el.find(clark(M, "fPr"))
        if pr is not None:
            t = pr.find(clark(M, "type"))
            if t is not None and t.get(clark(M, "val")) in ("lin", "skw"):
                typ = "lin"
        node = etree.Element(_mtag("mfrac"))
        if typ == "lin":
            node.set("linethickness", "0")
        node.append(_slot(el, "num"))
        node.append(_slot(el, "den"))
        return node
    if tag == "rad":
        pr = el.find(clark(M, "radPr"))
        hidden = pr is not None and pr.find(clark(M, "degHide")) is not None and \
            pr.find(clark(M, "degHide")).get(clark(M, "val")) in ("1", "on", "true")
        deg_el = el.find(clark(M, "deg"))
        deg_kids = [omml_to_mathml(c) for c in deg_el if isinstance(c.tag, str)] if deg_el is not None else []
        if hidden or not deg_kids:
            node = etree.Element(_mtag("msqrt"))
            node.append(_slot(el, "e"))
            return node
        node = etree.Element(_mtag("mroot"))
        node.append(_slot(el, "e"))
        node.append(_wrap_row(deg_kids))
        return node
    if tag == "sSup":
        n = etree.Element(_mtag("msup")); n.append(_slot(el, "e")); n.append(_slot(el, "sup")); return n
    if tag == "sSub":
        n = etree.Element(_mtag("msub")); n.append(_slot(el, "e")); n.append(_slot(el, "sub")); return n
    if tag == "sSubSup":
        n = etree.Element(_mtag("msubsup")); n.append(_slot(el, "e")); n.append(_slot(el, "sub")); n.append(_slot(el, "sup")); return n
    if tag == "sPre":
        n = etree.Element(_mtag("mmultiscripts"))
        n.append(_slot(el, "e"))
        mp = etree.SubElement(n, _mtag("mprescripts"))
        n.append(_slot(el, "sub")); n.append(_slot(el, "sup"))
        return n
    if tag == "nary":
        pr = el.find(clark(M, "naryPr"))
        chr_ = "∫"
        if pr is not None:
            c = pr.find(clark(M, "chr"))
            if c is not None:
                chr_ = c.get(clark(M, "val"), "∫")
        sub_el = el.find(clark(M, "sub")); sup_el = el.find(clark(M, "sup"))
        sub = _wrap_row([omml_to_mathml(c) for c in sub_el if isinstance(c.tag, str)]) if sub_el is not None else None
        sup = _wrap_row([omml_to_mathml(c) for c in sup_el if isinstance(c.tag, str)]) if sup_el is not None else None
        has_sub = sub is not None and len(sub)
        has_sup = sup is not None and len(sup)
        body = _slot(el, "e")
        op = etree.Element(_mtag("mo")); op.text = chr_
        if has_sub and has_sup:
            n = etree.Element(_mtag("munderover")); n.append(op); n.append(sub); n.append(sup)
        elif has_sub:
            n = etree.Element(_mtag("munder")); n.append(op); n.append(sub)
        elif has_sup:
            n = etree.Element(_mtag("mover")); n.append(op); n.append(sup)
        else:
            n = etree.Element(_mtag("mrow")); n.append(op)
        row = _mrow([n, body])
        return row
    if tag == "d":
        pr = el.find(clark(M, "dPr"))
        beg, end, sep = "(", ")", "|"
        if pr is not None:
            b = pr.find(clark(M, "begChr")); e = pr.find(clark(M, "endChr")); s = pr.find(clark(M, "sepChr"))
            if b is not None: beg = b.get(clark(M, "val"), "(")
            if e is not None: end = e.get(clark(M, "val"), ")")
            if s is not None: sep = s.get(clark(M, "val"), "|")
        n = etree.Element(_mtag("mfenced"))
        n.set("open", beg)
        n.set("close", end)
        if sep != "|":
            n.set("separators", sep)
        for ch in el.findall(clark(M, "e")):
            n.append(_wrap_row([omml_to_mathml(c) for c in ch if isinstance(c.tag, str)]))
        return n
    if tag == "m":
        table = etree.Element(_mtag("mtable"))
        for row in el.findall(clark(M, "mr")):
            tr = etree.SubElement(table, _mtag("mtr"))
            for cell in row.findall(clark(M, "e")):
                td = etree.SubElement(tr, _mtag("mtd"))
                td.append(_wrap_row([omml_to_mathml(c) for c in cell if isinstance(c.tag, str)]))
        return table
    if tag == "eqArr":
        table = etree.Element(_mtag("mtable"))
        for line in el.findall(clark(M, "e")):
            tr = etree.SubElement(table, _mtag("mtr"))
            td = etree.SubElement(tr, _mtag("mtd"))
            td.append(_wrap_row([omml_to_mathml(c) for c in line if isinstance(c.tag, str)]))
        return table
    if tag == "acc":
        pr = el.find(clark(M, "accPr"))
        chr_ = "\u0302"
        if pr is not None:
            c = pr.find(clark(M, "chr"))
            if c is not None:
                chr_ = c.get(clark(M, "val"), chr_)
        n = etree.Element(_mtag("mover"))
        n.set("accent", "true")
        n.append(_slot(el, "e"))
        op = etree.SubElement(n, _mtag("mo")); op.text = chr_
        return n
    if tag == "bar":
        pr = el.find(clark(M, "barPr"))
        pos = "top"
        if pr is not None:
            p = pr.find(clark(M, "pos"))
            if p is not None:
                pos = p.get(clark(M, "val"), "top")
        n = etree.Element(_mtag("mover" if pos == "top" else "munder"))
        n.set("accent", "true" if pos == "top" else "false")
        n.append(_slot(el, "e"))
        op = etree.SubElement(n, _mtag("mo")); op.text = "\u00af" if pos == "top" else "\u0332"
        return n
    if tag == "func":
        return _mrow([_slot(el, "fName"), _slot(el, "e")])
    if tag in ("limLow", "limUpp"):
        n = etree.Element(_mtag("munder" if tag == "limLow" else "mover"))
        n.append(_slot(el, "e"))
        n.append(_slot(el, "lim"))
        return n
    if tag in ("box", "borderBox", "phant"):
        return _slot(el, "e")
    # fallback: mrow of children
    return _mrow(_children(el))


def _rebuild_default_ns(el: etree._Element, *, is_root: bool = False) -> etree._Element:
    tag = el.tag
    ln = localname(tag)
    ns = tag[1:].split("}", 1)[0] if isinstance(tag, str) and tag.startswith("{") else ""
    new = etree.Element(clark(MATHML, ln) if ns == MATHML else tag,
                         nsmap={None: MATHML} if is_root and ns == MATHML else None)
    for k, v in el.attrib.items():
        new.set(k, v)
    new.text = el.text
    for c in el:
        if isinstance(c.tag, str):
            new.append(_rebuild_default_ns(c))
    return new


def mathml_to_string(el: etree._Element) -> str:
    """Serialize MathML with the conventional default namespace."""
    return etree.tostring(_rebuild_default_ns(el, is_root=True), encoding="unicode")


# ---------------------------------------------------------------------------
# OMML for Office HTML clipboard: rewrite to the 2004/12 math namespace
# ---------------------------------------------------------------------------

def _rewrite_ns(el: etree._Element, target_ns: str) -> etree._Element:
    """Deep-copy ``el`` dropping w:rPr/m:ctrlPr and moving OMML to target_ns."""
    tag = el.tag
    ln = localname(tag)
    if ln in ("rPr", "ctrlPr") and tag.startswith("{" + W + "}"):
        return None
    if tag.startswith("{" + M + "}"):
        new = etree.Element(clark(target_ns, ln), nsmap={"m": target_ns})
    else:
        new = etree.Element(tag)
    for k, v in el.attrib.items():
        if k.startswith("{" + M + "}"):
            new.set(clark(target_ns, localname(k)), v)
        elif k.startswith("{" + W + "}"):
            continue
        else:
            new.set(k, v)
    for c in el:
        if not isinstance(c.tag, str):
            continue
        nc = _rewrite_ns(c, target_ns)
        if nc is not None:
            new.append(nc)
    new.text = el.text
    return new


def omml_to_office_html_omml(el: etree._Element) -> str:
    """Serialize OMML for the ``msEquation`` conditional comment (2004/12 ns)."""
    box = el
    if localname(el.tag) == "oMathPara":
        inner = el.find(clark(M, "oMath"))
        box = inner if inner is not None else el
    root = _rewrite_ns(box, M2004)
    # ensure namespace declaration is on the root element
    xml = etree.tostring(root, encoding="unicode")
    if "xmlns:m=" not in xml.split(">", 1)[0]:
        xml = xml.replace("<m:oMath", f'<m:oMath xmlns:m="{M2004}"', 1)
    return xml


# ---------------------------------------------------------------------------
# HTML / CF_HTML
# ---------------------------------------------------------------------------

def build_html_fragment(omml: Optional[etree._Element] = None, *,
                        latex: Optional[str] = None,
                        mathml: Optional[etree._Element] = None,
                        png_bytes: Optional[bytes] = None,
                        include_office_omml: bool = True) -> str:
    """HTML snippet suitable for the ``text/html`` clipboard flavour."""
    if mathml is None and omml is not None:
        mathml = omml_to_mathml(omml)
    fallback = _html.escape(latex or (O.linear_text(omml) if omml is not None else "equation"))
    parts = []
    if include_office_omml and omml is not None:
        office_xml = omml_to_office_html_omml(omml)
        parts.append(f"<!--[if gte msEquation 12]>\n{office_xml}\n<![endif]-->")
    if mathml is not None:
        parts.append(mathml_to_string(mathml))
    if png_bytes is not None:
        b64 = base64.b64encode(png_bytes).decode("ascii")
        parts.append(f'<img alt="{fallback}" src="data:image/png;base64,{b64}"/>')
    else:
        parts.append(f'<span class="math">{fallback}</span>')
    # non-Office fallback block (inverse conditional comment, skipped by Office)
    body = "\n".join(parts)
    return (
        '<html xmlns:o="urn:schemas-microsoft-com:office:office" '
        'xmlns:m="http://schemas.microsoft.com/office/2004/12/omml" '
        'xmlns="http://www.w3.org/TR/REC-html40">\n'
        "<head>\n"
        '  <meta http-equiv="Content-Type" content="text/html; charset=utf-8">\n'
        "</head>\n<body>\n"
        f"{body}\n"
        "</body>\n</html>"
    )


def build_cf_html(html_text: str) -> bytes:
    """Wrap HTML in the Windows CF_HTML (HTML Format) header."""
    data = html_text.encode("utf-8")
    header_tpl = (
        "Version:0.9\r\n"
        "StartHTML:{start_html:010d}\r\n"
        "EndHTML:{end_html:010d}\r\n"
        "StartFragment:{start_frag:010d}\r\n"
        "EndFragment:{end_frag:010d}\r\n"
    )
    base = len(header_tpl.format(start_html=0, end_html=0, start_frag=0, end_frag=0).encode("utf-8"))
    frag_start = data.find(b"<html")
    if frag_start < 0:
        frag_start = 0
    frag_end = data.rfind(b"</html>")
    frag_end = len(data) if frag_end < 0 else frag_end + len(b"</html>")
    header = header_tpl.format(
        start_html=base, end_html=base + len(data),
        start_frag=base + frag_start, end_frag=base + frag_end,
    ).encode("ascii")
    return header + data


def _convert_math_ns(el: etree._Element, src_ns: str, dst_ns: str) -> etree._Element:
    """Recursively move math elements/attributes from src_ns to dst_ns."""
    tag = el.tag
    if isinstance(tag, str) and tag.startswith("{" + src_ns + "}"):
        new = etree.Element(clark(dst_ns, localname(tag)))
    else:
        new = etree.Element(tag)
    for k, v in el.attrib.items():
        if k.startswith("{" + src_ns + "}"):
            new.set(clark(dst_ns, localname(k)), v)
        else:
            new.set(k, v)
    new.text = el.text
    for c in el:
        if isinstance(c.tag, str):
            new.append(_convert_math_ns(c, src_ns, dst_ns))
    return new


def extract_omml_from_word_html(html_text: str, *, target_ns: str = M) -> Optional[etree._Element]:
    """Pull the OMML payload out of Word's HTML clipboard conditional comment.

    Word writes the OMML 2004/12 namespace in HTML; by default the result is
    converted to the ISO/IEC 29500 OMML namespace used in .docx/.pptx.
    """
    m = re.search(r"<!--\[if gte msEquation 12\]>(.*?)<!\[endif\]-->", html_text, re.S)
    if not m:
        return None
    payload = m.group(1).strip()
    try:
        root = etree.fromstring(payload.encode("utf-8"))
    except Exception:  # noqa: BLE001
        return None
    return _convert_math_ns(root, M2004, target_ns)


def extract_mathml_from_html(html_text: str) -> Optional[etree._Element]:
    m = re.search(r"<math\b.*?</math>", html_text, re.S)
    if not m:
        return None
    try:
        return etree.fromstring(m.group(0).encode("utf-8"))
    except Exception:  # noqa: BLE001
        return None


# ---------------------------------------------------------------------------
# RTF with embedded PNG
# ---------------------------------------------------------------------------

def _rtf_escape_text(s: str) -> str:
    out = []
    for ch in s:
        if ch in "\\{}":
            out.append("\\" + ch)
        elif ord(ch) < 128:
            out.append(ch)
        else:
            for unit in ch.encode("utf-16-le"):
                pass
            code = ord(ch)
            if code <= 0xFFFF:
                out.append(f"\\u{code if code < 32768 else code - 65536}?")
            else:
                code -= 0x10000
                hi = 0xD800 + (code >> 10)
                lo = 0xDC00 + (code & 0x3FF)
                out.append(f"\\u{hi - 65536}?\\u{lo - 65536}?")
    return "".join(out)


def build_rtf(png_bytes: Optional[bytes], *, width_twips: int = 1440,
              height_twips: int = 450, alt_text: str = "") -> bytes:
    """Minimal RTF document embedding the equation PNG (\\pngblip)."""
    parts = [r"{\rtf1\ansi\deff0{\fonttbl{\f0 Cambria Math;}}"]
    if alt_text:
        parts.append(r"{\*\alt " + _rtf_escape_text(alt_text) + "}")
    parts.append(r"\pard\qc ")
    if png_bytes:
        hexs = png_bytes.hex()
        parts.append(
            r"{\pict\pngblip\picwgoal%d\pichgoal%d " % (width_twips, height_twips)
        )
        # line-wrap hex for readability
        for i in range(0, len(hexs), 128):
            parts.append(hexs[i:i + 128])
        parts.append("}")
    else:
        parts.append(_rtf_escape_text(alt_text))
    parts.append("}")
    return "".join(parts).encode("ascii")


# ---------------------------------------------------------------------------
# Payload assembly
# ---------------------------------------------------------------------------

def build_clipboard_payload(*, omml: Optional[etree._Element] = None,
                            latex: Optional[str] = None,
                            ast: Optional[dict] = None,
                            png_bytes: Optional[bytes] = None,
                            svg_bytes: Optional[bytes] = None,
                            eq_id: Optional[str] = None,
                            plain: str = "linear",
                            cf_html: bool = True) -> Dict[str, bytes]:
    """Return ``{flavour: bytes}`` for the system clipboard.

    ``cf_html=True`` wraps the HTML in the Windows CF_HTML header; macOS and
    browsers take the raw ``text/html`` string (pass ``cf_html=False``).
    """
    out: Dict[str, bytes] = {}
    if omml is not None:
        if localname(omml.tag) == "oMathPara":
            inner = omml.find(clark(M, "oMath"))
            omml_inline = inner if inner is not None else omml
        else:
            omml_inline = omml
        out["application/x-omml"] = etree.tostring(omml_inline, encoding="utf-8")
        mathml = omml_to_mathml(omml)
        out["application/mathml+xml"] = mathml_to_string(mathml).encode("utf-8")
        frag = build_html_fragment(omml, latex=latex, mathml=mathml,
                                   png_bytes=png_bytes, include_office_omml=True)
        out["text/html"] = build_cf_html(frag) if cf_html else frag.encode("utf-8")
        if plain == "latex":
            out["text/plain"] = (latex or O.omml_to_latex(omml)).encode("utf-8")
        else:
            out["text/plain"] = O.linear_text(omml).encode("utf-8")
        if latex:
            out["application/x-latex"] = latex.encode("utf-8")
    else:
        text = latex or ""
        frag = build_html_fragment(None, latex=latex, png_bytes=png_bytes)
        out["text/html"] = build_cf_html(frag) if cf_html else frag.encode("utf-8")
        out["text/plain"] = text.encode("utf-8")
        if latex:
            out["application/x-latex"] = latex.encode("utf-8")
    if png_bytes is not None:
        out["image/png"] = png_bytes
    if svg_bytes is not None:
        out["image/svg+xml"] = svg_bytes
    out["text/rtf"] = build_rtf(png_bytes, alt_text=latex or (O.linear_text(omml) if omml is not None else ""))
    if ast is not None or eq_id is not None:
        out["application/x-eqbridge-json"] = json.dumps(
            {"version": 1, "id": eq_id, "latex": latex, "ast": ast or {}},
            ensure_ascii=False).encode("utf-8")
    return out


def parse_clipboard_payload(flavours: Dict[str, bytes]) -> dict:
    """Best-effort parse of the flavours we wrote (used when pasting)."""
    res: Dict[str, object] = {"source": None, "omml": None, "latex": None, "ast": None}
    if "application/x-eqbridge-json" in flavours:
        try:
            obj = json.loads(flavours["application/x-eqbridge-json"].decode("utf-8"))
            res.update(source="eqbridge-json", latex=obj.get("latex"), ast=obj.get("ast"))
            if obj.get("latex"):
                return res
        except Exception:  # noqa: BLE001
            pass
    if "application/x-omml" in flavours:
        try:
            res["omml"] = etree.fromstring(flavours["application/x-omml"])
            res["source"] = "omml"
            return res
        except Exception:  # noqa: BLE001
            pass
    if "text/html" in flavours:
        html_text = flavours["text/html"].decode("utf-8", "replace")
        om = extract_omml_from_word_html(html_text)
        if om is not None:
            res["omml"] = om
            res["source"] = "html-office-omml"
            return res
        mm = extract_mathml_from_html(html_text)
        if mm is not None:
            res["source"] = "html-mathml"
            res["mathml"] = mm
            return res
    if "application/mathml+xml" in flavours:
        try:
            res["mathml"] = etree.fromstring(flavours["application/mathml+xml"])
            res["source"] = "mathml"
        except Exception:  # noqa: BLE001
            pass
    if "application/x-latex" in flavours:
        res["latex"] = flavours["application/x-latex"].decode("utf-8")
        res["source"] = res["source"] or "latex"
    if res["source"] is None and "text/plain" in flavours:
        res["source"] = "text"
        res["latex"] = flavours["text/plain"].decode("utf-8", "replace")
    return res
