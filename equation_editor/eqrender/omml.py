"""OMML (Office Math Markup Language) -> presentation MathML front-end.

This is intentionally a *rendering* front-end: it converts every OMML
construct needed to lay out an equation (fractions, radicals, scripts, n-ary
operators, delimiters, matrices/equation arrays, functions, accents, bars,
group characters, limits, boxes, phantoms) into presentation MathML, which the
layout engine consumes.  It is namespace-prefix agnostic (matching by local
name) and tolerates ``mc:AlternateContent`` wrappers.

The canonical OMML AST / LaTeX / MathML bijection lives in the content-layer
work; this module exists so the rendering pipeline is self-contained and can
be tested on OMML taken straight out of a .docx or a14:m in a .pptx.
"""
from __future__ import annotations

from typing import Optional

from lxml import etree

from .mathml import MNode

M_NS = "http://schemas.openxmlformats.org/officeDocument/2006/math"
W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
A_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"
A14_NS = "http://schemas.microsoft.com/office/drawing/2010/main"
MC_NS = "http://schemas.openxmlformats.org/markup-compatibility/2006"

_COMBINING_ACCENTS = {
    "\u0302": "\u02c6", "\u0303": "\u02dc", "\u0304": "\u00af", "\u0305": "\u203e",
    "\u20d7": "\u2192", "\u20d6": "\u2190", "\u20e1": "\u2194", "\u0307": "\u02d9",
    "\u0308": "\u00a8", "\u030c": "\u02c7", "\u0306": "\u02d8", "\u030a": "\u02da",
    "\u0301": "\u00b4", "\u0300": "`", "\u20d0": "\u20d0", "\u20d1": "\u20d1",
    "\u20d2": "\u2223", "\u20d3": "\u2223", "\u20e5": "\\", "\u20e6": "\u2225",
    "\u0332": "_", "\u0331": "_",
}


def _ln(tag) -> str:
    if not isinstance(tag, str):
        return ""
    if "}" in tag:
        return tag.rsplit("}", 1)[1]
    if ":" in tag:
        return tag.rsplit(":", 1)[1]
    return tag


def _local_attr(el, name: str) -> Optional[str]:
    for k, v in el.attrib.items():
        if _ln(k) == name:
            return v
    return None


def _child(el, name: str):
    for c in el:
        if isinstance(c.tag, str) and _ln(c.tag) == name:
            return c
    return None


def _children(el, name: Optional[str] = None) -> list:
    out = []
    for c in el:
        if not isinstance(c.tag, str):
            continue
        if name is None or _ln(c.tag) == name:
            out.append(c)
    return out


def _val(el, name: str, default: Optional[str] = None) -> Optional[str]:
    """Get a property child ``name``'s m:val attribute (or element text)."""
    if el is None:
        return default
    c = _child(el, name)
    if c is None:
        return default
    v = _local_attr(c, "val")
    if v is not None:
        return v
    return (c.text or "").strip() or default


def _truthy(v: Optional[str]) -> bool:
    return (v or "").strip().lower() in ("1", "on", "true", "yes")


def _text_of(el) -> str:
    if el is None:
        return ""
    return "".join(t for t in el.itertext())


def _parse(source):
    if isinstance(source, str):
        source = source.encode("utf-8")
    if isinstance(source, (bytes, bytearray)):
        parser = etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=True, recover=True)
        return etree.fromstring(bytes(source), parser=parser)
    return source


def _extract_math(el):
    """Find the m:oMath / m:oMathPara element inside a wrapper, if any."""
    tag = _ln(el.tag)
    if tag in ("oMath", "oMathPara"):
        return el
    if tag == "AlternateContent":
        # Prefer the Choice branch that carries math
        for choice in _children(el, "Choice"):
            for c in choice.iter():
                if isinstance(c.tag, str) and _ln(c.tag) in ("oMath", "oMathPara"):
                    return c
        for fb in _children(el, "Fallback"):
            for c in fb.iter():
                if isinstance(c.tag, str) and _ln(c.tag) in ("oMath", "oMathPara"):
                    return c
    for c in el.iter():
        if isinstance(c.tag, str) and _ln(c.tag) in ("oMath", "oMathPara"):
            return c
    return None


def _mo(text: str, **attrs) -> MNode:
    return MNode("mo", {k.replace("_", "-"): str(v) for k, v in attrs.items()}, [], text)


def _mi(text: str, variant: Optional[str] = None) -> MNode:
    attrs = {}
    if variant and variant != "italic":
        attrs["mathvariant"] = variant
    return MNode("mi", attrs, [], text)


def _mn(text: str) -> MNode:
    return MNode("mn", {}, [], text)


def _mrow(children: list[MNode]) -> MNode:
    flat: list[MNode] = []
    for c in children:
        if c is None:
            continue
        flat.append(c)
    if len(flat) == 1:
        return flat[0]
    return MNode("mrow", {}, flat)


def _run_to_nodes(el) -> list[MNode]:
    """Convert m:r into mi/mn/mo/mtext/mspace nodes, honouring m:rPr."""
    text = "".join(t.text or "" for t in el.iter() if isinstance(t.tag, str) and _ln(t.tag) == "t")
    if not text:
        return []
    rpr = _child(el, "rPr")
    nor = False
    variant: Optional[str] = None
    if rpr is not None:
        nor_el = _child(rpr, "nor")
        if nor_el is not None and (_local_attr(nor_el, "val") is None or _truthy(_local_attr(nor_el, "val"))):
            nor = True
        sty = _val(rpr, "sty")
        scr = _val(rpr, "scr")
        if scr:
            variant = {"double-struck": "double-struck", "fraktur": "fraktur", "script": "script",
                       "sans-serif": "sans-serif", "monospace": "monospace"}.get(scr, None)
            if variant:
                # scr defaults to regular unless sty says otherwise
                if sty in ("b", "bi"):
                    variant = "bold-" + variant if scr != "double-struck" else variant
        if sty == "p":
            variant = variant or "normal"
        elif sty == "b":
            variant = "bold"
        elif sty == "i":
            variant = variant or "italic"
        elif sty == "bi":
            variant = "bold-italic"
        # mathvariant on a nor run is normal
        if nor and not variant:
            variant = "normal"
    # Normal text runs (and runs containing spaces) become mtext/words.
    if nor or (" " in text and any(ch.isalpha() for ch in text)):
        return [MNode("mtext", {"mathvariant": variant} if variant and variant != "normal" else {}, [], text)]
    # Classify characters into letter / digit / operator runs
    nodes: list[MNode] = []
    buf: list[str] = []
    buf_kind: Optional[str] = None

    def kind(ch: str) -> str:
        if ch in (" ", "\u00a0", "\t"):
            return "space"
        if ch.isdigit() or ch == ".":
            return "num"
        if ch.isalpha() or ch in ("\u221e",):
            return "letter"
        return "op"

    def flush():
        nonlocal buf, buf_kind
        if not buf or buf_kind is None:
            buf, buf_kind = [], None
            return
        s = "".join(buf)
        if buf_kind == "letter":
            # Single letters keep italic default; multi-letter words (functions)
            # are upright unless a variant was requested.
            n = _mi(s, variant)
            nodes.append(n)
        elif buf_kind == "num":
            nodes.append(_mn(s))
        elif buf_kind == "space":
            for _ in s:
                nodes.append(MNode("mspace", {"width": "0.25em"}))
        else:
            # operators/punctuation: strip surrounding spaces
            nodes.append(_mo(s.strip() or s))
        buf, buf_kind = [], None

    for ch in text:
        k = kind(ch)
        if k == "op":
            # Emit operators/punctuation one character at a time so that
            # adjacent symbols such as "-±" or "=+" get proper atom classes
            # (a two-character mo would fall back to class "ord").
            flush()
            if ch in (" ", "\u00a0", "\t"):
                nodes.append(MNode("mspace", {"width": "0.25em"}))
            else:
                nodes.append(_mo(ch))
            continue
        if buf_kind is not None and k != buf_kind:
            flush()
        buf.append(ch)
        buf_kind = k
    flush()
    return nodes


def _conv_children(el) -> list[MNode]:
    out: list[MNode] = []
    for c in el:
        if not isinstance(c.tag, str):
            continue
        out.extend(_conv(c))
    return out


def _conv(el) -> list[MNode]:
    """Convert one OMML element into zero or more MathML nodes."""
    tag = _ln(el.tag)
    if tag in ("rPr", "ctrlPr", "fPr", "radPr", "sSupPr", "sSubPr", "sSubSupPr", "sPrePr",
               "naryPr", "dPr", "mPr", "eqArrPr", "funcPr", "accPr", "barPr", "groupChrPr",
               "limLowPr", "limUppPr", "boxPr", "borderBoxPr", "phantPr", "mcPr", "argPr",
               "oMathParaPr", "bookmarkStart", "bookmarkEnd", "proofErr"):
        return []
    if tag == "r":
        return _run_to_nodes(el)
    if tag == "oMath":
        return [_mrow(_conv_children(el))]
    if tag == "oMathPara":
        kids = [c for c in _children(el) if _ln(c.tag) == "oMath"]
        return [_mrow(_conv_children(kids[0]))] if kids else []
    if tag == "f":
        num = _child(el, "num")
        den = _child(el, "den")
        n = _conv_children(num) if num is not None else []
        d = _conv_children(den) if den is not None else []
        fpr = _child(el, "fPr")
        typ = _val(fpr, "type", "bar")
        if typ in ("lin", "skw"):
            # linear/skewed fraction: a/b (use a slash)
            return [_mrow([_mrow(n), _mo("/"), _mrow(d)])]
        attrs = {}
        if typ == "noBar":
            attrs["linethickness"] = "0"
        return [MNode("mfrac", attrs, [_mrow(n), _mrow(d)])]
    if tag in ("sSup", "sSub", "sSubSup", "sPre"):
        e = _child(el, "e")
        sub = _child(el, "sub")
        sup = _child(el, "sup")
        base = _mrow(_conv_children(e)) if e is not None else MNode("mrow")
        subbox = _mrow(_conv_children(sub)) if sub is not None else None
        supbox = _mrow(_conv_children(sup)) if sup is not None else None
        if tag == "sSup":
            return [MNode("msup", {}, [base, supbox or MNode("mrow")])]
        if tag == "sSub":
            return [MNode("msub", {}, [base, subbox or MNode("mrow")])]
        if tag == "sSubSup":
            return [MNode("msubsup", {}, [base, subbox or MNode("mrow"), supbox or MNode("mrow")])]
        # sPre -> mmultiscripts
        kids = [base, MNode("mprescripts")]
        kids.append(subbox or MNode("none"))
        kids.append(supbox or MNode("none"))
        return [MNode("mmultiscripts", {}, kids)]
    if tag == "rad":
        e = _child(el, "e")
        deg = _child(el, "deg")
        base = _mrow(_conv_children(e)) if e is not None else MNode("mrow")
        rpr = _child(el, "radPr")
        deg_hide = _truthy(_val(rpr, "degHide"))
        deg_nodes = _conv_children(deg) if deg is not None else []
        has_deg = bool(deg_nodes) and any((n.text or "").strip() or n.children for n in deg_nodes)
        if deg_hide or not has_deg:
            return [MNode("msqrt", {}, [base])]
        return [MNode("mroot", {}, [base, _mrow(deg_nodes)])]
    if tag == "nary":
        npr = _child(el, "naryPr")
        ch = _val(npr, "chr", "\u222b") or "\u222b"
        lim_loc = (_val(npr, "limLoc", "undOvr") or "undOvr").lower()
        sub_hide = _truthy(_val(npr, "subHide"))
        sup_hide = _truthy(_val(npr, "supHide"))
        sub = _child(el, "sub")
        sup = _child(el, "sup")
        e = _child(el, "e")
        subbox = _mrow(_conv_children(sub)) if sub is not None and not sub_hide else None
        supbox = _mrow(_conv_children(sup)) if sup is not None and not sup_hide else None
        if subbox is not None and not _has_content(sub):
            subbox = None
        if supbox is not None and not _has_content(sup):
            supbox = None
        base = _mo(ch, largeop="true")
        if lim_loc == "subsup":
            if subbox is not None and supbox is not None:
                op = MNode("msubsup", {}, [base, subbox, supbox])
            elif supbox is not None:
                op = MNode("msup", {}, [base, supbox])
            elif subbox is not None:
                op = MNode("msub", {}, [base, subbox])
            else:
                op = base
        else:
            if subbox is not None and supbox is not None:
                op = MNode("munderover", {}, [base, subbox, supbox])
            elif supbox is not None:
                op = MNode("mover", {"accent": "false"}, [base, supbox])
            elif subbox is not None:
                op = MNode("munder", {"accentunder": "false"}, [base, subbox])
            else:
                op = base
        body = _conv_children(e) if e is not None else []
        if body:
            return [_mrow([op] + body)]
        return [op]
    if tag == "d":
        dpr = _child(el, "dPr")
        beg = _val(dpr, "begChr", "(")
        end = _val(dpr, "endChr", ")")
        sep = _val(dpr, "sepChr", "|")
        kids = [_mrow(_conv_children(e)) for e in _children(el, "e")]
        return [MNode("mfenced", {"open": beg if beg is not None else "(", "close": end if end is not None else ")",
                                  "separators": sep if sep is not None else "|"}, kids)]
    if tag == "m":
        rows = []
        for mr in _children(el, "mr"):
            cells = [MNode("mtd", {}, _conv_children(e)) for e in _children(mr, "e")]
            rows.append(MNode("mtr", {}, cells))
        return [MNode("mtable", {}, rows)]
    if tag == "eqArr":
        rows = []
        for e in _children(el, "e"):
            rows.append(MNode("mtr", {}, [MNode("mtd", {}, _conv_children(e))]))
        return [MNode("mtable", {"columnalign": "left"}, rows)]
    if tag == "func":
        fname = _child(el, "fName")
        e = _child(el, "e")
        fnodes = _conv_children(fname) if fname is not None else []
        enodes = _conv_children(e) if e is not None else []
        sep = [MNode("mspace", {"width": "0.1667em"})] if fnodes and enodes else []
        return [_mrow(fnodes + sep + enodes)]
    if tag == "acc":
        apr = _child(el, "accPr")
        ch = _val(apr, "chr", "\u0302") or "\u0302"
        ch = _COMBINING_ACCENTS.get(ch, ch)
        e = _child(el, "e")
        base = _mrow(_conv_children(e)) if e is not None else MNode("mrow")
        return [MNode("mover", {"accent": "true"}, [base, _mo(ch)])]
    if tag == "bar":
        bpr = _child(el, "barPr")
        pos = (_val(bpr, "pos", "bot") or "bot").lower()
        e = _child(el, "e")
        base = _mrow(_conv_children(e)) if e is not None else MNode("mrow")
        if pos == "top":
            return [MNode("mover", {"accent": "true"}, [base, _mo("\u00af")])]
        return [MNode("munder", {"accentunder": "true"}, [base, _mo("_")])]
    if tag == "groupChr":
        gpr = _child(el, "groupChrPr")
        pos = (_val(gpr, "pos", "bot") or "bot").lower()
        ch = _val(gpr, "chr")
        if not ch:
            ch = "\u23de" if pos == "top" else "\u23df"
        e = _child(el, "e")
        base = _mrow(_conv_children(e)) if e is not None else MNode("mrow")
        if pos == "top":
            return [MNode("mover", {"accent": "true"}, [base, _mo(ch)])]
        return [MNode("munder", {"accentunder": "true"}, [base, _mo(ch)])]
    if tag in ("limLow", "limUpp"):
        e = _child(el, "e")
        lim = _child(el, "lim")
        base = _mrow(_conv_children(e)) if e is not None else MNode("mrow")
        limbox = _mrow(_conv_children(lim)) if lim is not None else MNode("mrow")
        return [MNode("munder" if tag == "limLow" else "mover", {}, [base, limbox])]
    if tag == "borderBox":
        e = _child(el, "e")
        return [MNode("menclose", {"notation": "box"}, _conv_children(e) if e is not None else [])]
    if tag == "box":
        e = _child(el, "e")
        return _conv_children(e) if e is not None else []
    if tag == "phant":
        e = _child(el, "e")
        return [MNode("mphantom", {}, _conv_children(e) if e is not None else [])]
    if tag == "mc":
        return _conv_children(el)
    if tag in ("e", "num", "den", "sub", "sup", "deg", "lim", "fName"):
        return _conv_children(el)
    if tag in ("oMathParaPr", "argPr", "bookmarkStart", "bookmarkEnd"):
        return []
    # Unknown container: preserve children
    return _conv_children(el)


def _has_content(el) -> bool:
    if el is None:
        return False
    if (el.text or "").strip():
        return True
    for c in el.iter():
        if isinstance(c.tag, str) and _ln(c.tag) == "t" and (c.text or "").strip():
            return True
    return False


def omml_to_mathml_node(source, display: Optional[bool] = None) -> MNode:
    """Convert an OMML element/string to an MNode('math') tree."""
    el = _parse(source)
    math_el = _extract_math(el)
    if math_el is None:
        # Maybe plain MathML was handed in
        if _ln(el.tag) in ("math",):
            from .mathml import _from_etree
            node = _from_etree(el)
            if display is not None:
                node.attrs["display"] = "block" if display else "inline"
            return node
        return MNode("math", {}, [MNode("mrow")])
    is_display = _ln(math_el.tag) == "oMathPara"
    if is_display:
        inner = [c for c in math_el if isinstance(c.tag, str) and _ln(c.tag) == "oMath"]
        if inner:
            node = _mrow(_conv(inner[0]))
        else:
            # Tolerate a bare oMathPara whose children are math elements
            node = _mrow(_conv_children(math_el))
    else:
        conv = _conv(math_el)
        node = conv[0] if conv else MNode("mrow")
    disp = is_display if display is None else display
    return MNode("math", {"display": "block" if disp else "inline"}, [node])


def extract_omml(source):
    """Return the first m:oMath/m:oMathPara element from any XML wrapper."""
    el = _parse(source)
    return _extract_math(el)
